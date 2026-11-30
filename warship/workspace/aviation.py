"""Carrier decks, air groups and once-per-second area damage in the Warship game."""
from collections import deque
from dataclasses import dataclass
import math

if __package__:
    from .weapons import BOMB_RELEASE_HEIGHT, MAP_SIZE, TICKS_PER_SECOND as HZ
else:
    from weapons import BOMB_RELEASE_HEIGHT, MAP_SIZE, TICKS_PER_SECOND as HZ


LAUNCH_CD = 10 * HZ
CV_LAUNCH_CD = LAUNCH_CD
AA_BASE = 5
AIR_DETECTION = 8_000
FLEET_SHIP_SPOTTING = 4_000
V6_VISION_DIVISOR = 4
V6_AIRCRAFT_SIGHT_MULTIPLIER = 3
FIGHTER_AMMO = 30
SHIP_AA = {"dd": 0.1, "ca": 0.3, "bb": 0.4, "cve": 0.05, "cv": 0.1, "cl": 0.20, "bc": 0.35}
AIR_SPEED = {"fighter": 5_000, "bomber": 4_000, "torpedo": 4_000}
AIR_KINDS = ("fighter", "bomber", "torpedo")
FLIGHT_HEIGHT = 800
DIVE_TICKS = HZ
TORPEDO_DIVE_TICKS = 3 * HZ
TORPEDO_APPROACH_RADIUS = 3_000
GATE_RADIUS = 200
PILOT_TURN_RATE = 120  # degrees/second at full rudder


