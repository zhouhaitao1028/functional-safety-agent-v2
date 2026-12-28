from __future__ import annotations

from dataclasses import replace
from functools import partial
from hashlib import sha256
from pathlib import Path
import asyncio
import json
import re
import shlex
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
from datetime import datetime
from typing import Literal
import uuid

from fastapi import FastAPI, File, HTTPException, Query, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

from .. import __version__
from ..agents.registry import find_skill_dir
from ..errors import ContractError, FunctionalSafetyError
from ..knowledge import StageCatalog
from ..knowledge.index import KnowledgeIndex
from ..knowledge.parsers import parse_asset
from ..knowledge.wiki import WikiBuilder
from ..model import OpenAICompatibleChatClient
from ..orchestration import (
    DynamicWorkEngine,
    ManagerRuntime,
    SoftwareInterfaceIntentRuntime,
    WorkflowRuntime,
)


DEEPSEEK_MODELS = (
    {
        "id": "deepseek-flash",
        "title": "DeepSeek Flash",
        "description": "速度优先，适合常规路由与工作计划。",
        "recommended": True,
    },
    {
        "id": "deepseek-v4-pro",
        "title": "DeepSeek V4 Pro",
        "description": "能力优先，适合复杂多阶段任务规划。",
        "recommended": False,
    },
)
DEEPSEEK_MODEL_IDS = {item["id"] for item in DEEPSEEK_MODELS}


class ProjectCreate(BaseModel):
    project_id: str = Field(default="", max_length=80)
    title: str = Field(default="", max_length=200)


class SourceInput(BaseModel):
    id: str = Field(min_length=1, max_length=80)
    type: str = Field(default="", max_length=120)
    location: str = Field(min_length=1)


class ManagerPlanRequest(BaseModel):
    request: str = Field(min_length=1)
    inputs: list[SourceInput] = Field(default_factory=list)
    include_draft_knowledge: bool = False
    max_tool_rounds: int = Field(default=8, ge=2, le=16)
    model: Literal["deepseek-flash", "deepseek-v4-pro"] = "deepseek-flash"


class SoftwareInterfacePlanRequest(BaseModel):
    """Deterministic web-console template for one interface Engineer task."""

    operation: Literal[
        "analyze_package", "generate_overview", "compare_overviews"
    ]
    primary_path: str = Field(min_length=1)
    secondary_path: str = ""
    engine: Literal["fast", "auto"] = "fast"
    compare_to_existing: bool = False
    max_evidence: int = Field(default=1000, ge=1, le=10000)
    max_findings: int = Field(default=500, ge=1, le=5000)
    timeout_seconds: int = Field(default=1200, ge=30, le=7200)


class ApprovalRequest(BaseModel):
    reviewer: str = Field(min_length=1, max_length=160)
    decision: str = Field(default="approved", pattern="^(approved|rejected)$")
    comment: str = Field(default="", max_length=2000)


class WorkflowRunRequest(BaseModel):
    query: str = Field(default="", max_length=1000)
    include_draft_knowledge: bool = False
    max_tool_rounds: int = Field(default=8, ge=1, le=16)
    max_findings: int = Field(default=100, ge=1, le=5000)
    max_parallel: int = Field(default=1, ge=1, le=32)
    lease_seconds: int = Field(default=120, ge=5, le=3600)
    max_attempts: int = Field(default=3, ge=1, le=20)
    model: Literal["deepseek-flash", "deepseek-v4-pro"] = "deepseek-flash"


class QuickTaskRunRequest(BaseModel):
    request: str = Field(default="生成软件接口总览表", max_length=20000)
    # 路径可选：为空时由「消息文本提取 > 工作记忆」智能解析链补齐
    input_path: str = ""
    secondary_input_path: str = ""
    max_evidence: int = Field(default=1000, ge=1, le=10000)
    model: Literal["deepseek-flash", "deepseek-v4-pro"] = "deepseek-flash"


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=4000)
    project_id: str = ""
    model: Literal["deepseek-flash", "deepseek-v4-pro"] = "deepseek-flash"


class RouteIntentRequest(BaseModel):
    text: str = Field(min_length=1, max_length=8000)
    project_id: str = ""


QUICK_TASKS = {
    "interface_generation": {
        "id": "interface_generation",
        "title": "软件接口任务",
        "description": "理解生成、对比或分析意图，再由确定性工具执行并校验。",
        "agent_id": "software_interface_engineer",
        "input_label": "软件接口包路径",
        "input_type": "software_interface_package",
        "plan_approval": "automatic",
        "result_approval": "human",
    },
    "ssr_requirement_rewrite": {
        "id": "ssr_requirement_rewrite",
        "title": "SSR需求描述改写",
        "description": "按 ssr-requirement-rewrite 规范把上游 TSR 逐条改写为合规 SSR 需求描述，输出列值规划、准入自评与待确认清单。",
        "agent_id": "ssr_requirement_rewrite_engineer",
        "input_label": "TSR 批次或原文",
        "input_type": "text",
        "plan_approval": "automatic",
        "result_approval": "human",
    },
}

# 每个项目一把执行锁：快速任务已改为后台线程异步执行，防止并发跑同一项目
_project_locks: dict[str, threading.Lock] = {}


def _software_interface_workplan(
    body: SoftwareInterfacePlanRequest, *, run_key: str = ""
) -> dict:
    """Build the same strict contract that Manager should produce for this Agent."""
    if run_key and not all(
        character.isalnum() or character in "-_" for character in run_key
    ):
        raise ContractError("software interface run key contains unsafe characters")
    if body.operation == "compare_overviews":
        if not body.secondary_path.strip():
            raise FunctionalSafetyError(
                "compare_overviews requires both new and old overview paths"
            )
        inputs = [
            {
                "id": "IN-NEW-OVERVIEW",
                "type": "interface_overview",
                "location": _clean_input_path(body.primary_path),
            },
            {
                "id": "IN-OLD-OVERVIEW",
                "type": "interface_overview",
                "location": body.secondary_path.strip(),
            },
        ]
        title = "比较新旧软件接口总览"
        goal = "比较新旧软件接口总览并输出带哈希和行级证据的结构化差异"
        artifact = "01_software_interface_comparison.json"
        parameters = {
            "operation": body.operation,
            "max_evidence": body.max_evidence,
            "timeout_seconds": body.timeout_seconds,
        }
    else:
        inputs = [
            {
                "id": "IN-INTERFACE-PACKAGE",
                "type": "software_interface_package",
                "location": _clean_input_path(body.primary_path),
            }
        ]
        if body.operation == "generate_overview":
            title = "生成并校验软件接口总览表"
            goal = "使用确定性引擎生成软件接口总览，并执行字段及 AA/AB 独立校验"
            artifact = "01_software_interface_generation.json"
            parameters = {
                "operation": body.operation,
                "engine": body.engine,
                "compare_to_existing": body.compare_to_existing,
                "max_evidence": body.max_evidence,
                "timeout_seconds": body.timeout_seconds,
            }
        else:
            title = "分析软件接口包"
            goal = "分析接口字典、跨应用层收发链路和 Unit2ComponentConfig"
            artifact = "01_software_interface_analysis.json"
            parameters = {
                "operation": body.operation,
                "max_findings": body.max_findings,
            }

    plan_suffix = f"-{run_key}" if run_key else ""
    artifact_path = Path(artifact)
    if run_key:
        artifact = f"{artifact_path.stem}_{run_key}{artifact_path.suffix}"
    work_item_id = f"W01-{run_key}" if run_key else "W01"
    output_id = (
        f"OUT-SOFTWARE-INTERFACE-TASK-{run_key}"
        if run_key
        else "OUT-SOFTWARE-INTERFACE-TASK"
    )

    return {
        "id": f"software-interface-{body.operation.replace('_', '-')}{plan_suffix}",
        "version": "1.0.0",
        "goal": goal,
        "inputs": inputs,
        "work_items": [
            {
                "id": work_item_id,
                "title": title,
                "agent_id": "software_interface_engineer",
                "depends_on": [],
                "input_refs": [item["id"] for item in inputs],
                "parameters": parameters,
                "output": {
                    "id": output_id,
                    "type": "software_interface_task_result",
                    "artifact": artifact,
                },
                "approval_required": True,
            }
        ],
    }


def _clean_input_path(raw: str) -> str:
    """Normalize pasted paths: strip wrapping quotes added by Windows “复制文件地址”."""
    value = raw.strip()
    while value and value[0] in {'"', "'"}:
        value = value[1:].lstrip()
    while value and value[-1] in {'"', "'"}:
        value = value[:-1].rstrip()
    return value


_PATH_PATTERN = re.compile(r"[A-Za-z]:[\\/][^\s\"'，。；；！？]+")


