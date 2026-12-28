# 项目目录结构标准化方案

日期：2026-12-28　版本：0.7.0

> 进度（2026-12-28）：**P0、P1 已全部完成**（含 skill 按 11 个 stage 目录嵌套归档、data/ 分层治理与 offline_io 迁出 inputs/）。
> 剩余为 P2 中期重构（app.py 继续瘦身、编排层去特例、CI/锁文件等）。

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
│   ├── agents/                 # agent 定义与注册（registry.find_skill_dir 支持 stage 嵌套）
│   ├── orchestration/          # 编排层
│   ├── tasks/                  # 【已落地】快任务执行器，一任务一文件
│   │   ├── __init__.py         #   TASK_EXECUTORS 注册表 + load_quick_tasks 配置校验
│   │   ├── common.py           #   共享：路径解析/总览表判定/deepseek_client/TaskContext
│   │   ├── interface_generation.py
│   │   └── ssr_requirement_rewrite.py
│   ├── interface_tools/
│   ├── knowledge/
│   ├── model/
│   ├── storage/
│   └── web/
│       ├── app.py              # 只做 HTTP 端点装配与分发（2473 → 1083 行）
│       └── static/
├── frontend/                   # 前端（不动）
├── config/
│   ├── .env / .env.example     # 【已落地】密钥归一：FS_AGENT_DEFAULT_* 默认凭证 + agent 级覆盖
│   ├── agents/                 # *.json 自动扫描（已是标准）
│   ├── stages/
│   ├── tasks/                  # 【已落地】quick_tasks.json（含 executor/channel 字段）
│   └── local/                  # 本机覆盖（gitignore，已不含明文密钥）
├── skills/                     # skill 包按 11 个 stage 目录归档
│   ├── stage-sw-safety-requirements/   # 环节 SKILL.md + 子任务技能（如 ssr-requirement-rewrite/）
│   ├── stage-sw-safety-analysis/       # 环节 SKILL.md + 子任务技能（如 fusa-software-interface-traceability/）
│   └── ...（共 11 个 stage-sw-* 目录）
├── schemas/                    # 输出契约 JSON Schema
├── knowledge/                  # 种子知识数据
├── knowledge_assets/           # 指南/模板文档
├── assets/                     # 受控默认模板
├── tests/
│   ├── conftest.py             # 【已落地】sys.path 收口
│   └── test_*.py
├── scripts/                    # 运维脚本
├── docs/                       # 全部文档（.trae/documents 已迁入）
├── inputs/                     # 【已落地】业务输入（版本化）
│   └── offline_io/             #   离线 Excel 数据区（从 data/ 迁出，git mv 保留历史）
└── data/                       # 【已落地】全部 gitignore，按生命周期分三层
    ├── state/                  # 运行时状态（删了可重建，但丢历史）
    │   ├── knowledge/          #   knowledge.db 索引
    │   ├── projects/           #   项目工作区
    │   └── wiki/               #   wiki 渲染缓存
    ├── bot/                    # 飞书机器人运行文件
    │   ├── bindings.json
    │   └── logs/
    └── cache/                  # 纯缓存（随时可删）
        ├── feishu_downloads/
        └── pytest/
