// Reactive trainer: aim at the current contact and sail to the nearest scoring point.
#include "warship.hpp"
#include <algorithm>
#include <cmath>

struct Weak {
    warship::GameInfo game;
    void init(const warship::GameInfo& g) { game = g; }

    warship::Action decide(const warship::Obs& o) {
        warship::Action a;
        double x = game.size / 2, y = game.size / 2;
        if (!o.points.empty()) {
            auto distance = [&](const warship::Objective& p) { return std::hypot(p.x-o.self.x, p.y-o.self.y); };
            const auto& p = *std::min_element(o.points.begin(), o.points.end(),
                [&](const auto& left, const auto& right) { return distance(left) < distance(right); });
            x = p.x; y = p.y;
        } else if (o.visible) {
            x = o.enemy.x; y = o.enemy.y;
        }
        const double degrees = 180 / std::acos(-1.0);
        double turn = std::remainder(std::atan2(y-o.self.y, x-o.self.x)*degrees-o.self.heading, 360.0);
        a.rudder = std::clamp(int(turn), -45, 45);
        a.throttle = std::hypot(x-o.self.x, y-o.self.y) > 1400 ? 75 : 0;
        if (o.visible) {
            double distance = std::hypot(o.enemy.x-o.self.x, o.enemy.y-o.self.y);
            for (const auto& m : o.mounts) {
                if (m.remaining || distance > m.range) continue;
                a.weapon = m.id;
                a.ammo = m.kind == "torpedo" ? "TORP" : "HE";
                if (game.rules_version >= 6 && m.kind != "torpedo") {
                    const int he = m.kind == "small" ? 3 : (m.kind == "medium" ? 5 : 8);
                    if (o.enemy.armor >= he) a.ammo = "AP";
                }
                a.target_x = o.enemy.x; a.target_y = o.enemy.y;
                break;
            }
        }
        if (o.hangar.empty()) return a;
        if (o.launch_cd == 0) {
            for (const auto& h : o.hangar) if (h.state == "ready") { a.launch = h.id; break; }
        }
        for (const auto& g : o.aircraft) {
            if (g.owner != game.seat || g.id != o.tick % int(o.hangar.size()) ||
                g.state == "return" || g.state == "dive") continue;
            a.group = g.id;
            bool attack = o.visible && g.kind != "fighter" && g.payload;
            a.air_order = attack ? "ATTACK" : "MOVE";
            a.air_x = o.visible ? o.enemy.x : int(x);
            a.air_y = o.visible ? o.enemy.y : int(y);
            a.drop_distance = 800;
            a.drop_heading = int(std::atan2(a.air_y-g.y, a.air_x-g.x)*degrees);
            break;
        }
        return a;
    }
};
WARSHIP_MAIN(Weak)
