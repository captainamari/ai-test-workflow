"""调用 xat 0.8.0 (pytest) 执行已编译回归脚本，合并五态归因、blocked 状态与 Git 溯源元数据。"""
from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
from typing import Any
import uuid

from xat import RunRequest, run as xat_run

from core.kb import KnowledgeBase, git_head_commit
from core.playbook import PlaybookSuite, validate_playbooks
from core.render import render_all


def execute_workflow(
    *,
    repo_root: Path,
    kb: KnowledgeBase,
    suites: list[PlaybookSuite],
    generated_dir: Path,
    reports_dir: Path,
    workers: int | str | None = None,
    keyword: str | None = None,
    marker: str | None = None,
    timeout: float | None = None,
    http_log: str = "brief",
    extra_args: list[str] | tuple[str, ...] = (),
    require_full_rule_coverage: bool = True,
) -> dict[str, Any]:
    summary = validate_playbooks(kb, suites, require_full_rule_coverage=require_full_rule_coverage)
    render_all(suites, generated_dir, check=True)

    reports_dir.mkdir(parents=True, exist_ok=True)
    run_tag = uuid.uuid4().hex[:8]
    xat_json_path = reports_dir / f"xat-{run_tag}.json"
    junit_path = reports_dir / f"junit-{run_tag}.xml"

    pytest_extra = ["-o", f"pythonpath={repo_root.resolve()}", *extra_args]
    xat_result = xat_run(
        RunRequest(
            paths=[generated_dir],
            workers=workers,
            keyword=keyword,
            marker=marker,
            timeout=timeout,
            http_log=http_log,
            json_report=xat_json_path,
            junit_xml=junit_path,
            extra_args=pytest_extra,
        )
    )

    blocked = summary["blocked"]
    filtered_run = bool(keyword or marker)
    expected_ready = summary["ready"]
    executed = len(xat_result.cases)

    if xat_result.exit_code != 0:
        status = "failed"
        complete = False
    elif not filtered_run and (executed != expected_ready or blocked):
        status = "blocked" if blocked else "failed"
        complete = False
    else:
        status = "passed"
        complete = xat_result.complete and not blocked

    workflow_report = {
        "schema_version": 3,
        "status": status,
        "complete": complete,
        "kb_commit": git_head_commit(repo_root),
        "planned": summary["total_cases"],
        "ready": expected_ready,
        "executed": executed,
        "passed": len(xat_result.successful_cases),
        "failed": len(xat_result.failed_cases),
        "xat_counts": dict(xat_result.counts),
        "blocked": blocked,
        "xat_exit_code": xat_result.exit_code,
        "xat_report": str(xat_json_path),
        "junit_xml": str(junit_path),
        "time": datetime.now(timezone.utc).isoformat(),
    }
    report_path = reports_dir / f"workflow-{run_tag}.json"
    report_path.write_text(json.dumps(workflow_report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    workflow_report["workflow_report"] = str(report_path)
    return workflow_report
