"""One todo list for every pending item of an inquiry.

Every actionable item - a requirement extracted from the customer mail, an
evidence check, a statement in one of our own mails or a note the seller wrote
by hand - is kept in the same ReviewTask table and is published through one
shared contract: a checkbox, a "完成" button and a collapsed section for the
finished entries. The rows are reconciled from the inquiry state, so the
readiness panel and the todo list can never disagree.
"""
import json

from django.utils import timezone

from . import permissions as roles
from .models import InquiryRevision, ReviewTask

LINK_PREFIXES = {
    "requirement": "requirement:",
    "check": "check:",
    "claim": "claim:",
    "customer": "customer:",
    "manual": "manual:",
}
CONFIRMED = ("confirmed", "confirmed_fact")
AUTO_CLOSED = "该项已处理"
CUSTOMER_LINK_KEY = LINK_PREFIXES["customer"] + "link"
CUSTOMER_TITLE = "确认客户档案归属"
LEGACY_TITLES = {
    "attachment_yarn_list": "向客户索取纱线清单附件",
    "lot_number_question": "向客户确认纱线批号与切片批号的对应关系",
}
SOURCE_GROUPS = {
    "requirement": ("readiness", "需求"),
    "check": ("check", "准入"),
    "claim": ("claim", "邮件"),
    "field": ("task", "待办"),
    "customer": ("task", "待办"),
    "manual": ("task", "待办"),
}
LINK_GROUPS = {
    "requirement": ("readiness", "需求"),
    "check": ("check", "准入"),
    "claim": ("claim", "邮件"),
    "customer": ("task", "待办"),
    "manual": ("task", "待办"),
}
FALLBACK_LINKS = {
    "requirement": "requirement",
    "check": "check",
    "claim": "claim",
    "customer": "customer",
    "field": "requirement",
    "manual": "manual",
}


def requirement_key(field):
    """The stable key of a requirement todo."""
    return LINK_PREFIXES["requirement"] + str(field)


def check_key(check):
    """The stable key of an evidence check todo."""
    return LINK_PREFIXES["check"] + str(getattr(check, "pk", check))


def claim_key(claim):
    """The stable key of a sales-mail statement todo."""
    parts = [str(claim.get("kind", "")), str(claim.get("statement", "")), str(claim.get("source_message", ""))]
    return LINK_PREFIXES["claim"] + "|".join(parts)


def format_value(key, value):
    """Render an extracted requirement value as the seller reads it."""
    if value is None or value == "":
        return ""
    if key == "product_preference" and isinstance(value, dict):
        parts = []
        if value.get("primary"):
            parts.append(f"首选 {value['primary']}")
        if value.get("backup"):
            parts.append(f"备选 {value['backup']}")
        return "　".join(parts)
    if isinstance(value, list):
        if key == "questions":
            lines = []
            for item in value:
                if isinstance(item, dict):
                    text = str(item.get("text", ""))
                    lines.append(f"{item.get('number')}. {text}" if item.get("number") else text)
                else:
                    lines.append(str(item))
            return "\n".join(lines)
        if key == "monthly_tons" and len(value) == 2:
            return f"{value[0]}–{value[1]} 吨"
        return "、".join(str(item) for item in value)
    if isinstance(value, bool):
        return "是" if value else "否"
    if isinstance(value, dict):
        return json.dumps(value, ensure_ascii=False)
    if key in ("first_order_tons", "annual_tons"):
        return f"{value} 吨"
    if key == "containers":
        return f"{value} FCL"
    return str(value)


def _field_label(key):
    from .parsing import REQUIREMENT_LABELS
    from .replies import FIELD_LABELS

    if key in REQUIREMENT_LABELS:
        return REQUIREMENT_LABELS[key]
    return FIELD_LABELS.get(key, (key, key))[1]


def _requirement_specs(inquiry):
    """One todo for every extracted requirement a person still has to confirm."""
    from .parsing import REQUIREMENT_FIELDS

    specs = []
    requirements = inquiry.requirements or {}
    for key in REQUIREMENT_FIELDS:
        field = requirements.get(key)
        if not field or field.get("status") in CONFIRMED:
            continue
        title = LEGACY_TITLES.get(key) or f"确认{_field_label(key)}"
        specs.append(
            {
                "link_key": requirement_key(key),
                "title": title,
                "detail": format_value(key, field.get("value")),
                "owner_role": "销售",
                "source": "field" if key in LEGACY_TITLES else "requirement",
                "evidence": "",
                "close_condition": "人工确认后可用于报价与回复",
                "evidence_check": None,
                "field": key,
            }
        )
    return specs


