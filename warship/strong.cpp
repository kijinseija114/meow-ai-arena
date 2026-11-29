// Reuse the baseline's flight and helm mechanics. All decisions use this seat's observations.
#define WARSHIP_REUSE_BASELINE
#include "baseline.cpp"
#include <queue>

struct Strong : Bot {
    int assigned = -1;
    int reverse_until = -1;
    int traffic_rudder = 0, progress_tick = 0;
    Point progress_position{};
    bool stalled = false;
    std::vector<int> previous_stations;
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
        if (game.mode != "team" && turn_radius < 2800) return;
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

    // A ship cannot pivot after the referee has reset both hulls' velocities.
    void clear_traffic(const Obs& o, Action& a, Point goal) {
        Point me = position(o.self);
        if (!o.tick || o.tick-progress_tick >= 3*game.hz) {
            stalled = o.tick > 0 && length(me-progress_position) < cruise*.35;
            progress_position = me;
            progress_tick = o.tick;
        }
        if (o.tick >= reverse_until && stalled && length(goal-me) > 1200 && a.throttle > 40) {
            Point forward = direction(o.self.heading);
            for (const auto& c : o.contacts) {
                if (!c.alive || !c.visible || c.ship.seat == game.seat) continue;
                Point offset = position(c.ship)-me;
                if (length(offset) > c.ship.radius+o.self.radius+350 || dot(unit(offset),forward) < .05)
                    continue;
                const auto& fit = game.designs[game.seat];
                reverse_until = o.tick+delay+int(game.hz*((o.self.throttle+85)/fit.throttle_rate+7));
                // Reverse rudder has the opposite yaw; turn the bow away from the obstruction.
                traffic_rudder = (forward.x*offset.y-forward.y*offset.x >= 0) ? 45 : -45;
                break;
            }
        }
        if (o.tick < reverse_until && traffic_rudder) {
            a.throttle = -90;
            a.rudder = traffic_rudder;
        } else {
            traffic_rudder = 0;
        }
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
        std::vector<int> stations(o.contacts.size(), -1);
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
                        if (p.capture_required > 0) {
                            // Keep an advancing hull on its timer. Secure points score unattended.
                            if (p.capturing_team == game.teams[seat] && travel <= p.radius)
                                cost -= 20000.0 * p.capture_ticks / p.capture_required;
                            if (p.owner == game.teams[seat] && !p.score_blocked) cost += 46000;
                            if (p.score_blocked && p.owner == game.teams[seat]) cost -= 12000;
                        } else if (p.owner == game.teams[seat] && travel < p.radius && !load[j]) {
                            cost -= 20000;
                        }
                        if (seat < int(previous_stations.size()) && previous_stations[seat] == j)
                            cost -= 4500;
                        // Preserve a flight deck for an open station while gunships contest the busy one.
                        if (air_only(seat)) {
                            for (const auto& e : o.contacts)
                                if (e.visible && e.alive && !game.friendly(e.ship.seat) &&
                                    std::hypot(p.x-e.ship.x,p.y-e.ship.y) < p.radius+4000)
                                    cost += 9000;
                        }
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
            stations[chosen] = point;
            used[chosen] = true; ++load[point];
        }
        assigned = stations[game.seat];
        previous_stations = stations;
    }

    Point team_goal(const Obs& o) const {
        const auto& p = o.points[assigned];
        Point goal = station(p, game.seat%5);
        if (!air_only(game.seat)) return goal;
        // When another hull is already heading to the same pressured circle, move with it.
        // An open neutral circle still needs a hull to complete the capture timer.
        bool pressured = p.contested || p.owner == 1-game.teams[game.seat];
        if (!pressured) return goal;
        Point center{double(p.x),double(p.y)};
        double best = length(position(o.self)-center);
        for (const auto& c : o.contacts) {
            int seat = c.ship.seat;
            if (!c.alive || !game.friendly(seat) || air_only(seat) || previous_stations[seat] != assigned) continue;
            double distance = length(position(c.ship)-center);
            if (distance >= best) continue;
            best = distance;
            Point home{double(game.spawns[game.seat].x),double(game.spawns[game.seat].y)};
            Point anchor = distance < p.radius ? center : position(c.ship);
            goal = anchor+unit(home-center)*(p.radius*.75);
        }
        return keep_in_zone(goal,o.self.radius);
    }

    void approach_capture(const Obs& o, Point goal, Action& a) const {
        const auto& p = o.points[assigned >= 0 ? assigned : lane];
        if (!p.capture_required || (p.owner == game.teams[game.seat] && !p.score_blocked)) return;
        Point center{double(p.x), double(p.y)};
        if (length(goal-center) > p.radius) return;

        const auto& fit = game.designs[game.seat];
        const double accel = fit.drive / fit.inertia;
        const double response = double(delay)/game.hz + 60/fit.throttle_rate;
        const double distance = length(position(o.self)-center);
        const double run = distance <= p.radius ? 0 : distance - p.radius*.65;
        // Reserve enough room for the delayed throttle and a comfortable deceleration.
        // Once inside the scoring circle any position suffices.
        const double decel = accel*.5;
        const double lag_speed = decel*response;
        const double target_speed = std::sqrt(lag_speed*lag_speed + 2*decel*run) - lag_speed;
        if (target_speed >= cruise) return;
        const double forward = dot(velocity(o.self), direction(o.self.heading));
        const double drag = forward*length(velocity(o.self))/(cruise*cruise);
        const double predicted = forward + accel*(o.self.throttle/100-drag)*response;
        const double fraction = target_speed/cruise;
        const double throttle = 100*(fraction*fraction + (target_speed-predicted)/(accel*response));
        a.throttle = std::clamp(int(std::lround(throttle)), -100, std::max(25, a.throttle));
    }

    Action decide(const Obs& observation) {
        if (observation.contacts.empty()) return Bot::decide(observation);
        Obs o = observation;
        if (o.tick == 0 && game.rules_version >= 6) build_routes(o.self);
        focus(o);
        Point goal = destination(o);
        bool torpedo_ship = game.rules_version >= 6 && torpedo_battery(o);
        // Sail parallel lanes at spawn. Reassign when a point is taken or a capture stalls.
        if (game.rules_version >= 6 && !o.points.empty() && lane >= 0 && assigned < 0 &&
            std::all_of(o.points.begin(), o.points.end(), [](const Objective& p) {
                return p.owner < 0 && !p.contested;
            })) {
            goal = lane_station(o);
        } else if (!o.points.empty()) {
            if (assigned < 0 || o.tick % (game.hz*2) == 0) assign_station(o);
            if (assigned >= 0) goal = game.rules_version >= 6 ? team_goal(o) : station(o.points[assigned],game.seat%5);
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
        Point hop = route(o,goal);
        bool capture = game.rules_version >= 6 && !o.points.empty();
        steer(o, hop, a, capture);
        // Only the final station is a berth. Braking at an intermediate reef vertex can
        // trap a slow battleship inside the helm's stopping distance of that same vertex.
        if (capture && length(hop-goal) > 1 && length(goal-position(o.self)) > 1800 && a.throttle <= 0)
            a.throttle = 65;
        if (capture && length(hop-goal) <= 1) approach_capture(o,goal,a);
        if (o.tick >= reverse_until) traffic_rudder = 0;
        if (game.rules_version >= 6) leave_reef(o, a);
        if (capture) clear_traffic(o,a,goal);
        fire(o, a, torpedo_ship, game.rules_version >= 6); fly(o, a);
        return a;
    }
};
WARSHIP_MAIN(Strong)
