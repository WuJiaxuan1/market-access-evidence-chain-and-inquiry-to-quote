from rest_framework import serializers

from .models import (
    Approval,
    CertificateScope,
    Contact,
    Customer,
    Evidence,
    EvidenceCheck,
    Inquiry,
    InquiryRevision,
    KnowledgeEntry,
    MarketSnapshot,
    Message,
    NegotiationEvent,
    Order,
    OrderLine,
    PriceTier,
    PriceVersion,
    Product,
    QualityIssue,
    Quote,
    QuoteLine,
    ResponseRecord,
    ReviewTask,
    Specification,
)


class ProductSerializer(serializers.ModelSerializer):
    class Meta:
        model = Product
        fields = ["code", "name", "family", "status", "description"]


class CertificateScopeSerializer(serializers.ModelSerializer):
    class Meta:
        model = CertificateScope
        fields = ["id", "row_type", "standard", "product_category", "product_detail", "material", "input_material", "output_material", "facility_number", "facility_name", "process", "restriction", "valid_to", "page", "note", "product_codes"]


class EvidenceSerializer(serializers.ModelSerializer):
    scopes = CertificateScopeSerializer(many=True, read_only=True)
    reviewed_by_name = serializers.CharField(source="reviewed_by.username", read_only=True, allow_null=True)
    days_to_expiry = serializers.SerializerMethodField()
    expiring_soon = serializers.SerializerMethodField()
    expired = serializers.SerializerMethodField()
    has_validity = serializers.SerializerMethodField()

    class Meta:
        model = Evidence
        fields = ["id", "title", "document_number", "kind", "product_codes", "site", "valid_from", "valid_to", "summary", "scope", "limitations", "issuer", "issued_at", "pages", "language", "revision", "reviewed", "reviewed_by_name", "reviewed_at", "review_conclusion", "days_to_expiry", "expiring_soon", "expired", "has_validity", "scopes"]

    def get_days_to_expiry(self, obj):
        from .evidence_rules import expiry_state

        return expiry_state(obj.valid_to)[0]

    def get_expiring_soon(self, obj):
        from .evidence_rules import expiry_state

        return expiry_state(obj.valid_to)[1]

    def get_expired(self, obj):
        from .evidence_rules import expiry_state

        return expiry_state(obj.valid_to)[2]

    def get_has_validity(self, obj):
        return obj.valid_to is not None


class SpecificationSerializer(serializers.ModelSerializer):
    product_code = serializers.CharField(source="product.code", read_only=True)

    class Meta:
        model = Specification
        fields = ["id", "product_code", "language", "item", "unit", "standard", "lower", "upper", "lower_inclusive", "upper_inclusive", "test_method", "page", "conflict", "conflict_note"]


class MessageSerializer(serializers.ModelSerializer):
    class Meta:
        model = Message
        fields = ["id", "sequence", "direction", "subject", "body", "quoted", "received_at", "source_date", "needs_reply", "due_at", "is_draft", "replied_at"]


class QuoteLineSerializer(serializers.ModelSerializer):
    class Meta:
        model = QuoteLine
        fields = ["product_code", "quantity_kg", "base_cny_kg", "base_high_cny_kg", "premium_low", "premium_high", "unit_cny_kg", "unit_usd_kg", "amount_cny", "amount_usd", "tier_from", "tier_to", "detail"]


class ApprovalSerializer(serializers.ModelSerializer):
    actor_name = serializers.CharField(source="actor.username", read_only=True, allow_null=True)

    class Meta:
        model = Approval
        fields = ["id", "decision", "actor_name", "reason", "created_at"]


