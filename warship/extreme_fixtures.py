"""Original extreme-design flagships and their equal-budget, same-hull controls."""
import json
from pathlib import Path

if __package__:
    from .design import preset_design, quote
    from .gun_team_fixtures import BUDGET
else:
    from design import preset_design, quote
    from gun_team_fixtures import BUDGET


DESIGN_DIR = Path(__file__).resolve().parent / "designs"
EXTREME = ("叠甲", "龟", "你跑不过我信不信", "我顶死你", "平均cv玩家", "风筝")

# Within each flagship hull group both fleets buy identical DD, CL, CA and BB
# escort weapons, armor and systems. Only escort compartments pay for the
# difference between the original design and its standard-hull control.
ESCORT_SYSTEMS = {
    # Increments from the escort's preset power, radar and control.
    "dd": (5, 3, 1), "cve": (3, 3, 2), "bc": (2, 2, 2), "bb": (1, 2, 1), "cv": (0, 1, 1),
}
COMPARTMENTS = {
    # Final compartment settings for CA and BB, respectively.
    "叠甲": (22.0, 74.9), "龟": (21.9, 75.5), "stock_bb": (22.0, 77.7),
    "你跑不过我信不信": (22.0, 74.8), "stock_bc": (21.9, 76.9),
    "我顶死你": (22.0, 64.8), "stock_dd": (22.0, 75.1),
    "平均cv玩家": (22.1, 75.3), "stock_cv": (22.0, 82.7),
    "风筝": (22.0, 48.4), "stock_cve": (22.0, 75.2),
}


def designs():
    """Read the six player-provided JSON blueprints without normalizing or editing them."""
    return {name: json.loads((DESIGN_DIR / (name + ".json")).read_text(encoding="utf-8-sig"))
            for name in EXTREME}


def rosters():
    """Return new five-ship blueprint lists, with the tested flagship always in slot zero."""
    flagships = designs()
    flagships.update({"stock_" + hull: preset_design(hull, 6) for hull in ESCORT_SYSTEMS})
    result = {}
    for name, flagship in flagships.items():
        upgrades = ESCORT_SYSTEMS[flagship["hull"]]
        escorts = [preset_design(hull, 6) for hull in ("dd", "cl", "ca", "bb")]
        for escort in escorts:
            for field, increment in zip(("power", "radar", "control"), upgrades):
                escort[field] += increment
        escorts[2]["compartments"], escorts[3]["compartments"] = COMPARTMENTS[name]
        team = [flagship, *escorts]
        total = sum(quote(blue, 6).price for blue in team)
        if total != BUDGET:
            raise ValueError(f"{name} fleet costs {total}, expected {BUDGET}")
        result[name] = team
    return result
