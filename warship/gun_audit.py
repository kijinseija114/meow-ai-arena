"""Measure sustained gun output against stationary V6 presets. Outputs JSON to stdout."""
import argparse
import json
import math
from statistics import stdev

if __package__:
    from .design import MODULES, V6_GUNS, preset_design, quote
    from .simulation import Ship, Spawn
    from .weapons import Arsenal, FULL_RANGE_SIGMA, TICKS_PER_SECOND, _damage
else:
    from design import MODULES, V6_GUNS, preset_design, quote
    from simulation import Ship, Spawn
    from weapons import Arsenal, FULL_RANGE_SIGMA, TICKS_PER_SECOND, _damage


HULLS = ("dd", "cl", "ca", "bc", "bb", "cve", "cv")
GUNS = {key: module for key, module in MODULES.items() if module.weapon in V6_GUNS}


def expected_shot(module, distance, target):
    """Integrate integer landing cells and AP distance bands. Aim along +X at hull centre."""
    gun = V6_GUNS[module.weapon]
    if not 0 < distance <= gun.range:
        return None
    sigma = FULL_RANGE_SIGMA * distance / gun.range
    erf_scale = math.sqrt(2) * sigma
    radius = target.radius
    step = gun.range * 3 // 10
    offsets = [6 * (2*i - module.barrels + 1) for i in range(module.barrels)]
    bands = (distance + radius + max(map(abs, offsets))) // step + 1
    probabilities = [0.0] * bands

    def interval(lo, hi):
        # Each integer landing coordinate includes the surrounding one-metre cell.
        return (math.erf((hi + 0.5) / erf_scale) - math.erf((lo - 0.5) / erf_scale)) / 2

    for dx in range(-radius, radius + 1):
        px = interval(dx, dx) / module.barrels
        limit = math.isqrt(radius**2 - dx**2)
        for offset in offsets:
            previous = 0.0
            for band in range(bands):
                # AP loses a point exactly AT the threshold. Include strictly smaller radii.
                depth = (step * (band + 1))**2 - (distance + dx)**2 - 1
                cumulative = 0.0
                if depth >= 0:
                    span = math.isqrt(depth)
                    lo, hi = max(-limit, offset-span), min(limit, offset+span)
                    if lo <= hi:
                        cumulative = interval(lo, hi)
                probabilities[band] += px * (cumulative - previous)
                previous = cumulative

    expected = {ammo: sum(p * _damage(gun, ammo, (band+0.5)*step, target)
                          for band, p in enumerate(probabilities)) for ammo in ("HE", "AP")}
    ammo = max(expected, key=expected.get)
    return dict(hit_probability=sum(probabilities), damage_per_shell=expected, ammo=ammo,
                salvo=module.barrels*expected[ammo],
                dps=module.barrels*expected[ammo]*TICKS_PER_SECOND/gun.reload)


def firing_range(module_id, target_id, distance, ammo, salvos, seed, quotes):
    """Independent check with actual Arsenal fire, scatter, landing and damage events."""
    module = GUNS[module_id]
    gun = V6_GUNS[module.weapon]
    shooter = Ship(0, "bb", Spawn(10_000, 30_000, 0), hull=quotes["bb"].hull)
    target = Ship(1, target_id, Spawn(shooter.x+distance, shooter.y, 180), hull=quotes[target_id].hull)
    arsenal = Arsenal(["bb", target_id], seed=seed, loadouts=[[(gun, module.barrels)], []])
    outcomes = []
    hits = 0
    tick = 0
    for _ in range(salvos):
        target.hp = target.max_hp
        arsenal.fire(tick, 0, shooter, 0, ammo, target.x, target.y)
        landings = sorted({math.ceil(s.fired+s.span) for s in arsenal.shots})
        damage = 0.0
        for landing in landings:
            for event in arsenal.advance(landing, [shooter, target], []):
                if event["type"] == "hit":
                    hits += 1
                    damage += event["damage"]
        outcomes.append(damage)
        tick = max(tick+gun.reload, landings[-1]+1)
    expected = expected_shot(module, distance, target)
    return dict(module=module_id, hull=target_id, distance=distance, ammo=ammo, salvos=salvos,
                observed_hit=hits/(salvos*module.barrels), expected_hit=expected["hit_probability"],
                observed_salvo=sum(outcomes)/salvos,
                expected_salvo=expected["damage_per_shell"][ammo]*module.barrels,
                standard_error=stdev(outcomes)/math.sqrt(salvos))


def battery_dps(q, by_module, target):
    # quote.mounts orders all surface modules, including torpedoes, as bought.
    surface = [key for key in q.design["modules"] if MODULES[key].weapon]
    total = 0.0
    for key, (gun, _) in zip(surface, q.mounts):
        if key in by_module and by_module[key][target] is not None:
            total += by_module[key][target]["salvo"] * TICKS_PER_SECOND / gun.reload
    return total


def audit(distances, salvos, seed):
    quotes = {kind: quote(preset_design(kind, 6), 6) for kind in HULLS}
    fits = {f"{count}x{key}": quote(dict(preset_design("bb", 6), modules=[key]*count), 6)
            for key, count in (("light2", 4), ("light2", 7), ("heavy3", 1))}
    mounts = {}
    for key, module in GUNS.items():
        gun = V6_GUNS[module.weapon]
        mounts[key] = dict(barrels=module.barrels, price=module.price, mass=module.mass,
                           range=gun.range, base_reload_ticks=gun.reload,
                           raw_he_dps=module.barrels*gun.he*TICKS_PER_SECOND/gun.reload,
                           raw_ap_dps=module.barrels*gun.ap*TICKS_PER_SECOND/gun.reload)
    rows = {}
    for distance in distances:
        by_module = {key: {kind: expected_shot(module, distance, q.hull) for kind, q in quotes.items()}
                     for key, module in GUNS.items()}
        rows[distance] = dict(
            mounts=by_module,
            ships={kind: {t: battery_dps(q, by_module, t) for t in quotes} for kind, q in quotes.items()},
            refits={key: {t: battery_dps(q, by_module, t) for t in quotes} for key, q in fits.items()},
        )
    cases = [("light2", "dd", 4500, "AP"), ("medium3", "ca", 15000, "AP"),
             ("heavy3", "cl", 18000, "AP"), ("light1", "dd", 15000, "HE"),
             ("medium2", "cve", 25000, "HE"), ("heavy2", "bb", 30000, "AP")]
    return dict(mounts=mounts, ranges=rows, seed=seed,
                refits={k: dict(price=q.price, weapon_mass=q.weapon_mass, mass=q.mass,
                                reload_ticks=q.mounts[0][0].reload) for k, q in fits.items()},
                checks=[firing_range(*case, salvos, seed, quotes) for case in cases])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--metres", nargs="+", type=int, default=[5000, 10000, 15000, 20000, 25000, 30000])
    parser.add_argument("--salvos", type=int, default=5000, help="salvos per referee cross-check")
    parser.add_argument("--seed", type=int, default=29)
    args = parser.parse_args()
    if min(args.metres) < 1 or args.salvos < 2:
        parser.error("ranges must be positive and at least two salvos are needed per cross-check")
    print(json.dumps(audit(args.metres, args.salvos, args.seed), indent=2))
