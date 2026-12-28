import re

from django.db.models import Q
from django.utils import timezone

from .enterprise_data import missing_documents, product_materials
from .models import CertificateScope, Evidence, EvidenceCheck, ReviewTask
from .parsing import chip_codes, gloss_codes, monomer_codes


def today():
    return timezone.localdate()


def _scopes(kind, row_type="product"):
    return list(CertificateScope.objects.filter(evidence__kind=kind, row_type=row_type).select_related("evidence"))


def _facility_rows(kind):
    return _scopes(kind, "facility")


def _facility_numbers(row):
    return {part.strip() for part in re.split(r"[,\s]+", row.facility_number or "") if part.startswith("TE-")}


def _subcontractor_note(kind, rows, master_valid_to):
    """Earliest subcontractor expiry that falls before the master certificate, with its facility name."""
    numbers = set()
    for row in rows:
        numbers |= _facility_numbers(row)
    notes = []
    for facility in _facility_rows(kind):
        if facility.facility_number not in numbers or not facility.valid_to:
            continue
        if master_valid_to and facility.valid_to >= master_valid_to:
            continue
        notes.append((facility.valid_to, facility.facility_name or facility.facility_number))
    if not notes:
        return ""
    valid_to, name = min(notes)
    return f"分包商 {name} 的资质 {valid_to.isoformat()} 到期，早于主证。"


def _covers(row, products):
    if not products:
        return True
    if row.product_codes:
        return bool(set(row.product_codes) & set(products))
    text = " ".join([row.product_category, row.product_detail, row.material, row.output_material]).upper()
    if any(code in text for code in products):
        return True
    if any(code in chip_codes() for code in products) and any(word in text for word in ("CHIP", "PELLET", "PET", "切片")):
        return True
    if any(code in monomer_codes() for code in products) and any(word in text for word in ("PTA", "GLYCOL", "MEG", "POWDER")):
        return True
    return False


def _site_matches(requested, actual):
    if not requested or not actual:
        return False
    return requested in actual or actual in requested


def _master(rows):
    return rows[0].evidence if rows else None


def _result(status, problem, action="", owner_role="认证与质量", **extra):
    """problem says what is wrong in one line; action says who has to do what. Empty action means the system has settled it."""
    data = {"status": status, "detail": problem, "next_step": action, "owner_role": owner_role}
    data.update(extra)
    return data


def check_recycled_proof(requirement, products):
    rows = _scopes("GRS / RCS")
    master = _master(rows)
    master_valid_to = master.valid_to if master else None
    reference = (master.document_number + " 第 2 页") if master else ""
    chip_rows = [row for row in rows if row.standard.startswith("RCS") and _covers(row, products)]
    grs_rows = [row for row in rows if row.standard.startswith("GRS") and _covers(row, products)]
    matched_rows = grs_rows if requirement == "GRS" else chip_rows
    subcontractor = _subcontractor_note("GRS / RCS", matched_rows, master_valid_to)
    base_limit = (subcontractor if subcontractor else "") + "交付批次须凭有效交易证书 TC 证明。"
    common = {"reference": reference, "site": master.site if master else "", "valid_to": master_valid_to}
    if requirement == "GRS":
        if grs_rows:
            return _result("已匹配", "证书范围内 GRS 覆盖所选产品。", "", "认证负责人", limitations=base_limit, **common)
        if chip_rows:
            return _result(
                "不匹配",
                "客户要 GRS 切片，证书里切片只有 RCS 100，GRS 只覆盖 PTA 粉末",
                "确认能否提供 GRS 切片，或取得客户品牌书面接受 RCS 100",
                "认证负责人",
                limitations="不得以 RCS 100 或企业持证事实替代 GRS 切片。" + (subcontractor if subcontractor else ""),
                **common,
            )
        return _result("缺件", "资料库里没有覆盖所选产品的 GRS 范围", "补充证据", "认证负责人", **common)
    if chip_rows:
        return _result("已匹配", "证书范围内切片属于 RCS 100。", "", "认证负责人", limitations=base_limit, **common)
    return _result("缺件", "资料库里没有覆盖所选产品的 RCS 100 范围", "补充证据", "认证负责人", **common)


