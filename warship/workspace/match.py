"""Run independent C++ ship controllers in fleet capture, deathmatch or a legacy duel."""
import argparse
from contextlib import ExitStack, contextmanager, suppress
import json
import math
import os
from pathlib import Path
import queue
import secrets
import stat
import subprocess
import tempfile
import threading
import time

if __package__:
    from .build import KIT, SUFFIX, TRAINERS, compile_cpp
    from .protocol import air_observation, fleet_intro, fleet_observation, intro, observation, point_observation, read_action
    from .simulation import Game, HULLS, HULLS_V6, MAPS
else:
    from build import KIT, SUFFIX, TRAINERS, compile_cpp
    from protocol import air_observation, fleet_intro, fleet_observation, intro, observation, point_observation, read_action
    from simulation import Game, HULLS, HULLS_V6, MAPS
ORDINARY_INPUT_BYTES = 128 * 1024
LARGE_INPUT_BYTES_PER_SECOND = 256 * 1024


def resolve_player(spec):
    trainer_dir = KIT / "bots"
    if spec in TRAINERS and trainer_dir.is_dir():
        path = trainer_dir / f"{spec}{SUFFIX}"
        if not path.is_file():
            raise ValueError(f"Packaged trainer not found for this platform: {path}")
        # Standard-library ZIP extraction may discard POSIX execute permissions.
        if os.name == "posix" and not os.access(path, os.X_OK):
            path.chmod(path.stat().st_mode | stat.S_IXUSR)
        return spec, path
    path = KIT / f"{spec}.cpp" if spec in ("template", *TRAINERS) else Path(spec).resolve()
    if not path.is_file():
        raise ValueError(f"Player not found: {spec}")
    binary = compile_cpp(path) if path.suffix.lower() in (".cc", ".cpp", ".cxx") else path
    return path.stem, binary


class Player:
    """Each seat uses an independent pipe worker, including writes in the turn budget."""

    def __init__(self, exe, cwd, offer_points=False):
        env = os.environ.copy()
        if offer_points:
            env["WARSHIP_POINT_PROGRESS"] = "1"
        else:
            env.pop("WARSHIP_POINT_PROGRESS", None)
        self.process = subprocess.Popen([str(exe)], cwd=cwd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                        stderr=subprocess.DEVNULL, env=env)
        self.requests = queue.Queue(maxsize=1)
        self.responses = queue.Queue(maxsize=1)
        self.extension_marker = b"POINTS/1" if offer_points else b"AIR/3"
        self.uses_extension = False
        self.closed = False
        self.worker = threading.Thread(target=self.exchange, daemon=True)
        self.worker.start()

    def exchange(self):
        first = True
        while True:
            packet = self.requests.get()
            if packet is None:
                return
            try:
                surface, extension = packet
                self.process.stdin.write(surface + extension if self.uses_extension else surface)
                self.process.stdin.flush()
                line = self.process.stdout.readline(513)
                # Older executables answer the base packet directly.
                if first and extension and line.rstrip(b"\r\n") == self.extension_marker:
                    self.uses_extension = True
                    self.process.stdin.write(extension)
                    self.process.stdin.flush()
                    line = self.process.stdout.readline(513)
                first = False
                if not line:
                    raise ValueError("player exited")
                if len(line) > 512 or not line.endswith(b"\n"):
                    raise ValueError("invalid or oversized output")
                self.responses.put((time.monotonic(), line))
            except (OSError, ValueError) as exc:
                self.responses.put((time.monotonic(), exc))
                return

    def action(self, tick, deadline):
        try:
            ended, data = self.responses.get(timeout=max(0, deadline - time.monotonic()))
        except queue.Empty:
            raise ValueError("response timed out") from None
        if ended > deadline:
            raise ValueError("response timed out")
        if isinstance(data, Exception):
            raise ValueError(str(data))
        return read_action(data, tick)

    def close(self):
        if self.closed:
            return
        self.closed = True
        if self.process.poll() is None:
            self.process.kill()
        self.process.wait()
        with suppress(queue.Full):
            self.requests.put_nowait(None)
        self.worker.join(timeout=1)
        # A player can exit before consuming the last observation. Windows may
        # report a broken pipe again when BufferedWriter closes after a failed flush.
        for stream in (self.process.stdin, self.process.stdout):
            with suppress(OSError):
                stream.close()


