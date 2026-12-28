from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

from openpyxl import load_workbook
from openpyxl.styles import Font, PatternFill
from openpyxl.worksheet.worksheet import Worksheet

from .constants import (
    CHANGE_RECORD_HEADER,
    COMPARE_RESULT_SHEET,
    DIFF_STATUS_HEADER,
    MANUALLY_CONFIRMED_STATUSES,
    RENAME_CANDIDATE_SHEET,
    STATUS_MODIFIED,
    STATUS_MANUALLY_CONFIRMED,
    STATUS_MANUALLY_CONFIRMED_BOTH,
    STATUS_MANUALLY_CONFIRMED_SHEET1,
    STATUS_MANUALLY_CONFIRMED_SHEET2,
    STATUS_NEW_ONLY,
    STATUS_OLD_ONLY,
)


CONFIRMED_STATUS = STATUS_MANUALLY_CONFIRMED
CONFIRM_SAME_INTERFACE = "同接口"
PLACEHOLDER_VALUES = {"", "/", "\\", "none", "None", "NULL", "null"}
CONFIRMED_FILL = PatternFill("solid", fgColor="D9EAF7")
CONFIRMED_FONT = Font(color="1F4E78", bold=True)


@dataclass(frozen=True)
class ApplyConfirmationsResult:
    confirmed: int
    updated_rows: int
    missing_pairs: int


@dataclass(frozen=True)
class ConfirmationRecord:
    module: str
    direction: str
    param_method: str
    data_type: str
    pp_topic: str
    data_type_level1: str
    data_type_level2: str
    meaning: str
    old_signal: str
    new_signal: str


def apply_manual_confirmations(workbook_path: Path) -> ApplyConfirmationsResult:
    workbook_path = Path(workbook_path)
    if not workbook_path.exists():
        raise FileNotFoundError(f"结果文件不存在: {workbook_path}")

    workbook = load_workbook(workbook_path)
    try:
        if COMPARE_RESULT_SHEET not in workbook.sheetnames:
            raise ValueError(f"缺少工作表: {COMPARE_RESULT_SHEET}")
        if RENAME_CANDIDATE_SHEET not in workbook.sheetnames:
            raise ValueError(f"缺少工作表: {RENAME_CANDIDATE_SHEET}")

        result_sheet = workbook[COMPARE_RESULT_SHEET]
        rename_sheet = workbook[RENAME_CANDIDATE_SHEET]
        result_headers = _headers(result_sheet)
        rename_headers = _headers(rename_sheet)

        diff_col = _required_header(result_headers, DIFF_STATUS_HEADER)
        record_col = _required_header(result_headers, CHANGE_RECORD_HEADER)

        confirmed = 0
        updated_rows = 0
        missing_pairs = 0
        for row_idx in range(2, rename_sheet.max_row + 1):
            if _cell_text(rename_sheet.cell(row_idx, _required_header(rename_headers, "人工确认结果")).value) != CONFIRM_SAME_INTERFACE:
                continue
            confirmed += 1
            record = _confirmation_record(rename_sheet, row_idx, rename_headers)
            new_row = _find_result_row(
                result_sheet,
                result_headers,
                record,
                record.new_signal,
                {STATUS_NEW_ONLY, *MANUALLY_CONFIRMED_STATUSES},
            )
            old_row = _find_result_row(
                result_sheet,
                result_headers,
                record,
                record.old_signal,
                {STATUS_OLD_ONLY, *MANUALLY_CONFIRMED_STATUSES},
            )
            if new_row is None or old_row is None:
                modified_row = _find_modified_result_row(result_sheet, result_headers, record)
                if modified_row is None:
                    missing_pairs += 1
                    continue
                target_rows = ((modified_row, STATUS_MANUALLY_CONFIRMED_BOTH),)
            else:
                target_rows = (
                    (new_row, STATUS_MANUALLY_CONFIRMED_SHEET1),
                    (old_row, STATUS_MANUALLY_CONFIRMED_SHEET2),
                )

            change_record = _change_record_text(record)
            for target_row, status in target_rows:
                result_sheet.cell(target_row, diff_col).value = status
                result_sheet.cell(target_row, diff_col).font = CONFIRMED_FONT
                result_sheet.cell(target_row, diff_col).fill = CONFIRMED_FILL
                result_sheet.cell(target_row, record_col).value = change_record
            updated_rows += len(target_rows)

        workbook.save(workbook_path)
        return ApplyConfirmationsResult(
            confirmed=confirmed,
            updated_rows=updated_rows,
            missing_pairs=missing_pairs,
        )
    finally:
        workbook.close()


