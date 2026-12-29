import re
from decimal import Decimal, ROUND_HALF_UP
from django.db.models import Q
from django.utils import timezone

from .models import IndustryPremium, MarketSnapshot, OrderLine, PriceTier, PriceVersion
from .enterprise_data import industry_aliases, manual_quote_codes, product_catalog

FORM_BLOCKERS = {
    "运费与港杂费用未确认": "freight",
    "运费记录缺少来源，不能作为合同运价使用": "freight",
    "报价有效期待确认": "valid_until",
    "付款条件待确认": "payment_terms",
    "交付窗口待确认": "delivery_window",
    "目的港与货柜数量须确认后才能匹配运费": "destination_port",
}
REQUIREMENT_BLOCKERS = {
    "试算月采购量与客户已确认的需求不一致": "monthly_tons",
    "试算首批数量与客户已确认的需求不一致": "first_order_tons",
    "试算贸易条款与客户已确认的需求不一致": "trade_term",
}
BLOCKER_LABEL = "跳到待办处理"


def _requirement_key_by_label(label):
    """Find the requirement field behind a Chinese label."""
    from .replies import FIELD_LABELS

    for key, (label_en, label_zh) in FIELD_LABELS.items():
        if label in (label_en, label_zh):
            return key
    return ""


def _blocker_target(text):
    """Say where the interface can jump to when a blocker is shown."""
    text = str(text or "")
    if text in FORM_BLOCKERS:
        return {"kind": "form", "key": FORM_BLOCKERS[text], "label": BLOCKER_LABEL}
    if text in REQUIREMENT_BLOCKERS:
        return {"kind": "requirement", "key": REQUIREMENT_BLOCKERS[text], "label": BLOCKER_LABEL}
    if text.startswith("试算产品 ") and "不在客户已确认的牌号范围内" in text:
        return {"kind": "requirement", "key": "products", "label": BLOCKER_LABEL}
    missing = re.match(r"^需求字段「(.+)」尚未(记录|人工确认)$", text)
    if missing:
        return {"kind": "requirement", "key": _requirement_key_by_label(missing.group(1)), "label": BLOCKER_LABEL}
    pending = re.match(r"^(.+?) 适用性尚未确认（(.+)）$", text)
    if pending:
        return {"kind": "todo", "key": pending.group(1), "label": BLOCKER_LABEL}
    return {"kind": "todo", "key": "", "label": ""}


def blocker_targets(blockers):
    """One target per blocker, in the same order."""
    return [{"text": text, **_blocker_target(text)} for text in blockers]


def _with_targets(payload, blockers):
    """Add the blockers and the place they can be worked on."""
    payload["blockers"] = blockers
    payload["blocker_targets"] = blocker_targets(blockers)
    return payload


def _decimal(value, default="0"):
    try:
        return Decimal(str(value))
    except Exception:
        return Decimal(default)


def _tier(year, code, month):
    return PriceTier.objects.filter(year=year, product_code=code, minimum_month_tons__lte=month).filter(Q(maximum_month_tons__gt=month) | Q(maximum_month_tons__isnull=True)).order_by("-minimum_month_tons", "source_row").first()


def _overlapping(year, code, month):
    return list(PriceTier.objects.filter(year=year, product_code=code, minimum_month_tons__lte=month).filter(Q(maximum_month_tons__gt=month) | Q(maximum_month_tons__isnull=True)))


def _active_snapshot(key):
    snapshot = MarketSnapshot.objects.filter(key=key).order_by("-fetched_at").first()
    if not snapshot or snapshot.status != "active" or snapshot.value is None:
        return None
    if snapshot.valid_until and snapshot.valid_until < timezone.now():
        return None
    return snapshot


def _freight_snapshot(term, destination_port, containers):
    """Find a freight record whose scope matches the term, destination port and container count."""
    for snapshot in MarketSnapshot.objects.filter(kind="freight", status="active").order_by("-fetched_at"):
        if snapshot.value is None or (snapshot.valid_until and snapshot.valid_until < timezone.now()):
            continue
        scope = snapshot.scope or {}
        if (scope.get("term") or "").upper() != term.upper():
            continue
        if scope.get("destination_port") and destination_port and scope["destination_port"].strip().lower() != destination_port.strip().lower():
            continue
        if scope.get("destination_port") and not destination_port:
            continue
        if scope.get("containers") and str(scope["containers"]) != str(containers):
            continue
        return snapshot
    return None


def _round(value, places="0.01"):
    return value.quantize(Decimal(places), rounding=ROUND_HALF_UP)


def usd_per_kg(base, premium, rate, seller_cny, seller_usd, quantity_kg):
    """[B×(1+p)+C/Q]/E+U/Q, with E as CNY per USD, C and U as whole-shipment charges."""
    quantity = Decimal(str(quantity_kg))
    return (Decimal(str(base)) * (1 + Decimal(str(premium))) + Decimal(str(seller_cny)) / quantity) / Decimal(str(rate)) + Decimal(str(seller_usd)) / quantity


