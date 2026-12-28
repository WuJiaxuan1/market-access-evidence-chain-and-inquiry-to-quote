"""Read the archived certificates into structured facts: scope rows, sites, validity and limitations."""
import re
from datetime import date

from .documents import cells_between, column_starts, find_line, line_text, page_lines, read_row, read_text
from .enterprise_data import certificate_narratives, product_keywords, site_aliases
from .parsing import chip_codes


def _site_from_tokens(text):
    """Map a plant token found in a certificate onto the site name used in the controlled data."""
    for token, name in site_aliases().items():
        if token and token in (text or ""):
            return name
    return ""


def _join(first, second):
    first = (first or "").strip()
    second = (second or "").strip()
    if not first:
        return second
    if not second:
        return first
    return first + " " + second


def _tight(text):
    """Remove the line break spaces that PDF extraction leaves between Chinese characters."""
    return re.sub(r"(?<=[\u4e00-\u9fff])\s+(?=[\u4e00-\u9fff])", "", text or "")


def _iso(text):
    match = re.search(r"(\d{4})-(\d{2})-(\d{2})", text or "")
    return date(int(match.group(1)), int(match.group(2)), int(match.group(3))) if match else None


def _dotted(text):
    match = re.search(r"(\d{2})\.(\d{2})\.(\d{4})", text or "")
    return date(int(match.group(3)), int(match.group(2)), int(match.group(1))) if match else None


def _chinese_date(text):
    match = re.search(r"(\d{4})\s*年\s*(\d{1,2})\s*月\s*(\d{1,2})\s*日", text or "")
    return date(int(match.group(1)), int(match.group(2)), int(match.group(3))) if match else None


def _standard(text):
    match = re.match(r"\s*(GRS|RCS)\s*\(([^)]+)\)", text or "")
    if match:
        return match.group(1), match.group(2)
    return (text or "").strip(), ""


def _product_codes_for(detail):
    text = (detail or "").upper()
    keywords = product_keywords()
    matched = [code for code, words in keywords.items() if words and any(word.upper() in text for word in words)]
    if matched:
        return matched
    if "FULL-DULL" in text or "全消光" in text:
        return []
    if re.search(r"\bPET\b", text):
        return list(chip_codes())
    if "CHIP" in text or "PELLET" in text or "切片" in text:
        return list(chip_codes())
    return []


def parse_grs(path):
    pages = read_text(path)
    first = pages[0] if pages else ""
    number = re.search(r"Scope Certificate Number:\s*(\S+)", first)
    version = re.search(r"Scope Certificate Version Number:\s*(\S+)", first)
    valid_to = _iso(re.search(r"This certificate is valid until:\s*([\d-]+)", first).group(1)) if re.search(r"This certificate is valid until:\s*([\d-]+)", first) else None
    issued = _iso(re.search(r"Zwolle,\s*([\d-]+)", first).group(1)) if re.search(r"Zwolle,\s*([\d-]+)", first) else None
    products = []
    lines = page_lines(path, 2)
    header = find_line(lines, "Product", "category")
    if header is not None:
        starts = column_starts(lines[header])
        end = find_line(lines, "Note:", start=header + 1)
        current = None
        for line in lines[header + 1 : end if end is not None else len(lines)]:
            values = (read_row(line, starts, margin=4) + ["", "", "", "", ""])[:5]
            category, detail, material, standard, facility = values
            if not any(values):
                continue
            if category and detail:
                current = {"category": category, "detail": detail, "material": material, "standard": standard, "facility": facility, "page": 2}
                products.append(current)
            elif current is not None:
                for key, value in zip(("category", "detail", "material", "standard", "facility"), values):
                    current[key] = _join(current[key], value)
    scopes = []
    for row in products:
        standard, label = _standard(row["standard"])
        scopes.append({
            "standard": standard,
            "label": label,
            "product_category": row["category"],
            "product_detail": row["detail"],
            "material": row["material"],
            "facility_number": row["facility"],
            "page": 2,
            "product_codes": _product_codes_for(row["detail"] + " " + row["material"]),
        })
    facilities = _grs_facilities(path)
    codes = sorted({code for row in scopes for code in row["product_codes"]})
    narrative = certificate_narratives("GRS / RCS")
    return {
        "kind": "GRS / RCS",
        "title": "范围证书",
        "document_number": number.group(1) if number else "",
        "version": version.group(1) if version else "",
        "issuer": "Control Union Certifications B.V.",
        "issued_at": issued,
        "valid_to": valid_to,
        "site": narrative.get("site", ""),
        "pages": "1-3",
        "product_codes": codes,
        "scope": narrative.get("scope", "适用范围见原件第 2 页产品附页。"),
        "limitations": narrative.get("limitations", "范围证书不能证明已交付货物为 GRS/RCS 认证；交付批次须凭有效交易证书 TC 证明。"),
        "summary": narrative.get("summary", ""),
        "scopes": scopes,
        "facilities": facilities,
    }


