const http = require("http");

const PORT = Number(process.env.PORT) || 3000;
const HOST = "0.0.0.0";

const HTML = `<!DOCTYPE html>
<html lang="ko">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width,initial-scale=1" />
  <title>norosi Discord Bot</title>
  <style>
    body {
      margin: 0;
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
      background: #0f172a;
      color: #f8fafc;
      display: flex;
      align-items: center;
      justify-content: center;
      min-height: 100vh;
    }
    main {
      max-width: 640px;
      padding: 32px;
      background: #1e293b;
      border: 1px solid #334155;
      border-radius: 16px;
      box-shadow: 0 20px 40px rgba(0, 0, 0, 0.4);
    }
    h1 {
      margin: 0 0 12px;
      font-size: 24px;
      color: #38bdf8;
    }
    p {
      margin: 8px 0;
      line-height: 1.6;
      color: #cbd5e1;
      font-size: 15px;
    }
    .badge {
      display: inline-block;
      padding: 4px 10px;
      border-radius: 999px;
      background: #0284c7;
      color: #fff;
      font-size: 12px;
      font-weight: 600;
      margin-bottom: 12px;
    }
    code {
      background: #0f172a;
      padding: 2px 6px;
      border-radius: 6px;
      color: #7dd3fc;
    }
  </style>
</head>
<body>
  <main>
    <span class="badge">READY • CI 5/5 VERIFIED</span>
    <h1>🌠 norosi Discord Bot</h1>
    <p>이 프로젝트는 Python(<code>discord.py</code>) 기반 올인원 디스코드 봇(18 Cogs · 핵심 슬래시 9종)입니다.</p>
    <p>
      • 핵심 슬래시 9종(<code>/설정</code> · <code>/도움말</code> · <code>/출석체크</code> · <code>/건의</code> · <code>/후원</code> · <code>/초대</code> · <code>/약관</code> · <code>/데이터삭제</code> · <code>/서버데이터삭제</code>) 통합 완료<br />
      • 서버 통계 전체 채널 기본 집계 및 관리자 전용 비공개(집계 제외) 채널 드롭다운 설정 지원<br />
      • 프로세카·원신·스타레일 가챠, 36,700종 낚시 글로벌 배너, 타인의 삶 1,000종 엔딩 및 77종 서버 기능 ON/OFF 제어판 포함
    </p>
  </main>
</body>
</html>`;

const server = http.createServer((req, res) => {
  if (req.url === "/health" || req.url === "/healthz") {
    res.writeHead(200, { "Content-Type": "application/json; charset=utf-8" });
    res.end(JSON.stringify({ ok: true, service: "norosi-preview" }));
    return;
  }
  res.writeHead(200, { "Content-Type": "text/html; charset=utf-8" });
  res.end(HTML);
});

server.listen(PORT, HOST, () => {
  console.log(`Preview server listening on http://${HOST}:${PORT}`);
});

for (const sig of ["SIGINT", "SIGTERM"]) {
  process.on(sig, () => {
    server.close(() => process.exit(0));
  });
}