def customer_history(inquiry, year=None):
    products = (inquiry.requirements.get("products") or {}).get("value") or []
    customer = inquiry.customer
    if not customer:
        return {"customer": inquiry.customer_name, "matched": False, "orders": [], "note": "客户尚未关联到客户档案，未使用任何客户历史。"}
    lines = OrderLine.objects.filter(order__customer=customer).select_related("order").order_by("-order__ordered_at")
    if products:
        lines = lines.filter(product_code__in=products)
    rows = []
    prices = []
    for line in lines:
        order = line.order
        reasons = []
        if line.unit_price_cny_kg is None:
            reasons.append("成交价缺失")
        if year and order.ordered_at and order.ordered_at.year != year:
            reasons.append(f"订单年份 {order.ordered_at.year} 与价表年份 {year} 不同，仅作原值对照")
        term = (inquiry.requirements.get("trade_term") or {}).get("value") or ""
        if term and order.trade_term and order.trade_term.strip().lower() != str(term).strip().lower():
            reasons.append("贸易条款不同")
        comparable = not reasons
        if comparable:
            prices.append(Decimal(line.unit_price_cny_kg))
        rows.append({
            "order_number": order.number,
            "ordered_at": order.ordered_at,
            "product_code": line.product_code,
            "monthly_tons": order.monthly_tons,
            "unit_price_cny_kg": line.unit_price_cny_kg,
            "trade_term": order.trade_term,
            "destination_port": order.destination_port,
            "packaging": order.packaging,
            "payment_terms": order.payment_terms,
            "certification_requirements": line.certification_requirements,
            "comparable": comparable,
            "excluded_reason": "；".join(reasons),
            "source": "客户订单",
        })
    stats = {"count": len(prices), "median_cny_kg": None, "min_cny_kg": None, "max_cny_kg": None}
    if prices:
        ordered = sorted(prices)
        middle = len(ordered) // 2
        median = ordered[middle] if len(ordered) % 2 else (ordered[middle - 1] + ordered[middle]) / 2
        stats.update(median_cny_kg=str(median.quantize(Decimal("0.0001"))), min_cny_kg=str(ordered[0]), max_cny_kg=str(ordered[-1]))
    note = "" if rows else "该客户没有所选产品的历史订单。"
    if rows and not prices:
        note = "历史记录不满足可比条件，仅作原值对照，不用于建议价格。"
    return {"customer": customer.name, "matched": True, "orders": rows, "stats": stats, "note": note}


