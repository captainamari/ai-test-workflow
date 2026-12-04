# AI Test Workflow (V2)

基于 **Git 知识库** 与 **[`xat`](https://github.com/captainamari/xat) 契约测试框架** 的 AI 测试编排工作流：需求评审后维护结构化知识库，AI 依据知识变更与历史避坑库增量生成可审阅的通用测试剧本，经人工 PR 审核后确定性批量编译为标准 `xat` Python 回归脚本，直接入库每日定时回归；失败时消费 `xat` JSON v2 诊断报告（含 `@case_meta` 与脱敏 HTTP 现场）定位根因，并将剧本/预期问题反哺沉淀回知识库。

需要 Python 3.11+ 与 `xat >= 0.7.0`（核心工作流本身仅使用 Python 标准库）。

## 整体架构（两仓协同）

```text
Git 知识库 (knowledge/，支持 --kb-dir 指向外部独立知识库)
  ├── rules/*.md          带稳定 ID / scope / status 的业务规则
  ├── contracts/*.json    与 xat.JsonTemplateProvider 共享同一契约格式
  ├── capabilities.json   研发在 Python 层封装的可测试性 API 清单
  └── pitfalls.md         执行失败排查反哺沉淀的避坑经验库
          │
          ▼  ① workflow.py impact (git diff 算出新增规则与 stale 剧本)
          ▼  ② AI 按 Skill 增量生成/更新通用剧本 (playbooks/*.json)
          ▼  ③ workflow.py check + preview → 人工 Git PR 审剧本
          ▼  ④ workflow.py render → 批量生成标准 xat.BaseCase 脚本 (generated_tests/)
          │      (CI 用 workflow.py render --check 防生成代码手改漂移)
          ▼  ⑤ workflow.py run / 每日定时任务 xatrun generated_tests
          │
     通过 → 验收与回归完成
     失败 → 消费 xat JSON v2 报告 (state + meta.kb_refs + 脱敏 http_exchanges)
            ├─ 系统真 Bug → 输出脱敏证据提缺陷单
            └─ 剧本/预期错 → 修剧本 + ★反哺更新 knowledge/rules 或 pitfalls.md★
```

## 快速开始

### 1. 安装依赖（配套 `xat` 0.7.0+）

```bash
# 本地联调或从 GitHub 安装 xat
python -m pip install -e ../xat
# 或：python -m pip install "git+https://github.com/captainamari/xat.git"
```

### 2. 运行端到端自证演示与回归测试

```bash
python workflow.py demo
python -m unittest test_workflow -v
```

`demo` 启动本地隔离演示服务（[examples/inventory_demo/service.py](examples/inventory_demo/service.py)），通过 `xat` 并发执行 11 条由剧本生成的回归测试（含多商品幂等冲突 `C11`），再分别注入 3 种业务缺陷（`reject-writes`、`double-reserve`、`missing-record`），自动核验：
1. 基线 11/11 完整通过；
2. 3 种缺陷全部由 `ASSERT_ERROR` 检出（非脚本异常）；
3. 每条失败用例的 `xat` JSON v2 报告均附带 `@case_meta`（`playbook_id`、`kb_refs`）及已脱敏的 `http_exchanges`。

## 日常研发与 AI 协作命令

```bash
# 1. 知识库更新后，基于 git diff 找出未覆盖规则与过期(stale)剧本
python workflow.py impact --base origin/main

# 2. 按最新知识库、单用例级能力清单与 xat 契约校验剧本
python workflow.py check

# 3. 输出人类可读的 PR Markdown 评审表
python workflow.py preview --base origin/main

# 4. 确定性编译为标准 xat 回归脚本（入库供每日定时回归）
python workflow.py render
python workflow.py render --check   # CI 门禁：确保入库脚本与剧本 100% 一致

# 5. 通过 xat 并发执行并生成 JSON v2 + JUnit XML + 工作流汇总报告
WORKFLOW_DEMO_URL=http://127.0.0.1:8080 python workflow.py run -c 4
# 也可直接用 xatrun 跑每日定时回归（完全不耦合 AI 工作流）
WORKFLOW_DEMO_URL=http://127.0.0.1:8080 xatrun generated_tests -c 4 --redact-http --tag regression --junit-xml reports/junit.xml
```

- 返回码约定：`0` 完整通过；`1` 测试失败或存在 `blocked` 未完整交付；`2` 知识库/剧本/契约校验失败或生成脚本发生手改漂移。
- 如接入团队已有独立 Git 知识库，可通过全局参数指定目录：`python workflow.py --kb-dir /path/to/team-kb check`。

## 新团队接入（无需修改 `core/` 内核）

1. 将目标业务规则、接口契约（`xat.JsonTemplateProvider` 格式，大厂 Protobuf/IDL 团队可参考 `xat` 的 `proto_provider_example.py`）和可测试性能力清单维护到 `knowledge/`；
2. 参考 [examples/inventory_demo/api.py](examples/inventory_demo/api.py)，继承 `xat.BaseCase` 封装团队的 Python 可测试性 API（`cap_*` 方法与 `addCleanup`）；
3. 配合 [skills/ai-test-workflow/SKILL.md](skills/ai-test-workflow/SKILL.md) 与 4 份闭环 Prompt（`01-kb-update.md` → `02-playbook-gen.md` → `03-diagnose-and-learn.md` → `04-onboard-team.md`）持续迭代；
4. 复用 [.github/workflows/ci.yml](.github/workflows/ci.yml) 接通 PR 门禁（`check` + `render --check`）与每日定时回归。

## 目录结构

- `core/`：完全业务无关的工作流内核（`kb.py`、`playbook.py`、`preview.py`、`render.py`、`runner.py`）。
- `knowledge/`：内置 Git 知识库（`rules/`、`contracts/`、`capabilities.json`、`pitfalls.md`）。
- `playbooks/`：业务无关的通用测试剧本（测试逻辑唯一真源）。
- `generated_tests/`：由剧本确定性生成的 `xat.BaseCase` 回归脚本（直接入库跑每日回归）。
- `examples/inventory_demo/`：最小演示服务与基于 `xat.BaseCase` 的可测试性 API 参考实现。
- `skills/ai-test-workflow/`：可复用的 Agent Skill 与 4 份闭环 Prompt。
- `docs/architecture.html`：离线可打开的静态 V2 两仓协同架构图与全链路闭环流程图。
- `.github/workflows/ci.yml`：PR 门禁与每日定时回归流水线样板。
- `workflow.py`：精简 CLI 入口。
- `test_workflow.py`：工作流核心不变量与多域可迁移性回归测试。
