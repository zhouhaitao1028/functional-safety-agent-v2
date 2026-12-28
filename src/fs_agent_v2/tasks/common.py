"""快任务共享设施：输入路径解析、总览表判定、模型客户端与执行上下文。"""

from __future__ import annotations

from dataclasses import dataclass, replace
from pathlib import Path
from typing import Callable
import re

from ..errors import ContractError
from ..model import OpenAICompatibleChatClient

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


@dataclass
class TaskContext:
    """一次快任务执行所需的全部依赖，由 web 层装配后传给执行器。"""

    engine: object  # DynamicWorkEngine，避免 tasks 层与编排层互相 import
    project_id: str
    project_dir: Path
    definition: dict
    request: str
    input_path: str
    secondary_input_path: str
    max_evidence: int
    model: str
    user_message: dict
    append_flow_message: Callable[[str, str, dict], dict]


def clean_input_path(raw: str) -> str:
    """Normalize pasted paths: strip wrapping quotes added by Windows “复制文件地址”."""
    value = raw.strip()
    while value and value[0] in {'"', "'"}:
        value = value[1:].lstrip()
    while value and value[-1] in {'"', "'"}:
        value = value[:-1].rstrip()
    return value


_PATH_PATTERN = re.compile(r"[A-Za-z]:[\\/][^\s\"'，。；；！？]+")


def extract_paths_from_text(text: str) -> list[str]:
    """Extract plausible file paths mentioned in free-form user text."""
    paths: list[str] = []
    for match in _PATH_PATTERN.findall(text or ""):
        cleaned = clean_input_path(match)
        if cleaned and cleaned not in paths and Path(cleaned).exists():
            paths.append(cleaned)
    return paths


_OVERVIEW_EXTS = {".xlsx", ".xlsm", ".xltx", ".xltm"}


def is_overview_workbook(path: str) -> bool:
    """compare_overviews 的输入必须是 Excel 总览表，压缩包等接口包不可比较。"""
    return Path(path).suffix.lower() in _OVERVIEW_EXTS


def suggested_old_overview(primary: str, memory: dict) -> str:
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


def ordered_interface_overviews(
    primary_path: str, secondary_path: str, ordering: str
) -> tuple[str, str]:
    """Return deterministic new/old paths without letting the model inspect files."""
    primary = clean_input_path(primary_path)
    secondary = clean_input_path(secondary_path)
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


def explicit_modification_time_rule(request: str) -> bool:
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


def deepseek_client(
    engine: object, agent_id: str, model: str
) -> OpenAICompatibleChatClient:
    if model not in DEEPSEEK_MODEL_IDS:
        raise ContractError(f"unsupported DeepSeek model: {model}")
    config = engine.registry.resolve_api(agent_id)
    if "api.deepseek.com" not in config.base_url:
        raise ContractError(
            f"agent {agent_id} is not configured for the DeepSeek API"
        )
    return OpenAICompatibleChatClient(replace(config, model=model))
