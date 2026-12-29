"""Read a certificate and suggest the fields a person still has to check.

The text layer of a PDF is read first. A scan without a text layer is sent to
a vision model through the SiliconFlow compatible OpenAI endpoint. Whatever
happens, this module never raises: a certificate that cannot be read is
handed back as a form the user fills in by hand.
"""
import json
import os
import re

from .documents import page_count, read_text, render_pages
from .enterprise_data import product_keywords, site_aliases

KINDS = ("GRS / RCS", "ISCC PLUS", "OEKO-TEX ECO PASSPORT", "LCA", "ISO", "TDS")
ISSUERS = (
    "Control Union Certifications B.V.",
    "Control Union",
    "OEKO-TEX",
    "Intertek",
    "ISCC",
    "TÜV",
    "SGS",
    "GRS",
)
VISION_MODELS = (
    "Qwen/Qwen2.5-VL-72B-Instruct",
    "Qwen/Qwen2-VL-72B-Instruct",
    "Qwen/Qwen2.5-VL-7B-Instruct",
)
VISION_WORDS = ("image", "vision", "multimodal", "multi-modal", "图片", "视觉", "多模态")
PROMPT = (
    "你是一名证书识别助手。请阅读这张证书图片，只输出一个 JSON 对象，不要任何解释或 markdown 代码块。\n"
    "JSON 的键固定为：title, kind, document_number, site, valid_from, valid_to, product_codes, issuer, issued_at, summary。\n"
    "kind 只能取以下之一：GRS / RCS、ISCC PLUS、OEKO-TEX ECO PASSPORT、LCA、ISO、TDS；无法判断时留空字符串。\n"
    "日期统一写成 YYYY-MM-DD；没有的字段留空字符串；product_codes 是字符串数组。"
)


def _text_of(path):
    """The whole text layer of the document."""
    pages = read_text(path) or []
    return "\n".join(pages)


def _dates(text):
    """Every date the document mentions, in several notations."""
    found = []
    for match in re.finditer(r"(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})", text):
        found.append((match.group(0), f"{int(match.group(1)):04d}-{int(match.group(2)):02d}-{int(match.group(3)):02d}"))
    for match in re.finditer(r"(\d{1,2})\.(\d{1,2})\.(\d{4})", text):
        found.append((match.group(0), f"{int(match.group(3)):04d}-{int(match.group(2)):02d}-{int(match.group(1)):02d}"))
    for match in re.finditer(r"(\d{4})\s*年\s*(\d{1,2})\s*月\s*(\d{1,2})\s*日", text):
        found.append((match.group(0), f"{int(match.group(1)):04d}-{int(match.group(2)):02d}-{int(match.group(3)):02d}"))
    return found


def _date_after(text, labels):
    """The first date that follows one of the given labels."""
    for label in labels:
        for match in re.finditer(re.escape(label), text, re.I):
            window = text[match.end() : match.end() + 60]
            for _raw, iso in _dates(window):
                return iso
    return ""


def _document_number(text):
    """The certificate number, whichever notation the issuer used."""
    patterns = (
        r"(?:Certificate\s*(?:Number|No\.?)|证书编号|證書編號|文件编号)\s*[:：]?\s*([A-Z0-9][A-Z0-9/\-\. ]{4,40})",
        r"\b(ISCC-PLUS-Cert-DE100-\d{6,12}[A-Z])\b",
        r"\b(CU\d{6}[A-Z]{3}-\d{4}-\d{6,10})\b",
        r"\b(CN\d{2}/\d{6})\b",
        r"\b(SH\d{3}\s?\d{6})\b",
        r"\b(\d{5}[A-Z]\d{5}[A-Z]\d{3})\b",
        r"\b(\d{11}[A-Z]\d{3})\b",
        r"\b(No\.\s*[A-Z0-9][A-Z0-9/\-\.]{5,30})",
    )
    for pattern in patterns:
        match = re.search(pattern, text, re.I)
        if match:
            return re.sub(r"\s+", " ", match.group(1)).strip(" .,:;")
    return ""


def _issuer(text):
    """The body that issued the certificate."""
    for name in ISSUERS:
        if name.lower() in text.lower():
            return name
    return ""