def _grs_facilities(path):
    lines = page_lines(path, 3)
    sections = []
    for index, line in enumerate(lines):
        text = line_text(line)
        if "Site Appendix" in text:
            sections.append((index, "主场所"))
        elif "Associated Subcontractor Appendix" in text:
            sections.append((index, "关联分包商"))
        elif "Independently Certified Subcontractor Appendix" in text:
            sections.append((index, "独立认证分包商"))
    records = []
    for position, (start, role) in enumerate(sections):
        stop = sections[position + 1][0] if position + 1 < len(sections) else len(lines)
        header = find_line(lines, "TE-ID", start=start)
        if header is None or header >= stop:
            continue
        starts = column_starts(lines[header])
        width = len(starts)
        fields = []
        for index, cell in enumerate(lines[header]["cells"]):
            label = (cell[0] + " " + (lines[header + 1]["cells"][index][0] if header + 1 < stop and index < len(lines[header + 1]["cells"]) and not lines[header + 1]["cells"][index][0].startswith("TE-") else "")).lower()
            if "te-id" in label:
                fields.append("name")
            elif "certification" in label:
                fields.append("body")
            elif "expiry" in label:
                fields.append("expiry")
            elif "address" in label:
                fields.append("address")
            elif "process" in label:
                fields.append("process")
            elif "standard" in label:
                fields.append("standards")
            else:
                fields.append("")
        if width == 5:
            fields = ["name", "address", "process", "", "standards"]
        current = None
        complete = False
        for line in lines[header + 1 : stop]:
            text = line_text(line)
            if "Place and date of issue" in text or text.startswith("V20"):
                break
            values = (read_row(line, starts) + [""] * width)[:width]
            name = values[0]
            if name and not name.startswith("TE-") and complete:
                records.append(_facility(current, role))
                current = None
                complete = False
            if current is None:
                current = {"name": "", "te_id": "", "body": "", "expiry": "", "address": "", "process": "", "standards": ""}
            if name.startswith("TE-"):
                current["te_id"] = name
                complete = True
            for field, value in zip(fields, values):
                if not field or not value:
                    continue
                if field == "name":
                    if not value.startswith("TE-"):
                        current["name"] = _join(current["name"], value)
                else:
                    current[field] = _join(current[field], value)
        if current is not None and (current["name"] or current["te_id"]):
            records.append(_facility(current, role))
    return records


def _facility(record, role):
    return {
        "role": role,
        "name": _tight(record["name"]),
        "facility_number": record["te_id"],
        "certification_body": record["body"],
        "valid_to": _iso(record["expiry"]),
        "address": record["address"],
        "process": record["process"],
        "standards": record["standards"],
        "page": 3,
    }


