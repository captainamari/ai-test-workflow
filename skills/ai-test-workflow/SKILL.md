---
name: ai-test-workflow
description: Git-native, knowledge-driven AI test workflow paired with xat 0.8.0 (pytest + pytest-xdist + pytest-timeout). Use for updating business knowledge rules, incrementally designing reviewable playbooks, rendering pure pytest regression scripts, diagnosing failures with xat schema_version=3 five-state reports, and feeding root causes back into the knowledge base.
---

# AI Test Workflow (V2 — Git Knowledge + xat 0.8.0 / pytest)

Work from the repository root containing `workflow.py`. The workflow assumes two lightweight foundations:

1. **Git Knowledge Base** (`knowledge/` by default, or an external `--kb-dir`): active rules (`rules/*.md`), shared `xat` JSON contracts (`contracts/*.json`, supporting `response_required`/`response_types`), Python testability capabilities (`capabilities.json`), and lessons learned (`pitfalls.md`).
2. **Contract Test Framework (`xat >= 0.8.0`)**: pytest11 plugin built on `pytest` + `pytest-xdist` + `pytest-timeout`, providing `JsonTemplateProvider` / `ContractProvider`, `@case_meta` (mapped to native `pytest.mark`), built-in `xat_client` & `cleanup` fixtures, `wait_until`, five-state responsibility attribution (`SUCCESS` / `ASSERT_ERROR` / `CONNECT_ERROR` / `SCRIPT_ERROR` / `SYSTEM_ERROR`), raw failure HTTP capture (with optional `configure_http_redactor`), `schema_version=3` JSON reports, and JUnit XML.

Read [formats.md](references/formats.md) for artifact structure and commands, then choose the stage matching the request:

- **Requirement review → Knowledge Base update**: read [01-kb-update.md](references/01-kb-update.md). Update `knowledge/rules/` and `knowledge/contracts/`, surface conflicts as open questions, and run `workflow.py impact`.
- **Knowledge diff → Incremental Playbooks**: read [02-playbook-gen.md](references/02-playbook-gen.md). Run `workflow.py impact`, read `knowledge/pitfalls.md`, update only affected/new cases in `playbooks/*.json`, run `workflow.py check` and `workflow.py preview`, and stop for human PR review.
- **Approved Playbooks → Regression Scripts, Direct Execution & Delivery Gate**: run `workflow.py render` (commit updated `generated_tests/test_*.py` for daily regression), execute directly with `xatrun generated_tests -o reports/xat.json` (or native `pytest generated_tests --xat-out reports/xat.json`), and verify delivery completeness with `workflow.py gate reports/xat.json` (`--filtered` for smoke subsets). CI guards drift with `workflow.py render --check`.
- **Execution / Daily Regression Failure → Diagnose & Learn**: read [03-diagnose-and-learn.md](references/03-diagnose-and-learn.md). Consume `xat` `schema_version=3` JSON reports (`state`, `issues[].code`, `meta.playbook_id`, `meta.kb_refs`, `http_exchanges`). Never change an expectation to fit a buggy implementation. Whenever root cause is a playbook/expectation gap, produce **both** the playbook fix AND a `knowledge/rules/` or `knowledge/pitfalls.md` update so the mistake does not recur.
- **New Team Onboarding**: read [04-onboard-team.md](references/04-onboard-team.md) to connect a team's Python testability APIs (via `api_import`+`api_class` or `conftest.py` `api_fixture`) and contract source (`JsonTemplateProvider` / OpenAPI / Protobuf).

## Non-Negotiable Rules

- Never hand-edit files in `generated_tests/` — playbooks are the single source of truth; regenerate via `workflow.py render`.
- Never invent capabilities or hide missing testability APIs with `skip`. Keep affected cases `blocked` with explicit `blocked_reason` and `required_caps` so devs receive an actionable capability gap list.
- For generation quality evaluation, do not read `examples/inventory_demo/service.py` before producing rules and playbooks.
- Limit automatic targeted check repairs to at most two attempts, then report exact errors to the reviewer.
