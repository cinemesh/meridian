/* Meridian docs: theme, navigation, on-this-page, copy buttons, tabs and search. No libraries. */
(function () {
  "use strict";
  var doc = document.documentElement;
  var $ = function (sel, root) { return (root || document).querySelector(sel); };
  var $$ = function (sel, root) { return Array.prototype.slice.call((root || document).querySelectorAll(sel)); };

  /* ---------------------------------------------------------- theme */
  function setTheme(t) {
    doc.setAttribute("data-theme", t);
    try { localStorage.setItem("meridian-theme", t); } catch (e) { /* file:// or private mode */ }
    $$(".theme-pill button").forEach(function (b) {
      b.setAttribute("aria-pressed", b.getAttribute("data-theme-set") === t ? "true" : "false");
    });
  }
  $$(".theme-pill button").forEach(function (b) {
    b.addEventListener("click", function () { setTheme(b.getAttribute("data-theme-set")); });
  });
  setTheme(doc.getAttribute("data-theme") || "system");

  /* ---------------------------------------------------------- sidebar */
  $$(".nav-group-title").forEach(function (btn) {
    btn.addEventListener("click", function () {
      var g = btn.parentNode;
      var open = !g.classList.contains("open");
      g.classList.toggle("open", open);
      btn.setAttribute("aria-expanded", open ? "true" : "false");
    });
  });
  var menuBtn = $(".menu-btn");
  var scrim = $(".scrim");
  function setNav(open) {
    document.body.classList.toggle("nav-open", open);
    menuBtn.setAttribute("aria-expanded", open ? "true" : "false");
    scrim.hidden = !open;
  }
  menuBtn.addEventListener("click", function () { setNav(!document.body.classList.contains("nav-open")); });
  scrim.addEventListener("click", function () { setNav(false); });
  var active = $(".nav-group li a.active");
  if (active && active.scrollIntoView) {
    var side = $(".sidebar");
    if (active.offsetTop > side.clientHeight - 80) side.scrollTop = active.offsetTop - side.clientHeight / 2;
  }

  /* ---------------------------------------------------------- copy buttons */
  function copyText(text, done) {
    function fallback() {
      var ta = document.createElement("textarea");
      ta.value = text; ta.setAttribute("readonly", ""); ta.style.position = "fixed"; ta.style.opacity = "0";
      document.body.appendChild(ta); ta.select();
      try { document.execCommand("copy"); done(true); } catch (e) { done(false); }
      document.body.removeChild(ta);
    }
    if (navigator.clipboard && window.isSecureContext) {
      navigator.clipboard.writeText(text).then(function () { done(true); }, fallback);
    } else { fallback(); }
  }
  $$(".code .copy").forEach(function (btn) {
    btn.addEventListener("click", function () {
      var code = btn.closest(".code").querySelector("pre code").innerText.replace(/\n$/, "");
      copyText(code, function (ok) {
        btn.textContent = ok ? "Copied" : "Press Ctrl+C";
        btn.classList.toggle("done", ok);
        setTimeout(function () { btn.textContent = "Copy"; btn.classList.remove("done"); }, 1600);
      });
    });
  });

  /* ---------------------------------------------------------- copy page menu */
  var pageBtn = $(".page-btn");
  var pageMenu = $(".page-menu");
  if (pageBtn) {
    pageBtn.addEventListener("click", function (e) {
      e.stopPropagation();
      var open = pageMenu.hidden;
      pageMenu.hidden = !open;
      pageBtn.setAttribute("aria-expanded", open ? "true" : "false");
    });
    document.addEventListener("click", function () { pageMenu.hidden = true; pageBtn.setAttribute("aria-expanded", "false"); });
    var copyMd = $('[data-action="copy-md"]');
    copyMd.addEventListener("click", function (e) {
      e.stopPropagation();
      var md = $("#page-md").textContent.replace(/<\\\//g, "</");
      copyText(md, function (ok) {
        copyMd.firstChild.textContent = ok ? "Copied" : "Copy failed";
        setTimeout(function () { copyMd.firstChild.textContent = "Copy as Markdown"; pageMenu.hidden = true; }, 1200);
      });
    });
  }

  /* ---------------------------------------------------------- tabs */
  $$(".tabs").forEach(function (box) {
    var tabs = $$('[role="tab"]', box);
    function select(i, focus) {
      tabs.forEach(function (t, k) {
        var on = k === i;
        t.setAttribute("aria-selected", on ? "true" : "false");
        t.tabIndex = on ? 0 : -1;
        document.getElementById(t.getAttribute("aria-controls")).hidden = !on;
      });
      if (focus) tabs[i].focus();
    }
    tabs.forEach(function (t, i) {
      t.addEventListener("click", function () { select(i, false); });
      t.addEventListener("keydown", function (e) {
        if (e.key === "ArrowRight") { select((i + 1) % tabs.length, true); e.preventDefault(); }
        if (e.key === "ArrowLeft") { select((i - 1 + tabs.length) % tabs.length, true); e.preventDefault(); }
        if (e.key === "Home") { select(0, true); e.preventDefault(); }
        if (e.key === "End") { select(tabs.length - 1, true); e.preventDefault(); }
      });
    });
  });

  /* ---------------------------------------------------------- diagrams as lists: open on narrow screens */
  if (window.matchMedia && window.matchMedia("(max-width: 700px)").matches) {
    document.querySelectorAll("details.as-list").forEach(function (d) { d.open = true; });
  }

  /* ---------------------------------------------------------- open an accordion a link points into */
  function openTarget() {
    if (!location.hash) return;
    var el = document.getElementById(decodeURIComponent(location.hash.slice(1)));
    for (var p = el; p; p = p.parentElement) {
      if (p.tagName === "DETAILS") p.open = true;
      if (p.getAttribute && p.getAttribute("role") === "tabpanel" && p.hidden) {
        var t = document.getElementById(p.getAttribute("aria-labelledby"));
        if (t) t.click();
      }
    }
    if (el) el.scrollIntoView();
  }
  window.addEventListener("hashchange", openTarget);
  openTarget();

  /* ---------------------------------------------------------- on this page */
  var tocLinks = $$(".toc a");
  if (tocLinks.length && "IntersectionObserver" in window) {
    var heads = tocLinks.map(function (a) { return document.getElementById(a.getAttribute("href").slice(1)); });
    var visible = {};
    var obs = new IntersectionObserver(function (entries) {
      entries.forEach(function (en) { visible[en.target.id] = en.isIntersecting; });
      var current = null;
      for (var i = 0; i < heads.length; i++) {
        if (!heads[i]) continue;
        if (heads[i].getBoundingClientRect().top < window.innerHeight * 0.35) current = heads[i].id;
      }
      if (!current && heads[0]) current = heads[0].id;
      tocLinks.forEach(function (a) { a.classList.toggle("active", a.getAttribute("href") === "#" + current); });
    }, { rootMargin: "0px 0px -60% 0px", threshold: [0, 1] });
    heads.forEach(function (h) { if (h) obs.observe(h); });
  }

  /* ---------------------------------------------------------- search */
  var backdrop = $(".search-backdrop");
  var input = $(".search-input-row input");
  var results = $(".search-results");
  var filters = $(".search-filters");
  var filter = "All";
  var selected = -1;
  var INDEX = window.MERIDIAN_INDEX || [];

  function tabsOf() {
    var seen = ["All"];
    (window.MERIDIAN_INDEX || []).forEach(function (r) { if (seen.indexOf(r.tab) < 0) seen.push(r.tab); });
    return seen;
  }
  function drawFilters() {
    filters.innerHTML = "";
    tabsOf().forEach(function (t) {
      var b = document.createElement("button");
      b.type = "button"; b.textContent = t; b.setAttribute("aria-pressed", t === filter ? "true" : "false");
      b.addEventListener("click", function () { filter = t; drawFilters(); run(); input.focus(); });
      filters.appendChild(b);
    });
  }
  function openSearch() {
    INDEX = window.MERIDIAN_INDEX || [];
    backdrop.hidden = false;
    drawFilters();
    input.focus(); input.select();
    run();
  }
  function closeSearch() { backdrop.hidden = true; }
  $(".search-btn").addEventListener("click", openSearch);
  backdrop.addEventListener("click", function (e) { if (e.target === backdrop) closeSearch(); });
  document.addEventListener("keydown", function (e) {
    var typing = /INPUT|TEXTAREA/.test((document.activeElement || {}).tagName || "");
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") { e.preventDefault(); openSearch(); }
    else if (e.key === "/" && !typing && backdrop.hidden) { e.preventDefault(); openSearch(); }
    else if (e.key === "Escape") {
      if (!backdrop.hidden) closeSearch();
      else if (document.body.classList.contains("nav-open")) setNav(false);
    }
  });

  function escapeHtml(s) {
    return s.replace(/[&<>"]/g, function (c) { return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]; });
  }
  function terms(q) {
    return q.toLowerCase().split(/[^a-z0-9_.:\-\/%]+/).filter(function (t) { return t.length > 1; });
  }
  function mark(text, ts) {
    var out = escapeHtml(text);
    ts.forEach(function (t) {
      var rx = new RegExp("(" + t.replace(/[.*+?^${}()|[\]\\\/]/g, "\\$&") + ")", "gi");
      out = out.replace(rx, "<mark>$1</mark>");
    });
    return out;
  }
  function snippet(text, ts) {
    var low = text.toLowerCase();
    var at = -1;
    for (var i = 0; i < ts.length && at < 0; i++) at = low.indexOf(ts[i]);
    if (at < 0) return text.slice(0, 140) + (text.length > 140 ? "..." : "");
    var start = Math.max(0, at - 50);
    var s = (start > 0 ? "..." : "") + text.slice(start, start + 160);
    return s + (start + 160 < text.length ? "..." : "");
  }
  function score(r, ts) {
    var t = r.t.toLowerCase(), h = (r.h || "").toLowerCase(), x = r.x.toLowerCase();
    var total = 0;
    for (var i = 0; i < ts.length; i++) {
      var w = ts[i], s = 0;
      if (t.indexOf(w) >= 0) s += 6;
      if (h.indexOf(w) >= 0) s += 4;
      if (x.indexOf(w) >= 0) s += 1 + Math.min(3, x.split(w).length - 2) * 0.3;
      if (!s) return 0;
      total += s;
    }
    if (!r.h) total += 1;
    return total;
  }
  function run() {
    var q = input.value.trim();
    var ts = terms(q);
    results.innerHTML = "";
    selected = -1;
    if (!INDEX.length) { results.innerHTML = '<div class="search-empty">The search index did not load.</div>'; return; }
    if (!ts.length) { results.innerHTML = '<div class="search-empty">Type a word: recall, Episodes, setup, MERIDIAN_MEM_INDEX ...</div>'; return; }
    var hits = [];
    INDEX.forEach(function (r) {
      if (filter !== "All" && r.tab !== filter) return;
      var s = score(r, ts);
      if (s > 0) hits.push({ r: r, s: s });
    });
    hits.sort(function (a, b) { return b.s - a.s; });
    hits = hits.slice(0, 30);
    if (!hits.length) { results.innerHTML = '<div class="search-empty">No results for "' + escapeHtml(q) + '".</div>'; return; }
    var groups = {}, order = [];
    hits.forEach(function (h) {
      if (!groups[h.r.p]) { groups[h.r.p] = []; order.push(h.r.p); }
      if (groups[h.r.p].length < 4) groups[h.r.p].push(h);
    });
    order.forEach(function (p) {
      var g = document.createElement("div");
      g.className = "search-group";
      g.textContent = groups[p][0].r.t + "  |  " + groups[p][0].r.tab;
      results.appendChild(g);
      groups[p].forEach(function (h) {
        var a = document.createElement("a");
        a.className = "search-hit";
        a.setAttribute("role", "option");
        a.href = h.r.p + ".html" + (h.r.a ? "#" + h.r.a : "");
        a.innerHTML = '<span class="h">' + mark(h.r.h || h.r.t, ts) + '</span><span class="x">' + mark(snippet(h.r.x, ts), ts) + "</span>";
        a.addEventListener("click", closeSearch);
        results.appendChild(a);
      });
    });
  }
  function move(d) {
    var hits = $$(".search-hit", results);
    if (!hits.length) return;
    selected = (selected + d + hits.length) % hits.length;
    hits.forEach(function (h, i) { h.setAttribute("aria-selected", i === selected ? "true" : "false"); });
    hits[selected].scrollIntoView({ block: "nearest" });
  }
  input.addEventListener("input", run);
  input.addEventListener("keydown", function (e) {
    if (e.key === "ArrowDown") { move(1); e.preventDefault(); }
    if (e.key === "ArrowUp") { move(-1); e.preventDefault(); }
    if (e.key === "Enter") {
      var hits = $$(".search-hit", results);
      var h = hits[selected >= 0 ? selected : 0];
      if (h) { closeSearch(); location.href = h.href; }
    }
  });
})();
