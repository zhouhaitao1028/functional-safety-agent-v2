"""r36 一次性存档：规则一「同对手件配对」警觉。缺 lwj_live_p.json 不可跑。"""
import json, re, os

BASE = os.path.dirname(os.path.abspath(__file__))
L = json.load(open(os.path.join(BASE, 'lwj_live_p.json'), encoding='utf-8'))

# 兼容两种故障类型写法：2026-11-14 快照用「有效性异常故障」，更早/更晚数据可能用「有效性异常」
CANON = {'信号值故障', '有效性异常故障', '有效性异常', '通讯故障'}
def base_of(title,D):
    t=title.strip()
    for suf in ['通讯异常','有效性异常','通讯','有效性']:
        if t.endswith(suf): return t[:-len(suf)]
    if t.endswith('异常'): return t[:-2]
    return t

groups={}
rows={}
for r in sorted(int(k) for k in L):
    v=L.get(str(r))
    if not v or len(v)<5: continue
    B=v[1].strip(); C=v[2].strip(); D=v[3].strip(); E=v[4].strip() if len(v)>4 else ''
    rows[r]={'B':B,'C':C,'D':D,'E':E,'I':v[8].strip() if len(v)>8 else '','H':v[7].strip() if len(v)>7 else ''}
    if D not in CANON: continue
    key=(B,base_of(C,D))
    groups.setdefault(key,[]).append(r)

alerts={}
print('=== D值分布 ===')
from collections import Counter
print(Counter(rows[r]['D'] for r in rows))
print()
for key,rs in groups.items():
    present={rows[r]['D'] for r in rs}
    impl={rows[r]['D'] for r in rs if rows[r]['E'] not in ('','NA')}
    if impl and present-impl:
        missing=sorted(present-impl)
        alerts[key]=(rs,missing,sorted(impl))
print('=== 警觉组（部分实施）===',len(alerts))
for (B,base),(rs,missing,impl) in alerts.items():
    print(f'[{B}] {base}*  已实施:{impl} 缺:{missing}')
    for r in rs:
        print(f'   r{r} {rows[r]["C"][:40]} | D={rows[r]["D"]} | E={rows[r]["E"][:40] or "NA"} | H={rows[r]["H"]}')
json.dump({f'{B}|{base}':{'rows':rs,'missing':missing,'impl':impl} for (B,base),(rs,missing,impl) in alerts.items()},open(os.path.join(BASE,'pair_alerts.json'),'w',encoding='utf-8'),ensure_ascii=False,indent=1)
