"""读取飞书云文档链接（docx / 在线表格 / 多维表 / wiki）为本地文件。

用机器人应用身份（config/.env 的 FEISHU_APP_ID / FEISHU_APP_SECRET）调
飞书开放平台 API。前置条件（在飞书开放平台配置）：
- 应用开通权限并发布：docx:document:readonly、sheets:spreadsheet:readonly（或
  drive:drive:readonly）、bitable:app:readonly、wiki:wiki:readonly
- 目标文档对应用可见（文档加为应用可用范围，或将机器人拉入文档所在群/知识库）
"""

from __future__ import annotations

import json
import re
import time
import urllib.parse
import urllib.request
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DOWNLOAD_DIR = PROJECT_ROOT / "data" / "cache" / "feishu_downloads"

DOC_LINK_PATTERN = re.compile(
    r"https?://[A-Za-z0-9.-]*(?:feishu\.cn|larkoffice\.com|larksuite\.com)"
    r"/(?:docx|sheets|base|wiki)/([A-Za-z0-9]+)",
)

_API = "https://open.feishu.cn/open-apis"
_token_cache: tuple[str, float] = ("", 0.0)


def load_creds() -> tuple[str, str]:
    values: dict[str, str] = {}
    env_path = PROJECT_ROOT / "config" / ".env"
    if env_path.exists():
        for line in env_path.read_text(encoding="utf-8", errors="replace").splitlines():
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, _, val = line.partition("=")
            values[key.strip()] = val.strip().strip('"').strip("'")
    app_id = values.get("FEISHU_APP_ID", "")
    secret = values.get("FEISHU_APP_SECRET", "")
    if not app_id or not secret:
        raise RuntimeError("缺少 FEISHU_APP_ID / FEISHU_APP_SECRET（写入 config/.env）")
    return app_id, secret


def _api_get(path: str, token: str, params: dict | None = None) -> dict:
    query = ""
    if params:
        query = "?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(
        f"{_API}{path}{query}",
        headers={"Authorization": f"Bearer {token}"},
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        body = json.loads(resp.read().decode("utf-8"))
    _raise_on_code(body)
    return body


def _api_post(path: str, token: str, payload: dict, params: dict | None = None) -> dict:
    query = ""
    if params:
        query = "?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(
        f"{_API}{path}{query}",
        data=json.dumps(payload).encode("utf-8"),
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        body = json.loads(resp.read().decode("utf-8"))
    _raise_on_code(body)
    return body


def _raise_on_code(body: dict) -> None:
    code = body.get("code", body.get("Code", 0))
    if code not in (0, None):
        msg = body.get("msg", body.get("Msg", ""))
        raise RuntimeError(f"飞书 API 错误 {code}: {msg}")


