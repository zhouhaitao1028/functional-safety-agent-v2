import json, subprocess, io, csv, re, os

# 复用前：只改本目录 config.json 一处（workbook_token / workbook_main_token / sheets 各表 id）
CFG = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "config.json"), encoding="utf-8"))
WORK = CFG['workbook_token']; MAIN = CFG['workbook_main_token']
def fetch(token, sheet, rng):
    r = subprocess.run(['lark-cli','sheets','+csv-get','--spreadsheet-token',token,
                        '--sheet-id',sheet,'--range',rng,'--format','json'],
                       capture_output=True, text=True, timeout=60)
    d = json.loads(r.stdout)
    if not d.get('ok'):
        raise RuntimeError(f"{sheet} {rng}: {d['error']['message'][:100]}")
    out={}
    for line in d['data']['annotated_csv'].split('\n'):
        if not line.strip(): continue
        m=re.match(r'^\[row=(\d+)\](.*)$', line)
        if not m: continue
        rest=m.group(2).lstrip()
        if not rest: out[int(m.group(1))]=''; continue
        try: vals=next(csv.reader(io.StringIO(rest)))
        except StopIteration: vals=[rest]
        out[int(m.group(1))]=vals[0] if vals else ''
    return out

JOBS=[(CFG['sheets']['AIPilot']['id'],2,88,['A','G','H','T','AP']),
      (CFG['sheets']['ADAS']['id'],2,53,['A','M','T','AU']),
      (CFG['sheets']['AIParking']['id'],2,186,['A','T','AT']),
      (CFG['sheets']['LPNP']['id'],2,37,['A','T','AT'])]
report={}
for sheet,r1,r2,cols in JOBS:
    for c in cols:
        rng=f"{c}{r1}:{c}{r2}"
        w=fetch(WORK,sheet,rng); m=fetch(MAIN,sheet,rng)
        diff=[(r, m.get(r,''), w.get(r,'')) for r in range(r1,r2+1) if w.get(r,'')!=m.get(r,'')]
        report[f"{sheet}:{c}"]={'total':r2-r1+1,'diff':diff}
        print(f"{sheet}:{c} 行数={r2-r1+1} 差异={len(diff)}")
        for r,mv,wv in diff[:60]:
            print(f"  row{r}: 主[{mv}] → 工[{wv}]")
json.dump(report, open('diff_report.json','w',encoding='utf-8'), ensure_ascii=False, indent=1)
print("saved diff_report.json")
