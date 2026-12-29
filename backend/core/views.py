import hashlib
import io
import os
import re
import tempfile
import zipfile
from datetime import datetime, timedelta, timezone as dt_timezone
from decimal import Decimal, InvalidOperation
from io import BytesIO
from pathlib import Path

from django.conf import settings
from django.contrib.auth import authenticate, login, logout
from django.db import transaction
from django.db.models import Q
from django.http import HttpResponse
from django.middleware.csrf import get_token
from django.utils import timezone
from django.utils.dateparse import parse_date, parse_datetime
from reportlab.lib.pagesizes import A4
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas
from rest_framework import viewsets
from rest_framework.decorators import action, api_view, permission_classes
from rest_framework.permissions import AllowAny, IsAuthenticated
from rest_framework.response import Response

from . import permissions as roles
from . import todos
from .claims import resolve_claim, review_claims
from .documents import page_count, read_text, render_pages
from .evidence_rules import build_checks, needs_human, refresh_checks, serialize_checks, sync_tasks
from .models import (
    Approval,
    AuditEvent,
    Customer,
    Evidence,
    EvidenceCheck,
    Inquiry,
    InquiryRevision,
    KnowledgeEntry,
    MarketSnapshot,
    Message,
    NegotiationEvent,
    Order,
    OrderLine,
    PriceTier,
    PriceVersion,
    Product,
    QualityIssue,
    Quote,
    QuoteLine,
    ResponseRecord,
    ReviewTask,
    Specification,
)
from .enterprise_data import company_profile
from .ocr import recognize
from .parsing import REQUIREMENT_FIELDS
from .pricing import _blocker_target, calculate_quote, customer_history
from .references import next_quote_number
from .replies import FIELD_LABELS, REPLY_KINDS, build_reply, quote_is_sendable
from .serializers import (
    CustomerSerializer,
    EvidenceSerializer,
    InquirySerializer,
    KnowledgeEntrySerializer,
    MarketSnapshotSerializer,
    PriceTierSerializer,
    PriceVersionSerializer,
    ProductSerializer,
    QualityIssueSerializer,
    SpecificationSerializer,
)
from .services import add_message, filter_pending_flags, invalidate as _invalidate
from .specs import compare_languages, parse_bounds

CHECK_STATUSES = ("已匹配", "部分匹配", "不匹配", "缺件", "未生效", "过期", "待核实")
DEFAULT_CHECK_CONCLUSIONS = {
    "已匹配": "人工核对确认已匹配。",
    "部分匹配": "人工核对确认部分匹配，仍有条件待落实。",
    "不匹配": "人工核对确认不匹配，不能按本单主张使用。",
    "缺件": "人工核对确认缺件，需补充证据后再答复客户。",
    "未生效": "人工核对确认该证据尚未生效。",
    "过期": "人工核对确认该证据已过期，不能用于本单。",
    "待核实": "人工核对后仍无法判定，转交责任人核实。",
}
CONFIRMABLE_FIELDS = ("products", "product_preference", "first_order_tons", "monthly_tons", "containers", "packaging", "trade_term", "destination_port", "delivery_window", "payment_terms", "industry", "certification_and_documents")
QUOTE_FIELDS = ("products", "first_order_tons", "monthly_tons", "containers", "packaging", "trade_term", "payment_terms", "delivery_window")
SNAPSHOT_KINDS = ("汇率", "运费", "保险", "关税")
PRIVATE_ROOT = Path(settings.BASE_DIR) / "private-storage"
SOURCE_ROOT = Path(settings.BASE_DIR).parent / "source-materials" / "data"


def _safe_zip_name(name):
    """Zip entry names must stay readable and must not carry characters that break extraction."""
    cleaned = re.sub(r"[\\/:*?\"<>|\r\n]+", " ", str(name or "")).strip()
    return re.sub(r"\s+", " ", cleaned) or "document.pdf"


def _document_manifest(inquiry, included, excluded):
    lines = [f"客户：{inquiry.customer_name}", f"主题：{inquiry.subject}", "", "本次可提供的资料原件："]
    if included:
        for item in included:
            evidence = item["evidence"]
            valid_to = evidence.valid_to.isoformat() if evidence.valid_to else "有效期未注明"
            lines.append(f"- {evidence.title}（{evidence.document_number or '无编号'}），{valid_to}")
    else:
        lines.append("- 无")
    reviewable = [item for item in excluded if item["status"] == "部分匹配"]
    excluded = [item for item in excluded if item["status"] != "部分匹配"]
    if reviewable:
        lines.extend(["", "需负责人确认适用范围后再决定是否提供："])
        for item in reviewable:
            lines.append(f"- {item['requirement']}（{item['status']}）：{item.get('reason') or ''}" + (f"；下一步：{item['next_step']}" if item.get("next_step") else ""))
    lines.extend(["", "尚未提供的资料："])
    if excluded:
        for item in excluded:
            reason = item.get("reason") or ""
            step = item.get("next_step") or ""
            lines.append(f"- {item['requirement']}（{item['status']}）：{reason}" + (f"；下一步：{step}" if step else ""))
    else:
        lines.append("- 无")
    return "\n".join(lines) + "\n"


def _audit(request, action, inquiry=None, **detail):
    AuditEvent.objects.create(actor=request.user if request.user.is_authenticated else None, inquiry=inquiry, action=action, detail=detail)


def _quote_lines(quote):
    result = quote.result
    if not result.get("base_cny_kg"):
        return
    QuoteLine.objects.create(
        quote=quote,
        product_code=result.get("product_code", ""),
        quantity_kg=Decimal(result.get("quantity_kg", "0")),
        base_cny_kg=Decimal(result["base_cny_kg"]),
        base_high_cny_kg=Decimal(result["base_high_cny_kg"]) if result.get("base_high_cny_kg") else None,
        premium_low=Decimal(result["industry_premium"][0]),
        premium_high=Decimal(result["industry_premium"][1]),
        unit_cny_kg=Decimal(result["unit_cny_kg"]) if result.get("unit_cny_kg") else None,
        unit_usd_kg=Decimal(result["unit_usd_kg"]) if result.get("unit_usd_kg") else None,
        amount_cny=Decimal(result["amount_cny"]) if result.get("amount_cny") else None,
        amount_usd=Decimal(result["amount_usd"]) if result.get("amount_usd") else None,
        tier_from=Decimal(result["tier"]["from"]) if result.get("tier") else None,
        tier_to=Decimal(result["tier"]["to"]) if result.get("tier") and result["tier"].get("to") else None,
        detail={"tier": result.get("tier"), "exchange_rate": result.get("exchange_rate"), "freight_cny": result.get("freight_cny")},
    )


def _requirement_blockers(inquiry, data):
    """A formal quote may only use requirement fields that a person has confirmed, and only with the confirmed values."""
    blockers = []
    requirements = inquiry.requirements
    for key in QUOTE_FIELDS:
        field = requirements.get(key)
        label = FIELD_LABELS.get(key, (key, key))[1]
        if not field:
            blockers.append(f"需求字段「{label}」尚未记录")
        elif field.get("status") not in ("confirmed", "confirmed_fact"):
            blockers.append(f"需求字段「{label}」尚未人工确认")
    products = (requirements.get("products") or {}).get("value") or []
    if products and data.get("product_code") and data["product_code"] not in products:
        blockers.append(f"试算产品 {data['product_code']} 不在客户已确认的牌号范围内")
    confirmed_month = (requirements.get("monthly_tons") or {}).get("value")
    raw = str(data.get("monthly_tons", "")).replace("–", "-").replace("至", "-")
    parts = [part.strip() for part in raw.split("-") if part.strip()]
    try:
        if confirmed_month and parts:
            expected = [str(confirmed_month)] if not isinstance(confirmed_month, list) else [str(item) for item in confirmed_month]
            if len(expected) != len(parts) or any(Decimal(a) != Decimal(b) for a, b in zip(expected, parts)):
                blockers.append("试算月采购量与客户已确认的需求不一致")
        confirmed_tons = (requirements.get("first_order_tons") or {}).get("value")
        if confirmed_tons and data.get("first_order_tons") and Decimal(str(confirmed_tons)) != Decimal(str(data["first_order_tons"])):
            blockers.append("试算首批数量与客户已确认的需求不一致")
    except (InvalidOperation, TypeError, ValueError):
        blockers.append("试算数量不是有效数字")
    confirmed_term = (requirements.get("trade_term") or {}).get("value")
    if confirmed_term and data.get("trade_term") and str(confirmed_term).strip().lower() != str(data["trade_term"]).strip().lower():
        blockers.append("试算贸易条款与客户已确认的需求不一致")
    return blockers


def _todo_id(request, kwargs=None):
    """The todo a request talks about; the id may travel in the url, the body or the query string."""
    value = ""
    try:
        value = request.data.get("todo_id") or ""
    except Exception:
        value = ""
    return value or request.query_params.get("todo_id") or (kwargs or {}).get("todo_id") or ""


def _as_bool(value):
    """Read a flag that may arrive as a JSON boolean or as text."""
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() in ("1", "true", "yes", "on")


def _todo_payload(rows):
    """The todo list together with its counters."""
    return {
        "items": rows,
        "open_count": sum(1 for row in rows if row["status"] == "open"),
        "done_count": sum(1 for row in rows if row["status"] == "done"),
    }


def _readiness_payload(inquiry, user):
    """The readiness panel, built from the very same todo list."""
    todos.rebuild(inquiry)
    missing, evidence_pending = todos.readiness_items(inquiry, user)
    open_evidence = [check for check in EvidenceCheck.objects.filter(inquiry=inquiry) if needs_human(check)]
    open_claims = [claim for claim in inquiry.claims or [] if not claim.get("resolved") and claim.get("status") != "consistent"]
    return {
        "inquiry_id": str(inquiry.id),
        "missing_requirements": missing,
        "open_evidence": evidence_pending,
        "can_quote": not missing and not evidence_pending and not open_evidence and not open_claims,
        "summary": f"还需处理 {len(missing)} 项需求、{len(evidence_pending)} 项准入或邮件核对",
    }


