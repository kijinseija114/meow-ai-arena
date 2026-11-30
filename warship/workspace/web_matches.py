"""Local battle setup, execution, and replay history for the browser."""
from datetime import datetime, timezone
from functools import lru_cache
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import secrets
from threading import Lock, Thread
from uuid import uuid4

if __package__:
    from .build import KIT, SUFFIX
    from .design import catalog
    from .fleet import FleetGame
    from .match import run_game
    from .simulation import HULLS_V6, MAPS
else:
    from build import KIT, SUFFIX
    from design import catalog
    from fleet import FleetGame
    from match import run_game
    from simulation import HULLS_V6, MAPS


BOT_LABELS = {"strong": "强陪练", "baseline": "基准陪练", "weak": "弱陪练", "sparring": "陪练"}
BATTLE_ID = re.compile(r"[0-9a-f]{32}")


def controllers(root):
    """Only locally installed players may be selected by an HTTP request."""
    result = {name: (label, name) for name, label in BOT_LABELS.items()}
    player_dir = root / "players"
    candidates = [root / "player.cpp"]
    if player_dir.is_dir() and player_dir.resolve().parent == root.resolve():
        candidates.extend(sorted(player_dir.iterdir()))
    for path in candidates:
        if not path.is_file() or path.is_symlink() or not path.resolve().is_relative_to(root.resolve()):
            continue
        source = path.suffix.lower() in (".cpp", ".cxx", ".cc")
        executable = path.suffix.lower() == SUFFIX and (os.name == "nt" or os.access(path, os.X_OK))
        if source or executable:
            label = path.relative_to(root).as_posix()
            result["local:" + label] = (label, str(path.resolve()))
    return result


@lru_cache(maxsize=1)
def battle_charts():
    charts = []
    for name, chart in MAPS.items():
        entry = {"name": name, "title": chart.title}
        for mode, seats in (("team", 10), ("ffa", 2)):
            board = FleetGame(mode, ["dd"] * seats, chart=name, rules_version=6).metadata()["map"]
            entry[mode] = dict(size=board["size"], islands=board["islands"], points=board["objectives"],
                               deployment=board["deployment"], scenery=board.get("scenery", []))
        charts.append(entry)
    return charts


class BattleBusy(ValueError):
    pass


