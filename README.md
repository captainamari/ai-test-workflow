# AI Test Workflow (V2)

基于 **Git 知识库** 与 **[`xat` 0.8.0](https://github.com/captainamari/xat)（`pytest` + `pytest-xdist` + `pytest-timeout` 底座）** 的 AI 测试编排工作流：需求评审后维护结构化知识库，AI 依据知识变更与历史避坑库增量生成可审阅的通用测试剧本，经人工 PR 审核后确定性批量编译为**纯函数式 `pytest` + `xat` 回归脚本**；**执行期完全交由 `xatrun` / 原生 `pytest` 直接运行（不做二次执行包装）**，执行后通过 `workflow.py gate` 结合剧本 `blocked` 清单与防漂移校验把守交付门禁，失败时消费 `xat` `schema_version=3` 新五态诊断报告快速定责并反哺沉淀回知识库。

需要 Python 3.11+ 与 `xat >= 0.8.0`（工作流核心 `core/` 仅依赖 Python 标准库与 `xat`）。

## 整体架构（两仓清晰分层，零冗余包装）

- **`ai-test-workflow` 只做「执行前编排 + 执行后交付门禁」**：`impact` → `check` → `preview` → `render [--check]` → `gate <xat.json>`。
- **`xat 0.8.0` 直接负责「执行期」**：`xatrun generated_tests` 或原生 `pytest generated_tests` 直接运行生成脚本，完整保留所有 `pytest` 参数生态（`-n` / `-m` / `-k` / `-t` / `--lf` / `--pdb` 等），不再在 `workflow.py` 中重复包一层 `run`。

```text
Git 知识库 (knowledge/，支持 --kb-dir 指向外部独立知识库)
  ├── rules/*.md          带稳定 ID / scope / status 的业务规则
  ├── contracts/*.json    与 xat.JsonTemplateProvider 共享同一契约格式（含 response_types）
  ├── capabilities.json   研发在 Python 层封装的可测试性 API 清单
  └── pitfalls.md         执行失败排查反哺沉淀的避坑经验库
          │
          ▼  ① workflow.py impact  (git diff 算出新增规则与 STALE 剧本)
          ▼  ② AI 按 Skill 增量生成/更新通用剧本 (playbooks/*.json)
          ▼  ③ workflow.py check + preview → 人工 Git PR 审剧本
          ▼  ④ workflow.py render  → 批量编译纯函数式 pytest + xat 脚本 (generated_tests/)
          │      (CI 用 workflow.py render --check 防生成代码手改漂移)
          ▼  ⑤ 直接由 xat 执行（验收 & 每日定时回归，零工作流执行包装）：
          │      xatrun generated_tests -n 4 -m regression -o reports/xat.json --xat-junit reports/junit.xml
          ▼  ⑥ workflow.py gate reports/xat.json（交付门禁：防漂移 + 防漏跑 + blocked 不算完整通过）
          │
     通过 (complete=true) → 验收与回归完成
     失败 / blocked → 消费 xat schema_version=3 五态报告 (state + meta.kb_refs + http_exchanges)
            ├─ ASSERT_ERROR  → 服务端真 Bug（提缺陷单）或剧本预期错（修剧本 + ★反哺 knowledge/★）
            ├─ CONNECT_ERROR → 测试环境 / 网络 / HTTP 超时故障（排查环境或重试）
            ├─ SCRIPT_ERROR  → 可测试性 API / 契约模板 / 剧本构造缺陷
            └─ SYSTEM_ERROR  → xdist Worker 崩溃 / CI 基础设施故障
```

## 快速开始

### 1. 安装依赖（配套 `xat` 0.8.0 / `pytest-xat`）

```bash
# 本地联调（xat 已切至 v0.8.0 / pytest-xat 分支）
python -m pip install -e ../xat
# 或直接从 GitHub 安装 v0.8.0 tag：
python -m pip install "git+https://github.com/captainamari/xat.git@v0.8.0"
```

### 2. 运行端到端自证演示与回归测试

```bash
python workflow.py demo
python -m unittest test_workflow -v
```

`demo` 启动本地隔离演示服务（[examples/inventory_demo/service.py](examples/inventory_demo/service.py)），直接调用 `xat 0.8.0`（`pytest-xdist` 并发）执行 11 条由剧本生成的纯函数式 pytest 回归测试（含多商品幂等冲突 `C11`），再由 `workflow.py gate` 门禁验收基线与 3 种业务缺陷注入（`reject-writes`、`double-reserve`、`missing-record`），自动核验：
1. 基线 11/11 完整通过（`status="passed"` 且 `complete=true`）；
2. 3 种缺陷全部归类为 `ASSERT_ERROR`（`connect_error == script_error == system_error == 0`）；
3. 每条失败用例的 `schema_version=3` JSON 报告均附带 `@case_meta`（`playbook_id`、`kb_refs`）及 `http_exchanges` 现场抓包。

## 日常研发与 AI 协作命令

```bash
# 1. 知识库更新后，基于 git diff 找出未覆盖规则与过期(STALE)剧本
python workflow.py impact --base origin/main

# 2. 按最新知识库、单用例级能力清单与 xat 0.8.0 强类型契约校验剧本
python workflow.py check

# 3. 输出人类可读的 PR Markdown 评审表
python workflow.py preview --base origin/main

# 4. 确定性编译为纯函数式 pytest + xat 回归脚本（入库供每日定时回归）
python workflow.py render
python workflow.py render --check   # CI 门禁：确保入库脚本与剧本 100% 一致

# 5. 执行期直接用 xatrun 或原生 pytest（零封装，透传全部 pytest 参数）
WORKFLOW_DEMO_URL=http://127.0.0.1:8080 xatrun generated_tests -n 4 -m regression -o reports/xat.json --xat-junit reports/junit.xml
WORKFLOW_DEMO_URL=http://127.0.0.1:8080 pytest generated_tests -n 4 -m "smoke and not negative" --xat-out reports/smoke.json

# 6. 执行后交付门禁：校验无漂移、无漏跑、无 blocked、五态全通过
python workflow.py gate reports/xat.json --output reports/gate.json
# 若为子集冒烟运行，显式加 --filtered（只验收子集通过，但明确保持 complete=false）
python workflow.py gate reports/smoke.json --filtered
```

- `workflow.py` 返回码约定：`0` 校验/门禁通过；`1` `gate` 检测到用例失败、漏跑 ready 用例或存在 `blocked` 未完整交付；`2` 知识库/剧本/契约/报告格式错误或生成脚本发生手改漂移。
- 如接入团队已有独立 Git 知识库，可通过全局参数指定目录：`python workflow.py --kb-dir /path/to/team-kb check`。
- 如需把失败报告发送给云端外部 LLM 做诊断，可在团队 `conftest.py` 中调用 `xat.configure_http_redactor(fn)` 按需脱敏敏感请求头/字段。

## 新团队接入（无需修改 `core/` 内核）

1. 将目标业务规则、接口契约（`xat.JsonTemplateProvider` 格式，支持嵌套路径与 `response_types`；大厂 Protobuf/IDL 团队可参考 `xat` 的 `proto_provider_example.py`）和可测试性能力清单维护到 `knowledge/`；
2. 参考 [examples/inventory_demo/api.py](examples/inventory_demo/api.py)，封装接收 `xat_client` 的 Python 可测试性 API 类（通过剧本 `api_import` + `api_class` 注入，或直接在团队 `conftest.py` 定义 fixture 并在剧本声明 `api_fixture`）；清理资源统一走 `xat` 内置 `cleanup` fixture（LIFO 逆序执行）；
3. 配合 [skills/ai-test-workflow/SKILL.md](skills/ai-test-workflow/SKILL.md) 与 4 份闭环 Prompt（`01-kb-update.md` → `02-playbook-gen.md` → `03-diagnose-and-learn.md` → `04-onboard-team.md`）持续迭代；
4. 复用 [.github/workflows/ci.yml](.github/workflows/ci.yml) 接通 PR 门禁（`check` + `render --check`）与每日定时回归（`xatrun` + `workflow.py gate`）。

## 目录结构

- `core/`：完全业务无关的工作流内核（`kb.py`、`playbook.py`、`preview.py`、`render.py`、`gate.py`）。
- `knowledge/`：内置 Git 知识库（`rules/`、`contracts/`、`capabilities.json`、`pitfalls.md`）。
- `playbooks/`：业务无关的通用测试剧本（测试逻辑唯一真源）。
- `generated_tests/`：由剧本确定性生成的纯函数式 `pytest` + `xat` 回归脚本（直接交由 `xatrun` / `pytest` 执行及每日回归）。
- `examples/inventory_demo/`：最小演示服务与基于 `xat_client` 的 Python 可测试性 API 参考实现。
- `skills/ai-test-workflow/`：可复用的 Agent Skill 与 4 份闭环 Prompt。
- `docs/architecture.html`：离线可打开的静态 V2 两仓协同架构图与全链路闭环流程图。
- `.github/workflows/ci.yml`：PR 门禁与每日定时回归流水线样板。
- `pyproject.toml`：pytest 路径与扫描配置。
- `workflow.py`：精简 CLI 入口（只做执行前编排与执行后交付门禁，不重复包装 `xatrun`）。
- `test_workflow.py`：工作流核心不变量、直接 `xat` 执行 + `gate` 门禁与多域可迁移性回归测试。
