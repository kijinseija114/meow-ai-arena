"""Freeze an exact Caldera 1v5 executable, register seed schedules, and run their paired games.

freeze requires the caller's expected binary SHA-256. register reserves the random
seeds only after that binary has been sealed. Nothing is drawn by freeze or audit.
run always uses the sealed executable and the archived official referee/opponent.
"""
import argparse
from collections import Counter
from contextlib import contextmanager
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import sqlite3
import sys
import tempfile

EP = Path(__file__).resolve().parents[2]
ROOT = EP / "challenge-runs/astra-exrl-independent"
SNAP = ROOT / "snapshot-7e524c0f5445"
INDEX_SHA = "d3721dc3a20bebfeeadf0e1067028d5c1dda8572399ce7b09dc9edfd2049995f"
RANDOM_LOW = 1 << 48
RANDOM_HIGH = 1 << 52   # Exact JSON integers in both C++ and JavaScript.
OFFICIAL = list(range(1, 33))
DIGEST = re.compile(r"[0-9a-f]{64}")
LABEL = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,79}")
PREFIX = re.compile(rb'"seed"\s*:\s*([0-9]{15,20})|^SEED\s+([0-9]{15,20})\b|^GAME\s+\d+\s+([0-9]{15,20})\b')

def now():
    return datetime.now(timezone.utc).isoformat()

def sha(path):
    h = hashlib.sha256()
    with path.open("rb") as file:
        for block in iter(lambda: file.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()

def get_json(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))

def exclusive_json(path, obj):
    with path.open("x", encoding="utf8", newline="\n") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2)
        f.write("\n")
        f.flush()
        os.fsync(f.fileno())

def check_sha(path, expected):
    if not DIGEST.fullmatch(expected) or sha(path) != expected:
        raise ValueError(f"SHA-256 mismatch: {path}")
    return expected

def snapshot():
    check_sha(SNAP / "files.json", INDEX_SHA)
    for name, expected in get_json(SNAP / "files.json").items():
        check_sha(SNAP / name, expected)
    return get_json(SNAP / "delivery/official/manifest.json")

def sealed(digest):
    if not DIGEST.fullmatch(digest):
        raise ValueError("Expected the full lowercase binary SHA-256")
    folder = ROOT / "frozen" / digest
    meta = get_json(folder / "freeze.json")
    if meta["binary_sha256"] != digest or meta["snapshot_sha256"] != INDEX_SHA:
        raise ValueError("Invalid frozen candidate metadata")
    check_sha(folder / "astra-exrl.exe", digest)
    for rel, expected in meta["sources"].items():
        check_sha(folder / rel, expected)
    return folder, meta

def freeze(exe, digest, source, source_sha):
    snapshot()
    check_sha(exe, digest)
    if bool(source) != bool(source_sha):
        raise ValueError("--source and --source-sha256 must be supplied together")
    if source:
        check_sha(source, source_sha)
    parent = ROOT / "frozen"
    parent.mkdir(exist_ok=True)
    target = parent / digest
    if target.exists():
        _, meta = sealed(digest)
        if source and meta["sources"].get("source/" + source.name) != source_sha:
            raise ValueError("Previously frozen executable has a different source association")
        return target
    temp = Path(tempfile.mkdtemp(prefix=".seal-", dir=parent))
    try:
        shutil.copyfile(exe, temp / "astra-exrl.exe")
        check_sha(temp / "astra-exrl.exe", digest)
        files = {}
        if source:
            # Source is optional provenance; the authoritative match input is the binary.
            (temp / "source").mkdir()
            rel = "source/" + source.name
            shutil.copyfile(source, temp / rel)
            files[rel] = check_sha(temp / rel, source_sha)
        exclusive_json(temp / "freeze.json", dict(utc=now(), binary_sha256=digest,
                       supplied_executable=str(exe.resolve()), sources=files, snapshot_sha256=INDEX_SHA))
        try:
            temp.rename(target)
        except FileExistsError:
            # Another identical seal completed concurrently.
            sealed(digest)
    finally:
        if temp.exists():
            shutil.rmtree(temp)
    sealed(digest)
    return target

def parse_ranges(obj):
    if isinstance(obj, list):
        for item in obj:
            yield from parse_ranges(item)
        return
    if not isinstance(obj, dict):
        return
    first, pairs = obj.get("first_seed"), obj.get("pairs")
    if isinstance(first, int) and isinstance(pairs, int) and pairs > 0:
        yield first, first + pairs - 1
    for key, val in obj.items():
        name = key.lower()
        if "seed" in name:
            if isinstance(val, int):
                yield val, val
            elif isinstance(val, list) and all(isinstance(x, int) for x in val):
                if "range" in name and len(val) == 2:
                    yield min(val), max(val)
                else:
                    for x in val:
                        yield x, x
        if isinstance(val, (dict, list)):
            yield from parse_ranges(val)

def replay_seed(path):
    with path.open("rb") as f:
        for _ in range(10):
            row = f.readline(16384)
            if not row:
                return None
            if row.startswith(b"SEED "):
                return int(row.split()[1])
    return None

