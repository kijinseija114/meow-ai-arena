import unittest
from types import SimpleNamespace

if __package__:
    from .fleet import FleetGame, Island
    from .team_v6_air import AirContributions
    from .team_v6_benchmark import Contributions
else:
    from fleet import FleetGame, Island
    from team_v6_air import AirContributions
    from team_v6_benchmark import Contributions


def team_game():
    return FleetGame("team", ["cve", "dd", "dd", "dd", "dd"] * 2, rules_version=6)


class TeamAviationContributionsTests(unittest.TestCase):
    def test_simultaneous_overkill_aircraft_inventory_and_unresolved_payload(self):
        game = team_game()
        expected = [q.to_dict() for q in game.quotes]
        air = AirContributions(expected)
        totals = Contributions(expected, ["left", "right"])
        friend, enemy = game.aviation.groups[0], game.aviation.groups[5]
        events = [game.aviation._launch(friend[0], game.ships[0])]
        events.extend(game.aviation._launch(g, game.ships[5]) for g in enemy[:2])
        for arm, slot in (("bomb", 1), ("torpedo", 2)):
            events.extend(dict(type="fire", kind=arm, group=slot, owner=0, count=1) for _ in range(2))
        events.extend([
            dict(type="hit", owner=0, kind="bomb", group=1, damage=30, target=6),
            dict(type="splash", owner=0, kind="bomb", group=1),
            dict(type="hit", owner=0, kind="torpedo", group=2, damage=20, target=6),
            dict(type="hit", owner=1, kind="torpedo", damage=30, target=6),
            dict(type="hit", owner=1, kind="large", damage=game.ships[5].hp, target=5),
            dict(type="aa_flak", owner=0, group=-1, damage=20, target=5, target_group=0),
            dict(type="aa_tracer", owner=0, group=0, damage=40, target=5, target_group=0),
            enemy[0].event("aa", damage=30), enemy[0].event("plane_down", count=6),
            game.aviation._land(friend[0]),
            dict(type="sink", target=5), dict(type="sink", target=6),
        ])
        enemy[0].hp, enemy[0].state = 0, "lost"
        game.ships[5].hp = game.ships[6].hp = 0
        events.extend(game.aviation.remove_sunk(game.ships))
        game.events = events
        game.arsenal.shots = [SimpleNamespace(group=2, owner=0, weapon=SimpleNamespace(kind="torpedo"))]
        game.tick, game.result = 2, {"winner": 0}
        totals(game)
        air.observe(game)
        air.finish(totals.seats)
        ours, enemy = (totals.seats[i]["aviation"] for i in (0, 5))
        self.assertEqual(ours["bomb"], dict(fired=2, hits=1, misses=1, pending=0, damage=15))
        self.assertEqual(ours["torpedo"], dict(fired=2, hits=1, misses=0, pending=1, damage=10))
        self.assertEqual((ours["fighter_aa_damage"], ours["ship_aa_damage"]), (20, 10))
        self.assertEqual((ours["launches"], ours["landings"], ours["remaining_planes"]), (1, 1, 18))
        self.assertEqual(enemy["losses"], dict(aa=6, carrier_sunk_airborne=6, carrier_sunk_hangar=6))
        self.assertEqual(enemy["remaining_planes"], 0)

    def test_marginal_shared_spotting_checks_surface_range_and_island_occlusion(self):
        game = team_game()
        air = AirContributions([q.to_dict() for q in game.quotes])
        game.islands = []
        for ship in game.ships:
            ship.x, ship.y = (10_000, 10_000) if ship.seat < 5 else (100_000, 100_000)
        for row in game.detection:
            for i in range(len(row)):
                row[i] = 8_000
        target = game.ships[5]
        target.x, target.y = 45_000, 10_000
        scout = game.aviation.groups[0][0]
        scout.x, scout.y, scout.state = target.x, target.y, "hold"

        def observed_ticks():
            game.update_contacts()
            air.observe(game)
            return air.rows[0]["air_only_spot_target_ticks"]

        self.assertEqual(observed_ticks(), 1)
        game.ships[1].x = 43_000
        self.assertEqual(observed_ticks(), 1)
        game.islands = [Island(44_000, 10_000, 300)]
        self.assertEqual(observed_ticks(), 2)
        scout.state = "ready"
        self.assertEqual(observed_ticks(), 2)
