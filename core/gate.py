"""消费 xat 0.8.0 (pytest) 的 schema_version=3 JSON 报告，结合知识库与剧本状态执行交付门禁。"""
from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from xat import RunResult

from core.kb import KnowledgeBase, git_head_commit, read_json_strict
from core.playbook import PlaybookSuite, validate_playbooks
from core.render import render_all

_ERROR_BUCKETS = (
    ("assert_error", "ASSERT_ERROR"),
    ("connect_error", "CONNECT_ERROR"),
    ("script_error", "SCRIPT_ERROR"),
    ("system_error", "SYSTEM_ERROR"),
)


def _format_error_buckets(counts: dict[str, int]) -> str:
    parts = [f"{label}={counts.get(key, 0)}" for key, label in _ERROR_BUCKETS if counts.get(key, 0) > 0]
    return ", ".join(parts)


def evaluate_gate(
    *,
    repo_root: Path,
    kb: KnowledgeBase,
    suites: list[PlaybookSuite],
    generated_dir: Path,
    xat_report_path: Path,
    filtered: bool = False,
    require_full_rule_coverage: bool = True,
) -> dict[str, Any]:
    """校验剧本、生成脚本无漂移，并对 xatrun/pytest 产出的 JSON v3 报告做交付门禁判定。

    执行期完全交由 xatrun / pytest 直接完成；本模块只做执行后门禁：
    - 拦截生成脚本与剧本漂移（render --check）；
    - 校验报告符合 xat schema_version=3 且与当前 ready 剧本 ID 对齐；
    - 禁止将含 blocked 剧本、漏跑 ready 用例或 skipped 用例的运行判定为完整交付（complete=True）。
    """
    summary = validate_playbooks(kb, suites, require_full_rule_coverage=require_full_rule_coverage)
    render_all(suites, generated_dir, check=True)

    report_file = xat_report_path.resolve()
    if not report_file.is_file():
        raise ValueError(f"找不到 xat JSON 报告：{report_file}")
    xat_result = RunResult.from_dict(read_json_strict(report_file))

    ready_ids = {
        case["id"]
        for suite in suites
        for case in suite.cases
        if case["status"] == "ready"
    }
    blocked = summary["blocked"]

    executed_ids: set[str] = set()
    duplicate_playbook_ids: list[str] = []
    unattributed_cases: list[str] = []
    for case in xat_result.cases:
        pid = case.meta.get("playbook_id") if case.meta else None
        if not isinstance(pid, str) or not pid.strip():
            unattributed_cases.append(case.case_id)
            continue
        if pid in executed_ids:
            duplicate_playbook_ids.append(pid)
        else:
            executed_ids.add(pid)

    skipped_ids = sorted(
        (c.meta.get("playbook_id") if isinstance(c.meta.get("playbook_id"), str) and c.meta.get("playbook_id") else c.case_id)
        for c in xat_result.skipped_cases
    )
    missing_ready_ids = sorted(ready_ids - executed_ids)
    unexpected_ids = sorted(executed_ids - ready_ids)

    failed_digest = [
        {
            "playbook_id": c.meta.get("playbook_id") if c.meta else None,
            "case_id": c.case_id,
            "state": c.state.name if c.state is not None else None,
            "kb_refs": list(c.meta.get("kb_refs") or []) if c.meta else [],
            "issue_codes": [issue.code for issue in c.issues],
            "http_exchange_count": len(c.http_exchanges),
        }
        for c in xat_result.failed_cases
    ]

    all_blocked_no_ready = (
        not ready_ids
        and bool(blocked)
        and len(xat_result.cases) == 0
        and xat_result.exit_code in (0, 5)
    )

    failure_reasons: list[str] = []
    if xat_result.failed_cases:
        bucket_desc = _format_error_buckets(xat_result.counts)
        detail = f"（{bucket_desc}）" if bucket_desc else ""
        failure_reasons.append(f"{len(xat_result.failed_cases)} 条用例执行失败{detail}")
    if xat_result.issues:
        issue_codes = [issue.code for issue in xat_result.issues]
        failure_reasons.append(f"xat 执行器报告运行级异常：{issue_codes}")
    if xat_result.exit_code != 0 and not all_blocked_no_ready and not xat_result.failed_cases and not xat_result.issues:
        failure_reasons.append(f"xat 退出码非零（exit_code={xat_result.exit_code}）")
    if not xat_result.complete and not all_blocked_no_ready:
        failure_reasons.append("xat 报告标记为未完整执行（complete=false）")
    if unattributed_cases:
        failure_reasons.append(f"报告包含缺少 @case_meta(playbook_id) 的用例：{sorted(unattributed_cases)}")
    if duplicate_playbook_ids:
        failure_reasons.append(f"报告包含重复的 playbook_id：{sorted(set(duplicate_playbook_ids))}")
    if unexpected_ids:
        failure_reasons.append(f"报告包含不属于当前 ready 剧本集的用例：{unexpected_ids}")

    if filtered:
        if len(xat_result.cases) == 0 and not all_blocked_no_ready:
            failure_reasons.append("子集过滤执行未匹配到任何用例（executed=0）")
        elif len(xat_result.successful_cases) == 0 and not xat_result.failed_cases and not all_blocked_no_ready:
            failure_reasons.append(f"子集过滤执行无通过用例（全部被跳过：{skipped_ids}）")
    else:
        if missing_ready_ids:
            failure_reasons.append(
                f"{len(missing_ready_ids)} 条 ready 剧本未出现在报告中（若为子集过滤运行请传 --filtered）：{missing_ready_ids}"
            )
        if skipped_ids:
            failure_reasons.append(f"{len(skipped_ids)} 条用例被跳过（skipped），未完成真实断言：{skipped_ids}")

    blocked_reasons: list[str] = []
    if blocked:
        blocked_ids = [item["id"] for item in blocked]
        blocked_reasons.append(f"{len(blocked)} 条剧本处于 blocked 状态，尚未完整交付：{blocked_ids}")

    if failure_reasons:
        status = "failed"
        complete = False
    elif not filtered and blocked:
        status = "blocked"
        complete = False
    else:
        status = "passed"
        complete = (
            not missing_ready_ids
            and not skipped_ids
            and not blocked
            and xat_result.complete
            and not all_blocked_no_ready
        )

    reasons = list(failure_reasons)
    reasons.extend(blocked_reasons)
    if filtered and status == "passed" and not complete:
        if missing_ready_ids:
            reasons.append(f"子集过滤运行（未覆盖其余 {len(missing_ready_ids)} 条 ready 剧本），不计为完整交付")
        if skipped_ids:
            reasons.append(f"子集运行中存在 {len(skipped_ids)} 条 skipped 用例，不计为完整交付")

    return {
        "schema_version": 3,
        "mode": "filtered" if filtered else "full",
        "status": status,
        "complete": complete,
        "reasons": reasons,
        "kb_commit": git_head_commit(repo_root),
        "planned": summary["total_cases"],
        "ready": len(ready_ids),
        "executed": len(xat_result.cases),
        "passed": len(xat_result.successful_cases),
        "failed": len(xat_result.failed_cases),
        "xat_counts": dict(xat_result.counts),
        "missing_ready_ids": missing_ready_ids,
        "unexpected_ids": unexpected_ids,
        "skipped_ids": skipped_ids,
        "blocked": blocked,
        "failed_cases": failed_digest,
        "xat_exit_code": xat_result.exit_code,
        "xat_report": str(report_file),
        "time": datetime.now(timezone.utc).isoformat(),
    }
