"""Warship's game-space salvos. Distances are metres and times are 20 Hz ticks."""
from dataclasses import dataclass, replace
import math
import random


TICKS_PER_SECOND = 20
MAP_SIZE = 60_000
SHELL_SPEED = 4000
TORPEDO_SPEED = 1000 / 3
BOMB_RELEASE_HEIGHT = 100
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
    overpen_ratio: int = 5
    ap_armor_factor: int = 1
    torpedo_speed: float = 0
    he_floor: float = 0.0
    arming_distance: int = 0


SMALL = Weapon("small", 15_000, 4 * TICKS_PER_SECOND, 3, 6, 1)
MEDIUM = Weapon("medium", 25_000, 15 * TICKS_PER_SECOND, 5, 12, 2)
HEAVY = Weapon("heavy", 30_000, 30 * TICKS_PER_SECOND, 8, 18, 3)
TORPEDO = Weapon("torpedo", 40_000, 50 * TICKS_PER_SECOND, torpedo_speed=TORPEDO_SPEED)
BOMB = Weapon("bomb", 0, 0, he=12)
V6_HE_FLOOR = 0.10
V6_BOMB = replace(BOMB, he_floor=V6_HE_FLOOR)

# V6 guns use the armor on the target's actual blueprint, including custom
# designs. Heavy AP can fuse on cruiser plating; lighter AP loses more to armor.
V6_GUNS = {
    SMALL: replace(SMALL, ap_armor_factor=2, he_floor=V6_HE_FLOOR),
    MEDIUM: replace(MEDIUM, ap_armor_factor=2, he_floor=V6_HE_FLOOR),
    HEAVY: replace(HEAVY, overpen_ratio=12, he_floor=V6_HE_FLOOR),
}
V6_SURFACE_TORPEDO = replace(TORPEDO, torpedo_speed=760)
V6_AIR_TORPEDO = replace(TORPEDO, arming_distance=400)
V6_SURFACE_WEAPONS = {**V6_GUNS, TORPEDO: V6_SURFACE_TORPEDO}

# Each entry is one independently reloading, addressable mount and its barrel count.
LOADOUTS = {
    "dd": [(TORPEDO, 5)] * 3 + [(SMALL, 1)] * 2,
    "ca": [(MEDIUM, 3)] * 4 + [(TORPEDO, 5)],
    "bb": [(HEAVY, 3)] * 3 + [(SMALL, 3)],
    "cve": [],
    "cv": [],
}


def _damage(weapon, ammo, distance, ship):
    if ammo == "TORP":
        return round(0.25 * ship.max_hp, 6)
    if ammo == "HE":
        return round(max(weapon.he * weapon.he_floor, weapon.he - ship.armor), 6)
    # Test overpenetration *after* the loss at each full 30% range.
    power = weapon.ap - math.floor(distance * 10 / (3 * weapon.range))
    if power > weapon.overpen_ratio * ship.armor:
        return weapon.overpenetration
    return max(0, round(power - weapon.ap_armor_factor * ship.armor, 6))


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
    group: int = -1     # carrier hangar slot; -1 for surface mounts

    def state(self, tick):
        """Return x,y,z,vx,vy,vz at tick. Velocity is in metres/second."""
        u = min(1.0, max(0.0, (tick - self.fired) / self.span))
        if self.weapon.kind == "bomb":
            # Short game animation from the diving group to its locked water tile.
            rate = TICKS_PER_SECOND / self.span
            return (self.x0 + self.dx*u, self.y0 + self.dy*u, BOMB_RELEASE_HEIGHT*(1-u*u),
                    self.dx*rate, self.dy*rate, -2*BOMB_RELEASE_HEIGHT*u*rate)
        if self.weapon.kind == "torpedo":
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


def _edge_fraction(x, y, dx, dy, map_size):
    """First crossing of the playable square along this segment, if any."""
    contacts = []
    for start, delta in ((x, dx), (y, dy)):
        end = start + delta
        if end < 0 or end > map_size:
            edge = 0 if end < 0 else map_size
            contacts.append(max(0, (edge - start) / delta) if delta else 0)
    return min(contacts, default=None)


