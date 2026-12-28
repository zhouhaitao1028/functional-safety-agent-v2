# Functional Safety Agent V2 交付说明

# 变更历史

|日期|版本|修订人|修改内容概要|版本存档|
|---|---|---|---|---|
|20261209<br>|V2\.1|周海韬|初版。按“Manager 动态路由业务 Agent”重写内核：Manager 只生成 DAG 工作计划、不产出业务结论；每个 Engineer 只产出受 Schema 约束的结构化候选；计划与每份产物都要过人工确认门，审批绑定 SHA\-256；确定性计算（ASIL 查表、FTA 最小割集、追溯校验）不调用模型；新增 19 个 Agent 注册、三层记忆、软件接口总览表生成与对比、React 控制台。<br>公司指导手册与模板沿用上一版 V4\-1\.6\.1 的知识源。|[functional\-safety\-agent\-v2\_1\-slim\.zip](https://xfmkp6q7le.feishu.cn/file/YX73b98OXoxJpLxJZspc8A7Qn1g)<br>|
|20261224|V2\.2|周海韬|本轮更新打通了飞书端的完整使用体验，并新增 SSR 需求改写 Agent。现在在飞书里可以像和同事聊天一样干活：发一个 TSR 编号就能自动查上游原文、按最新规范改写成 SSR 并写入表格，写完自动校验、记台账；支持口语化、分条补充、指代上文等自然说法（比如先发条需求信息、再补一句「改写它」也能接得住）；问任务进度、问刚才用了什么方法，都能结合上下文如实回答，不再答非所问。同时修复了一批实测暴露的问题：表格文件更新版本号后系统认不出的问题、任务失败但提示「已完成」的问题、同一需求重复改写会写重复行的问题、粘贴长文本任务发不出去的问题，以及服务重启期间回复一大段报错代码的问题——现在出错都会用一句人话告诉你原因和怎么办。|待打包上传（源码目录 functional\-safety\-agent\-v2）<br>|

# 版本和评审管理

|日期|交付类型|版本|修订人|修改内容概要|产物链接|
|---|---|---|---|---|---|
|20261209|产物|V2\.1|周海韬|初版交付：本地 Python 单体服务 \+ 浏览器控制台，**新增** Manager 动态工作计划、并行 DAG 执行与租约、三层记忆、软件接口确定性引擎与 MCP 工具、飞书机器人适配；**移除** Docker、OpenClaw 与外部 agent CLI 依赖；**改进** 审批绑定 SHA\-256、产物可复核、知识默认只读已批准条目。<br>说明见本文档第 5 节“文件结构”。|[functional\-safety\-agent\-v2\_1\-slim\.zip](https://xfmkp6q7le.feishu.cn/file/YX73b98OXoxJpLxJZspc8A7Qn1g)|
|20261224|产物|V2\.2|周海韬|新增 SSR 需求改写 Agent（TSR 编号 → 自动取上游原文 → 按最新规范改写 → 写入表格 → 回读校验 → ChangeLog 记账）；飞书机器人支持直接对话、任务进度查询、飞书云文档链接读取，取消固定指令格式。用法见本文档“操作流程 · 快速任务：SSR 需求改写”与“部署说明 · 飞书机器人（可选）”。|待打包上传|

上表链接对应精简交付包（5\.5 MB）：保留全部源码、配置、schema、知识与技能、文档与测试；去掉 **frontend/node\_modules**（可用 npm install 复原）、**\.git** 与 **data** 下的运行期样例数据（飞书下载缓存、历史生成产物、会话库）。完整包 279 MB（含上述内容）另经 IM 或移动介质提供。V2\.2 目前以源码目录交付，打包上传后在这一列补链接。

本版代号是 functional\-safety\-agent\-v2，包版本 2\.1、2\.2，与旧文档《FusaWorkFlow交付物》里 Audit\-Agent 的 V1–V4 不是同一套编号。旧版是 Docker/OpenClaw 流水线与 V4 本地 agent 方案；本版是独立的本地 Python 服务，两代产物不要混用。

# 部署说明

## 软件需求

- Windows 10/11。启动脚本是 \.bat，目录里带中文和空格都能跑。

- Python 3\.11 及以上。pyproject\.toml 声明 requires\-python \>=3\.11，本机 Python 3\.13 已实测可运行。

- 依赖包：openpyxl、fastapi、uvicorn、pydantic（已在 pyproject\.toml 声明）。飞书机器人另需 lark\-oapi 与 requests（都不在主依赖里），前端二次开发另需 Node 18 及以上。

- 不需要 Docker Desktop，不需要 OpenClaw Gateway Token，不需要装 Excel 或 WPS。默认生成引擎是纯 Python，只有显式切到 \-\-engine legacy 才走 Excel COM。

- 知识库 Embedding 可选。不配就用离线哈希向量，配了 FS\_KNOWLEDGE\_EMBEDDING\_\* 就走 OpenAI 兼容的 Embedding 接口。

旧版本部署要求里的 Docker、install\-offline\.ps1、18790/18791 端口、Gateway Token 那套流程，本版全部不适用。

## 部署流程

1. 解压从云空间下载的 functional\-safety\-agent\-v2\_1\-slim\.zip，得到 functional\-safety\-agent\-v2 目录，建议放在一个长期不动的路径下，项目数据会落在该目录的 data\\ 里。精简包已带前端构建产物 src\\fs\_agent\_v2\\web\\static\\dist\\，不做前端二次开发就不用 npm install；包内没有 node\_modules、\.git 和 data 样例数据，data\\ 会在首次运行时自动创建。

2. 在项目根目录安装依赖。用虚拟环境或直接装到当前 Python 都可以：

    ```powershell
    cd "解压目录\functional-safety-agent-v2"
    pip install -e .
    ```

    ```powershell
    pip install openpyxl fastapi uvicorn pydantic
    ```

3. 配置模型。打开 config\\local\\model\_runtime\.json，把 base\_url、api\_key、model 换成你自己的 DeepSeek 或 OpenAI 兼容服务。

4. 启动服务。双击 scripts\\启动网页版\.bat，脚本会切到项目根目录、5 秒后自动打开浏览器，再执行 python run\.py web。也可以直接命令行启动：

    ```powershell
    python run.py web
    ```

5. 浏览器打开控制台，看到左侧“历史对话”和中间输入框即为启动成功：

    ```markdown
    http://127.0.0.1:8000/
    ```

6. 自检。下面这条命令能列出 19 个已注册 Agent，说明配置与依赖都通了：

    ```powershell
    python run.py agents
    ```

漏装依赖时，python run\.py 会在导入阶段直接报 ModuleNotFoundError: No module named 'openpyxl'，服务起不来。先确认第 2 步执行完成。

## 局域网访问控制台（让其他电脑打开网页）

默认 python run\.py web 只监听 127\.0\.0\.1，只有跑服务这台电脑能打开控制台。想让同事在自己电脑的浏览器里直接用，按下面三步把服务开放到局域网。

**服务器端（跑服务这台电脑）**

1. 用 0\.0\.0\.0 启动，替代默认的 python run\.py web：

    ```powershell
    python run.py web --host 0.0.0.0 --port 8000
    ```

2. 防火墙放行 8000 端口（管理员 PowerShell 执行一次即可，重启后依然有效）。不想再开放时，用下面第二条命令删掉这条规则：

    ```powershell
    netsh advfirewall firewall add rule name="FS-Agent Web" dir=in action=allow protocol=TCP localport=8000
    ```

    ```powershell
    netsh advfirewall firewall delete rule name="FS-Agent Web"
    ```

3. 查这台电脑的局域网 IP，取“IPv4 地址”那一行（比如 192\.168\.1\.100）：

    ```powershell
    ipconfig
    ```

**客户端（同事的电脑）**

浏览器地址栏直接输入，IP 换成上一步查到的实际地址：

```markdown
http://192.168.1.100:8000/
```

客户端什么都不用装——不用 Python、不用拷代码，有浏览器就行，界面和本机打开的完全一样。

**注意事项**

- 当前版本没有用户认证，开放后同一局域网内任何人都能查看和操作所有对话与产物，只建议在可信内网使用。

- 要对公网或跨网段提供服务，需要另加反向代理（如 Nginx）、HTTPS 证书和登录认证，本版未内置，不要把 8000 端口直接暴露到公网。

- 飞书机器人走的是出站长连接，加不加 \-\-host 0\.0\.0\.0 都不影响机器人收发消息。

- 多人访问共享同一套模型 Key 和 data\\ 目录；任务按项目排队执行，同一个项目同一时刻只跑一个任务。

## 配置说明

|文件|作用|注意事项|
|---|---|---|
|config\\local\\model\_runtime\.json|页面模型选择的运行时配置：provider、base\_url、api\_key、model，可按 Agent 覆盖|**当前包内带着一枚明文 DeepSeek Key**，交付或外发前必须清空并换成使用人自己的|
|config\\\.env|本机私密配置。当前存的是 FEISHU\_APP\_ID、FEISHU\_APP\_SECRET|真实凭证，不要随包外发，进版本库前先清空|
|config\\\.env\.example|变量清单模板：各 Agent 的 FS\_AGENT\_\*\_PROVIDER / BASE\_URL / API\_KEY / MODEL，Embedding 变量，MCP 允许根目录|照抄成 \.env 再填值，不要把值写回示例文件|
|config\\agents\\\*\.json|19 个 Agent 的能力声明：consumes、produces、Schema、工具白名单、Skill、知识范围、API 环境变量名|只存环境变量名，不存明文密钥；Registry 会拒绝 api\_key、token、secret 字段|
|config\\knowledge\.json|混合检索权重（词法 0\.6、向量 0\.4）、Embedding 服务、默认只取已批准知识|换 Embedding 模型后必须用 knowledge\-build \-\-reset 重建索引|
|config\\stages\\software\.json、traceability\.json|软件流程环节链（裁剪→计划→需求→分析→架构→单元→测试→支持过程）与接口追溯线|环节挂的指南/模板路径指向 knowledge\_assets\\，改名要同步|

## 飞书机器人（可选）

机器人是把飞书消息桥接到本机后端的一层适配，本身不含业务逻辑。先起网页服务，再起机器人，两个窗口都开着才能用。

**前置条件**

- 已经在同一台机器上跑着 python run\.py web，默认 http://127\.0\.0\.1:8000。机器人所有读写都打这个地址，改地址用环境变量 BOT\_BASE\_URL。

- 后端不能只挂在网页上不启动，机器人不会替你拉起服务。

**安装依赖**

飞书官方 SDK 和 requests 不在 pyproject\.toml 的依赖里，要单独装，否则启动会直接报 No module named 'lark\_oapi'：

```powershell
pip install lark-oapi requests
```

**飞书侧配置**

1. 在飞书开放平台创建企业自建应用，拿到 App ID 和 App Secret。

2. 给应用开启机器人能力。

3. 事件订阅方式选“长连接”。本机没有公网地址也能收消息，不用配回调 URL，也不用内网穿透。

4. 订阅接收消息事件 im\.message\.receive\_v1。

5. 在权限管理里开通三类权限：消息类，接收单聊与群聊消息、以应用身份发送消息、回复消息；文件类，上传文件、读取消息里的文件资源；文档只读类，docx:document:readonly、sheets:spreadsheet:readonly、bitable:app:readonly、wiki:wiki:readonly。按“消息”“文件”“文档”关键词搜，具体条目名以平台当前版本为准。

6. 发布应用版本，并把应用加进自己的会话或目标群。没发布、没添加，飞书里搜不到这个机器人。要读文档链接的，还得把目标文档对应用开放：加为应用可用范围，或把机器人拉进文档所在群、知识库，否则会回读取失败。

**填凭证并启动**

config\\\.env 里只留这两行。包里现在带的是旧凭证，换成自己应用的：

```plaintext
FEISHU_APP_ID=cli_xxxxxxxx
FEISHU_APP_SECRET=xxxxxxxx
```

另开一个窗口，在项目根目录启动。装过 pip install \-e \. 的话直接跑：

```powershell
python -m fs_agent_v2.feishu_bot
```

没装成包，用 PYTHONPATH 指到 src 目录也可以：

```powershell
$env:PYTHONPATH="src"; python -m fs_agent_v2.feishu_bot
```

窗口打印“飞书机器人已启动（长连接），在飞书里给应用发消息即可对话。”就是通了，Ctrl\+C 退出。启动成功与否只看这一行，飞书里发第一条消息时窗口会多一行“收到事件”。

**在飞书里能做什么**

|发的消息|机器人的动作|
|---|---|
|zip 或 xlsx 接口包文件|下载到 data\\feishu\_downloads\\，上传到该会话绑定的项目，触发接口总览表生成，完成后把产物 xlsx 作为文件消息发回会话|
|已有总览表时再发一个 xlsx|按“旧表”处理，和服务里记录的最新总览表做版本对比|
|“生成接口总览表”|沿用项目工作记忆里的输入再跑一次|
|“状态”或“进度”|回当前任务状态和最近产物路径。只认整句，避免 TSR 正文里的“安全状态”误触发|
|“SSR改写”加 TSR 原文或 ID 批次|走 ssr\-requirement\-rewrite 快任务，改完回传方案。只说“SSR改写”不给内容时，会先反问要 TSR 原文|
|“帮助”“怎么用”“你能做什么”|回内置功能清单|
|“新对话”“新会话”“重新开始”|新建一个全新项目并改绑当前会话，旧项目和历史记录原样保留（网页端还能回看）。适合想“从零开始聊”的场景：之前的任务输入和上下文不再带进新对话|
|飞书云文档 / 在线表格 / 多维表格 / wiki 链接|以应用身份读取：docx 取正文，里面识别到 TSR 需求就直接进 SSR 改写；表格类转成本地 xlsx 后走接口快任务。文档要先对应用开放|
|其他文本|先过 /api/route\_intent 判意图；判不出来退到 /api/chat，带项目上下文与记忆直接对话|

**多用户使用**

- 私聊：每个用户和机器人的私聊各自绑定一个独立项目，历史对话、任务输入、产物互不干扰，多人可以同时各自发任务，不会串。

- 群聊：同一个群里所有成员共享同一个项目——任务历史和产物群内共享，任务按项目排队执行，同一时刻只跑一个。想让每人各用各的，就各自和机器人私聊。

- 「新对话」只重置当前这个会话的绑定，不影响其他会话。

只支持文本和文件两种消息，图片、富文本会提示不支持。普通对话走带项目上下文与记忆的 /api/chat，能聊、能查进度，但不带工具调用和审批；需要 Manager 规划、追溯确认、多产物审批的复杂任务，还是走网页控制台。

**运行痕迹**

- data\\feishu\_bindings\.json：飞书会话到项目 ID 的绑定表。**一个会话固定对应一个项目**，换群等于换项目，历史产物不跨会话。

- data\\feishu\_downloads\\：收到的文件副本，文件名前缀是收到时的时间戳。

- 日志默认打在启动窗口。想把日志留档，用重定向：

```powershell
python -m fs_agent_v2.feishu_bot > data\feishu_bot.log 2> data\feishu_bot.err.log
```

单个任务最长等 15 分钟。超时会回“任务仍在执行”，之后发“状态”能查到最终结果，产物也可以直接在网页端下载。

## 与旧版本的差异

- 部署形态：旧版是 Docker 容器 \+ OpenClaw 网关；本版是一条 python run\.py web 起本地服务，浏览器直连。

- 流程形态：旧版是固定流水线与固定角色链；本版由 Manager 按任务现场生成 DAG，允许跳过、并行、裁剪。

- 模型接入：旧版在 \.env 里配一个 DeepSeek Key；本版每个 Agent 可以接不同模型，Manager 用强推理模型、抽取类 Agent 用快模型、确定性校验不接模型。

- 运行环境：旧版要管理员 PowerShell 跑 install\-offline\.ps1；本版一条 pip 装依赖即可。

# 操作流程

## 启动与停止服务

**启动**：双击 scripts\\启动网页版\.bat，或在该目录执行 python run\.py web。启动后不要关掉那个命令行窗口，关掉就等于停服。

**停止**：在服务窗口按 Ctrl\+C，或直接关闭窗口。

## 首次跑通检查清单

拿到包后按下面顺序走，每步都有明确的通过标准。卡在某一步时，对照后面「常见问题与排查」里的现象行。

1. **解压并确认目录**：路径里有中文、空格都能跑，只是别放在 OneDrive 这类一直在同步的目录，data\\ 的写入会被拖慢。通过标准：根目录能看到 run\.py、pyproject\.toml、config\\、src\\、scripts\\。

2. **装依赖**：在根目录执行 pip install \-e \.。通过标准：末尾输出 Successfully installed 且包含 fs\-agent，之后命令行能直接调用 fs\-agent 命令。

3. **配模型**：把 config\\local\\model\_runtime\.json 里的 base\_url、api\_key、model 换成自己的 DeepSeek 或 OpenAI 兼容服务。通过标准：python run\.py agent\-api manager\_agent 能看到配置就绪（readiness）的提示，而不是缺变量。

4. **建知识索引（建议首次执行一次）**：python run\.py knowledge\-build。通过标准：生成 data\\knowledge\\knowledge\.db，随后 python run\.py knowledge\-search "ASIL 定级" 能返回证据包。不建也能启动，但需要知识支撑的环节会报证据缺口。

5. **启动服务**：双击 scripts\\启动网页版\.bat，或执行 python run\.py web。通过标准：浏览器自动打开 http://127\.0\.0\.1:8000/，左侧出现“历史对话”、中间有输入框。

6. **自检 Agent 注册**：python run\.py agents 能列出 19 个 Agent。列不全说明 config\\agents\\ 被改过或依赖没装全。

首次启动时 data\\ 是新建的空目录：没有历史项目、没有样例产物、没有飞书绑定表。data\\interface\-generation\\ 里那些样例要自己跑一次才出现，不是包缺文件。

六步都过之后，日常使用只剩两件事：启服务、走任务。一个完整任务从建对话到产物落盘的操作顺序见下一节；不打开网页的做法见「命令行等价操作」。

## 通用任务：Manager 规划后执行

1. 点左侧“新对话”，只填一个便于识别的名称，项目 ID 由系统生成。

2. 在输入区写清目标、要审查或生成什么、输入文件放在哪。输入路径可以留空，后端会按“输入框 → 消息文本提取 → 本对话工作记忆”三级链自动补齐。

3. 在底部工具栏选模型：DeepSeek Flash 或 DeepSeek V4 Pro。这个选择会写进工作计划 provenance，后续需要大模型的 Engineer 沿用同一选择。

4. Manager 读取 Agent Registry、逐个检查输入物，生成工作计划并以卡片形式展示：选哪个 Agent、每项消费和产出什么、依赖关系、输出文件名、人工确认点。

5. 确认计划没问题后点“批准并运行”。计划没批准，任何 Agent 都不会执行。

6. 没有依赖的工作项会并行执行；每个产物生成后停在人工确认门，不会自动往下走。

7. 逐项批准或驳回。只有 approved 的产物才能被下游 Agent 读取，“已生成但没批”不算完成。全部通过后任务 completed。

计划阶段发现规则或范围不对，先驳回并补充说明，不要带着错误计划批准。计划批准后内容一旦变化，原审批会自动失效。

## 快速任务：软件接口总览表

- 这类任务固定路由到 software\_interface\_engineer，不调 Manager 做跨 Agent 规划。模型只把自然语言收敛成受约束的业务操作，文件读取、总览生成、版本对比、独立校验都由确定性工具做，模型不改任何计算结果。

- 三种意图：生成总览（generate\_overview）、新旧对比（compare\_overviews）、包结构审查（analyze\_package）。系统按 parameters\.operation 路由，不从标题猜。

- 生成一份大接口包（60 多个模块、1\.5 万行以上）约 10 到 40 秒，属正常。

- 对比必须给两份总览表。只找到一份时返回提示要求补发，不会静默降级成重新生成，避免旧表被覆盖。

- 每次生成或对比都输出输入与产物的 SHA\-256、JSON 报告、JSONL 行级证据，并在交付前等人工确认。

## 快速任务：SSR 需求改写

- **定位**：与接口总览表并列的第二类快任务，固定路由到 ssr\_requirement\_rewrite\_engineer，不调 Manager 做跨 Agent 规划。计划自动批准（plan\_approval=automatic），产物仍需人工确认（result\_approval=human），所以不会停下来等你批计划，但结果卡会等你确认。

- **输入**：一批 TSR 编号或 TSR 原文。只给编号时按编号回查上游 TSR/FSR 离线汇总取原文，不要求把原文贴过来。

- **三个入口**：网页控制台底部快捷入口「SSR需求描述改写」，输入框标的是「TSR 批次或原文」；飞书发「SSR改写」加 TSR 编号或原文；飞书直接发一份含 TSR 的飞书文档链接，识别到 TSR 后自动进改写，不用再发指令。

**固定八步**（对齐需求方《功能安全SSR开发撰写Skill》的主流程）：

1. 取原材料：从上游 TSR、FSR、软件组件接口收发总览表的离线件里，按 TSR ID 抽出 desc、安全状态、PDU、功能打勾列、ASIL、FDTI/FHTI/FRTI 与变更记录。变更记录里的「从 SafeStateX 改为 SafeStateY」「timeout 从 X 改为 Y」必须读，安全状态与判据数值以变更后为准。

2. 准入门槛检查：TSR 18 项加 SSR 撰写准入 6 项，不过就退回或标黄写疑问，不硬改。

3. 定位落位：按 TSR ID 前缀与功能打勾列定页与系列，查正式表 A 列避免撞号，示例文档新内容与已有内容隔空一行。

4. 组装 L 列需求描述：四层结构加条件判断式加判据，句式、激活条件映射与判据模板按 references 里的 01、02 执行。

5. 定 M 列安全状态：按 references 里的 05 的格式与校验规则写，可溯源到上游为唯一依据。

6. 写入并校验：写离线 ConfigCheck\-1111 的正式需求页或「临时改写」sheet，I、J、R 至 AC 列必写，G、H 是遗留列不写；挂好标签池下拉后回读校验，再做字节级审计。

7. 自评：按 SSR 自评规则 4 条过一遍。

8. 交付：以表格形式汇报改了哪几条、落在哪页哪行、哪几条被准入门槛拦下及原因。

- **读写范围**：全部读写 data\\offline\_io\\ 下的离线 xlsx（TSR V1\.0、FSR 汇总、标签池、软件组件接口收发总览表、SSR 多维表格版、ConfigCheck\-1111），按需求方 2026\-12\-09 的约定不使用任何在线表格。改写时不看正式表已写的需求描述列，只读示例文档 A 至 E 列定位行号、正式表 A 列避免撞号。

- **台账**：每条改写都在 ChangeLog 记一行（改了哪几列、依据哪份规范、校验与自评结果），便于回溯和交接。

SSR 改写和通用任务的分界线在于改写的依据：通用任务是模型读知识、写结构化产物、过人工门；改写是照需求方定稿的规范逐条刷字段，规则全部在 skills\\ssr\-requirement\-rewrite\\references 里，所以它被做成快任务，不走 Manager 规划。

## 产物查看与人工确认

- Agent 的计划、状态、结构化摘要、输出文件和审批动作都作为对话消息展示，历史对话里能回看旧结果。

- 产物按项目隔离，读取走工作计划里的工作项解析，不接受任意文件路径。

- 审批记录和产物哈希绑定，产物被改动后原审批自动失效，需要重新确认。

- 左侧删除按钮是软删除：只写 deleted\_at 并从列表隐藏，输入、产物、审批、记忆都保留，可以恢复。

## 命令行等价操作

不打开网页也能跑完整闭环，适合回归测试和批处理：

```powershell
python run.py init demo-dynamic --title "AEB 功能安全分析"
python run.py manager-plan demo-dynamic --request "分析 AEB 功能失效并给出安全目标" --input IN-REQ source_material ".\inputs\需求.docx"
python run.py plan-approve demo-dynamic --reviewer "安全经理" --comment "范围与 Agent 选择已确认"
python run.py workflow-run demo-dynamic --max-parallel 4
python run.py item-approve demo-dynamic W01 --reviewer "功能安全工程师" --comment "功能边界已确认"
python run.py plan-status demo-dynamic
```

只跑单个工作项或只跑确定性部分：

```powershell
python run.py item-run demo-dynamic W02 --query "分析 AEB 功能失效与危害事件"
python run.py trace-run demo-dynamic W05
python run.py interface-generate ".\外部接口生成与对比工具.zip" --output data\interface-generation
python run.py interface-overview-compare .\new.xlsx .\old.xlsx --output data\interface-comparison
```

## 更新子 Agent 的 Skill

每个 Agent 的干活方法都在 skills\\\<skill_id>\\ 下：SKILL\.md 是主文件，references\\ 放细则规范，scripts\\ 放配套脚本（SSR 改写这个包最全）。服务启动时会把 SKILL\.md 全文读进内存缓存，**改完文件必须重启后端和飞书机器人才生效**，光保存文件不算完。

**什么情况要更新**

- 需求方改了规范，比如 SSR 改写的 references/01–06 出新版。
- 某个环节沉淀了新方法或易错点，要更新 stage\-sw\-\* 系列。
- 要给某个 Agent 换方法、加方法，或新增一个技能包。

**更新步骤**

1. 覆盖文件。把新版内容原样覆盖到 skills\\\<skill_id>\\，保持 SKILL\.md \+ references\\ \+ scripts\\ 的目录结构；旧版多出来的文件删掉，别让 Agent 读到过期规则。

2. 对齐名字。技能文件夹名就是 skill\_id，必须和 config\\agents\\\<agent_id>\.json 里 skills 字段声明的一致（环节技能还要和 config\\stages\\software\.json 的 skill\_id 一致）。改了名两边都要改，否则启动直接报 references missing skill，服务起不来。

3. 同步提示词引用。SSR 改写的执行提示词里写明了「references/ 下 6 份规范」的阅读清单，规范份数或文件名变了要同步改 src\\fs_agent_v2\\web\\app\.py（搜“6 份规范”）。其他技能目前没有这种写死的引用。

4. 自检。python run\.py agents 仍能列出 19 个 Agent 且无报错——技能缺失、skill\_id 不合法都会在这一步暴露。

5. 重启。重启 python run\.py web 和飞书机器人两个窗口（见「启动与停止服务」）。SKILL\.md 是启动时读入缓存的，不重启改了也白改。

6. 回归。拿真实输入跑一遍对应任务核对产出（SSR 改写就发一两个 TSR 编号，看改写结果是否符合新规范）；再跑 python \-m pytest 确认 tests\\ 下的回归不被破坏（当前基线 100 条全过）。

7. 记账。技能版本变化在 ChangeLog 或交付说明「变更历史」里记一行，写清改了哪份规范、影响哪些 Agent，方便回溯。

**补充**：除了 skills\\ 下的共享技能，还支持把技能放在 config\\agents\\\<agent_id>\\skills\\\<skill_id>\\ 只给单个 Agent 用——目录里带 SKILL\.md 就自动挂载，重启生效；与共享技能同名时优先用这个局部版本。

## 注意事项

- 页面只接受白名单模型标识：deepseek\-flash、deepseek\-v4\-pro。API 地址和密钥留在本机运行时配置里，浏览器拿不到。

- 任务描述会发给模型服务，不要在里面写密钥、内部口令或无关敏感数据。

- 服务默认只听 127\.0\.0\.1，当前版本没有用户认证。除非确实要局域网访问，不要加 \-\-host 0\.0\.0\.0；确需开放给其他电脑访问的完整做法见「部署说明 · 局域网访问控制台」。

- 知识默认只返回 approved 条目。旧公司资料目前都是 draft，做演示才加 \-\-include\-draft\-knowledge，结论要标明是草稿。

- 项目输入、过程产物、输出物属于具体项目，未经脱敏和审批不会自动进入全局知识库。

## 常见问题与排查

按“现象 → 原因 → 处理”三列对照，处理完再回上一步验证通过标准。

|现象|原因|处理|
|---|---|---|
|启动即报 ModuleNotFoundError: No module named 'openpyxl'|依赖没装，或装到了另一个 Python 环境|根目录重跑 pip install \-e \.；先确认 python \-V 与 pip \-V 指向同一解释器|
|机器人启动报 No module named 'lark\_oapi'|飞书 SDK 不在主依赖里，需单独安装|pip install lark\-oapi requests|
|打开 8000 端口看到的是旧版单文件页面|web\\static\\dist\\ 缺失或损坏，FastAPI 回退到 legacy\.html|先访问 /legacy 应急；要恢复新版控制台，进 frontend\\ 执行 npm install 再 npm run build|
|启动窗口报端口被占用|8000 已被其他进程占用|换端口启动 python run\.py web \-\-port 8001，并把飞书机器人的 BOT\_BASE\_URL 指到新端口|
|调用模型报 401、超时或模型不存在|base\_url、api\_key、model 三者和服务提供方不匹配|改 config\\local\\model\_runtime\.json，再用 python run\.py agent\-api 加对应 agent\_id 复核 readiness|
|知识检索一直返回空|没建索引，或检索默认只取 approved 而现有资料都是 draft|python run\.py knowledge\-build；演示时查询加 \-\-include\-draft，结论标注为草稿|
|产物被修改后审批全部失效|审批与产物 SHA\-256 绑定，内容变了就失效|属预期行为，改完重新走一次人工确认|
|飞书里发消息机器人没反应|后端没起、应用没发布、事件订阅不是长连接，或没订阅 im\.message\.receive\_v1|按「部署说明 · 飞书机器人（可选）」逐条核对；先看机器人启动窗口有没有打印“收到事件”|
|发飞书文档链接，机器人回“读取飞书文档失败”|应用没开文档只读权限，或目标文档没对应用开放|开放平台补 docx:document:readonly、sheets:spreadsheet:readonly、bitable:app:readonly、wiki:wiki:readonly 并发布；再把文档加为应用可用范围，或把机器人拉进文档所在群/知识库|
|其他电脑打不开 http://服务器IP:8000|服务没加 \-\-host 0\.0\.0\.0、防火墙没放行 8000，或两台电脑不在同一网段|按「部署说明 · 局域网访问控制台」三步核对；先在服务器本机开 http://127\.0\.0\.1:8000 确认服务本身是通的，再查防火墙规则和 IP|

# 文件结构

压缩包里是一套可直接运行的工程，不是脚本集合。下面按“顶层目录 → 代码模块 → 配置与契约 → 知识与技能 → 前端 → 运行期数据 → 调用关系”说明每个文件干什么、谁用谁。

## 顶层目录

|路径|内容|运行必需|
|---|---|---|
|run\.py|开发态入口。把 src 加入 sys\.path 后调用 fs\_agent\_v2\.cli\.main，所以不装包也能跑全部子命令|是|
|pyproject\.toml|包元数据、依赖、fs\-agent 命令入口、pytest 缓存目录（收进 data/）|是|
|README\.md|设计要点、运行链路、演示命令、当前边界|否|
|config\\|声明式配置：Agent 能力、环节链、检索参数、模型运行时、密钥变量|是|
|schemas\\|12 份 JSON Schema 数据契约，Agent 产出必须过这里|是|
|src\\fs\_agent\_v2\\|后端全部代码，含 FastAPI 应用与前端构建产物|是|
|knowledge\\|与代码分离的知识源：ASIL 规则表、领域种子、旧资料登记|是|
|knowledge\_assets\\|11 个软件安全阶段的指南与模板原文，供环节链精确引用|是|
|skills\\|14 个 Agent 工作方法（3 个业务 \+ 11 个环节），不放原始业务资料|是|
|frontend\\|React 18 \+ TypeScript \+ Vite \+ Tailwind 前端源码|否（dist 已提交）|
|docs\\|7 份设计说明：架构、控制台、记忆、模型工具、知识库、接口 Agent、面试问答|否|
|tests\\|7 个回归测试文件 \+ fixtures 里的工作计划与阶段样例产物|否|
|scripts\\|启动脚本与三个运维脚本|启动脚本是|
|assets\\|软件接口总览表模板（软件组件接口收发总览表\.xlsx）|接口任务用|
|data\\|运行期数据：项目、SQLite 状态库、知识索引、静态 Wiki、样例产物|自动生成|
|\.git、\.idea、\.trae|版本库、IDE 配置、开发期设计笔记，交付时可删|否|

## src\\fs\_agent\_v2 代码模块

|文件|职责|
|---|---|
|cli\.py|全部子命令的入口与参数定义：init、manager\-plan、plan\-approve、workflow\-run、item\-run、trace\-run、interface\-\*、knowledge\-\*、wiki\-build、web、interface\-mcp|
|feishu\_bot\.py|飞书长连接适配层。把飞书消息桥接到本机 /api：收到 zip/xlsx 就上传到绑定项目并触发接口快任务；收到文档链接交 feishu\_docs\.py 取内容；其余消息先判意图，SSR 改写与普通对话分别转发，任务完成把产物 xlsx 发回会话。启动步骤见「部署说明 · 飞书机器人（可选）」|
|feishu\_docs\.py|飞书云文档读取。把 docx / 在线表格 / 多维表格 / wiki 链接按应用身份取回：docx 转纯文本、表格转本地 xlsx，供机器人后续处理；权限不足或文档未对应用开放时，把失败原因原样返回会话|
|contracts\.py、schema\.py|固定流程的环节契约与轻量 JSON Schema 子集校验，不依赖第三方库|
|errors\.py|错误分类：ContractError、GateError、KnowledgeError、ModelError，Web 层统一转结构化 JSON|
|model\_contracts\.py|模型输出的 Pydantic 校验收口：工作计划提案、Agent 提案、接口任务结果、接口意图参数|
|agents\\base\.py|StageAgent 抽象与 AgentContext、AgentResult：Agent 只提案结构化数据，不自己审批|
|agents\\registry\.py|读取 config\\agents\\\*\.json 建注册表，校验能力契约、拒绝明文密钥、解析各 Agent 的 API 环境变量|
|deterministic\\asil\.py|按 knowledge\\rules\\asil\_matrix\.json 做 S/E/C → ASIL 查表，不调模型|
|deterministic\\fta\.py|有限 AND/OR 故障树的最小割集计算|
|deterministic\\traceability\.py|TSR→SSR 引用校验：覆盖缺口、悬空引用、重复链接|
|model\\client\.py|最小 OpenAI 兼容 Chat Completions 客户端，支持 function/tool calling|
|orchestration\\workplan\.py|WorkPlan、WorkItem、WorkInput、WorkOutput 数据模型与序列化|
|orchestration\\manager\_runtime\.py|Manager 的有界工具循环：先列 Registry、再检查输入，产出受契约约束的工作计划，不能自己批准|
|orchestration\\dynamic\_engine\.py|动态工作引擎。校验并保存计划、DAG 成环与依赖检查、Schema 与确定性校验、工作项提交与审批|
|orchestration\\workflow\_runtime\.py|按 DAG 领取就绪节点、按并发度并行执行 Worker、租约与重试，产物仍各自停在人工门|
|orchestration\\agent\_runtime\.py|单个 Engineer 的有界模型/工具循环：装配上下文、执行只读工具、提交候选结果|
|orchestration\\tools\.py|模型可见的只读工具白名单：知识检索、知识图谱、上游产物列举与读取|
|orchestration\\interface\_intent\.py|软件接口对话的意图收敛：把自然语言判成 execute、answer、clarify，并给出受约束参数|
|orchestration\\engine\.py|可选固定 recipe 运行器，只服务标准重复任务和回归，不是强制流程|
|storage\\project\_store\.py|项目目录、产物文件、审批记录、审计事件（JSON/JSONL），按项目隔离|
|storage\\execution\_store\.py|SQLite 工作项状态、租约与 CAS 提交、执行事件，以及短期/工作/长期三层记忆|
|knowledge\\index\.py、service\.py|混合检索（词法 \+ 向量）、证据包、知识图谱遍历与邻居扩展|
|knowledge\\parsers\.py|Word/Excel/Markdown/JSON 摄取与结构化分块，带段落、表格行、工作表定位|
|knowledge\\vector\.py|Embedding 适配与离线哈希向量回退|
|knowledge\\wiki\.py|生成静态知识 Wiki，供人工浏览与审核|
|knowledge\\stages\.py|加载 config\\stages\\ 的环节链，串起环节 → 指南/模板 → 工程师 Skill → 注入包|
|interface\_tools\\service\.py|接口包解析、词典与配置对比等审查型确定性能力|
|interface\_tools\\fast\_generation\.py|从原 VBA 逐条复刻的纯 Python 总览表生成引擎，不启动 Excel|
|interface\_tools\\delivery\.py|生成与对比的交付编排：工作区、校验、SHA\-256、报告与 JSONL 证据|
|interface\_tools\\legacy\_compare\\|旧版对比逻辑的兼容实现：业务键比对、疑似重命名识别、表结构工具|
|interface\_tools\\mcp\_server\.py|把接口能力以 stdio MCP Server 暴露给外部子 Agent，路径受允许根目录约束|
|interface\_tools\\openai\_adapter\.py|把 MCP 工具定义转成 OpenAI function\-calling 格式|
|web\\app\.py|FastAPI 应用：全部 /api 路由、SSE 事件流、输入路径解析链、快速任务后台线程、SSR 改写工具循环、静态页面与 SPA 回退|
|web\\static\\dist\\|React 控制台的构建产物，由 FastAPI 直接伺服；dist 缺失时自动回退旧版页面|
|web\\static\\legacy\.html|旧版单文件控制台，/legacy 始终可访问，作兜底|

## 配置与数据契约

**config\\agents\\** 下 19 个 JSON，一个 Agent 一个文件，Python 侧不写死任何 Agent。每份声明 consumes、produces、output\_schema、tools、skills、knowledge\_scopes、deterministic\_checks、approval\_required 和 API 环境变量名。

|Agent|职责|产出|
|---|---|---|
|manager\_agent|理解目标、选 Agent、生成工作计划，不写业务结论|workplan|
|function\_model\_engineer|功能与运行场景建模|function\_model|
|malfunction\_analysis\_engineer|功能失效与危害事件候选分析|malfunction\_analysis|
|hara\_engineer|HARA 的 S/E/C 评价与 ASIL 定级|hara\_assessment|
|safety\_goal\_engineer|安全目标与安全状态定义|safety\_goals|
|fault\_tree\_engineer|FTA 故障树构建与最小割集|fault\_tree|
|fsr\_engineer|功能安全需求（FSR）编写|fsr|
|document\_engineer|用已批准数据填充公司模板，不改上游结论|document\_package|
|traceability\_validator|TSR→SSR 追溯完整性确定性校验（不接模型）|traceability|
|tsr\_ingestion\_validator|TSR 输入结构与 ID 校验（不接模型）|tsr\_requirements|
|ssr\_derivation\_engineer|由 TSR 派生 SSR 规范|ssr\_specification|
|ssr\_requirement\_rewrite\_engineer|按公司规则把 TSR 逐条改写成 SSR 需求描述并落表|ssr\_rewrite\_result|
|software\_interface\_engineer|接口总览表生成、新旧对比、包结构审查（混合型）|software\_interface\_task\_result|
|sw\_tailoring\_manager|项目裁剪与变更影响分析|tailoring\_plan|
|sw\_safety\_plan\_engineer|软件安全计划管理|software\_safety\_plan|
|sw\_tool\_confidence\_engineer|开发环境与工具置信度评估|tool\_qualification\_report|
|sw\_safety\_analysis\_engineer|软件安全分析（FMEA/DFA 覆盖）|sw\_safety\_analysis\_report|
|sw\_unit\_design\_engineer|软件单元设计与实现|unit\_design|
|sw\_support\_process\_engineer|支持过程与配置管理记录|support\_process\_records|

**schemas\\** 下 12 份契约，是 Agent 之间唯一的接口形式，取代长篇对话：workplan（计划）、function\_model、malfunction\_analysis、hara\_assessment、safety\_goals、fault\_tree、fsr、tsr\_requirements、ssr\_specification、traceability、software\_interface\_analysis、software\_interface\_task\_result。

**config\\stages\\** 两条线：software\.json 是软件安全流程的 11 个环节（项目裁剪、安全计划、工具置信度、安全需求、安全分析、安全架构、单元设计、单元验证、集成测试、合格测试、支持过程），每环节挂 agent\_id、skill\_id、指南与模板路径；traceability\.json 是接口总览表从包解析、总览生成、独立校验、版本对比到人工确认的 5 步。

**config\\recipes\\concept\_to\_fsr\.example\.json** 是一份可选的固定流程样例，只用于演示和回归，Manager 可以生成比它更短或并行的计划。

## 知识与技能

- **knowledge\\rules\\asil\_matrix\.json**：ASIL 查表规则，带版本和 draft 状态，供 deterministic\\asil\.py 读取。

- **knowledge\\domains\\**：车辆域与 HARA 场景种子，给建模和 HARA 提供初始上下文。

- **knowledge\\sources\\legacy\_company\_assets\.json**：旧项目指导手册与模板的登记表，只记路径、代表资产和晋升规则，正文不复制进来；原文件解析、字段定位、负责人审核之后才能升为 approved。

- **knowledge\_assets\\software\\00–10**：11 个阶段文件夹，每个含一份“指南\.md”和一份“模板\.md”，例如 03\_软件安全需求\\软件安全需求导出指南\.md 与软件安全需求清单模板\.md。config\\stages\\ 按相对路径精确引用，环节链和素材靠文件名对齐。

- **skills\\functional\-safety\-knowledge**：规定 Agent 怎么检索和引用证据、什么情况必须报证据缺口，附 evidence\-contract 与路由说明。

- **skills\\fusa\-software\-interface\-traceability**：接口总览表生成与对比的执行纪律、操作路由、人工确认门，附 review\-contract。

- **skills\\ssr\-requirement\-rewrite**：SSR 改写方法：SKILL\.md 只给流程骨架与规则速查，正文规则在 references\\01–06 六份规范里（改写总纲与红线、字段与标签池 27 列定稿、改写检查清单、四页逻辑档案、写入校验与安全状态、准入门槛与台账排障），配 00\_脚本说明\.md、config\.json 与 10 个脚本（章节标题生成、分批写入、回读校验、下拉字节级审计、挂接标签池、有效性自检、评审规则构建、写入评审表、规则一配对警觉、主文档逐列对账）。

- **skills\\stage\-sw\-\***：11 个环节 skill，与 software\.json 的 11 个环节一一对应，由一线工程师维护，写清本环节用哪些指南模板、易错点、跨环节跳转。harness 执行该环节任务前按声明检索并注入。

规范或方法出了新版要更新这些 skill 时，完整步骤见「操作流程 · 更新子 Agent 的 Skill」。

## 前端与静态资源

- frontend\\src\\App\.tsx 是控制台主壳：历史对话、消息流、计划卡、结果卡、知识页。

- frontend\\src\\components\\ 拆出 PlanCard（计划确认）、ResultCard（产物与审批）、Conversation、Composer、KnowledgePage、TaskProgress 等；ui\\ 下是手写的 shadcn 风格基础组件。

- frontend\\src\\hooks\\use\-event\-stream\.ts 订阅 SSE，执行期间自动刷新；use\-console\-data\.ts 管项目与消息状态。

- 构建产物提交在 src\\fs\_agent\_v2\\web\\static\\dist\\，由 FastAPI 直接伺服，所以只部署后端也能用完整界面。改前端要 npm install、npm run build 重新产出 dist。

## 运行期数据目录

|路径|说明|
|---|---|
|data\\projects\\\<project\_id\>\\|每个项目一个目录：project\.json（元信息、软删除标记）、artifacts\\（结构化产物，如 00\_workplan\.json）、approvals\\（审批记录）、inputs\\ 与 inbox\\（输入件与上传件）、events\\（审计事件、conversation\.jsonl 可读投影）|
|data\\projects\\\.workflow\.sqlite3|权威状态库：工作项、依赖、租约、尝试次数、执行事件，以及三层记忆表（conversation\_messages、working\_memory、long\_term\_memory）。WAL 模式，多 Worker 并发安全|
|data\\knowledge\\knowledge\.db|知识索引：文档、证据块、向量、图关系。由 knowledge\-build 生成，删除后需要重建|
|data\\wiki\\|静态知识 Wiki 页面，index\.html 是目录页，其余是逐份文档页|
|data\\interface\-generation\*\\、data\\fast\-vs\-legacy\-parity\*\\|接口生成与新旧对比的历史产物：报告 JSON、行级证据 JSONL、配置快照、生成的总览表，可作为效果样例|
|data\\feishu\_downloads\\、feishu\_bindings\.json|飞书机器人下载的文件缓存，以及“会话 → 项目”的绑定关系|
|data\\\.pytest\_cache\\|测试缓存，pyproject 里专门把缓存收进 data，避免根目录出现杂散目录|
|data\\offline\_io\\|SSR 改写的离线数据区：上游 TSR/FSR 汇总、标签池、软件组件接口收发总览表、SSR 需求工作簿（ConfigCheck\-1111 与多维表格版）。改写任务只读写这个目录，不走在线表格|

## 文件之间的调用关系

一次通用任务的真实链路如下，每一步的文件都是上一步的输入：

```plaintext
浏览器 / 飞书机器人
        ↓ HTTP、SSE
web\app.py                     统一入口：路由、记忆装配、后台线程与执行锁
        ↓
orchestration\manager_runtime.py   Manager 模型 + 只读工具
        ↓ agents\registry.py 读 config\agents\*.json
        ↓ model_contracts.py + schemas\workplan.schema.json 校验
orchestration\dynamic_engine.py    保存计划、DAG 与依赖检查，写 artifacts\00_workplan.json
        ↓ 人工批准（审批绑定 SHA-256）
orchestration\workflow_runtime.py  按 DAG 领取就绪节点，租约 + 幂等键
        ↓
orchestration\agent_runtime.py     有界工具循环，产出结构化候选
        ↓ orchestration\tools.py → knowledge\*、上游已批准产物
        ↓ schema.py、deterministic\* 复核（ASIL、割集、追溯）
storage\project_store.py           落产物与审批；storage\execution_store.py 落状态与事件
        ↓ SSE 事件流
前端刷新 → 逐项人工确认 → 下游节点解锁
```

几条容易踩的依赖关系：

- 改 Agent 能力只改 config\\agents\\\*\.json，registry\.py 自动加载，不用改 Python；改产物字段必须同时改 schemas\\ 和 model\_contracts\.py，否则校验会拒。

- config\\stages\\software\.json 里的指南/模板路径直接指向 knowledge\_assets\\，移动或改名会让环节注入包为空。

- skills\\ 由 AgentContext 按 agent 配置的 skills 字段注入，skill 里写的工具名必须和 orchestration\\tools\.py 的白名单一致。

- interface\_tools\\ 与编排层是两套入口：既能被 workflow 通过 parameters\.operation 调用，也能被 cli\.py 的 interface\-\* 子命令和 MCP Server 直接调用，三条路走同一份确定性实现。

- web\\static\\dist\\ 是构建产物，不是源码；只改 frontend\\src 不重新 build，页面不会变。

## 新增一个业务 Agent 要改哪些文件

1. 在 config\\agents\\ 新建 \<agent\_id\>\.json，声明 consumes、produces、output\_schema、tools、skills、knowledge\_scopes、deterministic\_checks、approval\_required 和 api 环境变量名。

2. 在 schemas\\ 新建对应产物的 JSON Schema，并在 model\_contracts\.py 里补 Pydantic 契约（需要强校验时）。

3. 如果它属于软件安全流程的某个环节，在 config\\stages\\software\.json 里挂上 agent\_id、skill\_id 和指南/模板路径。

4. 如果有稳定的工作方法要沉淀，在 skills\\ 下新增 SKILL\.md；再补一份 tests\\fixtures 的工作计划，做无模型回归。

四步做完，Manager 在下次规划时就能看到这个 Agent，不需要改编排代码。

> （注：部分内容由豆包工作 AI 生成）