class InquiryViewSet(viewsets.ModelViewSet):
    queryset = Inquiry.objects.all().order_by("-updated_at")
    serializer_class = InquirySerializer
    private_root = PRIVATE_ROOT
    source_root = SOURCE_ROOT

    def get_queryset(self):
        queryset = super().get_queryset()
        if not roles.is_manager(self.request.user):
            queryset = queryset.filter(owner=self.request.user)
        query = self.request.query_params.get("q", "")
        if query:
            keyword = query.upper()
            queryset = [item for item in queryset if query.lower() in item.customer_name.lower() or query.lower() in item.subject.lower() or query.upper() in (item.reference or "") or keyword in ((item.requirements.get("products") or {}).get("value") or [])]
        status = self.request.query_params.get("status", "")
        if status:
            queryset = queryset.filter(status=status)
        return queryset.prefetch_related("messages", "quotes__lines", "quotes__approvals", "checks", "tasks", "revisions", "responses", "negotiations")

    def perform_create(self, serializer):
        serializer.save(owner=self.request.user, idempotency_key=self.request.headers.get("Idempotency-Key", ""))

    def create(self, request, *args, **kwargs):
        key = request.headers.get("Idempotency-Key", "")
        if key:
            existing = Inquiry.objects.filter(idempotency_key=key, owner=request.user).first()
            if existing:
                return Response(InquirySerializer(existing).data, status=200)
        return super().create(request, *args, **kwargs)

    @action(detail=True, methods=["post"])
    def messages(self, request, pk=None):
        inquiry = self.get_object()
        if not roles.can_edit_inquiry(request.user, inquiry):
            return Response({"detail": "当前账号无权编辑此询盘"}, status=403)
        body = str(request.data.get("body", "")).strip()
        if not body or len(body) > 50000:
            return Response({"detail": "邮件正文为空或超过长度限制"}, status=400)
        received = parse_datetime(request.data.get("received_at", "")) if request.data.get("received_at") else None
        if received and timezone.is_naive(received):
            received = timezone.make_aware(received)
        with transaction.atomic():
            message, created = add_message(inquiry, body, str(request.data.get("subject", "")), received, actor=request.user)
            if created and message.direction == "inbound" and inquiry.quotes.exists():
                _invalidate(inquiry, f"邮件 {message.sequence} 更新了客户需求")
            todos.rebuild(inquiry)
        inquiry.refresh_from_db()
        return Response({"id": message.id, "sequence": message.sequence, "created": created, "direction": message.direction, "revision": inquiry.revision, "requirements": inquiry.requirements}, status=201 if created else 200)

    @action(detail=True, methods=["post"])
    def verify(self, request, pk=None):
        inquiry = self.get_object()
        if not roles.can_edit_inquiry(request.user, inquiry):
            return Response({"detail": "当前账号无权核对此询盘"}, status=403)
        with transaction.atomic():
            checks = refresh_checks(inquiry)
            claims = review_claims(inquiry)
            todos.rebuild(inquiry)
        return Response({"revision": inquiry.revision, "checks": serialize_checks(checks), "claims": claims, "tasks": list(inquiry.tasks.filter(status="open").values("id", "title", "owner_role", "close_condition"))})

    @action(detail=True, methods=["post"])
    def check_decision(self, request, pk=None):
        inquiry = self.get_object()
        check = inquiry.checks.filter(pk=request.data.get("check_id")).first()
        if not check:
            return Response({"detail": "核验事项不存在"}, status=404)
        if not roles.can_decide_check(request.user, check):
            return Response({"detail": "当前账号无权登记此事项的核验结论"}, status=403)
        status = str(request.data.get("status", "")).strip()
        conclusion = str(request.data.get("conclusion", "")).strip()
        if status not in CHECK_STATUSES:
            return Response({"detail": "请选择核验状态"}, status=400)
        if not conclusion:
            conclusion = DEFAULT_CHECK_CONCLUSIONS.get(status, f"已核对，结论：{status}")
        with transaction.atomic():
            check.status = status
            check.conclusion = conclusion
            check.source = "manual"
            check.decided_by = request.user
            check.decided_at = timezone.now()
            check.stale = False
            check.save()
            inquiry.verification = {"revision": inquiry.revision, "checked_at": timezone.now().isoformat(), "checks": serialize_checks(inquiry.checks.all())}
            inquiry.save(update_fields=["verification", "updated_at"])
            sync_tasks(inquiry, list(inquiry.checks.all()))
            if not needs_human(check):
                inquiry.tasks.filter(evidence_check=check, status="open").update(status="closed", return_reason=conclusion)
            inquiry.quotes.filter(status__in=["draft", "pending"]).update(recheck_required=True, recheck_reason=f"{check.requirement} 核验结论已更新")
            _audit(request, "check_decided", inquiry, check_id=check.id, status=status)
            todos.rebuild(inquiry)
        return Response({"checks": serialize_checks(inquiry.checks.all()), "tasks": list(inquiry.tasks.filter(status="open").values("id", "title", "owner_role"))})

    @action(detail=True, methods=["post"])
    def quote(self, request, pk=None):
        inquiry = self.get_object()
        if not roles.can_edit_inquiry(request.user, inquiry):
            return Response({"detail": "当前账号无权为此询盘试算"}, status=403)
        if request.data.get("revision") is not None and int(request.data["revision"]) != inquiry.revision:
            return Response({"detail": "询盘已更新，请刷新后重试"}, status=409)
        result, checks, blockers = self._compute(inquiry, request.data)
        with transaction.atomic():
            revision = (inquiry.quotes.order_by("-revision").values_list("revision", flat=True).first() or 0) + 1
            created_at = timezone.now()
            quote = Quote.objects.create(
                inquiry=inquiry,
                revision=revision,
                inputs=request.data,
                result=result,
                blockers=result["blockers"],
                pending_flags=filter_pending_flags(request.data.get("pending_flags")),
                pending_note=str(request.data.get("pending_note") or "").strip(),
                valid_until=parse_date(request.data.get("valid_until", "")) if request.data.get("valid_until") else None,
                created_by=request.user,
                created_at=created_at,
                quote_number=next_quote_number(created_at),
            )
            _quote_lines(quote)
            _audit(request, "quote_calculated", inquiry, quote=quote.id, blockers=len(result["blockers"]))
        return Response({"id": quote.id, "revision": quote.revision, "status": quote.status, "quote_number": quote.quote_number, "result": result})

    def _compute(self, inquiry, data):
        result = calculate_quote(data)
        pairs = [(text, _blocker_target(text)) for text in result.get("blockers", [])]
        pairs += [(text, _blocker_target(text)) for text in _requirement_blockers(inquiry, data)]
        checks = list(inquiry.checks.all())
        if not checks:
            text = "尚未执行准入核验"
            pairs.append((text, _blocker_target(text)))
        for check in checks:
            if check.stale:
                text = "需求已变更，准入核验结果待更新"
            elif check.status != "已匹配":
                text = f"{check.requirement} 适用性尚未确认（{check.status}）"
            else:
                continue
            pairs.append((text, _blocker_target(text)))
        seen = set()
        ordered = []
        for text, target in pairs:
            if text in seen:
                continue
            seen.add(text)
            ordered.append((text, target))
        result["blockers"] = [text for text, _ in ordered]
        result["blocker_targets"] = [{"text": text, **target} for text, target in ordered]
        result["evidence"] = serialize_checks(checks)
        return result, checks, result["blockers"]

    @action(detail=True, methods=["post"], permission_classes=[IsAuthenticated])
    def submit_quote(self, request, pk=None):
        inquiry = self.get_object()
        quote = inquiry.quotes.filter(pk=request.data.get("quote_id")).first()
        if not roles.can_edit_inquiry(request.user, inquiry):
            return Response({"detail": "当前账号无权提交此报价"}, status=403)
        if not quote or quote.status != "draft":
            return Response({"detail": "报价不存在或不处于草稿状态"}, status=409)
        if "pending_flags" in request.data:
            quote.pending_flags = filter_pending_flags(request.data.get("pending_flags"))
            quote.pending_note = str(request.data.get("pending_note") or quote.pending_note).strip()
            quote.save(update_fields=["pending_flags", "pending_note", "updated_at"])
        if quote.blockers:
            return Response({"detail": "待确认事项未关闭，不能送审", "blockers": quote.blockers}, status=409)
        if quote.recheck_required:
            return Response({"detail": "需求或证据已变更，须重新试算后才能送审", "reason": quote.recheck_reason}, status=409)
        quote.status = "pending"
        quote.save(update_fields=["status", "updated_at"])
        Approval.objects.create(quote=quote, decision="submitted", actor=request.user)
        _audit(request, "quote_submitted", inquiry, quote=quote.id)
        return Response({"status": quote.status})

    @action(detail=True, methods=["post"], permission_classes=[IsAuthenticated])
    def save_quote(self, request, pk=None):
        """Store the confirmation checklist of a draft quote without rewriting the computed price."""
        inquiry = self.get_object()
        quote = inquiry.quotes.filter(pk=request.data.get("quote_id")).first()
        if not roles.can_edit_inquiry(request.user, inquiry):
            return Response({"detail": "当前账号无权修改此报价"}, status=403)
        if not quote or quote.status != "draft":
            return Response({"detail": "报价不存在或不处于草稿状态"}, status=409)
        quote.pending_flags = filter_pending_flags(request.data.get("pending_flags"))
        if "pending_note" in request.data:
            quote.pending_note = str(request.data.get("pending_note") or "").strip()
        quote.save(update_fields=["pending_flags", "pending_note", "updated_at"])
        return Response({"id": quote.id, "pending_flags": quote.pending_flags, "pending_note": quote.pending_note})

    @action(detail=True, methods=["post"], permission_classes=[IsAuthenticated])
    def withdraw_quote(self, request, pk=None):
        inquiry = self.get_object()
        quote = inquiry.quotes.filter(pk=request.data.get("quote_id"), status="pending").first()
        if not quote or not roles.can_edit_inquiry(request.user, inquiry):
            return Response({"detail": "报价不存在或当前不可撤回"}, status=409)
        quote.status = "draft"
        quote.save(update_fields=["status", "updated_at"])
        Approval.objects.create(quote=quote, decision="withdrawn", actor=request.user)
        return Response({"status": quote.status})

    @action(detail=True, methods=["post"], permission_classes=[IsAuthenticated])
    def delete_quote(self, request, pk=None):
        inquiry = self.get_object()
        if not roles.can_edit_inquiry(request.user, inquiry):
            return Response({"detail": "当前账号无权删除此报价"}, status=403)
        quote = inquiry.quotes.filter(pk=request.data.get("quote_id")).first()
        if not quote:
            return Response({"detail": "报价不存在"}, status=404)
        if quote.status != "draft":
            return Response({"detail": "只有草稿可以删除；已送审或已批准的版本请先撤回或走退回流程"}, status=409)
        with transaction.atomic():
            number = quote.quote_number
            quote.delete()
            _audit(request, "quote_deleted", inquiry, quote_number=number)
        return Response({"deleted": number, "remaining": inquiry.quotes.count()})

    @action(detail=True, methods=["post"], permission_classes=[IsAuthenticated])
    def approve_quote(self, request, pk=None):
        inquiry = self.get_object()
        quote = inquiry.quotes.filter(pk=request.data.get("quote_id")).first()
        if not roles.is_manager(request.user):
            return Response({"detail": "当前账号无报价审批权限"}, status=403)
        if not quote or quote.status != "pending":
            return Response({"detail": "报价不存在或不处于待审状态"}, status=409)
        if quote.blockers:
            return Response({"detail": "待确认事项未关闭，不能批准", "blockers": quote.blockers}, status=409)
        if quote.recheck_required:
            return Response({"detail": "需求或证据已变更，须重新试算后才能批准", "reason": quote.recheck_reason}, status=409)
        if quote.valid_until and quote.valid_until < timezone.localdate():
            return Response({"detail": "报价有效期已过，不能批准"}, status=409)
        if not roles.can_approve_quote(request.user, quote):
            return Response({"detail": "报价负责人不能审批自己的报价"}, status=403)
        with transaction.atomic():
            quote.status = "approved"
            quote.approved_by = request.user
            quote.approved_at = timezone.now()
            quote.save(update_fields=["status", "approved_by", "approved_at", "updated_at"])
            inquiry.quotes.filter(status="approved").exclude(pk=quote.pk).update(status="superseded")
            Approval.objects.create(quote=quote, decision="approved", actor=request.user, reason=str(request.data.get("reason", "")))
            _audit(request, "quote_approved", inquiry, quote=quote.id)
        return Response({"status": quote.status, "quote_number": quote.quote_number})

    @action(detail=True, methods=["post"], permission_classes=[IsAuthenticated])
    def return_quote(self, request, pk=None):
        inquiry = self.get_object()
        if not roles.is_manager(request.user):
            return Response({"detail": "当前账号无报价审批权限"}, status=403)
        quote = inquiry.quotes.filter(pk=request.data.get("quote_id"), status="pending").first()
        reason = str(request.data.get("reason", "")).strip()
        if not quote:
            return Response({"detail": "报价不存在或不处于待审状态"}, status=409)
        if len(reason) < 4:
            return Response({"detail": "请填写退回原因"}, status=400)
        quote.status = "returned"
        quote.return_reason = reason
        quote.save(update_fields=["status", "return_reason", "updated_at"])
        Approval.objects.create(quote=quote, decision="returned", actor=request.user, reason=reason)
        _audit(request, "quote_returned", inquiry, quote=quote.id, reason=reason)
        return Response({"status": quote.status, "return_reason": reason})

    @action(detail=True, methods=["post"], permission_classes=[IsAuthenticated])
    def revise_quote(self, request, pk=None):
        inquiry = self.get_object()
        previous = inquiry.quotes.filter(pk=request.data.get("quote_id"), status="returned").first()
        if not previous or not roles.can_edit_inquiry(request.user, inquiry):
            return Response({"detail": "只可修订已退回的报价"}, status=409)
        if request.data.get("revision") is not None and int(request.data["revision"]) != inquiry.revision:
            return Response({"detail": "询盘已更新，请刷新后重试"}, status=409)
        result, checks, blockers = self._compute(inquiry, request.data)
        with transaction.atomic():
            revision = (inquiry.quotes.order_by("-revision").values_list("revision", flat=True).first() or 0) + 1
            created_at = timezone.now()
            quote = Quote.objects.create(
                inquiry=inquiry,
                revision=revision,
                inputs=request.data,
                result=result,
                blockers=result["blockers"],
                pending_flags=filter_pending_flags(request.data.get("pending_flags")),
                pending_note=str(request.data.get("pending_note") or "").strip(),
                valid_until=parse_date(request.data.get("valid_until", "")) if request.data.get("valid_until") else None,
                created_by=request.user,
                parent=previous,
                created_at=created_at,
                quote_number=next_quote_number(created_at),
            )
            _quote_lines(quote)
            _audit(request, "quote_revised", inquiry, quote=quote.id, parent=previous.id)
        return Response({"id": quote.id, "revision": quote.revision, "status": quote.status, "result": result})

    @action(detail=True, methods=["get"], permission_classes=[IsAuthenticated])
    def export_quote(self, request, pk=None):
        inquiry = self.get_object()
        quote = inquiry.quotes.filter(pk=request.query_params.get("quote_id")).first()
        if not quote or quote.status != "approved" or quote.blockers or quote.recheck_required or not quote_is_sendable(quote):
            return Response({"detail": "仅可导出已批准且仍在有效期内的报价"}, status=403)
        if not roles.can_edit_inquiry(request.user, inquiry):
            return Response({"detail": "当前账号无权导出此报价"}, status=403)
        result, inputs = quote.result, quote.inputs
        stream = BytesIO()
        pdf = canvas.Canvas(stream, pagesize=A4)
        pdf.setTitle("正式报价 " + quote.quote_number)
        font_path = Path("C:/Windows/Fonts/msyh.ttc")
        font = "Helvetica"
        if font_path.exists():
            try:
                pdfmetrics.registerFont(TTFont("QuotationCJK", str(font_path), subfontIndex=0))
                font = "QuotationCJK"
            except Exception:
                font = "Helvetica"
        rows = [
            ("报价编号", quote.quote_number),
            ("报价日期", quote.created_at.strftime("%Y-%m-%d")),
            ("有效期至", quote.valid_until.isoformat() if quote.valid_until else ""),
            ("买方", inquiry.customer_name),
            ("卖方", company_profile().get("seller_legal_name", "")),
            ("产品", result.get("product_code", "")),
            ("数量", f"{result.get('first_order_tons')} 吨（{result.get('bag_count')} 袋，25 kg/袋）"),
            ("单价", f"{result.get('unit_cny_kg')} 元/千克" if result.get("unit_cny_kg") else ""),
            ("总价", f"{result.get('amount_cny')} 元" if result.get("amount_cny") else ""),
            ("贸易条款", inputs.get("trade_term", "")),
            ("指定地点", inputs.get("destination_port", "")),
            ("交期", inputs.get("delivery_window", "")),
            ("付款条件", inputs.get("payment_terms", "")),
        ]
        y = 790
        pdf.setFont(font, 15)
        pdf.drawString(52, y, f"{company_profile().get('name', '')} · 正式报价")
        y -= 34
        pdf.setFont(font, 10)
        for label, value in rows:
            if not value:
                continue
            pdf.drawString(52, y, f"{label}：{value}")
            y -= 20
        documents = [check.requirement for check in inquiry.checks.filter(status="已匹配")]
        if documents:
            y -= 8
            pdf.drawString(52, y, "可提供的资料：" + "、".join(documents))
            y -= 20
        pdf.drawString(52, y, "本报价以上述条款为准，超出有效期的报价不再有效。")
        pdf.save()
        response = HttpResponse(stream.getvalue(), content_type="application/pdf")
        response["Content-Disposition"] = f'attachment; filename="quotation-{quote.quote_number}.pdf"'
        return response

    def _document_path(self, item):
        """Resolve an evidence file inside the controlled roots; never outside them."""
        root = self.private_root if item.storage == "private" else self.source_root
        target = (root / item.source_ref).resolve()
        if root.resolve() not in target.parents or not target.is_file() or target.suffix.lower() != ".pdf":
            return None
        return target

    @action(detail=True, methods=["get"], permission_classes=[IsAuthenticated])
    def export_documents(self, request, pk=None):
        """Bundle the original certificates that cover this inquiry, plus a manifest of what is missing."""
        inquiry = self.get_object()
        if not roles.can_edit_inquiry(request.user, inquiry):
            return Response({"detail": "当前账号无权下载此询盘的资料"}, status=403)
        requirements = inquiry.requirements or {}
        products = requirements.get("products", {}).get("value", []) or []
        included, excluded = [], []
        for check in build_checks(requirements):
            requirement = check.get("requirement", "")
            status = check.get("status", "")
            evidence = self._evidence_for(requirement, check)
            if status != "已匹配":
                excluded.append({"requirement": requirement, "status": status, "reason": check.get("detail", ""), "next_step": check.get("next_step", "")})
                continue
            if evidence is None:
                excluded.append({"requirement": requirement, "status": "缺件", "reason": "归档中没有对应的原件", "next_step": ""})
                continue
            path = self._document_path(evidence)
            if path is None:
                excluded.append({"requirement": requirement, "status": "缺件", "reason": "归档原件暂不可读取", "next_step": ""})
                continue
            included.append({"requirement": requirement, "evidence": evidence, "path": path})
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
            used = set()
            for item in included:
                evidence = item["evidence"]
                name = _safe_zip_name(f"{evidence.title} {evidence.document_number}.pdf" if evidence.document_number else f"{evidence.title}.pdf")
                base, extension = os.path.splitext(name)
                counter = 2
                while name in used:
                    name = f"{base} ({counter}){extension}"
                    counter += 1
                used.add(name)
                archive.write(item["path"], name)
            archive.writestr("资料清单.txt", _document_manifest(inquiry, included, excluded))
        buffer.seek(0)
        response = HttpResponse(buffer.getvalue(), content_type="application/zip")
        response["Content-Disposition"] = f'attachment; filename="documents-{str(inquiry.id)[:8]}.zip"'
        _audit(request, "documents_exported", inquiry, included=len(included), excluded=len(excluded))
        return response

    def _evidence_for(self, requirement, check):
        """Find the archived certificate that backs a requirement."""
        reference = str(check.get("reference", "") or "")
        numbers = [part.strip() for part in re.split(r"[、,，\s]+", reference) if part.strip()]
        for number in numbers:
            cleaned = re.sub(r"\s*第\s*\d+\s*页\s*$", "", number).strip()
            evidence = Evidence.objects.filter(document_number=cleaned).first()
            if evidence:
                return evidence
        if requirement in ("GRS", "RCS 100"):
            return Evidence.objects.filter(kind="GRS / RCS").order_by("id").first()
        if requirement == "OEKO-TEX ECO PASSPORT":
            return Evidence.objects.filter(kind="OEKO-TEX ECO PASSPORT").order_by("id").first()
        if requirement == "LCA":
            return Evidence.objects.filter(kind="LCA").order_by("id").first()
        if requirement == "ISCC PLUS":
            for number in numbers:
                evidence = Evidence.objects.filter(kind="ISCC PLUS", document_number=number).first()
                if evidence:
                    return evidence
        return None

    @action(detail=True, methods=["post"])
    def reply_draft(self, request, pk=None):
        inquiry = self.get_object()
        if not roles.can_edit_inquiry(request.user, inquiry):
            return Response({"detail": "当前账号无权生成此询盘的回复"}, status=403)
        kind = str(request.data.get("kind", "阶段性回复"))
        quote = inquiry.quotes.filter(pk=request.data.get("quote_id")).first() if request.data.get("quote_id") else inquiry.quotes.filter(status="approved").order_by("-revision").first()
        draft, error = build_reply(inquiry, str(request.data.get("language", inquiry.language or "zh")), kind, quote)
        if error:
            return Response({"detail": error}, status=409)
        if inquiry.reply.get("edited") and not request.data.get("regenerate"):
            return Response({"detail": "已编辑的回复不会被重算覆盖；如需重新生成请明确选择", "reply": inquiry.reply}, status=409)
        inquiry.reply = draft
        inquiry.save(update_fields=["reply", "updated_at"])
        return Response(inquiry.reply)

    @action(detail=True, methods=["get"])
    def readiness(self, request, pk=None):
        """Tell the seller what is still missing before this inquiry can be answered or quoted."""
        inquiry = self.get_object()
        return Response(_readiness_payload(inquiry, request.user))

    @action(detail=True, methods=["get", "post"], url_path="todos")
    def todos(self, request, pk=None):
        """The one todo list of the inquiry: the open items first, the finished ones last.

        A POST adds a todo the seller wrote by hand. Such an entry is never closed by the system.
        """
        inquiry = self.get_object()
        if request.method == "POST":
            if not roles.can_edit_inquiry(request.user, inquiry):
                return Response({"detail": "当前账号无权在此询盘新增待办"}, status=403)
            title = str(request.data.get("title", "")).strip()
            if not title:
                return Response({"detail": "待办标题不能为空"}, status=400)
            detail = str(request.data.get("detail", "")).strip()
            owner_role = str(request.data.get("owner_role", "")).strip() or "销售"
            task = todos.create_manual(inquiry, title, detail, owner_role, request.user)
            return Response(todos.serialize_todo(task, request.user, inquiry), status=201)
        todos.rebuild(inquiry)
        rows = todos.list_todos(inquiry, request.user)
        return Response({**_todo_payload(rows), "readiness": _readiness_payload(inquiry, request.user)})

    @action(detail=True, methods=["post"], url_path=r"todos/(?P<todo_id>\d+)/complete")
    def complete_todo(self, request, pk=None, todo_id=None):
        """Tick one todo off and apply whatever its link stands for."""
        inquiry = self.get_object()
        task = inquiry.tasks.filter(pk=_todo_id(request, {"todo_id": todo_id})).first()
        if not task:
            return Response({"detail": "待办不存在"}, status=404)
        if not roles.can_close_task(request.user, inquiry, task):
            return Response({"detail": "当前账号无权处理此待办"}, status=403)
        note = str(request.data.get("note", "")).strip()
        with transaction.atomic():
            todos.complete(inquiry, task, request.user, note)
            todos.rebuild(inquiry)
        rows = todos.list_todos(inquiry, request.user)
        return Response({"todo": todos.serialize_todo(task, request.user, inquiry), **_todo_payload(rows), "readiness": _readiness_payload(inquiry, request.user)})

    @action(detail=True, methods=["post"], url_path=r"todos/(?P<todo_id>\d+)/reopen")
    def reopen_todo(self, request, pk=None, todo_id=None):
        """Put a finished todo back into the open list."""
        inquiry = self.get_object()
        task = inquiry.tasks.filter(pk=_todo_id(request, {"todo_id": todo_id})).first()
        if not task:
            return Response({"detail": "待办不存在"}, status=404)
        if not roles.can_close_task(request.user, inquiry, task):
            return Response({"detail": "当前账号无权处理此待办"}, status=403)
        with transaction.atomic():
            todos.reopen(inquiry, task, request.user)
            todos.rebuild(inquiry)
        rows = todos.list_todos(inquiry, request.user)
        return Response({"todo": todos.serialize_todo(task, request.user, inquiry), **_todo_payload(rows), "readiness": _readiness_payload(inquiry, request.user)})

    @action(detail=True, methods=["delete"], url_path=r"todos/(?P<todo_id>\d+)")
    def delete_todo(self, request, pk=None, todo_id=None):
        """Remove a todo the seller wrote by hand."""
        inquiry = self.get_object()
        task = inquiry.tasks.filter(pk=_todo_id(request, {"todo_id": todo_id})).first()
        if not task:
            return Response({"detail": "待办不存在"}, status=404)
        if task.source != "manual":
            return Response({"detail": "只有手工新增的待办可以删除"}, status=400)
        if not roles.can_close_task(request.user, inquiry, task):
            return Response({"detail": "当前账号无权删除此待办"}, status=403)
        todos.delete_manual(inquiry, task)
        rows = todos.list_todos(inquiry, request.user)
        return Response({"deleted": True, **_todo_payload(rows), "readiness": _readiness_payload(inquiry, request.user)})

    @action(detail=True, methods=["post"], permission_classes=[IsAuthenticated])
    def save_reply(self, request, pk=None):
        inquiry = self.get_object()
        if not roles.can_edit_inquiry(request.user, inquiry):
            return Response({"detail": "当前账号无权编辑此回复"}, status=403)
        subject = str(request.data.get("subject", "")).strip()
        body = str(request.data.get("body", "")).strip()
        if not subject or not body:
            return Response({"detail": "邮件主题与正文不能为空"}, status=400)
        inquiry.reply = {**inquiry.reply, "subject": subject, "body": body, "edited": True}
        inquiry.save(update_fields=["reply", "updated_at"])
        return Response(inquiry.reply)

    @action(detail=True, methods=["post"], permission_classes=[IsAuthenticated])
    def received_at(self, request, pk=None):
        """Correct the moment the customer's mail was received; the deadline follows it."""
        inquiry = self.get_object()
        if not roles.can_edit_inquiry(request.user, inquiry):
            return Response({"detail": "当前账号无权修改此询盘的收件时间"}, status=403)
        received = parse_datetime(request.data.get("received_at", ""))
        if not received:
            return Response({"detail": "请填写有效的收件时间"}, status=400)
        if timezone.is_naive(received):
            received = timezone.make_aware(received)
        due = received + timedelta(hours=inquiry.response_hours)
        with transaction.atomic():
            inquiry.received_at = received
            inquiry.due_at = due
            inquiry.save(update_fields=["received_at", "due_at", "updated_at"])
            inbound = inquiry.messages.filter(direction="inbound")
            for message in inbound:
                message.received_at = received
                message.due_at = due if message.needs_reply else message.due_at
                message.save(update_fields=["received_at", "due_at"])
            _audit(request, "received_at_changed", inquiry, received_at=received.isoformat(), due_at=due.isoformat())
        return Response({"received_at": inquiry.received_at, "due_at": inquiry.due_at, "response_hours": inquiry.response_hours})

    @action(detail=True, methods=["post"], permission_classes=[IsAuthenticated])
    def record_response(self, request, pk=None):
        inquiry = self.get_object()
        if not roles.can_edit_inquiry(request.user, inquiry):
            return Response({"detail": "当前账号无权登记此询盘的实际回复"}, status=403)
        at = parse_datetime(request.data.get("actual_at", ""))
        if not at:
            return Response({"detail": "请选择实际回复时间"}, status=400)
        if timezone.is_naive(at):
            at = timezone.make_aware(at)
        if at > timezone.now() + timedelta(minutes=5):
            return Response({"detail": "实际回复时间不能晚于当前时间"}, status=400)
        kind = str(request.data.get("type", "阶段性回复"))
        if kind not in REPLY_KINDS:
            return Response({"detail": "回复类型无效"}, status=400)
        quote = inquiry.quotes.filter(pk=request.data.get("quote_id")).first() if request.data.get("quote_id") else None
        if kind == "正式报价回复" and not quote_is_sendable(quote):
            return Response({"detail": "正式报价回复必须关联已批准且仍在有效期内的报价版本"}, status=409)
        message = inquiry.messages.filter(pk=request.data.get("message_id")).first() if request.data.get("message_id") else None
        with transaction.atomic():
            record = ResponseRecord.objects.create(inquiry=inquiry, response_type=kind, actual_at=at, quote=quote, message=message, subject=str(request.data.get("subject", inquiry.reply.get("subject", ""))), note=str(request.data.get("note", "")), created_by=request.user)
            if message:
                message.replied_at = at
                message.save(update_fields=["replied_at"])
            else:
                inquiry.messages.filter(direction="inbound", needs_reply=True, replied_at__isnull=True, due_at__isnull=False, due_at__lte=at).update(replied_at=at)
            _audit(request, "response_recorded", inquiry, record=record.id, type=kind)
        return Response({"id": record.id, "actual_at": record.actual_at, "type": record.response_type})

    @action(detail=True, methods=["post"])
    def requirement(self, request, pk=None):
        inquiry = self.get_object()
        if not roles.can_edit_inquiry(request.user, inquiry):
            return Response({"detail": "当前账号无权修改此询盘"}, status=403)
        if int(request.data.get("revision", 0)) != inquiry.revision:
            return Response({"detail": "询盘已更新，请刷新后重试"}, status=409)
        key = request.data.get("key")
        if key not in REQUIREMENT_FIELDS:
            return Response({"detail": "字段名称无效"}, status=400)
        value = request.data.get("value")
        known_codes = set(Product.objects.values_list("code", flat=True))
        if key == "products" and (not isinstance(value, list) or not value or any(code not in known_codes for code in value)):
            return Response({"detail": "产品牌号须为已登记的牌号列表"}, status=400)
        if key == "product_preference" and (not isinstance(value, dict) or not set(value) <= {"primary", "backup"} or not value or any(code not in known_codes for code in value.values())):
            return Response({"detail": "牌号选择须包含首选或备选牌号"}, status=400)
        old = inquiry.requirements.get(key)
        field = {"value": value, "status": "confirmed", "source_message": old.get("source_message") if old else None, "source_span": "人工确认"}
        with transaction.atomic():
            inquiry.requirements[key] = field
            inquiry.revision += 1
            inquiry.save()
            InquiryRevision.objects.create(inquiry=inquiry, revision=inquiry.revision, field=key, action="人工确认", previous=old, current=field, source_span="人工确认", actor=request.user)
            _invalidate(inquiry, f"需求字段「{FIELD_LABELS.get(key, (key, key))[1]}」已人工修正", field=key)
            _audit(request, "requirement_confirmed", inquiry, field=key)
            todos.rebuild(inquiry)
        return Response({"revision": inquiry.revision, "requirements": inquiry.requirements})

    @action(detail=True, methods=["post"])
    def link_customer(self, request, pk=None):
        inquiry = self.get_object()
        if not roles.can_edit_inquiry(request.user, inquiry):
            return Response({"detail": "当前账号无权关联客户"}, status=403)
        customer = Customer.objects.filter(pk=request.data.get("customer_id")).first()
        if not customer:
            return Response({"detail": "客户档案不存在"}, status=404)
        if inquiry.customer_id and inquiry.customer_id != customer.id and not str(request.data.get("reason", "")).strip():
            return Response({"detail": "更换客户档案须填写原因"}, status=409)
        inquiry.customer = customer
        inquiry.customer_name = customer.name
        inquiry.save(update_fields=["customer", "customer_name", "updated_at"])
        inquiry.tasks.filter(title=todos.CUSTOMER_TITLE, status="open").update(status="closed")
        _audit(request, "customer_linked", inquiry, customer=customer.id)
        todos.rebuild(inquiry)
        return Response({"customer": {"id": customer.id, "name": customer.name, "industry": customer.industry}})

    @action(detail=True, methods=["post"])
    def confirm_requirements(self, request, pk=None):
        """Confirm every extracted requirement field as it stands, in one step."""
        inquiry = self.get_object()
        if not roles.can_edit_inquiry(request.user, inquiry):
            return Response({"detail": "当前账号无权修改此询盘"}, status=403)
        if int(request.data.get("revision", 0)) != inquiry.revision:
            return Response({"detail": "询盘已更新，请刷新后重试"}, status=409)
        requested = request.data.get("fields")
        wanted = [key for key in (requested if isinstance(requested, list) else CONFIRMABLE_FIELDS) if key in REQUIREMENT_FIELDS]
        keys = [key for key in wanted if key in inquiry.requirements]
        skipped = [key for key in wanted if key not in inquiry.requirements]
        changed = []
        with transaction.atomic():
            for key in keys:
                old = inquiry.requirements[key]
                if old.get("status") in ("confirmed", "confirmed_fact"):
                    continue
                field = {**old, "status": "confirmed", "source_span": old.get("source_span") or "人工确认"}
                inquiry.requirements[key] = field
                InquiryRevision.objects.create(inquiry=inquiry, revision=inquiry.revision + 1, field=key, action="人工确认", previous=old, current=field, source_span="人工确认", actor=request.user)
                changed.append(key)
            if changed:
                inquiry.revision += 1
                inquiry.save()
                inquiry.quotes.filter(status__in=["draft", "pending", "returned"]).update(recheck_required=True, recheck_reason="需求字段已确认，请重新试算")
                _audit(request, "requirements_confirmed", inquiry, fields=changed)
            todos.rebuild(inquiry)
        return Response({"revision": inquiry.revision, "confirmed": changed, "skipped": skipped, "requirements": inquiry.requirements})

    @action(detail=True, methods=["post"])
    def claim_decision(self, request, pk=None):
        inquiry = self.get_object()
        key = (request.data.get("kind"), request.data.get("statement"), request.data.get("source_message"))
        claim = next((item for item in (inquiry.claims or []) if (item.get("kind"), item.get("statement"), item.get("source_message")) == tuple(key)), None)
        if claim is None:
            return Response({"detail": "该条目不存在，请刷新后重试"}, status=404)
        if not roles.can_decide_claim(request.user, inquiry, claim):
            return Response({"detail": "当前账号无权处理此条目"}, status=403)
        resolved = bool(request.data.get("resolved"))
        note = str(request.data.get("note", "")).strip()
        if resolved and not note:
            note = "已核对邮件内容与归档资料"
        with transaction.atomic():
            resolve_claim(inquiry, tuple(key), resolved, note, request.user.username, timezone.now().isoformat())
            _audit(request, "claim_decided", inquiry, kind=key[0], resolved=resolved)
            todos.rebuild(inquiry)
        return Response({"claims": inquiry.claims})

    @action(detail=True, methods=["post"])
    def review_task(self, request, pk=None):
        inquiry = self.get_object()
        task = inquiry.tasks.filter(pk=request.data.get("task_id")).first()
        if not task:
            return Response({"detail": "复核任务不存在"}, status=404)
        if not roles.can_close_task(request.user, inquiry, task):
            return Response({"detail": "当前账号无权处理此任务"}, status=403)
        status = str(request.data.get("status", "closed"))
        if status not in ("open", "closed"):
            return Response({"detail": "任务状态无效"}, status=400)
        reason = str(request.data.get("reason", "")).strip()
        if status == "closed" and not reason:
            reason = "已处理并核对"
        task.status = status
        task.return_reason = reason
        task.save(update_fields=["status", "return_reason", "updated_at"])
        return Response({"id": task.id, "status": task.status})

    @action(detail=True, methods=["post"])
    def negotiation(self, request, pk=None):
        inquiry = self.get_object()
        if not roles.can_edit_inquiry(request.user, inquiry):
            return Response({"detail": "当前账号无权确认议价事件"}, status=403)
        event = inquiry.negotiations.filter(pk=request.data.get("event_id")).first()
        if not event:
            return Response({"detail": "议价事件不存在"}, status=404)
        event.confirmed = True
        event.confirmed_by = request.user
        event.event_type = str(request.data.get("event_type", event.event_type))
        event.reason = str(request.data.get("reason", event.reason))
        event.save()
        return Response({"id": event.id, "confirmed": True})

    @action(detail=True, methods=["get"])
    def customer_history(self, request, pk=None):
        inquiry = self.get_object()
        year = request.query_params.get("year")
        return Response(customer_history(inquiry, int(year) if year and year.isdigit() else None))


