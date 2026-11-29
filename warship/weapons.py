"""Warship's game-space salvos. Distances are metres and times are 20 Hz ticks."""
from dataclasses import dataclass
import math
import random


TICKS_PER_SECOND = 20
MAP_SIZE = 60_000
SHELL_SPEED = 4000
TORPEDO_SPEED = 1000 / 3
# At full range one standard deviation spans one DD collision radius.
# This is a game balance scale shared by all guns.
FULL_RANGE_SIGMA = 400


@dataclass(frozen=True)
class Weapon:
    kind: str
    range: int
    reload: int
    he: int = 0
    ap: int = 0
    overpenetration: int = 0


SMALL = Weapon("small", 15_000, 4 * TICKS_PER_SECOND, 3, 6, 1)
MEDIUM = Weapon("medium", 25_000, 15 * TICKS_PER_SECOND, 5, 12, 2)
HEAVY = Weapon("heavy", 30_000, 30 * TICKS_PER_SECOND, 8, 18, 3)
TORPEDO = Weapon("torpedo", 40_000, 50 * TICKS_PER_SECOND)

# Each entry is one independently reloading, addressable mount and its barrel count.
LOADOUTS = {
    "dd": [(TORPEDO, 5)] * 3 + [(SMALL, 1)] * 2,
    "ca": [(MEDIUM, 3)] * 4 + [(TORPEDO, 5)],
    "bb": [(HEAVY, 3)] * 3 + [(SMALL, 3)],
}


def _damage(weapon, ammo, distance, ship):
    if ammo == "TORP":
        return 0.4 * ship.max_hp
    if ammo == "HE":
        return max(0, weapon.he - ship.armor)
    # Test overpenetration *after* the loss at each full 30% range.
    power = weapon.ap - math.floor(distance * 10 / (3 * weapon.range))
    if power > 5 * ship.armor:
        return weapon.overpenetration
    return max(0, power - ship.armor)


# A quadratic height curve is drawn over eased horizontal progress.
# The initial velocity vector has length 4000; easing slows the shot down.
ARC_HEIGHT = 0.08       # apex as a fraction of horizontal travel
EASING = 0.20
SHELL_HORIZONTAL_SPEED = SHELL_SPEED / math.hypot(1, 4 * ARC_HEIGHT)


@dataclass
class Shot:
    id: int
    owner: int
    mount: int
    weapon: Weapon
    ammo: str
    fired: int
    x0: float
    y0: float
    dx: float           # full displacement to the end of the flight
    dy: float
    span: float         # duration in simulation ticks, including fractional last tick
    distance: float     # horizontal travel to the sampled impact, used for AP falloff

    def state(self, tick):
        """Return x,y,z,vx,vy,vz at tick. Velocity is in metres/second."""
        u = min(1.0, max(0.0, (tick - self.fired) / self.span))
        if self.weapon == TORPEDO:
            rate = TICKS_PER_SECOND / self.span
            return (self.x0 + self.dx * u, self.y0 + self.dy * u, 0,
                    self.dx * rate, self.dy * rate, 0)
        progress = u * (1 + EASING * (1 - u))
        rate = (1 + EASING * (1 - 2 * u)) * TICKS_PER_SECOND / self.span
        height_scale = 4 * ARC_HEIGHT * math.hypot(self.dx, self.dy)
        return (self.x0 + self.dx * progress, self.y0 + self.dy * progress,
                height_scale * progress * (1 - progress),
                self.dx * rate, self.dy * rate, height_scale * (1 - 2 * progress) * rate)


def _contact(x, y, dx, dy, radius):
    """First fraction along a relative movement segment touching a circle."""
    c = x * x + y * y - radius * radius
    if c <= 0:
        return 0.0
    a = dx * dx + dy * dy
    b = x * dx + y * dy
    if a == 0 or b >= 0:
        return None
    discriminant = b * b - a * c
    if discriminant < 0:
        return None
    t = c / (-b + math.sqrt(discriminant))
    return t if t <= 1 else None


def _edge_fraction(x, y, dx, dy):
    """First crossing of the playable square along this segment, if any."""
    contacts = []
    for start, delta in ((x, dx), (y, dy)):
        end = start + delta
        if end < 0 or end > MAP_SIZE:
            edge = 0 if end < 0 else MAP_SIZE
            contacts.append(max(0, (edge - start) / delta))
    return min(contacts, default=None)


def _torpedo_impact(shot, tick, ships, islands, fraction):
    """Sweep the last segment against islands and the simultaneously moving hull."""
    x, y = shot.state(tick - 1)[:2]
    end_x, end_y = shot.state(tick)[:2]
    dx, dy = end_x - x, end_y - y
    contacts = []
    for island in islands:
        t = _contact(x - island.x, y - island.y, dx, dy, island.radius)
        if t is not None:
            contacts.append((t, "island", -1))
    target = ships[1 - shot.owner]
    t = _contact(x - target.prev_x, y - target.prev_y,
                 dx - (target.x - target.prev_x) * fraction,
                 dy - (target.y - target.prev_y) * fraction, target.radius)
    if t is not None:
        contacts.append((t, "ship", target.seat))
    edge = _edge_fraction(x, y, dx, dy)
    if edge is not None:
        contacts.append((edge, "edge", -1))
    if not contacts:
        return None
    t, reason, seat = min(contacts)
    return reason, seat, x + t * dx, y + t * dy


