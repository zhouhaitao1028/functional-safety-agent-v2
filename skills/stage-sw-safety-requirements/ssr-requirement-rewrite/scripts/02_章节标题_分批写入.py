"""27 列正式表口径在线存档：按批次写入 I/J 两列并断点续跑。

2026-12-09 修正：冲突 900015205 不再原样重试，改为保存进度后停止；成败以 data.result 判定。
"""
import json, subprocess, sys, time, os

BASE = os.path.dirname(os.path.abspath(__file__))
# 复用前：只改本目录 config.json 一处（workbook_token / target_sheet_id 等轮次参数）
CFG = json.load(open(os.path.join(BASE, "config.json"), encoding="utf-8"))
TOKEN = CFG["workbook_token"]
SHEET = CFG["target_sheet_id"]
START_ROW = 2
BATCH = 20
PROG = os.path.join(BASE, "prog_ij_v3.json")


def load_prog():
    try:
        return set(json.load(open(PROG, encoding="utf-8")))
    except Exception:
        return set()


def save_prog(done):
    json.dump(sorted(done), open(PROG, "w", encoding="utf-8"))


def classify(out):
    """返回 ok / conflict / fail。写入成败以 data.result 为准，不只看顶层 ok。"""
    try:
        d = json.loads(out)
    except Exception:
        return "fail"
    if not d.get("ok"):
        code = str((d.get("error") or {}).get("code", ""))
        msg = str(d.get("message", "")) + str((d.get("error") or {}).get("message", ""))
        if code == "900015205" or "900015205" in msg or "concurrent" in msg.lower():
            return "conflict"
        return "fail"
    result = ((d.get("data") or {}).get("result"))
    if result == "partial_success":
        return "fail"
    return "ok"


def run_batch(col, start, end, rows):
    rng = f"{col}{start}:{col}{end}"
    cells = json.dumps(rows, ensure_ascii=False)
    cmd = ["lark-cli", "sheets", "+cells-set",
           "--spreadsheet-token", TOKEN, "--sheet-id", SHEET,
           "--range", rng, "--cells", cells, "--as", "user"]
    out = ""
    for attempt in range(2):
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=90)
        out = p.stdout + p.stderr
        status = classify(out)
        if status != "fail":
            return status, out
        # 非并发冲突才允许重试一次；并发冲突必须重读实时值，不能原样重放
        time.sleep(3)
    return "fail", out


def main():
    ci = json.load(open(os.path.join(BASE, "cells_I3.json"), encoding="utf-8"))
    cj = json.load(open(os.path.join(BASE, "cells_J3.json"), encoding="utf-8"))
    done = load_prog()
    jobs = []
    for col, data in (("I", ci), ("J", cj)):
        i = 0
        while i < len(data):
            chunk = data[i:i+BATCH]
            key = f"{col}{START_ROW+i}:{START_ROW+i+len(chunk)-1}"
            jobs.append((key, col, START_ROW+i, START_ROW+i+len(chunk)-1, chunk))
            i += BATCH
    todo = [j for j in jobs if j[0] not in done]
    print(f"total jobs {len(jobs)}, done {len(jobs)-len(todo)}, todo {len(todo)}", flush=True)
    t0 = time.time()
    for key, col, s, e, chunk in todo:
        if time.time() - t0 > 420:
            print("time budget reached, saving progress")
            break
        status, out = run_batch(col, s, e, chunk)
        if status == "ok":
            done.add(key)
            save_prog(done)
            print(f"OK  {key}", flush=True)
        elif status == "conflict":
            save_prog(done)
            print(f"CONFLICT {key}: 他人正在编辑，已保存进度，请重读实时值后重跑", flush=True)
            print(out[:300])
            sys.exit(2)
        else:
            print(f"FAIL {key}: {out[:300]}")
            sys.exit(1)
    print("all done" if len(done) == len(jobs) else f"progress {len(done)}/{len(jobs)}")


if __name__ == "__main__":
    main()