```

## 三、调整方案（按优先级）

### P0 —— 低成本立即做（不改架构）✅ 已完成

1. **tests/conftest.py**：8 个测试文件头部的 `sys.path.insert` 已收口到一处；`tests/_tmp/` 残留已清理。
2. **pyproject.toml 补 dev 依赖**：已加 `[project.optional-dependencies] dev = ["pytest", "ruff"]` 与 ruff 配置。
3. **`.trae/documents/` 两份设计文档已迁入 docs/**。
4. **密钥归一**：明文 key 已迁到 `config/.env`（`FS_AGENT_DEFAULT_API_KEY/BASE_URL/MODEL`），`model_runtime.json` 只留非敏感默认值；registry 解析顺序为 agent 级环境变量 → `FS_AGENT_DEFAULT_*` → local json → agent 默认；包导入时自动加载 `config/.env`。

### P1 —— 新增快任务标准化（本次核心收益）✅ 已完成

5. **QUICK_TASKS 配置化**：已搬到 `config/tasks/quick_tasks.json`（含 `executor`/`channel` 字段），启动时 `load_quick_tasks` 加载校验。前端/feishu_bot 字面量清理留到 P2 随 app.py 拆分一起做（后端 `GET /api/quick-tasks` 早已就绪）。
6. **执行器迁出 web 层**：`src/fs_agent_v2/tasks/` 包已建立，`run_ssr_rewrite_flow`（工具循环、提示词、闲聊词表、文件搬运）迁入 `tasks/ssr_requirement_rewrite.py`，接口任务流迁入 `tasks/interface_generation.py`；app.py 只剩「读配置 → 查注册表 → 构造 TaskContext → 调执行器」，`if task_id == ...` 已消除（2473 → 1083 行）。
7. **task_id → 执行器绑定**已写进 quick_tasks.json 的 `executor` 字段，`tasks/__init__.py` 提供名称→函数注册表与配置校验。
8. **skill 按 stage 归档**（追加）：`fusa-software-interface-traceability` → `skills/stage-sw-safety-analysis/`，`ssr-requirement-rewrite` → `skills/stage-sw-safety-requirements/`；`registry.find_skill_dir` 统一解析（平铺优先、stage 子目录一级嵌套回退、跨 stage 重名报错），agent json 的 `skills` 声明无需改动。

### P2 —— 中期重构（排期做）

8. **app.py 拆分**：按域拆 `web/routes/`（projects / chat / quick_tasks / events / uploads），业务流全部下沉 tasks/ 与 service 层，app.py 瘦身为装配层。
9. **编排层去特例分支**：dynamic_engine/workplan/workflow_runtime 里按 agent.id 的 switch 改为在 agent json 上声明能力位（如 `"capabilities": ["matrix_filtered_generation"]`），引擎按能力位分支。
10. **数据目录治理** ✅ 已完成（2026-12-28）：`data/` 全目录 gitignore 并分三层——`state/`（knowledge.db、projects、wiki，可重建但丢历史）、`bot/`（bindings + logs）、`cache/`（feishu_downloads、pytest）；`data/offline_io/` 已 `git mv` 到 `inputs/offline_io/`（保留历史），版本化输入统一到 `inputs/` 与 `knowledge_assets/` 同级；清除了 6 个历史 demo/parity 测试残留目录。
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
   - 全局/阶段共享：`skills/<skill_id>/SKILL.md`（+ references/ + scripts/）；属于某个流程阶段的子任务技能放 `skills/stage-sw-<phase>/<skill_id>/`（如 SSR 改写归 stage-sw-safety-requirements），`find_skill_dir` 自动解析，**skill_id 全仓库唯一**（跨 stage 重名启动即报错）
   - agent 专属：`config/agents/<agent_id>/skills/<skill_id>/SKILL.md`，**放入即自动挂载**，同名覆盖全局
3. **配模型**（kind=llm 时）：agent json 的 `api` 块声明 `*_env` 变量名 → `config/.env` 与 `.env.example` 加 `FS_AGENT_<NAME>_API_KEY/BASE_URL/MODEL`；不配则回退 `config/local/model_runtime.json` 的 defaults。

### 4.2 按需

4. **声明输出契约**：`schemas/<name>.schema.json` + agent json 的 `output_schema` 指向它
5. **注册提案校验模型**（该 agent 要出结构化提案时）：`model_contracts.py` 的 `AGENT_PROPOSAL_MODELS` 加一行
6. **挂进环节链**（属于某流程环节时）：`config/stages/<stage>.json` 登记 `agent_id`/`skill_id`
7. **新增快任务**（P1 已落地）：
   - `config/tasks/quick_tasks.json` 加一条（含 `agent_id`、`executor`、`channel`）
   - 若复用已有执行器（通用工具循环）——**零代码**
   - 若是新执行模式——`src/fs_agent_v2/tasks/<task_id>.py` 加一个执行器模块（签名 `run(context: TaskContext) -> dict`），注册进 `TASK_EXECUTORS`
8. **工具**：agent json 的 `tools` 只能引用 `orchestration/tools.py` 白名单里的 canonical 名；新工具在白名单注册一次即可全局复用

### 4.3 验证

9. `python run.py agents` 能列出新 agent、无 `references missing skill` 报错
10. `python -m pytest tests/test_core.py -q`（registry 行为）+ 相关测试全过
11. 真实发一次任务验证端到端

### 4.4 当前痛点 vs 标准化后

| 步骤 | 以前 | 现在（P1 已落地） |
|---|---|---|
| 快任务注册 | 改 app.py QUICK_TASKS + 写执行函数 + 改前端 + 改 feishu_bot | 加一行 json；前端/机器人字面量清理随 P2 收口 |
| 新执行能力 | 在 app.py 里写 500 行内联流 | tasks/ 下加一个模块 |
| agent 注册 | json 放入即注册（已是标准） | 不变 |
| skill 挂载 | 全局/局部双轨自动挂载 | 全局平铺 + stage 嵌套 + agent 局部，三轨统一解析 |
