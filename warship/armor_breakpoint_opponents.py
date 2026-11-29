"""Two fixed opposition fleets for the V6 armor breakpoint experiment."""

if __package__:
    from .design import preset_design, quote
    from .gun_team_fixtures import BUDGET
else:
    from design import preset_design, quote
    from gun_team_fixtures import BUDGET


# The seat, hull, machinery, armor and even the price of each ship are matched.
# Compartment settings cover the small differences in battery price and weight.
# Columns: hull, price, medium battery and compartments, then heavy/torpedo equivalents.
LOADOUTS = (
    ("dd", 3042, ("medium2",)*4, 28.9, ("torpedo5",)*4, 26.4),
    ("cl", 3868, ("medium3",)*2 + ("medium2",), 31.9, ("torpedo5",)*2 + ("heavy2",), 35.3),
    ("ca", 5864, ("medium3",)*4, 41.7, ("torpedo5",) + ("heavy3",)*2, 37.9),
    ("bc", 7734, ("medium3",)*5, 49.6, ("heavy3",)*3, 46.5),
    ("bb", 9435, ("medium3",)*6 + ("medium2",), 56.0, ("heavy3",)*4, 52.6),
)


def opponent_rosters():
    fleets = {"medium": [], "heavy_torpedo": []}
    for hull, price, medium, medium_c, heavy, heavy_c in LOADOUTS:
        base = preset_design(hull, 6)
        base["power"] += 1
        base["radar"] += 2
        base["control"] += 1
        for side, modules, compartments in (("medium", medium, medium_c),
                                           ("heavy_torpedo", heavy, heavy_c)):
            ship = dict(base, modules=list(modules), compartments=compartments)
            if quote(ship, 6).price != price:
                raise ValueError(f"Unexpected {side} {hull} price; expected {price}")
            fleets[side].append(ship)
    if sum(row[1] for row in LOADOUTS) != BUDGET:
        raise ValueError("Opponents must each spend exactly 29,943")
    return fleets