def calculate_quote(data):
    catalog = sorted(product_catalog())
    code = data.get("product_code") or (catalog[0] if catalog else "")
    raw_month = str(data.get("monthly_tons", "150")).strip()
    month_match = re.fullmatch(r"\s*(\d+(?:\.\d+)?)\s*(?:[-–至]\s*(\d+(?:\.\d+)?))?\s*", raw_month)
    if not month_match:
        return _with_targets({"product_code": code}, ["请填写有效的月采购量（吨）"])
    month = Decimal(month_match.group(1))
    interval_high = Decimal(month_match.group(2)) if month_match.group(2) else None
    try:
        tons = Decimal(str(data.get("first_order_tons", "24")))
        year = int(data.get("year", 2027))
    except (TypeError, ValueError, ArithmeticError):
        return _with_targets({"product_code": code}, ["请填写有效的首批数量和价表年份"])
    if not month.is_finite() or not tons.is_finite() or month <= 0 or tons <= 0:
        return _with_targets({"product_code": code}, ["月采购量和首批数量必须大于零"])
    if interval_high is not None and interval_high < month:
        return _with_targets({"product_code": code}, ["月采购量区间上限不能小于下限"])
    tier = _tier(year, code, month)
    if tier is None:
        return _with_targets({"product_code": code}, ["未找到适用价表档位"])
    version = PriceVersion.objects.filter(year=year).first()
    if version is not None and version.status != "active":
        return _with_targets({"product_code": code, "year": year}, [f"{year} 年价表尚未确认生效，跨年报价须先确认适用价表"])
    upper_tier = _tier(year, code, interval_high) if interval_high is not None else tier
    if upper_tier is None:
        return _with_targets({"product_code": code}, ["月采购量区间上限超出价表范围"])
    aliases = industry_aliases()
    industry = aliases.get(data.get("industry", ""), data.get("industry", ""))
    premium = IndustryPremium.objects.filter(industry=industry).first()
    low, high = (premium.low, premium.high) if premium else (Decimal("0"), Decimal("0"))
    kg = tons * Decimal(1000)
    blockers = []
    if interval_high is not None:
        blockers.append("客户月采购量为区间，适用价档及价格须客户确认后才能定价")
        if tier.pk != upper_tier.pk:
            blockers.append(f"区间 {month:g}–{interval_high:g} 吨跨 {tier.price_cny_kg:g} 与 {upper_tier.price_cny_kg:g} 元/千克两个价档，禁止擅自选档")
    if len(_overlapping(year, code, month)) > 1:
        blockers.append("当前采购量命中重叠价档，需人工确认适用价格")
    if not premium:
        blockers.append("未找到此行业的溢价规则，参考区间仅按标准价显示")
    term = str(data.get("trade_term", "")).strip()
    needs_freight = term.upper().startswith(("CFR", "CIF", "DDP", "DAP"))
    destination_port = str(data.get("destination_port", "")).strip()
    containers = data.get("containers")
    freight = _freight_snapshot(term, destination_port, containers) if needs_freight else None
    if needs_freight:
        if not destination_port or containers in (None, ""):
            blockers.append("目的港与货柜数量须确认后才能匹配运费")
        if freight is None:
            blockers.append("运费与港杂费用未确认")
        elif freight.is_manual is False and not freight.source_ref:
            blockers.append("运费记录缺少来源，不能作为合同运价使用")
    insurance = _active_snapshot("insurance:" + term.upper().split()[0]) if term.upper().startswith("CIF") else None
    if term.upper().startswith("CIF") and insurance is None:
        blockers.append("CIF 条款的保险费用未确认")
    if code in manual_quote_codes():
        blockers.append(f"{code} 价格需询价确认")
    if tier.caution and not tier.automatically_applicable:
        blockers.append(tier.caution)
    if not data.get("payment_terms"):
        blockers.append("付款条件待确认")
    if not data.get("delivery_window"):
        blockers.append("交付窗口待确认")
    if not data.get("valid_until"):
        blockers.append("报价有效期待确认")
    currency = str(data.get("currency", "CNY")).upper()
    rate = _active_snapshot("fx:usd-cny")
    if currency == "USD" and rate is None:
        blockers.append("汇率未取得有效来源，不能换算美元单价")
    base = tier.price_cny_kg
    base_high = upper_tier.price_cny_kg if interval_high is not None else None
    if base_high is not None and base_high < base:
        base, base_high = base_high, base
    range_low = _round(base * (1 + low))
    range_high = _round((base_high or base) * (1 + high))
    price_point = data.get("price_point_cny_kg")
    point = _decimal(price_point) if price_point not in (None, "") else None
    if point is not None:
        if interval_high is not None:
            blockers.append("月采购量为区间时不能指定价格点，须先确认单一月量")
        elif point < range_low or point > range_high:
            blockers.append(f"价格点 {point:g} 元/千克超出行业参考区间 {range_low}–{range_high}，须转经理审批并说明依据")
    priced = not blockers
    unit_cny = _round(point if point is not None else base * (1 + low), "0.0001") if priced else None
    unit_usd = None
    amount_cny = _round(unit_cny * kg) if unit_cny is not None else None
    amount_usd = None
    if priced and currency == "USD" and rate is not None:
        seller_cny = _decimal(data.get("seller_cny_charges"), "0")
        seller_usd = _decimal(data.get("seller_usd_charges"), "0")
        if freight is not None:
            if (freight.currency or "CNY").upper() == "USD":
                seller_usd += freight.value
            else:
                seller_cny += freight.value
        unit_usd = _round(usd_per_kg(unit_cny, 0, rate.value, seller_cny, seller_usd, kg), "0.000001")
        amount_usd = _round(unit_usd * kg)
    return {
        "product_code": code,
        "year": year,
        "industry": industry,
        "monthly_tons": str(month),
        "monthly_tons_high": str(interval_high) if interval_high is not None else None,
        "first_order_tons": str(tons),
        "tier": {"from": str(tier.minimum_month_tons), "to": str(tier.maximum_month_tons) if tier.maximum_month_tons is not None else None},
        "upper_tier": {"from": str(upper_tier.minimum_month_tons), "to": str(upper_tier.maximum_month_tons) if upper_tier.maximum_month_tons is not None else None},
        "base_cny_kg": str(base),
        "base_high_cny_kg": str(base_high) if base_high is not None else None,
        "industry_premium": [str(low), str(high)],
        "industry_range_cny_kg": [str(range_low), str(range_high)],
        "quantity_kg": str(kg),
        "goods_value_cny": str(_round(base * kg)),
        "goods_value_high_cny": str(_round(base_high * kg)) if base_high is not None else None,
        "bag_count": str((kg / Decimal(25)).quantize(Decimal("1"))),
        "unit_cny_kg": str(unit_cny) if unit_cny is not None else None,
        "unit_usd_kg": str(unit_usd) if unit_usd is not None else None,
        "amount_cny": str(amount_cny) if amount_cny is not None else None,
        "amount_usd": str(amount_usd) if amount_usd is not None else None,
        "currency": currency,
        "exchange_rate": str(rate.value) if rate is not None else None,
        "exchange_rate_source": rate.provider if rate is not None else "",
        "freight_cny": str(freight.value) if freight is not None else None,
        "freight_currency": freight.currency if freight is not None else "",
        "freight_source": freight.provider if freight is not None else "",
        "freight_includes": freight.includes if freight is not None else [],
        "insurance_cny": str(insurance.value) if insurance is not None else None,
        "price_point_cny_kg": str(point) if point is not None else None,
        "priced": priced,
        "hard_floor": None,
        "blocker_targets": blocker_targets(blockers),
        "blockers": blockers,
    }