def _torpedo_impact(shot, tick, targets, islands, fraction, map_size, hit_scale):
    """Sweep the last segment against islands and the simultaneously moving hull."""
    x, y = shot.state(tick - 1)[:2]
    end_x, end_y = shot.state(tick)[:2]
    dx, dy = end_x - x, end_y - y
    contacts = []
    for island in islands:
        t = _contact(x - island.x, y - island.y, dx, dy, island.radius)
        if t is not None:
            contacts.append((t, "island", -1))
    for target in targets:
        t = _contact(x - target.prev_x, y - target.prev_y,
                     dx - (target.x - target.prev_x) * fraction,
                     dy - (target.y - target.prev_y) * fraction, target.radius * hit_scale)
        if t is not None:
            contacts.append((t, "ship", target.seat))
    edge = _edge_fraction(x, y, dx, dy, map_size)
    if edge is not None:
        contacts.append((edge, "edge", -1))
    if not contacts:
        return None
    t, reason, seat = min(contacts)
    return reason, seat, x + t * dx, y + t * dy


class Arsenal:
    def __init__(self, kinds, seed=1, teams=None, map_size=MAP_SIZE, loadouts=None, hit_scale=1.0,
                 bomb=BOMB, air_torpedo=TORPEDO):
        self.racks = [LOADOUTS[kind] for kind in kinds] if loadouts is None else list(loadouts)
        self.teams = tuple(range(len(self.racks))) if teams is None else tuple(teams)
        if len(self.racks) != len(kinds) or len(self.teams) != len(kinds) or map_size <= 0:
            raise ValueError("Expected one team and loadout per seat and a positive map size")
        if type(hit_scale) not in (float, int) or not math.isfinite(hit_scale) or hit_scale <= 0:
            raise ValueError("hit_scale must be a positive finite number")
        self.map_size = map_size
        self.hit_scale = hit_scale
        self.bomb = bomb
        self.air_torpedo = air_torpedo
        # The other seat's firing rate and the tiebreak never consume this stream.
        self.scatter = [random.Random(f"warship/scatter/{seed}/{seat}") for seat in range(len(self.racks))]
        self.ready_at = [[0] * len(rack) for rack in self.racks]
        self.shots = []
        self._projectile_views = None
        self.next_id = 0
        self.tick = 0
        self.events = []

    def mounts(self, seat, tick):
        return [dict(id=i, kind=weapon.kind, barrels=barrels, range=weapon.range,
                     reload=weapon.reload, remaining=max(0, self.ready_at[seat][i] - tick))
                for i, (weapon, barrels) in enumerate(self.racks[seat])]

    def projectiles(self):
        # Seats and the replay see the same trajectories at this boundary.
        # Calculate them once; callers still receive independent observations.
        if self._projectile_views is None:
            views = []
            for shot in self.shots:
                x, y, z, vx, vy, vz = map(round, shot.state(self.tick))
                views.append(dict(id=shot.id, owner=shot.owner, kind=shot.weapon.kind,
                                  ammo=shot.ammo, x=x, y=y, z=z, vx=vx, vy=vy, vz=vz))
            self._projectile_views = views
        return [p.copy() for p in self._projectile_views]

    def airdrop(self, tick, seat, group_id, kind, x, y, target_x, target_y, drop_heading):
        """Release the single payload of an attacking squadron. AA/losses are handled by Aviation."""
        if kind == "torpedo":
            weapon, ammo = self.air_torpedo, "TORP"
            angle = math.radians(drop_heading)
            dx, dy = weapon.range*math.cos(angle), weapon.range*math.sin(angle)
            span = weapon.range / weapon.torpedo_speed * TICKS_PER_SECOND
        elif kind == "bomber":
            weapon, ammo = self.bomb, "HE"
            dx, dy = target_x-x, target_y-y
            span = TICKS_PER_SECOND / 4
        else:
            raise ValueError("Only bomber and torpedo squadrons carry a payload")
        self.shots.append(Shot(self.next_id, seat, -1, weapon, ammo, tick, x, y,
                               dx, dy, span, math.hypot(dx,dy), group_id))
        self._projectile_views = None
        self.events.append(dict(type="fire", owner=seat, weapon=-1, group=group_id,
                                id=self.next_id, ammo=ammo, kind=weapon.kind, count=1,
                                x=round(x), y=round(y), aim_x=target_x, aim_y=target_y))
        self.next_id += 1

    def fire(self, tick, seat, ship, weapon, ammo, target_x, target_y):
        """Execute a delayed order. Rejected orders never consume the mount's reload."""
        if ship.hp <= 0 or not 0 <= weapon < len(self.racks[seat]) or tick < self.ready_at[seat][weapon]:
            return
        spec, barrels = self.racks[seat][weapon]
        torpedo = spec.kind == "torpedo"
        if ammo not in (("TORP",) if torpedo else ("HE", "AP")):
            return
        if not (0 <= target_x <= self.map_size and 0 <= target_y <= self.map_size):
            return
        dx, dy = target_x - ship.x, target_y - ship.y
        distance = math.hypot(dx, dy)
        if distance == 0 or (not torpedo and distance > spec.range):
            return

        self.ready_at[seat][weapon] = tick + spec.reload
        self._projectile_views = None
        self.events.append(dict(type="fire", owner=seat, weapon=weapon, ammo=ammo,
                                kind=spec.kind, x=ship.x, y=ship.y, count=barrels,
                                aim_x=target_x, aim_y=target_y))
        for index in range(barrels):
            lateral = index - (barrels - 1) / 2
            x0, y0 = ship.x, ship.y
            if torpedo:
                # Fixed, symmetric fan. Each track keeps its own initial direction.
                angle = math.atan2(dy, dx) + math.radians(1.5 * lateral)
                travel_x, travel_y = spec.range * math.cos(angle), spec.range * math.sin(angle)
                span = spec.range / spec.torpedo_speed * TICKS_PER_SECOND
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
        self._projectile_views = None
        events, self.events = self.events, []
        damage = [0] * len(ships)
        targets = {team: [s for s in ships if s.hp > 0 and self.teams[s.seat] != team]
                   for team in set(self.teams)} if self.shots else {}
        airborne = []
        for shot in self.shots:
            landing = shot.fired + shot.span
            fraction = min(1.0, landing - (tick - 1))
            impact = None
            opponents = targets[self.teams[shot.owner]]
            if shot.weapon.kind == "torpedo":
                impact = _torpedo_impact(shot, tick, opponents, islands, fraction, self.map_size, self.hit_scale)
            elif not (0 <= shot.x0 + shot.dx <= self.map_size and 0 <= shot.y0 + shot.dy <= self.map_size):
                # A sampled miss can land off the map. It splashes at the edge
                # rather than accumulating hits on a target that hugs the border.
                x, y = shot.state(tick - 1)[:2]
                end_x, end_y = shot.state(tick)[:2]
                edge = _edge_fraction(x, y, end_x - x, end_y - y, self.map_size)
                if edge is not None:
                    impact = "edge", -1, x + edge * (end_x - x), y + edge * (end_y - y)
            if impact is None and tick < landing:
                airborne.append(shot)
                continue
            if impact is None:
                x, y = shot.state(tick)[:2]
                if any(math.hypot(x - i.x, y - i.y) <= i.radius for i in islands):
                    impact = "island", -1, x, y
                else:
                    impact = "range" if shot.weapon.kind == "torpedo" else "water", -1, x, y
                    for target in opponents:
                        tx = target.prev_x + (target.x - target.prev_x) * fraction
                        ty = target.prev_y + (target.y - target.prev_y) * fraction
                        if math.hypot(tx - x, ty - y) <= target.radius * self.hit_scale:
                            impact = "ship", target.seat, x, y
                            break
            reason, seat, x, y = impact
            if seat >= 0 and shot.weapon.arming_distance:
                travelled = math.hypot(x-shot.x0, y-shot.y0)
                if travelled + 1e-8 < shot.weapon.arming_distance:
                    reason, seat = "unarmed", -1
            event = dict(id=shot.id, owner=shot.owner, weapon=shot.mount, kind=shot.weapon.kind,
                         ammo=shot.ammo, x=round(x), y=round(y))
            if shot.group >= 0:
                event["group"] = shot.group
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