@contextmanager
def replay_writer(path, header):
    """Stream frames so the match uses bounded memory. Publish only a finished replay."""
    if path is None:
        yield lambda frame: None, lambda result: None
        return
    path = Path(path).resolve()
    path.parent.mkdir(parents=True, exist_ok=True)
    options = dict(ensure_ascii=False, separators=(",", ":"), allow_nan=False)
    with tempfile.NamedTemporaryFile("w", encoding="utf-8", dir=path.parent, delete=False) as out:
        temporary = Path(out.name)
    try:
        with temporary.open("w", encoding="utf-8") as out:
            out.write(json.dumps(header, **options)[:-1] + ',"frames":[')
            first = True

            def write_frame(frame):
                nonlocal first
                if not first:
                    out.write(",\n")
                out.write(json.dumps(frame, **options))
                first = False

            def finish(result):
                out.write('],"result":' + json.dumps(result, **options) + "}\n")

            yield write_frame, finish
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def duel(specs, kinds, chart, replay=None, step_ms=250, speed=0, seed=None, on_tick=None):
    game = Game(chart, kinds, seed=seed if seed is not None else secrets.randbits(32))
    return run_game(game, specs, replay, step_ms, speed, on_tick, 1)


def fleet_match(mode, specs, kinds, chart="strait", replay=None, step_ms=250, speed=0,
                seed=None, placements=None, on_tick=None, replay_every=10, designs=None, budget=None,
                rules_version=None, hit_scale=None):
    if __package__:
        from .fleet import FleetGame
    else:
        from fleet import FleetGame
    game = FleetGame(mode, kinds, chart, seed if seed is not None else secrets.randbits(32), placements,
                     designs=designs, budget=budget, rules_version=rules_version, hit_scale=hit_scale)
    return run_game(game, specs, replay, step_ms, speed, on_tick, replay_every)


def run_game(game, specs, replay, step_ms, speed, on_tick, replay_every):
    if len(specs) != len(game.ships):
        raise ValueError("each ship needs one player")
    if replay_every < 1 or step_ms < 1 or not math.isfinite(speed) or speed < 0:
        raise ValueError("invalid step budget, replay interval or playback speed")
    players = [resolve_player(spec) for spec in specs]
    meta = game.metadata()
    fleet = meta["rules_version"] >= 4
    offer_points = meta.get("capture_required", 0) > 0
    header = dict(version=1, players=[name for name, _ in players], **meta)
    faults = {}
    with ExitStack() as stack:
        write_frame, finish = stack.enter_context(replay_writer(replay, header))
        bots = {}
        for seat, (_, exe) in enumerate(players):
            cwd = stack.enter_context(tempfile.TemporaryDirectory(prefix="warship-"))
            try:
                bot = Player(exe, cwd, offer_points=offer_points)
            except OSError as exc:
                faults[seat] = str(exc)
                continue
            stack.callback(bot.close)
            bots[seat] = bot
        if faults:
            game.forfeit(faults)
        pending = game.frame() if replay else None
        started = time.monotonic()
        while game.result is None:
            packets = {}
            for i, bot in bots.items():
                if i in faults or game.ships[i].hp <= 0:
                    continue
                obs = game.observe(i)
                if fleet:
                    packet = fleet_observation(obs)
                    if game.tick == 0:
                        packet = fleet_intro(meta, i, HULLS) + packet
                    points = point_observation(obs) if offer_points and (game.tick == 0 or bot.uses_extension) else b""
                    packets[i] = (packet, points)
                else:
                    surface = observation(obs)
                    if game.tick == 0:
                        surface = intro(meta, i) + surface
                    air = air_observation(obs) if game.tick == 0 or bot.uses_extension else b""
                    packets[i] = (surface, air)
            allowance = max(3.0 if game.tick == 0 else 0.0, step_ms / 1000)
            deadline = time.monotonic() + allowance
            for i, packet in packets.items():
                bots[i].requests.put(packet)
            actions = [{} for _ in players]
            failed = {}
            for i, (surface, extension) in packets.items():
                seat_deadline = deadline
                if meta["rules_version"] >= 5:
                    size = len(surface) + (len(extension) if bots[i].uses_extension else 0)
                    seat_deadline += max(0, size - ORDINARY_INPUT_BYTES) / LARGE_INPUT_BYTES_PER_SECOND
                try:
                    actions[i] = bots[i].action(game.tick, seat_deadline)
                except ValueError as exc:
                    failed[i] = str(exc)
            if failed:
                faults.update(failed)
                for i in failed:
                    bots[i].close()
                game.forfeit(failed)
                if game.result is not None:
                    break
            game.step(actions)
            if on_tick is not None:
                on_tick(game)
            if replay and (game.tick % replay_every == 0 or game.events or game.result):
                write_frame(pending)
                pending = game.frame()
            if speed:
                delay = started + game.tick / (meta["hz"] * speed) - time.monotonic()
                if delay > 0:
                    time.sleep(delay)
        result = dict(game.result)
        if faults:
            result["faults"] = faults
        if replay:
            if pending["tick"] != game.tick:
                write_frame(pending)
            write_frame(game.frame())
        finish(result)
    return header, result


