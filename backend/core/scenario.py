"""End-to-end scenario walk-through over the HTTP API.

Two real inquiries are driven through the whole business flow:

* customer A — the evidence does not fit, so the quote stays a draft with blockers
* a repeat order — the evidence fits, the quote is submitted, returned, revised and approved

The scenario creates its own accounts, so it can be replayed on a fresh machine with
``python manage.py run_scenario`` and does not depend on any local credential file.
"""
import re
from pathlib import Path

from django.conf import settings
from django.test.utils import override_settings
from rest_framework.test import APIClient

from core.models import Inquiry

ROOT = Path(settings.BASE_DIR).parent
SCENARIO_PASSWORD = "scenario-local-password"
SALES = "scenario-sales"
MANAGER = "scenario-manager"


def read_mail_thread():
    """Read the archived customer mail thread from the controlled material directory."""
    folders = [path for path in (ROOT / "source-materials" / "data").rglob("*") if path.is_dir() and "询盘" in path.name]
    if not folders:
        raise RuntimeError("受控资料目录中找不到询盘邮件，无法跑通场景")
    source = next(folders[0].glob("*.md")).read_text(encoding="utf-8")
    mails = []
    for part in re.split(r"(?=^## 邮件 \d+｜)", source, flags=re.M)[1:]:
        heading = re.match(r"## 邮件 (\d+)｜([^\n]+)", part)
        mails.append({"seq": int(heading.group(1)), "outbound": "→" in heading.group(2), "body": part.strip()})
    return mails


MAILS = read_mail_thread()

results = []


def check(name, ok, detail=""):
    results.append((name, bool(ok)))
    print(("PASS " if ok else "FAIL ") + name + ((" | " + str(detail)[:500]) if detail else ""))


def ensure_accounts():
    """Create the two accounts the scenario needs, so it runs on a fresh machine."""
    from django.contrib.auth import get_user_model
    from django.contrib.auth.models import Group

    model = get_user_model()
    for name in ("sales", "manager"):
        Group.objects.get_or_create(name=name)
    accounts = {}
    for username, group in ((SALES, "sales"), (MANAGER, "manager")):
        user = model.objects.filter(username=username).first()
        if user is None:
            user = model.objects.create_user(username=username)
        user.set_password(SCENARIO_PASSWORD)
        user.groups.clear()
        user.groups.add(Group.objects.get(name=group))
        user.save()
        accounts[username] = SCENARIO_PASSWORD
    return accounts


@override_settings(ALLOWED_HOSTS=["testserver", "127.0.0.1", "localhost"])
def call(client, method, path, data=None):
    fn = getattr(client, method)
    response = fn("/api/v1/" + path, data, format="json") if data is not None else fn("/api/v1/" + path)
    try:
        body = response.json()
    except Exception:
        body = {"content_type": response.headers.get("Content-Type"), "size": len(response.content)}
    return response.status_code, body


def value(requirements, key):
    field = requirements.get(key)
    return field.get("value") if field else None


def confirm_fields(client, inquiry_id, fields):
    revision = None
    status, detail = call(client, "get", f"inquiries/{inquiry_id}/")
    revision = detail.get("revision")
    for key, item in fields:
        status, updated = call(client, "post", f"inquiries/{inquiry_id}/requirement/", {"key": key, "value": item, "revision": revision})
        if status != 200:
            return status, updated
        revision = updated.get("revision", revision)
    return 200, {"revision": revision}


