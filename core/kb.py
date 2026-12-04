"""内置（或外置）Git 知识库加载、校验与基于 git diff 的变更影响分析。"""
from __future__ import annotations

from dataclasses import dataclass, field
import json
from pathlib import Path
import re
import subprocess
from typing import Any

from xat import JsonTemplateProvider


RULE_ID_RE = re.compile(r"^[A-Z][A-Z0-9_-]*[0-9]+$")
PITFALL_HEADING_RE = re.compile(r"^##\s+(PIT-[0-9]+)\s*[:：]\s*(.+)$")


def read_json_strict(path: Path) -> Any:
    def invalid_constant(value: str):
        raise ValueError(f"非标准 JSON 常量：{value}")

    def unique_pairs(pairs):
        obj = {}
        for key, item in pairs:
            if key in obj:
                raise ValueError(f"JSON 存在重复键：{key}（{path}）")
            obj[key] = item
        return obj

    return json.loads(
        path.read_text(encoding="utf-8"),
        parse_constant=invalid_constant,
        object_pairs_hook=unique_pairs,
    )


def parse_front_matter(path: Path) -> tuple[dict[str, Any], str]:
    """零第三方依赖解析简化 YAML Front Matter（支持标量与行内 JSON 数组/字符串）。"""
    text = path.read_text(encoding="utf-8")
    if not text.startswith("---\n"):
        raise ValueError(f"规则文档缺少 Front Matter 头部：{path}")
    parts = text.split("\n---\n", 1)
    if len(parts) != 2:
        raise ValueError(f"规则文档 Front Matter 未闭合：{path}")
    header_raw = parts[0][4:]
    body = parts[1].strip()
    if not body:
        raise ValueError(f"规则文档正文不能为空：{path}")

    meta: dict[str, Any] = {}
    for line in header_raw.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        if ":" not in stripped:
            raise ValueError(f"无效的 Front Matter 行（{path}）：{line}")
        key, raw_val = stripped.split(":", 1)
        key = key.strip()
        raw_val = raw_val.strip()
        if key in meta:
            raise ValueError(f"Front Matter 存在重复字段 {key}：{path}")
        if raw_val == "" or raw_val.lower() == "null":
            meta[key] = None
        elif raw_val.startswith('[') or raw_val.startswith('{') or (raw_val.startswith('"') and raw_val.endswith('"')):
            try:
                meta[key] = json.loads(raw_val)
            except json.JSONDecodeError as e:
                raise ValueError(f'Front Matter 字段 {key} 的 JSON 格式无效（{path}）：{e}') from None
        elif raw_val.startswith("'") and raw_val.endswith("'"):
            meta[key] = raw_val[1:-1]
        elif raw_val.lower() in ("true", "false"):
            meta[key] = raw_val.lower() == "true"
        elif re.fullmatch(r"-?[0-9]+", raw_val):
            meta[key] = int(raw_val)
        else:
            meta[key] = raw_val
    return meta, body


@dataclass
class RuleDoc:
    id: str
    title: str
    scope: str
    status: str
    revision: int
    body: str
    path: Path
    source: str = ""
    supersedes: str | None = None


@dataclass
class PitfallEntry:
    id: str
    title: str
    body: str


@dataclass
class KnowledgeBase:
    root: Path
    rules: dict[str, RuleDoc]
    contracts: JsonTemplateProvider
    capabilities: dict[str, dict[str, Any]]
    pitfalls: list[PitfallEntry] = field(default_factory=list)

    @property
    def active_rules(self) -> dict[str, RuleDoc]:
        return {rid: r for rid, r in self.rules.items() if r.status == "active"}


def _load_pitfalls(path: Path) -> list[PitfallEntry]:
    if not path.is_file():
        return []
    entries: list[PitfallEntry] = []
    seen: set[str] = set()
    current_id: str | None = None
    current_title = ""
    buf: list[str] = []

    def flush():
        if current_id is not None:
            entries.append(PitfallEntry(current_id, current_title, "\n".join(buf).strip()))

    for line in path.read_text(encoding="utf-8").splitlines():
        match = PITFALL_HEADING_RE.match(line.strip())
        if match:
            flush()
            pid, title = match.group(1), match.group(2).strip()
            if pid in seen:
                raise ValueError(f"pitfalls.md 存在重复条目：{pid}")
            seen.add(pid)
            current_id, current_title, buf = pid, title, []
        elif current_id is not None:
            buf.append(line)
    flush()
    return entries


