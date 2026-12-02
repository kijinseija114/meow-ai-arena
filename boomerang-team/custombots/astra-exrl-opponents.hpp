#ifndef ASTRA_EXRL_OPPONENTS_HPP
#define ASTRA_EXRL_OPPONENTS_HPP

// Public-observation shadow of the TEAM gpt-6.2-astra clones. No I/O, seed,
// private plans/radio, or judge Game/history. The stock bot's cheap sparAction,
// knownDart, testAim and collateral rules are the policy priors, NOT five calls
// to its wall-clock-budgeted beam search. All seats decide simultaneously; the
// simulator below is the same public dart::Game a contestant can construct.
#include "dart.hpp"
#include <algorithm>
#include <array>
#include <cmath>
#include <memory>
#include <vector>

namespace exrl {
inline constexpr int H = 18;
struct Pt {
    double x=0, y=0;
    Pt operator+(Pt b) const { return {x+b.x,y+b.y}; }
    Pt operator-(Pt b) const { return {x-b.x,y-b.y}; }
    Pt operator*(double b) const { return {x*b,y*b}; }
    double dot(Pt b) const { return x*b.x+y*b.y; }
    double norm() const { return std::sqrt(dot(*this)); }
    Pt unit() const { const double l=norm(); return l>1e-8?*this*(1/l):Pt{}; }
    Pt side() const { return {-y,x}; }
};
struct Body {
    double x=0,y=0,vx=0,vy=0;
    int st=dart::S_DEAD,timer=0,cd=0;
    bool alive=false,hand=false;
};
struct Flight {
    Pt a{},b{}; // Closed swept endpoints; not the throw-release animation.
    double weight=0;
    bool on=false,known=false; // known = this release/recall already signalled in the PUBLIC delayed sample.
    int state=dart::D_HAND;    // D_OUT / D_BACK / D_CALL at segment start.
};
struct Forecast {
    bool active=false;           // body located, not a guarantee it survived the delay
    double confidence=0,throwChance=0; // body at now; evidence of a throw now/next three ticks
    dart::Action action{};       // most likely command THIS tick (locked actions are not re-issued)
    Pt throwAim{};               // unit vector for first pending/predicted throw, zero if absent
    int firstRelease=-1,firstSlash=-1,committedSlash=-1; // interval indices, not decision start times
    std::array<Body,H+1> body{}; // j = beginning of now+j; populated to H, including after death
    std::array<Flight,H> flight{};
    std::array<dart::Action,H> actions{};
    std::array<bool,H> swing{};
};
struct ShotResult {
    // Nominal (active parry) branch. A shot can hit multiple players and THEN
    // be blocked; firstClash is a dart/dart stop, never labelled as a parry.
    int firstHit=-1,firstBlock=-1,blocker=-1,firstClash=-1;
    dart::i64 hitMask=0,openHitMask=0; // open = no extra reaction to the candidate
    double hit=0,block=0;             // heuristic scores in [0,1], not calibrated probabilities
    bool legal=false;
};

class OpponentModel {
    template<class> friend class StockModelT; // optional bridge shares only this public-observation projection
    using I=dart::i64;
    static constexpr int N=dart::MAXP;
    static constexpr int Ring=2*dart::MAX_DELAY+H+24;
    struct Node { Body b{}; dart::Dart d{}; Pt ax{}; int expose=0; };
    struct Frame { I t=-1; std::array<Node,N> u{}; };
    struct Self { I t=-1; dart::Player p{}; dart::Dart d{}; dart::Action a{}; bool command=false; };
    struct Track {
        I seen=-10000, sample=-1; dart::Player p{};
        Pt intent{}; double trust=0,aimLead=.62,throwRange=4800,err=220;
        int throws=0,dashes=0; bool lastHand=true;
    };
    struct Parry { bool now=false,soon=false; Pt aim{}; };
    struct Choice { dart::Action a{}; double threat=0; };
    struct Branch { int hit=-1,block=-1,blocker=-1,clash=-1; I mask=0; double value=0; bool changed=false; };
    dart::GameInfo gi_{};
    std::vector<std::shared_ptr<const dart::Map>> maps_;
    std::vector<Self> self_; std::vector<Frame> frames_;
    std::array<Track,N> tr_{};
    std::array<Forecast,N> out_{};
    dart::Game current_; // constructed from our redacted public Obs; never referee-owned
    I now_=-1,base_=-1; int me_=0,n_=0,delay_=0;
    bool ready_=false;