def _check_specs(inquiry):
    """One todo for every evidence check that still needs a person."""
    from .evidence_rules import needs_human
    from .models import EvidenceCheck

    specs = []
    for check in EvidenceCheck.objects.filter(inquiry=inquiry).order_by("requirement", "id"):
        if not needs_human(check):
            continue
        detail = check.detail or ""
        if check.next_step:
            detail = f"{detail}；下一步：{check.next_step}" if detail else f"下一步：{check.next_step}"
        specs.append(
            {
                "link_key": check_key(check),
                "title": check.requirement,
                "detail": detail,
                "owner_role": check.owner_role or "认证与质量",
                "source": "check",
                "evidence": check.reference,
                "close_condition": f"{check.requirement} 核验结论为已匹配，或由负责人登记明确结论",
                "evidence_check": check,
                "requirement": check.requirement,
            }
        )
    return specs


def _claim_specs(inquiry):
    """One todo for every statement in our own mails that still has to be checked."""
    specs = []
    for claim in inquiry.claims or []:
        if claim.get("resolved") or claim.get("status") == "consistent":
            continue
        specs.append(
            {
                "link_key": claim_key(claim),
                "title": claim.get("title") or claim.get("statement", ""),
                "detail": claim.get("action", ""),
                "owner_role": claim.get("owner_role") or "认证与质量",
                "source": "claim",
                "evidence": "",
                "close_condition": "负责人登记核验结论并归档对应证据",
                "evidence_check": None,
                "claim_kind": claim.get("kind", ""),
            }
        )
    return specs


def _customer_specs(inquiry):
    """The customer file still has to be picked by a person."""
    if inquiry.customer_id is not None or inquiry.customer_name == "待确认客户":
        return []
    return [
        {
            "link_key": CUSTOMER_LINK_KEY,
            "title": CUSTOMER_TITLE,
            "detail": f"客户 {inquiry.customer_name} 尚未关联到客户档案",
            "owner_role": "销售",
            "source": "customer",
            "evidence": "",
            "close_condition": "销售在询盘中选择客户档案；不得仅因航线或目的港相同而自动合并",
            "evidence_check": None,
        }
    ]


def _desired(inquiry):
    """Every actionable item of the inquiry, in the order the seller should see it."""
    return _requirement_specs(inquiry) + _check_specs(inquiry) + _claim_specs(inquiry) + _customer_specs(inquiry)


def _adopt_legacy(legacy, spec):
    """Take over a row that was written before the link keys existed."""
    check = spec.get("evidence_check")
    if check is not None:
        for task in legacy:
            if task.evidence_check_id == check.pk:
                legacy.remove(task)
                return task
    for task in legacy:
        if task.title == spec["title"] and task.source == spec["source"]:
            legacy.remove(task)
            return task
    return None


def rebuild(inquiry):
    """Reconcile the todo rows with what is still actionable. Never deletes a row."""
    specs = _desired(inquiry)
    wanted = []
    seen_keys = set()
    for spec in specs:
        if spec["link_key"] in seen_keys:
            continue
        seen_keys.add(spec["link_key"])
        wanted.append(spec)
    specs = wanted
    existing = list(ReviewTask.objects.filter(inquiry=inquiry).order_by("id"))
    by_key = {}
    canonical = {}
    legacy = []
    for task in existing:
        if task.link_key:
            by_key.setdefault(task.link_key, []).append(task)
        else:
            legacy.append(task)
    for index, spec in enumerate(specs):
        position = (index + 1) * 10
        rows = by_key.get(spec["link_key"]) or []
        task = next((row for row in rows if row.status == "done"), rows[0] if rows else None)
        if task is None:
            task = _adopt_legacy(legacy, spec)
        if task is None:
            task = ReviewTask.objects.create(
                inquiry=inquiry,
                title=spec["title"],
                owner_role=spec["owner_role"],
                status="open",
                source=spec["source"],
                evidence=spec["evidence"],
                close_condition=spec["close_condition"],
                detail=spec["detail"],
                link_key=spec["link_key"],
                position=position,
                evidence_check=spec["evidence_check"],
            )
            by_key.setdefault(spec["link_key"], []).append(task)
            canonical[spec["link_key"]] = task.pk
            continue
        task.link_key = spec["link_key"]
        task.title = spec["title"]
        task.owner_role = spec["owner_role"]
        task.evidence = spec["evidence"]
        task.close_condition = spec["close_condition"]
        task.detail = spec["detail"]
        task.evidence_check = spec["evidence_check"]
        task.position = position
        if task.status == "closed":
            task.status = "open"
            task.return_reason = ""
        task.save(
            update_fields=[
                "link_key",
                "title",
                "owner_role",
                "evidence",
                "close_condition",
                "detail",
                "evidence_check",
                "position",
                "status",
                "return_reason",
                "updated_at",
            ]
        )
        canonical[spec["link_key"]] = task.pk
    keep = {spec["link_key"] for spec in specs}
    for task in existing:
        if task.source == "manual":
            continue
        if task.link_key and canonical.get(task.link_key) == task.pk:
            continue
        if task.link_key and task.link_key in keep:
            task.status = "closed"
            task.return_reason = "同一事项的重复条目已合并"
            task.save(update_fields=["status", "return_reason", "updated_at"])
            continue
        if task.status != "open":
            continue
        task.status = "closed"
        task.return_reason = AUTO_CLOSED
        task.save(update_fields=["status", "return_reason", "updated_at"])