def load_kb(kb_dir: Path) -> KnowledgeBase:
    kb_dir = kb_dir.resolve()
    if not kb_dir.is_dir():
        raise ValueError(f"知识库目录不存在：{kb_dir}")

    rules_dir = kb_dir / "rules"
    if not rules_dir.is_dir():
        raise ValueError(f"缺少规则目录：{rules_dir}")

    rules: dict[str, RuleDoc] = {}
    for file in sorted(rules_dir.rglob("*.md")):
        meta, body = parse_front_matter(file)
        required = {"id", "title", "scope", "status"}
        missing = required - set(meta)
        if missing:
            raise ValueError(f"规则文档缺少必填字段 {', '.join(sorted(missing))}：{file}")
        rid = str(meta["id"])
        if not RULE_ID_RE.fullmatch(rid):
            raise ValueError(f"无效的规则 ID（期望如 R01 / KB-01）：{rid}")
        if rid in rules:
            raise ValueError(f"重复的规则 ID：{rid}")
        status = str(meta["status"])
        if status not in ("active", "deprecated"):
            raise ValueError(f"规则 {rid} 的 status 必须是 active 或 deprecated：{status}")
        revision = meta.get("revision", 1)
        if type(revision) is not int or revision < 1:
            raise ValueError(f"规则 {rid} 的 revision 必须是正整数")
        supersedes = meta.get("supersedes")
        if supersedes is not None and not isinstance(supersedes, str):
            raise ValueError(f"规则 {rid} 的 supersedes 必须是字符串或 null")
        rules[rid] = RuleDoc(
            id=rid,
            title=str(meta["title"]).strip(),
            scope=str(meta["scope"]).strip(),
            status=status,
            revision=revision,
            body=body,
            path=file,
            source=str(meta.get("source") or ""),
            supersedes=supersedes,
        )
    if not rules:
        raise ValueError(f"知识库 rules 目录中未找到任何规则：{rules_dir}")

    for rule in rules.values():
        if rule.supersedes and rule.supersedes not in rules:
            raise ValueError(f"规则 {rule.id} 的 supersedes 引用了不存在的规则：{rule.supersedes}")

    contracts_dir = kb_dir / "contracts"
    if not contracts_dir.is_dir():
        raise ValueError(f"缺少契约目录：{contracts_dir}")
    contracts = JsonTemplateProvider.from_directory(contracts_dir)

    caps_path = kb_dir / "capabilities.json"
    if not caps_path.is_file():
        raise ValueError(f"缺少可测试性能力清单：{caps_path}")
    caps = read_json_strict(caps_path)
    if not isinstance(caps, dict) or not caps:
        raise ValueError("capabilities.json 必须是非空对象")
    for cap_name, info in caps.items():
        if not isinstance(info, dict) or type(info.get("available")) is not bool:
            raise ValueError(f"能力 {cap_name} 缺少布尔类型 available 字段")
        if info.get("kind") not in ("setup", "action", "observe", "cleanup"):
            raise ValueError(f"能力 {cap_name} 的 kind 必须是 setup/action/observe/cleanup")

    pitfalls = _load_pitfalls(kb_dir / "pitfalls.md")
    return KnowledgeBase(root=kb_dir, rules=rules, contracts=contracts, capabilities=caps, pitfalls=pitfalls)


def git_head_commit(repo_root: Path) -> str | None:
    try:
        proc = subprocess.run(
            ['git', '-C', str(repo_root), 'rev-parse', 'HEAD'],
            capture_output=True, text=True, check=False,
        )
        return proc.stdout.strip() if proc.returncode == 0 else None
    except FileNotFoundError:
        return None


def git_changed_paths(repo_root: Path, kb_dir: Path, base_ref: str | None = None) -> list[Path]:
    """收集相对 base_ref 以及工作区未提交变动中涉及 knowledge 目录的文件。"""
    repo_root = repo_root.resolve()
    kb_dir = kb_dir.resolve()
    try:
        rel_kb = kb_dir.relative_to(repo_root).as_posix()
    except ValueError:
        return []

    changed: set[Path] = set()
    commands = []
    if base_ref:
        commands.append(["git", "-C", str(repo_root), "diff", "--name-only", f"{base_ref}..HEAD", "--", rel_kb])
    commands.append(["git", "-C", str(repo_root), "diff", "--name-only", "--", rel_kb])
    commands.append(["git", "-C", str(repo_root), "diff", "--cached", "--name-only", "--", rel_kb])
    commands.append(["git", "-C", str(repo_root), "ls-files", "--others", "--exclude-standard", "--", rel_kb])

    for cmd in commands:
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, check=False)
            if proc.returncode != 0:
                continue
            for line in proc.stdout.splitlines():
                line = line.strip()
                if line:
                    changed.add((repo_root / line).resolve())
        except FileNotFoundError:
            break
    return sorted(changed)