def _confirmation_record(sheet: Worksheet, row_idx: int, headers: dict[str, int]) -> ConfirmationRecord:
    return ConfirmationRecord(
        module=_pair_value(sheet.cell(row_idx, _required_header(headers, "模块名字")).value),
        direction=_pair_value(sheet.cell(row_idx, _required_header(headers, "Signal方向")).value),
        param_method=_pair_value(sheet.cell(row_idx, _required_header(headers, "传参方式")).value),
        data_type=_pair_value(sheet.cell(row_idx, _required_header(headers, "数据类型")).value),
        pp_topic=_pair_value(sheet.cell(row_idx, _required_header(headers, "PP接口/Topic接口")).value),
        data_type_level1=_pair_value(sheet.cell(row_idx, _required_header(headers, "DataType接口（一级）")).value),
        data_type_level2=_pair_value(sheet.cell(row_idx, _required_header(headers, "DataType接口（二级）")).value),
        meaning=_preferred_pair_value(sheet.cell(row_idx, _required_header(headers, "Signal中文含义")).value),
        old_signal=_pair_value(sheet.cell(row_idx, _required_header(headers, "Signal接口")).value, version="OLD_VERSION"),
        new_signal=_pair_value(sheet.cell(row_idx, _required_header(headers, "Signal接口")).value, version="NEW_VERSION"),
    )


def _find_result_row(
    sheet: Worksheet,
    headers: dict[str, int],
    record: ConfirmationRecord,
    signal: str,
    allowed_statuses: set[str],
) -> int | None:
    for row_idx in range(2, sheet.max_row + 1):
        status = _cell_text(sheet.cell(row_idx, _required_header(headers, DIFF_STATUS_HEADER)).value)
        if status not in allowed_statuses:
            continue
        if _cell_text(sheet.cell(row_idx, _required_header(headers, "模块名字")).value) != record.module:
            continue
        if _cell_text(sheet.cell(row_idx, _required_header(headers, "Signal方向")).value) != record.direction:
            continue
        if _cell_text(sheet.cell(row_idx, _required_header(headers, "传参方式")).value) != record.param_method:
            continue
        if _cell_text(sheet.cell(row_idx, _required_header(headers, "数据类型")).value) != record.data_type:
            continue
        if _cell_text(sheet.cell(row_idx, _required_header(headers, "PP接口/Topic接口")).value) != record.pp_topic:
            continue
        if _cell_text(sheet.cell(row_idx, _required_header(headers, "DataType接口（一级）")).value) != record.data_type_level1:
            continue
        if _cell_text(sheet.cell(row_idx, _required_header(headers, "DataType接口（二级）")).value) != record.data_type_level2:
            continue
        if _cell_text(sheet.cell(row_idx, _required_header(headers, "Signal接口")).value) != signal:
            continue
        return row_idx
    return None


def _find_modified_result_row(
    sheet: Worksheet,
    headers: dict[str, int],
    record: ConfirmationRecord,
) -> int | None:
    for row_idx in range(2, sheet.max_row + 1):
        status = _cell_text(sheet.cell(row_idx, _required_header(headers, DIFF_STATUS_HEADER)).value)
        if status not in {STATUS_MODIFIED, *MANUALLY_CONFIRMED_STATUSES}:
            continue
        if not _row_matches_record(sheet, headers, row_idx, record):
            continue
        signal_value = sheet.cell(row_idx, _required_header(headers, "Signal接口")).value
        if not _result_signal_matches(signal_value, record.new_signal, record.old_signal):
            continue
        return row_idx
    return None