def _link_of(task):
    """The kind of work a todo stands for and the key that identifies it."""
    key = task.link_key or ""
    for name, prefix in LINK_PREFIXES.items():
        if key.startswith(prefix):
            return name, key[len(prefix) :]
    return FALLBACK_LINKS.get(task.source, "manual"), key


def _action_of(task):
    """What the seller has to do to close this todo."""
    if task.source == "check" and task.evidence_check_id and task.evidence_check and task.evidence_check.next_step:
        return task.evidence_check.next_step
    if task.source == "claim":
        return task.detail
    return task.close_condition


def serialize_todo(task, user=None, inquiry=None):
    """Publish one todo through the shared contract the interface renders."""
    inquiry = inquiry if inquiry is not None else task.inquiry
    link_type, link_key = _link_of(task)
    group, kind = LINK_GROUPS.get(link_type) or SOURCE_GROUPS.get(task.source, ("task", "待办"))
    can_close = bool(user) and roles.can_close_task(user, inquiry, task)
    return {
        "id": task.id,
        "group": group,
        "kind": kind,
        "title": task.title,
        "detail": task.detail,
        "action": _action_of(task),
        "owner_role": task.owner_role,
        "status": task.status,
        "completion_note": task.return_reason,
        "completed_at": task.completed_at.isoformat() if task.completed_at else None,
        "link": {"type": link_type, "key": link_key},
        "can_complete": task.status == "open" and can_close,
        "can_reopen": task.status in ("done", "closed") and can_close,
        "source": task.source,
    }


def list_todos(inquiry, user=None):
    """The open todos first, the finished ones last."""
    tasks = list(ReviewTask.objects.filter(inquiry=inquiry))
    open_tasks = [task for task in tasks if task.status == "open"]
    done_tasks = [task for task in tasks if task.status == "done"]
    open_tasks.sort(key=lambda task: (task.position, task.id))
    done_tasks.sort(key=lambda task: (task.completed_at or timezone.now()), reverse=True)
    return [serialize_todo(task, user, inquiry) for task in open_tasks + done_tasks]


def _readiness_text(row):
    """One Chinese sentence per readiness row."""
    if row["group"] == "readiness":
        label = row["title"].replace("确认", "", 1)
        return f"「{label}」已从邮件提取，请确认后使用"
    if row["group"] == "check":
        return row["detail"] or row["title"]
    return row["title"]


def readiness_items(inquiry, user=None):
    """The readiness panel, built from the very same todo list."""
    rows = list_todos(inquiry, user)
    missing, evidence = [], []
    for row in rows:
        if row["status"] != "open":
            continue
        item = {
            "kind": row["kind"],
            "text": _readiness_text(row),
            "owner": row["owner_role"],
            "action": row["action"],
            "todo_id": row["id"],
            "todo_title": row["title"],
            "todo_status": row["status"],
            "group": row["group"],
            "detail": row["detail"],
        }
        link_type, link_key = row["link"]["type"], row["link"]["key"]
        if link_type == "requirement" and link_key:
            item["field"] = link_key
            field = (inquiry.requirements or {}).get(link_key)
            if field:
                item["value"] = field.get("value")
        if link_type == "check":
            item["requirement"] = row["title"]
        if link_type == "claim":
            item["requirement"] = link_key.split("|")[0]
        if row["kind"] in ("准入", "邮件"):
            evidence.append(item)
        else:
            missing.append(item)
    return missing, evidence


def next_position(inquiry):
    """The next free place at the end of the open list."""
    last = ReviewTask.objects.filter(inquiry=inquiry).order_by("-position").values_list("position", flat=True).first() or 0
    return last + 10


