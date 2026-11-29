"""Line protocol shared by the local referee and warship.hpp."""

SHIP_FIELDS = "seat kind x y vx vy heading throttle rudder hp max_hp armor radius".split()
MOUNT_FIELDS = "id kind barrels range reload remaining".split()
PROJECTILE_FIELDS = "id owner kind ammo x y z vx vy vz".split()
HANGAR_FIELDS = "id kind hp count state".split()
AIRCRAFT_FIELDS = "id owner kind x y z vx vy heading hp count state payload throttle rudder".split()


def encode(items):
    return (" ".join(map(str, items)) + "\n").encode("ascii")


def fields(record, names):
    return (record[name] for name in names)


def intro(meta, seat):
    chart = meta["map"]
    tokens = ["WARSHIP/1", seat, meta["hz"], meta["max_ticks"], chart["size"], chart["name"],
              *meta["kinds"], *meta["detection"]]
    for spawn in chart["spawns"]:
        tokens.extend(fields(spawn, ("x", "y", "heading")))
    tokens.append(len(chart["islands"]))
    for island in chart["islands"]:
        tokens.extend(fields(island, ("x", "y", "radius")))
    return encode(tokens)


def observation(obs):
    tokens = ["T", obs["tick"], obs["zone"], int(obs["visible"]), obs["last_seen"]]
    tokens.extend(fields(obs["self"], SHIP_FIELDS))
    if obs["enemy"] is not None:
        tokens.extend(fields(obs["enemy"], SHIP_FIELDS))
    for name, layout in (("mounts", MOUNT_FIELDS), ("projectiles", PROJECTILE_FIELDS)):
        tokens.append(len(obs[name]))
        for record in obs[name]:
            tokens.extend(fields(record, layout))
    return encode(tokens)


def air_observation(obs):
    tokens = ["AIR", obs["launch_cd"], len(obs["hangar"])]
    for group in obs["hangar"]:
        tokens.extend(fields(group, HANGAR_FIELDS))
    tokens.append(len(obs["aircraft"]))
    for group in obs["aircraft"]:
        tokens.extend(fields(group, AIRCRAFT_FIELDS))
    return encode(tokens)


def fleet_intro(meta, seat, hulls):
    chart, teams = meta["map"], meta["teams"]
    designed = meta["rules_version"] >= 5
    edition = meta["rules_version"]
    tokens = [f"WARSHIP/{edition}", seat, meta["mode"], meta["hz"], meta["max_ticks"],
              chart["size"], chart["name"], meta["air_detection"], meta["capture_goal"],
              meta["point_award"], meta["stalemate_ticks"], len(teams)]
    for i, kind in enumerate(meta["kinds"]):
        if designed:
            stats = meta["designs"][i]["stats"]
            tokens.extend((kind, teams[i], stats["search"], stats["signature"], stats["delay"]))
        else:
            hull = hulls[kind]
            tokens.extend((kind, teams[i], hull.search, hull.signature, hull.delay))
        if meta["mode"] == "team" and teams[i] != teams[seat]:
            tokens.extend((-1, -1, 0))
        else:
            tokens.extend(fields(chart["spawns"][i], ("x", "y", "heading")))
    for name, layout in (("islands", ("x", "y", "radius")),
                         ("deployment", ("team", "x0", "y0", "x1", "y1")),
                         ("objectives", ("id", "x", "y", "radius"))):
        rows = chart[name]
        tokens.append(len(rows))
        for row in rows:
            tokens.extend(fields(row, layout))
    if designed:
        tokens.extend((meta["domination_points"], meta["budget"], len(meta["spend"]), *meta["spend"]))
        if edition >= 6:
            tokens.append(meta["hit_scale"])
        for q in meta["designs"]:
            # Design names may contain spaces and non-ASCII text.
            tokens.extend((q["name"].encode("utf-8").hex() or "-", q["price"], q["mass"], q["weapon_mass"]))
            tokens.extend(fields(q["stats"], ("hp", "armor", "cruise", "throttle_rate", "rudder_rate", "drive", "mass", "turn_rate")))
            tokens.extend((max((m["range"] for m in q["mounts"] if m["kind"] != "torpedo"), default=0),
                           max((m["range"] for m in q["mounts"] if m["kind"] == "torpedo"), default=0),
                           len(q["hangar_roles"])))
            tokens.extend(fields(q["design"], ("power", "integration", "radar", "control", "compartments")))
            modules = q["design"]["modules"]
            tokens.extend((len(modules), *modules))
            if edition >= 6:
                tokens.extend(fields(q, ("weapon_share", "fire_rate_factor", "structure_factor")))
    return encode(tokens)


