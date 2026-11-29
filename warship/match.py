"""Run a local Warship duel between two C++ programs and record an offline replay."""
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
    from .protocol import intro, observation, read_action
    from .simulation import Game, MAPS
else:
    from build import KIT, compile_cpp
    from protocol import intro, observation, read_action
    from simulation import Game, MAPS
BUILTINS = {name: KIT / f"{name}.cpp" for name in ("template", "sparring", "baseline")}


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
        self.worker = threading.Thread(target=self.exchange, daemon=True)
        self.worker.start()

    def exchange(self):
        while True:
            packet = self.requests.get()
            if packet is None:
                return
            try:
                self.process.stdin.write(packet)
                self.process.stdin.flush()
                line = self.process.stdout.readline(513)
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
        if self.process.poll() is None:
            self.process.kill()
        self.process.wait()
        self.requests.put(None)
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


def duel(specs, kinds, chart, replay=None, step_ms=250, speed=0, seed=None):
    players = [resolve_player(spec) for spec in specs]
    game = Game(chart, kinds, seed=seed if seed is not None else secrets.randbits(32))
    meta = game.metadata()
    header = dict(version=1, players=[name for name, _ in players], **meta)
    faults = {}
    with ExitStack() as stack:
        write_frame, finish = stack.enter_context(replay_writer(replay, header))
        bots = []
        for seat, (_, exe) in enumerate(players):
            cwd = stack.enter_context(tempfile.TemporaryDirectory(prefix="warship-"))
            try:
                bot = Player(exe, cwd)
            except OSError as exc:
                faults[seat] = str(exc)
                continue
            stack.callback(bot.close)
            bots.append(bot)
        if faults:
            game.forfeit(faults)
        write_frame(game.frame())
        started = time.monotonic()
        while game.result is None:
            packets = [observation(game.observe(i)) for i in range(2)]
            if game.tick == 0:
                packets = [intro(meta, i) + packet for i, packet in enumerate(packets)]
            allowance = max(3.0 if game.tick == 0 else 0.0, step_ms / 1000)
            deadline = time.monotonic() + allowance
            for bot, packet in zip(bots, packets):
                bot.requests.put(packet)
            actions = []
            for i, bot in enumerate(bots):
                try:
                    actions.append(bot.action(game.tick, deadline))
                except ValueError as exc:
                    faults[i] = str(exc)
            if faults:
                game.forfeit(faults)
                break
            game.step(actions)
            if replay:
                write_frame(game.frame())
            if speed:
                delay = started + game.tick / (meta["hz"] * speed) - time.monotonic()
                if delay > 0:
                    time.sleep(delay)
        result = dict(game.result)
        if faults:
            result["faults"] = faults
        finish(result)
    return header, result


def summary(header, result):
    names = [f"{i}: {p} ({k.upper()})" for i, (p, k) in enumerate(zip(header["players"], header["kinds"]))]
    winner = result["winner"]
    print(f"{header['map']['name']} (seed {header['seed']}) | {' vs '.join(names)} | {result['tick']/header['hz']:.2f}s"
          f" | {('winner ' + names[winner]) if winner >= 0 else 'draw'} | {result['reason']}")
    for seat, why in result.get("faults", {}).items():
        print(f"  seat {seat}: {why}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    subs = parser.add_subparsers(dest="command", required=True)
    play = subs.add_parser("play", help="play one duel and save every tick")
    play.add_argument("a", nargs="?", default="template")
    play.add_argument("b", nargs="?", default="baseline")
    play.add_argument("--ships", nargs=2, choices=("dd", "ca", "bb"), default=("dd", "ca"))
    play.add_argument("--map", choices=MAPS, default="strait")
    play.add_argument("--speed", type=float, default=0, help="wall-clock speed multiplier; 0 = unlimited")
    output = play.add_mutually_exclusive_group()
    output.add_argument("--replay", type=Path, default=KIT / "replays/latest.json")
    output.add_argument("--no-replay", action="store_true")
    check = subs.add_parser("check", help="test a submission on all three hulls and maps")
    check.add_argument("player", nargs="?", default="template")
    check.add_argument("--opponent", default="baseline", help="benchmark opponent (default: baseline)")
    for command in (play, check):
        command.add_argument("--step-ms", type=int, default=250, help="wall-clock response budget per turn")
        command.add_argument("--seed", type=int, help="seed for shell dispersion and tiebreaks (default: fresh seed)")
    args = parser.parse_args()
    if args.step_ms < 1:
        parser.error("--step-ms must be positive")
    try:
        if args.command == "play":
            if not math.isfinite(args.speed) or args.speed < 0:
                parser.error("--speed must be finite and nonnegative")
            path = None if args.no_replay else args.replay
            header, result = duel((args.a, args.b), args.ships, args.map, path, args.step_ms, args.speed, args.seed)
            summary(header, result)
            if path:
                print(f"Replay: {path.resolve()}")
            return int(bool(result.get("faults")))
        failed = False
        for i, (chart, hulls) in enumerate(zip(MAPS, (("dd", "ca"), ("bb", "ca"), ("bb", "dd")))):
            specs = (args.opponent, args.player) if i == 1 else (args.player, args.opponent)
            header, result = duel(specs, hulls, chart, step_ms=args.step_ms, seed=args.seed)
            summary(header, result)
            failed |= bool(result.get("faults"))
        return int(failed)
    except (ValueError, OSError, subprocess.TimeoutExpired) as exc:
        parser.exit(1, f"{exc}\n")


if __name__ == "__main__":
    raise SystemExit(main())
