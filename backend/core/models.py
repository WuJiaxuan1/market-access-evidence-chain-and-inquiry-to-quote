import uuid
from django.conf import settings
from django.db import models
from django.utils import timezone


class Product(models.Model):
    code = models.CharField(max_length=20, unique=True)
    name = models.CharField(max_length=120)
    family = models.CharField(max_length=60)
    status = models.CharField(max_length=30, default="active")
    description = models.TextField(blank=True)


class Site(models.Model):
    name = models.CharField(max_length=120, unique=True)
    address = models.CharField(max_length=300, blank=True)
    role = models.CharField(max_length=60, default="生产基地")
    source_ref = models.CharField(max_length=300, blank=True)


class Evidence(models.Model):
    title = models.CharField(max_length=240)
    document_number = models.CharField(max_length=100, blank=True)
    kind = models.CharField(max_length=60)
    product_codes = models.JSONField(default=list)
    site = models.CharField(max_length=120, blank=True)
    valid_from = models.DateField(null=True, blank=True)
    valid_to = models.DateField(null=True, blank=True)
    summary = models.TextField(blank=True)
    scope = models.TextField(blank=True)
    limitations = models.TextField(blank=True)
    issuer = models.CharField(max_length=160, blank=True)
    issued_at = models.DateField(null=True, blank=True)
    pages = models.CharField(max_length=20, blank=True)
    version_label = models.CharField(max_length=120, blank=True)
    language = models.CharField(max_length=12, default="zh")
    source_ref = models.CharField(max_length=300, blank=True)
    storage = models.CharField(max_length=20, default="source")
    fingerprint = models.CharField(max_length=64, unique=True, null=True, blank=True)
    revision = models.PositiveIntegerField(default=1)
    reviewed = models.BooleanField(default=False)
    reviewed_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="reviewed_evidence")
    reviewed_at = models.DateTimeField(null=True, blank=True)
    review_conclusion = models.TextField(blank=True)
    replaced_by = models.ForeignKey("self", null=True, blank=True, on_delete=models.SET_NULL, related_name="replaces")


class CertificateScope(models.Model):
    evidence = models.ForeignKey(Evidence, related_name="scopes", on_delete=models.CASCADE)
    row_type = models.CharField(max_length=20, default="product")
    product_codes = models.JSONField(default=list)
    standard = models.CharField(max_length=80)
    product_category = models.CharField(max_length=160, blank=True)
    product_detail = models.CharField(max_length=160, blank=True)
    material = models.CharField(max_length=200, blank=True)
    input_material = models.CharField(max_length=160, blank=True)
    output_material = models.CharField(max_length=160, blank=True)
    facility_number = models.CharField(max_length=80, blank=True)
    facility_name = models.CharField(max_length=200, blank=True)
    process = models.CharField(max_length=160, blank=True)
    restriction = models.CharField(max_length=200, blank=True)
    valid_to = models.DateField(null=True, blank=True)
    page = models.PositiveIntegerField(default=1)
    note = models.TextField(blank=True)


class Specification(models.Model):
    product = models.ForeignKey(Product, related_name="specifications", on_delete=models.CASCADE)
    evidence = models.ForeignKey(Evidence, null=True, blank=True, related_name="specifications", on_delete=models.SET_NULL)
    language = models.CharField(max_length=8)
    item = models.CharField(max_length=120)
    unit = models.CharField(max_length=40, blank=True)
    standard = models.CharField(max_length=120, blank=True)
    lower = models.DecimalField(max_digits=14, decimal_places=6, null=True, blank=True)
    upper = models.DecimalField(max_digits=14, decimal_places=6, null=True, blank=True)
    lower_inclusive = models.BooleanField(default=True)
    upper_inclusive = models.BooleanField(default=True)
    test_method = models.CharField(max_length=120, blank=True)
    page = models.PositiveIntegerField(default=1)
    conflict = models.BooleanField(default=False)
    conflict_note = models.TextField(blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["product", "language", "item", "evidence"], name="unique_specification_row")]


class KnowledgeEntry(models.Model):
    slug = models.SlugField(max_length=120, unique=True)
    title = models.CharField(max_length=200)
    category = models.CharField(max_length=40)
    body = models.TextField()
    owner_role = models.CharField(max_length=60, default="销售经理")
    status = models.CharField(max_length=20, default="draft")
    review_by = models.DateField(null=True, blank=True)
    source_refs = models.JSONField(default=list)
    product_codes = models.JSONField(default=list)
    version = models.PositiveIntegerField(default=1)
    reviewed_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="reviewed_knowledge")
    updated_at = models.DateTimeField(auto_now=True)


