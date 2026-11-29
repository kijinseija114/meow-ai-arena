(() => {
  "use strict";
  const $ = id => document.getElementById(id);
  const kindName = {dd:"驱逐舰",ca:"巡洋舰",bb:"战列舰"};
  const ammoName = {HE:"高爆弹",AP:"穿甲弹",TORP:"鱼雷"};
  const reasons = {
    sunk:"击沉", time_hp:"限时耐久比", time_center:"限时距中心", time_draw_lots:"限时同分抽签",
    mutual_sink_center:"同时沉没，按距中心裁定", mutual_sink_draw_lots:"同时沉没，同分抽签", forfeit:"程序弃权",
  };
  const scene = new WarshipScene.SeaScene($("sea"));
  let replay=null, time=0, playing=false, last=0, animation=0, lastPanel="", reports=[], loadId=0;

  function stamp(tick) {
    const n=Math.floor(100*tick/(replay?.hz || 20));
    return String(Math.floor(n/6000)).padStart(2,"0")+":"+
      String(Math.floor(n/100)%60).padStart(2,"0")+"."+String(n%100).padStart(2,"0");
  }
  function seatName(i) { return i===0?"A":"B"; }
  function validReplay(r) {
    const finite=Number.isFinite, xy=o=>o && finite(o.x) && finite(o.y);
    const ship=s=>xy(s) && Object.hasOwn(kindName,s.kind) && (s.seat===0 || s.seat===1) &&
      [s.vx,s.vy,s.heading,s.hp,s.max_hp].every(finite) && s.max_hp>0;
    const pair=a=>Array.isArray(a) && a.length===2;
    return r && r.version===1 && finite(r.hz) && r.hz>0 && r.map && finite(r.map.size) && r.map.size>0 &&
      Array.isArray(r.map.islands) && r.map.islands.every(i=>xy(i) && finite(i.radius) && i.radius>0) &&
      pair(r.players) && r.players.every(n=>typeof n==="string") &&
      Array.isArray(r.frames) && r.frames.length>0 && r.result && [-1,0,1].includes(r.result.winner) &&
      r.frames.every((f,i)=>f && Number.isInteger(f.tick) && (i?f.tick>r.frames[i-1].tick:f.tick===0) &&
        finite(f.zone) && f.zone>=0 && f.zone<=r.map.size/2 && pair(f.ships) && f.ships.every((s,j)=>ship(s) && s.seat===j) &&
        pair(f.visible) && pair(f.last_seen) && pair(f.ghosts) && f.ghosts.every(s=>s===null || ship(s)) &&
        Array.isArray(f.projectiles) && f.projectiles.every(p=>xy(p) && [p.id,p.z,p.vx,p.vy,p.vz].every(finite) && Object.hasOwn(ammoName,p.ammo)) &&
        Array.isArray(f.events) && f.events.every(e=>e && typeof e.type==="string"));
  }
  function visibleEvent(event, frame, view) {
    if (view<0 || frame.visible[view]) return true;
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
    const observingEnemy=view>=0 && view!==seat;
    if (observingEnemy && !frame.visible[view]) return frame.ghosts[view];
    const ship=frame.ships[seat];
    if (observingEnemy && !next.visible[view]) return ship;
    return tween(ship,next.ships[seat],u,true);
  }
  function wakeTrail(seat,view) {
    const trail=[];
    // Sample the recorded path in game seconds, even when the viewer seeks backwards.
    // Stop at a hidden frame so a reappearing contact leaves no trail through fog.
    const end=time-replay.hz*8;
    const observingEnemy=view>=0 && view!==seat;
    let newer=findFrame(time);
    for (let t=time;t>=Math.max(0,end);t-=replay.hz*.65) {
      const index=findFrame(t), f=replay.frames[index], g=replay.frames[index+1] || f;
      if (observingEnemy) {
        let hidden=false;
        for (let j=index;j<=newer;j++) if (!replay.frames[j].visible[view]) { hidden=true; break; }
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
  function describe(e) {
    const owner=seatName(e.owner),target=seatName(e.target);
    switch (e.type) {
      case "fire": return owner+" 席发射"+(ammoName[e.ammo] || "弹药");
      case "hit": return target+" 席被"+(ammoName[e.ammo] || "弹药")+"命中 · −"+e.damage;
      case "sink": return target+" 席沉没";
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
    for (const s of replay.frames[0].ships) {
      const card=document.createElement("section"); card.className="seat"; card.dataset.seat=s.seat;
      // The template is static. Replay-provided names are assigned using textContent.
      card.innerHTML='<div class="seat-title"><canvas class="portrait" aria-hidden="true"></canvas><div class="identity"><small></small><strong></strong><span class="bot"></span></div></div><div class="seat-health"><span>耐久</span><span class="health"></span></div><div class="hp-track"><div class="hp"></div></div><p class="contact"></p>';
      card.querySelector("small").textContent=seatName(s.seat)+" 席 / "+s.kind.toUpperCase();
      card.querySelector("strong").textContent=kindName[s.kind];
      card.querySelector(".bot").textContent=replay.players[s.seat]; fleet.append(card);
      WarshipScene.portrait(card.querySelector("canvas"),s.kind,s.seat);
    }
  }
  function panel(f,view) {
    const signature=f.tick+"/"+view;
    if (lastPanel===signature) return;
    lastPanel=signature;
    for (let i=0;i<2;i++) {
      const card=$("fleet").children[i], hidden=view>=0 && i!==view && !f.visible[view];
      const s=hidden?f.ghosts[view]:f.ships[i];
      card.querySelector(".health").textContent=s?Number(s.hp.toFixed(2))+" / "+s.max_hp:"—";
      card.querySelector(".hp").style.width=(s?Math.max(0,Math.min(100,s.hp/s.max_hp*100)):0)+"%";
      card.querySelector(".contact").textContent=hidden?(s?"最后目击 "+stamp(f.last_seen[view]):"尚未发现"):
        (s.hp<=0?"已沉没":(view===i?"本舰":"实时")+" · "+(Math.hypot(s.vx,s.vy)/1000).toFixed(2)+" km/s");
    }
    const list=$("log"); list.replaceChildren();
    for (let i=reports.length-1;i>=0 && list.children.length<4;i--) {
      const {event,index}=reports[i], at=replay.frames[index];
      if (at.tick>f.tick || !visibleEvent(event,at,view)) continue;
      const li=document.createElement("li"), t=document.createElement("time"); t.textContent=stamp(at.tick);
      li.append(t,document.createTextNode(describe(event))); list.append(li);
    }
    if (!list.children.length) {
      const li=document.createElement("li"); li.textContent="等待首次交战"; list.append(li);
    }
    $("tick").textContent="T "+f.tick;
    const side=(replay.map.size-2*f.zone)/1000;
    $("safe-width").textContent="安全海域 "+side.toFixed(1)+" km";
    const final=f.tick===replay.frames.at(-1).tick;
    $("outcome").hidden=!final;
    if (final) {
      const {winner,reason}=replay.result;
      $("outcome").textContent=(winner<0?"平局":seatName(winner)+" 席获胜")+" · "+(reasons[reason] || reason);
    }
  }
  function render() {
    if (!replay) return;
    const index=findFrame(time), f=replay.frames[index], g=replay.frames[index+1] || f;
    const u=g===f?0:(time-f.tick)/(g.tick-f.tick), view=Number($("perspective").value);
    const contacts=[0,1].map(i=>seatContact(f,g,u,view,i));
    const trails=[0,1].map(i=>wakeTrail(i,view));
    const camera=Number($("camera").value);
    const focus=contacts[camera] || null;
    const zoom=focus?Number($("zoom").value):1;
    $("zoom").disabled=!focus;
    const note=$("camera-note");
    const unknown=camera>=0 && !focus;
    const ghost=focus && view>=0 && view!==camera && !f.visible[view];
    note.hidden=!unknown && !ghost;
    if (unknown) note.textContent="等待发现 "+seatName(camera)+" 席 · 显示全图";
    if (ghost) note.textContent="镜头停在 "+seatName(camera)+" 席最后目击位置";
    const future=new Map(g.projectiles.map(p=>[p.id,p]));
    const shots=f.projectiles.map(p=>future.has(p.id)?tween(p,future.get(p.id),u):p);
    const effects=[];
    for (let i=index; i>=0; i--) {
      const at=replay.frames[i],age=(time-at.tick)/(.6*replay.hz);
      if (age>=1) break;
      for (const event of at.events) if (visibleEvent(event,at,view)) effects.push({event,age});
    }
    scene.render(replay,f,contacts,shots,view,effects,trails,time/replay.hz,focus,zoom); panel(f,view);
    $("timeline").value=Math.floor(time); $("timeline").setAttribute("aria-valuetext",stamp(time));
    $("now").textContent=stamp(time);
    $("prev").disabled=index===0 && time===0;
    $("next").disabled=index===replay.frames.length-1;
    const range=view>=0 && Number.isFinite(replay.detection?.[view])?replay.detection[view]:0;
    $("scene-label").textContent=$("perspective").selectedOptions[0].textContent+
      (range?" · 探测 "+Number((range/1000).toFixed(2))+" km":"");
  }
  function load(r, camera=-1) {
    if (!validReplay(r)) throw new Error("文件格式不匹配。请选择 match.py 生成的 Warship JSON 回放。");
    setPlay(false); replay=r; time=0; lastPanel=""; scene.key="";
    reports=[]; const storm=[-Infinity,-Infinity];
    r.frames.forEach((f,index)=>{
      const seen=new Set();
      for (const event of f.events) {
        if (!describe(event)) continue;
        if (event.type==="storm") {
          if (f.tick-storm[event.target]<r.hz*3) continue;
          storm[event.target]=f.tick;
        }
        const key=[event.type,event.owner,event.target,event.ammo].join("/");
        if (!seen.has(key)) { reports.push({event,index}); seen.add(key); }
      }
    });
    const duration=r.frames.at(-1).tick;
    $("timeline").max=duration; $("end").textContent=stamp(duration);
    $("map-title").textContent=r.map.title+" · "+r.map.size/1000+" × "+r.map.size/1000+" km · "+r.hz+" Hz";
    $("feedback").hidden=true; $("perspective").value="-1"; $("camera").value=String(camera);
    $("zoom").value="2.4"; makeFleet(); controls();
    render(); setPlay(false);
  }
  function message(s) { $("feedback").textContent=s; $("feedback").hidden=false; }
  async function openFile(file) {
    if (!file) return;
    const request=++loadId;
    try {
      const data=JSON.parse(await file.text());
      if (request===loadId) load(data);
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
  function example() {
    loadId++;
    if (!window.WARSHIP_SAMPLE) { message("请打开 match.py 生成的 JSON 回放。"); return; }
    const sample=window.WARSHIP_SAMPLE;
    try { load(sample,sample.rules_version===2?0:-1); } catch (e) { message(e.message); }
  }
  $("demo").onclick=example; $("open").onclick=()=>$("file").click();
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
  new ResizeObserver(()=>{
    if (!replay) return;
    for (const s of replay.frames[0].ships) WarshipScene.portrait($("fleet").children[s.seat].querySelector("canvas"),s.kind,s.seat);
    render();
  }).observe($("sea"));
  document.addEventListener("visibilitychange",()=>{ if (document.hidden) setPlay(false); });
  controls(); example();
})();
