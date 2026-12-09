"""r34 一次性存档：回读 I/J 两列并与 mapping_final.json 比对。缺中间文件不可跑。"""
import json, re, csv, io, os

BASE = os.path.dirname(os.path.abspath(__file__))

def load_json(name, encoding='utf-8'):
    return json.load(open(os.path.join(BASE, name), encoding=encoding))

def parse(path):
    d = load_json(path)
    txt = d['data']['annotated_csv']
    rows = {}
    for line in txt.splitlines():
        m = re.match(r'^(?:\[[^\]]*\])?\[row=(\d+)\](.*)$', line)
        if not m:
            continue
        r, v = int(m.group(1)), m.group(2)
        if v.startswith(' '):
            v = v[1:]
        # CSV-parse the value (handles quoted commas)
        parsed = next(csv.reader(io.StringIO(v))) if v != '' else []
        rows[r] = parsed
    return rows

poolC = poolD = None
if os.path.exists(os.path.join(BASE, 'val_pool_C.txt')):
    poolC = set(open(os.path.join(BASE, 'val_pool_C.txt'), encoding='utf-8').read().splitlines())
    poolD = set(open(os.path.join(BASE, 'val_pool_D.txt'), encoding='utf-8').read().splitlines())
else:
    dv = load_json('dv_configs.json')
    poolC = set(dv.get('C', [])); poolD = set(dv.get('D', []))
poolC.discard(''); poolD.discard('')
print(f"pool C size {len(poolC)}, pool D size {len(poolD)}")

m = load_json('mapping_final.json')
rI = parse('rb2_I.csv'); rJ = parse('rb2_J.csv')
print(f"readback I rows {len(rI)}, J rows {len(rJ)}")

rows_to_check = sorted(int(k) for k in m)
bad_plan, bad_pool, missing = [], [], []
for rs in rows_to_check:
    key = str(rs)
    planI, planJ = m[key]
    for col, rb, pool in (('I', rI, poolC), ('J', rJ, poolD)):
        plan = planI if col == 'I' else planJ
        got = rb.get(rs)
        if got is None:
            missing.append(f"{col}{rs}")
            continue
        if sorted(got) != sorted(plan):
            bad_plan.append((f"{col}{rs}", plan, got))
        for v in got:
            if v not in pool:
                bad_pool.append((f"{col}{rs}", v))

print("missing:", missing)
print("plan mismatches:", len(bad_plan))
for b in bad_plan[:10]: print("  ", b)
print("pool violations:", len(bad_pool))
for b in bad_pool[:10]: print("  ", b)

# multi-value cells check
multi = [(c, rs) for rs in rows_to_check for c, k in (('I', 0), ('J', 1)) if len(m[str(rs)][k]) > 1]
print("multi-value cells:", len(multi))
for c, rs in multi:
    rb = rI if c == 'I' else rJ
    print(f"  {c}{rs}: {rb.get(rs)}")
