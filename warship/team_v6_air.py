"""Post-tick aviation statistics for the V6 team capture trials."""
from collections import Counter, defaultdict
from math import isclose

if __package__:
    from .aviation import Group
    from .fleet import segment_hits_circle
    from .team_v6_benchmark import damage_shares
else:
    from aviation import Group
    from fleet import segment_hits_circle
    from team_v6_benchmark import damage_shares


class AirContributions:
    def __init__(self, expected):
        self.hp = [q["stats"]["hp"] for q in expected]
        self.deck = [{i: Group(owner, i, role).count for i, role in enumerate(q["hangar_roles"])}
                     for owner, q in enumerate(expected)]
        self.carriers = [i for i, groups in enumerate(self.deck) if groups]
        self.rows = [
            dict(launches=0, landings=0, initial_planes=sum(deck.values()), remaining_planes=0,
                 losses=dict(aa=0, carrier_sunk_airborne=0, carrier_sunk_hangar=0),
                 bomb=dict(fired=0, hits=0, misses=0, pending=0, damage=0.0),
                 torpedo=dict(fired=0, hits=0, misses=0, pending=0, damage=0.0),
                 fighter_aa_damage=0.0, ship_aa_damage=0.0, air_only_spot_target_ticks=0)
            for deck in self.deck
        ]
        self.damage = Counter()
        self.terminal = False

    def _spot(self, game):
        """One living enemy ship seen this tick only thanks to this carrier's aircraft."""
        active = [i for i in self.carriers if game.ships[i].hp > 0 and
                  any(g.airborne for g in game.aviation.groups[i])]
        for owner in active:
            team = game.teams[owner]
            for target in game.ships:
                if game.teams[target.seat] == team or target.hp <= 0 or not game.aviation.spots(owner, target):
                    continue
                if not game.visible[owner][target.seat]:
                    raise RuntimeError("Aircraft contact absent from the referee's shared visibility")
                if any(game.teams[i] == team and i != owner and game.aviation.spots(i, target) for i in active):
                    continue
                for ship in game.ships:
                    if game.teams[ship.seat] != team or ship.hp <= 0:
                        continue
                    if (target.x-ship.x)**2 + (target.y-ship.y)**2 > game.detection[ship.seat][target.seat]**2:
                        continue
                    if not any(segment_hits_circle(ship.x, ship.y, target.x, target.y, island.x, island.y,
                                                   island.radius) for island in game.islands):
                        break
                else:
                    self.rows[owner]["air_only_spot_target_ticks"] += 1

    def observe(self, game):
        hull_hits, aa_hits, aa_loss = defaultdict(Counter), defaultdict(Counter), {}
        for e in game.events:
            kind = e["type"]
            if kind == "sink":
                seat = e["target"]
                # The referee emits plane_down only for airborne aircraft. The ready
                # aircraft still on this carrier's deck are also destroyed.
                self.rows[seat]["losses"]["carrier_sunk_hangar"] += sum(self.deck[seat].values())
                self.deck[seat].clear()
            elif kind in ("launch", "land", "plane_down"):
                seat, slot, count = e["owner"], e["id"], e["count"]
                if kind == "launch":
                    if self.deck[seat].pop(slot) != count:
                        raise RuntimeError("Launching group differs from the surviving deck inventory")
                    self.rows[seat]["launches"] += 1
                elif kind == "land":
                    if slot in self.deck[seat]:
                        raise RuntimeError("Group landed twice without a launch")
                    self.deck[seat][slot] = count
                    self.rows[seat]["landings"] += 1
                else:
                    reason = "carrier_sunk_airborne" if e.get("reason") == "carrier_sunk" else "aa"
                    self.rows[seat]["losses"][reason] += count
            elif kind in ("fire", "splash", "hit"):
                arm = e["kind"] if "group" in e else "surface"
                if arm != "surface":
                    weapon = self.rows[e["owner"]][arm]
                    if kind == "fire":
                        weapon["fired"] += e["count"]
                    elif kind == "hit":
                        weapon["hits"] += 1
                    else:
                        weapon["misses"] += 1
                if kind == "hit":
                    hull_hits[e["target"]][e["owner"], arm] += e["damage"]
            elif kind == "collision":
                hull_hits[e["target"]][e["owner"], "collision"] += e["damage"]
            elif kind in ("aa_flak", "aa_tracer"):
                source = "fighter_aa" if e["group"] >= 0 else "ship_aa"
                aa_hits[e["target"], e["target_group"]][e["owner"], source] += e["damage"]
            elif kind == "aa":
                aa_loss[e["owner"], e["id"]] = e["damage"]

        for target, sources in hull_hits.items():
            for source, amount in damage_shares(sources, self.hp[target] - game.ships[target].hp):
                self.damage[source] += amount
        if aa_hits.keys() != aa_loss.keys():
            raise RuntimeError("Unmatched source or recipient of anti-aircraft fire")
        for target, sources in aa_hits.items():
            for source, amount in damage_shares(sources, aa_loss[target]):
                self.damage[source] += amount
        self.hp = [s.hp for s in game.ships]
        self._spot(game)
        if game.result is not None:
            for shot in game.arsenal.shots:
                if shot.group >= 0:
                    self.rows[shot.owner][shot.weapon.kind]["pending"] += 1
            for seat, groups in enumerate(game.aviation.groups):
                self.rows[seat]["remaining_planes"] = sum(g.count for g in groups)
                ready = {g.id: g.count for g in groups if g.state == "ready"}
                if ready != self.deck[seat]:
                    raise RuntimeError("Deck ledger differs from the referee's terminal hangar")
            self.terminal = True

    def finish(self, seats):
        if not self.terminal or len(seats) != len(self.rows):
            raise RuntimeError("Missing terminal tick or seat for aviation statistics")
        for i, (row, seat) in enumerate(zip(self.rows, seats)):
            if row["initial_planes"] != sum(row["losses"].values()) + row["remaining_planes"]:
                raise RuntimeError(f"Aircraft inventory does not balance for seat {i}")
            for arm in ("torpedo", "bomb"):
                weapon = row[arm]
                if weapon["fired"] != weapon["hits"] + weapon["misses"] + weapon["pending"]:
                    raise RuntimeError(f"Unaccounted air-dropped {arm} for seat {i}")
                weapon["damage"] = round(self.damage[i, arm], 6)
            surface = sum(self.damage[i, arm] for arm in ("surface", "bomb", "torpedo"))
            aa = sum(self.damage[i, arm] for arm in ("fighter_aa", "ship_aa"))
            collision = seat["friendly_collision_damage"] + seat["enemy_collision_damage"]
            if (not isclose(surface, seat["surface_damage"], abs_tol=2e-6)
                    or not isclose(aa, seat["aa_damage"], abs_tol=2e-6)
                    or not isclose(self.damage[i, "collision"], collision, abs_tol=2e-6)):
                raise RuntimeError(f"Aviation breakdown differs from total effective damage for seat {i}")
            for source in ("fighter_aa", "ship_aa"):
                row[source + "_damage"] = round(self.damage[i, source], 6)
            seat["aviation"] = row
