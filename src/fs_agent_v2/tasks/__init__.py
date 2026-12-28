"""快任务执行器包：任务配置（config/tasks/quick_tasks.json）+ 执行器注册表。

新增快任务 = 在 config/tasks/quick_tasks.json 加一条（含 executor 字段）；
复用现有执行器零代码，新执行模式在 tasks/ 下加一个模块并注册进 TASK_EXECUTORS。
"""

from __future__ import annotations

from pathlib import Path
import json

from ..errors import ContractError
from . import interface_generation, ssr_requirement_rewrite

TASK_EXECUTORS = {
    "interface_generation": interface_generation.run,
    "ssr_requirement_rewrite": ssr_requirement_rewrite.run,
}

_REQUIRED_FIELDS = {
    "id",
    "title",
    "description",
    "agent_id",
    "input_label",
    "input_type",
    "plan_approval",
    "result_approval",
    "executor",
    "channel",
}


def load_quick_tasks(config_path: Path) -> dict[str, dict]:
    """加载快任务配置并校验字段完整性与 executor 注册名。"""
    if not config_path.is_file():
        raise ContractError(f"quick tasks config missing: {config_path}")
    value = json.loads(config_path.read_text(encoding="utf-8"))
    if not isinstance(value, dict) or not value:
        raise ContractError("quick tasks config must be a non-empty object")
    for task_id, definition in value.items():
        if not isinstance(definition, dict):
            raise ContractError(f"quick task {task_id} must be an object")
        if definition.get("id") != task_id:
            raise ContractError(f"quick task key/id mismatch: {task_id}")
        missing = _REQUIRED_FIELDS - definition.keys()
        if missing:
            raise ContractError(
                f"quick task {task_id} is missing fields: {sorted(missing)}"
            )
        if definition["executor"] not in TASK_EXECUTORS:
            raise ContractError(
                f"quick task {task_id} has unregistered executor: "
                f"{definition['executor']}"
            )
    return value
