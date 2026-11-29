// Public benchmark. One independent instance controls each ship.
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
Point unit(Point a) { return a * (1 / std::max(1.0, length(a))); }

bool carrier(const std::string& kind) { return kind == "cve" || kind == "cv"; }

double gun_range(const std::string& kind) {
    if (kind == "dd") return 15000;
    if (kind == "cl" || kind == "ca") return 25000;
    if (kind == "bc" || kind == "bb") return 30000;
    return 0;
}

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

    bool flight_deck(int seat) const {
        return game.designs.empty() ? carrier(game.kinds[seat]) : game.designs[seat].hangars > 0;
    }

    double surface_reach(int seat) const {
        if (game.designs.empty()) return gun_range(game.kinds[seat]);
        const auto& d = game.designs[seat];
        // A torpedo-only design must get closer to land hits on a moving ship.
        return d.gun_range ? d.gun_range : std::min(6000, d.torpedo_range);
    }

    bool air_only(int seat) const {
        return flight_deck(seat) && surface_reach(seat) == 0;
    }

    void init(const GameInfo& info) {
        game = info;
        const std::string& kind = game.kinds[game.seat];
        bool medium = kind == "ca" || kind == "cve";
        delay = kind == "dd" ? info.hz/2 : (medium ? info.hz : info.hz*2);
        cruise = kind == "dd" ? 1000 : (medium ? 800 : 640);
        if (!info.designs.empty()) {
            delay = info.delay[info.seat];
            cruise = info.designs[info.seat].cruise;
        }
        previous_heading = game.spawns[game.seat].heading;
    }

    Point keep_in_zone(Point p, double margin) const {
        return {std::clamp(p.x, margin, game.size-margin), std::clamp(p.y, margin, game.size-margin)};
    }

    Point contest(const Obs& o, double margin) const {
        Point me = position(o.self), enemy = position(o.enemy);
        Point away = unit(me-enemy);
        double threat = surface_reach(o.enemy.seat);
        double reach = surface_reach(o.self.seat);
        double distance = length(me-enemy);
        bool deck = air_only(o.self.seat);
        // The scoreboard rewards preserving a late lead; a trailing ship must
        // stay within scoring distance. A carrier can maintain contact by air.
        double lead = o.self.hp/o.self.max_hp - o.enemy.hp/o.enemy.max_hp;
        double urgency = double(o.tick)/game.max_ticks;
        double preferred = deck ? std::max(21000.0, threat+2200) : reach*0.66;
        if (game.rules_version >= 6 && !deck) {
            const auto& fit = game.designs[game.seat];
            // Faster, lightly armored ships have room to maintain a wider gap.
            double room = std::clamp((fit.cruise-700)/1600 + (2-fit.armor)/16, -.15, .15);
            preferred = reach*(fit.gun_range ? .66+room : .45);
        }
        if (!deck && reach > threat) preferred = std::max(preferred, threat+2300);
        preferred += 3800*lead*urgency;
        if (!deck) preferred = std::min(preferred, game.detection[game.seat]*0.82);
        Point side{-away.y, away.x};
        double best = -std::numeric_limits<double>::infinity();
        Point goal = me;
        // Compare stepping in, holding and opening the gap. For each location
        // score a continuation of observed motion and the worse of two replies
        // (opponent pushes closer or backs away). Reconsider on the next tick.
        for (double change : {-4500.0, 0.0, 4500.0}) {
            for (int sign : {1, -1}) {
                Point candidate = keep_in_zone(enemy + away*(preferred+change) + side*(sign*4600), margin);
                Point hop = candidate-me;
                Point future = me + unit(hop)*std::min(length(hop), cruise*6.0);
                auto utility = [&](Point reply) {
                    double separation = length(future-reply);
                    double score = -std::abs(separation-preferred);
                    if (!deck) score -= 1.5*std::max(0.0, separation-reach+500);
                    if (deck) score -= 1.8*std::max(0.0, threat-separation);
                    return score;
                };
                double observed = utility(enemy + velocity(o.enemy)*6);
                double worst = std::min(utility(enemy+away*3900), utility(enemy-away*3900));
                double score = 0.7*observed + 0.3*worst;
                score -= 3*std::abs(std::remainder(bearing(hop)-o.self.heading, 360.0));
                // Favor keeping a course over turning to the opposite side on
                // a nearly tied decision. At long range favor making contact.
                if (!deck && distance > reach) score -= 0.04*length(candidate-enemy);
                if (score > best) { best = score; goal = candidate; }
            }
        }
        return goal;
    }

    Point destination(const Obs& o) const {
        Point me = position(o.self);
        Point center{game.size*0.5, game.size*0.5};
        Point goal = center;
        if (!o.points.empty()) {
            // Spread the five independent controllers over the three scoring circles.
            int slot = 0;
            for (int i = 0; i < game.seat; ++i) if (game.friendly(i)) ++slot;
            int index = slot % int(o.points.size());
            if (game.teams[game.seat]) index = int(o.points.size())-1-index;
            return station(o.points[index], slot);
        }
        double margin = std::min(o.zone + cruise*3.5, game.size*0.5 - 600);
        if (o.visible) {
            return contest(o, margin);
        } else if (!air_only(o.self.seat) && o.last_seen >= 0 && o.tick-o.last_seen < game.hz*6) {
            goal = position(o.enemy); // the SDK freezes this position when sight is lost
        } else if (length(me-center) < 3500) {
            // Keep searching if an island divides the two seats' sightlines.
            Point offset = direction(game.spawns[game.seat].heading + 65);
            goal = center + offset*5500;
        }
        // Aim inside the future safe square so heavy ships have time to turn.
        return keep_in_zone(goal, margin);
    }

    Point station(const Objective& p, int slot) const {
        double angle = slot*137.5 + game.teams[game.seat]*180;
        return Point{double(p.x), double(p.y)} + direction(angle)*(p.radius*0.44);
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
                if (p.friendly || p.ammo != "TORP") continue;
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
        if (!o.points.empty()) {
            double remaining = length(goal-me);
            if (remaining < 1800 && dot(velocity(self), unit(goal-me)) > remaining/3.0)
                action.throttle = -45;
            else if (remaining < 900) action.throttle = 0;
        }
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
                double he = std::max(0.0, he_base[level]-o.enemy.armor);
                int power = ap_base[level] - int(range/(0.30*m.range));
                double ap = power > o.enemy.armor*5 ? level+1 : std::max(0.0, power-o.enemy.armor);
                ammo = ap > he ? "AP" : "HE";
                value = m.barrels*std::max(he, ap);
                if (game.rules_version >= 6)
                    value *= 1.0 + std::min(1.0, 3.0*game.hz/std::max(1,m.reload));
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

    Point search_point(const Obs& o) const {
        Point center{game.size*0.5, game.size*0.5};
        int other = (game.seat+1) % int(game.spawns.size());
        while (game.friendly(other)) other = (other+1) % int(game.spawns.size());
        const auto& spawn = game.spawns[other];
        Point contact = spawn.x >= 0 ? Point{double(spawn.x), double(spawn.y)} : center;
        if (!o.points.empty()) contact = destination(o);
        if (o.last_seen >= 0) contact = position(o.enemy);
        double age = double(o.tick-std::max(0,o.last_seen))/game.hz;
        // Search the route from public spawn (or the frozen contact) toward
        // the shrinking zone. Sweep around the centre if this box was empty.
        Point predicted = contact + unit(center-contact)*std::min(length(center-contact), age*430);
        if (age > 18) predicted = predicted + direction(age*16+spawn.heading)*3200;
        return keep_in_zone(predicted, o.zone);
    }

    int launch_choice(const Obs& o) const {
        if (o.launch_cd > 0) return -1;
        bool fighter_up = false, deck_threat = false;
        for (const auto& air : o.aircraft) {
            if (air.owner == game.seat && air.kind == "fighter") fighter_up = true;
            if (!air.friendly && air.payload &&
                length(Point{double(air.x),double(air.y)}-position(o.self)) < 18000) deck_threat = true;
        }
        int best = -1;
        double high = -1;
        for (const auto& group : o.hangar) {
            if (group.state != "ready") continue;
            double score = group.count;
            if (group.kind == "fighter") {
                bool enemy_deck = false;
                for (int i = 0; i < int(game.kinds.size()); ++i)
                    if (!game.friendly(i) && flight_deck(i)) enemy_deck = true;
                if (!fighter_up && (deck_threat || enemy_deck)) score += 25;
            } else {
                bool favor_torpedo = o.visible && o.enemy.max_hp >= 100;
                score += 12 + ((group.kind == "torpedo") == favor_torpedo ? 2 : 0);
            }
            if (score > high) { best = group.id; high = score; }
        }
        return best;
    }

    Point fighter_goal(const Obs& o, Point plane) const {
        Point fallback = o.visible ? position(o.enemy) : search_point(o);
        double best = std::numeric_limits<double>::infinity();
        for (const auto& other : o.aircraft) {
            if (other.friendly) continue;
            Point here{double(other.x), double(other.y)};
            double score = length(here-plane) + length(here-position(o.self))*0.45;
            if (other.payload && other.kind != "fighter") score -= 6500;
            if (score < best) {
                best = score;
                fallback = here + Point{other.vx, other.vy}*0.22;
            }
        }
        return fallback;
    }

    void fly(const Obs& o, Action& action) const {
        if (o.hangar.empty()) return;
        action.launch = launch_choice(o);
        // The protocol addresses one group per tick, so cycle through active
        // groups. Returning groups and committed dives finish automatically.
        std::vector<const Aircraft*> available;
        for (const auto& air : o.aircraft) {
            if (air.owner == game.seat && air.state != "return" && air.state != "dive")
                available.push_back(&air);
        }
        if (available.empty()) return;
        const auto& air = *available[o.tick % available.size()];
        Point plane{double(air.x), double(air.y)};
        Point goal;
        action.group = air.id;
        action.air_order = "MOVE";
        if (air.kind == "fighter") {
            goal = fighter_goal(o, plane);
        } else if (!o.visible || !air.payload) {
            if (!air.payload) action.air_order = "RETURN";
            goal = search_point(o);
        } else {
            Point enemy = position(o.enemy);
            double distance = length(enemy-plane);
            if (air.state == "attack" && distance < 2800) {
                action.air_order = "NONE"; // allow the chosen release point to be reached
                return;
            }
            bool torpedo = air.kind == "torpedo";
            double speed = length(velocity(o.enemy));
            int drop = torpedo ? int(std::clamp(1250-speed, 300.0, 1250.0))
                               : int(std::clamp(1700-speed*0.65, 900.0, 1700.0));
            double after_release = torpedo ? drop/333.0 : 1.0;
            double lead = std::clamp((distance-drop)/4000 + after_release, 0.0, 7.0);
            goal = keep_in_zone(enemy + velocity(o.enemy)*lead, 0);
            // A predicted contact cannot pass through a disk; target the last
            // open-water square if its observed velocity points into an island.
            for (const auto& island : game.islands) {
                Point rock{double(island.x), double(island.y)};
                if (segment_distance(enemy,goal,rock) <= island.radius+o.enemy.radius) goal = enemy;
            }
            action.air_order = "ATTACK";
            action.drop_distance = drop;
            action.drop_heading = (int(std::lround(bearing(goal-plane)))+360)%360;
        }
        goal = keep_in_zone(goal, 0);
        action.air_x = int(std::lround(goal.x));
        action.air_y = int(std::lround(goal.y));
    }

    Action decide(const Obs& o) {
        Action action;
        steer(o, destination(o), action);
        fire(o, action);
        fly(o, action);
        return action;
    }
};

#ifndef WARSHIP_REUSE_BASELINE
WARSHIP_MAIN(Bot)
#endif
