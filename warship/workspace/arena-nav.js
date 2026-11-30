(() => {
  "use strict";
  const key = "warship.blueprints.v1";
  function entries() {
    const rows = JSON.parse(localStorage.getItem(key) || "[]");
    if (!Array.isArray(rows)) throw new Error("蓝图库格式无效");
    return rows;
  }
  window.WarshipLibrary = {
    list(edition = 6) {
      return entries().filter(row => row?.edition === edition && typeof row.id === "string" && row.design);
    },
    save(edition, quote, existingId) {
      const rows = entries();
      const index = rows.findIndex(row => row?.id === existingId && row.edition === edition);
      const id = index >= 0 ? existingId : crypto.randomUUID();
      const entry = {id, edition, name:quote.design.name, design:quote.design, price:quote.price};
      if (index < 0) rows.push(entry);
      else rows[index] = entry;
      localStorage.setItem(key, JSON.stringify(rows));
      return id;
    }
  };
  const container = document.getElementById("arena-nav");
  if (!container) return;
  const offline = location.protocol === "file:";
  const pages = [["battle.html","自定义战斗"], ["shipyard.html","舰船编辑器"], ["viewer.html","查看回放"]];
  const page = container.dataset.page || location.pathname.split("/").pop() || "battle.html";
  const nav = document.createElement("nav");
  nav.className = "arena-bar";
  nav.setAttribute("aria-label", "竞技场主导航");
  const logo = document.createElement("a");
  logo.className = "arena-brand";
  logo.href = offline ? "viewer.html" : "battle.html";
  logo.innerHTML = '<span class="arena-mark" aria-hidden="true">≋</span><strong>WARSHIP</strong><span>ARENA</span>';
  const links = document.createElement("div");
  links.className = "arena-links";
  for (const [file, label] of pages) {
    const link = document.createElement("a");
    link.href = offline && file!=="viewer.html" ? "http://127.0.0.1:8765/"+file : file;
    link.textContent = label;
    if (file === page) link.setAttribute("aria-current", "page");
    links.append(link);
  }
  nav.append(logo, links);
  container.replaceChildren(nav);
})();
