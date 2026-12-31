(function () {
  "use strict";

  const DATA = { items: [], days: [], continents: [], grades: {}, disclosure: {},
                 source_dirs: [], generated_at: "", build: {} };
  let MANIFEST = { generated_at: "", days: [] };
  const LOADED_DAYS = new Map();
  const LOADING_DAYS = new Map();

  async function fetchJson(path, options) {
    const response = await fetch(path, options);
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    return response.json();
  }

  function rebuildData() {
    const order = MANIFEST.days.map((entry) => entry.day);
    const payloads = order.map((day) => LOADED_DAYS.get(day)).filter(Boolean);
    const first = payloads[0];
    if (first) {
      DATA.generated_at = MANIFEST.generated_at || first.generated_at || "";
      DATA.source_dirs = first.source_dirs || [];
      DATA.grades = first.grades || {};
      DATA.disclosure = first.disclosure || {};
      DATA.build = first.build || {};
    }
    const continents = [];
    const seen = new Set();
    payloads.forEach((payload) => {
      (payload.continents || []).forEach((continent) => {
        if (seen.has(continent.key)) return;
        seen.add(continent.key);
        continents.push(continent);
      });
    });
    DATA.continents = continents;
    DATA.days = order.map((day) => {
      const payload = LOADED_DAYS.get(day);
      return payload && payload.days && payload.days[0];
    }).filter(Boolean);
    DATA.items = order.flatMap((day) => {
      const payload = LOADED_DAYS.get(day);
      return (payload && payload.items) || [];
    });
  }

  async function loadDay(day) {
    if (LOADED_DAYS.has(day)) { rebuildData(); return; }
    if (LOADING_DAYS.has(day)) { await LOADING_DAYS.get(day); return; }
    const entry = MANIFEST.days.find((item) => item.day === day);
    if (!entry) throw new Error(`找不到日期 ${day}`);
    const version = MANIFEST.generated_at || "";
    const url = "data/days/" + encodeURIComponent(entry.file)
      + (version ? `?v=${encodeURIComponent(version)}` : "");
    const pending = fetchJson(url, { cache: "force-cache" }).then((payload) => {
      LOADED_DAYS.set(day, payload);
      rebuildData();
    }).finally(() => { LOADING_DAYS.delete(day); });
    LOADING_DAYS.set(day, pending);
    await pending;
  }

  async function ensureLoaded(day) {
    if (day === "*") {
      await Promise.all(MANIFEST.days.map((entry) => loadDay(entry.day)));
    } else if (day) {
      await loadDay(day);
    }
  }

  const el = (id) => document.getElementById(id);
  const store = {
    get: (k) => { try { return localStorage.getItem(k); } catch (e) { return null; } },
    set: (k, v) => { try { localStorage.setItem(k, v); } catch (e) {  } },
  };
  const FOLD_KEY = "nd-rail-fold";

  const BODY_OPEN = true;

  const S = {
    day: DATA.days.length ? DATA.days[DATA.days.length - 1].day : "",
    lang: store.get("nd-lang") || "zh",
    pos: 0,
    expanded: BODY_OPEN,
    indexMode: false,

    cover: true,

    rail: (store.get('nd-rail')
           || (window.innerWidth < 1041 ? 'off' : 'on')) === 'on',
    fold: new Set(),
    continents: new Set(),
    grades: new Set(),
    q: "",
  };

  const T = {
    zh: {
      prev: "上一則", next: "下一則", indexTitle: "當日總覽", railTitle: "當日目錄",
      railBtn: "☰ 目錄", siteTitle: "每日國際新聞",
      themePaper: "紙色", themeNight: "夜間",
      statFiltered: (n, all) => `篩選中 ${n} / ${all} 則・`,
      statAll: (all, done) => `${all} 則・已補連結 ${done} / ${all}`,
      clearFilter: "清除篩選", noMatch: "無符合條件的新聞。",
      grpClose: "收合這個分組", grpOpen: "展開這個分組",
      grpSingle: "篩選結果只有一個分組，不需收合",
      methodTitle: "編務說明：時間基準、可信度分級與限制",
      sec: "分區", grade: "可信度", coverage: "同事件報導",
      links: "原始連結", fulltext: "展開全文", collapse: "收合全文",
      lead: "導語", pendingHead: "大標與小標待補", pendingLink: "連結待補",
      pendingTrans: "英文標題待補", timeNote: "來源未標時計，排序以代表值代入",
        tzAssumed: "來源只有時刻、未附時區；此處依慣例以 UTC 呈現，實際當地時間與排序可能不同",
      cGrade: "本筆為 C 級：內容來自聚合站、二手轉述或未具名通報，引用前應以原始通訊社或官方發布覆核。",
      leadNote: "以下導語為中文，英文版本待補",
      noLink: "尚無通過驗證的連結", blocked: "站方擋爬，連結通常可用",
      srcUnverified: "來源身份待查", srcUnnamed: "未具名來源",
      restricted: "需訂閱或登入，連結有效", unreachable: "本次無法連線確認",
      unknown: "未能確認",
      dropped: (n) => `${n} 條連結已失效並剔除`,
      of: "則",

      coverTitle: "一分鐘摘要", coverStart: "從一洲開始讀", coverBtn: "封面",
      summaryEmpty: "本日未提供摘要",
      topicsTitle: "本日跨洲主題", topicsPending: "主題名稱僅有中文",
      nStories: (n) => `${n} 則`,
      boxStart: (name, n) => `從${name}第 1 則開始讀，共 ${n} 則`,
      boxEmpty: "這一天沒有該洲的報導",
      briefPending: "英文摘要待補；以下為中文原文",
      stats: (n, c, done) => `${n} 則・${c} 大洲・已補連結 ${done} / ${n}`,
      newestNote: (day) => `以最近一日（${day}）的摘要呈現`,
      enterFromFirst: "按 → 從第 1 則開始讀",
      enterResume: (n) => `按 → 從第 ${n} 則繼續讀`,
      coverBack: "按 H 隨時回到封面",
      at: (id, n, total) => `目前停在 ${id}・第 ${n} / ${total} 則`,
      resumeBtn: "續讀這一則",
      methodPending: "以下編務說明僅有中文，英文版本待補",
      errataTitle: (n) => `本日修正 ${n} 處`,
      errata: "勘誤", errataEmpty: "原先是空的", errataCleared: "已移除",
      errataProof: "佐證", errataBad: "這則勘誤紀錄格式不完整",
      errataChip: (n) => `已修正 ${n} 處`,
      errataNote: (n) => `這一天的編務另有 ${n} 項全日等級修正，見編務說明`,
      covPending: "待查", estSuffix: "約", noOrder: "無可排序時刻",
    },
    en: {
      prev: "Previous", next: "Next", indexTitle: "Day index", railTitle: "Day contents",
      railBtn: "☰ Contents", siteTitle: "Daily World News",
      themePaper: "Paper", themeNight: "Night",
      statFiltered: (n, all) => `Filtered ${n} / ${all} ・ `,
      statAll: (all, done) => `${all} stories ・ links done for ${done} / ${all}`,
      clearFilter: "Clear filters", noMatch: "No stories match this selection.",
      grpClose: "Collapse this group", grpOpen: "Expand this group",
      grpSingle: "Only one group in this list; nothing to collapse",
      methodTitle: "Method: time basis, credibility tiers, limitations",
      sec: "Desk", grade: "Credibility", coverage: "Also covered by",
      links: "Source links", fulltext: "Show full text", collapse: "Hide full text",
      lead: "Lead", pendingHead: "Headline pending", pendingLink: "Links pending",
      pendingTrans: "English headline pending", timeNote: "Source gave no clock time; a stand-in was used for ordering",
        tzAssumed: "The source gave a clock time but no time zone; it is shown as UTC by convention, so local time and ordering may differ",
      cGrade: "Tier C: drawn from aggregators, second-hand reporting or unnamed officials. Verify against the original wire or agency before citing.",
      leadNote: "Lead below is in Chinese; English version pending",
      noLink: "No link has passed validation yet", blocked: "Site blocks bots; link normally works",
      srcUnverified: "source identity unverified", srcUnnamed: "unnamed source",
      restricted: "Paywall or login required; link is valid",
      unreachable: "Could not be reached during this check",
      unknown: "Unverified",
      dropped: (n) => `${n} link(s) dropped as dead`,
      of: "",
      coverTitle: "The one-minute brief", coverStart: "Start on a continent",
      coverBtn: "Front page", summaryEmpty: "No brief was provided for this day",
      topicsTitle: "Cross-continent themes today", topicsPending: "theme names are Chinese only",
      nStories: (n) => `${n} ${n === 1 ? "story" : "stories"}`,
      boxStart: (name, n) => `Start with the first ${name} story, ${n} in total`,
      boxEmpty: "No stories from this continent today",
      briefPending: "English brief pending; the Chinese original is shown below",
      stats: (n, c, done) => `${n} stories ・ ${c} continents ・ links done for ${done} / ${n}`,
      newestNote: (day) => `Showing the brief for the latest day (${day})`,
      enterFromFirst: "Press → to start with story 1",
      enterResume: (n) => `Press → to continue at story ${n}`,
      coverBack: "Press H to come back to the front page",
      at: (id, n, total) => `You stopped at ${id} ・ story ${n} / ${total}`,
      resumeBtn: "Continue reading",
      methodPending: "The method notes below are Chinese only; English pending",
      errataTitle: (n) => `${n} correction${n === 1 ? "" : "s"} today`,
      errata: "Corrections", errataEmpty: "was empty", errataCleared: "removed",
      errataProof: "proof", errataBad: "This erratum is incomplete",
      errataChip: (n) => `${n} corrected`,
      errataNote: (n) => `${n} day-level correction(s) in the method notes`,
      covPending: "unverified", estSuffix: "approx.", noOrder: "no sortable time",
    },
  };
  const t = (k) => (T[S.lang] || T.zh)[k];

  const themeLabel = () => (document.documentElement.dataset.theme === "dark"
    ? t("themeNight") : t("themePaper"));

  const esc = (s) => String(s == null ? "" : s)
    .replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");

  const disclosure = () => DATA.disclosure || {};

  const disclosureText = (slot) => {
    const one = (disclosure().texts || {})[slot];
    if (!one) return "";
    const line = S.lang === "en" ? one.en : one.zh;
    return typeof line === "string" ? line : "";
  };

  const bylineSlot = (it) => {
    const states = disclosure().byline_states || {};
    return it && it.enriched ? states.enriched : states.plain;
  };

  function renderDisclosure() {
    const mounts = disclosure().mounts || {};
    Object.keys(mounts).forEach((place) => {
      const node = el(mounts[place]);
      if (!node) return;
      const line = disclosureText(place);
      node.hidden = !line;
      node.textContent = line;
    });
  }

  function hl(text) {
    const safe = esc(text);
    const term = S.q.trim();
    if (!term) return safe;
    return safe.replace(new RegExp("(" + term.replace(/[.*+?^${}()|[\]\\]/g, "\\$&") + ")", "gi"),
      "<mark>$1</mark>");
  }

  const host = (u) => { try { return new URL(u).hostname.replace(/^www\./, ""); } catch (e) { return ""; } };

  function fmtUtc(iso) {
    if (!iso) return "—";
    const d = new Date(iso);
    if (isNaN(d)) return "—";
    const p = (n) => String(n).padStart(2, "0");
    return `${d.getUTCFullYear()}-${p(d.getUTCMonth() + 1)}-${p(d.getUTCDate())} `
         + `${p(d.getUTCHours())}:${p(d.getUTCMinutes())} UTC`;
  }

  function clock(it) {
    if (!it.has_exact_time) return it.day ? it.day.slice(5) : "—";
    const m = it.time_raw.match(/(\d{1,2}):(\d{2})\s*([A-Z]{2,5})?/);
    return m ? `${m[1].padStart(2, "0")}:${m[2]}${m[3] ? " " + m[3] : ""}` : it.time_raw.slice(11, 16);
  }

  const hasChinese = (s) => /\p{Script=Han}/u.test(String(s || ""));

  function timeLine(it) {
    if (!it.sort_iso) return `<span class="mono est">${esc(t("noOrder"))}</span>`;
    const est = !!it.precision && it.precision !== "exact";
    return `<span class="mono${est ? " est" : ""}">${est ? "≈" : "→"} ${esc(fmtUtc(it.sort_iso))}`
         + (est ? ` ${esc(t("estSuffix"))}` : "") + "</span>";
  }

  const contOf = (k) => DATA.continents.find((c) => c.key === k) || { name: k, icon: "" };

  const contName = (c) => (S.lang === "en" && c.name_en) ? c.name_en : c.name;

  function dayRecord() {
    const exact = DATA.days.find((x) => x.day === S.day);
    if (exact) return { d: exact, isSubset: false };
    const latest = DATA.days.length ? DATA.days[DATA.days.length - 1] : null;
    return { d: latest, isSubset: DATA.days.length > 1 };
  }

  function pick(it, base) {
    const v = it[base + "_" + S.lang];
    if (v) return v;
    if (S.lang === "zh") return it[base + "_zh"] || (base === "headline" ? "" : "");
    return "";
  }

  function pickDay(d, base) {
    const en = Array.isArray(d && d[base + "_en"]) ? d[base + "_en"] : [];
    const zh = (d && d[base]) || [];
    return S.lang === "en" && en.length
      ? { rows: en, pending: false }
      : { rows: zh, pending: S.lang === "en" && !en.length && zh.length > 0 };
  }

  function pool() {
    const q = S.q.trim().toLowerCase();
    return DATA.items.filter((it) => {
      if (S.day !== "*" && it.day !== S.day) return false;
      if (S.continents.size && !S.continents.has(it.continent)) return false;
      if (S.grades.size && !S.grades.has(it.grade)) return false;
      if (q) {
        const c = contOf(it.continent);
        const hay = [it.event, it.headline_zh, it.headline_en, it.deck_zh, it.place,
                     it.sources_raw, it.id, c.name, c.name_en].join(" ").toLowerCase();
        if (!hay.includes(q)) return false;
      }
      return true;
    }).slice().sort((a, b) => a.id.localeCompare(b.id));
  }

  let list = [];
  function reflow(keepPos) {
    const id = keepPos && list[S.pos] ? list[S.pos].id : (list[S.pos] || {}).id;
    list = pool();
    const at = id ? list.findIndex((x) => x.id === id) : -1;
    S.pos = at >= 0 ? at : 0;
    S.expanded = BODY_OPEN;
    unfoldCurrent();
  }

  const RESUME_KEY = "nd-resume";

  function saveResume() {
    const it = list[S.pos];
    if (!it) return;
    store.set(RESUME_KEY, JSON.stringify({ day: it.day, id: it.id }));
  }

  function readResume() {
    let r = null;
    try { r = JSON.parse(store.get(RESUME_KEY) || "null"); } catch (e) { return null; }
    if (!r || !r.id) return null;
    if (r.day && MANIFEST.days.some((entry) => entry.day === r.day)) S.day = r.day;
    return r;
  }

  function takeResume(resume) {
    if (!resume || !resume.id) return null;
    if (!DATA.items.some((i) => i.id === resume.id)) return null;
    return resume;
  }

  function playEnter(node) {

    if (!node || !node.classList || typeof node.classList.remove !== "function") return;
    node.classList.remove("enter");
    void node.offsetWidth;
    node.classList.add("enter");
  }

  function coverageHtml(it) {

    const rows = (it.coverage_named && it.coverage_named.length)
      ? it.coverage_named.slice()
      : (it.coverage || []).length
        ? (it.coverage || []).map((c) => ({ raw: String(c), zh: "", verified: null }))
        : (it.sources_named || []).slice();
    const key = (s) => String(s || "").trim().toLowerCase();
    it.links.forEach((l) => {
      if (!rows.some((c) => key(c.raw) === key(l.outlet))) {
        rows.push({ raw: l.outlet, zh: l.outlet_zh || "", verified: l.outlet_verified });
      }
    });
    if (!rows.length) return `<p class="gap-note">${esc(t("pendingLink"))}</p>`;
    const linkKeys = it.links.map((l) => key(l.outlet)).filter(Boolean);
    return '<div class="coverage">' + rows.map((c) => {
      const hit = linkKeys.some((k) => key(c.raw).includes(k));
      const unverified = c.verified === false ? " unverified" : "";
      const pending = c.verified === false
        ? ` <span class="cov-pending">${esc(t("covPending"))}</span>` : "";

      return `<span class="cov ${hit ? "yes" : "no"}${unverified}" title="${esc(c.raw)}">`
           + `${esc(srcName(c.zh, c.raw))}${pending}</span>`;
    }).join("") + "</div>";
  }

  function srcName(zh, raw) {
    const a = (zh || "").trim(), b = (raw || "").trim();
    if (a && b && a !== b) return `${a}（${b}）`;
    return a || b || t("srcUnnamed");
  }

  const FIELD_NAMES = {
    headline_zh: ["中文大標", "Chinese headline"],
    headline_en: ["英文大標", "English headline"],
    deck_zh: ["中文小標", "Chinese deck"],
    deck_en: ["英文小標", "English deck"],
    body_zh: ["中文全文", "Chinese full text"],
    body_en: ["英文全文", "English full text"],
    body_status: ["全文出處說明", "full-text sourcing note"],
    event: ["導語", "lead paragraph"],
    coverage: ["跨源報導", "other outlets covering this"],
    links: ["連結", "source links"],
    link_note: ["連結備註", "link note"],
    byline: ["作者", "story byline"],
    published: ["發布時間", "published time"],
    place: ["地點", "story location"],
    time_raw: ["時間戳", "as-reported time"],
    grade: ["可信度分級", "credibility tier"],
    sources: ["來源", "cited outlets"],
    summary: ["當日摘要", "day brief"],
    method: ["搜集方法", "method notes"],
    topics: ["跨洲主題", "cross-continent themes"],
    title: ["當日標題", "day title"],
  };

  const FIELD_FALLBACK = ["其他欄位", "another field"];

  const fieldName = (f) => {
    const pair = FIELD_NAMES[String(f || "").trim()];
    if (pair) return S.lang === "en" ? pair[1] : pair[0];
    return S.lang === "en" ? FIELD_FALLBACK[1] : FIELD_FALLBACK[0];
  };

  const PROOF_URL_RX = /https?:\/\/[^\s<>"'）)、，。；;]+/gi;

  const droppedFrom = (items) => new Set((items || [])
    .flatMap((it) => ((it && it.dropped_links) || []))
    .map((l) => String((l && l.url) || "").trim())
    .filter(Boolean));

  function proofHtml(text, linkCls, textCls, blocked) {
    const raw = String(text || "").trim();
    if (!raw) return "";
    const attr = linkCls ? ` class="${linkCls}"` : "";
    const link = (url) => `<a${attr} href="${esc(url)}" target="_blank" rel="noopener">`
      + `${esc(t("errataProof"))}</a>`;
    const rx = new RegExp(PROOF_URL_RX.source, "gi");
    const segs = [];
    let last = 0;
    let hit;
    while ((hit = rx.exec(raw))) {
      const head = raw.slice(last, hit.index);
      if (head.trim()) segs.push({ txt: head });
      const url = hit[0];
      segs.push(blocked && blocked.has(url) ? { txt: url } : { url });
      last = hit.index + url.length;
    }
    const tail = raw.slice(last);
    if (tail.trim()) segs.push({ txt: tail });
    if (!segs.length) return "";
    if (segs.length === 1 && segs[0].url) return link(segs[0].url);
    return `<span class="${textCls}">`
      + segs.map((s) => (s.url ? link(s.url) : esc(s.txt))).join("") + "</span>";
  }

  function errataOne(e, blocked) {
    const bits = [];
    if (e.at) bits.push(`<span class="er-when mono">${esc(e.at)}</span>`);
    bits.push(`<span class="er-field"${e.field ? ` title="${esc(e.field)}"` : ""}>`
      + `${esc(fieldName(e.field))}</span>`);
    const before = e.before == null ? "" : String(e.before);
    const after = e.after == null ? "" : String(e.after);
    if (!before && !after) {
      bits.push(`<span class="er-bad">${esc(t("errataBad"))}</span>`);
    } else {
      bits.push(before ? `<s>${esc(before)}</s>`
        : `<span class="er-empty">${esc(t("errataEmpty"))}</span>`);
      if (before && after) bits.push('<span class="er-arrow" aria-hidden="true">→</span>');
      bits.push(after ? `<ins>${esc(after)}</ins>`
        : `<span class="er-empty">${esc(t("errataCleared"))}</span>`);
    }
    const reason = String(e.reason || "").trim();
    const evidence = String(e.evidence || "").trim();
    const why = proofHtml(reason, "", "er-why", blocked);
    if (why) bits.push(why);
    const ev = proofHtml(evidence, "er-ev", "er-ev", blocked);
    if (ev) bits.push(ev);
    return bits.join("");
  }

  function errataHtml(entries, blocked) {
    const rows = (entries || []).filter((e) => e && typeof e === "object");
    if (!rows.length) return "";
    return `<div class="errata"><h3 class="block-label">${esc(t("errata"))}`
         + ` <span class="er-n">${esc(t("errataTitle")(rows.length))}</span></h3>`
         + `<ul class="er-list">${rows.map((e) => `<li>${errataOne(e, blocked)}</li>`).join("")}</ul></div>`;
  }

  function linksHtml(it) {

    const dropNote = (it.dropped_links && it.dropped_links.length)
      ? `<p class="gap-note">${esc(t("dropped")(it.dropped_links.length))}：`
        + `${esc(it.dropped_links.map((l) => `${l.outlet}（HTTP ${l.status_code}）`).join("、"))}</p>`
      : "";
    if (!it.links.length) {
      return `<p class="gap-note">${esc(t("noLink"))}`
        + (it.link_note && !(it.dropped_links || []).length ? `・${esc(it.link_note)}` : "")
        + "</p>" + dropNote;
    }
    return '<ul class="links">' + it.links.map((l) => {
      const FLAG = { blocked: t("blocked"), restricted: t("restricted"),
                     unreachable: t("unreachable"), timeout: t("unknown") };
      const flag = FLAG[l.status || "ok"]
        ? `<span class="flag">${esc(FLAG[l.status])}</span>` : "";
      const who = l.outlet_verified === false
        ? `<span class="flag warn">${esc(t("srcUnverified"))}</span>` : "";
      return `<li><a href="${esc(l.url)}" target="_blank" rel="noopener">`
           + `${esc(srcName(l.outlet_zh, l.outlet))}</a>`
           + `<span class="host">${esc(host(l.url))}</span>${flag}${who}</li>`;
    }).join("") + "</ul>" + dropNote;
  }

  function renderStory(enter) {
    const it = list[S.pos];
    if (!it) { el("story").innerHTML = `<p class="gap-note">${esc(t("noMatch"))}</p>`; return; }

    const head = pick(it, "headline");
    const deck = pick(it, "deck");
    const c = contOf(it.continent);

    let lead = it.event;
    let body = (S.lang === "zh" ? it.body_zh : it.body_en) || "";
    if (S.lang === "en") {
      const paras = (it.body_en || "").split(/\n+/)
        .map((p) => p.trim()).filter(Boolean);
      if (paras.length) {
        lead = paras[0];
        body = paras.slice(1).join("\n\n");
      }
    }
    const leadIsZh = hasChinese(lead);

    let html = `
      <div class="sec-rule">
        <span class="sec-name">${esc(contName(c))}</span>
        <span class="sec-id">${esc(it.id)}</span>
        <span class="grade-mark ${it.grade}">${it.grade} 級</span>
        <span class="sec-when">${esc(clock(it))}</span>
      </div>`;

    if (head) html += `<h2 class="headline">${hl(head)}</h2>`;
    else html += `<h2 class="headline" style="font-size:22px;color:var(--ink-3)">${
      it.event.split(/[；;。]/)[0]}</h2><p class="gap-note">${esc(
        S.lang === "en" && !it.headline_zh ? t("pendingHead") :
        S.lang === "en" ? t("pendingTrans") : t("pendingHead"))}</p>`;

    if (deck) html += `<p class="deck">${hl(deck)}</p>`;
    if (it.byline || it.published || disclosureText(bylineSlot(it))) {
      html += `<p class="byline">`
        + (it.byline ? esc(it.byline) : "")
        + (it.byline && it.published ? "・" : "")
        + (it.published ? esc(it.published) : "")
        + `<span class="byline-ai">${esc(disclosureText(bylineSlot(it)))}</span></p>`;
    }

    html += `
      <div class="dateline">
        <span><b>${esc(it.place)}</b></span>
        <span class="mono">${esc(it.time_raw)}</span>
        ${timeLine(it)}
      </div>
      <div class="lead"><p>${hl(lead)}</p></div>`;

    if (S.lang === "en" && leadIsZh) html += `<p class="ft-note">${esc(t("leadNote"))}</p>`;

    if (body) {

      const paras = body.split(/\n+/).map((p) => `<p>${hl(p)}</p>`).join("");
      html += `<button class="ft-toggle" id="ftBtn"
          aria-expanded="${S.expanded}" aria-controls="ftBody">
          ${esc(t(S.expanded ? "collapse" : "fulltext"))}</button>
        <div class="fulltext${S.expanded ? "" : " folded"}" id="ftBody">${paras}</div>`;
      if (it.body_status) html += `<p class="ft-note">${esc(it.body_status)}</p>`;
    }

    html += errataHtml(it.errata, droppedFrom([it]));

    html += `<h3 class="block-label">${esc(t("coverage"))}</h3>${coverageHtml(it)}`
         + `<h3 class="block-label">${esc(t("links"))}</h3>${linksHtml(it)}`
         + `<h3 class="block-label">${esc(t("grade"))}</h3>
            <p class="gap-note">${esc(DATA.grades[it.grade] || "")}</p>`;

    if (!it.has_exact_time) html += `<p class="ft-note">${esc(t("timeNote"))}</p>`;

    if (it.tz_status === "assumed-utc") html += `<p class="ft-note">${esc(t("tzAssumed"))}</p>`;
    if (it.grade === "C") html += `<p class="caveat">${esc(t("cGrade"))}</p>`;

    el("story").innerHTML = html;
    const ft = el("ftBtn");
    if (ft) ft.addEventListener("click", () => { S.expanded = !S.expanded; renderStory(); });
    if (enter) playEnter(el("story"));

    saveResume();

    el("progressText").textContent =
      list.length ? `${S.pos + 1} / ${list.length}` : "0 / 0";
    el("progressFill").style.width =
      (list.length ? ((S.pos + 1) / list.length) * 100 : 0) + "%";
    el("prevBtn").disabled = S.pos <= 0;
    el("nextBtn").disabled = S.pos >= list.length - 1;
  }

  function renderIndex() {
    let html = "", lastCont = "";
    list.forEach((it, i) => {
      if (it.continent !== lastCont) {
        lastCont = it.continent;
        html += `<h3 class="ix-sec">${esc(contName(contOf(lastCont)))}</h3>`;
      }
      const head = pick(it, "headline") || it.event;
      html += `<div class="ix-row" data-pos="${i}">
        <span class="ix-when">${esc(clock(it))}</span>
        <span class="ix-title ${it.enriched ? "" : "pending"}">${hl(head)}${
          it.enriched ? "" : `<span class="pending-tag">${esc(t("pendingHead"))}</span>`}${
          (it.errata || []).length
            ? `<span class="errata-chip">${esc(t("errataChip")((it.errata || []).length))}</span>`
            : ""}</span>
        <span class="ix-g ${it.grade}">${it.grade}</span>
      </div>`;
    });
    el("indexBody").innerHTML = html || `<p class="gap-note">${esc(t("noMatch"))}</p>`;
  }

  function renderChips() {
    const scoped = DATA.items.filter((i) => S.day === "*" || i.day === S.day);
    el("continentChips").innerHTML = DATA.continents.map((c) =>
      `<button class="fbtn" data-cont="${esc(c.key)}" aria-pressed="${S.continents.has(c.key)}"
        title="${esc(c.scope || "")}">${esc(contName(c))}<span class="n">${
        scoped.filter((i) => i.continent === c.key).length}</span></button>`).join("");
    el("gradeChips").innerHTML = Object.keys(DATA.grades).map((g) =>
      `<button class="fbtn" data-grade="${g}" aria-pressed="${S.grades.has(g)}"
        title="${esc(DATA.grades[g])}">${g}<span class="n">${
        scoped.filter((i) => i.grade === g).length}</span></button>`).join("");
  }

  const coverScope = () => DATA.items
    .filter((it) => S.day === "*" || it.day === S.day)
    .slice().sort((a, b) => a.id.localeCompare(b.id));

  function renderCover() {
    const rec = dayRecord();
    const d = rec.d || {};
    const rows = coverScope();
    const done = rows.filter((i) => i.enriched).length;
    const conts = DATA.continents.filter((c) => rows.some((i) => i.continent === c.key));

    el("cvEyebrow").innerHTML = `<b>${esc(S.lang === "en" && d.title_en ? d.title_en : (d.title || S.day || "—"))}</b>`
      + (rec.isSubset ? `<i>${esc(t("newestNote")(d.day))}</i>` : "");

    const cur = list[S.pos];
    el("cvWhere").innerHTML = esc(t("stats")(rows.length, conts.length, done))
      + (cur && S.pos > 0
        ? `・<span class="cv-at">${esc(t("at")(cur.id, S.pos + 1, list.length))}</span>`
          + ` <button id="cvResume" class="cv-resume">${esc(t("resumeBtn"))}</button>`
        : "");
    const rb = el("cvResume");
    if (rb && rb.addEventListener) {
      rb.addEventListener("click", () => { setCover(false); revealActiveRow(); });
    }

    const brief = pickDay(d, "summary");
    el("cvNote").hidden = !brief.pending;
    if (brief.pending) el("cvNote").textContent = t("briefPending");
    el("cvBrief").innerHTML = brief.rows.length
      ? brief.rows.map((s, i) =>
        `<li class="${i === 0 ? "lead" : ""}"><span class="cv-n" aria-hidden="true">${
          String(i + 1).padStart(2, "0")}</span><p>${esc(s)}</p></li>`).join("")
      : `<li class="cv-brief-empty"><p>${esc(t("summaryEmpty"))}</p></li>`;

    const topics = d.topics || [];
    el("cvTopicsLabel").hidden = !topics.length;
    el("cvTopicsLabel").textContent = t("topicsTitle")
      + (S.lang === "en" ? `（${t("topicsPending")}）` : "");
    el("cvTopics").hidden = !topics.length;
    el("cvTopics").innerHTML = topics.map((x) =>
      `<li>${esc(x.name)}<span class="n">${esc(t("nStories")(x.count))}</span></li>`).join("");

    el("cvGrid").innerHTML = conts.map((c) => {
      const mine = rows.filter((i) => i.continent === c.key);
      const first = mine[0];
      const g = ["A", "B", "C"].map((k) =>
        `<i class="g${k}">${k} ${mine.filter((i) => i.grade === k).length}</i>`).join("");
      const head = first ? (pick(first, "headline") || first.event) : "";

      const tip = c.scope ? `${contName(c)}・${c.scope}` : contName(c);

      return `<button class="cv-box" data-entry="${esc(c.key)}" title="${esc(tip)}"
        aria-label="${esc(t("boxStart")(contName(c), mine.length))}">
        <span class="cvx-head"><span class="cvx-icon" aria-hidden="true">${
          c.icon}</span><span class="cvx-name">${esc(contName(c))}</span>
          <span class="cvx-n">${esc(t("nStories")(mine.length))}</span></span>
        <span class="cvx-first">${head ? hl(head) : esc(t("boxEmpty"))}</span>
        <span class="cvx-g">${g}</span></button>`;
    }).join("");

    const dayErr = (d.errata || []).length;
    const totalErr = typeof d.errata_count === "number" && !rec.isSubset
      ? d.errata_count
      : rows.reduce((n, i) => n + ((i.errata || []).length), 0) + dayErr;
    const ce = el("cvErrata");
    ce.hidden = totalErr === 0;
    ce.innerHTML = totalErr
      ? `${esc(t("errata"))}・${esc(t("errataTitle")(totalErr))}`
        + (dayErr ? `・${esc(t("errataNote")(dayErr))}` : "")
      : "";

    el("cvHint").textContent = (S.pos > 0 ? t("enterResume")(S.pos + 1) : t("enterFromFirst"))
      + "・" + t("coverBack");
  }

  function startContinent(key) {
    S.continents.clear(); S.grades.clear(); S.q = ""; el("q").value = "";
    reflow(false);
    const at = list.findIndex((i) => i.continent === key);
    if (at < 0) { renderAll(); return; }
    jumpTo(at);
  }

  function loadFold() {
    const known = DATA.continents.map((c) => c.key);
    return new Set((store.get(FOLD_KEY) || "").split(",")
      .map((k) => k.trim()).filter((k) => known.includes(k)));
  }

  function saveFold() {
    store.set(FOLD_KEY, DATA.continents.map((c) => c.key)
      .filter((k) => S.fold.has(k)).join(","));
  }

  function toggleFold(key) {
    if (S.fold.has(key)) S.fold.delete(key); else S.fold.add(key);
    saveFold();
    renderRail();
  }

  function unfoldCurrent() {
    const it = list[S.pos];
    if (it && S.fold.delete(it.continent)) saveFold();
  }

  function renderRail() {

    const groups = [];
    list.forEach((it) => { if (!groups.includes(it.continent)) groups.push(it.continent); });
    const foldable = groups.length > 1;

    let html = "", lastCont = "";
    list.forEach((it, i) => {
      if (it.continent !== lastCont) {
        if (lastCont) html += "</div>";
        lastCont = it.continent;
        const c = contOf(lastCont);
        const n = list.filter((x) => x.continent === lastCont).length;
        const open = foldable ? !S.fold.has(lastCont) : true;

        html += `<button class="grp-label" id="rail-grph-${esc(lastCont)}" data-grp="${esc(lastCont)}"
          aria-expanded="${open}" aria-controls="rail-grpb-${esc(lastCont)}"${foldable ? "" : " disabled"}
          title="${esc(foldable ? (open ? t("grpClose") : t("grpOpen")) : t("grpSingle"))}">
          <span class="gi" aria-hidden="true"></span><span>${esc(contName(c))}</span>
          <span class="gn">${n}</span></button>
          <div class="rail-grp" id="rail-grpb-${esc(lastCont)}" role="group"
          aria-labelledby="rail-grph-${esc(lastCont)}"${open ? "" : " hidden"}>`;
      }
      const head = pick(it, "headline") || it.event;
      html += `<button class="rail-row" id="rail-${i}" data-pos="${i}"
        aria-current="${i === S.pos}">
        <span class="rr-when">${esc(clock(it))}</span>
        <span class="rr-t ${it.enriched ? "" : "pending"}">${hl(head)}</span>
      </button>`;
    });
    if (groups.length) html += "</div>";
    el("railBody").innerHTML = html || `<p class="rail-foot">${esc(t("noMatch"))}</p>`;
    const done = DATA.items.filter((i) => i.enriched && (S.day === "*" || i.day === S.day)).length;
    const all = DATA.items.filter((i) => S.day === "*" || i.day === S.day).length;

    const filtered = S.continents.size || S.grades.size || S.q.trim();
    el("railStat").innerHTML = filtered
      ? `${esc(t("statFiltered")(list.length, all))}`
        + `<button id="railClear" class="rail-clear">${esc(t("clearFilter"))}</button>`
      : esc(t("statAll")(all, done));
    const cb = el("railClear");
    if (cb && cb.addEventListener) cb.addEventListener("click", () => {
      S.continents.clear(); S.grades.clear(); S.q = ""; el("q").value = "";
      reflow(false); renderAll();
    });
  }

  function reduceMotion() {
    return !!(window.matchMedia
      && window.matchMedia("(prefers-reduced-motion: reduce)").matches);
  }

  function revealActiveRow() {
    const n = document.getElementById("rail-" + S.pos);
    if (n && typeof n.scrollIntoView === "function") {
      n.scrollIntoView({ block: "nearest", behavior: reduceMotion() ? "auto" : "smooth" });
    }
  }

  function setRail(on) {
    el("shell").classList.toggle("rail-off", !on);
    S.rail = on;
    store.set("nd-rail", on ? "on" : "off");

  }

  function syncViews() {
    const reading = !S.cover && !S.indexMode;
    const onCover = S.cover && !S.indexMode;
    el("cover").hidden = !onCover;
    el("reader").hidden = !reading;
    el("tbr").hidden = !reading;
    el("indexView").hidden = !S.indexMode;
    if (el("coverBtn").classList) el("coverBtn").classList.toggle("on", onCover);

    const zh = S.lang === "zh";
    el("indexBtn").textContent = S.indexMode ? (zh ? "返回閱讀" : "Back to reading")
      : (zh ? "總覽" : "Index");
  }

  function setCover(on) {
    const changed = S.cover !== on;
    S.cover = on;
    if (on) {
      S.indexMode = false;

      renderCover();
    }
    syncViews();

    if (changed && !on) playEnter(el("story"));
  }

  function applyI18n() {
    document.querySelectorAll?.("[data-i18n]")?.forEach?.((n) => {
      const key = n.getAttribute ? n.getAttribute("data-i18n") : n.dataset.i18n;
      if (key && T[S.lang][key]) n.textContent = T[S.lang][key];
    });
  }

  function renderAll() {
    renderChips();
    renderRail();
    applyI18n();
    if (S.cover && !S.indexMode) renderCover();
    if (S.indexMode) renderIndex();

    renderStory();
    syncViews();
    renderDisclosure();
    el("themeBtn").textContent = themeLabel();
    el("mhDate").textContent = S.day === "*" ? (T[S.lang].indexTitle) : (S.day || "—");
    const totalDays = MANIFEST.days.length;
    const totalItems = MANIFEST.days.reduce((n, entry) => n + Number(entry.items || 0), 0);
    el("colophonNote").textContent =
      `${DATA.source_dirs.join(" ・ ")}｜建檔 ${DATA.generated_at}｜`
      + `${totalDays} 日 ${totalItems} 則`;
    document.documentElement.lang = S.lang === "zh" ? "zh-Hant" : "en";
  }

  function go(delta) {

    if (S.cover && !S.indexMode) { setCover(false); revealActiveRow(); return; }
    const n = S.pos + delta;
    if (n < 0 || n >= list.length) return;
    S.pos = n;
    S.expanded = BODY_OPEN;
    unfoldCurrent();
    if (S.indexMode) { renderIndex(); return; }
    renderStory(true);
    renderRail();
    revealActiveRow();
    window.scrollTo({ top: 0, behavior: reduceMotion() ? "auto" : "smooth" });
  }

  function setIndex(on) {
    S.indexMode = on;
    if (on) S.cover = false;
    renderAll();
  }

  function jumpTo(pos) {
    S.pos = pos;
    S.expanded = BODY_OPEN;
    unfoldCurrent();
    if (S.indexMode) { setIndex(false); playEnter(el("story")); }
    else { setCover(false); renderStory(true); renderRail(); }
    revealActiveRow();
    if (window.innerWidth < 1041) setRail(false);
    window.scrollTo({ top: 0, behavior: reduceMotion() ? "auto" : "smooth" });
  }

  function bind() {
    el("railBtn").addEventListener("click", () => setRail(!S.rail));
    el("railClose").addEventListener("click", () => setRail(false));
    el("railScrim").addEventListener("click", () => setRail(false));
    el("railBody").addEventListener("click", (e) => {
      const r = e.target.closest("[data-pos]");
      if (r) { jumpTo(Number(r.dataset.pos)); return; }

      const g = e.target.closest("[data-grp]");
      if (!g || !g.dataset.grp) return;
      toggleFold(g.dataset.grp);

      const h = el("rail-grph-" + g.dataset.grp);
      if (h && h.focus) h.focus();
    });

    el("prevBtn").addEventListener("click", () => go(-1));
    el("nextBtn").addEventListener("click", () => go(1));
    el("indexBtn").addEventListener("click", () => setIndex(!S.indexMode));
    el("coverBtn").addEventListener("click", () => setCover(!S.cover));

    el("cvGrid").addEventListener("click", (e) => {
      const b = e.target.closest("[data-entry]");
      if (b && b.dataset.entry) startContinent(b.dataset.entry);
    });

    el("themeBtn").addEventListener("click", () => {
      document.documentElement.dataset.theme
        = document.documentElement.dataset.theme === "light" ? "dark" : "light";
      el("themeBtn").textContent = themeLabel();
      store.set("nd-theme", document.documentElement.dataset.theme);
    });

    el("langBtn").addEventListener("click", () => {
      S.lang = S.lang === "zh" ? "en" : "zh";
      document.documentElement.dataset.lang = S.lang;
      store.set("nd-lang", S.lang);
      renderAll();
    });

    el("daySelect").addEventListener("change", async (e) => {
      const nextDay = e.target.value;
      el("daySelect").disabled = true;
      try {
        await ensureLoaded(nextDay);
        S.day = nextDay;
        reflow(false);
        S.cover = true;
        renderAll(); renderColophon();
      } finally {
        el("daySelect").disabled = false;
      }
    });

    el("q").addEventListener("input", (e) => { S.q = e.target.value; reflow(false); renderIndex(); });

    el("continentChips").addEventListener("click", (e) => {
      const b = e.target.closest("[data-cont]"); if (!b) return;
      const k = b.dataset.cont;
      S.continents.has(k) ? S.continents.delete(k) : S.continents.add(k);
      reflow(false); renderAll();
    });

    el("gradeChips").addEventListener("click", (e) => {
      const b = e.target.closest("[data-grade]"); if (!b) return;
      const k = b.dataset.grade;
      S.grades.has(k) ? S.grades.delete(k) : S.grades.add(k);
      reflow(false); renderAll();
    });

    el("indexBody").addEventListener("click", (e) => {
      const r = e.target.closest("[data-pos]");
      if (!r) return;
      jumpTo(Number(r.dataset.pos));
    });

    document.addEventListener("keydown", (e) => {
      if (e.target.tagName === "INPUT" || e.target.tagName === "SELECT") {
        if (e.key === "Escape") e.target.blur();
        return;
      }
      const k = e.key.toLowerCase();
      if (k === "arrowleft" || k === "j") { e.preventDefault(); go(-1); }
      else if (k === "arrowright" || k === "k") { e.preventDefault(); go(1); }
      else if (k === "f") {

        if (S.cover && !S.indexMode) { setCover(false); revealActiveRow(); }
        else { S.expanded = !S.expanded; renderStory(); }
      }
      else if (k === "g") { setIndex(!S.indexMode); }
      else if (k === "h") { setCover(!S.cover); }
      else if (k === "escape" && S.indexMode) { setIndex(false); }
      else if (k === "b") { setRail(!S.rail); }
      else if (k === "l") { el("langBtn").click(); }
      else if (k === "/") { e.preventDefault(); setIndex(true); el("q").focus(); }
      else if (/^[1-6]$/.test(k)) {
        const c = DATA.continents[Number(k) - 1];
        if (c) {
          S.continents = new Set([c.key]); reflow(false);
          setCover(false); renderAll(); revealActiveRow();
        }
      }
    });
  }

  function renderColophon() {
    const rec = dayRecord();
    const d = rec.d;
    if (!d) return;
    const m = pickDay(d, "method");
    el("methodBody").innerHTML = `
      <h4>${esc(t("methodTitle"))}</h4>
      ${rec.isSubset ? `<p class="ft-note">${esc(t("newestNote")(d.day))}</p>` : ""}
      ${m.pending ? `<p class="ft-note">${esc(t("methodPending"))}</p>` : ""}
      <ul>${m.rows.map((s) => `<li>${esc(s)}</li>`).join("")}</ul>
      ${errataHtml(d.errata, droppedFrom(d.items))}`;
  }

  async function boot() {
    const th = store.get("nd-theme");
    if (th) document.documentElement.dataset.theme = th;
    el("themeBtn").textContent = themeLabel();
    document.documentElement.dataset.lang = S.lang;
    try {
      MANIFEST = await fetchJson("data/days/index.json", { cache: "no-store" });
      if (!MANIFEST || !Array.isArray(MANIFEST.days) || !MANIFEST.days.length) {
        throw new Error("empty manifest");
      }
      S.day = MANIFEST.days[MANIFEST.days.length - 1].day;
      const resume = readResume();
      await loadDay(S.day);
      S.fold = loadFold();

      el("daySelect").innerHTML =
        (MANIFEST.days.length > 1 ? '<option value="*">全部</option>' : "")
        + MANIFEST.days.map((d) => `<option value="${esc(d.day)}">${esc(d.day)}</option>`).join("");
      el("daySelect").value = S.day;

      setRail(S.rail);
      reflow(false);

      const activeResume = takeResume(resume);
      if (activeResume) {
        const at = list.findIndex((i) => i.id === activeResume.id);
        if (at >= 0) { S.pos = at; unfoldCurrent(); }
      }
      bind();
      renderAll();
      renderColophon();
      if (S.pos > 0) revealActiveRow();
    } catch (err) {
      el("story").innerHTML = '<p class="gap-note">尚未產生資料檔，請先執行 '
        + '<code>python3 tools/build_data.py</code></p>';
    }
  }

  boot();
})();
