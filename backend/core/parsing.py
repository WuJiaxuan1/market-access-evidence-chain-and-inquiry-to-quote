import hashlib
import re
from decimal import Decimal

DOCUMENT_ALIASES = {
    "OEKO-TEX ECO PASSPORT": "OEKO-TEX ECO PASSPORT",
    "OEKO-TEX": "OEKO-TEX ECO PASSPORT",
    "ECO PASSPORT": "OEKO-TEX ECO PASSPORT",
    "ISCC PLUS": "ISCC PLUS",
    "ISCC": "ISCC PLUS",
    "REACH SVHC": "REACH SVHC",
    "REACH": "REACH SVHC",
    "SVHC": "REACH SVHC",
    "RCS 100": "RCS 100",
    "RCS": "RCS 100",
    "GRS": "GRS",
    "LCA": "LCA",
    "COA": "COA",
}


def chip_codes():
    """Product codes declared as chips in the controlled product catalogue."""
    from .enterprise_data import product_catalog

    return tuple(code for code, (_, family, _) in product_catalog().items() if "切片" in family)


def monomer_codes():
    """Product codes declared as monomers in the controlled product catalogue."""
    from .enterprise_data import product_catalog

    return tuple(code for code, (_, family, _) in product_catalog().items() if "单体" in family)


def gloss_codes():
    """Product codes declared as full-gloss in the controlled product catalogue."""
    from .enterprise_data import product_catalog

    return tuple(code for code, (name, _, _) in product_catalog().items() if "大有光" in name)


def product_pattern():
    """Regex that matches the product codes declared in the controlled catalogue."""
    from .enterprise_data import product_catalog

    codes = sorted(product_catalog())
    if not codes:
        return r"[A-Z]{2,4}\s?\d{3,4}"
    parts = [re.escape(code).replace("\\ ", r"\s?") for code in codes]
    return "(?:%s)" % "|".join(parts)
QUOTE_PATTERN = re.compile(r"(?:USD|RMB|CNY|￥|¥)\s*(\d+(?:\.\d+)?)\s*/\s*(?:kg|KG)|(\d+(?:\.\d+)?)\s*(?:USD|RMB|CNY|元)\s*/\s*(?:kg|KG|千克)", re.I)
REQUIREMENT_FIELDS = {
    "products", "product_preference", "first_order_tons", "monthly_tons", "annual_tons", "containers", "packaging",
    "trade_term", "origin_port", "destination_port", "shipping_schedule", "delivery_window", "delivery_date",
    "payment_terms", "currency", "industry", "end_use", "market", "brand_requirement",
    "certification_and_documents", "certification_hard", "alternative_accepted", "production_site",
    "technical_parameters", "samples", "attachments", "lot_number_question", "attachment_yarn_list",
    "grs_equivalence", "questions",
}
REQUIREMENT_LABELS = {
    "products": "产品牌号",
    "product_preference": "牌号选择",
    "first_order_tons": "首批数量",
    "monthly_tons": "月采购量",
    "annual_tons": "年采购量",
    "containers": "货柜数量",
    "packaging": "包装规格",
    "trade_term": "贸易条款",
    "origin_port": "起运港",
    "destination_port": "目的港",
    "shipping_schedule": "船期",
    "delivery_window": "交付时间",
    "delivery_date": "交付日期",
    "payment_terms": "付款条件",
    "currency": "币种",
    "industry": "所属行业",
    "end_use": "最终用途",
    "market": "目标市场",
    "brand_requirement": "品牌要求",
    "certification_and_documents": "认证与资料",
    "certification_hard": "认证是否硬性",
    "alternative_accepted": "是否接受替代",
    "production_site": "生产厂址",
    "technical_parameters": "技术参数",
    "samples": "样品",
    "attachments": "附件",
    "lot_number_question": "批号问题",
    "attachment_yarn_list": "纱线清单",
    "grs_equivalence": "再生等效性",
    "questions": "客户提问",
}
QUOTED_LINE = re.compile(r"^\s*>+")
QUOTE_HEADER = re.compile(r"^\s*(?:On .+ wrote:|发件人[:：]|From[:：]|-{2,}\s*(?:Original Message|Forwarded message)|-----Original Message-----)", re.I)
MAIL_HEADER = re.compile(r"^\s*\**(?:From|To|Cc|Subject|Date|Sent|发件人|收件人|主题|日期)\**\s*[:：]", re.I)
SEPARATOR = re.compile(r"^\s*-{3,}\s*$")
NEGATION = re.compile(r"no\s+longer\s+(?:need|require|want)|do\s+not\s+need|不再需要|取消|不需要", re.I)
SCOPE_STATEMENT = re.compile(r"(?:listed|covered|certified)\s+under|products?\s+appendix|only\s+covers", re.I)
REQUEST_STATEMENT = re.compile(r"\b(?:ask|asks|require|requires|required|need|needs|provide|send|confirm|please|must|mandatory|can\s+you|could\s+you|which)\b|要求|需要|提供|发送|确认|必须", re.I)
CERTIFICATE_NUMBER = re.compile(r"\b(?:CU\d{6}[A-Z]{3}-\d{4}-\d{8}|CN\d{2}/\d{6}|SH\d{3}\s?\d{6}|ISCC-PLUS-Cert-DE100-\d{8}|\d{5}[A-Z]\d{5}[A-Z]\d{3}|\d{11}[A-Z]\d{3})\b")


