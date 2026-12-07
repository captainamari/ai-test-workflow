"""AI Test Workflow V2 核心不变量、xat 0.8.0 (pytest) 直接执行 + 交付门禁与跨业务域可迁移性回归测试。"""
from __future__ import annotations

import contextlib
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from xat import CaseRunState, RunRequest, RunResult, run as xat_run

from core.gate import evaluate_gate
from core.kb import load_kb
from core.playbook import analyze_impact, load_playbooks, validate_playbooks
from core.preview import render_preview_markdown
from core.render import render_all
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

    def _run_xat_direct(self, *, out_json: Path, workers=None, marker=None):
        sink = io.StringIO()
        with contextlib.redirect_stdout(sink), contextlib.redirect_stderr(sink):
            return xat_run(
                RunRequest(
                    paths=[self.out_dir],
                    workers=workers,
                    marker=marker,
                    http_log="off",
                    json_report=out_json,
                    extra_args=["-o", f"pythonpath={w.ROOT.resolve()}", "-q"],
                )
            )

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
        caps_path = self.kb_dir / "capabilities.json"
        caps = json.loads(caps_path.read_text(encoding="utf-8"))
        caps["count_reservations"]["available"] = False
        caps_path.write_text(json.dumps(caps, ensure_ascii=False, indent=2), encoding="utf-8")

        with self.assertRaisesRegex(ValueError, "count_reservations"):
            validate_playbooks(load_kb(self.kb_dir), load_playbooks(self.pb_dir))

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

    def test_contract_validation_catches_typo_and_strict_type_mismatch(self):
        # 1) 字段拼写错误被 strict=True 拦截
        self.edit_playbook(lambda d: d["cases"][0]["steps"][0]["req_patch"].update(bad_field=1))
        with self.assertRaisesRegex(ValueError, "契约校验失败"):
            validate_playbooks(load_kb(self.kb_dir), load_playbooks(self.pb_dir))

        # 2) xat 0.8.0 strict=True 拦截标量类型不匹配（例如 int 字段传入字符串）
        shutil.copyfile(w.ROOT / "playbooks" / "inventory_reserve.json", self.pb_dir / "inventory_reserve.json")
        self.edit_playbook(lambda d: d["cases"][0]["steps"][0]["req_patch"].update(quantity="2"))
        with self.assertRaisesRegex(ValueError, "契约校验失败.*类型不匹配"):
            validate_playbooks(load_kb(self.kb_dir), load_playbooks(self.pb_dir))

        # 3) strict=False 允许负向非法类型；$OMIT 允许负向移除必填字段；$var 占位符允许赋给数值字段
        def allow_negative_and_var(data):
            data["cases"][0]["steps"][0]["strict"] = False
            data["cases"][1]["steps"][0]["req_patch"]["quantity"] = "$dynamic_qty"
            data["cases"][2]["steps"][0]["req_patch"]["quantity"] = "$OMIT"
        self.edit_playbook(allow_negative_and_var)
        validate_playbooks(load_kb(self.kb_dir), load_playbooks(self.pb_dir))

    def test_render_check_detects_manual_drift_without_local_hash_chain(self):
        kb = load_kb(self.kb_dir)
        suites = load_playbooks(self.pb_dir)
        validate_playbooks(kb, suites)
        files = render_all(suites, self.out_dir, check=False)
        render_all(suites, self.out_dir, check=True)

        target = files[0]
        target.write_text(target.read_text(encoding="utf-8") + "\n# manual tamper\n", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "不一致"):
            render_all(suites, self.out_dir, check=True)

    def test_direct_xat_execution_with_gate_enforces_blocked_and_subset_rules(self):
        def block_one(data):
            data["cases"][0].update(status="blocked", blocked_reason="等待研发补充可测试性 API", setup=[], steps=[])
        self.edit_playbook(block_one)
        kb = load_kb(self.kb_dir)
        suites = load_playbooks(self.pb_dir)
        validate_playbooks(kb, suites)
        render_all(suites, self.out_dir, check=False)

        full_xat_json = self.reports_dir / "full-xat.json"
        smoke_xat_json = self.reports_dir / "smoke-xat.json"

        with serve("none") as url:
            old = os.environ.get("WORKFLOW_DEMO_URL")
            os.environ["WORKFLOW_DEMO_URL"] = url
            try:
                # 1) 直接由 xat 并发执行（零 workflow.py 封装层）
                self._run_xat_direct(out_json=full_xat_json, workers=2)
                # 2) 直接用 xat 布尔 marker 过滤执行子集（pytestmark + @case_meta 联合标签）
                self._run_xat_direct(out_json=smoke_xat_json, marker="inventory and smoke")
            finally:
                if old is None:
                    os.environ.pop("WORKFLOW_DEMO_URL", None)
                else:
                    os.environ["WORKFLOW_DEMO_URL"] = old

        # A) 全量门禁：ready 全部通过，但因存在 blocked 剧本，门禁判定为 blocked 且 complete=False
        full_gate = evaluate_gate(
            repo_root=w.ROOT,
            kb=kb,
            suites=suites,
            generated_dir=self.out_dir,
            xat_report_path=full_xat_json,
        )
        self.assertEqual(full_gate["schema_version"], 3)
        self.assertEqual(full_gate["mode"], "full")
        self.assertEqual(full_gate["status"], "blocked")
        self.assertFalse(full_gate["complete"])
        self.assertEqual(full_gate["passed"], 10)
        self.assertEqual(full_gate["xat_counts"]["passed"], 10)
        self.assertEqual(full_gate["xat_counts"]["assert_error"], 0)
        self.assertEqual(len(full_gate["blocked"]), 1)
        self.assertEqual(full_gate["missing_ready_ids"], [])

        # B) 拿子集报告过全量门禁必须失败（防止漏跑 ready 用例蒙混过关）
        misused_full = evaluate_gate(
            repo_root=w.ROOT,
            kb=kb,
            suites=suites,
            generated_dir=self.out_dir,
            xat_report_path=smoke_xat_json,
            filtered=False,
        )
        self.assertEqual(misused_full["status"], "failed")
        self.assertFalse(misused_full["complete"])
        self.assertEqual(len(misused_full["missing_ready_ids"]), 9)

        # C) 显式声明 filtered=True：子集本身通过，但明确保持 complete=False
        filtered_gate = evaluate_gate(
            repo_root=w.ROOT,
            kb=kb,
            suites=suites,
            generated_dir=self.out_dir,
            xat_report_path=smoke_xat_json,
            filtered=True,
        )
        self.assertEqual(filtered_gate["mode"], "filtered")
        self.assertEqual(filtered_gate["status"], "passed")
        self.assertFalse(filtered_gate["complete"])
        self.assertEqual(filtered_gate["passed"], 1)

        # 验证 C01 被 blocked 后，inventory and smoke 精确命中 C04
        xat_filtered = RunResult.from_dict(json.loads(smoke_xat_json.read_text(encoding="utf-8")))
        self.assertEqual(xat_filtered.counts["total"], 1)
        self.assertEqual(xat_filtered.cases[0].meta["playbook_id"], "C04")
        self.assertEqual(xat_filtered.cases[0].state, CaseRunState.SUCCESS)

        # D) 通过 CLI `workflow.py gate` 验证返回码与 --output 写入（blocked 返回 1，--filtered 返回 0）
        gate_out = self.reports_dir / "cli-gate.json"
        sink = io.StringIO()
        with contextlib.redirect_stdout(sink):
            rc_blocked = w.main([
                "--kb-dir", str(self.kb_dir),
                "--playbooks-dir", str(self.pb_dir),
                "--out-dir", str(self.out_dir),
                "gate", str(full_xat_json),
                "--output", str(gate_out),
            ])
            rc_filtered = w.main([
                "--kb-dir", str(self.kb_dir),
                "--playbooks-dir", str(self.pb_dir),
                "--out-dir", str(self.out_dir),
                "gate", str(smoke_xat_json), "--filtered",
            ])
        self.assertEqual(rc_blocked, 1)
        self.assertEqual(rc_filtered, 0)
        self.assertTrue(gate_out.is_file())
        self.assertEqual(json.loads(gate_out.read_text(encoding="utf-8"))["status"], "blocked")

    def test_gate_rejects_drifted_generated_script(self):
        kb = load_kb(self.kb_dir)
        suites = load_playbooks(self.pb_dir)
        validate_playbooks(kb, suites)
        files = render_all(suites, self.out_dir, check=False)

        xat_json = self.reports_dir / "drift-xat.json"
        with serve("none") as url:
            old = os.environ.get("WORKFLOW_DEMO_URL")
            os.environ["WORKFLOW_DEMO_URL"] = url
            try:
                self._run_xat_direct(out_json=xat_json, workers=2)
            finally:
                if old is None:
                    os.environ.pop("WORKFLOW_DEMO_URL", None)
                else:
                    os.environ["WORKFLOW_DEMO_URL"] = old

        # 基线无漂移时应完整通过
        ok_gate = evaluate_gate(
            repo_root=w.ROOT,
            kb=kb,
            suites=suites,
            generated_dir=self.out_dir,
            xat_report_path=xat_json,
        )
        self.assertEqual(ok_gate["status"], "passed")
        self.assertTrue(ok_gate["complete"])
        self.assertEqual(ok_gate["reasons"], [])

        # 手改生成脚本后，gate 必须直接拦截漂移
        files[0].write_text(files[0].read_text(encoding="utf-8") + "\n# manual edit\n", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "不一致"):
            evaluate_gate(
                repo_root=w.ROOT,
                kb=kb,
                suites=suites,
                generated_dir=self.out_dir,
                xat_report_path=xat_json,
            )

    @unittest.skipUnless(shutil.which("git") is not None, "Requires git CLI")
    def test_git_impact_detects_stale_playbooks_and_preview_marks_them(self):
        repo = self.base / "mini_repo"
        shutil.copytree(self.kb_dir, repo / "knowledge")
        shutil.copytree(self.pb_dir, repo / "playbooks")
        subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
        subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=repo, check=True)
        subprocess.run(["git", "config", "user.name", "Test"], cwd=repo, check=True)
        subprocess.run(["git", "add", "."], cwd=repo, check=True)
        subprocess.run(["git", "commit", "-q", "-m", "init"], cwd=repo, check=True)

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

    def test_core_engine_migrates_to_unrelated_async_domain_with_conftest_fixture(self):
        """证明 core/ 内核一行不改即可校验并编译无关的异步订单域（含 conftest api_fixture、wait_until 与 OMIT）。"""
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
                "api_fixture": "order_api",
                "default_tags": ["orders"],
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
        self.assertIn("pytestmark = case_meta(tags=('orders',))", code)
        self.assertIn("def test_ORD_C01(order_api):", code)
        self.assertIn("wait_until(lambda: order_api.call_cap('query_order_status'", code)

    def test_committed_repo_artifacts_pass_check_and_render_guard(self):
        kb = load_kb(w.ROOT / "knowledge")
        suites = load_playbooks(w.ROOT / "playbooks")
        summary = validate_playbooks(kb, suites)
        self.assertEqual(summary["total_cases"], 11)
        self.assertEqual(summary["ready"], 11)
        render_all(suites, w.ROOT / "generated_tests", check=True)


if __name__ == "__main__":
    unittest.main()
