/* hrackarium.cz — search, listing filters, gallery, consent + GTM/GA4 click events. No dependencies, no tracking without consent. */
(function () {
  "use strict";
  var $ = function (s, r) { return (r || document).querySelector(s); };
  var $$ = function (s, r) { return Array.prototype.slice.call((r || document).querySelectorAll(s)); };
  var cache = {};
  function getJSON(u) {
    if (!cache[u]) cache[u] = fetch(u).then(function (r) { if (!r.ok) throw new Error(r.status); return r.json(); });
    return cache[u];
  }
  function kc(n) { return Math.round(n).toLocaleString("cs-CZ").replace(/\s/g, " ") + " Kč"; }
  function esc(s) { return String(s).replace(/[&<>"]/g, function (c) { return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]; }); }
  function fold(s) { return String(s).toLowerCase().normalize("NFD").replace(/[̀-ͯ]/g, ""); }
  function store(k, v) { try { if (v === undefined) return localStorage.getItem(k); localStorage.setItem(k, v); } catch (e) { return null; } }
  function words(q) { return fold(q).split(/[^a-z0-9]+/).filter(function (w) { return w.length > 1; }); }
  function shopsIn(n) { return n === 1 ? "v 1 obchodě" : (n < 5 ? "ve " : "v ") + n + " obchodech"; }

  /* ---------- broken shop images -> our placeholder ---------- */
  /* A shop image the browser cannot show (some shops refuse real browsers) never becomes the placeholder while another image exists:
     gallery thumbnail -> hidden; main image -> next gallery image; card -> its alternative image; placeholder only as the very last resort. */
  function viaProxy(u) { return "https://wsrv.nl/?w=480&output=webp&url=" + encodeURIComponent(u); }
  function unproxy(u) { var m = u.match(/[?&]url=([^&]+)/); return u.indexOf("wsrv.nl") >= 0 && m ? decodeURIComponent(m[1]) : u; }
  /* A shop picture the browser cannot show: 1) the same picture through an image proxy, 2) the product's other pictures
     (gallery / alternative), each also direct then proxied, 3) the box stays empty. Every address is tried at most once. */
  function fixImg(im) {
    if (im.tagName !== "IMG" || !im.src || im.src.indexOf(location.host) >= 0) return;
    var t = im._t = im._t || {}, orig = unproxy(im.currentSrc || im.src);
    t["d:" + orig] = 1;
    if (!t["p:" + orig] && (im.currentSrc || im.src).indexOf("wsrv.nl") < 0) { t["p:" + orig] = 1; im.src = viaProxy(orig); return; }
    t["p:" + orig] = 1;
    var th = im.closest ? im.closest(".thumbs button") : null;
    if (th) { th.dataset.bad = "1"; th.hidden = true; var left = $$(".thumbs button").filter(function (b) { return !b.dataset.bad; }); if (left.length < 2) { var st = $(".thumbs"); if (st) st.hidden = true; } return; }
    var cand = im.id === "gmain" ? $$(".thumbs button").map(function (b) { return b.dataset.src; }) : [im.dataset.alt];
    var next = cand.filter(function (c) { return c && !t["d:" + c] && !t["p:" + c]; })[0];
    if (next) { t["d:" + next] = 1; im.src = next; return; }
    im.style.visibility = "hidden";     // nothing works: leave the box empty, never a stand-in picture
  }
  document.addEventListener("error", function (e) { fixImg(e.target); }, true);
  $$("img").forEach(function (im) { if (im.complete && !im.naturalWidth && im.getAttribute("loading") !== "lazy") fixImg(im); });

  /* ---------- product search over the 2-letter buckets ---------- */
  function searchProducts(q, limit) {
    var ws = words(q);
    if (!ws.length) return Promise.resolve([]);
    var key = ws.slice().sort(function (a, b) { return b.length - a.length; })[0].slice(0, 2);
    return getJSON("/data/s/" + key + ".json").then(function (rows) {
      var out = [];
      for (var i = 0; i < rows.length && out.length < limit; i++) {
        var n = fold(rows[i][0]), ok = true;
        for (var j = 0; j < ws.length; j++) if (n.indexOf(ws[j]) < 0) { ok = false; break; }
        if (ok) out.push(rows[i]);
      }
      return out;
    }).catch(function () { return []; });
  }

  var sInput = $("#q"), sBox = $("#sugg");
  if (sInput) {
    var sug = null, sel = -1, hits = [], tmr;
    var loadSug = function () { if (!sug) getJSON("/data/sug.json").then(function (d) { sug = d.map(function (x) { return [fold(x[0]), x]; }); }); };
    var run = function () {
      var q = sInput.value.trim();
      if (q.length < 2) { sBox.style.display = "none"; return; }
      var ws = words(q), cats = [];
      if (sug) for (var i = 0; i < sug.length && cats.length < 5; i++) {
        var ok = ws.length > 0;
        for (var j = 0; j < ws.length; j++) if (sug[i][0].indexOf(ws[j]) < 0) { ok = false; break; }
        if (ok) cats.push({ t: sug[i][1][0], u: sug[i][1][1], s: sug[i][1][2] });
      }
      searchProducts(q, 7).then(function (rows) {
        hits = cats.concat(rows.map(function (r) { return { t: r[0], u: "/produkt/" + r[1] + "/", s: (r[3] > 1 ? "od " : "") + kc(r[2]), img: r[4] }; }));
        hits.push({ t: "Hledat „" + q + "“ ve všech hračkách", u: "/hledat/?q=" + encodeURIComponent(q), s: "" });
        sel = -1;
        sBox.innerHTML = hits.map(function (h, i) {
          return '<a href="' + h.u + '" role="option">' + (h.img ? '<img src="' + esc(h.img) + '" alt="" loading="lazy" referrerpolicy="no-referrer">' : "") + "<span>" + esc(h.t) + "</span><small>" + esc(h.s) + "</small></a>";
        }).join("");
        sBox.style.display = "block";
      });
    };
    sInput.addEventListener("focus", loadSug);
    sInput.addEventListener("input", function () { loadSug(); clearTimeout(tmr); tmr = setTimeout(run, 120); });
    sInput.addEventListener("keydown", function (e) {
      var links = $$("a", sBox);
      if (e.key === "ArrowDown" || e.key === "ArrowUp") {
        e.preventDefault(); sel = Math.max(0, Math.min(links.length - 1, sel + (e.key === "ArrowDown" ? 1 : -1)));
        links.forEach(function (a, i) { a.classList.toggle("on", i === sel); });
      } else if (e.key === "Enter" && sel >= 0 && hits[sel]) { e.preventDefault(); location.href = hits[sel].u; }
      else if (e.key === "Escape") sBox.style.display = "none";
    });
    document.addEventListener("click", function (e) { if (!e.target.closest(".search")) sBox.style.display = "none"; });
  }

  /* ---------- /hledat/ page ---------- */
  var sres = $("#sres");
  if (sres) {
    var q = new URLSearchParams(location.search).get("q") || "";
    if (sInput) sInput.value = q;
    if (q) searchProducts(q, 96).then(function (rows) {
      $("#sq").textContent = rows.length ? "Výsledky pro „" + q + "“" + (rows.length >= 96 ? " (prvních 96)" : ": " + rows.length) : "Pro „" + q + "“ jsme nic nenašli. Zkuste kratší slovo nebo značku.";
      sres.innerHTML = rows.map(function (r) { return card([r[0], r[1], r[4], r[2], r[3], -1, -1, "", 0, []], []); }).join("");
    });
  }

  /* ---------- listing filters ---------- */
  function card(it, brands) {
    var age = it[6] >= 0 ? '<span class="sticker">' + (it[6] < 12 ? (it[6] ? it[6] + "+ m" : "0+") : Math.floor(it[6] / 12) + "+") + "</span>" : "";
    var sale = it[8] >= 10 ? '<span class="flag">−' + it[8] + " %</span>" : "";
    var brand = it[5] >= 0 && brands[it[5]] ? '<span class="pc__brand">' + esc(brands[it[5]]) + "</span>" : "";
    var href = "/produkt/" + it[1] + "/";
    return '<li class="pc"><a class="pc__img" href="' + href + '" tabindex="-1" aria-hidden="true"><img src="' + esc(it[2] || "/img/ui/placeholder.svg") + '" alt="" loading="lazy" referrerpolicy="no-referrer" width="220" height="220">' + sale + age + "</a>" +
      '<div class="pc__b">' + brand + '<h3><a href="' + href + '">' + esc(it[0]) + '</a></h3><div class="pc__f"><span class="ptag"><i></i>' + (it[4] > 1 ? "<small>od</small>" : "") + kc(it[3]) + "</span>" +
      '<span class="pc__n">' + shopsIn(it[4]) + "</span></div></div></li>";
  }
  var list = $("#plist"), form = $("#filters");
  if (list && form) {
    var data = null, shown = 36, sortSel = $("#sort"), count = $("#count"), pager = $(".pager"), reset = $(".freset", form);
    var active = function () {
      var f = { age: [], brand: [], shop: [], multi: false, sale: false, pmin: 0, pmax: 0 };
      $$("input[type=checkbox]:checked", form).forEach(function (c) { if (Array.isArray(f[c.name])) f[c.name].push(c.value); else f[c.name] = true; });
      f.pmin = +form.pmin.value || 0; f.pmax = +form.pmax.value || 0;
      return f;
    };
    var isDefault = function (f) { return !f.age.length && !f.brand.length && !f.shop.length && !f.multi && !f.sale && !f.pmin && !f.pmax && sortSel.value === (list.dataset.order || "pop"); };
    var apply = function () {
      var f = active();
      if (isDefault(f) && !data) return;
      (data ? Promise.resolve(data) : getJSON(list.dataset.json)).then(function (d) {
        data = d;
        var items = d.i.filter(function (it) {
          if (f.multi && it[4] < 2) return false;
          if (f.sale && it[8] < 10) return false;
          if (f.pmin && it[3] < f.pmin) return false;
          if (f.pmax && it[3] > f.pmax) return false;
          if (f.brand.length && f.brand.indexOf(String(it[5])) < 0) return false;
          if (f.shop.length && !it[9].some(function (s) { return f.shop.indexOf(s) >= 0; })) return false;
          if (f.age.length && !f.age.some(function (r) { var a = r.split("-"); return it[6] >= +a[0] && it[6] <= +a[1]; })) return false;
          return true;
        });
        var s = sortSel.value;
        if (s === "price") items.sort(function (a, b) { return a[3] - b[3]; });
        else if (s === "pricedesc") items.sort(function (a, b) { return b[3] - a[3]; });
        else if (s === "sale") items.sort(function (a, b) { return b[8] - a[8]; });
        count.textContent = items.length;
        var def = isDefault(f);
        if (pager) pager.style.display = def ? "" : "none";
        reset.hidden = def;
        if (def) { location.reload(); return; }
        list.innerHTML = items.length ? items.slice(0, shown).map(function (it) { return card(it, d.b); }).join("") :
          '<li class="empty"><img src="/img/ui/404.webp" alt="" width="260" height="192"><p>Takovou kombinaci nemáme. Zkuste uvolnit filtry.</p></li>';
        var more = $("#lmore");
        if (items.length > shown) {
          if (!more) { more = document.createElement("p"); more.id = "lmore"; more.style.textAlign = "center"; more.innerHTML = '<button class="btn btn--g" type="button">Načíst další</button>'; list.after(more); }
          more.firstChild.onclick = function () { shown += 36; apply(); };
        } else if (more) more.remove();
      });
    };
    form.addEventListener("change", function () { shown = 36; apply(); });
    sortSel && sortSel.addEventListener("change", function () { shown = 36; apply(); });
    $$(".fquick button", form).forEach(function (b) {
      b.addEventListener("click", function () { form.pmax.value = b.classList.contains("on") ? "" : b.dataset.pmax; $$(".fquick button", form).forEach(function (x) { x.classList.toggle("on", x === b && form.pmax.value); }); apply(); });
    });
    var qf = $$(".qf button");
    var qsync = function () {
      qf.forEach(function (b) {
        var q = b.dataset.q, on = q === "pmax" ? +form.pmax.value === +b.dataset.v : q === "sort" ? sortSel.value === b.dataset.v : form.elements[q].checked;
        b.classList.toggle("on", on); b.setAttribute("aria-pressed", on);
      });
    };
    qf.forEach(function (b) {
      b.addEventListener("click", function () {
        var q = b.dataset.q, on = b.classList.contains("on");
        if (q === "pmax") form.pmax.value = on ? "" : b.dataset.v;
        else if (q === "sort") sortSel.value = on ? (list.dataset.order || "pop") : b.dataset.v;
        else form.elements[q].checked = !on;
        shown = 36; qsync(); apply();
      });
    });
    form.addEventListener("change", qsync); sortSel && sortSel.addEventListener("change", qsync);
    reset.addEventListener("click", function () { form.reset(); sortSel.value = list.dataset.order || "pop"; location.reload(); });
    $$(".fsearch", form).forEach(function (fs) {
      fs.addEventListener("input", function () { var w = fold(fs.value); $$(".flinks label, .flinks a", fs.parentNode).forEach(function (l) { l.style.display = fold(l.textContent).indexOf(w) >= 0 ? "" : "none"; }); });
    });
    var tg = $(".ftoggle"), close = $(".fclose", form);
    tg && tg.addEventListener("click", function () { form.classList.add("open"); document.body.style.overflow = "hidden"; });
    close && close.addEventListener("click", function () { form.classList.remove("open"); document.body.style.overflow = ""; });
  }

  /* ---------- product page ---------- */
  var gm = $("#gmain");
  $$(".thumbs button").forEach(function (b) {
    b.addEventListener("click", function () { gm.src = b.dataset.src; $$(".thumbs button").forEach(function (x) { x.classList.toggle("on", x === b); }); });
  });
  $$("[data-more]").forEach(function (b) {
    var el = document.getElementById(b.dataset.more);
    if (el && el.scrollHeight <= el.clientHeight + 10) { el.classList.remove("clamp"); b.remove(); return; }
    b.addEventListener("click", function () { el.classList.remove("clamp"); b.remove(); });
  });

  /* ---------- 404: send a dead address to the nearest category / brand / topic (the server still answers 404) ---------- */
  var STOP = { pro: 1, deti: 1, hracky: 1, hracka: 1, detske: 1, detsky: 1, srovnani: 1, ceny: 1, a: 1, na: 1, do: 1, od: 1, se: 1, s: 1, the: 1, ve: 1, v: 1, z: 1 };
  function sameWord(a, b) {
    var m = Math.min(a.length, b.length);
    if (m < 4) return a === b;
    var k = Math.max(4, m - 2);
    return a.slice(0, k) === b.slice(0, k) && Math.abs(a.length - b.length) <= 3;
  }
  function nearest(idx, url) {
    var ut = fold(url.replace(/strana-\d+/g, " ").replace(/^\/(produkt|znacky|hracky)\//, "/")).split(/[^a-z0-9]+/).filter(function (w) { return w.length > 1 && !/^\d+$/.test(w); });
    var best = null, part = [];
    idx.forEach(function (e, i) {
      var ct = words(e[0]).filter(function (w) { return w.length > 2 && !STOP[w]; });
      if (!ct.length) return;
      var hit = 0, chars = 0, miss = 0;
      ct.forEach(function (w) { if (ut.some(function (u) { return sameWord(w, u); })) { hit++; chars += w.length; } else miss += w.length; });
      if (!hit) return;
      var sc = chars - miss / 2;
      if ((chars >= 5 || (chars >= 4 && !miss)) && (!best || sc > best.s)) best = { s: sc, e: e };
      part.push({ s: sc, e: e, i: i });
    });
    part.sort(function (a, b) { return b.s - a.s || a.i - b.i; });
    return { best: best && best.e, other: part.slice(0, 6).map(function (x) { return x.e; }) };
  }
  /* a dead product page: its slug words vote for a category (/data/r404p.json, built from every product we know) */
  function productCat(m, url) {
    var mm = /^\/produkt\/([a-z0-9-]+)/.exec(url), score = {}, best = -1, top = 0;
    if (!mm || !m || !m.w) return null;
    mm[1].split("-").forEach(function (w, pos) {
      var v = m.w[w];
      if (v === undefined) return;
      var i = Math.floor(v / 100);
      score[i] = (score[i] || 0) + (v % 100) / 100 * (pos < 2 ? 2 : 1);     /* brand / series words come first */
    });
    Object.keys(score).forEach(function (i) { if (score[i] > top) { top = score[i]; best = +i; } });
    return top >= 0.9 ? m.c[best] : null;
  }
  var e404 = $(".e404");
  if (e404) {
    var isProd = /^\/produkt\//.test(location.pathname);
    (isProd ? getJSON("/data/r404p.json").catch(function () { return null; }) : Promise.resolve(null)).then(function (pm) {
      return getJSON("/data/r404.json").then(function (idx) { return [pm, idx]; });
    }).then(function (both) {
      var idx = both[1], pc = productCat(both[0], location.pathname);
      var r = nearest(idx, location.pathname), looped = false;
      if (pc) r.best = pc;
      try { looped = !!sessionStorage.getItem("hrk-404"); } catch (e) { }
      if (r.best && r.best[1] !== location.pathname && !looped) {
        try { sessionStorage.setItem("hrk-404", location.pathname); } catch (e) { }
        location.replace(r.best[1]);
        return;
      }
      try { sessionStorage.removeItem("hrk-404"); } catch (e) { }
      var list = r.other.length ? r.other : idx.slice(0, 8), box = $("#nf-sugg");
      if (box && list.length) {
        box.hidden = false;
        box.innerHTML = '<p class="muted">Možná hledáte:</p><ul class="chips">' + list.map(function (e) { return '<li><a href="' + esc(e[1]) + '">' + esc(e[0]) + "</a></li>"; }).join("") + "</ul>";
      }
    }).catch(function () { });
  } else {
    var from = null;
    try { from = sessionStorage.getItem("hrk-404"); sessionStorage.removeItem("hrk-404"); } catch (e) { }
    if (from) {
      var nb = document.createElement("div");
      nb.className = "nf"; nb.setAttribute("role", "status");
      var tx = document.createElement("span"); tx.textContent = "Adresu " + from.slice(0, 80) + " jsme nenašli, tady je nejbližší stránka.";
      var cb = document.createElement("button"); cb.type = "button"; cb.setAttribute("aria-label", "Zavřít"); cb.textContent = "×";
      cb.addEventListener("click", function () { nb.remove(); });
      nb.appendChild(tx); nb.appendChild(cb);
      var host = $("main") || document.body; host.insertBefore(nb, host.firstChild);
    }
  }

  /* ---------- consent: Consent Mode v2 (GTM itself is in the page head, see render.py; here only the update) ---------- */
  var ga = document.querySelector('meta[name="ga4"]'), cbar = $("#consent"), granted = false;
  window.dataLayer = window.dataLayer || [];
  function setConsent(yes) {
    if (!ga) return;
    granted = yes;
    if (window.gtag) window.gtag("consent", "update", { analytics_storage: yes ? "granted" : "denied" });
  }
  var c = store("hrk-consent");
  if (c === "yes") granted = true; else if (!c && ga && cbar) cbar.hidden = false;
  $$("[data-consent]").forEach(function (b) {
    b.addEventListener("click", function () { store("hrk-consent", b.dataset.consent); cbar.hidden = true; setConsent(b.dataset.consent === "yes"); });
  });
  var co = $("#consent-open");
  co && co.addEventListener("click", function (e) { e.preventDefault(); if (cbar) cbar.hidden = false; });
  document.addEventListener("click", function (e) {
    var a = e.target.closest("a[data-go]");
    if (a && ga) {
      var d = { shop: a.dataset.go, from_path: location.pathname, transport_type: "beacon" };
      if (ga.content.indexOf("GTM-") === 0) { d.event = "click_shop"; window.dataLayer.push(d); }
      else if (window.gtag) window.gtag("event", "click_shop", d);
    }
  });
})();
