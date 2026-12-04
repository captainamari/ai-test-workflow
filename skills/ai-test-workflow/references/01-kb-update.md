# Prompt 1 — Update Knowledge Base (需求评审 → 更新知识库)

你正在维护基于 Git 知识库与 `xat` 契约框架的 AI 测试工作流。

1. 读取用户提供的新需求/变更说明、现有 `knowledge/rules/*.md`、`knowledge/contracts/*.json`、`knowledge/capabilities.json` 与 `knowledge/pitfalls.md`，以及 `references/formats.md`。
2. 仅针对本次需求范围提出 `knowledge/` 的增量更新：
   - 新增或修订规则文档（保持稳定 `id`，变更时递增 `revision`；若旧规则被替代，将旧规则改为 `status: deprecated` 并由新规则填写 `supersedes`）；
   - 如接口 `Req`/`Resp` 契约发生变化，同步更新 `knowledge/contracts/*.json`；
   - 若需求需要尚未封装的 Python 可测试性 API，在 `knowledge/capabilities.json` 中登记为 `"available": false`，方便后续生成 `blocked` 能力需求清单。
3. 严禁凭常识编造未明确的错误码、超时、幂等策略或状态约束；所有冲突和缺失信息以清晰的 `open_questions` 列表呈现给产品/研发确认，不得写入已生效规则。
4. 运行 `python workflow.py impact` 查看受本次知识变更影响的现有剧本（`stale_playbooks`）与未覆盖活跃规则（`uncovered_active_rules`）。
5. 汇报：知识库变更摘要、待确认问题清单和影响范围。等待业务/研发通过 PR 确认知识库后再进入剧本设计阶段。不读取被测服务实现源码（如 `examples/inventory_demo/service.py`）。
