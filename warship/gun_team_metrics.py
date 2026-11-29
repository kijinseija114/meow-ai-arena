"""Post-tick gun and objective measurements for the V6 artillery price trial."""
from collections import Counter, defaultdict
from math import isclose

if __package__:
    from .fleet import HZ, POINT_AWARD
    from .team_v6_benchmark import Contributions, damage_shares
else:
    from fleet import HZ, POINT_AWARD
    from team_v6_benchmark import Contributions, damage_shares


GUNS = ("small", "medium", "heavy")


class GunTeamMetrics(Contributions):
    """Pass this object as on_tick; teams contains the two verified terminal rows."""

    def __init__(self, expected, sides):
        super().__init__(expected, sides)
        for seat in self.seats:
            seat["guns"] = {kind: dict(fired=0, hits=0, misses=0, pending=0, damage=0.0) for kind in GUNS}
        self.damage = Counter()
        self.held_ticks = [0, 0]
        self.blocked_ticks = [0, 0]
        self.awards = [0, 0]
        self.captures = [0, 0]
        self.teams = []

    def __call__(self, game):
        potential = defaultdict(Counter)
        for event in game.events:
            kind = event["type"]
            if kind == "capture":
                self.captures[event["team"]] += 1
            elif kind == "collision":
                potential[event["target"]][event["owner"], "collision"] += event["damage"]
            elif kind in ("fire", "hit", "splash"):
                arm, owner = event["kind"], event["owner"]
                if kind == "hit":
                    target = event["target"]
                    if game.teams[target] == game.teams[owner]:
                        raise RuntimeError("Friendly weapon hit in artillery trial")
                    potential[target][owner, arm] += event["damage"]
                if arm in GUNS:
                    row = self.seats[owner]["guns"][arm]
                    if kind == "fire":
                        row["fired"] += event["count"]  # shells, including every barrel
                    elif kind == "hit":
                        row["hits"] += 1
                    else:
                        row["misses"] += 1

        # self.hp is the previous tick's hull snapshot until the parent advances it.
        for target, sources in potential.items():
            for source, actual in damage_shares(sources, self.hp[target] - game.ships[target].hp):
                self.damage[source] += actual
        for point in game.points:
            owner = point["owner"]
            if owner >= 0:
                self.held_ticks[owner] += 1
                if point["score_blocked"]:
                    self.blocked_ticks[owner] += 1
                elif game.tick % HZ == 0:
                    self.awards[owner] += POINT_AWARD

        super().__call__(game)
        if self.finished:
            self._finish(game)

    def _finish(self, game):
        if self.awards != game.team_scores:
            raise RuntimeError("Unblocked point awards differ from the official scoreboard")
        for shot in game.arsenal.shots:
            if shot.weapon.kind in GUNS:
                self.seats[shot.owner]["guns"][shot.weapon.kind]["pending"] += 1

        for row in self.seats:
            i = row["seat"]
            for arm, gun in row["guns"].items():
                if gun["fired"] != gun["hits"] + gun["misses"] + gun["pending"]:
                    raise RuntimeError(f"Unaccounted shell for seat {i}, {arm}")
                gun["damage"] = round(self.damage[i, arm], 6)
            guns = sum(self.damage[i, arm] for arm in GUNS)
            weapons = guns + self.damage[i, "torpedo"] + self.damage[i, "bomb"]
            collisions = row["enemy_collision_damage"] + row["friendly_collision_damage"]
            if (not isclose(weapons, row["surface_damage"], abs_tol=2e-6)
                    or not isclose(self.damage[i, "collision"], collisions, abs_tol=2e-6)):
                raise RuntimeError(f"Weapon or collision breakdown differs from total HP removed by seat {i}")
            row.update(gun_damage=round(guns, 6), torpedo_damage=round(self.damage[i, "torpedo"], 6),
                       bomb_damage=round(self.damage[i, "bomb"], 6))

        for team in (0, 1):
            seats = [row for row in self.seats if row["team"] == team]
            guns = {}
            for arm in GUNS:
                guns[arm] = {key: round(sum(row["guns"][arm][key] for row in seats), 6)
                             for key in seats[0]["guns"][arm]}
            totals = {key: round(sum(row[key] for row in seats), 6)
                      for key in ("gun_damage", "torpedo_damage", "bomb_damage", "enemy_collision_damage",
                                  "friendly_collision_damage")}
            self.teams.append(dict(side=seats[0]["side"], team=team, points=game.team_scores[team],
                                   captures=self.captures[team], held_seconds=self.held_ticks[team] / HZ,
                                   scoring_seconds=(self.held_ticks[team] - self.blocked_ticks[team]) / HZ,
                                   blocked_seconds=self.blocked_ticks[team] / HZ, guns=guns, seats=seats,
                                   **totals))
