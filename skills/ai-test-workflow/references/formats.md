# V2 Artifact Formats & Commands

All commands run from repository root. Optional global flags `--kb-dir`, `--playbooks-dir`, `--out-dir`, `--reports-dir` allow pointing to an external Git knowledge base or custom directories.

## 1. Built-in Knowledge Base (`knowledge/`)

- `knowledge/rules/*.md`: Markdown with simple front matter (`id`, `title`, `scope`, `status: active|deprecated`, optional `revision`, `source`, `supersedes`).
- `knowledge/contracts/*.json`: Shared `xat.JsonTemplateProvider` format (`{module: {api: {method, path, request, response_required, ...}}}`).
- `knowledge/capabilities.json`: Team's Python testability API registry (`available: bool`, `kind: setup|action|observe|cleanup`, `method`, `purpose`, optional `contract`).
- `knowledge/pitfalls.md`: Numbered lessons learned (`## PIT-001: ...`) accumulated from failed test triage. Always read before generating playbooks.

## 2. Domain-Agnostic Playbooks (`playbooks/*.json`)

Root fields: `module`, `suite_class`, `base_case_import`, `base_case_class`, optional `default_tags`, and `cases` (1..200 items).

Each case contains:

| Field | Meaning |
| --- | --- |
| `id` | Globally unique case ID (e.g. `C01`, `PB-ORD-001`) |
| `title` | Clear scenario intention |
| `kb_refs` | Nonempty list of **active** rule IDs from `knowledge/rules/` |
| `tags` | Optional list of tags propagated to `@case_meta` (e.g. `["smoke"]`, `["negative"]`) |
| `required_caps` | Exact subset of capability names this case needs (checked per-case!) |
| `status` | `"ready"` or `"blocked"` |
| `blocked_reason` | Empty for `ready`; concrete missing API/fact for `blocked` |
| `setup` | Setup calls `{cap, args, save_as?, cleanup?: {cap, args}}`; `[]` when `blocked` |
| `steps` | 1..12 steps `{op, contract?, req_patch?, args?, strict?, save_as?, expect_resp?, expect_state?}`; `[]` when `blocked` |

Variable interpolation inside `args`, `req_patch`, and assertions:
- `"$var"` references a saved variable from `setup` or an earlier step;
- `"$step.field"` accesses a response field;
- `"$ns:key"` expands to `self.scoped_id("key")` (per-test isolated namespace; identical keys within one case produce identical IDs);
- `"$OMIT"` inside `req_patch` removes a template field (`xat.OMIT`) for missing-required-field negative tests.

`expect_state` supports optional `wait_timeout` (seconds) + `wait_interval` to render `xat.wait_until(...)` for asynchronous eventual consistency.

## 3. Core Commands

```bash
# 1. Inspect knowledge changes vs main/HEAD and locate stale or uncovered playbooks
python workflow.py impact --base origin/main

# 2. Validate rules, per-case capabilities, and xat contract patches
python workflow.py check

# 3. Render human-readable Markdown table for PR review
python workflow.py preview --base origin/main

# 4. Deterministically compile playbooks into xat.BaseCase scripts (committed for daily regression)
python workflow.py render
python workflow.py render --check   # CI drift guard

# 5. Execute via xat (concurrent + redacted JSON v2 + JUnit XML + blocked delivery check)
python workflow.py run -c 4

# 6. Built-in end-to-end verification (baseline + 3 seeded faults)
python workflow.py demo
```

Exit codes: `0` complete pass; `1` test failure or incomplete (`blocked`) delivery; `2` validation, contract, or script drift error.
