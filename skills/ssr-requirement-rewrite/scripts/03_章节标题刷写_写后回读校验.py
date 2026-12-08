import json, re, csv, io

def parse(path):
    d = json.load(open(path))
    txt = d['data']['annotated_csv']
    rows = {}
    for line in txt.splitlines():
        m = re.match(r'^(?:\[[^\]]*\])?\[row=(\d+)\](.*)$', line)
        if not m:
            continue
        r, v = int(m.group(1)), m.group(2)
        # CSV-parse the value (handles quoted commas)
        parsed = next(csv.reader(io.StringIO(v)))
        rows[r] = parsed
    return rows

poolC = set(open('val_pool_C.txt').read().splitlines()) if __import__('os').path.exists('val_pool_C.txt') else None
# fallback: load pool lists from dv_configs.json if present
if poolC is None:
    dv = json.load(open('dv_configs.json'))
    poolC = set(dv.get('C', [])); poolD = set(dv.get('D', []))
else:
    poolD = set(open('val_pool_D.txt').read().splitlines())
poolC.discard(''); poolD.discard('')
print(f"pool C size {len(poolC)}, pool D size {len(poolD)}")

m = json.load(open('mapping_final.json'))
rI = parse('rb2_I.csv'); rJ = parse('rb2_J.csv')
print(f"readback I rows {len(rI)}, J rows {len(rJ)}")

bad_plan, bad_pool, missing = [], [], []
for rs in range(2, 89):
    key = str(rs)
    assert key in m, f"no plan for row {rs}"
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
multi = [(c, rs) for rs in range(2,89) for c, k in (('I',0),('J',1)) if len(m[str(rs)][k]) > 1]
print("multi-value cells:", len(multi))
for c, rs in multi:
    rb = rI if c=='I' else rJ
    print(f"  {c}{rs}: {rb.get(rs)}")
