"""Fixed-step, two-seat Warship referee. World distances are integer metres."""

from collections import deque
from dataclasses import asdict, dataclass, replace
from math import cos, hypot, radians, sin
from random import Random

if __package__:
    from .aviation import AIR_DETECTION, V6_VISION_DIVISOR, Aviation
    from .weapons import Arsenal, MAP_SIZE as SIZE, TICKS_PER_SECOND as HZ
else:
    from aviation import AIR_DETECTION, V6_VISION_DIVISOR, Aviation
    from weapons import Arsenal, MAP_SIZE as SIZE, TICKS_PER_SECOND as HZ


DT = 1 / HZ
CENTER = SIZE // 2
MAX_TICKS = 180 * HZ
MAX_INSET = (SIZE - 6_000) // 2


@dataclass(frozen=True)
class Hull:
    hp: float
    armor: float
    radius: int
    delay: int
    throttle_rate: float
    rudder_rate: float
    mass: float         # Relative game units.
    cruise: float       # Equilibrium speed under full thrust and quadratic drag.
    drive: float        # Rated thrust in relative mass × metres / second².
    turn_rate: float    # Degrees/second at cruise and full rudder.
    search: int
    signature: float


HULLS = {
    "dd": Hull(40, 1, 400, 10, 50, 45, 1, 1_000, 125, 26, 30_000, 0.70),
    "ca": Hull(100, 2, 550, 20, 25, 20, 3, 800, 1200/7, 17, 37_000, 0.85),
    "bb": Hull(170, 4, 700, 40, 15, 10, 7, 640, 2240/11, 11, 45_000, 1.00),
}
HULLS["cve"] = replace(HULLS["ca"], hp=70, armor=1)
HULLS["cv"] = replace(HULLS["bb"], hp=120, armor=2)

# Base stats before the sixth-edition equipment-share modifiers.
# Keep HULLS as the five historical hulls used by V3–V5.
HULLS_V6 = {kind: replace(hull, search=hull.search // V6_VISION_DIVISOR) for kind, hull in {
    **HULLS,
    "bb": replace(HULLS["bb"], hp=215),
    "cl": Hull(70, 1.5, 500, 15, 36, 32, 2, 900, 150, 21, 34_000, 0.78),
    "bc": Hull(135, 3, 630, 30, 20, 15, 5, 760, 195, 14, 41_000, 0.93),
}.items()}


@dataclass(frozen=True)
class Island:
    x: int
    y: int
    radius: int


@dataclass(frozen=True)
class Spawn:
    x: int
    y: int
    heading: int


@dataclass(frozen=True)
class SeaMap:
    name: str
    title: str
    spawns: tuple
    islands: tuple


def paired_map(name, title, spawn, rocks):
    """A half-turn of the fixed layout gives seat 1 the same approach geometry."""
    x, y, heading = spawn
    islands = []
    for x0, y0, radius in rocks:
        islands.extend((Island(x0, y0, radius), Island(SIZE-x0, SIZE-y0, radius)))
    return SeaMap(name, title, (Spawn(x, y, heading), Spawn(SIZE-x, SIZE-y, (heading+180) % 360)),
                  tuple(islands))


MAPS = {
    m.name: m for m in (
        paired_map("strait", "双礁海峡", (5_000, 30_000, 0), (
            (21_000, 23_000, 2_700), (28_000, 35_000, 2_000),
            (16_000, 41_000, 3_700), (12_000, 15_000, 2_600))),
        paired_map("atoll", "环礁水道", (10_000, 15_000, 37), (
            (21_600, 30_000, 2_100), (28_800, 21_300, 2_400),
            (24_000, 36_000, 1_600), (12_600, 43_800, 2_500),
            (18_300, 14_100, 1_900))),
        paired_map("narrows", "斜门群岛", (6_000, 37_000, 344), (
            (19_800, 27_900, 3_600), (25_800, 36_000, 2_500),
            (19_200, 43_800, 1_800), (11_400, 22_200, 2_700),
            (27_000, 19_200, 1_700))),
    )
}


def segment_hits_circle(x0, y0, x1, y1, cx, cy, radius):
    """Squared distance from the disk centre to the closest point of a segment."""
    dx, dy = x1 - x0, y1 - y0
    length2 = dx * dx + dy * dy
    t = max(0, min(1, ((cx-x0) * dx + (cy-y0) * dy) / length2)) if length2 else 0
    return (x0 + dx*t - cx)**2 + (y0 + dy*t - cy)**2 <= radius**2


def approach(value, target, step):
    return value + max(-step, min(step, target - value))


