"""GPT-6.2 Astra 单人挑战同一选手的克隆队。每档打满 64 局，赢 33 局晋级。"""
import argparse
import hashlib
import json
import os
import subprocess
import sys
import tempfile
from datetime import datetime
from pathlib import Path

import build_engine as build


HERE = Path(__file__).resolve().parent
MAP = build.WS / "maps" / "caldera.txt"
GAMES = 64
STANDARD_SEATS = 10   # 第 12 集原版容量
SEED_BASE = 1
OPPONENTS = {
    "fable": "claude-fable-5.2", "opus": "claude-opus-5.5", "carbon": "gemini-4-carbon",
    "sol": "gpt-6.2-sol", "hydrogen": "gemini-4-hydrogen", "grok": "grok-4.7",
    "glm": "glm-5.3", "deepseek": "deepseek-v4.1-flash", "kimi": "kimi-k3.1-pro",
    "qwen": "qwen4-max", "mimo": "mimo-v2.6-pro", "doubao": "doubao-seed-evolving",
}
# 个人赛策略加 Fable 通讯；沿用原席位名，避免影响按姓名识别选手的策略。
SOLO_OPPONENTS = ("fable", "opus", "carbon", "sol", "hydrogen", "grok", "glm", "deepseek")
VARIANTS = {opponent + "-solo": opponent for opponent in (*SOLO_OPPONENTS, "kimi")}
ADAPTED = {"qwen", "mimo", "doubao", *VARIANTS}


def compile_program(name, cxx, seats=STANDARD_SEATS):
    """只编译本模式的官方源码。按依赖内容缓存，多个运行可共用已完成的构建。"""
    headers = [build.WS / "dart.hpp"]
    prepare = None
    libs = []
    if name == "arena":
        source = build.ENG / "arena.cpp"
        headers.append(build.ENG / "json.hpp")
        flags, libs = build.ARENA_FLAGS, build.ARENA_LIBS
    elif name == "astra-solo":
        source = HERE.parent / "boomerang" / "bots" / "gpt-6.2-astra" / "player.cpp"
        flags = build.BOT_FLAGS
    else:
        base = VARIANTS.get(name, name)
        folder = "gpt-6.2-astra" if name == "astra" else OPPONENTS[base]
        source = HERE / ("clone-bots" if name in ADAPTED else "bots") / folder / "player.cpp"
        flags = build.BOT_FLAGS
        if name in ADAPTED:
            headers += [HERE / "clone-bots" / "fable_radio.hpp",
                        HERE.parent / "boomerang" / "bots" / folder / "player.cpp"]
            if source.with_name("prepare.py").is_file():
                prepare = source.with_name("prepare.py")
                headers.append(prepare)

    if seats > STANDARD_SEATS:
        flags = [*flags, f"-DDART_MAX_PLAYERS={seats}"]
    signature = hashlib.sha256(repr((str(cxx), flags, libs)).encode())
    for path in [source, *headers]:
        signature.update(path.read_bytes())
    cache = build.WS / "build" / "clone-challenge"
    cache.mkdir(parents=True, exist_ok=True)
    binary = cache / f"{name}-{signature.hexdigest()[:16]}.exe"
    if not binary.is_file():
        print(f"编译 {name}…", flush=True)
        with tempfile.TemporaryDirectory(dir=cache) as tmp:
            work = Path(tmp)
            if prepare:
                subprocess.run([sys.executable, prepare, work / f"{base}_team_policy.inc"], check=True)
            build.run_compile(cxx, [*flags, "-I", str(build.WS), "-I", ".", str(source),
                                    "-o", "program.exe", *libs], work, name)
            try:
                (work / "program.exe").rename(binary)
            except FileExistsError:  # Windows 上另一场比赛已发布了同一份二进制
                pass
    return binary


def stage_schedule(clones):
    """同一组种子用于所有对手和档位，局号奇偶对应 Astra 的阵营。"""
    games = []
    for gid in range(GAMES):
        side = gid % 2
        ids = [1] * clones
        ids.insert(0 if side == 0 else clones, 0)  # BOT 0 = Astra，BOT 1 = 此轮对手
        games.append(f"GAME {gid} {SEED_BASE + gid // 2} " + ",".join(map(str, ids)) +
                     f" MODE=3 CLONES={clones} SOLO_SIDE={side} MAP={MAP}")
    return games


