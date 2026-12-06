(function () {
  // ---- Hafta şeridi: seçili haftayı ortala
  var strip = document.getElementById("daystrip");
  if (strip) {
    var on = strip.querySelector(".on");
    if (on) strip.scrollLeft = on.offsetLeft - strip.clientWidth / 2 + on.clientWidth / 2;
  }

  // ---- Bahis kapanışı geri sayımı (sunucu saatine göre)
  document.querySelectorAll(".countdown[data-until]").forEach(function (el) {
    var until = new Date(el.dataset.until).getTime();
    var skew = new Date(el.dataset.now).getTime() - Date.now();
    var out = el.querySelector(".cd");
    function tick() {
      var s = Math.floor((until - (Date.now() + skew)) / 1000);
      if (s <= 0) { out.textContent = "kapandı"; el.classList.add("closed"); return; }
      var d = Math.floor(s / 86400), h = Math.floor((s % 86400) / 3600), m = Math.floor((s % 3600) / 60), sec = s % 60;
      out.textContent = d > 0 ? d + "g " + h + "s " + m + "dk"
        : h > 0 ? h + "s " + String(m).padStart(2, "0") + "dk"
        : String(m).padStart(2, "0") + ":" + String(sec).padStart(2, "0");
      el.classList.toggle("soon", s < 3600);
      setTimeout(tick, 1000);
    }
    tick();
  });

  // ---- Market seçici (mobilde tek market, masaüstünde 1X2 + seçilen gol çizgisi + KG)
  var chips = document.getElementById("mkchips");
  var evlist = document.getElementById("evlist");
  if (chips && evlist) {
    var saved = localStorage.getItem("funbet-mk");
    var pick = function (mk) {
      evlist.dataset.mk = mk;
      chips.querySelectorAll("button").forEach(function (b) { b.classList.toggle("on", b.dataset.mk === mk); });
      localStorage.setItem("funbet-mk", mk);
    };
    if (saved && chips.querySelector('[data-mk="' + saved + '"]')) pick(saved);
    chips.addEventListener("click", function (e) { var b = e.target.closest("button"); if (b) pick(b.dataset.mk); });
  }

  // ---- Maç detayı aç/kapa
  document.querySelectorAll(".ev-more[aria-expanded]").forEach(function (b) {
    b.addEventListener("click", function () {
      var d = b.closest(".ev").querySelector(".ev-detail");
      var open = d.hidden;
      d.hidden = !open;
      b.setAttribute("aria-expanded", open ? "true" : "false");
      b.textContent = open ? "−" : "+";
    });
  });

  // ---- Kupon
  var KEY = "funbet-slip";
  var cfg = window.SLIP || {};
  var form = document.getElementById("slip");
  if (!form) return;
  var $ = function (id) { return document.getElementById(id); };
  var backdrop = $("slipBackdrop");
  var stake = $("stake");
  var items = [];
  try { items = JSON.parse(localStorage.getItem(KEY) || "[]"); } catch (e) { items = []; }
  if (cfg.clear) items = [];
  // Sadece aktif haftanın seçimleri geçerli: eski haftalardan kalanları at
  items = items.filter(function (it) { return !cfg.activeDay || !it.day || it.day === cfg.activeDay; });

  var buttons = Array.prototype.slice.call(document.querySelectorAll(".odd"));
  var fmt = function (n) { return Math.floor(n).toLocaleString("tr-TR"); };

  // Sayfadaki güncel oranlarla saklanan seçimleri tazele
  items.forEach(function (it) {
    var b = buttons.find(function (b) { return b.dataset.mid == it.match_id && b.dataset.market === it.market && b.dataset.pick === it.pick; });
    if (b) it.odds = parseFloat(b.dataset.odds);
  });

  function save() { localStorage.setItem(KEY, JSON.stringify(items)); }

  function setOpen(open) {
    form.classList.toggle("open", open);
    backdrop.classList.toggle("show", open);
    $("slipToggle").setAttribute("aria-expanded", open ? "true" : "false");
    document.body.classList.toggle("noscroll", open);
  }

  function validate(total) {
    var v = parseInt(stake.value || "0", 10);
    var msg = "";
    if (!(v >= cfg.minStake)) msg = "En az " + cfg.minStake + " jeton";
    else if (v > cfg.maxStake) msg = "En fazla " + cfg.maxStake + " jeton";
    else if (v > cfg.balance) msg = "Bakiye yetersiz (" + fmt(cfg.balance) + ")";
    $("slipSubmit").disabled = !!msg || items.length === 0;
    $("slipSubmit").textContent = msg || "Kuponu oyna · " + fmt(v) + " jeton";
  }

  function render() {
    buttons.forEach(function (b) {
      var on = items.some(function (it) { return it.match_id == b.dataset.mid && it.market === b.dataset.market && it.pick === b.dataset.pick; });
      b.classList.toggle("sel", on);
    });
    var total = items.reduce(function (a, it) { return a * it.odds; }, 1);
    $("slipCount").textContent = items.length;
    $("slipOdds").textContent = total.toFixed(2);
    $("slipSub").textContent = items.length === 1 ? "Tekli" : items.length + "'li kombine";
    var v = parseInt(stake.value || "0", 10) || 0;
    $("slipWin").textContent = fmt(v * total) + " jeton";
    var list = $("slipList");
    list.innerHTML = "";
    items.forEach(function (it, i) {
      var li = document.createElement("li");
      li.innerHTML = '<div class="sm"><small></small><b></b></div><span class="o"></span><button type="button" class="x" aria-label="Kaldır">×</button>';
      li.querySelector("small").textContent = it.match;
      li.querySelector("b").textContent = it.label;
      li.querySelector(".o").textContent = it.odds.toFixed(2);
      li.querySelector(".x").onclick = function () { items.splice(i, 1); save(); render(); };
      list.appendChild(li);
    });
    $("slipData").value = JSON.stringify(items.map(function (it) { return { match_id: it.match_id, market: it.market, pick: it.pick, odds: it.odds }; }));
    form.classList.toggle("empty", items.length === 0);
    document.body.classList.toggle("has-slip", items.length > 0);
    if (items.length === 0) setOpen(false);
    validate(total);
  }

  function bump() {
    form.classList.remove("bump"); void form.offsetWidth; form.classList.add("bump");
  }

  buttons.forEach(function (b) {
    b.addEventListener("click", function () {
      var mid = parseInt(b.dataset.mid, 10);
      var idx = items.findIndex(function (it) { return it.match_id === mid; });
      var same = idx >= 0 && items[idx].market === b.dataset.market && items[idx].pick === b.dataset.pick;
      if (idx >= 0) items.splice(idx, 1);
      if (!same) {
        if (items.length >= (cfg.maxSel || 99)) { alert("Kupona en fazla " + cfg.maxSel + " maç eklenebilir."); render(); return; }
        items.push({ match_id: mid, market: b.dataset.market, pick: b.dataset.pick, odds: parseFloat(b.dataset.odds), label: b.dataset.label, match: b.dataset.match, day: parseInt(b.dataset.day, 10) });
        bump();
      }
      if (navigator.vibrate) navigator.vibrate(10);
      save(); render();
    });
  });

  function setStake(v) {
    v = Math.max(cfg.minStake, Math.min(v, cfg.maxStake, Math.max(cfg.balance, cfg.minStake)));
    stake.value = v; render();
  }
  form.querySelectorAll("[data-add]").forEach(function (b) {
    b.onclick = function () { setStake((parseInt(stake.value || "0", 10) || 0) + parseInt(b.dataset.add, 10)); };
  });
  form.querySelectorAll("[data-step]").forEach(function (b) {
    b.onclick = function () { setStake((parseInt(stake.value || "0", 10) || 0) + parseInt(b.dataset.step, 10)); };
  });
  form.querySelector("[data-max]").onclick = function () { setStake(Math.min(cfg.maxStake, cfg.balance)); };

  $("slipToggle").onclick = function () { setOpen(!form.classList.contains("open")); };
  backdrop.onclick = function () { setOpen(false); };
  $("slipClear").onclick = function () { items = []; save(); render(); };
  stake.addEventListener("input", render);
  form.addEventListener("submit", function () { $("slipSubmit").disabled = true; $("slipSubmit").textContent = "Gönderiliyor…"; });

  save();
  render();
})();