class QualityIssue(models.Model):
    document = models.ForeignKey(Evidence, null=True, blank=True, on_delete=models.SET_NULL)
    title = models.CharField(max_length=240)
    severity = models.CharField(max_length=20, default="warning")
    affected_fields = models.JSONField(default=list)
    owner_role = models.CharField(max_length=60, default="销售经理")
    basis = models.TextField(blank=True)
    status = models.CharField(max_length=20, default="open")
    conclusion = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)


class PriceTier(models.Model):
    year = models.PositiveSmallIntegerField(default=2027)
    product_code = models.CharField(max_length=20)
    minimum_month_tons = models.DecimalField(max_digits=12, decimal_places=3)
    maximum_month_tons = models.DecimalField(max_digits=12, decimal_places=3, null=True, blank=True)
    upper_inclusive = models.BooleanField(default=False)
    price_cny_kg = models.DecimalField(max_digits=12, decimal_places=4)
    source_ref = models.CharField(max_length=300, blank=True)
    source_row = models.PositiveIntegerField(null=True, blank=True)
    caution = models.CharField(max_length=240, blank=True)
    automatically_applicable = models.BooleanField(default=True)

    class Meta:
        ordering = ["year", "product_code", "minimum_month_tons", "source_row"]


class PriceVersion(models.Model):
    year = models.PositiveSmallIntegerField(unique=True)
    effective_from = models.DateField(null=True, blank=True)
    status = models.CharField(max_length=20, default="pending")
    confirmed_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="confirmed_price_versions")
    confirmed_at = models.DateTimeField(null=True, blank=True)
    note = models.TextField(blank=True)
    source_ref = models.CharField(max_length=300, blank=True)
    coverage = models.CharField(max_length=200, blank=True)
    usable = models.BooleanField(default=True)


class IndustryPremium(models.Model):
    industry = models.CharField(max_length=80, unique=True)
    low = models.DecimalField(max_digits=7, decimal_places=5)
    high = models.DecimalField(max_digits=7, decimal_places=5)
    source_row = models.PositiveIntegerField()
    source_ref = models.CharField(max_length=120, default="标准售价")


class Customer(models.Model):
    name = models.CharField(max_length=180, unique=True)
    industry = models.CharField(max_length=100, blank=True)
    market = models.CharField(max_length=100, blank=True)
    aliases = models.JSONField(default=list)
    source_ref = models.CharField(max_length=300, blank=True)


class Contact(models.Model):
    customer = models.ForeignKey(Customer, related_name="contacts", on_delete=models.CASCADE)
    name = models.CharField(max_length=120)
    role = models.CharField(max_length=120, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["customer", "name"], name="unique_customer_contact")]


class Order(models.Model):
    number = models.CharField(max_length=60, unique=True)
    customer = models.ForeignKey(Customer, related_name="orders", on_delete=models.PROTECT)
    ordered_at = models.DateField(null=True, blank=True)
    market = models.CharField(max_length=100, blank=True)
    destination_port = models.CharField(max_length=120, blank=True)
    monthly_tons = models.DecimalField(max_digits=12, decimal_places=3, null=True, blank=True)
    packaging = models.CharField(max_length=120, blank=True)
    trade_term = models.CharField(max_length=80, blank=True)
    payment_terms = models.CharField(max_length=80, blank=True)
    delivery_window = models.CharField(max_length=120, blank=True)
    salesperson = models.CharField(max_length=80, blank=True)
    source_ref = models.CharField(max_length=300, blank=True)


class OrderLine(models.Model):
    order = models.ForeignKey(Order, related_name="lines", on_delete=models.CASCADE)
    product_code = models.CharField(max_length=20)
    standard = models.CharField(max_length=120, blank=True)
    unit_price_cny_kg = models.DecimalField(max_digits=12, decimal_places=4, null=True, blank=True)
    unit_price_usd_kg = models.DecimalField(max_digits=14, decimal_places=6, null=True, blank=True)
    currency = models.CharField(max_length=8, default="CNY")
    certification_requirements = models.JSONField(default=list)


class Inquiry(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    reference = models.CharField(max_length=40, blank=True, db_index=True)
    customer_name = models.CharField(max_length=180, default="待确认客户")
    customer = models.ForeignKey(Customer, null=True, blank=True, on_delete=models.SET_NULL, related_name="inquiries")
    subject = models.CharField(max_length=300, blank=True)
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL)
    status = models.CharField(max_length=30, default="new")
    revision = models.PositiveIntegerField(default=1)
    received_at = models.DateTimeField(null=True, blank=True)
    due_at = models.DateTimeField(null=True, blank=True)
    response_hours = models.PositiveSmallIntegerField(default=6)
    language = models.CharField(max_length=10, default="zh")
    idempotency_key = models.CharField(max_length=64, blank=True, db_index=True)
    requirements = models.JSONField(default=dict)
    claims = models.JSONField(default=list)
    verification = models.JSONField(default=dict)
    reply = models.JSONField(default=dict)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def save(self, *args, **kwargs):
        if not self.reference:
            from .references import next_inquiry_reference

            self.reference = next_inquiry_reference(self.received_at or self.created_at)
            update_fields = kwargs.get("update_fields")
            if update_fields is not None and "reference" not in update_fields:
                kwargs["update_fields"] = list(update_fields) + ["reference"]
        return super().save(*args, **kwargs)


