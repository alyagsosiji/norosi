const crypto = require("crypto");
const fs = require("fs");
const http = require("http");
const path = require("path");

const envPort = Number(process.env.PORT);
const nginxPort = Number(process.env.NGINX_PORT);
const defaultAppPort = Number(process.env.DEFAULT_APP_PORT) || 3000;
const PORT =
  Number(process.env.PREVIEW_PORT) ||
  (process.env.NODE_ENV === "production" && Number.isFinite(envPort) && envPort > 0 && envPort !== nginxPort
    ? envPort
    : defaultAppPort);
const HOST = process.env.HOST || "0.0.0.0";
const OWNER_TOKEN = String(process.env.OWNER_DASHBOARD_TOKEN || "").trim();
const ALLOW_OPEN = ["1", "true", "yes"].includes(
  String(process.env.OWNER_DASHBOARD_ALLOW_OPEN || "").trim().toLowerCase()
);
const SECURITY_HEADERS = {
  "X-Content-Type-Options": "nosniff",
  "X-Frame-Options": "SAMEORIGIN",
  "Referrer-Policy": "no-referrer",
  "Content-Security-Policy":
    "default-src 'self'; img-src 'self' https://cdn.discordapp.com data:; style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; font-src 'self' https://fonts.gstatic.com; script-src 'self'; connect-src 'self'; frame-ancestors 'self'",
};
const LOOPBACK_ADDRS = new Set(["127.0.0.1", "::1", "localhost", "::ffff:127.0.0.1"]);

function toSafeNum(val) {
  const n = Number(val);
  return Number.isFinite(n) ? n : 0;
}

function isLoopbackRequest(req) {
  const headers = (req && req.headers) || {};
  const proxyHeaders = new Set([
    "x-forwarded-for",
    "forwarded",
    "cf-connecting-ip",
    "x-real-ip",
    "true-client-ip",
  ]);
  for (const [key, val] of Object.entries(headers)) {
    if (!proxyHeaders.has(String(key || "").trim().toLowerCase())) continue;
    const values = Array.isArray(val) ? val : [val];
    for (const item of values) {
      const raw = String(item || "").trim();
      if (!raw) continue;
      const hops = raw.split(",").map((part) => part.trim().toLowerCase());
      if (!hops.length || hops.some((hop) => !hop || !LOOPBACK_ADDRS.has(hop))) {
        return false;
      }
    }
  }
  const remote = req && req.socket ? req.socket.remoteAddress : "";
  if (!remote) return false;
  return LOOPBACK_ADDRS.has(String(remote).trim().toLowerCase());
}

const ROOT_DIR = __dirname;
const WEB_DIR = path.join(ROOT_DIR, "web");
const DATA_PATH = path.join(ROOT_DIR, "ddays_data.json");
const START_MS = Date.now();

const ASSET_ALLOWLIST = new Map([
  ["styles.css", { type: "text/css; charset=utf-8" }],
  ["app.js", { type: "application/javascript; charset=utf-8" }],
]);

function readJsonSafe(filePath) {
  try {
    if (!fs.existsSync(filePath)) return null;
    const raw = fs.readFileSync(filePath, "utf8");
    const parsed = JSON.parse(raw);
    return parsed && typeof parsed === "object" ? parsed : null;
  } catch (_err) {
    return null;
  }
}

function getKstNowString(date = new Date()) {
  const kst = new Date(date.getTime() + 9 * 60 * 60 * 1000);
  const iso = kst.toISOString();
  return `${iso.slice(0, 10)} ${iso.slice(11, 19)} KST`;
}

function getKstDayKey(daysAgo = 0) {
  const now = new Date();
  const kst = new Date(now.getTime() + 9 * 60 * 60 * 1000 - daysAgo * 86400000);
  return kst.toISOString().slice(0, 10);
}

