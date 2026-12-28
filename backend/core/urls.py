from django.urls import include, path
from rest_framework.routers import DefaultRouter
from .views import (
    CustomerViewSet,
    EvidenceViewSet,
    InquiryViewSet,
    KnowledgeViewSet,
    MarketSnapshotViewSet,
    PriceViewSet,
    ProductViewSet,
    QualityIssueViewSet,
    ai_check,
    ai_status,
    company,
    dashboard,
    logout_view,
    session_view,
)

router = DefaultRouter()
router.register("inquiries", InquiryViewSet)
router.register("products", ProductViewSet)
router.register("evidence", EvidenceViewSet)
router.register("customers", CustomerViewSet)
router.register("knowledge", KnowledgeViewSet)
router.register("market", MarketSnapshotViewSet)
router.register("prices", PriceViewSet)
router.register("issues", QualityIssueViewSet)
urlpatterns = [
    path("session/", session_view),
    path("logout/", logout_view),
    path("company/", company),
    path("dashboard/", dashboard),
    path("ai/status/", ai_status),
    path("ai/check/", ai_check),
    path("", include(router.urls)),
]
