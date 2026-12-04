"""基于 xat.BaseCase 与 xat.JsonTemplateProvider 封装的团队可测试性 API 骨架样例。

新团队迁移时，只需照此模式编写自己的业务 BaseCase 子类（复用 xat 并发/日志/脱敏/报告能力），
将底层 C++/Go/Java/HTTP 接口封装为 cap_* Python 可测试性能力即可，无需修改 core/ 内核。
"""
from __future__ import annotations

import os
from pathlib import Path
from urllib.parse import urlencode
import uuid

from xat import BaseCase, JsonTemplateProvider, request

ROOT = Path(__file__).resolve().parents[2]
CONTRACTS = JsonTemplateProvider.from_directory(ROOT / "knowledge" / "contracts")


class InventoryCase(BaseCase):
    """库存示例业务基类：为生成后的测试脚本提供统一的 call_cap / scoped_id / 契约校验入口。"""

    def setup(self, context):
        base_url = context.get_global("WORKFLOW_DEMO_URL", "").rstrip("/")
        if not base_url:
            raise RuntimeError("请通过环境变量 WORKFLOW_DEMO_URL 指定目标服务地址，或运行 python workflow.py demo")
        context["base_url"] = base_url
        context["namespace"] = uuid.uuid4().hex
        # 演示敏感请求头会自动被 xat --redact-http 与失败报告脱敏。
        context["headers"] = {"Authorization": "Bearer demo-test-token"}

    def scoped_id(self, key: str) -> str:
        return f"{self.context['namespace']}:{key}"

    def validate_contract_response(self, contract: str, body):
        mod, api = contract.split(".", 1)
        CONTRACTS.validate_response(mod, api, body)

    def call_cap(self, name: str, **kwargs):
        handler = getattr(self, f"cap_{name}", None)
        if handler is None:
            raise AttributeError(f"业务基类 {type(self).__name__} 未实现可测试性能力：cap_{name}")
        return handler(**kwargs)

    # --- 以下 5 个方法对应 knowledge/capabilities.json 中声明的 Python 可测试性 API ---

    def cap_create_item(self, *, stock: int) -> str:
        resp = request(
            "POST",
            f"{self.context['base_url']}/items",
            json={"stock": stock},
            headers=self.context["headers"],
            proxies={"http": None, "https": None},
        )
        self.assertEqual(resp.status_code, 200, resp.text)
        return resp.json()["sku"]

    def cap_delete_item(self, *, sku: str) -> None:
        resp = request(
            "DELETE",
            f"{self.context['base_url']}/items/{sku}",
            headers=self.context["headers"],
            proxies={"http": None, "https": None},
        )
        self.assertEqual(resp.status_code, 200, resp.text)

    def cap_read_stock(self, *, sku: str) -> int:
        resp = request(
            "GET",
            f"{self.context['base_url']}/items/{sku}",
            headers=self.context["headers"],
            proxies={"http": None, "https": None},
        )
        self.assertEqual(resp.status_code, 200, resp.text)
        return resp.json()["stock"]

    def cap_count_reservations(self, *, sku: str) -> int:
        query = urlencode({"sku": sku})
        resp = request(
            "GET",
            f"{self.context['base_url']}/reservations?{query}",
            headers=self.context["headers"],
            proxies={"http": None, "https": None},
        )
        self.assertEqual(resp.status_code, 200, resp.text)
        return resp.json()["count"]

    def cap_reserve_raw(self, *, contract: str = "inventory.reserve", req_patch=None, strict: bool = True):
        mod, api = contract.split(".", 1)
        spec = CONTRACTS.get_spec(mod, api)
        payload = CONTRACTS.build_request(mod, api, req_patch, strict=strict)
        resp = request(
            spec["method"],
            f"{self.context['base_url']}{spec['path']}",
            json=payload,
            headers=self.context["headers"],
            proxies={"http": None, "https": None},
        )
        self.assertEqual(resp.status_code, 200, resp.text)
        return resp.json()
