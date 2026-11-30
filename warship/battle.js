(() => {
  "use strict";
  const $ = id => document.getElementById(id);
  const el = (tag, className, text) => {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text !== undefined) node.textContent = text;
    return node;
  };
  const format = value => value.toLocaleString("zh-CN");
  const names = {dd:"驱逐舰", cl:"轻巡洋舰", ca:"重巡洋舰", bc:"战列巡洋舰", bb:"战列舰", cve:"护航航母", cv:"航母"};
  const reasons = {capture:"据点积分达标",domination:"占领全部据点",elimination:"淘汰结束",time:"达到时限",
    all_sunk:"全舰沉没",all_forfeit:"全体弃权",team_forfeit:"整队弃权",stalemate:"持续僵局"};
  const draftKey = "warship.battle.draft.v1";
  const lastKey = "warship.battle.last";
  const scene = new WarshipScene.SeaScene($("chart"));
  let options, catalog, blueprints, maps, config, spawnIndex, timer, busy = false;

  async function api(path, payload) {
    const response = await fetch("/api/"+path, payload === undefined ? {cache:"no-store"} : {
      method:"POST", headers:{"Content-Type":"application/json"}, body:JSON.stringify(payload)
    });
    const data = await response.json();
    if (!response.ok) {
      const error = new Error(data.error || "裁判请求失败");
      error.status = response.status;
      throw error;
    }
    return data;
  }
  function stored(key) { try { return sessionStorage.getItem(key); } catch { return null; } }
  function remember(key,value) { try { sessionStorage.setItem(key,value); } catch { /* Storage may be unavailable. */ } }
  function save() { remember(draftKey,JSON.stringify(config)); }
  function loadBlueprints() {
    const available = new Map();
    for (const kind of Object.keys(names)) {
      available.set(kind,{label:kind.toUpperCase()+" · "+names[kind],design:catalog.presets[kind],price:catalog.preset_prices[kind]});
    }
    try {
      for (const entry of WarshipLibrary.list()) {
        if (Object.hasOwn(names,entry.design?.hull) && Number.isSafeInteger(entry.price)) {
          available.set("library/"+entry.id,{label:entry.name,design:entry.design,price:entry.price});
        }
      }
    } catch {
      if (!blueprints) blueprints=available;
      return "无法读取本地蓝图库，仍可使用预设舰船。";
    }
    blueprints=available;
    return "";
  }
  const seat = kind => ({blueprint:kind,bot:"strong",spawn:null});
  function restore() {
    const standard = ["dd","cl","ca","bb","cve"];
    const result = {mode:"team",map:maps.has("fjord")?"fjord":options.maps[0].name,seed:"",
      budgets:{...options.budgets},team:[...standard,...standard].map(seat),ffa:["dd","cl","ca","bb"].map(seat)};
    let draft;
    try { draft = JSON.parse(stored(draftKey)); } catch { return result; }
    if (!draft) return result;
    if (draft.mode==="ffa") result.mode="ffa";
    if (maps.has(draft.map)) result.map=draft.map;
    if (typeof draft.seed==="string") result.seed=draft.seed;
    for (const mode of ["team","ffa"]) {
      const saved=draft[mode];
      if (Array.isArray(saved) && (mode==="team"?saved.length===10:saved.length>=2 && saved.length<=16)) {
        result[mode]=saved.map((s,i)=>({
          blueprint:blueprints.has(s?.blueprint)?s.blueprint:standard[i%standard.length],
          bot:options.bots.includes(s?.bot)?s.bot:"strong",
          spawn:mode==="team" && s?.spawn && ["x","y","heading"].every(k=>Number.isSafeInteger(s.spawn[k]))?s.spawn:null
        }));
      }
      const budget=draft.budgets?.[mode];
      if ((typeof budget==="string" || typeof budget==="number") && Number.isSafeInteger(Number(budget))) result.budgets[mode]=budget;
    }
    return result;
  }
  function caption(index) {
    return config.mode==="team" ? (index<5?"青":"橙")+(index%5+1) : "P"+(index+1);
  }
  function showMap() {
    if (!config) return;
    const chart=maps.get(config.map), board=chart[config.mode];
    $("map-name").textContent=chart.title;
    $("map-meta").textContent=board.size/1000+" × "+board.size/1000+" km · "+board.islands.length+" 处岛礁";
    const points=board.points.map(p=>({...p,owner:-1}));
    scene.render({rules_version:6,map:board},{zone:0,points},[],[],-1,[],[],0,null,1,[],[],[]);
    const ctx=$("chart").getContext("2d");
    const roster=config[config.mode];
    roster.forEach((s,i)=>{
      let pos=s.spawn;
      if (config.mode==="ffa") {
        const angle=i/roster.length*2*Math.PI, mid=board.size/2;
        pos={x:mid+50000*Math.cos(angle),y:mid+50000*Math.sin(angle)};
      }
      if (!pos) return;
      const [x,y]=scene.point(pos.x,pos.y);
      ctx.beginPath(); ctx.arc(x,y,5,0,2*Math.PI);
      ctx.fillStyle=config.mode==="ffa"?"#30596c":i<5?"#147789":"#a74731"; ctx.fill();
      ctx.strokeStyle="#fffaf0"; ctx.lineWidth=1.5; ctx.stroke();
    });
  }
  function labeledSelect(label,description) {
    const wrapper=el("label");
    const input=el("select");
    input.setAttribute("aria-label",description);
    wrapper.append(el("span","",label),input);
    return [wrapper,input];
  }
  function renderSeat(s,i) {
    const row=el("div","seat-row"), id=caption(i);
    const avatar=el("div","seat-avatar");
    const canvas=el("canvas");
    canvas.setAttribute("aria-hidden","true");
    avatar.append(canvas,el("span","",id));
    const [blueLabel,blue]=labeledSelect("舰船蓝图",id+" 席舰船蓝图");
    const presets=el("optgroup"),library=el("optgroup");
    presets.label="预设舰船"; library.label="我的蓝图库";
    for (const [key,item] of blueprints) {
      (key.startsWith("library/")?library:presets).append(new Option(item.label+" · "+format(item.price),key));
    }
    blue.append(presets);
    if (library.children.length) blue.append(library);
    blue.value=s.blueprint;
    const [botLabel,bot]=labeledSelect("控制器",id+" 席控制器");
    for (const item of options.controllers) bot.add(new Option(item.label,item.id));
    bot.value=s.bot;
    const draw=()=>WarshipScene.portrait(canvas,blueprints.get(s.blueprint).design.hull,
      config.mode==="team" && i>=5?1:0);
    requestAnimationFrame(()=>{if (canvas.isConnected) draw();});
    blue.onchange=()=>{s.blueprint=blue.value;draw();updateCosts();save();};
    bot.onchange=()=>{s.bot=bot.value;save();};
    row.append(avatar,blueLabel,botLabel);
    if (config.mode==="team") {
      const button=el("button","seat-deploy",s.spawn?"已部署":"部署");
      button.type="button"; button.setAttribute("aria-label",id+" 席出生位置");
      button.onclick=()=>openSpawn(i);
      row.append(button);
    } else row.classList.add("no-spawn");
    return row;
  }
  function renderFleets() {
    const fleets=$("fleets");
    fleets.replaceChildren();
    const team=config.mode==="team", roster=config[config.mode];
    for (let side=0;side<(team?2:1);side++) {
      const panel=el("section","fleet-panel"+(team?(side?" orange":""):" ffa"));
      const head=el("div","fleet-head"), cost=el("div","fleet-cost");
      cost.id="cost-"+side; cost.setAttribute("aria-live","polite");
      head.append(el("h2","",team?(side?"橙方舰队":"青方舰队"):"参赛舰船"),cost);
      const list=el("div","seat-list");
      for (let i=team?side*5:0;i<(team?(side+1)*5:roster.length);i++) list.append(renderSeat(roster[i],i));
      panel.append(head,list); fleets.append(panel);
    }
    updateCosts();
  }
  function updateCosts() {
    const team=config.mode==="team", budget=$("budget").valueAsNumber;
    const values=config[config.mode].map(s=>blueprints.get(s.blueprint).price);
    const totals=team?[0,5].map(offset=>values.slice(offset,offset+5).reduce((a,b)=>a+b,0)):[Math.max(...values)];
    totals.forEach((price,i)=>{
      const cost=$("cost-"+i);
      cost.replaceChildren(document.createTextNode(team?"合计 ":"最高单舰 "),el("strong","",format(price)),
        document.createTextNode(" / "+(Number.isFinite(budget)?format(budget):"—")));
      cost.classList.toggle("over",price>budget);
    });
    const over=totals.some(n=>n>budget);
    $("budget").setCustomValidity(over?(team?"舰队造价超过预算":"有舰船造价超过单舰预算"):"");
  }
  function syncMode() {
    const team=config.mode==="team";
    document.querySelector('input[name="mode"][value="'+config.mode+'"]').checked=true;
    $("count-ctrl").hidden=team;
    $("count").value=String(config.ffa.length);
    $("budget-label").textContent=team?"每队预算":"单舰预算";
    $("budget").value=config.budgets[config.mode];
    $("mode-rule").textContent=team?"五舰组队，夺取三个据点。全歼、全控或先到 1,000 分获胜。":"2–16 艘舰环形出生。击沉敌舰得 2 分，存活名次另计分。";
    renderFleets(); showMap(); save();
  }
  function openSpawn(i) {
    spawnIndex=i;
    const side=Math.floor(i/5), box=maps.get(config.map).team.deployment[side];
    const current=config.team[i].spawn;
    $("spawn-title").textContent=caption(i)+" 席出生位置";
    $("spawn-region").textContent="部署范围 X "+format(box.x0)+"–"+format(box.x1)+" m，Y "+format(box.y0)+"–"+format(box.y1)+" m";
    for (const axis of ["x","y"]) {
      const input=$("spawn-"+axis);
      input.min=box[axis+"0"]; input.max=box[axis+"1"];
      input.value=current?.[axis] ?? "";
    }
    $("spawn-heading").value=current?.heading ?? (side?225:45);
    $("spawn-dialog").showModal();
  }
  function setSpawn(value) {
    config.team[spawnIndex].spawn=value;
    const button=document.querySelectorAll(".seat-deploy")[spawnIndex];
    button.textContent=value?"已部署":"部署";
    $("spawn-dialog").close();showMap();save();
  }
  function note(title,message,error=false) {
    $("match-status").hidden=false;
    $("match-state").classList.toggle("battle-error",error);
    $("match-state").textContent=title; $("match-detail").textContent=message;
    $("replay-link").hidden=true;
  }
  function locked(value) {
    busy=value; $("settings").disabled=value;
  }
  function track(record) {
    clearTimeout(timer);
    remember(lastKey,record.id);
    const live=record.status==="queued" || record.status==="running";
    locked(live);
    const map=maps.get(record.map)?.title || record.map;
    const mode=record.mode==="team"?"五舰占点":"自由死斗";
    const short=map+" · "+mode+" · 种子 "+record.seed;
    if (live) {
      const seconds=Math.floor(record.tick/20);
      const score=record.mode==="team" && record.scores?" · 积分 "+record.scores.join(" ∶ "):"";
      const alive=Number.isInteger(record.alive)?" · 存活 "+record.alive+" 艘":"";
      note(record.status==="queued"?"裁判准备中":"战斗进行中",short+" · 已推演 "+seconds+" 秒"+score+alive);
      timer=setTimeout(()=>poll(record.id),850);
    } else if (record.status==="complete") {
      const result=record.result, side=result.winner;
      const winner=side<0?"平局":record.mode==="team"?(side?"橙方获胜":"青方获胜"):"P"+(side+1)+" 获胜";
      let summary=short+" · "+(reasons[result.reason] || result.reason);
      if (record.mode==="team" && result.scores) summary+=" · "+result.scores.join(" ∶ ");
      if (record.replay_error) summary+=" · "+record.replay_error;
      note("战斗结束 · "+winner,summary);
      if (record.replay_url) {
        $("replay-link").href="viewer.html?match="+encodeURIComponent(record.id);
        $("replay-link").hidden=false;
      }
    } else note("战斗未完成",record.error || short,true);
  }
  async function poll(id) {
    try { track(await api("battles/"+encodeURIComponent(id))); }
    catch(err) {
      if (err.status===404) {
        locked(false); remember(lastKey,""); note("找不到这场战斗","可以重新开始一场对局。",true); return;
      }
      note("正在重新连接裁判",err.message,true);
      timer=setTimeout(()=>poll(id),2000);
    }
  }
  async function restoreBattle() {
    const {battles}=await api("battles");
    const match=battles.find(b=>b.status==="running" || b.status==="queued") || battles.find(b=>b.id===stored(lastKey));
    if (match) track(match);
  }
  $("battle-form").onsubmit=async event=>{
    event.preventDefault();
    if (busy) return;
    const budget=$("budget").valueAsNumber, seed=$("seed").value.trim()?$("seed").valueAsNumber:null;
    if (!Number.isSafeInteger(budget) || (seed!==null && !Number.isSafeInteger(seed))) {
      note("请检查对局设置","预算和种子须为可精确表示的整数。",true); return;
    }
    const seats=config[config.mode].map(s=>({bot:s.bot,design:blueprints.get(s.blueprint).design,
      ...(config.mode==="team" && s.spawn?{spawn:s.spawn}:{})}));
    locked(true); note("正在创建对局","裁判正在校验舰队和部署。");
    try { track(await api("battles",{mode:config.mode,map:config.map,budget,seed,seats})); }
    catch(err) {
      locked(false); note("无法开始战斗",err.message,true);
      if (err.status===409) { try {await restoreBattle();} catch { /* Keep original error. */ } }
    }
    $("match-status").scrollIntoView({block:"nearest"});
  };
  async function init() {
    try {
      [options,catalog]=await Promise.all([api("battle-options"),api("catalog?rules=6")]);
      maps=new Map(options.maps.map(m=>[m.name,m]));
      const libraryWarning=loadBlueprints();
      config=restore();
      for (const chart of maps.values()) $("chart-select").add(new Option(chart.title,chart.name));
      $("chart-select").value=config.map;
      $("seed").value=config.seed;
      for (let n=2;n<=16;n++) $("count").add(new Option(String(n),String(n)));
      syncMode();
      $("chart-select").onchange=()=>{config.map=$("chart-select").value;showMap();save();};
      for (const radio of document.querySelectorAll('[name="mode"]')) {
        radio.onchange=()=>{config.mode=radio.value;syncMode();};
      }
      $("count").onchange=()=>{
        const n=Number($("count").value);
        while (config.ffa.length<n) config.ffa.push(seat("dd"));
        config.ffa.length=n;renderFleets();showMap();save();
      };
      $("budget").oninput=()=>{config.budgets[config.mode]=$("budget").value;updateCosts();save();};
      $("seed").oninput=()=>{config.seed=$("seed").value;save();};
      $("spawn-auto").onclick=()=>setSpawn(null);
      $("spawn-cancel").onclick=()=>$("spawn-dialog").close();
      $("spawn-form").onsubmit=e=>{
        e.preventDefault();setSpawn({x:$("spawn-x").valueAsNumber,y:$("spawn-y").valueAsNumber,
          heading:$("spawn-heading").valueAsNumber});
      };
      new ResizeObserver(showMap).observe($("chart"));
      const reloadLibrary=()=>{
        const warning=loadBlueprints();
        $("load-message").textContent=warning;
        $("load-message").hidden=!warning;
        for (const s of [...config.team,...config.ffa]) {
          if (!blueprints.has(s.blueprint)) s.blueprint="dd";
        }
        renderFleets();save();
      };
      window.addEventListener("storage",e=>{if (e.key==="warship.blueprints.v1" || e.key===null) reloadLibrary();});
      window.addEventListener("pageshow",e=>{if (e.persisted) {reloadLibrary(); restoreBattle().catch(()=>{});} });
      const warnings=[libraryWarning];
      try { await restoreBattle(); }
      catch { warnings.push("暂时无法读取对局历史，可继续配置舰队。"); }
      locked(busy);
      $("load-message").textContent=warnings.filter(Boolean).join(" ");
      $("load-message").hidden=!$("load-message").textContent;
    } catch(err) {
      $("load-message").textContent=location.protocol==="file:"?"请运行 python shipyard.py serve，并打开终端中的本地地址。":"无法载入战斗设置 · "+err.message;
    }
  }
  init();
})();