class ProductViewSet(viewsets.ReadOnlyModelViewSet):
    queryset = Product.objects.all().order_by("code")
    serializer_class = ProductSerializer
    lookup_field = "code"

    @action(detail=True, methods=["get"])
    def evidence(self, request, code=None):
        product = self.get_object()
        rows = [item for item in Evidence.objects.prefetch_related("scopes").order_by("kind", "title") if not item.product_codes or product.code in item.product_codes]
        return Response(EvidenceSerializer(rows, many=True).data)

    @action(detail=True, methods=["get", "post"])
    def specifications(self, request, code=None):
        """Return one row per indicator with the Chinese and English names side by side."""
        product = self.get_object()
        if request.method == "POST":
            return self._add_specification(request, product)
        rows = [_specification_view(entry) for entry in _specification_entries(product)]
        return Response({"product_code": product.code, "rows": rows})

    @action(detail=True, methods=["get"], url_path=r"specifications/(?P<spec_id>\d+)")
    def specification_detail(self, request, code=None, spec_id=None):
        """Say exactly what is wrong with one indicator and how to make the two versions equal."""
        product = self.get_object()
        entry = _specification_entry(product, spec_id)
        if entry is None:
            return Response({"detail": "该技术指标不存在或不属于本产品"}, status=404)
        zh, en = entry["zh"], entry["en"]
        pages_zh = [image for image in [_page_image(zh.evidence, entry["page"])] if image] if zh else []
        pages_en = [image for image in [_page_image(en.evidence, entry["page"])] if image] if en else []
        return Response({
            "product_code": product.code,
            "spec_id": (zh or en).id,
            "status": _specification_view(entry)["status"],
            "status_label": _specification_view(entry)["status_label"],
            "zh": _specification_side(zh),
            "en": _specification_side(en),
            "diffs": _specification_diffs(zh, en),
            "pages": pages_zh + pages_en,
            "pages_zh": pages_zh,
            "pages_en": pages_en,
            "page": entry["page"],
        })

    @action(detail=True, methods=["post"], url_path=r"specifications/(?P<spec_id>\d+)/align")
    def specification_align(self, request, code=None, spec_id=None):
        """Copy the chosen fields from one language into the other so both versions match."""
        product = self.get_object()
        if not roles.can_review_evidence(request.user):
            return Response({"detail": "仅经理或认证、质量负责人可修正技术指标"}, status=403)
        entry = _specification_entry(product, spec_id)
        if entry is None:
            return Response({"detail": "该技术指标不存在或不属于本产品"}, status=404)
        zh, en = entry["zh"], entry["en"]
        if not zh or not en:
            return Response({"detail": "只有单边记录，无法对齐中英两版"}, status=400)
        source = str(request.data.get("source", "en")).strip().lower()
        if source not in ("zh", "en"):
            return Response({"detail": "请指明以哪一版为准"}, status=400)
        fields = [name for name in (request.data.get("fields") or []) if name in dict(SPEC_FIELDS)]
        if not fields:
            return Response({"detail": "请选择要对齐的字段"}, status=400)
        target = zh if source == "en" else en
        other = en if source == "en" else zh
        for name in fields:
            setattr(target, name, getattr(other, name))
        bounds = parse_bounds(target.standard)
        if bounds:
            target.lower = bounds.get("lower")
            target.upper = bounds.get("upper")
            target.lower_inclusive = bounds.get("lower_inclusive", True)
            target.upper_inclusive = bounds.get("upper_inclusive", True)
        if Specification.objects.filter(product=product, language=target.language, item=target.item, evidence_id=target.evidence_id).exclude(pk=target.pk).exists():
            return Response({"detail": f"对齐后「{target.item}」与同语言同资料下的另一行重复，请先修改重复行再对齐"}, status=400)
        target.save()
        refreshed = _specification_entry(product, (zh or en).id)
        view = _specification_view(refreshed)
        _audit(request, "specification_aligned", product_code=product.code, spec_id=(zh or en).id, fields=fields, source=source)
        return Response({
            "spec_id": (zh or en).id,
            "status": view["status"],
            "status_label": view["status_label"],
            "zh": _specification_side(refreshed["zh"]),
            "en": _specification_side(refreshed["en"]),
        })

    def _add_specification(self, request, product):
        """Add one indicator to the technical data sheet of this product."""
        if not roles.can_review_evidence(request.user):
            return Response({"detail": "仅经理或认证、质量负责人可新增技术指标"}, status=403)
        language = str(request.data.get("language", "zh")).strip().lower()
        if language not in ("zh", "en"):
            return Response({"detail": "语言只能是 zh 或 en"}, status=400)
        item = str(request.data.get("item", "")).strip()
        if not item:
            return Response({"detail": "请填写指标名称"}, status=400)
        evidence_id = request.data.get("evidence_id")
        evidence = Evidence.objects.filter(pk=evidence_id).first() if evidence_id else None
        if evidence_id and not evidence:
            return Response({"detail": "所选资料不存在"}, status=404)
        if evidence is None:
            evidence = _product_tds_evidence(product, language)
        standard = str(request.data.get("standard", "")).strip()
        bounds = parse_bounds(standard)
        row = Specification.objects.create(
            product=product,
            evidence=evidence,
            language=language,
            item=item,
            unit=str(request.data.get("unit", "")).strip(),
            standard=standard,
            test_method=str(request.data.get("test_method", "")).strip(),
            page=int(request.data.get("page") or 1),
            lower=bounds.get("lower") if bounds else None,
            upper=bounds.get("upper") if bounds else None,
            lower_inclusive=bounds.get("lower_inclusive", True) if bounds else True,
            upper_inclusive=bounds.get("upper_inclusive", True) if bounds else True,
        )
        _audit(request, "specification_added", product_code=product.code, spec_id=row.id, language=language, item=item)
        return Response({
            "id": row.id,
            "language": row.language,
            "item": row.item,
            "unit": row.unit,
            "standard": row.standard,
            "test_method": row.test_method,
            "page": row.page,
            "evidence_id": row.evidence_id,
        }, status=201)

    @action(detail=True, methods=["get", "post"])
    def price_history(self, request, code=None):
        """Every recorded deal for this product code, with the source it came from."""
        product = self.get_object()
        if request.method == "POST":
            return self._add_price_history(request, product)
        lines = OrderLine.objects.filter(product_code=product.code).select_related("order", "order__customer").order_by("-order__ordered_at")
        rows = [_price_history_row(line.order, line) for line in lines]
        prices = [Decimal(line.unit_price_cny_kg) for line in lines if line.unit_price_cny_kg is not None and line.order.source_ref]
        stats = {"count": len(prices), "median_cny_kg": None, "min_cny_kg": None, "max_cny_kg": None}
        if prices:
            ordered = sorted(prices)
            middle = len(ordered) // 2
            median = ordered[middle] if len(ordered) % 2 else (ordered[middle - 1] + ordered[middle]) / 2
            stats.update(median_cny_kg=str(median.quantize(Decimal("0.0001"))), min_cny_kg=str(ordered[0]), max_cny_kg=str(ordered[-1]))
        return Response({"product_code": product.code, "orders": rows, "stats": stats})

    def _add_price_history(self, request, product):
        """Record one deal so the reference prices stay complete."""
        number = str(request.data.get("order_number", "")).strip()
        if not number:
            return Response({"detail": "请填写订单号"}, status=400)
        if Order.objects.filter(number=number).exists():
            return Response({"detail": f"订单号 {number} 已存在"}, status=400)
        customer_name = str(request.data.get("customer", "")).strip() or "未登记客户"
        customer, _ = Customer.objects.get_or_create(name=customer_name)
        code = str(request.data.get("product_code", "")).strip().upper() or product.code
        try:
            monthly_tons = Decimal(str(request.data.get("monthly_tons"))) if request.data.get("monthly_tons") not in (None, "") else None
        except (InvalidOperation, TypeError, ValueError):
            return Response({"detail": "月采购量不是有效数字"}, status=400)
        try:
            unit_price = Decimal(str(request.data.get("unit_price_cny_kg"))) if request.data.get("unit_price_cny_kg") not in (None, "") else None
        except (InvalidOperation, TypeError, ValueError):
            return Response({"detail": "成交价不是有效数字"}, status=400)
        ordered_at = parse_date(str(request.data.get("ordered_at", "")).strip()) if request.data.get("ordered_at") else None
        with transaction.atomic():
            order = Order.objects.create(
                number=number,
                customer=customer,
                ordered_at=ordered_at,
                monthly_tons=monthly_tons,
                destination_port=str(request.data.get("destination_port", "")).strip(),
                packaging=str(request.data.get("packaging", "")).strip(),
                trade_term=str(request.data.get("trade_term", "")).strip(),
                payment_terms=str(request.data.get("payment_terms", "")).strip(),
                delivery_window=str(request.data.get("delivery_window", "")).strip(),
                source_ref=str(request.data.get("source_ref", "")).strip(),
            )
            line = OrderLine.objects.create(
                order=order,
                product_code=code,
                unit_price_cny_kg=unit_price,
                certification_requirements=request.data.get("certification_requirements") or [],
            )
            _audit(request, "price_history_added", product_code=code, order_number=number)
        row = _price_history_row(order, line)
        row["created"] = True
        return Response(row, status=201)


