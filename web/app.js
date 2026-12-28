(() => {
  "use strict";

  const TOKEN_KEY = "norosi_owner_dashboard_token";
  const THEME_KEY = "norosi_owner_dashboard_theme";
  const GUILDS_PER_PAGE = 8;

  function safeStorageGet(store, key) {
    try {
      return store.getItem(key) || "";
    } catch (_e) {
      return "";
    }
  }

  function safeStorageSet(store, key, val) {
    try {
      store.setItem(key, val);
    } catch (_e) {
      /* ignore private-mode quota/security errors */
    }
  }

  function safeStorageRemove(store, key) {
    try {
      store.removeItem(key);
    } catch (_e) {
      /* ignore */
    }
  }

  const state = {
    data: null,
    token: safeStorageGet(window.sessionStorage, TOKEN_KEY),
    refreshMs: 30000,
    refreshTimer: null,
    uptimeTimer: null,
    uptimeBaseSec: 0,
    uptimeFetchedAtMs: 0,
    guildPage: 1,
    guildQuery: "",
    guildSort: "attendance",
    commandQuery: "",
    loading: false,
    authBlocked: false,
  };

  const $ = (id) => document.getElementById(id);

  function fmtNum(val) {
    const n = Number(val || 0);
    return Number.isFinite(n) ? n.toLocaleString("ko-KR") : "0";
  }

  function fmtUptime(totalSec) {
    const s = Math.max(0, Math.floor(Number(totalSec || 0)));
    const d = Math.floor(s / 86400);
    const h = Math.floor((s % 86400) / 3600);
    const m = Math.floor((s % 3600) / 60);
    const sec = s % 60;
    if (d > 0) return `${d}일 ${h}시간 ${m}분`;
    if (h > 0) return `${h}시간 ${m}분 ${sec}초`;
    return `${m}분 ${sec}초`;
  }

  function clearEl(el) {
    while (el && el.firstChild) el.removeChild(el.firstChild);
  }

  function makeEl(tag, className, text) {
    const el = document.createElement(tag);
    if (className) el.className = className;
    if (text !== undefined && text !== null) el.textContent = String(text);
    return el;
  }

  let toastTimer = null;
  function showToast(msg) {
    const el = $("toast");
    if (!el) return;
    el.textContent = msg;
    el.hidden = false;
    if (toastTimer) clearTimeout(toastTimer);
    toastTimer = setTimeout(() => {
      el.hidden = true;
    }, 2400);
  }

  /* Theme */
  function applyTheme(theme) {
    const next = theme === "dark" ? "dark" : "light";
    document.documentElement.setAttribute("data-theme", next);
    safeStorageSet(window.localStorage, THEME_KEY, next);
    const icon = $("theme-icon");
    const label = $("theme-label");
    if (icon) icon.textContent = next === "dark" ? "☀️" : "🌙";
    if (label) label.textContent = next === "dark" ? "라이트 모드로 전환" : "다크 모드로 전환";
  }

  function initTheme() {
    const saved = safeStorageGet(window.localStorage, THEME_KEY);
    if (saved === "dark" || saved === "light") {
      applyTheme(saved);
    } else if (window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches) {
      applyTheme("dark");
    } else {
      applyTheme("light");
    }
  }

  /* Drawer navigation */
  function syncSidebarInert() {
    const sb = $("sidebar");
    if (!sb) return;
    const isMobile = window.innerWidth <= 1023;
    const isOpen = sb.classList.contains("is-open");
    sb.inert = isMobile && !isOpen;
  }

  function setSidebarOpen(open, restoreFocus = false) {
    const sb = $("sidebar");
    const bd = $("sidebar-backdrop");
    const btn = $("menu-toggle-btn");
    if (!sb || !bd || !btn) return;
    sb.classList.toggle("is-open", open);
    bd.hidden = !open;
    btn.setAttribute("aria-expanded", String(open));
    document.body.classList.toggle("sidebar-open-lock", open && window.innerWidth <= 1023);
    syncSidebarInert();
    if (open) {
      const closeBtn = $("sidebar-close-btn");
      if (closeBtn) closeBtn.focus();
    } else if (restoreFocus) {
      btn.focus();
    }
  }

  /* Status formatting */
  function getStatusMeta(statusKey) {
    if (statusKey === "online") return { label: "정상 가동", cls: "status-online" };
    if (statusKey === "maintenance") return { label: "점검 모드", cls: "status-maintenance" };
    if (statusKey === "offline") return { label: "오프라인", cls: "status-offline" };
    return { label: "대기 중", cls: "status-standby" };
  }

  function renderRealtime(payload) {
    const rt = payload.realtime || {};
    const usage = payload.usage || {};
    const maint = payload.maintenance || {};
    const snaps = payload.snapshots || {};
    const stMeta = getStatusMeta(rt.status);

    // Mode & Header
    const modeLabel = payload.mode === "preview" ? "로컬 프리뷰 모드" : "실시간 봇 연동";
    $("mode-indicator").textContent = modeLabel;
    $("last-updated").textContent = `마지막 동기화 ${rt.server_time_kst || new Date().toLocaleTimeString("ko-KR")}`;
    $("server-time-kst").textContent = rt.server_time_kst || "—";

    // Sidebar brand
    const botName = rt.bot_name || "norosi";
    $("brand-name").textContent = botName;
    $("mobile-brand-title").textContent = `${botName} 대시보드`;
    $("mobile-status-text").textContent = stMeta.label;
    $("sidebar-status-text").textContent = stMeta.label;
    $("sidebar-status-dot").className = `status-dot ${stMeta.cls}`;
    $("kpi-status-dot").className = `status-dot ${stMeta.cls}`;

    const avImg = $("bot-avatar-img");
    const avFallback = $("bot-avatar-fallback");
    if (rt.bot_avatar_url && String(rt.bot_avatar_url).startsWith("https://cdn.discordapp.com/")) {
      avImg.src = rt.bot_avatar_url;
      avImg.hidden = false;
      avFallback.hidden = true;
    } else {
      avImg.hidden = true;
      avFallback.hidden = false;
      avFallback.textContent = botName.slice(0, 1).toUpperCase();
    }

    $("sidebar-version").textContent = rt.version_sha || "dev";
    $("sidebar-runtime").textContent = `Py ${rt.python_version || "3.12"} · d.py ${rt.discord_py_version || "2.7"}`;

    // Auth button visibility
    $("auth-btn").hidden = !payload.auth_required && !state.token;

    // KPI Cards
    $("kpi-status").textContent = stMeta.label;
    const pingText = typeof rt.latency_ms === "number" ? `핑 ${rt.latency_ms.toFixed(1)} ms` : "핑 측정 대기";
    $("kpi-latency").textContent = pingText;
    $("kpi-guilds").textContent = `${fmtNum(payload.guild_count)}개`;
    $("kpi-members").textContent = `총 멤버 ${fmtNum(rt.total_members)}명`;
    $("kpi-calls-7d").textContent = `${fmtNum(usage.total_calls_7d)}건`;
    $("kpi-active-users").textContent = `활성 유저 ${fmtNum(usage.active_users_7d)}명`;
    $("kpi-errors-7d").textContent = `${fmtNum(usage.errors_7d)}건`;
    $("kpi-cogs").textContent = `모듈 ${fmtNum(rt.loaded_cogs)}/${fmtNum(rt.expected_cogs || 18)} 로드`;

    // Runtime strip
    state.uptimeBaseSec = Number(rt.uptime_sec || 0);
    state.uptimeFetchedAtMs = Date.now();
    $("rt-uptime").textContent = fmtUptime(state.uptimeBaseSec);
    $("rt-started-at").textContent = rt.started_at ? `시작 ${rt.started_at}` : "시작 시각 정보 없음";

    const pingVal = typeof rt.latency_ms === "number" ? rt.latency_ms : null;
    $("rt-ping-value").textContent = pingVal !== null ? `${pingVal.toFixed(1)} ms` : "—";
    const pingBar = $("rt-ping-bar");
    if (pingVal !== null) {
      const pct = Math.max(8, Math.min(100, (pingVal / 300) * 100));
      pingBar.style.width = `${pct}%`;
      pingBar.style.backgroundColor = pingVal < 100 ? "var(--success)" : pingVal < 200 ? "var(--warn)" : "var(--danger)";
    } else {
      pingBar.style.width = "0%";
    }

    $("rt-voice").textContent = `${fmtNum(rt.voice_connections)}곳`;
    $("rt-attendance-total").textContent = `누적 출석 유저 ${fmtNum(rt.total_attendance_users)}명`;
    $("rt-maint").textContent = maint.enabled ? "점검 활성화" : "정상 운영 중";
    const latestSnap = (snaps.latest && (snaps.latest.filename || snaps.latest.name)) ? (snaps.latest.filename || snaps.latest.name) : "없음";
    $("rt-snapshots").textContent = `스냅샷 ${fmtNum(snaps.count)}건 · ${latestSnap}`;

    $("rt-version-sha").textContent = rt.version_sha || "dev";
    $("rt-version-title").textContent = rt.version_title || "최신 운영 빌드";
  }

  /* Usage SVG Chart */
  function renderUsageChart(series) {
    const container = $("usage-chart-container");
    const tooltip = $("chart-tooltip");
    clearEl(container);
    tooltip.hidden = true;

    const list = Array.isArray(series) ? series : [];
    if (!list.length) {
      container.appendChild(makeEl("p", "empty-state", "최근 7일 사용량 데이터가 아직 없습니다."));
      return;
    }

    const svgW = 600;
    const svgH = 230;
    const padL = 58;
    const padR = 16;
    const padT = 18;
    const padB = 34;
    const plotW = svgW - padL - padR;
    const plotH = svgH - padT - padB;

    const maxCalls = Math.max(10, ...list.map((d) => Number(d.calls || 0)));
    const maxUsers = Math.max(5, ...list.map((d) => Number(d.active_users || 0)));

    const ns = "http://www.w3.org/2000/svg";
    const svg = document.createElementNS(ns, "svg");
    svg.setAttribute("viewBox", `0 0 ${svgW} ${svgH}`);
    svg.setAttribute("class", "usage-svg");
    svg.setAttribute("role", "group");
    svg.setAttribute("aria-label", "최근 7일간 명령어 호출 수 및 활성 유저 추이 그래프");

    // Grid lines
    for (let i = 0; i <= 4; i++) {
      const y = padT + (plotH * i) / 4;
      const line = document.createElementNS(ns, "line");
      line.setAttribute("x1", String(padL));
      line.setAttribute("x2", String(svgW - padR));
      line.setAttribute("y1", String(y));
      line.setAttribute("y2", String(y));
      line.setAttribute("class", "chart-grid-line");
      svg.appendChild(line);

      const labelVal = Math.round(maxCalls * (1 - i / 4));
      const t = document.createElementNS(ns, "text");
      t.setAttribute("x", String(padL - 8));
      t.setAttribute("y", String(y + 4));
      t.setAttribute("text-anchor", "end");
      t.setAttribute("class", "chart-axis-text");
      t.textContent = fmtNum(labelVal);
      svg.appendChild(t);
    }

    const stepX = plotW / list.length;
    const barW = Math.min(44, Math.max(18, stepX * 0.48));
    const linePts = [];

    const showTip = (d) => {
      tooltip.textContent = `${d.date} · 호출 ${fmtNum(d.calls)}건 · 활성 유저 ${fmtNum(d.active_users)}명 · 오류 ${fmtNum(d.errors)}건`;
      tooltip.hidden = false;
    };

    list.forEach((d, idx) => {
      const calls = Number(d.calls || 0);
      const users = Number(d.active_users || 0);
      const cx = padL + stepX * idx + stepX / 2;
      const bh = (calls / maxCalls) * plotH;
      const by = padT + plotH - bh;

      const rect = document.createElementNS(ns, "rect");
      rect.setAttribute("x", String(cx - barW / 2));
      rect.setAttribute("y", String(by));
      rect.setAttribute("width", String(barW));
      rect.setAttribute("height", String(Math.max(2, bh)));
      rect.setAttribute("rx", "5");
      rect.setAttribute("class", "chart-bar");
      rect.setAttribute("tabindex", "0");
      rect.setAttribute("aria-label", `${d.date}: 호출 ${calls}건, 활성 유저 ${users}명`);
      rect.addEventListener("mouseenter", () => showTip(d));
      rect.addEventListener("focus", () => showTip(d));
      rect.addEventListener("click", () => showTip(d));
      svg.appendChild(rect);

      const ly = padT + plotH - (users / maxUsers) * plotH;
      linePts.push([cx, ly, d]);

      const xLbl = document.createElementNS(ns, "text");
      xLbl.setAttribute("x", String(cx));
      xLbl.setAttribute("y", String(svgH - 10));
      xLbl.setAttribute("text-anchor", "middle");
      xLbl.setAttribute("class", "chart-axis-text");
      xLbl.textContent = d.label || (d.date || "").slice(5);
      svg.appendChild(xLbl);
    });

    if (linePts.length > 1) {
      const path = document.createElementNS(ns, "path");
      const dAttr = linePts.map((pt, i) => `${i === 0 ? "M" : "L"} ${pt[0].toFixed(1)} ${pt[1].toFixed(1)}`).join(" ");
      path.setAttribute("d", dAttr);
      path.setAttribute("class", "chart-line");
      svg.appendChild(path);
    }

    linePts.forEach(([cx, cy, d]) => {
      const dot = document.createElementNS(ns, "circle");
      dot.setAttribute("cx", String(cx));
      dot.setAttribute("cy", String(cy));
      dot.setAttribute("r", "5");
      dot.setAttribute("class", "chart-dot");
      dot.setAttribute("tabindex", "0");
      dot.setAttribute("aria-label", `${d.date}: 활성 유저 ${d.active_users}명`);
      dot.addEventListener("mouseenter", () => showTip(d));
      dot.addEventListener("focus", () => showTip(d));
      dot.addEventListener("click", () => showTip(d));
      svg.appendChild(dot);
    });

    container.appendChild(svg);
    if (list.length > 0) showTip(list[list.length - 1]);
  }

  function renderTopCommands() {
    const el = $("top-commands-list");
    clearEl(el);
    const usage = (state.data && state.data.usage) || {};
    $("today-usage-summary").textContent = `오늘 호출 ${fmtNum(usage.today_calls)}건 · 활성 ${fmtNum(usage.today_active_users)}명`;

    const allTop = (Array.isArray(usage.top_features) ? usage.top_features : []).map((it, idx) => ({
      ...it,
      _origRank: idx + 1,
    }));
    const q = state.commandQuery.trim().toLowerCase();
    const filtered = q ? allTop.filter((it) => String(it.name || "").toLowerCase().includes(q)) : allTop;

    if (!filtered.length) {
      el.appendChild(makeEl("p", "empty-state", q ? "검색 조건과 일치하는 명령어가 없습니다." : "아직 집계된 명령어 호출 기록이 없습니다."));
      return;
    }

    const total = Math.max(1, allTop.reduce((acc, it) => acc + Number(it.count || 0), 0));
    const maxCnt = Math.max(1, Number(allTop[0].count || 1));

    filtered.forEach((it) => {
      const row = makeEl("div", "cmd-row");
      const meta = makeEl("div", "cmd-meta");
      const left = makeEl("div", "cmd-name-wrap");
      left.appendChild(makeEl("span", "cmd-rank", String(it._origRank).padStart(2, "0")));
      left.appendChild(makeEl("span", "cmd-name", it.name));

      const cnt = Number(it.count || 0);
      const share = ((cnt / total) * 100).toFixed(1);
      const right = makeEl("span", "cmd-count", `${fmtNum(cnt)}회 (${share}%)`);
      meta.appendChild(left);
      meta.appendChild(right);

      const track = makeEl("div", "cmd-bar-track");
      const fill = makeEl("div", "cmd-bar-fill");
      fill.style.width = `${Math.max(4, Math.min(100, (cnt / maxCnt) * 100))}%`;
      track.appendChild(fill);

      row.appendChild(meta);
      row.appendChild(track);
      el.appendChild(row);
    });
  }

  function renderEconomy(payload) {
    const eco = payload.economy || {};
    $("eco-total-users").textContent = `등록 유저 ${fmtNum(eco.total_users)}명`;
    $("eco-crystals").textContent = `${fmtNum(eco.total_crystals)}💎`;
    $("eco-gold").textContent = `${fmtNum(eco.total_fish_gold)}G`;
    $("eco-sekai").textContent = `${fmtNum(eco.sekai_pulls)}회`;
    $("eco-sekai-players").textContent = `참여 ${fmtNum(eco.sekai_players)}명`;
    $("eco-genshin").textContent = `${fmtNum(eco.genshin_pulls)}회`;
    $("eco-genshin-players").textContent = `참여 ${fmtNum(eco.genshin_players)}명`;
    $("eco-hsr").textContent = `${fmtNum(eco.hsr_pulls)}회`;
    $("eco-hsr-players").textContent = `참여 ${fmtNum(eco.hsr_players)}명`;
  }

  /* Guild List */
  function renderGuilds() {
    const tbody = $("guilds-tbody");
    clearEl(tbody);

    const allGuilds = Array.isArray(state.data && state.data.guilds) ? state.data.guilds.slice() : [];
    const q = state.guildQuery.trim().toLowerCase();
    const filtered = q
      ? allGuilds.filter((g) => String(g.name || "").toLowerCase().includes(q) || String(g.id || "").includes(q))
      : allGuilds;

    if (state.guildSort === "members") {
      filtered.sort((a, b) => (b.member_count || 0) - (a.member_count || 0) || String(a.name).localeCompare(String(b.name), "ko"));
    } else if (state.guildSort === "name") {
      filtered.sort((a, b) => String(a.name).localeCompare(String(b.name), "ko"));
    } else {
      filtered.sort((a, b) => (b.attendance_users || 0) - (a.attendance_users || 0) || (b.member_count || 0) - (a.member_count || 0));
    }

    $("guild-count-meta").textContent = q
      ? `검색 결과 ${fmtNum(filtered.length)} / 전체 ${fmtNum(allGuilds.length)}개 서버`
      : `총 ${fmtNum(allGuilds.length)}개 서버`;

    const totalPages = Math.max(1, Math.ceil(filtered.length / GUILDS_PER_PAGE));
    if (state.guildPage > totalPages) state.guildPage = totalPages;
    if (state.guildPage < 1) state.guildPage = 1;

    $("guild-page-info").textContent = `${state.guildPage} / ${totalPages} 페이지`;
    $("guild-prev-btn").disabled = state.guildPage <= 1;
    $("guild-next-btn").disabled = state.guildPage >= totalPages;

    if (!filtered.length) {
      const tr = document.createElement("tr");
      const td = makeEl("td", "empty-cell", q ? "조건에 맞는 서버가 없습니다." : "참여 중인 서버 정보가 없습니다.");
      td.colSpan = 5;
      tr.appendChild(td);
      tbody.appendChild(tr);
      return;
    }

    const slice = filtered.slice((state.guildPage - 1) * GUILDS_PER_PAGE, state.guildPage * GUILDS_PER_PAGE);
    slice.forEach((g) => {
      const tr = document.createElement("tr");

      // Server name & icon
      const tdName = makeEl("td", "guild-main-cell");
      const wrap = makeEl("div", "guild-cell");
      const iconBox = makeEl("span", "guild-icon");
      if (g.icon_url && String(g.icon_url).startsWith("https://cdn.discordapp.com/")) {
        const img = document.createElement("img");
        img.src = g.icon_url;
        img.alt = "";
        img.loading = "lazy";
        img.onerror = () => {
          img.remove();
          iconBox.textContent = String(g.name || "S").slice(0, 1).toUpperCase();
        };
        iconBox.appendChild(img);
      } else {
        iconBox.textContent = String(g.name || "S").slice(0, 1).toUpperCase();
      }
      const info = makeEl("div", "guild-info");
      info.appendChild(makeEl("span", "guild-name", g.name || "이름 없음"));
      info.appendChild(makeEl("span", "guild-id-sub", g.id));
      wrap.appendChild(iconBox);
      wrap.appendChild(info);
      tdName.appendChild(wrap);
      tr.appendChild(tdName);

      // Members
      const tdMem = makeEl("td", "num-col", `${fmtNum(g.member_count)}명`);
      tdMem.setAttribute("data-label", "멤버");
      tr.appendChild(tdMem);

      // Attendance users
      const tdAtt = makeEl("td", "num-col", `${fmtNum(g.attendance_users)}명`);
      tdAtt.setAttribute("data-label", "출석 유저");
      tr.appendChild(tdAtt);

      // Status tags
      const tdState = document.createElement("td");
      tdState.setAttribute("data-label", "음성 · 기능");
      if (g.voice_connected) {
        tdState.appendChild(makeEl("span", "state-tag is-live", "음성 연결 중"));
      }
      if (Number(g.boost_level || 0) > 0) {
        tdState.appendChild(makeEl("span", "state-tag", `부스트 Lv.${g.boost_level}`));
      }
      const disCnt = Number(g.disabled_features_count || 0);
      tdState.appendChild(makeEl("span", "state-tag", disCnt > 0 ? `비활성 ${disCnt}개` : "전체 활성"));
      tr.appendChild(tdState);

      // Copy ID button
      const tdAct = makeEl("td", "action-col");
      tdAct.setAttribute("data-label", "ID 복사");
      const copyBtn = makeEl("button", "btn-secondary btn-sm", "ID 복사");
      copyBtn.type = "button";
      copyBtn.addEventListener("click", async () => {
        const idStr = String(g.id);
        try {
          if (navigator.clipboard && navigator.clipboard.writeText && window.isSecureContext) {
            await navigator.clipboard.writeText(idStr);
            showToast(`서버 ID(${idStr})를 복사했습니다.`);
            return;
          }
          const ta = document.createElement("textarea");
          ta.value = idStr;
          ta.style.position = "fixed";
          ta.style.opacity = "0";
          document.body.appendChild(ta);
          ta.select();
          const copied = document.execCommand && document.execCommand("copy");
          document.body.removeChild(ta);
          showToast(copied ? `서버 ID(${idStr})를 복사했습니다.` : `클립보드 미지원 — 서버 ID: ${idStr}`);
        } catch (_e) {
          showToast(`복사 실패 — 서버 ID: ${idStr}`);
        }
      });
      tdAct.appendChild(copyBtn);
      tr.appendChild(tdAct);

      tbody.appendChild(tr);
    });
  }

  /* Errors */
  function renderErrors(payload) {
    const usage = payload.usage || {};
    $("today-error-meta").textContent = `오늘 오류 ${fmtNum(usage.today_errors)}건`;

    const el = $("errors-list");
    clearEl(el);
    const list = Array.isArray(payload.recent_errors) ? payload.recent_errors : [];
    if (!list.length) {
      el.appendChild(makeEl("div", "healthy-state", "최근 기록된 런타임 오류가 없습니다. 정상 운영 중입니다."));
      return;
    }

    list.forEach((err) => {
      const card = makeEl("div", "error-item");
      const top = makeEl("div", "error-top");
      top.appendChild(makeEl("span", "error-where", `${err.where || "runtime"} (${err.err_type || "Error"})`));
      top.appendChild(makeEl("span", "mono-subtle", `${err.count || 1}회 · ${err.last_at || ""}`));
      card.appendChild(top);
      card.appendChild(makeEl("div", "error-msg", err.msg || "세부 메시지 없음"));
      el.appendChild(card);
    });
  }

  function renderAll(payload) {
    state.data = payload;
    renderRealtime(payload);
    renderUsageChart((payload.usage && payload.usage.daily_series) || []);
    renderTopCommands();
    renderEconomy(payload);
    renderGuilds();
    renderErrors(payload);
  }

  /* Fetch */
  async function loadDashboard({ silent = false } = {}) {
    if (state.loading) return;
    state.loading = true;
    const refreshBtn = $("refresh-btn");
    if (!silent && refreshBtn) refreshBtn.disabled = true;

    const mobileRefreshBtn = $("mobile-refresh-btn");
    if (mobileRefreshBtn && !silent) mobileRefreshBtn.disabled = true;

    const controller = typeof AbortController !== "undefined" ? new AbortController() : null;
    const timeoutId = controller ? setTimeout(() => controller.abort(), 12000) : null;

    try {
      const headers = { Accept: "application/json" };
      if (state.token) headers.Authorization = `Bearer ${state.token}`;
      const fetchOpts = { headers, cache: "no-store" };
      if (controller) fetchOpts.signal = controller.signal;
      const res = await fetch("/api/owner/dashboard", fetchOpts);

      if (res.status === 401 || res.status === 403) {
        state.authBlocked = true;
        state.data = null;
        if (state.refreshTimer) {
          clearInterval(state.refreshTimer);
          state.refreshTimer = null;
        }
        $("auth-panel").hidden = false;
        $("auth-btn").hidden = false;
        const logoutBtn = $("logout-btn");
        if (logoutBtn) logoutBtn.hidden = true;
        $("error-banner").hidden = true;
        if (res.status === 403) {
          $("auth-error").textContent = "외부 접속은 OWNER_DASHBOARD_TOKEN 설정 및 인증이 필요합니다.";
          $("auth-error").hidden = false;
        } else if (state.token) {
          $("auth-error").textContent = "인증 토큰이 올바르지 않습니다. 다시 확인해 주세요.";
          $("auth-error").hidden = false;
        }
        $("mode-indicator").textContent = "인증 대기 중";
        return;
      }

      if (!res.ok) {
        throw new Error(`HTTP ${res.status}`);
      }

      const payload = await res.json();
      state.authBlocked = false;
      $("auth-panel").hidden = true;
      $("auth-error").hidden = true;
      $("error-banner").hidden = true;
      const logoutBtn = $("logout-btn");
      if (logoutBtn) logoutBtn.hidden = !state.token;
      renderAll(payload);
      if (!state.refreshTimer && state.refreshMs > 0) restartAutoRefresh();
    } catch (err) {
      const msg = err && err.name === "AbortError" ? "응답 시간 초과" : (err && err.message) || "네트워크 오류";
      $("error-banner-text").textContent = `대시보드 데이터를 불러오지 못했습니다 (${msg}).`;
      $("error-banner").hidden = false;
    } finally {
      if (timeoutId) clearTimeout(timeoutId);
      state.loading = false;
      if (refreshBtn) refreshBtn.disabled = false;
      if (mobileRefreshBtn) mobileRefreshBtn.disabled = false;
    }
  }

  function restartAutoRefresh() {
    if (state.refreshTimer) clearInterval(state.refreshTimer);
    state.refreshTimer = null;
    if (state.refreshMs > 0 && !state.authBlocked && !document.hidden) {
      state.refreshTimer = setInterval(() => {
        if (!document.hidden && !state.authBlocked) loadDashboard({ silent: true });
      }, state.refreshMs);
    }
  }

  function startUptimeTicker() {
    if (state.uptimeTimer) clearInterval(state.uptimeTimer);
    state.uptimeTimer = setInterval(() => {
      if (!state.data || state.uptimeBaseSec <= 0) return;
      const elapsed = Math.floor((Date.now() - state.uptimeFetchedAtMs) / 1000);
      $("rt-uptime").textContent = fmtUptime(state.uptimeBaseSec + elapsed);
    }, 1000);
  }

  /* Bind Events */
  function bindEvents() {
    $("theme-toggle-btn").addEventListener("click", () => {
      const cur = document.documentElement.getAttribute("data-theme");
      applyTheme(cur === "dark" ? "light" : "dark");
    });

    $("menu-toggle-btn").addEventListener("click", () => {
      const isOpen = $("sidebar").classList.contains("is-open");
      setSidebarOpen(!isOpen, isOpen);
    });
    $("sidebar-close-btn").addEventListener("click", () => setSidebarOpen(false, true));
    $("sidebar-backdrop").addEventListener("click", () => setSidebarOpen(false, true));
    document.addEventListener("keydown", (e) => {
      if (e.key === "Escape" && $("sidebar").classList.contains("is-open")) {
        setSidebarOpen(false, true);
      }
    });
    window.addEventListener("resize", syncSidebarInert);
    document.addEventListener("visibilitychange", () => {
      if (document.hidden) {
        if (state.refreshTimer) {
          clearInterval(state.refreshTimer);
          state.refreshTimer = null;
        }
      } else if (!state.authBlocked) {
        restartAutoRefresh();
      }
    });

    document.querySelectorAll(".nav-link").forEach((link) => {
      link.addEventListener("click", () => {
        document.querySelectorAll(".nav-link").forEach((n) => n.classList.remove("is-active"));
        link.classList.add("is-active");
        if (window.innerWidth <= 1023) setSidebarOpen(false);
      });
    });

    $("refresh-btn").addEventListener("click", () => loadDashboard());
    $("mobile-refresh-btn").addEventListener("click", () => loadDashboard());
    $("retry-btn").addEventListener("click", () => loadDashboard());

    $("refresh-interval-select").addEventListener("change", (e) => {
      state.refreshMs = Number(e.target.value || 0);
      restartAutoRefresh();
    });

    $("auth-btn").addEventListener("click", () => {
      const panel = $("auth-panel");
      panel.hidden = !panel.hidden;
      if (!panel.hidden) $("token-input").focus();
    });

    const logoutBtn = $("logout-btn");
    if (logoutBtn) {
      logoutBtn.addEventListener("click", () => {
        state.token = "";
        state.data = null;
        state.authBlocked = true;
        safeStorageRemove(window.sessionStorage, TOKEN_KEY);
        if (state.refreshTimer) {
          clearInterval(state.refreshTimer);
          state.refreshTimer = null;
        }
        logoutBtn.hidden = true;
        $("auth-panel").hidden = false;
        $("auth-btn").hidden = false;
        $("mode-indicator").textContent = "로그아웃됨";
        showToast("세션 토큰이 삭제되었습니다.");
      });
    }

    $("auth-form").addEventListener("submit", (e) => {
      e.preventDefault();
      const val = $("token-input").value.trim();
      if (!val) return;
      state.token = val;
      state.authBlocked = false;
      safeStorageSet(window.sessionStorage, TOKEN_KEY, val);
      $("token-input").value = "";
      loadDashboard();
    });

    $("command-search-input").addEventListener("input", (e) => {
      state.commandQuery = e.target.value || "";
      renderTopCommands();
    });

    $("guild-search-input").addEventListener("input", (e) => {
      state.guildQuery = e.target.value || "";
      state.guildPage = 1;
      renderGuilds();
    });

    $("guild-sort-select").addEventListener("change", (e) => {
      state.guildSort = e.target.value || "attendance";
      state.guildPage = 1;
      renderGuilds();
    });

    $("guild-prev-btn").addEventListener("click", () => {
      state.guildPage = Math.max(1, state.guildPage - 1);
      renderGuilds();
    });

    $("guild-next-btn").addEventListener("click", () => {
      state.guildPage += 1;
      renderGuilds();
    });
  }

  document.addEventListener("DOMContentLoaded", () => {
    initTheme();
    syncSidebarInert();
    bindEvents();
    loadDashboard();
    restartAutoRefresh();
    startUptimeTicker();
  });
})();
