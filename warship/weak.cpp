// Reactive trainer: aim at the current contact and sail to the nearest scoring point.
#include "warship.hpp"
#include <algorithm>
#include <cmath>

struct Weak {
    warship::GameInfo game;
    int reverse_until = 0;
    void init(const warship::GameInfo& g) { game = g; }

    // Even the reactive trainer can see a blocked approach. Steer around the
    // nearest obstruction in front; it does not plan a route through the map.
    void clear_approach(const warship::Obs& o, double course, warship::Action& a) {
        const auto& s = o.self;
        const auto& design = game.designs[game.seat];
        const double radians = std::acos(-1.0)/180;
        const double dx = std::cos(course*radians), dy = std::sin(course*radians);
        const double speed = std::hypot(s.vx,s.vy);
        const double look_ahead = design.cruise*9;
        double nearest = look_ahead;
        double steering = course;
        auto obstacle = [&](double x, double y, double radius) {
            x -= s.x; y -= s.y;
            double distance = std::hypot(x,y);
            double clearance = distance-radius-s.radius;
            // The BB turns slowly. Stay on its direct approach until it actually
            // loses way near something, so a passing escort cannot pull it off course.
            if (s.kind == "bb" && (clearance > 300 || speed >= design.cruise*.1)) return;
            double bearing = std::atan2(y,x)/radians;
            if (clearance < 180 && speed < 30 && s.throttle > 25 &&
                std::abs(std::remainder(bearing-s.heading,360.0)) < 80 && o.tick >= reverse_until) {
                // The referee resets velocity on contact. Back into clear water
                // long enough for this hull's delayed throttle to cross zero.
                reverse_until = o.tick + game.delay[game.seat] +
                    int(game.hz*(s.throttle/design.throttle_rate + 6));
            }
            double side = dx*y-dy*x;
            double padded = radius+s.radius+design.cruise*2;
            if (x*dx+y*dy <= 0 || clearance >= nearest || std::abs(side) >= padded) return;
            nearest = clearance;
            double offset = std::asin(std::min(1.0,padded/std::max(1.0,distance)))/radians + 10;
            steering = bearing + (side >= 0 ? -offset : offset);
        };
        for (const auto& r : game.islands) obstacle(r.x,r.y,r.radius);
        for (const auto& c : o.contacts)
            if (c.visible && c.alive && c.ship.seat != game.seat)
                obstacle(c.ship.x,c.ship.y,c.ship.radius);
        if (o.tick < reverse_until) {
            a.throttle = -85;
            a.rudder = 0;
        } else {
            a.rudder = std::clamp(int(std::remainder(steering-s.heading,360.0)), -45,45);
        }
    }

    warship::Action decide(const warship::Obs& o) {
        warship::Action a;
        const bool support = game.rules_version >= 6 && !o.points.empty() &&
                             (o.self.kind == "bb" || o.self.kind == "cve");
        double x = game.size / 2, y = game.size / 2;
        if (!o.points.empty()) {
            auto distance = [&](const warship::Objective& p) {
                double d = std::hypot(p.x-o.self.x, p.y-o.self.y);
                if (p.capture_required > 0 && p.owner == game.teams[game.seat] && !p.score_blocked)
                    d += game.size;
                if (!support || o.self.kind != "cve" || d <= p.radius) return d;
                // The faster CVE can take an open lane when several friends go to the same point.
                int ahead = 0;
                for (const auto& c : o.contacts) {
                    if (c.alive && game.friendly(c.ship.seat) &&
                        std::hypot(p.x-c.ship.x,p.y-c.ship.y) + o.self.radius < d) ++ahead;
                }
                return d + 3000*ahead;
            };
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
        if (support && a.throttle) clear_approach(o,std::atan2(y-o.self.y,x-o.self.x)*degrees,a);
        if (o.visible) {
            double distance = std::hypot(o.enemy.x-o.self.x, o.enemy.y-o.self.y);
            for (const auto& m : o.mounts) {
                if (m.remaining || distance > m.range) continue;
                a.weapon = m.id;
                a.ammo = m.kind == "torpedo" ? "TORP" : "HE";
                if (game.rules_version >= 6 && m.kind != "torpedo") {
                    const int he = m.kind == "small" ? 3 : (m.kind == "medium" ? 5 : 8);
                    if (o.enemy.armor >= he &&
                        gun_damage_v6(m, true, o.enemy.armor, distance) >
                        gun_damage_v6(m, false, o.enemy.armor, distance)) a.ammo = "AP";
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