def _row_matches_record(
    sheet: Worksheet,
    headers: dict[str, int],
    row_idx: int,
    record: ConfirmationRecord,
) -> bool:
    return (
        _cell_text(sheet.cell(row_idx, _required_header(headers, "模块名字")).value) == record.module
        and _cell_text(sheet.cell(row_idx, _required_header(headers, "Signal方向")).value) == record.direction
        and _cell_text(sheet.cell(row_idx, _required_header(headers, "传参方式")).value) == record.param_method
        and _cell_text(sheet.cell(row_idx, _required_header(headers, "数据类型")).value) == record.data_type
        and _cell_text(sheet.cell(row_idx, _required_header(headers, "PP接口/Topic接口")).value) == record.pp_topic
        and _cell_text(sheet.cell(row_idx, _required_header(headers, "DataType接口（一级）")).value) == record.data_type_level1
        and _cell_text(sheet.cell(row_idx, _required_header(headers, "DataType接口（二级）")).value) == record.data_type_level2
    )


def _result_signal_matches(value: Any, new_signal: str, old_signal: str) -> bool:
    text = _cell_text(value)
    if text in {new_signal, old_signal}:
        return True

    lines = [line.strip() for line in text.replace("\r\n", "\n").replace("\r", "\n").split("\n") if line.strip()]
    if not lines:
        return False

    current_value = lines[0]
    old_values = [
        _extract_result_version_value(line)
        for line in lines[1:]
    ]
    old_values = [old_value for old_value in old_values if old_value]

    if current_value == new_signal and (not old_values or old_signal in old_values):
        return True
    if current_value == old_signal and (not old_values or new_signal in old_values):
        return True
    return False


def _extract_result_version_value(text: str) -> str:
    for separator in (":", "："):
        if separator in text:
            result = text.split(separator, 1)[1].strip()
            return result[:-1].strip() if result.endswith(";") else result
    return text.strip()


def _change_record_text(record: ConfirmationRecord) -> str:
    direction_text = _direction_action_text(record.direction)
    meaning = record.meaning if not _is_placeholder(record.meaning) else "未填写中文含义"
    return f"{record.module}：{direction_text}的“{meaning}”从“{record.old_signal}”改为“{record.new_signal}”。"


def _direction_action_text(direction: str) -> str:
    normalized = direction.strip().lower()
    if normalized == "input":
        return "接收"
    if normalized == "output":
        return "发送"
    return "传输"


def _preferred_pair_value(value: Any) -> str:
    new_value = _pair_value(value, version="NEW_VERSION")
    if not _is_placeholder(new_value):
        return new_value
    return _pair_value(value, version="OLD_VERSION")


def _pair_value(value: Any, version: str = "NEW_VERSION") -> str:
    text = _cell_text(value)
    old_prefix = "OLD_VERSION:"
    new_prefix = "NEW_VERSION:"
    if old_prefix not in text or new_prefix not in text:
        return text

    old_value = _extract_version_value(text, old_prefix)
    new_value = _extract_version_value(text, new_prefix)
    return old_value if version == "OLD_VERSION" else new_value


def _extract_version_value(text: str, prefix: str) -> str:
    start = text.find(prefix)
    if start < 0:
        return ""
    value_start = start + len(prefix)
    next_positions = [
        pos
        for other_prefix in ("NEW_VERSION:", "OLD_VERSION:")
        if other_prefix != prefix
        for pos in [text.find(other_prefix, value_start)]
        if pos >= 0
    ]
    value_end = min(next_positions) if next_positions else len(text)
    result = text[value_start:value_end].strip()
    if result.endswith(";"):
        result = result[:-1].strip()
    return result


def _headers(sheet: Worksheet) -> dict[str, int]:
    return {
        _cell_text(cell.value): cell.column
        for cell in sheet[1]
        if _cell_text(cell.value)
    }


def _required_header(headers: dict[str, int], name: str) -> int:
    if name not in headers:
        raise ValueError(f"缺少列: {name}")
    return headers[name]


def _is_placeholder(value: str) -> bool:
    return value.strip() in PLACEHOLDER_VALUES


def _cell_text(value: Any) -> str:
    if value is None:
        return ""
    return str(value).strip()