def parse_oeko(path):
    pages = read_text(path)
    first = pages[0] if pages else ""
    number = re.search(r"SH\d{3}\s?\d{6}", first)
    valid_to = _dotted(re.search(r"有效期至\s*([\d.]+)", first).group(1)) if re.search(r"有效期至\s*([\d.]+)", first) else None
    issued = _iso(re.search(r"Zürich,\s*([\d-]+)", first).group(1)) if re.search(r"Zürich,\s*([\d-]+)", first) else None
    scopes = []
    lines = page_lines(path, 2)
    header = find_line(lines, "产品名称")
    if header is not None:
        starts = column_starts(lines[header])
        end = find_line(lines, "限制", start=header + 1)
        current = None
        for line in lines[header + 1 : end if end is not None else len(lines)]:
            values = (read_row(line, starts) + [""] * 7)[: len(starts)]
            number_cell, name, restriction = values[0], values[1], values[3] if len(values) > 3 else ""
            level = values[4] if len(values) > 4 else ""
            category = values[6] if len(values) > 6 else ""
            if re.fullmatch(r"\d", number_cell) and name:
                current = {"name": name, "restriction": restriction, "level": level, "category": category, "page": 2}
                scopes.append(current)
            elif current is not None:
                current["name"] = _join(current["name"], name)
                current["restriction"] = _join(current["restriction"], restriction)
                current["level"] = _join(current["level"], level)
                current["category"] = _join(current["category"], category)
    rows = []
    for row in scopes:
        name = re.sub(r"\s*\d$", "", row["name"]).strip()
        rows.append({
            "standard": "OEKO-TEX ECO PASSPORT",
            "label": "ECO PASSPORT",
            "product_detail": name,
            "restriction": row["restriction"],
            "note": f"ZDHC {row['level']}；{row['category']}",
            "page": 2,
            "product_codes": _product_codes_for(name),
        })
    codes = sorted({code for row in rows for code in row["product_codes"]})
    narrative = certificate_narratives("OEKO-TEX ECO PASSPORT")
    return {
        "kind": "OEKO-TEX ECO PASSPORT",
        "title": "生态护照",
        "document_number": number.group(0).replace("  ", " ") if number else "",
        "issuer": "TESTEX AG",
        "issued_at": issued,
        "valid_to": valid_to,
        "site": narrative.get("site", ""),
        "pages": "1-2",
        "product_codes": codes,
        "scope": narrative.get("scope", "认证产品范围见原件第 2 页附件。"),
        "limitations": narrative.get("limitations", ""),
        "summary": narrative.get("summary", ""),
        "scopes": rows,
        "facilities": [],
    }


def parse_iscc(path):
    pages = read_text(path)
    first = pages[0] if pages else ""
    number = re.search(r"ISCC-PLUS-Cert-DE100-(\d+)", first)
    period = re.search(r"valid from\s*([\d.]+)\s*to\s*([\d.]+)", first)
    site_type = re.search(r"certified as:\s*\n\s*([^\n]+)", first)
    address = re.search(r"[A-Z][A-Za-z ,.&]*Co\., Ltd\.\s*\n((?:[^\n]+\n){1,3}?)(?:CHINA|operating)", first)
    version = re.search(r"Version / Date:\s*([^\n]+)", first)
    issued = _dotted(re.search(r"Emstek,\s*([\d.]+)", first).group(1)) if re.search(r"Emstek,\s*([\d.]+)", first) else None
    address_text = re.sub(r"\s+", " ", address.group(1)).strip() if address else ""
    site = _site_from_tokens(address_text)
    rows = []
    lines = page_lines(path, 2)
    header = find_line(lines, "Input", "material")
    if header is not None:
        body = []
        for line in lines[header + 1 :]:
            cells = line["cells"]
            if not cells or not cells[0][0]:
                continue
            if re.fullmatch(r"\d", cells[0][0]):
                break
            if len(cells) >= 3:
                body.append(line)
        if body:
            starts = [cell[1] for cell in body[0]["cells"]]
            for line in body:
                values = read_row(line, starts)
                if not (values[0] and values[1]):
                    continue
                rows.append({"standard": "ISCC PLUS", "label": "ISCC PLUS", "input_material": values[0], "output_material": values[1], "note": "质量平衡；附加项未启用", "page": 2, "product_codes": _product_codes_for(values[1])})
    outputs = "、".join(dict.fromkeys(row["output_material"] for row in rows))
    inputs = "、".join(dict.fromkeys(row["input_material"] for row in rows))
    codes = sorted({code for row in rows for code in row["product_codes"]})
    return {
        "kind": "ISCC PLUS",
        "title": "ISCC PLUS 证书",
        "document_number": number.group(1) if number else "",
        "version": version.group(1).strip() if version else "",
        "issuer": "SGS-International Certification Services GmbH",
        "issued_at": issued,
        "valid_from": _dotted(period.group(1)) if period else None,
        "valid_to": _dotted(period.group(2)) if period else None,
        "site": site,
        "address": address_text,
        "pages": "1-2",
        "product_codes": codes,
        "scope": f"场所类型：{site_type.group(1).strip() if site_type else '待核实'}；投入 {inputs}，产出 {outputs}；监管链选项为质量平衡。",
        "limitations": "证书按场所与产出范围适用；文件名尾字母不是证号。证书版本以正文记载为准。",
        "summary": f"{site}场所：投入 {inputs}，产出 {outputs}。",
        "scopes": rows,
        "facilities": [],
    }


