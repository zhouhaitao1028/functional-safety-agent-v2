import json, subprocess, sys, os
# 复用前：只改本目录 config.json 一处（workbook_token / review_sheet_id）
CFG = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "config.json"), encoding="utf-8"))
TOKEN = CFG['workbook_token']
SHEET = CFG['review_sheet_id']
fill=json.load(open('lwj_fill_r36.json'))

def put(rng,rows):
    cells=json.dumps(rows,ensure_ascii=False)
    cmd=['lark-cli','sheets','+cells-set','--spreadsheet-token',TOKEN,
         '--sheet-id',SHEET,'--range',rng,'--cells',cells,'--as','user']
    out=subprocess.run(cmd,capture_output=True,text=True,timeout=120)
    print('===',rng,'exit',out.returncode)
    print(out.stdout[:300])
    if out.returncode!=0:
        print('STDERR:',out.stderr[:600]); sys.exit(1)

def block(lo,hi):
    return [fill[str(r)] for r in range(lo,hi+1)]

put('E6:L41',block(6,41))
put('E42:L77',block(42,77))
put('E85:L96',block(85,96))
put('J5:K5',[[fill['5'][5],fill['5'][6]]])
