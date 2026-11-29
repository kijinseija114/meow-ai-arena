"""Hold the original armored flagship's machinery and guns fixed at five armor levels."""
from copy import deepcopy

if __package__:
    from .design import quote
    from .extreme_fixtures import rosters
    from .gun_team_fixtures import BUDGET
else:
    from design import quote
    from extreme_fixtures import rosters
    from gun_team_fixtures import BUDGET


# Final compartment settings for the original DD / CL / CA / BB escorts.
# Split saved coins equally, to within one coin per escort. Where the shipyard
# rounds multiple settings to the same quote, use the smallest increment.
ESCORT_COMPARTMENTS = {
    5: (49.0, 52.1, 55.7, 103.5),
    6: (42.3, 45.9, 49.9, 98.6),
    7: (35.0, 39.2, 43.5, 93.3),
    8: (27.3, 32.0, 36.8, 87.5),
    10: (10, 16, 22.0, 74.9),
}


def trial_rosters():
    """Return independent, full-budget blueprints, with the tested BB in slot zero."""
    original = rosters()["叠甲"]
    original_prices = [quote(ship, 6).price for ship in original]
    teams = {}
    for armor, compartments in ESCORT_COMPARTMENTS.items():
        ships = deepcopy(original)
        ships[0]["armor"] = armor
        for escort, settings in zip(ships[1:], compartments):
            escort["compartments"] = settings
        prices = [quote(ship, 6).price for ship in ships]
        increases = [new - old for new, old in zip(prices[1:], original_prices[1:])]
        if sum(prices) != BUDGET or min(increases) < 0 or max(increases) - min(increases) > 1:
            raise ValueError(f"Invalid escort compensation for armor {armor}: {prices}")
        if armor == 10 and ships != original:
            raise ValueError("Armor 10 must reproduce the original fleet")
        teams[armor] = ships
    return teams
