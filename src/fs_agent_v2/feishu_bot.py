"""飞书机器人适配层（长连接模式）。

把飞书消息桥接到本机后端 http://127.0.0.1:8000 的既有 API：
- 用户发 zip/xlsx 文件 → 上传到绑定项目 → 触发「生成接口总览表」快任务
- 用户发「生成…总览」「对比…」文本 → 直接透传给快任务（输入沿用项目工作记忆）
- 任务完成后把产物 xlsx 以文件消息发回会话

运行：python -m fs_agent_v2.feishu_bot  （需先 python run.py web 启动后端）
凭证：config/.env 的 FEISHU_APP_ID / FEISHU_APP_SECRET
"""

from __future__ import annotations

import json
import os
import re
import threading
import time
from pathlib import Path

import requests

from fs_agent_v2.feishu_docs import DOC_LINK_PATTERN, fetch_url

PROJECT_ROOT = Path(__file__).resolve().parents[2]
BASE_URL = os.environ.get("BOT_BASE_URL", "http://127.0.0.1:8000")
BINDINGS_PATH = PROJECT_ROOT / "data" / "bot" / "bindings.json"
DOWNLOAD_DIR = PROJECT_ROOT / "data" / "cache" / "feishu_downloads"
POLL_INTERVAL = 3.0
POLL_TIMEOUT = 900.0
TERMINAL_STATES = {"completed", "failed", "needs_input", "answered", "needs_clarification"}
PATH_PATTERN = re.compile(r"[A-Za-z]:[\\/][^\s\"'，。；]+", re.IGNORECASE)
TSR_ID_PATTERN = re.compile(r"TSR_[A-Za-z0-9]+_[A-Za-z0-9_]+_\d+")


def _load_env() -> tuple[str, str]:
    values = dict(os.environ)
    env_file = PROJECT_ROOT / "config" / ".env"
    if env_file.is_file():
        for line in env_file.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                key, _, value = line.partition("=")
                values.setdefault(key.strip(), value.strip())
    app_id = values.get("FEISHU_APP_ID", "")
    secret = values.get("FEISHU_APP_SECRET", "")
    if not app_id or not secret:
        raise SystemExit("缺少 FEISHU_APP_ID / FEISHU_APP_SECRET（写入 config/.env）")
    return app_id, secret


def _load_bindings() -> dict[str, str]:
    if BINDINGS_PATH.is_file():
        return json.loads(BINDINGS_PATH.read_text(encoding="utf-8"))
    return {}


def _save_bindings(bindings: dict[str, str]) -> None:
    BINDINGS_PATH.parent.mkdir(parents=True, exist_ok=True)
    BINDINGS_PATH.write_text(
        json.dumps(bindings, ensure_ascii=False, indent=2), encoding="utf-8"
    )


