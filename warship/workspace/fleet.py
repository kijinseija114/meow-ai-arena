"""Team capture and free-for-all referees for editions four through six."""
from collections import Counter, defaultdict, deque
from dataclasses import asdict
from itertools import combinations
import math
from random import Random

if __package__:
    from .aviation import V6_AIRCRAFT_SIGHT_MULTIPLIER, V6_VISION_DIVISOR, Aviation
    from .design import default_budgets, preset_design, quote
    from .simulation import HULLS, HULLS_V6, HZ, MAPS, SIZE, Island, Ship, Spawn, segment_hits_circle
    from .weapons import Arsenal, BOMB, V6_BOMB, TORPEDO, V6_AIR_TORPEDO
else:
    from aviation import V6_AIRCRAFT_SIGHT_MULTIPLIER, V6_VISION_DIVISOR, Aviation
    from design import default_budgets, preset_design, quote
    from simulation import HULLS, HULLS_V6, HZ, MAPS, SIZE, Island, Ship, Spawn, segment_hits_circle
    from weapons import Arsenal, BOMB, V6_BOMB, TORPEDO, V6_AIR_TORPEDO


TARGET_SCORE = 1000
POINT_AWARD = 10
CAPTURE_TICKS = 20*HZ
STALEMATE_TICKS = 300*HZ
MAX_BUDGET = (1 << 63) - 1  # Player protocol reads credits as a signed 64-bit integer.
# Each team can score at most 99 ten-point awards before reaching the goal.
TEAM_MAX_TICKS = (2*((TARGET_SCORE-1)//POINT_AWARD) + 1) * STALEMATE_TICKS
TEAM_SIZE = 5
V6_HIT_SCALE = 1.0
COLLISION_MAX_FRACTION = 0.20
COLLISION_SPEED_AT_MAX = 2000  # arena metres per second along the contact normal
COLLISION_RELEASE_GAP = 2  # ignore jitter on the integer-metre grid
DEPLOYMENT = (
    dict(team=0, x0=2_000, y0=2_000, x1=14_000, y1=14_000),
    dict(team=1, x0=46_000, y0=46_000, x1=58_000, y1=58_000),
)
OBJECTIVES = tuple(dict(id=i, x=x, y=60_000-x, radius=3_000)
                   for i, x in enumerate((15_000, 30_000, 45_000)))


def closing_speed(a, b, x, y, dx, dy):
    """Project the pre-stop velocities onto the hull normal at first swept contact."""
    radius = a.radius + b.radius
    outside = x*x + y*y - radius*radius
    travel2 = dx*dx + dy*dy
    if outside > 0 and travel2:
        toward = -(x*dx + y*dy)
        # Smaller root of |(x,y) + t*(dx,dy)|² = radius².
        t = (toward - math.sqrt(max(0, toward*toward - travel2*outside))) / travel2
        x += t*dx
        y += t*dy
    distance = math.hypot(x, y)
    return max(0.0, -((a.vx-b.vx)*x + (a.vy-b.vy)*y) / distance) if distance else 0.0


def team_islands(chart):
    """Keep the named chart's reefs clear of the deployment boxes and all three objectives."""
    islands = []
    for reef in chart.islands:
        if any(math.hypot(p["x"]-reef.x, p["y"]-reef.y) <= p["radius"]+reef.radius
               for p in OBJECTIVES):
            continue
        for box in DEPLOYMENT:
            dx = max(box["x0"]-reef.x, 0, reef.x-box["x1"])
            dy = max(box["y0"]-reef.y, 0, reef.y-box["y1"])
            if math.hypot(dx, dy) <= reef.radius+700:
                break
        else:
            islands.append(reef)
    return tuple(islands)


def team_spawns(kinds, placements, islands, hulls=None, expanded=False):
    if hulls is None:
        hulls = [HULLS_V6[k] for k in kinds]
    # Keep the usual mirrored formation, widening its spacing only for large custom ships.
    adjacent_diameter = max(hulls[i].radius+hulls[i+1].radius for i in range(len(hulls)-1)
                            if (i+1) % TEAM_SIZE)
    spacing = max(2000, math.floor(adjacent_diameter/math.sqrt(2))+1)
    defaults = [Spawn(8000+(i-2)*spacing, 8000-(i-2)*spacing, 45) for i in range(TEAM_SIZE)]
    if expanded and spacing > 3000:
        # A line no longer fits the deployment square. Use its corners and centre.
        lo, hi = max(2000, max(h.radius for h in hulls)), 14_000
        middle = (lo+hi)//2
        corners = ((lo, hi), (lo, lo), (middle, middle), (hi, hi), (hi, lo))
        defaults = [Spawn(x, y, 45) for x, y in corners]
    defaults += [Spawn(60_000-s.x, 60_000-s.y, 225) for s in defaults]
    if placements is None:
        choices = ()
    elif isinstance(placements, (list, tuple)) and len(placements) == len(hulls):
        choices = enumerate(placements)
    elif isinstance(placements, dict):
        choices = placements.items()
    else:
        raise ValueError("placements must use seat keys or supply one entry per seat")
    for seat, p in choices:
        if type(seat) is not int or not 0 <= seat < len(hulls):
            raise ValueError("invalid deployment seat")
        if p is None:
            continue
        if not isinstance(p, dict) or not {"x", "y"} <= p.keys():
            raise ValueError(f"seat {seat}: expected x, y and optional heading")
        x, y, heading = p["x"], p["y"], p.get("heading", defaults[seat].heading)
        if any(type(v) is not int for v in (x, y, heading)) or not 0 <= heading < 360:
            raise ValueError(f"seat {seat}: deployment requires integer metres and heading 0..359")
        box = DEPLOYMENT[seat//TEAM_SIZE]
        if not (box["x0"] <= x <= box["x1"] and box["y0"] <= y <= box["y1"]):
            raise ValueError(f"seat {seat}: spawn outside team deployment area")
        defaults[seat] = Spawn(x, y, heading)
    for i, s in enumerate(defaults):
        radius = hulls[i].radius
        if not (radius <= s.x <= 60_000-radius and radius <= s.y <= 60_000-radius):
            raise ValueError(f"seat {i}: hull crosses the map edge")
        if expanded:
            box = DEPLOYMENT[i//TEAM_SIZE]
            if not (box["x0"] <= s.x <= box["x1"] and box["y0"] <= s.y <= box["y1"]):
                raise ValueError(f"seat {i}: spawn outside team deployment area")
        if any(math.hypot(s.x-r.x, s.y-r.y) <= radius+r.radius for r in islands):
            raise ValueError(f"seat {i}: spawn intersects an island")
        for j, other in enumerate(defaults[:i]):
            if math.hypot(s.x-other.x, s.y-other.y) <= radius+hulls[j].radius:
                raise ValueError(f"seats {j} and {i}: deployment overlaps")
    return defaults


def price_fleet(mode, kinds, designs, budget, version=5):
    if designs is None:
        designs = [None] * len(kinds)
    if not isinstance(designs, (list, tuple)) or len(designs) != len(kinds):
        raise ValueError("designs must have exactly one blueprint or null per seat")
    if budget is None:
        hulls = HULLS_V6 if version == 6 else HULLS
        prices = {k: quote(preset_design(k, version), version).price for k in hulls}
        budget = default_budgets(prices, version)[mode]
    if type(budget) is not int or not 0 <= budget <= MAX_BUDGET:
        raise ValueError(f"budget must be an integer between 0 and {MAX_BUDGET} credits")
    quotes = []
    for seat, (kind, blueprint) in enumerate(zip(kinds, designs)):
        try:
            raw = preset_design(kind, version) if blueprint is None else blueprint
            quotes.append(quote(raw, version))
        except ValueError as err:
            raise ValueError(f"seat {seat}: {err}") from err
    if mode == "team":
        spend = [sum(q.price for q in quotes[start:start+TEAM_SIZE]) for start in (0, TEAM_SIZE)]
        scope = "team"
    else:
        spend = [q.price for q in quotes]
        scope = "ship"
    for index, total in enumerate(spend):
        if total > budget:
            raise ValueError(f"{scope} {index}: cost {total} exceeds budget {budget}")
    return quotes, budget, spend


class FleetGame:
    def __init__(self, mode, kinds, chart="strait", seed=1, placements=None, designs=None, budget=None,
                 rules_version=None, hit_scale=None):
        if rules_version is None:
            rules_version = 5 if designs is not None or budget is not None else 4
        if type(rules_version) is not int or rules_version not in (4, 5, 6):
            raise ValueError("fleet rules version must be 4, 5 or 6")
        if rules_version == 4 and (designs is not None or budget is not None):
            raise ValueError("custom designs and budgets require edition 5 or newer")
        if hit_scale is not None and rules_version != 6:
            raise ValueError("hit_scale requires edition 6")
        self.rules_version = rules_version
        self.hit_scale = V6_HIT_SCALE if rules_version == 6 else 1.0
        if hit_scale is not None:
            self.hit_scale = hit_scale
        frames = HULLS_V6 if rules_version == 6 else HULLS
        self.kinds = tuple(kinds)
        self.n = len(self.kinds)
        if mode not in ("team", "ffa") or chart not in MAPS or any(k not in frames for k in self.kinds):
            raise ValueError("invalid mode, chart or ship class")
        self.mode, self.chart, self.seed = mode, MAPS[chart], seed
        if mode == "team" and self.n != 2*TEAM_SIZE:
            raise ValueError("team requires exactly five ships per side")
        if mode == "ffa" and (not 2 <= self.n <= 16 or placements is not None):
            raise ValueError("ffa requires 2..16 ships and uses fixed circular spawns")
        self.quotes = None
        hulls = [frames[k] for k in self.kinds]
        loadouts = hangars = None
        if rules_version >= 5:
            self.quotes, self.budget, self.spend = price_fleet(mode, self.kinds, designs, budget, rules_version)
            self.kinds = tuple(q.kind for q in self.quotes)
            hulls = [q.hull for q in self.quotes]
            loadouts = [q.mounts for q in self.quotes]
            hangars = [q.hangar_roles for q in self.quotes]
        if mode == "team":
            self.size, self.max_ticks = 60_000, TEAM_MAX_TICKS
            self.teams = [i//TEAM_SIZE for i in range(self.n)]
            self.islands = team_islands(self.chart)
            self.spawns = team_spawns(self.kinds, placements, self.islands, hulls=hulls,
                                      expanded=rules_version == 6)
        else:
            self.size, self.max_ticks = 120_000, 180*HZ
            self.teams = list(range(self.n))
            center = self.size//2
            ring = 50_000
            self.spawns = []
            for i in range(self.n):
                a = math.tau*i/self.n
                self.spawns.append(Spawn(center+round(ring*math.cos(a)), center+round(ring*math.sin(a)),
                                         round(math.degrees(a)+180) % 360))
            self.islands = tuple(r.scaled(2) for r in self.chart.islands
                                 if math.hypot(2*r.x-center, 2*r.y-center)+2*r.radius+700 < ring)
            if rules_version == 6:
                for i, (s, h) in enumerate(zip(self.spawns, hulls)):
                    if not (h.radius <= s.x <= self.size-h.radius and h.radius <= s.y <= self.size-h.radius):
                        raise ValueError(f"seat {i}: hull crosses the map edge at its circular spawn")
                    if any(math.hypot(s.x-r.x, s.y-r.y) <= h.radius+r.radius for r in self.islands):
                        raise ValueError(f"seat {i}: circular spawn intersects an island")
                    for j in range(i):
                        other = self.spawns[j]
                        if math.hypot(s.x-other.x, s.y-other.y) <= h.radius+hulls[j].radius:
                            raise ValueError(f"seats {j} and {i}: circular spawns overlap")
        self.ships = [Ship(i, k, self.spawns[i], hulls[i]) for i, k in enumerate(self.kinds)]
        self.arsenal = Arsenal(self.kinds, seed=seed, teams=self.teams, map_size=self.size, loadouts=loadouts,
                               hit_scale=self.hit_scale, bomb=V6_BOMB if rules_version == 6 else BOMB,
                               air_torpedo=V6_AIR_TORPEDO if rules_version == 6 else TORPEDO)
        self.aviation = Aviation(self.kinds, teams=self.teams, map_size=self.size, hangars=hangars,
                                 vision_divisor=V6_VISION_DIVISOR if rules_version == 6 else 1,
                                 torpedo_approach=rules_version == 6,
                                 aircraft_sight_multiplier=V6_AIRCRAFT_SIGHT_MULTIPLIER if rules_version == 6 else 1)
        self.orders = [deque([{}]*s.hull.delay) for s in self.ships]
        self.helm_targets = [[0, 0] for _ in self.ships]
        self.detection = [[round(a.hull.search*b.hull.signature) for b in self.ships] for a in self.ships]
        self.contacts = [[None]*self.n for _ in self.ships]
        self.last_seen = [[-1]*self.n for _ in self.ships]
        self.visible = [[False]*self.n for _ in self.ships]
        self.points = [dict(p, owner=-1, contested=False) for p in OBJECTIVES] if mode == "team" else []
        if rules_version == 6:
            for p in self.points:
                p.update(capturing_team=-1, capture_ticks=0, capture_required=CAPTURE_TICKS, score_blocked=False)
        self.domination_points = len(self.points) if self.quotes is not None else 0
        self.team_scores = [0, 0]
        self.last_score_tick = 0
        self.kills = [0]*self.n
        self.died_at = [None]*self.n
        self.active_collisions = set()
        self.forfeited = set()
        rng = Random(seed)
        # A seeded seat permutation breaks exactly equal kill contributions / individual standings.
        self.lots = rng.sample(range(self.n), self.n)
        self.tick = 0
        self.events = []
        self.pending_forfeits = []
        self.result = None
        self.update_contacts()

    @property
    def zone(self):
        return 0 if self.mode == "team" else (self.size//2-3000)*self.tick//self.max_ticks

    def metadata(self):
        metadata = dict(rules_version=self.rules_version, mode=self.mode, teams=self.teams.copy(), kinds=list(self.kinds),
                    seed=self.seed, hz=HZ, max_ticks=self.max_ticks, air_detection=self.aviation.ship_spotting,
                    capture_goal=TARGET_SCORE if self.mode == "team" else 0,
                    domination_points=self.domination_points,
                    point_award=POINT_AWARD if self.mode == "team" else 0,
                    stalemate_ticks=STALEMATE_TICKS if self.mode == "team" else 0,
                    detection=[row.copy() for row in self.detection],
                    map=dict(name=self.chart.name, title=self.chart.title, size=self.size,
                             spawns=[asdict(s) for s in self.spawns], islands=[asdict(r) for r in self.islands],
                             scenery=[asdict(r.scaled(self.size // SIZE)) for r in self.chart.scenery],
                             deployment=[b.copy() for b in DEPLOYMENT] if self.mode == "team" else [],
                             objectives=[p.copy() for p in OBJECTIVES] if self.mode == "team" else []))
        if self.quotes is not None:
            metadata.update(designs=[q.to_dict() for q in self.quotes], budget=self.budget,
                            budget_scope="team" if self.mode == "team" else "ship", spend=self.spend.copy())
            # Browser JSON numbers lose integer precision above this boundary.
            if self.budget > 2**53-1:
                metadata["budget_decimal"] = str(self.budget)
        if self.rules_version == 6:
            metadata["hit_scale"] = self.hit_scale
            metadata["capture_required"] = CAPTURE_TICKS if self.mode == "team" else 0
            metadata["air_sight"] = dict(from_ship=self.aviation.ship_air_range, from_plane=self.aviation.plane_air_range)
            metadata["collision_damage"] = dict(max_hp_fraction=COLLISION_MAX_FRACTION,
                                                speed_at_max=COLLISION_SPEED_AT_MAX,
                                                release_gap=COLLISION_RELEASE_GAP)
        return metadata

    def ship_snapshot(self, seat):
        snapshot = dict(self.ships[seat].snapshot(), team=self.teams[seat])
        if self.rules_version == 6:
            snapshot["displacement"] = self.quotes[seat].mass
        return snapshot

    def snapshots(self):
        return [self.ship_snapshot(i) for i in range(self.n)]

    def update_contacts(self):
        snapshots = self.snapshots()
        # A team's sensors first build a common picture, before any seat reads it.
        picture = {team: set() for team in self.teams}
        for i, a in enumerate(self.ships):
            seen = picture[self.teams[i]]
            seen.add(i)
            if a.hp <= 0:
                continue
            for j, b in enumerate(self.ships):
                if j in seen or self.teams[i] == self.teams[j] or b.hp <= 0:
                    continue
                if self.aviation.spots(i, b):
                    seen.add(j)
                elif (b.x-a.x)**2+(b.y-a.y)**2 <= self.detection[i][j]**2:
                    if not any(segment_hits_circle(a.x, a.y, b.x, b.y, r.x, r.y, r.radius)
                               for r in self.islands):
                        seen.add(j)
        for i, team in enumerate(self.teams):
            self.visible[i] = [j in picture[team] for j in range(self.n)]
            for j in picture[team]:
                self.contacts[i][j] = snapshots[j]
                self.last_seen[i][j] = self.tick

    def survival_points(self, final=False):
        """A tie shares the placement points it occupies; living seats bank only secured points."""
        deaths = sorted(t for t in self.died_at if t is not None)
        awards = {}
        for i, t in enumerate(deaths):
            if t not in awards:
                awards[t] = i + (deaths.count(t)-1)/2
        survivors = self.n-len(deaths)
        alive_award = len(deaths) + ((survivors-1)/2 if final else 0)
        return [alive_award if t is None else awards[t] for t in self.died_at]

    def scores(self, final=False):
        if self.mode == "team":
            return self.team_scores.copy()
        return [2*k+p for k, p in zip(self.kills, self.survival_points(final))]

    def public_state(self):
        return dict(tick=self.tick, zone=self.zone, scores=self.scores(self.result is not None),
                    points=[p.copy() for p in self.points], kills=self.kills.copy(),
                    alive=[s.hp > 0 for s in self.ships])

    def observe(self, seat):
        if not 0 <= seat < self.n:
            raise ValueError("invalid seat")
        return dict(self.public_state(), self=self.ship_snapshot(seat),
                    helm_target=self.helm_targets[seat].copy(),
                    contacts=[c.copy() if c else None for c in self.contacts[seat]],
                    visible=self.visible[seat].copy(), last_seen=self.last_seen[seat].copy(),
                    mounts=self.arsenal.mounts(seat, self.tick), hangar=self.aviation.hangar(seat),
                    launch_cd=self.aviation.launch_cd(seat, self.tick),
                    aircraft=self.aviation.visible_aircraft(seat, self.ships),
                    projectiles=[dict(p, friendly=self.teams[p["owner"]]==self.teams[seat])
                                 for p in self.arsenal.projectiles()])

    def frame(self):
        ghosts = [[c.copy() if c and not v else None for c, v in zip(row, vis)]
                  for row, vis in zip(self.contacts, self.visible)]
        return dict(self.public_state(), ships=self.snapshots(), visible=[row.copy() for row in self.visible],
                    last_seen=[row.copy() for row in self.last_seen], ghosts=ghosts, events=self.events.copy(),
                    aircraft=self.aviation.aircraft(), projectiles=self.arsenal.projectiles(),
                    plane_visibility=[[dict(owner=g.owner, id=g.id)
                                       for g in self.aviation.visible_groups(i, self.ships)] for i in range(self.n)],
                    hangars=[self.aviation.hangar(i) for i in range(self.n)],
                    launch_cd=[self.aviation.launch_cd(i, self.tick) for i in range(self.n)])

    def hulls_block(self, a, b):
        x, y = a.prev_x-b.prev_x, a.prev_y-b.prev_y
        end_x, end_y = a.x-b.x, a.y-b.y
        if not segment_hits_circle(x, y, end_x, end_y, 0, 0, a.radius+b.radius):
            return False
        if self.rules_version < 6:
            return True
        dx, dy = end_x-x, end_y-y
        # A sweep that starts on a hull intersects at t=0 even when the two
        # ships are co-moving or separating. Only inward motion is blocked.
        if x*dx+y*dy >= 0:
            return False
        pair = (a.seat, b.seat)
        if pair not in self.active_collisions:
            speed = closing_speed(a, b, x, y, dx, dy)
            if speed > 0:
                self.active_collisions.add(pair)
                fraction = COLLISION_MAX_FRACTION * min(1, speed/COLLISION_SPEED_AT_MAX)
                for source, victim in ((a, b), (b, a)):
                    self.events.append(dict(type="collision", owner=source.seat, target=victim.seat,
                                            closing_speed=round(speed, 6),
                                            damage=round(victim.max_hp*fraction, 6),
                                            x=victim.prev_x, y=victim.prev_y))
        return True

    def move_ships(self, applied, live):
        for i in live:
            cmd = applied[i]
            throttle = max(-100, min(100, cmd.get("throttle", 0)))
            rudder = max(-45, min(45, cmd.get("rudder", 0)))
            self.helm_targets[i] = [throttle, rudder]
            self.events.extend(self.ships[i].move(throttle, rudder, self.islands, self.size, self.tick))
        # Rolling a ship back can block a third ship. Resolve batches until all swept paths are clear.
        stopped = set()
        while True:
            blocked = set()
            for i, j in combinations(live, 2):
                if self.hulls_block(self.ships[i], self.ships[j]):
                    blocked.update((i, j))
            blocked -= stopped
            if not blocked:
                break
            for i in blocked:
                self.ships[i].stop_at_previous_position()
            stopped.update(blocked)
        # Rollback often leaves a visible gap for a whole tick. Only accepted
        # outward motion can release the latch; pushing into the same hull cannot.
        for i, j in tuple(self.active_collisions):
            a, b = self.ships[i], self.ships[j]
            gap2 = (a.x-b.x)**2 + (a.y-b.y)**2
            if (a.hp <= 0 or b.hp <= 0 or
                    gap2 > (a.radius+b.radius+COLLISION_RELEASE_GAP)**2 and
                    gap2 > (a.prev_x-b.prev_x)**2 + (a.prev_y-b.prev_y)**2):
                self.active_collisions.remove((i, j))

    def advance_capture(self, p, sole_team, advance):
        if p["contested"]:
            return
        if sole_team < 0 or sole_team == p["owner"]:
            p.update(capturing_team=-1, capture_ticks=0)
            return
        if p["capturing_team"] != sole_team:
            p.update(capturing_team=sole_team, capture_ticks=0)
        # Forfeits refresh occupancy without advancing simulation time.
        if advance:
            p["capture_ticks"] += 1
            if p["capture_ticks"] == p["capture_required"]:
                p.update(owner=sole_team, capturing_team=-1, capture_ticks=0)
                self.events.append(dict(type="capture", team=sole_team, point=p["id"], x=p["x"], y=p["y"]))

    def score_points(self, award=True):
        for p in self.points:
            occupants = {self.teams[i] for i, s in enumerate(self.ships)
                         if s.hp > 0 and (s.x-p["x"])**2 + (s.y-p["y"])**2 <= p["radius"]**2}
            p["contested"] = len(occupants) > 1
            sole_team = next(iter(occupants)) if len(occupants) == 1 else -1
            if self.rules_version == 6:
                self.advance_capture(p, sole_team, award)
                p["score_blocked"] = p["owner"] >= 0 and any(t != p["owner"] for t in occupants)
            else:
                p["owner"] = sole_team
            owner = p["owner"]
            if award and self.tick % HZ == 0 and owner >= 0 and not p.get("score_blocked", False):
                self.team_scores[owner] += POINT_AWARD
                self.last_score_tick = self.tick
                self.events.append(dict(type="score", team=owner, point=p["id"], points=POINT_AWARD,
                                        x=p["x"], y=p["y"]))

    def step(self, actions):
        if self.result is not None or len(actions) != self.n:
            raise ValueError("expected one command per seat of a running game")
        live = [i for i, s in enumerate(self.ships) if s.hp > 0]
        applied = [{} for _ in self.ships]
        for i in live:
            self.orders[i].append(dict(actions[i]))
            applied[i] = self.orders[i].popleft()
        self.events = self.pending_forfeits + self.aviation.begin_tick(self.tick, self.ships, applied, actions,
                                                                     self.arsenal)
        self.pending_forfeits = []
        for i in live:
            cmd = applied[i]
            if cmd.get("weapon", -1) >= 0:
                self.arsenal.fire(self.tick, i, self.ships[i], cmd["weapon"], cmd.get("ammo", "HE"),
                                  cmd.get("target_x", 0), cmd.get("target_y", 0))
        self.move_ships(applied, live)
        self.tick += 1
        self.events.extend(self.aviation.advance(self.tick, self.ships))
        self.events.extend(self.arsenal.advance(self.tick, self.ships, self.islands))
        damage = defaultdict(lambda: defaultdict(Counter))
        for event in self.events:
            kind = event["type"]
            if kind in ("hit", "collision") and event["damage"] > 0:
                damage[event["target"]][event["owner"]][kind] += event["damage"]
        for i in live:
            ship = self.ships[i]
            sources = damage.get(i, {})
            # All projectiles on this tick saw the same live hulls, including
            # those taking lethal collision damage. Clamp their combined loss.
            collision_loss = sum(hits["collision"] for hits in sources.values())
            if collision_loss:
                ship.hp = max(0, round(ship.hp-collision_loss, 6))
            hit_sank = ship.hp <= 0
            lo, hi = self.zone, self.size-self.zone
            if ship.hp > 0 and not (lo <= ship.x <= hi and lo <= ship.y <= hi):
                loss = min(ship.hp, ship.max_hp*0.02/HZ)
                ship.hp -= loss
                self.events.append(dict(type="storm", target=i, damage=round(loss, 6), x=ship.x, y=ship.y))
            ship.hp = max(0, round(ship.hp, 6))
            if not ship.hp:
                killer, cause = -1, "storm"
                if hit_sank and sources:
                    source = max(sources, key=lambda k: (round(sum(sources[k].values()), 6), self.lots[k]))
                    cause = "collision" if sources[source]["collision"] > sources[source]["hit"] else "weapon"
                    if self.teams[source] != self.teams[i]:
                        killer = source
                self.sink(i, killer, cause)
        self.events.extend(self.aviation.remove_sunk(self.ships))
        self.score_points()
        self.update_contacts()
        self.judge()

    def sink(self, seat, killer, cause):
        ship = self.ships[seat]
        self.died_at[seat] = self.tick
        ship.vx = ship.vy = 0
        if killer >= 0:
            self.kills[killer] += 1
        self.events.append(dict(type="sink", target=seat, owner=killer, cause=cause, x=ship.x, y=ship.y))

    def forfeit(self, losers):
        seats = set(losers)
        if self.result is not None or not seats or any(type(i) is not int or not 0 <= i < self.n for i in seats):
            raise ValueError("invalid forfeiting seats")
        start = len(self.events)
        for i in sorted(seats):
            if self.ships[i].hp > 0:
                self.forfeited.add(i)
                self.ships[i].hp = 0
                self.sink(i, -1, "forfeit")
        self.events.extend(self.aviation.remove_sunk(self.ships))
        self.pending_forfeits.extend(self.events[start:])
        self.score_points(award=False)
        self.update_contacts()
        self.judge()
        self.events[start:] = self.pending_forfeits if self.result else []

    def judge(self):
        alive = [s.hp > 0 for s in self.ships]
        teams_left = {team for team, living in zip(self.teams, alive) if living}
        point_owner = self.points[0]["owner"] if self.domination_points else -1
        surrendered = set()
        if self.mode == "team" and self.forfeited:
            surrendered = {team for team in (0, 1)
                           if all(s.seat in self.forfeited for s in self.ships if self.teams[s.seat] == team)}
        if surrendered:
            reason = "team_forfeit"
        elif self.mode == "team" and len(teams_left) == 1:
            reason = "elimination"
        elif point_owner >= 0 and all(p["owner"] == point_owner for p in self.points):
            reason = "domination"
        elif self.mode == "team" and max(self.team_scores) >= TARGET_SCORE:
            reason = "capture"
        elif self.mode == "team" and not teams_left:
            reason = "all_sunk"
        elif self.mode == "team" and self.tick-self.last_score_tick >= STALEMATE_TICKS:
            reason = "stalemate"
        elif self.mode == "ffa" and len(teams_left) <= 1:
            reason = "elimination"
        elif self.mode == "ffa" and self.tick >= self.max_ticks:
            reason = "time"
        else:
            return
        scores = self.scores(final=True)
        if self.mode == "team":
            winner = -1
            if len(surrendered) == 1:
                winner = 1-next(iter(surrendered))
            elif reason == "elimination":
                winner = next(iter(teams_left))
            elif reason == "domination":
                winner = point_owner
            elif reason == "capture" and scores[0] != scores[1]:
                winner = 0 if scores[0] > scores[1] else 1
            ranks = [1 if winner == -1 or team == winner else 2 for team in self.teams]
        else:
            def seat_key(i):
                death = self.died_at[i] if self.died_at[i] is not None else self.max_ticks+1
                return (i not in self.forfeited, scores[i], death, self.ships[i].hp/self.ships[i].max_hp,
                        self.lots[i])
            order = sorted(range(self.n), key=seat_key, reverse=True)
            winner = order[0]
            ranks = [order.index(i)+1 for i in range(self.n)]
        if len(self.forfeited) == self.n:
            winner, reason = -1, "all_forfeit"
            ranks = [1]*self.n
        self.result = dict(mode=self.mode, winner=winner, reason=reason, tick=self.tick, scores=scores,
                           kills=self.kills.copy(), ranks=ranks,
                           survival_points=self.survival_points(True) if self.mode == "ffa" else [])