def replay_digest(path):
    digest = sha256()
    with path.open("rb") as file:
        for chunk in iter(lambda: file.read(1024*1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


class BattleStore:
    def __init__(self, root=KIT):
        self.root = Path(root)
        self.history = self.root / "replays" / "web"
        self.lock = Lock()
        self.current = None
        self.verified = {}

    def options(self):
        bots = controllers(self.root)
        return dict(maps=battle_charts(), bots=list(bots), budgets=catalog(6)["budgets"],
                    controllers=[{"id": key, "label": pair[0]} for key, pair in bots.items()])

    def start(self, request):
        if not isinstance(request, dict):
            raise ValueError("对局配置须为 JSON 对象")
        mode, chart, seats = (request.get(k) for k in ("mode", "map", "seats"))
        if mode not in ("team", "ffa") or not isinstance(chart, str) or chart not in MAPS:
            raise ValueError("请选择有效赛制和海图")
        if not isinstance(seats, list) or not 2 <= len(seats) <= 16 or mode == "team" and len(seats) != 10:
            raise ValueError("占点赛需要两队各五艘舰，死斗需要 2 至 16 艘舰")
        seed = request.get("seed")
        if seed is None:
            seed = secrets.randbits(32)
        if type(seed) is not int or abs(seed) > 2**53-1:
            raise ValueError("随机种子须为浏览器可精确表示的整数")
        bots = controllers(self.root)
        names, specs, kinds, designs, spawns = [], [], [], [], []
        for index, seat in enumerate(seats, 1):
            if not isinstance(seat, dict) or not isinstance(seat.get("bot"), str) or seat["bot"] not in bots:
                raise ValueError(f"第 {index} 席请选择已安装的控制器")
            design = seat.get("design")
            if not isinstance(design, dict) or not isinstance(design.get("hull"), str) or design["hull"] not in HULLS_V6:
                raise ValueError(f"第 {index} 席的舰船蓝图无效")
            names.append(seat["bot"])
            specs.append(bots[seat["bot"]][1])
            kinds.append(design["hull"])
            designs.append(design)
            spawns.append(seat.get("spawn"))
        placements = spawns if any(spawn is not None for spawn in spawns) else None
        game = FleetGame(mode, kinds, chart=chart, seed=seed, placements=placements,
                         designs=designs, budget=request.get("budget"), rules_version=6)
        record = dict(id=uuid4().hex, status="queued", mode=mode, map=chart, seed=seed, tick=0,
                      budget=game.budget, spend=game.spend, kinds=kinds, players=names, alive=len(kinds),
                      created_at=datetime.now(timezone.utc).isoformat())
        with self.lock:
            if self.current and self.current["status"] in ("queued", "running"):
                raise BattleBusy("已有一场战斗正在进行")
            self.history.mkdir(parents=True, exist_ok=True)
            self.current = record.copy()
            # A normal server shutdown lets the referee release its players and publish the replay.
            worker = Thread(target=self._play, args=(game, specs, record["id"]), daemon=False)
            try:
                worker.start()
            except RuntimeError:
                self.current = None
                raise
        return record

    def _play(self, game, specs, battle_id):
        def progress(board):
            if board.tick % 20 == 0:
                with self.lock:
                    self.current["tick"] = board.tick
                    self.current["alive"] = sum(s.hp > 0 for s in board.ships)
                    if board.mode == "team":
                        self.current["scores"] = board.team_scores.copy()

        replay = self.history / (battle_id + ".replay.json")
        with self.lock:
            self.current["status"] = "running"
        try:
            _, result = run_game(game, specs, replay, step_ms=250, speed=0, on_tick=progress, replay_every=10)
            outcome = dict(status="complete", tick=result["tick"], result=result, scores=result["scores"],
                           alive=sum(s.hp > 0 for s in game.ships),
                           replay_url=f"/api/battles/{battle_id}/replay", replay_sha256=replay_digest(replay))
        except Exception as exc:
            outcome = dict(status="failed", error=str(exc) or type(exc).__name__)
        with self.lock:
            self.current.update(outcome)
            try:
                # The replay is published first. Readers only discover the
                # completed record once the matching replay is available.
                dest = self.history / (battle_id + ".battle.json")
                staging = dest.with_suffix(".tmp")
                staging.write_text(json.dumps(self.current, ensure_ascii=False), encoding="utf-8")
                staging.replace(dest)
            except OSError as exc:
                self.current["error"] = f"写入对局历史失败：{exc}"

    def _read_record(self, battle_id):
        """Malformed or incomplete metadata cannot hide unrelated finished matches."""
        path = self.history / (battle_id + ".battle.json")
        try:
            record = json.loads(path.read_bytes())
            if (not isinstance(record, dict) or record.get("id") != battle_id
                    or not isinstance(record.get("created_at"), str) or type(record.get("seed")) is not int
                    or record.get("mode") not in ("team", "ffa") or not isinstance(record.get("map"), str)):
                return None
            # Python's JSON reader admits non-finite numbers and lone surrogate
            # escapes. Neither may poison the UTF-8 JSON response for all rows.
            json.dumps(record, allow_nan=False, ensure_ascii=False).encode("utf-8")
            if record.get("status") == "failed" and isinstance(record.get("error"), str):
                return record
            result = record.get("result")
            if (record.get("status") == "complete" and isinstance(result, dict)
                    and type(result.get("winner")) is int and type(result.get("tick")) is int
                    and isinstance(result.get("reason"), str) and isinstance(result.get("scores"), list)):
                return record
        except (OSError, ValueError, RecursionError):
            pass
        return None

    def _check_replay(self, record):
        if record["status"] != "complete":
            return record
        key = record["id"]
        path = self.history / (key + ".replay.json")
        try:
            stat = path.stat()
            signature = (stat.st_mtime_ns, stat.st_size, record.get("replay_sha256"))
            with self.lock:
                cached = self.verified.get(key)
            if cached and cached[0] == signature:
                valid = cached[1]
            else:
                if record.get("replay_sha256"):
                    valid = replay_digest(path) == record["replay_sha256"]
                else:
                    # Records produced before the digest was stored can still be watched.
                    replay = json.loads(path.read_bytes())
                    frames = replay["frames"]
                    valid = (replay["version"] == 1 and replay["result"] == record["result"]
                             and frames[0]["tick"] == 0 and frames[-1]["tick"] == record["result"]["tick"]
                             and replay["map"]["name"] == record["map"] and replay["mode"] == record["mode"])
                with self.lock:
                    self.verified[key] = signature, valid
        except (OSError, KeyError, IndexError, TypeError, ValueError, RecursionError):
            valid = False
        if valid:
            return dict(record, replay_url=f"/api/battles/{key}/replay")
        return dict(record, replay_url=None, replay_error="回放文件缺失或损坏")

    def list(self):
        with self.lock:
            current = self.current.copy() if self.current else None
        records = []
        for path in self.history.glob("*.battle.json"):
            key = path.name.removesuffix(".battle.json")
            if BATTLE_ID.fullmatch(key) and (not current or key != current["id"]):
                record = self._read_record(key)
                if record:
                    records.append(record)
        if current:
            records.append(current)
        return [self._check_replay(r) for r in sorted(records, key=lambda r: r["created_at"], reverse=True)]

    def get(self, battle_id):
        if not BATTLE_ID.fullmatch(battle_id):
            raise FileNotFoundError(battle_id)
        with self.lock:
            record = self.current.copy() if self.current and self.current["id"] == battle_id else None
        record = record or self._read_record(battle_id)
        if record is None:
            raise FileNotFoundError(battle_id)
        return self._check_replay(record)

    def replay_path(self, battle_id):
        if not self.get(battle_id).get("replay_url"):
            raise FileNotFoundError(battle_id)
        return self.history / (battle_id + ".replay.json")
