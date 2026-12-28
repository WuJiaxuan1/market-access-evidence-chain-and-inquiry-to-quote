"""Replay the end-to-end business scenario against the API."""
from django.core.management.base import BaseCommand


class Command(BaseCommand):
    help = "跑通客户 A 与复购订单两条真实业务路径，输出逐项检查结果"

    def handle(self, *args, **options):
        from core.scenario import run

        if not run():
            raise SystemExit("场景核对未通过")
