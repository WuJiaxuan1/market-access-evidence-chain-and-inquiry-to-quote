"""Read the technical data sheets into structured rows and compare the Chinese and English versions."""
import re
from decimal import Decimal, InvalidOperation

from .documents import column_starts, find_line, line_text, page_lines, read_row

HEADER = {"zh": ("项目", "单位"), "en": ("Item", "Unit")}
END = {"zh": "注意事项", "en": "precautions"}
CJK = re.compile(r"[\u4e00-\u9fff]")


def join_text(first, second):
    first = (first or "").strip()
    second = (second or "").strip()
    if not first:
        return second
    if not second:
        return first
    if CJK.search(first[-1]) or CJK.search(second[0]):
        return first + second
    return first + " " + second


def normalize(text):
    return re.sub(r"\s+", "", text or "").replace("／", "/").replace("，", ",").replace("：", ":").replace("（", "(").replace("）", ")")


def parse_bounds(standard):
    """Return the numeric bounds of a specification text, or None when the value is not a bound."""
    text = normalize(standard)
    if not text:
        return None
    tolerance = re.fullmatch(r"(\d+(?:\.\d+)?)±(\d+(?:\.\d+)?)", text)
    if tolerance:
        centre, spread = Decimal(tolerance.group(1)), Decimal(tolerance.group(2))
        return {"lower": centre - spread, "upper": centre + spread, "lower_inclusive": True, "upper_inclusive": True}
    span = re.fullmatch(r"(\d+(?:\.\d+)?)[-–~](\d+(?:\.\d+)?)", text)
    if span:
        return {"lower": Decimal(span.group(1)), "upper": Decimal(span.group(2)), "lower_inclusive": True, "upper_inclusive": True}
    single = re.fullmatch(r"([≤≥<>＜＞])\s*(\d+(?:\.\d+)?)", text)
    if single:
        sign, value = single.group(1), Decimal(single.group(2))
        if sign in "≤＜<":
            return {"lower": None, "upper": value, "lower_inclusive": False, "upper_inclusive": sign == "≤"}
        return {"lower": value, "upper": None, "lower_inclusive": sign == "≥", "upper_inclusive": False}
    return None


def _row(name, unit, standard, method, page, raw):
    bounds = parse_bounds(standard)
    row = {"item": name, "unit": unit, "standard": standard, "method": method, "page": page, "raw": raw, "bounds": bounds}
    if bounds:
        row.update(bounds)
    return row


def parse_spec_table(path, page_number, language):
    """Read one specification table. Rows that cannot be read cleanly are returned with needs_review set."""
    lines = page_lines(path, page_number)
    header = find_line(lines, *HEADER[language])
    if header is None:
        return []
    starts = column_starts(lines[header])
    if len(starts) < 4:
        return []
    end = find_line(lines, END[language], start=header + 1)
    body = lines[header + 1 : end if end is not None else len(lines)]
    rows = []
    pending_item = pending_standard = pending_method = ""
    group = None
    for line in body:
        values = (read_row(line, starts) + ["", "", "", ""])[:4]
        item, unit, standard, method = values
        raw = line_text(line)
        filled = [bool(item), bool(unit), bool(standard), bool(method)]
        if filled == [True, False, False, False]:
            if group is not None and group["subs"]:
                group["pending_label"] = join_text(group.get("pending_label", ""), item)
            else:
                pending_item = join_text(pending_item, item)
            continue
        if filled == [False, False, False, True]:
            pending_method = join_text(pending_method, method)
            continue
        if filled == [False, False, True, False]:
            pending_standard = join_text(pending_standard, standard)
            continue
        if not item and not standard:
            continue
        if filled[0] and filled[2] and not filled[1] and not filled[3]:
            if group is None:
                group = {"name": pending_item or item, "subs": [], "unit": "", "method": "", "page": page_number, "raw": raw, "pending_label": ""}
                pending_item = ""
            label = join_text(pending_item, item)
            pending_item = ""
            if group["subs"] and not item:
                group["subs"][-1]["standard"] = join_text(group["subs"][-1]["standard"], standard)
            else:
                group["subs"].append({"label": label, "standard": standard, "raw": raw})
            continue
        if group is not None:
            label = join_text(group.pop("pending_label", "") or pending_item, item)
            pending_item = ""
            group["subs"].append({"label": label, "standard": standard, "raw": raw})
            group["unit"] = group["unit"] or unit
            group["method"] = group["method"] or method
            unit, method = group["unit"], group["method"]
            for sub in group["subs"]:
                name = join_text(group["name"], "·") + " " + sub["label"] if sub["label"] else group["name"]
                rows.append(_row(name.strip(), unit, sub["standard"], method, page_number, sub["raw"]))
            group = None
            pending_item = pending_standard = pending_method = ""
            continue
        name = join_text(pending_item, item)
        standard = join_text(pending_standard, standard)
        method = join_text(pending_method, method)
        pending_item = pending_standard = pending_method = ""
        row = _row(name, unit, standard, method, page_number, raw)
        if not method:
            row["needs_review"] = True
        rows.append(row)
    if group is not None:
        for sub in group["subs"]:
            name = join_text(group["name"], "·") + " " + sub["label"] if sub["label"] else group["name"]
            row = _row(name.strip(), group["unit"], sub["standard"], group["method"], page_number, sub["raw"])
            row["needs_review"] = True
            rows.append(row)
    rows = _strip_footnote_marks(rows)
    return rows


def _strip_footnote_marks(rows):
    """A lone digit that starts a row is a footnote mark printed on the previous row; it is not part of the item name."""
    for index, row in enumerate(rows):
        match = re.match(r"^(\d)\s+(\S.*)$", row["item"])
        if not match:
            continue
        row["item"] = match.group(2)
        row["footnote"] = match.group(1)
        if index and re.fullmatch(r"[A-Za-z]+", rows[index - 1]["item"] or ""):
            rows[index - 1]["item"] += match.group(1)
    return rows


def compare_languages(chinese, english):
    """Compare two versions row by row and return the differences that need a human decision."""
    differences = []
    if len(chinese) != len(english):
        differences.append({"field": "行数", "zh": str(len(chinese)), "en": str(len(english)), "severity": "warning"})
    for index, (zh_row, en_row) in enumerate(zip(chinese, english), start=1):
        zh_bounds, en_bounds = zh_row.get("bounds"), en_row.get("bounds")
        if (zh_bounds or en_bounds) and zh_bounds != en_bounds:
            differences.append({"field": f"第 {index} 行指标范围", "item_zh": zh_row["item"], "item_en": en_row["item"], "zh": zh_row["standard"], "en": en_row["standard"], "severity": "warning"})
        if normalize(zh_row["method"]) != normalize(en_row["method"]):
            differences.append({"field": f"第 {index} 行检测方法", "item_zh": zh_row["item"], "item_en": en_row["item"], "zh": zh_row["method"], "en": en_row["method"], "severity": "warning"})
        elif normalize(zh_row["unit"]) != normalize(en_row["unit"]):
            differences.append({"field": f"第 {index} 行单位表述", "item_zh": zh_row["item"], "item_en": en_row["item"], "zh": zh_row["unit"], "en": en_row["unit"], "severity": "info"})
    return differences