def fingerprint(text):
    return hashlib.sha256(text.strip().encode()).hexdigest()


def split_mail(text):
    """Split a pasted mail into its new content and the quoted history below it."""
    lines = text.replace("\r\n", "\n").split("\n")
    quote_start = None
    for index, line in enumerate(lines):
        if QUOTED_LINE.match(line) or QUOTE_HEADER.match(line):
            quote_start = index
            break
    if quote_start is None:
        return text.strip(), ""
    new_part = "\n".join(lines[:quote_start]).strip()
    quoted_part = "\n".join(lines[quote_start:]).strip()
    return (new_part or text.strip()), quoted_part


def strip_headers(text):
    """Drop the From/To/Subject block and separator lines so only the written message is analysed."""
    lines = [line for line in text.replace("\r\n", "\n").split("\n") if not MAIL_HEADER.match(line) and not SEPARATOR.match(line)]
    return "\n".join(lines).strip()


def _field(value, sequence, span, status="needs_confirmation", unit=None):
    item = {"value": value, "status": status, "source_message": sequence, "source_span": span}
    if unit:
        item["unit"] = unit
    return item


def _find(pattern, text, flags=re.I):
    return re.search(pattern, text, flags)


def _sentences(text):
    """Split into sentences without breaking on abbreviations, decimals or list numbers."""
    result = []
    for line in text.replace("\r\n", "\n").split("\n"):
        line = line.strip()
        if not line:
            continue
        for chunk in re.split(r"(?<=[。！？；])", line):
            chunk = chunk.strip()
            if not chunk:
                continue
            parts = [part.strip() for part in re.split(r"(?<=[.!?])\s+(?=[A-Z\"'(])", chunk) if part.strip()]
            merged = []
            for part in parts:
                if merged and re.fullmatch(r"\d+[.)]", merged[-1]):
                    merged[-1] = merged[-1] + " " + part
                elif merged and re.search(r"(?:\bno|\beq|\be\.g|\bi\.e|\bapprox|\bvs|\betc|\bkg|\bmt|\bco|\bltd|\binc)\.$", merged[-1], re.I):
                    merged[-1] = merged[-1] + " " + part
                else:
                    merged.append(part)
            result.extend(merged)
    return result


def _documents(text):
    found = []
    withdrawn = []
    for sentence in _sentences(text):
        negated = bool(NEGATION.search(sentence))
        if SCOPE_STATEMENT.search(sentence) and not REQUEST_STATEMENT.search(sentence):
            continue
        for token, canonical in sorted(DOCUMENT_ALIASES.items(), key=lambda pair: -len(pair[0])):
            if re.search(r"(?<![A-Za-z])" + re.escape(token) + r"(?![A-Za-z])", sentence, re.I) and canonical not in found:
                (withdrawn if negated else found).append(canonical)
        if re.search(r"color\s+data|色度", sentence, re.I):
            (withdrawn if negated else found).append("色度数据")
        if re.search(r"(?:3|three)\s+sampling\s+lots|三批", sentence, re.I):
            (withdrawn if negated else found).append("三批样品测试数据")
    return found, withdrawn


def extract_questions(text, sequence):
    """Numbered questions keep their number so the sales reply can answer them one by one."""
    questions = []
    for line in text.replace("\r\n", "\n").split("\n"):
        line = line.strip()
        if not line or not line.endswith(("?", "？")):
            continue
        match = re.match(r"^(?:[-•*]\s*)?(\d+)[.)、]\s*(.+)$", line)
        if match:
            questions.append({"number": match.group(1), "text": match.group(2).strip()[:240], "source_message": sequence, "status": "open"})
            continue
        for sentence in _sentences(line):
            if sentence.endswith(("?", "？")) and len(sentence) > 8:
                questions.append({"text": sentence[:240], "source_message": sequence, "status": "open"})
    return questions[:12]


