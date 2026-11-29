"""Fixed-budget CL purchase choices for the V6 five-ship team experiment."""
from copy import deepcopy

if __package__:
    from .design import preset_design, quote
else:
    from design import preset_design, quote


BUDGET = 29_943
CL_PRICES = (3_455, 3_800)


def _ship(kind, *, extra=(), **settings):
    ship = preset_design(kind, version=6)
    ship["modules"].extend(extra)
    ship.update(settings)
    return ship


def _cost(team, cl_price, catalog_cl_price):
    return sum(quote(ship, version=6).price +
               (cl_price-catalog_cl_price if ship["hull"]=="cl" else 0)
               for ship in team)


def fixtures():
    """Return fresh blueprints; the match runner applies each global CL price."""
    cl = _ship("cl")
    catalog_cl_price = quote(cl, version=6).price

    # Surface fleet. Three capital ships are common to all lineups. The DD
    # opponent costs exactly as much as the stock CL at its lower test price.
    capitals = [_ship("bb"), _ship("bc"), _ship("bc")]
    dd = _ship("dd", extra=["medium3"], radar=6, compartments=32.6)
    gun_support = _ship("ca", extra=["medium2"], compartments=28.6)
    lean_support = _ship("ca", compartments=21.5)
    surface_opponent = [dd, gun_support, *capitals]

    # Carrier fleet. Both CL teams use an uprated BB engine; the entire
    # surcharge comes out of that ship's compartment allocation.
    escorts = [_ship("dd"), _ship("cve"), _ship("cv")]
    protected_bb = _ship("bb", power=15, compartments=85.8)
    lighter_bb = _ship("bb", power=15, compartments=58.0)
    carrier_opponent = [_ship("ca"), _ship("bb"), *escorts]

    pairs = (
        ("surface_dd", capitals, gun_support, lean_support, surface_opponent),
        ("carrier_ca", escorts, protected_bb, lighter_bb, carrier_opponent),
    )
    result = []
    for name, allies, richer, leaner, opponent in pairs:
        if quote(richer,6).price-quote(leaner,6).price != CL_PRICES[1]-CL_PRICES[0]:
            raise ValueError(f"{name}: teammate cost difference must absorb the CL price change")
        if any(ship["hull"]=="cl" for ship in opponent):
            raise ValueError(f"{name}: opponent must be independent of the CL price")
        for price, teammate in zip(CL_PRICES, (richer,leaner)):
            left = [cl, teammate, *allies]
            if any(_cost(team,price,catalog_cl_price)!=BUDGET for team in (left,opponent)):
                raise ValueError(f"{name} at {price}: both teams must spend exactly {BUDGET}")
            result.append(dict(id=f"{name}_{price}",price=price,focus=0,
                               left=deepcopy(left),right=deepcopy(opponent)))
    return result
