#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""AIPilot 标签化：给 14 列挂标签池引用下拉。顺序执行，逐条记录结果。"""
import json, subprocess, sys, time, os

# 复用前：只改本目录 config.json 一处（workbook_token / pool_sheet_name / target_sheet_name / target_last_row）
CFG = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "config.json"), encoding="utf-8"))
TOKEN = CFG["workbook_token"]
POOL = f"'{CFG['pool_sheet_name']}'"

# (目标列, 源范围, 多选?, 配色数组或None)
PIE060_COLORS = ["D9F5D6","F8DEF8","ECE2FE","BACEFD","A9EFE6","FDE2E2","FED4A4","B1E8FC","F8E6AB"]
PIE070_COLORS = ["ECE2FE","D9F5D6","A9EFE6","BACEFD","FDE2E2","FED4A4","B1E8FC","F8E6AB","EEF6C6"]
PIE210_COLORS = ["EEF6C6","BACEFD","A9EFE6","FED4A4","FED4A4","B1E8FC","BACEFD","FDE2E2","ECE2FE","B1E8FC","F8E6AB"]

JOBS = [
    ("C",  f"{POOL}!A2:A6",   False, None),          # 需求状态
    ("F",  f"{POOL}!B2:B3",   False, None),          # 需求分类
    ("I",  f"{POOL}!C2:C47",  True,  None),          # 章节-新
    ("J",  f"{POOL}!D2:D127", True,  None),          # 标题-新
    ("K",  f"{POOL}!E2:E4",   False, None),          # 严重度
    ("M",  f"{POOL}!G2:G22",  True,  None),          # 行车安全状态-新国标
    ("R",  f"{POOL}!H2:H10",  True,  PIE060_COLORS), # PIE060
    ("S",  f"{POOL}!I2:I10",  True,  PIE070_COLORS), # PIE070
    ("T",  f"{POOL}!J2:J12",  True,  PIE210_COLORS), # PIE210
    ("Y",  f"{POOL}!K2:K8",   False, None),          # ASIL
    ("Z",  f"{POOL}!L2:L8",   False, None),          # FHTI
    ("AA", f"{POOL}!M2:M6",   False, None),          # FDTI
    ("AB", f"{POOL}!N2:N3",   False, None),          # FRTI
    ("AC", f"{POOL}!O2:O2",   False, None),          # FCTI
]

results = []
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
           "colors": bool(colors), "rc": p.returncode, "secs": round(time.time()-t0,1)}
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
            rec["message"] = str(d.get("message",""))[:300]
    except Exception as e:
        rec["parse_error"] = str(e)
        rec["stdout_head"] = out[:400]
        rec["stderr_head"] = p.stderr[:400]
    results.append(rec)
    print(json.dumps(rec, ensure_ascii=False), flush=True)

fails = [r for r in results if r.get("ok") is not True]
print("\nSUMMARY:", len(results)-len(fails), "ok /", len(fails), "failed")
json.dump(results, open("r16/dropdown_results.json","w"), ensure_ascii=False, indent=1)
sys.exit(1 if fails else 0)
