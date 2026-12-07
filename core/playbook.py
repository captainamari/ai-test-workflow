"""业务无关的通用测试剧本模型、校验器与变更影响分析。"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import re
from typing import Any

from xat import ContractError, OMIT

from core.kb import KnowledgeBase, git_changed_paths, read_json_strict


CASE_ID_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_-]{1,39}$")
IDENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
CLASS_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
OMIT_SENTINEL = "$OMIT"


@dataclass
class PlaybookSuite:
    path: Path
    module: str
    api_fixture: str
    default_tags: list[str]
    cases: list[dict[str, Any]]
    api_import: str | None = None
    api_class: str | None = None


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)


def _exact_fields(value: Any, expected: set[str], optional: set[str], where: str) -> None:
    _require(isinstance(value, dict), f"{where}: 必须是对象")
    actual = set(value)
    missing = expected - actual
    extra = actual - (expected | optional)
    _require(not missing, f"{where}: 缺少必填字段 {', '.join(sorted(missing))}")
    _require(not extra, f"{where}: 存在未声明字段 {', '.join(sorted(extra))}")


def _convert_omit(value: Any) -> Any:
    if value == OMIT_SENTINEL:
        return OMIT
    if isinstance(value, dict):
        return {k: _convert_omit(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_convert_omit(v) for v in value]
    return value


def _prepare_static_patch(template: Any, patch: Any) -> Any:
    """将 $OMIT 转为 OMIT，并用契约样本值替代运行期 $var 占位符，兼容 xat 0.8.0 严格标量类型校验。"""
    if patch == OMIT_SENTINEL:
        return OMIT
    if isinstance(patch, dict) and isinstance(template, dict):
        prepared: dict[str, Any] = {}
        for k, v in patch.items():
            if v == OMIT_SENTINEL:
                prepared[k] = OMIT
            elif isinstance(v, str) and v.startswith("$") and len(v) > 1 and k in template:
                prepared[k] = template[k]
            elif isinstance(v, dict) and isinstance(template.get(k), dict):
                prepared[k] = _prepare_static_patch(template[k], v)
            else:
                prepared[k] = _convert_omit(v)
        return prepared
    return _convert_omit(patch)


def load_playbooks(playbooks_dir: Path) -> list[PlaybookSuite]:
    playbooks_dir = playbooks_dir.resolve()
    _require(playbooks_dir.is_dir(), f"剧本目录不存在：{playbooks_dir}")
    files = sorted(playbooks_dir.glob("*.json"))
    _require(bool(files), f"剧本目录中没有找到 *.json 剧本文件：{playbooks_dir}")

    suites: list[PlaybookSuite] = []
    for path in files:
        raw = read_json_strict(path)
        _exact_fields(
            raw,
            {"module", "cases"},
            {"api_import", "api_class", "api_fixture", "default_tags"},
            path.name,
        )
        _require(isinstance(raw["module"], str) and IDENT_RE.fullmatch(raw["module"]) is not None,
                 f"{path.name}: 无效的 module 标识")

        api_import = raw.get("api_import")
        api_class = raw.get("api_class")
        api_fixture = raw.get("api_fixture")

        if api_import is not None or api_class is not None:
            _require(isinstance(api_import, str) and bool(api_import.strip()),
                     f"{path.name}: 使用本地工厂模式时 api_import 不能为空")
            _require(isinstance(api_class, str) and CLASS_RE.fullmatch(api_class) is not None,
                     f"{path.name}: 无效的 api_class 类名")
            api_import = api_import.strip()
            fixture_name = api_fixture if api_fixture is not None else "api"
            _require(isinstance(fixture_name, str) and IDENT_RE.fullmatch(fixture_name) is not None,
                     f"{path.name}: 无效的 api_fixture 名称")
        else:
            _require(isinstance(api_fixture, str) and IDENT_RE.fullmatch(api_fixture) is not None,
                     f"{path.name}: 必须指定 api_import + api_class，或指定外部 conftest 的 api_fixture")
            fixture_name = api_fixture

        tags = raw.get("default_tags", [])
        _require(isinstance(tags, list) and all(isinstance(t, str) and t.strip() for t in tags),
                 f"{path.name}: default_tags 必须是非空字符串列表")
        _require(isinstance(raw["cases"], list) and 1 <= len(raw["cases"]) <= 200,
                 f"{path.name}: cases 必须包含 1..200 条用例")
        suites.append(
            PlaybookSuite(
                path=path,
                module=raw["module"],
                api_fixture=fixture_name,
                default_tags=list(tags),
                cases=raw["cases"],
                api_import=api_import,
                api_class=api_class,
            )
        )
    return suites


def validate_playbooks(kb: KnowledgeBase, suites: list[PlaybookSuite], *, require_full_rule_coverage: bool = True) -> dict[str, Any]:
    seen_case_ids: set[str] = set()
    covered_rules: set[str] = set()
    active_rule_ids = set(kb.active_rules)
    ready_count = 0
    blocked_cases: list[dict[str, Any]] = []

    for suite in suites:
        for case in suite.cases:
            where = f"{suite.path.name}:{case.get('id', '?')}"
            _exact_fields(
                case,
                {"id", "title", "kb_refs", "required_caps", "status", "blocked_reason", "setup", "steps"},
                {"tags"},
                where,
            )
            cid = case["id"]
            _require(isinstance(cid, str) and CASE_ID_RE.fullmatch(cid) is not None, f"{where}: 无效的用例 ID")
            _require(cid not in seen_case_ids, f"{where}: 重复的用例 ID {cid}")
            seen_case_ids.add(cid)
            _require(isinstance(case["title"], str) and bool(case["title"].strip()), f"{where}: 缺少标题")

            refs = case["kb_refs"]
            _require(isinstance(refs, list) and bool(refs) and all(isinstance(r, str) for r in refs),
                     f"{where}: kb_refs 必须是非空字符串列表")
            _require(len(refs) == len(set(refs)), f"{where}: kb_refs 存在重复引用")
            for rid in refs:
                _require(rid in kb.rules, f"{where}: 引用了知识库中不存在的规则 {rid}")
                _require(kb.rules[rid].status == "active", f"{where}: 引用了已废弃规则 {rid}，请更新剧本")
            covered_rules.update(refs)

            tags = case.get("tags", [])
            _require(isinstance(tags, list) and all(isinstance(t, str) and t.strip() for t in tags),
                     f"{where}: tags 必须是非空字符串列表")

            req_caps = case["required_caps"]
            _require(isinstance(req_caps, list) and all(isinstance(c, str) and c in kb.capabilities for c in req_caps),
                     f"{where}: required_caps 包含未登记能力")
            _require(len(req_caps) == len(set(req_caps)), f"{where}: required_caps 存在重复项")

            status = case["status"]
            _require(status in ("ready", "blocked"), f"{where}: status 必须是 ready 或 blocked")
            if status == "blocked":
                _require(isinstance(case["blocked_reason"], str) and bool(case["blocked_reason"].strip()),
                         f"{where}: blocked 用例必须写明阻塞原因")
                _require(case["setup"] == [] and case["steps"] == [],
                         f"{where}: blocked 用例不得编造可执行 setup 或 steps")
                missing_caps = [c for c in req_caps if not kb.capabilities[c]["available"]]
                blocked_cases.append({
                    "id": cid,
                    "title": case["title"],
                    "kb_refs": refs,
                    "reason": case["blocked_reason"],
                    "missing_caps": missing_caps,
                })
                continue

            _require(case["blocked_reason"] == "", f"{where}: ready 用例的 blocked_reason 必须为空字符串")
            # 单用例级能力校验：只检查本条用例声明依赖的能力子集，不再一票否决全量用例。
            unavailable = [c for c in req_caps if not kb.capabilities[c]["available"]]
            _require(not unavailable,
                     f"{where}: 依赖能力不可用（{', '.join(unavailable)}），请将该用例标记为 blocked")

            # 校验 setup
            _require(isinstance(case["setup"], list), f"{where}: setup 必须是列表")
            for idx, item in enumerate(case["setup"]):
                sw = f"{where}.setup[{idx}]"
                _exact_fields(item, {"cap", "args"}, {"save_as", "cleanup"}, sw)
                _require(item["cap"] in req_caps, f"{sw}: 能力 {item['cap']} 未声明在 required_caps 中")
                _require(isinstance(item["args"], dict), f"{sw}: args 必须是字典")
                if "save_as" in item and item["save_as"] is not None:
                    _require(isinstance(item["save_as"], str) and IDENT_RE.fullmatch(item["save_as"]) is not None,
                             f"{sw}: 无效的 save_as 变量名")
                if "cleanup" in item and item["cleanup"] is not None:
                    _exact_fields(item["cleanup"], {"cap", "args"}, set(), f"{sw}.cleanup")
                    _require(item["cleanup"]["cap"] in req_caps,
                             f"{sw}.cleanup: 清理能力 {item['cleanup']['cap']} 未声明在 required_caps 中")
                    _require(isinstance(item["cleanup"]["args"], dict), f"{sw}.cleanup: args 必须是字典")

            # 校验 steps
            steps = case["steps"]
            _require(isinstance(steps, list) and 1 <= len(steps) <= 12, f"{where}: steps 必须包含 1..12 步")
            for idx, step in enumerate(steps):
                stw = f"{where}.steps[{idx}]"
                _exact_fields(
                    step,
                    {"op"},
                    {"contract", "req_patch", "args", "strict", "save_as", "expect_resp", "expect_state"},
                    stw,
                )
                _require(step["op"] in req_caps, f"{stw}: 操作 {step['op']} 未声明在 required_caps 中")
                strict = step.get("strict", True)
                _require(type(strict) is bool, f"{stw}: strict 必须是布尔值")
                if "args" in step and step["args"] is not None:
                    _require(isinstance(step["args"], dict), f"{stw}: args 必须是字典")
                if "save_as" in step and step["save_as"] is not None:
                    _require(isinstance(step["save_as"], str) and IDENT_RE.fullmatch(step["save_as"]) is not None,
                             f"{stw}: 无效的 save_as 变量名")

                # 契约静态核验：与 xat 0.8.0 JsonTemplateProvider 共享同一份契约与强类型检查！
                if step.get("contract"):
                    contract_ref = step["contract"]
                    _require(isinstance(contract_ref, str) and "." in contract_ref,
                             f"{stw}: contract 必须是 'module.api' 格式")
                    mod, api = contract_ref.split(".", 1)
                    patch = step.get("req_patch")
                    if patch is not None:
                        _require(isinstance(patch, dict), f"{stw}: req_patch 必须是字典")
                    try:
                        spec = kb.contracts.get_spec(mod, api)
                        static_patch = _prepare_static_patch(spec["request"], patch) if patch is not None else None
                        kb.contracts.build_request(mod, api, static_patch, strict=strict)
                    except ContractError as exc:
                        raise ValueError(f"{stw}: 契约校验失败：{exc}") from None

                if "expect_resp" in step and step["expect_resp"] is not None:
                    er = step["expect_resp"]
                    _exact_fields(er, set(), {"eq", "not_null", "is_null", "contains", "validate_contract"}, f"{stw}.expect_resp")
                    if "eq" in er:
                        _require(isinstance(er["eq"], dict), f"{stw}.expect_resp.eq 必须是字典")
                    if "not_null" in er:
                        _require(isinstance(er["not_null"], list) and all(isinstance(x, str) for x in er["not_null"]),
                                 f"{stw}.expect_resp.not_null 必须是字段名列表")
                    if "is_null" in er:
                        _require(isinstance(er["is_null"], list) and all(isinstance(x, str) for x in er["is_null"]),
                                 f"{stw}.expect_resp.is_null 必须是字段名列表")
                    if "contains" in er:
                        _require(isinstance(er["contains"], dict), f"{stw}.expect_resp.contains 必须是字典")
                    if "validate_contract" in er:
                        _require(type(er["validate_contract"]) is bool, f"{stw}.expect_resp.validate_contract 必须是布尔值")

                if "expect_state" in step and step["expect_state"] is not None:
                    es = step["expect_state"]
                    _require(isinstance(es, list), f"{stw}.expect_state 必须是列表")
                    for eidx, obs in enumerate(es):
                        ow = f"{stw}.expect_state[{eidx}]"
                        _exact_fields(obs, {"cap", "args", "eq"}, {"wait_timeout", "wait_interval", "description"}, ow)
                        _require(obs["cap"] in req_caps, f"{ow}: 观察能力 {obs['cap']} 未声明在 required_caps 中")
                        _require(isinstance(obs["args"], dict), f"{ow}: args 必须是字典")
                        if "wait_timeout" in obs and obs["wait_timeout"] is not None:
                            _require(type(obs["wait_timeout"]) in (int, float) and obs["wait_timeout"] > 0,
                                     f"{ow}: wait_timeout 必须是正数")
            ready_count += 1

    uncovered = sorted(active_rule_ids - covered_rules)
    if require_full_rule_coverage:
        _require(not uncovered, f"存在未被任何剧本覆盖的活跃规则：{', '.join(uncovered)}")

    return {
        "total_cases": len(seen_case_ids),
        "ready": ready_count,
        "blocked": blocked_cases,
        "uncovered_rules": uncovered,
    }


def analyze_impact(repo_root: Path, kb: KnowledgeBase, suites: list[PlaybookSuite], *, base_ref: str | None = None) -> dict[str, Any]:
    """根据知识库 Git 变更识别过期（stale）剧本、未覆盖活跃规则与阻塞能力清单。"""
    changed_files = git_changed_paths(repo_root, kb.root, base_ref=base_ref)
    changed_rule_ids: set[str] = set()
    changed_contracts = False
    changed_caps = False
    changed_pitfalls = False

    rules_by_path = {rule.path.resolve(): rule.id for rule in kb.rules.values()}
    for path in changed_files:
        if path in rules_by_path:
            changed_rule_ids.add(rules_by_path[path])
        elif kb.root / "contracts" in path.parents:
            changed_contracts = True
        elif path == (kb.root / "capabilities.json").resolve():
            changed_caps = True
        elif path == (kb.root / "pitfalls.md").resolve():
            changed_pitfalls = True

    covered_rules: set[str] = set()
    stale_playbooks: list[dict[str, Any]] = []
    blocked_playbooks: list[dict[str, Any]] = []

    for suite in suites:
        for case in suite.cases:
            refs = case.get("kb_refs", [])
            covered_rules.update(refs)
            reasons: list[str] = []
            hit_rules = sorted(set(refs) & changed_rule_ids)
            if hit_rules:
                reasons.append(f"依赖规则发生变更：{', '.join(hit_rules)}")
            deprecated = sorted(r for r in refs if r in kb.rules and kb.rules[r].status != "active")
            if deprecated:
                reasons.append(f"引用了已废弃规则：{', '.join(deprecated)}")
            if changed_contracts and any(step.get("contract") for step in case.get("steps", [])):
                reasons.append("接口契约发生变更")
            if changed_caps and case.get("status") == "blocked":
                reasons.append("能力清单发生变更，可重新评估阻塞状态")
            if reasons:
                stale_playbooks.append({
                    "id": case["id"],
                    "title": case["title"],
                    "file": suite.path.name,
                    "reasons": reasons,
                })
            if case.get("status") == "blocked":
                missing_caps = [c for c in case.get("required_caps", []) if not kb.capabilities.get(c, {}).get("available")]
                blocked_playbooks.append({
                    "id": case["id"],
                    "title": case["title"],
                    "reason": case.get("blocked_reason", ""),
                    "missing_caps": missing_caps,
                })

    uncovered_rules = sorted(set(kb.active_rules) - covered_rules)
    return {
        "base_ref": base_ref or "WORKTREE",
        "changed_files": [str(p) for p in changed_files],
        "changed_rule_ids": sorted(changed_rule_ids),
        "changed_contracts": changed_contracts,
        "changed_capabilities": changed_caps,
        "changed_pitfalls": changed_pitfalls,
        "uncovered_active_rules": uncovered_rules,
        "stale_playbooks": stale_playbooks,
        "blocked_playbooks": blocked_playbooks,
    }
