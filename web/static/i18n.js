/* NERP - language switch (English / Arabic). English stays the source language of every
   screen; with Arabic switched on, texts are looked up in the dictionary (i18n_ar.js) and
   anything not translated yet is simply shown in English. The page turns right-to-left.
   The choice is kept per browser (localStorage "nerp_lang"). */
"use strict";
const I18N = (() => {
  let lang = "en";
  try { lang = localStorage.getItem("nerp_lang") || "en"; } catch (e) {}
  const D = window.NERP_AR || {};
  const T = D.t || {}, TC = D.tc || {};
  const on = lang === "ar";
  let MISS = null;                                   // tools/i18n/harvest.js: texts still in English
  try { if (localStorage.getItem("nerp_i18n_harvest")) MISS = window.NERP_I18N_MISSES = new Set(); } catch (e) {}
  const tail = /^(.*?[^\s:.…*])(\s*[:.…*]+\s*)$/;
  function look(k) {
    if (Object.prototype.hasOwnProperty.call(T, k)) return T[k];
    const m = k.match(tail);                          // "Plant:" -> "المصنع:"
    if (m && Object.prototype.hasOwnProperty.call(T, m[1])) return T[m[1]] + m[2];
    const p = k.match(/^\((.*)\)$/);                  // "(all)"
    if (p && Object.prototype.hasOwnProperty.call(T, p[1])) return "(" + T[p[1]] + ")";
    return undefined;
  }
  function t(s) {
    if (!on || typeof s !== "string" || s.length > 400) return s;
    const k = s.trim();
    if (!k || !/[A-Za-z]{2}/.test(k)) return s;
    const v = look(k);
    if (v === undefined) { if (MISS) MISS.add(k); return s; }
    return s.replace(k, v);
  }
  // screen titles by transaction code
  const title = (code, en) => (on && TC[code]) || en;
  function set(l) {
    try { localStorage.setItem("nerp_lang", l); } catch (e) {}
    location.reload();
  }
  if (on) {
    document.documentElement.lang = "ar";
    document.documentElement.dir = "rtl";
  }
  // static texts of the page frame (index.html)
  function frame(root) {
    if (!on) return;
    const w = document.createTreeWalker(root || document.body, NodeFilter.SHOW_TEXT);
    const nodes = [];
    while (w.nextNode()) nodes.push(w.currentNode);
    nodes.forEach(n => { const v = t(n.nodeValue); if (v !== n.nodeValue) n.nodeValue = v; });
    (root || document).querySelectorAll("[title],[placeholder]").forEach(el => {
      if (el.title) el.title = t(el.title);
      if (el.placeholder) el.placeholder = t(el.placeholder);
    });
  }
  return { lang, on, t, title, set, frame, size: () => Object.keys(T).length + Object.keys(TC).length };
})();