function buildPreviewDashboardPayload() {
  const db = readJsonSafe(DATA_PATH) || {};
  const ops = db.ops_metrics && typeof db.ops_metrics === "object" ? db.ops_metrics : {};
  const usageMap = ops.usage && typeof ops.usage === "object" ? ops.usage : {};
  const errMap = ops.errors && typeof ops.errors === "object" ? ops.errors : {};
  const usersMap = ops.active_users && typeof ops.active_users === "object" ? ops.active_users : {};
  const attRoot = db.guild_attendance && typeof db.guild_attendance === "object" ? db.guild_attendance : {};
  const togglesRoot = db.guild_feature_toggles && typeof db.guild_feature_toggles === "object" ? db.guild_feature_toggles : {};
  const userProfs = db.user_profiles && typeof db.user_profiles === "object" ? db.user_profiles : {};

  const featureTotals = new Map();
  const activeSet = new Set();
  const dailySeries = [];
  let totalCalls7d = 0;
  let errors7d = 0;

  for (let i = 6; i >= 0; i -= 1) {
    const dayKey = getKstDayKey(i);
    const dayUsage = usageMap[dayKey] && typeof usageMap[dayKey] === "object" ? usageMap[dayKey] : {};
    const dayUsers = Array.isArray(usersMap[dayKey]) ? usersMap[dayKey] : [];
    const dayErr = toSafeNum(errMap[dayKey]);
    let dayCalls = 0;
    for (const [fk, cnt] of Object.entries(dayUsage)) {
      const n = toSafeNum(cnt);
      if (n > 0) {
        dayCalls += n;
        featureTotals.set(fk, (featureTotals.get(fk) || 0) + n);
      }
    }
    for (const uid of dayUsers) activeSet.add(String(uid));
    totalCalls7d += dayCalls;
    errors7d += dayErr;
    dailySeries.push({
      date: dayKey,
      label: dayKey.slice(5).replace("-", "/"),
      calls: dayCalls,
      active_users: dayUsers.length,
      errors: dayErr,
    });
  }

  let topFeatures = Array.from(featureTotals.entries())
    .sort((a, b) => b[1] - a[1])
    .slice(0, 10)
    .map(([name, count]) => ({ name, count }));

  // 로컬 DB에 최근 7일 호출 기록이 없을 때는 프리뷰 데모 지표를 표시합니다.
  let isDemoMetrics = false;
  if (totalCalls7d === 0) {
    isDemoMetrics = true;
    const demoCalls = [42, 68, 55, 91, 84, 112, 76];
    const demoUsers = [9, 14, 12, 19, 17, 23, 16];
    dailySeries.forEach((row, idx) => {
      row.calls = demoCalls[idx];
      row.active_users = demoUsers[idx];
      row.errors = idx === 3 ? 1 : 0;
    });
    totalCalls7d = demoCalls.reduce((a, b) => a + b, 0);
    errors7d = 1;
    topFeatures = [
      { name: "/출석체크", count: 148 },
      { name: "/설정", count: 96 },
      { name: "/랭크", count: 84 },
      { name: "/가챠", count: 67 },
      { name: "/낚시", count: 52 },
      { name: "/모집", count: 38 },
      { name: "/도움말", count: 29 },
      { name: "/건의", count: 14 },
    ];
  }

  const guildIds = new Set([...Object.keys(attRoot), ...Object.keys(togglesRoot)]);
  let guilds = Array.from(guildIds)
    .filter((gid) => /^\d+$/.test(gid))
    .map((gid) => {
      const attObj = attRoot[gid] && typeof attRoot[gid] === "object" ? attRoot[gid] : {};
      const togObj = togglesRoot[gid] && typeof togglesRoot[gid] === "object" ? togglesRoot[gid] : {};
      const disabledCount = Object.values(togObj).filter((v) => v === false).length;
      return {
        id: gid,
        name: `서버 ${gid.slice(-4)} (프리뷰)`,
        member_count: Math.max(Object.keys(attObj).length * 4, 12),
        attendance_users: Object.keys(attObj).length,
        icon_url: "",
        boost_level: 0,
        voice_connected: false,
        disabled_features_count: disabledCount,
      };
    });

  if (!guilds.length) {
    guilds = [
      { id: "100000000000000001", name: "하은이 놀이터 (프리뷰)", member_count: 128, attendance_users: 34, icon_url: "", boost_level: 2, voice_connected: true, disabled_features_count: 0 },
      { id: "100000000000000002", name: "세카이 아카이브 (프리뷰)", member_count: 86, attendance_users: 21, icon_url: "", boost_level: 1, voice_connected: false, disabled_features_count: 2 },
      { id: "100000000000000003", name: "밤하늘 스터디룸 (프리뷰)", member_count: 44, attendance_users: 12, icon_url: "", boost_level: 0, voice_connected: false, disabled_features_count: 1 },
    ];
  }
  guilds.sort((a, b) => b.attendance_users - a.attendance_users || b.member_count - a.member_count);

  let totalCrystals = 0;
  for (const prof of Object.values(userProfs)) {
    if (prof && typeof prof === "object") {
      totalCrystals += toSafeNum(prof.crystals);
    }
  }

  let totalFishGold = 0;
  if (db.fishing_users && typeof db.fishing_users === "object") {
    for (const gMap of Object.values(db.fishing_users)) {
      if (gMap && typeof gMap === "object") {
        for (const fu of Object.values(gMap)) {
          if (fu && typeof fu === "object") totalFishGold += toSafeNum(fu.gold);
        }
      }
    }
  }

  const maint =
    db.settings && db.settings.maintenance_mode && typeof db.settings.maintenance_mode === "object"
      ? {
          enabled: Boolean(db.settings.maintenance_mode.enabled),
          reason: String(db.settings.maintenance_mode.reason || ""),
          eta: String(db.settings.maintenance_mode.eta || ""),
        }
      : { enabled: false, reason: "", eta: "" };

  const recentErrors = Array.isArray(ops.recent_errors)
    ? ops.recent_errors.slice(0, 8).map((item) => ({
        where: String(item.where || "runtime").slice(0, 60),
        err_type: String(item.err_type || "Error").slice(0, 40),
        msg: String(item.msg || "").slice(0, 180),
        count: toSafeNum(item.count || 1),
        last_at: String(item.last_at || "").slice(0, 32),
      }))
    : [];

  return {
    mode: "preview",
    auth_required: Boolean(OWNER_TOKEN),
    realtime: {
      status: maint.enabled ? "maintenance" : "online",
      ready: true,
      latency_ms: 42.3,
      uptime_sec: Math.max(1, Math.floor((Date.now() - START_MS) / 1000)),
      started_at: getKstNowString(new Date(START_MS)),
      loaded_cogs: 18,
      expected_cogs: 18,
      voice_connections: guilds.filter((g) => g.voice_connected).length,
      total_members: guilds.reduce((sum, g) => sum + Number(g.member_count || 0), 0),
      total_attendance_users: guilds.reduce((sum, g) => sum + Number(g.attendance_users || 0), 0),
      bot_name: "norosi",
      bot_avatar_url: "",
      version_sha: "preview",
      version_title: isDemoMetrics ? "모바일·태블릿 반응형 봇 주인 대시보드 (샘플 지표 포함)" : "모바일·태블릿 반응형 봇 주인 대시보드 (로컬 DB 연동)",
      python_version: "3.12",
      discord_py_version: "2.7.1",
      server_time_kst: getKstNowString(),
    },
    usage: {
      total_calls_7d: totalCalls7d,
      today_calls: dailySeries[dailySeries.length - 1].calls,
      active_users_7d: isDemoMetrics ? 38 : activeSet.size,
      today_active_users: dailySeries[dailySeries.length - 1].active_users,
      errors_7d: errors7d,
      today_errors: dailySeries[dailySeries.length - 1].errors,
      daily_series: dailySeries,
      top_features: topFeatures,
    },
    economy: {
      total_users: Object.keys(userProfs).length,
      total_crystals: totalCrystals,
      total_fish_gold: totalFishGold,
      sekai_pulls: 0,
      sekai_players: 0,
      genshin_pulls: 0,
      genshin_players: 0,
      hsr_pulls: 0,
      hsr_players: 0,
    },
    guilds,
    guild_count: guilds.length,
    maintenance: maint,
    snapshots: { count: 0, latest: null },
    recent_errors: recentErrors,
  };
}

