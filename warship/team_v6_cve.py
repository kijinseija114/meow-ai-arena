"""CVE versus an equally priced surface ship in a fixed V6 capture fleet."""
from copy import deepcopy

if __package__:
    from .design import preset_design, quote
else:
    from design import preset_design, quote


def fixtures():
    cve = preset_design("cve", 6)
    allies = [preset_design(kind, 6) for kind in ("dd", "ca", "bb", "cv")]
    # The replacement keeps the standard heavy cruiser's guns, torpedoes and radar.
    replacement = dict(preset_design("ca", 6), integration=1, compartments=38.3)
    opponent = [replacement, *allies]
    reinforced_dd = dict(allies[0], compartments=32.2)

    def cost(ships):
        return sum(quote(ship, 6).price for ship in ships)

    if cost(opponent) != 29_943 or cost([replacement]) != 4_800:
        raise ValueError("Expected a 4,800-coin surface alternative and a 29,943-coin opponent")
    fixtures_by_price = []
    for price, dd in ((4_800, allies[0]), (4_600, reinforced_dd)):
        teammates = [dd, *allies[1:]]
        if price + cost(teammates) != 29_943:
            raise ValueError(f"At CVE price {price}, the roster must spend exactly 29,943 coins")
        fixtures_by_price.append(dict(id=f"carrier_ca_{price}", price=price, focus=0,
                                      left=deepcopy([cve, *teammates]), right=deepcopy(opponent)))
    return fixtures_by_price
