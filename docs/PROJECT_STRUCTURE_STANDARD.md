# 项目目录结构标准化方案

日期：2026-12-28　版本：0.7.0

## 一、现状评估

**骨架是合格的**：src-layout + pyproject.toml + 独立 tests/ + 集中 config/，符合标准 Python 项目外形。Agent/Skill 的「配置文件放入即注册」机制设计得不错——`config/agents/*.json` 由 [registry.py](../src/fs_agent_v2/agents/registry.py#L186-L206) 目录扫描自动注册，新增 agent 不需要改任何 Python 代码。

**主要差距集中在四点**：

| # | 问题 | 位置 | 影响 |
|---|---|---|---|
| 1 | 业务逻辑沉在 Web 层 | web/app.py 2473 行，含 SSR 整个执行流（约 500 行：工具循环、提示词、闲聊词表、文件搬运）+ QUICK_TASKS 写死 + `if task_id == ...` 分发 | 新增快任务必须改 web 层，改一处动全身 |
| 2 | agent_id 特例分支散布 | dynamic_engine.py L84/86/259/321、workplan.py L112/169、workflow_runtime.py L229/236 按 agent.id 字符串 switch 行为 | 「配置即可扩展」名不副实 |
| 3 | 同一字面量抄多份 | task_id/agent_id 在 app.py、feishu_bot.py、前端 App.tsx/Welcome.tsx/Conversation.tsx 各写一份 | 新增任务要改 5+ 个文件 |
| 4 | 运行时数据与仓库混放 | data/ 同时装 SQLite、日志、demo 产物、pytest 缓存；data/offline_io/ 业务 Excel 被 git 强制入库；tests/_tmp/ 残留 | 仓库越滚越大，环境不可复现 |

次要问题：两套 skill 体系并存（AgentRegistry vs StageCatalog）、测试无 conftest.py（每文件手写 sys.path hack）、pytest 未声明进依赖、config/local/model_runtime.json 含明文 key（仅靠 gitignore 兜底）、无 CI/lint/锁文件、前端构建产物提交入库。

## 二、目标目录结构（标准 Python 项目）

```
functional-safety-agent-v2/
├── pyproject.toml              # 构建 + 依赖（含 dev 组）
├── README.md
├── LICENSE
├── run.py                      # 统一入口（保留）
├── src/fs_agent_v2/            # 包源码（不动）
│   ├── cli.py
│   ├── agents/                 # agent 定义与注册
│   ├── orchestration/          # 编排层
│   ├── tasks/                  # 【新增】快任务执行器，一任务一文件
│   │   ├── __init__.py         #   TASK_EXECUTORS 注册表（从配置读，不写死）
│   │   ├── interface_generation.py
│   │   └── ssr_requirement_rewrite.py   # 从 app.py 迁出的 500 行
│   ├── interface_tools/
│   ├── knowledge/
│   ├── model/
│   ├── storage/
│   └── web/
│       ├── app.py              # 只做 HTTP 端点装配，目标 <800 行
│       └── static/
├── frontend/                   # 前端（不动）
├── config/
│   ├── .env / .env.example
│   ├── agents/                 # *.json 自动扫描（已是标准）
│   ├── stages/
│   ├── tasks/                  # 【新增】quick_tasks.json，替代 app.py 里写死的 QUICK_TASKS
│   └── local/                  # 本机覆盖（gitignore）
├── skills/                     # 全局共享 skill 包
├── schemas/                    # 输出契约 JSON Schema
├── knowledge/                  # 种子知识数据
├── knowledge_assets/           # 指南/模板文档
├── assets/                     # 受控默认模板
├── tests/
│   ├── conftest.py             # 【新增】sys.path 与共享 fixture 收口
│   └── test_*.py
├── scripts/                    # 运维脚本
├── docs/                       # 全部文档（.trae/documents 迁入）
└── data/                       # 【gitignore 全目录，按需反排除】
    ├── projects/               # 运行时工作区（不入库）
    ├── offline_io/             # 业务输入 Excel（当前强制入库，见 §三-P2）
    └── ...
```

## 三、调整方案（按优先级）

### P0 —— 低成本立即做（不改架构）

1. **tests/conftest.py**：把 8 个测试文件头部的 `sys.path.insert` 收口到一处；清理 `tests/_tmp/` 残留。
2. **pyproject.toml 补 dev 依赖**：`[project.optional-dependencies] dev = ["pytest", "ruff"]`，并加 ruff 配置。
3. **`.trae/documents/` 两份设计文档迁入 docs/**，`.screenshots/` 加入 .gitignore。
4. **密钥归一**：`config/local/model_runtime.json` 里的明文 key 迁到 `config/.env`，model_runtime.json 只留非敏感默认值。

### P1 —— 新增快任务标准化（本次核心收益）

5. **QUICK_TASKS 配置化**：从 app.py 搬到 `config/tasks/quick_tasks.json`，启动时加载校验（字段同现状：id/title/description/agent_id/input_label/input_type/plan_approval/result_approval）。前端、feishu_bot 改为调 `GET /api/quick-tasks` 拿清单，删掉各处字面量拷贝。
6. **执行器迁出 web 层**：新建 `src/fs_agent_v2/tasks/` 包，`run_ssr_rewrite_flow` 及工具循环、提示词从 app.py 迁入 `tasks/ssr_requirement_rewrite.py`；app.py 只保留「读配置 → 查注册表 → 调执行器」的分发，消除 `if task_id == ...`。
7. **task_id → 执行器绑定写进 quick_tasks.json**（如 `"executor": "ssr_requirement_rewrite"`），`tasks/__init__.py` 提供名称→函数注册表，新增任务 = 加配置文件 + 加一个执行器模块，web 层零改动。

### P2 —— 中期重构（排期做）

8. **app.py 拆分**：按域拆 `web/routes/`（projects / chat / quick_tasks / events / uploads），业务流全部下沉 tasks/ 与 service 层，app.py 瘦身为装配层。
9. **编排层去特例分支**：dynamic_engine/workplan/workflow_runtime 里按 agent.id 的 switch 改为在 agent json 上声明能力位（如 `"capabilities": ["matrix_filtered_generation"]`），引擎按能力位分支。
10. **数据目录治理**：`data/` 全目录 gitignore，仅 `data/offline_io/` 反排除（业务输入确需版本化时）；或把 offline_io 迁到 `assets/offline_io/` 与模板同级，data/ 纯运行时。需要团队先确认业务 Excel 的版本化诉求。
11. **两套 skill 体系统一**：StageCatalog 的环节 skill 与 AgentRegistry 的 agent skill 明确边界（环节链 = 流程知识，agent skill = 执行能力），文档写清各自挂载规则，长期可考虑合并挂载入口。
12. **工程化补齐**：GitHub Actions（或内部 CI）跑 pytest + ruff；uv.lock 或 requirements 锁版本；前端 dist 从仓库剔除（部署时构建），或保留但写入贡献规范说明原因。

## 四、新增子 Agent 标准流程（Checklist）

> 目标：**纯 LLM 子 agent 零代码新增**；需要新执行能力的快任务只加一个文件。

### 4.1 必做（3 步）

1. **写 agent 定义**：`config/agents/<agent_id>.json`
   - 必填：`id`、`title`、`role`（engineer/validator/manager）、`kind`（llm/deterministic/hybrid）、`business`、`consumes`、`produces`
   - 可选：`optional_consumes`、`output_schema`（指向 schemas/ 下契约）、`knowledge_scopes`、`skills`、`tools`、`deterministic_checks`、`approval_required`、`api`
   - 命名：`<agent_id>` 用 snake_case；skill_id 用 `[a-z0-9-]{1,64}`（非法名启动即报错）
   - **禁止在 json 里写明文密钥**（registry 会拒绝）
2. **放 skill 包**（按需二选一或并用）：
   - 全局共享：`skills/<skill_id>/SKILL.md`（+ references/ + scripts/），在 agent json 的 `skills` 字段声明
   - agent 专属：`config/agents/<agent_id>/skills/<skill_id>/SKILL.md`，**放入即自动挂载**，同名覆盖全局
3. **配模型**（kind=llm 时）：agent json 的 `api` 块声明 `*_env` 变量名 → `config/.env` 与 `.env.example` 加 `FS_AGENT_<NAME>_API_KEY/BASE_URL/MODEL`；不配则回退 `config/local/model_runtime.json` 的 defaults。

### 4.2 按需

4. **声明输出契约**：`schemas/<name>.schema.json` + agent json 的 `output_schema` 指向它
5. **注册提案校验模型**（该 agent 要出结构化提案时）：`model_contracts.py` 的 `AGENT_PROPOSAL_MODELS` 加一行
6. **挂进环节链**（属于某流程环节时）：`config/stages/<stage>.json` 登记 `agent_id`/`skill_id`
7. **新增快任务**（P1 完成后）：
   - `config/tasks/quick_tasks.json` 加一条（含 `agent_id` 与 `executor`）
   - 若复用已有执行器（通用工具循环）——**零代码**
   - 若是新执行模式——`src/fs_agent_v2/tasks/<task_id>.py` 加一个执行器模块，注册进 `TASK_EXECUTORS`
8. **工具**：agent json 的 `tools` 只能引用 `orchestration/tools.py` 白名单里的 canonical 名；新工具在白名单注册一次即可全局复用

### 4.3 验证

9. `python run.py agents` 能列出新 agent、无 `references missing skill` 报错
10. `python -m pytest tests/test_core.py -q`（registry 行为）+ 相关测试全过
11. 真实发一次任务验证端到端

### 4.4 当前痛点 vs 标准化后

| 步骤 | 现在 | 标准化后（P1 完成） |
|---|---|---|
| 快任务注册 | 改 app.py QUICK_TASKS + 写执行函数 + 改前端 + 改 feishu_bot | 加一行 json，前端/机器人自动感知 |
| 新执行能力 | 在 app.py 里写 500 行内联流 | tasks/ 下加一个模块 |
| agent 注册 | json 放入即注册（已是标准） | 不变 |
| skill 挂载 | 全局/局部双轨自动挂载（已是标准） | 不变 |