class Arsenal:
    def __init__(self, kinds, seed=1):
        self.racks = [LOADOUTS[kind] for kind in kinds]
        # The other seat's firing rate and the tiebreak never consume this stream.
        self.scatter = [random.Random(f"warship/scatter/{seed}/{seat}") for seat in range(2)]
        self.ready_at = [[0] * len(rack) for rack in self.racks]
        self.shots = []
        self.next_id = 0
        self.tick = 0
        self.events = []

    def mounts(self, seat, tick):
        return [dict(id=i, kind=weapon.kind, barrels=barrels, range=weapon.range,
                     reload=weapon.reload, remaining=max(0, self.ready_at[seat][i] - tick))
                for i, (weapon, barrels) in enumerate(self.racks[seat])]

    def projectiles(self):
        result = []
        for shot in self.shots:
            x, y, z, vx, vy, vz = map(round, shot.state(self.tick))
            result.append(dict(id=shot.id, owner=shot.owner, kind=shot.weapon.kind,
                               ammo=shot.ammo, x=x, y=y, z=z, vx=vx, vy=vy, vz=vz))
        return result

    def fire(self, tick, seat, ship, weapon, ammo, target_x, target_y):
        """Execute a delayed order. Rejected orders never consume the mount's reload."""
        if not 0 <= weapon < len(self.racks[seat]) or tick < self.ready_at[seat][weapon]:
            return
        spec, barrels = self.racks[seat][weapon]
        if ammo not in (("TORP",) if spec == TORPEDO else ("HE", "AP")):
            return
        if not (0 <= target_x <= MAP_SIZE and 0 <= target_y <= MAP_SIZE):
            return
        dx, dy = target_x - ship.x, target_y - ship.y
        distance = math.hypot(dx, dy)
        if distance == 0 or (spec != TORPEDO and distance > spec.range):
            return

        self.ready_at[seat][weapon] = tick + spec.reload
        self.events.append(dict(type="fire", owner=seat, weapon=weapon, ammo=ammo,
                                kind=spec.kind, x=ship.x, y=ship.y, count=barrels,
                                aim_x=target_x, aim_y=target_y))
        for index in range(barrels):
            lateral = index - (barrels - 1) / 2
            x0, y0 = ship.x, ship.y
            if spec == TORPEDO:
                # Fixed, symmetric fan. Each track keeps its own initial direction.
                angle = math.atan2(dy, dx) + math.radians(1.5 * lateral)
                travel_x, travel_y = spec.range * math.cos(angle), spec.range * math.sin(angle)
                span = spec.range / TORPEDO_SPEED * TICKS_PER_SECOND
            else:
                offset = 12 * lateral
                x0 -= dy / distance * offset
                y0 += dx / distance * offset
                sigma = FULL_RANGE_SIGMA * distance / spec.range
                rng = self.scatter[seat]
                travel_x = round(rng.gauss(target_x, sigma)) - x0
                travel_y = round(rng.gauss(target_y, sigma)) - y0
                span = max(1e-9, math.hypot(travel_x, travel_y) * (1 + EASING)
                           / SHELL_HORIZONTAL_SPEED * TICKS_PER_SECOND)
            self.shots.append(Shot(self.next_id, seat, weapon, spec, ammo, tick,
                                   x0, y0, travel_x, travel_y, span, math.hypot(travel_x, travel_y)))
            self.next_id += 1

    def advance(self, tick, ships, islands):
        """Advance from tick-1 to tick, then apply all hits simultaneously."""
        self.tick = tick
        events, self.events = self.events, []
        damage = [0, 0]
        airborne = []
        for shot in self.shots:
            landing = shot.fired + shot.span
            fraction = min(1.0, landing - (tick - 1))
            impact = None
            if shot.weapon == TORPEDO:
                impact = _torpedo_impact(shot, tick, ships, islands, fraction)
            elif not (0 <= shot.x0 + shot.dx <= MAP_SIZE and 0 <= shot.y0 + shot.dy <= MAP_SIZE):
                # A sampled miss can land off the map. It splashes at the edge
                # rather than accumulating hits on a target that hugs the border.
                x, y = shot.state(tick - 1)[:2]
                end_x, end_y = shot.state(tick)[:2]
                edge = _edge_fraction(x, y, end_x - x, end_y - y)
                if edge is not None:
                    impact = "edge", -1, x + edge * (end_x - x), y + edge * (end_y - y)
            if impact is None and tick < landing:
                airborne.append(shot)
                continue
            if impact is None:
                x, y = shot.state(tick)[:2]
                target = ships[1 - shot.owner]
                tx = target.prev_x + (target.x - target.prev_x) * fraction
                ty = target.prev_y + (target.y - target.prev_y) * fraction
                if any(math.hypot(x - i.x, y - i.y) <= i.radius for i in islands):
                    impact = "island", -1, x, y
                elif math.hypot(tx - x, ty - y) <= target.radius:
                    impact = "ship", target.seat, x, y
                else:
                    impact = "range" if shot.weapon == TORPEDO else "water", -1, x, y
            reason, seat, x, y = impact
            event = dict(id=shot.id, owner=shot.owner, weapon=shot.mount, kind=shot.weapon.kind,
                         ammo=shot.ammo, x=round(x), y=round(y))
            if seat >= 0:
                hp_loss = _damage(shot.weapon, shot.ammo, shot.distance, ships[seat])
                damage[seat] += hp_loss
                event.update(type="hit", target=seat, damage=hp_loss)
            else:
                event.update(type="splash", reason=reason)
            events.append(event)
        self.shots = airborne
        for seat, ship in enumerate(ships):
            ship.hp = max(0, ship.hp - damage[seat])
        return events
