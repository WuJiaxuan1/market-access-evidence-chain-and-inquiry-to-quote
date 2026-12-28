"""Check the statements made in sales mails against the archived evidence. A sales mail is never evidence by itself."""
import re
from decimal import Decimal, InvalidOperation

from .models import Evidence, PriceTier, ReviewTask

RESOLUTION_FIELDS = ("resolved", "resolution_note", "resolved_by", "resolved_at")


def _norm(text):
    value = re.sub(r"[\s\-–—]", "", text or "").upper()
    return re.sub(r"^ISCCPLUSCERTDE100", "", value)


def _key(item):
    return (item.get("kind"), item.get("statement"), item.get("source_message"))


def _price_claim(item, products):
    """Say in plain words what a price written in a sales mail is and is not."""
    amount, currency, sequence = item.get("amount"), item.get("currency", "CNY"), item.get("source_message")
    unit = "美元" if currency != "CNY" else "元"
    written = f"第 {sequence} 封邮件里写的 {amount} {unit}/千克"
    standard = "正式报价以系统试算、经理批准后的结果为准，不要直接沿用邮件里的数字"
    if currency != "CNY":
        return f"{written}只是邮件里的参考价，不是系统里批准的报价，也不是客户成交价", standard
    try:
        value = Decimal(str(amount))
    except (InvalidOperation, TypeError):
        return f"{written}不是系统里批准的报价，也不是客户成交价", standard
    tiers = PriceTier.objects.filter(price_cny_kg=value, automatically_applicable=True, product_code__in=products).order_by("year", "product_code")
    if tiers:
        first = tiers[0]
        return f"{written}等于 {first.year} 年 {first.product_code} 价表 {first.minimum_month_tons:g}–{first.maximum_month_tons:g} 吨档的标准价，但客户月采购量是否落在这个档位没核对过", "按客户确认的月采购量在系统里重新试算"
    if PriceTier.objects.filter(price_cny_kg=value).exists():
        return f"{written}不是本单产品的标准价，也不是已批准报价或成交价", standard
    return f"{written}不是系统里批准的报价，也不是客户成交价", standard


def review_claims(inquiry):
    """Classify every sales statement, keep earlier resolutions, and open tasks for the ones that still need a person."""
    prior = {_key(item): item for item in (inquiry.claims or [])}
    numbers = {_norm(item.document_number): item for item in Evidence.objects.exclude(document_number="")}
    products = (inquiry.requirements.get("products") or {}).get("value") or []
    reviewed = []
    for claim in inquiry.claims or []:
        item = dict(claim)
        statement = item.get("statement", "")
        if item.get("kind") == "证书编号":
            evidence = numbers.get(_norm(statement))
            if evidence:
                item.update(status="consistent", title=f"证书编号 {statement} 与归档的{evidence.title}一致", note="", action="", owner_role="", evidence_id=evidence.id)
            else:
                item.update(status="conflict", title=f"邮件里写的证书编号 {statement} 在归档原件里找不到", note="", action="对照原件核对编号，必要时更正邮件或归档", owner_role="认证负责人")
        elif item.get("kind") == "价格":
            title, action = _price_claim(item, products)
            item.update(status="unverified", title=title, note="", action=action, owner_role="销售")
        else:
            item.update(status="unverified", title="邮件称已附色度数据和 COA，资料库里没有这两个文件", note="", action="确认是否实际发出并归档", owner_role="质量负责人")
        old = prior.get(_key(item))
        if old and old.get("resolved"):
            for field in RESOLUTION_FIELDS:
                item[field] = old.get(field)
        reviewed.append(item)
    inquiry.claims = reviewed
    inquiry.save(update_fields=["claims", "updated_at"])
    titles = set()
    for item in reviewed:
        if item.get("resolved"):
            continue
        if item["status"] == "conflict":
            titles.add(f"核实邮件 {item['source_message']} 中的证书编号 {item['statement']} 与归档原件不一致")
        elif item["status"] == "unverified" and item.get("kind") == "附件":
            titles.add(f"核实邮件 {item['source_message']} 所述附件是否实际发出并归档")
    for title in sorted(titles):
        if inquiry.tasks.filter(title=title, status="open").exists():
            continue
        ReviewTask.objects.create(inquiry=inquiry, title=title, owner_role="认证与质量", source="claim", close_condition="负责人登记核验结论并归档对应证据")
    for task in inquiry.tasks.filter(status="open", source="claim"):
        if task.title not in titles:
            task.status = "closed"
            task.return_reason = "重新核对后该事项不再适用"
            task.save(update_fields=["status", "return_reason", "updated_at"])
    return reviewed


def resolve_claim(inquiry, key, resolved, note, username, at):
    """Mark one statement as checked by a person, or reopen it. The decision survives later re-checks."""
    claims = [dict(item) for item in (inquiry.claims or [])]
    target = next((item for item in claims if _key(item) == key), None)
    if target is None:
        return False
    if resolved:
        target.update(resolved=True, resolution_note=note, resolved_by=username, resolved_at=at)
    else:
        for field in RESOLUTION_FIELDS:
            target.pop(field, None)
    inquiry.claims = claims
    inquiry.save(update_fields=["claims", "updated_at"])
    review_claims(inquiry)
    return True
