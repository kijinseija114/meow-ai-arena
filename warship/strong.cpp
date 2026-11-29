// Reuse the baseline's flight and helm mechanics. All decisions use this seat's observations.
#define WARSHIP_REUSE_BASELINE
#include "baseline.cpp"

struct Strong : Bot {
    int assigned = -1;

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
        focus(o);
        Point goal = destination(o);
        if (!o.points.empty()) {
            if (assigned < 0 || o.tick % (game.hz*2) == 0) assign_station(o);
            if (assigned >= 0) goal = station(o.points[assigned], game.seat % 5);
        } else if (o.zone && std::min({o.self.x, o.self.y, game.size-o.self.x, game.size-o.self.y})
                             < o.zone+cruise*5) {
            goal = {game.size*0.5, game.size*0.5};
        }
        Action a;
        steer(o, goal, a);
        fire(o, a); fly(o, a);
        return a;
    }
};
WARSHIP_MAIN(Strong)
