"""Run with python -m unittest discover -s warship from the repository root."""
from types import SimpleNamespace
import math
import unittest

if __package__:
    from .weapons import Arsenal
else:
    from weapons import Arsenal


def hull(seat, x, y, hp=50, armor=2, radius=30):
    return SimpleNamespace(seat=seat, x=x, y=y, prev_x=x, prev_y=y,
                           radius=radius, hp=hp, max_hp=hp, armor=armor)


def impact(arena, ships, limit, islands=()):
    events = []
    for tick in range(arena.tick + 1, limit + 1):
        events.extend(arena.advance(tick, ships, islands))
        if not arena.shots:
            break
    return events


class WeaponsTest(unittest.TestCase):
    def test_racks_ranges_and_independent_reload(self):
        ships = [hull(0, 30000, 50000), hull(1, 45000, 50000)]
        arena = Arsenal(("dd", "bb"))
        self.assertEqual([m["barrels"] for m in arena.mounts(0, 0)], [5, 5, 5, 1, 1])
        self.assertEqual([m["barrels"] for m in arena.mounts(1, 0)], [3, 3, 3, 3])
        arena.fire(0, 0, ships[0], 3, "HE", 45001, 50000)
        arena.fire(0, 0, ships[0], 3, "TORP", 45000, 50000)
        self.assertEqual(arena.mounts(0, 0)[3]["remaining"], 0)
        arena.fire(0, 0, ships[0], 3, "HE", 45000, 50000)
        impact(arena, ships, 79)
        self.assertEqual(ships[1].hp, 50)
        arena.fire(79, 0, ships[0], 3, "HE", 45000, 50000)
        self.assertEqual(arena.mounts(0, 79)[3]["remaining"], 1)
        self.assertEqual(arena.mounts(0, 79)[4]["remaining"], 0)
        arena.advance(80, ships, ())
        arena.fire(80, 0, ships[0], 3, "AP", 45000, 50000)
        self.assertEqual([p["ammo"] for p in arena.projectiles()], ["HE", "AP"])

    def test_shell_arc_speed_and_arrival(self):
        arena = Arsenal(("ca", "bb"))
        ships = [hull(0, 50000, 50000), hull(1, 53000, 54000, hp=85, armor=4)]
        arena.fire(0, 0, ships[0], 0, "HE", 53000, 54000)
        shots = arena.projectiles()
        self.assertEqual(len(shots), 3)
        self.assertTrue(all(p["z"] == 0 and p["vz"] > 0 for p in shots))
        self.assertAlmostEqual(math.hypot(shots[1]["vx"], shots[1]["vy"], shots[1]["vz"]), 4000, delta=1)
        arena.advance(1, ships, ())
        p = arena.projectiles()[1]
        self.assertGreater(p["z"], 0)
        self.assertLess(math.hypot(p["vx"], p["vy"], p["vz"]), 4000)
        hits = [e for e in impact(arena, ships, 100) if e["type"] == "hit"]
        self.assertEqual([(e["x"], e["y"], e["damage"]) for e in hits], [(53000, 54000, 1)] * 3)
        self.assertEqual(ships[1].hp, 82)

    def test_ap_falloff_and_strict_overpenetration(self):
        def loss(distance):
            ships = [hull(0, 30000, 50000), hull(1, 30000 + distance, 50000, armor=1)]
            arena = Arsenal(("dd", "dd"))
            arena.fire(0, 0, ships[0], 3, "AP", ships[1].x, ships[1].y)
            hits = [e for e in impact(arena, ships, 200) if e["type"] == "hit"]
            return hits[0]["damage"]
        self.assertEqual([loss(d) for d in (4499, 4500, 8999, 9000, 15000)], [1, 4, 4, 3, 2])

    def test_torpedo_crossing_target_and_island_occlusion(self):
        arena = Arsenal(("dd", "bb"))
        ships = [hull(0, 10000, 50000), hull(1, 10008, 50015, hp=85, radius=1)]
        ships[1].prev_y = 49985
        arena.fire(0, 0, ships[0], 0, "TORP", 80000, 50000)
        p = arena.projectiles()[2]
        self.assertEqual((p["vx"], p["vy"], p["vz"]), (333, 0, 0))
        events = arena.advance(1, ships, ())
        center = next(e for e in events if e.get("id") == p["id"])
        self.assertEqual((center["type"], center["damage"]), ("hit", 34))
        arena = Arsenal(("dd", "bb"))
        ships[1] = hull(1, 10012, 50000, hp=85, radius=1)
        arena.fire(0, 0, ships[0], 0, "TORP", 80000, 50000)
        island = SimpleNamespace(x=10005, y=50000, radius=2)
        events = arena.advance(1, ships, (island,))
        self.assertEqual(sum(e.get("reason") == "island" for e in events), 5)
        self.assertEqual(ships[1].hp, 85)

    def test_torpedo_range_and_simultaneous_sinking(self):
        arena = Arsenal(("dd", "bb"))
        ships = [hull(0, 25000, 50000), hull(1, 95000, 50000)]
        arena.fire(0, 0, ships[0], 0, "TORP", 95000, 50000)
        impact(arena, ships, 2399)
        self.assertEqual(len(arena.projectiles()), 5)
        splashes = arena.advance(2400, ships, ())
        self.assertEqual([e["reason"] for e in splashes], ["range"] * 5)
        self.assertEqual((splashes[2]["x"], splashes[2]["y"]), (65000, 50000))
        arena = Arsenal(("dd", "dd"))
        ships = [hull(0, 40000, 50000, hp=1, armor=1), hull(1, 45000, 50000, hp=1, armor=1)]
        for seat in (0, 1):
            arena.fire(0, seat, ships[seat], 3, "HE", ships[1-seat].x, ships[1-seat].y)
        events = impact(arena, ships, 200)
        self.assertEqual([e["target"] for e in events if e["type"] == "hit"], [1, 0])
        self.assertEqual([s.hp for s in ships], [0, 0])


if __name__ == "__main__":
    unittest.main()
