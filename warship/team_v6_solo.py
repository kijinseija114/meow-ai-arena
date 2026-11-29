"""Equal-budget capture rosters with a standard CVE, CV or surface flagship."""

if __package__:
    from .design import preset_design, quote
else:
    from design import preset_design, quote


# Ordered escort seats: DD, CL, CA, BB. Each row gives the mounts added to
# the preset, then the final power, radar, control, armor and compartments.
ESCORTS = {
    "cv": (
        (("torpedo3",), 6, 2, 2, 1, 11),
        (("medium2",), 8, 3, 3, 1.5, 17),
        (("medium3",), 9, 4, 3, 2, 23),
        (("heavy2",), 12, 5, 3, 4, 36.5),
    ),
    "cve": (
        (("torpedo3", "torpedo5"), 8, 3, 3, 1, 21),
        (("medium2", "medium2"), 10, 4, 4, 2, 29.1),
        (("medium3", "medium3"), 10, 5, 4, 2.5, 40),
        (("heavy2", "heavy3"), 13, 6, 4, 5, 56),
    ),
    "cl": (
        (("torpedo3", "torpedo5"), 9, 3, 3, 1, 24),
        (("medium2", "medium2"), 10, 5, 5, 2, 33),
        (("medium3", "medium3"), 10, 5, 5, 3, 45),
        (("heavy2", "heavy3"), 13, 6, 5, 5.5, 63),
    ),
}


def _roster(flagship):
    ships = [preset_design(flagship, 6)]
    for kind, fit in zip(("dd", "cl", "ca", "bb"), ESCORTS[flagship]):
        mounts, power, radar, control, armor, compartments = fit
        escort = preset_design(kind, 6)
        escort["modules"].extend(mounts)
        escort.update(power=power, radar=radar, control=control,
                      armor=armor, compartments=compartments)
        ships.append(escort)

    costs = [quote(ship, 6) for ship in ships]
    if sum(q.price for q in costs) != 29_943:
        raise ValueError(f"The {flagship} roster must spend exactly 29,943 coins")
    if [len(q.hangar_roles) for q in costs] != [{"cv": 6, "cve": 3, "cl": 0}[flagship], 0, 0, 0, 0]:
        raise ValueError(f"Unexpected aircraft complement in the {flagship} roster")
    return ships


def fixtures():
    return [
        dict(id=fixture_id, suite="solo", price=4600, focus=0,
             left=_roster("cve"), right=_roster(opponent))
        for fixture_id, opponent in (("solo_vs_cv", "cv"), ("solo_vs_surface", "cl"))
    ]