SPEC_FIELDS = (("item", "项目"), ("unit", "单位"), ("standard", "产品指标"), ("test_method", "检测方法"))


def _product_tds_evidence(product, language):
    """The technical data sheet of this product in one language."""
    rows = [item for item in Evidence.objects.filter(kind="TDS").order_by("-id") if product.code in (item.product_codes or [])]
    matching = [item for item in rows if (item.language or "zh") == language] or rows
    return max(matching, key=lambda item: item.id) if matching else None


def _specification_entries(product):
    """Pair the Chinese and the English technical data sheet indicator by indicator."""
    rows = Specification.objects.filter(product=product).select_related("evidence").order_by("id")
    documents = {"zh": {}, "en": {}}
    for row in rows:
        documents[row.language if row.language in documents else "zh"].setdefault(row.evidence_id, []).append(row)
    zh_ids = sorted(documents["zh"])
    en_ids = sorted(documents["en"])
    entries = []
    for index in range(max(len(zh_ids), len(en_ids))):
        zh_doc = documents["zh"].get(zh_ids[index]) if index < len(zh_ids) else None
        en_doc = documents["en"].get(en_ids[index]) if index < len(en_ids) else None
        zh_pages = {}
        for row in zh_doc or []:
            zh_pages.setdefault(row.page, []).append(row)
        en_pages = {}
        for row in en_doc or []:
            en_pages.setdefault(row.page, []).append(row)
        for page in sorted(set(zh_pages) | set(en_pages)):
            zh_rows = zh_pages.get(page, [])
            en_rows = en_pages.get(page, [])
            for position in range(max(len(zh_rows), len(en_rows))):
                entries.append({
                    "zh": zh_rows[position] if position < len(zh_rows) else None,
                    "en": en_rows[position] if position < len(en_rows) else None,
                    "page": page,
                })
    return entries


