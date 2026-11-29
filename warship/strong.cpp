// Reuse the baseline's flight and helm mechanics. All decisions use this seat's observations.
#define WARSHIP_REUSE_BASELINE
#include "baseline.cpp"
#include <queue>

struct Strong : Bot {
    int assigned = -1;
    int reverse_until = -1;
    double reef_margin = 0;
    std::vector<Point> waypoints;
    std::vector<std::vector<std::pair<int,double>>> routes;
    Point last_goal{}, next_waypoint{};
    int route_tick = -100;

    bool open_course(Point a, Point b) const {
        for (const auto& reef : game.islands) {
            Point rock{double(reef.x),double(reef.y)};
            // A hull already inside the planning margin can leave it in an outward direction.
            if (dot(a-rock,b-a) >= 0) continue;
            if (segment_distance(a,b,rock) < reef.radius+reef_margin) return false;
        }
        return true;
    }

    void build_routes(const Ship& self) {
        const auto& fit = game.designs[game.seat];
        double turn_radius = fit.cruise / (fit.turn_rate*pi/180);
        if (turn_radius < 2800) return;
        // These slow-turning hulls need a clear approach before the local helm takes over.
        // All route geometry comes from the public arena map.
        const int corners = 12;
        reef_margin = self.radius + turn_radius*.70;
        for (const auto& reef : game.islands) {
            Point center{double(reef.x),double(reef.y)};
            double radius = (reef.radius+reef_margin+150)/std::cos(pi/corners);
            for (int i=0; i<corners; ++i) {
                Point p = center + direction(i*360.0/corners)*radius;
                if (p.x > 1000 && p.y > 1000 && p.x < game.size-1000 && p.y < game.size-1000)
                    waypoints.push_back(p);
            }
        }
        routes.resize(waypoints.size());
        for (int i=0; i<int(waypoints.size()); ++i) {
            for (int j=0; j<i; ++j) {
                if (!open_course(waypoints[i],waypoints[j]) || !open_course(waypoints[j],waypoints[i])) continue;
                double distance = length(waypoints[i]-waypoints[j]);
                routes[i].push_back({j,distance}); routes[j].push_back({i,distance});
            }
        }
    }

    Point route(const Obs& o, Point goal) {
        Point me = position(o.self);
        if (waypoints.empty() || open_course(me,goal)) return goal;
        if (o.tick-route_tick < game.hz && length(goal-last_goal) < 1500 &&
            length(me-next_waypoint) > cruise*1.5) return next_waypoint;
        route_tick = o.tick; last_goal = goal;
        std::vector<double> distance(waypoints.size(), std::numeric_limits<double>::infinity());
        std::vector<int> first(waypoints.size());
        using Entry = std::pair<double,int>;
        std::priority_queue<Entry,std::vector<Entry>,std::greater<Entry>> queue;
        for (int i=0; i<int(waypoints.size()); ++i) {
            Point hop = waypoints[i]-me;
            if (length(hop) < cruise || !open_course(me,waypoints[i])) continue;
            distance[i] = length(hop) + std::abs(std::remainder(bearing(hop)-o.self.heading,360.0))*20;
            first[i] = i; queue.push({distance[i],i});
        }
        double best = std::numeric_limits<double>::infinity();
        next_waypoint = goal;
        while (!queue.empty()) {
            auto [cost,i] = queue.top(); queue.pop();
            if (cost >= best) break;
            if (cost != distance[i]) continue;
            double finish = cost + length(waypoints[i]-goal);
            if (finish < best && open_course(waypoints[i],goal)) {
                best = finish; next_waypoint = waypoints[first[i]];
            }
            for (auto [j,leg] : routes[i]) {
                if (cost+leg >= distance[j]) continue;
                distance[j] = cost+leg; first[j] = first[i];
                queue.push({distance[j],j});
            }
        }
        return next_waypoint;
    }

    bool can_press(const Obs& o) const {
        if (!o.visible || o.self.hp < o.enemy.hp*1.25 || o.self.armor < 1.5*o.enemy.armor) return false;
        for (const Mount& m : o.mounts) {
            if (m.kind == "heavy" && gun_damage_v6(m,true,o.enemy.armor,m.range*.35) >
                                     gun_damage_v6(m,false,o.enemy.armor,m.range*.35)) return true;
        }
        return false;
    }

    bool needs_safe_course(const Obs& o) const {
        const auto& fit = game.designs[game.seat];
        // A large hull needs time to swing its velocity around as the four edges advance.
        double horizon = double(delay)/game.hz + 45/fit.rudder_rate + 150/fit.turn_rate;
        double edge_speed = (game.size*.5-3000)*game.hz/game.max_ticks;
        Point ahead = position(o.self) + velocity(o.self)*horizon;
        double room = std::min({ahead.x,ahead.y,game.size-ahead.x,game.size-ahead.y});
        return room < o.zone + edge_speed*horizon + o.self.radius + 1000;
    }

    void leave_reef(const Obs& o, Action& a) {
        // A collision resets velocity. Sustained forward thrust cannot turn a stationary
        // ship away from the disk, so clear enough water astern before requesting a turn.
        if (o.tick >= reverse_until && a.throttle > 40 && length(velocity(o.self)) < cruise*.12) {
            for (const auto& island : game.islands) {
                Point toward = Point{double(island.x),double(island.y)} - position(o.self);
                if (length(toward) < island.radius+o.self.radius+180 &&
                    dot(unit(toward),direction(o.self.heading)) > .12) {
                    const auto& fit = game.designs[game.seat];
                    double seconds = (o.self.throttle+80)/fit.throttle_rate + 4.5;
                    reverse_until = o.tick + delay + int(game.hz*seconds);
                    break;
                }
            }
        }
        if (o.tick < reverse_until) { a.throttle = -90; a.rudder = 0; }
    }

