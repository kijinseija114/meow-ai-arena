"""Paired seven-class duels with two independent copies of the V6 strong C++ trainer."""
import argparse
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from itertools import combinations_with_replacement
import hashlib
from pathlib import Path

if __package__:
    from .design import quote, preset_design
    from .design_benchmark import save
    from .match import fleet_match, resolve_player
    from .simulation import MAPS
else:
    from design import quote, preset_design
    from design_benchmark import save
    from match import fleet_match, resolve_player
    from simulation import MAPS


HERE = Path(__file__).resolve().parent
HULLS = ("dd","cl","ca","bc","bb","cve","cv")
ARMS = ("gun","ship_torpedo","air_bomb","air_torpedo")
PROBE_PAIRS = (("dd","ca"),("dd","cl"),("ca","bb"),("bc","bb"),("dd","cv"),("cve","cv"))


def arm(kind, airborne):
    if airborne:
        return "air_torpedo" if kind=="torpedo" else "air_bomb"
    return "ship_torpedo" if kind=="torpedo" else "gun"


class ImpactCounts:
    def __init__(self):
        self.by_seat = [{k:Counter() for k in ARMS} for _ in range(2)]
        self.vital = [Counter(), Counter()]
        self.hp = []

    def __call__(self, game):
        for e in game.events:
            typ=e["type"]
            if typ in ("fire","hit","splash"):
                m=self.by_seat[e["owner"]][arm(e["kind"],"group" in e)]
                if typ=="fire":
                    m["fired"]+=e["count"]
                elif typ=="splash":
                    m["miss"]+=1
                else:
                    m["hit"]+=1
                    m["damage"]+=e["damage"]
            elif typ=="storm":
                self.vital[e["target"]]["storm"]+=e["damage"]
            elif typ=="plane_down":
                self.vital[e["owner"]]["planes_lost"]+=e["count"]
            elif typ=="launch":
                self.vital[e["owner"]]["launches"]+=1
        if game.result is None:
            return
        for shot in game.arsenal.shots:
            self.by_seat[shot.owner][arm(shot.weapon.kind,shot.group>=0)]["pending"]+=1
        for rack in self.by_seat:
            for m in rack.values():
                if m["fired"]!=m["hit"]+m["miss"]+m["pending"]:
                    raise RuntimeError(f"Unaccounted ordnance at the terminal tick: {m}")
        self.hp=[round(s.hp,3) for s in game.ships]


def run_case(case):
    kinds,chart,seed,exe,budget,scale=case[:6]
    designs=[None,None]
    if len(case)>6:
        label,seat,blueprint=case[6:]
        designs[seat]=blueprint
    record=ImpactCounts()
    _,result=fleet_match("ffa",[exe,exe],kinds,chart,seed=seed,designs=designs,budget=budget,
                         rules_version=6,hit_scale=scale,on_tick=record)
    if "faults" in result or len(record.hp)!=2:
        raise RuntimeError(f"Match failed for {kinds}, {chart}, {seed}: {result}")
    row=dict(kinds=kinds,map=chart,seed=seed,hp=record.hp,
                armament=[{k:{field:round(v,4) for field,v in m.items()} for k,m in rack.items() if m}
                          for rack in record.by_seat],
                vital=[{k:round(v,4) for k,v in m.items()} for m in record.vital],**result)
    if len(case)>6:
        row.update(refit=label,refit_seat=seat)
    return row


def refit_blueprints():
    options={}
    for label,kind,opponent in (("bc_mixed","bc","ca"),("bb_mixed","bb","dd"),
                                ("bb_power","bb","dd"),("cve_strike","cve","cl")):
        raw=preset_design(kind,6)
        if label in ("bc_mixed","bb_mixed"):
            mounts=raw["modules"]
            mounts[mounts.index("heavy2" if kind=="bc" else "heavy3")]="medium3"
        elif label=="bb_power":
            raw["power"]+=1
        else:
            raw["modules"].remove("hangar_fighter")
        options[label]=dict(opponent=opponent,quote=quote(raw,6).to_dict())
    return options


def extra_cases(args,exe,budget,refits):
    for label,item in refits.items():
        q=item["quote"]
        for chart in args.maps:
            for seed in args.seeds:
                for seat in (0,1):
                    kinds=(q["hull"],item["opponent"]) if seat==0 else (item["opponent"],q["hull"])
                    yield kinds,chart,seed,exe,budget,args.hit_scale,label,seat,q["design"]


def schedule(args,exe,budget):
    pairs=PROBE_PAIRS if args.probe else combinations_with_replacement(HULLS,2)
    for a,b in pairs:
        seats=((a,b),(b,a)) if a!=b or args.mirror_self else ((a,b),)
        for chart in args.maps:
            for seed in args.seeds:
                for kinds in seats:
                    yield kinds,chart,seed,exe,budget,args.hit_scale


def rate(counts):
    hits=counts["hit"]
    settled=hits+counts["miss"]
    return dict(fired=counts["fired"],settled=settled,hits=hits,misses=counts["miss"],
                pending=counts["pending"],damage=round(counts["damage"],3),
                hit_rate=round(hits/settled,6) if settled else None)


