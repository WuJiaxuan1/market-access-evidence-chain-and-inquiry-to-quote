import hashlib
import re
from datetime import date, datetime as datetime_class, timedelta
from decimal import Decimal
from pathlib import Path

from django.core.management.base import BaseCommand
from openpyxl import load_workbook

from core.certificates import parse_grs, parse_iscc, parse_iso, parse_lca, parse_oeko
from core.documents import read_text
from core.models import (
    CertificateScope,
    Contact,
    Customer,
    Evidence,
    IndustryPremium,
    Inquiry,
    KnowledgeEntry,
    Order,
    OrderLine,
    PriceTier,
    PriceVersion,
    Product,
    QualityIssue,
    Site,
    Specification,
)
from core.claims import review_claims
from core.enterprise_data import enterprise_data_path, load_enterprise_data, price_tier_overrides, product_catalog
from core.evidence_rules import refresh_checks
from core.services import add_message, is_outbound, rebuild_claims, rebuild_requirements
from core.specs import compare_languages, parse_spec_table

class Command(BaseCommand):
    help = "导入产品、证书、价格、订单和询盘资料"

    def add_arguments(self, parser):
        parser.add_argument("--dry-run", action="store_true")

    def handle(self, *args, **options):
        root = Path(__file__).resolve().parents[4] / "source-materials" / "data"
        dry = options["dry_run"]
        if not root.exists():
            self.stderr.write("未找到受控资料目录")
            return
        self.enterprise = load_enterprise_data(root)
        self.enterprise_loaded = enterprise_data_path(root).exists()
        if not self.enterprise_loaded:
            self.stdout.write("未找到受控企业数据文件，知识库、厂址与产品目录为空")
        self.products = product_catalog()
        self.price_overrides = price_tier_overrides()
        self.industry_names = self.enterprise["industry_names"]
        self.unmapped_industries = tuple(self.enterprise["unmapped_industries"])
        counts = {"products": 0, "evidence": 0, "scopes": 0, "specifications": 0, "prices": 0, "industry_rules": 0, "orders": 0, "messages": 0, "issues": 0}
        seen_evidence = set()
        seen_industries = set()
        self.issue_titles = set()
        if not dry:
            for code, (name, family, description) in self.products.items():
                Product.objects.update_or_create(code=code, defaults={"name": name, "family": family, "description": description})
            for site in self.enterprise["sites"]:
                Site.objects.update_or_create(name=site["name"], defaults={"address": site["address"], "role": site["role"], "source_ref": "证书与检测报告"})
        counts["products"] = len(self.products)
        for file in sorted(root.rglob("*")):
            if not file.is_file() or file.parent.name.startswith("00-"):
                continue
            folder = file.parent.name
            if file.suffix.lower() == ".pdf":
                counts["evidence"] += self._pdf(file, root, dry, counts, seen_evidence)
            elif file.suffix.lower() == ".xlsx" and "价格表" in file.stem:
                self._prices(file, dry, counts, seen_industries, root)
            elif file.suffix.lower() == ".xlsx" and "订单" in file.stem:
                self._orders(file, dry, counts)
            elif file.suffix.lower() == ".md" and "询盘" in folder:
                self._thread(file, dry, counts)
        self._knowledge(dry, counts)
        if not dry:
            stale = Evidence.objects.filter(storage="source").exclude(fingerprint__in=seen_evidence)
            QualityIssue.objects.filter(document__in=stale).delete()
            stale.delete()
            QualityIssue.objects.filter(title__contains="英文技术资料标题写错牌号").delete()
            QualityIssue.objects.filter(title__regex=r"^WT\d{3} (英文资料参数表牌号与资料不一致|中英文技术资料差异：.+)$").exclude(title__in=self.issue_titles).delete()
            IndustryPremium.objects.exclude(industry__in=seen_industries).delete()
            if self.enterprise_loaded:
                Site.objects.exclude(name__in=[site["name"] for site in self.enterprise["sites"]]).delete()
                KnowledgeEntry.objects.exclude(slug__in=[entry["slug"] for entry in self.enterprise["knowledge"]]).delete()

    # ------------------------------------------------------------- knowledge
    def _knowledge(self, dry, counts):
        entries = self.enterprise["knowledge"]
        counts["knowledge"] = len(entries)
        if dry:
            return
        from datetime import timedelta
        from django.utils import timezone

        review_by = timezone.localdate() + timedelta(days=180)
        for entry in entries:
            slug = entry["slug"]
            KnowledgeEntry.objects.update_or_create(
                slug=slug,
                defaults={"title": entry["title"], "category": entry["category"], "body": entry["body"], "product_codes": entry["codes"], "source_refs": [entry["refs"]], "owner_role": "销售经理", "status": "published", "review_by": review_by},
            )
        self.stdout.write(str({"mode": "预检" if dry else "导入", **counts}))

    # ------------------------------------------------------------------ PDF
    def _pdf(self, file, root, dry, counts, seen_evidence):
        digest = hashlib.sha256(file.read_bytes()).hexdigest()
        relative = file.relative_to(root).as_posix()
        name = file.stem.upper()
        if "GRS" in name:
            entries = [parse_grs(file)]
        elif "ECP" in name:
            entries = [parse_oeko(file)]
        elif "ISCC" in name:
            entries = [parse_iscc(file)]
        elif "LCA" in name or "VERIFICATION" in name:
            entries = [parse_lca(file)]
        elif "ISO" in name:
            entries = parse_iso(file, self.enterprise["iso_certificates"])
        else:
            entries = [self._tds(file)]
        if dry:
            return len(entries)
        for entry in entries:
            evidence = self._evidence(digest + (":" + entry["document_number"] if len(entries) > 1 else ""), entry, relative)
            seen_evidence.add(evidence.fingerprint)
            evidence.scopes.all().delete()
            for row in entry.get("scopes", []):
                CertificateScope.objects.create(
                    evidence=evidence,
                    row_type="product",
                    standard=row.get("standard", ""),
                    product_category=row.get("product_category", ""),
                    product_detail=row.get("product_detail", ""),
                    material=row.get("material", ""),
                    input_material=row.get("input_material", ""),
                    output_material=row.get("output_material", ""),
                    facility_number=row.get("facility_number", ""),
                    restriction=row.get("restriction", ""),
                    page=row.get("page", 1),
                    note=row.get("note", ""),
                    product_codes=row.get("product_codes", []),
                )
                counts["scopes"] += 1
            for row in entry.get("facilities", []):
                CertificateScope.objects.create(
                    evidence=evidence,
                    row_type="facility",
                    standard=row.get("standards", ""),
                    facility_number=row.get("facility_number", ""),
                    facility_name=row.get("name", ""),
                    process=row.get("process", ""),
                    valid_to=row.get("valid_to"),
                    page=row.get("page", 3),
                    note=f"{row.get('role', '')}；{row.get('address', '')}；发证机构 {row.get('certification_body', '')}".strip("；"),
                )
                counts["scopes"] += 1
            if entry.get("manual_entry"):
                QualityIssue.objects.get_or_create(
                    title=f"{entry['title']} 为扫描件，登记内容由人工核对录入",
                    defaults={"document": evidence, "severity": "warning", "affected_fields": ["证书编号", "有效期", "认证范围"], "owner_role": "认证与质量", "conclusion": "须由认证负责人对照扫描原页复核后关闭。", "basis": entry["limitations"]},
                )
                counts["issues"] += 1
            if entry["kind"] == "TDS":
                counts["specifications"] += self._specifications(evidence, file, entry)
        return len(entries)

    def _tds(self, file):
        match = re.match(r"(WT\d{3})", file.stem.upper())
        code = match.group(1) if match else ""
        language = "zh" if "中文" in file.stem else "en"
        pages = read_text(file)
        return {
            "kind": "TDS",
            "title": f"{code} 产品技术资料（{'中文' if language == 'zh' else '英文'}）",
            "document_number": "",
            "site": self.enterprise["sites"][0]["name"] if self.enterprise["sites"] else "",
            "pages": f"1-{max(len(pages), 1)}",
            "language": language,
            "product_codes": [code] if code else [],
            "summary": "产品技术资料；指标、检测方法、单位及上下界是否包含以原页为准。",
            "limitations": "技术资料不能代替批次 COA 或检测报告。",
            "scopes": [],
            "facilities": [],
            "product_code": code,
        }

    def _evidence(self, fingerprint, entry, relative):
        existing = Evidence.objects.filter(fingerprint=fingerprint).first()
        values = {
            "title": entry["title"],
            "document_number": entry.get("document_number", ""),
            "kind": entry["kind"],
            "product_codes": entry.get("product_codes", []),
            "site": entry.get("site", ""),
            "valid_from": entry.get("valid_from"),
            "valid_to": entry.get("valid_to"),
            "summary": entry.get("summary", ""),
            "scope": entry.get("scope", ""),
            "limitations": entry.get("limitations", ""),
            "issuer": entry.get("issuer", ""),
            "issued_at": entry.get("issued_at"),
            "pages": entry.get("pages", ""),
            "version_label": entry.get("version", ""),
            "language": entry.get("language", "zh"),
            "source_ref": relative,
            "storage": "source",
        }
        if existing:
            if any(getattr(existing, key) != value for key, value in values.items()):
                values["reviewed"] = False
                values["reviewed_by"] = None
                values["reviewed_at"] = None
                values["review_conclusion"] = ""
            Evidence.objects.filter(pk=existing.pk).update(**values)
            return Evidence.objects.get(pk=existing.pk)
        return Evidence.objects.create(fingerprint=fingerprint, **values)

    def _specifications(self, evidence, file, entry):
        rows = parse_spec_table(file, 1, entry["language"])
        product = Product.objects.filter(code=entry["product_code"]).first()
        if not product:
            return 0
        Specification.objects.filter(product=product, evidence=evidence).delete()
        for row in rows:
            bounds = row.get("bounds") or {}
            Specification.objects.create(
                product=product,
                evidence=evidence,
                language=entry["language"],
                item=row["item"],
                unit=row["unit"],
                standard=row["standard"],
                lower=bounds.get("lower"),
                upper=bounds.get("upper"),
                lower_inclusive=bounds.get("lower_inclusive", True),
                upper_inclusive=bounds.get("upper_inclusive", True),
                test_method=row["method"],
                page=row["page"],
            )
        if entry["language"] == "en":
            chinese = Specification.objects.filter(product=product, language="zh").order_by("id")
            english = Specification.objects.filter(product=product, language="en").order_by("id")
            if chinese.exists() and english.exists():
                differences = compare_languages(
                    [{"item": item.item, "unit": item.unit, "standard": item.standard, "method": item.test_method, "bounds": {"lower": item.lower, "upper": item.upper, "lower_inclusive": item.lower_inclusive, "upper_inclusive": item.upper_inclusive} if item.lower is not None or item.upper is not None else None} for item in chinese],
                    [{"item": item.item, "unit": item.unit, "standard": item.standard, "method": item.test_method, "bounds": {"lower": item.lower, "upper": item.upper, "lower_inclusive": item.lower_inclusive, "upper_inclusive": item.upper_inclusive} if item.lower is not None or item.upper is not None else None} for item in english],
                )
                text = read_text(file)
                heading = " ".join(text[0].split("\n")[:12]) if text else ""
                own_digits = entry["product_code"][-3:]
                spec_title = re.search(r"specifications\s+of\s+Renovaire.{0,12}?\s*WT\s*(\d{3})", heading, re.I)
                title_digits = spec_title.group(1) if spec_title else None
                if title_digits and title_digits != own_digits:
                    differences.append({
                        "field": "参数表牌号",
                        "item_en": entry["product_code"],
                        "zh": f"本资料是 {entry['product_code']} 的英文技术资料",
                        "en": f"英文原件的参数表写成了 WT{title_digits}",
                        "severity": "warning",
                    })
                for difference in differences:
                    if difference["severity"] != "warning":
                        continue
                    if difference["field"] == "参数表牌号":
                        title = f"{entry['product_code']} 英文资料参数表牌号与资料不一致"
                        affected = ["参数表牌号"]
                        conclusion = "英文资料参数表写成了另一个牌号，指标数值与中文原件一致。对外使用前由认证负责人确认以中文原件为准。"
                        basis = f"英文原件参数表写的是 WT{title_digits}，本资料实际牌号为 {entry['product_code']}"
                    else:
                        title = f"{entry['product_code']} 中英文技术资料差异：{difference['field']}"
                        affected = [difference["field"]]
                        conclusion = "中英文资料在同一指标上的表述不一致，以中文原件为准，对外使用前由认证负责人确认。"
                        basis = f"中文原件：{difference.get('zh') or '—'}；英文原件：{difference.get('en') or '—'}"
                    self.issue_titles.add(title)
                    QualityIssue.objects.get_or_create(
                        title=title,
                        defaults={"document": evidence, "severity": "warning", "affected_fields": affected, "owner_role": "认证与质量", "conclusion": conclusion, "basis": basis},
                    )
        return len(rows)

    # ---------------------------------------------------------------- prices
    def _prices(self, file, dry, counts, seen_industries, root):
        workbook = load_workbook(file, data_only=True, read_only=True)
        years = set()
        for sheet in workbook.worksheets:
            if sheet.title == "标准售价":
                for row_number, row in enumerate(sheet.iter_rows(values_only=True), start=1):
                    if row_number == 1 or not row or not row[1]:
                        continue
                    code_match = re.search(r"WT\d{3}", str(row[1]))
                    price, year_cell = row[3], str(row[4] or "")
                    year_match = re.search(r"20\d{2}", year_cell)
                    if not code_match or not isinstance(price, (int, float)) or not year_match:
                        counts["issues"] += 1
                        continue
                    code, year = code_match.group(0), int(year_match.group(0))
                    years.add(year)
                    tier_text = str(row[2] or "").replace(" ", "")
                    minimum, maximum, upper_inclusive = self._tier_bounds(tier_text, row[2], code)
                    if minimum is None:
                        counts["issues"] += 1
                        continue
                    note = str(row[6] or "")
                    caution = ""
                    for override in self.price_overrides:
                        if override.get("product_code") != code or override.get("year") != year:
                            continue
                        if "quantity" in override and override["quantity"] != row[2]:
                            continue
                        if override.get("caution"):
                            caution = override["caution"]
                    if year == 2030 and price == 1:
                        caution = "2030 年单价异常，限制自动采用"
                    if "需询价确认" in note:
                        caution = "询价确认" + ("；" + caution if caution else "")
                    if not dry:
                        PriceTier.objects.update_or_create(
                            year=year,
                            product_code=code,
                            source_row=row_number,
                            defaults={"minimum_month_tons": minimum, "maximum_month_tons": maximum, "upper_inclusive": upper_inclusive, "price_cny_kg": price, "source_ref": "标准售价", "caution": caution, "automatically_applicable": not bool(caution)},
                        )
                    counts["prices"] += 1
            elif sheet.title == "客户行业":
                for row_number, row in enumerate(sheet.iter_rows(values_only=True), start=1):
                    if row_number == 1 or not row or not row[0] or row[1] is None:
                        continue
                    industry, raw = str(row[0]).strip(), row[1]
                    if isinstance(raw, (int, float, Decimal)):
                        low = high = Decimal(str(raw))
                    else:
                        bounds = re.search(r"(\d+(?:\.\d+)?)\s*%\s*[-–至]\s*(\d+(?:\.\d+)?)\s*%", str(raw))
                        if not bounds:
                            continue
                        low, high = (Decimal(bounds.group(index)) / 100 for index in (1, 2))
                    if not dry:
                        IndustryPremium.objects.update_or_create(industry=self.industry_names.get(industry, industry), defaults={"low": low, "high": high, "source_row": row_number, "source_ref": "标准售价"})
                        seen_industries.add(self.industry_names.get(industry, industry))
                    counts["industry_rules"] += 1
        workbook.close()
        if not dry:
            for year in sorted(years):
                products_in_year = sorted({tier.product_code for tier in PriceTier.objects.filter(year=year)})
                coverage = "、".join(products_in_year)
                note = f"原始价表仅提供 {year} 年 {len(products_in_year)} 个牌号（{coverage}）的价格"
                if year != 2027:
                    note += "；该年份只登记了月采购量 1000 吨以上的档位"
                    for override in self.price_overrides:
                        if override.get("product_code") in products_in_year and override.get("year") == year and override.get("note"):
                            note += "，且" + override["note"]
                PriceVersion.objects.update_or_create(
                    year=year,
                    defaults={"status": "active" if year == 2027 else "pending", "note": note, "source_ref": file.relative_to(root).as_posix(), "coverage": coverage, "usable": year == 2027},
                )

    @staticmethod
    def _tier_bounds(text, raw, code):
        if "500" in text and "1000" in text:
            return Decimal("500"), Decimal("1000"), False
        if "100" in text and "500" in text:
            return Decimal("100"), Decimal("500"), False
        if text.replace("＜", "<").startswith("<100"):
            return Decimal("0"), Decimal("100"), False
        if "1000" in text:
            return Decimal("1000"), None, False
        for override in price_tier_overrides():
            if override.get("product_code") == code and override.get("quantity") == raw and override.get("minimum_month_tons") is not None:
                return Decimal(override["minimum_month_tons"]), Decimal(override["maximum_month_tons"]), False
        return None, None, False

    # ---------------------------------------------------------------- orders
    def _orders(self, file, dry, counts):
        workbook = load_workbook(file, data_only=True, read_only=True)
        sheet = workbook[workbook.sheetnames[0]]
        rows = sheet.iter_rows(values_only=True)
        headers = next(rows)
        columns = {str(value): index for index, value in enumerate(headers) if value}

        def get(row, name):
            index = columns.get(name)
            return row[index] if index is not None and index < len(row) else None

        for row in rows:
            number = str(get(row, "订单编号") or "").strip()
            if not number:
                continue
            counts["orders"] += 1
            if dry:
                continue
            customer_name = str(get(row, "客户名称") or "待确认客户").strip()
            industry = str(get(row, "客户行业") or "").strip()
            customer, _ = Customer.objects.update_or_create(name=customer_name, defaults={"industry": industry, "market": str(get(row, "目标市场") or ""), "source_ref": "客户订单"})
            contact_name = str(get(row, "联系人") or "").strip()
            if contact_name:
                Contact.objects.get_or_create(customer=customer, name=contact_name)
            raw_date = get(row, "订单日期")
            ordered_at = raw_date.date() if hasattr(raw_date, "date") else date.fromisoformat(str(raw_date)[:10]) if raw_date else None
            order, _ = Order.objects.update_or_create(
                number=number,
                defaults={
                    "customer": customer,
                    "ordered_at": ordered_at,
                    "market": str(get(row, "目标市场") or ""),
                    "destination_port": str(get(row, "目的港") or ""),
                    "monthly_tons": get(row, "采购量(吨/月)"),
                    "packaging": str(get(row, "包装") or ""),
                    "trade_term": str(get(row, "贸易条款") or ""),
                    "payment_terms": str(get(row, "账期") or ""),
                    "delivery_window": str(get(row, "交期") or ""),
                    "salesperson": str(get(row, "对接销售") or ""),
                    "source_ref": "客户订单",
                },
            )
            product_match = re.search(r"WT\d{3}", str(get(row, "产品编号") or ""))
            price = get(row, "成交价(元/kg)")
            certificates = [part.strip() for part in str(get(row, "认证要求") or "").split("、") if part.strip()]
            if product_match:
                OrderLine.objects.update_or_create(
                    order=order,
                    product_code=product_match.group(0),
                    defaults={"standard": str(get(row, "执行标准") or ""), "unit_price_cny_kg": price if price is not None else None, "currency": "CNY", "certification_requirements": certificates},
                )
            if price is None:
                QualityIssue.objects.get_or_create(title=f"订单 {number} 成交价缺失", defaults={"severity": "warning", "affected_fields": ["成交价"], "owner_role": "销售经理", "conclusion": "空值不填 0；该订单不进入成交价统计。", "basis": "客户订单原件"})
                counts["issues"] += 1
            if industry in self.unmapped_industries:
                QualityIssue.objects.get_or_create(title=f"行业映射待确认：{industry}", defaults={"severity": "warning", "affected_fields": ["行业溢价"], "owner_role": "销售经理", "conclusion": "价表没有该行业规则，不按零溢价处理。", "basis": "标准售价·客户行业"})
                counts["issues"] += 1
        workbook.close()

    # ---------------------------------------------------------------- thread
    def _thread_heading(self, text):
        """Read the customer name and the subject from the title of the mail file."""
        title = (re.match(r"#\s*([^#\n]+)", text) or [""])[0].strip()
        name, _, subject = title.partition("｜")
        name = re.sub(r"\s+", " ", name).strip()
        name = re.sub(r"(?<=[\u4e00-\u9fff])(?=[A-Za-z0-9])", " ", name)
        subject = re.sub(r"：\s*往返邮件\s*$", "", subject).strip() or title
        return name or "待确认客户", subject

    def _first_received_at(self):
        """Return the time the first customer email arrived, taken from the controlled data."""
        raw = (self.enterprise.get("thread") or {}).get("first_received_at")
        if not raw:
            return datetime_class.now()
        return datetime_class.fromisoformat(raw)

    def _thread(self, file, dry, counts):
        text = file.read_text(encoding="utf-8")
        parts = re.split(r"(?=^## 邮件 \d+｜)", text, flags=re.M)
        mails = []
        for part in parts:
            heading = re.match(r"## 邮件 (\d+)｜([^\n]+)", part)
            if heading:
                mails.append({"sequence": int(heading.group(1)), "heading": heading.group(2), "body": part.strip()})
        counts["messages"] += len(mails)
        if dry:
            return
        customer_name, subject = self._thread_heading(text)
        inquiry = Inquiry.objects.filter(subject=subject).first()
        if inquiry is None:
            inquiry = Inquiry.objects.create(subject=subject, customer_name=customer_name)
        if inquiry.owner_id is None:
            from django.contrib.auth import get_user_model

            sellers = list(get_user_model().objects.filter(groups__name="sales", is_active=True).order_by("id"))
            if sellers:
                # 优先本机演示账号，其次最早建立的销售账号；不按数量决定，否则多一个销售账号就会让询盘失去归属。
                inquiry.owner = next((user for user in sellers if user.username == "local-sales"), sellers[0])
                inquiry.save(update_fields=["owner", "updated_at"])
            else:
                self.stdout.write("提示：还没有销售账号，询盘暂时无人认领；执行 python manage.py create_local_admin 后重新导入即可。")
        for mail in mails:
            source_date = (re.search(r"20\d{2}-\d{2}-\d{2}", mail["heading"]) or [""])[0]
            existing = inquiry.messages.filter(sequence=mail["sequence"]).first()
            received_at = None
            if mail["sequence"] == 1:
                from django.utils import timezone as django_timezone

                received_at = django_timezone.make_aware(self._first_received_at(), django_timezone.get_current_timezone())
            if existing:
                existing.direction = "outbound" if is_outbound(mail["body"]) else "inbound"
                existing.source_date = source_date
                existing.needs_reply = existing.direction == "inbound"
                existing.is_draft = bool(re.search(r"DRAFT|草稿", mail["heading"], re.I))
                if received_at:
                    existing.received_at = received_at
                    existing.due_at = received_at + timedelta(hours=inquiry.response_hours)
                existing.save(update_fields=["direction", "source_date", "needs_reply", "is_draft", "received_at", "due_at"])
                continue
            message, created = add_message(inquiry, mail["body"], inquiry.subject, source_ref="客户往来邮件")
            message.source_date = source_date
            message.is_draft = bool(re.search(r"DRAFT|草稿", mail["heading"], re.I))
            if received_at:
                message.received_at = received_at
                message.due_at = received_at + timedelta(hours=inquiry.response_hours)
            message.save(update_fields=["source_date", "is_draft", "received_at", "due_at"])
        rebuilt = rebuild_requirements(inquiry)
        for key, field in (inquiry.requirements or {}).items():
            if field.get("status") not in ("confirmed", "confirmed_fact"):
                continue
            fresh = rebuilt.get(key)
            if fresh is None or fresh.get("value") == field.get("value"):
                rebuilt[key] = field
            else:
                rebuilt[key] = {**fresh, "previous_value": field.get("value")}
        inquiry.requirements = rebuilt
        first = inquiry.messages.filter(sequence=1).first()
        if first and first.received_at:
            inquiry.received_at = first.received_at
            inquiry.due_at = first.due_at
        inquiry.save(update_fields=["requirements", "received_at", "due_at", "updated_at"])
        rebuild_claims(inquiry)
        refresh_checks(inquiry)
        review_claims(inquiry)