    bool torpedo_battery(const Obs& o) const {
        int tubes = 0, guns = 0;
        for (const auto& m : o.mounts) {
            if (m.kind == "torpedo") tubes += m.barrels;
            else guns += m.barrels;
        }
        return tubes > guns;
    }

    bool attack_run_ready(const Obs& o) const {
        for (const auto& m : o.mounts)
            if (m.kind == "torpedo" && m.remaining < game.hz*5) return true;
        return false;
    }

    void focus(Obs& o) const {
        double best = -std::numeric_limits<double>::infinity();
        for (const auto& c : o.contacts) {
            if (!c.visible || !c.alive || c.ship.seat < 0 || game.friendly(c.ship.seat)) continue;
            Point target = position(c.ship);
            double distance = length(target-position(o.self));
            double reach = air_only(o.self.seat) ? 40000 : surface_reach(o.self.seat);
            double score = -distance*0.25 - std::max(0.0, distance-reach)*2;
            score += 12000*(1-c.ship.hp/c.ship.max_hp);
            // Other allied guns already in range can help finish this contact.
            for (const auto& mate : o.contacts) {
                if (!mate.alive || mate.ship.seat < 0 || !game.friendly(mate.ship.seat)) continue;
                if (length(target-position(mate.ship)) < surface_reach(mate.ship.seat)) score += 1800;
            }
            if (score > best) {
                best = score;
                o.enemy = c.ship; o.visible = true; o.last_seen = c.last_seen;
            }
        }
    }

    void assign_station(const Obs& o) {
        // Independently compute a common assignment using shared friendly positions.
        // Fill three scoring circles before dispatching a second ship to any one.
        std::vector<int> load(o.points.size());
        std::vector<bool> used(o.contacts.size());
        for (std::size_t round = 0; round < o.contacts.size(); ++round) {
            int chosen = -1, point = -1;
            double best = std::numeric_limits<double>::infinity();
            for (const auto& c : o.contacts) {
                int seat = c.ship.seat;
                if (seat < 0 || used[seat] || !c.alive || !game.friendly(seat)) continue;
                for (int j = 0; j < int(o.points.size()); ++j) {
                    const auto& p = o.points[j];
                    double travel = std::hypot(p.x-c.ship.x, p.y-c.ship.y);
                    double cost = travel + load[j]*42000;
                    if (game.rules_version >= 6) {
                        const auto& fit = game.designs[seat];
                        cost = travel*800/std::max(1.0,fit.cruise) + load[j]*42000;
                        // Match contested points to allies with the health and guns to stay there.
                        if (p.contested && fit.gun_range)
                            cost -= std::min(9000.0, c.ship.hp*35 + c.ship.armor*450);
                    }
                    // The reserve goes first to a contested circle or one with a nearby enemy.
                    if (load[j] && p.contested) cost -= 15000;
                    if (load[j]) {
                        for (const auto& enemy : o.contacts)
                            if (enemy.visible && enemy.alive && !game.friendly(enemy.ship.seat) &&
                                std::hypot(p.x-enemy.ship.x, p.y-enemy.ship.y) < p.radius+6000)
                                cost -= 2200;
                    }
                    if (cost < best) { best = cost; chosen = seat; point = j; }
                }
            }
            if (chosen < 0) break;
            if (chosen == game.seat) { assigned = point; return; }
            used[chosen] = true; ++load[point];
        }
    }

    Action decide(const Obs& observation) {
        if (observation.contacts.empty()) return Bot::decide(observation);
        Obs o = observation;
        if (o.tick == 0 && game.rules_version >= 6) build_routes(o.self);
        focus(o);
        Point goal = destination(o);
        bool torpedo_ship = game.rules_version >= 6 && torpedo_battery(o);
        if (!o.points.empty()) {
            if (assigned < 0 || o.tick % (game.hz*2) == 0) assign_station(o);
            if (assigned >= 0) goal = station(o.points[assigned], game.seat % 5);
        } else if (o.visible && torpedo_ship && attack_run_ready(o)) {
            // Bring the slow arena torpedoes close while loaded. Other weapons control
            // the distance while the racks reload.
            double margin = std::min(o.zone+cruise*3.5, game.size*.5-600);
            Point approach = unit(position(o.enemy)-position(o.self));
            Point side{-approach.y, approach.x};
            if (dot(velocity(o.self)-velocity(o.enemy),side) < 0) side = side*(-1);
            goal = keep_in_zone(position(o.enemy)+velocity(o.enemy)*2.5 +
                                side*(1.6*(o.self.radius+o.enemy.radius)), margin);
        } else if (game.rules_version >= 6 && can_press(o)) {
            double margin = std::min(o.zone+cruise*3.5, game.size*.5-600);
            goal = contest(o,margin,surface_reach(game.seat)*.35);
        }
        if (o.points.empty() && o.zone &&
            (game.rules_version >= 6 ? needs_safe_course(o) :
             std::min({o.self.x,o.self.y,game.size-o.self.x,game.size-o.self.y}) < o.zone+cruise*5)) {
            goal = {game.size*0.5, game.size*0.5};
        }
        Action a;
        steer(o, route(o,goal), a);
        if (game.rules_version >= 6) leave_reef(o, a);
        fire(o, a, torpedo_ship, game.rules_version >= 6); fly(o, a);
        return a;
    }
};
WARSHIP_MAIN(Strong)
