"""r36 一次性存档：构建 LWJ 评审表规则一/二写回载荷。缺中间文件不可跑。"""
import json, csv, io, re, os

BASE = os.path.dirname(os.path.abspath(__file__))
load = lambda name: json.load(open(os.path.join(BASE, name), encoding='utf-8'))

lwj=load('lwj_parsed_r36.json')   # row->[A..L]
snap=load('pilot_r34_snap.json')
plan=load('ij_plan_r34.json')

# --- SSR records (non-Discarded only for implementation) ---
recs=[]
for r,p in plan.items():
    rec=snap[r]
    recs.append({'row':int(r),'id':rec['id'],'C':rec['C'],'M':rec['M'],
                 'I':p['I'],'J':p['J'],'Iparts':[x.strip() for x in p['I'].split(',')],
                 'Jparts':[x.strip() for x in p['J'].split(',')]})
active=[x for x in recs if x['C']!='Discarded']

# title -> impl SSRs ; chapter -> SSRs
tmap={}
for x in active:
    for t in x['Jparts']:
        tmap.setdefault(t,[]).append(x)
cmap={}
for x in active:
    for c in x['Iparts']:
        cmap.setdefault(c,[]).append(x)

IN_SCOPE=[r for r in range(2,129) if not (78<=r<=84 or 97<=r<=128)]
fill={}
warnings=[]
for r in IN_SCOPE:
    row=lwj.get(str(r))
    if not row or len(row)<3:
        warnings.append(f'row{r}: no LWJ row'); continue
    A=(row[0] if len(row)>0 else '').strip()
    B=(row[1] if len(row)>1 else '').strip()
    title=(row[2] if len(row)>2 else '').strip()
    D=(row[3] if len(row)>3 else '').strip()
    existing=[ (row[i].strip() if len(row)>i else '') for i in range(4,12) ]  # E..L
    impl=tmap.get(title,[])
    ch=cmap.get(B,[])
    if impl:
        E=','.join(x['id'] for x in impl)
        Ms=[x['M'] for x in impl]
        uniq=sorted(set(Ms))
        F=uniq[0] if len(uniq)==1 else '、'.join(uniq)
        G='SafetyODD监控有' if r>=85 else (f'{D}有' if D else '监控有')
        H='OK'; I=''
    else:
        E=F='NA'
        G='NA'; H='TBD'
        suffix='类故障' if r<85 else ''
        I=f'人工审核AIPilot功能是否要监控“{title}”{suffix}'
    # rule 2: chapter-level
    if not impl:
        J2=K=L='NA'
    elif not ch:
        J2=K=L='NA'
    else:
        chMs=[x['M'] for x in ch]
        uniq=sorted(set(chMs))
        if len(ch)==1:
            J2='SS一致'; K='OK'
            L=f'标题为{title}，仅一条SSR: {ch[0]["id"]} {ch[0]["M"]}'
        elif len(uniq)==1:
            J2='SS一致'; K='OK'
            L=f'标题为{title}，{len(ch)}条SSR安全状态一致'
        else:
            J2='SS不一致'; K='NG'
            seen=[]
            for x in ch:
                if x['id'] not in [s[0] for s in seen]:
                    seen.append((x['id'],x['M']))
            L=f'标题为{title}，' + '; '.join(f'{i}={m}' for i,m in seen)
    newvals=[E,F,G,H,I,J2,K,L]
    # preserve user-written cells (rows 2-5 and any pre-filled)
    final=[]
    for i,(nv,ev) in enumerate(zip(newvals,existing)):
        final.append(ev if ev else nv)
    fill[r]=final
    if any(existing):
        print(f'row{r}: preserved user cells: {[i for i,e in enumerate(existing) if e]}')

json.dump({str(k):v for k,v in fill.items()},open(os.path.join(BASE,'lwj_fill_r36.json'),'w',encoding='utf-8'),ensure_ascii=False,indent=1)
print('---')
print('rows:',len(fill))
na=[r for r,v in fill.items() if v[0]=='NA']
print('NA count:',len(na),na)
ng=[r for r,v in fill.items() if v[6]=='NG']
print('NG rows:',ng)
for r in ng:
    print(' NG',r,lwj[str(r)][2],'->',fill[r][7][:180])
