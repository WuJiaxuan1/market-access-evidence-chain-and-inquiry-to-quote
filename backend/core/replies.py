"""Compose customer reply drafts from confirmed facts and verified evidence only."""
from django.utils import timezone

from .models import Evidence, Quote

FIELD_LABELS = {
    "products": ("Products", "产品牌号"),
    "product_preference": ("Grade preference", "牌号选择"),
    "first_order_tons": ("First order", "首批数量"),
    "monthly_tons": ("Monthly volume", "月采购量"),
    "containers": ("Containers", "货柜数量"),
    "packaging": ("Packaging", "包装规格"),
    "trade_term": ("Terms", "贸易条款"),
    "destination_port": ("Destination port", "目的港"),
    "delivery_window": ("Delivery", "交付时间"),
    "payment_terms": ("Payment", "付款条件"),
    "industry": ("Industry", "所属行业"),
    "end_use": ("End use", "最终用途"),
    "production_site": ("Production site", "生产厂址"),
    "certification_and_documents": ("Documents required", "认证与资料要求"),
}
REQUIRED_FIELDS = ("products", "first_order_tons", "monthly_tons", "containers", "packaging", "trade_term", "delivery_window", "payment_terms", "industry")
CONFIRMED = ("confirmed", "confirmed_fact")
REPLY_KINDS = ("追问", "阶段性回复", "正式报价回复")


def _value(key, value, english):
    if value is None or value == "":
        return ""
    if key == "product_preference" and isinstance(value, dict):
        parts = []
        if value.get("primary"):
            parts.append(("Primary: " if english else "首选：") + str(value["primary"]))
        if value.get("backup"):
            parts.append(("Backup: " if english else "备选：") + str(value["backup"]))
        return ", ".join(parts) if english else "　".join(parts)
    if isinstance(value, list):
        if key == "monthly_tons" and len(value) == 2:
            return f"{value[0]}–{value[1]} MT" if english else f"{value[0]}–{value[1]} 吨"
        return (", " if english else "、").join(str(item) for item in value)
    if key in ("first_order_tons",):
        return f"{value} MT" if english else f"{value} 吨"
    if key == "containers":
        return f"{value} FCL"
    return str(value)


def _confirmed_lines(inquiry, english):
    lines = []
    for key, (label_en, label_zh) in FIELD_LABELS.items():
        field = inquiry.requirements.get(key)
        if not field or field.get("status") not in CONFIRMED:
            continue
        text = _value(key, field.get("value"), english)
        if text:
            lines.append(f"- {label_en if english else label_zh}: {text}")
    return lines


def _missing_fields(inquiry):
    return [key for key in REQUIRED_FIELDS if not inquiry.requirements.get(key) or inquiry.requirements[key].get("status") not in CONFIRMED]


def _open_checks(inquiry):
    return [check for check in inquiry.checks.all().order_by("requirement") if check.status != "已匹配"]


def _available_documents(inquiry):
    checks = list(inquiry.checks.all())
    available = []
    for check in checks:
        if check.status != "已匹配" or not check.reference:
            continue
        evidence = Evidence.objects.filter(document_number=check.reference.split(" 第")[0]).first()
        available.append(evidence.title + (" " + evidence.document_number if evidence and evidence.document_number else "") if evidence else check.requirement)
    return list(dict.fromkeys(available))


def quote_is_sendable(quote):
    if not quote or quote.status != "approved" or quote.blockers or quote.recheck_required:
        return False
    if quote.valid_until and quote.valid_until < timezone.localdate():
        return False
    return True


def build_reply(inquiry, language="zh", kind="阶段性回复", quote=None):
    if kind not in REPLY_KINDS:
        kind = "阶段性回复"
    english = language == "en"
    if kind == "正式报价回复" and not quote_is_sendable(quote):
        return None, "正式报价回复需要已批准且仍在有效期内的报价版本"
    subject = ("RE: " if english else "回复：") + (inquiry.subject or ("Inquiry" if english else "询盘"))
    greeting = "Dear Customer," if english else "您好："
    body = [greeting, ""]
    if kind == "正式报价回复":
        result = quote.result
        inputs = quote.inputs
        body.append("Thank you for your inquiry. Our formal quotation is as follows." if english else "感谢您的询问，正式报价如下。")
        body.append("")
        rows = [
            ("Quotation No.", "报价编号", quote.quote_number),
            ("Valid until", "有效期至", quote.valid_until.isoformat() if quote.valid_until else ""),
            ("Product", "产品", result.get("product_code", "")),
            ("Quantity", "数量", f"{result.get('first_order_tons')} MT" if english else f"{result.get('first_order_tons')} 吨"),
            ("Packaging", "包装", f"{result.get('bag_count')} bags" if english else f"{result.get('bag_count')} 袋"),
            ("Unit price", "单价", f"{result.get('unit_cny_kg')} CNY/kg" if result.get("unit_cny_kg") else ""),
            ("Total", "总价", f"{result.get('amount_cny')} CNY" if result.get("amount_cny") else ""),
            ("Terms", "贸易条款", inputs.get("trade_term", "")),
            ("Delivery", "交期", inputs.get("delivery_window", "")),
            ("Payment", "付款条件", inputs.get("payment_terms", "")),
        ]
        for label_en, label_zh, value in rows:
            if value:
                body.append(f"- {label_en if english else label_zh}: {value}")
        body.append("")
        body.append("The price is based on the confirmed volume tier and the terms above." if english else "以上价格基于已确认的采购量档位及上述条款。")
    else:
        opening = "Thank you for your inquiry. We have recorded the following:" if english else "感谢您的询问，我们已记录以下内容："
        confirmed = _confirmed_lines(inquiry, english)
        if confirmed:
            body.append(opening)
            body.append("")
            body.extend(confirmed)
            body.append("")
        open_checks = _open_checks(inquiry)
        if open_checks:
            body.append("We are verifying the following items and will confirm once they are settled:" if english else "以下事项正在核实，核实后将另行确认：")
            body.append("")
            for check in open_checks:
                body.append(f"- {check.requirement}: {check.status}")
            body.append("")
        if kind == "追问":
            missing = _missing_fields(inquiry)
            if missing:
                body.append("Could you please confirm:" if english else "烦请协助确认：")
                body.append("")
                for key in missing:
                    label_en, label_zh = FIELD_LABELS[key]
                    body.append(f"- {label_en if english else label_zh}")
                body.append("")
        available = _available_documents(inquiry)
        if available:
            body.append("Documents we can provide:" if english else "可提供的资料：")
            body.append("")
            for title in available:
                body.append(f"- {title}")
            body.append("")
        if not confirmed and not open_checks and kind != "追问":
            body.append("We are checking product availability and the applicable documentation." if english else "我们正在核对产品供货及适用资料。")
    body.append("")
    body.append("Best regards," if english else "顺祝商祺")
    from .enterprise_data import company_profile

    profile = company_profile()
    body.append(profile.get("signature_en", "Sales Team") if english else profile.get("signature_zh", "销售团队"))
    return {"subject": subject, "body": "\n".join(body).strip() + "\n", "language": language, "kind": kind, "edited": False, "quote_id": quote.id if quote else None}, None