def parse_lca(path):
    pages = read_text(path)
    text = "\n".join(pages)
    first = pages[0] if pages else ""
    number = re.search(r"CN\d{2}/\d{6}", first)
    site_text = re.search(r"生产地址[:：]\s*([^\n]+)", first)
    product = re.search(r"产品\s*\n\s*([^\n]+)", first)
    issued = _chinese_date(re.search(r"颁发日期[:：]\s*([^\n]+)", first).group(1)) if re.search(r"颁发日期[:：]\s*([^\n]+)", first) else None
    boundary = re.search(r"系统边界[:：]\s*(.+?)\s*数据周期", text, re.S)
    period = re.search(r"数据周期\s*/\s*时间覆盖范围[:：]\s*([^\n]+)", text)
    climate = re.search(r"Climate change\s+([\d.Ee+*-]+)\s*kg CO2 eq", text)
    report_date = _chinese_date(re.search(r"报告日期[:：]\s*([^\n]+)", text).group(1)) if re.search(r"报告日期[:：]\s*([^\n]+)", text) else None
    qualified = "保留意见" in text
    re_review = "变化幅度超过 10%" in text
    product_name = re.sub(r"\s+", "", product.group(1)) if product else ""
    site = _site_from_tokens(site_text.group(1)) if site_text else ""
    output = "PET" if "PET" in product_name.upper() else ("PTA" if "对苯二甲酸" in product_name else "")
    narrative = certificate_narratives("LCA")
    limitation = narrative.get("limitation", "声明不设固定到期日；结果变化超过 10% 须由核查机构重新评审。")
    if qualified:
        limitation = narrative.get("qualified_limitation", "") + limitation
    boundary_text = re.sub(r"\s+", "", boundary.group(1)) if boundary else "待核实"
    period_text = re.sub(r"\s+", "", period.group(1)) if period else "待核实"
    return {
        "kind": "LCA",
        "title": "生命周期评价核查声明",
        "document_number": number.group(0) if number else "",
        "issuer": "通标标准技术服务有限公司（SGS）",
        "issued_at": issued,
        "valid_to": None,
        "site": site,
        "pages": f"1-{len(pages)}",
        "product_codes": _product_codes_for(product_name),
        "scope": f"产品：{product_name}；系统边界：{boundary_text}；数据周期：{period_text}。",
        "limitations": limitation,
        "summary": f"{site} {product_name}，气候变化 {climate.group(1) if climate else '待核实'} kg CO₂ eq./kg；未指名具体牌号。" + ("存在绿色电力保留意见。" if qualified else ""),
        "climate_change": climate.group(1) if climate else "",
        "report_date": report_date,
        "qualified": qualified,
        "re_review_required": re_review,
        "scopes": [{"standard": "LCA", "label": "ISO 14040/14044", "output_material": output, "product_detail": product_name, "page": 1, "product_codes": _product_codes_for(product_name)}],
        "facilities": [],
    }


def parse_iso(path, certificates=None):
    """The ISO file is a scan without a text layer; facts are entered from the reviewed pages."""
    entries = []
    for item in certificates or []:
        valid_from = date.fromisoformat(item["valid_from"])
        valid_to = date.fromisoformat(item["valid_to"])
        entries.append({
            "kind": "ISO",
            "title": item["title"],
            "document_number": item["document_number"],
            "issuer": item["issuer"],
            "issued_at": valid_from,
            "valid_from": valid_from,
            "valid_to": valid_to,
            "site": item["site"],
            "pages": item["pages"],
            "product_codes": list(item["product_codes"]),
            "scope": item["scope"],
            "limitations": item["limitations"],
            "summary": f"{item['standard']}，证书编号 {item['document_number']}，有效期 {valid_from.isoformat()} 至 {valid_to.isoformat()}。",
            "scopes": [{"standard": item["standard"], "label": item["standard"], "product_detail": item["scope_detail"], "page": 1, "product_codes": list(item["product_codes"])}],
            "facilities": [],
            "manual_entry": True,
        })
    return entries
