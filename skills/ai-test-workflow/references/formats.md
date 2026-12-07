# V2 Artifact Formats & Commands (xat 0.8.0 / pytest)

All commands run from repository root. Optional global flags `--kb-dir`, `--playbooks-dir`, `--out-dir` allow pointing to an external Git knowledge base or custom directories.

## 1. Built-in Knowledge Base (`knowledge/`)

- `knowledge/rules/*.md`: Markdown with simple front matter (`id`, `title`, `scope`, `status: active|deprecated`, optional `revision`, `source`, `supersedes`).
- `knowledge/contracts/*.json`: Shared `xat 0.8.0` `JsonTemplateProvider` format (`{module: {api: {method, path, request, request_types?, response_required?, response_types?, response_schema?, ...}}}`).
- `knowledge/capabilities.json`: Team's Python testability API registry (`available: bool`, `kind: setup|action|observe|cleanup`, `method`, `purpose`, optional `contract`).
- `knowledge/pitfalls.md`: Numbered lessons learned (`## PIT-001: ...`) accumulated from failed test triage. Always read before generating playbooks.

## 2. Domain-Agnostic Playbooks (`playbooks/*.json`)

Root fields:
- Required: `module` (identifier), `cases` (1..200 items).
- API binding (choose one):
  - Self-contained factory mode: `api_import` (e.g. `"from examples.inventory_demo.api import InventoryAPI"`) + `api_class` (`"InventoryAPI"`), optional `api_fixture` (defaults to `"api"`). Generates a local `@pytest.fixture def api(xat_client): return InventoryAPI(client=xat_client)`.
  - External `conftest.py` fixture mode: `api_fixture` only (e.g. `"order_api"`). Injects the team's existing pytest fixture directly into every generated test function.
- Optional: `default_tags` (emitted as module-level `pytestmark = case_meta(tags=...)`).

Each case contains:

| Field | Meaning |
| --- | --- |
| `id` | Globally unique case ID (e.g. `C01`, `PB-ORD-001`) |
| `title` | Clear scenario intention |
| `kb_refs` | Nonempty list of **active** rule IDs from `knowledge/rules/` |
| `tags` | Optional list of tags mapped by `xat` to native `pytest.mark` (supports `-m "smoke and not negative"`) |
| `required_caps` | Exact subset of capability names this case needs (checked per-case!) |
| `status` | `"ready"` or `"blocked"` |
| `blocked_reason` | Empty for `ready`; concrete missing API/fact for `blocked` |
| `setup` | Setup calls `{cap, args, save_as?, cleanup?: {cap, args}}` (rendered to `cleanup.add(...)`); `[]` when `blocked` |
| `steps` | 1..12 steps `{op, contract?, req_patch?, args?, strict?, save_as?, expect_resp?, expect_state?}`; `[]` when `blocked` |

Variable interpolation inside `args`, `req_patch`, and assertions:
- `"$var"` references a saved variable from `setup` or an earlier step;
- `"$step.field"` accesses a response field;
- `"$ns:key"` expands to `<api_fixture>.scoped_id("key")` (per-test isolated namespace; identical keys within one case produce identical IDs);
- `"$OMIT"` inside `req_patch` removes a template field (`xat.OMIT`) for missing-required-field negative tests.

Contract strictness: `xat 0.8.0` validates both unknown keys AND scalar/structural types when `strict` is `true` (default). For negative type-mismatch tests (e.g. passing `"2"` or `true` to an `int` field), set `"strict": false`.

`expect_state` supports optional `wait_timeout` (seconds) + `wait_interval` to render `xat.wait_until(...)` (timeout raises `WaitTimeoutError` → `ASSERT_ERROR`).

## 3. Core Commands

```bash
# 1. Inspect knowledge changes vs main/HEAD and locate stale or uncovered playbooks
python workflow.py impact --base origin/main

# 2. Validate rules, per-case capabilities, and xat 0.8.0 strict contract patches
python workflow.py check

# 3. Render human-readable Markdown table for PR review
python workflow.py preview --base origin/main

# 4. Deterministically compile playbooks into pure pytest + xat scripts (committed for daily regression)
python workflow.py render
python workflow.py render --check   # CI drift guard

# 5. Execute directly via xatrun / pytest (zero workflow wrapper; all native pytest flags supported)
xatrun generated_tests -n 4 -m regression -o reports/xat.json --xat-junit reports/junit.xml
pytest generated_tests -n 4 -m "inventory and smoke" --xat-out reports/smoke.json

# 6. Post-execution delivery gate (checks drift, missing ready cases, blocked list, and five-state counts)
python workflow.py gate reports/xat.json --output reports/gate.json
python workflow.py gate reports/smoke.json --filtered   # subset pass check (keeps complete=false)

# 7. Built-in end-to-end verification (direct xat + gate on baseline & 3 seeded faults)
python workflow.py demo
```

Exit codes: `0` check/gate passed; `1` `gate` detected test failure, missing ready cases, or incomplete (`blocked`) delivery; `2` validation, contract, report format, or script drift error.
