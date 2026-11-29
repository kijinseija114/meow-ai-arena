"""Fixed, fully funded five-ship rosters for the V6 twin light gun price trial."""
from dataclasses import replace
from unittest.mock import patch

if __package__:
    from .design import MODULES, preset_design, quote
else:
    from design import MODULES, preset_design, quote


BUDGET = 29_943
PRICES = (148, 165)


def light2_price(price):
    """Override the module price in one worker for the duration of its match."""
    if price not in PRICES:
        raise ValueError(f"Expected a twin light mount price in {PRICES}, got {price}")
    return patch.dict(MODULES, light2=replace(MODULES["light2"], price=price))


# Both candidates have the same hulls, propulsion, sensors, armor and torpedo loadouts.
# Columns are hull, number of twin light mounts, mixed battery, common torpedo racks.
CANDIDATES = (
    ("dd", 4, ("medium2",)*2, ("torpedo5",)*3),
    ("cl", 7, ("medium3",)*3, ("torpedo3",)),
    ("ca", 11, ("medium3",)*3 + ("heavy2",), ("torpedo5",)),
    ("bc", 11, ("heavy2",)*2 + ("heavy3",), ()),
    ("bb", 14, ("heavy3",)*3 + ("medium2",), ()),
)


def candidate(stacked, price):
    # At 165 all 47 mounts remain fitted. CA and BB lose compartment upgrades
    # worth exactly 47 * 17 credits in total, including their weight surcharges.
    ca, bb = ({148: (55.9, 71.2), 165: (21.0, 34.8)}[price] if stacked else (55.9, 72.9))
    result = []
    for hull, count, mixed, torpedoes in CANDIDATES:
        ship = preset_design(hull, 6)
        guns = ("light2",)*count if stacked else mixed
        ship["modules"] = list(torpedoes + guns)
        ship["power"] += 1
        ship["radar"] += 2
        ship["control"] += 1
        if hull == "ca":
            ship["compartments"] = ca
        elif hull == "bb":
            ship["compartments"] = bb
        result.append(ship)
    return result


def opponent(hull, *, systems=None, extra=(), compartments=None):
    ship = preset_design(hull, 6)
    # Preserve the stock light barrel count while keeping opponents independent of the trial price.
    ship["modules"] = [m for original in ship["modules"]
                       for m in (("light1", "light1") if original == "light2" else (original,))]
    ship["modules"].extend(extra)
    if systems:
        ship.update(zip(("power", "radar", "control"), systems))
    if compartments is not None:
        ship["compartments"] = compartments
    return ship


def rosters(price):
    """Return independent full blueprints and validate all five budgets at the named price."""
    fleets = dict(
        stack=candidate(True, price), mixed=candidate(False, price),
        mobile=[
            opponent("dd", systems=(10, 5, 4), extra=("torpedo5",), compartments=20),
            opponent("cl", systems=(12, 6, 5), extra=("medium3",), compartments=26),
            opponent("cl", systems=(12, 6, 5), extra=("torpedo3",), compartments=26),
            opponent("ca", systems=(13, 7, 5), extra=("medium3",), compartments=28.1),
            opponent("ca", systems=(13, 7, 5), extra=("torpedo5",), compartments=29.6),
        ],
        armored=[
            opponent("dd"), opponent("ca"), opponent("bc", compartments=27.2),
            opponent("bb"), opponent("bb", compartments=30),
        ],
        air=[
            opponent("dd", systems=(7, 3, 3), compartments=15),
            opponent("cl", systems=(9, 4, 3), compartments=25.6),
            opponent("ca", systems=(10, 4, 3), compartments=43), opponent("bb"), opponent("cv"),
        ],
    )
    with light2_price(price):
        for name, fleet in fleets.items():
            total = sum(quote(ship, 6).price for ship in fleet)
            mounts = sum(ship["modules"].count("light2") for ship in fleet)
            if len(fleet) != 5 or total != BUDGET or mounts != (47 if name == "stack" else 0):
                raise ValueError(f"Invalid {name} roster at {price}: {len(fleet)} hulls, {total} credits, {mounts} light2")
    return fleets