def create_manual(inquiry, title, detail="", owner_role="销售", user=None):
    """Add a note the seller wrote by hand. Such a todo is never closed by the system."""
    task = ReviewTask.objects.create(
        inquiry=inquiry,
        title=title,
        detail=detail,
        owner_role=owner_role or "销售",
        status="open",
        source="manual",
        close_condition="销售自行处理",
        position=next_position(inquiry),
    )
    task.link_key = f"{LINK_PREFIXES['manual']}{task.pk}"
    task.save(update_fields=["link_key", "updated_at"])
    return task


def delete_manual(inquiry, task):
    """Remove a hand written todo. Only those may be deleted."""
    if task.source != "manual":
        return False
    task.delete()
    return True


def _confirm_requirement(inquiry, field, user):
    """Confirm a requirement field exactly like the manual confirmation does."""
    from .services import invalidate

    old = (inquiry.requirements or {}).get(field)
    if not old:
        return False
    updated = {
        "value": old.get("value"),
        "status": "confirmed",
        "source_message": old.get("source_message"),
        "source_span": "人工确认",
    }
    inquiry.requirements[field] = updated
    inquiry.revision += 1
    inquiry.save()
    InquiryRevision.objects.create(
        inquiry=inquiry,
        revision=inquiry.revision,
        field=field,
        action="人工确认",
        previous=old,
        current=updated,
        source_span="人工确认",
        actor=user if user and user.is_authenticated else None,
    )
    invalidate(inquiry, f"需求字段「{_field_label(field)}」已人工修正", field=field)
    return True


def _unconfirm_requirement(inquiry, field, user):
    """Put a confirmed requirement back to the state it had before the confirmation."""
    from .services import invalidate

    old = (inquiry.requirements or {}).get(field)
    if not old or old.get("status") not in CONFIRMED:
        return False
    updated = {**old, "status": "needs_confirmation"}
    inquiry.requirements[field] = updated
    inquiry.revision += 1
    inquiry.save()
    InquiryRevision.objects.create(
        inquiry=inquiry,
        revision=inquiry.revision,
        field=field,
        action="撤销确认",
        previous=old,
        current=updated,
        source_span="撤销确认",
        actor=user if user and user.is_authenticated else None,
    )
    invalidate(inquiry, f"需求字段「{_field_label(field)}」的人工确认已撤销", field=field)
    return True


def _find_claim(inquiry, link_key):
    key = str(link_key or "")
    if key.startswith(LINK_PREFIXES["claim"]):
        key = key[len(LINK_PREFIXES["claim"]) :]
    for claim in inquiry.claims or []:
        if claim_key(claim)[len(LINK_PREFIXES["claim"]) :] == key:
            return claim
    return None


def _resolve_claim(inquiry, link_key, note, user):
    """Resolve the statement a todo stands for."""
    from .claims import resolve_claim

    claim = _find_claim(inquiry, link_key)
    if claim is None:
        return False
    key = (claim.get("kind"), claim.get("statement"), claim.get("source_message"))
    username = user.username if user and user.is_authenticated else ""
    return resolve_claim(inquiry, key, True, note, username, timezone.now().isoformat())


def _unresolve_claim(inquiry, link_key, user):
    """Send a resolved statement back to the people who have to check it."""
    from .claims import resolve_claim

    claim = _find_claim(inquiry, link_key)
    if claim is None:
        return False
    key = (claim.get("kind"), claim.get("statement"), claim.get("source_message"))
    username = user.username if user and user.is_authenticated else ""
    return resolve_claim(inquiry, key, False, "", username, timezone.now().isoformat())


def complete(inquiry, task, user, note=""):
    """Mark one todo as finished and apply the side effect its link stands for."""
    note = str(note or "").strip() or "已完成"
    task.status = "done"
    task.completed_at = timezone.now()
    task.completed_by = user if user and user.is_authenticated else None
    task.return_reason = note
    task.save(update_fields=["status", "completed_at", "completed_by", "return_reason", "updated_at"])
    link_type, link_key = _link_of(task)
    if link_type == "requirement" and link_key:
        _confirm_requirement(inquiry, link_key, user)
    elif link_type == "claim" and link_key:
        _resolve_claim(inquiry, link_key, note, user)
    return task


def reopen(inquiry, task, user=None):
    """Put a finished todo back into the open list."""
    task.status = "open"
    task.completed_at = None
    task.completed_by = None
    task.return_reason = ""
    task.save(update_fields=["status", "completed_at", "completed_by", "return_reason", "updated_at"])
    link_type, link_key = _link_of(task)
    if link_type == "requirement" and link_key:
        _unconfirm_requirement(inquiry, link_key, user)
    elif link_type == "claim" and link_key:
        _unresolve_claim(inquiry, link_key, user)
    return task
