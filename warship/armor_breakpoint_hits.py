"""Per-ammunition hull damage for the five-ship armor breakpoint trial."""
from collections import Counter, defaultdict
from math import isclose

if __package__:
    from .fleet import HZ
    from .team_v6_benchmark import damage_shares
else:
    from fleet import HZ
    from team_v6_benchmark import damage_shares


def _row():
    return dict(hits=0, zero_hits=0, nominal_hp=0.0, actual_hp=0.0)


class ArmorHits:
    """Call once per completed team tick, then read finish() after the match."""

    def __init__(self, seat):
        self.seat = seat
        arms = ("medium_AP", "medium_HE", "heavy_AP", "heavy_HE", "torpedo_TORP",
                "enemy_collision", "friendly_collision")
        self.incoming = defaultdict(_row, {arm: _row() for arm in arms})
        self.escort_incoming = defaultdict(_row, {arm: _row() for arm in arms})
        self.outgoing = {
            arm: dict(_row(), fired=0, misses=0, pending=0) for arm in ("heavy_AP", "heavy_HE")
        }
        self.hp = None
        self.visible_ticks = 0
        self.terminal = False

    def __call__(self, game):
        if self.hp is None:
            if game.tick != 1:
                raise ValueError("Start the armor ledger at the first post-step tick")
            self.hp = [ship.max_hp for ship in game.ships]
        team = game.teams[self.seat]
        per_target = defaultdict(Counter)
        for event in game.events:
            kind = event["type"]
            if kind not in ("fire", "hit", "splash", "collision"):
                continue
            owner = event["owner"]
            if kind == "collision":
                target = event["target"]
                arm = "friendly_collision" if game.teams[owner] == game.teams[target] else "enemy_collision"
            else:
                arm = event["kind"] + "_" + event["ammo"]
                if kind == "fire":
                    if owner == self.seat:
                        self.outgoing[arm]["fired"] += event["count"]
                    continue
                if kind == "splash":
                    if owner == self.seat:
                        self.outgoing[arm]["misses"] += 1
                    continue
                target = event["target"]

            damage = event["damage"]
            per_target[target][owner, arm] += damage
            rows = []
            if game.teams[target] == team:
                bucket = self.incoming if target == self.seat else self.escort_incoming
                rows.append(bucket[arm])
            if owner == self.seat and kind == "hit":
                rows.append(self.outgoing[arm])
            for row in rows:
                row["hits"] += 1
                row["zero_hits"] += damage == 0
                row["nominal_hp"] += damage

        for i, ship in enumerate(game.ships):
            loss = self.hp[i] - ship.hp
            if i not in per_target and loss == 0:
                continue
            for (owner, arm), actual in damage_shares(per_target[i], loss):
                if game.teams[i] == team:
                    bucket = self.incoming if i == self.seat else self.escort_incoming
                    bucket[arm]["actual_hp"] += actual
                if owner == self.seat and arm in self.outgoing:
                    self.outgoing[arm]["actual_hp"] += actual
        self.hp = [ship.hp for ship in game.ships]
        if self.hp[self.seat] > 0 and any(
            row[self.seat] for i, row in enumerate(game.visible) if game.teams[i] != team
        ):
            self.visible_ticks += 1
        if game.result is None:
            return

        for shot in game.arsenal.shots:
            if shot.owner == self.seat:
                self.outgoing[shot.weapon.kind + "_" + shot.ammo]["pending"] += 1
        for arm, row in self.outgoing.items():
            if row["fired"] != row["hits"] + row["misses"] + row["pending"]:
                raise RuntimeError(f"Unaccounted flagship shells for {arm}")
        escorts = [s for i, s in enumerate(game.ships) if game.teams[i] == team and i != self.seat]
        for targets, rows in (([game.ships[self.seat]], self.incoming), (escorts, self.escort_incoming)):
            lost = sum(ship.max_hp-ship.hp for ship in targets)
            if not isclose(lost, sum(r["actual_hp"] for r in rows.values()), abs_tol=2e-5):
                raise RuntimeError("Final armor ledger disagrees with target HP")
        self.terminal = True

    def finish(self):
        """Return JSON-ready figures. zero_hits counts impacts with zero post-armor damage.

        nominal_hp applies armor before the target's remaining HP cap. actual_hp
        prorates a target's actual HP loss over simultaneous weapons and collisions.
        """
        if not self.terminal:
            raise RuntimeError("The armor ledger did not receive the terminal game tick")
        result = {}
        for key, rows in (("incoming", self.incoming), ("escort_incoming", self.escort_incoming),
                          ("outgoing", self.outgoing)):
            result[key] = {arm: dict(row, nominal_hp=round(row["nominal_hp"], 6),
                                    actual_hp=round(row["actual_hp"], 6)) for arm, row in rows.items()}
        result["visible_to_enemy_s"] = self.visible_ticks/HZ
        return result