def check_iscc(products, requested_site=""):
    rows = _scopes("ISCC PLUS")
    materials = {material for code in products for material in product_materials().get(code, [])}
    matched = {}
    for row in rows:
        output = row.output_material.upper()
        if "PET" in materials and "PET" in output:
            matched[row.evidence_id] = row
    matched = list(matched.values())
    if not matched:
        return _result("缺件", "没有产出范围覆盖所选产品的 ISCC PLUS 证书", "补充证据", "认证负责人")
    if len(matched) > 1:
        sites = "、".join(dict.fromkeys(row.evidence.site for row in matched if row.evidence.site))
        return _result(
            "待核实",
            "两张 ISCC 证书都覆盖所选产品，本单在哪个厂生产还没定",
            f"确认本单生产厂址（{sites}）" if sites else "确认本单生产厂址",
            "生产计划与业务经理",
            reference="、".join(row.evidence.document_number for row in matched),
        )
    row = matched[0]
    confirmed = _site_matches(requested_site, row.evidence.site)
    common = {"reference": row.evidence.document_number, "site": row.evidence.site, "valid_to": row.evidence.valid_to, "limitations": row.evidence.limitations}
    if confirmed:
        return _result("已匹配", f"证书 {row.evidence.document_number} 覆盖所选产品，厂址为{row.evidence.site}。", "", "生产计划与业务经理", **common)
    return _result(
        "待核实",
        f"证书 {row.evidence.document_number} 覆盖所选产品，厂址为{row.evidence.site}，本单是否在该厂生产还没确认",
        "确认本单生产厂址",
        "生产计划与业务经理",
        **common,
    )


def check_oeko(products):
    rows = _scopes("OEKO-TEX ECO PASSPORT")
    if not rows:
        return _result("缺件", "资料库里没有生态护照", "补充证据", "认证负责人")
    evidence = rows[0].evidence
    reference = evidence.document_number + " 第 2 页"
    common = {"reference": reference, "site": evidence.site, "valid_to": evidence.valid_to, "limitations": evidence.limitations}
    matched = [row for row in rows if row.product_codes and set(row.product_codes) & set(products)]
    if matched:
        names = "、".join(dict.fromkeys(row.product_detail for row in matched))
        return _result("已匹配", f"生态护照附页列明 {names}，覆盖所选产品品类。", "", "认证负责人", **common)
    if any(code in products for code in gloss_codes()):
        return _result("不匹配", "生态护照只列全消光和半消光切片，没有大有光切片", "确认大有光是否另有覆盖证据", "认证负责人", **common)
    return _result("待核实", "生态护照附页范围与所选产品的对应关系没确认", "确认适用范围", "认证负责人", **common)


def check_lca(products):
    rows = _scopes("LCA")
    materials = {material for code in products for material in product_materials().get(code, [])}
    if not rows:
        return _result("缺件", "资料库里没有生命周期评价声明", "补充证据", "认证负责人")
    for row in rows:
        evidence = row.evidence
        output = row.output_material.upper()
        common = {"reference": evidence.document_number, "site": evidence.site, "valid_to": evidence.valid_to, "limitations": evidence.limitations}
        if any(material in output for material in materials):
            return _result(
                "部分匹配",
                f"生命周期评价声明 {evidence.document_number} 写的是{evidence.site} r-PET 切片，没有点名 {'、'.join(products)}",
                "确认该声明是否适用于所选牌号",
                "认证与质量负责人",
                **common,
            )
        if "PTA" in materials and "PTA" in output:
            return _result("部分匹配", f"声明 {evidence.document_number} 覆盖{evidence.site} r-PTA，带绿色电力保留意见", "确认保留意见是否影响对外引用", "认证负责人", **common)
    return _result("缺件", "现有生命周期评价声明没有覆盖所选产品", "补充证据", "认证负责人")


def check_document(requirement):
    documented = missing_documents()
    if requirement in documented:
        detail, next_step, owner = documented[requirement]
        return _result("缺件", detail, next_step, owner)
    evidence = Evidence.objects.filter(Q(kind__icontains=requirement) | Q(title__icontains=requirement)).first()
    if not evidence:
        return _result("缺件", f"资料库里没有{requirement}的登记证据", "确认当前版本及可提供状态", "认证负责人")
    common = {"reference": evidence.document_number or evidence.title, "site": evidence.site, "valid_to": evidence.valid_to, "limitations": evidence.limitations}
    if evidence.valid_to and evidence.valid_to < today():
        return _result("过期", f"{evidence.title} 已于 {evidence.valid_to.isoformat()} 到期", "提供有效版本", "认证负责人", **common)
    return _result("待核实", f"{evidence.title} 是否适用于本单还没确认", "核对适用范围", "认证负责人", **common)


def build_checks(requirements):
    products = requirements.get("products", {}).get("value", []) or []
    requested = requirements.get("certification_and_documents", {}).get("value", []) or []
    requested_site = requirements.get("production_site", {}).get("value", "") or ""
    checks = []
    for name in requested:
        if name in ("GRS", "RCS 100"):
            result = check_recycled_proof(name, products)
        elif name == "ISCC PLUS":
            result = check_iscc(products, requested_site)
        elif name == "OEKO-TEX ECO PASSPORT":
            result = check_oeko(products)
        elif name == "LCA":
            result = check_lca(products)
        else:
            result = check_document(name)
        result["requirement"] = name
        result["product_code"] = "、".join(products)
        checks.append(result)
    if requirements.get("certification_hard", {}).get("value") and not any(item["requirement"] == "GRS" for item in checks):
        result = check_recycled_proof("GRS", products)
        result["requirement"] = "GRS"
        result["product_code"] = "、".join(products)
        checks.insert(0, result)
    return checks