def score_stage(games, opponent, clones):
    if len(games) != GAMES or {g["id"] for g in games} != set(range(GAMES)):
        raise ValueError(f"{opponent} 1v{clones} 未收到 64 个不同局号的结果")
    wins = draws = faults = 0
    name = VARIANTS.get(opponent, opponent)
    for g in games:
        gid = g["id"]
        side = gid % 2
        if (g["seed"] != SEED_BASE + gid // 2 or g["map"] != MAP.stem or
                g["mode"] != 3 or g["n"] != clones + 1 or g["winner"] not in (-1, 0, 1) or
                any(g["formation_errors"])):
            raise ValueError(f"第 {gid} 局的结果与赛程不符")
        players = sorted(g["players"], key=lambda p: p["seat"])
        if [p["seat"] for p in players] != list(range(clones + 1)):
            raise ValueError(f"第 {gid} 局的席位不全")
        for seat, player in enumerate(players):
            solo = seat == (0 if side == 0 else clones)
            if (player["team"] != (side if solo else 1 - side) or
                    player["name"] != ("astra" if solo else name)):
                raise ValueError(f"第 {gid} 局第 {seat} 席的阵营或选手不符")
            if player["status"] == "start_fail":
                raise ValueError(f"第 {gid} 局第 {seat} 席启动失败，见裁判记录")
            faults += player["faults_total"]
        wins += g["winner"] == side
        draws += g["winner"] == -1
    return dict(clones=clones, wins=wins, draws=draws, losses=GAMES - wins - draws,
                win_rate=wins / GAMES, passed=wins > GAMES // 2, faults=faults)


def play_stage(arena, astra, clone, opponent, clones, workers, out, replays):
    stage_dir = out / opponent / f"1v{clones}"
    stage_dir.mkdir(parents=True)
    cmd = [arena, "batch", "--sandbox", "none", "--workers", str(workers)]
    if replays:
        replay_dir = stage_dir / "replays"
        replay_dir.mkdir()
        cmd += ["--replay-dir", replay_dir]
    name = VARIANTS.get(opponent, opponent)
    batch = [f"BOT 0 astra {astra}", f"BOT 1 {name} {clone}", *stage_schedule(clones)]
    # 保留原始逐局记录（包括故障）。只有裁判正常退出且核对整档成功，才结算晋级。
    records = stage_dir / "games.jsonl"
    with records.open("wb") as output:
        proc = subprocess.run(cmd, input=("\n".join(batch) + "\n").encode(), stdout=output)
    if proc.returncode:
        raise RuntimeError(f"裁判退出，返回码 {proc.returncode}，详见 {records}")
    with records.open(encoding="utf-8") as f:
        return score_stage([json.loads(line) for line in f], opponent, clones)


def map_capacity(arena):
    result = subprocess.check_output([arena, "clone-capacity", "--map", MAP], encoding="utf-8")
    return int(result.strip())


def run_stages(report, out, cxx, workers, replays):
    for opponent, stages in report["opponents"].items():
        while len(stages) < report["max_clones"] and (not stages or stages[-1]["passed"]):
            n = len(stages) + 1
            # 只有穿过原版人数上限才构建扩容版。后续各档复用该版本，实际席数仍为 n + 1。
            seats = STANDARD_SEATS if n < STANDARD_SEATS else report["max_clones"] + 1
            solo = report.get("solo", "astra")
            arena, astra, clone = [compile_program(name, cxx, seats) for name in ("arena", solo, opponent)]
            print(f"{solo} 对 {opponent} · 1v{n} · 开始 64 局", flush=True)
            stage = play_stage(arena, astra, clone, opponent, n, workers, out, replays)
            stages.append(stage)
            status = "止步"
            if stage["passed"]:
                status = "通过地图最高档" if n == report["max_clones"] else "晋级"
            print(f"  {stage['wins']} 胜 {stage['draws']} 平 {stage['losses']} 负，"
                  f"胜率 {stage['win_rate']:.2%}，{status}（故障 {stage['faults']} 次）", flush=True)
            tmp = out / "summary.tmp"
            tmp.write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
            tmp.replace(out / "summary.json")


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    group = ap.add_mutually_exclusive_group()
    group.add_argument("--opponent", choices=[*OPPONENTS, *VARIANTS],
                       help="只挑战这位选手。-solo 表示个人赛策略加 Fable 通讯")
    group.add_argument("--solo-opponents", action="store_true",
                       help="挑战八位加 Fable 通讯的个人赛对手，跳过 MiMo、豆包、Qwen、Kimi")
    ap.add_argument("--astra-version", choices=("solo", "team", "both"), default="team",
                    help="选择个人赛 Astra、团体赛 Astra 或分别运行两个版本（默认 team）")
    ap.add_argument("--workers", type=int, default=4, help="并行局数（默认 4）")
    ap.add_argument("--replays", action="store_true", help="保存每局回放")
    args = ap.parse_args()
    if args.workers < 1:
        ap.error("--workers 须为正整数")
    if os.name != "nt":
        ap.error("第 12 集本地裁判需要 Windows")
    cxx = build.find_cxx()
    limit = map_capacity(compile_program("arena", cxx))
    runs = HERE / "challenge-runs"
    runs.mkdir(exist_ok=True)
    out = Path(tempfile.mkdtemp(dir=runs, prefix=datetime.now().strftime("clones-%Y%m%d-%H%M%S-")))
    print(f"地图 火山口 · 每档 64 局 · 地图容量 1v{limit} · 成绩目录 {out}", flush=True)
    opponents = [args.opponent] if args.opponent else (
        [name + "-solo" for name in SOLO_OPPONENTS] if args.solo_opponents else OPPONENTS)
    versions = ("solo", "team") if args.astra_version == "both" else (args.astra_version,)
    for version in versions:
        folder = out / version if len(versions) == 2 else out
        report = dict(map=MAP.stem, solo="astra-solo" if version == "solo" else "astra",
                      astra_version=version, games_per_stage=GAMES, seed_base=SEED_BASE,
                      max_clones=limit, opponents={opponent: [] for opponent in opponents})
        run_stages(report, folder, cxx, args.workers, args.replays)
        print(f"{version} Astra 挑战结束，成绩见 {folder / 'summary.json'}")


if __name__ == "__main__":
    try:
        main()
    except (OSError, RuntimeError, ValueError, subprocess.CalledProcessError) as exc:
        sys.exit(str(exc))
