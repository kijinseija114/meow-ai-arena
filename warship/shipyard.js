(() => {
  "use strict";
  const $ = id => document.getElementById(id);
  const hulls = {dd:"驱逐舰",cl:"轻巡洋舰",ca:"巡洋舰",bc:"战列巡洋舰",bb:"战列舰",cve:"护航航母",cv:"航母"};
  const edition = new URLSearchParams(location.search).get("rules")==="5"?5:6;
  const api = path => "/api/"+path+"?rules="+edition;
  const systems = {power:"动力",integration:"动力集成度",radar:"雷达",control:"操控系统",compartments:"隔舱",armor:"护甲"};
  const moduleNames = {light1:"轻型单联炮塔",light2:"轻型双联炮塔",medium2:"中型双联炮塔",medium3:"中型三联炮塔",
    heavy2:"重型双联炮塔",heavy3:"重型三联炮塔",torpedo3:"三联鱼雷",torpedo5:"五联鱼雷",
    hangar_fighter:"战斗机机库",hangar_bomber:"轰炸机机库",hangar_torpedo:"鱼雷机机库"};
  const parts = {frame:"底盘",weapons:"武器与机库",power:"动力系统",radar:"雷达",control:"操控系统",compartments:"隔舱",armor:"护甲"};
  const format = (value, digits=2) => value.toLocaleString("zh-CN", {maximumFractionDigits:digits});
  let catalog, modules = [], approved = null, request = 0;
  let selectedDesign = null;
  function showLibrary() {
    const items = WarshipLibrary.list(edition);
    const select = $("saved-design");
    select.replaceChildren(new Option("选择已保存蓝图", ""));
    for (const item of items) select.add(new Option(item.name+" · "+format(item.price),item.id));
    select.value = selectedDesign || "";
    $("saved-row").hidden = !items.length;
  }
  function detachDesign() { selectedDesign=null; $("saved-design").value=""; }

  function message(text, error=false) {
    $("status").textContent = text;
    $("status").classList.toggle("error", error);
  }
  function cell(row, value) { const td = row.insertCell(); td.textContent = value; return td; }
  function numberInput(key, limits, label) {
    const input=document.createElement("input");
    input.type="number"; input.required=true; input.id=key;
    for (const prop of ["min","max","step"]) if (limits[prop] !== undefined) input[prop]=limits[prop];
    input.setAttribute("aria-label",label);
    return input;
  }
  function initControls() {
    for (const [kind, label] of Object.entries(hulls)) {
      if (catalog.presets[kind]) $("hull").add(new Option(kind.toUpperCase()+" · "+label,kind));
    }
    $("gauge").max=edition===5?40:100;
    if (catalog.weight_curve) {
      for (const point of [...catalog.weight_curve,{...catalog.over_60,share:null}]) {
        const row=$("curve-rows").insertRow();
        cell(row,point.share===null?"超过 60%":format(point.share*100)+"%");
        cell(row,format(point.fire_rate_factor*100)+"%"); cell(row,format(point.structure_factor*100)+"%");
      }
      $("weight-curve").hidden=false;
    }
    for (const [key, limits] of Object.entries(catalog.ranges)) {
      const label=document.createElement("label");
      label.textContent=systems[key];
      label.append(numberInput(key,limits,systems[key]));
      $("systems").append(label);
    }
    for (const [key, m] of Object.entries(catalog.modules)) {
      const row=$("modules").insertRow();
      cell(row,moduleNames[key]); cell(row,m.mass); cell(row,format(m.price));
      const input=numberInput(key,{min:0,step:1},moduleNames[key]+"数量");
      cell(row,"").append(input);
      input.addEventListener("input",()=>{
        input.setCustomValidity("");
        if (!input.validity.valid) return;
        const target=input.valueAsNumber;
        // The lightest module weighs at least one unit. This UI bound also avoids
        // allocating a huge invalid roster when a quantity is pasted.
        if (!Number.isSafeInteger(target) || target>10000) {
          input.setCustomValidity("数量过大"); return;
        }
        let count=modules.filter(x=>x===key).length;
        while(count>target) { modules.splice(modules.lastIndexOf(key),1); --count; }
        while(count<target) { modules.push(key); ++count; }
      });
    }
  }
  function setBlueprint(blue) {
    $("name").value=blue.name; $("hull").value=blue.hull;
    modules=blue.modules.slice();
    for (const key of Object.keys(catalog.ranges)) $(key).value=blue[key];
    for (const key of Object.keys(catalog.modules)) {
      $(key).setCustomValidity(""); $(key).value=modules.filter(x=>x===key).length;
    }
  }
  function formJson() {
    const fields=[["hull",JSON.stringify($("hull").value)],["name",JSON.stringify($("name").value)],
      ["modules",JSON.stringify(modules)]];
    for (const key of Object.keys(catalog.ranges)) {
      // Keep the typed digits intact for the referee's exact tenths check.
      const match=/^([+-]?)(\d*)(?:\.(\d*))?([eE][+-]?\d+)?$/.exec($(key).value);
      if (!match || !(match[2] || match[3])) throw new Error("请输入有效数值");
      const [,sign,integer,fraction,exponent]=match;
      const digits=(integer || "0").replace(/^0+(?=\d)/,"");
      fields.push([key,(sign==="-"?"-":"")+digits+(fraction?"."+fraction:"")+(exponent || "")]);
    }
    return "{"+fields.map(([key,value])=>JSON.stringify(key)+":"+value).join(",")+"}";
  }
  function renderBudget() {
    const input=$("target-budget"), out=$("balance");
    const budget=input.valueAsNumber;
    out.classList.remove("over");
    if (!input.value) { out.textContent=""; return; }
    if (!input.validity.valid || !Number.isSafeInteger(budget)) { out.textContent="请输入整金币"; return; }
    if (!approved) { out.textContent=""; return; }
    const balance=budget-approved.price;
    out.classList.toggle("over",balance<0);
    out.textContent=(balance<0?"超支 ":"余 ")+format(Math.abs(balance))+" 金币";
  }
  function preview() {
    const kind=$("hull").value;
    if (!kind) return;
    $("hull-label").textContent=kind.toUpperCase()+" · "+hulls[kind]+"底盘";
    WarshipScene.portrait($("model"),kind,0);
  }
  function render(q) {
    approved=q; $("save").disabled=$("store-design").disabled=!q;
    renderBudget();
    $("price").textContent=q?format(q.price):"—";
    $("share").textContent=q?format(q.weapon_share*100,2)+(edition===5?"% / 40%":"%"):"—";
    $("gauge").value=q?q.weapon_share*100:0;
    const effects=$("weight-effects");
    effects.textContent="";
    if (edition===6 && q) {
      const bonus=factor=>{
        const delta=(factor-1)*100;
        return (delta>0?"+":"")+format(delta,2)+"%";
      };
      effects.textContent="射速 "+bonus(q.fire_rate_factor)+" · 结构耐久 "+bonus(q.structure_factor);
      effects.classList.toggle("penalty",q.fire_rate_factor<1 || q.structure_factor<1);
    }
    const dl=$("performance"); dl.replaceChildren(); $("breakdown").replaceChildren();
    if (!q) return;
    const stats=q.stats;
    for (const [name, display] of [
      ["总排水量",format(q.mass)],["武器与机库重量",format(q.weapon_mass)],["耐久 / 护甲",format(stats.hp)+" / "+format(stats.armor)],
      ["舰速",format(stats.cruise)+" m/s"],["起步加速度",format(stats.drive/stats.mass)+" m/s²"],
      ["搜索半径",format(stats.search/1000)+" km"],["可探测系数",format(stats.signature,3)],
      ["指令延迟",format(stats.delay/20)+" s"],["节流阀变化",format(stats.throttle_rate)+"%/s"],
      ["舵角变化",format(stats.rudder_rate)+"°/s"]]) {
      const line=document.createElement("div"), title=document.createElement("dt"), value=document.createElement("dd");
      title.textContent=name; value.textContent=display; line.append(title,value); dl.append(line);
    }
    for(const [k,label] of Object.entries(parts)) {
      const row=$("breakdown").insertRow(); cell(row,label); cell(row,format(q.weights[k])); cell(row,format(q.prices[k]));
    }
  }
  async function quoteText(raw) {
    const response=await fetch(api("quote"),{method:"POST",headers:{"Content-Type":"application/json"},body:raw});
    const q=await response.json();
    if (!response.ok) {
      const overweight=/^weapons and hangars exceed 40% of displacement \(([\d.]+%)\)$/.exec(q.error || "");
      throw new Error(overweight?"武器与机库占排水量的 "+overweight[1]+"，上限为 40%。":q.error || "无法计算报价");
    }
    return q;
  }
  async function refresh() {
    const id=++request;
    preview(); approved=null; $("save").disabled=$("store-design").disabled=true;
    if (!$("blueprint").checkValidity()) {
      render(null); message("请检查输入范围。隔舱与护甲可精确至一位小数。",true); return;
    }
    try {
      const q=await quoteText(formJson());
      if (id!==request) return;
      render(q); message("");
    } catch(err) {
      if(id!==request) return;
      render(null); message("蓝图未通过校验 · "+err.message,true);
    }
  }
  $("save").onclick=()=>{
    if(!approved) return;
    const url=URL.createObjectURL(new Blob([JSON.stringify(approved.design,null,2)+"\n"],{type:"application/json"}));
    const link=document.createElement("a"); link.href=url; link.download=approved.name+".json"; link.click();
    setTimeout(()=>URL.revokeObjectURL(url),1000);
  };
  $("store-design").onclick=()=>{
    if (!approved) return;
    try {
      selectedDesign=WarshipLibrary.save(edition,approved,selectedDesign);
      showLibrary(); message("已保存「"+approved.name+"」。");
    } catch(err) { message("蓝图库保存失败 · "+err.message,true); }
  };
  $("saved-design").onchange=()=>{
    try {
      const item=WarshipLibrary.list(edition).find(row=>row.id===$("saved-design").value);
      if (!item) { detachDesign(); return; }
      selectedDesign=item.id; setBlueprint(item.design); refresh();
    } catch(err) { message("无法读取蓝图库 · "+err.message,true); }
  };
  $("file").onchange=async()=>{
    const file=$("file").files[0]; if(!file) return;
    const id=++request;
    try {
      const q=await quoteText(await file.text());
      if(id!==request) return;
      detachDesign(); setBlueprint(q.design); preview(); render(q); message("");
    } catch(err) { if(id===request) message("导入失败 · "+err.message,true); }
    finally { $("file").value=""; }
  };
  $("import").onclick=()=>$("file").click();
  $("hull").addEventListener("input",()=>{detachDesign(); setBlueprint(catalog.presets[$("hull").value]);});
  $("target-budget").addEventListener("input",renderBudget);
  $("reset").onclick=()=>{ detachDesign(); setBlueprint(catalog.presets[$("hull").value]); refresh(); };
  $("blueprint").onsubmit=event=>event.preventDefault();
  $("blueprint").addEventListener("input",refresh);
  async function start() {
    try {
      const response=await fetch(api("catalog"));
      if (!response.ok) throw new Error("无法取得价目表");
      catalog=await response.json(); initControls(); setBlueprint(catalog.presets.cl || catalog.presets.ca); await refresh();
      new ResizeObserver(preview).observe($("model"));
      try { showLibrary(); } catch(err) { message("无法读取蓝图库 · "+err.message,true); }
    } catch(err) {
      $("reset").disabled=true; $("import").disabled=true;
      message("请运行 python warship/shipyard.py serve，并打开命令行显示的本地地址。",true);
    }
  }
  start();
})();