def summary(header, result):
    names = [f"{i}: {p} ({k.upper()})" for i, (p, k) in enumerate(zip(header["players"], header["kinds"]))]
    winner = result["winner"]
    if header.get("mode") == "team":
        label = f"team {winner}" if winner >= 0 else "draw"
    else:
        label = names[winner] if winner >= 0 else "draw"
    print(f"{header['map']['name']} (seed {header['seed']}) | {' vs '.join(names)} | {result['tick']/header['hz']:.2f}s"
          f" | {label} | {result['reason']}")
    if "scores" in result:
        print("Scores:", result["scores"])
    if "budget" in header:
        print(f"Cost per {header['budget_scope']}: {header['spend']} (limit {header['budget']})")
    for seat, why in result.get("faults", {}).items():
        print(f"  seat {seat}: {why}")


def expand_players(specs, count):
    if len(specs) == 1:
        return specs * count
    if len(specs) != count:
        raise ValueError(f"provide one controller to repeat or exactly {count} controllers")
    return specs


def read_blueprints(path, hulls=HULLS_V6):
    if __package__:
        from .shipyard import read_json
    else:
        from shipyard import read_json
    raw = read_json(path)
    # A standalone blueprint can be used as a one-ship roster entry via its filename.
    if isinstance(raw, dict):
        if "ships" not in raw or set(raw) - {"ships", "budget"}:
            raise ValueError("--designs expects an array or an object with ships and optional budget")
        entries, budget = raw["ships"], raw.get("budget")
    else:
        entries, budget = raw, None
    if not isinstance(entries, list) or not 2 <= len(entries) <= 16:
        raise ValueError("--designs requires 2..16 entries in seat order (10 for a team match)")
    designs = []
    for entry in entries:
        if isinstance(entry, str) and entry not in hulls:
            entry = read_json(path.parent / entry)
        if entry is not None and not isinstance(entry, dict) and not (isinstance(entry, str) and entry in hulls):
            raise ValueError("each seat needs a blueprint, its JSON filename, a preset hull, or null")
        designs.append(entry)
    return designs, budget


