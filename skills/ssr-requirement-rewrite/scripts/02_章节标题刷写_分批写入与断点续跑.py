import json, subprocess, sys, time, os

# 复用前：只改本目录 config.json 一处（workbook_token / target_sheet_id 等轮次参数）
CFG = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "config.json"), encoding="utf-8"))
TOKEN = CFG["workbook_token"]
SHEET = CFG["target_sheet_id"]
START_ROW = 2
BATCH = 20
PROG = "prog_ij_v3.json"

def load_prog():
    try:
        return set(json.load(open(PROG)))
    except Exception:
        return set()

def save_prog(done):
    json.dump(sorted(done), open(PROG, "w"))

def run_batch(col, start, end, rows):
    rng = f"{col}{start}:{col}{end}"
    cells = json.dumps(rows, ensure_ascii=False)
    cmd = ["lark-cli", "sheets", "+cells-set",
           "--spreadsheet-token", TOKEN, "--sheet-id", SHEET,
           "--range", rng, "--cells", cells, "--as", "user"]
    for attempt in range(3):
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=90)
        out = p.stdout + p.stderr
        if p.returncode == 0 and '"ok": true' in out:
            return True, out
        time.sleep(3)
    return False, out

def main():
    ci = json.load(open("cells_I3.json"))
    cj = json.load(open("cells_J3.json"))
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
        ok, out = run_batch(col, s, e, chunk)
        if ok:
            done.add(key)
            save_prog(done)
            print(f"OK  {key}", flush=True)
        else:
            print(f"FAIL {key}: {out[:300]}")
            sys.exit(1)
    print("all done" if len(done) == len(jobs) else f"progress {len(done)}/{len(jobs)}")

if __name__ == "__main__":
    main()
