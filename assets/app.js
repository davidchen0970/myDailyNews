/* ============================================================
   每日國際新聞 — 一則一屏閱讀器
   預設視圖是單則全版（報紙文字流），g 切到精簡總覽。
   中英雙語：大標小標走各自語言欄位，缺欄位時明確標示「待補」，
   不以另一語言的內容冒充。
   ============================================================ */
(function () {
  "use strict";

  const DATA = window.NEWS_DATA || { items: [], days: [], continents: [], grades: {} };

  const el = (id) => document.getElementById(id);
  const store = {
    get: (k) => { try { return localStorage.getItem(k); } catch (e) { return null; } },
    set: (k, v) => { try { localStorage.setItem(k, v); } catch (e) { /* 略過 */ } },
  };
  const FOLD_KEY = "nd-rail-fold";   // 側欄分組收合偏好，見下方 renderRail

  // 全文預設展開：讀者來這是為了讀內容，不該每則都要按一次 F。
  // 這個值在 4 個地方會用到（初始狀態、篩選、上下則導覽、點目錄跳轉），
  // 收成一個常數，避免日後要改預設值時漏掉其中某一處而行為不一致。
  const BODY_OPEN = true;

  const S = {
    day: DATA.days.length ? DATA.days[DATA.days.length - 1].day : "",
    lang: store.get("nd-lang") || "zh",
    pos: 0,
    expanded: BODY_OPEN,
    indexMode: false,
    rail: (store.get('nd-rail') || 'on') === 'on',
    fold: loadFold(),
    continents: new Set(),
    grades: new Set(),
    q: "",
  };

  /* -------------------------------------------------- 字串 */

  const T = {
    zh: {
      prev: "上一則", next: "下一則", indexTitle: "當日總覽", railTitle: "當日目錄",
      grpClose: "收合這個分組", grpOpen: "展開這個分組",
      grpSingle: "篩選結果只有一個分組，不需收合",
      methodTitle: "編務說明：時間基準、可信度分級與限制",
      sec: "分區", grade: "可信度", coverage: "同事件報導",
      links: "原始連結", fulltext: "展開全文", collapse: "收合全文",
      lead: "導語", pendingHead: "大標與小標待補", pendingLink: "連結待補",
      pendingTrans: "英文標題待補", timeNote: "來源未標時計，排序以代表值代入",
      cGrade: "本筆為 C 級：內容來自聚合站、二手轉述或未具名通報，引用前應以原始通訊社或官方發布覆核。",
      leadNote: "以下導語為中文，英文版本待補",
      noLink: "尚無通過驗證的連結", blocked: "站方擋爬，連結通常可用",
      srcUnverified: "來源身份待查", srcUnnamed: "未具名來源",
      restricted: "需訂閱或登入，連結有效", unreachable: "本次無法連線確認",
      unknown: "未能確認",
      dropped: (n) => `${n} 條連結已失效並剔除`,
      of: "則",
    },
    en: {
      prev: "Previous", next: "Next", indexTitle: "Day index", railTitle: "Day contents",
      grpClose: "Collapse this group", grpOpen: "Expand this group",
      grpSingle: "Only one group in this list; nothing to collapse",
      methodTitle: "Method: time basis, credibility tiers, limitations",
      sec: "Desk", grade: "Credibility", coverage: "Also covered by",
      links: "Source links", fulltext: "Show full text", collapse: "Hide full text",
      lead: "Lead", pendingHead: "Headline pending", pendingLink: "Links pending",
      pendingTrans: "English headline pending", timeNote: "Source gave no clock time; a stand-in was used for ordering",
      cGrade: "Tier C: drawn from aggregators, second-hand reporting or unnamed officials. Verify against the original wire or agency before citing.",
      leadNote: "Lead below is in Chinese; English version pending",
      noLink: "No link has passed validation yet", blocked: "Site blocks bots; link normally works",
      srcUnverified: "source identity unverified", srcUnnamed: "unnamed source",
      restricted: "Paywall or login required; link is valid",
      unreachable: "Could not be reached during this check",
      unknown: "Unverified",
      dropped: (n) => `${n} link(s) dropped as dead`,
      of: "",
    },
  };
  const t = (k) => (T[S.lang] || T.zh)[k];

  const esc = (s) => String(s == null ? "" : s)
    .replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");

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

  /** 只取時分與時區，供頁首細欄使用 */
  function clock(it) {
    if (!it.has_exact_time) return it.day ? it.day.slice(5) : "—";
    const m = it.time_raw.match(/(\d{1,2}):(\d{2})\s*([A-Z]{2,5})?/);
    return m ? `${m[1].padStart(2, "0")}:${m[2]}${m[3] ? " " + m[3] : ""}` : it.time_raw.slice(11, 16);
  }

  const contOf = (k) => DATA.continents.find((c) => c.key === k) || { name: k, icon: "" };

  /** 語言欄位取值：zh 缺字就退回中文 event，en 缺字保留空值由介面標示待補 */
  function pick(it, base) {
    const v = it[base + "_" + S.lang];
    if (v) return v;
    if (S.lang === "zh") return it[base + "_zh"] || (base === "headline" ? "" : "");
    return "";
  }

  /* -------------------------------------------------- 篩選與排序 */

  function pool() {
    const q = S.q.trim().toLowerCase();
    return DATA.items.filter((it) => {
      if (S.day !== "*" && it.day !== S.day) return false;
      if (S.continents.size && !S.continents.has(it.continent)) return false;
      if (S.grades.size && !S.grades.has(it.grade)) return false;
      if (q) {
        const hay = [it.event, it.headline_zh, it.headline_en, it.deck_zh, it.place,
                     it.sources_raw, it.id, contOf(it.continent).name].join(" ").toLowerCase();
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
    unfoldCurrent();   // 篩選或換日後位置可能落進收起的組，先把它展開
  }

  /* -------------------------------------------------- 單則渲染 */

  function coverageHtml(it) {
    // 對照表存在時走 coverage_named（含中文譯名與查證狀態）；
    // 缺表或缺欄位時退回原本的 coverage 字串清單，不能因為對照表還沒建好就空白的。
    const rows = (it.coverage_named && it.coverage_named.length)
      ? it.coverage_named.slice()
      : (it.coverage || []).map((c) => ({ raw: String(c), zh: "" }));
    const key = (s) => String(s || "").trim().toLowerCase();
    it.links.forEach((l) => {
      if (!rows.some((c) => key(c.raw) === key(l.outlet))) {
        rows.push({ raw: l.outlet, zh: l.outlet_zh || "", verified: l.outlet_verified });
      }
    });
    if (!rows.length) return `<p class="gap-note">${esc(t("noLink"))}</p>`;
    const linkKeys = it.links.map((l) => key(l.outlet)).filter(Boolean);
    return '<div class="coverage">' + rows.map((c) => {
      const hit = linkKeys.some((k) => key(c.raw).includes(k));
      const unverified = c.verified === false ? " unverified" : "";
      // title 保留原始寫法，滑鼠移上去仍可核對來源本名
      return `<span class="cov ${hit ? "yes" : "no"}${unverified}" title="${esc(c.raw)}">`
           + `${esc(srcName(c.zh, c.raw))}</span>`;
    }).join("") + "</div>";
  }

  /** 來源顯示名。有中文譯名就顯示「中文（原文）」，查無譯名時只顯原文。
      保留原文是必要的：讀者要能回頭比對網址，對照表之後更新時也才看得出差異。 */
  function srcName(zh, raw) {
    const a = (zh || "").trim(), b = (raw || "").trim();
    if (a && b && a !== b) return `${a}（${b}）`;
    return a || b || t("srcUnnamed");
  }

  function linksHtml(it) {
    // 「沒找到來源」與「來源連結已失效」是兩件事，必須分開呈現：
    // 後者代表報導確實存在過，只是網址現在連不到，對查證意義不同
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

  function renderStory() {
    const it = list[S.pos];
    if (!it) { el("story").innerHTML = '<p class="gap-note">無符合條件的新聞。</p>'; return; }

    const head = pick(it, "headline");
    const deck = pick(it, "deck");
    const c = contOf(it.continent);

    // 導語是否仍是中文，取決於有沒有英文內文可讀；
    // 有英文大標並不代表導語已經翻好，兩者要分開判斷
    const leadIsZh = S.lang === "en" && !it.body_en;
    const body = (S.lang === "zh" ? it.body_zh : it.body_en) || "";

    let html = `
      <div class="sec-rule">
        <span class="sec-name">${esc(c.name)}</span>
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
    if (it.byline) html += `<p class="byline">${esc(it.byline)}${
      it.published ? "・" + esc(it.published) : ""}</p>`;

    html += `
      <div class="dateline">
        <span><b>${esc(it.place)}</b></span>
        <span class="mono">${esc(it.time_raw)}</span>
        <span class="mono">→ ${esc(fmtUtc(it.sort_iso))}</span>
      </div>
      <div class="lead"><p>${hl(it.event)}</p></div>`;

    if (leadIsZh && S.lang === "en") html += `<p class="ft-note">${esc(t("leadNote"))}</p>`;

    if (body) {
      // 內文一律留在文件裡，收合只改用視覺隱藏。三個理由：
      //   1. 列印時可以把內文強制印出來——原本是條件渲染，
      //      收合狀態下列印會直接少了正文，而 CSS 救不回來（節點不存在）
      //   2. 讀者用瀏覽器搜尋（Ctrl+F）仍找得到內文的字
      //   3. 與側欄收合同一條原則：隱藏不等於從文件抽掉，避免索引與內容錯位
      const paras = body.split(/\n+/).map((p) => `<p>${hl(p)}</p>`).join("");
      html += `<button class="ft-toggle" id="ftBtn"
          aria-expanded="${S.expanded}" aria-controls="ftBody">
          ${esc(t(S.expanded ? "collapse" : "fulltext"))}</button>
        <div class="fulltext${S.expanded ? "" : " folded"}" id="ftBody">${paras}</div>`;
      if (it.body_status) html += `<p class="ft-note">${esc(it.body_status)}</p>`;
    }

    html += `<h3 class="block-label">${esc(t("coverage"))}</h3>${coverageHtml(it)}`
         + `<h3 class="block-label">${esc(t("links"))}</h3>${linksHtml(it)}`
         + `<h3 class="block-label">${esc(t("grade"))}</h3>
            <p class="gap-note">${esc(DATA.grades[it.grade] || "")}</p>`;

    if (!it.has_exact_time) html += `<p class="ft-note">${esc(t("timeNote"))}</p>`;
    if (it.grade === "C") html += `<p class="caveat">${esc(t("cGrade"))}</p>`;

    el("story").innerHTML = html;
    const ft = el("ftBtn");
    if (ft) ft.addEventListener("click", () => { S.expanded = !S.expanded; renderStory(); });

    el("progressText").textContent =
      list.length ? `${S.pos + 1} / ${list.length}` : "0 / 0";
    el("progressFill").style.width =
      (list.length ? ((S.pos + 1) / list.length) * 100 : 0) + "%";
    el("prevBtn").disabled = S.pos <= 0;
    el("nextBtn").disabled = S.pos >= list.length - 1;
  }

  /* -------------------------------------------------- 總覽 */

  function renderIndex() {
    let html = "", lastCont = "";
    list.forEach((it, i) => {
      if (it.continent !== lastCont) {
        lastCont = it.continent;
        const c = contOf(lastCont);
        html += `<h3 class="ix-sec">${esc(c.name)}</h3>`;
      }
      const head = pick(it, "headline") || it.event;
      html += `<div class="ix-row" data-pos="${i}">
        <span class="ix-when">${esc(clock(it))}</span>
        <span class="ix-title ${it.enriched ? "" : "pending"}">${hl(head)}${
          it.enriched ? "" : `<span class="pending-tag">${esc(t("pendingHead"))}</span>`}</span>
        <span class="ix-g ${it.grade}">${it.grade}</span>
      </div>`;
    });
    el("indexBody").innerHTML = html || '<p class="gap-note">無符合條件的新聞。</p>';
  }

  function renderChips() {
    const scoped = DATA.items.filter((i) => S.day === "*" || i.day === S.day);
    el("continentChips").innerHTML = DATA.continents.map((c) =>
      `<button class="fbtn" data-cont="${esc(c.key)}" aria-pressed="${S.continents.has(c.key)}"
        title="${esc(c.scope || "")}">${esc(c.name)}<span class="n">${
        scoped.filter((i) => i.continent === c.key).length}</span></button>`).join("");
    el("gradeChips").innerHTML = Object.keys(DATA.grades).map((g) =>
      `<button class="fbtn" data-grade="${g}" aria-pressed="${S.grades.has(g)}"
        title="${esc(DATA.grades[g])}">${g}<span class="n">${
        scoped.filter((i) => i.grade === g).length}</span></button>`).join("");
  }

  /* -------------------------------------------------- 側欄 */

  /* 分組收合：只記被收起的大洲代碼。清單本身一律完整輸出，
     收合純靠 hidden——data-pos 是導覽共用的索引，抽掉列會跳錯則。 */
  function loadFold() {
    const known = DATA.continents.map((c) => c.key);
    return new Set((store.get(FOLD_KEY) || "").split(",")
      .map((k) => k.trim()).filter((k) => known.includes(k)));
  }

  /** 依大洲固定順序寫回，同一份狀態每次存出的字串才會一致 */
  function saveFold() {
    store.set(FOLD_KEY, DATA.continents.map((c) => c.key)
      .filter((k) => S.fold.has(k)).join(","));
  }

  /** 切換單一洲的收合，並寫回偏好 */
  function toggleFold(key) {
    if (S.fold.has(key)) S.fold.delete(key); else S.fold.add(key);
    saveFold();
    renderRail();
  }

  /** 翻到某一則時展開它所在的分組，否則讀者看不到自己現在的位置 */
  function unfoldCurrent() {
    const it = list[S.pos];
    if (it && S.fold.delete(it.continent)) saveFold();
  }

  function renderRail() {
    // 先數出清單裡實際出現的大洲：篩選到只剩一洲時不提供收合，
    // 否則該組被收起會讓讀者以為篩選出來的內容憑空消失
    const groups = [];
    list.forEach((it) => { if (!groups.includes(it.continent)) groups.push(it.continent); });
    const foldable = groups.length > 1;

    let html = "", lastCont = "";
    list.forEach((it, i) => {
      if (it.continent !== lastCont) {
        if (lastCont) html += "</div>";           // 結掉上一組的列容器
        lastCont = it.continent;
        const c = contOf(lastCont);
        const n = list.filter((x) => x.continent === lastCont).length;
        const open = foldable ? !S.fold.has(lastCont) : true;
        // 標題是按鈕：可 Tab、可 Enter／空白鍵操作，狀態由 aria-expanded 說明
        html += `<button class="grp-label" id="rail-grph-${esc(lastCont)}" data-grp="${esc(lastCont)}"
          aria-expanded="${open}" aria-controls="rail-grpb-${esc(lastCont)}"${foldable ? "" : " disabled"}
          title="${esc(foldable ? (open ? t("grpClose") : t("grpOpen")) : t("grpSingle"))}">
          <span class="gi" aria-hidden="true"></span><span>${esc(c.name)}</span>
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
    el("railBody").innerHTML = html || '<p class="rail-foot">無符合條件的新聞。</p>';
    const done = DATA.items.filter((i) => i.enriched && (S.day === "*" || i.day === S.day)).length;
    const all = DATA.items.filter((i) => S.day === "*" || i.day === S.day).length;

    // 篩選中時側欄會跟著縮小，必須在這裡留一條出路，
    // 否則讀者在單一洲裡按下一則永遠走不出來
    const filtered = S.continents.size || S.grades.size || S.q.trim();
    el("railStat").innerHTML = filtered
      ? `篩選中 ${list.length} / ${all} 則・`
        + `<button id="railClear" class="rail-clear">清除篩選</button>`
      : `${all} 則・已補連結 ${done} / ${all}`;
    const cb = el("railClear");
    if (cb && cb.addEventListener) cb.addEventListener("click", () => {
      S.continents.clear(); S.grades.clear(); S.q = ""; el("q").value = "";
      reflow(false); renderAll();
    });
  }

  /** 讓選取中的條目進入側欄視野；測試替身沒有 scrollIntoView，故做存在判斷 */
  function revealActiveRow() {
    const n = document.getElementById("rail-" + S.pos);
    if (n && typeof n.scrollIntoView === "function") n.scrollIntoView({ block: "nearest" });
  }

  function setRail(on) {
    el("shell").classList.toggle("rail-off", !on);
    S.rail = on;
    store.set("nd-rail", on ? "on" : "off");
    // 陰霾顯示與否完全交給 CSS 媒體查詢，JS 不再碰，
    // 否則桌面上會出現一層蓋住側欄的全覆蓋層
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
    if (S.indexMode) { renderIndex(); el("indexView").hidden = false; el("reader").hidden = true; el("tbr").hidden = true; }
    else { renderStory(); el("indexView").hidden = true; el("reader").hidden = false; el("tbr").hidden = false; }
    const d = DATA.days.find((x) => x.day === S.day);
    el("mhDate").textContent = S.day === "*" ? (T[S.lang].indexTitle) : (S.day || "—");
    el("colophonNote").textContent =
      `${DATA.source_dirs.join(" ・ ")}｜建檔 ${DATA.generated_at}｜`
      + `${DATA.days.length} 日 ${DATA.items.length} 則`;
    document.documentElement.lang = S.lang === "zh" ? "zh-Hant" : "en";
  }

  function go(delta) {
    const n = S.pos + delta;
    if (n < 0 || n >= list.length) return;
    S.pos = n;
    S.expanded = BODY_OPEN;
    unfoldCurrent();
    if (S.indexMode) { renderIndex(); return; }
    renderStory();
    renderRail();
    revealActiveRow();
    window.scrollTo({ top: 0, behavior: "smooth" });
  }

  function setIndex(on) {
    S.indexMode = on;
    el("indexBtn").textContent = on ? (S.lang === "zh" ? "返回閱讀" : "Back to reading")
      : (S.lang === "zh" ? "總覽" : "Index");
    renderAll();
  }

  /* -------------------------------------------------- 繫結 */

  function bind() {
    el("railBtn").addEventListener("click", () => setRail(!S.rail));
    el("railClose").addEventListener("click", () => setRail(false));
    el("railScrim").addEventListener("click", () => setRail(false));
    el("railBody").addEventListener("click", (e) => {
      const r = e.target.closest("[data-pos]");
      if (r) {
        S.pos = Number(r.dataset.pos);
        S.expanded = BODY_OPEN;
        unfoldCurrent();
        if (S.indexMode) setIndex(false); else { renderStory(); renderRail(); }
        if (window.innerWidth < 1041) setRail(false);
        window.scrollTo({ top: 0 });
        return;
      }
      // 分組標題：收合該洲。列容器只是被藏起來，索引與列數都不變
      const g = e.target.closest("[data-grp]");
      if (!g || !g.dataset.grp) return;
      toggleFold(g.dataset.grp);
      // 重繪會換掉整個節點，焦點要還給同一個標題，鍵盤才不會跳回頁首
      const h = el("rail-grph-" + g.dataset.grp);
      if (h && h.focus) h.focus();
    });

    el("prevBtn").addEventListener("click", () => go(-1));
    el("nextBtn").addEventListener("click", () => go(1));
    el("indexBtn").addEventListener("click", () => setIndex(!S.indexMode));

    el("themeBtn").addEventListener("click", () => {
      const next = document.documentElement.dataset.theme === "light" ? "dark" : "light";
      document.documentElement.dataset.theme = next;
      el("themeBtn").textContent = next === "light" ? "紙色" : "夜間";
      store.set("nd-theme", next);
    });

    el("langBtn").addEventListener("click", () => {
      S.lang = S.lang === "zh" ? "en" : "zh";
      document.documentElement.dataset.lang = S.lang;
      store.set("nd-lang", S.lang);
      renderAll();
    });

    el("daySelect").addEventListener("change", (e) => {
      S.day = e.target.value; reflow(false); renderAll(); renderColophon();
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
      S.pos = Number(r.dataset.pos);
      unfoldCurrent();
      setIndex(false);
      window.scrollTo({ top: 0 });
    });

    document.addEventListener("keydown", (e) => {
      if (e.target.tagName === "INPUT" || e.target.tagName === "SELECT") {
        if (e.key === "Escape") e.target.blur();
        return;
      }
      const k = e.key.toLowerCase();
      if (k === "arrowleft" || k === "j") { e.preventDefault(); go(-1); }
      else if (k === "arrowright" || k === "k") { e.preventDefault(); go(1); }
      else if (k === "f") { S.expanded = !S.expanded; renderStory(); }
      else if (k === "g") { setIndex(!S.indexMode); }
      else if (k === "escape" && S.indexMode) { setIndex(false); }
      else if (k === "b") { setRail(!S.rail); }
      else if (k === "l") { el("langBtn").click(); }
      else if (k === "/") { e.preventDefault(); setIndex(true); el("q").focus(); }
      else if (/^[1-6]$/.test(k)) {
        const c = DATA.continents[Number(k) - 1];
        if (c) { S.continents = new Set([c.key]); reflow(false); renderAll(); }
      }
    });
  }

  function renderColophon() {
    const d = DATA.days.find((x) => x.day === S.day) || DATA.days[0];
    if (!d) return;
    el("methodBody").innerHTML = `
      <h4>一分鐘摘要</h4><ul>${(d.summary || []).map((s) => `<li>${esc(s)}</li>`).join("")}</ul>
      <h4>搜集方法與時間基準</h4><ul>${(d.method || []).map((s) => `<li>${esc(s)}</li>`).join("")}</ul>`;
  }

  /* -------------------------------------------------- 啟動 */

  function boot() {
    if (!DATA.items.length) {
      el("story").innerHTML = '<p class="gap-note">尚未產生資料檔，請先執行 '
        + '<code>python3 tools/build_data.py</code></p>';
      return;
    }
    const th = store.get("nd-theme");
    if (th) document.documentElement.dataset.theme = th;
    el("themeBtn").textContent = th === "dark" ? "夜間" : "紙色";
    document.documentElement.dataset.lang = S.lang;

    el("daySelect").innerHTML =
      (DATA.days.length > 1 ? '<option value="*">全部</option>' : "")
      + DATA.days.map((d) => `<option value="${esc(d.day)}">${esc(d.day)}</option>`).join("");
    el("daySelect").value = S.day;

    setRail(S.rail);
    reflow(false);
    bind();
    renderAll();
    renderColophon();
  }

  boot();
})();