class Ship:
    def __init__(self, seat, kind, spawn, hull=None):
        self.seat, self.kind = seat, kind
        self.hull = HULLS_V6[kind] if hull is None else hull
        self.hp = self.max_hp = self.hull.hp
        self.armor, self.radius = self.hull.armor, self.hull.radius
        self.x = self.prev_x = spawn.x
        self.y = self.prev_y = spawn.y
        self.heading = float(spawn.heading)
        self.vx = self.vy = 0.0
        self.throttle = self.rudder = 0.0
        # Carry fractional displacement between ticks without moving the world off its metre grid.
        self.carry_x = self.carry_y = 0.0

    def snapshot(self):
        return {
            "seat": self.seat, "kind": self.kind, "x": self.x, "y": self.y,
            "vx": round(self.vx, 3), "vy": round(self.vy, 3),
            "heading": round(self.heading, 4) % 360,
            "throttle": round(self.throttle, 3), "rudder": round(self.rudder, 3),
            "hp": round(self.hp, 6), "max_hp": self.max_hp,
            "armor": self.armor, "radius": self.radius,
        }

    def move(self, throttle, rudder, islands, map_size=SIZE):
        hull = self.hull
        self.prev_x, self.prev_y = self.x, self.y
        self.throttle = approach(self.throttle, max(-100, min(100, throttle)), hull.throttle_rate * DT)
        self.rudder = approach(self.rudder, max(-45, min(45, rudder)), hull.rudder_rate * DT)

        # Rudder authority follows signed forward speed: reversing changes the turn direction.
        angle = radians(self.heading)
        forward = self.vx * cos(angle) + self.vy * sin(angle)
        self.heading = (self.heading + DT * hull.turn_rate * self.rudder / 45 * forward / hull.cruise) % 360
        fx, fy = cos(radians(self.heading)), sin(radians(self.heading))
        thrust = hull.drive * self.throttle / 100
        drag = hull.drive / hull.cruise**2 * hypot(self.vx, self.vy)
        slip = -self.vx * fy + self.vy * fx
        # Sideways drift decays faster than forward motion.
        side_drag = 2 * hull.drive / hull.cruise * slip
        self.vx += DT * (thrust * fx - drag * self.vx + fy * side_drag) / hull.mass
        self.vy += DT * (thrust * fy - drag * self.vy - fx * side_drag) / hull.mass
        dx = self.vx * DT + self.carry_x
        dy = self.vy * DT + self.carry_y
        self.carry_x, self.carry_y = dx - round(dx), dy - round(dy)
        self.x += round(dx)
        self.y += round(dy)
        r = self.radius
        if (not (r <= self.x <= map_size-r and r <= self.y <= map_size-r)
                or any(segment_hits_circle(self.prev_x, self.prev_y, self.x, self.y,
                                           island.x, island.y, island.radius+r) for island in islands)):
            self.stop_at_previous_position()

    def stop_at_previous_position(self):
        self.x, self.y = self.prev_x, self.prev_y
        self.vx = self.vy = self.carry_x = self.carry_y = 0.0