    static double sat(double x) { return std::clamp(x,0.,1.); }
    static I ir(double x) { return std::llround(x); }
    template<class T> static Pt xy(const T& p) { return {double(p.x),double(p.y)}; }
    template<class T> static Pt vv(const T& p) { return {double(p.vx),double(p.vy)}; }
    static dart::Action cmd(Pt m,int act=0,Pt aim={}) {
        dart::Action a; a.mx=ir(m.x*1000); a.my=ir(m.y*1000);
        a.act=act; a.ax=ir(aim.x*1000); a.ay=ir(aim.y*1000); return a;
    }
    static Body body(const dart::Player& p,const dart::Dart& d) {
        return {double(p.x),double(p.y),double(p.vx),double(p.vy),int(p.st),int(p.timer),int(p.cd),bool(p.alive&&!p.unknown),d.st==dart::D_HAND};
    }
    static Node node(const dart::Player& p,const dart::Dart& d) {
        return {body(p,d),d,{double(p.ax),double(p.ay)},int(p.expose)};
    }
    // Copy the wire fields explicitly (also safe for an in-process protocol harness).
    static dart::Player publicP(const dart::Obs& o,int k,I team) {
        const auto& s=o.p[k]; dart::Player p;
        p.alive=s.alive; p.vis=s.vis; p.kills=s.kills; p.team=team; p.unknown=p.alive&&!p.vis;
        if(p.vis) { p.x=p.px=s.x; p.y=p.py=s.y; p.vx=s.vx; p.vy=s.vy; p.face=s.face;
            p.st=s.st; p.timer=s.timer; p.ax=s.ax; p.ay=s.ay; p.cd=s.cd; p.expose=s.expose;
            p.lives=o.lives[k]; p.inv=o.inv[k]; }
        return p;
    }
    static dart::Dart publicD(const dart::Dart& s) {
        dart::Dart d; d.st=s.st; d.x=s.x; d.y=s.y; d.vx=s.vx; d.vy=s.vy; d.left=s.left; d.age=s.age; return d;
    }
    const Self* own(I t) const { if(t<0) return nullptr; const auto& a=self_[size_t(t%Ring)]; return a.t==t?&a:nullptr; }
    const Frame* frame(I t) const { if(t<0) return nullptr; const auto& f=frames_[size_t(t%Ring)]; return f.t==t?&f:nullptr; }
    void store(const dart::Game& w) {
        Frame& f=frames_[size_t(w.t%Ring)]; f.t=w.t;
        for(int k=0;k<n_;++k) f.u[k]=node(w.p[k],w.d[k]);
    }
    int phase(I t) const {
        I fallen,warn; dart::collapse_state(gi_.cfg,*gi_.map,t,fallen,warn); return int(fallen);
    }
    void terrain(dart::Game& w) const { int f=phase(w.t); w.live=maps_[f]; w.live_fallen=f; }
    static bool clear(const dart::Map& m,Pt a,Pt b) { return !dart::wall_between(m,ir(a.x),ir(a.y),ir(b.x),ir(b.y)); }
    bool visible(const Frame& f,int viewer) const {
        const Node& target=f.u[me_]; const auto& a=target.b; const auto& v=f.u[viewer].b;
        if(!a.alive) return false;
        if(a.hand && target.expose<=0 && dart::cell_of_point(gi_.cfg,*gi_.map,ir(a.x),ir(a.y),f.t)==dart::C_GRASS) {
            return v.alive && (xy(a)-xy(v)).norm()<=gi_.cfg.see_r;
        }
        if(!a.hand && !dart::dart_flying(target.d.st) && target.d.st!=dart::D_RISE && target.expose<=0 &&
           dart::cell_of_point(gi_.cfg,*gi_.map,ir(a.x),ir(a.y),f.t)==dart::C_GRASS)
            return v.alive && (xy(a)-xy(v)).norm()<=gi_.cfg.see_r;
        return true;
    }
    const Node* sight(int k,I stamp,int& age) const {
        // A clone sees itself now; its solo target and EVERY teammate are delayed.
        // Last visible position only; do not use the solo's true position in brush.
        for(age=0;age<=12 && stamp>=age;++age) {
            const Frame* f=frame(stamp-age);
            if(f && visible(*f,k)) return &f->u[me_];
        }
        return nullptr;
    }
    void learn(int k,I stamp,const dart::Player& p,const dart::Dart& d) {
        Track& m=tr_[k]; if(stamp==m.sample) return;
        m.sample=stamp;
        if(!p.alive) { m=Track{}; m.sample=stamp; return; }
        if(!p.vis) return;
        bool consecutive=(m.seen+1==stamp);
        if(const Frame* old=frame(stamp)) if(old->u[k].b.alive)
            m.err=.87*m.err+.13*std::min(1600.,(xy(p)-xy(old->u[k].b)).norm());
        if(p.st==dart::S_FREE || p.st==dart::S_THROW || p.st==dart::S_THROWN) {
            double vmax=gi_.cfg.run_v*(p.st==dart::S_FREE?1.:gi_.cfg.throw_move*.01);
            Pt v=vv(p), dv=consecutive?v-vv(m.p):Pt{};
            Pt target=v+dv*1.35; const double speed=target.norm();
            Pt u=target.unit()*std::min(1.,speed/std::max(1.,vmax));
            m.intent=consecutive?u*.77+m.intent*.23:u; m.trust=consecutive?.94:.78;
        } else if(!consecutive) m.trust=0;
        bool throwing=consecutive && m.lastHand &&
            ((p.st==dart::S_THROW && m.p.st!=dart::S_THROW) ||
             (gi_.cfg.throw_pre<=1 && d.st==dart::D_OUT && !d.age && m.p.st==dart::S_FREE));
        if(throwing) {
            ++m.throws;
            I s=std::max<I>(0,stamp-1-delay_); int oldAge=0; const Node* seen=sight(k,s,oldAge);
            if(seen && !oldAge) {
                Pt diff=xy(seen->b)-xy(m.p), vel=vv(seen->b), line=p.st==dart::S_THROW?Pt{double(p.ax),double(p.ay)}:vv(d);
                double r=diff.norm(); m.throwRange=.78*m.throwRange+.22*std::clamp(r,1600.,7500.);
                Pt normal=line.unit().side(); double crossV=vel.dot(normal);
                if(std::abs(crossV)>75) {
                    double lead=-diff.dot(normal)/crossV/(delay_+gi_.cfg.throw_pre+r/std::max(1.,.81*gi_.cfg.dart_v));
                    if(lead>-.4 && lead<1.6) m.aimLead=.76*m.aimLead+.24*std::clamp(lead,0.,1.3);
                }
            }
        }
        if(consecutive && p.st==dart::S_DASH && m.p.st!=dart::S_DASH) ++m.dashes;
        m.p=p; m.seen=stamp; m.lastHand=d.st==dart::D_HAND;
    }
    static bool canSlash(const Body& b,const dart::Config& c) {
        return b.alive && b.hand && (b.st==dart::S_FREE || (c.dash_slash && b.st==dart::S_DASH &&
               b.timer>c.dash_post && b.timer<=c.dash_post+c.dash_t));
    }
    // One public-physics flight step without collisions with other actors/darts.
    // Used ONLY inside an enemy's delayed perception / for the caught segment's
    // endpoint. Actual shadow fights use Game::step for block, clash and hits.
    static Pt rawEnd(const dart::Config& c,const dart::Dart& d,Pt owner) {
        I x=d.x,y=d.y,sp=dart::dart_step_len(c,d);
        if(d.st==dart::D_OUT) { sp=std::min(sp,d.left); x+=dart::rdiv(d.vx*sp,1000); y+=dart::rdiv(d.vy*sp,1000); }
        else if(sp>0) { I dx=ir(owner.x)-x,dy=ir(owner.y)-y,l=dart::ilen(dx,dy);
            if(l<=sp) return owner;
            x+=dart::rdiv(dx*sp,l); y+=dart::rdiv(dy*sp,l); }
        return {double(x),double(y)};
    }
    Parry parry(const dart::Map& map,const dart::Player& p,const dart::Dart& hand,const Node& source,int lag) const {
        const auto& c=gi_.cfg; Parry plan;
        if(!c.block || !canSlash(body(p,hand),c)) return plan;
        bool wind=source.b.alive && source.b.st==dart::S_THROW && source.d.st==dart::D_HAND;
        bool rise=source.b.alive && source.b.st==dart::S_RECALL && source.d.st==dart::D_RISE;
        if(!wind && !rise && !dart::dart_flying(source.d.st)) return plan;
        Pt at=xy(p), owner=xy(source.b), v=vv(source.b); auto d=source.d;
        if((at-(wind?owner:xy(d))).norm()>c.slash_reach+(lag+c.slash_pre+3)*std::max({c.dart_v,c.ret_v,c.recall_v})+500) return plan;
        Pt stop=at, speed=vv(p);
        for(int j=0;j<c.slash_pre;++j) { double l=speed.norm(); if(l<=c.acc) break; speed=speed*(1.-c.acc/l); stop=stop+speed; }
        const int when=lag+int(c.slash_pre)-1;
        for(int j=0;j<=when+3;++j) {
            // Only this delayed sample is available to the defender. Returning
            // dart owner/delayed release origin and later body pushes are estimates.
            Pt next=owner+v; owner=next; bool fresh=false;
            if(wind && j+1==source.b.timer) { d.st=dart::D_OUT; d.x=ir(owner.x); d.y=ir(owner.y); d.vx=ir(source.ax.x); d.vy=ir(source.ax.y); d.left=c.range; d.age=0; fresh=true; }
            if(rise && j+1==source.b.timer) { d.st=dart::D_CALL; d.age=0; }
            if(!dart::dart_flying(d.st)) continue;
            Pt a=xy(d), delta=a-stop;
            if(j>=when && delta.norm()<=c.slash_reach && clear(map,stop,a)) {
                plan.soon=true; if(j==when) {plan.now=true; plan.aim=delta.unit();} return plan;
            }
            if(fresh) continue;
            Pt b=rawEnd(c,d,owner);
            if(!(d.st==dart::D_CALL && c.recall_wall) && !clear(map,a,b)) break;
            if(d.st!=dart::D_OUT && (b-owner).norm()<=c.catch_r) break;
            if(d.st==dart::D_OUT) {
                d.left-=std::min(d.left,dart::dart_step_len(c,d));
                if(!d.left) { d.st=dart::D_BACK; d.age=-1; }
            }
            d.x=ir(b.x); d.y=ir(b.y); ++d.age;
        }
        return plan;
    }
    bool stand(Pt p,I t) const {
        const auto& m=*gi_.map; int c=dart::cell_of_point(gi_.cfg,m,ir(p.x),ir(p.y),t);
        return (c==dart::C_FLOOR || c==dart::C_GRASS) && !dart::circle_hits_wall(m,gi_.cfg.body_r,ir(p.x),ir(p.y));
    }
    static double lineDistance(Pt p,Pt a,Pt b) {
        Pt ab=b-a; double q=ab.dot(ab); return (p-a-ab*(q>0?sat((p-a).dot(ab)/q):0)).norm();
    }
    Choice policy(const dart::Game& w,int k,const dart::Map& map) const {
        const auto& c=gi_.cfg; const auto& p=w.p[k]; const auto& d=w.d[k]; const Track& mem=tr_[k];
        Choice z; if(!p.alive || p.unknown || p.st==dart::S_RECALL) return z;
        I stamp=std::max<I>(0,w.t-delay_); int stale=0; const Frame* view=frame(stamp); const Node* target=sight(k,stamp,stale);
        Pt at=xy(p), v=vv(p); bool armed=d.st==dart::D_HAND;
        Pt center{.5*map.width(),.5*map.height()};
        Pt there=target?xy(target->b):center, tv=target?vv(target->b):Pt{};
        double dist=(there-at).norm(), flightTime=dist/std::max(1.,.81*c.dart_v);
        Pt aim=(there+tv*(mem.aimLead*std::min(16.,double(w.t-stamp)+c.throw_pre+flightTime))-at).unit();
        Pt radial=(there+tv*std::min(3.,double(w.t-stamp))-at).unit(), lateral=radial.side();
        if(lateral.dot(v)<0 || (v.norm()<35 && lateral.dot(center-at)<0)) lateral=lateral*(-1);
        Pt guide=(target && !stale)?(radial*(armed?(dist>5000?1.:dist<2700?-.4:.1):.48)+lateral*.88).unit():(center-at).unit();
        if(!armed && d.st==dart::D_GROUND && (xy(d)-at).norm()<3400) guide=(xy(d)-at).unit();
        double trust=mem.trust/(1.+.10*std::max<I>(0,w.t-mem.seen));
        Pt move=mem.intent*trust+guide*(1.-trust);
        // A stopped clone frequently camps. Do not normalize a near-zero intent.
        if(move.norm()>.53) move=move.unit();
        if(!stand(at+move*(2.4*c.run_v),w.t+2)) {
            if(stand(at+radial*(2.4*c.run_v),w.t+2)) move=radial;
            else if(stand(at+lateral*(2.4*c.run_v),w.t+2)) move=lateral;
            else if(stand(at-lateral*(2.4*c.run_v),w.t+2)) move=lateral*(-1);
            else move={};
        }
        const bool free=p.st==dart::S_FREE, cancel=c.dash_slash&&w.dash_moving(p);
        if(!(free || cancel)) { z.a=cmd(move); return z; }
        Parry defense;
        if(view && (visible(*view,k) || dart::dart_flying(view->u[me_].d.st))) defense=parry(map,p,d,view->u[me_],int(w.t-stamp));
        if(defense.now) { z.a=cmd(move,dart::A_MELEE,defense.aim); return z; }
        Pt near=target?there+tv*std::min(5.,double(w.t-stamp)+1.):there;
        if(target && stale<3 && (near-at).norm()<(armed?c.slash_reach:c.kick_reach)+130 && clear(map,at,near)) {
            bool friendly=false; Pt cut=(near-at).unit();
            if(armed && view) for(int q=0;q<n_;++q) if(q!=k && gi_.team[q]==gi_.team[k] && view->u[q].b.alive) {
                Pt rel=xy(view->u[q].b)+vv(view->u[q].b)*2.-at; double l=rel.norm();
                if(l<c.slash_reach && (l<=c.body_r || rel.dot(cut)>.001*c.slash_cos*l)) friendly=true;
            }
            if(!friendly) {z.a=cmd(move,dart::A_MELEE,cut); return z;}
        }
        if(!free) { z.a=cmd(move); return z; }
        if(!armed && c.recall && d.st==dart::D_GROUND && (xy(d)-at).norm()>3500 && (!target || dist>4400)) {
            z.a=cmd({},dart::A_RECALL); return z;
        }
        // The stock shooter penalizes shooting through allies more strongly
        // than hitting an enemy. Friendly bodies use THIS clone's delayed view.
        if(armed && target && stale<3 && !defense.soon && dist<c.range+700 && clear(map,at,there)) {
            bool busy=!target->b.hand || (target->b.st!=dart::S_FREE && target->b.timer>w.t-stamp+1);
            double q=.69-.32*sat((dist-2800.)/3100.)+.20*busy+.12*sat((mem.throwRange-dist)/2100.)-.13*stale;
            q-=.12*sat((w.t-c.col_start)/90.);
            Pt end=at+aim*std::min<double>(c.range,dist+700.);
            if(view) for(int f=0;f<n_;++f) if(f!=k && gi_.team[f]==gi_.team[k] && view->u[f].b.alive) {
                const Body& b=view->u[f].b; Pt pp=xy(b)+vv(b)*std::min(6.,double(w.t-stamp)+2.);
                double along=(pp-at).dot(aim); if(along<200) continue;
                double gap=lineDistance(pp,at,end); q-=.58*sat((c.body_r+c.dart_r+360.-gap)/720.);
            }
            z.threat=sat(q);
            if(q>=.50) { z.a=cmd(move,dart::A_THROW,aim); return z; }
        }
        if(free && !defense.soon && !p.cd && target && !stale && dist>2300 && dist<5000 &&
           (!target->b.hand || mem.dashes>1) && !armed && stand(at+radial*(c.dash_t*c.dash_v),w.t+6)) {
            z.a=cmd(move,dart::A_DASH,radial); return z;
        }
        z.a=cmd(move); return z;
    }
    dart::Action carry(const dart::Player& p) const {
        if(p.st==dart::S_RECALL) return {};
        if(const Self* s=own(now_-1)) if(s->command) return cmd({s->a.mx*.001,s->a.my*.001});
        double l=std::max(1.,double(gi_.cfg.run_v)); Pt m=vv(p)*(1./l); return cmd(m.norm()>1.?m.unit():m);
    }
    dart::Action replay(const dart::Game& w) const {
        const Self* s=own(w.t); if(s && s->command) return s->a;
        const Self* e=own(w.t+1); const auto& p=w.p[me_];
        if(!e) return carry(p);
        double l=std::max(1.,double(gi_.cfg.run_v)); Pt v=vv(e->p)*(1./l); if(v.norm()>1) v=v.unit();
        auto a=cmd(v); if(p.st!=e->p.st && (p.st==dart::S_FREE || w.dash_moving(p))) {
            const int st=int(e->p.st);
            a.act=st==dart::S_THROW?dart::A_THROW:st==dart::S_SLASH||st==dart::S_KICK?dart::A_MELEE:st==dart::S_DASH?dart::A_DASH:st==dart::S_RECALL?dart::A_RECALL:dart::A_NONE;
            a.ax=e->p.ax; a.ay=e->p.ay; if(a.act==dart::A_RECALL) a.mx=a.my=0;
        }
        return a;
    }
    Branch trial(const dart::Action& shot,int horizon,bool react) const {
        Branch r; dart::Game w=current_; w.record=true; w.events.clear(); w.events.reserve(32);
        std::array<Node,H> solo{};
        for(int j=0;j<horizon && !w.over;++j) {
            terrain(w); const auto& map=*w.live; solo[j]=node(w.p[me_],w.d[me_]);
            std::array<dart::Action,N> a{};
            for(int k=0;k<n_;++k) {
                if(k==me_) { a[k]=shot; if(j) {a[k].act=0; a[k].ax=a[k].ay=0;} continue; }
                a[k]=out_[k].actions[j];
                if(react && j>=delay_+1 && gi_.team[k]!=gi_.team[me_]) {
                    const auto& screen=solo[j-delay_];
                    // Any flying dart is public; a grass-concealed throw windup
                    // is exposed by the throw (EXPOSE=0 variants need LOS range).
                    bool see=screen.expose>0 || dart::dart_flying(screen.d.st) || screen.d.st==dart::D_RISE ||
                        dart::cell_of_point(gi_.cfg,*gi_.map,ir(screen.b.x),ir(screen.b.y),w.t-delay_)!=dart::C_GRASS;
                    if(!see) {const Body& old=out_[k].body[j-delay_]; see=old.alive && (xy(old)-xy(screen.b)).norm()<=gi_.cfg.see_r;}
                    if(see) {
                        auto d=parry(map,w.p[k],w.d[k],screen,delay_);
                        if(d.now) { a[k].act=dart::A_MELEE; a[k].ax=ir(d.aim.x*1000.); a[k].ay=ir(d.aim.y*1000.); }
                        else if(d.soon && (a[k].act==dart::A_THROW || a[k].act==dart::A_DASH)) a[k].act=dart::A_NONE;
                        const auto& orig=out_[k].actions[j];
                        r.changed|=a[k].act!=orig.act || (a[k].act==dart::A_MELEE && (a[k].ax!=orig.ax || a[k].ay!=orig.ay));
                    }
                }
            }
            w.events.clear(); w.step(a.data());
            for(const auto& e:w.events) {
                if(e.type==dart::EV_HIT && e.a==me_ && gi_.team[e.b]!=gi_.team[me_]) {
                    if(r.hit<0) r.hit=j;
                    r.mask|=I(1)<<e.b;
                    r.value=std::max(r.value,out_[e.b].confidence/(1.+.026*j));
                }
                if(e.type==dart::EV_BLOCK && e.b==me_ && r.block<0) { r.block=j; r.blocker=int(e.a); }
                if(e.type==dart::EV_CLASH && e.a==me_ && r.clash<0) r.clash=j;
            }
            if(r.block>=0 || r.clash>=0 || (j>=gi_.cfg.throw_pre && !dart::dart_flying(w.d[me_].st))) break;
        }
        return r;
    }
public:
    void init(const dart::GameInfo& g) {
        // Copy only fields made public to this seat. Avoid reading unspecified
        // trailing array slots in hand-built GameInfos or retaining g by reference.
        gi_={}; gi_.cfg=g.cfg; gi_.map=g.map; gi_.n=n_=g.n; gi_.seat=me_=g.seat;
        gi_.king[0]=g.king[0]; gi_.king[1]=g.king[1]; gi_.points=g.points;
        for(int k=0;k<n_;++k) { gi_.team[k]=g.team[k]; bool ownSide=g.team[k]==g.team[me_];
            gi_.spx[k]=ownSide?g.spx[k]:-1; gi_.spy[k]=ownSide?g.spy[k]:-1;
            gi_.base_x[k]=ownSide?g.base_x[k]:-1; gi_.base_y[k]=ownSide?g.base_y[k]:-1; }
        delay_=int(std::clamp<I>(g.cfg.delay,0,dart::MAX_DELAY)); maps_.clear(); maps_.push_back(g.map);
        for(int i=1;i<=g.map->nwave;++i) maps_.push_back(std::make_shared<const dart::Map>(dart::live_map(g.cfg,*g.map,dart::wave_fall_step(g.cfg,i-1))));
        self_.assign(Ring,Self{}); frames_.assign(Ring,Frame{}); tr_={}; out_={}; now_=base_=-1; ready_=false;
    }
    // Same-tick calls do not double-learn or erase remember(). init per match.
    void observe(const dart::Obs& o) {
        if(!n_ || o.t<0 || o.n!=n_ || o.seat!=me_ || now_==o.t) return;
        if(o.t<now_ || (now_>=0 && o.t-now_>=Ring)) {
            self_.assign(Ring,Self{}); frames_.assign(Ring,Frame{}); tr_={};
        }
        now_=o.t; base_=std::max<I>(0,now_-delay_); out_={};
        Self& me=self_[size_t(now_%Ring)]; me.t=now_; me.p=publicP(o,me_,gi_.team[me_]); me.d=publicD(o.d[me_]); me.command=false;
        dart::Obs snap; std::copy_n(o.owner,3,snap.owner); std::copy_n(o.taking,3,snap.taking);
        std::copy_n(o.prog,3,snap.prog); std::copy_n(o.score,2,snap.score);
        snap.t=base_; snap.n=n_; snap.seat=me_; snap.mode=o.mode;
        std::array<double,N> conf{},mass{}; std::array<bool,N> known{};
        std::array<int,N> lock{}; lock.fill(-1);
        for(int k=0;k<n_;++k) {
            auto p=publicP(o,k,gi_.team[k]); auto d=publicD(o.d[k]);
            if(!p.vis && d.st==dart::D_HAND) d=dart::Dart{};
            if(k==me_) { if(const Self* s=own(base_)) { p=s->p; d=s->d; }
                else { p=dart::Player{}; p.vis=0; p.unknown=1; d=dart::Dart{}; } }
            else {
                learn(k,base_,p,d); const Track& m=tr_[k];
                I age=base_-m.seen;
                if(p.alive && !p.vis && age<=14) {
                    const Frame* pred=frame(base_); p=m.p; p.vis=1; p.unknown=0;
                    if(pred && pred->u[k].b.alive) { const Node& u=pred->u[k]; const auto& b=u.b;
                        p.x=ir(b.x); p.y=ir(b.y); p.vx=ir(b.vx); p.vy=ir(b.vy); p.st=b.st; p.timer=b.timer; p.ax=ir(u.ax.x); p.ay=ir(u.ax.y); p.cd=b.cd; p.expose=u.expose; }
                    else { p.st=dart::S_FREE; p.timer=0; p.ax=p.ay=0; }
                    if(d.st==dart::D_HAND) {d.x=p.x; d.y=p.y;}
                }
                conf[k]=p.alive&&p.vis ? (1./(1.+.145*age))*(1./(1.+m.err*std::min<I>(now_-base_,5)/11500.)) : 0.;
                known[k]=dart::dart_flying(d.st) || (o.p[k].vis && (p.st==dart::S_THROW || p.st==dart::S_RECALL));
                mass[k]=known[k]?1.:0.;
                if(o.p[k].vis && p.st==dart::S_SLASH) lock[k]=int(base_+p.timer-1-now_);
            }
            snap.p[k]=p; snap.d[k]=d; snap.lives[k]=p.lives; snap.inv[k]=p.inv;
        }
        dart::Game w(gi_,snap); w.record=true; w.events.reserve(40);
        for(I t=base_; t<=now_+H;++t) {
            int j=int(t-now_);
            if(t<=now_) if(const Self* s=own(t)) {w.p[me_]=s->p; w.d[me_]=s->d;}
            terrain(w); store(w);
            if(j==0) { current_=w; current_.events.clear(); current_.over=false; ready_=true; }
            for(int k=0;k<n_;++k) if(k!=me_ && j>=0) {
                auto& f=out_[k]; f.body[j]=body(w.p[k],w.d[k]);
                if(!j) { f.active=f.body[0].alive && gi_.team[k]!=gi_.team[me_]; f.confidence=f.active?conf[k]:0.;
                    f.committedSlash=(lock[k]>=0 && lock[k]<H && w.p[k].st==dart::S_SLASH)?lock[k]:-1;
                    if(w.p[k].st==dart::S_THROW) { f.throwAim=Pt{double(w.p[k].ax),double(w.p[k].ay)}.unit(); f.throwChance=known[k]?1.:mass[k]; }
                    else if(w.d[k].st==dart::D_OUT) f.throwAim=vv(w.d[k]).unit(); }
            }
            if(j==H) break;
            std::array<dart::Action,N> acts{}; std::array<double,N> q{};
            std::array<dart::Dart,N> pre{}; std::array<dart::Player,N> before{};
            for(int k=0;k<n_;++k) {
                pre[k]=w.d[k]; if(j<0 || k==me_) before[k]=w.p[k];
                if(k==me_) { acts[k]=j<0?replay(w):carry(me.p); continue; }
                Choice choice=policy(w,k,*w.live); acts[k]=choice.a; q[k]=choice.threat;
                if(j>=0) { auto& f=out_[k]; f.actions[j]=choice.a; if(!j) f.action=choice.a;
                    if(j<4 && choice.a.act==dart::A_THROW) f.throwChance=std::max(f.throwChance,q[k]*f.confidence/(1.+.15*j)); }
            }
            // The reference solo is a kinematic target, not a candidate route:
            // don't erase all future threats because its assumed coast got hit.
            if(w.p[me_].alive) w.p[me_].inv=std::max<I>(1,w.p[me_].inv);
            w.over=false; w.events.clear(); w.step(acts.data());
            std::array<bool,N> blocked{},called{}; std::array<Pt,N> landed{}; std::array<bool,N> grounded{};
            for(const auto& e:w.events) {
                if(e.type==dart::EV_BLOCK) blocked[e.b]=true;
                else if(e.type==dart::EV_CALL) called[e.a]=true;
                else if(e.type==dart::EV_DROP || e.type==dart::EV_CLASH) {
                    grounded[e.a]=true; landed[e.a]=e.type==dart::EV_DROP?Pt{double(e.b),double(e.c)}:Pt{double(e.c),double(e.d)};
                } else if(e.type==dart::EV_THROW || e.type==dart::EV_RECALL) {
                    known[e.a]=false; mass[e.a]=e.type==dart::EV_THROW?q[e.a]:.54;
                    if(j>=0 && e.type==dart::EV_THROW && out_[e.a].throwAim.norm()==0.) out_[e.a].throwAim=Pt{double(e.b),double(e.c)}.unit();
                } else if(j>=0 && e.type==dart::EV_RELEASE && out_[e.a].firstRelease<0) out_[e.a].firstRelease=j;
                else if(j>=0 && e.type==dart::EV_SWING && e.b) { auto& f=out_[e.a]; f.swing[j]=true; if(f.firstSlash<0) f.firstSlash=j; }
            }
            for(int k=0;k<n_;++k) {
                if(k==me_) continue;
                if(j>=0 && !blocked[k] && (dart::dart_flying(pre[k].st)||called[k])) {
                    auto d=pre[k]; if(called[k]) {d.st=dart::D_CALL; d.age=0;}
                    Pt end=grounded[k]?landed[k]:xy(w.d[k]);
                    if(!grounded[k] && (w.d[k].st==dart::D_HAND || w.d[k].st==dart::D_GONE)) end=rawEnd(gi_.cfg,d,xy(w.p[k]));
                    double weight=known[k]?(d.st==dart::D_OUT?1.:.90):(.20+.60*mass[k])*conf[k];
                    out_[k].flight[j]={xy(d),end,weight/(1.+(d.st==dart::D_OUT?.009:.033)*j),true,known[k],int(d.st)};
                }
                if(w.d[k].st==dart::D_HAND && w.p[k].st!=dart::S_THROW) known[k]=false;
                // Never confirm a speculative enemy death INSIDE the lag window.
                if(j<0 && before[k].alive && !w.p[k].alive) {w.p[k]=before[k]; if(w.d[k].st==dart::D_GONE) w.d[k]=pre[k];}
            }
            if(before[me_].alive && !w.p[me_].alive) {w.p[me_]=before[me_]; if(w.d[me_].st==dart::D_GONE) w.d[me_]=pre[me_];}
        }
    }
    void remember(const dart::Action& mine) { if(ready_) { auto& s=self_[size_t(now_%Ring)]; s.a=mine; s.command=true; } }
    const Forecast& enemy(int seat) const { static const Forecast empty{}; return seat>=0 && seat<n_ && seat!=me_?out_[seat]:empty; }
    // O(1) timing bound for a NEW throw this tick, without range/cone/wall
    // geometry. A pre-existing forecast slash may occur before new information.
    double blockChance(int seat,int hitStep) const {
        const auto& f=enemy(seat); if(!f.active || !gi_.cfg.block || hitStep<0 || hitStep>=H) return 0.;
        if(f.swing[hitStep]) return f.committedSlash==hitStep?.96*f.confidence:.58*f.confidence;
        int start=hitStep+1-int(gi_.cfg.slash_pre);
        return start>=delay_+1 && canSlash(f.body[start],gi_.cfg)?.64*f.confidence:0.;
    }
    // Shortlisted action query, NOT a command: j=0 is the decision/settlement
    // now->now+1. Candidate mx,my held for this rollout, no subsequent solo
    // attack. Two public-physics paths: delayed reactive parry vs. unchanged
    // opponent plan. Dodge variants, private team radio and counterfactual
    // re-planning of every other action are not explicitly enumerated.
    ShotResult testShot(const dart::Action& shot,int horizon=H) const {
        ShotResult s; if(!ready_ || horizon<=0 || shot.act!=dart::A_THROW || !shot.ok || !dart::action_in_range(shot,gi_.cfg) ||
            !current_.p[me_].alive || current_.p[me_].st!=dart::S_FREE || current_.d[me_].st!=dart::D_HAND) return s;
        s.legal=true; horizon=std::min(H,horizon); Branch r=trial(shot,horizon,true);
        Branch open=r.changed?trial(shot,horizon,false):r;
        s.firstHit=r.hit; s.firstBlock=r.block; s.blocker=r.blocker; s.firstClash=r.clash; s.hitMask=r.mask; s.openHitMask=open.mask;
        double belief=.64;
        if(r.blocker>=0) { const auto& f=out_[r.blocker];
            belief=f.committedSlash==r.block?.99:open.block==r.block && open.blocker==r.blocker?.80:.66;
            s.block=belief*f.confidence; }
        s.hit=sat(belief*r.value+(1.-belief)*open.value); return s;
    }
};
} // namespace exrl
#endif