def prior_ranges():
    # Existing low seeds cannot collide with the dedicated high positive range.
    # Collect actual and scheduled high seeds, including schedules of unfinished runs.
    intervals = set()
    roots = [EP, *[p for p in Path(tempfile.gettempdir()).glob("exrl*") if p.is_dir()]]
    skip = {".git", "node_modules", "__pycache__", "site-packages"}
    for root in roots:
        for base, dirs, files in os.walk(root):
            dirs[:] = [d for d in dirs if d not in skip]
            base = Path(base)
            for name in files:
                p = base / name
                ext, lower = p.suffix.lower(), name.lower()
                if ext not in {".json", ".jsonl", ".ndjson", ".txt"}:
                    continue
                if ext == ".json" and (lower in {"manifest.json", "verification.json", "registration.json"}
                        or "seed" in lower or "schedule" in lower):
                    for lo, hi in parse_ranges(get_json(p)):
                        if hi >= RANDOM_LOW and lo < RANDOM_HIGH:
                            intervals.add((lo, hi))
                elif ext in {".jsonl", ".ndjson"} or ext == ".txt" and ("seed" in lower or "schedule" in lower):
                    with p.open("rb") as f:
                        for line in f:
                            for match in PREFIX.finditer(line):
                                value = int(next(x for x in match.groups() if x is not None))
                                if RANDOM_LOW <= value < RANDOM_HIGH:
                                    intervals.add((value, value))
                            if ext == ".txt" and line.strip().isdigit():
                                value = int(line.strip())
                                if RANDOM_LOW <= value < RANDOM_HIGH:
                                    intervals.add((value, value))
                elif ext == ".txt" and ("replay" in str(base).lower() or re.fullmatch(r"g\d+\.txt", lower)):
                    val = replay_seed(p)
                    if val is not None and RANDOM_LOW <= val < RANDOM_HIGH:
                        intervals.add((val, val))
    return intervals

def draw(used, ranges):
    result = []
    while len(result) < 32:
        seed = RANDOM_LOW + secrets.randbelow(RANDOM_HIGH - RANDOM_LOW)
        if seed in used or any(lo <= seed <= hi for lo, hi in ranges):
            continue
        used.add(seed)
        result.append(seed)
    return result

def connect():
    con = sqlite3.connect(ROOT / "seed-registry.sqlite3", timeout=240, isolation_level=None)
    con.execute("PRAGMA journal_mode=WAL")
    con.execute("CREATE TABLE IF NOT EXISTS batches (name TEXT PRIMARY KEY, registration TEXT NOT NULL)")
    con.execute("CREATE TABLE IF NOT EXISTS draws (seed INTEGER PRIMARY KEY, batch TEXT NOT NULL)")
    return con

def register(digest, name, include_official):
    snapshot()
    folder, _ = sealed(digest)
    names = [name, name + "-official"] if include_official else [name]
    if not all(LABEL.fullmatch(n) for n in names):
        raise ValueError("Invalid registration name")
    historical = prior_ranges()
    events = []
    with connect() as con:
        con.execute("BEGIN IMMEDIATE")
        try:
            for batch in names:
                if con.execute("SELECT 1 FROM batches WHERE name=?", (batch,)).fetchone():
                    raise ValueError(f"Batch already registered: {batch}")
            used = {row[0] for row in con.execute("SELECT seed FROM draws")}
            for i, batch in enumerate(names):
                fixed = i == 1
                seeds = OFFICIAL if fixed else draw(used, historical)
                obj = dict(batch=batch, kind="published-official" if fixed else "independent-random",
                       seeds=seeds, games=64, workers=1, first_side=0, second_side=1,
                       solo_seats=[0,5], map="caldera", opponent_copies=5, binary_sha256=digest,
                       freeze_sha256=sha(folder / "freeze.json"), snapshot_sha256=INDEX_SHA, utc=now())
                con.execute("INSERT INTO batches VALUES (?,?)", (batch,json.dumps(obj, separators=(",",":"))))
                if not fixed:
                    con.executemany("INSERT INTO draws VALUES (?,?)", [(seed,batch) for seed in seeds])
                events.append(obj)
            con.commit()
        except BaseException:
            con.rollback()
            raise
    return events

def lookup(batch):
    with connect() as con:
        row = con.execute("SELECT registration FROM batches WHERE name=?", (batch,)).fetchone()
    if not row:
        raise ValueError(f"Unknown registered batch: {batch}")
    return json.loads(row[0])

@contextmanager
def match_lock(path):
    # OS releases this lock even if a run is interrupted.
    import msvcrt
    with path.open("a+b") as f:
        if f.seek(0, 2) == 0:
            f.write(b"0")
            f.flush()
        f.seek(0)
        msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        try:
            yield
        finally:
            f.seek(0)
            msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)