def _extract_paths_from_text(text: str) -> list[str]:
    """Extract plausible file paths mentioned in free-form user text."""
    paths: list[str] = []
    for match in _PATH_PATTERN.findall(text or ""):
        cleaned = _clean_input_path(match)
        if cleaned and cleaned not in paths and Path(cleaned).exists():
            paths.append(cleaned)
    return paths


_OVERVIEW_EXTS = {".xlsx", ".xlsm", ".xltx", ".xltm"}


def _is_overview_workbook(path: str) -> bool:
    """compare_overviews 的输入必须是 Excel 总览表，压缩包等接口包不可比较。"""
    return Path(path).suffix.lower() in _OVERVIEW_EXTS


def _suggested_old_overview(primary: str, memory: dict) -> str:
    """Pick a previous overview as the old-version candidate for comparisons."""
    last_inputs = memory.get("last_inputs") or {}
    candidates = [
        memory.get("last_overview") or "",
        last_inputs.get("primary_input") or "",
        last_inputs.get("secondary_input") or "",
    ]
    for candidate in candidates:
        if (
            candidate
            and candidate != primary
            and Path(candidate).exists()
        ):
            return candidate
    return ""


def _infer_input_type(path: str) -> str:
    """Guess the structured input type from the path's name/extension."""
    name = Path(path).name
    lowered = name.lower()
    if ("overview" in lowered or "总览" in name) and lowered.endswith(
        (".json", ".xlsx", ".csv")
    ):
        return "interface_overview"
    return "software_interface_package"


def _ordered_interface_overviews(
    primary_path: str, secondary_path: str, ordering: str
) -> tuple[str, str]:
    """Return deterministic new/old paths without letting the model inspect files."""
    primary = _clean_input_path(primary_path)
    secondary = _clean_input_path(secondary_path)
    if ordering == "input_order":
        return primary, secondary
    if ordering != "modification_time":
        raise ContractError(f"unsupported interface version ordering: {ordering}")
    try:
        first = Path(primary).resolve(strict=True)
        second = Path(secondary).resolve(strict=True)
    except OSError as exc:
        raise ContractError(f"cannot inspect interface overview timestamp: {exc}") from exc
    if not first.is_file() or not second.is_file():
        raise ContractError("version timestamp ordering requires two overview files")
    if first.stat().st_mtime_ns >= second.stat().st_mtime_ns:
        return str(first), str(second)
    return str(second), str(first)


def _explicit_modification_time_rule(request: str) -> bool:
    normalized = request.casefold().replace(" ", "")
    return any(
        marker in normalized
        for marker in (
            "修改时间",
            "更新时间",
            "时间较晚",
            "时间更晚",
            "时间更新",
            "时间更接近",
            "最近修改",
            "mtime",
        )
    )


def _deepseek_client(
    engine: DynamicWorkEngine, agent_id: str, model: str
) -> OpenAICompatibleChatClient:
    if model not in DEEPSEEK_MODEL_IDS:
        raise ContractError(f"unsupported DeepSeek model: {model}")
    config = engine.registry.resolve_api(agent_id)
    if "api.deepseek.com" not in config.base_url:
        raise ContractError(
            f"agent {agent_id} is not configured for the DeepSeek API"
        )
    return OpenAICompatibleChatClient(replace(config, model=model))


# ---------------------------------------------------------------------------
# SSR 需求描述改写：agent 工具循环（对应 skills/ssr-requirement-rewrite）
# ---------------------------------------------------------------------------

_SSR_SKILL_DIRNAME = "ssr-requirement-rewrite"
_SSR_OFFLINE_IO_DIRNAME = "offline_io"
_SSR_LARK_MODULES = ("base", "sheets", "drive")
_SSR_LARK_WRITE_MARKERS = (
    "+cells-set",
    "+dim-insert",
    "+dropdown-set",
    "+dropdown-update",
)
_SSR_TOOL_TIMEOUT_SECONDS = 180
_SSR_TOOL_OUTPUT_LIMIT = 4000
_SSR_MAX_TOOL_ROUNDS = 48

