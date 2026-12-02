"""Caldera clone 1v5: fast dev pairs (never seeds 1..32), frozen official arena final."""
import argparse
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import clone_challenge as challenge
from bench import native

STOCK = challenge.HERE / "bots" / "gpt-6.2-astra" / "player.cpp"
OFFICIAL_PAIRS = challenge.GAMES // 2
DEV_FIRST = 700001


def options(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("source", type=Path, nargs="?", default=HERE / "astra-exrl.cpp")
    p.add_argument("--mode", choices=("dev", "official"), default="dev")
    p.add_argument("--backend", choices=("inline", "arena"), help="dev default: inline for source, arena for exe; official: arena only")
    p.add_argument("--pairs", type=int, help="dev seed count (default 2); both solo sides per seed")
    p.add_argument("--first-seed", type=int, help=f"dev only (default {DEV_FIRST}; 1..32 are reserved)")
    p.add_argument("--workers", type=int, default=4, help="parallel games, 1..8 (default 4)")
    p.add_argument("--out", type=Path, help="new result folder (default: a unique temporary folder)")
    p.add_argument("--replays", action="store_true", help="write trajectories on dev seeds only")
    p.add_argument("--print-freeze", action="store_true", help="print full source/dependency hashes and exit WITHOUT playing")
    p.add_argument("--final-sha256", help="official only: frozen submission_sha256 from --print-freeze, including headers")
    a = p.parse_args(argv)
    a.source = a.source.resolve()
    exe = a.source.suffix.lower() == ".exe"
    if a.mode == "official":
        if a.backend == "inline" or a.pairs is not None or a.first_seed is not None or a.replays or exe or a.print_freeze:
            p.error("official is source + arena only; no seed/pair overrides, replays, or --print-freeze")
        if not re.fullmatch(r"[0-9a-fA-F]{64}", a.final_sha256 or ""):
            p.error("official requires --final-sha256 <frozen submission_sha256>; obtain it first with --print-freeze")
        a.first_seed, a.pairs, a.backend = challenge.SEED_BASE, OFFICIAL_PAIRS, "arena"
    else:
        if a.final_sha256:
            p.error("--final-sha256 is only accepted for an official run")
        a.backend = a.backend or ("arena" if exe else "inline")
        if a.backend == "inline" and exe:
            p.error("inline requires C++ bot source (DART_MAIN); use --backend arena for an executable")
        a.first_seed = DEV_FIRST if a.first_seed is None else a.first_seed
        a.pairs = 2 if a.pairs is None else a.pairs
        if not (1 <= a.pairs <= 100000 and a.first_seed >= challenge.SEED_BASE + OFFICIAL_PAIRS and a.first_seed + a.pairs <= 1 << 64):
            p.error("dev requires 1..100000 pairs, seeds above 32, and no uint64 overflow")
    if not 1 <= a.workers <= 8:
        p.error("workers must be 1..8 (arena's pool limit)")
    return a


def schedule(mode, first, pairs):
    official = challenge.stage_schedule(5)
    if mode == "official":
        if (first, pairs) != (challenge.SEED_BASE, OFFICIAL_PAIRS):
            raise ValueError("Official schedule is immutable")
        return official
    if first < challenge.SEED_BASE + OFFICIAL_PAIRS or pairs < 1 or first + pairs > 1 << 64:
        raise ValueError("Development may not schedule reserved/invalid seeds")
    options = [line.split(maxsplit=3)[3] for line in official[:2]]
    return [f"GAME {gid} {first + gid // 2} {options[gid % 2]}" for gid in range(2*pairs)]


def run_arena(arena, solo, opponent, lines, workers, folder, replays):
    cmd = [arena, "batch", "--sandbox", "none", "--workers", str(workers)]
    if replays:
        replay_dir = folder / "replays"
        replay_dir.mkdir()
        cmd.extend(["--replay-dir", replay_dir])
    batch = [f"BOT 0 astra-exrl {solo}", f"BOT 1 astra {opponent}", *lines]
    with (folder / "games.jsonl").open("xb") as out:
        subprocess.run(cmd, input=("\n".join(batch) + "\n").encode(), stdout=out, check=True)


def run_inline(host, solo, opponent, first, pairs, workers, folder, replays):
    # Copy bytes, NOT hardlinks or symlinks: every seat gets its own globals, inline statics
    # and thread-local current_info, even when all six bots use identical source.
    if first < challenge.SEED_BASE + OFFICIAL_PAIRS:
        raise ValueError("No official seeds in the development backend")
    replay_dir = folder / "replays" if replays else None
    if replay_dir:
        replay_dir.mkdir()
    with tempfile.TemporaryDirectory(prefix="exrl-seats-") as tmp:
        images = Path(tmp).resolve()
        shutil.copyfile(solo, images / "solo.dll")
        for i in range(5):
            shutil.copyfile(opponent, images / f"clone{i}.dll")

        def play(gid):
            cmd = [host, str(gid), str(first + gid // 2), challenge.MAP, images]
            if replay_dir:
                cmd.append(replay_dir / f"g{gid}.txt")
            # A crashed/abusive bot aborts the batch; never score it as a normal result.
            proc = subprocess.run(cmd, capture_output=True, timeout=300)
            if proc.returncode:
                raise RuntimeError(f"inline game {gid} failed ({proc.returncode}): {proc.stderr[-1500:].decode('utf-8', 'replace')}")
            record = json.loads(proc.stdout)
            if record.get("id") != gid:
                raise ValueError(f"Wrong game ID from inline game {gid}")
            return record

        with ThreadPoolExecutor(max_workers=workers) as pool, (folder / "games.jsonl").open("x", encoding="utf-8") as out:
            pending = [pool.submit(play, i) for i in range(2*pairs)]
            try:
                for done in as_completed(pending):
                    out.write(json.dumps(done.result(), separators=(",", ":")) + "\n")
                    out.flush()
            except BaseException:
                for task in pending:
                    task.cancel()
                raise


def score(games, first, pairs, backend):
    if sorted(g["id"] for g in games) != list(range(2*pairs)):
        raise ValueError("Missing or duplicate game ID")
    counts = Counter()
    for g in games:
        side = g["id"] % 2
        if (g["seed"] != first + g["id"] // 2 or g["n"] != 6 or g["map"] != challenge.MAP.stem or
                g["mode"] != 3 or g["formation_errors"] != ["", ""] or g["winner"] not in (-1, 0, 1)
                or g["steps"] < 1 or not re.fullmatch("[0-9a-f]{16}", g["digest"])):
            raise ValueError(f"Invalid result/setup for game {g['id']}")
        players = sorted(g["players"], key=lambda p: p["seat"])
        if [p["seat"] for p in players] != list(range(6)):
            raise ValueError(f"Invalid seats in game {g['id']}")
        for p in players:
            solo = p["seat"] == side * 5
            if (p["name"] != ("astra-exrl" if solo else "astra") or p["team"] != (side if solo else 1-side)
                    or p["status"] == "start_fail" or (p["status"] == "in_process_unchecked") != (backend == "inline")):
                raise ValueError(f"Invalid player in game {g['id']} seat {p['seat']}")
            tag = "solo_" if solo else "clone_"
            counts[tag + "faults"] += p["faults_total"]
            counts[tag + "invalid"] += p["invalid"]
            if backend == "arena":
                counts[tag + "timeouts"] += p["timeouts"]
        outcome = "wins" if g["winner"] == side else "draws" if g["winner"] == -1 else "losses"
        counts[outcome] += 1
        counts[("left_" if side == 0 else "right_") + outcome] += 1
    keys = [prefix + k for prefix in ("", "left_", "right_") for k in ("wins", "draws", "losses")]
    keys += [prefix+k for prefix in ("solo_", "clone_") for k in ("faults", "invalid", "timeouts")]
    result = {k: (None if backend == "inline" and k.endswith("timeouts") else counts[k]) for k in keys}
    return dict(result, win_rate=counts["wins"]/len(games))


def write_json(path, value):
    path.write_text(json.dumps(value, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def main(argv=None):
    args = options(argv)
    src = args.source
    if not src.is_file():
        raise SystemExit(f"Missing source/executable: {src}")
    cxx = challenge.build.find_cxx()
    files = native.submission(cxx, src)
    freeze = dict(source=str(src), source_sha256=native.sha(src), submission_files=files, submission_sha256=native.signature(files))
    if args.print_freeze:
        print(json.dumps(freeze, indent=2, ensure_ascii=False)); return
    if args.mode == "official" and args.final_sha256.lower() != freeze["submission_sha256"]:
        raise SystemExit("Frozen source/dependency hash mismatch; no games scheduled")
    lines = schedule(args.mode, args.first_seed, args.pairs)
    if args.out:
        folder = args.out.resolve()
        folder.mkdir(parents=True, exist_ok=False)
    else:
        folder = Path(tempfile.mkdtemp(prefix=f"exrl-{args.mode}-")).resolve()
    print(f"Results: {folder}", flush=True)
    build_start = time.monotonic()
    if args.backend == "inline":
        host = native.cached_build(cxx, native.HERE / "inline_game.cpp", native.HOST_FLAGS, ".exe")
        opponent = native.cached_build(cxx, STOCK, native.DLL_FLAGS, ".dll")
        solo = native.cached_build(cxx, src, native.DLL_FLAGS, ".dll")
    else:
        host = challenge.compile_program("arena", cxx)
        opponent = challenge.compile_program("astra", cxx)
        solo = src if src.suffix.lower() == ".exe" else native.cached_build(cxx, src, challenge.build.BOT_FLAGS, ".exe")
    if native.submission(cxx, src) != files:
        raise RuntimeError("Source/dependency changed while preparing run; no games scheduled")
    fixed = dict(compiler=native.compiler_id(cxx), map_sha256=native.sha(challenge.MAP),
                 opponent_source_sha256=native.sha(STOCK), sdk_sha256=native.sha(native.SDK),
                 solo_binary=str(solo), solo_binary_sha256=native.sha(solo),
                 opponent_binary=str(opponent), opponent_binary_sha256=native.sha(opponent),
                 runner_binary=str(host), runner_binary_sha256=native.sha(host))
    config = dict(mode=args.mode, backend=args.backend, workers=args.workers, first_seed=args.first_seed, pairs=args.pairs,
                  games=args.pairs*2, map=challenge.MAP.stem, clones=5, replays=args.replays, **freeze, **fixed)
    write_json(folder / "manifest.json", config)  # Locked/recorded BEFORE the first game.
    started = time.monotonic()
    if args.backend == "arena":
        run_arena(host, solo, opponent, lines, args.workers, folder, args.replays)
    else:
        run_inline(host, solo, opponent, args.first_seed, args.pairs, args.workers, folder, args.replays)
    elapsed = time.monotonic() - started
    records = folder / "games.jsonl"
    with records.open(encoding="utf-8") as stream:
        stats = score([json.loads(line) for line in stream], args.first_seed, args.pairs, args.backend)
    if args.mode == "official" and (native.submission(cxx, src) != files or any(native.sha(path) != fixed[key] for path, key in
            ((solo, "solo_binary_sha256"), (opponent, "opponent_binary_sha256"), (host, "runner_binary_sha256"), (challenge.MAP, "map_sha256")))):
        raise RuntimeError("Frozen inputs changed during the official run; no final score")
    summary = dict(config, **stats, official_passed=(stats["wins"] > challenge.GAMES//2 if args.mode == "official" else None),
                   fault_coverage="original arena" if args.backend == "arena" else "invalid actions only; no process/timing limits",
                   records_sha256=native.sha(records), build_seconds=round(started-build_start, 3),
                   play_seconds=round(elapsed, 3), elapsed_seconds=round(time.monotonic()-build_start, 3),
                   games_per_second=round(args.pairs*2/elapsed, 3))
    write_json(folder / "summary.json", summary)
    print(json.dumps(summary, indent=2, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
