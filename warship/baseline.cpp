// A public benchmark for the 1v1 game. All decisions use warship.hpp observations.
#include "warship.hpp"
#include <algorithm>
#include <cmath>
#include <limits>

using namespace warship;

namespace {
constexpr double pi = 3.141592653589793;

struct Point {
    double x, y;
    Point operator+(Point b) const { return {x+b.x, y+b.y}; }
    Point operator-(Point b) const { return {x-b.x, y-b.y}; }
    Point operator*(double k) const { return {x*k, y*k}; }
};

double length(Point a) { return std::hypot(a.x, a.y); }
double dot(Point a, Point b) { return a.x*b.x + a.y*b.y; }
Point direction(double degrees) {
    double r = degrees * pi / 180;
    return {std::cos(r), std::sin(r)};
}
double bearing(Point a) { return std::atan2(a.y, a.x) * 180 / pi; }
Point position(const Ship& s) { return {double(s.x), double(s.y)}; }
Point velocity(const Ship& s) { return {s.vx, s.vy}; }

double segment_distance(Point a, Point b, Point obstacle) {
    Point segment = b-a;
    double t = dot(obstacle-a, segment) / std::max(1.0, dot(segment, segment));
    return length(obstacle - (a + segment*std::clamp(t, 0.0, 1.0)));
}
} // namespace

struct Bot {
    GameInfo game;
    int delay = 0;
    double cruise = 0, previous_heading = 0;
    std::vector<int> pending_until;

    void init(const GameInfo& info) {
        game = info;
        const std::string& kind = game.kinds[game.seat];
        delay = kind == "dd" ? info.hz/2 : (kind == "ca" ? info.hz : info.hz*2);
        cruise = kind == "dd" ? 1000 : (kind == "ca" ? 800 : 640);
        previous_heading = game.spawns[game.seat].heading;
    }

    Point destination(const Obs& o) const {
        Point me = position(o.self);
        Point center{game.size*0.5, game.size*0.5};
        Point goal = center;
        if (o.visible) {
            Point enemy = position(o.enemy);
            Point radial = (me-enemy) * (1/std::max(1.0, length(me-enemy)));
            // Approach a useful range, then travel sideways instead of parking.
            double range = o.self.kind == "dd" ? 6000 : (o.self.kind == "ca" ? 12000 : 17000);
            range = std::min(range, game.detection[game.seat]*0.80);
            Point side{-radial.y, radial.x};
            goal = enemy + radial*range + side*5000;
        } else if (o.last_seen >= 0 && o.tick-o.last_seen < game.hz*6) {
            goal = position(o.enemy); // the SDK freezes this position when sight is lost
        } else if (length(me-center) < 3500) {
            // Keep searching if an island divides the two seats' sightlines.
            Point offset = direction(game.spawns[game.seat].heading + 65);
            goal = center + offset*5500;
        }
        // Aim inside the future safe square so heavy ships have time to turn.
        double margin = std::min(o.zone + cruise*3.5, game.size*0.5 - 600);
        goal.x = std::clamp(goal.x, margin, game.size-margin);
        goal.y = std::clamp(goal.y, margin, game.size-margin);
        return goal;
    }