def _specification_entry(product, spec_id):
    """The merged row that the given specification id belongs to."""
    try:
        wanted = int(spec_id)
    except (TypeError, ValueError):
        return None
    for entry in _specification_entries(product):
        for row in (entry["zh"], entry["en"]):
            if row is not None and row.pk == wanted:
                return entry
    return None


def _diff_fields(zh, en):
    """The fields in which the two versions say different things."""
    if not zh or not en:
        return []
    return [name for name, _ in SPEC_FIELDS if not _same_value(getattr(zh, name, ""), getattr(en, name, ""))]


def _specification_view(entry):
    """One merged indicator as the interface shows it."""
    zh, en = entry["zh"], entry["en"]
    base = zh or en
    same_standard = bool(zh and en and _same_value(zh.standard, en.standard))
    same_method = bool(zh and en and _same_value(zh.test_method, en.test_method))
    if zh and en and same_standard and same_method:
        status, status_label = "一致", "中英一致"
    elif zh and en:
        status, status_label = "差异", "中英有差异"
    else:
        status, status_label = "单边", "仅有中文" if zh else "仅有英文"
    return {
        "spec_id": base.id,
        "item": zh.item if zh else en.item,
        "item_en": en.item if en else "",
        "unit": base.unit,
        "standard": base.standard,
        "standard_en": en.standard if en and not same_standard else "",
        "test_method": base.test_method,
        "test_method_en": en.test_method if en and not same_method else "",
        "page": entry["page"],
        "status": status,
        "status_label": status_label,
        "evidence_id": base.evidence_id,
        "evidence_id_en": en.evidence_id if en else None,
        "evidence_id_zh": zh.evidence_id if zh else None,
        "document_title": base.evidence.title if base.evidence else "",
        "diff_fields": _diff_fields(zh, en),
        "has_diff": status != "一致",
    }


