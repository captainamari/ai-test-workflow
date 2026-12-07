"""基于 xat 0.8.0（pytest + xat_client + JsonTemplateProvider）封装的团队可测试性 API 样例。

新团队迁移时，只需照此模式编写普通 Python 业务 API 类（或在 conftest.py 中声明 pytest fixture），
复用 xat 内置的 xat_client / cleanup / wait_until / 五态归因与原样 HTTP 抓包能力，无需修改 core/ 内核。
"""
from __future__ import annotations

import os
from pathlib import Path
from typing import Any
from urllib.parse import urlencode
import uuid

from xat import HttpClient, JsonTemplateProvider

ROOT = Path(__file__).resolve().parents[2]
CONTRACTS = JsonTemplateProvider.from_directory(ROOT / "knowledge" / "contracts")
LOOPBACK_NO_PROXY = {"http": None, "https": None}


class InventoryAPI:
    """库存示例可测试性 API：接收 xat_client fixture，提供统一的 call_cap / scoped_id / 契约校验入口。"""

    def __init__(self, client: HttpClient, *, base_url: str | None = None) -> None:
        resolved = (base_url if base_url is not None else os.environ.get("WORKFLOW_DEMO_URL", "")).rstrip("/")
        if not resolved:
            raise RuntimeError("请通过环境变量 WORKFLOW_DEMO_URL 指定目标服务地址，或运行 python workflow.py demo")
        self.client = client
        self.base_url = resolved
        self.namespace = uuid.uuid4().hex
        self.headers = {"Authorization": "Bearer demo-test-token"}

    def scoped_id(self, key: str) -> str:
        return f"{self.namespace}:{key}"

    def validate_contract_response(self, contract: str, body: Any) -> None:
        mod, api = contract.split(".", 1)
        CONTRACTS.validate_response(mod, api, body)

    def call_cap(self, name: str, **kwargs: Any) -> Any:
        handler = getattr(self, f"cap_{name}", None)
        if handler is None:
            raise AttributeError(f"业务 API {type(self).__name__} 未实现可测试性能力：cap_{name}")
        return handler(**kwargs)

    # --- 以下 5 个方法对应 knowledge/capabilities.json 中声明的 Python 可测试性 API ---

    def cap_create_item(self, *, stock: int) -> str:
        resp = self.client.post(
            f"{self.base_url}/items",
            json={"stock": stock},
            headers=self.headers,
            proxies=LOOPBACK_NO_PROXY,
        )
        assert resp.status_code == 200, resp.text
        return resp.json()["sku"]

    def cap_delete_item(self, *, sku: str) -> None:
        resp = self.client.delete(
            f"{self.base_url}/items/{sku}",
            headers=self.headers,
            proxies=LOOPBACK_NO_PROXY,
        )
        assert resp.status_code == 200, resp.text

    def cap_read_stock(self, *, sku: str) -> int:
        resp = self.client.get(
            f"{self.base_url}/items/{sku}",
            headers=self.headers,
            proxies=LOOPBACK_NO_PROXY,
        )
        assert resp.status_code == 200, resp.text
        return resp.json()["stock"]

    def cap_count_reservations(self, *, sku: str) -> int:
        query = urlencode({"sku": sku})
        resp = self.client.get(
            f"{self.base_url}/reservations?{query}",
            headers=self.headers,
            proxies=LOOPBACK_NO_PROXY,
        )
        assert resp.status_code == 200, resp.text
        return resp.json()["count"]

    def cap_reserve_raw(
        self,
        *,
        contract: str = "inventory.reserve",
        req_patch: dict[str, Any] | None = None,
        strict: bool = True,
    ) -> dict[str, Any]:
        mod, api = contract.split(".", 1)
        spec = CONTRACTS.get_spec(mod, api)
        payload = CONTRACTS.build_request(mod, api, req_patch, strict=strict)
        resp = self.client.request(
            spec["method"],
            f"{self.base_url}{spec['path']}",
            json=payload,
            headers=self.headers,
            proxies=LOOPBACK_NO_PROXY,
        )
        assert resp.status_code == 200, resp.text
        return resp.json()
