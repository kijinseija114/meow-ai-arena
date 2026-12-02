// Dev only: a fresh Windows process and six separately loaded DLL images per game.
// This uses the real physics and wire codec, NOT the arena's timing/fault isolation.
#include "dart.hpp"
#include <filesystem>
#include <fstream>
#include <iterator>

namespace fs = std::filesystem;
using dart::i64;
struct Seat {
    HMODULE module;
    int (*init)(const char*);
    int (*step)(const char*, long long*);
    int invalid = 0;
};

static int run(int argc, wchar_t** argv) {
    if (argc != 5 && argc != 6) throw std::runtime_error("usage: inline-game ID DEV_SEED MAP DLL_DIR [REPLAY]");
    const int id = std::stoi(argv[1]), side = id % 2;
    const auto seed = std::stoull(argv[2]);
    if (id < 0 || argv[2][0] == L'-' || seed <= 32) throw std::runtime_error("inline is for development seeds above 32 only");
    std::ifstream input(fs::path(argv[3]), std::ios::binary);
    if (!input) throw std::runtime_error("cannot read map");
    std::string text{std::istreambuf_iterator<char>(input), {}};
    if (text.compare(0,3,"\xef\xbb\xbf") == 0) text.erase(0,3);
    auto map = std::make_shared<dart::Map>();
    const auto error = dart::parse_map(text, *map);
    if (!error.empty()) throw std::runtime_error(error);
    dart::Config cf;
    cf.set("MODE", "3"); cf.set("CLONES", "5"); cf.set("SOLO_SIDE", std::to_string(side));
    if (map->name != "caldera" || !map->modes[cf.mode] || !dart::cfg_problem(cf).empty() || cf.nplayers() != 6)
        throw std::runtime_error("unexpected clone configuration");
    auto formation = dart::Formation::defaults(*map, cf);
    for (int k = 0; k < 6; ++k) formation.names[k] = k == 5*side ? "astra-exrl" : "astra";
    const bool replay = argc == 6;
    dart::Game g(cf, map, replay, seed, &formation);
    Seat seats[6]{};
    int clone = 0;
    for (int k = 0; k < 6; ++k) {
        auto& s = seats[k];
        auto dll = fs::path(argv[4]) / (k == 5*side ? "solo.dll" : "clone" + std::to_string(clone++) + ".dll");
        s.module = LoadLibraryW(dll.c_str());
        if (!s.module) throw std::runtime_error("LoadLibrary failed: " + std::to_string(GetLastError()));
        for (int j = 0; j < k; ++j) if (s.module == seats[j].module) throw std::runtime_error("seats share a DLL image");
        s.init = reinterpret_cast<decltype(s.init)>(GetProcAddress(s.module, "exrl_init"));
        s.step = reinterpret_cast<decltype(s.step)>(GetProcAddress(s.module, "exrl_step"));
        if (!s.init || !s.step) throw std::runtime_error("bot does not export the DART_MAIN adapter");
        if (!s.init(dart::protocol_header(g.info_for(k, 10, 1000)).c_str())) throw std::runtime_error("bot init failed");
    }
    std::ofstream out;
    if (replay) {
        out.open(fs::path(argv[5]), std::ios::binary);
        if (!out) throw std::runtime_error("cannot create dev replay");
        out << dart::replay_header(g, formation.names) << "LIMITS 10.000 1000.000\n";
    }
    size_t ev = 0;
    auto events = [&] { while (ev < g.events.size()) out << dart::replay_event(g.events[ev++]); };
    if (replay) events();
    while (!g.over) {
        dart::Action actions[dart::MAXP];
        std::string faults;
        const auto t = g.t;
        if (replay) out << dart::replay_state(g);
        for (int k = 0; k < 6; ++k) {
            long long a[6];
            if (!seats[k].step(dart::protocol_step(g.observe(k)).c_str(), a)) throw std::runtime_error("bot decide failed");
            std::string wire;
            for (int j = 0; j < 6; ++j) { if (j) wire += ' '; wire += std::to_string(a[j]); }
            wire += '\r';  // SDK stdout is Windows text mode; arena removes LF but retains CR.
            actions[k] = dart::parse_action(wire, g.cf);
            if (!actions[k].ok) {
                ++seats[k].invalid;
                if (replay) {
                    auto detail = wire.substr(0,60);
                    if (detail.back() == '\r') detail.replace(detail.size()-1, 1, "\\x0D");
                    if (wire.size() > 60) detail += "...";
                    faults += "F " + std::to_string(t) + " " + std::to_string(k) + " invalid " + detail + "\n";
                }
            }
        }
        g.step(actions);
        if (replay) { out << dart::replay_actions(t,actions,6,g.cf); events(); out << faults; }
    }
    if (replay) {
        out << dart::replay_state(g) << dart::replay_end(g); out.close();
        if (!out) throw std::runtime_error("failed writing dev replay");
    }
    int ranks[dart::MAXP]{}; g.ranks(ranks);
    std::cout << "{\"id\":" << id << ",\"seed\":" << seed << ",\"map\":\"caldera\",\"mode\":3,\"mode_name\":\"elimination\",\"n\":6,\"steps\":"
              << g.t << ",\"winner\":" << g.winner << ",\"digest\":\"" << g.digest() << "\",\"formation_errors\":[\"\",\"\"],\"players\":[";
    for (int k = 0; k < 6; ++k) {
        const auto& p = g.p[k];
        if (k) std::cout << ',';
        std::cout << "{\"seat\":" << k << ",\"name\":\"" << formation.names[k] << "\",\"team\":" << p.team
                  << ",\"alive\":" << p.alive << ",\"rank\":" << ranks[k] << ",\"dead_t\":" << p.dead_t << ",\"killer\":" << p.killer
                  << ",\"cause\":" << p.cause << ",\"kills\":" << p.kills << ",\"status\":\"in_process_unchecked\",\"timeouts\":null,\"invalid\":"
                  << seats[k].invalid << ",\"faults_total\":" << seats[k].invalid << '}';
    }
    std::cout << "]}\n";
    // Keep modules loaded through program exit: global/static bot state is private to this game.
    return 0;
}
int wmain(int argc, wchar_t** argv) {
    try { return run(argc, argv); }
    catch (const std::exception& e) { std::cerr << "inline-game: " << e.what() << '\n'; return 1; }
}