def _kind(text):
    """The kind of document, or an empty string when it cannot be told."""
    lowered = text.lower()
    if "iscc" in lowered:
        return "ISCC PLUS"
    if "oeko" in lowered or "eco passport" in lowered:
        return "OEKO-TEX ECO PASSPORT"
    if "grs" in lowered or "global recycled" in lowered:
        return "GRS / RCS"
    if "lca" in lowered or "life cycle" in lowered or "生命周期" in text:
        return "LCA"
    if "iso" in lowered and ("certificate" in lowered or "证书" in text):
        return "ISO"
    if "technical data sheet" in lowered or "tds" in lowered or "技术指标" in text or "技术数据" in text:
        return "TDS"
    return ""


def _site(text):
    """The plant the certificate belongs to."""
    for token, site in site_aliases().items():
        if token and str(token).lower() in text.lower():
            return site
    return ""


def _product_codes(text):
    """The product codes the certificate mentions."""
    codes = []
    for code, keywords in product_keywords().items():
        for keyword in keywords or []:
            if keyword and str(keyword).lower() in text.lower():
                if code not in codes:
                    codes.append(code)
                break
    return codes


def _title(kind, codes):
    """A title a person can read at a glance."""
    if kind and codes:
        return f"{kind} 证书（{'、'.join(codes)}）"
    if kind:
        return f"{kind} 证书"
    if codes:
        return f"{'、'.join(codes)} 证书"
    return "证书"


def extract_text_fields(path):
    """Pull the known fields out of the text layer of a PDF."""
    text = _text_of(path)
    valid_to = _date_after(text, ("valid until", "validity", "有效期至", "有效期", "有效至", "expiry", "expiration"))
    valid_from = _date_after(text, ("valid from", "effective from", "有效期自", "生效日期", "签发日期", "issued on"))
    issuer = _issuer(text)
    kind = _kind(text)
    codes = _product_codes(text)
    return {
        "document_number": _document_number(text),
        "valid_from": valid_from,
        "valid_to": valid_to,
        "site": _site(text),
        "issuer": issuer,
        "kind": kind,
        "product_codes": codes,
        "title": _title(kind, codes),
        "text": text,
    }


def _confidence(fields):
    """How sure each field is, so the interface can mark the doubtful ones."""
    score = {}
    for name in ("document_number", "valid_from", "valid_to", "site", "issuer", "kind"):
        score[name] = 0.9 if fields.get(name) else 0.0
    score["product_codes"] = 0.8 if fields.get("product_codes") else 0.0
    score["title"] = 0.6 if fields.get("kind") else 0.3
    return score


def _settings():
    """The SiliconFlow settings, taken from the environment and from the .env file."""
    from django.conf import settings

    try:
        from dotenv import dotenv_values

        values = dotenv_values(settings.BASE_DIR / ".env")
    except Exception:
        values = {}
    base = os.getenv("SILICONFLOW_BASE_URL") or values.get("SILICONFLOW_BASE_URL") or "https://api.siliconflow.cn/v1"
    if not base.rstrip("/").endswith("/v1"):
        base = base.rstrip("/") + "/v1"
    key = os.getenv("SILICONFLOW_API_KEY") or values.get("SILICONFLOW_API_KEY") or ""
    model = os.getenv("SILICONFLOW_MODEL") or values.get("SILICONFLOW_MODEL") or ""
    return base.rstrip("/"), key, model


