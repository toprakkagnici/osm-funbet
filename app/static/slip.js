(function () {
  const KEY = "funbet-slip";
  const form = document.getElementById("slip");
  if (!form) return;
  let items = [];
  try { items = JSON.parse(localStorage.getItem(KEY) || "[]"); } catch (e) { items = []; }
  if (window.CLEAR_SLIP) items = [];

  const $ = (id) => document.getElementById(id);
  const buttons = Array.from(document.querySelectorAll(".odd"));

  // Sayfadaki güncel oranlarla saklanan seçimleri tazele
  items.forEach((it) => {
    const b = buttons.find((b) => b.dataset.mid == it.match_id && b.dataset.market === it.market && b.dataset.pick === it.pick);
    if (b) it.odds = parseFloat(b.dataset.odds);
  });

  function save() { localStorage.setItem(KEY, JSON.stringify(items)); }

  function render() {
    buttons.forEach((b) => {
      const on = items.some((it) => it.match_id == b.dataset.mid && it.market === b.dataset.market && it.pick === b.dataset.pick);
      b.classList.toggle("sel", on);
    });
    const total = items.reduce((a, it) => a * it.odds, 1);
    $("slipCount").textContent = items.length;
    $("slipOdds").textContent = total.toFixed(2);
    const stake = parseInt($("stake").value || "0", 10);
    $("slipWin").textContent = Math.floor(stake * total).toLocaleString("tr-TR");
    const list = $("slipList");
    list.innerHTML = "";
    items.forEach((it, i) => {
      const li = document.createElement("li");
      li.innerHTML = `<div><div class="small muted"></div><b></b></div><span class="o"></span><button type="button" class="x" aria-label="Kaldır">×</button>`;
      li.querySelector(".muted").textContent = it.match;
      li.querySelector("b").textContent = it.label;
      li.querySelector(".o").textContent = it.odds.toFixed(2);
      li.querySelector(".x").onclick = () => { items.splice(i, 1); save(); render(); };
      list.appendChild(li);
    });
    $("slipData").value = JSON.stringify(items.map((it) => ({ match_id: it.match_id, market: it.market, pick: it.pick, odds: it.odds })));
    form.classList.toggle("hidden", items.length === 0);
    if (items.length === 0) form.classList.remove("open");
  }

  buttons.forEach((b) => {
    b.addEventListener("click", () => {
      const mid = parseInt(b.dataset.mid, 10);
      const idx = items.findIndex((it) => it.match_id === mid);
      const same = idx >= 0 && items[idx].market === b.dataset.market && items[idx].pick === b.dataset.pick;
      if (idx >= 0) items.splice(idx, 1);
      if (!same) {
        if (items.length >= (window.MAX_SEL || 99)) { alert("Kupona daha fazla maç eklenemez."); render(); return; }
        items.push({ match_id: mid, market: b.dataset.market, pick: b.dataset.pick, odds: parseFloat(b.dataset.odds), label: b.dataset.label, match: b.dataset.match });
      }
      save(); render();
    });
  });

  $("slipToggle").onclick = () => form.classList.toggle("open");
  $("slipClear").onclick = () => { items = []; save(); render(); };
  $("stake").addEventListener("input", render);
  form.addEventListener("submit", () => { form.querySelector("button.primary").disabled = true; });

  save();
  render();
})();
