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
    int last_torpedo_tick = -1000;
    int lane = 0, blocked_ticks = 0, back_until = -1;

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
        if (game.rules_version >= 6 && game.objectives.size() == 3) {
            // Match the five starting positions to three lanes without crossing at spawn.
            Point axis{double(game.objectives.back().x-game.objectives.front().x),
                       double(game.objectives.back().y-game.objectives.front().y)};
            const auto& spawn = game.spawns[game.seat];
            int rank = 0;
            for (int i=0; i<int(game.spawns.size()); ++i) {
                if (!game.friendly(i)) continue;
                const auto& other = game.spawns[i];
                double offset = dot(Point{double(other.x-spawn.x), double(other.y-spawn.y)}, axis);
                if (offset < 0 || (offset == 0 && i < game.seat)) ++rank;
            }
            lane = rank < 2 ? 0 : (rank == 2 ? 1 : 2);
        }
    }

    Point keep_in_zone(Point p, double margin) const {
        return {std::clamp(p.x, margin, game.size-margin), std::clamp(p.y, margin, game.size-margin)};
    }

    Point contest(const Obs& o, double margin, double working_range = 0) const {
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
        if (working_range > 0) preferred = working_range;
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

    Point lane_station(const Obs& o) const {
        int target = lane;
        const int team = game.teams[game.seat];
        if (o.points[lane].capture_required > 0 && o.points[lane].owner == team && !o.points[lane].score_blocked) {
            double best = std::numeric_limits<double>::infinity();
            for (int i = 0; i < int(o.points.size()); ++i) {
                const auto& other = o.points[i];
                if (other.owner == team && !other.score_blocked) continue;
                const double distance = std::hypot(other.x-o.self.x, other.y-o.self.y);
                if (distance < best) { best = distance; target = i; }
            }
        }
        const auto& p = o.points[target];
        Point center{double(p.x), double(p.y)};
        const auto& spawn = game.spawns[game.seat];
        Point approach = unit(center-Point{double(spawn.x),double(spawn.y)});
        // A deck works from the near rim; a BB takes the far part of the scoring disk.
        if (air_only(game.seat)) return center-approach*(p.radius*.55);
        if (o.self.kind == "bb") return center+approach*(p.radius*.42);
        return station(p,game.seat%5);
    }

    void steer(const Obs& o, Point goal, Action& action, bool mind_traffic = false) {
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
            if (mind_traffic) {
                for (const auto& c : o.contacts) {
                    const Ship& ship = c.ship;
                    if (!c.alive || !c.visible || ship.seat == self.seat) continue;
                    Point relative = me-position(ship);
                    if (dot(relative,end-me-velocity(ship)*horizon) >= 0) continue;
                    double clearance = segment_distance(relative,end-position(ship)-velocity(ship)*horizon,{0,0});
                    score -= std::max(0.0, self.radius+ship.radius+350-clearance)*6;
                }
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

    void clear_blockage(const Obs& o, Point goal, Action& a) {
        Point me = position(o.self);
        if (o.tick >= back_until) {
            // The referee zeroes velocity on contact, so a stationary hull cannot turn.
            // Allow for normal acceleration and leave a ship holding its scoring station alone.
            bool waiting = a.throttle > 40 && o.self.throttle > 35 &&
                           length(velocity(o.self)) < cruise*.10 && length(goal-me) > 1800;
            blocked_ticks = waiting ? blocked_ticks+1 : 0;
            if (blocked_ticks >= game.hz*3) {
                const double touch = o.self.radius+180;
                bool obstruction = std::min({me.x, me.y, game.size-me.x, game.size-me.y}) <= touch;
                for (const auto& island : game.islands)
                    obstruction |= std::hypot(me.x-island.x,me.y-island.y) <= touch+island.radius;
                for (const auto& c : o.contacts)
                    if (c.alive && c.visible && c.ship.seat != game.seat)
                        obstruction |= length(position(c.ship)-me) <= touch+c.ship.radius;
                if (obstruction) {
                    const auto& fit = game.designs[game.seat];
                    double seconds = (o.self.throttle+80)/fit.throttle_rate + 5;
                    back_until = o.tick + delay + int(seconds*game.hz);
                }
                blocked_ticks = 0;
            }
        }
        if (o.tick < back_until) {
            a.throttle = -80;
            a.rudder = 0;
        }
    }

    // Search short time windows on the public game grid. An approaching contact can cross
    // the launcher before the usual capped lead; a receding one can outrun a whole volley.
    bool torpedo_point(const Obs& o, Point origin, double lag, Point& aim) const {
        Point contact = position(o.enemy) + velocity(o.enemy)*lag;
        double previous = length(contact-origin);
        for (int tick = 1; tick <= 10*game.hz; ++tick) {
            double t = double(tick)/game.hz;
            Point target = contact + velocity(o.enemy)*t;
            double gap = length(target-origin) - surface_torpedo_speed_v6*t;
            if (gap <= 0) {
                double fraction = previous/(previous-gap);
                aim = contact + velocity(o.enemy)*((tick-1+fraction)/game.hz);
                return true;
            }
            previous = gap;
        }
        return false;
    }

    // Advance an observed ship under its current helm and the public arena movement rules.
    // Shells all use the same eased arc. Stop when that arc would reach the predicted tile.
    Point gun_point(const Ship& target, Point origin, double lag) const {
        const auto& fit = game.designs[target.seat];
        Point pos = position(target), vel = velocity(target);
        double heading = target.heading;
        constexpr double dt = 0.1;
        const double flight_speed = 4000 / (1.2 * std::hypot(1.0, .32));
        for (double time = dt; time <= lag + 12; time += dt) {
            Point forward = direction(heading);
            heading += dt * fit.turn_rate * target.rudder/45 * dot(vel,forward)/fit.cruise;
            forward = direction(heading);
            Point side{-forward.y,forward.x};
            double drive = fit.drive/fit.inertia;
            Point accel = forward*(drive*target.throttle/100)
                        - vel*(drive*length(vel)/(fit.cruise*fit.cruise))
                        - side*(2*drive*dot(vel,side)/fit.cruise);
            vel = vel + accel*dt;
            Point next = pos + vel*dt;
            if (time >= lag && length(next-origin) <= flight_speed*(time-lag)) return next;
            if (next.x < target.radius || next.y < target.radius ||
                next.x > game.size-target.radius || next.y > game.size-target.radius) return pos;
            for (const auto& reef : game.islands) {
                Point offset = next-Point{double(reef.x),double(reef.y)};
                double radius = reef.radius+target.radius;
                if (dot(offset,offset) <= radius*radius) return pos;
            }
            pos = next;
        }
        return pos;
    }

    void fire(const Obs& o, Action& action, bool reserve_torpedoes = false, bool predict_helm = false) {
        if (!o.visible) return;
        pending_until.resize(o.mounts.size());
        double lag = double(delay)/game.hz;
        Point origin = position(o.self) + velocity(o.self)*lag;
        Point enemy = position(o.enemy);
        double separation = length(enemy-origin);
        double best = 0;
        Point gun_aim{};
        bool gun_aim_ready = false;
        for (const Mount& m : o.mounts) {
            if (m.remaining > delay || o.tick < pending_until[m.id]) continue;
            bool torpedo = m.kind == "torpedo";
            if (torpedo && reserve_torpedoes && separation > 4500) continue;
            if (torpedo && reserve_torpedoes && o.tick-last_torpedo_tick < game.hz*2) continue;
            // A short extrapolation is enough for a baseline. A distant torpedo
            // aims a few seconds ahead and continues down that lane on its own.
            double lead = torpedo ? std::min(9.0, separation/333) : std::min(10.0, separation/3200);
            Point aim = enemy + velocity(o.enemy)*(lag+lead);
            if (torpedo && game.rules_version >= 6 && !torpedo_point(o, origin, lag, aim)) continue;
            if (!torpedo && predict_helm) {
                if (!gun_aim_ready) {
                    gun_aim = gun_point(o.enemy, origin, lag);
                    gun_aim_ready = true;
                }
                aim = gun_aim;
            }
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
                double he, ap;
                if (game.rules_version >= 6) {
                    ap = gun_damage_v6(m, true, o.enemy.armor, range);
                    he = gun_damage_v6(m, false, o.enemy.armor, range);
                } else {
                    int level = m.kind == "small" ? 0 : (m.kind == "medium" ? 1 : 2);
                    const int he_base[] = {3,5,8}, ap_base[] = {6,12,18};
                    he = std::max(0.0, he_base[level]-o.enemy.armor);
                    int power = ap_base[level] - int(range/(0.30*m.range));
                    ap = power > o.enemy.armor*5 ? level+1 : std::max(0.0, power-o.enemy.armor);
                }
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
        if (action.ammo == "TORP") last_torpedo_tick = o.tick;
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
        if (game.rules_version >= 6 && game.mode == "team") {
            Point escort = position(o.self);
            double closest = length(escort-fallback);
            for (const auto& mate : o.contacts) {
                int seat = mate.ship.seat;
                if (!mate.alive || !game.friendly(seat) || air_only(seat)) continue;
                double distance = length(position(mate.ship)-fallback);
                if (distance < closest) { closest = distance; escort = position(mate.ship); }
            }
            fallback = escort + unit(fallback-escort)*std::min(closest, 1200.0);
        }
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
            if (game.rules_version >= 6 && air.payload && air.state == "attack") {
                action.air_order = "NONE";  // complete the last committed approach through a brief loss of contact
                return;
            }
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
            if (game.rules_version >= 6) {
                if (torpedo) drop = air_torpedo_arming_distance_v6 + o.enemy.radius + 500;
                after_release = torpedo ? drop/(1000.0/3) : 1.25;
            }
            double lead = std::clamp((distance-drop)/4000 + after_release, 0.0, 7.0);
            if (torpedo && game.rules_version >= 6) {
                double locked = double(air_torpedo_dive_ticks_v6)/game.hz + after_release;
                double approach = std::max(0.0, distance-drop-air_torpedo_approach_radius_v6);
                lead = std::min(12.0, locked + approach/4000);
            }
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
        bool lanes = game.rules_version >= 6 && o.points.size() == 3;
        Point goal = lanes ? lane_station(o) : destination(o);
        steer(o, goal, action, lanes);
        if (lanes) clear_blockage(o, goal, action);
        fire(o, action);
        fly(o, action);
        return action;
    }
};

#ifndef WARSHIP_REUSE_BASELINE
WARSHIP_MAIN(Bot)
#endif