class Message(models.Model):
    inquiry = models.ForeignKey(Inquiry, related_name="messages", on_delete=models.CASCADE)
    sequence = models.PositiveIntegerField()
    direction = models.CharField(max_length=12, default="inbound")
    subject = models.CharField(max_length=300, blank=True)
    body = models.TextField()
    quoted = models.TextField(blank=True)
    received_at = models.DateTimeField(null=True, blank=True)
    fingerprint = models.CharField(max_length=64)
    source_ref = models.CharField(max_length=300, blank=True)
    source_date = models.CharField(max_length=40, blank=True)
    needs_reply = models.BooleanField(default=False)
    due_at = models.DateTimeField(null=True, blank=True)
    is_draft = models.BooleanField(default=False)
    replied_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["inquiry", "fingerprint"], name="unique_message_fingerprint"), models.UniqueConstraint(fields=["inquiry", "sequence"], name="unique_message_sequence")]


class InquiryRevision(models.Model):
    inquiry = models.ForeignKey(Inquiry, related_name="revisions", on_delete=models.CASCADE)
    revision = models.PositiveIntegerField()
    message = models.ForeignKey(Message, null=True, blank=True, on_delete=models.SET_NULL)
    field = models.CharField(max_length=80)
    action = models.CharField(max_length=20)
    previous = models.JSONField(null=True, blank=True)
    current = models.JSONField(null=True, blank=True)
    source_span = models.CharField(max_length=300, blank=True)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL)
    created_at = models.DateTimeField(auto_now_add=True)


class EvidenceCheck(models.Model):
    inquiry = models.ForeignKey(Inquiry, related_name="checks", on_delete=models.CASCADE)
    requirement = models.CharField(max_length=120)
    product_code = models.CharField(max_length=20, blank=True)
    status = models.CharField(max_length=20)
    match_level = models.CharField(max_length=20, blank=True)
    site = models.CharField(max_length=120, blank=True)
    valid_to = models.DateField(null=True, blank=True)
    detail = models.TextField(blank=True)
    limitations = models.TextField(blank=True)
    reference = models.CharField(max_length=200, blank=True)
    evidence = models.ForeignKey(Evidence, null=True, blank=True, on_delete=models.SET_NULL)
    owner_role = models.CharField(max_length=60, default="认证与质量")
    next_step = models.CharField(max_length=240, blank=True)
    source = models.CharField(max_length=20, default="system")
    stale = models.BooleanField(default=False)
    conclusion = models.TextField(blank=True)
    decided_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="decided_checks")
    decided_at = models.DateTimeField(null=True, blank=True)
    checked_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=["inquiry", "requirement", "product_code"], name="unique_inquiry_check")]


class ReviewTask(models.Model):
    inquiry = models.ForeignKey(Inquiry, related_name="tasks", on_delete=models.CASCADE)
    title = models.CharField(max_length=240)
    owner_role = models.CharField(max_length=80, default="销售")
    status = models.CharField(max_length=20, default="open")
    evidence = models.TextField(blank=True)
    due_at = models.DateField(null=True, blank=True)
    close_condition = models.CharField(max_length=240, blank=True)
    return_reason = models.TextField(blank=True)
    evidence_check = models.ForeignKey(EvidenceCheck, null=True, blank=True, on_delete=models.SET_NULL)
    source = models.CharField(max_length=20, default="check")
    detail = models.TextField(blank=True)
    link_key = models.CharField(max_length=160, blank=True)
    completed_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="completed_tasks")
    completed_at = models.DateTimeField(null=True, blank=True)
    position = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(default=timezone.now)
    updated_at = models.DateTimeField(auto_now=True)


class Quote(models.Model):
    inquiry = models.ForeignKey(Inquiry, related_name="quotes", on_delete=models.CASCADE)
    revision = models.PositiveIntegerField(default=1)
    status = models.CharField(max_length=20, default="draft")
    inputs = models.JSONField(default=dict)
    result = models.JSONField(default=dict)
    blockers = models.JSONField(default=list)
    pending_flags = models.JSONField(default=list)
    pending_note = models.TextField(blank=True)
    quote_number = models.CharField(max_length=60, blank=True)
    valid_until = models.DateField(null=True, blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="created_quotes")
    approved_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name="approved_quotes")
    approved_at = models.DateTimeField(null=True, blank=True)
    return_reason = models.TextField(blank=True)
    parent = models.ForeignKey("self", null=True, blank=True, on_delete=models.SET_NULL, related_name="revisions")
    recheck_required = models.BooleanField(default=False)
    recheck_reason = models.CharField(max_length=240, blank=True)
    created_at = models.DateTimeField(default=timezone.now)
    updated_at = models.DateTimeField(auto_now=True)


