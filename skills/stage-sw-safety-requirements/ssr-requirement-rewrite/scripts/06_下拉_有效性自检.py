#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""下拉数据有效性自检（27 列正式表口径）：数据格值 ∈ 标签池选项集？

2026-12-09 修正：去掉 strip，改为字节级逐片段匹配；池区间按实测项数修正
（D2:D128、G2:G26、J2:J13、L2:L9、M2:M11、N2:N5）。
"""
import csv, io, json, re, os

BASE = os.path.dirname(os.path.abspath(__file__))

# 复用前：只改本目录 config.json 一处（sheets 各表 id 用于标签与中间文件名）
CFG = json.load(open(os.path.join(BASE, 'config.json'), encoding='utf-8'))

def LBL(name):
    return f"{name}({CFG['sheets'][name]['id']})"

SID = lambda name: CFG['sheets'][name]['id']

def read_pool(fname):
    """池文件每行 '[row=N] 选项'，返回选项集合（保序列表+集合）。

    铁律一：只消费 [row=N] 后的一个分隔空格，禁止 strip，保留尾随空格。
    """
    opts, seen = [], set()
    path = os.path.join(BASE, fname)
    if not os.path.exists(path):
        raise SystemExit(f"缺少池文件 {fname}：请先从当前工作簿重新导出池现态，不要沿用旧项数。")
    with open(path, encoding='utf-8') as f:
        for line in f:
            line = line.rstrip('\r\n')
            m = re.match(r'^\[row=\d+\]\s?(.*)$', line)
            v = m.group(1) if m else line
            if v and v not in seen:
                seen.add(v); opts.append(v)
    return opts

def read_col(fname, pool_ref):
    """数据列文件每行 '[row=N] <csv>'；返回 [(row, [values...])]。

    铁律一：整字段先按完整选项匹配；否则按英文逗号拆，逐片段保留原始字节，不 strip。
    """
    rows = []
    with open(os.path.join(BASE, fname), encoding='utf-8') as f:
        for idx, line in enumerate(f):
            line = line.rstrip('\r\n')
            if not line.strip():
                continue
            m = re.match(r'^(?:\[[^\]]*\])?\[row=(\d+)\]\s?(.*)$', line)
            row = int(m.group(1)) if m else idx + 2
            rest = m.group(2) if m else line
            if rest == '':
                rows.append((row, []))
                continue
            fields = next(csv.reader(io.StringIO(rest)))
            vals = []
            for fld in fields:
                if fld == '':
                    continue
                if fld in pool_ref:          # 整个字段即一个合法选项（含逗号的选项也能命中）
                    vals.append(fld)
                else:                        # 多选：按英文逗号拆，逐片段保留原始字节
                    for part in fld.split(','):
                        if part != '':
                            vals.append(part)
            rows.append((row, vals))
    return rows

# AIPilot 下拉列（27 列正式表）-> 池文件 / 池名
AICOL = {
    'C':  ('val_pool_A2_A6.txt',   '需求状态 A2:A6',        False),
    'F':  ('val_pool_B2_B3.txt',   '需求分类 B2:B3',        False),
    'I':  ('val_pool_C2_C47.txt',  '章节-新 C2:C47',        True),
    'J':  ('val_pool_D2_D128.txt', '标题-新 D2:D128',       True),
    'K':  ('val_pool_E2_E4.txt',   '严重度 E2:E4',          False),
    'M':  ('val_pool_G2_G26.txt',  '行车安全状态 G2:G26',   True),
    'R':  ('val_pool_H2_H10.txt',  'PIE060 H2:H10',         True),
    'S':  ('val_pool_I2_I10.txt',  'PIE070 I2:I10',         True),
    'T':  ('val_pool_J2_J13.txt',  'PIE210 J2:J13',         True),
    'Y':  ('val_pool_K2_K8.txt',   'ASIL K2:K8',            False),
    'Z':  ('val_pool_L2_L9.txt',   'FHTI L2:L9',            False),
    'AA': ('val_pool_M2_M11.txt',  'FDTI M2:M11',           False),
    'AB': ('val_pool_N2_N5.txt',   'FRTI N2:N5',            False),
    'AC': ('val_pool_O2_O2.txt',   'FCTI O2:O2',            False),
}

report = {'invalid': [], 'summary': []}
poolJ = set(read_pool('val_pool_J2_J13.txt'))

# 1) AIPilot 14 个下拉列
for col, (pf, pname, multi) in AICOL.items():
    pool = set(read_pool(pf))
    data = read_col(f'val_col_{col}.csv', pool)
    checked = 0; bad = 0
    for row, vals in data:
        if not vals:
            continue
        checked += len(vals)
        for v in vals:
            if v not in pool:
                bad += 1
                report['invalid'].append({
                    'sheet': LBL('AIPilot'), 'col': col, 'row': row,
                    'pool': pname, 'value': v})
    report['summary'].append(f"{LBL('AIPilot')} 列{col:<2} -> {pname:<22} 值{checked:>4} 个, 无效 {bad}")

# 2) 其余三表 T 列 + 镜像列：与 PIE210 池比对（镜像列为文本列，属一致性核对）
OTHER = [
    (LBL('AIParking'), f'val_{SID("AIParking")}_T.csv',  'T'),
    (LBL('AIParking'), f'val_{SID("AIParking")}_AT.csv', 'AT(镜像)'),
    (LBL('LPNP'),      f'val_{SID("LPNP")}_T.csv',  'T'),
    (LBL('LPNP'),      f'val_{SID("LPNP")}_AT.csv', 'AT(镜像)'),
    (LBL('ADAS'),      f'val_{SID("ADAS")}_T.csv',  'T'),
    (LBL('ADAS'),      f'val_{SID("ADAS")}_AU.csv', 'AU(镜像)'),
]
for name, fn, col in OTHER:
    data = read_col(fn, poolJ)
    checked = 0; bad = 0
    for row, vals in data:
        if not vals:
            continue
        checked += len(vals)
        for v in vals:
            if v not in poolJ:
                bad += 1
                report['invalid'].append({
                    'sheet': name, 'col': col, 'row': row,
                    'pool': 'PIE210 J2:J13', 'value': v})
    report['summary'].append(f"{name:<20} 列{col:<8} 值{checked:>4} 个, 无效 {bad}")

print('\n'.join(report['summary']))
print()
if report['invalid']:
    print(f"!!! 共 {len(report['invalid'])} 个无效值:")
    for it in report['invalid']:
        print(f"  [{it['sheet']}] {it['col']}{it['row']} = {it['value']!r} 不在 {it['pool']}")
else:
    print('OK: 所有数据格值均在对应标签池选项内，无无效下拉数据。')

with open(os.path.join(BASE, 'val_report.json'), 'w', encoding='utf-8') as f:
    json.dump(report, f, ensure_ascii=False, indent=1)
