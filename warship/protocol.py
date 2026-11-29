"""Line protocol shared by the local referee and warship.hpp."""

SHIP_FIELDS = "seat kind x y vx vy heading throttle rudder hp max_hp armor radius".split()
MOUNT_FIELDS = "id kind barrels range reload remaining".split()
PROJECTILE_FIELDS = "id owner kind ammo x y z vx vy vz".split()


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


def read_action(line, tick):
    try:
        step, throttle, rudder, weapon, ammo, x, y = line.decode("ascii").split()
        if int(step) != tick or ammo not in ("HE", "AP", "TORP"):
            raise ValueError
        values = [int(v) for v in (throttle, rudder, weapon, x, y)]
        if any(abs(v) > 2**31 - 1 for v in values):
            raise ValueError
    except (UnicodeError, ValueError):
        raise ValueError(f"invalid action at tick {tick}") from None
    throttle, rudder, weapon, x, y = values
    return dict(throttle=throttle, rudder=rudder, weapon=weapon, ammo=ammo, target_x=x, target_y=y)