def _specification_side(row):
    """One language version of an indicator."""
    if row is None:
        return None
    return {
        "id": row.id,
        "item": row.item,
        "unit": row.unit,
        "standard": row.standard,
        "test_method": row.test_method,
        "page": row.page,
        "evidence_id": row.evidence_id,
        "evidence_title": row.evidence.title if row.evidence else "",
    }


def _specification_diffs(zh, en):
    """Say what is wrong in every field and how to make the two versions equal."""
    if not zh or not en:
        return []
    diffs = []
    for name, label in SPEC_FIELDS:
        left = getattr(zh, name, "")
        right = getattr(en, name, "")
        if _same_value(left, right):
            continue
        diffs.append({
            "field": name,
            "label": label,
            "zh": left,
            "en": right,
            "kind": _diff_kind(name, left, right),
            "note": _diff_note(name, label, left, right),
            "suggestion": _diff_suggestion(name, left, right),
        })
    return diffs


def _diff_kind(name, left, right):
    """Tell apart a wrong number, a wrong unit, a wrong name and plain wording."""
    if name == "unit":
        return "unit"
    if name == "item":
        return "name"
    if name == "standard":
        left_bounds = parse_bounds(left)
        right_bounds = parse_bounds(right)
        if left_bounds and right_bounds:
            return "standard"
    return "text"


def _diff_note(name, label, left, right):
    """One Chinese sentence that says what is wrong and how to fix it."""
    if name == "standard":
        return f"中文写「{left}」，英文写「{right}」，两版的{label}数值不一致，属于产品指标本身冲突，须核对原件并更正为同一个值。"
    if name == "unit":
        return f"中文写「{left}」，英文写「{right}」，{label}写法不一致，须统一成同一个单位。"
    if name == "item":
        return f"中文写「{left}」，英文写「{right}」，两版指同一指标，属于表述差异；如需完全一致，可把中文改为英文原文。"
    return f"中文写「{left}」，英文写「{right}」，两版{label}表述不一致，属于措辞差异；如需完全一致，可把中文改为英文原文。"


def _diff_suggestion(name, left, right):
    """Which side to copy from so the two versions become equal."""
    if name == "standard" and parse_bounds(left) and parse_bounds(right):
        return "manual"
    if not right:
        return "zh"
    if not left:
        return "en"
    return "en"


def _page_image(evidence, page):
    """The original page as an image so the reader can eyeball it."""
    if not evidence or not evidence.source_ref:
        return None
    root = PRIVATE_ROOT if evidence.storage == "private" else SOURCE_ROOT
    target = (root / evidence.source_ref).resolve()
    if root.resolve() not in target.parents or not target.is_file() or target.suffix.lower() != ".pdf":
        return None
    try:
        images = render_pages(target, page, page)
    except Exception:
        return None
    return "data:image/jpeg;base64," + images[0] if images else None


def _price_history_row(order, line):
    """One recorded deal in the shape the card shows."""
    reasons = []
    if line.unit_price_cny_kg is None:
        reasons.append("成交价未记录")
    if not order.source_ref:
        reasons.append("缺原件出处")
    return {
        "order_number": order.number,
        "ordered_at": order.ordered_at,
        "customer": order.customer.name if order.customer_id else "",
        "monthly_tons": order.monthly_tons,
        "unit_price_cny_kg": line.unit_price_cny_kg,
        "trade_term": order.trade_term,
        "destination_port": order.destination_port,
        "packaging": order.packaging,
        "payment_terms": order.payment_terms,
        "certification_requirements": line.certification_requirements,
        "comparable": not reasons,
        "excluded_reason": "；".join(reasons),
        "source": order.source_ref or "客户订单",
    }


def _same_value(left, right):
    from .specs import normalize

    return normalize(left) == normalize(right)


