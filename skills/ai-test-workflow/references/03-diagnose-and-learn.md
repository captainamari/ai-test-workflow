# Prompt 3 — Diagnose Failure & Feed Back to Knowledge Base (执行/每日回归失败 → 五态诊断与知识反哺)

你正在分析一次 `workflow.py run` 或每日定时回归（`xatrun generated_tests` / `pytest generated_tests`）的失败报告。

1. 读取用户指定的 `xat` `schema_version=3` JSON 报告（以及对应的 `workflow-*.json`、`playbooks/*.json` 和 `knowledge/`）。
2. 利用 `xat 0.8.0` 按责任主体预分类的新五态与结构化现场逐条分析失败用例：
   - 查看 `case.state` 与 `case.issues[].code`：
     - **`ASSERT_ERROR`**（`assertion_failed` / `response_contract_error` / `wait_timeout` / `xpass`）→ 聚焦**服务端业务/契约 Bug** 或 **剧本预期推导错误**；
     - **`CONNECT_ERROR`**（`connection_error` / `ssl_error` / `http_timeout` / `http_hang_timeout`）→ **测试环境/网络/下游服务故障**，禁止为此修改剧本预期，建议排查环境或重试；
     - **`SCRIPT_ERROR`**（`request_contract_error` / `fixture_error` / `script_error` / `script_timeout`）→ **可测试性 API、契约模板或剧本构造缺陷**；
     - **`SYSTEM_ERROR`**（`worker_crash` / `interrupted` / `runner_error`）→ **CI / `pytest-xdist` 基础设施故障**。
   - 查看 `case.meta.playbook_id` 与 `case.meta.kb_refs`，精准定位对应的剧本与知识库规则；
   - 查看 `case.http_exchanges`（失败用例自动附带的最近 20 条 HTTP 请求参数与服务端响应体）以及 `case.issues[].traceback`。
   - 安全提醒：若该报告将发往外部非内网模型，请确认团队已在 `conftest.py` 挂载 `xat.configure_http_redactor(fn)` 或先完成敏感凭证脱敏。
3. 将每条失败严谨归类（证据不足保持“待确认”，不靠异常名猜测）：
   - **系统真 Bug（业务行为或响应契约与知识库不符）**：整理最小复现参数、请求/响应证据与违反的 `kb_refs`，用于提交缺陷单；**严禁修改剧本预期去迁就错误实现**。
   - **旧剧本因需求变更过期**：确认知识库已更新但剧本未同步，给出受影响的剧本补丁。
   - **剧本逻辑或预期推导错误 / 隐含业务约定缺失**：**必须同时给出两份联动修改**：
     1. 修正对应 `playbooks/*.json` 用例；
     2. **反哺更新知识库**：在 `knowledge/rules/` 补充清晰语义，或在 `knowledge/pitfalls.md` 追加一条新的 `## PIT-NNN: ...` 避坑条目，确保后续生成不再重犯同一错误。
   - **测试环境 / 网络 / 能力缺口 / 清理失败**：对应 `CONNECT_ERROR`、`SCRIPT_ERROR` 或 `SYSTEM_ERROR`，给出最小修复或环境排查建议。
4. 严禁直接手工修改 `generated_tests/test_*.py`；所有剧本修复后必须走标准闭环：`python workflow.py check` → `python workflow.py preview`（人工确认）→ `python workflow.py render` → 重新执行验证。
5. 汇报结果时必须列出五态计数（`passed / assert_error / connect_error / script_error / system_error / skipped`）与 `blocked` 清单，不把部分通过或跳过的运行表述为完整通过。
