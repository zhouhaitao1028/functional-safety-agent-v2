# 局部借鉴 LangChain：原生 Function Calling 自愈 + pydantic 结构化输出校验

## Context

当前项目是手写版 function calling：模型接触面已有 `tools` + `tool_calls` + `role=tool` 骨架（`AgentRuntime`/`ManagerRuntime`/意图识别），但存在四类手写缺口：

1. **结构化输出无 schema 强校验**：最终提案走 `_parse_proposal()` 裸 `json.loads` + 手写逐字段校验（`interface_intent.py _validate`、`manager_runtime.py _require_exact_inputs`、`dynamic_engine.py _validate_software_interface_contract`），三处风格各异、无统一错误格式
2. **自愈模式不统一**：意图识别校验失败用 `role=user` 回传纠错，`AgentRuntime` 用 `role=tool`，两套写法
3. **tool_calls 解析失败即中断**：`_parse_tool_call` 遇到坏 JSON arguments 直接抛错，没有回传自愈
4. **MCP 工具定义（已是完整 JSON Schema）没有转换复用**给模型 `tools` 参数

目标：pydantic 统一校验 + role=tool 自愈统一 + MCP→OpenAI 工具适配，**不引入 LangChain 依赖**，确定性边界（守护规则、SHA-256、证据锚点、审批流）全部保留。

用户已决策：范围 = 模型层 + 执行引擎全做；校验库 = pydantic；走 git feature 分支 `feat/native-fc-schema`。

## 实施步骤（全部在 feat 分支上进行）

### 阶段 1：pydantic 契约模块（新建，纯增量）

新建 `src/fs_agent_v2/contracts.py`：
- `InterfaceIntentModel`：字段 1:1 对照 `interface_intent.py _validate`（L180-259）的 9 个字段 + 4 组跨字段规则（`model_validator`）；enum 直接引用 `interface_intent.py` 的 OPERATIONS/INTERACTIONS/VERSION_ORDERINGS 常量（单一事实源）
- `WorkplanProposalModel`：对照 `config/schemas/workplan.schema.json` + `_require_exact_inputs`（结构部分）
- `InterfaceTaskResultModel`：按 operation 判别联合（generate/compare/analyze），对照 `dynamic_engine.py _validate_software_interface_contract`（L692-737）的结构校验部分
- `format_validation_error(exc) -> str`：ValidationError 压缩为「字段路径 + 期望 + 实际 + 修正指令」可读消息，截断前 5 条（防 token 膨胀）
- agent_id → pydantic 模型注册表；无注册模型的 agent 回退原 dict 不阻断

新建 `tests/test_contracts.py`。`pyproject.toml` 显式加 `pydantic>=2.7` 依赖。

### 阶段 2：模型层接入校验

- `orchestration/interface_intent.py`：`_validate` 重写为 `InterfaceIntentModel.model_validate` + `model_dump()`；strip/截断语义移入 `field_validator`；`_explicit_operation`/`_apply_explicit_operation` 守护规则**不动**
- `orchestration/manager_runtime.py`：`_require_exact_inputs` 拆两层——pydantic 校验结构，「inputs ID/type/location 逐字复制」仍由确定性代码用 `validation_context` 传入 expected 比对（语义不变）；automatic_executor 检查保留
- `orchestration/agent_runtime.py`：`_parse_proposal` 后按注册表校验

### 阶段 3：role=tool 自愈统一

- `interface_intent.py` L89-100：except 分支判断 `message` 含 `tool_calls` 时——先 append 该 assistant 消息（带 tool_calls），再 append `{"role":"tool","tool_call_id":...,"content":json({error,retryable,instruction})}`；纯 content 路径保持 `role=user`（协议要求 tool 消息必须挂 tool_call_id）
- `agent_runtime.py`/`manager_runtime.py`：`_parse_tool_call` 的 ModelError（arguments 非 JSON、缺 id）从「中断」改为捕获后回 role=tool 错误消息继续循环；proposal 校验失败（无 tool_call_id）回 role=user 纠错消息。均在现有 max 轮数内，超限仍抛 `ModelError` 走现有 state=failed UX

### 阶段 4：执行引擎结果契约收编

- `dynamic_engine.py` `_validate_software_interface_contract`：结构部分（compare 5 个非负 int、analyze 三组计数恒等式、generate 的 validation.passed/行数对账）迁入 `InterfaceTaskResultModel`；SHA-256、产物存在性、证据锚点等**领域校验保留为代码**且在 pydantic 校验之后执行——pydantic 只加固结构，不替代领域校验

### 阶段 5：MCP→OpenAI 工具适配器

新建 `src/fs_agent_v2/interface_tools/openai_adapter.py`：
- `mcp_to_openai_tool({name,description,inputSchema}) -> {"type":"function","function":{name,description,parameters}}`，丢弃 outputSchema；批量 `mcp_to_openai_tools`
- 消费方：`orchestration/tools.py AgentToolbox.definitions()` 在 agent.tools 含接口工具时经此注册，wire name 沿用现有 WIRE_NAMES 映射，动态引擎分发路径不变

### client.py response_format 取舍

**不加**。DeepSeek 的 json_object 会强制所有 content 为合法 JSON，与 tool_calls 共存行为不可靠；json_schema 不支持。结构可靠性交给 pydantic + 自愈循环。仅在 `complete()` 增加 `json_mode: bool = False` 形参（默认关、不发字段）留口，注释记录取舍。

## 关键文件

| 文件 | 动作 |
|---|---|
| `src/fs_agent_v2/contracts.py` | 新建 |
| `src/fs_agent_v2/interface_tools/openai_adapter.py` | 新建 |
| `src/fs_agent_v2/orchestration/interface_intent.py` | 改（校验替换 + role=tool） |
| `src/fs_agent_v2/orchestration/manager_runtime.py` | 改 |
| `src/fs_agent_v2/orchestration/agent_runtime.py` | 改 |
| `src/fs_agent_v2/orchestration/dynamic_engine.py` | 改 |
| `src/fs_agent_v2/orchestration/tools.py` | 改（接适配器） |
| `src/fs_agent_v2/model/client.py` | 改（json_mode 形参） |
| `pyproject.toml` | 改（pydantic 依赖） |
| `tests/test_contracts.py` 等 | 新建/调整 |

## 测试计划

- 新增 `tests/test_contracts.py`：每条跨字段规则一条用例 + 错误消息可读性断言
- 新增 `tests/test_openai_adapter.py`：转换形状 / 丢 outputSchema / enum 保留
- `tests/test_core.py` 追加：坏 JSON arguments → role=tool 自愈恢复；proposal 校验失败 → 重试后成功；超限 ModelError 文案不变
- `tests/test_interface_intent.py`：FakeIntentClient 断言补 role=tool 出现（改内部构造不改语义）
- **55 个现有测试语义全保**

## 风险

- `extra="forbid"` 拒绝真实模型多余字段 → 自愈循环兜底，需真 API 冒烟
- pydantic 错误消息过长致 token 膨胀 → format 截断前 5 条
- 守护规则语义漂移 → 守护仍是模型输出后的代码逻辑，测试断言不变

## 验证

1. `python -m pytest tests -q`：55 现有 + 新增全过
2. feature 分支 `feat/native-fc-schema` 上开发，完成后合回 main 并推送
3. 手动冒烟：`python run.py web` → 建项目 → 快任务发含「对比」关键词请求验证守护与 needs_input → 两份总览表实际对比 → 故意传错路径观察自愈日志 → 确认审计/产物 SHA-256 不变