def needs_human(check):
    """True when a person has to act. Items the system has already settled are not shown as work."""
    return check.status != "已匹配" and bool(check.next_step)


EXPIRY_WARNING_DAYS = 90


def expiry_state(valid_to):
    """Days left on a certificate and whether it is about to lapse."""
    if not valid_to:
        return None, False, False
    days = (valid_to - today()).days
    return days, 0 <= days <= EXPIRY_WARNING_DAYS, days < 0


def _expiry_fields(valid_to):
    days, expiring_soon, expired = expiry_state(valid_to)
    return {"days_to_expiry": days, "expiring_soon": expiring_soon, "expired": expired}


def serialize_checks(checks):
    return [
        {
            "id": item.pk,
            "requirement": item.requirement,
            "product_code": item.product_code,
            "status": item.status,
            "needs_human": needs_human(item),
            "match_level": item.match_level,
            "site": item.site,
            "valid_to": item.valid_to.isoformat() if item.valid_to else None,
            "detail": item.detail,
            "limitations": item.limitations,
            "reference": item.reference,
            "owner_role": item.owner_role,
            "next_step": item.next_step,
            "source": item.source,
            "conclusion": item.conclusion,
            **_expiry_fields(item.valid_to),
        }
        for item in checks
    ]


def sync_tasks(inquiry, checks):
    open_titles = set()
    for check in checks:
        if not needs_human(check):
            continue
        title = check.next_step
        open_titles.add(title)
        task = inquiry.tasks.filter(title=title, status="open").first()
        if task:
            task.evidence_check = check
            task.owner_role = check.owner_role
            task.save(update_fields=["evidence_check", "owner_role", "updated_at"])
            continue
        ReviewTask.objects.create(inquiry=inquiry, title=title, owner_role=check.owner_role, evidence=check.reference, evidence_check=check, close_condition=f"{check.requirement} 核验结论为已匹配，或由负责人登记明确结论")
    for field_key, role, title in (("attachment_yarn_list", "销售", "向客户索取纱线清单附件"), ("lot_number_question", "销售", "向客户确认纱线批号与切片批号的对应关系")):
        field = inquiry.requirements.get(field_key)
        if field and field.get("status") != "confirmed":
            open_titles.add(title)
            if not inquiry.tasks.filter(title=title, status="open").exists():
                ReviewTask.objects.create(inquiry=inquiry, title=title, owner_role=role, source="field", close_condition="客户邮件确认后由销售登记")
    if inquiry.customer_id is None and inquiry.customer_name != "待确认客户":
        title = "确认客户档案归属"
        open_titles.add(title)
        if not inquiry.tasks.filter(title=title, status="open").exists():
            ReviewTask.objects.create(inquiry=inquiry, title=title, owner_role="销售", source="customer", close_condition="销售在询盘中选择客户档案；不得仅因航线或目的港相同而自动合并")
    for task in inquiry.tasks.filter(status="open", source__in=["check", "field", "customer"]):
        if task.title not in open_titles:
            task.status = "closed"
            task.save(update_fields=["status", "updated_at"])


def refresh_checks(inquiry):
    """Recompute system checks, keep manual conclusions, and store the snapshot on the inquiry."""
    results = build_checks(inquiry.requirements)
    existing = {item.requirement: item for item in inquiry.checks.all()}
    kept = []
    for result in results:
        current = existing.get(result["requirement"])
        if current and current.source == "manual":
            kept.append(current)
            continue
        defaults = {
            "product_code": result.get("product_code", ""),
            "status": result["status"],
            "match_level": result.get("match_level", ""),
            "site": result.get("site", ""),
            "valid_to": result.get("valid_to"),
            "detail": result.get("detail", ""),
            "limitations": result.get("limitations", ""),
            "reference": result.get("reference", ""),
            "owner_role": result.get("owner_role", "认证与质量"),
            "next_step": result.get("next_step", ""),
            "source": "system",
            "stale": False,
        }
        if current:
            for key, value in defaults.items():
                setattr(current, key, value)
            current.save()
            kept.append(current)
        else:
            kept.append(EvidenceCheck.objects.create(inquiry=inquiry, requirement=result["requirement"], **defaults))
    inquiry.checks.exclude(pk__in=[item.pk for item in kept]).delete()
    inquiry.verification = {"revision": inquiry.revision, "checked_at": timezone.now().isoformat(), "checks": serialize_checks(kept)}
    inquiry.save(update_fields=["verification", "updated_at"])
    sync_tasks(inquiry, kept)
    return kept