def summarize(rows,prices):
    impacts={k:Counter() for k in ARMS}
    by_hull={k:{name:Counter() for name in ARMS} for k in HULLS}
    matchups={}
    standings={k:Counter() for k in HULLS}
    for row in rows:
        a,b=row["kinds"]
        pair=tuple(sorted((a,b),key=HULLS.index))
        tally=matchups.setdefault(pair,dict(first=0,second=0,draws=0))
        winner=row["winner"]
        if winner<0:
            tally["draws"]+=1
        elif a==b:
            tally["first" if winner==0 else "second"]+=1
        else:
            tally["first" if row["kinds"][winner]==pair[0] else "second"]+=1
        for seat,k in enumerate((a,b)):
            if a!=b:
                standings[k]["games"]+=1
                standings[k]["wins" if winner==seat else "draws" if winner<0 else "losses"]+=1
            for category,m in row["armament"][seat].items():
                impacts[category].update(m)
                by_hull[k][category].update(m)
    total=sum(impacts.values(),Counter())
    # The exact integer threshold avoids rounding a borderline measurement.
    resolved=total["hit"]+total["miss"]
    trigger=resolved>=500 and 4*total["hit"]<resolved
    scores={}
    for k,m in standings.items():
        if m["games"]:
            scores[k]=dict(games=m["games"],wins=m["wins"],draws=m["draws"],losses=m["losses"],price=prices[k],
                           win_rate=round(m["wins"]/m["games"],6),
                           win_percentage_points_per_1000_coins=round(100000*m["wins"]/(m["games"]*prices[k]),3))
    return dict(overall=rate(total),by_arm={k:rate(m) for k,m in impacts.items()},
                by_hull={k:{c:rate(m) for c,m in groups.items()} for k,groups in by_hull.items()},
                pairs=[dict(kinds=pair,**tally) for pair,tally in matchups.items()],
                cross_only=scores,hit_probe_trigger=trigger)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--maps",nargs="+",choices=MAPS,default=["strait","atoll"])
    parser.add_argument("--seeds",nargs="+",type=int,default=[7,31])
    parser.add_argument("--workers",type=int,default=4)
    parser.add_argument("--hit-scale",type=float,choices=[1.0,1.15],default=1.0)
    parser.add_argument("--mirror-self",action="store_true",
                        help="play a second, seat-swapped leg even for identical stock designs")
    mode=parser.add_mutually_exclusive_group()
    mode.add_argument("--probe",action="store_true",help="six representative pairs, both seat orders")
    mode.add_argument("--refits",action="store_true",help="four proposed designs against their stock matchup")
    parser.add_argument("--output",type=Path)
    args=parser.parse_args()
    if args.workers<1 or len(set(args.maps))!=len(args.maps) or len(set(args.seeds))!=len(args.seeds):
        parser.error("use positive workers and distinct maps and seeds")
    presets={k:quote(preset_design(k,version=6),version=6).to_dict() for k in HULLS}
    prices={k:q["price"] for k,q in presets.items()}
    budget=max(prices.values())
    _,exe=resolve_player("strong")
    hashes={p:hashlib.sha256((HERE/p).read_bytes()).hexdigest() for p in
            ("strong.cpp","baseline.cpp","warship.hpp","design.py","simulation.py","fleet.py",
             "weapons.py","aviation.py","protocol.py","match.py")}
    refits=refit_blueprints() if args.refits else {}
    cases=list(extra_cases(args,exe,budget,refits) if args.refits else schedule(args,exe,budget))
    rows=[]
    with ProcessPoolExecutor(args.workers) as pool:
        for index,row in enumerate(pool.map(run_case,cases)):
            if args.mirror_self:
                # Cases within each map/seed are adjacent. This distinguishes the
                # two participants when both seats use identical designs and bots.
                row["swapped"] = bool(index % 2)
            rows.append(row)
            if len(rows)%8==0 or len(rows)==len(cases):
                print(f"{len(rows)}/{len(cases)}",flush=True)
    if args.refits:
        summary={}
        for label in refits:
            attempts=[r for r in rows if r["refit"]==label]
            summary[label]=dict(games=len(attempts),wins=sum(r["winner"]==r["refit_seat"] for r in attempts),
                                draws=sum(r["winner"]<0 for r in attempts))
    else:
        summary=summarize(rows,prices)
    report=dict(rules_version=6,bot="strong",binary_sha256=hashlib.sha256(exe.read_bytes()).hexdigest(),
                source_sha256=hashes,hit_scale=args.hit_scale,maps=args.maps,seeds=args.seeds,budget=budget,
                presets=presets,probe=args.probe,summary=summary,games=rows)
    if args.refits:
        report["refits"]=refits
    if args.mirror_self:
        report["mirror_self"]=True
    label="refits" if args.refits else "probe" if args.probe else "matrix"
    suffix=f"{label}-{args.hit_scale:g}"
    out=args.output or HERE/"results"/"v6"/(suffix+("-mirrored" if args.mirror_self else "")+".json")
    save(report,out)
    print(out.resolve(),summary.get("overall",summary),flush=True)


if __name__=="__main__":
    main()
