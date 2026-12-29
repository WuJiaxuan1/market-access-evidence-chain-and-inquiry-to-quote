import re
from datetime import timedelta
from django.db import transaction

from .evidence_rules import build_checks, refresh_checks, serialize_checks
from .models import AuditEvent, InquiryRevision, Message, NegotiationEvent
from .parsing import detect_negotiation, extract_claims, extract_requirements, fingerprint, merge_field, split_mail
from .pricing import calculate_quote, customer_history, usd_per_kg

__all__ = [
    "add_message",
    "build_checks",
    "calculate_quote",
    "customer_history",
    "evidence_checks",
    "extract_requirements",
    "filter_pending_flags",
    "invalidate",
    "QUOTE_PENDING_FLAGS",
    "refresh_checks",
    "serialize_checks",
    "usd_per_kg",
]

FROM_HEADER = re.compile(r"^\s*\**From\**\s*[:：]\s*(.+)$", re.I | re.M)
PRICE_FIELDS = {"products", "first_order_tons", "monthly_tons", "containers", "packaging", "trade_term", "destination_port", "delivery_window", "payment_terms"}
EVIDENCE_FIELDS = {"products", "certification_and_documents", "certification_hard", "production_site", "alternative_accepted"}
QUOTE_PENDING_FLAGS = (
    "特殊折扣",
    "信用额度",
    "账期",
    "海运费",
    "实时汇率",
    "关税",
    "历史成交价口径",
)


def invalidate(inquiry, reason, supersede_approved=True, field=None):
    """A change to requirements or evidence invalidates earlier conclusions until they are recomputed."""
    if field is not None and field not in PRICE_FIELDS | EVIDENCE_FIELDS:
        return
    if field is not None and field not in PRICE_FIELDS:
        inquiry.quotes.filter(status__in=["draft", "pending", "returned"]).update(recheck_required=True, recheck_reason=reason)
        return
    if supersede_approved:
        inquiry.quotes.filter(status="approved").update(status="superseded", recheck_required=True, recheck_reason=reason)
    inquiry.quotes.filter(status__in=["draft", "pending", "returned"]).update(recheck_required=True, recheck_reason=reason)
    inquiry.checks.update(stale=True)


def filter_pending_flags(values):
    """Keep only the confirmation items a sales rep may tick; order stays stable."""
    if not values:
        return []
    if isinstance(values, str):
        values = [values]
    picked = {str(item).strip() for item in values if str(item).strip()}
    return [flag for flag in QUOTE_PENDING_FLAGS if flag in picked]


def outbound_markers():
    """Sender tokens that mark a pasted mail as one we sent, taken from the controlled data."""
    from .enterprise_data import company_profile

    return [str(marker).lower() for marker in company_profile().get("outbound_markers") or []]


def sender_aliases():
    """Sender name fragments that mean the mail came from us, taken from the controlled data."""
    from .enterprise_data import company_profile

    return [str(alias).lower() for alias in company_profile().get("name_aliases") or []]


def evidence_checks(requirements):
    return build_checks(requirements)


def _is_outbound(body):
    """Direction comes from the sender line when the pasted mail has headers."""
    sender = FROM_HEADER.search(body)
    if sender:
        name = sender.group(1).lower()
        return any(alias in name for alias in sender_aliases())
    lowered = body.lower()
    return any(marker in lowered for marker in outbound_markers())


def is_outbound(body):
    return _is_outbound(body)


def merge_requirements(current, fresh):
    """Merge newly extracted fields into the stored ones and report the changes."""
    merged = dict(current)
    changes = []
    for key, field in fresh.items():
        previous = merged.get(key)
        updated = merge_field(key, previous, field)
        if previous and previous.get("value") == updated.get("value"):
            continue
        changes.append((key, previous, updated))
        merged[key] = updated
    return merged, changes


def rebuild_requirements(inquiry):
    """Recompute the requirement fields from the customer mails in order."""
    rebuilt = {}
    for message in inquiry.messages.filter(direction="inbound").order_by("sequence"):
        new_part, _ = split_mail(message.body)
        rebuilt, _ = merge_requirements(rebuilt, extract_requirements(new_part, message.sequence))
    return rebuilt


def rebuild_claims(inquiry):
    """Recompute the unverified statements from the sales mails in order."""
    claims = []
    for message in inquiry.messages.filter(direction="outbound").order_by("sequence"):
        new_part, _ = split_mail(message.body)
        claims.extend(extract_claims(new_part, message.sequence))
    inquiry.claims = claims
    inquiry.save(update_fields=["claims", "updated_at"])
    return claims


@transaction.atomic
def add_message(inquiry, body, subject="", received_at=None, actor=None, source_ref=""):
    """Append one pasted mail. Sales mails keep their claims but never change customer requirements."""
    body = body.replace("\r\n", "\n").strip()
    digest = fingerprint(body)
    existing = Message.objects.filter(inquiry=inquiry, fingerprint=digest).first()
    if existing:
        return existing, False
    new_part, quoted = split_mail(body)
    sequence = (inquiry.messages.order_by("-sequence").values_list("sequence", flat=True).first() or 0) + 1
    outbound = _is_outbound(body)
    message = Message.objects.create(
        inquiry=inquiry,
        sequence=sequence,
        body=body,
        quoted=quoted,
        subject=subject,
        received_at=received_at,
        fingerprint=digest,
        direction="outbound" if outbound else "inbound",
        source_ref=source_ref,
    )
    inquiry.revision += 1
    events = detect_negotiation(new_part, sequence)
    if not outbound:
        message.needs_reply = True
        if received_at:
            message.due_at = received_at + timedelta(hours=inquiry.response_hours)
        message.save(update_fields=["due_at", "needs_reply"])
    if outbound:
        claims = extract_claims(new_part, sequence)
        if claims:
            inquiry.claims = list(inquiry.claims) + claims
        inquiry.save(update_fields=["revision", "claims", "updated_at"])
        for event in events:
            NegotiationEvent.objects.create(inquiry=inquiry, message=message, event_type=event["event_type"], amount=event.get("amount"), currency=event.get("currency", "CNY"), reason=event.get("source_span", ""), confirmed=False)
        AuditEvent.objects.create(inquiry=inquiry, actor=actor, action="message_added", detail={"sequence": sequence, "direction": "outbound", "claims": len(claims)})
        return message, True
    fresh = extract_requirements(new_part, sequence)
    merged, changes = merge_requirements(inquiry.requirements, fresh)
    for key, previous, updated in changes:
        InquiryRevision.objects.create(inquiry=inquiry, revision=inquiry.revision, message=message, field=key, action="修改" if previous else "新增", previous=previous, current=updated, source_span=updated.get("source_span", ""), actor=actor)
    inquiry.requirements = merged
    if received_at:
        if not inquiry.received_at:
            inquiry.received_at = received_at
        if not inquiry.due_at:
            inquiry.due_at = received_at + timedelta(hours=inquiry.response_hours)
    inquiry.save()
    for event in events:
        NegotiationEvent.objects.create(inquiry=inquiry, message=message, event_type=event["event_type"], amount=event.get("amount"), currency=event.get("currency", "CNY"), reason=event.get("source_span", ""), confirmed=False)
    AuditEvent.objects.create(inquiry=inquiry, actor=actor, action="message_added", detail={"sequence": sequence, "direction": "inbound", "extracted": sorted(fresh)})
    return message, True
