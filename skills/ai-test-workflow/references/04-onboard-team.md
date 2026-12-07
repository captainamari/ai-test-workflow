# Prompt 4 — Onboard a New Team (新团队接入指南 · xat 0.8.0 / pytest)

本工作流默认接入团队已具备两项基础设施：**Git 知识库**（可直接用内置 `knowledge/`，或通过 `--kb-dir` 挂载团队独立知识库）与 **Python 可测试性 API + `xat 0.8.0`（`pytest` + `pytest-xdist` + `pytest-timeout`）契约测试框架**。

新团队接入无需修改 `core/` 内核，按以下 5 步完成最小试点：

1. **选定 1 个目标业务模块与隔离测试环境**：明确测试范围、排除项及鉴权环境变量入口（凭证严禁写入知识库、剧本或生成代码）。
2. **接入契约源**：
   - REST/JSON 团队：按 `xat 0.8.0` `JsonTemplateProvider` 格式在 `knowledge/contracts/` 维护基准请求模板、`response_required` 与 `response_types`（支持嵌套路径与数组项 `data.items[].sku`）；
   - 大厂 Protobuf / Thrift 团队：参考 `xat` 仓库的 `examples/contract_onboarding/proto_provider_example.py`，实现 `ContractProvider` 按 `(module, api)` 拉取强类型 `Req` 并填充剧本 `req_patch`。
3. **封装 Python 可测试性 API（两种 pytest 原生方式任选其一）**：
   - **方式 A（零额外 `conftest.py`）**：参考 `examples/inventory_demo/api.py`，编写普通 Python 类接收 `xat_client` fixture，实现 `scoped_id()`、`validate_contract_response()` 和 `call_cap()`（映射底层 `cap_*` 方法），在剧本头部配置 `api_import` + `api_class`；
   - **方式 B（复用团队已有 `conftest.py`）**：在团队 `conftest.py` 定义业务 fixture（注入 `xat_client` / `xat_session_client`），在剧本头部直接声明 `"api_fixture": "<fixture_name>"`。
   - 将所有可用与缺失能力登记到 `knowledge/capabilities.json`（未实现能力标 `"available": false`）。如需将失败报告送入外部云端 LLM，可在 `conftest.py` 注册 `xat.configure_http_redactor(fn)`。
4. **验证 1 正 1 负冒烟闭环**：先整理 2–3 条核心规则到 `knowledge/rules/`，生成包含 1 条正向成功 + 1 条明确业务拒绝的剧本，经人工审核后执行 `python workflow.py render`，直接运行 `xatrun generated_tests -n 2 -o reports/smoke.json`（或 `pytest generated_tests -n 2 --xat-out reports/smoke.json`），再用 `python workflow.py gate reports/smoke.json` 校验门禁，核实请求真正抵达目标测试服务、资源通过 `cleanup` 逆序清理、失败报告含五态归因与 `http_exchanges`。
5. **接入 PR 门禁与每日定时回归**：复用 `.github/workflows/ci.yml`：
   - PR 门禁运行 `workflow.py check` + `workflow.py render --check`；
   - 每日定时回归直接调度 `xatrun generated_tests -n 4 -m regression -o reports/daily-xat.json --xat-junit reports/daily-junit.xml`（或等价原生 `pytest` 命令），执行后接入 `python workflow.py gate reports/daily-xat.json` 把守交付门禁（拦截漏跑与 `blocked`），失败报告交给 Prompt 3 诊断并反哺 `knowledge/pitfalls.md`。
