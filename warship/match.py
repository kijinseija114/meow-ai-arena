"""Run independent C++ ship controllers in fleet capture, deathmatch or a legacy duel."""
import argparse
from contextlib import ExitStack, contextmanager, suppress
import json
import math
import os
from pathlib import Path
import queue
import secrets
import subprocess
import tempfile
import threading
import time

if __package__:
    from .build import KIT, compile_cpp
    from .protocol import air_observation, fleet_intro, fleet_observation, intro, observation, read_action
    from .simulation import Game, HULLS, MAPS
else:
    from build import KIT, compile_cpp
    from protocol import air_observation, fleet_intro, fleet_observation, intro, observation, read_action
    from simulation import Game, HULLS, MAPS
BUILTINS = {name: KIT / f"{name}.cpp" for name in ("template", "sparring", "baseline", "weak", "strong")}


def resolve_player(spec):
    path = BUILTINS.get(spec, Path(spec)).resolve()
    if not path.is_file():
        raise ValueError(f"Player not found: {spec}")
    binary = compile_cpp(path) if path.suffix.lower() in (".cc", ".cpp", ".cxx") else path
    return path.stem, binary


class Player:
    """Each seat uses an independent pipe worker, including writes in the turn budget."""

    def __init__(self, exe, cwd):
        self.process = subprocess.Popen([str(exe)], cwd=cwd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                        stderr=subprocess.DEVNULL)
        self.requests = queue.Queue(maxsize=1)
        self.responses = queue.Queue(maxsize=1)
        self.uses_air = False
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
                surface, air = packet
                self.process.stdin.write(surface + air if self.uses_air else surface)
                self.process.stdin.flush()
                line = self.process.stdout.readline(513)
                # A pre-v3 executable answers the surface packet directly.
                # Negotiate at startup so both SDKs see exactly their own fields.
                if first and line.rstrip(b"\r\n") == b"AIR/3":
                    self.uses_air = True
                    self.process.stdin.write(air)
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
                seed=None, placements=None, on_tick=None, replay_every=10):
    if __package__:
        from .fleet import FleetGame
    else:
        from fleet import FleetGame
    game = FleetGame(mode, kinds, chart, seed if seed is not None else secrets.randbits(32), placements)
    return run_game(game, specs, replay, step_ms, speed, on_tick, replay_every)


def run_game(game, specs, replay, step_ms, speed, on_tick, replay_every):
    if len(specs) != len(game.ships):
        raise ValueError("each ship needs one player")
    if replay_every < 1 or step_ms < 1 or not math.isfinite(speed) or speed < 0:
        raise ValueError("invalid step budget, replay interval or playback speed")
    players = [resolve_player(spec) for spec in specs]
    meta = game.metadata()
    fleet = meta["rules_version"] >= 4
    header = dict(version=1, players=[name for name, _ in players], **meta)
    faults = {}
    with ExitStack() as stack:
        write_frame, finish = stack.enter_context(replay_writer(replay, header))
        bots = {}
        for seat, (_, exe) in enumerate(players):
            cwd = stack.enter_context(tempfile.TemporaryDirectory(prefix="warship-"))
            try:
                bot = Player(exe, cwd)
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
                    packets[i] = (packet, b"")
                else:
                    surface = observation(obs)
                    if game.tick == 0:
                        surface = intro(meta, i) + surface
                    air = air_observation(obs) if game.tick == 0 or bot.uses_air else b""
                    packets[i] = (surface, air)
            allowance = max(3.0 if game.tick == 0 else 0.0, step_ms / 1000)
            deadline = time.monotonic() + allowance
            for i, packet in packets.items():
                bots[i].requests.put(packet)
            actions = [{} for _ in players]
            failed = {}
            for i in packets:
                try:
                    actions[i] = bots[i].action(game.tick, deadline)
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
    for seat, why in result.get("faults", {}).items():
        print(f"  seat {seat}: {why}")


def expand_players(specs, count):
    if len(specs) == 1:
        return specs * count
    if len(specs) != count:
        raise ValueError(f"provide one controller to repeat or exactly {count} controllers")
    return specs


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    subs = parser.add_subparsers(dest="command", required=True)
    ffa = subs.add_parser("ffa", aliases=["play"], help="play deathmatch (2 to 16 controllers)")
    legacy = subs.add_parser("duel-v3", help="reproduce a version 3 two-seat match")
    for command in (ffa, legacy):
        command.add_argument("players", nargs="*")
        command.add_argument("--ships", nargs="+", choices=HULLS)
    team = subs.add_parser("team", help="play 5v5 capture")
    team.add_argument("players", nargs="*", help="team A: one or five controllers")
    team.add_argument("--vs", nargs="+", default=["strong"], help="team B: one or five controllers")
    for side in ("a", "b"):
        team.add_argument("--ships-" + side, nargs=5, choices=HULLS, default=list(HULLS))
    team.add_argument("--deployment", type=Path, help="JSON array of ten null or {x,y,heading} placements in metres")
    for command in (ffa, legacy, team):
        command.add_argument("--map", choices=MAPS, default="strait")
        command.add_argument("--speed", type=float, default=0, help="wall-clock speed multiplier; 0 = unlimited")
        command.add_argument("--replay-every", type=int, default=10, help="fleet replay interval in ticks; all events are saved")
        output = command.add_mutually_exclusive_group()
        output.add_argument("--replay", type=Path, default=KIT / "replays/latest.json")
        output.add_argument("--no-replay", action="store_true")
    check = subs.add_parser("check", help="test a controller on all five hulls in capture and deathmatch")
    check.add_argument("player", nargs="?", default="baseline")
    check.add_argument("--opponent", default="weak")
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
            if args.command == "team":
                specs = expand_players(args.players or ["baseline"], 5) + expand_players(args.vs, 5)
                kinds = args.ships_a + args.ships_b
                if args.deployment:
                    placements = json.loads(args.deployment.read_text(encoding="utf-8-sig"))
                    if not isinstance(placements, list) or len(placements) != 10:
                        raise ValueError("--deployment expects a JSON array of ten placements")
                mode = "team"
            else:
                specs = args.players or (["baseline"] if args.ships and len(args.ships) != 2
                                         else ["template", "baseline"])
                kinds = args.ships or [list(HULLS)[i % len(HULLS)] for i in range(max(2, len(specs)))]
                specs = expand_players(specs, len(kinds))
                mode = "ffa"
            if args.command == "duel-v3":
                header, result = duel(specs, kinds, args.map, path, args.step_ms, args.speed, args.seed)
            else:
                header, result = fleet_match(mode, specs, kinds, args.map, path, args.step_ms, args.speed,
                                            args.seed, placements, replay_every=args.replay_every)
            summary(header, result)
            if path:
                print(f"Replay: {path.resolve()}")
            return int(bool(result.get("faults")))
        failed = False
        kinds = list(HULLS)
        for mode, chart, specs, hulls in (
                ("team", "strait", [args.player]*5 + [args.opponent]*5, kinds*2),
                ("ffa", "atoll", [args.player, args.opponent]*5, [h for h in kinds for _ in range(2)])):
            header, result = fleet_match(mode, specs, hulls, chart, step_ms=args.step_ms, seed=args.seed)
            summary(header, result)
            failed |= bool(result.get("faults"))
        return int(failed)
    except (ValueError, OSError, subprocess.TimeoutExpired) as exc:
        parser.exit(1, f"{exc}\n")


if __name__ == "__main__":
    raise SystemExit(main())
