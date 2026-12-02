// This is part of Bot (the fork of team Astra); coordinates are millimetres.
// Forecasts originate in the normal delayed wire observation, not referee state.
exrl::OpponentModel shadow;
astra_exrl_motion::Tracker motion;
// The mean of a forked trajectory can lie in the lake. Never replace the
// legal native branches there; preserve their spread for collisions and dodges.
void correctVisibleModel(int k,Person& e) {
    if(!motion.predict(k,0).valid) return;
    for(int j=0;j<=12;++j) {
        auto p=motion.predict(k,j); if(!p.valid) continue;
        Vec mu{p.x,p.y}; if(!walkable(mu,now+j,land(now+j))) continue;
        for(int m:{0,8}) {
            Body& b=e.model[m].b[j]; const double a=m==0?.91:.52;
            Vec xy=b.point()*(1.-a)+mu*a;
            if(walkable(xy,now+j,land(now+j))) { b.x=ir(xy.x); b.y=ir(xy.y); }
        }
    }
    for(int m=0;m<MODES;++m) e.model[m].w=e.model[m].w*.70+(m==0?.22:m==8?.08:0.);
}
bool outnumbered=false;
struct Release { Shot shot{}; double credit=0; };

// Candidate-independent: search a few substantially different leads/endpoints in
// the opponent's public-policy shadow. Keep the stock multi-modal aim as a prior:
// an 18-tick extrapolation is not ground truth, especially after a predicted kill.
Release assessReleases(Vec origin,Vec movement,Shot prior) const {
    Release best; best.shot.quality=-1e8;
    if(prior.target<0) { best.shot=prior; return best; }
    struct Lead { Vec aim; int seat; double geom; };
    std::array<Lead,1+2*MAXP> leads{}; int used=0;
    auto add=[&](Vec aim,int k,double geom) {
        if(aim.sq()<.8) return;
        for(int i=0;i<used;++i) if(leads[i].aim.dot(aim)>.9982) return;
        leads[used++]={aim,k,geom};
    };
    add(prior.dir,prior.target,prior.quality);
    for(int k=0;k<n;++k) {
        if(!people[k].active || !people[k].enemy || people[k].dist>c->range+900) continue;
        const auto& f=shadow.enemy(k); if(!f.active) continue;
        double error=1e10; Vec aim{};
        for(int j=int(c->throw_pre)+1;j<=exrl::H;++j) {
            if(!f.body[j].alive || flight[j-1]>=c->range) break;
            Vec dp=Vec{f.body[j].x,f.body[j].y}-origin;
            double e=std::abs(dp.len()-.5*(flight[j]+flight[j-1]));
            if(e<error) { aim=dp.unit(); error=e; }
        }
        if(aim.sq()<.8) continue;
        Vec to=origin+aim*double(c->range); i64 x,y; double limit=double(c->range);
        if(seg_wall(land(now).map,ir(origin.x),ir(origin.y),ir(to.x),ir(to.y),x,y)) limit=(vec(x,y)-origin).len();
        double g=testAim(k,origin,aim,limit)*people[k].confidence;
        add(aim,k,g);
    }
    for(int i=0;i<used;++i) {
        const auto& p=leads[i]; Action a;
        a.mx=ir(movement.x*1000); a.my=ir(movement.y*1000);
        a.act=A_THROW; a.ax=ir(p.aim.x*1000); a.ay=ir(p.aim.y*1000);
        auto s=shadow.testShot(a); if(!s.legal) continue;
        int victims=0; for(int k=0;k<n;++k) victims+=bool(s.hitMask&(1LL<<k));
        bool stopped=s.firstClash>=0 && (s.firstHit<0 || s.firstClash<s.firstHit);
        double value=p.geom*.77+.45*s.hit+.13*std::max(0,victims-1);
        if(stopped) value-=.27;
        if(s.block>0) value-=s.block*(s.firstHit<0?.72:.26);
        // Missing a forecast is not proof of a miss. It IS weak evidence against a
        // long, low-accuracy shot which leaves us empty for both attack and defence.
        if(!s.openHitMask && !s.hitMask) value-=.14*sat((people[p.seat].dist-3100.)/2400.);
        if(EXRL_HOLD) {
            // A free armed clone normally has time to parry beyond the blind
            // window. A second row can still block if the first clone is empty.
            double cover=0.;
            for(int k=0;k<n;++k) {
                const auto& f=shadow.enemy(k); if(!f.active || !people[k].enemy) continue;
                for(int j=int(c->delay+c->slash_pre);j<13 && flight[j]<c->range;++j) {
                    Vec point=origin+p.aim*flight[j]; const Body& b=prediction(k,j);
                    double gap=(point-b.point()).len();
                    if(gap>=c->slash_reach+450 || people[k].ready>j-1 || b.st!=S_FREE) continue;
                    cover=std::max(cover,f.confidence*sat((c->slash_reach+450.-gap)/760.));
                }
            }
            const bool early=s.firstHit>=0 && s.firstHit<c->delay+c->slash_pre;
            const bool danger=s.firstBlock>=0 && (s.firstHit<0 || s.firstBlock<=s.firstHit);
            value-=early?.02*cover:.52*cover;
            if(danger && !s.hitMask) value-=.30;
            if(stopped && !s.hitMask) value-=.24;
        }
        if(value>best.shot.quality) {
            best.shot={p.aim,value,p.seat}; best.credit=s.hit;
        }
    }
    if(best.shot.target<0) best.shot=prior;
    return best;
}

