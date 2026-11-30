"""V5 and V6 shipyards. Coins and displacement are fictional arena design units."""
from dataclasses import asdict, dataclass, replace
from decimal import Decimal
from fractions import Fraction
import math

if __package__:
    from .simulation import HULLS, HULLS_V6, V6_VISION_DIVISOR, Hull
    from .weapons import SMALL, MEDIUM, HEAVY, TORPEDO, V6_AIR_TORPEDO, V6_GUNS, V6_SURFACE_WEAPONS
else:
    from simulation import HULLS, HULLS_V6, V6_VISION_DIVISOR, Hull
    from weapons import SMALL, MEDIUM, HEAVY, TORPEDO, V6_AIR_TORPEDO, V6_GUNS, V6_SURFACE_WEAPONS


@dataclass(frozen=True)
class Module:
    mass: int
    price: int
    weapon: object = None
    barrels: int = 0
    role: str = ""


MODULES = {
    "light1": Module(3, 80, SMALL, 1), "light2": Module(5, 148, SMALL, 2),
    "medium2": Module(13, 255, MEDIUM, 2), "medium3": Module(18, 365, MEDIUM, 3),
    "heavy2": Module(25, 425, HEAVY, 2), "heavy3": Module(35, 610, HEAVY, 3),
    "torpedo3": Module(9, 170, TORPEDO, 3), "torpedo5": Module(14, 260, TORPEDO, 5),
    "hangar_fighter": Module(18, 430, role="fighter"),
    "hangar_bomber": Module(24, 690, role="bomber"),
    "hangar_torpedo": Module(22, 720, role="torpedo"),
}

RANGES = {
    "power": (1, 20, 1), "integration": (0, 5, 1), "radar": (0, 10, 1),
    "control": (0, 10, 1), "compartments": (0, 200, 0.1), "armor": (0, 10, 0.1),
}


@dataclass(frozen=True)
class Frame:
    mass: int
    price: int
    modules: tuple
    power: int
    integration: int
    radar: int
    control: int
    compartments: int
    armor: float


HANGARS = ("hangar_fighter", "hangar_bomber", "hangar_torpedo")
FRAMES = {
    "dd": Frame(47, 300, ("torpedo5",)*3 + ("light1",)*2, 6, 1, 2, 2, 10, 1),
    "ca": Frame(108, 650, ("medium3",)*4 + ("torpedo5",), 9, 2, 4, 3, 22, 2),
    # Five standard mounts reproduce the nine heavy and three light barrels of the V4 BB.
    "bb": Frame(175, 1200, ("heavy3",)*3 + ("light2", "light1"), 12, 2, 5, 3, 36, 4),
    "cve": Frame(87, 600, HANGARS, 8, 2, 4, 3, 14, 1),
    "cv": Frame(136, 950, HANGARS*2, 11, 3, 5, 3, 24, 2),
}

FRAMES_V6 = {
    **FRAMES,
    "cve": replace(FRAMES["cve"], price=400),
    "cl": Frame(76, 475, ("medium2",)*3 + ("light2",)*2 + ("torpedo3",), 8, 1, 3, 3, 16, 1.5),
    "bc": Frame(145, 930, ("heavy2",)*3 + ("light2",)*2, 11, 2, 5, 3, 30, 3),
}
# Share (inclusive endpoints), surface firing rate, structure. Above the last
# endpoint both factors immediately become 0.50, even just above 60%.
WEIGHT_CURVE = ((0, 120, 110), (30, 100, 100), (40, 100, 100),
                (50, 85, 90), (60, 60, 50))


def _frames(version):
    if type(version) is not int or version not in (5, 6):
        raise ValueError("shipyard version must be 5 or 6")
    return FRAMES_V6 if version == 6 else FRAMES


def preset_design(kind, version=5):
    frames = _frames(version)
    if not isinstance(kind, str) or kind not in frames:
        raise ValueError("hull must be one of " + ", ".join(frames))
    frame = frames[kind]
    return dict(name=kind.upper(), hull=kind, modules=list(frame.modules),
                **{key: getattr(frame, key) for key in RANGES})


def default_budgets(prices, version=5):
    # V6 keeps the team purchasing limit fixed as individual chassis are repriced.
    team = 29_943 if version == 6 else sum(prices[kind] for kind in FRAMES)
    return {"team": team, "ffa": max(prices.values())}


