"""Run with python -m unittest discover -s warship from the repository root."""
from types import SimpleNamespace
import math
import statistics
import unittest

if __package__:
    from .weapons import Arsenal, FULL_RANGE_SIGMA, SMALL, _damage
else:
    from weapons import Arsenal, FULL_RANGE_SIGMA, SMALL, _damage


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
    def test_seat_views_are_independent_and_refresh_after_fire_drop_and_step(self):
        arena = Arsenal(("dd", "cv"))
        ships = [hull(0,20000,30000), hull(1,30000,30000)]
        self.assertEqual(arena.projectiles(), [])
        arena.fire(0, 0, ships[0], 3, "HE", 29000, 30000)
        first = arena.projectiles()
        first[0]["x"] = -1
        first.clear()
        self.assertEqual(arena.projectiles()[0]["x"], 20000)
        arena.airdrop(0, 1, 2, "torpedo", 29900, 30000, 20000, 30000, 180)
        self.assertEqual(len(arena.projectiles()), 2)
        arena.advance(1, ships, ())
        self.assertGreater(arena.projectiles()[0]["x"], 20000)

    def test_fleet_salvos_ignore_allies_and_wrecks_and_cross_old_map_edge(self):
        teams = (0, 1, 0, 1, 1)
        ships = [hull(i, x, 80000, radius=20) for i, x in enumerate(
            (65050, 65100, 65000, 66500, 65250))]
        ships[1].hp = 0
        arena = Arsenal(("dd",)*5, teams=teams, map_size=120000)
        arena.airdrop(0, 2, 0, "torpedo", 65000, 80000, 67000, 80000, 0)
        hit, = [e for e in impact(arena, ships, 160) if e["type"] == "hit"]
        self.assertEqual((hit["owner"], hit["target"]), (2, 4))
        self.assertEqual([s.hp for s in ships], [50, 0, 50, 50, 37.5])

        arena.airdrop(arena.tick, 2, 1, "bomber", ships[0].x, ships[0].y,
                      ships[0].x, ships[0].y, 0)
        self.assertFalse(any(e["type"] == "hit" for e in impact(arena, ships, 200)))
        ships[3].radius = 500
        arena.fire(arena.tick, 2, ships[2], 3, "HE", ships[3].x, ships[3].y)
        hits = [e for e in impact(arena, ships, 300) if e["type"] == "hit"]
        self.assertEqual([(e["owner"], e["target"]) for e in hits], [(2, 3)])
        arena.fire(arena.tick, 1, ships[1], 3, "HE", ships[3].x, ships[3].y)
        self.assertFalse(arena.shots)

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
        ships = [hull(0, 50000, 50000), hull(1, 53000, 54000, hp=85, armor=4, radius=700)]
        arena.fire(0, 0, ships[0], 0, "HE", 53000, 54000)
        endpoints = [(round(s.x0+s.dx), round(s.y0+s.dy)) for s in arena.shots]
        self.assertEqual(len(set(endpoints)), 3)
        shots = arena.projectiles()
        self.assertEqual(len(shots), 3)
        self.assertTrue(all(p["z"] == 0 and p["vz"] > 0 for p in shots))
        self.assertAlmostEqual(math.hypot(shots[1]["vx"], shots[1]["vy"], shots[1]["vz"]), 4000, delta=1)
        arena.advance(1, ships, ())
        p = arena.projectiles()[1]
        self.assertGreater(p["z"], 0)
        self.assertLess(math.hypot(p["vx"], p["vy"], p["vz"]), 4000)
        hits = [e for e in impact(arena, ships, 100) if e["type"] == "hit"]
        self.assertCountEqual([(e["x"], e["y"]) for e in hits], endpoints)
        self.assertEqual([e["damage"] for e in hits], [1, 1, 1])
        self.assertEqual(ships[1].hp, 82)

    def test_ap_falloff_and_strict_overpenetration(self):
        target = hull(1, 34500, 50000, armor=1, radius=400)
        distances = [4499, 4500, 8999, 9000, 15000]
        self.assertEqual([_damage(SMALL, "AP", d, target) for d in distances], [1, 4, 4, 3, 2])
        ships = [hull(0, 30000, 50000), target]
        arena = Arsenal(("dd", "dd"))
        arena.fire(0, 0, ships[0], 3, "AP", target.x, target.y)
        hit, = [e for e in impact(arena, ships, 200) if e["type"] == "hit"]
        distance = math.hypot(hit["x"]-ships[0].x, hit["y"]-ships[0].y)
        self.assertEqual(hit["damage"], _damage(SMALL, "AP", distance, target))

    def test_torpedo_crossing_target_and_island_occlusion(self):
        arena = Arsenal(("dd", "bb"))
        ships = [hull(0, 10000, 50000), hull(1, 10008, 50015, hp=85, radius=1)]
        ships[1].prev_y = 49985
        arena.fire(0, 0, ships[0], 0, "TORP", 60000, 50000)
        p = arena.projectiles()[2]
        self.assertEqual((p["vx"], p["vy"], p["vz"]), (333, 0, 0))
        events = arena.advance(1, ships, ())
        center = next(e for e in events if e.get("id") == p["id"])
        self.assertEqual((center["type"], center["damage"]), ("hit", 21.25))
        arena = Arsenal(("dd", "bb"))
        ships[1] = hull(1, 10012, 50000, hp=85, radius=1)
        arena.fire(0, 0, ships[0], 0, "TORP", 60000, 50000)
        island = SimpleNamespace(x=10005, y=50000, radius=2)
        events = arena.advance(1, ships, (island,))
        self.assertEqual(sum(e.get("reason") == "island" for e in events), 5)
        self.assertEqual(ships[1].hp, 85)

    def test_single_air_payloads_share_surface_hit_resolution(self):
        ships = [hull(0, 5000, 30000), hull(1, 30000, 30000, hp=170, armor=4)]
        for kind, target_hp in (("bomber",162), ("torpedo",127.5)):
            with self.subTest(kind=kind):
                ships[1].hp = 170
                arena = Arsenal(("cve","bb"))
                self.assertEqual(arena.mounts(0,0), [])
                arena.airdrop(0,0,2,kind,29900,30000,30000,30000,0)
                self.assertEqual(len(arena.shots),1)
                events = impact(arena,ships,60)
                hit, = [e for e in events if e["type"]=="hit"]
                self.assertEqual((hit["owner"], hit["group"], ships[1].hp), (0,2,target_hp))

    def test_torpedo_range_and_simultaneous_sinking(self):
        arena = Arsenal(("dd", "bb"))
        ships = [hull(0, 10000, 50000), hull(1, 55000, 50000)]
        arena.fire(0, 0, ships[0], 0, "TORP", 55000, 50000)
        impact(arena, ships, 2399)
        self.assertEqual(len(arena.projectiles()), 5)
        splashes = arena.advance(2400, ships, ())
        self.assertEqual([e["reason"] for e in splashes], ["range"] * 5)
        self.assertEqual((splashes[2]["x"], splashes[2]["y"]), (50000, 50000))
        arena = Arsenal(("dd", "dd"))
        ships = [hull(0, 40000, 50000, hp=1, armor=1), hull(1, 40050, 50000, hp=1, armor=1)]
        for seat in (0, 1):
            arena.fire(0, seat, ships[seat], 3, "HE", ships[1-seat].x, ships[1-seat].y)
        events = impact(arena, ships, 200)
        self.assertEqual([e["target"] for e in events if e["type"] == "hit"], [1, 0])
        self.assertEqual([s.hp for s in ships], [0, 0])

    def test_dispersion_replays_per_seat_without_consuming_other_orders(self):
        ships = [hull(0, 20000, 30000), hull(1, 35000, 30000)]

        def salvo(seed, extra_orders=False):
            arena = Arsenal(("ca", "bb"), seed=seed)
            if extra_orders:
                arena.fire(0, 1, ships[1], 0, "HE", 20000, 30000)
                arena.fire(0, 0, ships[0], 0, "AP", 60000, 30000)   # out of range
                arena.fire(0, 0, ships[0], 4, "TORP", 35000, 30000)
            arena.fire(0, 0, ships[0], 0, "AP", 35000, 30000)
            return [s.state(1000)[:2] for s in arena.shots if s.ammo == "AP"]

        self.assertEqual(salvo(36), salvo(36, True))
        self.assertNotEqual(salvo(36), salvo(37))

    def test_distribution_is_centered_and_its_width_scales_with_distance(self):
        ship = hull(0, 20000, 30000)
        for distance in (7500, 15000):
            arena = Arsenal(("dd", "bb"), seed=17)
            xs, ys = [], []
            for i in range(4000):
                arena.fire(i*SMALL.reload, 0, ship, 3, "HE", ship.x+distance, ship.y)
                shot = arena.shots.pop()
                xs.append(shot.dx-distance)
                ys.append(shot.dy)
                arena.events.clear()
            sigma = FULL_RANGE_SIGMA * distance / SMALL.range
            for axis in (xs, ys):
                self.assertAlmostEqual(statistics.mean(axis), 0, delta=0.06*sigma)
                self.assertAlmostEqual(statistics.pstdev(axis), sigma, delta=0.05*sigma)
                within = sum(abs(v) <= sigma for v in axis) / len(axis)
                self.assertAlmostEqual(within, 0.683, delta=0.03)
            self.assertLess(abs(statistics.mean(x*y for x,y in zip(xs,ys))) / sigma**2, 0.06)

    def test_sampled_misses_crossing_map_edge_do_not_damage_boundary_target(self):
        ships = [hull(0, 45000, 30000), hull(1, 60000, 30000, radius=1000)]
        crossed = 0
        for seed in range(12):
            arena = Arsenal(("dd", "bb"), seed=seed)
            arena.fire(0, 0, ships[0], 3, "HE", 60000, 30000)
            shot, = arena.shots
            if shot.x0 + shot.dx <= 60000:
                continue
            crossed += 1
            event, = [e for e in impact(arena, ships, 200) if e["type"] != "fire"]
            self.assertEqual((event["type"], event["reason"], event["x"]), ("splash", "edge", 60000))
        self.assertGreater(crossed, 0)
        self.assertEqual(ships[1].hp, 50)


if __name__ == "__main__":
    unittest.main()