LIST_FIELDS = ("products", "certification_and_documents", "questions")


def merge_field(key, previous, field):
    """Keep earlier list items unless the new mail states them again or withdraws them."""
    if not previous:
        return field
    if key not in LIST_FIELDS:
        return field
    old, new = previous.get("value"), field.get("value")
    if not isinstance(old, list) or not isinstance(new, list):
        return field
    withdrawn = [item for item in field.get("withdrawn", []) if item in old]
    merged = [item for item in old if item not in withdrawn]
    for item in new:
        if item not in merged:
            merged.append(item)
    result = dict(field)
    result["value"] = merged
    result["previous_value"] = old
    return result


def extract_requirements(text, sequence):
    """Extract customer facts from the new part of one mail. Only explicit statements count."""
    text = strip_headers(text)
    lower = text.lower()
    fields = {}
    codes = [re.sub(r"\s", "", code) for code in re.findall(product_pattern(), text.upper())]
    if not codes and ("大有光" in text or re.search(r"bright\s+(?:grade|chips?|pet)", lower)):
        codes = list(gloss_codes())
    codes = list(dict.fromkeys(codes))
    if codes:
        fields["products"] = _field(codes, sequence, "、".join(codes))

    first = _find(r"(?:first\s+order|initial\s+order|trial\s+order)[^\n\d]{0,24}?(\d+(?:\.\d+)?)\s*(?:MT|metric\s+tons?|吨)", text)
    if not first:
        first = _find(r"(\d+(?:\.\d+)?)\s*(?:MT|metric\s+tons?|吨)(?!\s*(?:per\s+month|每月|/\s*month))", text)
    if first:
        fields["first_order_tons"] = _field(first.group(1), sequence, first.group(0), unit="MT")

    monthly = _find(r"(\d+(?:\.\d+)?)\s*[–\-~至]\s*(\d+(?:\.\d+)?)\s*(?:MT|metric\s+tons?|吨)\s*(?:per\s+month|/\s*month|每月)", text)
    if monthly:
        fields["monthly_tons"] = _field([monthly.group(1), monthly.group(2)], sequence, monthly.group(0), unit="MT")
    else:
        single = _find(r"(\d+(?:\.\d+)?)\s*(?:MT|metric\s+tons?|吨)\s*(?:per\s+month|/\s*month|每月)", text)
        if single:
            fields["monthly_tons"] = _field(single.group(1), sequence, single.group(0), unit="MT")
    annual = _find(r"(\d+(?:\.\d+)?)\s*(?:MT|metric\s+tons?|吨)\s*(?:per\s+year|/\s*year|每年)", text)
    if annual:
        fields["annual_tons"] = _field(annual.group(1), sequence, annual.group(0), unit="MT")

    bag = _find(r"25\s*kg\s*/\s*(?:bag|袋)", text)
    if bag:
        fields["packaging"] = _field("25 kg/袋", sequence, bag.group(0))
    containers = _find(r"(\d+)\s*(?:x\s*)?FCL", text)
    if containers:
        fields["containers"] = _field(int(containers.group(1)), sequence, containers.group(0), unit="FCL")

    term = _find(r"\b(CFR|CIF|FOB|EXW|DDP|DAP)\s+([A-Za-z\u4e00-\u9fff][A-Za-z\u4e00-\u9fff\s]{1,30}?)(?=[,.;，。；\n]|$)", text)
    if term:
        place = term.group(2).strip()
        fields["trade_term"] = _field(f"{term.group(1).upper()} {place}", sequence, term.group(0))
        if term.group(1).upper() in ("CFR", "CIF", "DDP", "DAP"):
            fields["destination_port"] = _field(place, sequence, term.group(0))
    elif re.search(r"\bCFR\b", text):
        fields["trade_term"] = _field("CFR", sequence, _find(r"\bCFR\b", text).group(0))
    port = _find(r"(?:port\s+of\s+loading|起运港)[:：]?\s*([^\n,;，；]+)", text)
    if port:
        fields["origin_port"] = _field(port.group(1).strip(), sequence, port.group(0))
    destination = _find(r"(?:port\s+of\s+destination|destination\s+port|目的港)[:：]?\s*([^\n,;，；]+)", text)
    if destination:
        fields["destination_port"] = _field(destination.group(1).strip(), sequence, destination.group(0))

    window = _find(r"(?:delivery(?:\s+window)?|交货(?:时间|期)?)[:：]?\s*([^\n,;，；。]+)", text)
    if window:
        value = window.group(1).strip()
        if re.search(r"early\s+jan", value, re.I):
            value = "1 月初"
        fields["delivery_window"] = _field(value[:80], sequence, window.group(0)[:120])
    elif re.search(r"early\s+jan|1\s*月初", lower):
        match = _find(r"early\s+jan(?:uary)?|1\s*月初", text)
        fields["delivery_window"] = _field("1 月初", sequence, match.group(0))
    schedule = _find(r"(?:shipment|shipping|etd|船期)[:：]?\s*([^\n,;，；。]+)", text)
    if schedule:
        fields["shipping_schedule"] = _field(schedule.group(1).strip()[:80], sequence, schedule.group(0)[:120])
    payment = _find(r"(?:payment(?:\s+terms)?|账期|付款条件)[:：]?\s*([^\n,;，；。]+)", text)
    if payment:
        value = payment.group(1).strip()
        if re.search(r"30\s*days", value, re.I):
            value = "30 天"
        fields["payment_terms"] = _field(value[:80], sequence, payment.group(0)[:120])
    elif re.search(r"payment\s+30\s+days|30\s*天", lower):
        match = _find(r"payment\s+30\s+days|30\s*天", text)
        fields["payment_terms"] = _field("30 天", sequence, match.group(0))
    currency = _find(r"\b(USD|CNY|RMB|EUR)\b", text)
    if currency and re.search(r"price|报价|单价", lower):
        fields["currency"] = _field(currency.group(1).upper(), sequence, currency.group(0))

    if re.search(r"apparel|textile|纺织|服装|纱线", text):
        match = _find(r"apparel(?:\s+yarn)?|textile(?:\s+industry)?|纺织|服装|纱线", text)
        fields["industry"] = _field("纺织" if re.search(r"textile|纺织", text) else "服装品牌", sequence, match.group(0))
    end_use = _find(r"end[- ]use[:：]?\s*([^,.;\n]{2,60})", text) or _find(r"最终用途[:：]?\s*([^,。；\n]{2,60})", text) or _find(r"\b(SS\d{2}(?:\s+(?:yarn\s+)?program(?:me)?|collection))", text)
    if end_use:
        fields["end_use"] = _field(end_use.group(1).strip(), sequence, end_use.group(0)[:120])
    if re.search(r"\bBrazil\b|巴西", text):
        fields["market"] = _field("巴西", sequence, _find(r"\bBrazil\b|巴西", text).group(0))

    documents, withdrawn = _documents(text)
    if documents or withdrawn:
        fields["certification_and_documents"] = {**_field(documents, sequence, "、".join(documents)), "withdrawn": withdrawn}
    brand = _find(r"our\s+brand\s+(?:asks|requires|demands)[^\n.;]*|品牌(?:要求|指定)[^\n。；]*", text)
    if brand:
        fields["brand_requirement"] = _field(brand.group(0).strip()[:160], sequence, brand.group(0)[:160])
    alternative = _find(r"equivalent\s+recycled\s+proof|同等再生证明|等效", text)
    if alternative:
        fields["alternative_accepted"] = _field(True, sequence, alternative.group(0))
    hard = _find(r"specifically\s+asks\s+for\s+GRS(?:\s+chips?)?|(GRS|OEKO-TEX|ISCC PLUS|REACH SVHC)[^\n.;]{0,40}?(?:mandatory|必须|硬性)", text)
    if hard:
        fields["certification_hard"] = _field(True, sequence, hard.group(0))

    primary = _find(r"(%s)\s+as\s+(?:the\s+)?primary" % product_pattern(), text)
    backup = _find(r"(%s)\s+as\s+(?:the\s+)?backup" % product_pattern(), text)
    if primary or backup:
        preference = {}
        if primary:
            preference["primary"] = primary.group(1)
        if backup:
            preference["backup"] = backup.group(1)
        fields["product_preference"] = _field(preference, sequence, (primary or backup).group(0))

    questions = extract_questions(text, sequence)
    if questions:
        fields["questions"] = _field(questions, sequence, "客户邮件中的提问")
    if re.search(r"yarn\s+list\s+attached|attached[^\n]*yarn\s+list|随附[^\n]*纱线清单", text, re.I):
        match = _find(r"yarn\s+list\s+attached|attached[^\n]*yarn\s+list|随附[^\n]*纱线清单", text)
        fields["attachment_yarn_list"] = _field("客户称已附纱线清单，粘贴内容未包含附件", sequence, match.group(0), status="missing_attachment")
    elif re.search(r"share\s+(?:the\s+)?yarn\s+list|提供[^\n]*纱线清单", text, re.I):
        match = _find(r"share\s+(?:the\s+)?yarn\s+list|提供[^\n]*纱线清单", text)
        fields["attachment_yarn_list"] = _field("客户将提供纱线清单", sequence, match.group(0))
    lot = _find(r"lot\s*no\.?[^\n?]*\?|批号[^\n？]*？?", text)
    if lot:
        fields["lot_number_question"] = _field(lot.group(0).strip()[:160], sequence, lot.group(0)[:160])
    samples = _find(r"(?:arrange|provide)[^\n.]*sampling\s+lots[^\n.]*|样品[^\n。]*", text)
    if samples:
        fields["samples"] = _field(samples.group(0).strip()[:160], sequence, samples.group(0)[:160])
    for sentence in _sentences(text):
        if re.search(r"\battached\b|附件", sentence, re.I) and "yarn" not in sentence.lower() and "纱线" not in sentence:
            fields["attachments"] = _field(sentence[:160], sequence, sentence[:160], status="missing_attachment")
            break
    delivery_date = _find(r"(20\d{2})\s*[-年/]\s*(\d{1,2})\s*[-月/]\s*(\d{1,2})\s*日?\s*(?:前|之前|以前)?\s*(?:到货|交货|交付|送达|deliver)", text)
    if not delivery_date:
        delivery_date = _find(r"(?:到货|交货|交付|送达|deliver(?:y|ed)?)\s*(?:日期|时间)?[:：]?\s*(20\d{2})\s*[-年/]\s*(\d{1,2})\s*[-月/]\s*(\d{1,2})", text)
    if delivery_date:
        value = f"{int(delivery_date.group(1)):04d}-{int(delivery_date.group(2)):02d}-{int(delivery_date.group(3)):02d}"
        fields["delivery_date"] = _field(value, sequence, delivery_date.group(0))
    site = _find(r"(?:生产厂址|生产基地|生产地|production\s+site)[:：]?\s*(?:为|是|在)?\s*([^\n,;，；。]+)", text)
    if site:
        fields["production_site"] = _field(site.group(1).strip()[:60], sequence, site.group(0)[:120])
    if re.search(r"国内交付|国内交货|境内交付", text):
        match = _find(r"国内交付|国内交货|境内交付", text)
        fields["trade_term"] = _field("国内交付", sequence, match.group(0))
    return fields


