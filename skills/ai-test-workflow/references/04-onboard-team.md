# Prompt 4 — Onboard a New Team (新团队接入指南)

本工作流默认接入团队已具备两项基础设施：**Git 知识库**（可直接用内置 `knowledge/`，或通过 `--kb-dir` 挂载团队独立知识库）与 **Python 可测试性 API + `xat` 契约测试框架**。

新团队接入无需修改 `core/` 内核，按以下 5 步完成最小试点：

1. **选定 1 个目标业务模块与隔离测试环境**：明确测试范围、排除项及鉴权环境变量入口（凭证严禁写入知识库、剧本或生成代码）。
2. **接入契约源**：
   - REST/JSON 团队：按 `xat.JsonTemplateProvider` 格式在 `knowledge/contracts/` 维护基准请求模板与响应必填字段；
   - 大厂 Protobuf / Thrift 团队：参考 `xat` 仓库的 `examples/contract_onboarding/proto_provider_example.py`，在业务基类中实现 `ContractProvider` 按 `(module, api)` 拉取强类型 `Req` 并填充剧本 `req_patch`。
3. **封装 Python 可测试性 API 基类**：参考 `examples/inventory_demo/api.py`，继承 `xat.BaseCase`，实现 `scoped_id()`、`validate_contract_response()` 和 `call_cap()`（将底层 C++/Go/Java/RPC/HTTP 构造、调用、状态观察与 `addCleanup` 清理封装为 `cap_*` 方法），并登记到 `knowledge/capabilities.json`。未实现的能力先标 `"available": false`。
4. **验证 1 正 1 负冒烟闭环**：先整理 2–3 条核心规则到 `knowledge/rules/`，生成包含 1 条正向成功 + 1 条明确业务拒绝的剧本，经人工审核后执行 `python workflow.py render` 与 `python workflow.py run -c 2`，核实请求真正抵达目标测试服务、脱敏日志生效、资源能清理。
5. **接入 PR 门禁与每日定时回归**：复用 `.github/workflows/ci.yml`：
   - PR 门禁运行 `workflow.py check` + `workflow.py render --check`；
   - 每日定时回归直接调度 `xatrun generated_tests -c 4 --redact-http --tag regression --json-report ... --junit-xml ...`，失败报告交给 Prompt 3 诊断并反哺 `knowledge/pitfalls.md`。