class BackendClient:
    """对本机 FastAPI 后端的薄封装。"""

    def __init__(self) -> None:
        self.session = requests.Session()

    def ensure_project(self, chat_id: str) -> str:
        bindings = _load_bindings()
        project_id = bindings.get(chat_id)
        if project_id:
            response = self.session.get(f"{BASE_URL}/api/projects/{project_id}")
            if response.status_code == 200:
                return project_id
        title = f"飞书会话-{chat_id[:10]}"
        response = self.session.post(
            f"{BASE_URL}/api/projects", json={"project_id": "", "title": title}
        )
        response.raise_for_status()
        project_id = response.json()["project_id"]
        bindings[chat_id] = project_id
        _save_bindings(bindings)
        return project_id

    def new_conversation(self, chat_id: str) -> str:
        """「新对话」命令：建一个全新项目并改绑，旧项目记录保留在磁盘。"""
        bindings = _load_bindings()
        title = f"飞书会话-{chat_id[:10]}-{time.strftime('%m%d%H%M')}"
        response = self.session.post(
            f"{BASE_URL}/api/projects", json={"project_id": "", "title": title}
        )
        response.raise_for_status()
        project_id = response.json()["project_id"]
        bindings[chat_id] = project_id
        _save_bindings(bindings)
        return project_id

    def upload(self, project_id: str, filename: str, payload: bytes) -> str:
        response = self.session.post(
            f"{BASE_URL}/api/projects/{project_id}/uploads",
            files={"file": (filename, payload)},
        )
        response.raise_for_status()
        return response.json()["path"]

    def run_quick_task(self, project_id: str, request: str, input_path: str = "") -> dict:
        response = self.session.post(
            f"{BASE_URL}/api/projects/{project_id}/quick-tasks/interface_generation/run",
            json={"request": request, "input_path": input_path, "secondary_input_path": ""},
        )
        response.raise_for_status()
        return response.json()

    def run_ssr_task(self, project_id: str, request: str) -> dict:
        response = self.session.post(
            f"{BASE_URL}/api/projects/{project_id}/quick-tasks/ssr_requirement_rewrite/run",
            json={"request": request, "input_path": "", "secondary_input_path": ""},
        )
        response.raise_for_status()
        return response.json()

    def working_memory(self, project_id: str) -> dict:
        response = self.session.get(f"{BASE_URL}/api/projects/{project_id}/memory")
        response.raise_for_status()
        value = response.json().get("working", {}).get("software_interface") or {}
        return value.get("value") or {}

    def chat(self, message: str, project_id: str = "") -> str:
        """非任务类消息走后端模型对话兜底（带项目上下文）。"""
        response = self.session.post(
            f"{BASE_URL}/api/chat",
            json={"message": message, "project_id": project_id},
            timeout=120,
        )
        response.raise_for_status()
        return response.json()["reply"]

    def route_intent(self, project_id: str, text: str) -> dict:
        """LLM 意图路由：判定消息应去往哪个任务流或直接答复。"""
        response = self.session.post(
            f"{BASE_URL}/api/route_intent",
            json={"text": text, "project_id": project_id},
            timeout=60,
        )
        response.raise_for_status()
        return response.json()

    def last_message_id(self, project_id: str) -> str:
        response = self.session.get(
            f"{BASE_URL}/api/projects/{project_id}/messages", params={"limit": 1}
        )
        response.raise_for_status()
        rows = response.json()
        return rows[-1]["id"] if rows else ""

    def wait_completion(self, project_id: str, baseline_id: str) -> dict:
        """轮询消息流，等 baseline 之后出现终态 assistant 消息。

        直接看消息而不是工作记忆：任务启动初期记忆里还是上一次的
        completed，拿它判断完成会有竞态。
        """
        deadline = time.time() + POLL_TIMEOUT
        while time.time() < deadline:
            response = self.session.get(
                f"{BASE_URL}/api/projects/{project_id}/messages",
                params={"limit": 200},
            )
            response.raise_for_status()
            rows = response.json()
            after_baseline = baseline_id == "" or baseline_id not in [
                row.get("id") for row in rows
            ]
            for row in rows:
                if row.get("id") == baseline_id:
                    after_baseline = True
                    continue
                if not after_baseline:
                    continue
                if row.get("role") != "assistant":
                    continue
                meta = row.get("metadata") or {}
                if meta.get("channel") in (
                    "software_interface",
                    "ssr_rewrite",
                ) and meta.get("state") in TERMINAL_STATES:
                    return {
                        "state": meta.get("state", ""),
                        "message": row.get("content", ""),
                        "artifacts": meta.get("result_artifacts") or [],
                        "memory": self.working_memory(project_id),
                    }
            time.sleep(POLL_INTERVAL)
        return {"state": "timeout"}