def run():
    """Run every check of the scenario and return True when all of them pass."""
    ACCOUNTS = ensure_accounts()
    sales = APIClient()
    manager = APIClient()
    status, body = call(sales, "post", "session/", {"username": SALES, "password": ACCOUNTS[SALES]})
    check("销售登录", status == 200 and body.get("role") == "sales", (status, body))
    status, body = call(manager, "post", "session/", {"username": MANAGER, "password": ACCOUNTS[MANAGER]})
    check("经理登录", status == 200 and body.get("role") == "manager", (status, body))
    status, version = call(manager, "post", "prices/confirm_version/", {"year": 2027})
    check("经理确认 2027 年价表生效", status == 200 and version.get("status") == "active", (status, version))

    # ---------------------------------------------------------------- path one: customer A
    Inquiry.objects.filter(subject="客户 A 询盘流程复核").delete()
    status, created = call(sales, "post", "inquiries/", {"customer_name": "客户 A", "subject": "客户 A 询盘流程复核"})
    check("新建询盘", status == 201, (status, created))
    inquiry_id = created.get("id")
    if not inquiry_id:
        raise SystemExit("询盘未创建")

    for mail in MAILS:
        status, body = call(sales, "post", f"inquiries/{inquiry_id}/messages/", {"body": mail["body"]})
        check(f"追加邮件 {mail['seq']}", status in (200, 201), (status, body))
        requirements = body.get("requirements", {})
        if mail["seq"] == 1:
            check("第 1 封：产品 WT100、WT201", value(requirements, "products") == ["WT100", "WT201"], value(requirements, "products"))
            check("第 1 封：首批 24 吨、1 FCL、25 kg/袋、CFR Santos", (value(requirements, "first_order_tons"), value(requirements, "containers"), value(requirements, "packaging"), value(requirements, "trade_term")) == ("24", 1, "25 kg/袋", "CFR Santos"), requirements)
            check("第 1 封：要求 GRS 与 LCA", set(value(requirements, "certification_and_documents") or []) == {"GRS", "LCA"}, value(requirements, "certification_and_documents"))
            check("第 1 封：不得提前出现月量、账期、主备", not any(key in requirements for key in ("monthly_tons", "payment_terms", "product_preference")), sorted(requirements))
        if mail["seq"] == 2:
            check("第 2 封销售追问：不得当作客户确认", value(requirements, "products") == ["WT100", "WT201"] and "monthly_tons" not in requirements, sorted(requirements))
        if mail["seq"] == 3:
            check("第 3 封：WT100 首选、WT201 备选", value(requirements, "product_preference") == {"primary": "WT100", "backup": "WT201"}, value(requirements, "product_preference"))
            check("第 3 封：月量 150–200 吨、账期 30 天、1 月初", (value(requirements, "monthly_tons"), value(requirements, "payment_terms"), value(requirements, "delivery_window")) == (["150", "200"], "30 天", "1 月初"), requirements)
            documents = set(value(requirements, "certification_and_documents") or [])
            check("第 3 封：OEKO-TEX、COA、色度、三批样品", {"OEKO-TEX ECO PASSPORT", "COA", "色度数据", "三批样品测试数据"} <= documents, sorted(documents))
            check("第 3 封：纱线清单为缺附件", (requirements.get("attachment_yarn_list") or {}).get("status") == "missing_attachment", requirements.get("attachment_yarn_list"))
        if mail["seq"] == 4:
            check("第 4 封销售草稿：不得改动客户需求", value(requirements, "monthly_tons") == ["150", "200"] and value(requirements, "first_order_tons") == "24", requirements)
        if mail["seq"] == 5:
            check("第 5 封：牌号不得被覆盖", value(requirements, "products") == ["WT100", "WT201"], value(requirements, "products"))
            check("第 5 封：GRS 切片为硬性要求", value(requirements, "certification_hard") is True, requirements.get("certification_hard"))
            documents = set(value(requirements, "certification_and_documents") or [])
            check("第 5 封：新增 ISCC PLUS 与 REACH SVHC", {"ISCC PLUS", "REACH SVHC"} <= documents, sorted(documents))

    status, inquiry = call(sales, "get", f"inquiries/{inquiry_id}/")
    check("邮件方向：来信、回复交替", [message["direction"] for message in inquiry.get("messages", [])] == ["inbound", "outbound", "inbound", "outbound", "inbound", "outbound"], [message["direction"] for message in inquiry.get("messages", [])])
    check("无具体时间的历史邮件不生成响应期限", inquiry.get("due_at") is None, inquiry.get("due_at"))
    claims = inquiry.get("claims", [])
    check("销售邮件中的报价与证号只登记为未核实陈述", any(item.get("kind") == "价格" for item in claims) and all(item.get("status") in ("unverified", "conflict", "consistent") for item in claims), claims[:4])

    status, early = call(sales, "post", f"inquiries/{inquiry_id}/quote/", {"product_code": "WT100", "first_order_tons": "24", "monthly_tons": "150-200", "year": 2027, "industry": "纺织", "trade_term": "CFR Santos", "destination_port": "Santos", "containers": 1, "payment_terms": "30 天", "delivery_window": "1 月初", "valid_until": "2027-01-15"})
    check("需求未人工确认时不得出价", any("尚未人工确认" in item for item in early.get("result", {}).get("blockers", [])), early.get("result", {}).get("blockers"))

    status, confirmed = confirm_fields(sales, inquiry_id, (("products", ["WT100", "WT201"]), ("first_order_tons", "24"), ("monthly_tons", ["150", "200"]), ("containers", 1), ("packaging", "25 kg/袋"), ("trade_term", "CFR Santos"), ("payment_terms", "30 天"), ("delivery_window", "1 月初")))
    check("销售逐项确认需求字段", status == 200, (status, confirmed))
    revision = confirmed.get("revision")

    status, verified = call(sales, "post", f"inquiries/{inquiry_id}/verify/", {})
    checks = {item["requirement"]: item for item in verified.get("checks", [])}
    check("核验接口返回", status == 200 and checks, (status, verified))
    check("GRS 切片：不匹配", (checks.get("GRS") or {}).get("status") == "不匹配", checks.get("GRS"))
    check("ISCC PLUS：待核实厂址", (checks.get("ISCC PLUS") or {}).get("status") == "待核实", checks.get("ISCC PLUS"))
    check("LCA：部分匹配", (checks.get("LCA") or {}).get("status") == "部分匹配", checks.get("LCA"))
    check("REACH SVHC：缺件", (checks.get("REACH SVHC") or {}).get("status") == "缺件", checks.get("REACH SVHC"))
    check("OEKO-TEX：半消光已匹配", (checks.get("OEKO-TEX ECO PASSPORT") or {}).get("status") == "已匹配", checks.get("OEKO-TEX ECO PASSPORT"))
    check("产生待办任务", len(verified.get("tasks", [])) >= 4, verified.get("tasks"))

    status, quote = call(sales, "post", f"inquiries/{inquiry_id}/quote/", {"product_code": "WT100", "first_order_tons": "24", "monthly_tons": "150-200", "year": 2027, "industry": "纺织", "trade_term": "CFR Santos", "destination_port": "Santos", "containers": 1, "payment_terms": "30 天", "delivery_window": "1 月初", "valid_until": "2027-01-15", "revision": revision})
    result = quote.get("result", {})
    blockers = result.get("blockers", [])
    check("区间月量试算：生成草稿", status == 200 and quote.get("status") == "draft", (status, quote))
    check("区间月量试算：保留 14 元/千克档与 336000 元", result.get("base_cny_kg") == "14.0000" and result.get("goods_value_cny") == "336000.00", result)
    check("区间月量试算：区间、运费、证据均阻断", any("区间" in item for item in blockers) and any("运费" in item for item in blockers) and any("GRS" in item for item in blockers), blockers)
    check("区间月量试算：未生成单价", result.get("unit_cny_kg") is None and result.get("unit_usd_kg") is None, (result.get("unit_cny_kg"), result.get("unit_usd_kg")))
    quote_id = quote.get("id")
    status, submitted = call(sales, "post", f"inquiries/{inquiry_id}/submit_quote/", {"quote_id": quote_id})
    check("有待确认事项时送审被拒", status == 409, (status, submitted))
    status, approved = call(manager, "post", f"inquiries/{inquiry_id}/approve_quote/", {"quote_id": quote_id})
    check("经理不能批准草稿", status == 409, (status, approved))

    status, wt201 = call(sales, "post", f"inquiries/{inquiry_id}/quote/", {"product_code": "WT201", "first_order_tons": "24", "monthly_tons": "150-200", "year": 2027, "industry": "纺织", "trade_term": "CFR Santos", "destination_port": "Santos", "containers": 1, "payment_terms": "30 天", "delivery_window": "1 月初", "valid_until": "2027-01-15", "revision": revision})
    check("WT201：保留询价确认", any("询价确认" in item for item in wt201.get("result", {}).get("blockers", [])), wt201.get("result", {}).get("blockers"))

    status, history = call(sales, "get", f"inquiries/{inquiry_id}/customer_history/")
    check("未关联客户档案时不使用他客历史", status == 200 and history.get("matched") is False and history.get("orders") == [], (status, history))

    status, draft = call(sales, "post", f"inquiries/{inquiry_id}/reply_draft/", {"language": "en"})
    body = draft.get("body", "")
    check("生成回复草稿", status == 200 and body, (status, draft))
    check("回复草稿不含未确认价格", "13.5" not in body and "1.99" not in body and "2.03" not in body, body[:200])
    check("回复草稿不声称已附缺件", "attached" not in body.lower(), body[:400])
    status, saved = call(sales, "post", f"inquiries/{inquiry_id}/save_reply/", {"subject": draft.get("subject", ""), "body": body + "\nWe will revert shortly."})
    check("编辑后的回复可保存", status == 200 and saved.get("edited") is True, (status, saved))
    status, again = call(sales, "post", f"inquiries/{inquiry_id}/reply_draft/", {"language": "en"})
    check("已编辑回复不被重算覆盖", status == 409, (status, again))

    evidence_list = call(manager, "get", "evidence/")[1]
    grs = next((item for item in evidence_list if item.get("kind") == "GRS / RCS"), None)
    iso = next((item for item in evidence_list if item.get("kind") == "ISO"), None)
    check("证据目录含 GRS 与 ISO 证书", bool(grs and iso), (grs or {}).get("document_number"))
    status, preview = call(manager, "get", f"evidence/{grs['id']}/preview/")
    check("证据原页可查看", status == 200 and preview.get("page_count") == 3 and len(preview.get("pages", [])) == 3, (status, str(preview)[:120]))
    status, iso_preview = call(manager, "get", f"evidence/{iso['id']}/preview/")
    check("扫描件以页面图像提供", status == 200 and len(iso_preview.get("pages", [])) >= 1, (status, str(iso_preview)[:120]))
    status, reviewed = call(manager, "post", f"evidence/{grs['id']}/mark_reviewed/", {"conclusion": "已核对第 2 页产品附页与第 3 页场所附页"})
    check("经理登记证据核验", status == 200 and reviewed.get("reviewed") is True, (status, reviewed))
    status, denied = call(sales, "post", f"evidence/{grs['id']}/mark_reviewed/", {"conclusion": "销售尝试登记"})
    check("销售不能登记证据核验", status == 403, (status, denied))

    status, recorded = call(sales, "post", f"inquiries/{inquiry_id}/record_response/", {"actual_at": "2026-12-25T10:00:00+08:00", "type": "阶段性回复"})
    check("销售登记实际回复", status == 200, (status, recorded))
    status, future = call(sales, "post", f"inquiries/{inquiry_id}/record_response/", {"actual_at": "2030-01-01T10:00:00+08:00", "type": "阶段性回复"})
    check("未来时间不能登记为已回复", status == 400, (status, future))

    # ---------------------------------------------------------------- path two: evidence fits, quote approved
    Inquiry.objects.filter(subject="Horizonte 补货询盘流程复核").delete()
    status, second = call(sales, "post", "inquiries/", {"customer_name": "Horizonte Têxtil Ltda.", "subject": "Horizonte 补货询盘流程复核"})
    second_id = second.get("id")
    customers = call(sales, "get", "customers/?q=Horizonte")[1]
    customer_id = next(item["id"] for item in customers if item["name"] == "Horizonte Têxtil Ltda.")
    status, linked = call(sales, "post", f"inquiries/{second_id}/link_customer/", {"customer_id": customer_id})
    check("关联客户档案", status == 200 and linked.get("customer", {}).get("name") == "Horizonte Têxtil Ltda.", (status, linked))
    mail = "From: Contact 2, Horizonte Têxtil Ltda. (Purchasing)\nTo: Suxin Sales Team\nSubject: Reorder\n\nWe would like to reorder WT100, first order 24MT, 180 MT per month, 1FCL, 25kg/bag, FOB Shanghai, delivery early Jan, payment 30 days. Please provide RCS 100 and OEKO-TEX ECO PASSPORT documents."
    status, added = call(sales, "post", f"inquiries/{second_id}/messages/", {"body": mail, "received_at": "2026-12-28T09:00:00+08:00"})
    check("粘贴新询盘邮件", status == 201 and added.get("direction") == "inbound", (status, added))
    check("粘贴重复邮件不重复建单", call(sales, "post", f"inquiries/{second_id}/messages/", {"body": mail})[1].get("created") is False, "")
    status, confirmed2 = confirm_fields(sales, second_id, (("products", ["WT100"]), ("first_order_tons", "24"), ("monthly_tons", "180"), ("containers", 1), ("packaging", "25 kg/袋"), ("trade_term", "FOB Shanghai"), ("payment_terms", "30 天"), ("delivery_window", "1 月初")))
    revision2 = confirmed2.get("revision")
    status, verified2 = call(sales, "post", f"inquiries/{second_id}/verify/", {})
    checks2 = {item["requirement"]: item for item in verified2.get("checks", [])}
    check("第二条路径：RCS 100 与 OEKO-TEX 已匹配", all((checks2.get(name) or {}).get("status") == "已匹配" for name in ("RCS 100", "OEKO-TEX ECO PASSPORT")), checks2)
    status, quote2 = call(sales, "post", f"inquiries/{second_id}/quote/", {"product_code": "WT100", "first_order_tons": "24", "monthly_tons": "180", "year": 2027, "industry": "纺织业", "trade_term": "FOB Shanghai", "containers": 1, "payment_terms": "30 天", "delivery_window": "1 月初", "valid_until": "2027-01-31", "revision": revision2})
    result2 = quote2.get("result", {})
    check("第二条路径：单一月量可定价", status == 200 and result2.get("unit_cny_kg") == "14.0000" and result2.get("blockers") == [], (status, result2))
    check("第二条路径：货值 336000 元、960 袋", result2.get("amount_cny") == "336000.00" and result2.get("bag_count") == "960", result2)
    quote2_id = quote2.get("id")
    status, history2 = call(sales, "get", f"inquiries/{second_id}/customer_history/?year=2027")
    check("第二条路径：同客户历史可查并标注不可比原因", status == 200 and history2.get("matched") is True and any(item.get("excluded_reason") for item in history2.get("orders", [])), history2.get("orders"))
    status, submitted2 = call(sales, "post", f"inquiries/{second_id}/submit_quote/", {"quote_id": quote2_id})
    check("第二条路径：销售送审", status == 200 and submitted2.get("status") == "pending", (status, submitted2))
    status, denied2 = call(sales, "post", f"inquiries/{second_id}/approve_quote/", {"quote_id": quote2_id})
    check("第二条路径：销售不能自批", status == 403, (status, denied2))
    status, returned = call(manager, "post", f"inquiries/{second_id}/return_quote/", {"quote_id": quote2_id, "reason": "请补充有效期说明"})
    check("第二条路径：经理退回", status == 200 and returned.get("status") == "returned", (status, returned))
    status, revised = call(sales, "post", f"inquiries/{second_id}/revise_quote/", {"quote_id": quote2_id, "product_code": "WT100", "first_order_tons": "24", "monthly_tons": "180", "year": 2027, "industry": "纺织业", "trade_term": "FOB Shanghai", "containers": 1, "payment_terms": "30 天", "delivery_window": "1 月初", "valid_until": "2027-01-31", "revision": revision2})
    revised_id = revised.get("id")
    check("第二条路径：退回后修订", status == 200 and revised.get("status") == "draft", (status, revised))
    status, resubmitted = call(sales, "post", f"inquiries/{second_id}/submit_quote/", {"quote_id": revised_id})
    check("第二条路径：修订后重新送审", status == 200 and resubmitted.get("status") == "pending", (status, resubmitted))
    status, approved2 = call(manager, "post", f"inquiries/{second_id}/approve_quote/", {"quote_id": revised_id})
    check("第二条路径：经理批准", status == 200 and approved2.get("status") == "approved", (status, approved2))
    status, exported = call(sales, "get", f"inquiries/{second_id}/export_quote/?quote_id={revised_id}")
    check("第二条路径：导出正式报价", status == 200 and exported.get("content_type") == "application/pdf", (status, exported))
    status, formal = call(sales, "post", f"inquiries/{second_id}/reply_draft/", {"kind": "正式报价回复", "quote_id": revised_id, "language": "en"})
    check("第二条路径：正式报价回复可生成", status == 200 and "336000" in formal.get("body", ""), (status, formal))
    status, recorded2 = call(sales, "post", f"inquiries/{second_id}/record_response/", {"actual_at": "2026-12-28T15:00:00+08:00", "type": "正式报价回复", "quote_id": revised_id})
    check("第二条路径：登记正式回复", status == 200, (status, recorded2))
    status, detail2 = call(sales, "get", f"inquiries/{second_id}/")
    open_messages = [item for item in detail2.get("messages", []) if item.get("needs_reply") and not item.get("replied_at")]
    check("第二条路径：登记后倒计时停止", status == 200 and not open_messages, open_messages)
    status, changed = call(sales, "post", f"inquiries/{second_id}/requirement/", {"key": "monthly_tons", "value": "500", "revision": detail2.get("revision")})
    status, after = call(sales, "get", f"inquiries/{second_id}/")
    approved_now = [item for item in after.get("quotes", []) if item.get("status") == "approved"]
    check("关键条件变化后旧批准版失效", status == 200 and not approved_now and any(item.get("status") == "superseded" for item in after.get("quotes", [])), [item.get("status") for item in after.get("quotes", [])])
    status, export_old = call(sales, "get", f"inquiries/{second_id}/export_quote/?quote_id={revised_id}")
    check("失效版本不能继续导出", status == 403, (status, export_old))

    failed = [name for name, ok in results if not ok]
    print(f"\n合计 {len(results)} 项，失败 {len(failed)} 项")
    for name in failed:
        print("  - " + name)
    Inquiry.objects.filter(subject__in=["客户 A 询盘流程复核", "Horizonte 补货询盘流程复核"]).delete()
    return not failed


if __name__ == "__main__":
    raise SystemExit(0 if run() else 1)