def catalog(version=5):
    presets = {k: preset_design(k, version) for k in _frames(version)}
    prices = {k: quote(blueprint, version).price for k, blueprint in presets.items()}
    result = dict(modules={key: dict(mass=m.mass, price=m.price, kind=m.weapon.kind if m.weapon else "hangar",
                                   barrels=m.barrels, role=m.role) for key, m in MODULES.items()},
                ranges={k: dict(min=lo, max=hi, step=step) for k, (lo, hi, step) in RANGES.items()},
                presets=presets, preset_prices=prices, budgets=default_budgets(prices, version))
    if version == 6:
        result["torpedo_speeds"] = dict(ship=V6_SURFACE_WEAPONS[TORPEDO].torpedo_speed,
                                        aircraft=TORPEDO.torpedo_speed)
        result["air_torpedo_arming_distance"] = V6_AIR_TORPEDO.arming_distance
        result["gun_profiles"] = {
            w.kind: dict(he=w.he, he_floor=w.he_floor, ap=w.ap, overpenetration=w.overpenetration,
                         overpen_ratio=w.overpen_ratio, ap_armor_factor=w.ap_armor_factor)
            for w in V6_GUNS.values()
        }
        result["weight_curve"] = [dict(share=s/100, fire_rate_factor=f/100, structure_factor=h/100)
                                  for s, f, h in WEIGHT_CURVE]
        result["over_60"] = dict(fire_rate_factor=0.5, structure_factor=0.5)
    return result


def _number(key, value):
    lo, hi, step = RANGES[key]
    if type(value) not in (int, float, Decimal):
        raise ValueError(f"{key} must be a number")
    num = Decimal(str(value))
    if not num.is_finite() or num < lo or num > hi or num != num.quantize(Decimal(str(step))):
        raise ValueError(f"{key} must be in [{lo}, {hi}] in steps of {step}")
    return int(num) if step == 1 else float(num)


def _blueprint(raw, version):
    if not isinstance(raw, dict):
        raise ValueError("ship design must be an object")
    kind = raw.get("hull")
    blue = preset_design(kind, version)
    unknown = set(raw) - blue.keys()
    if unknown:
        raise ValueError("unknown design field: " + ", ".join(map(str, unknown)))
    blue.update(raw)
    name = blue["name"]
    if not isinstance(name, str) or not name.strip() or not name.isprintable() or len(name) > 64:
        raise ValueError("name must have 1..64 printable characters")
    if not isinstance(blue["modules"], (list, tuple)):
        raise ValueError("modules must be a list of module IDs")
    for mid in blue["modules"]:
        if not isinstance(mid, str) or mid not in MODULES:
            raise ValueError(f"unknown module: {mid!r}")
    blue["modules"] = list(blue["modules"])
    for key in RANGES:
        blue[key] = _number(key, blue[key])
    return blue


def _weights(blue):
    """Exact rational arithmetic through both displacement surcharges and the 40% check."""
    p, i = blue["power"], blue["integration"]
    engine = Fraction(4*p, 1) + Fraction(45*p*p, 100)
    weights = {
        "frame": FRAMES_V6[blue["hull"]].mass,
        "weapons": sum(MODULES[m].mass for m in blue["modules"]),
        "power": engine / (1 + Fraction(16*i, 100)),
        "radar": Fraction(3*blue["radar"], 2),
        "control": Fraction(4*blue["control"], 5),
    }
    bare = sum(weights.values())
    weights["compartments"] = bare * Fraction(str(blue["compartments"])) / 400
    weights["armor"] = (bare + weights["compartments"]) * Fraction(str(blue["armor"])) / 20
    return weights


# Each stock frame has a measured V4 reference point. Designs on that frame
# move continuously away from it as payload, systems and displacement change.
REFERENCE_WEIGHTS = {k: _weights(preset_design(k, 6)) for k in FRAMES_V6}


def _prices(blue, weights, total, version):
    p, i, r, c = (blue[k] for k in ("power", "integration", "radar", "control"))
    comp, armor = (Fraction(str(blue[k])) for k in ("compartments", "armor"))
    return {
        "frame": _frames(version)[blue["hull"]].price,
        "weapons": sum(MODULES[m].price for m in blue["modules"]),
        "power": math.ceil((70*p + 4*p*p) * (1 + Fraction(28*i + 13*i*i, 100))),
        "radar": 55*r + 9*r*r,
        "control": math.ceil(total * Fraction(8*c + 2*c*c, 100)),
        "compartments": math.ceil(8*comp + Fraction(5, 2)*weights["compartments"]),
        "armor": math.ceil(6*weights["armor"] + 10*armor*armor),
    }


def _control_gain(level):
    return 1 + 1.6*level/(level+4)


