#ifndef WARSHIP_HPP
#define WARSHIP_HPP

// Warship C++17 player interface. Coordinates are metres, velocities m/s;
// headings are degrees from +X toward +Y. Durations are simulation ticks.
#include <cmath>
#include <array>
#include <cstdlib>
#include <iostream>
#include <string>
#include <vector>

namespace warship {
struct Island { int x, y, radius; };
struct Spawn { int x, y; double heading; };
struct Deployment { int team, x0, y0, x1, y1; };
struct Objective {
    int id, x, y, radius, owner = -1;
    bool contested = false;       // both teams have a live ship inside the circle
    int capturing_team = -1, capture_ticks = 0, capture_required = 0;
    bool score_blocked = false;   // an enemy of the owner is inside the circle
};
struct DesignInfo {
    std::string name;
    long long price = 0;
    double mass = 0, weapon_mass = 0, hp = 0, armor = 0, cruise = 0;
    double throttle_rate = 0, rudder_rate = 0, drive = 0, inertia = 0, turn_rate = 0;
    int power = 0, integration = 0, radar = 0, control = 0;
    double compartments = 0;
    double weapon_share = 0, fire_rate_factor = 1, structure_factor = 1; // v6
    int gun_range = 0, torpedo_range = 0, hangars = 0;
    std::vector<std::string> modules;
};
struct GameInfo {
    int seat, hz, max_ticks, size;
    int rules_version = 3;
    double hit_scale = 1;  // v6 projectile hit radius / hull collision radius
    std::string map, mode = "duel";
    int air_detection = 8000;  // distance at which a friendly aircraft spots a ship
    int ship_air_detection = 0, plane_air_detection = 0;  // fleet ranges for detecting aircraft
    int capture_goal = 0, point_award = 0, stalemate_ticks = 0;
    int domination_points = 0;  // v5: simultaneous uncontested points needed for an immediate win
    std::vector<std::string> kinds;
    std::vector<int> detection;  // v3: versus opponent; v4: search radius before target signature
    std::vector<int> teams, delay;  // indexed by ship seat; delay in ticks
    std::vector<double> signature;
    std::vector<Spawn> spawns;  // private enemy team placements have x=y=-1
    std::vector<Island> islands;
    std::vector<Deployment> deployment;
    std::vector<Objective> objectives;
    long long budget = 0;
    std::vector<long long> spend;       // v5: per team in capture, per seat in FFA
    std::vector<DesignInfo> designs;    // public blueprints by seat in v5
    bool friendly(int seat_id) const {
        return seat_id >= 0 && seat_id < int(teams.size()) && teams[seat_id] == teams[seat];
    }
};
struct Ship {
    int seat = -1;
    std::string kind;
    int x = 0, y = 0;
    double vx = 0, vy = 0, heading = 0, throttle = 0, rudder = 0;
    double hp = 0, max_hp = 0;
    double armor = 0;
    int radius = 0, team = -1;
    double displacement = 0;  // arena displacement from this known ship's public design (v5+)
};
struct Mount {
    int id;
    std::string kind;  // small, medium, heavy, torpedo
    int barrels, range, reload, remaining;  // metres, ticks, ticks
};
constexpr double surface_torpedo_speed_v6 = 760;
constexpr int air_torpedo_arming_distance_v6 = 400;
constexpr int air_torpedo_dive_ticks_v6 = 60;
constexpr int air_torpedo_approach_radius_v6 = 3000;

// Damage of one V6 arena gun hit. Supply the observed range in game metres.
inline double gun_damage_v6(const Mount& mount, bool ap, double armor, double distance) {
    const bool heavy = mount.kind == "heavy";
    const bool small = mount.kind == "small";
    if (!ap) {
        const double power = heavy ? 8 : small ? 3 : 5;
        return std::fmax(power * 0.10, power - armor);
    }
    const int power = (heavy ? 18 : small ? 6 : 12) - int(std::floor(distance * 10 / (3 * mount.range)));
    if (power > (heavy ? 12 : 5) * armor) return heavy ? 3 : small ? 1 : 2;
    return std::fmax(0.0, power - (heavy ? 1 : 2) * armor);
}
struct Projectile {
    int id, owner;
    std::string kind, ammo;
    int x, y, z;
    double vx, vy, vz;
    bool friendly = false;
};
struct HangarGroup {
    int id;
    std::string kind;  // fighter, bomber, torpedo
    double hp;
    int count;
    std::string state;  // ready, airborne, lost
    int ammo = 0;       // v4 fighter: seconds of fire; bomber/torpedo: payloads
    int deck_position = -1;
    std::string deck_order = "none";  // private FIFO: launch or land
};
struct Aircraft {
    int id, owner;  // (owner,id) identifies a formation across sorties
    std::string kind;
    double x, y, z, vx, vy, heading, hp;
    int count;
    std::string state;  // hold, move, attack, dive, return, pilot
    int payload;        // 1 while carrying a bomb or torpedo
    int throttle, rudder;   // PILOT settings; zero during automatic flight
    int ammo = 0;
    bool friendly = false;
};
struct Contact { Ship ship; int last_seen = -1, kills = 0; bool alive = false, visible = false; };
struct Obs {
    int tick = 0, zone = 0;  // safe square [zone, size-zone] on both axes
    Ship self, enemy;         // enemy frozen when hidden; seat == -1 before first contact
    bool visible = false;
    int last_seen = -1;
    std::vector<Mount> mounts;
    std::vector<Projectile> projectiles;
    int launch_cd = 0;      // remaining ticks on the shared flight deck
    std::vector<HangarGroup> hangar;  // your carrier's roster
    std::vector<Aircraft> aircraft;   // v4 team vision
    std::vector<Contact> contacts;   // by seat; ship.seat=-1 until first sighting
    std::vector<Objective> points;
    std::vector<double> scores;      // by team in team mode, by seat in FFA
    int throttle_target = 0, rudder_target = 0;  // last delayed order applied to own ship
};
struct Action {
    int throttle = 0, rudder = 0;  // [-100,100], [-45,45] degrees
    int weapon = -1;              // mount index, -1 holds fire
    std::string ammo = "HE";      // HE, AP or TORP
    int target_x = 0, target_y = 0;
    int launch = -1;       // hangar id to launch once the ship order arrives
    int group = -1;        // own airborne group to command immediately
    std::string air_order = "NONE";  // MOVE, ATTACK, RETURN, PILOT, NONE
    int air_x = 0, air_y = 0;       // destination or attack point, metres
    int drop_distance = 0, drop_heading = 0;  // metres, degrees from +X toward +Y
    int air_throttle = 0, air_rudder = 0;     // PILOT: [-100,100], [-45,45]
};

namespace detail {
inline GameInfo game_info{};

inline void read_ship(Ship& s) {
    std::cin >> s.seat >> s.kind >> s.x >> s.y >> s.vx >> s.vy >> s.heading
             >> s.throttle >> s.rudder >> s.hp >> s.max_hp >> s.armor >> s.radius;
}
template<class Bot>
auto initialize(Bot& bot, const GameInfo& g, int) -> decltype(bot.init(g), void()) {
    bot.init(g);
}
template<class Bot> void initialize(Bot&, const GameInfo&, long) {}

inline void read_fleet_contacts(const GameInfo& g, Obs& o) {
    int n;
    std::cin >> o.tick >> o.zone >> o.throttle_target >> o.rudder_target >> n;
    o.contacts.resize(n);
    for (int i = 0; i < n; ++i) {
        Contact& c = o.contacts[i];
        bool known;
        std::cin >> c.alive >> c.kills >> c.visible >> c.last_seen >> known;
        if (known) {
            read_ship(c.ship);
            c.ship.team = g.teams[i];
            if (!g.designs.empty()) c.ship.displacement = g.designs[i].mass;
        }
    }
    o.self = o.contacts[g.seat].ship;
    // A convenience target for simple single-target bots. All contacts remain available.
    double nearest = 0;
    for (const auto& c : o.contacts) {
        if (!c.alive || c.ship.seat < 0 || g.friendly(c.ship.seat)) continue;
        double d = std::hypot(c.ship.x-o.self.x, c.ship.y-o.self.y);
        if ((c.visible && (!o.visible || d < nearest)) ||
            (!c.visible && !o.visible && c.last_seen > o.last_seen)) {
            o.enemy = c.ship;
            o.visible = c.visible;
            o.last_seen = c.last_seen;
            nearest = d;
        }
    }
    std::cin >> n;
    o.scores.resize(n);
    for (auto& score : o.scores) std::cin >> score;
    std::cin >> n;
    o.points.resize(n);
    for (auto& p : o.points) std::cin >> p.id >> p.x >> p.y >> p.radius >> p.owner >> p.contested;
}
}  // namespace detail

// The same match configuration passed to the optional Bot::init callback.
// Read it from decide() without retaining a copy of the chart and blueprints.
inline const GameInfo& info() { return detail::game_info; }

template<class Bot> int run() {
    std::ios::sync_with_stdio(false);
    std::cin.tie(nullptr);
    GameInfo& g = detail::game_info;
    g = GameInfo{};
    std::string tag;
    int count = 0;
    if (!(std::cin >> tag) || (tag != "WARSHIP/1" && tag != "WARSHIP/4" && tag != "WARSHIP/5" && tag != "WARSHIP/6")) return 1;
    g.rules_version = tag == "WARSHIP/1" ? 3 : int(tag.back()-'0');
    const bool designed = g.rules_version >= 5;
    const bool fleet = designed || tag == "WARSHIP/4";
    int n = 2;
    std::cin >> g.seat;
    if (fleet) std::cin >> g.mode;
    const char* point_offer = std::getenv("WARSHIP_POINT_PROGRESS");
    const bool point_progress = g.rules_version == 6 && g.mode == "team" &&
                                point_offer && std::string(point_offer) == "1";
    std::cin >> g.hz >> g.max_ticks >> g.size >> g.map;
    if (fleet) {
        std::cin >> g.air_detection >> g.capture_goal >> g.point_award >> g.stalemate_ticks >> n;
        // Shipboard sensors have their own radius. The wire value describes airborne scouts.
        g.ship_air_detection = g.rules_version == 6 ? 3750 : 15000;
        g.plane_air_detection = g.air_detection * 2;
    }
    g.kinds.resize(n); g.teams.resize(n); g.detection.resize(n); g.spawns.resize(n);
    if (fleet) {
        g.signature.resize(n); g.delay.resize(n);
        for (int i = 0; i < n; ++i) {
            auto& s = g.spawns[i];
            std::cin >> g.kinds[i] >> g.teams[i] >> g.detection[i] >> g.signature[i] >> g.delay[i]
                     >> s.x >> s.y >> s.heading;
        }
    } else {
        g.teams = {0,1};
        std::cin >> g.kinds[0] >> g.kinds[1] >> g.detection[0] >> g.detection[1];
        for (auto& s : g.spawns) std::cin >> s.x >> s.y >> s.heading;
    }
    std::cin >> count;
    g.islands.resize(count);
    for (auto& i : g.islands) std::cin >> i.x >> i.y >> i.radius;
    if (fleet) {
        std::cin >> count;
        g.deployment.resize(count);
        for (auto& b : g.deployment) std::cin >> b.team >> b.x0 >> b.y0 >> b.x1 >> b.y1;
        std::cin >> count;
        g.objectives.resize(count);
        for (auto& p : g.objectives) std::cin >> p.id >> p.x >> p.y >> p.radius;
    } else {
        std::cout << "AIR/3" << std::endl;
    }
    if (designed) {
        std::cin >> g.domination_points >> g.budget >> count;
        g.spend.resize(count);
        for (auto& price : g.spend) std::cin >> price;
        if (g.rules_version >= 6) std::cin >> g.hit_scale;
        g.designs.resize(n);
        for (auto& d : g.designs) {
            std::string hex;
            std::cin >> hex >> d.price >> d.mass >> d.weapon_mass >> d.hp >> d.armor >> d.cruise
                     >> d.throttle_rate >> d.rudder_rate >> d.drive >> d.inertia >> d.turn_rate
                     >> d.gun_range >> d.torpedo_range >> d.hangars
                     >> d.power >> d.integration >> d.radar >> d.control >> d.compartments >> count;
            for (std::size_t i = 1; i < hex.size(); i += 2)
                d.name += static_cast<char>(std::stoi(hex.substr(i-1, 2), nullptr, 16));
            d.modules.resize(count);
            for (auto& id : d.modules) std::cin >> id;
            if (g.rules_version >= 6) std::cin >> d.weapon_share >> d.fire_rate_factor >> d.structure_factor;
        }
    }
    if (!std::cin) return 1;
    if (point_progress) std::cout << "POINTS/1" << std::endl;
    Bot bot;
    detail::initialize(bot, g, 0);
    while (std::cin >> tag && tag == (fleet ? "F" : "T")) {
        Obs o;
        if (fleet) detail::read_fleet_contacts(g, o);
        else {
            std::cin >> o.tick >> o.zone >> o.visible >> o.last_seen;
            detail::read_ship(o.self);
            if (o.last_seen >= 0) detail::read_ship(o.enemy);
        }
        std::cin >> count;
        o.mounts.resize(count);
        for (auto& m : o.mounts)
            std::cin >> m.id >> m.kind >> m.barrels >> m.range >> m.reload >> m.remaining;
        std::cin >> count;
        o.projectiles.resize(count);
        for (auto& p : o.projectiles) {
            std::cin >> p.id >> p.owner >> p.kind >> p.ammo >> p.x >> p.y >> p.z >> p.vx >> p.vy >> p.vz;
            if (fleet) std::cin >> p.friendly;
            else p.friendly = p.owner == g.seat;
        }
        if (!fleet && (!(std::cin >> tag) || tag != "AIR")) return 1;
        std::cin >> o.launch_cd >> count;
        o.hangar.resize(count);
        for (auto& h : o.hangar) {
            std::cin >> h.id >> h.kind >> h.hp >> h.count >> h.state;
            if (fleet) std::cin >> h.ammo >> h.deck_position >> h.deck_order;
        }
        std::cin >> count;
        o.aircraft.resize(count);
        for (auto& f : o.aircraft) {
            std::cin >> f.id >> f.owner >> f.kind >> f.x >> f.y >> f.z >> f.vx >> f.vy
                     >> f.heading >> f.hp >> f.count >> f.state >> f.payload >> f.throttle >> f.rudder;
            if (fleet) std::cin >> f.ammo;
            f.friendly = g.friendly(f.owner);
        }
        if (point_progress) {
            if (!(std::cin >> tag >> count) || tag != "P" || count != int(o.points.size())) return 1;
            for (auto& p : o.points)
                std::cin >> p.capturing_team >> p.capture_ticks >> p.capture_required >> p.score_blocked;
        }
        if (!std::cin) return 1;
        Action a = bot.decide(o);
        std::cout << o.tick << ' ' << a.throttle << ' ' << a.rudder << ' ' << a.weapon
                  << ' ' << a.ammo << ' ' << a.target_x << ' ' << a.target_y
                  << ' ' << a.launch << ' ' << a.group << ' ' << a.air_order
                  << ' ' << a.air_x << ' ' << a.air_y << ' ' << a.drop_distance
                  << ' ' << a.drop_heading << ' ' << a.air_throttle << ' ' << a.air_rudder << std::endl;
    }
    return 0;
}
}  // namespace warship

#define WARSHIP_MAIN(BotType) int main() { return warship::run<BotType>(); }
#endif