class QuoteLine(models.Model):
    quote = models.ForeignKey(Quote, related_name="lines", on_delete=models.CASCADE)
    product_code = models.CharField(max_length=20)
    quantity_kg = models.DecimalField(max_digits=14, decimal_places=3)
    base_cny_kg = models.DecimalField(max_digits=14, decimal_places=4)
    base_high_cny_kg = models.DecimalField(max_digits=14, decimal_places=4, null=True, blank=True)
    premium_low = models.DecimalField(max_digits=7, decimal_places=5)
    premium_high = models.DecimalField(max_digits=7, decimal_places=5)
    unit_cny_kg = models.DecimalField(max_digits=14, decimal_places=4, null=True, blank=True)
    unit_usd_kg = models.DecimalField(max_digits=14, decimal_places=6, null=True, blank=True)
    amount_cny = models.DecimalField(max_digits=16, decimal_places=2, null=True, blank=True)
    amount_usd = models.DecimalField(max_digits=16, decimal_places=2, null=True, blank=True)
    tier_from = models.DecimalField(max_digits=12, decimal_places=3, null=True, blank=True)
    tier_to = models.DecimalField(max_digits=12, decimal_places=3, null=True, blank=True)
    detail = models.JSONField(default=dict)


class Approval(models.Model):
    quote = models.ForeignKey(Quote, related_name="approvals", on_delete=models.CASCADE)
    decision = models.CharField(max_length=20)
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL)
    reason = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)


class ResponseRecord(models.Model):
    inquiry = models.ForeignKey(Inquiry, related_name="responses", on_delete=models.CASCADE)
    response_type = models.CharField(max_length=40)
    quote = models.ForeignKey(Quote, null=True, blank=True, on_delete=models.SET_NULL)
    message = models.ForeignKey(Message, null=True, blank=True, related_name="responses", on_delete=models.SET_NULL)
    actual_at = models.DateTimeField()
    subject = models.CharField(max_length=300, blank=True)
    note = models.TextField(blank=True)
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL)


class NegotiationEvent(models.Model):
    inquiry = models.ForeignKey(Inquiry, null=True, blank=True, related_name="negotiations", on_delete=models.CASCADE)
    order = models.ForeignKey(Order, null=True, blank=True, related_name="negotiations", on_delete=models.SET_NULL)
    customer = models.ForeignKey(Customer, null=True, blank=True, related_name="negotiations", on_delete=models.SET_NULL)
    message = models.ForeignKey(Message, null=True, blank=True, on_delete=models.SET_NULL)
    event_type = models.CharField(max_length=20)
    product_code = models.CharField(max_length=20, blank=True)
    amount = models.DecimalField(max_digits=14, decimal_places=4, null=True, blank=True)
    currency = models.CharField(max_length=8, default="CNY")
    unit = models.CharField(max_length=20, default="kg")
    reason = models.TextField(blank=True)
    confirmed = models.BooleanField(default=False)
    confirmed_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL)
    created_at = models.DateTimeField(auto_now_add=True)


class MarketSnapshot(models.Model):
    key = models.CharField(max_length=160, unique=True)
    kind = models.CharField(max_length=30)
    provider = models.CharField(max_length=120)
    currency = models.CharField(max_length=8, default="CNY")
    unit = models.CharField(max_length=40)
    value = models.DecimalField(max_digits=18, decimal_places=6, null=True, blank=True)
    published_at = models.DateTimeField(null=True, blank=True)
    fetched_at = models.DateTimeField(auto_now_add=True)
    valid_until = models.DateTimeField(null=True, blank=True)
    scope = models.JSONField(default=dict)
    includes = models.JSONField(default=list)
    status = models.CharField(max_length=20, default="active")
    is_manual = models.BooleanField(default=False)
    override_reason = models.TextField(blank=True)
    note = models.TextField(blank=True)
    source_ref = models.CharField(max_length=300, blank=True)
    entered_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL)


class AuditEvent(models.Model):
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL)
    inquiry = models.ForeignKey(Inquiry, null=True, blank=True, on_delete=models.CASCADE)
    action = models.CharField(max_length=80)
    detail = models.JSONField(default=dict)
    created_at = models.DateTimeField(auto_now_add=True)
