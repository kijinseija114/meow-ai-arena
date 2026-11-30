(() => {
  "use strict";
  const $ = id => document.getElementById(id);
  const kindName = {dd:"驱逐舰",cl:"轻巡洋舰",ca:"巡洋舰",bc:"战列巡洋舰",bb:"战列舰",cve:"护航航母",cv:"航空母舰"};
  const airName = {fighter:"战斗机",bomber:"轰炸机",torpedo:"鱼雷机"};
  const airState = {move:"巡航",attack:"进场",dive:"俯冲",return:"返航",hold:"待命",pilot:"手动驾驶"};
  function wingStateLabel(g) {
    if (g.state==="dive") {
      const name=g.kind==="torpedo"?"投雷俯冲 · 防空伤害 ×2":"俯冲轰炸";
      if (!Number.isFinite(g.dive_remaining)) return name;
      const seconds=Math.ceil(10*g.dive_remaining/replay.hz)/10;
      return name+" · 余 "+seconds.toFixed(1)+" 秒";
    }
    return airState[g.state] || g.state;
  }
  const airKey = g => "air-"+g.owner+"-"+g.id;
  const ammoName = {HE:"高爆弹",AP:"穿甲弹",TORP:"鱼雷"};
  const reasons = {
    sunk:"击沉", time_hp:"限时耐久比", time_center:"限时距中心", time_draw_lots:"限时同分抽签",
    mutual_sink_center:"同时沉没，按距中心裁定", mutual_sink_draw_lots:"同时沉没，同分抽签", forfeit:"程序弃权",
    capture:"据点积分达到 1000", domination:"同时占领全部三个据点", elimination:"死斗结算", time:"限时结算", all_sunk:"全舰沉没",
    all_forfeit:"全体程序弃权",team_forfeit:"整队弃权",
    stalemate:"连续 300 秒无据点得分",
  };
  const palette=WarshipScene.colors;
  const teamOf=seat=>replay.teams?.[seat] ?? seat;
  const friendly=(view,seat)=>view>=0 && teamOf(view)===teamOf(seat);
  const seatList=()=>replay.kinds.map((_,i)=>i);
  const captain=i=>replay.players.length===replay.kinds.length?replay.players[i]:replay.players[teamOf(i)];
  const teamName=t=>t===0?"青队":"橙队";
  const pointName=id=>String.fromCharCode(65+id);
  const scene = new WarshipScene.SeaScene($("sea"));
  let replay=null, time=0, playing=false, last=0, animation=0, lastPanel="", reports=[], loadId=0;

  function stamp(tick) {
    const n=Math.floor(100*tick/(replay?.hz || 20));
    return String(Math.floor(n/6000)).padStart(2,"0")+":"+
      String(Math.floor(n/100)%60).padStart(2,"0")+"."+String(n%100).padStart(2,"0");
  }
  function seatName(i) {
    if (!Number.isInteger(i) || i<0) return "环境";
    if (replay?.mode==="team") {
      const index=replay.teams.slice(0,i).filter(t=>t===teamOf(i)).length+1;
      return (teamOf(i)===0?"青":"橙")+index;
    }
    return replay?.mode==="ffa"?"P"+(i+1):String.fromCharCode(65+i);
  }
  function validReplay(r) {
    if (!r || !Array.isArray(r.kinds) || r.kinds.length<2 || !r.kinds.every(k=>Object.hasOwn(kindName,k))) return false;
    const n=r.kinds.length, v4=r.rules_version>=4;
    const seats=a=>Array.isArray(a) && a.length===n;
    const seat=s=>Number.isInteger(s) && s>=0 && s<n;
    const finite=Number.isFinite, xy=o=>o && finite(o.x) && finite(o.y);
    const ship=s=>xy(s) && Object.hasOwn(kindName,s.kind) && seat(s.seat) &&
      [s.vx,s.vy,s.heading,s.hp,s.max_hp].every(finite) && s.max_hp>0;
    const group=g=>xy(g) && seat(g.owner) && Number.isInteger(g.id) && Object.hasOwn(airName,g.kind) &&
      [g.z,g.vx,g.vy,g.heading,g.hp].every(finite) && Number.isInteger(g.count) && g.count>=0 && g.count<=6;
    const validEvent=e=>e && typeof e.type==="string" && (e.type!=="boundary" ||
      xy(e) && seat(e.owner) && ["west","east","south","north"].includes(e.side)) && (e.type!=="collision" ||
      xy(e) && seat(e.owner) && seat(e.target) && e.owner!==e.target &&
      finite(e.closing_speed) && e.closing_speed>=0 && finite(e.damage) && e.damage>=0) && (e.type!=="plane_down" ||
      xy(e) && finite(e.z) && seat(e.owner) && Number.isInteger(e.id) && Object.hasOwn(airName,e.kind) &&
      Number.isInteger(e.count) && e.count>0 && e.count<=6);
    const designsOK=r.rules_version<5 || !r.rules_version || (seats(r.designs) && r.designs.every((q,i)=>
      q && typeof q.name==="string" && q.hull===r.kinds[i] && finite(q.mass) && Number.isInteger(q.price)) &&
      Number.isInteger(r.budget) && Array.isArray(r.spend) && r.spend.every(Number.isInteger));
    return designsOK && r.version===1 && finite(r.hz) && r.hz>0 && r.map && finite(r.map.size) && r.map.size>0 &&
      Array.isArray(r.map.islands) && r.map.islands.every(i=>xy(i) && finite(i.radius) && i.radius>0) &&
      (r.map.scenery===undefined || Array.isArray(r.map.scenery) && r.map.scenery.every(i=>xy(i) &&
        finite(i.radius) && i.radius>0 && ["coast","harbor","island"].includes(i.kind))) &&
      Array.isArray(r.players) && (r.players.length===n || r.mode==="team" && r.players.length===2) &&
      r.players.every(name=>typeof name==="string") &&
      (v4?["team","ffa"].includes(r.mode) && seats(r.teams) && r.teams.every(t=>Number.isInteger(t) && t>=0):n===2) &&
      Array.isArray(r.frames) && r.frames.length>0 && r.result && (r.result.winner===-1 || seat(r.result.winner)) &&
      r.frames.every((f,i)=>f && Number.isInteger(f.tick) && (i?f.tick>r.frames[i-1].tick:f.tick===0) &&
        finite(f.zone) && f.zone>=0 && f.zone<=r.map.size/2 && seats(f.ships) && f.ships.every((s,j)=>ship(s) && s.seat===j) &&
        seats(f.visible) && seats(f.last_seen) && seats(f.ghosts) &&
        (v4?f.visible.every(seats) && f.last_seen.every(seats) && f.ghosts.every(row=>seats(row) && row.every(s=>s===null || ship(s))) &&
           seats(f.plane_visibility) && f.plane_visibility.every(Array.isArray) && Array.isArray(f.scores) &&
           seats(f.kills) && seats(f.alive) && Array.isArray(f.points):
           f.ghosts.every(s=>s===null || ship(s))) &&
        (f.aircraft===undefined || Array.isArray(f.aircraft) && f.aircraft.every(group)) &&
        (f.hangars===undefined || seats(f.hangars) && f.hangars.every(bays=>Array.isArray(bays) &&
          bays.every(b=>b && Object.hasOwn(airName,b.kind) && Number.isInteger(b.count)))) &&
        Array.isArray(f.projectiles) && f.projectiles.every(p=>xy(p) && [p.id,p.z,p.vx,p.vy,p.vz].every(finite) && Object.hasOwn(ammoName,p.ammo)) &&
        Array.isArray(f.events) && f.events.every(validEvent));
  }
  function contactField(frame,field,view,seat) {
    return replay.rules_version>=4?frame[field][view][seat]:frame[field][view];
  }
  function seen(frame,view,seat) {
    return view<0 || friendly(view,seat) || contactField(frame,"visible",view,seat);
  }
  function wingSeen(frame,view,owner,id) {
    return view<0 || friendly(view,owner) || !frame.plane_visibility ||
      frame.plane_visibility[view].some(g=>g.owner===owner && g.id===id);
  }
  function visibleEvent(event, frame, view) {
    if (view<0) return true;
    if (event.type==="boundary") return seen(frame,view,event.owner);
    if (replay.rules_version>=4) {
      // Destroyed groups leave the post-damage roster. Test the impact against
      // the same sensors as the referee, including on their final tick.
      const airSight=replay.air_sight;
      const observedWing=(owner,id,x,y)=>wingSeen(frame,view,owner,id) ||
        !airSight && frame.events.some(e=>(e.type==="aa_tracer" || e.type==="aa_flak") &&
          friendly(view,e.owner) && e.target===owner && e.target_group===id) ||
        frame.ships.some(s=>friendly(view,s.seat) && s.hp>0 && Math.hypot(x-s.x,y-s.y)<=(airSight?.from_ship ?? 15000)) ||
        frame.aircraft.some(g=>friendly(view,g.owner) && Math.hypot(x-g.x,y-g.y)<=(airSight?.from_plane ?? 8000));
      if (event.type==="score" || event.type==="capture" || event.type==="sink") return true;
      if (event.type==="collision") return seen(frame,view,event.target);
      if (airSight && (event.type==="launch" || event.type==="land"))
        return seen(frame,view,event.owner) && observedWing(event.owner,event.id,event.x,event.y);
      if (event.type==="aa_tracer" || event.type==="aa_flak") {
        const source=event.group>=0?wingSeen(frame,view,event.owner,event.group):seen(frame,view,event.owner);
        return source && observedWing(event.target,event.target_group,event.target_x,event.target_y);
      }
      if (["aa","plane_down","dive"].includes(event.type)) return observedWing(event.owner,event.id,event.x,event.y);
      if (event.type==="fire" && event.group!==undefined) return wingSeen(frame,view,event.owner,event.group);
      return [event.owner,event.target].every(i=>i===undefined || i<0 || seen(frame,view,i));
    }
    if (frame.visible[view]) return true;
    // In-flight groups and their releases are public. Deck operations and damage
    // to a hidden surface ship still obey the observer's surface contact.
    if (["aa","plane_down","dive"].includes(event.type) || event.type==="fire" && event.group!==undefined) return true;
    // An observer can always read the state of its own ship and all ammunition.
    return (event.target===undefined || event.target===view) && (event.owner===undefined || event.owner===view);
  }
  function findFrame(t) {
    let low=0,high=replay.frames.length-1;
    while (low<high) {
      const mid=Math.ceil((low+high)/2);
      if (replay.frames[mid].tick<=t) low=mid; else high=mid-1;
    }
    return low;
  }
  function tween(a,b,u,heading=false) {
    const s={...a};
    for (const key of heading?["x","y"]:["x","y","z"]) s[key]=a[key]+(b[key]-a[key])*u;
    if (heading) s.heading=a.heading+(((b.heading-a.heading+540)%360)-180)*u;
    return s;
  }
  function seatContact(frame,next,u,view,seat) {
    if (frame.alive && !frame.alive[seat] && !seen(frame,view,seat)) return null;
    if (!seen(frame,view,seat)) return contactField(frame,"ghosts",view,seat);
    const ship=frame.ships[seat];
    if (!seen(next,view,seat)) return ship;
    return tween(ship,next.ships[seat],u,true);
  }
  function wakeTrail(seat,view) {
    const trail=[];
    // Sample the recorded path in game seconds, even when the viewer seeks backwards.
    // Stop at a hidden frame so a reappearing contact leaves no trail through fog.
    const end=time-replay.hz*8;
    const observingEnemy=view>=0 && !friendly(view,seat);
    let newer=findFrame(time);
    for (let t=time;t>=Math.max(0,end);t-=replay.hz*.65) {
      const index=findFrame(t), f=replay.frames[index], g=replay.frames[index+1] || f;
      if (observingEnemy) {
        let hidden=false;
        for (let j=index;j<=newer;j++) if (!seen(replay.frames[j],view,seat)) { hidden=true; break; }
        if (hidden) break;
      }
      const u=f===g?0:(t-f.tick)/(g.tick-f.tick);
      const s=seatContact(f,g,u,view,seat);
      if (!s || s.hp<=0) break;
      const tail=trail.at(-1);
      if (tail && Math.hypot(s.x-tail.x,s.y-tail.y)<15) break;
      trail.push(s);
      newer=index;
    }
    return trail;
  }
  function describe(e,frame,view=-1) {
    const owner=seatName(e.owner),target=seatName(e.target);
    const group=owner+" 席"+(airName[e.kind] || "机组");
    switch (e.type) {
      case "boundary": return owner+" 席触及"+({west:"西",east:"东",south:"南",north:"北"}[e.side])+"侧边界";
      case "launch": return group+"起飞";
      case "land": return group+"着舰";
      case "dive": {
        const action=e.kind==="torpedo"?"开始投雷俯冲":"开始俯冲轰炸";
        return group+action+(Number.isFinite(e.duration)?" · "+Number((e.duration/replay.hz).toFixed(1))+" 秒":"");
      }
      case "aa": return group+"受防空伤害";
      case "plane_down": return group+(e.reason==="carrier_sunk"?"自爆 ":"损失 ")+e.count+" 架";
      case "fire": return e.group!==undefined?owner+" 席机组投下"+(e.ammo==="TORP"?"鱼雷":"炸弹"):
        owner+" 席发射"+(ammoName[e.ammo] || "弹药");
      case "hit": return target+" 席被"+(ammoName[e.ammo] || "弹药")+"命中 · −"+e.damage;
      case "splash": return e.reason==="unarmed"?"空投鱼雷提前触舰 · 伤害 0":"";
      case "collision": {
        const sourceVisible=seen(frame,view,e.owner);
        const impact=sourceVisible?"与"+owner+"席相撞 · 接近速度 "+Math.round(e.closing_speed)+" m/s":"发生碰撞";
        return target+"席"+impact+" · 撞伤 "+Number(e.damage.toFixed(2))+" HP（标称）";
      }
      case "sink":
        if (e.cause==="collision") {
          if (!seen(frame,view,e.target)) return target+" 席沉没";
          return e.owner>=0 && seen(frame,view,e.owner)?owner+" 席碰撞击沉 "+target:target+" 席因碰撞沉没";
        }
        return e.owner>=0?owner+" 击沉 "+target:target+" 席沉没";
      case "score": return teamName(e.team)+" · "+pointName(e.point)+" 点 +"+e.points;
      case "capture": return teamName(e.team)+"夺取 "+pointName(e.point)+" 点";
      case "storm": return target+" 席在安全海域外受损";
      default:return "";
    }
  }
  function setPlay(state) {
    playing=state; last=0; cancelAnimationFrame(animation);
    $("play").textContent=state?"暂停":(replay && time>=replay.frames.at(-1).tick?"重播":"播放");
    if (playing) animation=requestAnimationFrame(loop);
  }
  function controls() {
    for (const id of ["play","prev","next","speed","timeline","perspective","camera","zoom"]) $(id).disabled=!replay;
  }
  function makeFleet() {
    const fleet=$("fleet"); fleet.replaceChildren();
    fleet.classList.toggle("compact",replay.kinds.length>2);
    $("roster-title").textContent=replay.mode==="ffa"?"死斗排名":"参赛舰船";
    $("camera").replaceChildren(new Option("全图","-1"));
    $("perspective").replaceChildren(new Option("全域观战","-1"));
    for (const seat of seatList()) {
      $("camera").add(new Option("跟随 "+seatName(seat),String(seat)));
      $("perspective").add(new Option(seatName(seat)+" 席视野",String(seat)));
    }
    for (const s of replay.frames[0].ships) {
      const card=document.createElement("section"); card.className="seat"; card.dataset.seat=s.seat;
      card.style.setProperty("--flag",palette[teamOf(s.seat)%palette.length]);
      // The template is static. Replay-provided names are assigned using textContent.
      card.innerHTML='<div class="seat-title"><canvas class="portrait" aria-hidden="true"></canvas><div class="identity"><small></small><strong></strong><span class="bot"></span></div></div><div class="seat-health"><span>耐久</span><span class="health"></span></div><div class="hp-track"><div class="hp"></div></div><p class="contact"></p>';
      card.querySelector("small").textContent=seatName(s.seat)+" 席 / "+s.kind.toUpperCase();
      const design=replay.designs?.[s.seat];
      card.querySelector("strong").textContent=design?design.name:kindName[s.kind];
      card.querySelector(".bot").textContent=captain(s.seat); fleet.append(card);
      if (design) {
        const cost=document.createElement("p"); cost.className="contact";
        cost.textContent=design.price.toLocaleString("zh-CN")+" 金币 · 排水量 "+Number(design.mass.toFixed(1));
        card.append(cost);
      }
      const info=document.createElement("p"); info.className="air-status"; info.hidden=true; card.append(info);
      WarshipScene.portrait(card.querySelector("canvas"),s.kind,teamOf(s.seat));
    }
  }
  function scorePanel(frame) {
    const box=$("objectives"); box.hidden=!replay.mode;
    if (!replay.mode) return;
    if (replay.mode==="team") {
      const spans=[0,1].map(t=>{
        const element=document.createElement("strong"); element.style.color=palette[t];
        element.textContent=teamName(t)+" "+frame.scores[t]; return element;
      });
      for (const p of frame.points) {
        const el=document.createElement("span");
        let status=p.owner<0?"中立":teamName(p.owner)+"持有";
        if (p.capture_required) {
          if (p.capturing_team>=0) {
            const seconds=Math.floor(p.capture_ticks*10/replay.hz)/10;
            status+=" · "+teamName(p.capturing_team)+"夺点 "+seconds+"/"+(p.capture_required/replay.hz)+" 秒";
          }
          if (p.contested) status+=" · 争夺中";
          if (p.score_blocked) status+=" · 停止得分";
        } else if (p.contested) status="争夺中";
        el.textContent=pointName(p.id)+" 点 · "+status; spans.push(el);
      }
      box.replaceChildren(...spans);
    } else {
      box.textContent="死斗 · "+frame.alive.filter(Boolean).length+" / "+frame.ships.length+" 艘存活";
    }
  }
  function panel(f,view) {
    const signature=f.tick+"/"+view;
    if (lastPanel===signature) return;
    lastPanel=signature;
    scorePanel(f);
    const final=f.tick===replay.frames.at(-1).tick;
    const ranking=seatList().sort((a,b)=>final && replay.result.ranks?
      replay.result.ranks[a]-replay.result.ranks[b]:(f.scores?.[b] || 0)-(f.scores?.[a] || 0));
    for (const i of seatList()) {
      const card=$("fleet").children[i], hidden=!seen(f,view,i);
      const gone=f.alive && !f.alive[i];
      const s=hidden?(gone?null:contactField(f,"ghosts",view,i)):f.ships[i];
      card.querySelector(".health").textContent=gone?"0 / "+f.ships[i].max_hp:s?Number(s.hp.toFixed(2))+" / "+s.max_hp:"—";
      card.querySelector(".hp").style.width=(s?Math.max(0,Math.min(100,s.hp/s.max_hp*100)):0)+"%";
      const contact=hidden?(s?"最后目击 "+stamp(contactField(f,"last_seen",view,i)):"尚未发现"):
        (s.hp<=0?"已沉没":(view===i?"本舰":"实时")+" · "+(Math.hypot(s.vx,s.vy)/1000).toFixed(2)+" km/s");
      card.querySelector(".contact").textContent=f.alive && !f.alive[i]?"已出局":contact;
      if (replay.mode==="ffa") {
        const rank=final && replay.result.ranks?replay.result.ranks[i]:ranking.findIndex(j=>f.scores[j]===f.scores[i])+1;
        card.style.order=String(rank);
        card.querySelector("small").textContent="#"+rank+" · "+seatName(i)+" · "+f.scores[i]+" 分 · "+f.kills[i]+" 击沉"+
          (final && replay.result.survival_points?" · 存活 +"+replay.result.survival_points[i]:"");
      }
      const info=[];
      const bays=f.hangars?.[i];
      if (bays?.length && (view<0 || view===i)) {
        const cd=(f.launch_cd?.[i] || 0)/replay.hz;
        info.push("机库 "+bays.filter(b=>b.state==="ready").length+"/"+bays.length+" 组待命"+
          (cd>0?" · 冷却 "+cd.toFixed(1)+" s":""));
        const queue=bays.filter(b=>b.deck_position>=0).sort((a,b)=>a.deck_position-b.deck_position);
        if (queue.length) info.push("甲板队列 "+queue.map(b=>"#"+b.id+(b.deck_order==="land"?" 降落":" 起飞")).join(" → "));
      }
      for (const group of f.aircraft || []) if (group.owner===i && wingSeen(f,view,i,group.id)) {
        info.push(airName[group.kind]+" ×"+group.count+" · "+wingStateLabel(group)+" · "+Number(group.hp.toFixed(1))+" HP");
      }
      const air=card.querySelector(".air-status"); air.hidden=!info.length; air.textContent=info.join("\n");
    }
    const list=$("log"); list.replaceChildren();
    let start=0, end=reports.length;
    while (start<end) {
      const mid=Math.floor((start+end)/2);
      if (replay.frames[reports[mid].index].tick<=f.tick) start=mid+1; else end=mid;
    }
    for (let i=start-1;i>=0 && list.children.length<4;i--) {
      const {event,index}=reports[i], at=replay.frames[index];
      if (at.tick>f.tick || !visibleEvent(event,at,view)) continue;
      const li=document.createElement("li"), t=document.createElement("time"); t.textContent=stamp(at.tick);
      li.append(t,document.createTextNode(describe(event,at,view))); list.append(li);
    }
    if (!list.children.length) {
      const li=document.createElement("li"); li.textContent="等待首次交战"; list.append(li);
    }
    $("tick").textContent="T "+f.tick;
    const side=(replay.map.size-2*f.zone)/1000;
    $("safe-width").textContent=(replay.mode==="team"?"占点海域 ":"安全海域 ")+side.toFixed(1)+" km";
    $("outcome").hidden=!final;
    if (final) {
      const {winner,reason}=replay.result;
      const win=winner<0?"平局":(replay.mode==="team"?teamName(winner):seatName(winner))+"获胜";
      const explanation=reason==="elimination" && replay.mode==="team"?"敌方舰队全灭":reasons[reason] || reason;
      $("outcome").textContent=win+" · "+explanation;
    }
  }
  function render() {
    if (!replay) return;
    const index=findFrame(time), f=replay.frames[index], g=replay.frames[index+1] || f;
    const u=g===f?0:(time-f.tick)/(g.tick-f.tick), view=Number($("perspective").value);
    const seats=seatList(), contacts=seats.map(i=>seatContact(f,g,u,view,i));
    const trails=seats.map(i=>contacts[i]?.hp>0?wakeTrail(i,view):[]);
    const nextGroups=new Map((g.aircraft || []).filter(a=>wingSeen(g,view,a.owner,a.id)).map(a=>[airKey(a),a]));
    const aircraft=(f.aircraft || []).filter(a=>wingSeen(f,view,a.owner,a.id)).map(a=>{
      const next=nextGroups.get(airKey(a));
      if (!next) return a;
      const pose=tween(a,next,u,true);
      if (a.state==="dive" && Number.isFinite(a.dive_remaining))
        pose.dive_remaining=Math.max(0,a.dive_remaining-(time-f.tick));
      if (a.state==="dive" && next.state!=="dive") pose.heading=a.heading;
      return {...pose,z:a.z+(next.z-a.z)*u,
        vx:a.vx+(next.vx-a.vx)*u,vy:a.vy+(next.vy-a.vy)*u,
        turnRate:(((next.heading-a.heading+540)%360)-180)*replay.hz/(g.tick-f.tick || 1)};
    });
    const picker=$("camera");
    const selected=picker.value;
    const groups=new Set(aircraft.map(airKey));
    for (const option of Array.from(picker.options).slice(seats.length+1)) {
      if (option.value!==selected && !groups.has(option.value)) option.remove();
    }
    for (const a of aircraft) {
      const key=airKey(a), label=seatName(a.owner)+" "+airName[a.kind]+" #"+a.id;
      const option=Array.from(picker.options).find(o=>o.value===key);
      if (!option) picker.add(new Option(label,key));
      else if (option.text!==label) option.text=label;
    }
    const camera=Number(selected), wingCam=selected.startsWith("air-");
    const future=new Map(g.projectiles.map(p=>[p.id,p]));
    const shots=f.projectiles.map(p=>future.has(p.id)?tween(p,future.get(p.id),u):p);
    const effects=[];
    for (let i=index; i>=0; i--) {
      const at=replay.frames[i], seconds=(time-at.tick)/replay.hz;
      if (seconds>=1.4) break;
      for (const event of at.events) {
        const age=seconds/(["plane_down","aa_flak"].includes(event.type)?1.4:.6);
        if (age>=1 || !visibleEvent(event,at,view)) continue;
        const loss=event.type==="plane_down";
        const same=a=>a.owner===event.owner && a.id===event.id;
        const remaining=loss?at.aircraft?.find(same):null;
        const previous=replay.frames[i-1];
        const lastGroup=loss?(remaining || (previous && wingSeen(previous,view,event.owner,event.id)?previous.aircraft?.find(same):null)):null;
        const surviving=remaining?.count ?? Math.max(0,(lastGroup?.count || 0)-(event.count || 0));
        effects.push({event,age,elapsed:time-at.tick,heading:lastGroup?.heading || 0,remaining:surviving,
                      lossPose:lastGroup && {...lastGroup,seconds:at.tick/replay.hz}});
      }
    }
    const wing=wingCam?aircraft.find(a=>airKey(a)===selected):null;
    const wreck=wingCam && !wing?effects.find(fx=>fx.event.type==="plane_down" && !fx.remaining && airKey(fx.event)===selected):null;
    if (wingCam && !wing && !wreck && replay.rules_version>=4 && view>=0) {
      picker.selectedOptions[0].text="未观测到所选机组";
    }
    const focus=wingCam?(wing || wreck?.event):contacts[camera];
    const zoom=focus?Number($("zoom").value):1;
    $("zoom").disabled=!focus;
    const note=$("camera-note");
    const unknown=(camera>=0 || wingCam) && !focus;
    const ghost=focus && !wingCam && !seen(f,view,camera);
    note.hidden=!unknown && !ghost && !wingCam;
    if (unknown) note.textContent=wingCam?"未观测到所选机组 · 显示全图":
      f.alive && !f.alive[camera]?seatName(camera)+" 席已出局 · 显示全图":"等待发现 "+seatName(camera)+" 席 · 显示全图";
    else if (ghost) note.textContent="镜头停在 "+seatName(camera)+" 席最后目击位置";
    else if (wreck) note.textContent=airName[focus.kind]+"编队坠海";
    else if (wing) note.textContent=airName[wing.kind]+" ×"+wing.count+" · "+wingStateLabel(wing)+" · "+Math.round(wing.z)+" m";
    scene.render(replay,f,contacts,shots,view,effects,trails,time/replay.hz,focus,zoom,aircraft,
      seats.map(i=>!seen(f,view,i)),seats.map(seatName)); panel(f,view);
    $("timeline").value=Math.floor(time); $("timeline").setAttribute("aria-valuetext",stamp(time));
    $("now").textContent=stamp(time);
    $("prev").disabled=index===0 && time===0;
    $("next").disabled=index===replay.frames.length-1;
    const range=view>=0 && Number.isFinite(replay.detection?.[view])?replay.detection[view]:0;
    const trackedEnemy=focus?.seat!==undefined && !friendly(view,focus.seat);
    const sightLabel=trackedEnemy?"对"+seatName(focus.seat)+"席的水面探测范围":"对在场敌舰的最大水面探测范围";
    $("scene-label").textContent=$("perspective").selectedOptions[0].textContent+
      (view>=0 && replay.air_sight?" · "+sightLabel:
       replay.mode==="team" && view>=0?" · 共享侦察":range?" · 探测 "+Number((range/1000).toFixed(2))+" km":"");
    $("origin-key").hidden=!replay.mode;
    $("origin-key").textContent=view<0?"弹芯随阵营着色":"弹芯 · 青友 / 橙敌";
  }
  function load(r, camera=-1, view=null) {
    if (!validReplay(r)) throw new Error("文件格式不匹配。请选择 match.py 生成的 Warship JSON 回放。");
    setPlay(false); replay=r; time=0; lastPanel=""; scene.key="";
    reports=[]; const storm=replay.kinds.map(()=>-Infinity), edgeTicks=new Map();
    r.frames.forEach((f,index)=>{
      const seen=new Set();
      for (const event of f.events) {
        if (!describe(event,f)) continue;
        if (event.type==="boundary") {
          const edge=event.owner+"/"+event.side, lastTouch=edgeTicks.get(edge);
          edgeTicks.set(edge,f.tick);
          if (lastTouch!==undefined && f.tick-lastTouch<r.hz*.65) continue;
        }
        if (event.type==="storm") {
          if (f.tick-storm[event.target]<r.hz*3) continue;
          storm[event.target]=f.tick;
        }
        const key=[event.type,event.owner,event.target,event.ammo,event.id,event.group,event.point].join("/");
        if (!seen.has(key)) { reports.push({event,index}); seen.add(key); }
      }
    });
    const duration=r.frames.at(-1).tick;
    $("timeline").max=duration; $("end").textContent=stamp(duration);
    const mode=r.mode==="team"?"5v5 占点 · ":r.mode==="ffa"?"多人死斗 · ":"";
    $("map-title").textContent=mode+r.map.title+" · "+r.map.size/1000+" × "+r.map.size/1000+" km · "+r.hz+" Hz";
    if (r.rules_version>=5) {
      const budgetValue=typeof r.budget_decimal==="string" && /^\d{1,19}$/.test(r.budget_decimal)
        ?BigInt(r.budget_decimal):r.budget;
      const budget=budgetValue.toLocaleString("zh-CN")+" 金币";
      $("map-title").textContent+=r.mode==="team"
        ?" · 每队预算 "+budget+" · 双方实花 "+r.spend.map(n=>n.toLocaleString("zh-CN")).join(" / ")
        :" · 每舰预算 "+budget;
    }
    $("feedback").hidden=true; makeFleet(); controls();
    const defaultView=r.air_sight?0:-1;
    $("perspective").value=String(Number.isInteger(view) && view>=-1 && view<r.kinds.length?view:defaultView);
    $("camera").value=String(camera); $("zoom").value="2.4";
    render(); setPlay(false);
  }
  function message(s) { $("feedback").textContent=s; $("feedback").hidden=false; }
  async function openFile(file) {
    if (!file) return;
    const request=++loadId;
    try {
      const data=JSON.parse(await file.text());
      if (request===loadId) { load(data); selectHistory(""); }
    } catch (err) {
      if (request===loadId) message(err instanceof SyntaxError?"无法解析 JSON。请检查回放文件是否完整。":err.message);
    }
  }
  function loop(ts) {
    if (!playing) return;
    if (last) time=Math.min(replay.frames.at(-1).tick,time+(ts-last)*.001*replay.hz*Number($("speed").value));
    last=ts; render();
    if (time>=replay.frames.at(-1).tick) setPlay(false); else animation=requestAnimationFrame(loop);
  }
  function play() {
    if (!replay) return;
    if (!playing && time>=replay.frames.at(-1).tick) time=0;
    setPlay(!playing);
  }
  function step(dir) {
    if (!replay) return;
    const current=findFrame(time), index=dir>0?current+1:time>replay.frames[current].tick?current:current-1;
    time=replay.frames[Math.max(0,Math.min(index,replay.frames.length-1))].tick; setPlay(false); render();
  }
  async function example(name="fleet", start=0, view=null) {
    const request=++loadId;
    if (!window.WARSHIP_EXAMPLES) { message("请打开 match.py 生成的 JSON 回放。"); return; }
    try {
      const sample=await window.WARSHIP_EXAMPLES(name);
      if (request!==loadId) return;
      load(sample,sample.rules_version>=2 && !sample.mode?0:-1,view);
      if (start>0) {
        time=Math.min(start,sample.frames.at(-1).tick);
        render();
      }
    } catch (e) { if (request===loadId) message(e.message); }
  }
  function selectHistory(id) {
    $("history").value=id;
    const download=$("download-battle");
    download.hidden=!id;
    if (id) {
      download.href="/api/battles/"+encodeURIComponent(id)+"/replay";
      download.download="warship-"+id+".json";
    }
    if (location.protocol!=="file:") {
      const url=new URL(location.href);
      if (id) { url.searchParams.set("match",id); url.hash=""; }
      else url.searchParams.delete("match");
      history.replaceState(null,"",url);
    }
  }
  async function openBattle(id) {
    const request=++loadId;
    setPlay(false); message("正在载入对局回放…");
    try {
      const response=await fetch("/api/battles/"+encodeURIComponent(id)+"/replay");
      if (!response.ok) throw new Error("回放尚未生成，或已不在本机。");
      const data=await response.json();
      if (request===loadId) { load(data); selectHistory(id); }
    } catch(err) { if (request===loadId) message(err.message); }
  }
  async function listHistory() {
    if (location.protocol==="file:") return;
    try {
      const response=await fetch("/api/battles");
      if (!response.ok) return;
      const {battles}=await response.json();
      const select=$("history"), maps={strait:"双礁海峡",atoll:"环礁水道",narrows:"斜门群岛",fjord:"雪岬峡湾",skerries:"碎屿群岛",coral:"珊瑚浅滩",sound:"巨门海峡"};
      for (const b of battles.filter(b=>b.status==="complete" && b.replay_url)) {
        const date=new Date(b.created_at);
        const stamp=isNaN(date)?"":date.toLocaleString("zh-CN",{month:"numeric",day:"numeric",hour:"2-digit",minute:"2-digit"})+" · ";
        select.add(new Option(stamp+(maps[b.map] || b.map)+" · "+(b.mode==="team"?"5v5 占点":"死斗")+" · "+b.seed,b.id));
      }
      $("history-row").hidden=select.options.length<=1;
      select.value=new URLSearchParams(location.search).get("match") || "";
    } catch { /* Static and offline viewers still support imported replays and examples. */ }
  }
  $("history").onchange=()=>{ if ($("history").value) openBattle($("history").value); };
  $("demo").onclick=()=>{ selectHistory(""); example(); };
  $("domination-demo").onclick=()=>{ selectHistory(""); example("domination"); };
  $("open").onclick=()=>$("file").click();
  const theater=document.querySelector(".theater"), expand=$("expand");
  function showExpanded(expanded) {
    theater.classList.toggle("expanded",expanded);
    document.body.classList.toggle("map-expanded",expanded);
    expand.textContent=expanded?"退出全屏":"全屏海图";
    expand.setAttribute("aria-pressed",String(expanded));
  }
  expand.onclick=async()=>{
    if (document.fullscreenElement===theater) { await document.exitFullscreen(); return; }
    if (theater.classList.contains("expanded")) { showExpanded(false); return; }
    // A local replay may run in a frame or browser without native fullscreen.
    try { await theater.requestFullscreen(); }
    catch { showExpanded(true); }
  };
  document.addEventListener("fullscreenchange",()=>showExpanded(document.fullscreenElement===theater));
  document.addEventListener("keydown",e=>{
    if (e.key==="Escape" && !document.fullscreenElement && theater.classList.contains("expanded")) showExpanded(false);
  });
  $("file").onchange=e=>{ openFile(e.target.files[0]); e.target.value=""; };
  $("timeline").oninput=e=>{ time=Number(e.target.value); setPlay(false); render(); };
  for (const id of ["perspective","camera","zoom"]) $(id).onchange=render;
  $("play").onclick=play;
  $("prev").onclick=()=>step(-1); $("next").onclick=()=>step(1);
  document.addEventListener("dragover",e=>e.preventDefault());
  document.addEventListener("drop",e=>{ e.preventDefault(); openFile(e.dataTransfer.files[0]); });
  document.addEventListener("keydown",e=>{
    if (e.target.closest("input,select") || e.altKey || e.ctrlKey || e.metaKey) return;
    if (e.code==="Space" && e.target.closest("button")) return;
    if (e.code==="Space" || e.code==="ArrowLeft" || e.code==="ArrowRight") {
      e.preventDefault(); if (e.code==="Space") play(); else step(e.code==="ArrowLeft"?-1:1);
    }
  });
  const resize=new ResizeObserver(()=>{
    if (!replay) return;
    const inset=theater.classList.contains("expanded")?theater.querySelector(".transport").offsetHeight+10:0;
    scene.controlsInset=inset;
    theater.style.setProperty("--transport-inset",inset+"px");
    for (const s of replay.frames[0].ships) WarshipScene.portrait($("fleet").children[s.seat].querySelector("canvas"),s.kind,teamOf(s.seat));
    render();
  });
  resize.observe($("sea"));
  resize.observe(theater.querySelector(".transport"));
  document.addEventListener("visibilitychange",()=>{ if (document.hidden) setPlay(false); });
  function openLinkedExample() {
    const initial=new URLSearchParams(location.hash.slice(1));
    example(initial.has("domination")?"domination":"fleet",Number(initial.get("tick")),
      initial.has("view")?Number(initial.get("view")):null);
  }
  window.addEventListener("hashchange",openLinkedExample);
  controls(); listHistory();
  const linked=new URLSearchParams(location.search).get("match");
  if (linked && location.protocol!=="file:") openBattle(linked); else openLinkedExample();
})();
