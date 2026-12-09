"""27 列正式表口径在线存档：审计 AIParking/LPNP/ADAS 的 C/G/H/K/R/S/T/M 列。

列位以飞书文档 rev2353 为准；ADAS 数据行自 F 列起右移一列的历史差异仍需按表头复核。
本脚本只读不写，误跑不会改数据。
"""
import json, re, csv, io, subprocess, os

BASE = os.path.dirname(os.path.abspath(__file__))
CACHE = os.path.join(BASE, "cache")
os.makedirs(CACHE, exist_ok=True)

# 复用前：只改本目录 config.json 一处（workbook_token / sheets 各表 id、last_row）
CFG = json.load(open(os.path.join(BASE, "config.json"), encoding="utf-8"))
TOKEN = CFG["workbook_token"]
def fetch(sheet, rng, out):
    out = os.path.join(CACHE, out)
    if not os.path.exists(out):
        subprocess.run(["lark-cli","sheets","+csv-get","--spreadsheet-token",TOKEN,
                        "--sheet-id",sheet,"--range",rng,"--as","user"],
                       stdout=open(out,"w",encoding="utf-8"), stderr=subprocess.STDOUT, timeout=90, check=True)
    return out
def parse_col(path):
    """返回 {row: 原始单元格文本}；只消费 [row=N] 后一个分隔空格，禁止 strip。"""
    d = json.load(open(path, encoding="utf-8"))
    rows = {}
    for line in d['data']['annotated_csv'].splitlines():
        m = re.match(r'^(?:\[[^\]]*\])?\[row=(\d+)\](.*)$', line)
        if not m: continue
        r, v = int(m.group(1)), m.group(2)
        if v.startswith(' '): v = v[1:]
        rows[r] = v
    return rows

dv = json.load(open(os.path.join(BASE, 'dv_configs.json'), encoding='utf-8'))
def recon_T(sheet):
    items = [x for x in dv[sheet]['T']['items'] if x not in ('FM-FCA&ACM','FMB-AEB&AES')]
    items += ['FM-FCA','FM-ACM','FMB-EAM']
    return set(items)
adas_M = set(dv['ADAS']['M']['items'] + ['NA','安全状态"断EPS"','安全状态"断开所有握手"'])

plan = []
for name, sid, hi in (('AIParking',CFG['sheets']['AIParking']['id'],CFG['sheets']['AIParking']['last_row']),
                      ('LPNP',CFG['sheets']['LPNP']['id'],CFG['sheets']['LPNP']['last_row']),
                      ('ADAS',CFG['sheets']['ADAS']['id'],CFG['sheets']['ADAS']['last_row'])):
    # 27 列口径下带下拉的列：C/F/I/J/K/M/R/S/Y/Z/AA/AB/AC；T=PIE210 单独走 recon_T
    for col in ['C','F','I','J','K','M','R','S','Y','Z','AA','AB','AC']:
        optset = adas_M if (name == 'ADAS' and col == 'M') else set(dv[name][col]['items'])
        plan.append((name, sid, col, 2, hi, optset, f"au2_{name}_{col}.json"))
    plan.append((name, sid, 'T', 2, hi, recon_T(name), f"full_T_{name}.json"))

total_bad = []
for name, sid, col, lo, hi, optset, fout in plan:
    f = fetch(sid, f"{col}{lo}:{col}{hi}", fout)
    rows = parse_col(f)
    bad = []
    for r in range(lo, hi+1):
        raw = rows.get(r, '')
        if raw == '':
            continue
        # 铁律一：整格命中即视为单个选项；否则按逗号拆，逐片段保留原始字节，不 strip
        parts = [raw] if raw in optset else raw.split(',')
        for part in parts:
            if part != '' and part not in optset:
                bad.append((r, part))
    tag = "OK" if not bad else "INVALID"
    print(f"{name} {col}{lo}:{col}{hi}: {tag} ({len(bad)} bad)")
    for r, p in bad:
        print(f"  row{r}: [{repr(p)}]")
        total_bad.append((name, col, r, p))
print("TOTAL bad:", len(total_bad))
