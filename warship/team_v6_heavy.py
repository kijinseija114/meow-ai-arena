"""Equal-cost V6 team fixtures comparing the stock CA, BC and BB in seat zero.

Seats 1–3 are fixed within each background. Seat 4 always uses a CA chassis
and receives the money saved on seat 0. The builds were set from prices alone.
"""

if __package__:
    from .design import preset_design
else:
    from design import preset_design


# With two carriers, the support CA buys detection, steering and durability.
# The three stock teammates cost 16,731; available for seats 0 and 4: 13,212.
AIR_SUPPORT = {
    "bb": dict(radar=4, control=3, armor=2, compartments=22),
    "bc": dict(radar=7, control=6, armor=3.5, compartments=70),
    "ca": dict(radar=9, control=8, armor=4.5, compartments=96.5),
}

# Without carriers, the support CA buys propulsion, extra twin medium mounts
# and compartments. Stock teammates cost 16,667, leaving 13,276 for seats 0 and 4.
SURFACE_SUPPORT = {
    "bb": (9, 0, 28.2),
    "bc": (11, 2, 55.3),
    "ca": (13, 3, 74.2),
}


def _roster(background, focus):
    support = preset_design("ca", 6)
    if background == "air":
        core = ("dd", "cve", "cv")
        support.update(AIR_SUPPORT[focus])
    else:
        core = ("cl", "ca", "bb")
        power, extra_mounts, compartments = SURFACE_SUPPORT[focus]
        support.update(power=power, compartments=compartments)
        support["modules"].extend(["medium2"] * extra_mounts)
    return [preset_design(hull, 6) for hull in (focus, *core)] + [support]


def fixtures():
    return [
        dict(id=f"heavy_{background}_{left}_{right}", price=3455, focus=0,
             left=_roster(background, left), right=_roster(background, right))
        for background in ("air", "surface")
        for left, right in (("bc", "ca"), ("bb", "ca"), ("bc", "bb"))
    ]