    void steer(const Obs& o, Point goal, Action& action) {
        const Ship& self = o.self;
        Point me = position(self);
        double lag = double(delay)/game.hz;
        Point start = me + velocity(self)*(lag+1.0);
        double desired = bearing(goal-start);
        double horizon = 7.0 + 3.0*lag;
        double stride = horizon * std::max(cruise*0.55, length(velocity(self)));
        double best = -std::numeric_limits<double>::infinity();
        double pick = desired;
        // Sample nearby water before committing the delayed helm. Inflating every
        // island by the hull and turning allowance also avoids grazing the coast.
        for (int i = -11; i <= 12; ++i) {
            double angle = desired + i*15;
            Point end = start + direction(angle)*stride;
            double score = -length(end-goal) - std::abs(std::remainder(angle-self.heading,360.0))*9;
            for (const Island& island : game.islands) {
                Point rock{double(island.x), double(island.y)};
                double clearance = segment_distance(start, end, rock) - island.radius - self.radius;
                if (clearance < cruise*2.5) score -= (cruise*2.5-clearance)*5;
                if (clearance <= 0) score -= 13000;
            }
            double edge = std::min({end.x, end.y, game.size-end.x, game.size-end.y});
            score -= std::max(0.0, o.zone+self.radius+1000-edge)*3;
            for (const Projectile& p : o.projectiles) {
                if (p.owner == game.seat || p.ammo != "TORP") continue;
                Point track{double(p.x), double(p.y)};
                Point movement{p.vx, p.vy};
                double clearance = segment_distance(start-track, end-track-movement*horizon, {0,0});
                score -= std::max(0.0, self.radius+700-clearance)*5;
            }
            if (score > best) { best = score; pick = angle; }
        }
        // Dampen turns already under way; a second full-rudder order would arrive late.
        double turning = std::remainder(self.heading-previous_heading, 360.0)*game.hz;
        previous_heading = self.heading;
        double error = std::remainder(pick-self.heading-turning*(lag+1.0), 360.0);
        action.rudder = std::clamp(int(std::lround(error*1.6)), -45, 45);
        action.throttle = std::abs(error) > 65 ? 62 : 95;
    }

    void fire(const Obs& o, Action& action) {
        if (!o.visible) return;
        pending_until.resize(o.mounts.size());
        double lag = double(delay)/game.hz;
        Point origin = position(o.self) + velocity(o.self)*lag;
        Point enemy = position(o.enemy);
        double separation = length(enemy-origin);
        double best = 0;
        for (const Mount& m : o.mounts) {
            if (m.remaining > delay || o.tick < pending_until[m.id]) continue;
            bool torpedo = m.kind == "torpedo";
            // A short extrapolation is enough for a baseline. A distant torpedo
            // aims a few seconds ahead and continues down that lane on its own.
            double lead = torpedo ? std::min(9.0, separation/333) : std::min(10.0, separation/3200);
            Point aim = enemy + velocity(o.enemy)*(lag+lead);
            aim.x = std::clamp(aim.x, 0.0, double(game.size));
            aim.y = std::clamp(aim.y, 0.0, double(game.size));
            double range = length(aim-origin);
            if (range > m.range-40) continue;
            double value = 0;
            std::string ammo;
            if (torpedo) {
                bool blocked = false;
                for (const Island& island : game.islands) {
                    Point rock{double(island.x), double(island.y)};
                    if (segment_distance(origin, aim, rock) <= island.radius) blocked = true;
                }
                if (blocked) continue;
                value = separation < 6000 ? 12 : 1;
                ammo = "TORP";
            } else {
                int level = m.kind == "small" ? 0 : (m.kind == "medium" ? 1 : 2);
                const int he_base[] = {3,5,8}, ap_base[] = {6,12,18};
                int he = std::max(0, he_base[level]-o.enemy.armor);
                int power = ap_base[level] - int(range/(0.30*m.range));
                int ap = power > o.enemy.armor*5 ? level+1 : std::max(0, power-o.enemy.armor);
                ammo = ap > he ? "AP" : "HE";
                value = m.barrels*std::max(he, ap);
            }
            if (value <= best) continue;
            best = value;
            action.weapon = m.id;
            action.ammo = ammo;
            action.target_x = int(std::lround(aim.x));
            action.target_y = int(std::lround(aim.y));
        }
        if (action.weapon >= 0) pending_until[action.weapon] = o.tick + delay + 1;
    }

    Action decide(const Obs& o) {
        Action action;
        steer(o, destination(o), action);
        fire(o, action);
        return action;
    }
};

WARSHIP_MAIN(Bot)