def fleet_observation(obs):
    tokens = ["F", obs["tick"], obs["zone"], *obs["helm_target"], len(obs["contacts"])]
    for i, contact in enumerate(obs["contacts"]):
        tokens.extend((int(obs["alive"][i]), obs["kills"][i], int(obs["visible"][i]),
                       obs["last_seen"][i], int(contact is not None)))
        if contact is not None:
            tokens.extend(fields(contact, SHIP_FIELDS))
    tokens.append(len(obs["scores"]))
    tokens.extend(obs["scores"])
    tokens.append(len(obs["points"]))
    for p in obs["points"]:
        tokens.extend(fields(p, ("id", "x", "y", "radius", "owner")))
        tokens.append(int(p["contested"]))
    for name, layout in (("mounts", MOUNT_FIELDS), ("projectiles", PROJECTILE_FIELDS)):
        tokens.append(len(obs[name]))
        for row in obs[name]:
            tokens.extend(fields(row, layout))
            if name == "projectiles":
                tokens.append(int(row["friendly"]))
    tokens.extend((obs["launch_cd"], len(obs["hangar"])))
    for group in obs["hangar"]:
        tokens.extend(fields(group, HANGAR_FIELDS))
        tokens.extend(fields(group, ("ammo", "deck_position", "deck_order")))
    tokens.append(len(obs["aircraft"]))
    for group in obs["aircraft"]:
        tokens.extend(fields(group, AIRCRAFT_FIELDS))
        tokens.append(group["ammo"])
    return encode(tokens)


def point_observation(obs):
    tokens = ["P", len(obs["points"])]
    for p in obs["points"]:
        tokens.extend(fields(p, ("capturing_team", "capture_ticks", "capture_required")))
        tokens.append(int(p["score_blocked"]))
    return encode(tokens)


def read_action(line, tick):
    try:
        tokens = line.decode("ascii").split()
        if len(tokens) not in (7, 16):
            raise ValueError
        step, throttle, rudder, weapon, ammo, x, y = tokens[:7]
        if int(step) != tick or ammo not in ("HE", "AP", "TORP"):
            raise ValueError
        values = [int(v) for v in (throttle, rudder, weapon, x, y)]
        air = {}
        if len(tokens) == 16:
            launch, group, order, ax, ay, distance, heading, air_throttle, air_rudder = tokens[7:]
            if order not in ("NONE", "MOVE", "ATTACK", "RETURN", "PILOT"):
                raise ValueError
            names = ("launch", "group", "air_x", "air_y", "drop_distance", "drop_heading", "air_throttle", "air_rudder")
            air = dict(zip(names, map(int, (launch, group, ax, ay, distance, heading, air_throttle, air_rudder))))
            values.extend(air.values())
            air["air_order"] = order
        if any(abs(v) > 2**31 - 1 for v in values):
            raise ValueError
    except (UnicodeError, ValueError):
        raise ValueError(f"invalid action at tick {tick}") from None
    throttle, rudder, weapon, x, y = values[:5]
    return dict(throttle=throttle, rudder=rudder, weapon=weapon, ammo=ammo, target_x=x, target_y=y, **air)