def _tenant_token(app_id: str, secret: str) -> str:
    global _token_cache
    now = time.time()
    if _token_cache[0] and now < _token_cache[1] - 120:
        return _token_cache[0]
    req = urllib.request.Request(
        f"{_API}/auth/v3/tenant_access_token/internal",
        data=json.dumps({"app_id": app_id, "app_secret": secret}).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        body = json.loads(resp.read().decode("utf-8"))
    if body.get("code") != 0:
        raise RuntimeError(f"获取 tenant_access_token 失败: {body.get('msg')}")
    _token_cache = (body["tenant_access_token"], now + int(body.get("expire", 3600)))
    return _token_cache[0]


def _cell(v) -> str:
    if v is None:
        return ""
    if isinstance(v, dict):
        for key in ("text", "value", "name", "option"):
            if key in v:
                return _cell(v[key])
        return json.dumps(v, ensure_ascii=False)
    if isinstance(v, list):
        return ";".join(_cell(x) for x in v)
    if isinstance(v, bool):
        return "TRUE" if v else "FALSE"
    return str(v)


def _rows_to_sheet(wb, title: str, rows: list[list]) -> None:
    from openpyxl.utils import get_column_letter

    base = re.sub(r"[\\/*?:\[\]]", "_", title)[:28] or "sheet"
    name, idx = base, 1
    while name in wb.sheetnames:
        idx += 1
        name = f"{base[:26]}_{idx}"
    ws = wb.create_sheet(name)
    for row in rows:
        ws.append([_cell(v) for v in row])
    for col in range(1, min(len(rows[0]) if rows else 1, 40) + 1):
        width = max((len(str(ws.cell(row=r, column=col).value or "")) for r in range(1, min(len(rows), 30) + 1)), default=8)
        ws.column_dimensions[get_column_letter(col)].width = min(max(width + 2, 8), 50)


def _resolve_wiki(token: str, auth: str) -> tuple[str, str]:
    body = _api_get("/wiki/v2/spaces/get_node", auth, params={"token": token})
    node = body["data"]["node"]
    return str(node.get("obj_type", "")), str(node.get("obj_token", ""))


def _fetch_docx(token: str, doc_id: str) -> dict:
    meta = _api_get(f"/docx/v1/documents/{doc_id}", token)
    title = str(meta.get("data", {}).get("document", {}).get("title") or "飞书文档")
    raw = _api_get(f"/docx/v1/documents/{doc_id}/raw_content", token)
    content = str(raw.get("data", {}).get("content", ""))
    return {"kind": "docx", "name": title, "content": content[:100000]}


def _fetch_sheets(token: str, sheet_token: str) -> dict:
    meta = _api_get(f"/sheets/v3/spreadsheets/{sheet_token}", token)
    title = str(meta.get("data", {}).get("spreadsheet", {}).get("title") or "飞书表格")
    query = _api_get(f"/sheets/v3/spreadsheets/{sheet_token}/sheets/query", token)
    sheets = query.get("data", {}).get("sheets", []) or []
    from openpyxl import Workbook

    wb = Workbook()
    wb.remove(wb.active)
    for item in sheets[:10]:
        sheet_id = str(item.get("sheet_id", ""))
        sheet_title = str(item.get("title") or sheet_id)
        props = item.get("grid_properties") or {}
        row_count = min(int(props.get("row_count", 2000)), 2000)
        col_count = min(int(props.get("column_count", 60)), 60)
        col_end = chr(min(ord("A") + col_count - 1, ord("Z")))
        rng = f"{sheet_id}!A1:{col_end}{row_count}"
        encoded = urllib.parse.quote(rng, safe="")
        body = _api_get(f"/sheets/v2/spreadsheets/{sheet_token}/values/{encoded}", token)
        values = (body.get("data") or {}).get("valueRange", {}).get("values") or []
        _rows_to_sheet(wb, sheet_title, values)
    DOWNLOAD_DIR.mkdir(parents=True, exist_ok=True)
    local = DOWNLOAD_DIR / f"{int(time.time())}_{re.sub(r'[\\\\/:*?\"<>|]', '_', title)[:60]}.xlsx"
    wb.save(local)
    return {"kind": "sheets", "name": title, "path": local}


def _fetch_base(token: str, app_token: str) -> dict:
    meta = _api_get(f"/bitable/v1/apps/{app_token}", token)
    title = str(meta.get("data", {}).get("app", {}).get("name") or "多维表格")
    tables_body = _api_get(
        f"/bitable/v1/apps/{app_token}/tables", token, params={"page_size": 100}
    )
    tables = tables_body.get("data", {}).get("items", []) or []
    from openpyxl import Workbook

    wb = Workbook()
    wb.remove(wb.active)
    for tb in tables[:10]:
        table_id = str(tb.get("table_id", ""))
        table_name = str(tb.get("name") or table_id)
        rows: list[list] = []
        page_token = ""
        while len(rows) < 1000:
            params: dict = {"page_size": 500}
            if page_token:
                params["page_token"] = page_token
            rec = _api_post(
                f"/bitable/v1/apps/{app_token}/tables/{table_id}/records/search",
                token,
                {},
                params=params,
            )
            items = rec.get("data", {}).get("items", []) or []
            if not rows and items:
                rows.append(sorted(items[0].get("fields", {}).keys()))
            for it in items:
                fields = it.get("fields", {})
                rows.append([fields.get(k) for k in rows[0]] if rows else [])
            page_token = str(rec.get("data", {}).get("page_token") or "")
            if not page_token or not items:
                break
        _rows_to_sheet(wb, table_name, rows)
    DOWNLOAD_DIR.mkdir(parents=True, exist_ok=True)
    local = DOWNLOAD_DIR / f"{int(time.time())}_{re.sub(r'[\\\\/:*?\"<>|]', '_', title)[:60]}.xlsx"
    wb.save(local)
    return {"kind": "base", "name": title, "path": local}


def fetch_url(app_id: str, secret: str, url: str) -> dict:
    """读取一个飞书文档链接，返回 {kind, name, path?, content?}。"""
    match = DOC_LINK_PATTERN.search(url)
    if not match:
        raise RuntimeError("不是可识别的飞书文档链接")
    token = match.group(1)
    kind = "wiki"
    m = re.search(r"/(docx|sheets|base|wiki)/", url)
    if m:
        kind = m.group(1)
    auth = _tenant_token(app_id, secret)
    if kind == "wiki":
        obj_type, obj_token = _resolve_wiki(token, auth)
        kind = obj_type if obj_type in ("docx", "sheet", "bitable") else "docx"
        token = obj_token
    if kind == "docx":
        return _fetch_docx(auth, token)
    if kind == "sheets":
        return _fetch_sheets(auth, token)
    if kind == "base":
        return _fetch_base(auth, token)
    raise RuntimeError(f"暂不支持读取该类型文档：{kind}")
