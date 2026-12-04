"""将结构化测试剧本渲染为人类友好的 Markdown 评审表，降低 PR 评审门槛。"""
from __future__ import annotations

import json
from typing import Any

from core.kb import KnowledgeBase
from core.playbook import PlaybookSuite


def _fmt_args(data: dict[str, Any] | None) -> str:
    if not data:
        return "—"
    return "`" + json.dumps(data, ensure_ascii=False, separators=(",", ":")) + "`"


def render_preview_markdown(kb: KnowledgeBase, suites: list[PlaybookSuite], *, impact: dict[str, Any] | None = None) -> str:
    lines: list[str] = ["# 测试剧本评审视图", ""]
    stale_ids = {item["id"] for item in (impact or {}).get("stale_playbooks", [])}

    total = sum(len(s.cases) for s in suites)
    ready = sum(1 for s in suites for c in s.cases if c["status"] == "ready")
    blocked = total - ready
    lines.append(f"- 活跃知识规则：{len(kb.active_rules)} 条 | 避坑条目：{len(kb.pitfalls)} 条")
    lines.append(f"- 剧本总数：{total} 条（可执行 ready：{ready}，阻塞 blocked：{blocked}）")
    if impact and (impact["stale_playbooks"] or impact["uncovered_active_rules"]):
        lines.append(f"- 变更影响：过期剧本 {len(impact['stale_playbooks'])} 条，未覆盖活跃规则 {len(impact['uncovered_active_rules'])} 条")
    lines.append("")

    if kb.pitfalls:
        lines.append("## 本次参考的历史避坑规则")
        for pit in kb.pitfalls:
            lines.append(f"- **{pit.id}**：{pit.title}")
        lines.append("")

    for suite in suites:
        lines.append(f"## 剧本集：`{suite.module}`（`{suite.path.name}`）")
        lines.append("")
        lines.append("| ID | 状态 | 标题 | 关联规则 | 前置构造 | 请求步骤 | 预期响应与状态副作用 |")
        lines.append("| --- | --- | --- | --- | --- | --- | --- |")
        for case in suite.cases:
            badge = "⚠️ STALE / " if case["id"] in stale_ids else ""
            status_label = badge + ("✅ ready" if case["status"] == "ready" else "⛔ blocked")
            refs = ", ".join(case["kb_refs"])
            if case["status"] == "blocked":
                lines.append(
                    f"| `{case['id']}` | {status_label} | {case['title']} | {refs} | — | — | 阻塞原因：{case['blocked_reason']} |"
                )
                continue
            setup_desc = "; ".join(
                f"{s['cap']}({_fmt_args(s['args'])})" + (f"→`{s['save_as']}`" if s.get("save_as") else "")
                for s in case["setup"]
            ) or "无"
            step_parts = []
            expect_parts = []
            for idx, step in enumerate(case["steps"], 1):
                patch = step.get("req_patch") or step.get("args")
                strict_flag = " [raw]" if step.get("strict") is False else ""
                step_parts.append(f"{idx}. `{step['op']}`{strict_flag} {_fmt_args(patch)}")
                ex_items = []
                er = step.get("expect_resp") or {}
                if er.get("eq"):
                    ex_items.append("resp=" + _fmt_args(er["eq"]))
                if er.get("not_null"):
                    ex_items.append("not_null=" + ",".join(er["not_null"]))
                if er.get("is_null"):
                    ex_items.append("is_null=" + ",".join(er["is_null"]))
                if er.get("contains"):
                    ex_items.append("contains=" + _fmt_args(er["contains"]))
                for obs in step.get("expect_state") or []:
                    wait_str = f" (wait≤{obs['wait_timeout']}s)" if obs.get("wait_timeout") else ""
                    ex_items.append(f"{obs['cap']}==`{obs['eq']}`{wait_str}")
                expect_parts.append(f"{idx}. " + ("；".join(ex_items) if ex_items else "—"))
            lines.append(
                f"| `{case['id']}` | {status_label} | {case['title']} | {refs} | {setup_desc} | {'<br>'.join(step_parts)} | {'<br>'.join(expect_parts)} |"
            )
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"