function sendFile(res, filePath, contentType) {
  try {
    const content = fs.readFileSync(filePath, "utf8");
    res.writeHead(200, {
      "Content-Type": contentType,
      "Cache-Control": "no-cache",
      ...SECURITY_HEADERS,
    });
    res.end(content);
  } catch (_err) {
    res.writeHead(404, {
      "Content-Type": "text/plain; charset=utf-8",
      ...SECURITY_HEADERS,
    });
    res.end("Not Found");
  }
}

const server = http.createServer((req, res) => {
  const urlPath = String(req.url || "/").split("?")[0];

  if (urlPath === "/health" || urlPath === "/healthz") {
    res.writeHead(200, {
      "Content-Type": "application/json; charset=utf-8",
      ...SECURITY_HEADERS,
    });
    res.end(JSON.stringify({ ok: true, service: "norosi-preview" }));
    return;
  }

  if (urlPath === "/api/owner/dashboard") {
    if (OWNER_TOKEN) {
      const authHdr = String(req.headers.authorization || "").trim();
      let provided = authHdr.toLowerCase().startsWith("bearer ") ? authHdr.slice(7).trim() : "";
      if (!provided) provided = String(req.headers["x-owner-token"] || "").trim();
      const a = Buffer.from(provided, "utf8");
      const b = Buffer.from(OWNER_TOKEN, "utf8");
      if (!provided || a.length !== b.length || !crypto.timingSafeEqual(a, b)) {
        res.writeHead(401, {
          "Content-Type": "application/json; charset=utf-8",
          "Cache-Control": "no-store",
          ...SECURITY_HEADERS,
        });
        res.end(JSON.stringify({ error: "Unauthorized", auth_required: true }));
        return;
      }
    } else if (!ALLOW_OPEN && !isLoopbackRequest(req)) {
      res.writeHead(403, {
        "Content-Type": "application/json; charset=utf-8",
        "Cache-Control": "no-store",
        ...SECURITY_HEADERS,
      });
      res.end(JSON.stringify({ error: "Forbidden: OWNER_DASHBOARD_TOKEN is required for non-local access", auth_required: true }));
      return;
    }
    const payload = buildPreviewDashboardPayload();
    if (payload && payload.snapshots && payload.snapshots.latest && typeof payload.snapshots.latest === "object") {
      delete payload.snapshots.latest.path;
    }
    let body = JSON.stringify(payload);
    for (const envK of ["DISCORD_TOKEN", "OWNER_DASHBOARD_TOKEN", "FIREBASE_AUTH_SECRET", "GITHUB_WEBHOOK_SECRET"]) {
      const secret = String(process.env[envK] || "").trim();
      if (secret && secret.length >= 6) {
        body = body.split(secret).join("[REDACTED]");
      }
    }
    res.writeHead(200, {
      "Content-Type": "application/json; charset=utf-8",
      "Cache-Control": "no-store",
      ...SECURITY_HEADERS,
    });
    res.end(body);
    return;
  }

  if (urlPath === "/cdn") {
    res.writeHead(200, {
      "Content-Type": "text/html; charset=utf-8",
      ...SECURITY_HEADERS,
    });
    res.end("<!doctype html><html lang=\"ko\"><head><meta charset=\"utf-8\"><title>norosi Emote CDN Preview</title></head><body><h1>norosi Emote CDN (Preview)</h1><p><a href=\"/dashboard\">봇 주인 대시보드로 이동</a></p></body></html>");
    return;
  }

  if (urlPath.startsWith("/assets/web/")) {
    const filename = urlPath.slice("/assets/web/".length);
    const meta = ASSET_ALLOWLIST.get(filename);
    if (!meta || filename.includes("/") || filename.includes("\\") || filename.includes("..")) {
      res.writeHead(404, {
        "Content-Type": "text/plain; charset=utf-8",
        ...SECURITY_HEADERS,
      });
      res.end("Not Found");
      return;
    }
    sendFile(res, path.join(WEB_DIR, filename), meta.type);
    return;
  }

  if (urlPath === "/" || urlPath === "/dashboard") {
    sendFile(res, path.join(WEB_DIR, "index.html"), "text/html; charset=utf-8");
    return;
  }

  if (urlPath === "/favicon.ico") {
    res.writeHead(204, { ...SECURITY_HEADERS });
    res.end();
    return;
  }

  res.writeHead(404, {
    "Content-Type": "text/plain; charset=utf-8",
    ...SECURITY_HEADERS,
  });
  res.end("Not Found");
});

if (require.main === module) {
  server.listen(PORT, HOST, () => {
    console.log(`Preview server listening on http://${HOST}:${PORT}`);
  });

  for (const sig of ["SIGINT", "SIGTERM"]) {
    process.on(sig, () => {
      server.close(() => process.exit(0));
    });
  }
}

module.exports = { server, isLoopbackRequest, buildPreviewDashboardPayload, toSafeNum, SECURITY_HEADERS };