class FeishuBot:
    def __init__(self) -> None:
        import lark_oapi as lark
        from lark_oapi.api.im.v1 import (
            CreateFileRequest,
            CreateFileRequestBody,
            CreateMessageRequest,
            CreateMessageRequestBody,
            GetFileRequest,
            GetMessageResourceRequest,
            P2ImMessageReceiveV1,
            ReplyMessageRequest,
            ReplyMessageRequestBody,
        )

        self._lark = lark
        self._types = {
            "CreateFileRequest": CreateFileRequest,
            "CreateFileRequestBody": CreateFileRequestBody,
            "CreateMessageRequest": CreateMessageRequest,
            "CreateMessageRequestBody": CreateMessageRequestBody,
            "GetFileRequest": GetFileRequest,
            "GetMessageResourceRequest": GetMessageResourceRequest,
            "P2ImMessageReceiveV1": P2ImMessageReceiveV1,
            "ReplyMessageRequest": ReplyMessageRequest,
            "ReplyMessageRequestBody": ReplyMessageRequestBody,
        }
        app_id, secret = _load_env()
        self.app_id = app_id
        self.app_secret = secret
        self.backend = BackendClient()

        handler = (
            lark.EventDispatcherHandler.builder("", "")
            .register_p2_im_message_receive_v1(self._on_message)
            .build()
        )
        self.client = lark.Client.builder().app_id(app_id).app_secret(secret).build()
        self.ws = lark.ws.Client(
            app_id,
            app_secret=secret,
            event_handler=handler,
            log_level=lark.LogLevel.INFO,
        )

    # ---- 飞书 API ----

    def reply_text(self, message_id: str, text: str) -> None:
        t = self._types
        request = (
            t["ReplyMessageRequest"]
            .builder()
            .message_id(message_id)
            .request_body(
                t["ReplyMessageRequestBody"]
                .builder()
                .content(json.dumps({"text": text}))
                .msg_type("text")
                .build()
            )
            .build()
        )
        response = self.client.im.v1.message.reply(request)
        if not response.success():
            print(f"[bot] 回复失败: {response.code} {response.msg}", flush=True)

    def send_file(self, chat_id: str, path: Path) -> bool:
        t = self._types
        body = (
            t["CreateFileRequestBody"]
            .builder()
            .file_type("stream")
            .file_name(path.name)
            .file(open(path, "rb"))
            .build()
        )
        request = t["CreateFileRequest"].builder().request_body(body).build()
        response = self.client.im.v1.file.create(request)
        if not response.success():
            print(f"[bot] 文件上传失败: {response.code} {response.msg}", flush=True)
            return False
        file_key = response.data.file_key
        message = (
            t["CreateMessageRequest"]
            .builder()
            .receive_id_type("chat_id")
            .request_body(
                t["CreateMessageRequestBody"]
                .builder()
                .receive_id(chat_id)
                .content(json.dumps({"file_key": file_key}))
                .msg_type("file")
                .build()
            )
            .build()
        )
        response = self.client.im.v1.message.create(message)
        if not response.success():
            print(f"[bot] 文件消息发送失败: {response.code} {response.msg}", flush=True)
            return False
        return True

    def download_file(self, message_id: str, file_key: str) -> bytes:
        t = self._types
        request = (
            t["GetMessageResourceRequest"]
            .builder()
            .message_id(message_id)
            .file_key(file_key)
            .type("file")
            .build()
        )
        response = self.client.im.v1.message_resource.get(request)
        if not response.success():
            raise RuntimeError(f"下载文件失败: {response.code} {response.msg}")
        return response.file.read()

    # ---- 事件处理 ----

    def _on_message(self, data) -> None:
        """回调线程只做入队，业务在独立线程执行，避免阻塞长连接心跳。"""
        print(f"[bot] 收到事件: {type(data).__name__}", flush=True)
        thread = threading.Thread(target=self._handle, args=(data,), daemon=True)
        thread.start()

    def _handle(self, data) -> None:
        t = self._types
        if not isinstance(data, t["P2ImMessageReceiveV1"]):
            return
        message = data.event.message
        chat_id = message.chat_id
        message_id = message.message_id
        try:
            content = json.loads(message.content or "{}")
            if message.message_type == "text":
                self._handle_text(chat_id, message_id, content.get("text", "").strip())
            elif message.message_type == "file":
                self._handle_file(chat_id, message_id, content)
            else:
                self.reply_text(message_id, "暂只支持文本和文件消息。发送 zip 接口包可直接生成接口总览表。")
        except Exception as exc:  # noqa: BLE001 - 顶层兜底，错误回给用户
            import traceback

            print("[bot] 处理异常:", traceback.format_exc(), flush=True)
            brief = str(exc)[:160]
            if "ConnectionError" in type(exc).__name__ or "Connection" in brief:
                text = "服务暂时不可用（可能正在重启），请一分钟后再发一次。"
            else:
                text = f"处理出错：{brief}。可重发一次；持续失败请到网页控制台查看日志。"
            try:
                self.reply_text(message_id, text)
            except Exception:
                pass

    def _handle_text(self, chat_id: str, message_id: str, text: str) -> None:
        if not text:
            return
        lowered = text.lower()
        # 只把「就是在新手求助」的短消息当帮助请求，避免「XX怎么用」误拦截
        stripped = re.sub(r"@_user_\d+", "", text).strip()
        if stripped in ("帮助", "怎么用", "你会什么", "你能做什么", "功能") or (
            lowered == "help" or stripped == "/help"
        ):
            self.reply_text(message_id, HELP_TEXT)
            return
        if stripped in ("新对话", "开新对话", "新会话", "重新开始", "重置会话"):
            new_id = self.backend.new_conversation(chat_id)
            self.reply_text(
                message_id,
                f"好，新对话已开启。之前会话的任务记录还保留着，这边从零开始："
                f"直接发 TSR ID、接口包或随便聊都行。",
            )
            return
        project_id = self.backend.ensure_project(chat_id)
        memory = self.backend.working_memory(project_id)
        if stripped in ("状态", "任务状态", "当前状态", "进度", "任务进度", "查询状态"):
            # 仅整句状态查询才触发，避免 TSR 正文里的「安全状态」误入此分支
            self.reply_text(
                message_id,
                f"当前任务状态：{memory.get('state', '空闲')}\n最近产物：{memory.get('last_overview', '无')}",
            )
            return
        if DOC_LINK_PATTERN.search(text):
            # 飞书云文档链接（docx/表格/多维表/wiki）：应用身份读取后再处理
            self._handle_doc_links(chat_id, message_id, project_id, text)
            return
        if PATH_PATTERN.search(text):
            # 含文件路径的消息（如引擎追问"请提供旧表路径"后的回答）原样透传，
            # 让引擎自己的意图解析去提取路径。
            self._run_generation(chat_id, message_id, project_id, text, input_path="")
            return
        # 其余消息一律先走 LLM 意图路由，不再堆关键词规则
        try:
            route = self.backend.route_intent(project_id, text)
        except Exception:
            route = {"intent": "chat", "reply": ""}
        intent = str(route.get("intent", "chat"))
        reply = str(route.get("reply") or "")
        if intent == "ssr_rewrite":
            self._run_ssr(chat_id, message_id, project_id, text)
            return
        if intent == "ssr_need_input":
            # 想启动 SSR 改写但还没给 TSR 内容：路由器已生成自然的引导话术
            self.reply_text(
                message_id,
                reply
                or "好，把要改写的 TSR 原文贴给我（含 desc、安全状态、ASIL 等字段），或给我 TSR ID 批次。",
            )
            return
        if intent == "interface_generation":
            self._run_generation(chat_id, message_id, project_id, text, input_path="")
            return
        if intent == "compare":
            self.reply_text(
                message_id,
                reply
                or "请把新旧两份总览表路径发给我（或先发新表文件，再发旧表文件），我来对比。",
            )
            return
        # chat 及其他意图：不用路由器顺手生成的回复（低温无记忆，会复读），
        # 一律走带项目上下文和温度的 /api/chat 对话兜底
        try:
            reply = self.backend.chat(text, project_id)
        except Exception:
            reply = reply or HELP_TEXT
        self.reply_text(message_id, reply)

    def _handle_doc_links(self, chat_id: str, message_id: str, project_id: str, text: str) -> None:
        urls = [m.group(0) for m in DOC_LINK_PATTERN.finditer(text)][:3]
        if not urls:
            return
        fetched: list[dict] = []
        errors: list[str] = []
        for url in urls:
            try:
                fetched.append(fetch_url(self.app_id, self.app_secret, url))
            except Exception as exc:
                errors.append(f"{url[:60]}… → {exc}")
        if not fetched:
            self.reply_text(
                message_id,
                "读取飞书文档失败：\n" + "\n".join(errors)
                + "\n\n常见原因：文档未对机器人应用开放（把文档加为应用可用范围，"
                "或把机器人拉进文档所在群），或开放平台权限未发布。"
                "也可以直接把文件拖进聊天发我。",
            )
            return
        # 文档（docx）：内容含 TSR 特征 → 直接进 SSR 改写；否则提示已读取
        doc = next((f for f in fetched if f.get("kind") == "docx"), None)
        if doc is not None:
            content = str(doc.get("content", ""))
            brief = f"已读取飞书文档《{doc.get('name')}》（{len(content)} 字）。"
            if TSR_ID_PATTERN.search(content):
                self.reply_text(message_id, brief + "检测到 TSR 需求，开始 SSR 改写…")
                self._run_ssr(chat_id, message_id, project_id, content)
                return
            if len(fetched) == 1:
                self.reply_text(
                    message_id,
                    brief + "内容里没有识别到 TSR 需求。如需 SSR 改写，请发包含 TSR "
                    "需求的文档链接，或直接发 TSR ID。",
                )
                return
        # 表格类（sheets/base 已转存 xlsx）走既有文件处理逻辑
        xlsx = next((f for f in fetched if f.get("path")), None)
        if xlsx is not None:
            labels = [
                ("文档" if f.get("kind") == "docx" else "在线表格") + f"《{f.get('name')}》"
                for f in fetched
            ]
            self.reply_text(message_id, "已读取" + "、".join(labels) + "，开始处理…")
            self._handle_xlsx_input(
                chat_id, message_id, project_id, Path(xlsx["path"]), Path(xlsx["path"]).name
            )
            return
        self.reply_text(message_id, "已读取文档，但没有可处理的表格内容。")

    def _handle_file(self, chat_id: str, message_id: str, content: dict) -> None:
        filename = Path(content.get("file_name", "upload.zip")).name
        suffix = Path(filename).suffix.lower()
        payload = self.download_file(message_id, content.get("file_key", ""))
        DOWNLOAD_DIR.mkdir(parents=True, exist_ok=True)
        local = DOWNLOAD_DIR / f"{int(time.time())}_{filename}"
        local.write_bytes(payload)
        project_id = self.backend.ensure_project(chat_id)
        if suffix in (".xlsx", ".xlsm"):
            self._handle_xlsx_input(chat_id, message_id, project_id, local, filename)
            return
        server_path = self.backend.upload(project_id, filename, payload)
        self.reply_text(message_id, f"已收到文件 {filename}，开始生成接口总览表…")
        self._run_generation(
            chat_id, message_id, project_id, "生成接口总览表", input_path=server_path
        )

    def _handle_xlsx_input(
        self, chat_id: str, message_id: str, project_id: str, local: Path, filename: str
    ) -> None:
        payload = local.read_bytes()
        server_path = self.backend.upload(project_id, filename, payload)
        memory = self.backend.working_memory(project_id)
        if memory.get("last_overview"):
            self.reply_text(
                message_id,
                f"已收到 {filename}，正在将其作为旧表与最新总览表对比…",
            )
            self._run_generation(
                chat_id,
                message_id,
                project_id,
                f"对比接口总览表，旧表路径：{server_path}",
                input_path="",
            )
            return
        self.reply_text(
            message_id,
            f"已收到 {filename}。本会话还没有可对比的最新总览表，先发 zip 接口包"
            "生成一份，再发这个 xlsx 即可对比。",
        )

    def _run_ssr(
        self, chat_id: str, message_id: str, project_id: str, text: str
    ) -> None:
        baseline = self.backend.last_message_id(project_id)
        result = self.backend.run_ssr_task(project_id, text)
        if result.get("state") == "busy":
            self.reply_text(message_id, result.get("message", "任务忙，请稍后再试。"))
            return
        if result.get("state") not in ("executing", "completed"):
            self.reply_text(message_id, result.get("message", "任务启动失败。"))
            return
        # 即时回执：SSR 全流程要 1-3 分钟，先让用户知道任务已启动
        self.reply_text(
            message_id,
            "收到，SSR 改写已启动（读规范 → 查上游原文 → 改写 → 写入表格 → "
            "回读校验），完成后把汇报和改写结果文件发你，预计 1-3 分钟。",
        )
        final = self.backend.wait_completion(project_id, baseline)
        self._deliver(chat_id, message_id, project_id, final)

    def _run_generation(
        self, chat_id: str, message_id: str, project_id: str, text: str, input_path: str
    ) -> None:
        memory = self.backend.working_memory(project_id)
        if str(memory.get("state")) in ("running", "busy", "executing"):
            self.reply_text(message_id, "上一个任务还在执行中，请等它完成后再发。")
            return
        baseline = self.backend.last_message_id(project_id)
        result = self.backend.run_quick_task(project_id, text, input_path=input_path)
        if result.get("state") == "busy":
            self.reply_text(message_id, result.get("message", "任务忙，请稍后再试。"))
            return
        if result.get("state") not in ("executing", "completed"):
            self.reply_text(message_id, result.get("message", "任务启动失败。"))
            return
        if result.get("state") == "completed":
            self._deliver(chat_id, message_id, project_id)
            return
        final = self.backend.wait_completion(project_id, baseline)
        self._deliver(chat_id, message_id, project_id, final)

    def _deliver(
        self, chat_id: str, message_id: str, project_id: str, final: dict | None = None
    ) -> None:
        final = final or {"state": "unknown", "message": "", "memory": {}}
        state = final.get("state", "")
        memory = final.get("memory") or {}
        detail = str(final.get("message", "")).strip()
        if len(detail) > 1500:
            detail = detail[:1500] + "…"
        if state == "completed":
            if detail:
                self.reply_text(message_id, detail)
            artifact_sent = False
            for row in final.get("artifacts") or []:
                path = str((row or {}).get("path", ""))
                if path and Path(path).is_file():
                    artifact_sent = True
                    if not self.send_file(chat_id, Path(path)):
                        self.reply_text(
                            message_id, f"产物回传失败，文件在本机：{path}"
                        )
            if artifact_sent:
                return
            overview = str(memory.get("last_overview", ""))
            if overview and Path(overview).is_file():
                if not self.send_file(chat_id, Path(overview)):
                    self.reply_text(message_id, f"产物回传失败，文件在本机：{overview}")
            else:
                self.reply_text(message_id, "未找到生成的总览表文件，请到网页控制台查看。")
        elif state == "timeout":
            self.reply_text(message_id, "任务仍在执行（超过 15 分钟），完成后可发「状态」查询。")
        elif detail:
            self.reply_text(message_id, detail)
        else:
            self.reply_text(message_id, f"任务结束：{state or '未知状态'}，详情见网页端控制台。")


HELP_TEXT = (
    "【功能安全 Agent 飞书机器人】\n"
    "1. 直接发 zip/xlsx 接口包文件 → 自动生成《软件组件接口收发总览表》并回传\n"
    "2. 发飞书云文档/在线表格/多维表格链接 → 应用身份自动读取后处理\n"
    "   （文档含 TSR 需求时直接进入 SSR 改写；需先将文档对机器人开放）\n"
    "3. 发「生成接口总览表」→ 用上次的输入再跑一次\n"
    "4. 发「状态」→ 查看当前任务进度与最近产物\n"
    "5. 发「SSR改写」+ TSR 原文或批次 → 按 ssr-requirement-rewrite 规范改写为"
    "SSR 需求描述，回传改写方案\n"
    "6. 发「新对话」→ 开启全新会话（上下文清零，旧任务记录保留可查）\n"
    "复杂任务（Manager 规划、追溯确认、对比分析）请使用网页控制台。"
)


def main() -> None:
    bot = FeishuBot()
    print("飞书机器人已启动（长连接），在飞书里给应用发消息即可对话。Ctrl+C 退出。")
    bot.ws.start()


if __name__ == "__main__":
    main()
