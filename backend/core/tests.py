from datetime import datetime, timezone
from decimal import Decimal
from unittest import mock

from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.test import TestCase, override_settings
from rest_framework.test import APIClient

from .models import IndustryPremium, Inquiry, Message, PriceTier, PriceVersion, Product
from .pricing import calculate_quote, usd_per_kg
from .services import add_message, extract_requirements

SYNTHETIC_ENTERPRISE_DATA = {
    "company": {
        "name": "示例公司",
        "tagline": "市场与销售",
        "seller_legal_name": "示例材料有限公司",
        "signature_zh": "示例公司 销售团队",
        "signature_en": "Example Sales Team",
        "outbound_markers": ["example sales team"],
        "name_aliases": ["example"],
    },
    "products": [
        {"code": "PA100", "name": "半消光 r-PET", "family": "再生切片", "description": "示例半消光切片", "materials": ["PET"]},
        {"code": "PA201", "name": "大有光 r-PET", "family": "再生切片", "description": "示例大有光切片", "materials": ["PET"]},
    ],
    "missing_documents": {"COA": ("客户要批次 COA，资料库里没有", "按交付批次提供 COA", "质量负责人")},
    "industry_aliases": {"纺织": "纺织业", "纺织行业": "纺织业", "服装": "服装品牌", "服装纺织": "服装品牌"},
    "industry_names": {"纺织业": "纺织业", "化工": "化工"},
    "unmapped_industries": ["汽车轮胎"],
    "site_aliases": {"SiteA": "示例甲厂", "SiteB": "示例乙厂"},
    "certificate_narratives": {"GRS / RCS": {"site": "示例甲厂", "scope": "示例适用范围", "limitations": "示例限制", "summary": "示例摘要"}},
    "knowledge": [],
    "iso_certificates": [],
    "sites": [],
    "thread": {},
}


def _document_root(path):
    """Point the view at a temporary document root so tests never depend on the machine layout."""
    from contextlib import contextmanager

    from .views import InquiryViewSet

    @contextmanager
    def override():
        original = InquiryViewSet.source_root
        InquiryViewSet.source_root = path
        try:
            yield
        finally:
            InquiryViewSet.source_root = original

    return override()