def check_player(args):
    kinds = list(HULLS_V6 if args.rules == 6 else HULLS)
    teams = [list(HULLS)]
    if args.rules == 6:
        teams.append(["cl", "bc", "dd", "ca", "cve"])
    fixtures = [("team", "strait", roster * 2, list(range(5))) for roster in teams]
    fixtures.append(("ffa", "atoll", [h for h in kinds for _ in range(2)],
                     list(range(0, 2 * len(kinds), 2))))
    report = dict(player=args.player, opponent=args.opponent, rules_version=args.rules,
                  step_ms=args.step_ms, games=[], ok=True)
    for mode, chart, hulls, player_seats in fixtures:
        specs = [args.player if seat in player_seats else args.opponent for seat in range(len(hulls))]
        try:
            header, result = fleet_match(mode, specs, hulls, chart, step_ms=args.step_ms, seed=args.seed,
                                        rules_version=args.rules)
        except (ValueError, OSError, subprocess.TimeoutExpired) as exc:
            if not args.json:
                raise
            report.update(ok=False, error=str(exc))
            break
        faults = result.get("faults", {})
        report["games"].append(dict(result, map=chart, seed=header["seed"], kinds=hulls,
                                    player_seats=player_seats, faults=faults))
        if faults:
            report["ok"] = False
        if not args.json:
            summary(header, result)
    if args.json:
        print(json.dumps(report, allow_nan=False))
    return int(not report["ok"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    subs = parser.add_subparsers(dest="command", required=True)
    ffa = subs.add_parser("ffa", aliases=["play"], help="play deathmatch (2 to 16 controllers)")
    legacy = subs.add_parser("duel-v3", help="reproduce a version 3 two-seat match")
    for command in (ffa, legacy):
        command.add_argument("players", nargs="*")
        command.add_argument("--ships", nargs="+", choices=HULLS if command is legacy else HULLS_V6)
    team = subs.add_parser("team", help="play 5v5 capture")
    team.add_argument("players", nargs="*", help="team A: one or five controllers")
    team.add_argument("--vs", nargs="+", default=["strong"], help="team B: one or five controllers")
    for side in ("a", "b"):
        team.add_argument("--ships-" + side, nargs=5, choices=HULLS_V6)
    team.add_argument("--deployment", type=Path, help="JSON array of ten null or {x,y,heading} placements in metres")
    for command in (ffa, legacy, team):
        command.add_argument("--map", choices=MAPS, default="strait")
        command.add_argument("--speed", type=float, default=0, help="wall-clock speed multiplier; 0 = unlimited")
        command.add_argument("--replay-every", type=int, default=10, help="fleet replay interval in ticks; all events are saved")
        output = command.add_mutually_exclusive_group()
        output.add_argument("--replay", type=Path, default=KIT / "replays/latest.json")
        output.add_argument("--no-replay", action="store_true")
    check = subs.add_parser("check", help="test a controller on every preset in capture and deathmatch")
    check.add_argument("player", nargs="?", default="baseline")
    check.add_argument("--opponent", default="weak")
    check.add_argument("--json", action="store_true", help="print one JSON report with results and faults by seat")
    for command in (ffa, team, check):
        command.add_argument("--rules", type=int, choices=(4, 5, 6), default=6, help="fleet rules edition (default: 6)")
    for command in (ffa, team):
        command.add_argument("--designs", type=Path, help="JSON roster of blueprints, filenames or preset hulls")
        command.add_argument("--budget", type=int, help="credits per team in capture or per ship in deathmatch")
        command.add_argument("--hit-scale", type=float, help="edition 6 experimental projectile hit radius multiplier")
    for command in (ffa, legacy, team, check):
        command.add_argument("--step-ms", type=int, default=250, help="wall-clock response budget per turn")
        command.add_argument("--seed", type=int, help="seed for shell dispersion and tiebreaks (default: fresh seed)")
    args = parser.parse_args()
    if args.step_ms < 1:
        parser.error("--step-ms must be positive")
    try:
        if args.command != "check":
            path = None if args.no_replay else args.replay
            placements = None
            edition = getattr(args, "rules", 3)
            allowed_hulls = HULLS_V6 if edition == 6 else HULLS
            design_file = getattr(args, "designs", None)
            budget = getattr(args, "budget", None)
            if edition == 4 and (design_file or budget is not None):
                raise ValueError("custom designs and budgets require --rules 5")
            designs = None
            if design_file:
                designs, file_budget = read_blueprints(design_file, allowed_hulls)
                if budget is None:
                    budget = file_budget
            if args.command == "team":
                specs = expand_players(args.players or ["baseline"], 5) + expand_players(args.vs, 5)
                explicit = (args.ships_a or [None]*5) + (args.ships_b or [None]*5)
                kinds = (args.ships_a or list(HULLS)) + (args.ships_b or list(HULLS))
                if args.deployment:
                    placements = json.loads(args.deployment.read_text(encoding="utf-8-sig"))
                    if not isinstance(placements, list) or len(placements) != 10:
                        raise ValueError("--deployment expects a JSON array of ten placements")
                mode = "team"
            else:
                count = len(designs or args.ships or args.players or ("dd", "ca"))
                specs = args.players or (["baseline"] if count != 2 else ["template", "baseline"])
                kinds = args.ships or [list(allowed_hulls)[i % len(allowed_hulls)] for i in range(max(2, count))]
                explicit = args.ships or [None]*len(kinds)
                specs = expand_players(specs, len(kinds))
                mode = "ffa"
            if any(k not in allowed_hulls for k in kinds):
                raise ValueError(f"requested hull is unavailable under edition {edition}")
            if edition >= 5:
                if designs is None:
                    designs = [None]*len(kinds)
                if len(designs) != len(kinds):
                    raise ValueError("provide one design for every ship seat")
                for i, entry in enumerate(designs):
                    if entry is None:
                        continue
                    kind = entry if isinstance(entry, str) else entry.get("hull")
                    if not isinstance(kind, str) or kind not in allowed_hulls or (explicit[i] and kind != explicit[i]):
                        raise ValueError(f"invalid or conflicting blueprint hull for seat {i}")
                    kinds[i] = kind
                    if isinstance(entry, str):
                        designs[i] = None
            if args.command == "duel-v3":
                header, result = duel(specs, kinds, args.map, path, args.step_ms, args.speed, args.seed)
            else:
                header, result = fleet_match(mode, specs, kinds, args.map, path, args.step_ms, args.speed,
                                            args.seed, placements, replay_every=args.replay_every,
                                            designs=designs, budget=budget, rules_version=edition,
                                            hit_scale=getattr(args,"hit_scale",None))
            summary(header, result)
            if path:
                print(f"Replay: {path.resolve()}")
            return int(bool(result.get("faults")))
        return check_player(args)
    except (ValueError, OSError, subprocess.TimeoutExpired) as exc:
        parser.exit(1, f"{exc}\n")


if __name__ == "__main__":
    raise SystemExit(main())
