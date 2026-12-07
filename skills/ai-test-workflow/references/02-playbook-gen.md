# Prompt 2 — Incremental Playbook Design (知识库变更 → 增量剧本设计)

你正在维护基于 Git 知识库与 `xat` 契约框架的 AI 测试工作流。

1. 先运行 `python workflow.py impact`（必要时指定 `--base`），明确本次需要新增或更新的 `uncovered_active_rules` 与 `stale_playbooks`。
2. 完整读取相关 `knowledge/rules/*.md`、`knowledge/contracts/*.json`、`knowledge/capabilities.json`，以及**强制通读 `knowledge/pitfalls.md`**，确保不重复踩过往排查沉淀的坑。
3. 仅增量新增或更新 `playbooks/*.json` 中受影响的用例（保持含义不变的用例 `id` 稳定）：
   - 覆盖正向成功、边界条件、负向非法输入和需求明确规定的幂等/重复提交场景；
   - 在 `req_patch` 中只填差异业务字段；需要验证缺必填项时使用 `"$OMIT"`，需要绕过客户端类型检查验证服务端参数校验时设 `"strict": false`；
   - 既要断言 `expect_resp`（响应码与关键字段），也要按业务规则在 `expect_state` 中断言真实状态与无脏写入副作用（异步最终一致性场景配置 `wait_timeout`）；
   - 按单条用例真实需要填写 `required_caps`；若某项 Python 可测试性 API 尚未就绪（`available: false`），将受影响用例标记为 `status: "blocked"` 并写明具体缺口，绝不编造 API 或用 skip 隐藏。
4. 预期必须完全由知识库规则独立推导，严禁先跑被测服务再反填预期，严禁读取本地演示服务实现源码。
5. 运行 `python workflow.py check`（若报错最多做 2 次局部修复），再运行 `python workflow.py preview` 输出人类可读的 Markdown 评审表。
6. 停止在 PR 人工剧本评审处：提交可读评审表、新增/变更用例列表和 `blocked` 能力需求清单，待人工确认后再执行 `workflow.py render`、直接调用 `xatrun generated_tests -o reports/xat.json` 执行，并用 `workflow.py gate reports/xat.json` 验收交付门禁。
