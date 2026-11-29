"""Aggregate matched light-gun team trials from the test fleet's perspective."""
from collections import Counter, defaultdict
from statistics import mean


TEAM_FIELDS = ("gun_damage", "points", "captures", "held_seconds", "scoring_seconds", "blocked_seconds")
CALIBERS = ("small", "medium", "heavy")
SCENARIO = ("opponent", "map", "seed", "mirror")


def outcome(game):
    if game["winner"] == -1:
        return "draw"
    return "win" if game["winner"] == int(game["mirror"]) else "loss"


def team_means(teams):
    result = {k: round(mean(t[k] for t in teams), 4) for k in TEAM_FIELDS}
    result["guns"] = {}
    for caliber in CALIBERS:
        mounts = [team["guns"][caliber] for team in teams]
        result["guns"][caliber] = {
            "fired": sum(m["fired"] for m in mounts),
            "hits": sum(m["hits"] for m in mounts),
            "mean_damage": round(mean(m["damage"] for m in mounts), 4),
        }
    return result


def grouped_results(games, fields):
    groups = defaultdict(list)
    for game in games:
        groups[tuple(game[k] for k in fields)].append(game)
    result = []
    for key, rows in sorted(groups.items()):
        record = Counter(map(outcome, rows))
        trial = [r["teams"][int(r["mirror"])] for r in rows]
        opponent = [r["teams"][1-int(r["mirror"])] for r in rows]
        result.append(dict(zip(fields, key), games=len(rows), wins=record["win"], losses=record["loss"],
                           draws=record["draw"], win_pct=round(100 * record["win"] / len(rows), 2),
                           fleet=team_means(trial), enemy=team_means(opponent)))
    return result


def summarize(games):
    """Compare price settings only within the same opponent, map, seed and spawn."""
    index = {}
    for g in games:
        key = (g["lineup"], g["price"], *(g[k] for k in SCENARIO))
        if key in index:
            raise ValueError(f"Duplicate game: {key}")
        index[key] = g
    scenarios = sorted({key[2:] for key in index})
    if not scenarios:
        raise ValueError("Empty trial")
    if any((o, m, s, not mirror) not in scenarios for o, m, s, mirror in scenarios):
        raise ValueError("Missing a reverse spawn")
    expected = {(lineup, price, *s) for lineup in ("light", "mixed") for price in (148, 165)
                for s in scenarios}
    if expected != index.keys():
        raise ValueError("Expected both gun lineups and both prices in every scenario")

    # A second run of the same mixed fleet is a determinism check. Do not pool
    # both prices as independent evidence about the mixed fleet.
    for scenario in scenarios:
        low = index[("mixed", 148, *scenario)]
        high = index[("mixed", 165, *scenario)]
        if any(low[k] != high[k] for k in ("tick", "winner", "reason")):
            raise ValueError(f"Unchanged mixed fleet result differs across prices: {scenario}")
        if low["teams"] != high["teams"]:
            raise ValueError(f"Unchanged mixed fleet combat metrics differ across prices: {scenario}")

    comparisons = []
    for before, after in [(("light", 148), ("light", 165)),
                          (("mixed", 148), ("light", 148)), (("mixed", 165), ("light", 165))]:
        transitions = Counter()
        differences = defaultdict(list)
        flips = []
        for scenario in scenarios:
            old, new = index[(*before, *scenario)], index[(*after, *scenario)]
            a, b = outcome(old), outcome(new)
            transitions[f"{a}_to_{b}"] += 1
            if a != b:
                flips.append(dict(zip(SCENARIO, scenario), before=a, after=b))
            seat = int(scenario[-1])
            for k in TEAM_FIELDS:
                differences[k].append(new["teams"][seat][k] - old["teams"][seat][k])
        comparisons.append(dict(before=before, after=after, pairs=len(scenarios),
                                outcomes=dict(sorted(transitions.items())), flips=flips,
                                mean_change={k: round(mean(v), 4) for k, v in differences.items()}))

    mirrored = []
    for lineup, price, opponent, chart, seed, mirror in sorted(index):
        if mirror:
            continue
        home = index[lineup, price, opponent, chart, seed, False]
        away = index[lineup, price, opponent, chart, seed, True]
        mirrored.append(dict(lineup=lineup, price=price, opponent=opponent, map=chart, seed=seed,
                             blue=outcome(home), orange=outcome(away)))
    base = ("lineup", "price")
    return dict(games=len(games), games_excluding_control_repeats=len(games) - len(scenarios),
                mixed_repeat_checks=len(scenarios), overall=grouped_results(games, base),
                by_opponent=grouped_results(games, (*base, "opponent")),
                by_map=grouped_results(games, (*base, "map")),
                by_spawn=grouped_results(games, (*base, "mirror")),
                by_opponent_map=grouped_results(games, (*base, "opponent", "map")),
                mirrored=mirrored, paired_comparisons=comparisons)
