// A second example: remember the map, account for game command latency and
// choose a new ready mount while a previous command is still in the FIFO.
#include "warship.hpp"
#include <algorithm>
#include <array>
#include <cmath>

using namespace warship;
struct Bot {
    GameInfo map;
    std::vector<int> next_order;
    int lag = 0;
    void init(const GameInfo& g) {
        map = g;
        const std::string& kind = g.kinds[g.seat];
        if (!g.delay.empty()) lag = g.delay[g.seat];
        else lag = kind == "dd" ? g.hz/2 : ((kind == "ca" || kind == "cve") ? g.hz : g.hz*2);
    }

    void carrier_order(const Obs& o, Action& a, double x, double y) const {
        if (o.hangar.empty()) return;
        // Rotate the first-choice hangar slot so recovered groups share the deck.
        int n = static_cast<int>(o.hangar.size());
        if (o.launch_cd == 0) {
            int first = (1 + o.tick/(10*map.hz)) % n;
            for (int i = 0; i < n; ++i) {
                const auto& g = o.hangar[(first+i)%n];
                if (g.state == "ready") { a.launch = g.id; break; }
            }
        }
        for (const auto& g : o.aircraft) {
            if (g.owner != map.seat || g.id != o.tick%n || g.state == "return" || g.state == "dive") continue;
            a.group = g.id;
            a.air_order = "MOVE";
            if (g.kind == "fighter") {
                double closest = 14000;
                for (const auto& other : o.aircraft) {
                    double d = std::hypot(g.x-other.x, g.y-other.y);
                    if (!other.friendly && d < closest) {
                        closest = d;
                        x = other.x;
                        y = other.y;
                    }
                }
            } else if (o.visible && g.payload) {
                a.air_order = "ATTACK";
                double lead = std::min(5.0, std::hypot(x-g.x, y-g.y)/4000 + 1.0);
                x += o.enemy.vx*lead;
                y += o.enemy.vy*lead;
            }
            a.air_x = std::clamp(int(std::lround(x)), 0, map.size);
            a.air_y = std::clamp(int(std::lround(y)), 0, map.size);
            a.drop_heading = int(std::lround(std::atan2(a.air_y-g.y, a.air_x-g.x)*180/std::acos(-1.0)));
            a.drop_distance = g.kind == "torpedo" ? 600 : 1000;
            return;
        }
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
        carrier_order(o, a, x, y);
        if (!o.visible) return a;

        next_order.resize(o.mounts.size());
        for (const Mount& m : o.mounts) {
            if (o.tick < next_order[m.id] || m.remaining > lag || distance > m.range) continue;
            const bool torpedo = m.kind == "torpedo";
            const double torpedo_speed = map.rules_version >= 6 ? surface_torpedo_speed_v6 : 333.333;
            const double flight = distance / (torpedo ? torpedo_speed : 3200.0);
            const double ahead = lag / static_cast<double>(map.hz) + flight;
            a.target_x = std::clamp(static_cast<int>(std::lround(x + ahead * o.enemy.vx)), 0, map.size);
            a.target_y = std::clamp(static_cast<int>(std::lround(y + ahead * o.enemy.vy)), 0, map.size);
            if (!torpedo && std::hypot(a.target_x - me.x, a.target_y - me.y) > m.range) continue;
            a.weapon = m.id;
            a.ammo = torpedo ? "TORP" : (o.enemy.armor == 1 && m.kind != "small" ? "HE" : "AP");
            if (map.rules_version >= 6 && !torpedo) {
                double range = std::hypot(a.target_x - me.x, a.target_y - me.y);
                a.ammo = gun_damage_v6(m, true, o.enemy.armor, range) >
                         gun_damage_v6(m, false, o.enemy.armor, range) ? "AP" : "HE";
            }
            next_order[m.id] = o.tick + lag + 1;
            break;
        }
        return a;
    }
};
WARSHIP_MAIN(Bot)
