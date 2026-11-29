"""Accuracy checks for paid gun-team trials."""
from types import SimpleNamespace
import unittest

if __package__:
    from .fleet import CAPTURE_TICKS, HZ, FleetGame
    from .gun_team_metrics import GunTeamMetrics
else:
    from fleet import CAPTURE_TICKS, HZ, FleetGame
    from gun_team_metrics import GunTeamMetrics


class GunTeamMetricsTests(unittest.TestCase):
    def setUp(self):
        self.game = FleetGame("team", ["dd"] * 10, rules_version=6)
        self.metrics = GunTeamMetrics([q.to_dict() for q in self.game.quotes], ["challenger", "opponent"])

    def test_mixed_volley_uses_effective_hp_and_counts_armored_hits_and_in_flight_shells(self):
        g = self.game
        g.events = [dict(type="fire", owner=0, kind="small", count=4),
                    dict(type="hit", owner=0, target=6, kind="small", damage=40),
                    dict(type="hit", owner=0, target=7, kind="small", damage=0),
                    dict(type="splash", owner=0, kind="small")]
        for owner, arm in ((1, "medium"), (2, "heavy"), (3, "torpedo"), (4, "bomb")):
            g.events.extend([dict(type="fire", owner=owner, kind=arm, count=1),
                             dict(type="hit", owner=owner, target=6, kind=arm, damage=20)])
        g.events.append(dict(type="collision", owner=5, target=6, damage=40))
        g.arsenal.shots = [SimpleNamespace(owner=0, weapon=SimpleNamespace(kind="small"))]
        g.ships[6].hp = 0
        g.tick, g.result = 2, {"winner": 0}
        self.metrics(g)
        left, right = self.metrics.teams
        self.assertEqual(left["guns"]["small"], dict(fired=4, hits=2, misses=1, pending=1, damage=10))
        self.assertEqual((left["guns"]["medium"]["damage"], left["guns"]["heavy"]["damage"]), (5, 5))
        self.assertEqual((left["gun_damage"], left["torpedo_damage"], left["bomb_damage"]), (20, 5, 5))
        self.assertEqual(right["friendly_collision_damage"], 10)
        self.assertEqual(left["seats"][0]["guns"]["small"]["hits"], 2)

    def test_empty_point_scores_until_the_other_team_blocks_then_takes_it(self):
        g = self.game
        p = g.points[0]
        a, b = g.ships[0], g.ships[5]
        a.x, a.y = p["x"], p["y"]
        final_tick = 2 * CAPTURE_TICKS + HZ
        for tick in range(1, final_tick + 1):
            if tick == CAPTURE_TICKS + 1:
                a.x += 6000
            if tick == CAPTURE_TICKS + HZ + 1:
                b.x, b.y = p["x"], p["y"]
            g.tick, g.events = tick, []
            if tick == final_tick:
                g.result = {"winner": 0}
            g.score_points()
            self.metrics(g)
        left, right = self.metrics.teams
        self.assertEqual((left["captures"], right["captures"]), (1, 1))
        self.assertEqual((left["points"], right["points"]), (20, 10))
        self.assertEqual((left["held_seconds"], left["scoring_seconds"], left["blocked_seconds"]),
                         (21, 1.05, 19.95))
        self.assertEqual((right["held_seconds"], right["blocked_seconds"]), (.05, 0))
        self.assertEqual(left["seats"][0]["point_share"], 20)