class InquiryWorkflowTests(TestCase):
    def setUp(self):
        patcher = mock.patch("core.enterprise_data.load_enterprise_data", return_value=SYNTHETIC_ENTERPRISE_DATA)
        patcher.start()
        self.addCleanup(patcher.stop)
        Product.objects.create(code="PA100", name="半消光 r-PET", family="再生切片")
        Product.objects.create(code="PA201", name="大有光 r-PET", family="再生切片")
        for minimum, maximum, price in [(0, 100, 14.5), (100, 500, 14), (500, 1000, 13.5), (1000, None, 13)]:
            PriceTier.objects.create(year=2027, product_code="PA100", minimum_month_tons=minimum, maximum_month_tons=maximum, price_cny_kg=price)
        PriceVersion.objects.create(year=2027, status="active")
        IndustryPremium.objects.create(industry="纺织业", low="0", high="0", source_row=2)

    def test_first_message_extracts_only_current_facts(self):
        first = extract_requirements("PA100 and PA201, 1FCL, 25kg/bag, 24MT, CFR Santos, GRS and LCA", 1)
        self.assertEqual(first["first_order_tons"]["value"], "24")
        self.assertEqual(first["containers"]["value"], 1)
        self.assertEqual(first["packaging"]["value"], "25 kg/袋")
        self.assertEqual(first["trade_term"]["value"], "CFR Santos")
        self.assertEqual(set(first["certification_and_documents"]["value"]), {"GRS", "LCA"})
        self.assertNotIn("monthly_tons", first)
        self.assertNotIn("payment_terms", first)
        self.assertNotIn("product_preference", first)

    def test_monthly_price_boundaries_and_goods_value(self):
        expected = {99: "14.5000", 100: "14.0000", 499: "14.0000", 500: "13.5000", 999: "13.5000", 1000: "13.0000"}
        for amount, price in expected.items():
            self.assertEqual(calculate_quote({"product_code": "PA100", "monthly_tons": amount, "first_order_tons": 24})["base_cny_kg"], price)
        result = calculate_quote({"product_code": "PA100", "monthly_tons": 150, "first_order_tons": 24, "industry": "纺织", "valid_until": "2027-01-15", "payment_terms": "30 天", "delivery_window": "1 月初"})
        self.assertEqual(result["goods_value_cny"], "336000.00")
        self.assertEqual(result["bag_count"], "960")
        self.assertEqual(result["unit_cny_kg"], "14.0000")
        self.assertEqual(result["blockers"], [])

    def test_monthly_interval_preserves_both_tiers_and_blocks_approval(self):
        result = calculate_quote({"product_code": "PA100", "monthly_tons": "150-200", "first_order_tons": 24, "industry": "纺织", "trade_term": "CFR Santos"})
        self.assertEqual(result["base_cny_kg"], "14.0000")
        self.assertEqual(result["goods_value_cny"], "336000.00")
        self.assertIsNone(result["unit_cny_kg"])
        self.assertTrue(any("区间" in blocker for blocker in result["blockers"]))
        self.assertTrue(any("运费" in blocker for blocker in result["blockers"]))

    def test_interval_crossing_tiers_reports_both_prices(self):
        result = calculate_quote({"product_code": "PA100", "monthly_tons": "400-600", "first_order_tons": 24})
        self.assertEqual(result["base_cny_kg"], "13.5000")
        self.assertEqual(result["base_high_cny_kg"], "14.0000")
        self.assertTrue(any("跨" in blocker for blocker in result["blockers"]))

    def test_pricing_reads_imported_industry_premium(self):
        IndustryPremium.objects.create(industry="化工", low="0.1", high="0.1", source_row=3)
        result = calculate_quote({"product_code": "PA100", "monthly_tons": 150, "first_order_tons": 24, "industry": "化工"})
        self.assertEqual(result["industry_range_cny_kg"], ["15.40", "15.40"])

    def test_unknown_industry_does_not_price(self):
        result = calculate_quote({"product_code": "PA100", "monthly_tons": 150, "first_order_tons": 24, "industry": "汽车轮胎", "valid_until": "2027-01-15", "payment_terms": "30 天", "delivery_window": "1 月初"})
        self.assertTrue(any("溢价规则" in blocker for blocker in result["blockers"]))
        self.assertIsNone(result["unit_cny_kg"])

    def test_invalid_monthly_interval_does_not_select_tier(self):
        result = calculate_quote({"product_code": "PA100", "monthly_tons": "200–150", "first_order_tons": 24})
        self.assertTrue(any("上限不能小于下限" in blocker for blocker in result["blockers"]))

    def test_unconfirmed_price_version_blocks_quoting(self):
        PriceVersion.objects.filter(year=2027).update(status="pending")
        result = calculate_quote({"product_code": "PA100", "monthly_tons": 150, "first_order_tons": 24})
        self.assertTrue(any("尚未确认生效" in blocker for blocker in result["blockers"]))

    def test_usd_formula_reference(self):
        value = usd_per_kg(14, 0, "7.20", 0, 2760, 24000)
        self.assertEqual(str(value.quantize(Decimal("0.000001"))), "2.059444")

    def test_identical_message_is_idempotent(self):
        inquiry = Inquiry.objects.create(subject="产品需求")
        _, created = add_message(inquiry, "PA100 24MT")
        _, repeated = add_message(inquiry, "PA100 24MT")
        self.assertTrue(created)
        self.assertFalse(repeated)
        self.assertEqual(Message.objects.filter(inquiry=inquiry).count(), 1)

    def test_sales_mail_keeps_claims_but_not_customer_requirements(self):
        inquiry = Inquiry.objects.create(subject="产品需求")
        add_message(inquiry, "From: Contact 1\nTo: Example Sales Team\n\nPA100 24MT")
        add_message(inquiry, "From: Example Sales Team\nTo: Contact 1\n\nPA201 50MT at RMB 13.5/kg attached")
        inquiry.refresh_from_db()
        self.assertEqual(inquiry.requirements["products"]["value"], ["PA100"])
        self.assertEqual(inquiry.messages.order_by("sequence").last().direction, "outbound")
        self.assertTrue(any(claim["kind"] == "价格" for claim in inquiry.claims))
        self.assertTrue(all(claim["status"] == "unverified" for claim in inquiry.claims))

    def test_direction_uses_sender_header(self):
        inquiry = Inquiry.objects.create(subject="产品需求")
        inbound, _ = add_message(inquiry, "**From:** Contact 1, Customer A (Purchasing)\n**To:** Example Sales Team\n\nPA100 24MT")
        outbound, _ = add_message(inquiry, "**From:** Example Sales Team\n**To:** Contact 1, Customer A\n\nThanks")
        self.assertEqual(inbound.direction, "inbound")
        self.assertEqual(outbound.direction, "outbound")

    def test_list_fields_are_merged_not_replaced(self):
        inquiry = Inquiry.objects.create(subject="产品需求")
        add_message(inquiry, "PA100 and PA201 24MT")
        add_message(inquiry, "For the chips we need GRS and LCA.")
        inquiry.refresh_from_db()
        self.assertEqual(inquiry.requirements["products"]["value"], ["PA100", "PA201"])
        self.assertEqual(set(inquiry.requirements["certification_and_documents"]["value"]), {"GRS", "LCA"})

    def test_response_deadline_requires_known_receipt_time(self):
        inquiry = Inquiry.objects.create(subject="产品需求")
        add_message(inquiry, "PA100 24MT")
        self.assertIsNone(inquiry.due_at)
        received = datetime(2026, 12, 18, 8, 0, tzinfo=timezone.utc)
        add_message(inquiry, "CFR Santos", received_at=received)
        inquiry.refresh_from_db()
        self.assertEqual((inquiry.due_at - inquiry.received_at).total_seconds(), 21600)

    def test_customer_can_create_inquiry_and_add_mail(self):
        user = get_user_model().objects.create_user(username="sales", password="local-test-password")
        client = APIClient()
        client.force_authenticate(user=user)
        created = client.post("/api/v1/inquiries/", {"customer_name": "待确认客户", "subject": "PA100"}, format="json")
        self.assertEqual(created.status_code, 201)
        response = client.post(f"/api/v1/inquiries/{created.data['id']}/messages/", {"body": "PA100 24MT CFR Santos"}, format="json")
        self.assertEqual(response.status_code, 201)

    def test_sales_cannot_approve_and_export(self):
        User = get_user_model()
        sales = User.objects.create_user(username="sales-flow", password="test-password")
        manager = User.objects.create_user(username="manager-flow", password="test-password")
        manager.groups.add(Group.objects.create(name="manager"))
        inquiry = Inquiry.objects.create(subject="PA100", customer_name="客户 甲", owner=sales)
        client = APIClient()
        client.force_authenticate(user=sales)
        draft = client.post(f"/api/v1/inquiries/{inquiry.id}/quote/", {"product_code": "PA100", "monthly_tons": "150", "first_order_tons": "24", "year": 2027}, format="json")
        quote_id = draft.data["id"]
        denied = client.post(f"/api/v1/inquiries/{inquiry.id}/approve_quote/", {"quote_id": quote_id}, format="json")
        self.assertEqual(denied.status_code, 403)
        exported = client.get(f"/api/v1/inquiries/{inquiry.id}/export_quote/?quote_id={quote_id}")
        self.assertEqual(exported.status_code, 403)
        client.force_authenticate(user=manager)
        not_pending = client.post(f"/api/v1/inquiries/{inquiry.id}/approve_quote/", {"quote_id": quote_id}, format="json")
        self.assertEqual(not_pending.status_code, 409)

    def test_requirement_change_supersedes_approved_quote(self):
        from .models import Quote

        sales = get_user_model().objects.create_user(username="sales-owner", password="test-password")
        inquiry = Inquiry.objects.create(subject="PA100", customer_name="客户 甲", owner=sales, requirements={"products": {"value": ["PA100"], "status": "confirmed"}})
        quote = Quote.objects.create(inquiry=inquiry, revision=1, status="approved", inputs={}, result={"product_code": "PA100"}, blockers=[])
        client = APIClient()
        client.force_authenticate(user=sales)
        response = client.post(f"/api/v1/inquiries/{inquiry.id}/requirement/", {"key": "monthly_tons", "value": "500", "revision": inquiry.revision}, format="json")
        self.assertEqual(response.status_code, 200)
        quote.refresh_from_db()
        self.assertEqual(quote.status, "superseded")
        self.assertTrue(quote.recheck_required)

    def test_password_login_and_rejected_passwordless_login(self):
        get_user_model().objects.create_user(username="local-sales", password="test-password")
        client = APIClient()
        with override_settings(ALLOWED_HOSTS=["testserver"]):
            wrong = client.post("/api/v1/session/", {"quick_role": "sales"}, format="json")
            self.assertEqual(wrong.status_code, 400)
            right = client.post("/api/v1/session/", {"username": "local-sales", "password": "test-password"}, format="json")
            self.assertEqual(right.status_code, 200)
            self.assertEqual(right.data["username"], "local-sales")

    def test_anonymous_access_is_refused(self):
        client = APIClient()
        with override_settings(ALLOWED_HOSTS=["testserver"]):
            self.assertEqual(client.get("/api/v1/inquiries/").status_code, 403)
            self.assertEqual(client.get("/api/v1/evidence/").status_code, 403)

    def test_product_actions_use_code_lookup(self):
        from .models import Evidence, Specification

        user = get_user_model().objects.create_user(username="spec-reader", password="test-password")
        Evidence.objects.create(title="PA100 产品技术资料（中文）", kind="TDS", product_codes=["PA100"], source_ref="")
        Specification.objects.create(product=Product.objects.get(code="PA100"), language="zh", item="熔点", unit="℃", standard="258-262", lower=258, upper=262, test_method="GB/T14190-2017")
        client = APIClient()
        client.force_authenticate(user=user)
        with override_settings(ALLOWED_HOSTS=["testserver"]):
            rows = client.get("/api/v1/products/PA100/specifications/")
            self.assertEqual(rows.status_code, 200)
            self.assertEqual(len(rows.data["rows"]), 1)
            evidence = client.get("/api/v1/products/PA100/evidence/")
            self.assertEqual(evidence.status_code, 200)

    def test_requirement_rejects_unknown_product_codes(self):
        user = get_user_model().objects.create_user(username="field-editor", password="test-password")
        inquiry = Inquiry.objects.create(subject="PA100", customer_name="客户 甲", owner=user)
        client = APIClient()
        client.force_authenticate(user=user)
        url = f"/api/v1/inquiries/{inquiry.id}/requirement/"
        with override_settings(ALLOWED_HOSTS=["testserver"]):
            unknown = client.post(url, {"key": "products", "value": ["PA999"], "revision": inquiry.revision}, format="json")
            self.assertEqual(unknown.status_code, 400)
            empty = client.post(url, {"key": "products", "value": [], "revision": inquiry.revision}, format="json")
            self.assertEqual(empty.status_code, 400)
            bad_preference = client.post(url, {"key": "product_preference", "value": {"primary": "PA999"}, "revision": inquiry.revision}, format="json")
            self.assertEqual(bad_preference.status_code, 400)
            good = client.post(url, {"key": "product_preference", "value": {"primary": "PA100", "backup": "PA201"}, "revision": inquiry.revision}, format="json")
            self.assertEqual(good.status_code, 200)
        inquiry.refresh_from_db()
        self.assertEqual(inquiry.requirements["product_preference"]["status"], "confirmed")
        self.assertEqual(inquiry.requirements["product_preference"]["value"], {"primary": "PA100", "backup": "PA201"})

    def test_confirm_all_requirements_skips_missing_fields(self):
        user = get_user_model().objects.create_user(username="batch-confirm", password="test-password")
        inquiry = Inquiry.objects.create(subject="PA100", customer_name="客户 甲", owner=user, requirements={
            "products": {"value": ["PA100"], "status": "needs_confirmation"},
            "first_order_tons": {"value": "24", "status": "needs_confirmation"},
        })
        client = APIClient()
        client.force_authenticate(user=user)
        with override_settings(ALLOWED_HOSTS=["testserver"]):
            response = client.post(f"/api/v1/inquiries/{inquiry.id}/confirm_requirements/", {"revision": inquiry.revision}, format="json")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(sorted(response.data["confirmed"]), ["first_order_tons", "products"])
        self.assertIn("monthly_tons", response.data["skipped"])
        inquiry.refresh_from_db()
        self.assertEqual(inquiry.requirements["products"]["status"], "confirmed")

    def test_draft_quote_can_be_deleted_but_pending_cannot(self):
        from .models import Quote

        user = get_user_model().objects.create_user(username="quote-owner", password="test-password")
        inquiry = Inquiry.objects.create(subject="PA100", customer_name="客户 甲", owner=user)
        draft = Quote.objects.create(inquiry=inquiry, revision=1, status="draft", quote_number="QT-20260101-001")
        pending = Quote.objects.create(inquiry=inquiry, revision=2, status="pending", quote_number="QT-20260101-002")
        client = APIClient()
        client.force_authenticate(user=user)
        with override_settings(ALLOWED_HOSTS=["testserver"]):
            blocked = client.post(f"/api/v1/inquiries/{inquiry.id}/delete_quote/", {"quote_id": pending.id}, format="json")
            self.assertEqual(blocked.status_code, 409)
            removed = client.post(f"/api/v1/inquiries/{inquiry.id}/delete_quote/", {"quote_id": draft.id}, format="json")
            self.assertEqual(removed.status_code, 200)
        self.assertFalse(Quote.objects.filter(pk=draft.pk).exists())
        self.assertTrue(Quote.objects.filter(pk=pending.pk).exists())

    def test_claim_resolution_survives_recheck(self):
        user = get_user_model().objects.create_user(username="claim-owner", password="test-password")
        inquiry = Inquiry.objects.create(subject="PA100", customer_name="客户 甲", owner=user, claims=[{"kind": "价格", "statement": "USD 2.01/kg", "amount": "2.01", "currency": "USD", "source_message": 4, "status": "unverified"}])
        client = APIClient()
        client.force_authenticate(user=user)
        with override_settings(ALLOWED_HOSTS=["testserver"]):
            client.post(f"/api/v1/inquiries/{inquiry.id}/verify/", {}, format="json")
            resolved = client.post(f"/api/v1/inquiries/{inquiry.id}/claim_decision/", {"kind": "价格", "statement": "USD 2.01/kg", "source_message": 4, "resolved": True, "note": "已与客户确认该价格仅为参考"}, format="json")
            self.assertEqual(resolved.status_code, 200)
            client.post(f"/api/v1/inquiries/{inquiry.id}/verify/", {}, format="json")
        inquiry.refresh_from_db()
        self.assertTrue(inquiry.claims[0]["resolved"])
        self.assertIn("仅为参考", inquiry.claims[0]["resolution_note"])
        self.assertIn("参考价", inquiry.claims[0]["title"])

    def test_export_documents_bundles_matched_certificates_only(self):
        import io
        import tempfile
        import zipfile
        from pathlib import Path

        from .models import CertificateScope, Evidence

        user = get_user_model().objects.create_user(username="document-owner", password="test-password")
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            for name in ("grs.pdf", "oeko.pdf"):
                (root / name).write_bytes(b"%PDF-1.4 test")
            grs = Evidence.objects.create(title="范围证书", kind="GRS / RCS", document_number="TEST-GRS-0001", product_codes=["PA100"], source_ref="grs.pdf")
            CertificateScope.objects.create(evidence=grs, row_type="product", standard="RCS", product_detail="Chips (pellets) (PD0085)", product_codes=["PA100"])
            oeko = Evidence.objects.create(title="生态护照", kind="OEKO-TEX ECO PASSPORT", document_number="TEST-ECO-0002", product_codes=["PA100"], source_ref="oeko.pdf")
            CertificateScope.objects.create(evidence=oeko, row_type="product", standard="OEKO-TEX ECO PASSPORT", product_detail="semi-dull PET chips", product_codes=["PA100"])
            inquiry = Inquiry.objects.create(subject="PA100", customer_name="客户 甲", owner=user, requirements={
                "products": {"value": ["PA100"], "status": "confirmed"},
                "certification_and_documents": {"value": ["RCS 100", "OEKO-TEX ECO PASSPORT"], "status": "confirmed"},
            })
            client = APIClient()
            client.force_authenticate(user=user)
            with override_settings(ALLOWED_HOSTS=["testserver"]), _document_root(root):
                response = client.get(f"/api/v1/inquiries/{inquiry.id}/export_documents/")
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response["Content-Type"], "application/zip")
            with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
                names = archive.namelist()
                self.assertIn("资料清单.txt", names)
                pdfs = [name for name in names if name.endswith(".pdf")]
                self.assertEqual(len(pdfs), 2)
                self.assertTrue(any("范围证书" in name and "TEST-GRS-0001" in name for name in pdfs))
                self.assertTrue(any("生态护照" in name and "TEST-ECO-0002" in name for name in pdfs))
                manifest = archive.read("资料清单.txt").decode("utf-8")
            self.assertIn("TEST-ECO-0002", manifest)
            self.assertNotIn("source-materials", manifest)

            inquiry.requirements["certification_and_documents"] = {"value": ["REACH SVHC"], "status": "confirmed"}
            inquiry.save(update_fields=["requirements"])
            with override_settings(ALLOWED_HOSTS=["testserver"]), _document_root(root):
                missing = client.get(f"/api/v1/inquiries/{inquiry.id}/export_documents/")
            self.assertEqual(missing.status_code, 200)
            with zipfile.ZipFile(io.BytesIO(missing.content)) as archive:
                names = archive.namelist()
                self.assertEqual([name for name in names if name.endswith(".pdf")], [])
                manifest = archive.read("资料清单.txt").decode("utf-8")
            self.assertIn("REACH SVHC", manifest)
            self.assertIn("缺件", manifest)

    def test_export_documents_reads_only_from_controlled_root(self):
        import io
        import tempfile
        import zipfile
        from pathlib import Path

        from .models import CertificateScope, Evidence

        user = get_user_model().objects.create_user(username="document-guard", password="test-password")
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "outside.pdf").write_bytes(b"%PDF-1.4 test")
            escaping = Evidence.objects.create(title="范围证书", kind="GRS / RCS", document_number="CU-TEST-1", product_codes=["PA100"], source_ref="../outside.pdf")
            CertificateScope.objects.create(evidence=escaping, row_type="product", standard="RCS", product_detail="Chips (pellets) (PD0085)", product_codes=["PA100"])
            inquiry = Inquiry.objects.create(subject="PA100", customer_name="客户 甲", owner=user, requirements={
                "products": {"value": ["PA100"], "status": "confirmed"},
                "certification_and_documents": {"value": ["RCS 100"], "status": "confirmed"},
            })
            client = APIClient()
            client.force_authenticate(user=user)
            with override_settings(ALLOWED_HOSTS=["testserver"]), _document_root(root):
                response = client.get(f"/api/v1/inquiries/{inquiry.id}/export_documents/")
            self.assertEqual(response.status_code, 200)
            with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
                names = archive.namelist()
            self.assertEqual([name for name in names if name.endswith(".pdf")], [])

    def test_import_keeps_confirmed_requirements(self):
        from pathlib import Path

        from django.core.management import call_command

        inquiry = Inquiry.objects.create(subject="PA100 / PA201 准入与报价", customer_name="客户 甲")
        add_message(inquiry, "From: Contact 1\nTo: Example Sales Team\n\nPA100 24MT")
        inquiry.requirements["first_order_tons"] = {"value": "24", "status": "confirmed", "source_span": "人工确认"}
        inquiry.save(update_fields=["requirements"])
        call_command("import_materials", verbosity=0)
        inquiry.refresh_from_db()
        self.assertEqual(inquiry.requirements["first_order_tons"]["status"], "confirmed")
        self.assertEqual(inquiry.requirements["first_order_tons"]["value"], "24")

    def test_inquiry_reference_is_a_business_number(self):
        user = get_user_model().objects.create_user(username="reference-owner", password="test-password")
        first = Inquiry.objects.create(subject="PA100", customer_name="客户 甲", owner=user)
        second = Inquiry.objects.create(subject="PA100", customer_name="客户 甲", owner=user)
        self.assertRegex(first.reference, r"^INQ-\d{8}-001$")
        self.assertRegex(second.reference, r"^INQ-\d{8}-002$")
        self.assertEqual(first.reference.split("-")[0], "INQ")

    def test_quote_number_is_a_business_number(self):
        user = get_user_model().objects.create_user(username="quote-number-owner", password="test-password")
        inquiry = Inquiry.objects.create(subject="PA100", customer_name="客户 甲", owner=user)
        client = APIClient()
        client.force_authenticate(user=user)
        with override_settings(ALLOWED_HOSTS=["testserver"]):
            draft = client.post(f"/api/v1/inquiries/{inquiry.id}/quote/", {"product_code": "PA100", "monthly_tons": "150", "first_order_tons": "24", "year": 2027}, format="json")
        number = draft.data["quote_number"]
        self.assertRegex(number, r"^QT-\d{8}-\d{3}$")
        self.assertNotIn(str(inquiry.id)[:8].upper(), number)

    def test_certificate_expiry_is_exposed(self):
        from datetime import timedelta

        from django.utils import timezone

        from .evidence_rules import expiry_state, serialize_checks
        from .models import EvidenceCheck

        today = timezone.localdate()
        self.assertEqual(expiry_state(today + timedelta(days=30)), (30, True, False))
        self.assertEqual(expiry_state(today + timedelta(days=90))[1], True)
        self.assertEqual(expiry_state(today + timedelta(days=91))[1], False)
        expired = expiry_state(today - timedelta(days=5))
        self.assertEqual(expired, (-5, False, True))
        self.assertEqual(expiry_state(None), (None, False, False))

        inquiry = Inquiry.objects.create(subject="PA100", customer_name="客户 甲")
        check = EvidenceCheck.objects.create(inquiry=inquiry, requirement="GRS", status="已匹配", valid_to=today + timedelta(days=20))
        payload = serialize_checks([check])[0]
        self.assertEqual(payload["days_to_expiry"], 20)
        self.assertTrue(payload["expiring_soon"])
        self.assertFalse(payload["expired"])

    def test_pending_flags_only_keep_the_allowed_checklist(self):
        from .services import QUOTE_PENDING_FLAGS, filter_pending_flags

        self.assertEqual(
            filter_pending_flags(["账期", "自由填写的内容", "海运费"]),
            ["账期", "海运费"],
        )
        self.assertEqual(filter_pending_flags(["不存在的项"]), [])
        self.assertEqual(filter_pending_flags(None), [])
        self.assertEqual(len(QUOTE_PENDING_FLAGS), 7)

    def test_quote_rejects_unknown_pending_flags_and_keeps_note(self):
        user = get_user_model().objects.create_user(username="pending-flag-owner", password="test-password")
        inquiry = Inquiry.objects.create(subject="PA100", customer_name="客户 甲", owner=user)
        client = APIClient()
        client.force_authenticate(user=user)
        with override_settings(ALLOWED_HOSTS=["testserver"]):
            draft = client.post(
                f"/api/v1/inquiries/{inquiry.id}/quote/",
                {
                    "product_code": "PA100",
                    "monthly_tons": "150",
                    "first_order_tons": "24",
                    "year": 2027,
                    "pending_flags": ["账期", "客户指定的神秘折扣"],
                    "pending_note": "客户要求本月锁价",
                },
                format="json",
            )
            self.assertEqual(draft.status_code, 200)
            saved = client.post(
                f"/api/v1/inquiries/{inquiry.id}/save_quote/",
                {"quote_id": draft.data["id"], "pending_flags": ["关税", "随便写"]},
                format="json",
            )
        self.assertEqual(saved.status_code, 200)
        self.assertEqual(saved.data["pending_flags"], ["关税"])
        from .models import Quote

        quote = Quote.objects.get(pk=draft.data["id"])
        self.assertEqual(quote.pending_flags, ["关税"])
        self.assertEqual(quote.pending_note, "客户要求本月锁价")

    def test_check_decision_falls_back_to_default_conclusion(self):
        """Registering a status without typing the conclusion text must not fail."""
        from .models import EvidenceCheck

        user = get_user_model().objects.create_user(username="decision-maker", password="test-password")
        user.groups.add(Group.objects.create(name="manager"))
        inquiry = Inquiry.objects.create(subject="PA100", customer_name="客户 乙", owner=user)
        check = EvidenceCheck.objects.create(
            inquiry=inquiry,
            requirement="GRS",
            product_code="PA100",
            status="缺件",
            owner_role="认证负责人",
            next_step="补充证据",
        )
        client = APIClient()
        client.force_authenticate(user=user)
        response = client.post(
            f"/api/v1/inquiries/{inquiry.id}/check_decision/",
            {"check_id": str(check.id), "status": "缺件"},
            format="json",
        )
        self.assertEqual(response.status_code, 200)
        check.refresh_from_db()
        self.assertEqual(check.status, "缺件")
        self.assertEqual(check.source, "manual")
        self.assertTrue(check.conclusion)