class Game:
    def __init__(self, map_name="strait", kinds=("dd", "ca"), seed=1):
        if map_name not in MAPS:
            raise ValueError("Unknown map: " + str(map_name))
        if len(kinds) != 2 or any(kind not in HULLS for kind in kinds):
            raise ValueError("Choose two ship classes from " + ", ".join(HULLS))
        self.map = MAPS[map_name]
        self.seed = seed
        self.lot_winner = Random(seed).randrange(2)
        self.ships = [Ship(i, k, self.map.spawns[i], HULLS[k]) for i, k in enumerate(kinds)]
        self.detection = tuple(round(observer.hull.search * self.ships[1-i].hull.signature)
                               for i, observer in enumerate(self.ships))
        self.arsenal = Arsenal(tuple(kinds), seed=seed)
        self.aviation = Aviation(kinds)
        self.tick = 0
        self.result = None
        self.events = []
        # Each FIFO stores entire commands, including weapon choice and aim point.
        self.orders = [deque([{}] * s.hull.delay) for s in self.ships]
        self.visible = [False, False]
        self.last_seen = [-1, -1]
        self.contacts = [None, None]
        self.update_contacts()

    @property
    def zone(self):
        return MAX_INSET * self.tick // MAX_TICKS

    def metadata(self):
        return {
            "rules_version": 3, "air_detection": AIR_DETECTION,
            "map": {"name": self.map.name, "title": self.map.title, "size": SIZE,
                    "islands": [asdict(i) for i in self.map.islands],
                    "spawns": [asdict(s) for s in self.map.spawns]},
            "hz": HZ, "max_ticks": MAX_TICKS, "kinds": [s.kind for s in self.ships], "seed": self.seed,
            "detection": list(self.detection),
        }

    def update_contacts(self):
        a, b = self.ships
        distance2 = (b.x-a.x)**2 + (b.y-a.y)**2
        clear = not any(segment_hits_circle(a.x, a.y, b.x, b.y, island.x, island.y, island.radius)
                        for island in self.map.islands)
        for seat, detection in enumerate(self.detection):
            target = self.ships[1-seat]
            self.visible[seat] = (clear and distance2 <= detection**2) or self.aviation.spots(seat, target)
            if self.visible[seat]:
                self.last_seen[seat] = self.tick
                self.contacts[seat] = target.snapshot()

    def observe(self, seat):
        if seat not in (0, 1):
            raise ValueError("Seat must be 0 or 1")
        return {
            "tick": self.tick, "zone": self.zone, "self": self.ships[seat].snapshot(),
            "enemy": self.contacts[seat].copy() if self.contacts[seat] is not None else None,
            "visible": self.visible[seat], "last_seen": self.last_seen[seat],
            "mounts": self.arsenal.mounts(seat, self.tick), "projectiles": self.arsenal.projectiles(),
            "hangar": self.aviation.hangar(seat), "launch_cd": self.aviation.launch_cd(seat, self.tick),
            "aircraft": self.aviation.aircraft(),
        }

    def frame(self):
        return {
            "tick": self.tick, "zone": self.zone, "ships": [s.snapshot() for s in self.ships],
            "visible": self.visible.copy(), "last_seen": self.last_seen.copy(),
            "ghosts": [c.copy() if c is not None and not v else None for c, v in zip(self.contacts, self.visible)],
            "projectiles": self.arsenal.projectiles(), "events": self.events.copy(),
            "aircraft": self.aviation.aircraft(), "hangars": [self.aviation.hangar(i) for i in (0, 1)],
            "launch_cd": [self.aviation.launch_cd(i, self.tick) for i in (0, 1)],
        }

    def step(self, actions):
        if self.result is not None:
            raise ValueError("Match already finished")
        if len(actions) != 2:
            raise ValueError("One command per seat is required")
        applied = []
        for seat, order in enumerate(actions):
            self.orders[seat].append(dict(order))
            applied.append(self.orders[seat].popleft())
        self.events = self.aviation.begin_tick(self.tick, self.ships, applied, actions, self.arsenal)
        # Both shots originate at this boundary, before either ship moves or takes damage.
        for seat, cmd in enumerate(applied):
            weapon = cmd.get("weapon", -1)
            if weapon >= 0:
                self.arsenal.fire(self.tick, seat, self.ships[seat], weapon, cmd.get("ammo", "HE"),
                                  cmd.get("target_x", 0), cmd.get("target_y", 0))
        for ship, cmd in zip(self.ships, applied):
            ship.move(cmd.get("throttle", 0), cmd.get("rudder", 0), self.map.islands)
        a, b = self.ships
        # In relative coordinates this is a swept circle, independent of seat update order.
        if segment_hits_circle(a.prev_x-b.prev_x, a.prev_y-b.prev_y, a.x-b.x, a.y-b.y,
                               0, 0, a.radius+b.radius):
            for ship in self.ships:
                ship.stop_at_previous_position()

        self.tick += 1
        self.events.extend(self.aviation.advance(self.tick, self.ships))
        self.events.extend(self.arsenal.advance(self.tick, self.ships, self.map.islands))
        lo, hi = self.zone, SIZE-self.zone
        for ship in self.ships:
            if ship.hp > 0 and not (lo <= ship.x <= hi and lo <= ship.y <= hi):
                damage = min(ship.hp, ship.max_hp * 0.02 * DT)
                ship.hp -= damage
                self.events.append({"type": "storm", "target": ship.seat, "damage": round(damage, 6),
                                    "x": ship.x, "y": ship.y})
            ship.hp = max(0, round(ship.hp, 6))
            if ship.hp == 0:
                self.events.append({"type": "sink", "target": ship.seat, "x": ship.x, "y": ship.y})
        self.update_contacts()
        self.judge()

    def finish(self, winner, reason):
        self.result = {"winner": winner, "reason": reason, "tick": self.tick}

    def forfeit(self, losers):
        if self.result is not None:
            raise ValueError("Match already finished")
        seats = set(losers)
        if not seats or not seats <= {0, 1}:
            raise ValueError("Expected one or both forfeiting seats")
        self.finish(-1 if len(seats) == 2 else 1 - next(iter(seats)), "forfeit")

    def judge(self):
        a, b = self.ships
        if a.hp == 0 and b.hp == 0:
            self.judge_by_position("mutual_sink")
        elif a.hp == 0 or b.hp == 0:
            self.finish(1 if a.hp == 0 else 0, "sunk")
        elif self.tick >= MAX_TICKS:
            # Cross-multiply integer micro-HP to compare proportions without float tie bias.
            health = round(a.hp * 1_000_000) * b.max_hp - round(b.hp * 1_000_000) * a.max_hp
            if health:
                self.finish(0 if health > 0 else 1, "time_hp")
            else:
                self.judge_by_position("time")

    def judge_by_position(self, reason):
        distance = [(s.x-CENTER)**2 + (s.y-CENTER)**2 for s in self.ships]
        if distance[0] != distance[1]:
            self.finish(0 if distance[0] < distance[1] else 1, reason + "_center")
        else:
            self.finish(self.lot_winner, reason + "_draw_lots")