class EvidenceViewSet(viewsets.ReadOnlyModelViewSet):
    queryset = Evidence.objects.all().prefetch_related("scopes").order_by("kind", "title")
    serializer_class = EvidenceSerializer

    def get_queryset(self):
        queryset = super().get_queryset()
        code = self.request.query_params.get("product", "")
        kind = self.request.query_params.get("kind", "")
        if kind:
            queryset = queryset.filter(kind=kind)
        if code:
            queryset = [item for item in queryset if not item.product_codes or code in item.product_codes]
        return queryset

    def _path(self, item):
        root = PRIVATE_ROOT if item.storage == "private" else SOURCE_ROOT
        target = (root / item.source_ref).resolve()
        if root.resolve() not in target.parents or not target.is_file():
            return None
        return target

    @action(detail=True, methods=["get"])
    def preview(self, request, pk=None):
        item = self.get_object()
        target = self._path(item)
        if target is None:
            return Response({"detail": "资料不可用"}, status=404)
        if target.suffix.lower() != ".pdf":
            return Response({"detail": "当前文件类型不支持预览"}, status=415)
        total = page_count(target)
        first = max(int(request.query_params.get("page", 1) or 1), 1)
        last = min(int(request.query_params.get("last", first + 7) or first + 7), total)
        images = ["data:image/jpeg;base64," + image for image in render_pages(target, first, last)]
        return Response({"title": item.title, "document_number": item.document_number, "page_count": total, "first_page": first, "last_page": last, "pages": images})

    @action(detail=True, methods=["post"], permission_classes=[IsAuthenticated])
    def mark_reviewed(self, request, pk=None):
        if not roles.can_review_evidence(request.user):
            return Response({"detail": "仅经理或认证、质量负责人可登记证据核验"}, status=403)
        item = self.get_object()
        if "reviewed" in request.data and not _as_bool(request.data.get("reviewed")):
            with transaction.atomic():
                item.reviewed = False
                item.reviewed_by = None
                item.reviewed_at = None
                item.review_conclusion = ""
                item.save(update_fields=["reviewed", "reviewed_by", "reviewed_at", "review_conclusion"])
                _audit(request, "evidence_review_reset", evidence_id=item.id, document_number=item.document_number)
            return Response({"id": item.id, "reviewed": False, "conclusion": ""})
        conclusion = str(request.data.get("conclusion", "")).strip()
        if not conclusion:
            conclusion = "已核对原件，与归档资料一致"
        if item.reviewed and item.review_conclusion == conclusion:
            return Response({"id": item.id, "reviewed": True, "conclusion": conclusion})
        with transaction.atomic():
            item.reviewed = True
            item.reviewed_by = request.user
            item.reviewed_at = timezone.now()
            item.review_conclusion = conclusion
            item.save(update_fields=["reviewed", "reviewed_by", "reviewed_at", "review_conclusion"])
            inquiries = Inquiry.objects.filter(checks__evidence=item).distinct()
            for inquiry in inquiries:
                inquiry.checks.filter(evidence=item).update(stale=True)
                inquiry.quotes.filter(status__in=["draft", "pending"]).update(recheck_required=True, recheck_reason=f"{item.title} 已完成档案核验，须重新试算")
            _audit(request, "evidence_reviewed", evidence_id=item.id, document_number=item.document_number)
        return Response({"id": item.id, "reviewed": True, "conclusion": conclusion})

    @action(detail=False, methods=["post"], permission_classes=[IsAuthenticated])
    def archive(self, request):
        if not roles.is_manager(request.user) and not roles.is_certification(request.user):
            return Response({"detail": "仅经理或认证负责人可归档证据"}, status=403)
        upload = request.FILES.get("file")
        if not upload or upload.size > 20 * 1024 * 1024 or not upload.name.lower().endswith(".pdf"):
            return Response({"detail": "仅支持 20 MB 以内的 PDF 文件"}, status=400)
        title = str(request.data.get("title", "")).strip()
        kind = str(request.data.get("kind", "")).strip()
        if not title or not kind:
            return Response({"detail": "请填写资料标题与类型"}, status=400)
        content = upload.read()
        digest = hashlib.sha256(content).hexdigest()
        existing = Evidence.objects.filter(fingerprint=digest).first()
        if existing:
            return Response(EvidenceSerializer(existing).data, status=200)
        PRIVATE_ROOT.mkdir(parents=True, exist_ok=True)
        name = f"{digest[:24]}.pdf"
        (PRIVATE_ROOT / name).write_bytes(content)
        item = Evidence.objects.create(
            title=title,
            kind=kind,
            document_number=str(request.data.get("document_number", "")).strip(),
            site=str(request.data.get("site", "")).strip(),
            summary=str(request.data.get("summary", "")).strip(),
            limitations=str(request.data.get("limitations", "")).strip(),
            scope=str(request.data.get("scope", "")).strip(),
            issuer=str(request.data.get("issuer", "")).strip(),
            language=str(request.data.get("language", "")).strip() or "zh",
            product_codes=[code.strip().upper() for code in str(request.data.get("product_codes", "")).split(",") if code.strip()],
            valid_from=parse_date(str(request.data.get("valid_from", "")).strip()) if request.data.get("valid_from") else None,
            valid_to=parse_date(request.data.get("valid_to", "")) if request.data.get("valid_to") else None,
            issued_at=parse_date(str(request.data.get("issued_at", "")).strip()) if request.data.get("issued_at") else None,
            source_ref=name,
            storage="private",
            fingerprint=digest,
        )
        _audit(request, "evidence_archived", evidence_id=item.id)
        return Response(EvidenceSerializer(item).data, status=201)

    @action(detail=False, methods=["post"], url_path="parse", permission_classes=[IsAuthenticated])
    def parse_document(self, request):
        """Read a certificate and suggest the fields a person still has to check."""
        upload = request.FILES.get("file")
        if not upload or upload.size > 20 * 1024 * 1024 or not upload.name.lower().endswith(".pdf"):
            return Response({"detail": "仅支持 20 MB 以内的 PDF 文件"}, status=400)
        content = upload.read()
        with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as handle:
            handle.write(content)
            temporary = handle.name
        try:
            payload = recognize(temporary)
        finally:
            try:
                os.unlink(temporary)
            except OSError:
                pass
        payload["file_name"] = upload.name
        return Response(payload)


class CustomerViewSet(viewsets.ReadOnlyModelViewSet):
    queryset = Customer.objects.prefetch_related("orders__lines", "contacts").all().order_by("name")
    serializer_class = CustomerSerializer

    def get_queryset(self):
        query = self.request.query_params.get("q", "")
        return super().get_queryset().filter(Q(name__icontains=query) | Q(industry__icontains=query) | Q(market__icontains=query)) if query else super().get_queryset()

    @action(detail=True, methods=["get"])
    def profile(self, request, pk=None):
        customer = self.get_object()
        inquiries = customer.inquiries.all().order_by("-updated_at")
        if not roles.is_manager(request.user):
            inquiries = inquiries.filter(owner=request.user)
        rows = []
        for inquiry in inquiries:
            quotes = list(inquiry.quotes.order_by("-revision")[:1])
            rows.append({
                "id": str(inquiry.id),
                "subject": inquiry.subject,
                "status": inquiry.status,
                "products": (inquiry.requirements.get("products") or {}).get("value", []),
                "updated_at": inquiry.updated_at,
                "quote_count": inquiry.quotes.count(),
                "latest_quote": {"revision": quotes[0].revision, "status": quotes[0].status, "quote_number": quotes[0].quote_number} if quotes else None,
            })
        return Response({"customer": CustomerSerializer(customer).data, "inquiries": rows})


class KnowledgeViewSet(viewsets.ModelViewSet):
    queryset = KnowledgeEntry.objects.all().order_by("category", "title")
    serializer_class = KnowledgeEntrySerializer

    def get_queryset(self):
        queryset = super().get_queryset()
        if not roles.is_manager(self.request.user):
            queryset = queryset.filter(status="published")
        query = self.request.query_params.get("q", "")
        if query:
            queryset = queryset.filter(Q(title__icontains=query) | Q(body__icontains=query))
        return queryset

    def perform_create(self, serializer):
        if not roles.is_manager(self.request.user):
            from rest_framework.exceptions import PermissionDenied

            raise PermissionDenied("仅经理可新建知识条目")
        serializer.save(reviewed_by=self.request.user)

    @action(detail=True, methods=["post"])
    def publish(self, request, pk=None):
        if not roles.is_manager(request.user):
            return Response({"detail": "仅经理可发布知识条目"}, status=403)
        entry = self.get_object()
        if not entry.source_refs:
            return Response({"detail": "发布前须登记来源引用"}, status=400)
        entry.status = "published"
        entry.reviewed_by = request.user
        entry.version += 1
        entry.save()
        return Response(KnowledgeEntrySerializer(entry).data)


class MarketSnapshotViewSet(viewsets.ModelViewSet):
    queryset = MarketSnapshot.objects.all().order_by("-fetched_at")
    serializer_class = MarketSnapshotSerializer

    def get_queryset(self):
        if not roles.is_manager(self.request.user):
            from rest_framework.exceptions import PermissionDenied

            raise PermissionDenied("仅经理可查看市场数据")
        queryset = super().get_queryset()
        kind = self.request.query_params.get("kind", "")
        return queryset.filter(kind=kind) if kind else queryset

    def create(self, request, *args, **kwargs):
        if not roles.is_manager(request.user):
            return Response({"detail": "仅经理可录入市场数据"}, status=403)
        reason = str(request.data.get("override_reason", "")).strip()
        if not reason:
            reason = "手工录入"
        status = str(request.data.get("status", "active"))
        if status not in ("active", "unknown", "expired", "failed"):
            return Response({"detail": "状态无效"}, status=400)
        value = request.data.get("value")
        if status == "active":
            try:
                value = Decimal(str(value))
            except (InvalidOperation, TypeError):
                return Response({"detail": "有效记录须填写数值"}, status=400)
            if value < 0:
                return Response({"detail": "数值不能为负"}, status=400)
        else:
            value = None
        key = str(request.data.get("key", "")).strip()
        if not key:
            return Response({"detail": "请填写记录标识"}, status=400)
        snapshot = MarketSnapshot.objects.create(
            key=key,
            kind=str(request.data.get("kind", "")),
            provider=str(request.data.get("provider", "手工录入")),
            currency=str(request.data.get("currency", "CNY")),
            unit=str(request.data.get("unit", "")),
            value=value,
            published_at=parse_datetime(request.data.get("published_at", "")) if request.data.get("published_at") else None,
            valid_until=parse_datetime(request.data.get("valid_until", "")) if request.data.get("valid_until") else None,
            scope=request.data.get("scope") or {},
            includes=request.data.get("includes") or [],
            status=status,
            is_manual=True,
            override_reason=reason,
            note=str(request.data.get("note", "")),
            source_ref=str(request.data.get("source_ref", "")),
            entered_by=request.user,
        )
        _audit(request, "market_snapshot_created", key=key, status=status)
        return Response(MarketSnapshotSerializer(snapshot).data, status=201)


