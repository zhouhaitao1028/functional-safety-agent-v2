#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""AIPilot 标签化：给 14 列挂标签池引用下拉（27 列正式表口径）。

2026-12-09 修正：
- 列位按飞书文档 rev2353 的 27 列正式表：I/J=章节-新/标题-新、K=严重度、M=安全状态、
  R/S/T=PIE060/070/210、Y~AC=ASIL/FHTI/FDTI/FRTI/FCTI。
- 修正池区间：D2:D128（127 项）、G2:G26（25 项）、J2:J13（12 项）、L2:L9（8 项）、
  M2:M11（10 项）、N2:N5（4 项）。
- PIE210 配色补齐 12 个，保证 highlight_colors 数=池项数。
- 写入前按表头文字校验列位，不符立即中止，避免把标签池挂错列。
- 结果文件写入脚本目录 reports/，不再依赖 r16/ 目录。

注意：本脚本仍走 lark-cli 在线表格，属历史存档；离线模式下不要运行。
"""
import json, subprocess, sys, time, os, re, csv, io

BASE = os.path.dirname(os.path.abspath(__file__))
CFG = json.load(open(os.path.join(BASE, "config.json"), encoding="utf-8"))
TOKEN = CFG["workbook_token"]
POOL = f"'{CFG['pool_sheet_name']}'"
SKIP_HEADER_CHECK = "--skip-header-check" in sys.argv

# 目标列 -> 表头关键字（27 列正式表）
HEADER_EXPECT = {
    "C": "需求状态", "F": "需求分类", "I": "章节-新", "J": "标题-新",
    "K": "严重度", "M": "安全状态", "R": "PIE060", "S": "PIE070",
    "T": "PIE210", "Y": "ASIL", "Z": "FHTI", "AA": "FDTI",
    "AB": "FRTI", "AC": "FCTI",
}

# (目标列, 源范围, 多选?, 配色数组或None)
PIE060_COLORS = ["D9F5D6", "F8DEF8", "ECE2FE", "BACEFD", "A9EFE6", "FDE2E2", "FED4A4", "B1E8FC", "F8E6AB"]
PIE070_COLORS = ["ECE2FE", "D9F5D6", "A9EFE6", "BACEFD", "FDE2E2", "FED4A4", "B1E8FC", "F8E6AB", "EEF6C6"]
PIE210_COLORS = ["EEF6C6", "BACEFD", "A9EFE6", "FED4A4", "FED4A4", "B1E8FC", "BACEFD", "FDE2E2", "ECE2FE", "B1E8FC", "F8E6AB", "D9F5D6"]

JOBS = [
    ("C",  f"{POOL}!A2:A6",   False, None),           # 需求状态（5）
    ("F",  f"{POOL}!B2:B3",   False, None),           # 需求分类（2）
    ("I",  f"{POOL}!C2:C47",  False, None),           # 章节-新（46，单选）
    ("J",  f"{POOL}!D2:D128", True,  None),           # 标题-新（127，多选）
    ("K",  f"{POOL}!E2:E4",   False, None),           # 严重度（3）
    ("M",  f"{POOL}!G2:G26",  True,  None),           # 安全状态（25，多选）
    ("R",  f"{POOL}!H2:H10",  True,  PIE060_COLORS),  # PIE060（9）
    ("S",  f"{POOL}!I2:I10",  True,  PIE070_COLORS),  # PIE070（9）
    ("T",  f"{POOL}!J2:J13",  True,  PIE210_COLORS),  # PIE210（12）
    ("Y",  f"{POOL}!K2:K8",   False, None),           # ASIL（7）
    ("Z",  f"{POOL}!L2:L9",   False, None),           # FHTI（8）
    ("AA", f"{POOL}!M2:M11",  False, None),           # FDTI（10）
    ("AB", f"{POOL}!N2:N5",   False, None),           # FRTI（4）
    ("AC", f"{POOL}!O2:O2",   False, None),           # FCTI（1）
]


def idx_to_col(i):
    s, i = "", i + 1
    while i:
        i, r = divmod(i - 1, 26)
        s = chr(ord("A") + r) + s
    return s


def fetch_header_row():
    """读取第 1 行表头，返回 {列字母: 表头文本}。"""
    p = subprocess.run(
        ["lark-cli", "sheets", "+csv-get", "--spreadsheet-token", TOKEN,
         "--sheet-id", CFG["target_sheet_id"], "--range", "A1:AG1", "--as", "user"],
        capture_output=True, text=True, timeout=60,
    )
    if p.returncode != 0:
        raise RuntimeError(f"读取表头失败: {p.stderr[:300]}")
    d = json.loads(p.stdout)
    txt = (d.get("data") or {}).get("annotated_csv") or ""
    for line in txt.splitlines():
        m = re.match(r"^(?:\[[^\]]*\])?\[row=1\](.*)$", line)
        if not m:
            continue
        rest = m.group(1)
        if rest.startswith(" "):
            rest = rest[1:]
        vals = next(csv.reader(io.StringIO(rest))) if rest else []
        return {idx_to_col(i): (v or "").strip() for i, v in enumerate(vals)}
    return {}


def check_headers():
    if SKIP_HEADER_CHECK:
        print("WARN: 已跳过表头校验（--skip-header-check）")
        return
    headers = fetch_header_row()
    if not headers:
        raise RuntimeError("表头为空，无法校验列位；确认第 1 行是表头后重试，或加 --skip-header-check")
    mismatches = []
    for col, expect in HEADER_EXPECT.items():
        got = headers.get(col, "")
        if expect.lower() not in got.lower():
            mismatches.append(f"{col} 期望含『{expect}』，实际『{got}』")
    if mismatches:
        raise RuntimeError("列位校验失败，未写入任何下拉：\n  " + "\n  ".join(mismatches))
    print("表头校验通过：" + ", ".join(f"{c}={headers.get(c, '')}" for c in HEADER_EXPECT))


results = []
check_headers()

for col, src, multi, colors in JOBS:
    rng = f"{CFG['target_sheet_name']}!{col}2:{col}{CFG['target_last_row']}"
    cmd = ["lark-cli", "sheets", "+dropdown-update",
           "--spreadsheet-token", TOKEN,
           "--ranges", json.dumps([rng], ensure_ascii=False),
           "--source-range", src, "--json"]
    if multi:
        cmd.append("--multiple")
    if colors:
        cmd += ["--colors", json.dumps(colors)]
    t0 = time.time()
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
    out = p.stdout.strip()
    rec = {"col": col, "range": rng, "source": src, "multi": multi,
           "colors": len(colors) if colors else 0, "rc": p.returncode,
           "secs": round(time.time() - t0, 1)}
    try:
        d = json.loads(out)
        rec["ok"] = d.get("ok")
        data = d.get("data") or {}
        if isinstance(data, dict):
            rec["revision"] = data.get("revision")
            rec["warnings"] = data.get("warnings")
            rec["result"] = data.get("result")
        else:
            rec["data"] = str(data)[:200]
        if not d.get("ok"):
            rec["message"] = str(d.get("message", ""))[:300]
    except Exception as e:
        rec["parse_error"] = str(e)
        rec["stdout_head"] = out[:400]
        rec["stderr_head"] = p.stderr[:400]
    results.append(rec)
    print(json.dumps(rec, ensure_ascii=False), flush=True)

fails = [r for r in results if r.get("ok") is not True]
print("\nSUMMARY:", len(results) - len(fails), "ok /", len(fails), "failed")
outdir = os.path.join(BASE, "reports")
os.makedirs(outdir, exist_ok=True)
json.dump(results, open(os.path.join(outdir, "dropdown_results.json"), "w", encoding="utf-8"),
          ensure_ascii=False, indent=1)
sys.exit(1 if fails else 0)
