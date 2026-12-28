from __future__ import annotations

from pathlib import Path
import asyncio
import json
import re
import sqlite3
import threading
from datetime import datetime
from hashlib import sha256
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
from ..knowledge.wiki import WikiBuilder
from ..orchestration import (
    DynamicWorkEngine,
    ManagerRuntime,
    WorkflowRuntime,
)
from ..tasks import TASK_EXECUTORS, load_quick_tasks
from ..tasks.common import (
    DEEPSEEK_MODELS,
    TaskContext,
    clean_input_path as _clean_input_path,
    deepseek_client as _deepseek_client,
    explicit_modification_time_rule as _explicit_modification_time_rule,
    extract_paths_from_text as _extract_paths_from_text,
    is_overview_workbook as _is_overview_workbook,
    ordered_interface_overviews as _ordered_interface_overviews,
)
from ..tasks.interface_generation import (
    SoftwareInterfacePlanRequest,
    software_interface_workplan as _software_interface_workplan,
)
from ..tasks.ssr_requirement_rewrite import (
    CHAT_TOOL_DEFS as _CHAT_TOOL_DEFS,
    OFFLINE_IO_DIRNAME as _SSR_OFFLINE_IO_DIRNAME,
    execute_tool as _execute_ssr_tool,
    skill_dir as _ssr_skill_dir,
)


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


# 每个项目一把执行锁：快速任务已改为后台线程异步执行，防止并发跑同一项目
_project_locks: dict[str, threading.Lock] = {}


def _infer_input_type(path: str) -> str:
    """Guess the structured input type from the path's name/extension."""
    name = Path(path).name
    lowered = name.lower()
    if ("overview" in lowered or "总览" in name) and lowered.endswith(
        (".json", ".xlsx", ".csv")
    ):
        return "interface_overview"
    return "software_interface_package"


def create_app(
    root: Path | None = None,
    project_root: Path | None = None,
) -> FastAPI:
    project_dir = (root or Path(__file__).resolve().parents[3]).resolve()
    engine = DynamicWorkEngine(project_dir, project_root=project_root)
    quick_task_defs = load_quick_tasks(
        project_dir / "config" / "tasks" / "quick_tasks.json"
    )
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
    knowledge_db = project_dir / "data" / "state" / "knowledge" / "knowledge.db"
    rag_index = KnowledgeIndex(knowledge_db) if knowledge_db.is_file() else None
    wiki_dir = project_dir / "data" / "state" / "wiki"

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
        rows = [dict(item) for item in quick_task_defs.values()]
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
                    f"{project_dir / 'inputs' / 'offline_io'} 目录"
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
            _chat_dir = project_dir / "inputs" / _SSR_OFFLINE_IO_DIRNAME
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
        definition = quick_task_defs.get(task_id)
        if definition is None:
            raise ContractError(f"unknown quick task: {task_id}")
        executor = TASK_EXECUTORS[definition["executor"]]

        def execute() -> dict:
            try:
                context = TaskContext(
                    engine=engine,
                    project_id=project_id,
                    project_dir=project_dir,
                    definition=definition,
                    request=body.request,
                    input_path=body.input_path,
                    secondary_input_path=body.secondary_input_path,
                    max_evidence=body.max_evidence,
                    model=body.model,
                    user_message=user_message,
                    append_flow_message=append_flow_message,
                )
                return executor(context)
            except FunctionalSafetyError as exc:
                message = f"执行失败：{exc}"
                try:
                    append_flow_message(
                        "assistant",
                        message,
                        {
                            "channel": definition["channel"],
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
                "channel": definition["channel"],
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