def finished_rows(folder, seeds, solo, enemy):
    rows = {}
    for attempt in sorted(folder.glob("attempt-*")):
        journal = attempt / "games.jsonl"
        if not journal.is_file():
            continue
        with journal.open("rb") as f:
            for line in f:
                if not line.endswith(b"\n"):  # Incomplete trailing write from a killed process.
                    continue
                row = json.loads(line)
                gid = row["id"]
                if gid in rows or not 0 <= gid < len(seeds)*2 or row["seed"] != seeds[gid//2]:
                    raise ValueError(f"Wrong or duplicate game record: {attempt}, id={gid}")
                for seat in row["players"]:
                    binary = solo if seat["seat"] == (gid%2)*5 else enemy
                    if Path(seat["path"]).resolve() != binary.resolve():
                        raise ValueError(f"Wrong executable for game {gid} seat {seat['seat']}")
                rows[gid] = row
    return rows

def publish(path, data):
    if path.exists():
        if path.read_bytes() != data:
            raise ValueError(f"Existing result differs: {path}")
        return
    fd, name = tempfile.mkstemp(dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.rename(name, path)
    finally:
        if os.path.exists(name):
            os.unlink(name)

def run(digest, batch):
    original = snapshot()
    sealed_dir, _ = sealed(digest)
    reg = lookup(batch)
    if (reg["binary_sha256"] != digest or reg["snapshot_sha256"] != INDEX_SHA
            or reg["freeze_sha256"] != sha(sealed_dir / "freeze.json")):
        raise ValueError("The declared executable does not match the registered batch")
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(SNAP / "environment/custombots"))
    import bench_exrl as bench
    # The archived player previously supported environment ablations. Every match
    # uses the shipped default settings, including resumed attempts.
    for key in list(os.environ):
        if key.upper().startswith("EXRL_"):
            del os.environ[key]
    folder = ROOT / "runs" / batch
    folder.mkdir(parents=True, exist_ok=True)
    with match_lock(folder / "run.lock"):
        receipt = json.dumps(reg, indent=2, ensure_ascii=False).encode() + b"\n"
        publish(folder/"registration.json", receipt)
        solo = sealed_dir/"astra-exrl.exe"
        enemy = SNAP/"environment/bin/astra.exe"
        host = SNAP/"environment/bin/arena.exe"
        seeds = reg["seeds"]
        rows = finished_rows(folder,seeds,solo,enemy)
        if len(rows) < 2*len(seeds):
            attempt = folder/f"attempt-{len(list(folder.glob('attempt-*')))+1:03}"
            attempt.mkdir()
            options = [s.split(maxsplit=3)[3] for s in bench.challenge.stage_schedule(5)[:2]]
            lines = [f"GAME {i} {seeds[i//2]} {options[i%2]}" for i in range(2*len(seeds)) if i not in rows]
            bench.run_arena(host,solo,enemy,lines,1,attempt,False)
            rows = finished_rows(folder,seeds,solo,enemy)
        if sorted(rows) != list(range(64)):
            raise ValueError("Incomplete paired schedule")
        total = Counter()
        for i, seed in enumerate(seeds):
            # The archived validator checks symmetric player identities, map,
            # seats, winner, digest and faults; translate only the two local IDs.
            pair = [dict(rows[i*2+side], id=side) for side in (0,1)]
            result = bench.score(pair,seed,1,"arena")
            total.update({k:v for k,v in result.items() if k != "win_rate"})
        snapshot()
        sealed(digest)
        data = b"".join(json.dumps(rows[i], ensure_ascii=False, separators=(",",":")).encode()+b"\n" for i in range(64))
        publish(folder/"games.jsonl", data)
        summary = dict(games=64,**total,win_rate=total["wins"]/64,binary_sha256=digest,
                       opponent_sha256=original["opponent_binary_sha256"],referee_sha256=original["runner_binary_sha256"],
                       registration_sha256=sha(folder/"registration.json"),games_sha256=sha(folder/"games.jsonl"))
        publish(folder/"summary.json",json.dumps(summary,indent=2).encode()+b"\n")
        return summary

def main():
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest="action", required=True)
    sub.add_parser("audit", help="verify every archived file without running or drawing")
    f = sub.add_parser("freeze", help="seal an existing executable before drawing seeds")
    f.add_argument("exe", type=Path)
    f.add_argument("--sha256", required=True)
    f.add_argument("--source", type=Path)
    f.add_argument("--source-sha256")
    r = sub.add_parser("register", help="reserve a disjoint 32-seed random batch for the exact binary")
    r.add_argument("sha256")
    r.add_argument("batch")
    r.add_argument("--also-official", action="store_true", help="also reserve the published 1..32 schedule under BATCH-official")
    x = sub.add_parser("run", help="run/resume one pre-registered batch")
    x.add_argument("sha256")
    x.add_argument("batch")
    x = sub.add_parser("show", help="read an existing seed registration without running")
    x.add_argument("batch")
    a = p.parse_args()
    if a.action == "audit":
        snapshot()
        result = {"snapshot":str(SNAP), "manifest_sha256":INDEX_SHA}
    elif a.action == "freeze":
        result = str(freeze(a.exe,a.sha256,a.source,a.source_sha256))
    elif a.action == "register":
        result = register(a.sha256,a.batch,a.also_official)
    elif a.action == "run":
        result = run(a.sha256,a.batch)
    else:
        result = lookup(a.batch)
    print(json.dumps(result, ensure_ascii=False, indent=2))

if __name__ == "__main__":
    main()

