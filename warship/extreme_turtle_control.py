"""Reallocate only the original turtle's compartments and propulsion at the same price."""
from concurrent.futures import ProcessPoolExecutor
from hashlib import sha256
from itertools import product, repeat

if __package__:
    from . import design, match
    from .design_benchmark import save
    from .extreme_fixtures import rosters
    from .extreme_team_benchmark import HERE, MAPS, OPPONENTS, play
    from .gun_team_fixtures import BUDGET, rosters as opponent_rosters
else:
    import design, match
    from design_benchmark import save
    from extreme_fixtures import rosters
    from extreme_team_benchmark import HERE, MAPS, OPPONENTS, play
    from gun_team_fixtures import BUDGET, rosters as opponent_rosters


def main():
    original = rosters()["龟"]
    # Highest cruise speed at exactly 7,980 with the original engine integration
    # and all original equipment, armor, radar and control.
    control = [dict(original[0], power=14, compartments=23.4), *original[1:]]
    old = design.quote(original[0], 6).to_dict()
    trial = [design.quote(b, 6).to_dict() for b in control]
    if old["price"] != trial[0]["price"] or sum(q["price"] for q in trial) != BUDGET:
        raise ValueError("Propulsion control must preserve both the flagship and team budgets")
    enemy = opponent_rosters(148)
    opponents = {k: [design.quote(b, 6).to_dict() for b in enemy[k]] for k in OPPONENTS}
    cases = list(product(("龟·动力对照",), OPPONENTS, MAPS, (7,), (False, True)))
    _, exe = match.resolve_player("strong")
    with ProcessPoolExecutor(2) as pool:
        rows = list(pool.map(play, cases, repeat(trial), (opponents[c[1]] for c in cases), repeat(exe)))
    file = HERE / "results/v6/extreme-turtle-control.json"
    save(dict(meta=dict(seed=7, maps=list(MAPS), opponents=list(OPPONENTS),
                        controller_sha256=sha256(exe.read_bytes()).hexdigest(), budget=BUDGET),
              original_flagship=old, control_team=trial, games=rows), file)
    print(f"{len(rows)} matches saved to {file}")


if __name__ == "__main__":
    main()