// Ranking cost of giving up the blade: discount the target only to the extent
// the tested shot is likely to remove it. A second attacker's readiness, line of
// sight and a safe path during the empty interval all affect that opportunity cost.
double costOfRelease(const Path& p,int target,double credit,bool intercept) const {
    const Vec exit=p.p[HORIZON]; double total=0,peak=0;
    for(int k=0;k<n;++k) {
        const auto& f=shadow.enemy(k); if(!f.active || !people[k].enemy) continue;
        const auto& b=f.body[std::min(HORIZON,9)]; Vec at{b.x,b.y};
        const double gap=(at-exit).len();
        if(gap>9600 || !b.alive) continue;
        double exposure=sat((8900.-gap)/4500.);
        double ready=b.hand?1.:sat((12.-people[k].ready)/12.)*.55;
        double w=exposure*(.24+.76*ready)*f.confidence;
        if(k==target && !intercept) w*=1.-.82*credit;
        if(w>.1 && wall(at,exit,now+8)) w*=.2;
        total+=w; peak=std::max(peak,w);
    }
    double escapeRoom=land(now+HORIZON).sample(land(now+HORIZON).room,exit);
    double base=(1.9*peak+4.5*(total-peak))*(1.+.47*sat((1320.-escapeRoom)/1000.)) + (intercept?4.8:0.);
    if(EXRL_HOLD) {
        // Outnumbered plays do not trade one blade for one blade. Discount
        // opportunity cost as the fight becomes a duel, not by raw seat count.
        base+=enemies>1 ? 9.+4.5*peak+2.5*std::min(2.,total-peak) : 2.;
        if(intercept) base+=enemies>1?15.:4.;
        else if(target>=0 && !people[target].hand && credit>.4 && people[target].dist<4100) base-=3.5;
        if(EXRL_HOLD==2 && enemies>1) base+=40.; // mechanism control: near-permanent hold
    }
    return base;
}
// A thrown weapon can carry a fight across the lava but the solo has no
// team whose melee and parries will cover the time spent retrieving it.
double releaseCredit=0;

// Additional evidence for the same movement/defence candidates as the stock
// planner. Never penalize the same known ray twice: the base evaluator already
// traces observed missiles and their homing branches.
double shadowExposure(const Route& r,const Path& path) const {
    double total=0.;
    for(int k=0;k<n;++k) {
        const auto& f=shadow.enemy(k); if(!f.active || !people[k].enemy) continue;
        double worst=0.;
        for(int j=0;j<HORIZON;++j) {
            const auto& s=f.flight[j]; if(!s.on || s.known) continue;
            Vec a{s.a.x,s.a.y}, b{s.b.x,s.b.y};
            double ds=segmentSq(a-path.p[j],b-path.p[j+1]);
            if(ds>1240.*1240.) continue;
            double danger=s.weight*sat((1240.-std::sqrt(ds))/600.)/(1.+.065*j);
            if(r.action==A_MELEE && obs->my_dart().st==D_HAND && j+1==c->slash_pre) {
                const Vec ray=a-path.p[j+1]; double d=ray.len();
                if(d<=c->slash_reach && ray.dot(r.aim)>=.94*d) danger*=.12;
            }
            worst=std::max(worst,danger);
        }
        total+=worst;
    }
    return 24.*total;
}

