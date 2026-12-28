"""27 列正式表口径在线存档：工作簿四表 vs 主文档逐列比对。

注意：主文档 sheet_id 需填入 config.main_sheet_ids（不能复用工作簿 id）。
ADAS 数据行自 F 列起右移一列，列位以表头文字复核后再写。
"""
import json, subprocess, io, csv, re, os

BASE = os.path.dirname(os.path.abspath(__file__))
# 复用前：只改本目录 config.json 一处。
# 注意：飞书 sheet_id 是「工作簿内唯一」，主文档必须配自己的 main_sheet_ids，不能复用工作簿的 sheets id。
CFG = json.load(open(os.path.join(BASE, "config.json"), encoding="utf-8"))
WORK = CFG['workbook_token']
MAIN = CFG['workbook_main_token']
MAIN_SHEETS = CFG.get('main_sheet_ids') or {}


def fetch(token, sheet, rng):
    r = subprocess.run(['lark-cli', 'sheets', '+csv-get', '--spreadsheet-token', token,
                        '--sheet-id', sheet, '--range', rng, '--format', 'json'],
                       capture_output=True, text=True, timeout=60)
    if r.returncode != 0:
        raise RuntimeError(f"{sheet} {rng}: lark-cli exit {r.returncode}: {r.stderr[:200]}")
    d = json.loads(r.stdout)
    if not d.get('ok'):
        err = (d.get('error') or {}).get('message', '')
        raise RuntimeError(f"{sheet} {rng}: {err[:120]}")
    out = {}
    for line in d['data']['annotated_csv'].split('\n'):
        line = line.rstrip('\r')
        if not line.strip():
            continue
        m = re.match(r'^(?:\[[^\]]*\])?\[row=(\d+)\](.*)$', line)
        if not m:
            continue
        rest = m.group(2)
        if rest.startswith(' '):      # 只消费一个分隔空格，保留值本身的字节
            rest = rest[1:]
        out[int(m.group(1))] = rest   # 保留整格原文（含多选/多值），不再取 vals[0]
    return out


JOBS = []
# 27 列口径对账列：A=SSR ID、E=TSR 映射、I/J=章节-新/标题-新、L=需求描述、M=安全状态
for name, cols in (('AIPilot', ['A', 'E', 'I', 'J', 'L', 'M']),
                   ('ADAS', ['A', 'E', 'I', 'J', 'L', 'M']),
                   ('AIParking', ['A', 'E', 'I', 'J', 'L', 'M']),
                   ('LPNP', ['A', 'E', 'I', 'J', 'L', 'M'])):
    sid = CFG['sheets'][name]['id']
    last = int(CFG['sheets'][name]['last_row'])
    JOBS.append((name, sid, last, cols))

report = {}
for name, sheet, last, cols in JOBS:
    main_sheet = MAIN_SHEETS.get(name)
    if not main_sheet:
        raise RuntimeError(
            f"config.main_sheet_ids 缺少『{name}』的主文档 sheet_id。"
            "主文档与工作簿的 sheet_id 不同，请先从主文档获取后填入，不能复用工作簿 id。")
    for c in cols:
        rng = f"{c}2:{c}{last}"
        w = fetch(WORK, sheet, rng)
        m = fetch(MAIN, main_sheet, rng)
        diff = [(r, m.get(r, ''), w.get(r, '')) for r in range(2, last + 1) if w.get(r, '') != m.get(r, '')]
        report[f"{name}:{c}"] = {'total': last - 1, 'diff': diff}
        print(f"{name}:{c} 行数={last - 1} 差异={len(diff)}")
        for r, mv, wv in diff[:60]:
            print(f"  row{r}: 主[{mv}] → 工[{wv}]")
json.dump(report, open(os.path.join(BASE, 'diff_report.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
print("saved diff_report.json")
