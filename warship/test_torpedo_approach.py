"""Run with python -m unittest warship.test_torpedo_approach from the arena root."""
import math
import unittest

if __package__:
    from .fleet import FleetGame
else:
    from fleet import FleetGame


def step(game, action=None):
    game.step([action or {}, {}])
    return game.frame()["events"]


def launched(kind, version=6):
    game = FleetGame("ffa", ("cve", "bb"), rules_version=version)
    group = next(g for g in game.aviation.groups[0] if g.kind == kind)
    step(game, {"launch": group.id})
    for _ in range(game.ships[0].hull.delay):
        step(game)
    assert group.state == "hold"
    return game, group


def attack(group, x, y, distance, heading):
    return dict(group=group.id, air_order="ATTACK", air_x=x, air_y=y,
                drop_distance=distance, drop_heading=heading)


class TorpedoApproachTests(unittest.TestCase):
    def test_three_second_locked_run_releases_once_at_the_selected_point(self):
        game, group = launched("torpedo")
        gate = group.x + 3001, group.y
        aim = gate[0], gate[1] + 5000
        # The chosen weapon heading differs from the leg to the release point.
        events = step(game, attack(group, *aim, 5000, 90))
        self.assertEqual(group.state, "attack")
        self.assertFalse(any(e["type"] == "dive" for e in events))
        self.assertLess(math.dist((group.x,group.y), gate), 3000)
        events = step(game)
        dive, = [e for e in events if e["type"] == "dive"]
        self.assertEqual((dive["duration"], dive["aa_multiplier"]), (60, 2))
        start_tick = game.tick
        last_z = dive["z"]
        for elapsed in range(1, 61):
            if elapsed > 1:
                # A different target, a recall, and manual steering must all leave the run locked.
                order = (attack(group, 12345, 54321, 700, 180),
                         dict(group=group.id, air_order="RETURN"),
                         dict(group=group.id, air_order="PILOT", air_throttle=-100, air_rudder=45))[(elapsed-1)%3]
                events = step(game, order)
            wing, = game.observe(0)["aircraft"]
            self.assertEqual((wing["state"],wing["heading"],wing["payload"]), ("dive",90,1))
            self.assertEqual(game.frame()["aircraft"][0]["dive_remaining"], 60-elapsed)
            self.assertLess(wing["z"], last_z)
            self.assertFalse(any(e["type"] == "fire" for e in events))
            last_z = wing["z"]
        self.assertEqual((group.x,group.y), gate)
        fire, = [e for e in step(game) if e["type"] == "fire"]
        self.assertEqual(game.tick-start_tick, 60)
        self.assertEqual((fire["x"],fire["y"],fire["aim_x"],fire["aim_y"]), (*gate,*aim))
        self.assertEqual((fire["ammo"],fire["group"],group.state,group.payload), ("TORP",group.id,"return",0))
        shot, = game.arsenal.shots
        self.assertAlmostEqual(shot.dx, 0, places=7)
        self.assertGreater(shot.dy, 0)
        for _ in range(65):
            self.assertFalse(any(e["type"] == "fire" for e in step(game,attack(group,*aim,5000,90))))

    def test_inclusive_gate_and_each_aa_pulse_use_the_kind_specific_multiplier(self):
        for kind, duration, multiplier in (("torpedo",60,2), ("bomber",20,1.5)):
            with self.subTest(kind=kind):
                game, group = launched(kind)
                while game.tick % 20:
                    step(game)
                # Torpedo locks exactly 3 km from its release point; the bomber starts at its gate.
                distance = 3000 if kind == "torpedo" else 0
                gate_x = group.x + distance
                target_x = gate_x + 1000
                ship = game.ships[1]
                ship.x, ship.y = target_x, group.y
                order = attack(group, target_x, group.y, 1000, 0)
                pulses = 0
                for elapsed in range(1,duration+1):
                    before = group.hp
                    events = step(game,order if elapsed==1 else None)
                    self.assertEqual(group.state,"dive")
                    if elapsed==1:
                        dive, = [e for e in events if e["type"]=="dive"]
                        self.assertEqual((dive["duration"],dive["aa_multiplier"]),(duration,multiplier))
                    self.assertFalse(any(e["type"]=="fire" for e in events))
                    if elapsed % 20:
                        self.assertEqual(group.hp,before)
                    else:
                        pulses += 1
                        km = math.hypot(group.x-ship.x,group.y-ship.y)/1000
                        expected = multiplier * 5*.4/(km+.5)**.7
                        self.assertAlmostEqual(before-group.hp,expected,places=5)
                self.assertEqual(pulses,duration//20)
                self.assertEqual(group.x,gate_x if kind=="torpedo" else target_x)
                fire, = [e for e in step(game) if e["type"]=="fire"]
                self.assertEqual(fire["ammo"],"TORP" if kind=="torpedo" else "HE")

    def test_lethal_last_aa_pulse_suppresses_the_release(self):
        game, group = launched("torpedo")
        while game.tick % 20:
            step(game)
        gate_x = group.x + 3000
        # Move the enemy into AA range for the final pulse only.
        step(game, attack(group,gate_x+1000,group.y,1000,0))
        for _ in range(58):
            step(game)
        self.assertEqual(game.frame()["aircraft"][0]["dive_remaining"],1)
        group.hp = .5
        game.ships[1].x, game.ships[1].y = gate_x,group.y
        events = step(game)
        loss, = [e for e in events if e["type"]=="plane_down"]
        self.assertEqual((loss["count"],group.state,group.hp),(1,"lost",0))
        for _ in range(5):
            self.assertFalse(any(e["type"]=="fire" for e in step(game)))
        self.assertFalse(game.arsenal.shots)

    def test_legacy_fleet_torpedoes_still_drop_immediately_at_the_gate(self):
        for version in (4,5):
            with self.subTest(version=version):
                game,group = launched("torpedo",version)
                events = step(game,attack(group,group.x+1500,group.y,1500,0))
                self.assertFalse(any(e["type"]=="dive" for e in events))
                fire, = [e for e in events if e["type"]=="fire"]
                self.assertEqual((fire["ammo"],group.state,group.payload),("TORP","return",0))


if __name__ == "__main__":
    unittest.main()
