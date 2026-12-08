import json, re, csv, io, subprocess, os

# 复用前：只改本目录 config.json 一处（workbook_token / sheets 各表 id、last_row）
CFG = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "config.json"), encoding="utf-8"))
TOKEN = CFG["workbook_token"]
def fetch(sheet, rng, out):
    if not os.path.exists(out):
        subprocess.run(["lark-cli","sheets","+csv-get","--spreadsheet-token",TOKEN,
                        "--sheet-id",sheet,"--range",rng,"--as","user"],
                       stdout=open(out,"w"), stderr=subprocess.STDOUT, timeout=90, check=True)
    return out
def parse_col(path):
    d = json.load(open(path))
    rows = {}
    for line in d['data']['annotated_csv'].splitlines():
        m = re.match(r'^(?:\[[^\]]*\])?\[row=(\d+)\](.*)$', line)
        if not m: continue
        r, v = int(m.group(1)), m.group(2)
        if v.startswith(' '): v = v[1:]
        if v == '': rows[r] = []; continue
        field = next(csv.reader(io.StringIO(v)))[0]
        rows[r] = field.split(',') if ',' in field else [field]
    return rows

dv = json.load(open('dv_configs.json'))
def recon_T(sheet):
    items = [x for x in dv[sheet]['T']['items'] if x not in ('FM-FCA&ACM','FMB-AEB&AES')]
    items += ['FM-FCA','FM-ACM','FMB-EAM']
    return set(items)
adas_M = set(dv['ADAS']['M']['items'] + ['NA','安全状态"断EPS"','安全状态"断开所有握手"'])

plan = []
for name, sid, hi in (('AIParking',CFG['sheets']['AIParking']['id'],CFG['sheets']['AIParking']['last_row']),
                      ('LPNP',CFG['sheets']['LPNP']['id'],CFG['sheets']['LPNP']['last_row']),
                      ('ADAS',CFG['sheets']['ADAS']['id'],CFG['sheets']['ADAS']['last_row'])):
    for col in ['C','G','H','K','R','S']:
        plan.append((name, sid, col, 2, hi, set(dv[name][col]['items']), f"au2_{name}_{col}.json"))
    plan.append((name, sid, 'T', 2, hi, recon_T(name), f"full_T_{name}.json"))
plan.append(('ADAS', CFG['sheets']['ADAS']['id'], 'M', 2, CFG['sheets']['ADAS']['last_row'], adas_M, "au2_ADAS_M.json"))

total_bad = []
for name, sid, col, lo, hi, optset, fout in plan:
    f = fetch(sid, f"{col}{lo}:{col}{hi}", fout)
    rows = parse_col(f)
    bad = []
    for r in range(lo, hi+1):
        for part in rows.get(r, []):
            if part != '' and part not in optset:
                bad.append((r, part))
    tag = "OK" if not bad else "INVALID"
    print(f"{name} {col}{lo}:{col}{hi}: {tag} ({len(bad)} bad)")
    for r, p in bad:
        print(f"  row{r}: [{repr(p)}]")
        total_bad.append((name, col, r, p))
print("TOTAL bad:", len(total_bad))
