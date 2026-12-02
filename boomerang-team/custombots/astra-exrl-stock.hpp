#ifndef ASTRA_EXRL_STOCK_HPP
#define ASTRA_EXRL_STOCK_HPP

// Optional C++17 bridge to the *team* stock bot. Include in the contestant's TU;
// it requires the original source tree. No DART_MAIN, global Bot, or stock names
// escape the private namespace. Do not add this to the lightweight-only build.
#include "astra-exrl-opponents.hpp"
#include <chrono>
#include <limits>
#include <queue>
#include <sstream>
#include <string>
#include <utility>
#pragma push_macro("DART_MAIN")
#undef DART_MAIN
#define DART_MAIN(...)
namespace exrl_stock_source {
#include "../bots/gpt-6.2-astra/player.cpp"
}
#pragma pop_macro("DART_MAIN")

namespace exrl {
enum class StockTime { Now, Observed }; // freeze at init: never mix the two clocks in one Bot history
struct StockHint {
    bool valid=false, projectedSelf=false, continuous=false;
    int seat=-1, t=-1, selfAnchor=-1, othersAt=-1, unknownMates=0, elapsedUs=0;
    dart::Action action{}; // exact return of original decide on ESTIMATED inputs, minus its private synthetic msg
    Pt aim{};              // normalized accepted direction, if a throw/slash/kick is pending or initiated
    Body next{}; std::array<Body,5> path{}; // at t..t+4; holds move, no subsequent offensive command by this clone
    int firstRelease=-1, firstSlash=-1; // intervals 0..3 in this projection; not evidence of a committed action
    double confidence=0; // input quality heuristic, not an action probability
};

// The stock source uses an unnamed namespace. Template on its TU-local type so
// separate contestant TUs do not share an ODR-ambiguous original Bot definition.
template<class Backend> class StockModelT {
    using I=dart::i64;
    using Clock=std::chrono::steady_clock;
    static constexpr int N=dart::MAXP, R=2*dart::MAX_DELAY+5;
    struct Frame {
        I t=-1; dart::u64 rows=0; bool board=false; dart::Obs raw{};
    };
    struct Slot {
        dart::GameInfo info{}; Backend bot{}; dart::Obs input{}; int last=-2;
    };
    std::array<std::unique_ptr<Slot>,N> slots_{}; // distinct Bot, history, learning and radio object per seat
    std::vector<Frame> ring_;
    dart::GameInfo pub_{}; StockTime mode_=StockTime::Now;
    int me_=-1,n_=0,delay_=0,sticky_=-1,admitUs_=6500;
    I now_=-1,lastProbe_=-1; StockHint cached_{};
    static int micros(Clock::time_point start) { return int(std::chrono::duration_cast<std::chrono::microseconds>(Clock::now()-start).count()); }
    static void board(dart::Obs& d,const dart::Obs& s) {
        std::copy_n(s.owner,3,d.owner); std::copy_n(s.taking,3,d.taking); std::copy_n(s.prog,3,d.prog); std::copy_n(s.score,2,d.score);
    }
    static void wire(dart::Obs& d,int k,const dart::Player& p,const dart::Dart& dartIn,I lives,I inv,I team,bool visible) {
        // Whitelist protocol fields: no opponent messages, px/py, intended move,
        // retired/cumulative counters, killer IDs, replay state or private dart counters.
        auto& q=d.p[k]; q=dart::Player{}; q.team=team; q.alive=p.alive; q.vis=visible; q.kills=p.kills;
        d.lives[k]=d.inv[k]=0;
        if(visible) { q.x=p.x; q.y=p.y; q.vx=p.vx; q.vy=p.vy; q.face=p.face; q.st=p.st; q.timer=p.timer;
            q.ax=p.ax; q.ay=p.ay; q.cd=p.cd; q.expose=p.expose; d.lives[k]=lives; d.inv[k]=inv; }
        auto& b=d.d[k]; b=dart::Dart{}; b.st=dartIn.st;
        if(visible || b.st!=dart::D_HAND) { b.x=dartIn.x; b.y=dartIn.y; b.vx=dartIn.vx; b.vy=dartIn.vy; b.left=dartIn.left; b.age=dartIn.age; }
    }
    Frame& make(I t) { Frame& f=ring_[size_t(t%R)]; if(f.t!=t) {f=Frame{}; f.t=t;} return f; }
    const Frame* get(I t) const { if(t<0 || ring_.empty()) return nullptr; const Frame& f=ring_[size_t(t%R)]; return f.t==t?&f:nullptr; }
    bool enemySeat(int k) const { return k>=0 && k<n_ && slots_[k]!=nullptr; }
    bool seenBy(const Frame& f,int viewer,int k) const {
        const auto& p=f.raw.p[k]; const auto& d=f.raw.d[k];
        if(!p.vis) return false; // unknown teammate -> masked, not an invented all-seeing teammate state
        if(pub_.team[k]==pub_.team[viewer] || !p.alive || p.expose>0 || dart::dart_flying(d.st) || d.st==dart::D_RISE ||
           dart::cell_of_point(pub_.cfg,*pub_.map,p.x,p.y,f.t)!=dart::C_GRASS) return true;
        const auto& v=f.raw.p[viewer]; if(!v.vis) return false;
        I dx=p.x-v.x,dy=p.y-v.y; return dx*dx+dy*dy<=pub_.cfg.see_r*pub_.cfg.see_r;
    }
    bool usable(const OpponentModel& m) const {
        return n_ && now_>=0 && m.ready_ && m.now_==now_ && m.me_==me_ && m.n_==n_ && m.delay_==delay_ && m.gi_.map==pub_.map;
    }
    int choose(const OpponentModel& m,int preferred) const {
        if(preferred!=-1 && !enemySeat(preferred)) return -1;
        int pick=-1; double best=1e20;
        const Frame* f=get(std::max<I>(0,now_-delay_)); if(!f) return -1;
        const Frame* row=mode_==StockTime::Observed?f:get(now_); if(!row) return -1;
        const auto& solo=row->raw.p[me_];
        for(int k=0;k<n_;++k) if(enemySeat(k) && (preferred<0 || preferred==k) && (f->rows&(1ULL<<k)) && f->raw.p[k].vis && f->raw.p[k].alive) {
            const auto& p=mode_==StockTime::Observed?f->raw.p[k]:m.current_.p[k]; if(!p.alive || p.unknown) continue;
            double d=std::hypot(double(p.x-solo.x),double(p.y-solo.y));
            if(preferred<0 && d>pub_.cfg.range+2400) continue;
            // Do not rotate every tick: original newLife logic resets movement history on gaps.
            double cost=d-((k==sticky_)?1450.:0.)+(p.st==dart::S_FREE?0.:550.);
            if(cost<best) {best=cost;pick=k;}
        }
        return pick;
    }
    void trajectory(StockHint& h,const OpponentModel& m,const dart::Obs& input) const {
        const bool current=mode_==StockTime::Now; int k=h.seat;
        dart::Game w;
        if(current) w=m.current_;
        else { const auto& f=*get(h.t); dart::Obs a=f.raw; a.t=h.t; a.n=n_; a.seat=me_; w=dart::Game(pub_,a); }
        w.record=true; w.over=false; w.events.clear(); w.events.reserve(24);
        h.path[0]=OpponentModel::body(w.p[k],w.d[k]);
        if(input.me().st==dart::S_THROW || input.me().st==dart::S_SLASH || input.me().st==dart::S_KICK)
            h.aim=Pt{double(input.me().ax),double(input.me().ay)}.unit();
        for(int j=0;j<4;++j) {
            m.terrain(w); std::array<dart::Action,N> a{};
            for(int i=0;i<n_;++i) {
                if(i==k) { a[i]=h.action; if(j) {a[i].act=dart::A_NONE; a[i].ax=a[i].ay=0;} }
                else if(current) a[i]=i==me_?m.carry(m.current_.p[me_]):m.out_[i].actions[j];
                else if(w.p[i].st!=dart::S_RECALL) { Pt v=OpponentModel::vv(w.p[i])*(1./std::max<I>(1,pub_.cfg.run_v));
                    a[i]=OpponentModel::cmd(v.norm()>1?v.unit():v); }
            }
            w.events.clear(); if(!w.over) w.step(a.data()); h.path[j+1]=OpponentModel::body(w.p[k],w.d[k]);
            for(const auto& e:w.events) if(e.a==k) {
                if(!j && (e.type==dart::EV_THROW || e.type==dart::EV_SLASH || e.type==dart::EV_KICK)) h.aim=Pt{double(e.b),double(e.c)}.unit();
                if(e.type==dart::EV_RELEASE) h.firstRelease=j;
                if(e.type==dart::EV_SWING && e.b) h.firstSlash=j;
            }
        }
        h.next=h.path[1];
    }
public:
    // Call ONLY in the initialization budget. Private plans, actual enemy spawns,
    // side-local bases and teammate broadcasts are deliberately unavailable. The
    // stock Bot itself is untouched; only the input changes. No referee Game/seed accepted.
    // fixedSeat>=0 builds just that seat (same decisions, lower startup CPU/RAM).
    void init(const dart::GameInfo& g,StockTime mode=StockTime::Now,int startupBudgetUs=450000,int fixedSeat=-1) {
        auto start=Clock::now(); for(auto& s:slots_) s.reset(); ring_.clear(); pub_={}; n_=0; me_=-1;
        now_=lastProbe_=-1; cached_={}; sticky_=-1; admitUs_=6500; mode_=mode;
        if(!g.map || g.n<2 || g.n>N || g.seat<0 || g.seat>=g.n || g.cfg.mode!=dart::M_ELIM || !g.cfg.clones || startupBudgetUs<=0) return;
        int own=0; for(int k=0;k<g.n;++k) own+=g.team[k]==g.team[g.seat]; if(own!=1) return;
        pub_.map=g.map; pub_.cfg=g.cfg; pub_.n=n_=g.n; pub_.seat=me_=g.seat; pub_.points=g.points;
        pub_.step_ms=g.step_ms; pub_.first_ms=g.first_ms; // elimination has no king
        std::fill_n(pub_.team,N,-1); std::fill_n(pub_.spx,N,-1); std::fill_n(pub_.spy,N,-1);
        std::fill_n(pub_.base_x,N,-1); std::fill_n(pub_.base_y,N,-1);
        for(int k=0;k<n_;++k) {pub_.team[k]=g.team[k];pub_.names[k]=g.names[k];}
        delay_=int(std::clamp<I>(g.cfg.delay,0,dart::MAX_DELAY)); ring_.resize(R);
        // Never do expensive terrain initialization on a normal match tick. Retain
        // initialized seats only if a tight caller startup budget precludes all five.
        int worst=1000; for(int k=0;k<n_;++k) if(pub_.team[k]!=pub_.team[me_] && (fixedSeat==-1 || fixedSeat==k)) {
            if(micros(start)+worst+1500>=startupBudgetUs) break;
            auto begin=Clock::now(); slots_[k]=std::make_unique<Slot>(); auto& s=*slots_[k]; s.info=pub_; s.info.seat=k; s.bot.init(s.info);
            worst=std::max(worst,micros(begin));
        }
    }
    // Ingest every tick even if no time remains for a decide: probe() does this too.
    void observe(const dart::Obs& o) {
        if(!n_ || o.seat!=me_ || o.n!=n_ || o.t<0 || o.t<=now_) return;
        now_=o.t; if(admitUs_>6500) admitUs_-=std::max(1,(admitUs_-6500+7)/8); // recover after a scheduler spike
        const I base=std::max<I>(0,now_-delay_); Frame& mine=make(now_); Frame& others=make(base);
        mine.board=true; board(mine.raw,o);
        for(int k=0;k<n_;++k) { Frame& f=k==me_?mine:others; f.rows|=1ULL<<k;
            wire(f.raw,k,o.p[k],o.d[k],o.lives[k],o.inv[k],pub_.team[k],o.p[k].vis!=0); }
    }
    // Diagnostics. At t=10, delay=4: Observed uses clone-self[6] + others[2];
    // Now uses projected clone-self[10] + others[6]. Solo visibility is recomputed
    // from the viewer at that OTHER sample's time. Never use an absent teammate.
    bool view(const OpponentModel& m,int k,StockTime time,dart::Obs& result) const {
        result=dart::Obs{}; if(!usable(m) || !enemySeat(k)) return false;
        I anchor=std::max<I>(0,now_-delay_),at=time==StockTime::Now?now_:anchor,remote=std::max<I>(0,at-delay_);
        const Frame* f=get(remote); const Frame* latest=get(anchor); const Frame* clock=get(at);
        const dart::u64 all=(1ULL<<n_)-1ULL;
        if(!f || f->rows!=all || !latest || !(latest->rows&(1ULL<<k)) || !clock || !clock->board || !latest->raw.p[k].vis || !latest->raw.p[k].alive) return false;
        result.n=n_; result.seat=k; result.mode=int(pub_.cfg.mode); result.t=at; board(result,clock->raw);
        for(int z=0;z<n_;++z) {
            if(z==k && time==StockTime::Now && now_!=anchor) { const auto& p=m.current_.p[k]; if(!p.alive || p.unknown) return false;
                wire(result,k,p,m.current_.d[k],p.lives,p.inv,pub_.team[k],true); continue; }
            const Frame& src=z==k?*latest:*f;
            wire(result,z,src.raw.p[z],src.raw.d[z],src.raw.lives[z],src.raw.inv[z],pub_.team[z],z==k || seenBy(src,k,z));
        }
        return true;
    }
    int minRemainingUs() const {return admitUs_;}
    int initializedSeats() const { int count=0; for(const auto& s:slots_) count+=s!=nullptr; return count; }
    // Caller supplies REAL remaining wall-clock us AFTER reserving its own work/IO.
    // Admission is conservative (>=6.5ms); stock calls are synchronous and their
    // internal timers are soft, so this is NOT a hard deadline. At most one actual
    // invocation per observed tick; cached repeat of same seat is harmless.
    StockHint probe(const dart::Obs& o,const OpponentModel& m,int remainingUs,int preferredSeat=-1) {
        auto start=Clock::now(); observe(o); StockHint h;
        if(o.t!=now_ || o.n!=n_ || o.seat!=me_ || !usable(m)) return h;
        if(lastProbe_==now_) return preferredSeat<0 || preferredSeat==cached_.seat?cached_:h;
        if(remainingUs<admitUs_+micros(start)) return h;
        int k=choose(m,preferredSeat); if(k<0) return h; Slot& s=*slots_[k];
        if(!view(m,k,mode_,s.input) || s.last==s.input.t || remainingUs<admitUs_+micros(start)) return h;
        h.t=int(s.input.t); h.seat=k; h.selfAnchor=int(std::max<I>(0,now_-delay_)); h.othersAt=std::max(0,h.t-delay_);
        h.projectedSelf=h.t!=h.selfAnchor; h.continuous=s.last==h.t-1;
        for(int z=0;z<n_;++z) if(z!=k && pub_.team[z]==pub_.team[k] && s.input.p[z].alive && !s.input.p[z].vis) ++h.unknownMates;
        h.action=s.bot.decide(s.input); h.action.msg=0; s.last=h.t; sticky_=k;
        h.valid=h.action.ok && dart::action_in_range(h.action,pub_.cfg);
        h.confidence=(h.projectedSelf?m.enemy(k).confidence:1.)*(h.continuous?1.:.81)/(1.+.17*h.unknownMates);
        if(h.valid) trajectory(h,m,s.input);
        h.elapsedUs=micros(start); admitUs_=std::max({6500,admitUs_*99/100,h.elapsedUs+750});
        lastProbe_=now_; cached_=h; return h;
    }
};
using StockModel=StockModelT<exrl_stock_source::Bot>;
} // namespace exrl
#endif