def _performance(blue, weights, total, version):
    kind = blue["hull"]
    original = (HULLS_V6 if version == 6 else HULLS)[kind]
    stock = FRAMES_V6[kind]
    ref = REFERENCE_WEIGHTS[kind]
    ref_total = sum(ref.values())
    relative_mass = float(total/ref_total)
    bare = total - weights["compartments"] - weights["armor"]
    bare_ratio = float(bare/(ref_total-ref["compartments"]-ref["armor"]))
    relative_power = blue["power"]/stock.power
    response = _control_gain(blue["control"])/_control_gain(stock.control) / relative_mass**0.65
    radar_step = 2500 // V6_VISION_DIVISOR if version == 6 else 2500
    return Hull(
        hp=round((original.hp-stock.compartments)*bare_ratio**0.45 + blue["compartments"], 1),
        armor=blue["armor"], radius=round(original.radius*relative_mass**(1/3)),
        delay=max(1, round(original.delay/response)),
        throttle_rate=round(original.throttle_rate*response, 3),
        rudder_rate=round(original.rudder_rate*response, 3),
        mass=original.mass*relative_mass,
        cruise=round(original.cruise*math.sqrt(relative_power)/relative_mass**0.32),
        drive=original.drive*relative_power, turn_rate=round(original.turn_rate/relative_mass**0.42, 3),
        search=original.search + radar_step*(blue["radar"]-stock.radar),
        signature=round(original.signature*relative_mass**0.3, 6),
    )


@dataclass(frozen=True)
class DesignQuote:
    name: str
    kind: str
    price: int
    mass: float
    weapon_mass: float
    weapon_share: float
    hull: Hull
    mounts: tuple
    hangar_roles: tuple
    _design: tuple
    _weights: tuple
    _prices: tuple
    version: int
    fire_rate_factor: float
    structure_factor: float

    @property
    def design(self):
        data = dict(self._design)
        data["modules"] = list(data["modules"])
        return data

    @property
    def weights(self):
        return dict(self._weights)

    @property
    def prices(self):
        return dict(self._prices)

    def to_dict(self):
        record = dict(name=self.name, hull=self.kind, price=self.price, mass=self.mass,
                    weapon_mass=self.weapon_mass, weapon_share=self.weapon_share,
                    design=self.design, weights=self.weights, prices=self.prices, stats=asdict(self.hull),
                    mounts=[dict(id=i, kind=w.kind, barrels=n, range=w.range, reload=w.reload)
                            for i, (w, n) in enumerate(self.mounts)], hangar_roles=list(self.hangar_roles))
        if self.version == 6:
            record.update(fire_rate_factor=self.fire_rate_factor, structure_factor=self.structure_factor)
        return record


def weight_factors(share):
    """Convert exact weapon share to firing-rate and HP multipliers."""
    percent = 100 * share
    for low, high in zip(WEIGHT_CURVE, WEIGHT_CURVE[1:]):
        if percent <= high[0]:
            progress = (percent-low[0])/(high[0]-low[0])
            return tuple((start+(end-start)*progress)/100 for start, end in zip(low[1:], high[1:]))
    return Fraction(1, 2), Fraction(1, 2)


def quote(design, version=5):
    blue = _blueprint(design, version)
    weights = _weights(blue)
    total = sum(weights.values())
    share = weights["weapons"]/total
    if version == 5 and share > Fraction(2, 5):
        raise ValueError(f"weapons and hangars exceed 40% of displacement ({100*float(share):.2f}%)")
    prices = _prices(blue, weights, total, version)
    items = [MODULES[mid] for mid in blue["modules"]]
    hull = _performance(blue, weights, total, version)
    mounts = tuple((m.weapon, m.barrels) for m in items if m.weapon)
    fire, structure = weight_factors(share) if version == 6 else (1, 1)
    if version == 6:
        hull = replace(hull, hp=round(hull.hp*float(structure), 1))
        weapons = {w for w, _ in mounts}
        modified = {w: replace(V6_SURFACE_WEAPONS[w], reload=math.ceil(w.reload/fire)) for w in weapons}
        mounts = tuple((modified[w], n) for w, n in mounts)
    return DesignQuote(
        name=blue["name"], kind=blue["hull"], price=sum(prices.values()),
        _design=tuple(dict(blue, modules=tuple(blue["modules"])).items()),
        mass=round(float(total), 6), weapon_mass=weights["weapons"],
        weapon_share=float(share), hull=hull, mounts=mounts, version=version,
        fire_rate_factor=float(fire), structure_factor=float(structure),
        hangar_roles=tuple(m.role for m in items if m.role), _prices=tuple(prices.items()),
        _weights=tuple((key, round(float(value), 6)) for key, value in weights.items()),
    )
