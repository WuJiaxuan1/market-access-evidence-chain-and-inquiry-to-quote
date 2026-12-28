"""Role helpers. Every check is enforced on the server; the interface only hides what a role cannot do."""

MANAGER = ("manager", "主管", "经理")
CERTIFICATION = ("certification", "认证")
QUALITY = ("quality", "质量")
PLANNING = ("planning", "生产计划")
ADMIN = ("admin", "管理员")


def _groups(user):
    if not user or not user.is_authenticated:
        return set()
    return set(user.groups.values_list("name", flat=True))


def is_manager(user):
    return bool(user and user.is_authenticated and (user.is_superuser or _groups(user) & set(MANAGER)))


def is_admin(user):
    return bool(user and user.is_authenticated and (user.is_superuser or _groups(user) & set(ADMIN) or is_manager(user)))


def is_certification(user):
    return bool(user and user.is_authenticated and (is_manager(user) or _groups(user) & set(CERTIFICATION)))


def is_quality(user):
    return bool(user and user.is_authenticated and (is_manager(user) or _groups(user) & set(QUALITY)))


def is_planning(user):
    return bool(user and user.is_authenticated and (is_manager(user) or _groups(user) & set(PLANNING)))


def can_edit_inquiry(user, inquiry):
    if not user or not user.is_authenticated:
        return False
    return is_manager(user) or inquiry.owner_id == user.id


def can_approve_quote(user, quote):
    if not is_manager(user):
        return False
    return quote.inquiry.owner_id != user.id or user.is_superuser


def can_review_evidence(user):
    return is_manager(user) or is_certification(user) or is_quality(user)


def _role_matches(user, role):
    """Role names are written for people (认证负责人, 质量负责人, 生产计划与业务经理); match on the keyword."""
    role = role or ""
    if "认证" in role and "质量" in role:
        return is_certification(user) or is_quality(user)
    if "认证" in role:
        return is_certification(user)
    if "质量" in role:
        return is_quality(user)
    if "生产" in role:
        return is_planning(user)
    return False


def can_decide_check(user, check):
    return is_manager(user) or _role_matches(user, check.owner_role)


def can_decide_claim(user, inquiry, claim):
    if is_manager(user):
        return True
    role = claim.get("owner_role", "")
    if "销售" in role:
        return can_edit_inquiry(user, inquiry)
    return _role_matches(user, role)


def can_close_task(user, inquiry, task):
    if is_manager(user):
        return True
    role = task.owner_role or ""
    if "销售" in role:
        return can_edit_inquiry(user, inquiry)
    return _role_matches(user, role)
