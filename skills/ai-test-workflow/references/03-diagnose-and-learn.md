# Prompt 3 — Diagnose Failure & Feed Back to Knowledge Base (执行/每日回归失败 → 诊断与知识反哺)

你正在分析一次 `workflow.py run` 或每日定时回归（`xatrun generated_tests`）的失败报告。

1. 读取用户指定的 `xat` JSON v2 报告（以及对应的 `workflow-*.json`、`playbooks/*.json` 和 `knowledge/`）。
2. 利用 `xat 0.7.0` 报告中的结构化诊断信息逐条分析失败用例：
   - 查看 `case.state`（`ASSERT_ERROR` / `SCRIPT_ERROR` / `TIMEOUT_ERROR` / `SYSTEM_ERROR`）；
   - 查看 `case.meta.playbook_id` 与 `case.meta.kb_refs`，精准定位对应的剧本与知识库规则；
   - 查看 `case.http_exchanges`（已自动脱敏的真实请求参数与服务端响应体）以及 `case.issues` 堆栈。
3. 将每条失败严谨归类为以下之一（证据不足保持“待确认”，不靠异常名猜测）：
   - **系统真 Bug（业务行为与知识库规则不符）**：整理最小复现参数、脱敏请求/响应证据与违反的 `kb_refs`，用于提交缺陷单；**严禁修改剧本预期去迁就错误实现**。
   - **旧剧本因需求变更过期**：确认知识库已更新但剧本未同步，给出受影响的剧本补丁。
   - **剧本逻辑或预期推导错误 / 隐含业务约定缺失**：**必须同时给出两份联动修改**：
     1. 修正对应 `playbooks/*.json` 用例；
     2. **反哺更新知识库**：在 `knowledge/rules/` 补充清晰语义，或在 `knowledge/pitfalls.md` 追加一条新的 `## PIT-NNN: ...` 避坑条目，确保后续生成不再重犯同一错误。
   - **测试环境 / 能力缺口 / 清理失败**：说明环境、依赖或 `cap_*` 可测试性 API 问题。
4. 严禁直接手工修改 `generated_tests/test_*.py`；所有剧本修复后必须走标准闭环：`python workflow.py check` → `python workflow.py preview`（人工确认）→ `python workflow.py render` → 重新执行验证。
5. 汇报结果时必须同时列出 `passed / failed / blocked`，不把部分通过或跳过的运行表述为完整通过。
