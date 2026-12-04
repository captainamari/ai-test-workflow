"""AI Test Workflow V2 核心不变量、xat 集成与跨业务域可迁移性回归测试。"""
from __future__ import annotations

import copy
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from xat import CaseRunState, RunResult

from core.kb import load_kb
from core.playbook import analyze_impact, load_playbooks, validate_playbooks
from core.preview import render_preview_markdown
from core.render import render_all
from core.runner import execute_workflow
from examples.inventory_demo.service import serve
import workflow as w


class WorkflowV2Tests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix=".gate-test-", dir=w.ROOT)
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.kb_dir = self.base / "knowledge"
        self.pb_dir = self.base / "playbooks"
        self.out_dir = self.base / "generated_tests"
        self.reports_dir = self.base / "reports"
        shutil.copytree(w.ROOT / "knowledge", self.kb_dir)
        shutil.copytree(w.ROOT / "playbooks", self.pb_dir)

    def edit_playbook(self, fn):
        path = self.pb_dir / "inventory_reserve.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        fn(data)
        path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    def test_unknown_or_deprecated_rule_reference_rejected(self):
        self.edit_playbook(lambda d: d["cases"][0].update(kb_refs=["R999"]))
        with self.assertRaisesRegex(ValueError, "不存在的规则"):
            validate_playbooks(load_kb(self.kb_dir), load_playbooks(self.pb_dir))

        # 废弃规则不允许仍被剧本引用
        r01 = self.kb_dir / "rules" / "R01-quantity-validation.md"
        r01.write_text(r01.read_text(encoding="utf-8").replace("status: active", "status: deprecated"), encoding="utf-8")
        self.edit_playbook(lambda d: d["cases"][0].update(kb_refs=["R02"]))
        with self.assertRaisesRegex(ValueError, "已废弃规则"):
            validate_playbooks(load_kb(self.kb_dir), load_playbooks(self.pb_dir))

    def test_uncovered_active_rule_detected(self):
        (self.kb_dir / "rules" / "R05-extra.md").write_text(
            "---\nid: R05\ntitle: 新增规则\nscope: inventory.reserve\nstatus: active\n---\n新增测试规则。\n",
            encoding="utf-8",
        )
        with self.assertRaisesRegex(ValueError, "未被任何剧本覆盖.*R05"):
            validate_playbooks(load_kb(self.kb_dir), load_playbooks(self.pb_dir))

    def test_per_case_capability_check_only_blocks_dependent_cases(self):
        # 仅把 count_reservations 设为不可用；不依赖它的用例应保持合法，依赖它的 ready 用例应报错
        caps_path = self.kb_dir / "capabilities.json"
        caps = json.loads(caps_path.read_text(encoding="utf-8"))
        caps["count_reservations"]["available"] = False
        caps_path.write_text(json.dumps(caps, ensure_ascii=False, indent=2), encoding="utf-8")

        with self.assertRaisesRegex(ValueError, "count_reservations"):
            validate_playbooks(load_kb(self.kb_dir), load_playbooks(self.pb_dir))

        # 若用例仅声明不依赖 count_reservations 的能力子集，其余用例标记 blocked，则校验通过
        def adjust(data):
            for idx, case in enumerate(data["cases"]):
                if idx == 0:
                    case["required_caps"] = ["create_item", "reserve_raw", "read_stock", "delete_item"]
                    case["steps"][0]["expect_state"] = [
                        {"cap": "read_stock", "args": {"sku": "$sku"}, "eq": 3}
                    ]
                else:
                    case.update(status="blocked", blocked_reason="等待 count_reservations 能力上线", setup=[], steps=[])
        self.edit_playbook(adjust)
        summary = validate_playbooks(load_kb(self.kb_dir), load_playbooks(self.pb_dir))
        self.assertEqual(summary["ready"], 1)
        self.assertEqual(len(summary["blocked"]), 10)

    def test_contract_validation_catches_typo_and_supports_omit_and_strict_false(self):
        self.edit_playbook(lambda d: d["cases"][0]["steps"][0]["req_patch"].update(bad_field=1))
        with self.assertRaisesRegex(ValueError, "契约校验失败"):
            validate_playbooks(load_kb(self.kb_dir), load_playbooks(self.pb_dir))

        # strict=False 允许负向未声明字段；$OMIT 允许负向移除必填字段
        def allow_negative(data):
            data["cases"][0]["steps"][0]["strict"] = False
            data["cases"][2]["steps"][0]["req_patch"]["quantity"] = "$OMIT"
        self.edit_playbook(allow_negative)
        validate_playbooks(load_kb(self.kb_dir), load_playbooks(self.pb_dir))

    def test_render_check_detects_manual_drift_without_local_hash_chain(self):
        kb = load_kb(self.kb_dir)
        suites = load_playbooks(self.pb_dir)
        validate_playbooks(kb, suites)
        files = render_all(suites, self.out_dir, check=False)
        render_all(suites, self.out_dir, check=True)

        # 私自手改生成的测试脚本必须被 render --check 拦下
        target = files[0]
        target.write_text(target.read_text(encoding="utf-8") + "\n# manual tamper\n", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "不一致"):
            render_all(suites, self.out_dir, check=True)

    def test_blocked_case_prevents_complete_delivery_via_xat(self):
        def block_one(data):
            data["cases"][0].update(status="blocked", blocked_reason="等待研发补充可测试性 API", setup=[], steps=[])
        self.edit_playbook(block_one)
        kb = load_kb(self.kb_dir)
        suites = load_playbooks(self.pb_dir)
        validate_playbooks(kb, suites)
        render_all(suites, self.out_dir, check=False)

        with serve("none") as url:
            old = os.environ.get("WORKFLOW_DEMO_URL")
            os.environ["WORKFLOW_DEMO_URL"] = url
            try:
                report = execute_workflow(
                    repo_root=w.ROOT,
                    kb=kb,
                    suites=suites,
                    generated_dir=self.out_dir,
                    reports_dir=self.reports_dir,
                    concurrent=2,
                    stream=io.StringIO(),
                )
            finally:
                if old is None:
                    os.environ.pop("WORKFLOW_DEMO_URL", None)
                else:
                    os.environ["WORKFLOW_DEMO_URL"] = old

        self.assertEqual(report["status"], "blocked")
        self.assertFalse(report["complete"])
        self.assertEqual(report["passed"], 10)
        self.assertEqual(len(report["blocked"]), 1)

    @unittest.skipUnless(shutil.which('git') is not None, 'Requires git CLI')
    def test_git_impact_detects_stale_playbooks_and_preview_marks_them(self):
        # 在临时独立 Git 仓库中模拟“修改 R03 规则” → impact 精准标出 C04 为 stale
        repo = self.base / "mini_repo"
        shutil.copytree(self.kb_dir, repo / "knowledge")
        shutil.copytree(self.pb_dir, repo / "playbooks")
        subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
        subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=repo, check=True)
        subprocess.run(["git", "config", "user.name", "Test"], cwd=repo, check=True)
        subprocess.run(["git", "add", "."], cwd=repo, check=True)
        subprocess.run(["git", "commit", "-q", "-m", "init"], cwd=repo, check=True)

        # 修改 R03 规则文件
        r03 = repo / "knowledge" / "rules" / "R03-idempotent-replay.md"
        r03.write_text(r03.read_text(encoding="utf-8") + "\n补充：幂等窗口 24 小时。\n", encoding="utf-8")

        kb = load_kb(repo / "knowledge")
        suites = load_playbooks(repo / "playbooks")
        impact = analyze_impact(repo, kb, suites)
        self.assertEqual(impact["changed_rule_ids"], ["R03"])
        self.assertEqual([item["id"] for item in impact["stale_playbooks"]], ["C04"])

        md = render_preview_markdown(kb, suites, impact=impact)
        self.assertIn("STALE", md)
        self.assertIn("PIT-001", md)
        self.assertIn("C11", md)

    def test_core_engine_migrates_to_unrelated_async_domain_without_code_changes(self):
        """证明 core/ 内核一行不改即可校验并编译完全无关的异步订单域（含 wait_until 与 OMIT）。"""
        other_kb = self.base / "orders_kb"
        (other_kb / "rules").mkdir(parents=True)
        (other_kb / "contracts").mkdir(parents=True)
        (other_kb / "rules" / "ORD01.md").write_text(
            "---\nid: ORD01\ntitle: 创建订单后异步落库可查\nscope: orders.create\nstatus: active\n---\n下单成功返回 201，异步落库后查询状态为 PAID。\n",
            encoding="utf-8",
        )
        (other_kb / "contracts" / "orders.json").write_text(
            json.dumps({"orders": {"create": {"method": "POST", "path": "/orders", "request": {"sku": "A-1", "qty": 1}}}}),
            encoding="utf-8",
        )
        (other_kb / "capabilities.json").write_text(
            json.dumps({
                "create_order": {"available": True, "kind": "action"},
                "query_order_status": {"available": True, "kind": "observe"},
            }),
            encoding="utf-8",
        )
        other_pb = self.base / "orders_pb"
        other_pb.mkdir()
        (other_pb / "orders.json").write_text(
            json.dumps({
                "module": "orders_async",
                "suite_class": "OrdersAsyncTests",
                "base_case_import": "from team_orders.api import OrderBaseCase",
                "base_case_class": "OrderBaseCase",
                "cases": [
                    {
                        "id": "ORD-C01",
                        "title": "下单后轮询等待状态收敛",
                        "kb_refs": ["ORD01"],
                        "required_caps": ["create_order", "query_order_status"],
                        "status": "ready",
                        "blocked_reason": "",
                        "setup": [],
                        "steps": [
                            {
                                "op": "create_order",
                                "contract": "orders.create",
                                "req_patch": {"qty": 2},
                                "save_as": "created",
                                "expect_resp": {"eq": {"code": "OK"}, "not_null": ["order_id"]},
                                "expect_state": [
                                    {
                                        "cap": "query_order_status",
                                        "args": {"order_id": "$created.order_id"},
                                        "eq": "PAID",
                                        "wait_timeout": 5.0,
                                        "wait_interval": 0.2,
                                    }
                                ],
                            }
                        ],
                    }
                ],
            }),
            encoding="utf-8",
        )
        kb = load_kb(other_kb)
        suites = load_playbooks(other_pb)
        validate_playbooks(kb, suites)
        out = self.base / "orders_out"
        rendered_files = render_all(suites, out, check=False)
        code = rendered_files[0].read_text(encoding="utf-8")
        self.assertIn("from xat import case_meta, wait_until", code)
        self.assertIn("class OrdersAsyncTests(OrderBaseCase):", code)
        self.assertIn("wait_until(lambda: self.call_cap('query_order_status'", code)

    def test_committed_repo_artifacts_pass_check_and_render_guard(self):
        kb = load_kb(w.ROOT / "knowledge")
        suites = load_playbooks(w.ROOT / "playbooks")
        summary = validate_playbooks(kb, suites)
        self.assertEqual(summary["total_cases"], 11)
        self.assertEqual(summary["ready"], 11)
        render_all(suites, w.ROOT / "generated_tests", check=True)


if __name__ == "__main__":
    unittest.main()