@dataclass
class Group:
    owner: int
    id: int
    kind: str
    hp: float = 30.0
    state: str = "ready"
    x: int = 0
    y: int = 0
    z: int = FLIGHT_HEIGHT
    vx: float = 0.0
    vy: float = 0.0
    heading: float = 0.0
    throttle: int = 0
    rudder: int = 0
    payload: int = 0
    goal: tuple = (0, 0)
    aim: tuple = (0, 0)
    drop_heading: float = 0.0
    dive_start: tuple = (0, 0)
    dive_elapsed: int = 0
    map_size: int = MAP_SIZE
    fleet: bool = False
    ammo: int = 0
    waiting_to_land: bool = False

    @property
    def airborne(self):
        return self.state not in ("ready", "lost")

    @property
    def count(self):
        return math.ceil(self.hp / 5)

    @property
    def dive_ticks(self):
        return TORPEDO_DIVE_TICKS if self.kind == "torpedo" else DIVE_TICKS

    @property
    def dive_aa_multiplier(self):
        return 2.0 if self.kind == "torpedo" else 1.5

    def event(self, event_type, **fields):
        return dict(type=event_type, owner=self.owner, id=self.id, kind=self.kind,
                    x=self.x, y=self.y, z=self.z, **fields)

    def snapshot(self):
        state = dict(owner=self.owner, id=self.id, kind=self.kind, hp=self.hp, count=self.count,
                     state=self.state, payload=self.payload, x=self.x, y=self.y, z=self.z,
                     vx=round(self.vx, 3), vy=round(self.vy, 3), heading=round(self.heading, 3),
                     throttle=self.throttle if self.state == "pilot" else 0,
                     rudder=self.rudder if self.state == "pilot" else 0)
        if self.fleet:
            state["ammo"] = self.ammo
        if self.state == "dive":
            state["dive_remaining"] = self.dive_ticks - self.dive_elapsed
        return state

    def command(self, order):
        mode = order.get("air_order", "NONE")
        if mode == "NONE" or not self.airborne or self.state == "dive" or self.waiting_to_land:
            return
        if self.state == "return":
            if self.fleet and self.ammo == 0:
                return
            if self.kind != "fighter" and not self.payload:
                return
        if mode == "PILOT":
            self.state = "pilot"
            self.throttle = max(-100, min(100, order.get("air_throttle", 0)))
            self.rudder = max(-45, min(45, order.get("air_rudder", 0)))
            return
        if mode == "RETURN":
            self.state = "return"
            return
        x, y = order.get("air_x", 0), order.get("air_y", 0)
        if not (0 <= x <= self.map_size and 0 <= y <= self.map_size):
            return
        if mode == "MOVE":
            self.state, self.goal = "move", (x, y)
        elif mode == "ATTACK" and self.payload:
            distance = order.get("drop_distance", 0)
            limit = 3_000 if self.kind == "bomber" else 40_000
            if not 0 <= distance <= limit:
                return
            heading = order.get("drop_heading", 0) % 360
            angle = math.radians(heading)
            gx, gy = round(x - distance*math.cos(angle)), round(y - distance*math.sin(angle))
            if 0 <= gx <= self.map_size and 0 <= gy <= self.map_size:
                self.state, self.goal, self.aim, self.drop_heading = "attack", (gx, gy), (x, y), heading

    def move(self, carrier):
        if self.state == "pilot":
            self.pilot_step()
            return
        if self.state == "hold":
            self.vx = self.vy = 0.0
            return
        if self.state == "dive":
            self.dive_elapsed = min(self.dive_ticks, self.dive_elapsed + 1)
            progress = self.dive_elapsed / self.dive_ticks
            sx, sy = self.dive_start
            # A bomber dives onto its aim tile. A torpedo plane descends to
            # the chosen release point and leaves the water leg to the payload.
            tx, ty = self.goal if self.kind == "torpedo" else self.aim
            x = round(sx + (tx-sx) * progress)
            y = round(sy + (ty-sy) * progress)
            self.z = round(FLIGHT_HEIGHT + (BOMB_RELEASE_HEIGHT - FLIGHT_HEIGHT) * progress)
            self.vx, self.vy = (x-self.x)*HZ, (y-self.y)*HZ
            self.x, self.y = x, y
            return
        gx, gy = (carrier.x, carrier.y) if self.state == "return" else self.goal
        dx, dy = gx-self.x, gy-self.y
        distance = math.hypot(dx, dy)
        limit = AIR_SPEED[self.kind]
        # Waypoint steering responds this tick. Full speed builds in half a second.
        speed = min(limit, math.hypot(self.vx, self.vy) + 2 * limit / HZ)
        self.z = min(FLIGHT_HEIGHT, self.z + (FLIGHT_HEIGHT - BOMB_RELEASE_HEIGHT) // HZ)
        if distance <= speed / HZ:
            self.x, self.y = gx, gy
            self.vx = self.vy = 0.0
            if self.state == "move":
                self.state = "hold"
        else:
            self.heading = math.degrees(math.atan2(dy, dx)) % 360
            self.vx, self.vy = speed*dx/distance, speed*dy/distance
            self.x += round(self.vx / HZ)
            self.y += round(self.vy / HZ)

    def pilot_step(self):
        limit = AIR_SPEED[self.kind]
        self.heading = (self.heading + PILOT_TURN_RATE / HZ * self.rudder / 45) % 360
        angle = math.radians(self.heading)
        target_speed = limit * self.throttle / 100
        # Steer immediately; change the velocity vector by at most two top speeds per second.
        dvx = target_speed * math.cos(angle) - self.vx
        dvy = target_speed * math.sin(angle) - self.vy
        change = math.hypot(dvx, dvy)
        if change:
            fraction = min(1, 2 * limit / (HZ * change))
            self.vx += dvx * fraction
            self.vy += dvy * fraction
        x, y = self.x + round(self.vx / HZ), self.y + round(self.vy / HZ)
        self.x = max(0, min(self.map_size, x))
        self.y = max(0, min(self.map_size, y))
        if self.x != x:
            self.vx = 0.0
        if self.y != y:
            self.vy = 0.0


def aa_damage(x, y, target, radius, coefficient):
    distance = math.hypot(x-target.x, y-target.y)
    if distance > radius:
        return 0.0
    return AA_BASE * coefficient / (distance / 1000 + 0.5)**0.7


class Aviation:
    def __init__(self, kinds, teams=None, map_size=MAP_SIZE, hangars=None, vision_divisor=1,
                 torpedo_approach=False, aircraft_sight_multiplier=1):
        self.groups = []
        self.fleet = teams is not None
        self.torpedo_approach = torpedo_approach
        self.teams = tuple(range(len(kinds))) if teams is None else tuple(teams)
        if len(self.teams) != len(kinds) or map_size <= 0:
            raise ValueError("Expected one team per seat and a positive map size")
        aircraft_search = FLEET_SHIP_SPOTTING if self.fleet else AIR_DETECTION
        self.ship_spotting = aircraft_search * aircraft_sight_multiplier // vision_divisor
        self.ship_air_range = 15_000 // vision_divisor
        self.plane_air_range = 8_000 * aircraft_sight_multiplier // vision_divisor
        self.deck_cooldowns = [CV_LAUNCH_CD if kind == "cv" else LAUNCH_CD for kind in kinds]
        if hangars is None:
            hangars = [AIR_KINDS * {"cve": 1, "cv": 2}.get(hull, 0) for hull in kinds]
        if len(hangars) != len(kinds):
            raise ValueError("Expected one hangar per seat")
        for seat, roles in enumerate(hangars):
            self.groups.append([Group(seat, i, role, map_size=map_size, fleet=self.fleet,
                                      ammo=FIGHTER_AMMO if role == "fighter" else 1)
                                for i, role in enumerate(roles)])
        self.ready_at = [0] * len(kinds)
        self.queues = [deque() for _ in kinds]

    def launch_cd(self, seat, tick):
        return max(0, self.ready_at[seat] - tick)

    def hangar(self, seat):
        pending = {slot: (i, action) for i, (action, slot) in enumerate(self.queues[seat])}
        manifest = []
        for g in self.groups[seat]:
            entry = dict(id=g.id, kind=g.kind, hp=g.hp, count=g.count,
                         state="airborne" if g.airborne else g.state)
            if self.fleet:
                position, action = pending.get(g.id, (-1, "none"))
                entry.update(ammo=g.ammo, deck_position=position, deck_order=action)
            manifest.append(entry)
        return manifest

    def aircraft(self):
        return [g.snapshot() for deck in self.groups for g in deck if g.airborne]

    def spots(self, seat, target):
        return (not self.fleet or target.hp > 0) and any(
            g.airborne and (g.x-target.x)**2 + (g.y-target.y)**2 <= self.ship_spotting**2
            for g in self.groups[seat])

    def visible_groups(self, seat, ships, ship_air_range=None, plane_air_range=None):
        """Friendly aircraft and enemy aircraft detected by this seat's team."""
        team = self.teams[seat]
        ship_air_range = self.ship_air_range if ship_air_range is None else ship_air_range
        plane_air_range = self.plane_air_range if plane_air_range is None else plane_air_range
        flying = [g for deck in self.groups for g in deck if g.airborne and ships[g.owner].hp > 0]
        sensors = [(s.x, s.y, ship_air_range**2) for s in ships if s.hp > 0 and self.teams[s.seat] == team]
        sensors.extend((g.x, g.y, plane_air_range**2) for g in flying if self.teams[g.owner] == team)
        return [g for g in flying if self.teams[g.owner] == team or
                any((g.x-x)**2+(g.y-y)**2 <= r2 for x, y, r2 in sensors)]

    def visible_aircraft(self, seat, ships, ship_air_range=None, plane_air_range=None):
        return [g.snapshot() for g in self.visible_groups(seat, ships, ship_air_range, plane_air_range)]

    def remove_sunk(self, ships):
        """Scuttle orphaned air groups once, including on the terminal fleet tick."""
        events = []
        for seat, deck in enumerate(self.groups):
            if not deck or ships[seat].hp > 0:
                continue
            for g in deck:
                if g.airborne:
                    events.append(g.event("plane_down", count=g.count, reason="carrier_sunk"))
                g.hp, g.payload, g.ammo, g.state, g.waiting_to_land = 0, 0, 0, "lost", False
            self.queues[seat].clear()
            self.ready_at[seat] = 0
        return events

    @staticmethod
    def _launch(g, carrier):
        g.x, g.y, g.heading = carrier.x, carrier.y, carrier.heading
        g.z, g.vx, g.vy = FLIGHT_HEIGHT, 0.0, 0.0
        g.payload, g.state = int(g.kind != "fighter"), "hold"
        return g.event("launch", count=g.count)

    @staticmethod
    def _land(g):
        g.state = "ready"
        g.ammo = FIGHTER_AMMO if g.kind == "fighter" else 1
        g.waiting_to_land = False
        return g.event("land", count=g.count)

    def _serve_deck(self, seat, tick, carrier, land_only=False):
        queue = self.queues[seat]
        while queue and tick >= self.ready_at[seat]:
            if land_only and queue[0][0] == "launch":
                break  # Launches belong to begin_tick, after sinking has been resolved.
            operation, slot = queue.popleft()
            g = self.groups[seat][slot]
            if operation == "launch" and g.state == "ready":
                event = self._launch(g, carrier)
            elif operation == "land" and g.state == "return" and g.waiting_to_land:
                event = self._land(g)
            else:
                continue  # A queued group may have been shot down.
            self.ready_at[seat] = tick + self.deck_cooldowns[seat]
            return [event]
        return []

    def begin_tick(self, tick, ships, delayed, immediate, arsenal):
        events = []
        for seat, deck in enumerate(self.groups):
            if not deck or ships[seat].hp <= 0:
                continue
            launch = delayed[seat].get("launch", -1)
            if 0 <= launch < len(deck) and deck[launch].state == "ready":
                if self.fleet:
                    request = ("launch", launch)
                    if request not in self.queues[seat]:
                        self.queues[seat].append(request)
                elif tick >= self.ready_at[seat]:
                    events.append(self._launch(deck[launch], ships[seat]))
                    self.ready_at[seat] = tick + self.deck_cooldowns[seat]
            if self.fleet:
                events.extend(self._serve_deck(seat, tick, ships[seat]))
            order = immediate[seat]
            group = order.get("group", -1)
            if 0 <= group < len(deck):
                deck[group].command(order)
            for g in deck:
                if g.state == "attack":
                    torpedo_run = self.torpedo_approach and g.kind == "torpedo"
                    gate = TORPEDO_APPROACH_RADIUS if torpedo_run else GATE_RADIUS
                    if math.hypot(g.x-g.goal[0], g.y-g.goal[1]) > gate:
                        continue
                    if g.kind == "bomber" or torpedo_run:
                        g.state, g.dive_elapsed = "dive", 0
                        g.dive_start, g.heading = (g.x, g.y), g.drop_heading
                        events.append(g.event("dive", duration=g.dive_ticks, aa_multiplier=g.dive_aa_multiplier))
                    else:
                        self.drop(g, tick, arsenal)
                elif g.state == "dive" and g.dive_elapsed >= g.dive_ticks:
                    self.drop(g, tick, arsenal)
        return events

    @staticmethod
    def drop(g, tick, arsenal):
        arsenal.airdrop(tick, g.owner, g.id, g.kind, g.x, g.y, *g.aim, g.drop_heading)
        g.payload, g.ammo, g.state = 0, 0, "return"

    def _aa_pulse(self, tick, ships, flying):
        events = []
        hits = []
        fired = set()
        fighters = [g for g in flying if g.kind == "fighter" and (not self.fleet or g.ammo > 0)]
        for g in flying:
            team = self.teams[g.owner]
            amount = 0.0
            multiplier = g.dive_aa_multiplier if g.state == "dive" else 1.0
            for ship in ships:
                if ship.hp <= 0 or self.teams[ship.seat] == team:
                    continue
                hit = aa_damage(ship.x, ship.y, g, 15_000, SHIP_AA[ship.kind])
                amount += hit
                if self.fleet and hit:
                    effect = "aa_tracer" if ship.kind == "dd" else "aa_flak"
                    events.append(self._effect(tick, g, effect, ship.seat, -1, ship.x, ship.y, 0,
                                               hit*multiplier))
            for other in fighters:
                if self.teams[other.owner] == team:
                    continue
                hit = aa_damage(other.x, other.y, g, 2_000, other.count / 6)
                amount += hit
                if self.fleet and hit:
                    fired.add((other.owner, other.id))
                    events.append(self._effect(tick, g, "aa_tracer", other.owner, other.id,
                                               other.x, other.y, other.z, hit*multiplier))
            if amount:
                hits.append((g, min(g.hp, amount*multiplier)))

        # One ammunition unit buys a whole second of fire, including multiple
        # enemies inside the same circle. Idle seconds consume nothing.
        for seat, slot in fired:
            fighter = self.groups[seat][slot]
            fighter.ammo -= 1
            if fighter.ammo == 0:
                fighter.state = "return"
        # Plane casualties never affect a different attack on this same pulse.
        for g, amount in hits:
            old_count = g.count
            g.hp = max(0.0, round(g.hp - amount, 6))
            events.append(g.event("aa", damage=round(amount, 6)))
            if old_count > g.count:
                events.append(g.event("plane_down", count=old_count-g.count))
            if not g.hp:
                if g.waiting_to_land:
                    self.queues[g.owner].remove(("land", g.id))
                g.state, g.ammo, g.waiting_to_land = "lost", 0, False
        return events

    @staticmethod
    def _effect(tick, target, effect, owner, slot, x, y, z, damage):
        return dict(type=effect, tick=tick, burst_tick=tick+4, owner=owner, group=slot,
                    x=x, y=y, z=z, target=target.owner, target_group=target.id,
                    target_x=target.x, target_y=target.y, target_z=target.z,
                    damage=round(damage, 6))

    def advance(self, tick, ships):
        events = self.remove_sunk(ships) if self.fleet else []
        flying = [g for deck in self.groups for g in deck if g.airborne]
        for g in flying:
            g.move(ships[g.owner])
        if tick % HZ == 0:
            events.extend(self._aa_pulse(tick, ships, flying))
        for g in flying:
            carrier = ships[g.owner]
            if g.state == "return" and math.hypot(carrier.x-g.x, carrier.y-g.y) <= carrier.radius:
                if not self.fleet:
                    events.append(self._land(g))
                elif not g.waiting_to_land:
                    g.waiting_to_land = True
                    self.queues[g.owner].append(("land", g.id))
        if self.fleet:
            # Queue all newly arrived groups before assigning an idle deck.
            for seat, queue in enumerate(self.queues):
                if queue:
                    events.extend(self._serve_deck(seat, tick, ships[seat], land_only=True))
        return events