class PriceViewSet(viewsets.ReadOnlyModelViewSet):
    queryset = PriceTier.objects.all()
    serializer_class = PriceTierSerializer

    def get_queryset(self):
        if not roles.is_manager(self.request.user):
            from rest_framework.exceptions import PermissionDenied

            raise PermissionDenied("仅经理可查看价表")
        queryset = super().get_queryset()
        year = self.request.query_params.get("year", "")
        code = self.request.query_params.get("product", "")
        if year.isdigit():
            queryset = queryset.filter(year=int(year))
        if code:
            queryset = queryset.filter(product_code=code)
        return queryset

    @action(detail=False, methods=["get"])
    def versions(self, request):
        return Response(PriceVersionSerializer(PriceVersion.objects.all().order_by("year"), many=True).data)

    @action(detail=False, methods=["post"])
    def confirm_version(self, request):
        if not roles.is_manager(request.user):
            return Response({"detail": "仅经理可确认价表生效"}, status=403)
        version = PriceVersion.objects.filter(year=request.data.get("year")).first()
        if not version:
            return Response({"detail": "价表年份不存在"}, status=404)
        version.status = "active"
        version.confirmed_by = request.user
        version.confirmed_at = timezone.now()
        version.save()
        return Response(PriceVersionSerializer(version).data)

    @action(detail=False, methods=["get"])
    def source(self, request):
        """Download the original price workbook the imported tiers came from."""
        year = request.query_params.get("year", "")
        version = PriceVersion.objects.filter(year=year).first()
        if not version or not version.source_ref:
            return Response({"detail": "该年份没有登记原始文件"}, status=404)
        root = Path(settings.BASE_DIR).parent / "source-materials" / "data"
        target = (root / version.source_ref).resolve()
        if root.resolve() not in target.parents or not target.is_file():
            return Response({"detail": "原始文件不可用"}, status=404)
        response = HttpResponse(target.read_bytes(), content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
        response["Content-Disposition"] = f'attachment; filename="price-table-{year}.xlsx"'
        return response


class QualityIssueViewSet(viewsets.ReadOnlyModelViewSet):
    queryset = QualityIssue.objects.all().order_by("-created_at")
    serializer_class = QualityIssueSerializer

    def get_queryset(self):
        if not roles.is_manager(self.request.user):
            from rest_framework.exceptions import PermissionDenied

            raise PermissionDenied("仅经理可查看数据质量问题")
        return super().get_queryset()

    @action(detail=True, methods=["post"])
    def resolve(self, request, pk=None):
        if not roles.is_manager(request.user):
            return Response({"detail": "仅经理可关闭数据质量问题"}, status=403)
        issue = self.get_object()
        conclusion = str(request.data.get("conclusion", "")).strip()
        if len(conclusion) < 4:
            return Response({"detail": "请填写处理结论"}, status=400)
        issue.status = "closed"
        issue.conclusion = conclusion
        issue.save(update_fields=["status", "conclusion"])
        return Response(QualityIssueSerializer(issue).data)


@api_view(["GET"])
@permission_classes([AllowAny])
def company(request):
    """Return the company identity shown in the interface and written on the quotation.

    The login page renders the brand before a session exists, so this endpoint is
    public on purpose. It only exposes the name, tagline and mail signature.
    """
    profile = company_profile()
    return Response({
        "name": profile.get("name", ""),
        "tagline": profile.get("tagline", ""),
        "signature_zh": profile.get("signature_zh", ""),
        "signature_en": profile.get("signature_en", ""),
    })


@api_view(["GET"])
@permission_classes([IsAuthenticated])
def dashboard(request):
    now = datetime.now(dt_timezone.utc)
    soon = timezone.localdate() + timedelta(days=180)
    inquiries = Inquiry.objects.prefetch_related("messages", "quotes", "tasks").all()
    if not roles.is_manager(request.user):
        inquiries = inquiries.filter(owner=request.user)
    urgent = []
    for inquiry in inquiries.order_by("due_at", "-updated_at")[:100]:
        open_messages = [message for message in inquiry.messages.all() if message.direction == "inbound" and message.needs_reply and not message.replied_at]
        due = min((message.due_at for message in open_messages if message.due_at), default=None)
        late = bool(due and due < now)
        if not open_messages and not inquiry.quotes.exists():
            continue
        latest = inquiry.quotes.order_by("-revision").first()
        open_checks = sum(1 for task in inquiry.tasks.all() if task.status == "open")
        urgent.append({
            "id": str(inquiry.id),
            "reference": inquiry.reference,
            "customer_name": inquiry.customer_name,
            "subject": inquiry.subject,
            "status": inquiry.status,
            "owner_name": inquiry.owner.username if inquiry.owner else "",
            "due_at": due,
            "late": late,
            "open_messages": len(open_messages),
            "products": (inquiry.requirements.get("products") or {}).get("value", []),
            "quote_count": inquiry.quotes.count(),
            "latest_quote_status": latest.status if latest else None,
            "pending_approval": inquiry.quotes.filter(status="pending").count(),
            "open_checks": open_checks,
        })
    tasks = ReviewTask.objects.filter(status="open")
    if not roles.is_manager(request.user):
        tasks = tasks.filter(inquiry__owner=request.user)
    notices = []
    for item in urgent:
        if item["late"]:
            notices.append({"kind": "逾期", "title": f"{item['customer_name']} 已超过响应期限", "detail": item["subject"] or "询盘待回复", "inquiry_id": item["id"]})
        elif item["open_messages"]:
            notices.append({"kind": "待回复", "title": f"{item['customer_name']} 有 {item['open_messages']} 封客户邮件待回复", "detail": item["subject"] or "询盘待回复", "inquiry_id": item["id"]})
        if item["pending_approval"]:
            notices.append({"kind": "待审批", "title": f"{item['customer_name']} 有 {item['pending_approval']} 个报价版本待审批", "detail": item["subject"] or "", "inquiry_id": item["id"]})
    for task in tasks.select_related("inquiry").order_by("-updated_at")[:20]:
        notices.append({"kind": "待办", "title": task.title, "detail": f"{task.inquiry.customer_name} · {task.owner_role}", "inquiry_id": str(task.inquiry_id)})
    kind_order = {"逾期": 0, "待审批": 1, "待回复": 2, "待办": 3}
    notices.sort(key=lambda item: kind_order.get(item["kind"], 9))
    return Response({
        "open_count": len(urgent),
        "urgent": urgent,
        "expiring_evidence": EvidenceSerializer(Evidence.objects.filter(valid_to__isnull=False, valid_to__lte=soon).order_by("valid_to")[:20], many=True).data,
        "review_count": tasks.count(),
        "pending_approval": sum(item["pending_approval"] for item in urgent),
        "customer_count": Customer.objects.count(),
        "order_count": Order_count(),
        "quote_count": Quote.objects.count(),
        "issue_count": QualityIssue.objects.filter(status="open").count(),
        "notices": notices,
    })


def Order_count():
    from django.db.models import Count

    return Customer.objects.aggregate(total=Count("orders"))["total"]


def _quick_accounts():
    if os.getenv("QUICK_LOGIN_ENABLED", "1") != "1":
        return []
    stored = {}
    access_file = Path(settings.BASE_DIR).parent / ".work" / "local-access.txt"
    if access_file.exists():
        parts = access_file.read_text(encoding="utf-8").split()
        stored = dict(zip(parts[0::2], parts[1::2]))
    accounts = []
    for label, username, variable in (("销售业务员", "local-sales", "QUICK_SALES_PASSWORD"), ("销售经理", "local-manager", "QUICK_MANAGER_PASSWORD")):
        password = os.getenv(variable, "") or stored.get(username, "")
        if username and password:
            accounts.append({"label": label, "username": username, "password": password})
    return accounts


@api_view(["GET"])
@permission_classes([AllowAny])
def ai_status(request):
    from dotenv import dotenv_values

    values = dotenv_values(settings.BASE_DIR / ".env")
    configured = bool(os.getenv("SILICONFLOW_API_KEY") or values.get("SILICONFLOW_API_KEY"))
    return Response({"configured": configured, "model": (os.getenv("SILICONFLOW_MODEL") or values.get("SILICONFLOW_MODEL") or "Qwen/Qwen3-8B") if configured else None, "base_url": os.getenv("SILICONFLOW_BASE_URL") or values.get("SILICONFLOW_BASE_URL") or "https://api.siliconflow.cn/v1"})


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def ai_check(request):
    import json
    import urllib.error
    import urllib.request

    from dotenv import dotenv_values

    values = dotenv_values(settings.BASE_DIR / ".env")
    key = os.getenv("SILICONFLOW_API_KEY") or values.get("SILICONFLOW_API_KEY")
    base = (os.getenv("SILICONFLOW_BASE_URL") or values.get("SILICONFLOW_BASE_URL") or "https://api.siliconflow.cn/v1").rstrip("/")
    model = os.getenv("SILICONFLOW_MODEL") or values.get("SILICONFLOW_MODEL") or "Qwen/Qwen3-8B"
    if not key:
        return Response({"ok": False, "message": "未配置密钥，业务检索、计算和模板回复仍可使用"})
    if not base.endswith("/v1"):
        base += "/v1"
    payload = json.dumps({"model": model, "messages": [{"role": "user", "content": "ping"}], "max_tokens": 1}).encode()
    call = urllib.request.Request(base + "/chat/completions", data=payload, headers={"Authorization": "Bearer " + key, "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(call, timeout=12) as response:
            return Response({"ok": response.status == 200, "message": "模型服务可用" if response.status == 200 else "模型服务返回异常状态"})
    except urllib.error.HTTPError as error:
        message = {401: "鉴权失败", 402: "额度不足", 404: "模型不可用", 429: "请求被限流"}.get(error.code, "模型服务返回错误")
        return Response({"ok": False, "message": message})
    except Exception:
        return Response({"ok": False, "message": "连接超时或网络不可达"})


@api_view(["GET", "POST"])
@permission_classes([AllowAny])
def session_view(request):
    if request.method == "GET":
        user = request.user
        return Response({
            "authenticated": user.is_authenticated,
            "username": user.username if user.is_authenticated else None,
            "role": "manager" if roles.is_manager(user) else ("sales" if user.is_authenticated else None),
            "csrfToken": get_token(request),
            "quick_accounts": _quick_accounts(),
        })
    username = str(request.data.get("username", ""))
    password = str(request.data.get("password", ""))
    user = authenticate(request, username=username, password=password)
    if not user:
        return Response({"detail": "账号或密码不正确"}, status=400)
    login(request, user)
    return Response({"authenticated": True, "username": user.username, "role": "manager" if roles.is_manager(user) else "sales", "csrfToken": get_token(request)})


@api_view(["POST"])
@permission_classes([IsAuthenticated])
def logout_view(request):
    logout(request)
    return Response({"authenticated": False})

