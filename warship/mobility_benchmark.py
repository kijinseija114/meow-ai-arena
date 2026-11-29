"""Measure BB and CVE movement away from capture circles with a fixed opponent."""
import argparse
from concurrent.futures import ProcessPoolExecutor
import hashlib
import math
from pathlib import Path

if __package__:
    from . import match
    from .design import quote
    from .design_benchmark import save
    from .simulation import HZ
    from .team_v6_benchmark import Contributions
else:
    import match
    from design import quote
    from design_benchmark import save
    from simulation import HZ
    from team_v6_benchmark import Contributions


ROOT = Path(__file__).resolve().parent
ROSTER = ROOT / "designs/seven-presets.json"
TIERS = ("weak", "baseline", "strong")
MAPS = ("strait", "atoll", "narrows")


class Movement:
    def __init__(self, seat):
        self.seat = seat
        self.live = self.run = self.longest = self.stalled = 0
        self.travel = 0.0

    def end_run(self, hz):
        if self.run >= 10 * hz:
            self.stalled += self.run
        self.longest = max(self.longest, self.run)
        self.run = 0

    def observe(self, game, hz):
        ship = game.ships[self.seat]
        if ship.hp <= 0:
            self.end_run(hz)
            return
        self.live += 1
        self.travel += math.hypot(ship.x - ship.prev_x, ship.y - ship.prev_y)
        far = all(math.hypot(ship.x - p["x"], ship.y - p["y"]) > 8000 for p in game.points)
        if game.tick > 10 * hz and far and math.hypot(ship.vx, ship.vy) < .1 * ship.hull.cruise:
            self.run += 1
        else:
            self.end_run(hz)

    def result(self, hz):
        self.end_run(hz)
        return dict(live_ticks=self.live, rear_stall_ticks=self.stalled,
                    longest_slow_ticks=self.longest, travel_km=round(self.travel / 1000, 3))


def play(task):
    tier, player, opponent, chart, seed, mirror = task
    raw, budget = match.read_blueprints(ROSTER)
    designs = [dict(hull=b) if isinstance(b, str) else b for b in raw]
    sides = ["trainer", "reference"]
    bots = [player] * 5 + [opponent] * 5
    if mirror:
        designs = designs[5:] + designs[:5]
        bots = bots[5:] + bots[:5]
        sides.reverse()
    quotes = [quote(b, 6).to_dict() for b in designs]
    totals = Contributions(quotes, sides)
    focus = [Movement(i) for i, q in enumerate(quotes)
             if sides[i // 5] == "trainer" and q["hull"] in ("bb", "cve")]
    hz = HZ

    def observe(game):
        totals(game)
        for movement in focus:
            movement.observe(game, hz)

    header, result = match.fleet_match("team", bots, [q["hull"] for q in quotes], chart,
                                       seed=seed, budget=budget, designs=designs, rules_version=6,
                                       step_ms=2000, on_tick=observe)
    if result.get("faults") or not totals.finished or header["hz"] != hz:
        raise RuntimeError(f"Invalid {tier} match on {chart}: {result}")
    ships = [dict(totals.seats[m.seat], **m.result(hz)) for m in focus]
    return dict(tier=tier, map=chart, seed=seed, mirror=mirror, trainer_team=sides.index("trainer"),
                ships=ships, **result)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--players", nargs=3, default=TIERS, metavar=("WEAK", "BASELINE", "STRONG"))
    parser.add_argument("--opponent", default="strong")
    parser.add_argument("--seed", type=int, default=7)
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    if args.workers < 1:
        parser.error("workers must be positive")
    bots = [match.resolve_player(path)[1] for path in args.players]
    opponent = match.resolve_player(args.opponent)[1]
    tasks = [(tier, bot, opponent, chart, args.seed, mirror) for tier, bot in zip(TIERS, bots)
             for chart in MAPS for mirror in (False, True)]
    with ProcessPoolExecutor(args.workers) as pool:
        games = list(pool.map(play, tasks))
    files = dict(zip(TIERS, bots), opponent=opponent, roster=ROSTER)
    hashes = {key: hashlib.sha256(path.read_bytes()).hexdigest() for key, path in files.items()}
    save(dict(hz=HZ, hashes=hashes, games=games), args.output)
    print(f"Wrote {len(games)} matches to {args.output}")


if __name__ == "__main__":
    main()