class QuoteSerializer(serializers.ModelSerializer):
    approved_by_name = serializers.CharField(source="approved_by.username", read_only=True, allow_null=True)
    created_by_name = serializers.CharField(source="created_by.username", read_only=True, allow_null=True)
    lines = QuoteLineSerializer(many=True, read_only=True)
    approvals = ApprovalSerializer(many=True, read_only=True)
    result = serializers.SerializerMethodField()
    pending_flags = serializers.ListField(child=serializers.CharField(), required=False)

    class Meta:
        model = Quote
        fields = ["id", "revision", "status", "quote_number", "valid_until", "inputs", "result", "blockers", "pending_flags", "pending_note", "recheck_required", "recheck_reason", "return_reason", "created_by_name", "approved_by_name", "approved_at", "lines", "approvals", "created_at", "updated_at"]

    def get_result(self, obj):
        """Mark prices that are still a draft so nobody quotes them by mistake."""
        result = obj.result or {}
        if obj.status == "approved":
            return result
        if not any(result.get(key) for key in ("amount_cny", "amount_usd", "unit_cny_kg", "unit_usd_kg")):
            return result
        return {**result, "draft_basis": True}

    def validate_pending_flags(self, value):
        from .services import filter_pending_flags

        return filter_pending_flags(value)


class EvidenceCheckSerializer(serializers.ModelSerializer):
    decided_by_name = serializers.CharField(source="decided_by.username", read_only=True, allow_null=True)
    needs_human = serializers.SerializerMethodField()
    can_decide = serializers.SerializerMethodField()
    days_to_expiry = serializers.SerializerMethodField()
    expiring_soon = serializers.SerializerMethodField()
    expired = serializers.SerializerMethodField()

    class Meta:
        model = EvidenceCheck
        fields = ["id", "requirement", "product_code", "status", "needs_human", "can_decide", "match_level", "site", "valid_to", "days_to_expiry", "expiring_soon", "expired", "detail", "limitations", "reference", "owner_role", "next_step", "source", "conclusion", "decided_by_name", "decided_at", "checked_at"]

    def get_needs_human(self, obj):
        from .evidence_rules import needs_human

        return needs_human(obj)

    def get_can_decide(self, obj):
        from . import permissions as roles

        request = self.context.get("request")
        return roles.can_decide_check(request.user if request else None, obj)

    def get_days_to_expiry(self, obj):
        from .evidence_rules import expiry_state

        return expiry_state(obj.valid_to)[0]

    def get_expiring_soon(self, obj):
        from .evidence_rules import expiry_state

        return expiry_state(obj.valid_to)[1]

    def get_expired(self, obj):
        from .evidence_rules import expiry_state

        return expiry_state(obj.valid_to)[2]


class ReviewTaskSerializer(serializers.ModelSerializer):
    can_close = serializers.SerializerMethodField()

    class Meta:
        model = ReviewTask
        fields = ["id", "title", "owner_role", "status", "evidence", "due_at", "close_condition", "return_reason", "source", "can_close", "created_at", "updated_at"]

    def get_can_close(self, obj):
        from . import permissions as roles

        request = self.context.get("request")
        return roles.can_close_task(request.user if request else None, obj.inquiry, obj)


class InquiryRevisionSerializer(serializers.ModelSerializer):
    class Meta:
        model = InquiryRevision
        fields = ["id", "revision", "field", "action", "previous", "current", "source_span", "created_at"]


class ResponseRecordSerializer(serializers.ModelSerializer):
    created_by_name = serializers.CharField(source="created_by.username", read_only=True, allow_null=True)

    class Meta:
        model = ResponseRecord
        fields = ["id", "response_type", "actual_at", "subject", "note", "created_by_name"]


class NegotiationEventSerializer(serializers.ModelSerializer):
    class Meta:
        model = NegotiationEvent
        fields = ["id", "event_type", "product_code", "amount", "currency", "unit", "reason", "confirmed", "created_at"]