def _call_model(base, key, model, images):
    """Ask a vision model to read the pages. Returns the parsed object or raises."""
    import urllib.error
    import urllib.request

    content = [{"type": "text", "text": PROMPT}]
    for image in images:
        content.append({"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + image}})
    payload = json.dumps({"model": model, "messages": [{"role": "user", "content": content}], "max_tokens": 1200}).encode("utf-8")
    call = urllib.request.Request(base + "/chat/completions", data=payload, headers={"Authorization": "Bearer " + key, "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(call, timeout=60) as response:
            body = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as error:
        detail = ""
        try:
            detail = error.read().decode("utf-8", "ignore")
        except Exception:
            detail = ""
        raise RuntimeError(f"{error.code} {detail}") from error
    except Exception as error:
        raise RuntimeError(str(error)) from error
    choices = body.get("choices") or []
    if not choices:
        raise RuntimeError("模型没有返回内容")
    message = choices[0].get("message") or {}
    reply = message.get("content") or ""
    if isinstance(reply, list):
        reply = "".join(str(part.get("text", "")) for part in reply if isinstance(part, dict))
    return _parse_json(reply)


def _parse_json(reply):
    """Take the first JSON object out of a reply that may carry prose around it."""
    text = str(reply or "").strip()
    start = text.find("{")
    if start < 0:
        raise ValueError("模型回复里没有 JSON")
    depth = 0
    for index in range(start, len(text)):
        if text[index] == "{":
            depth += 1
        elif text[index] == "}":
            depth -= 1
            if depth == 0:
                return json.loads(text[start : index + 1])
    raise ValueError("模型回复里的 JSON 不完整")


def _vision_failure(message):
    """True when the model refused because it cannot look at images."""
    lowered = str(message or "").lower()
    return any(word in lowered for word in VISION_WORDS)


def _fields_from_model(payload):
    """Keep only the keys the interface knows."""
    fields = {}
    for name in ("title", "kind", "document_number", "site", "valid_from", "valid_to", "issuer", "issued_at", "summary"):
        value = payload.get(name)
        fields[name] = str(value).strip() if isinstance(value, (str, int, float)) else ""
    codes = payload.get("product_codes")
    if isinstance(codes, str):
        codes = [part.strip() for part in re.split(r"[、,，\s]+", codes) if part.strip()]
    fields["product_codes"] = [str(code).strip().upper() for code in codes or [] if str(code).strip()]
    if not fields.get("kind"):
        fields["kind"] = ""
    if not fields.get("title"):
        fields["title"] = _title(fields.get("kind", ""), fields.get("product_codes", []))
    return fields


def recognize(path):
    """Read a certificate and return the fields a person still has to confirm."""
    payload = {
        "file_name": "",
        "page_count": 0,
        "text_layer": False,
        "sources": "manual",
        "fields": {},
        "confidence": {},
        "message": "",
        "pages": [],
    }
    try:
        fields = extract_text_fields(path)
    except Exception:
        fields = {}
    try:
        pages = read_text(path) or []
    except Exception:
        pages = []
    try:
        payload["page_count"] = page_count(path)
    except Exception:
        payload["page_count"] = len(pages)
    first_page = re.sub(r"\s+", "", pages[0]) if pages else ""
    has_text = len(first_page) >= 40
    payload["text_layer"] = bool(first_page)
    try:
        images = render_pages(path, 1, 2)
    except Exception:
        images = []
    payload["pages"] = ["data:image/jpeg;base64," + image for image in images]
    fields.pop("text", None)
    document_number = fields.get("document_number") or ""
    has_date = bool(fields.get("valid_to") or fields.get("valid_from"))
    if has_text and (document_number or has_date):
        payload["sources"] = "text-layer"
        payload["fields"] = fields
        payload["confidence"] = _confidence(fields)
        payload["message"] = "已从文件文字层读出，请核对后再归档。"
        return payload
    if not images:
        payload["sources"] = "manual"
        payload["fields"] = fields
        payload["confidence"] = _confidence(fields)
        payload["message"] = "无法读取文件内容，请手工填写各项内容。"
        return payload
    base, key, model = _settings()
    if not key:
        payload["sources"] = "manual"
        payload["fields"] = fields
        payload["confidence"] = _confidence(fields)
        payload["message"] = "未配置模型密钥，请手工填写各项内容。"
        return payload
    models = [model] if model else []
    models += [name for name in VISION_MODELS if name not in models]
    for index, name in enumerate(models):
        try:
            result = _call_model(base, key, name, images)
        except Exception as error:
            if index + 1 < len(models) and _vision_failure(error):
                continue
            break
        payload["sources"] = "vision-model"
        payload["fields"] = _fields_from_model(result)
        payload["confidence"] = {name: 0.7 for name in payload["fields"]}
        payload["message"] = "已由模型读出，请核对后再归档。"
        return payload
    payload["sources"] = "manual"
    payload["fields"] = fields
    payload["confidence"] = _confidence(fields)
    payload["message"] = "自动识别没有成功，请手工填写各项内容。"
    return payload