def extract_claims(text, sequence):
    """Collect statements made in a sales mail that are not evidence by themselves."""
    claims = []
    for sentence in _sentences(text):
        if re.search(r"\battached\b|附件", sentence, re.I):
            claims.append({"kind": "附件", "statement": sentence[:200], "source_message": sequence, "status": "unverified"})
    for match in QUOTE_PATTERN.finditer(text):
        amount = match.group(1) or match.group(2)
        unit = "USD" if re.search(r"USD", match.group(0), re.I) else "CNY"
        claims.append({"kind": "价格", "statement": match.group(0), "amount": amount, "currency": unit, "source_message": sequence, "status": "unverified"})
    for match in CERTIFICATE_NUMBER.finditer(text):
        claims.append({"kind": "证书编号", "statement": match.group(0), "source_message": sequence, "status": "unverified"})
    return claims


def detect_negotiation(text, sequence):
    events = []
    for match in QUOTE_PATTERN.finditer(text):
        amount = match.group(1) or match.group(2)
        unit = "USD" if re.search(r"USD", match.group(0), re.I) else "CNY"
        events.append({"event_type": "报价", "amount": Decimal(amount), "currency": unit, "unit": "kg", "source_message": sequence, "source_span": match.group(0)})
    counter = _find(r"counter[- ]?offer[^\n]*|还价[^\n]*|can\s+you\s+do[^\n?]*", text)
    if counter:
        events.append({"event_type": "还价", "source_message": sequence, "source_span": counter.group(0)[:160]})
    accept = _find(r"we\s+accept[^\n]*|accepted[^\n]*|接受[^\n]*|确认下单[^\n]*|place\s+(?:the\s+)?order[^\n]*", text)
    if accept:
        events.append({"event_type": "接受", "source_message": sequence, "source_span": accept.group(0)[:160]})
    reject = _find(r"too\s+(?:high|expensive)[^\n]*|price\s+is\s+high[^\n]*|偏高[^\n]*|太贵[^\n]*", text)
    if reject:
        events.append({"event_type": "拒绝", "source_message": sequence, "source_span": reject.group(0)[:160]})
    return events
