"""软件接口任务执行器：模型理解意图，确定性工具执行并校验。

从 web/app.py 迁出。包含该任务专用的计划模板（SoftwareInterfacePlanRequest）
与契约构造器（software_interface_workplan）。
"""

from __future__ import annotations

from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

from ..errors import ContractError, FunctionalSafetyError
from ..orchestration import SoftwareInterfaceIntentRuntime, WorkflowRuntime
from .common import (
    TaskContext,
    clean_input_path,
    deepseek_client,
    explicit_modification_time_rule,
    extract_paths_from_text,
    is_overview_workbook,
    ordered_interface_overviews,
    suggested_old_overview,
)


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


def software_interface_workplan(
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
                "location": clean_input_path(body.primary_path),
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
                "location": clean_input_path(body.primary_path),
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


def run(context: TaskContext) -> dict:
    engine = context.engine
    project_id = context.project_id
    definition = context.definition
    user_message = context.user_message
    append_flow_message = context.append_flow_message

    conversation = engine.load_messages(project_id, limit=12)
    working_memory = engine.execution.get_working_memory(
        project_id, "software_interface"
    )
    prior_memory = (working_memory or {}).get("value", {}) or {}
    last_inputs = prior_memory.get("last_inputs") or {}
    text_paths = extract_paths_from_text(context.request)

    def resolve_input(supplied: str, *fallbacks: str) -> str:
        cleaned = clean_input_path(supplied)
        if cleaned:
            return cleaned
        for fallback in fallbacks:
            if fallback:
                return fallback
        return ""

    input_path = resolve_input(
        context.input_path,
        text_paths[0] if text_paths else "",
        last_inputs.get("primary_input") or "",
    )
    secondary_input_path = resolve_input(
        context.secondary_input_path,
        text_paths[1] if len(text_paths) > 1 else "",
        last_inputs.get("secondary_input") or "",
    )
    long_term_memory = engine.execution.memories(
        project_id,
        agent_id=definition["agent_id"],
        status="confirmed",
        limit=10,
    )
    client = deepseek_client(engine, definition["agent_id"], context.model)
    intent = SoftwareInterfaceIntentRuntime(engine).interpret(
        context.request,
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
        key in (context.request or "")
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
            clean_input_path(str(row.get("path", "")))
            for row in (prior_memory.get("overview_history") or [])
            if isinstance(row, dict) and row.get("path")
        ]
        history_paths = [
            path
            for path in history_paths
            if path and is_overview_workbook(path) and Path(path).exists()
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
                    if is_overview_workbook(path) and Path(path).exists()
                ]
        if history_paths:
            if (
                not input_path or not is_overview_workbook(input_path)
            ) and history_paths[-1] != effective_secondary_input:
                input_path = history_paths[-1]
            if (
                (
                    not effective_secondary_input
                    or not is_overview_workbook(effective_secondary_input)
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
            and is_overview_workbook(input_path)
            and Path(input_path).exists()
            and not effective_secondary_input
        ):
            candidate = ""
            for item in (
                history_paths[-1] if history_paths else "",
                str(prior_memory.get("last_overview") or ""),
            ):
                cleaned = clean_input_path(item)
                if (
                    cleaned
                    and is_overview_workbook(cleaned)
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
        last_overview = clean_input_path(
            str(prior_memory.get("last_overview") or "")
        )
        if last_overview and is_overview_workbook(last_overview):
            if (
                input_path
                and not is_overview_workbook(input_path)
                and last_overview != effective_secondary_input
            ):
                input_path = last_overview
            if (
                effective_secondary_input
                and not is_overview_workbook(effective_secondary_input)
                and last_overview != input_path
            ):
                effective_secondary_input = last_overview
        invalid_inputs = [
            (role, path)
            for role, path in (
                ("新版", input_path),
                ("旧版", effective_secondary_input),
            )
            if path and not is_overview_workbook(path)
        ]
        if invalid_inputs or not effective_secondary_input:
            found = len(
                {
                    path
                    for path in (input_path, effective_secondary_input, *history_paths)
                    if path and is_overview_workbook(path) and Path(path).exists()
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
        explicit_rule = explicit_modification_time_rule(context.request)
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
        suggestion = suggested_old_overview(input_path, prior_memory)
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
    primary_path, secondary_path = ordered_interface_overviews(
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
        max_evidence=context.max_evidence,
    )
    run_key = user_message["id"].removeprefix("msg-")
    plan = software_interface_workplan(template, run_key=run_key)
    plan_record = engine.submit_workplan(
        project_id,
        plan,
        provenance={
            "source": "quick_task_router",
            "quick_task_id": definition["id"],
            "agent_id": definition["agent_id"],
            "user_request": context.request.strip(),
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
        f"Fixed route {definition['id']} -> {definition['agent_id']}; no human plan review required.",
    )
    run_result = WorkflowRuntime(engine).run_next(
        project_id,
        query=context.request.strip(),
        max_findings=context.max_evidence,
        model=context.model,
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
