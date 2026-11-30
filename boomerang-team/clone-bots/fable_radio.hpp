#pragma once

#include "dart.hpp"

// Fable's team radio (dispatches/fable_team.md). An intent endpoint is never a
// position report. The referee delivers the previous tick's packet to teammates.
namespace clone_team {
using namespace dart;

struct XY { i64 x, y; };
enum Report { Silent, Position, Throw, Dash };

inline XY endpoint(XY start, XY unit, i64 distance) {
    return {start.x + unit.x * distance / UNIT, start.y + unit.y * distance / UNIT};
}

inline i64 broadcast(const GameInfo& gi, const Obs& o, const Action& a) {
    const Player& me = o.me();
    if (!me.alive || gi.cfg.msg_max < 65535) return 0;
    XY target{me.x, me.y}, unit;
    Report kind = Position;
    if (me.st == S_FREE && scale_to(a.ax, a.ay, UNIT, unit.x, unit.y)) {
        if (a.act == A_THROW && o.my_dart().st == D_HAND) {
            // Same 100 mm backoff and 300 mm border as Fable's final player.cpp.
            for (i64 length = gi.cfg.range; length > 0; length -= 100) {
                XY p = endpoint(target, unit, length);
                if (p.x >= 300 && p.x <= gi.M().width() - 300 &&
                    p.y >= 300 && p.y <= gi.M().height() - 300) {
                    kind = Throw;
                    target = p;
                    break;
                }
            }
        } else if (a.act == A_DASH && me.cd == 0) {
            kind = Dash;
            target = endpoint(target, unit, gi.cfg.dash_t * gi.cfg.dash_v);
        }
    }
    return iclamp(target.x / 250, 0, 127) + 128 * iclamp(target.y / 250, 0, 127) + 16384 * kind;
}

struct FlightLane {
    XY start{}, end{};
    i64 until = -1;
    bool contains(XY p) const {
        return seg_near_origin(start.x - p.x, start.y - p.y, end.x - p.x, end.y - p.y, 1200);
    }
};

struct Teammate {
    XY reported{}, dash_end{};
    i64 position_at = -100, dash_until = -1;
    FlightLane shot;

    XY position(const Player& seen, i64 tick, i64 delay) const {
        if (tick - position_at <= delay) return reported;
        return {seen.x, seen.y};
    }
    void receive(const Player& seen, i64 tick, const Config& cf) {
        if (!seen.alive) { *this = Teammate(); return; }
        if (!tick) return;
        const i64 msg = seen.msg;
        const XY point{(msg & 127) * 250 + 125, ((msg >> 7) & 127) * 250 + 125};
        switch (msg >> 14) {
        case Position:
            reported = point;
            position_at = tick - 1;
            break;
        case Throw:
            shot = {position(seen, tick, cf.delay), point, tick - 1 + 16};
            break;
        case Dash:
            dash_end = point;
            dash_until = tick - 1 + cf.dash_pre + cf.dash_t;
            break;
        }
    }
};

struct FableRadio {
    Teammate peer[MAXP];

    Action coordinate(const GameInfo& gi, const Obs& o, Action a) {
        const Player& me = o.me();
        if (!me.alive || gi.cfg.msg_max < 65535) { a.msg = 0; return a; }
        const XY here{me.x, me.y};
        XY aim{}, move{a.mx, a.my};
        const bool aimed = scale_to(a.ax, a.ay, UNIT, aim.x, aim.y);
        cap_len(move.x, move.y, UNIT);
        const bool dashing = a.act == A_DASH && aimed && me.st == S_FREE && me.cd == 0;
        const XY next = dashing ? endpoint(here, aim, gi.cfg.dash_t * gi.cfg.dash_v)
                                : endpoint(here, move, gi.cfg.run_v);
        XY throw_end = endpoint(here, aim, gi.cfg.range);
        if (a.act == A_THROW && aimed) {
            i64 hx, hy;
            if (seg_wall(live_map(gi.cfg, gi.M(), o.t), here.x, here.y, throw_end.x, throw_end.y, hx, hy))
                throw_end = {hx, hy};
        }
        auto would_hit = [&](XY p) {
            const i64 dx = p.x - here.x, dy = p.y - here.y;
            if (a.act == A_THROW)
                return seg_near_origin(-dx, -dy, throw_end.x - p.x, throw_end.y - p.y, 1300);
            const i64 d = ilen(dx, dy);
            return a.act == A_MELEE && d <= 1700 && dx * aim.x + dy * aim.y >= 342 * d;
        };
        for (int k = 0; k < o.n; ++k) {
            if (!is_mate(gi, k)) continue;
            Teammate& mate = peer[k];
            mate.receive(o.p[k], o.t, gi.cfg);
            if (!o.p[k].alive) continue;
            if (aimed && (would_hit(mate.position(o.p[k], o.t, gi.cfg.delay)) ||
                          (mate.dash_until >= o.t && would_hit(mate.dash_end))))
                a.act = A_NONE;
            if (mate.shot.until >= o.t && !mate.shot.contains(here) && mate.shot.contains(next)) {
                if (dashing) a.act = A_NONE;
                a.mx = a.my = 0;
            }
        }
        a.msg = broadcast(gi, o, a);
        return a;
    }
};
}  // namespace clone_team
