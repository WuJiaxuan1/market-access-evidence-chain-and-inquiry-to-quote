import secrets
from pathlib import Path
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Group
from django.core.management.base import BaseCommand

class Command(BaseCommand):
    help = "创建本机销售与经理账号"
    def handle(self, *args, **options):
        User = get_user_model()
        accounts = []
        credential_file = Path(__file__).resolve().parents[4] / ".work" / "local-access.txt"
        existing = {}
        if credential_file.exists():
            parts = credential_file.read_text(encoding="utf-8").split()
            existing = dict(zip(parts[0::2], parts[1::2]))
        for username, superuser, group_name in [("local-sales", False, "sales"), ("local-manager", False, "manager")]:
            password = existing.get(username) or secrets.token_urlsafe(24)
            user, _ = User.objects.get_or_create(username=username, defaults={"is_staff": superuser, "is_superuser": superuser, "is_active": True})
            user.is_staff = superuser
            user.is_superuser = superuser
            user.is_active = True
            user.set_password(password)
            user.save()
            group, _ = Group.objects.get_or_create(name=group_name)
            user.groups.add(group)
            if username == "local-manager":
                user.user_permissions.add(*__import__("django.contrib.auth.models", fromlist=["Permission"]).Permission.objects.filter(codename__in=["add_quote", "change_quote", "view_quote", "add_approval", "change_approval"]))
            accounts.append((username, password))
        credential_file.parent.mkdir(parents=True, exist_ok=True)
        credential_file.write_text("\n".join(username + "\n" + password for username, password in accounts) + "\n", encoding="utf-8")
        self.stdout.write("本机销售与经理账号已创建，登录信息保存在 .work/local-access.txt。")
