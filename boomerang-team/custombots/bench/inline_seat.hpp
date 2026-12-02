// Force-include this before the *unmodified* bot source in the dev DLL build.
// No SDK object or C++ allocation crosses a DLL boundary; the protocol is the ABI.
#pragma once
#include "dart.hpp"

namespace exrl_bench {
template<class T> struct Seat {
    static dart::GameInfo& information() { static dart::GameInfo value; return value; }
    static T& strategy() { static T value; return value; }
    static int init(const char* header) {
        std::istringstream in(header);
        auto& gi = information();
        if (!dart::read_info(in, gi)) return 0;
        dart::current_info() = &gi;  // Set before construction and optional init, like run_bot.
        dart::call_init(strategy(), gi, 0);
        return 1;
    }
    static int step(const char* observation, long long* out) {
        static dart::Obs ob;
        std::istringstream in(observation);
        if (!dart::read_obs(in, information(), ob)) return 0;
        const auto a = strategy().decide(ob);
        // The SDK executable writes exactly six integers. a.ok is not on the wire.
        out[0] = a.mx; out[1] = a.my; out[2] = a.act;
        out[3] = a.ax; out[4] = a.ay; out[5] = a.msg;
        return 1;
    }
};
}
#undef DART_MAIN
#define DART_MAIN(T) \
    extern "C" __declspec(dllexport) int exrl_init(const char* h) noexcept { \
        try { return exrl_bench::Seat<T>::init(h); } catch (...) { return 0; } \
    } \
    extern "C" __declspec(dllexport) int exrl_step(const char* obs, long long* out) noexcept { \
        try { return exrl_bench::Seat<T>::step(obs, out); } catch (...) { return 0; } \
    }