// Put the recall in the first bucket alongside stay/walk rather than at the end
// of a time-capped search. In a duel this is also a weapon on the way home.
// Choose a firing lane instead of charging five defended arms head-on. A
// position behind one clone (from the perspective of the other four) both
// reduces the number of independent releases and induces team crossfire.
#ifndef EXRL_SITE
#define EXRL_SITE 1
#endif
int laneStamp=-100, lanePhase=-2;
Vec lane{};
void soloLane() {
    if(!outnumbered || EXRL_SITE==0) return;
    Vec center=vec(gi->M().width()/2,gi->M().height()/2);
    if(EXRL_SITE==2 && now<150) {goal=center; goalWeight=16.; return;}
    if(now>=482 && (here-center).len()>2900) {goal=center;goalWeight=12.+14.*sat((now-506.)/62.);return;}
    const Terrain& z=land(now);
    if(lanePhase!=phase(now) || now>=laneStamp+9) {
        laneStamp=now; lanePhase=phase(now); lane=goal;
        bool hand=obs->my_dart().st==D_HAND; double high=-1e9;
        std::array<Vec,MAXP> sites{};std::array<double,MAXP> ready{};
        for(int k=0;k<n;++k) if(people[k].active && people[k].enemy) {
            sites[k]=prediction(k,4).point();ready[k]=sat((9.-people[k].ready)/8.);
        }
        for(int j=0;j<int(z.stand.size());++j) {
            if(!z.stand[j]) continue;
            Vec q=z.nodePos(j); double walk=(here-q).len()/1000.;
            if(walk>9.5 || pit(q,now+30+int(4*walk))) continue;
            double near=1e5,danger=0,second=0,cap=0,attack=-6.,shields=0.;
            for(int k=0;k<n;++k) if(people[k].active && people[k].enemy) {
                Vec e=sites[k]; double d=(q-e).len()/1000.; near=std::min(near,d);
                if(d>12.) continue;
                Vec axis=(q-e).unit(); double covered=0.;
                for(int a=0;a<n;++a) if(a!=k && people[a].active && people[a].enemy) {
                    Vec r=sites[a]-e; double along=r.dot(axis)/1000.;
                    if(along<.25 || along>d-.25) continue;
                    covered=std::max(covered,sat((1450.-std::abs(r.dot(axis.left())))/800.));
                }
                bool clear=!wall(e,q,now); double load=ready[k];
                double threat=sat((8.-d)/3.6)*(.30+.70*load)*(clear?1.:.15)*(1.-.87*covered);
                threat+=sat((3.0-d)/1.55)*(.65+load*.5);
                danger+=threat; if(threat>cap) {second=cap;cap=threat;} else second=std::max(second,threat);
                shields+=covered*sat((8.7-d)/3.)*(clear?1.:.25);
                double ideal=load>.55?3.6:2.6;
                double viable=4.-1.05*std::abs(ideal-d)+1.4*(1.-load);
                attack=std::max(attack,clear?viable:viable-3.4);
            }
            double v=(hand?1.55:.55)*attack-2.*cap-3.5*(danger-cap)-1.7*second+2.1*shields;
            if(hand) v-=1.0*std::max(0.,near-5.0); else v-=3.*std::max(0.,4.8-near);
            if(!hand && (obs->my_dart().st==D_GROUND || obs->my_dart().st==D_RISE)) {
                double gap=(pos(obs->my_dart())-q).len()/1000.;
                v+=3.7*sat((3.5-gap)/2.85); if(wall(q,pos(obs->my_dart()),now)) v-=1.5;
            }
            double room=z.room[j]/1000., from=(q-center).len()/1000.;
            v+=std::min(1.45,room)*.83-walk*.40;
            if(EXRL_SITE==3 && now<360) {
                v+=2.0*sat((from-4.)/2.);
                if(near<4. && danger>1.) v-=2.8*(4.-near);
            } else v-=from*(now<300?.51:1.16);
            if(now>380) v-=from*.86;
            if(!hand && near>7.5) v-=.92*std::max(0.,near-8.);
            if(v>high) {high=v;lane=q;}
        }
    }
    goal=lane; goalWeight=EXRL_SITE==2?7.3:8.;
}
void markSolo(const GameInfo& game) {
    int allies=0,foes=0;
    for(int k=0;k<game.n;++k) if(game.team[k]==game.team[game.seat]) ++allies; else ++foes;
    outnumbered=game.cfg.mode==M_ELIM && allies==1 && foes>=1;
    if(outnumbered) shadow.init(game);
}
