"""Playable routes, sight blockers and replay scenery for the expanded chart rotation."""
from collections import deque
from math import hypot
import unittest

if __package__:
    from .fleet import CAPTURE_TICKS, DEPLOYMENT, FleetGame
    from .protocol import fleet_intro
    from .simulation import Game, HULLS_V6, MAPS, SIZE, segment_hits_circle
else:
    from fleet import CAPTURE_TICKS, DEPLOYMENT, FleetGame
    from protocol import fleet_intro
    from simulation import Game, HULLS_V6, MAPS, SIZE, segment_hits_circle


NEW_MAPS = ("fjord", "skerries", "coral", "sound")


def safe_grid(size, islands, hull_radius, step):
    # With orthogonal neighbours 1 step apart, every point on the leg is at
    # most half a step from a checked endpoint. This also rules out corner cutting.
    return {(x, y) for x in range(step, size, step) for y in range(step, size, step)
            if all(hypot(x-i.x, y-i.y) > i.radius + hull_radius + step/2 for i in islands)}


def flood(origin, nodes, step):
    visited = {origin}
    queue = deque([origin])
    while queue:
        x, y = queue.popleft()
        for other in ((x+step, y), (x-step, y), (x, y+step), (x, y-step)):
            if other in nodes and other not in visited:
                visited.add(other)
                queue.append(other)
    return visited


class NewCharts(unittest.TestCase):
    def test_team_routes_boxes_objectives_and_rotation(self):
        for name in NEW_MAPS:
            with self.subTest(chart=name):
                game = FleetGame("team", ["bb"]*10, name, rules_version=6, budget=50_000)
                hull = game.ships[0].radius
                islands = game.islands
                self.assertEqual(islands, MAPS[name].islands)
                geometry = {(i.x, i.y, i.radius, i.kind) for i in islands}
                for i in islands:
                    self.assertIn((SIZE-i.x, SIZE-i.y, i.radius, i.kind), geometry)
                    for box in DEPLOYMENT:
                        dx = max(box["x0"]-i.x, 0, i.x-box["x1"])
                        dy = max(box["y0"]-i.y, 0, i.y-box["y1"])
                        self.assertGreater(hypot(dx, dy), i.radius + hull)
                    for p in game.points:
                        self.assertGreater(hypot(p["x"]-i.x, p["y"]-i.y), i.radius + p["radius"])
                nodes = safe_grid(SIZE, islands, hull, 1000)
                self.assertIn((30_000, 30_000), nodes)
                reachable = flood((30_000, 30_000), nodes, 1000)
                for spawn in game.spawns:
                    self.assertIn((spawn.x, spawn.y), reachable)
                for p in game.points:
                    self.assertIn((p["x"], p["y"]), reachable)
                # Actually let three ships claim the three sites under the production referee.
                for ship, p in zip(game.ships, game.points):
                    ship.x, ship.y = p["x"], p["y"]
                for _ in range(CAPTURE_TICKS):
                    game.step([{}]*10)
                self.assertEqual([p["owner"] for p in game.points], [0]*3)
                self.assertEqual(game.result["reason"], "domination")

    def test_ffa_ring_connects_to_final_zone_and_chart_geometry_scales(self):
        for name in NEW_MAPS:
            with self.subTest(chart=name):
                game = FleetGame("ffa", ["bb"]*16, name, rules_version=6)
                hull = game.ships[0].radius
                nodes = safe_grid(game.size, game.islands, hull, 1000)
                center = (game.size//2,)*2
                self.assertIn(center, nodes)
                reachable = flood(center, nodes, 1000)
                for spawn in game.spawns:
                    closest = min(reachable, key=lambda p: hypot(spawn.x-p[0], spawn.y-p[1]))
                    self.assertLess(hypot(spawn.x-closest[0], spawn.y-closest[1]), 2000)
                    self.assertFalse(any(segment_hits_circle(spawn.x, spawn.y, *closest,
                                                             i.x, i.y, i.radius + hull)
                                         for i in game.islands))
                self.assertTrue(set(game.islands) <= {i.scaled(2) for i in MAPS[name].islands})

    def test_playable_geometry_only_on_wire_and_exterior_only_in_replay(self):
        for name, chart in MAPS.items():
            with self.subTest(chart=name):
                for mode, n, scale in (("team", 10, 1), ("ffa", 4, 2)):
                    game = FleetGame(mode, ["dd"]*n, name, rules_version=6)
                    meta = game.metadata()
                    board = meta["map"]
                    self.assertEqual(board["name"], name)
                    self.assertEqual({r["kind"] for r in board["scenery"]} - {"coast", "harbor", "island"}, set())
                    self.assertEqual(len(board["scenery"]), len(chart.scenery))
                    for src, dst in zip(chart.scenery, board["scenery"]):
                        self.assertEqual((src.x*scale, src.y*scale, src.radius*scale, src.kind),
                                         (dst["x"], dst["y"], dst["radius"], dst["kind"]))
                        dx = max(-dst["x"], 0, dst["x"]-game.size)
                        dy = max(-dst["y"], 0, dst["y"]-game.size)
                        self.assertGreater(hypot(dx, dy), dst["radius"])
                    tokens = fleet_intro(meta, 0, HULLS_V6).decode("ascii").split()
                    self.assertEqual(tokens[6], name)
                    offset = 12 + 8*n
                    self.assertEqual(int(tokens[offset]), len(game.islands))
                    end = offset + 1 + 3*len(game.islands)
                    self.assertEqual(list(map(int, tokens[offset+1:end])),
                                     [v for r in game.islands for v in (r.x, r.y, r.radius)])
                    if mode == "team":
                        self.assertEqual(board["scenery"], Game(name).metadata()["map"]["scenery"])
