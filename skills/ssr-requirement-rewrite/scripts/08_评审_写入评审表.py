import json, subprocess, sys, os

BASE = os.path.dirname(os.path.abspath(__file__))
# 复用前：只改本目录 config.json 一处（workbook_token / review_sheet_id）
CFG = json.load(open(os.path.join(BASE, "config.json"), encoding="utf-8"))
TOKEN = CFG['workbook_token']
SHEET = CFG['review_sheet_id']
fill = json.load(open(os.path.join(BASE, 'lwj_fill_r36.json'), encoding='utf-8'))


def put(rng, rows):
    cells = json.dumps(rows, ensure_ascii=False)
    cmd = ['lark-cli', 'sheets', '+cells-set', '--spreadsheet-token', TOKEN,
           '--sheet-id', SHEET, '--range', rng, '--cells', cells, '--as', 'user']
    out = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
    print('===', rng, 'exit', out.returncode)
    print(out.stdout[:300])
    if out.returncode != 0:
        print('STDERR:', out.stderr[:600]); sys.exit(1)
    try:
        d = json.loads(out.stdout)
    except Exception:
        print('WARN: 返回非 JSON，需回读确认'); return
    if not d.get('ok'):
        print('FAIL:', str(d.get('message', ''))[:300]); sys.exit(1)


def contiguous_blocks(rows):
    """把有序行号切成连续区间 [(lo, hi), ...]，避免把空档行写成空值。"""
    blocks = []
    for r in rows:
        if blocks and r == blocks[-1][1] + 1:
            blocks[-1] = (blocks[-1][0], r)
        else:
            blocks.append((r, r))
    return blocks


keys = sorted(int(k) for k in fill)
# 行 2~4 为表头/说明区，行 5 只写 J/K 两列：均不并进 E:L 连续块（沿用 r36 实测行为）
main_keys = [r for r in keys if r >= 6]
for lo, hi in contiguous_blocks(main_keys):
    put(f'E{lo}:L{hi}', [fill[str(r)] for r in range(lo, hi + 1)])
if '5' in fill:
    put('J5:K5', [[fill['5'][5], fill['5'][6]]])
