import os
import re
import sys
import copy
import math
import time
import hmac
import signal
import socket
import hashlib
import logging
import asyncio
import datetime
import threading
import traceback
import aiohttp
import discord
from discord.ext import commands, tasks

# 진입점 실행 시 `import bot`이 봇을 중복 생성하지 않도록 현재 모듈을 등록
if __name__ == "__main__":
    sys.modules.setdefault("bot", sys.modules[__name__])
from discord import app_commands
from typing import Optional, Any
from collections import OrderedDict, deque
from aiohttp import web
import importlib
import core


def _sync_extension_parent_attr(ext_name: str) -> None:
    if "." not in str(ext_name or ""):
        return
    parent_name, child_name = ext_name.rsplit(".", 1)
    parent_mod = sys.modules.get(parent_name)
    child_mod = sys.modules.get(ext_name)
    if parent_mod is not None and child_mod is not None:
        try:
            setattr(parent_mod, child_name, child_mod)
        except Exception:
            pass


# ==========================================
# 🖥️ VM 서버 터미널(stdout / stderr / logging) 실시간 디스코드 채널 브릿지
# ==========================================
ANSI_ESCAPE_RE = re.compile(r'\x1B(?:[@-Z\\-_]|\[[0-?]*[ -/]*[@-~])')

_LEGACY_PREFIX_VIEW_MAP = {
    "countdown:": "CountdownCardView",
    "link_preview:": "LinkCleanupView",
    "raid_defense:": "RaidAlertControlView",
    "relay_novel:": "RelayNovelView",
    "temp_voice:": "TempVoiceControlView",
}


class TerminalStreamTee:
    """VM 터미널(systemd journal) 출력을 유지하면서 동시에 디스코드 로그 큐로 전달하는 스트림 래퍼"""
    def __init__(self, original_stream, log_queue: asyncio.Queue, loop: asyncio.AbstractEventLoop, is_stderr: bool = False):
        self.original_stream = original_stream
        self.log_queue = log_queue
        self.loop = loop
        self.is_stderr = is_stderr
        self._line_buf = ""
        self._buf_lock = threading.Lock()

    def write(self, message: str):
        try:
            self.original_stream.write(message)
            self.original_stream.flush()
        except Exception:
            pass

        if not message:
            return

        # 무한 루프 및 레이트 리밋 피드백 방지: 디스코드 HTTP 전송 자체 로그나 게이트웨이 메시지, 레이트 리밋 등은 채널 전송 제외
        lower_msg = message.lower()
        if any(ign in lower_msg for ign in ("[terminallogger]", "discord.http", "discord.gateway", "discord.webhook", "rate limit", "rate limited", "429")):
            return

        try:
            clean_text = ""
            with self._buf_lock:
                self._line_buf += message
                if "\n" in self._line_buf or len(self._line_buf) > 500:
                    clean_text = core.redact_secrets(ANSI_ESCAPE_RE.sub("", self._line_buf))
                    self._line_buf = ""
            if clean_text.strip():
                prefix = "⚠️ [STDERR] " if self.is_stderr and "Traceback" in clean_text else ""
                self.loop.call_soon_threadsafe(self._safe_put, prefix + clean_text)
        except Exception:
            pass

    def _safe_put(self, item: str):
        try:
            append_recent_terminal_log(item)
            if self.log_queue.qsize() < 500:
                self.log_queue.put_nowait(item)
        except Exception:
            pass

    def flush(self):
        try:
            self.original_stream.flush()
        except Exception:
            pass

    def isatty(self):
        return getattr(self.original_stream, "isatty", lambda: False)()

    def fileno(self):
        return self.original_stream.fileno()


class DiscordQueueLoggingHandler(logging.Handler):
    """Python logging 모듈(INFO, WARNING, ERROR) 로그를 디스코드 전송 큐로 전달하는 핸들러"""
    def __init__(self, log_queue: asyncio.Queue, loop: asyncio.AbstractEventLoop):
        super().__init__(level=logging.INFO)
        self.log_queue = log_queue
        self.loop = loop
        self.setFormatter(logging.Formatter("[%(asctime)s] [%(levelname)s] %(name)s: %(message)s", datefmt="%H:%M:%S"))

    def emit(self, record: logging.LogRecord):
        # 무한 루프 및 레이트 리밋 피드백 방지: 디스코드/aiohttp 자체 내부 로그는 터미널에만 출력하고 채널로 재전송하지 않음
        if record.name.startswith(("discord", "aiohttp")):
            return
        try:
            msg = core.redact_secrets(ANSI_ESCAPE_RE.sub("", self.format(record)))
            if msg.strip():
                self.loop.call_soon_threadsafe(self._safe_put, msg + "\n")
        except Exception:
            pass

    def _safe_put(self, item: str):
        try:
            append_recent_terminal_log(item)
            if self.log_queue.qsize() < 500:
                self.log_queue.put_nowait(item)
        except Exception:
            pass


# 봇 상태 진단(/봇상태)에서 최근 터미널/시스템 로그를 조회하기 위한 인메모리 링 버퍼
RECENT_TERMINAL_LOG_LINES: deque[str] = deque(maxlen=80)


def append_recent_terminal_log(text: str) -> None:
    for ln in (text or "").splitlines():
        c = ln.strip()
        if c:
            RECENT_TERMINAL_LOG_LINES.append(core.redact_secrets(c)[:220])


# ==========================================
# 메인 봇 클라이언트 및 스케줄러 (norosi)
# ==========================================
class NorosiCommandTree(app_commands.CommandTree):
    """모든 슬래시(/) 및 컨텍스트 메뉴 명령어 실행 전 점검 모드·블랙리스트를 검사하는 커스텀 CommandTree (봇 주인은 항상 통과)"""
    async def interaction_check(self, interaction: discord.Interaction, /) -> bool:
        checker = getattr(self.client, "_global_tree_interaction_check", None)
        if callable(checker):
            return await checker(interaction)
        return True


class NorosiBot(commands.Bot):
    def __init__(self):
        intents = discord.Intents.default()
        intents.message_content = True
        intents.members = True
        intents.voice_states = True
        intents.invites = True
        intents.moderation = True
        intents.emojis_and_stickers = True
        intents.guilds = True
        intents.reactions = True
        super().__init__(
            command_prefix="!",
            intents=intents,
            help_command=None,
            tree_cls=NorosiCommandTree,
            max_messages=10000,
            allowed_mentions=discord.AllowedMentions(everyone=False),
        )
        self.start_time = datetime.datetime.now(core.KST)
        self._commands_synced = False
        self._web_started = False
        self._web_runner: Optional[web.AppRunner] = None
        self._handled_interaction_ids: OrderedDict[int, float] = OrderedDict()

        # 터미널 로그 브릿지 상태 변수
        self.terminal_log_queue: Optional[asyncio.Queue] = None
        self._orig_stdout = sys.stdout
        self._orig_stderr = sys.stderr
        self._log_handler: Optional[DiscordQueueLoggingHandler] = None
        self._terminal_hooked = False
        self.recent_terminal_logs = RECENT_TERMINAL_LOG_LINES
        self._critical_alert_cooldowns: dict[str, float] = {}
        self._hot_reload_in_progress: bool = False

        # 글로벌 슬래시 및 프리픽스(!) 명령어 가드 즉시 바인딩
        try:
            self.tree.on_error = self.on_app_command_error
            self.tree.interaction_check = self._global_tree_interaction_check
            self.add_check(self._global_prefix_command_check)
        except Exception:
            pass

    def setup_terminal_log_capture(self):
        """VM 터미널로 출력되는 stdout, stderr, logging 스트림을 가로채어 큐에 적재"""
        if self._terminal_hooked:
            return
        loop = asyncio.get_running_loop()
        self.terminal_log_queue = asyncio.Queue(maxsize=500)
        sys.stdout = TerminalStreamTee(self._orig_stdout, self.terminal_log_queue, loop, is_stderr=False)
        sys.stderr = TerminalStreamTee(self._orig_stderr, self.terminal_log_queue, loop, is_stderr=True)

        self._log_handler = DiscordQueueLoggingHandler(self.terminal_log_queue, loop)
        logging.getLogger().addHandler(self._log_handler)
        self._terminal_hooked = True

    def is_bot_owner_id(self, user_id: Any) -> bool:
        if core.is_bot_owner_id(user_id):
            return True
        try:
            uid = int(str(user_id).strip())
        except Exception:
            return False
        if getattr(self, "owner_id", None) and uid == int(self.owner_id):
            core.register_bot_owner_ids(uid)
            return True
        owner_ids = getattr(self, "owner_ids", None)
        if isinstance(owner_ids, (set, list, tuple)) and uid in owner_ids:
            core.register_bot_owner_ids(uid)
            return True
        return False

    async def is_bot_owner_user(self, user: discord.abc.User) -> bool:
        if not user:
            return False
        uid = getattr(user, "id", 0) or 0
        if uid and self.is_bot_owner_id(uid):
            return True
        try:
            if await self.is_owner(user):
                if uid:
                    core.register_bot_owner_ids(uid)
                return True
        except Exception:
            pass
        return False

    def _web_asset_dir(self):
        import pathlib
        return pathlib.Path(__file__).resolve().parent / "web"

    def _check_web_rate_limit(self, request: Any, bucket_name: str, limit: int = 60, window_sec: float = 60.0) -> bool:
        """경량 IP별 슬라이딩 윈도우 레이트 리미터 (초과 시 False 반환)."""
        now_m = time.monotonic()
        ip_key = str(getattr(request, "remote", None) or "local")
        buckets = getattr(self, "_web_rl_buckets", None)
        if buckets is None:
            buckets = {}
            self._web_rl_buckets = buckets
        if len(buckets) > 2048:
            buckets.clear()
        dq = buckets.setdefault((bucket_name, ip_key), deque())
        cutoff = now_m - window_sec
        while dq and dq[0] < cutoff:
            dq.popleft()
        if len(dq) >= limit:
            return False
        dq.append(now_m)
        return True

    @staticmethod
    def _is_loopback_request(request: Any) -> bool:
        """원격 프록시 헤더(모든 홉·중복 헤더 포함) 및 remote IP를 검사해 순수 로컬(loopback) 요청인지 판별합니다."""
        loopback_addrs = {"127.0.0.1", "::1", "localhost", "::ffff:127.0.0.1"}
        proxy_hdrs = {"x-forwarded-for", "forwarded", "cf-connecting-ip", "x-real-ip", "true-client-ip"}
        headers = getattr(request, "headers", None) or {}

        raw_values: list[str] = []
        if hasattr(headers, "items"):
            for k, v in headers.items():
                if str(k).strip().lower() in proxy_hdrs:
                    if isinstance(v, (list, tuple)):
                        raw_values.extend(str(item or "") for item in v)
                    else:
                        raw_values.append(str(v or ""))
        else:
            for hdr in ("X-Forwarded-For", "Forwarded", "CF-Connecting-IP", "X-Real-IP", "True-Client-IP"):
                val = headers.get(hdr)
                if val is not None:
                    raw_values.append(str(val))

        for raw_val in raw_values:
            cleaned = raw_val.strip()
            if not cleaned:
                continue
            hops = [part.strip().lower() for part in cleaned.split(",")]
            if not hops or any((not hop) or (hop not in loopback_addrs) for hop in hops):
                return False

        remote = getattr(request, "remote", None)
        if remote is None or str(remote).strip() == "":
            # 단위 테스트(SimpleNamespace) 등 remote 미지정 로컬 호출 허용
            return True
        return str(remote).strip().lower() in loopback_addrs

    async def handle_owner_dashboard_page(self, request: web.Request) -> web.Response:
        index_path = self._web_asset_dir() / "index.html"
        if not index_path.is_file():
            return web.Response(text="norosi Bot is running 24/7!")
        html_text = await asyncio.to_thread(index_path.read_text, encoding="utf-8")
        return web.Response(
            text=html_text,
            content_type="text/html",
            charset="utf-8",
            headers={"Cache-Control": "no-cache"},
        )

    async def handle_owner_dashboard_asset(self, request: web.Request) -> web.Response:
        allowlist = {
            "styles.css": "text/css",
            "app.js": "application/javascript",
        }
        filename = str(request.match_info.get("filename") or "")
        ctype = allowlist.get(filename)
        if not ctype or "/" in filename or "\\" in filename or ".." in filename:
            return web.Response(text="Not Found", status=404)
        asset_path = self._web_asset_dir() / filename
        if not asset_path.is_file():
            return web.Response(text="Not Found", status=404)
        asset_text = await asyncio.to_thread(asset_path.read_text, encoding="utf-8")
        return web.Response(
            text=asset_text,
            content_type=ctype,
            charset="utf-8",
            headers={"Cache-Control": "no-cache"},
        )

    async def handle_owner_dashboard_api(self, request: web.Request) -> web.Response:
        if not self._check_web_rate_limit(request, "owner_dashboard", limit=60, window_sec=60.0):
            return web.json_response(
                {"error": "Too Many Requests"},
                status=429,
                headers={"Cache-Control": "no-store", "Retry-After": "60"},
            )
        expected_tok = (os.getenv("OWNER_DASHBOARD_TOKEN") or "").strip()
        if expected_tok:
            auth_hdr = str(request.headers.get("Authorization") or "").strip()
            provided = ""
            if auth_hdr.lower().startswith("bearer "):
                provided = auth_hdr[7:].strip()
            if not provided:
                provided = str(request.headers.get("X-Owner-Token") or "").strip()
            if not provided or not hmac.compare_digest(provided, expected_tok):
                return web.json_response(
                    {"error": "Unauthorized", "auth_required": True},
                    status=401,
                    headers={"Cache-Control": "no-store"},
                )
        else:
            allow_open = (os.getenv("OWNER_DASHBOARD_ALLOW_OPEN") or "").strip().lower() in ("1", "true", "yes")
            if not allow_open and not self._is_loopback_request(request):
                return web.json_response(
                    {"error": "Forbidden: OWNER_DASHBOARD_TOKEN is required for non-local access", "auth_required": True},
                    status=403,
                    headers={"Cache-Control": "no-store"},
                )

        def _build_payload_sync() -> dict[str, Any]:
            ver_sha = ""
            ver_title = ""
            try:
                ver_sha = get_local_head_short_sha() or ""
            except Exception:
                ver_sha = ""
            try:
                import version_info
                if version_info.VERSION_HISTORY:
                    ver_title = str(version_info.VERSION_HISTORY[0].get("title") or "")
            except Exception:
                ver_title = ""
            with core._DATA_LOCK:
                data_snap = copy.deepcopy(core.get_cached_data_ro())
            return core.build_owner_web_dashboard_payload(
                data_snap,
                bot=self,
                version_sha=ver_sha,
                version_title=ver_title,
            )

        payload = await asyncio.to_thread(_build_payload_sync)
        return web.json_response(payload, headers={"Cache-Control": "no-store"})

    async def handle_health_check(self, request):
        accept = str((getattr(request, "headers", None) or {}).get("Accept") or "").lower()
        if "text/html" in accept and (self._web_asset_dir() / "index.html").is_file():
            return await self.handle_owner_dashboard_page(request)
        return web.Response(text="norosi Bot is running 24/7!")

    @staticmethod
    def _sanitize_github_url(url: Any, default: str = "https://github.com") -> str:
        import urllib.parse
        s = str(url or "").strip()
        if not s:
            return default
        try:
            parsed = urllib.parse.urlparse(s)
            host = (parsed.hostname or "").lower()
            if (
                parsed.scheme == "https"
                and not parsed.username
                and not parsed.password
                and parsed.port in (None, 443)
                and host in {
                    "github.com",
                    "avatars.githubusercontent.com",
                    "github.githubassets.com",
                }
            ):
                return s
        except Exception:
            pass
        return default

    async def handle_github_webhook(self, request: web.Request):
        """
        GitHub 저장소 Push 및 GitHub Actions 배포 성공/실패 이벤트를 수신하여
        설정된 디스코드 채널에 '🚀 업데이트 완료: [커밋 메시지]' 임베드를 실시간으로 전송합니다.
        """
        if not self._check_web_rate_limit(request, "github_webhook", limit=30, window_sec=60.0):
            return web.Response(text="Too Many Requests", status=429)
        try:
            cl_hdr = getattr(request, "content_length", None)
            if isinstance(cl_hdr, int) and cl_hdr > 2 * 1024 * 1024:
                return web.json_response({"error": "Payload too large"}, status=413)
            raw_body = await request.read()
            if len(raw_body) > 2 * 1024 * 1024:
                return web.json_response({"error": "Payload too large"}, status=413)
            webhook_secret = (os.getenv("GITHUB_WEBHOOK_SECRET") or "").strip()
            if not webhook_secret:
                return web.json_response({"error": "Webhook secret is not configured"}, status=503)
            sig_header = request.headers.get("X-Hub-Signature-256", "")
            expected_sig = "sha256=" + hmac.new(webhook_secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
            if not sig_header or not hmac.compare_digest(sig_header, expected_sig):
                return web.json_response({"error": "Invalid signature"}, status=401)
            sig_verified = True

            event = request.headers.get("X-GitHub-Event", "push")
            try:
                import json as _json
                payload = _json.loads(raw_body.decode("utf-8"))
            except Exception:
                return web.json_response({"error": "Invalid JSON"}, status=400)
            if not isinstance(payload, dict):
                return web.json_response({"error": "Invalid JSON object"}, status=400)

            data = core.get_cached_data_ro()
            configs = core.as_dict(core.get_github_webhook_configs(data))

            # 대상 채널 및 멘션 역할 탐색: 연동된 모든 서버 채널에 동시 전파
            target_channels_with_roles = []
            seen_channel_ids = set()

            for _gid, cfg in configs.items():
                if not isinstance(cfg, dict):
                    continue
                if cfg.get("enabled", True) and cfg.get("channel_id"):
                    cid = cfg["channel_id"]
                    if cid not in seen_channel_ids:
                        target_channels_with_roles.append((cid, cfg.get("role_id")))
                        seen_channel_ids.add(cid)

            # Query 파라미터(channel_id)는 서명이 검증되었거나 이미 설정된 채널 목록에 있을 때만 허용
            q_cid = request.query.get("channel_id")
            if q_cid and q_cid.isdigit():
                q_cid_int = int(q_cid)
                if sig_verified and q_cid_int not in seen_channel_ids:
                    target_channels_with_roles.append((q_cid_int, None))
                    seen_channel_ids.add(q_cid_int)

            embed = None
            role_mention = None

            if event == "ping":
                zen = str(payload.get("zen", "Keep it logically awesome."))[:200]
                repo_name = str(core.as_dict(payload.get("repository")).get("full_name", "저장소"))[:120]
                embed = discord.Embed(
                    title="🏓 GitHub 웹훅(Webhook) 연결 성공!",
                    description=(
                        f"• **연동 저장소:** `{repo_name}`\n"
                        f"• **GitHub Zen:** *\"{zen}\"*\n\n"
                        f"✅ 깃허브 푸시(Push) 및 GitHub Actions 배포 알림 수신 준비가 완료되었습니다! 🚀"
                    ),
                    color=discord.Color.green(),
                    timestamp=datetime.datetime.now(core.KST)
                )
                embed.set_footer(text="GitHub Webhook Ping • norosi 연동 테스트")

            elif event == "push":
                repo = core.as_dict(payload.get("repository"))
                repo_full = str(repo.get("full_name", repo.get("name", "norosi")))[:120]
                repo_url = self._sanitize_github_url(repo.get("html_url"), "https://github.com")
                ref = str(payload.get("ref", ""))
                branch = (ref.split("/")[-1] if "/" in ref else (ref or "master"))[:80]
                pusher = str(core.as_dict(payload.get("pusher")).get("name", "개발자"))[:80]
                sender = core.as_dict(payload.get("sender"))
                sender_avatar = self._sanitize_github_url(
                    sender.get("avatar_url"),
                    "https://github.githubassets.com/images/modules/logos_page/GitHub-Mark.png",
                )
                raw_commits = payload.get("commits")
                commits = raw_commits if isinstance(raw_commits, list) else []
                head_commit = core.as_dict(payload.get("head_commit") or (commits[-1] if commits else {}))

                raw_msg = str(head_commit.get("message", "새로운 변경사항 푸시 완료")).replace("```", "'''")
                first_line = raw_msg.strip().split("\n")[0]
                commit_id = str(head_commit.get("id") or "")[:7] or "latest"
                commit_url = self._sanitize_github_url(head_commit.get("url"), repo_url)
                compare_url = self._sanitize_github_url(payload.get("compare"), commit_url)

                added_cnt = len(head_commit.get("added") or [])
                modified_cnt = len(head_commit.get("modified") or [])
                removed_cnt = len(head_commit.get("removed") or [])

                embed_title = f"📦 GitHub 커밋 푸시: {first_line}"
                if len(embed_title) > 250:
                    embed_title = embed_title[:247] + "..."

                embed = discord.Embed(
                    title=embed_title,
                    url=commit_url,
                    color=discord.Color.from_rgb(46, 204, 113),  # 상쾌한 에메랄드 그린
                    timestamp=datetime.datetime.now(core.KST)
                )
                desc_lines = [
                    f"📦 **저장소:** [`{repo_full}`]({repo_url})  ·  🌿 **브랜치:** `{branch}`",
                    f"👤 **커밋 작성자:** `{pusher}`  ·  🔖 **커밋:** [`{commit_id}`]({commit_url})",
                    "",
                    "### 📝 커밋 상세 내용",
                    f"```{raw_msg[:900]}```",
                    f"📂 **파일 변경:** `+{added_cnt} 추가` · `~{modified_cnt} 수정` · `-{removed_cnt} 삭제`",
                    f"🔗 [커밋 비교 및 세부 코드 변경내역 보기 (GitHub)]({compare_url})"
                ]
                embed.description = "\n".join(desc_lines)
                embed.set_thumbnail(url=sender_avatar)
                embed.set_footer(text=f"GitHub Push ({len(commits)}개 커밋)")

            elif event == "workflow_run":
                action = payload.get("action", "")
                if action != "completed":
                    return web.json_response({"status": "ignored", "action": action})

                wf = core.as_dict(payload.get("workflow_run"))
                wf_name = str(wf.get("name", "Deploy"))[:100]
                conclusion = str(wf.get("conclusion", "success"))[:40]
                run_url = self._sanitize_github_url(wf.get("html_url"), "https://github.com")
                run_number = wf.get("run_number", 1)
                head_branch = str(wf.get("head_branch", "master"))[:80]
                head_commit = core.as_dict(wf.get("head_commit"))
                commit_msg = str(head_commit.get("message", "빌드 및 배포"))
                first_line = commit_msg.strip().split("\n")[0][:120]

                if conclusion == "success":
                    title = f"🎉 GitHub Actions 배포 성공: {wf_name} (#{run_number})"
                    color = discord.Color.from_rgb(46, 204, 113)
                    status_badge = "✅ **배포 완료 (Success)**"
                elif conclusion == "failure":
                    title = f"🚨 GitHub Actions 배포 실패: {wf_name} (#{run_number})"
                    color = discord.Color.red()
                    status_badge = "❌ **배포 실패 (Failed)**"
                else:
                    title = f"ℹ️ GitHub Actions 상태 알림: {wf_name} ({conclusion})"
                    color = discord.Color.gold()
                    status_badge = f"⚠️ **상태: {conclusion}**"

                embed = discord.Embed(
                    title=title[:250],
                    url=run_url,
                    color=color,
                    timestamp=datetime.datetime.now(core.KST)
                )
                desc_lines = [
                    f"🚀 **워크플로우:** `{wf_name}`  ·  {status_badge}",
                    f"🌿 **브랜치:** `{head_branch}`  ·  🔖 **실행 번호:** `#{run_number}`",
                    f"💬 **트리거 커밋:** `{first_line}`",
                    f"🔗 [GitHub Actions 빌드/배포 로그 확인하기]({run_url})"
                ]
                embed.description = "\n".join(desc_lines)
                embed.set_footer(text="GitHub Actions CI/CD • norosi 자동 배포")

            if embed is None:
                return web.json_response({"status": "ignored", "event": event}, status=202)
            if not target_channels_with_roles:
                return web.json_response(
                    {"error": "No enabled GitHub notification channels are configured", "event": event},
                    status=503,
                )

            delivered_count = 0
            failed_count = 0
            for cid, role_id in target_channels_with_roles:
                ch = await self.resolve_channel(cid)
                if not ch:
                    failed_count += 1
                    print(f"⚠️ [GitHub 웹훅 채널 조회 실패] 채널 {cid}", flush=True)
                    continue
                role_mention = f"<@&{role_id}>" if role_id else None
                try:
                    await core.send_v2(
                        ch,
                        content=role_mention,
                        embed=embed,
                        allowed_mentions=discord.AllowedMentions(roles=True, everyone=False, users=False),
                    )
                    delivered_count += 1
                except Exception as send_err:
                    failed_count += 1
                    print(
                        f"⚠️ [GitHub 웹훅 메시지 전송 예외] 채널 {cid}: {core.redact_secrets(str(send_err))}",
                        flush=True,
                    )

            if failed_count:
                return web.json_response(
                    {
                        "error": "One or more GitHub notification deliveries failed",
                        "event": event,
                        "dispatched_channels": delivered_count,
                        "failed_channels": failed_count,
                    },
                    status=502,
                )
            return web.json_response({
                "status": "success",
                "event": event,
                "dispatched_channels": delivered_count,
            })
        except Exception as e:
            print(f"⚠️ [handle_github_webhook 예외] {core.redact_secrets(str(e))}", flush=True)
            return web.json_response({"error": "Internal webhook handler error"}, status=500)

    async def handle_emote_index(self, request: web.Request) -> web.Response:
        from cogs.emoji_upscale import handle_emote_index_http_request
        return await handle_emote_index_http_request(request)

    async def handle_emote_favicon(self, request: web.Request) -> web.Response:
        from cogs.emoji_upscale import handle_emote_favicon_http_request
        return await handle_emote_favicon_http_request(request)

    async def handle_emote_emoji(self, request: web.Request) -> web.Response:
        from cogs.emoji_upscale import handle_emote_cdn_http_request
        return await handle_emote_cdn_http_request(request, content_type="emoji")

    async def handle_emote_sticker(self, request: web.Request) -> web.Response:
        from cogs.emoji_upscale import handle_emote_cdn_http_request
        return await handle_emote_cdn_http_request(request, content_type="sticker")

    async def start_web_server(self):
        if self._web_started:
            return
        try:
            @web.middleware
            async def _security_headers_mw(req: web.Request, handler):
                def _apply_sec_headers(target_resp: web.StreamResponse) -> None:
                    target_resp.headers.setdefault("X-Content-Type-Options", "nosniff")
                    target_resp.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
                    target_resp.headers.setdefault("Referrer-Policy", "no-referrer")
                    target_resp.headers.setdefault(
                        "Content-Security-Policy",
                        "default-src 'self'; img-src 'self' https://cdn.discordapp.com data:; style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; font-src 'self' https://fonts.gstatic.com; script-src 'self'; connect-src 'self'; frame-ancestors 'self'",
                    )

                try:
                    resp = await handler(req)
                except web.HTTPException as ex:
                    _apply_sec_headers(ex)
                    raise
                _apply_sec_headers(resp)
                return resp

            app = web.Application(client_max_size=2 * 1024 * 1024, middlewares=[_security_headers_mw])
            app.router.add_get("/", self.handle_health_check)
            app.router.add_get("/dashboard", self.handle_owner_dashboard_page)
            app.router.add_get("/assets/web/{filename}", self.handle_owner_dashboard_asset)
            app.router.add_get("/api/owner/dashboard", self.handle_owner_dashboard_api)
            app.router.add_get("/cdn", self.handle_emote_index)
            app.router.add_get("/healthz", lambda _req: web.Response(text="ok"))
            app.router.add_get("/favicon.ico", self.handle_emote_favicon)
            app.router.add_get("/emoji/{id}", self.handle_emote_emoji)
            app.router.add_get("/e/{id}", self.handle_emote_emoji)
            app.router.add_get("/sticker/{id}", self.handle_emote_sticker)
            app.router.add_get("/s/{id}", self.handle_emote_sticker)
            app.router.add_post("/api/github/webhook", self.handle_github_webhook)
            app.router.add_post("/github/webhook", self.handle_github_webhook)
            app.router.add_post("/webhook/github", self.handle_github_webhook)
            app.router.add_post("/github", self.handle_github_webhook)
            # emote-cdn-rust 하위 호환 레거시 라우팅 (/{id}.webp)
            app.router.add_get("/{name}", self.handle_emote_emoji)

            runner = web.AppRunner(app)
            await runner.setup()
            bound_ports = []
            for p in dict.fromkeys([core.PORT, 53292]):
                try:
                    site = web.TCPSite(runner, "0.0.0.0", p)
                    await site.start()
                    bound_ports.append(p)
                except Exception:
                    continue
            if bound_ports:
                self._web_runner = runner
                self._web_started = True
                print(f"✅ norosi 헬스체크 · Emote CDN · GitHub 웹훅 서버 가동 완료 (포트: {', '.join(map(str, bound_ports))})", flush=True)
            else:
                await runner.cleanup()
        except Exception as e:
            print(f"ℹ️ 웹 서버 시작 건너뜀 (포트 {core.PORT} 점유 중이거나 불필요 환경): {e}", flush=True)

    async def ensure_fresh_http_session(self):
        """
        재연결/재시도 시 discord.py HTTPClient에 닫힌 aiohttp.ClientSession 또는
        닫힌 TCPConnector가 남아 'RuntimeError: Session is closed'가 발생하는 문제를 원천 차단합니다.
        """
        if self.is_closed():
            try:
                self.clear()
            except Exception:
                pass

        http_client = getattr(self, "http", None)
        if http_client is None:
            return

        # 1. 닫힌/미생성 connector를 IPv4 우선 + DNS 캐시(300s) + Keep-Alive(60s) 저지연 커넥터로 교체
        conn = getattr(http_client, "connector", None)
        if conn is None or conn is discord.utils.MISSING or getattr(conn, "closed", False):
            try:
                http_client.connector = aiohttp.TCPConnector(
                    limit=0,
                    family=socket.AF_INET,
                    ttl_dns_cache=300,
                    keepalive_timeout=60.0,
                    enable_cleanup_closed=True,
                )
            except Exception:
                try:
                    http_client.connector = None
                except Exception:
                    pass

        # 2. 닫힌 __session이 남아있으면 discord.utils.MISSING으로 초기화해 static_login()이 새 세션을 생성하게 함
        for attr_name in ("_HTTPClient__session", "_session"):
            if hasattr(http_client, attr_name):
                sess = getattr(http_client, attr_name, discord.utils.MISSING)
                if sess is not None and sess is not discord.utils.MISSING:
                    if getattr(sess, "closed", False):
                        try:
                            setattr(http_client, attr_name, discord.utils.MISSING)
                        except Exception:
                            pass

    async def login(self, token: str) -> None:
        await self.ensure_fresh_http_session()
        await super().login(token)

    def prune_slash_tree_to_core(self) -> list[str]:
        """
        슬래시 명령어 트리(self.tree)에서 핵심 퍼블릭 명령어만 남기고
        나머지 모든 개별 슬래시 명령어를 트리에서 제거합니다.
        (각 Cog 인스턴스와 내부 커맨드 콜백은 그대로 보존되어 '/설정'에서 100% 정상 작동합니다.)
        """
        allowed_names = {"설정", "도움말", "출석체크", "랭크", "티켓닫기", "건의", "후원", "초대", "약관", "데이터삭제", "서버데이터삭제"}
        for cmd in list(self.tree.get_commands()):
            if cmd.name not in allowed_names:
                self.tree.remove_command(cmd.name, type=getattr(cmd, "type", discord.AppCommandType.chat_input))
        return [c.name for c in self.tree.get_commands()]

    async def add_cog(self, cog: commands.Cog, /, *, override: bool = False, **kwargs) -> None:
        cog_name = getattr(cog, "__cog_name__", type(cog).__name__)
        if not override and self.get_cog(cog_name) is not None:
            print(
                f"⚠️ [Cog 중복 등록 방지] '{cog_name}' Cog가 이미 등록되어 있어 기존 Cog를 교체합니다. "
                "(서버의 cogs/*.py 파일이 최신 버전으로 모두 동기화되었는지 확인해 주세요.)",
                flush=True,
            )
            override = True
        await super().add_cog(cog, override=override, **kwargs)
        self.prune_slash_tree_to_core()

    async def _global_prefix_command_check(self, ctx: commands.Context) -> bool:
        """모든 프리픽스(!) 명령어 실행 전 점검 모드·블랙리스트를 검사합니다 (봇 주인은 항상 통과)."""
        try:
            author = getattr(ctx, "author", None)
            uid = getattr(author, "id", 0) or 0
            gid = getattr(getattr(ctx, "guild", None), "id", 0) or 0
            if await self.is_bot_owner_user(author):
                return True
            if uid and core.is_user_blacklisted(uid):
                return False
            if gid and core.is_guild_blacklisted(gid):
                return False
            if getattr(self, "_hot_reload_in_progress", False):
                await core.send_v2(ctx,
                    content="🚧 **현재 봇 실시간 코드 업데이트를 반영하는 중입니다.**\n-# 약 5초 후 다시 시도해 주세요!",
                    delete_after=8,
                )
                return False
            maint = core.get_maintenance_mode()
            if maint.get("enabled"):
                await core.send_v2(ctx, content=core.build_maintenance_block_message(maint), delete_after=10)
                return False
        except Exception:
            pass
        return True

    async def _global_tree_interaction_check(self, interaction: discord.Interaction) -> bool:
        """모든 슬래시(/) 및 컨텍스트 메뉴 명령어 실행 전 점검 모드·블랙리스트를 검사합니다 (봇 주인은 항상 통과)."""
        try:
            uid = getattr(getattr(interaction, "user", None), "id", 0) or 0
            gid = getattr(interaction, "guild_id", 0) or 0
            is_owner = await self.is_bot_owner_user(interaction.user)
            if uid and not is_owner:
                if core.is_user_blacklisted(uid):
                    await core.safe_send_response(
                        interaction,
                        "🚫 운영 정책 위반으로 봇 이용이 제한된 계정입니다.",
                        ephemeral=True,
                    )
                    return False
                if gid and core.is_guild_blacklisted(gid):
                    await core.safe_send_response(
                        interaction,
                        "🚫 운영 정책 위반으로 봇 이용이 제한된 서버입니다.",
                        ephemeral=True,
                    )
                    return False
                if getattr(self, "_hot_reload_in_progress", False):
                    await core.safe_send_response(
                        interaction,
                        "🚧 **현재 봇 실시간 코드 업데이트를 반영하는 중입니다.**\n-# 약 5초 후 다시 시도해 주세요!",
                        ephemeral=True,
                    )
                    return False
                maint = core.get_maintenance_mode()
                if maint.get("enabled"):
                    await core.safe_send_response(
                        interaction,
                        core.build_maintenance_block_message(maint),
                        ephemeral=True,
                    )
                    return False
        except Exception:
            pass
        return True

    async def setup_hook(self):
        # 0. VM 터미널 로그 실시간 캡처 활성화
        self.setup_terminal_log_capture()

        print("📦 [1/4] 데이터 캐시 로드 중...", flush=True)
        await asyncio.to_thread(core.load_data)
        try:
            await asyncio.to_thread(core.create_daily_db_snapshot, "startup")
        except Exception:
            pass

        # 글로벌 슬래시 커맨드 에러 핸들러 및 블랙리스트 가드 등록
        self.tree.on_error = self.on_app_command_error
        self.tree.interaction_check = self._global_tree_interaction_check

        print("🔌 [2/4] Cogs 확장 모듈 등록 중 (전체 18종 Cogs · 핵심 슬래시 통합)...", flush=True)
        # 서버 배포 파일 뒤바뀜(예: fishing_core.py에 cogs/fishing.py 덮어쓰기, cogs/gacha.py에 cogs/hsr.py 덮어쓰기) 사전 진단
        def _run_file_integrity_checks() -> list[str]:
            warnings_out: list[str] = []
            try:
                base_dir = os.path.dirname(os.path.abspath(__file__))
                integrity_checks = [
                    ("fishing_core.py", "FISH_BY_HABITAT", "class FishingCog", "cogs/fishing.py가 fishing_core.py로 잘못 저장되었습니다"),
                    (os.path.join("cogs", "gacha.py"), "class GachaCog", "class HSRCog", "cogs/hsr.py가 cogs/gacha.py로 잘못 저장되었습니다"),
                    ("genshin_core.py", "genshin_artifact_autocomplete", None, "서버의 genshin_core.py가 구버전입니다 (최신 genshin_core.py로 교체 필요)"),
                    ("hsr_core.py", "hsr_relic_autocomplete", None, "서버의 hsr_core.py가 구버전입니다 (최신 hsr_core.py로 교체 필요)"),
                ]
                for rel_path, must_have, must_not_have, hint in integrity_checks:
                    full_path = os.path.join(base_dir, rel_path)
                    if os.path.isfile(full_path):
                        with open(full_path, "r", encoding="utf-8", errors="ignore") as fp:
                            txt = fp.read()
                        if (must_not_have and must_not_have in txt) or (must_have and must_have not in txt):
                            warnings_out.append(
                                f"🚨 [파일 불일치 감지] '{rel_path}' 내용이 올바르지 않습니다 ({hint}). "
                                f"최신 '{rel_path}' 원본 파일로 서버 파일을 교체해 주세요!"
                            )
            except Exception:
                pass
            return warnings_out

        for warn_line in await asyncio.to_thread(_run_file_integrity_checks):
            print(warn_line, flush=True)

        ext_list = [
            "cogs.gacha",
            "cogs.genshin",
            "cogs.hsr",
            "cogs.fishing",
            "cogs.economy",
            "cogs.life",
            "cogs.other_life",
            "cogs.tickets",
            "cogs.forum",
            "cogs.community",
            "cogs.music",
            "cogs.dday",
            "cogs.logger",
            "cogs.stats",
            "cogs.roles",
            "cogs.emoji_upscale",
            "cogs.routine",
            "cogs.help",
            "cogs.dashboard",
        ]
        failed_exts = []
        for ext in ext_list:
            try:
                if ext in self.extensions:
                    try:
                        await self.reload_extension(ext)
                    except Exception:
                        try:
                            await self.unload_extension(ext)
                        except Exception:
                            pass
                        await self.load_extension(ext)
                else:
                    await self.load_extension(ext)
                _sync_extension_parent_attr(ext)
                if ext == "cogs.gacha" and self.get_cog("GachaCog") is None:
                    print(
                        "🚨 [파일 동기화 경고] 'cogs.gacha' 로드 후 GachaCog가 등록되지 않았습니다! "
                        "서버의 cogs/gacha.py 파일이 최신 버전으로 교체되었는지 확인해 주세요.",
                        flush=True,
                    )
            except Exception as e:
                print(f"⚠️ [{ext}] 확장 모듈 로드 예외: {e}", flush=True)
                failed_exts.append((ext, e))
        if len(failed_exts) == len(ext_list):
            raise failed_exts[0][1]

        kept_slashes = self.prune_slash_tree_to_core()
        print(f"🧹 [슬래시 명령어 통합 완료] 활성 슬래시 명령어 ({len(kept_slashes)}개): {', '.join('/' + n for n in kept_slashes)}", flush=True)

        # 등록된 반응역할 메시지의 Persistent View 동적 복원 (버튼 상호작용 영구 작동)
        try:
            from cogs.roles import PersistentReactionRoleView
            cached_d = core.get_cached_data_ro()
            restored_cnt = 0
            for mid_s, cfg in core.as_dict(cached_d.get("reaction_roles")).items():
                if not isinstance(cfg, dict):
                    continue
                if str(cfg.get("trigger_mode") or "both").lower() == "emoji":
                    continue
                r_list = cfg.get("roles", [])
                if r_list and str(mid_s).isdigit():
                    self.add_view(PersistentReactionRoleView(r_list), message_id=int(mid_s))
                    restored_cnt += 1
            if restored_cnt > 0:
                print(f"🎭 반응역할 지속 View {restored_cnt}개 복원 완료", flush=True)
        except Exception as e:
            print(f"ℹ️ 반응역할 지속 View 복원 건너뜀: {e}", flush=True)

        # 채널 게시 생일 전광판 지속 View 등록 (봇 재시작 후에도 '내 생일 등록/삭제/새로고침' 버튼 즉시 작동)
        try:
            from cogs.dday import PostedBirthdayBoardView
            self.add_view(PostedBirthdayBoardView())
        except Exception as e:
            print(f"ℹ️ 생일 전광판 지속 View 등록 건너뜀: {e}", flush=True)

        try:
            from cogs.tickets import TicketPanelV2View, TicketWelcomeV2View, TicketCloseSummaryV2View
            self.add_view(TicketPanelV2View({}))
            self.add_view(TicketWelcomeV2View({"channel_id": 0, "opener_id": 0, "number": 0, "status": "open"}, {}))
            self.add_view(TicketCloseSummaryV2View({"channel_id": 0, "opener_id": 0, "number": 0, "status": "closed"}, {}))
        except Exception as e:
            print(f"ℹ️ 티켓 V2 지속 View 등록 건너뜀: {e}", flush=True)

        try:
            from cogs.forum import ForumBoardPanelV2View, ForumPostControlV2View
            self.add_view(ForumBoardPanelV2View({}))
            self.add_view(ForumPostControlV2View({"thread_id": 0}, {}))
        except Exception as e:
            print(f"ℹ️ 스레드 포럼 V2 지속 View 등록 건너뜀: {e}", flush=True)

        print("📚 [3/4] 프로세카 · 원신 · 스타레일 한국어 DB 백그라운드 캐시 워밍 시작...", flush=True)
        core.spawn_background_task(asyncio.to_thread(core.load_proseka_kr_db), name="warmup-proseka")
        import genshin_core, hsr_core
        core.spawn_background_task(asyncio.to_thread(genshin_core.load_genshin_kr_db), name="warmup-genshin")
        core.spawn_background_task(asyncio.to_thread(hsr_core.load_hsr_kr_db), name="warmup-hsr")

        print("⏰ [4/4] 상주 스케줄러 및 VM 터미널 로그 브릿지 루프 활성화...", flush=True)
        if not self.midnight_tasks.is_running():
            self.midnight_tasks.start()
        if not self.morning_music_alert.is_running():
            self.morning_music_alert.start()
        if not self.morning_text_alert.is_running():
            self.morning_text_alert.start()
        if not self.custom_music_schedules_loop.is_running():
            self.custom_music_schedules_loop.start()
        if not self.terminal_log_dispatch_loop.is_running():
            self.terminal_log_dispatch_loop.start()
        if not self.personal_notify_loop.is_running():
            self.personal_notify_loop.start()

    @staticmethod
    def summarize_terminal_log_text(full_text: str) -> str:
        """VM 시스템/터미널 로그를 요약 버전(트레이스백 압축 · 핵심 상태/경고/오류 위주 1줄 요약)으로 변환합니다."""
        raw_lines = [ln.rstrip() for ln in (full_text or "").splitlines() if ln.strip()]
        if not raw_lines:
            return ""

        noise_tokens = ("DEBUG:", "heartbeat", "keepalive", "Gateway", "shard ID")
        condensed: list[str] = []
        idx = 0
        while idx < len(raw_lines):
            ln = raw_lines[idx]
            if ln.lstrip().startswith("Traceback (most recent call last):"):
                tb_end = idx + 1
                while tb_end < len(raw_lines) and (
                    raw_lines[tb_end].startswith("  ") or raw_lines[tb_end].lstrip().startswith("File ")
                ):
                    tb_end += 1
                err_line = raw_lines[tb_end].strip() if tb_end < len(raw_lines) else "Exception"
                collapsed_cnt = max(1, tb_end - idx)
                short_err = err_line[:130] + "..." if len(err_line) > 130 else err_line
                condensed.append(f"[❌ 예외 요약] {short_err} (스택 {collapsed_cnt}줄 축약)")
                idx = tb_end + 1
                continue

            if any(tok in ln for tok in noise_tokens):
                idx += 1
                continue

            clean_ln = ln.strip()
            if len(clean_ln) > 240:
                clean_ln = clean_ln[:240].rstrip() + "..."
            condensed.append(clean_ln)
            idx += 1

        if not condensed:
            return ""

        return "\n".join(condensed)

    @staticmethod
    def build_detailed_terminal_header(full_text: str) -> str:
        """상세 버전 터미널 로그 상단에 붙는 통계 헤더(발생 시각 KST · 총 줄 수 · 경고/오류/예외 개수)를 생성합니다."""
        lines = [ln for ln in full_text.splitlines() if ln.strip()]
        warn_cnt = sum(1 for ln in lines if re.search(r"\b(WARN|WARNING)\b|⚠️", ln))
        err_cnt = sum(1 for ln in lines if re.search(r"\b(ERROR|CRITICAL|FATAL)\b|❌", ln))
        tb_cnt = sum(1 for ln in lines if ln.lstrip().startswith("Traceback (most recent call last)"))
        now_kst = datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=9))).strftime("%Y-%m-%d %H:%M:%S")
        return (
            f"[📋 상세 로그 · {now_kst} KST · 총 {len(lines)}줄 · "
            f"⚠️ 경고 {warn_cnt} · ❌ 오류 {err_cnt} · 🧵 예외 스택 {tb_cnt}]\n"
        )

    @tasks.loop(seconds=3.0)
    async def terminal_log_dispatch_loop(self):
        """3초마다 VM 터미널 출력 큐를 확인하여 서버별 설정 버전(상세/요약)에 맞춰 안전하게 전송합니다."""
        if not self.terminal_log_queue or self.terminal_log_queue.empty():
            return

        data = core.get_cached_data_ro()
        channel_modes: dict[int, str] = {}

        # 1. 서버별 등록된 터미널 로그 채널 및 출력 버전(detailed / summary) 수집
        settings_d = core.as_dict(data.get("settings"))
        t_channels = settings_d.get("terminal_log_channels", {})
        t_modes = core.as_dict(settings_d.get("terminal_log_modes"))
        default_mode = "summary" if settings_d.get("terminal_log_default_mode") == "summary" else "detailed"

        if isinstance(t_channels, dict):
            for gk, cid in t_channels.items():
                if cid and str(cid).isdigit():
                    m_val = "summary" if t_modes.get(str(gk)) == "summary" else "detailed"
                    channel_modes[int(cid)] = m_val
        elif isinstance(t_channels, (list, set)):
            for cid in t_channels:
                if cid and str(cid).isdigit():
                    channel_modes[int(cid)] = default_mode

        # 2. 레거시 단일 설정 채널 ID도 포함
        legacy_id = settings_d.get("terminal_log_channel_id")
        if legacy_id and str(legacy_id).isdigit():
            channel_modes.setdefault(int(legacy_id), default_mode)

        if not channel_modes:
            while not self.terminal_log_queue.empty():
                try:
                    self.terminal_log_queue.get_nowait()
                except Exception:
                    break
            return

        detailed_channels = []
        summary_channels = []
        for cid, mode_str in list(channel_modes.items()):
            ch = await self.resolve_channel(cid)
            if ch:
                if mode_str == "summary":
                    summary_channels.append(ch)
                else:
                    detailed_channels.append(ch)

        if not detailed_channels and not summary_channels:
            while not self.terminal_log_queue.empty():
                try:
                    self.terminal_log_queue.get_nowait()
                except Exception:
                    break
            return

        chunks = []
        while not self.terminal_log_queue.empty():
            try:
                chunk = self.terminal_log_queue.get_nowait()
                chunks.append(chunk)
            except asyncio.QueueEmpty:
                break

        if not chunks:
            return

        full_text = core.redact_secrets("".join(chunks).replace("```", "'''"))

        def _chunk_log_text(src_text: str, max_msgs: int = 2) -> list[str]:
            out_msgs = []
            buf = ""
            for line in src_text.splitlines(keepends=True):
                if len(buf) + len(line) > 1800:
                    if buf.strip():
                        out_msgs.append(buf.strip())
                    buf = line
                else:
                    buf += line
            if buf.strip():
                out_msgs.append(buf.strip())
            if len(out_msgs) > max_msgs:
                dropped_cnt = len(out_msgs) - max_msgs
                head_n = max(1, max_msgs - 1)
                out_msgs = out_msgs[:head_n] + [
                    f"... [⚠️ 터미널 출력 폭주 방어: 중간 로그 약 {dropped_cnt * 1800}자 생략됨. 서버 VM 콘솔 참조] ...\n" + out_msgs[-1],
                ]
            return out_msgs

        async def _send_batch(target_chs: list, msg_list: list[str]):
            if not target_chs or not msg_list:
                return
            for idx, msg in enumerate(msg_list):
                if not msg.strip():
                    continue
                payload = f"```log\n{msg.strip()}\n```"
                for ch in target_chs:
                    try:
                        await ch.send(payload)
                    except discord.HTTPException as he:
                        if he.status == 429:
                            self._orig_stderr.write(f"[TerminalLogger] 채널 {ch.id} 전송 429 감지(일시대기): {he}\n")
                        else:
                            self._orig_stderr.write(f"[TerminalLogger] 채널 {ch.id} 전송 HTTP 오류: {he}\n")
                    except Exception as e:
                        self._orig_stderr.write(f"[TerminalLogger] 채널 {ch.id} 전송 실패: {e}\n")
                if idx < len(msg_list) - 1:
                    await asyncio.sleep(1.1)

        if detailed_channels:
            # 상세 버전: 발생 시각·줄 수·경고/오류 통계 헤더를 붙이고, 폭주 방어 한도를 5개 메시지(약 9,000자)까지 확장
            await _send_batch(detailed_channels, _chunk_log_text(self.build_detailed_terminal_header(full_text) + full_text, max_msgs=5))
        if summary_channels:
            summary_txt = self.summarize_terminal_log_text(full_text)
            if summary_txt:
                await _send_batch(summary_channels, _chunk_log_text(summary_txt))

        # 치명적 예외(Traceback / 긴급 오류) 발생 시 눈에 띄는 전용 임베드 즉시 발송 (60초 시그니처 쿨다운)
        crit_embed = self.build_critical_error_alert_embed(full_text)
        if crit_embed is not None:
            alert_targets = list({ch.id: ch for ch in (detailed_channels + summary_channels)}.values())
            for ch in alert_targets:
                try:
                    await core.send_v2(ch, embed=crit_embed)
                except Exception:
                    pass

    def build_critical_error_alert_embed(self, full_text: str) -> Optional[discord.Embed]:
        if not full_text:
            return None
        critical_markers = (
            "Traceback (most recent call last):",
            "❌ [치명적 오류]",
            "🚨 [로컬 데이터 파일 저장 오류]",
            "⚠️ [슬래시 커맨드 예외 포착]",
            "⚠️ [norosi 버튼 콜백 실행 예외]",
            "⚠️ [norosi 뷰 복구 예외]",
        )
        if not any(m in full_text for m in critical_markers):
            return None

        lines = [ln.strip() for ln in full_text.splitlines() if ln.strip()]
        if not lines:
            return None

        sig_line = ""
        location_line = ""
        for ln in reversed(lines):
            if not sig_line and (
                "Error:" in ln
                or "Exception:" in ln
                or any(m in ln for m in critical_markers if m != "Traceback (most recent call last):")
            ):
                sig_line = ln[:160]
            if not location_line and ln.startswith('File "'):
                location_line = ln[:180]
            if sig_line and location_line:
                break
        if not sig_line:
            sig_line = lines[-1][:160]

        now_ts = time.time()
        sig_key = re.sub(r"\d+", "#", sig_line)[:100]
        last_sent = self._critical_alert_cooldowns.get(sig_key, 0.0)
        if now_ts - last_sent < 60.0:
            return None
        self._critical_alert_cooldowns[sig_key] = now_ts
        if len(self._critical_alert_cooldowns) > 200:
            cutoff = now_ts - 300.0
            self._critical_alert_cooldowns = {k: v for k, v in self._critical_alert_cooldowns.items() if v >= cutoff}

        tail_snippet = "\n".join(lines[-12:])[:900]
        desc_parts = [f"• **핵심 예외:** `{sig_line.replace('`', '')}`"]
        if location_line:
            desc_parts.append(f"• **발생 위치:** `{location_line.replace('`', '')}`")
        desc_parts.append(f"```py\n{tail_snippet}\n```")

        emb = discord.Embed(
            title="🚨 [긴급 오류 감지] 실시간 예외 요약 알림",
            description="\n".join(desc_parts),
            color=discord.Color.red(),
            timestamp=datetime.datetime.now(core.KST),
        )
        emb.set_footer(text="동일 예외 재발 시 60초 쿨다운이 적용됩니다 • !운영리포트에서 누적 통계를 확인할 수 있습니다.")
        return emb

    @terminal_log_dispatch_loop.before_loop
    async def before_terminal_log_dispatch(self):
        await self.wait_until_ready()

    async def on_app_command_error(self, interaction: discord.Interaction, error: app_commands.AppCommandError):
        """슬래시 명령어 처리 중 예외 발생 시 디스코드 타임아웃('응답 안함')을 원천 차단하는 에러 핸들러"""
        cmd_name = interaction.command.name if interaction.command else '알 수 없음'

        if isinstance(error, app_commands.MissingPermissions):
            perms_str = core.format_missing_permissions_ko(error.missing_permissions)
            err_msg = (
                f"❌ 이 명령어를 실행하려면 {perms_str} 권한이 필요해요.\n"
                "-# 서버 관리자에게 권한을 요청해 주세요."
            )
        elif isinstance(error, app_commands.BotMissingPermissions):
            perms_str = core.format_missing_permissions_ko(error.missing_permissions)
            err_msg = (
                f"🚨 봇에게 {perms_str} 권한이 부족해 작업을 완료할 수 없어요.\n"
                "-# 서버 설정 > 역할/채널 권한에서 봇 권한을 켜 주세요."
            )
        elif isinstance(error, app_commands.CommandOnCooldown):
            retry_sec = max(1.0, float(error.retry_after))
            if retry_sec >= 60.0:
                mins, secs = divmod(int(round(retry_sec)), 60)
                rem_txt = f"{mins}분 {secs}초" if secs else f"{mins}분"
            else:
                rem_txt = f"{retry_sec:.1f}초"
            retry_ts = int(time.time() + retry_sec)
            err_msg = f"⏳ **잠시만 기다려 주세요!** {rem_txt} (<t:{retry_ts}:R>) 다시 사용할 수 있어요."
        elif isinstance(error, app_commands.CheckFailure):
            if interaction.response.is_done():
                return
            err_msg = "❌ 이 명령어를 실행할 수 있는 조건(권한 또는 이용 제한)을 충족하지 못했습니다."
        else:
            core.record_runtime_error(f"/{cmd_name}", error)
            print(f"⚠️ [슬래시 커맨드 예외 포착] /{cmd_name}: {error}", flush=True)
            err_msg = core.format_user_error(error, action=f"/{cmd_name}")

        try:
            await core.safe_send_response(interaction, err_msg, ephemeral=True)
        except Exception as e:
            print(f"❌ [에러 메시지 송신 예외]: {e}", flush=True)

    async def on_command(self, ctx: commands.Context):
        try:
            if ctx.command:
                core.record_feature_usage(f"!{ctx.command.qualified_name}", getattr(ctx.author, "id", 0) or 0)
        except Exception:
            pass

    def is_component_handled_by_view_store(self, interaction: discord.Interaction) -> bool:
        """
        discord.py의 내부 ViewStore가 이미 해당 컴포넌트(버튼/셀렉트)를 메모리에서 추적하고 있는지 확인합니다.
        추적 중이라면 discord.py가 자체 디스패치 루프(_scheduled_task)를 통해 콜백을 안전하게 호출하므로
        on_interaction에서 중복 실행하지 않고 즉시 위임합니다.
        """
        try:
            vs = getattr(getattr(self, "_connection", None), "_view_store", None)
            if not vs:
                return False
            data = getattr(interaction, "data", {}) or {}
            custom_id = data.get("custom_id")
            component_type = data.get("component_type", 2)
            if not custom_id:
                return False

            key = (component_type, custom_id)
            msg = interaction.message
            msg_id = msg.id if msg else None

            def _is_stale_view_instance(v: discord.ui.View) -> bool:
                cls_name = v.__class__.__name__
                latest_cls = core.SAFE_VIEW_REGISTRY.get(cls_name)
                return bool(latest_cls is not None and v.__class__ is not latest_cls)

            views = getattr(vs, "_views", None)
            if isinstance(views, dict):
                if msg_id is not None:
                    msg_bucket = views.get(msg_id)
                    if isinstance(msg_bucket, dict) and key in msg_bucket:
                        item = msg_bucket.get(key)
                        item_view = getattr(item, "view", None)
                        if item_view is not None and not item_view.is_finished():
                            if _is_stale_view_instance(item_view):
                                try:
                                    item_view._norosi_superseded = True
                                except Exception:
                                    pass
                                try:
                                    vs.remove_view(item_view)
                                except Exception:
                                    pass
                                try:
                                    item_view.stop()
                                except Exception:
                                    pass
                                msg_bucket.pop(key, None)
                                # ViewStore.dispatch_view()가 이미 이번 클릭의 콜백을 예약했으므로 True 반환 (이중 ack 방지)
                                return True
                            return True
                        # 종료되었거나 유실된 뷰 엔트리는 즉시 정리하여 폴백 복구 허용
                        msg_bucket.pop(key, None)
                none_bucket = views.get(None)
                if isinstance(none_bucket, dict) and key in none_bucket:
                    item = none_bucket.get(key)
                    item_view = getattr(item, "view", None)
                    if item_view is not None and not item_view.is_finished():
                        if _is_stale_view_instance(item_view):
                            try:
                                item_view._norosi_superseded = True
                            except Exception:
                                pass
                            try:
                                vs.remove_view(item_view)
                            except Exception:
                                pass
                            try:
                                item_view.stop()
                            except Exception:
                                pass
                            none_bucket.pop(key, None)
                            # ViewStore.dispatch_view()가 이미 이번 클릭의 콜백을 예약했으므로 True 반환 (이중 ack 방지)
                            return True
                        return True
                    none_bucket.pop(key, None)
        except Exception:
            pass
        return False

    def attach_view_to_message(self, view: discord.ui.View, message_id: Optional[int] = None):
        """
        메모리 유실된 뷰를 디스코드 ViewStore에 안전하게 등록합니다.
        timeout 유무와 무관하게 message_id에 바인딩하여 후속 클릭이 네이티브로 동작하게 합니다.
        """
        core.revive_view_if_stopped(view)
        try:
            vs = getattr(getattr(self, "_connection", None), "_view_store", None)
            if vs and message_id is not None:
                old_v = getattr(vs, "_synced_message_views", {}).get(message_id)
                if old_v is not None and old_v is not view:
                    old_v._norosi_superseded = True
                    try:
                        vs.remove_view(old_v)
                    except Exception:
                        pass
                    try:
                        old_v.stop()
                    except Exception:
                        pass
                vs.add_view(view, message_id)
                core.sync_v2_overflow_view_store(view, discord.Object(id=message_id), state=getattr(self, "_connection", None))
            elif vs:
                vs.add_view(view, None)
            else:
                self.add_view(view, message_id=message_id)
        except Exception:
            try:
                self.add_view(view, message_id=message_id)
            except Exception:
                pass

    def refresh_views_after_reload(self) -> int:
        """확장 모듈 리로드 후 ViewStore(_views 및 _synced_message_views)의 구버전·종료 View를 정리하고 전역 지속 View를 재등록합니다."""
        purged = 0
        try:
            vs = getattr(getattr(self, "_connection", None), "_view_store", None)
            if vs is not None:
                candidates: dict[int, discord.ui.View] = {}
                synced = getattr(vs, "_synced_message_views", None)
                if isinstance(synced, dict):
                    for v in list(synced.values()):
                        if isinstance(v, discord.ui.View):
                            candidates[id(v)] = v
                views_map = getattr(vs, "_views", None)
                if isinstance(views_map, dict):
                    for bucket in list(views_map.values()):
                        if isinstance(bucket, dict):
                            for item in list(bucket.values()):
                                iv = getattr(item, "view", None)
                                if isinstance(iv, discord.ui.View):
                                    candidates[id(iv)] = iv

                stale_views: list[discord.ui.View] = []
                for v in candidates.values():
                    cls_n = v.__class__.__name__
                    latest_c = core.SAFE_VIEW_REGISTRY.get(cls_n)
                    is_stale_cls = latest_c is not None and v.__class__ is not latest_c
                    is_done_view = False
                    try:
                        is_done_view = bool(v.is_finished())
                    except Exception:
                        pass
                    if is_stale_cls or is_done_view:
                        stale_views.append(v)

                stale_obj_ids = {id(v) for v in stale_views}
                for old_v in stale_views:
                    purged += 1
                    try:
                        old_v._norosi_superseded = True
                    except Exception:
                        pass
                    try:
                        vs.remove_view(old_v)
                    except Exception:
                        pass
                    try:
                        old_v.stop()
                    except Exception:
                        pass

                if isinstance(views_map, dict) and stale_obj_ids:
                    for b_key, bucket in list(views_map.items()):
                        if not isinstance(bucket, dict):
                            continue
                        for c_key, item in list(bucket.items()):
                            iv = getattr(item, "view", None)
                            if iv is None or id(iv) in stale_obj_ids:
                                bucket.pop(c_key, None)
                        if not bucket:
                            views_map.pop(b_key, None)

                if isinstance(synced, dict) and stale_obj_ids:
                    for mid, v in list(synced.items()):
                        if v is None or id(v) in stale_obj_ids:
                            synced.pop(mid, None)
        except Exception as e:
            print(f"⚠️ [ViewStore 리로드 정리 예외] {e}", flush=True)

        try:
            from cogs.dday import PostedBirthdayBoardView
            self.add_view(PostedBirthdayBoardView())
        except Exception as e:
            print(f"ℹ️ 생일 전광판 지속 View 재등록 건너뜀: {e}", flush=True)

        try:
            from cogs.roles import PersistentReactionRoleView
            cached_d = core.get_cached_data_ro()
            for mid_s, cfg in core.as_dict(cached_d.get("reaction_roles")).items():
                if not isinstance(cfg, dict):
                    continue
                if str(cfg.get("trigger_mode") or "both").lower() == "emoji":
                    continue
                r_list = cfg.get("roles", [])
                if r_list and str(mid_s).isdigit():
                    self.add_view(PersistentReactionRoleView(r_list), message_id=int(mid_s))
        except Exception as e:
            print(f"ℹ️ 반응역할 지속 View 재등록 건너뜀: {e}", flush=True)

        try:
            from cogs.tickets import TicketPanelV2View, TicketWelcomeV2View, TicketCloseSummaryV2View
            self.add_view(TicketPanelV2View({}))
            self.add_view(TicketWelcomeV2View({"channel_id": 0, "opener_id": 0, "number": 0, "status": "open"}, {}))
            self.add_view(TicketCloseSummaryV2View({"channel_id": 0, "opener_id": 0, "number": 0, "status": "closed"}, {}))
        except Exception as e:
            print(f"ℹ️ 티켓 V2 지속 View 재등록 건너뜀: {e}", flush=True)

        try:
            from cogs.forum import ForumBoardPanelV2View, ForumPostControlV2View
            self.add_view(ForumBoardPanelV2View({}))
            self.add_view(ForumPostControlV2View({"thread_id": 0}, {}))
        except Exception as e:
            print(f"ℹ️ 스레드 포럼 V2 지속 View 재등록 건너뜀: {e}", flush=True)

        return purged

    async def on_interaction(self, interaction: discord.Interaction):
        """
        컴포넌트(버튼, 드롭다운 메뉴) 상호작용 발생 시
        코드 반영이나 봇 재시작으로 인해 ViewStore에서 유실된 이전 버튼을 지능적으로 복구·실행합니다.
        """
        try:
            uid = getattr(getattr(interaction, "user", None), "id", 0) or 0
            if interaction.type == discord.InteractionType.application_command:
                cmd_nm = getattr(getattr(interaction, "command", None), "name", "") or str((interaction.data or {}).get("name") or "")
                if cmd_nm:
                    core.record_feature_usage(f"/{cmd_nm}", uid)
            elif interaction.type == discord.InteractionType.component:
                cid = str((interaction.data or {}).get("custom_id") or "")
                if cid.startswith("norosi:"):
                    parts = cid.split(":")
                    tag = f"{parts[1]}:{parts[2]}" if len(parts) >= 3 else cid[:40]
                    core.record_feature_usage(tag, uid)
                elif cid.startswith("rr_btn_"):
                    core.record_feature_usage("ReactionRole:toggle", uid)
                elif cid:
                    for pref, v_nm in _LEGACY_PREFIX_VIEW_MAP.items():
                        if cid.startswith(pref):
                            core.record_feature_usage(f"{v_nm}:action", uid)
                            break
        except Exception:
            pass

        if interaction.type in (discord.InteractionType.component, discord.InteractionType.modal_submit):
            # 1. 이미 응답 완료되었거나 유효하지 않은 인터랙션 즉시 패스
            if interaction.response.is_done():
                return

            if interaction.type == discord.InteractionType.component:
                # 1-1. 어떤 await 보다 먼저 동기 검사: ViewStore.dispatch_view()가 이미 이번 클릭의 태스크를 예약했으면 중복 처리 차단
                if self.is_component_handled_by_view_store(interaction):
                    return

                # 1-2. 동일한 인터랙션 중복 실행 방지 (Snowflake id 기반)
                i_id = getattr(interaction, "id", None)
                if i_id:
                    if i_id in self._handled_interaction_ids:
                        return
                    self._handled_interaction_ids[i_id] = time.time()
                    if len(self._handled_interaction_ids) > 1000:
                        for _ in range(200):
                            self._handled_interaction_ids.popitem(last=False)

            # 2. 점검 모드 및 실시간 핫리로드 가드 (봇 주인은 항상 통과; 정상 상태에서는 즉시 통과)
            try:
                hot_reloading = bool(getattr(self, "_hot_reload_in_progress", False))
                maint = core.get_maintenance_mode()
                maint_enabled = bool(maint.get("enabled"))
                if hot_reloading or maint_enabled:
                    is_owner = await self.is_bot_owner_user(interaction.user)
                    if not is_owner:
                        if hot_reloading:
                            await core.safe_send_response(
                                interaction,
                                "🚧 **현재 봇 실시간 코드 업데이트를 반영하는 중입니다.**\n-# 약 5초 후 다시 버튼을 눌러 주세요!",
                                ephemeral=True,
                            )
                            return
                        await core.safe_send_response(
                            interaction,
                            core.build_maintenance_block_message(maint),
                            ephemeral=True,
                        )
                        return
            except Exception:
                pass

            if interaction.type != discord.InteractionType.component:
                return

            if interaction.response.is_done():
                return

            if (interaction.data or {}).get("component_type") == 26:
                try:
                    msg_obj = getattr(interaction, "message", None)
                    mid = getattr(msg_obj, "id", None)
                    cid = str((interaction.data or {}).get("custom_id") or "")
                    vs = getattr(getattr(self, "_connection", None), "_view_store", None)
                    if mid is not None and cid and vs is not None:
                        live_view = getattr(vs, "_synced_message_views", {}).get(mid)
                        if (
                            live_view is not None
                            and isinstance(live_view, (core.SafeView, core.SafeLayoutView))
                            and not live_view.is_finished()
                            and core.SAFE_VIEW_REGISTRY.get(live_view.__class__.__name__, live_view.__class__) is live_view.__class__
                        ):
                            target_item = next(
                                (ch for ch in live_view.walk_children() if getattr(ch, "custom_id", None) == cid),
                                None,
                            )
                            if target_item is not None and target_item.is_dispatchable():
                                task = live_view._dispatch_item(target_item, interaction)
                                if task is not None:
                                    vs.add_task(task)
                                return
                except Exception:
                    pass

            await self.handle_persistent_button_fallback(interaction)

    @staticmethod
    def _safe_refresh_component_state(item, interaction: discord.Interaction, label: str) -> None:
        if hasattr(item, "_refresh_state"):
            try:
                item._refresh_state(interaction, interaction.data)
            except Exception as err:
                core.record_runtime_error(f"refresh_state:{label}", err)
                print(f"⚠️ [컴포넌트 상태 갱신 예외] {label}: {err}", flush=True)

    async def handle_persistent_button_fallback(self, interaction: discord.Interaction):
        """
        봇 재시작 또는 코드 업데이트로 인해 discord.py의 메모리 ViewStore에서 유실된
        모든 이전 버튼 및 UI 상호작용을 지능적으로 복구·실행하여 '먹통 현상'을 영구 차단합니다.
        (단, 수정/삭제된 명령어의 버튼은 정중한 안내 메시지로 전환)
        """
        if interaction.response.is_done():
            return
        custom_id = str(interaction.data.get("custom_id", "") or "").strip()
        msg = interaction.message

        # 1. 반응역할 버튼 (rr_btn_{role_id})
        if custom_id.startswith("rr_btn_"):
            try:
                from cogs.roles import PersistentRoleButton
                role_id = int(custom_id.replace("rr_btn_", "").strip())
                btn = PersistentRoleButton(role_id=role_id, label="역할")
                if interaction.response.is_done():
                    return
                await btn.callback(interaction)
                return
            except Exception as e:
                print(f"⚠️ [반응역할 폴백 예외] {e}", flush=True)

        # 1b. 다중 1:1 문의 티켓 패널 버튼 (norosi:TicketPanelView:open_ticket[:panel_id])
        if custom_id == "norosi:TicketPanelView:open_ticket" or custom_id.startswith("norosi:TicketPanelView:open_ticket:"):
            try:
                from cogs.tickets import _handle_open_ticket_click
                pid = custom_id.split(":", 3)[3].strip() if custom_id.count(":") >= 3 else "default"
                if interaction.response.is_done():
                    return
                await _handle_open_ticket_click(interaction, panel_id=pid or "default")
                return
            except Exception as e:
                print(f"⚠️ [티켓 패널 폴백 예외] {e}", flush=True)

        # 1c. 스레드 포럼 게시판 패널 / 게시글 컨트롤 버튼 (norosi:ForumBoardPanelV2View:* / norosi:ForumPostControlV2View:*)
        if custom_id.startswith("norosi:ForumBoardPanelV2View:") or custom_id.startswith("norosi:ForumPostControlV2View:"):
            try:
                from cogs.forum import handle_forum_persistent_component
                if interaction.response.is_done():
                    return
                handled = await handle_forum_persistent_component(interaction, custom_id)
                if handled:
                    return
            except Exception as e:
                print(f"⚠️ [스레드 포럼 폴백 예외] {e}", flush=True)

        # 2. 레거시/단축 프리픽스 정규화 및 결정론적 커스텀 ID 패턴: norosi:{ViewClassName}:{item_name}
        orig_custom_id = custom_id
        for pfx, v_cls_name in _LEGACY_PREFIX_VIEW_MAP.items():
            if custom_id.startswith(pfx):
                custom_id = f"norosi:{v_cls_name}:{custom_id.split(':', 1)[1]}"
                break

        if custom_id.startswith("norosi:"):
            parts = custom_id.split(":", 2)
            if len(parts) >= 3:
                view_name = parts[1]
                item_name = parts[2]
                if view_name == "FishingCastView" and item_name == "btn_open_market":
                    try:
                        from cogs.fishing import FishingMarketView
                        await core.safe_defer(interaction, ephemeral=True)
                        mv = FishingMarketView(interaction.user, interaction.guild_id or 0)
                        msg = await core.send_v2(interaction.followup, embed=mv.build_embed(), view=mv, ephemeral=True, wait=True)
                        mv.message = msg
                        return
                    except Exception as ex:
                        print(f"⚠️ [낚시 시세 호환 폴백 예외] {ex}", flush=True)
                view_cls = core.SAFE_VIEW_REGISTRY.get(view_name)
                if view_cls:
                    try:
                        view = core.reconstruct_safe_view(view_cls, interaction)
                        if view:
                            all_children = list(view.walk_children()) if hasattr(view, "walk_children") else list(view.children)
                            target_item = None
                            for child in all_children:
                                if getattr(child, "custom_id", None) in (custom_id, orig_custom_id):
                                    target_item = child
                                    break
                            if not target_item:
                                for child in all_children:
                                    cb_name = getattr(getattr(child, "callback", None), "__name__", "")
                                    if (
                                        cb_name
                                        and cb_name not in ("callback", "_ViewCallback")
                                        and (cb_name == item_name or item_name.startswith(f"{cb_name}_r"))
                                    ):
                                        target_item = child
                                        break
                                    if type(child).__name__ == item_name:
                                        target_item = child
                                        break
                                    if getattr(child, "label", None) == item_name:
                                        target_item = child
                                        break
                                    ph = getattr(child, "placeholder", None) or ""
                                    if ph and (ph == item_name or ph[:30] == item_name[:30]):
                                        target_item = child
                                        break
                                    child_cid = getattr(child, "custom_id", "") or ""
                                    if child_cid.endswith(f":{item_name}"):
                                        target_item = child
                                        break
                                    if (
                                        view_name == "Settings"
                                        and (item_name == "nav_back" or item_name.startswith("nav_back:"))
                                        and child_cid.startswith("norosi:Settings:nav_back")
                                    ):
                                        target_item = child
                                        break
                                    if (
                                        view_name == "CharacterCostumeWardrobeView"
                                        and item_name in ("btn_stage_normal", "btn_stage_trained")
                                        and child_cid.endswith(":btn_stage_toggle")
                                    ):
                                        target_item = child
                                        break
                            comp_type = interaction.data.get("component_type")
                            if not target_item and comp_type in (3, 5, 6, 7, 8):
                                _COMP_TYPE_CLS = {
                                    3: discord.ui.Select,
                                    5: discord.ui.UserSelect,
                                    6: discord.ui.RoleSelect,
                                    7: discord.ui.MentionableSelect,
                                    8: discord.ui.ChannelSelect,
                                }
                                exact_cls = _COMP_TYPE_CLS.get(comp_type)
                                typed_children = [
                                    c for c in all_children
                                    if exact_cls is not None and isinstance(c, exact_cls)
                                ]
                                if len(typed_children) == 1:
                                    target_item = typed_children[0]
                                elif comp_type == 3 and len(typed_children) > 1:
                                    submitted_vals = {
                                        str(v) for v in (interaction.data.get("values") or []) if v is not None
                                    }
                                    if submitted_vals:
                                        for cand in typed_children:
                                            opt_vals = {
                                                str(getattr(o, "value", ""))
                                                for o in (getattr(cand, "options", None) or [])
                                            }
                                            if submitted_vals.issubset(opt_vals):
                                                target_item = cand
                                                break
                                if not target_item:
                                    select_children = [
                                        c for c in all_children
                                        if isinstance(
                                            c,
                                            (
                                                discord.ui.Select,
                                                discord.ui.UserSelect,
                                                discord.ui.RoleSelect,
                                                discord.ui.ChannelSelect,
                                                discord.ui.MentionableSelect,
                                            ),
                                        )
                                    ]
                                    if len(select_children) == 1:
                                        target_item = select_children[0]
                            if not target_item and callable(getattr(view, "_page_num_on_select", None)):
                                m_page = re.search(r":(?:pnum|p|catpage_[a-z]+):(\d+)$", custom_id)
                                if m_page:
                                    try:
                                        allowed = await view.interaction_check(interaction)
                                    except Exception as chk_err:
                                        core.record_runtime_error(f"{view_name}.interaction_check:page", chk_err)
                                        print(f"⚠️ [권한 확인 예외] {view_name}: {chk_err}", flush=True)
                                        allowed = False
                                        await core.safe_send_response(
                                            interaction,
                                            "⚠️ 권한 확인 중 오류가 발생했습니다. 잠시 후 다시 시도해 주세요.",
                                            ephemeral=True,
                                        )
                                    if not allowed or interaction.response.is_done():
                                        return
                                    await view._page_num_on_select(interaction, int(m_page.group(1)))
                                    if msg and not view.is_finished():
                                        self.attach_view_to_message(view, message_id=msg.id)
                                    return
                            if target_item and hasattr(target_item, "callback"):
                                try:
                                    allowed = await view.interaction_check(interaction)
                                except Exception as chk_err:
                                    core.record_runtime_error(f"{view_name}.interaction_check", chk_err)
                                    print(f"⚠️ [권한 확인 예외] {view_name}: {chk_err}", flush=True)
                                    allowed = False
                                    await core.safe_send_response(
                                        interaction,
                                        "⚠️ 권한 확인 중 오류가 발생했습니다. 잠시 후 다시 시도해 주세요.",
                                        ephemeral=True,
                                    )
                                if not allowed or interaction.response.is_done():
                                    return
                                self._safe_refresh_component_state(target_item, interaction, f"{view_name}.{item_name}")
                                if interaction.response.is_done():
                                    return
                                try:
                                    await target_item.callback(interaction)
                                except Exception as cb_err:
                                    cb_code = getattr(cb_err, "code", None)
                                    if isinstance(cb_err, discord.InteractionResponded) or (isinstance(cb_err, discord.HTTPException) and cb_code == 40060):
                                        print(f"ℹ️ [중복 응답 무시(40060)] {view_name}.{item_name}: 이미 처리된 인터랙션입니다.", flush=True)
                                        return
                                    if isinstance(cb_err, discord.HTTPException) and cb_code == 10062:
                                        try:
                                            interaction._norosi_expired_10062 = True
                                        except Exception:
                                            pass
                                        print(f"ℹ️ [만료 인터랙션 무시(10062)] {view_name}.{item_name}: 디스코드 응답 제한(3초)이 초과된 요청입니다.", flush=True)
                                        return
                                    core.record_runtime_error(f"{view_name}.{item_name}", cb_err)
                                    print(f"⚠️ [norosi 버튼 콜백 실행 예외] {view_name}.{item_name}: {type(cb_err).__name__}: {cb_err}", flush=True)
                                    traceback.print_exc()
                                    await core.safe_send_response(
                                        interaction,
                                        "⚠️ 버튼 처리 중 일시적인 오류가 발생했습니다. 잠시 후 다시 시도해 주세요.",
                                        ephemeral=True,
                                    )
                                if msg and not view.is_finished():
                                    vs = getattr(getattr(self, "_connection", None), "_view_store", None)
                                    synced = getattr(vs, "_synced_message_views", {}).get(msg.id) if vs else None
                                    if synced is None or synced is view or synced.is_finished():
                                        self.attach_view_to_message(view, message_id=msg.id)
                                return
                    except Exception as e:
                        core.record_runtime_error(f"{view_name}.{item_name}:restore", e)
                        print(f"⚠️ [norosi 뷰 복구 예외] {view_name}.{item_name}: {e}", flush=True)

        # 3. 코드 반영 전 구버전 메시지(랜덤 hex custom_id) 지능형 매칭 및 복구
        if msg:
            embed_text = core.extract_message_text(msg)

            clicked_label = ""
            component_type = interaction.data.get("component_type", 2)
            for row in core.flatten_v2_action_rows(msg):
                for child in getattr(row, "children", []):
                    if getattr(child, "custom_id", None) == custom_id:
                        clicked_label = getattr(child, "label", "") or ""
                        break

            # 3-1. 음성채널 자동재생 대시보드 (리모컨)
            if "순차 자동재생 대시보드" in embed_text or "실시간 스트리밍 중" in embed_text or "실시간 리모컨" in embed_text:
                if interaction.guild is None:
                    return
                try:
                    _music_mod = importlib.import_module("cogs.music")
                    player = _music_mod.get_voice_player(self, interaction.guild)
                    view = _music_mod.VoicePlayerControlView(player)
                    view.message = msg
                    target_btn = None

                    cl = clicked_label.lower()
                    if "이전" in cl:
                        target_btn = view.prev_track_btn
                    elif "일시정지" in cl or "재생" in cl:
                        target_btn = view.pause_resume_btn
                    elif "다음" in cl:
                        target_btn = view.next_track_btn
                    elif "순환" in cl or "반복" in cl:
                        target_btn = view.loop_btn
                    elif "정지" in cl or "퇴장" in cl:
                        target_btn = view.stop_btn
                    elif "-15%" in cl:
                        target_btn = view.vol_down_btn
                    elif "+15%" in cl:
                        target_btn = view.vol_up_btn
                    elif "셔플" in cl:
                        target_btn = view.shuffle_queue_btn
                    elif "취침" in cl or "타이머" in cl:
                        target_btn = view.sleep_timer_btn
                    elif "담기" in cl or "스크랩" in cl:
                        target_btn = view.grab_current_track_btn
                    elif "헤드셋" in cl:
                        target_btn = view.toggle_deaf_btn
                    elif "재연결" in cl or "새로고침" in cl:
                        target_btn = view.refresh_audio_btn
                    elif "배속" in cl:
                        target_btn = view.speed_toggle_btn
                    elif "24/7" in cl or "상주" in cl:
                        target_btn = view.toggle_247_btn
                    elif component_type in (3, 5, 6, 7, 8):
                        target_btn = view.jump_select

                    if target_btn and hasattr(target_btn, "callback"):
                        self._safe_refresh_component_state(target_btn, interaction, f"legacy_voice:{clicked_label}")
                        try:
                            await target_btn.callback(interaction)
                        except Exception as cb_err:
                            print(f"⚠️ [음성 플레이어 콜백 예외] {cb_err}", flush=True)
                            await core.safe_send_response(interaction, "⚠️ 버튼 처리 중 일시적인 오류가 발생했습니다. 잠시 후 다시 시도해 주세요.", ephemeral=True)
                        if msg:
                            self.attach_view_to_message(view, message_id=msg.id)
                        return
                except Exception as e:
                    print(f"⚠️ [음성 플레이어 리모컨 구버전 복구 예외] {e}", flush=True)

            # 3-2. 올인원 통합 설정 (/설정) & 마스터 대시보드
            if "통합 설정" in embed_text or "마스터 대시보드" in embed_text or "norosi 통합 제어" in embed_text:
                try:
                    from cogs.dashboard import MasterDashboardView
                    data = core.get_cached_data()
                    view = MasterDashboardView(self, interaction.user, interaction.guild, data)
                    view.message = msg
                    try:
                        view._restore_from_message(interaction)
                    except Exception:
                        pass

                    if component_type in (3, 5, 6, 7, 8):
                        sel_val = (interaction.data.get("values") or [None])[0] if isinstance(interaction.data, dict) else None
                        select_children = [c for c in view.children if isinstance(c, discord.ui.Select)]
                        target_sel = None
                        for child in select_children:
                            if sel_val is not None and any(getattr(opt, "value", None) == sel_val for opt in getattr(child, "options", [])):
                                target_sel = child
                                break
                        if target_sel is None and select_children:
                            target_sel = select_children[0]
                        if target_sel is not None:
                            self._safe_refresh_component_state(target_sel, interaction, "legacy_dashboard:select")
                            try:
                                await target_sel.callback(interaction)
                            except Exception as cb_err:
                                print(f"⚠️ [마스터 대시보드 셀렉트 콜백 예외] {cb_err}", flush=True)
                                await core.safe_send_response(interaction, "⚠️ 메뉴 처리 중 일시적인 오류가 발생했습니다. 잠시 후 다시 시도해 주세요.", ephemeral=True)
                            if msg:
                                self.attach_view_to_message(view, message_id=msg.id)
                            return
                    elif "새로고침" in clicked_label:
                        try:
                            await view._on_refresh_clicked(interaction)
                        except Exception as cb_err:
                            print(f"⚠️ [마스터 대시보드 새로고침 콜백 예외] {cb_err}", flush=True)
                            await core.safe_send_response(interaction, "⚠️ 새로고침 중 일시적인 오류가 발생했습니다. 잠시 후 다시 시도해 주세요.", ephemeral=True)
                        if msg:
                            self.attach_view_to_message(view, message_id=msg.id)
                        return
                    else:
                        for child in view.children:
                            if getattr(child, "label", None) == clicked_label:
                                self._safe_refresh_component_state(child, interaction, f"legacy_dashboard:{clicked_label}")
                                try:
                                    await child.callback(interaction)
                                except Exception as cb_err:
                                    print(f"⚠️ [마스터 대시보드 버튼 콜백 예외] {cb_err}", flush=True)
                                    await core.safe_send_response(interaction, "⚠️ 버튼 처리 중 일시적인 오류가 발생했습니다. 잠시 후 다시 시도해 주세요.", ephemeral=True)
                                if msg:
                                    self.attach_view_to_message(view, message_id=msg.id)
                                return
                except Exception as e:
                    print(f"⚠️ [마스터 대시보드 구버전 복구 예외] {e}", flush=True)

            # 3-3. 플레이리스트 보관함 / 스튜디오
            if "플레이리스트 보관함" in embed_text or "플레이리스트 스튜디오" in embed_text:
                try:
                    from cogs.music import PlaylistStudioView
                    data = core.get_cached_data()
                    view = PlaylistStudioView(interaction.user, interaction.user, data)
                    view.message = msg
                    if component_type in (3, 5, 6, 7, 8):
                        sel_val = (interaction.data.get("values") or [None])[0] if isinstance(interaction.data, dict) else None
                        select_children = [c for c in view.children if isinstance(c, discord.ui.Select)]
                        target_sel = next(
                            (c for c in select_children if sel_val is not None and any(getattr(opt, "value", None) == sel_val for opt in getattr(c, "options", []))),
                            select_children[0] if select_children else None,
                        )
                        if target_sel is not None:
                            self._safe_refresh_component_state(target_sel, interaction, "legacy_playlist:select")
                            try:
                                await target_sel.callback(interaction)
                            except Exception as cb_err:
                                print(f"⚠️ [플레이리스트 스튜디오 셀렉트 콜백 예외] {cb_err}", flush=True)
                            if msg:
                                self.attach_view_to_message(view, message_id=msg.id)
                            return
                    for child in view.children:
                        if clicked_label and getattr(child, "label", None) == clicked_label:
                            self._safe_refresh_component_state(child, interaction, f"legacy_playlist:{clicked_label}")
                            try:
                                await child.callback(interaction)
                            except Exception as cb_err:
                                print(f"⚠️ [플레이리스트 스튜디오 콜백 예외] {cb_err}", flush=True)
                            if msg:
                                self.attach_view_to_message(view, message_id=msg.id)
                            return
                except Exception as e:
                    print(f"⚠️ [플레이리스트 스튜디오 구버전 복구 예외] {e}", flush=True)

            # 3-4. 도움말 카테고리
            if "도움말" in embed_text or "명령어 가이드" in embed_text:
                try:
                    from cogs.help import HelpCategoryView
                    view = HelpCategoryView(self, author=interaction.user)
                    view.message = msg
                    if component_type in (3, 5, 6, 7, 8):
                        sel_val = (interaction.data.get("values") or [None])[0] if isinstance(interaction.data, dict) else None
                        select_children = [c for c in view.children if isinstance(c, discord.ui.Select)]
                        target_sel = next(
                            (c for c in select_children if sel_val is not None and any(getattr(opt, "value", None) == sel_val for opt in getattr(c, "options", []))),
                            select_children[0] if select_children else None,
                        )
                        if target_sel is not None:
                            self._safe_refresh_component_state(target_sel, interaction, "legacy_help:select")
                            if not await view.interaction_check(interaction):
                                return
                            try:
                                await target_sel.callback(interaction)
                            except Exception as cb_err:
                                print(f"⚠️ [도움말 셀렉트 콜백 예외] {cb_err}", flush=True)
                            if msg:
                                self.attach_view_to_message(view, message_id=msg.id)
                            return
                except Exception as e:
                    print(f"⚠️ [도움말 구버전 복구 예외] {e}", flush=True)

            # 3-5. 서버 종합 통계
            if (
                "서버 실제 활성도" in embed_text
                or "서버 심층 활성도" in embed_text
                or "서버 종합 통계" in embed_text
                or "서버 통계" in embed_text
            ):
                if interaction.guild is None:
                    return
                try:
                    from cogs.stats import ServerStatsDashboardView
                    data = core.get_cached_data()
                    view = ServerStatsDashboardView(interaction.guild, data)
                    view.message = msg
                    view._restore_from_message(interaction)
                    for child in view.children:
                        if (custom_id and getattr(child, "custom_id", None) == custom_id) or (
                            clicked_label and getattr(child, "label", None) == clicked_label
                        ):
                            self._safe_refresh_component_state(child, interaction, f"legacy_stats:{clicked_label or custom_id}")
                            if not await view.interaction_check(interaction):
                                return
                            try:
                                await child.callback(interaction)
                            except Exception as cb_err:
                                print(f"⚠️ [통계 대시보드 콜백 예외] {cb_err}", flush=True)
                            if msg:
                                self.attach_view_to_message(view, message_id=msg.id)
                            return
                except Exception as e:
                    print(f"⚠️ [통계 대시보드 구버전 복구 예외] {e}", flush=True)

            # 3-6. 출석체크 및 오늘의 운세
            if "출석체크" in clicked_label or "운세" in clicked_label:
                try:
                    from cogs.dday import AttendanceQuickActionView
                    view = AttendanceQuickActionView(self, interaction.user)
                    view.message = msg
                    for child in view.children:
                        if getattr(child, "label", None) == clicked_label:
                            self._safe_refresh_component_state(child, interaction, f"legacy_attendance:{clicked_label}")
                            if not await view.interaction_check(interaction):
                                return
                            try:
                                await child.callback(interaction)
                            except Exception as cb_err:
                                print(f"⚠️ [출석체크 콜백 예외] {cb_err}", flush=True)
                                await core.safe_send_response(interaction, "⚠️ 버튼 처리 중 일시적인 오류가 발생했습니다. 잠시 후 다시 시도해 주세요.", ephemeral=True)
                            if msg:
                                self.attach_view_to_message(view, message_id=msg.id)
                            return
                except Exception as e:
                    print(f"⚠️ [출석체크 버튼 복구 예외] {e}", flush=True)

        # 4. 수정/삭제된 명령어의 버튼이거나 도저히 복구할 수 없는 경우 (사용자가 요청한 예외 케이스)
        # Discord의 붉은색 '이 상호작용에 실패했습니다' 대신 친절한 안내 메시지 송출
        if not interaction.response.is_done():
            try:
                await core.safe_send_response(
                    interaction,
                    "💡 **봇 업데이트 안내:** 이전 버전에서 생성된 패널이거나 변경된 기능의 버튼입니다.\n"
                    "최신 버전으로 정상 이용하시려면 해당 명령어를 다시 실행해 주세요! ✨",
                    ephemeral=True
                )
            except Exception:
                pass

    async def resolve_channel(self, channel_id):
        """캐시 미스 시에도 채널을 안전하게 가져오는 헬퍼 (get_channel -> fetch_channel 폴백)"""
        if not channel_id:
            return None
        try:
            cid = int(channel_id)
        except (ValueError, TypeError):
            return None
        ch = self.get_channel(cid)
        if ch:
            return ch
        try:
            return await self.fetch_channel(cid)
        except Exception:
            return None

    async def _safe_startup_sync(self):
        """
        봇 부팅 시 백그라운드에서 슬래시 명령어를 핵심 11종('/설정', '/도움말', '/출석체크', '/랭크', '/티켓닫기', '/건의', '/후원', '/초대', '/약관', '/데이터삭제', '/서버데이터삭제')으로 단일화하여 동기화합니다.
        기존 길드별 잔류 슬래시 캐시도 정리하여 디스코드에서 핵심 슬래시 명령어 외의 항목이 남지 않게 합니다.
        """
        try:
            kept = self.prune_slash_tree_to_core()
            print(f"🌐 [백그라운드 동기화] 슬래시 명령어 단일화({', '.join('/' + k for k in kept)}) 동기화 시작...", flush=True)
            for g in list(self.guilds):
                try:
                    self.tree.clear_commands(guild=g)
                    await self.tree.sync(guild=g)
                    await asyncio.sleep(0.4)
                except Exception:
                    pass
            synced_cmds = await self.tree.sync()
            synced_names = ", ".join(f"/{c.name}" for c in synced_cmds) or "/설정, /도움말, /출석체크, /랭크, /티켓닫기, /건의, /후원, /초대, /약관, /데이터삭제, /서버데이터삭제"
            print(f"✅ [동기화 완료] 슬래시 명령어 총 {len(synced_cmds)}개({synced_names}) 글로벌 등록 완료!", flush=True)
        except discord.HTTPException as e:
            if e.status == 429:
                print(f"⏳ [동기화 알림] Discord API 속도 제한(429 Rate Limit) 감지: {e}. 백그라운드에서 대기 후 자동 재시도됩니다.", flush=True)
            else:
                print(f"⚠️ [동기화 오류] 슬래시 명령어 등록 중 HTTP 예외: {e}", flush=True)
        except Exception as e:
            print(f"⚠️ [동기화 오류] 백그라운드 명령어 동기화 예외: {e}", flush=True)

    async def prepare_for_shutdown_or_restart(self, close_web: bool = True):
        """종료·재시작 직전에 통계·랭크 버퍼·스터디 음소거·공용 HTTP/웹서버·DB 저장을 안전하게 정리합니다."""
        if getattr(self, "_shutdown_prep_done", False):
            return
        self._shutdown_prep_done = True
        try:
            stats_cog = self.get_cog("StatsCog")
            if stats_cog is not None and hasattr(stats_cog, "_flush_msg_stats"):
                await stats_cog._flush_msg_stats()
            if stats_cog is not None and hasattr(stats_cog, "_flush_rank_stats"):
                await stats_cog._flush_rank_stats(settle_live=True, keep_active=False)
        except Exception as e:
            print(f"⚠️ 종료 전 통계·랭크 버퍼 플러시 오류: {e}", flush=True)

        try:
            import cogs.dday as _dday_mod
            if hasattr(_dday_mod, "cleanup_active_study_sessions"):
                await _dday_mod.cleanup_active_study_sessions(self)
        except Exception as e:
            print(f"⚠️ 종료 전 스터디 음소거 해제 오류: {e}", flush=True)

        try:
            import sns_embed_core as _sns_mod
            if hasattr(_sns_mod, "close_http_session"):
                await _sns_mod.close_http_session()
        except Exception:
            pass

        if close_web and getattr(self, "_web_runner", None) is not None:
            try:
                await self._web_runner.cleanup()
                self._web_runner = None
                self._web_started = False
            except Exception as e:
                print(f"⚠️ 종료 전 웹 서버 정리 오류: {e}", flush=True)

        try:
            await asyncio.to_thread(core.flush_pending_saves)
        except Exception as e:
            print(f"⚠️ 종료 전 데이터 플러시 오류: {e}", flush=True)

    async def close(self):
        """봇 종료(SIGTERM/SIGINT/systemctl restart 등) 시 모든 리소스와 미저장 데이터를 안전 정리합니다."""
        await self.prepare_for_shutdown_or_restart(close_web=True)
        await super().close()

    async def on_ready(self):
        try:
            if getattr(self, "owner_id", None):
                core.register_bot_owner_ids(self.owner_id)
            if getattr(self, "owner_ids", None):
                core.register_bot_owner_ids(*self.owner_ids)
            app_info = getattr(self, "application", None)
            if app_info is None and not core.BOT_OWNER_ID:
                app_info = await self.application_info()
            if app_info is not None:
                if getattr(app_info, "owner", None) and getattr(app_info.owner, "id", None):
                    core.register_bot_owner_ids(app_info.owner.id)
                if getattr(app_info, "team", None) and getattr(app_info.team, "members", None):
                    for tm in app_info.team.members:
                        if getattr(tm, "id", None):
                            core.register_bot_owner_ids(tm.id)
        except Exception:
            pass
        fb_status = "연동됨" if core.get_firebase_endpoint() else "로컬 + 인메모리 캐시 모드"
        print(f"✅ 로그인 완료: {self.user} (이름: norosi | ID: {self.user.id}) | 저장소: {fb_status}", flush=True)

        await self.change_presence(
            status=discord.Status.online,
            activity=discord.Game(name="/설정 · /출석체크 · /도움말")
        )

        if not self._commands_synced:
            self._commands_synced = True
            core.spawn_background_task(self._safe_startup_sync(), name="startup-slash-sync")

        def _migrate_legacy_bdays():
            with core._DATA_LOCK:
                d = core.load_data()
                moved, mgid, mgname = core.migrate_legacy_birthdays_for_guilds_in_data(d, self.guilds)
                if moved > 0:
                    core.save_data(d)
                return moved, mgid, mgname

        try:
            moved_cnt, mgid, mgname = await asyncio.to_thread(_migrate_legacy_bdays)
            if moved_cnt > 0:
                print(f"🎂 [생일 레거시 이관] 기존 생일 {moved_cnt}건을 '{mgname}' ({mgid}) 서버로 이관 완료", flush=True)
        except Exception as e:
            print(f"⚠️ [생일 레거시 이관 오류] {e}", flush=True)

        core.spawn_background_task(self.update_all_dday_channels(), name="startup-dday-sync")

    async def on_guild_join(self, guild: discord.Guild):
        """새 디스코드 서버에 초대되었을 때 블랙리스트 확인 → 길드 명령어 캐시 정리 → 온보딩 안내 발송"""
        try:
            if core.is_guild_blacklisted(guild.id):
                print(f"🚫 [블랙리스트 서버 자동 퇴장] {guild.name} ({guild.id})", flush=True)
                await guild.leave()
                return
        except Exception as e:
            print(f"⚠️ 신규 서버 블랙리스트 확인 오류 ({guild.name}): {e}", flush=True)

        try:
            self.tree.clear_commands(guild=guild)
            await self.tree.sync(guild=guild)
            print(f"✅ 신규 서버 입장 및 중복 길드 명령어 클린업 완료: {guild.name} ({guild.id})", flush=True)
        except Exception as e:
            print(f"⚠️ 신규 서버 명령어 클린업 오류 ({guild.name}): {e}", flush=True)

        try:
            target_ch = guild.system_channel
            me = guild.me
            if not (target_ch and me and target_ch.permissions_for(me).send_messages):
                target_ch = next(
                    (
                        ch for ch in guild.text_channels
                        if me and ch.permissions_for(me).send_messages and ch.permissions_for(me).embed_links
                    ),
                    None,
                )
            if not target_ch:
                return
            emb = discord.Embed(
                title="🔥 norosi (봉화) 봇을 서버에 초대해 주셔서 감사합니다!",
                description=(
                    "모든 기능은 **`/설정`** 또는 **`/도움말`** 명령어에서 버튼으로 이용할 수 있습니다.\n\n"
                    "### 🚀 빠른 시작\n"
                    "• **`/설정`** — 일반 · 고급 · 미니게임 · 개인 통합 대시보드\n"
                    "• **`/출석체크`** — 서버별 하루 1회 출석체크 및 월간 달력\n"
                    "• **`/도움말`** — 전체 기능 목록 및 키워드 검색\n"
                    "-# 건의·약관·데이터삭제·후원은 `/건의` · `/약관` · `/데이터삭제` · `/후원`에서 이용할 수 있습니다."
                ),
                color=discord.Color.from_rgb(244, 114, 182),
                timestamp=datetime.datetime.now(core.KST),
            )
            _bot_avatar_url = getattr(getattr(self.user, "display_avatar", None), "url", None)
            if _bot_avatar_url:
                emb.set_thumbnail(url=_bot_avatar_url)
            emb.set_footer(text=core.FAN_SIMULATOR_DISCLAIMER)
            await core.send_v2(target_ch, embed=emb)
        except Exception as e:
            print(f"⚠️ [on_guild_join 안내 발송 예외] {e}", flush=True)

    async def update_all_dday_channels(self):
        if getattr(self, "_dday_update_running", False):
            return
        self._dday_update_running = True
        try:
            data = await asyncio.to_thread(core.load_data)
            ddays = core.as_dict(data.get("ddays"))
            if not ddays:
                return

            last_renames: dict[int, float] = getattr(self, "_dday_last_rename_ts", None)
            if last_renames is None:
                last_renames = {}
                self._dday_last_rename_ts = last_renames
            if len(last_renames) > 500:
                cutoff_ts = time.monotonic() - 86400.0
                for old_cid in [k for k, v in last_renames.items() if v < cutoff_ts]:
                    last_renames.pop(old_cid, None)
                if len(last_renames) > 2000:
                    last_renames.clear()

            alert_ch_id = core.as_dict(data.get("settings")).get("dday_alert_channel_id")
            alert_channel = await self.resolve_channel(alert_ch_id) if alert_ch_id else None

            for name, info in list(ddays.items()):
                if not isinstance(info, dict):
                    continue
                ch_id = info.get("channel_id")
                if not ch_id:
                    continue
                channel = await self.resolve_channel(ch_id)
                if not channel or "date" not in info:
                    continue

                emoji = info.get("emoji", "🌠")
                plus_one_val = bool(info.get("plus_one", False))
                display_name = core.get_dday_display_name(name, info)
                new_name = core.format_dday_channel_name(display_name, info["date"], emoji, plus_one=plus_one_val)
                if getattr(channel, "name", None) != new_name:
                    now_m = time.monotonic()
                    # 디스코드 채널명 변경 버킷(10분당 2회) 과부하 방지: 동일 채널은 최소 310초 간격 보장
                    if now_m - last_renames.get(channel.id, 0.0) < 310.0:
                        continue
                    try:
                        await channel.edit(name=new_name)
                        last_renames[channel.id] = time.monotonic()
                    except discord.Forbidden:
                        ch_guild_id = getattr(getattr(channel, "guild", None), "id", None) or info.get("guild_id")
                        guild_alert_id = core.get_guild_setting(
                            data,
                            ch_guild_id,
                            "dday_alert_channel_id",
                            fallback_global=(ch_guild_id is None),
                        )
                        target_alert = await self.resolve_channel(guild_alert_id) if guild_alert_id else (alert_channel if ch_guild_id is None else None)
                        if target_alert:
                            try:
                                await core.send_v2(target_alert,
                                    content=f"🚨 **권한 오류:** 봇에게 `{channel.name}` 채널의 **'채널 관리'** 권한이 없습니다."
                                )
                            except Exception:
                                pass
                    except Exception as e:
                        print(f"전광판 업데이트 오류 ({display_name}): {e}", flush=True)
        finally:
            self._dday_update_running = False

    def build_music_embed_and_view(self, track_info: dict, prefs: dict, is_morning: bool = False, custom_title: Optional[str] = None):
        """추천 음악 임베드 및 MusicRecommendView를 생성하는 헬퍼 메서드 (누락되었던 함수 선언부 복원)"""
        plat = track_info.get("platform", "YouTube")
        p_meta = core.PLAYLIST_PLATFORMS.get(plat, core.PLAYLIST_PLATFORMS["YouTube"])
        r, g, b = p_meta["color"]
        embed_color = discord.Color.from_rgb(r, g, b)

        if custom_title:
            title_prefix = f"🎧 {custom_title}"
        else:
            title_prefix = "🎧 오늘의 모닝 추천 음악" if is_morning else "🎧 세카이 감성 추천 음악"

        embed = discord.Embed(
            title=f"{title_prefix} ({p_meta['label']})",
            description=(
                f"### [{track_info['title']}]({track_info['url']})\n"
                f"🎤 **아티스트:** `{track_info['artist']}`\n"
                f"🌐 **플랫폼:** `{p_meta['label']}`"
            ),
            color=embed_color,
            url=track_info["url"],
            timestamp=datetime.datetime.now(core.KST)
        )

        if prefs.get("playlist_url"):
            footer_text = "추천 방식: 지정 플레이리스트 내 랜덤 선곡"
        else:
            cond = []
            if prefs.get("genre"):
                cond.append(f"장르: {prefs['genre']}")
            if prefs.get("artist"):
                cond.append(f"아티스트: {prefs['artist']}")
            footer_text = "추천 조건: " + ", ".join(cond) if cond else "추천 방식: 요일·시간대별 감성 자동 맞춤"

        embed.set_footer(text=f"{footer_text} • 하단 ❤️ 버튼으로 내 보관함에 저장 가능")
        if track_info.get("image"):
            embed.set_thumbnail(url=track_info["image"])

        import cogs.music as _music_mod
        view = _music_mod.MusicRecommendView(track_info, self, prefs, is_morning=is_morning)
        return embed, view

    @tasks.loop(time=datetime.time(hour=0, minute=0, tzinfo=core.KST))
    async def midnight_tasks(self):
        import genshin_core, hsr_core
        await asyncio.gather(
            asyncio.to_thread(core.load_proseka_kr_db),
            asyncio.to_thread(genshin_core.load_genshin_kr_db),
            asyncio.to_thread(hsr_core.load_hsr_kr_db),
            return_exceptions=True,
        )

        now_kst = datetime.datetime.now(core.KST)
        today = now_kst.date()
        tomorrow = today + datetime.timedelta(days=1)

        def _process_midnight_state():
            with core._DATA_LOCK:
                data = core.load_data()
                updated = False
                for _name, info in list(core.as_dict(data.get("ddays")).items()):
                    if not isinstance(info, dict):
                        continue
                    if info.get("repeat"):
                        date_val = info.get("date")
                        if not date_val:
                            continue
                        try:
                            t_date = datetime.datetime.strptime(date_val, "%Y-%m-%d").date()
                        except ValueError:
                            continue
                        if t_date < today:
                            old_target_str = date_val
                            while t_date < today:
                                try:
                                    t_date = t_date.replace(year=t_date.year + 1)
                                except ValueError:
                                    t_date += datetime.timedelta(days=365)
                            info["date"] = t_date.strftime("%Y-%m-%d")
                            info["start_date"] = old_target_str
                            updated = True

                # 자정(00:00 KST) 서버별 멤버 생일 자동 축하 (+500 크리스탈, 연 1회) 및 생일 전날(D-1) 알림
                import calendar
                moved_b, _, _ = core.migrate_legacy_birthdays_for_guilds_in_data(data, getattr(self, "guilds", ()))
                if moved_b > 0:
                    updated = True
                all_bday_rows = core.iter_all_guild_birthdays(data)
                alert_ch_id = core.as_dict(data.get("settings")).get("dday_alert_channel_id")
                bday_notifications = []
                bday_d1_notifications = []

                for g_key, u_key, b_info in all_bday_rows:
                    if not isinstance(b_info, dict):
                        continue
                    b_m = b_info.get("month")
                    b_d = b_info.get("day")
                    is_bday_today = (
                        (b_m == today.month and b_d == today.day)
                        or (not calendar.isleap(today.year) and b_m == 2 and b_d == 29 and today.month == 2 and today.day == 28)
                    )
                    if is_bday_today:
                        if b_info.get("last_celebrated_year") != today.year:
                            try:
                                uid = int(b_info.get("user_id") or u_key)
                            except (ValueError, TypeError):
                                continue
                            b_info["last_celebrated_year"] = today.year
                            uname = b_info.get("user_name", "멤버")
                            prof = core.ensure_user_profile(data, u_key, uname)
                            # 여러 서버에 등록되어 있더라도 크리스탈 보너스는 1년에 1회만 지급
                            crystal_awarded = int(prof.get("last_bday_crystal_year", 0) or 0) != today.year
                            if crystal_awarded:
                                prof["crystals"] = int(prof.get("crystals", 0)) + 500
                                prof["last_bday_crystal_year"] = today.year
                            updated = True

                            g_id_int = int(g_key) if str(g_key).isdigit() else int(b_info.get("guild_id") or 0)
                            g_ch_id = None
                            if g_id_int > 0:
                                g_settings = core.safe_get_dict(data, "guild_settings", str(g_id_int))
                                g_ch_id = g_settings.get("dday_alert_channel_id")

                            dm_immediate = False
                            if int(prof.get("last_bday_dm_year", 0) or 0) != today.year:
                                prof["last_bday_dm_year"] = today.year
                                dm_on = core.is_user_personal_notify_enabled(data, uid, "birthday")
                                dm_immediate = dm_on
                                if dm_on and core.is_in_user_dnd_window(data, uid, now_kst=now_kst):
                                    d_txt = (
                                        f"🎊 <@{uid}>님, 일 년에 단 한 번뿐인 소중한 생일을 진심으로 축하드립니다!\n"
                                        f"🎁 **세카이 생일 축하 보너스:** `+500 💎 크리스탈`이 지급되었습니다! (보유: `{prof['crystals']:,}💎`)"
                                        + (f"\n💬 **생일 소원:** *\"{b_info.get('memo')}\"*" if b_info.get("memo") else "")
                                    )
                                    core.enqueue_user_pending_notify_dm_in_data(
                                        data,
                                        uid,
                                        f"🎂 Happy Birthday! 오늘은 {uname}님의 생일입니다! 🎉",
                                        d_txt,
                                        color_int=0xFF69B4,
                                        dedup_key=f"bday:{today.year}",
                                        footer="방해금지(DND) 시간 종료 후 전달된 알림입니다.",
                                    )
                                    dm_immediate = False

                            bday_notifications.append({
                                "uid": uid,
                                "uname": uname,
                                "guild_id": g_id_int,
                                "crystals": prof["crystals"],
                                "crystal_awarded": crystal_awarded,
                                "memo": b_info.get("memo"),
                                "guild_ch_id": g_ch_id,
                                "dm_enabled": dm_immediate,
                            })

                    is_bday_tomorrow = (
                        (b_m == tomorrow.month and b_d == tomorrow.day)
                        or (not calendar.isleap(tomorrow.year) and b_m == 2 and b_d == 29 and tomorrow.month == 2 and tomorrow.day == 28)
                    )
                    if is_bday_tomorrow and b_info.get("last_d1_notified_year") != tomorrow.year:
                        try:
                            uid = int(b_info.get("user_id") or u_key)
                        except (ValueError, TypeError):
                            continue
                        b_info["last_d1_notified_year"] = tomorrow.year
                        updated = True
                        uname = b_info.get("user_name", "멤버")
                        prof = core.ensure_user_profile(data, u_key, uname)
                        if prof.get("last_bday_d1_dm_date") != tomorrow.isoformat():
                            prof["last_bday_d1_dm_date"] = tomorrow.isoformat()
                            if core.is_user_personal_notify_enabled(data, uid, "birthday_d1"):
                                d1_title = f"🎈 내일은 {uname}님의 생일입니다! (D-1)"
                                d1_desc = (
                                    "내일 자정(00:00 KST)에 생일 축하와 `+500 💎 크리스탈` 선물이 준비되어 있어요!\n"
                                    "소원 메모는 `/설정` ➔ 👤 개인 ➔ `내 생일 & 파트너`에서 서버별로 미리 적어둘 수 있습니다."
                                )
                                if core.is_in_user_dnd_window(data, uid, now_kst=now_kst):
                                    core.enqueue_user_pending_notify_dm_in_data(
                                        data,
                                        uid,
                                        d1_title,
                                        d1_desc,
                                        color_int=0xFF69B4,
                                        dedup_key=f"bday_d1:{tomorrow.isoformat()}",
                                        footer="방해금지(DND) 시간 종료 후 전달된 알림입니다.",
                                    )
                                else:
                                    bday_d1_notifications.append({"uid": uid, "title": d1_title, "desc": d1_desc})

                if updated:
                    core.save_data(data)
                return alert_ch_id, bday_notifications, bday_d1_notifications

        alert_ch_id, bday_notifications, bday_d1_notifications = await asyncio.to_thread(_process_midnight_state)
        alert_ch = await self.resolve_channel(alert_ch_id) if alert_ch_id else None

        for item in bday_notifications:
            uid = item["uid"]
            uname = item["uname"]
            g_id_int = int(item.get("guild_id") or 0)
            bonus_line = (
                f"🎁 **세카이 생일 축하 보너스:** `+500 💎 크리스탈`이 지급되었습니다! (보유: `{item['crystals']:,}💎`)"
                if item.get("crystal_awarded", True)
                else f"🎁 **세카이 생일 축하 보너스:** 올해 `+500 💎` 지급 완료 (보유: `{item['crystals']:,}💎`)"
            )
            bday_embed = discord.Embed(
                title=f"🎂 Happy Birthday! 오늘은 {uname}님의 생일입니다! 🎉",
                description=(
                    f"🎊 <@{uid}>님, 일 년에 단 한 번뿐인 소중한 생일을 진심으로 축하드립니다!\n"
                    f"{bonus_line}"
                    + (f"\n💬 **생일 소원:** *\"{item['memo']}\"*" if item.get("memo") else "")
                ),
                color=discord.Color.from_rgb(255, 105, 180),
                timestamp=datetime.datetime.now(core.KST)
            )
            target_ch = None
            if item.get("guild_ch_id"):
                target_ch = await self.resolve_channel(item["guild_ch_id"])
            if not target_ch and alert_ch:
                ch_guild = getattr(alert_ch, "guild", None)
                ch_gid = getattr(ch_guild, "id", None)
                if ch_guild and (g_id_int == 0 or ch_gid == g_id_int) and ch_guild.get_member(int(uid)):
                    target_ch = alert_ch

            if target_ch:
                try:
                    await core.send_v2(target_ch, content=f"🎉 <@{uid}>님 생일 축하합니다!!", embed=bday_embed)
                except Exception:
                    pass
            if item.get("dm_enabled", False):
                try:
                    user_obj = self.get_user(uid) or await self.fetch_user(uid)
                    if user_obj:
                        await core.send_v2(user_obj, embed=bday_embed)
                except Exception:
                    pass

        for d1_item in bday_d1_notifications:
            try:
                user_obj = self.get_user(d1_item["uid"]) or await self.fetch_user(d1_item["uid"])
                if user_obj:
                    d1_emb = discord.Embed(
                        title=d1_item["title"],
                        description=d1_item["desc"],
                        color=discord.Color.from_rgb(255, 105, 180),
                        timestamp=datetime.datetime.now(core.KST),
                    )
                    d1_emb.set_footer(text="알림 설정: /설정 → 개인 → 알림")
                    await core.send_v2(user_obj, embed=d1_emb)
            except Exception:
                pass

        # 매주 월요일 자정(00:00 KST) 주간 무료 행운 추첨 자동 추첨 및 당첨 발표
        if today.weekday() == 0:
            try:
                import economy_core
                ov = await asyncio.to_thread(economy_core.get_lottery_overview, 0)
                last_draw = ov.get("last_draw") if isinstance(ov.get("last_draw"), dict) else {}
                cur_wk = datetime.datetime.now(core.KST).strftime("%Y-W%W")
                if ov.get("total_tickets", 0) > 0 and last_draw.get("week_key") != cur_wk:
                    draw_rec = await asyncio.to_thread(economy_core.execute_lottery_draw, "auto_monday")
                    win_nums_str = ", ".join(str(x) for x in (draw_rec.get("winning_numbers") or []))
                    winners = draw_rec.get("winners") or []
                    win_lines = [
                        f"• **{w['best_rank']}등** <@{w['user_id']}> (`{w['user_name']}`) — **`+{w['total_prize']:,}💎`**"
                        for w in winners[:5]
                    ] or ["• 이번 회차 당첨자가 없어 1등 상금이 다음 회차로 이월되었습니다!"]
                    lot_embed = discord.Embed(
                        title=f"🎟️ 제 {draw_rec['round']}회차 주간 무료 행운 추첨 결과!",
                        description=(
                            f"🎱 **당첨 번호:** **`[ {win_nums_str} ]`**\n"
                            f"💰 **총 상금 풀:** `{draw_rec['total_pot']:,}💎` · **무료 응모권:** `{draw_rec['ticket_count']:,}장`\n"
                            f"🏆 **1등({draw_rec['rank1_count']}명)** · **2등({draw_rec['rank2_count']}명)** · **3등({draw_rec['rank3_count']}명)**\n\n"
                            + "\n".join(win_lines)
                        ),
                        color=discord.Color.gold(),
                        timestamp=datetime.datetime.now(core.KST),
                    )
                    lot_embed.set_footer(text=f"다음 회차 시작 상금: {draw_rec.get('next_jackpot', 1000):,}💎 (100% 무료 응모) • /설정에서 참여해 보세요!")

                    ann_map = draw_rec.get("announce_channels") or {}
                    sent_lot_chs: set[int] = set()
                    for ch_val in ann_map.values():
                        if ch_val and int(ch_val) not in sent_lot_chs:
                            ch_obj = await self.resolve_channel(int(ch_val))
                            if ch_obj:
                                try:
                                    await core.send_v2(ch_obj, embed=lot_embed)
                                    sent_lot_chs.add(int(ch_val))
                                except Exception:
                                    pass
                    if not sent_lot_chs and alert_ch:
                        try:
                            await core.send_v2(alert_ch, embed=lot_embed)
                        except Exception:
                            pass
                    # 당첨자 개인 DM 알림 (개인 알림 설정 lottery=True인 유저, DND면 지연 큐)
                    if winners:
                        lot_data = await asyncio.to_thread(core.load_data)
                        deferred_lot_dms = []
                        for w in winners:
                            w_uid = int(w.get("user_id") or 0)
                            if w_uid <= 0 or not core.is_user_personal_notify_enabled(lot_data, w_uid, "lottery"):
                                continue
                            lot_title = f"🎉 제 {draw_rec['round']}회차 주간 무료 추첨 {w['best_rank']}등 당첨!"
                            lot_desc = (
                                f"🎱 **당첨 번호:** **`[ {win_nums_str} ]`**\n"
                                f"🎁 **지급 상금:** **`+{w['total_prize']:,}💎`** 가 보유 크리스탈에 자동 지급되었습니다!"
                            )
                            if core.is_in_user_dnd_window(lot_data, w_uid, now_kst=now_kst):
                                deferred_lot_dms.append((w_uid, lot_title, lot_desc))
                                continue
                            try:
                                w_user = self.get_user(w_uid) or await self.fetch_user(w_uid)
                                if w_user:
                                    dm_lot = discord.Embed(
                                        title=lot_title,
                                        description=lot_desc,
                                        color=discord.Color.gold(),
                                        timestamp=datetime.datetime.now(core.KST),
                                    )
                                    dm_lot.set_footer(text="알림 설정: /설정 → 개인 → 알림")
                                    await core.send_v2(w_user, embed=dm_lot)
                            except Exception:
                                pass
                        if deferred_lot_dms:
                            def _save_deferred_lot():
                                with core._DATA_LOCK:
                                    fresh = core.load_data()
                                    for d_uid, d_title, d_desc in deferred_lot_dms:
                                        core.enqueue_user_pending_notify_dm_in_data(
                                            fresh,
                                            d_uid,
                                            d_title,
                                            d_desc,
                                            color_int=0xF59E0B,
                                            dedup_key=f"lot:{draw_rec.get('round', cur_wk)}",
                                            footer="방해금지(DND) 시간 종료 후 전달된 알림입니다.",
                                        )
                                    core.save_data(fresh)
                            await asyncio.to_thread(_save_deferred_lot)
            except Exception as lot_err:
                print(f"⚠️ [주간 무료 행운 추첨 자동 실행 예외] {lot_err}", flush=True)

        # 매일 자정(00:00 KST) 일별 압축 DB 스냅샷 자동 생성 (최근 10일 보관)
        try:
            snap_res = await asyncio.to_thread(core.create_daily_db_snapshot, "auto")
            if snap_res.get("ok"):
                print(
                    f"📦 [자정 자동 스냅샷] DB 압축 백업 완료: {snap_res['filename']} ({snap_res['size_kb']}KB)",
                    flush=True,
                )
        except Exception as snap_err:
            print(f"⚠️ [자정 자동 스냅샷 예외] {snap_err}", flush=True)

        await self.update_all_dday_channels()

        # 채널에 게시된 생일 전광판 자정 자동 갱신
        try:
            from cogs import dday as _dday_cog
            await _dday_cog.refresh_posted_birthday_boards(self)
        except Exception as bb_err:
            print(f"⚠️ [생일 전광판 자정 갱신 예외] {bb_err}", flush=True)

    @midnight_tasks.before_loop
    async def before_midnight_tasks(self):
        await self.wait_until_ready()

    @midnight_tasks.error
    async def on_midnight_tasks_error(self, error: BaseException):
        print(f"⚠️ [자정 스케줄러 예외 포착 — 다음 주기 계속 실행]: {error}", flush=True)

    @tasks.loop(time=datetime.time(hour=7, minute=0, tzinfo=core.KST))
    async def morning_music_alert(self):
        data = await asyncio.to_thread(core.load_data)
        targets: list[tuple[int, dict]] = []
        seen_ch_ids: set[int] = set()

        guild_prefs_map = core.as_dict(data.get("guild_music_prefs"))
        for g_key, g_prefs in guild_prefs_map.items():
            if not isinstance(g_prefs, dict):
                continue
            gid_int = int(g_key) if str(g_key).isdigit() else None
            ch_id = g_prefs.get("channel_id") or core.get_guild_setting(data, gid_int, "dday_alert_channel_id", fallback_global=False)
            if ch_id and int(ch_id) not in seen_ch_ids:
                seen_ch_ids.add(int(ch_id))
                targets.append((int(ch_id), g_prefs))

        # 레거시 단일 전역 music_prefs 폴백 (아직 guild_music_prefs에 포함되지 않은 채널만)
        legacy_prefs = core.as_dict(data.get("music_prefs")) or core.DEFAULT_CONFIG["music_prefs"]
        legacy_ch_id = legacy_prefs.get("channel_id") or core.as_dict(data.get("settings")).get("dday_alert_channel_id")
        if legacy_ch_id and int(legacy_ch_id) not in seen_ch_ids:
            seen_ch_ids.add(int(legacy_ch_id))
            targets.append((int(legacy_ch_id), legacy_prefs))

        for target_ch_id, prefs in targets:
            channel = await self.resolve_channel(target_ch_id)
            if not channel:
                continue
            track_info, error = await core.get_recommended_music(prefs)
            if error or not track_info:
                try:
                    await core.send_v2(channel, content=f"🎧 **오늘의 음악 추천 실패:** {error}")
                except Exception:
                    pass
                continue
            embed, view = self.build_music_embed_and_view(track_info, prefs, is_morning=True)
            try:
                await core.send_v2(channel, "☀️ **좋은 아침입니다! 오늘의 추천 곡을 확인해 보세요.**", embed=embed, view=view)
            except Exception:
                pass

    @morning_music_alert.before_loop
    async def before_morning_music_alert(self):
        await self.wait_until_ready()

    @morning_music_alert.error
    async def on_morning_music_alert_error(self, error: BaseException):
        print(f"⚠️ [아침 음악 알림 루프 예외 포착 — 다음 주기 계속 실행]: {error}", flush=True)

    @tasks.loop(seconds=30)
    async def custom_music_schedules_loop(self):
        now = datetime.datetime.now(core.KST)
        now_hm = now.strftime("%H:%M")
        today_str = now.strftime("%Y-%m-%d")

        def _snapshot_schedules():
            with core._DATA_LOCK:
                data = core.load_data()
                raw_schedules = data.get("music_schedules")
                schedules_snap = copy.deepcopy(raw_schedules) if isinstance(raw_schedules, list) else []
                raw_reminders = data.get("reminders")
                reminders_snap = copy.deepcopy(raw_reminders) if isinstance(raw_reminders, list) else []
                base_prefs_snap = copy.deepcopy(core.as_dict(data.get("music_prefs")) or core.DEFAULT_CONFIG["music_prefs"])
                guild_prefs_snap = copy.deepcopy(core.as_dict(data.get("guild_music_prefs")))
                dm_prefs_snap: dict[str, bool] = {}
                for r in reminders_snap:
                    if isinstance(r, dict) and r.get("user_id"):
                        uk = str(r["user_id"])
                        if uk not in dm_prefs_snap:
                            dm_prefs_snap[uk] = core.is_user_personal_notify_enabled(data, uk, "dday")
                return schedules_snap, reminders_snap, base_prefs_snap, guild_prefs_snap, dm_prefs_snap

        schedules, reminders, base_prefs, guild_prefs_map, dm_prefs_snap = await asyncio.to_thread(_snapshot_schedules)
        if not schedules and not reminders:
            return

        sent_schedule_keys = set()

        for sched in schedules:
            if not isinstance(sched, dict):
                continue
            if sched.get("time") == now_hm and sched.get("last_sent") != today_str:
                ch_id = sched.get("channel_id")
                channel = await self.resolve_channel(ch_id) if ch_id else None
                if channel:
                    gid_s = str(getattr(getattr(channel, "guild", None), "id", 0) or sched.get("guild_id") or "")
                    g_pref = guild_prefs_map.get(gid_s) if gid_s and isinstance(guild_prefs_map.get(gid_s), dict) else None
                    custom_prefs = copy.deepcopy(base_prefs)
                    if g_pref:
                        for pk in ("genre", "playlist_url", "platform"):
                            if g_pref.get(pk) is not None:
                                custom_prefs[pk] = g_pref[pk]
                    if sched.get("genre"):
                        custom_prefs["genre"] = sched["genre"]
                        custom_prefs["playlist_url"] = None
                    track_info, err = await core.get_recommended_music(custom_prefs)
                    if track_info and not err:
                        label = sched.get("name") or f"{now_hm} 맞춤 추천 음악"
                        embed, view = self.build_music_embed_and_view(track_info, custom_prefs, custom_title=label)
                        try:
                            await core.send_v2(channel, f"⏰ **`{label}` 시간이 되어 추천 곡이 도착했습니다!**", embed=embed, view=view)
                        except Exception:
                            pass
                sent_schedule_keys.add((sched.get("name"), sched.get("time"), sched.get("channel_id")))

        # /알림예약 개인 알리미 시각 도달 체크 및 발송
        now_ts = time.time()
        fired_rem_sigs: set[tuple] = set()
        for rem in reminders:
            if not isinstance(rem, dict):
                continue
            if rem.get("trigger_ts", 0) <= now_ts:
                fired_rem_sigs.add((
                    rem.get("id"),
                    rem.get("user_id"),
                    rem.get("channel_id"),
                    rem.get("trigger_ts"),
                    rem.get("content"),
                ))
                uid = rem.get("user_id")
                ch_id = rem.get("channel_id")
                mode = rem.get("mode", "both")
                content_text = rem.get("content", "예약된 알림입니다.")

                rem_embed = discord.Embed(
                    title="⏰ 예약하신 스마트 알림 시간이 되었습니다!",
                    description=(
                        f"📝 **알림 내용:**\n> **{content_text}**\n\n"
                        f"🕒 **예약 시각:** `{rem.get('trigger_str', '-')}`"
                    ),
                    color=discord.Color.from_rgb(0, 204, 221),
                    timestamp=now
                )
                rem_embed.set_footer(text="알림 설정: /설정 → 개인 → 알림")

                dm_allowed = dm_prefs_snap.get(str(uid), True) if uid else True
                sent_dm = False
                dm_attempted = False
                if mode in ("both", "dm") and uid and dm_allowed:
                    dm_attempted = True
                    try:
                        u_obj = self.get_user(uid) or await self.fetch_user(uid)
                        if u_obj:
                            await core.send_v2(u_obj, embed=rem_embed)
                            sent_dm = True
                    except Exception:
                        pass

                # 유저가 개인 알림 DM을 직접 끈 경우(dm_allowed=False)에는 mode=='dm' 비밀 알림을 공개 채널로 폴백하지 않음
                if mode in ("both", "channel") or (mode == "dm" and dm_attempted and not sent_dm):
                    if ch_id:
                        ch_obj = await self.resolve_channel(ch_id)
                        if ch_obj:
                            try:
                                await core.send_v2(ch_obj, content=f"🔔 <@{uid}>님, 예약하신 알림이 도착했습니다!", embed=rem_embed)
                            except Exception:
                                pass

        if sent_schedule_keys or fired_rem_sigs:
            def _save_schedules():
                with core._DATA_LOCK:
                    fresh_data = core.load_data()
                    if sent_schedule_keys:
                        fresh_scheds = fresh_data.get("music_schedules")
                        if isinstance(fresh_scheds, list):
                            for s in fresh_scheds:
                                if isinstance(s, dict) and (s.get("name"), s.get("time"), s.get("channel_id")) in sent_schedule_keys:
                                    s["last_sent"] = today_str
                    if fired_rem_sigs:
                        fresh_raw_reminders = fresh_data.get("reminders")
                        fresh_reminders = [
                            r for r in (fresh_raw_reminders if isinstance(fresh_raw_reminders, list) else [])
                            if isinstance(r, dict) and (
                                r.get("id"),
                                r.get("user_id"),
                                r.get("channel_id"),
                                r.get("trigger_ts"),
                                r.get("content"),
                            ) not in fired_rem_sigs
                        ]
                        fresh_data["reminders"] = fresh_reminders
                    core.save_data(fresh_data)

            await asyncio.to_thread(_save_schedules)

    @custom_music_schedules_loop.before_loop
    async def before_custom_music_loop(self):
        await self.wait_until_ready()

    @custom_music_schedules_loop.error
    async def on_custom_music_schedules_error(self, error: BaseException):
        print(f"⚠️ [예약 알림 스케줄러 예외 포착 — 다음 주기 계속 실행]: {error}", flush=True)

    def _collect_banner_change_dms(
        self,
        data: dict,
        now_kst: Optional[datetime.datetime] = None,
    ) -> tuple[list[tuple[str, dict]], bool]:
        """전역 배너/픽업 전환을 감지하여 구독 유저에게 즉시 발송하거나 방해금지 큐에 적재합니다 (최초 실행 시 조용히 시드)."""
        now = now_kst or datetime.datetime.now(core.KST)
        s_dict = core.ensure_dict_path(data, "settings")
        last_banners = s_dict.get("last_notified_banners")
        if not isinstance(last_banners, dict):
            last_banners = {}
            s_dict["last_notified_banners"] = last_banners

        candidates: list[tuple[str, str, Optional[str], str, str, int]] = []
        # 1) 프로세카
        gp_sekai = core.as_dict(data.get("gacha_pickup"))
        b_type = core.get_active_proseka_banner(gp_sekai)
        sekai_sig = f"{b_type}|{gp_sekai.get('event_id') or gp_sekai.get('event_name') or ''}"
        if b_type == "fes":
            candidates.append((
                "proseka",
                sekai_sig,
                "proseka_fes",
                "🎊 프로세카 컬러풀 페스 배너가 시작되었습니다!",
                "★4·생일 출현율 2배(**6%**) 기간입니다! `/설정` ➔ 미니게임에서 도전해 보세요.",
                0xEC4899,
            ))
        elif b_type == "birthday":
            candidates.append((
                "proseka",
                sekai_sig,
                "proseka_birthday",
                "🎂 프로세카 생일 기념 배너가 시작되었습니다!",
                "생일 한정 스페셜 배너가 열렸습니다. 지금 바로 확인해 보세요!",
                0xF472B6,
            ))
        else:
            candidates.append(("proseka", sekai_sig, None, "", "", 0))

        # 2) 낚시터
        try:
            import fishing_core
            fb = fishing_core.resolve_effective_fishing_banner(data.get("fishing_banner"), now)
            fb_id = str(fb.get("id") or "standard")
            fb_nkey = {
                "all_weather": "fishing_all_weather",
                "star_up": "fishing_star_up",
                "trophy_variant": "fishing_trophy",
            }.get(fb_id)
            candidates.append((
                "fishing",
                fb_id,
                fb_nkey,
                f"{fb.get('emoji', '🎣')} 낚시 [{fb.get('name', '특별 출조')}] 배너가 시작되었습니다!",
                f"적용 효과: {fb.get('short_effect') or fb.get('buff_desc', '')}",
                int(fb.get("discord_color") or 0x38BDF8),
            ))
        except Exception:
            pass

        # 3) 원신
        try:
            import genshin_core
            gp_eff = genshin_core.resolve_effective_genshin_pickup(data.get("genshin_pickup"), now)
            c1 = gp_eff.get("char1")
            c2 = gp_eff.get("char2")
            c1n = c1.get("name", "") if isinstance(c1, dict) else str(c1 or "")
            c2n = c2.get("name", "") if isinstance(c2, dict) else str(c2 or "")
            bname = str(gp_eff.get("banner_name") or "이벤트 기원")
            gi_sig = f"{bname}|{c1n}|{c2n}"
            candidates.append((
                "genshin",
                gi_sig,
                "genshin_pickup",
                "🌠 원신 이벤트 기원 배너가 전환되었습니다!",
                f"현재 픽업: **{bname}**\n• ★5 캐릭터: `{c1n or '없음'}` / `{c2n or '없음'}`",
                0x6366F1,
            ))
        except Exception:
            pass

        # 4) 스타레일
        try:
            import hsr_core
            hp_eff = hsr_core.resolve_effective_hsr_pickup(data.get("hsr_pickup"), now)
            hc1 = hp_eff.get("char1")
            hc2 = hp_eff.get("char2")
            hc1n = hc1.get("name", "") if isinstance(hc1, dict) else str(hc1 or "")
            hc2n = hc2.get("name", "") if isinstance(hc2, dict) else str(hc2 or "")
            hbname = str(hp_eff.get("banner_name") or "이벤트 워프")
            hsr_sig = f"{hbname}|{hc1n}|{hc2n}"
            candidates.append((
                "hsr",
                hsr_sig,
                "hsr_pickup",
                "🚄 스타레일 이벤트 워프가 전환되었습니다!",
                f"현재 픽업: **{hbname}**\n• ★5 캐릭터: `{hc1n or '없음'}` / `{hc2n or '없음'}`",
                0x8B5CF6,
            ))
        except Exception:
            pass

        changed = False
        immediate_dms: list[tuple[str, dict]] = []
        u_profs = core.as_dict(data.get("user_profiles"))

        for game_key, sig, n_key, dm_title, dm_desc, dm_color in candidates:
            prev_sig = last_banners.get(game_key)
            if prev_sig is None:
                last_banners[game_key] = sig
                changed = True
                continue
            if prev_sig == sig:
                continue
            last_banners[game_key] = sig
            changed = True
            if not n_key:
                continue
            for u_key, prof in u_profs.items():
                if not isinstance(prof, dict) or not str(u_key).isdigit():
                    continue
                if not core.is_user_personal_notify_enabled(data, u_key, "banner"):
                    continue
                if n_key not in core.get_user_banner_notify_subs(data, u_key):
                    continue
                if core.is_in_user_dnd_window(data, u_key, now_kst=now):
                    core.enqueue_user_pending_notify_dm_in_data(
                        data,
                        u_key,
                        dm_title,
                        dm_desc,
                        color_int=dm_color,
                        dedup_key=f"banner:{game_key}:{sig}",
                        footer="방해금지(DND) 시간 종료 후 전달된 배너 알림입니다.",
                    )
                elif len(immediate_dms) < 40:
                    immediate_dms.append((
                        str(u_key),
                        {
                            "title": dm_title,
                            "description": dm_desc,
                            "color": dm_color,
                            "footer": "개인 알림 설정에서 배너 구독을 관리할 수 있습니다.",
                        },
                    ))
        return immediate_dms, changed

    @tasks.loop(minutes=10)
    async def personal_notify_loop(self):
        """개인 DM 알림 설정(지연 큐 · 배너 전환 · 농장 · 21시 미출석) 및 방해금지(DND) 시간대를 처리합니다."""
        now = datetime.datetime.now(core.KST)
        today_str = now.strftime("%Y-%m-%d")
        now_ts = time.time()

        def _collect_due_personal_dms():
            farm_due: list[tuple[str, str, int, list[int]]] = []  # (g_key, u_key, ready_cnt, plot_indices)
            att_due: list[str] = []
            deferred_att_uids: list[str] = []
            with core._DATA_LOCK:
                data = core.load_data()
                mutated = False

                # 0) 방해금지(DND) 해제 유저 지연 큐 & 글로벌 배너 전환 감지
                queued_due = core.pop_due_pending_notify_dms_in_data(data, now_kst=now, limit=40)
                if queued_due:
                    mutated = True
                banner_due, banner_changed = self._collect_banner_change_dms(data, now_kst=now)
                if banner_changed:
                    mutated = True

                # 1) 개인 농장 수확 완료 알림 (farm=True, DND 중이면 보류)
                life_all = core.as_dict(data.get("life_users"))
                for g_key, g_map in life_all.items():
                    if not isinstance(g_map, dict):
                        continue
                    for u_key, lu in g_map.items():
                        if not isinstance(lu, dict) or not str(u_key).isdigit():
                            continue
                        if not core.is_user_personal_notify_enabled(data, u_key, "farm"):
                            continue
                        if core.is_in_user_dnd_window(data, u_key, now_kst=now):
                            continue
                        plots = lu.get("plots")
                        if not isinstance(plots, list):
                            continue
                        ready_idxs = []
                        for idx, p in enumerate(plots):
                            if (
                                isinstance(p, dict)
                                and p.get("seed_id")
                                and float(p.get("ready_at", 0) or 0) <= now_ts
                                and not p.get("harvest_dm_notified")
                            ):
                                ready_idxs.append(idx)
                        if ready_idxs:
                            farm_due.append((str(g_key), str(u_key), len(ready_idxs), ready_idxs))

                # 2) 저녁 21시(KST) 미출석 리마인드 (attendance=True, DND 중이면 지연 큐)
                if now.hour == 21:
                    u_profs = core.as_dict(data.get("user_profiles"))
                    for u_key, prof in u_profs.items():
                        if not isinstance(prof, dict) or not str(u_key).isdigit():
                            continue
                        if not core.is_user_personal_notify_enabled(data, u_key, "attendance"):
                            continue
                        if prof.get("last_att_dm_date") == today_str:
                            continue
                        g_att = core.as_dict(prof.get("attendance"))
                        if int(g_att.get("total_days", 0) or 0) <= 0:
                            continue
                        if g_att.get("last_date") == today_str:
                            continue
                        if core.is_in_user_dnd_window(data, u_key, now_kst=now):
                            core.enqueue_user_pending_notify_dm_in_data(
                                data,
                                u_key,
                                "📅 오늘 출석체크를 아직 하지 않으셨어요!",
                                "자정이 지나기 전에 `/출석체크`를 완료하고 연속 출석 기록을 이어가 보세요.",
                                color_int=0x38BDF8,
                                dedup_key=f"att:{today_str}",
                                footer="방해금지(DND) 시간 종료 후 전달된 알림입니다.",
                            )
                            prof["last_att_dm_date"] = today_str
                            deferred_att_uids.append(str(u_key))
                            mutated = True
                        else:
                            att_due.append(str(u_key))
                        if len(att_due) + len(deferred_att_uids) >= 40:
                            break

                if mutated:
                    core.save_data(data)
            return farm_due[:40], att_due, queued_due + banner_due

        farm_due, att_due, generic_due = await asyncio.to_thread(_collect_due_personal_dms)
        if not farm_due and not att_due and not generic_due:
            return

        sent_farm_marks: list[tuple[str, str, list[int]]] = []
        sent_att_uids: list[str] = []

        for u_key, dm_item in generic_due:
            try:
                u_obj = self.get_user(int(u_key)) or await self.fetch_user(int(u_key))
                if u_obj:
                    g_emb = discord.Embed(
                        title=str(dm_item.get("title") or "🔔 개인 알림")[:256],
                        description=str(dm_item.get("description") or "")[:4096],
                        color=int(dm_item.get("color") or 0x38BDF8),
                        timestamp=now,
                    )
                    if dm_item.get("footer"):
                        g_emb.set_footer(text=str(dm_item["footer"])[:200])
                    await core.send_v2(u_obj, embed=g_emb)
                    await asyncio.sleep(0.25)
            except Exception:
                pass

        for g_key, u_key, ready_cnt, idxs in farm_due:
            sent_farm_marks.append((g_key, u_key, idxs))
            try:
                u_obj = self.get_user(int(u_key)) or await self.fetch_user(int(u_key))
                if u_obj:
                    f_emb = discord.Embed(
                        title="🌾 개인 농장 작물이 수확 준비를 마쳤습니다!",
                        description=f"밭에서 **`{ready_cnt}칸`** 작물이 다 자랐습니다. 🧺",
                        color=0x22C55E,
                        timestamp=now,
                    )
                    f_emb.set_footer(text="알림 설정: /설정 → 개인 → 알림")
                    await core.send_v2(u_obj, embed=f_emb)
                    await asyncio.sleep(0.25)
            except Exception:
                pass

        for u_key in att_due:
            sent_att_uids.append(u_key)
            try:
                u_obj = self.get_user(int(u_key)) or await self.fetch_user(int(u_key))
                if u_obj:
                    a_emb = discord.Embed(
                        title="📅 오늘 출석체크를 아직 하지 않으셨어요!",
                        description="자정이 지나기 전에 `/출석체크`를 완료하고 연속 출석 기록을 이어가 보세요.",
                        color=0x38BDF8,
                        timestamp=now,
                    )
                    a_emb.set_footer(text="알림 설정: /설정 → 개인 → 알림")
                    await core.send_v2(u_obj, embed=a_emb)
                    await asyncio.sleep(0.25)
            except Exception:
                pass

        if not sent_farm_marks and not sent_att_uids:
            return

        def _mark_personal_dms_sent():
            with core._DATA_LOCK:
                fresh = core.load_data()
                changed = False
                for g_k, u_k, idxs in sent_farm_marks:
                    lu = core.safe_get_dict(fresh, "life_users", g_k, u_k)
                    plots = lu.get("plots") if isinstance(lu, dict) else None
                    if isinstance(plots, list):
                        for i in idxs:
                            if 0 <= i < len(plots) and isinstance(plots[i], dict) and plots[i].get("seed_id"):
                                plots[i]["harvest_dm_notified"] = True
                                changed = True
                for u_k in sent_att_uids:
                    prof = core.safe_get_dict(fresh, "user_profiles", u_k)
                    if isinstance(prof, dict):
                        prof["last_att_dm_date"] = today_str
                        changed = True
                if changed:
                    core.save_data(fresh)

        await asyncio.to_thread(_mark_personal_dms_sent)

    @personal_notify_loop.before_loop
    async def before_personal_notify_loop(self):
        await self.wait_until_ready()

    @personal_notify_loop.error
    async def on_personal_notify_loop_error(self, error: BaseException):
        print(f"⚠️ [개인 DM 알림 스케줄러 예외 포착 — 다음 주기 계속 실행]: {error}", flush=True)

    @tasks.loop(time=datetime.time(hour=9, minute=0, tzinfo=core.KST))
    async def morning_text_alert(self):
        data = await asyncio.to_thread(core.load_data)
        now_kst = datetime.datetime.now(core.KST)
        today_str = core.get_today_str()

        # 1. 나만의 비밀 디데이 & 타임캡슐 개인 DM 발송 체크
        dm_updated = False
        notified_secrets = []
        notified_partners = []
        deferred_morning_dms: list[tuple[str, str, str, str]] = []
        for u_key, p_info in list(core.as_dict(data.get("user_profiles")).items()):
            if not isinstance(p_info, dict):
                continue
            secret_ddays = core.as_dict(p_info.get("secret_ddays"))
            for s_name, s_info in list(secret_ddays.items()):
                if not isinstance(s_info, dict) or not s_info.get("date"):
                    continue
                try:
                    diff, _ = core.get_dday_info(s_info["date"])
                except Exception:
                    continue
                if diff == 0 and s_info.get("notified_date") != today_str:
                    if not core.is_user_personal_notify_enabled(data, u_key, "dday"):
                        notified_secrets.append((u_key, s_name))
                        dm_updated = True
                        continue
                    memo_text = s_info.get("memo") or "등록된 타임캡슐 메시지가 없습니다."
                    s_title = f"💌 비밀 디데이 & 타임캡슐 도착: {s_name}"
                    s_desc = (
                        f"오늘(**{s_info['date']}**)은 설정해 두신 **`{s_name}`** D-Day입니다!\n"
                        f"└ {core.get_galaxy_progress_bar(s_info.get('start_date', today_str), s_info['date'])}\n\n"
                        f"📜 **타임캡슐 메시지**\n> {memo_text}"
                    )
                    if core.is_in_user_dnd_window(data, u_key, now_kst=now_kst):
                        deferred_morning_dms.append((str(u_key), s_title, s_desc, f"sdday:{today_str}:{s_name}"))
                        notified_secrets.append((u_key, s_name))
                        dm_updated = True
                        continue
                    try:
                        target_user = self.get_user(int(u_key)) or await self.fetch_user(int(u_key))
                        if target_user:
                            dm_embed = discord.Embed(
                                title=s_title,
                                description=s_desc,
                                color=discord.Color.from_rgb(255, 105, 180),
                                timestamp=datetime.datetime.now(core.KST)
                            )
                            await core.send_v2(target_user, embed=dm_embed)
                            notified_secrets.append((u_key, s_name))
                            dm_updated = True
                    except Exception as e:
                        print(f"⚠️ 비밀 디데이 DM 전송 실패 ({u_key}): {e}", flush=True)

        # 2. 파트너 공동 D-Day 당일 두 사람에게 DM 발송 체크
        for pair_key, pair_info in list(core.as_dict(data.get("partners")).items()):
            if not isinstance(pair_info, dict):
                continue
            uid_parts = str(pair_key).split("_")
            if len(uid_parts) != 2:
                continue
            for p_dday_name, p_dday_info in list(core.as_dict(pair_info.get("ddays")).items()):
                if not isinstance(p_dday_info, dict) or not p_dday_info.get("date"):
                    continue
                try:
                    diff, _ = core.get_dday_info(p_dday_info["date"])
                except Exception:
                    continue
                if diff == 0 and p_dday_info.get("notified_date") != today_str:
                    p_title = f"💑 파트너 공동 D-Day 알림: {p_dday_name}"
                    p_desc = (
                        f"오늘(**{p_dday_info['date']}**)은 파트너와 함께 등록한 **`{p_dday_name}`** D-Day입니다! 🎉\n"
                        f"└ {core.get_galaxy_progress_bar(p_dday_info.get('start_date', today_str), p_dday_info['date'])}"
                    )
                    for uid_str in uid_parts:
                        if not core.is_user_personal_notify_enabled(data, uid_str, "dday"):
                            continue
                        if core.is_in_user_dnd_window(data, uid_str, now_kst=now_kst):
                            deferred_morning_dms.append((str(uid_str), p_title, p_desc, f"pdday:{today_str}:{p_dday_name}"))
                            continue
                        try:
                            u_obj = self.get_user(int(uid_str)) or await self.fetch_user(int(uid_str))
                            if u_obj:
                                p_embed = discord.Embed(
                                    title=p_title,
                                    description=p_desc,
                                    color=discord.Color.from_rgb(255, 105, 180),
                                    timestamp=datetime.datetime.now(core.KST)
                                )
                                await core.send_v2(u_obj, embed=p_embed)
                        except Exception:
                            pass
                    notified_partners.append((pair_key, p_dday_name))
                    dm_updated = True

        if dm_updated:
            def _save_morning_dm():
                with core._DATA_LOCK:
                    fresh_data = core.load_data()
                    for u_k, s_n in notified_secrets:
                        s_dict = core.safe_get_dict(fresh_data, "user_profiles", u_k, "secret_ddays", s_n)
                        if s_dict:
                            s_dict["notified_date"] = today_str
                    for p_k, p_n in notified_partners:
                        p_dict = core.safe_get_dict(fresh_data, "partners", p_k, "ddays", p_n)
                        if p_dict:
                            p_dict["notified_date"] = today_str
                    for d_uid, d_title, d_desc, d_key in deferred_morning_dms:
                        core.enqueue_user_pending_notify_dm_in_data(
                            fresh_data,
                            d_uid,
                            d_title,
                            d_desc,
                            color_int=0xFF69B4,
                            dedup_key=d_key,
                            footer="방해금지(DND) 시간 종료 후 전달된 일정 알림입니다.",
                        )
                    core.save_data(fresh_data)

            await asyncio.to_thread(_save_morning_dm)

        # 3. 서버별 공개 오전 9시 D-Day 요약 알림 (각 서버 소속 D-Day만 격리 발송)
        all_ddays = core.as_dict(data.get("ddays"))
        if not all_ddays:
            return

        alert_targets: list[int] = []
        seen_alert_chs: set[int] = set()
        for _g_key, g_cfg in core.as_dict(data.get("guild_settings")).items():
            if not isinstance(g_cfg, dict):
                continue
            ch_id = g_cfg.get("dday_alert_channel_id")
            if ch_id and int(ch_id) not in seen_alert_chs:
                seen_alert_chs.add(int(ch_id))
                alert_targets.append(int(ch_id))

        legacy_alert_ch = core.as_dict(data.get("settings")).get("dday_alert_channel_id")
        if legacy_alert_ch and int(legacy_alert_ch) not in seen_alert_chs:
            seen_alert_chs.add(int(legacy_alert_ch))
            alert_targets.append(int(legacy_alert_ch))

        for alert_ch_id in alert_targets:
            channel = await self.resolve_channel(alert_ch_id)
            if not channel:
                continue

            ch_guild = getattr(channel, "guild", None)
            ddays = core.filter_guild_ddays(all_ddays, ch_guild, bot=self) if ch_guild else all_ddays
            if not ddays:
                continue

            embed = discord.Embed(
                title="📅 오늘의 은하수 D-Day 현황 브리핑",
                color=discord.Color.from_rgb(0, 204, 221),
                timestamp=datetime.datetime.now(core.KST)
            )
            upcoming_lines, recent_past_lines = [], []
            archived_count = 0
            min_diff = 9999

            valid_ddays = [(n, inf) for n, inf in ddays.items() if isinstance(inf, dict)]
            for name, info in sorted(valid_ddays, key=lambda x: x[1].get("date", "9999-12-31")):
                date_str = info.get("date")
                if not date_str:
                    continue
                plus_one_val = bool(info.get("plus_one", False))
                try:
                    diff, text = core.get_dday_info(date_str, plus_one=plus_one_val)
                except Exception:
                    continue
                shown_name = core.get_dday_display_name(name, info)
                display_name = f"{shown_name} 🔄" if info.get("repeat") else shown_name
                if diff >= 0:
                    bar_str = core.get_galaxy_progress_bar(info.get("start_date", today_str), date_str)
                    upcoming_lines.append(f"• **{display_name}** (`{date_str}`) — **`{text}`**\n  └ {bar_str}")
                    if diff < min_diff:
                        min_diff = diff
                elif diff >= -7:
                    plus_tag = " `(+1일 계산)`" if plus_one_val else ""
                    recent_past_lines.append(f"• ~~{display_name} ({date_str})~~ : `{text}`{plus_tag}")
                else:
                    archived_count += 1

            core.add_chunked_embed_fields(
                embed,
                base_name="🌠 진행 중인 일정",
                lines=upcoming_lines,
                empty_text="예정된 일정이 없습니다.",
                separator="\n\n"
            )

            if recent_past_lines:
                core.add_chunked_embed_fields(
                    embed,
                    base_name="🕒 최근 지난 일정 (7일 이내)",
                    lines=recent_past_lines,
                    separator="\n"
                )

            if archived_count > 0:
                embed.set_footer(text=f"📦 7일 이상 경과한 지난 일정 {archived_count}개는 /설정 (D-Day 전광판 ➔ 지나간 D-Day)에서 확인할 수 있습니다.")

            embed.color = core.get_embed_color(min_diff if upcoming_lines else -1)
            try:
                await core.send_v2(channel, embed=embed)
            except Exception as e:
                print(f"⚠️ 오전 9시 D-Day 알림 전송 오류 (채널 {alert_ch_id}): {e}", flush=True)

    @morning_text_alert.before_loop
    async def before_morning_text_alert(self):
        await self.wait_until_ready()

    @morning_text_alert.error
    async def on_morning_text_alert_error(self, error: BaseException):
        print(f"⚠️ [아침 문구/디데이 알림 루프 예외 포착 — 다음 주기 계속 실행]: {error}", flush=True)

    # ==========================================
    # 🖥️ 봇 주인 전용 대화형 원격 콘솔 채널 핸들러
    # ==========================================
    async def on_message(self, message: discord.Message):
        if getattr(message.author, "bot", False) or getattr(message, "webhook_id", None) is not None:
            return
        await self.process_commands(message)

        raw = (getattr(message, "content", None) or "").strip()
        if not raw or raw.startswith("!"):
            return

        guild = getattr(message, "guild", None)
        ch = getattr(message, "channel", None)
        if not guild or not ch:
            return

        cached = core.get_cached_data_ro()
        console_map = core.as_dict(core.as_dict(cached.get("settings")).get("owner_console_channels"))
        bound_cid = console_map.get(str(guild.id))
        if not bound_cid or str(bound_cid) != str(ch.id):
            return

        if not await self.is_bot_owner_user(message.author):
            return

        if raw.startswith("#"):
            return

        await self.handle_owner_console_message(message, raw)

    async def handle_owner_console_message(self, message: discord.Message, raw_text: str):
        """연동된 봇 주인 전용 콘솔 채널에서 일반 채팅 명령을 실행하고 시크릿 마스킹된 결과를 회신합니다."""
        allowed_none = discord.AllowedMentions.none()

        async def _send_reply(text: Optional[str] = None, embed: Optional[discord.Embed] = None):
            safe_txt = core.redact_secrets(text)[:1950] if text else None
            if embed is not None:
                if embed.title:
                    embed.title = core.redact_secrets(embed.title)[:256]
                if embed.description:
                    embed.description = core.redact_secrets(embed.description)[:4000]
                for f in getattr(embed, "fields", []) or []:
                    f.name = core.redact_secrets(f.name)[:256]
                    f.value = core.redact_secrets(f.value)[:1024]
            await core.send_v2(message.channel, content=safe_txt, embed=embed, allowed_mentions=allowed_none)

        parts = (raw_text or "").strip().split(None, 1)
        if not parts:
            return
        cmd_tok = parts[0].strip().lower()
        rest = parts[1].strip() if len(parts) > 1 else ""

        prefix_forward_map = {
            "운영": "운영리포트",
            "운영리포트": "운영리포트",
            "사용량": "운영리포트",
            "운영통계": "운영리포트",
            "운영콘솔": "운영리포트",
            "점검": "점검",
            "점검모드": "점검",
            "백업": "백업",
            "스냅샷": "백업",
            "버전": "버전",
            "현재버전": "현재버전",
            "무로시": "무로시",
            "업뎃공지": "업뎃공지",
            "sync": "sync",
            "동기화": "sync",
            "후원자등록": "후원자등록",
            "후원자해제": "후원자해제",
            "차단유저": "차단유저",
            "차단해제유저": "차단해제유저",
            "차단서버": "차단서버",
            "차단해제서버": "차단해제서버",
        }
        if cmd_tok in prefix_forward_map:
            target_cmd = prefix_forward_map[cmd_tok]
            forwarded = f"!{target_cmd} {rest}".strip()

            class _OwnerConsoleMessageProxy:
                def __init__(self, orig: discord.Message, content: str):
                    self._orig = orig
                    self.content = content

                def __getattr__(self, name: str):
                    return getattr(self._orig, name)

            try:
                ctx = await self.get_context(_OwnerConsoleMessageProxy(message, forwarded))
                if ctx.command is not None:
                    await self.invoke(ctx)
                else:
                    await _send_reply(f"⚠️ 명령 `{target_cmd}` 을 찾을 수 없습니다.")
            except Exception as e:
                await _send_reply(f"⚠️ 명령 실행 오류: `{e}`")
            return

        if cmd_tok in ("도움", "도움말", "help", "?"):
            emb = discord.Embed(
                title="🖥️ norosi 봇 주인 전용 원격 콘솔",
                description=(
                    "`!` 없이 일반 채팅만 입력해 봇을 원격 제어할 수 있습니다. (`#` 으로 시작하는 메모는 무시)\n\n"
                    "**📊 진단 · 로그 · Git**\n"
                    "• `상태` / `sys` — 업타임·핑·메모리·루프·코그 현황\n"
                    "• `로그 [줄수|오류|키워드]` — 최근 터미널 버퍼 조회\n"
                    "• `db` / `통계` — DB 파일 크기·유저/서버/대기DM 통계\n"
                    "• `git [status|log|branch]` — Git 저장소 상태 조회\n"
                    "• `코그` / `리로드 <코그명>` — 확장 모듈 현황 및 핫 리로드\n\n"
                    "**🛠️ 서버 · 유저 · 배너 · 메시지 제어**\n"
                    "• `서버 [검색어]` — 참여 서버 목록 및 인원\n"
                    "• `유저 <ID|멘션>` — 재화·출석·알림·가챠 보유량 조회\n"
                    "• `재화 <ID|멘션> <크리스탈|골드> <±수량>` — 재화 조정\n"
                    "• `배너 [프로세카|원신|스타레일|낚시] [모드]` — 전역 배너 조회/전환\n"
                    "• `전송 <#채널|ID> <메시지>` · `dm <ID|멘션> <메시지>`\n\n"
                    "**⚡ 기존 주인 명령어 (`!` 없이 입력)**\n"
                    "• `운영` · `점검` · `백업` · `버전` · `무로시` · `업뎃공지` · `sync` · `차단유저/서버`"
                ),
                color=0x0F172A,
                timestamp=datetime.datetime.now(core.KST),
            )
            await _send_reply(embed=emb)
            return

        if cmd_tok in ("상태", "봇상태", "sys", "시스템"):
            now = datetime.datetime.now(core.KST)
            uptime_sec = max(0, int((now - self.start_time).total_seconds()))
            h, rem = divmod(uptime_sec, 3600)
            m, s = divmod(rem, 60)
            lat = getattr(self, "latency", 0.0) or 0.0
            ping_ms = round(lat * 1000) if math.isfinite(lat) else 0
            def _read_rss_mb_sync() -> str:
                try:
                    with open("/proc/self/status", "r", encoding="utf-8") as sf:
                        for ln in sf:
                            if ln.startswith("VmRSS:"):
                                kb = int(ln.split()[1])
                                return f"{kb / 1024:.1f} MB"
                except Exception:
                    pass
                return "알 수 없음"

            rss_mb = await asyncio.to_thread(_read_rss_mb_sync)
            cached = core.get_cached_data_ro()
            maint = core.get_maintenance_mode(cached)
            loops_info = (
                f"• 자정: `{'ON' if self.midnight_tasks.is_running() else 'OFF'}` "
                f"· 알림: `{'ON' if self.personal_notify_loop.is_running() else 'OFF'}` "
                f"· 아침: `{'ON' if self.morning_text_alert.is_running() else 'OFF'}`"
            )
            emb = discord.Embed(
                title="🖥️ 봇 시스템 실시간 상태",
                description=(
                    f"• **업타임:** `{h}시간 {m}분 {s}초` · **WS 핑:** `{ping_ms}ms`\n"
                    f"• **메모리(RSS):** `{rss_mb}` · **점검 모드:** `{'🚧 ON' if maint.get('enabled') else '🟢 OFF'}`\n"
                    f"• **서버 수:** `{len(getattr(self, 'guilds', []) or [])}개` · **코그:** `{len(getattr(self, 'cogs', {}) or {})}개`\n"
                    f"{loops_info}"
                ),
                color=0x22C55E,
                timestamp=now,
            )
            await _send_reply(embed=emb)
            return

        if cmd_tok in ("로그", "log", "logs"):
            lines = list(getattr(self, "recent_terminal_logs", []) or [])
            limit_n = 25
            flt = ""
            if rest:
                for t in rest.split():
                    if t.isdigit():
                        limit_n = max(1, min(60, int(t)))
                    else:
                        flt = t
            if flt:
                low = flt.lower()
                if low in ("오류", "에러", "error", "err"):
                    lines = [ln for ln in lines if any(k in ln.lower() for k in ("error", "traceback", "exception", "⚠️", "❌", "🚨"))]
                else:
                    lines = [ln for ln in lines if low in ln.lower()]
            sliced = lines[-limit_n:]
            body = core.redact_secrets("\n".join(sliced).replace("```", "'''")) if sliced else "(조건에 맞는 최근 로그가 없습니다.)"
            if len(body) > 1800:
                body = body[-1800:]
            await _send_reply(f"```log\n{body}\n```")
            return

        if cmd_tok in ("서버", "guilds", "guild"):
            guilds = list(getattr(self, "guilds", []) or [])
            kw = rest.lower()
            matched = [
                g for g in guilds
                if not kw or kw in (getattr(g, "name", "") or "").lower() or kw in str(getattr(g, "id", ""))
            ]
            out_lines = [
                f"• `{g.id}` | **{getattr(g, 'name', 'Unknown')}** (`{getattr(g, 'member_count', 0) or 0}명`)"
                for g in matched[:25]
            ]
            emb = discord.Embed(
                title=f"🏰 참여 서버 목록 ({len(matched)}/{len(guilds)}개)",
                description="\n".join(out_lines) if out_lines else "검색된 서버가 없습니다.",
                color=0x38BDF8,
            )
            await _send_reply(embed=emb)
            return

        def _extract_id(token: str) -> Optional[int]:
            m = re.search(r"\d{15,22}|\d+", token or "")
            return int(m.group(0)) if m else None

        if cmd_tok in ("유저", "user"):
            uid = _extract_id(rest)
            if not uid:
                await _send_reply("❌ 조회할 유저 ID 또는 멘션을 입력해 주세요. (예: `유저 1234567890`)")
                return
            data = await asyncio.to_thread(core.load_data)
            u_str = str(uid)
            prof = core.safe_get_dict(data, "user_profiles", u_str)
            fish_u = core.safe_get_dict(data, "fishing_users", core.GLOBAL_GACHA_BUCKET, u_str)
            sekai_cnt = len(core.safe_get_dict(data, "gacha_users", core.GLOBAL_GACHA_BUCKET, u_str, "cards"))
            gi_cnt = len(core.as_dict(core.safe_get_dict(data, "genshin_users", core.GLOBAL_GACHA_BUCKET, u_str).get("items")))
            hsr_cnt = len(core.as_dict(core.safe_get_dict(data, "hsr_users", core.GLOBAL_GACHA_BUCKET, u_str).get("items")))
            att = core.as_dict(prof.get("attendance"))
            dnd_str = core.format_user_notify_dnd(core.get_user_notify_dnd(data, uid))
            subs = core.get_user_banner_notify_subs(data, uid)
            bl = core.is_user_blacklisted(uid) if hasattr(core, "is_user_blacklisted") else False
            sup = bool(prof.get("is_supporter"))
            emb = discord.Embed(
                title=f"👤 유저 조회: {prof.get('name', '알 수 없음')} (`{uid}`)",
                description=(
                    f"• **재화:** 💎 `{int(prof.get('crystals', 0) or 0):,}` · 🪙 `{int(fish_u.get('gold', 0) or 0):,}`\n"
                    f"• **출석:** 누적 `{int(att.get('total_days', 0) or 0)}일` · 연속 `{int(att.get('streak', 0) or 0)}일`\n"
                    f"• **가챠:** 프세카 `{sekai_cnt}` · 원신 `{gi_cnt}` · 스타 `{hsr_cnt}`\n"
                    f"• **알림 DND:** `{dnd_str}` · **배너 구독:** `{len(subs)}개`\n"
                    f"• **상태:** 후원자 `{'💖' if sup else 'X'}` · 차단 `{'🚫' if bl else '정상'}`"
                ),
                color=0xA855F7,
            )
            await _send_reply(embed=emb)
            return

        if cmd_tok in ("재화", "give"):
            args = rest.split()
            if len(args) < 3:
                await _send_reply("❌ 사용법: `재화 <유저ID|멘션> <크리스탈|골드> <±수량>`")
                return
            uid = _extract_id(args[0])
            kind = args[1].strip().lower()
            try:
                delta = int(args[2].replace(",", ""))
            except ValueError:
                await _send_reply("❌ 수량은 정수로 입력해 주세요. (예: `+1000`, `-500`)")
                return
            if not uid or abs(delta) > 10_000_000:
                await _send_reply("❌ 유효한 유저 ID와 `±10,000,000` 이내의 수량을 입력해 주세요.")
                return
            if kind in ("크리스탈", "crystal", "crystals", "💎"):
                cur_label = "💎 크리스탈"
                mode_k = "crystals"
            elif kind in ("골드", "gold", "🪙"):
                cur_label = "🪙 골드"
                mode_k = "gold"
            else:
                await _send_reply("❌ 재화 종류는 `크리스탈` 또는 `골드` 중 하나를 입력해 주세요.")
                return

            def _adj_currency():
                with core._DATA_LOCK:
                    d = core.load_data()
                    u_s = str(uid)
                    if mode_k == "crystals":
                        prof = core.ensure_user_profile(d, u_s, "유저")
                        before = int(prof.get("crystals", 0) or 0)
                        after = max(0, before + delta)
                        prof["crystals"] = after
                    else:
                        fu = core.ensure_dict_path(d, "fishing_users", core.GLOBAL_GACHA_BUCKET, u_s)
                        before = int(fu.get("gold", 0) or 0)
                        after = max(0, before + delta)
                        fu["gold"] = after
                    core.save_data(d)
                    return before, after

            before, after = await asyncio.to_thread(_adj_currency)
            await _send_reply(f"✅ <@{uid}> (`{uid}`) **{cur_label}** 조정 완료: `{before:,}` ➔ **`{after:,}`** ({delta:+,})")
            return

        if cmd_tok in ("배너", "banner"):
            args = rest.split()
            if not args:
                data = await asyncio.to_thread(core.load_data)
                import fishing_core, genshin_core, hsr_core
                fb = fishing_core.resolve_effective_fishing_banner(data.get("fishing_banner"))
                gp = genshin_core.resolve_effective_genshin_pickup(data.get("genshin_pickup"))
                hp = hsr_core.resolve_effective_hsr_pickup(data.get("hsr_pickup"))
                sb = core.get_active_proseka_banner(data.get("gacha_pickup"))
                await _send_reply(
                    f"🎪 **현재 전역 배너 현황**\n"
                    f"• 프로세카: **`{sb}`**\n"
                    f"• 낚시터: **{fb.get('emoji', '🎣')} {fb.get('name', '일반')}** (`{fb.get('mode_label', '')}`)\n"
                    f"• 원신: **{gp.get('banner_name', '기본')}**\n"
                    f"• 스타레일: **{hp.get('banner_name', '기본')}**"
                )
                return
            g_tok = args[0].lower()
            m_tok = args[1].lower() if len(args) > 1 else ""
            if g_tok in ("낚시", "fishing") and m_tok:
                import fishing_core
                alias_f = {"자동": "auto", "auto": "auto", "일반": "standard", "standard": "standard", "전천후": "all_weather", "all_weather": "all_weather", "성급": "star_up", "star_up": "star_up", "대물": "trophy_variant", "trophy_variant": "trophy_variant"}
                target_f = alias_f.get(m_tok)
                if not target_f:
                    await _send_reply("❌ 낚시 모드: `auto`, `standard`, `all_weather`, `star_up`, `trophy_variant`")
                    return
                res_f = await asyncio.to_thread(
                    fishing_core.set_global_fishing_banner,
                    None if target_f == "auto" else target_f,
                    mode="time_rotation" if target_f == "auto" else "manual",
                    updated_by=f"콘솔:{message.author.id}",
                )
                await _send_reply(f"🎣 낚시 배너 설정 완료: **{res_f.get('emoji', '🎣')} {res_f.get('name', target_f)}** (`{res_f.get('mode_label', '')}`)")
                return
            if g_tok in ("프로세카", "프세카", "proseka", "sekai") and m_tok in ("normal", "일반", "fes", "페스", "birthday", "생일"):
                b_map = {"일반": "normal", "normal": "normal", "페스": "fes", "fes": "fes", "생일": "birthday", "birthday": "birthday"}
                target_b = b_map[m_tok]

                def _set_sekai():
                    with core._DATA_LOCK:
                        d = core.load_data()
                        gp = core.ensure_dict_path(d, "gacha_pickup")
                        gp["banner_type"] = target_b
                        gp["updated_at"] = core.get_now_datetime_str()
                        core.save_data(d)

                await asyncio.to_thread(_set_sekai)
                await _send_reply(f"🎤 프로세카 배너를 **`{target_b}`** 로 전환했습니다.")
                return
            if g_tok in ("원신", "genshin") and m_tok in ("auto", "자동"):
                import genshin_core
                await asyncio.to_thread(genshin_core.apply_genshin_pickup_preset, "time_rotation")
                await _send_reply("🌠 원신 기원 배너를 **2시간 자동 로테이션**으로 설정했습니다.")
                return
            if g_tok in ("스타레일", "스타", "hsr") and m_tok in ("auto", "자동"):
                import hsr_core
                await asyncio.to_thread(hsr_core.apply_hsr_pickup_preset, "time_rotation")
                await _send_reply("🚄 스타레일 워프 배너를 **2시간 자동 로테이션**으로 설정했습니다.")
                return
            await _send_reply("❌ 사용법: `배너` 또는 `배너 낚시 auto|all_weather|star_up|trophy_variant|standard` / `배너 프로세카 normal|fes|birthday` / `배너 원신 auto` / `배너 스타레일 auto`")
            return

        if cmd_tok in ("전송", "send"):
            s_parts = rest.split(None, 1)
            if len(s_parts) < 2:
                await _send_reply("❌ 사용법: `전송 <#채널|채널ID> <메시지>`")
                return
            cid = _extract_id(s_parts[0])
            ch_obj = await self.resolve_channel(cid) if cid else None
            if not ch_obj:
                await _send_reply("❌ 해당 채널을 찾을 수 없습니다.")
                return
            try:
                await ch_obj.send(core.redact_secrets(s_parts[1])[:2000], allowed_mentions=allowed_none)
                await _send_reply(f"✅ <#{ch_obj.id}> 채널에 메시지를 전송했습니다.")
            except Exception as send_err:
                await _send_reply(f"❌ 채널 메시지 전송 실패: `{type(send_err).__name__}: {send_err}`")
            return

        if cmd_tok == "dm":
            d_parts = rest.split(None, 1)
            if len(d_parts) < 2:
                await _send_reply("❌ 사용법: `dm <유저ID|멘션> <메시지>`")
                return
            uid = _extract_id(d_parts[0])
            if not uid:
                await _send_reply("❌ 유효한 유저 ID 또는 멘션을 입력해 주세요.")
                return
            try:
                u_obj = self.get_user(uid) or await self.fetch_user(uid)
                if not u_obj:
                    await _send_reply("❌ 해당 유저를 찾을 수 없습니다.")
                    return
                await u_obj.send(core.redact_secrets(d_parts[1])[:2000], allowed_mentions=allowed_none)
                await _send_reply(f"✅ <@{uid}> (`{uid}`) 유저에게 DM을 전송했습니다.")
            except Exception as dm_err:
                await _send_reply(f"❌ DM 전송 실패: `{type(dm_err).__name__}: {dm_err}`")
            return

        if cmd_tok in ("코그", "cogs"):
            cog_names = sorted((getattr(self, "cogs", {}) or {}).keys())
            slash_cnt = len(self.tree.get_commands())
            await _send_reply(f"🧩 **로드된 코그 ({len(cog_names)}개) · 슬래시 ({slash_cnt}개)**\n`{', '.join(cog_names)}`")
            return

        if cmd_tok in ("리로드", "reload"):
            tok = rest.strip()
            if not tok:
                await _send_reply("❌ 사용법: `리로드 <코그명>` (예: `리로드 fishing` 또는 `리로드 cogs.fishing`)")
                return
            cand = tok if tok.startswith("cogs.") else f"cogs.{tok}"
            allowed_cogs = {
                "cogs.gacha", "cogs.genshin", "cogs.hsr", "cogs.fishing", "cogs.economy",
                "cogs.life", "cogs.other_life", "cogs.tickets", "cogs.forum", "cogs.community",
                "cogs.music", "cogs.dday", "cogs.logger", "cogs.stats", "cogs.roles",
                "cogs.emoji_upscale", "cogs.routine", "cogs.help", "cogs.dashboard",
            }
            if cand not in allowed_cogs:
                await _send_reply(f"🚫 허용된 코그 모듈만 리로드할 수 있습니다: `{cand}`")
                return
            try:
                await self.reload_extension(cand)
                _sync_extension_parent_attr(cand)
                self.refresh_views_after_reload()
                await _send_reply(f"♻️ `{cand}` 모듈을 성공적으로 리로드했습니다.")
            except Exception as e:
                await _send_reply(f"⚠️ `{cand}` 리로드 실패: `{e}`")
            return

        if cmd_tok in ("db", "통계"):
            data = await asyncio.to_thread(core.load_data)
            u_cnt = len(core.as_dict(data.get("user_profiles")))
            g_cnt = len(core.as_dict(data.get("guild_settings")))
            d_cnt = len(core.as_dict(data.get("ddays")))
            pending_cnt = sum(
                len(p.get("pending_notify_dms") or [])
                for p in core.as_dict(data.get("user_profiles")).values()
                if isinstance(p, dict) and isinstance(p.get("pending_notify_dms"), list)
            )
            db_kb = 0.0
            try:
                if os.path.exists(core.DATA_FILE):
                    db_kb = os.path.getsize(core.DATA_FILE) / 1024.0
            except Exception:
                pass
            await _send_reply(
                f"🗄️ **DB 통계 요약**\n"
                f"• 파일 크기: `{db_kb:.1f} KB` · 유저 프로필: `{u_cnt:,}명`\n"
                f"• 서버 설정: `{g_cnt:,}개` · D-Day: `{d_cnt:,}개` · DND 대기 DM: `{pending_cnt}건`"
            )
            return

        if cmd_tok == "git":
            sub = (rest.split()[0].lower() if rest else "status")
            git_allow = {
                "status": ["git", "status", "-sb"],
                "log": ["git", "log", "-n", "8", "--oneline"],
                "branch": ["git", "branch", "-vv"],
            }
            argv = git_allow.get(sub)
            if not argv:
                await _send_reply("🚫 허용된 Git 조회 명령만 가능합니다: `git status` · `git log` · `git branch`")
                return
            try:
                proc = await asyncio.create_subprocess_exec(
                    *argv,
                    stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.PIPE,
                )
                stdout_b, stderr_b = await asyncio.wait_for(proc.communicate(), timeout=5.0)
                out = (stdout_b or stderr_b or b"(empty)").decode("utf-8", errors="replace").strip()
                out = core.redact_secrets(out).replace("```", "'''")[:1800]
                await _send_reply(f"```sh\n{out}\n```")
            except Exception as e:
                await _send_reply(f"⚠️ Git 조회 실패: `{e}`")
            return

        await _send_reply(f"❓ 알 수 없는 콘솔 명령입니다: `{cmd_tok}` (`도움` 입력 시 전체 목록 확인)")


bot = NorosiBot()


# ==========================================
# 🖥️ VM 서버 터미널 로그 수신 채널 지정 명령어 (/설정 연동)
# ==========================================
def _parse_terminal_log_mode_token(token: Optional[str]) -> Optional[str]:
    if not token:
        return None
    norm = str(token).strip().lower()
    if norm in ("summary", "compact", "brief", "short", "요약", "요약본", "요약모드", "요약버전", "간략"):
        return "summary"
    if norm in ("detailed", "detail", "full", "raw", "상세", "상세본", "상세모드", "상세버전", "전체"):
        return "detailed"
    return None


async def set_terminal_log_channel_slash(
    interaction: discord.Interaction,
    채널: Optional[discord.TextChannel] = None,
    버전: Optional[str] = None,
):
    if not await bot.is_bot_owner_user(interaction.user):
        await core.safe_send_response(interaction, "❌ 이 명령어는 **봇 소유자**만 사용할 수 있습니다.", ephemeral=True)
        return

    await core.safe_defer(interaction, ephemeral=True)
    g_key = str(interaction.guild_id) if interaction.guild_id else "global"
    parsed_mode = _parse_terminal_log_mode_token(버전) or "detailed"

    def _update_tlog():
        with core._DATA_LOCK:
            data = core.load_data()
            settings_dict = core.ensure_dict_path(data, "settings")
            t_channels = core.ensure_dict_path(data, "settings", "terminal_log_channels")
            t_modes = core.ensure_dict_path(data, "settings", "terminal_log_modes")
            if 채널 is None:
                t_channels.pop(g_key, None)
                t_modes.pop(g_key, None)
                if not t_channels:
                    settings_dict["terminal_log_channel_id"] = None
            else:
                t_channels[g_key] = 채널.id
                t_modes[g_key] = parsed_mode
                settings_dict["terminal_log_channel_id"] = 채널.id
                settings_dict["terminal_log_default_mode"] = parsed_mode
            core.save_data(data)
            return len(t_channels)

    total_ch_cnt = await asyncio.to_thread(_update_tlog)

    if 채널 is None:
        await interaction.followup.send(f"🛑 **현재 서버({interaction.guild.name if interaction.guild else '글로벌'})의 VM 서버 터미널 로그 채널 전송이 해제되었습니다.**", ephemeral=True)
        print(f"ℹ️ [System] {interaction.user}에 의해 {interaction.guild}의 터미널 로그 채널 전송이 비활성화되었습니다.", flush=True)
    else:
        mode_badge = "⚡ 요약 버전 (핵심 라인·예외 스택 요약)" if parsed_mode == "summary" else "📋 상세 버전 (원문 전체 출력)"
        embed = discord.Embed(
            title="🖥️ VM 서버 터미널 실시간 로그 채널 지정 완료!",
            description=(
                f"이제부터 VM 서버 터미널(`stdout` / `stderr` / `logging`) 로그가 {채널.mention} 채널에 실시간으로 기록됩니다.\n\n"
                f"• **현재 채널:** {채널.mention} (`#{채널.name}`)\n"
                f"• **출력 버전:** {mode_badge}\n"
                f"• **전체 연동 서버:** 총 {total_ch_cnt}개 서버 채널에 실시간 동시 전송 중\n"
                "• **전송 주기:** `3초` 단위 버퍼링 묶음 전송 (도배 및 Rate Limit 완벽 방어)\n"
                "• **버전 전환 / 해제:** `/설정` → `⚙️ 고급 (4p)` → `VM 터미널 로그`"
            ),
            color=discord.Color.from_rgb(0, 204, 221),
            timestamp=datetime.datetime.now(core.KST)
        )
        await core.send_v2(interaction.followup, embed=embed, ephemeral=True)
        print(f"✅ [System] VM 터미널 실시간 로그 수신 채널이 #{채널.name} (ID: {채널.id}, 모드: {parsed_mode}, 서버: {interaction.guild})로 지정되었습니다. (총 {total_ch_cnt}개 서버 동시 전송)", flush=True)





# ==========================================
# 🖼️ 봇주 전용 봇 프로필 배너 변경 명령어 (/설정 연동)
# ==========================================
MAX_BOT_BANNER_BYTES = core.DISCORD_DEFAULT_UPLOAD_LIMIT_BYTES  # 20 MiB


def _is_valid_banner_image_bytes(raw_bytes: bytes, content_type: str = "", filename: str = "") -> bool:
    if not raw_bytes:
        return False
    ct = (content_type or "").lower()
    fn = (filename or "").lower()
    if ct.startswith("image/"):
        return True
    if any(fn.endswith(ext) for ext in (".png", ".jpg", ".jpeg", ".gif", ".webp")):
        return True
    # 매직 바이트 검사 (PNG, JPEG, GIF, WEBP)
    if raw_bytes.startswith(b"\x89PNG\r\n\x1a\n"):
        return True
    if raw_bytes.startswith(b"\xff\xd8\xff"):
        return True
    if raw_bytes.startswith((b"GIF87a", b"GIF89a")):
        return True
    if raw_bytes.startswith(b"RIFF") and raw_bytes[8:12] == b"WEBP":
        return True
    return False


async def _download_banner_bytes_from_url(url: str) -> bytes:
    import urllib.parse

    clean_url = (url or "").strip()
    if not clean_url.startswith(("http://", "https://")):
        raise ValueError("이미지 URL은 `http://` 또는 `https://`로 시작해야 합니다.")
    if not await asyncio.to_thread(core.is_safe_external_url, clean_url):
        raise ValueError("내부 네트워크 또는 안전하지 않은 주소의 URL은 사용할 수 없습니다.")
    timeout = aiohttp.ClientTimeout(total=20)
    max_redirects = 3
    cur_url = clean_url
    async with aiohttp.ClientSession(timeout=timeout) as session:
        for hop in range(max_redirects + 1):
            async with session.get(cur_url, allow_redirects=False) as resp:
                if resp.status in (301, 302, 303, 307, 308):
                    loc = (resp.headers.get("Location") or "").strip()
                    next_url = urllib.parse.urljoin(cur_url, loc) if loc else ""
                    if not next_url or not await asyncio.to_thread(core.is_safe_external_url, next_url):
                        raise ValueError("안전하지 않은 리다이렉트 URL입니다.")
                    if hop >= max_redirects:
                        raise ValueError("리다이렉트 횟수가 너무 많습니다.")
                    cur_url = next_url
                    continue
                if resp.status != 200:
                    raise ValueError(f"이미지 다운로드 실패 (HTTP {resp.status})")
                if resp.content_length and resp.content_length > MAX_BOT_BANNER_BYTES:
                    raise ValueError("이미지 용량이 20MB를 초과합니다.")
                raw_bytes = await resp.content.read(MAX_BOT_BANNER_BYTES + 1)
                if len(raw_bytes) > MAX_BOT_BANNER_BYTES:
                    raise ValueError("이미지 용량이 20MB를 초과합니다.")
                ct = resp.headers.get("Content-Type", "")
                if not _is_valid_banner_image_bytes(raw_bytes, content_type=ct, filename=cur_url.split("?")[0]):
                    raise ValueError("지원되는 이미지 형식(PNG, JPG, GIF, WEBP)이 아닙니다.")
                return raw_bytes
    raise ValueError("리다이렉트 횟수가 너무 많습니다.")


async def set_bot_banner_slash(
    interaction: discord.Interaction,
    이미지: Optional[discord.Attachment] = None,
    이미지url: Optional[str] = None,
    초기화: bool = False
):
    if not await bot.is_bot_owner_user(interaction.user):
        await core.safe_send_response(
            interaction,
            "❌ 이 명령어는 **봇 소유자**(봇주)만 사용할 수 있습니다.",
            ephemeral=True
        )
        return

    await core.safe_defer(interaction, ephemeral=True)

    if not bot.user:
        await interaction.followup.send("⚠️ 봇이 아직 디스코드에 연결되지 않았습니다.", ephemeral=True)
        return

    try:
        if 초기화:
            await bot.user.edit(banner=None)
            embed = discord.Embed(
                title="🗑️ 봇 프로필 배너 초기화 완료",
                description="봇의 디스코드 프로필 배너가 깔끔하게 제거되었습니다.",
                color=discord.Color.orange(),
                timestamp=datetime.datetime.now(core.KST)
            )
            embed.set_footer(text=f"[봇주 전용] 요청자: {interaction.user.display_name}")
            await core.send_v2(interaction.followup, embed=embed, ephemeral=True)
            print(f"🖼️ [BotBanner] {interaction.user}에 의해 봇 프로필 배너가 초기화되었습니다.", flush=True)
            return

        if 이미지 is None and not (이미지url and 이미지url.strip()):
            try:
                fetched_user = await bot.fetch_user(bot.user.id)
                current_banner = fetched_user.banner.url if fetched_user.banner else None
            except Exception:
                current_banner = bot.user.banner.url if bot.user.banner else None

            embed = discord.Embed(
                title="🖼️ 현재 봇 프로필 배너 정보",
                description=(
                    (f"✅ **현재 배너가 설정되어 있습니다.**\n[원본 이미지 열기]({current_banner})" if current_banner else "ℹ️ **현재 설정된 봇 배너가 없습니다.**")
                    + "\n\n**변경 방법 (봇주 전용):**\n"
                    "• `/설정` (`⚙️ 고급 4p` ➔ `🤖 [봇주인] 봇 상태 진단` / `배너 설정`)에서 이미지 URL을 입력하거나 `초기화`를 입력해 배너를 변경·제거할 수 있습니다."
                ),
                color=discord.Color.from_rgb(0, 204, 221),
                timestamp=datetime.datetime.now(core.KST)
            )
            if current_banner:
                embed.set_image(url=current_banner)
            embed.set_footer(text="[봇주 전용] 권장 크기: 680x240px 이상 · PNG/JPG/GIF/WEBP")
            await core.send_v2(interaction.followup, embed=embed, ephemeral=True)
            return

        if 이미지 is not None:
            if 이미지.size and 이미지.size > MAX_BOT_BANNER_BYTES:
                await interaction.followup.send("❌ 이미지 용량은 최대 `20MB` 이하만 업로드할 수 있습니다.", ephemeral=True)
                return
            img_bytes = await 이미지.read()
            if not _is_valid_banner_image_bytes(img_bytes, content_type=이미지.content_type or "", filename=이미지.filename or ""):
                await interaction.followup.send("❌ 지원되는 이미지 파일(`PNG`, `JPG`, `GIF`, `WEBP`)을 첨부해 주세요.", ephemeral=True)
                return
        else:
            img_bytes = await _download_banner_bytes_from_url(이미지url or "")

        await bot.user.edit(banner=img_bytes)
        try:
            fetched_user = await bot.fetch_user(bot.user.id)
            new_banner_url = fetched_user.banner.url if fetched_user.banner else None
        except Exception:
            new_banner_url = bot.user.banner.url if bot.user.banner else None

        embed = discord.Embed(
            title="🖼️ 봇 프로필 배너 변경 완료!",
            description="봇의 디스코드 프로필 배너가 새 이미지로 성공적으로 적용되었습니다! ✨",
            color=discord.Color.green(),
            timestamp=datetime.datetime.now(core.KST)
        )
        if new_banner_url:
            embed.set_image(url=new_banner_url)
        embed.set_footer(text=f"[봇주 전용] 변경자: {interaction.user.display_name}")
        await core.send_v2(interaction.followup, embed=embed, ephemeral=True)
        print(f"🖼️ [BotBanner] {interaction.user}에 의해 봇 프로필 배너가 변경되었습니다.", flush=True)

    except ValueError as ve:
        await interaction.followup.send(f"❌ **입력 오류:** {ve}", ephemeral=True)
    except discord.Forbidden:
        await interaction.followup.send("❌ 디스코드 API 권한 부족으로 봇 배너를 변경할 수 없습니다.", ephemeral=True)
    except discord.HTTPException as he:
        await interaction.followup.send(f"⚠️ 디스코드 배너 업데이트 실패: `{he}` (이미지 크기·형식·비율을 확인해 주세요.)", ephemeral=True)
    except Exception as e:
        await interaction.followup.send(f"⚠️ 봇 배너 변경 중 예외 발생: `{e}`", ephemeral=True)




# ==========================================
# 봇 슬래시 명령어 동기화 컨트롤 뷰 (대화형 버튼 UI)
# ==========================================
class SyncControlView(core.SafeView):
    _v2_hero_cta = ("instant_sync_btn",)
    def __init__(self, author: Optional[discord.User] = None, guild: Optional[discord.Guild] = None):
        super().__init__(timeout=180)
        self.author = author
        self.guild = guild
        self.message: Optional[discord.Message] = None

    async def _check_permission(self, interaction: discord.Interaction) -> bool:
        if await bot.is_bot_owner_user(interaction.user):
            return True
        await core.safe_send_response(interaction, "❌ 이 조작은 **봇주**(Bot Owner)만 가능합니다.", ephemeral=True)
        return False

    @discord.ui.button(label="⚡ 현재 서버에 즉시 반영 (0초 반영)", style=discord.ButtonStyle.success, row=0)
    async def instant_sync_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not await self._check_permission(interaction):
            return

        await core.safe_defer(interaction)
        try:
            bot.prune_slash_tree_to_core()
            g_cnt = 0
            target_guild = self.guild or interaction.guild
            if target_guild:
                bot.tree.copy_global_to(guild=target_guild)
                synced_guild = await bot.tree.sync(guild=target_guild)
                g_cnt = len(synced_guild)

            synced_global = await bot.tree.sync()

            core_list_txt = "`/설정`, `/도움말`, `/출석체크`, `/랭크`, `/티켓닫기`, `/건의`, `/후원`, `/초대`, `/약관`, `/데이터삭제`, `/서버데이터삭제`"
            embed = discord.Embed(
                title="⚡ 슬래시 명령어 현재 서버에 0초 즉시 반영 완료!",
                description=(
                    f"✅ **현재 서버**({target_guild.name if target_guild else '글로벌'})에 슬래시 명령어 `{g_cnt}개`({core_list_txt})가 0초 만에 즉시 등록되었습니다!\n"
                    f"👉 글로벌 슬래시 커맨드 총 `{len(synced_global)}개`도 전역 등록 완료되었습니다.\n\n"
                    "💡 모든 기능은 `/설정` 통합 허브 안에서 버튼으로 오류 없이 이용하실 수 있습니다!"
                ),
                color=discord.Color.green(),
                timestamp=datetime.datetime.now(core.KST)
            )
            embed.set_footer(text=f"[봇주 전용] 실행자: {interaction.user.display_name}")
            await core.send_v2(interaction.followup, embed=embed)
        except Exception as e:
            await interaction.followup.send(f"⚠️ 즉시 동기화 오류: `{e}`", ephemeral=True)

    @discord.ui.button(label="🌐 글로벌 전역 동기화", style=discord.ButtonStyle.primary, row=0)
    async def global_sync_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not await self._check_permission(interaction):
            return

        await core.safe_defer(interaction)
        try:
            bot.prune_slash_tree_to_core()
            synced = await bot.tree.sync()
            core_list_txt = "`/설정`, `/도움말`, `/출석체크`, `/랭크`, `/티켓닫기`, `/건의`, `/후원`, `/초대`, `/약관`, `/데이터삭제`, `/서버데이터삭제`"
            embed = discord.Embed(
                title="🌐 글로벌 슬래시 명령어 전역 동기화 완료!",
                description=(
                    f"✅ **총 `{len(synced)}개`**({core_list_txt})의 슬래시 명령어가 Discord API에 글로벌 등록되었습니다.\n"
                    "나머지 모든 기능은 `/설정` 통합 허브에서 이용 가능합니다."
                ),
                color=discord.Color.blue(),
                timestamp=datetime.datetime.now(core.KST)
            )
            embed.set_footer(text=f"[봇주 전용] 실행자: {interaction.user.display_name}")
            await core.send_v2(interaction.followup, embed=embed)
        except Exception as e:
            await interaction.followup.send(f"⚠️ 글로벌 동기화 오류: `{e}`", ephemeral=True)

    @discord.ui.button(label="🧹 중복 정리 & 글로벌 단일화", style=discord.ButtonStyle.secondary, row=1)
    async def clean_sync_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not await self._check_permission(interaction):
            return

        await core.safe_defer(interaction)
        try:
            bot.prune_slash_tree_to_core()
            app_id = bot.application_id or (bot.application.id if bot.application else bot.user.id)
            if self.guild:
                try:
                    await bot.http.bulk_upsert_guild_commands(app_id, self.guild.id, [])
                except Exception as ex:
                    print(f"⚠️ bulk_upsert_guild_commands notice: {ex}", flush=True)
                bot.tree.clear_commands(guild=self.guild)
                try:
                    await bot.tree.sync(guild=self.guild)
                except Exception:
                    pass

            synced_global = await bot.tree.sync()
            core_list_txt = "`/설정`, `/도움말`, `/출석체크`, `/랭크`, `/티켓닫기`, `/건의`, `/후원`, `/초대`, `/약관`, `/데이터삭제`, `/서버데이터삭제`"

            embed = discord.Embed(
                title="✨ 슬래시 명령어 중복 정리 완료!",
                description=(
                    f"✅ 현재 서버의 길드 전용 캐시를 비우고 글로벌 단일 세트({core_list_txt})로 정돈했습니다.\n"
                    f"👉 글로벌 슬래시 명령어: **`{len(synced_global)}개`**"
                ),
                color=discord.Color.green(),
                timestamp=datetime.datetime.now(core.KST)
            )
            embed.set_footer(text=f"[봇주 전용] 실행자: {interaction.user.display_name}")
            await core.send_v2(interaction.followup, embed=embed)
        except Exception as e:
            await interaction.followup.send(f"⚠️ 동기화 처리 중 오류: `{e}`", ephemeral=True)

    @discord.ui.button(label="🔄 모듈 핫 리로드 & 동기화", style=discord.ButtonStyle.danger, row=1)
    async def reload_sync_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not await self._check_permission(interaction):
            return

        await core.safe_defer(interaction)
        reloaded = []
        failed = []
        ext_keys = [e for e in bot.extensions.keys() if e != "cogs.dashboard"]
        if "cogs.dashboard" in bot.extensions:
            ext_keys.append("cogs.dashboard")
        for ext in ext_keys:
            try:
                await bot.reload_extension(ext)
                _sync_extension_parent_attr(ext)
                reloaded.append(ext)
            except Exception as e:
                failed.append(f"{ext}: {e}")

        bot.refresh_views_after_reload()
        bot.prune_slash_tree_to_core()
        try:
            if self.guild:
                try:
                    bot.tree.clear_commands(guild=self.guild)
                    await bot.tree.sync(guild=self.guild)
                except Exception:
                    pass
            synced = await bot.tree.sync()
            sync_ok = f"글로벌 `{len(synced)}개` (`/설정`, `/도움말`, `/출석체크`, `/랭크`, `/티켓닫기`, `/건의`, `/후원`, `/초대`, `/약관`, `/데이터삭제`, `/서버데이터삭제`) 갱신 완료"
        except Exception as e:
            sync_ok = f"동기화 오류: {e}"

        desc = [
            f"✅ **확장 모듈 `{len(reloaded)}개` 재로딩 완료:**",
            ", ".join(f"`{r}`" for r in reloaded),
            "",
            f"📡 **슬래시 동기화:** {sync_ok}"
        ]
        if failed:
            desc.append("\n⚠️ **재로딩 실패 모듈:**\n" + "\n".join(f"• {f}" for f in failed))

        embed = discord.Embed(
            title="🔄 봇 Cogs 확장 모듈 핫 리로드 & 동기화 완료!",
            description="\n".join(desc),
            color=discord.Color.gold(),
            timestamp=datetime.datetime.now(core.KST)
        )
        embed.set_footer(text=f"[봇주 전용] 실행자: {interaction.user.display_name}")
        await core.send_v2(interaction.followup, embed=embed)


def _format_commit_lines_highlighted(raw_lines: list[str], repo_url: str = "", limit: int = 10) -> str:
    """'8781bfd 커밋 제목' 형태의 git log --oneline 줄들을 커밋 ID를 굵은 배지/링크로 강조하고 제목과 명확히 구분해 포맷합니다."""
    out: list[str] = []
    for ln in (raw_lines or [])[:limit]:
        parts = ln.strip().split(" ", 1)
        if not parts or not parts[0]:
            continue
        sha = parts[0].strip()
        msg = (parts[1].strip() if len(parts) > 1 else "(메시지 없음)").replace("`", "ʼ")
        if len(msg) > 95:
            msg = msg[:95].rstrip() + "…"
        if repo_url:
            sha_badge = f"[**`[{sha}]`**]({repo_url}/commit/{sha})"
        else:
            sha_badge = f"**`[{sha}]`**"
        out.append(f"• {sha_badge}  ┃  {msg}")
    if len(raw_lines or []) > limit:
        out.append(f"  *(…외 `{len(raw_lines) - limit}건` 더 있음)*")
    return "\n".join(out)


# ==========================================
# 현재 봇에 반영 중인 GitHub 커밋/버전 및 누적 업데이트 반영 (봇 주인 전용)
# ==========================================
def get_local_head_short_sha() -> str:
    import subprocess
    repo_dir = os.path.dirname(os.path.abspath(__file__))
    try:
        p = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=repo_dir, capture_output=True, text=True, timeout=5)
        return (p.stdout or "").strip() or "unknown"
    except Exception:
        return "unknown"


async def build_git_version_embed_and_info() -> tuple[discord.Embed, dict]:
    import subprocess
    repo_dir = os.path.dirname(os.path.abspath(__file__))

    def _inspect_git_version() -> dict:
        def _run(cmd: list[str], timeout_s: int = 20) -> tuple[int, str]:
            try:
                p = subprocess.run(cmd, cwd=repo_dir, capture_output=True, text=True, timeout=timeout_s)
                out = ((p.stdout or "") + ("\n" + p.stderr if p.stderr else "")).strip()
                return p.returncode, out
            except Exception as exc:
                return 1, str(exc)

        _, short_sha = _run(["git", "rev-parse", "--short", "HEAD"])
        _, full_sha = _run(["git", "rev-parse", "HEAD"])
        _, branch = _run(["git", "rev-parse", "--abbrev-ref", "HEAD"])
        branch = branch if branch and branch != "HEAD" else "master"
        _, subj = _run(["git", "log", "-1", "--format=%s"])
        _, author = _run(["git", "log", "-1", "--format=%an"])
        _, commit_ts = _run(["git", "log", "-1", "--format=%ct"])
        _, recent_commits = _run(["git", "log", "--oneline", "-n", "5"])
        _, remote_url = _run(["git", "config", "--get", "remote.origin.url"])

        _run(["git", "fetch", "origin", branch], timeout_s=15)
        behind_cnt = 0
        pending_commits: list[str] = []
        remote_commits: list[str] = []
        remote_sha = ""
        remote_full_sha = ""
        remote_subj = ""
        remote_ts = 0

        rc_r, r_sha = _run(["git", "rev-parse", "--short", f"origin/{branch}"])
        if rc_r == 0 and r_sha:
            remote_sha = r_sha
            _, remote_full_sha = _run(["git", "rev-parse", f"origin/{branch}"])
            _, remote_subj = _run(["git", "log", "-1", "--format=%s", f"origin/{branch}"])
            _, r_ts_txt = _run(["git", "log", "-1", "--format=%ct", f"origin/{branch}"])
            remote_ts = int(r_ts_txt) if r_ts_txt.isdigit() else 0
            _, rem_list_txt = _run(["git", "log", "--oneline", f"origin/{branch}", "-n", "5"])
            remote_commits = [ln.strip() for ln in rem_list_txt.splitlines() if ln.strip()]
            _, behind_txt = _run(["git", "rev-list", "--count", f"HEAD..origin/{branch}"])
            if behind_txt.isdigit():
                behind_cnt = int(behind_txt)
            if behind_cnt > 0:
                _, pend_txt = _run(["git", "log", "--oneline", f"HEAD..origin/{branch}", "-n", "15"])
                pending_commits = [ln.strip() for ln in pend_txt.splitlines() if ln.strip()]

        clean_repo_url = ""
        if remote_url:
            u = remote_url.strip()
            if u.startswith("git@github.com:"):
                u = "https://github.com/" + u[len("git@github.com:"):]
            if u.endswith(".git"):
                u = u[:-4]
            if u.startswith("https://github.com/"):
                clean_repo_url = u

        return {
            "short_sha": short_sha or "unknown",
            "full_sha": full_sha or "",
            "branch": branch,
            "subject": subj or "(커밋 메시지 없음)",
            "author": author or "-",
            "commit_unix": int(commit_ts) if commit_ts.isdigit() else 0,
            "recent_commits": [ln.strip() for ln in recent_commits.splitlines() if ln.strip()],
            "repo_url": clean_repo_url,
            "remote_sha": remote_sha or short_sha or "unknown",
            "remote_full_sha": remote_full_sha,
            "remote_subject": remote_subj or subj or "-",
            "remote_unix": remote_ts,
            "remote_commits": remote_commits,
            "behind_cnt": behind_cnt,
            "pending_commits": pending_commits,
        }

    info = await asyncio.to_thread(_inspect_git_version)
    short_sha = info["short_sha"]
    full_sha = info["full_sha"]
    remote_sha = info["remote_sha"]
    remote_full_sha = info["remote_full_sha"]
    repo_url = info["repo_url"]
    commit_link = f"[`{short_sha}`]({repo_url}/commit/{full_sha})" if (repo_url and full_sha) else f"`{short_sha}`"
    remote_link = f"[`{remote_sha}`]({repo_url}/commit/{remote_full_sha})" if (repo_url and remote_full_sha) else f"`{remote_sha}`"

    def _fmt_ts(ts_u: int) -> str:
        if ts_u > 0:
            kst_dt = datetime.datetime.fromtimestamp(ts_u, tz=core.KST).strftime("%Y-%m-%d %H:%M:%S KST")
            return f"`{kst_dt}` (<t:{ts_u}:R>)"
        return "-"

    behind_cnt = info["behind_cnt"]
    if behind_cnt > 0:
        sync_state = f"🟡 **GitHub에 미반영 업데이트 `{behind_cnt}건` 대기 중** (`{short_sha}` ➔ `{remote_sha}`)"
        color = discord.Color.gold()
    else:
        sync_state = f"🟢 **현재 봇과 GitHub 최신 버전이 동일합니다** (`{short_sha}`)"
        color = discord.Color.from_rgb(46, 204, 113)

    desc_lines = [
        f"• **동기화 상태:** {sync_state}",
        "",
        "**🤖 현재 봇에 반영 중인 버전 (`HEAD`)**",
        f"• **커밋:** {commit_link} (`{info['branch']}`) · **시각:** {_fmt_ts(info['commit_unix'])}",
        f"• **내용:** `{info['subject'][:140]}`",
        "",
        f"**🐙 현재 GitHub 최신 버전 (`origin/{info['branch']}`)**",
        f"• **커밋:** {remote_link} · **시각:** {_fmt_ts(info['remote_unix'])}",
        f"• **내용:** `{info['remote_subject'][:140]}`",
    ]

    if behind_cnt > 0 and info["pending_commits"]:
        pend_fmt = _format_commit_lines_highlighted(info["pending_commits"], repo_url=repo_url, limit=10)
        desc_lines.append(f"\n**📦 아직 반영되지 않은 대기 커밋 (`{behind_cnt}건`)**\n{pend_fmt}")

    if info["recent_commits"]:
        rec_fmt = _format_commit_lines_highlighted(info["recent_commits"], repo_url=repo_url, limit=5)
        desc_lines.append(f"\n**📌 현재 봇에 반영된 최근 커밋**\n{rec_fmt}")

    if behind_cnt > 0 and info["remote_commits"]:
        rem_fmt = _format_commit_lines_highlighted(info["remote_commits"], repo_url=repo_url, limit=5)
        desc_lines.append(f"\n**🐙 현재 GitHub에 올라와 있는 최근 커밋**\n{rem_fmt}")

    embed = discord.Embed(
        title=f"🔖 norosi 버전 현황 — 봇 `{short_sha}` / GitHub `{remote_sha}`",
        description="\n".join(desc_lines)[:4000],
        color=color,
        timestamp=datetime.datetime.now(core.KST),
    )
    return embed, info


async def execute_github_update(force_restart: bool = False) -> tuple[discord.Embed, bool]:
    import importlib
    import subprocess
    repo_dir = os.path.dirname(os.path.abspath(__file__))

    def _git_pull_sync() -> dict:
        def _run(cmd: list[str]) -> tuple[int, str]:
            p = subprocess.run(cmd, cwd=repo_dir, capture_output=True, text=True, timeout=45)
            out = ((p.stdout or "") + ("\n" + p.stderr if p.stderr else "")).strip()
            return p.returncode, out

        _, old_sha = _run(["git", "rev-parse", "--short", "HEAD"])
        _, branch = _run(["git", "rev-parse", "--abbrev-ref", "HEAD"])
        branch = branch if branch and branch != "HEAD" else "master"
        _, remote_url = _run(["git", "config", "--get", "remote.origin.url"])

        rc_f, out_f = _run(["git", "fetch", "origin", branch])
        if rc_f != 0:
            return {"ok": False, "err": f"git fetch 실패:\n{core.redact_secrets(out_f)[:600]}"}

        _, commits_txt = _run(["git", "log", "--oneline", f"HEAD..origin/{branch}", "-n", "25"])
        _, total_behind_txt = _run(["git", "rev-list", "--count", f"HEAD..origin/{branch}"])
        behind_cnt = int(total_behind_txt) if total_behind_txt.isdigit() else 0
        _, total_ahead_txt = _run(["git", "rev-list", "--count", f"origin/{branch}..HEAD"])
        ahead_cnt = int(total_ahead_txt) if total_ahead_txt.isdigit() else 0
        _, changed_txt = _run(["git", "diff", "--name-only", f"HEAD..origin/{branch}"])
        changed_files = [ln.strip() for ln in changed_txt.splitlines() if ln.strip()]

        if behind_cnt > 0 or ahead_cnt > 0:
            if ahead_cnt > 0:
                _run(["git", "reset", "--hard", f"origin/{branch}"])
            else:
                rc_p, _ = _run(["git", "pull", "--ff-only", "origin", branch])
                if rc_p != 0:
                    _run(["git", "reset", "--hard", f"origin/{branch}"])
        _, new_sha = _run(["git", "rev-parse", "--short", "HEAD"])
        clean_repo_url = ""
        if remote_url:
            u = remote_url.strip()
            if u.startswith("git@github.com:"):
                u = "https://github.com/" + u[len("git@github.com:"):]
            if u.endswith(".git"):
                u = u[:-4]
            if u.startswith("https://github.com/"):
                clean_repo_url = u
        return {
            "ok": True,
            "branch": branch,
            "old_sha": old_sha,
            "new_sha": new_sha,
            "behind_cnt": behind_cnt,
            "commits": [ln.strip() for ln in commits_txt.splitlines() if ln.strip()],
            "changed_files": changed_files,
            "repo_url": clean_repo_url,
        }

    pull_info = await asyncio.to_thread(_git_pull_sync)
    if not pull_info.get("ok"):
        err_emb = discord.Embed(
            title="❌ GitHub 업데이트 가져오기 실패",
            description=f"```\n{pull_info.get('err')}\n```",
            color=discord.Color.red(),
        )
        return err_emb, False

    changed_files: list[str] = pull_info["changed_files"]
    reqs_touched = "requirements.txt" in changed_files
    bot_py_touched = ("bot.py" in changed_files) or ("core.py" in changed_files) or reqs_touched
    need_restart = force_restart or bot_py_touched
    pip_status_line = ""
    if reqs_touched:
        def _pip_install_sync() -> tuple[int, str]:
            try:
                p = subprocess.run(
                    [sys.executable, "-m", "pip", "install", "-q", "-r", "requirements.txt"],
                    cwd=repo_dir,
                    capture_output=True,
                    text=True,
                    timeout=180,
                )
                out = ((p.stdout or "") + ("\n" + p.stderr if p.stderr else "")).strip()
                if p.returncode == 0:
                    try:
                        subprocess.run(
                            [sys.executable, "-m", "pip", "install", "-q", "-U", "yt-dlp[default]"],
                            cwd=repo_dir,
                            capture_output=True,
                            text=True,
                            timeout=120,
                        )
                    except Exception:
                        pass
                return p.returncode, out
            except Exception as exc:
                return 1, str(exc)

        pip_rc, pip_out = await asyncio.to_thread(_pip_install_sync)
        if pip_rc == 0:
            pip_status_line = "• **패키지 동기화:** `requirements.txt` 자동 설치 완료 ✅"
        else:
            pip_status_line = f"• **패키지 동기화 경고:** `{core.redact_secrets(pip_out)[:160]}`"

    # 업데이트 반영 전 안전 스냅샷 생성 및 핫리로드 가드 활성화
    try:
        await asyncio.to_thread(core.create_daily_db_snapshot, "pre_update")
    except Exception:
        pass
    bot._hot_reload_in_progress = True
    global _VERSION_ENTRIES_CACHE
    _VERSION_ENTRIES_CACHE = None
    reloaded_cores: list[str] = []
    reloaded_cogs: list[str] = []
    failed_cogs: list[str] = []
    try:
        for mod_name in (
            "core",
            "chat_archive_core",
            "rank_core",
            "economy_core",
            "genshin_core",
            "hsr_core",
            "fishing_core",
            "life_core",
            "other_life_endings",
            "other_life_narratives",
            "other_life_core",
            "routine_core",
            "sns_embed_core",
            "ticket_core",
            "forum_core",
            "community_core",
            "version_info",
        ):
            should_reload_mod = (
                mod_name in sys.modules
                and (not changed_files or f"{mod_name}.py" in changed_files or ("core.py" in changed_files and mod_name != "core"))
            )
            if should_reload_mod:
                try:
                    if mod_name == "core":
                        if hasattr(core, "flush_and_wait_persist"):
                            await asyncio.to_thread(core.flush_and_wait_persist, 3.0)
                        _preserve_attrs = (
                            "_DATA_CACHE",
                            "_DATA_LOCK",
                            "_DISK_IO_LOCK",
                            "_FIREBASE_SYNC_LOCK",
                            "_FIREBASE_OAUTH_LOCK",
                            "_IMAGE_CACHE_LOCK",
                            "_THUMB_CACHE_LOCK",
                            "_FONT_CACHE_LOCK",
                            "_OPS_USAGE_BUFFER",
                            "_OPS_ERROR_BUFFER",
                            "_OPS_ACTIVE_USERS",
                            "_OPS_RECENT_ERRORS",
                            "_OPS_HYDRATED_FROM_DB",
                            "_OPS_DIRTY",
                            "_OPS_LOCK",
                            "_PERSIST_Dirty",
                            "_PERSIST_WORKER_RUNNING",
                            "_PERSIST_THREAD",
                            "_SAVE_GENERATION",
                            "_LAST_FB_PUT_GEN",
                            "PROSEKA_KR_CARDS",
                            "PROSEKA_KR_COSTUMES",
                            "ACTIVE_POMODORO_TASKS",
                            "ACTIVE_HARDCORE_STUDY_TASKS",
                            "GACHA_GLOBAL_COOLDOWN",
                            "_SUPPRESSED_DELETE_LOG_MSG_IDS",
                            "_THUMB_FETCH_POOL",
                        )
                        saved_map = {a: getattr(core, a) for a in _preserve_attrs if hasattr(core, a)}
                        saved_registry = dict(getattr(core, "SAFE_VIEW_REGISTRY", {}))
                        saved_owner_id = getattr(core, "BOT_OWNER_ID", 0)
                        saved_runtime_owners = set(getattr(core, "_RUNTIME_OWNER_IDS", set()))
                        importlib.reload(sys.modules[mod_name])
                        new_pool = getattr(core, "_THUMB_FETCH_POOL", None)
                        old_pool = saved_map.get("_THUMB_FETCH_POOL")
                        if new_pool is not None and old_pool is not None and new_pool is not old_pool:
                            try:
                                new_pool.shutdown(wait=False)
                            except Exception:
                                pass
                        for attr_name, attr_val in saved_map.items():
                            setattr(core, attr_name, attr_val)
                        if saved_registry:
                            for r_k, r_cls in saved_registry.items():
                                core.SAFE_VIEW_REGISTRY.setdefault(r_k, r_cls)
                        if saved_owner_id:
                            core.register_bot_owner_ids(saved_owner_id)
                        if saved_runtime_owners:
                            core.register_bot_owner_ids(*saved_runtime_owners)
                    else:
                        if mod_name == "sns_embed_core":
                            old_sns = sys.modules.get("sns_embed_core")
                            close_fn = getattr(old_sns, "close_sns_http_session", None)
                            if callable(close_fn):
                                try:
                                    await close_fn()
                                except Exception:
                                    pass
                        importlib.reload(sys.modules[mod_name])
                    if f"{mod_name}.py" in changed_files:
                        reloaded_cores.append(mod_name)
                except Exception as e:
                    print(f"⚠️ [{mod_name}] 코어 모듈 리로드 오류: {e}", flush=True)

        ext_keys = [e for e in bot.extensions.keys() if e != "cogs.dashboard"]
        if "cogs.dashboard" in bot.extensions:
            ext_keys.append("cogs.dashboard")
        for ext in ext_keys:
            try:
                await bot.reload_extension(ext)
                _sync_extension_parent_attr(ext)
                reloaded_cogs.append(ext)
            except Exception as e:
                failed_cogs.append(f"`{ext}`: {e}")
        try:
            bot.tree.on_error = bot.on_app_command_error
            bot.tree.interaction_check = bot._global_tree_interaction_check
        except Exception:
            pass
    finally:
        if not need_restart:
            bot._hot_reload_in_progress = False

    # 핫리로드 후 기존 ViewStore(_views 및 _synced_message_views)에 남은 구버전 View를 정리하고 전역 지속 View를 최신 클래스로 재등록
    bot.refresh_views_after_reload()

    bot.prune_slash_tree_to_core()

    behind_cnt = pull_info["behind_cnt"]
    old_sha = pull_info["old_sha"]
    new_sha = pull_info["new_sha"]
    commits = pull_info["commits"]

    if behind_cnt == 0:
        header_line = f"ℹ️ **이미 최신 버전(`{new_sha}`)입니다.** 전체 모듈 `{len(reloaded_cogs)}개`를 다시 불러왔습니다."
    else:
        header_line = f"✅ **누적 커밋 `{behind_cnt}건` (`{old_sha}` ➔ `{new_sha}`) 다운로드 및 반영 완료!**"

    desc_lines = [
        header_line,
        f"• **브랜치:** `{pull_info['branch']}` · **변경 파일:** `{len(changed_files)}개` · **리로드된 모듈:** `{len(reloaded_cogs)}개`",
    ]
    if reloaded_cores:
        desc_lines.append(f"• **갱신된 코어:** {', '.join(f'`{m}`' for m in reloaded_cores)}")
    if pip_status_line:
        desc_lines.append(pip_status_line)
    if commits:
        commit_fmt = _format_commit_lines_highlighted(commits, repo_url=pull_info.get("repo_url", ""), limit=15)
        desc_lines.append(f"\n**📝 이번에 반영된 GitHub 커밋 내역**\n{commit_fmt}")
    if failed_cogs:
        desc_lines.append("⚠️ **일부 모듈 리로드 오류:**\n" + "\n".join(failed_cogs[:5]))

    if need_restart:
        desc_lines.append("\n🔄 **`bot.py`/`core.py` 본체 변경(또는 재시작 옵션)이 감지되어 잠시 후 봇 프로세스를 자동 재기동합니다.**")

    embed = discord.Embed(
        title="🚀 norosi GitHub 업데이트 반영 완료",
        description="\n".join(desc_lines)[:4000],
        color=discord.Color.from_rgb(46, 204, 113) if not failed_cogs else discord.Color.gold(),
        timestamp=datetime.datetime.now(core.KST),
    )
    return embed, need_restart


class OwnerVersionUpdateView(core.SafeView):
    """!현재버전 및 !무로시 화면에서 대기 중인 업데이트를 원클릭 반영하거나 전체 재시작·새로고침하는 봇 주인 전용 뷰"""
    _v2_hero_cta = ('btn_apply_update',)
    _v2_overflow_mode = "none"

    def __init__(self, has_pending: bool = False):
        super().__init__(timeout=300)
        self.has_pending = bool(has_pending)
        self._sync_buttons()

    def _sync_buttons(self):
        self.btn_apply_update.style = discord.ButtonStyle.success if self.has_pending else discord.ButtonStyle.secondary
        self.btn_apply_update.label = "🚀 지금 업데이트 반영" if self.has_pending else "🔄 모듈 다시 불러오기"

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if not await super().interaction_check(interaction):
            return False
        if not await bot.is_bot_owner_user(interaction.user):
            await core.safe_send_response(interaction, "❌ **👑 봇 주인(소유자)** 만 조작할 수 있습니다.", ephemeral=True)
            return False
        return True

    @discord.ui.button(label="🚀 지금 업데이트 반영", style=discord.ButtonStyle.success, row=0)
    async def btn_apply_update(self, interaction: discord.Interaction, button: discord.ui.Button):
        await core.safe_defer(interaction)
        embed, need_restart = await execute_github_update(force_restart=False)
        self.has_pending = False
        self._sync_buttons()
        await core.safe_edit_response(interaction, embed=embed, view=self)
        if need_restart:
            await bot.prepare_for_shutdown_or_restart(close_web=True)
            await asyncio.sleep(1.5)
            os.execv(sys.executable, [sys.executable] + sys.argv)

    @discord.ui.button(label="🔄 버전 새로고침", style=discord.ButtonStyle.primary, row=0)
    async def btn_refresh_version(self, interaction: discord.Interaction, button: discord.ui.Button):
        await core.safe_defer(interaction)
        embed, info = await build_git_version_embed_and_info()
        self.has_pending = bool(info.get("behind_cnt", 0) > 0)
        self._sync_buttons()
        await core.safe_edit_response(interaction, embed=embed, view=self)

    @discord.ui.button(label="🔁 전체 재시작", style=discord.ButtonStyle.danger, row=0)
    async def btn_full_restart(self, interaction: discord.Interaction, button: discord.ui.Button):
        await core.safe_defer(interaction)
        embed, _ = await execute_github_update(force_restart=True)
        for child in self.children:
            if hasattr(child, "disabled"):
                child.disabled = True
        await core.safe_edit_response(interaction, embed=embed, view=self)
        await bot.prepare_for_shutdown_or_restart(close_web=True)
        await asyncio.sleep(1.2)
        os.execv(sys.executable, [sys.executable] + sys.argv)


_VERSION_ENTRIES_CACHE: tuple[float, list[dict], str, str] | None = None


def _resolve_version_entries_sync(force_refresh: bool = False) -> tuple[list[dict], str, str]:
    global _VERSION_ENTRIES_CACHE
    now_mono = time.monotonic()
    if not force_refresh and _VERSION_ENTRIES_CACHE is not None:
        cached_ts, c_entries, c_head, c_url = _VERSION_ENTRIES_CACHE
        if (now_mono - cached_ts) < 60.0:
            return [dict(e) for e in c_entries], c_head, c_url

    import importlib
    import subprocess
    import version_info
    if force_refresh:
        importlib.reload(version_info)
    repo_dir = os.path.dirname(os.path.abspath(__file__))

    def _run(cmd: list[str]) -> str:
        try:
            p = subprocess.run(cmd, cwd=repo_dir, capture_output=True, text=True, timeout=8)
            return (p.stdout or "").strip()
        except Exception:
            return ""

    head_sha = _run(["git", "rev-parse", "--short", "HEAD"]) or "unknown"
    remote_url = _run(["git", "config", "--get", "remote.origin.url"])
    clean_repo_url = ""
    if remote_url:
        u = remote_url.strip()
        if u.startswith("git@github.com:"):
            u = "https://github.com/" + u[len("git@github.com:"):]
        if u.endswith(".git"):
            u = u[:-4]
        if u.startswith("https://github.com/"):
            clean_repo_url = u

    entries: list[dict] = []
    seen_shas: set[str] = set()
    for raw_e in getattr(version_info, "VERSION_HISTORY", []):
        if not isinstance(raw_e, dict):
            continue
        e = dict(raw_e)
        c_sha = str(e.get("commit") or "").strip()
        if not c_sha or c_sha.upper() == "HEAD":
            c_sha = head_sha
            e["commit"] = c_sha
        seen_shas.add(c_sha[:7])
        entries.append(e)

    # version_info.py에 아직 수동 기재되지 않은 최근 Git 커밋도 누락 없이 자동 보완
    git_log_raw = _run(["git", "log", "-n", "12", "--format=%h|%cs|%s"])
    for ln in git_log_raw.splitlines():
        parts = ln.split("|", 2)
        if len(parts) != 3:
            continue
        g_sha, g_date, g_subj = parts[0].strip(), parts[1].strip(), parts[2].strip()
        if g_sha[:7] in seen_shas:
            continue
        seen_shas.add(g_sha[:7])
        diff_stat = _run(["git", "show", "--stat", "--oneline", g_sha])
        stat_lines = [s.strip() for s in diff_stat.splitlines()[1:] if s.strip()][:6]
        entries.append({
            "commit": g_sha,
            "date": g_date,
            "title": g_subj,
            "added": [],
            "changed": [f"`{sl}`" for sl in stat_lines] if stat_lines else [g_subj],
            "security": [],
        })
    _VERSION_ENTRIES_CACHE = (now_mono, entries, head_sha, clean_repo_url)
    return [dict(e) for e in entries], head_sha, clean_repo_url


class OwnerVersionChangelogView(core.SafeView):
    _v2_hero_cta = ("cmp",)
    _v2_collapsible_mode = "accordion"
    """봇 주인 전용 !버전 — GitHub 커밋 기준 버전별 추가/수정/보안 변경사항 열람 뷰"""

    def __init__(self, entries: list[dict] | None = None, head_sha: str = "", repo_url: str = "", index: int = 0):
        super().__init__(timeout=600)
        if not entries:
            entries, head_sha, repo_url = _resolve_version_entries_sync()
        self.entries = entries or []
        self.head_sha = head_sha or get_local_head_short_sha()
        self.repo_url = repo_url
        self.index = max(0, min(index, max(0, len(self.entries) - 1)))
        self._rebuild_items()

    def _restore_from_message(self, interaction: discord.Interaction):
        msg = getattr(interaction, "message", None)
        if msg and msg.embeds:
            title = getattr(msg.embeds[0], "title", "") or ""
            for i, e in enumerate(self.entries):
                sha = str(e.get("commit") or "")[:7]
                if sha and f"[{sha}]" in title:
                    self.index = i
                    self._rebuild_items()
                    break

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if not await super().interaction_check(interaction):
            return False
        if not await bot.is_bot_owner_user(interaction.user):
            await core.safe_send_response(interaction, "❌ 이 화면은 **👑 봇 주인(소유자)** 만 조작할 수 있습니다.", ephemeral=True)
            return False
        return True

    def _rebuild_items(self):
        self.clear_items()
        if self.entries:
            opts = []
            for i, e in enumerate(self.entries[:25]):
                sha = str(e.get("commit") or "-")[:7]
                is_cur = (sha == self.head_sha[:7])
                lbl = f"[{sha}] {'(현재 반영) ' if is_cur else ''}{str(e.get('title') or '')}"[:95]
                opts.append(
                    discord.SelectOption(
                        label=lbl,
                        value=str(i),
                        description=f"날짜: {e.get('date', '-')}"[:95],
                        default=(i == self.index),
                    )
                )
            sel = discord.ui.Select(
                placeholder="🔖 열람할 커밋 버전을 선택하세요...",
                options=opts,
                row=0,
                custom_id="norosi:OwnerVersionChangelogView:select",
            )
            sel.callback = self._on_select
            self.add_item(sel)

        prev_b = discord.ui.Button(
            label="◀ 최신 쪽",
            style=discord.ButtonStyle.secondary,
            disabled=(self.index <= 0),
            row=1,
            custom_id="norosi:OwnerVersionChangelogView:prev",
        )
        prev_b.callback = self._on_prev
        self.add_item(prev_b)

        next_b = discord.ui.Button(
            label="이전 커밋 ▶",
            style=discord.ButtonStyle.secondary,
            disabled=(self.index >= len(self.entries) - 1),
            row=1,
            custom_id="norosi:OwnerVersionChangelogView:next",
        )
        next_b.callback = self._on_next
        self.add_item(next_b)

        cmp_b = discord.ui.Button(
            label="🐙 GitHub 동기화 비교",
            style=discord.ButtonStyle.primary,
            row=1,
            custom_id="norosi:OwnerVersionChangelogView:cmp",
        )
        cmp_b.callback = self._on_compare
        self.add_item(cmp_b)

    def build_embed(self) -> discord.Embed:
        if not self.entries:
            return discord.Embed(title="📜 버전 변경 기록 없음", description="기록된 버전 내역이 없습니다.", color=discord.Color.greyple())
        cur = self.entries[self.index]
        sha = str(cur.get("commit") or "unknown")[:7]
        sha_link = f"[**`[{sha}]`**]({self.repo_url}/commit/{sha})" if self.repo_url else f"**`[{sha}]`**"
        is_active = (sha == self.head_sha[:7])
        active_badge = " · 🟢 **현재 봇 반영 버전**" if is_active else f" · (현재 반영: `{self.head_sha}`)"

        lines = [
            f"• **커밋 버전:** {sha_link}  ·  📅 `{cur.get('date', '-')}`{active_badge}",
            f"• **요약:** **{cur.get('title', '-')}**",
            "",
        ]
        added = cur.get("added") or []
        changed = list(cur.get("changed") or []) + list(cur.get("improved") or [])
        fixed = cur.get("fixed") or []
        sec = cur.get("security") or []
        if added:
            lines.append("**✨ 추가된 기능**")
            lines.extend(f"• {x}" for x in added)
            lines.append("")
        if changed:
            lines.append("**🛠️ 수정 및 개선 사항**")
            lines.extend(f"• {x}" for x in changed)
            lines.append("")
        if fixed:
            lines.append("**🔧 버그 수정 및 안정화**")
            lines.extend(f"• {x}" for x in fixed)
            lines.append("")
        if sec:
            lines.append("**🛡️ 보안 강화 내역**")
            lines.extend(f"• {x}" for x in sec)
            lines.append("")

        embed = discord.Embed(
            title=f"📜 norosi 버전 변경 기록 — [{sha}] ({self.index + 1}/{len(self.entries)})",
            description="\n".join(lines).strip()[:4000],
            color=discord.Color.from_rgb(0, 204, 221) if is_active else discord.Color.blurple(),
            timestamp=datetime.datetime.now(core.KST),
        )
        return embed

    async def _on_select(self, interaction: discord.Interaction):
        val = (interaction.data or {}).get("values", ["0"])[0]
        if str(val).isdigit():
            self.index = max(0, min(int(val), max(0, len(self.entries) - 1)))
        self._rebuild_items()
        await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)

    async def _on_prev(self, interaction: discord.Interaction):
        self.index = max(0, self.index - 1)
        self._rebuild_items()
        await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)

    async def _on_next(self, interaction: discord.Interaction):
        self.index = min(max(0, len(self.entries) - 1), self.index + 1)
        self._rebuild_items()
        await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)

    async def _on_compare(self, interaction: discord.Interaction):
        await core.safe_defer(interaction, ephemeral=True)
        emb, info = await build_git_version_embed_and_info()
        v = OwnerVersionUpdateView(has_pending=(info.get("behind_cnt", 0) > 0))
        await core.send_v2(interaction.followup, embed=emb, view=v, ephemeral=True)


@bot.command(name="버전")
async def version_changelog_command(ctx: commands.Context, target_commit: Optional[str] = None):
    """[봇 주인 전용] version_info.py 및 GitHub 커밋 기준으로 각 버전에 무엇이 추가·수정되었는지 확인합니다."""
    if not await bot.is_bot_owner_user(ctx.author):
        await core.send_v2(ctx, content="❌ 이 명령어는 **👑 봇 주인(소유자)** 만 사용할 수 있습니다.", delete_after=5)
        return
    entries, head_sha, repo_url = await asyncio.to_thread(_resolve_version_entries_sync)
    init_idx = 0
    if target_commit:
        q = target_commit.strip().lower().strip("[]`")
        for i, e in enumerate(entries):
            if str(e.get("commit") or "").lower().startswith(q):
                init_idx = i
                break
    view = OwnerVersionChangelogView(entries=entries, head_sha=head_sha, repo_url=repo_url, index=init_idx)
    await core.send_v2(ctx, embed=view.build_embed(), view=view)


def _humanize_changelog_line(raw: str) -> str:
    """기술적 파일명·함수명·기호를 제거해 일반 이용자가 이해하기 쉬운 한 줄 안내로 정리합니다."""
    s = str(raw or "").strip()
    if not s:
        return ""
    # 선두의 `file.py` (`symbol`): 접두어 제거
    s = re.sub(
        r"^(?:`[^`]+`(?:\s*\([^)]*\))?(?:\s*,\s*|\s*&\s*)?)+:\s*",
        "",
        s,
    )
    # 괄호 안의 코드 심볼 표기 (`_func`, `ClassName`) 제거
    s = re.sub(r"\s*\(`[^`]+`\)", "", s)
    # 백틱 제거 (일반 텍스트 가독성 향상)
    s = s.replace("`", "")
    # 연속 공백 정리
    s = re.sub(r"\s{2,}", " ", s).strip(" ·-")
    return s


def select_unannounced_update_entries(
    entries: list[dict],
    last_announced_commit: str = "",
    explicit_count: int | None = None,
    max_entries: int = 8,
) -> list[dict]:
    """
    업데이트 공지 대상 항목을 자동 선별합니다.
    - explicit_count가 지정되면 해당 개수만큼 반환합니다.
    - 이전 공지 이력(last_announced_commit)이 있으면 그 이후에 쌓인 미공지 업데이트를 모두 포함합니다.
    - 공지 이력이 전혀 없으면(첫 공지) 최신 user_notes가 기재된 연속 항목(없으면 최근 5건)을 함께 포함합니다.
    """
    if not entries:
        return []
    cap = max(1, min(10, int(max_entries or 8)))
    if explicit_count is not None:
        return entries[: max(1, min(10, int(explicit_count)))]

    last_sha = str(last_announced_commit or "").strip()[:7].lower()
    if last_sha:
        unannounced: list[dict] = []
        found_marker = False
        for ent in entries:
            c_sha = str(ent.get("commit") or "").strip()[:7].lower()
            if c_sha and c_sha == last_sha:
                found_marker = True
                break
            unannounced.append(ent)
            if len(unannounced) >= cap:
                break
        if unannounced:
            return unannounced
        if found_marker:
            # 이미 최신 커밋까지 공지 완료된 상태에서 재실행 시 최신 1건 출력
            return entries[:1]

    # 공지 이력이 없거나 이전 커밋을 찾을 수 없는 경우: user_notes가 있는 최근 연속 항목 포함 (없으면 최근 5건)
    noted: list[dict] = []
    for ent in entries[:cap]:
        if ent.get("user_notes"):
            noted.append(ent)
        elif noted:
            break
    if noted:
        return noted
    return entries[: min(5, len(entries))]


def build_user_update_notice_text(entries: list[dict], count: int | None = 1) -> str:
    """version_info.py 항목을 디스코드 마크다운(##, ###, -, >, -#)이 적용된 이용자용 업데이트 공지 메시지로 변환합니다."""
    if count is None:
        picked = entries[:10]
    else:
        picked = entries[: max(1, min(10, int(count or 1)))]
    if not picked:
        return "## 📢 norosi 업데이트 안내\n> 최근 업데이트 안내 내역이 없습니다."

    latest = picked[0]
    date_str = str(latest.get("date") or "").strip()

    user_added: list[str] = []
    user_fixed: list[str] = []
    user_changed: list[str] = []
    seen_added: set[str] = set()
    seen_fixed: set[str] = set()
    seen_changed: set[str] = set()

    def _push(target: list[str], seen: set[str], text: str) -> None:
        t = str(text or "").strip()
        if t and t not in seen:
            seen.add(t)
            target.append(t)

    for ent in picked:
        u_notes = ent.get("user_notes")
        if isinstance(u_notes, dict):
            for x in (u_notes.get("added") or []):
                _push(user_added, seen_added, x)
            for x in (u_notes.get("fixed") or []):
                _push(user_fixed, seen_fixed, x)
            for x in list(u_notes.get("changed") or []) + list(u_notes.get("improved") or []):
                _push(user_changed, seen_changed, x)
            continue
        if isinstance(u_notes, list) and u_notes:
            for x in u_notes:
                _push(user_changed, seen_changed, x)
            continue

        # user_notes가 없는 과거 항목은 기술 용어를 자동 정리해 변환
        for x in (ent.get("added") or []):
            _push(user_added, seen_added, _humanize_changelog_line(x))
        for x in (ent.get("fixed") or []):
            _push(user_fixed, seen_fixed, _humanize_changelog_line(x))
        for x in list(ent.get("changed") or []) + list(ent.get("improved") or []):
            _push(user_changed, seen_changed, _humanize_changelog_line(x))

    lines: list[str] = ["## 📢 norosi 업데이트 안내"]
    if date_str:
        scope_txt = f"최근 {len(picked)}개 업데이트 통합 안내" if len(picked) > 1 else "최신 업데이트 안내"
        lines.append(f"-# 📅 {date_str} · {scope_txt}")
    lines.extend([
        "",
        "> 이용자분들께 더 편리하고 안정적인 서비스를 제공하기 위해 아래와 같이 업데이트되었습니다.",
        "",
    ])
    if user_added:
        lines.append("### ✨ 새로 추가된 기능")
        lines.extend(f"- {x}" for x in user_added)
        lines.append("")
    if user_fixed:
        lines.append("### 🔧 오류 수정 및 개선")
        lines.extend(f"- {x}" for x in user_fixed)
        lines.append("")
    if user_changed:
        lines.append("### 📝 변경 및 안내 사항")
        lines.extend(f"- {x}" for x in user_changed)
        lines.append("")

    if not (user_added or user_fixed or user_changed):
        title_clean = _humanize_changelog_line(str(latest.get("title") or "시스템 안정화 및 개선"))
        lines.append(f"- {title_clean}")
        lines.append("")

    lines.append("-# 💡 모든 기능은 `/설정` 메뉴에서 바로 이용하실 수 있습니다. 이용 중 불편하신 점은 언제든 건의해 주세요!")
    return "\n".join(lines).strip()


def _split_notice_chunks(notice_text: str, limit: int = 1950) -> list[str]:
    """디스코드 2000자 제한을 넘지 않도록 줄 단위로 공지 메시지를 안전 분할합니다."""
    if len(notice_text) <= limit:
        return [notice_text]
    chunks: list[str] = []
    buf = ""
    for line in notice_text.splitlines():
        cand = f"{buf}\n{line}" if buf else line
        if len(cand) > limit:
            if buf:
                chunks.append(buf)
            while len(line) > limit:
                chunks.append(line[:limit])
                line = line[limit:]
            buf = line
        else:
            buf = cand
    if buf:
        chunks.append(buf)
    return chunks or [notice_text[:limit]]


def _get_custom_update_notice_sync(head_sha: str) -> str:
    d = core.load_data()
    custom = core.as_dict(core.as_dict(d.get("settings")).get("custom_update_notice"))
    saved_text = str(custom.get("text") or "").strip()
    saved_sha = str(custom.get("commit") or "").strip()[:7].lower()
    cur_sha = str(head_sha or "").strip()[:7].lower()
    if not saved_text:
        return ""
    if saved_sha and cur_sha and cur_sha != "unknown" and saved_sha != cur_sha:
        return ""
    return saved_text


def _save_custom_update_notice_sync(text: str, head_sha: str) -> None:
    with core._DATA_LOCK:
        d = core.load_data()
        settings = core.ensure_dict_path(d, "settings")
        settings["custom_update_notice"] = {
            "text": str(text or "").strip(),
            "commit": str(head_sha or "").strip()[:7],
        }
        core.save_data(d)


def _clear_custom_update_notice_sync() -> None:
    with core._DATA_LOCK:
        d = core.load_data()
        settings = core.ensure_dict_path(d, "settings")
        if "custom_update_notice" in settings:
            settings.pop("custom_update_notice", None)
            core.save_data(d)


def _find_version_entry_by_sha(entries: list[dict], token: str) -> Optional[dict]:
    """4~40자리 16진수 커밋 해시 접두사로 버전 항목을 찾습니다."""
    t = str(token or "").strip().lower()
    if not re.fullmatch(r"[0-9a-f]{4,40}", t):
        return None
    for ent in entries:
        sha = str(ent.get("commit") or "").strip().lower()
        if sha and (sha.startswith(t) or t.startswith(sha)):
            return ent
    return None


def _get_version_custom_notice_sync(version_key: str, head_sha: str = "") -> str:
    vk = str(version_key or "__merged__").strip().lower()
    if vk == "__merged__":
        return _get_custom_update_notice_sync(head_sha)
    d = core.load_data()
    by_ver = core.as_dict(core.as_dict(d.get("settings")).get("custom_update_notices_by_version"))
    return str(by_ver.get(vk[:7]) or "").strip()


def _get_all_version_custom_keys_sync() -> set[str]:
    d = core.load_data()
    by_ver = core.as_dict(core.as_dict(d.get("settings")).get("custom_update_notices_by_version"))
    return {str(k).strip().lower()[:7] for k, v in by_ver.items() if str(v or "").strip()}


def _save_version_custom_notice_sync(version_key: str, text: str, head_sha: str = "") -> None:
    vk = str(version_key or "__merged__").strip().lower()
    if vk == "__merged__":
        _save_custom_update_notice_sync(text, head_sha)
        return
    with core._DATA_LOCK:
        d = core.load_data()
        by_ver = core.ensure_dict_path(d, "settings", "custom_update_notices_by_version")
        by_ver[vk[:7]] = str(text or "").strip()
        core.save_data(d)


def _clear_version_custom_notice_sync(version_key: str) -> None:
    vk = str(version_key or "__merged__").strip().lower()
    if vk == "__merged__":
        _clear_custom_update_notice_sync()
        return
    with core._DATA_LOCK:
        d = core.load_data()
        by_ver = core.as_dict(core.as_dict(d.get("settings")).get("custom_update_notices_by_version"))
        if vk[:7] in by_ver:
            by_ver.pop(vk[:7], None)
            core.save_data(d)


def _record_last_notice_sha_sync(scope_key: str, latest_sha: str) -> None:
    sha = str(latest_sha or "").strip()[:7]
    if not sha or sha == "unknown":
        return
    with core._DATA_LOCK:
        d = core.load_data()
        notice_map = core.ensure_dict_path(d, "settings", "last_update_notice_commits")
        notice_map[scope_key] = sha
        core.save_data(d)


class UpdateNoticeVersionSelect(discord.ui.Select):
    """[봇 주인 전용] 편집·발송할 업데이트 버전을 선택하는 드롭다운"""

    def __init__(self, parent_view: "UpdateNoticeEditView"):
        self.parent_view = parent_view
        super().__init__(
            placeholder="📌 공지할 버전을 선택하세요 (미공지 통합 또는 개별 버전)...",
            min_values=1,
            max_values=1,
            options=self._build_options(),
            row=0,
            custom_id="norosi:UpdateNoticeEditView:version_select",
        )

    def _build_options(self) -> list[discord.SelectOption]:
        pv = self.parent_view
        opts: list[discord.SelectOption] = [
            discord.SelectOption(
                label="🔥 미공지 전체 통합 (자동)",
                value="__merged__",
                description=("✏️ 수정본 저장됨" if pv.merged_is_custom else "🤖 마지막 공지 이후 누적 업데이트 자동 통합")[:95],
                default=(pv.selected_key == "__merged__"),
            )
        ]
        seen_vals = {"__merged__"}
        for ent in pv.entries[:24]:
            sha = str(ent.get("commit") or "").strip()[:7].lower()
            if not sha or sha in seen_vals:
                continue
            seen_vals.add(sha)
            dt = str(ent.get("date") or "").strip()
            title = str(ent.get("title") or "업데이트").strip()
            lbl = f"[{dt}] {sha} · {title}"[:95] if dt else f"{sha} · {title}"[:95]
            desc = "✏️ 직접 수정본 저장됨" if sha in pv.custom_version_keys else "🤖 자동 생성 공지"
            opts.append(
                discord.SelectOption(
                    label=lbl,
                    value=sha,
                    description=desc[:95],
                    default=(pv.selected_key == sha),
                )
            )
        return opts[:25]

    def sync_options(self) -> None:
        self.options = self._build_options()

    async def callback(self, interaction: discord.Interaction):
        pv = self.parent_view
        picked_key = str(self.values[0] or "__merged__").strip().lower()
        await core.safe_defer(interaction)
        await pv.select_version(picked_key)
        self.sync_options()
        await core.safe_edit_response(interaction, content=pv.build_preview_content(), view=pv)


class UpdateNoticeEditModal(core.SafeModal, title="✏️ 업데이트 공지 내용 수정"):
    _modal_intro = "전송할 업데이트 공지 본문을 작성합니다. 줄바꿈과 디스코드 마크다운을 그대로 사용할 수 있습니다."
    _modal_field_descriptions = {
        "notice_input": "수정 후 제출하면 미리보기 카드가 즉시 갱신됩니다.",
    }
    notice_input = discord.ui.TextInput(
        label="공지 메시지 내용 (디스코드 마크다운 지원)",
        placeholder="## 📢 norosi 업데이트 안내\n- 변경된 내용을 자유롭게 수정해 주세요.",
        style=discord.TextStyle.paragraph,
        required=True,
        max_length=4000,
    )

    def __init__(self, parent_view: "UpdateNoticeEditView"):
        super().__init__()
        self.parent_view = parent_view
        self.notice_input.default = (parent_view.current_text or "")[:4000]

    async def on_submit(self, interaction: discord.Interaction):
        new_text = str(self.notice_input.value or "").strip()
        if not new_text:
            await core.safe_send_response(interaction, "❌ 공지 내용은 비워둘 수 없습니다.", ephemeral=True)
            return
        await core.safe_defer(interaction)
        pv = self.parent_view
        await asyncio.to_thread(_save_version_custom_notice_sync, pv.selected_key, new_text, pv.latest_sha)
        pv.current_text = new_text
        pv.is_custom = True
        if pv.selected_key == "__merged__":
            pv.merged_is_custom = True
        else:
            pv.custom_version_keys.add(pv.selected_key)
        pv.version_select.sync_options()
        await core.safe_edit_response(
            interaction,
            content=pv.build_preview_content(),
            view=pv,
        )
        await interaction.followup.send(
            f"✅ `{pv.get_selected_label()}` 공지 내용이 저장되었습니다! 아래 **`[📢 이 내용으로 바로 발송]`** 버튼을 누르거나 `!업뎃공지`로 발송할 수 있습니다.",
            ephemeral=True,
        )


class UpdateNoticeEditView(core.SafeView):
    """[봇 주인 전용] 버전별 !업뎃공지 선택·편집·미리보기·발송 뷰"""
    _v2_hero_cta = ('btn_edit', 'btn_publish')
    _v2_overflow_menus = (
        {
            'row': 1,
            'groups': (
                ('⚙️ 공지 관리', ('btn_bulk_send', 'btn_reset', 'btn_close')),
            ),
        },
    )
    _v2_overflow_descriptions = {
        'btn_bulk_send': '등록된 모든 공지 채널에 일괄 발송합니다.',
        'btn_reset': '공지 초안을 기본 문구로 되돌립니다.',
        'btn_close': '공지 편집 화면을 닫습니다.',
    }

    def __init__(
        self,
        owner_id: int = 0,
        scope_key: str = "",
        latest_sha: str = "",
        entries: Optional[list[dict]] = None,
        merged_default_text: str = "",
        selected_key: str = "__merged__",
        default_text: str = "",
        current_text: str = "",
        is_custom: bool = False,
        merged_is_custom: bool = False,
        custom_version_keys: Optional[set[str]] = None,
        channel_label: str = "",
    ):
        super().__init__(timeout=300)
        self.owner_id = int(owner_id or 0)
        self.scope_key = scope_key
        resolved_entries = list(entries or [])
        resolved_latest_sha = str(latest_sha or "").strip()[:7].lower()
        if not resolved_entries:
            try:
                resolved_entries, head_sha, _ = _resolve_version_entries_sync()
                if not resolved_latest_sha:
                    resolved_latest_sha = str((resolved_entries[0].get("commit") if resolved_entries else head_sha) or head_sha or "").strip()[:7].lower()
            except Exception:
                pass
        self.latest_sha = resolved_latest_sha
        self.entries = resolved_entries
        if not merged_default_text and self.entries:
            merged_default_text = build_user_update_notice_text(self.entries[:1], count=1)
        self.merged_default_text = merged_default_text or default_text
        self.selected_key = str(selected_key or "__merged__").strip().lower()
        self.default_text = default_text or self.merged_default_text
        if not current_text and self.latest_sha:
            try:
                saved_cur = _get_version_custom_notice_sync(self.selected_key, self.latest_sha)
                if saved_cur:
                    current_text = saved_cur
                    is_custom = True
            except Exception:
                pass
        self.current_text = current_text or self.default_text
        self.is_custom = bool(is_custom)
        self.merged_is_custom = bool(merged_is_custom)
        self.custom_version_keys: set[str] = set(custom_version_keys or set())
        self.channel_label = str(channel_label or "").strip()

        self.version_select = UpdateNoticeVersionSelect(self)
        self.add_item(self.version_select)

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if not await super().interaction_check(interaction):
            return False
        if not await bot.is_bot_owner_user(interaction.user):
            await core.safe_send_response(interaction, "❌ **👑 봇 주인(소유자)** 만 공지 편집기를 사용할 수 있습니다.", ephemeral=True)
            return False
        if not self.scope_key:
            self.scope_key = f"guild:{interaction.guild.id}" if interaction.guild else f"dm:{interaction.channel_id}"
        return True

    def get_selected_label(self) -> str:
        if self.selected_key == "__merged__":
            return "미공지 전체 통합"
        ent = _find_version_entry_by_sha(self.entries, self.selected_key)
        if ent:
            dt = str(ent.get("date") or "").strip()
            return f"{self.selected_key} ({dt})" if dt else self.selected_key
        return self.selected_key

    async def select_version(self, target_key: str) -> None:
        tk = str(target_key or "__merged__").strip().lower()
        self.selected_key = tk
        if tk == "__merged__":
            self.default_text = self.merged_default_text
        else:
            ent = _find_version_entry_by_sha(self.entries, tk)
            self.default_text = build_user_update_notice_text([ent], count=1) if ent else self.merged_default_text
        saved = await asyncio.to_thread(_get_version_custom_notice_sync, tk, self.latest_sha)
        self.is_custom = bool(saved)
        self.current_text = saved or self.default_text

    def build_preview_content(self) -> str:
        badge = "✏️ **직접 수정본 저장됨**" if self.is_custom else "🤖 **자동 생성 기본 문구**"
        ch_part = f" · 발송 채널: `{self.channel_label}`" if self.channel_label else ""
        preview = self.current_text
        if len(preview) > 1600:
            preview = preview[:1590] + "\n… *(2,000자 초과 시 자동 분할 발송됩니다)*"
        return (
            f"🛠️ **업데이트 공지 편집 모드** · 대상: **`{self.get_selected_label()}`** ({badge}){ch_part}\n"
            f"-# 드롭다운에서 버전을 바꿔 개별 수정·발송할 수 있습니다. 발송 시 순수 공지 메시지만 출력됩니다.\n\n"
            f"{preview}"
        )

    @discord.ui.button(label="✏️ 내용 수정", style=discord.ButtonStyle.primary, row=1)
    async def btn_edit(self, interaction: discord.Interaction, button: discord.ui.Button):
        await core.safe_send_modal(interaction, UpdateNoticeEditModal(self))

    @discord.ui.button(label="📢 바로 발송", style=discord.ButtonStyle.success, row=1)
    async def btn_publish(self, interaction: discord.Interaction, button: discord.ui.Button):
        await core.safe_defer(interaction, ephemeral=True)
        ch = interaction.channel
        if not ch:
            await interaction.followup.send("❌ 발송할 채널을 찾을 수 없습니다.", ephemeral=True)
            return
        if not (self.current_text or "").strip():
            await interaction.followup.send("❌ 발송할 공지 본문이 비어 있습니다. `!업뎃공지 수정`으로 다시 열어주세요.", ephemeral=True)
            return
        for chunk in _split_notice_chunks(self.current_text):
            await ch.send(chunk)
        # 미공지 통합 또는 최신 커밋 발송 시에만 기준점 갱신 (과거 버전 재발송 시 기준점 역행 방지)
        if self.selected_key in ("__merged__", self.latest_sha) and self.scope_key:
            try:
                await asyncio.to_thread(_record_last_notice_sha_sync, self.scope_key, self.latest_sha)
            except Exception:
                pass
        if interaction.message:
            try:
                await interaction.message.delete()
            except Exception:
                pass
        await interaction.followup.send(f"✅ `{self.get_selected_label()}` 업데이트 공지를 발송했습니다!", ephemeral=True)

    @discord.ui.button(label="🔄 초기화", style=discord.ButtonStyle.secondary, row=1)
    async def btn_reset(self, interaction: discord.Interaction, button: discord.ui.Button):
        await core.safe_defer(interaction)
        await asyncio.to_thread(_clear_version_custom_notice_sync, self.selected_key)
        self.current_text = self.default_text
        self.is_custom = False
        if self.selected_key == "__merged__":
            self.merged_is_custom = False
        else:
            self.custom_version_keys.discard(self.selected_key)
        self.version_select.sync_options()
        await core.safe_edit_response(interaction, content=self.build_preview_content(), view=self)
        await interaction.followup.send(f"🔄 `{self.get_selected_label()}` 공지를 기본 문구로 초기화했습니다.", ephemeral=True)

    @discord.ui.button(label="🌐 일괄 발송", style=discord.ButtonStyle.primary, row=1)
    async def btn_bulk_send(self, interaction: discord.Interaction, button: discord.ui.Button):
        channels_map = await asyncio.to_thread(_get_all_update_notice_channels_sync)
        if not channels_map:
            await core.safe_send_response(
                interaction,
                "ℹ️ 아직 지정된 서버별 업데이트 공지 채널이 없습니다.\n각 서버에서 `!업뎃공지 채널 #채널명`으로 먼저 지정해 주세요.",
                ephemeral=True,
            )
            return
        if not await self.confirm_destructive_action(
            interaction,
            "bulk_send_update_notice",
            f"⚠️ **지정된 `{len(channels_map)}개` 서버의 공지 채널로 `{self.get_selected_label()}` 공지를 한 번에 발송합니다!**\n"
            "정말 일괄 발송하시려면 **15초 이내에 `[🌐 일괄 발송]` 버튼을 한 번 더** 눌러주세요.",
        ):
            return
        await core.safe_defer(interaction, ephemeral=True)
        sent_ok, sent_fail, fail_details = await _broadcast_update_notice_to_registered_guilds(
            self.current_text,
            self.latest_sha,
            update_checkpoint=(self.selected_key in ("__merged__", self.latest_sha)),
        )
        detail_txt = ("\n" + "\n".join(f"-# • {d}" for d in fail_details[:5])) if fail_details else ""
        await interaction.followup.send(
            f"📢 **지정 서버 일괄 공지 발송 완료!** (성공 `{sent_ok}곳` · 실패 `{sent_fail}곳`){detail_txt}",
            ephemeral=True,
        )

    @discord.ui.button(label="✖️ 닫기", style=discord.ButtonStyle.danger, row=1)
    async def btn_close(self, interaction: discord.Interaction, button: discord.ui.Button):
        await core.safe_defer(interaction, ephemeral=True)
        if interaction.message:
            try:
                await interaction.message.delete()
                return
            except Exception:
                pass
        await core.safe_edit_response(interaction, content="✅ 공지 편집 창을 닫았습니다.", view=None)


def _set_update_notice_channel_sync(guild_id: int, channel_id: Optional[int]) -> None:
    with core._DATA_LOCK:
        d = core.load_data()
        ch_map = core.ensure_dict_path(d, "settings", "update_notice_channels")
        g_key = str(guild_id)
        if channel_id:
            ch_map[g_key] = int(channel_id)
        else:
            ch_map.pop(g_key, None)
        core.save_data(d)


def _get_all_update_notice_channels_sync() -> dict[str, int]:
    d = core.load_data()
    raw = core.safe_get_dict(d, "settings", "update_notice_channels")
    out: dict[str, int] = {}
    for k, v in raw.items():
        try:
            cid = int(v)
            if cid > 0:
                out[str(k)] = cid
        except Exception:
            pass
    return out


async def _broadcast_update_notice_to_registered_guilds(
    notice_text: Optional[str],
    latest_sha: str,
    *,
    entries: Optional[list[dict]] = None,
    update_checkpoint: bool = True,
) -> tuple[int, int, list[str]]:
    channels_map = await asyncio.to_thread(_get_all_update_notice_channels_sync)
    sent_ok = 0
    sent_fail = 0
    fail_details: list[str] = []

    def _read_guild_checkpoints() -> dict[str, str]:
        d = core.load_data()
        return dict(core.safe_get_dict(d, "settings", "last_update_notice_commits"))

    checkpoints = await asyncio.to_thread(_read_guild_checkpoints) if (not notice_text and entries) else {}
    fixed_chunks = _split_notice_chunks(notice_text) if notice_text else None

    for idx, (g_key, ch_id) in enumerate(channels_map.items()):
        if idx > 0:
            await asyncio.sleep(0.35)
        try:
            g_obj = bot.get_guild(int(g_key)) if str(g_key).isdigit() else None
            g_label = g_obj.name if g_obj else f"서버({g_key})"
            if str(g_key).isdigit() and g_obj is None:
                sent_fail += 1
                fail_details.append(f"{g_label}: 봇이 현재 참여 중이 아님")
                continue
            ch = await bot.resolve_channel(ch_id)
            if not ch or not hasattr(ch, "send"):
                sent_fail += 1
                fail_details.append(f"{g_label}: 채널(<#{ch_id}>) 찾을 수 없음")
                continue
            ch_guild = getattr(ch, "guild", None)
            if str(g_key).isdigit() and ch_guild is not None and str(ch_guild.id) != str(g_key):
                sent_fail += 1
                fail_details.append(f"{g_label}: 다른 서버 채널과 불일치")
                continue

            if fixed_chunks is not None:
                chunks = fixed_chunks
            else:
                g_last_sha = str(checkpoints.get(f"guild:{g_key}") or "").strip()
                g_entries = select_unannounced_update_entries(entries or [], last_announced_commit=g_last_sha, explicit_count=None)
                if not g_entries and entries:
                    g_entries = entries[:1]
                g_text = build_user_update_notice_text(g_entries, count=None)
                chunks = _split_notice_chunks(g_text)

            for chunk in chunks:
                await ch.send(chunk)
            if update_checkpoint and latest_sha:
                await asyncio.to_thread(_record_last_notice_sha_sync, f"guild:{g_key}", latest_sha)
            sent_ok += 1
        except Exception as e:
            sent_fail += 1
            fail_details.append(f"서버({g_key}): {type(e).__name__}")
    return sent_ok, sent_fail, fail_details


def build_owner_ops_report_embed(report: dict) -> discord.Embed:
    top_feats = report.get("top_features") or []
    feat_lines = (
        "\n".join(f"`{i}.` `{name}` — **{cnt:,}회**" for i, (name, cnt) in enumerate(top_feats, 1))
        if top_feats
        else "*(아직 집계된 상호작용 기록이 없습니다 — 가동 후 자동 누적됩니다)*"
    )
    top_guilds = report.get("top_guilds") or []
    guild_lines = (
        "\n".join(f"`{i}.` **{nm}** (`{mc:,}명` · 출석 유저 `{ac:,}명`)" for i, (nm, mc, ac) in enumerate(top_guilds, 1))
        if top_guilds
        else "*(서버 정보 없음)*"
    )
    recent_errors = report.get("recent_errors") or []
    if recent_errors:
        err_lines = []
        for idx, rec in enumerate(recent_errors[:5], 1):
            w_str = str(rec.get("where") or "runtime")[:36]
            et_str = str(rec.get("err_type") or "Exception")[:28]
            m_str = str(rec.get("msg") or "")[:65].replace("`", "'")
            cnt_val = int(rec.get("count", 1) or 1)
            at_str = str(rec.get("last_at") or "")
            err_lines.append(f"`{idx}.` **`{w_str}`** (`{et_str}` · `{cnt_val}회` · `{at_str}`)\n-# └ `{m_str}`")
        err_field_val = "\n".join(err_lines)
    else:
        err_field_val = "✅ **최근 기록된 런타임 예외가 없습니다.**"

    maint = report.get("maintenance") or core.get_maintenance_mode()
    if maint.get("enabled"):
        maint_badge = f"🚧 **점검 모드 ON** (`{maint.get('reason')}` · 예상 `{maint.get('eta')}`)"
    else:
        maint_badge = "🟢 **정상 가동 중** (점검 모드 OFF)"

    latest_snap = report.get("latest_snapshot")
    snap_cnt = int(report.get("snapshot_count", 0) or 0)
    if isinstance(latest_snap, dict):
        snap_badge = f"📦 `{snap_cnt}개` 보관 중 (최신: `{latest_snap.get('filename')}` · `{latest_snap.get('size_kb')}KB`)"
    else:
        snap_badge = "📦 아직 생성된 스냅샷이 없습니다."

    embed = discord.Embed(
        title="🛠️ [봇 주인 전용] 통합 운영 콘솔 · 7일 지표 & 오류 모니터",
        description=(
            f"• **운용 상태:** {maint_badge}\n"
            f"• **일별 DB 스냅샷:** {snap_badge}\n"
            f"• **최근 7일 활성 유저:** **`{report['active_users_7d']:,}명`**  ·  "
            f"**7일 오류 건수:** **`{report['errors_7d']:,}건`**  ·  "
            f"**참여 서버:** **`{report['guild_count']:,}곳`**\n"
            f"• **전체 등록 유저:** `{report['total_users']:,}명`  ·  "
            f"**유통 크리스탈:** `💎 {report['total_crystals']:,}`  ·  "
            f"**유통 낚시 골드:** `🪙 {report['total_fish_gold']:,}`\n"
            f"• **3대 가챠 누적 뽑기:** 프로세카 `{report['sekai_pulls']:,}회`({report['sekai_players']}명) · "
            f"원신 `{report['genshin_pulls']:,}회`({report['genshin_players']}명) · "
            f"스타레일 `{report['hsr_pulls']:,}회`({report['hsr_players']}명)"
        ),
        color=0xF59E0B if maint.get("enabled") else 0x38BDF8,
        timestamp=datetime.datetime.now(core.KST),
    )
    embed.add_field(name="🔥 최근 7일 인기 기능 TOP 10 (재시작 영구 보존)", value=feat_lines[:1024], inline=False)
    embed.add_field(name="🏰 활성 서버 TOP 5", value=guild_lines[:1024], inline=False)
    embed.add_field(name="🚨 최근 발생 오류 TOP 5 (발생 위치 · 예외 타입 · 누적 횟수)", value=err_field_val[:1024], inline=False)
    embed.set_footer(text="사용량·오류 카운터는 DB(ops_metrics)에 영구 보존됩니다 • 하단 버튼으로 원클릭 운영 제어가 가능합니다.")
    return embed


class OwnerMaintenanceModal(core.SafeModal, title="🚧 점검 모드 활성화 설정"):
    _modal_intro = "점검 모드를 켜면 봇주 외 모든 이용자의 명령어와 버튼이 점검 안내로 차단됩니다."
    _modal_field_descriptions = {
        "reason_input": "이용자 안내 카드에 표시될 점검 사유를 입력하세요.",
        "eta_input": "예상 완료 시각이나 소요 시간 (비워두면 '추후 공지' 표시)",
    }
    reason_input = discord.ui.TextInput(
        label="점검 사유",
        placeholder="예: 신규 업데이트 적용 및 데이터베이스 점검",
        default="시스템 점검 및 업데이트",
        max_length=120,
        required=True,
    )
    eta_input = discord.ui.TextInput(
        label="예상 완료 시각/소요 시간",
        placeholder="예: 약 10분 후 (22:30 KST)",
        default="잠시 후",
        max_length=60,
        required=True,
    )

    def __init__(self, parent_view: Optional[discord.ui.View] = None):
        super().__init__()
        self.parent_view = parent_view

    async def on_submit(self, interaction: discord.Interaction):
        if not await bot.is_bot_owner_user(interaction.user):
            await core.safe_send_response(interaction, "❌ 봇 주인만 사용할 수 있습니다.", ephemeral=True)
            return
        await core.safe_defer(interaction)
        reason_val = str(self.reason_input.value or "시스템 점검 및 업데이트").strip()
        eta_val = str(self.eta_input.value or "잠시 후").strip()
        await asyncio.to_thread(core.set_maintenance_mode, True, reason_val, eta_val)
        try:
            if isinstance(self.parent_view, OwnerPrefixHelpView):
                self.parent_view._sync_tab_styles()
                emb = await asyncio.to_thread(build_owner_prefix_help_embed, self.parent_view.category)
                edited = await core.safe_edit_response(interaction, embed=emb, view=self.parent_view, raise_on_error=True)
                if edited is not None:
                    return
            else:
                data = await asyncio.to_thread(core.load_data)
                report = core.build_owner_ops_report(data, bot_guilds=list(bot.guilds))
                view = self.parent_view if isinstance(self.parent_view, OwnerOpsConsoleView) else OwnerOpsConsoleView()
                view._sync_button_styles(report)
                edited = await core.safe_edit_response(
                    interaction,
                    embed=build_owner_ops_report_embed(report),
                    view=view,
                    raise_on_error=True,
                )
                if edited is not None:
                    return
        except Exception:
            pass
        await core.safe_send_response(
            interaction,
            f"🚧 **점검 모드가 활성화되었습니다!** (사유: `{reason_val}` · 예상 완료: `{eta_val}`)",
            ephemeral=True,
        )


class OwnerCurrencyAdjustModal(core.SafeModal, title="💎 유저 재화 지급 · 차감 (봇주인 전용)"):
    _modal_intro = '대상 유저를 선택하거나 ID를 입력해 크리스탈·골드를 지급하거나 차감합니다.'
    _modal_field_descriptions = {
        'user_select': '재화를 조정할 유저를 목록에서 선택합니다. (선택)',
        'user_id_input': '직접 입력할 경우 유저의 숫자 ID를 입력하세요.',
        'crystals_input': '지급(+) 또는 차감(-)할 크리스탈 수량을 입력하세요.',
        'gold_input': '지급(+) 또는 차감(-)할 골드 수량을 입력하세요.',
    }
    def __init__(self):
        super().__init__()
        self.user_select = discord.ui.UserSelect(
            required=False,
            max_values=1,
            placeholder="목록에서 유저 선택 (또는 아래 ID 직접 입력)",
        )
        self.user_id_input = discord.ui.TextInput(
            placeholder="예: 123456789012345678",
            max_length=25,
            required=False,
        )
        self.crystals_input = discord.ui.TextInput(
            placeholder="예: +5000 또는 -1000 (변경 없으면 0)",
            default="0",
            max_length=20,
            required=True,
        )
        self.gold_input = discord.ui.TextInput(
            placeholder="예: +50000 또는 -10000 (변경 없으면 0)",
            default="0",
            max_length=20,
            required=True,
        )
        self.add_item(discord.ui.Label(text="대상 유저 선택 (선택)", component=self.user_select))
        self.add_item(discord.ui.Label(text="대상 유저 ID 직접 입력 (선택)", component=self.user_id_input))
        self.add_item(discord.ui.Label(text="💎 크리스탈 증감량 (양수=지급, 음수=차감)", component=self.crystals_input))
        self.add_item(discord.ui.Label(text="🪙 낚시 골드 증감량 (양수=지급, 음수=차감)", component=self.gold_input))

    async def on_submit(self, interaction: discord.Interaction):
        if not await bot.is_bot_owner_user(interaction.user):
            await core.safe_send_response(interaction, "❌ 봇 주인만 사용할 수 있습니다.", ephemeral=True)
            return
        sel_users = list(self.user_select.values or [])
        raw_uid = str(sel_users[0].id) if sel_users else re.sub(r"[^0-9]", "", str(self.user_id_input.value or ""))
        if not raw_uid.isdigit():
            await core.safe_send_response(interaction, "❌ 대상 유저를 선택하거나 올바른 숫자 형식의 유저 ID를 입력해 주세요.", ephemeral=True)
            return
        try:
            c_delta = int(str(self.crystals_input.value or "0").replace(",", "").replace("+", "").strip() or "0")
            g_delta = int(str(self.gold_input.value or "0").replace(",", "").replace("+", "").strip() or "0")
        except ValueError:
            await core.safe_send_response(interaction, "❌ 크리스탈 및 골드 증감량은 정수로 입력해 주세요.", ephemeral=True)
            return
        if c_delta == 0 and g_delta == 0:
            await core.safe_send_response(interaction, "ℹ️ 증감량이 모두 0입니다. 변경할 수치를 입력해 주세요.", ephemeral=True)
            return

        target_uid = int(raw_uid)
        target_u = bot.get_user(target_uid)
        target_name = getattr(target_u, "display_name", "") if target_u else ""
        gid = interaction.guild_id or 0
        res = await asyncio.to_thread(
            core.adjust_user_currency_by_owner,
            target_uid,
            c_delta,
            g_delta,
            gid,
            target_name,
        )
        if not res.get("ok"):
            await core.safe_send_response(interaction, f"❌ 재화 조정 실패: `{res.get('error')}`", ephemeral=True)
            return

        c_sign = f"+{c_delta:,}" if c_delta >= 0 else f"{c_delta:,}"
        g_sign = f"+{g_delta:,}" if g_delta >= 0 else f"{g_delta:,}"
        emb = discord.Embed(
            title="✅ 유저 재화 지급·차감 완료",
            description=(
                f"• **대상 유저:** <@{target_uid}> (`{res['user_name']}` · ID: `{target_uid}`)\n"
                f"• **💎 크리스탈:** `{res['old_crystals']:,}` ➔ **`{res['new_crystals']:,}`** (`{c_sign}`)\n"
                f"• **🪙 낚시 골드:** `{res['old_gold']:,}` ➔ **`{res['new_gold']:,}`** (`{g_sign}`)"
            ),
            color=discord.Color.green(),
            timestamp=datetime.datetime.now(core.KST),
        )
        await core.safe_send_response(interaction, embed=emb, ephemeral=True)


class OwnerGuildManageModal(core.SafeModal, title="🏰 서버/유저 차단 및 서버 퇴장 관리"):
    _modal_intro = '서버 또는 유저의 블랙리스트 차단·해제 및 봇 강제 퇴장을 처리합니다.'
    _modal_field_descriptions = {
        'action_select': '실행할 관리 작업 유형을 선택하세요.',
        'target_id_input': '대상 서버 또는 유저의 숫자 ID를 입력하세요.',
        'reason_input': '기록할 사유를 간단히 입력하세요. (선택)',
    }
    def __init__(self):
        super().__init__()
        self.action_select = discord.ui.Select(
            required=True,
            options=[
                discord.SelectOption(label="🚫 서버 차단 및 퇴장", value="차단서버", default=True),
                discord.SelectOption(label="✅ 서버 차단 해제", value="해제서버"),
                discord.SelectOption(label="👋 서버 퇴장 (차단 없이)", value="서버퇴장"),
                discord.SelectOption(label="🚫 유저 블랙리스트 차단", value="차단유저"),
                discord.SelectOption(label="✅ 유저 블랙리스트 해제", value="해제유저"),
            ],
        )
        self.target_id_input = discord.ui.TextInput(
            placeholder="예: 123456789012345678",
            max_length=25,
            required=True,
        )
        self.reason_input = discord.ui.TextInput(
            placeholder="예: 비정상 매크로 악용 / 운영 정책 위반",
            default="운영 정책 위반",
            max_length=100,
            required=False,
        )
        self.add_item(discord.ui.Label(text="작업 종류 선택", component=self.action_select))
        self.add_item(discord.ui.Label(text="대상 서버 ID 또는 유저 ID", component=self.target_id_input))
        self.add_item(discord.ui.Label(text="사유 (선택)", component=self.reason_input))

    async def on_submit(self, interaction: discord.Interaction):
        if not await bot.is_bot_owner_user(interaction.user):
            await core.safe_send_response(interaction, "❌ 봇 주인만 사용할 수 있습니다.", ephemeral=True)
            return
        act = str(self.action_select.values[0] if self.action_select.values else "차단서버").strip()
        raw_id = re.sub(r"[^0-9]", "", str(self.target_id_input.value or ""))
        reason = str(self.reason_input.value or "운영 정책 위반").strip()
        if not raw_id.isdigit():
            await core.safe_send_response(interaction, "❌ 올바른 숫자 ID를 입력해 주세요.", ephemeral=True)
            return
        tid = int(raw_id)

        if act in ("차단서버", "서버차단"):
            await asyncio.to_thread(core.set_guild_blacklist, tid, True, reason)
            g_obj = bot.get_guild(tid)
            if g_obj:
                try:
                    await g_obj.leave()
                except Exception:
                    pass
            await core.safe_send_response(interaction, f"🚫 서버 **`{tid}`** 를 블랙리스트에 등록하고 퇴장 처리했습니다. (사유: `{reason}`)", ephemeral=True)
        elif act in ("해제서버", "서버해제", "차단해제서버"):
            await asyncio.to_thread(core.set_guild_blacklist, tid, False)
            await core.safe_send_response(interaction, f"✅ 서버 **`{tid}`** 의 블랙리스트 차단을 해제했습니다.", ephemeral=True)
        elif act in ("서버퇴장", "퇴장"):
            g_obj = bot.get_guild(tid)
            if not g_obj:
                await core.safe_send_response(interaction, f"❌ 현재 봇이 참여 중인 서버 중 **`{tid}`** 를 찾을 수 없습니다.", ephemeral=True)
                return
            g_nm = g_obj.name
            await g_obj.leave()
            await core.safe_send_response(interaction, f"👋 서버 **{g_nm}** (`{tid}`) 에서 정상 퇴장했습니다.", ephemeral=True)
        elif act in ("차단유저", "유저차단"):
            await asyncio.to_thread(core.set_user_blacklist, tid, True, reason)
            await core.safe_send_response(interaction, f"🚫 유저 **`{tid}`** 계정을 블랙리스트에 등록했습니다. (사유: `{reason}`)", ephemeral=True)
        elif act in ("해제유저", "유저해제", "차단해제유저"):
            await asyncio.to_thread(core.set_user_blacklist, tid, False)
            await core.safe_send_response(interaction, f"✅ 유저 **`{tid}`** 계정의 블랙리스트 차단을 해제했습니다.", ephemeral=True)
        else:
            await core.safe_send_response(
                interaction,
                "❌ 작업 종류는 `차단서버`, `해제서버`, `서버퇴장`, `차단유저`, `해제유저` 중 하나를 선택해 주세요.",
                ephemeral=True,
            )


class OwnerSnapshotRestoreSelect(discord.ui.Select):
    def __init__(self, snapshots: list[dict]):
        options = []
        for s in snapshots[:25]:
            fn = str(s.get("filename") or "")
            if not fn:
                continue
            options.append(
                discord.SelectOption(
                    label=fn[:100],
                    value=fn[:100],
                    description=f"크기: {s.get('size_kb', 0)}KB · 생성: {s.get('mtime_kst', '')}"[:100],
                    emoji="📦",
                )
            )
        if not options:
            options.append(discord.SelectOption(label="보관된 스냅샷 없음", value="__none__", emoji="ℹ️"))
        super().__init__(
            placeholder="♻️ 복원하거나 다운로드할 DB 스냅샷(.json.gz)을 선택하세요...",
            min_values=1,
            max_values=1,
            options=options,
            row=0,
        )

    async def callback(self, interaction: discord.Interaction):
        if not await bot.is_bot_owner_user(interaction.user):
            await core.safe_send_response(interaction, "❌ 봇 주인만 사용할 수 있습니다.", ephemeral=True)
            return
        val = self.values[0] if self.values else "__none__"
        if val == "__none__":
            await core.safe_send_response(interaction, "ℹ️ 선택할 수 있는 스냅샷이 없습니다.", ephemeral=True)
            return
        if isinstance(self.view, OwnerSnapshotManageView):
            self.view.selected_filename = val
        await core.safe_send_response(
            interaction,
            f"📦 선택된 스냅샷: **`{val}`**\n-# 하단 `[📥 선택 스냅샷 다운로드]` 또는 `[♻️ 선택 스냅샷으로 DB 복원]` 버튼을 눌러 주세요.",
            ephemeral=True,
        )


class OwnerSnapshotManageView(core.SafeView):
    _v2_hero_cta = ("btn_download_selected",)
    def __init__(self, snapshots: Optional[list[dict]] = None):
        super().__init__(timeout=600)
        snaps = snapshots if snapshots is not None else core.list_db_snapshots()
        self.selected_filename: str = str(snaps[0]["filename"]) if snaps else ""
        self.add_item(OwnerSnapshotRestoreSelect(snaps))

    @discord.ui.button(label="📥 선택 스냅샷 다운로드", style=discord.ButtonStyle.primary, row=1)
    async def btn_download_selected(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not await bot.is_bot_owner_user(interaction.user):
            await core.safe_send_response(interaction, "❌ 봇 주인만 사용할 수 있습니다.", ephemeral=True)
            return
        snaps = await asyncio.to_thread(core.list_db_snapshots)
        target = next((s for s in snaps if s["filename"] == self.selected_filename), snaps[0] if snaps else None)
        if not target or not os.path.isfile(target["path"]):
            await core.safe_send_response(interaction, "❌ 다운로드할 스냅샷 파일을 찾을 수 없습니다.", ephemeral=True)
            return
        await core.safe_send_response(
            interaction,
            f"📥 **`{target['filename']}`** (`{target['size_kb']}KB`) 스냅샷 파일입니다.",
            file=discord.File(target["path"], filename=target["filename"]),
            ephemeral=True,
        )

    @discord.ui.button(label="♻️ 선택 스냅샷으로 DB 복원", style=discord.ButtonStyle.danger, row=1)
    async def btn_restore_selected(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not await bot.is_bot_owner_user(interaction.user):
            await core.safe_send_response(interaction, "❌ 봇 주인만 사용할 수 있습니다.", ephemeral=True)
            return
        if not self.selected_filename:
            await core.safe_send_response(interaction, "❌ 먼저 드롭다운에서 복원할 스냅샷을 선택해 주세요.", ephemeral=True)
            return
        if not await self.confirm_destructive_action(
            interaction,
            f"restore_snap:{self.selected_filename}",
            (
                f"현재 DB를 **`{self.selected_filename}`** 스냅샷 시점으로 덮어씁니다.\n"
                "복원 직전 현재 상태는 `pre_restore` 스냅샷으로 자동 백업됩니다."
            ),
        ):
            return
        await core.safe_defer(interaction, ephemeral=True)
        res = await asyncio.to_thread(core.restore_db_from_snapshot, self.selected_filename)
        if not res.get("ok"):
            await interaction.followup.send(f"❌ **스냅샷 복원 실패:** `{res.get('error')}`", ephemeral=True)
            return
        await interaction.followup.send(
            f"✅ **`{res['filename']}`** 스냅샷으로부터 데이터베이스를 성공적으로 복원했습니다!\n"
            f"• **복원된 유저 프로필:** `{res['user_count']:,}명`  ·  **최상위 키:** `{res['top_keys']}개`\n"
            "-# 복원 직전 데이터는 `backups/` 폴더에 `pre_restore` 태그로 안전하게 자동 백업되었습니다.",
            ephemeral=True,
        )


class OwnerGuildManageLaunchView(core.SafeView):
    """참여 서버/블랙리스트 현황 창에서 차단·퇴장 입력 모달을 여는 봇주 전용 뷰"""

    def __init__(self):
        super().__init__(timeout=300)

    @discord.ui.button(label="🛡️ 서버/유저 차단·퇴장 입력", style=discord.ButtonStyle.danger, row=0)
    async def open_guild_modal(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not await bot.is_bot_owner_user(interaction.user):
            await core.safe_send_response(interaction, "❌ 봇 주인만 사용할 수 있습니다.", ephemeral=True)
            return
        await core.safe_send_modal(interaction, OwnerGuildManageModal())


class OwnerOpsConsoleView(core.SafeView):
    """[봇 주인 전용] 통합 운영 콘솔 뷰 (!운영리포트 / /설정 -> 고급 4p)"""
    _v2_hero_cta = ('btn_refresh_ops', 'btn_toggle_maintenance')
    _v2_overflow_menus = (
        {
            'row': 0,
            'groups': (
                ('🛠️ 데이터·운영', ('btn_snapshot_create', 'btn_snapshot_restore_hub', 'btn_adjust_currency', 'btn_guild_manage', 'btn_open_prefix_help')),
                ('⚠️ 초기화', ('btn_clear_errors',)),
            ),
        },
    )
    _v2_overflow_descriptions = {
        'btn_snapshot_create': '현재 데이터 스냅샷 백업을 즉시 생성합니다.',
        'btn_snapshot_restore_hub': '저장된 백업 스냅샷 복원 화면을 엽니다.',
        'btn_adjust_currency': '특정 유저의 재화를 지급하거나 조정합니다.',
        'btn_guild_manage': '참여 서버 설정 및 관리 창을 엽니다.',
        'btn_open_prefix_help': '봇 주인 전용 접두사 도움말을 엽니다.',
        'btn_clear_errors': '누적된 오류 로그 기록을 초기화합니다.',
    }

    def __init__(self, report: Optional[dict] = None):
        super().__init__(timeout=None)
        if report is not None:
            self._sync_button_styles(report)

    def _sync_button_styles(self, report: dict) -> None:
        maint = report.get("maintenance") or core.get_maintenance_mode()
        is_on = bool(maint.get("enabled"))
        for child in self.children:
            if isinstance(child, discord.ui.Button) and getattr(child, "custom_id", "").endswith(":btn_toggle_maintenance"):
                child.label = "🟢 점검 해제" if is_on else "🚧 점검 켜기"
                child.style = discord.ButtonStyle.success if is_on else discord.ButtonStyle.danger

    async def _check_owner(self, interaction: discord.Interaction) -> bool:
        if not await bot.is_bot_owner_user(interaction.user):
            await core.safe_send_response(
                interaction,
                "❌ 이 콘솔은 **👑 봇 주인(소유자)** 만 조작할 수 있습니다.",
                ephemeral=True,
            )
            return False
        return True

    @discord.ui.button(label="🔄 새로고침", style=discord.ButtonStyle.secondary, row=0)
    async def btn_refresh_ops(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not await self._check_owner(interaction):
            return
        await core.safe_defer(interaction)
        data = await asyncio.to_thread(core.load_data)
        report = core.build_owner_ops_report(data, bot_guilds=list(bot.guilds))
        self._sync_button_styles(report)
        await core.safe_edit_response(interaction, embed=build_owner_ops_report_embed(report), view=self)

    @discord.ui.button(label="🚧 점검 켜기", style=discord.ButtonStyle.danger, row=0)
    async def btn_toggle_maintenance(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not await self._check_owner(interaction):
            return
        maint = core.get_maintenance_mode()
        if maint.get("enabled"):
            await core.safe_defer(interaction)
            await asyncio.to_thread(core.set_maintenance_mode, False)
            data = await asyncio.to_thread(core.load_data)
            report = core.build_owner_ops_report(data, bot_guilds=list(bot.guilds))
            self._sync_button_styles(report)
            await core.safe_edit_response(interaction, embed=build_owner_ops_report_embed(report), view=self)
        else:
            await core.safe_send_modal(interaction, OwnerMaintenanceModal(parent_view=self))

    @discord.ui.button(label="📦 스냅샷 백업", style=discord.ButtonStyle.success, row=0)
    async def btn_snapshot_create(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not await self._check_owner(interaction):
            return
        await core.safe_defer(interaction, ephemeral=True)
        res = await asyncio.to_thread(core.create_daily_db_snapshot, "manual")
        if not res.get("ok"):
            await interaction.followup.send(f"❌ 스냅샷 생성 실패: `{res.get('error')}`", ephemeral=True)
            return
        file_obj = discord.File(res["path"], filename=res["filename"]) if os.path.isfile(res["path"]) else None
        send_kw: dict[str, Any] = {"ephemeral": True}
        if file_obj is not None:
            send_kw["file"] = file_obj
        await interaction.followup.send(
            f"📦 **일별 압축 DB 스냅샷 생성 완료!**\n"
            f"• **파일명:** `{res['filename']}` (`{res['size_kb']}KB` · 현재 총 `{res['total_snapshots']}개` 보관 중)",
            **send_kw,
        )

    @discord.ui.button(label="♻️ 스냅샷 복원", style=discord.ButtonStyle.primary, row=0)
    async def btn_snapshot_restore_hub(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not await self._check_owner(interaction):
            return
        snaps = await asyncio.to_thread(core.list_db_snapshots)
        if not snaps:
            snap_res = await asyncio.to_thread(core.create_daily_db_snapshot, "auto")
            if snap_res.get("ok"):
                snaps = await asyncio.to_thread(core.list_db_snapshots)
        lines = [
            f"`{idx}.` **`{s['filename']}`** — `{s['size_kb']}KB` (`{s['mtime_kst']}`)"
            for idx, s in enumerate(snaps[:10], 1)
        ] or ["*(보관된 스냅샷이 없습니다)*"]
        emb = discord.Embed(
            title="📦 일별 압축 DB 스냅샷 보관함 (최대 10일 자동 보관)",
            description="\n".join(lines),
            color=0x10B981,
            timestamp=datetime.datetime.now(core.KST),
        )
        emb.set_footer(text="드롭다운에서 스냅샷을 선택한 뒤 다운로드하거나 원클릭으로 DB를 복원할 수 있습니다.")
        await core.safe_send_response(interaction, embed=emb, view=OwnerSnapshotManageView(snaps), ephemeral=True)

    @discord.ui.button(label="💎 재화 지급·차감", style=discord.ButtonStyle.primary, row=1)
    async def btn_adjust_currency(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not await self._check_owner(interaction):
            return
        await core.safe_send_modal(interaction, OwnerCurrencyAdjustModal())

    @discord.ui.button(label="🏰 서버·차단 관리", style=discord.ButtonStyle.secondary, row=1)
    async def btn_guild_manage(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not await self._check_owner(interaction):
            return
        data = await asyncio.to_thread(core.load_data)
        bl = core.as_dict(data.get("blacklist"))
        bl_users = core.as_dict(bl.get("users"))
        bl_guilds = core.as_dict(bl.get("guilds"))
        guilds_sorted = sorted(list(bot.guilds), key=lambda g: int(getattr(g, "member_count", 0) or 0), reverse=True)
        g_lines = [
            f"`{i}.` **{g.name}** (`{getattr(g, 'member_count', 0):,}명`) — ID: `{g.id}`"
            for i, g in enumerate(guilds_sorted[:15], 1)
        ] or ["*(참여 중인 서버 없음)*"]

        emb = discord.Embed(
            title=f"🏰 참여 서버 목록 ({len(guilds_sorted)}곳) 및 블랙리스트 현황",
            description=(
                f"• **블랙리스트 차단 유저:** `{len(bl_users)}명`  ·  **차단 서버:** `{len(bl_guilds)}곳`\n\n"
                + "\n".join(g_lines)
            ),
            color=0x6366F1,
            timestamp=datetime.datetime.now(core.KST),
        )
        emb.set_footer(text="서버/유저 차단 또는 강제 서버 퇴장은 하단 [🛡️ 서버/유저 차단·퇴장 입력] 버튼을 눌러 실행하세요.")
        await core.safe_send_response(interaction, embed=emb, view=OwnerGuildManageLaunchView(), ephemeral=True)

    @discord.ui.button(label="🧹 오류 초기화", style=discord.ButtonStyle.secondary, row=1)
    async def btn_clear_errors(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not await self._check_owner(interaction):
            return
        await core.safe_defer(interaction)
        await asyncio.to_thread(core.clear_recent_runtime_errors)
        data = await asyncio.to_thread(core.load_data)
        report = core.build_owner_ops_report(data, bot_guilds=list(bot.guilds))
        self._sync_button_styles(report)
        await core.safe_edit_response(interaction, embed=build_owner_ops_report_embed(report), view=self)

    @discord.ui.button(label="📖 !명령어", style=discord.ButtonStyle.secondary, row=1)
    async def btn_open_prefix_help(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not await self._check_owner(interaction):
            return
        v = OwnerPrefixHelpView(category="overview")
        emb = await asyncio.to_thread(build_owner_prefix_help_embed, "overview")
        await core.safe_send_response(interaction, embed=emb, view=v, ephemeral=True)



_OWNER_PREFIX_HELP_CATEGORIES: tuple[tuple[str, str, str], ...] = (
    ("overview", "📋 전체 요약", "👑 [봇 주인 전용] `!` 프리픽스 명령어 통합 매뉴얼 (전체 요약)"),
    ("ops", "🛠️ 운영·점검·백업", "🛠️ [1/4] 운영 콘솔 · 점검 모드 · DB 스냅샷 · 시스템 진단"),
    ("deploy", "🚀 버전·업데이트·Sync", "🚀 [2/4] 버전 확인 · 무중단 업데이트 · 슬래시 동기화"),
    ("notice", "📢 업뎃공지 가이드", "📢 [3/4] 업데이트 공지 작성 · 미리보기 편집 · 버전별 발송"),
    ("member", "💖 후원자·차단 관리", "💖 [4/4] 후원자 칭호·배지 관리 및 악성 유저·서버 블랙리스트"),
)


def resolve_owner_prefix_help_category(query: str = "") -> str:
    """`!도움말 [검색어]` 입력 시 가장 알맞은 카테고리 탭으로 자동 라우팅합니다."""
    q = (query or "").strip().lower().lstrip("!")
    if not q:
        return "overview"
    if any(k in q for k in ("운영", "리포트", "통계", "콘솔", "점검", "백업", "스냅샷", "복원", "봇상태", "상태", "ops")):
        return "ops"
    if any(k in q for k in ("버전", "현재버전", "업데이트", "무로시", "업뎃", "sync", "싱크", "동기화", "리로드", "deploy")):
        if "공지" in q:
            return "notice"
        return "deploy"
    if any(k in q for k in ("공지", "업뎃공지", "업데이트공지", "notice")):
        return "notice"
    if any(k in q for k in ("후원", "칭호", "배지", "차단", "블랙", "유저", "서버", "member")):
        return "member"
    return "overview"


def build_owner_prefix_help_embed(category: str = "overview", query: str = "") -> discord.Embed:
    """봇 주인 전용 `!` 프리픽스 명령어 상세 사용 방식·옵션·예시·실시간 운영 현황 임베드를 생성합니다."""
    cat_key = category if any(c[0] == category for c in _OWNER_PREFIX_HELP_CATEGORIES) else "overview"
    title_map = {c[0]: c[2] for c in _OWNER_PREFIX_HELP_CATEGORIES}

    data = core.get_cached_data_ro()
    raw_guilds = getattr(bot, "guilds", None)
    guilds_list = list(raw_guilds) if isinstance(raw_guilds, (list, tuple, set)) else []
    report = core.build_owner_ops_report(data, bot_guilds=guilds_list)
    maint = report.get("maintenance") or core.get_maintenance_mode(data)
    if maint.get("enabled"):
        maint_badge = f"🚧 **점검 모드 ON** (`{maint.get('reason', '시스템 점검')}` · 완료예정: `{maint.get('eta', '잠시 후')}`)"
    else:
        maint_badge = "🟢 **정상 운영 중** (전체 이용자 명령어 허용)"

    header_block = (
        f"• **현재 상태:** {maint_badge}\n"
        f"• **운영 현황:** 🏰 서버 `{len(guilds_list)}곳` · 👥 등록 유저 `{report.get('total_users', 0):,}명` · "
        f"📦 스냅샷 `{report.get('snapshot_count', 0)}개` · 📊 7일 호출 `{report.get('total_calls_7d', 0):,}회` (오류 `{report.get('errors_7d', 0)}건`)\n"
        "-# 💡 모든 `!` 명령어는 **봇 주인만** 실행할 수 있으며, 점검 모드가 켜져 있어도 봇 주인은 모든 `/` 및 `!` 명령어를 자유롭게 테스트할 수 있습니다."
    )

    emb = discord.Embed(
        title=title_map.get(cat_key, "👑 [봇 주인 전용] `!` 프리픽스 명령어 통합 매뉴얼"),
        description=header_block,
        color=0xF59E0B if maint.get("enabled") else 0x5865F2,
        timestamp=datetime.datetime.now(core.KST),
    )

    if cat_key == "overview":
        emb.add_field(
            name="🛠️ 1. 운영 · 점검 · 백업 · 상태 진단 (4종)",
            value=(
                "• **`!운영리포트`** *(별칭: `!운영`, `!운영콘솔`, `!사용량`)* ➔ 7일 통계·오류 조회 및 **통합 운영 콘솔(버튼형)** 오픈\n"
                "• **`!점검 [켜기|끄기] [예상시간] [사유]`** *(별칭: `!점검모드`)* ➔ 일반 유저 명령 차단 & **봇주 단독 테스트 모드** 전환\n"
                "• **`!백업 [생성|목록|복원 <파일명>]`** *(별칭: `!스냅샷`)* ➔ 압축 DB(`.json.gz`) 즉시 백업·다운로드·시점 복원\n"
                "• **`!봇상태 [상세|요약]`** ➔ 호스트 VM CPU·RAM·디스크·업타임·최근 터미널 로그 진단"
            ),
            inline=False,
        )
        emb.add_field(
            name="🚀 2. 버전 · 무중단 업데이트 · 슬래시 동기화 (4종)",
            value=(
                "• **`!현재버전`** ➔ 현재 실행 중인 Git 커밋과 GitHub 최신 원격 커밋 비교\n"
                "• **`!버전 [커밋해시]`** ➔ 각 버전별 상세 변경점·패치노트 탐색기 오픈\n"
                "• **`!무로시 [재시작]`** ➔ 자동 백업 후 GitHub 최신 커밋 Pull & 18개 코그 무중단 핫리로드\n"
                "• **`!sync [길드|정리|리로드]`** ➔ 슬래시(`/`) 명령어 글로벌 단일화 또는 현재 서버 즉시 등록"
            ),
            inline=False,
        )
        emb.add_field(
            name="📢 3. 업데이트 공지 & 💖 4. 후원자 · 블랙리스트 (8종)",
            value=(
                "• **`!업뎃공지 [개수|커밋해시|수정|초기화]`** *(별칭: `!업데이트공지`)* ➔ 패치노트 자동 생성·편집·채널 발송\n"
                "• **`!후원자-관리 [@유저] [부여|칭호|배지|회수]`** *(별칭: `!후원자관리`)* ➔ 후원자 등급·칭호·배지 통합 대시보드\n"
                "• **`!후원자등록 <유저ID>`** / **`!후원자해제 <유저ID>`** ➔ 기본 후원자 칭호·로즈골드 배지 즉시 부여/회수\n"
                "• **`!차단유저 <유저ID> [사유]`** / **`!차단해제유저 <유저ID>`** ➔ 악성 유저 글로벌 블랙리스트 등록/해제\n"
                "• **`!차단서버 <서버ID> [사유]`** / **`!차단해제서버 <서버ID>`** ➔ 악성 서버 즉시 강제 퇴장 및 영구 차단/해제"
            ),
            inline=False,
        )
        emb.add_field(
            name="🧭 추천 점검 · 업데이트 표준 워크플로우",
            value=(
                "`1단계` **`!점검 켜기 10분후 신규 기능 업데이트`** ➔ 일반 유저 명령/버튼 안전 차단\n"
                "`2단계` **`!무로시`** ➔ 사전 DB 자동 스냅샷(`pre_update`) + 최신 GitHub 코드 무중단 반영\n"
                "`3단계` **봇 주인 계정으로 `/설정` 주요 기능 정상 작동 테스트**\n"
                "`4단계` **`!점검 끄기`** ➔ 점검 해제 후 **`!업뎃공지 수정`** 으로 패치노트 검수 및 공지 발송"
            ),
            inline=False,
        )
    elif cat_key == "ops":
        emb.add_field(
            name="📊 `!운영리포트` (별칭: `!운영`, `!운영콘솔`, `!사용량`, `!운영통계`)",
            value=(
                "• **사용법:** `!운영리포트`\n"
                "• **세부 기능:**\n"
                "  - 최근 7일 일별 명령어 호출 추이, 인기 기능 TOP 10, 최근 런타임 오류 발생 위치·시각 조회\n"
                "  - **[🚧 점검 모드 ON/OFF]** 버튼으로 사유·예상 시간 입력 후 즉시 점검 전환\n"
                "  - **[📦 DB 스냅샷 생성·다운로드]** 및 **[♻️ 스냅샷 목록 · 복원]** 원클릭 실행\n"
                "  - **[💎 유저 재화 지급·차감]** 모달로 특정 유저에게 크리스탈(💎) 또는 낚시 골드(🪙) 지급/회수\n"
                "  - **[🏰 참여 서버 & 차단 관리]** 및 **[🧹 오류 기록 초기화]**"
            ),
            inline=False,
        )
        emb.add_field(
            name="🚧 `!점검` (별칭: `!점검모드`)",
            value=(
                "• **사용법:**\n"
                "  - `!점검` : 현재 점검 모드 상태를 즉시 반전(ON ↔ OFF) 토글\n"
                "  - `!점검 켜기 [예상완료시간] [점검사유]` : 지정한 예상 시간과 사유로 점검 모드 활성화\n"
                "  - `!점검 끄기` (또는 `!점검 해제`, `!점검 off`) : 점검 모드 즉시 종료\n"
                "• **입력 예시:**\n"
                "  - `!점검 켜기 15분후 데이터베이스 최적화 및 신규 기능 테스트`\n"
                "  - `!점검 끄기`\n"
                "• **특징:** 점검 중 일반 이용자는 모든 슬래시(`/`), 프리픽스(`!`), 버튼·드롭다운·모달이 차단되지만 **봇 주인은 모든 명령어와 버튼을 평소처럼 테스트**할 수 있습니다."
            ),
            inline=False,
        )
        emb.add_field(
            name="📦 `!백업` (별칭: `!스냅샷`) & 🖥️ `!봇상태`",
            value=(
                "• **`!백업` 사용법:**\n"
                "  - `!백업` (또는 `!백업 생성`) : 즉시 압축 스냅샷(`ddays_YYYY-MM-DD_manual.json.gz`) 생성 및 파일 첨부\n"
                "  - `!백업 목록` : 최근 10일 자동/수동 보관된 스냅샷 리스트 및 복원 드롭다운 패널 표시\n"
                "  - `!백업 복원 <파일명>` : 복원 직전 현재 상태를 `pre_restore`로 자동 백업한 뒤 지정 스냅샷으로 즉시 복원\n"
                "• **`!봇상태` 사용법:**\n"
                "  - `!봇상태` (상세 모드) / `!봇상태 요약` (간략 모드) : CPU·메모리·디스크·서버 목록·터미널 로그 조회"
            ),
            inline=False,
        )
    elif cat_key == "deploy":
        emb.add_field(
            name="🔍 `!현재버전` & 📜 `!버전`",
            value=(
                "• **`!현재버전` 사용법:** `!현재버전`\n"
                "  - 현재 봇 프로세스에 적용된 로컬 Git 커밋과 GitHub `origin` 최신 커밋을 비교하여 미반영 커밋 개수와 목록을 보여줍니다.\n"
                "• **`!버전` 사용법:** `!버전` 또는 `!버전 <커밋해시7자리>`\n"
                "  - **입력 예시:** `!버전` · `!버전 7a8b9c0`\n"
                "  - 버전별 패치 내역(이용자 안내 노츠 + 기술 변경점)을 이전/다음 버튼으로 넘겨볼 수 있습니다."
            ),
            inline=False,
        )
        emb.add_field(
            name="🚀 `!무로시` (GitHub 원격 커밋 반영 & 핫리로드)",
            value=(
                "• **사용법:**\n"
                "  - `!무로시` : `git pull` 후 코어 모듈 14종 + 코그 18종을 봇 종료 없이 **무중단 핫리로드**합니다. (`bot.py` 본체 변경 감지 시에만 자동 재기동)\n"
                "  - `!무로시 재시작` (또는 `!무로시 restart`) : 코드 반영 후 봇 프로세스를 무조건 클린 재기동(`os.execv`)합니다.\n"
                "• **안전 장치:** 업데이트 직전 `pre_update` DB 압축 스냅샷을 자동 생성하며, 리로드 중 수 초간 핫리로드 가드가 작동해 데이터 충돌을 방지합니다."
            ),
            inline=False,
        )
        emb.add_field(
            name="⚡ `!sync` (슬래시 명령어 트리 동기화 마스터)",
            value=(
                "• **사용법 및 모드 옵션:**\n"
                "  - `!sync` : 현재 서버의 중복 길드 커맨드 캐시를 비우고 **글로벌 핵심 슬래시 명령어 11종**으로 단일화 동기화\n"
                "  - `!sync 길드` (또는 `!sync 서버`) : 글로벌 반영 대기 없이 **현재 서버에 즉시 길드 전용 슬래시 명령어 등록**\n"
                "  - `!sync 정리` (또는 `!sync 초기화`) : 현재 서버에 남아 있는 구버전 길드 명령어 캐시 강제 삭제\n"
                "  - `!sync 리로드` : 전체 18개 Cog를 먼저 리로드한 뒤 슬래시 명령어를 동기화"
            ),
            inline=False,
        )
    elif cat_key == "notice":
        emb.add_field(
            name="📢 `!업뎃공지` (별칭: `!업데이트공지`) 기본 발송 방식",
            value=(
                "• **`!업뎃공지`** *(인자 없음)*\n"
                "  - 해당 채널(또는 서버)에 마지막으로 공지했던 커밋 이후 쌓인 **미공지 업데이트 전체**를 자동 선별하여 이용자 친화적 문구로 즉시 발송합니다.\n"
                "• **`!업뎃공지 <개수>`** *(예: `!업뎃공지 3`)*\n"
                "  - 이전 공지 여부와 무관하게 **최근 N개(1~10개) 버전**의 업데이트 내역을 통합 발송합니다.\n"
                "• **`!업뎃공지 <커밋해시>`** *(예: `!업뎃공지 a1b2c3d`)*\n"
                "  - 지정한 **특정 커밋 버전 1건**의 패치노트만 현재 채널에 즉시 발송합니다."
            ),
            inline=False,
        )
        emb.add_field(
            name="✏️ `!업뎃공지 수정` & 🔄 `!업뎃공지 초기화` (미리보기 · 커스텀 편집)",
            value=(
                "• **`!업뎃공지 수정`** 또는 **`!업뎃공지 수정 <커밋해시>`**\n"
                "  - 공지를 채널에 바로 올리지 않고 **편집 대시보드 뷰**를 엽니다.\n"
                "  - 드롭다운으로 통합 공지 또는 개별 버전을 골라 **[✏️ 공지 내용 수정]** 모달에서 문구를 자유롭게 다듬고 저장할 수 있습니다.\n"
                "  - 대시보드 내 **[📢 이 내용으로 바로 발송]** 또는 **[🌐 지정 서버 일괄 발송]** 버튼으로 전송하세요.\n"
                "• **`!업뎃공지 초기화`** 또는 **`!업뎃공지 초기화 <커밋해시>`**\n"
                "  - 수동 편집해 둔 커스텀 공지 문구를 지우고 `version_info.py` 기반 자동 생성 문구로 되돌립니다."
            ),
            inline=False,
        )
    elif cat_key == "member":
        emb.add_field(
            name="💖 후원자 등급 · 전용 칭호 · 프로필 배지 관리",
            value=(
                "• **`!후원자-관리`** *(별칭: `!후원자관리`)*\n"
                "  - `!후원자-관리` : 전체 후원자 명단(등급·장착 칭호·배지·메모)을 페이지별로 조회하고 관리하는 **대화형 대시보드** 오픈\n"
                "  - `!후원자-관리 <@유저|유저ID> [부여|칭호|배지|토글|회수]` : 특정 유저에게 즉시 후원자 혜택을 적용한 뒤 대시보드 오픈\n"
                "  - **예시:** `!후원자-관리 @아시 부여` · `!후원자-관리 123456789012345678 회수`\n"
                "• **`!후원자등록 <유저ID>`** / **`!후원자해제 <유저ID>`**\n"
                "  - **예시:** `!후원자등록 123456789012345678`\n"
                "  - 유저 ID만으로 기본 `💖 [봉화 후원자]` 칭호와 로즈골드 프로필 배지를 원클릭 부여하거나 해제합니다."
            ),
            inline=False,
        )
        emb.add_field(
            name="🛡️ 악성 유저 · 악성 서버 글로벌 블랙리스트 관리",
            value=(
                "• **`!차단유저 <유저ID> [사유]`** / **`!차단해제유저 <유저ID>`**\n"
                "  - **예시:** `!차단유저 123456789012345678 매크로 및 비정상 요청 반복`\n"
                "  - 차단된 유저는 모든 서버에서 슬래시 명령어(`/`), 프리픽스 명령어(`!`), 버튼·모달 조작이 전면 차단됩니다.\n"
                "• **`!차단서버 <서버ID> [사유]`** / **`!차단해제서버 <서버ID>`**\n"
                "  - **예시:** `!차단서버 987654321098765432 운영 정책 위반 서버`\n"
                "  - 해당 서버를 블랙리스트에 등록함과 동시에 **봇이 즉시 서버에서 퇴장**하며, 재초대 시에도 자동으로 퇴장합니다."
            ),
            inline=False,
        )

    footer_extra = f" • 검색어: '{query}'" if query else ""
    emb.set_footer(text=f"[봇 주인 전용 매뉴얼] 하단 탭으로 분류별 상세 사용법을 전환하거나 빠른 실행 버튼을 누르세요{footer_extra}")
    return emb


class OwnerPrefixHelpView(core.SafeView):
    """봇 주인 전용 `!도움말` 대화형 카테고리 탭 및 원클릭 운영 도구 실행 뷰"""
    _v2_hero_cta = ('btn_quick_ops_console',)
    _v2_overflow_menus = (
        {
            'row': 1,
            'groups': (
                ('⚡ 빠른 실행', ('btn_quick_maint', 'btn_quick_backup', 'btn_quick_version')),
            ),
        },
    )
    _v2_overflow_descriptions = {
        'btn_quick_maint': '점검 모드를 빠르게 켜거나 끕니다.',
        'btn_quick_backup': '현재 데이터를 즉시 백업합니다.',
        'btn_quick_version': '최신 버전과 커밋 상태를 확인합니다.',
    }

    def __init__(self, category: str = "overview"):
        super().__init__(timeout=600)
        self.category = category if any(c[0] == category for c in _OWNER_PREFIX_HELP_CATEGORIES) else "overview"
        self._sync_tab_styles()

    def _restore_from_message(self, interaction: discord.Interaction) -> None:
        try:
            msg = getattr(interaction, "message", None)
            if msg and getattr(msg, "embeds", None):
                t = str(msg.embeds[0].title or "")
                for cat_key, _lbl, cat_title in _OWNER_PREFIX_HELP_CATEGORIES:
                    if cat_title in t:
                        self.category = cat_key
                        break
            self._sync_tab_styles()
        except Exception:
            pass

    def _sync_tab_styles(self) -> None:
        try:
            tab_map = {
                "overview": self.btn_tab_overview,
                "ops": self.btn_tab_ops,
                "deploy": self.btn_tab_deploy,
                "notice": self.btn_tab_notice,
                "member": self.btn_tab_member,
            }
            for key, btn in tab_map.items():
                btn.style = discord.ButtonStyle.primary if key == self.category else discord.ButtonStyle.secondary

            maint = core.get_maintenance_mode()
            if maint.get("enabled"):
                self.btn_quick_maint.label = "🟢 점검 해제"
                self.btn_quick_maint.style = discord.ButtonStyle.danger
            else:
                self.btn_quick_maint.label = "🚧 점검 켜기"
                self.btn_quick_maint.style = discord.ButtonStyle.secondary
        except Exception:
            pass

    async def _check_owner(self, interaction: discord.Interaction) -> bool:
        if not await bot.is_bot_owner_user(interaction.user):
            await core.safe_send_response(
                interaction,
                "❌ 이 패널은 **👑 봇 주인(소유자)** 만 조작할 수 있습니다.",
                ephemeral=True,
            )
            return False
        return True

    async def _switch_tab(self, interaction: discord.Interaction, target_cat: str) -> None:
        if not await self._check_owner(interaction):
            return
        await core.safe_defer(interaction)
        self.category = target_cat
        self._sync_tab_styles()
        emb = await asyncio.to_thread(build_owner_prefix_help_embed, self.category)
        await core.safe_edit_response(interaction, embed=emb, view=self)

    @discord.ui.button(label="📋 요약", style=discord.ButtonStyle.primary, row=0)
    async def btn_tab_overview(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self._switch_tab(interaction, "overview")

    @discord.ui.button(label="🛠️ 운영·백업", style=discord.ButtonStyle.secondary, row=0)
    async def btn_tab_ops(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self._switch_tab(interaction, "ops")

    @discord.ui.button(label="🚀 버전·Sync", style=discord.ButtonStyle.secondary, row=0)
    async def btn_tab_deploy(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self._switch_tab(interaction, "deploy")

    @discord.ui.button(label="📢 업뎃공지", style=discord.ButtonStyle.secondary, row=0)
    async def btn_tab_notice(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self._switch_tab(interaction, "notice")

    @discord.ui.button(label="💖 후원·차단", style=discord.ButtonStyle.secondary, row=0)
    async def btn_tab_member(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self._switch_tab(interaction, "member")

    @discord.ui.button(label="📊 운영 콘솔", style=discord.ButtonStyle.success, row=1)
    async def btn_quick_ops_console(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not await self._check_owner(interaction):
            return
        data = await asyncio.to_thread(core.load_data)
        report = core.build_owner_ops_report(data, bot_guilds=list(bot.guilds))
        view = OwnerOpsConsoleView(report=report)
        await core.safe_send_response(interaction, embed=build_owner_ops_report_embed(report), view=view, ephemeral=True)

    @discord.ui.button(label="🚧 점검 켜기", style=discord.ButtonStyle.secondary, row=1)
    async def btn_quick_maint(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not await self._check_owner(interaction):
            return
        maint = core.get_maintenance_mode()
        if maint.get("enabled"):
            await core.safe_defer(interaction)
            await asyncio.to_thread(core.set_maintenance_mode, False)
            self._sync_tab_styles()
            emb = await asyncio.to_thread(build_owner_prefix_help_embed, self.category)
            await core.safe_edit_response(interaction, embed=emb, view=self)
        else:
            await core.safe_send_modal(interaction, OwnerMaintenanceModal(parent_view=self))

    @discord.ui.button(label="📦 즉시 백업", style=discord.ButtonStyle.primary, row=1)
    async def btn_quick_backup(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not await self._check_owner(interaction):
            return
        await core.safe_defer(interaction, ephemeral=True)
        res = await asyncio.to_thread(core.create_daily_db_snapshot, "manual")
        if not res.get("ok"):
            await interaction.followup.send(f"❌ 스냅샷 생성 실패: `{res.get('error')}`", ephemeral=True)
            return
        file_obj = discord.File(res["path"], filename=res["filename"]) if os.path.isfile(res["path"]) else None
        send_kw: dict[str, Any] = {"ephemeral": True}
        if file_obj is not None:
            send_kw["file"] = file_obj
        await interaction.followup.send(
            f"📦 **압축 DB 스냅샷 생성 완료:** **`{res['filename']}`** (`{res['size_kb']}KB` · 총 `{res['total_snapshots']}개` 보관 중)",
            **send_kw,
        )

    @discord.ui.button(label="🔍 버전 확인", style=discord.ButtonStyle.secondary, row=1)
    async def btn_quick_version(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not await self._check_owner(interaction):
            return
        await core.safe_defer(interaction, ephemeral=True)
        embed, info = await build_git_version_embed_and_info()
        view = OwnerVersionUpdateView(has_pending=(info.get("behind_cnt", 0) > 0))
        await core.send_v2(interaction.followup, embed=embed, view=view, ephemeral=True)


@bot.command(name="도움말", aliases=["주인도움말", "봇주도움말", "오너도움말", "명령어", "ownerhelp"])
async def owner_prefix_help_command(ctx: commands.Context, *, query: str = ""):
    """[봇 주인 전용] !로 사용할 수 있는 모든 봇 주인 전용 명령어의 사용 방식·옵션·예시 및 빠른 실행 패널을 엽니다."""
    if not await bot.is_bot_owner_user(ctx.author):
        await core.send_v2(ctx,
            content="❌ `!도움말`은 **👑 봇 주인(소유자)** 전용 명령어 매뉴얼입니다. 일반 이용자 도움말은 **`/도움말`** 슬래시 명령어를 이용해 주세요!",
            delete_after=6,
        )
        return
    target_cat = resolve_owner_prefix_help_category(query)
    view = OwnerPrefixHelpView(category=target_cat)
    embed = await asyncio.to_thread(build_owner_prefix_help_embed, target_cat, (query or "").strip())
    await core.send_v2(ctx, embed=embed, view=view)


@bot.command(name="운영리포트", aliases=["사용량", "운영통계", "운영", "운영콘솔"])
async def owner_ops_report_command(ctx: commands.Context):
    """[봇 주인 전용] 최근 7일 인기 기능 TOP 10, 활성 유저, 오류 로그 및 원클릭 통합 운영 콘솔"""
    if not await bot.is_bot_owner_user(ctx.author):
        await core.send_v2(ctx, content="❌ 이 명령어는 **👑 봇 주인(소유자)** 만 사용할 수 있습니다.", delete_after=5)
        return
    data = await asyncio.to_thread(core.load_data)
    report = core.build_owner_ops_report(data, bot_guilds=list(bot.guilds))
    view = OwnerOpsConsoleView(report=report)
    await core.send_v2(ctx, embed=build_owner_ops_report_embed(report), view=view)


@bot.command(name="점검", aliases=["점검모드"])
async def owner_maintenance_command(ctx: commands.Context, mode: str = "", eta: str = "잠시 후", *, reason: str = "시스템 점검 및 업데이트"):
    """[봇 주인 전용] !점검 [켜기|끄기] [예상시간] [사유] — 글로벌 점검 모드 토글"""
    if not await bot.is_bot_owner_user(ctx.author):
        await core.send_v2(ctx, content="❌ 이 명령어는 **👑 봇 주인(소유자)** 만 사용할 수 있습니다.", delete_after=5)
        return
    m_low = (mode or "").strip().lower()
    cur = core.get_maintenance_mode()
    if m_low in ("켜기", "on", "시작", "true", "1"):
        enable = True
    elif m_low in ("끄기", "off", "해제", "종료", "false", "0"):
        enable = False
    else:
        enable = not bool(cur.get("enabled"))
    info = await asyncio.to_thread(core.set_maintenance_mode, enable, reason, eta)
    if info.get("enabled"):
        await core.send_v2(ctx,
            content=f"🚧 **글로벌 점검 모드가 활성화되었습니다!**\n"
            f"• **사유:** `{info['reason']}`  ·  **예상 완료:** `{info['eta']}`\n"
            "-# 점검 중에는 봇 주인을 제외한 일반 유저의 슬래시 명령어 및 버튼 조작이 일시 차단됩니다."
        )
    else:
        await core.send_v2(ctx, content="🟢 **글로벌 점검 모드가 해제되었습니다!** 모든 서버에서 정상적으로 봇을 이용할 수 있습니다.")


@bot.command(name="백업", aliases=["스냅샷"])
async def owner_backup_snapshot_command(ctx: commands.Context, action: str = "생성", filename: str = ""):
    """[봇 주인 전용] !백업 [생성|목록|복원 <파일명>] — 일별 압축 DB 스냅샷 관리"""
    if not await bot.is_bot_owner_user(ctx.author):
        await core.send_v2(ctx, content="❌ 이 명령어는 **👑 봇 주인(소유자)** 만 사용할 수 있습니다.", delete_after=5)
        return
    act = (action or "생성").strip().lower()
    if act in ("목록", "리스트", "list"):
        snaps = await asyncio.to_thread(core.list_db_snapshots)
        if not snaps:
            await core.send_v2(ctx, content="ℹ️ 아직 생성된 DB 스냅샷이 없습니다. `!백업 생성`으로 즉시 백업할 수 있습니다.")
            return
        lines = [f"`{i}.` **`{s['filename']}`** (`{s['size_kb']}KB` · `{s['mtime_kst']}`)" for i, s in enumerate(snaps[:10], 1)]
        await core.send_v2(ctx, content="📦 **보관 중인 DB 압축 스냅샷 목록 (최신순)**\n" + "\n".join(lines), view=OwnerSnapshotManageView(snaps))
        return
    if act in ("복원", "restore"):
        if not filename:
            await core.send_v2(ctx, content="❌ 복원할 스냅샷 파일명을 입력해 주세요. (예: `!백업 복원 ddays_2026-12-03_auto.json.gz`)")
            return
        res = await asyncio.to_thread(core.restore_db_from_snapshot, filename)
        if not res.get("ok"):
            await core.send_v2(ctx, content=f"❌ 스냅샷 복원 실패: `{res.get('error')}`")
            return
        await core.send_v2(ctx,
            content=f"✅ **`{res['filename']}`** 스냅샷으로부터 DB 복원을 완료했습니다! (유저 프로필 `{res['user_count']:,}명`)"
        )
        return
    res = await asyncio.to_thread(core.create_daily_db_snapshot, "manual")
    if not res.get("ok"):
        await core.send_v2(ctx, content=f"❌ 스냅샷 생성 실패: `{res.get('error')}`")
        return
    f_obj = discord.File(res["path"], filename=res["filename"]) if os.path.isfile(res["path"]) else None
    await core.send_v2(ctx,
        content=f"📦 **DB 압축 스냅샷 생성 완료:** **`{res['filename']}`** (`{res['size_kb']}KB` · 총 `{res['total_snapshots']}개` 보관 중)",
        file=f_obj,
    )


@bot.command(name="업뎃공지", aliases=["업데이트공지"])
async def update_notice_command(ctx: commands.Context, *, arg: str = ""):
    """[봇 주인 전용] 미공지 통합 또는 버전별 업데이트 공지를 발송하거나 `!업뎃공지 수정`으로 편집합니다."""
    if not await bot.is_bot_owner_user(ctx.author):
        await core.send_v2(ctx, content="❌ 이 명령어는 **👑 봇 주인(소유자)** 만 사용할 수 있습니다.", delete_after=5)
        return

    scope_key = f"guild:{ctx.guild.id}" if ctx.guild else f"dm:{ctx.channel.id}"
    raw_arg = (arg or "").strip()

    def _read_last_notice_sha() -> str:
        d = core.load_data()
        settings = core.as_dict(d.get("settings"))
        notice_map = core.as_dict(settings.get("last_update_notice_commits"))
        return str(notice_map.get(scope_key) or "").strip()

    entries, head_sha, _ = await asyncio.to_thread(_resolve_version_entries_sync)
    latest_sha = str((entries[0].get("commit") if entries else head_sha) or head_sha or "").strip()[:7].lower()

    # 0) !업뎃공지 채널 [#채널|채널ID|해제|목록]
    m_ch = re.match(r"^(?:채널|channel)(?:\s+([\s\S]+))?$", raw_arg, re.IGNORECASE)
    if m_ch:
        sub = (m_ch.group(1) or "").strip()
        sub_low = sub.lower()
        if sub_low in ("목록", "list"):
            ch_map = await asyncio.to_thread(_get_all_update_notice_channels_sync)
            if not ch_map:
                await core.send_v2(ctx, content="ℹ️ 아직 지정된 서버별 업데이트 공지 채널이 없습니다.", delete_after=10)
                return
            lines = []
            for gk, cid in ch_map.items():
                g_obj = bot.get_guild(int(gk)) if gk.isdigit() else None
                g_nm = g_obj.name if g_obj else f"서버({gk})"
                lines.append(f"• **{g_nm}** ➔ <#{cid}>")
            for chunk in _split_notice_chunks("📢 **지정된 서버별 업데이트 공지 채널 목록**\n" + "\n".join(lines)):
                await ctx.send(chunk)
            return
        if not ctx.guild:
            await core.send_v2(ctx, content="❌ 서버 채널에서만 공지 채널을 지정하거나 해제할 수 있습니다.", delete_after=8)
            return
        if sub_low in ("해제", "삭제", "끄기", "off", "clear"):
            await asyncio.to_thread(_set_update_notice_channel_sync, ctx.guild.id, None)
            await core.send_v2(ctx, content=f"🗑️ **{ctx.guild.name}** 서버의 자동 업데이트 공지 채널 지정을 해제했습니다.", delete_after=8)
            return
        target_ch = None
        if ctx.message.channel_mentions:
            target_ch = ctx.message.channel_mentions[0]
        elif not sub:
            target_ch = ctx.channel
        elif sub.isdigit():
            target_ch = ctx.guild.get_channel_or_thread(int(sub))
        else:
            await core.send_v2(ctx, content="❌ 올바른 채널 멘션(`#채널명`), 채널 ID, `목록`, 또는 `해제`를 입력해 주세요.", delete_after=10)
            return
        if target_ch is None or getattr(target_ch, "guild", None) != ctx.guild or not isinstance(target_ch, (discord.TextChannel, discord.Thread)):
            await core.send_v2(ctx, content="❌ 현재 서버의 텍스트 채널 또는 스레드만 업데이트 공지 채널로 지정할 수 있습니다.", delete_after=10)
            return
        me = ctx.guild.me
        if me and not target_ch.permissions_for(me).send_messages:
            await core.send_v2(ctx, content=f"❌ 봇에 {target_ch.mention} 채널의 **메시지 보내기** 권한이 없어 지정할 수 없습니다.", delete_after=10)
            return
        await asyncio.to_thread(_set_update_notice_channel_sync, ctx.guild.id, target_ch.id)
        await core.send_v2(ctx,
            content=f"✅ **{ctx.guild.name}** 서버의 업데이트 공지 채널을 {target_ch.mention} 으로 지정했습니다!\n"
            "-# 앞으로 `!업뎃공지 일괄` 또는 `!업뎃공지 수정`의 `[🌐 지정 서버 일괄 발송]`으로 한 번에 공지할 수 있습니다.",
            delete_after=12,
        )
        return

    # 0-2) !업뎃공지 일괄 — 지정된 모든 서버 공지 채널로 미공지 업데이트 일괄 발송
    if re.match(r"^(?:일괄|전체발송|broadcast)$", raw_arg, re.IGNORECASE):
        ch_map = await asyncio.to_thread(_get_all_update_notice_channels_sync)
        if not ch_map:
            await core.send_v2(ctx, content="ℹ️ 지정된 공지 채널이 없습니다. 먼저 각 서버에서 `!업뎃공지 채널 #채널명`으로 지정해 주세요.", delete_after=10)
            return
        custom_merged = await asyncio.to_thread(_get_version_custom_notice_sync, "__merged__", latest_sha)
        sent_ok, sent_fail, fail_details = await _broadcast_update_notice_to_registered_guilds(
            custom_merged or None,
            latest_sha,
            entries=entries,
            update_checkpoint=True,
        )
        detail_txt = ("\n" + "\n".join(f"-# • {d}" for d in fail_details[:5])) if fail_details else ""
        await core.send_v2(ctx, content=f"📢 **지정 서버 일괄 공지 발송 완료!** (성공 `{sent_ok}곳` · 실패 `{sent_fail}곳`){detail_txt}", delete_after=15)
        return

    # 1) !업뎃공지 초기화 [커밋해시]
    m_reset = re.match(r"^(?:초기화|리셋|reset)(?:\s+(\S+))?$", raw_arg, re.IGNORECASE)
    if m_reset:
        ver_tok = (m_reset.group(1) or "").strip()
        if ver_tok:
            ent = _find_version_entry_by_sha(entries, ver_tok)
            target_k = str(ent.get("commit") or ver_tok).strip()[:7].lower() if ent else ver_tok[:7].lower()
            await asyncio.to_thread(_clear_version_custom_notice_sync, target_k)
            await core.send_v2(ctx, content=f"🔄 버전 `{target_k}` 커스텀 공지를 기본 문구로 초기화했습니다.", delete_after=8)
        else:
            await asyncio.to_thread(_clear_version_custom_notice_sync, "__merged__")
            await core.send_v2(ctx, content="🔄 기본 통합 공지 커스텀 내용을 초기화했습니다.", delete_after=8)
        return

    # 2) !업뎃공지 수정 [커밋해시] [직접 입력할 내용]
    m_edit = re.match(r"^(?:수정|편집|edit)(?:\s+([\s\S]+))?$", raw_arg, re.IGNORECASE)
    if m_edit:
        rest = (m_edit.group(1) or "").strip()
        selected_key = "__merged__"
        inline_text = ""

        if rest:
            m_tok = re.match(r"^(\S+)(?:\s+([\s\S]*))?$", rest)
            first_tok = m_tok.group(1) if m_tok else rest
            tail = (m_tok.group(2) or "") if m_tok else ""
            matched_ent = _find_version_entry_by_sha(entries, first_tok)
            if matched_ent:
                selected_key = str(matched_ent.get("commit") or "").strip()[:7].lower()
                inline_text = tail.strip()
            else:
                inline_text = rest

        if inline_text:
            await asyncio.to_thread(_save_version_custom_notice_sync, selected_key, inline_text, latest_sha)
            label_txt = f"버전 `{selected_key}`" if selected_key != "__merged__" else "통합"
            cmd_hint = f"!업뎃공지 {selected_key}" if selected_key != "__merged__" else "!업뎃공지"
            await core.send_v2(ctx,
                content=f"✅ {label_txt} 커스텀 업데이트 공지 내용이 저장되었습니다!\n"
                f"-# `{cmd_hint}` 입력 시 수정한 내용으로 출력되며, `!업뎃공지 초기화`로 되돌릴 수 있습니다.",
                delete_after=10,
            )
            return

        last_sha = await asyncio.to_thread(_read_last_notice_sha)
        merged_entries = select_unannounced_update_entries(entries, last_announced_commit=last_sha, explicit_count=None)
        merged_default_text = build_user_update_notice_text(merged_entries, count=None)
        merged_saved = await asyncio.to_thread(_get_version_custom_notice_sync, "__merged__", latest_sha)
        custom_keys = await asyncio.to_thread(_get_all_version_custom_keys_sync)

        if selected_key == "__merged__":
            default_text = merged_default_text
            saved_custom = merged_saved
        else:
            ent = _find_version_entry_by_sha(entries, selected_key)
            default_text = build_user_update_notice_text([ent], count=1) if ent else merged_default_text
            saved_custom = await asyncio.to_thread(_get_version_custom_notice_sync, selected_key, latest_sha)

        ch_lbl = f"#{ctx.channel.name}" if hasattr(ctx.channel, "name") and ctx.channel.name else "DM"
        view = UpdateNoticeEditView(
            owner_id=ctx.author.id,
            scope_key=scope_key,
            latest_sha=latest_sha,
            entries=entries,
            merged_default_text=merged_default_text,
            selected_key=selected_key,
            default_text=default_text,
            current_text=saved_custom or default_text,
            is_custom=bool(saved_custom),
            merged_is_custom=bool(merged_saved),
            custom_version_keys=custom_keys,
            channel_label=ch_lbl,
        )
        await core.send_v2(ctx, content=view.build_preview_content(), view=view)
        return

    # 3) 특정 버전 직접 발송: !업뎃공지 <커밋해시>
    if raw_arg and not raw_arg.isdigit():
        matched_ent = _find_version_entry_by_sha(entries, raw_arg)
        if matched_ent:
            ver_sha = str(matched_ent.get("commit") or "").strip()[:7].lower()
            custom_ver_txt = await asyncio.to_thread(_get_version_custom_notice_sync, ver_sha, latest_sha)
            notice_text = custom_ver_txt or build_user_update_notice_text([matched_ent], count=1)
            for ch in _split_notice_chunks(notice_text):
                await ctx.send(ch)
            if ver_sha == latest_sha:
                try:
                    await asyncio.to_thread(_record_last_notice_sha_sync, scope_key, latest_sha)
                except Exception:
                    pass
            return
        await core.send_v2(ctx,
            content="❌ 사용법: `!업뎃공지` (미공지 통합) · `!업뎃공지 <커밋해시>` (특정 버전) · `!업뎃공지 3` (최근 3개) · `!업뎃공지 수정 [커밋해시]` · `!업뎃공지 초기화 [커밋해시]`",
            delete_after=10,
        )
        return

    # 4) 일반 !업뎃공지 [개수]
    explicit_count: Optional[int] = max(1, min(10, int(raw_arg))) if raw_arg.isdigit() else None

    custom_text = ""
    if explicit_count is None:
        custom_text = await asyncio.to_thread(_get_version_custom_notice_sync, "__merged__", latest_sha)

    if custom_text:
        notice_text = custom_text
        used_sha = latest_sha
    else:
        last_sha = await asyncio.to_thread(_read_last_notice_sha) if explicit_count is None else ""
        selected = select_unannounced_update_entries(
            entries,
            last_announced_commit=last_sha,
            explicit_count=explicit_count,
        )
        notice_text = build_user_update_notice_text(selected, count=None)
        used_sha = str((selected[0].get("commit") if selected else head_sha) or head_sha or "").strip()[:7].lower()

    # 2000자 제한 안전 분할 전송 (임베드 없이 순수 공지 메시지만 출력)
    for ch in _split_notice_chunks(notice_text):
        await ctx.send(ch)

    # 공지 발송 성공 후 해당 서버/채널의 마지막 공지 커밋 SHA 기록
    try:
        await asyncio.to_thread(_record_last_notice_sha_sync, scope_key, used_sha)
    except Exception:
        pass


@bot.command(name="현재버전")
async def current_version_command(ctx: commands.Context):
    """[봇 주인 전용] 현재 봇에 반영되어 실행 중인 Git 커밋과 GitHub 최신 커밋 목록을 비교합니다."""
    if not await bot.is_bot_owner_user(ctx.author):
        await core.send_v2(ctx, content="❌ 이 명령어는 **👑 봇 주인(소유자)** 만 사용할 수 있습니다.", delete_after=5)
        return
    embed, info = await build_git_version_embed_and_info()
    view = OwnerVersionUpdateView(has_pending=(info.get("behind_cnt", 0) > 0))
    await core.send_v2(ctx, embed=embed, view=view)


@bot.command(name="무로시")
async def apply_github_updates_command(ctx: commands.Context, *args):
    """[봇 주인 전용] GitHub 원격 저장소에 쌓인 커밋을 가져와 봇에 일괄 반영합니다."""
    if not await bot.is_bot_owner_user(ctx.author):
        await core.send_v2(ctx, content="❌ 이 명령어는 **👑 봇 주인(소유자)** 만 사용할 수 있습니다.", delete_after=5)
        return
    arg_str = " ".join(args).strip().lower()
    force_restart = any(k in arg_str for k in ("재시작", "restart", "리부트", "reboot"))
    status_msg = await core.send_v2(ctx, content="⏳ **GitHub 원격 저장소(`origin`)에서 누적된 업데이트를 확인하고 반영하는 중...**")
    embed, need_restart = await execute_github_update(force_restart=force_restart)
    view = OwnerVersionUpdateView(has_pending=False)
    if need_restart:
        for child in view.children:
            if hasattr(child, "disabled"):
                child.disabled = True
    await core.edit_v2(status_msg, content=None, embed=embed, view=view)
    if need_restart:
        await bot.prepare_for_shutdown_or_restart(close_web=True)
        await asyncio.sleep(1.5)
        os.execv(sys.executable, [sys.executable] + sys.argv)


# ==========================================
# 봇 슬래시 명령어 동기화 마스터 (!sync)
# ==========================================
@bot.command(name="sync")
async def sync_guild_command(ctx: commands.Context, *args):
    if not await bot.is_bot_owner_user(ctx.author):
        await core.send_v2(ctx, content="❌ 이 명령어는 **봇주**(Bot Owner)만 사용할 수 있습니다.", delete_after=5)
        return

    mode = " ".join(args).strip().lower() if args else ""
    g_name = ctx.guild.name if ctx.guild else "개인 DM"

    status_msg = await core.send_v2(ctx, content=f"⏳ **[{g_name}]** 슬래시 명령어 동기화 처리 중...")

    if any(k in mode for k in ("리로드", "reload", "새로고침", "refresh")):
        ext_keys = [e for e in bot.extensions.keys() if e != "cogs.dashboard"]
        if "cogs.dashboard" in bot.extensions:
            ext_keys.append("cogs.dashboard")
        for ext in ext_keys:
            try:
                await bot.reload_extension(ext)
                _sync_extension_parent_attr(ext)
            except Exception as e:
                print(f"⚠️ [{ext}] 리로드 실패: {e}", flush=True)
        bot.refresh_views_after_reload()

    bot.prune_slash_tree_to_core()

    try:
        app_id = bot.application_id or (bot.application.id if bot.application else bot.user.id)
        is_clean_mode = any(k in mode for k in ("정리", "clean", "삭제", "초기화"))
        is_guild_only = any(k in mode for k in ("길드", "guild", "서버"))

        if is_clean_mode and ctx.guild:
            try:
                await bot.http.bulk_upsert_guild_commands(app_id, ctx.guild.id, [])
            except Exception:
                pass
            bot.tree.clear_commands(guild=ctx.guild)
            try:
                await bot.tree.sync(guild=ctx.guild)
            except Exception:
                pass
            guild_cnt = 0
            synced_global = await bot.tree.sync()
        elif is_guild_only and ctx.guild:
            bot.tree.copy_global_to(guild=ctx.guild)
            synced_guild = await bot.tree.sync(guild=ctx.guild)
            guild_cnt = len(synced_guild)
            synced_global = []
        else:
            # 기본 동기화: 중복 커맨드 방지를 위해 길드 로컬 캐시를 정리하고 글로벌 단일 세트로 동기화
            if ctx.guild:
                try:
                    await bot.http.bulk_upsert_guild_commands(app_id, ctx.guild.id, [])
                except Exception:
                    pass
                bot.tree.clear_commands(guild=ctx.guild)
                try:
                    await bot.tree.sync(guild=ctx.guild)
                except Exception:
                    pass
            guild_cnt = 0
            synced_global = await bot.tree.sync()

        view = SyncControlView(author=ctx.author, guild=ctx.guild)
        core_list_str = "`/설정`, `/도움말`, `/출석체크`, `/랭크`, `/티켓닫기`, `/건의`, `/후원`, `/초대`, `/약관`, `/데이터삭제`, `/서버데이터삭제`"
        if is_guild_only:
            reg_status = (
                f"• 🏠 현재 서버({g_name}) 즉시 등록: **`{guild_cnt}개`** ({core_list_str})\n"
                f"• 💡 길드 전용 즉시 동기화 모드로 반영되었습니다."
            )
            title_text = f"⚡ [{g_name}] 길드 슬래시 명령어 동기화 완료!"
            desc_lead = f"🎉 **현재 서버에 길드 전용 슬래시 명령어 총 `{guild_cnt}개`가 등록되었습니다!**"
        else:
            reg_status = (
                f"• 🌐 글로벌 전역 명령어: **`{len(synced_global)}개`** ({core_list_str})\n"
                f"• 🧹 길드 캐시 정리: 중복 및 구 슬래시 커맨드 완전 제거 완료"
            )
            title_text = f"⚡ [{g_name}] 글로벌 슬래시 명령어 동기화 완료!"
            desc_lead = f"🎉 **글로벌 슬래시 명령어 총 `{len(synced_global)}개`로 단일화 동기화되었습니다!**"

        embed = discord.Embed(
            title=title_text,
            description=(
                f"{desc_lead}\n\n"
                "📊 **등록 상태:**\n"
                f"{reg_status}\n"
                f"-# 핵심 명령어: {core_list_str}"
            ),
            color=discord.Color.green(),
            timestamp=datetime.datetime.now(core.KST)
        )
        embed.set_footer(text=f"[봇주 전용] norosi Sync Engine  ·  실행자: {ctx.author.display_name}")
        await core.edit_v2(status_msg, content=None, embed=embed, view=view)
        view.message = status_msg
    except Exception as e:
        await status_msg.edit(content=f"⚠️ 동기화 처리 중 오류가 발생했습니다: `{e}`")


# ==========================================
# 퍼블릭 서버 퇴장 정리(on_guild_remove)
# (on_guild_join은 NorosiBot.on_guild_join에 통합)
# ==========================================
@bot.event
async def on_guild_remove(guild: discord.Guild):
    try:
        # 1. 서버 퇴장 시 보이스 연결 및 플레이어 메모리 정리
        vc = guild.voice_client
        if vc:
            await vc.disconnect(force=True)
        try:
            import cogs.music as _music_mod
            if hasattr(_music_mod, "cleanup_guild_voice_player"):
                _music_mod.cleanup_guild_voice_player(guild.id)
        except Exception:
            pass
        # 2. 퇴장한 서버의 백그라운드 알림/로그/24시간 상주/웹훅/공지 채널 자동 비활성화
        gid_str = str(guild.id)

        def _deactivate_removed_guild():
            with core._DATA_LOCK:
                d = core.load_data()
                changed = False
                s_logs = core.as_dict(d.get("server_logs")).get(gid_str)
                if isinstance(s_logs, dict) and s_logs.get("enabled"):
                    s_logs["enabled"] = False
                    changed = True
                g_mp = core.as_dict(d.get("guild_music_prefs")).get(gid_str)
                if isinstance(g_mp, dict) and g_mp.get("channel_id"):
                    g_mp["channel_id"] = None
                    changed = True
                g_set = core.as_dict(d.get("guild_settings")).get(gid_str)
                if isinstance(g_set, dict) and g_set.get("dday_alert_channel_id"):
                    g_set["dday_alert_channel_id"] = None
                    changed = True
                gh_cfg = d.get("github_webhook_configs")
                if isinstance(gh_cfg, dict) and gid_str in gh_cfg:
                    gh_cfg.pop(gid_str, None)
                    changed = True
                settings_d = d.get("settings")
                if isinstance(settings_d, dict):
                    for sk in ("voice_247_guilds", "update_notice_channels", "terminal_log_channels", "terminal_log_modes", "owner_console_channels"):
                        sb = settings_d.get(sk)
                        if isinstance(sb, dict) and gid_str in sb:
                            sb.pop(gid_str, None)
                            changed = True
                lot = d.get("lottery_state")
                if isinstance(lot, dict) and isinstance(lot.get("announce_channels"), dict) and gid_str in lot["announce_channels"]:
                    lot["announce_channels"].pop(gid_str, None)
                    changed = True
                arch_cfg = core.as_dict(d.get("chat_archive_configs")).get(gid_str)
                if isinstance(arch_cfg, dict) and arch_cfg.get("enabled"):
                    arch_cfg["enabled"] = False
                    changed = True
                if changed:
                    core.save_data(d)

        await asyncio.to_thread(_deactivate_removed_guild)
    except Exception as e:
        print(f"⚠️ [on_guild_remove 정리 예외] {getattr(guild, 'id', 0)}: {e}", flush=True)


# ==========================================
# 봇주인 전용 후원자 칭호/배지 · 블랙리스트 · 원격 콘솔 연동
# ==========================================
@bot.command(name="콘솔연동", aliases=["원격콘솔연동"])
async def bind_owner_console_cmd(ctx: commands.Context, channel: Optional[discord.TextChannel] = None):
    if not await bot.is_bot_owner_user(ctx.author):
        return
    if not ctx.guild:
        await core.send_v2(ctx, content="❌ 서버 텍스트 채널에서만 원격 콘솔을 연동할 수 있습니다.", allowed_mentions=discord.AllowedMentions.none())
        return
    target = channel or ctx.channel
    if not isinstance(target, discord.TextChannel):
        await core.send_v2(ctx, content="❌ 텍스트 채널에서만 지정할 수 있습니다.", allowed_mentions=discord.AllowedMentions.none())
        return
    g_key = str(ctx.guild.id)
    ch_id = int(target.id)

    def _bind():
        with core._DATA_LOCK:
            d = core.load_data()
            c_map = core.ensure_dict_path(d, "settings", "owner_console_channels")
            c_map[g_key] = ch_id
            core.save_data(d)

    await asyncio.to_thread(_bind)
    await core.send_v2(ctx,
        content=f"💬 **봇 주인 원격 콘솔 채널 연동 완료:** <#{ch_id}>에서 `!` 없이 `도움`, `상태`, `로그`, `유저`, `배너`, `db`, `git status` 등을 바로 입력할 수 있습니다! (`#` 시작 메모는 무시)",
        allowed_mentions=discord.AllowedMentions.none(),
    )


@bot.command(name="콘솔해제", aliases=["원격콘솔해제"])
async def unbind_owner_console_cmd(ctx: commands.Context):
    if not await bot.is_bot_owner_user(ctx.author):
        return
    if not ctx.guild:
        return
    g_key = str(ctx.guild.id)

    def _unbind():
        with core._DATA_LOCK:
            d = core.load_data()
            c_map = core.ensure_dict_path(d, "settings", "owner_console_channels")
            existed = g_key in c_map
            c_map.pop(g_key, None)
            if existed:
                core.save_data(d)
            return existed

    existed = await asyncio.to_thread(_unbind)
    msg = "🔕 현재 서버의 봇 주인 원격 콘솔 채널 연동을 해제했습니다." if existed else "ℹ️ 현재 서버에 연동된 원격 콘솔 채널이 없습니다."
    await core.send_v2(ctx, content=msg, allowed_mentions=discord.AllowedMentions.none())


@bot.command(name="후원자등록")
async def grant_supporter_cmd(ctx: commands.Context, user_id: int):
    if not await bot.is_bot_owner_user(ctx.author):
        return
    target_u = bot.get_user(user_id)
    target_name = getattr(target_u, "display_name", "") if target_u else ""
    await asyncio.to_thread(core.set_user_supporter_status, user_id, target_name, True)
    await core.send_v2(ctx,
        content=f"💖 **`{user_id}`** 유저에게 **`💖 [봉화 후원자]`** 전용 칭호 및 **`💖 봉화 후원자`** 프로필 배지(로즈골드 테마)를 부여하고 자동 장착했습니다!"
    )


@bot.command(name="후원자해제")
async def revoke_supporter_cmd(ctx: commands.Context, user_id: int):
    if not await bot.is_bot_owner_user(ctx.author):
        return
    target_u = bot.get_user(user_id)
    target_name = getattr(target_u, "display_name", "") if target_u else ""
    await asyncio.to_thread(core.set_user_supporter_status, user_id, target_name, False)
    await core.send_v2(ctx, content=f"ℹ️ **`{user_id}`** 유저의 후원자 치장 칭호 및 배지를 해제했습니다.")


@bot.command(name="차단유저")
async def blacklist_user_cmd(ctx: commands.Context, user_id: int, *, reason: str = "운영 정책 위반"):
    if not await bot.is_bot_owner_user(ctx.author):
        return
    await asyncio.to_thread(core.set_user_blacklist, user_id, True, reason)
    await core.send_v2(ctx, content=f"🚫 유저 **`{user_id}`** 계정을 블랙리스트에 등록했습니다. (사유: `{reason}`)")


@bot.command(name="차단해제유저")
async def unblacklist_user_cmd(ctx: commands.Context, user_id: int):
    if not await bot.is_bot_owner_user(ctx.author):
        return
    await asyncio.to_thread(core.set_user_blacklist, user_id, False)
    await core.send_v2(ctx, content=f"✅ 유저 **`{user_id}`** 계정의 블랙리스트 차단을 해제했습니다.")


@bot.command(name="차단서버")
async def blacklist_guild_cmd(ctx: commands.Context, guild_id: int, *, reason: str = "운영 정책 위반"):
    if not await bot.is_bot_owner_user(ctx.author):
        return
    await asyncio.to_thread(core.set_guild_blacklist, guild_id, True, reason)
    target_g = bot.get_guild(int(guild_id))
    if target_g:
        try:
            await target_g.leave()
        except Exception:
            pass
    await core.send_v2(ctx, content=f"🚫 서버 **`{guild_id}`** 를 블랙리스트에 등록하고 퇴장 처리했습니다. (사유: `{reason}`)")


@bot.command(name="차단해제서버")
async def unblacklist_guild_cmd(ctx: commands.Context, guild_id: int):
    if not await bot.is_bot_owner_user(ctx.author):
        return
    await asyncio.to_thread(core.set_guild_blacklist, guild_id, False)
    await core.send_v2(ctx, content=f"✅ 서버 **`{guild_id}`** 의 블랙리스트 차단을 해제했습니다.")


# ==========================================
# 일반 텍스트 명령어 에러 핸들러
# ==========================================
@bot.event
async def on_command_error(ctx: commands.Context, error: commands.CommandError):
    if isinstance(error, commands.CommandNotFound):
        return
    if isinstance(error, commands.MissingPermissions):
        await core.send_v2(ctx, content="❌ 이 명령어를 실행할 관리자 권한이 부족합니다.", delete_after=5)
        return
    if isinstance(error, commands.NotOwner):
        await core.send_v2(ctx, content="❌ 이 명령어는 봇 소유자 전용입니다.", delete_after=5)
        return
    if isinstance(error, commands.CheckFailure):
        return
    if isinstance(error, commands.CommandOnCooldown):
        await core.send_v2(ctx, content=f"⏳ **쿨다운 중:** {error.retry_after:.1f}초 후에 다시 시도해 주세요.", delete_after=6)
        return
    if isinstance(error, (commands.BadArgument, commands.MissingRequiredArgument)):
        await core.send_v2(ctx, content="❌ 입력 형식이 올바르지 않습니다. 명령어 인자를 다시 확인해 주세요.", delete_after=7)
        return
    cmd_label = f"!{ctx.command.name}" if ctx.command else "!알수없음"
    core.record_runtime_error(cmd_label, error)
    print(f"⚠️ [일반 명령어 오류] {cmd_label}: {error}", flush=True)
    try:
        await core.send_v2(ctx, content="⚠️ 명령어 처리 중 일시적인 오류가 발생했습니다. 잠시 후 다시 시도해 주세요.", delete_after=10)
    except Exception:
        pass


# ==========================================
# Render 및 GCP VM 크래시 방지용 안전 실행부
# ==========================================
async def main():
    print("==================================================================", flush=True)
    print(f"🚀 [STARTUP] norosi 봇 프로세스 시작 중 (PID: {os.getpid()})", flush=True)
    print(f"⏰ 현재 시각: {datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')} (서버) / {datetime.datetime.now(core.KST).strftime('%Y-%m-%d %H:%M:%S KST')} (한국)", flush=True)
    print("==================================================================", flush=True)

    await bot.start_web_server()

    active_token = core.get_token()
    if not active_token:
        diag = core.get_env_diagnostics()
        print("❌ [치명적 오류] 유효한 DISCORD_TOKEN을 찾을 수 없습니다!", flush=True)
        print(f"📁 현재 작업 디렉토리 (CWD): {diag.get('cwd')}", flush=True)
        print(f"🔍 감지된 .env 파일 목록: {diag.get('found_env_files') or '없음'}", flush=True)
        while not active_token:
            await asyncio.sleep(30)
            core._load_env_file()
            active_token = core.get_token()
            if active_token:
                print(f"🎉 새 토큰이 감지되었습니다! (길이: {len(active_token)}) 봇 연결을 시작합니다...", flush=True)
                break

    core.TOKEN = active_token
    print(f"🔑 디스코드 게이트웨이 인증 및 연결 시도 중... (토큰 길이: {len(active_token)})", flush=True)

    stop_requested = False
    cleaned_for_exit = False
    loop = asyncio.get_running_loop()

    def _on_shutdown_signal(sig_name: str):
        nonlocal stop_requested
        if stop_requested:
            return
        stop_requested = True
        print(f"🛑 [{sig_name}] 종료 시그널 수신 — 안전 종료 및 데이터 플러시를 시작합니다...", flush=True)
        async def _graceful_stop():
            await bot.prepare_for_shutdown_or_restart(close_web=True)
            await bot.close()

        core.spawn_background_task(_graceful_stop(), name=f"shutdown-{sig_name}")

    for _sig in (getattr(signal, "SIGTERM", None), getattr(signal, "SIGINT", None)):
        if _sig is None:
            continue
        try:
            loop.add_signal_handler(_sig, _on_shutdown_signal, _sig.name)
        except (NotImplementedError, RuntimeError, ValueError):
            pass

    async def _cleanup_bot_session(recreate_session: bool = True):
        # 백그라운드 스케줄러 루프가 재시도 대기 중 닫힌 세션을 참조하지 않도록 안전하게 중단
        for loop_attr in (
            "midnight_tasks",
            "morning_music_alert",
            "morning_text_alert",
            "custom_music_schedules_loop",
            "terminal_log_dispatch_loop",
            "personal_notify_loop",
        ):
            loop_obj = getattr(bot, loop_attr, None)
            if loop_obj is not None:
                try:
                    if loop_obj.is_running():
                        loop_obj.cancel()
                        task = loop_obj.get_task()
                        if task is not None and not task.done():
                            await asyncio.wait([task], timeout=2.0)
                except Exception:
                    pass

        try:
            if not bot.is_closed():
                await bot.close()
        except Exception:
            pass

        http_client = getattr(bot, "http", None)
        if http_client is not None:
            try:
                await http_client.close()
            except Exception:
                pass
            # close() 이후에도 열려 있거나 닫힌 채 남아있는 내부 세션을 확실히 닫고 MISSING으로 초기화
            for attr_name in ("_HTTPClient__session", "_session"):
                if hasattr(http_client, attr_name):
                    sess = getattr(http_client, attr_name, discord.utils.MISSING)
                    if sess is not None and sess is not discord.utils.MISSING:
                        try:
                            if not getattr(sess, "closed", True):
                                await sess.close()
                        except Exception:
                            pass
                        try:
                            setattr(http_client, attr_name, discord.utils.MISSING)
                        except Exception:
                            pass
            conn = getattr(http_client, "connector", None)
            if conn is not None and conn is not discord.utils.MISSING and getattr(conn, "closed", False):
                try:
                    http_client.connector = None
                except Exception:
                    pass

        for loaded_ext in list(getattr(bot, "extensions", {}).keys()):
            try:
                await bot.unload_extension(loaded_ext)
            except Exception:
                pass

        try:
            bot.clear()
        except Exception:
            pass

        if recreate_session:
            await bot.ensure_fresh_http_session()

    try:
        while not stop_requested:
            try:
                await bot.start_web_server()
                await bot.ensure_fresh_http_session()
                await bot.start(core.TOKEN)
            except discord.LoginFailure:
                print("❌ 치명적 오류: 디스코드 토큰이 유효하지 않습니다! (LoginFailure)", flush=True)
                await _cleanup_bot_session(recreate_session=True)
                while not stop_requested:
                    await asyncio.sleep(30)
                    core._load_env_file()
                    new_token = core.get_token()
                    if new_token and new_token != core.TOKEN:
                        print("🔄 새로운 토큰이 감지되어 연결을 재시도합니다...", flush=True)
                        core.TOKEN = new_token
                        break
            except asyncio.CancelledError:
                cleaned_for_exit = True
                await _cleanup_bot_session(recreate_session=False)
                raise
            except Exception as e:
                if stop_requested:
                    break
                print(f"⚠️ 봇 연결 예외 발생 (15초 후 재시도): {e}", flush=True)
                traceback.print_exc()
                await _cleanup_bot_session(recreate_session=True)
                await asyncio.sleep(15)
            else:
                # 정상 종료 시 세션 정리 후 루프 탈출
                cleaned_for_exit = True
                await _cleanup_bot_session(recreate_session=False)
                break
    finally:
        if not cleaned_for_exit:
            await _cleanup_bot_session(recreate_session=False)
        try:
            await asyncio.to_thread(core.flush_and_wait_persist, 5.0)
        except Exception:
            pass
        if getattr(bot, "_web_runner", None) is not None:
            try:
                await bot._web_runner.cleanup()
            except Exception:
                pass
            bot._web_runner = None
            bot._web_started = False


if __name__ == "__main__":
    if sys.platform != "win32":
        try:
            import uvloop
            uvloop.install()
        except Exception:
            pass
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
