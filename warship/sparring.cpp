// A second example: remember the map, account for game command latency and
// choose a new ready mount while a previous command is still in the FIFO.
#include "warship.hpp"
#include <algorithm>
#include <array>
#include <cmath>

using namespace warship;
struct Bot {
    GameInfo map;
    std::array<int, 5> next_order{};
    int lag = 0;
    void init(const GameInfo& g) {
        map = g;
        const std::string& kind = g.kinds[g.seat];
        lag = kind == "dd" ? 10 : (kind == "ca" ? 20 : 40);
    }

    Action decide(const Obs& o) {
        Action a;
        const Ship& me = o.self;
        const int center = map.size / 2;
        double x = center, y = center;
        if (o.last_seen >= 0 && o.tick - o.last_seen < 80) {
            x = o.enemy.x;
            y = o.enemy.y;
        }
        double dx = x - me.x, dy = y - me.y;
        const double distance = std::hypot(dx, dy);
        if (o.visible && distance < 9000) {  // turn across the opponent's path
            std::swap(dx, dy);
            dx = -dx;
        }
        // Steer around the nearest obstacle ahead on this heading.
        const double length = std::max(1.0, std::hypot(dx, dy));
        const double ux = dx / length, uy = dy / length;
        double closest = 7000;
        for (const Island& island : map.islands) {
            const double ix = island.x - me.x, iy = island.y - me.y;
            const double ahead = ix * ux + iy * uy;
            const double side = ix * uy - iy * ux;
            if (ahead > 0 && ahead < closest && std::abs(side) < island.radius + me.radius + 900) {
                closest = ahead;
                dx = ux + (side >= 0 ? -uy : uy) * 3;
                dy = uy + (side >= 0 ? ux : -ux) * 3;
            }
        }
        const double bearing = std::atan2(dy, dx) * 180.0 / std::acos(-1.0);
        a.rudder = std::clamp(static_cast<int>(std::remainder(bearing - me.heading, 360.0) * 2), -45, 45);
        a.throttle = distance > 1500 ? 90 : 25;
        if (!o.visible) return a;

        for (const Mount& m : o.mounts) {
            if (o.tick < next_order[m.id] || m.remaining > lag || distance > m.range) continue;
            const bool torpedo = m.kind == "torpedo";
            const double flight = distance / (torpedo ? 333.333 : 3200.0);
            const double ahead = lag / static_cast<double>(map.hz) + flight;
            a.target_x = std::clamp(static_cast<int>(std::lround(x + ahead * o.enemy.vx)), 0, map.size);
            a.target_y = std::clamp(static_cast<int>(std::lround(y + ahead * o.enemy.vy)), 0, map.size);
            if (!torpedo && std::hypot(a.target_x - me.x, a.target_y - me.y) > m.range) continue;
            a.weapon = m.id;
            a.ammo = torpedo ? "TORP" : (o.enemy.armor == 1 && m.kind != "small" ? "HE" : "AP");
            next_order[m.id] = o.tick + lag + 1;
            break;
        }
        return a;
    }
};
WARSHIP_MAIN(Bot)
