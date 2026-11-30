"""Challenge the league's surface reference with three independently authored full-budget fleets."""
from concurrent.futures import ProcessPoolExecutor
from hashlib import sha256
from itertools import product
from pathlib import Path

from .air_wing_league import HERE, play, rosters, summaries
from .design import quote
from .design_benchmark import save
from .gun_team_fixtures import rosters as gun_fleets
from .match import resolve_player
from .team_v6_benchmark import BUDGET, SOURCES
from .team_v6_solo import _roster


def main():
    source = gun_fleets(148)
    raw = {"single_cv": _roster("cv"), "mobile": source["mobile"], "armored": source["armored"]}
    fleets = {k: [quote(b, 6).to_dict() for b in ships] for k, ships in raw.items()}
    reference = rosters()["surface"]
    for name, ships in fleets.items():
        if len(ships) != 5 or sum(s["price"] for s in ships) != BUDGET or any(s["hangar_roles"] for s in ships[1:]):
            raise ValueError(f"Bad challenger fixture {name}")
    _, exe = resolve_player("strong")
    maps = ("strait", "fjord", "coral")
    cases = [(n, "surface", m, 7, rev) for n, m, rev in product(fleets, maps, (False, True))]
    sources = (*SOURCES, "air_wing_league.py", Path(__file__).name, "gun_team_fixtures.py",
               "gun_team_metrics.py", "team_v6_air.py", "team_v6_solo.py")
    meta = dict(maps=maps, seed=7, rules=6, budget=BUDGET, controller="strong",
                executable_sha256=sha256(exe.read_bytes()).hexdigest(),
                source_sha256={s:sha256((HERE/s).read_bytes()).hexdigest() for s in sources})
    with ProcessPoolExecutor(2) as pool:
        jobs = [pool.submit(play, case, [fleets[case[0]], reference], exe) for case in cases]
        games = [job.result() for job in jobs]
    save(dict(meta=meta, rosters=dict(fleets, surface=reference), summary=summaries(games), games=games),
         HERE/"results/v6/air-wing-crosscheck.json")


if __name__ == "__main__":
    main()
