"""AI Test Workflow V2：Git 知识库驱动 + 通用剧本 + xat 契约测试骨架渲染与执行。"""
from __future__ import annotations

import argparse
import io
import json
import os
from pathlib import Path
import sys
import tempfile

from xat import CaseRunState, RunResult

from core.kb import load_kb
from core.playbook import analyze_impact, load_playbooks, validate_playbooks
from core.preview import render_preview_markdown
from core.render import render_all
from core.runner import execute_workflow

ROOT = Path(__file__).resolve().parent


def _resolve_paths(args):
    kb_dir = Path(args.kb_dir).resolve()
    playbooks_dir = Path(args.playbooks_dir).resolve()
    out_dir = Path(args.out_dir).resolve()
    reports_dir = Path(args.reports_dir).resolve()
    return kb_dir, playbooks_dir, out_dir, reports_dir


def run_demo(*, kb_dir: Path, playbooks_dir: Path, out_dir: Path) -> int:
    """运行内置库存示例闭环：先确保脚本与剧本一致，再用 xat 并发验证基线与 3 种故障注入。"""
    from examples.inventory_demo.service import serve

    kb = load_kb(kb_dir)
    suites = load_playbooks(playbooks_dir)
    validate_playbooks(kb, suites)
    render_all(suites, out_dir, check=False)

    with tempfile.TemporaryDirectory(prefix=".demo-reports-", dir=ROOT) as tmp_reports:
        reports_dir = Path(tmp_reports)

        def run_with_fault(fault: str) -> tuple[dict, RunResult]:
            with serve(fault) as url:
                old = os.environ.get("WORKFLOW_DEMO_URL")
                os.environ["WORKFLOW_DEMO_URL"] = url
                try:
                    report = execute_workflow(
                        repo_root=ROOT,
                        kb=kb,
                        suites=suites,
                        generated_dir=out_dir,
                        reports_dir=reports_dir,
                        concurrent=2,
                        redact_http=True,
                        stream=io.StringIO(),
                    )
                finally:
                    if old is None:
                        os.environ.pop("WORKFLOW_DEMO_URL", None)
                    else:
                        os.environ["WORKFLOW_DEMO_URL"] = old
            xat_report = RunResult.from_dict(json.loads(Path(report["xat_report"]).read_text(encoding="utf-8")))
            return report, xat_report

        baseline, base_xat = run_with_fault("none")
        if baseline["status"] != "passed" or not baseline["complete"]:
            raise ValueError(f"基线验收未通过：{baseline}")
        print(f"[demo] baseline: PASSED ({baseline['passed']}/{baseline['planned']} via xat)")

        for fault in ("reject-writes", "double-reserve", "missing-record"):
            report, xat_report = run_with_fault(fault)
            failed = xat_report.failed_cases
            if report["status"] != "failed" or not failed:
                raise ValueError(f"注入故障 {fault} 未被断言检出")
            if any(c.state != CaseRunState.ASSERT_ERROR for c in failed):
                raise ValueError(f"注入故障 {fault} 出现非业务断言错误：{[c.state.name for c in failed]}")
            # 验证失败用例均带有 @case_meta 与脱敏 HTTP 现场，供 AI 诊断消费
            for case in failed:
                if not case.meta.get("playbook_id") or not case.meta.get("kb_refs"):
                    raise ValueError(f"失败用例缺少 @case_meta：{case.case_id}")
                if not case.http_exchanges:
                    raise ValueError(f"失败用例缺少脱敏 HTTP 诊断摘要：{case.case_id}")
                if "demo-test-token" in json.dumps(case.http_exchanges, ensure_ascii=False):
                    raise ValueError("失败 HTTP 摘要未脱敏 Authorization 凭证")
            hit_ids = [c.meta["playbook_id"] for c in failed]
            print(f"[demo] fault={fault}: DETECTED by ASSERT_ERROR on {hit_ids} (redacted HTTP attached)")

    print("Demo verified via xat 0.7.0 (baseline passed + 3/3 seeded defects caught by assertions).")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--kb-dir", default=str(ROOT / "knowledge"), help="知识库目录（默认内置 ./knowledge，可指向外部 Git 知识库）")
    parser.add_argument("--playbooks-dir", default=str(ROOT / "playbooks"), help="测试剧本目录（默认 ./playbooks）")
    parser.add_argument("--out-dir", default=str(ROOT / "generated_tests"), help="生成的 xat 回归脚本目录（默认 ./generated_tests）")
    parser.add_argument("--reports-dir", default=str(ROOT / "reports"), help="执行报告目录（默认 ./reports）")

    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("demo", help="通过 xat 跑通基线与 3 种故障注入自证闭环")

    p_impact = sub.add_parser("impact", help="基于 git diff 分析知识库变更对剧本的影响")
    p_impact.add_argument("--base", default=None, help="对比的 Git 基准提交或分支（如 origin/main）")

    p_check = sub.add_parser("check", help="按知识库规则、能力清单与 xat 契约校验全部剧本")
    p_check.add_argument("--allow-uncovered", action="store_true", help="允许存在暂未覆盖的活跃规则")

    p_preview = sub.add_parser("preview", help="将测试剧本渲染为人类可读的 PR Markdown 评审表")
    p_preview.add_argument("--base", default=None, help="可选 Git 基准提交，用于在表中标注 STALE 过期剧本")
    p_preview.add_argument("--output", default=None, help="可选将评审表写入指定 Markdown 文件")

    p_render = sub.add_parser("render", help="将审定剧本确定性编译为 xat.BaseCase 回归脚本")
    p_render.add_argument("--check", action="store_true", help="CI 漂移校验模式：检查入库脚本与剧本是否完全一致")

    p_run = sub.add_parser("run", help="校验并通过 xat 并发执行生成的回归脚本")
    p_run.add_argument("-c", "--concurrent", type=int, default=1, help="xat 方法级并发数（默认 1）")
    p_run.add_argument("-k", "--keyword", default=None, help="按用例名或 playbook_id 过滤执行")
    p_run.add_argument("--tag", action="append", default=[], help="按 @case_meta 标签过滤执行")
    p_run.add_argument("--no-redact", action="store_true", help="关闭控制台 HTTP 日志脱敏（报告仍保持脱敏）")
    return parser


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    kb_dir, playbooks_dir, out_dir, reports_dir = _resolve_paths(args)

    if args.command == "demo":
        return run_demo(kb_dir=kb_dir, playbooks_dir=playbooks_dir, out_dir=out_dir)

    kb = load_kb(kb_dir)
    suites = load_playbooks(playbooks_dir)

    if args.command == "impact":
        result = analyze_impact(ROOT, kb, suites, base_ref=args.base)
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return 0

    if args.command == "check":
        summary = validate_playbooks(kb, suites, require_full_rule_coverage=not args.allow_uncovered)
        print(json.dumps(summary, ensure_ascii=False, indent=2))
        return 0

    if args.command == "preview":
        impact = analyze_impact(ROOT, kb, suites, base_ref=args.base)
        markdown = render_preview_markdown(kb, suites, impact=impact)
        if args.output:
            Path(args.output).write_text(markdown, encoding="utf-8")
            print(f"preview written: {args.output}")
        else:
            print(markdown)
        return 0

    if args.command == "render":
        validate_playbooks(kb, suites)
        files = render_all(suites, out_dir, check=args.check)
        verb = "render --check: OK" if args.check else "render: OK"
        print(f"{verb} ({len(files)} file(s): {', '.join(f.name for f in files)})")
        return 0

    if args.command == "run":
        tags = []
        for raw in args.tag:
            for item in raw.split(","):
                item = item.strip()
                if item and item not in tags:
                    tags.append(item)
        report = execute_workflow(
            repo_root=ROOT,
            kb=kb,
            suites=suites,
            generated_dir=out_dir,
            reports_dir=reports_dir,
            concurrent=args.concurrent,
            keyword=args.keyword,
            tags=tuple(tags),
            redact_http=not args.no_redact,
        )
        print(json.dumps({
            "status": report["status"],
            "complete": report["complete"],
            "passed": report["passed"],
            "failed": report["failed"],
            "blocked": len(report["blocked"]),
            "xat_report": report["xat_report"],
            "junit_xml": report["junit_xml"],
            "workflow_report": report["workflow_report"],
        }, ensure_ascii=False))
        return 0 if report["status"] == "passed" else 1

    return 2


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, ValueError, KeyError, TypeError) as error:
        print("workflow error: " + str(error), file=sys.stderr)
        sys.exit(2)