_SSR_TOOL_DEFINITIONS = [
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
                "data/offline_io/（离线 xlsx 数据区：上游 TSR、输出物工作簿、"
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
_CHAT_TOOL_DEFS = [
    tool
    for tool in _SSR_TOOL_DEFINITIONS
    if tool["function"]["name"] == "run_python"
]


def _ssr_complete_with_retry(client: object, messages: list, tools: list, attempts: int = 3):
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


def _ssr_skill_dir(project_dir: Path) -> Path:
    nested = find_skill_dir(project_dir / "skills", _SSR_SKILL_DIRNAME)
    if nested is None:
        raise ContractError(f"missing skill package: {_SSR_SKILL_DIRNAME}")
    return nested.resolve()


def _ssr_offline_inventory(offline_dir: Path) -> str:
    """运行时扫描离线数据区，生成实际文件清单（提示词不写死版本化文件名）。"""
    names = sorted(p.name for p in offline_dir.glob("*.xlsx"))
    return "、".join(names) if names else "（空：无任何 xlsx，查表与写入均无法执行）"


def _read_ssr_input_file(path_str: str, limit: int = 12000) -> str:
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


def _truncate_tool_output(text: str, limit: int = _SSR_TOOL_OUTPUT_LIMIT) -> str:
    text = text.strip() or "（无输出）"
    if len(text) <= limit:
        return text
    head = text[: limit // 2]
    tail = text[-(limit - len(head) - 24) :]
    return f"{head}\n…[输出过长，已截断，原文 {len(text)} 字符]…\n{tail}"


def _run_ssr_command(command: list[str], cwd: Path | None) -> str:
    try:
        proc = subprocess.run(
            command,
            cwd=str(cwd) if cwd else None,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=_SSR_TOOL_TIMEOUT_SECONDS,
        )
    except FileNotFoundError as exc:
        raise ValueError(
            f"可执行文件不存在：{command[0]}（未安装或不在 PATH 中）"
        ) from exc
    except subprocess.TimeoutExpired as exc:
        raise ValueError(
            f"命令执行超时（>{_SSR_TOOL_TIMEOUT_SECONDS}s）：{' '.join(command[:4])}…"
        ) from exc
    output = proc.stdout or ""
    if proc.stderr:
        output += "\n[stderr]\n" + proc.stderr
    if proc.returncode != 0:
        output = f"[退出码 {proc.returncode}]\n{output}"
    return _truncate_tool_output(output)


def _execute_ssr_tool(
    skill_dir: Path,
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
        if parts[0] not in _SSR_LARK_MODULES:
            raise ValueError(f"仅允许 lark-cli 模块：{'/'.join(_SSR_LARK_MODULES)}")
        return _run_ssr_command(["lark-cli", *shlex.split(args)], None)
    if name == "read_skill_file":
        rel = str(arguments.get("path", "")).strip().replace("\\", "/")
        if not rel or rel.startswith("/"):
            raise ValueError("path 必须是技能包内相对路径")
        target = (skill_dir / rel).resolve()
        if skill_dir not in target.parents:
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
        (skill_dir / "scripts" / "config.json").write_text(content, encoding="utf-8")
        return f"config.json 已更新（{len(content)} 字符）。"
    if name == "run_skill_script":
        script = str(arguments.get("script", "")).strip()
        scripts_dir = skill_dir / "scripts"
        target = (scripts_dir / script).resolve()
        if scripts_dir not in target.parents or not target.is_file():
            raise ValueError(f"脚本不存在或越界：{script}")
        return _run_ssr_command([sys.executable, str(target)], scripts_dir)
    if name == "run_python":
        code = str(arguments.get("code", "")).strip()
        if not code:
            raise ValueError("code 不能为空")
        workdir = offline_dir or (skill_dir / _SSR_OFFLINE_IO_DIRNAME)
        workdir.mkdir(parents=True, exist_ok=True)
        handle = tempfile.NamedTemporaryFile(
            "w", suffix=".py", encoding="utf-8", delete=False
        )
        try:
            handle.write(code)
            handle.close()
            return _run_ssr_command([sys.executable, handle.name], workdir)
        finally:
            Path(handle.name).unlink(missing_ok=True)
    raise ValueError(f"未知工具：{name}")


def create_app(
    root: Path | None = None,
    project_root: Path | None = None,
) -> FastAPI:
    project_dir = (root or Path(__file__).resolve().parents[3]).resolve()
    engine = DynamicWorkEngine(project_dir, project_root=project_root)
    static_dir = Path(__file__).resolve().parent / "static"
    dist_dir = static_dir / "dist"
    dist_index = dist_dir / "index.html"
    legacy_index = static_dir / "legacy.html"

    def _console_response() -> FileResponse:
        if dist_index.is_file():
            return FileResponse(
                dist_index,
                headers={"Cache-Control": "no-store, max-age=0"},
            )
        return FileResponse(
            legacy_index,
            headers={"Cache-Control": "no-store, max-age=0"},
        )

    app = FastAPI(
        title="Functional Safety Agent V2",
        version=__version__,
        description="Manager-routed functional-safety Agent test API",
    )
    app.state.engine = engine
    app.mount("/static", StaticFiles(directory=static_dir), name="static")

    @app.exception_handler(FunctionalSafetyError)
    async def functional_safety_error(_, exc: FunctionalSafetyError):
        return JSONResponse(
            status_code=409,
            content={"error": exc.__class__.__name__, "detail": str(exc)},
        )

    @app.exception_handler(FileNotFoundError)
    async def file_not_found(_, exc: FileNotFoundError):
        return JSONResponse(
            status_code=404,
            content={"error": "FileNotFoundError", "detail": str(exc)},
        )

    @app.get("/", include_in_schema=False)
    async def home():
        return _console_response()

    @app.get("/legacy", include_in_schema=False)
    async def legacy_console():
        return FileResponse(
            legacy_index,
            headers={"Cache-Control": "no-store, max-age=0"},
        )

    @app.get("/api/health")
    async def health():
        return {
            "status": "ok",
            "version": __version__,
            "project_root": str(engine.projects.root),
        }

    @app.get("/api/agents")
    async def agents():
        return [
            {
                "id": agent.id,
                "title": agent.title,
                "role": agent.role,
                "kind": agent.kind,
                "business": agent.business,
                "consumes": agent.consumes,
                "optional_consumes": agent.optional_consumes,
                "produces": agent.produces,
                "approval_required": agent.approval_required,
                "automatic_executor": engine.automatic_executor(agent.id),
            }
            for agent in engine.registry.list()
        ]

    @app.get("/api/models")
    async def models():
        """Return the safe model allowlist; never expose provider credentials."""
        return list(DEEPSEEK_MODELS)

    # 流程环节知识图谱：环节 → 指南/模板 → 工程师 skill → harness 注入包
    stage_catalog = StageCatalog(project_dir)

    # RAG 知识库（公司模板文档引用层的元数据 + Wiki 页服务）
    knowledge_db = project_dir / "data" / "knowledge" / "knowledge.db"
    rag_index = KnowledgeIndex(knowledge_db) if knowledge_db.is_file() else None
    wiki_dir = project_dir / "data" / "wiki"

    # Wiki 静态挂载：页面内相对链接（目录页 ↔ 文档页）在同级路径下自然解析，
    # 不会落入 /api/... 的 SPA fallback 404。目录尚未构建时不挂载，走下面的按需路由。
    wiki_static_ready = wiki_dir.is_dir()
    if wiki_static_ready:
        app.mount(
            "/api/knowledge/wiki",
            StaticFiles(directory=wiki_dir, html=True),
            name="knowledge-wiki",
        )

    def _wiki_page_url(doc_id: str, title: str) -> str:
        """Wiki 文档页的稳定 URL；未挂载静态目录时退回按需 API 路由。"""
        filename = WikiBuilder._filename(doc_id, title)
        if wiki_static_ready:
            return f"/api/knowledge/wiki/{filename}"
        return f"/api/knowledge/rag-docs/{doc_id}/wiki"

    def _rag_doc_meta(doc_id: str) -> dict | None:
        """按 id 取知识库文档元数据；未知 id 返回 None（引用悬空时优雅降级）。"""
        if rag_index is None:
            return None
        try:
            doc = rag_index.get_document(doc_id)
        except sqlite3.Error:
            return None
        if not doc:
            return None
        return {
            "id": doc["id"],
            "title": doc.get("title") or doc["id"],
            "status": doc.get("status", "draft"),
            "kind": doc.get("kind", ""),
            "wiki_url": _wiki_page_url(doc["id"], doc.get("title") or doc["id"]),
        }

    def _attach_rag_docs(payload: dict) -> dict:
        """把 stage 返回的 rag_document_ids 展开为完整文档引用清单。"""
        ids = payload.pop("rag_document_ids", [])
        payload["rag_documents"] = [
            meta for doc_id in ids if (meta := _rag_doc_meta(doc_id)) is not None
        ]
        return payload

    @app.get("/api/knowledge/stages")
    async def knowledge_stages():
        """流程环节链与各环节的知识资产、skill 完成度。"""
        return stage_catalog.stages()

    @app.get("/api/knowledge/rag-docs/{doc_id}/wiki")
    async def knowledge_rag_doc_wiki(doc_id: str):
        """兼容入口：重定向到 Wiki 静态页；未构建时提示先执行 wiki-build。"""
        meta = _rag_doc_meta(doc_id)
        if meta is None:
            raise HTTPException(status_code=404, detail=f"unknown knowledge document: {doc_id}")
        if wiki_static_ready:
            return RedirectResponse(url=meta["wiki_url"], status_code=307)
        suffix = sha256(doc_id.encode("utf-8")).hexdigest()[:8]
        matches = sorted(wiki_dir.glob(f"*-{suffix}.html"))
        if not matches:
            raise HTTPException(
                status_code=404,
                detail="wiki page not built yet; run `python run.py wiki-build` first",
            )
        return FileResponse(matches[0], media_type="text/html")

    @app.get("/api/knowledge/stages/{stage_id}/context-pack")
    async def knowledge_stage_context_pack(stage_id: str):
        """harness 检索预览：该环节 skill + 指南模板全文 + 上下游依据 + 公司文档引用。"""
        return _attach_rag_docs(stage_catalog.context_pack(stage_id))

    @app.get("/api/knowledge/stages/{stage_id}")
    async def knowledge_stage(stage_id: str):
        return _attach_rag_docs(stage_catalog.stage(stage_id))

    @app.get("/api/knowledge/traceability")
    async def knowledge_traceability():
        """追溯确认线的知识供给：契约 skill + 确定性工具清单（零臆想层）。"""
        skill_dir = find_skill_dir(
            project_dir / "skills", "fusa-software-interface-traceability"
        )
        skill_path = (
            skill_dir / "SKILL.md"
            if skill_dir is not None
            else project_dir / "skills" / "fusa-software-interface-traceability" / "SKILL.md"
        )
        skill: dict = {"name": "fusa-software-interface-traceability", "description": "", "source_path": "", "body": ""}
        if skill_path.is_file():
            raw = skill_path.read_text(encoding="utf-8")
            front, body = "", raw
            if raw.startswith("---"):
                _, front, body = raw.split("---", 2)
            meta: dict[str, str] = {}
            for line in front.splitlines():
                if ":" in line:
                    key, _, value = line.partition(":")
                    meta[key.strip()] = value.strip()
            skill = {
                "name": meta.get("name", "fusa-software-interface-traceability"),
                "description": meta.get("description", ""),
                "source_path": str(skill_path.relative_to(project_dir)),
                "body": body.strip(),
            }
        from ..interface_tools.mcp_server import InterfaceMcpServer

        tool_defs = {
            tool["name"].removeprefix("fusa_interface_"): tool
            for tool in InterfaceMcpServer.tool_definitions()
        }
        mcp_tools = [
            {"name": tool["name"], "description": tool.get("description", "")}
            for tool in InterfaceMcpServer.tool_definitions()
        ]
        algorithms = [
            {
                "id": "asil-lookup",
                "name": "ASIL 等级查表",
                "description": "S/E/C 参数按 ISO 26262 Part 3 附表确定性映射 ASIL 等级，纯查表无模型参与",
            },
            {
                "id": "fta-minimal-cutsets",
                "name": "FTA 最小割集",
                "description": "故障树布尔化后用确定性算法求解最小割集，输出可复核的割集清单",
            },
            {
                "id": "traceability-coverage",
                "name": "追溯覆盖率校验",
                "description": "需求-架构-测试追溯链按 ID 关系做覆盖率核对，缺口即告警，禁止模型补全",
            },
        ]
        # 追溯线环节链：按 config/stages/traceability.json 组织，每环节挂工具与 skill 契约锚点
        trace_config_path = project_dir / "config" / "stages" / "traceability.json"
        trace_stages: list[dict] = []
        if trace_config_path.is_file():
            trace_cfg = json.loads(trace_config_path.read_text(encoding="utf-8"))
            for row in trace_cfg.get("stages", []):
                tools = []
                for tool_id in row.get("tools", []):
                    definition = tool_defs.get(tool_id, {})
                    tools.append(
                        {
                            "id": tool_id,
                            "mcp_name": f"fusa_interface_{tool_id}",
                            "description": definition.get("description", ""),
                        }
                    )
                trace_stages.append(
                    {
                        "id": row["id"],
                        "name": row["name"],
                        "order": int(row.get("order", 0)),
                        "description": row.get("description", ""),
                        "tools": tools,
                        "skill_refs": row.get("skill_refs", []),
                    }
                )
        return {
            "task": trace_cfg.get("task", "") if trace_config_path.is_file() else "",
            "skill": skill,
            "trace_stages": trace_stages,
            "mcp_tools": mcp_tools,
            "algorithms": algorithms,
            "principle": "所有专业结论由确定性工具产出，模型只负责任务理解与结果解释；每个输出携带输入/输出 SHA-256 与证据锚点，关键节点人工确认。",
        }

    @app.get("/api/knowledge/guides/{guide_id}")
    async def knowledge_guide(guide_id: str):
        return stage_catalog.guide(guide_id)

    @app.get("/api/quick-tasks")
    async def quick_tasks():
        """Discover fixed Agent routes exposed as low-friction task channels."""
        rows = [dict(item) for item in QUICK_TASKS.values()]
        interface_package = project_dir.parent / "外部接口生成与对比工具.zip"
        if interface_package.is_file():
            for item in rows:
                if item["id"] == "interface_generation":
                    item["default_input_path"] = str(interface_package)
        return rows

    @app.get("/api/projects")
    async def projects():
        rows = []
        if engine.projects.root.exists():
            for manifest in engine.projects.root.glob("*/project.json"):
                try:
                    value = json.loads(manifest.read_text(encoding="utf-8"))
                    if not value.get("deleted_at"):
                        rows.append(value)
                except (OSError, json.JSONDecodeError):
                    continue
        return sorted(rows, key=lambda row: row.get("created_at", ""), reverse=True)

    @app.post("/api/projects", status_code=201)
    async def create_project(body: ProjectCreate):
        title = body.title.strip() or body.project_id.strip()
        return engine.projects.init_named_project(title)

    @app.get("/api/projects/{project_id}")
    async def project(project_id: str):
        return engine.projects.load_project(project_id)

    @app.delete("/api/projects/{project_id}")
    async def archive_project(project_id: str):
        # 硬删除：项目目录（含消息、产物、接口输出、上传材料）+ 执行库中的全部行
        manifest = engine.projects.delete_project(project_id)
        removed_rows = engine.execution.purge_project(project_id)
        return {
            "state": "deleted",
            "project": manifest,
            "purged_rows": removed_rows,
        }

    @app.post("/api/projects/{project_id}/restore")
    async def restore_project(project_id: str):
        return {
            "state": "active",
            "project": engine.projects.restore_project(project_id, "web-user"),
        }

    @app.post("/api/route_intent")
    async def route_intent(body: RouteIntentRequest):
        """LLM 意图路由：供飞书机器人替代关键词规则堆栈判定消息去向。"""
        engine = app.state.engine
        state_line = ""
        history_block = ""
        if body.project_id:
            try:
                _state_map = {
                    "completed": "已完成",
                    "failed": "失败",
                    "running": "执行中",
                    "executing": "执行中",
                    "needs_input": "等待补充输入",
                }
                memory_value = (
                    engine.execution.get_working_memory(
                        body.project_id, "software_interface"
                    )
                    or {}
                ).get("value") or {}
                last_task = str(memory_value.get("last_task") or "")
                last_overview = str(memory_value.get("last_overview") or "")
                state_line = (
                    "\n[当前项目状态] "
                    f"任务状态：{_state_map.get(str(memory_value.get('state', '')), '空闲')}；"
                    f"最近任务：{last_task or '无'}；"
                    f"最近产物：{Path(last_overview).name if last_overview else '无'}"
                )
            except Exception:
                state_line = "\n[当前项目状态] 任务状态：空闲"
            try:
                history = engine.load_messages(body.project_id, limit=8)
                recent = [
                    f"{'用户' if row.get('role') == 'user' else '助手'}: "
                    f"{str(row.get('content') or '')[:300]}"
                    for row in history[-6:]
                    if row.get("role") in ("user", "assistant")
                    and str(row.get("content") or "").strip()
                ]
                if recent:
                    history_block = "\n[最近对话]\n" + "\n".join(recent) + "\n"
            except Exception:
                history_block = ""
        valid = {
            "chat",
            "status",
            "ssr_rewrite",
            "ssr_need_input",
            "interface_generation",
            "compare",
        }
        try:
            client = _deepseek_client(engine, "manager_agent", "deepseek-flash")
            raw = client.complete(
                [
                    {
                        "role": "system",
                        "content": (
                            "你是「功能安全 Agent」飞书机器人的意图路由器，"
                            "面向汽车电子功能安全工程师。可选意图：\n"
                            "- chat：闲聊、问候、问你是谁/为什么在这、询问功能用法"
                            "或其他不像任务的消息。reply 字段用中文口语回答，2-3 句，"
                            "可介绍能力：发 zip/xlsx 接口包自动生成《软件组件接口收发"
                            "总览表》；「对比接口总览表」做新旧对比；粘贴 TSR 原文或"
                            " ID 批次做 SSR 需求改写；问「任务进度」查状态。\n"
                            "- status：询问任务进度/状态/最近产物。reply 基于给出的"
                            "项目状态信息用中文简短回答；若用户问的是刚完成任务的"
                            "具体细节（写了哪一行/用了什么方法/skill），改用 chat"
                            " 基于对话历史回答。\n"
                            "- ssr_rewrite：要求 TSR 改写 SSR，且当前消息或最近对话"
                            "里能明确对应到 TSR ID（形如 TSR_ 开头的编号，只有 ID"
                            " 没有原文也算）或 TSR 原文/desc/ASIL/安全状态等字段。"
                            "用户用「它/刚才那条/就是这条」指代上文且上文有明确"
                            " TSR ID 时也判这个意图（任务执行端能看到完整历史）。"
                            "agent 会从本地离线 TSR 表按 ID 提取原文，用户无需补充。"
                            "reply 留空。\n"
                            "- ssr_need_input：用户想启动 SSR 改写（提到改写/SSR）"
                            "但当前消息和最近对话里都找不到任何 TSR ID 或原文。"
                            "reply 用一句自然的中文请对方粘贴 TSR 原文或 TSR ID"
                            " 批次，口语化、不要模板腔。\n"
                            "- interface_generation：要求生成接口总览表。reply 留空。\n"
                            "- compare：要求新旧总览表对比。reply 留空。\n"
                            "只输出一行 JSON：{\"intent\":\"...\",\"reply\":\"...\"}，"
                            "不要输出其他内容。"
                            + state_line
                        ),
                    },
                    {"role": "user", "content": history_block + "用户最新消息：" + body.text[:4000]},
                ],
                [],
            )
            match = re.search(r"\{.*\}", raw.get("content", ""), re.S)
            data = json.loads(match.group(0)) if match else {}
            intent = str(data.get("intent", "chat"))
            if intent not in valid:
                intent = "chat"
            reply = str(data.get("reply") or "")
        except Exception:
            intent, reply = "chat", ""
        return {"intent": intent, "reply": reply}

    @app.post("/api/chat")
    async def chat(body: ChatRequest):
        """轻量对话兜底：供飞书机器人回答非任务类消息。"""
        client = _deepseek_client(engine, "manager_agent", body.model)
        client.temperature = 0.6  # 闲聊要有变化，不受任务通道低温影响
        messages = [
            {
                "role": "system",
                "content": (
                    "你是「功能安全 Agent」飞书机器人，服务对象是汽车电子功能安全"
                    "工程师。像正常助手一样自然交流：先直接回答用户问的问题本身，"
                    "口吻轻松、每次措辞可以不同；用户没问的不要展开。"
                    "对话历史里若有多个任务结果，以最近一条为准，"
                    "不要拿早已过期的旧状态回答当下问题。"
                    "若用户问「刚才/以上任务做了什么、用了什么 skill/方法/规范」，"
                    "基于上面的对话历史如实具体回答，点名实际用到的技能与产物"
                    "（例如刚跑完 SSR 改写：用的是 ssr-requirement-rewrite 技能包，"
                    "按 references/ 六份规范查离线 TSR 表、改写后写入 ConfigCheck "
                    "离线表格并回读校验、ChangeLog 记账）；只有用户泛泛问"
                    "「你能做什么」时，才两三句简要介绍能力（zip/xlsx 接口包生成"
                    "总览表、新旧总览表对比、SSR 需求改写、任务进度查询），"
                    "不要每次都罗列功能清单，不要用编号清单腔。"
                    f"改写产物所在的离线表格固定存放在本机 "
                    f"{project_dir / 'data' / 'offline_io'} 目录"
                    "（共 6 个 xlsx，含 ConfigCheck-1111 输出物），"
                    "用户问文件在哪时直接给这个路径；"
                    "改写汇报 md 文件在对应项目目录的 ssr_outputs 子目录下。"
                    "网页控制台 = 在本机项目目录运行 python run.py web，"
                    "然后浏览器打开 http://127.0.0.1:8000（部署时换成服务器地址），"
                    "用户问控制台怎么开时直接这样回答。"
                    f"当前时间：{datetime.now():%Y-%m-%d %H:%M}，"
                    "用户问日期/星期/时间直接按它回答，不要猜。\n"
                    "你有一个 run_python 工具（本机 Python，可访问公网）："
                    "仅当用户问天气等实时信息时才调用，查天气建议用 open-meteo"
                    "（免费无需 key）：geocoding-api.open-meteo.com/v1/search?name=城市"
                    " 查经纬度，再请求 api.open-meteo.com/v1/forecast 取 current 数据；"
                    "基础查询最多调用 2 次，拿到结果就停止调用、组织成口语回答。"
                    "除此之外的任何问题（软件用法、文档、路径、任务状态、知识问答）"
                    "直接用文字回答：禁止调用工具、禁止读文件、禁止探测端口，"
                    "绝不把工具调用语法当成回复内容输出。"
                ),
            },
        ]
        if body.project_id:
            # 注入最近对话，避免每条消息都像全新会话一样机械重复
            try:
                history = engine.load_messages(body.project_id, limit=10)
                for item in history[-8:]:
                    role = item.get("role")
                    content = str(item.get("content") or "")[:600]
                    if role in ("user", "assistant") and content:
                        messages.append({"role": role, "content": content})
            except Exception:
                pass
        messages.append({"role": "user", "content": body.message})
        try:
            # 基础能力小工具循环（最多 3 轮）：仅 run_python，供天气等实时查询
            _chat_dir = project_dir / "data" / _SSR_OFFLINE_IO_DIRNAME
            _chat_skill = _ssr_skill_dir(project_dir)
            reply: dict = {}
            for _ in range(3):
                reply = await run_in_threadpool(client.complete, messages, _CHAT_TOOL_DEFS)
                calls = reply.get("tool_calls") or []
                if not calls:
                    break
                messages.append(
                    {
                        "role": "assistant",
                        "content": reply.get("content"),
                        "tool_calls": calls,
                    }
                )
                for tool_call in calls:
                    try:
                        fn = tool_call.get("function") or {}
                        raw_args = fn.get("arguments", "{}")
                        tool_args = (
                            json.loads(raw_args)
                            if isinstance(raw_args, str)
                            else (raw_args or {})
                        )
                        result = _execute_ssr_tool(
                            _chat_skill, str(fn.get("name") or ""), tool_args, _chat_dir
                        )
                    except Exception as exc:  # noqa: BLE001 - 工具错误回传模型自愈
                        result = f"工具调用失败：{exc}"
                    messages.append(
                        {
                            "role": "tool",
                            "tool_call_id": str(tool_call.get("id") or ""),
                            "content": str(result)[:8000],
                        }
                    )
            # 兜底：内容为空，或模型把工具调用语法当文本吐出（DSML/invoke 标记），
            # 都强制其重新生成纯文本回答
            def _has_tool_markup(text: str) -> bool:
                return bool(
                    re.search(
                        r"DSML|invoke\s+name=|<\|?tool|<\|?function|parameter\s+name=",
                        text or "",
                    )
                )

            if not str(reply.get("content") or "").strip() or _has_tool_markup(
                str(reply.get("content") or "")
            ):
                messages.append(
                    {
                        "role": "user",
                        "content": (
                            "请直接用自然语言回答我刚才的问题："
                            "不要调用工具，不要输出任何工具调用语法或标记。"
                        ),
                    }
                )
                reply = await run_in_threadpool(client.complete, messages, [])
        except FunctionalSafetyError as exc:
            raise HTTPException(status_code=502, detail=str(exc)) from exc
        content = reply.get("content", "")
        return {"reply": content if isinstance(content, str) else str(content)}

    @app.get("/api/projects/{project_id}/messages")
    async def project_messages(
        project_id: str, limit: int = Query(default=40, ge=1, le=200)
    ):
        return engine.load_messages(project_id, limit=limit)

    @app.get("/api/projects/{project_id}/memory")
    async def project_memory(project_id: str):
        engine.projects.load_project(project_id)
        return {
            "working": {
                "manager": engine.execution.get_working_memory(
                    project_id, "manager"
                ),
                "software_interface": engine.execution.get_working_memory(
                    project_id, "software_interface"
                ),
            },
            "long_term": engine.execution.memories(
                project_id,
                agent_id="software_interface_engineer",
                status="confirmed",
                limit=20,
            ),
        }

    @app.get("/api/projects/{project_id}/workplan")
    async def workplan(project_id: str):
        return engine.projects.load_workplan(project_id)

    @app.post("/api/projects/{project_id}/uploads")
    async def upload_project_file(project_id: str, file: UploadFile = File(...)):
        """Composer 弹框选择的本地文件落盘到项目目录，回填服务端绝对路径。"""
        engine.projects.load_project(project_id)
        uploads_dir = engine.projects.project_dir(project_id) / "uploads"
        uploads_dir.mkdir(parents=True, exist_ok=True)
        safe_name = Path(file.filename or "upload.bin").name
        target = uploads_dir / f"{uuid.uuid4().hex[:8]}_{safe_name}"
        with target.open("wb") as sink:
            while chunk := await file.read(1 << 20):
                sink.write(chunk)
        return {"path": str(target.resolve()), "name": safe_name}

    @app.post("/api/projects/{project_id}/manager-plan")
    async def manager_plan(project_id: str, body: ManagerPlanRequest):
        runtime = ManagerRuntime(engine, max_tool_rounds=body.max_tool_rounds)
        inputs = []
        for item in body.inputs:
            data = item.model_dump()
            data["location"] = _clean_input_path(data["location"])
            if not data["type"].strip():
                # 前端不再要求用户理解输入类型，按路径特征自动推断
                data["type"] = _infer_input_type(data["location"])
            inputs.append(data)
        if not inputs:
            # 结构化输入缺省时，从对话文本智能提取路径并推断类型
            inputs = [
                {
                    "id": f"IN-USER-SOURCE-{index + 1}",
                    "type": _infer_input_type(path),
                    "location": path,
                }
                for index, path in enumerate(_extract_paths_from_text(body.request))
            ]
        if not inputs:
            # 消息文本也没有路径时，回退到本对话的产物历史：
            # 工作记忆登记的 overview_history + 历史完成消息里的产物清单，
            # 让“对比这两个表”这类指代能解析到对话中最近生成的总览表
            memory_value = (
                engine.execution.get_working_memory(project_id, "software_interface")
                or {}
            ).get("value", {}) or {}
            history_paths = [
                _clean_input_path(str(row.get("path", "")))
                for row in (memory_value.get("overview_history") or [])
                if isinstance(row, dict) and row.get("path")
            ]
            for message in engine.load_messages(project_id, limit=24):
                if message.get("role") != "assistant":
                    continue
                meta = message.get("metadata") or {}
                if meta.get("state") != "completed":
                    continue
                for row in meta.get("result_artifacts") or []:
                    history_paths.append(_clean_input_path(str(row.get("path", ""))))
            deduped: list[str] = []
            for path in history_paths:
                if (
                    path
                    and _is_overview_workbook(path)
                    and Path(path).exists()
                    and path not in deduped
                ):
                    deduped.append(path)
            inputs = [
                {
                    "id": f"IN-USER-SOURCE-{index + 1}",
                    "type": "interface_overview",
                    "location": path,
                }
                for index, path in enumerate(deduped[-2:])
            ]
        if not inputs:
            # 无任何路径线索：提示用户直接在对话里粘贴路径
            engine.append_message(
                project_id,
                "assistant",
                "还没有可用的输入来源。请把输入文件或目录的路径直接粘贴到对话里再发送，"
                "例如：请基于 C:\\path\\to\\接口包 生成分析计划。",
                {"channel": "manager", "state": "needs_input"},
            )
            return {
                "state": "needs_input",
                "required_fields": ["inputs"],
                "message": "请在对话中粘贴输入文件或目录的路径",
            }
        client = _deepseek_client(engine, "manager_agent", body.model)
        def execute() -> dict:
            conversation = engine.load_messages(project_id, limit=12)
            user_message = engine.append_message(
                project_id,
                "user",
                body.request,
                {"channel": "manager", "model": body.model},
            )
            record = runtime.plan(
                project_id,
                body.request,
                inputs,
                include_draft_knowledge=body.include_draft_knowledge,
                conversation=conversation,
                client=client,
            )
            assistant_message = engine.append_message(
                project_id,
                "assistant",
                "已结合当前项目对话生成工作计划，请确认 Agent 选择和执行步骤。",
                {
                    "channel": "manager",
                    "state": "plan_created",
                    "model": body.model,
                    "workplan_sha256": record["sha256"],
                },
            )
            engine.execution.set_working_memory(
                project_id,
                "manager",
                {
                    "state": "waiting_for_plan_approval",
                    "goal": record["data"]["goal"],
                    "user_message_id": user_message["id"],
                    "assistant_message_id": assistant_message["id"],
                    "workplan_sha256": record["sha256"],
                },
            )
            return record

        return await run_in_threadpool(execute)

    @app.post("/api/projects/{project_id}/software-interface-plan")
    async def software_interface_plan(
        project_id: str, body: SoftwareInterfacePlanRequest
    ):
        run_key = uuid.uuid4().hex[:12]
        plan = _software_interface_workplan(body, run_key=run_key)
        return engine.submit_workplan(
            project_id,
            plan,
            provenance={
                "source": "web_console_deterministic_template",
                "operation": body.operation,
                "run_key": run_key,
                "note": "Bypasses Manager model planning; execution and human gates are unchanged.",
            },
        )

    @app.post("/api/projects/{project_id}/quick-tasks/{task_id}/run")
    async def run_quick_task(
        project_id: str, task_id: str, body: QuickTaskRunRequest
    ):
        definition = QUICK_TASKS.get(task_id)
        if definition is None:
            raise ContractError(f"unknown quick task: {task_id}")

        def execute() -> dict:
            try:
                return run_quick_task_flow()
            except FunctionalSafetyError as exc:
                message = f"执行失败：{exc}"
                try:
                    append_flow_message(
                        "assistant",
                        message,
                        {
                            "channel": "software_interface",
                            "state": "failed",
                            "error": str(exc),
                        },
                    )
                except FunctionalSafetyError:
                    pass
                return {
                    "state": "failed",
                    "quick_task": definition,
                    "message": message,
                    "error": str(exc),
                }

        def append_flow_message(role: str, content: str, metadata: dict) -> dict:
            """落库流程消息并记录 SSE 可见事件，确保前端自动刷新看到它。"""
            row = engine.append_message(project_id, role, content, metadata)
            engine.execution.record_event(
                project_id,
                "quick_task_message",
                {"message_id": row["id"], "state": metadata.get("state", "")},
            )
            return row

        def run_ssr_rewrite_flow() -> dict:
            """SSR需求描述改写：技能规范驱动的模型执行，产出改写方案落盘。"""
            request_text = body.request.strip()
            # 输入文件：显式路径 > 消息文本里出现的本地路径。
            # xlsx 视为「用户自己的 SSR 工作簿」→ 拷进数据区作为本次写入目标；
            # docx/txt/md 等读出文本内容拼进请求当改写原材料
            offline_dir = project_dir / "data" / _SSR_OFFLINE_IO_DIRNAME
            supplied_path = _clean_input_path(body.input_path or "")
            if not supplied_path:
                extracted = _extract_paths_from_text(body.request)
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
                    file_content = _read_ssr_input_file(supplied_path)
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
                client = _deepseek_client(
                    engine, definition["agent_id"], body.model
                )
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
                client = _deepseek_client(
                    engine, definition["agent_id"], body.model
                )
                # 离线表格数据区：<仓库根>/data/offline_io/（project_dir 即仓库根）
                inventory = _ssr_offline_inventory(offline_dir)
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
                            "pandas，工作目录=data/offline_io/，os.listdir('.') 可见"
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
                skill_dir = _ssr_skill_dir(project_dir)
                final_content = ""
                lark_write_count = 0
                empty_nudges = 0
                tool_trace: list[str] = []
                for _round in range(_SSR_MAX_TOOL_ROUNDS):
                    remaining = _SSR_MAX_TOOL_ROUNDS - _round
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
                    message = _ssr_complete_with_retry(client, messages, _SSR_TOOL_DEFINITIONS)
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
                            result = _execute_ssr_tool(
                                skill_dir, tool_name, tool_args, offline_dir
                            )
                            if tool_name == "run_lark_cli" and any(
                                marker in str(tool_args.get("args", ""))
                                for marker in _SSR_LARK_WRITE_MARKERS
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
                                "max_rounds": _SSR_MAX_TOOL_ROUNDS,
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
                        f"工具循环 {_SSR_MAX_TOOL_ROUNDS} 轮内未产出最终汇报"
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
                    "model": body.model,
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

        def run_quick_task_flow() -> dict:
            if task_id == "ssr_requirement_rewrite":
                return run_ssr_rewrite_flow()
            if task_id != "interface_generation":
                raise ContractError(f"quick task has no executor: {task_id}")
            conversation = engine.load_messages(project_id, limit=12)
            working_memory = engine.execution.get_working_memory(
                project_id, "software_interface"
            )
            prior_memory = (working_memory or {}).get("value", {}) or {}
            last_inputs = prior_memory.get("last_inputs") or {}
            text_paths = _extract_paths_from_text(body.request)

            def resolve_input(supplied: str, *fallbacks: str) -> str:
                cleaned = _clean_input_path(supplied)
                if cleaned:
                    return cleaned
                for fallback in fallbacks:
                    if fallback:
                        return fallback
                return ""

            input_path = resolve_input(
                body.input_path,
                text_paths[0] if text_paths else "",
                last_inputs.get("primary_input") or "",
            )
            secondary_input_path = resolve_input(
                body.secondary_input_path,
                text_paths[1] if len(text_paths) > 1 else "",
                last_inputs.get("secondary_input") or "",
            )
            long_term_memory = engine.execution.memories(
                project_id,
                agent_id=definition["agent_id"],
                status="confirmed",
                limit=10,
            )
            client = _deepseek_client(engine, definition["agent_id"], body.model)
            intent = SoftwareInterfaceIntentRuntime(engine).interpret(
                body.request,
                primary_input_supplied=bool(input_path),
                secondary_input_supplied=bool(secondary_input_path),
                conversation=conversation,
                working_memory=(working_memory or {}).get("value", {}),
                long_term_memory=long_term_memory,
                client=client,
            )
            # 意图守护：用户明确表达“对比/比较”时，不允许模型降级为生成——
            # 找不齐两份总览表应走 needs_input 询问，而不是静默改道再生成一遍
            if intent.get("operation") == "generate_overview" and any(
                key in (body.request or "")
                for key in ("对比", "比较", "差异", "比对", "compare", "diff")
            ):
                intent = {**intent, "operation": "compare_overviews"}
            effective_secondary_input = (
                secondary_input_path if intent["operation"] == "compare_overviews" else ""
            )
            if intent["operation"] == "compare_overviews":
                # 产物历史：每次完成的生成任务都登记总览表路径，
                # 让“比较第一次和第二次生成的输出”这类指代可被确定性解析
                history_paths = [
                    _clean_input_path(str(row.get("path", "")))
                    for row in (prior_memory.get("overview_history") or [])
                    if isinstance(row, dict) and row.get("path")
                ]
                history_paths = [
                    path
                    for path in history_paths
                    if path and _is_overview_workbook(path) and Path(path).exists()
                ]
                if not history_paths:
                    # 记忆被清（如历史版本反问覆盖）时的兜底：直接扫描项目
                    # interface_outputs 里已生成的总览表，按文件名（含时间戳）
                    # 排序还原新旧顺序；排除对比结果工作簿
                    outputs_dir = engine.projects.project_dir(project_id) / "interface_outputs"
                    if outputs_dir.is_dir():
                        discovered: list[str] = []
                        for pattern in ("*.xlsx", "*.xlsm"):
                            for item in outputs_dir.rglob(pattern):
                                name = item.name
                                if name.startswith("~$") or any(
                                    marker in name for marker in ("对比", "比较", "diff")
                                ):
                                    continue
                                discovered.append(str(item))
                        history_paths = [
                            path
                            for path in sorted(discovered)
                            if _is_overview_workbook(path) and Path(path).exists()
                        ]
                if history_paths:
                    if (
                        not input_path or not _is_overview_workbook(input_path)
                    ) and history_paths[-1] != effective_secondary_input:
                        input_path = history_paths[-1]
                    if (
                        (
                            not effective_secondary_input
                            or not _is_overview_workbook(effective_secondary_input)
                        )
                        and len(history_paths) >= 2
                        and history_paths[-2] != input_path
                    ):
                        effective_secondary_input = history_paths[-2]
                # 用户在“请提供旧表”追问后只补发一个总览表路径：语义上是
                # 提供“旧版”，新版沿用本对话最近一次生成的总览表，
                # 不要再反问新旧关系
                if (
                    len(text_paths) == 1
                    and _is_overview_workbook(input_path)
                    and Path(input_path).exists()
                    and not effective_secondary_input
                ):
                    candidate = ""
                    for item in (
                        history_paths[-1] if history_paths else "",
                        str(prior_memory.get("last_overview") or ""),
                    ):
                        cleaned = _clean_input_path(item)
                        if (
                            cleaned
                            and _is_overview_workbook(cleaned)
                            and Path(cleaned).exists()
                            and cleaned != input_path
                        ):
                            candidate = cleaned
                            break
                    if candidate:
                        effective_secondary_input = input_path
                        input_path = candidate
                # 输入仍是接口包/压缩包等非 Excel 文件时，兜底用最近一次总览表替换；
                # 无法补救时给出可读提示，而不是让 openpyxl 在执行期报压缩包错误
                last_overview = _clean_input_path(
                    str(prior_memory.get("last_overview") or "")
                )
                if last_overview and _is_overview_workbook(last_overview):
                    if (
                        input_path
                        and not _is_overview_workbook(input_path)
                        and last_overview != effective_secondary_input
                    ):
                        input_path = last_overview
                    if (
                        effective_secondary_input
                        and not _is_overview_workbook(effective_secondary_input)
                        and last_overview != input_path
                    ):
                        effective_secondary_input = last_overview
                invalid_inputs = [
                    (role, path)
                    for role, path in (
                        ("新版", input_path),
                        ("旧版", effective_secondary_input),
                    )
                    if path and not _is_overview_workbook(path)
                ]
                if invalid_inputs or not effective_secondary_input:
                    found = len(
                        {
                            path
                            for path in (input_path, effective_secondary_input, *history_paths)
                            if path and _is_overview_workbook(path) and Path(path).exists()
                        }
                    )
                    if found >= 2:
                        # 两个输入框相同或其一缺失但历史可补：让用户明确新旧关系
                        message = (
                            f"本对话共找到 {found} 份总览表，但无法确定哪份是新版、哪份是旧版。"
                            "请在消息中说明，例如：比较《A.xlsx》（新）和《B.xlsx》（旧）。"
                        )
                    else:
                        message = (
                            f"对比任务需要两个 Excel 总览表（.xlsx/.xlsm），"
                            f"本对话只找到 {found} 份。请先对接口包执行“生成总览表”，"
                            "再将其与旧版总览表对比；如已有旧版总览表，请提供其路径。"
                        )
                    append_flow_message(
                        "assistant",
                        message,
                        {
                            "channel": "software_interface",
                            "state": "needs_input",
                            "intent": intent,
                        },
                    )
                    engine.execution.set_working_memory(
                        project_id,
                        "software_interface",
                        # 合并而非整值覆盖：反问不能抹掉 last_overview /
                        # overview_history，否则用户补发路径时历史已丢失，
                        # 会永远卡在“只找到 1 份”的循环里
                        {**prior_memory, "state": "needs_input", "intent": intent},
                    )
                    return {
                        "state": "needs_input",
                        "quick_task": definition,
                        "interpretation": intent,
                        "required_fields": ["secondary_input_path"],
                        "message": message,
                    }
            memory_state = {
                "state": "understood",
                "intent": intent,
                "primary_input_supplied": bool(input_path),
                "secondary_input_supplied": bool(effective_secondary_input),
                "last_user_message_id": user_message["id"],
            }
            engine.execution.set_working_memory(
                project_id, "software_interface", memory_state
            )
            if intent["version_ordering"] == "modification_time":
                explicit_rule = _explicit_modification_time_rule(body.request)
                engine.execution.remember(
                    project_id,
                    agent_id=definition["agent_id"],
                    kind="version_ordering_rule",
                    content="软件接口版本对比时，文件修改时间较晚的总览表作为新版。",
                    source_refs=[user_message["id"]],
                    confidence=1.0 if explicit_rule else intent["confidence"],
                    status="confirmed" if explicit_rule else "draft",
                )
            if intent["interaction"] == "answer":
                message = intent["assistant_reply"]
                append_flow_message(
                    "assistant",
                    message,
                    {
                        "channel": "software_interface",
                        "state": "answered",
                        "intent": intent,
                    },
                )
                engine.execution.set_working_memory(
                    project_id,
                    "software_interface",
                    {**memory_state, "state": "answered"},
                )
                return {
                    "state": "answered",
                    "quick_task": definition,
                    "interpretation": intent,
                    "required_fields": [],
                    "message": message,
                }
            if intent["operation"] == "compare_overviews" and not effective_secondary_input:
                prefix = (
                    "明白，将按文件修改时间自动判定新版和旧版；"
                    if intent["version_ordering"] == "modification_time"
                    else "已识别为两个接口总览版本的对比任务；"
                )
                suggestion = _suggested_old_overview(input_path, prior_memory)
                if suggestion:
                    message = (
                        prefix
                        + f"检测到最近的接口总览表“{Path(suggestion).name}”，"
                        "将用它作为旧版；如需更换，请在输入框填写其他旧版路径后重新发送。"
                    )
                    append_flow_message(
                        "assistant",
                        message,
                        {
                            "channel": "software_interface",
                            "state": "needs_input",
                            "intent": intent,
                            "suggested_secondary": suggestion,
                        },
                    )
                    engine.execution.set_working_memory(
                        project_id,
                        "software_interface",
                        {**memory_state, "state": "needs_input"},
                    )
                    return {
                        "state": "needs_input",
                        "quick_task": definition,
                        "interpretation": intent,
                        "required_fields": ["secondary_input_path"],
                        "suggested_secondary": suggestion,
                        "message": message,
                    }
                message = prefix + "请补充另一个接口总览表路径。"
                append_flow_message(
                    "assistant",
                    message,
                    {
                        "channel": "software_interface",
                        "state": "needs_input",
                        "intent": intent,
                    },
                )
                engine.execution.set_working_memory(
                    project_id,
                    "software_interface",
                    {**memory_state, "state": "needs_input"},
                )
                return {
                    "state": "needs_input",
                    "quick_task": definition,
                    "interpretation": intent,
                    "required_fields": ["secondary_input_path"],
                    "message": message,
                }
            if intent["interaction"] == "clarify" or intent["clarification_needed"]:
                message = intent["clarification_question"]
                append_flow_message(
                    "assistant",
                    message,
                    {
                        "channel": "software_interface",
                        "state": "needs_clarification",
                        "intent": intent,
                    },
                )
                engine.execution.set_working_memory(
                    project_id,
                    "software_interface",
                    {**memory_state, "state": "needs_clarification"},
                )
                return {
                    "state": "needs_clarification",
                    "quick_task": definition,
                    "interpretation": intent,
                    "required_fields": [],
                    "message": message,
                }
            progress = (
                f"已理解为“{intent['summary']}”，确定性工具执行中；"
                "接口包较大时约需 1–2 分钟，执行期间也可以继续跟我对话。"
            )
            if (
                intent["operation"] == "compare_overviews"
                and input_path
                and effective_secondary_input
            ):
                progress = (
                    f"已理解为“{intent['summary']}”，确定性工具执行中；"
                    f"本次对比：新版《{Path(input_path).name}》，"
                    f"旧版《{Path(effective_secondary_input).name}》。"
                )
            progress_message = append_flow_message(
                "assistant",
                progress,
                {
                    "channel": "software_interface",
                    "state": "executing",
                    "intent": intent,
                },
            )
            engine.execution.record_event(
                project_id,
                "quick_task_progress",
                {
                    "stage": "tool_running",
                    "operation": intent["operation"],
                    "message_id": progress_message["id"],
                },
            )
            primary_path, secondary_path = _ordered_interface_overviews(
                input_path,
                effective_secondary_input,
                intent["version_ordering"],
            )
            if not primary_path:
                # 输入解析链没能确定任何输入文件：显式回 needs_input，
                # 而不是让 pydantic 校验崩溃（崩溃会导致机器人干等超时）。
                message = (
                    "未能确定输入文件：请直接发送 zip/xlsx 接口包文件，"
                    "或在消息中写明接口总览表的完整路径。"
                )
                append_flow_message(
                    "assistant",
                    message,
                    {
                        "channel": "software_interface",
                        "state": "needs_input",
                        "intent": intent,
                    },
                )
                engine.execution.set_working_memory(
                    project_id,
                    "software_interface",
                    {**memory_state, "state": "needs_input"},
                )
                return {
                    "state": "needs_input",
                    "quick_task": definition,
                    "interpretation": intent,
                    "required_fields": ["input_path"],
                    "message": message,
                }
            template = SoftwareInterfacePlanRequest(
                operation=intent["operation"],
                primary_path=primary_path,
                secondary_path=secondary_path,
                engine="fast",
                compare_to_existing=intent["compare_to_existing"],
                max_evidence=body.max_evidence,
            )
            run_key = user_message["id"].removeprefix("msg-")
            plan = _software_interface_workplan(template, run_key=run_key)
            plan_record = engine.submit_workplan(
                project_id,
                plan,
                provenance={
                    "source": "quick_task_router",
                    "quick_task_id": task_id,
                    "agent_id": definition["agent_id"],
                    "user_request": body.request.strip(),
                    "run_key": run_key,
                    "user_message_id": user_message["id"],
                    "method": "model_intent_then_fixed_agent_route",
                    "model": intent["model"],
                    "intent": intent,
                },
            )
            approval = engine.approve_workplan(
                project_id,
                "quick-task-router",
                "approved",
                f"Fixed route {task_id} -> {definition['agent_id']}; no human plan review required.",
            )
            run_result = WorkflowRuntime(engine).run_next(
                project_id,
                query=body.request.strip(),
                max_findings=body.max_evidence,
                model=body.model,
            )
            if run_result.get("state") not in {
                "waiting_for_human_approval",
                "work_item_completed",
                "completed",
            }:
                error = run_result.get("error") or "确定性工具未生成结果"
                message = f"执行失败：{error}"
                append_flow_message(
                    "assistant",
                    message,
                    {
                        "channel": "software_interface",
                        "state": "failed",
                        "intent": intent,
                        "run_key": run_key,
                        "error": error,
                    },
                )
                engine.execution.set_working_memory(
                    project_id,
                    "software_interface",
                    {
                        **memory_state,
                        "state": "failed",
                        "operation": intent["operation"],
                        "active_run_key": run_key,
                        "error": error,
                    },
                )
                return {
                    "state": "failed",
                    "quick_task": definition,
                    "interpretation": intent,
                    "message": message,
                    "error": error,
                    "workplan": plan_record,
                    "automatic_plan_approval": approval,
                    "run": run_result,
                    "status": engine.status(project_id),
                }
            message = (
                f"已理解为“{intent['summary']}”，并完成确定性工具执行，"
                "请检查结果和证据后确认。"
            )
            # 收集本次运行的摘要与产物，写入完成消息元数据，
            # 让历史对话中的旧结果仍然可见（结果卡只展示最新一份）
            result_summary: dict = {}
            result_artifacts: list[dict] = []
            overview_artifact = ""
            plan_model = engine.load_workplan(project_id)
            for item in engine.status(project_id).get("work_items", []):
                if not item.get("artifact_exists"):
                    continue
                try:
                    loaded = engine.projects.load_artifact(
                        project_id, plan_model.item(item["id"]).output.artifact
                    )
                except FunctionalSafetyError:
                    continue
                data = loaded.get("data") or {}
                if not result_summary:
                    result_summary = data.get("summary") or {}
                for row in data.get("artifacts") or []:
                    result_artifacts.append(
                        {
                            "type": str(row.get("type", "")),
                            "path": str(row.get("path", "")),
                        }
                    )
                    if "overview" in str(row.get("type", "")) and not overview_artifact:
                        overview_artifact = str(row.get("path", ""))
            append_flow_message(
                "assistant",
                message,
                {
                    "channel": "software_interface",
                    "state": "completed",
                    "intent": intent,
                    "result_summary": result_summary,
                    "result_artifacts": result_artifacts,
                },
            )
            # 登记本次生成的总览表到产物历史，供后续“对比两次输出”解析指代
            overview_history = [
                row
                for row in (prior_memory.get("overview_history") or [])
                if isinstance(row, dict) and row.get("path")
            ]
            generated_overview = overview_artifact or (
                primary_path if intent["operation"] == "generate_overview" else ""
            )
            if generated_overview:
                overview_history = [
                    row
                    for row in overview_history
                    if row.get("path") != generated_overview
                ]
                overview_history.append(
                    {"path": generated_overview, "run_key": run_key}
                )
            engine.execution.set_working_memory(
                project_id,
                "software_interface",
                {
                    **memory_state,
                    "state": "completed",
                    "operation": intent["operation"],
                    "version_ordering": intent["version_ordering"],
                    "active_run_key": run_key,
                    "last_inputs": {
                        "primary_input": primary_path,
                        "secondary_input": effective_secondary_input,
                    },
                    "last_overview": overview_artifact or primary_path,
                    "overview_history": overview_history,
                },
            )
            return {
                "state": "completed",
                "quick_task": definition,
                "interpretation": intent,
                "message": message,
                "workplan": plan_record,
                "automatic_plan_approval": approval,
                "run": run_result,
                "status": engine.status(project_id),
            }

        # 异步执行：立即返回，后续进度经消息+SSE 推送；对话在执行期间保持可用
        lock = _project_locks.setdefault(project_id, threading.Lock())
        if not lock.acquire(blocking=False):
            return {
                "state": "busy",
                "quick_task": definition,
                "message": "上一个任务仍在执行中，等它完成后再发下一个任务。",
            }
        # 用户消息必须同步落库：POST 返回后前端立即 refetch，
        # 后台线程落库会与它竞态，气泡会“消失”到下一次发送才出现
        user_message = engine.append_message(
            project_id,
            "user",
            body.request,
            {
                "channel": (
                    "ssr_rewrite"
                    if task_id == "ssr_requirement_rewrite"
                    else "software_interface"
                ),
                "model": body.model,
            },
        )

        def background() -> None:
            try:
                execute()
            finally:
                lock.release()

        threading.Thread(target=background, daemon=True).start()
        return {
            "state": "executing",
            "quick_task": definition,
            "message": "任务已开始执行，执行期间可以继续对话。",
        }

    @app.post("/api/projects/{project_id}/approvals/workplan")
    async def approve_workplan(project_id: str, body: ApprovalRequest):
        return engine.approve_workplan(
            project_id,
            body.reviewer,
            body.decision,
            body.comment,
        )

    @app.get("/api/projects/{project_id}/status")
    async def status(project_id: str):
        return engine.status(project_id)

    @app.post("/api/projects/{project_id}/workflow/run")
    async def run_workflow(project_id: str, body: WorkflowRunRequest):
        runtime = WorkflowRuntime(engine, max_tool_rounds=body.max_tool_rounds)
        runner = runtime.run_ready if body.max_parallel > 1 else runtime.run_next
        keywords = {
            "query": body.query,
            "include_draft_knowledge": body.include_draft_knowledge,
            "max_findings": body.max_findings,
            "lease_seconds": body.lease_seconds,
            "max_attempts": body.max_attempts,
            "model": body.model,
        }
        if body.max_parallel > 1:
            keywords["max_parallel"] = body.max_parallel
        return await run_in_threadpool(
            partial(
                runner,
                project_id,
                **keywords,
            )
        )

    @app.get("/api/projects/{project_id}/items/{item_id}/artifact")
    async def item_artifact(project_id: str, item_id: str):
        item = engine.load_workplan(project_id).item(item_id)
        return engine.projects.load_artifact(project_id, item.output.artifact)

    @app.post("/api/projects/{project_id}/items/{item_id}/approval")
    async def approve_item(
        project_id: str, item_id: str, body: ApprovalRequest
    ):
        return engine.approve_item(
            project_id,
            item_id,
            body.reviewer,
            body.decision,
            body.comment,
        )

    @app.get("/api/projects/{project_id}/events")
    async def events(
        project_id: str,
        limit: int = Query(default=100, ge=1, le=1000),
    ):
        engine.projects.load_project(project_id)
        path = engine.projects.project_dir(project_id) / "events" / "events.jsonl"
        if not path.exists():
            return []
        rows = []
        for line in path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError:
                continue
        return rows[-limit:]

    @app.get("/api/projects/{project_id}/execution-events")
    async def execution_events(
        project_id: str,
        limit: int = Query(default=100, ge=1, le=1000),
    ):
        return engine.execution_events(project_id, limit=limit)

    @app.get("/api/projects/{project_id}/download")
    async def download_artifact(project_id: str, path: str):
        """下载项目内产物；路径必须位于项目目录内，防止任意文件读取。"""
        project_root = engine.projects.project_dir(project_id).resolve()
        target = Path(_clean_input_path(path)).resolve()
        if target != project_root and project_root not in target.parents:
            raise ContractError("download path is outside the project directory")
        if not target.is_file():
            raise ContractError(f"file not found: {target.name}")
        return FileResponse(target, filename=target.name)

    @app.get("/api/projects/{project_id}/events/stream")
    async def event_stream(project_id: str, request: Request):
        engine.projects.load_project(project_id)
        raw_cursor = (
            request.headers.get("last-event-id")
            or request.query_params.get("last_event_id")
            or "0"
        )
        try:
            cursor = max(0, int(raw_cursor))
        except ValueError:
            cursor = 0

        async def generator():
            nonlocal cursor
            yield ": connected\n\n"
            idle_turns = 0
            while True:
                if await request.is_disconnected():
                    return
                try:
                    rows = await run_in_threadpool(
                        engine.execution.events_since, project_id, cursor
                    )
                except sqlite3.Error:
                    return
                if rows:
                    idle_turns = 0
                    for row in rows:
                        cursor = row["sequence"]
                        data = json.dumps(row, ensure_ascii=False)
                        yield (
                            f"id: {row['sequence']}\n"
                            f"event: {row['type']}\n"
                            f"data: {data}\n\n"
                        )
                    continue
                idle_turns += 1
                if idle_turns % 15 == 0:
                    yield ": ping\n\n"
                await asyncio.sleep(1)

        return StreamingResponse(
            generator(),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-store",
                "X-Accel-Buffering": "no",
            },
        )

    @app.get("/{full_path:path}", include_in_schema=False)
    async def spa_fallback(full_path: str):
        if full_path.startswith(("api/", "static/")):
            return JSONResponse(
                status_code=404,
                content={"error": "NotFound", "detail": full_path},
            )
        if not dist_dir.is_dir():
            return _console_response()
        candidate = (dist_dir / full_path).resolve()
        try:
            candidate.relative_to(dist_dir.resolve())
        except ValueError:
            return _console_response()
        if full_path and candidate.is_file():
            return FileResponse(candidate)
        return _console_response()

    return app


app = create_app()
