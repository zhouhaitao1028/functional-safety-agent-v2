"""r34 一次性存档：生成章节/标题映射计划（旧 30 列版 I/J 列）。缺中间文件不可跑。"""
import json, os

BASE = os.path.dirname(os.path.abspath(__file__))

snap = json.load(open(os.path.join(BASE, 'pilot_r34_snap.json'), encoding='utf-8'))
old  = json.load(open(os.path.join(BASE, 'pilot_after_user_edit.json'), encoding='utf-8'))   # keyed by row(str), has 'id','I','J'
pool = json.load(open(os.path.join(BASE, 'pool_r34_parsed.json'), encoding='utf-8'))

poolC = {t for _, t in pool['C']}
poolD = {t for _, t in pool['D']}

# re-key old by SSR ID
old_by_id = {v['id']: (v['I'], v['J']) for v in old.values()}

# overrides keyed by NEW row number (str)
OVR = {
    '4':  ('驱动系统IMCU故障', '实际挡位接口通讯异常'),
    '5':  ('驱动系统IMCU故障', '实际挡位接口有效性异常'),
    '10': ('制动系统IBS故障', '制动踏板踩下接口通讯异常'),
    '11': ('制动系统IBS故障', '制动踏板踩下接口有效性异常'),
    '16': ('SafetyODD牵引力系统TCS', 'TCS状态接口异常'),
    '17': ('SafetyODD牵引力系统TCS', 'TCS激活'),
    '19': ('SafetyODD防抱死系统ABS', 'ABS状态接口异常'),
    '20': ('SafetyODD防抱死系统ABS', 'ABS激活'),
    '38': ('后转系统RWS故障', 'RWS反馈接口通讯异常,RWS转角通讯异常'),
    '46': ('稳定性系统VSE故障', 'VSE状态接口异常'),
    '47': ('SafetyODD稳定性系统VSE', 'VSE激活'),
    '54': ('仪表系统故障', '仪表状态接口异常'),
    '55': ('仪表系统故障', '仪表状态接口通讯异常'),
    '90': ('前照灯系统故障', '前照灯状态接口通讯异常'),
    '91': ('制动灯系统故障', '制动灯状态接口通讯异常'),
    '92': ('后视镜系统故障', '后视镜状态接口异常'),
    '93': ('SafetyODD后视镜系统', '后视镜处于折叠状态'),
}

plan = {}       # row -> (id, I, J, source)
audit_err = []

def audit_val(v, poolset, tag):
    if v == '':
        audit_err.append(f'{tag}: EMPTY value')
        return
    for part in v.split(','):
        if part not in poolset:
            audit_err.append(f'{tag}: [{part}] not in pool')

for row, rec in snap.items():
    rid = rec['id']
    if row in OVR:
        I, J = OVR[row]
        src = 'override'
    elif rid in old_by_id:
        I, J = old_by_id[rid]
        src = 'carry'
    else:
        I, J, src = '', '', 'MISSING'
        audit_err.append(f'row{row} {rid}: no source for I/J')
    plan[row] = {'id': rid, 'I': I, 'J': J, 'src': src}
    audit_val(I, poolC, f'row{row} {rid} I')
    audit_val(J, poolD, f'row{row} {rid} J')

print('rows planned:', len(plan))
print('override rows:', sorted(int(r) for r in OVR))
carry = [r for r,p in plan.items() if p['src']=='carry']
print('carry rows:', len(carry))
missing = [r for r,p in plan.items() if p['src']=='MISSING']
print('missing:', missing, [plan[r]['id'] for r in missing] if missing else '')

print('--- audit errors:', len(audit_err))
for e in audit_err: print(' !!', e)

json.dump(plan, open(os.path.join(BASE, 'ij_plan_r34.json'), 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
print('saved ij_plan_r34.json')
