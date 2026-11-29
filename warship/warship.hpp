#ifndef WARSHIP_HPP
#define WARSHIP_HPP

// Warship 1v1 · C++17 player interface. Coordinates are metres, velocities m/s.
#include <array>
#include <iostream>
#include <string>
#include <vector>

namespace warship {
struct Island { int x, y, radius; };
struct Spawn { int x, y; double heading; };
struct GameInfo {
    int seat, hz, max_ticks, size;
    std::string map;
    std::array<std::string, 2> kinds;
    std::array<int, 2> detection;  // max detection distance per seat against the opposing hull
    std::array<Spawn, 2> spawns;
    std::vector<Island> islands;
};
struct Ship {
    int seat = -1;
    std::string kind;
    int x = 0, y = 0;
    double vx = 0, vy = 0, heading = 0, throttle = 0, rudder = 0;
    double hp = 0, max_hp = 0;
    int armor = 0, radius = 0;
};
struct Mount {
    int id;
    std::string kind;  // small, medium, heavy, torpedo
    int barrels, range, reload, remaining;  // metres, ticks, ticks
};
struct Projectile {
    int id, owner;
    std::string kind, ammo;
    int x, y, z;
    double vx, vy, vz;
};
struct Obs {
    int tick = 0, zone = 0;  // safe square [zone, size-zone] on both axes
    Ship self, enemy;         // enemy frozen when hidden; seat == -1 before first contact
    bool visible = false;
    int last_seen = -1;
    std::vector<Mount> mounts;
    std::vector<Projectile> projectiles;
};
struct Action {
    int throttle = 0, rudder = 0;  // [-100,100], [-45,45] degrees
    int weapon = -1;              // mount index, -1 holds fire
    std::string ammo = "HE";      // HE, AP or TORP
    int target_x = 0, target_y = 0;
};

namespace detail {
inline void read_ship(Ship& s) {
    std::cin >> s.seat >> s.kind >> s.x >> s.y >> s.vx >> s.vy >> s.heading
             >> s.throttle >> s.rudder >> s.hp >> s.max_hp >> s.armor >> s.radius;
}
template<class Bot>
auto initialize(Bot& bot, const GameInfo& g, int) -> decltype(bot.init(g), void()) {
    bot.init(g);
}
template<class Bot> void initialize(Bot&, const GameInfo&, long) {}
}  // namespace detail

template<class Bot> int run() {
    std::ios::sync_with_stdio(false);
    std::cin.tie(nullptr);
    GameInfo g{};
    std::string tag;
    int count = 0;
    if (!(std::cin >> tag) || tag != "WARSHIP/1") return 1;
    std::cin >> g.seat >> g.hz >> g.max_ticks >> g.size >> g.map >> g.kinds[0] >> g.kinds[1];
    std::cin >> g.detection[0] >> g.detection[1];
    for (auto& s : g.spawns) std::cin >> s.x >> s.y >> s.heading;
    std::cin >> count;
    g.islands.resize(count);
    for (auto& i : g.islands) std::cin >> i.x >> i.y >> i.radius;
    Bot bot;
    detail::initialize(bot, g, 0);
    while (std::cin >> tag && tag == "T") {
        Obs o;
        std::cin >> o.tick >> o.zone >> o.visible >> o.last_seen;
        detail::read_ship(o.self);
        if (o.last_seen >= 0) detail::read_ship(o.enemy);
        std::cin >> count;
        o.mounts.resize(count);
        for (auto& m : o.mounts)
            std::cin >> m.id >> m.kind >> m.barrels >> m.range >> m.reload >> m.remaining;
        std::cin >> count;
        o.projectiles.resize(count);
        for (auto& p : o.projectiles)
            std::cin >> p.id >> p.owner >> p.kind >> p.ammo >> p.x >> p.y >> p.z >> p.vx >> p.vy >> p.vz;
        if (!std::cin) return 1;
        Action a = bot.decide(o);
        std::cout << o.tick << ' ' << a.throttle << ' ' << a.rudder << ' ' << a.weapon
                  << ' ' << a.ammo << ' ' << a.target_x << ' ' << a.target_y << std::endl;
    }
    return 0;
}
}  // namespace warship

#define WARSHIP_MAIN(BotType) int main() { return warship::run<BotType>(); }
#endif