class InquirySerializer(serializers.ModelSerializer):
    messages = MessageSerializer(many=True, read_only=True)
    quotes = QuoteSerializer(many=True, read_only=True)
    checks = EvidenceCheckSerializer(many=True, read_only=True)
    tasks = ReviewTaskSerializer(many=True, read_only=True)
    revisions = InquiryRevisionSerializer(many=True, read_only=True)
    responses = ResponseRecordSerializer(many=True, read_only=True)
    negotiations = NegotiationEventSerializer(many=True, read_only=True)
    owner_name = serializers.CharField(source="owner.username", read_only=True, allow_null=True)
    customer_record = serializers.SerializerMethodField()
    claims = serializers.SerializerMethodField()

    class Meta:
        model = Inquiry
        fields = ["id", "reference", "customer_name", "customer", "customer_record", "subject", "status", "owner_name", "revision", "received_at", "due_at", "response_hours", "language", "requirements", "claims", "verification", "reply", "messages", "quotes", "checks", "tasks", "revisions", "responses", "negotiations", "created_at", "updated_at"]

    def get_claims(self, obj):
        from . import permissions as roles

        request = self.context.get("request")
        user = request.user if request else None
        return [{**item, "can_decide": roles.can_decide_claim(user, obj, item)} for item in (obj.claims or [])]

    def get_customer_record(self, obj):
        if not obj.customer_id:
            return None
        return {"id": obj.customer_id, "name": obj.customer.name, "industry": obj.customer.industry, "market": obj.customer.market}


class OrderLineSerializer(serializers.ModelSerializer):
    class Meta:
        model = OrderLine
        fields = ["product_code", "standard", "unit_price_cny_kg", "unit_price_usd_kg", "currency", "certification_requirements"]


class OrderSerializer(serializers.ModelSerializer):
    lines = OrderLineSerializer(many=True, read_only=True)

    class Meta:
        model = Order
        fields = ["number", "ordered_at", "market", "destination_port", "monthly_tons", "packaging", "trade_term", "payment_terms", "delivery_window", "salesperson", "lines"]


class ContactSerializer(serializers.ModelSerializer):
    class Meta:
        model = Contact
        fields = ["name", "role"]


class CustomerSerializer(serializers.ModelSerializer):
    orders = OrderSerializer(many=True, read_only=True)
    contacts = ContactSerializer(many=True, read_only=True)

    class Meta:
        model = Customer
        fields = ["id", "name", "industry", "market", "aliases", "orders", "contacts"]


class PriceTierSerializer(serializers.ModelSerializer):
    class Meta:
        model = PriceTier
        fields = ["id", "year", "product_code", "minimum_month_tons", "maximum_month_tons", "upper_inclusive", "price_cny_kg", "caution", "automatically_applicable", "source_row"]


class PriceVersionSerializer(serializers.ModelSerializer):
    confirmed_by_name = serializers.CharField(source="confirmed_by.username", read_only=True, allow_null=True)

    class Meta:
        model = PriceVersion
        fields = ["id", "year", "effective_from", "status", "confirmed_by_name", "confirmed_at", "note"]


class KnowledgeEntrySerializer(serializers.ModelSerializer):
    class Meta:
        model = KnowledgeEntry
        fields = ["id", "slug", "title", "category", "body", "owner_role", "status", "review_by", "source_refs", "product_codes", "version", "updated_at"]


class MarketSnapshotSerializer(serializers.ModelSerializer):
    entered_by_name = serializers.CharField(source="entered_by.username", read_only=True, allow_null=True)

    class Meta:
        model = MarketSnapshot
        fields = ["id", "key", "kind", "provider", "currency", "unit", "value", "published_at", "fetched_at", "valid_until", "scope", "includes", "status", "is_manual", "override_reason", "note", "source_ref", "entered_by_name"]


class QualityIssueSerializer(serializers.ModelSerializer):
    document_title = serializers.CharField(source="document.title", read_only=True, allow_null=True)

    class Meta:
        model = QualityIssue
        fields = ["id", "title", "severity", "affected_fields", "owner_role", "status", "conclusion", "basis", "document_title", "created_at"]
