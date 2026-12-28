"""SSR 需求描述改写执行器：技能规范驱动的模型工具循环。

从 web/app.py 迁出，对应技能包 skills/stage-sw-safety-requirements/ssr-requirement-rewrite。
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
import json
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import time

from ..agents.registry import find_skill_dir
from ..errors import ContractError
from ..knowledge.parsers import parse_asset
from .common import (
    TaskContext,
    clean_input_path,
    deepseek_client,
    extract_paths_from_text,
)

SKILL_DIRNAME = "ssr-requirement-rewrite"
OFFLINE_IO_DIRNAME = "offline_io"
_LARK_MODULES = ("base", "sheets", "drive")
_LARK_WRITE_MARKERS = (
    "+cells-set",
    "+dim-insert",
    "+dropdown-set",
    "+dropdown-update",
)
_TOOL_TIMEOUT_SECONDS = 180
_TOOL_OUTPUT_LIMIT = 4000
MAX_TOOL_ROUNDS = 48

TOOL_DEFINITIONS = [
    {
        "type": "function",
        "function": {
            "name": "run_lark_cli",
            "description": (
                "调用 lark-cli 访问飞书。仅支持 base（多维表）/ sheets（电子表格）"
                "/ drive（云文档）三个模块，例如：base +record-list --base-token ... "
                "--table-id ... --filter-json '{...}' --as user"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "args": {
                        "type": "string",
                        "description": "lark-cli 子命令及参数（不含可执行名本身）",
                    }
                },
                "required": ["args"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "read_skill_file",
            "description": (
                "读取技能包内文件（references/、scripts/）的指定行区间，"
                "用于分片阅读完整规范与小体量配置/脚本。"
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {
                        "type": "string",
                        "description": "技能包内相对路径，如 references/01_改写总纲_流程与红线.md",
                    },
                    "offset": {"type": "integer", "description": "起始行号（从1开始，默认1）"},
                    "limit": {"type": "integer", "description": "读取行数（默认800，最大2000）"},
                },
                "required": ["path"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "write_skill_config",
            "description": (
                "用给定 JSON 文本整体改写技能包 scripts/config.json（写前校验 JSON）。"
                "调用脚本前必须按当前轮次核对并更新该文件的全部轮次参数。"
            ),
            "parameters": {
                "type": "object",
                "properties": {"content": {"type": "string", "description": "config.json 完整内容"}},
                "required": ["content"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "run_skill_script",
            "description": (
                "在技能包 scripts/ 目录内以当前 Python 解释器运行指定脚本"
                "（scripts 为在线表格历史存档工具，离线模式一般不用）。"
            ),
            "parameters": {
                "type": "object",
                "properties": {"script": {"type": "string", "description": "scripts/ 下文件名"}},
                "required": ["script"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "run_python",
            "description": (
                "执行一段 Python 代码（离线模式核心工具），工作目录为数据区 "
                "inputs/offline_io/（离线 xlsx 数据区：上游 TSR、输出物工作簿、"
                "接口收发总览表等，以实际文件为准）。可用 openpyxl/pandas 查上游 "
                "TSR 字段、查信号映射、读写输出物表格、回读校验。print 输出会作为"
                "结果返回。"
            ),
            "parameters": {
                "type": "object",
                "properties": {"code": {"type": "string", "description": "Python 源码"}},
                "required": ["code"],
            },
        },
    },
]

# 闲聊对话通道仅开放 run_python：供日期时间（提示词直供）之外的实时查询（天气等）
CHAT_TOOL_DEFS = [
    tool
    for tool in TOOL_DEFINITIONS
    if tool["function"]["name"] == "run_python"
]


def complete_with_retry(client: object, messages: list, tools: list, attempts: int = 3):
    """模型调用带网络瞬断重试（SSL EOF / 超时等），指数退避 5s/10s。"""
    delay = 5.0
    last_exc: Exception | None = None
    for _ in range(attempts):
        try:
            return client.complete(messages, tools)
        except Exception as exc:  # noqa: BLE001 - 网络类异常统一重试
            last_exc = exc
            print(f"[ssr-loop] model call failed, retry in {delay:.0f}s: {exc}", flush=True)
            time.sleep(delay)
            delay *= 2
    raise last_exc  # type: ignore[misc]


def skill_dir(project_dir: Path) -> Path:
    nested = find_skill_dir(project_dir / "skills", SKILL_DIRNAME)
    if nested is None:
        raise ContractError(f"missing skill package: {SKILL_DIRNAME}")
    return nested.resolve()


def _offline_inventory(offline_dir: Path) -> str:
    """运行时扫描离线数据区，生成实际文件清单（提示词不写死版本化文件名）。"""
    names = sorted(p.name for p in offline_dir.glob("*.xlsx"))
    return "、".join(names) if names else "（空：无任何 xlsx，查表与写入均无法执行）"


def _read_input_file(path_str: str, limit: int = 12000) -> str:
    """把用户指定的输入文件（docx/xlsx/txt/md/json）读成纯文本，作改写原材料。"""
    path = Path(path_str)
    if not path.is_file():
        return ""
    try:
        sections = parse_asset(path)
    except Exception:  # noqa: BLE001 - 读取失败不阻断任务，退回纯文本请求
        return ""
    text = "\n".join(section.text for section in sections if section.text.strip())
    return text[:limit]


def _truncate_tool_output(text: str, limit: int = _TOOL_OUTPUT_LIMIT) -> str:
    text = text.strip() or "（无输出）"
    if len(text) <= limit:
        return text
    head = text[: limit // 2]
    tail = text[-(limit - len(head) - 24) :]
    return f"{head}\n…[输出过长，已截断，原文 {len(text)} 字符]…\n{tail}"


def _run_command(command: list[str], cwd: Path | None) -> str:
    try:
        proc = subprocess.run(
            command,
            cwd=str(cwd) if cwd else None,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=_TOOL_TIMEOUT_SECONDS,
        )
    except FileNotFoundError as exc:
        raise ValueError(
            f"可执行文件不存在：{command[0]}（未安装或不在 PATH 中）"
        ) from exc
    except subprocess.TimeoutExpired as exc:
        raise ValueError(
            f"命令执行超时（>{_TOOL_TIMEOUT_SECONDS}s）：{' '.join(command[:4])}…"
        ) from exc
    output = proc.stdout or ""
    if proc.stderr:
        output += "\n[stderr]\n" + proc.stderr
    if proc.returncode != 0:
        output = f"[退出码 {proc.returncode}]\n{output}"
    return _truncate_tool_output(output)


def execute_tool(
    skill_dir_path: Path,
    name: str,
    arguments: dict,
    offline_dir: Path | None = None,
) -> str:
    if name == "run_lark_cli":
        args = str(arguments.get("args", "")).strip()
        if not args:
            raise ValueError("args 不能为空")
        if any(ch in args for ch in ";&|`$<>\n"):
            raise ValueError("args 含不允许的 shell 元字符")
        parts = args.split()
        if parts[0] not in _LARK_MODULES:
            raise ValueError(f"仅允许 lark-cli 模块：{'/'.join(_LARK_MODULES)}")
        return _run_command(["lark-cli", *shlex.split(args)], None)
    if name == "read_skill_file":
        rel = str(arguments.get("path", "")).strip().replace("\\", "/")
        if not rel or rel.startswith("/"):
            raise ValueError("path 必须是技能包内相对路径")
        target = (skill_dir_path / rel).resolve()
        if skill_dir_path not in target.parents:
            raise ValueError("path 越界：仅允许读取技能包内文件")
        if not target.is_file():
            raise ValueError(f"文件不存在：{rel}")
        lines = target.read_text(encoding="utf-8", errors="replace").splitlines()
        offset = max(int(arguments.get("offset") or 1), 1)
        limit = min(max(int(arguments.get("limit") or 800), 1), 2000)
        chunk = lines[offset - 1 : offset - 1 + limit]
        header = f"[{rel}] 共 {len(lines)} 行，当前第 {offset}-{offset - 1 + len(chunk)} 行"
        return _truncate_tool_output(header + "\n" + "\n".join(chunk), 12000)
    if name == "write_skill_config":
        content = str(arguments.get("content", ""))
        json.loads(content)  # 写前校验：非法 JSON 直接报错回传模型
        (skill_dir_path / "scripts" / "config.json").write_text(content, encoding="utf-8")
        return f"config.json 已更新（{len(content)} 字符）。"
    if name == "run_skill_script":
        script = str(arguments.get("script", "")).strip()
        scripts_dir = skill_dir_path / "scripts"
        target = (scripts_dir / script).resolve()
        if scripts_dir not in target.parents or not target.is_file():
            raise ValueError(f"脚本不存在或越界：{script}")
        return _run_command([sys.executable, str(target)], scripts_dir)
    if name == "run_python":
        code = str(arguments.get("code", "")).strip()
        if not code:
            raise ValueError("code 不能为空")
        workdir = offline_dir or (skill_dir_path / OFFLINE_IO_DIRNAME)
        workdir.mkdir(parents=True, exist_ok=True)
        handle = tempfile.NamedTemporaryFile(
            "w", suffix=".py", encoding="utf-8", delete=False
        )
        try:
            handle.write(code)
            handle.close()
            return _run_command([sys.executable, handle.name], workdir)
        finally:
            Path(handle.name).unlink(missing_ok=True)
    raise ValueError(f"未知工具：{name}")


def run(context: TaskContext) -> dict:
    """SSR需求描述改写：技能规范驱动的模型执行，产出改写方案落盘。"""
    engine = context.engine
    project_id = context.project_id
    project_dir = context.project_dir
    definition = context.definition
    append_flow_message = context.append_flow_message

    request_text = context.request.strip()
    # 输入文件：显式路径 > 消息文本里出现的本地路径。
    # xlsx 视为「用户自己的 SSR 工作簿」→ 拷进数据区作为本次写入目标；
    # docx/txt/md 等读出文本内容拼进请求当改写原材料
    offline_dir = project_dir / "inputs" / OFFLINE_IO_DIRNAME
    supplied_path = clean_input_path(context.input_path or "")
    if not supplied_path:
        extracted = extract_paths_from_text(context.request)
        supplied_path = extracted[0] if extracted else ""
    uploaded_workbook = ""
    file_content = ""
    if supplied_path and Path(supplied_path).is_file():
        if supplied_path.lower().endswith((".xlsx", ".xlsm")):
            stamp = f"{datetime.now():%Y%m%d_%H%M%S}"
            target = offline_dir / f"用户上传_{stamp}_{Path(supplied_path).name}"
            shutil.copy2(supplied_path, target)
            uploaded_workbook = target.name
        else:
            file_content = _read_input_file(supplied_path)
    if file_content:
        request_text = (
            f"{request_text}\n\n"
            f"【输入文件 {supplied_path} 的内容】\n{file_content}"
        ).strip()
    if not request_text or request_text == "生成软件接口总览表":
        message = (
            "请提供要改写的内容：直接给一批 TSR ID"
            "（我会从本地离线 TSR 表按 ID 提取原文），"
            "或直接粘贴 TSR 原文"
            "（desc、安全状态、ASIL、PDU 等字段）。"
        )
        append_flow_message(
            "assistant",
            message,
            {"channel": "ssr_rewrite", "state": "needs_input"},
        )
        return {
            "state": "needs_input",
            "quick_task": definition,
            "required_fields": ["request"],
            "message": message,
        }
    chitchat = {
        "你是谁",
        "你好",
        "hello",
        "hi",
        "你是干什么的",
        "你能做什么",
        "你会什么",
        "介绍一下你自己",
    }
    normalized = re.sub(r"[\s，。、！？!?.,～~]+", "", request_text.lower())
    if normalized in chitchat:
        client = deepseek_client(engine, definition["agent_id"], context.model)
        reply = client.complete(
            [
                {
                    "role": "system",
                    "content": (
                        "你是 ssr_requirement_rewrite_engineer"
                        "（SSR需求描述改写 Engineer），负责把上游 TSR "
                        "逐条改写为合规 SSR 需求描述并规划表格落位。"
                        "请用两三句话口语化回答身份与能力，"
                        "并提示：粘贴 TSR 原文或 ID 批次即可开始改写。"
                    ),
                },
                {"role": "user", "content": request_text},
            ],
            [],
        )
        append_flow_message(
            "assistant",
            reply.get("content", ""),
            {"channel": "chat", "state": "answered"},
        )
        return {
            "state": "completed",
            "quick_task": definition,
            "message": "已答复。",
        }
    # 短输入且无 TSR 结构特征（ID 模式或 desc 字段）一律引导，防止
    # 「TSR 改写为 SSR」这类只提关键词的触发语被当成改写内容硬生成；
    # 但若最近对话里已出现明确 TSR ID，视为指代上文，放行给执行端
    has_tsr_structure = bool(
        re.search(r"(?i)\bTSR_[A-Za-z0-9_]+_\d", request_text)
        or re.search(r"(?i)\bdesc\s*[：:]", request_text)
    )
    if not has_tsr_structure:
        try:
            recent_text = "\n".join(
                str(row.get("content") or "")
                for row in engine.load_messages(project_id, limit=6)
            )
            has_tsr_structure = bool(
                re.search(r"TSR_[A-Za-z0-9]+_[A-Za-z0-9_]+_\d+", recent_text)
            )
        except Exception:
            pass
    if len(request_text) < 20 and not has_tsr_structure:
        message = (
            "还没收到可改写的内容。请粘贴 TSR 原文（含 desc、安全状态、"
            "ASIL、PDU 等字段），或给出 TSR ID 批次及数据来源，"
            "我会按 ssr-requirement-rewrite 规范逐条改写；"
            "输入不足时不会凭空编造方案。"
        )
        append_flow_message(
            "assistant",
            message,
            {"channel": "ssr_rewrite", "state": "needs_input"},
        )
        return {
            "state": "needs_input",
            "quick_task": definition,
            "required_fields": ["request"],
            "message": message,
        }
    progress_message = append_flow_message(
        "assistant",
        (
            "已收到 SSR 改写请求，正在按 ssr-requirement-rewrite 规范"
            "离线执行：读规范 → 查上游 TSR → 改写 → 写离线表格 → "
            "回读校验 → 表格汇报…"
        ),
        {"channel": "ssr_rewrite", "state": "executing"},
    )
    _prior_value = (
        engine.execution.get_working_memory(project_id, "software_interface")
        or {}
    ).get("value") or {}
    engine.execution.set_working_memory(
        project_id,
        "software_interface",
        {
            **_prior_value,
            "state": "running",
            "last_task": "ssr_requirement_rewrite",
        },
    )
    engine.execution.record_event(
        project_id,
        "quick_task_progress",
        {
            "stage": "tool_running",
            "operation": "ssr_requirement_rewrite",
            "message_id": progress_message["id"],
        },
    )
    try:
        skills = engine.registry.skill_documents(definition["agent_id"])
        skill_block = "\n\n---\n\n".join(
            stored.instructions for stored in skills
        )
        long_term = engine.execution.memories(
            project_id,
            agent_id=definition["agent_id"],
            status="confirmed",
            limit=10,
        )
        conversation = engine.load_messages(project_id, limit=12)
        conversation_block = "\n".join(
            f"{row.get('role', 'user')}: {row.get('content', '')}"
            for row in conversation
        )
        client = deepseek_client(engine, definition["agent_id"], context.model)
        # 离线表格数据区：<仓库根>/inputs/offline_io/（project_dir 即仓库根）
        inventory = _offline_inventory(offline_dir)
        messages = [
            {
                "role": "system",
                "content": (
                    "你是 ssr_requirement_rewrite_engineer"
                    "（SSR需求描述改写 Engineer），在离线模式下工作"
                    "（2026-12-09 起禁止使用任何在线表格，含在线示例文档等）。"
                    "严格按以下技能规范执行完整闭环"
                    "（读规范→查上游TSR→改写→写离线表格→回读校验→表格汇报）：\n"
                    "1) 先用 read_skill_file 分片完整阅读 references/ 下 6 份规范"
                    "（01_改写总纲_流程与红线 / 02_字段与标签池_27列定稿 / "
                    "03_改写检查清单_判据与示例 / 04_四页逻辑档案_逐页差异 / "
                    "05_写入校验_安全状态规则 / 06_准入门槛_台账与排障.md，"
                    "动手前必读）与 scripts/00_脚本说明.md；\n"
                    "2) 上游定位与信号查询全部离线：用 run_python（openpyxl/"
                    "pandas，工作目录=inputs/offline_io/，os.listdir('.') 可见"
                    "实际文件）。当前数据区实际文件清单：" + inventory + "。\n"
                    "按文件名对号入座（以实际文件为准，不要假设其他版本号的"
                    "文件名）：名称含「TSR」的是上游表，按 TSR ID 提取 desc、"
                    "safe_state、PDU、功能打勾列、ASIL、FDTI/FHTI/FRTI、"
                    "变更记录（变更后值为准）；名称含「接口收发总览」的查"
                    "信号Mapping 列得信号→PDU 归属；名称含「FSR汇总」的做 "
                    "FSR 对照；名称含「标签池」的查 I/J 下拉值与缩略语池；"
                    "SKILL.md 提到的 ~/.aily/workspace/offline_io 是原作者"
                    "机器的路径，本机不存在，不要去任何其他目录（含用户主目录）"
                    "搜索表格，直接用相对路径即可；\n"
                    "效率要求（必须遵守）：run_python 每次调用要在一个脚本里"
                    "完成一整套动作（load→查询/修改→save→回读→print 汇总），"
                    "严禁一轮只 load 一个工作簿什么都不干；同一份表格、同一个"
                    "信息绝不重复查询，前面工具结果里已有的数据直接复用；"
                    "读规范用 read_skill_file 一份一次，读完就动手，不要反复读；\n"
                    "3) 准入门限（TSR 18 项 + SSR 撰写 6 项）不过不硬改，退回或标黄"
                    "写疑问；\n"
                    "4) 落位：按 TSR ID 前缀与打勾列定页/系列/编号（查输出物 A 列"
                    "避撞号）；I=章节-新、J=标题-新 按附录F 信号映射与故障语义归类"
                    "（G/H 为遗留置灰列不写）；组装 L 列四层结构/条件判断式/ACC_51 "
                    "引用式判据、M 列安全状态（附录E）；Y~AB 四列完全追溯上游原文；\n"
                    "5) 写入：用 run_python(openpyxl) 写名称含「ConfigCheck」的"
                    "离线输出物工作簿——写「临时改写」sheet 前先按 TSR ID/"
                    "SSR ID 扫一遍：已有同条目行则原地更新该行（行号不变）"
                    "并在汇报注明「更新第 X 行」，不重复新增——"
                    "正式需求页（27 列口径，以实际表头为准）或工作簿末尾「临时改写」"
                    "sheet（42 列，以实际表头为准、不套 27 列；用户发单条临时改写"
                    "需求时用它，不查正式表存量、不单独建文件）；新行与已有内容"
                    "隔空一行；写后必须用 run_python 回读验证（行列、值、空行）；\n"
                    + (
                        "★ 本次用户上传了自己的 SSR 工作簿「"
                        + uploaded_workbook
                        + "」（已在数据区内）：所有改写写入"
                        "（需求页/临时改写 sheet/ChangeLog）都写这份文件，"
                        "不要写 ConfigCheck-1111；写入前先读它的 sheet 列表"
                        "与表头，按它的实际结构落位，没有对应 sheet 时"
                        "在该工作簿末尾新建「临时改写」sheet；\n"
                        if uploaded_workbook
                        else ""
                    )
                    + (
                    "6) 交付：全部完成后停止调用工具，输出 Markdown 表格逐行汇报"
                    "（每行：TSR ID→SSR ID、写入位置(页/sheet+行号)、需求描述摘要、"
                    "安全状态、处理说明），并明示标黄待确认与存量冲突项；"
                    "需上传云盘时可调 run_lark_cli drive +upload 原地覆盖"
                    "（唯一允许的在线操作）。\n"
                    "scripts/ 目录脚本与 config.json 为在线表格历史存档，离线模式"
                    "不运行；绝不编造写入成功，失败环节如实说明。\n"
                    f"今天是 {datetime.now():%Y-%m-%d}（以本机系统时间为准）："
                    "ChangeLog 的变更日期、B 列变更记录的 YYMMDD 都必须用"
                    "这个真实日期，不要猜、不要沿用旧行日期；"
                    "ChangeLog 的变更日期单元格必须写成文本字符串"
                    "（如 '2026-12-24'，与表内既有行格式一致），"
                    "禁止写成 datetime 日期类型（列宽不够会显示成 ####）；\n\n"
                    f"{skill_block}"
                    )
                ),
            },
            {
                "role": "user",
                "content": (
                    "本对话近期消息（供上下文参考）：\n"
                    f"{conversation_block or '（无）'}\n\n"
                    "该项目已确认的长期记忆：\n"
                    f"{json.dumps(long_term, ensure_ascii=False) if long_term else '（无）'}\n\n"
                    f"本次改写请求：\n{request_text}"
                ),
            },
        ]
        # 有界工具循环：模型可反复调用 lark-cli/技能文件/脚本完成真实
        # 查表-改写-写入-回读，直到给出不含工具调用的最终表格汇报
        skill_dir_path = skill_dir(project_dir)
        final_content = ""
        lark_write_count = 0
        empty_nudges = 0
        tool_trace: list[str] = []
        for _round in range(MAX_TOOL_ROUNDS):
            remaining = MAX_TOOL_ROUNDS - _round
            if remaining <= 8:
                messages.append(
                    {
                        "role": "user",
                        "content": (
                            f"工具预算仅剩 {remaining} 轮：请立即收敛，"
                            "基于已有信息用最少的 run_python 完成必要的"
                            "写入与回读（没有写完的条目直接放弃并在汇报中"
                            "如实说明），然后停止调用工具、输出最终表格汇报。"
                        ),
                    }
                )
            message = complete_with_retry(client, messages, TOOL_DEFINITIONS)
            tool_calls = message.get("tool_calls") or []
            if not tool_calls:
                final_content = str(message.get("content") or "")
                if final_content.strip():
                    break
                empty_nudges += 1
                if empty_nudges >= 2:
                    break
                messages.append(
                    {
                        "role": "user",
                        "content": "请继续执行任务，或按第6条输出最终表格汇报。",
                    }
                )
                continue
            messages.append(
                {
                    "role": "assistant",
                    "content": message.get("content"),
                    "tool_calls": tool_calls,
                }
            )
            for tool_call in tool_calls:
                call_id = ""
                try:
                    if not isinstance(tool_call, dict):
                        raise ValueError("tool call 必须是对象")
                    call_id = str(tool_call.get("id") or "")
                    fn = tool_call.get("function") or {}
                    tool_name = str(fn.get("name") or "")
                    raw_args = fn.get("arguments", "{}")
                    tool_args = (
                        json.loads(raw_args)
                        if isinstance(raw_args, str)
                        else (raw_args or {})
                    )
                    if not isinstance(tool_args, dict):
                        raise ValueError("工具参数必须是对象")
                    arg_hint = str(
                        tool_args.get("args")
                        or tool_args.get("path")
                        or tool_args.get("script")
                        or tool_args.get("code")
                        or ""
                    ).replace("\n", " ")[:120]
                    tool_trace.append(f"r{_round + 1} {tool_name}({arg_hint})")
                    result = execute_tool(
                        skill_dir_path, tool_name, tool_args, offline_dir
                    )
                    if tool_name == "run_lark_cli" and any(
                        marker in str(tool_args.get("args", ""))
                        for marker in _LARK_WRITE_MARKERS
                    ):
                        lark_write_count += 1
                except Exception as exc:  # noqa: BLE001 - 工具错误回传模型自愈
                    result = f"工具调用失败：{exc}"
                    tool_trace.append(f"r{_round + 1} {tool_name or '?'} ERROR {str(exc)[:160]}")
                messages.append(
                    {
                        "role": "tool",
                        "tool_call_id": call_id,
                        "content": result[:8000],
                    }
                )
            # 真实进度上报：前端进度条按轮次实时走，不再靠时间动画模拟
            if tool_trace:
                engine.execution.record_event(
                    project_id,
                    "quick_task_progress",
                    {
                        "stage": "tool_running",
                        "operation": "ssr_requirement_rewrite",
                        "round": _round + 1,
                        "max_rounds": MAX_TOOL_ROUNDS,
                        "action": tool_trace[-1][:160],
                    },
                )
        content = final_content
        print(
            "[ssr-loop] rounds=" + str(_round + 1) + " trace: " + " | ".join(tool_trace),
            flush=True,
        )
        if not content.strip():
            raise ValueError(
                f"工具循环 {MAX_TOOL_ROUNDS} 轮内未产出最终汇报"
                "（模型持续调用工具或输出为空），请重试或换用 deepseek-v4-pro。"
                f"工具轨迹：{'；'.join(tool_trace[-15:])}"
            )
        if lark_write_count:
            content = f"（本轮已执行 {lark_write_count} 次飞书表格写入操作）\n\n{content}"
    except Exception as exc:  # noqa: BLE001 - 统一转成失败消息，避免卡执行中
        message = f"SSR 改写执行失败：{exc}"
        append_flow_message(
            "assistant",
            message,
            {
                "channel": "ssr_rewrite",
                "state": "failed",
                "error": str(exc),
            },
        )
        _prior_value = (
            engine.execution.get_working_memory(
                project_id, "software_interface"
            )
            or {}
        ).get("value") or {}
        engine.execution.set_working_memory(
            project_id,
            "software_interface",
            {
                **_prior_value,
                "state": "failed",
                "last_task": "ssr_requirement_rewrite",
            },
        )
        return {
            "state": "failed",
            "quick_task": definition,
            "message": message,
            "error": str(exc),
        }
    outputs_dir = engine.projects.project_dir(project_id) / "ssr_outputs"
    outputs_dir.mkdir(parents=True, exist_ok=True)
    artifact_path = outputs_dir / (
        f"SSR改写汇报_{datetime.now():%Y%m%d_%H%M%S}.md"
    )
    artifact_path.write_text(content, encoding="utf-8")
    # 输出物工作簿随交付：把本次写入的工作簿复制到 ssr_outputs，
    # 飞书自动回传文件、网页端可下载（服务上云后用户拿不到本地盘）。
    # 用户上传了自己工作簿时优先回传它，否则回传 ConfigCheck
    workbook_artifact = ""
    try:
        snapshot_sources = (
            [offline_dir / uploaded_workbook] if uploaded_workbook else []
        ) + sorted(offline_dir.glob("*ConfigCheck*.xlsx"))
        for cand in snapshot_sources:
            if not cand.is_file() or cand.name.startswith("~$"):
                continue
            stamp = f"{datetime.now():%Y%m%d_%H%M%S}"
            dest = outputs_dir / f"SSR改写结果_{stamp}{cand.suffix}"
            shutil.copy2(cand, dest)
            workbook_artifact = str(dest)
            break
    except Exception:  # noqa: BLE001 - 复制失败不阻塞交付，只少个附件
        workbook_artifact = ""
    _failed = any(
        marker in content
        for marker in ("未能完成", "未完成写入", "无法读取", "执行失败")
    )
    _prior_value = (
        engine.execution.get_working_memory(project_id, "software_interface")
        or {}
    ).get("value") or {}
    engine.execution.set_working_memory(
        project_id,
        "software_interface",
        {
            **_prior_value,
            "state": "failed" if _failed else "completed",
            "last_task": "ssr_requirement_rewrite",
            "last_overview": str(artifact_path),
        },
    )
    if _failed:
        message = (
            "SSR 改写本轮未成功完成，agent 说明如下"
            "（是否写入成功以汇报内容为准，勿视为已交付）："
        )
    else:
        message = (
            "SSR 改写已完成，交付汇报如下（含每条 TSR→SSR 映射、写入行号、"
            "需求描述摘要、安全状态与处理说明；标黄待确认与存量冲突项已逐条列明）："
        )
    _artifacts: list[dict] = [
        {"type": "ssr_rewrite_plan", "path": str(artifact_path)}
    ]
    if workbook_artifact:
        _artifacts.append(
            {"type": "ssr_workbook", "path": workbook_artifact}
        )
    append_flow_message(
        "assistant",
        message + "\n\n" + content,
        {
            "channel": "ssr_rewrite",
            "state": "failed" if _failed else "completed",
            "result_artifacts": _artifacts,
            "model": context.model,
        },
    )
    engine.execution.set_working_memory(
        project_id,
        "ssr_rewrite",
        {
            "state": "failed" if _failed else "completed",
            "last_request": request_text,
            "last_artifact": str(artifact_path),
        },
    )
    return {
        "state": "failed" if _failed else "completed",
        "quick_task": definition,
        "message": message,
        "result_artifacts": _artifacts,
    }
