"""Load the enterprise facts that were read out of the controlled source documents.

The facts stay in the controlled material directory so they never enter version control:
``source-materials/data/_extracted/enterprise-data.json``. A copy of the empty template
ships in ``backend/fixtures/enterprise-data.template.json``.

Everything the platform needs to describe a concrete business — company identity, product
catalogue, plant sites, certificate narratives, the documents customers usually ask for —
comes from that file. The code ships with generic defaults so the platform still runs when
the file is absent.
"""
import json
from pathlib import Path

RELATIVE_PATH = Path("_extracted") / "enterprise-data.json"
EMPTY = {
    "company": {},
    "products": [],
    "sites": [],
    "knowledge": [],
    "iso_certificates": [],
    "missing_documents": {},
    "industry_aliases": {},
    "industry_names": {},
    "unmapped_industries": [],
    "site_aliases": {},
    "certificate_narratives": {},
    "price_tier_overrides": [],
    "thread": {},
}

DEFAULT_COMPANY = {
    "name": "销售工作区",
    "tagline": "市场与销售",
    "seller_legal_name": "",
    "signature_zh": "销售团队",
    "signature_en": "Sales Team",
    "outbound_markers": [],
    "name_aliases": [],
}


def controlled_root():
    """Return the controlled material directory that holds the extracted enterprise data."""
    from django.conf import settings

    return Path(settings.BASE_DIR).parent / "source-materials" / "data"


def enterprise_data_path(root):
    """Return the location of the controlled enterprise data file."""
    return Path(root) / RELATIVE_PATH


_CACHE = {}


def load_enterprise_data(root=None):
    """Return the extracted enterprise facts, or an empty structure when the file is missing."""
    root = Path(root) if root else controlled_root()
    path = enterprise_data_path(root)
    try:
        stamp = path.stat().st_mtime_ns
    except OSError:
        stamp = None
    key = (str(path), stamp)
    if key in _CACHE:
        return _copy(_CACHE[key])
    data = {key: ([] if isinstance(value, list) else {}) for key, value in EMPTY.items()}
    if not path.exists():
        _CACHE[key] = data
        return data
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        _CACHE[key] = data
        return data
    if not isinstance(payload, dict):
        _CACHE[key] = data
        return data
    for section in EMPTY:
        value = payload.get(section)
        if isinstance(value, list) and isinstance(EMPTY[section], list):
            data[section] = value
        elif isinstance(value, dict) and isinstance(EMPTY[section], dict):
            data[section] = value
    _CACHE[key] = data
    return data


def _copy(data):
    return {key: (value.copy() if isinstance(value, (dict, list)) else value) for key, value in data.items()}


def company_profile():
    """Return the company identity used in the interface, the quotation PDF and the replies."""
    profile = dict(DEFAULT_COMPANY)
    profile.update(load_enterprise_data().get("company") or {})
    return profile


def product_catalog():
    """Return ``{code: (name, family, description)}`` for the products declared in the controlled data."""
    catalog = {}
    for item in load_enterprise_data().get("products") or []:
        if isinstance(item, dict) and item.get("code"):
            catalog[item["code"]] = (item.get("name", ""), item.get("family", ""), item.get("description", ""))
    return catalog


def product_materials():
    """Return ``{code: [material, ...]}`` used to match a product against a certificate scope."""
    materials = {}
    for item in load_enterprise_data().get("products") or []:
        if isinstance(item, dict) and item.get("code"):
            materials[item["code"]] = [str(value).upper() for value in item.get("materials") or []]
    return materials


def missing_documents():
    """Return the documents customers usually ask for and the reply for each of them."""
    return load_enterprise_data().get("missing_documents") or {}


def industry_aliases():
    """Return the alias table that maps a customer's wording to a priced industry."""
    return load_enterprise_data().get("industry_aliases") or {}


def site_aliases():
    """Return the table that maps an address token from a certificate to a plant site."""
    return load_enterprise_data().get("site_aliases") or {}


def certificate_narratives(kind):
    """Return the recorded scope, limitation and summary text for one certificate kind."""
    return (load_enterprise_data().get("certificate_narratives") or {}).get(kind) or {}


def product_keywords():
    """Return ``{code: [keyword, ...]}`` used to recognise a product inside a certificate scope."""
    keywords = {}
    for item in load_enterprise_data().get("products") or []:
        if isinstance(item, dict) and item.get("code"):
            keywords[item["code"]] = [str(value).upper() for value in item.get("certificate_keywords") or []]
    return keywords


def manual_quote_codes():
    """Product codes whose price has to be confirmed by a quote request instead of the price list."""
    codes = []
    for item in load_enterprise_data().get("products") or []:
        if isinstance(item, dict) and item.get("code") and item.get("manual_quote"):
            codes.append(item["code"])
    return codes


def price_tier_overrides():
    """Price list rows whose tier or caution cannot be derived from the sheet itself."""
    return load_enterprise_data().get("price_tier_overrides") or []
