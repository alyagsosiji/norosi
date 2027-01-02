from __future__ import annotations
import os
import io
import re
import copy
import json
import time
import math
import random
import socket
import ipaddress
import calendar
import asyncio
import datetime
import threading
from concurrent.futures import ThreadPoolExecutor
from collections import OrderedDict
from typing import Optional, Any, Callable, Awaitable, Sequence
import types
import inspect
import urllib.request
import urllib.parse
import urllib.error
import base64
import hashlib
import tempfile
import shutil
import importlib
import importlib.util
import ssl
import unicodedata

try:
    from PIL import Image, ImageDraw, ImageFont
    Image.MAX_IMAGE_PIXELS = 25_000_000  # 압축 폭탄(Decompression Bomb) 방어: 약 5000x5000px 상한
except ImportError:
    Image = None
    ImageDraw = None
    ImageFont = None

class _RequestsResponse:
    def __init__(self, status_code, content_bytes):
        self.status_code = status_code
        self._content = content_bytes

    @property
    def content(self):
        return self._content

    @property
    def text(self):
        return self._content.decode("utf-8", errors="ignore")

    def json(self):
        return json.loads(self.text)

_JSON_MOD = json


class _RequestsCompat:
    """requests 미설치 환경에서도 urllib 기반으로 GET/POST/PUT을 제공하는 호환 래퍼"""

    @staticmethod
    def _validate_http_url(url):
        raw = str(url or "").strip()
        parsed = urllib.parse.urlsplit(raw)
        if parsed.scheme.lower() not in ("http", "https") or not parsed.netloc:
            raise ValueError(f"Unsupported URL scheme for HTTP request: {parsed.scheme!r}")
        return raw

    @staticmethod
    def _apply_auth(headers, auth):
        if auth and isinstance(auth, (tuple, list)) and len(auth) == 2:
            raw = f"{auth[0]}:{auth[1]}".encode("utf-8")
            headers["Authorization"] = f"Basic {base64.b64encode(raw).decode('ascii')}"

    @staticmethod
    def get(url, params=None, headers=None, auth=None, timeout=5, **kwargs):
        url = _RequestsCompat._validate_http_url(url)
        headers = dict(headers or {})
        headers.setdefault("User-Agent", "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36")
        _RequestsCompat._apply_auth(headers, auth)
        if params:
            query = urllib.parse.urlencode(params)
            url = f"{url}?{query}" if "?" not in url else f"{url}&{query}"
        req = urllib.request.Request(url, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return _RequestsResponse(resp.status, resp.read())
        except urllib.error.HTTPError as e:
            return _RequestsResponse(e.code, e.read())
        except Exception:
            return _RequestsResponse(500, b"{}")

    @staticmethod
    def post(url, data=None, json_data=None, json=None, headers=None, auth=None, timeout=5, **kwargs):
        url = _RequestsCompat._validate_http_url(url)
        headers = dict(headers or {})
        headers.setdefault("User-Agent", "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36")
        _RequestsCompat._apply_auth(headers, auth)
        body = None
        j_data = json if json is not None else json_data
        if j_data is not None:
            body = _JSON_MOD.dumps(j_data).encode("utf-8")
            headers["Content-Type"] = "application/json"
        elif data is not None:
            if isinstance(data, dict):
                body = urllib.parse.urlencode(data).encode("utf-8")
                if "Content-Type" not in headers:
                    headers["Content-Type"] = "application/x-www-form-urlencoded"
            elif isinstance(data, str):
                body = data.encode("utf-8")
            else:
                body = data
        req = urllib.request.Request(url, data=body, headers=headers, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return _RequestsResponse(resp.status, resp.read())
        except urllib.error.HTTPError as e:
            return _RequestsResponse(e.code, e.read())
        except Exception:
            return _RequestsResponse(500, b"{}")

    @staticmethod
    def put(url, data=None, json_data=None, json=None, headers=None, auth=None, timeout=5, **kwargs):
        url = _RequestsCompat._validate_http_url(url)
        headers = dict(headers or {})
        headers.setdefault("User-Agent", "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36")
        _RequestsCompat._apply_auth(headers, auth)
        body = None
        j_data = json if json is not None else json_data
        if j_data is not None:
            body = _JSON_MOD.dumps(j_data).encode("utf-8")
            headers["Content-Type"] = "application/json"
        elif data is not None:
            if isinstance(data, dict):
                body = urllib.parse.urlencode(data).encode("utf-8")
                if "Content-Type" not in headers:
                    headers["Content-Type"] = "application/x-www-form-urlencoded"
            elif isinstance(data, str):
                body = data.encode("utf-8")
            else:
                body = data
        req = urllib.request.Request(url, data=body, headers=headers, method="PUT")
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return _RequestsResponse(resp.status, resp.read())
        except urllib.error.HTTPError as e:
            return _RequestsResponse(e.code, e.read())
        except Exception:
            return _RequestsResponse(500, b"{}")

try:
    import requests as _real_requests
    from requests.adapters import HTTPAdapter as _RequestsHTTPAdapter

    class _PooledRequestsProxy:
        """스레드별 requests.Session 커넥션 풀을 자동 재사용해 TCP/TLS 연결 오버헤드를 줄이는 프록시"""
        def __init__(self, mod):
            self._mod = mod
            self._local = threading.local()

        def _session(self):
            sess = getattr(self._local, "session", None)
            if sess is None:
                sess = self._mod.Session()
                adapter = _RequestsHTTPAdapter(pool_connections=16, pool_maxsize=32)
                sess.mount("https://", adapter)
                sess.mount("http://", adapter)
                self._local.session = sess
            return sess

        def get(self, url, **kwargs):
            return self._session().get(url, **kwargs)

        def post(self, url, **kwargs):
            return self._session().post(url, **kwargs)

        def put(self, url, **kwargs):
            return self._session().put(url, **kwargs)

        def delete(self, url, **kwargs):
            return self._session().delete(url, **kwargs)

        def head(self, url, **kwargs):
            return self._session().head(url, **kwargs)

        def patch(self, url, **kwargs):
            return self._session().patch(url, **kwargs)

        def request(self, method, url, **kwargs):
            return self._session().request(method, url, **kwargs)

        def __getattr__(self, name):
            return getattr(self._mod, name)

    requests = _PooledRequestsProxy(_real_requests)
except ImportError:
    requests = _RequestsCompat()
try:
    import discord
    from discord import app_commands
except ImportError:
    class _StubView:
        __view_children_items__: dict = {}
        def __init_subclass__(cls, **kwargs):
            super().__init_subclass__()
    class _StubModal:
        def __init_subclass__(cls, **kwargs):
            super().__init_subclass__()
    class _StubUI:
        View = _StubView
        LayoutView = _StubView
        Modal = _StubModal
        Item = object
        Button = object
        Select = object
        UserSelect = object
        RoleSelect = object
        ChannelSelect = object
        MentionableSelect = object
        TextInput = object
        ActionRow = object
        Container = object
        Section = object
        TextDisplay = object
        Separator = object
        Thumbnail = object
        MediaGallery = object
        File = object
    class _StubUtils:
        MISSING = object()
    class _StubButtonStyle:
        primary = 1
        secondary = 2
        success = 3
        danger = 4
        link = 5
    class _StubDiscord:
        ui = _StubUI()
        utils = _StubUtils()
        ButtonStyle = _StubButtonStyle()
        InteractionResponded = Exception
        HTTPException = Exception
        NotFound = Exception
        Forbidden = Exception
        DiscordException = Exception
    discord = _StubDiscord()  # type: ignore
    app_commands = None  # type: ignore
try:
    import yt_dlp
except ImportError:
    yt_dlp = None

# ==========================================
# ==========================================
# 1. 환경 변수 (.env) 자동 로더 및 보안 설정
# ==========================================
_FOUND_ENV_FILES = []
_PARSED_ENV_KEYS = []


def _load_env_file():
    """
    로컬, GCP VM, Render, 도커 등 어떤 환경에서도 .env 파일을 자동으로 감지하여
    빈 환경변수 덮어쓰기, UTF-8 BOM(\ufeff) 정규화, 다중 토큰 별칭을 지원하도록 환경변수에 주입합니다.
    """
    global _FOUND_ENV_FILES, _PARSED_ENV_KEYS
    _FOUND_ENV_FILES = []
    _PARSED_ENV_KEYS = []

    # 1. python-dotenv 가 있으면 override=True 로 1차 시도
    try:
        from dotenv import load_dotenv
        load_dotenv(override=True)
    except ImportError:
        pass

    # 2. 광범위한 디렉토리 및 파일 이름 탐색
    candidate_dirs = [
        os.getcwd(),
        os.path.dirname(os.path.abspath(__file__)),
        os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."),
        os.path.expanduser("~"),
        os.path.expanduser("~/norosi"),
        os.path.expanduser("~/alyagsosiji/norosi"),
        "/home/ubuntu/norosi",
        "/home/ubuntu",
        "/home/antigravity/norosi",
        "/home/antigravity/alyagsosiji/norosi",
        "/home/debian/norosi",
        "/root/norosi"
    ]
    # 사용자 정의 환경변수 경로가 있다면 최우선 포함
    custom_env = os.environ.get("ENV_FILE") or os.environ.get("DOTENV_PATH")
    if custom_env:
        candidate_dirs.insert(0, os.path.dirname(os.path.abspath(custom_env)))

    candidate_files = [".env", ".env.local", ".env.production", ".env.txt", "deploy/.env"]

    seen_paths = set()
    for c_dir in candidate_dirs:
        if not c_dir or not os.path.isdir(c_dir):
            continue
        for c_file in candidate_files:
            env_path = os.path.normpath(os.path.join(c_dir, c_file))
            if env_path in seen_paths:
                continue
            seen_paths.add(env_path)

            if os.path.isfile(env_path):
                _FOUND_ENV_FILES.append(env_path)
                try:
                    # UTF-8 with BOM 자동 제거 (utf-8-sig)
                    with open(env_path, "r", encoding="utf-8-sig") as f:
                        for line in f:
                            line = line.strip()
                            if not line or line.startswith("#"):
                                continue
                            if line.startswith("export "):
                                line = line[7:].strip()
                            if "=" not in line:
                                continue
                            k, v = line.split("=", 1)
                            k = k.strip().lstrip("\ufeff")
                            # 주석 및 따옴표 제거
                            v = v.strip()
                            if (v.startswith('"') and v.endswith('"')) or (v.startswith("'") and v.endswith("'")):
                                v = v[1:-1].strip()
                            else:
                                # 인라인 주석 제거 (따옴표 밖의 #)
                                if " #" in v:
                                    v = v.split(" #", 1)[0].strip()

                            if k:
                                _PARSED_ENV_KEYS.append(k)
                                curr = os.environ.get(k, "")
                                # 환경변수가 없거나, 빈 문자열이거나, .env에 실질적인 값이 들어있다면 우선 주입
                                if v or not curr.strip():
                                    os.environ[k] = v
                except Exception:
                    pass

def get_token() -> str:
    """다양한 환경변수 이름(DISCORD_TOKEN, BOT_TOKEN 등)에서 유효한 디스코드 토큰을 추출합니다."""
    candidates = ["DISCORD_TOKEN", "BOT_TOKEN", "DISCORD_BOT_TOKEN", "TOKEN", "DISCORD_APP_TOKEN"]
    for key in candidates:
        val = os.getenv(key, "").strip().strip('"').strip("'")
        if val and val != "여기에_디스코드_봇_토큰_입력":
            return val
    # 아직도 없으면 _load_env_file() 재실행 후 재확인
    _load_env_file()
    for key in candidates:
        val = os.getenv(key, "").strip().strip('"').strip("'")
        if val and val != "여기에_디스코드_봇_토큰_입력":
            return val
    return ""

def get_env_diagnostics() -> dict:
    """토큰 미설정 등 문제 발생 시 원인 분석을 위한 상세 진단 정보를 반환합니다."""
    token = get_token()
    token_status = "OK" if token else "MISSING"
    masked_token = f"{token[:4]}...{token[-4:]} (길이: {len(token)})" if token else "None"
    return {
        "token_status": token_status,
        "masked_token": masked_token,
        "found_env_files": list(set(_FOUND_ENV_FILES)),
        "parsed_keys": sorted(list(set(_PARSED_ENV_KEYS))),
        "cwd": os.getcwd(),
        "script_dir": os.path.dirname(os.path.abspath(__file__)),
    }

_load_env_file()

# 실제 키 값을 코드에서 완전히 비워둡니다 (.env에서만 로드)
TOKEN = get_token()
PORT = int(os.getenv("PORT", "10000") or "10000")
BOT_OWNER_ID = int(os.getenv("BOT_OWNER_ID", "0") or "0")
_RUNTIME_OWNER_IDS: set[int] = {BOT_OWNER_ID} if BOT_OWNER_ID > 0 else set()
for _raw_oid in (os.getenv("BOT_OWNER_IDS", "") or "").split(","):
    if _raw_oid.strip().isdigit() and int(_raw_oid.strip()) > 0:
        _RUNTIME_OWNER_IDS.add(int(_raw_oid.strip()))
if not BOT_OWNER_ID and _RUNTIME_OWNER_IDS:
    BOT_OWNER_ID = next(iter(_RUNTIME_OWNER_IDS))


def register_bot_owner_ids(*uids: Any) -> None:
    """런타임에 감지된 봇 소유자 ID(Discord 애플리케이션/팀 소유자 포함)를 전역 소유자 캐시에 등록합니다."""
    global BOT_OWNER_ID
    for raw in uids:
        try:
            val = int(str(raw).strip())
            if val > 0:
                _RUNTIME_OWNER_IDS.add(val)
                if not BOT_OWNER_ID:
                    BOT_OWNER_ID = val
        except Exception:
            pass


def is_bot_owner_id(user_id: Any) -> bool:
    """주어진 유저 ID가 봇 주인(BOT_OWNER_ID, BOT_OWNER_IDS 또는 런타임 등록 소유자)인지 동기적으로 판별합니다."""
    if not user_id:
        return False
    try:
        uid = int(str(user_id).strip())
    except Exception:
        return False
    if uid <= 0:
        return False
    if BOT_OWNER_ID and uid == int(BOT_OWNER_ID):
        return True
    if uid in _RUNTIME_OWNER_IDS:
        return True
    extra = os.getenv("BOT_OWNER_IDS", "")
    if extra:
        for part in extra.split(","):
            if part.strip().isdigit() and int(part.strip()) == uid:
                _RUNTIME_OWNER_IDS.add(uid)
                return True
    return False


async def is_bot_owner_interaction(interaction: discord.Interaction) -> bool:
    """인터랙션 호출자가 봇 주인인지 판별하고, 맞다면 런타임 소유자 캐시에 등록합니다."""
    user = getattr(interaction, "user", None)
    uid = getattr(user, "id", 0) or 0
    if not uid:
        return False
    if is_bot_owner_id(uid):
        return True
    client = getattr(interaction, "client", None)
    if client is not None:
        checker = getattr(client, "is_bot_owner_user", None)
        if callable(checker):
            try:
                if await checker(user):
                    register_bot_owner_ids(uid)
                    return True
            except Exception:
                pass
            return False
        is_owner_fn = getattr(client, "is_owner", None)
        if callable(is_owner_fn):
            try:
                if await is_owner_fn(user):
                    register_bot_owner_ids(uid)
                    return True
            except Exception:
                pass
    return False


def build_maintenance_block_message(maint: Optional[dict[str, Any]] = None) -> str:
    """점검 모드 중 일반 이용자에게 안내할 공통 차단 메시지를 생성합니다."""
    m = maint if isinstance(maint, dict) else get_maintenance_mode()
    return (
        "🚧 **현재 봇 점검 및 테스트 중입니다.**\n"
        f"• **사유:** `{m.get('reason', '시스템 점검 및 업데이트')}`\n"
        f"• **예상 완료:** `{m.get('eta', '잠시 후')}`\n"
        "-# 점검 시간 동안에는 봇 소유자만 테스트 명령어를 사용할 수 있습니다. 점검 완료 후 다시 이용해 주세요!"
    )

# 🔥 Firebase Realtime Database 설정 (.env)
# 권장: FIREBASE_CREDENTIALS (서비스 계정 JSON 경로 또는 JSON 문자열)
# 호환: FIREBASE_SECRET (레거시 데이터베이스 비밀번호)
FIREBASE_DB_URL = os.getenv("FIREBASE_DB_URL", "").strip().rstrip("/")
FIREBASE_SECRET = os.getenv("FIREBASE_SECRET", "").strip()
FIREBASE_CREDENTIALS = (
    os.getenv("FIREBASE_CREDENTIALS")
    or os.getenv("GOOGLE_APPLICATION_CREDENTIALS")
    or ""
).strip()

# 🎵 Spotify API 키 설정 (.env — SPOTIPY_* 우선, SPOTIFY_* 호환)
SPOTIPY_CLIENT_ID = (os.getenv("SPOTIPY_CLIENT_ID") or os.getenv("SPOTIFY_CLIENT_ID") or "").strip()
SPOTIPY_CLIENT_SECRET = (os.getenv("SPOTIPY_CLIENT_SECRET") or os.getenv("SPOTIFY_CLIENT_SECRET") or "").strip()

_SECRET_REDACT_PATTERNS = [
    re.compile(r"([?&](?:auth|access_token)=)[^&\s'\"<>]+", re.IGNORECASE),
    re.compile(r"(https?://[^/\s:@]+:)[^@/\s]+(@)", re.IGNORECASE),
    re.compile(r"(Bearer\s+)[A-Za-z0-9._\-]+", re.IGNORECASE),
    re.compile(r"\b([MN][A-Za-z\d]{23,}\.[\w-]{6}\.[\w-]{27,})\b"),
    re.compile(r"\b(gsk_[A-Za-z0-9]{20,})\b"),
    re.compile(r"\b(AIza[0-9A-Za-z\-_]{30,})\b"),
]


def redact_secrets(text: str) -> str:
    """로그나 에러 메시지에 포함될 수 있는 민감 토큰/시크릿을 마스킹합니다."""
    if not text:
        return ""
    out = str(text)
    if FIREBASE_SECRET and len(FIREBASE_SECRET) >= 6:
        out = out.replace(FIREBASE_SECRET, "***REDACTED***")
    fb_oauth = globals().get("_FIREBASE_OAUTH_TOKEN")
    if isinstance(fb_oauth, str) and len(fb_oauth) >= 12:
        out = out.replace(fb_oauth, "***REDACTED***")
    if TOKEN and len(TOKEN) >= 8:
        out = out.replace(TOKEN, "***REDACTED_TOKEN***")
    if SPOTIPY_CLIENT_SECRET and len(SPOTIPY_CLIENT_SECRET) >= 6:
        out = out.replace(SPOTIPY_CLIENT_SECRET, "***REDACTED***")
    for env_name in (
        "GITHUB_WEBHOOK_SECRET",
        "SIGNING_KEY",
        "EMOTE_CDN_SIGNING_KEY",
        "OWNER_DASHBOARD_TOKEN",
        "YTDLP_COOKIES_B64",
        "YTDLP_PO_TOKEN",
        "YTDLP_PROXY",
    ):
        sec_val = (os.getenv(env_name) or "").strip()
        if sec_val and len(sec_val) >= 6:
            out = out.replace(sec_val, "***REDACTED***")
    if isinstance(_DATA_CACHE, dict):
        db_sig = str((_DATA_CACHE.get("settings") or {}).get("emote_cdn_signing_key") or "").strip()
        if db_sig and len(db_sig) >= 6:
            out = out.replace(db_sig, "***REDACTED***")
    out = _SECRET_REDACT_PATTERNS[0].sub(r"\1***REDACTED***", out)
    out = _SECRET_REDACT_PATTERNS[1].sub(r"\1***REDACTED***\2", out)
    out = _SECRET_REDACT_PATTERNS[2].sub(r"\1***REDACTED***", out)
    for pat in _SECRET_REDACT_PATTERNS[3:]:
        out = pat.sub("***REDACTED_KEY***", out)
    return out


DISCORD_PERM_KO_MAP: dict[str, str] = {
    "administrator": "관리자",
    "manage_guild": "서버 관리",
    "manage_channels": "채널 관리",
    "manage_roles": "역할 관리",
    "manage_messages": "메시지 관리",
    "manage_webhooks": "웹훅 관리",
    "manage_nicknames": "별명 관리",
    "manage_threads": "스레드 관리",
    "manage_expressions": "이모지·스티커 관리",
    "manage_emojis": "이모지·스티커 관리",
    "manage_emojis_and_stickers": "이모지·스티커 관리",
    "manage_events": "이벤트 관리",
    "kick_members": "멤버 추방",
    "ban_members": "멤버 차단",
    "moderate_members": "멤버 타임아웃",
    "view_audit_log": "감사 로그 보기",
    "view_channel": "채널 보기",
    "send_messages": "메시지 보내기",
    "send_messages_in_threads": "스레드에서 메시지 보내기",
    "embed_links": "링크 임베드",
    "attach_files": "파일 첨부",
    "read_message_history": "메시지 기록 보기",
    "add_reactions": "반응 추가",
    "mention_everyone": "@everyone 멘션",
    "connect": "음성 연결",
    "speak": "말하기",
    "mute_members": "멤버 마이크 끄기",
    "deafen_members": "멤버 헤드셋 끄기",
    "move_members": "멤버 이동",
    "create_instant_invite": "초대 코드 만들기",
}


def format_missing_permissions_ko(perms: Any) -> str:
    """디스코드 권한 키 목록을 읽기 쉬운 한국어 권한명 문자열로 변환합니다."""
    if not perms:
        return "필요한 권한"
    labels: list[str] = []
    seen: set[str] = set()
    for p in perms:
        key = str(p or "").strip()
        if not key:
            continue
        ko = DISCORD_PERM_KO_MAP.get(key, key)
        if ko not in seen:
            seen.add(ko)
            labels.append(f"`{ko}`")
    return ", ".join(labels) if labels else "필요한 권한"


def format_user_error(error: Exception, action: str = "") -> str:
    """예외를 시크릿이 마스킹된 친절하고 행동 가능한 한국어 안내 메시지로 변환합니다."""
    prefix = f"**{action}** " if action else ""
    if isinstance(error, discord.Forbidden):
        return (
            f"❌ {prefix}봇에 필요한 채널/서버 권한이 부족해요.\n"
            "-# 서버 관리자에게 봇 권한(메시지·임베드·역할·웹훅 관리 등)을 확인해 달라고 요청해 주세요."
        )
    if isinstance(error, discord.NotFound):
        return (
            f"⌛ {prefix}대상을 찾을 수 없거나 요청 유효 시간이 지났어요.\n"
            "-# 화면을 새로 열거나 잠시 후 다시 시도해 주세요."
        )
    if isinstance(error, discord.HTTPException):
        if getattr(error, "status", None) == 429:
            return (
                f"⏳ {prefix}요청이 잠시 몰려 제한(Rate Limit)이 걸렸어요.\n"
                "-# 2~3초 뒤에 다시 시도해 주세요."
            )
        return (
            f"⚠️ {prefix}디스코드 서버와 통신 중 일시적인 오류가 발생했어요.\n"
            "-# 잠시 후 다시 시도해 주세요."
        )
    if isinstance(error, (asyncio.TimeoutError, TimeoutError)):
        return (
            f"⌛ {prefix}응답 대기 시간이 초과되었어요.\n"
            "-# 네트워크 상태를 확인한 뒤 잠시 후 다시 시도해 주세요."
        )
    if isinstance(error, ValueError):
        raw_val = redact_secrets(str(error)).strip()
        if raw_val and len(raw_val) <= 140 and any("\uac00" <= ch <= "\ud7a3" for ch in raw_val):
            first_line = raw_val.splitlines()[0][:140]
            return f"⚠️ {prefix}{first_line}"
        return f"⚠️ {prefix}입력 형식을 확인한 뒤 다시 시도해 주세요."
    raw_msg = redact_secrets(str(error)).strip()
    safe_err = raw_msg.splitlines()[0][:140] if raw_msg else type(error).__name__
    return (
        f"⚠️ {prefix}처리 중 일시적인 오류가 발생했어요.\n"
        f"-# 잠시 후 다시 시도해 주세요. (`{safe_err}`)"
    )


_ALLOWED_MUSIC_DOMAINS = (
    "youtube.com",
    "www.youtube.com",
    "m.youtube.com",
    "music.youtube.com",
    "youtu.be",
    "spotify.com",
    "open.spotify.com",
    "soundcloud.com",
    "www.soundcloud.com",
    "m.soundcloud.com",
    "on.soundcloud.com",
)


def is_allowed_music_url(url: str) -> bool:
    """외부 미디어 추출기(yt-dlp 등)에 전달하기 전 허용된 음악 플랫폼 도메인인지 검증합니다."""
    if not isinstance(url, str):
        return False
    raw = url.strip()
    if not (raw.startswith("http://") or raw.startswith("https://")):
        return False
    try:
        parsed = urllib.parse.urlparse(raw)
        host = (parsed.hostname or "").lower().rstrip(".")
        if not host:
            return False
        return any(host == d or host.endswith("." + d) for d in _ALLOWED_MUSIC_DOMAINS)
    except Exception:
        return False


def is_safe_external_url(url: str) -> bool:
    """SSRF 방지용: 루프백, 사설망, 링크로컬(클라우드 메타데이터 169.254.169.254 등) IP로의 요청을 차단합니다."""
    if not isinstance(url, str):
        return False
    raw = url.strip()
    if not (raw.startswith("http://") or raw.startswith("https://")):
        return False
    try:
        parsed = urllib.parse.urlparse(raw)
        host = (parsed.hostname or "").lower().rstrip(".")
        if (
            not host
            or host in ("localhost", "localhost.localdomain", "metadata.google.internal", "metadata")
            or host.endswith((".local", ".internal"))
        ):
            return False
        infos = socket.getaddrinfo(host, parsed.port or (443 if parsed.scheme == "https" else 80), proto=socket.IPPROTO_TCP)
        if not infos:
            return False
        for info in infos:
            ip_str = info[4][0]
            ip_obj = ipaddress.ip_address(ip_str)
            candidates = (ip_obj, ip_obj.ipv4_mapped) if getattr(ip_obj, "ipv4_mapped", None) is not None else (ip_obj,)
            for candidate in candidates:
                if (
                    not candidate.is_global
                    or candidate.is_loopback
                    or candidate.is_private
                    or candidate.is_link_local
                    or candidate.is_multicast
                    or candidate.is_reserved
                    or candidate.is_unspecified
                ):
                    return False
        return True
    except Exception:
        return False


_BACKGROUND_TASKS: set[asyncio.Task] = set()


def spawn_background_task(coro: Any, *, name: Optional[str] = None) -> Optional[asyncio.Task]:
    """asyncio.create_task 참조를 안전하게 추적하여 GC 중단 및 미처리 예외 소실을 방지합니다."""
    try:
        loop = asyncio.get_running_loop()
    except RuntimeError:
        try:
            coro.close()
        except Exception:
            pass
        return None
    task = loop.create_task(coro, name=name) if name else loop.create_task(coro)
    _BACKGROUND_TASKS.add(task)

    def _on_done(t: asyncio.Task) -> None:
        _BACKGROUND_TASKS.discard(t)
        if t.cancelled():
            return
        try:
            exc = t.exception()
            if exc is not None:
                t_name = t.get_name() if hasattr(t, "get_name") else (name or "bg_task")
                print(f"⚠️ [백그라운드 태스크 예외] {t_name}: {type(exc).__name__}: {exc}", flush=True)
        except Exception:
            pass

    task.add_done_callback(_on_done)
    return task


KST = datetime.timezone(datetime.timedelta(hours=9))
DATA_FILE = "ddays_data.json"
PROSEKA_CACHE_FILE = "proseka_kr_cache.json"
PROSEKA_COSTUMES_CACHE_FILE = "proseka_costumes_cache.json"
COSTUME_PURCHASE_PRICE = 300  # 다른 캐릭터에게 의상 제작/구매 시 소모되는 크리스탈
MALE_CHAR_IDS = {11, 12, 13, 16, 23, 26}
RANDOM_KEYWORDS = ["pop", "lofi", "k-pop", "indie", "jazz", "r&b", "piano", "acoustic", "chill", "synthwave", "rock"]

# 실행 중인 뽀모도로 및 하드코어 스터디 타이머 태스크 관리용 딕셔너리
ACTIVE_POMODORO_TASKS = {}
ACTIVE_HARDCORE_STUDY_TASKS = {}

# 중복 카드 크리스탈 변환 단가 (원본 1장 제외 초과분 1장당 지급 크리스탈) 및 일일 상한
DUPLICATE_CRYSTAL_RATES = {
    "rarity_4": 80,
    "rarity_birthday": 50,
    "rarity_3": 20,
    "rarity_2": 4,
    "rarity_1": 3
}
DUPLICATE_CONVERT_DAILY_CRYSTAL_CAP = 600

# 월간 출석 개근 보상 마일스톤 (이번 달 해당 출석일 달성 시 추가 크리스탈 즉시 지급)
ATTENDANCE_MILESTONES = [
    {"days": 7, "reward": 300, "title": "7일 주간 단골", "emoji": "🥉"},
    {"days": 14, "reward": 500, "title": "14일 격주 성실", "emoji": "🥈"},
    {"days": 21, "reward": 1000, "title": "21일 3주 마스터", "emoji": "🥇"},
    {"days": 28, "reward": 2000, "title": "이번 달 개근왕", "emoji": "👑"}
]

# 인메모리 데이터 캐시 & 스레드 안전 락 (출석 초기화 방지 및 자동완성 0ms 즉시 응답용)
_DATA_LOCK = threading.RLock()
_DATA_CACHE = None
_FIREBASE_DISABLED_UNTIL = 0.0
_FIREBASE_SYNC_LOCK = threading.Lock()
_FIREBASE_PENDING_SYNC = None
_FIREBASE_WORKER_RUNNING = False

# 일러스트 바이트 & 성공 URL LRU 캐시 (응답 지연 및 타임아웃 방지용)
_IMAGE_BYTES_CACHE = OrderedDict()
_IMAGE_CACHE_LOCK = threading.Lock()
_THUMB_BYTES_CACHE = OrderedDict()
_THUMB_CACHE_LOCK = threading.Lock()
_ASSET_URL_CACHE = OrderedDict()
_FONT_CACHE = {}
_FONT_CACHE_LOCK = threading.Lock()
_THREAD_LOCAL_HTTP = threading.local()
MAX_IMAGE_CACHE_SIZE = 80
MAX_THUMB_CACHE_SIZE = 240
MAX_ASSET_URL_CACHE_SIZE = 2000
MAX_COOLDOWN_CACHE_SIZE = 2000


def get_today_str():
    """한국 표준시(KST) 자정(00:00) 기준으로 바뀌는 오늘 날짜 문자열 반환"""
    return datetime.datetime.now(KST).strftime("%Y-%m-%d")


def get_yesterday_str():
    return (datetime.datetime.now(KST).date() - datetime.timedelta(days=1)).strftime("%Y-%m-%d")


def get_now_datetime_str():
    return datetime.datetime.now(KST).strftime("%Y-%m-%d %H:%M:%S")


async def safe_defer(interaction: discord.Interaction, ephemeral: bool = False, thinking: Optional[bool] = None) -> bool:
    """
    디스코드 응답 지연(defer) 중복 호출 예외(InteractionResponded, 40060) 및 3초 타임아웃(10062)을 안전하게 방어하는 헬퍼.
    슬래시 명령어에서 바로 열린 모달(interaction.message is None)의 경우 DEFERRED_UPDATE_MESSAGE(Type 6)가
    400 오류를 유발하므로 자동으로 thinking=True(Type 5)로 전환합니다.
    반환값: 유효한 인터랙션이면 True, 이미 만료된 인터랙션(10062)이면 False.
    """
    if not interaction:
        return False
    if getattr(interaction, "_norosi_expired_10062", False):
        return False
    if getattr(interaction, "response", None) and interaction.response.is_done():
        return True
    if getattr(interaction, "response", None) and not interaction.response.is_done():
        is_modal_without_msg = (
            getattr(interaction, "type", None) == discord.InteractionType.modal_submit
            and getattr(interaction, "message", None) is None
        )
        eff_thinking = True if (thinking is None and is_modal_without_msg) else thinking
        try:
            if eff_thinking is not None:
                await interaction.response.defer(ephemeral=ephemeral, thinking=eff_thinking)
            else:
                await interaction.response.defer(ephemeral=ephemeral)
            return True
        except (discord.InteractionResponded, discord.HTTPException) as e:
            err_code = getattr(e, "code", None)
            if isinstance(e, discord.InteractionResponded) or err_code == 40060:
                return True
            if err_code == 10062:
                # 디스코드 게이트웨이/네트워크 지연으로 3초 토큰이 이미 만료된 경우:
                # 컴포넌트 인터랙션(버튼/드롭다운)은 이후 safe_edit_response의 message.edit 폴백으로
                # 화면 갱신이 정상 처리되므로 경고 로그 스팸 없이 만료 플래그만 기록합니다.
                try:
                    interaction._norosi_expired_10062 = True
                except Exception:
                    pass
                return False
            if isinstance(e, discord.HTTPException):
                if eff_thinking is None and getattr(interaction, "type", None) == discord.InteractionType.modal_submit:
                    try:
                        await interaction.response.defer(ephemeral=ephemeral, thinking=True)
                        return True
                    except Exception:
                        pass
                print(f"⚠️ [safe_defer HTTP 예외] {e}", flush=True)
                return False
        except Exception:
            return False
    return True


# Discord 2026 API 최신 기본값 상수
DISCORD_DEFAULT_UPLOAD_LIMIT_BYTES = 20 * 1024 * 1024  # 20 MiB (2026 기본 업로드 한도 상향 반영)
DISCORD_CHANNEL_OBFUSCATED_FLAG = 1 << 17  # CHANNEL_OBFUSCATED ("___hidden___")

# Discord Components V2 Modal Color Picker(type 28) 제어 플래그 & 일시 쿨다운
_V2_COLOR_PICKER_API_ENABLED = True
_V2_COLOR_PICKER_DISABLED_UNTIL = 0.0


def _is_v2_color_picker_enabled() -> bool:
    if not _V2_COLOR_PICKER_API_ENABLED:
        return False
    if _V2_COLOR_PICKER_DISABLED_UNTIL > 0.0 and time.monotonic() < _V2_COLOR_PICKER_DISABLED_UNTIL:
        return False
    return True


def _is_v2_color_picker_rejection_error(err: Any) -> bool:
    if err is None:
        return False
    status = getattr(err, "status", None)
    code = getattr(err, "code", None)
    if status != 400 and code != 50035:
        return False
    txt = str(err).lower()
    if "color_picker" in txt or "color picker" in txt:
        return True
    if "28" in txt and ("component" in txt or "type" in txt or "invalid" in txt):
        return True
    if "not a valid component" in txt or "unknown component" in txt:
        return True
    if ".type" in txt and ("value must be one of" in txt or "must be one of" in txt):
        return True
    return False


def is_obfuscated_channel(ch: Any) -> bool:
    """Discord Channel Obfuscation(VIEW_CHANNEL 미보유 비공개 채널 난독화) 대상 여부를 판별합니다."""
    if ch is None:
        return False
    if getattr(ch, "name", None) == "___hidden___":
        return True
    flags_obj = getattr(ch, "flags", None)
    flag_val = getattr(flags_obj, "value", flags_obj)
    if isinstance(flag_val, int) and (flag_val & DISCORD_CHANNEL_OBFUSCATED_FLAG):
        return True
    return False


def format_channel_display_name(ch: Any, *, fallback: str = "비공개 채널") -> str:
    """난독화된 비공개 채널('___hidden___')은 안전한 한국어 표기로 마스킹합니다."""
    if ch is None:
        return fallback
    if is_obfuscated_channel(ch):
        return f"🔒 {fallback}"
    nm = getattr(ch, "name", None)
    if nm and str(nm).strip():
        return str(nm).strip()
    return fallback


def user_installable_command(cmd: Any) -> Any:
    """개인/DM/타 서버에서도 동작 가능한 User-Installable 슬래시 명령 컨텍스트를 부여합니다."""
    try:
        from discord import app_commands as _ac
        cmd = _ac.allowed_installs(guilds=True, users=True)(cmd)
        cmd = _ac.allowed_contexts(guilds=True, dms=True, private_channels=True)(cmd)
    except Exception:
        pass
    return cmd


def _parse_hex_color_str(raw: Any) -> Optional[str]:
    if raw is None:
        return None
    if isinstance(raw, int) and not isinstance(raw, bool):
        return f"#{raw & 0xFFFFFF:06X}"
    s = str(raw).strip().lstrip("#")
    if len(s) == 3 and all(c in "0123456789abcdefABCDEF" for c in s):
        s = "".join(c * 2 for c in s)
    if len(s) == 6 and all(c in "0123456789abcdefABCDEF" for c in s):
        return f"#{s.upper()}"
    return None


def parse_color_picker_hex(interaction: Any, custom_id: str, fallback_text: str = "") -> Optional[str]:
    """Modal 제출 페이로드의 Color Picker(type 28) RGB 정수값(0 포함)을 '#RRGGBB'로 파싱합니다."""
    data = getattr(interaction, "data", None) if interaction is not None else None
    raw_comps = data.get("components") if isinstance(data, dict) else None
    target_cid = str(custom_id or "").strip()

    def _walk(nodes: Any) -> Optional[int]:
        if not isinstance(nodes, list):
            return None
        for node in nodes:
            if not isinstance(node, dict):
                continue
            ntype = node.get("type")
            if ntype == 28 and (not target_cid or str(node.get("custom_id") or "") == target_cid):
                val = node.get("value")
                if isinstance(val, int) and not isinstance(val, bool):
                    return val
            if ntype == 18 and isinstance(node.get("component"), dict):
                found = _walk([node["component"]])
                if found is not None:
                    return found
            if isinstance(node.get("components"), list):
                found = _walk(node["components"])
                if found is not None:
                    return found
        return None

    rgb_int = _walk(raw_comps)
    if rgb_int is not None:
        return f"#{rgb_int & 0xFFFFFF:06X}"
    return _parse_hex_color_str(fallback_text)


async def send_webhook_v2(
    webhook: Any,
    *,
    content: Any = None,
    embed: Any = None,
    embeds: Any = None,
    file: Any = None,
    files: Any = None,
    view: Any = None,
    silent: bool = False,
    collapsible_mode: Optional[str] = None,
    **wh_kwargs: Any,
) -> Any:
    """웹훅 메시지를 Discord Components V2(IS_COMPONENTS_V2)로 전송하고, HTTP 400/50035 시 V1으로 안전 폴백합니다."""
    v2_kw = build_v2_send_kwargs(
        content=content,
        embed=embed,
        embeds=embeds,
        view=view,
        file=file,
        files=files,
        silent=silent if silent else discord.utils.MISSING,
        collapsible_mode=collapsible_mode,
        **wh_kwargs,
    )
    out_view = v2_kw.get("view")
    try:
        sent = await webhook.send(**v2_kw)
        if out_view is not None and sent is not None:
            sync_v2_overflow_view_store(out_view, sent, state=getattr(webhook, "_state", None))
        return sent
    except discord.HTTPException as e:
        status = getattr(e, "status", None)
        code = getattr(e, "code", None)
        if status != 400 and code != 50035:
            raise
        if _fallback_flatten_view_collapsible(out_view, e):
            _rewind_v2_file_buffers(v2_kw)
            try:
                sent = await webhook.send(**v2_kw)
                _record_v2_collapsible_api_rejection(e)
                if out_view is not None and sent is not None:
                    sync_v2_overflow_view_store(out_view, sent, state=getattr(webhook, "_state", None))
                return sent
            except discord.HTTPException:
                pass
        # V2 자체가 웹훅에서 거부될 경우 V1으로 무손실 폴백 (SafeView의 V2 페이로드를 반드시 해제해 IS_COMPONENTS_V2 충돌 방지)
        v1_view = view if isinstance(view, SafeView) else None
        if v1_view is not None and hasattr(v1_view, "clear_v2_payload"):
            try:
                v1_view.clear_v2_payload()
            except Exception:
                pass
        v1_kw = build_v2_send_kwargs(
            content=content,
            embed=embed,
            embeds=embeds,
            view=v1_view,
            file=file,
            files=files,
            silent=silent if silent else discord.utils.MISSING,
            legacy_v1=True,
            **wh_kwargs,
        )
        _rewind_v2_file_buffers(v1_kw)
        return await webhook.send(**v1_kw)


async def safe_send_modal(interaction: discord.Interaction, modal: discord.ui.Modal) -> bool:
    """
    모달 전송 시 디스코드 3초 토큰 만료(10062) 및 중복 응답(40060/InteractionResponded) 예외를
    안전하게 방어하고, Color Picker(type 28) 미지원 HTTP 400/50035 시 TextInput으로 자동 폴백하는 공통 헬퍼.
    반환값: 모달이 정상 전송되었으면 True, 만료/중복 응답으로 무시되었으면 False.
    """
    global _V2_COLOR_PICKER_DISABLED_UNTIL
    if not interaction:
        return False
    if getattr(interaction, "_norosi_expired_10062", False):
        return False
    resp = getattr(interaction, "response", None)
    if resp is None:
        return False
    is_done_fn = getattr(resp, "is_done", None)
    if callable(is_done_fn) and is_done_fn() is True:
        return False
    try:
        await resp.send_modal(modal)
        return True
    except (discord.InteractionResponded, discord.HTTPException) as e:
        err_code = getattr(e, "code", None)
        modal_name = type(modal).__name__
        if isinstance(e, discord.InteractionResponded) or err_code == 40060:
            print(f"ℹ️ [중복 응답 모달 무시(40060)] {modal_name}: 이미 처리된 인터랙션입니다.", flush=True)
            return False
        if err_code == 10062:
            try:
                interaction._norosi_expired_10062 = True
            except Exception:
                pass
            print(f"ℹ️ [만료 인터랙션 모달 무시(10062)] {modal_name}: 디스코드 3초 응답 제한이 초과되었습니다.", flush=True)
            return False
        if (
            (getattr(e, "status", None) == 400 or err_code == 50035)
            and bool(getattr(modal, "_modal_color_pickers", None))
            and not getattr(modal, "_v2_color_picker_disabled", False)
        ):
            try:
                modal._v2_color_picker_disabled = True
                await resp.send_modal(modal)
                if _is_v2_color_picker_rejection_error(e):
                    _V2_COLOR_PICKER_DISABLED_UNTIL = time.monotonic() + 300.0
                return True
            except (discord.InteractionResponded, discord.HTTPException) as retry_err:
                if isinstance(retry_err, discord.InteractionResponded) or getattr(retry_err, "code", None) == 40060:
                    return False
                if getattr(retry_err, "code", None) == 10062:
                    return False
                raise
        raise


def is_layout_view(view: Any) -> bool:
    """discord.py Components V2 LayoutView(IS_COMPONENTS_V2) 여부를 판별합니다."""
    if view is None or view is discord.utils.MISSING:
        return False
    if isinstance(view, discord.ui.LayoutView):
        return True
    fn = getattr(view, "has_components_v2", None)
    if callable(fn):
        try:
            return bool(fn())
        except Exception:
            return False
    return False


def is_v2_message(msg: Any) -> bool:
    """메시지의 flags.components_v2(구형 테스트 별칭 is_components_v2 및 1<<15 비트 포함)가 활성화되었는지 판별합니다."""
    if msg is None:
        return False
    flags = getattr(msg, "flags", None)
    if flags is not None:
        cv2 = getattr(flags, "components_v2", None)
        icv2 = getattr(flags, "is_components_v2", None)
        if cv2 is True or icv2 is True:
            return True
        if cv2 is False or icv2 is False:
            return False
        fval = getattr(flags, "value", None)
        if isinstance(fval, int) and (fval & (1 << 15)):
            return True
    return False


def _extract_filenames_from_files(file: Any = None, files: Any = None, attachments: Any = None) -> list[str]:
    names: list[str] = []
    _MISSING = discord.utils.MISSING
    if file not in (None, _MISSING):
        fn = getattr(file, "filename", None)
        if fn:
            names.append(str(fn))
    if files not in (None, _MISSING):
        for f in files:
            fn = getattr(f, "filename", None)
            if fn:
                names.append(str(fn))
    if attachments not in (None, _MISSING):
        for a in attachments:
            fn = getattr(a, "filename", None)
            if fn:
                names.append(str(fn))
    return names


def build_v2_send_kwargs(
    *,
    content: Any = None,
    embed: Any = None,
    embeds: Any = None,
    view: Any = None,
    file: Any = None,
    files: Any = None,
    allowed_mentions: Any = None,
    ephemeral: Any = discord.utils.MISSING,
    wait: Any = discord.utils.MISSING,
    delete_after: Any = discord.utils.MISSING,
    reference: Any = discord.utils.MISSING,
    mention_author: Any = discord.utils.MISSING,
    silent: Any = discord.utils.MISSING,
    suppress_embeds: Any = discord.utils.MISSING,
    media_items: Optional[Sequence[dict]] = None,
    spoiler: bool = False,
    thumbnail_size: Optional[int] = None,
    collapsible_mode: Optional[str] = None,
    legacy_v1: bool = False,
    **extra: Any,
) -> dict[str, Any]:
    """메시지 전송 인자를 Discord Components V2 규격 kwargs 딕셔너리로 정규화합니다."""
    _MISSING = discord.utils.MISSING
    if isinstance(embed, str) and content is None:
        content = embed
        embed = None
    elif isinstance(content, discord.Embed) and embed is None:
        embed = content
        content = None

    safe_content = redact_secrets(content) if isinstance(content, str) else content
    emb_list: list[discord.Embed] = []
    if embeds not in (None, _MISSING):
        emb_list = [e for e in embeds if isinstance(e, discord.Embed)]
    elif embed not in (None, _MISSING) and isinstance(embed, discord.Embed):
        emb_list = [embed]

    kwargs: dict[str, Any] = dict(extra)
    if file not in (None, _MISSING):
        kwargs["file"] = file
    if files not in (None, _MISSING):
        kwargs["files"] = files
    if allowed_mentions not in (None, _MISSING):
        kwargs["allowed_mentions"] = allowed_mentions
    if ephemeral is not _MISSING:
        kwargs["ephemeral"] = ephemeral
    if wait is not _MISSING:
        kwargs["wait"] = wait
    if delete_after is not _MISSING:
        kwargs["delete_after"] = delete_after
    if reference not in (None, _MISSING):
        kwargs["reference"] = reference
    if mention_author is not _MISSING:
        kwargs["mention_author"] = mention_author
    if silent is not _MISSING:
        kwargs["silent"] = silent

    if legacy_v1:
        if embeds not in (None, _MISSING):
            kwargs["embeds"] = embeds
        elif embed not in (None, _MISSING):
            kwargs["embed"] = embed
        if safe_content is not None:
            kwargs["content"] = safe_content
        if view is not None:
            kwargs["view"] = view
        if suppress_embeds is not _MISSING:
            kwargs["suppress_embeds"] = suppress_embeds
        return kwargs

    file_names = _extract_filenames_from_files(file=file, files=files)
    is_v2_out = False

    if isinstance(view, SafeView) and (emb_list or safe_content is not None or file_names or media_items):
        if collapsible_mode is not None:
            view._v2_collapsible_mode = collapsible_mode
        view.bind_v2_payload(
            embeds=emb_list,
            content=safe_content,
            file_filenames=file_names,
            media_items=media_items,
            spoiler=spoiler,
            thumbnail_size=thumbnail_size,
        )
        kwargs["view"] = view
        is_v2_out = True
    elif is_layout_view(view):
        kwargs["view"] = view
        is_v2_out = True
    elif isinstance(view, SafeView) and getattr(view, "_v2_payload", None):
        kwargs["view"] = view
        is_v2_out = True
    elif view is None and (emb_list or media_items or spoiler):
        raw_comps = build_v2_components_from_payload(
            emb_list,
            content=safe_content,
            file_filenames=file_names,
            collapsible_mode=collapsible_mode or "auto",
            media_items=media_items,
            spoiler=spoiler,
            thumbnail_size=thumbnail_size,
        )
        kwargs["view"] = _V2EmbedCardView(raw_comps)
        is_v2_out = True
    else:
        if safe_content is not None:
            kwargs["content"] = safe_content
        if view is not None:
            kwargs["view"] = view
        if suppress_embeds is not _MISSING:
            kwargs["suppress_embeds"] = suppress_embeds

    if is_v2_out:
        kwargs.pop("suppress_embeds", None)
    return kwargs


def build_v2_edit_kwargs(
    *,
    content: Any = discord.utils.MISSING,
    embed: Any = discord.utils.MISSING,
    embeds: Any = discord.utils.MISSING,
    view: Any = discord.utils.MISSING,
    attachments: Any = discord.utils.MISSING,
    existing_msg: Any = None,
    synced_view: Any = None,
    media_items: Optional[Sequence[dict]] = None,
    spoiler: bool = False,
    thumbnail_size: Optional[int] = None,
    legacy_v1: bool = False,
    **extra: Any,
) -> dict[str, Any]:
    """메시지 수정 인자를 Discord Components V2 규격 kwargs 딕셔너리로 정규화합니다."""
    _MISSING = discord.utils.MISSING
    if isinstance(embed, str) and content is _MISSING:
        content = embed
        embed = _MISSING
    elif isinstance(content, discord.Embed) and embed is _MISSING:
        embed = content
        content = _MISSING

    kwargs: dict[str, Any] = dict(extra)
    if attachments is not _MISSING:
        kwargs["attachments"] = attachments

    if legacy_v1:
        if embeds is not _MISSING:
            kwargs["embeds"] = embeds
        elif embed is not _MISSING:
            kwargs["embed"] = embed
        if content is not _MISSING:
            kwargs["content"] = redact_secrets(content) if isinstance(content, str) else content
        if view is not _MISSING:
            kwargs["view"] = view
        return kwargs

    is_existing_v2 = is_v2_message(existing_msg)
    needs_v1_clear = (
        (existing_msg is not None)
        and (not is_existing_v2)
        and bool(getattr(existing_msg, "content", None) or getattr(existing_msg, "embeds", None))
    )

    emb_list: list[discord.Embed] = []
    has_embed_arg = (embeds is not _MISSING and bool(embeds)) or (embed is not _MISSING and isinstance(embed, discord.Embed))
    if embeds not in (_MISSING, None):
        emb_list = [e for e in embeds if isinstance(e, discord.Embed)]
    elif embed not in (_MISSING, None) and isinstance(embed, discord.Embed):
        emb_list = [embed]

    if content is _MISSING or content is None:
        text_content = None
    else:
        text_content = redact_secrets(content) if isinstance(content, str) else str(content)
    has_text_arg = bool(text_content is not None and str(text_content).strip() != "")
    att_filenames = _extract_filenames_from_files(attachments=attachments) if attachments not in (_MISSING, None) else []

    def _apply_v1_clear() -> None:
        if needs_v1_clear:
            kwargs["content"] = None
            kwargs["embeds"] = []
        else:
            kwargs.pop("content", None)
            kwargs.pop("embed", None)
            kwargs.pop("embeds", None)

    if view is not _MISSING and isinstance(view, SafeView) and (has_embed_arg or has_text_arg or is_existing_v2 or bool(getattr(view, "_v2_payload", None)) or bool(media_items)):
        revive_view_if_stopped(view)
        if has_embed_arg or has_text_arg or not getattr(view, "_v2_payload", None) or media_items is not None or spoiler or thumbnail_size is not None:
            if not has_embed_arg and not has_text_arg and not getattr(view, "_v2_payload", None) and is_existing_v2 and existing_msg is not None:
                compat_emb = reconstruct_compat_embed_from_v2(existing_msg)
                preserved_filenames = (
                    [str(a.filename) for a in (getattr(existing_msg, "attachments", None) or []) if getattr(a, "filename", None)]
                    if attachments is _MISSING
                    else att_filenames
                )
                view.bind_v2_payload(
                    embeds=[compat_emb] if compat_emb is not None else [],
                    content=None,
                    file_filenames=preserved_filenames,
                    media_items=media_items,
                    spoiler=spoiler,
                    thumbnail_size=thumbnail_size,
                )
            else:
                view.bind_v2_payload(
                    embeds=emb_list,
                    content=text_content,
                    file_filenames=att_filenames,
                    media_items=media_items,
                    spoiler=spoiler,
                    thumbnail_size=thumbnail_size,
                )
        kwargs["view"] = view
        _apply_v1_clear()
        return kwargs

    if view is not _MISSING and is_layout_view(view):
        revive_view_if_stopped(view)
        kwargs["view"] = view
        _apply_v1_clear()
        return kwargs

    if view is _MISSING and (has_embed_arg or (is_existing_v2 and has_text_arg) or bool(media_items)):
        if isinstance(synced_view, SafeView):
            revive_view_if_stopped(synced_view)
            synced_view.bind_v2_payload(
                embeds=emb_list,
                content=text_content,
                file_filenames=att_filenames,
                media_items=media_items,
                spoiler=spoiler,
                thumbnail_size=thumbnail_size,
            )
            kwargs["view"] = synced_view
        else:
            raw_comps = build_v2_components_from_payload(
                emb_list,
                content=text_content,
                file_filenames=att_filenames,
                media_items=media_items,
                spoiler=spoiler,
                thumbnail_size=thumbnail_size,
            )
            kwargs["view"] = _V2EmbedCardView(raw_comps)
        _apply_v1_clear()
        return kwargs

    if view is None and (has_embed_arg or (is_existing_v2 and has_text_arg) or bool(media_items)):
        raw_comps = build_v2_components_from_payload(
            emb_list,
            content=text_content,
            file_filenames=att_filenames,
            media_items=media_items,
            spoiler=spoiler,
            thumbnail_size=thumbnail_size,
        )
        kwargs["view"] = _V2EmbedCardView(raw_comps)
        _apply_v1_clear()
        return kwargs

    # V2가 아닌 일반 텍스트 전용 수정 또는 view 제거
    if embeds is not _MISSING and not is_existing_v2:
        kwargs["embeds"] = embeds
    elif embed is not _MISSING and not is_existing_v2:
        kwargs["embed"] = embed
    if content is not _MISSING and not is_existing_v2:
        kwargs["content"] = text_content
    if view is not _MISSING:
        if view is None and is_existing_v2:
            if existing_msg is not None:
                compat_emb = reconstruct_compat_embed_from_v2(existing_msg)
                preserved_filenames = (
                    [str(a.filename) for a in (getattr(existing_msg, "attachments", None) or []) if getattr(a, "filename", None)]
                    if attachments is _MISSING
                    else att_filenames
                )
                raw_comps = build_v2_components_from_payload(
                    [compat_emb] if compat_emb is not None else [],
                    content=None,
                    file_filenames=preserved_filenames,
                    media_items=media_items,
                    spoiler=spoiler,
                    thumbnail_size=thumbnail_size,
                )
                kwargs["view"] = _V2EmbedCardView(raw_comps)
                _apply_v1_clear()
        else:
            if view is not None:
                revive_view_if_stopped(view)
            kwargs["view"] = view
    return kwargs


def _rewind_v2_file_buffers(kw: dict[str, Any]) -> None:
    """재전송 전 discord.File / attachments 내부 스트림 포인터를 안전하게 0으로 되감고 close 스텁을 복구합니다."""
    for key in ("file", "files", "attachments"):
        val = kw.get(key)
        if val is None or val is discord.utils.MISSING:
            continue
        items = val if isinstance(val, (list, tuple)) else [val]
        for f in items:
            fp = getattr(f, "fp", None)
            if fp is not None and hasattr(fp, "seek"):
                try:
                    fp.seek(0)
                    if hasattr(f, "_closer") and not getattr(fp, "closed", False):
                        fp.close = lambda: None
                except Exception:
                    pass


def _view_has_v2_collapsible(view: Any) -> bool:
    """View가 현재 Collapsible(type 24) 컴포넌트를 출력하는지 검사합니다."""
    if view is None or view is discord.utils.MISSING:
        return False
    if getattr(view, "_v2_collapsible_disabled", False):
        return False
    raw_c = getattr(view, "_raw_components", None)
    if isinstance(raw_c, list):
        return has_v2_collapsible(raw_c)
    if hasattr(view, "to_components") and callable(view.to_components):
        try:
            return has_v2_collapsible(view.to_components())
        except Exception:
            return False
    return False


def _is_v2_collapsible_enabled() -> bool:
    """현재 Discord API Collapsible(type 24) 전송이 활성화되어 있는지 반환합니다(일시 쿨다운 포함)."""
    if not _V2_COLLAPSIBLE_API_ENABLED:
        return False
    if _V2_COLLAPSIBLE_DISABLED_UNTIL > 0.0 and time.monotonic() < _V2_COLLAPSIBLE_DISABLED_UNTIL:
        return False
    return True


def _view_has_v2_overflow_menu(view: Any) -> bool:
    """View가 현재 Overflow Menu(type 25) 컴포넌트를 출력하는지 검사합니다."""
    if view is None or view is discord.utils.MISSING:
        return False
    if getattr(view, "_v2_overflow_disabled", False):
        return False
    raw_c = getattr(view, "_raw_components", None)
    if isinstance(raw_c, list):
        return has_v2_overflow_menu(raw_c)
    has_explicit = bool(getattr(view, "_v2_overflow_menus", ()))
    is_auto_v2 = (
        isinstance(view, SafeView)
        and bool(getattr(view, "_v2_payload", None))
        and str(getattr(view, "_v2_overflow_mode", "auto") or "auto") != "none"
    )
    if not has_explicit and not is_auto_v2:
        return False
    if hasattr(view, "to_components") and callable(view.to_components):
        try:
            return has_v2_overflow_menu(view.to_components())
        except Exception:
            return False
    return False


def _is_v2_overflow_rejection_error(err: Any) -> bool:
    """HTTP 400/50035 에러가 실제로 Overflow Menu(type 25/26) 미지원/거부 때문인지 정밀 판별합니다."""
    if err is None:
        return False
    status = getattr(err, "status", None)
    code = getattr(err, "code", None)
    if status != 400 and code != 50035:
        return False
    err_txt = str(err).lower()
    if "overflow" in err_txt or "menu_action" in err_txt or "menu action" in err_txt:
        return True
    if ("25" in err_txt or "26" in err_txt) and ("component" in err_txt or "type" in err_txt or "invalid" in err_txt):
        return True
    if "collapsible" in err_txt or ("24" in err_txt and ("component" in err_txt or "type" in err_txt)):
        return False
    if "not a valid component" in err_txt or "unknown component" in err_txt:
        return True
    if ".type" in err_txt and "value must be one of" in err_txt:
        return True
    return False


def _resolve_view_store(state: Any = None, target_msg: Any = None, view: Any = None) -> Any:
    """_WebhookState / _InteractionMessageState의 _parent 체인을 최대 3단계 따라가 실제 ConnectionState._view_store를 반환합니다."""
    candidates = (
        state,
        getattr(target_msg, "_state", None),
        getattr(getattr(view, "message", None), "_state", None),
    )
    for st in candidates:
        cur = st
        for _ in range(4):
            if cur is None:
                break
            vs = getattr(cur, "_view_store", None)
            if vs is not None:
                return vs
            nxt = getattr(cur, "_parent", None)
            if nxt is None or nxt is cur:
                break
            cur = nxt
    return None


_MAX_SYNCED_MESSAGE_VIEWS = 2000


def _ensure_view_store_overflow_cleanup(vs: Any) -> None:
    """ViewStore.remove_view 호출 시 Overflow Menu용 (26, custom_id) 엔트리도 함께 정리하도록 1회 래핑합니다."""
    if vs is None or getattr(vs, "_norosi_overflow_cleanup_wrapped", False):
        return
    orig_remove = getattr(vs, "remove_view", None)
    if not callable(orig_remove):
        return

    def _wrapped_remove_view(view_obj: Any) -> Any:
        res = orig_remove(view_obj)
        try:
            views_map = getattr(vs, "_views", None)
            if isinstance(views_map, dict) and view_obj is not None:
                cids = {
                    str(getattr(c, "custom_id", ""))
                    for c in view_obj.walk_children()
                    if getattr(c, "custom_id", None)
                }
                if cids:
                    mid = getattr(getattr(view_obj, "message", None), "id", None)
                    targets = [mid] if mid in views_map else list(views_map.keys())
                    for k_mid in targets:
                        bucket = views_map.get(k_mid)
                        if not isinstance(bucket, dict):
                            continue
                        for cid in cids:
                            if bucket.get((26, cid)) is not None and getattr(bucket.get((26, cid)), "view", None) is view_obj:
                                bucket.pop((26, cid), None)
                        if not bucket:
                            views_map.pop(k_mid, None)
        except Exception:
            pass
        return res

    try:
        vs.remove_view = _wrapped_remove_view
        vs._norosi_overflow_cleanup_wrapped = True
    except Exception:
        pass


def sync_v2_overflow_view_store(view: Any, target_msg: Any = None, state: Any = None) -> None:
    """_synced_message_views 동기화 및 Overflow Menu(type 25) 항목의 (26, custom_id) ViewStore 라우팅을 보장합니다."""
    if view is None or not isinstance(view, (SafeView, SafeLayoutView)):
        return
    if isinstance(view, _V2EmbedCardView) or (callable(getattr(view, "is_dispatchable", None)) and not view.is_dispatchable()):
        return
    try:
        mid = getattr(target_msg, "id", None) or getattr(getattr(view, "message", None), "id", None)
        if mid is None:
            return
        vs = _resolve_view_store(state, target_msg, view)
        if vs is None:
            return
        _ensure_view_store_overflow_cleanup(vs)
        synced = getattr(vs, "_synced_message_views", None)
        if isinstance(synced, dict):
            if mid in synced:
                synced.pop(mid, None)
            elif len(synced) >= _MAX_SYNCED_MESSAGE_VIEWS:
                try:
                    oldest_key = next(iter(synced))
                    synced.pop(oldest_key, None)
                except StopIteration:
                    pass
            synced[mid] = view
        if not getattr(view, "_v2_overflow_menus", ()) and not _view_has_v2_overflow_menu(view):
            return
        views_map = getattr(vs, "_views", None)
        if not isinstance(views_map, dict):
            return
        bucket = views_map.setdefault(mid, {})
        for child in view.walk_children():
            if isinstance(child, discord.ui.Button) and getattr(child, "custom_id", None) and child.is_dispatchable():
                bucket[(26, str(child.custom_id))] = child
    except Exception:
        pass


def _is_v2_collapsible_rejection_error(err: Any) -> bool:
    """HTTP 400/50035 에러가 실제로 Collapsible(type 24) 미지원/거부 때문인지 정밀 판별합니다."""
    if err is None:
        return False
    status = getattr(err, "status", None)
    code = getattr(err, "code", None)
    if status != 400 and code != 50035:
        return False
    err_txt = str(err).lower()
    if "collapsible" in err_txt:
        return True
    if ("24" in err_txt) and ("component" in err_txt or "type" in err_txt or "invalid" in err_txt):
        return True
    if "overflow" in err_txt or "menu_action" in err_txt or ("25" in err_txt or "26" in err_txt) and ("component" in err_txt or "type" in err_txt):
        return False
    if "not a valid component" in err_txt or "unknown component" in err_txt:
        return True
    if ".type" in err_txt and "value must be one of" in err_txt:
        return True
    return False


def _record_v2_collapsible_api_rejection(err: Any, view: Any = None) -> None:
    """평탄화 재시도가 성공하고 원본 에러가 명확히 type 24 / type 25·26 거부인 경우에만 일시 쿨다운(5분)을 기록합니다."""
    global _V2_COLLAPSIBLE_DISABLED_UNTIL, _V2_OVERFLOW_DISABLED_UNTIL
    coll_flagged = view is None or bool(getattr(view, "_v2_collapsible_disabled", False))
    ov_flagged = view is None or bool(getattr(view, "_v2_overflow_disabled", False))
    if coll_flagged and _is_v2_collapsible_rejection_error(err):
        _V2_COLLAPSIBLE_DISABLED_UNTIL = time.monotonic() + 300.0
    if ov_flagged and _is_v2_overflow_rejection_error(err):
        _V2_OVERFLOW_DISABLED_UNTIL = time.monotonic() + 300.0


def _fallback_flatten_view_collapsible(view: Any, err: Any = None) -> bool:
    """Discord API가 400/50035 오류를 반환할 때 해당 View의 Collapsible(type 24) / Overflow Menu(type 25)를 안전하게 평탄화합니다."""
    has_coll = _view_has_v2_collapsible(view)
    has_ov = _view_has_v2_overflow_menu(view)
    if not has_coll and not has_ov:
        return False
    if err is not None:
        status = getattr(err, "status", None)
        code = getattr(err, "code", None)
        if status != 400 and code != 50035:
            return False
    raw_c = getattr(view, "_raw_components", None)
    if isinstance(raw_c, list):
        updated = raw_c
        if has_coll:
            updated = flatten_v2_collapsibles(updated)
            try:
                view._v2_collapsible_disabled = True
            except Exception:
                pass
        if has_ov:
            updated = flatten_v2_overflow_menus(updated)
            try:
                view._v2_overflow_disabled = True
            except Exception:
                pass
        view._raw_components = _compact_v2_components(updated, max_total=40)
        return True
    try:
        if has_ov and _is_v2_overflow_rejection_error(err):
            view._v2_overflow_disabled = True
        if has_coll and _is_v2_collapsible_rejection_error(err):
            view._v2_collapsible_disabled = True
        if not (getattr(view, "_v2_overflow_disabled", False) or getattr(view, "_v2_collapsible_disabled", False)):
            if has_ov:
                view._v2_overflow_disabled = True
            if has_coll:
                view._v2_collapsible_disabled = True
        return True
    except Exception:
        return False


async def send_v2(
    target: Any,
    content: Any = None,
    *,
    embed: Any = None,
    embeds: Any = None,
    view: Any = None,
    file: Any = None,
    files: Any = None,
    **kwargs: Any,
) -> Any:
    """임의의 전송 대상(채널/유저/followup/ctx)에 Components V2 규격으로 메시지를 안전하게 전송합니다."""
    v2_kw = build_v2_send_kwargs(
        content=content,
        embed=embed,
        embeds=embeds,
        view=view,
        file=file,
        files=files,
        **kwargs,
    )
    is_async_fn = (
        inspect.iscoroutinefunction(target)
        or inspect.ismethod(target)
        or inspect.isfunction(target)
        or type(target).__name__ == "AsyncMock"
    )

    async def _dispatch() -> Any:
        if is_async_fn:
            return await target(**v2_kw)
        if hasattr(target, "send") and callable(target.send):
            return await target.send(**v2_kw)
        if hasattr(target, "send_message") and callable(target.send_message):
            return await target.send_message(**v2_kw)
        if callable(target):
            return await target(**v2_kw)
        return None

    out_view = v2_kw.get("view")
    rej_errors: list[discord.HTTPException] = []
    sent = None
    for attempt in range(3):
        try:
            sent = await _dispatch()
            for rej_err in rej_errors:
                _record_v2_collapsible_api_rejection(rej_err, out_view)
            break
        except discord.HTTPException as e:
            if attempt < 2 and _fallback_flatten_view_collapsible(out_view, e):
                rej_errors.append(e)
                _rewind_v2_file_buffers(v2_kw)
                continue
            raise
    if out_view is not None and sent is not None and hasattr(out_view, "message") and getattr(out_view, "message", None) is None:
        if isinstance(sent, discord.Message):
            out_view.message = sent
        elif getattr(sent, "resource", None) is not None and isinstance(sent.resource, discord.Message):
            out_view.message = sent.resource
    if out_view is not None and sent is not None:
        sync_v2_overflow_view_store(out_view, sent, state=getattr(target, "_state", None))
    return sent


async def edit_v2(
    target: Any,
    *,
    content: Any = discord.utils.MISSING,
    embed: Any = discord.utils.MISSING,
    embeds: Any = discord.utils.MISSING,
    view: Any = discord.utils.MISSING,
    attachments: Any = discord.utils.MISSING,
    **kwargs: Any,
) -> Any:
    """임의의 메시지/edit_original_response 대상에 Components V2 규격으로 메시지를 수정합니다."""
    is_async_fn = (
        inspect.iscoroutinefunction(target)
        or inspect.ismethod(target)
        or inspect.isfunction(target)
        or type(target).__name__ == "AsyncMock"
    )
    existing_msg = None if is_async_fn else target
    v2_kw = build_v2_edit_kwargs(
        content=content,
        embed=embed,
        embeds=embeds,
        view=view,
        attachments=attachments,
        existing_msg=existing_msg,
        **kwargs,
    )

    async def _dispatch() -> Any:
        if is_async_fn:
            return await target(**v2_kw)
        if hasattr(target, "edit") and callable(target.edit):
            return await target.edit(**v2_kw)
        if hasattr(target, "edit_message") and callable(target.edit_message):
            return await target.edit_message(**v2_kw)
        if callable(target):
            return await target(**v2_kw)
        return None

    out_v = v2_kw.get("view")
    rej_errors: list[discord.HTTPException] = []
    res = None
    for attempt in range(3):
        try:
            res = await _dispatch()
            for rej_err in rej_errors:
                _record_v2_collapsible_api_rejection(rej_err, out_v)
            break
        except discord.HTTPException as e:
            if attempt < 2 and _fallback_flatten_view_collapsible(out_v, e):
                rej_errors.append(e)
                _rewind_v2_file_buffers(v2_kw)
                continue
            raise
    if out_v is not None and out_v is not discord.utils.MISSING:
        sync_v2_overflow_view_store(
            out_v,
            res if res is not None else existing_msg,
            state=getattr(existing_msg, "_state", None) or getattr(target, "_state", None),
        )
    return res


async def safe_send_response(
    interaction: discord.Interaction,
    embed=None,
    content=None,
    file=None,
    files=None,
    view=None,
    ephemeral=False,
    allowed_mentions=None,
    *,
    embeds=None,
    media_items: Optional[Sequence[dict]] = None,
    spoiler: bool = False,
    thumbnail_size: Optional[int] = None,
    legacy_v1: bool = False,
):
    """
    interaction 수신/지연(defer) 상태에 맞춰 followup.send 또는 response.send_message를 안전하게 선택하여 전송합니다.
    기본적으로 Embed/View 응답을 Discord Components V2 규격으로 변환해 전송합니다(legacy_v1=True로 예외 허용).
    이미 승인(acknowledged)된 인터랙션에 대해서도 40060 예외를 완벽 방어하여 followup으로 자동 전송합니다.
    """
    if not interaction:
        return None
    kwargs = build_v2_send_kwargs(
        content=content,
        embed=embed,
        embeds=embeds,
        view=view,
        file=file,
        files=files,
        allowed_mentions=allowed_mentions,
        ephemeral=ephemeral,
        media_items=media_items,
        spoiler=spoiler,
        thumbnail_size=thumbnail_size,
        legacy_v1=legacy_v1,
    )
    out_view = kwargs.get("view")

    followup_kwargs = dict(kwargs)
    if out_view is not None:
        followup_kwargs["wait"] = True

    def _bind_view_msg(sent):
        if out_view is not None and sent is not None and hasattr(out_view, "message") and getattr(out_view, "message", None) is None:
            if isinstance(sent, discord.Message):
                out_view.message = sent
            elif getattr(sent, "resource", None) is not None and isinstance(sent.resource, discord.Message):
                out_view.message = sent.resource
        if out_view is not None and sent is not None:
            sync_v2_overflow_view_store(out_view, sent, state=getattr(interaction, "_state", None))
        return sent

    if getattr(interaction, "_norosi_expired_10062", False):
        if not ephemeral:
            ch = getattr(interaction, "channel", None)
            if ch is not None and hasattr(ch, "send"):
                ch_kwargs = {k: v for k, v in kwargs.items() if k != "ephemeral"}
                try:
                    return _bind_view_msg(await ch.send(**ch_kwargs))
                except Exception:
                    pass
        return None

    try:
        if interaction and getattr(interaction, "response", None) and interaction.response.is_done():
            return _bind_view_msg(await interaction.followup.send(**followup_kwargs))
        elif interaction and getattr(interaction, "response", None):
            return _bind_view_msg(await interaction.response.send_message(**kwargs))
    except (discord.InteractionResponded, discord.HTTPException) as e:
        err_code = getattr(e, "code", None)
        if err_code == 10062:
            try:
                interaction._norosi_expired_10062 = True
            except Exception:
                pass
            if not ephemeral:
                ch = getattr(interaction, "channel", None)
                if ch is not None and hasattr(ch, "send"):
                    ch_kwargs = {k: v for k, v in kwargs.items() if k != "ephemeral"}
                    try:
                        return _bind_view_msg(await ch.send(**ch_kwargs))
                    except Exception:
                        pass
            return None
        if isinstance(e, discord.HTTPException) and err_code != 40060:
            cur_err = e
            rej_errors: list[discord.HTTPException] = []
            for _attempt in range(2):
                if not _fallback_flatten_view_collapsible(out_view, cur_err):
                    break
                rej_errors.append(cur_err)
                _rewind_v2_file_buffers(kwargs)
                _rewind_v2_file_buffers(followup_kwargs)
                try:
                    if interaction and getattr(interaction, "response", None) and interaction.response.is_done():
                        sent_fb = _bind_view_msg(await interaction.followup.send(**followup_kwargs))
                    elif interaction and getattr(interaction, "response", None):
                        sent_fb = _bind_view_msg(await interaction.response.send_message(**kwargs))
                    else:
                        sent_fb = None
                    for rej_err in rej_errors:
                        _record_v2_collapsible_api_rejection(rej_err, out_view)
                    return sent_fb
                except discord.HTTPException as retry_http_e:
                    cur_err = retry_http_e
                    continue
                except Exception as retry_e:
                    print(f"⚠️ [safe_send_response Collapsible 폴백 재시도 실패] {retry_e}", flush=True)
                    return None
            if rej_errors:
                print(f"⚠️ [safe_send_response Collapsible 폴백 재시도 실패] {cur_err}", flush=True)
                return None
            print(f"⚠️ [safe_send_response HTTP 예외] {e}", flush=True)
            return None
        try:
            _rewind_v2_file_buffers(followup_kwargs)
            return _bind_view_msg(await interaction.followup.send(**followup_kwargs))
        except Exception:
            pass
    except Exception as e:
        if "40060" in str(e) or "already been acknowledged" in str(e):
            try:
                return _bind_view_msg(await interaction.followup.send(**followup_kwargs))
            except Exception:
                pass
        elif "10062" not in str(e):
            print(f"⚠️ [safe_send_response 예외] {e}", flush=True)
    return None


def revive_view_if_stopped(view: Any) -> None:
    """
    discord.ui.View / LayoutView가 이전 애니메이션 단계(view=None)나 서브뷰 전환 과정에서 stop()되어
    is_finished() == True 상태가 된 경우, 다시 메시지에 바인딩될 때 ViewStore가 등록을 거부하지 않도록
    내부 stopped 상태(_BaseView__stopped / _View__stopped / _stopped)를 안전하게 초기화합니다.
    """
    if view is None or not isinstance(view, (discord.ui.View, discord.ui.LayoutView)):
        return
    try:
        view._norosi_superseded = False
        if not view.is_finished():
            return

        stopped_ev = getattr(view, "_stopped", None)
        if stopped_ev is not None and hasattr(stopped_ev, "clear"):
            stopped_ev.clear()

        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            loop = None

        new_fut = loop.create_future() if (loop is not None and not loop.is_closed()) else None

        for attr_name in ("_BaseView__stopped", "_View__stopped"):
            if hasattr(view, attr_name):
                setattr(view, attr_name, new_fut)

        if view.is_finished() and hasattr(view, "__dict__"):
            for k in list(view.__dict__.keys()):
                if k.endswith("__stopped"):
                    view.__dict__[k] = new_fut
    except Exception:
        pass


async def safe_edit_response(
    interaction: discord.Interaction,
    embed=discord.utils.MISSING,
    content=discord.utils.MISSING,
    view=discord.utils.MISSING,
    attachments=discord.utils.MISSING,
    raise_on_error: bool = False,
    *,
    embeds=discord.utils.MISSING,
    media_items: Optional[Sequence[dict]] = None,
    spoiler: bool = False,
    thumbnail_size: Optional[int] = None,
    legacy_v1: bool = False,
):
    """
    interaction 수신/지연(defer) 상태에 맞춰 response.edit_message 또는 edit_original_response / message.edit를
    안전하게 선택하여 실행합니다. 기본적으로 Embed/View 수정을 Discord Components V2 규격으로 변환합니다.
    """
    _MISSING = discord.utils.MISSING
    msg = getattr(interaction, "message", None) if interaction else None
    is_eph_msg = bool(getattr(getattr(msg, "flags", None), "ephemeral", False))

    synced_view = None
    if view is _MISSING and msg is not None:
        try:
            vs = getattr(getattr(interaction, "_state", None), "_view_store", None)
            if vs is not None:
                synced_view = getattr(vs, "_synced_message_views", {}).get(msg.id)
        except Exception:
            synced_view = None

    kwargs = build_v2_edit_kwargs(
        content=content,
        embed=embed,
        embeds=embeds,
        view=view,
        attachments=attachments,
        existing_msg=msg,
        synced_view=synced_view,
        media_items=media_items,
        spoiler=spoiler,
        thumbnail_size=thumbnail_size,
        legacy_v1=legacy_v1,
    )
    out_view = kwargs.get("view", _MISSING)

    def _supersede_old_view(target_msg: Any = None):
        if out_view is _MISSING or (out_view is not None and not isinstance(out_view, (discord.ui.View, discord.ui.LayoutView))):
            return
        try:
            vs = getattr(getattr(interaction, "_state", None), "_view_store", None)
            mid = getattr(target_msg, "id", None) or getattr(msg, "id", None)
            if vs is not None and mid is not None:
                old_v = getattr(vs, "_synced_message_views", {}).get(mid)
                if old_v is not None and old_v is not out_view:
                    old_v._norosi_superseded = True
                    try:
                        vs.remove_view(old_v)
                    except Exception:
                        pass
                    try:
                        old_v.stop()
                    except Exception:
                        pass
        except Exception:
            pass

    def _sync_edited_view(edited_msg: Any = None):
        target_msg = edited_msg if edited_msg is not None else msg
        if out_view is not _MISSING and isinstance(out_view, (discord.ui.View, discord.ui.LayoutView)):
            revive_view_if_stopped(out_view)
            _supersede_old_view(target_msg)
            if target_msg is not None and getattr(out_view, "message", None) is None:
                try:
                    out_view.message = target_msg
                except Exception:
                    pass
            try:
                vs = getattr(getattr(interaction, "_state", None), "_view_store", None)
                if vs is not None:
                    mid = getattr(target_msg, "id", None) or getattr(msg, "id", None)
                    vs.add_view(out_view, mid)
                sync_v2_overflow_view_store(out_view, target_msg, state=getattr(interaction, "_state", None))
            except Exception:
                pass
        elif out_view is None:
            _supersede_old_view(target_msg)
        return edited_msg

    def _rewind_attachments():
        atts = kwargs.get("attachments")
        if atts and isinstance(atts, (list, tuple)):
            for f in atts:
                fp = getattr(f, "fp", None)
                if fp is not None and hasattr(fp, "seek"):
                    try:
                        fp.seek(0)
                        if hasattr(f, "_closer") and not getattr(fp, "closed", False):
                            fp.close = lambda: None
                    except Exception:
                        pass

    async def _fallback_msg_edit():
        if msg is not None and not is_eph_msg:
            _rewind_attachments()
            try:
                return _sync_edited_view(await msg.edit(**kwargs))
            except discord.HTTPException as fb_http_err:
                cur_fb_err = fb_http_err
                fb_rej_errors: list[discord.HTTPException] = []
                for _attempt in range(2):
                    if not _fallback_flatten_view_collapsible(out_view, cur_fb_err):
                        break
                    fb_rej_errors.append(cur_fb_err)
                    _rewind_attachments()
                    try:
                        edited_fb = _sync_edited_view(await msg.edit(**kwargs))
                        for rej_err in fb_rej_errors:
                            _record_v2_collapsible_api_rejection(rej_err, out_view)
                        return edited_fb
                    except discord.HTTPException as retry_fb_http_err:
                        cur_fb_err = retry_fb_http_err
                        continue
                    except Exception:
                        break
                ch = getattr(interaction, "channel", None)
                if ch is not None and hasattr(ch, "get_partial_message"):
                    _rewind_attachments()
                    return _sync_edited_view(await ch.get_partial_message(msg.id).edit(**kwargs))
                raise
            except Exception:
                ch = getattr(interaction, "channel", None)
                if ch is not None and hasattr(ch, "get_partial_message"):
                    _rewind_attachments()
                    return _sync_edited_view(await ch.get_partial_message(msg.id).edit(**kwargs))
                raise
        raise RuntimeError("No non-ephemeral message to fallback edit")

    if interaction and getattr(interaction, "_norosi_expired_10062", False):
        try:
            return await _fallback_msg_edit()
        except Exception:
            return None

    try:
        if interaction and getattr(interaction, "response", None) and interaction.response.is_done():
            return _sync_edited_view(await interaction.edit_original_response(**kwargs))
        elif interaction and getattr(interaction, "response", None):
            return _sync_edited_view(await interaction.response.edit_message(**kwargs))
    except (discord.InteractionResponded, discord.HTTPException) as e:
        err_code = getattr(e, "code", None)
        if err_code == 10062:
            try:
                interaction._norosi_expired_10062 = True
            except Exception:
                pass
        if isinstance(e, discord.HTTPException) and err_code != 40060:
            cur_err = e
            rej_errors: list[discord.HTTPException] = []
            for _attempt in range(2):
                if not _fallback_flatten_view_collapsible(out_view, cur_err):
                    break
                rej_errors.append(cur_err)
                _rewind_attachments()
                try:
                    if interaction and getattr(interaction, "response", None) and interaction.response.is_done():
                        edited_fb = _sync_edited_view(await interaction.edit_original_response(**kwargs))
                    elif interaction and getattr(interaction, "response", None):
                        edited_fb = _sync_edited_view(await interaction.response.edit_message(**kwargs))
                    else:
                        edited_fb = None
                    for rej_err in rej_errors:
                        _record_v2_collapsible_api_rejection(rej_err, out_view)
                    return edited_fb
                except discord.HTTPException as retry_http_e:
                    cur_err = retry_http_e
                    continue
                except Exception:
                    break
            try:
                return await _fallback_msg_edit()
            except Exception as fb_err:
                if err_code != 10062:
                    print(f"⚠️ [safe_edit_response HTTP 예외] {e}", flush=True)
                if raise_on_error:
                    raise e from fb_err
                return None
        try:
            _rewind_attachments()
            return _sync_edited_view(await interaction.edit_original_response(**kwargs))
        except Exception as inner_e:
            try:
                return await _fallback_msg_edit()
            except Exception:
                if raise_on_error:
                    raise inner_e
    except Exception as e:
        if "40060" in str(e) or "already been acknowledged" in str(e):
            try:
                return _sync_edited_view(await interaction.edit_original_response(**kwargs))
            except Exception as inner_e:
                try:
                    return await _fallback_msg_edit()
                except Exception:
                    if raise_on_error:
                        raise inner_e
        else:
            if "10062" not in str(e):
                print(f"⚠️ [safe_edit_response 예외] {e}", flush=True)
            if raise_on_error:
                raise
    return None


_SUPPRESSED_DELETE_LOG_MSG_IDS: dict[int, float] = {}


def _prune_suppressed_delete_logs(now: float) -> None:
    if not _SUPPRESSED_DELETE_LOG_MSG_IDS:
        return
    expired = [mid for mid, exp in list(_SUPPRESSED_DELETE_LOG_MSG_IDS.items()) if exp <= now]
    for mid in expired:
        _SUPPRESSED_DELETE_LOG_MSG_IDS.pop(mid, None)


def mark_suppressed_delete_log(message_id: int, ttl_sec: float = 30.0) -> None:
    """이모지 업스케일 등 봇 내부 치환으로 삭제되는 메시지의 서버 삭제 로그를 1회 억제합니다."""
    if not message_id:
        return
    now = time.monotonic()
    _prune_suppressed_delete_logs(now)
    _SUPPRESSED_DELETE_LOG_MSG_IDS[int(message_id)] = now + ttl_sec


def consume_suppressed_delete_log(message_id: int) -> bool:
    """삭제 로그 억제 대상 메시지 ID인지 확인하고 1회 소비합니다."""
    if not message_id:
        return False
    now = time.monotonic()
    exp = _SUPPRESSED_DELETE_LOG_MSG_IDS.pop(int(message_id), None)
    _prune_suppressed_delete_logs(now)
    return exp is not None and exp >= now


SAFE_VIEW_REGISTRY: dict[str, type["SafeView"]] = {}

_SAFE_VIEW_ALIASES: dict[str, str] = {
    "MasterDashboardView": "Settings",
    "AttendanceRankingView": "AttRank",
    "DDayCategoryPickView": "DDayCategoryPick",
    "DDayChannelSetupView": "DDayChannelSetup",
    "ProsekaRatePaginationView": "ProsekaRate",
    "GenshinInventoryView": "GenshinInv",
    "HelpCategoryView": "Help",
    "HSRInventoryView": "HSRInv",
    "InactiveUserListView": "InactiveList",
    "MusicLibraryPaginationView": "MusicLib",
    "ReactionRoleListView": "RRoleList",
}


def estimate_mobile_button_px(btn_or_comp: Any) -> float:
    """디스코드 모바일(Android) 실측 폰트·패딩 기준으로 버튼 1개의 가로 폭(px)을 추정합니다."""
    if isinstance(btn_or_comp, dict):
        c_type = btn_or_comp.get("type", 2)
        if c_type == 25:
            return 44.0
        if c_type != 2:
            return 0.0
        lbl = str(btn_or_comp.get("label") or "")
        em = btn_or_comp.get("emoji")
    else:
        lbl = str(getattr(btn_or_comp, "label", "") or "")
        em = getattr(btn_or_comp, "emoji", None)
    has_sep = em is not None and str(em) != ""
    px = 63.0 if has_sep else 33.0
    for ch in lbl:
        code = ord(ch)
        if code in (0xFE0F, 0xFE0E, 0x200D):
            continue
        if (
            (0x1F000 <= code <= 0x1FAFF)
            or (0x2600 <= code <= 0x27BF)
            or (0x2300 <= code <= 0x23FF)
            or (0x2B00 <= code <= 0x2BFF)
        ):
            px += 14.0
        elif code in (0x25C0, 0x25B6):
            px += 10.0
        elif code == 0x00B7:
            px += 4.5
        elif code > 127:
            px += 10.25
        elif ("A" <= ch <= "Z") or ch == "/":
            px += 8.2
        elif ch == " ":
            px += 4.0
        else:
            px += 6.0
    return px


def estimate_mobile_row_px(row_dict: dict) -> float:
    """ActionRow 딕셔너리 1줄의 모바일 예상 가로 폭(px)을 반환합니다 (버튼/더보기 메뉴 전용 줄만 합산)."""
    cs = row_dict.get("components") or []
    if not cs or any(c.get("type") not in (2, 25) for c in cs):
        return 0.0
    return sum(estimate_mobile_button_px(c) for c in cs) + 9.0 * max(0, len(cs) - 1)


# 반응형 화면 크기별(소형 모바일 360~375dp / 일반 모바일 390~412dp / 태블릿 / 데스크톱) 공통 안전 폭 예산(px)
# Discord는 단일 컴포넌트 페이로드가 모든 클라이언트 화면에 동시에 렌더링되므로,
# V2 Container(type 17) 내부 패딩을 반영한 소형 모바일 기준 폭 안에서 줄 너비와 개수를 시각적으로 균등 정렬합니다.
V2_RESPONSIVE_COMPACT_PX: float = 280.0
V2_RESPONSIVE_REFLOW_PX: float = 286.0
LEGACY_RESPONSIVE_COMPACT_PX: float = 288.0
LEGACY_RESPONSIVE_REFLOW_PX: float = 296.0


_CRAMPED_BTN_EMOJI_RE = re.compile(
    r"^([\U0001F300-\U0001FAFF\u2600-\u2604\u2607-\u27BF\u23E9-\u23FA][\uFE0F\u20E3\u200D\U0001F300-\U0001FAFF]*)([가-힣A-Za-z0-9/+\-])"
)


def build_button_guide(*pairs: tuple[str, str]) -> str:
    """임베드 하단에 붙일 친절하고 간결한 버튼 안내 문구(-# 서브텍스트)를 생성합니다."""
    parts = [f"**{btn}** {desc}" for btn, desc in pairs if btn and desc]
    if not parts:
        return ""
    return "-# 💡 " + " · ".join(parts)


class SafeView(discord.ui.View):
    """'애플리케이션 응답 없음' 먹통 방지 및 봇 재시작/코드 반영 후에도 버튼이 영구 유지되는 커스텀 UI View 래퍼"""

    def __init_subclass__(cls, **kwargs):
        super().__init_subclass__(**kwargs)
        SAFE_VIEW_REGISTRY[cls.__name__] = cls
        alias = _SAFE_VIEW_ALIASES.get(cls.__name__)
        if alias:
            SAFE_VIEW_REGISTRY[alias] = cls

        # 데코레이터(@discord.ui.button, @discord.ui.select 등)로 등록된 자식 요소들에
        # 봇 재시작 후에도 유실되지 않는 고유한 결정론적(Deterministic) custom_id 자동 부여
        children_raw = getattr(cls, "__view_children_items__", ())
        if isinstance(children_raw, dict):
            children_iter = children_raw.items()
        else:
            children_iter = ((getattr(raw, "__name__", f"item_{idx}"), raw) for idx, raw in enumerate(children_raw))
        for name, raw in children_iter:
            if hasattr(raw, "__discord_ui_model_kwargs__"):
                kwargs_dict = raw.__discord_ui_model_kwargs__
                if kwargs_dict.get("custom_id") in (None, discord.utils.MISSING) and kwargs_dict.get("url") is None and kwargs_dict.get("sku_id") is None:
                    kwargs_dict["custom_id"] = f"norosi:{cls.__name__}:{name}"

    def __init__(self, *args, **kwargs):
        # 60초~120초 단기 확인창(ResetConfirmView 등)을 제외한 모든 메뉴/대시보드 뷰는
        # 봇 재시작이나 장기 방치 후에도 먹통되지 않도록 timeout=None(영구 지속) 적용
        t = kwargs.get("timeout", 180.0)
        if t is not None and t > 120:
            kwargs["timeout"] = None
        elif "timeout" not in kwargs:
            kwargs["timeout"] = None

        super().__init__(*args, **kwargs)
        self.message: Optional[discord.Message] = None
        self._last_interaction: Optional[discord.Interaction] = None
        for child in list(getattr(self, "children", [])):
            self._sanitize_ui_item(child)
            self._fold_unicode_button_emoji(child)

    @staticmethod
    def _fold_unicode_button_emoji(item: discord.ui.Item) -> None:
        """디스코드 모바일(Android)에서 별도 emoji= 슬롯이 버튼 라벨을 조기 생략(...)시키는 레이아웃 버그를 막기 위해
        커스텀 서버 이모지가 아닌 유니코드 이모지를 label 앞에 자연스럽게 인라인 통합합니다."""
        try:
            if not isinstance(item, discord.ui.Button):
                return
            em = getattr(item, "emoji", None)
            lbl = getattr(item, "label", None)
            if isinstance(lbl, str) and lbl.strip():
                lbl_stripped = lbl.strip()
                m_cramped = _CRAMPED_BTN_EMOJI_RE.match(lbl_stripped)
                if m_cramped and em is None:
                    item.label = f"{m_cramped.group(1)} {lbl_stripped[len(m_cramped.group(1)):]}"[:80]
                    lbl = item.label
            if em is None or not isinstance(lbl, str) or not lbl.strip():
                return
            if getattr(em, "id", None) is not None:
                return
            em_str = str(em).strip()
            if not em_str or (em_str.startswith("<") and em_str.endswith(">")):
                return
            lbl_clean = lbl.strip()
            if lbl_clean.replace("\ufe0f", "").startswith(em_str.replace("\ufe0f", "")):
                item.label = lbl_clean[:80]
            else:
                item.label = f"{em_str} {lbl_clean}"[:80]
            item.emoji = None
        except Exception:
            pass

    def _sanitize_ui_item(self, item: discord.ui.Item) -> None:
        """디스코드 API 50035 Invalid Form Body 방지를 위해 Select 옵션 개수(1~25) 및 라벨 길이를 자동 보정합니다."""
        try:
            if isinstance(item, discord.ui.Select):
                opts = getattr(item, "options", None)
                if isinstance(opts, list):
                    if len(opts) > 25:
                        item.options = opts[:25]
                    elif len(opts) == 0:
                        item.options = [discord.SelectOption(label="선택 가능한 항목이 없습니다", value="NONE")]
                        item.disabled = True
                    cur_len = len(item.options)
                    if getattr(item, "max_values", 1) > cur_len:
                        item.max_values = max(1, cur_len)
                    if getattr(item, "min_values", 1) > getattr(item, "max_values", 1):
                        item.min_values = item.max_values
            elif isinstance(item, discord.ui.Button):
                lbl = getattr(item, "label", None)
                if isinstance(lbl, str):
                    clean_lbl = " ".join(lbl.split())
                    if clean_lbl != lbl or len(clean_lbl) > 80:
                        item.label = clean_lbl[:80]
        except Exception:
            pass

    def add_item(self, item: discord.ui.Item):
        self._sanitize_ui_item(item)
        # 동적으로 add_item 된 요소에도 재시작 시 식별 가능한 deterministic custom_id 자동 부여
        # 디스코드 API 규격상 Link 버튼(url 설정 또는 ButtonStyle.link) 및 SKU 버튼은 custom_id를 가질 수 없음
        is_link = (
            getattr(item, "url", None) is not None
            or getattr(item, "sku_id", None) is not None
            or getattr(item, "style", None) == discord.ButtonStyle.link
        )
        if not is_link and hasattr(item, "_provided_custom_id") and not item._provided_custom_id:
            cb = getattr(item, "callback", None)
            cb_name = getattr(cb, "__name__", "") or ""
            is_select_cls = isinstance(
                item,
                (
                    discord.ui.Select,
                    discord.ui.UserSelect,
                    discord.ui.RoleSelect,
                    discord.ui.ChannelSelect,
                    discord.ui.MentionableSelect,
                ),
            )
            if is_select_cls and cb_name and cb_name not in ("callback", "_ViewCallback"):
                lbl = f"{cb_name}_r{getattr(item, 'row', None) if getattr(item, 'row', None) is not None else len(self.children)}"
            else:
                lbl = getattr(item, "label", "") or getattr(item, "placeholder", "") or cb_name or str(len(self.children))
            base_cid = f"norosi:{self.__class__.__name__}:{lbl}"[:95]
            existing_cids = {getattr(c, "custom_id", None) for c in self.children}
            final_cid = base_cid
            if final_cid in existing_cids:
                final_cid = f"{base_cid[:90]}_{len(self.children)}"
            item.custom_id = final_cid[:100]
            item._provided_custom_id = True
        elif not is_link and getattr(item, "custom_id", None):
            existing_cids = {getattr(c, "custom_id", None) for c in self.children}
            raw_cid = str(item.custom_id)[:100]
            if raw_cid in existing_cids:
                raw_cid = f"{raw_cid[:90]}_{len(self.children)}"
            item.custom_id = raw_cid[:100]
        self._fold_unicode_button_emoji(item)
        return super().add_item(item)

    @staticmethod
    def _is_pagination_action_row(row: dict) -> bool:
        cs = row.get("components") or []
        if not cs or any(c.get("type") != 2 for c in cs):
            return False
        page_hits = 0
        for c in cs:
            lbl = str(c.get("label") or "").replace("\ufe0f", "").strip()
            if lbl in _V2_PAGE_BTN_LABELS or _V2_PAGE_COUNTER_RE.match(lbl):
                page_hits += 1
        return page_hits >= 2

    _TRAILING_NAV_LABELS = frozenset({
        "취소", "닫기", "돌아가기", "뒤로", "뒤로가기", "목록으로", "처음으로", "나가기",
    })
    _TRAILING_NAV_CID_KEYS = (
        "cancel", "close", "back_to_", "btn_back", "go_back", "back_overview",
    )
    _SEQUENTIAL_BTN_KWS = (
        "이전", "다음", "처음", "마지막", "◀", "▶", "⏮", "⏭", "⏪", "⏩",
        "⬅", "➡", "-15%", "+15%", "일시정지", "다시재생", "배속",
    )
    _TAB_CID_PREFIXES = (
        "tab_", "mode_", "mood_", "scope_", "cat_", "filter_", "sort_",
    )

    @classmethod
    def _is_sequential_or_tab_action_row(cls, row: dict) -> bool:
        """페이지네이션·미디어 조작·탭 전환·번호 선택 등 좌우 순서가 의도적으로 고정된 버튼 줄인지 판별합니다."""
        cs = row.get("components") or []
        if not cs or any(c.get("type") != 2 for c in cs):
            return False
        if cls._is_pagination_action_row(row):
            return True
        # 미디어·방향 조작 버튼이 포함된 줄은 순서 보존
        for c in cs:
            lbl = str(c.get("label") or "").replace("\ufe0f", "").strip()
            if any(kw in lbl for kw in cls._SEQUENTIAL_BTN_KWS):
                return True
        # 3개 이상의 탭/필터 버튼 줄 (활성 1 primary + 나머지 secondary, 또는 동일 탭/모드 접두사)
        if len(cs) >= 3:
            styles = [int(c.get("style", 2) or 2) for c in cs]
            if styles.count(1) == 1 and styles.count(2) == len(cs) - 1:
                return True
            sfx_list = [str(c.get("custom_id") or "").rsplit(":", 1)[-1].lower() for c in cs]
            for pref in cls._TAB_CID_PREFIXES:
                if sum(1 for s in sfx_list if s.startswith(pref)) >= 2:
                    return True
            # 숫자 페이지 버튼 줄 (예: 1, 2, 3, 4, 5)
            if sum(1 for c in cs if str(c.get("label") or "").strip().isdigit()) >= 2:
                return True
        return False

    @classmethod
    def _is_trailing_nav_button(cls, comp: dict) -> bool:
        """취소·닫기·돌아가기 등 줄 오른쪽 끝(⋯ 바로 앞)에 정렬하면 깔끔한 보조 종료/복귀 버튼인지 판별합니다."""
        if not isinstance(comp, dict) or comp.get("type") != 2:
            return False
        if int(comp.get("style", 2) or 2) != 2:
            return False
        raw_lbl = str(comp.get("label") or "").strip()
        m_em = _LEADING_UNICODE_EMOJI_SPLIT_RE.match(raw_lbl)
        clean_lbl = (m_em.group(2).strip() if m_em else raw_lbl).replace(" ", "")
        if clean_lbl in cls._TRAILING_NAV_LABELS:
            return True
        cid_sfx = str(comp.get("custom_id") or "").rsplit(":", 1)[-1].lower()
        return any(k in cid_sfx for k in cls._TRAILING_NAV_CID_KEYS)

    @classmethod
    def _is_intentional_button_row(cls, row: dict) -> bool:
        """개발자가 의도적으로 고정 배치한 버튼 줄(명시적 opt-out, 페이지/미디어/탭/방향키/링크 전용/위험·핵심 전용 그룹/아이콘 패드)인지 판별합니다."""
        if not isinstance(row, dict):
            return False
        if row.get("_preserve_layout"):
            return True
        cs = row.get("components") or []
        if not cs or any(c.get("type") not in (2, 25) for c in cs):
            return False
        btns = [c for c in cs if c.get("type") == 2]
        if not btns:
            return False
        if cls._is_sequential_or_tab_action_row({"type": 1, "components": btns}):
            return True
        styles = [int(c.get("style", 2) or 2) for c in btns]
        # 외부 링크(style=5) 전용 줄, 위험 작업(style=4) 전용 줄, 핵심 CTA(style=1/3) 전용 다중 버튼 줄
        if all(s == 5 for s in styles):
            return True
        if len(btns) >= 2 and all(s == 4 for s in styles):
            return True
        if len(btns) >= 2 and all(s in (1, 3) for s in styles):
            return True
        # 한글 단어 없이 숫자·기호·이모지·단일 문자로만 구성된 키패드·방향 패드·게임 보드 줄
        if len(btns) >= 2 and all(
            len(str(c.get("label") or "").strip()) <= 3
            and not any("\uac00" <= ch <= "\ud7a3" for ch in str(c.get("label") or ""))
            for c in btns
        ):
            return True
        return False

    @staticmethod
    def _button_comp_key(comp: dict) -> tuple[str, str, str, int]:
        """버튼 딕셔너리 1개의 안정적 비교 키(custom_id, url, label, style)를 반환합니다."""
        return (
            str(comp.get("custom_id") or ""),
            str(comp.get("url") or ""),
            str(comp.get("label") or ""),
            int(comp.get("style", 2) or 2),
        )

    @classmethod
    def _button_row_signature(cls, row: dict) -> tuple[tuple[str, str, str, int], ...]:
        """ActionRow 내 일반 버튼(type 2)들의 순서 포함 시그니처를 반환합니다 (Overflow 적용 전후 변경 여부 감지용)."""
        cs = (row or {}).get("components") or []
        return tuple(cls._button_comp_key(c) for c in cs if isinstance(c, dict) and c.get("type") == 2)

    @classmethod
    def _detect_intentional_row_indices(
        cls,
        children: Sequence[Any],
        action_rows: Sequence[dict],
    ) -> set[int]:
        """discord.ui.Button에 개발자가 명시적으로 row=...를 지정해 구성한 ActionRow 인덱스를 감지합니다."""
        pool: list[tuple[tuple[str, str, str, int], Optional[int]]] = []
        for ch in (children or ()):
            if not isinstance(ch, discord.ui.Button):
                continue
            raw_style = getattr(ch, "style", 2)
            style_val = int(getattr(raw_style, "value", raw_style) or 2)
            key = (
                str(getattr(ch, "custom_id", None) or ""),
                str(getattr(ch, "url", None) or ""),
                str(getattr(ch, "label", None) or ""),
                style_val,
            )
            decl_row = getattr(ch, "row", None)
            pool.append((key, decl_row if isinstance(decl_row, int) else None))

        used: set[int] = set()
        intentional: set[int] = set()
        for r_idx, row in enumerate(action_rows or ()):
            if not isinstance(row, dict):
                continue
            if row.get("_preserve_layout"):
                intentional.add(r_idx)
                continue
            btns = [c for c in (row.get("components") or []) if isinstance(c, dict) and c.get("type") == 2]
            if not btns:
                continue
            matched_rows: list[Optional[int]] = []
            for b in btns:
                b_cid = str(b.get("custom_id") or "")
                b_url = str(b.get("url") or "")
                b_lbl = str(b.get("label") or "")
                b_style = int(b.get("style", 2) or 2)
                found_idx = -1
                for p_idx, (p_key, _p_row) in enumerate(pool):
                    if p_idx in used:
                        continue
                    p_cid, p_url, p_lbl, p_style = p_key
                    if b_cid and p_cid == b_cid:
                        found_idx = p_idx
                        break
                    if b_url and p_url == b_url:
                        found_idx = p_idx
                        break
                    if not b_cid and not b_url and p_lbl == b_lbl and p_style == b_style:
                        found_idx = p_idx
                        break
                if found_idx >= 0:
                    used.add(found_idx)
                    matched_rows.append(pool[found_idx][1])
                else:
                    matched_rows.append(None)
            # 줄 안의 모든 버튼이 동일한 명시적 row= 정수로 선언되었다면 의도된 배치로 보존
            if matched_rows and all(r is not None and r == matched_rows[0] for r in matched_rows):
                intentional.add(r_idx)
        return intentional

    @classmethod
    def _align_single_button_row(cls, row: dict, *, preserve_order: bool = False) -> dict:
        """단일 버튼/더보기 줄 내부의 시각적 좌우 정렬을 통일합니다 (의도된 배치는 원순서 유지, ⋯만 우측 끝 고정)."""
        cs = list(row.get("components") or [])
        if not cs or any(c.get("type") not in (2, 25) for c in cs):
            return {"type": row.get("type", 1), "components": cs}
        btns = [c for c in cs if c.get("type") != 25]
        ovs = [c for c in cs if c.get("type") == 25]
        if (
            not preserve_order
            and len(btns) >= 2
            and not cls._is_intentional_button_row(row)
        ):
            main_btns = [b for b in btns if not cls._is_trailing_nav_button(b)]
            nav_btns = [b for b in btns if cls._is_trailing_nav_button(b)]
            if main_btns and nav_btns:
                btns = main_btns + nav_btns
        return {"type": row.get("type", 1), "components": btns + ovs}

    @staticmethod
    def _score_responsive_row_pair(
        top_row: dict,
        bot_row: dict,
        max_row_px: float,
    ) -> tuple[int, float, int, int, int, float, int]:
        """두 인접 버튼 줄의 반응형 정렬 품질 점수(낮을수록 우수: 소형 모바일 무초과 → 고아 줄 방지 → 시각적 가로폭 균형 → 대칭 개수)."""
        t_cs = top_row.get("components") or []
        b_cs = bot_row.get("components") or []
        tw = estimate_mobile_row_px(top_row)
        bw = estimate_mobile_row_px(bot_row)
        overflow_cnt = (1 if tw > max_row_px else 0) + (1 if bw > max_row_px else 0)
        overflow_px = round(max(0.0, tw - max_row_px) + max(0.0, bw - max_row_px), 1)
        orphan_pen = 1 if min(len(t_cs), len(b_cs)) <= 1 else 0
        width_diff = abs(tw - bw)
        width_bucket = int(width_diff // 24.0)
        count_diff = abs(len(t_cs) - len(b_cs))
        top_lighter = 0 if len(t_cs) >= len(b_cs) else 1
        return (
            overflow_cnt,
            overflow_px,
            orphan_pen,
            width_bucket,
            count_diff,
            round(width_diff, 1),
            top_lighter,
        )

    @classmethod
    def _compact_v2_button_rows_with_flags(
        cls,
        rows: list[dict],
        max_row_px: float = V2_RESPONSIVE_COMPACT_PX,
        *,
        intentional_rows: Optional[set[int]] = None,
    ) -> tuple[list[dict], set[int]]:
        """의도된 줄 배치(intentional_rows / 의미적 고정 줄)를 보존하면서 비의도 고아 줄 병합·단독 ⋯ 짝짓기·균형 정렬을 수행합니다."""
        work: list[tuple[dict, bool]] = []
        for idx, r in enumerate(rows or []):
            if not isinstance(r, dict):
                continue
            cs = list(r.get("components") or [])
            if not cs:
                continue
            is_intent = bool((intentional_rows and idx in intentional_rows) or cls._is_intentional_button_row(r))
            preserve_hard = bool(r.get("_preserve_layout"))
            aligned_r = cls._align_single_button_row({"type": r.get("type", 1), "components": cs}, preserve_order=is_intent)
            if preserve_hard:
                aligned_r["_preserve_layout"] = True
            work.append((aligned_r, is_intent))

        # 1단계: 1개짜리 비의도 고아 버튼/단독 ⋯ 줄만 인접 버튼 줄과 안전 폭 안에서 병합 (의도된 분리 줄은 보존)
        out: list[tuple[dict, bool]] = []
        for row, r_intent in work:
            if not out:
                out.append((row, r_intent))
                continue
            prev, p_intent = out[-1]
            p_cs = prev["components"]
            c_cs = row["components"]
            p_btn_only = bool(p_cs) and all(c.get("type") in (2, 25) for c in p_cs)
            c_btn_only = bool(c_cs) and all(c.get("type") in (2, 25) for c in c_cs)
            is_lone_ov = len(c_cs) == 1 and c_cs[0].get("type") == 25
            can_merge_intent = (not p_intent and not r_intent) or (is_lone_ov and not prev.get("_preserve_layout"))
            if (
                p_btn_only
                and c_btn_only
                and can_merge_intent
                and (len(p_cs) == 1 or len(c_cs) == 1)
                and not cls._is_pagination_action_row(prev)
                and not cls._is_pagination_action_row(row)
                and len(p_cs) + len(c_cs) <= 5
            ):
                merged_raw = p_cs + c_cs
                aligned = cls._align_single_button_row(
                    {"type": 1, "components": merged_raw},
                    preserve_order=p_intent,
                )
                if estimate_mobile_row_px(aligned) <= max_row_px:
                    prev["components"] = aligned["components"]
                    continue
            out.append((row, r_intent))

        # 2단계: 단독 [⋯] 짝짓기 및 비의도 인접 버튼 줄의 반응형 가로폭·개수 대칭 균형 재배치
        i = 0
        while i < len(out) - 1:
            prev, p_intent = out[i]
            nxt, n_intent = out[i + 1]
            p_cs = prev["components"]
            n_cs = nxt["components"]
            p_btn_only = bool(p_cs) and all(c.get("type") in (2, 25) for c in p_cs)
            n_btn_only = bool(n_cs) and all(c.get("type") in (2, 25) for c in n_cs)
            if (
                not p_btn_only
                or not n_btn_only
                or cls._is_pagination_action_row(prev)
                or cls._is_pagination_action_row(nxt)
            ):
                i += 1
                continue

            # 2-A) 단독 Overflow Menu([⋯])가 다음 줄에 외롭게 남아 있으면 윗줄 끝 버튼 1개를 내려 짝지음 (하드 보존 줄 제외)
            if (
                not prev.get("_preserve_layout")
                and len(n_cs) == 1
                and n_cs[0].get("type") == 25
                and len(p_cs) >= 2
                and all(c.get("type") == 2 for c in p_cs)
            ):
                cand_top = cls._align_single_button_row({"type": 1, "components": p_cs[:-1]}, preserve_order=p_intent)
                cand_bot = cls._align_single_button_row({"type": 1, "components": [p_cs[-1], n_cs[0]]}, preserve_order=p_intent)
                if estimate_mobile_row_px(cand_bot) <= max_row_px + 8.0:
                    out[i] = (cand_top, p_intent)
                    out[i + 1] = (cand_bot, False)
                    i += 1
                    continue

            # 2-B) 두 줄 모두 의도적 고정 배치가 아닐 때만 개수 불균형 또는 가로폭 편차 최적 분할 탐색
            w_prev = estimate_mobile_row_px(prev)
            w_nxt = estimate_mobile_row_px(nxt)
            needs_balance = (
                abs(len(p_cs) - len(n_cs)) >= 2
                or max(w_prev, w_nxt) > max_row_px
                or abs(w_prev - w_nxt) >= 72.0
            )
            if needs_balance and not p_intent and not n_intent:
                combined_all = p_cs + n_cs
                combined_btns = [c for c in combined_all if c.get("type") != 25]
                combined_ovs = [c for c in combined_all if c.get("type") == 25]
                total_items = combined_btns + combined_ovs
                total_n = len(total_items)
                if 4 <= total_n <= 10:
                    cur_score = cls._score_responsive_row_pair(prev, nxt, max_row_px)
                    best_pair: Optional[tuple[dict, dict]] = None
                    best_score = cur_score
                    for split_k in range(1, total_n):
                        if split_k > 5 or (total_n - split_k) > 5:
                            continue
                        cand_top = cls._align_single_button_row({"type": 1, "components": total_items[:split_k]})
                        cand_bot = cls._align_single_button_row({"type": 1, "components": total_items[split_k:]})
                        if (
                            (len(cand_top["components"]) == 1 and cand_top["components"][0].get("type") == 25)
                            or (len(cand_bot["components"]) == 1 and cand_bot["components"][0].get("type") == 25)
                        ):
                            continue
                        cand_score = cls._score_responsive_row_pair(cand_top, cand_bot, max_row_px)
                        if cand_score >= best_score:
                            continue
                        if (
                            cand_score[0] == cur_score[0]
                            and cand_score[2] == cur_score[2]
                            and cand_score[4] >= cur_score[4]
                            and (cur_score[5] - cand_score[5]) < 24.0
                        ):
                            continue
                        best_score = cand_score
                        best_pair = (cand_top, cand_bot)
                    if best_pair is not None:
                        out[i] = (best_pair[0], False)
                        out[i + 1] = (best_pair[1], False)
            i += 1

        clean_rows: list[dict] = []
        out_intent: set[int] = set()
        for idx, (r, flag) in enumerate(out):
            if "_preserve_layout" in r:
                r = {k: v for k, v in r.items() if k != "_preserve_layout"}
            clean_rows.append(r)
            if flag:
                out_intent.add(idx)
        return clean_rows, out_intent

    @classmethod
    def _compact_v2_button_rows(
        cls,
        rows: list[dict],
        max_row_px: float = V2_RESPONSIVE_COMPACT_PX,
        *,
        intentional_rows: Optional[set[int]] = None,
    ) -> list[dict]:
        """V2 Overflow Menu 흡수 뒤 고아 줄 병합, 단독 ⋯ 방지, 반응형 가로폭·개수 대칭 균형 정렬을 수행합니다 (의도된 줄 배치는 보존)."""
        clean_rows, _ = cls._compact_v2_button_rows_with_flags(
            rows,
            max_row_px=max_row_px,
            intentional_rows=intentional_rows,
        )
        return clean_rows

    @classmethod
    def _reflow_mobile_component_rows_with_flags(
        cls,
        rows: list[dict],
        max_row_px: float = 310.0,
        *,
        intentional_rows: Optional[set[int]] = None,
    ) -> tuple[list[dict], set[int]]:
        """여유 행(최대 5행)이 있는 뷰에서 모바일 가로 폭을 넘는 줄을 분할하되, 의도된 줄의 원순서 및 _preserve_layout 줄은 보존합니다."""
        out: list[tuple[dict, bool, bool]] = []
        for idx, r in enumerate(rows or []):
            is_intent = bool((intentional_rows and idx in intentional_rows) or cls._is_intentional_button_row(r))
            preserve_hard = bool(r.get("_preserve_layout"))
            out.append(({"type": r.get("type", 1), "components": list(r.get("components") or [])}, is_intent, preserve_hard))
        while len(out) < 5:
            best_idx = -1
            best_px = max_row_px
            for idx, (r, _is_i, p_hard) in enumerate(out):
                if p_hard:
                    continue
                cs = r["components"]
                if len(cs) < 2 or any(c.get("type") not in (2, 25) for c in cs):
                    continue
                w = estimate_mobile_row_px(r)
                if w > best_px:
                    best_px = w
                    best_idx = idx
            if best_idx < 0:
                break
            src_row, src_intent, _ = out[best_idx]
            cs = src_row["components"]
            n = len(cs)
            best_split = max(1, (n + 1) // 2)
            best_score: tuple[int, int, int, float, float] | None = None
            for cand in range(1, n):
                left_cs = cs[:cand]
                right_cs = cs[cand:]
                if len(right_cs) == 1 and right_cs[0].get("type") == 25 and n >= 3:
                    continue
                lw = estimate_mobile_row_px({"type": 1, "components": left_cs})
                rw = estimate_mobile_row_px({"type": 1, "components": right_cs})
                pair_max = max(lw, rw)
                both_fit = 0 if pair_max <= max_row_px else 1
                orphan = 1 if min(len(left_cs), len(right_cs)) <= 1 else 0
                count_diff = abs(len(left_cs) - len(right_cs))
                width_diff = abs(lw - rw)
                top_lighter = 0 if len(left_cs) >= len(right_cs) else 1
                if both_fit == 0:
                    score = (0, orphan, count_diff, round(width_diff + top_lighter * 18.0, 1), pair_max)
                else:
                    score = (1, orphan, 0, round(pair_max + width_diff * 0.25 + count_diff * 12.0, 1), pair_max)
                if best_score is None or score < best_score:
                    best_score = score
                    best_split = cand
            left_row = cls._align_single_button_row({"type": 1, "components": cs[:best_split]}, preserve_order=src_intent)
            right_row = cls._align_single_button_row({"type": 1, "components": cs[best_split:]}, preserve_order=src_intent)
            out[best_idx:best_idx + 1] = [(left_row, src_intent, False), (right_row, src_intent, False)]
        clean_rows = [r for r, _, _ in out]
        out_intent = {idx for idx, (_, flag, _) in enumerate(out) if flag}
        return clean_rows, out_intent

    @classmethod
    def _reflow_mobile_component_rows(
        cls,
        rows: list[dict],
        max_row_px: float = 310.0,
        *,
        intentional_rows: Optional[set[int]] = None,
    ) -> list[dict]:
        """여유 행(최대 5행)이 있는 뷰에서 모바일 가로 폭(max_row_px)을 넘는 버튼/더보기 줄을 시각적 폭·개수 균형에 맞게 자동 분할합니다."""
        clean_rows, _ = cls._reflow_mobile_component_rows_with_flags(
            rows,
            max_row_px=max_row_px,
            intentional_rows=intentional_rows,
        )
        return clean_rows

    @classmethod
    def _harmonize_responsive_button_rows(
        cls,
        rows: list[dict],
        *,
        inside_v2_container: bool = True,
        max_row_px: Optional[float] = None,
        intentional_rows: Optional[set[int]] = None,
        preserve_layout: bool = False,
    ) -> list[dict]:
        """소형 모바일~데스크톱 모든 화면 크기에 맞게 버튼 줄을 정렬하되, 의도된 배치(preserve_layout / intentional_rows)는 그대로 통과시킵니다."""
        if preserve_layout:
            return [
                {"type": r.get("type", 1), "components": list(r.get("components") or [])}
                for r in (rows or [])
                if isinstance(r, dict) and (r.get("components") or [])
            ]
        reflow_px = (
            float(max_row_px)
            if max_row_px is not None
            else (V2_RESPONSIVE_REFLOW_PX if inside_v2_container else LEGACY_RESPONSIVE_REFLOW_PX)
        )
        compact_px = min(
            reflow_px,
            V2_RESPONSIVE_COMPACT_PX if inside_v2_container else LEGACY_RESPONSIVE_COMPACT_PX,
        )
        # _preserve_layout 마킹이 붙은 개별 줄은 리플로우까지 완전 보존
        hard_preserve_sigs = {
            cls._button_row_signature(r)
            for r in (rows or [])
            if isinstance(r, dict) and r.get("_preserve_layout")
        }
        compacted, intent_after_compact = cls._compact_v2_button_rows_with_flags(
            rows,
            max_row_px=compact_px,
            intentional_rows=intentional_rows,
        )
        if hard_preserve_sigs:
            for r in compacted:
                if cls._button_row_signature(r) in hard_preserve_sigs:
                    r["_preserve_layout"] = True
        reflowed, intent_after_reflow = cls._reflow_mobile_component_rows_with_flags(
            compacted,
            max_row_px=reflow_px,
            intentional_rows=intent_after_compact,
        )
        if len(reflowed) != len(compacted):
            reflowed, _ = cls._compact_v2_button_rows_with_flags(
                reflowed,
                max_row_px=compact_px,
                intentional_rows=intent_after_reflow,
            )
        return [
            {k: v for k, v in r.items() if k != "_preserve_layout"}
            for r in reflowed
        ]

    def bind_v2_payload(
        self,
        *,
        embeds: Optional[Sequence[discord.Embed]] = None,
        content: Optional[str] = None,
        file_filenames: Optional[Sequence[str]] = None,
        media_items: Optional[Sequence[dict]] = None,
        spoiler: bool = False,
        thumbnail_size: Optional[int] = None,
    ) -> None:
        self._v2_collapsible_disabled = False
        self._v2_overflow_disabled = False
        self._v2_payload = {
            "embeds": [e for e in (embeds or []) if isinstance(e, discord.Embed)],
            "content": content,
            "file_filenames": [str(f) for f in (file_filenames or []) if f],
            "media_items": [dict(m) for m in (media_items or []) if isinstance(m, dict)],
            "spoiler": bool(spoiler or getattr(self, "_v2_spoiler", False)),
            "thumbnail_size": thumbnail_size if thumbnail_size is not None else getattr(self, "_v2_thumbnail_size", None),
        }

    def clear_v2_payload(self) -> None:
        self._v2_payload = None

    def has_components_v2(self) -> bool:
        return bool(getattr(self, "_v2_payload", None)) or super().has_components_v2()

    # 핵심 CTA 버튼 식별자 (Overflow Menu 흡수 방지 보호 대상; 기본값은 모든 버튼을 카드 하단 ActionRow에 일관되게 배치)
    _v2_hero_cta: tuple[str, ...] = ()
    # 상단 헤더 Section 액세서리로 버튼을 올릴지 여부 (사용자 경험 개선: 기본 False -> 전체 하단 배치 통일)
    _v2_hero_cta_in_header: bool = False
    # Discord Components V2 신형 접기(Collapsible, type 24) 설정: "auto" | "accordion" | "all" | "none"
    _v2_collapsible_mode: str = "auto"
    _v2_collapsible_keep_open: int = 1
    _v2_collapsible_expand_first: bool = False
    # Discord Components V2 신형 더보기 메뉴(Overflow Menu, type 25/26) 설정: "auto" | "none"
    _v2_overflow_mode: str = "auto"
    _v2_overflow_menus: tuple[dict, ...] = ()
    _v2_overflow_descriptions: dict[str, str] = {}
    _v2_overflow_in_header_section: bool = False
    # Discord Components V2 Container 스포일러 / Thumbnail 크기 (0=Large Responsive, 1=Large, 2=Medium Responsive, 3=Medium, 4=Small)
    _v2_spoiler: bool = False
    _v2_thumbnail_size: Optional[int] = None
    # 개발자가 의도한 버튼 배치(줄 분리·좌우 순서·모바일 분할)를 자동 정렬 없이 그대로 통과시킬지 여부
    _v2_preserve_button_layout: bool = False

    def _get_v2_hero_cta_targets(self) -> Sequence[str]:
        return getattr(self, "_v2_hero_cta", ()) or ()

    def _resolve_v2_hero_cta_matchers(self) -> tuple[list[str], list[str]]:
        """_get_v2_hero_cta_targets()를 (custom_id 목록, 라벨 키워드 목록)으로 해석합니다."""
        targets = self._get_v2_hero_cta_targets()
        if not targets:
            return [], []
        if isinstance(targets, str):
            targets = (targets,)
        cids: list[str] = []
        keywords: list[str] = []
        for t in targets:
            if not t:
                continue
            s = str(t)
            attr_obj = getattr(self, s, None)
            if attr_obj is not None and isinstance(attr_obj, discord.ui.Button):
                cid = getattr(attr_obj, "custom_id", None)
                if cid:
                    cids.append(str(cid))
                lbl = getattr(attr_obj, "label", None)
                if lbl:
                    keywords.append(str(lbl))
            elif ":" in s:
                cids.append(s)
            else:
                cids.append(s)
                keywords.append(s)
        return cids, keywords

    def _resolve_v2_overflow_specs(self) -> list[dict]:
        """_v2_overflow_menus의 버튼 속성명을 실제 custom_id / 라벨 매처로 해석합니다."""
        raw_specs = getattr(self, "_v2_overflow_menus", ()) or ()
        resolved: list[dict] = []
        for spec in raw_specs:
            if not isinstance(spec, dict):
                continue
            new_groups: list[tuple[str, list[str]]] = []
            for grp_lbl, targets in (spec.get("groups") or ()):
                t_list: list[str] = []
                for t in (targets or ()):
                    if not t:
                        continue
                    s = str(t)
                    attr_obj = getattr(self, s, None)
                    if attr_obj is not None and isinstance(attr_obj, discord.ui.Button):
                        cid = getattr(attr_obj, "custom_id", None)
                        lbl = getattr(attr_obj, "label", None)
                        if cid:
                            t_list.append(str(cid))
                        elif lbl:
                            t_list.append(str(lbl))
                    else:
                        t_list.append(s)
                if t_list:
                    new_groups.append((str(grp_lbl or ""), t_list))
            if new_groups:
                resolved.append({"groups": new_groups, "row": spec.get("row")})
        return resolved

    def to_components(self):
        for child in list(getattr(self, "children", [])):
            self._sanitize_ui_item(child)
            self._fold_unicode_button_emoji(child)
        raw_action_rows = super().to_components()
        preserve_all = bool(getattr(self, "_v2_preserve_button_layout", False))
        raw_intentional = self._detect_intentional_row_indices(
            list(getattr(self, "children", [])),
            raw_action_rows or [],
        )
        v2p = getattr(self, "_v2_payload", None)
        if not v2p:
            return self._harmonize_responsive_button_rows(
                raw_action_rows,
                inside_v2_container=False,
                intentional_rows=raw_intentional,
                preserve_layout=preserve_all,
            )
        action_rows = [
            {"type": r.get("type", 1), "components": list(r.get("components") or [])}
            for r in (raw_action_rows or [])
            if isinstance(r, dict)
        ]
        # Overflow 적용 전 의도적 row= 지정 줄의 버튼 시그니처를 기록 (Overflow가 축소하지 않은 줄은 원배치 그대로 보존)
        orig_intentional_sigs = {
            self._button_row_signature(action_rows[idx])
            for idx in raw_intentional
            if 0 <= idx < len(action_rows) and self._button_row_signature(action_rows[idx])
        }
        hero_cids, hero_kws = self._resolve_v2_hero_cta_matchers()
        if _is_v2_overflow_enabled() and not getattr(self, "_v2_overflow_disabled", False):
            protected_cids = set(hero_cids)
            for row in action_rows:
                for comp in (row.get("components") or []):
                    if isinstance(comp, dict) and comp.get("type") == 2:
                        cid = str(comp.get("custom_id") or "")
                        lbl = str(comp.get("label") or "")
                        if cid and any(cid == hc or cid.endswith(f":{hc}") for hc in hero_cids):
                            protected_cids.add(cid)
                        elif lbl and any(kw in lbl for kw in hero_kws):
                            if cid:
                                protected_cids.add(cid)
            if getattr(self, "_v2_overflow_menus", ()):
                ov_specs = self._resolve_v2_overflow_specs()
                if ov_specs:
                    action_rows = apply_v2_overflow_menus(
                        action_rows,
                        ov_specs,
                        descriptions=getattr(self, "_v2_overflow_descriptions", None) or None,
                        protected_cids=protected_cids,
                    )
            elif str(getattr(self, "_v2_overflow_mode", "auto") or "auto") != "none":
                action_rows = apply_v2_auto_overflow_menu(
                    action_rows,
                    protected_cids=protected_cids,
                )
        post_intentional = {
            idx
            for idx, r in enumerate(action_rows)
            if self._button_row_signature(r) in orig_intentional_sigs
        }
        # V2 Container 내부 실측 폭(소형 모바일~데스크톱)에 맞춰 정렬하되, 의도된 배치는 자동 재정렬 없이 그대로 통과
        action_rows = self._harmonize_responsive_button_rows(
            action_rows,
            inside_v2_container=True,
            intentional_rows=post_intentional,
            preserve_layout=preserve_all,
        )
        c_mode = "none" if getattr(self, "_v2_collapsible_disabled", False) else str(getattr(self, "_v2_collapsible_mode", "auto") or "auto")
        c_keep = int(getattr(self, "_v2_collapsible_keep_open", 1))
        c_exp_first = bool(getattr(self, "_v2_collapsible_expand_first", False))
        p_media = v2p.get("media_items") or None
        p_spoiler = bool(v2p.get("spoiler", False))
        p_thumb_size = v2p.get("thumbnail_size")
        p_ov_header = bool(getattr(self, "_v2_overflow_in_header_section", False))
        if hasattr(self, "_build_v2_custom_components"):
            custom = self._build_v2_custom_components(
                v2p["embeds"], v2p["content"], v2p["file_filenames"], action_rows
            )
            if custom:
                if c_mode == "none" or not _is_v2_collapsible_enabled():
                    custom = flatten_v2_collapsibles(custom)
                return _compact_v2_components(custom, max_total=40)
        if (hero_cids or hero_kws) and bool(getattr(self, "_v2_hero_cta_in_header", False)):
            return build_v2_components_with_hero_cta(
                v2p["embeds"],
                content=v2p["content"],
                file_filenames=v2p["file_filenames"],
                action_row_dicts=action_rows,
                hero_custom_ids=hero_cids,
                hero_label_keywords=hero_kws,
                collapsible_mode=c_mode,
                collapsible_keep_open=c_keep,
                collapsible_expand_first=c_exp_first,
                media_items=p_media,
                spoiler=p_spoiler,
                thumbnail_size=p_thumb_size,
                overflow_in_header_section=p_ov_header,
            )
        return build_v2_components_from_payload(
            v2p["embeds"],
            content=v2p["content"],
            file_filenames=v2p["file_filenames"],
            action_row_dicts=action_rows,
            collapsible_mode=c_mode,
            collapsible_keep_open=c_keep,
            collapsible_expand_first=c_exp_first,
            media_items=p_media,
            spoiler=p_spoiler,
            thumbnail_size=p_thumb_size,
            overflow_in_header_section=p_ov_header,
        )

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        """버튼/드롭다운 조작 시 뷰가 붙어 있는 메시지와 최근 인터랙션을 기억하고 블랙리스트·점검 모드를 검사합니다 (봇 주인은 항상 통과)."""
        self._last_interaction = interaction
        if self.message is None and getattr(interaction, "message", None) is not None:
            self.message = interaction.message
        uid = getattr(getattr(interaction, "user", None), "id", 0) or 0
        u_obj = getattr(interaction, "user", None)
        if uid and u_obj is not None:
            register_plain_mention_name(uid, getattr(u_obj, "display_name", None) or getattr(u_obj, "name", None), "user")
        ch_obj = getattr(interaction, "channel", None)
        ch_id = getattr(ch_obj, "id", 0) or 0
        if ch_id and getattr(ch_obj, "name", None):
            register_plain_mention_name(ch_id, ch_obj.name, "channel")
        gid = getattr(interaction, "guild_id", 0) or (interaction.guild.id if getattr(interaction, "guild", None) else 0)
        client = getattr(interaction, "client", None)
        blacklisted = is_user_blacklisted(uid) or (bool(gid) and is_guild_blacklisted(gid))
        hot_reloading = bool(getattr(client, "_hot_reload_in_progress", False))
        maint = get_maintenance_mode()
        maint_enabled = bool(maint.get("enabled"))
        if not (blacklisted or hot_reloading or maint_enabled):
            return True
        if await is_bot_owner_interaction(interaction):
            return True
        if blacklisted:
            await safe_send_response(
                interaction,
                "🚫 운영 정책에 따라 현재 봇 이용이 제한되어 있어요.\n-# 문의가 필요하시면 서버 관리자 또는 봇 운영진에게 알려주세요.",
                ephemeral=True,
            )
            return False
        if hot_reloading:
            await safe_send_response(
                interaction,
                "🚧 **봇 기능을 새로 반영하는 중이에요!**\n-# 5초 정도 뒤에 버튼을 다시 눌러 주세요.",
                ephemeral=True,
            )
            return False
        await safe_send_response(
            interaction,
            build_maintenance_block_message(maint),
            ephemeral=True,
        )
        return False

    def get_action_lock(self) -> asyncio.Lock:
        """뷰 단위 연타(더블클릭) 중복 실행을 방지하기 위한 asyncio.Lock을 반환합니다."""
        lock = getattr(self, "_action_lock", None)
        if lock is None:
            lock = asyncio.Lock()
            self._action_lock = lock
        return lock

    async def confirm_destructive_action(
        self,
        interaction: discord.Interaction,
        action_key: str,
        warning_text: str,
        window_sec: float = 15.0,
    ) -> bool:
        """고위험 버튼의 오클릭을 막기 위해 지정 시간 내 2단계 재클릭 확인을 수행합니다."""
        now_m = time.monotonic()
        arm_map = getattr(self, "_destructive_confirm_arms", None)
        if not isinstance(arm_map, dict):
            arm_map = {}
            self._destructive_confirm_arms = arm_map
        uid = getattr(getattr(interaction, "user", None), "id", 0)
        key = (str(action_key), int(uid or 0))
        if now_m > float(arm_map.get(key, 0.0) or 0.0):
            if len(arm_map) > 100:
                arm_map.clear()
            arm_map[key] = now_m + float(window_sec)
            await safe_send_response(interaction, warning_text, ephemeral=True)
            return False
        arm_map.pop(key, None)
        return True

    async def on_error(self, interaction: discord.Interaction, error: Exception, item: discord.ui.Item):
        import traceback
        item_label = getattr(item, "custom_id", None) or getattr(item, "label", None) or type(item).__name__
        err_code = getattr(error, "code", None)
        if isinstance(error, discord.HTTPException) and err_code == 10062:
            try:
                interaction._norosi_expired_10062 = True
            except Exception:
                pass
            print(f"ℹ️ [만료 인터랙션 무시(10062)] {type(self).__name__}.{item_label}: 디스코드 응답 제한(3초)이 초과된 요청입니다.", flush=True)
            return
        if isinstance(error, discord.InteractionResponded) or (isinstance(error, discord.HTTPException) and err_code == 40060):
            print(f"ℹ️ [중복 응답 무시(40060)] {type(self).__name__}.{item_label}: 이미 처리된 인터랙션입니다.", flush=True)
            return
        print(f"⚠️ [UI View 버튼 오류] {type(self).__name__}.{item_label}: {type(error).__name__}: {error}", flush=True)
        traceback.print_exc()
        if not isinstance(error, (discord.Forbidden, discord.NotFound, discord.HTTPException)):
            record_runtime_error(f"{type(self).__name__}.{item_label}", error)
        msg = format_user_error(error, action="버튼 처리")
        try:
            await safe_send_response(interaction, msg, ephemeral=True)
        except Exception:
            pass

    async def on_timeout(self):
        """View 제한 시간 만료 시 버튼/셀렉트 자동 비활성화(disabled) 처리 (단기 확인창 전용)"""
        if self.timeout is None or getattr(self, "_norosi_superseded", False):
            return
        if self.message is not None:
            try:
                vs = getattr(getattr(self.message, "_state", None), "_view_store", None)
                cur_v = getattr(vs, "_synced_message_views", {}).get(self.message.id) if vs is not None else None
                if cur_v is not None and cur_v is not self:
                    return
            except Exception:
                pass
        for child in self.children:
            if hasattr(child, "disabled"):
                child.disabled = True
        # 1순위: 메시지 직접 수정 / 2순위: 최근 인터랙션 토큰으로 수정 (나만 보기 메시지 및 V2 보존 대응)
        try:
            if self.message is not None:
                await edit_v2(self.message, view=self)
                return
        except Exception:
            pass
        try:
            if self._last_interaction is not None:
                await edit_v2(self._last_interaction.edit_original_response, view=self)
        except Exception:
            pass


class SafeLayoutView(discord.ui.LayoutView):
    """Discord Components V2(IS_COMPONENTS_V2)용 영구 지속 LayoutView 래퍼"""

    def __init_subclass__(cls, **kwargs):
        super().__init_subclass__(**kwargs)
        SAFE_VIEW_REGISTRY[cls.__name__] = cls
        alias = _SAFE_VIEW_ALIASES.get(cls.__name__)
        if alias:
            SAFE_VIEW_REGISTRY[alias] = cls

    def __init__(self, *args, **kwargs):
        t = kwargs.get("timeout", 180.0)
        if t is not None and t > 120:
            kwargs["timeout"] = None
        elif "timeout" not in kwargs:
            kwargs["timeout"] = None

        super().__init__(*args, **kwargs)
        self.message: Optional[discord.Message] = None
        self._last_interaction: Optional[discord.Interaction] = None
        self._normalize_layout_children()

    def _normalize_layout_children(self) -> None:
        """모든 중첩 자식(Container/Section/ActionRow 등)의 인터랙티브 요소를 정규화하고 결정론적 custom_id를 부여합니다."""
        interactive_select_cls = (
            discord.ui.Select,
            discord.ui.UserSelect,
            discord.ui.RoleSelect,
            discord.ui.ChannelSelect,
            discord.ui.MentionableSelect,
        )
        seen_cids: set[str] = set()
        for idx, item in enumerate(list(self.walk_children())):
            if not isinstance(item, (discord.ui.Button, *interactive_select_cls)):
                continue
            SafeView._sanitize_ui_item(self, item)
            SafeView._fold_unicode_button_emoji(item)
            is_link = (
                getattr(item, "url", None) is not None
                or getattr(item, "sku_id", None) is not None
                or getattr(item, "style", None) == discord.ButtonStyle.link
            )
            if is_link:
                continue
            if hasattr(item, "_provided_custom_id") and not item._provided_custom_id:
                cb = getattr(item, "callback", None)
                cb_name = getattr(cb, "__name__", "") or ""
                if isinstance(item, interactive_select_cls) and cb_name and cb_name not in ("callback", "_ViewCallback"):
                    lbl = f"{cb_name}_{idx}"
                else:
                    lbl = getattr(item, "label", "") or getattr(item, "placeholder", "") or cb_name or str(idx)
                base_cid = f"norosi:{self.__class__.__name__}:{lbl}"[:95]
                final_cid = base_cid
                if final_cid in seen_cids:
                    final_cid = f"{base_cid[:90]}_{idx}"
                item.custom_id = final_cid[:100]
                item._provided_custom_id = True
            cur_cid = getattr(item, "custom_id", None)
            if cur_cid:
                seen_cids.add(str(cur_cid))

    _v2_overflow_menus: tuple[dict, ...] = ()
    _v2_overflow_descriptions: dict[str, str] = {}
    _v2_preserve_button_layout: bool = False

    @staticmethod
    def _collect_layout_button_row_sigs(nodes: list[dict]) -> set[tuple[tuple[str, str, str, int], ...]]:
        """SafeLayoutView 트리 내 개발자가 명시적으로 구성한 모든 ActionRow의 버튼 시그니처를 수집합니다."""
        sigs: set[tuple[tuple[str, str, str, int], ...]] = set()
        for node in (nodes or []):
            if not isinstance(node, dict):
                continue
            if node.get("type") == 1:
                sig = SafeView._button_row_signature(node)
                if sig:
                    sigs.add(sig)
            elif node.get("type") in (17, 24) and isinstance(node.get("components"), list):
                sigs.update(SafeLayoutView._collect_layout_button_row_sigs(node["components"]))
        return sigs

    @staticmethod
    def _reflow_layout_action_rows(
        nodes: list[dict],
        max_row_px: Optional[float] = None,
        *,
        _inside_container: bool = False,
        intentional_sigs: Optional[set[tuple[tuple[str, str, str, int], ...]]] = None,
    ) -> list[dict]:
        """SafeLayoutView 트리 내 Container(type 17)·Collapsible(type 24)·루트 ActionRow들을 반응형 정렬하되 의도된 줄 배치는 보존합니다."""
        out: list[dict] = []
        ar_buf: list[dict] = []

        def _flush_ars():
            nonlocal ar_buf
            if not ar_buf:
                return
            intent_idxs: Optional[set[int]] = None
            if intentional_sigs is not None:
                intent_idxs = {
                    idx
                    for idx, ar in enumerate(ar_buf)
                    if SafeView._button_row_signature(ar) in intentional_sigs
                }
            harmonized = SafeView._harmonize_responsive_button_rows(
                ar_buf,
                inside_v2_container=_inside_container,
                max_row_px=max_row_px,
                intentional_rows=intent_idxs,
            )
            out.extend(harmonized)
            ar_buf = []

        for node in (nodes or []):
            if isinstance(node, dict) and node.get("type") == 1:
                ar_buf.append(node)
                continue
            _flush_ars()
            if isinstance(node, dict) and node.get("type") in (17, 24) and isinstance(node.get("components"), list):
                new_c = dict(node)
                new_c["components"] = SafeLayoutView._reflow_layout_action_rows(
                    node["components"],
                    max_row_px=max_row_px,
                    _inside_container=True,
                    intentional_sigs=intentional_sigs,
                )
                out.append(new_c)
            else:
                out.append(node)
        _flush_ars()
        return out

    @staticmethod
    def _apply_layout_collapsibles(comps: list[dict], rules: Sequence[dict]) -> list[dict]:
        """SafeLayoutView Container 내부의 지정 TextDisplay를 V2 Collapsible(type 24)로 안전하게 변환합니다."""
        if not isinstance(comps, list) or not rules:
            return comps
        rule_map: dict[str, dict] = {}
        for r in rules:
            if isinstance(r, dict) and isinstance(r.get("match_content"), str) and r["match_content"]:
                rule_map[r["match_content"]] = r
        if not rule_map:
            return comps
        cur_budget = _count_v2_components(comps)
        out: list[dict] = []
        for node in comps:
            if isinstance(node, dict) and node.get("type") == 17 and isinstance(node.get("components"), list):
                new_kids: list[dict] = []
                changed = False
                for kid in node["components"]:
                    if isinstance(kid, dict) and kid.get("type") == 10 and kid.get("content") in rule_map:
                        spec = rule_map[kid["content"]]
                        coll = build_v2_collapsible(spec.get("items") or [])
                        lead_txt = str(spec.get("lead_content") or "").strip()
                        if coll is not None:
                            added_cost = _count_v2_components([coll]) + (1 if lead_txt else 0) - 1
                            if cur_budget + added_cost <= 40:
                                if lead_txt:
                                    new_kids.append({"type": 10, "content": lead_txt})
                                new_kids.append(coll)
                                cur_budget += added_cost
                                changed = True
                                continue
                    new_kids.append(kid)
                if changed:
                    new_node = dict(node)
                    new_node["components"] = new_kids
                    out.append(new_node)
                    continue
            out.append(node)
        return out

    def to_components(self):
        self._normalize_layout_children()
        comps = super().to_components()
        orig_row_sigs = self._collect_layout_button_row_sigs(comps) if isinstance(comps, list) else set()
        if (
            _is_v2_collapsible_enabled()
            and not getattr(self, "_v2_collapsible_disabled", False)
            and getattr(self, "_v2_layout_collapsibles", None)
        ):
            comps = self._apply_layout_collapsibles(comps, self._v2_layout_collapsibles)
        if (getattr(self, "_v2_collapsible_disabled", False) or not _is_v2_collapsible_enabled()) and has_v2_collapsible(comps):
            comps = flatten_v2_collapsibles(comps)
        if (
            _is_v2_overflow_enabled()
            and not getattr(self, "_v2_overflow_disabled", False)
            and getattr(self, "_v2_overflow_menus", ())
        ):
            comps = apply_v2_overflow_menus_in_tree(
                comps,
                self._v2_overflow_menus,
                descriptions=getattr(self, "_v2_overflow_descriptions", None) or None,
            )
        if bool(getattr(self, "_v2_preserve_button_layout", False)):
            return comps
        if isinstance(comps, list) and comps:
            comps = self._reflow_layout_action_rows(comps, intentional_sigs=orig_row_sigs)
        return comps

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        self._last_interaction = interaction
        if self.message is None and getattr(interaction, "message", None) is not None:
            self.message = interaction.message
        uid = getattr(getattr(interaction, "user", None), "id", 0) or 0
        u_obj = getattr(interaction, "user", None)
        if uid and u_obj is not None:
            register_plain_mention_name(uid, getattr(u_obj, "display_name", None) or getattr(u_obj, "name", None), "user")
        ch_obj = getattr(interaction, "channel", None)
        ch_id = getattr(ch_obj, "id", 0) or 0
        if ch_id and getattr(ch_obj, "name", None):
            register_plain_mention_name(ch_id, ch_obj.name, "channel")
        gid = getattr(interaction, "guild_id", 0) or (interaction.guild.id if getattr(interaction, "guild", None) else 0)
        client = getattr(interaction, "client", None)
        blacklisted = is_user_blacklisted(uid) or (bool(gid) and is_guild_blacklisted(gid))
        hot_reloading = bool(getattr(client, "_hot_reload_in_progress", False))
        maint = get_maintenance_mode()
        maint_enabled = bool(maint.get("enabled"))
        if not (blacklisted or hot_reloading or maint_enabled):
            return True
        if await is_bot_owner_interaction(interaction):
            return True
        if blacklisted:
            await safe_send_response(
                interaction,
                "🚫 운영 정책에 따라 현재 봇 이용이 제한되어 있어요.\n-# 문의가 필요하시면 서버 관리자 또는 봇 운영진에게 알려주세요.",
                ephemeral=True,
            )
            return False
        if hot_reloading:
            await safe_send_response(
                interaction,
                "🚧 **봇 기능을 새로 반영하는 중이에요!**\n-# 5초 정도 뒤에 버튼을 다시 눌러 주세요.",
                ephemeral=True,
            )
            return False
        await safe_send_response(
            interaction,
            build_maintenance_block_message(maint),
            ephemeral=True,
        )
        return False

    def get_action_lock(self) -> asyncio.Lock:
        lock = getattr(self, "_action_lock", None)
        if lock is None:
            lock = asyncio.Lock()
            self._action_lock = lock
        return lock

    async def confirm_destructive_action(
        self,
        interaction: discord.Interaction,
        action_key: str,
        warning_text: str,
        window_sec: float = 15.0,
    ) -> bool:
        now_m = time.monotonic()
        arm_map = getattr(self, "_destructive_confirm_arms", None)
        if not isinstance(arm_map, dict):
            arm_map = {}
            self._destructive_confirm_arms = arm_map
        uid = getattr(getattr(interaction, "user", None), "id", 0)
        key = (str(action_key), int(uid or 0))
        if now_m > float(arm_map.get(key, 0.0) or 0.0):
            if len(arm_map) > 100:
                arm_map.clear()
            arm_map[key] = now_m + float(window_sec)
            await safe_send_response(interaction, warning_text, ephemeral=True)
            return False
        arm_map.pop(key, None)
        return True

    async def on_error(self, interaction: discord.Interaction, error: Exception, item: discord.ui.Item):
        import traceback
        item_label = getattr(item, "custom_id", None) or getattr(item, "label", None) or type(item).__name__
        err_code = getattr(error, "code", None)
        if isinstance(error, discord.HTTPException) and err_code == 10062:
            try:
                interaction._norosi_expired_10062 = True
            except Exception:
                pass
            print(f"ℹ️ [만료 인터랙션 무시(10062)] {type(self).__name__}.{item_label}: 디스코드 응답 제한(3초)이 초과된 요청입니다.", flush=True)
            return
        if isinstance(error, discord.InteractionResponded) or (isinstance(error, discord.HTTPException) and err_code == 40060):
            print(f"ℹ️ [중복 응답 무시(40060)] {type(self).__name__}.{item_label}: 이미 처리된 인터랙션입니다.", flush=True)
            return
        print(f"⚠️ [UI LayoutView 버튼 오류] {type(self).__name__}.{item_label}: {type(error).__name__}: {error}", flush=True)
        traceback.print_exc()
        if not isinstance(error, (discord.Forbidden, discord.NotFound, discord.HTTPException)):
            record_runtime_error(f"{type(self).__name__}.{item_label}", error)
        msg = format_user_error(error, action="버튼 처리")
        try:
            await safe_send_response(interaction, msg, ephemeral=True)
        except Exception:
            pass

    async def on_timeout(self):
        if self.timeout is None or getattr(self, "_norosi_superseded", False):
            return
        if self.message is not None:
            try:
                vs = getattr(getattr(self.message, "_state", None), "_view_store", None)
                cur_v = getattr(vs, "_synced_message_views", {}).get(self.message.id) if vs is not None else None
                if cur_v is not None and cur_v is not self:
                    return
            except Exception:
                pass
        for child in list(self.walk_children()):
            if hasattr(child, "disabled"):
                child.disabled = True
        try:
            if self.message is not None:
                await self.message.edit(view=self)
                return
        except Exception:
            pass
        try:
            if self._last_interaction is not None:
                await self._last_interaction.edit_original_response(view=self)
        except Exception:
            pass


def extract_message_text(msg: Any) -> str:
    """V1 Embed 또는 Components V2 TextDisplay 트리에서 메시지 본문 텍스트를 안전하게 추출합니다."""
    if msg is None:
        return ""
    embeds = getattr(msg, "embeds", None) or []
    if embeds:
        parts: list[str] = []
        for emb in embeds:
            if getattr(emb, "title", None):
                parts.append(str(emb.title))
            if getattr(emb, "description", None):
                parts.append(str(emb.description))
            for f in (getattr(emb, "fields", None) or []):
                f_name = getattr(f, "name", "") or ""
                f_val = getattr(f, "value", "") or ""
                if f_name or f_val:
                    parts.append(f"{f_name}\n{f_val}".strip())
            footer = getattr(emb, "footer", None)
            if footer and getattr(footer, "text", None):
                parts.append(str(footer.text))
        return "\n\n".join(p for p in parts if p)

    collected: list[str] = []

    def _walk(node: Any) -> None:
        if node is None:
            return
        if isinstance(node, (list, tuple)):
            for it in node:
                _walk(it)
            return
        if isinstance(node, dict):
            ntype = node.get("type")
            if ntype == 10 and node.get("content"):
                collected.append(str(node["content"]))
            elif ntype == 24 and isinstance(node.get("items"), list):
                def _collect_item_txt(sub_n: Any, out: list[str]) -> None:
                    if isinstance(sub_n, (list, tuple)):
                        for it2 in sub_n:
                            _collect_item_txt(it2, out)
                    elif isinstance(sub_n, dict):
                        if sub_n.get("type") == 10 and sub_n.get("content"):
                            out.append(str(sub_n["content"]))
                        if sub_n.get("components"):
                            _collect_item_txt(sub_n["components"], out)

                for item in node["items"]:
                    if not isinstance(item, dict):
                        continue
                    lbl = str(item.get("label") or "").strip()
                    sub_parts: list[str] = []
                    _collect_item_txt(item.get("components") or [], sub_parts)
                    body_joined = "\n\n".join(p for p in sub_parts if p).strip()
                    if lbl and body_joined:
                        collected.append(f"### {lbl}\n{body_joined}")
                    elif lbl:
                        collected.append(f"### {lbl}")
                    elif body_joined:
                        collected.append(body_joined)
                return
            if node.get("accessory"):
                _walk(node["accessory"])
            if node.get("components"):
                _walk(node["components"])
            return
        c_type = getattr(node, "type", None)
        if c_type == discord.ComponentType.text_display or isinstance(node, discord.ui.TextDisplay):
            txt = getattr(node, "content", None)
            if txt:
                collected.append(str(txt))
            return
        raw_data_attr = getattr(node, "_raw_data", None)
        if isinstance(raw_data_attr, dict) and raw_data_attr.get("type") == 24:
            _walk(raw_data_attr)
            return
        c_items_attr = getattr(node, "items", None)
        if c_items_attr and isinstance(c_items_attr, (list, tuple)):
            for it in c_items_attr:
                it_lbl = getattr(it, "label", None)
                it_comps = getattr(it, "components", None)
                if it_lbl:
                    collected.append(f"### {it_lbl}")
                if it_comps:
                    _walk(it_comps)
        acc = getattr(node, "accessory", None)
        if acc is not None:
            _walk(acc)
        kids = getattr(node, "children", None)
        if kids:
            _walk(kids)
        comps = getattr(node, "components", None)
        if comps:
            _walk(comps)

    _walk(getattr(msg, "components", None) or [])
    return "\n\n".join(p for p in collected if p)


_V2_COLLAPSIBLE_API_ENABLED: bool = True
_V2_COLLAPSIBLE_DISABLED_UNTIL: float = 0.0
_V2_OVERFLOW_API_ENABLED: bool = True
_V2_OVERFLOW_DISABLED_UNTIL: float = 0.0
_PLAIN_MENTION_NAME_CACHE: OrderedDict[str, str] = OrderedDict()
_PLAIN_MENTION_NAME_LOCK = threading.Lock()
_MAX_PLAIN_MENTION_CACHE_SIZE: int = 2000

_RE_COLLAPSIBLE_MD_LINK = re.compile(r"\[([^\]]+)\]\(https?://[^)]+\)")
_RE_COLLAPSIBLE_CUSTOM_EMOJI = re.compile(r"<a?:[A-Za-z0-9_]+:\d+>")
_RE_COLLAPSIBLE_USER_MENTION_WITH_NAME = re.compile(r"<@!?(\d+)>\s*\(\s*`?([^)`\n]{1,40}?)`?\s*\)")
_RE_COLLAPSIBLE_USER_MENTION = re.compile(r"<@!?(\d+)>")
_RE_COLLAPSIBLE_CHANNEL_MENTION = re.compile(r"<#(\d+)>")
_RE_COLLAPSIBLE_ROLE_MENTION = re.compile(r"<@&(\d+)>")
_RE_COLLAPSIBLE_TIMESTAMP = re.compile(r"<t:(\d+)(?::([tTdDfFR]))?>")
_RE_COLLAPSIBLE_MD_SYNTAX = re.compile(r"(?:\*\*|__|~~|`+|\|\|)")
_RE_COLLAPSIBLE_ITALIC = re.compile(r"(?<!\*)\*([^*\n]+?)\*(?!\*)")
_RE_COLLAPSIBLE_HEADING = re.compile(r"^\s*(?:-#|#{1,6}|>+)\s*")
_RE_COLLAPSIBLE_MULTI_SPACE = re.compile(r"\s+")
_RE_DESC_MD_SECTION_HDR = re.compile(r"^\s*#{2,3}\s+(.+?)\s*$")
_RE_DESC_BOLD_SECTION_HDR = re.compile(
    r"^\s*(?!•|-\s|\*\s|└|├|│|>\s)(?P<prefix>(?:[^\w\s*`•\-└├│>]{1,4}\s*)?)\*\*(?P<title>[^*\n]{2,92})\*\*[:：]?\s*$"
)
_RE_DESC_DIVIDER_LINE = re.compile(r"^\s*[━─═—\-_]{4,}\s*$")
_LEADING_UNICODE_EMOJI_SPLIT_RE = re.compile(
    r"^([\U0001F300-\U0001FAFF\u2600-\u27BF\u2300-\u23FF\u2B00-\u2BFF][\uFE0F\uFE0E\u20E3\u200D\U0001F300-\U0001FAFF]*)\s+(.+)$"
)


def register_plain_mention_name(entity_id: Any, name: Any, kind: str = "user") -> None:
    """Collapsible 요약 등 순수 텍스트 영역에서 <@ID>/<#ID>/<@&ID>를 사람이 읽을 수 있는 이름으로 치환하기 위한 캐시에 등록합니다."""
    if not entity_id or not name:
        return
    clean_id = str(entity_id).strip()
    clean_name = str(name).strip().lstrip("@#").strip()
    if not clean_id or not clean_name:
        return
    prefix = (str(kind or "user")[:1] or "u").lower()
    if prefix not in ("u", "c", "r"):
        prefix = "u"
    if prefix == "c" and clean_name == "___hidden___":
        return
    key = f"{prefix}:{clean_id}"
    is_placeholder = clean_name.startswith("User(") and clean_name.endswith(")")
    with _PLAIN_MENTION_NAME_LOCK:
        existing = _PLAIN_MENTION_NAME_CACHE.get(key)
        if existing and is_placeholder:
            return
        _PLAIN_MENTION_NAME_CACHE[key] = clean_name[:40]
        _PLAIN_MENTION_NAME_CACHE.move_to_end(key)
        while len(_PLAIN_MENTION_NAME_CACHE) > _MAX_PLAIN_MENTION_CACHE_SIZE:
            _PLAIN_MENTION_NAME_CACHE.popitem(last=False)


def _resolve_plain_mention_user_name(uid_str: str) -> str:
    """메모리 캐시 및 읽기 전용 데이터 스냅샷에서 유저 ID의 표시 닉네임을 조회합니다 (디스크 I/O 없음)."""
    if not uid_str:
        return ""
    with _PLAIN_MENTION_NAME_LOCK:
        cached = _PLAIN_MENTION_NAME_CACHE.get(f"u:{uid_str}")
        if cached and not (cached.startswith("User(") and cached.endswith(")")):
            _PLAIN_MENTION_NAME_CACHE.move_to_end(f"u:{uid_str}")
            return cached
    fallback_name = cached or ""
    try:
        data = get_cached_data_ro()
        if isinstance(data, dict):
            candidates: list[str] = []
            # 1) user_profiles
            prof = as_dict(as_dict(data.get("user_profiles")).get(uid_str))
            if prof:
                att = as_dict(prof.get("attendance"))
                for v in (att.get("user_name"), prof.get("display_name"), prof.get("name")):
                    if isinstance(v, str) and v.strip():
                        candidates.append(v.strip())
            # 2) users
            usr = as_dict(as_dict(data.get("users")).get(uid_str))
            if usr:
                for v in (usr.get("display_name"), usr.get("user_name"), usr.get("name")):
                    if isinstance(v, str) and v.strip():
                        candidates.append(v.strip())
            # 3) guild_attendance
            g_att_root = as_dict(data.get("guild_attendance"))
            for g_map in g_att_root.values():
                info = as_dict(as_dict(g_map).get(uid_str))
                v = info.get("user_name")
                if isinstance(v, str) and v.strip():
                    candidates.append(v.strip())
            # 4) server_birthdays / birthdays
            for b_root_key in ("server_birthdays", "birthdays"):
                b_root = data.get(b_root_key)
                if isinstance(b_root, dict):
                    vals = b_root.values()
                    for b_val in vals:
                        entries = b_val if isinstance(b_val, list) else (list(b_val.values()) if isinstance(b_val, dict) else [b_val])
                        for ent in entries:
                            if isinstance(ent, dict) and str(ent.get("user_id") or "") == uid_str:
                                v = ent.get("user_name")
                                if isinstance(v, str) and v.strip():
                                    candidates.append(v.strip())
            # 5) gacha_users / fishing_users
            for bucket_key in ("gacha_users", "fishing_users"):
                b_map = as_dict(data.get(bucket_key))
                for g_map in b_map.values():
                    u_rec = as_dict(as_dict(g_map).get(uid_str))
                    v = u_rec.get("user_name")
                    if isinstance(v, str) and v.strip():
                        candidates.append(v.strip())

            for cand in candidates:
                if not (cand.startswith("User(") and cand.endswith(")")):
                    register_plain_mention_name(uid_str, cand, "user")
                    return cand[:40]
            if not fallback_name and candidates:
                fallback_name = candidates[0][:40]
    except Exception:
        pass
    return fallback_name


def strip_v2_collapsible_plain_text(text: Any, max_len: int = 100, *, strip_trailing_colon: bool = False) -> str:
    """Discord Collapsible(type 24) label/description용 마크다운·커스텀 이모지·멘션·타임스탬프 순수 텍스트 정규화(최대 100자)."""
    s = str(text or "").replace("\u200b", "").replace("\u200c", "").replace("\u200d", "").strip()
    if not s:
        return ""

    def _replace_user_with_name(m: re.Match) -> str:
        uid_s, uname = m.group(1), m.group(2).strip()
        if uname:
            register_plain_mention_name(uid_s, uname, "user")
            return f"@{uname}"
        resolved = _resolve_plain_mention_user_name(uid_s)
        return f"@{resolved}" if resolved else "@멤버"

    def _replace_user(m: re.Match) -> str:
        resolved = _resolve_plain_mention_user_name(m.group(1))
        return f"@{resolved}" if resolved else "@멤버"

    def _replace_channel(m: re.Match) -> str:
        with _PLAIN_MENTION_NAME_LOCK:
            cname = _PLAIN_MENTION_NAME_CACHE.get(f"c:{m.group(1)}", "")
        return f"#{cname}" if cname else "#채널"

    def _replace_role(m: re.Match) -> str:
        with _PLAIN_MENTION_NAME_LOCK:
            rname = _PLAIN_MENTION_NAME_CACHE.get(f"r:{m.group(1)}", "")
        return f"@{rname}" if rname else "@역할"

    def _replace_ts(m: re.Match) -> str:
        try:
            ts_int = int(m.group(1))
            fmt = m.group(2) or "f"
            dt = datetime.datetime.fromtimestamp(ts_int, tz=KST)
            if fmt in ("t", "T"):
                return dt.strftime("%H:%M")
            if fmt in ("d", "D"):
                return dt.strftime("%Y-%m-%d")
            return dt.strftime("%m/%d %H:%M")
        except Exception:
            return ""

    s = _RE_COLLAPSIBLE_USER_MENTION_WITH_NAME.sub(_replace_user_with_name, s)
    s = _RE_COLLAPSIBLE_USER_MENTION.sub(_replace_user, s)
    s = _RE_COLLAPSIBLE_CHANNEL_MENTION.sub(_replace_channel, s)
    s = _RE_COLLAPSIBLE_ROLE_MENTION.sub(_replace_role, s)
    s = _RE_COLLAPSIBLE_TIMESTAMP.sub(_replace_ts, s)
    s = _RE_COLLAPSIBLE_MD_LINK.sub(r"\1", s)
    s = _RE_COLLAPSIBLE_CUSTOM_EMOJI.sub("", s)
    lines = [_RE_COLLAPSIBLE_HEADING.sub("", ln).strip() for ln in s.splitlines()]
    s = " ".join(ln for ln in lines if ln)
    s = _RE_COLLAPSIBLE_MD_SYNTAX.sub("", s)
    s = _RE_COLLAPSIBLE_ITALIC.sub(r"\1", s)
    s = _RE_COLLAPSIBLE_MULTI_SPACE.sub(" ", s).strip()
    if strip_trailing_colon:
        s = s.rstrip(":：").strip()
    if len(s) > max_len:
        s = s[: max(1, max_len - 1)].rstrip() + "…"
    return s


def _is_v2_overflow_enabled() -> bool:
    """현재 Discord API Overflow Menu(type 25/26) 전송이 활성화되어 있는지 반환합니다(일시 쿨다운 포함)."""
    if not _V2_OVERFLOW_API_ENABLED:
        return False
    if _V2_OVERFLOW_DISABLED_UNTIL > 0.0 and time.monotonic() < _V2_OVERFLOW_DISABLED_UNTIL:
        return False
    return True


def _button_dict_to_menu_action_item(btn: dict, descriptions: Optional[dict[str, str]] = None) -> Optional[dict]:
    """Button(type 2) 딕셔너리를 Discord Overflow Menu용 Menu Action Item(type 26)으로 변환합니다."""
    if not isinstance(btn, dict) or btn.get("type") != 2:
        return None
    raw_style = int(btn.get("style", 1) or 1)
    url = btn.get("url")
    cid = str(btn.get("custom_id") or "").strip()
    is_link = (raw_style == 5) or bool(url)
    if is_link:
        if not url or not str(url).startswith(("http://", "https://")):
            return None
        mi_style = 3
    else:
        if not cid:
            return None
        mi_style = 2 if raw_style == 4 else 1

    raw_lbl = str(btn.get("label") or "").strip()
    emoji_obj = btn.get("emoji")
    if not emoji_obj and raw_lbl:
        m_em = _LEADING_UNICODE_EMOJI_SPLIT_RE.match(raw_lbl)
        if m_em:
            emoji_obj = {"name": m_em.group(1)}
            lbl_text = m_em.group(2).strip()
        else:
            lbl_text = raw_lbl
    else:
        lbl_text = raw_lbl
    lbl_text = (lbl_text or raw_lbl or "메뉴")[:80]

    item: dict[str, Any] = {
        "type": 26,
        "style": mi_style,
        "label": lbl_text,
    }
    if is_link:
        item["url"] = str(url)[:512]
    else:
        item["custom_id"] = cid[:100]
    if isinstance(emoji_obj, dict) and (emoji_obj.get("name") or emoji_obj.get("id")):
        item["emoji"] = dict(emoji_obj)
    if btn.get("disabled"):
        item["disabled"] = True

    desc_raw = None
    if descriptions:
        cid_suffix = cid.rsplit(":", 1)[-1] if cid else ""
        desc_raw = (
            descriptions.get(cid)
            or (descriptions.get(cid_suffix) if cid_suffix else None)
            or descriptions.get(raw_lbl)
            or descriptions.get(lbl_text)
        )
    if not desc_raw:
        desc_raw = _infer_v2_overflow_description(btn)
    if desc_raw:
        desc_clean = strip_v2_collapsible_plain_text(desc_raw, max_len=100)
        if desc_clean:
            item["description"] = desc_clean
    return item


def build_v2_overflow_menu(
    groups_spec: Sequence[tuple[str, Sequence[dict]]],
    *,
    descriptions: Optional[dict[str, str]] = None,
) -> Optional[dict]:
    """Discord API Components V2 Overflow Menu(type 25) 딕셔너리를 생성합니다 (1~8 그룹, 전체 2~8 항목)."""
    valid_groups: list[dict] = []
    seen_cids: set[str] = set()
    total_items = 0
    for raw_grp_lbl, btns in (groups_spec or []):
        if len(valid_groups) >= 8 or total_items >= 8:
            break
        grp_items: list[dict] = []
        for btn in (btns or []):
            if total_items >= 8:
                break
            mi = _button_dict_to_menu_action_item(btn, descriptions=descriptions)
            if not mi:
                continue
            cid = mi.get("custom_id")
            if cid:
                if cid in seen_cids:
                    continue
                seen_cids.add(cid)
            grp_items.append(mi)
            total_items += 1
        if grp_items:
            grp_obj: dict[str, Any] = {"components": grp_items}
            grp_lbl = strip_v2_collapsible_plain_text(raw_grp_lbl, max_len=80)
            if grp_lbl:
                grp_obj["label"] = grp_lbl
            valid_groups.append(grp_obj)
    if total_items < 2 or not valid_groups:
        return None
    return {"type": 25, "groups": valid_groups}


def _match_button_dict(btn: dict, target: str) -> bool:
    if not isinstance(btn, dict) or btn.get("type") != 2 or not target:
        return False
    cid = str(btn.get("custom_id") or "")
    lbl = str(btn.get("label") or "")
    url = str(btn.get("url") or "")
    is_link = (int(btn.get("style", 1) or 1) == 5) or bool(url)
    if cid and (cid == target or cid.endswith(f":{target}")):
        return True
    if lbl and target == lbl:
        return True
    if is_link:
        if target in ("link", "*"):
            return True
        if target.startswith("url:"):
            sub = target[4:].strip().lower()
            if sub and sub in url.lower():
                return True
        if lbl and not cid and target.lower() in lbl.lower():
            return True
    return False


_V2_PAGE_BTN_LABELS = frozenset({
    "◀", "▶", "⏮", "⏭", "⬅", "➡", "⏪", "⏩",
    "-5", "+5", "-10", "+10", "이전", "다음",
    "◀ 이전", "다음 ▶", "⬅ 이전", "다음 ➡",
})
_V2_PAGE_COUNTER_RE = re.compile(r"^\s*(?:📄\s*)?\d+\s*/\s*\d+\s*$")
_V2_AUTO_DANGER_KWS = (
    "delete", "삭제", "remove", "제거", "clear", "비우기", "초기화", "reset",
    "revoke", "회수", "cancel", "취소", "stop", "중지", "종료", "sell_all",
    "전체판매", "해제", "마감",
)
_V2_AUTO_UTIL_KWS = (
    "refresh", "새로고침", "갱신", "back_to_", "돌아가기", "설정", "목록으로",
    "처음으로", "미리보기", "preview", "download", "다운로드", "검색", "search",
    "권한", "도움말", "알림", "테마", "시세", "환전", "도감", "가방", "보관함",
    "수족관", "대회", "정리", "cleanup", "복원", "gc_collect", "check_version",
    "호출", "ping", "스크랩", "공유", "export", "대화록",
)
_V2_AUTO_DESC_RULES: tuple[tuple[tuple[str, ...], str], ...] = (
    (("새로고침", "갱신", "refresh"), "현재 화면의 최신 상태를 다시 불러옵니다."),
    (("돌아가기", "목록으로", "처음으로", "back_to_"), "이전 화면이나 기본 목록으로 돌아갑니다."),
    (("설정", "config", "setting"), "세부 설정 옵션을 확인하거나 변경합니다."),
    (("미리보기", "preview"), "현재 설정 내용을 미리 확인합니다."),
    (("검색", "search"), "키워드로 원하는 항목을 검색합니다."),
    (("다운로드", "download", "export", "대화록"), "데이터 또는 기록을 파일로 저장·다운로드합니다."),
    (("도움말", "help"), "관련 사용법 및 안내를 확인합니다."),
    (("알림", "notify", "reminder"), "알림 및 수신 설정을 관리합니다."),
    (("테마", "theme"), "표시 테마나 스타일을 전환합니다."),
    (("보관함", "가방", "inv", "bag"), "보유 중인 항목 보관함을 엽니다."),
    (("도감", "pokedex", "dex"), "수집 현황 도감을 확인합니다."),
    (("상점", "shop"), "관련 상점 메뉴를 엽니다."),
    (("랭킹", "rank"), "순위 및 기록 보드를 확인합니다."),
    (("시세", "market"), "현재 시세 정보를 확인합니다."),
    (("환전", "exchange"), "재화 환전·교환 메뉴로 이동합니다."),
    (("정리", "cleanup"), "불필요하거나 빈 항목을 정리합니다."),
    (("호출", "ping"), "참여 중인 대상 멤버를 호출합니다."),
    (("공유", "share"), "현재 항목을 공유합니다."),
    (("복원", "restore"), "이전 상태를 복원합니다."),
    (("추가", "등록", "add", "create"), "새 항목을 추가하거나 등록합니다."),
    (("수정", "편집", "edit", "rename"), "선택한 항목의 내용을 수정합니다."),
    (("정렬", "sort", "역순", "셔플", "shuffle"), "목록 정렬 순서나 배치를 변경합니다."),
    (("필터", "filter", "분류"), "표시 조건이나 필터를 전환합니다."),
    (("이동", "move", "점프", "jump"), "항목 위치나 화면을 이동합니다."),
    (("복사", "copy", "링크", "url"), "관련 링크나 정보를 확인·복사합니다."),
    (("수령", "claim", "보상", "reward"), "달성한 보상을 수령합니다."),
    (("교환", "거래", "trade", "convert", "전환"), "항목 교환·전환 작업을 실행합니다."),
    (("재생", "play", "음성", "voice"), "음성채널 재생 관련 작업을 실행합니다."),
    (("공개", "reveal", "결과"), "현재 라운드 또는 결과를 공개합니다."),
    (("초기화", "reset", "리셋", "비우기", "clear"), "현재 상태나 목록을 초기화합니다."),
    (("삭제", "제거", "delete", "remove"), "선택한 항목을 삭제합니다."),
    (("취소", "종료", "닫기", "cancel", "stop", "close"), "진행 중인 작업을 종료하거나 취소합니다."),
    (("열기", "재개", "reopen", "open"), "관련 패널이나 상태를 다시 엽니다."),
    (("정보", "상세", "info", "detail", "상태"), "상세 정보와 현재 상태를 확인합니다."),
)


def _infer_v2_overflow_description(btn: dict) -> str:
    """자동 Overflow Menu 항목(type 26)의 간결한 1줄 한국어 설명(<=100자)을 생성합니다."""
    if not isinstance(btn, dict):
        return ""
    raw_style = int(btn.get("style", 1) or 1)
    if raw_style == 5 or btn.get("url"):
        return "외부 안내 페이지로 이동합니다."
    if raw_style == 4:
        return "선택한 항목이나 설정을 삭제·초기화합니다."
    cid_sfx = str(btn.get("custom_id") or "").rsplit(":", 1)[-1].lower()
    raw_lbl = str(btn.get("label") or "").strip()
    m_em = _LEADING_UNICODE_EMOJI_SPLIT_RE.match(raw_lbl)
    clean_lbl = (m_em.group(2).strip() if m_em else raw_lbl) or raw_lbl or "메뉴"
    haystack = f"{cid_sfx} {clean_lbl.lower()}"
    for kws, desc in _V2_AUTO_DESC_RULES:
        if any(kw in haystack for kw in kws):
            return desc[:100]
    return strip_v2_collapsible_plain_text(f"{clean_lbl} 작업을 실행합니다.", max_len=100)


def apply_v2_auto_overflow_menu(
    action_rows: list[dict],
    *,
    protected_cids: Optional[set[str]] = None,
) -> list[dict]:
    """명시적 _v2_overflow_menus가 없는 SafeView의 보조/링크/위험 버튼을 자동으로 Overflow Menu(type 25)로 정돈합니다."""
    if not action_rows:
        return action_rows
    protected = set(protected_cids or ())
    all_btns: list[dict] = []
    for row in action_rows:
        if not isinstance(row, dict):
            continue
        for comp in (row.get("components") or []):
            if isinstance(comp, dict) and comp.get("type") == 2:
                all_btns.append(comp)
    total_btns = len(all_btns)
    if total_btns < 5:
        return action_rows

    link_btns: list[tuple[str, dict]] = []
    danger_btns: list[tuple[str, dict]] = []
    util_btns: list[tuple[str, dict]] = []

    for btn in all_btns:
        if btn.get("disabled"):
            continue
        cid = str(btn.get("custom_id") or "")
        if cid and cid in protected:
            continue
        raw_lbl = str(btn.get("label") or "").strip()
        if raw_lbl in _V2_PAGE_BTN_LABELS or _V2_PAGE_COUNTER_RE.match(raw_lbl):
            continue
        raw_style = int(btn.get("style", 1) or 1)
        url = str(btn.get("url") or "")
        cid_sfx = cid.rsplit(":", 1)[-1].lower() if cid else ""
        haystack = f"{cid_sfx} {raw_lbl.lower()}"

        if raw_style == 5 and url.startswith(("http://", "https://")):
            link_btns.append((raw_lbl or "link", btn))
            continue
        if not cid:
            continue
        if raw_style == 4 and any(kw in haystack for kw in _V2_AUTO_DANGER_KWS):
            danger_btns.append((cid, btn))
            continue
        if any(kw in haystack for kw in _V2_AUTO_UTIL_KWS):
            util_btns.append((cid, btn))

    if not protected:
        # Hero CTA가 없는 뷰에서는 최소 1개 이상의 인라인 버튼이 남도록 보장합니다.
        max_absorb = max(0, total_btns - 1)
    else:
        max_absorb = total_btns
    max_absorb = min(max_absorb, 8)
    if max_absorb < 2:
        return action_rows

    chosen_util: list[tuple[str, dict]] = []
    chosen_link: list[tuple[str, dict]] = []
    chosen_danger: list[tuple[str, dict]] = []
    picked = 0
    for bucket, out in ((util_btns, chosen_util), (link_btns, chosen_link), (danger_btns, chosen_danger)):
        for item in bucket:
            if picked >= max_absorb:
                break
            out.append(item)
            picked += 1

    if picked < 2:
        return action_rows

    groups_spec: list[tuple[str, list[str]]] = []
    auto_descs: dict[str, str] = {}
    for g_lbl, items in (
        ("⚙️ 관리·유틸", chosen_util),
        ("🔗 외부 링크", chosen_link),
        ("⚠️ 위험 작업", chosen_danger),
    ):
        if items:
            targets: list[str] = []
            for key, btn in items:
                targets.append(key)
                desc = _infer_v2_overflow_description(btn)
                if desc:
                    auto_descs[key] = desc
                    if btn.get("label"):
                        auto_descs[str(btn["label"])] = desc
            groups_spec.append((g_lbl, targets))

    if not groups_spec:
        return action_rows
    return apply_v2_overflow_menus(
        action_rows,
        [{"groups": groups_spec}],
        descriptions=auto_descs,
        protected_cids=protected,
    )


def apply_v2_overflow_menus_in_tree(
    nodes: list[dict],
    menu_specs: Sequence[dict],
    *,
    descriptions: Optional[dict[str, str]] = None,
    protected_cids: Optional[set[str]] = None,
) -> list[dict]:
    """Container(type 17) 등 V2 컴포넌트 트리 내부의 ActionRow(type 1)들에 Overflow Menu(type 25)를 안전하게 적용합니다."""
    if not isinstance(nodes, list) or not menu_specs:
        return nodes

    out_nodes: list[dict] = []
    ar_indices: list[int] = []
    ar_slice: list[dict] = []

    for node in nodes:
        if isinstance(node, dict) and node.get("type") in (17, 24) and isinstance(node.get("components"), list):
            new_c = dict(node)
            new_c["components"] = apply_v2_overflow_menus_in_tree(
                node["components"],
                menu_specs,
                descriptions=descriptions,
                protected_cids=protected_cids,
            )
            out_nodes.append(new_c)
        elif isinstance(node, dict) and node.get("type") == 1:
            ar_indices.append(len(out_nodes))
            ar_slice.append(node)
            out_nodes.append(node)
        else:
            out_nodes.append(node)

    if ar_slice:
        updated_ars = apply_v2_overflow_menus(
            ar_slice,
            menu_specs,
            descriptions=descriptions,
            protected_cids=protected_cids,
        )
        rebuilt: list[dict] = []
        ar_cursor = 0
        ar_pos_set = set(ar_indices)
        for idx, n in enumerate(out_nodes):
            if idx in ar_pos_set:
                if ar_cursor < len(updated_ars):
                    rebuilt.append(updated_ars[ar_cursor])
                    ar_cursor += 1
            else:
                rebuilt.append(n)
        while ar_cursor < len(updated_ars):
            rebuilt.append(updated_ars[ar_cursor])
            ar_cursor += 1
        return rebuilt

    return out_nodes


def apply_v2_overflow_menus(
    action_rows: list[dict],
    menu_specs: Sequence[dict],
    *,
    descriptions: Optional[dict[str, str]] = None,
    protected_cids: Optional[set[str]] = None,
) -> list[dict]:
    """ActionRow의 보조 버튼들을 Overflow Menu(type 25)로 묶어 깔끔한 ⋯ 메뉴로 업그레이드합니다 (버튼 유실 0 보장)."""
    if not action_rows or not menu_specs:
        return action_rows
    protected = set(protected_cids or ())
    work_rows: list[dict] = [
        {"type": r.get("type", 1), "components": [dict(c) for c in (r.get("components") or [])]}
        for r in action_rows
        if isinstance(r, dict)
    ]

    for spec in menu_specs:
        if not isinstance(spec, dict):
            continue
        raw_groups = spec.get("groups") or ()
        if not raw_groups:
            continue
        preferred_row = spec.get("row")
        matched_coords: set[tuple[int, int]] = set()
        resolved_groups: list[tuple[str, list[dict]]] = []

        for grp_lbl, targets in raw_groups:
            grp_btns: list[dict] = []
            for tgt in (targets or ()):
                t_str = str(tgt or "").strip()
                if not t_str:
                    continue
                found_pos: Optional[tuple[int, int]] = None
                for r_i, row in enumerate(work_rows):
                    for c_i, comp in enumerate(row["components"]):
                        if (r_i, c_i) in matched_coords:
                            continue
                        if not isinstance(comp, dict) or comp.get("type") != 2:
                            continue
                        cid = str(comp.get("custom_id") or "")
                        if cid and cid in protected:
                            continue
                        if _match_button_dict(comp, t_str):
                            found_pos = (r_i, c_i)
                            break
                    if found_pos is not None:
                        break
                if found_pos is not None:
                    matched_coords.add(found_pos)
                    grp_btns.append(dict(work_rows[found_pos[0]]["components"][found_pos[1]]))
            if grp_btns:
                resolved_groups.append((str(grp_lbl or ""), grp_btns))

        menu_node = build_v2_overflow_menu(resolved_groups, descriptions=descriptions)
        if menu_node is None:
            continue

        # 매칭된 실제 항목 좌표만 정확히 제거 (8개 한도 초과 버튼은 원본 ActionRow에 그대로 유지!)
        used_cids = {
            mi.get("custom_id")
            for g in menu_node["groups"]
            for mi in g["components"]
            if mi.get("custom_id")
        }
        used_urls = {
            mi.get("url")
            for g in menu_node["groups"]
            for mi in g["components"]
            if mi.get("url")
        }
        next_rows: list[dict] = []
        for r_i, row in enumerate(work_rows):
            kept: list[dict] = []
            for c_i, comp in enumerate(row["components"]):
                if (r_i, c_i) in matched_coords:
                    cid = comp.get("custom_id")
                    u = comp.get("url")
                    if (cid and cid in used_cids) or (u and u in used_urls):
                        continue
                kept.append(comp)
            if kept:
                next_rows.append({"type": row.get("type", 1), "components": kept})

        # Overflow Menu 배치 대상 버튼 ActionRow 탐색 (소형 모바일 V2 폭 → 일반 모바일 폭 → 여유 슬롯(<5) 3단계 반응형 탐색)
        inserted = False
        candidate_indices: list[int] = []
        if isinstance(preferred_row, int) and 0 <= preferred_row < len(next_rows):
            candidate_indices.append(preferred_row)
        for idx_r in range(len(next_rows)):
            if idx_r not in candidate_indices:
                candidate_indices.append(idx_r)
        for budget_px in (V2_RESPONSIVE_REFLOW_PX, 300.0, None):
            if inserted:
                break
            for idx_r in candidate_indices:
                cs = next_rows[idx_r]["components"]
                if len(cs) < 5 and all(c.get("type") in (2, 25) for c in cs):
                    if budget_px is None or estimate_mobile_row_px({"type": 1, "components": cs + [menu_node]}) <= budget_px:
                        cs.append(menu_node)
                        inserted = True
                        break
        if not inserted and len(next_rows) < 5:
            next_rows.append({"type": 1, "components": [menu_node]})
            inserted = True
        if inserted:
            work_rows = next_rows

    return work_rows


def has_v2_overflow_menu(nodes: Any) -> bool:
    """V2 컴포넌트 트리 안에 Overflow Menu(type 25) 노드가 존재하는지 재귀 검사합니다."""
    if nodes is None:
        return False
    if isinstance(nodes, (list, tuple)):
        return any(has_v2_overflow_menu(n) for n in nodes)
    if not isinstance(nodes, dict):
        return False
    if nodes.get("type") == 25:
        return True
    if isinstance(nodes.get("components"), list) and has_v2_overflow_menu(nodes["components"]):
        return True
    if isinstance(nodes.get("accessory"), dict) and has_v2_overflow_menu(nodes["accessory"]):
        return True
    if nodes.get("type") == 24 and isinstance(nodes.get("items"), list):
        for it in nodes["items"]:
            if isinstance(it, dict) and has_v2_overflow_menu(it.get("components")):
                return True
    return False


def flatten_v2_overflow_menus(nodes: Any) -> list[dict]:
    """Overflow Menu(type 25) 노드를 일반 Button(type 2) ActionRow 시퀀스로 안전하게 평탄화합니다."""
    out: list[dict] = []
    for n in (nodes or []):
        if not isinstance(n, dict):
            continue
        ntype = n.get("type")
        if ntype == 1 and isinstance(n.get("components"), list):
            kept_btns: list[dict] = []
            extra_btns: list[dict] = []
            for ch in n["components"]:
                if isinstance(ch, dict) and ch.get("type") == 25:
                    for grp in (ch.get("groups") or []):
                        if isinstance(grp, dict):
                            for mi in (grp.get("components") or []):
                                if isinstance(mi, dict) and mi.get("type") == 26:
                                    extra_btns.append(_menu_action_item_to_button_dict(mi))
                else:
                    kept_btns.append(dict(ch))
            if kept_btns:
                out.append({"type": 1, "components": kept_btns[:5]})
                extra_btns = kept_btns[5:] + extra_btns
            for i in range(0, len(extra_btns), 5):
                out.append({"type": 1, "components": extra_btns[i : i + 5]})
        elif ntype == 9 and isinstance(n.get("accessory"), dict) and n["accessory"].get("type") == 25:
            for ch in (n.get("components") or []):
                if isinstance(ch, dict):
                    out.append(dict(ch))
            extra_btns = []
            for grp in (n["accessory"].get("groups") or []):
                if isinstance(grp, dict):
                    for mi in (grp.get("components") or []):
                        if isinstance(mi, dict) and mi.get("type") == 26:
                            extra_btns.append(_menu_action_item_to_button_dict(mi))
            for i in range(0, len(extra_btns), 5):
                out.append({"type": 1, "components": extra_btns[i : i + 5]})
        elif ntype == 17 and isinstance(n.get("components"), list):
            cp = dict(n)
            cp["components"] = flatten_v2_overflow_menus(n["components"])
            out.append(cp)
        else:
            out.append(dict(n))
    return out


def _menu_action_item_to_button_dict(mi: dict) -> dict:
    raw_style = int(mi.get("style", 1) or 1)
    btn: dict[str, Any] = {
        "type": 2,
        "style": 5 if raw_style == 3 else (4 if raw_style == 2 else 2),
        "label": str(mi.get("label") or "버튼")[:80],
    }
    if raw_style == 3 and mi.get("url"):
        btn["url"] = str(mi["url"])
    elif mi.get("custom_id"):
        btn["custom_id"] = str(mi["custom_id"])[:100]
    if mi.get("emoji"):
        btn["emoji"] = dict(mi["emoji"])
    if mi.get("disabled"):
        btn["disabled"] = True
    return btn


def _split_v2_description_sections(desc: str) -> tuple[str, list[tuple[str, str]]]:
    """마크다운 섹션 헤더(### / ## / 단독 **제목**)로 구성된 Embed description을 (상단 요약, [(섹션명, 본문), ...])로 분리합니다."""
    if not desc or not str(desc).strip():
        return "", []
    lines = str(desc).splitlines()
    in_code = False
    headings: list[tuple[int, str, bool]] = []  # (line_idx, heading_text, is_markdown_h)

    for idx, raw_ln in enumerate(lines):
        s = raw_ln.strip()
        if s.startswith("```"):
            in_code = not in_code
            continue
        if in_code or not s:
            continue
        m_md = _RE_DESC_MD_SECTION_HDR.match(raw_ln)
        if m_md:
            title_txt = m_md.group(1).strip()
            if title_txt:
                headings.append((idx, title_txt, True))
            continue
        # 단독 굵은 제목 줄(**제목** 또는 💬 **1. 제목:**): 직전 줄이 문서 시작·빈 줄·구분선일 때만 섹션 헤더로 인정
        prev_ok = (idx == 0) or (not lines[idx - 1].strip()) or bool(_RE_DESC_DIVIDER_LINE.match(lines[idx - 1]))
        if prev_ok:
            m_b = _RE_DESC_BOLD_SECTION_HDR.match(raw_ln)
            if m_b:
                pref = (m_b.group("prefix") or "").strip()
                t_body = (m_b.group("title") or "").strip()
                # 순위/상태 한 줄 문장 오인식 방지
                if t_body and not t_body.endswith(("입니다.", "했습니다.", "됩니다.", "하세요.")):
                    full_h = f"{pref} {t_body}".strip() if pref else t_body
                    headings.append((idx, full_h, False))

    if not headings:
        return desc, []

    lead_lines = lines[: headings[0][0]]
    while lead_lines and (not lead_lines[-1].strip() or _RE_DESC_DIVIDER_LINE.match(lead_lines[-1])):
        lead_lines.pop()
    lead_intro = "\n".join(lead_lines).strip()

    sections: list[tuple[str, str]] = []
    for h_pos, (line_idx, h_title, _is_md) in enumerate(headings):
        next_idx = headings[h_pos + 1][0] if (h_pos + 1) < len(headings) else len(lines)
        body_lines = list(lines[line_idx + 1 : next_idx])
        while body_lines and (not body_lines[0].strip() or _RE_DESC_DIVIDER_LINE.match(body_lines[0])):
            body_lines.pop(0)
        while body_lines and (not body_lines[-1].strip() or _RE_DESC_DIVIDER_LINE.match(body_lines[-1])):
            body_lines.pop()
        body_txt = "\n".join(body_lines).strip()
        if not body_txt:
            # 본문 없는 단독 헤더는 섹션 분리 대상에서 제외하고 원문 유지
            return desc, []
        sections.append((h_title, body_txt))

    return lead_intro, sections


def summarize_v2_collapsible_description(text: Any, max_len: int = 80) -> str:
    """접힌 Collapsible 항목 아래에 표시할 한눈에 들어오는 요약 부제(<=100자)를 생성합니다."""
    raw = str(text or "").strip()
    if not raw:
        return ""
    in_code_block = False
    has_code_block = False
    prose_lines: list[str] = []
    for ln in raw.splitlines():
        s = ln.strip()
        if s.startswith("```"):
            in_code_block = not in_code_block
            has_code_block = True
            continue
        if in_code_block or not s:
            continue
        prose_lines.append(s)
    if has_code_block and prose_lines:
        main_prose = [ln for ln in prose_lines if not ln.startswith("-#")]
        target_line = main_prose[0] if main_prose else prose_lines[0]
        return strip_v2_collapsible_plain_text(target_line, max_len=max_len)
    non_empty = [ln.strip() for ln in raw.splitlines() if ln.strip() and not ln.strip().startswith("```")]
    if not non_empty:
        return ""
    first_plain = strip_v2_collapsible_plain_text(non_empty[0], max_len=52)
    if len(non_empty) >= 3 and first_plain:
        suffix = f" · 외 {len(non_empty) - 1}줄"
        avail = max(12, max_len - len(suffix))
        if len(first_plain) > avail:
            first_plain = first_plain[: avail - 1].rstrip() + "…"
        return (first_plain + suffix)[:max_len]
    return strip_v2_collapsible_plain_text(raw, max_len=max_len)


def build_v2_collapsible(items: Sequence[dict]) -> Optional[dict]:
    """Discord API Components V2 Collapsible(type 24) 딕셔너리를 규격(1~10 항목, label 1~100자, desc <=100자)에 맞게 생성합니다."""
    valid_items: list[dict] = []
    for raw_it in (items or []):
        if len(valid_items) >= 10:
            break
        if not isinstance(raw_it, dict):
            continue
        label = strip_v2_collapsible_plain_text(raw_it.get("label"), max_len=100, strip_trailing_colon=True) or "상세 보기"
        desc = strip_v2_collapsible_plain_text(raw_it.get("description"), max_len=100)
        raw_comps = raw_it.get("components")
        if isinstance(raw_comps, list):
            # 중첩 Container(17) / 중첩 Collapsible(24) 금지 규격 준수
            clean_comps = [
                dict(c) for c in raw_comps
                if isinstance(c, dict) and c.get("type") not in (None, 17, 24)
            ][:40]
        else:
            clean_comps = []
        if not clean_comps:
            body_txt = str(raw_it.get("content") or "").strip()
            if body_txt:
                clean_comps = [{"type": 10, "content": body_txt[:2000]}]
        if not clean_comps:
            continue
        item_obj: dict[str, Any] = {
            "label": label,
            "expanded": bool(raw_it.get("expanded", False)),
            "components": clean_comps,
        }
        if desc:
            item_obj["description"] = desc
        valid_items.append(item_obj)
    if not valid_items:
        return None
    return {"type": 24, "items": valid_items}


def has_v2_collapsible(nodes: Any) -> bool:
    """V2 컴포넌트 트리 안에 Collapsible(type 24) 노드가 존재하는지 재귀 검사합니다."""
    if nodes is None:
        return False
    if isinstance(nodes, (list, tuple)):
        return any(has_v2_collapsible(n) for n in nodes)
    if not isinstance(nodes, dict):
        return False
    if nodes.get("type") == 24:
        return True
    if isinstance(nodes.get("components"), list) and has_v2_collapsible(nodes["components"]):
        return True
    if isinstance(nodes.get("accessory"), dict) and has_v2_collapsible(nodes["accessory"]):
        return True
    return False


def flatten_v2_collapsibles(nodes: Any) -> list[dict]:
    """Collapsible(type 24) 노드를 일반 H3 TextDisplay + 자식 컴포넌트 시퀀스로 안전하게 평탄화합니다."""
    out: list[dict] = []
    for n in (nodes or []):
        if not isinstance(n, dict):
            continue
        ntype = n.get("type")
        if ntype == 24:
            for item in (n.get("items") or []):
                if not isinstance(item, dict):
                    continue
                lbl = str(item.get("label") or "").strip()
                sub_comps = flatten_v2_collapsibles(item.get("components") or [])
                if lbl and sub_comps and sub_comps[0].get("type") == 10:
                    first_txt = str(sub_comps[0].get("content") or "").strip()
                    merged = f"### {lbl}\n{first_txt}" if first_txt else f"### {lbl}"
                    out.append({"type": 10, "content": merged[:3900]})
                    out.extend(sub_comps[1:])
                else:
                    if lbl:
                        out.append({"type": 10, "content": f"### {lbl}"})
                    out.extend(sub_comps)
        elif ntype == 17 and isinstance(n.get("components"), list):
            cp = dict(n)
            cp["components"] = flatten_v2_collapsibles(n["components"])
            out.append(cp)
        else:
            out.append(dict(n))
    return out


def _is_valid_v2_media_url(url: Any) -> bool:
    return isinstance(url, str) and url.strip().startswith(("http://", "https://", "attachment://"))


def _count_v2_components(nodes: Any) -> int:
    """Discord Components V2 40-컴포넌트 한도 기준으로 'type' 키를 가진 모든 컴포넌트 노드를 재귀 합산합니다."""
    if nodes is None:
        return 0
    if isinstance(nodes, (list, tuple)):
        return sum(_count_v2_components(n) for n in nodes)
    if not isinstance(nodes, dict):
        return 0
    total = 1 if "type" in nodes else 0
    if nodes.get("type") == 24 and isinstance(nodes.get("items"), list):
        for it in nodes["items"]:
            if isinstance(it, dict):
                total += _count_v2_components(it.get("components"))
        return total
    if nodes.get("type") == 25 and isinstance(nodes.get("groups"), list):
        for grp in nodes["groups"]:
            if isinstance(grp, dict):
                total += _count_v2_components(grp.get("components"))
        return total
    if isinstance(nodes.get("accessory"), dict):
        total += _count_v2_components(nodes["accessory"])
    if isinstance(nodes.get("components"), list):
        total += _count_v2_components(nodes["components"])
    return total


def _enforce_v2_total_text_limit(nodes: list[dict], max_chars: int = 3950) -> list[dict]:
    """모든 TextDisplay(type 10) 본문 길이의 합이 Discord Components V2 제한(4,000자) 이하가 되도록 끝쪽부터 안전하게 축약합니다."""
    td_nodes: list[dict] = []

    def _collect(node: Any) -> None:
        if isinstance(node, list):
            for it in node:
                _collect(it)
            return
        if not isinstance(node, dict):
            return
        t = node.get("type")
        if t == 10 and isinstance(node.get("content"), str):
            td_nodes.append(node)
            return
        if t == 24 and isinstance(node.get("items"), list):
            for it in node["items"]:
                if isinstance(it, dict) and isinstance(it.get("components"), list):
                    _collect(it["components"])
            return
        if isinstance(node.get("accessory"), dict):
            _collect(node["accessory"])
        if isinstance(node.get("components"), list):
            _collect(node["components"])

    _collect(nodes)
    total = sum(len(n["content"]) for n in td_nodes)
    if total <= max_chars:
        return nodes

    excess = total - max_chars
    # 뒤쪽 TextDisplay부터(최소 1자 '·' 유지) 초과 분량을 잘라내어 전체 길이를 max_chars 이하로 맞춤
    for node in reversed(td_nodes):
        if excess <= 0:
            break
        txt = node["content"]
        if len(txt) <= 1:
            continue
        reducible = len(txt) - 1
        cut = min(reducible, excess)
        new_len = len(txt) - cut
        if new_len <= 1:
            node["content"] = "·"
        else:
            trimmed = txt[: max(1, new_len - 1)].rstrip()
            node["content"] = f"{trimmed}…" if trimmed else "·"
        excess = sum(len(n["content"]) for n in td_nodes) - max_chars

    return nodes


def _compact_v2_components(top_nodes: list[dict], max_total: int = 40, max_chars: int = 3950) -> list[dict]:
    """V2 컴포넌트 트리가 max_total(Discord 40개 제한) 또는 max_chars(전체 텍스트 4,000자 제한)를 넘으면 안전하게 축약합니다."""
    return _enforce_v2_total_text_limit(_compact_v2_component_count(top_nodes, max_total=max_total), max_chars=max_chars)


def _compact_v2_component_count(top_nodes: list[dict], max_total: int = 40) -> list[dict]:
    """V2 컴포넌트 트리가 max_total(Discord 40개 제한)을 넘으면 구분선 제거 → 텍스트 병합 → 접기 항목 축약 → 컨테이너 병합 순으로 축약합니다."""
    nodes = [n for n in (top_nodes or []) if isinstance(n, dict)]
    if _count_v2_components(nodes) <= max_total:
        return nodes

    # Pass 1: Container 내부 Separator(type 14) 제거 (실시간 남은 개수를 차감해 필요한 만큼만 제거)
    cur_total = _count_v2_components(nodes)
    for n in nodes:
        if n.get("type") == 17 and isinstance(n.get("components"), list):
            new_kids: list[dict] = []
            for ch in n["components"]:
                if ch.get("type") == 14 and cur_total > max_total:
                    cur_total -= 1
                    continue
                new_kids.append(ch)
            n["components"] = new_kids
            if cur_total <= max_total:
                return nodes

    # Pass 2: Container 내부 인접 TextDisplay(type 10) 병합
    for n in nodes:
        if n.get("type") == 17 and isinstance(n.get("components"), list):
            while _count_v2_components(nodes) > max_total:
                kids = n["components"]
                merged = False
                for i in range(len(kids) - 1):
                    if kids[i].get("type") == 10 and kids[i + 1].get("type") == 10:
                        combined = f"{kids[i].get('content', '')}\n\n{kids[i + 1].get('content', '')}".strip()[:3900]
                        kids[i] = {"type": 10, "content": combined}
                        kids.pop(i + 1)
                        merged = True
                        break
                if not merged:
                    break
            if _count_v2_components(nodes) <= max_total:
                return nodes

    # Pass 2.2: Collapsible(type 24)을 없애지 않고 뒤쪽 항목을 인접 항목에 병합해 40개 예산 확보
    if _count_v2_components(nodes) > max_total and has_v2_collapsible(nodes):
        def _shrink_collapsible_node(c_node: dict) -> bool:
            c_items_list = c_node.get("items")
            if not isinstance(c_items_list, list) or len(c_items_list) < 2:
                return False
            last_it = c_items_list.pop()
            prev_it = c_items_list[-1]
            prev_comps = prev_it.setdefault("components", [])
            last_lbl = str(last_it.get("label") or "").strip()
            last_texts = [
                str(sc.get("content") or "").strip()
                for sc in (last_it.get("components") or [])
                if isinstance(sc, dict) and sc.get("type") == 10 and sc.get("content")
            ]
            append_md = f"### {last_lbl}\n" + "\n\n".join(last_texts) if last_lbl else "\n\n".join(last_texts)
            append_md = append_md.strip()
            if append_md:
                td_target = next((sc for sc in prev_comps if isinstance(sc, dict) and sc.get("type") == 10), None)
                if td_target is not None:
                    td_target["content"] = f"{td_target.get('content', '')}\n\n{append_md}".strip()[:2000]
                else:
                    prev_comps.append({"type": 10, "content": append_md[:2000]})
            return True

        while _count_v2_components(nodes) > max_total:
            shrunk = False
            for n in nodes:
                if n.get("type") == 24 and _shrink_collapsible_node(n):
                    shrunk = True
                    break
                if n.get("type") == 17 and isinstance(n.get("components"), list):
                    for ch in n["components"]:
                        if isinstance(ch, dict) and ch.get("type") == 24 and _shrink_collapsible_node(ch):
                            shrunk = True
                            break
                    if shrunk:
                        break
            if not shrunk:
                break
        if _count_v2_components(nodes) <= max_total:
            return nodes

    # Pass 2.5: 여전히 40개 초과이면 Collapsible(type 24)을 평탄화 후 인접 TextDisplay 재병합
    if _count_v2_components(nodes) > max_total and has_v2_collapsible(nodes):
        nodes = flatten_v2_collapsibles(nodes)
        for n in nodes:
            if n.get("type") == 17 and isinstance(n.get("components"), list):
                while _count_v2_components(nodes) > max_total:
                    kids = n["components"]
                    merged = False
                    for i in range(len(kids) - 1):
                        if kids[i].get("type") == 10 and kids[i + 1].get("type") == 10:
                            combined = f"{kids[i].get('content', '')}\n\n{kids[i + 1].get('content', '')}".strip()[:3900]
                            kids[i] = {"type": 10, "content": combined}
                            kids.pop(i + 1)
                            merged = True
                            break
                    if not merged:
                        break
                if _count_v2_components(nodes) <= max_total:
                    return nodes

    # Pass 3: 여러 Container가 있는 경우 뒤쪽 Container 텍스트를 첫 Container로 병합 (File/ActionRow/Section accessory 보존)
    while _count_v2_components(nodes) > max_total:
        c_idxs = [i for i, n in enumerate(nodes) if n.get("type") == 17]
        if len(c_idxs) < 2:
            break
        first_c = nodes[c_idxs[0]]
        last_c = nodes.pop(c_idxs[-1])
        first_kids = first_c.setdefault("components", [])
        extra_texts: list[str] = []
        extra_media: list[dict] = []
        preserved_nodes: list[dict] = []
        for ch in (last_c.get("components") or []):
            t = ch.get("type")
            if t == 10 and ch.get("content"):
                extra_texts.append(str(ch["content"]))
            elif t == 9:
                acc = ch.get("accessory")
                if isinstance(acc, dict) and acc.get("type") == 2:
                    preserved_nodes.append(ch)
                else:
                    for sub in (ch.get("components") or []):
                        if sub.get("type") == 10 and sub.get("content"):
                            extra_texts.append(str(sub["content"]))
                    if isinstance(acc, dict) and acc.get("type") == 11 and isinstance(acc.get("media"), dict):
                        extra_media.append({"media": acc["media"]})
            elif t == 12 and isinstance(ch.get("items"), list):
                extra_media.extend(ch["items"])
            elif t in (1, 13):
                preserved_nodes.append(ch)
        if extra_texts:
            joined = "\n\n".join(extra_texts).strip()
            td_idx = next((i for i, k in enumerate(first_kids) if k.get("type") == 10), None)
            if td_idx is not None:
                merged_txt = f"{first_kids[td_idx].get('content', '')}\n\n{joined}".strip()[:3900]
                first_kids[td_idx] = {"type": 10, "content": merged_txt}
            elif len(joined) > 0:
                first_kids.insert(0, {"type": 10, "content": joined[:3900]})
        if extra_media:
            mg_idx = next((i for i, k in enumerate(first_kids) if k.get("type") == 12), None)
            if mg_idx is not None:
                existing_items = first_kids[mg_idx].setdefault("items", [])
                for it in extra_media:
                    if len(existing_items) < 10:
                        existing_items.append(it)
            else:
                first_kids.append({"type": 12, "items": extra_media[:10]})
        if preserved_nodes:
            first_kids.extend(preserved_nodes)

    # 최후 방어선: 여전히 40개 초과이면 Separator 및 끝쪽 TextDisplay 정리
    if _count_v2_components(nodes) > max_total:
        for n in nodes:
            if n.get("type") == 17 and isinstance(n.get("components"), list):
                n["components"] = [k for k in n["components"] if k.get("type") != 14]
        while _count_v2_components(nodes) > max_total:
            trimmed = False
            for n in reversed(nodes):
                if n.get("type") == 17 and isinstance(n.get("components"), list):
                    kids = n["components"]
                    td_idxs = [i for i, k in enumerate(kids) if k.get("type") == 10]
                    if len(td_idxs) >= 2:
                        last_i = td_idxs[-1]
                        prev_i = td_idxs[-2]
                        kids[prev_i]["content"] = f"{kids[prev_i].get('content', '')}\n\n{kids[last_i].get('content', '')}".strip()[:3900]
                        kids.pop(last_i)
                        trimmed = True
                        break
            if not trimmed:
                break
    return nodes


def _normalize_color_int(color_val: Any, default: int = 0x5865F2) -> int:
    if isinstance(color_val, discord.Color):
        return int(color_val.value)
    if isinstance(color_val, int) and not isinstance(color_val, bool):
        return max(0, min(0xFFFFFF, color_val))
    return default


def _split_md_chunks(text: str, limit: int = 1800) -> list[str]:
    if not text:
        return []
    if len(text) <= limit:
        return [text]
    chunks: list[str] = []
    cur = ""
    for part in text.split("\n\n"):
        cand = f"{cur}\n\n{part}".strip() if cur else part
        if len(cand) <= limit:
            cur = cand
        else:
            if cur:
                chunks.append(cur)
            if len(part) <= limit:
                cur = part
            else:
                for i in range(0, len(part), limit):
                    chunks.append(part[i:i + limit])
                cur = ""
    if cur:
        chunks.append(cur)
    return chunks


def build_v2_components_from_payload(
    embeds: Sequence[discord.Embed] = (),
    *,
    content: Optional[str] = None,
    file_filenames: Sequence[str] = (),
    action_row_dicts: Sequence[dict] = (),
    accent_color: Optional[int | discord.Color] = None,
    collapsible_mode: str = "auto",
    collapsible_keep_open: int = 1,
    collapsible_expand_first: bool = False,
    media_items: Optional[Sequence[dict]] = None,
    spoiler: bool = False,
    thumbnail_size: Optional[int] = None,
    overflow_in_header_section: bool = False,
) -> list[dict]:
    """임의의 Embed 리스트·본문·첨부파일·ActionRow 딕셔너리를 Discord Components V2 컨테이너 트리로 변환합니다."""
    remaining_budget = 3900
    referenced_attachments: set[str] = set()
    _IMG_EXTS = (".png", ".jpg", ".jpeg", ".gif", ".webp")

    def _clip(text: str, cap: int = 2000) -> str:
        nonlocal remaining_budget
        if not text or remaining_budget <= 0:
            return ""
        s = str(text)
        if not s.strip():
            return ""
        allow = min(cap, remaining_budget)
        if len(s) > allow:
            out = s[:allow].rstrip()
            if out.count("```") % 2 == 1:
                close_tag = "\n```"
                if len(out) + len(close_tag) > allow:
                    trim_to = max(0, allow - len(close_tag))
                    out = out[:trim_to].rstrip()
                if out and out.count("```") % 2 == 1 and len(out) + len(close_tag) <= allow:
                    out = f"{out}{close_tag}"
        else:
            out = s
        if not out.strip():
            return ""
        remaining_budget -= len(out)
        return out

    def _track_url(url: str) -> None:
        if isinstance(url, str) and url.startswith("attachment://"):
            referenced_attachments.add(url[len("attachment://"):])

    action_rows = [
        dict(r) for r in (action_row_dicts or [])
        if isinstance(r, dict) and r.get("components")
    ]
    emb_list = [e for e in (embeds or []) if isinstance(e, discord.Embed)]
    clean_files = [str(f).strip() for f in (file_filenames or []) if f and str(f).strip()]
    clean_content = str(content).strip() if isinstance(content, str) and content.strip() else ""

    containers: list[dict] = []
    top_prefix: list[dict] = []
    desc_cap = 3600 if len(emb_list) == 1 else 2000

    if clean_content and emb_list:
        c_clipped = _clip(clean_content, 800)
        if c_clipped:
            top_prefix.append({"type": 10, "content": c_clipped})

    for idx, emb in enumerate(emb_list):
        is_first = idx == 0
        is_last = idx == len(emb_list) - 1
        c_items: list[dict] = []
        media_urls: list[str] = []

        if is_first and accent_color is not None:
            c_color = _normalize_color_int(accent_color)
        elif getattr(emb, "color", None) is not None:
            c_color = _normalize_color_int(emb.color)
        else:
            c_color = 0x5865F2

        title_parts: list[str] = []
        author_obj = getattr(emb, "author", None)
        author_name = str(getattr(author_obj, "name", "") or "").strip() if author_obj else ""
        if author_name:
            author_url = getattr(author_obj, "url", None)
            if isinstance(author_url, str) and author_url.startswith(("http://", "https://")):
                title_parts.append(f"-# [{author_name}]({author_url})")
            else:
                title_parts.append(f"-# {author_name}")

        emb_title = str(getattr(emb, "title", "") or "").strip()
        if emb_title:
            emb_url = getattr(emb, "url", None)
            if isinstance(emb_url, str) and emb_url.startswith(("http://", "https://")):
                title_parts.append(f"## [{emb_title}]({emb_url})")
            else:
                title_parts.append(f"## {emb_title}")

        emb_desc = str(getattr(emb, "description", "") or "").strip()
        fields = list(getattr(emb, "fields", None) or [])
        parsed_fields: list[tuple[str, str]] = []
        for f in fields:
            fname = str(getattr(f, "name", "") or "").strip()
            fval = str(getattr(f, "value", "") or "").strip()
            if fname in ("\u200b", "\u200c", "\u200d"):
                fname = ""
            if fval in ("\u200b", "\u200c", "\u200d"):
                fval = ""
            if fname or fval:
                parsed_fields.append((fname, fval))

        eff_mode = str(collapsible_mode or "auto").lower() if _is_v2_collapsible_enabled() else "none"
        action_comp_est = _count_v2_components(action_rows[:5])
        existing_comp_est = _count_v2_components(top_prefix) + _count_v2_components(containers) + max(0, len(emb_list) - idx - 1) * 3

        # description 마크다운 섹션(### / ## / 단독 **제목**) 자동 감지: 필드가 없거나 2개 이하일 때도 병합 적용
        desc_sections: list[tuple[str, str]] = []
        render_desc = emb_desc
        if eff_mode != "none" and len(parsed_fields) <= 2 and emb_desc:
            lead_intro, cand_secs = _split_v2_description_sections(emb_desc)
            if cand_secs:
                sec_total_chars = sum(len(sn) + len(sv) for sn, sv in cand_secs)
                has_dense_sec = any(len(sv) >= 240 or sv.count("\n") >= 5 for _, sv in cand_secs)
                can_use_desc_secs = (
                    (eff_mode in ("accordion", "all") and (len(cand_secs) >= 2 or (bool(lead_intro) and (len(cand_secs[0][1]) >= 120 or cand_secs[0][1].count("\n") >= 3)) or (bool(parsed_fields) and len(cand_secs) >= 1)))
                    or (eff_mode == "auto" and (
                        len(cand_secs) >= 3
                        or (len(cand_secs) >= 2 and sec_total_chars >= 280)
                        or (bool(lead_intro) and has_dense_sec)
                    ))
                )
                if can_use_desc_secs:
                    render_desc = lead_intro
                    desc_sections = cand_secs

        thumb_url = getattr(getattr(emb, "thumbnail", None), "url", None)
        has_valid_thumb = _is_valid_v2_media_url(thumb_url)
        if has_valid_thumb:
            t_url_chk = str(thumb_url).strip()
            if (
                t_url_chk.startswith("attachment://")
                and file_filenames is not None
                and t_url_chk[len("attachment://"):] not in clean_files
            ):
                has_valid_thumb = False

        if has_valid_thumb:
            t_url = str(thumb_url).strip()
            _track_url(t_url)
            desc_is_long = bool(render_desc) and (len(render_desc) > 220 or render_desc.count("\n") >= 4)
            if title_parts and desc_is_long:
                # 썸네일 옆에는 타이틀 + 핵심 요약 1줄만 깔끔하게 배치하고, 상세 본문은 아래 TextDisplay로 분리
                desc_lines = render_desc.splitlines()
                lead_line = desc_lines[0].strip() if desc_lines else ""
                rest_desc = "\n".join(desc_lines[1:]).strip() if len(desc_lines) > 1 else ""
                if lead_line and len(lead_line) <= 140 and rest_desc and not lead_line.startswith("```"):
                    sec_md = _clip("\n".join(title_parts + [lead_line]), 900)
                    body_md = _clip(rest_desc, desc_cap)
                else:
                    sec_md = _clip("\n".join(title_parts), 900)
                    body_md = _clip(render_desc, desc_cap)
                if sec_md:
                    c_items.append({
                        "type": 9,
                        "components": [{"type": 10, "content": sec_md}],
                        "accessory": {
                            "type": 11,
                            "spoiler": False,
                            "media": {"url": t_url},
                            "description": None,
                            **({"size": int(thumbnail_size)} if isinstance(thumbnail_size, int) and thumbnail_size in (0, 1, 2, 3, 4) else ({"size": 2} if (len(sec_md) >= 160 or sec_md.count("\n") >= 4) else {})),
                        },
                    })
                if body_md:
                    c_items.append({"type": 14, "divider": False, "spacing": 1})
                    c_items.append({"type": 10, "content": body_md})
            else:
                header_md = _clip("\n".join(title_parts + ([render_desc] if render_desc else [])), desc_cap)
                if header_md:
                    c_items.append({
                        "type": 9,
                        "components": [{"type": 10, "content": header_md}],
                        "accessory": {
                            "type": 11,
                            "spoiler": False,
                            "media": {"url": t_url},
                            "description": None,
                            **({"size": int(thumbnail_size)} if isinstance(thumbnail_size, int) and thumbnail_size in (0, 1, 2, 3, 4) else ({"size": 2} if (len(header_md) >= 160 or header_md.count("\n") >= 4) else {})),
                        },
                    })
                else:
                    media_urls.append(t_url)
        else:
            header_parts = list(title_parts)
            if render_desc:
                header_parts.append(render_desc)
            header_md = _clip("\n".join(header_parts), desc_cap)
            if header_md:
                c_items.append({"type": 10, "content": header_md})

        section_source = (list(desc_sections) + list(parsed_fields)) if desc_sections else parsed_fields
        is_from_desc = bool(desc_sections)

        if section_source:
            def _format_field_md(fname_raw: str, fval_raw: str) -> str:
                if fname_raw:
                    clean_fn = fname_raw
                    if clean_fn.startswith("**") and clean_fn.endswith("**") and len(clean_fn) > 4 and "**" not in clean_fn[2:-2]:
                        clean_fn = clean_fn[2:-2].strip()
                    hdr_line = clean_fn if clean_fn.startswith(("#", "-#")) else f"### {clean_fn}"
                    return f"{hdr_line}\n{fval_raw}" if fval_raw else hdr_line
                return fval_raw

            # Discord Components V2 Collapsible(type 24) 스마트 접기 판단
            named_pairs = [(fn, fv) for fn, fv in section_source if fn and fv]
            # Container(1) + 기존 항목 + Footer(1) + ActionRows를 제외한 잔여 컴포넌트 예산 계산 (최대 40)
            avail_comp_budget = 38 - existing_comp_est - action_comp_est - len(c_items)
            can_budget_collapsible = (action_comp_est <= 33) and (avail_comp_budget >= 3)
            should_fold = False
            has_open_summary_above = bool(render_desc and (len(render_desc) >= 40 or render_desc.count("\n") >= 1))
            keep_open = max(0, int(collapsible_keep_open))
            expand_first = bool(collapsible_expand_first)

            if can_budget_collapsible and eff_mode != "none" and named_pairs:
                if eff_mode == "accordion":
                    if len(named_pairs) >= 2:
                        should_fold = True
                        keep_open = 0 if collapsible_keep_open == 1 else keep_open
                        expand_first = True
                    elif has_open_summary_above and (len(named_pairs[0][1]) >= 120 or named_pairs[0][1].count("\n") >= 3):
                        should_fold = True
                        keep_open = 0
                        expand_first = False
                elif eff_mode == "all":
                    if is_from_desc and has_open_summary_above:
                        # 상단에 요약 인트로가 이미 펼쳐져 있으면 description 하위 섹션 전체를 깔끔하게 접기(첫 섹션은 4개 이상일 때만 펼침)
                        keep_open = 0
                        should_fold = len(named_pairs) >= 1
                        expand_first = bool(expand_first or len(named_pairs) >= 4)
                    elif len(named_pairs) > keep_open:
                        should_fold = True
                    elif len(named_pairs) == 1 and has_open_summary_above and (len(named_pairs[0][1]) >= 120 or named_pairs[0][1].count("\n") >= 3):
                        keep_open = 0
                        should_fold = True
                elif eff_mode == "auto":
                    if is_from_desc and has_open_summary_above:
                        keep_open = 0
                    total_fld_chars = sum(len(fn) + len(fv) for fn, fv in named_pairs)
                    secondary_pairs = named_pairs[keep_open:]
                    has_long_secondary = any(len(fv) >= 240 or fv.count("\n") >= 5 for _, fv in secondary_pairs)
                    if secondary_pairs and (
                        len(named_pairs) >= 4
                        or (len(named_pairs) >= 3 and total_fld_chars >= 320)
                        or (is_from_desc and len(named_pairs) >= 2 and total_fld_chars >= 280)
                        or has_long_secondary
                    ):
                        should_fold = True
                    elif len(named_pairs) == 1 and has_open_summary_above and (len(named_pairs[0][1]) >= 240 or named_pairs[0][1].count("\n") >= 5):
                        keep_open = 0
                        should_fold = True

            if should_fold and len(section_source) > keep_open:
                open_pairs = section_source[:keep_open]
                fold_candidates = section_source[keep_open:]
                # 40-컴포넌트 예산 및 10항목 한도 내에서 접기 항목 수 계산 (Collapsible 1 + 항목당 TextDisplay 1)
                open_extra_cost = 1 if open_pairs else 0
                max_fold_items = max(1, min(10, avail_comp_budget - 2 - open_extra_cost))
                open_blocks = [_format_field_md(fn, fv) for fn, fv in open_pairs]
                added_sep = False
                if open_blocks:
                    for ch_txt in _split_md_chunks("\n\n".join(open_blocks), 1800):
                        fc = _clip(ch_txt, 1800)
                        if not fc:
                            break
                        if c_items and not added_sep:
                            c_items.append({"type": 14, "divider": True, "spacing": 1})
                            added_sep = True
                        c_items.append({"type": 10, "content": fc})

                # 접기 항목 구성 (10개 또는 예산 초과분은 마지막 항목에 병합)
                grouped_fold: list[tuple[str, str]] = []
                for fn, fv in fold_candidates:
                    if not fn:
                        if grouped_fold:
                            prev_n, prev_v = grouped_fold[-1]
                            grouped_fold[-1] = (prev_n, f"{prev_v}\n\n{fv}".strip())
                        else:
                            grouped_fold.append(("상세 정보", fv))
                    elif len(grouped_fold) < max_fold_items:
                        grouped_fold.append((fn, fv))
                    else:
                        prev_n, prev_v = grouped_fold[-1]
                        grouped_fold[-1] = (prev_n, f"{prev_v}\n\n{_format_field_md(fn, fv)}".strip())

                coll_items: list[dict] = []
                for f_idx, (fn, fv) in enumerate(grouped_fold):
                    lbl_plain = strip_v2_collapsible_plain_text(fn, max_len=100, strip_trailing_colon=True) or f"항목 {f_idx + 1}"
                    body_clipped = _clip(fv, 1600)
                    if not body_clipped:
                        continue
                    desc_plain = summarize_v2_collapsible_description(body_clipped, max_len=80)
                    # label과 거의 동일한 description은 중복 방지를 위해 생략
                    if desc_plain and desc_plain == lbl_plain:
                        desc_plain = ""
                    coll_items.append({
                        "label": lbl_plain,
                        "description": desc_plain,
                        "expanded": bool(expand_first and f_idx == 0),
                        "components": [{"type": 10, "content": body_clipped}],
                    })

                coll_node = build_v2_collapsible(coll_items)
                if coll_node is not None:
                    if c_items and not added_sep:
                        c_items.append({"type": 14, "divider": True, "spacing": 1})
                    c_items.append(coll_node)
            else:
                field_blocks = [_format_field_md(fn, fv) for fn, fv in section_source]
                if field_blocks:
                    raw_fields_md = "\n\n".join(field_blocks)
                    chunks = _split_md_chunks(raw_fields_md, 1800)
                    added_sep = False
                    for ch_txt in chunks:
                        fc = _clip(ch_txt, 1800)
                        if not fc:
                            break
                        if c_items and not added_sep:
                            c_items.append({"type": 14, "divider": True, "spacing": 1})
                            added_sep = True
                        c_items.append({"type": 10, "content": fc})

        gallery_entries: list[dict] = []
        if is_last and media_items:
            for m_it in media_items:
                if not isinstance(m_it, dict):
                    continue
                m_url = str(m_it.get("url") or "").strip()
                if not _is_valid_v2_media_url(m_url):
                    continue
                _track_url(m_url)
                g_obj: dict[str, Any] = {
                    "media": {"url": m_url},
                    "spoiler": bool(m_it.get("spoiler", False)),
                }
                m_desc = str(m_it.get("description") or "").strip()
                if m_desc:
                    g_obj["description"] = m_desc[:1024]
                gallery_entries.append(g_obj)

        img_url = getattr(getattr(emb, "image", None), "url", None)
        if _is_valid_v2_media_url(img_url):
            i_url = str(img_url).strip()
            is_stale_att = (
                i_url.startswith("attachment://")
                and (file_filenames is not None or bool(clean_files) or bool(gallery_entries))
                and i_url[len("attachment://"):] not in clean_files
            )
            if not is_stale_att:
                _track_url(i_url)
                if i_url not in media_urls:
                    media_urls.append(i_url)

        if is_last and clean_files:
            for fn in clean_files:
                if fn in referenced_attachments:
                    continue
                att_url = f"attachment://{fn}"
                if fn.lower().endswith(_IMG_EXTS):
                    if att_url not in media_urls:
                        media_urls.append(att_url)
                        referenced_attachments.add(fn)
                else:
                    c_items.append({"type": 13, "file": {"url": att_url}, "spoiler": False})
                    referenced_attachments.add(fn)

        if gallery_entries:
            seen_g = {g["media"]["url"] for g in gallery_entries}
            for u in media_urls:
                if u not in seen_g and len(gallery_entries) < 10:
                    gallery_entries.append({"media": {"url": u}, "spoiler": False})
                    seen_g.add(u)
            c_items.append({"type": 12, "items": gallery_entries[:10]})
        elif media_urls:
            c_items.append({
                "type": 12,
                "items": [{"media": {"url": u}, "spoiler": False} for u in media_urls[:10]],
            })

        footer_parts: list[str] = []
        footer_txt = str(getattr(getattr(emb, "footer", None), "text", "") or "").strip()
        if footer_txt:
            footer_parts.append(footer_txt)
        ts_val = getattr(emb, "timestamp", None)
        if isinstance(ts_val, datetime.datetime):
            footer_parts.append(f"<t:{int(ts_val.timestamp())}:f>")
        if footer_parts:
            f_clipped = _clip(f"-# {' · '.join(footer_parts)}", 300)
            if f_clipped:
                c_items.append({"type": 10, "content": f_clipped})

        if not c_items:
            c_items.append({"type": 10, "content": "·"})

        containers.append({
            "type": 17,
            "accent_color": c_color,
            "spoiler": bool(spoiler),
            "components": c_items,
        })

    if not containers:
        c_items = []
        media_urls = []
        if clean_content:
            c_clipped = _clip(clean_content, 2000)
            if c_clipped:
                c_items.append({"type": 10, "content": c_clipped})
        gallery_entries = []
        if media_items:
            for m_it in media_items:
                if not isinstance(m_it, dict):
                    continue
                m_url = str(m_it.get("url") or "").strip()
                if not _is_valid_v2_media_url(m_url):
                    continue
                _track_url(m_url)
                g_obj = {"media": {"url": m_url}, "spoiler": bool(m_it.get("spoiler", False))}
                m_desc = str(m_it.get("description") or "").strip()
                if m_desc:
                    g_obj["description"] = m_desc[:1024]
                gallery_entries.append(g_obj)
        for fn in clean_files:
            if fn in referenced_attachments:
                continue
            att_url = f"attachment://{fn}"
            if fn.lower().endswith(_IMG_EXTS):
                media_urls.append(att_url)
            else:
                c_items.append({"type": 13, "file": {"url": att_url}, "spoiler": False})
            referenced_attachments.add(fn)
        if gallery_entries:
            seen_g = {g["media"]["url"] for g in gallery_entries}
            for u in media_urls:
                if u not in seen_g and len(gallery_entries) < 10:
                    gallery_entries.append({"media": {"url": u}, "spoiler": False})
                    seen_g.add(u)
            c_items.append({"type": 12, "items": gallery_entries[:10]})
        elif media_urls:
            c_items.append({
                "type": 12,
                "items": [{"media": {"url": u}, "spoiler": False} for u in media_urls[:10]],
            })
        if action_rows:
            if c_items and c_items[-1].get("type") != 14:
                c_items.append({"type": 14, "divider": True, "spacing": 1})
            c_items.extend(action_rows[:5])
        if not c_items:
            c_items.append({"type": 10, "content": "·"})
        result = [{
            "type": 17,
            "accent_color": _normalize_color_int(accent_color),
            "spoiler": bool(spoiler),
            "components": c_items,
        }]
    else:
        if overflow_in_header_section and action_rows and containers[0].get("components"):
            c0_kids = containers[0]["components"]
            if c0_kids[0].get("type") == 10:
                ov_coords: list[tuple[int, int]] = []
                for r_i, row in enumerate(action_rows):
                    for c_i, comp in enumerate(row.get("components") or []):
                        if isinstance(comp, dict) and comp.get("type") == 25:
                            ov_coords.append((r_i, c_i))
                if len(ov_coords) == 1:
                    or_i, oc_i = ov_coords[0]
                    ov_node = dict(action_rows[or_i]["components"][oc_i])
                    c0_kids[0] = {
                        "type": 9,
                        "components": [c0_kids[0]],
                        "accessory": ov_node,
                    }
                    rem_ars: list[dict] = []
                    for r_i, row in enumerate(action_rows):
                        kept = [
                            comp for c_i, comp in enumerate(row.get("components") or [])
                            if not (r_i == or_i and c_i == oc_i)
                        ]
                        if kept:
                            rem_ars.append({"type": 1, "components": kept})
                    action_rows = rem_ars
        if len(containers) == 1 and action_rows:
            if containers[0]["components"] and containers[0]["components"][-1].get("type") != 14:
                containers[0]["components"].append({"type": 14, "divider": True, "spacing": 1})
            containers[0]["components"].extend(action_rows[:5])
            result = top_prefix + containers
        elif action_rows:
            result = top_prefix + containers + action_rows[:5]
        else:
            result = top_prefix + containers

    return _compact_v2_components(result, max_total=40)


def build_v2_components_with_hero_cta(
    embeds: Sequence[discord.Embed] = (),
    *,
    content: Optional[str] = None,
    file_filenames: Sequence[str] = (),
    action_row_dicts: Sequence[dict] = (),
    accent_color: Optional[int | discord.Color] = None,
    hero_custom_ids: Sequence[str] = (),
    hero_label_keywords: Sequence[str] = (),
    collapsible_mode: str = "auto",
    collapsible_keep_open: int = 1,
    collapsible_expand_first: bool = False,
    media_items: Optional[Sequence[dict]] = None,
    spoiler: bool = False,
    thumbnail_size: Optional[int] = None,
    overflow_in_header_section: bool = False,
) -> list[dict]:
    """핵심 CTA 버튼 1개를 컨테이너 상단 Section(type 9)의 Button Accessory(type 2)로 승격합니다.

    - 썸네일이 없는 카드: 첫 TextDisplay 헤더 옆에 CTA 버튼을 바로 배치(긴 본문은 깔끔하게 아래로 분리)
    - 썸네일이 있는 카드: 썸네일을 유지한 채 분리된 본문 TextDisplay가 있으면 그 옆에 배치, 아니면 하단 ActionRow 유지
    - 매칭되는 버튼이 없거나 배치 대상 TextDisplay가 없으면 원본 ActionRow를 그대로 보존(버튼 유실 원천 차단)
    """
    raw_rows = [
        dict(r) for r in (action_row_dicts or [])
        if isinstance(r, dict) and r.get("components")
    ]
    cids_list = [str(c) for c in (hero_custom_ids or []) if c]
    kws_list = [str(k) for k in (hero_label_keywords or []) if k]

    # 우선순위대로 승격 후보 버튼 1개 탐색 (type 2 Button만 허용, Select 제외)
    matched_pos: Optional[tuple[int, int]] = None
    matched_btn: Optional[dict] = None

    def _find_match() -> tuple[Optional[tuple[int, int]], Optional[dict]]:
        for target_cid in cids_list:
            for r_i, row in enumerate(raw_rows):
                for c_i, comp in enumerate(row.get("components") or []):
                    if not isinstance(comp, dict) or comp.get("type") != 2:
                        continue
                    cid = str(comp.get("custom_id") or "")
                    if cid and (cid == target_cid or cid.endswith(f":{target_cid}")):
                        return (r_i, c_i), dict(comp)
        for kw in kws_list:
            for r_i, row in enumerate(raw_rows):
                for c_i, comp in enumerate(row.get("components") or []):
                    if not isinstance(comp, dict) or comp.get("type") != 2:
                        continue
                    lbl = str(comp.get("label") or "")
                    if lbl and kw in lbl:
                        return (r_i, c_i), dict(comp)
        return None, None

    matched_pos, matched_btn = _find_match()
    if matched_btn is None or matched_pos is None:
        return build_v2_components_from_payload(
            embeds,
            content=content,
            file_filenames=file_filenames,
            action_row_dicts=raw_rows,
            accent_color=accent_color,
            collapsible_mode=collapsible_mode,
            collapsible_keep_open=collapsible_keep_open,
            collapsible_expand_first=collapsible_expand_first,
            media_items=media_items,
            spoiler=spoiler,
            thumbnail_size=thumbnail_size,
            overflow_in_header_section=overflow_in_header_section,
        )

    # 후보 버튼을 제외한 나머지 ActionRow 구성
    rem_rows: list[dict] = []
    for r_i, row in enumerate(raw_rows):
        kept = [
            comp for c_i, comp in enumerate(row.get("components") or [])
            if not (r_i == matched_pos[0] and c_i == matched_pos[1])
        ]
        if kept:
            rem_rows.append({"type": 1, "components": kept})

    base = build_v2_components_from_payload(
        embeds,
        content=content,
        file_filenames=file_filenames,
        action_row_dicts=rem_rows,
        accent_color=accent_color,
        collapsible_mode=collapsible_mode,
        collapsible_keep_open=collapsible_keep_open,
        collapsible_expand_first=collapsible_expand_first,
        media_items=media_items,
        spoiler=spoiler,
        thumbnail_size=thumbnail_size,
        overflow_in_header_section=False,
    )

    c0 = next((n for n in base if isinstance(n, dict) and n.get("type") == 17), None)
    if c0 is None or not isinstance(c0.get("components"), list) or not c0["components"]:
        return build_v2_components_from_payload(
            embeds,
            content=content,
            file_filenames=file_filenames,
            action_row_dicts=raw_rows,
            accent_color=accent_color,
            collapsible_mode=collapsible_mode,
            collapsible_keep_open=collapsible_keep_open,
            collapsible_expand_first=collapsible_expand_first,
            media_items=media_items,
            spoiler=spoiler,
            thumbnail_size=thumbnail_size,
            overflow_in_header_section=overflow_in_header_section,
        )

    kids = c0["components"]
    placed = False
    if kids[0].get("type") == 10:
        txt = str(kids[0].get("content") or "")
        lines = txt.splitlines()
        if len(lines) >= 4 and len(txt) > 180 and any(ln.strip().startswith("## ") for ln in lines[:2]):
            split_at = 2 if lines[0].strip().startswith("-# ") else 1
            if split_at < len(lines) and lines[split_at].strip() and len(lines[split_at].strip()) <= 110 and not lines[split_at].strip().startswith(("•", "-", "```", ">")):
                split_at += 1
            head_txt = "\n".join(lines[:split_at]).strip()
            body_txt = "\n".join(lines[split_at:]).strip()
            if head_txt and body_txt:
                kids[0] = {
                    "type": 9,
                    "components": [{"type": 10, "content": head_txt}],
                    "accessory": matched_btn,
                }
                kids.insert(1, {"type": 14, "divider": False, "spacing": 1})
                kids.insert(2, {"type": 10, "content": body_txt})
                placed = True
        if not placed:
            kids[0] = {
                "type": 9,
                "components": [kids[0]],
                "accessory": matched_btn,
            }
            placed = True
    elif kids[0].get("type") == 9:
        for idx_k in range(1, min(len(kids), 4)):
            node_k = kids[idx_k]
            if node_k.get("type") == 10:
                t_k = str(node_k.get("content") or "").strip()
                if t_k and not t_k.startswith("-# "):
                    kids[idx_k] = {
                        "type": 9,
                        "components": [node_k],
                        "accessory": matched_btn,
                    }
                    placed = True
                    break

    if not placed:
        return build_v2_components_from_payload(
            embeds,
            content=content,
            file_filenames=file_filenames,
            action_row_dicts=raw_rows,
            accent_color=accent_color,
            collapsible_mode=collapsible_mode,
            collapsible_keep_open=collapsible_keep_open,
            collapsible_expand_first=collapsible_expand_first,
            media_items=media_items,
            spoiler=spoiler,
            thumbnail_size=thumbnail_size,
            overflow_in_header_section=overflow_in_header_section,
        )

    return _compact_v2_components(base, max_total=40)


class _V2EmbedCardView(SafeLayoutView):
    """버튼 없는 Embed/텍스트 전용 Components V2 응답을 감싸는 경량 LayoutView"""

    def __init__(self, components: Optional[list[dict]] = None):
        super().__init__(timeout=None)
        if components:
            self._raw_components = list(components)
        else:
            self._raw_components = [{
                "type": 17,
                "accent_color": 0x5865F2,
                "spoiler": False,
                "components": [{"type": 10, "content": "·"}],
            }]

    def has_components_v2(self) -> bool:
        return True

    def is_dispatchable(self) -> bool:
        return False

    def to_components(self) -> list[dict]:
        return list(self._raw_components)


def build_v2_layout_from_embeds(
    embeds: Sequence[discord.Embed],
    *,
    content: Optional[str] = None,
    extra_media_urls: Optional[list[str]] = None,
    file_filenames: Optional[list[str]] = None,
    action_rows: Optional[list[discord.ui.ActionRow]] = None,
    accent_color: Optional[int | discord.Color] = None,
) -> SafeLayoutView:
    """Embed 리스트를 Discord Components V2 SafeLayoutView(Container)로 변환합니다."""
    emb_list = [e for e in (embeds or []) if isinstance(e, discord.Embed)]
    f_names = list(file_filenames or [])
    ar_dicts = [ar.to_component_dict() for ar in (action_rows or [])]
    raw_comps = build_v2_components_from_payload(
        emb_list,
        content=content,
        file_filenames=f_names,
        action_row_dicts=ar_dicts,
        accent_color=accent_color,
    )
    if extra_media_urls:
        valid_extra = [str(u).strip() for u in extra_media_urls if _is_valid_v2_media_url(u)]
        if valid_extra:
            first_c = next((n for n in raw_comps if n.get("type") == 17), None)
            if first_c is not None:
                kids = first_c.setdefault("components", [])
                mg = next((k for k in kids if k.get("type") == 12), None)
                if mg is not None:
                    items_list = mg.setdefault("items", [])
                    for u in valid_extra:
                        if len(items_list) < 10:
                            items_list.append({"media": {"url": u}, "spoiler": False})
                else:
                    kids.append({
                        "type": 12,
                        "items": [{"media": {"url": u}, "spoiler": False} for u in valid_extra[:10]],
                    })
            raw_comps = _compact_v2_components(raw_comps, max_total=40)
    return _V2EmbedCardView(raw_comps)


def build_v2_layout_from_embed(
    embed: Optional[discord.Embed],
    *,
    content: Optional[str] = None,
    extra_media_urls: Optional[list[str]] = None,
    file_filenames: Optional[list[str]] = None,
    action_rows: Optional[list[discord.ui.ActionRow]] = None,
    accent_color: Optional[int | discord.Color] = None,
) -> SafeLayoutView:
    """임의의 discord.Embed를 Discord Components V2 SafeLayoutView(Container)로 변환합니다."""
    emb_list = [embed] if isinstance(embed, discord.Embed) else []
    return build_v2_layout_from_embeds(
        emb_list,
        content=content,
        extra_media_urls=extra_media_urls,
        file_filenames=file_filenames,
        action_rows=action_rows,
        accent_color=accent_color,
    )


def sync_page_number_buttons(
    view: discord.ui.View,
    *,
    current_page: int,
    total_pages: int,
    row: int,
    on_select: Callable[[discord.Interaction, int], Awaitable[None]],
    zero_indexed: bool = True,
    max_buttons: int = 5,
    active_style: discord.ButtonStyle = discord.ButtonStyle.primary,
    label_fn: Optional[Callable[[int, bool], str]] = None,
    custom_id_prefix: Optional[str] = None,
) -> None:
    """
    페이지네이션 View의 지정 row에 슬라이딩 윈도우 페이지 번호 버튼(최대 5개)을 동기화합니다.
    - total_pages <= 1 이면 기존 페이지 번호 버튼만 정리하고 추가하지 않습니다.
    - 현재 페이지는 active_style + '● Np' 표시 + disabled=True로 한눈에 구분됩니다.
    - 기존 데코레이터 버튼/셀렉트는 건드리지 않고 _is_page_num_btn 마커가 붙은 버튼만 교체합니다.
    """
    prefix = custom_id_prefix or f"norosi:{view.__class__.__name__}:pnum"
    view._page_num_on_select = on_select
    view._page_num_prefix = prefix

    for child in list(view.children):
        if getattr(child, "_is_page_num_btn", False):
            view.remove_item(child)

    if total_pages <= 1:
        return

    cap = max(1, min(5, int(max_buttons)))
    if zero_indexed:
        cur_0 = max(0, min(int(current_page), total_pages - 1))
        has_active = True
    else:
        has_active = 1 <= int(current_page) <= total_pages
        cur_0 = (int(current_page) - 1) if has_active else 0

    if total_pages <= cap:
        start_0, end_0 = 0, total_pages
    else:
        half = cap // 2
        start_0 = max(0, cur_0 - half)
        end_0 = start_0 + cap
        if end_0 > total_pages:
            end_0 = total_pages
            start_0 = max(0, end_0 - cap)

    def _make_cb(target_page: int):
        async def _cb(interaction: discord.Interaction):
            await on_select(interaction, target_page)
        return _cb

    for idx_0 in range(start_0, end_0):
        target_val = idx_0 if zero_indexed else (idx_0 + 1)
        disp_num = idx_0 + 1
        is_active = has_active and (target_val == current_page)
        lbl = label_fn(target_val, is_active) if label_fn else (f"● {disp_num}p" if is_active else f"{disp_num}p")
        btn = discord.ui.Button(
            label=str(lbl)[:80],
            style=active_style if is_active else discord.ButtonStyle.secondary,
            disabled=is_active,
            row=row,
            custom_id=f"{prefix}:{target_val}"[:100],
        )
        btn._is_page_num_btn = True
        btn.callback = _make_cb(target_val)
        view.add_item(btn)


def reconstruct_safe_view(view_cls_or_name: type[SafeView | SafeLayoutView] | str, interaction: discord.Interaction) -> Optional[SafeView | SafeLayoutView]:
    """
    봇 재시작 또는 코드 업데이트로 메모리에서 유실된 SafeView / SafeLayoutView를 인터랙션 컨텍스트로부터 지능적으로 복원합니다.
    """
    if isinstance(view_cls_or_name, str):
        view_cls = SAFE_VIEW_REGISTRY.get(view_cls_or_name)
    else:
        view_cls = view_cls_or_name

    if not view_cls or not isinstance(view_cls, type) or not issubclass(view_cls, (discord.ui.View, discord.ui.LayoutView)):
        return None
    if not (issubclass(view_cls, (SafeView, SafeLayoutView)) or view_cls.__name__ in SAFE_VIEW_REGISTRY):
        return None

    try:
        sig = inspect.signature(view_cls.__init__)
        cached_data = None

        def _data():
            nonlocal cached_data
            if cached_data is None:
                cached_data = get_cached_data()
            return cached_data

        inter_msg = getattr(interaction, "message", None)
        orig_inter = getattr(inter_msg, "interaction_metadata", None) if inter_msg is not None else None
        meta_user = getattr(orig_inter, "user", None)
        orig_user = meta_user if isinstance(getattr(meta_user, "id", None), int) else interaction.user

        kwargs = {}
        for name, p in sig.parameters.items():
            if name == "self":
                continue
            if name in ("bot", "bot_instance"):
                kwargs[name] = interaction.client
            elif name in ("interaction",):
                kwargs[name] = interaction
            elif name in ("owner",):
                kwargs[name] = orig_user
            elif name in ("owner_id", "author_id", "admin_id"):
                kwargs[name] = getattr(orig_user, "id", 0)
            elif name in ("user", "caller", "member", "viewer", "target_user", "host_user", "author", "host"):
                kwargs[name] = orig_user
            elif name in ("requester", "target"):
                kwargs[name] = interaction.user
            elif name in ("guild",):
                kwargs[name] = interaction.guild
            elif name in ("guild_id",):
                kwargs[name] = getattr(interaction, "guild_id", None) or (interaction.guild.id if interaction.guild else 0)
            elif name in ("guild_name",):
                kwargs[name] = getattr(interaction.guild, "name", "서버") if interaction.guild else "서버"
            elif name in ("channel", "target_channel", "default_channel"):
                kwargs[name] = interaction.channel
            elif name in ("channel_id", "target_channel_id"):
                kwargs[name] = getattr(interaction, "channel_id", None) or 0
            elif name == "title":
                kwargs[name] = "공지사항 안내" if view_cls.__name__ == "AnnouncementPreviewView" else "반응역할 안내"
            elif name == "content" and view_cls.__name__ == "AnnouncementPreviewView":
                kwargs[name] = "내용을 입력해 주세요."
            elif name in ("data",):
                kwargs[name] = _data()
            elif name == "summary":
                if view_cls.__name__.startswith("Fishing"):
                    import fishing_core
                    gid = getattr(interaction, "guild_id", None) or (interaction.guild.id if interaction.guild else 0)
                    kwargs[name] = fishing_core.get_user_fishing_summary(
                        gid, orig_user.id, getattr(orig_user, "display_name", "강태공")
                    )
                else:
                    kwargs[name] = {}
            elif name in ("s_ddays",):
                kwargs[name] = safe_get_dict(_data(), "user_profiles", str(orig_user.id), "secret_ddays")
            elif name in ("partner_id",):
                p_val = safe_get_dict(_data(), "user_profiles", str(orig_user.id)).get("partner_id", "")
                kwargs[name] = str(p_val or "")
            elif name in ("ddays",):
                kwargs[name] = as_dict(_data().get("ddays"))
            elif name in ("guild_cfg",):
                gid_s = str(getattr(interaction, "guild_id", None) or (interaction.guild.id if interaction.guild else 0))
                kwargs[name] = safe_get_dict(_data(), "server_logs", gid_s)
            elif name == "card_list" and view_cls.__name__ == "MyInventoryView":
                gid_s = str(getattr(interaction, "guild_id", None) or (interaction.guild.id if interaction.guild else 0))
                uid_s = str(getattr(orig_user, "id", 0))
                u_cards = safe_get_dict(_data(), "gacha_users", GLOBAL_GACHA_BUCKET, uid_s, "cards")
                kwargs[name] = [c for c in u_cards.values() if isinstance(c, dict)]
            elif name in ("liked_music", "music_list"):
                uid_s = str(getattr(orig_user, "id", 0))
                lm = safe_get_dict(_data(), "user_profiles", uid_s).get("liked_music")
                kwargs[name] = list(lm) if isinstance(lm, list) else []
            elif name == "entries" and view_cls.__name__ == "OwnerVersionChangelogView":
                kwargs[name] = None
            elif name in (
                "card_list", "items", "options", "all_prob_cards", "stats_list",
                "first_set", "initial_drawn",
                "matches", "inactive_list", "entries",
            ):
                kwargs[name] = []
            elif name == "cal_info":
                gid = getattr(interaction, "guild_id", None) or (interaction.guild.id if interaction.guild else 0)
                gname = interaction.guild.name if interaction.guild else "개인 메시지(DM)"
                kwargs[name] = build_monthly_attendance_calendar(
                    gid, gname, orig_user.id, getattr(orig_user, "display_name", "유저")
                )
            elif name == "stats":
                if view_cls.__name__ == "TitleStudioView":
                    kwargs[name] = None
                elif view_cls.__name__ == "CardPokedexView":
                    kwargs[name] = get_card_pokedex_stats(
                        getattr(interaction, "guild_id", None) or (interaction.guild.id if interaction.guild else 0), orig_user.id
                    )
                else:
                    kwargs[name] = {}
            elif name == "game":
                kwargs[name] = "프로세카" if view_cls.__name__ == "RecruitLobbyView" else {}
            elif name == "capacity":
                kwargs[name] = 5
            elif name == "goal":
                kwargs[name] = "자유 멀티"
            elif name == "studio_view":
                if view_cls.__name__ == "ReactionRoleBuilderView":
                    _roles_mod = importlib.import_module("cogs.roles")
                    kwargs[name] = _roles_mod.ReactionRoleStudioView(interaction.guild, orig_user)
                else:
                    _music_mod = importlib.import_module("cogs.music")
                    kwargs[name] = _music_mod.PlaylistStudioView(orig_user, interaction.user, _data())
            elif name == "title_str":
                kwargs[name] = "🎵 음악 보관함"
            elif name == "days_threshold":
                kwargs[name] = 30
            elif name == "total_members":
                kwargs[name] = getattr(interaction.guild, "member_count", 1) or 1
            elif name == "track_info":
                kwargs[name] = {
                    "title": "추천 곡",
                    "artist": "Various Artists",
                    "url": "https://www.youtube.com",
                    "platform": "YouTube",
                }
            elif name == "prefs" and view_cls.__name__ == "PersonalNotifySettingsView":
                kwargs[name] = None
            elif name == "recurring":
                uid_s = str(getattr(orig_user, "id", 0))
                rec = as_dict(safe_get_dict(_data(), "user_profiles", uid_s).get("todo")).get("recurring")
                kwargs[name] = rec if isinstance(rec, list) else []
            elif name == "challenger":
                kwargs[name] = orig_user
            elif name == "prefs":
                kwargs[name] = as_dict(_data().get("music_prefs")) or DEFAULT_CONFIG["music_prefs"]
            elif name == "playlist_data":
                kwargs[name] = {"id": "pl_1", "name": "공유 플레이리스트", "description": "", "tracks": []}
            elif name == "profile":
                uid_s = str(getattr(orig_user, "id", 0))
                kwargs[name] = safe_get_dict(_data(), "user_profiles", uid_s)
            elif name == "pickup_cfg":
                kwargs[name] = as_dict(_data().get("gacha_pickup")) or copy.deepcopy(DEFAULT_CONFIG["gacha_pickup"])
            elif name == "preview_info" and view_cls.__name__ == "DuplicateConvertConfirmView":
                gid = getattr(interaction, "guild_id", None) or (interaction.guild.id if interaction.guild else 0)
                kwargs[name] = preview_duplicate_cards(gid, getattr(orig_user, "id", 0))
            elif name == "events" and view_cls.__name__ == "EventHubView":
                import community_core
                gid = getattr(interaction, "guild_id", None) or (interaction.guild.id if interaction.guild else 0)
                kwargs[name] = community_core.get_guild_events(_data(), gid, include_closed=False) if gid else []
            elif name in (
                "user_cfg", "config", "card",
                "preview_info", "hall_of_fame", "req_card", "tgt_card", "req_cards", "tgt_cards",
            ):
                kwargs[name] = {}
            elif name in ("year",):
                kwargs[name] = datetime.datetime.now(KST).year
            elif name in ("month",):
                kwargs[name] = datetime.datetime.now(KST).month
            elif name in ("player",):
                _music_mod = importlib.import_module("cogs.music")
                kwargs[name] = _music_mod.get_voice_player(interaction.client, interaction.guild) if interaction.guild else None
            elif name == "schedules":
                raw_scheds = _data().get("music_schedules")
                kwargs[name] = list(raw_scheds) if isinstance(raw_scheds, list) else []
            elif name == "track":
                kwargs[name] = {}
            elif name == "playlist_id":
                kwargs[name] = "pl_1"
            elif name == "description":
                kwargs[name] = "원하는 역할의 버튼을 눌러 역할을 받거나 해제하세요!"
            elif name == "mode" and view_cls.__name__ == "ReactionRoleBuilderView":
                kwargs[name] = "multiple"
            elif name == "mode" and p.default is not inspect.Parameter.empty:
                kwargs[name] = p.default
            elif name == "query":
                kwargs[name] = "서울"
            elif name == "weather_info":
                kwargs[name] = {}
            elif name == "opponent":
                kwargs[name] = None
            elif p.default is not inspect.Parameter.empty:
                kwargs[name] = p.default
            else:
                kwargs[name] = None

        inst = view_cls(**kwargs)
        if interaction.message:
            inst.message = interaction.message
            compat_inter = wrap_v2_compat_interaction(interaction)
            view_name = getattr(view_cls, "__name__", str(view_cls))
            if hasattr(inst, "_restore_from_message"):
                try:
                    inst._restore_from_message(compat_inter)
                except Exception as restore_err:
                    record_runtime_error(f"{view_name}._restore_from_message", restore_err)
                    print(f"⚠️ [SafeView 상태 복원 예외] {view_name}._restore_from_message: {restore_err}", flush=True)
            else:
                try:
                    _auto_restore_view_state(inst, compat_inter)
                except Exception as auto_err:
                    record_runtime_error(f"{view_name}._auto_restore", auto_err)
                    print(f"⚠️ [SafeView 자동 복원 예외] {view_name}: {auto_err}", flush=True)
        return inst
    except Exception as e:
        print(f"⚠️ [SafeView 복원 예외] {getattr(view_cls, '__name__', str(view_cls))}: {e}", flush=True)
        return None


_RE_PAGE_NUM_P = re.compile(r"(\d+)p")
_RE_PAGE_SLASH = re.compile(r"(\d+)\s*/\s*(\d+)")
_RE_WHITESPACE = re.compile(r"\s+")
_RE_MD_LINK_TEXT = re.compile(r"\[(.+?)\]\(https?://[^)]+\)")


def reconstruct_compat_embed_from_v2(msg: Any) -> Optional[discord.Embed]:
    """Components V2 메시지의 TextDisplay/MediaGallery 트리에서 기존 _restore_from_message 호환용 Embed를 복원합니다."""
    if msg is None:
        return None
    raw_text = extract_message_text(msg)
    if not raw_text:
        return None
    lines = raw_text.splitlines()
    title = ""
    footer_text = ""
    body_lines: list[str] = []

    first_nonempty = next((i for i, ln in enumerate(lines) if ln.strip()), None)
    last_nonempty = next((i for i in range(len(lines) - 1, -1, -1) if lines[i].strip()), None)

    author_skipped = False
    for idx, ln in enumerate(lines):
        stripped = ln.strip()
        if idx == first_nonempty and stripped.startswith("-# ") and idx != last_nonempty:
            author_skipped = True
            continue
        if not title and stripped.startswith("## ") and (idx == first_nonempty or author_skipped or len(body_lines) <= 4):
            t_raw = stripped[3:].strip()
            title = _RE_MD_LINK_TEXT.sub(r"\1", t_raw)
            continue
        if idx == last_nonempty and stripped.startswith("-# "):
            footer_text = stripped[3:].strip()
            continue
        body_lines.append(ln)

    # '### 필드명\n값' 및 '**필드명**\n값' 블록은 fields로 분리하여 description과 중복되지 않도록 복원
    body_text = "\n".join(body_lines).strip()
    desc_blocks: list[str] = []
    parsed_fields: list[tuple[str, str]] = []
    if body_text:
        for block in re.split(r"\n{2,}", body_text):
            m_fld = re.match(r"^(?:###\s+(.+?)|\*\*(.+?)\*\*)\n([\s\S]+)$", block.strip())
            if m_fld and len(parsed_fields) < 25:
                f_name = (m_fld.group(1) or m_fld.group(2) or "").strip()
                f_val = m_fld.group(3).strip()
                if f_name and f_val:
                    parsed_fields.append((f_name[:256], f_val[:1024]))
                    continue
            if block.strip():
                desc_blocks.append(block)

    final_desc = "\n\n".join(desc_blocks).strip()

    # Container(type 17) accent_color 복원
    restored_color: Optional[int] = None
    for comp in (getattr(msg, "components", None) or []):
        if isinstance(comp, dict) and comp.get("type") == 17 and isinstance(comp.get("accent_color"), int):
            restored_color = int(comp["accent_color"])
            break
        raw_c = getattr(comp, "_raw_data", None)
        if isinstance(raw_c, dict) and raw_c.get("type") == 17 and isinstance(raw_c.get("accent_color"), int):
            restored_color = int(raw_c["accent_color"])
            break
        acc_c = getattr(comp, "accent_color", None) or getattr(comp, "accent_colour", None)
        if acc_c is not None:
            try:
                restored_color = int(getattr(acc_c, "value", acc_c))
                break
            except Exception:
                pass

    emb = discord.Embed(
        title=title or None,
        description=final_desc or None,
        color=discord.Color(restored_color) if restored_color is not None else None,
    )
    if footer_text:
        emb.set_footer(text=footer_text)
    for f_name, f_val in parsed_fields:
        emb.add_field(name=f_name, value=f_val, inline=False)

    # Thumbnail(type 11) 및 MediaGallery(type 12) 첫 유효 미디어 URL 복원
    thumb_url: Optional[str] = None
    image_url: Optional[str] = None

    def _extract_media_url(obj: Any) -> Optional[str]:
        if isinstance(obj, dict):
            m = obj.get("media")
            if isinstance(m, dict):
                return m.get("url")
            return obj.get("url")
        m = getattr(obj, "media", None)
        if m is not None:
            return getattr(m, "url", None)
        return getattr(obj, "url", None)

    def _walk_media(node: Any) -> None:
        nonlocal thumb_url, image_url
        if node is None or (thumb_url and image_url):
            return
        if isinstance(node, (list, tuple)):
            for it in node:
                _walk_media(it)
            return
        if isinstance(node, dict):
            ntype = node.get("type")
            if ntype == 11 and not thumb_url:
                u = _extract_media_url(node)
                if _is_valid_v2_media_url(u):
                    thumb_url = str(u).strip()
            elif ntype == 12 and not image_url:
                for it in (node.get("items") or []):
                    u = _extract_media_url(it)
                    if _is_valid_v2_media_url(u):
                        image_url = str(u).strip()
                        break
            elif ntype == 24 and isinstance(node.get("items"), list):
                for it in node["items"]:
                    if isinstance(it, dict) and it.get("components"):
                        _walk_media(it["components"])
                return
            if node.get("accessory"):
                _walk_media(node["accessory"])
            if node.get("components"):
                _walk_media(node["components"])
            return
        raw_d = getattr(node, "_raw_data", None)
        if isinstance(raw_d, dict) and raw_d.get("type") == 24:
            _walk_media(raw_d)
            return
        ctype = getattr(node, "type", None)
        if ctype == discord.ComponentType.thumbnail and not thumb_url:
            u = _extract_media_url(node)
            if _is_valid_v2_media_url(u):
                thumb_url = str(u).strip()
        elif ctype == discord.ComponentType.media_gallery and not image_url:
            for it in (getattr(node, "items", None) or []):
                u = _extract_media_url(it)
                if _is_valid_v2_media_url(u):
                    image_url = str(u).strip()
                    break
        items_attr = getattr(node, "items", None)
        if isinstance(items_attr, (list, tuple)) and ctype != discord.ComponentType.media_gallery:
            for it in items_attr:
                sub_c = it.get("components") if isinstance(it, dict) else (getattr(it, "components", None) or getattr(it, "children", None))
                if sub_c:
                    _walk_media(sub_c)
        acc = getattr(node, "accessory", None)
        if acc is not None:
            _walk_media(acc)
        kids = getattr(node, "children", None) or getattr(node, "components", None) or []
        if kids:
            _walk_media(kids)

    _walk_media(getattr(msg, "components", None) or [])
    if thumb_url:
        emb.set_thumbnail(url=thumb_url)
    if image_url:
        emb.set_image(url=image_url)
    return emb


def flatten_v2_action_rows(msg: Any) -> list[Any]:
    """Components V2 트리 안의 모든 ActionRow(및 Section의 Button accessory)를 1차원 row 리스트로 평탄화합니다."""
    if msg is None:
        return []
    rows: list[Any] = []
    seen_ids: set[int] = set()

    def _is_interactive_node(n: Any) -> bool:
        if isinstance(n, dict):
            return n.get("type") in (2, 3, 5, 6, 7, 8)
        t = getattr(n, "type", None)
        if t in (
            discord.ComponentType.button,
            discord.ComponentType.select,
            discord.ComponentType.user_select,
            discord.ComponentType.role_select,
            discord.ComponentType.mentionable_select,
            discord.ComponentType.channel_select,
        ):
            return True
        return isinstance(
            n,
            (
                discord.ui.Button,
                discord.ui.Select,
                discord.ui.UserSelect,
                discord.ui.RoleSelect,
                discord.ui.ChannelSelect,
                discord.ui.MentionableSelect,
            ),
        )

    def _walk(node: Any) -> None:
        if node is None:
            return
        if isinstance(node, (list, tuple)):
            for it in node:
                _walk(it)
            return
        nid = id(node)
        if nid in seen_ids:
            return
        seen_ids.add(nid)

        if isinstance(node, dict):
            ntype = node.get("type")
            if ntype == 1:
                children: list[Any] = []
                for c in (node.get("components") or []):
                    if isinstance(c, dict) and c.get("type") == 25:
                        for grp in (c.get("groups") or []):
                            if isinstance(grp, dict):
                                for mi in (grp.get("components") or []):
                                    if isinstance(mi, dict):
                                        children.append(_dict_comp_to_ns(mi))
                    else:
                        children.append(_dict_comp_to_ns(c))
                rows.append(types.SimpleNamespace(children=children))
                return
            if ntype == 25 and isinstance(node.get("groups"), list):
                mi_children: list[Any] = []
                for grp in node["groups"]:
                    if isinstance(grp, dict):
                        for mi in (grp.get("components") or []):
                            if isinstance(mi, dict):
                                mi_children.append(_dict_comp_to_ns(mi))
                if mi_children:
                    rows.append(types.SimpleNamespace(children=mi_children))
                return
            if ntype == 24 and isinstance(node.get("items"), list):
                for it in node["items"]:
                    if isinstance(it, dict) and it.get("components"):
                        _walk(it["components"])
                return
            acc = node.get("accessory")
            if isinstance(acc, dict) and acc.get("type") == 2:
                rows.append(types.SimpleNamespace(children=[_dict_comp_to_ns(acc)]))
            elif isinstance(acc, dict) and acc.get("type") == 25:
                _walk(acc)
            for c in (node.get("components") or []):
                _walk(c)
            return

        raw_d = getattr(node, "_raw_data", None)
        if isinstance(raw_d, dict) and raw_d.get("type") == 25:
            _walk(raw_d)
            return
        ctype = getattr(node, "type", None)
        if ctype == discord.ComponentType.action_row or isinstance(node, discord.ui.ActionRow):
            kids = getattr(node, "children", None) or getattr(node, "components", None) or []
            flat_kids: list[Any] = []
            for k in kids:
                k_raw = getattr(k, "_raw_data", None)
                if isinstance(k_raw, dict) and k_raw.get("type") == 25:
                    for grp in (k_raw.get("groups") or []):
                        if isinstance(grp, dict) and isinstance(grp.get("components"), list):
                            flat_kids.extend(_dict_comp_to_ns(c) for c in grp["components"] if isinstance(c, dict))
                elif isinstance(k, dict) and k.get("type") == 25:
                    for grp in (k.get("groups") or []):
                        if isinstance(grp, dict) and isinstance(grp.get("components"), list):
                            flat_kids.extend(_dict_comp_to_ns(c) for c in grp["components"] if isinstance(c, dict))
                else:
                    flat_kids.append(k)
            if flat_kids:
                rows.append(types.SimpleNamespace(children=flat_kids))
            return
        acc = getattr(node, "accessory", None)
        if acc is not None and _is_interactive_node(acc):
            rows.append(types.SimpleNamespace(children=[acc]))
        kids = getattr(node, "children", None) or getattr(node, "components", None) or []
        if kids and any(_is_interactive_node(k) or hasattr(k, "custom_id") for k in kids):
            rows.append(types.SimpleNamespace(children=list(kids)))
            return
        if kids:
            _walk(kids)

    def _dict_comp_to_ns(d: Any) -> Any:
        if not isinstance(d, dict):
            return d
        opts = [
            types.SimpleNamespace(
                label=o.get("label", ""),
                value=o.get("value", ""),
                default=bool(o.get("default", False)),
            )
            for o in (d.get("options") or [])
            if isinstance(o, dict)
        ]
        raw_style = d.get("style")
        norm_style = raw_style
        if isinstance(raw_style, int) and not isinstance(raw_style, bool):
            try:
                norm_style = discord.ButtonStyle(raw_style)
            except Exception:
                norm_style = raw_style
        return types.SimpleNamespace(
            type=d.get("type"),
            custom_id=d.get("custom_id", ""),
            label=d.get("label", ""),
            disabled=bool(d.get("disabled", False)),
            style=norm_style,
            options=opts,
        )

    _walk(getattr(msg, "components", None) or [])
    return rows


class _V2CompatMessageProxy:
    """V2 메시지를 기존 V1 embed/components 기반 _restore_from_message에 투명하게 연결하는 프록시"""

    def __init__(self, msg: Any):
        self._msg = msg
        raw_embeds = getattr(msg, "embeds", None) or []
        if raw_embeds:
            self._embeds = list(raw_embeds)
        else:
            compat_emb = reconstruct_compat_embed_from_v2(msg)
            self._embeds = [compat_emb] if compat_emb is not None else []
        self._components = flatten_v2_action_rows(msg)

    @property
    def embeds(self) -> list[Any]:
        return self._embeds

    @property
    def components(self) -> list[Any]:
        return self._components

    def __getattr__(self, name: str) -> Any:
        return getattr(self._msg, name)


class _V2CompatInteractionProxy:
    """interaction.message만 _V2CompatMessageProxy로 감싸는 경량 프록시"""

    def __init__(self, interaction: Any, msg_proxy: _V2CompatMessageProxy):
        self._interaction = interaction
        self._msg_proxy = msg_proxy

    @property
    def message(self) -> _V2CompatMessageProxy:
        return self._msg_proxy

    def __getattr__(self, name: str) -> Any:
        return getattr(self._interaction, name)


def wrap_v2_compat_interaction(interaction: Any) -> Any:
    """V2 메시지면 _V2CompatInteractionProxy로 감싸고, 이미 V1이면 원본 인터랙션을 반환합니다."""
    if interaction is None:
        return None
    msg = getattr(interaction, "message", None)
    if msg is None:
        return interaction
    if getattr(msg, "embeds", None):
        return interaction
    comps = getattr(msg, "components", None) or []
    if not comps:
        return interaction
    is_v2_flag = is_v2_message(msg)
    has_v2_node = is_v2_flag or any(
        (isinstance(c, dict) and c.get("type") in (9, 10, 12, 13, 14, 17))
        or getattr(c, "type", None) in (
            discord.ComponentType.section,
            discord.ComponentType.text_display,
            discord.ComponentType.media_gallery,
            discord.ComponentType.file,
            discord.ComponentType.separator,
            discord.ComponentType.container,
        )
        for c in comps
    )
    if not has_v2_node:
        return interaction
    return _V2CompatInteractionProxy(interaction, _V2CompatMessageProxy(msg))


def _auto_restore_view_state(inst: SafeView, interaction: discord.Interaction) -> None:
    """커스텀 _restore_from_message가 없는 View에 대해 메시지 임베드/컴포넌트(V1/V2 공통)로부터 페이지·필터 상태를 자동 복원합니다."""
    msg = getattr(interaction, "message", None)
    if not msg:
        return

    flat_rows = flatten_v2_action_rows(msg) or (getattr(msg, "components", []) or [])

    # 1. 활성 페이지 번호 버튼(:pnum: 또는 ● Np 또는 📄 X/Y) 또는 임베드 페이지 표기로부터 page / current_page 복원
    restored_page_0: Optional[int] = None
    for row in flat_rows:
        for comp in getattr(row, "children", []) or []:
            cid = getattr(comp, "custom_id", "") or ""
            lbl = getattr(comp, "label", "") or ""
            is_dis = bool(getattr(comp, "disabled", False))
            if is_dis and (":pnum:" in cid or lbl.startswith("● ")):
                m_num = _RE_PAGE_NUM_P.search(lbl)
                if m_num:
                    restored_page_0 = max(0, int(m_num.group(1)) - 1)
                    break
            elif is_dis and ("/" in lbl):
                m_sl = _RE_PAGE_SLASH.search(lbl)
                if m_sl:
                    restored_page_0 = max(0, int(m_sl.group(1)) - 1)
                    break
        if restored_page_0 is not None:
            break

    raw_embeds = getattr(msg, "embeds", None) or []
    emb = raw_embeds[0] if raw_embeds else reconstruct_compat_embed_from_v2(msg)
    if restored_page_0 is None and emb is not None:
        blob_parts = [
            getattr(emb, "title", "") or "",
            getattr(emb, "description", "") or "",
            getattr(getattr(emb, "footer", None), "text", "") or "",
        ]
        for fld in getattr(emb, "fields", []) or []:
            blob_parts.append(getattr(fld, "name", "") or "")
            blob_parts.append(getattr(fld, "value", "") or "")
        blob = " ".join(blob_parts)
        m_pg = (
            re.search(r"페이지\s*(\d+)\s*/\s*(\d+)", blob)
            or re.search(r"\((\d+)\s*/\s*(\d+)p?\)", blob)
            or re.search(r"`(\d+)\s*/\s*(\d+)p?`", blob)
        )
        if m_pg:
            restored_page_0 = max(0, int(m_pg.group(1)) - 1)

    if restored_page_0 is not None:
        for attr in ("page", "current_page", "cur_page"):
            if hasattr(inst, attr) and isinstance(getattr(inst, attr), int):
                # 1-indexed 뷰인지 판별 (초기값이 1이고 total_pages/max_page가 존재하는 경우)
                init_val = getattr(inst, attr)
                if init_val == 1 and any(hasattr(inst, k) for k in ("max_page", "one_indexed")):
                    setattr(inst, attr, restored_page_0 + 1)
                else:
                    setattr(inst, attr, restored_page_0)
                break

    # 2. Select 컴포넌트의 default=True 옵션 복원
    for row in flat_rows:
        for comp in getattr(row, "children", []) or []:
            opts = getattr(comp, "options", None)
            if not opts:
                continue
            def_opt = next((o for o in opts if getattr(o, "default", False)), None)
            if not def_opt:
                continue
            val = getattr(def_opt, "value", None)
            if val is None:
                continue
            cid = (getattr(comp, "custom_id", "") or "").lower()
            if "unit" in cid and hasattr(inst, "selected_unit"):
                inst.selected_unit = val
            elif "char" in cid and hasattr(inst, "selected_char_id"):
                inst.selected_char_id = int(val) if str(val).isdigit() else val
            elif "cat" in cid and hasattr(inst, "category"):
                inst.category = val
            elif "focus_cat" in cid and hasattr(inst, "selected_category"):
                inst.selected_category = None if val == "__overview__" else val
            elif "filter" in cid and hasattr(inst, "filter_val"):
                inst.filter_val = val
            elif "filter" in cid and hasattr(inst, "filter_mode"):
                inst.filter_mode = val
            elif "banner" in cid and hasattr(inst, "banner_key"):
                inst.banner_key = val
            elif "event_select" in cid and hasattr(inst, "selected_event_id"):
                inst.selected_event_id = int(val) if str(val).isdigit() else val

    for rebuild_fn in (
        "_rebuild_items",
        "_rebuild",
        "rebuild_components",
        "_build",
        "_build_items",
        "_build_components",
        "_build_buttons",
        "update_components",
        "_refresh_components",
        "_update_buttons",
        "update_buttons",
        "refresh_components",
        "sync_controls",
        "sync_buttons",
        "_sync_buttons",
        "_sync_styles",
    ):
        fn = getattr(inst, rebuild_fn, None)
        if callable(fn):
            try:
                fn()
            except TypeError:
                pass
            break


class SafeModal(discord.ui.Modal):
    """'애플리케이션 응답 없음' 먹통 방지 · 점검 모드 가드 · 신형 Label(type 18) / TextDisplay / Color Picker(type 28) 자동 업그레이드 Modal 래퍼"""

    _modal_intro: Optional[str] = None
    _modal_field_descriptions: dict[str, str] = {}
    _modal_color_pickers: dict[str, dict] = {}

    def extract_color_picker_hex(self, interaction: discord.Interaction, field_item: Any) -> Optional[str]:
        cid = str(getattr(field_item, "custom_id", "") or "")
        fallback_txt = str(getattr(field_item, "value", "") or "")
        return parse_color_picker_hex(interaction, cid, fallback_text=fallback_txt)

    def to_components(self) -> list[dict[str, Any]]:
        raw_comps = super().to_components()
        desc_map = getattr(self, "_modal_field_descriptions", None) or {}
        cp_map = getattr(self, "_modal_color_pickers", None) or {}
        cp_enabled = bool(cp_map) and _is_v2_color_picker_enabled() and not getattr(self, "_v2_color_picker_disabled", False)
        cid_to_attr: dict[str, str] = {}
        if desc_map or cp_map:
            for owner_dict in (getattr(self.__class__, "__dict__", {}), getattr(self, "__dict__", {})):
                for attr_k, attr_v in owner_dict.items():
                    attr_cid = getattr(attr_v, "custom_id", None)
                    if isinstance(attr_cid, str) and attr_cid:
                        cid_to_attr[attr_cid] = attr_k
        upgraded: list[dict[str, Any]] = []
        for comp in raw_comps:
            if (
                isinstance(comp, dict)
                and comp.get("type") == 1
                and isinstance(comp["components"], list)
                and len(comp["components"]) == 1
                and isinstance(comp["components"][0], dict)
                and comp["components"][0].get("type") == 4
            ):
                inner = dict(comp["components"][0])
                raw_lbl = str(inner.get("label") or "입력").strip()
                lbl_text = raw_lbl[:45] or "입력"
                cid = str(inner.get("custom_id") or "")
                attr_name = cid_to_attr.get(cid, "")
                inner.pop("label", None)
                cp_cfg = (cp_map.get(attr_name) or cp_map.get(cid)) if cp_enabled else None
                if isinstance(cp_cfg, dict):
                    cp_node: dict[str, Any] = {
                        "type": 28,
                        "custom_id": cid[:100],
                        "required": bool(cp_cfg.get("required", inner.get("required", False))),
                    }
                    raw_def = None
                    if inner.get("value"):
                        parsed_hex = _parse_hex_color_str(inner.get("value"))
                        if parsed_hex:
                            raw_def = int(parsed_hex[1:], 16)
                    if raw_def is None:
                        raw_def = cp_cfg.get("default")
                    if isinstance(raw_def, str):
                        parsed_hex = _parse_hex_color_str(raw_def)
                        raw_def = int(parsed_hex[1:], 16) if parsed_hex else None
                    if isinstance(raw_def, int) and not isinstance(raw_def, bool):
                        cp_node["default"] = int(raw_def) & 0xFFFFFF
                    lbl_node: dict[str, Any] = {"type": 18, "label": lbl_text, "component": cp_node}
                else:
                    lbl_node = {"type": 18, "label": lbl_text, "component": inner}
                help_desc = (
                    desc_map.get(cid)
                    or (desc_map.get(attr_name) if attr_name else None)
                    or desc_map.get(raw_lbl)
                    or desc_map.get(lbl_text)
                )
                if help_desc and str(help_desc).strip():
                    lbl_node["description"] = str(help_desc).strip()[:100]
                upgraded.append(lbl_node)
            elif isinstance(comp, dict) and comp.get("type") == 18:
                lbl_node = dict(comp)
                inner_raw = lbl_node.get("component")
                if isinstance(inner_raw, dict):
                    inner = dict(inner_raw)
                    cid = str(inner.get("custom_id") or "")
                    attr_name = cid_to_attr.get(cid, "")
                    raw_lbl = str(lbl_node.get("label") or "").strip()
                    cp_cfg = (cp_map.get(attr_name) or cp_map.get(cid)) if (cp_enabled and inner.get("type") == 4) else None
                    if isinstance(cp_cfg, dict):
                        cp_node: dict[str, Any] = {
                            "type": 28,
                            "custom_id": cid[:100],
                            "required": bool(cp_cfg.get("required", inner.get("required", False))),
                        }
                        raw_def = None
                        if inner.get("value"):
                            parsed_hex = _parse_hex_color_str(inner.get("value"))
                            if parsed_hex:
                                raw_def = int(parsed_hex[1:], 16)
                        if raw_def is None:
                            raw_def = cp_cfg.get("default")
                        if isinstance(raw_def, str):
                            parsed_hex = _parse_hex_color_str(raw_def)
                            raw_def = int(parsed_hex[1:], 16) if parsed_hex else None
                        if isinstance(raw_def, int) and not isinstance(raw_def, bool):
                            cp_node["default"] = int(raw_def) & 0xFFFFFF
                        lbl_node["component"] = cp_node
                    if not str(lbl_node.get("description") or "").strip():
                        help_desc = (
                            desc_map.get(cid)
                            or (desc_map.get(attr_name) if attr_name else None)
                            or desc_map.get(raw_lbl)
                        )
                        if help_desc and str(help_desc).strip():
                            lbl_node["description"] = str(help_desc).strip()[:100]
                upgraded.append(lbl_node)
            else:
                upgraded.append(comp)
        intro = getattr(self, "_modal_intro", None)
        if intro and str(intro).strip() and len(upgraded) < 5:
            has_td = any(isinstance(c, dict) and c.get("type") == 10 for c in upgraded)
            if not has_td:
                upgraded.insert(0, {"type": 10, "content": str(intro).strip()[:300]})
        return upgraded

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        uid = getattr(getattr(interaction, "user", None), "id", 0) or 0
        gid = getattr(interaction, "guild_id", 0) or (interaction.guild.id if getattr(interaction, "guild", None) else 0)
        client = getattr(interaction, "client", None)
        blacklisted = is_user_blacklisted(uid) or (bool(gid) and is_guild_blacklisted(gid))
        hot_reloading = bool(getattr(client, "_hot_reload_in_progress", False))
        maint = get_maintenance_mode()
        maint_enabled = bool(maint.get("enabled"))
        if not (blacklisted or hot_reloading or maint_enabled):
            return True
        if await is_bot_owner_interaction(interaction):
            return True
        if blacklisted:
            await safe_send_response(
                interaction,
                "🚫 운영 정책 위반으로 봇 이용이 제한된 계정 또는 서버입니다.",
                ephemeral=True,
            )
            return False
        if hot_reloading:
            await safe_send_response(
                interaction,
                "🚧 **현재 봇 실시간 코드 업데이트를 반영하는 중입니다.**\n-# 약 5초 후 다시 제출해 주세요!",
                ephemeral=True,
            )
            return False
        await safe_send_response(
            interaction,
            build_maintenance_block_message(maint),
            ephemeral=True,
        )
        return False

    async def on_error(self, interaction: discord.Interaction, error: Exception):
        err_code = getattr(error, "code", None)
        if isinstance(error, discord.HTTPException) and err_code == 10062:
            try:
                interaction._norosi_expired_10062 = True
            except Exception:
                pass
            print(f"ℹ️ [만료 모달 인터랙션 무시(10062)] {type(self).__name__}: 디스코드 응답 제한이 초과된 요청입니다.", flush=True)
            return
        if isinstance(error, discord.InteractionResponded) or (isinstance(error, discord.HTTPException) and err_code == 40060):
            print(f"ℹ️ [중복 모달 응답 무시(40060)] {type(self).__name__}: 이미 처리된 인터랙션입니다.", flush=True)
            return
        print(f"⚠️ [UI Modal 입력 오류]: {error}", flush=True)
        if not isinstance(error, (discord.Forbidden, discord.NotFound, discord.HTTPException)):
            record_runtime_error("SafeModal", error)
        msg = format_user_error(error, action="모달 제출")
        try:
            await safe_send_response(interaction, msg, ephemeral=True)
        except Exception:
            pass


def get_time_until_midnight_str():
    """한국 표준시(KST) 다음 자정(00:00:00)까지 남은 시간을 계산하여 반환"""
    now = datetime.datetime.now(KST)
    tomorrow_midnight = datetime.datetime.combine(
        now.date() + datetime.timedelta(days=1),
        datetime.time(0, 0, 0),
        tzinfo=KST
    )
    rem_sec = max(0, int((tomorrow_midnight - now).total_seconds()))
    h, rem = divmod(rem_sec, 3600)
    m, s = divmod(rem, 60)
    return f"{h}시간 {m}분 {s}초"


def get_mood_keyword():
    """요일 및 시간대별 감성 맞춤 음악 키워드 오프셋"""
    now = datetime.datetime.now(KST)
    weekday = now.weekday()  # 0:월 ~ 4:금, 5:토, 6:일
    hour = now.hour

    if weekday == 0 and 6 <= hour < 12:
        return random.choice(["lofi", "calm piano", "chill", "acoustic", "morning"])
    elif weekday == 4 and 18 <= hour <= 23:
        return random.choice(["pop", "upbeat", "dance", "rock", "synthwave"])
    elif weekday in (5, 6):
        return random.choice(["jazz", "r&b", "indie", "city pop", "acoustic"])
    elif hour >= 22 or hour < 5:
        return random.choice(["ambient", "lofi", "piano", "chill", "synthwave"])
    return random.choice(RANDOM_KEYWORDS)


# ==========================================
# 1-5. 가챠 전역 쿨타임 (프로세카 / 원신 / 붕괴: 스타레일 공통 3.5초, 연출 스킵 시 5.0초)
# ==========================================
GACHA_GLOBAL_COOLDOWN: dict[int, float] = {}
GACHA_COOLDOWN_SECONDS: float = 3.5
GACHA_SKIP_COOLDOWN_SECONDS: float = 5.0


def extend_gacha_cooldown(user_id: int, seconds: float) -> None:
    """연출 재생 중 재뽑기를 막기 위해 쿨타임 만료 시각을 (지금 + seconds) 이상으로 연장합니다."""
    until = time.time() + max(0.0, float(seconds))
    if GACHA_GLOBAL_COOLDOWN.get(user_id, 0.0) < until:
        GACHA_GLOBAL_COOLDOWN[user_id] = until


def check_and_update_gacha_cooldown(
    user_id: int, skip_anim: bool = False, base_seconds: float | None = None
) -> tuple[bool, float]:
    """모든 뽑기 경로(프로세카/원신/스타레일, 단차/10연차/재뽑기)에서 예외 없이 쿨타임(기본 3.5초, 연출 스킵 시 5.0초)을 강제 검사하고 갱신합니다.
    `base_seconds`를 주면 연출 보기 시 기본 쿨타임을 해당 값으로 대체합니다."""
    now = time.time()
    cooldown_until = GACHA_GLOBAL_COOLDOWN.get(user_id, 0.0)
    if now < cooldown_until:
        rem = cooldown_until - now
        return False, rem
    if len(GACHA_GLOBAL_COOLDOWN) > MAX_COOLDOWN_CACHE_SIZE:
        expired = [uid for uid, exp in list(GACHA_GLOBAL_COOLDOWN.items()) if exp <= now]
        for uid in expired:
            GACHA_GLOBAL_COOLDOWN.pop(uid, None)
    if skip_anim:
        duration = GACHA_SKIP_COOLDOWN_SECONDS
    else:
        duration = GACHA_COOLDOWN_SECONDS if base_seconds is None else float(base_seconds)
    GACHA_GLOBAL_COOLDOWN[user_id] = now + duration
    return True, 0.0


# ==========================================
# 2. 프로세카 한국/일본 서버 마스터 매핑 & DB 연동 (대사 DB 포함)
# ==========================================
UNIT_MAP = {
    "light_sound": "Leo/need",
    "idol": "MORE MORE JUMP!",
    "street": "Vivid BAD SQUAD",
    "theme_park": "원더랜즈×쇼타임",
    "school_refusal": "25시, 나이트 코드에서.",
    "piapro": "버츄얼 싱어"
}

UNIT_ORDER = [
    "Leo/need",
    "MORE MORE JUMP!",
    "Vivid BAD SQUAD",
    "원더랜즈×쇼타임",
    "25시, 나이트 코드에서.",
    "버츄얼 싱어"
]

CHARACTER_MAP = {
    1: {"name": "호시노 이치카", "unit": "Leo/need"},
    2: {"name": "텐마 사키", "unit": "Leo/need"},
    3: {"name": "모치즈키 호나미", "unit": "Leo/need"},
    4: {"name": "히노모리 시호", "unit": "Leo/need"},
    5: {"name": "하나사토 미노리", "unit": "MORE MORE JUMP!"},
    6: {"name": "키리타니 하루카", "unit": "MORE MORE JUMP!"},
    7: {"name": "모모이 아이리", "unit": "MORE MORE JUMP!"},
    8: {"name": "히노모리 시즈쿠", "unit": "MORE MORE JUMP!"},
    9: {"name": "아즈사와 코하네", "unit": "Vivid BAD SQUAD"},
    10: {"name": "시라이시 안", "unit": "Vivid BAD SQUAD"},
    11: {"name": "시노노메 아키토", "unit": "Vivid BAD SQUAD"},
    12: {"name": "아오야기 토우야", "unit": "Vivid BAD SQUAD"},
    13: {"name": "텐마 츠카사", "unit": "원더랜즈×쇼타임"},
    14: {"name": "오오토리 에무", "unit": "원더랜즈×쇼타임"},
    15: {"name": "쿠사나기 네네", "unit": "원더랜즈×쇼타임"},
    16: {"name": "카미시로 루이", "unit": "원더랜즈×쇼타임"},
    17: {"name": "요이사키 카나데", "unit": "25시, 나이트 코드에서."},
    18: {"name": "아사히나 마후유", "unit": "25시, 나이트 코드에서."},
    19: {"name": "시노노메 에나", "unit": "25시, 나이트 코드에서."},
    20: {"name": "아키야마 미즈키", "unit": "25시, 나이트 코드에서."},
    21: {"name": "하츠네 미쿠", "unit": "버츄얼 싱어"},
    22: {"name": "카가미네 린", "unit": "버츄얼 싱어"},
    23: {"name": "카가미네 렌", "unit": "버츄얼 싱어"},
    24: {"name": "메구리네 루카", "unit": "버츄얼 싱어"},
    25: {"name": "MEIKO", "unit": "버츄얼 싱어"},
    26: {"name": "KAITO", "unit": "버츄얼 싱어"}
}

DEFAULT_CHARACTER_QUOTES = {
    1: "다 함께 연주하는 이 소리를, 나는 계속 지켜가고 싶어.",
    2: "오늘도 다 같이 즐거운 추억을 잔뜩 만들자! 에헤헤♪",
    3: "누군가를 위해 따뜻하게 감싸줄 수 있는 상냥함을 갖고 싶어.",
    4: "어중간한 마음으로는 하지 않아. 목표는 언제나 프로니까.",
    5: "나도 언젠가 모두에게 내일의 희망을 전해주는 아이돌이 될 거야!",
    6: "당신이 응원해 주는 한, 저는 몇 번이고 다시 무대에 설 수 있어요.",
    7: "아이돌을 우습게 보지 마! 끝까지 웃는 얼굴로 해내겠어!",
    8: "어머, 오늘도 와주었네. 후후, 너와 함께 있으면 마음이 편안해져.",
    9: "아직은 조금 무섭지만… 안 쨩이나 모두와 함께라면 노래할 수 있어!",
    10: "최고로 뜨거운 이벤트를 넘어설 거야! 잘 따라오라고!",
    11: "타협 같은 건 안 해. 전설을 뛰어넘기 위해서 달릴 뿐이야.",
    12: "네가 옆에서 노래해 준다면, 나는 어디까지든 갈 수 있을 것 같아.",
    13: "하하하! 미래의 스타, 텐마 츠카사 님께서 오늘도 납시었다!",
    14: "원더호이~!! 오늘도 반짝반짝하고 두근두근한 하루로 만들자☆",
    15: "노래할 때만큼은… 내 마음을 솔직하게 전할 수 있는 것 같아.",
    16: "후후, 오늘도 모두를 깜짝 놀라게 할 멋진 연출을 준비해 두었단다.",
    17: "누군가를 구원할 수 있는 곡을… 오늘도 계속해서 만들어야 해.",
    18: "여기는 따뜻하네… 조금 더, 여기에 있어도 되는 걸까.",
    19: "포기하지 않고 계속 그리다 보면, 언젠가 내 그림도 인정받을 날이 올 거야!",
    20: "귀여운 건 언제나 정의라구♪ 오늘도 나답게 즐겨보자~!",
    21: "세카이에 온 걸 환영해! 오늘도 네 마음의 노래를 들려줘♪",
    22: "오늘도 기운 넘치게 노래할 테니까, 끝까지 들어줘야 해!",
    23: "최고로 신나는 리듬에 맞춰서 오늘도 다 같이 뛰어보자!",
    24: "후후, 차분하게 흐르는 선율에 몸을 맡겨보는 건 어때?",
    25: "힘든 일이 있을 때는 언제든 세카이에서 쉬어가도 괜찮단다.",
    26: "네가 나아갈 길을 찾을 수 있도록, 언제나 여기서 노래하며 응원할게."
}

ATTR_MAP = {
    "cool": "❄️쿨",
    "cute": "🌸큐트",
    "pure": "🌿퓨어",
    "happy": "🧡해피",
    "mysterious": "🌙미스테리어스"
}

RARITY_INFO = {
    "rarity_4": {"label": "★★★★", "star_num": 5, "base_rate": 3.0},
    "rarity_birthday": {"label": "🎀생일", "star_num": 4, "base_rate": 3.0},
    "rarity_3": {"label": "★★★", "star_num": 3, "base_rate": 8.5},
    "rarity_2": {"label": "★★", "star_num": 2, "base_rate": 88.5},
    "rarity_1": {"label": "★", "star_num": 1, "base_rate": 0.0}
}


def get_card_rarity_short_label(card: dict | None) -> str:
    """프로세카 카드의 축약 레어도 표기 반환 (정렬용 star_num=5가 ★5로 잘못 표시되지 않도록 보장)"""
    if not isinstance(card, dict):
        return "★4"
    r_type = str(card.get("rarity_type") or "")
    r_lbl = str(card.get("rarity_label") or "")
    if r_type == "rarity_birthday" or "생일" in r_lbl:
        return "🎀생일"
    if r_type in RARITY_INFO:
        star_cnt = 4 if r_type == "rarity_4" else RARITY_INFO[r_type]["star_num"]
        return f"★{star_cnt}"
    raw_star = card.get("star_num") if card.get("star_num") is not None else card.get("rarity")
    try:
        s_val = int(raw_star)
    except (TypeError, ValueError):
        s_val = 4
    if s_val == 4 and not r_type and r_lbl == "🎀생일":
        return "🎀생일"
    return f"★{max(1, min(4, s_val))}"


def get_card_rarity_label(card: dict | None) -> str:
    """프로세카 카드의 전체 레어도 표기(★★★★ / 🎀생일 / ★★★ / ★★ / ★) 반환"""
    if not isinstance(card, dict):
        return "★★★★"
    r_lbl = str(card.get("rarity_label") or "").strip()
    if r_lbl:
        return r_lbl
    r_type = str(card.get("rarity_type") or "")
    if r_type in RARITY_INFO:
        return RARITY_INFO[r_type]["label"]
    short_lbl = get_card_rarity_short_label(card)
    if short_lbl == "🎀생일":
        return "🎀생일"
    try:
        cnt = int(short_lbl.replace("★", ""))
    except ValueError:
        cnt = 3
    return "★" * max(1, min(4, cnt))


SUPPLY_TYPE_MAP = {
    "normal": "통상",
    "term_limited": "한정",
    "colorful_festival_limited": "페스한정",
    "bloom_festival_limited": "블룸페스한정",
    "unit_event_limited": "유닛한정",
    "collaboration_limited": "콜라보한정",
    "birthday": "생일한정"
}

EVENT_TYPE_MAP = {
    "marathon": "🏃 마라톤 이벤트",
    "cheerful_carnival": "🎊 치어풀 카니발",
    "world_bloom": "🌸 월드 링크 이벤트"
}

KR_CARDS_URLS = [
    "https://raw.githubusercontent.com/Sekai-World/sekai-master-db-kr-diff/main/cards.json",
    "https://cdn.jsdelivr.net/gh/Sekai-World/sekai-master-db-kr-diff@main/cards.json"
]
KR_SUPPLIES_URLS = [
    "https://raw.githubusercontent.com/Sekai-World/sekai-master-db-kr-diff/main/cardSupplies.json",
    "https://cdn.jsdelivr.net/gh/Sekai-World/sekai-master-db-kr-diff@main/cardSupplies.json"
]
KR_SYSTEM_LIVE2D_URLS = [
    "https://raw.githubusercontent.com/Sekai-World/sekai-master-db-kr-diff/main/systemLive2ds.json",
    "https://cdn.jsdelivr.net/gh/Sekai-World/sekai-master-db-kr-diff@main/systemLive2ds.json"
]
KR_CARD_COSTUMES_URLS = [
    "https://raw.githubusercontent.com/Sekai-World/sekai-master-db-kr-diff/main/cardCostume3ds.json",
    "https://cdn.jsdelivr.net/gh/Sekai-World/sekai-master-db-kr-diff@main/cardCostume3ds.json"
]
KR_COSTUME3DS_URLS = [
    "https://raw.githubusercontent.com/Sekai-World/sekai-master-db-kr-diff/main/costume3ds.json",
    "https://cdn.jsdelivr.net/gh/Sekai-World/sekai-master-db-kr-diff@main/costume3ds.json"
]
KR_COSTUME_GROUPS_URLS = [
    "https://raw.githubusercontent.com/Sekai-World/sekai-master-db-kr-diff/main/costume3dGroups.json",
    "https://cdn.jsdelivr.net/gh/Sekai-World/sekai-master-db-kr-diff@main/costume3dGroups.json"
]
KR_EVENT_CARDS_URLS = [
    "https://raw.githubusercontent.com/Sekai-World/sekai-master-db-kr-diff/main/eventCards.json",
    "https://cdn.jsdelivr.net/gh/Sekai-World/sekai-master-db-kr-diff@main/eventCards.json"
]

SERVER_DB_URLS = {
    "kr": {
        "label": "한국 서버 (KR)",
        "asset_region": "kr",
        "events": [
            "https://raw.githubusercontent.com/Sekai-World/sekai-master-db-kr-diff/main/events.json",
            "https://cdn.jsdelivr.net/gh/Sekai-World/sekai-master-db-kr-diff@main/events.json"
        ],
        "gachas": [
            "https://raw.githubusercontent.com/Sekai-World/sekai-master-db-kr-diff/main/gachas.json",
            "https://cdn.jsdelivr.net/gh/Sekai-World/sekai-master-db-kr-diff@main/gachas.json"
        ]
    },
    "jp": {
        "label": "일본 서버 (JP)",
        "asset_region": "jp",
        "events": [
            "https://raw.githubusercontent.com/Sekai-World/sekai-master-db-diff/main/events.json",
            "https://cdn.jsdelivr.net/gh/Sekai-World/sekai-master-db-diff@main/events.json"
        ],
        "gachas": [
            "https://raw.githubusercontent.com/Sekai-World/sekai-master-db-diff/main/gachas.json",
            "https://cdn.jsdelivr.net/gh/Sekai-World/sekai-master-db-diff@main/gachas.json"
        ]
    }
}


# proseka_kr_cache.json 기준 캐릭터별 실존 초기 카드 assetbundleName 접미사 (rarity_1=no001, rarity_2=no002 기본)
_FALLBACK_CHAR_ASSET_NOS: dict[int, dict[str, str]] = {
    1: {"rarity_3": "no003", "rarity_4": "no004", "rarity_birthday": "no018"},
    2: {"rarity_3": "no003", "rarity_4": "no005", "rarity_birthday": "no018"},
    3: {"rarity_3": "no003", "rarity_4": "no006", "rarity_birthday": "no013"},
    4: {"rarity_3": "no003", "rarity_4": "no005", "rarity_birthday": "no014"},
    5: {"rarity_3": "no003", "rarity_4": "no005", "rarity_birthday": "no014"},
    6: {"rarity_3": "no003", "rarity_4": "no005", "rarity_birthday": "no012"},
    7: {"rarity_3": "no003", "rarity_4": "no005", "rarity_birthday": "no016"},
    8: {"rarity_3": "no003", "rarity_4": "no006", "rarity_birthday": "no012"},
    9: {"rarity_3": "no003", "rarity_4": "no005", "rarity_birthday": "no016"},
    10: {"rarity_3": "no003", "rarity_4": "no005", "rarity_birthday": "no018"},
    11: {"rarity_3": "no003", "rarity_4": "no005", "rarity_birthday": "no011"},
    12: {"rarity_3": "no003", "rarity_4": "no007", "rarity_birthday": "no017"},
    13: {"rarity_3": "no003", "rarity_4": "no005", "rarity_birthday": "no017"},
    14: {"rarity_3": "no003", "rarity_4": "no007", "rarity_birthday": "no019"},
    15: {"rarity_3": "no003", "rarity_4": "no007", "rarity_birthday": "no016"},
    16: {"rarity_3": "no003", "rarity_4": "no005", "rarity_birthday": "no018"},
    17: {"rarity_3": "no003", "rarity_4": "no005", "rarity_birthday": "no016"},
    18: {"rarity_3": "no003", "rarity_4": "no005", "rarity_birthday": "no016"},
    19: {"rarity_3": "no003", "rarity_4": "no006", "rarity_birthday": "no016"},
    20: {"rarity_3": "no003", "rarity_4": "no006", "rarity_birthday": "no020"},
    21: {"rarity_3": "no007", "rarity_4": "no008", "rarity_birthday": "no027"},
    22: {"rarity_3": "no003", "rarity_4": "no004", "rarity_birthday": "no014"},
    23: {"rarity_3": "no003", "rarity_4": "no004", "rarity_birthday": "no014"},
    24: {"rarity_3": "no003", "rarity_4": "no005", "rarity_birthday": "no016"},
    25: {"rarity_3": "no003", "rarity_4": "no006", "rarity_birthday": "no014"},
    26: {"rarity_3": "no003", "rarity_4": "no006", "rarity_birthday": "no014"},
}


def _get_fallback_card_asset_name(char_id: int, rarity_type: str | None = None, star_num: int | None = None) -> str:
    r_type = rarity_type
    if not r_type:
        if star_num == 3:
            r_type = "rarity_3"
        elif star_num == 4:
            r_type = "rarity_4"
        elif star_num == 2:
            r_type = "rarity_2"
        else:
            r_type = "rarity_1"
    default_nos = {
        "rarity_1": "no001",
        "rarity_2": "no002",
        "rarity_3": "no003",
        "rarity_4": "no005",
        "rarity_birthday": "no001",
    }
    char_nos = _FALLBACK_CHAR_ASSET_NOS.get(char_id, {})
    asset_no = char_nos.get(r_type) or default_nos.get(r_type, "no001")
    return f"res{char_id:03d}_{asset_no}"


def build_fallback_proseka_cards():
    fallback = []
    idx = 1
    for char_id, cinfo in CHARACTER_MAP.items():
        for r_type, l_label, is_lim in [
            ("rarity_4", "통상", False),
            ("rarity_4", "한정", True),
            ("rarity_4", "페스한정", True),
            ("rarity_birthday", "생일한정", True),
            ("rarity_3", "통상", False),
            ("rarity_2", "통상", False),
            ("rarity_1", "통상", False)
        ]:
            fallback.append({
                "id": idx,
                "char_id": char_id,
                "char_name": cinfo["name"],
                "unit": cinfo["unit"],
                "support_unit": None,
                "effective_unit": cinfo["unit"],
                "rarity_type": r_type,
                "rarity_label": RARITY_INFO[r_type]["label"],
                "star_num": RARITY_INFO[r_type]["star_num"],
                "prefix": f"{cinfo['unit']} 스페셜",
                "attr": "❄️쿨",
                "limit_label": l_label,
                "is_limited": is_lim,
                "assetbundleName": _get_fallback_card_asset_name(char_id, r_type),
                "gachaPhrase": DEFAULT_CHARACTER_QUOTES.get(char_id, "")
            })
            idx += 1
    return fallback


def build_fallback_proseka_quotes():
    quotes = []
    for char_id, cinfo in CHARACTER_MAP.items():
        quotes.append({
            "char_id": char_id,
            "char_name": cinfo["name"],
            "unit": cinfo["unit"],
            "quote": DEFAULT_CHARACTER_QUOTES.get(char_id, "오늘도 세카이에서 멋진 하루 보내!"),
            "source": "세카이 인사 보이스",
            "card": None
        })
    return quotes


PROSEKA_KR_CARDS = build_fallback_proseka_cards()
PROSEKA_KR_CARDS_BY_ID: dict[str, dict] = {}
PROSEKA_KR_QUOTES = build_fallback_proseka_quotes()
PROSEKA_KR_COSTUMES: dict[str, dict] = {}


def _rebuild_proseka_card_index():
    """PROSEKA_KR_CARDS 리스트로부터 O(1) 카드 ID 조회 인덱스를 원자적으로 교체합니다."""
    global PROSEKA_KR_CARDS_BY_ID
    fresh: dict[str, dict] = {}
    for c in PROSEKA_KR_CARDS:
        if isinstance(c, dict) and c.get("id") is not None:
            fresh[str(c["id"])] = c
    PROSEKA_KR_CARDS_BY_ID = fresh


def get_proseka_card_by_id(card_id) -> dict | None:
    """카드 ID로 마스터 카드 객체를 O(1)로 조회합니다."""
    if card_id is None:
        return None
    key = str(card_id).strip()
    if not key:
        return None
    if not PROSEKA_KR_CARDS_BY_ID and PROSEKA_KR_CARDS:
        _rebuild_proseka_card_index()
    return PROSEKA_KR_CARDS_BY_ID.get(key)


_rebuild_proseka_card_index()


def fetch_json_with_fallback(urls):
    for url in urls:
        try:
            res = requests.get(url, timeout=8)
            if res.status_code == 200:
                return res.json()
        except Exception:
            continue
    return None


def hydrate_proseka_kr_cache_from_disk() -> bool:
    """디스크의 한섭 카드 캐시(proseka_kr_cache.json)가 존재하면 네트워크 없이 즉시 로드합니다."""
    if not os.path.exists(PROSEKA_CACHE_FILE):
        return False
    try:
        with open(PROSEKA_CACHE_FILE, "r", encoding="utf-8") as f:
            cached = json.load(f)
        if cached and isinstance(cached, list) and len(cached) > 50 and isinstance(cached[0], dict):
            valid_cached = [c for c in cached if isinstance(c, dict)]
            PROSEKA_KR_CARDS[:] = valid_cached
            _rebuild_proseka_card_index()
            quotes = []
            for c in valid_cached:
                gp = (c.get("gachaPhrase") or "").strip()
                if gp and gp != "-":
                    quotes.append({
                        "char_id": c.get("char_id"),
                        "char_name": c.get("char_name", ""),
                        "unit": c.get("effective_unit", c.get("unit", "")),
                        "quote": gp,
                        "source": f"[{c.get('limit_label', '통상')}] {c.get('rarity_label', '')} [{c.get('prefix', '')}]",
                        "card": c
                    })
            if quotes:
                PROSEKA_KR_QUOTES[:] = quotes
            return True
    except Exception:
        pass
    return False


def load_proseka_kr_db():
    """프로세카 한국 서버(KR) 마스터 DB에서 전체 카드 및 캐릭터 대사(gachaPhrase, systemLive2ds)를 로드"""
    # 1. 로컬 캐시 파일이 존재하면 먼저 로드하여 메모리 폭증(OOM Killer) 방지
    if hydrate_proseka_kr_cache_from_disk():
        try:
            mtime = os.path.getmtime(PROSEKA_CACHE_FILE)
            if time.time() - mtime < 86400:
                return
        except Exception:
            pass

    raw_cards = fetch_json_with_fallback(KR_CARDS_URLS)
    raw_supplies = fetch_json_with_fallback(KR_SUPPLIES_URLS)
    raw_live2ds = fetch_json_with_fallback(KR_SYSTEM_LIVE2D_URLS)

    supply_id_map = {}
    if isinstance(raw_supplies, list):
        for s in raw_supplies:
            if not isinstance(s, dict):
                continue
            sid = s.get("id")
            stype = s.get("cardSupplyType", "normal")
            supply_id_map[sid] = SUPPLY_TYPE_MAP.get(stype, "한정" if stype != "normal" else "통상")

    now_ms = int(time.time() * 1000)
    parsed_cards = []
    parsed_quotes = []

    if isinstance(raw_cards, list) and len(raw_cards) > 0:
        for c in raw_cards:
            if not isinstance(c, dict):
                continue
            cid = c.get("id")
            char_id = c.get("characterId")
            if char_id not in CHARACTER_MAP:
                continue

            release_at = c.get("releaseAt") or c.get("archivePublishedAt") or 0
            if release_at > now_ms:
                continue

            rarity_type = c.get("cardRarityType", "rarity_2")
            if rarity_type not in RARITY_INFO:
                continue

            char_info = CHARACTER_MAP[char_id]
            base_unit = char_info["unit"]
            support_unit_raw = c.get("supportUnit", "none")
            support_unit = UNIT_MAP.get(support_unit_raw) if support_unit_raw != "none" else None

            supply_id = c.get("cardSupplyId", 1)
            if rarity_type == "rarity_birthday":
                limit_label = "생일한정"
                is_limited = True
            elif supply_id in supply_id_map:
                limit_label = supply_id_map[supply_id]
                is_limited = (limit_label != "통상")
            else:
                is_limited = (supply_id != 1)
                limit_label = "한정" if is_limited else "통상"

            attr_label = ATTR_MAP.get(c.get("attr", ""), "✨기타")
            prefix = c.get("prefix", "기본")
            asset_name = c.get("assetbundleName", "")
            raw_phrase = (c.get("gachaPhrase") or "").strip()
            clean_phrase = _RE_WHITESPACE.sub(" ", raw_phrase) if raw_phrase and raw_phrase != "-" else ""

            card_obj = {
                "id": cid,
                "char_id": char_id,
                "char_name": char_info["name"],
                "unit": base_unit,
                "support_unit": support_unit,
                "effective_unit": support_unit if support_unit else base_unit,
                "rarity_type": rarity_type,
                "rarity_label": RARITY_INFO[rarity_type]["label"],
                "star_num": RARITY_INFO[rarity_type]["star_num"],
                "prefix": prefix,
                "attr": attr_label,
                "limit_label": limit_label,
                "is_limited": is_limited,
                "assetbundleName": asset_name,
                "gachaPhrase": clean_phrase
            }
            parsed_cards.append(card_obj)

            if clean_phrase:
                parsed_quotes.append({
                    "char_id": char_id,
                    "char_name": char_info["name"],
                    "unit": card_obj["effective_unit"],
                    "quote": clean_phrase,
                    "source": f"[{limit_label}] {card_obj['rarity_label']} [{prefix}]",
                    "card": card_obj
                })

        try:
            with open(PROSEKA_CACHE_FILE, "w", encoding="utf-8") as f:
                json.dump(parsed_cards, f, ensure_ascii=False)
        except Exception:
            pass

    if not parsed_cards and os.path.exists(PROSEKA_CACHE_FILE):
        try:
            with open(PROSEKA_CACHE_FILE, "r", encoding="utf-8") as f:
                cached = json.load(f)
                if cached and isinstance(cached, list) and isinstance(cached[0], dict) and "assetbundleName" in cached[0]:
                    parsed_cards = [c for c in cached if isinstance(c, dict)]
                    for c in parsed_cards:
                        gp = (c.get("gachaPhrase") or "").strip()
                        if gp and gp != "-":
                            parsed_quotes.append({
                                "char_id": c.get("char_id"),
                                "char_name": c.get("char_name", ""),
                                "unit": c.get("effective_unit", c.get("unit", "")),
                                "quote": gp,
                                "source": f"[{c.get('limit_label', '통상')}] {c.get('rarity_label', '')} [{c.get('prefix', '')}]",
                                "card": c
                            })
        except Exception:
            pass

    if isinstance(raw_live2ds, list):
        for l2d in raw_live2ds:
            if not isinstance(l2d, dict):
                continue
            char_id = l2d.get("characterId")
            serif = (l2d.get("serif") or "").strip()
            if char_id in CHARACTER_MAP and serif and serif != "-":
                clean_serif = _RE_WHITESPACE.sub(" ", serif)
                c_info = CHARACTER_MAP[char_id]
                parsed_quotes.append({
                    "char_id": char_id,
                    "char_name": c_info["name"],
                    "unit": c_info["unit"],
                    "quote": clean_serif,
                    "source": "세카이 홈 보이스 대사",
                    "card": None
                })

    if parsed_cards:
        PROSEKA_KR_CARDS[:] = parsed_cards
        _rebuild_proseka_card_index()
    if parsed_quotes:
        PROSEKA_KR_QUOTES[:] = parsed_quotes

    print(
        f"✅ 프로세카 한섭 DB 로드 완료: 카드 {len(PROSEKA_KR_CARDS)}장 | 대사 {len(PROSEKA_KR_QUOTES)}개",
        flush=True
    )
    load_proseka_costumes_db()


def load_proseka_costumes_db():
    """프로세카 한국 서버 3D 의상 마스터 데이터 로드 및 캐시"""
    global PROSEKA_KR_COSTUMES
    if os.path.exists(PROSEKA_COSTUMES_CACHE_FILE):
        try:
            with open(PROSEKA_COSTUMES_CACHE_FILE, "r", encoding="utf-8") as f:
                cached = json.load(f)
                if cached and isinstance(cached, dict) and len(cached) > 50:
                    PROSEKA_KR_COSTUMES = dict(cached)
                    print(f"✅ 프로세카 한섭 3D 의상 캐시 로드 완료: {len(PROSEKA_KR_COSTUMES)}개 의상", flush=True)
                    return
        except Exception:
            pass

    try:
        c_costumes = fetch_json_with_fallback(KR_CARD_COSTUMES_URLS)
        if not c_costumes or not isinstance(c_costumes, list):
            return

        target_c3d_ids = set(c.get("costume3dId") for c in c_costumes if isinstance(c, dict) and c.get("costume3dId"))

        raw_c3d = fetch_json_with_fallback(KR_COSTUME3DS_URLS)
        filtered_c3d = {c["id"]: c for c in raw_c3d if isinstance(c, dict) and c.get("id") in target_c3d_ids} if isinstance(raw_c3d, list) else {}

        target_grp_ids = set(c["costume3dGroupId"] for c in filtered_c3d.values() if isinstance(c, dict) and "costume3dGroupId" in c)
        raw_groups = fetch_json_with_fallback(KR_COSTUME_GROUPS_URLS)
        filtered_groups = {g["groupId"]: g for g in raw_groups if isinstance(g, dict) and g.get("groupId") in target_grp_ids} if isinstance(raw_groups, list) else {}

        card_map = {c["id"]: c for c in PROSEKA_KR_CARDS if isinstance(c, dict) and c.get("id") is not None}

        parsed_costumes = {}
        for cc in c_costumes:
            if not isinstance(cc, dict):
                continue
            card_id = cc.get("cardId")
            c_info = filtered_c3d.get(cc.get("costume3dId"))
            if not isinstance(c_info, dict):
                continue
            grp_id = c_info.get("costume3dGroupId")
            grp = filtered_groups.get(grp_id)
            if not isinstance(grp, dict):
                continue
            card = card_map.get(card_id)
            if not isinstance(card, dict):
                continue
            name = (grp.get("name") or "").strip()
            if not name or name == "-":
                continue

            char_id = card.get("char_id")
            gender = "male" if char_id in MALE_CHAR_IDS else "female"

            cid_key = str(card_id)
            if cid_key not in parsed_costumes:
                parsed_costumes[cid_key] = {
                    "costume_id": f"cos_{card_id}",
                    "group_id": grp_id,
                    "name": name,
                    "card_id": card_id,
                    "card_prefix": card.get("prefix", ""),
                    "char_name": card.get("char_name", ""),
                    "origin_char_id": char_id,
                    "gender": gender,
                    "assetbundleName": card.get("assetbundleName", ""),
                    "parts": []
                }
            part_name = c_info.get("partType", "body")
            if part_name not in parsed_costumes[cid_key]["parts"]:
                parsed_costumes[cid_key]["parts"].append(part_name)

        if parsed_costumes:
            PROSEKA_KR_COSTUMES = dict(parsed_costumes)
            try:
                with open(PROSEKA_COSTUMES_CACHE_FILE, "w", encoding="utf-8") as f:
                    json.dump(parsed_costumes, f, ensure_ascii=False, indent=2)
            except Exception:
                pass
            print(f"✅ 프로세카 한섭 3D 의상 DB 파싱 및 캐시 저장 완료: {len(PROSEKA_KR_COSTUMES)}개 의상", flush=True)
    except Exception as e:
        print(f"⚠️ 프로세카 의상 DB 로드 중 예외 발생: {e}", flush=True)


def get_default_costume(char_id: int) -> dict:
    """캐릭터별 기본 유닛 의상 반환"""
    c_info = CHARACTER_MAP.get(char_id, {"name": "캐릭터", "unit": "기타"})
    gender = "male" if char_id in MALE_CHAR_IDS else "female"
    return {
        "costume_id": f"default_{char_id}",
        "group_id": 0,
        "name": "기본 유닛 의상",
        "card_id": 0,
        "card_prefix": "기본",
        "char_name": c_info["name"],
        "origin_char_id": char_id,
        "gender": gender,
        "assetbundleName": "",
        "parts": ["body", "head"],
        "is_default": True,
        "obtained_how": "기본 지급 의상"
    }


def get_costume_by_id(costume_id: str) -> dict | None:
    """의상 ID(cos_4 또는 default_1 등)로 의상 정보 조회"""
    if not costume_id:
        return None
    costume_id_str = str(costume_id)
    if costume_id_str.startswith("default_"):
        try:
            cid = int(costume_id_str.split("_")[1])
            return get_default_costume(cid)
        except Exception:
            return None

    for cos in PROSEKA_KR_COSTUMES.values():
        if cos.get("costume_id") == costume_id_str:
            return dict(cos)
    if costume_id_str in PROSEKA_KR_COSTUMES:
        return dict(PROSEKA_KR_COSTUMES[costume_id_str])
    return None


def get_costume_for_card(card_id: int | str) -> dict | None:
    """특정 카드가 제공하는 3D 의상 정보 조회"""
    cos = PROSEKA_KR_COSTUMES.get(str(card_id))
    return dict(cos) if isinstance(cos, dict) else None


CHARACTER_BIRTHDAYS: dict[int, tuple[int, int]] = {
    1: (8, 11), 2: (5, 9), 3: (10, 27), 4: (1, 8),
    5: (4, 14), 6: (10, 5), 7: (3, 19), 8: (12, 6),
    9: (3, 2), 10: (7, 26), 11: (11, 12), 12: (5, 25),
    13: (5, 17), 14: (9, 9), 15: (7, 20), 16: (6, 24),
    17: (2, 10), 18: (1, 27), 19: (4, 30), 20: (8, 27),
    21: (8, 31), 22: (12, 27), 23: (12, 27), 24: (1, 30),
    25: (11, 5), 26: (2, 17),
}

BANNER_CONFIGS = {
    "normal": {
        "key": "normal",
        "name": "🌟 일반 / 현재 픽업 가챠",
        "short_name": "🌟 일반/픽업",
        "desc": "설정된 픽업 캐릭터/유닛 적용 (★4·생일 3.0%)",
        "top_rate": 3.0,
        "mid_rate": 8.5,
        "low_rate": 88.5,
        "color": (0, 204, 221),
    },
    "fes": {
        "key": "fes",
        "name": "🎊 컬러풀 페스티벌 (페스 ★4·생일 2배!)",
        "short_name": "🎊 페스티벌 (★4·생일 2배)",
        "desc": "★4·생일 출현율 2배 (6.0%) & 페스/블룸페스 한정 카드 확률 UP!",
        "top_rate": 6.0,
        "mid_rate": 8.5,
        "low_rate": 85.5,
        "color": (255, 105, 180),
    },
    "birthday": {
        "key": "birthday",
        "name": "🎂 생일 / 기념일 스페셜 가챠",
        "short_name": "🎂 생일 스페셜",
        "desc": "이번 달 생일 캐릭터 & 🎀생일 한정 카드 확률 대폭 UP! (★4·생일 3.5%)",
        "top_rate": 3.5,
        "mid_rate": 8.5,
        "low_rate": 88.0,
        "color": (255, 182, 193),
    },
}

SELECT_LIST_BANNER_META = {
    "key": "select_list",
    "name": "🎟️ 셀렉트 리스트 가챠 (선택 ★4 확정!)",
    "short_name": "🎟️ 셀렉트 리스트",
    "desc": "직접 고른 ★4 10장 중 최소 1장 100% 확정 출현! (봇주 지급 특수 티켓 1장 소모)",
    "top_rate": 3.0,
    "mid_rate": 8.5,
    "low_rate": 88.5,
    "color": (255, 205, 86),
}

GACHA_BONUS_HALF_PT = 50
GACHA_BONUS_MAX_PT = 100
GACHA_CEILING_BADGE_COST = 200
SELECT_LIST_REQUIRED_COUNT = 10
MAX_EQUIPPED_RANK_FLAGS = 3

UNIT_EMOJIS = {
    "Leo/need": "🎸",
    "MORE MORE JUMP!": "🍀",
    "Vivid BAD SQUAD": "🎧",
    "원더랜즈×쇼타임": "🎪",
    "25시, 나이트 코드에서.": "🌙",
    "버츄얼 싱어": "🎤",
}

UNIT_THEME_COLORS = {
    "Leo/need": (68, 85, 221),
    "MORE MORE JUMP!": (136, 221, 68),
    "Vivid BAD SQUAD": (238, 17, 102),
    "원더랜즈×쇼타임": (255, 153, 0),
    "25시, 나이트 코드에서.": (136, 68, 153),
    "버츄얼 싱어": (51, 204, 187),
}

# 프로세카 원작 감성 캐릭터 랭크(캐랭) 칭호 깃발 티어 정의
CHARACTER_RANK_FLAG_TIERS = [
    {"rank": 5, "key": "bronze", "grade": "브론즈 깃발", "emoji": "🚩", "suffix_mode": "fan", "color": (205, 127, 50), "accent": (255, 205, 155)},
    {"rank": 10, "key": "silver", "grade": "실버 깃발", "emoji": "🏳️", "suffix_mode": "together", "color": (192, 204, 224), "accent": (238, 244, 255)},
    {"rank": 20, "key": "gold", "grade": "골드 깃발", "emoji": "🎗️", "suffix_mode": "bestie", "color": (245, 194, 48), "accent": (255, 240, 170)},
    {"rank": 30, "key": "diamond", "grade": "다이아 깃발", "emoji": "💠", "suffix_mode": "bond", "color": (72, 208, 255), "accent": (200, 245, 255)},
    {"rank": 40, "key": "flower", "grade": "플라워 깃발", "emoji": "🏵️", "suffix_mode": "miracle", "color": (255, 118, 188), "accent": (255, 214, 236)},
    {"rank": 50, "key": "rainbow", "grade": "레인보우 깃발", "emoji": "🌈", "suffix_mode": "eternal", "color": (176, 124, 255), "accent": (255, 224, 255)},
    {"rank": 65, "key": "master", "grade": "마스터 깃발", "emoji": "👑", "suffix_mode": "sekai", "color": (255, 215, 92), "accent": (255, 248, 210)},
]


def get_banner_meta(banner_type: str | None) -> dict:
    """일반/페스/생일 및 특수 배너(셀렉트 리스트 등) 메타데이터를 안전하게 반환합니다."""
    if banner_type == "select_list":
        return SELECT_LIST_BANNER_META
    return BANNER_CONFIGS.get(banner_type or "normal", BANNER_CONFIGS["normal"])


ANOTHER_COLOR_VARIANTS = OrderedDict([
    ("orig", {"key": "orig", "name": "기본 오리지널 컬러", "emoji": "🎨"}),
    ("pastel", {"key": "pastel", "name": "🌸 어나더 컬러 1 (파스텔/화이트)", "emoji": "🌸"}),
    ("dark", {"key": "dark", "name": "🌙 어나더 컬러 2 (다크/미드나잇)", "emoji": "🌙"}),
    ("gold", {"key": "gold", "name": "👑 어나더 컬러 3 (골드/로열)", "emoji": "👑"}),
])

ANOTHER_COLOR_ORDER = ["orig", "pastel", "dark", "gold"]

PROSEKA_LIVE_SONGS = [
    {"id": "gunjou", "title": "군청 찬가 (群青讃歌)", "unit": "버츄얼 싱어", "attr": "❄️쿨", "level": 29, "bpm": 175},
    {"id": "stella", "title": "스텔라 (Stella)", "unit": "Leo/need", "attr": "❄️쿨", "level": 30, "bpm": 196},
    {"id": "more_jump", "title": "모어! 점프! 모어! (MORE! JUMP! MORE!)", "unit": "MORE MORE JUMP!", "attr": "🧡해피", "level": 31, "bpm": 192},
    {"id": "ready_steady", "title": "레디 스테디 (Ready Steady)", "unit": "Vivid BAD SQUAD", "attr": "🌿퓨어", "level": 29, "bpm": 132},
    {"id": "sekai_hajimatte", "title": "세카이는 아직 시작조차 하지 않았어", "unit": "원더랜즈×쇼타임", "attr": "🧡해피", "level": 30, "bpm": 190},
    {"id": "bug", "title": "버그 (Bug)", "unit": "25시, 나이트 코드에서.", "attr": "🌙미스테리어스", "level": 32, "bpm": 184},
    {"id": "idsmile", "title": "아이디스마일 (IDSMILE)", "unit": "25시, 나이트 코드에서.", "attr": "🌸큐트", "level": 29, "bpm": 152},
    {"id": "senbonzakura", "title": "천본앵 (千本桜)", "unit": "버츄얼 싱어", "attr": "🌸큐트", "level": 32, "bpm": 154},
    {"id": "tondemo", "title": "톤데모 원더즈 (Tondemo-Wonderz)", "unit": "원더랜즈×쇼타임", "attr": "🧡해피", "level": 32, "bpm": 185},
    {"id": "shoushitsu", "title": "하츠네 미쿠의 소실", "unit": "버츄얼 싱어", "attr": "🌙미스테리어스", "level": 35, "bpm": 240},
]


def is_costume_another_color_unlocked(guild_id: int, user_id: int, costume: dict | None, data: dict | None = None) -> tuple[bool, bool]:
    """
    해당 의상의 원본 카드 마스터 랭크가 2 이상인지 확인.
    반환: (어나더 컬러 해금 여부, 한정 헤어스타일 해금 여부)
    """
    if not costume or costume.get("is_default"):
        return False, False
    card_id = costume.get("card_id")
    if not card_id:
        return False, False
    d = data if data is not None else load_data()
    u_key = str(user_id)
    u_cards = safe_get_dict(d, "gacha_users", GLOBAL_GACHA_BUCKET, u_key, "cards")
    c_obj = u_cards.get(str(card_id))
    if not isinstance(c_obj, dict):
        c_obj = next((c for c in u_cards.values() if isinstance(c, dict) and str(c.get("id")) == str(card_id)), None)
    if not isinstance(c_obj, dict):
        return False, False
    mr = int(c_obj.get("master_rank", 0))
    ac_unlocked = mr >= 2
    is_lim = bool(c_obj.get("is_limited"))
    hair_unlocked = ac_unlocked and is_lim
    return ac_unlocked, hair_unlocked


def get_user_equipped_costume(guild_id: int, user_id: int, char_id: int) -> dict:
    """유저가 해당 캐릭터에게 현재 착용시킨 의상 반환 (미착용 시 기본 의상, 어나더 컬러 정보 포함)"""
    data = load_data()
    u_key = str(user_id)
    g_user = safe_get_dict(data, "gacha_users", GLOBAL_GACHA_BUCKET, u_key)
    g_equipped = as_dict(g_user.get("equipped_costumes"))
    costume_id = g_equipped.get(str(char_id))
    if not costume_id:
        p_equipped = safe_get_dict(data, "user_profiles", u_key, "equipped_costumes")
        costume_id = p_equipped.get(str(char_id))

    cos = None
    if costume_id:
        cos = get_costume_by_id(costume_id)
    if not cos:
        cos = get_default_costume(char_id)
    else:
        cos = dict(cos)

    ac_unlocked, hair_unlocked = is_costume_another_color_unlocked(guild_id, user_id, cos, data=data)
    g_variants = as_dict(g_user.get("equipped_costume_variants"))
    p_variants = safe_get_dict(data, "user_profiles", u_key, "equipped_costume_variants")
    var_key = g_variants.get(str(char_id)) or p_variants.get(str(char_id)) or "orig"
    if not ac_unlocked or var_key not in ANOTHER_COLOR_VARIANTS:
        var_key = "orig"
    var_info = ANOTHER_COLOR_VARIANTS[var_key]

    cos["color_variant"] = var_key
    cos["color_variant_label"] = var_info["name"]
    cos["color_variant_emoji"] = var_info["emoji"]
    cos["another_color_unlocked"] = ac_unlocked
    cos["hair_unlocked"] = hair_unlocked
    return cos


def cycle_user_costume_color(guild_id: int, user_id: int, char_id: int) -> tuple[bool, str, dict | None]:
    """착용 중인 의상의 어나더 컬러를 순환 변경합니다 (마스터 랭크 2 이상 해금 필요)."""
    with _DATA_LOCK:
        data = load_data()
        u_key = str(user_id)
        g_user = ensure_dict_path(data, "gacha_users", GLOBAL_GACHA_BUCKET, u_key)
        cos_id = as_dict(g_user.get("equipped_costumes")).get(str(char_id))
        if not cos_id:
            cos_id = safe_get_dict(data, "user_profiles", u_key, "equipped_costumes").get(str(char_id))
        cos = get_costume_by_id(cos_id) if cos_id else None
        if not cos or cos.get("is_default"):
            return False, "기본 유닛 의상은 어나더 컬러를 변경할 수 없습니다. 3D 의상을 먼저 착용해 주세요!", None

        ac_unlocked, _ = is_costume_another_color_unlocked(guild_id, user_id, cos, data=data)
        if not ac_unlocked:
            card_prefix = cos.get("card_prefix", "")
            char_name = cos.get("char_name", "")
            return False, f"🔒 어나더 컬러가 아직 잠겨 있습니다!\n원본 카드 `[{card_prefix}] {char_name}`를 `/설정` (`🏆 마스터 랭크`)에서 **✦MR.2 이상**으로 한계 돌파하면 어나더 컬러 3종이 해금됩니다!", None

        g_variants = ensure_dict_path(g_user, "equipped_costume_variants")
        cur_var = g_variants.get(str(char_id), "orig")
        idx = ANOTHER_COLOR_ORDER.index(cur_var) if cur_var in ANOTHER_COLOR_ORDER else 0
        next_var = ANOTHER_COLOR_ORDER[(idx + 1) % len(ANOTHER_COLOR_ORDER)]
        g_variants[str(char_id)] = next_var

        prof = ensure_user_profile(data, u_key)
        ensure_dict_path(prof, "equipped_costume_variants")[str(char_id)] = next_var
        save_data(data)

        v_info = ANOTHER_COLOR_VARIANTS[next_var]
        target_name = CHARACTER_MAP.get(char_id, {}).get("name", "캐릭터")
        return True, f"🎨 **{target_name}**의 **[{cos['name']}]** 색상을 **`{v_info['name']}`** 버전으로 변경했습니다!", v_info


def _safe_card_int(val, default: int = 0) -> int:
    if val is None or val == "":
        return default
    try:
        return int(val)
    except (TypeError, ValueError):
        return default


def get_master_rank_crystal_cost(star_num: int, current_rank: int) -> int:
    """다음 마스터 랭크(current_rank -> current_rank + 1) 돌파에 필요한 크리스탈 비용"""
    s_num = _safe_card_int(star_num, 3)
    c_rank = _safe_card_int(current_rank, 0)
    step = max(1, min(5, c_rank + 1))
    if s_num >= 4:
        return step * 300
    elif s_num == 3:
        return step * 100
    else:
        return step * 30


def upgrade_card_master_rank(guild_id: int, user_id: int, card_id_str: str, use_duplicate: bool = True) -> tuple[bool, str, dict]:
    """
    보유 카드의 마스터 랭크(0 -> 5)를 상승시킵니다.
    - use_duplicate=True: 중복 보유 카드 1장 소모 (0💎)
    - use_duplicate=False: 크리스탈 소모
    """
    with _DATA_LOCK:
        data = load_data()
        u_key = str(user_id)
        prof = ensure_user_profile(data, u_key)
        u_cards = safe_get_dict(data, "gacha_users", GLOBAL_GACHA_BUCKET, u_key, "cards")
        cid_str = str(card_id_str).strip()
        card = u_cards.get(cid_str) if isinstance(u_cards.get(cid_str), dict) else None
        if not card:
            for k, c_item in u_cards.items():
                if isinstance(c_item, dict) and (str(c_item.get("id")) == cid_str or str(k) == cid_str):
                    card = c_item
                    break
        if not card:
            return False, "보유하지 않은 카드입니다.", {}
        if card.get("id") is None and cid_str.isdigit():
            card["id"] = int(cid_str)

        cur_mr = max(0, _safe_card_int(card.get("master_rank"), 0))
        if cur_mr >= 5:
            return False, f"**[{card.get('prefix') or '카드'}] {card.get('char_name') or '캐릭터'}** 카드는 이미 최고 **마스터 랭크 5**(✦5/5)에 도달했습니다!", {}

        star_num = _safe_card_int(card.get("star_num") if card.get("star_num") is not None else card.get("rarity"), 3)
        old_power = get_card_power(card)
        cost_crystals = 0
        consumed_dup = 0

        if use_duplicate:
            cnt = _safe_card_int(card.get("count"), 1)
            if cnt < 2:
                return False, "중복 보유 카드가 부족합니다! (최소 2장 보유 시 중복 1장 소모 가능 — 크리스탈 돌파를 이용해 보세요)", {}
            g_user_obj = ensure_dict_path(data, "gacha_users", GLOBAL_GACHA_BUCKET, u_key)
            g_user_obj["total_pulls"] = get_proseka_user_total_pulls(g_user_obj)
            g_user_obj["mr_consumed_duplicates"] = _safe_card_int(g_user_obj.get("mr_consumed_duplicates"), 0) + 1
            card["count"] = cnt - 1
            consumed_dup = 1
        else:
            cost_crystals = get_master_rank_crystal_cost(star_num, cur_mr)
            cur_crystals = _safe_card_int(prof.get("crystals"), 0)
            if cur_crystals < cost_crystals:
                return False, f"크리스탈이 부족합니다! (필요: `{cost_crystals:,}💎` / 보유: `{cur_crystals:,}💎`)", {}
            prof["crystals"] = cur_crystals - cost_crystals

        new_mr = cur_mr + 1
        card["master_rank"] = new_mr
        new_power = get_card_power(card)
        save_data(data)

        cos = get_costume_for_card(card.get("id") if card.get("id") is not None else cid_str)
        unlocked_ac_now = (cur_mr < 2 and new_mr >= 2 and cos is not None)
        unlocked_hair_now = (unlocked_ac_now and bool(card.get("is_limited")))

        return True, f"🏆 **[{card.get('prefix')}] {card.get('char_name')}** 마스터 랭크 돌파 성공! (**✦{cur_mr} ➔ ✦{new_mr}**)", {
            "card": copy.deepcopy(card),
            "old_mr": cur_mr,
            "new_mr": new_mr,
            "old_power": old_power,
            "new_power": new_power,
            "diff_power": new_power - old_power,
            "cost_crystals": cost_crystals,
            "consumed_dup": consumed_dup,
            "current_crystals": prof.get("crystals", 0),
            "unlocked_ac_now": unlocked_ac_now,
            "unlocked_hair_now": unlocked_hair_now,
            "costume": cos,
        }


def execute_sekai_live(guild_id: int, user_id: int, song_id: str | None = None, user_name: str = "") -> tuple[bool, str, dict]:
    """
    내 5인 유닛 덱(미편성 시 보유 상위 5장 자동 편성)으로 세카이 라이브를 실행하고
    스코어/랭크/보상/7회 스탬프 랠리를 처리합니다. (보상은 1일 최대 3회, 연습 라이브는 무제한)
    """
    with _DATA_LOCK:
        data = load_data()
        u_key = str(user_id)
        prof = ensure_user_profile(data, u_key, user_name)
        g_user = ensure_dict_path(data, "gacha_users", GLOBAL_GACHA_BUCKET, u_key)
        u_cards = {k: v for k, v in as_dict(g_user.get("cards")).items() if isinstance(v, dict)}

        if not u_cards:
            return False, "보유한 프로세카 카드가 없습니다! 먼저 `/설정` (`🎮 미니게임` ➔ `🌈 프로세카 10회 뽑기`)에서 캐릭터를 뽑아주세요.", {}

        # 1. 곡 선택
        song = next((s for s in PROSEKA_LIVE_SONGS if s["id"] == song_id), None) if song_id else None
        if not song:
            song = random.choice(PROSEKA_LIVE_SONGS)

        # 2. 5인 덱 구성 (현재 서버 저장 덱 우선 -> 전역 덱 폴백 -> 없으면 상위 5장 자동 편성)
        guild_raw_deck = g_user.get("deck") if isinstance(g_user.get("deck"), list) else []
        prof_raw_deck = prof.get("deck") if isinstance(prof.get("deck"), list) else []
        deck_cards = [
            u_cards[str(cid)]
            for cid in guild_raw_deck
            if cid is not None and str(cid) in u_cards and isinstance(u_cards[str(cid)], dict)
        ]
        if not deck_cards:
            deck_cards = [
                u_cards[str(cid)]
                for cid in prof_raw_deck
                if cid is not None and str(cid) in u_cards and isinstance(u_cards[str(cid)], dict)
            ]
        used_auto_deck = False
        if not deck_cards:
            used_auto_deck = True
            sorted_cards = sorted(
                [c for c in u_cards.values() if isinstance(c, dict)],
                key=lambda c: (-get_card_power(c), -c.get("star_num", 1)),
            )
            deck_cards = sorted_cards[:5]

        # 3. 종합력 & 시너지 계산
        base_power = sum(get_card_power(c) for c in deck_cards)
        attr_matches = sum(1 for c in deck_cards if c.get("attr") == song["attr"])
        unit_matches = sum(1 for c in deck_cards if c.get("unit") == song["unit"] or c.get("support_unit") == song["unit"])

        # 의상 & 어나더 컬러 & 파트너 보너스
        costume_bonus_pct = 0
        equipped_members = []
        seen_char_ids = set()
        for c in deck_cards:
            cid = c.get("char_id")
            if cid and cid not in seen_char_ids:
                seen_char_ids.add(cid)
                eq_cos = get_user_equipped_costume(guild_id, user_id, cid)
                if not eq_cos.get("is_default"):
                    costume_bonus_pct += 10 if eq_cos.get("color_variant", "orig") != "orig" else 5
                    equipped_members.append(f"{c.get('char_name')}({eq_cos.get('name')})")

        has_partner = bool(prof.get("partner_id"))
        partner_bonus_pct = 5 if has_partner else 0
        attr_bonus_pct = attr_matches * 12
        unit_bonus_pct = unit_matches * 8
        total_bonus_pct = attr_bonus_pct + unit_bonus_pct + costume_bonus_pct + partner_bonus_pct

        # 리듬 판정 시뮬레이션
        avg_mr = sum(int(c.get("master_rank", 0)) for c in deck_cards) / max(1, len(deck_cards))
        skill_roll = random.uniform(0.95, 1.15) + (avg_mr * 0.02)
        fc_chance = min(0.85, 0.35 + (len(deck_cards) * 0.05) + (avg_mr * 0.05) + (0.10 if not used_auto_deck else 0.0))
        is_full_combo = (random.random() < fc_chance)
        is_all_perfect = is_full_combo and (random.random() < (0.20 + avg_mr * 0.04))

        combo_mult = 1.15 if is_all_perfect else (1.08 if is_full_combo else 1.0)
        effective_power = int(base_power * (1.0 + total_bonus_pct / 100.0))
        score = int(effective_power * 3.0 * skill_roll * combo_mult)

        # 랭크 판정
        if is_all_perfect and score >= 900000:
            rank = "SS"
            rank_label = "🌈 SS (ALL PERFECT!)"
            base_reward = 150
        elif score >= 800000:
            rank = "S"
            rank_label = "🏆 S 랭크"
            base_reward = 120
        elif score >= 400000:
            rank = "A"
            rank_label = "🥇 A 랭크"
            base_reward = 90
        elif score >= 180000:
            rank = "B"
            rank_label = "🥈 B 랭크"
            base_reward = 60
        else:
            rank = "C"
            rank_label = "🥉 C 랭크"
            base_reward = 40

        # 일일 보상 (1일 3회) & 7회 스탬프 랠리
        today_str = get_today_str()
        if not isinstance(prof.get("sekai_live"), dict):
            prof["sekai_live"] = {
                "last_date": today_str,
                "daily_count": 0,
                "stamps": 0,
                "total_lives": 0,
                "best_score": 0,
                "rally_clears": 0,
            }
        live_stats = prof["sekai_live"]
        if live_stats.get("last_date") != today_str:
            live_stats["last_date"] = today_str
            live_stats["daily_count"] = 0

        daily_used = int(live_stats.get("daily_count", 0))
        is_practice = (daily_used >= 3)
        gained_crystals = 0
        rally_bonus = 0

        if not is_practice:
            live_stats["daily_count"] = daily_used + 1
            live_stats["stamps"] = int(live_stats.get("stamps", 0)) + 1
            gained_crystals = base_reward
            if live_stats["stamps"] >= 7:
                live_stats["stamps"] = 0
                live_stats["rally_clears"] = int(live_stats.get("rally_clears", 0)) + 1
                rally_bonus = 300
                gained_crystals += rally_bonus
            prof["crystals"] = int(prof.get("crystals", 0)) + gained_crystals

        live_stats["total_lives"] = int(live_stats.get("total_lives", 0)) + 1
        prev_best = int(live_stats.get("best_score", 0))
        is_new_best = (score > prev_best)
        if is_new_best:
            live_stats["best_score"] = score

        # 캐릭터 랭크(캐랭) 산출용 캐릭터별 라이브 출전 횟수 누적
        char_live_plays = ensure_dict_path(g_user, "char_live_plays")
        played_cids = set()
        for dc in deck_cards:
            dc_cid = dc.get("char_id")
            if dc_cid and dc_cid not in played_cids:
                played_cids.add(dc_cid)
                cid_k = str(dc_cid)
                char_live_plays[cid_k] = _safe_card_int(char_live_plays.get(cid_k), 0) + 1

        # 전체 플레이어 랭크 (캐랭·마랭과 별개) — 라이브 1회마다 EXP 누적
        prev_pr_exp = max(0, _safe_card_int(g_user.get("player_rank_exp"), 0))
        prev_pr = get_player_rank_info(prev_pr_exp)["rank"]
        gained_pr_exp = 20 + base_reward // 2 + (20 if is_full_combo else 0) + (30 if is_all_perfect else 0)
        if is_practice:
            gained_pr_exp = max(1, gained_pr_exp // 5)
        g_user["player_rank_exp"] = prev_pr_exp + gained_pr_exp
        pr_info = get_player_rank_info(g_user["player_rank_exp"])

        save_data(data)

        return True, "라이브 클리어!", {
            "song": song,
            "deck_cards": deck_cards,
            "used_auto_deck": used_auto_deck,
            "base_power": base_power,
            "effective_power": effective_power,
            "attr_matches": attr_matches,
            "unit_matches": unit_matches,
            "attr_bonus_pct": attr_bonus_pct,
            "unit_bonus_pct": unit_bonus_pct,
            "costume_bonus_pct": costume_bonus_pct,
            "partner_bonus_pct": partner_bonus_pct,
            "total_bonus_pct": total_bonus_pct,
            "equipped_members": equipped_members,
            "is_full_combo": is_full_combo,
            "is_all_perfect": is_all_perfect,
            "score": score,
            "rank": rank,
            "rank_label": rank_label,
            "is_new_best": is_new_best,
            "best_score": live_stats["best_score"],
            "is_practice": is_practice,
            "daily_count": live_stats["daily_count"],
            "stamps": live_stats["stamps"],
            "rally_clears": live_stats.get("rally_clears", 0),
            "gained_crystals": gained_crystals,
            "rally_bonus": rally_bonus,
            "current_crystals": prof.get("crystals", 0),
            "total_lives": live_stats["total_lives"],
            "player_rank": pr_info["rank"],
            "player_rank_prev": prev_pr,
            "player_rank_up": pr_info["rank"] > prev_pr,
            "player_rank_gained_exp": gained_pr_exp,
            "player_rank_cur_exp": pr_info["cur_exp"],
            "player_rank_need_exp": pr_info["need_exp"],
        }


PLAYER_RANK_MAX = 500


def get_player_rank_info(total_exp: int) -> dict:
    """전체 플레이어 랭크 산출: 랭크 r → r+1 필요 EXP = 100 + 50×(r-1) (최대 PLAYER_RANK_MAX)."""
    exp = max(0, _safe_card_int(total_exp, 0))
    rank = 1
    while rank < PLAYER_RANK_MAX:
        need = 100 + 50 * (rank - 1)
        if exp < need:
            return {"rank": rank, "cur_exp": exp, "need_exp": need, "total_exp": _safe_card_int(total_exp, 0)}
        exp -= need
        rank += 1
    return {"rank": PLAYER_RANK_MAX, "cur_exp": 0, "need_exp": 0, "total_exp": _safe_card_int(total_exp, 0)}





def get_user_unlocked_costumes_for_char(guild_id: int, user_id: int, char_id: int) -> list[dict]:
    """
    해당 캐릭터가 현재 착용 가능한 모든 의상 목록:
    1. 기본 의상
    2. 유저가 가챠에서 뽑아 보유한 카드의 원래 캐릭터 의상
    3. 다른 캐릭터의 의상을 크리스탈로 구매/제작한 의상
    """
    data = load_data()
    u_key = str(user_id)

    unlocked = [get_default_costume(char_id)]
    seen_ids = {unlocked[0]["costume_id"]}

    # 1. 원본 캐릭터 카드 보유로 인한 자동 해금
    u_cards = safe_get_dict(data, "gacha_users", GLOBAL_GACHA_BUCKET, u_key, "cards")
    for cid_str, _card_obj in u_cards.items():
        if str(cid_str) in PROSEKA_KR_COSTUMES:
            cos = PROSEKA_KR_COSTUMES[str(cid_str)]
            if cos.get("origin_char_id") == char_id and cos["costume_id"] not in seen_ids:
                seen_ids.add(cos["costume_id"])
                c_copy = dict(cos)
                c_copy["obtained_how"] = f"★4 [{cos.get('card_prefix')}] 뽑기 획득"
                unlocked.append(c_copy)

    # 2. 크리스탈로 제작/구매한 의상
    char_key = str(char_id)
    g_purchased_map = safe_get_dict(data, "gacha_users", GLOBAL_GACHA_BUCKET, u_key, "purchased_costumes")
    p_purchased_map = safe_get_dict(data, "user_profiles", u_key, "purchased_costumes")
    purchased_raw = g_purchased_map.get(char_key) or p_purchased_map.get(char_key) or []
    purchased = purchased_raw if isinstance(purchased_raw, list) else []
    for cos_id in purchased:
        if cos_id not in seen_ids:
            cos = get_costume_by_id(cos_id)
            if cos:
                seen_ids.add(cos_id)
                c_copy = dict(cos)
                c_copy["obtained_how"] = f"의상실 제작 ({COSTUME_PURCHASE_PRICE} 💎)"
                unlocked.append(c_copy)

    return unlocked


def get_purchasable_costumes_for_char(guild_id: int, user_id: int, char_id: int) -> list[dict]:
    """
    해당 캐릭터용으로 새로 제작(구매) 가능한 의상 목록:
    1. 유저가 가챠에서 뽑아 보유 중인 카드의 의상 ('의상은 뽑은 것만 다른 캐릭터에게 살 수 있음')
    2. 해당 캐릭터와 성별/체형 일치 ('한섭 의상 착용 규칙과 동일')
    3. 원래 캐릭터가 아니어야 함 (원래 캐릭터는 이미 무료 보유)
    4. 이미 제작/구매한 의상이 아니어야 함
    """
    data = load_data()
    u_key = str(user_id)

    target_gender = "male" if char_id in MALE_CHAR_IDS else "female"
    u_cards = safe_get_dict(data, "gacha_users", GLOBAL_GACHA_BUCKET, u_key, "cards")

    char_key = str(char_id)
    g_pur_list = safe_get_dict(data, "gacha_users", GLOBAL_GACHA_BUCKET, u_key, "purchased_costumes").get(char_key)
    p_pur_list = safe_get_dict(data, "user_profiles", u_key, "purchased_costumes").get(char_key)
    purchased = set(g_pur_list if isinstance(g_pur_list, list) else [])
    purchased.update(p_pur_list if isinstance(p_pur_list, list) else [])

    purchasable = []
    seen_ids = set()
    for cid_str, _card_obj in u_cards.items():
        if str(cid_str) in PROSEKA_KR_COSTUMES:
            cos = PROSEKA_KR_COSTUMES[str(cid_str)]
            cos_id = cos["costume_id"]
            if cos_id in seen_ids or cos_id in purchased:
                continue
            if cos.get("origin_char_id") == char_id:
                continue
            if cos.get("gender") == target_gender:
                seen_ids.add(cos_id)
                c_copy = dict(cos)
                c_copy["price"] = COSTUME_PURCHASE_PRICE
                purchasable.append(c_copy)

    return purchasable


def equip_user_costume(guild_id: int, user_id: int, char_id: int, costume_id: str) -> tuple[bool, str, dict | None]:
    """보유 중인 의상을 특정 캐릭터에게 착용시킵니다."""
    with _DATA_LOCK:
        data = load_data()
        u_key = str(user_id)

        if char_id not in CHARACTER_MAP:
            return False, "유효하지 않은 캐릭터 번호입니다.", None

        target_char = CHARACTER_MAP[char_id]
        costume = get_costume_by_id(costume_id)
        if not costume:
            if costume_id == f"default_{char_id}" or costume_id == "default":
                costume = get_default_costume(char_id)
            else:
                return False, "의상 정보를 찾을 수 없습니다.", None

        unlocked = get_user_unlocked_costumes_for_char(guild_id, user_id, char_id)
        if not any(c["costume_id"] == costume["costume_id"] for c in unlocked):
            return False, f"**{target_char['name']}** 캐릭터가 아직 보유하지 않은 의상입니다.", None

        equipped = ensure_dict_path(data, "gacha_users", GLOBAL_GACHA_BUCKET, u_key, "equipped_costumes")
        equipped[str(char_id)] = costume["costume_id"]

        prof = ensure_user_profile(data, u_key)
        ensure_dict_path(prof, "equipped_costumes")[str(char_id)] = costume["costume_id"]

        save_data(data)
        return True, f"✨ **{target_char['name']}**의 의상을 **`{costume['name']}`** 의상으로 변경했습니다!", costume


def purchase_and_equip_costume(guild_id: int, user_id: int, char_id: int, costume_id: str) -> tuple[bool, str, dict | None, int]:
    """다른 캐릭터용 의상을 300 크리스탈로 제작/구매하여 즉시 착용"""
    with _DATA_LOCK:
        data = load_data()
        u_key = str(user_id)

        prof = ensure_user_profile(data, u_key)
        crystals = prof.get("crystals", 0)
        if crystals < COSTUME_PURCHASE_PRICE:
            return False, f"크리스탈이 부족합니다! (필요: `{COSTUME_PURCHASE_PRICE} 💎` / 보유: `{crystals:,} 💎`)\n`/출석체크` 또는 `/설정`의 `💎 중복 카드 변환`으로 크리스탈을 획득해 보세요!", None, crystals

        if char_id not in CHARACTER_MAP:
            return False, "유효하지 않은 캐릭터 번호입니다.", None, crystals

        target_char = CHARACTER_MAP[char_id]
        target_gender = "male" if char_id in MALE_CHAR_IDS else "female"

        costume = get_costume_by_id(costume_id)
        if not costume:
            return False, "의상 정보를 찾을 수 없습니다.", None, crystals

        if costume.get("gender") != target_gender:
            c_type = "남성용" if costume.get("gender") == "male" else "여성용"
            t_type = "남성" if target_gender == "male" else "여성"
            return False, f"이 의상은 **{c_type} 의상**이므로 {t_type} 캐릭터인 **{target_char['name']}**에게 착용할 수 없습니다.", None, crystals

        g_user = ensure_dict_path(data, "gacha_users", GLOBAL_GACHA_BUCKET, u_key)
        u_cards = ensure_dict_path(g_user, "cards")
        cid_str = str(costume.get("card_id", 0))
        if cid_str not in u_cards or not isinstance(u_cards[cid_str], dict) or u_cards[cid_str].get("count", 0) < 1:
            return False, f"이 의상을 해금하려면 먼저 가챠에서 원본 카드 `[{costume.get('card_prefix')}] {costume.get('char_name')}`를 뽑아야 합니다!", None, crystals

        char_key = str(char_id)
        u_purchased = ensure_dict_path(g_user, "purchased_costumes")
        char_purchased = u_purchased.get(char_key)
        if not isinstance(char_purchased, list):
            char_purchased = []
            u_purchased[char_key] = char_purchased
        if costume_id in char_purchased or costume.get("origin_char_id") == char_id:
            return False, f"**{target_char['name']}** 캐릭터는 이미 이 의상을 보유하고 있습니다!", None, crystals

        # 크리스탈 차감
        prof["crystals"] = crystals - COSTUME_PURCHASE_PRICE
        rem_crystals = prof["crystals"]

        char_purchased.append(costume_id)
        equipped = ensure_dict_path(g_user, "equipped_costumes")
        equipped[char_key] = costume_id

        # 프로필에도 동기화
        prof_purchased = ensure_dict_path(prof, "purchased_costumes")
        if not isinstance(prof_purchased.get(char_key), list):
            prof_purchased[char_key] = []
        if costume_id not in prof_purchased[char_key]:
            prof_purchased[char_key].append(costume_id)
        ensure_dict_path(prof, "equipped_costumes")[char_key] = costume_id

        save_data(data)
        return True, f"👗 **{target_char['name']}**에게 **[{costume['name']}]** 의상을 제작하여 입혀주었습니다!", costume, rem_crystals


# 모듈 로드 시 로컬 캐시된 카드/의상 DB 즉시 초기화 (네트워크 호출 없음)
hydrate_proseka_kr_cache_from_disk()
load_proseka_costumes_db()


def format_proseka_card_source(card: dict) -> str:
    """프로세카 카드 객체로부터 일관된 출처 라벨([한정/통상] ★ [제목])을 생성합니다."""
    if not isinstance(card, dict):
        return "세카이 인사 보이스"
    limit_lbl = str(card.get("limit_label") or "통상").strip()
    rarity_lbl = str(card.get("rarity_label") or "").strip()
    prefix = str(card.get("prefix") or "기본").strip()
    parts = [f"[{limit_lbl}]"]
    if rarity_lbl:
        parts.append(rarity_lbl)
    parts.append(f"[{prefix}]")
    return " ".join(parts)


def build_proseka_quote_from_card(card: dict, *, quote_pool: Optional[list] = None) -> dict:
    """특정 카드 객체에 정확히 일치하는 대사·출처·카드 메타를 생성합니다.
    카드에 고유 가챠 대사(gachaPhrase)가 있으면 해당 대사+카드 출처를 사용하고,
    없으면 동일 캐릭터의 일반 세카이 보이스 대사(quote_matches_card=False)를 매칭해
    다른 카드의 대사나 출처가 섞이는 불일치를 원천 차단합니다."""
    char_id = card.get("char_id")
    cinfo = CHARACTER_MAP.get(char_id, {})
    char_name = str(card.get("char_name") or cinfo.get("name") or "세카이 멤버")
    unit = str(card.get("effective_unit") or card.get("unit") or cinfo.get("unit") or "")

    raw_phrase = (card.get("gachaPhrase") or "").strip()
    clean_phrase = _RE_WHITESPACE.sub(" ", raw_phrase) if raw_phrase and raw_phrase != "-" else ""
    if clean_phrase:
        return {
            "char_id": char_id,
            "char_name": char_name,
            "unit": unit,
            "quote": clean_phrase,
            "source": format_proseka_card_source(card),
            "card": card,
            "quote_matches_card": True,
        }

    pool = quote_pool if quote_pool is not None else (PROSEKA_KR_QUOTES if PROSEKA_KR_QUOTES else build_fallback_proseka_quotes())
    general_pool = [
        q for q in pool
        if isinstance(q, dict)
        and q.get("card") is None
        and (
            (char_id is not None and q.get("char_id") == char_id)
            or (char_name and q.get("char_name") == char_name)
        )
    ]
    if general_pool:
        g_q = random.choice(general_pool)
        return {
            "char_id": char_id if char_id is not None else g_q.get("char_id"),
            "char_name": char_name,
            "unit": unit or str(g_q.get("unit") or ""),
            "quote": str(g_q.get("quote") or DEFAULT_CHARACTER_QUOTES.get(char_id, "오늘도 세카이에서 멋진 하루 보내!")),
            "source": str(g_q.get("source") or "세카이 홈 보이스 대사"),
            "card": card,
            "quote_matches_card": False,
        }

    return {
        "char_id": char_id,
        "char_name": char_name,
        "unit": unit,
        "quote": DEFAULT_CHARACTER_QUOTES.get(char_id, "오늘도 세카이에서 멋진 하루 보내!"),
        "source": "세카이 인사 보이스",
        "card": card,
        "quote_matches_card": False,
    }


def get_random_proseka_quote(preferred_oshi: str = None, preferred_card: dict = None) -> dict:
    """한섭 DB에서 대사를 추출하여 반환 (오시 설정 시 50% 확률로 오시 대사 우선 매칭, 착용 의상 카드 지정 시 해당 카드의 대사·출처·일러를 함께 일치시켜 반환)"""
    pool = PROSEKA_KR_QUOTES if PROSEKA_KR_QUOTES else build_fallback_proseka_quotes()
    chosen = None

    if preferred_oshi and random.random() < 0.50:
        oshi_pool = [q for q in pool if q.get("char_name") == preferred_oshi]
        if oshi_pool:
            chosen = random.choice(oshi_pool)

    if not chosen:
        chosen = random.choice(pool)

    result = dict(chosen)
    if (
        isinstance(preferred_card, dict)
        and preferred_oshi
        and result.get("char_name") == preferred_oshi
        and (
            preferred_card.get("char_name") == preferred_oshi
            or CHARACTER_MAP.get(preferred_card.get("char_id"), {}).get("name") == preferred_oshi
        )
    ):
        # 착용 의상 카드(preferred_card)를 사용할 때 다른 카드의 대사/출처와 어긋나지 않도록
        # 반드시 해당 카드 자체의 대사·출처(없으면 동일 캐릭터 일반 보이스)로 일괄 동기화합니다.
        return build_proseka_quote_from_card(preferred_card, quote_pool=pool)

    if isinstance(result.get("card"), dict):
        result["source"] = format_proseka_card_source(result["card"])
        result["quote_matches_card"] = True
    else:
        result["quote_matches_card"] = False
        if PROSEKA_KR_CARDS:
            char_id = result.get("char_id")
            char_cards = [
                c for c in PROSEKA_KR_CARDS
                if c.get("char_id") == char_id and c.get("star_num", 1) >= 3
            ]
            if not char_cards:
                char_cards = [c for c in PROSEKA_KR_CARDS if c.get("char_id") == char_id]
            if char_cards:
                result["card"] = random.choice(char_cards)

    return result


_THUMB_FETCH_POOL = ThreadPoolExecutor(max_workers=10, thread_name_prefix="pjsk-thumb")


def _get_http_session():
    """스레드 로컬 HTTP 세션을 반환해 CDN TLS 연결을 안전하게 재사용합니다."""
    if not hasattr(requests, "Session"):
        return requests
    sess = getattr(_THREAD_LOCAL_HTTP, "session", None)
    if sess is None:
        sess = requests.Session()
        try:
            from requests.adapters import HTTPAdapter
            adapter = HTTPAdapter(pool_connections=16, pool_maxsize=16)
            sess.mount("https://", adapter)
            sess.mount("http://", adapter)
        except Exception:
            pass
        _THREAD_LOCAL_HTTP.session = sess
    return sess


def can_card_awaken(card: dict) -> bool:
    if not card:
        return False
    r_type = card.get("rarity_type")
    if r_type:
        return r_type in ("rarity_3", "rarity_4")
    r_label = str(card.get("rarity_label") or "")
    l_label = str(card.get("limit_label") or "")
    if "생일" in r_label or "생일" in l_label:
        return False
    cid = card.get("id") or card.get("card_id")
    if cid is not None:
        c_obj = get_proseka_card_by_id(cid)
        if c_obj and c_obj.get("rarity_type"):
            return c_obj.get("rarity_type") in ("rarity_3", "rarity_4")
    try:
        s_num = int(card.get("star_num") or 0)
    except (TypeError, ValueError):
        s_num = 0
    if s_num in (3, 4):
        return True
    return r_label in ("★★★", "★★★★", "★3", "★4")


def _resolve_card_asset_name(card: dict) -> str | None:
    asset_name = str(card.get("assetbundleName") or "").strip()
    awakenable = can_card_awaken(card)
    cid = card.get("id") or card.get("card_id")
    if cid is not None:
        c_obj = get_proseka_card_by_id(cid)
        if c_obj and c_obj.get("assetbundleName"):
            db_asset = str(c_obj["assetbundleName"]).strip()
            same_char = (not card.get("char_id")) or (c_obj.get("char_id") == card.get("char_id"))
            if not asset_name:
                return db_asset
            if awakenable and asset_name.endswith("_no001") and same_char and not db_asset.endswith("_no001"):
                return db_asset
    if asset_name:
        if awakenable and asset_name.endswith("_no001"):
            char_id = card.get("char_id")
            if isinstance(char_id, int) and char_id in CHARACTER_MAP:
                return _get_fallback_card_asset_name(
                    char_id,
                    card.get("rarity_type"),
                    card.get("star_num"),
                )
        return asset_name
    return None


def fetch_proseka_card_image_bytes(card: dict, mode: str = "auto"):
    """
    카드의 일러스트를 한섭/일섭/영섭/중섭 에셋 서버에서 고속 조회하여 바이트로 반환.
    인메모리 LRU 캐시(_IMAGE_BYTES_CACHE)와 다중 CDN·특훈 전/후 폴백, JPEG 변환을 적용해
    디스코드 임베드 일러스트 표시 실패 및 타임아웃을 방지합니다.
    """
    if not card:
        return None, None

    asset_name = _resolve_card_asset_name(card)
    if not asset_name:
        return None, None

    awakenable = can_card_awaken(card)
    if mode == "normal_strict":
        target_sfx = "normal"
        suffixes = ["normal"]
        fallback_cache_key = None
    elif mode == "after_training_strict":
        target_sfx = "after_training"
        suffixes = ["after_training"]
        fallback_cache_key = None
    elif mode == "after_training":
        if awakenable:
            target_sfx = "after_training"
            suffixes = ["after_training", "normal"]
            fallback_cache_key = f"{asset_name}:auto_after_training"
        else:
            target_sfx = "normal"
            suffixes = ["normal"]
            fallback_cache_key = None
    else:
        target_sfx = "normal"
        if awakenable:
            suffixes = ["normal", "after_training"]
            fallback_cache_key = f"{asset_name}:auto_normal"
        else:
            suffixes = ["normal"]
            fallback_cache_key = None

    cache_key = f"{asset_name}:{target_sfx}"
    with _IMAGE_CACHE_LOCK:
        if cache_key in _IMAGE_BYTES_CACHE:
            _IMAGE_BYTES_CACHE.move_to_end(cache_key)
            return _IMAGE_BYTES_CACHE[cache_key]
        if fallback_cache_key and fallback_cache_key in _IMAGE_BYTES_CACHE:
            _IMAGE_BYTES_CACHE.move_to_end(fallback_cache_key)
            return _IMAGE_BYTES_CACHE[fallback_cache_key]
        cached_url = _ASSET_URL_CACHE.get(cache_key)
        if not cached_url and fallback_cache_key:
            cached_url = _ASSET_URL_CACHE.get(fallback_cache_key)

    candidate_pairs: list[tuple[str, str]] = []
    seen_urls: set[str] = set()
    if cached_url:
        candidate_pairs.append((cached_url, target_sfx))
        seen_urls.add(cached_url)

    # 1패스: 고해상도 카드 일러스트 우선 (normal 실패 시 소형 썸네일보다 after_training 원화를 우선)
    for sfx in suffixes:
        for u in (
            f"https://storage.sekai.best/sekai-jp-assets/character/member/{asset_name}/card_{sfx}.webp",
            f"https://storage.sekai.best/sekai-kr-assets/character/member/{asset_name}/card_{sfx}.webp",
            f"https://storage.sekai.best/sekai-jp-assets/character/member/{asset_name}_rip/card_{sfx}.webp",
            f"https://storage.sekai.best/sekai-kr-assets/character/member/{asset_name}_rip/card_{sfx}.webp",
            f"https://storage.sekai.best/sekai-jp-assets/character/member_small/{asset_name}/card_{sfx}.webp",
            f"https://storage.sekai.best/sekai-kr-assets/character/member_small/{asset_name}/card_{sfx}.webp",
            f"https://storage.sekai.best/sekai-en-assets/character/member/{asset_name}/card_{sfx}.webp",
            f"https://storage.sekai.best/sekai-tc-assets/character/member/{asset_name}/card_{sfx}.webp",
            f"https://storage.sekai.best/sekai-jp-assets/character/member/{asset_name}/card_{sfx}.png",
            f"https://storage.sekai.best/sekai-kr-assets/character/member/{asset_name}/card_{sfx}.png",
        ):
            if u not in seen_urls:
                seen_urls.add(u)
                candidate_pairs.append((u, sfx))

    # 2패스: 최후 수단 정사각형 썸네일 폴백
    for sfx in suffixes:
        for u in (
            f"https://storage.sekai.best/sekai-jp-assets/thumbnail/chara/{asset_name}_{sfx}.webp",
            f"https://storage.sekai.best/sekai-kr-assets/thumbnail/chara/{asset_name}_{sfx}.webp",
        ):
            if u not in seen_urls:
                seen_urls.add(u)
                candidate_pairs.append((u, sfx))

    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)",
        "Referer": "https://sekai.best/",
        "Origin": "https://sekai.best"
    }
    sess = _get_http_session()
    deadline = time.monotonic() + 8.0

    for url, used_sfx in candidate_pairs:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            break
        try:
            res = sess.get(url, headers=headers, timeout=min(3.0, max(0.8, remaining)))
            if res.status_code == 200 and len(res.content) > 1000:
                out_bytes = res.content
                ext = "png" if url.endswith(".png") else "webp"
                if Image is not None:
                    try:
                        with Image.open(io.BytesIO(res.content)) as im:
                            if im.mode in ("RGBA", "LA") or (im.mode == "P" and "transparency" in im.info):
                                bg = Image.new("RGB", im.size, (19, 22, 41))
                                rgba = im.convert("RGBA")
                                bg.paste(rgba, mask=rgba.split()[-1])
                                rgb_im = bg
                            else:
                                rgb_im = im.convert("RGB")
                            buf = io.BytesIO()
                            rgb_im.save(buf, format="JPEG", quality=90, optimize=True)
                            out_bytes = buf.getvalue()
                            ext = "jpg"
                    except Exception:
                        # 손상되었거나 이미지가 아닌 응답은 다음 후보 URL로 넘김
                        continue

                safe_cid = card.get("id") or card.get("card_id") or 0
                filename = f"card_{safe_cid}_{used_sfx}.{ext}"
                used_key = f"{asset_name}:{used_sfx}"
                with _IMAGE_CACHE_LOCK:
                    _ASSET_URL_CACHE[used_key] = url
                    if used_sfx == target_sfx:
                        _ASSET_URL_CACHE[cache_key] = url
                    if fallback_cache_key:
                        _ASSET_URL_CACHE[fallback_cache_key] = url
                    while len(_ASSET_URL_CACHE) > MAX_ASSET_URL_CACHE_SIZE:
                        _ASSET_URL_CACHE.popitem(last=False)
                    _IMAGE_BYTES_CACHE[used_key] = (out_bytes, filename)
                    if used_sfx == target_sfx:
                        _IMAGE_BYTES_CACHE[cache_key] = (out_bytes, filename)
                    if fallback_cache_key:
                        _IMAGE_BYTES_CACHE[fallback_cache_key] = (out_bytes, filename)
                    while len(_IMAGE_BYTES_CACHE) > MAX_IMAGE_CACHE_SIZE:
                        _IMAGE_BYTES_CACHE.popitem(last=False)
                return out_bytes, filename
        except Exception:
            continue

    return None, None


def get_verified_proseka_card_image_url(card: dict, mode: str = "normal") -> str | None:
    """실제 다운로드로 검증되어 _ASSET_URL_CACHE에 저장된 카드 이미지 URL만 반환합니다."""
    if not card:
        return None
    asset_name = _resolve_card_asset_name(card)
    if not asset_name:
        return None

    awakenable = can_card_awaken(card)
    if mode == "normal_strict":
        keys = [f"{asset_name}:normal"]
    elif mode == "after_training_strict":
        keys = [f"{asset_name}:after_training"]
    elif mode == "after_training" and awakenable:
        keys = [f"{asset_name}:after_training", f"{asset_name}:auto_after_training", f"{asset_name}:normal"]
    else:
        keys = [f"{asset_name}:normal", f"{asset_name}:auto_normal"]
        if awakenable:
            keys.append(f"{asset_name}:after_training")

    with _IMAGE_CACHE_LOCK:
        for k in keys:
            cached = _ASSET_URL_CACHE.get(k)
            if cached:
                return cached
    return None


def get_proseka_card_image_url(card: dict, mode: str = "normal") -> str:
    """카드의 직접 퍼블릭 CDN 이미지 URL을 반환 (검증된 캐시 URL 우선)"""
    if not card:
        return "https://storage.sekai.best/sekai-jp-assets/character/member/res017_no001/card_normal.webp"

    verified = get_verified_proseka_card_image_url(card, mode)
    if verified:
        return verified

    asset_name = _resolve_card_asset_name(card) or "res017_no001"
    target_sfx = "after_training" if (mode in ("after_training", "after_training_strict") and can_card_awaken(card)) else "normal"
    return f"https://storage.sekai.best/sekai-jp-assets/character/member/{asset_name}/card_{target_sfx}.webp"


def build_dual_proseka_card_image_bytes(card: dict) -> tuple[bytes | None, str | None]:
    """
    특훈 가능 카드(★3/★4)의 [특훈 전(Normal)]과 [특훈 후(After Training)] 일러스트를
    모바일·PC 모두에서 크게 보이는 상·하 2단 고해상도 비교 JPEG로 합성합니다.
    """
    if not card:
        return None, None
    if not can_card_awaken(card):
        return fetch_proseka_card_image_bytes(card, "normal_strict")

    asset_name = _resolve_card_asset_name(card)
    if asset_name:
        dual_key = f"{asset_name}:dual_both"
        with _IMAGE_CACHE_LOCK:
            if dual_key in _IMAGE_BYTES_CACHE:
                _IMAGE_BYTES_CACHE.move_to_end(dual_key)
                return _IMAGE_BYTES_CACHE[dual_key]
    else:
        dual_key = None

    norm_bytes, norm_fn = fetch_proseka_card_image_bytes(card, "normal_strict")
    train_bytes, train_fn = fetch_proseka_card_image_bytes(card, "after_training_strict")
    if Image is None or ImageDraw is None or not norm_bytes or not train_bytes:
        return (train_bytes, train_fn) if train_bytes else (norm_bytes, norm_fn)

    try:
        with Image.open(io.BytesIO(norm_bytes)) as im_n, Image.open(io.BytesIO(train_bytes)) as im_t:
            rgb_n = im_n.convert("RGB")
            rgb_t = im_t.convert("RGB")
            panel_w = 920
            nh = max(240, int(round(rgb_n.height * (panel_w / max(1, rgb_n.width)))))
            th = max(240, int(round(rgb_t.height * (panel_w / max(1, rgb_t.width)))))
            resample_op = getattr(getattr(Image, "Resampling", Image), "LANCZOS", Image.BICUBIC)
            rgb_n = rgb_n.resize((panel_w, nh), resample_op)
            rgb_t = rgb_t.resize((panel_w, th), resample_op)

        pad = 16
        label_h = 34
        gap = 14
        canvas_w = panel_w + pad * 2
        canvas_h = pad * 2 + (label_h + nh) + gap + (label_h + th)
        canvas = Image.new("RGB", (canvas_w, canvas_h), (19, 22, 41))
        draw = ImageDraw.Draw(canvas)
        font_lbl = _get_grid_font(16, bold=True)

        is_star4 = int(card.get("star_num") or 4) >= 4
        accent_train = (255, 105, 180) if is_star4 else (242, 184, 48)
        accent_norm = (0, 204, 221)

        # 상단: 특훈 전 (Normal)
        y1 = pad
        draw.rounded_rectangle([pad, y1, pad + panel_w, y1 + label_h + nh], radius=10, fill=(28, 34, 64), outline=accent_norm, width=2)
        draw.rectangle([pad + 2, y1 + label_h - 3, pad + panel_w - 2, y1 + label_h], fill=accent_norm)
        lbl_n = _sanitize_grid_text("★ [특훈 전] NORMAL ILLUSTRATION")
        draw.text((pad + 14, y1 + 7), lbl_n, fill=(220, 248, 255), font=font_lbl)
        canvas.paste(rgb_n, (pad, y1 + label_h))

        # 하단: 특훈 후 (After Training)
        y2 = y1 + label_h + nh + gap
        draw.rounded_rectangle([pad, y2, pad + panel_w, y2 + label_h + th], radius=10, fill=(38, 26, 54), outline=accent_train, width=2)
        draw.rectangle([pad + 2, y2 + label_h - 3, pad + panel_w - 2, y2 + label_h], fill=accent_train)
        lbl_t = _sanitize_grid_text("★ [특훈 후] AFTER TRAINING ILLUSTRATION")
        draw.text((pad + 14, y2 + 7), lbl_t, fill=(255, 236, 245) if is_star4 else (255, 244, 204), font=font_lbl)
        canvas.paste(rgb_t, (pad, y2 + label_h))

        buf = io.BytesIO()
        canvas.save(buf, format="JPEG", quality=90, optimize=True)
        out_bytes = buf.getvalue()
        safe_cid = card.get("id") or card.get("card_id") or 0
        out_fn = f"card_{safe_cid}_dual_both.jpg"
        if dual_key:
            with _IMAGE_CACHE_LOCK:
                _IMAGE_BYTES_CACHE[dual_key] = (out_bytes, out_fn)
                while len(_IMAGE_BYTES_CACHE) > MAX_IMAGE_CACHE_SIZE:
                    _IMAGE_BYTES_CACHE.popitem(last=False)
        return out_bytes, out_fn
    except Exception:
        return (train_bytes, train_fn) if train_bytes else (norm_bytes, norm_fn)


def _sanitize_grid_text(text: str) -> str:
    """Pillow 트루타입 폰트에서 두부 박스(□)가 생기지 않도록 컬러 이모지 등을 안전한 문자/공백으로 정제합니다."""
    if not text:
        return ""
    replacements = {
        "🌟": "★",
        "🎊": "★",
        "🎂": "♥",
        "🎀": "♥",
        "✨": "★",
        "💫": "★",
        "⭐": "★",
        "🔮": "",
        "🧪": "",
        "💎": "",
        "🎯": "",
    }
    for src, dst in replacements.items():
        text = text.replace(src, dst)
    out = []
    for ch in text:
        cp = ord(ch)
        if cp in (0xFE0E, 0xFE0F, 0x200D):
            continue
        if cp > 0xFFFF:
            continue
        if 0x2600 <= cp <= 0x27BF and ch not in ("★", "☆", "♥", "♡", "♦", "♠", "♣"):
            continue
        out.append(ch)
    return re.sub(r" {2,}", " ", "".join(out)).strip()


def _get_grid_font(size: int, bold: bool = True):
    """한글/영문/숫자/★ 기호를 선명하게 지원하는 번들 및 시스템 트루타입 폰트를 반환합니다."""
    if ImageFont is None:
        return None
    cache_key = (size, bool(bold))
    with _FONT_CACHE_LOCK:
        cached = _FONT_CACHE.get(cache_key)
        if cached is not None:
            return cached

    base_dir = os.path.dirname(os.path.abspath(__file__))
    bundled_bold = os.path.join(base_dir, "assets", "fonts", "NanumGothic-Bold.ttf")
    bundled_reg = os.path.join(base_dir, "assets", "fonts", "NanumGothic-Regular.ttf")

    font_candidates = (
        [
            (bundled_bold, 0),
            (bundled_reg, 0),
            ("/usr/share/fonts/truetype/nanum/NanumGothicBold.ttf", 0),
            ("/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc", 1),
            ("/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc", 0),
            ("/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc", 1),
            ("/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc", 0),
            ("C:\\Windows\\Fonts\\malgunbd.ttf", 0),
            ("/System/Library/Fonts/AppleSDGothicNeo.ttc", 0),
            ("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 0),
        ]
        if bold
        else [
            (bundled_reg, 0),
            (bundled_bold, 0),
            ("/usr/share/fonts/truetype/nanum/NanumGothic.ttf", 0),
            ("/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc", 1),
            ("/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc", 0),
            ("/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc", 1),
            ("/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc", 0),
            ("C:\\Windows\\Fonts\\malgun.ttf", 0),
            ("/System/Library/Fonts/AppleSDGothicNeo.ttc", 0),
            ("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf", 0),
        ]
    )
    loaded = None
    for fp, idx in font_candidates:
        if os.path.exists(fp):
            try:
                loaded = ImageFont.truetype(fp, size, index=idx)
                break
            except Exception:
                try:
                    loaded = ImageFont.truetype(fp, size)
                    break
                except Exception:
                    continue
    if loaded is None:
        try:
            loaded = ImageFont.load_default()
        except Exception:
            loaded = None

    if loaded is not None:
        with _FONT_CACHE_LOCK:
            _FONT_CACHE[cache_key] = loaded
    return loaded


def fetch_proseka_card_thumbnail_bytes(card: dict) -> bytes | None:
    """10연차 5x2 격자 시트용 경량 캐릭터 썸네일 바이트를 LRU 캐시 기반으로 빠르게 가져옵니다."""
    if not card:
        return None
    asset_name = _resolve_card_asset_name(card)
    if not asset_name:
        return None

    cache_key = f"thumb:{asset_name}:normal"
    with _THUMB_CACHE_LOCK:
        if cache_key in _THUMB_BYTES_CACHE:
            _THUMB_BYTES_CACHE.move_to_end(cache_key)
            return _THUMB_BYTES_CACHE[cache_key]

    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)",
        "Referer": "https://sekai.best/",
        "Origin": "https://sekai.best",
    }
    urls = [
        f"https://storage.sekai.best/sekai-jp-assets/thumbnail/chara/{asset_name}_normal.webp",
        f"https://storage.sekai.best/sekai-kr-assets/thumbnail/chara/{asset_name}_normal.webp",
        f"https://storage.sekai.best/sekai-jp-assets/thumbnail/chara/{asset_name}_after_training.webp",
        f"https://storage.sekai.best/sekai-kr-assets/thumbnail/chara/{asset_name}_after_training.webp",
    ]
    sess = _get_http_session()
    for url in urls:
        try:
            res = sess.get(url, headers=headers, timeout=4.0)
            if res.status_code == 200 and len(res.content) > 500:
                if Image is not None:
                    try:
                        with Image.open(io.BytesIO(res.content)) as im:
                            im.load()
                    except Exception:
                        continue
                with _THUMB_CACHE_LOCK:
                    _THUMB_BYTES_CACHE[cache_key] = res.content
                    if len(_THUMB_BYTES_CACHE) > MAX_THUMB_CACHE_SIZE:
                        _THUMB_BYTES_CACHE.popitem(last=False)
                return res.content
        except Exception:
            continue

    img_bytes, _ = fetch_proseka_card_image_bytes(card, "normal")
    if img_bytes:
        with _THUMB_CACHE_LOCK:
            _THUMB_BYTES_CACHE[cache_key] = img_bytes
            if len(_THUMB_BYTES_CACHE) > MAX_THUMB_CACHE_SIZE:
                _THUMB_BYTES_CACHE.popitem(last=False)
        return img_bytes
    return None


def build_10pull_grid_image_bytes(
    drawn_cards: list,
    banner_type: str = "normal",
    header_tag: str = "",
) -> tuple[bytes | None, str | None]:
    """
    10연차(또는 다중 뽑기) 결과를 프로세카 인게임 결과판 스타일의 5x2 썸네일 격자 PNG로 합성합니다.
    Pillow 미설치 시 (None, None)을 반환하여 안전하게 텍스트/일러스트 폴백을 유지합니다.
    """
    if Image is None or ImageDraw is None or not drawn_cards:
        return None, None

    cards = list(drawn_cards[:10])
    thumb_bytes_list: list[bytes | None] = [None] * len(cards)
    try:
        thumb_bytes_list = list(_THUMB_FETCH_POOL.map(fetch_proseka_card_thumbnail_bytes, cards))
    except Exception:
        thumb_bytes_list = [fetch_proseka_card_thumbnail_bytes(c) for c in cards]

    cols = 5
    rows = 2 if len(cards) > 5 else 1
    tile_w, tile_h = 196, 220
    gap_x, gap_y = 20, 18
    pad_x, header_h, pad_bottom = 30, 62, 26
    width = pad_x * 2 + cols * tile_w + (cols - 1) * gap_x
    height = header_h + rows * tile_h + max(0, rows - 1) * gap_y + pad_bottom

    canvas = Image.new("RGBA", (width, height), (19, 22, 41, 255))
    draw = ImageDraw.Draw(canvas)

    b_cfg = get_banner_meta(banner_type)
    accent_rgb = tuple(b_cfg.get("color", (0, 204, 221)))
    draw.rectangle([0, 0, width, 46], fill=(28, 34, 64, 255))
    draw.rectangle([0, 46, width, 49], fill=(*accent_rgb, 255))

    font_header = _get_grid_font(20, bold=True)
    font_sub = _get_grid_font(15, bold=False)
    font_name = _get_grid_font(14, bold=True)
    font_badge = _get_grid_font(12, bold=True)

    r4_cnt = sum(1 for c in cards if c.get("star_num", 0) >= 4)
    r3_cnt = sum(1 for c in cards if c.get("star_num", 0) == 3)
    banner_short = _sanitize_grid_text(b_cfg.get("short_name", "가챠"))
    clean_tag = _sanitize_grid_text(header_tag)
    left_title = _sanitize_grid_text(f"PROSEKA {len(cards)}연차 결과  |  {banner_short}")
    if clean_tag:
        left_title = _sanitize_grid_text(f"{clean_tag}  |  {left_title}")
    right_stats = _sanitize_grid_text(f"★4/생일: {r4_cnt}장   ★3: {r3_cnt}장")
    right_w = 0
    if font_sub:
        bbox = draw.textbbox((0, 0), right_stats, font=font_sub)
        right_w = bbox[2] - bbox[0]
        draw.text((width - pad_x - right_w, 14), right_stats, fill=(170, 238, 255, 255), font=font_sub)
    if font_header and right_w > 0:
        max_title_w = width - pad_x * 2 - right_w - 20
        while len(left_title) > 12:
            tb = draw.textbbox((0, 0), left_title, font=font_header)
            if (tb[2] - tb[0]) <= max_title_w:
                break
            left_title = left_title[:-4] + "..."
    draw.text((pad_x, 11), left_title, fill=(242, 246, 255, 255), font=font_header)

    for idx, c in enumerate(cards):
        col = idx % cols
        row = idx // cols
        x = pad_x + col * (tile_w + gap_x)
        y = header_h + row * (tile_h + gap_y)

        s_num = int(c.get("star_num", 2))
        r_type = c.get("rarity_type", "")
        if r_type == "rarity_birthday":
            outer_col, inner_col, label_bg = (255, 118, 185, 255), (255, 212, 235, 255), (74, 26, 56, 255)
            star_str = "♥BD"
        elif s_num >= 4:
            outer_col, inner_col, label_bg = (255, 105, 180, 255), (255, 190, 225, 255), (70, 24, 52, 255)
            star_str = "★4"
        elif s_num == 3:
            outer_col, inner_col, label_bg = (242, 184, 48, 255), (255, 232, 140, 255), (50, 42, 26, 255)
            star_str = "★3"
        elif s_num == 2:
            outer_col, inner_col, label_bg = (115, 195, 230, 255), (175, 225, 250, 255), (30, 42, 66, 255)
            star_str = "★2"
        else:
            outer_col, inner_col, label_bg = (110, 120, 148, 255), (150, 160, 185, 255), (32, 36, 54, 255)
            star_str = "★1"

        draw.rounded_rectangle([x, y, x + tile_w, y + tile_h], radius=12, fill=(25, 30, 52, 255), outline=outer_col, width=4)
        if s_num >= 4:
            draw.rounded_rectangle([x + 4, y + 4, x + tile_w - 4, y + tile_h - 4], radius=9, outline=inner_col, width=2)

        art_size = 176
        art_x = x + (tile_w - art_size) // 2
        art_y = y + 8
        draw.rounded_rectangle([art_x, art_y, art_x + art_size, art_y + art_size], radius=8, fill=label_bg)

        raw_img = thumb_bytes_list[idx] if idx < len(thumb_bytes_list) else None
        pasted = False
        if raw_img:
            try:
                with Image.open(io.BytesIO(raw_img)) as im:
                    im = im.convert("RGBA")
                    w0, h0 = im.size
                    if w0 > h0 * 1.2:
                        # 가로형 전체 일러스트 폴백 시 중앙 정사각형 크롭
                        side = min(w0, h0)
                        left = (w0 - side) // 2
                        top = (h0 - side) // 2
                        im = im.crop((left, top, left + side, top + side))
                    im = im.resize((art_size, art_size), Image.Resampling.LANCZOS)
                    canvas.paste(im, (art_x, art_y), im)
                    pasted = True
            except Exception:
                pasted = False

        if not pasted and font_header:
            sb = draw.textbbox((0, 0), star_str, font=font_header)
            sw = sb[2] - sb[0]
            sh = sb[3] - sb[1]
            draw.text(
                (art_x + (art_size - sw) // 2, art_y + (art_size - sh) // 2 - 4),
                star_str,
                fill=(255, 255, 255, 255),
                font=font_header,
            )

        # 하단 라벨 바 (글자 수 & 픽셀 너비 맞춤)
        bar_y = y + tile_h - 32
        bar_h = 28
        draw.rectangle([x + 5, bar_y, x + tile_w - 5, y + tile_h - 5], fill=label_bg)
        short_name = _sanitize_grid_text(str(c.get("char_name", "")))
        if len(short_name) > 7:
            short_name = short_name.split()[-1]
        caption = _sanitize_grid_text(f"{star_str} {short_name}")
        if font_name:
            max_cap_w = tile_w - 14
            while len(caption) > 4:
                cbbox = draw.textbbox((0, 0), caption, font=font_name)
                if (cbbox[2] - cbbox[0]) <= max_cap_w:
                    break
                caption = caption[:-2] + "…"
            cbbox = draw.textbbox((0, 0), caption, font=font_name)
            cw = cbbox[2] - cbbox[0]
            ch = cbbox[3] - cbbox[1]
            tx = x + max(6, (tile_w - cw) // 2)
            ty = bar_y + max(2, (bar_h - ch) // 2 - cbbox[1] // 2)
            draw.text((tx, ty), caption, fill=(255, 255, 255, 255), font=font_name)

        # NEW! / PICKUP 배지
        if c.get("is_new"):
            bx1, by1, bx2, by2 = x + 8, y + 8, x + 60, y + 28
            draw.rounded_rectangle([bx1, by1, bx2, by2], radius=6, fill=(255, 72, 92, 240))
            if font_badge:
                nb = draw.textbbox((0, 0), "NEW!", font=font_badge)
                nw, nh = nb[2] - nb[0], nb[3] - nb[1]
                draw.text((bx1 + ((bx2 - bx1) - nw) // 2, by1 + ((by2 - by1) - nh) // 2 - 1), "NEW!", fill=(255, 255, 255, 255), font=font_badge)
        if c.get("is_pickup"):
            bx1, by1, bx2, by2 = x + tile_w - 72, y + 8, x + tile_w - 8, y + 28
            draw.rounded_rectangle([bx1, by1, bx2, by2], radius=6, fill=(176, 56, 232, 240))
            if font_badge:
                pb = draw.textbbox((0, 0), "PICKUP", font=font_badge)
                pw, ph = pb[2] - pb[0], pb[3] - pb[1]
                draw.text((bx1 + ((bx2 - bx1) - pw) // 2, by1 + ((by2 - by1) - ph) // 2 - 1), "PICKUP", fill=(255, 255, 255, 255), font=font_badge)

    out = io.BytesIO()
    canvas.convert("RGB").save(out, format="PNG", compress_level=1)
    return out.getvalue(), "gacha_grid_10pull.png"


def fetch_live_event_and_gacha_info(server_key: str = "kr"):
    """한국 서버(kr) 또는 일본 서버(jp)의 실시간 이벤트 및 가챠 배너 정보 조회"""
    cfg = SERVER_DB_URLS.get(server_key, SERVER_DB_URLS["kr"])
    events = fetch_json_with_fallback(cfg["events"])
    if not isinstance(events, list):
        events = []
    gachas = fetch_json_with_fallback(cfg["gachas"])
    if not isinstance(gachas, list):
        gachas = []

    now_ms = int(time.time() * 1000)

    active_event = None
    upcoming_event = None
    recent_event = None

    for ev in events:
        if not isinstance(ev, dict):
            continue
        start_ms = ev.get("startAt", 0)
        end_ms = ev.get("aggregateAt") or ev.get("closedAt") or 0
        if start_ms <= now_ms <= end_ms:
            active_event = ev
            break
        elif start_ms > now_ms:
            if not upcoming_event or start_ms < upcoming_event.get("startAt", 0):
                upcoming_event = ev
        elif end_ms < now_ms:
            if not recent_event or end_ms > (recent_event.get("aggregateAt") or recent_event.get("closedAt") or 0):
                recent_event = ev

    target_event = active_event or upcoming_event or recent_event
    event_status = "진행 중 🔥" if active_event else ("예정된 이벤트 ⏳" if upcoming_event else "최근 종료된 이벤트 🏁")

    active_gachas = []
    for g in gachas:
        if not isinstance(g, dict):
            continue
        g_start = g.get("startAt", 0)
        g_end = g.get("endAt", 0)
        if g_start <= now_ms <= g_end:
            active_gachas.append(g)

    banner_bytes, banner_filename = None, None
    if isinstance(target_event, dict) and target_event.get("assetbundleName"):
        ab_name = target_event["assetbundleName"]
        reg = cfg["asset_region"]
        candidate_urls = [
            f"https://storage.sekai.best/sekai-{reg}-assets/home/banner/{ab_name}/{ab_name}.webp",
            f"https://storage.sekai.best/sekai-jp-assets/home/banner/{ab_name}/{ab_name}.webp",
            f"https://storage.sekai.best/sekai-jp-assets/home/banner/{ab_name}_rip/{ab_name}.webp",
            f"https://storage.sekai.best/sekai-jp-assets/event/{ab_name}/logo/logo.webp"
        ]
        headers = {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)",
            "Referer": "https://sekai.best/",
            "Origin": "https://sekai.best"
        }
        for url in candidate_urls:
            try:
                res = requests.get(url, headers=headers, timeout=2.0)
                if res.status_code == 200 and len(res.content) > 1000:
                    banner_bytes = res.content
                    banner_filename = "event_banner.webp"
                    break
            except Exception:
                continue

    return {
        "server_label": cfg["label"],
        "event": target_event,
        "event_status": event_status,
        "gachas": active_gachas,
        "banner_bytes": banner_bytes,
        "banner_filename": banner_filename
    }


# ==========================================
# 2-1. 프로세카 한섭 이벤트 미래시 달력 (일섭 DB 기반)
# ==========================================
FORECAST_DISCLAIMER = "※ 본 미래시 일정은 일본 서버(JP)의 이벤트 순서 및 주기를 바탕으로 추정한 예상 일정이며, 한국 서버(KR) 운영 상황 및 일정 조율에 따라 실제 시작/종료일 및 진행 순서가 일부 달라질 수 있습니다."

BUILTIN_FORECAST_EVENTS = [   {   'assetbundleName': 'event_colors_2025',
        'attribute': '🌿퓨어',
        'eventType': 'marathon',
        'featured_cards': ['★4 [자신의 경계를 넘어] 시노노메 에나', '★4 [독자적인 시점] 요이사키 카나데', "★4 [망설임 없는 '나다움'을] KAITO"],
        'gacha_name': 'Colors of Pure Sense 픽업 가챠',
        'id': 184,
        'is_fes': False,
        'is_limited': True,
        'jp_end': '2025-11-08',
        'jp_name': 'Colors of Pure Sense',
        'jp_start': '2025-10-31',
        'kr_estimated_end': '2026-11-08',
        'kr_estimated_start': '2026-10-31',
        'name': 'Colors of Pure Sense',
        'theme_song': '그 그림의 이름은 (その絵の名前は)',
        'unit': '25시, 나이트 코드에서.'},
    {   'assetbundleName': 'event_protagonist_2025',
        'attribute': '🌸큐트',
        'eventType': 'marathon',
        'featured_cards': ['★4 [그 꽃이 피어날 때] 쿠사나기 네네', '★4 [해피해피해피한 서비스] 오오토리 에무', '★4 [작은 수호자] 카가미네 린'],
        'gacha_name': '초월의 프로타고니스타 픽업 가챠',
        'id': 185,
        'is_fes': False,
        'is_limited': False,
        'jp_end': '2025-11-17',
        'jp_name': '超克のプロタゴニスタ',
        'jp_start': '2025-11-10',
        'kr_estimated_end': '2026-11-18',
        'kr_estimated_start': '2026-11-10',
        'name': '초월의 프로타고니스타',
        'theme_song': '征け (나아가라)',
        'unit': '원더랜즈×쇼타임'},
    {   'assetbundleName': 'event_overcome_2025',
        'attribute': '🌙미스테리어스',
        'eventType': 'marathon',
        'featured_cards': ['★4 [끌어모은 무기로] 시노노메 아키토', '★4 [사전 준비는 철저히] 아즈사와 코하네', '★4 [전화로 물어보기] 시라이시 안'],
        'gacha_name': "Overcome one's limits 픽업 가챠",
        'id': 187,
        'is_fes': False,
        'is_limited': False,
        'jp_end': '2025-11-28',
        'jp_name': "Overcome one's limits",
        'jp_start': '2025-11-20',
        'kr_estimated_end': '2026-11-28',
        'kr_estimated_start': '2026-11-20',
        'name': "Overcome one's limits",
        'theme_song': 'Fighter (ファイター)',
        'unit': 'Vivid BAD SQUAD'},
    {   'assetbundleName': 'event_lookup_2025',
        'attribute': '🌸큐트',
        'eventType': 'marathon',
        'featured_cards': ['★4 [밤바람에 날아간 진심] 텐마 사키', "★4 [당신'에게 전하는 말] 호시노 이치카", '★4 [산책 중의 말썽꾸러기] 모치즈키 호나미'],
        'gacha_name': '올려다본 밤하늘에 별은 길을 잃고 픽업 가챠',
        'id': 188,
        'is_fes': False,
        'is_limited': True,
        'jp_end': '2025-12-08',
        'jp_name': '仰ぐ夜空に、星は紛れて',
        'jp_start': '2025-11-30',
        'kr_estimated_end': '2026-12-08',
        'kr_estimated_start': '2026-11-30',
        'name': '올려다본 밤하늘에 별은 길을 잃고',
        'theme_song': '하나무스비 (花結び)',
        'unit': 'Leo/need'},
    {   'assetbundleName': 'event_trueroute_2025',
        'attribute': '🧡해피',
        'eventType': 'marathon',
        'featured_cards': ['★4 [추억을 손에 들고] 아사히나 마후유', '★4 [스릴 넘치는 술래잡기] 아즈사와 코하네', '★4 [떠오르는 예감] 메구리네 루카'],
        'gacha_name': '함께, 트루 루트를 향해서 픽업 가챠',
        'id': 189,
        'is_fes': False,
        'is_limited': False,
        'jp_end': '2025-12-19',
        'jp_name': 'ともに、トゥルールートを目指して',
        'jp_start': '2025-12-10',
        'kr_estimated_end': '2026-12-19',
        'kr_estimated_start': '2026-12-10',
        'name': '함께, 트루 루트를 향해서',
        'theme_song': '없음 (혼합 이벤트)',
        'unit': '전 유닛 합동'},
    {   'assetbundleName': 'event_hope_2025',
        'attribute': '❄️쿨',
        'eventType': 'marathon',
        'featured_cards': ['★4 [흔들리지 않는 마음은 열기를 띠고] 키리타니 하루카', '★4 [역경까지도 파워로!] 모모이 아이리', '★4 [스테이지의 지식인] 카가미네 렌'],
        'gacha_name': '이 이야기는 희망을 싣고 픽업 가챠',
        'id': 190,
        'is_fes': False,
        'is_limited': False,
        'jp_end': '2025-12-29',
        'jp_name': 'この物語は希望をのせて',
        'jp_start': '2025-12-21',
        'kr_estimated_end': '2026-12-29',
        'kr_estimated_start': '2026-12-21',
        'name': '이 이야기는 희망을 싣고',
        'theme_song': 'Polar Star',
        'unit': 'MORE MORE JUMP!'},
    {   'assetbundleName': 'event_celebrate_2025',
        'attribute': '❄️쿨',
        'eventType': 'marathon',
        'featured_cards': [   '★4 [햇볕 같은 지금을] 히노모리 시호',
                              '★4 [내가 돌아갈 곳] 오오토리 에무',
                              '★4 [마음을 담은 춤] 하나사토 미노리',
                              '★4 [멀고 험한 동화 구연의 길] 아오야기 토우야',
                              '★4 [노력하는 너에게 응원을] 카가미네 린'],
        'gacha_name': '새해를 축복하는 기도의 춤 픽업 가챠',
        'id': 191,
        'is_fes': True,
        'is_limited': True,
        'jp_end': '2026-01-09',
        'jp_name': '新年言祝ぐ、祈りの舞',
        'jp_start': '2025-12-31',
        'kr_estimated_end': '2027-01-09',
        'kr_estimated_start': '2026-12-31',
        'name': '새해를 축복하는 기도의 춤',
        'theme_song': '없음 (혼합 · 신년 블룸 페스)',
        'unit': '전 유닛 합동'},
    {   'assetbundleName': 'event_knock_2026',
        'attribute': '🧡해피',
        'eventType': 'marathon',
        'featured_cards': ['★4 [술렁이는 가슴] 요이사키 카나데', '★4 [해 질 녘 창가] 시노노메 에나', '★4 [지키는 자와 흔드는 자] MEIKO'],
        'gacha_name': '깨지 않는 환상을 노크하며 픽업 가챠',
        'id': 192,
        'is_fes': False,
        'is_limited': False,
        'jp_end': '2026-01-19',
        'jp_name': '覚めない幻想をノックして',
        'jp_start': '2026-01-11',
        'kr_estimated_end': '2027-01-19',
        'kr_estimated_start': '2027-01-11',
        'name': '깨지 않는 환상을 노크하며',
        'theme_song': '행복형 (幸福刑)',
        'unit': '25시, 나이트 코드에서.'},
    {   'assetbundleName': 'event_allout_2026',
        'attribute': '🌿퓨어',
        'eventType': 'marathon',
        'featured_cards': ['★4 [타오르는 투지] 아오야기 토우야', '★4 [액자 속의 모습] 시라이시 안', '★4 [온 힘을 다해 달리는 너에게] KAITO'],
        'gacha_name': 'GO ALL OUT 픽업 가챠',
        'id': 193,
        'is_fes': False,
        'is_limited': False,
        'jp_end': '2026-01-29',
        'jp_name': 'GO ALL OUT',
        'jp_start': '2026-01-21',
        'kr_estimated_end': '2027-01-29',
        'kr_estimated_start': '2027-01-21',
        'name': 'GO ALL OUT',
        'theme_song': '투과하는 온도 (透過する温度)',
        'unit': 'Vivid BAD SQUAD'},
    {   'assetbundleName': 'event_revenge_2026',
        'attribute': '🌸큐트',
        'eventType': 'marathon',
        'featured_cards': ['★4 [작렬! 사랑의 일격] 텐마 츠카사', '★4 [우울한 모험] 시노노메 아키토', '★4 [즐거운 떠보기] 아키야마 미즈키'],
        'gacha_name': '분쇄하라! 언밸런타인의 복수 픽업 가챠',
        'id': 194,
        'is_fes': False,
        'is_limited': True,
        'jp_end': '2026-02-08',
        'jp_name': '粉砕せよ！アンヴァレンタインの復讐',
        'jp_start': '2026-01-31',
        'kr_estimated_end': '2027-02-08',
        'kr_estimated_start': '2027-01-31',
        'name': '분쇄하라! 언밸런타인의 복수',
        'theme_song': '없음 (혼합 이벤트)',
        'unit': '전 유닛 합동'},
    {   'assetbundleName': 'event_path_2026',
        'attribute': '❄️쿨',
        'eventType': 'marathon',
        'featured_cards': ["★4 [지금'의 나를 울리며] 히노모리 시호", '★4 [명프로듀서 등장!] 텐마 사키', '★4 [최고의 연습 상대] 메구리네 루카'],
        'gacha_name': 'Path made by faith 픽업 가챠',
        'id': 195,
        'is_fes': False,
        'is_limited': False,
        'jp_end': '2026-02-17',
        'jp_name': 'Path made by faith',
        'jp_start': '2026-02-10',
        'kr_estimated_end': '2027-02-17',
        'kr_estimated_start': '2027-02-10',
        'name': 'Path made by faith',
        'theme_song': '이대로 가자 (このまんまでいこう)',
        'unit': 'Leo/need'},
    {   'assetbundleName': 'event_princess_2026',
        'attribute': '🌙미스테리어스',
        'eventType': 'marathon',
        'featured_cards': ['★4 [똑 닮은 얼굴에 깜짝?!] 오오토리 에무', '★4 [우주에서 좌충우돌 슈팅!] 카미시로 루이', '★4 [린이 있잖아!] 카가미네 린'],
        'gacha_name': 'CHANGE! 에무는 왕녀님?! 픽업 가챠',
        'id': 196,
        'is_fes': False,
        'is_limited': False,
        'jp_end': '2026-02-26',
        'jp_name': 'CHANGE！えむは王女さま！？',
        'jp_start': '2026-02-19',
        'kr_estimated_end': '2027-02-26',
        'kr_estimated_start': '2027-02-19',
        'name': 'CHANGE! 에무는 왕녀님?!',
        'theme_song': '뛰쳐나와라! 원더뿅 (とびだせ！わんだぴょい)',
        'unit': '원더랜즈×쇼타임'},
    {   'assetbundleName': 'event_nightmare_2026',
        'attribute': '🧡해피',
        'eventType': 'marathon',
        'featured_cards': ['★4 [악몽의 세계에 울리는 노래는] 시노노메 에나', '★4 [어두운 정원과 호기심] 아즈사와 코하네', '★4 [가리킨 곳에 있는 길] 카가미네 렌'],
        'gacha_name': '악몽의 정원을 노래로 밝히며 픽업 가챠',
        'id': 197,
        'is_fes': False,
        'is_limited': False,
        'jp_end': '2026-03-08',
        'jp_name': '悪夢の庭を歌い明かして',
        'jp_start': '2026-02-28',
        'kr_estimated_end': '2027-03-08',
        'kr_estimated_start': '2027-02-28',
        'name': '악몽의 정원을 노래로 밝히며',
        'theme_song': '없음 (혼합 이벤트)',
        'unit': '전 유닛 합동'},
    {   'assetbundleName': 'event_horizons_2026',
        'attribute': '🌿퓨어',
        'eventType': 'marathon',
        'featured_cards': ['★4 [진심으로 눈물을] 모모이 아이리', '★4 [나도 모르게 입에서] 하나사토 미노리', '★4 [다 정말 근사한걸!] 히노모리 시즈쿠'],
        'gacha_name': 'Open up new horizons! 픽업 가챠',
        'id': 198,
        'is_fes': False,
        'is_limited': False,
        'jp_end': '2026-03-18',
        'jp_name': 'Open up new horizons！',
        'jp_start': '2026-03-10',
        'kr_estimated_end': '2027-03-18',
        'kr_estimated_start': '2027-03-10',
        'name': 'Open up new horizons!',
        'theme_song': '컬러풀 파운데이션 (カラフルファンデーション)',
        'unit': 'MORE MORE JUMP!'},
    {   'assetbundleName': 'event_wavering_2026',
        'attribute': '🌸큐트',
        'eventType': 'marathon',
        'featured_cards': ['★4 [옷 만들기 분투 중] 아키야마 미즈키', '★4 [아침 해와 코코아] 요이사키 카나데', '★4 [좋아하는 옷] 하츠네 미쿠'],
        'gacha_name': 'Amid the Wavering Light 픽업 가챠',
        'id': 199,
        'is_fes': False,
        'is_limited': False,
        'jp_end': '2026-03-28',
        'jp_name': 'Amid the Wavering Light',
        'jp_start': '2026-03-20',
        'kr_estimated_end': '2027-03-28',
        'kr_estimated_start': '2027-03-20',
        'name': 'Amid the Wavering Light',
        'theme_song': '고백 (告白)',
        'unit': '25시, 나이트 코드에서.'},
    {   'assetbundleName': 'event_direction_2026',
        'attribute': '❄️쿨',
        'eventType': 'marathon',
        'featured_cards': [   '★4 [발자취를 따라서] 히노모리 시즈쿠',
                              '★4 [네가 발견해 주었기에] 아사히나 마후유',
                              '★4 [머릿속에 그리던 그 이미지가] 카미시로 루이',
                              '★4 [말할 수 없는 이 마음] 쿠사나기 네네',
                              '★4 [명탐정 MEIKO?!] MEIKO'],
        'gacha_name': '저녁놀의 Inside Direction 픽업 가챠',
        'id': 200,
        'is_fes': True,
        'is_limited': True,
        'jp_end': '2026-04-07',
        'jp_name': '残照のInside Direction',
        'jp_start': '2026-03-30',
        'kr_estimated_end': '2027-04-07',
        'kr_estimated_start': '2027-03-30',
        'name': '저녁놀의 Inside Direction',
        'theme_song': '꼭두각시의 현실 (傀儡のうつつ)',
        'unit': '원더랜즈×쇼타임'},
    {   'assetbundleName': 'event_show_2026',
        'attribute': '🌙미스테리어스',
        'eventType': 'marathon',
        'featured_cards': ['★4 [엿보이는 날카로운 이빨] 시라이시 안', '★4 [이 벽을 뛰어넘기 위해] 시노노메 아키토', '★4 [응원하는 마음도 가득 올려서!] 메구리네 루카'],
        'gacha_name': "Show 'em what's up! 픽업 가챠",
        'id': 201,
        'is_fes': False,
        'is_limited': False,
        'jp_end': '2026-04-16',
        'jp_name': "Show 'em what's up！",
        'jp_start': '2026-04-09',
        'kr_estimated_end': '2027-04-16',
        'kr_estimated_start': '2027-04-09',
        'name': "Show 'em what's up!",
        'theme_song': 'CRASH THE PARTY',
        'unit': 'Vivid BAD SQUAD'}]

_FORECAST_CACHE = None
_FORECAST_CACHE_TIME = 0.0


def get_event_forecast_list():
    """
    일섭 events.json 및 한섭 데이터를 비교/병합하여
    한국 서버 미래시 예상 이벤트 목록을 반환합니다.
    (실패 시 신뢰도 높은 내장 미래시 데이터셋으로 즉시 안전 폴백)
    """
    global _FORECAST_CACHE, _FORECAST_CACHE_TIME
    now = time.time()
    if _FORECAST_CACHE and (now - _FORECAST_CACHE_TIME < 1800):
        return _FORECAST_CACHE

    events = list(BUILTIN_FORECAST_EVENTS)
    try:
        cfg_jp = SERVER_DB_URLS["jp"]
        jp_events = fetch_json_with_fallback(cfg_jp["events"])
        if jp_events and isinstance(jp_events, list) and len(jp_events) > 50:
            existing_ids = {int(e["id"]) for e in events if "id" in e}
            max_builtin_id = max(existing_ids) if existing_ids else 0

            def _shift_plus_one_year(dt_kst: datetime.datetime) -> str:
                try:
                    return dt_kst.replace(year=dt_kst.year + 1).strftime("%Y-%m-%d")
                except ValueError:
                    # 2월 29일 -> 다음 해 2월 28일로 안전 보정
                    return dt_kst.replace(year=dt_kst.year + 1, day=28).strftime("%Y-%m-%d")

            appended = []
            for raw_ev in jp_events:
                if not isinstance(raw_ev, dict):
                    continue
                ev_id = raw_ev.get("id")
                start_ms = raw_ev.get("startAt")
                end_ms = raw_ev.get("aggregateAt") or raw_ev.get("closedAt")
                if not isinstance(ev_id, int) or ev_id <= max_builtin_id or ev_id in existing_ids:
                    continue
                if not isinstance(start_ms, (int, float)) or not isinstance(end_ms, (int, float)):
                    continue
                dt_s = datetime.datetime.fromtimestamp(start_ms / 1000.0, tz=KST)
                dt_e = datetime.datetime.fromtimestamp(end_ms / 1000.0, tz=KST)
                ev_name = str(raw_ev.get("name") or f"이벤트 #{ev_id}").strip()
                # 월말(28~31일) 시작 이벤트는 통상 한정/페스 가챠 주기
                is_end_of_month = dt_s.day >= 28
                is_fes_month = is_end_of_month and dt_s.month in (3, 6, 9, 12)
                appended.append({
                    "id": ev_id,
                    "name": ev_name,
                    "jp_name": ev_name,
                    "assetbundleName": str(raw_ev.get("assetbundleName") or ""),
                    "eventType": str(raw_ev.get("eventType") or "marathon"),
                    "jp_start": dt_s.strftime("%Y-%m-%d"),
                    "jp_end": dt_e.strftime("%Y-%m-%d"),
                    "kr_estimated_start": _shift_plus_one_year(dt_s),
                    "kr_estimated_end": _shift_plus_one_year(dt_e),
                    "attribute": "🌟 미정",
                    "unit": "전 유닛 / 확인 중",
                    "featured_cards": [],
                    "gacha_name": f"{ev_name} 픽업 가챠",
                    "theme_song": "업데이트 예정",
                    "is_limited": is_end_of_month,
                    "is_fes": is_fes_month,
                })
            if appended:
                appended.sort(key=lambda x: x["id"])
                events.extend(appended)
    except Exception:
        pass

    _FORECAST_CACHE = events
    _FORECAST_CACHE_TIME = now
    return _FORECAST_CACHE


def build_monthly_event_forecast_calendar(target_year: int, target_month: int):
    """
    지정된 년도/월에 해당하는 한섭 예상 이벤트 미래시 캘린더 아스키 표와
    이벤트 상세 목록을 생성합니다.
    """
    cal = calendar.monthcalendar(target_year, target_month)
    forecast_list = get_event_forecast_list()

    last_day = calendar.monthrange(target_year, target_month)[1]
    month_start_str = f"{target_year:04d}-{target_month:02d}-01"
    month_end_str = f"{target_year:04d}-{target_month:02d}-{last_day:02d}"

    events_in_month = []
    for ev in forecast_list:
        ev_s = ev["kr_estimated_start"]
        ev_e = ev["kr_estimated_end"]
        # 오버랩 검사: 이번 달과 겹치는 이벤트
        if not (ev_e < month_start_str or ev_s > month_end_str):
            events_in_month.append(ev)

    # 아스키 달력 테이블 생성 (PC·모바일 모든 고정폭 폰트에서 열이 정확히 맞도록 순수 ASCII 고정폭 구성)
    days_header = "SUN MON TUE WED THU FRI SAT"
    sep_line = "─── ─── ─── ─── ─── ─── ───"
    grid_lines = [days_header, sep_line]

    for week in cal:
        row = []
        for day in week:
            if day == 0:
                row.append("   ")
            else:
                day_str = f"{target_year:04d}-{target_month:02d}-{day:02d}"
                is_start = any(ev["kr_estimated_start"] == day_str for ev in events_in_month)
                is_end = any(ev["kr_estimated_end"] == day_str for ev in events_in_month)
                is_ongoing = any(ev["kr_estimated_start"] <= day_str <= ev["kr_estimated_end"] for ev in events_in_month)

                if is_start:
                    cell = f"{day:02d}S"
                elif is_end:
                    cell = f"{day:02d}E"
                elif is_ongoing:
                    cell = f"{day:02d}*"
                else:
                    cell = f"{day:02d} "
                row.append(cell)
        grid_lines.append(" ".join(row))

    calendar_ascii = "\n".join(grid_lines)

    return {
        "year": target_year,
        "month": target_month,
        "month_label": f"{target_year}년 {target_month:02d}월",
        "calendar_ascii": calendar_ascii,
        "events_in_month": events_in_month,
        "total_events_count": len(forecast_list),
        "disclaimer": FORECAST_DISCLAIMER
    }


# ==========================================
# 3. 기본 설정 및 하이브리드 저장소 (인메모리 캐시 + 로컬 JSON + Firebase 안전 동기화)
# ==========================================
DEFAULT_CONFIG = {
    "settings": {
        "dday_alert_channel_id": None,
        "default_category_id": None,
        "terminal_log_channel_id": None,
        "owner_console_channels": {},
        "last_notified_banners": {},
        "emoji_upscale_guilds": {},
        "emoji_upscale_messages": {},
        "voice_247_guilds": {},
    },
    "ddays": {},
    "music_prefs": {
        "channel_id": None,
        "platform": "all",
        "genre": None,
        "artist": None,
        "playlist_url": None
    },
    "music_schedules": [],
    "gacha_pickup": {
        "unit": None,
        "character": None,
        "card_ids": [],
        "event_id": None,
        "event_name": None,
        "pickup_card_labels": [],
        "include_limited": True,
        "banner_type": "normal",
        "updated_at": None,
    },
    "gacha_users": {},
    "gacha_hall_of_fame": {},
    "genshin_pickup": {
        "char1": None,
        "char2": None,
        "char_4_ids": [],
        "weapon_1": None,
        "weapon_2": None,
        "weapon_4_ids": [],
        "artifact_1": None,
        "artifact_2": None,
        "banner_name": "기본 모험 기원",
        "version_label": None,
        "updated_at": None
    },
    "genshin_users": {},
    "genshin_hall_of_fame": {},
    "hsr_pickup": {
        "mode": "time_rotation",
        "char1": None,
        "char2": None,
        "char_4_ids": [],
        "lc_1": None,
        "lc_2": None,
        "lc_4_ids": [],
        "relic_1": None,
        "relic_2": None,
        "banner_name": "별을 향한 도약",
        "version_label": None,
        "updated_at": None
    },
    "hsr_users": {},
    "hsr_hall_of_fame": {},
    "fishing_banner": {
        "mode": "manual",
        "banner_id": "standard",
        "updated_at": None,
        "updated_by": None,
    },
    "fishing_users": {},
    "fishing_records": {},
    "user_profiles": {},
    "partners": {},
    "guild_attendance": {},
    "proseka_accounts": {},
    "server_logs": {},
    "server_stats": {},
    "activity_ranks": {},
    "birthdays": {},
    "guild_birthdays": {},
    "birthday_board_posts": {},
    "birthday_board_themes": {},
    "reminders": [],
    "suggestions": [],
    "reaction_roles": {},
    "sticky_messages": {},
    "link_preview_configs": {},
    "raid_defense_configs": {},
    "relay_novels": {},
    "lottery_state": {
        "round": 1,
        "jackpot": 1000,
        "pool": 0,
        "tickets": [],
        "announce_channels": {},
        "last_draw": None,
        "history": [],
    },
    "ticket_configs": {},
    "tickets": {},
    "forum_boards": {},
    "forum_posts": {},
    "life_users": {},
    "guild_farms": {},
    "other_life_users": {},
    "temp_voice_configs": {},
    "guild_events": {},
    "welcome_configs": {},
    "countdown_timers": {},
}


# ==========================================
# 마이세카이 (나만의 미니 룸 & 가구 꾸미기) 카탈로그
# ==========================================
MY_SEKAI_THEMES = {
    "default": {"name": "🌌 기본 빈 세카이", "cost": 0, "bonus": 0, "desc": "조용한 빛과 조각들이 떠다니는 기본 세카이 공간"},
    "classroom": {"name": "🏫 교실 세카이 (Leo/need)", "cost": 500, "bonus": 10, "desc": "노을빛이 비치는 따뜻한 방과 후 옥상과 교실"},
    "stage": {"name": "✨ 스테이지 세카이 (MORE MORE JUMP!)", "cost": 500, "bonus": 10, "desc": "수많은 펜라이트와 반짝이는 아이돌 메인 스테이지"},
    "street": {"name": "🎧 스트리트 세카이 (Vivid BAD SQUAD)", "cost": 500, "bonus": 10, "desc": "그래피티와 네온사인이 빛나는 골목길 카페 Weekend Garage"},
    "wonderland": {"name": "🎡 원더랜드 세카이 (원더랜즈×쇼타임)", "cost": 500, "bonus": 10, "desc": "풍선과 회전목마, 웃음이 끊이지 않는 환상의 테마파크"},
    "empty": {"name": "🌙 아무도 없는 세카이 (25시, 나이트 코드에서.)", "cost": 500, "bonus": 10, "desc": "끝없는 수면과 어스름한 기둥이 서 있는 고요한 공간"},
}

MY_SEKAI_FURNITURE = {
    "miku_plush": {"name": "🧸 미쿠 특대형 봉제인형", "emoji": "🧸", "cost": 300, "bonus": 6, "desc": "폭신폭신한 대파를 든 하츠네 미쿠 인형"},
    "kanade_ramen": {"name": "🍜 카나데의 심야 컵라면 진열장", "emoji": "🍜", "cost": 350, "bonus": 7, "desc": "작곡할 때 언제든 꺼내 먹는 25시 필수 보급품"},
    "tsukasa_pegasus": {"name": "🦄 츠카사의 페가수스 목마", "emoji": "🦄", "cost": 400, "bonus": 9, "desc": "미래의 스타가 타는 화려한 골드 목마"},
    "saki_synth": {"name": "🎹 사키의 별빛 신디사이저", "emoji": "🎹", "cost": 450, "bonus": 10, "desc": "밤하늘 별자리 스티커가 붙은 키보드"},
    "airi_tea": {"name": "🍵 아이리의 복숭아 티타임 테이블", "emoji": "🍵", "cost": 450, "bonus": 10, "desc": "달콤한 화과자와 홍차가 놓인 휴식 공간"},
    "toya_coffee": {"name": "☕ 토우야의 핸드드립 커피 바", "emoji": "☕", "cost": 550, "bonus": 12, "desc": "은은한 원두 향기가 방 안을 채우는 미니 바"},
    "ena_easel": {"name": "🎨 에나의 야간 아틀리에 이젤", "emoji": "🎨", "cost": 600, "bonus": 14, "desc": "새벽 감성이 담긴 캔버스와 물감 세트"},
    "rui_drone": {"name": "🤖 루이의 네네로보 & 조명 쇼케이스", "emoji": "🤖", "cost": 800, "bonus": 18, "desc": "방 안을 화려한 레이저와 홀로그램으로 수놓는 발명품"},
    "sekai_jukebox": {"name": "💿 세카이 마스터 주크박스", "emoji": "💿", "cost": 1000, "bonus": 22, "desc": "모든 세카이의 명곡 레코드가 흘러나오는 최고급 오디오"},
    "crystal_tree": {"name": "💎 환상의 세카이 크리스탈 나무", "emoji": "💎", "cost": 1500, "bonus": 32, "desc": "영롱한 크리스탈 열매가 매일 맺히는 전설의 오브제"},
}


def get_card_power(card: dict) -> int:
    """보유 카드의 성급, 레벨, 각성 여부, 마스터 랭크(0~5)를 바탕으로 정확한 종합력(전투력)을 계산합니다."""
    if not isinstance(card, dict):
        return 0
    raw_star = card.get("star_num") if card.get("star_num") is not None else card.get("rarity")
    star_num = _safe_card_int(raw_star, 3)
    cur_lvl = max(1, _safe_card_int(card.get("level"), 1))
    base_p = 3000 if star_num <= 1 else 7500 if star_num == 2 else 18000 if star_num == 3 else 32000
    p_per_lvl = 150 if star_num <= 1 else 350 if star_num == 2 else 750 if star_num == 3 else 1200
    raw_pwr = base_p + (cur_lvl - 1) * p_per_lvl + (3000 if card.get("awakened") else 0)
    mr = max(0, min(5, _safe_card_int(card.get("master_rank"), 0)))
    if mr > 0:
        raw_pwr = int(raw_pwr * (1.0 + 0.08 * mr))
    return raw_pwr


def get_card_max_level(card: dict) -> int:
    raw_star = (card.get("star_num") if card.get("star_num") is not None else card.get("rarity")) if isinstance(card, dict) else 3
    star_num = _safe_card_int(raw_star, 3)
    return 20 if star_num <= 1 else 30 if star_num == 2 else 40 if star_num == 3 else 50


def ensure_my_sekai(profile: dict) -> dict:
    """유저 프로필 내 마이세카이(my_sekai) 하우징 구조 무결성 보장"""
    ms = profile.get("my_sekai")
    if not isinstance(ms, dict):
        ms = {
            "theme": "default",
            "owned_themes": ["default"],
            "furniture": [],
            "greeting": "나만의 아늑한 마이세카이에 오신 것을 환영합니다! ✨"
        }
        profile["my_sekai"] = ms
    else:
        ms.setdefault("theme", "default")
        if ms["theme"] not in MY_SEKAI_THEMES:
            ms["theme"] = "default"
        if not isinstance(ms.get("owned_themes"), list):
            ms["owned_themes"] = ["default"]
        if "default" not in ms["owned_themes"]:
            ms["owned_themes"].insert(0, "default")
        if not isinstance(ms.get("furniture"), list):
            ms["furniture"] = []
        ms["furniture"] = [f for f in ms["furniture"] if f in MY_SEKAI_FURNITURE]
        ms.setdefault("greeting", "나만의 아늑한 마이세카이에 오신 것을 환영합니다! ✨")
    return ms


def get_my_sekai_daily_bonus(profile: dict) -> int:
    """마이세카이 장착 테마 + 보유 가구 패시브 일일 출석 크리스탈 보너스 합산"""
    ms = ensure_my_sekai(profile)
    theme_key = ms.get("theme", "default")
    theme_bonus = MY_SEKAI_THEMES.get(theme_key, {}).get("bonus", 0)
    furn_bonus = sum(MY_SEKAI_FURNITURE.get(fid, {}).get("bonus", 0) for fid in ms.get("furniture", []))
    return theme_bonus + furn_bonus


PLAYLIST_PLATFORMS = OrderedDict([
    ("YouTube", {"label": "📺 유튜브 (YouTube)", "short": "YouTube", "emoji": "📺", "color": (255, 0, 51)}),
    ("Spotify", {"label": "🟢 스포티파이 (Spotify)", "short": "Spotify", "emoji": "🟢", "color": (29, 185, 84)}),
    ("SoundCloud", {"label": "☁️ 사운드클라우드 (SoundCloud)", "short": "SoundCloud", "emoji": "☁️", "color": (255, 85, 0)}),
])


def build_platform_search_urls(title: str, artist: str = "") -> dict:
    """곡 제목과 아티스트로 유튜브, 스포티파이, 사운드클라우드 3사 검색/바로가기 URL을 생성합니다."""
    clean_title = (title or "음악").strip()
    clean_artist = (artist or "").strip()
    if clean_artist in ("-", "알 수 없는 아티스트", "직접 입력"):
        clean_artist = ""
    full_q = f"{clean_title} {clean_artist}".strip()
    q_plus = urllib.parse.quote_plus(full_q)
    q_path = urllib.parse.quote(full_q)
    return {
        "yt_url": f"https://www.youtube.com/results?search_query={q_plus}",
        "sp_url": f"https://open.spotify.com/search/{q_path}",
        "sc_url": f"https://soundcloud.com/search?q={q_plus}",
    }


def normalize_playlist_track(trk: dict) -> dict:
    """플레이리스트 개별 트랙 데이터 무결성 및 3대 플랫폼 링크 보장"""
    if not isinstance(trk, dict):
        trk = {}
    title = str(trk.get("title") or "제목 없음").strip()[:100]
    artist = str(trk.get("artist") or "아티스트 미지정").strip()[:80]
    plat = str(trk.get("platform") or "YouTube").strip()
    if plat not in PLAYLIST_PLATFORMS:
        if "spotify" in plat.lower():
            plat = "Spotify"
        elif "soundcloud" in plat.lower():
            plat = "SoundCloud"
        else:
            plat = "YouTube"

    search_urls = build_platform_search_urls(title, artist)
    raw_url = str(trk.get("url") or "").strip()
    yt_url = str(trk.get("yt_url") or "").strip() or (raw_url if ("youtube.com" in raw_url or "youtu.be" in raw_url) else search_urls["yt_url"])
    sp_url = str(trk.get("sp_url") or "").strip() or (raw_url if "spotify.com" in raw_url else search_urls["sp_url"])
    sc_url = str(trk.get("sc_url") or "").strip() or (raw_url if "soundcloud.com" in raw_url else search_urls["sc_url"])

    if not raw_url.startswith("http"):
        raw_url = yt_url if plat == "YouTube" else (sp_url if plat == "Spotify" else sc_url)

    dur_int = 0
    raw_dur = trk.get("duration")
    if raw_dur is not None and raw_dur != "":
        try:
            parsed_dur = int(round(float(raw_dur)))
            if parsed_dur > 0:
                dur_int = parsed_dur
        except (TypeError, ValueError):
            dur_int = 0

    norm_out = {
        "id": str(trk.get("id") or f"trk_{int(time.time())}_{random.randint(100, 999)}"),
        "title": title,
        "artist": artist,
        "platform": plat,
        "url": raw_url,
        "yt_url": yt_url,
        "sp_url": sp_url,
        "sc_url": sc_url,
        "image": trk.get("image"),
        "memo": str(trk.get("memo") or "").strip()[:100],
        "added_at": str(trk.get("added_at") or get_now_datetime_str()),
    }
    if dur_int > 0:
        norm_out["duration"] = dur_int
    return norm_out


def ensure_user_playlists(profile: dict, user_name: str = "") -> list:
    """유저 프로필 내 커스텀 플레이리스트(playlists) 목록의 무결성을 보장합니다."""
    pls = profile.get("playlists")
    today_s = get_today_str()
    if not isinstance(pls, list) or len(pls) == 0:
        default_pl = {
            "id": "pl_default",
            "name": "나만의 대표 플레이리스트",
            "desc": "좋아하는 유튜브·스포티파이·사운드클라우드 곡들을 모아둔 리스트입니다 ✨",
            "emoji": "🎧",
            "platform": "YouTube",
            "tracks": [],
            "likes": [],
            "share_count": 0,
            "created_at": today_s,
            "updated_at": today_s,
        }
        profile["playlists"] = [default_pl]
        return profile["playlists"]

    normalized_list = []
    for idx, pl in enumerate(pls):
        if not isinstance(pl, dict):
            continue
        plat = str(pl.get("platform") or "YouTube")
        if plat not in PLAYLIST_PLATFORMS:
            plat = "YouTube"
        raw_tracks = pl.get("tracks") if isinstance(pl.get("tracks"), list) else []
        norm_tracks = [normalize_playlist_track(t) for t in raw_tracks if isinstance(t, dict)]
        likes = pl.get("likes") if isinstance(pl.get("likes"), list) else []
        likes = [str(uid) for uid in likes]
        norm_pl = {
            "id": str(pl.get("id") or f"pl_{idx}_{int(time.time())}"),
            "name": str(pl.get("name") or f"플레이리스트 #{idx + 1}").strip()[:50],
            "desc": str(pl.get("desc") or "나만의 감성 음악 플레이리스트 ✨").strip()[:120],
            "emoji": str(pl.get("emoji") or "🎧").strip()[:10] or "🎧",
            "platform": plat,
            "tracks": norm_tracks,
            "likes": likes,
            "share_count": int(pl.get("share_count", 0)),
            "created_at": str(pl.get("created_at") or today_s),
            "updated_at": str(pl.get("updated_at") or today_s),
        }
        normalized_list.append(norm_pl)

    if not normalized_list:
        return ensure_user_playlists({"playlists": []}, user_name)

    profile["playlists"] = normalized_list
    return profile["playlists"]


def get_default_user_profile(user_name: str = "") -> dict:
    today_s = get_today_str()
    return {
        "liked_music": [],
        "playlists": [
            {
                "id": "pl_default",
                "name": "나만의 대표 플레이리스트",
                "desc": "좋아하는 유튜브·스포티파이·사운드클라우드 곡들을 모아둔 리스트입니다 ✨",
                "emoji": "🎧",
                "platform": "YouTube",
                "tracks": [],
                "likes": [],
                "share_count": 0,
                "created_at": today_s,
                "updated_at": today_s,
            }
        ],
        "oshi": None,
        "deck": [],
        "secret_ddays": {},
        "partner_id": None,
        "crystals": 0,  # 출석체크 및 중복 카드 변환으로 획득, 카드 교환(100) 및 파트너 선물(50)에 사용
        "my_sekai": {
            "theme": "default",
            "owned_themes": ["default"],
            "furniture": [],
            "greeting": "나만의 아늑한 마이세카이에 오신 것을 환영합니다! ✨"
        },
        "attendance": {
            "total_days": 0,
            "streak": 0,
            "max_streak": 0,
            "last_date": "",
            "user_name": user_name,
            "last_guild_name": ""
        },
        "todo": {
            "date": today_s,
            "tasks": [],
            "history": {}
        }
    }


def ensure_user_profile(data: dict, u_key: str | int, user_name: str = "") -> dict:
    """
    어느 기능(출석, 음악 하트, 플레이리스트, 가챠, 비밀디데이 등)에서 유저 프로필에 접근하든
    필수 키(attendance, crystals, todo, my_sekai, playlists 등)가 절대 누락되지 않도록 무결성을 보장합니다.
    """
    u_str = str(u_key)
    profiles = data.get("user_profiles")
    if not isinstance(profiles, dict):
        profiles = coerce_dict_like(profiles)
        data["user_profiles"] = profiles
    if u_str not in profiles or not isinstance(profiles[u_str], dict):
        profiles[u_str] = get_default_user_profile(user_name)
        return profiles[u_str]

    p_val = profiles[u_str]
    if not isinstance(p_val.get("liked_music"), list):
        p_val["liked_music"] = []
    p_val.setdefault("oshi", None)
    if not isinstance(p_val.get("deck"), list):
        p_val["deck"] = []
    p_val.setdefault("partner_id", None)
    p_val.setdefault("crystals", 0)
    if not isinstance(p_val.get("secret_ddays"), dict):
        p_val["secret_ddays"] = coerce_dict_like(p_val.get("secret_ddays"))
    if "equipped_costumes" in p_val and not isinstance(p_val.get("equipped_costumes"), dict):
        p_val["equipped_costumes"] = coerce_dict_like(p_val.get("equipped_costumes"))
    if "equipped_costume_variants" in p_val and not isinstance(p_val.get("equipped_costume_variants"), dict):
        p_val["equipped_costume_variants"] = coerce_dict_like(p_val.get("equipped_costume_variants"))
    if "purchased_costumes" in p_val and not isinstance(p_val.get("purchased_costumes"), dict):
        p_val["purchased_costumes"] = coerce_dict_like(p_val.get("purchased_costumes"))
    ensure_my_sekai(p_val)
    ensure_user_playlists(p_val, user_name)

    if not isinstance(p_val.get("attendance"), dict):
        p_val["attendance"] = {
            "total_days": 0,
            "streak": 0,
            "max_streak": 0,
            "last_date": "",
            "user_name": user_name,
            "last_guild_name": ""
        }
    else:
        p_val["attendance"].setdefault("total_days", 0)
        p_val["attendance"].setdefault("streak", 0)
        p_val["attendance"].setdefault("max_streak", 0)
        p_val["attendance"].setdefault("last_date", "")
        p_val["attendance"].setdefault("user_name", user_name)
        p_val["attendance"].setdefault("last_guild_name", "")
        if user_name:
            p_val["attendance"]["user_name"] = user_name

    today_str = get_today_str()
    if not isinstance(p_val.get("todo"), dict):
        p_val["todo"] = {"date": today_str, "tasks": [], "history": {}}
    else:
        p_val["todo"].setdefault("date", today_str)
        if not isinstance(p_val["todo"].get("tasks"), list):
            p_val["todo"]["tasks"] = []
        if not isinstance(p_val["todo"].get("history"), dict):
            p_val["todo"]["history"] = coerce_dict_like(p_val["todo"].get("history"))
    if "hardcore_study_stats" in p_val and not isinstance(p_val.get("hardcore_study_stats"), dict):
        p_val["hardcore_study_stats"] = coerce_dict_like(p_val.get("hardcore_study_stats"))

    return p_val


DEFAULT_HOME_SHORTCUTS: list[str] = ["att", "prof", "p10", "fish", "rank"]


def get_user_home_shortcuts(
    data: dict,
    u_key: str | int,
    valid_keys: set[str] | None = None,
) -> list[str]:
    """유저의 /설정 홈 단축바 즐겨찾기(최대 5개)를 반환합니다. 미설정 시 기본 5종을 반환합니다."""
    profiles = as_dict(data.get("user_profiles"))
    prof = profiles.get(str(u_key))
    if isinstance(prof, dict) and prof.get("home_shortcuts_disabled"):
        return []
    raw = prof.get("home_shortcuts") if isinstance(prof, dict) else None
    if not isinstance(raw, list) or not raw:
        return list(DEFAULT_HOME_SHORTCUTS)
    cleaned: list[str] = []
    for k in raw:
        ks = str(k or "").strip()
        if not ks or ks in cleaned:
            continue
        if valid_keys is not None and ks not in valid_keys:
            continue
        cleaned.append(ks)
        if len(cleaned) >= 5:
            break
    return cleaned if cleaned else list(DEFAULT_HOME_SHORTCUTS)


def set_user_home_shortcuts(
    data: dict,
    u_key: str | int,
    keys: list[str],
    *,
    user_name: str = "",
    valid_keys: set[str] | None = None,
) -> list[str]:
    """유저의 /설정 홈 단축바 즐겨찾기(최대 5개)를 저장합니다. 빈 리스트면 기본값으로 복원합니다."""
    prof = ensure_user_profile(data, u_key, user_name)
    cleaned: list[str] = []
    for k in keys or []:
        ks = str(k or "").strip()
        if not ks or ks in cleaned:
            continue
        if valid_keys is not None and ks not in valid_keys:
            continue
        cleaned.append(ks)
        if len(cleaned) >= 5:
            break
    prof.pop("home_shortcuts_disabled", None)
    if not cleaned:
        prof.pop("home_shortcuts", None)
        return list(DEFAULT_HOME_SHORTCUTS)
    prof["home_shortcuts"] = cleaned
    return cleaned


def get_partner_pair_key(u1_id: int | str, u2_id: int | str) -> str:
    s1, s2 = str(u1_id), str(u2_id)
    return f"{min(s1, s2)}_{max(s1, s2)}"


_FIREBASE_OAUTH_LOCK = threading.Lock()
_FIREBASE_OAUTH_TOKEN: str = ""
_FIREBASE_OAUTH_EXPIRY: float = 0.0
_FIREBASE_SA_CACHE: dict | None = None
_FIREBASE_SA_LOADED: bool = False
_FIREBASE_OAUTH_SCOPES = (
    "https://www.googleapis.com/auth/userinfo.email "
    "https://www.googleapis.com/auth/firebase.database"
)
_SHA256_DER_PREFIX = bytes.fromhex("3031300d060960864801650304020105000420")


def _der_read_tlv(data: bytes, offset: int) -> tuple[int, bytes, int]:
    """최소 ASN.1 DER TLV(Tag-Length-Value) 리더."""
    if offset >= len(data):
        raise ValueError("Unexpected end of DER data")
    tag = data[offset]
    offset += 1
    length = data[offset]
    offset += 1
    if length & 0x80:
        n_bytes = length & 0x7F
        length = int.from_bytes(data[offset:offset + n_bytes], "big")
        offset += n_bytes
    value = data[offset:offset + length]
    return tag, value, offset + length


def _parse_rsa_private_key_pem(pem_text: str) -> tuple[int, int]:
    """PKCS#8(Google 서비스 계정 기본) 또는 PKCS#1 PEM에서 RSA (n, d) 추출."""
    lines = [
        ln.strip()
        for ln in pem_text.strip().splitlines()
        if ln.strip() and not ln.strip().startswith("-----")
    ]
    der = base64.b64decode("".join(lines))
    tag, seq, _ = _der_read_tlv(der, 0)
    if tag != 0x30:
        raise ValueError("Invalid DER private key sequence")
    pos = 0
    t1, _, pos = _der_read_tlv(seq, pos)  # version INTEGER
    if t1 != 0x02:
        raise ValueError("Invalid private key version")
    t2, v2, pos = _der_read_tlv(seq, pos)
    if t2 == 0x30:
        # PKCS#8: version, AlgorithmIdentifier(SEQ), privateKey(OCTET STRING)
        t3, pkcs1_der, _ = _der_read_tlv(seq, pos)
        if t3 != 0x04:
            raise ValueError("Invalid PKCS#8 privateKey octet string")
        _, seq, _ = _der_read_tlv(pkcs1_der, 0)
        pos = 0
        _, _, pos = _der_read_tlv(seq, pos)  # PKCS#1 version
        t2, v2, pos = _der_read_tlv(seq, pos)
    if t2 != 0x02:
        raise ValueError("Invalid RSA modulus")
    n = int.from_bytes(v2, "big")
    _, _, pos = _der_read_tlv(seq, pos)  # publicExponent e
    td, vd, _ = _der_read_tlv(seq, pos)  # privateExponent d
    if td != 0x02:
        raise ValueError("Invalid RSA private exponent")
    d = int.from_bytes(vd, "big")
    return n, d


def _rs256_sign_pem(signing_input: bytes, pem_text: str) -> bytes:
    """RFC 8017 RSASSA-PKCS1-v1_5 SHA-256 서명 생성 (외부 패키지 불필요)."""
    import hashlib
    n, d = _parse_rsa_private_key_pem(pem_text)
    k = (n.bit_length() + 7) // 8
    digest_info = _SHA256_DER_PREFIX + hashlib.sha256(signing_input).digest()
    ps_len = k - len(digest_info) - 3
    if ps_len < 8:
        raise ValueError("RSA key too short for RS256")
    em = b"\x00\x01" + (b"\xff" * ps_len) + b"\x00" + digest_info
    sig_int = pow(int.from_bytes(em, "big"), d, n)
    return sig_int.to_bytes(k, "big")


def _b64url(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _load_firebase_service_account() -> dict | None:
    """FIREBASE_CREDENTIALS(파일 경로 또는 JSON 문자열)에서 서비스 계정 정보를 로드합니다."""
    global _FIREBASE_SA_CACHE, _FIREBASE_SA_LOADED
    if _FIREBASE_SA_LOADED:
        return _FIREBASE_SA_CACHE
    _FIREBASE_SA_LOADED = True
    if not FIREBASE_CREDENTIALS:
        return None
    try:
        if FIREBASE_CREDENTIALS.startswith("{"):
            raw_obj = json.loads(FIREBASE_CREDENTIALS)
        else:
            cred_path = FIREBASE_CREDENTIALS
            if not os.path.isabs(cred_path):
                cred_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), cred_path)
            if not os.path.exists(cred_path):
                print(f"⚠️ Firebase 서비스 계정 파일을 찾을 수 없습니다: {cred_path}", flush=True)
                return None
            with open(cred_path, "r", encoding="utf-8") as f:
                raw_obj = json.load(f)
        if not isinstance(raw_obj, dict):
            return None
        client_email = str(raw_obj.get("client_email") or "").strip()
        private_key = str(raw_obj.get("private_key") or "").strip()
        token_uri = str(raw_obj.get("token_uri") or "https://oauth2.googleapis.com/token").strip()
        if not client_email or not private_key:
            print("⚠️ Firebase 서비스 계정 JSON에 client_email 또는 private_key가 없습니다.", flush=True)
            return None
        _FIREBASE_SA_CACHE = {
            "client_email": client_email,
            "private_key": private_key,
            "token_uri": token_uri,
        }
        return _FIREBASE_SA_CACHE
    except Exception as e:
        print(f"⚠️ Firebase 서비스 계정 JSON 로드 실패: {redact_secrets(str(e))}", flush=True)
        return None


def _get_firebase_oauth_token(force_refresh: bool = False) -> str | None:
    """Google OAuth2 액세스 토큰을 발급/캐시합니다 (만료 2분 전 자동 갱신)."""
    global _FIREBASE_OAUTH_TOKEN, _FIREBASE_OAUTH_EXPIRY
    sa = _load_firebase_service_account()
    if not sa:
        return None
    now = time.time()
    with _FIREBASE_OAUTH_LOCK:
        if not force_refresh and _FIREBASE_OAUTH_TOKEN and now < (_FIREBASE_OAUTH_EXPIRY - 120):
            return _FIREBASE_OAUTH_TOKEN
        try:
            iat = int(now)
            exp = iat + 3600
            header_b64 = _b64url(json.dumps({"alg": "RS256", "typ": "JWT"}, separators=(",", ":")).encode("utf-8"))
            claim_b64 = _b64url(
                json.dumps(
                    {
                        "iss": sa["client_email"],
                        "scope": _FIREBASE_OAUTH_SCOPES,
                        "aud": sa["token_uri"],
                        "iat": iat,
                        "exp": exp,
                    },
                    separators=(",", ":"),
                ).encode("utf-8")
            )
            signing_input = f"{header_b64}.{claim_b64}".encode("ascii")
            sig_b64 = _b64url(_rs256_sign_pem(signing_input, sa["private_key"]))
            assertion = f"{header_b64}.{claim_b64}.{sig_b64}"
            res = requests.post(
                sa["token_uri"],
                data={
                    "grant_type": "urn:ietf:params:oauth:grant-type:jwt-bearer",
                    "assertion": assertion,
                },
                timeout=10,
            )
            if res.status_code == 200:
                body = res.json()
                token = str(body.get("access_token") or "").strip()
                expires_in = int(body.get("expires_in") or 3600)
                if token:
                    _FIREBASE_OAUTH_TOKEN = token
                    _FIREBASE_OAUTH_EXPIRY = now + max(300, expires_in)
                    return _FIREBASE_OAUTH_TOKEN
            print(f"⚠️ Firebase OAuth2 토큰 발급 실패 (HTTP {res.status_code})", flush=True)
        except Exception as e:
            print(f"⚠️ Firebase OAuth2 토큰 발급 오류: {redact_secrets(str(e))}", flush=True)
        return None


def _is_firebase_url_configured() -> bool:
    if not FIREBASE_DB_URL or not FIREBASE_DB_URL.startswith("https://"):
        return False
    if "여기에_" in FIREBASE_DB_URL or "<프로젝트" in FIREBASE_DB_URL:
        return False
    return True


def get_firebase_auth_mode() -> str | None:
    """현재 활성화된 Firebase 인증 방식을 반환합니다 ('서비스 계정' / '시크릿' / '공개 URL' / None)."""
    if not _is_firebase_url_configured() or time.time() < _FIREBASE_DISABLED_UNTIL:
        return None
    if _load_firebase_service_account():
        return "서비스 계정"
    if FIREBASE_SECRET:
        return "시크릿"
    return "공개 URL"


def get_firebase_endpoint():
    if not _is_firebase_url_configured():
        return None
    if time.time() < _FIREBASE_DISABLED_UNTIL:
        return None
    url = f"{FIREBASE_DB_URL}/norosi_bot.json"
    if not _load_firebase_service_account() and FIREBASE_SECRET:
        url += f"?auth={FIREBASE_SECRET}"
    return url


def get_firebase_request_target(force_refresh_token: bool = False) -> tuple[str | None, dict[str, str]]:
    """Firebase REST API 요청용 (url, headers) 튜플을 반환합니다. 서비스 계정 JSON이 있으면 OAuth2 Bearer 헤더를 우선 사용합니다."""
    if not _is_firebase_url_configured():
        return None, {}
    if time.time() < _FIREBASE_DISABLED_UNTIL:
        return None, {}
    base_url = f"{FIREBASE_DB_URL}/norosi_bot.json"
    if _load_firebase_service_account():
        token = _get_firebase_oauth_token(force_refresh=force_refresh_token)
        if token:
            return base_url, {"Authorization": f"Bearer {token}"}
        if FIREBASE_SECRET:
            return f"{base_url}?auth={FIREBASE_SECRET}", {}
        return None, {}
    if FIREBASE_SECRET:
        return f"{base_url}?auth={FIREBASE_SECRET}", {}
    return base_url, {}


def coerce_dict_like(val) -> dict:
    """
    Firebase RTDB의 숫자 인덱스 키 배열 강제 변환(list coercion)에 대응합니다.
    예: {"0": {...}} -> [{...}], {"1": {...}} -> [None, {...}] 형태를 {str(idx): v} dict로 무손실 복구합니다.
    """
    if isinstance(val, dict):
        return val
    if isinstance(val, (list, tuple)):
        return {str(idx): item for idx, item in enumerate(val) if item is not None}
    return {}


def coerce_list_like(val) -> list:
    """
    Firebase RTDB에서 배열이 숫자 키 dict({"0": {...}, "2": {...}})로 강제 변환된 경우
    정수 인덱스 순서를 유지하여 리스트로 무손실 복구합니다.
    """
    if isinstance(val, list):
        return [item for item in val if item is not None]
    if isinstance(val, tuple):
        return [item for item in val if item is not None]
    if isinstance(val, dict):
        items = []
        for k, v in val.items():
            if v is None:
                continue
            try:
                idx = int(k)
            except (TypeError, ValueError):
                idx = 10**9
            items.append((idx, str(k), v))
        items.sort(key=lambda x: (x[0], x[1]))
        return [x[2] for x in items]
    return []


def as_dict(val) -> dict:
    return val if isinstance(val, dict) else {}


def safe_get_dict(root, *keys) -> dict:
    cur = root
    for k in keys:
        if not isinstance(cur, dict):
            return {}
        cur = cur.get(k)
    return cur if isinstance(cur, dict) else {}


def ensure_dict_path(root: dict, *keys) -> dict:
    cur = root
    for k in keys:
        nxt = cur.get(k)
        if not isinstance(nxt, dict):
            nxt = coerce_dict_like(nxt)
            cur[k] = nxt
        cur = nxt
    return cur


def _normalize_guild_user_map(raw_root) -> dict:
    root = coerce_dict_like(raw_root)
    cleaned: dict[str, dict] = {}
    for g_key, g_val in root.items():
        g_map = coerce_dict_like(g_val)
        u_clean: dict[str, dict] = {}
        for u_key, u_val in g_map.items():
            if isinstance(u_val, dict):
                u_clean[str(u_key)] = u_val
        cleaned[str(g_key)] = u_clean
    return cleaned


SERVER_LOG_CATEGORY_KEYS = (
    "mod_admin",
    "channels",
    "messages",
    "members",
    "voice",
    "roles",
    "server",
)

SERVER_LOG_SUB_EVENTS_DEFAULT: dict[str, dict[str, bool]] = {
    "mod_admin": {
        "timeout": True,
        "nickname": True,
        "kick_prune": True,
        "voice_mod": True,
        "automod_action": True,
    },
    "channels": {
        "channel_create": True,
        "channel_delete": True,
        "channel_update": True,
        "threads": True,
        "invites_webhooks": True,
    },
    "messages": {
        "message_delete": True,
        "message_edit": True,
        "bulk_delete": True,
        "message_pin": True,
        "message_poll": True,
    },
    "members": {
        "member_join": True,
        "member_leave": True,
        "member_ban": True,
        "member_roles": True,
        "member_avatar": True,
    },
    "voice": {
        "voice_join": True,
        "voice_leave": True,
        "voice_move": True,
        "voice_stream": True,
        "voice_state": False,
    },
    "roles": {
        "role_create": True,
        "role_delete": True,
        "role_update": True,
        "role_permissions": True,
        "role_position": False,
    },
    "server": {
        "guild_update": True,
        "emojis": True,
        "stickers_sounds": True,
        "scheduled_events": True,
        "integrations_bots": True,
    },
}


def normalize_server_log_config(raw_cfg: Any) -> dict:
    """길드별 실시간 감사 로그(server_logs[guild_id]) 설정을 하위 호환 및 카테고리별 채널·상세설정 스키마로 정규화합니다."""
    cfg = coerce_dict_like(raw_cfg) if isinstance(raw_cfg, dict) else {}
    raw_cid = cfg.get("channel_id")
    if isinstance(raw_cid, int) and raw_cid > 0:
        main_cid: Optional[int] = raw_cid
    elif isinstance(raw_cid, str) and raw_cid.strip().isdigit():
        main_cid = int(raw_cid.strip())
    else:
        main_cid = None

    raw_events = coerce_dict_like(cfg.get("events"))
    events: dict[str, bool] = {}
    for cat_k in SERVER_LOG_CATEGORY_KEYS:
        events[cat_k] = bool(raw_events.get(cat_k, True))

    raw_channels = coerce_dict_like(cfg.get("channels"))
    channels: dict[str, Optional[int]] = {}
    for cat_k in SERVER_LOG_CATEGORY_KEYS:
        c_val = raw_channels.get(cat_k)
        if isinstance(c_val, int) and c_val > 0:
            channels[cat_k] = c_val
        elif isinstance(c_val, str) and c_val.strip().isdigit():
            channels[cat_k] = int(c_val.strip())
        else:
            channels[cat_k] = None

    raw_subs = coerce_dict_like(cfg.get("sub_events"))
    sub_events: dict[str, dict[str, bool]] = {}
    for cat_k, def_sub_map in SERVER_LOG_SUB_EVENTS_DEFAULT.items():
        cat_raw_sub = coerce_dict_like(raw_subs.get(cat_k))
        cat_clean_sub: dict[str, bool] = {}
        for sub_k, def_bool in def_sub_map.items():
            cat_clean_sub[sub_k] = bool(cat_raw_sub.get(sub_k, def_bool))
        sub_events[cat_k] = cat_clean_sub

    cfg["channel_id"] = main_cid
    cfg["enabled"] = bool(cfg.get("enabled", False))
    cfg["events"] = events
    cfg["channels"] = channels
    cfg["sub_events"] = sub_events
    raw_excluded = cfg.get("excluded_channel_ids", [])
    if not isinstance(raw_excluded, (list, tuple, set)):
        raw_excluded = []
    excluded_channel_ids: list[int] = []
    for channel_id in raw_excluded:
        if type(channel_id) is int and channel_id > 0:
            parsed_id = channel_id
        elif isinstance(channel_id, str) and channel_id.strip().isdigit():
            parsed_id = int(channel_id.strip())
        else:
            continue
        if parsed_id not in excluded_channel_ids:
            excluded_channel_ids.append(parsed_id)
    cfg["excluded_channel_ids"] = excluded_channel_ids
    return cfg


GLOBAL_GACHA_BUCKET = "global"


def gacha_bucket_key(_guild_id: Any = None) -> str:
    """프로세카·원신·스타레일 가챠 데이터 및 명예의 전당을 모든 서버 통합 버킷('global')으로 통일합니다."""
    return GLOBAL_GACHA_BUCKET


def _merge_proseka_gacha_user(dst: dict, src: dict) -> dict:
    """여러 서버에 분산된 프로세카 가챠 유저 데이터를 손실 없이 하나로 병합합니다."""
    if not isinstance(dst, dict):
        return copy.deepcopy(src) if isinstance(src, dict) else {}
    if not isinstance(src, dict):
        return dst

    dst_cards = ensure_dict_path(dst, "cards")
    for cid_str, sc in coerce_dict_like(src.get("cards")).items():
        if not isinstance(sc, dict):
            continue
        k = str(cid_str)
        if k not in dst_cards or not isinstance(dst_cards.get(k), dict):
            dst_cards[k] = copy.deepcopy(sc)
            dst_cards[k].setdefault("locked", False)
        else:
            dc = dst_cards[k]
            dc["count"] = max(1, _safe_card_int(dc.get("count"), 1)) + max(1, _safe_card_int(sc.get("count"), 1))
            dc["level"] = max(_safe_card_int(dc.get("level"), 1), _safe_card_int(sc.get("level"), 1))
            dc["master_rank"] = max(_safe_card_int(dc.get("master_rank"), 0), _safe_card_int(sc.get("master_rank"), 0))
            if "skill_level" in dc or "skill_level" in sc:
                dc["skill_level"] = max(_safe_card_int(dc.get("skill_level"), 1), _safe_card_int(sc.get("skill_level"), 1))
            dc["awakened"] = bool(dc.get("awakened")) or bool(sc.get("awakened"))
            dc["locked"] = bool(dc.get("locked")) or bool(sc.get("locked"))
            dc["is_limited"] = bool(dc.get("is_limited")) or bool(sc.get("is_limited"))
            f1 = str(dc.get("first_obtained_at") or "")
            f2 = str(sc.get("first_obtained_at") or "")
            if f2 and (not f1 or f2 < f1):
                dc["first_obtained_at"] = f2
            l1 = str(dc.get("last_obtained_at") or "")
            l2 = str(sc.get("last_obtained_at") or "")
            if l2 and (not l1 or l2 > l1):
                dc["last_obtained_at"] = l2
            for mk, mv in sc.items():
                if mk not in dc or dc[mk] in (None, "", []):
                    dc[mk] = copy.deepcopy(mv)

    sum_int_keys = (
        "total_pulls", "gacha_badges", "converted_duplicates", "star4_pulls",
        "player_rank_exp", "wish_pieces", "wish_jewels",
    )
    max_int_keys = (
        "gacha_bonus_gauge", "gacha_ceiling_count", "starter_grant_count",
    )
    bool_or_keys = ("starter_granted", "registered")
    max_str_keys = ("last_bday_free_date", "last_destiny_date")

    for k in sum_int_keys:
        if k in dst or k in src:
            dst[k] = _safe_card_int(dst.get(k), 0) + _safe_card_int(src.get(k), 0)
    for k in max_int_keys:
        if k in dst or k in src:
            dst[k] = max(_safe_card_int(dst.get(k), 0), _safe_card_int(src.get(k), 0))
    for k in bool_or_keys:
        if k in dst or k in src:
            dst[k] = bool(dst.get(k)) or bool(src.get(k))
    for k in max_str_keys:
        s1 = str(dst.get(k) or "")
        s2 = str(src.get(k) or "")
        if s2 > s1:
            dst[k] = s2

    # 3D 의상·라이브·캐릭터 랭크 기록 병합
    for cmap_k in ("equipped_costumes", "equipped_costume_variants"):
        s_map = coerce_dict_like(src.get(cmap_k))
        if s_map:
            d_map = ensure_dict_path(dst, cmap_k)
            for ck, cv in s_map.items():
                if ck not in d_map or not d_map[ck]:
                    d_map[ck] = copy.deepcopy(cv)

    s_pur = coerce_dict_like(src.get("purchased_costumes"))
    if s_pur:
        d_pur = ensure_dict_path(dst, "purchased_costumes")
        for ck, cv in s_pur.items():
            cur_list = list(d_pur.get(ck)) if isinstance(d_pur.get(ck), list) else []
            add_list = list(cv) if isinstance(cv, list) else []
            for item in add_list:
                if item not in cur_list:
                    cur_list.append(item)
            d_pur[ck] = cur_list

    s_plays = coerce_dict_like(src.get("char_live_plays"))
    if s_plays:
        d_plays = ensure_dict_path(dst, "char_live_plays")
        for ck, cv in s_plays.items():
            d_plays[ck] = _safe_card_int(d_plays.get(ck), 0) + _safe_card_int(cv, 0)

    s_rank_cl = coerce_dict_like(src.get("char_rank_claimed"))
    if s_rank_cl:
        d_rank_cl = ensure_dict_path(dst, "char_rank_claimed")
        for ck, cv in s_rank_cl.items():
            dv = d_rank_cl.get(ck)
            if isinstance(cv, list):
                merged_l = list(dv) if isinstance(dv, list) else []
                for x in cv:
                    if x not in merged_l:
                        merged_l.append(x)
                d_rank_cl[ck] = merged_l
            else:
                d_rank_cl[ck] = max(_safe_card_int(dv, 0), _safe_card_int(cv, 0))

    if not dst.get("deck") and isinstance(src.get("deck"), list) and src["deck"]:
        dst["deck"] = copy.deepcopy(src["deck"])
    if not dst.get("equipped_rank_flags") and src.get("equipped_rank_flags"):
        dst["equipped_rank_flags"] = copy.deepcopy(src["equipped_rank_flags"])

    # 기타 미지정 키 보존
    handled = set(sum_int_keys) | set(max_int_keys) | set(bool_or_keys) | set(max_str_keys) | {
        "cards", "equipped_costumes", "equipped_costume_variants", "purchased_costumes",
        "char_live_plays", "char_rank_claimed", "deck", "equipped_rank_flags",
    }
    for k, v in src.items():
        if k not in handled and (k not in dst or dst[k] in (None, "", [], {})):
            dst[k] = copy.deepcopy(v)
    return dst


def _merge_hoyoverse_gacha_user(dst: dict, src: dict, is_hsr: bool = False) -> dict:
    """여러 서버에 분산된 원신/스타레일 가챠 유저 데이터를 손실 없이 하나로 병합합니다."""
    if not isinstance(dst, dict):
        return copy.deepcopy(src) if isinstance(src, dict) else {}
    if not isinstance(src, dict):
        return dst

    dst_items = ensure_dict_path(dst, "items")
    for item_k, si in coerce_dict_like(src.get("items")).items():
        if not isinstance(si, dict):
            continue
        k = str(item_k)
        if k not in dst_items or not isinstance(dst_items.get(k), dict):
            dst_items[k] = copy.deepcopy(si)
            dst_items[k].setdefault("locked", False)
        else:
            di = dst_items[k]
            di["count"] = max(1, _safe_card_int(di.get("count"), 1)) + max(1, _safe_card_int(si.get("count"), 1))
            di["level"] = max(_safe_card_int(di.get("level"), 1), _safe_card_int(si.get("level"), 1))
            di["rank"] = max(_safe_card_int(di.get("rank"), 3), _safe_card_int(si.get("rank"), 3))
            di["locked"] = bool(di.get("locked")) or bool(si.get("locked"))
            for mk, mv in si.items():
                if mk not in di or di[mk] in (None, "", []):
                    di[mk] = copy.deepcopy(mv)

    if is_hsr:
        sum_int_keys = (
            "total_pulls", "relic_pulls", "standard_total_pulls",
            "starlight", "embers", "herta_progress",
            "special_pass", "standard_pass", "traveler_guide",
        )
        max_int_keys = (
            "pity_char", "pity_4_char", "pity_lc", "pity_4_lc",
            "pity_relic", "pity_4_relic", "pity_standard", "pity_4_standard",
        )
        bool_or_keys = (
            "guaranteed_char", "guaranteed_4_char", "guaranteed_lc", "guaranteed_4_lc",
            "guaranteed_relic", "standard_300_claimed",
        )
        # 헤르타 채권 초기 환영 지급분(4장) 중복 가산 방지하면서 추가 획득분은 보존
        d_hb = _safe_card_int(dst.get("herta_bond"), 0)
        s_hb = _safe_card_int(src.get("herta_bond"), 0)
        if "herta_bond" in dst or "herta_bond" in src:
            dst["herta_bond"] = max(d_hb, s_hb) + max(0, min(d_hb, s_hb) - 4)
    else:
        sum_int_keys = (
            "total_pulls", "artifact_pulls",
            "starglitter", "stardust", "intertwined_fate", "acquaint_fate", "hero_wit",
        )
        max_int_keys = (
            "pity_char", "pity_4_char", "pity_weapon", "pity_4_weapon", "fate_point",
            "pity_artifact", "pity_4_artifact", "pity_standard", "pity_4_standard", "loss_streak",
        )
        bool_or_keys = (
            "guaranteed_char", "guaranteed_4_char", "guaranteed_weapon", "guaranteed_4_weapon",
            "guaranteed_artifact",
        )

    for k in sum_int_keys:
        if k in dst or k in src:
            dst[k] = _safe_card_int(dst.get(k), 0) + _safe_card_int(src.get(k), 0)
    for k in max_int_keys:
        if k in dst or k in src:
            dst[k] = max(_safe_card_int(dst.get(k), 0), _safe_card_int(src.get(k), 0))
    for k in bool_or_keys:
        if k in dst or k in src:
            dst[k] = bool(dst.get(k)) or bool(src.get(k))

    s_shop = coerce_dict_like(src.get("shop_monthly"))
    if s_shop:
        d_shop = ensure_dict_path(dst, "shop_monthly")
        for m_k, m_val in s_shop.items():
            if isinstance(m_val, dict):
                dm = ensure_dict_path(d_shop, str(m_k))
                for ik, iv in m_val.items():
                    dm[str(ik)] = max(_safe_card_int(dm.get(str(ik)), 0), _safe_card_int(iv, 0))
            elif m_k not in d_shop:
                d_shop[str(m_k)] = copy.deepcopy(m_val)

    if not dst.get("party") and isinstance(src.get("party"), list) and src["party"]:
        dst["party"] = copy.deepcopy(src["party"])
    for str_k in ("profile_char", "profile_note", "fate_target_id"):
        if not dst.get(str_k) and src.get(str_k):
            dst[str_k] = src[str_k]

    d_hist = dst.get("history") if isinstance(dst.get("history"), list) else []
    s_hist = src.get("history") if isinstance(src.get("history"), list) else []
    if s_hist:
        combined = d_hist + [h for h in s_hist if h not in d_hist]
        dst["history"] = combined[-200:]

    handled = set(sum_int_keys) | set(max_int_keys) | set(bool_or_keys) | {
        "items", "shop_monthly", "party", "profile_char", "profile_note", "fate_target_id", "history", "herta_bond",
    }
    for k, v in src.items():
        if k not in handled and (k not in dst or dst[k] in (None, "", [], {})):
            dst[k] = copy.deepcopy(v)
    return dst


def _unify_gacha_users_map(raw_map: dict, kind: str) -> dict:
    """서버별로 나뉘어 있던 gacha_users/genshin_users/hsr_users를 단일 'global' 버킷으로 멱등 통합합니다."""
    if not isinstance(raw_map, dict) or not raw_map:
        return {}
    legacy_keys = [k for k in raw_map.keys() if str(k) != GLOBAL_GACHA_BUCKET]
    if not legacy_keys:
        g_bucket = raw_map.get(GLOBAL_GACHA_BUCKET)
        return {GLOBAL_GACHA_BUCKET: g_bucket} if isinstance(g_bucket, dict) else {}

    unified: dict[str, dict] = {}
    ordered_keys = ([GLOBAL_GACHA_BUCKET] if GLOBAL_GACHA_BUCKET in raw_map else []) + sorted(legacy_keys)
    for g_key in ordered_keys:
        g_map = raw_map.get(g_key)
        if not isinstance(g_map, dict):
            continue
        for u_key, u_info in g_map.items():
            if not isinstance(u_info, dict):
                continue
            uid_s = str(u_key)
            if uid_s not in unified:
                unified[uid_s] = copy.deepcopy(u_info)
            elif kind == "proseka":
                unified[uid_s] = _merge_proseka_gacha_user(unified[uid_s], u_info)
            else:
                unified[uid_s] = _merge_hoyoverse_gacha_user(unified[uid_s], u_info, is_hsr=(kind == "hsr"))
    return {GLOBAL_GACHA_BUCKET: unified} if unified else {}


def _unify_gacha_hof_map(clean_hof: dict, is_proseka: bool = False) -> dict:
    """서버별로 나뉘어 있던 가챠 명예의 전당을 단일 'global' 버킷으로 멱등 통합합니다."""
    if not isinstance(clean_hof, dict) or not clean_hof:
        return {}
    legacy_keys = [k for k in clean_hof.keys() if str(k) != GLOBAL_GACHA_BUCKET]
    if not legacy_keys:
        gb = clean_hof.get(GLOBAL_GACHA_BUCKET)
        return {GLOBAL_GACHA_BUCKET: gb} if isinstance(gb, dict) else {}

    ordered_keys = ([GLOBAL_GACHA_BUCKET] if GLOBAL_GACHA_BUCKET in clean_hof else []) + sorted(legacy_keys)
    if is_proseka:
        merged_best: dict[str, dict] = {}
        merged_pickup: list = []
        merged_high: list = []
        for g_key in ordered_keys:
            h_val = clean_hof.get(g_key)
            if not isinstance(h_val, dict):
                continue
            for uid_s, rec in coerce_dict_like(h_val.get("user_best_10pull")).items():
                if not isinstance(rec, dict):
                    continue
                cur = merged_best.get(str(uid_s))
                cur_score = (
                    _safe_card_int(cur.get("score"), 0) if isinstance(cur, dict) else -1,
                    _safe_card_int(cur.get("star4_cnt"), 0) if isinstance(cur, dict) else -1,
                )
                new_score = (
                    _safe_card_int(rec.get("score"), 0),
                    _safe_card_int(rec.get("star4_cnt"), 0),
                )
                if cur is None or new_score > cur_score:
                    merged_best[str(uid_s)] = copy.deepcopy(rec)
            for log in (h_val.get("recent_pickup_logs") or []):
                if log not in merged_pickup:
                    merged_pickup.append(copy.deepcopy(log))
            for log in (h_val.get("recent_high_logs") or []):
                if log not in merged_high:
                    merged_high.append(copy.deepcopy(log))
        merged_pickup.sort(key=lambda x: str(x.get("at", "") if isinstance(x, dict) else ""), reverse=True)
        merged_high.sort(key=lambda x: str(x.get("at", "") if isinstance(x, dict) else ""), reverse=True)
        return {
            GLOBAL_GACHA_BUCKET: {
                "user_best_10pull": merged_best,
                "recent_pickup_logs": merged_pickup[:30],
                "recent_high_logs": merged_high[:30],
            }
        }
    else:
        merged_top: list = []
        merged_logs: list = []
        for g_key in ordered_keys:
            h_val = clean_hof.get(g_key)
            if not isinstance(h_val, dict):
                continue
            for rec in (h_val.get("top_records") or []):
                if rec not in merged_top:
                    merged_top.append(copy.deepcopy(rec))
            for log in (h_val.get("recent_5_logs") or []):
                if log not in merged_logs:
                    merged_logs.append(copy.deepcopy(log))
        merged_top.sort(
            key=lambda x: (
                _safe_card_int(x.get("five_cnt"), 0) if isinstance(x, dict) else 0,
                _safe_card_int(x.get("score"), 0) if isinstance(x, dict) else 0,
            ),
            reverse=True,
        )
        merged_logs.sort(key=lambda x: str(x.get("at", "") if isinstance(x, dict) else ""), reverse=True)
        return {
            GLOBAL_GACHA_BUCKET: {
                "top_records": merged_top[:30],
                "recent_5_logs": merged_logs[:30],
            }
        }


def fishing_bucket_key(_guild_id: int | str | None = None) -> str:
    """낚시 데이터도 프로세카/원신/스타레일과 동일하게 전 서버 단일 'global' 버킷을 사용합니다."""
    return GLOBAL_GACHA_BUCKET


def _merge_fishing_user(dst: dict, src: dict) -> dict:
    """여러 서버에 분산되어 있던 낚시 유저 데이터를 손실 없이 하나로 병합합니다."""
    if not isinstance(dst, dict):
        return copy.deepcopy(src) if isinstance(src, dict) else {}
    if not isinstance(src, dict):
        return dst

    # 1) 골드: 초기 기본 지급분(300G) 중복 가산 방지하면서 추가 획득 골드는 모두 합산
    d_gold = _safe_card_int(dst.get("gold"), 0)
    s_gold = _safe_card_int(src.get("gold"), 0)
    if "gold" in dst or "gold" in src:
        dst["gold"] = max(d_gold, s_gold) + max(0, min(d_gold, s_gold) - 300)

    # 2) 누적 횟수 및 경험치 합산
    for sum_k in ("total_catches", "exp", "tournament_wins"):
        if sum_k in dst or sum_k in src:
            dst[sum_k] = _safe_card_int(dst.get(sum_k), 0) + _safe_card_int(src.get(sum_k), 0)

    # 3) 레벨/강화/용량 등 최대치 유지
    for max_k in ("level", "bag_capacity", "tank_capacity", "streak"):
        if max_k in dst or max_k in src:
            dst[max_k] = max(_safe_card_int(dst.get(max_k), 0), _safe_card_int(src.get(max_k), 0))

    # 4) 장비 강화 수치(rod/reel/net) 최대치 병합
    s_enh = coerce_dict_like(src.get("gear_enhance"))
    if s_enh:
        d_enh = ensure_dict_path(dst, "gear_enhance")
        for ek, ev in s_enh.items():
            d_enh[str(ek)] = max(_safe_card_int(d_enh.get(str(ek)), 0), _safe_card_int(ev, 0))

    # 5) 보유 낚싯대·릴·배·뜰채·특수 해금 낚시터·칭호 합집합
    for list_k in ("owned_rods", "owned_reels", "owned_boats", "owned_nets", "unlocked_spots", "titles"):
        s_list = src.get(list_k)
        if isinstance(s_list, list) and s_list:
            d_list = dst.get(list_k) if isinstance(dst.get(list_k), list) else []
            for item in s_list:
                if item and item not in d_list:
                    d_list.append(copy.deepcopy(item))
            dst[list_k] = d_list

    # 6) 미끼 수량 병합 (기본 지렁이 worm 5개 초기 지급분 중복 가산 방지)
    s_baits = coerce_dict_like(src.get("baits"))
    if s_baits:
        d_baits = ensure_dict_path(dst, "baits")
        for bk, bv in s_baits.items():
            bk_s = str(bk)
            dv = _safe_card_int(d_baits.get(bk_s), 0)
            sv = _safe_card_int(bv, 0)
            if bk_s == "worm" and bk_s in d_baits:
                d_baits[bk_s] = max(dv, sv) + max(0, min(dv, sv) - 5)
            else:
                d_baits[bk_s] = dv + sv

    # 7) 어류 도감(pokedex) 병합: 마릿수 합산, 최대/최소 크기·무게 갱신, 변종(variants) 및 금관/최소관 합집합
    s_dex = coerce_dict_like(src.get("pokedex"))
    if s_dex:
        d_dex = ensure_dict_path(dst, "pokedex")
        for fid, s_entry in s_dex.items():
            if not isinstance(s_entry, dict):
                continue
            fid_s = str(fid)
            if fid_s not in d_dex or not isinstance(d_dex.get(fid_s), dict):
                d_dex[fid_s] = copy.deepcopy(s_entry)
            else:
                de = d_dex[fid_s]
                de["count"] = _safe_card_int(de.get("count"), 0) + _safe_card_int(s_entry.get("count"), 0)
                d_max_cm = float(de.get("max_cm", 0.0) or 0.0)
                s_max_cm = float(s_entry.get("max_cm", 0.0) or 0.0)
                if s_max_cm > d_max_cm:
                    de["max_cm"] = s_max_cm
                d_min_cm = float(de.get("min_cm", 0.0) or 0.0)
                s_min_cm = float(s_entry.get("min_cm", 0.0) or 0.0)
                if s_min_cm > 0 and (d_min_cm <= 0 or s_min_cm < d_min_cm):
                    de["min_cm"] = s_min_cm
                d_max_kg = float(de.get("max_kg", 0.0) or 0.0)
                s_max_kg = float(s_entry.get("max_kg", 0.0) or 0.0)
                if s_max_kg > d_max_kg:
                    de["max_kg"] = s_max_kg
                de["max_crown"] = bool(de.get("max_crown")) or bool(s_entry.get("max_crown"))
                de["min_crown"] = bool(de.get("min_crown")) or bool(s_entry.get("min_crown"))
                d_vars = list(de.get("variants")) if isinstance(de.get("variants"), list) else []
                s_vars = list(s_entry.get("variants")) if isinstance(s_entry.get("variants"), list) else []
                for v in s_vars:
                    if v and v not in d_vars:
                        d_vars.append(v)
                if d_vars:
                    de["variants"] = d_vars

    # 8) 가방(bag) & 수족관(tank) 물고기 목록 병합 (uid 기준 중복 방지)
    for inv_k, cap_k, default_cap in (("bag", "bag_capacity", 60), ("tank", "tank_capacity", 10)):
        s_inv = src.get(inv_k)
        if isinstance(s_inv, list) and s_inv:
            d_inv = dst.get(inv_k) if isinstance(dst.get(inv_k), list) else []
            seen_uids = {str(x.get("uid")) for x in d_inv if isinstance(x, dict) and x.get("uid")}
            for item in s_inv:
                if not isinstance(item, dict):
                    continue
                u_val = str(item.get("uid") or "")
                if u_val and u_val in seen_uids:
                    continue
                if u_val:
                    seen_uids.add(u_val)
                d_inv.append(copy.deepcopy(item))
            dst[inv_k] = d_inv
            cur_cap = max(_safe_card_int(dst.get(cap_k), default_cap), default_cap)
            if len(d_inv) > cur_cap:
                dst[cap_k] = len(d_inv)

    # 9) 기타 누락 필드 보존
    for k, v in src.items():
        if k not in dst or dst[k] in (None, "", [], {}):
            dst[k] = copy.deepcopy(v)
    return dst


def _unify_fishing_users_map(raw_map: dict) -> dict:
    """서버별로 나뉘어 있던 fishing_users를 단일 'global' 버킷으로 멱등 통합합니다."""
    if not isinstance(raw_map, dict) or not raw_map:
        return {}
    legacy_keys = [k for k in raw_map.keys() if str(k) != GLOBAL_GACHA_BUCKET]
    if not legacy_keys:
        g_bucket = raw_map.get(GLOBAL_GACHA_BUCKET)
        return {GLOBAL_GACHA_BUCKET: g_bucket} if isinstance(g_bucket, dict) else {}

    unified: dict[str, dict] = {}
    ordered_keys = ([GLOBAL_GACHA_BUCKET] if GLOBAL_GACHA_BUCKET in raw_map else []) + sorted(legacy_keys, key=str)
    for g_key in ordered_keys:
        g_map = raw_map.get(g_key)
        if not isinstance(g_map, dict):
            continue
        for u_key, u_info in g_map.items():
            if not isinstance(u_info, dict):
                continue
            uid_s = str(u_key)
            if uid_s not in unified:
                unified[uid_s] = copy.deepcopy(u_info)
            else:
                unified[uid_s] = _merge_fishing_user(unified[uid_s], u_info)
    return {GLOBAL_GACHA_BUCKET: unified} if unified else {}


def _unify_fishing_records_map(raw_rec: dict) -> dict:
    """서버별로 나뉘어 있던 fishing_records(어종별 최고 크기·무게 기록)를 단일 'global' 버킷으로 멱등 통합합니다."""
    if not isinstance(raw_rec, dict) or not raw_rec:
        return {}
    legacy_keys = [k for k in raw_rec.keys() if str(k) != GLOBAL_GACHA_BUCKET]
    if not legacy_keys:
        g_bucket = raw_rec.get(GLOBAL_GACHA_BUCKET)
        return {GLOBAL_GACHA_BUCKET: g_bucket} if isinstance(g_bucket, dict) else {}

    unified_rec: dict[str, dict] = {}
    ordered_keys = ([GLOBAL_GACHA_BUCKET] if GLOBAL_GACHA_BUCKET in raw_rec else []) + sorted(legacy_keys, key=str)
    for g_key in ordered_keys:
        g_rec = raw_rec.get(g_key)
        if not isinstance(g_rec, dict):
            continue
        for fid, f_obj in g_rec.items():
            if not isinstance(f_obj, dict):
                continue
            fid_s = str(fid)
            if fid_s not in unified_rec or not isinstance(unified_rec.get(fid_s), dict):
                unified_rec[fid_s] = copy.deepcopy(f_obj)
            else:
                dst_f = unified_rec[fid_s]
                for metric_k in ("max_cm", "max_kg"):
                    s_m = f_obj.get(metric_k)
                    d_m = dst_f.get(metric_k)
                    if isinstance(s_m, dict):
                        s_val = float(s_m.get("val", 0.0) or 0.0)
                        d_val = float(d_m.get("val", 0.0) or 0.0) if isinstance(d_m, dict) else -1.0
                        if s_val > d_val:
                            dst_f[metric_k] = copy.deepcopy(s_m)
    return {GLOBAL_GACHA_BUCKET: unified_rec} if unified_rec else {}


def ensure_unified_fishing_in_place(data: dict) -> str:
    """인메모리 dict에 구버전 서버별 fishing_users/fishing_records 키가 남아 있으면 즉시 'global' 버킷으로 병합하고 버킷 키('global')를 반환합니다."""
    if not isinstance(data, dict):
        return GLOBAL_GACHA_BUCKET
    raw_fu = data.get("fishing_users")
    if isinstance(raw_fu, dict):
        if any(str(k) != GLOBAL_GACHA_BUCKET for k in raw_fu.keys()):
            data["fishing_users"] = _unify_fishing_users_map(raw_fu)
    else:
        data["fishing_users"] = {}
    raw_fr = data.get("fishing_records")
    if isinstance(raw_fr, dict) and any(str(k) != GLOBAL_GACHA_BUCKET for k in raw_fr.keys()):
        data["fishing_records"] = _unify_fishing_records_map(raw_fr)
    ensure_dict_path(data, "fishing_users", GLOBAL_GACHA_BUCKET)
    return GLOBAL_GACHA_BUCKET


def normalize_data(data):
    today_str = get_today_str()
    if not isinstance(data, dict):
        return copy.deepcopy(DEFAULT_CONFIG)

    if "settings" not in data or not isinstance(data["settings"], dict):
        coerced_settings = coerce_dict_like(data.get("settings"))
        data["settings"] = coerced_settings if coerced_settings else copy.deepcopy(DEFAULT_CONFIG["settings"])
    for k, v in DEFAULT_CONFIG["settings"].items():
        data["settings"].setdefault(k, copy.deepcopy(v) if isinstance(v, (dict, list)) else v)
    if not isinstance(data["settings"].get("terminal_log_channels"), dict):
        data["settings"]["terminal_log_channels"] = coerce_dict_like(data["settings"].get("terminal_log_channels"))
    if not isinstance(data["settings"].get("owner_console_channels"), dict):
        data["settings"]["owner_console_channels"] = coerce_dict_like(data["settings"].get("owner_console_channels"))
    if not isinstance(data["settings"].get("last_notified_banners"), dict):
        data["settings"]["last_notified_banners"] = coerce_dict_like(data["settings"].get("last_notified_banners"))
    if not isinstance(data["settings"].get("github_webhooks"), dict):
        data["settings"]["github_webhooks"] = coerce_dict_like(data["settings"].get("github_webhooks"))
    if not isinstance(data["settings"].get("emoji_upscale_guilds"), dict):
        data["settings"]["emoji_upscale_guilds"] = coerce_dict_like(data["settings"].get("emoji_upscale_guilds"))
    if not isinstance(data["settings"].get("emoji_upscale_messages"), dict):
        data["settings"]["emoji_upscale_messages"] = coerce_dict_like(data["settings"].get("emoji_upscale_messages"))
    if not isinstance(data["settings"].get("voice_247_guilds"), dict):
        data["settings"]["voice_247_guilds"] = coerce_dict_like(data["settings"].get("voice_247_guilds"))

    if "ddays" not in data or not isinstance(data["ddays"], dict):
        data["ddays"] = coerce_dict_like(data.get("ddays"))
    for name, value in list(data["ddays"].items()):
        if isinstance(value, str):
            data["ddays"][name] = {
                "date": value,
                "repeat": False,
                "start_date": today_str,
                "emoji": "🌠",
                "channel_id": None,
                "category_id": None
            }
        elif isinstance(value, dict):
            value.setdefault("repeat", False)
            value.setdefault("start_date", today_str)
            value.setdefault("emoji", "🌠")
            value.setdefault("channel_id", None)
            value.setdefault("category_id", None)
        else:
            del data["ddays"][name]

    if "music_prefs" not in data or not isinstance(data["music_prefs"], dict):
        coerced_mp = coerce_dict_like(data.get("music_prefs"))
        data["music_prefs"] = coerced_mp if coerced_mp else copy.deepcopy(DEFAULT_CONFIG["music_prefs"])
    for k, v in DEFAULT_CONFIG["music_prefs"].items():
        data["music_prefs"].setdefault(k, copy.deepcopy(v) if isinstance(v, (dict, list)) else v)

    if "music_schedules" not in data or not isinstance(data["music_schedules"], list):
        data["music_schedules"] = []

    if "gacha_pickup" not in data or not isinstance(data["gacha_pickup"], dict):
        coerced_gp = coerce_dict_like(data.get("gacha_pickup"))
        data["gacha_pickup"] = coerced_gp if coerced_gp else copy.deepcopy(DEFAULT_CONFIG["gacha_pickup"])
    for k, v in DEFAULT_CONFIG["gacha_pickup"].items():
        data["gacha_pickup"].setdefault(k, copy.deepcopy(v) if isinstance(v, (dict, list)) else v)

    raw_gacha_users = _normalize_guild_user_map(data.get("gacha_users"))
    data["gacha_users"] = _unify_gacha_users_map(raw_gacha_users, kind="proseka")
    for _g_key, g_map in data["gacha_users"].items():
        for _u_key, u_info in g_map.items():
            cards_map = coerce_dict_like(u_info.get("cards"))
            clean_cards = {}
            for cid_str, c_obj in cards_map.items():
                if isinstance(c_obj, dict):
                    c_obj.setdefault("locked", False)
                    clean_cards[str(cid_str)] = c_obj
            u_info["cards"] = clean_cards
            u_info["total_pulls"] = get_proseka_user_total_pulls(u_info)
            for cmap_k in ("equipped_costumes", "equipped_costume_variants", "purchased_costumes"):
                if cmap_k in u_info and not isinstance(u_info[cmap_k], dict):
                    u_info[cmap_k] = coerce_dict_like(u_info[cmap_k])

    raw_gacha_hof = coerce_dict_like(data.get("gacha_hall_of_fame"))
    clean_gacha_hof = {}
    for g_key, hof_val in raw_gacha_hof.items():
        if isinstance(hof_val, dict):
            hof_val["user_best_10pull"] = coerce_dict_like(hof_val.get("user_best_10pull"))
            if not isinstance(hof_val.get("recent_pickup_logs"), list):
                hof_val["recent_pickup_logs"] = []
            if not isinstance(hof_val.get("recent_high_logs"), list):
                hof_val["recent_high_logs"] = []
            clean_gacha_hof[str(g_key)] = hof_val
    data["gacha_hall_of_fame"] = _unify_gacha_hof_map(clean_gacha_hof, is_proseka=True)

    for p_key in ("genshin_pickup", "hsr_pickup"):
        if p_key not in data or not isinstance(data[p_key], dict):
            coerced_pk = coerce_dict_like(data.get(p_key))
            data[p_key] = coerced_pk if coerced_pk else copy.deepcopy(DEFAULT_CONFIG[p_key])
        for k, v in DEFAULT_CONFIG[p_key].items():
            data[p_key].setdefault(k, copy.deepcopy(v) if isinstance(v, (dict, list)) else v)
        if p_key == "hsr_pickup" and not data[p_key].get("mode"):
            data[p_key]["mode"] = "time_rotation" if (not data[p_key].get("char1") and not data[p_key].get("char2")) else "preset"

    if "fishing_banner" not in data or not isinstance(data["fishing_banner"], dict):
        coerced_fb = coerce_dict_like(data.get("fishing_banner"))
        data["fishing_banner"] = coerced_fb if coerced_fb else copy.deepcopy(DEFAULT_CONFIG["fishing_banner"])
    for k, v in DEFAULT_CONFIG["fishing_banner"].items():
        data["fishing_banner"].setdefault(k, v)
    if data["fishing_banner"].get("mode") not in ("manual", "time_rotation"):
        data["fishing_banner"]["mode"] = "manual"
    if data["fishing_banner"].get("banner_id") not in ("standard", "all_weather", "star_up", "trophy_variant"):
        data["fishing_banner"]["banner_id"] = "standard"

    for u_root_key in ("genshin_users", "hsr_users"):
        u_root = _normalize_guild_user_map(data.get(u_root_key))
        u_root = _unify_gacha_users_map(u_root, kind=("hsr" if u_root_key == "hsr_users" else "genshin"))
        for _g_key, g_map in u_root.items():
            for _u_key, u_info in g_map.items():
                items_map = coerce_dict_like(u_info.get("items"))
                clean_items = {}
                for item_k, item_obj in items_map.items():
                    if isinstance(item_obj, dict):
                        item_obj.setdefault("locked", False)
                        clean_items[str(item_k)] = item_obj
                u_info["items"] = clean_items
                if not isinstance(u_info.get("shop_monthly"), dict):
                    u_info["shop_monthly"] = coerce_dict_like(u_info.get("shop_monthly"))
                if not isinstance(u_info.get("party"), list):
                    u_info["party"] = []
                if not isinstance(u_info.get("history"), list):
                    u_info["history"] = []
        data[u_root_key] = u_root

    for hof_key in ("genshin_hall_of_fame", "hsr_hall_of_fame"):
        raw_hof = coerce_dict_like(data.get(hof_key))
        clean_hof = {}
        for g_key, h_val in raw_hof.items():
            if isinstance(h_val, dict):
                if not isinstance(h_val.get("top_records"), list):
                    h_val["top_records"] = []
                if not isinstance(h_val.get("recent_5_logs"), list):
                    h_val["recent_5_logs"] = []
                clean_hof[str(g_key)] = h_val
        data[hof_key] = _unify_gacha_hof_map(clean_hof, is_proseka=False)

    f_users = _normalize_guild_user_map(data.get("fishing_users"))
    f_users = _unify_fishing_users_map(f_users)
    for _g_key, g_map in f_users.items():
        for _u_key, fu in g_map.items():
            if not isinstance(fu.get("baits"), dict):
                fu["baits"] = coerce_dict_like(fu.get("baits"))
            if not isinstance(fu.get("pokedex"), dict):
                fu["pokedex"] = coerce_dict_like(fu.get("pokedex"))
            if not isinstance(fu.get("bag"), list):
                fu["bag"] = [x for x in coerce_list_like(fu.get("bag")) if isinstance(x, dict)]
            else:
                fu["bag"] = [x for x in fu["bag"] if isinstance(x, dict)]
            if not isinstance(fu.get("tank"), list):
                fu["tank"] = [x for x in coerce_list_like(fu.get("tank")) if isinstance(x, dict)]
            else:
                fu["tank"] = [x for x in fu["tank"] if isinstance(x, dict)]
            if not isinstance(fu.get("owned_rods"), list):
                rods = [str(r) for r in coerce_list_like(fu.get("owned_rods")) if r]
                fu["owned_rods"] = rods if rods else ["bamboo"]
            if not isinstance(fu.get("owned_reels"), list):
                reels = [str(r) for r in coerce_list_like(fu.get("owned_reels")) if r]
                fu["owned_reels"] = reels if reels else ["basic_reel"]
            dq = fu.get("daily_quests")
            if isinstance(dq, dict) and not isinstance(dq.get("items"), list):
                dq["items"] = [q for q in coerce_list_like(dq.get("items")) if isinstance(q, dict)]
    data["fishing_users"] = f_users

    raw_f_rec = coerce_dict_like(data.get("fishing_records"))
    clean_f_rec = {}
    for g_key, g_recs in raw_f_rec.items():
        g_rec_map = coerce_dict_like(g_recs)
        clean_species_map = {}
        for fid, sp_rec in g_rec_map.items():
            if isinstance(sp_rec, dict):
                clean_species_map[str(fid)] = sp_rec
        clean_f_rec[str(g_key)] = clean_species_map
    data["fishing_records"] = _unify_fishing_records_map(clean_f_rec)

    if "user_profiles" not in data or not isinstance(data["user_profiles"], dict):
        data["user_profiles"] = coerce_dict_like(data.get("user_profiles"))
    for u_key in list(data["user_profiles"].keys()):
        if isinstance(data["user_profiles"].get(u_key), dict):
            ensure_user_profile(data, u_key)
        else:
            del data["user_profiles"][u_key]

    raw_partners = coerce_dict_like(data.get("partners"))
    for pk, pv in list(raw_partners.items()):
        if isinstance(pv, dict):
            pv["ddays"] = coerce_dict_like(pv.get("ddays"))
        else:
            del raw_partners[pk]
    data["partners"] = raw_partners
    data["guild_attendance"] = _normalize_guild_user_map(data.get("guild_attendance"))
    data["guild_settings"] = {str(k): v for k, v in coerce_dict_like(data.get("guild_settings")).items() if isinstance(v, dict)}
    data["guild_music_prefs"] = {str(k): v for k, v in coerce_dict_like(data.get("guild_music_prefs")).items() if isinstance(v, dict)}

    raw_logs = coerce_dict_like(data.get("server_logs"))
    clean_logs = {}
    for g_key, g_cfg in raw_logs.items():
        clean_logs[str(g_key)] = normalize_server_log_config(g_cfg)
    data["server_logs"] = clean_logs

    raw_stats = coerce_dict_like(data.get("server_stats"))
    for gk, gs in list(raw_stats.items()):
        if isinstance(gs, dict):
            gs["channel_msgs"] = coerce_dict_like(gs.get("channel_msgs"))
            gs["hourly_msgs"] = coerce_dict_like(gs.get("hourly_msgs"))
            gs["active_users"] = coerce_dict_like(gs.get("active_users"))
            if "excluded_channels" in gs:
                raw_excl = gs.get("excluded_channels")
                if isinstance(raw_excl, (list, tuple, set)):
                    gs["excluded_channels"] = sorted({str(x).strip() for x in raw_excl if str(x).strip().isdigit()})
                else:
                    gs["excluded_channels"] = []
        else:
            del raw_stats[gk]
    data["server_stats"] = raw_stats

    raw_ranks = coerce_dict_like(data.get("activity_ranks"))
    clean_ranks = {}
    for gk, g_rank in raw_ranks.items():
        if not isinstance(g_rank, dict):
            continue
        raw_excl = g_rank.get("excluded_channels")
        if isinstance(raw_excl, (list, tuple, set)):
            excl_list = sorted({str(x).strip() for x in raw_excl if str(x).strip().isdigit()})
        else:
            excl_list = []
        raw_users = coerce_dict_like(g_rank.get("users"))
        clean_users = {}
        for uk, u_row in raw_users.items():
            if not isinstance(u_row, dict):
                continue
            try:
                c_cnt = max(0, int(u_row.get("chat_count", 0) or 0))
            except (TypeError, ValueError):
                c_cnt = 0
            try:
                c_xp = max(0, int(u_row.get("chat_xp", 0) or 0))
            except (TypeError, ValueError):
                c_xp = 0
            try:
                v_sec = max(0, int(u_row.get("voice_seconds", 0) or 0))
            except (TypeError, ValueError):
                v_sec = 0
            clean_users[str(uk)] = {
                "name": str(u_row.get("name") or f"User-{uk}"),
                "chat_count": c_cnt,
                "chat_xp": c_xp,
                "voice_seconds": v_sec,
                "voice_xp": v_sec // 6,
                "last_chat_at": str(u_row.get("last_chat_at") or ""),
                "last_voice_at": str(u_row.get("last_voice_at") or ""),
            }
        clean_ranks[str(gk)] = {
            "excluded_channels": excl_list,
            "users": clean_users,
        }
    data["activity_ranks"] = clean_ranks

    data["birthdays"] = coerce_dict_like(data.get("birthdays"))
    data["guild_birthdays"] = _normalize_guild_user_map(data.get("guild_birthdays"))
    raw_bday_posts = coerce_dict_like(data.get("birthday_board_posts"))
    data["birthday_board_posts"] = {str(k): v for k, v in raw_bday_posts.items() if isinstance(v, dict)}
    raw_bday_themes = coerce_dict_like(data.get("birthday_board_themes"))
    data["birthday_board_themes"] = {str(k): str(v) for k, v in raw_bday_themes.items() if isinstance(v, str) and v}

    if "reminders" not in data or not isinstance(data["reminders"], list):
        data["reminders"] = []

    if "suggestions" not in data or not isinstance(data["suggestions"], list):
        data["suggestions"] = []

    raw_rr = coerce_dict_like(data.get("reaction_roles"))
    data["reaction_roles"] = {str(k): v for k, v in raw_rr.items() if isinstance(v, dict)}
    data["proseka_accounts"] = coerce_dict_like(data.get("proseka_accounts"))

    for map_key in (
        "sticky_messages",
        "link_preview_configs",
        "raid_defense_configs",
        "relay_novels",
        "ticket_configs",
        "tickets",
        "forum_boards",
        "forum_posts",
        "life_users",
        "guild_farms",
        "other_life_users",
        "temp_voice_configs",
        "guild_events",
        "welcome_configs",
        "countdown_timers",
    ):
        raw_map = coerce_dict_like(data.get(map_key))
        data[map_key] = {str(k): v for k, v in raw_map.items() if isinstance(v, dict)}

    lot_raw = coerce_dict_like(data.get("lottery_state"))
    if not lot_raw:
        data["lottery_state"] = copy.deepcopy(DEFAULT_CONFIG["lottery_state"])
    else:
        for k, v in DEFAULT_CONFIG["lottery_state"].items():
            lot_raw.setdefault(k, copy.deepcopy(v) if isinstance(v, (dict, list)) else v)
        if not isinstance(lot_raw.get("tickets"), list):
            lot_raw["tickets"] = [t for t in coerce_list_like(lot_raw.get("tickets")) if isinstance(t, dict)]
        if not isinstance(lot_raw.get("history"), list):
            lot_raw["history"] = [h for h in coerce_list_like(lot_raw.get("history")) if isinstance(h, dict)]
        lot_raw["announce_channels"] = coerce_dict_like(lot_raw.get("announce_channels"))
        data["lottery_state"] = lot_raw

    return data


def _load_local_file_safely():
    candidates = [DATA_FILE] + [f"{DATA_FILE}.bak.{i}" for i in (1, 2, 3)]
    for idx, path in enumerate(candidates):
        if not os.path.exists(path):
            continue
        try:
            with open(path, "r", encoding="utf-8") as f:
                raw = json.load(f)
                if isinstance(raw, dict):
                    if idx > 0:
                        print(f"🛟 [DB 자동 복구] 손상된 기본 DB 대신 백업 파일({os.path.basename(path)})에서 정상 복구했습니다.", flush=True)
                    return normalize_data(raw)
        except Exception as e:
            print(f"⚠️ 로컬 데이터 파일 읽기 오류 ({os.path.basename(path)}): {e}", flush=True)
    return None


_LAST_LOCAL_BAK_TIME: float = 0.0
_LOCAL_BAK_INTERVAL_SEC: float = 600.0
_DISK_IO_LOCK = threading.Lock()


def _rotate_local_data_backup(target_file: Optional[str] = None) -> None:
    """주기적(기본 10분)으로 직전 정상 로컬 DB를 .bak.1~.bak.3 로 롤링 백업합니다. (_DISK_IO_LOCK 내부 호출)"""
    global _LAST_LOCAL_BAK_TIME
    t_file = target_file or DATA_FILE
    now = time.time()
    if (now - _LAST_LOCAL_BAK_TIME) < _LOCAL_BAK_INTERVAL_SEC:
        return
    if not os.path.isfile(t_file) or os.path.getsize(t_file) < 2:
        return
    try:
        for idx in (3, 2):
            src = f"{t_file}.bak.{idx - 1}"
            dst = f"{t_file}.bak.{idx}"
            if os.path.isfile(src):
                os.replace(src, dst)
        bak1 = f"{t_file}.bak.1"
        with open(t_file, "rb") as rf, open(bak1, "wb") as wf:
            wf.write(rf.read())
        try:
            os.chmod(bak1, 0o600)
        except OSError:
            pass
        _LAST_LOCAL_BAK_TIME = now
    except Exception:
        pass


def _write_json_atomic(target_file: str, raw_json: str) -> bool:
    """_DISK_IO_LOCK 보호 아래 고유 임시 파일 + fsync + os.replace로 원자적 로컬 저장을 수행합니다."""
    import tempfile
    tmp_name = None
    target_abs = os.path.abspath(target_file)
    target_dir = os.path.dirname(target_abs) or "."
    with _DISK_IO_LOCK:
        try:
            os.makedirs(target_dir, exist_ok=True)
            _rotate_local_data_backup(target_abs)
            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                dir=target_dir,
                prefix=".norosi_data_",
                suffix=".tmp",
                delete=False,
            ) as f:
                tmp_name = f.name
                f.write(raw_json)
                f.flush()
                try:
                    os.fsync(f.fileno())
                except OSError:
                    pass
            try:
                os.chmod(tmp_name, 0o600)
            except OSError:
                pass
            os.replace(tmp_name, target_abs)
            tmp_name = None
            return True
        except Exception as e:
            print(f"⚠️ 로컬 데이터 파일 저장 오류: {e}", flush=True)
            if tmp_name:
                try:
                    os.unlink(tmp_name)
                except OSError:
                    pass
            return False


def _save_local_file_safely(data: dict):
    try:
        raw_json = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    except Exception as e:
        print(f"⚠️ 로컬 데이터 직렬화 오류: {e}", flush=True)
        return
    _write_json_atomic(DATA_FILE, raw_json)


def _ensure_top_level_schema(data: dict) -> dict:
    """save_data 핫패스용 O(1) 최상위 스키마 보장 (전체 DB 재순회 생략)."""
    if not isinstance(data, dict):
        return normalize_data({})
    for k, default_v in DEFAULT_CONFIG.items():
        if k not in data or type(data[k]) is not type(default_v):
            data[k] = copy.deepcopy(default_v)
    settings = data.get("settings")
    if isinstance(settings, dict):
        for sk, sv in DEFAULT_CONFIG["settings"].items():
            if sk not in settings:
                settings[sk] = copy.deepcopy(sv)
    return data


def _merge_local_and_remote(local_data: dict, remote_data: dict) -> dict:
    """
    Firebase가 비어 있거나 일부 데이터만 있을 때 로컬 ddays_data.json의 디데이·출석·프로필·서버로그 설정이
    절대 증발하지 않도록 병합합니다.
    """
    if not remote_data:
        return normalize_data(copy.deepcopy(local_data))
    if not local_data:
        return normalize_data(copy.deepcopy(remote_data))

    merged = normalize_data(copy.deepcopy(remote_data))
    local_norm = normalize_data(copy.deepcopy(local_data))

    for d_name, d_info in as_dict(local_norm.get("ddays")).items():
        if d_name not in merged["ddays"]:
            merged["ddays"][d_name] = d_info

    for u_key, local_prof in as_dict(local_norm.get("user_profiles")).items():
        if not isinstance(local_prof, dict):
            continue
        rem_prof = merged["user_profiles"].get(u_key)
        if not isinstance(rem_prof, dict):
            merged["user_profiles"][u_key] = local_prof
        else:
            if int(local_prof.get("crystals", 0) or 0) > int(rem_prof.get("crystals", 0) or 0):
                rem_prof["crystals"] = int(local_prof.get("crystals", 0) or 0)
            l_att = as_dict(local_prof.get("attendance"))
            r_att = as_dict(rem_prof.get("attendance"))
            if int(l_att.get("total_days", 0) or 0) > int(r_att.get("total_days", 0) or 0):
                rem_prof["attendance"] = copy.deepcopy(l_att)
            l_pls = local_prof.get("playlists") if isinstance(local_prof.get("playlists"), list) else []
            r_pls = rem_prof.get("playlists") if isinstance(rem_prof.get("playlists"), list) else []
            l_trk_cnt = sum(len(p.get("tracks", [])) for p in l_pls if isinstance(p, dict) and isinstance(p.get("tracks"), list))
            r_trk_cnt = sum(len(p.get("tracks", [])) for p in r_pls if isinstance(p, dict) and isinstance(p.get("tracks"), list))
            if len(l_pls) > len(r_pls) or l_trk_cnt > r_trk_cnt:
                rem_prof["playlists"] = copy.deepcopy(l_pls)

    for g_key, local_g_att in as_dict(local_norm.get("guild_attendance")).items():
        rem_g_att = ensure_dict_path(merged, "guild_attendance", g_key)
        if isinstance(local_g_att, dict):
            for u_key, l_rec in local_g_att.items():
                if not isinstance(l_rec, dict):
                    continue
                r_rec = rem_g_att.get(u_key)
                if not isinstance(r_rec, dict):
                    rem_g_att[u_key] = copy.deepcopy(l_rec)
                    continue
                l_total = int(l_rec.get("total_days", 0) or 0)
                r_total = int(r_rec.get("total_days", 0) or 0)
                l_dates = l_rec.get("monthly_dates") if isinstance(l_rec.get("monthly_dates"), list) else []
                r_dates = r_rec.get("monthly_dates") if isinstance(r_rec.get("monthly_dates"), list) else []
                merged_dates = sorted(
                    {d for d in (l_dates + r_dates) if isinstance(d, str) and len(d) == 10}
                )[-400:]
                l_last = str(l_rec.get("last_date") or "")
                r_last = str(r_rec.get("last_date") or "")
                if l_total > r_total:
                    chosen = copy.deepcopy(l_rec)
                else:
                    chosen = copy.deepcopy(r_rec)
                if merged_dates:
                    chosen["monthly_dates"] = merged_dates
                if l_last > r_last:
                    if l_rec.get("last_checked_at"):
                        chosen["last_checked_at"] = l_rec.get("last_checked_at")
                    if l_rec.get("today_order") is not None:
                        chosen["today_order"] = l_rec.get("today_order")
                elif r_last > l_last:
                    if r_rec.get("last_checked_at"):
                        chosen["last_checked_at"] = r_rec.get("last_checked_at")
                    if r_rec.get("today_order") is not None:
                        chosen["today_order"] = r_rec.get("today_order")
                else:
                    if not chosen.get("last_checked_at") and l_rec.get("last_checked_at"):
                        chosen["last_checked_at"] = l_rec.get("last_checked_at")
                    if not chosen.get("today_order") and l_rec.get("today_order"):
                        chosen["today_order"] = l_rec.get("today_order")
                rem_g_att[u_key] = chosen

    for g_key, local_g_users in as_dict(local_norm.get("gacha_users")).items():
        if g_key not in merged["gacha_users"] or not isinstance(merged["gacha_users"].get(g_key), dict):
            merged["gacha_users"][g_key] = copy.deepcopy(local_g_users)
        elif isinstance(local_g_users, dict):
            rem_g = ensure_dict_path(merged, "gacha_users", GLOBAL_GACHA_BUCKET)
            for u_key, local_u in local_g_users.items():
                if not isinstance(local_u, dict):
                    continue
                rem_u = rem_g.get(u_key)
                l_cards_cnt = len(as_dict(local_u.get("cards")))
                r_cards_cnt = len(as_dict(rem_u.get("cards"))) if isinstance(rem_u, dict) else -1
                l_pulls = get_proseka_user_total_pulls(local_u)
                r_pulls = get_proseka_user_total_pulls(rem_u) if isinstance(rem_u, dict) else -1
                if not isinstance(rem_u, dict) or (l_cards_cnt, l_pulls) > (r_cards_cnt, r_pulls):
                    rem_g[u_key] = copy.deepcopy(local_u)
                    rem_g[u_key]["total_pulls"] = max(l_pulls, 0, r_pulls)
                elif l_pulls > r_pulls:
                    rem_u["total_pulls"] = l_pulls

    for u_root_key in ("genshin_users", "hsr_users"):
        for g_key, local_g_users in as_dict(local_norm.get(u_root_key)).items():
            if g_key not in merged[u_root_key] or not isinstance(merged[u_root_key].get(g_key), dict):
                merged[u_root_key][g_key] = copy.deepcopy(local_g_users)
            elif isinstance(local_g_users, dict):
                rem_g = ensure_dict_path(merged, u_root_key, g_key)
                for u_key, local_u in local_g_users.items():
                    if not isinstance(local_u, dict):
                        continue
                    rem_u = rem_g.get(u_key)
                    if not isinstance(rem_u, dict) or int(local_u.get("total_pulls", 0) or 0) > int(rem_u.get("total_pulls", 0) or 0):
                        rem_g[u_key] = copy.deepcopy(local_u)

    for hof_key in ("genshin_hall_of_fame", "hsr_hall_of_fame"):
        for g_key, local_hof in as_dict(local_norm.get(hof_key)).items():
            if not isinstance(local_hof, dict):
                continue
            rem_hof = merged[hof_key].get(g_key)
            if not isinstance(rem_hof, dict):
                merged[hof_key][g_key] = copy.deepcopy(local_hof)
            else:
                l_top = local_hof.get("top_records") if isinstance(local_hof.get("top_records"), list) else []
                r_top = rem_hof.get("top_records") if isinstance(rem_hof.get("top_records"), list) else []
                if len(l_top) > len(r_top):
                    rem_hof["top_records"] = copy.deepcopy(l_top)
                l_logs = local_hof.get("recent_5_logs") if isinstance(local_hof.get("recent_5_logs"), list) else []
                r_logs = rem_hof.get("recent_5_logs") if isinstance(rem_hof.get("recent_5_logs"), list) else []
                if len(l_logs) > len(r_logs):
                    rem_hof["recent_5_logs"] = copy.deepcopy(l_logs)

    for g_key, local_f_users in as_dict(local_norm.get("fishing_users")).items():
        if g_key not in merged["fishing_users"] or not isinstance(merged["fishing_users"].get(g_key), dict):
            merged["fishing_users"][g_key] = copy.deepcopy(local_f_users)
        elif isinstance(local_f_users, dict):
            rem_g = ensure_dict_path(merged, "fishing_users", GLOBAL_GACHA_BUCKET)
            for u_key, local_fu in local_f_users.items():
                if not isinstance(local_fu, dict):
                    continue
                rem_fu = rem_g.get(u_key)
                if not isinstance(rem_fu, dict):
                    rem_g[u_key] = copy.deepcopy(local_fu)
                elif int(local_fu.get("total_catches", 0) or 0) > int(rem_fu.get("total_catches", 0) or 0):
                    rem_g[u_key] = _merge_fishing_user(copy.deepcopy(local_fu), rem_fu)
                else:
                    rem_g[u_key] = _merge_fishing_user(rem_fu, local_fu)

    for g_key, local_f_rec in as_dict(local_norm.get("fishing_records")).items():
        if g_key not in merged["fishing_records"] or not isinstance(merged["fishing_records"].get(g_key), dict):
            merged["fishing_records"][g_key] = copy.deepcopy(local_f_rec)
        elif isinstance(local_f_rec, dict):
            rem_rec = ensure_dict_path(merged, "fishing_records", GLOBAL_GACHA_BUCKET)
            for fid, l_obj in local_f_rec.items():
                if not isinstance(l_obj, dict):
                    continue
                if fid not in rem_rec or not isinstance(rem_rec.get(fid), dict):
                    rem_rec[fid] = copy.deepcopy(l_obj)
                else:
                    for metric_k in ("max_cm", "max_kg"):
                        l_m = l_obj.get(metric_k)
                        r_m = rem_rec[fid].get(metric_k)
                        if isinstance(l_m, dict) and (not isinstance(r_m, dict) or float(l_m.get("val", 0) or 0) > float(r_m.get("val", 0) or 0)):
                            rem_rec[fid][metric_k] = copy.deepcopy(l_m)

    for p_key in ("gacha_pickup", "genshin_pickup", "hsr_pickup", "fishing_banner"):
        l_obj = as_dict(local_norm.get(p_key))
        r_obj = as_dict(merged.get(p_key))
        l_ts = str(l_obj.get("updated_at") or l_obj.get("synced_at") or "")
        r_ts = str(r_obj.get("updated_at") or r_obj.get("synced_at") or "")
        if l_ts and l_ts > r_ts:
            merged[p_key] = copy.deepcopy(local_norm[p_key])
        elif p_key == "gacha_pickup" and not r_ts and (
            l_obj.get("banner_type", "normal") != "normal"
            or l_obj.get("event_id")
            or l_obj.get("unit")
            or l_obj.get("character")
        ):
            merged[p_key] = copy.deepcopy(local_norm[p_key])

    for g_key, local_g_log in as_dict(local_norm.get("server_logs")).items():
        if not isinstance(local_g_log, dict):
            continue
        rem_g_log = merged["server_logs"].get(g_key)
        if not isinstance(rem_g_log, dict):
            merged["server_logs"][g_key] = normalize_server_log_config(local_g_log)
        else:
            if local_g_log.get("enabled", False) and not rem_g_log.get("enabled", False):
                merged["server_logs"][g_key] = normalize_server_log_config(local_g_log)
            else:
                if local_g_log.get("channel_id") and not rem_g_log.get("channel_id"):
                    rem_g_log["channel_id"] = local_g_log["channel_id"]
                local_events = as_dict(local_g_log.get("events"))
                rem_events = ensure_dict_path(rem_g_log, "events")
                for ev_k, ev_v in local_events.items():
                    if ev_k not in rem_events:
                        rem_events[ev_k] = ev_v
                local_channels = as_dict(local_g_log.get("channels"))
                rem_channels = ensure_dict_path(rem_g_log, "channels")
                for ck, cv in local_channels.items():
                    if cv and not rem_channels.get(ck):
                        rem_channels[ck] = cv
                local_modes = as_dict(local_g_log.get("category_modes"))
                rem_modes = ensure_dict_path(rem_g_log, "category_modes")
                for mk, mv in local_modes.items():
                    if mv in ("summary", "detailed") and rem_modes.get(mk, "default") == "default":
                        rem_modes[mk] = mv
                local_subs = as_dict(local_g_log.get("sub_events"))
                rem_subs = ensure_dict_path(rem_g_log, "sub_events")
                for cat_k, sub_dict in local_subs.items():
                    if isinstance(sub_dict, dict):
                        r_sub_dict = ensure_dict_path(rem_subs, cat_k)
                        for sk, sv in sub_dict.items():
                            if sk not in r_sub_dict:
                                r_sub_dict[sk] = bool(sv)
                merged["server_logs"][g_key] = normalize_server_log_config(rem_g_log)

    merged_stats = ensure_dict_path(merged, "server_stats")
    for g_key, local_g_stat in as_dict(local_norm.get("server_stats")).items():
        if not isinstance(local_g_stat, dict):
            continue
        rem_g_stat = merged_stats.get(str(g_key))
        if not isinstance(rem_g_stat, dict):
            merged_stats[str(g_key)] = copy.deepcopy(local_g_stat)
        else:
            local_excl = local_g_stat.get("excluded_channels")
            rem_excl = rem_g_stat.get("excluded_channels")
            if isinstance(local_excl, list) and local_excl and not (isinstance(rem_excl, list) and rem_excl):
                rem_g_stat["excluded_channels"] = list(local_excl)

    merged_ranks = ensure_dict_path(merged, "activity_ranks")
    for g_key, local_g_rank in as_dict(local_norm.get("activity_ranks")).items():
        if not isinstance(local_g_rank, dict):
            continue
        rem_g_rank = merged_ranks.get(str(g_key))
        if not isinstance(rem_g_rank, dict):
            merged_ranks[str(g_key)] = copy.deepcopy(local_g_rank)
        else:
            local_excl = local_g_rank.get("excluded_channels")
            rem_excl = rem_g_rank.get("excluded_channels")
            if isinstance(local_excl, list) and local_excl and not (isinstance(rem_excl, list) and rem_excl):
                rem_g_rank["excluded_channels"] = list(local_excl)
            rem_users = ensure_dict_path(rem_g_rank, "users")
            for u_key, lu in as_dict(local_g_rank.get("users")).items():
                if not isinstance(lu, dict):
                    continue
                ru = rem_users.get(str(u_key))
                if not isinstance(ru, dict):
                    rem_users[str(u_key)] = copy.deepcopy(lu)
                else:
                    ru["chat_count"] = max(int(ru.get("chat_count", 0) or 0), int(lu.get("chat_count", 0) or 0))
                    ru["chat_xp"] = max(int(ru.get("chat_xp", 0) or 0), int(lu.get("chat_xp", 0) or 0))
                    ru["voice_seconds"] = max(int(ru.get("voice_seconds", 0) or 0), int(lu.get("voice_seconds", 0) or 0))
                    ru["voice_xp"] = int(ru["voice_seconds"]) // 6
                    if not ru.get("name") and lu.get("name"):
                        ru["name"] = str(lu["name"])

    merged_gb = ensure_dict_path(merged, "guild_birthdays")
    for g_key, g_map in as_dict(local_norm.get("guild_birthdays")).items():
        if not isinstance(g_map, dict):
            continue
        rem_g_map = ensure_dict_path(merged_gb, str(g_key))
        for u_key, b_info in g_map.items():
            if str(u_key) not in rem_g_map and isinstance(b_info, dict):
                rem_g_map[str(u_key)] = copy.deepcopy(b_info)

    migrated_bday_gid = (
        as_dict(merged.get("settings")).get("legacy_birthdays_migrated_guild_id")
        or as_dict(local_norm.get("settings")).get("legacy_birthdays_migrated_guild_id")
    )
    if migrated_bday_gid:
        mig_g_key = str(migrated_bday_gid)
        mig_g_map = ensure_dict_path(merged_gb, mig_g_key)
        for src_bmap in (as_dict(merged.get("birthdays")), as_dict(local_norm.get("birthdays"))):
            for u_key, b_info in src_bmap.items():
                if str(u_key) not in mig_g_map and isinstance(b_info, dict):
                    mig_g_map[str(u_key)] = copy.deepcopy(b_info)
        merged["birthdays"] = {}
    else:
        for u_key, b_info in as_dict(local_norm.get("birthdays")).items():
            if u_key not in merged["birthdays"]:
                merged["birthdays"][u_key] = copy.deepcopy(b_info)

    merged_bday_posts = ensure_dict_path(merged, "birthday_board_posts")
    for g_key, p_info in as_dict(local_norm.get("birthday_board_posts")).items():
        if str(g_key) not in merged_bday_posts and isinstance(p_info, dict):
            merged_bday_posts[str(g_key)] = copy.deepcopy(p_info)

    merged_bday_themes = ensure_dict_path(merged, "birthday_board_themes")
    for g_key, t_val in as_dict(local_norm.get("birthday_board_themes")).items():
        if str(g_key) not in merged_bday_themes and isinstance(t_val, str) and t_val:
            merged_bday_themes[str(g_key)] = t_val

    existing_rem_ids = {r.get("id") for r in merged.get("reminders", []) if isinstance(r, dict)}
    for r_item in local_norm.get("reminders", []):
        if isinstance(r_item, dict) and r_item.get("id") not in existing_rem_ids:
            merged["reminders"].append(copy.deepcopy(r_item))

    # 설정값(터미널 로그 채널, 알림 채널 등) 로컬 백업 보존
    merged_settings = ensure_dict_path(merged, "settings")
    for s_k, s_v in as_dict(local_norm.get("settings")).items():
        if s_v is not None and not merged_settings.get(s_k):
            merged_settings[s_k] = copy.deepcopy(s_v)

    # 반응역할(reaction_roles) 및 신규 커뮤니티/티켓/생활/전생 데이터 로컬 백업 보존 (updated_at 최신 우선)
    for preserve_key in (
        "reaction_roles",
        "sticky_messages",
        "link_preview_configs",
        "raid_defense_configs",
        "relay_novels",
        "ticket_configs",
        "tickets",
        "forum_boards",
        "forum_posts",
        "life_users",
        "guild_farms",
        "other_life_users",
        "temp_voice_configs",
        "guild_events",
        "welcome_configs",
        "countdown_timers",
        "chat_archive_configs",
        "github_webhook_configs",
        "guild_settings",
        "guild_music_prefs",
        "fishing_tournaments",
        "fishing_boss_raids",
    ):
        merged_sub = ensure_dict_path(merged, preserve_key)
        for k_s, v_cfg in as_dict(local_norm.get(preserve_key)).items():
            if not isinstance(v_cfg, dict):
                continue
            rem_cfg = merged_sub.get(k_s)
            if not isinstance(rem_cfg, dict):
                merged_sub[k_s] = copy.deepcopy(v_cfg)
                continue
            l_up = str(v_cfg.get("updated_at") or "")
            r_up = str(rem_cfg.get("updated_at") or "")
            if preserve_key == "ticket_configs":
                l_panels = as_dict(v_cfg.get("panels"))
                r_panels = as_dict(rem_cfg.get("panels"))
                if l_up and l_up > r_up:
                    merged_guild = copy.deepcopy(v_cfg)
                    merged_panels = as_dict(merged_guild.get("panels"))
                    if not isinstance(merged_guild.get("panels"), dict):
                        merged_guild["panels"] = merged_panels
                    for pid, rp in r_panels.items():
                        if not isinstance(rp, dict):
                            continue
                        lp = merged_panels.get(pid)
                        if not isinstance(lp, dict):
                            merged_panels[pid] = copy.deepcopy(rp)
                        else:
                            lp_up = str(lp.get("updated_at") or "")
                            rp_up = str(rp.get("updated_at") or "")
                            if rp_up and rp_up > lp_up:
                                merged_panels[pid] = copy.deepcopy(rp)
                    merged_sub[k_s] = merged_guild
                else:
                    if not isinstance(rem_cfg.get("panels"), dict) and l_panels:
                        rem_cfg["panels"] = copy.deepcopy(l_panels)
                    elif l_panels:
                        dst_panels = rem_cfg["panels"]
                        for pid, lp in l_panels.items():
                            if not isinstance(lp, dict):
                                continue
                            rp = dst_panels.get(pid)
                            if not isinstance(rp, dict):
                                dst_panels[pid] = copy.deepcopy(lp)
                            else:
                                lp_up = str(lp.get("updated_at") or "")
                                rp_up = str(rp.get("updated_at") or "")
                                if lp_up and lp_up > rp_up:
                                    dst_panels[pid] = copy.deepcopy(lp)
            elif l_up and l_up > r_up:
                merged_sub[k_s] = copy.deepcopy(v_cfg)
            else:
                for sub_k, sub_v in v_cfg.items():
                    if not isinstance(sub_v, dict):
                        continue
                    rem_sub_v = rem_cfg.get(sub_k)
                    if not isinstance(rem_sub_v, dict):
                        rem_cfg[sub_k] = copy.deepcopy(sub_v)
                    else:
                        ls_up = str(sub_v.get("updated_at") or "")
                        rs_up = str(rem_sub_v.get("updated_at") or "")
                        if ls_up and ls_up > rs_up:
                            rem_cfg[sub_k] = copy.deepcopy(sub_v)

    # guild_feature_toggles (리스트/딕셔너리 모두 지원)
    merged_toggles = ensure_dict_path(merged, "guild_feature_toggles")
    for g_key, l_tog in as_dict(local_norm.get("guild_feature_toggles")).items():
        if g_key not in merged_toggles or not merged_toggles.get(g_key):
            merged_toggles[g_key] = copy.deepcopy(l_tog)

    # blacklist (users / guilds 병합)
    l_bl = as_dict(local_norm.get("blacklist"))
    if l_bl:
        r_bl = ensure_dict_path(merged, "blacklist")
        for bl_k in ("users", "guilds"):
            l_map = as_dict(l_bl.get(bl_k))
            r_map = ensure_dict_path(r_bl, bl_k)
            for eid, info in l_map.items():
                if eid not in r_map:
                    r_map[eid] = copy.deepcopy(info)

    # ops_metrics (로컬에 더 최신/풍부한 일자별 사용량·오류 지표가 있으면 병합)
    l_ops = as_dict(local_norm.get("ops_metrics"))
    if l_ops:
        r_ops = ensure_dict_path(merged, "ops_metrics")
        r_usage = ensure_dict_path(r_ops, "usage")
        for dk, l_day in as_dict(l_ops.get("usage")).items():
            if not isinstance(l_day, dict):
                continue
            r_day = ensure_dict_path(r_usage, dk)
            for fname, cnt in l_day.items():
                if int(cnt or 0) > int(r_day.get(fname, 0) or 0):
                    r_day[fname] = int(cnt or 0)
        r_users = ensure_dict_path(r_ops, "active_users")
        for dk, l_ulist in as_dict(l_ops.get("active_users")).items():
            if isinstance(l_ulist, list):
                cur_set = set(r_users.get(dk) or [])
                cur_set.update(int(u) for u in l_ulist if str(u).isdigit())
                r_users[dk] = sorted(cur_set)[:5000]
        r_errs = ensure_dict_path(r_ops, "errors")
        for dk, cnt in as_dict(l_ops.get("errors")).items():
            if int(cnt or 0) > int(r_errs.get(dk, 0) or 0):
                r_errs[dk] = int(cnt or 0)
        if not r_ops.get("recent_errors") and isinstance(l_ops.get("recent_errors"), list):
            r_ops["recent_errors"] = copy.deepcopy(l_ops["recent_errors"][:15])

    l_lot = as_dict(local_norm.get("lottery_state"))
    r_lot = ensure_dict_path(merged, "lottery_state")
    if int(l_lot.get("round", 1) or 1) > int(r_lot.get("round", 1) or 1) or (
        int(l_lot.get("round", 1) or 1) == int(r_lot.get("round", 1) or 1)
        and len(l_lot.get("tickets") or []) > len(r_lot.get("tickets") or [])
    ):
        merged["lottery_state"] = copy.deepcopy(l_lot)

    return normalize_data(merged)


def get_cached_data_ro() -> dict:
    """
    읽기 전용 경로에서 deepcopy 오버헤드 없이 인메모리 캐시 참조를 즉시 반환합니다.
    (주의: 반환된 dict를 직접 수정하지 마세요. 수정이 필요한 경우 load_data()를 사용하세요.)
    """
    with _DATA_LOCK:
        if _DATA_CACHE is not None:
            return _DATA_CACHE
    load_data()
    with _DATA_LOCK:
        return _DATA_CACHE if _DATA_CACHE is not None else DEFAULT_CONFIG


def get_cached_data() -> dict:
    """
    네트워크 I/O 및 deepcopy 오버헤드 없이 인메모리 캐시를 즉시 반환합니다.
    디스코드 3초 제한이 있는 슬래시 명령어 자동완성(Autocomplete) 및 이벤트 핸들러에서 사용됩니다.
    """
    with _DATA_LOCK:
        if _DATA_CACHE is not None:
            return _DATA_CACHE
    return load_data()


def _firebase_put_raw(raw_json: str, timeout: int = 15) -> bool:
    """직렬화된 JSON 문자열을 Firebase RTDB에 업로드합니다 (OAuth2 401 시 1회 토큰 재발급 재시도)."""
    global _FIREBASE_DISABLED_UNTIL
    url, auth_headers = get_firebase_request_target()
    if not url:
        return False
    headers = {"Content-Type": "application/json; charset=utf-8", **auth_headers}
    payload = raw_json.encode("utf-8")
    try:
        res = requests.put(url, data=payload, headers=headers, timeout=timeout)
        if res.status_code == 401 and "Authorization" in auth_headers:
            url2, auth_headers2 = get_firebase_request_target(force_refresh_token=True)
            if url2:
                headers2 = {"Content-Type": "application/json; charset=utf-8", **auth_headers2}
                res = requests.put(url2, data=payload, headers=headers2, timeout=timeout)
        if res.status_code in (200, 204):
            return True
        if res.status_code in (401, 403, 404):
            print(f"ℹ️ Firebase 저장 권한/경로 오류 (HTTP {res.status_code}) — 잠시 로컬 모드로 전환합니다.", flush=True)
            _FIREBASE_DISABLED_UNTIL = time.time() + 3600
    except Exception as e:
        print(f"⚠️ Firebase 저장 오류 (로컬 백업에는 정상 저장됨): {redact_secrets(str(e))}", flush=True)
        _FIREBASE_DISABLED_UNTIL = time.time() + 300
    return False


def test_and_sync_firebase_now() -> dict:
    """
    봇 주인 전용: Firebase 연결 및 인증 상태를 실시간 점검하고 현재 인메모리 DB를 즉시 원격에 동기화합니다.
    """
    global _FIREBASE_DISABLED_UNTIL, _FIREBASE_SA_LOADED
    _FIREBASE_DISABLED_UNTIL = 0.0
    _FIREBASE_SA_LOADED = False
    if not _is_firebase_url_configured():
        return {
            "ok": False,
            "auth_mode": "미설정",
            "latency_ms": 0.0,
            "size_kb": 0.0,
            "message": "`.env` 파일에 `FIREBASE_DB_URL`이 설정되어 있지 않습니다.",
        }

    t0 = time.perf_counter()
    auth_mode = get_firebase_auth_mode() or "미인증"
    url, auth_headers = get_firebase_request_target(force_refresh_token=True)
    if not url:
        return {
            "ok": False,
            "auth_mode": auth_mode,
            "latency_ms": round((time.perf_counter() - t0) * 1000, 1),
            "size_kb": 0.0,
            "message": "서비스 계정(`FIREBASE_CREDENTIALS`) 토큰 발급 또는 엔드포인트 생성에 실패했습니다.",
        }

    with _DATA_LOCK:
        data_obj = _DATA_CACHE if _DATA_CACHE is not None else load_data()
        raw_json = json.dumps(data_obj, ensure_ascii=False, separators=(",", ":"))
        _save_local_file_safely(data_obj)

    size_kb = round(len(raw_json.encode("utf-8")) / 1024, 1)
    ok = _firebase_put_raw(raw_json, timeout=15)
    latency_ms = round((time.perf_counter() - t0) * 1000, 1)
    return {
        "ok": ok,
        "auth_mode": auth_mode,
        "latency_ms": latency_ms,
        "size_kb": size_kb,
        "message": (
            f"Firebase 원격 DB에 `{size_kb} KB` 데이터를 즉시 동기화했습니다!"
            if ok
            else "Firebase 업로드에 실패했습니다. DB 주소(`FIREBASE_DB_URL`) 또는 서비스 계정 권한을 확인해 주세요."
        ),
    }


def load_data():
    """
    인메모리 캐시 + 로컬 파일 + Firebase RTDB 하이브리드 로더.
    원격 DB가 null이거나 권한 오류일 때 기존 로컬 데이터를 초기화해버리던 버그를 완벽 차단합니다.
    캐시 히트 시 deepcopy 없이 O(1)로 인메모리 객체를 반환하여 GIL 블로킹(150ms+)을 제거합니다.
    """
    global _DATA_CACHE, _FIREBASE_DISABLED_UNTIL
    with _DATA_LOCK:
        if _DATA_CACHE is not None:
            return _DATA_CACHE

    # 원격 Firebase GET은 15~30초 걸릴 수 있으므로 _DATA_LOCK 밖에서 수행합니다.
    local_data = _load_local_file_safely()
    fb_url, fb_headers = get_firebase_request_target()
    fb_data = None
    fb_loaded_ok = False
    fb_is_empty_remote = False

    if fb_url:
        try:
            res = requests.get(fb_url, headers=fb_headers, timeout=15)
            if res.status_code == 401 and "Authorization" in fb_headers:
                fb_url2, fb_headers2 = get_firebase_request_target(force_refresh_token=True)
                if fb_url2:
                    res = requests.get(fb_url2, headers=fb_headers2, timeout=15)
            if res.status_code == 200:
                parsed_fb = res.json()
                if isinstance(parsed_fb, dict):
                    fb_data = parsed_fb
                    fb_loaded_ok = True
                elif parsed_fb is None:
                    fb_is_empty_remote = True
            elif res.status_code in (401, 403, 404):
                print(f"ℹ️ Firebase 엔드포인트 비활성 (HTTP {res.status_code}) — 로컬 저장소 모드로 동작합니다.", flush=True)
                _FIREBASE_DISABLED_UNTIL = time.time() + 3600
        except Exception as e:
            print(f"⚠️ Firebase 연결 실패 (로컬 백업 사용): {redact_secrets(str(e))}", flush=True)
            _FIREBASE_DISABLED_UNTIL = time.time() + 300

    with _DATA_LOCK:
        if _DATA_CACHE is not None:
            return _DATA_CACHE

        if fb_loaded_ok and isinstance(fb_data, dict):
            _DATA_CACHE = _merge_local_and_remote(local_data, fb_data)
            _save_local_file_safely(_DATA_CACHE)
            return _DATA_CACHE
        if fb_is_empty_remote:
            base_data = local_data if local_data else normalize_data(copy.deepcopy(DEFAULT_CONFIG))
            _DATA_CACHE = base_data
            save_data(_DATA_CACHE)
            return _DATA_CACHE

        if local_data:
            _DATA_CACHE = local_data
        else:
            _DATA_CACHE = normalize_data(copy.deepcopy(DEFAULT_CONFIG))
            _save_local_file_safely(_DATA_CACHE)

        return _DATA_CACHE


_PERSIST_Dirty = False
_OPS_DIRTY = False
_PERSIST_WORKER_RUNNING = False
_PERSIST_THREAD: Optional[threading.Thread] = None
_SAVE_GENERATION: int = 0
_LAST_FB_PUT_GEN: int = 0


def _ensure_persist_worker_started_locked() -> None:
    """_FIREBASE_SYNC_LOCK 내부에서 호출: 백그라운드 저장 워커가 실행 중이 아니면 시작합니다."""
    global _PERSIST_WORKER_RUNNING, _PERSIST_THREAD
    if not _PERSIST_WORKER_RUNNING:
        _PERSIST_WORKER_RUNNING = True
        t = threading.Thread(target=_persist_worker, daemon=True, name="norosi-persist")
        _PERSIST_THREAD = t
        t.start()


def _persist_worker():
    """
    단일 백그라운드 워커가 짧은 병합 윈도우(0.08초) 동안 몰리는 연속 save_data 요청을 하나로 합쳐
    원자적 로컬 파일 저장 및 Firebase RTDB 동기화를 수행합니다.
    """
    global _PERSIST_Dirty, _PERSIST_WORKER_RUNNING, _PERSIST_THREAD, _LAST_FB_PUT_GEN
    fail_streak = 0
    try:
        while True:
            time.sleep(0.08 if fail_streak == 0 else min(2.0, 0.25 * fail_streak))
            with _FIREBASE_SYNC_LOCK:
                if not _PERSIST_Dirty:
                    _PERSIST_WORKER_RUNNING = False
                    _PERSIST_THREAD = None
                    return
                cur_gen_snapshot = _SAVE_GENERATION

            with _DATA_LOCK:
                if _DATA_CACHE is None:
                    with _FIREBASE_SYNC_LOCK:
                        _PERSIST_Dirty = False
                    continue
                target_file = DATA_FILE
                save_gen = _SAVE_GENERATION
                try:
                    _sync_ops_metrics_into_data(_DATA_CACHE)
                    raw_json = json.dumps(_DATA_CACHE, ensure_ascii=False, separators=(",", ":"))
                except Exception as e:
                    print(f"⚠️ 데이터 직렬화 오류: {e}", flush=True)
                    fail_streak += 1
                    if fail_streak >= 3:
                        with _FIREBASE_SYNC_LOCK:
                            _PERSIST_Dirty = False
                            _PERSIST_WORKER_RUNNING = False
                            _PERSIST_THREAD = None
                            return
                    continue

            wrote_ok = _write_json_atomic(target_file, raw_json)
            if not wrote_ok:
                fail_streak += 1
                if fail_streak >= 3:
                    print("⚠️ 로컬 파일 저장 3회 연속 실패로 이번 저장 주기를 종료합니다.", flush=True)
                    with _FIREBASE_SYNC_LOCK:
                        _PERSIST_WORKER_RUNNING = False
                        _PERSIST_THREAD = None
                        return
                continue

            fail_streak = 0
            with _FIREBASE_SYNC_LOCK:
                if _SAVE_GENERATION == save_gen and _SAVE_GENERATION == cur_gen_snapshot:
                    _PERSIST_Dirty = False
                if save_gen < _LAST_FB_PUT_GEN:
                    continue
                _LAST_FB_PUT_GEN = save_gen
            _firebase_put_raw(raw_json, timeout=15)
    finally:
        with _FIREBASE_SYNC_LOCK:
            if _PERSIST_THREAD is threading.current_thread():
                _PERSIST_WORKER_RUNNING = False
                _PERSIST_THREAD = None


def flush_and_wait_persist(timeout: float = 5.0) -> None:
    """대기 중인 백그라운드 저장 워커 완료를 기다린 뒤 남은 변경사항을 즉시 동기 저장합니다."""
    global _PERSIST_Dirty, _LAST_FB_PUT_GEN, _OPS_DIRTY
    cur_thread = threading.current_thread()
    with _FIREBASE_SYNC_LOCK:
        worker = _PERSIST_THREAD
    if worker is not None and worker is not cur_thread and worker.is_alive():
        worker.join(timeout=timeout)

    with _FIREBASE_SYNC_LOCK:
        was_dirty = _PERSIST_Dirty
        _PERSIST_Dirty = False
    with _OPS_LOCK:
        ops_dirty = bool(_OPS_DIRTY)
    if was_dirty or ops_dirty:
        raw_json = None
        target_file = DATA_FILE
        save_gen = 0
        with _DATA_LOCK:
            if _DATA_CACHE is not None:
                target_file = DATA_FILE
                save_gen = _SAVE_GENERATION
                try:
                    _sync_ops_metrics_into_data(_DATA_CACHE)
                except Exception as sync_err:
                    print(f"⚠️ 종료 시 운영 메트릭 병합 실패: {sync_err}", flush=True)
                try:
                    raw_json = json.dumps(_DATA_CACHE, ensure_ascii=False, separators=(",", ":"))
                except Exception as dump_err:
                    print(f"⚠️ 종료 시 데이터 JSON 직렬화 실패: {dump_err}", flush=True)
                    raw_json = None
        if raw_json is not None:
            _write_json_atomic(target_file, raw_json)
            with _FIREBASE_SYNC_LOCK:
                should_put = save_gen >= _LAST_FB_PUT_GEN
                if should_put:
                    _LAST_FB_PUT_GEN = save_gen
            if should_put:
                _firebase_put_raw(raw_json, timeout=8)


def flush_pending_saves():
    """프로세스 종료 시 대기 중인 인메모리 변경사항을 즉시 로컬 파일과 Firebase에 동기 저장합니다."""
    flush_and_wait_persist(timeout=5.0)


import atexit
import builtins as _builtins
_prev_atexit_fn = getattr(_builtins, "_norosi_atexit_flush_fn", None)
if _prev_atexit_fn is not None and getattr(atexit, "unregister", None):
    try:
        atexit.unregister(_prev_atexit_fn)
    except Exception:
        pass
atexit.register(flush_pending_saves)
_builtins._norosi_atexit_flush_fn = flush_pending_saves


def save_data(data):
    """
    인메모리 캐시 O(1) 즉시 갱신 + 백그라운드 병합(Coalesced) 디스크/Firebase 비동기 저장.
    이벤트 루프 스레드에서 deepcopy/normalize_data/디스크 I/O로 인한 350ms+ 블로킹을 0.05ms 미만으로 단축합니다.
    """
    global _DATA_CACHE, _PERSIST_Dirty, _SAVE_GENERATION
    with _DATA_LOCK:
        if isinstance(data, dict):
            _DATA_CACHE = _ensure_top_level_schema(data)
        elif _DATA_CACHE is None:
            _DATA_CACHE = normalize_data({})
        _SAVE_GENERATION += 1

    with _FIREBASE_SYNC_LOCK:
        _PERSIST_Dirty = True
        _ensure_persist_worker_started_locked()


class _SkipSaveSentinel:
    """mutate_data / async_mutate_data에서 변경사항이 없을 때 save_data 호출을 건너뛰기 위한 센티넬."""
    __slots__ = ("value",)

    def __init__(self, value: Any = None):
        self.value = value


def skip_save(value: Any = None) -> _SkipSaveSentinel:
    """mutator가 데이터를 수정하지 않았거나 저장 없이 조기 종료할 때 반환하는 센티넬 래퍼."""
    return _SkipSaveSentinel(value)


def mutate_data(mutator: Callable[[dict], Any], *, save: bool = True) -> Any:
    """
    _DATA_LOCK(RLock) 보호 아래 load_data() -> mutator(data) -> save_data(data)를 원자적으로 수행합니다.
    mutator가 core.skip_save(val)을 반환하면 save_data()를 생략하고 val을 반환합니다.
    (주의: mutator 내부에서는 await 또는 네트워크 I/O를 수행하지 마세요.)
    """
    with _DATA_LOCK:
        data = load_data()
        result = mutator(data)
        if isinstance(result, _SkipSaveSentinel):
            return result.value
        if save:
            save_data(data)
        return result


async def async_mutate_data(mutator: Callable[[dict], Any], *, save: bool = True) -> Any:
    """이벤트 루프를 블로킹하지 않고 _DATA_LOCK 아래에서 데이터 변경 및 저장을 원자적으로 실행합니다."""
    return await asyncio.to_thread(mutate_data, mutator, save=save)


def reset_dday_and_music_data(guild_id: int | str | None = None):
    """
    /데이터초기화 실행 시 D-Day 일정, 알림 채널, 음악 추천 설정 및 타이머만 안전하게 초기화합니다.
    guild_id가 지정되면 해당 서버의 설정·D-Day·음악 스케줄만 격리 초기화하여 다른 서버 데이터에 영향을 주지 않습니다.
    유저의 출석 기록(guild_attendance, user_profiles), 크리스탈, 보유 캐릭터(gacha_users), 파트너 정보는 보존됩니다.
    """
    with _DATA_LOCK:
        data = load_data()
        if guild_id is not None and str(guild_id).strip():
            gid_str = str(guild_id).strip()
            gid_int = int(gid_str) if gid_str.isdigit() else -1
            ddays = data.get("ddays")
            if isinstance(ddays, dict):
                for d_k, d_v in list(ddays.items()):
                    if str(d_k).startswith(f"{gid_str}::") or (
                        gid_int > 0 and isinstance(d_v, dict) and int(d_v.get("guild_id", 0) or 0) == gid_int
                    ):
                        ddays.pop(d_k, None)
            gs = data.get("guild_settings")
            if isinstance(gs, dict) and isinstance(gs.get(gid_str), dict):
                for k_rm in ("dday_alert_channel_id", "default_category_id"):
                    gs[gid_str].pop(k_rm, None)
            gmp = data.get("guild_music_prefs")
            if isinstance(gmp, dict):
                gmp.pop(gid_str, None)
            m_scheds = data.get("music_schedules")
            if isinstance(m_scheds, list) and gid_int > 0:
                data["music_schedules"] = [
                    s for s in m_scheds
                    if not (isinstance(s, dict) and int(s.get("guild_id", 0) or 0) == gid_int)
                ]
        else:
            data["settings"] = copy.deepcopy(DEFAULT_CONFIG["settings"])
            data["ddays"] = {}
            data["music_prefs"] = copy.deepcopy(DEFAULT_CONFIG["music_prefs"])
            data["music_schedules"] = []
        save_data(data)
        return data


def reset_all_data(guild_id: int | str | None = None):
    """하위 호환용 래퍼: D-Day 및 음악 설정만 초기화하여 유저 출석·가챠 데이터 증발을 방지합니다."""
    return reset_dday_and_music_data(guild_id=guild_id)


def is_emoji_upscale_enabled(guild_id: int | str | None, data: dict | None = None) -> bool:
    """서버별 이모지 업스케일 활성화 여부 반환 (기본값: False / OFF)"""
    if not guild_id:
        return False
    d = data if data is not None else get_cached_data_ro()
    guilds_map = safe_get_dict(d, "settings", "emoji_upscale_guilds")
    return bool(guilds_map.get(str(guild_id), False))


def set_emoji_upscale_enabled(guild_id: int | str, enabled: bool) -> bool:
    """서버별 이모지 업스케일 활성화 여부 저장 (True=ON, False=OFF)"""
    with _DATA_LOCK:
        data = load_data()
        guilds_map = ensure_dict_path(data, "settings", "emoji_upscale_guilds")
        guilds_map[str(guild_id)] = bool(enabled)
        save_data(data)
        return bool(enabled)


def record_emoji_upscale_message(message_id: int | str, author_id: int | str, max_entries: int = 400):
    """업스케일 웹훅 메시지 ID와 원 발신자 ID 매핑을 영구 저장(:x: 반응 삭제 권한 검증용)"""
    if not message_id or not author_id:
        return
    with _DATA_LOCK:
        data = load_data()
        msg_map = ensure_dict_path(data, "settings", "emoji_upscale_messages")
        key = str(message_id)
        if key in msg_map:
            del msg_map[key]
        msg_map[key] = str(author_id)
        while len(msg_map) > max_entries:
            oldest_key = next(iter(msg_map))
            del msg_map[oldest_key]
        save_data(data)


def get_emoji_upscale_message_author(message_id: int | str | None, data: dict | None = None) -> Optional[int]:
    """업스케일 웹훅 메시지 ID에 매핑된 원 발신자 유저 ID 조회"""
    if not message_id:
        return None
    d = data if data is not None else get_cached_data_ro()
    msg_map = safe_get_dict(d, "settings", "emoji_upscale_messages")
    raw_uid = msg_map.get(str(message_id))
    if raw_uid is None:
        return None
    try:
        return int(raw_uid)
    except (TypeError, ValueError):
        return None


def remove_emoji_upscale_message(message_id: int | str | None):
    """삭제된 업스케일 웹훅 메시지 매핑 정리"""
    if not message_id:
        return
    with _DATA_LOCK:
        data = load_data()
        msg_map = ensure_dict_path(data, "settings", "emoji_upscale_messages")
        key = str(message_id)
        if key in msg_map:
            del msg_map[key]
            save_data(data)


def get_voice_247_config(guild_id: int | str | None, data: dict | None = None) -> Optional[dict]:
    """서버별 24/7 음성 플레이리스트 상주 설정을 조회합니다 (비활성/미설정 시 None)."""
    if not guild_id:
        return None
    d = data if data is not None else get_cached_data_ro()
    guilds_map = safe_get_dict(d, "settings", "voice_247_guilds")
    cfg = guilds_map.get(str(guild_id))
    if isinstance(cfg, dict) and cfg.get("enabled"):
        return copy.deepcopy(cfg)
    return None


def get_all_voice_247_configs(data: dict | None = None) -> dict[str, dict]:
    """활성화된 모든 서버의 24/7 음성 플레이리스트 상주 설정 사본을 반환합니다."""
    d = data if data is not None else get_cached_data_ro()
    guilds_map = safe_get_dict(d, "settings", "voice_247_guilds")
    result: dict[str, dict] = {}
    for gid_str, cfg in guilds_map.items():
        if isinstance(cfg, dict) and cfg.get("enabled"):
            result[str(gid_str)] = copy.deepcopy(cfg)
    return result


def set_voice_247_config(guild_id: int | str, config: dict) -> dict:
    """서버별 24/7 음성 플레이리스트 상주 상태 및 현재 재생 플리 스냅샷을 저장합니다."""
    with _DATA_LOCK:
        data = load_data()
        guilds_map = ensure_dict_path(data, "settings", "voice_247_guilds")
        entry = copy.deepcopy(config) if isinstance(config, dict) else {}
        entry["enabled"] = True
        entry["updated_at"] = datetime.datetime.now(KST).isoformat()
        guilds_map[str(guild_id)] = entry
        save_data(data)
        return copy.deepcopy(entry)


def clear_voice_247_config(guild_id: int | str) -> bool:
    """서버별 24/7 음성 플레이리스트 상주 설정을 해제(삭제)합니다."""
    with _DATA_LOCK:
        data = load_data()
        guilds_map = ensure_dict_path(data, "settings", "voice_247_guilds")
        key = str(guild_id)
        existed = key in guilds_map
        if existed:
            del guilds_map[key]
            save_data(data)
        return existed



# ==========================================
# 3-0. 서버별 1일 1회 독립 출석체크, 월간 캘린더 & 개근 마일스톤 보상 엔진
# ==========================================
def _ensure_guild_monthly_record(guild_rec: dict, today_str: str) -> tuple[list[str], dict]:
    """
    서버 출석 레코드 내 monthly_dates(출석 날짜 리스트)와 claimed_milestones(수령한 마일스톤)를 정규화하고,
    기존 연속 출석일(streak)이 있는 유저의 이번 달 날짜를 자동 복원합니다.
    """
    monthly_dates = guild_rec.get("monthly_dates")
    if not isinstance(monthly_dates, list):
        monthly_dates = []

    ym_prefix = today_str[:7]
    last_date_str = guild_rec.get("last_date", "")
    streak_cnt = int(guild_rec.get("streak", 0))

    # 기존 출석 데이터가 있으나 monthly_dates가 비어 있는 경우 연속 출석일 기반으로 이번 달 날짜 복원
    if last_date_str and last_date_str.startswith(ym_prefix):
        try:
            last_dt = datetime.datetime.strptime(last_date_str, "%Y-%m-%d").date()
            for offset in range(max(1, streak_cnt)):
                d_obj = last_dt - datetime.timedelta(days=offset)
                d_s = d_obj.strftime("%Y-%m-%d")
                if d_s.startswith(ym_prefix) and d_s not in monthly_dates:
                    monthly_dates.append(d_s)
        except Exception:
            if last_date_str not in monthly_dates:
                monthly_dates.append(last_date_str)

    # 최근 400일(12개월 이상) 이내의 유효 날짜만 정렬 보관
    monthly_dates = sorted(set(d for d in monthly_dates if isinstance(d, str) and len(d) == 10))[-400:]
    guild_rec["monthly_dates"] = monthly_dates

    claimed_map = guild_rec.get("claimed_milestones")
    if not isinstance(claimed_map, dict):
        claimed_map = {}
    if ym_prefix not in claimed_map or not isinstance(claimed_map[ym_prefix], list):
        claimed_map[ym_prefix] = []
    guild_rec["claimed_milestones"] = claimed_map

    return monthly_dates, claimed_map


def process_user_attendance(guild_id: int, guild_name: str, user_id: int, user_name: str):
    """
    자정(00:00 KST) 기준 각 디스코드 서버별로 하루 1회 독립 출석체크를 허용합니다.
    - 서버 A에서 출석했더라도 서버 B에서 아직 오늘 출석하지 않았다면 정상적으로 출석 가능!
    - 서버 출석 성공 시 기본 100 크리스탈 + 월간 개근 마일스톤(7/14/21/28일) 달성 보너스를 자동 지급합니다.
    """
    with _DATA_LOCK:
        data = load_data()
        g_key = str(guild_id or 0)
        u_key = str(user_id)
        now_kst = datetime.datetime.now(KST)
        checked_at_str = now_kst.strftime("%H:%M")
        today_str = now_kst.strftime("%Y-%m-%d")
        yesterday_str = (now_kst.date() - datetime.timedelta(days=1)).strftime("%Y-%m-%d")
        ym_prefix = today_str[:7]

        profile = ensure_user_profile(data, u_key, user_name)
        g_att_map = data["guild_attendance"].setdefault(g_key, {})
        global_att = profile["attendance"]
        oshi_name = profile.get("oshi")

        guild_rec = g_att_map.get(u_key, {
            "total_days": 0,
            "streak": 0,
            "max_streak": 0,
            "last_date": "",
            "user_name": user_name,
            "monthly_dates": [],
            "claimed_milestones": {}
        })
        monthly_dates, claimed_map = _ensure_guild_monthly_record(guild_rec, today_str)

        # 해당 서버(guild_id)에서 오늘 이미 출석체크를 완료한 경우
        if guild_rec.get("last_date") == today_str:
            # 혹시 미수령된 이번 달 달성 마일스톤이 있다면 즉시 정산
            month_days_cnt = sum(1 for d in monthly_dates if d.startswith(ym_prefix))
            claimed_this_month = claimed_map.setdefault(ym_prefix, [])
            bonus_gained = 0
            newly_claimed = []
            for m in ATTENDANCE_MILESTONES:
                if month_days_cnt >= m["days"] and m["days"] not in claimed_this_month:
                    claimed_this_month.append(m["days"])
                    bonus_gained += m["reward"]
                    newly_claimed.append(m)

            if guild_rec.get("user_name") != user_name or bonus_gained > 0:
                guild_rec["user_name"] = user_name
                if bonus_gained > 0:
                    profile["crystals"] = profile.get("crystals", 0) + bonus_gained
                g_att_map[u_key] = guild_rec
                save_data(data)

            today_server_count = sum(
                1 for rec in g_att_map.values()
                if isinstance(rec, dict) and rec.get("last_date") == today_str
            )
            today_order = int(guild_rec.get("today_order") or 0)
            checked_at = str(guild_rec.get("last_checked_at") or "")
            my_sekai_bonus = get_my_sekai_daily_bonus(profile)
            return {
                "already_checked": True,
                "guild_stats": guild_rec,
                "global_stats": global_att,
                "oshi": oshi_name,
                "checked_guild_name": guild_name,
                "crystals": profile.get("crystals", 0),
                "gained_crystals": bonus_gained,
                "added_crystals": bonus_gained,
                "milestone_bonus": bonus_gained,
                "my_sekai_bonus": my_sekai_bonus,
                "newly_claimed_milestones": newly_claimed,
                "month_days_count": month_days_cnt,
                "today_order": today_order,
                "today_server_count": max(1, today_server_count),
                "checked_at": checked_at,
                "checked_date": today_str,
            }

        # 1) 현재 서버(guild_id) 출석 기록 갱신 (서버별 독립 연속일/누적일 계산)
        already_today_others = sum(
            1 for uid, rec in g_att_map.items()
            if uid != u_key and isinstance(rec, dict) and rec.get("last_date") == today_str
        )
        today_order = already_today_others + 1
        today_server_count = today_order

        if guild_rec.get("last_date") == yesterday_str:
            new_guild_streak = guild_rec.get("streak", 0) + 1
        else:
            new_guild_streak = 1

        new_guild_total = guild_rec.get("total_days", 0) + 1
        new_guild_max = max(guild_rec.get("max_streak", 0), new_guild_streak)

        if today_str not in monthly_dates:
            monthly_dates.append(today_str)
            monthly_dates.sort()

        month_days_cnt = sum(1 for d in monthly_dates if d.startswith(ym_prefix))
        claimed_this_month = claimed_map.setdefault(ym_prefix, [])
        milestone_bonus = 0
        newly_claimed = []
        for m in ATTENDANCE_MILESTONES:
            if month_days_cnt >= m["days"] and m["days"] not in claimed_this_month:
                claimed_this_month.append(m["days"])
                milestone_bonus += m["reward"]
                newly_claimed.append(m)

        updated_guild_rec = {
            "total_days": new_guild_total,
            "streak": new_guild_streak,
            "max_streak": new_guild_max,
            "last_date": today_str,
            "last_checked_at": checked_at_str,
            "today_order": today_order,
            "user_name": user_name,
            "monthly_dates": monthly_dates,
            "claimed_milestones": claimed_map
        }
        g_att_map[u_key] = updated_guild_rec

        # 2) 통합 프로필(global_att) 출석 기록 갱신 (동일 날짜에는 1일만 증가하도록 cap 적용)
        is_first_global_today = (global_att.get("last_reward_date") != today_str and global_att.get("last_date") != today_str)
        if global_att.get("last_date") != today_str:
            if global_att.get("last_date") == yesterday_str:
                global_att["streak"] = global_att.get("streak", 0) + 1
            else:
                global_att["streak"] = 1
            global_att["last_date"] = today_str
            global_att["total_days"] = global_att.get("total_days", 0) + 1

        global_att["total_days"] = max(global_att.get("total_days", 0), new_guild_total)
        global_att["streak"] = max(global_att.get("streak", 1), new_guild_streak)
        global_att["max_streak"] = max(global_att.get("max_streak", 0), global_att["streak"], new_guild_max)
        global_att["user_name"] = user_name
        global_att["last_guild_name"] = guild_name

        # 3) 일일 전역 첫 출석 시 기본 +100💎 + 마이세카이 패시브 이자 + 생활 보너스 전액 지급
        #    같은 날 타 서버 추가 출석 시 서버별 도장·연속일은 정상 기록하되, 중복 펌핑 방지를 위해 활동 보너스(+20💎, 일 최대 2회)만 지급
        if global_att.get("extra_reward_date") != today_str:
            global_att["extra_reward_date"] = today_str
            global_att["extra_reward_count"] = 0

        if is_first_global_today:
            global_att["last_reward_date"] = today_str
            base_att_cry = 100
            my_sekai_bonus = get_my_sekai_daily_bonus(profile)
            life_bonus = 0
            life_bonus_reasons = []
            try:
                import life_core
                life_bonus, life_bonus_reasons = life_core.consume_attendance_life_bonus(data, guild_id, user_id, user_name)
            except Exception:
                life_bonus, life_bonus_reasons = 0, []
            total_gained = base_att_cry + my_sekai_bonus + milestone_bonus + life_bonus
        else:
            my_sekai_bonus = 0
            life_bonus = 0
            life_bonus_reasons = []
            extra_used = int(global_att.get("extra_reward_count", 0) or 0)
            cross_guild_bonus = 20 if extra_used < 2 else 0
            if cross_guild_bonus > 0:
                global_att["extra_reward_count"] = extra_used + 1
            total_gained = cross_guild_bonus + milestone_bonus
        profile["crystals"] = profile.get("crystals", 0) + total_gained

        save_data(data)
        return {
            "already_checked": False,
            "guild_stats": updated_guild_rec,
            "global_stats": global_att,
            "oshi": oshi_name,
            "checked_guild_name": guild_name,
            "crystals": profile["crystals"],
            "gained_crystals": total_gained,
            "added_crystals": total_gained,
            "milestone_bonus": milestone_bonus,
            "my_sekai_bonus": my_sekai_bonus,
            "life_bonus": life_bonus,
            "life_bonus_reasons": life_bonus_reasons,
            "newly_claimed_milestones": newly_claimed,
            "month_days_count": month_days_cnt,
            "cross_guild_reduced": not is_first_global_today,
            "today_order": today_order,
            "today_server_count": today_server_count,
            "checked_at": checked_at_str,
            "checked_date": today_str,
        }


execute_daily_attendance = process_user_attendance


def build_monthly_attendance_calendar(
    guild_id: int,
    guild_name: str,
    user_id: int,
    user_name: str = "",
    year: int | None = None,
    month: int | None = None,
) -> dict:
    """
    지정 월(기본: 이번 달 KST 기준, 최근 12개월 범위) 출석 날짜를 고정폭 달력(Grid)으로 렌더링하고,
    월간 출석 목표(7일/14일/21일/28일) 달성 현황을 반환합니다.
    """
    with _DATA_LOCK:
        data = load_data()
        g_key = str(guild_id or 0)
        u_key = str(user_id)
        now = datetime.datetime.now(KST)
        today_str = now.strftime("%Y-%m-%d")

        cur_ym_idx = now.year * 12 + (now.month - 1)
        min_ym_idx = cur_ym_idx - 11
        if year is not None and month is not None:
            try:
                req_y = int(year)
                req_m = int(month)
                if 1 <= req_m <= 12:
                    target_ym_idx = max(min_ym_idx, min(cur_ym_idx, req_y * 12 + (req_m - 1)))
                else:
                    target_ym_idx = cur_ym_idx
            except Exception:
                target_ym_idx = cur_ym_idx
        else:
            target_ym_idx = cur_ym_idx

        target_year, target_month_zero = divmod(target_ym_idx, 12)
        target_month = target_month_zero + 1
        is_current_month = (target_year == now.year and target_month == now.month)
        can_prev = (target_ym_idx > min_ym_idx)
        can_next = (target_ym_idx < cur_ym_idx)
        target_ym_prefix = f"{target_year:04d}-{target_month:02d}"
        days_in_month = calendar.monthrange(target_year, target_month)[1]

        profile = copy.deepcopy(safe_get_dict(data, "user_profiles", u_key))
        g_att_map = safe_get_dict(data, "guild_attendance", g_key)
        raw_guild_rec = g_att_map.get(u_key)
        guild_rec = copy.deepcopy(raw_guild_rec) if isinstance(raw_guild_rec, dict) else {
            "total_days": 0,
            "streak": 0,
            "max_streak": 0,
            "last_date": "",
            "user_name": user_name,
            "monthly_dates": [],
            "claimed_milestones": {}
        }
        monthly_dates, claimed_map = _ensure_guild_monthly_record(guild_rec, today_str)

        attended_days_set = set()
        for d_str in monthly_dates:
            if d_str.startswith(target_ym_prefix):
                try:
                    attended_days_set.add(int(d_str.split("-")[2]))
                except Exception:
                    pass

        checked_today = (today_str in monthly_dates) or (guild_rec.get("last_date") == today_str)
        today_server_count = sum(
            1 for rec in g_att_map.values()
            if isinstance(rec, dict) and rec.get("last_date") == today_str
        )

        cal = calendar.Calendar(firstweekday=6)  # 일요일 시작 달력
        weeks = cal.monthdayscalendar(target_year, target_month)

        cal_rows = [
            " 일   월   화   수   목   금   토 ",
            "----------------------------------",
        ]
        for week in weeks:
            row_cells = []
            for day_num in week:
                if day_num == 0:
                    row_cells.append("    ")
                elif day_num in attended_days_set:
                    if is_current_month and day_num == now.day:
                        row_cells.append(f"*{day_num:02d}*")
                    else:
                        row_cells.append(f"[{day_num:02d}]")
                else:
                    if is_current_month and day_num == now.day:
                        row_cells.append(f"<{day_num:02d}>")
                    else:
                        row_cells.append(f" {day_num:02d} ")
            cal_rows.append(" ".join(row_cells))

        month_count = len(attended_days_set)
        month_rate = (month_count / days_in_month) * 100.0 if days_in_month > 0 else 0.0
        filled = min(10, int(month_rate // 10))
        month_bar = ("🟩" * filled) + ("⬜" * max(0, 10 - filled)) + f" **{month_rate:.1f}%** (`{month_count}/{days_in_month}일`)"

        claimed_list = claimed_map.get(target_ym_prefix, []) if isinstance(claimed_map.get(target_ym_prefix), list) else []
        if is_current_month:
            claimed_list = claimed_map.setdefault(target_ym_prefix, [])
        new_bonus = 0
        milestone_items = []
        for m in ATTENDANCE_MILESTONES:
            target_d = m["days"]
            is_achieved = month_count >= target_d
            if is_current_month and is_achieved and target_d not in claimed_list:
                claimed_list.append(target_d)
                new_bonus += m["reward"]
            is_claimed = (target_d in claimed_list) or is_achieved
            rem_d = max(0, target_d - month_count)
            milestone_items.append({
                "days": target_d,
                "reward": m["reward"],
                "title": m["title"],
                "emoji": m["emoji"],
                "achieved": is_claimed,
                "remaining_days": rem_d
            })

        if is_current_month and new_bonus > 0:
            profile["crystals"] = profile.get("crystals", 0) + new_bonus
            g_att_map[u_key] = guild_rec
            save_data(data)

        return {
            "year": target_year,
            "month": target_month,
            "today_day": now.day,
            "days_in_month": days_in_month,
            "attended_days": sorted(attended_days_set),
            "month_count": month_count,
            "month_rate": month_rate,
            "month_bar": month_bar,
            "calendar_text": "\n".join(cal_rows),
            "milestones": milestone_items,
            "guild_stats": guild_rec,
            "global_stats": profile.get("attendance", {}),
            "crystals": profile.get("crystals", 0),
            "checked_today": checked_today,
            "guild_name": guild_name,
            "is_current_month": is_current_month,
            "can_prev": can_prev,
            "can_next": can_next,
            "today_server_count": today_server_count,
        }


def get_attendance_galaxy_bar(total_days: int) -> str:
    """다음 출석 목표(7일, 14일, 30일, 50일, 100일, 200일, 365일...)까지의 은하수 진행률 바 생성"""
    milestones = [7, 14, 30, 50, 100, 200, 365, 500, 1000]
    target = next((m for m in milestones if total_days < m), ((total_days // 100) + 1) * 100)
    prev = 0
    for m in milestones:
        if m < target:
            prev = m
        else:
            break

    span = max(1, target - prev)
    prog = max(0, total_days - prev)
    percent = min(100.0, max(0.0, (prog / span) * 100))
    filled_count = min(9, int(percent // 10))
    empty_count = max(0, 10 - filled_count - 1)
    bar = ("🌌" * filled_count) + "🌠" + ("🌑" * empty_count)
    return f"{bar} **{int(percent)}%** (다음 목표 `{target}일`까지 `{target - total_days}일`)"


# ==========================================
# 3-1. 은하수 잔디 심기 (To-Do 트래커) 헬퍼 함수
# ==========================================
def ensure_user_todo_today(profile: dict, today_override: Optional[str] = None) -> dict:
    """날짜가 바뀌었으면 이전 날의 기록을 history에 보존하고 오늘 날짜의 할 일 목록을 준비"""
    today_str = today_override or get_today_str()
    todo = ensure_dict_path(profile, "todo")
    todo.setdefault("date", today_str)
    history = ensure_dict_path(todo, "history")
    tasks_list = todo.get("tasks")
    if not isinstance(tasks_list, list):
        tasks_list = []
        todo["tasks"] = tasks_list

    def _merge_history(d_key: str, d_cnt: int, t_cnt: int):
        rec = dict(as_dict(history.get(d_key)))
        rec["done"] = d_cnt
        rec["total"] = t_cnt
        history[d_key] = rec

    if todo.get("date") != today_str:
        old_date = todo.get("date")
        if old_date and tasks_list:
            done_cnt = sum(1 for t in tasks_list if isinstance(t, dict) and t.get("done"))
            _merge_history(old_date, done_cnt, len(tasks_list))
        todo["date"] = today_str
        todo["tasks"] = []
        todo["recurring_applied_date"] = ""
    else:
        done_cnt = sum(1 for t in tasks_list if isinstance(t, dict) and t.get("done"))
        _merge_history(today_str, done_cnt, len(tasks_list))

    rec_list = todo.get("recurring")
    if isinstance(rec_list, list) and rec_list and todo.get("recurring_applied_date") != today_str:
        try:
            wd = datetime.datetime.strptime(today_str, "%Y-%m-%d").weekday()
        except Exception:
            wd = datetime.datetime.now(KST).weekday()
        cur_tasks = todo.setdefault("tasks", [])
        existing_texts = {
            str(t.get("title") or t.get("text") or "").strip()
            for t in cur_tasks
            if isinstance(t, dict)
        }
        for item in rec_list:
            if not isinstance(item, dict):
                continue
            txt = str(item.get("text") or item.get("title") or "").strip()
            if not txt or txt in existing_texts:
                continue
            sched = str(item.get("schedule") or "daily")
            if sched == "daily" or (sched == "weekday" and wd < 5) or (sched == "weekend" and wd >= 5):
                if len(cur_tasks) < 25:
                    cur_tasks.append({"title": txt, "done": False, "recurring": True})
                    existing_texts.add(txt)
        todo["recurring_applied_date"] = today_str
        done_cnt = sum(1 for t in cur_tasks if isinstance(t, dict) and t.get("done"))
        _merge_history(today_str, done_cnt, len(cur_tasks))

    if len(history) > 35:
        for k in sorted(history.keys())[:-30]:
            del history[k]

    return todo


def sync_todo_history_today(todo: dict, *, cleared_done_delta: int = 0):
    today_str = get_today_str()
    raw_tasks = todo.get("tasks")
    tasks_list = raw_tasks if isinstance(raw_tasks, list) else []
    done_cnt = sum(1 for t in tasks_list if isinstance(t, dict) and t.get("done"))
    hist = ensure_dict_path(todo, "history")
    rec = dict(as_dict(hist.get(today_str)))
    prev_done = int(rec.get("done", 0) or 0)
    prev_total = int(rec.get("total", 0) or 0)
    cleared_done = max(0, int(rec.get("cleared_done", 0) or 0)) + max(0, int(cleared_done_delta or 0))
    if cleared_done_delta == 0 and done_cnt < prev_done and len(tasks_list) < prev_total:
        cleared_done = max(cleared_done, prev_done - done_cnt)
    eff_done = done_cnt + cleared_done
    eff_total = len(tasks_list) + cleared_done
    rec["cleared_done"] = cleared_done
    rec["done"] = eff_done
    rec["total"] = max(eff_total, eff_done)
    hist[today_str] = rec


def get_todo_galaxy_grass(profile: dict) -> tuple[str, str]:
    """최근 7일간의 은하수 잔디(🟪 하드코어 완주 / 🌌 일반 100% / 🌠 진행중 / 🌑 미달성) 요약 줄과 상세 내역 문자열 반환"""
    today_str = get_today_str()
    todo = as_dict(profile.get("todo"))
    history = dict(as_dict(todo.get("history")))
    raw_tasks = todo.get("tasks")
    tasks_list = raw_tasks if isinstance(raw_tasks, list) else []
    old_date = todo.get("date")
    if old_date == today_str:
        done_cnt = sum(1 for t in tasks_list if isinstance(t, dict) and t.get("done"))
        prev_rec = as_dict(history.get(today_str))
        cleared_done = max(0, int(prev_rec.get("cleared_done", 0) or 0))
        eff_done = max(done_cnt + cleared_done, int(prev_rec.get("done", 0) or 0) if (not tasks_list and prev_rec.get("done")) else 0)
        eff_total = max(len(tasks_list) + cleared_done, eff_done)
        history[today_str] = {**prev_rec, "done": eff_done, "total": eff_total}
    elif old_date and tasks_list:
        done_cnt = sum(1 for t in tasks_list if isinstance(t, dict) and t.get("done"))
        prev_rec = as_dict(history.get(old_date))
        cleared_done = max(0, int(prev_rec.get("cleared_done", 0) or 0))
        history[old_date] = {**prev_rec, "done": done_cnt + cleared_done, "total": len(tasks_list) + cleared_done}
    today_date = datetime.datetime.now(KST).date()

    blocks = []
    detail_lines = []
    perfect_days = 0

    for offset in range(6, -1, -1):
        d_obj = today_date - datetime.timedelta(days=offset)
        d_str = d_obj.strftime("%Y-%m-%d")
        mm_dd = d_obj.strftime("%m/%d")
        rec = as_dict(history.get(d_str)) or {"done": 0, "total": 0}
        done_c = rec.get("done", 0)
        tot_c = rec.get("total", 0)

        if rec.get("hardcore_completed"):
            icon = "🟪"
            perfect_days += 1
            h_mins = rec.get("hardcore_mins", 50)
            h_topic = rec.get("hardcore_topic", "집중 스터디")
            status_txt = f"`{done_c}/{tot_c}` + 🟪 **하드코어 {h_mins}분 완주** ({h_topic})"
        elif tot_c > 0 and done_c >= tot_c:
            icon = "🌌"
            perfect_days += 1
            status_txt = f"`{done_c}/{tot_c}` (100% ✨)"
        elif done_c > 0:
            icon = "🌠"
            pct = int((done_c / tot_c) * 100) if tot_c > 0 else 0
            status_txt = f"`{done_c}/{tot_c}` ({pct}%)"
        else:
            icon = "🌑"
            status_txt = f"`0/{tot_c}`" if tot_c > 0 else "`미등록`"

        blocks.append(icon)
        today_mark = " **(오늘)**" if offset == 0 else ""
        detail_lines.append(f"{icon} `{mm_dd}` : {status_txt}{today_mark}")

    grass_bar = "".join(blocks) + f" (최근 7일 완주: **`{perfect_days}일`**)"
    return grass_bar, "\n".join(detail_lines)


# ==========================================
# 4. 프로세카 확률 계산, 가챠(뽑기), 잠금, 중복 변환, 카드 교환 및 선물 엔진
# ==========================================
def resolve_proseka_character_names(raw_char: str | None) -> str | None:
    """
    입력된 캐릭터 이름(단일 또는 쉼표 구분, 성 생략 약칭 예: '카나데', '미쿠, 루카')을
    공식 캐릭터 전체 이름(CHARACTER_MAP 기준)으로 정규화합니다.
    """
    s = str(raw_char or "").strip()
    if not s or s.upper() in ("NONE", "해제", "초기화", "전체"):
        return None
    parts = [p.strip() for p in s.replace("/", ",").split(",") if p.strip()]
    resolved: list[str] = []
    all_names = [info["name"] for info in CHARACTER_MAP.values() if isinstance(info, dict) and info.get("name")]
    for p in parts:
        p_low = p.lower()
        exact = next((nm for nm in all_names if nm.lower() == p_low), None)
        if exact:
            if exact not in resolved:
                resolved.append(exact)
            continue
        partial = next(
            (
                nm for nm in all_names
                if p_low in nm.lower() or p_low == nm.split()[-1].lower()
            ),
            None,
        )
        target = partial or p
        if target not in resolved:
            resolved.append(target)
    return ", ".join(resolved) if resolved else None


def is_card_pickup(card, pickup_cfg):
    cfg = as_dict(pickup_cfg)
    p_card_ids = cfg.get("card_ids") or []
    p_unit = cfg.get("unit")
    p_char = cfg.get("character")

    if p_card_ids:
        if int(card.get("id", 0)) in {int(x) for x in p_card_ids}:
            return True
        if not p_unit and not p_char:
            return False

    if not p_unit and not p_char:
        return False

    unit_match = True
    char_match = True
    if p_unit:
        unit_match = (card["unit"] == p_unit or card.get("support_unit") == p_unit)
    if p_char:
        c_name = str(card.get("char_name") or "").strip()
        c_low = c_name.lower()
        c_short = c_name.split()[-1].lower() if c_name else ""
        targets = [t.strip() for t in str(p_char).replace("/", ",").split(",") if t.strip()]
        char_match = any(
            t.lower() == c_low or t.lower() == c_short or t.lower() in c_low
            for t in targets
        )
    return unit_match and char_match


def format_pickup_summary(pickup_cfg: dict | None) -> str:
    """현재 적용된 픽업 설정을 임베드/푸터 표시용 한 줄 문자열로 반환"""
    cfg = as_dict(pickup_cfg)
    ev_name = cfg.get("event_name")
    card_ids = cfg.get("card_ids") or []
    p_unit = cfg.get("unit")
    p_char = cfg.get("character")
    if ev_name and card_ids:
        return f"🎪 이벤트 [{ev_name}] (★4 {len(card_ids)}종 픽업)"
    if ev_name and p_unit:
        return f"🎪 이벤트 [{ev_name}] (유닛: {p_unit})"
    if p_unit or p_char:
        return f"유닛({p_unit or '없음'}) / 캐릭터({p_char or '없음'})"
    return "미지정 (전체 동일)"


def get_active_proseka_banner(pickup_cfg: dict | None = None) -> str:
    """현재 전역 설정된 프로세카 가챠 배너 키('normal' | 'fes' | 'birthday')를 반환합니다."""
    cfg = as_dict(pickup_cfg) if pickup_cfg is not None else as_dict(get_cached_data().get("gacha_pickup"))
    b_type = cfg.get("banner_type", "normal")
    return b_type if b_type in BANNER_CONFIGS else "normal"


def sync_gacha_pickup_to_live_event() -> tuple[bool, str, dict]:
    """실시간 한섭(KR) 진행 중 이벤트에 맞춰 가챠 픽업(gacha_pickup)을 자동 연동합니다."""
    info = fetch_live_event_and_gacha_info("kr")
    ev = info.get("event") if isinstance(info, dict) else None
    if not isinstance(ev, dict):
        return False, "현재 한국 서버 이벤트 정보를 불러오지 못했습니다. 잠시 후 다시 시도해 주세요.", {}

    ev_id = ev.get("id")
    ev_name = ev.get("name", "진행 중 이벤트")
    ev_start = ev.get("startAt", 0)
    ev_unit_raw = ev.get("unit", "")
    ev_unit = UNIT_MAP.get(ev_unit_raw) if ev_unit_raw and ev_unit_raw != "none" else None

    card_map = {int(c["id"]): c for c in PROSEKA_KR_CARDS if isinstance(c, dict) and c.get("id")}
    matched_ids: list[int] = []

    raw_event_cards = fetch_json_with_fallback(KR_EVENT_CARDS_URLS) or []
    if isinstance(raw_event_cards, list):
        for ec in raw_event_cards:
            if not isinstance(ec, dict) or ec.get("eventId") != ev_id:
                continue
            cid = ec.get("cardId")
            if cid and int(cid) in card_map and card_map[int(cid)].get("star_num", 1) >= 4:
                if int(cid) not in matched_ids:
                    matched_ids.append(int(cid))

    # 이벤트 시작 시점과 일치하는 실시간 이벤트 가챠 배너의 픽업 카드도 보조 확인
    for g in (info.get("gachas") or []):
        if not isinstance(g, dict):
            continue
        g_start = g.get("startAt", 0)
        if ev_start and abs(g_start - ev_start) <= 86400 * 1000:
            for gp in (g.get("gachaPickups") or []):
                if not isinstance(gp, dict):
                    continue
                cid = gp.get("cardId")
                if cid and int(cid) in card_map and card_map[int(cid)].get("star_num", 1) >= 4:
                    if int(cid) not in matched_ids:
                        matched_ids.append(int(cid))

    if not matched_ids and not ev_unit:
        return False, f"이벤트 `[{ev_name}]`에서 픽업 대상 카드 또는 유닛 정보를 찾지 못했습니다.", {}

    labels = [
        f"{card_map[cid]['rarity_label']} [{card_map[cid]['prefix']}] {card_map[cid]['char_name']}"
        for cid in matched_ids if cid in card_map
    ]

    now_dt = datetime.datetime.now(KST)
    pickup_obj = {
        "unit": None if matched_ids else ev_unit,
        "character": None,
        "card_ids": matched_ids,
        "event_id": ev_id,
        "event_name": ev_name,
        "event_status": info.get("event_status", "진행 중"),
        "pickup_card_labels": labels,
        "include_limited": True,
        "synced_at": now_dt.strftime("%Y-%m-%d %H:%M"),
        "updated_at": now_dt.isoformat(),
    }

    with _DATA_LOCK:
        data = load_data()
        prev_banner = as_dict(data.get("gacha_pickup")).get("banner_type", "normal")
        if prev_banner not in BANNER_CONFIGS:
            prev_banner = "normal"
        pickup_obj["banner_type"] = prev_banner
        data["gacha_pickup"] = copy.deepcopy(pickup_obj)
        save_data(data)

    return True, f"🎯 현재 한섭 이벤트 [**{ev_name}**]에 맞춰 픽업 설정이 자동 연동되었습니다!", pickup_obj


def get_today_birthday_characters(now_dt: datetime.datetime | None = None) -> list[dict]:
    """오늘(KST 기준) 생일인 프로세카 캐릭터 목록을 반환합니다."""
    now = now_dt or datetime.datetime.now(KST)
    md = (now.month, now.day)
    result = []
    for cid, bday in CHARACTER_BIRTHDAYS.items():
        if bday == md:
            cinfo = CHARACTER_MAP.get(cid, {})
            result.append({
                "char_id": cid,
                "char_name": cinfo.get("name", f"캐릭터 #{cid}"),
                "unit": cinfo.get("unit", ""),
                "month": bday[0],
                "day": bday[1],
            })
    return result


def _is_banner_pickup(card: dict, pickup_cfg: dict, banner_type: str = "normal", current_month: int | None = None) -> bool:
    if banner_type == "fes":
        lbl = card.get("limit_label", "")
        if "페스" in lbl:
            return True
        return is_card_pickup(card, pickup_cfg)
    elif banner_type == "birthday":
        if card.get("rarity_type") == "rarity_birthday":
            if current_month:
                cid = card.get("char_id")
                bday = CHARACTER_BIRTHDAYS.get(cid)
                if bday and bday[0] == current_month:
                    return True
            return True
        return False
    return is_card_pickup(card, pickup_cfg)


def calculate_card_probabilities(pickup_cfg, banner_type: str = "normal"):
    b_key = banner_type if banner_type in BANNER_CONFIGS else "normal"
    b_cfg = BANNER_CONFIGS[b_key]
    include_lim = True if b_key in ("fes", "birthday") else pickup_cfg.get("include_limited", True)
    gacha_cards = [
        c for c in PROSEKA_KR_CARDS
        if c.get("rarity_type") != "rarity_1" and int(c.get("star_num", 2)) >= 2
    ]
    pool = [c for c in gacha_cards if include_lim or not c["is_limited"]]
    if not pool:
        pool = list(gacha_cards)

    tier_groups = {"top": [], "mid": [], "low": []}
    for c in pool:
        if c["rarity_type"] in ("rarity_4", "rarity_birthday"):
            tier_groups["top"].append(c)
        elif c["rarity_type"] == "rarity_3":
            tier_groups["mid"].append(c)
        elif c["rarity_type"] == "rarity_2" or int(c.get("star_num", 0)) == 2:
            tier_groups["low"].append(c)

    tier_rates = {
        "top": b_cfg["top_rate"],
        "mid": b_cfg["mid_rate"],
        "low": b_cfg["low_rate"],
    }
    now_kst = datetime.datetime.now(KST)
    cur_month = now_kst.month
    today_bday_ids = {b["char_id"] for b in get_today_birthday_characters(now_kst)}
    result_list = []

    for tier_key, cards in tier_groups.items():
        if not cards:
            continue
        total_tier_prob = tier_rates[tier_key]

        if b_key == "birthday" and tier_key == "top":
            # 생일 가챠: 당일 생일 캐릭터 최우선 픽업 강조 + 이달의 생일 + 전체 생일카드
            bday_cards = [c for c in cards if c.get("rarity_type") == "rarity_birthday"]
            today_bdays = [c for c in bday_cards if c.get("char_id") in today_bday_ids] if today_bday_ids else []
            month_bdays = [c for c in bday_cards if CHARACTER_BIRTHDAYS.get(c.get("char_id"), (0, 0))[0] == cur_month and c not in today_bdays]
            other_bdays = [c for c in bday_cards if c not in today_bdays and c not in month_bdays]
            non_bdays = [c for c in cards if c.get("rarity_type") != "rarity_birthday"]

            if bday_cards and non_bdays:
                if today_bdays and (month_bdays or other_bdays):
                    t_each = (total_tier_prob * 0.45) / len(today_bdays)
                    rem_bdays = month_bdays + other_bdays
                    r_each = (total_tier_prob * 0.35) / len(rem_bdays)
                    n_each = (total_tier_prob * 0.20) / len(non_bdays)
                    for c in cards:
                        item = dict(c)
                        if c in today_bdays:
                            item["prob"] = t_each
                            item["is_pickup"] = True
                        elif c in rem_bdays:
                            item["prob"] = r_each
                            item["is_pickup"] = True
                        else:
                            item["prob"] = n_each
                            item["is_pickup"] = False
                        result_list.append(item)
                elif month_bdays and other_bdays:
                    m_each = (total_tier_prob * 0.45) / len(month_bdays)
                    o_each = (total_tier_prob * 0.35) / len(other_bdays)
                    n_each = (total_tier_prob * 0.20) / len(non_bdays)
                    for c in cards:
                        item = dict(c)
                        if c in month_bdays:
                            item["prob"] = m_each
                            item["is_pickup"] = True
                        elif c in other_bdays:
                            item["prob"] = o_each
                            item["is_pickup"] = True
                        else:
                            item["prob"] = n_each
                            item["is_pickup"] = False
                        result_list.append(item)
                else:
                    b_each = (total_tier_prob * 0.80) / len(bday_cards)
                    n_each = (total_tier_prob * 0.20) / len(non_bdays)
                    for c in cards:
                        is_p = (c.get("rarity_type") == "rarity_birthday")
                        item = dict(c)
                        item["prob"] = b_each if is_p else n_each
                        item["is_pickup"] = is_p
                        result_list.append(item)
                continue

        pickup_cards = [c for c in cards if _is_banner_pickup(c, pickup_cfg, b_key, cur_month)]
        normal_cards = [c for c in cards if not _is_banner_pickup(c, pickup_cfg, b_key, cur_month)]

        if pickup_cards and normal_cards:
            pickup_share = total_tier_prob * 0.50
            normal_share = total_tier_prob * 0.50
            p_each = pickup_share / len(pickup_cards)
            n_each = normal_share / len(normal_cards)
            for c in cards:
                is_p = _is_banner_pickup(c, pickup_cfg, b_key, cur_month)
                prob = p_each if is_p else n_each
                item = dict(c)
                item["prob"] = prob
                item["is_pickup"] = is_p
                result_list.append(item)
        else:
            each_prob = total_tier_prob / len(cards)
            for c in cards:
                is_p = _is_banner_pickup(c, pickup_cfg, b_key, cur_month)
                item = dict(c)
                item["prob"] = each_prob
                item["is_pickup"] = is_p
                result_list.append(item)

    result_list.sort(key=lambda x: (not x["is_pickup"], -x["star_num"], x["char_id"], x["id"]))
    return result_list


def draw_proseka_cards(pickup_cfg, count=1, banner_type: str = "normal"):
    prob_cards = calculate_card_probabilities(pickup_cfg, banner_type=banner_type)
    if not prob_cards:
        return []

    weights = [c["prob"] for c in prob_cards]
    drawn = [dict(c) for c in random.choices(prob_cards, weights=weights, k=count)]

    if count >= 10 and not any(c["star_num"] >= 3 for c in drawn):
        high_pool = [c for c in prob_cards if c["star_num"] >= 3]
        if high_pool:
            high_weights = [c["prob"] for c in high_pool]
            drawn[-1] = dict(random.choices(high_pool, weights=high_weights, k=1)[0])

    for c in drawn:
        cid_str = str(c.get("id"))
        if cid_str in PROSEKA_KR_COSTUMES:
            c["costume"] = dict(PROSEKA_KR_COSTUMES[cid_str])

    return drawn


def annotate_drawn_is_new(guild_id: int, user_id: int, drawn_cards: list) -> list:
    """실제 저장 없이도 현재 보관함 기준으로 NEW! 여부를 표시합니다 (연습/운명 미리보기용)."""
    data = load_data()
    u_key = str(user_id)
    user_cards = safe_get_dict(data, "gacha_users", GLOBAL_GACHA_BUCKET, u_key, "cards")
    seen_in_pull = set()
    for c in drawn_cards:
        cid_str = str(c["id"])
        is_new = (cid_str not in user_cards) and (cid_str not in seen_in_pull)
        c["is_new"] = is_new
        seen_in_pull.add(cid_str)
    return drawn_cards


def get_proseka_user_total_pulls(u_data: dict | None) -> int:
    """
    유저의 프로세카 누적 뽑기 횟수를 안전하게 반환합니다.
    - 명시적으로 누적된 total_pulls를 우선 사용하되, 레거시 데이터(보유 카드 총수량)보다 낮아지지 않도록 보정합니다.
    """
    if not isinstance(u_data, dict):
        return 0
    cards_map = as_dict(u_data.get("cards"))
    cards_sum = sum(
        max(1, _safe_card_int(c.get("count"), 1))
        for c in cards_map.values()
        if isinstance(c, dict)
    )
    # 등록 시 기본 지급된 ★1 카드는 뽑기 횟수로 계산하지 않습니다.
    cards_sum = max(0, cards_sum - max(0, _safe_card_int(u_data.get("starter_grant_count"), 0)))
    stored = max(0, _safe_card_int(u_data.get("total_pulls"), 0))
    return max(stored, cards_sum)


def is_proseka_gacha_registered(guild_id: int, user_id: int, data: dict | None = None) -> bool:
    """프로세카 가챠 등록 여부 확인 (등록 완료 시에만 True)."""
    src = data if isinstance(data, dict) else get_cached_data_ro()
    u_obj = safe_get_dict(src, "gacha_users", GLOBAL_GACHA_BUCKET, str(user_id))
    return bool(u_obj and u_obj.get("registered"))


def register_proseka_gacha_user(guild_id: int, user_id: int, user_name: str = "") -> tuple[bool, str, int]:
    """프로세카 가챠 등록: 등록 플래그를 세우고 ★1 카드를 전부 1장씩 기본 지급합니다 (1회 한정)."""
    with _DATA_LOCK:
        data = load_data()
        u_obj = ensure_dict_path(data, "gacha_users", GLOBAL_GACHA_BUCKET, str(user_id))
        if u_obj.get("registered") and u_obj.get("starter_granted"):
            return False, "이미 프로세카 가챠에 등록되어 있습니다!", 0
        user_cards = ensure_dict_path(u_obj, "cards")
        starters = [
            _attach_costume_meta(dict(c)) for c in PROSEKA_KR_CARDS
            if c.get("rarity_type") == "rarity_1" and str(c.get("id")) not in user_cards
        ]
        if starters:
            _save_pulled_cards_in_data(data, guild_id, user_id, starters, increment_pulls=False)
        u_obj["starter_grant_count"] = max(0, _safe_card_int(u_obj.get("starter_grant_count"), 0)) + len(starters)
        u_obj["registered"] = True
        u_obj["starter_granted"] = True
        u_obj.setdefault("registered_at", get_now_datetime_str())
        save_data(data)
    return True, f"프로세카 가챠 등록 완료! ★1 카드 `{len(starters)}장`이 보관함에 기본 지급되었습니다.", len(starters)


def build_proseka_guild_ranking_stats(data: dict, guild_id: int) -> tuple[int, list[dict]]:
    """서버별 프로세카 가챠 랭킹 통계를 일관된 기준으로 집계합니다 (초기 조회·새로고침 공용)."""
    guild_users = safe_get_dict(data, "gacha_users", GLOBAL_GACHA_BUCKET)
    total_db_cards = max(1, len(PROSEKA_KR_CARDS))
    stats_list: list[dict] = []

    for uid_str, u_data in guild_users.items():
        if not isinstance(u_data, dict):
            continue
        u_cards = [c for c in as_dict(u_data.get("cards")).values() if isinstance(c, dict)]
        pull_cnt = get_proseka_user_total_pulls(u_data)
        if not u_cards and pull_cnt <= 0:
            continue
        unique_cnt = len(u_cards)
        star4_cnt = sum(max(1, _safe_card_int(c.get("count"), 1)) for c in u_cards if c.get("rarity_type") == "rarity_4")
        bday_cnt = sum(max(1, _safe_card_int(c.get("count"), 1)) for c in u_cards if c.get("rarity_type") == "rarity_birthday")
        high_cnt = sum(max(1, _safe_card_int(c.get("count"), 1)) for c in u_cards if _safe_card_int(c.get("star_num"), 1) >= 4)
        stats_list.append({
            "uid": str(uid_str),
            "unique": unique_cnt,
            "rate": (unique_cnt / total_db_cards) * 100.0,
            "high": high_cnt,
            "star4": star4_cnt,
            "bday": bday_cnt,
            "pulls": pull_cnt,
        })

    return total_db_cards, stats_list


def _save_pulled_cards_in_data(
    data: dict,
    guild_id: int,
    user_id: int,
    drawn_cards: list,
    increment_pulls: bool = True,
) -> dict:
    u_key = str(user_id)

    u_obj = ensure_dict_path(data, "gacha_users", GLOBAL_GACHA_BUCKET, u_key)
    prev_total_pulls = get_proseka_user_total_pulls(u_obj)
    user_cards = ensure_dict_path(u_obj, "cards")
    now_str = get_now_datetime_str()

    for c in drawn_cards:
        cid_str = str(c["id"])
        if cid_str in user_cards and isinstance(user_cards[cid_str], dict):
            c["is_new"] = False
            user_cards[cid_str]["count"] = user_cards[cid_str].get("count", 1) + 1
            user_cards[cid_str]["last_obtained_at"] = now_str
            user_cards[cid_str].setdefault("locked", False)
            user_cards[cid_str].setdefault("level", 1)
            user_cards[cid_str].setdefault("awakened", False)
            user_cards[cid_str].setdefault("master_rank", 0)
            if c.get("assetbundleName"):
                user_cards[cid_str]["assetbundleName"] = c["assetbundleName"]
        else:
            c["is_new"] = True
            user_cards[cid_str] = {
                "id": c["id"],
                "char_id": c["char_id"],
                "char_name": c["char_name"],
                "unit": c["unit"],
                "support_unit": c.get("support_unit"),
                "rarity_type": c["rarity_type"],
                "rarity_label": c["rarity_label"],
                "star_num": c["star_num"],
                "prefix": c["prefix"],
                "attr": c["attr"],
                "limit_label": c["limit_label"],
                "is_limited": c["is_limited"],
                "assetbundleName": c.get("assetbundleName", ""),
                "obtained_at": now_str,
                "last_obtained_at": now_str,
                "count": 1,
                "level": 1,
                "awakened": False,
                "master_rank": 0,
                "locked": False
            }
    if increment_pulls:
        u_obj["total_pulls"] = prev_total_pulls + len(drawn_cards)
        s4_delta = sum(
            1 for c in drawn_cards
            if int(c.get("star_num", 0) or 0) >= 4 or str(c.get("rarity_type") or "") == "rarity_birthday"
        )
        if s4_delta > 0:
            u_obj["star4_pulls"] = max(0, int(u_obj.get("star4_pulls", 0) or 0)) + s4_delta
    return user_cards


def _record_hall_of_fame_in_data(data: dict, guild_id: int, user_id: int, drawn_cards: list, banner_type: str = "normal"):
    """서버별 최고 비틱 10연차 명예의 전당과 최근 픽업/★4 획득 로그를 기록합니다."""
    if not drawn_cards:
        return
    u_key = str(user_id)
    g_hof = ensure_dict_path(data, "gacha_hall_of_fame", GLOBAL_GACHA_BUCKET)
    user_best = ensure_dict_path(g_hof, "user_best_10pull")
    if not isinstance(g_hof.get("recent_pickup_logs"), list):
        g_hof["recent_pickup_logs"] = []
    if not isinstance(g_hof.get("recent_high_logs"), list):
        g_hof["recent_high_logs"] = []
    recent_pickup = g_hof["recent_pickup_logs"]
    recent_high = g_hof["recent_high_logs"]

    now_str = get_now_datetime_str()
    b_short = get_banner_meta(banner_type).get("short_name", banner_type)

    high_cards = [c for c in drawn_cards if isinstance(c, dict) and int(c.get("star_num", 0)) >= 4]
    if len(drawn_cards) >= 10 and high_cards:
        high_cnt = len(high_cards)
        pickup_cnt = sum(1 for c in high_cards if c.get("is_pickup"))
        star4_cnt = sum(1 for c in high_cards if c.get("rarity_type") == "rarity_4")
        bday_cnt = sum(1 for c in high_cards if c.get("rarity_type") == "rarity_birthday")
        prev = user_best.get(u_key)
        new_score = (high_cnt, pickup_cnt, star4_cnt)
        prev_score = (
            int(prev.get("high_count", 0)),
            int(prev.get("pickup_count", 0)),
            int(prev.get("star4_count", 0)),
        ) if isinstance(prev, dict) else (-1, -1, -1)

        if new_score >= prev_score:
            card_summaries = [
                f"{'🎯' if c.get('is_pickup') else ('🎂' if c.get('rarity_type') == 'rarity_birthday' else '🌟')}[{c.get('prefix', '')}] {c.get('char_name', '')}"
                for c in high_cards[:5]
            ]
            user_best[u_key] = {
                "uid": u_key,
                "high_count": high_cnt,
                "pickup_count": pickup_cnt,
                "star4_count": star4_cnt,
                "bday_count": bday_cnt,
                "banner": b_short,
                "cards": card_summaries,
                "achieved_at": now_str,
            }

    for c in high_cards:
        entry = {
            "uid": u_key,
            "card_id": c.get("id"),
            "label": f"[{c.get('prefix', '')}] {c.get('char_name', '')}",
            "rarity_type": c.get("rarity_type", "rarity_4"),
            "is_pickup": bool(c.get("is_pickup")),
            "banner": b_short,
            "obtained_at": now_str,
        }
        recent_high.insert(0, entry)
        if c.get("is_pickup"):
            recent_pickup.insert(0, entry)

    del recent_high[20:]
    del recent_pickup[20:]


def save_pulled_cards_to_user(guild_id: int, user_id: int, drawn_cards: list):
    """뽑은 카드를 내 캐릭터 보관함에 즉시 저장"""
    with _DATA_LOCK:
        data = load_data()
        user_cards = _save_pulled_cards_in_data(data, guild_id, user_id, drawn_cards)
        save_data(data)
        return user_cards


def save_real_pull_and_records(
    guild_id: int,
    user_id: int,
    drawn_cards: list,
    banner_type: str = "normal",
    add_badges: bool = True,
):
    """실제 뽑기 결과를 보관함에 저장하고 서버 명예의 전당·픽업 로그·가챠 배지를 원자적으로 갱신합니다."""
    with _DATA_LOCK:
        data = load_data()
        user_cards = _save_pulled_cards_in_data(data, guild_id, user_id, drawn_cards)
        if add_badges and drawn_cards:
            u_key = str(user_id)
            u_obj = ensure_dict_path(data, "gacha_users", GLOBAL_GACHA_BUCKET, u_key)
            u_obj["gacha_badges"] = max(0, _safe_card_int(u_obj.get("gacha_badges"), 0)) + len(drawn_cards)
        _record_hall_of_fame_in_data(data, guild_id, user_id, drawn_cards, banner_type=banner_type)
        save_data(data)
        return user_cards


def get_user_select_tickets(user_id: int, data: dict | None = None) -> int:
    """유저가 보유한 셀렉트 리스트 가챠 특수 티켓 수량을 반환합니다."""
    d = data if isinstance(data, dict) else load_data()
    prof = safe_get_dict(d, "user_profiles", str(user_id))
    return max(0, _safe_card_int(prof.get("select_list_tickets"), 0))


def adjust_user_select_tickets(
    user_id: int,
    delta: int,
    user_name: str = "",
    granted_by: int | None = None,
    reason: str = "",
) -> tuple[bool, str, int]:
    """[봇주인 전용] 특정 유저의 셀렉트 리스트 특수 티켓을 지급(+)하거나 회수(-)합니다."""
    delta_int = _safe_card_int(delta, 0)
    with _DATA_LOCK:
        data = load_data()
        u_key = str(user_id)
        prof = ensure_user_profile(data, u_key, user_name)
        cur = max(0, _safe_card_int(prof.get("select_list_tickets"), 0))
        if delta_int == 0:
            return True, f"현재 보유 중인 셀렉트 리스트 특수 티켓: **`{cur:,}장`**", cur
        new_val = max(0, cur + delta_int)
        actual_delta = new_val - cur
        prof["select_list_tickets"] = new_val
        logs = prof.get("select_ticket_logs")
        if not isinstance(logs, list):
            logs = []
            prof["select_ticket_logs"] = logs
        logs.insert(0, {
            "delta": actual_delta,
            "after": new_val,
            "by": str(granted_by or ""),
            "reason": (reason or "").strip()[:100],
            "at": get_now_datetime_str(),
        })
        del logs[20:]
        save_data(data)

    if actual_delta > 0:
        return True, f"🎟️ 셀렉트 리스트 특수 티켓 **`+{actual_delta:,}장`** 지급 완료! (현재 보유: **`{new_val:,}장`**)", new_val
    elif actual_delta < 0:
        return True, f"🎟️ 셀렉트 리스트 특수 티켓 **`{actual_delta:,}장`** 회수 완료! (현재 보유: **`{new_val:,}장`**)", new_val
    return True, f"ℹ️ 보유 티켓 변화 없음 (현재 보유: **`{new_val:,}장`**)", new_val


def list_select_ticket_holders(data: dict | None = None) -> list[dict]:
    """셀렉트 리스트 특수 티켓을 1장 이상 보유한 유저 목록을 반환합니다."""
    d = data if isinstance(data, dict) else load_data()
    profiles = as_dict(d.get("user_profiles"))
    holders = []
    for uid_str, prof in profiles.items():
        if not isinstance(prof, dict):
            continue
        t_cnt = max(0, _safe_card_int(prof.get("select_list_tickets"), 0))
        if t_cnt > 0:
            holders.append({
                "uid": str(uid_str),
                "name": str(prof.get("name") or f"User-{uid_str}"),
                "tickets": t_cnt,
            })
    holders.sort(key=lambda x: (-x["tickets"], x["name"]))
    return holders


def _render_segment_bar(value: int | float, seg_max: int | float = 50, slots: int = 5) -> str:
    """단일 구간의 진행률을 고정폭 유니코드 블록(█/▓/▒/░)으로 렌더링합니다."""
    mx = max(1e-9, float(seg_max))
    v = max(0.0, min(mx, float(value)))
    step = mx / max(1, slots)
    chars = []
    for i in range(slots):
        rem = v - (i * step)
        if rem >= step - 1e-9:
            chars.append("█")
        elif rem >= step * 0.5:
            chars.append("▓")
        elif rem > 1e-9:
            chars.append("▒")
        else:
            chars.append("░")
    return "".join(chars)


def format_progress_bar(value: int | float, max_value: int | float = 100, slots: int = 10) -> str:
    """범용 고정폭 진행 바(`[████▓░░░░░]`)를 반환합니다."""
    return f"`[{_render_segment_bar(value, max(1e-9, float(max_value)), slots=slots)}]`"


def format_pity_gauge_block(
    pity: int,
    hard_pity: int,
    *,
    soft_pity: int | None = None,
    status_tag: str = "",
    extra_line: str = "",
    slots: int = 10,
) -> str:
    """원신/스타레일 천장 스택을 PC·모바일 3줄 구조(수치 / 고정폭 바 / 소프트·확정 안내)로 포맷합니다."""
    p = max(0, int(pity))
    h = max(1, int(hard_pity))
    bar = format_progress_bar(min(p, h), h, slots=slots)
    rem_hard = max(0, h - p)
    tag_part = f" · {status_tag}" if status_tag else ""
    if soft_pity and p >= soft_pity:
        sub = f"└ 🔥 **소프트 천장 진입!** (`{soft_pity}+`) · 확정까지 `{rem_hard}회` 남음"
    elif soft_pity:
        rem_soft = max(0, soft_pity - p)
        sub = f"└ 소프트 천장(`{soft_pity}`)까지 `{rem_soft}회` · 확정까지 `{rem_hard}회` 남음"
    else:
        sub = f"└ 확정 천장까지 `{rem_hard}회` 남음"
    if extra_line:
        sub = f"{sub}\n{extra_line}"
    return f"**{p} / {h} 스택**{tag_part}\n{bar}\n{sub}"


def format_event_progress_bar(start_ms: int, end_ms: int) -> tuple[str, str]:
    """이벤트 시작/종료(ms) 기준 (진행 바 줄, 남은 시간 줄)을 반환합니다."""
    now_ms = int(time.time() * 1000)
    if now_ms < start_ms:
        rem_sec = max(0, (start_ms - now_ms) // 1000)
        d, rem = divmod(rem_sec, 86400)
        h, rem = divmod(rem, 3600)
        m, _ = divmod(rem, 60)
        return (
            f"{format_progress_bar(0, 100, slots=10)} **0%**",
            f"└ ⏳ 시작까지 `{d}일 {h}시간 {m}분` 남음",
        )
    if now_ms >= end_ms or end_ms <= start_ms:
        return (
            f"{format_progress_bar(100, 100, slots=10)} **100%**",
            "└ 🏁 이벤트가 종료되었습니다",
        )
    total_ms = end_ms - start_ms
    passed_ms = now_ms - start_ms
    percent = min(100.0, max(0.0, (passed_ms / total_ms) * 100.0))
    rem_sec = max(0, (end_ms - now_ms) // 1000)
    d, rem = divmod(rem_sec, 86400)
    h, rem = divmod(rem, 3600)
    m, _ = divmod(rem, 60)
    return (
        f"{format_progress_bar(percent, 100, slots=10)} **{int(percent)}%**",
        f"└ ⏱️ 남은 시간: `{d}일 {h}시간 {m}분`",
    )


def truncate_text(text: str, limit: int) -> str:
    """지정 길이를 초과할 경우 깔끔하게 말줄임표(…)를 붙여 자릅니다."""
    s = (text or "").strip()
    if len(s) <= limit:
        return s
    return s[: max(1, limit - 1)].rstrip() + "…"


def format_gacha_bonus_gauge_bar(gauge: int) -> str:
    """
    0~100pt 가챠 보너스 게이지를 전반(0~50pt ★4 확정) · 후반(50~100pt 픽업 ★4 확정)
    2구간 고정폭 프로그레스 바로 렌더링합니다.
    예: `[████░]` ⭐50 ▸ `[░░░░░]` 🎯100
    """
    g = max(0, min(GACHA_BONUS_MAX_PT, _safe_card_int(gauge, 0)))
    first_half = min(GACHA_BONUS_HALF_PT, g)
    second_half = max(0, g - GACHA_BONUS_HALF_PT)
    bar1 = _render_segment_bar(first_half, GACHA_BONUS_HALF_PT, slots=5)
    bar2 = _render_segment_bar(second_half, GACHA_BONUS_MAX_PT - GACHA_BONUS_HALF_PT, slots=5)
    mid_mark = "✅50" if g >= GACHA_BONUS_HALF_PT else "⭐50"
    end_mark = "✅100" if g >= GACHA_BONUS_MAX_PT else "🎯100"
    return f"`[{bar1}]` {mid_mark} ▸ `[{bar2}]` {end_mark}"


def format_gacha_badge_bar(badges: int, cost: int = GACHA_CEILING_BADGE_COST) -> str:
    """가챠 배지(0~200) 천장 진행도를 10칸 고정폭 프로그레스 바로 렌더링합니다."""
    b = max(0, _safe_card_int(badges, 0))
    c = max(1, _safe_card_int(cost, GACHA_CEILING_BADGE_COST))
    mark = "✅" if b >= c else "🏅"
    return f"`[{_render_segment_bar(min(b, c), c, slots=10)}]` {mark}{c}"


def format_gacha_pity_display(
    pity_info: dict,
    *,
    show_zero_tickets: bool = False,
) -> tuple[str, str]:
    """
    가챠 보너스 게이지 & 200배지 천장 현황을 디스코드 임베드(PC·모바일) 가독성에
    최적화된 3줄 구조(수치 헤더 / 고정폭 바 / 다음 목표)의 (gauge_text, badge_text)로 반환합니다.
    """
    g_val = max(0, _safe_card_int(pity_info.get("bonus_gauge"), 0)) % GACHA_BONUS_MAX_PT
    g_bar = format_gacha_bonus_gauge_bar(g_val)
    added_g = max(0, _safe_card_int(pity_info.get("added_gauge"), 0))
    g_delta = f" (`+{added_g}pt`)" if added_g > 0 else ""

    if pity_info.get("hit_100"):
        hit_label = "100pt 픽업 ★4·생일 확정 달성! (리셋)" if pity_info.get("had_pickup_pool", True) else "100pt ★4·생일 확정 달성! (리셋)"
        g_status = f" · 🔥 **{hit_label}**"
    elif pity_info.get("hit_50"):
        g_status = " · ⚡ **50pt ★4·생일 확정 달성!**"
    else:
        g_status = ""

    if g_val < GACHA_BONUS_HALF_PT:
        next_rem = GACHA_BONUS_HALF_PT - g_val
        next_line = f"└ 다음 확정: **🌟 50pt ★4·생일 확정**까지 `{next_rem}pt` 남음"
    else:
        next_rem = GACHA_BONUS_MAX_PT - g_val
        next_line = f"└ 다음 확정: **🎯 100pt 픽업 ★4·생일 확정**까지 `{next_rem}pt` 남음"

    gauge_text = f"**{g_val} / {GACHA_BONUS_MAX_PT}pt**{g_delta}{g_status}\n{g_bar}\n{next_line}"

    badges = max(0, _safe_card_int(pity_info.get("badges"), 0))
    ceil_cost = max(1, _safe_card_int(pity_info.get("ceiling_cost"), GACHA_CEILING_BADGE_COST))
    added_b = max(0, _safe_card_int(pity_info.get("added_badges"), 0))
    b_bar = format_gacha_badge_bar(badges, ceil_cost)
    b_delta = f" (`+{added_b}`)" if added_b > 0 else ""

    if badges >= ceil_cost:
        b_status = " · ✨ **천장 교환 가능!**"
        ceil_sub = f"└ 원하는 ★4/생일 카드 `{badges // ceil_cost}회` 즉시 확정 교환 가능!"
    else:
        pct = min(99, int(badges * 100 // ceil_cost))
        b_status = f" · `{pct}%`"
        ceil_sub = f"└ 천장 교환까지 `{ceil_cost - badges:,}개` 남음"

    t_cnt = max(0, _safe_card_int(pity_info.get("select_tickets"), 0))
    ticket_line = (
        f"\n└ 🎟️ 셀렉트 리스트 특수 티켓: **{t_cnt:,}장** 보유 중"
        if (t_cnt > 0 or show_zero_tickets)
        else ""
    )

    badge_text = f"**{badges:,} / {ceil_cost:,}개**{b_delta}{b_status}\n{b_bar}\n{ceil_sub}{ticket_line}"
    return gauge_text, badge_text


def get_user_gacha_pity_state(guild_id: int, user_id: int, data: dict | None = None) -> dict:
    """유저의 프로세카 가챠 보너스 게이지(0~99), 천장 배지(0~), 셀렉트 티켓 상태를 조회합니다."""
    d = data if isinstance(data, dict) else load_data()
    u_key = str(user_id)
    u_obj = safe_get_dict(d, "gacha_users", GLOBAL_GACHA_BUCKET, u_key)
    gauge = max(0, _safe_card_int(u_obj.get("gacha_bonus_gauge"), 0)) % GACHA_BONUS_MAX_PT
    badges = max(0, _safe_card_int(u_obj.get("gacha_badges"), 0))
    ceiling_count = max(0, _safe_card_int(u_obj.get("gacha_ceiling_count"), 0))
    tickets = get_user_select_tickets(user_id, data=d)

    if gauge < GACHA_BONUS_HALF_PT:
        next_target = GACHA_BONUS_HALF_PT
        next_label = "50pt ★4·생일 확정"
    else:
        next_target = GACHA_BONUS_MAX_PT
        next_label = "100pt 픽업 ★4·생일 확정"
    return {
        "bonus_gauge": gauge,
        "gauge_bar": format_gacha_bonus_gauge_bar(gauge),
        "badge_bar": format_gacha_badge_bar(badges, GACHA_CEILING_BADGE_COST),
        "next_bonus_target": next_target,
        "next_bonus_remaining": max(0, next_target - gauge),
        "next_bonus_label": next_label,
        "badges": badges,
        "ceiling_cost": GACHA_CEILING_BADGE_COST,
        "ceiling_remaining": max(0, GACHA_CEILING_BADGE_COST - badges),
        "can_exchange_ceiling": badges >= GACHA_CEILING_BADGE_COST,
        "exchangeable_times": badges // GACHA_CEILING_BADGE_COST,
        "ceiling_count": ceiling_count,
        "select_tickets": tickets,
    }


def _attach_costume_meta(card: dict) -> dict:
    cid_str = str(card.get("id"))
    if cid_str in PROSEKA_KR_COSTUMES:
        card["costume"] = dict(PROSEKA_KR_COSTUMES[cid_str])
    return card


def execute_real_proseka_pull(
    guild_id: int,
    user_id: int,
    pickup_cfg: dict,
    count: int = 1,
    banner_type: str = "normal",
) -> tuple[list[dict], dict]:
    """
    실제 프로세카 뽑기를 원자적으로 실행합니다:
    - 확률표 기반 카드 추첨 (10연차 ★3 이상 확정)
    - 가챠 보너스 게이지 적용 (50pt ★4 확정 / 100pt 픽업 ★4 확정 후 리셋)
    - 가챠 배지 적립 (1회당 +1배지, 200배지 천장 교환용)
    - 보관함 저장 & 명예의 전당 갱신
    """
    prob_cards = calculate_card_probabilities(pickup_cfg, banner_type=banner_type)
    if not prob_cards:
        return [], {}

    weights = [c["prob"] for c in prob_cards]
    drawn = [dict(c) for c in random.choices(prob_cards, weights=weights, k=count)]

    if count >= 10 and not any(c["star_num"] >= 3 for c in drawn):
        high_pool = [c for c in prob_cards if c["star_num"] >= 3]
        if high_pool:
            high_weights = [c["prob"] for c in high_pool]
            drawn[-1] = dict(random.choices(high_pool, weights=high_weights, k=1)[0])

    top_pool = [c for c in prob_cards if c.get("star_num", 0) >= 4]
    pickup_top_pool = [c for c in top_pool if c.get("is_pickup")]

    with _DATA_LOCK:
        data = load_data()
        u_key = str(user_id)
        u_obj = ensure_dict_path(data, "gacha_users", GLOBAL_GACHA_BUCKET, u_key)
        prev_gauge = max(0, _safe_card_int(u_obj.get("gacha_bonus_gauge"), 0)) % GACHA_BONUS_MAX_PT
        new_total = prev_gauge + len(drawn)

        hit_50 = (prev_gauge < GACHA_BONUS_HALF_PT <= new_total)
        hit_100 = (prev_gauge < GACHA_BONUS_MAX_PT <= new_total)

        if hit_50 and top_pool:
            slot_50 = min(len(drawn) - 1, max(0, GACHA_BONUS_HALF_PT - prev_gauge - 1))
            if drawn[slot_50].get("star_num", 0) < 4:
                t_weights = [c["prob"] for c in top_pool]
                drawn[slot_50] = dict(random.choices(top_pool, weights=t_weights, k=1)[0])
            drawn[slot_50]["bonus_trigger"] = "50pt"

        if hit_100 and (pickup_top_pool or top_pool):
            slot_100 = min(len(drawn) - 1, max(0, GACHA_BONUS_MAX_PT - prev_gauge - 1))
            target_pool = pickup_top_pool if pickup_top_pool else top_pool
            already_ok = (
                drawn[slot_100].get("star_num", 0) >= 4
                and (not pickup_top_pool or bool(drawn[slot_100].get("is_pickup")))
            )
            if not already_ok:
                p_weights = [c["prob"] for c in target_pool]
                drawn[slot_100] = dict(random.choices(target_pool, weights=p_weights, k=1)[0])
            drawn[slot_100]["bonus_trigger"] = "100pt"

        for c in drawn:
            _attach_costume_meta(c)

        new_gauge = new_total % GACHA_BONUS_MAX_PT
        u_obj["gacha_bonus_gauge"] = new_gauge
        u_obj["gacha_badges"] = max(0, _safe_card_int(u_obj.get("gacha_badges"), 0)) + len(drawn)

        _save_pulled_cards_in_data(data, guild_id, user_id, drawn)
        _record_hall_of_fame_in_data(data, guild_id, user_id, drawn, banner_type=banner_type)
        save_data(data)

        pity_meta = get_user_gacha_pity_state(guild_id, user_id, data=data)
        pity_meta.update({
            "prev_gauge": prev_gauge,
            "added_gauge": len(drawn),
            "hit_50": hit_50,
            "hit_100": hit_100,
            "had_pickup_pool": bool(pickup_top_pool),
            "added_badges": len(drawn),
        })

    return drawn, pity_meta


def get_ceiling_exchange_pool(
    pickup_cfg: dict,
    banner_type: str = "normal",
    unit_filter: str = "ALL",
) -> tuple[list[dict], list[dict]]:
    """배지 200 천장 교환 가능한 카드 목록(현재 픽업 ★4/생일, 전체 ★4/생일)을 반환합니다."""
    prob_cards = calculate_card_probabilities(pickup_cfg, banner_type=banner_type)
    top_cards = [c for c in prob_cards if c.get("star_num", 0) >= 4]
    if not top_cards:
        top_cards = [dict(c, is_pickup=False, prob=0.0) for c in PROSEKA_KR_CARDS if c.get("star_num", 0) >= 4]

    pickup_cards = [c for c in top_cards if c.get("is_pickup")]
    if unit_filter == "PICKUP":
        filtered = pickup_cards if pickup_cards else top_cards
    elif unit_filter in UNIT_ORDER:
        filtered = [c for c in top_cards if c.get("unit") == unit_filter]
    else:
        filtered = top_cards

    filtered.sort(key=lambda x: (not x.get("is_pickup", False), -x.get("star_num", 0), x.get("char_id", 99), -x.get("id", 0)))
    return pickup_cards, filtered


def exchange_gacha_ceiling_badge(guild_id: int, user_id: int, card_id: int | str) -> tuple[bool, str, dict]:
    """가챠 배지 200개를 소모해 선택한 ★4/🎀생일 카드 1장을 확정 교환합니다."""
    target_card = get_proseka_card_by_id(card_id)
    if not target_card or int(target_card.get("star_num", 0)) < 4:
        return False, "천장 교환은 ★4 또는 🎀생일 카드만 선택할 수 있습니다.", {}

    with _DATA_LOCK:
        data = load_data()
        u_key = str(user_id)
        u_obj = ensure_dict_path(data, "gacha_users", GLOBAL_GACHA_BUCKET, u_key)
        badges = max(0, _safe_card_int(u_obj.get("gacha_badges"), 0))
        if badges < GACHA_CEILING_BADGE_COST:
            return (
                False,
                f"가챠 배지가 부족합니다! (필요: `{GACHA_CEILING_BADGE_COST:,}개` / 보유: `{badges:,}개`)",
                {"badges": badges},
            )

        card_copy = _attach_costume_meta(dict(target_card))
        card_copy["is_pickup"] = True
        u_obj["gacha_badges"] = badges - GACHA_CEILING_BADGE_COST
        u_obj["gacha_ceiling_count"] = max(0, _safe_card_int(u_obj.get("gacha_ceiling_count"), 0)) + 1
        _save_pulled_cards_in_data(data, guild_id, user_id, [card_copy], increment_pulls=False)
        save_data(data)

        pity_state = get_user_gacha_pity_state(guild_id, user_id, data=data)
        return (
            True,
            f"🏅 **가챠 배지 {GACHA_CEILING_BADGE_COST}개 천장 교환 완료!** [{card_copy.get('prefix')}] **{card_copy.get('char_name')}** 획득!",
            {
                "card": card_copy,
                "is_new": bool(card_copy.get("is_new")),
                "remaining_badges": pity_state["badges"],
                "ceiling_count": pity_state["ceiling_count"],
                "pity_state": pity_state,
            },
        )


def execute_select_list_gacha_pull(
    guild_id: int,
    user_id: int,
    selected_card_ids: list[int | str],
) -> tuple[bool, str, list[dict], dict]:
    """
    봇주가 지급한 셀렉트 리스트 특수 티켓 1장을 소모하여 10연차를 실행합니다.
    - 유저가 직접 선택한 ★4 10장 중 최소 1장은 10번째 슬롯에 100% 확정 출현!
    - 1~9번째 슬롯에서도 ★4 당첨 시 선택 10장 확률 50% 집중 픽업 적용!
    - 뽑기 완료 시 가챠 배지 +10 적립!
    """
    unique_ids: list[int] = []
    seen_ids: set[int] = set()
    selected_cards: list[dict] = []
    for raw_id in (selected_card_ids or []):
        c = get_proseka_card_by_id(raw_id)
        if not c or c.get("rarity_type") != "rarity_4":
            continue
        cid_int = int(c["id"])
        if cid_int not in seen_ids:
            seen_ids.add(cid_int)
            unique_ids.append(cid_int)
            selected_cards.append(dict(c))

    if len(selected_cards) != SELECT_LIST_REQUIRED_COUNT:
        return (
            False,
            f"셀렉트 리스트는 서로 다른 **★4 카드 {SELECT_LIST_REQUIRED_COUNT}장**을 정확히 선택해야 합니다. (현재 `{len(selected_cards)}장`)",
            [],
            {},
        )

    all_star4 = [c for c in PROSEKA_KR_CARDS if c.get("rarity_type") == "rarity_4"]
    non_selected_star4 = [c for c in all_star4 if int(c["id"]) not in seen_ids]
    mid_cards = [c for c in PROSEKA_KR_CARDS if c.get("rarity_type") == "rarity_3"]
    low_cards = [
        c for c in PROSEKA_KR_CARDS
        if c.get("rarity_type") == "rarity_2" or (
            c.get("rarity_type") not in ("rarity_4", "rarity_birthday", "rarity_3", "rarity_1")
            and int(c.get("star_num", 2)) == 2
        )
    ]

    weighted_pool: list[dict] = []
    if non_selected_star4:
        sel_each = (3.0 * 0.50) / len(selected_cards)
        oth_each = (3.0 * 0.50) / len(non_selected_star4)
        for c in selected_cards:
            item = dict(c); item["prob"] = sel_each; item["is_pickup"] = True; weighted_pool.append(item)
        for c in non_selected_star4:
            item = dict(c); item["prob"] = oth_each; item["is_pickup"] = False; weighted_pool.append(item)
    else:
        sel_each = 3.0 / len(selected_cards)
        for c in selected_cards:
            item = dict(c); item["prob"] = sel_each; item["is_pickup"] = True; weighted_pool.append(item)

    if mid_cards:
        m_each = 8.5 / len(mid_cards)
        for c in mid_cards:
            item = dict(c); item["prob"] = m_each; item["is_pickup"] = False; weighted_pool.append(item)
    if low_cards:
        l_each = 88.5 / len(low_cards)
        for c in low_cards:
            item = dict(c); item["prob"] = l_each; item["is_pickup"] = False; weighted_pool.append(item)

    if not weighted_pool:
        return False, "한국 서버 캐릭터 DB를 불러오지 못했습니다.", [], {}

    with _DATA_LOCK:
        data = load_data()
        u_key = str(user_id)
        prof = ensure_user_profile(data, u_key)
        cur_tickets = max(0, _safe_card_int(prof.get("select_list_tickets"), 0))
        if cur_tickets < 1:
            return (
                False,
                "보유 중인 **🎟️ 셀렉트 리스트 특수 티켓**이 없습니다!\n봇주인에게 특수 티켓을 지급받은 후 이용해 주세요.",
                [],
                {"select_tickets": 0},
            )

        prof["select_list_tickets"] = cur_tickets - 1

        weights = [c["prob"] for c in weighted_pool]
        drawn = [dict(c) for c in random.choices(weighted_pool, weights=weights, k=9)]

        # 10번째 슬롯: 유저가 선택한 10장의 ★4 중 1장 100% 확정!
        guaranteed_card = dict(random.choice(selected_cards))
        guaranteed_card["prob"] = 10.0
        guaranteed_card["is_pickup"] = True
        guaranteed_card["bonus_trigger"] = "select_list"
        drawn.append(guaranteed_card)

        for c in drawn:
            _attach_costume_meta(c)

        u_obj = ensure_dict_path(data, "gacha_users", GLOBAL_GACHA_BUCKET, u_key)
        u_obj["gacha_badges"] = max(0, _safe_card_int(u_obj.get("gacha_badges"), 0)) + len(drawn)
        _save_pulled_cards_in_data(data, guild_id, user_id, drawn)
        _record_hall_of_fame_in_data(data, guild_id, user_id, drawn, banner_type="select_list")
        save_data(data)

        pity_meta = get_user_gacha_pity_state(guild_id, user_id, data=data)
        pity_meta.update({
            "added_badges": len(drawn),
            "select_list_guaranteed": True,
            "remaining_tickets": prof["select_list_tickets"],
        })

    return True, "🎟️ 셀렉트 리스트 가챠 10연차 완료! (선택 ★4 확정 출현)", drawn, pity_meta


# ==========================================
# 캐릭터 랭크(캐랭) & 칭호 깃발 시스템
# ==========================================
def _kr_particle_wa_gwa(text: str) -> str:
    """한글 마지막 글자 받침 여부에 따라 '과'/'와'를 반환합니다."""
    s = (text or "").strip()
    if not s:
        return "와"
    ch = s[-1]
    code = ord(ch)
    if 0xAC00 <= code <= 0xD7A3:
        return "과" if ((code - 0xAC00) % 28) != 0 else "와"
    return "와"


def get_char_rank_flag_meta(char_id: int, tier_rank: int) -> dict | None:
    """특정 캐릭터와 티어 랭크(5/10/20/30/40/50/65)에 해당하는 칭호 깃발 정보를 생성합니다."""
    c_info = CHARACTER_MAP.get(int(char_id))
    tier = next((t for t in CHARACTER_RANK_FLAG_TIERS if t["rank"] == int(tier_rank)), None)
    if not c_info or not tier:
        return None
    full_name = c_info["name"]
    short_name = full_name.split()[-1] if " " in full_name else full_name
    mode = tier["suffix_mode"]
    if mode == "fan":
        title_text = f"{full_name} 팬"
    elif mode == "together":
        title_text = f"{full_name}{_kr_particle_wa_gwa(full_name)} 함께"
    elif mode == "bestie":
        title_text = f"{full_name}의 절친"
    elif mode == "bond":
        title_text = f"{full_name}의 인연"
    elif mode == "miracle":
        title_text = f"{full_name}의 기적"
    elif mode == "eternal":
        title_text = f"{full_name}의 영원한 빛"
    else:
        title_text = f"{full_name}의 세카이"

    return {
        "char_id": int(char_id),
        "char_name": full_name,
        "short_name": short_name,
        "unit": c_info["unit"],
        "unit_emoji": UNIT_EMOJIS.get(c_info["unit"], "🎵"),
        "unit_color": UNIT_THEME_COLORS.get(c_info["unit"], (0, 204, 221)),
        "tier_rank": tier["rank"],
        "tier_key": tier["key"],
        "grade": tier["grade"],
        "emoji": tier["emoji"],
        "title": title_text,
        "color": tier["color"],
        "accent": tier["accent"],
    }


def _exp_needed_for_next_char_rank(rank_num: int) -> int:
    if rank_num < 10:
        return 3
    if rank_num < 20:
        return 5
    if rank_num < 35:
        return 8
    if rank_num < 50:
        return 12
    return 15


def get_char_rank_level_from_exp(total_exp: int) -> tuple[int, int, int]:
    """누적 캐랭 EXP로부터 (현재 랭크, 현재 랭크 내 EXP, 다음 랭크 필요 EXP)를 산출합니다."""
    rem = max(0, int(total_exp))
    rank = 1
    while True:
        need = _exp_needed_for_next_char_rank(rank)
        if rem < need:
            return rank, rem, need
        rem -= need
        rank += 1
        if rank >= 200:
            return 200, rem, need


def get_char_rank_milestone_reward(rank_num: int) -> int:
    """해당 캐릭터 랭크 도달 시 지급되는 크리스탈 보상을 반환합니다."""
    r = int(rank_num)
    if r <= 1:
        return 0
    if r % 10 == 0:
        return 300
    if r % 5 == 0:
        return 150
    return 50


def calculate_character_rank(data: dict, guild_id: int, user_id: int, char_id: int) -> dict:
    """보유 카드, 마스터 랭크, 레벨 강화, 3D 의상, 세카이 라이브 출전, 오시 보너스를 종합해 캐릭터 랭크를 계산합니다."""
    cid = int(char_id)
    c_info = CHARACTER_MAP.get(cid, {"name": f"캐릭터 #{cid}", "unit": "기타"})
    u_key = str(user_id)

    g_user = safe_get_dict(data, "gacha_users", GLOBAL_GACHA_BUCKET, u_key)
    prof = safe_get_dict(data, "user_profiles", u_key)
    u_cards = as_dict(g_user.get("cards"))

    char_cards = [
        c for c in u_cards.values()
        if isinstance(c, dict) and _safe_card_int(c.get("char_id"), 0) == cid
    ]

    card_exp = 0
    mr_exp = 0
    lvl_exp = 0
    mr_sum = 0
    star4_owned = 0
    for c in char_cards:
        s_num = _safe_card_int(c.get("star_num"), 2)
        if s_num >= 4:
            star4_owned += 1
            card_exp += 3
            mr_mult = 3
        elif s_num == 3:
            card_exp += 2
            mr_mult = 2
        else:
            card_exp += 1
            mr_mult = 1
        mr_val = max(0, _safe_card_int(c.get("master_rank"), 0))
        mr_sum += mr_val
        mr_exp += mr_val * mr_mult
        lvl_val = max(1, _safe_card_int(c.get("level"), 1))
        if lvl_val >= 10:
            lvl_exp += 1
        if lvl_val >= 30:
            lvl_exp += 1
        if lvl_val >= 50:
            lvl_exp += 1

    # 3D 의상 수집 (카드 자동 해금 + 제작 구매 의상, 기본 의상 제외)
    unlocked_cos_ids: set[str] = set()
    for c in char_cards:
        cos = get_costume_for_card(c.get("id"))
        if cos and cos.get("costume_id"):
            unlocked_cos_ids.add(str(cos["costume_id"]))
    g_purchased = as_dict(g_user.get("purchased_costumes")).get(str(cid)) or []
    p_purchased = as_dict(prof.get("purchased_costumes")).get(str(cid)) or []
    for cos_id in list(g_purchased) + list(p_purchased):
        if cos_id:
            unlocked_cos_ids.add(str(cos_id))
    costume_count = len(unlocked_cos_ids)
    costume_exp = costume_count * 2

    # 세카이 라이브 출전 횟수
    live_plays = max(0, _safe_card_int(as_dict(g_user.get("char_live_plays")).get(str(cid)), 0))
    live_exp = (1 + min(60, live_plays // 2)) if live_plays > 0 else 0

    # 오시(최애) 설정 보너스
    is_oshi = (prof.get("oshi") == c_info["name"])
    oshi_exp = 2 if is_oshi else 0

    total_exp = card_exp + mr_exp + lvl_exp + costume_exp + live_exp + oshi_exp
    rank, cur_exp, need_exp = get_char_rank_level_from_exp(total_exp)

    unlocked_flags = []
    next_flag = None
    for t in CHARACTER_RANK_FLAG_TIERS:
        f_meta = get_char_rank_flag_meta(cid, t["rank"])
        if not f_meta:
            continue
        if rank >= t["rank"]:
            unlocked_flags.append(f_meta)
        elif next_flag is None:
            next_flag = f_meta

    highest_flag = unlocked_flags[-1] if unlocked_flags else None

    claimed_map = as_dict(g_user.get("char_rank_claimed"))
    claimed_rank = max(1, _safe_card_int(claimed_map.get(str(cid)), 1))
    unclaimed_ranks = max(0, rank - claimed_rank)
    unclaimed_crystals = sum(get_char_rank_milestone_reward(r) for r in range(claimed_rank + 1, rank + 1))

    return {
        "char_id": cid,
        "char_name": c_info["name"],
        "unit": c_info["unit"],
        "unit_emoji": UNIT_EMOJIS.get(c_info["unit"], "🎵"),
        "unit_color": UNIT_THEME_COLORS.get(c_info["unit"], (0, 204, 221)),
        "rank": rank,
        "total_exp": total_exp,
        "cur_exp": cur_exp,
        "need_exp": need_exp,
        "is_oshi": is_oshi,
        "owned_cards": len(char_cards),
        "star4_owned": star4_owned,
        "mr_sum": mr_sum,
        "costume_count": costume_count,
        "live_plays": live_plays,
        "breakdown": {
            "card_exp": card_exp,
            "mr_exp": mr_exp,
            "lvl_exp": lvl_exp,
            "costume_exp": costume_exp,
            "live_exp": live_exp,
            "oshi_exp": oshi_exp,
        },
        "unlocked_flags": unlocked_flags,
        "highest_flag": highest_flag,
        "next_flag": next_flag,
        "claimed_rank": claimed_rank,
        "unclaimed_ranks": unclaimed_ranks,
        "unclaimed_crystals": unclaimed_crystals,
    }


def calculate_all_character_ranks(data: dict, guild_id: int, user_id: int) -> list[dict]:
    """26명 전체 프로세카 캐릭터의 캐랭 정보를 반환합니다."""
    return [calculate_character_rank(data, guild_id, user_id, cid) for cid in sorted(CHARACTER_MAP.keys())]


def claim_character_rank_rewards(
    guild_id: int,
    user_id: int,
    char_id: int | None = None,
    user_name: str = "",
) -> tuple[bool, str, dict]:
    """미수령 캐릭터 랭크업 보상(💎)을 수령합니다 (char_id=None이면 26명 전체 일괄 수령)."""
    with _DATA_LOCK:
        data = load_data()
        u_key = str(user_id)
        prof = ensure_user_profile(data, u_key, user_name)
        g_user = ensure_dict_path(data, "gacha_users", GLOBAL_GACHA_BUCKET, u_key)
        claimed_map = ensure_dict_path(g_user, "char_rank_claimed")

        target_cids = [int(char_id)] if char_id is not None else sorted(CHARACTER_MAP.keys())
        total_gained = 0
        total_rankups = 0
        claimed_details: list[str] = []

        for cid in target_cids:
            info = calculate_character_rank(data, guild_id, user_id, cid)
            if info["unclaimed_ranks"] > 0 and info["unclaimed_crystals"] > 0:
                total_gained += info["unclaimed_crystals"]
                total_rankups += info["unclaimed_ranks"]
                claimed_map[str(cid)] = info["rank"]
                claimed_details.append(
                    f"• {info['unit_emoji']} **{info['char_name']}** (`Rank {info['claimed_rank']} ➔ {info['rank']}`) : **`+{info['unclaimed_crystals']:,}💎`**"
                )

        if total_gained <= 0:
            return False, "수령 가능한 캐릭터 랭크 보상이 없습니다!", {"gained_crystals": 0, "current_crystals": _safe_card_int(prof.get("crystals"), 0)}

        prof["crystals"] = max(0, _safe_card_int(prof.get("crystals"), 0)) + total_gained
        save_data(data)

        return True, f"🎉 캐릭터 랭크 보상 **`+{total_gained:,}💎`** 수령 완료! (`{total_rankups}랭크` 달성분)", {
            "gained_crystals": total_gained,
            "total_rankups": total_rankups,
            "details": claimed_details,
            "current_crystals": prof["crystals"],
        }


def get_user_equipped_rank_flags(guild_id: int, user_id: int, data: dict | None = None) -> list[dict]:
    """유저가 프로필에 장착 중인 캐릭터 랭크 칭호 깃발 목록(최대 3개)을 유효성 검증 후 반환합니다."""
    d = data if isinstance(data, dict) else load_data()
    u_key = str(user_id)
    g_user = safe_get_dict(d, "gacha_users", GLOBAL_GACHA_BUCKET, u_key)
    prof = safe_get_dict(d, "user_profiles", u_key)

    raw_flags = g_user.get("equipped_rank_flags")
    if not isinstance(raw_flags, list):
        raw_flags = prof.get("equipped_rank_flags")
    if not isinstance(raw_flags, list):
        return []

    result: list[dict] = []
    seen_pairs: set[tuple[int, int]] = set()
    for entry in raw_flags:
        if not isinstance(entry, dict):
            continue
        cid = _safe_card_int(entry.get("char_id"), 0)
        tier_rank = _safe_card_int(entry.get("tier_rank"), 0)
        if cid not in CHARACTER_MAP:
            continue
        info = calculate_character_rank(d, guild_id, user_id, cid)
        if info["rank"] < tier_rank:
            # 랭크 조건 미달 시 해금된 최고 티어로 폴백하거나 제외
            if not info["highest_flag"]:
                continue
            tier_rank = info["highest_flag"]["tier_rank"]
        pair = (cid, tier_rank)
        if pair in seen_pairs:
            continue
        f_meta = get_char_rank_flag_meta(cid, tier_rank)
        if not f_meta:
            continue
        f_meta["current_rank"] = info["rank"]
        result.append(f_meta)
        seen_pairs.add(pair)
        if len(result) >= MAX_EQUIPPED_RANK_FLAGS:
            break
    return result


def toggle_user_equipped_rank_flag(
    guild_id: int,
    user_id: int,
    char_id: int,
    tier_rank: int | None = None,
) -> tuple[bool, str, list[dict]]:
    """프로필 캐랭 칭호 깃발(최대 3슬롯)을 장착/교체/해제합니다."""
    cid = int(char_id)
    if cid not in CHARACTER_MAP:
        return False, "유효하지 않은 캐릭터입니다.", []

    with _DATA_LOCK:
        data = load_data()
        u_key = str(user_id)
        info = calculate_character_rank(data, guild_id, user_id, cid)
        if not info["unlocked_flags"]:
            return (
                False,
                f"🔒 **{info['char_name']}**의 칭호 깃발은 **캐릭터 랭크 5**부터 해금됩니다! (현재: `Rank {info['rank']}`)",
                get_user_equipped_rank_flags(guild_id, user_id, data=data),
            )

        if tier_rank is None:
            chosen_tier = info["highest_flag"]["tier_rank"]
        else:
            chosen_tier = int(tier_rank)
            if info["rank"] < chosen_tier:
                return (
                    False,
                    f"🔒 해당 등급 깃발은 **Rank {chosen_tier}** 달성 시 해금됩니다! (현재: `Rank {info['rank']}`)",
                    get_user_equipped_rank_flags(guild_id, user_id, data=data),
                )

        f_meta = get_char_rank_flag_meta(cid, chosen_tier)
        if not f_meta:
            return False, "존재하지 않는 깃발 티어입니다.", get_user_equipped_rank_flags(guild_id, user_id, data=data)

        g_user = ensure_dict_path(data, "gacha_users", GLOBAL_GACHA_BUCKET, u_key)
        prof = ensure_user_profile(data, u_key)
        cur_list = g_user.get("equipped_rank_flags")
        if not isinstance(cur_list, list):
            cur_list = list(prof.get("equipped_rank_flags")) if isinstance(prof.get("equipped_rank_flags"), list) else []

        # 동일 캐릭터+티어면 장착 해제, 동일 캐릭터의 다른 티어면 티어 교체
        same_idx = next(
            (i for i, e in enumerate(cur_list) if isinstance(e, dict) and _safe_card_int(e.get("char_id")) == cid and _safe_card_int(e.get("tier_rank")) == chosen_tier),
            None,
        )
        same_char_idx = next(
            (i for i, e in enumerate(cur_list) if isinstance(e, dict) and _safe_card_int(e.get("char_id")) == cid),
            None,
        )

        f_emoji = str(f_meta.get("emoji") or "🚩")
        f_title = str(f_meta.get("title") or "")
        f_grade = str(f_meta.get("grade") or "")

        if same_idx is not None:
            cur_list.pop(same_idx)
            action_msg = f"🏷️ {f_emoji} **`[{f_title}]`** 칭호 깃발을 프로필에서 해제했습니다."
        elif same_char_idx is not None:
            cur_list[same_char_idx] = {"char_id": cid, "tier_rank": chosen_tier}
            action_msg = f"🚩 {f_emoji} **`[{f_title}]`** ({f_grade}) 깃발로 교체 장착했습니다!"
        else:
            if len(cur_list) >= MAX_EQUIPPED_RANK_FLAGS:
                cur_list.pop(0)
            cur_list.append({"char_id": cid, "tier_rank": chosen_tier})
            action_msg = f"🚩 {f_emoji} **`[{f_title}]`** ({f_grade}) 깃발을 프로필에 장착했습니다! (`{len(cur_list)}/{MAX_EQUIPPED_RANK_FLAGS}`)"

        g_user["equipped_rank_flags"] = cur_list
        prof["equipped_rank_flags"] = copy.deepcopy(cur_list)
        save_data(data)
        updated = get_user_equipped_rank_flags(guild_id, user_id, data=data)
        return True, action_msg, updated


def clear_user_equipped_rank_flags(guild_id: int, user_id: int) -> tuple[bool, str]:
    """프로필에 장착 중인 모든 캐릭터 랭크 칭호 깃발을 해제합니다."""
    with _DATA_LOCK:
        data = load_data()
        u_key = str(user_id)
        g_user = ensure_dict_path(data, "gacha_users", GLOBAL_GACHA_BUCKET, u_key)
        prof = ensure_user_profile(data, u_key)
        g_user["equipped_rank_flags"] = []
        prof["equipped_rank_flags"] = []
        save_data(data)
    return True, "🧹 장착 중인 모든 캐릭터 랭크 칭호 깃발을 해제했습니다."


def build_character_rank_flag_image_bytes(
    rank_info: dict,
    equipped_flags: list[dict] | None = None,
) -> tuple[bytes | None, str | None]:
    """프로세카 인게임 스타일의 캐릭터 랭크 칭호 깃발(리본 배너) PNG 이미지를 생성합니다."""
    if Image is None or ImageDraw is None or not isinstance(rank_info, dict):
        return None, None

    width, height = 920, 310
    canvas = Image.new("RGBA", (width, height), (16, 20, 38, 255))
    draw = ImageDraw.Draw(canvas)

    u_col = tuple(rank_info.get("unit_color") or (0, 204, 221))
    highest = rank_info.get("highest_flag")
    tier_col = tuple(highest["color"]) if highest else (110, 125, 160)
    accent_col = tuple(highest["accent"]) if highest else (190, 205, 235)

    # 상단 유닛 컬러 바 & 배경 카드
    draw.rounded_rectangle([14, 14, width - 14, height - 14], radius=22, fill=(23, 28, 52, 255), outline=(*tier_col, 235), width=3)
    draw.rounded_rectangle([24, 24, width - 24, 72], radius=14, fill=(32, 40, 74, 255))
    draw.rectangle([24, 68, width - 24, 72], fill=(*u_col, 255))

    f_title = _get_grid_font(22, bold=True)
    f_flag = _get_grid_font(28, bold=True)
    f_sub = _get_grid_font(16, bold=True)
    f_sm = _get_grid_font(14, bold=False)

    char_name = _sanitize_grid_text(rank_info.get("char_name", "캐릭터"))
    unit_name = _sanitize_grid_text(rank_info.get("unit", ""))
    rank_num = int(rank_info.get("rank", 1))
    header_txt = _sanitize_grid_text(f"CHARACTER RANK  |  {char_name} ({unit_name})")
    draw.text((40, 35), header_txt, fill=(242, 246, 255, 255), font=f_title)

    rank_pill = f"RANK {rank_num}"
    if f_title:
        rb = draw.textbbox((0, 0), rank_pill, font=f_title)
        rw = rb[2] - rb[0]
    else:
        rw = 110
    draw.rounded_rectangle([width - rw - 66, 30, width - 34, 64], radius=14, fill=(*u_col, 245))
    draw.text((width - rw - 50, 34), rank_pill, fill=(255, 255, 255, 255), font=f_title)

    # 프로세카 스타일 가로 깃발(리본) 배너 그리기
    fx1, fy1, fx2, fy2 = 42, 92, width - 42, 194
    notch = 28
    mid_y = (fy1 + fy2) // 2
    ribbon_pts = [
        (fx1, fy1),
        (fx2, fy1),
        (fx2 - notch, mid_y),
        (fx2, fy2),
        (fx1, fy2),
        (fx1 + notch, mid_y),
    ]
    draw.polygon(ribbon_pts, fill=(36, 44, 78, 255))
    # 좌측 등급 포인트 스트라이프
    stripe_pts = [
        (fx1, fy1),
        (fx1 + 135, fy1),
        (fx1 + 115, fy2),
        (fx1, fy2),
        (fx1 + notch, mid_y),
    ]
    draw.polygon(stripe_pts, fill=(*tier_col, 255))
    # 리본 테두리
    draw.line(ribbon_pts + [ribbon_pts[0]], fill=(*accent_col, 255), width=4)

    grade_txt = _sanitize_grid_text(highest["grade"] if highest else "미해금 (Rank 5)")
    flag_title = _sanitize_grid_text(f"[ {highest['title']} ]" if highest else f"[ {char_name} — Rank 5에서 첫 깃발 해금 ]")
    draw.text((fx1 + 36, fy1 + 26), _sanitize_grid_text(f"Lv.{highest['tier_rank']}" if highest else "LOCK"), fill=(18, 22, 40, 255), font=f_title)
    draw.text((fx1 + 36, fy1 + 58), grade_txt[:10], fill=(24, 28, 48, 255), font=f_sm)

    draw.text((fx1 + 158, fy1 + 22), flag_title, fill=(255, 255, 255, 255), font=f_flag)
    # 해금된 티어 별(피프) 표시
    unlocked_cnt = len(rank_info.get("unlocked_flags") or [])
    total_tiers = len(CHARACTER_RANK_FLAG_TIERS)
    pips_txt = "★" * unlocked_cnt + "☆" * max(0, total_tiers - unlocked_cnt)
    draw.text((fx1 + 160, fy1 + 64), _sanitize_grid_text(f"깃발 등급: {grade_txt}   {pips_txt} ({unlocked_cnt}/{total_tiers})"), fill=(*accent_col, 255), font=f_sub)

    # 하단 EXP 게이지 바 & 장착 중인 프로필 깃발 요약
    cur_exp = int(rank_info.get("cur_exp", 0))
    need_exp = max(1, int(rank_info.get("need_exp", 3)))
    pct = min(1.0, max(0.0, cur_exp / need_exp))
    bx1, by1, bx2, by2 = 42, 214, width - 42, 238
    draw.rounded_rectangle([bx1, by1, bx2, by2], radius=10, fill=(32, 38, 66, 255), outline=(80, 95, 138, 200), width=1)
    fill_w = int((bx2 - bx1) * pct)
    if fill_w > 12:
        draw.rounded_rectangle([bx1, by1, bx1 + fill_w, by2], radius=10, fill=(*u_col, 255))
    draw.text(
        (bx1 + 12, by1 + 3),
        _sanitize_grid_text(f"NEXT RANK EXP: {cur_exp} / {need_exp}   (누적 EXP: {rank_info.get('total_exp', 0):,})"),
        fill=(250, 252, 255, 255),
        font=f_sm,
    )

    eq_list = equipped_flags or []
    if eq_list:
        eq_str = "  |  ".join(_sanitize_grid_text(f"[{f['title']}]") for f in eq_list[:3])
        footer_line = f"프로필 장착 깃발 ({len(eq_list)}/{MAX_EQUIPPED_RANK_FLAGS}): {eq_str}"
    else:
        footer_line = "프로필 장착 깃발 없음 — 아래 버튼으로 해금된 깃발을 내 프로필에 장착해 보세요!"
    draw.text((42, 254), _sanitize_grid_text(footer_line)[:95], fill=(196, 212, 242, 235), font=f_sm)

    buf = io.BytesIO()
    canvas.save(buf, format="PNG")
    return buf.getvalue(), f"proseka_rank_flag_{rank_info.get('char_id', 1)}.png"


def get_gacha_hall_of_fame(guild_id: int) -> dict:
    """서버의 최고 비틱 10연차 명예의 전당과 최근 픽업 ★4 획득 로그를 반환합니다."""
    data = load_data()
    g_hof = safe_get_dict(data, "gacha_hall_of_fame", GLOBAL_GACHA_BUCKET)
    user_best_map = as_dict(g_hof.get("user_best_10pull"))
    top_records = sorted(
        [x for x in user_best_map.values() if isinstance(x, dict)],
        key=lambda x: (-int(x.get("high_count", 0)), -int(x.get("pickup_count", 0)), -int(x.get("star4_count", 0))),
    )[:5]
    raw_pickups = g_hof.get("recent_pickup_logs")
    raw_highs = g_hof.get("recent_high_logs")
    return {
        "top_records": top_records,
        "recent_pickup_logs": [x for x in (raw_pickups if isinstance(raw_pickups, list) else []) if isinstance(x, dict)][:8],
        "recent_high_logs": [x for x in (raw_highs if isinstance(raw_highs, list) else []) if isinstance(x, dict)][:8],
    }


def can_use_daily_birthday_free_pull(guild_id: int, user_id: int, now_dt: datetime.datetime | None = None) -> tuple[bool, list[dict], str]:
    """오늘 생일 캐릭터 존재 여부 및 해당 유저의 일일 1회 무료 생일 뽑기 가능 여부를 확인합니다."""
    now = now_dt or datetime.datetime.now(KST)
    bday_chars = get_today_birthday_characters(now)
    if not bday_chars:
        return False, [], "오늘은 생일인 프로세카 캐릭터가 없습니다."

    today_str = now.strftime("%Y-%m-%d")
    data = load_data()
    u_key = str(user_id)
    u_info = safe_get_dict(data, "gacha_users", GLOBAL_GACHA_BUCKET, u_key)
    if u_info.get("last_bday_free_date") == today_str:
        names = ", ".join(b["char_name"] for b in bday_chars)
        return False, bday_chars, f"오늘은 이미 **{names}** 생일 무료 단차를 사용하셨습니다!"
    return True, bday_chars, "사용 가능"


def draw_birthday_free_pull(guild_id: int, user_id: int, now_dt: datetime.datetime | None = None) -> tuple[bool, str, list[dict], list[dict]]:
    """오늘 생일인 캐릭터의 생일 축하 무료 단차 1회를 실행하고 보관함·가챠 배지·명예의 전당에 반영합니다."""
    now = now_dt or datetime.datetime.now(KST)
    bday_chars = get_today_birthday_characters(now)
    if not bday_chars:
        return False, "오늘은 생일인 프로세카 캐릭터가 없습니다.", [], []

    today_str = now.strftime("%Y-%m-%d")
    bday_ids = {b["char_id"] for b in bday_chars}
    bday_names = ", ".join(b["char_name"] for b in bday_chars)

    char_cards = [c for c in PROSEKA_KR_CARDS if c.get("char_id") in bday_ids]
    if not char_cards:
        return False, "생일 캐릭터 카드 DB를 불러오지 못했습니다.", bday_chars, []

    bday_limited = [c for c in char_cards if c.get("rarity_type") == "rarity_birthday"]
    star4 = [c for c in char_cards if c.get("rarity_type") == "rarity_4"]
    star3 = [c for c in char_cards if c.get("rarity_type") == "rarity_3"]
    low = [c for c in char_cards if c.get("rarity_type") == "rarity_2" or int(c.get("star_num", 0)) == 2]

    weighted_pool = []
    # 생일 특별 확률: 🎀생일/★4 합산 6.0% (생일한정 집중), ★3 19.0%, ★2 75.0%
    top_total = 6.0
    if bday_limited and star4:
        b_each = (top_total * 0.70) / len(bday_limited)
        s4_each = (top_total * 0.30) / len(star4)
        for c in bday_limited:
            item = dict(c); item["prob"] = b_each; item["is_pickup"] = True; weighted_pool.append(item)
        for c in star4:
            item = dict(c); item["prob"] = s4_each; item["is_pickup"] = True; weighted_pool.append(item)
    elif bday_limited or star4:
        top_all = bday_limited + star4
        each = top_total / len(top_all)
        for c in top_all:
            item = dict(c); item["prob"] = each; item["is_pickup"] = True; weighted_pool.append(item)

    if star3:
        s3_each = 19.0 / len(star3)
        for c in star3:
            item = dict(c); item["prob"] = s3_each; item["is_pickup"] = False; weighted_pool.append(item)

    if low:
        low_each = 75.0 / len(low)
        for c in low:
            item = dict(c); item["prob"] = low_each; item["is_pickup"] = False; weighted_pool.append(item)

    if not weighted_pool:
        return False, "생일 뽑기 풀을 구성할 수 없습니다.", bday_chars, []

    with _DATA_LOCK:
        data = load_data()
        u_key = str(user_id)
        u_obj = ensure_dict_path(data, "gacha_users", GLOBAL_GACHA_BUCKET, u_key)
        ensure_dict_path(u_obj, "cards")
        if u_obj.get("last_bday_free_date") == today_str:
            return False, f"오늘은 이미 **{bday_names}** 생일 무료 단차를 사용하셨습니다!", bday_chars, []

        weights = [c["prob"] for c in weighted_pool]
        drawn = [dict(random.choices(weighted_pool, weights=weights, k=1)[0])]
        for c in drawn:
            _attach_costume_meta(c)

        u_obj["last_bday_free_date"] = today_str
        u_obj["gacha_badges"] = max(0, _safe_card_int(u_obj.get("gacha_badges"), 0)) + len(drawn)
        _save_pulled_cards_in_data(data, guild_id, user_id, drawn)
        _record_hall_of_fame_in_data(data, guild_id, user_id, drawn, banner_type="birthday")
        save_data(data)

    return True, f"🎂 오늘은 **{bday_names}**의 생일! 생일 축하 무료 단차 1회 결과입니다!", bday_chars, drawn


def can_use_daily_destiny_reroll(guild_id: int, user_id: int, now_dt: datetime.datetime | None = None) -> tuple[bool, str]:
    """일일 1회 '운명 다시 뽑기(최대 3세트 중 택1)' 사용 가능 여부를 확인합니다."""
    now = now_dt or datetime.datetime.now(KST)
    today_str = now.strftime("%Y-%m-%d")
    data = load_data()
    u_key = str(user_id)
    u_info = safe_get_dict(data, "gacha_users", GLOBAL_GACHA_BUCKET, u_key)
    if u_info.get("last_destiny_date") == today_str:
        return False, "오늘의 **🔮 운명 다시 뽑기**를 이미 사용하셨습니다! 내일 자정(KST)에 다시 도전할 수 있어요."
    return True, "사용 가능"


def start_daily_destiny_reroll(
    guild_id: int,
    user_id: int,
    pickup_cfg: dict,
    banner_type: str = "normal",
    now_dt: datetime.datetime | None = None,
) -> tuple[bool, str, list[dict]]:
    """일일 1회 운명 다시 뽑기를 시작(당일 사용 잠금)하고 첫 10연차 세트를 반환합니다."""
    now = now_dt or datetime.datetime.now(KST)
    today_str = now.strftime("%Y-%m-%d")
    with _DATA_LOCK:
        data = load_data()
        u_key = str(user_id)
        u_obj = ensure_dict_path(data, "gacha_users", GLOBAL_GACHA_BUCKET, u_key)
        user_cards = ensure_dict_path(u_obj, "cards")
        if u_obj.get("last_destiny_date") == today_str:
            return False, "오늘의 **🔮 운명 다시 뽑기**를 이미 사용하셨습니다! 내일 자정(KST)에 다시 도전할 수 있어요.", []

        drawn = draw_proseka_cards(pickup_cfg, count=10, banner_type=banner_type)
        if not drawn:
            return False, "한국 서버 캐릭터 DB를 불러오지 못했습니다.", []

        seen = set()
        for c in drawn:
            cid_str = str(c["id"])
            c["is_new"] = (cid_str not in user_cards) and (cid_str not in seen)
            seen.add(cid_str)

        u_obj["last_destiny_date"] = today_str
        save_data(data)
        return True, "🔮 오늘의 운명 다시 뽑기가 시작되었습니다! (최대 3세트 중 원하는 1세트 확정 수령)", drawn





def sanitize_attachment_filename(name: str, default: str = "file.txt") -> str:
    """디스코드 파일 첨부용 안전한 파일명 정규화 (경로 구분자, .. 및 제어문자 제거)."""
    cleaned = re.sub(r"\.{2,}", "_", str(name or "").strip())
    cleaned = re.sub(r"[^0-9A-Za-z가-힣._-]", "_", cleaned)
    cleaned = re.sub(r"_+", "_", cleaned).strip("._")
    return cleaned[:100] or default


def josa(word: Any, pair: str = "을/를") -> str:
    """받침 유무에 맞춰 자연스러운 한국어 조사('을/를', '이/가', '은/는', '으로/로', '과/와')를 반환합니다."""
    s = re.sub(r"[`*_~\[\]()<>'\"\s]+$", "", str(word or ""))
    has_batchim = False
    is_rieul = False
    if s:
        ch = s[-1]
        code = ord(ch)
        if 0xAC00 <= code <= 0xD7A3:
            jong = (code - 0xAC00) % 28
            has_batchim = (jong != 0)
            is_rieul = (jong == 8)
        elif ch in "013678lmnLMN":
            has_batchim = True
            is_rieul = (ch in "178lL")
    p1, p2 = pair.split("/") if "/" in pair else (pair, pair)
    if p1 in ("으로", "로") or p2 in ("으로", "로"):
        return "로" if (not has_batchim or is_rieul) else "으로"
    return p1 if has_batchim else p2


def get_user_ui_pref(user_id: int, key: str, default=False) -> Any:
    """유저별 개인 UI 설정값(가챠 스킵, 3성 일러스트 표시 등)을 인메모리 캐시에서 즉시 조회합니다."""
    if not user_id:
        return default
    data = get_cached_data_ro()
    prof = as_dict(as_dict(data.get("user_profiles")).get(str(user_id)))
    prefs = as_dict(prof.get("ui_prefs"))
    return prefs.get(key, default)


def set_user_ui_pref(user_id: int, key: str, value: Any) -> None:
    """유저별 개인 UI 설정값을 안전하게 저장합니다."""
    if not user_id:
        return
    with _DATA_LOCK:
        data = load_data()
        prefs = ensure_dict_path(data, "user_profiles", str(user_id), "ui_prefs")
        prefs[key] = value
        save_data(data)


def toggle_user_card_lock(guild_id: int, user_id: int, card_id_str: str) -> tuple[bool, bool, dict | None]:
    """
    보유 카드의 잠금(🔒) 상태를 전환합니다.
    반환값: (성공여부, 변경후잠금상태, 카드객체)
    """
    with _DATA_LOCK:
        data = load_data()
        u_key = str(user_id)
        user_cards = safe_get_dict(data, "gacha_users", GLOBAL_GACHA_BUCKET, u_key, "cards")
        cid_str = str(card_id_str)
        if cid_str not in user_cards or not isinstance(user_cards[cid_str], dict):
            return False, False, None

        current_locked = bool(user_cards[cid_str].get("locked", False))
        new_locked = not current_locked
        user_cards[cid_str]["locked"] = new_locked
        save_data(data)
        return True, new_locked, copy.deepcopy(user_cards[cid_str])


def preview_duplicate_cards(guild_id: int, user_id: int) -> dict:
    """
    보유 수량이 2장 이상(count >= 2)이고 잠금(locked)되지 않은 카드들의
    초과분(count - 1) 크리스탈 변환 예상치 및 개별 중복 카드 목록을 계산합니다. (원본 1장은 무조건 보존)
    """
    data = load_data()
    u_key = str(user_id)
    user_cards = safe_get_dict(data, "gacha_users", GLOBAL_GACHA_BUCKET, u_key, "cards")

    summary = {
        "total_excess_cards": 0,
        "total_crystals": 0,
        "by_rarity": {
            "rarity_4": {"count": 0, "crystals": 0, "label": f"★★★★ ({DUPLICATE_CRYSTAL_RATES['rarity_4']}💎)"},
            "rarity_birthday": {"count": 0, "crystals": 0, "label": f"🎀생일 ({DUPLICATE_CRYSTAL_RATES['rarity_birthday']}💎)"},
            "rarity_3": {"count": 0, "crystals": 0, "label": f"★★★ ({DUPLICATE_CRYSTAL_RATES['rarity_3']}💎)"},
            "rarity_2": {"count": 0, "crystals": 0, "label": f"★★ ({DUPLICATE_CRYSTAL_RATES['rarity_2']}💎)"},
            "rarity_1": {"count": 0, "crystals": 0, "label": f"★ ({DUPLICATE_CRYSTAL_RATES['rarity_1']}💎)"}
        },
        "locked_skipped": 0,
        "cards": [],
    }

    for cid_str, c in user_cards.items():
        if not isinstance(c, dict):
            continue
        cnt = _safe_card_int(c.get("count", 1), 1)
        if cnt < 2:
            continue
        if c.get("locked", False):
            summary["locked_skipped"] += (cnt - 1)
            continue

        excess = cnt - 1
        r_type = c.get("rarity_type", "rarity_2")
        rate = DUPLICATE_CRYSTAL_RATES.get(r_type, 4)
        gained = excess * rate

        summary["total_excess_cards"] += excess
        summary["total_crystals"] += gained
        if r_type in summary["by_rarity"]:
            summary["by_rarity"][r_type]["count"] += excess
            summary["by_rarity"][r_type]["crystals"] += gained

        summary["cards"].append({
            "id": str(c.get("id") or cid_str),
            "char_id": _safe_card_int(c.get("char_id", 99), 99),
            "char_name": str(c.get("char_name") or "캐릭터"),
            "prefix": str(c.get("prefix") or "카드"),
            "unit": str(c.get("unit") or "세카이"),
            "rarity_type": r_type,
            "rarity_label": get_card_rarity_label(c),
            "rarity_short": get_card_rarity_short_label(c),
            "star_num": _safe_card_int(c.get("star_num", 2), 2),
            "master_rank": _safe_card_int(c.get("master_rank", 0), 0),
            "count": cnt,
            "excess": excess,
            "rate": rate,
            "crystals": gained,
            "limit_label": str(c.get("limit_label") or "통상"),
        })

    summary["cards"].sort(key=lambda item: (
        -int(item.get("crystals", 0)),
        -int(item.get("star_num", 1)),
        -int(item.get("excess", 1)),
        int(item.get("char_id", 99)),
        str(item.get("id", "")),
    ))
    return summary


def execute_duplicate_card_conversion(
    guild_id: int,
    user_id: int,
    target_card_ids: list[str] | set[str] | None = None,
) -> dict:
    """
    잠금되지 않은 2장 이상 보유 카드들의 초과분(count - 1)을 크리스탈로 변환합니다.
    - target_card_ids가 None이면 변환 가능한 모든 중복 카드를 일괄 변환합니다.
    - target_card_ids가 지정되면 해당 카드 ID들만 선택 변환합니다.
    - 일일 크리스탈 변환 한도(DUPLICATE_CONVERT_DAILY_CRYSTAL_CAP)를 초과하는 카드 수량은 소모하지 않고 안전하게 유지합니다.
    """
    target_set = {str(cid) for cid in target_card_ids if cid and str(cid) != "NONE"} if target_card_ids is not None else None
    today_str = get_today_str()
    daily_cap = DUPLICATE_CONVERT_DAILY_CRYSTAL_CAP
    with _DATA_LOCK:
        data = load_data()
        u_key = str(user_id)
        profile = ensure_user_profile(data, u_key)
        u_obj = ensure_dict_path(data, "gacha_users", GLOBAL_GACHA_BUCKET, u_key)
        u_obj["total_pulls"] = get_proseka_user_total_pulls(u_obj)
        user_cards = safe_get_dict(data, "gacha_users", GLOBAL_GACHA_BUCKET, u_key, "cards")

        dup_log = profile.setdefault("dup_convert_log", {"date": today_str, "crystals": 0})
        if not isinstance(dup_log, dict) or dup_log.get("date") != today_str:
            dup_log = {"date": today_str, "crystals": 0}
            profile["dup_convert_log"] = dup_log
        used_today = max(0, _safe_card_int(dup_log.get("crystals"), 0))
        remaining_cap = max(0, daily_cap - used_today)

        total_converted = 0
        total_gained = 0
        converted_ids: list[str] = []
        remaining_counts: dict[str, int] = {}
        details = []
        capped = False

        for cid_str, c in user_cards.items():
            if not isinstance(c, dict):
                continue
            card_id_key = str(c.get("id") or cid_str)
            if target_set is not None and (cid_str not in target_set and card_id_key not in target_set):
                continue
            cnt = _safe_card_int(c.get("count", 1), 1)
            if cnt < 2 or c.get("locked", False):
                continue
            excess = cnt - 1
            r_type = c.get("rarity_type", "rarity_2")
            rate = max(1, DUPLICATE_CRYSTAL_RATES.get(r_type, 4))

            if remaining_cap < rate:
                capped = True
                continue
            max_by_cap = remaining_cap // rate
            take = min(excess, max_by_cap)
            if take <= 0:
                capped = True
                continue
            if take < excess:
                capped = True

            gained = take * rate
            new_cnt = cnt - take
            c["count"] = new_cnt
            remaining_counts[card_id_key] = new_cnt
            remaining_cap -= gained
            total_converted += take
            total_gained += gained
            converted_ids.append(card_id_key)
            details.append(f"`{c.get('rarity_label', '★★')}` **{c.get('char_name', '캐릭터')}** [{c.get('prefix', '카드')}] (`-{take}장` ➔ `+{gained:,}💎`)")

        if total_converted > 0:
            u_obj["converted_duplicates"] = _safe_card_int(u_obj.get("converted_duplicates"), 0) + total_converted
            profile["crystals"] = profile.get("crystals", 0) + total_gained
            dup_log["crystals"] = used_today + total_gained
            save_data(data)

        return {
            "converted_count": total_converted,
            "converted_unique": len(converted_ids),
            "converted_ids": converted_ids,
            "remaining_counts": remaining_counts,
            "gained_crystals": total_gained,
            "current_crystals": profile.get("crystals", 0),
            "daily_used": used_today + total_gained,
            "daily_cap": daily_cap,
            "capped": capped or (used_today >= daily_cap),
            "details": details,
        }


def get_card_pokedex_stats(guild_id: int, user_id: int) -> dict:
    """
    프로세카 한국 서버 전체 마스터 DB(PROSEKA_KR_CARDS)와 유저의 보유 카드를 대조하여
    전체 도감 수집률, 캐릭터별(26명) 수집률(%), 성급별 수집 현황, 미획득 카드 및 보유 카드 목록을 반환합니다.
    """
    data = load_data()
    u_key = str(user_id)
    user_cards_map = {
        str(cid): val for cid, val in safe_get_dict(data, "gacha_users", GLOBAL_GACHA_BUCKET, u_key, "cards").items()
        if isinstance(val, dict)
    }
    owned_id_set = set(user_cards_map.keys())

    master_pool = list(PROSEKA_KR_CARDS) if PROSEKA_KR_CARDS else build_fallback_proseka_cards()
    owned_list = []
    unowned_list = []

    char_buckets = {}
    for cid_num, c_meta in CHARACTER_MAP.items():
        char_buckets[cid_num] = {
            "char_id": cid_num,
            "char_name": c_meta["name"],
            "unit": c_meta["unit"],
            "owned_count": 0,
            "total_count": 0,
            "rate": 0.0,
            "bar": "",
            "owned_cards": [],
            "unowned_cards": []
        }

    rarity_stats = {
        "rarity_4": {"label": "★★★★", "owned": 0, "total": 0},
        "rarity_birthday": {"label": "🎀생일", "owned": 0, "total": 0},
        "rarity_3": {"label": "★★★", "owned": 0, "total": 0},
        "rarity_2": {"label": "★★", "owned": 0, "total": 0},
        "rarity_1": {"label": "★", "owned": 0, "total": 0}
    }

    for mc in master_pool:
        if not isinstance(mc, dict):
            continue
        mc_id_str = str(mc.get("id"))
        c_id = mc.get("char_id")
        r_type = mc.get("rarity_type", "rarity_2")
        is_owned = mc_id_str in owned_id_set

        item = dict(mc)
        if is_owned:
            u_card = user_cards_map[mc_id_str]
            item["count"] = u_card.get("count", 1)
            item["locked"] = bool(u_card.get("locked", False))
            item["obtained_at"] = u_card.get("obtained_at", "-")
            owned_list.append(item)
        else:
            item["count"] = 0
            item["locked"] = False
            unowned_list.append(item)

        if r_type in rarity_stats:
            rarity_stats[r_type]["total"] += 1
            if is_owned:
                rarity_stats[r_type]["owned"] += 1

        if c_id in char_buckets:
            char_buckets[c_id]["total_count"] += 1
            if is_owned:
                char_buckets[c_id]["owned_count"] += 1
                char_buckets[c_id]["owned_cards"].append(item)
            else:
                char_buckets[c_id]["unowned_cards"].append(item)

    sort_key = lambda x: (-x.get("star_num", 1), -int(x.get("is_limited", False)), x.get("char_id", 99), x.get("id", 0))
    owned_list.sort(key=sort_key)
    unowned_list.sort(key=sort_key)

    by_character = []
    for cid_num in sorted(char_buckets.keys()):
        b = char_buckets[cid_num]
        tot = b["total_count"]
        own = b["owned_count"]
        rate = (own / tot * 100.0) if tot > 0 else 0.0
        b["rate"] = rate
        b["bar"] = format_progress_bar(own, max(1, tot), slots=5)
        b["owned_cards"].sort(key=sort_key)
        b["unowned_cards"].sort(key=sort_key)
        by_character.append(b)

    total_master = len(master_pool)
    total_owned = len(owned_list)
    total_unowned = len(unowned_list)
    overall_rate = (total_owned / total_master * 100.0) if total_master > 0 else 0.0
    overall_bar = f"{format_progress_bar(total_owned, max(1, total_master), slots=10)} **{overall_rate:.1f}%**"

    return {
        "total_master": total_master,
        "total_owned": total_owned,
        "total_unowned": total_unowned,
        "overall_rate": overall_rate,
        "overall_bar": overall_bar,
        "by_rarity": rarity_stats,
        "by_character": by_character,
        "owned_cards": owned_list,
        "unowned_cards": unowned_list
    }


def _transfer_single_card(g_users: dict, profiles: dict, from_uid: str, to_uid: str, card_id_str: str) -> dict:
    """특정 유저의 보관함에서 카드를 1장 차감하여 대상 유저의 보관함으로 이전"""
    from_user_obj = ensure_dict_path(g_users, from_uid)
    from_user_obj["total_pulls"] = get_proseka_user_total_pulls(from_user_obj)
    from_cards = ensure_dict_path(from_user_obj, "cards")
    to_cards = ensure_dict_path(g_users, to_uid, "cards")
    cid_s = str(card_id_str)

    src_card = copy.deepcopy(from_cards[cid_s])
    src_card["locked"] = False
    now_str = get_now_datetime_str()

    # 보내는 유저 카드 수량 1 차감 (0장이 되면 보관함 및 덱에서 제거)
    if from_cards[cid_s].get("count", 1) > 1:
        from_cards[cid_s]["count"] -= 1
    else:
        del from_cards[cid_s]
        if from_uid in profiles and isinstance(profiles[from_uid], dict) and isinstance(profiles[from_uid].get("deck"), list):
            profiles[from_uid]["deck"] = [cid for cid in profiles[from_uid]["deck"] if str(cid) != cid_s]
        from_g_user = g_users.get(from_uid)
        if isinstance(from_g_user, dict) and isinstance(from_g_user.get("deck"), list):
            from_g_user["deck"] = [cid for cid in from_g_user["deck"] if str(cid) != cid_s]

    # 받는 유저 보관함에 1장 추가
    if cid_s in to_cards and isinstance(to_cards[cid_s], dict):
        to_cards[cid_s]["count"] = to_cards[cid_s].get("count", 1) + 1
        to_cards[cid_s]["last_obtained_at"] = now_str
    else:
        src_card["count"] = 1
        src_card["obtained_at"] = now_str
        src_card["last_obtained_at"] = now_str
        to_cards[cid_s] = src_card

    return src_card


def execute_card_trade(guild_id: int, requester_id: int, target_id: int, req_card_id: str, target_card_id: str):
    """
    유저 간 1:1 카드 교환 실행 (상대방 수락 시 호출).
    신청자의 크리스탈 100개를 차감하고 두 유저의 카드를 1장씩 맞교환합니다.
    잠금(🔒) 상태인 카드는 교환할 수 없습니다.
    """
    with _DATA_LOCK:
        data = load_data()
        r_key = str(requester_id)
        t_key = str(target_id)
        if r_key == t_key:
            return False, "자기 자신과는 카드를 교환할 수 없습니다.", None, None, 0

        req_prof = ensure_user_profile(data, r_key)
        ensure_user_profile(data, t_key)

        req_crystals = req_prof.get("crystals", 0)
        if req_crystals < 100:
            return False, f"신청자(<@{requester_id}>)의 크리스탈이 부족합니다. (필요: `100개` / 보유: `{req_crystals}개`)", None, None, req_crystals

        g_users = ensure_dict_path(data, "gacha_users", GLOBAL_GACHA_BUCKET)
        req_cards = safe_get_dict(g_users, r_key, "cards")
        tgt_cards = safe_get_dict(g_users, t_key, "cards")

        if req_card_id not in req_cards or not isinstance(req_cards[req_card_id], dict) or req_cards[req_card_id].get("count", 0) < 1:
            return False, f"신청자(<@{requester_id}>)가 해당 카드를 더 이상 보유하고 있지 않습니다.", None, None, req_crystals
        if target_card_id not in tgt_cards or not isinstance(tgt_cards[target_card_id], dict) or tgt_cards[target_card_id].get("count", 0) < 1:
            return False, f"수락자(<@{target_id}>)가 해당 카드를 더 이상 보유하고 있지 않습니다.", None, None, req_crystals

        if req_cards[req_card_id].get("locked", False):
            return False, f"신청자(<@{requester_id}>)의 카드가 `🔒 잠금` 상태여서 교환할 수 없습니다. (`/설정` ➔ `🎒 프로세카 카드 보관함`에서 잠금 해제 필요)", None, None, req_crystals
        if tgt_cards[target_card_id].get("locked", False):
            return False, f"수락자(<@{target_id}>)의 카드가 `🔒 잠금` 상태여서 교환할 수 없습니다. (`/설정` ➔ `🎒 프로세카 카드 보관함`에서 잠금 해제 필요)", None, None, req_crystals

        req_prof["crystals"] = req_crystals - 100
        remaining_crystals = req_prof["crystals"]

        given_card = _transfer_single_card(g_users, data["user_profiles"], r_key, t_key, req_card_id)
        received_card = _transfer_single_card(g_users, data["user_profiles"], t_key, r_key, target_card_id)

        save_data(data)
        return True, "교환 성공", given_card, received_card, remaining_crystals


def execute_partner_gift(guild_id: int, sender_id: int, partner_id: int, card_id: str):
    """
    파트너에게 카드 1장 선물 실행 (50 크리스탈 소모). 잠금 카드는 보호됩니다.
    """
    with _DATA_LOCK:
        data = load_data()
        s_key = str(sender_id)
        p_key = str(partner_id)

        sender_prof = ensure_user_profile(data, s_key)
        ensure_user_profile(data, p_key)

        sender_crystals = sender_prof.get("crystals", 0)
        if sender_crystals < 50:
            return False, f"선물에 필요한 크리스탈이 부족합니다! (필요: `50개` / 현재 보유: `{sender_crystals}개` — `/출석체크` 또는 `/설정`의 `💎 중복 카드 변환`으로 획득 가능)", None, sender_crystals

        g_users = ensure_dict_path(data, "gacha_users", GLOBAL_GACHA_BUCKET)
        sender_cards = safe_get_dict(g_users, s_key, "cards")
        if card_id not in sender_cards or not isinstance(sender_cards[card_id], dict) or sender_cards[card_id].get("count", 0) < 1:
            return False, "선물하려는 카드를 보유하고 있지 않습니다.", None, sender_crystals

        if sender_cards[card_id].get("locked", False):
            return False, "해당 카드는 `🔒 잠금` 상태입니다! 선물하려면 `/설정` (`🎒 프로세카 카드 보관함`)에서 먼저 잠금을 해제해 주세요.", None, sender_crystals

        sender_prof["crystals"] = sender_crystals - 50
        remaining_crystals = sender_prof["crystals"]

        gifted_card = _transfer_single_card(g_users, data["user_profiles"], s_key, p_key, card_id)
        save_data(data)
        return True, "선물 성공", gifted_card, remaining_crystals


# ==========================================
# 5. D-Day 계산, 은하수 게이지 및 음악 추천 보조 함수
# ==========================================
def parse_dday_plus_one_flag(raw_val) -> bool:
    """모달/옵션에서 입력된 지나간 날짜 +1일 계산 플래그를 bool로 파싱합니다."""
    if isinstance(raw_val, bool):
        return raw_val
    s = str(raw_val or "").strip().lower()
    return s in ("+1", "1", "예", "네", "y", "yes", "true", "on", "적용", "o", "ㅇ")


def get_dday_info(target_date_str: str, plus_one: bool = False):
    today = datetime.datetime.now(KST).date()
    target_date = datetime.datetime.strptime(target_date_str, "%Y-%m-%d").date()
    diff = (target_date - today).days
    if diff > 0:
        return diff, f"D-{diff}"
    elif diff == 0:
        return 0, "D-Day"
    else:
        elapsed = abs(diff) + (1 if plus_one else 0)
        return diff, f"D+{elapsed}"


def format_dday_channel_name(name: str, date_str: str, emoji: str = "🌠", plus_one: bool = False):
    _, dday_text = get_dday_info(date_str, plus_one=plus_one)
    clean_emoji = emoji.strip() if emoji and emoji.strip() else "🌠"
    return f"{clean_emoji}ㅣ{name} / {dday_text}"


def get_embed_color(diff_days):
    if 0 <= diff_days <= 3:
        return discord.Color.red()
    elif diff_days < 0:
        return discord.Color.dark_grey()
    return discord.Color.from_rgb(0, 204, 221)


def add_chunked_embed_fields(
    embed: discord.Embed,
    base_name: str,
    lines: list[str],
    empty_text: str = "없음",
    separator: str = "\n\n",
    max_chars: int = 950
):
    """
    디스코드 임베드 필드(field.value)의 1024자 제한(HTTPException 50035)을 초과하지 않도록
    줄 단위 항목들을 안전하게 분할하여 여러 필드로 자동 추가합니다.
    """
    if not lines:
        embed.add_field(name=base_name, value=empty_text, inline=False)
        return

    chunks = []
    current_chunk = []
    current_len = 0
    sep_len = len(separator)

    for line in lines:
        safe_line = line[:max_chars]
        add_len = len(safe_line) + (sep_len if current_chunk else 0)
        if current_chunk and (current_len + add_len > max_chars):
            chunks.append(separator.join(current_chunk))
            current_chunk = [safe_line]
            current_len = len(safe_line)
        else:
            current_chunk.append(safe_line)
            current_len += add_len

    if current_chunk:
        chunks.append(separator.join(current_chunk))

    total_chunks = len(chunks)
    for idx, ch_val in enumerate(chunks[:10], start=1):
        field_name = base_name if total_chunks == 1 else f"{base_name} ({idx}/{total_chunks})"
        embed.add_field(name=field_name, value=ch_val, inline=False)


def get_dday_color_theme(diff_days: int):
    """
    남은 기간(diff_days)에 따라 은하수 잔디 막대 그래프의 색상 블록, 헤드 아이콘,
    상태 배지, ANSI 컬러 코드 및 디스코드 임베드 RGB 색상을 동적으로 반환합니다.
    """
    if diff_days < 0:
        return {
            "fill_block": "⬜",
            "head_block": "✨",
            "empty_block": "🌑",
            "badge": "📦 경과 완료",
            "color_label": "SLATE (종료)",
            "ansi_code": "\u001b[0;37m",
            "rgb": (100, 116, 139)
        }
    elif diff_days == 0:
        return {
            "fill_block": "🟨",
            "head_block": "🌟",
            "empty_block": "🌑",
            "badge": "🌟 D-Day 당일!",
            "color_label": "GOLD (당일)",
            "ansi_code": "\u001b[1;33m",
            "rgb": (245, 158, 11)
        }
    elif diff_days <= 3:
        return {
            "fill_block": "🟥",
            "head_block": "☄️",
            "empty_block": "⬛",
            "badge": "🔥 임박 (3일 이내)",
            "color_label": "CRIMSON (임박)",
            "ansi_code": "\u001b[1;31m",
            "rgb": (244, 63, 94)
        }
    elif diff_days <= 7:
        return {
            "fill_block": "🟧",
            "head_block": "🌠",
            "empty_block": "⬛",
            "badge": "⚡ 주의 (1주 이내)",
            "color_label": "AMBER (1주내)",
            "ansi_code": "\u001b[0;33m",
            "rgb": (249, 115, 22)
        }
    elif diff_days <= 30:
        return {
            "fill_block": "🟦",
            "head_block": "🌠",
            "empty_block": "🌑",
            "badge": "🌌 순항 (1개월 이내)",
            "color_label": "CYAN (순항)",
            "ansi_code": "\u001b[1;36m",
            "rgb": (6, 182, 212)
        }
    else:
        return {
            "fill_block": "🟩",
            "head_block": "🌠",
            "empty_block": "🌑",
            "badge": "🌱 여유 (장기 일정)",
            "color_label": "EMERALD (여유)",
            "ansi_code": "\u001b[1;32m",
            "rgb": (16, 185, 129)
        }


def build_dday_galaxy_grass_bar(start_str: str, target_str: str, width: int = 12):
    """
    시작일(start_str)부터 목표일(target_str)까지의 진행률과 남은 기간(diff)을 분석해
    남은 기간에 따라 색상이 동적으로 변하는 '은하수 잔디 막대 그래프' 정보를 반환합니다.
    """
    today = datetime.datetime.now(KST).date()
    target = datetime.datetime.strptime(target_str, "%Y-%m-%d").date()
    try:
        start = datetime.datetime.strptime(start_str, "%Y-%m-%d").date()
    except Exception:
        start = today

    diff_days = (target - today).days
    # 시작일이 목표일과 같거나 목표일보다 미래로 잘못 잡혀 있는 경우, 최소 14일 또는 남은 기간 기준으로 보정하여 진행률 시각화
    if start >= target and diff_days > 0:
        start = target - datetime.timedelta(days=max(diff_days + 3, 14))

    total_days = max(1, (target - start).days)
    passed_days = max(0, (today - start).days)
    theme = get_dday_color_theme(diff_days)

    if diff_days == 0:
        percent = 100
        grass_bar = (theme["fill_block"] * (width - 1)) + theme["head_block"]
    elif diff_days < 0:
        percent = 100
        grass_bar = theme["fill_block"] * width
    else:
        raw_pct = (passed_days / total_days) * 100.0
        # 남은 기간에 따른 최소 시각적 채움 보정 (막대가 완전히 비어 보이지 않도록)
        if passed_days == 0 and diff_days <= 30:
            raw_pct = max(raw_pct, round(((30 - diff_days) / 30) * 85))
        percent = int(min(99, max(5 if diff_days <= 30 else 0, round(raw_pct))))
        filled_cnt = min(width - 1, max(0, round((percent / 100.0) * width)))
        empty_cnt = max(0, width - filled_cnt - 1)
        grass_bar = (theme["fill_block"] * filled_cnt) + theme["head_block"] + (theme["empty_block"] * empty_cnt)

    return {
        "diff_days": diff_days,
        "total_days": total_days,
        "passed_days": min(passed_days, total_days),
        "percent": percent,
        "grass_bar": grass_bar,
        "badge": theme["badge"],
        "color_label": theme["color_label"],
        "fill_block": theme["fill_block"],
        "ansi_code": theme["ansi_code"],
        "rgb": theme["rgb"],
        "formatted": f"{grass_bar} **`{percent}%`** · {theme['badge']}"
    }


def get_galaxy_progress_bar(start_str, target_str):
    """기존 호환용 은하수 진행률 바 — 남은 기간에 따라 색상이 변하는 은하수 잔디 막대 그래프로 반환"""
    info = build_dday_galaxy_grass_bar(start_str, target_str, width=10)
    return f"{info['grass_bar']} **{info['percent']}%** ({info['badge']})"


def dday_belongs_to_guild(info: dict, guild: Any, bot: Any = None) -> bool:
    """해당 D-Day 항목이 지정된 서버(guild)에 속하는지 판별합니다."""
    if not isinstance(info, dict):
        return False
    if guild is None:
        return True
    gid = getattr(guild, "id", guild)
    d_guild_id = info.get("guild_id")
    if d_guild_id is not None and str(d_guild_id).isdigit() and int(d_guild_id) > 0:
        return int(d_guild_id) == int(gid)
    # 레거시(guild_id 미기록/0) 항목: 연결된 채널이나 카테고리가 현재 서버에 있으면 인정
    ch_id = info.get("channel_id")
    if ch_id is not None and str(ch_id).isdigit():
        ch_int = int(ch_id)
        if hasattr(guild, "get_channel") and guild.get_channel(ch_int) is not None:
            return True
        # 다른 서버에 실제로 존재하는 채널이면 타 서버 일정이므로 제외
        if bot is not None and hasattr(bot, "get_channel"):
            other_ch = bot.get_channel(ch_int)
            other_gid = getattr(getattr(other_ch, "guild", None), "id", None)
            if other_gid is not None and int(other_gid) != int(gid):
                return False
    cat_id = info.get("category_id")
    if cat_id is not None and str(cat_id).isdigit():
        cat_int = int(cat_id)
        if hasattr(guild, "get_channel") and guild.get_channel(cat_int) is not None:
            return True
        if bot is not None and hasattr(bot, "get_channel"):
            other_cat = bot.get_channel(cat_int)
            other_gid = getattr(getattr(other_cat, "guild", None), "id", None)
            if other_gid is not None and int(other_gid) != int(gid):
                return False
    # 채널이 이미 삭제되었거나 채널 없이 등록된 구버전 레거시 일정은 유실되지 않도록 표시
    return True


def filter_guild_ddays(ddays: dict, guild: Any, bot: Any = None) -> dict:
    """전체 D-Day 맵에서 현재 서버(guild) 소속 항목만 필터링합니다."""
    return {
        k: v
        for k, v in as_dict(ddays).items()
        if isinstance(v, dict) and dday_belongs_to_guild(v, guild, bot=bot)
    }


def get_dday_display_name(key: str, info: dict) -> str:
    """충돌 방지 내부 키(name#guild_id)가 사용된 경우에도 사용자에게는 깔끔한 표시 이름을 반환합니다."""
    if isinstance(info, dict):
        dn = str(info.get("display_name") or "").strip()
        if dn:
            return dn
    return str(key)


def resolve_dday_storage_key(ddays: dict, name: str, guild_id: int | None) -> str:
    """
    서로 다른 서버에서 동일한 D-Day 이름을 등록해도 기존 서버 일정을 덮어쓰지 않도록
    충돌 시 서버 전용 내부 키(name#guild_id)를 반환합니다.
    """
    d_map = as_dict(ddays)
    if not guild_id:
        return name
    # 이미 이 서버에 같은 display_name으로 등록된 충돌 키가 있으면 재사용(업데이트)
    scoped_key = f"{name}#{int(guild_id)}"
    if scoped_key in d_map:
        return scoped_key
    existing = d_map.get(name)
    if not isinstance(existing, dict):
        return name
    ex_gid = existing.get("guild_id")
    if ex_gid is None or (str(ex_gid).isdigit() and int(ex_gid) == int(guild_id)):
        return name
    return scoped_key


_GUILD_ISOLATED_SETTING_KEYS = {
    "dday_alert_channel_id",
    "default_category_id",
    "dday_board_channel_id",
}


def get_guild_setting(data: dict, guild_id: int | None, key: str, fallback_global: bool = True):
    """서버별 설정(guild_settings[guild_id][key])을 우선 조회합니다. 채널/카테고리 ID는 타 서버 오염 방지를 위해 전역 폴백을 차단합니다."""
    if guild_id:
        gs = safe_get_dict(data, "guild_settings", str(guild_id))
        if key in gs and gs[key] is not None:
            return gs[key]
        if key in _GUILD_ISOLATED_SETTING_KEYS:
            return None
    if fallback_global:
        return as_dict(data.get("settings")).get(key)
    return None


def set_guild_setting(data: dict, guild_id: int | None, key: str, value: Any) -> None:
    """서버별 설정(guild_settings[guild_id][key])에 저장합니다 (guild_id 없을 때만 전역 settings 저장)."""
    if guild_id:
        gs = ensure_dict_path(data, "guild_settings", str(guild_id))
        gs[key] = value
    else:
        s_map = ensure_dict_path(data, "settings")
        s_map[key] = value


def get_guild_music_prefs(data: dict, guild_id: int | None) -> dict:
    """서버별 음악 추천 취향(guild_music_prefs[guild_id])을 반환하며, 미설정 서버에는 타 서버 channel_id가 섞이지 않은 기본값을 반환합니다."""
    if guild_id:
        gp = safe_get_dict(data, "guild_music_prefs", str(guild_id))
        if gp:
            return gp
        base = copy.deepcopy(as_dict(data.get("music_prefs")) or DEFAULT_CONFIG["music_prefs"])
        base["channel_id"] = None
        return base
    return as_dict(data.get("music_prefs")) or copy.deepcopy(DEFAULT_CONFIG["music_prefs"])


def build_dday_grass_board_summary(ddays_dict: dict):
    """
    등록된 모든 D-Day 일정을 '은하수 잔디 막대 그래프' 비교 보드 형태로 생성합니다.
    남은 기간에 따라 🟨(당일) / 🟥(임박 1~3일) / 🟧(주의 4~7일) / 🟦(순항 8~30일) / 🟩(여유 31일+) 색상이 변화합니다.
    """
    items = []
    counts = {"dday": 0, "urgent": 0, "soon": 0, "normal": 0, "relaxed": 0, "past": 0}

    for name, info in sorted(ddays_dict.items(), key=lambda x: x[1].get("date", "9999-12-31")):
        if not isinstance(info, dict):
            continue
        date_str = info.get("date", get_today_str())
        start_str = info.get("start_date", get_today_str())
        plus_one = bool(info.get("plus_one", False))
        try:
            diff, dday_text = get_dday_info(date_str, plus_one=plus_one)
            bar_data = build_dday_galaxy_grass_bar(start_str, date_str, width=12)
        except Exception:
            continue

        if diff == 0:
            counts["dday"] += 1
        elif 1 <= diff <= 3:
            counts["urgent"] += 1
        elif 4 <= diff <= 7:
            counts["soon"] += 1
        elif 8 <= diff <= 30:
            counts["normal"] += 1
        elif diff > 30:
            counts["relaxed"] += 1
        else:
            counts["past"] += 1

        items.append({
            "name": get_dday_display_name(name, info),
            "storage_key": name,
            "date": date_str,
            "start_date": start_str,
            "emoji": info.get("emoji", "🌠"),
            "repeat": bool(info.get("repeat", False)),
            "plus_one": plus_one,
            "channel_id": info.get("channel_id"),
            "diff": diff,
            "dday_text": dday_text,
            **bar_data
        })

    return {
        "items": items,
        "counts": counts
    }


def get_timestamp_galaxy_bar(start_ms: int, end_ms: int):
    """밀리초(ms) 타임스탬프 기준 실시간 은하수 진행률 바 & 남은 시간 계산 (/이벤트 전용)"""
    now_ms = int(time.time() * 1000)
    if now_ms < start_ms:
        rem_sec = max(0, (start_ms - now_ms) // 1000)
        d, rem = divmod(rem_sec, 86400)
        h, rem = divmod(rem, 3600)
        m, _ = divmod(rem, 60)
        return "🌠" + ("🌑" * 9) + f" **0%** (시작까지 `{d}일 {h}시간 {m}분`)"
    if now_ms >= end_ms or end_ms <= start_ms:
        return "✨" * 10 + " **100%** (종료됨)"

    total_ms = end_ms - start_ms
    passed_ms = now_ms - start_ms
    percent = min(100.0, max(0.0, (passed_ms / total_ms) * 100))
    filled_count = min(9, int(percent // 10))
    empty_count = max(0, 10 - filled_count - 1)
    bar = ("🌌" * filled_count) + "🌠" + ("🌑" * empty_count)

    rem_sec = max(0, (end_ms - now_ms) // 1000)
    d, rem = divmod(rem_sec, 86400)
    h, rem = divmod(rem, 3600)
    m, _ = divmod(rem, 60)
    return f"{bar} **{int(percent)}%** (남은 시간: `{d}일 {h}시간 {m}분`)"


_SPOTIFY_TOKEN_LOCK = threading.Lock()
_SPOTIFY_TOKEN_CACHE: dict[str, Any] = {"token": "", "exp": 0.0, "key": ("", "")}


def clear_spotify_token_cache() -> None:
    """Spotify client-credentials 토큰 캐시를 즉시 비웁니다."""
    with _SPOTIFY_TOKEN_LOCK:
        _SPOTIFY_TOKEN_CACHE["token"] = ""
        _SPOTIFY_TOKEN_CACHE["exp"] = 0.0
        _SPOTIFY_TOKEN_CACHE["key"] = ("", "")


def get_spotify_access_token():
    if not SPOTIPY_CLIENT_ID or not SPOTIPY_CLIENT_SECRET:
        return None, "SPOTIPY_CLIENT_ID 또는 SECRET 값이 비어 있습니다."
    cred_key = (SPOTIPY_CLIENT_ID, SPOTIPY_CLIENT_SECRET)
    now_m = time.monotonic()
    with _SPOTIFY_TOKEN_LOCK:
        if _SPOTIFY_TOKEN_CACHE.get("key") == cred_key and _SPOTIFY_TOKEN_CACHE.get("token") and now_m < float(_SPOTIFY_TOKEN_CACHE.get("exp") or 0.0):
            return _SPOTIFY_TOKEN_CACHE["token"], None
    try:
        res = requests.post(
            "https://accounts.spotify.com/api/token",
            data={"grant_type": "client_credentials"},
            auth=cred_key,
            timeout=8
        )
        if res.status_code != 200:
            return None, f"토큰 발급 실패 (HTTP {res.status_code})"
        payload = as_dict(res.json())
        token = str(payload.get("access_token") or "").strip()
        if not token:
            return None, "토큰 발급 실패 (응답 토큰 없음)"
        try:
            expires_in = float(payload.get("expires_in") or 3600)
        except (TypeError, ValueError):
            expires_in = 3600.0
        ttl = min(3000.0, max(60.0, expires_in - 60.0))
        with _SPOTIFY_TOKEN_LOCK:
            _SPOTIFY_TOKEN_CACHE["token"] = token
            _SPOTIFY_TOKEN_CACHE["exp"] = time.monotonic() + ttl
            _SPOTIFY_TOKEN_CACHE["key"] = cred_key
        return token, None
    except Exception as e:
        return None, f"토큰 요청 오류: {e}"


def fetch_spotify_playlist_fallback(playlist_id):
    try:
        embed_url = f"https://open.spotify.com/embed/playlist/{playlist_id}"
        headers = {"User-Agent": "Mozilla/5.0"}
        res = requests.get(embed_url, headers=headers, timeout=8)
        if res.status_code != 200:
            return None, "플레이리스트에 접근할 수 없습니다."
        match = re.search(r'<script id="__NEXT_DATA__" type="application/json">(.*?)</script>', res.text)
        if not match:
            return None, "플레이리스트 데이터를 읽을 수 없습니다."
        next_data = as_dict(json.loads(match.group(1)))
        entity = safe_get_dict(next_data, "props", "pageProps", "state", "data", "entity")
        track_list = entity.get("trackList", [])
        if not isinstance(track_list, list) or not track_list:
            return None, "플레이리스트에 곡이 없거나 비공개 상태입니다."
        chosen = as_dict(random.choice(track_list))
        uri = chosen.get("uri", "")
        track_id = uri.split(":")[-1] if ":" in uri else ""
        track_url = f"https://open.spotify.com/track/{track_id}" if track_id else f"https://open.spotify.com/playlist/{playlist_id}"
        visual = safe_get_dict(entity, "visualIdentity").get("image", [])
        cover_img = visual[0].get("url") if (visual and isinstance(visual, list) and isinstance(visual[0], dict)) else None
        return {
            "platform": "Spotify",
            "title": chosen.get("title", "제목 없음"),
            "artist": chosen.get("subtitle", "알 수 없는 아티스트"),
            "url": track_url,
            "image": cover_img
        }, None
    except Exception as e:
        return None, f"플레이리스트 추출 실패: {e}"


def fetch_spotify_track(genre=None, artist=None, playlist_url=None):
    token, err = get_spotify_access_token()
    if err or not token:
        return None, f"Spotify 인증 오류: {err}"
    headers = {"Authorization": f"Bearer {token}"}
    try:
        if playlist_url:
            match = re.search(r"playlist/([a-zA-Z0-9]+)", playlist_url)
            if not match:
                return None, "올바른 스포티파이 플레이리스트 링크가 아닙니다."
            playlist_id = match.group(1)
            api_url = f"https://api.spotify.com/v1/playlists/{playlist_id}/tracks"
            res = requests.get(api_url, headers=headers, params={"market": "KR", "limit": 50}, timeout=8)
            if res.status_code != 200:
                return fetch_spotify_playlist_fallback(playlist_id)
            items = res.json().get("items", [])
            tracks = [item["track"] for item in items if item and item.get("track") and item["track"].get("id")]
            if not tracks:
                return fetch_spotify_playlist_fallback(playlist_id)
            track = random.choice(tracks)
        else:
            query_parts = []
            if artist and artist.strip():
                query_parts.append(f"artist:{artist.strip()}")
            if genre and genre.strip():
                query_parts.append(f"genre:{genre.strip()}")
            query = " ".join(query_parts) if query_parts else get_mood_keyword()
            offset = random.randint(0, 10) if query_parts else random.randint(0, 30)
            search_url = "https://api.spotify.com/v1/search"
            res = requests.get(search_url, headers=headers, params={"q": query, "type": "track", "market": "KR", "offset": offset}, timeout=8)
            if res.status_code != 200:
                res = requests.get(search_url, headers=headers, params={"q": query, "type": "track", "market": "KR"}, timeout=8)
            if res.status_code != 200:
                return None, f"Spotify API 검색 실패 (HTTP {res.status_code})"
            tracks = safe_get_dict(as_dict(res.json()), "tracks").get("items", [])
            if not tracks and offset > 0:
                res = requests.get(search_url, headers=headers, params={"q": query, "type": "track", "market": "KR"}, timeout=8)
                tracks = safe_get_dict(as_dict(res.json()), "tracks").get("items", [])
            if not isinstance(tracks, list) or not tracks:
                return None, "조건에 맞는 스포티파이 곡을 찾지 못했습니다."
            track = as_dict(random.choice(tracks))

        images = safe_get_dict(track, "album").get("images", [])
        if not isinstance(images, list):
            images = []
        artists_raw = track.get("artists", [])
        artists_list = [a for a in artists_raw if isinstance(a, dict)] if isinstance(artists_raw, list) else []
        return {
            "platform": "Spotify",
            "title": track.get("name", "제목 없음"),
            "artist": ", ".join([a.get("name", "") for a in artists_list if a.get("name")]),
            "url": safe_get_dict(track, "external_urls").get("spotify", "https://open.spotify.com"),
            "image": images[0].get("url") if images and isinstance(images[0], dict) else None
        }, None
    except Exception as e:
        return None, f"Spotify 검색 오류: {e}"


class _QuietYdlLogger:
    def debug(self, msg):
        pass

    def warning(self, msg):
        pass

    def error(self, msg):
        pass


class _CapturingYdlLogger(_QuietYdlLogger):
    """yt-dlp의 stderr 직접 출력을 차단하면서 내부 오류 메시지를 안전하게 수집합니다."""

    def __init__(self):
        self.errors: list[str] = []

    def error(self, msg):
        text = str(msg or "").strip()
        if text:
            self.errors.append(text)

    @property
    def last_error(self) -> str:
        return self.errors[-1] if self.errors else ""


_YTDLP_BOT_CHECK_MARKERS = (
    "sign in to confirm",
    "not a bot",
    "cookies-from-browser",
    "use --cookies",
    "confirm you're not a bot",
    "bot detection",
)

_YTDLP_B64_COOKIE_LOCK = threading.Lock()
_YTDLP_B64_COOKIE_CACHE: dict[str, str] = {"hash": "", "path": ""}
_YTDLP_GOOD_PROFILE_LOCK = threading.Lock()
_YTDLP_LAST_GOOD_PROFILE: dict[str, Any] = {"clients": None, "use_cookies": None, "ts": 0.0}
_YTDLP_GOOD_PROFILE_TTL_SEC = 600.0
_YTDLP_CLIENT_COOLDOWN_LOCK = threading.Lock()
_YTDLP_CLIENT_COOLDOWN_UNTIL: dict[str, float] = {}
_YTDLP_JS_RUNTIMES_CACHE: Optional[dict[str, dict[str, str]]] = None
_YTDLP_HAS_EJS_CACHE: Optional[bool] = None


def mark_ytdlp_clients_cooldown(clients: Optional[Sequence[str]], ttl_sec: float = 180.0) -> None:
    """HTTP 401/403/429가 발생한 YouTube player_client를 일정 시간 쿨다운 처리합니다."""
    if not clients:
        return
    exp = time.monotonic() + max(0.0, float(ttl_sec))
    with _YTDLP_CLIENT_COOLDOWN_LOCK:
        for c in clients:
            key = str(c or "").strip().lower()
            if key:
                _YTDLP_CLIENT_COOLDOWN_UNTIL[key] = max(_YTDLP_CLIENT_COOLDOWN_UNTIL.get(key, 0.0), exp)


def get_cooled_down_ytdlp_clients() -> set[str]:
    """현재 쿨다운 중인 YouTube player_client 이름 집합을 반환합니다."""
    now_m = time.monotonic()
    active: set[str] = set()
    with _YTDLP_CLIENT_COOLDOWN_LOCK:
        expired = [k for k, exp in _YTDLP_CLIENT_COOLDOWN_UNTIL.items() if now_m >= exp]
        for k in expired:
            _YTDLP_CLIENT_COOLDOWN_UNTIL.pop(k, None)
        active.update(_YTDLP_CLIENT_COOLDOWN_UNTIL.keys())
    return active


def clear_ytdlp_client_cooldowns() -> None:
    """쿨다운 중인 YouTube player_client 캐시를 즉시 비웁니다."""
    with _YTDLP_CLIENT_COOLDOWN_LOCK:
        _YTDLP_CLIENT_COOLDOWN_UNTIL.clear()


_YTDLP_PREFER_IPV4: bool = False
_YTDLP_SUPPORTED_CLIENTS_CACHE: Optional[frozenset[str]] = None


def set_ytdlp_prefer_ipv4(enabled: bool) -> None:
    """듀얼스택 IPv6/IPv4 불일치 403 발생 후 YouTube 추출 시 IPv4(0.0.0.0) 우선 사용 여부를 설정합니다."""
    global _YTDLP_PREFER_IPV4
    with _YTDLP_CLIENT_COOLDOWN_LOCK:
        _YTDLP_PREFER_IPV4 = bool(enabled)


def get_ytdlp_prefer_ipv4() -> bool:
    with _YTDLP_CLIENT_COOLDOWN_LOCK:
        return bool(_YTDLP_PREFER_IPV4)


def _detect_ytdlp_js_runtimes() -> dict[str, dict[str, str]]:
    """시스템에 설치된 yt-dlp 호환 최우선 단일 JS 런타임(deno > node > bun > quickjs)을 탐색·캐싱합니다."""
    global _YTDLP_JS_RUNTIMES_CACHE
    if _YTDLP_JS_RUNTIMES_CACHE is None:
        detected: dict[str, dict[str, str]] = {}
        for bin_name, rt_key in (
            ("deno", "deno"),
            ("node", "node"),
            ("bun", "bun"),
            ("quickjs", "quickjs"),
            ("qjs", "quickjs"),
        ):
            path = shutil.which(bin_name)
            if path:
                detected[rt_key] = {"path": path}
                break
        _YTDLP_JS_RUNTIMES_CACHE = detected
    return {k: dict(v) for k, v in _YTDLP_JS_RUNTIMES_CACHE.items()}


def _has_ytdlp_ejs_package() -> bool:
    """yt-dlp JS 챌린지 솔버 패키지(yt_dlp_ejs) 설치 여부를 캐싱 반환합니다."""
    global _YTDLP_HAS_EJS_CACHE
    if _YTDLP_HAS_EJS_CACHE is None:
        try:
            _YTDLP_HAS_EJS_CACHE = importlib.util.find_spec("yt_dlp_ejs") is not None
        except Exception:
            _YTDLP_HAS_EJS_CACHE = False
    return bool(_YTDLP_HAS_EJS_CACHE)


def _get_supported_ytdlp_youtube_clients() -> Optional[frozenset[str]]:
    """현재 설치된 실제 yt-dlp가 지원하는 YouTube INNERTUBE_CLIENTS 집합을 반환합니다."""
    global _YTDLP_SUPPORTED_CLIENTS_CACHE
    if not getattr(yt_dlp, "__file__", None):
        return None
    if _YTDLP_SUPPORTED_CLIENTS_CACHE is None:
        try:
            yt_base = importlib.import_module("yt_dlp.extractor.youtube._base")
            clients_map = getattr(yt_base, "INNERTUBE_CLIENTS", None)
            if isinstance(clients_map, dict) and clients_map:
                _YTDLP_SUPPORTED_CLIENTS_CACHE = frozenset(str(k).strip().lower() for k in clients_map.keys() if k)
            else:
                return None
        except Exception:
            return None
    return _YTDLP_SUPPORTED_CLIENTS_CACHE


def demote_ytdlp_good_profile(clients: Optional[Sequence[str]] = None) -> None:
    """HTTP 403 등 스트리밍 실패가 발생한 YouTube player_client 캐시를 즉시 해제합니다."""
    with _YTDLP_GOOD_PROFILE_LOCK:
        if clients is None:
            _YTDLP_LAST_GOOD_PROFILE["clients"] = None
            _YTDLP_LAST_GOOD_PROFILE["use_cookies"] = None
            _YTDLP_LAST_GOOD_PROFILE["ts"] = 0.0
            return
        cur = _YTDLP_LAST_GOOD_PROFILE.get("clients")
        if not cur:
            return
        bad_set = {str(c).strip().lower() for c in clients if str(c).strip()}
        if any(str(c).strip().lower() in bad_set for c in cur):
            _YTDLP_LAST_GOOD_PROFILE["clients"] = None
            _YTDLP_LAST_GOOD_PROFILE["use_cookies"] = None
            _YTDLP_LAST_GOOD_PROFILE["ts"] = 0.0


def is_ytdlp_bot_check_error(err: Any) -> bool:
    """yt-dlp 오류 문자열이 유튜브 봇 확인(로그인/쿠키 요구) 차단인지 판별합니다."""
    if not err:
        return False
    norm = (
        str(err)
        .replace("\u2019", "'")
        .replace("\u2018", "'")
        .replace("\u02bc", "'")
        .lower()
    )
    return any(marker in norm for marker in _YTDLP_BOT_CHECK_MARKERS)


def is_youtube_ytdlp_target(target: str) -> bool:
    """대상 URL 또는 검색 쿼리가 YouTube 추출기를 사용하는지 판별합니다."""
    low = str(target or "").strip().lower()
    if not low:
        return False
    if low.startswith("ytsearch"):
        return True
    return any(host in low for host in ("youtube.com", "youtu.be", "youtube-nocookie.com"))


def format_ytdlp_bot_check_guidance() -> str:
    return (
        "유튜브 봇 확인 차단으로 영상을 불러오지 못했습니다. "
        "서버 루트에 cookies.txt를 배치하거나 .env에 YTDLP_COOKIES_FILE(또는 YTDLP_COOKIES_B64)을 설정해 주세요."
    )


def _is_readable_nonempty_file(path: str) -> bool:
    try:
        return bool(path) and os.path.isfile(path) and os.path.getsize(path) > 0 and os.access(path, os.R_OK)
    except OSError:
        return False


def _materialize_ytdlp_cookies_b64(raw_b64: str) -> Optional[str]:
    cleaned = "".join(str(raw_b64 or "").split())
    if not cleaned:
        return None
    try:
        decoded = base64.b64decode(cleaned, validate=False)
    except Exception:
        return None
    if not decoded or not decoded.strip():
        return None
    digest = hashlib.sha256(decoded).hexdigest()[:16]
    with _YTDLP_B64_COOKIE_LOCK:
        cached_path = _YTDLP_B64_COOKIE_CACHE.get("path", "")
        if _YTDLP_B64_COOKIE_CACHE.get("hash") == digest and _is_readable_nonempty_file(cached_path):
            return cached_path
        target_path = os.path.join(tempfile.gettempdir(), f"norosi_ytdlp_cookies_{digest}.txt")
        try:
            fd = os.open(target_path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            try:
                os.write(fd, decoded)
            finally:
                os.close(fd)
            try:
                os.chmod(target_path, 0o600)
            except OSError:
                pass
            _YTDLP_B64_COOKIE_CACHE["hash"] = digest
            _YTDLP_B64_COOKIE_CACHE["path"] = target_path
            return target_path
        except OSError:
            return None


def resolve_ytdlp_cookie_options() -> dict[str, Any]:
    """환경변수 및 로컬 cookies.txt를 자동 탐색하여 yt-dlp 인증/프록시 옵션을 구성합니다."""
    opts: dict[str, Any] = {}
    base_dir = os.path.dirname(os.path.abspath(__file__))

    # 1) YTDLP_COOKIES_FILE 우선
    env_cookie_file = (os.getenv("YTDLP_COOKIES_FILE") or "").strip().strip('"').strip("'")
    if env_cookie_file:
        cand_paths = [env_cookie_file]
        if not os.path.isabs(env_cookie_file):
            cand_paths.append(os.path.join(base_dir, env_cookie_file))
        for cp in cand_paths:
            if _is_readable_nonempty_file(cp):
                opts["cookiefile"] = os.path.abspath(cp)
                break

    # 2) YTDLP_COOKIES_B64 (GCP/headless 환경용 Base64 쿠키)
    if "cookiefile" not in opts:
        env_b64 = (os.getenv("YTDLP_COOKIES_B64") or "").strip()
        if env_b64:
            mat_path = _materialize_ytdlp_cookies_b64(env_b64)
            if mat_path:
                opts["cookiefile"] = mat_path

    # 3) 프로젝트 루트 / 작업 디렉토리 내 기본 쿠키 파일 자동 감지
    if "cookiefile" not in opts:
        auto_names = ("cookies.txt", "youtube_cookies.txt", "yt_cookies.txt", os.path.join("data", "cookies.txt"))
        search_roots = [base_dir]
        cwd = os.getcwd()
        if os.path.abspath(cwd) != os.path.abspath(base_dir):
            search_roots.append(cwd)
        for root in search_roots:
            found = None
            for fname in auto_names:
                cp = os.path.join(root, fname)
                if _is_readable_nonempty_file(cp):
                    found = os.path.abspath(cp)
                    break
            if found:
                opts["cookiefile"] = found
                break

    # 4) YTDLP_COOKIES_FROM_BROWSER (예: chrome 또는 chrome:Default)
    if "cookiefile" not in opts:
        browser_spec = (os.getenv("YTDLP_COOKIES_FROM_BROWSER") or "").strip()
        if browser_spec:
            parts = tuple(p.strip() for p in browser_spec.split(":") if p.strip())
            if parts:
                opts["cookiesfrombrowser"] = parts

    # 5) 선택적 프록시 (YTDLP_PROXY)
    proxy_url = (os.getenv("YTDLP_PROXY") or "").strip()
    if proxy_url and proxy_url.lower().startswith(("http://", "https://", "socks4://", "socks5://", "socks5h://")):
        opts["proxy"] = proxy_url

    return opts


def get_ytdlp_youtube_client_profiles(has_cookies: bool) -> list[tuple[list[str], bool]]:
    """데이터센터/GCP IP의 유튜브 봇 확인을 우회하기 위한 player_client 폴백 체인을 반환합니다."""
    raw_override = (os.getenv("YTDLP_YOUTUBE_CLIENTS") or "").strip()
    if raw_override:
        profiles: list[tuple[list[str], bool]] = []
        if ";" in raw_override:
            for grp in raw_override.split(";"):
                clients = [c.strip() for c in grp.split(",") if c.strip()]
                if clients:
                    profiles.append((clients, has_cookies))
        else:
            for c in raw_override.split(","):
                cs = c.strip()
                if cs:
                    profiles.append(([cs], has_cookies))
        if profiles:
            return profiles

    if has_cookies:
        raw_profiles: list[tuple[list[str], bool]] = [
            (["web", "mweb", "tv"], True),
            (["tv_samsung", "tv_downgraded"], True),
            (["visionos", "ios_producer"], False),
            (["android_vr"], False),
        ]
    else:
        raw_profiles = [
            (["visionos", "ios_producer"], False),
            (["tv_samsung", "tv_downgraded"], False),
            (["android_vr"], False),
            (["web_safari", "web", "mweb"], False),
        ]

    supported = _get_supported_ytdlp_youtube_clients()
    if not supported:
        return raw_profiles

    filtered: list[tuple[list[str], bool]] = []
    for clients, use_cookies in raw_profiles:
        kept = [c for c in clients if c.lower() in supported]
        if kept:
            filtered.append((kept, use_cookies))

    if len(filtered) < 2:
        for legacy_clients, legacy_ck in ((["ios", "tv"], False), (["android"], False)):
            kept = [c for c in legacy_clients if c.lower() in supported]
            if kept and (kept, legacy_ck) not in filtered:
                filtered.append((kept, legacy_ck))

    return filtered or raw_profiles


def build_ytdlp_options(
    base_opts: dict[str, Any],
    *,
    target: str = "",
    youtube_clients: Optional[Sequence[str]] = None,
    include_cookies: bool = True,
    logger: Any = None,
) -> dict[str, Any]:
    """공통 안전 옵션, 쿠키/프록시, YouTube player_client/po_token extractor_args를 병합합니다."""
    opts: dict[str, Any] = dict(base_opts or {})
    opts.setdefault("quiet", True)
    opts.setdefault("no_warnings", True)
    opts.setdefault("no_color", True)
    opts["logger"] = logger if logger is not None else opts.get("logger") or _QuietYdlLogger()

    cookie_opts = resolve_ytdlp_cookie_options()
    if include_cookies:
        if "cookiefile" in cookie_opts and "cookiefile" not in opts:
            opts["cookiefile"] = cookie_opts["cookiefile"]
        elif "cookiesfrombrowser" in cookie_opts and "cookiesfrombrowser" not in opts:
            opts["cookiesfrombrowser"] = cookie_opts["cookiesfrombrowser"]
    if "proxy" in cookie_opts and "proxy" not in opts:
        opts["proxy"] = cookie_opts["proxy"]

    if youtube_clients or is_youtube_ytdlp_target(target):
        if "js_runtimes" not in opts:
            detected_js = _detect_ytdlp_js_runtimes()
            if detected_js:
                opts["js_runtimes"] = detected_js
        if (
            "remote_components" not in opts
            and not _has_ytdlp_ejs_package()
            and (os.getenv("YTDLP_DISABLE_REMOTE_COMPONENTS") or "").strip() != "1"
        ):
            opts["remote_components"] = ["ejs:github"]
        ext_args = copy.deepcopy(opts.get("extractor_args") or {})
        yt_args = dict(ext_args.get("youtube") or {})
        if youtube_clients:
            yt_args["player_client"] = [str(c) for c in youtube_clients if str(c).strip()]
        po_token = (os.getenv("YTDLP_PO_TOKEN") or "").strip()
        if po_token and "po_token" not in yt_args:
            yt_args["po_token"] = [p.strip() for p in po_token.split(",") if p.strip()]
        if yt_args:
            ext_args["youtube"] = yt_args
            opts["extractor_args"] = ext_args

    return opts


def _extract_info_has_usable_data(info: Any) -> bool:
    if not isinstance(info, dict):
        return False
    if "entries" in info:
        raw_entries = info.get("entries")
        if raw_entries is None:
            return False
        return any(isinstance(e, dict) for e in raw_entries)
    return bool(info)


def extract_ytdlp_info_with_fallback(
    target: str,
    base_opts: dict[str, Any],
    *,
    youtube_fallback: bool = True,
    exclude_clients: Optional[Sequence[str]] = None,
    profile_out: Optional[dict[str, Any]] = None,
) -> tuple[Any, Optional[str], bool]:
    """
    yt-dlp extract_info를 실행하며 YouTube 봇 확인 차단 시 다중 player_client / 쿠키 폴백을 자동 시도합니다.
    반환: (info_or_none, last_error_str_or_none, hit_bot_check)
    """
    if not yt_dlp:
        return None, "yt-dlp 모듈이 설치되어 있지 않습니다.", False

    if not (youtube_fallback and is_youtube_ytdlp_target(target)):
        cap_logger = _CapturingYdlLogger()
        opts = build_ytdlp_options(base_opts, target=target, include_cookies=True, logger=cap_logger)
        try:
            with yt_dlp.YoutubeDL(opts) as ydl:
                info = ydl.extract_info(target, download=False)
            if _extract_info_has_usable_data(info):
                if profile_out is not None:
                    profile_out["clients"] = []
                    profile_out["use_cookies"] = True
                    profile_out["proxy"] = str(opts.get("proxy") or "")
                return info, None, False
            err_txt = cap_logger.last_error or None
            return info if isinstance(info, dict) else None, err_txt, is_ytdlp_bot_check_error(err_txt)
        except Exception as e:
            err_txt = cap_logger.last_error or str(e)
            return None, err_txt, is_ytdlp_bot_check_error(err_txt) or is_ytdlp_bot_check_error(e)

    cookie_opts = resolve_ytdlp_cookie_options()
    has_cookies = bool(cookie_opts.get("cookiefile") or cookie_opts.get("cookiesfrombrowser"))
    profiles = get_ytdlp_youtube_client_profiles(has_cookies)

    excluded = {str(c).strip().lower() for c in (exclude_clients or []) if str(c).strip()}
    if excluded:
        filtered_profiles: list[tuple[list[str], bool]] = []
        for clients, use_cookies in profiles:
            rem_clients = [c for c in clients if str(c).strip().lower() not in excluded]
            if rem_clients:
                filtered_profiles.append((rem_clients, use_cookies))
        profiles = filtered_profiles
        if not profiles:
            if profile_out is not None:
                profile_out["failed_clients"] = []
                profile_out["bot_blocked_clients"] = []
            return None, None, False

    # 최근 10분 내 성공한 클라이언트 프로필이 현재 프로필 목록에 있으면 최우선 시도
    with _YTDLP_GOOD_PROFILE_LOCK:
        good_ts = float(_YTDLP_LAST_GOOD_PROFILE.get("ts") or 0.0)
        good_clients = _YTDLP_LAST_GOOD_PROFILE.get("clients")
        good_cookies = _YTDLP_LAST_GOOD_PROFILE.get("use_cookies")
    if (
        good_clients
        and (time.monotonic() - good_ts) < _YTDLP_GOOD_PROFILE_TTL_SEC
        and not any(str(c).strip().lower() in excluded for c in good_clients)
    ):
        good_pair = (list(good_clients), bool(good_cookies))
        if good_pair in profiles and profiles[0] != good_pair:
            profiles = [good_pair] + [p for p in profiles if p != good_pair]

    last_err: Optional[str] = None
    hit_bot_check = False
    fallback_empty_info: Any = None
    failed_clients: list[str] = []
    bot_blocked_clients: list[str] = []

    def _record_unique(dst: list[str], items: Sequence[str]) -> None:
        for item in items:
            s = str(item or "").strip()
            if s and s not in dst:
                dst.append(s)

    for clients, use_cookies in profiles:
        cap_logger = _CapturingYdlLogger()
        opts = build_ytdlp_options(
            base_opts,
            target=target,
            youtube_clients=clients,
            include_cookies=use_cookies,
            logger=cap_logger,
        )
        try:
            with yt_dlp.YoutubeDL(opts) as ydl:
                info = ydl.extract_info(target, download=False)
            if _extract_info_has_usable_data(info):
                with _YTDLP_GOOD_PROFILE_LOCK:
                    _YTDLP_LAST_GOOD_PROFILE["clients"] = list(clients)
                    _YTDLP_LAST_GOOD_PROFILE["use_cookies"] = bool(use_cookies)
                    _YTDLP_LAST_GOOD_PROFILE["ts"] = time.monotonic()
                if profile_out is not None:
                    profile_out["clients"] = list(clients)
                    profile_out["use_cookies"] = bool(use_cookies)
                    profile_out["proxy"] = str(opts.get("proxy") or "")
                    profile_out["failed_clients"] = list(failed_clients)
                    profile_out["bot_blocked_clients"] = list(bot_blocked_clients)
                return info, None, False
            if isinstance(info, dict) and fallback_empty_info is None:
                fallback_empty_info = info
            _record_unique(failed_clients, clients)
            all_log_errs = getattr(cap_logger, "errors", None) or ()
            if cap_logger.last_error:
                last_err = cap_logger.last_error
            if is_ytdlp_bot_check_error(cap_logger.last_error) or any(is_ytdlp_bot_check_error(m) for m in all_log_errs):
                hit_bot_check = True
                _record_unique(bot_blocked_clients, clients)
                continue
        except Exception as e:
            err_txt = cap_logger.last_error or str(e)
            last_err = err_txt
            _record_unique(failed_clients, clients)
            all_log_errs = getattr(cap_logger, "errors", None) or ()
            if (
                is_ytdlp_bot_check_error(err_txt)
                or is_ytdlp_bot_check_error(e)
                or any(is_ytdlp_bot_check_error(m) for m in all_log_errs)
            ):
                hit_bot_check = True
                _record_unique(bot_blocked_clients, clients)
                continue
            # 403/429/player 추출 실패 등도 다음 클라이언트로 재시도
            continue

    if profile_out is not None:
        profile_out["failed_clients"] = list(failed_clients)
        profile_out["bot_blocked_clients"] = list(bot_blocked_clients)
    return fallback_empty_info, last_err, hit_bot_check


def fetch_soundcloud_track_sync(genre=None, artist=None, playlist_url=None):
    if not yt_dlp:
        return None, "yt-dlp 모듈이 설치되어 있지 않습니다."
    if playlist_url and not is_allowed_music_url(playlist_url):
        return None, "허용되지 않은 사운드클라우드 링크입니다."
    ydl_flat_opts = build_ytdlp_options(
        {"extract_flat": True, "socket_timeout": 12},
        target=playlist_url or "scsearch25:",
    )
    try:
        with yt_dlp.YoutubeDL(ydl_flat_opts) as ydl:
            if playlist_url:
                info = ydl.extract_info(playlist_url, download=False)
                entries = info.get("entries", []) if isinstance(info, dict) else []
                if not entries:
                    return None, "사운드클라우드 플레이리스트에서 곡을 찾을 수 없습니다."
                chosen = random.choice(entries)
            else:
                search_terms = [t.strip() for t in [artist, genre] if t and t.strip()]
                query = " ".join(search_terms) if search_terms else get_mood_keyword()
                info = ydl.extract_info(f"scsearch25:{query}", download=False)
                entries = info.get("entries", []) if isinstance(info, dict) else []
                if not entries:
                    return None, "조건에 맞는 사운드클라우드 곡을 찾지 못했습니다."
                chosen = random.choice(entries)

        track_url = chosen.get("url") or chosen.get("webpage_url")
        detail_opts = build_ytdlp_options({"socket_timeout": 12}, target=str(track_url or ""))
        with yt_dlp.YoutubeDL(detail_opts) as ydl_detail:
            detail = ydl_detail.extract_info(track_url, download=False)

        return {
            "platform": "SoundCloud",
            "title": detail.get("title", chosen.get("title", "제목 없음")),
            "artist": detail.get("uploader", "알 수 없는 아티스트"),
            "url": detail.get("webpage_url", track_url),
            "image": detail.get("thumbnail")
        }, None
    except Exception as e:
        return None, f"SoundCloud 검색 오류: {e}"


def fetch_youtube_track_sync(genre, artist, playlist_url=None):
    """유튜브에서 장르/아티스트 맞춤 또는 플레이리스트 곡을 1곡 추출하여 반환합니다."""
    if not yt_dlp:
        return None, "yt-dlp 모듈이 설치되어 있지 않습니다."
    if playlist_url and not is_allowed_music_url(playlist_url):
        return None, "허용되지 않은 유튜브 링크입니다."
    try:
        ydl_flat_opts = {
            "extract_flat": True,
            "socket_timeout": 12,
            "default_search": "ytsearch",
        }
        if playlist_url:
            target = playlist_url
            empty_msg = "유튜브 플레이리스트에서 곡을 찾을 수 없습니다."
        else:
            search_terms = [t.strip() for t in [artist, genre] if t and t.strip()]
            query = " ".join(search_terms) if search_terms else get_mood_keyword()
            target = f"ytsearch25:{query} official audio"
            empty_msg = "조건에 맞는 유튜브 곡을 찾지 못했습니다."

        info, err_txt, hit_bot = extract_ytdlp_info_with_fallback(target, ydl_flat_opts)
        entries = info.get("entries", []) if isinstance(info, dict) else []
        if not entries:
            if hit_bot:
                return None, format_ytdlp_bot_check_guidance()
            return None, empty_msg if not err_txt else f"YouTube 검색 오류: {err_txt}"
        chosen = random.choice(entries)

        track_url = chosen.get("url") or chosen.get("webpage_url") or f"https://www.youtube.com/watch?v={chosen.get('id')}"
        return {
            "platform": "YouTube",
            "title": chosen.get("title", "제목 없음"),
            "artist": chosen.get("uploader", chosen.get("channel", "알 수 없는 아티스트")),
            "url": chosen.get("webpage_url", track_url),
            "image": chosen.get("thumbnail")
        }, None
    except Exception as e:
        if is_ytdlp_bot_check_error(e):
            return None, format_ytdlp_bot_check_guidance()
        return None, f"YouTube 검색 오류: {e}"


async def get_recommended_music(prefs):
    playlist_url = prefs.get("playlist_url")
    genre = prefs.get("genre")
    artist = prefs.get("artist")
    platform = prefs.get("platform", "all")

    if playlist_url:
        if "spotify.com" in playlist_url:
            return await asyncio.to_thread(fetch_spotify_track, genre, artist, playlist_url)
        elif "soundcloud.com" in playlist_url:
            return await asyncio.to_thread(fetch_soundcloud_track_sync, genre, artist, playlist_url)
        elif "youtube.com" in playlist_url or "youtu.be" in playlist_url:
            meta, tracks, err = await extract_playlist_from_url(playlist_url, max_tracks=50)
            if err or not tracks:
                return None, f"유튜브 플레이리스트 추출 실패: {err or '곡 없음'}"
            chosen = random.choice(tracks)
            return {
                "platform": "YouTube",
                "title": chosen.get("title", "제목 없음"),
                "artist": chosen.get("artist", "알 수 없는 아티스트"),
                "url": chosen.get("url", playlist_url),
                "image": chosen.get("image")
            }, None
        else:
            return None, "지원하지 않는 플레이리스트 링크입니다."

    chosen_platform = random.choice(["spotify", "soundcloud", "youtube"]) if platform == "all" else platform
    if chosen_platform == "spotify":
        track_info, err = await asyncio.to_thread(fetch_spotify_track, genre, artist, None)
        if err and platform == "all":
            track_info, err = await asyncio.to_thread(fetch_youtube_track_sync, genre, artist, None)
            if err:
                return await asyncio.to_thread(fetch_soundcloud_track_sync, genre, artist, None)
        return track_info, err
    elif chosen_platform == "youtube":
        track_info, err = await asyncio.to_thread(fetch_youtube_track_sync, genre, artist, None)
        if err and platform == "all":
            return await asyncio.to_thread(fetch_soundcloud_track_sync, genre, artist, None)
        return track_info, err
    else:
        return await asyncio.to_thread(fetch_soundcloud_track_sync, genre, artist, None)


def clean_youtube_url(url: str) -> str:
    """
    유튜브 URL에서 불필요한 플레이리스트(&list=...), 라디오(&start_radio=...), 인덱스(&index=...),
    재생시간(&t=...) 파라미터를 완전히 제거하고 단일 영상의 순수 고유 링크(https://www.youtube.com/watch?v={id})로 정규화합니다.
    단일 영상 ID가 없는 순수 플레이리스트 링크는 https://www.youtube.com/playlist?list={id}로 정규화합니다.
    """
    if not isinstance(url, str):
        return ""
    raw = url.strip()
    m_url = re.search(r"https?://[^\s<>\"']+", raw)
    if m_url:
        raw = m_url.group(0)
    low = raw.lower()
    if not ("youtube.com" in low or "youtu.be" in low):
        return raw

    # 1) youtu.be/<id>
    m_short = re.search(r"youtu\.be/([a-zA-Z0-9_-]{11})", raw)
    if m_short:
        return f"https://www.youtube.com/watch?v={m_short.group(1)}"

    # 2) youtube.com/shorts/<id>
    m_shorts = re.search(r"/shorts/([a-zA-Z0-9_-]{11})", raw)
    if m_shorts:
        return f"https://www.youtube.com/watch?v={m_shorts.group(1)}"

    parsed = urllib.parse.urlparse(raw)
    qs = urllib.parse.parse_qs(parsed.query)

    # 3) watch?v=<id>
    v_ids = qs.get("v")
    if v_ids and len(v_ids[0]) == 11:
        return f"https://www.youtube.com/watch?v={v_ids[0]}"

    # 4) playlist only (영상 ID 없이 list 파라미터만 있는 경우)
    list_ids = qs.get("list")
    if list_ids:
        return f"https://www.youtube.com/playlist?list={list_ids[0]}"

    return raw


def resolve_playlist_track_sync(raw_query_or_url: str, artist_hint: str = "", preferred_platform: str = "YouTube", memo: str = "") -> dict:
    """
    유저가 입력한 곡 제목/아티스트 검색어 또는 URL(유튜브·스포티파이·사운드클라우드)을 분석하여
    선택한 플랫폼(YouTube / Spotify / SoundCloud)의 실제 곡 정보와 3사 바로가기 링크를 생성합니다.
    """
    raw = (raw_query_or_url or "").strip()
    artist_in = (artist_hint or "").strip()
    plat = preferred_platform if preferred_platform in PLAYLIST_PLATFORMS else "YouTube"

    is_url = (raw.startswith("http://") or raw.startswith("https://")) and is_allowed_music_url(raw)
    if is_url:
        low_url = raw.lower()
        if "spotify.com" in low_url:
            plat = "Spotify"
        elif "soundcloud.com" in low_url:
            plat = "SoundCloud"
        elif "youtube.com" in low_url or "youtu.be" in low_url:
            plat = "YouTube"
            raw = clean_youtube_url(raw)

    title = raw
    artist = artist_in or "아티스트 미지정"
    direct_url = raw if is_url else ""
    image_url = None
    track_duration = 0

    # "아티스트 - 곡제목" 형태 자동 분리 (URL이 아닐 때)
    if not is_url and not artist_in and " - " in raw:
        parts = raw.split(" - ", 1)
        if parts[0].strip() and parts[1].strip():
            artist = parts[0].strip()
            title = parts[1].strip()

    search_query = f"{artist} {title}".strip() if (not is_url and artist != "아티스트 미지정") else title

    # 1) Spotify 검색 또는 트랙 URL 조회 시도
    if plat == "Spotify":
        try:
            token, err = get_spotify_access_token()
            if token and not err:
                headers = {"Authorization": f"Bearer {token}"}
                if is_url and "track/" in raw:
                    m = re.search(r"track/([a-zA-Z0-9]+)", raw)
                    if m:
                        tid = m.group(1)
                        res = requests.get(f"https://api.spotify.com/v1/tracks/{tid}", headers=headers, params={"market": "KR"}, timeout=5)
                        if res.status_code == 200:
                            t_data = as_dict(res.json())
                            title = t_data.get("name") or title
                            artists_raw = t_data.get("artists", [])
                            if isinstance(artists_raw, list):
                                artist = ", ".join([a.get("name", "") for a in artists_raw if isinstance(a, dict) and a.get("name")]) or artist
                            direct_url = safe_get_dict(t_data, "external_urls").get("spotify") or raw
                            dur_ms = int(t_data.get("duration_ms") or 0)
                            if dur_ms > 0:
                                track_duration = dur_ms // 1000
                            imgs = safe_get_dict(t_data, "album").get("images", [])
                            if isinstance(imgs, list) and imgs and isinstance(imgs[0], dict):
                                image_url = imgs[0].get("url")
                elif not is_url:
                    res = requests.get(
                        "https://api.spotify.com/v1/search",
                        headers=headers,
                        params={"q": search_query, "type": "track", "market": "KR", "limit": 1},
                        timeout=5
                    )
                    if res.status_code == 200:
                        items = safe_get_dict(as_dict(res.json()), "tracks").get("items", [])
                        if isinstance(items, list) and items and isinstance(items[0], dict):
                            t_data = items[0]
                            title = t_data.get("name") or title
                            artists_raw = t_data.get("artists", [])
                            if isinstance(artists_raw, list):
                                artist = ", ".join([a.get("name", "") for a in artists_raw if isinstance(a, dict) and a.get("name")]) or artist
                            direct_url = safe_get_dict(t_data, "external_urls").get("spotify") or direct_url
                            dur_ms = int(t_data.get("duration_ms") or 0)
                            if dur_ms > 0:
                                track_duration = dur_ms // 1000
                            imgs = safe_get_dict(t_data, "album").get("images", [])
                            if isinstance(imgs, list) and imgs and isinstance(imgs[0], dict):
                                image_url = imgs[0].get("url")
        except Exception:
            pass

    # 2) YouTube / SoundCloud 검색 또는 URL 메타데이터 추출 시도 (yt_dlp)
    elif plat in ("YouTube", "SoundCloud"):
        try:
            ydl_opts = {
                "extract_flat": True,
                "noplaylist": True,
                "socket_timeout": 5,
            }
            target_q = raw if is_url else (f"ytsearch1:{search_query}" if plat == "YouTube" else f"scsearch1:{search_query}")
            info, _err_meta, _hit_bot = extract_ytdlp_info_with_fallback(target_q, ydl_opts)
            entry = None
            if isinstance(info, dict):
                if info.get("entries"):
                    entry = info["entries"][0]
                elif info.get("title"):
                    entry = info
                if entry:
                    ext_title = entry.get("title")
                    ext_artist = entry.get("uploader") or entry.get("channel") or entry.get("artist")
                    ext_url = entry.get("webpage_url") or entry.get("url")
                    if is_url:
                        if ext_title:
                            title = ext_title
                        if ext_artist and (artist == "아티스트 미지정" or not artist_in):
                            artist = ext_artist
                    else:
                        # 사용자가 직접 입력한 곡 제목과 아티스트명을 최우선 보존
                        if ext_artist and artist in ("아티스트 미지정", "-", ""):
                            artist = ext_artist
                    track_duration = _extract_entry_duration_seconds(entry)
                    if entry.get("id") and plat == "YouTube":
                        direct_url = f"https://www.youtube.com/watch?v={entry['id']}"
                    elif ext_url and str(ext_url).startswith("http"):
                        direct_url = clean_youtube_url(ext_url) if plat == "YouTube" else ext_url
                    thumbs = entry.get("thumbnails")
                    if isinstance(thumbs, list) and thumbs:
                        image_url = thumbs[-1].get("url")
                    elif entry.get("thumbnail"):
                        image_url = entry.get("thumbnail")
        except Exception:
            pass

    if is_url and title == raw:
        title = f"{plat} 직접 등록 트랙"

    urls = build_platform_search_urls(title, artist)
    yt_url = direct_url if (plat == "YouTube" and direct_url.startswith("http")) else urls["yt_url"]
    sp_url = direct_url if (plat == "Spotify" and direct_url.startswith("http")) else urls["sp_url"]
    sc_url = direct_url if (plat == "SoundCloud" and direct_url.startswith("http")) else urls["sc_url"]
    main_url = direct_url if direct_url.startswith("http") else (yt_url if plat == "YouTube" else (sp_url if plat == "Spotify" else sc_url))

    track_payload = {
        "id": f"trk_{int(time.time())}_{random.randint(100, 999)}",
        "title": title,
        "artist": artist,
        "platform": plat,
        "url": main_url,
        "yt_url": yt_url,
        "sp_url": sp_url,
        "sc_url": sc_url,
        "image": image_url,
        "memo": memo,
        "added_at": get_now_datetime_str(),
    }
    if track_duration > 0:
        track_payload["duration"] = track_duration
    return normalize_playlist_track(track_payload)


async def resolve_playlist_track(raw_query_or_url: str, artist_hint: str = "", preferred_platform: str = "YouTube", memo: str = "") -> dict:
    return await asyncio.to_thread(resolve_playlist_track_sync, raw_query_or_url, artist_hint, preferred_platform, memo)


def is_playlist_url(url: str, allow_watch_with_list: bool = True) -> tuple[bool, str]:
    """
    주어진 문자열이 유튜브, 스포티파이, 사운드클라우드의 플레이리스트/앨범 URL인지 판별합니다.
    - allow_watch_with_list: True이면 watch?v=...&list=PL... 형태도 플레이리스트로 판별 (가져오기 기능용)
      False이면 watch?v=... 형태는 단일 곡으로 취급하고 순수 playlist 링크만 플레이리스트로 판별 (곡 추가 모달용)
    반환: (is_playlist: bool, platform: str)
    """
    if not isinstance(url, str):
        return False, ""
    raw = url.strip()
    m_url = re.search(r"https?://[^\s<>\"']+", raw)
    if m_url:
        raw = m_url.group(0)
    if not (raw.startswith("http://") or raw.startswith("https://")):
        return False, ""
    if not is_allowed_music_url(raw):
        return False, ""

    low = raw.lower()

    # 1) Spotify
    if "open.spotify.com" in low or "spotify.com" in low:
        if "/playlist/" in low or "/album/" in low:
            return True, "Spotify"

    # 2) YouTube / YouTube Music
    if "youtube.com" in low or "youtu.be" in low:
        parsed = urllib.parse.urlparse(raw)
        qs = urllib.parse.parse_qs(parsed.query)
        v_ids = qs.get("v")
        m_short = re.search(r"youtu\.be/([a-zA-Z0-9_-]{11})", raw)
        m_shorts = re.search(r"/shorts/([a-zA-Z0-9_-]{11})", raw)
        has_video_id = bool(v_ids or m_short or m_shorts)

        list_ids = qs.get("list", [])
        list_id = list_ids[0] if list_ids else ""

        # 라디오 / 믹스(RD...) 또는 내역/좋아요 목록(LL, UL)은 플레이리스트로 취급하지 않음 (개인화 임시 목록)
        if list_id and (list_id.startswith("RD") or list_id.startswith("UL") or list_id.startswith("LL")):
            return False, ""

        if "/playlist" in low or (list_id and not has_video_id):
            return True, "YouTube"

        if has_video_id and list_id:
            return (True, "YouTube") if allow_watch_with_list else (False, "")

    # 3) SoundCloud
    if "soundcloud.com" in low:
        if "/sets/" in low:
            return True, "SoundCloud"

    return False, ""


def extract_playlist_from_url_sync(url: str, max_tracks: int = 100) -> tuple[dict | None, list[dict], str | None]:
    """
    유튜브, 스포티파이, 사운드클라우드 플레이리스트 URL로부터
    플레이리스트 메타데이터(이름, 설명, 썸네일, 플랫폼)와 수록곡 목록(최대 max_tracks)을 일괄 추출합니다.
    반환값: (playlist_meta, tracks_list, error_msg)
    """
    is_pl, plat = is_playlist_url(url)
    if not is_pl:
        return None, [], "지원하는 플레이리스트 링크(YouTube, Spotify, SoundCloud)가 아닙니다."

    raw_url = url.strip()
    m_url = re.search(r"https?://[^\s<>\"']+", raw_url)
    if m_url:
        raw_url = m_url.group(0)
    now_str = get_now_datetime_str()
    tracks: list[dict] = []

    # ==========================================
    # 1. Spotify 플레이리스트 / 앨범 추출
    # ==========================================
    if plat == "Spotify":
        try:
            m_pl = re.search(r"playlist/([a-zA-Z0-9]+)", raw_url)
            m_alb = re.search(r"album/([a-zA-Z0-9]+)", raw_url)

            if m_pl:
                pid = m_pl.group(1)
                embed_url = f"https://open.spotify.com/embed/playlist/{pid}"
                headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}
                res = requests.get(embed_url, headers=headers, timeout=8)
                if res.status_code == 200:
                    match = re.search(r'<script id="__NEXT_DATA__" type="application/json">(.*?)</script>', res.text)
                    if match:
                        next_data = as_dict(json.loads(match.group(1)))
                        entity = safe_get_dict(next_data, "props", "pageProps", "state", "data", "entity")
                        pl_title = str(entity.get("title") or entity.get("name") or "Spotify 플레이리스트").strip()[:50]
                        pl_desc = str(entity.get("subtitle") or entity.get("description") or "Spotify에서 가져온 감성 플레이리스트 ✨").strip()[:120]
                        visual = safe_get_dict(entity, "visualIdentity").get("image", [])
                        cover_img = visual[0].get("url") if (visual and isinstance(visual, list) and isinstance(visual[0], dict)) else None
                        track_list = entity.get("trackList", [])
                        if not isinstance(track_list, list):
                            track_list = []

                        for idx, item in enumerate(track_list[:max_tracks], start=1):
                            t_title = str(item.get("title") or "제목 없음").strip()[:100]
                            t_artist = str(item.get("subtitle") or "알 수 없는 아티스트").strip()[:80]
                            uri = item.get("uri", "")
                            tid = uri.split(":")[-1] if ":" in uri else ""
                            t_url = f"https://open.spotify.com/track/{tid}" if tid else f"https://open.spotify.com/playlist/{pid}"
                            urls = build_platform_search_urls(t_title, t_artist)
                            trk = normalize_playlist_track({
                                "id": f"trk_{int(time.time())}_{idx}_{random.randint(100, 999)}",
                                "title": t_title,
                                "artist": t_artist,
                                "platform": "Spotify",
                                "url": t_url,
                                "yt_url": urls["yt_url"],
                                "sp_url": t_url,
                                "sc_url": urls["sc_url"],
                                "image": cover_img,
                                "memo": f"Spotify '{pl_title}' 플리에서 가져옴",
                                "added_at": now_str,
                            })
                            tracks.append(trk)

                        meta = {
                            "title": pl_title,
                            "desc": pl_desc,
                            "emoji": "🟢",
                            "platform": "Spotify",
                            "image": cover_img,
                            "source_url": raw_url,
                            "total_count": len(track_list)
                        }
                        return meta, tracks, None

            elif m_alb:
                aid = m_alb.group(1)
                embed_url = f"https://open.spotify.com/embed/album/{aid}"
                headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}
                res = requests.get(embed_url, headers=headers, timeout=8)
                if res.status_code == 200:
                    match = re.search(r'<script id="__NEXT_DATA__" type="application/json">(.*?)</script>', res.text)
                    if match:
                        next_data = as_dict(json.loads(match.group(1)))
                        entity = safe_get_dict(next_data, "props", "pageProps", "state", "data", "entity")
                        pl_title = str(entity.get("title") or entity.get("name") or "Spotify 앨범").strip()[:50]
                        alb_artist = str(entity.get("subtitle") or "알 수 없는 아티스트").strip()[:80]
                        pl_desc = f"{alb_artist}의 앨범 수록곡 리스트 ✨"[:120]
                        visual = safe_get_dict(entity, "visualIdentity").get("image", [])
                        cover_img = visual[0].get("url") if (visual and isinstance(visual, list) and isinstance(visual[0], dict)) else None
                        track_list = entity.get("trackList", [])
                        if not isinstance(track_list, list):
                            track_list = []

                        for idx, item in enumerate(track_list[:max_tracks], start=1):
                            t_title = str(item.get("title") or "제목 없음").strip()[:100]
                            t_artist = str(item.get("subtitle") or alb_artist).strip()[:80]
                            uri = item.get("uri", "")
                            tid = uri.split(":")[-1] if ":" in uri else ""
                            t_url = f"https://open.spotify.com/track/{tid}" if tid else f"https://open.spotify.com/album/{aid}"
                            urls = build_platform_search_urls(t_title, t_artist)
                            trk = normalize_playlist_track({
                                "id": f"trk_{int(time.time())}_{idx}_{random.randint(100, 999)}",
                                "title": t_title,
                                "artist": t_artist,
                                "platform": "Spotify",
                                "url": t_url,
                                "yt_url": urls["yt_url"],
                                "sp_url": t_url,
                                "sc_url": urls["sc_url"],
                                "image": cover_img,
                                "memo": f"Spotify '{pl_title}' 앨범에서 가져옴",
                                "added_at": now_str,
                            })
                            tracks.append(trk)

                        meta = {
                            "title": pl_title,
                            "desc": pl_desc,
                            "emoji": "🟢",
                            "platform": "Spotify",
                            "image": cover_img,
                            "source_url": raw_url,
                            "total_count": len(track_list)
                        }
                        return meta, tracks, None
        except Exception as e:
            return None, [], f"Spotify 플레이리스트를 불러오는 중 오류가 발생했습니다: {e}"

    # ==========================================
    # 2. YouTube & SoundCloud 플레이리스트 추출 (yt-dlp)
    # ==========================================
    fetch_target_url = raw_url
    if plat == "YouTube":
        # list 파라미터가 있을 경우 표준 playlist 링크로 정규화
        parsed = urllib.parse.urlparse(raw_url)
        qs = urllib.parse.parse_qs(parsed.query)
        list_id = qs.get("list", [None])[0]
        if list_id:
            if list_id.startswith("RD") or list_id.startswith("UL") or list_id.startswith("LL"):
                # 유튜브 믹스/라디오/좋아요한 영상은 외부 yt-dlp 추출이 불가능한 임시 목록
                v_ids = qs.get("v")
                if v_ids:
                    fetch_target_url = f"https://www.youtube.com/watch?v={v_ids[0]}"
                else:
                    return None, [], "유튜브 믹스/라디오(&list=RD...)는 개인화 임시 목록이어서 플레이리스트 일괄 추출을 지원하지 않습니다. 정규 플레이리스트(&list=PL...) 링크를 사용해 주세요."
            else:
                fetch_target_url = f"https://www.youtube.com/playlist?list={list_id}"

    ydl_opts = {
        "extract_flat": True,
        "socket_timeout": 8,
        "ignoreerrors": True,
    }

    try:
        info, _err_pl, hit_bot = extract_ytdlp_info_with_fallback(fetch_target_url, ydl_opts)
        if (not info or not isinstance(info, dict)) and raw_url != fetch_target_url:
            # 정규화된 URL 실패 시 원본 URL로 재시도
            info, _err_pl2, hit_bot2 = extract_ytdlp_info_with_fallback(raw_url, ydl_opts)
            hit_bot = hit_bot or hit_bot2

        if not info or not isinstance(info, dict):
            if hit_bot:
                return None, [], format_ytdlp_bot_check_guidance()
            return None, [], "플레이리스트 정보를 불러올 수 없습니다. 링크가 비공개이거나 삭제되었는지 확인해 주세요."

        raw_entries = info.get("entries")
        if raw_entries is None and info.get("title"):
            # 단일 영상인 경우
            raw_entries = [info]

        entries = [e for e in (raw_entries or []) if isinstance(e, dict)]
        if not entries:
            if hit_bot:
                return None, [], format_ytdlp_bot_check_guidance()
            return None, [], "플레이리스트에 수록된 곡이 없거나 접근할 수 없습니다."

        pl_title = str(info.get("title") or f"{plat} 플레이리스트").strip()[:50]
        uploader = str(info.get("uploader") or info.get("channel") or plat).strip()
        pl_desc = str(info.get("description") or f"{plat}에서 가져온 플레이리스트 ({uploader})").strip()[:120]
        pl_emoji = "📺" if plat == "YouTube" else "☁️"

        # 플레이리스트 썸네일
        pl_image = None
        thumbs = info.get("thumbnails")
        if isinstance(thumbs, list) and thumbs:
            pl_image = thumbs[-1].get("url")
        elif info.get("thumbnail"):
            pl_image = info.get("thumbnail")

        for entry in entries:
            if len(tracks) >= max_tracks:
                break

            t_id = entry.get("id")
            t_title = str(entry.get("title") or "").strip()[:100]
            t_title_low = t_title.lower()

            # 삭제되거나 비공개 처리된 영상, 유효하지 않은 항목은 자동 건너뛰기
            if plat == "YouTube":
                if not t_id or not t_title or t_title_low in (
                    "[deleted video]", "[private video]", "deleted video", "private video", "none", "null"
                ):
                    continue
            elif plat == "SoundCloud":
                cand_sc = str(entry.get("webpage_url") or entry.get("url") or "").strip()
                if not cand_sc.startswith("http") or not t_title:
                    continue

            t_title = t_title or f"트랙 #{len(tracks) + 1}"
            t_artist = str(entry.get("uploader") or entry.get("channel") or entry.get("artist") or uploader).strip()[:80]

            if plat == "YouTube":
                t_url = f"https://www.youtube.com/watch?v={t_id}"
            elif plat == "SoundCloud":
                cand_sc = str(entry.get("webpage_url") or entry.get("url") or "").strip()
                t_url = cand_sc if cand_sc.startswith("http") else ""
            else:
                t_url = ""

            t_image = None
            e_thumbs = entry.get("thumbnails")
            if isinstance(e_thumbs, list) and e_thumbs:
                t_image = e_thumbs[-1].get("url")
            elif entry.get("thumbnail"):
                t_image = entry.get("thumbnail")

            urls = build_platform_search_urls(t_title, t_artist)
            yt_u = t_url if (plat == "YouTube" and t_url.startswith("http")) else urls["yt_url"]
            sp_u = urls["sp_url"]
            sc_u = t_url if (plat == "SoundCloud" and t_url.startswith("http")) else urls["sc_url"]
            main_u = t_url if t_url.startswith("http") else (yt_u if plat == "YouTube" else (sp_u if plat == "Spotify" else sc_u))

            trk = normalize_playlist_track({
                "id": f"trk_{int(time.time())}_{len(tracks) + 1}_{random.randint(100, 999)}",
                "title": t_title,
                "artist": t_artist,
                "platform": plat,
                "url": main_u,
                "yt_url": yt_u,
                "sp_url": sp_u,
                "sc_url": sc_u,
                "image": t_image or pl_image,
                "memo": f"{plat} '{pl_title}' 플리에서 가져옴",
                "added_at": now_str,
            })
            tracks.append(trk)

        meta = {
            "title": pl_title,
            "desc": pl_desc,
            "emoji": pl_emoji,
            "platform": plat,
            "image": pl_image,
            "source_url": raw_url,
            "total_count": len(entries)
        }
        return meta, tracks, None

    except Exception as e:
        if is_ytdlp_bot_check_error(e):
            return None, [], format_ytdlp_bot_check_guidance()
        return None, [], f"{plat} 플레이리스트 추출 중 오류가 발생했습니다: {e}"


async def extract_playlist_from_url(url: str, max_tracks: int = 100) -> tuple[dict | None, list[dict], str | None]:
    return await asyncio.to_thread(extract_playlist_from_url_sync, url, max_tracks)


def import_playlist_into_profile_sync(
    profile: dict,
    owner_display_name: str,
    meta: dict,
    tracks: list[dict],
    target_pl_id: Optional[str] = None,
    custom_name: Optional[str] = None,
    skip_duplicates: bool = True
) -> tuple[dict, int, str]:
    """
    유저 프로필 데이터에 추출된 플레이리스트 메타/트랙을 반영합니다.
    - target_pl_id가 제공되면: 기존 해당 플레이리스트에 곡 일괄 추가 (최대 100곡)
    - target_pl_id가 없으면: 새 플레이리스트 생성 (유저당 최대 20개)
    - skip_duplicates: 이미 수록된 중복 곡 건너뛰기 여부 (기본 True)
    반환: (updated_playlist, added_count, action_message)
    """
    pls = ensure_user_playlists(profile, owner_display_name)
    today_s = get_today_str()

    if target_pl_id:
        target = next((p for p in pls if p["id"] == target_pl_id), pls[0])
        curr_tracks = target.setdefault("tracks", [])

        # 기존 곡들의 키(정규화된 제목+아티스트, URL) 집합
        existing_keys = set()
        for t in curr_tracks:
            t_u = str(t.get("url") or "").strip().lower()
            if t_u:
                existing_keys.add(t_u)
            existing_keys.add((str(t.get("title", "")).strip().lower(), str(t.get("artist", "")).strip().lower()))

        added = 0
        skipped_dup = 0
        for trk in tracks:
            if len(curr_tracks) >= 100:
                break
            trk_u = str(trk.get("url") or "").strip().lower()
            trk_key = (str(trk.get("title", "")).strip().lower(), str(trk.get("artist", "")).strip().lower())
            if skip_duplicates and (trk_u in existing_keys or trk_key in existing_keys):
                skipped_dup += 1
                continue
            curr_tracks.append(trk)
            if trk_u:
                existing_keys.add(trk_u)
            existing_keys.add(trk_key)
            added += 1

        target["updated_at"] = today_s
        dup_text = f" (중복 {skipped_dup}곡 제외)" if skipped_dup > 0 else ""
        return target, added, f"기존 `{target['emoji']} {target['name']}`에 **{added}곡**을 일괄 추가했습니다.{dup_text}"

    if len(pls) >= 20:
        raise ValueError("플레이리스트는 1인당 최대 20개까지만 생성할 수 있습니다.")

    clean_name = (custom_name or meta.get("title") or "새 플레이리스트").strip()[:50]
    clean_desc = (meta.get("desc") or "플레이리스트 링크에서 가져온 컬렉션 ✨").strip()[:120]
    clean_emoji = meta.get("emoji") or "🎧"
    clean_plat = meta.get("platform") or "YouTube"

    # 새 플리 내부 중복 정리 (최대 100곡)
    seen_keys = set()
    capped_tracks = []
    skipped_dup = 0
    for trk in tracks:
        if len(capped_tracks) >= 100:
            break
        trk_u = str(trk.get("url") or "").strip().lower()
        trk_key = (str(trk.get("title", "")).strip().lower(), str(trk.get("artist", "")).strip().lower())
        if skip_duplicates and (trk_u in seen_keys or trk_key in seen_keys):
            skipped_dup += 1
            continue
        capped_tracks.append(trk)
        if trk_u:
            seen_keys.add(trk_u)
        seen_keys.add(trk_key)

    dup_text = f" (중복 {skipped_dup}곡 제외)" if skipped_dup > 0 else ""

    # 기본 생성된 빈 대표 플레이리스트만 있는 경우, 해당 플레이리스트를 즉시 갱신
    if len(pls) == 1 and pls[0].get("id") == "pl_default" and len(pls[0].get("tracks", [])) == 0:
        target_pl = pls[0]
        target_pl["name"] = clean_name
        target_pl["desc"] = clean_desc
        target_pl["emoji"] = clean_emoji
        target_pl["platform"] = clean_plat
        target_pl["tracks"] = capped_tracks
        target_pl["updated_at"] = today_s
        return target_pl, len(capped_tracks), f"플레이리스트 `{clean_emoji} {clean_name}`에 **{len(capped_tracks)}곡**을 담았습니다.{dup_text}"

    new_id = f"pl_{int(time.time())}_{random.randint(100, 999)}"
    new_pl = {
        "id": new_id,
        "name": clean_name,
        "desc": clean_desc,
        "emoji": clean_emoji,
        "platform": clean_plat,
        "tracks": capped_tracks,
        "likes": [],
        "share_count": 0,
        "created_at": today_s,
        "updated_at": today_s,
    }
    pls.append(new_pl)
    return new_pl, len(capped_tracks), f"새 플레이리스트 `{clean_emoji} {clean_name}` 항목을 생성하고 **{len(capped_tracks)}곡**을 담았습니다.{dup_text}"


async def user_playlist_autocomplete(interaction: discord.Interaction, current: str) -> list[app_commands.Choice[str]]:
    """유저가 만든 플레이리스트 목록을 실시간 자동완성"""
    data = get_cached_data_ro()
    u_key = str(interaction.user.id)
    prof = safe_get_dict(data, "user_profiles", u_key)
    pls = prof.get("playlists", [])
    if not isinstance(pls, list) or not pls:
        return [app_commands.Choice(name="🎧 나만의 대표 플레이리스트 (기본)", value="pl_default")]

    choices = []
    for pl in pls:
        if not isinstance(pl, dict):
            continue
        pid = str(pl.get("id", "pl_default"))
        pname = str(pl.get("name", "플레이리스트"))
        emoji = str(pl.get("emoji", "🎧"))
        plat = str(pl.get("platform", "YouTube"))
        cnt = len(pl.get("tracks", [])) if isinstance(pl.get("tracks"), list) else 0
        label = f"{emoji} {pname} [{plat} · {cnt}곡]"[:95]
        if not current or current.lower() in label.lower():
            choices.append(app_commands.Choice(name=label, value=pid))
        if len(choices) >= 25:
            break
    return choices


async def user_playlist_track_autocomplete(interaction: discord.Interaction, current: str) -> list[app_commands.Choice[str]]:
    """유저가 선택한 플레이리스트 내의 수록곡 목록을 실시간 자동완성"""
    data = get_cached_data_ro()
    u_key = str(interaction.user.id)
    prof = safe_get_dict(data, "user_profiles", u_key)
    pls = prof.get("playlists", [])
    if not isinstance(pls, list) or not pls:
        return []

    pl_target = getattr(interaction.namespace, "플리선택", None)
    target_pl = None
    if pl_target:
        target_pl = next((p for p in pls if str(p.get("id")) == str(pl_target) or str(p.get("name")) == str(pl_target)), None)
    if not target_pl:
        target_pl = pls[0]

    tracks = target_pl.get("tracks", []) if isinstance(target_pl, dict) else []
    choices = []
    for idx, t in enumerate(tracks, start=1):
        if not isinstance(t, dict):
            continue
        title = str(t.get("title", "제목 없음")).strip()
        artist = str(t.get("artist", "-")).strip()
        t_id = str(t.get("id") or idx)
        label = f"#{idx:02d}. {title} — {artist}"[:95]
        if not current or current.lower() in label.lower() or current.strip() == str(idx):
            choices.append(app_commands.Choice(name=label, value=t_id))
        if len(choices) >= 25:
            break
    return choices


def ensure_opus_loaded() -> bool:
    """디스코드 음성 전송을 위한 libopus 라이브러리가 로드되어 있는지 확인하고 로드합니다."""
    try:
        import discord.opus
        if discord.opus.is_loaded():
            return True
        for lib in ("libopus.so.0", "libopus.so", "/lib/x86_64-linux-gnu/libopus.so.0", "/usr/lib/x86_64-linux-gnu/libopus.so.0", "opus"):
            try:
                discord.opus.load_opus(lib)
                if discord.opus.is_loaded():
                    return True
            except Exception:
                continue
        try:
            discord.opus._load_default()
        except Exception:
            pass
        return discord.opus.is_loaded()
    except Exception:
        return False



def get_ffmpeg_executable() -> str:
    """시스템 ffmpeg 또는 imageio-ffmpeg 바이너리 경로를 안전하게 반환"""
    import shutil
    sys_ff = shutil.which("ffmpeg")
    if sys_ff:
        return sys_ff
    try:
        import imageio_ffmpeg
        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception:
        return "ffmpeg"


async def generate_korean_tts_audio_source(text: str) -> tuple[Optional[discord.AudioSource], Optional[str]]:
    """
    한국어 텍스트를 Google Translate TTS로 음성 합성하여
    디스코드 음성 채널에서 재생 가능한 AudioSource와 임시 파일 경로를 반환합니다.
    """
    import tempfile
    try:
        url = "https://translate.google.com/translate_tts?ie=UTF-8&client=tw-ob&tl=ko&q=" + urllib.parse.quote(text)
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"})
        loop = asyncio.get_running_loop()

        def _fetch():
            with urllib.request.urlopen(req, timeout=7) as resp:
                return resp.read()

        data = await loop.run_in_executor(None, _fetch)
        if not data:
            return None, None

        tf_path = ""
        try:
            with tempfile.NamedTemporaryFile(suffix=".mp3", delete=False) as tf:
                tf_path = tf.name
                tf.write(data)
            source = discord.FFmpegPCMAudio(
                tf_path,
                executable=get_ffmpeg_executable()
            )
            return source, tf_path
        except Exception:
            if tf_path and os.path.exists(tf_path):
                try:
                    os.unlink(tf_path)
                except OSError:
                    pass
            raise
    except Exception as e:
        print(f"⚠️ [TTS 생성 예외] {e}", flush=True)
        return None, None


async def play_tts_voice_alert(vc: discord.VoiceClient, text: str):
    """음성 채널에 TTS 안내 음성을 송출합니다."""
    if not vc or not vc.is_connected():
        return
    ensure_opus_loaded()
    source, tmp_file = await generate_korean_tts_audio_source(text)
    if not source:
        return

    try:
        if vc.is_playing():
            vc.stop()
    except Exception:
        pass

    loop = asyncio.get_running_loop()
    played_event = asyncio.Event()

    def _after(error):
        if tmp_file and os.path.exists(tmp_file):
            try:
                os.unlink(tmp_file)
            except Exception:
                pass
        try:
            loop.call_soon_threadsafe(played_event.set)
        except RuntimeError:
            pass

    try:
        vc.play(source, after=_after)
        try:
            await asyncio.wait_for(played_event.wait(), timeout=18.0)
        except asyncio.TimeoutError:
            pass
    except Exception as e:
        print(f"⚠️ [음성 알림 재생 예외] {e}", flush=True)
        if tmp_file and os.path.exists(tmp_file):
            try:
                os.unlink(tmp_file)
            except Exception:
                pass


def get_github_webhook_configs(data: dict) -> dict:
    return as_dict(data.get("github_webhook_configs")) if isinstance(data, dict) else {}


def set_github_webhook_config(data: dict, guild_id: int, channel_id: int, role_id: Optional[int] = None) -> dict:
    configs = ensure_dict_path(data, "github_webhook_configs")
    cfg = {
        "channel_id": channel_id,
        "role_id": role_id,
        "enabled": True,
        "updated_at": get_now_datetime_str()
    }
    configs[str(guild_id)] = cfg
    return cfg


def remove_github_webhook_config(data: dict, guild_id: int) -> bool:
    configs = get_github_webhook_configs(data)
    return bool(configs.pop(str(guild_id), None))


_VOICE_STREAM_CACHE_LOCK = threading.Lock()
_VOICE_STREAM_CACHE: dict[str, tuple[float, dict]] = {}
_VOICE_STREAM_INFLIGHT: dict[str, threading.Event] = {}
_VOICE_STREAM_CACHE_TTL_SEC = 1500.0  # 25분 (YouTube/SoundCloud 스트림 만료 전 안전한 재사용)
_VOICE_STREAM_CACHE_MAX_SIZE = 128


def _voice_stream_cache_key(track: dict) -> str:
    """트랙 딕셔너리로부터 스트림 캐시용 정규화 키를 생성합니다."""
    norm = normalize_playlist_track(track)
    raw_url = (norm.get("url") or "").strip()
    yt_url = (norm.get("yt_url") or "").strip()
    if is_allowed_music_url(raw_url):
        low_u = raw_url.lower()
        if "youtube.com" in low_u or "youtu.be" in low_u:
            cleaned = clean_youtube_url(raw_url)
            if "watch?v=" in cleaned:
                return f"yt:{cleaned}"
        elif "soundcloud.com/" in low_u and "/search" not in low_u and "/sets/" not in low_u:
            return f"sc:{raw_url.split('?', 1)[0]}"
    if yt_url and is_allowed_music_url(yt_url):
        low_y = yt_url.lower()
        if "youtube.com" in low_y or "youtu.be" in low_y:
            cleaned2 = clean_youtube_url(yt_url)
            if "watch?v=" in cleaned2:
                return f"yt:{cleaned2}"
    plat = str(norm.get("platform") or "YouTube").strip().lower()
    title = re.sub(r"\s+", " ", str(norm.get("title") or "").strip().lower())
    artist = re.sub(r"\s+", " ", str(norm.get("artist") or "").strip().lower())
    return f"q:{plat}|{artist}|{title}"


def has_cached_voice_stream(track: dict) -> bool:
    """해당 트랙의 유효한(만료 전) 오디오 스트림 캐시가 준비되어 있는지 빠르게 확인합니다."""
    if not isinstance(track, dict):
        return False
    cache_key = _voice_stream_cache_key(track)
    now_m = time.monotonic()
    with _VOICE_STREAM_CACHE_LOCK:
        item = _VOICE_STREAM_CACHE.get(cache_key)
        if not item:
            return False
        exp_ts, _meta = item
        if now_m >= exp_ts:
            _VOICE_STREAM_CACHE.pop(cache_key, None)
            return False
        return True


def invalidate_voice_stream_cache(track: dict | None = None) -> None:
    """특정 트랙(또는 전체)의 음성 스트림 캐시를 무효화합니다."""
    with _VOICE_STREAM_CACHE_LOCK:
        if track is None:
            _VOICE_STREAM_CACHE.clear()
            return
        cache_key = _voice_stream_cache_key(track)
        _VOICE_STREAM_CACHE.pop(cache_key, None)


def _get_cached_voice_stream(cache_key: str) -> dict | None:
    now_m = time.monotonic()
    with _VOICE_STREAM_CACHE_LOCK:
        item = _VOICE_STREAM_CACHE.get(cache_key)
        if not item:
            return None
        exp_ts, meta = item
        if now_m >= exp_ts:
            _VOICE_STREAM_CACHE.pop(cache_key, None)
            return None
        # 최근 사용 항목을 뒤로 이동(LRU 유지)
        _VOICE_STREAM_CACHE.pop(cache_key, None)
        _VOICE_STREAM_CACHE[cache_key] = (exp_ts, meta)
        res = dict(meta)
        res["_from_cache"] = True
        return res


def _put_cached_voice_stream(cache_key: str, meta: dict) -> None:
    now_m = time.monotonic()
    exp_ts = now_m + _VOICE_STREAM_CACHE_TTL_SEC
    stored = dict(meta)
    stored.pop("_from_cache", None)
    with _VOICE_STREAM_CACHE_LOCK:
        _VOICE_STREAM_CACHE.pop(cache_key, None)
        _VOICE_STREAM_CACHE[cache_key] = (exp_ts, stored)
        # 만료 항목 정리 및 상한 유지
        if len(_VOICE_STREAM_CACHE) > _VOICE_STREAM_CACHE_MAX_SIZE:
            expired_keys = [k for k, (e_ts, _) in _VOICE_STREAM_CACHE.items() if now_m >= e_ts]
            for ek in expired_keys:
                _VOICE_STREAM_CACHE.pop(ek, None)
            while len(_VOICE_STREAM_CACHE) > _VOICE_STREAM_CACHE_MAX_SIZE:
                oldest_k = next(iter(_VOICE_STREAM_CACHE), None)
                if oldest_k is None:
                    break
                _VOICE_STREAM_CACHE.pop(oldest_k, None)


_NON_AUDIO_STREAM_EXTS = frozenset({
    "mhtml", "html", "htm", "jpg", "jpeg", "png", "webp", "gif", "svg",
    "vtt", "srt", "ttml", "json", "json3",
})
_WEBPAGE_STREAM_HOSTS = (
    "youtube.com",
    "youtu.be",
    "youtube-nocookie.com",
    "soundcloud.com",
    "spotify.com",
)
_PROBE_ALLOWED_HEADER_NAMES = frozenset({
    "user-agent", "referer", "origin", "accept", "accept-language", "cookie",
})


def _extract_entry_duration_seconds(entry: Any, chosen_fmt: Optional[dict[str, Any]] = None) -> int:
    """yt-dlp entry 또는 선택 포맷에서 재생 길이(초)를 정수로 추출합니다."""
    if not isinstance(entry, dict):
        return 0
    for src in (entry, chosen_fmt):
        if not isinstance(src, dict):
            continue
        raw_dur = src.get("duration")
        if raw_dur is not None and raw_dur != "":
            try:
                val = int(round(float(raw_dur)))
                if val > 0:
                    return val
            except (TypeError, ValueError):
                pass
    for src in (entry, chosen_fmt):
        if not isinstance(src, dict):
            continue
        raw_ms = src.get("approxDurationMs")
        if raw_ms is not None and raw_ms != "":
            try:
                val = int(round(float(raw_ms) / 1000.0))
                if val > 0:
                    return val
            except (TypeError, ValueError):
                pass
    dur_str = str(entry.get("duration_string") or "").strip()
    if dur_str:
        parts = dur_str.split(":")
        try:
            nums = [int(p) for p in parts]
            if len(nums) == 3 and all(n >= 0 for n in nums):
                return nums[0] * 3600 + nums[1] * 60 + nums[2]
            if len(nums) == 2 and all(n >= 0 for n in nums):
                return nums[0] * 60 + nums[1]
            if len(nums) == 1 and nums[0] > 0:
                return nums[0]
        except ValueError:
            pass
    return 0


def _is_playable_audio_stream_url(url: str, *, ext: str = "", acodec: str = "") -> bool:
    """추출된 URL이 웹페이지·스토리보드·비디오전용이 아닌 실제 재생 가능한 오디오 스트림인지 검증합니다."""
    raw = str(url or "").strip()
    if not raw.lower().startswith(("http://", "https://")):
        return False
    low_ext = str(ext or "").strip().lower().lstrip(".")
    if low_ext in _NON_AUDIO_STREAM_EXTS:
        return False
    low_acodec = str(acodec or "").strip().lower()
    if low_acodec == "none":
        return False
    try:
        parsed = urllib.parse.urlparse(raw)
        host = (parsed.hostname or "").lower().rstrip(".")
        if not host:
            return False
        for blocked in _WEBPAGE_STREAM_HOSTS:
            if host == blocked or host.endswith("." + blocked):
                return False
    except Exception:
        return False
    return True


def _is_rejected_probe_http_code(code: int) -> bool:
    return code in (401, 403, 404, 410, 429, 451) or code >= 500


class _SafeProbeRedirectHandler(urllib.request.HTTPRedirectHandler):
    def __init__(self, max_redirects: int = 3):
        super().__init__()
        self._max_redirects = max_redirects
        self._count = 0

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        self._count += 1
        if self._count > self._max_redirects:
            raise urllib.error.URLError("too_many_redirects")
        abs_new = urllib.parse.urljoin(req.full_url, str(newurl or ""))
        if not is_safe_external_url(abs_new):
            raise urllib.error.URLError("unsafe_redirect")
        return super().redirect_request(req, fp, code, msg, headers, abs_new)


def _build_probe_ssl_context() -> ssl.SSLContext:
    if (os.getenv("SSL_CERT_FILE") or "").strip():
        return ssl.create_default_context()
    try:
        certifi = importlib.import_module("certifi")
        cafile = certifi.where()
        if cafile and os.path.isfile(cafile):
            return ssl.create_default_context(cafile=cafile)
    except Exception:
        pass
    return ssl.create_default_context()


def _probe_single_stream_url(
    url: str,
    *,
    http_headers: Optional[dict[str, Any]] = None,
    proxy: str = "",
    timeout: float = 4.0,
    _depth: int = 0,
) -> tuple[bool, str]:
    if not is_safe_external_url(url):
        return False, "unsafe_url"
    handlers: list[Any] = [
        _SafeProbeRedirectHandler(max_redirects=3),
        urllib.request.HTTPSHandler(context=_build_probe_ssl_context()),
    ]
    clean_proxy = str(proxy or "").strip()
    if clean_proxy.lower().startswith(("http://", "https://")):
        handlers.append(urllib.request.ProxyHandler({"http": clean_proxy, "https": clean_proxy}))
    opener = urllib.request.build_opener(*handlers)

    req_hdrs: dict[str, str] = {"Range": "bytes=0-4095"}
    if isinstance(http_headers, dict):
        for hk, hv in http_headers.items():
            ck = str(hk or "").replace("\r", "").replace("\n", "").replace("\x00", "").strip()
            if ck.lower() not in _PROBE_ALLOWED_HEADER_NAMES:
                continue
            cv = str(hv or "").replace("\r", "").replace("\n", "").replace("\x00", "").strip()
            if cv:
                req_hdrs[ck] = cv
    if not any(k.lower() == "user-agent" for k in req_hdrs):
        req_hdrs["User-Agent"] = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"

    req = urllib.request.Request(url, headers=req_hdrs, method="GET")
    try:
        with opener.open(req, timeout=timeout) as resp:
            status = int(getattr(resp, "status", 200) or 200)
            ct = str(resp.headers.get("Content-Type") or "").lower()
            if _is_rejected_probe_http_code(status):
                return False, f"HTTP {status}"
            if "text/html" in ct:
                return False, f"HTML {status}"
            body = resp.read(4096) or b""
            low_path = urllib.parse.urlparse(url).path.lower()
            is_hls = (
                body.lstrip().startswith(b"#EXTM3U")
                or "mpegurl" in ct
                or low_path.endswith(".m3u8")
            )
            if is_hls and _depth < 2:
                text = body.decode("utf-8", errors="ignore")
                next_uri = ""
                for ln in text.splitlines():
                    s_ln = ln.strip()
                    if not s_ln or s_ln.startswith("#"):
                        continue
                    next_uri = urllib.parse.urljoin(url, s_ln)
                    break
                if next_uri:
                    return _probe_single_stream_url(
                        next_uri,
                        http_headers=http_headers,
                        proxy=clean_proxy,
                        timeout=timeout,
                        _depth=_depth + 1,
                    )
            return True, f"HTTP {status}"
    except urllib.error.HTTPError as e:
        code = int(getattr(e, "code", 0) or 0)
        if _is_rejected_probe_http_code(code):
            return False, f"HTTP {code}"
        if code == 416:
            return True, "HTTP 416"
        return True, f"HTTP {code}"
    except urllib.error.URLError as e:
        reason_s = str(getattr(e, "reason", "") or "")
        if reason_s in ("unsafe_redirect", "too_many_redirects"):
            return False, "unsafe_url"
        return True, f"net_skip:{type(e).__name__}"
    except Exception as e:
        return True, f"net_skip:{type(e).__name__}"


def probe_voice_stream_url(
    url: str,
    *,
    http_headers: Optional[dict[str, Any]] = None,
    proxy: str = "",
    timeout: float = 4.0,
) -> tuple[bool, str]:
    """실제 오디오 스트림 URL(또는 HLS 첫 세그먼트)에 SSRF 안전 경량 프로브를 보내 403/HTML 응답을 사전 차단합니다."""
    return _probe_single_stream_url(url, http_headers=http_headers, proxy=proxy, timeout=timeout, _depth=0)


_FALLBACK_MUSIC_KW_RE = re.compile(
    r"((?:j-?pop|k-?pop|c-?pop|pop|lo-?fi|ost|bgm|ballad|hip\s*hop|r&b|rock|jazz|anime|vocaloid|synthwave)"
    r"(?:\s+(?:노래\s*모음|플레이\s*리스트|playlist|mix|믹스|모음|추천|bgm))?)",
    re.IGNORECASE,
)


def _clean_search_fragment(text: str) -> str:
    cleaned = re.sub(r"[^\w\s가-힣ぁ-ゔァ-ヴー一-龥&-]", " ", str(text or ""))
    return re.sub(r"\s+", " ", cleaned).strip()


def _build_fallback_search_queries(title: str, clean_artist: str = "") -> list[str]:
    """장식 유니코드·이모지·구분자가 많은 플레이리스트/모음 제목에서 간결한 대체 검색어(최대 2개)를 생성합니다."""
    nfkc = unicodedata.normalize("NFKC", str(title or ""))
    stripped = re.sub(r"\[[^\]]*\]|\([^)]*\)|\{[^}]*\}|【[^】]*】|《[^》]*》|「[^」]*」", " ", nfkc)
    raw_segments = [s.strip() for s in re.split(r"[|ㅣ/—–·]+", stripped) if s.strip()]

    candidates: list[str] = []
    seen_low: set[str] = set()

    def _add(q: str) -> None:
        words = _clean_search_fragment(q).split()[:6]
        cand = " ".join(words).strip()
        if len(cand) < 4:
            return
        low = cand.lower()
        if low not in seen_low:
            seen_low.add(low)
            candidates.append(cand)

    # 1) 장르/모음 키워드 기반 간결 검색어 우선 (예: "J-POP 노래모음")
    for seg in raw_segments:
        m_kw = _FALLBACK_MUSIC_KW_RE.search(seg)
        if m_kw:
            _add(m_kw.group(1))
            if len(candidates) >= 2:
                return candidates[:2]

    # 2) 쉼표로 나열된 아티스트 목록 (예: "Mrs. GREEN APPLE, Aimyon, ..." -> "Mrs GREEN APPLE Aimyon")
    for seg in raw_segments:
        if "," in seg:
            parts = [_clean_search_fragment(p) for p in seg.split(",")]
            parts = [p for p in parts if len(p) >= 2]
            if len(parts) >= 2:
                _add(f"{parts[0]} {parts[1]}")
                if len(candidates) >= 2:
                    return candidates[:2]

    # 3) 일반 세그먼트 정제 폴백 (아티스트/제목 핵심 6단어)
    for seg in raw_segments:
        _add(seg)
        if len(candidates) >= 2:
            return candidates[:2]

    if not candidates and clean_artist:
        _add(clean_artist)
    return candidates[:2]


_COMPILATION_TITLE_RE = re.compile(
    r"(?:playlist|플레이\s*리스트|노래\s*모음|모음집|노래\s*추천|"
    r"\b\d+\s*(?:시간|hours?|hrs?)\b|\b(?:dj\s*)?mix\b|믹스|메들리|"
    r"\bmedley\b|매쉬업|\bmashup\b|\bcompilation\b|노동요|플리|\bbgm\b)",
    re.IGNORECASE,
)
_TRACK_NOISE_TOKENS = frozenset({
    "official", "video", "music", "audio", "lyrics", "lyric", "mv", "ver", "version",
    "full", "hd", "4k", "feat", "ft", "topic", "auto", "the", "and", "for", "with",
    "from", "live", "cover", "inst", "instrumental", "가사", "뮤비", "공식", "풀버전",
    "음원", "오디오",
})
_CJK_HANGUL_CHAR_RE = re.compile(r"[\u3040-\u30ff\u3400-\u9fff\uac00-\ud7a3]")
_SP_BRACKET_NOISE_RE = re.compile(
    r"[\(\[\{【《「][^)\]\}】》」]*(?:official|mv|m/v|music\s*video|lyrics?|audio|full\s*ver\.?|ver\.?|4k|hd|feat\.?|ft\.?|remastered|explicit|가사|뮤비|공식|풀버전|음원|오디오)[^)\]\}】》」]*[\)\]\}】》」]",
    re.IGNORECASE,
)


def _extract_youtube_video_id(url: str) -> str:
    """YouTube URL에서 11자리 영상 ID를 추출합니다."""
    cleaned = clean_youtube_url(str(url or ""))
    m = re.search(r"[?&]v=([a-zA-Z0-9_-]{11})", cleaned)
    return m.group(1) if m else ""


def _is_compilation_or_mix_title(title: str) -> bool:
    """플레이리스트·노래모음·믹스 등 단일 곡이 아닌 제목인지 판별합니다."""
    nfkc = unicodedata.normalize("NFKC", str(title or ""))
    return bool(_COMPILATION_TITLE_RE.search(nfkc))


def _tokenize_track_text(text: str) -> set[str]:
    """트랙 제목/아티스트를 비교용 핵심 토큰 집합으로 정규화합니다."""
    nfkc = unicodedata.normalize("NFKC", str(text or ""))
    cleaned = _clean_search_fragment(nfkc).lower()
    tokens: set[str] = set()
    for tok in cleaned.split():
        if tok in _TRACK_NOISE_TOKENS:
            continue
        if len(tok) >= 2 or (len(tok) >= 1 and _CJK_HANGUL_CHAR_RE.search(tok)):
            tokens.add(tok)
    return tokens


def _spotify_result_matches_track(orig_title: str, clean_artist: str, sp_title: str, sp_artist: str) -> bool:
    """Spotify 검색 결과가 원본 단일 곡과 실제로 일치하는지 검증합니다."""
    if not sp_title or _is_compilation_or_mix_title(orig_title):
        return False
    orig_all_tokens = _tokenize_track_text(f"{orig_title} {clean_artist}")
    sp_title_tokens = _tokenize_track_text(sp_title)
    sp_artist_tokens = _tokenize_track_text(sp_artist)
    if orig_all_tokens & sp_title_tokens:
        return True
    orig_title_compact = _clean_search_fragment(unicodedata.normalize("NFKC", str(orig_title or ""))).lower().replace(" ", "")
    sp_title_compact = _clean_search_fragment(unicodedata.normalize("NFKC", str(sp_title or ""))).lower().replace(" ", "")
    if len(sp_title_compact) >= 2 and (
        sp_title_compact in orig_title_compact
        or (len(orig_title_compact) >= 2 and orig_title_compact in sp_title_compact)
    ):
        return True
    if sp_artist_tokens and (orig_all_tokens & sp_artist_tokens):
        return True
    return False


def _fetch_spotify_track_embed_metadata(track_id: str) -> Optional[dict[str, Any]]:
    """Spotify API 키가 없거나 실패할 때 공개 embed 페이지에서 단일 트랙 메타데이터를 추출합니다."""
    tid = str(track_id or "").strip()
    if not tid:
        return None
    try:
        embed_url = f"https://open.spotify.com/embed/track/{tid}"
        headers = {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)",
            "Accept-Language": "ko,en;q=0.8",
        }
        res = requests.get(embed_url, headers=headers, timeout=5)
        if res.status_code != 200:
            return None
        match = re.search(r'<script id="__NEXT_DATA__" type="application/json">(.*?)</script>', res.text)
        if not match:
            return None
        next_data = as_dict(json.loads(match.group(1)))
        entity = safe_get_dict(next_data, "props", "pageProps", "state", "data", "entity")
        sp_title = str(entity.get("name") or entity.get("title") or "").strip()
        if not sp_title:
            return None
        artists_raw = entity.get("artists")
        if isinstance(artists_raw, list) and artists_raw:
            sp_artist = ", ".join(
                str(a.get("name") or "").strip() for a in artists_raw if isinstance(a, dict) and str(a.get("name") or "").strip()
            )
        else:
            sp_artist = str(entity.get("subtitle") or "").strip()
        try:
            dur_ms = int(entity.get("duration") or entity.get("duration_ms") or 0)
        except (TypeError, ValueError):
            dur_ms = 0
        return {
            "title": sp_title,
            "artist": sp_artist,
            "url": f"https://open.spotify.com/track/{tid}",
            "duration": max(0, dur_ms // 1000),
        }
    except Exception:
        return None


def _build_spotify_youtube_queries(sp_title: str, sp_artist: str) -> list[str]:
    """Spotify 정제 메타데이터로부터 YouTube 재검색 쿼리(최대 2개)를 생성합니다."""
    t = str(sp_title or "").strip()
    a = str(sp_artist or "").strip()
    if not t:
        return []
    base = f"{a} {t}".strip() if (a and a.lower() not in t.lower()) else t
    out: list[str] = []
    for q in (f"{base} official audio".strip(), base):
        if q and q not in out:
            out.append(q)
    return out[:2]


def _lookup_spotify_refined_metadata(title: str, clean_artist: str = "", raw_url: str = "") -> Optional[dict[str, Any]]:
    """Spotify API(또는 track URL embed 폴백)로 정제된 곡제목·아티스트·길이와 YouTube 재검색 쿼리를 조회합니다."""
    try:
        raw_u = str(raw_url or "")
        # Path A: 직접 Spotify 트랙 URL
        if "spotify.com/track/" in raw_u.lower():
            m_tid = re.search(r"spotify\.com/track/([a-zA-Z0-9]+)", raw_u)
            if m_tid:
                tid = m_tid.group(1)
                sp_meta: Optional[dict[str, Any]] = None
                token, err = get_spotify_access_token()
                if token and not err:
                    res = requests.get(
                        f"https://api.spotify.com/v1/tracks/{tid}",
                        headers={"Authorization": f"Bearer {token}", "Accept-Language": "ko,en;q=0.8"},
                        params={"market": "KR"},
                        timeout=4,
                    )
                    if res.status_code == 200:
                        t_data = as_dict(res.json())
                        sp_title = str(t_data.get("name") or "").strip()
                        artists_raw = t_data.get("artists", [])
                        sp_artist = ", ".join(
                            str(a.get("name") or "").strip()
                            for a in (artists_raw if isinstance(artists_raw, list) else [])
                            if isinstance(a, dict) and str(a.get("name") or "").strip()
                        )
                        try:
                            dur_ms = int(t_data.get("duration_ms") or 0)
                        except (TypeError, ValueError):
                            dur_ms = 0
                        ext_url = safe_get_dict(t_data, "external_urls").get("spotify") or f"https://open.spotify.com/track/{tid}"
                        if sp_title:
                            sp_meta = {
                                "title": sp_title,
                                "artist": sp_artist,
                                "url": str(ext_url),
                                "duration": max(0, dur_ms // 1000),
                            }
                if not sp_meta:
                    sp_meta = _fetch_spotify_track_embed_metadata(tid)
                if sp_meta and sp_meta.get("title"):
                    sp_meta["queries"] = _build_spotify_youtube_queries(sp_meta["title"], sp_meta.get("artist", ""))
                    return sp_meta

        # Path B: 단일 곡 제목/아티스트 Spotify 검색 (플레이리스트/모음집 제목은 오매칭 방지를 위해 제외)
        if _is_compilation_or_mix_title(title):
            return None
        token, err = get_spotify_access_token()
        if err or not token:
            return None
        nfkc_title = unicodedata.normalize("NFKC", str(title or ""))
        stripped_title = _SP_BRACKET_NOISE_RE.sub(" ", nfkc_title)
        frag_title = _clean_search_fragment(stripped_title)
        frag_artist = _clean_search_fragment(unicodedata.normalize("NFKC", str(clean_artist or "")))
        if frag_artist and frag_artist.lower() not in frag_title.lower():
            sp_query = f"{frag_artist} {frag_title}".strip()
        else:
            sp_query = frag_title or frag_artist
        if not sp_query:
            return None
        res = requests.get(
            "https://api.spotify.com/v1/search",
            headers={"Authorization": f"Bearer {token}", "Accept-Language": "ko,en;q=0.8"},
            params={"q": sp_query[:120], "type": "track", "market": "KR", "limit": 5},
            timeout=4,
        )
        if res.status_code != 200:
            return None
        items = safe_get_dict(as_dict(res.json()), "tracks").get("items", [])
        if not isinstance(items, list):
            return None
        for item in items:
            if not isinstance(item, dict):
                continue
            item_title = str(item.get("name") or "").strip()
            artists_raw = item.get("artists", [])
            item_artist = ", ".join(
                str(a.get("name") or "").strip()
                for a in (artists_raw if isinstance(artists_raw, list) else [])
                if isinstance(a, dict) and str(a.get("name") or "").strip()
            )
            if not _spotify_result_matches_track(title, clean_artist, item_title, item_artist):
                continue
            try:
                dur_ms = int(item.get("duration_ms") or 0)
            except (TypeError, ValueError):
                dur_ms = 0
            ext_url = str(safe_get_dict(item, "external_urls").get("spotify") or "")
            return {
                "title": item_title,
                "artist": item_artist,
                "url": ext_url,
                "duration": max(0, dur_ms // 1000),
                "queries": _build_spotify_youtube_queries(item_title, item_artist),
            }
        return None
    except Exception:
        return None


def resolve_voice_stream_sync(
    track: dict,
    *,
    bypass_cache: bool = False,
    exclude_yt_clients: Optional[Sequence[str]] = None,
    prefer_fallback_source: bool = False,
    verify_stream: Optional[bool] = None,
    force_ipv4: bool = False,
) -> tuple[dict | None, str | None]:
    """
    플레이리스트 트랙 객체(유튜브 / 스포티파이 / 사운드클라우드)로부터
    디스코드 음성채널에서 즉시 재생 가능한 실제 오디오 스트림 URL(stream_url)과 메타데이터를 추출합니다.
    - TTL 스트림 캐시(25분) 및 동시 요청 중복 병합(in-flight dedup)으로 트랙 전환 지연을 최소화합니다.
    - YouTube / Spotify 트랙은 SoundCloud로 자동 폴백하지 않으며, 단일 영상 실패 또는 prefer_fallback_source=True 시
      Spotify 메타데이터로 곡제목/아티스트를 정제하여 YouTube에서 대체 업로드를 재검색합니다(차단/실패 시 안내 후 스킵).
    - 명시적 SoundCloud 트랙(platform == "SoundCloud")은 SoundCloud 우선 검색 후 YouTube 폴백을 유지합니다.
    """
    cache_key = _voice_stream_cache_key(track)
    force_fresh = bool(bypass_cache or exclude_yt_clients or prefer_fallback_source or force_ipv4)
    if not force_fresh:
        cached = _get_cached_voice_stream(cache_key)
        if cached is not None:
            return cached, None

    # 동일 곡에 대한 중복 yt-dlp 호출(예: 백그라운드 프리페치 + 즉시 스킵) 병합 대기
    wait_ev: threading.Event | None = None
    own_ev: threading.Event | None = None
    if not force_fresh:
        with _VOICE_STREAM_CACHE_LOCK:
            existing_ev = _VOICE_STREAM_INFLIGHT.get(cache_key)
            if existing_ev is not None:
                wait_ev = existing_ev
            else:
                own_ev = threading.Event()
                _VOICE_STREAM_INFLIGHT[cache_key] = own_ev

    if wait_ev is not None:
        wait_ev.wait(timeout=15.0)
        cached_after = _get_cached_voice_stream(cache_key)
        if cached_after is not None:
            return cached_after, None

    try:
        norm = normalize_playlist_track(track)
        title = (norm.get("title") or "제목 없음").strip()
        artist = (norm.get("artist") or "아티스트 미지정").strip()
        plat = norm.get("platform", "YouTube")
        raw_url = (norm.get("url") or "").strip()
        yt_url = (norm.get("yt_url") or "").strip()

        low_a = artist.lower().strip()
        clean_artist = "" if low_a in (
            "아티스트 미지정", "알 수 없는 아티스트", "알수없는 아티스트", "알수없는아티스트",
            "-", "none", "unknown", "미상", "미지정", "아티스트 미상", "null", ""
        ) else artist

        spotify_refinement_attempted = False
        spotify_refined_meta: Optional[dict[str, Any]] = None
        spotify_refined_targets: set[str] = set()

        # Spotify 트랙 URL인데 제목이 비어 있거나 플레이스홀더인 경우 사전에 메타데이터를 정제
        if "spotify.com/track/" in raw_url.lower() and (
            title in ("제목 없음", "") or "직접 등록" in title or title.lower().startswith("http")
        ):
            spotify_refinement_attempted = True
            spotify_refined_meta = _lookup_spotify_refined_metadata(title, clean_artist, raw_url=raw_url)
            if spotify_refined_meta:
                if spotify_refined_meta.get("title"):
                    title = str(spotify_refined_meta["title"]).strip()
                if not clean_artist and spotify_refined_meta.get("artist"):
                    clean_artist = str(spotify_refined_meta["artist"]).strip()

        # 1. 아티스트와 곡제목 정제 (중복 아티스트명 방지)
        if clean_artist and clean_artist.lower() in title.lower():
            base_query = title
        elif clean_artist:
            base_query = f"{clean_artist} {title}".strip()
        else:
            base_query = title

        # 장식 유니코드 NFKC 정규화 및 괄호 안 불필요한 부제([Official MV], (feat. ...), (Explicit), (Remastered) 등) 제거
        nfkc_title = unicodedata.normalize("NFKC", title)
        clean_title = re.sub(r'[\(\[\{](?:feat\.?|official|remastered|explicit|mv|m/v|lyrics|가사|full ver\.?|audio).*?[\)\]\}]', '', nfkc_title, flags=re.IGNORECASE).strip()
        clean_title = re.sub(r'\s+', ' ', clean_title).strip()
        if clean_artist and clean_artist.lower() in clean_title.lower():
            clean_query = clean_title
        elif clean_artist:
            clean_query = f"{clean_artist} {clean_title}".strip()
        else:
            clean_query = clean_title

        candidates: list[str] = []
        seen: set[str] = set()
        direct_yt_video_ids: set[str] = set()
        failed_yt_video_ids: set[str] = set()

        def add_candidate(cand: str):
            if cand and cand not in seen:
                seen.add(cand)
                candidates.append(cand)

        # 2. 직접 재생 가능한 단일 영상/트랙 URL인 경우 1순위 후보로 등록
        # (단, &list=... 등 플레이리스트 파라미터가 섞여있으면 엉뚱한 곡이 재생되므로 반드시 순수 영상 URL로 정규화)
        if is_allowed_music_url(raw_url):
            if "youtube.com" in raw_url.lower() or "youtu.be" in raw_url.lower():
                cleaned_yt = clean_youtube_url(raw_url)
                if "watch?v=" in cleaned_yt:
                    add_candidate(cleaned_yt)
                    vid_raw = _extract_youtube_video_id(cleaned_yt)
                    if vid_raw:
                        direct_yt_video_ids.add(vid_raw)
            elif "soundcloud.com/" in raw_url.lower() and "/search" not in raw_url.lower() and "/sets/" not in raw_url.lower():
                add_candidate(raw_url)

        if yt_url and is_allowed_music_url(yt_url) and ("youtube.com" in yt_url.lower() or "youtu.be" in yt_url.lower()):
            cleaned_yt2 = clean_youtube_url(yt_url)
            if "watch?v=" in cleaned_yt2:
                add_candidate(cleaned_yt2)
                vid_yt = _extract_youtube_video_id(cleaned_yt2)
                if vid_yt:
                    direct_yt_video_ids.add(vid_yt)

        # 3. 플랫폼 우선순위별 스마트 검색 쿼리 등록
        if plat == "SoundCloud":
            fallback_sc_queries = _build_fallback_search_queries(title, clean_artist)
            add_candidate(f"scsearch3:{base_query}")
            if clean_query and clean_query != base_query:
                add_candidate(f"scsearch3:{clean_query}")
            for fb_q in fallback_sc_queries:
                add_candidate(f"scsearch3:{fb_q}")
            add_candidate(f"ytsearch2:{base_query}")
            if clean_query and clean_query != base_query:
                add_candidate(f"ytsearch1:{clean_query}")
        else:
            # 유튜브 및 스포티파이 등: SoundCloud 자동 폴백 없이 YouTube 전용 검색 유지
            add_candidate(f"ytsearch2:{base_query}")
            if clean_query and clean_query != base_query:
                add_candidate(f"ytsearch1:{clean_query}")
            if clean_artist and not (clean_artist.lower() in title.lower()):
                add_candidate(f"ytsearch1:{title} {clean_artist}")
            add_candidate(f"ytsearch1:{base_query} audio")

        if prefer_fallback_source:
            if plat == "SoundCloud":
                alt_cands = [c for c in candidates if not c.lower().startswith("scsearch") and "soundcloud.com" not in c.lower()]
                if alt_cands:
                    candidates = alt_cands
                    seen = set(candidates)
            else:
                failed_yt_video_ids.update(direct_yt_video_ids)
                if not spotify_refinement_attempted:
                    spotify_refinement_attempted = True
                    spotify_refined_meta = _lookup_spotify_refined_metadata(title, clean_artist, raw_url=raw_url)
                alt_cands = []
                alt_seen: set[str] = set()
                for sq in (spotify_refined_meta or {}).get("queries") or []:
                    cand_sp = f"ytsearch2:{sq}"
                    if cand_sp not in alt_seen:
                        alt_seen.add(cand_sp)
                        alt_cands.append(cand_sp)
                        spotify_refined_targets.add(cand_sp)
                for c in candidates:
                    if c.lower().startswith("ytsearch") and c not in alt_seen:
                        alt_seen.add(c)
                        alt_cands.append(c)
                if alt_cands:
                    candidates = alt_cands
                    seen = set(candidates)

        ydl_base_opts = {
            "format": (
                "bestaudio[protocol^=http][protocol!*=m3u8][protocol!*=dash][acodec=opus]/"
                "bestaudio[protocol^=http][protocol!*=m3u8][protocol!*=dash][ext=webm]/"
                "bestaudio[protocol^=http][protocol!*=m3u8][protocol!*=dash][ext=m4a]/"
                "bestaudio[protocol^=http][protocol!*=m3u8][protocol!*=dash]/"
                "bestaudio[acodec=opus]/bestaudio[ext=webm]/bestaudio[ext=m4a]/bestaudio/best"
            ),
            "noplaylist": True,
            "ignoreerrors": True,
            "socket_timeout": 12,
            "default_search": "ytsearch",
        }

        should_verify = verify_stream if verify_stream is not None else bool(getattr(yt_dlp, "__file__", None))
        prefer_ipv4_global = bool(force_ipv4 or get_ytdlp_prefer_ipv4())
        local_excluded_yt: set[str] = {str(c).strip().lower() for c in (exclude_yt_clients or []) if str(c).strip()}
        if not (os.getenv("YTDLP_YOUTUBE_CLIENTS") or "").strip():
            local_excluded_yt.update(get_cooled_down_ytdlp_clients())

        last_err = None
        yt_bot_blocked = False
        yt_stream_blocked = False
        yt_probe_403_count = 0
        cand_idx = 0
        while cand_idx < len(candidates):
            target = candidates[cand_idx]
            cand_idx += 1
            is_yt = is_youtube_ytdlp_target(target)
            # 유튜브 전 클라이언트 폴백이 이미 봇 확인/403 차단된 경우 중복 ytsearch 재시도를 건너뛰고 즉시 종료
            if (yt_bot_blocked or yt_stream_blocked) and is_yt and target.lower().startswith("ytsearch"):
                continue

            use_ipv4_for_target = bool(is_yt and prefer_ipv4_global)
            target_ydl_opts = {**ydl_base_opts, "source_address": "0.0.0.0"} if use_ipv4_for_target else ydl_base_opts

            active_target = target
            max_profile_tries = 2 if is_yt else 1
            for _prof_try in range(max_profile_tries):
                try:
                    prof_out: dict[str, Any] = {}
                    info, err_txt, hit_bot = extract_ytdlp_info_with_fallback(
                        active_target,
                        target_ydl_opts,
                        exclude_clients=sorted(local_excluded_yt) if (is_yt and local_excluded_yt) else None,
                        profile_out=prof_out,
                    )
                    failed_yt: list[str] = []
                    if is_yt:
                        bot_yt = [str(c) for c in (prof_out.get("bot_blocked_clients") or []) if c]
                        if bot_yt:
                            yt_bot_blocked = True
                            local_excluded_yt.update(c.lower() for c in bot_yt)
                            mark_ytdlp_clients_cooldown(bot_yt, ttl_sec=180.0)
                        failed_yt = [str(c) for c in (prof_out.get("failed_clients") or []) if c]
                    if err_txt:
                        last_err = err_txt
                    if hit_bot and is_yt:
                        yt_bot_blocked = True

                    raw_list = info.get("entries") if isinstance(info, dict) and "entries" in info else ([info] if info else [])
                    candidate_entries = [e for e in (raw_list or []) if isinstance(e, dict)]

                    if not info or not candidate_entries:
                        if is_yt:
                            vid_fail = _extract_youtube_video_id(active_target)
                            if vid_fail:
                                failed_yt_video_ids.add(vid_fail)
                            if yt_probe_403_count > 0 or hit_bot or not err_txt:
                                yt_stream_blocked = True
                                if failed_yt:
                                    mark_ytdlp_clients_cooldown(failed_yt, ttl_sec=180.0)
                            elif (
                                plat != "SoundCloud"
                                and not yt_bot_blocked
                                and not yt_stream_blocked
                                and not spotify_refinement_attempted
                                and not target.lower().startswith("ytsearch")
                            ):
                                spotify_refinement_attempted = True
                                spotify_refined_meta = _lookup_spotify_refined_metadata(title, clean_artist, raw_url=raw_url)
                                if spotify_refined_meta and spotify_refined_meta.get("queries"):
                                    new_sp_targets: list[str] = []
                                    for sq in spotify_refined_meta["queries"]:
                                        cand_sp = f"ytsearch2:{sq}"
                                        if cand_sp not in seen:
                                            seen.add(cand_sp)
                                            spotify_refined_targets.add(cand_sp)
                                            new_sp_targets.append(cand_sp)
                                    if new_sp_targets:
                                        candidates[cand_idx:cand_idx] = new_sp_targets
                        break

                    # 동일 영상에서 후속 클라이언트가 성공한 경우에만 앞서 실패한 클라이언트를 제외(영상 자체 오류 오염 방지)
                    if is_yt and failed_yt:
                        local_excluded_yt.update(c.lower() for c in failed_yt)

                    # 사운드클라우드 검색 시 30초 프리뷰(Go+) 및 장시간 루프보다 일반 길이 트랙을 우선 선택
                    if active_target.lower().startswith("scsearch"):
                        wants_long = any(
                            k in base_query.lower()
                            for k in ("hour", "시간", "mix", "믹스", "radio", "라디오", "playlist", "플레이리스트", "lofi", "lo-fi", "study", "집중", "bgm")
                        )

                        def _sc_entry_rank(ent: dict[str, Any]) -> tuple[int, int, int]:
                            fmt_id_low = str(ent.get("format_id") or "").lower()
                            e_url_low = str(ent.get("url") or "").lower()
                            is_prev = ("preview" in fmt_id_low) or ("preview" in e_url_low)
                            e_dur = _extract_entry_duration_seconds(ent)
                            short_prev = 1 if (is_prev or (0 < e_dur <= 35)) else 0
                            overlong_loop = 1 if (not wants_long and e_dur > 600) else 0
                            return (short_prev, overlong_loop, 0 if e_dur > 0 else 1)

                        candidate_entries.sort(key=_sc_entry_rank)

                    retry_yt_profile = False
                    for cur_entry in candidate_entries:
                        if cur_entry.get("live_status") == "is_upcoming":
                            continue
                        if cur_entry.get("_type") in ("playlist", "multi_video", "url") and not cur_entry.get("formats"):
                            continue
                        if is_yt and active_target.lower().startswith("ytsearch") and failed_yt_video_ids:
                            entry_vid = str(cur_entry.get("id") or "").strip() or _extract_youtube_video_id(
                                str(cur_entry.get("webpage_url") or cur_entry.get("url") or "")
                            )
                            if entry_vid and entry_vid in failed_yt_video_ids:
                                continue

                        chosen_fmt: Optional[dict[str, Any]] = None
                        raw_stream_url = str(cur_entry.get("url") or "")
                        entry_ext = str(cur_entry.get("ext") or "")
                        entry_acodec = str(cur_entry.get("acodec") or "")
                        stream_url = raw_stream_url if _is_playable_audio_stream_url(
                            raw_stream_url, ext=entry_ext, acodec=entry_acodec
                        ) else ""

                        if not stream_url:
                            formats = cur_entry.get("formats") or []
                            audio_formats = [
                                f for f in formats
                                if isinstance(f, dict)
                                and _is_playable_audio_stream_url(
                                    str(f.get("url") or ""),
                                    ext=str(f.get("ext") or ""),
                                    acodec=str(f.get("acodec") or ""),
                                )
                            ]
                            if audio_formats:
                                audio_formats.sort(
                                    key=lambda f: (
                                        1 if ("preview" in str(f.get("format_id") or "").lower() or "preview" in str(f.get("url") or "").lower()) else 0,
                                        0 if str(f.get("protocol") or "").lower() not in ("m3u8", "m3u8_native", "http_dash_segments") else 1,
                                        -(f.get("abr") or f.get("tbr") or 0),
                                    )
                                )
                                chosen_fmt = audio_formats[0]
                                stream_url = str(chosen_fmt.get("url") or "")

                        if not stream_url:
                            continue

                        http_headers = dict(cur_entry.get("http_headers") or {})
                        if chosen_fmt and isinstance(chosen_fmt.get("http_headers"), dict):
                            for hk, hv in chosen_fmt["http_headers"].items():
                                if hv and not http_headers.get(hk):
                                    http_headers[hk] = hv
                        proxy_str = str(prof_out.get("proxy") or "")

                        if should_verify:
                            ok_probe, probe_reason = probe_voice_stream_url(
                                stream_url,
                                http_headers=http_headers,
                                proxy=proxy_str,
                            )
                            if not ok_probe:
                                last_err = f"스트림 접근 불가 ({probe_reason})"
                                if is_yt:
                                    used_clients = [str(c) for c in (prof_out.get("clients") or []) if c]
                                    if used_clients:
                                        demote_ytdlp_good_profile(used_clients)
                                        local_excluded_yt.update(c.lower() for c in used_clients)
                                    if any(code in probe_reason for code in ("403", "401", "429")):
                                        yt_probe_403_count += 1
                                        if used_clients:
                                            mark_ytdlp_clients_cooldown(used_clients, ttl_sec=180.0)
                                    if yt_probe_403_count >= 2:
                                        yt_stream_blocked = True
                                        if not prof_out.get("use_cookies"):
                                            rem_unauth = [
                                                c for grp, _ck in get_ytdlp_youtube_client_profiles(False) for c in grp
                                            ]
                                            if rem_unauth:
                                                mark_ytdlp_clients_cooldown(rem_unauth, ttl_sec=180.0)
                                        break
                                    if used_clients:
                                        if active_target.lower().startswith("ytsearch"):
                                            wp = str(cur_entry.get("webpage_url") or "")
                                            cleaned_wp = clean_youtube_url(wp) if wp else ""
                                            if "watch?v=" in cleaned_wp:
                                                active_target = cleaned_wp
                                        retry_yt_profile = True
                                    else:
                                        yt_stream_blocked = True
                                    break
                                continue

                        duration = (
                            _extract_entry_duration_seconds(cur_entry, chosen_fmt)
                            or int(norm.get("duration") or 0)
                            or int((spotify_refined_meta or {}).get("duration") or 0)
                        )
                        webpage_url = cur_entry.get("webpage_url") or cur_entry.get("url") or raw_url
                        thumb = cur_entry.get("thumbnail") or norm.get("image")
                        ext_title = cur_entry.get("title") or title
                        ext_uploader = cur_entry.get("uploader") or cur_entry.get("channel") or artist
                        user_agent = http_headers.get("User-Agent") or "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
                        chosen_protocol = str((chosen_fmt.get("protocol") if chosen_fmt else None) or cur_entry.get("protocol") or "")
                        source_platform = (
                            "SoundCloud"
                            if ("soundcloud.com" in str(webpage_url).lower() or "sndcdn.com" in str(stream_url).lower() or "soundcloud.cloud" in str(stream_url).lower())
                            else "YouTube"
                        )
                        is_live_flag = bool(cur_entry.get("is_live") or cur_entry.get("live_status") == "is_live")

                        result_meta = {
                            "stream_url": stream_url,
                            "title": title if title and "직접 등록" not in title else ext_title,
                            "stream_title": ext_title,
                            "artist": artist if artist != "아티스트 미지정" else ext_uploader,
                            "duration": duration,
                            "is_live": is_live_flag,
                            "webpage_url": webpage_url,
                            "image": thumb,
                            "http_headers": http_headers,
                            "user_agent": user_agent,
                            "yt_clients": list(prof_out.get("clients") or []),
                            "proxy": proxy_str,
                            "protocol": chosen_protocol,
                            "source_platform": source_platform,
                            "force_ipv4": use_ipv4_for_target,
                            "spotify_refined": bool(target in spotify_refined_targets),
                            "_from_cache": False,
                        }
                        _put_cached_voice_stream(cache_key, result_meta)
                        return result_meta, None

                    if retry_yt_profile:
                        continue
                    break
                except Exception as e:
                    last_err = str(e)
                    if is_yt and is_ytdlp_bot_check_error(e):
                        yt_bot_blocked = True
                    break

        if yt_bot_blocked:
            return None, format_ytdlp_bot_check_guidance()
        if yt_stream_blocked and any(code in str(last_err or "") for code in ("403", "401", "429")):
            return (
                None,
                f"유튜브 스트림 접근이 차단되었습니다 ({last_err}). 서버 IP 차단일 수 있어 cookies.txt 또는 YTDLP_COOKIES_FILE 설정을 권장합니다.",
            )
        return None, f"오디오 스트림을 추출하지 못했습니다. ({last_err or '검색 결과 없음'})"
    finally:
        if own_ev is not None:
            own_ev.set()
            with _VOICE_STREAM_CACHE_LOCK:
                if _VOICE_STREAM_INFLIGHT.get(cache_key) is own_ev:
                    _VOICE_STREAM_INFLIGHT.pop(cache_key, None)


async def resolve_voice_stream(
    track: dict,
    *,
    bypass_cache: bool = False,
    exclude_yt_clients: Optional[Sequence[str]] = None,
    prefer_fallback_source: bool = False,
    verify_stream: Optional[bool] = None,
    force_ipv4: bool = False,
) -> tuple[dict | None, str | None]:
    return await asyncio.to_thread(
        resolve_voice_stream_sync,
        track,
        bypass_cache=bypass_cache,
        exclude_yt_clients=exclude_yt_clients,
        prefer_fallback_source=prefer_fallback_source,
        verify_stream=verify_stream,
        force_ipv4=force_ipv4,
    )



# ==========================================
# 6. 공통 자동완성 함수 (인메모리 캐시 기반으로 0ms 즉시 응답하여 타임아웃 완벽 해결)
# ==========================================
async def date_autocomplete(interaction: discord.Interaction, current: str) -> list[app_commands.Choice[str]]:
    today_str = get_today_str()
    cur_val = (current or "").strip()[:100]
    if not cur_val:
        return [app_commands.Choice(name=f"예시: {today_str} (오늘 날짜)", value=today_str)]
    if re.match(r"^\d{4}-\d{2}-\d{2}$", cur_val):
        try:
            _, dday_text = get_dday_info(cur_val)
            return [app_commands.Choice(name=f"{cur_val} 👉 남은 기간 미리보기: {dday_text}"[:100], value=cur_val)]
        except ValueError:
            return [app_commands.Choice(name="❌ 존재하지 않는 날짜입니다", value=cur_val)]
    return [app_commands.Choice(name=f"{cur_val[:60]} (YYYY-MM-DD 형식으로 끝까지 입력해 주세요)"[:100], value=cur_val)]


async def proseka_char_autocomplete(interaction: discord.Interaction, current: str) -> list[app_commands.Choice[str]]:
    choices = [app_commands.Choice(name="해제 (캐릭터 픽업 안 함)", value="NONE")]
    for _cid, info in CHARACTER_MAP.items():
        label = f"{info['name']} ({info['unit']})"
        if not current or current in label:
            choices.append(app_commands.Choice(name=label[:100], value=info["name"][:100]))
    return choices[:25]


async def oshi_char_autocomplete(interaction: discord.Interaction, current: str) -> list[app_commands.Choice[str]]:
    choices = []
    for _cid, info in CHARACTER_MAP.items():
        label = f"{info['name']} ({info['unit']})"
        if not current or current in label:
            choices.append(app_commands.Choice(name=label[:100], value=info["name"][:100]))
    return choices[:25]


async def owned_card_autocomplete(interaction: discord.Interaction, current: str) -> list[app_commands.Choice[str]]:
    data = get_cached_data_ro()
    u_key = str(interaction.user.id)
    user_cards_dict = safe_get_dict(data, "gacha_users", GLOBAL_GACHA_BUCKET, u_key, "cards")
    cards = []
    seen = set()
    for cid_key, c in user_cards_dict.items():
        if not isinstance(c, dict):
            continue
        raw_id = c.get("id") if c.get("id") is not None else cid_key
        cid_str = str(raw_id).strip()
        if not cid_str or cid_str in seen:
            continue
        seen.add(cid_str)
        cards.append((cid_str, c))

    cmd_name = getattr(getattr(interaction, "command", None), "name", "") or ""
    if cmd_name == "마스터랭크":
        cards.sort(key=lambda pair: (
            -_safe_card_int(pair[1].get("master_rank"), 0),
            -_safe_card_int(pair[1].get("star_num") if pair[1].get("star_num") is not None else pair[1].get("rarity"), 1),
            -int(_safe_card_int(pair[1].get("count"), 1) >= 2),
            _safe_card_int(pair[1].get("char_id"), 99),
        ))
    else:
        cards.sort(key=lambda pair: (
            -_safe_card_int(pair[1].get("star_num") if pair[1].get("star_num") is not None else pair[1].get("rarity"), 1),
            -int(bool(pair[1].get("is_limited", False))),
            _safe_card_int(pair[1].get("char_id"), 99),
        ))

    choices = []
    cur_low = (current or "").lower()
    for cid_str, c in cards:
        cnt = _safe_card_int(c.get("count"), 1)
        mr = _safe_card_int(c.get("master_rank"), 0)
        lock_suffix = " · 🔒" if c.get("locked", False) else ""
        mr_suffix = f" · MR.{mr}" if (cmd_name == "마스터랭크" or mr > 0) else ""
        r_short = get_card_rarity_short_label(c)
        label = f"{r_short} {c.get('char_name') or '캐릭터'} [{c.get('prefix') or '카드'}] ({cnt}장{mr_suffix}{lock_suffix})"[:100]
        if not cur_low or cur_low in label.lower() or cur_low == cid_str.lower():
            choices.append(app_commands.Choice(name=label, value=cid_str[:100]))
        if len(choices) >= 25:
            break
    return choices


async def target_user_card_autocomplete(interaction: discord.Interaction, current: str) -> list[app_commands.Choice[str]]:
    """/카드교환 명령어에서 선택한 '상대유저'가 보유한 카드 목록을 실시간 자동완성"""
    target_user = getattr(interaction.namespace, "상대유저", None)
    if not target_user:
        return [app_commands.Choice(name="먼저 '상대유저' 옵션을 선택해 주세요!", value="NONE")]

    target_id = getattr(target_user, "id", None)
    if not target_id:
        return [app_commands.Choice(name="올바른 상대 유저를 먼저 선택해 주세요", value="NONE")]

    data = get_cached_data_ro()
    t_key = str(target_id)
    target_cards_dict = safe_get_dict(data, "gacha_users", GLOBAL_GACHA_BUCKET, t_key, "cards")
    cards = []
    seen = set()
    for cid_key, c in target_cards_dict.items():
        if not isinstance(c, dict):
            continue
        raw_id = c.get("id") if c.get("id") is not None else cid_key
        cid_str = str(raw_id).strip()
        if not cid_str or cid_str in seen:
            continue
        seen.add(cid_str)
        cards.append((cid_str, c))
    cards.sort(key=lambda pair: (-pair[1].get("star_num", 1), -int(pair[1].get("is_limited", False)), pair[1].get("char_id", 99)))

    choices = []
    cur_low = (current or "").lower()
    for cid_str, c in cards:
        cnt = c.get("count", 1)
        lock_suffix = " · 🔒" if c.get("locked", False) else ""
        r_short = get_card_rarity_short_label(c)
        label = f"{r_short} {c.get('char_name', '')} [{c.get('prefix', '')}] ({cnt}장{lock_suffix})"[:100]
        if not cur_low or cur_low in label.lower() or cur_low == cid_str.lower():
            choices.append(app_commands.Choice(name=label, value=cid_str[:100]))
        if len(choices) >= 25:
            break
    return choices


async def secret_dday_name_autocomplete(interaction: discord.Interaction, current: str) -> list[app_commands.Choice[str]]:
    data = get_cached_data_ro()
    u_key = str(interaction.user.id)
    s_ddays = safe_get_dict(data, "user_profiles", u_key, "secret_ddays")
    choices = []
    for name, info in s_ddays.items():
        if not isinstance(info, dict):
            continue
        name_str = str(name)
        label = f"{name_str} ({info.get('date', '-')})"[:100]
        if not current or current.lower() in label.lower():
            choices.append(app_commands.Choice(name=label, value=name_str[:100]))
    return choices[:25]


def is_schedule_in_guild(sched: dict, guild) -> bool:
    """음악 알림 타이머가 현재 서버 소속인지 판별 (guild_id 저장값 우선, 구버전 데이터는 채널 소속으로 판별)"""
    if not isinstance(sched, dict) or guild is None:
        return False
    g_id = sched.get("guild_id")
    if g_id:
        return str(g_id) == str(guild.id)
    try:
        return guild.get_channel(int(sched.get("channel_id") or 0)) is not None
    except (TypeError, ValueError):
        return False


async def music_schedule_autocomplete(interaction: discord.Interaction, current: str) -> list[app_commands.Choice[str]]:
    data = get_cached_data_ro()
    schedules = [s for s in data.get("music_schedules", []) if is_schedule_in_guild(s, interaction.guild)]
    choices = []
    for idx, s in enumerate(sorted(schedules, key=lambda x: x.get("time", ""))):
        raw_sid = s.get("id")
        s_id = str(raw_sid if raw_sid is not None else idx)[:100]
        label = f"[{s.get('time', '-')}] {s.get('name', '알림')} (장르: {s.get('genre') or '자동'})"[:100]
        if not current or current.lower() in label.lower():
            choices.append(app_commands.Choice(name=label, value=s_id))
    return choices[:25]


# ==========================================
# 7. 초정밀 실시간 날씨 & 미세먼지 엔진 (Open-Meteo KMA/ECMWF + Air Quality)
# ==========================================
KOREA_CITY_COORDS = {
    "서울": (37.5665, 126.9780, "서울특별시"),
    "강남": (37.4979, 127.0276, "서울 강남구"),
    "홍대": (37.5563, 126.9220, "서울 마포구 홍대"),
    "잠실": (37.5133, 127.1001, "서울 송파구 잠실"),
    "여의도": (37.5216, 126.9242, "서울 영등포구 여의도"),
    "인천": (37.4563, 126.7052, "인천광역시"),
    "부평": (37.5070, 126.7219, "인천 부평구"),
    "송도": (37.3889, 126.6430, "인천 연수구 송도"),
    "수원": (37.2636, 127.0286, "경기도 수원시"),
    "성남": (37.4200, 127.1267, "경기도 성남시"),
    "분당": (37.3827, 127.1189, "경기도 성남시 분당구"),
    "판교": (37.3948, 127.1112, "경기도 성남시 판교"),
    "고양": (37.6584, 126.8320, "경기도 고양시"),
    "일산": (37.6744, 126.7702, "경기도 고양시 일산"),
    "용인": (37.2411, 127.1776, "경기도 용인시"),
    "부천": (37.5034, 126.7660, "경기도 부천시"),
    "안산": (37.3219, 126.8309, "경기도 안산시"),
    "안양": (37.3943, 126.9568, "경기도 안양시"),
    "남양주": (37.6360, 127.2165, "경기도 남양주시"),
    "화성": (37.1995, 126.8313, "경기도 화성시"),
    "동탄": (37.2006, 127.0719, "경기도 화성시 동탄"),
    "평택": (36.9921, 127.1129, "경기도 평택시"),
    "의정부": (37.7381, 127.0337, "경기도 의정부시"),
    "시흥": (37.3800, 126.8030, "경기도 시흥시"),
    "파주": (37.7599, 126.7802, "경기도 파주시"),
    "김포": (37.6152, 126.7156, "경기도 김포시"),
    "광명": (37.4785, 126.8646, "경기도 광명시"),
    "하남": (37.5393, 127.2149, "경기도 하남시"),
    "구리": (37.5943, 127.1296, "경기도 구리시"),
    "이천": (37.2720, 127.4350, "경기도 이천시"),
    "양주": (37.7853, 127.0458, "경기도 양주시"),
    "오산": (37.1499, 127.0771, "경기도 오산시"),
    "부산": (35.1796, 129.0756, "부산광역시"),
    "해운대": (35.1631, 129.1636, "부산 해운대구"),
    "서면": (35.1578, 129.0600, "부산 부산진구 서면"),
    "대구": (35.8714, 128.6014, "대구광역시"),
    "동성로": (35.8691, 128.5954, "대구 중구 동성로"),
    "대전": (36.3504, 127.3845, "대전광역시"),
    "둔산": (36.3519, 127.3782, "대전 서구 둔산동"),
    "광주": (35.1595, 126.8526, "광주광역시"),
    "울산": (35.5384, 129.3114, "울산광역시"),
    "세종": (36.4800, 127.2890, "세종특별자치시"),
    "제주": (33.4996, 126.5312, "제주특별자치도 제주시"),
    "서귀포": (33.2541, 126.5601, "제주특별자치도 서귀포시"),
    "춘천": (37.8813, 127.7298, "강원특별자치도 춘천시"),
    "원주": (37.3422, 127.9202, "강원특별자치도 원주시"),
    "강릉": (37.7519, 128.8761, "강원특별자치도 강릉시"),
    "속초": (38.2070, 128.5918, "강원특별자치도 속초시"),
    "청주": (36.6424, 127.4890, "충청북도 청주시"),
    "충주": (36.9910, 127.9259, "충청북도 충주시"),
    "제천": (37.1326, 128.1910, "충청북도 제천시"),
    "천안": (36.8151, 127.1139, "충청남도 천안시"),
    "아산": (36.7898, 127.0018, "충청남도 아산시"),
    "서산": (36.7845, 126.4503, "충청남도 서산시"),
    "당진": (36.8936, 126.6283, "충청남도 당진시"),
    "공주": (36.4465, 127.1189, "충청남도 공주시"),
    "전주": (35.8242, 127.1480, "전북특별자치도 전주시"),
    "군산": (35.9677, 126.7366, "전북특별자치도 군산시"),
    "익산": (35.9483, 126.9576, "전북특별자치도 익산시"),
    "목포": (34.8118, 126.3922, "전라남도 목포시"),
    "여수": (34.7604, 127.6622, "전라남도 여수시"),
    "순천": (34.9506, 127.4872, "전라남도 순천시"),
    "광양": (34.9407, 127.6959, "전라남도 광양시"),
    "포항": (36.0190, 129.3435, "경상북도 포항시"),
    "구미": (36.1195, 128.3446, "경상북도 구미시"),
    "경주": (35.8562, 129.2247, "경상북도 경주시"),
    "안동": (36.5684, 128.7294, "경상북도 안동시"),
    " 경산": (35.8251, 128.7414, "경상북도 경산시"),
    "경산": (35.8251, 128.7414, "경상북도 경산시"),
    "창원": (35.2280, 128.6811, "경상남도 창원시"),
    "김해": (35.2285, 128.8894, "경상남도 김해시"),
    "진주": (35.1800, 128.1076, "경상남도 진주시"),
    "양산": (35.3350, 129.0372, "경상남도 양산시"),
    "거제": (34.8806, 128.6211, "경상남도 거제시"),
    "통영": (34.8544, 128.4332, "경상남도 통영시"),
    "도쿄": (35.6762, 139.6503, "일본 도쿄(시부야)"),
    "오사카": (34.6937, 135.5023, "일본 오사카"),
    "후쿠오카": (33.5902, 130.4017, "일본 후쿠오카"),
    "삿포로": (43.0618, 141.3545, "일본 삿포로"),
}

WMO_WEATHER_MAP = {
    0: ("☀️ 맑음 (쾌청)", "☀️"),
    1: ("🌤️ 대체로 맑음", "🌤️"),
    2: ("⛅ 구름 조금", "⛅"),
    3: ("☁️ 흐림", "☁️"),
    45: ("🌫️ 안개", "🌫️"),
    48: ("🌫️ 짙은 서리 안개", "🌫️"),
    51: ("🌦️ 가벼운 이슬비", "🌦️"),
    53: ("🌦️ 이슬비", "🌦️"),
    55: ("🌧️ 강한 이슬비", "🌧️"),
    61: ("🌧️ 약한 비", "🌧️"),
    63: ("🌧️ 보통 비", "🌧️"),
    65: ("⛈️ 강한 폭우", "⛈️"),
    66: ("🌨️ 진눈깨비", "🌨️"),
    67: ("🌨️ 강한 진눈깨비", "🌨️"),
    71: ("❄️ 약한 눈", "❄️"),
    73: ("❄️ 보통 눈", "❄️"),
    75: ("☃️ 강한 폭설", "☃️"),
    77: ("❄️ 싸락눈", "❄️"),
    80: ("🌦️ 약한 소나기", "🌦️"),
    81: ("🌧️ 소나기", "🌧️"),
    82: ("⛈️ 강한 소나기", "⛈️"),
    85: ("🌨️ 약한 눈소나기", "🌨️"),
    86: ("☃️ 강한 눈소나기", "☃️"),
    95: ("⛈️ 천둥번개 동반 비", "⛈️"),
    96: ("⛈️ 우박 동반 뇌우", "⛈️"),
    99: ("⛈️ 강한 우박 뇌우", "⛈️"),
}


def _grade_pm10(val: float | None) -> str:
    if val is None:
        return "측정중"
    v = round(val)
    if v <= 30:
        return f"🟢 좋음 ({v}㎍/㎥)"
    elif v <= 80:
        return f"🟡 보통 ({v}㎍/㎥)"
    elif v <= 150:
        return f"🟠 나쁨 ({v}㎍/㎥)"
    return f"🔴 매우나쁨 ({v}㎍/㎥)"


def _grade_pm25(val: float | None) -> str:
    if val is None:
        return "측정중"
    v = round(val)
    if v <= 15:
        return f"🟢 좋음 ({v}㎍/㎥)"
    elif v <= 35:
        return f"🟡 보통 ({v}㎍/㎥)"
    elif v <= 75:
        return f"🟠 나쁨 ({v}㎍/㎥)"
    return f"🔴 매우나쁨 ({v}㎍/㎥)"


def fetch_accurate_weather_sync(location_query: str = "서울") -> tuple[dict | None, str | None]:
    """
    Open-Meteo 고정밀 기상청(KMA)/ECMWF 모델 + 대기질 API를 결합하여 실시간 기온, 체감온도,
    강수확률, 시간대별 예보, 미세먼지(PM10/PM2.5), 생활 지수를 정확하게 반환합니다.
    """
    q = (location_query or "서울").strip()
    lat, lon, resolved_name = None, None, None

    # 1. 내장 정밀 좌표 사전 우선 매칭
    clean_q = re.sub(r"(특별시|광역시|특별자치시|특별자치도|시|군|구|동|읍|면)$", "", q).strip()
    if q in KOREA_CITY_COORDS:
        lat, lon, resolved_name = KOREA_CITY_COORDS[q]
    elif clean_q in KOREA_CITY_COORDS:
        lat, lon, resolved_name = KOREA_CITY_COORDS[clean_q]
    else:
        for k, v in KOREA_CITY_COORDS.items():
            if k in q or q in v[2]:
                lat, lon, resolved_name = v
                break

    # 2. 사전에 없는 지역은 Open-Meteo Geocoding API 실시간 조회
    if lat is None or lon is None:
        geo_res = requests.get(
            "https://geocoding-api.open-meteo.com/v1/search",
            params={"name": q, "count": 3, "language": "ko", "format": "json"},
            timeout=5
        )
        if geo_res.status_code == 200:
            geo_json = geo_res.json()
            results = geo_json.get("results") or []
            if results:
                best = results[0]
                lat = best.get("latitude")
                lon = best.get("longitude")
                admin1 = best.get("admin1", "")
                name_str = best.get("name", q)
                country = best.get("country", "")
                resolved_name = f"{country} {admin1} {name_str}".strip()

    if lat is None or lon is None:
        return None, f"`{q}` 지역의 위치 좌표를 찾을 수 없습니다. (예: `서울`, `부산`, `강남`, `수원`, `제주`, `도쿄` 등으로 입력해 주세요.)"

    # 3. Open-Meteo 실시간 기상 및 시간별/일별 예보 조회
    weather_params = {
        "latitude": lat,
        "longitude": lon,
        "current": "temperature_2m,relative_humidity_2m,apparent_temperature,precipitation,weather_code,wind_speed_10m,surface_pressure",
        "hourly": "temperature_2m,precipitation_probability,weather_code",
        "daily": "weather_code,temperature_2m_max,temperature_2m_min,precipitation_probability_max,uv_index_max,sunrise,sunset",
        "timezone": "Asia/Seoul",
        "forecast_days": 3
    }
    w_res = requests.get("https://api.open-meteo.com/v1/forecast", params=weather_params, timeout=6)
    if w_res.status_code != 200:
        return None, "기상 서버로부터 데이터를 불러오지 못했습니다. 잠시 후 다시 시도해 주세요."

    w_data = w_res.json()
    curr = w_data.get("current", {})
    daily = w_data.get("daily", {})
    hourly = w_data.get("hourly", {})

    # 4. Open-Meteo 실시간 대기질(미세먼지/초미세먼지) 조회
    pm10_val, pm25_val = None, None
    try:
        aq_res = requests.get(
            "https://air-quality-api.open-meteo.com/v1/air-quality",
            params={"latitude": lat, "longitude": lon, "current": "pm10,pm2_5", "timezone": "Asia/Seoul"},
            timeout=4
        )
        if aq_res.status_code == 200:
            aq_curr = aq_res.json().get("current", {})
            pm10_val = aq_curr.get("pm10")
            pm25_val = aq_curr.get("pm2_5")
    except Exception:
        pass

    w_code = curr.get("weather_code", 0)
    w_desc, w_emoji = WMO_WEATHER_MAP.get(w_code, ("🌤️ 맑음/구름", "🌤️"))
    temp = curr.get("temperature_2m", 0.0)
    feels_like = curr.get("apparent_temperature", temp)
    humidity = curr.get("relative_humidity_2m", 0)
    precip = curr.get("precipitation", 0.0)
    wind = curr.get("wind_speed_10m", 0.0)
    pressure = curr.get("surface_pressure", 1013.0)

    # 일별 최저/최고 및 강수확률
    d_min = (daily.get("temperature_2m_min") or [temp])[0]
    d_max = (daily.get("temperature_2m_max") or [temp])[0]
    d_pop = (daily.get("precipitation_probability_max") or [0])[0]
    d_uv = (daily.get("uv_index_max") or [0.0])[0]
    sunrise_raw = (daily.get("sunrise") or [""])[0]
    sunset_raw = (daily.get("sunset") or [""])[0]
    sunrise_hm = sunrise_raw.split("T")[1] if "T" in sunrise_raw else "-"
    sunset_hm = sunset_raw.split("T")[1] if "T" in sunset_raw else "-"

    # 내일 예보
    tmr_min = (daily.get("temperature_2m_min") or [0, d_min])[1] if len(daily.get("temperature_2m_min", [])) > 1 else d_min
    tmr_max = (daily.get("temperature_2m_max") or [0, d_max])[1] if len(daily.get("temperature_2m_max", [])) > 1 else d_max
    tmr_pop = (daily.get("precipitation_probability_max") or [0, 0])[1] if len(daily.get("precipitation_probability_max", [])) > 1 else 0
    tmr_code = (daily.get("weather_code") or [0, 0])[1] if len(daily.get("weather_code", [])) > 1 else 0
    tmr_desc, _ = WMO_WEATHER_MAP.get(tmr_code, ("🌤️ 맑음", "🌤️"))

    # 향후 12시간(3시간 간격 4포인트) 시간별 예보 추출
    now_hour_prefix = datetime.datetime.now(KST).strftime("%Y-%m-%dT%H:")
    h_times = hourly.get("time") or []
    h_temps = hourly.get("temperature_2m") or []
    h_pops = hourly.get("precipitation_probability") or []
    h_codes = hourly.get("weather_code") or []

    start_idx = 0
    for idx, t_str in enumerate(h_times):
        if t_str.startswith(now_hour_prefix[:13]):
            start_idx = idx
            break

    hourly_forecast = []
    for offset in (2, 5, 8, 11):
        target_i = start_idx + offset
        if target_i < len(h_times):
            t_label = h_times[target_i].split("T")[1][:5] if "T" in h_times[target_i] else h_times[target_i]
            _, h_emo = WMO_WEATHER_MAP.get(h_codes[target_i], ("", "🌤️"))
            hourly_forecast.append({
                "time": t_label,
                "emoji": h_emo,
                "temp": h_temps[target_i],
                "pop": h_pops[target_i] if target_i < len(h_pops) else 0
            })

    # 스마트 생활 조언 생성
    if precip > 0 or w_code >= 51 or d_pop >= 60:
        umbrella_tip = "☔ **우산 필수!** 비/눈 소식이나 높은 강수확률이 예보되어 있습니다."
    elif d_pop >= 30:
        umbrella_tip = "🌂 **접이식 우산 권장:** 갑작스러운 소나기 가능성이 조금 있습니다."
    else:
        umbrella_tip = "☀️ **우산 불필요:** 강수 확률이 낮아 쾌적한 외출이 가능합니다."

    if feels_like >= 28:
        outfit_tip = "👕 반팔, 얇은 셔츠, 반바지 (무더위 수분 섭취 유의)"
    elif feels_like >= 23:
        outfit_tip = "👚 반팔, 얇은 긴팔, 가벼운 면바지"
    elif feels_like >= 17:
        outfit_tip = "🧥 얇은 가디건, 맨투맨, 후드티, 긴바지"
    elif feels_like >= 11:
        outfit_tip = "🧥 자켓, 트렌치코트, 니트, 청바지 (일교차 주의)"
    elif feels_like >= 5:
        outfit_tip = "🧣 울 코트, 경량 패딩, 히트텍, 기모 의류"
    else:
        outfit_tip = "🧤 두꺼운 롱패딩, 목도리, 장갑, 방한용품 필수"

    return {
        "location": resolved_name or q,
        "lat": round(lat, 4),
        "lon": round(lon, 4),
        "weather_desc": w_desc,
        "weather_emoji": w_emoji,
        "temp": temp,
        "feels_like": feels_like,
        "humidity": humidity,
        "precip": precip,
        "wind": wind,
        "pressure": pressure,
        "min_temp": d_min,
        "max_temp": d_max,
        "pop_max": d_pop,
        "uv_max": d_uv,
        "sunrise": sunrise_hm,
        "sunset": sunset_hm,
        "pm10_grade": _grade_pm10(pm10_val),
        "pm25_grade": _grade_pm25(pm25_val),
        "hourly": hourly_forecast,
        "tmr_desc": tmr_desc,
        "tmr_min": tmr_min,
        "tmr_max": tmr_max,
        "tmr_pop": tmr_pop,
        "umbrella_tip": umbrella_tip,
        "outfit_tip": outfit_tip,
    }, None


# ==========================================
# 8. 한국어 끝말잇기 & 두음법칙(Dueum-beopchik) 엔진
# ==========================================
DUEUM_MAP = {
    "녀": "여", "뇨": "요", "뉴": "유", "니": "이",
    "랴": "야", "려": "여", "례": "예", "료": "요", "류": "유", "리": "이",
    "라": "나", "래": "내", "로": "노", "뢰": "뇌", "루": "누", "르": "느",
}


def get_dueum_chars(last_char: str) -> list[str]:
    """끝 글자에 대해 표준 두음법칙이 적용된 허용 첫 글자 리스트를 반환합니다."""
    if not last_char:
        return []
    res = [last_char]
    if last_char in DUEUM_MAP:
        alt = DUEUM_MAP[last_char]
        if alt not in res:
            res.append(alt)
    return res


WORD_CHAIN_DICT = [
    "가방", "가수", "가을", "가족", "가지", "간식", "갈비", "감동", "감자", "강아지", "개구리", "거울", "거북이", "건물", "게임",
    "겨울", "결과", "결혼", "경찰", "계절", "계란", "고양이", "고구마", "고래", "고속도로", "공기", "공책", "공항", "과일", "과자",
    "과학", "관객", "광장", "교실", "교육", "구름", "구두", "국가", "국수", "군인", "귀걸이", "귤나무", "그림", "극장", "기차",
    "기억", "기적", "기타", "김밥", "김치", "꽃다발", "꿀벌", "꿈나라", "나비", "나무", "나라", "나침반", "낚시", "날씨", "남자",
    "낭만", "냉장고", "노래", "노트북", "녹차", "농구", "눈사람", "뉴스", "늑대", "다람쥐", "다리", "단어", "달력", "달빛", "닭고기",
    "당근", "대나무", "대학생", "도서관", "도시", "도토리", "독서", "동물원", "동전", "두부", "드라마", "등산", "딸기", "떡볶이",
    "라디오", "라면", "레몬", "로봇", "리듬", "마음", "마법", "마이크", "만화", "말투", "망원경", "매미", "머리", "메아리", "멜로디",
    "모자", "목소리", "무지개", "무대", "문구", "물고기", "미래", "미술", "미소", "바다", "바람", "바나나", "박물관", "반지", "발걸음",
    "밤하늘", "방학", "배낭", "백조", "버스", "번개", "별자리", "별빛", "병원", "보석", "보컬", "봄날", "부채", "비행기", "비누",
    "비밀", "비타민", "사과", "사자", "사진", "산책", "삼겹살", "상자", "새벽", "색깔", "생일", "선물", "선생님", "설탕", "섬유",
    "성공", "세카이", "세상", "소풍", "소나무", "소설", "손목시계", "수박", "수영장", "숟가락", "숲속", "스케치북", "스마트폰", "승리",
    "시간", "시계", "시장", "시험", "식당", "신발", "신호등", "실력", "심장", "아침", "아이스크림", "악기", "안경", "알람", "야구",
    "약속", "양말", "어깨", "어린이", "얼음", "엉덩이", "엘리베이터", "여름", "여행", "역사", "연필", "연주", "열쇠", "영화", "예술",
    "오늘", "오렌지", "오케스트라", "온도", "옷장", "우산", "우주", "우유", "운동장", "운명", "웃음", "원숭이", "유리", "유성", "유치원",
    "음악", "음료수", "의자", "이불", "이야기", "이어폰", "인형", "일요일", "일기장", "잎사귀", "자전거", "자동차", "자유", "잠자리",
    "장미", "장난감", "재능", "저녁", "전철", "전화기", "점심", "정원", "제비", "종이", "주머니", "주말", "지구", "지우개", "지하철",
    "진주", "질문", "집중", "창문", "책상", "천사", "철도", "청소", "초콜릿", "촛불", "추억", "축구", "축제", "출석", "춤사위",
    "친구", "침대", "카메라", "카나데", "카페", "칼국수", "캥거루", "컴퓨터", "컵라면", "코끼리", "콘서트", "코스모스", "크리스탈",
    "키보드", "타조", "탁구", "태양", "택시", "텔레비전", "토끼", "토마토", "통기타", "파도", "파란색", "파인애플", "편지", "평화",
    "포도", "포스터", "피아노", "하늘", "학교", "한강", "할머니", "항구", "해바라기", "햄버거", "행복", "향기", "호랑이", "호수",
    "화분", "화요일", "환경", "휴식", "희망", "힘찬", "강릉", "리본", "본능", "능력", "력사", "사랑", "랑데부", "부엌", "일기",
    "기쁨", "쁨이", "미쿠", "쿠키", "키위", "위성", "성악", "악보", "보름달", "달리기", "기차표", "표정", "정류장", "장갑", "갑옷",
    "그릇", "이름", "기름", "고슴도치", "치약", "악어", "어항", "항아리", "듬직", "보물", "물병", "병아리", "통장", "장수",
    "수건", "건포도", "도마", "마차", "차표", "표범", "범선", "선장", "터널", "지갑", "물개", "개미", "미역", "원피스",
    "풍선", "선생", "생물", "울타리", "위인", "인사", "경치", "치마", "마당", "당일", "일손", "건강", "변호사", "사탕",
    "탕수육", "육교", "교문", "문학", "교과서", "서점", "점토", "토요일", "목걸이", "이모", "모기", "기러기", "기둥", "둥지",
    "지붕", "붕어빵", "빵집", "집게", "살구", "구슬", "슬기", "음식", "식초", "초원", "두더지", "옥수수", "물안개", "개울",
    "울림", "보리", "치킨", "판자", "자두", "물감", "감초", "초록", "스타", "타일", "일식", "기운", "운동", "동화", "화가",
    "가면", "국기", "기구", "품질", "질서", "서랍", "터치", "치즈"
]

WORD_CHAIN_SET = set(WORD_CHAIN_DICT)


def is_valid_word_chain_word(word: str) -> bool:
    """단어가 끝말잇기 규칙에 맞는지(사전에 등재된 유효한 2글자 이상 순수 한글 단어인지) 검증합니다."""
    if not word or not isinstance(word, str):
        return False
    w = word.strip()
    if len(w) < 2 or not all("가" <= ch <= "힣" for ch in w):
        return False
    return w in WORD_CHAIN_SET


def pick_bot_word(last_char: str, used_words: set[str]) -> str | None:
    """허용되는 첫 글자(두음법칙 포함)로 시작하는 미사용 단어를 봇 사전에서 선택합니다."""
    valid_starts = get_dueum_chars(last_char)
    candidates = [
        w for w in WORD_CHAIN_DICT
        if w not in used_words and len(w) >= 2 and w[0] in valid_starts
    ]
    if not candidates:
        return None
    return random.choice(candidates)


# ==========================================
# 9. 스마트 자연어 시간 파서 (/알림예약 용)
# ==========================================
def parse_natural_reminder_time(raw_input: str) -> tuple[datetime.datetime | None, str | None]:
    """
    '30분 뒤', '1시간 20분 후', '15:30', '오후 8시', '내일 오전 9시', '2026-12-25 09:00' 등 자연어 시간을
    KST 기준 미래의 datetime 객체와 한국어 설명 문자열로 변환합니다.
    실패 시 (None, 오류 메시지)를 반환합니다.
    """
    now = datetime.datetime.now(KST)
    s = (raw_input or "").strip()
    if not s:
        return None, "시간을 입력해 주세요. (예: `30분 뒤`, `1시간 후`, `15:30`, `오후 8시`)"

    if re.search(r"(?:^|\s)-\s*\d+", s):
        return None, "음수 시간은 입력할 수 없습니다. 현재 시각 이후로 입력해 주세요."

    day_offset_map = {"오늘": 0, "내일": 1, "모레": 2}

    # 1. YYYY-MM-DD HH:MM 형식
    m_full = re.fullmatch(r"(\d{4})-(\d{1,2})-(\d{1,2})\s+(\d{1,2}):(\d{1,2})", s)
    if m_full:
        try:
            dt = datetime.datetime(
                int(m_full.group(1)), int(m_full.group(2)), int(m_full.group(3)),
                int(m_full.group(4)), int(m_full.group(5)), 0, tzinfo=KST
            )
            if dt <= now:
                return None, "이미 지난 시각입니다. 현재 시각 이후로 입력해 주세요."
            return dt, dt.strftime("%Y-%m-%d %H:%M KST")
        except ValueError:
            return None, "올바르지 않은 날짜/시간 형식입니다."

    # 2. [오늘/내일/모레] HH:MM 24시간제 형식 (예: 15:30, 내일 09:00)
    m_hm = re.fullmatch(r"(?:(오늘|내일|모레)\s+)?(\d{1,2}):(\d{1,2})", s)
    if m_hm:
        day_kw = m_hm.group(1)
        hh, mm = int(m_hm.group(2)), int(m_hm.group(3))
        if not (0 <= hh <= 23 and 0 <= mm <= 59):
            return None, "올바르지 않은 시각입니다. 시(0~23)와 분(0~59)을 확인해 주세요. (예: `15:30`)"
        dt = now.replace(hour=hh, minute=mm, second=0, microsecond=0)
        if day_kw is not None:
            dt += datetime.timedelta(days=day_offset_map[day_kw])
            if dt <= now:
                return None, "이미 지난 시각입니다. 현재 시각 이후로 입력해 주세요."
        elif dt <= now:
            dt += datetime.timedelta(days=1)
        return dt, dt.strftime("%Y-%m-%d %H:%M KST")

    # 3. [오늘/내일/모레] [오전/오후] N시 [M분] 형식 (예: 오후 8시, 내일 오전 9시 30분)
    m_ampm = re.fullmatch(r"(?:(오늘|내일|모레)\s+)?(오전|오후)?\s*(\d{1,2})\s*시(?:\s*(\d{1,2})\s*분)?", s)
    if m_ampm:
        day_kw = m_ampm.group(1)
        ampm = m_ampm.group(2)
        hh = int(m_ampm.group(3))
        mm = int(m_ampm.group(4) or 0)
        valid_clock = True
        if ampm is not None:
            if not (1 <= hh <= 12):
                valid_clock = False
            elif ampm == "오후" and hh < 12:
                hh += 12
            elif ampm == "오전" and hh == 12:
                hh = 0
        if not (valid_clock and 0 <= hh <= 23 and 0 <= mm <= 59):
            return None, "올바르지 않은 시각입니다. (예: `오후 8시 30분`, `15:30`)"
        dt = now.replace(hour=hh, minute=mm, second=0, microsecond=0)
        if day_kw is not None:
            dt += datetime.timedelta(days=day_offset_map[day_kw])
            if dt <= now:
                return None, "이미 지난 시각입니다. 현재 시각 이후로 입력해 주세요."
        elif dt <= now:
            dt += datetime.timedelta(days=1)
        return dt, dt.strftime("%Y-%m-%d %H:%M KST")

    # 날짜·시각 표현('12월 25일 9시', '오후 15시' 등)이 상대 시간(일/분)으로 오인되는 것을 차단
    if re.search(r"\d+\s*월\s*\d+\s*일", s) or re.search(r"(?:오전|오후)\s*\d+", s) or (re.search(r"\d+\s*시(?!간)", s)):
        return None, "지원하지 않는 날짜/시각 형식입니다. `YYYY-MM-DD HH:MM`, `15:30`, `오후 8시`, 또는 `30분 뒤` 형식으로 입력해 주세요."

    # 4. 상대 시간 (일, 시간/h, 분/m, 초/s)
    total_seconds = 0
    m_days = re.search(r"(\d+)\s*(?:일|d|day)", s, re.IGNORECASE)
    m_hours = re.search(r"(\d+)\s*(?:시간|h|hr|hour)", s, re.IGNORECASE)
    m_mins = re.search(r"(\d+)\s*(?:분|m|min)", s, re.IGNORECASE)
    m_secs = re.search(r"(\d+)\s*(?:초|s|sec)", s, re.IGNORECASE)

    if m_days:
        total_seconds += int(m_days.group(1)) * 86400
    if m_hours:
        total_seconds += int(m_hours.group(1)) * 3600
    if m_mins:
        total_seconds += int(m_mins.group(1)) * 60
    if m_secs:
        total_seconds += int(m_secs.group(1))

    # 숫자만 입력한 경우 분(minute) 단위로 간주
    if total_seconds == 0 and s.isdigit():
        total_seconds = int(s) * 60

    if total_seconds > 0:
        if total_seconds < 10:
            total_seconds = 10
        if total_seconds > 86400 * 365:
            return None, "알림 예약은 최대 1년 이내로만 설정할 수 있습니다."
        dt = now + datetime.timedelta(seconds=total_seconds)
        return dt, dt.strftime("%Y-%m-%d %H:%M:%S KST")

    return None, "시간 형식을 인식하지 못했습니다. (예: `30분 뒤`, `1시간 30분 후`, `15:30`, `오후 8시`)"


# ==========================================
# 28. 이모지 반응 역할 (Reaction Roles) 엔진
# ==========================================
def _is_valid_unicode_emoji(text: str) -> bool:
    """일반 텍스트나 공백이 섞인 문자열을 배제하고 유효한 유니코드 이모지인지 검증합니다."""
    if not text or len(text) > 32:
        return False
    if any(ch.isspace() for ch in text):
        return False
    for ch in text:
        cp = ord(ch)
        if (
            (0xAC00 <= cp <= 0xD7A3)
            or (0x1100 <= cp <= 0x11FF)
            or (0x3130 <= cp <= 0x318F)
            or (0x4E00 <= cp <= 0x9FFF)
            or (0x3040 <= cp <= 0x30FF and cp not in (0x3030, 0x303D))
            or ("A" <= ch <= "Z")
            or ("a" <= ch <= "z")
        ):
            return False
    if "\u20e3" in text:
        keycap_allowed = set("0123456789#*\ufe0f\u20e3")
        return text[0] in "0123456789#*" and all(ch in keycap_allowed for ch in text)
    if any(ord(ch) < 0x80 for ch in text):
        return False
    return any(
        ord(ch) >= 0x1F000
        or (0x203C <= ord(ch) <= 0x3299)
        or ord(ch) in (0x00A9, 0x00AE)
        for ch in text
    )


def parse_emoji_for_reaction(emoji_raw: str, guild: Optional[discord.Guild] = None):
    """
    이모지 입력을 정규화하여 디스코드 add_reaction에 사용할 객체와 (표시용 문자열, 이모지이름, 이모지ID) 튜플을 반환합니다.
    - 커스텀 이모지: <:name:123456> 또는 <a:name:123456> 또는 스노우플레이크 ID 또는 서버 내 :shortcode:
    - 유니코드 이모지: 📢, 🔥, 👍 등
    """
    if not emoji_raw:
        return None, "", None

    raw = str(emoji_raw).strip()

    # 1. 커스텀 이모지 태그: <:name:id> 또는 <a:name:id>
    m_tag = re.match(r"^<(a?):([a-zA-Z0-9_]+):(\d+)>$", raw)
    if m_tag:
        is_animated = bool(m_tag.group(1))
        name = m_tag.group(2)
        eid = int(m_tag.group(3))
        if guild:
            custom_e = discord.utils.get(guild.emojis, id=eid)
            if custom_e:
                return custom_e, f"<{'a' if is_animated else ''}:{name}:{eid}>", eid
        # 길드에 없더라도 PartialEmoji로 반응 추가 가능
        partial_e = discord.PartialEmoji(name=name, id=eid, animated=is_animated)
        return partial_e, f"<{'a' if is_animated else ''}:{name}:{eid}>", eid

    # 2. 숫자만 입력된 경우 (스노우플레이크 이모지 ID)
    if raw.isdigit() and len(raw) >= 15:
        eid = int(raw)
        if guild:
            custom_e = discord.utils.get(guild.emojis, id=eid)
            if custom_e:
                return custom_e, str(custom_e), eid
        partial_e = discord.PartialEmoji(name="emoji", id=eid)
        return partial_e, f"<:emoji:{eid}>", eid

    # 2b. 서버 커스텀 이모지 숏코드: :name:
    m_short = re.match(r"^:([a-zA-Z0-9_]{2,32}):$", raw)
    if m_short:
        if guild:
            custom_e = discord.utils.get(guild.emojis, name=m_short.group(1))
            if custom_e:
                return custom_e, str(custom_e), custom_e.id
        return None, "", None

    # 3. 유니코드 기본 이모지
    clean_unicode = raw.strip()
    if _is_valid_unicode_emoji(clean_unicode):
        return clean_unicode, clean_unicode, None
    return None, "", None


def check_role_assignable(bot_member: discord.Member, target_role: discord.Role) -> tuple[bool, str]:
    """
    봇이 해당 역할을 일반 유저에게 지급/회수할 수 있는지 권한 및 계층(Hierarchy)을 엄격 검증합니다.
    """
    if target_role.is_default():
        return False, "❌ `@everyone` 기본 역할은 반응 역할로 지정할 수 없습니다."

    if target_role.managed:
        return False, f"❌ `{target_role.name}` 역할은 봇 통합/부스터 전용 관리 역할이므로 수동으로 지급할 수 없습니다."

    if not bot_member.guild_permissions.manage_roles:
        return False, "🚨 봇에게 **'역할 관리(Manage Roles)'** 권한이 없습니다. 서버 설정에서 봇에게 역할 관리 권한을 부여해 주세요."

    if target_role >= bot_member.top_role:
        return (
            False,
            f"⚠️ **역할 서열(Hierarchy) 오류:**\n"
            f"지정하려는 `{target_role.name}` 역할이 봇의 최고 역할(`{bot_member.top_role.name}`)보다 높거나 같은 위치에 있습니다.\n"
            f"👉 **해결법:** 서버 설정 → [역할] 메뉴에서 **`{bot_member.top_role.name}`** 역할을 마우스로 끌어올려 `{target_role.name}`보다 위에 배치해 주세요!"
        )

    # 관리자(Administrator) 권한을 가진 위험한 역할 경고
    if target_role.permissions.administrator:
        return (
            False,
            f"⛔ `{target_role.name}` 역할은 **'서버 관리자(Administrator)'** 권한을 보유하고 있어 보안상 반응 역할로 배포할 수 없습니다."
        )

    return True, "OK"


def match_payload_emoji(payload_emoji: Any, target_entry: dict) -> bool:
    """디스코드 raw_reaction 이벤트의 PartialEmoji 또는 reaction.emoji(str/Emoji)와 DB 반응역할 항목이 일치하는지 비교합니다."""
    def _norm_u(val: Any) -> str:
        return str(val or "").strip().replace("\ufe0f", "")

    target_id = target_entry.get("emoji_id")
    target_name = target_entry.get("emoji_name") or target_entry.get("emoji")

    if isinstance(payload_emoji, str):
        if target_id:
            return False
        p_str = _norm_u(payload_emoji)
        t_str = _norm_u(target_name)
        return bool(p_str and t_str and p_str == t_str)

    payload_id = getattr(payload_emoji, "id", None)
    if payload_id or target_id:
        return bool(payload_id and target_id and int(payload_id) == int(target_id))

    # 유니코드 이모지 비교 (변형 선택자 \ufe0f 제거 후 비교)
    p_name = _norm_u(getattr(payload_emoji, "name", None))
    t_name = _norm_u(target_name)
    return bool(p_name and t_name and p_name == t_name)


def get_guild_reaction_roles(data: dict, guild_id: int) -> dict[str, dict]:
    """특정 길드에 등록된 모든 반응역할 메시지 매핑을 반환합니다."""
    rr_map = data.get("reaction_roles", {})
    return {
        mid: cfg for mid, cfg in rr_map.items()
        if int(cfg.get("guild_id", 0)) == int(guild_id)
    }


def save_reaction_role_entry(
    data: dict,
    message_id: int,
    guild_id: int,
    channel_id: int,
    roles: list[dict],
    title: str = "반응 역할 선택",
    description: str = "",
    mode: str = "multiple",
    creator_id: Optional[int] = None,
    trigger_mode: str = "both",
    show_role_list: Optional[bool] = None,
    source_message_id: Optional[int] = None,
):
    """반응역할 메시지 정보를 DB에 안전하게 저장합니다."""
    rr_map = data.setdefault("reaction_roles", {})
    mid_str = str(message_id)
    tm_norm = str(trigger_mode or "both").lower()
    if tm_norm not in ("button", "emoji", "both"):
        tm_norm = "both"
    entry = {
        "guild_id": int(guild_id),
        "channel_id": int(channel_id),
        "title": title or "반응 역할 선택",
        "description": description or "",
        "mode": mode if mode in ("multiple", "unique") else "multiple",
        "trigger_mode": tm_norm,
        "roles": roles,
        "created_at": get_today_str(),
        "creator_id": int(creator_id) if creator_id else None,
    }
    if show_role_list is not None:
        entry["show_role_list"] = bool(show_role_list)
    if source_message_id:
        entry["source_message_id"] = int(source_message_id)
    rr_map[mid_str] = entry
    return rr_map[mid_str]


def remove_reaction_role_entry(data: dict, message_id: int) -> bool:
    """반응역할 등록 정보를 제거합니다."""
    rr_map = data.get("reaction_roles", {})
    mid_str = str(message_id)
    if mid_str in rr_map:
        del rr_map[mid_str]
        return True
    return False


# ==========================================
# 29. 서버 관리자 전용 봇 기능 ON/OFF 제어 엔진 (Guild Feature Toggle Engine)
#     - 기본 OFF인 서버 자동화 6종(임시음성방·SNS링크보정·레이드방어·이모지업스케일·감사로그·환영배너)을 제외한 모든 기능은 기본 ON
#     - 봇 주인(PERM_OWNER) 전용 기능 및 시스템 필수 네비게이션은 절대 비활성화 불가 (항상 ON 보장)
# ==========================================

# 👑 봇 주인 전용 콜백 (서버 관리자가 절대 건드리거나 끌 수 없는 영구 면역 목록)
OWNER_IMMUNE_CALLBACK_NAMES: frozenset[str] = frozenset({
    "_act_owner_sekai_pickup_hub",
    "_sub_owner_sekai_auto",
    "_sub_owner_sekai_normal",
    "_sub_owner_sekai_fes",
    "_sub_owner_sekai_bday",
    "_sub_owner_sekai_select_tickets",
    "_sub_owner_sekai_custom_modal",
    "_sub_owner_sekai_reset",
    "_act_owner_gi_pickup_hub",
    "_sub_owner_gi_auto",
    "_sub_owner_gi_custom_modal",
    "_sub_owner_gi_reset",
    "_act_owner_hsr_pickup_hub",
    "_sub_owner_hsr_auto",
    "_sub_owner_hsr_custom_modal",
    "_sub_owner_hsr_reset",
    "_act_owner_fishing_banner_hub",
    "_sub_owner_fishing_auto",
    "_sub_owner_fishing_all_weather",
    "_sub_owner_fishing_star_up",
    "_sub_owner_fishing_trophy_variant",
    "_sub_owner_fishing_reset",
    "_act_owner_terminal_hub",
    "_sub_owner_term_bind_detailed",
    "_sub_owner_term_bind_summary",
    "_sub_owner_term_unbind",
    "_sub_owner_console_bind",
    "_sub_owner_console_unbind",
    "_act_admin_github_webhook",
    "_sub_owner_github_unbind",
    "_act_owner_backup_sync_hub",
    "_sub_owner_backup_guild",
    "_sub_owner_backup_db",
    "_sub_owner_firebase_sync",
    "_sub_owner_sync_panel",
    "_sub_owner_bot_banner",
    "_sub_owner_supporter_manage",
    "_sub_owner_blacklist_manage",
    "_sub_owner_ops_console",
    "_sub_owner_snapshot_hub",
    "_sub_owner_maintenance_toggle",
    "_act_bot_host_status",
})

# ⚙️ 시스템 코어 네비게이션 콜백 (대시보드 탐색 · 기능 ON/OFF 제어판 · 법적 안내/데이터 삭제는 항상 활성)
SYSTEM_ALWAYS_ON_CALLBACK_NAMES: frozenset[str] = frozenset({
    "_act_admin_feature_toggle",
    "_sub_admin_health_check",
    "_act_open_help",
    "_act_feature_search",
    "_act_home_shortcuts",
    "_act_sponsor",
    "_act_invite",
    "_act_terms_privacy",
    "_act_user_data_delete",
    "_sub_reset_guild_all",
    "_act_admin_chat_archive",
})

# 🔒 기본 OFF 서버 자동화 기능 키 6종 (관리자가 명시적으로 켜기 전까지 기본 OFF 유지)
DEFAULT_OFF_FEATURE_KEYS: frozenset[str] = frozenset({
    "feat_temp_voice",
    "feat_link_fix",
    "feat_raid_def",
    "feat_emoji_upscale",
    "feat_audit_log",
    "feat_welcome",
})

# 🗂️ 모듈 단위 카탈로그 (총 13개 모듈: 12개 기본 ON 모듈 + 1개 기본 OFF 자동화 모듈)
GUILD_FEATURE_MODULES: list[dict] = [
    {
        "key": "mod_general",
        "label": "출석 · D-Day · 생일 · 일정",
        "emoji": "📅",
        "category": "general",
        "default_on": True,
        "desc": "출석체크, 월간 출석달력, 출석 랭킹, D-Day 전광판, 생일 전광판, 프로세카 미래시/실시간 이벤트",
    },
    {
        "key": "mod_music",
        "label": "음악 · 플리 · 무드라디오 · 음성",
        "emoji": "🎵",
        "category": "general",
        "default_on": True,
        "desc": "플레이리스트 스튜디오, 무드 음성 라디오, 지금 음악추천, 애청곡 보관함, 배속/헤드셋, 오디오 진단",
    },
    {
        "key": "mod_community",
        "label": "서버통계 · 파티 · 예약 · 날씨 · 소설",
        "emoji": "📊",
        "category": "general",
        "default_on": True,
        "desc": "실시간 서버통계, 게임 파티모집, 예약 이벤트 RSVP, 실시간 날씨, 협동 릴레이소설, 건의/피드백",
    },
    {
        "key": "mod_sekai",
        "label": "프로세카 가챠 · 라이브 · 의상 · 덱",
        "emoji": "🎤",
        "category": "minigame",
        "default_on": True,
        "desc": "프로세카 뽑기/천장/셀렉트, 세카이 라이브, 마스터 랭크, 3D 의상실, 마이세카이, 보관함/5인 덱, 도감/랭킹",
    },
    {
        "key": "mod_genshin",
        "label": "원신 기원 · 상점 · 보관함 · 파티",
        "emoji": "🌠",
        "category": "minigame",
        "default_on": True,
        "desc": "원신 10회 기원/배너 허브, 신의 궤도, 페이몬 상점, 원신 보관함/4인 파티/프로필, 티바트 도감/랭킹",
    },
    {
        "key": "mod_hsr",
        "label": "스타레일 워프 · 상점 · 보관함 · 편대",
        "emoji": "🚄",
        "category": "minigame",
        "default_on": True,
        "desc": "스타레일 10회 워프/배너 허브, 상시 300회 선택, 스타레일 상점, 보관함/4인 편대/프로필, 아카이브 도감/랭킹",
    },
    {
        "key": "mod_fishing",
        "label": "통합 낚시 · 수족관 · 대회 · 어시장",
        "emoji": "🎣",
        "category": "minigame",
        "default_on": True,
        "desc": "낚시 출조, 낚시대회, 수족관, 상점/강화, 가방/시세/보스레이드, 어류도감/랭킹",
    },
    {
        "key": "mod_life",
        "label": "농장 · 공동농장 · 펫 · 요리 생활",
        "emoji": "🌾",
        "category": "minigame",
        "default_on": True,
        "desc": "생활 통합 대시보드, 개인 농장/파트너 물주기, 서버 공동농장, 6종 펫 육성, 생선 요리/활성 버프",
    },
    {
        "key": "mod_minigame_etc",
        "label": "타인의삶 · 끝말잇기 · 룰렛 · 도감/랭킹",
        "emoji": "🎲",
        "category": "minigame",
        "default_on": True,
        "desc": "타인의 삶, 끝말잇기, 러시안룰렛, 미니 대전, 도감/랭킹 허브",
    },
    {
        "key": "mod_personal_eco",
        "label": "프로필 · 오시 · 칭호 · 송금 · 환전",
        "emoji": "🪪",
        "category": "personal",
        "default_on": True,
        "desc": "프로필 카드, 프로세카 프로필/오시, 칭호/업적, 송금/환전",
    },
    {
        "key": "mod_routine_study",
        "label": "일일루틴 · 주간미션 · 잔디 · 스터디 · 파트너",
        "emoji": "☀️",
        "category": "personal",
        "default_on": True,
        "desc": "오늘의 일일 루틴, 통합 주간 미션, 오늘목표 은하수잔디, 뽀모도로/하드코어 스터디, 개인 알림예약/비밀 D-Day, 파트너",
    },
    {
        "key": "mod_admin_tools",
        "label": "서버 관리 도구 (역할·공지·티켓·청소)",
        "emoji": "🛡️",
        "category": "advanced",
        "default_on": True,
        "desc": "역할버튼/반응역할, 공지발송, 문의티켓, 스레드포럼, 카운트다운, 자동 고정메시지, 메시지청소",
    },
    {
        "key": "mod_admin_auto_off",
        "label": "서버 자동화 6종 (기본 OFF 기능 모음)",
        "emoji": "🔒",
        "category": "advanced",
        "default_on": False,
        "desc": "임시음성방 자동생성, SNS 링크보정, 레이드 비상방어, 커스텀 이모지 업스케일, 실시간 감사로그, 환영/작별 배너",
    },
]

GUILD_FEATURE_MODULE_MAP: dict[str, dict] = {m["key"]: m for m in GUILD_FEATURE_MODULES}

# 🧩 개별 세부 기능 카탈로그 (모듈 소속, 기본 ON/OFF 여부, 연결된 대시보드 콜백 목록)
GUILD_FEATURE_CATALOG: list[dict] = [
    # 1. mod_general (기본 ON)
    {
        "key": "feat_attendance",
        "module": "mod_general",
        "label": "오늘 출석체크",
        "emoji": "📅",
        "default_on": True,
        "callbacks": ["_act_attendance"],
    },
    {
        "key": "feat_att_calendar",
        "module": "mod_general",
        "label": "월간 출석달력",
        "emoji": "🗓️",
        "default_on": True,
        "callbacks": ["_act_att_calendar"],
    },
    {
        "key": "feat_att_ranking",
        "module": "mod_general",
        "label": "출석체크 랭킹",
        "emoji": "🏆",
        "default_on": True,
        "callbacks": ["_act_att_ranking"],
    },
    {
        "key": "feat_dday_board",
        "module": "mod_general",
        "label": "D-Day 전광판 · 보관소",
        "emoji": "📋",
        "default_on": True,
        "callbacks": ["_act_dday_list", "_sub_dday_past"],
    },
    {
        "key": "feat_birthday_board",
        "module": "mod_general",
        "label": "생일 전광판",
        "emoji": "🎂",
        "default_on": True,
        "callbacks": ["_act_birthday_board"],
    },
    {
        "key": "feat_sekai_schedule",
        "module": "mod_general",
        "label": "프로세카 미래시 · 실시간 이벤트",
        "emoji": "🔭",
        "default_on": True,
        "callbacks": ["_act_sekai_schedule_hub", "_sub_sekai_forecast_cal", "_sub_sekai_live_kr", "_sub_sekai_live_jp"],
    },

    # 2. mod_music (기본 ON)
    {
        "key": "feat_playlist_studio",
        "module": "mod_music",
        "label": "플리 스튜디오",
        "emoji": "💿",
        "default_on": True,
        "callbacks": ["_act_playlist_studio"],
    },
    {
        "key": "feat_mood_radio",
        "module": "mod_music",
        "label": "무드 음성 라디오",
        "emoji": "📻",
        "default_on": True,
        "callbacks": ["_act_mood_radio"],
    },
    {
        "key": "feat_music_now",
        "module": "mod_music",
        "label": "지금 음악추천",
        "emoji": "🎧",
        "default_on": True,
        "callbacks": ["_act_music_now"],
    },
    {
        "key": "feat_music_vault",
        "module": "mod_music",
        "label": "내 애청곡 보관함",
        "emoji": "❤️",
        "default_on": True,
        "callbacks": ["_act_music_vault"],
    },
    {
        "key": "feat_music_voice",
        "module": "mod_music",
        "label": "즉석재생 · 리모컨 · 배속 · EQ",
        "emoji": "🎛️",
        "default_on": True,
        "callbacks": [
            "_act_music_voice_hub",
            "_act_music_headset_toggle",
            "_sub_music_speed",
            "_act_music_quick_play",
            "_act_music_remote",
            "_act_music_queue",
            "_sub_music_filter",
            "_act_music_filter_cycle",
        ],
    },
    {
        "key": "feat_audio_test",
        "module": "mod_music",
        "label": "440Hz 오디오 진단",
        "emoji": "🔊",
        "default_on": True,
        "callbacks": ["_act_audio_test"],
    },

    # 3. mod_community (기본 ON)
    {
        "key": "feat_server_stats",
        "module": "mod_community",
        "label": "실시간 서버통계",
        "emoji": "📊",
        "default_on": True,
        "callbacks": ["_act_server_stats"],
    },
    {
        "key": "feat_activity_rank",
        "module": "mod_community",
        "label": "채팅·음성 랭크",
        "emoji": "🏆",
        "default_on": True,
        "callbacks": ["_act_activity_rank"],
    },
    {
        "key": "feat_recruit",
        "module": "mod_community",
        "label": "게임 파티모집",
        "emoji": "🎮",
        "default_on": True,
        "callbacks": ["_act_recruit"],
    },
    {
        "key": "feat_guild_events",
        "module": "mod_community",
        "label": "예약 이벤트 RSVP",
        "emoji": "🗓️",
        "default_on": True,
        "callbacks": ["_act_guild_events"],
    },
    {
        "key": "feat_weather",
        "module": "mod_community",
        "label": "실시간 날씨",
        "emoji": "🌤️",
        "default_on": True,
        "callbacks": ["_act_weather"],
    },
    {
        "key": "feat_relay_novel",
        "module": "mod_community",
        "label": "협동 릴레이소설",
        "emoji": "✍️",
        "default_on": True,
        "callbacks": ["_act_relay_novel_hub", "_sub_relay_start", "_sub_relay_status", "_sub_relay_archive", "_sub_relay_cancel"],
    },
    {
        "key": "feat_suggestion",
        "module": "mod_community",
        "label": "봇 건의 & 피드백",
        "emoji": "📬",
        "default_on": True,
        "callbacks": ["_act_suggestion"],
    },

    # 4. mod_sekai (기본 ON)
    {
        "key": "feat_sekai_pull",
        "module": "mod_sekai",
        "label": "프로세카 뽑기 · 천장 · 셀렉트",
        "emoji": "🌈",
        "default_on": True,
        "callbacks": [
            "_act_sekai_pull_10",
            "_act_sekai_pull_1",
            "_act_sekai_pull_hub",
            "_act_sekai_register",
            "_sub_sekai_ceiling_exchange",
            "_sub_sekai_select_list",
            "_sub_sekai_destiny_reroll",
            "_sub_sekai_reroll_sim",
            "_sub_sekai_bday_free",
        ],
    },
    {
        "key": "feat_sekai_live",
        "module": "mod_sekai",
        "label": "세카이 협동 라이브",
        "emoji": "⚔️",
        "default_on": True,
        "callbacks": ["_act_sekai_live"],
    },
    {
        "key": "feat_sekai_master_rank",
        "module": "mod_sekai",
        "label": "마스터 랭크 & 캐랭 깃발",
        "emoji": "🏆",
        "default_on": True,
        "callbacks": ["_act_sekai_master_rank", "_act_sekai_char_rank"],
    },
    {
        "key": "feat_sekai_wardrobe",
        "module": "mod_sekai",
        "label": "3D 의상실 & 헤어",
        "emoji": "👗",
        "default_on": True,
        "callbacks": ["_act_sekai_wardrobe"],
    },
    {
        "key": "feat_sekai_myroom",
        "module": "mod_sekai",
        "label": "마이세카이 미니룸",
        "emoji": "🏠",
        "default_on": True,
        "callbacks": ["_act_sekai_myroom"],
    },
    {
        "key": "feat_sekai_inv_deck",
        "module": "mod_sekai",
        "label": "프로세카 보관함 · 5인 덱 · 교환",
        "emoji": "🎒",
        "default_on": True,
        "callbacks": [
            "_act_sekai_inv",
            "_act_sekai_dup_convert",
            "_act_sekai_deck_hub",
            "_sub_sekai_deck_view",
            "_sub_sekai_card_enhance",
            "_sub_sekai_card_trade",
            "_sub_sekai_card_gift",
            "_sub_sekai_card_search",
        ],
    },
    {
        "key": "feat_sekai_dex_rank",
        "module": "mod_sekai",
        "label": "프로세카 도감 · 확률표 · 랭킹",
        "emoji": "📖",
        "default_on": True,
        "callbacks": ["_act_sekai_pokedex", "_sub_sekai_rates", "_act_sekai_rank"],
    },

    # 5. mod_genshin (기본 ON)
    {
        "key": "feat_gi_pull",
        "module": "mod_genshin",
        "label": "원신 기원 & 배너 허브",
        "emoji": "🌠",
        "default_on": True,
        "callbacks": ["_act_gi_pull_10", "_act_gi_banner_hub", "_sub_gi_banner_pull"],
    },
    {
        "key": "feat_gi_fate",
        "module": "mod_genshin",
        "label": "원신 신의 궤도",
        "emoji": "🧭",
        "default_on": True,
        "callbacks": ["_act_gi_fate"],
    },
    {
        "key": "feat_gi_shop",
        "module": "mod_genshin",
        "label": "원신 페이몬 상점",
        "emoji": "🧚",
        "default_on": True,
        "callbacks": ["_act_gi_shop"],
    },
    {
        "key": "feat_gi_personal",
        "module": "mod_genshin",
        "label": "원신 보관함 · 4인 파티 · 프로필",
        "emoji": "🎒",
        "default_on": True,
        "callbacks": ["_act_gi_personal_hub", "_act_gi_inv", "_act_gi_party", "_sub_gi_profile", "_sub_gi_profile_edit"],
    },
    {
        "key": "feat_gi_dex_rank",
        "module": "mod_genshin",
        "label": "원신 도감 · 확률표 · 랭킹",
        "emoji": "📖",
        "default_on": True,
        "callbacks": ["_act_gi_pokedex", "_sub_gi_rates", "_act_gi_rank"],
    },

    # 6. mod_hsr (기본 ON)
    {
        "key": "feat_hsr_warp",
        "module": "mod_hsr",
        "label": "스타레일 워프 & 배너 허브",
        "emoji": "🚆",
        "default_on": True,
        "callbacks": ["_act_hsr_warp_10", "_act_hsr_banner_hub", "_sub_hsr_banner_warp"],
    },
    {
        "key": "feat_hsr_300",
        "module": "mod_hsr",
        "label": "스타레일 상시 300회 선택권",
        "emoji": "🎁",
        "default_on": True,
        "callbacks": ["_act_hsr_300"],
    },
    {
        "key": "feat_hsr_shop",
        "module": "mod_hsr",
        "label": "스타레일 상점",
        "emoji": "🛍️",
        "default_on": True,
        "callbacks": ["_act_hsr_shop"],
    },
    {
        "key": "feat_hsr_personal",
        "module": "mod_hsr",
        "label": "스타레일 보관함 · 4인 편대 · 프로필",
        "emoji": "🎒",
        "default_on": True,
        "callbacks": ["_act_hsr_personal_hub", "_act_hsr_inv", "_act_hsr_party", "_sub_hsr_profile", "_sub_hsr_profile_edit"],
    },
    {
        "key": "feat_hsr_dex_rank",
        "module": "mod_hsr",
        "label": "스타레일 도감 · 확률표 · 랭킹",
        "emoji": "📖",
        "default_on": True,
        "callbacks": ["_act_hsr_pokedex", "_sub_hsr_rates", "_act_hsr_rank"],
    },

    # 7. mod_fishing (기본 ON)
    {
        "key": "feat_fishing_cast",
        "module": "mod_fishing",
        "label": "낚시 출조 (3대수역)",
        "emoji": "🎣",
        "default_on": True,
        "callbacks": ["_act_fishing_cast"],
    },
    {
        "key": "feat_fishing_tourney",
        "module": "mod_fishing",
        "label": "주말 · 제철 낚시대회",
        "emoji": "🏅",
        "default_on": True,
        "callbacks": ["_act_fishing_tourney"],
    },
    {
        "key": "feat_fishing_aquarium",
        "module": "mod_fishing",
        "label": "내 프라이빗 수족관",
        "emoji": "🐠",
        "default_on": True,
        "callbacks": ["_act_fishing_aquarium"],
    },
    {
        "key": "feat_fishing_shop",
        "module": "mod_fishing",
        "label": "낚시 상점 · 강화 공방",
        "emoji": "🛒",
        "default_on": True,
        "callbacks": ["_act_fishing_shop", "_sub_fishing_workshop"],
    },
    {
        "key": "feat_fishing_personal",
        "module": "mod_fishing",
        "label": "낚시 가방 · 시세 · 레이드 · 퀘스트",
        "emoji": "👜",
        "default_on": True,
        "callbacks": [
            "_act_fishing_personal_hub",
            "_sub_fishing_bag",
            "_sub_fishing_market",
            "_sub_fishing_raid",
            "_sub_fishing_quest",
            "_sub_fishing_profile",
            "_sub_fishing_env",
            "_sub_fishing_duel",
        ],
    },
    {
        "key": "feat_fishing_dex_rank",
        "module": "mod_fishing",
        "label": "낚시 어류도감 & 대물 랭킹",
        "emoji": "📖",
        "default_on": True,
        "callbacks": ["_act_fishing_pokedex", "_sub_fishing_banner_status", "_act_fishing_rank"],
    },

    # 8. mod_life (기본 ON)
    {
        "key": "feat_life_dashboard",
        "module": "mod_life",
        "label": "생활 통합 대시보드",
        "emoji": "🌿",
        "default_on": True,
        "callbacks": ["_act_life_dashboard", "_act_life_personal_hub"],
    },
    {
        "key": "feat_life_farm",
        "module": "mod_life",
        "label": "개인 농장 & 파트너 물주기",
        "emoji": "🌾",
        "default_on": True,
        "callbacks": ["_act_life_farm", "_act_partner_farm_water"],
    },
    {
        "key": "feat_life_coop_farm",
        "module": "mod_life",
        "label": "서버 공동농장",
        "emoji": "🏡",
        "default_on": True,
        "callbacks": ["_sub_life_coop_farm"],
    },
    {
        "key": "feat_life_pet",
        "module": "mod_life",
        "label": "펫 입양 & 돌보기 (6종)",
        "emoji": "🐾",
        "default_on": True,
        "callbacks": ["_sub_life_pet"],
    },
    {
        "key": "feat_life_cook",
        "module": "mod_life",
        "label": "생선 요리 & 활성 버프",
        "emoji": "🍳",
        "default_on": True,
        "callbacks": ["_sub_life_cook", "_sub_life_buffs"],
    },

    # 9. mod_minigame_etc (기본 ON)
    {
        "key": "feat_other_life",
        "module": "mod_minigame_etc",
        "label": "타인의 삶 플레이 · 도감 · 랭킹",
        "emoji": "👶",
        "default_on": True,
        "callbacks": ["_act_other_life_play", "_act_other_life_codex", "_act_other_life_rank"],
    },
    {
        "key": "feat_word_chain",
        "module": "mod_minigame_etc",
        "label": "실시간 끝말잇기",
        "emoji": "🔤",
        "default_on": True,
        "callbacks": ["_act_word_chain"],
    },
    {
        "key": "feat_roulette",
        "module": "mod_minigame_etc",
        "label": "스릴 러시안룰렛",
        "emoji": "🔫",
        "default_on": True,
        "callbacks": ["_act_roulette"],
    },
    {
        "key": "feat_mini_battle",
        "module": "mod_minigame_etc",
        "label": "즉석 미니 대전 (주사위·초성)",
        "emoji": "🎲",
        "default_on": True,
        "callbacks": ["_act_mini_battle_hub"],
    },
    {
        "key": "feat_pokedex_hub",
        "module": "mod_minigame_etc",
        "label": "5대 통합 도감 & 확률표 허브",
        "emoji": "📖",
        "default_on": True,
        "callbacks": ["_act_pokedex_hub"],
    },
    {
        "key": "feat_ranking_hub",
        "module": "mod_minigame_etc",
        "label": "전 분야 통합 랭킹 보드",
        "emoji": "🏆",
        "default_on": True,
        "callbacks": ["_act_ranking_hub"],
    },

    # 10. mod_personal_eco (기본 ON)
    {
        "key": "feat_profile_card",
        "module": "mod_personal_eco",
        "label": "통합 PNG 프로필카드",
        "emoji": "🪪",
        "default_on": True,
        "callbacks": ["_act_profile_card_png"],
    },
    {
        "key": "feat_sekai_profile",
        "module": "mod_personal_eco",
        "label": "프로세카 내 프로필 & 오시 설정",
        "emoji": "🎸",
        "default_on": True,
        "callbacks": ["_act_sekai_profile", "_act_oshi_setup"],
    },
    {
        "key": "feat_title_shop",
        "module": "mod_personal_eco",
        "label": "칭호 상점 · 쇼케이스 · 업적",
        "emoji": "🏷️",
        "default_on": True,
        "callbacks": ["_act_title_shop", "_act_showcase", "_act_achievements"],
    },
    {
        "key": "feat_crystal_transfer",
        "module": "mod_personal_eco",
        "label": "크리스탈 송금",
        "emoji": "💸",
        "default_on": True,
        "callbacks": ["_act_crystal_transfer"],
    },
    {
        "key": "feat_currency_exchange",
        "module": "mod_personal_eco",
        "label": "골드⇄크리스탈 환전 & 순자산 랭킹",
        "emoji": "💱",
        "default_on": True,
        "callbacks": ["_act_currency_exchange", "_act_economy_rank"],
    },
    {
        "key": "feat_user_info",
        "module": "mod_personal_eco",
        "label": "내 디스코드 정보",
        "emoji": "📊",
        "default_on": True,
        "callbacks": ["_act_user_info"],
    },

    # 11. mod_routine_study (기본 ON)
    {
        "key": "feat_meal_recommendation",
        "module": "mod_routine_study",
        "label": "아침·점심·저녁 랜덤 추천",
        "emoji": "🍽️",
        "default_on": True,
        "callbacks": [
            "_act_meal_recommendation",
            "_sub_meal_recommend_breakfast",
            "_sub_meal_recommend_lunch",
            "_sub_meal_recommend_dinner",
            "_sub_meal_recommend_all",
        ],
    },
    {
        "key": "feat_daily_routine",
        "module": "mod_routine_study",
        "label": "오늘의 일일 루틴",
        "emoji": "☀️",
        "default_on": True,
        "callbacks": ["_act_daily_routine"],
    },
    {
        "key": "feat_weekly_missions",
        "module": "mod_routine_study",
        "label": "통합 주간 미션",
        "emoji": "🎯",
        "default_on": True,
        "callbacks": ["_act_weekly_missions"],
    },
    {
        "key": "feat_todo_grass",
        "module": "mod_routine_study",
        "label": "오늘목표 & 은하수잔디",
        "emoji": "🌱",
        "default_on": True,
        "callbacks": ["_act_todo_grass"],
    },
    {
        "key": "feat_study_timer",
        "module": "mod_routine_study",
        "label": "뽀모도로 & 하드코어 스터디",
        "emoji": "⏳",
        "default_on": True,
        "callbacks": ["_act_pomodoro", "_act_hardcore_study"],
    },
    {
        "key": "feat_reminder_secret",
        "module": "mod_routine_study",
        "label": "개인 알림예약 & 비밀 D-Day",
        "emoji": "⏰",
        "default_on": True,
        "callbacks": ["_act_reminder_hub", "_act_secret_dday"],
    },
    {
        "key": "feat_partner_studio",
        "module": "mod_routine_study",
        "label": "내 생일 & 파트너 스튜디오",
        "emoji": "💑",
        "default_on": True,
        "callbacks": ["_act_bday_partner_hub", "_act_partner_studio", "_sub_partner_propose", "_sub_partner_break"],
    },

    # 12. mod_admin_tools (기본 ON)
    {
        "key": "feat_admin_roles",
        "module": "mod_admin_tools",
        "label": "역할 관리 · 자동/전체 지급",
        "emoji": "🎭",
        "default_on": True,
        "callbacks": [
            "_act_admin_auto_role",
            "_act_admin_role_hub",
            "_sub_role_bulk_manage",
            "_act_admin_quick_role",
            "_act_admin_role_studio",
        ],
    },
    {
        "key": "feat_admin_announce",
        "module": "mod_admin_tools",
        "label": "스마트 공지발송",
        "emoji": "📢",
        "default_on": True,
        "callbacks": ["_act_admin_announce"],
    },
    {
        "key": "feat_admin_ticket",
        "module": "mod_admin_tools",
        "label": "1:1 문의티켓 시스템",
        "emoji": "🎫",
        "default_on": True,
        "callbacks": [
            "_act_admin_ticket_hub",
            "_sub_ticket_panel_manager",
            "_sub_ticket_create_panel",
            "_sub_ticket_custom_panel",
            "_sub_ticket_role_config",
            "_act_admin_ticket_list",
            "_sub_ticket_member_modal",
            "_sub_ticket_close_current",
            "_sub_ticket_delete_current",
        ],
    },
    {
        "key": "feat_admin_forum",
        "module": "mod_admin_tools",
        "label": "스레드 포럼 게시판",
        "emoji": "💬",
        "default_on": True,
        "callbacks": ["_act_admin_forum_hub"],
    },
    {
        "key": "feat_admin_countdown",
        "module": "mod_admin_tools",
        "label": "실시간 카운트다운",
        "emoji": "⏳",
        "default_on": True,
        "callbacks": ["_act_admin_countdown"],
    },
    {
        "key": "feat_admin_sticky",
        "module": "mod_admin_tools",
        "label": "자동 고정메시지 (Sticky)",
        "emoji": "📌",
        "default_on": True,
        "callbacks": [
            "_act_admin_sticky_hub",
            "_sub_sticky_detail_panel",
            "_sub_sticky_set",
            "_sub_sticky_toggle",
            "_sub_sticky_list",
            "_sub_sticky_remove",
        ],
    },
    {
        "key": "feat_admin_purge_audit",
        "module": "mod_admin_tools",
        "label": "채널 메시지청소 & 잠수감사",
        "emoji": "🧹",
        "default_on": True,
        "callbacks": ["_act_admin_purge", "_act_admin_inactive"],
    },
    {
        "key": "feat_admin_sched_reset",
        "module": "mod_admin_tools",
        "label": "D-Day/음악 스케줄러 & 초기화",
        "emoji": "📅",
        "default_on": True,
        "callbacks": [
            "_act_admin_dday_hub",
            "_act_add_dday_modal",
            "_sub_dday_setup_board",
            "_sub_dday_set_alert_ch",
            "_sub_dday_set_default_cat",
            "_act_admin_music_sched_hub",
            "_sub_music_set_morning_ch",
            "_sub_music_prefs_modal",
            "_sub_music_custom_sched",
            "_act_admin_reset_hub",
            "_sub_reset_dday",
            "_sub_reset_sekai",
            "_sub_reset_genshin",
            "_sub_reset_hsr",
        ],
    },

    # 13. mod_admin_auto_off (기본 OFF 6종 — 서버 자동화 기능)
    {
        "key": "feat_temp_voice",
        "module": "mod_admin_auto_off",
        "label": "임시음성방 자동생성",
        "emoji": "🔊",
        "default_on": False,
        "callbacks": ["_act_admin_temp_voice", "_act_my_temp_voice_remote"],
    },
    {
        "key": "feat_link_fix",
        "module": "mod_admin_auto_off",
        "label": "SNS 링크보정",
        "emoji": "🔗",
        "default_on": False,
        "callbacks": ["_act_admin_link_fix"],
    },
    {
        "key": "feat_raid_def",
        "module": "mod_admin_auto_off",
        "label": "레이드 비상방어",
        "emoji": "🚨",
        "default_on": False,
        "callbacks": ["_act_admin_raid_def"],
    },
    {
        "key": "feat_emoji_upscale",
        "module": "mod_admin_auto_off",
        "label": "이모지 업스케일",
        "emoji": "🔍",
        "default_on": False,
        "callbacks": ["_act_admin_emoji_upscale"],
    },
    {
        "key": "feat_audit_log",
        "module": "mod_admin_auto_off",
        "label": "실시간 감사로그",
        "emoji": "📜",
        "default_on": False,
        "callbacks": ["_act_admin_audit_log"],
    },
    {
        "key": "feat_welcome",
        "module": "mod_admin_auto_off",
        "label": "환영/작별 배너",
        "emoji": "👋",
        "default_on": False,
        "callbacks": ["_act_admin_welcome"],
    },
]

GUILD_FEATURE_MAP: dict[str, dict] = {f["key"]: f for f in GUILD_FEATURE_CATALOG}

# 콜백 함수명 -> 기능 메타데이터 역매핑
CALLBACK_TO_FEATURE_KEY: dict[str, str] = {}
for _feat_obj in GUILD_FEATURE_CATALOG:
    for _cb_n in _feat_obj.get("callbacks", []):
        CALLBACK_TO_FEATURE_KEY[_cb_n] = _feat_obj["key"]


def resolve_guild_feature_key(feature_or_cb_name: str) -> Optional[str]:
    """기능 키(`feat_*`) 또는 대시보드 콜백 이름(`_act_*`, `_sub_*`)을 표준 기능 키로 변환합니다."""
    raw = str(feature_or_cb_name or "").strip()
    if not raw:
        return None
    if raw in OWNER_IMMUNE_CALLBACK_NAMES or raw in SYSTEM_ALWAYS_ON_CALLBACK_NAMES:
        return None
    if raw in GUILD_FEATURE_MAP:
        return raw
    if raw in CALLBACK_TO_FEATURE_KEY:
        return CALLBACK_TO_FEATURE_KEY[raw]
    return None


def _get_native_default_off_feature_state(data: dict, guild_id: int, feat_key: str) -> bool:
    """기본 OFF인 서버 자동화 기능 6종의 실제 길드 설정 활성화 여부를 읽습니다."""
    if not guild_id:
        return False
    g_key = str(guild_id)
    if feat_key == "feat_emoji_upscale":
        return is_emoji_upscale_enabled(guild_id, data)
    if feat_key == "feat_link_fix":
        cfg = safe_get_dict(data, "link_preview_configs", g_key)
        return bool(cfg.get("enabled", False))
    if feat_key == "feat_raid_def":
        cfg = safe_get_dict(data, "raid_defense_configs", g_key)
        return bool(cfg.get("enabled", False))
    if feat_key == "feat_temp_voice":
        cfg = safe_get_dict(data, "temp_voice_configs", g_key)
        return bool(cfg.get("enabled", False))
    if feat_key == "feat_audit_log":
        cfg = safe_get_dict(data, "server_logs", g_key)
        return bool(cfg.get("enabled", False))
    if feat_key == "feat_welcome":
        cfg = safe_get_dict(data, "welcome_configs", g_key)
        return bool(cfg.get("welcome_enabled", False) or cfg.get("goodbye_enabled", False))
    return False


def _set_native_default_off_feature_state(data: dict, guild_id: int, feat_key: str, enabled: bool) -> None:
    """기본 OFF인 서버 자동화 기능 6종의 길드 설정 활성화 플래그를 동기화합니다."""
    if not guild_id:
        return
    g_key = str(guild_id)
    flag = bool(enabled)
    if feat_key == "feat_emoji_upscale":
        g_map = ensure_dict_path(data, "settings", "emoji_upscale_guilds")
        g_map[g_key] = flag
        return
    if feat_key == "feat_link_fix":
        import community_core
        cfg = community_core.get_link_preview_config(data, guild_id)
        cfg["enabled"] = flag
        community_core.save_link_preview_config(data, guild_id, cfg)
        return
    if feat_key == "feat_raid_def":
        import community_core
        cfg = community_core.get_raid_defense_config(data, guild_id)
        cfg["enabled"] = flag
        community_core.save_raid_defense_config(data, guild_id, cfg)
        return
    if feat_key == "feat_temp_voice":
        import community_core
        cfg = community_core.get_temp_voice_config(data, guild_id)
        cfg["enabled"] = flag
        community_core.save_temp_voice_config(data, guild_id, cfg)
        return
    if feat_key == "feat_audit_log":
        logs_map = ensure_dict_path(data, "server_logs")
        cur_cfg = normalize_server_log_config(logs_map.get(g_key))
        cur_cfg["enabled"] = flag
        logs_map[g_key] = cur_cfg
        return
    if feat_key == "feat_welcome":
        import community_core
        cfg = community_core.get_welcome_config(data, guild_id)
        cfg["welcome_enabled"] = flag
        if not flag:
            cfg["goodbye_enabled"] = False
        community_core.save_welcome_config(data, guild_id, cfg)
        return


def _get_guild_toggle_store(data: dict, guild_id: int, create: bool = False) -> dict:
    """data['guild_feature_toggles'][str(guild_id)] 설정 딕셔너리를 반환합니다."""
    if not isinstance(data, dict) or not guild_id:
        return {}
    g_key = str(guild_id)
    if create:
        root = ensure_dict_path(data, "guild_feature_toggles")
        entry = root.get(g_key)
        if not isinstance(entry, dict):
            entry = {"modules": {}, "features": {}}
            root[g_key] = entry
        if not isinstance(entry.get("modules"), dict):
            entry["modules"] = {}
        if not isinstance(entry.get("features"), dict):
            entry["features"] = {}
        return entry
    return safe_get_dict(data, "guild_feature_toggles", g_key)


def is_guild_module_enabled(guild_id: Optional[int], module_key: str, data: Optional[dict] = None) -> bool:
    """
    특정 길드에서 모듈이 활성화(ON) 상태인지 확인합니다.
    - 기본 ON 모듈(12종): 관리자가 명시적으로 OFF 하지 않았으면 True
    - 기본 OFF 모듈(mod_admin_auto_off): 소속된 6종 자동화 기능 중 하나라도 ON이면 True, 모두 OFF이면 False
    """
    mod_meta = GUILD_FEATURE_MODULE_MAP.get(str(module_key or ""))
    if not mod_meta:
        return True
    if not guild_id:
        return bool(mod_meta.get("default_on", True))
    d = data if isinstance(data, dict) else get_cached_data_ro()
    if mod_meta["key"] == "mod_admin_auto_off":
        mod_feats = [f for f in GUILD_FEATURE_CATALOG if f["module"] == "mod_admin_auto_off"]
        return any(_get_native_default_off_feature_state(d, int(guild_id), f["key"]) for f in mod_feats)
    store = _get_guild_toggle_store(d, int(guild_id), create=False)
    mod_overrides = as_dict(store.get("modules"))
    if module_key in mod_overrides:
        return bool(mod_overrides[module_key])
    return bool(mod_meta.get("default_on", True))


def is_guild_feature_enabled(guild_id: Optional[int], feature_or_cb_name: str, data: Optional[dict] = None) -> bool:
    """
    특정 길드에서 개별 기능(또는 대시보드 콜백)이 활성화(ON) 상태인지 확인합니다.
    - 봇 주인 전용(OWNER_IMMUNE_CALLBACK_NAMES) 및 시스템 필수 콜백은 항상 True 반환
    - 기본 OFF 6종 기능은 해당 길드의 실제 설정(enabled) 상태를 반환
    - 그 외 모든 기능은 상위 모듈이 ON이고 개별 기능이 OFF로 지정되지 않았으면 기본 True 반환
    """
    raw = str(feature_or_cb_name or "").strip()
    if not raw or raw in OWNER_IMMUNE_CALLBACK_NAMES or raw in SYSTEM_ALWAYS_ON_CALLBACK_NAMES:
        return True
    feat_key = resolve_guild_feature_key(raw)
    if not feat_key:
        return True
    feat_meta = GUILD_FEATURE_MAP.get(feat_key)
    if not feat_meta:
        return True
    if not guild_id:
        return bool(feat_meta.get("default_on", True))

    d = data if isinstance(data, dict) else get_cached_data_ro()
    gid = int(guild_id)

    # 기본 OFF 6종 자동화 기능은 네이티브 설정과 100% 동기화
    if feat_key in DEFAULT_OFF_FEATURE_KEYS:
        return _get_native_default_off_feature_state(d, gid, feat_key)

    mod_key = feat_meta["module"]
    if not is_guild_module_enabled(gid, mod_key, d):
        return False

    store = _get_guild_toggle_store(d, gid, create=False)
    feat_overrides = as_dict(store.get("features"))
    if feat_key in feat_overrides:
        return bool(feat_overrides[feat_key])
    return bool(feat_meta.get("default_on", True))


def set_guild_feature_enabled(guild_id: int, feature_or_cb_name: str, enabled: bool) -> dict:
    """
    특정 길드의 개별 기능을 ON 또는 OFF로 설정하고 저장합니다. (봇 주인 기능은 변경 불가)
    """
    feat_key = resolve_guild_feature_key(feature_or_cb_name)
    if not feat_key or feat_key not in GUILD_FEATURE_MAP:
        return get_cached_data()
    feat_meta = GUILD_FEATURE_MAP[feat_key]
    mod_key = feat_meta["module"]
    flag = bool(enabled)

    with _DATA_LOCK:
        data = load_data()
        if feat_key in DEFAULT_OFF_FEATURE_KEYS:
            _set_native_default_off_feature_state(data, int(guild_id), feat_key, flag)
        else:
            store = _get_guild_toggle_store(data, int(guild_id), create=True)
            store["features"][feat_key] = flag
            # 만약 상위 모듈이 OFF인 상태에서 개별 기능을 ON으로 켰다면 상위 모듈도 자동 ON으로 활성화
            if flag and store["modules"].get(mod_key) is False:
                store["modules"][mod_key] = True
                for sibling in GUILD_FEATURE_CATALOG:
                    if sibling["module"] == mod_key and sibling["key"] != feat_key:
                        if sibling["key"] not in store["features"]:
                            store["features"][sibling["key"]] = False
        save_data(data)
        return data


def set_guild_module_enabled(guild_id: int, module_key: str, enabled: bool) -> dict:
    """
    특정 길드의 모듈 전체(및 소속된 모든 세부 기능)를 일괄 ON 또는 OFF로 설정하고 저장합니다.
    """
    mod_meta = GUILD_FEATURE_MODULE_MAP.get(str(module_key or ""))
    if not mod_meta:
        return get_cached_data()
    flag = bool(enabled)

    with _DATA_LOCK:
        data = load_data()
        if module_key == "mod_admin_auto_off":
            for feat in GUILD_FEATURE_CATALOG:
                if feat["module"] == "mod_admin_auto_off":
                    _set_native_default_off_feature_state(data, int(guild_id), feat["key"], flag)
        else:
            store = _get_guild_toggle_store(data, int(guild_id), create=True)
            store["modules"][module_key] = flag
            for feat in GUILD_FEATURE_CATALOG:
                if feat["module"] == module_key:
                    store["features"][feat["key"]] = flag
        save_data(data)
        return data


def reset_guild_feature_toggles_to_default(guild_id: int) -> dict:
    """
    특정 길드의 모든 기능 ON/OFF 상태를 표준 기본값(기본 OFF 6종은 OFF, 나머지 모든 기능은 ON)으로 복원합니다.
    """
    with _DATA_LOCK:
        data = load_data()
        root = ensure_dict_path(data, "guild_feature_toggles")
        root.pop(str(guild_id), None)
        for feat_k in DEFAULT_OFF_FEATURE_KEYS:
            _set_native_default_off_feature_state(data, int(guild_id), feat_k, False)
        save_data(data)
        return data


GUILD_FEATURE_PRESETS: dict[str, dict] = {
    "community": {
        "key": "community",
        "label": "💬 커뮤니티·일반형",
        "emoji": "💬",
        "desc": "출석·음악·통계·루틴·프로필·관리 도구를 켜고, 가챠·미니게임 모듈은 비활성화하여 깔끔한 커뮤니티 서버로 구성합니다.",
        "on_modules": [
            "mod_general",
            "mod_music",
            "mod_community",
            "mod_personal_eco",
            "mod_routine_study",
            "mod_admin_tools",
        ],
        "off_modules": [
            "mod_sekai",
            "mod_genshin",
            "mod_hsr",
            "mod_fishing",
            "mod_life",
            "mod_minigame_etc",
        ],
        "auto_features_on": ["feat_link_fix"],
    },
    "gaming": {
        "key": "gaming",
        "label": "🎮 게임·친목 풀패키지",
        "emoji": "🎮",
        "desc": "프세카·원신·스타레일·낚시·농장·미니게임과 일반·개인·관리 모듈 전체를 활성화하고 SNS 링크보정을 함께 켭니다.",
        "on_modules": [
            "mod_general",
            "mod_music",
            "mod_community",
            "mod_sekai",
            "mod_genshin",
            "mod_hsr",
            "mod_fishing",
            "mod_life",
            "mod_minigame_etc",
            "mod_personal_eco",
            "mod_routine_study",
            "mod_admin_tools",
        ],
        "off_modules": [],
        "auto_features_on": ["feat_link_fix", "feat_emoji_upscale"],
    },
    "security": {
        "key": "security",
        "label": "🛡️ 보안·관리 강화형",
        "emoji": "🛡️",
        "desc": "모든 기본 모듈을 유지하면서 레이드 비상방어 및 실시간 감사로그 자동화 보안 기능을 즉시 활성화합니다.",
        "on_modules": [
            "mod_general",
            "mod_music",
            "mod_community",
            "mod_sekai",
            "mod_genshin",
            "mod_hsr",
            "mod_fishing",
            "mod_life",
            "mod_minigame_etc",
            "mod_personal_eco",
            "mod_routine_study",
            "mod_admin_tools",
        ],
        "off_modules": [],
        "auto_features_on": ["feat_raid_def", "feat_audit_log", "feat_link_fix"],
    },
}


def apply_guild_feature_preset(guild_id: int, preset_key: str) -> tuple[dict, dict]:
    """
    서버 성향별 원클릭 프리셋(community / gaming / security)을 해당 길드에 일괄 적용하고 (data, preset_meta)를 반환합니다.
    """
    p_meta = GUILD_FEATURE_PRESETS.get(str(preset_key or "").strip(), GUILD_FEATURE_PRESETS["gaming"])
    gid = int(guild_id)
    with _DATA_LOCK:
        data = load_data()
        store = _get_guild_toggle_store(data, gid, create=True)
        on_mods = set(p_meta.get("on_modules") or [])
        off_mods = set(p_meta.get("off_modules") or [])
        for mod in GUILD_FEATURE_MODULES:
            mk = mod["key"]
            if mk == "mod_admin_auto_off":
                continue
            flag = True if mk in on_mods else (False if mk in off_mods else bool(mod.get("default_on", True)))
            store["modules"][mk] = flag
            for feat in GUILD_FEATURE_CATALOG:
                if feat["module"] == mk:
                    store["features"][feat["key"]] = flag

        auto_on_set = set(p_meta.get("auto_features_on") or [])
        for feat_k in DEFAULT_OFF_FEATURE_KEYS:
            _set_native_default_off_feature_state(data, gid, feat_k, feat_k in auto_on_set)

        save_data(data)
        return data, p_meta


def get_guild_feature_status_summary(guild_id: Optional[int], data: Optional[dict] = None) -> dict:
    """
    특정 길드의 전체 모듈 및 세부 기능 ON/OFF 통계 요약을 반환합니다.
    """
    d = data if isinstance(data, dict) else get_cached_data_ro()
    gid = int(guild_id or 0)
    total_features = len(GUILD_FEATURE_CATALOG)
    enabled_features = 0
    default_on_total = 0
    default_on_enabled = 0
    default_off_total = 0
    default_off_enabled = 0

    module_summaries: list[dict] = []
    for mod in GUILD_FEATURE_MODULES:
        m_key = mod["key"]
        m_feats = [f for f in GUILD_FEATURE_CATALOG if f["module"] == m_key]
        m_on_cnt = 0
        feat_states: list[dict] = []
        for f in m_feats:
            is_on = is_guild_feature_enabled(gid, f["key"], d)
            if is_on:
                m_on_cnt += 1
                enabled_features += 1
            if f.get("default_on", True):
                default_on_total += 1
                if is_on:
                    default_on_enabled += 1
            else:
                default_off_total += 1
                if is_on:
                    default_off_enabled += 1
            feat_states.append({
                "key": f["key"],
                "label": f["label"],
                "emoji": f["emoji"],
                "default_on": bool(f.get("default_on", True)),
                "enabled": is_on,
            })
        module_summaries.append({
            "key": m_key,
            "label": mod["label"],
            "emoji": mod["emoji"],
            "category": mod["category"],
            "default_on": bool(mod.get("default_on", True)),
            "module_enabled": (m_on_cnt > 0) if m_key == "mod_admin_auto_off" else (is_guild_module_enabled(gid, m_key, d) and m_on_cnt > 0),
            "enabled_count": m_on_cnt,
            "total_count": len(m_feats),
            "features": feat_states,
        })

    return {
        "total_features": total_features,
        "enabled_features": enabled_features,
        "disabled_features": total_features - enabled_features,
        "default_on_total": default_on_total,
        "default_on_enabled": default_on_enabled,
        "default_off_total": default_off_total,
        "default_off_enabled": default_off_enabled,
        "modules": module_summaries,
    }


# ==========================================
# 퍼블릭 봇 컴플라이언스 · 개인정보/서버 데이터 삭제 · 후원자/블랙리스트 관리
# ==========================================
FAN_SIMULATOR_DISCLAIMER = (
    "※ 비공식 무료 팬 시뮬레이터(원저작사 SEGA·Colorful Palette·HoYoverse와 무관) · 유료 결제/환전 불가"
)
ANTI_RMT_WARNING = (
    "※ 인게임 포인트(크리스탈·골드) 및 수집품의 현금 거래(RMT)·대가성 양도는 엄격히 금지되며 적발 시 데이터가 영구 초기화됩니다."
)
MUSIC_COPYRIGHT_DISCLAIMER = (
    "※ 공식 스트리밍 플랫폼(YouTube/Spotify/SoundCloud) 외부 링크 연동 및 공개 라디오 중계 기능이며 음원을 불법 복제·재배포하지 않습니다."
)
SUPPORT_SERVER_URL = os.getenv("SUPPORT_SERVER_URL", "https://github.com/alyagsosiji/norosi/issues")
TERMS_PRIVACY_DOC_URL = "https://app.notion.com/p/40f0518d0603809ea4bde601d93fbffb?source=copy_link"
PRIVACY_POLICY_DOC_URL = "https://app.notion.com/p/40f0518d06038048b0c6ea1052ce23e7?source=copy_link"


def get_bot_invite_url(bot_user_id: Optional[int] = None) -> str:
    cid = bot_user_id or os.getenv("DISCORD_CLIENT_ID") or "0"
    # 표준 관리/유틸/음성/웹훅 권한 비트마스크 (536870911991)
    return (
        f"https://discord.com/api/oauth2/authorize?client_id={cid}"
        "&permissions=536870911991&scope=bot%20applications.commands"
    )


def is_user_blacklisted(user_id: int | str, data: Optional[dict] = None) -> bool:
    if not user_id:
        return False
    uid_str = str(user_id)
    if BOT_OWNER_ID and uid_str == str(BOT_OWNER_ID):
        return False
    d = data if isinstance(data, dict) else get_cached_data_ro()
    bl = as_dict(as_dict(d.get("settings")).get("blacklisted_users"))
    return uid_str in bl


def is_guild_blacklisted(guild_id: int | str, data: Optional[dict] = None) -> bool:
    if not guild_id:
        return False
    gid_str = str(guild_id)
    d = data if isinstance(data, dict) else get_cached_data_ro()
    bl = as_dict(as_dict(d.get("settings")).get("blacklisted_guilds"))
    return gid_str in bl


def set_user_blacklist(user_id: int | str, blocked: bool, reason: str = "운영 정책 위반") -> bool:
    uid_str = str(user_id).strip()
    if not uid_str.isdigit() or (BOT_OWNER_ID and uid_str == str(BOT_OWNER_ID)):
        return False
    with _DATA_LOCK:
        data = load_data()
        settings = ensure_dict_path(data, "settings")
        bl = ensure_dict_path(settings, "blacklisted_users")
        if blocked:
            bl[uid_str] = {
                "reason": str(reason or "운영 정책 위반")[:200],
                "updated_at": get_now_datetime_str(),
            }
        else:
            bl.pop(uid_str, None)
        save_data(data)
        return True


def set_guild_blacklist(guild_id: int | str, blocked: bool, reason: str = "운영 정책 위반") -> bool:
    gid_str = str(guild_id).strip()
    if not gid_str.isdigit():
        return False
    with _DATA_LOCK:
        data = load_data()
        settings = ensure_dict_path(data, "settings")
        bl = ensure_dict_path(settings, "blacklisted_guilds")
        if blocked:
            bl[gid_str] = {
                "reason": str(reason or "운영 정책 위반")[:200],
                "updated_at": get_now_datetime_str(),
            }
        else:
            bl.pop(gid_str, None)
        save_data(data)
        return True


SUPPORTER_TITLE_KEYS = ("supporter", "supporter_gold", "supporter_star")

SUPPORTER_TIER_META: dict[str, dict] = {
    "supporter": {
        "tier_level": 1,
        "tier_code": "T1",
        "tier_name": "공식 서포터",
        "tier_label": "💖 Tier 1 · 공식 서포터",
        "emoji": "💖",
        "title_tag": "[봉화 후원자]",
        "full_title": "💖 [봉화 후원자]",
    },
    "supporter_gold": {
        "tier_level": 2,
        "tier_code": "T2",
        "tier_name": "로얄 서포터",
        "tier_label": "💝 Tier 2 · 로얄 서포터",
        "emoji": "💝",
        "title_tag": "[봉화 로얄 서포터]",
        "full_title": "💝 [봉화 로얄 서포터]",
    },
    "supporter_star": {
        "tier_level": 3,
        "tier_code": "T3",
        "tier_name": "명예 후원자",
        "tier_label": "🌟 Tier 3 · 명예 후원자",
        "emoji": "🌟",
        "title_tag": "[세카이 명예 후원자]",
        "full_title": "🌟 [세카이 명예 후원자]",
    },
}


def _parse_supporter_expiry(raw_val: str) -> tuple[str, Optional[int], bool, bool, str]:
    """
    후원 만료일(YYYY-MM-DD 또는 +30d 등)을 파싱하고 (expires_at, days_left, is_expired, is_expiring_soon, expiry_badge)를 반환합니다.
    """
    s = str(raw_val or "").strip()
    if not s or s in ("-", "영구", "무기한", "permanent", "초기화", "reset"):
        return "", None, False, False, "♾️ 무기한"
    today = datetime.datetime.now(KST).date()
    # "+30d" 또는 "30일" 형태 입력 시 오늘 기준 N일 뒤로 자동 변환
    if s.startswith("+") or s.endswith("일") or s.endswith("d"):
        digits = "".join(ch for ch in s if ch.isdigit())
        if digits:
            target_d = today + datetime.timedelta(days=max(1, min(3650, int(digits))))
            s = target_d.strftime("%Y-%m-%d")
    try:
        exp_date = datetime.date.fromisoformat(s[:10])
        norm_s = exp_date.strftime("%Y-%m-%d")
        days_left = (exp_date - today).days
        if days_left < 0:
            return norm_s, days_left, True, False, f"🚨 만료(D+{abs(days_left)})"
        if days_left == 0:
            return norm_s, 0, False, True, "⚠️ 오늘만료(D-Day)"
        if days_left <= 7:
            return norm_s, days_left, False, True, f"⚠️ 만료임박(D-{days_left})"
        return norm_s, days_left, False, False, f"⏳ D-{days_left}"
    except Exception:
        return "", None, False, False, "♾️ 무기한"


def get_user_supporter_status(user_id: int | str, data: Optional[dict] = None) -> dict:
    """특정 유저의 후원자 자격·등급(Tier)·전용 칭호·배지·커스텀 표기·만료일·명예의 전당 상태를 정규화된 딕셔너리로 반환합니다."""
    uid_str = str(user_id).strip()
    d = data if isinstance(data, dict) else get_cached_data_ro()
    u_profs = as_dict(d.get("user_profiles"))
    p_raw = as_dict(u_profs.get(uid_str))
    owned = p_raw.get("owned_titles") if isinstance(p_raw.get("owned_titles"), list) else []
    sup_titles = [t for t in owned if t in SUPPORTER_TITLE_KEYS]
    has_badge = bool(p_raw.get("supporter_badge", bool(p_raw.get("is_supporter", False))))
    is_sup = bool(p_raw.get("is_supporter", False)) or bool(sup_titles) or has_badge
    u_name = as_dict(p_raw.get("attendance")).get("user_name") or f"User({uid_str})"
    memo_val = str(p_raw.get("supporter_memo") or "")
    since_val = str(p_raw.get("supporter_since") or "-")
    exp_raw = str(p_raw.get("supporter_expires_at") or "").strip()
    exp_str, days_left, is_expired, is_expiring_soon, exp_badge = _parse_supporter_expiry(exp_raw)
    hof_public = bool(p_raw.get("supporter_hof_public", True))
    hof_msg = str(p_raw.get("supporter_hof_msg") or "").strip()
    prof_theme = str(p_raw.get("profile_theme") or ("rosegold" if is_sup else "default"))

    eq_tid = str(p_raw.get("equipped_title") or "newbie")
    saved_tier = str(p_raw.get("supporter_tier") or "")
    if saved_tier in SUPPORTER_TIER_META:
        tier_key = saved_tier
    elif eq_tid in SUPPORTER_TIER_META:
        tier_key = eq_tid
    elif "supporter_star" in sup_titles:
        tier_key = "supporter_star"
    elif "supporter_gold" in sup_titles:
        tier_key = "supporter_gold"
    else:
        tier_key = "supporter"

    t_meta = SUPPORTER_TIER_META.get(tier_key, SUPPORTER_TIER_META["supporter"])
    c_title = str(p_raw.get("supporter_custom_title") or "").strip()
    c_emoji = str(p_raw.get("supporter_custom_emoji") or "").strip()
    c_b_name = str(p_raw.get("supporter_custom_badge_name") or "").strip()
    c_b_emoji = str(p_raw.get("supporter_custom_badge_emoji") or "").strip()

    if c_title:
        display_title = f"{c_emoji or t_meta['emoji']} [{c_title.strip('[]').strip()}]"
    elif eq_tid in SUPPORTER_TIER_META:
        display_title = SUPPORTER_TIER_META[eq_tid]["full_title"]
    elif sup_titles:
        display_title = t_meta["full_title"]
    else:
        display_title = "미보유"

    display_badge = (
        f"{c_b_emoji or '💖'} {c_b_name or '봉화 후원자'}"
        if has_badge
        else "OFF (미표시)"
    )
    owned_preset_labels = [
        SUPPORTER_TIER_META[tk]["full_title"]
        for tk in SUPPORTER_TITLE_KEYS
        if tk in sup_titles
    ]

    return {
        "user_id": uid_str,
        "user_name": str(u_name),
        "is_supporter": is_sup,
        "has_badge": has_badge,
        "tier_key": tier_key,
        "tier_level": int(t_meta["tier_level"]),
        "tier_code": str(t_meta["tier_code"]),
        "tier_name": str(t_meta["tier_name"]),
        "tier_label": str(t_meta["tier_label"]),
        "tier_emoji": str(t_meta["emoji"]),
        "supporter_titles": sup_titles,
        "owned_preset_labels": owned_preset_labels,
        "equipped_title": eq_tid,
        "display_title": display_title,
        "display_badge": display_badge,
        "custom_title": c_title,
        "custom_emoji": c_emoji,
        "custom_badge_name": c_b_name,
        "custom_badge_emoji": c_b_emoji,
        "supporter_since": since_val,
        "since": since_val,
        "expires_at": exp_str,
        "days_left": days_left,
        "is_expired": is_expired,
        "is_expiring_soon": is_expiring_soon,
        "expiry_badge": exp_badge,
        "hall_of_fame_public": hof_public,
        "hall_of_fame_msg": hof_msg,
        "profile_theme": prof_theme,
        "memo": memo_val,
        "note": memo_val,
    }


def set_supporter_hall_of_fame_pref(user_id: int | str, is_public: bool, message: str = "") -> dict:
    """후원자 본인이 `/후원` 명예의 전당 등재 공개 여부와 1줄 응원 메시지를 설정합니다."""
    uid_str = str(user_id).strip()
    clean_msg = " ".join(str(message or "").split())[:60]
    with _DATA_LOCK:
        data = load_data()
        prof = ensure_user_profile(data, uid_str)
        prof["supporter_hof_public"] = bool(is_public)
        if clean_msg in ("초기화", "삭제", "reset"):
            prof.pop("supporter_hof_msg", None)
        elif clean_msg:
            prof["supporter_hof_msg"] = clean_msg
        save_data(data)
        return get_user_supporter_status(uid_str, data=data)


def manage_supporter_perks(
    user_id: int | str,
    user_name: str = "",
    action: str = "grant_all",
    title_id: str = "supporter",
    custom_title: Optional[str] = None,
    custom_emoji: Optional[str] = None,
    custom_badge_name: Optional[str] = None,
    custom_badge_emoji: Optional[str] = None,
    memo: Optional[str] = None,
    note: Optional[str] = None,
    expires_at: Optional[str] = None,
    equip_now: bool = True,
) -> dict:
    """
    [봇 주인 전용] 후원자 전용 칭호(💖 [봉화 후원자] / 💝 [봉화 로얄 서포터] / 🌟 [세카이 명예 후원자] / 커스텀 칭호)와
    후원자 전용 배지(엠블럼)를 개별 또는 일괄 부여·변경·회수합니다. (재화/확률 보너스 일절 없음)
    """
    uid_str = str(user_id).strip()
    eff_title_id = title_id if title_id in SUPPORTER_TITLE_KEYS else "supporter"
    eff_memo = note if note is not None else memo
    with _DATA_LOCK:
        data = load_data()
        prof = ensure_user_profile(data, uid_str, user_name or "후원자")
        if user_name:
            ensure_dict_path(prof, "attendance")["user_name"] = user_name
        owned = prof.get("owned_titles")
        if not isinstance(owned, list):
            owned = ["newbie"]

        if action == "revoke_all":
            prof["is_supporter"] = False
            prof["supporter_badge"] = False
            prof.pop("supporter_tier", None)
            prof.pop("supporter_custom_title", None)
            prof.pop("supporter_custom_emoji", None)
            prof.pop("supporter_custom_badge_name", None)
            prof.pop("supporter_custom_badge_emoji", None)
            prof.pop("supporter_memo", None)
            prof.pop("supporter_expires_at", None)
            if prof.get("profile_theme") in ("rosegold", "aurora", "sekai_holo", "midnight_gold"):
                prof["profile_theme"] = "default"
            owned = [t for t in owned if t not in SUPPORTER_TITLE_KEYS]
            if not owned:
                owned = ["newbie"]
            if prof.get("equipped_title") in SUPPORTER_TITLE_KEYS:
                prof["equipped_title"] = "newbie"
        elif action == "revoke_title":
            owned = [t for t in owned if t not in SUPPORTER_TITLE_KEYS]
            if not owned:
                owned = ["newbie"]
            if prof.get("equipped_title") in SUPPORTER_TITLE_KEYS:
                prof["equipped_title"] = "newbie"
            prof.pop("supporter_tier", None)
            prof.pop("supporter_custom_title", None)
            prof.pop("supporter_custom_emoji", None)
            prof["is_supporter"] = bool(prof.get("supporter_badge", False))
        elif action == "revoke_badge":
            prof["supporter_badge"] = False
            prof.pop("supporter_custom_badge_name", None)
            prof.pop("supporter_custom_badge_emoji", None)
            prof["is_supporter"] = any(t in owned for t in SUPPORTER_TITLE_KEYS)
        elif action == "toggle_badge":
            cur_badge = bool(prof.get("supporter_badge", prof.get("is_supporter", False)))
            new_badge = not cur_badge
            prof["supporter_badge"] = new_badge
            if new_badge:
                prof["is_supporter"] = True
                prof["supporter_since"] = prof.get("supporter_since") or get_today_str()
            else:
                prof["is_supporter"] = any(t in owned for t in SUPPORTER_TITLE_KEYS)
        elif action == "grant_badge":
            prof["is_supporter"] = True
            prof["supporter_badge"] = True
            prof["supporter_since"] = prof.get("supporter_since") or get_today_str()
        elif action == "grant_title":
            prof["is_supporter"] = True
            prof["supporter_tier"] = eff_title_id
            if eff_title_id not in owned:
                owned.append(eff_title_id)
            if equip_now:
                prof["equipped_title"] = eff_title_id
            prof["supporter_since"] = prof.get("supporter_since") or get_today_str()
            if "supporter_badge" not in prof:
                prof["supporter_badge"] = False
        else:  # grant_all
            prof["is_supporter"] = True
            prof["supporter_badge"] = True
            prof["supporter_tier"] = eff_title_id
            t_lvl = SUPPORTER_TIER_META.get(eff_title_id, SUPPORTER_TIER_META["supporter"])["tier_level"]
            for tk in SUPPORTER_TITLE_KEYS:
                if SUPPORTER_TIER_META[tk]["tier_level"] <= t_lvl and tk not in owned:
                    owned.append(tk)
            if eff_title_id not in owned:
                owned.append(eff_title_id)
            if equip_now:
                prof["equipped_title"] = eff_title_id
            prof["supporter_since"] = prof.get("supporter_since") or get_today_str()
            if not prof.get("profile_theme") or prof.get("profile_theme") == "default":
                prof["profile_theme"] = "rosegold"

        if action not in ("revoke_all", "revoke_title", "revoke_badge"):
            if custom_title is not None:
                ct = custom_title.strip().strip("[]").strip()
                if ct:
                    prof["supporter_custom_title"] = ct[:28]
                else:
                    prof.pop("supporter_custom_title", None)
            if custom_emoji is not None:
                ce = custom_emoji.strip()
                if ce:
                    prof["supporter_custom_emoji"] = ce[:8]
                else:
                    prof.pop("supporter_custom_emoji", None)
            if custom_badge_name is not None:
                cbn = custom_badge_name.strip()
                if cbn:
                    prof["supporter_custom_badge_name"] = cbn[:24]
                else:
                    prof.pop("supporter_custom_badge_name", None)
            if custom_badge_emoji is not None:
                cbe = custom_badge_emoji.strip()
                if cbe:
                    prof["supporter_custom_badge_emoji"] = cbe[:8]
                else:
                    prof.pop("supporter_custom_badge_emoji", None)
            if eff_memo is not None:
                mm = eff_memo.strip()
                if mm:
                    prof["supporter_memo"] = mm[:120]
                else:
                    prof.pop("supporter_memo", None)
            if expires_at is not None:
                exp_norm, _, _, _, _ = _parse_supporter_expiry(expires_at)
                if exp_norm:
                    prof["supporter_expires_at"] = exp_norm
                else:
                    prof.pop("supporter_expires_at", None)

        prof["owned_titles"] = owned
        save_data(data)
        return get_user_supporter_status(uid_str, data=data)


def set_user_supporter_status(
    user_id: int | str,
    user_name: str | bool = "",
    is_supporter: Optional[bool] = None,
) -> dict:
    """후원자 전용 치장 혜택(💖 [봉화 후원자] 칭호 및 배지, 프로필 카드 로즈골드 테마)을 부여하거나 해제합니다. (재화/확률 보너스 일절 없음)"""
    if isinstance(user_name, bool) and is_supporter is None:
        eff_is_supporter = user_name
        eff_user_name = ""
    else:
        eff_user_name = str(user_name or "")
        eff_is_supporter = True if is_supporter is None else bool(is_supporter)
    return manage_supporter_perks(
        user_id=user_id,
        user_name=eff_user_name,
        action="grant_all" if eff_is_supporter else "revoke_all",
        title_id="supporter",
    )


def list_all_supporters(data: Optional[dict] = None) -> list[dict]:
    """등록된 모든 후원자(전용 칭호 또는 전용 배지 보유자) 목록을 등급(Tier) 및 등록일 순으로 정렬하여 반환합니다."""
    d = data if isinstance(data, dict) else get_cached_data_ro()
    u_profs = as_dict(d.get("user_profiles"))
    out: list[dict] = []
    for uid_str, p_raw in u_profs.items():
        if not isinstance(p_raw, dict):
            continue
        st = get_user_supporter_status(uid_str, data=d)
        if not st["is_supporter"]:
            continue
        out.append(st)
    out.sort(key=lambda x: (int(x.get("tier_level", 1)), x.get("supporter_since") or "", x.get("user_id") or ""), reverse=True)
    return out


def delete_all_user_data(user_id: int | str) -> dict:
    """개인정보 자기결정권(/데이터삭제)에 따라 해당 유저의 모든 저장 데이터를 영구 파기합니다."""
    uid_str = str(user_id).strip()
    removed_sections: list[str] = []
    with _DATA_LOCK:
        data = load_data()
        # 1. 전역 user_id 키 테이블
        for top_key, label in (
            ("user_profiles", "통합 프로필·포인트·출석·루틴"),
            ("user_todos", "오늘 목표 기록"),
            ("proseka_accounts", "프로세카 연동 계정 정보"),
            ("birthdays", "생일 등록 정보"),
        ):
            bucket = data.get(top_key)
            if isinstance(bucket, dict) and uid_str in bucket:
                bucket.pop(uid_str, None)
                removed_sections.append(label)

        # 2. 전역 및 길드별 중첩 user_id 테이블 (gacha/genshin/hsr/fishing/life/other_life 등)
        for nested_key, nested_label in (
            ("gacha_users", "프로세카 카드 보관함·덱"),
            ("genshin_users", "원신 시뮬레이터 보관함"),
            ("hsr_users", "스타레일 시뮬레이터 보관함"),
            ("fishing_users", "낚시 인벤토리·수족관·도감"),
            ("life_users", "농장·동반 펫·요리"),
            ("other_life_users", "타인의 삶 RPG·엔딩 도감"),
        ):
            removed_flag = False
            nested_all = data.get(nested_key)
            if isinstance(nested_all, dict):
                if uid_str in nested_all:
                    nested_all.pop(uid_str, None)
                    removed_flag = True
                for g_val in nested_all.values():
                    if isinstance(g_val, dict) and uid_str in g_val:
                        g_val.pop(uid_str, None)
                        removed_flag = True
            if removed_flag and nested_label not in removed_sections:
                removed_sections.append(nested_label)

        ga_all = data.get("guild_attendance")
        if isinstance(ga_all, dict):
            for g_val in ga_all.values():
                if isinstance(g_val, dict):
                    g_val.pop(uid_str, None)

        gb_all = data.get("guild_birthdays")
        if isinstance(gb_all, dict):
            gb_removed = False
            for g_val in gb_all.values():
                if isinstance(g_val, dict) and uid_str in g_val:
                    g_val.pop(uid_str, None)
                    gb_removed = True
            if gb_removed and "생일 등록 정보" not in removed_sections:
                removed_sections.append("생일 등록 정보")

        # 3. 파트너 연결 정리 (단일 키 및 pair_key="uid1_uid2" 구조 모두 제거)
        partners = data.get("partners")
        if isinstance(partners, dict):
            partner_uid = partners.pop(uid_str, None)
            if partner_uid and str(partner_uid) in partners:
                partners.pop(str(partner_uid), None)
            for k, v in list(partners.items()):
                parts = str(k).split("_")
                if str(v) == uid_str or uid_str in parts:
                    partners.pop(k, None)
        u_profs = data.get("user_profiles")
        if isinstance(u_profs, dict):
            for p_obj in u_profs.values():
                if isinstance(p_obj, dict) and str(p_obj.get("partner_id", "")) == uid_str:
                    p_obj["partner_id"] = None

        # 4. 알림 및 건의사항, 주간 추첨 응모권 정리
        reminders = data.get("reminders")
        if isinstance(reminders, list):
            before_cnt = len(reminders)
            data["reminders"] = [
                r for r in reminders
                if not (isinstance(r, dict) and str(r.get("user_id", "")) == uid_str)
            ]
            if len(data["reminders"]) < before_cnt:
                removed_sections.append("개인 알림 예약")

        suggestions = data.get("suggestions")
        if isinstance(suggestions, list):
            data["suggestions"] = [
                s for s in suggestions
                if not (isinstance(s, dict) and str(s.get("user_id", "")) == uid_str)
            ]

        lot = data.get("lottery_state")
        if isinstance(lot, dict) and isinstance(lot.get("tickets"), list):
            lot["tickets"] = [
                t for t in lot["tickets"]
                if not (isinstance(t, dict) and str(t.get("user_id", "")) == uid_str)
            ]

        # 5. 서버별 통계·공동농장 기여도·이모지 업스케일 메시지 맵·인메모리 운영 텔레메트리 정리
        s_stats = data.get("server_stats")
        if isinstance(s_stats, dict):
            for g_stat in s_stats.values():
                if isinstance(g_stat, dict):
                    au = g_stat.get("active_users")
                    if isinstance(au, dict):
                        au.pop(uid_str, None)
                    lcd = g_stat.get("last_chat_dates")
                    if isinstance(lcd, dict):
                        lcd.pop(uid_str, None)

        a_ranks = data.get("activity_ranks")
        if isinstance(a_ranks, dict):
            removed_rank_user = False
            for g_rank in a_ranks.values():
                if isinstance(g_rank, dict) and isinstance(g_rank.get("users"), dict):
                    if uid_str in g_rank["users"]:
                        g_rank["users"].pop(uid_str, None)
                        removed_rank_user = True
            if removed_rank_user:
                removed_sections.append("채팅·음성 활동 랭크")

        g_farms = data.get("guild_farms")
        if isinstance(g_farms, dict):
            for gf in g_farms.values():
                if isinstance(gf, dict) and isinstance(gf.get("contributors"), dict):
                    gf["contributors"].pop(uid_str, None)

        settings_u = data.get("settings")
        if isinstance(settings_u, dict) and isinstance(settings_u.get("emoji_upscale_messages"), dict):
            eum = settings_u["emoji_upscale_messages"]
            for mk, mv in list(eum.items()):
                if str(mv) == uid_str:
                    eum.pop(mk, None)

        # 6. 3대 가챠 명예의 전당·획득 로그 및 낚시 어종별 신기록에서 사용자 기록 정리
        for hof_key, list_fields in (
            ("gacha_hall_of_fame", ("top_records", "recent_pickup_logs", "recent_high_logs")),
            ("genshin_hall_of_fame", ("top_records", "recent_5_logs")),
            ("hsr_hall_of_fame", ("top_records", "recent_5_logs")),
        ):
            hof_root = data.get(hof_key)
            if isinstance(hof_root, dict):
                for h_bucket in hof_root.values():
                    if not isinstance(h_bucket, dict):
                        continue
                    ub10 = h_bucket.get("user_best_10pull")
                    if isinstance(ub10, dict):
                        ub10.pop(uid_str, None)
                    for lf in list_fields:
                        items = h_bucket.get(lf)
                        if isinstance(items, list):
                            h_bucket[lf] = [
                                item for item in items
                                if not (isinstance(item, dict) and str(item.get("uid", "")) == uid_str)
                            ]

        f_recs = data.get("fishing_records")
        if isinstance(f_recs, dict):
            for rec_bucket in f_recs.values():
                if not isinstance(rec_bucket, dict):
                    continue
                for sp_id, sp_rec in list(rec_bucket.items()):
                    if not isinstance(sp_rec, dict):
                        continue
                    for metric_k in ("max_cm", "max_kg"):
                        m_obj = sp_rec.get(metric_k)
                        if isinstance(m_obj, dict) and str(m_obj.get("user_id", "")) == uid_str:
                            sp_rec.pop(metric_k, None)
                    if not sp_rec:
                        rec_bucket.pop(sp_id, None)

        if uid_str.isdigit():
            uid_int = int(uid_str)
            with _OPS_LOCK:
                for u_set in _OPS_ACTIVE_USERS.values():
                    u_set.discard(uid_int)

        save_data(data)

    if uid_str.isdigit():
        try:
            import chat_archive_core
            purged_msgs = chat_archive_core.purge_user_archive(int(uid_str))
            if purged_msgs > 0:
                removed_sections.append(f"채팅 아카이브 본인 메시지 ({purged_msgs:,}건)")
        except Exception:
            pass

    return {
        "user_id": uid_str,
        "removed_sections": removed_sections,
        "deleted_at": get_now_datetime_str(),
    }


def delete_all_guild_data(guild_id: int | str) -> dict:
    """서버 관리자 요청(/서버데이터삭제) 또는 봇 탈퇴 시 해당 서버의 설정·로그·통계 데이터를 영구 파기합니다."""
    gid_str = str(guild_id).strip()
    gid_int = int(gid_str) if gid_str.isdigit() else -1
    removed_sections: list[str] = []
    with _DATA_LOCK:
        data = load_data()
        for top_key, label in (
            ("guild_settings", "서버 기본·디데이 채널 설정"),
            ("guild_music_prefs", "서버 음악 추천 설정"),
            ("server_logs", "감사 로그 채널·필터 설정"),
            ("chat_archive_configs", "채팅 내역 아카이브 설정"),
            ("server_stats", "서버 채팅·음성 통계"),
            ("activity_ranks", "서버 채팅·음성 랭크 기록"),
            ("guild_attendance", "서버 출석부 기록"),
            ("guild_farms", "서버 공동 농장"),
            ("fishing_users", "서버 낚시 보관함·도감"),
            ("fishing_tournaments", "서버 낚시 대회 기록"),
            ("fishing_boss_raids", "서버 낚시 보스 레이드"),
            ("fishing_records", "서버 낚시 대어 기록"),
            ("life_users", "서버 농장·펫·요리 기록"),
            ("other_life_users", "서버 타인의 삶 기록"),
            ("reaction_roles", "역할 지급 패널"),
            ("sticky_messages", "자동 고정 메시지"),
            ("link_preview_configs", "디스코드 링크 미리보기 설정"),
            ("raid_defense_configs", "레이드 방어 설정"),
            ("relay_novels", "릴레이 소설"),
            ("ticket_configs", "1:1 문의 티켓 설정"),
            ("tickets", "티켓 채널 내역"),
            ("forum_boards", "스레드 포럼 게시판 설정"),
            ("forum_posts", "스레드 포럼 게시글 내역"),
            ("temp_voice_configs", "임시 음성방 설정"),
            ("guild_events", "서버 예약 이벤트(RSVP)"),
            ("welcome_configs", "환영·작별 배너 설정"),
            ("countdown_timers", "실시간 카운트다운 설정"),
            ("guild_feature_toggles", "서버 기능 ON/OFF 설정"),
            ("guild_birthdays", "서버 생일 등록 정보"),
            ("birthday_board_posts", "서버 생일 전광판 게시 정보"),
            ("birthday_board_themes", "서버 생일 전광판 애니메이션 테마"),
            ("github_webhook_configs", "GitHub 웹훅 연동 설정"),
            ("github_webhooks", "GitHub 웹훅 연동 설정(레거시)"),
        ):
            bucket = data.get(top_key)
            if isinstance(bucket, dict):
                if gid_str in bucket:
                    bucket.pop(gid_str, None)
                    removed_sections.append(label)
                # message_id / channel_id 로 인덱싱된 딕셔너리 내부 guild_id 매칭 제거
                if top_key in ("reaction_roles", "sticky_messages", "countdown_timers") and gid_int > 0:
                    removed_sub = False
                    for sub_k, sub_v in list(bucket.items()):
                        if isinstance(sub_v, dict) and int(sub_v.get("guild_id", 0) or 0) == gid_int:
                            bucket.pop(sub_k, None)
                            removed_sub = True
                    if removed_sub and label not in removed_sections:
                        removed_sections.append(label)

        # 서버 D-Day 일정 정리
        ddays = data.get("ddays")
        if isinstance(ddays, dict) and gid_int > 0:
            dday_removed = False
            for d_k, d_v in list(ddays.items()):
                if str(d_k).startswith(f"{gid_str}::") or (isinstance(d_v, dict) and int(d_v.get("guild_id", 0) or 0) == gid_int):
                    ddays.pop(d_k, None)
                    dday_removed = True
            if dday_removed:
                removed_sections.append("서버 D-Day 일정")

        # 서버 맞춤 음악 알람 스케줄 정리
        m_scheds = data.get("music_schedules")
        if isinstance(m_scheds, list) and gid_int > 0:
            before_s = len(m_scheds)
            data["music_schedules"] = [
                s for s in m_scheds
                if not (isinstance(s, dict) and int(s.get("guild_id", 0) or 0) == gid_int)
            ]
            if len(data["music_schedules"]) < before_s:
                removed_sections.append("맞춤 음악 알람 스케줄")

        settings = data.get("settings")
        if isinstance(settings, dict):
            for s_key in (
                "emoji_upscale_guilds",
                "voice_247_guilds",
                "update_notice_channels",
                "terminal_log_channels",
                "terminal_log_modes",
                "owner_console_channels",
                "github_webhooks",
            ):
                sb = settings.get(s_key)
                if isinstance(sb, dict) and gid_str in sb:
                    sb.pop(gid_str, None)
            notice_commits = settings.get("last_update_notice_commits")
            if isinstance(notice_commits, dict):
                notice_commits.pop(f"guild:{gid_str}", None)

        lot = data.get("lottery_state")
        if isinstance(lot, dict) and isinstance(lot.get("announce_channels"), dict):
            lot["announce_channels"].pop(gid_str, None)

        save_data(data)

    if gid_int > 0:
        try:
            import chat_archive_core
            purged_arch = chat_archive_core.purge_guild_archive(gid_int)
            if purged_arch > 0:
                removed_sections.append(f"채팅 내역 아카이브 기록 ({purged_arch:,}건)")
        except Exception:
            pass

    return {
        "guild_id": gid_str,
        "removed_sections": removed_sections,
        "deleted_at": get_now_datetime_str(),
    }


# ==========================================
# 통합 개인 알림 설정 (DM ON/OFF · 방해금지 · 배너 구독)
# ==========================================
PERSONAL_NOTIFY_CATALOG: dict[str, dict[str, Any]] = {
    "attendance": {"label": "📅 출석체크 리마인드", "short": "출석", "desc": "21시 미출석 시 리마인드 DM", "default": True},
    "farm": {"label": "🌾 농장 수확 완료 알림", "short": "농장", "desc": "재배 중인 작물 수확 가능 시 DM", "default": True},
    "lottery": {"label": "🎟️ 주간 추첨 결과 알림", "short": "추첨", "desc": "주간 무료 추첨 당첨 시 DM", "default": True},
    "birthday": {"label": "🎂 생일 축하 DM 알림", "short": "생일", "desc": "생일 당일 축하 및 500💎 안내", "default": True},
    "dday": {"label": "⏰ 리마인더 & 비밀 D-Day DM", "short": "일정", "desc": "예약 리마인더 · 비밀/파트너 D-Day DM", "default": True},
    "birthday_d1": {"label": "🎈 생일 전날(D-1) 알림", "short": "생일D-1", "desc": "내 생일 하루 전 미리 알림 DM", "default": True},
    "banner": {"label": "🎪 배너 · 픽업 시작 알림", "short": "배너", "desc": "구독한 글로벌 배너·픽업 시작 시 DM", "default": False},
}

BANNER_NOTIFY_CATALOG: dict[str, dict[str, str]] = {
    "proseka_fes": {"label": "🎊 프로세카 컬러풀 페스", "desc": "★4·생일 6% 2배 페스 시작 시"},
    "proseka_birthday": {"label": "🎂 프로세카 생일 배너", "desc": "프로세카 생일 스페셜 시작 시"},
    "fishing_all_weather": {"label": "🌈 낚시 전천후 기상 배너", "desc": "날씨·시간 무관 전천후 배너 시작 시"},
    "fishing_star_up": {"label": "⭐ 낚시 성급 확률 UP 배너", "desc": "★3~★5 고성급 UP 배너 시작 시"},
    "fishing_trophy": {"label": "👑 낚시 대물·변이 특화 배너", "desc": "대물·변이 확률 UP 배너 시작 시"},
    "genshin_pickup": {"label": "🌠 원신 픽업 로테이션", "desc": "원신 이벤트 기원 배너 전환 시"},
    "hsr_pickup": {"label": "🚄 스타레일 워프 로테이션", "desc": "스타레일 이벤트 워프 전환 시"},
}

NOTIFY_DND_PRESETS: list[tuple[int, int] | None] = [None, (23, 8), (0, 9), (1, 9)]


def get_user_personal_notify_prefs(data: dict, user_id: int | str) -> dict[str, bool]:
    """유저별 개인 알림(DM) ON/OFF 설정 딕셔너리를 반환합니다."""
    u_prof = safe_get_dict(data, "user_profiles", str(user_id))
    saved = as_dict(u_prof.get("personal_notify"))
    return {
        k: bool(saved.get(k, meta.get("default", True)))
        for k, meta in PERSONAL_NOTIFY_CATALOG.items()
    }


def is_user_personal_notify_enabled(data: dict, user_id: int | str, notify_key: str) -> bool:
    if notify_key not in PERSONAL_NOTIFY_CATALOG:
        return True
    default_val = bool(PERSONAL_NOTIFY_CATALOG[notify_key].get("default", True))
    return get_user_personal_notify_prefs(data, user_id).get(notify_key, default_val)


def toggle_user_personal_notify_pref(user_id: int | str, notify_key: str, user_name: str = "유저") -> tuple[bool, bool, dict[str, bool]]:
    """특정 개인 알림 항목의 ON/OFF 상태를 토글하고 저장합니다."""
    if notify_key not in PERSONAL_NOTIFY_CATALOG:
        return False, True, {}
    with _DATA_LOCK:
        data = load_data()
        prof = ensure_user_profile(data, str(user_id), user_name)
        prefs = as_dict(prof.get("personal_notify"))
        default_val = bool(PERSONAL_NOTIFY_CATALOG[notify_key].get("default", True))
        cur = bool(prefs.get(notify_key, default_val))
        prefs[notify_key] = not cur
        prof["personal_notify"] = prefs
        save_data(data)
        updated = {
            k: bool(prefs.get(k, meta.get("default", True)))
            for k, meta in PERSONAL_NOTIFY_CATALOG.items()
        }
        return True, prefs[notify_key], updated


def parse_dnd_window_text(raw: str) -> tuple[bool, dict | None, str]:
    """방해금지 시간 문자열('23~08', '22:30~08:00', 'OFF' 등)을 파싱합니다."""
    s = (raw or "").strip()
    if not s or s.lower() in ("off", "끔", "끄기", "해제", "none", "0", "없음"):
        return True, None, "해제"
    cleaned = re.sub(r"\s*시\s*", ":", s)
    cleaned = re.sub(r"\s*분\s*", "", cleaned)
    cleaned = re.sub(r":(?=\s*[~\-–—]|$)", "", cleaned)
    m = re.fullmatch(r"(\d{1,2})(?::(\d{1,2}))?\s*[~\-–—]\s*(\d{1,2})(?::(\d{1,2}))?", cleaned)
    if not m:
        return False, None, "형식이 올바르지 않습니다. `23~08`, `22:30~08:00` 또는 `OFF` 형태로 입력해 주세요."
    s_h = int(m.group(1))
    s_m = int(m.group(2) or 0)
    e_h = int(m.group(3))
    e_m = int(m.group(4) or 0)
    if not (0 <= s_h <= 23 and 0 <= e_h <= 23 and 0 <= s_m <= 59 and 0 <= e_m <= 59):
        return False, None, "시각은 시(0~23), 분(0~59) 범위로 입력해 주세요. (예: `22:30~08:00`)"
    if (s_h, s_m) == (e_h, e_m):
        return False, None, "시작 시각과 종료 시각은 서로 다르게 입력해 주세요. (예: `23~08`)"
    res_dict: dict[str, Any] = {"enabled": True, "start_hour": s_h, "end_hour": e_h}
    if s_m != 0 or e_m != 0:
        res_dict["start_minute"] = s_m
        res_dict["end_minute"] = e_m
    return (
        True,
        res_dict,
        f"{s_h:02d}:{s_m:02d} ~ {e_h:02d}:{e_m:02d} (KST)",
    )


def get_user_notify_dnd(data: dict, user_id: int | str) -> dict[str, Any]:
    u_prof = safe_get_dict(data, "user_profiles", str(user_id))
    raw = as_dict(u_prof.get("notify_dnd"))
    enabled = bool(raw.get("enabled", False))
    try:
        start_h = max(0, min(23, int(raw.get("start_hour", 23))))
    except Exception:
        start_h = 23
    try:
        start_m = max(0, min(59, int(raw.get("start_minute", 0))))
    except Exception:
        start_m = 0
    try:
        end_h = max(0, min(23, int(raw.get("end_hour", 8))))
    except Exception:
        end_h = 8
    try:
        end_m = max(0, min(59, int(raw.get("end_minute", 0))))
    except Exception:
        end_m = 0
    return {"enabled": enabled, "start_hour": start_h, "start_minute": start_m, "end_hour": end_h, "end_minute": end_m}


def set_user_notify_dnd(
    user_id: int | str,
    enabled: bool,
    start_hour: int = 23,
    end_hour: int = 8,
    user_name: str = "유저",
    *,
    start_minute: int = 0,
    end_minute: int = 0,
) -> dict[str, Any]:
    s_h = max(0, min(23, int(start_hour)))
    s_m = max(0, min(59, int(start_minute)))
    e_h = max(0, min(23, int(end_hour)))
    e_m = max(0, min(59, int(end_minute)))
    with _DATA_LOCK:
        data = load_data()
        prof = ensure_user_profile(data, str(user_id), user_name)
        dnd_cfg = {
            "enabled": bool(enabled) and ((s_h, s_m) != (e_h, e_m)),
            "start_hour": s_h,
            "start_minute": s_m,
            "end_hour": e_h,
            "end_minute": e_m,
        }
        prof["notify_dnd"] = dnd_cfg
        save_data(data)
        return dict(dnd_cfg)


def format_user_notify_dnd(dnd: dict | None, compact: bool = False) -> str:
    cfg = dnd if isinstance(dnd, dict) else {}
    if not cfg.get("enabled"):
        return "OFF" if compact else "꺼짐 (24시간 수신)"
    s_h = int(cfg.get("start_hour", 23) or 0)
    s_m = int(cfg.get("start_minute", 0) or 0)
    e_h = int(cfg.get("end_hour", 8) or 0)
    e_m = int(cfg.get("end_minute", 0) or 0)
    if compact:
        if s_m == 0 and e_m == 0:
            return f"{s_h:02d}~{e_h:02d}"
        return f"{s_h:02d}:{s_m:02d}~{e_h:02d}:{e_m:02d}"
    return f"{s_h:02d}:{s_m:02d} ~ {e_h:02d}:{e_m:02d} (KST)"


def is_in_user_dnd_window(data: dict, user_id: int | str, now_kst: datetime.datetime | None = None) -> bool:
    cfg = get_user_notify_dnd(data, user_id)
    if not cfg.get("enabled"):
        return False
    s_tot = int(cfg.get("start_hour", 23)) * 60 + int(cfg.get("start_minute", 0))
    e_tot = int(cfg.get("end_hour", 8)) * 60 + int(cfg.get("end_minute", 0))
    if s_tot == e_tot:
        return False
    now_dt = now_kst or datetime.datetime.now(KST)
    cur_tot = now_dt.hour * 60 + now_dt.minute
    if s_tot > e_tot:
        return cur_tot >= s_tot or cur_tot < e_tot
    return s_tot <= cur_tot < e_tot


def get_user_banner_notify_subs(data: dict, user_id: int | str) -> list[str]:
    u_prof = safe_get_dict(data, "user_profiles", str(user_id))
    raw = u_prof.get("banner_notify_subs")
    if not isinstance(raw, list):
        return []
    out: list[str] = []
    seen: set[str] = set()
    for item in raw:
        k = str(item or "").strip()
        if k in BANNER_NOTIFY_CATALOG and k not in seen:
            seen.add(k)
            out.append(k)
    return out


def set_user_banner_notify_subs(
    user_id: int | str,
    subs: list[str],
    user_name: str = "유저",
) -> tuple[list[str], dict[str, bool]]:
    valid: list[str] = []
    seen: set[str] = set()
    for item in subs or []:
        k = str(item or "").strip()
        if k in BANNER_NOTIFY_CATALOG and k not in seen:
            seen.add(k)
            valid.append(k)
    with _DATA_LOCK:
        data = load_data()
        prof = ensure_user_profile(data, str(user_id), user_name)
        prof["banner_notify_subs"] = valid
        prefs = as_dict(prof.get("personal_notify"))
        prefs["banner"] = bool(valid)
        prof["personal_notify"] = prefs
        save_data(data)
        updated_prefs = {
            k: bool(prefs.get(k, meta.get("default", True)))
            for k, meta in PERSONAL_NOTIFY_CATALOG.items()
        }
        return valid, updated_prefs


def enqueue_user_pending_notify_dm_in_data(
    data: dict,
    user_id: int | str,
    title: str,
    description: str,
    color_int: int = 0x38BDF8,
    dedup_key: str = "",
    footer: str = "",
) -> bool:
    """방해금지 시간대 동안 발생한 개인 DM을 지연 발송 큐에 저장합니다 (유저당 최대 10건)."""
    uid_str = str(user_id or "").strip()
    if not uid_str.isdigit():
        return False
    prof = ensure_user_profile(data, uid_str)
    raw_q = prof.get("pending_notify_dms")
    queue: list[dict] = [x for x in raw_q if isinstance(x, dict)] if isinstance(raw_q, list) else []
    d_key = str(dedup_key or "").strip()[:100]
    if d_key and any(x.get("dedup_key") == d_key for x in queue):
        return False
    queue.append({
        "title": str(title or "🔔 알림")[:256],
        "description": str(description or "")[:2000],
        "color": int(color_int),
        "dedup_key": d_key,
        "footer": str(footer or "")[:200],
        "created_at": time.time(),
    })
    if len(queue) > 10:
        queue = queue[-10:]
    prof["pending_notify_dms"] = queue
    return True


def pop_due_pending_notify_dms_in_data(
    data: dict,
    now_kst: datetime.datetime | None = None,
    limit: int = 40,
) -> list[tuple[str, dict]]:
    """방해금지 시간이 해제된 유저의 지연 DM 큐에서 발송할 알림을 꺼냅니다 (48시간 초과분 자동 폐기)."""
    now_ts = now_kst.timestamp() if now_kst is not None else time.time()
    cutoff = now_ts - 48 * 3600
    due: list[tuple[str, dict]] = []
    u_profs = as_dict(data.get("user_profiles"))
    for u_key, prof in u_profs.items():
        if not isinstance(prof, dict) or not str(u_key).isdigit():
            continue
        raw_q = prof.get("pending_notify_dms")
        if not isinstance(raw_q, list) or not raw_q:
            continue
        fresh_q = [
            x for x in raw_q
            if isinstance(x, dict) and float(x.get("created_at", now_ts) or 0) >= cutoff
        ]
        if len(fresh_q) != len(raw_q):
            prof["pending_notify_dms"] = fresh_q
        if not fresh_q:
            continue
        if is_in_user_dnd_window(data, u_key, now_kst=now_kst):
            continue
        remaining: list[dict] = []
        for idx, item in enumerate(fresh_q):
            if len(due) < limit:
                due.append((str(u_key), item))
            else:
                remaining = fresh_q[idx:]
                break
        prof["pending_notify_dms"] = remaining
        if len(due) >= limit:
            break
    return due


# ==========================================
# /설정 최근 사용 기능 MRU 추적
# ==========================================
def get_user_recent_dashboard_features(data: dict, user_id: int | str, limit: int = 5) -> list[str]:
    u_prof = safe_get_dict(data, "user_profiles", str(user_id))
    raw = u_prof.get("recent_dashboard_cbs")
    if not isinstance(raw, list):
        return []
    out: list[str] = []
    seen: set[str] = set()
    for cb_name in raw:
        s = str(cb_name or "").strip()
        if s and s not in seen:
            seen.add(s)
            out.append(s)
            if len(out) >= limit:
                break
    return out


def record_user_recent_dashboard_feature_in_data(
    data: dict,
    user_id: int | str,
    cb_name: str,
    user_name: str = "유저",
    limit: int = 5,
) -> list[str]:
    uid_str = str(user_id or "").strip()
    cb = str(cb_name or "").strip()
    if not uid_str.isdigit() or not cb:
        return []
    prof = ensure_user_profile(data, uid_str, user_name)
    prev = [str(x).strip() for x in (prof.get("recent_dashboard_cbs") or []) if isinstance(x, str) and str(x).strip()]
    updated = [cb] + [x for x in prev if x != cb]
    updated = updated[:max(1, int(limit))]
    prof["recent_dashboard_cbs"] = updated
    return updated


# ==========================================
# 할 일 (오늘 목표) 반복 루틴 (매일 · 평일 · 주말)
# ==========================================
RECURRING_TODO_SCHEDULES: dict[str, str] = {
    "daily": "매일 (월~일)",
    "weekday": "평일 (월~금)",
    "weekend": "주말 (토~일)",
}


def get_user_recurring_todos(data: dict, user_id: int | str) -> list[dict]:
    prof = safe_get_dict(data, "user_profiles", str(user_id))
    raw = as_dict(prof.get("todo")).get("recurring")
    return [dict(x) for x in raw if isinstance(x, dict) and x.get("text")] if isinstance(raw, list) else []


def add_user_recurring_todo(user_id: int | str, text: str, schedule: str = "daily", user_name: str = "유저") -> tuple[bool, str, list[dict]]:
    import uuid
    clean = str(text or "").strip()[:80]
    if not clean:
        return False, "❌ 반복할 목표 내용을 입력해 주세요.", []
    sched = schedule if schedule in RECURRING_TODO_SCHEDULES else "daily"
    with _DATA_LOCK:
        data = load_data()
        prof = ensure_user_profile(data, str(user_id), user_name)
        todo = ensure_user_todo_today(prof)
        rec = todo.get("recurring")
        if not isinstance(rec, list):
            rec = []
            todo["recurring"] = rec
        if len(rec) >= 12:
            return False, "⚠️ 반복 루틴은 최대 **12개**까지 등록할 수 있습니다.", list(rec)
        if any(isinstance(x, dict) and x.get("text") == clean for x in rec):
            return False, f"⚠️ `{clean}` 항목은 이미 반복 루틴에 등록되어 있습니다.", list(rec)
        rec.append({"id": f"rt_{uuid.uuid4().hex[:8]}", "text": clean, "schedule": sched})
        # 오늘 요일에 해당하면 새로 등록한 항목 1건만 오늘 목록에 즉시 추가 (삭제했던 다른 항목 부활 방지)
        wd = datetime.datetime.now(KST).weekday()
        cur_tasks = todo.setdefault("tasks", [])
        existing_texts = {
            str(t.get("title") or t.get("text") or "").strip()
            for t in cur_tasks
            if isinstance(t, dict)
        }
        if (sched == "daily" or (sched == "weekday" and wd < 5) or (sched == "weekend" and wd >= 5)):
            if clean not in existing_texts and len(cur_tasks) < 25:
                cur_tasks.append({"title": clean, "done": False, "recurring": True})
                sync_todo_history_today(todo)
        save_data(data)
        return True, f"✅ **`{clean}`** ({RECURRING_TODO_SCHEDULES[sched]}) 반복 루틴을 등록했습니다!", list(rec)


def remove_user_recurring_todo(user_id: int | str, rec_id: str) -> tuple[bool, str, list[dict]]:
    with _DATA_LOCK:
        data = load_data()
        prof = safe_get_dict(data, "user_profiles", str(user_id))
        todo = as_dict(prof.get("todo"))
        rec = todo.get("recurring")
        if not isinstance(rec, list):
            return False, "ℹ️ 삭제할 반복 루틴이 없습니다.", []
        before = len(rec)
        new_rec = [x for x in rec if not (isinstance(x, dict) and str(x.get("id")) == str(rec_id))]
        todo["recurring"] = new_rec
        if len(new_rec) == before:
            return False, "❌ 해당 반복 루틴을 찾을 수 없습니다.", list(new_rec)
        save_data(data)
        return True, "🗑️ 반복 루틴을 삭제했습니다.", list(new_rec)


def ensure_daily_recurring_todos(data: dict, user_id: int | str, today_str: Optional[str] = None) -> int:
    """오늘 날짜(KST)에 해당하는 반복 루틴 항목을 오늘 할 일(tasks)에 자동 주입합니다."""
    eff_today = today_str or get_today_str()
    prof = ensure_user_profile(data, str(user_id), "유저")
    todo = ensure_dict_path(prof, "todo")
    before = len(todo.get("tasks") or []) if todo.get("date") == eff_today else 0
    todo["recurring_applied_date"] = ""
    ensure_user_todo_today(prof, today_override=eff_today)
    after = len(todo.get("tasks") or [])
    return max(0, after - before)


# ==========================================
# 봇 주인 전용 7일 사용량 · 오류 · 경제/가챠 운영 리포트 · 점검 모드 · 일별 백업
# ==========================================
_OPS_USAGE_BUFFER: dict[str, dict[str, int]] = {}  # {YYYY-MM-DD: {feature_name: count}}
_OPS_ERROR_BUFFER: dict[str, int] = {}             # {YYYY-MM-DD: error_count}
_OPS_ACTIVE_USERS: dict[str, set[int]] = {}        # {YYYY-MM-DD: {uid, ...}}
_OPS_RECENT_ERRORS: list[dict[str, Any]] = []      # [{key, where, err_type, msg, count, last_at}]
_OPS_HYDRATED_FROM_DB: bool = False
_OPS_EVENT_COUNTER: int = 0
_OPS_LOCK = threading.Lock()


def _hydrate_ops_metrics_from_data_unlocked(data: dict) -> None:
    """DB의 ops_metrics 섹션과 인메모리 카운터를 양방향 병합합니다 (_OPS_LOCK 내부에서 호출)."""
    global _OPS_HYDRATED_FROM_DB
    if not isinstance(data, dict):
        return
    ops = data.get("ops_metrics")
    if not isinstance(ops, dict):
        _OPS_HYDRATED_FROM_DB = True
        return
    if not _OPS_HYDRATED_FROM_DB:
        db_usage = ops.get("usage")
        if isinstance(db_usage, dict):
            for day_k, f_map in db_usage.items():
                if isinstance(f_map, dict):
                    cur_map = _OPS_USAGE_BUFFER.setdefault(str(day_k), {})
                    for fk, cnt in f_map.items():
                        cur_map[str(fk)] = max(int(cur_map.get(str(fk), 0)), int(cnt or 0))
        db_err = ops.get("errors")
        if isinstance(db_err, dict):
            for day_k, cnt in db_err.items():
                _OPS_ERROR_BUFFER[str(day_k)] = max(int(_OPS_ERROR_BUFFER.get(str(day_k), 0)), int(cnt or 0))
        db_users = ops.get("active_users")
        if isinstance(db_users, dict):
            for day_k, u_list in db_users.items():
                if isinstance(u_list, (list, set)):
                    u_set = _OPS_ACTIVE_USERS.setdefault(str(day_k), set())
                    for u in u_list:
                        try:
                            u_set.add(int(u))
                        except Exception:
                            pass
        db_recent = ops.get("recent_errors")
        if isinstance(db_recent, list) and not _OPS_RECENT_ERRORS:
            for item in db_recent[:15]:
                if isinstance(item, dict) and item.get("key"):
                    _OPS_RECENT_ERRORS.append(dict(item))
        _OPS_HYDRATED_FROM_DB = True


def _sync_ops_metrics_into_data(data: dict) -> None:
    """인메모리 운영 지표(_OPS_USAGE_BUFFER 등)를 data['ops_metrics']에 동기화합니다."""
    global _OPS_DIRTY
    if not isinstance(data, dict):
        return
    with _OPS_LOCK:
        _hydrate_ops_metrics_from_data_unlocked(data)
        cutoff_days = sorted(_OPS_USAGE_BUFFER.keys())[-14:] if len(_OPS_USAGE_BUFFER) > 14 else list(_OPS_USAGE_BUFFER.keys())
        keep_set = set(cutoff_days) | set(sorted(_OPS_ERROR_BUFFER.keys())[-14:])
        usage_out: dict[str, dict[str, int]] = {}
        users_out: dict[str, list[int]] = {}
        err_out: dict[str, int] = {}
        for dk in sorted(keep_set)[-14:]:
            if dk in _OPS_USAGE_BUFFER:
                usage_out[dk] = {str(k): int(v) for k, v in _OPS_USAGE_BUFFER[dk].items() if int(v) > 0}
            if dk in _OPS_ACTIVE_USERS:
                users_out[dk] = sorted(int(u) for u in list(_OPS_ACTIVE_USERS[dk])[:5000])
            if dk in _OPS_ERROR_BUFFER:
                err_out[dk] = int(_OPS_ERROR_BUFFER[dk])
        data["ops_metrics"] = {
            "usage": usage_out,
            "active_users": users_out,
            "errors": err_out,
            "recent_errors": [dict(x) for x in _OPS_RECENT_ERRORS[:15]],
        }
        _OPS_DIRTY = False


def record_feature_usage(feature_name: str, user_id: int = 0) -> None:
    """7일 롤링 기능 사용량 카운터를 갱신하고 주기적으로 DB 저장 큐에 반영합니다."""
    global _OPS_EVENT_COUNTER, _PERSIST_Dirty, _PERSIST_WORKER_RUNNING, _OPS_DIRTY
    fname = str(feature_name or "").strip()[:60]
    if not fname:
        return
    today = get_today_str()
    should_persist = False
    with _DATA_LOCK:
        with _OPS_LOCK:
            if isinstance(_DATA_CACHE, dict) and not _OPS_HYDRATED_FROM_DB:
                _hydrate_ops_metrics_from_data_unlocked(_DATA_CACHE)
            day_map = _OPS_USAGE_BUFFER.setdefault(today, {})
            day_map[fname] = day_map.get(fname, 0) + 1
            _OPS_DIRTY = True
            if user_id:
                _OPS_ACTIVE_USERS.setdefault(today, set()).add(int(user_id))
            if len(_OPS_USAGE_BUFFER) > 14:
                for old_k in sorted(_OPS_USAGE_BUFFER.keys())[:-14]:
                    _OPS_USAGE_BUFFER.pop(old_k, None)
                    _OPS_ACTIVE_USERS.pop(old_k, None)
                    _OPS_ERROR_BUFFER.pop(old_k, None)
            _OPS_EVENT_COUNTER += 1
            if _OPS_EVENT_COUNTER >= 25:
                _OPS_EVENT_COUNTER = 0
                should_persist = True
    if should_persist and isinstance(_DATA_CACHE, dict):
        with _FIREBASE_SYNC_LOCK:
            _PERSIST_Dirty = True
            _ensure_persist_worker_started_locked()


def record_runtime_error(where: str = "", error: Any = None) -> None:
    """런타임 오류 발생 건수 및 최근 오류 상세 요약(발생 위치·예외 종류·시각)을 기록합니다."""
    global _PERSIST_Dirty, _OPS_DIRTY
    today = get_today_str()
    now_str = datetime.datetime.now(KST).strftime("%m-%d %H:%M:%S")
    loc = str(where or "runtime").strip()[:60]
    if error is not None:
        err_type = type(error).__name__ if not isinstance(error, str) else "Error"
        err_msg = redact_secrets(str(error)).strip().splitlines()[0][:140] if str(error).strip() else err_type
    else:
        err_type = "RuntimeError"
        err_msg = ""

    with _DATA_LOCK:
        with _OPS_LOCK:
            if isinstance(_DATA_CACHE, dict) and not _OPS_HYDRATED_FROM_DB:
                _hydrate_ops_metrics_from_data_unlocked(_DATA_CACHE)
            _OPS_ERROR_BUFFER[today] = _OPS_ERROR_BUFFER.get(today, 0) + 1
            _OPS_DIRTY = True
            if where or error is not None:
                sig_key = f"{loc}:{err_type}:{err_msg[:40]}"
                found = None
                for item in _OPS_RECENT_ERRORS:
                    if item.get("key") == sig_key:
                        found = item
                        break
                if found is not None:
                    found["count"] = int(found.get("count", 1)) + 1
                    found["last_at"] = now_str
                    found["msg"] = err_msg or found.get("msg", "")
                    _OPS_RECENT_ERRORS.remove(found)
                    _OPS_RECENT_ERRORS.insert(0, found)
                else:
                    _OPS_RECENT_ERRORS.insert(
                        0,
                        {
                            "key": sig_key,
                            "where": loc,
                            "err_type": err_type,
                            "msg": err_msg,
                            "count": 1,
                            "last_at": now_str,
                        },
                    )
                    if len(_OPS_RECENT_ERRORS) > 15:
                        del _OPS_RECENT_ERRORS[15:]

    if isinstance(_DATA_CACHE, dict):
        with _FIREBASE_SYNC_LOCK:
            _PERSIST_Dirty = True
            _ensure_persist_worker_started_locked()


def clear_recent_runtime_errors() -> int:
    """최근 오류 로그 목록을 초기화합니다."""
    with _DATA_LOCK:
        data = load_data()
        with _OPS_LOCK:
            cleared = len(_OPS_RECENT_ERRORS)
            _OPS_RECENT_ERRORS.clear()
        ops = data.get("ops_metrics")
        if isinstance(ops, dict):
            ops["recent_errors"] = []
        save_data(data)
        return cleared


def build_owner_ops_report(data: dict, bot_guilds: Optional[list] = None) -> dict:
    """최근 7일간 기능 사용량 TOP 10, 활성 유저, 오류 건수, 최근 에러 TOP 5 및 가챠·경제 지표를 종합 집계합니다."""
    now_dt = datetime.datetime.now(KST)
    last7_days = [(now_dt - datetime.timedelta(days=i)).strftime("%Y-%m-%d") for i in range(7)]

    feature_totals: dict[str, int] = {}
    active_uids: set[int] = set()
    err_7d = 0
    recent_errors_out: list[dict[str, Any]] = []
    with _OPS_LOCK:
        _hydrate_ops_metrics_from_data_unlocked(data)
        for d in last7_days:
            for fk, cnt in _OPS_USAGE_BUFFER.get(d, {}).items():
                feature_totals[fk] = feature_totals.get(fk, 0) + int(cnt)
            active_uids.update(_OPS_ACTIVE_USERS.get(d, set()))
            err_7d += int(_OPS_ERROR_BUFFER.get(d, 0))
        recent_errors_out = [dict(x) for x in _OPS_RECENT_ERRORS[:8]]

    top_features = sorted(feature_totals.items(), key=lambda x: -x[1])[:10]

    # 경제 & 가챠 지표 집계
    u_profs = as_dict(data.get("user_profiles"))
    total_users = len(u_profs)
    total_crystals = sum(int(v.get("crystals", 0) or 0) for v in u_profs.values() if isinstance(v, dict))

    total_fish_gold = 0
    for g_map in as_dict(data.get("fishing_users")).values():
        if isinstance(g_map, dict):
            for fu in g_map.values():
                if isinstance(fu, dict):
                    total_fish_gold += int(fu.get("gold", 0) or 0)

    def _sum_pulls(bucket_name: str) -> tuple[int, int]:
        pulls = 0
        player_ids: set[str] = set()
        for g_map in as_dict(data.get(bucket_name)).values():
            if isinstance(g_map, dict):
                for u_key, u_obj in g_map.items():
                    if isinstance(u_obj, dict):
                        p = (
                            get_proseka_user_total_pulls(u_obj)
                            if bucket_name == "gacha_users"
                            else int(u_obj.get("total_pulls", 0) or 0)
                        )
                        if p > 0:
                            pulls += p
                            player_ids.add(str(u_key))
        return pulls, len(player_ids)

    sek_pulls, sek_players = _sum_pulls("gacha_users")
    gi_pulls, gi_players = _sum_pulls("genshin_users")
    hsr_pulls, hsr_players = _sum_pulls("hsr_users")

    guild_rows = []
    if bot_guilds:
        for g in bot_guilds:
            g_id = str(getattr(g, "id", 0))
            m_cnt = int(getattr(g, "member_count", 0) or 0)
            g_att = len(as_dict(as_dict(data.get("guild_attendance")).get(g_id)))
            guild_rows.append((str(getattr(g, "name", g_id))[:24], m_cnt, g_att))
        guild_rows.sort(key=lambda r: (-r[2], -r[1]))

    maint = get_maintenance_mode(data)
    snapshots = list_db_snapshots()

    return {
        "top_features": top_features,
        "total_calls_7d": sum(feature_totals.values()),
        "active_users_7d": len(active_uids),
        "errors_7d": err_7d,
        "recent_errors": recent_errors_out,
        "total_users": total_users,
        "total_crystals": total_crystals,
        "total_fish_gold": total_fish_gold,
        "sekai_pulls": sek_pulls,
        "sekai_players": sek_players,
        "genshin_pulls": gi_pulls,
        "genshin_players": gi_players,
        "hsr_pulls": hsr_pulls,
        "hsr_players": hsr_players,
        "top_guilds": guild_rows[:5],
        "guild_count": len(bot_guilds) if bot_guilds is not None else 0,
        "maintenance": maint,
        "snapshot_count": len(snapshots),
        "latest_snapshot": snapshots[0] if snapshots else None,
    }


def build_owner_web_dashboard_payload(
    data: dict,
    *,
    bot: Any = None,
    bot_guilds: Optional[list] = None,
    version_sha: str = "",
    version_title: str = "",
) -> dict[str, Any]:
    """웹 봇 주인 대시보드 API(/api/owner/dashboard)용 실시간 상태·사용량·서버 참여 현황 JSON 페이로드를 생성합니다."""
    import sys

    now_dt = datetime.datetime.now(KST)
    guilds_list = list(bot_guilds) if bot_guilds is not None else (list(getattr(bot, "guilds", None) or []) if bot is not None else [])
    report = build_owner_ops_report(data, bot_guilds=guilds_list)

    # 최근 7일 일자별 호출·활성 유저·오류 시계열 (오래된 날짜 -> 오늘 순)
    last7_asc = [(now_dt - datetime.timedelta(days=i)).strftime("%Y-%m-%d") for i in range(6, -1, -1)]
    daily_series: list[dict[str, Any]] = []
    with _OPS_LOCK:
        _hydrate_ops_metrics_from_data_unlocked(data)
        for day_k in last7_asc:
            day_usage = _OPS_USAGE_BUFFER.get(day_k, {})
            day_users = _OPS_ACTIVE_USERS.get(day_k, set())
            day_errs = int(_OPS_ERROR_BUFFER.get(day_k, 0) or 0)
            daily_series.append({
                "date": day_k,
                "label": day_k[5:].replace("-", "/"),
                "calls": int(sum(int(v or 0) for v in day_usage.values())),
                "active_users": len(day_users),
                "errors": day_errs,
            })

    # 현재 음성 연결 중인 서버 ID 수집
    active_voice_gids: set[str] = set()
    if bot is not None:
        for vc in (getattr(bot, "voice_clients", None) or []):
            vc_guild = getattr(vc, "guild", None)
            if vc_guild is not None and getattr(vc_guild, "id", None):
                active_voice_gids.add(str(vc_guild.id))

    # 참여 서버 전체 목록 (출석 활성 순 -> 멤버 많은 순 -> 이름 순)
    att_root = as_dict(data.get("guild_attendance"))
    toggles_root = as_dict(data.get("guild_feature_toggles"))
    guilds_out: list[dict[str, Any]] = []
    for g in guilds_list:
        gid_str = str(getattr(g, "id", 0))
        icon_obj = getattr(g, "icon", None)
        raw_icon = str(getattr(icon_obj, "url", "") or "") if icon_obj is not None else ""
        icon_url = raw_icon if raw_icon.startswith("https://cdn.discordapp.com/") else ""
        t_map = as_dict(toggles_root.get(gid_str))
        disabled_cnt = sum(1 for v in t_map.values() if v is False)
        guilds_out.append({
            "id": gid_str,
            "name": str(getattr(g, "name", gid_str))[:80],
            "member_count": int(getattr(g, "member_count", 0) or 0),
            "attendance_users": len(as_dict(att_root.get(gid_str))),
            "icon_url": icon_url,
            "boost_level": int(getattr(g, "premium_tier", 0) or 0),
            "voice_connected": gid_str in active_voice_gids,
            "disabled_features_count": disabled_cnt,
        })
    guilds_out.sort(key=lambda r: (-r["attendance_users"], -r["member_count"], r["name"].lower()))

    # 실시간 런타임 상태
    ready = False
    if bot is not None and callable(getattr(bot, "is_ready", None)):
        try:
            ready = bool(bot.is_ready())
        except Exception:
            ready = False

    latency_ms: Optional[float] = None
    if bot is not None:
        raw_lat = getattr(bot, "latency", None)
        if isinstance(raw_lat, (int, float)) and not isinstance(raw_lat, bool) and math.isfinite(raw_lat) and raw_lat >= 0:
            latency_ms = round(float(raw_lat) * 1000.0, 1)

    uptime_sec = 0
    started_at_str = ""
    st = getattr(bot, "start_time", None) if bot is not None else None
    if isinstance(st, datetime.datetime):
        st_kst = st.replace(tzinfo=KST) if st.tzinfo is None else st.astimezone(KST)
        uptime_sec = max(0, int((now_dt - st_kst).total_seconds()))
        started_at_str = st_kst.strftime("%Y-%m-%d %H:%M:%S KST")

    bot_user = getattr(bot, "user", None) if bot is not None else None
    bot_name = str(getattr(bot_user, "display_name", None) or getattr(bot_user, "name", None) or "norosi")[:60]
    raw_avatar = str(getattr(getattr(bot_user, "display_avatar", None), "url", "") or "") if bot_user is not None else ""
    bot_avatar_url = raw_avatar if raw_avatar.startswith("https://cdn.discordapp.com/") else ""

    if report["maintenance"]["enabled"]:
        status_key = "maintenance"
    elif ready:
        status_key = "online"
    elif bot is not None:
        status_key = "standby"
    else:
        status_key = "standby"

    loaded_cogs = len(getattr(bot, "cogs", None) or {}) if bot is not None else 0
    safe_recent_errors = []
    for err in report.get("recent_errors", []):
        if isinstance(err, dict):
            safe_recent_errors.append({
                "where": str(err.get("where") or "runtime")[:60],
                "err_type": str(err.get("err_type") or "Error")[:40],
                "msg": redact_secrets(str(err.get("msg") or ""))[:180],
                "count": int(err.get("count", 1) or 1),
                "last_at": str(err.get("last_at") or "")[:32],
            })

    return {
        "mode": "live",
        "auth_required": bool((os.getenv("OWNER_DASHBOARD_TOKEN") or "").strip()),
        "realtime": {
            "status": status_key,
            "ready": ready,
            "latency_ms": latency_ms,
            "uptime_sec": uptime_sec,
            "started_at": started_at_str,
            "loaded_cogs": loaded_cogs,
            "expected_cogs": 18,
            "voice_connections": len(active_voice_gids),
            "total_members": sum(g["member_count"] for g in guilds_out),
            "total_attendance_users": sum(g["attendance_users"] for g in guilds_out),
            "bot_name": bot_name,
            "bot_avatar_url": bot_avatar_url,
            "version_sha": str(version_sha or "")[:7],
            "version_title": str(version_title or "")[:120],
            "python_version": f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}",
            "discord_py_version": str(getattr(discord, "__version__", "")),
            "server_time_kst": now_dt.strftime("%Y-%m-%d %H:%M:%S KST"),
        },
        "usage": {
            "total_calls_7d": int(report["total_calls_7d"]),
            "today_calls": daily_series[-1]["calls"] if daily_series else 0,
            "active_users_7d": int(report["active_users_7d"]),
            "today_active_users": daily_series[-1]["active_users"] if daily_series else 0,
            "errors_7d": int(report["errors_7d"]),
            "today_errors": daily_series[-1]["errors"] if daily_series else 0,
            "daily_series": daily_series,
            "top_features": [{"name": str(k), "count": int(v)} for k, v in report["top_features"]],
        },
        "economy": {
            "total_users": int(report["total_users"]),
            "total_crystals": int(report["total_crystals"]),
            "total_fish_gold": int(report["total_fish_gold"]),
            "sekai_pulls": int(report["sekai_pulls"]),
            "sekai_players": int(report["sekai_players"]),
            "genshin_pulls": int(report["genshin_pulls"]),
            "genshin_players": int(report["genshin_players"]),
            "hsr_pulls": int(report["hsr_pulls"]),
            "hsr_players": int(report["hsr_players"]),
        },
        "guilds": guilds_out,
        "guild_count": len(guilds_out) if (bot is not None or bot_guilds is not None) else int(report["guild_count"]),
        "maintenance": report["maintenance"],
        "snapshots": {
            "count": int(report["snapshot_count"]),
            "latest": (
                {k: v for k, v in report["latest_snapshot"].items() if k != "path"}
                if isinstance(report.get("latest_snapshot"), dict)
                else report.get("latest_snapshot")
            ),
        },
        "recent_errors": safe_recent_errors,
    }


def get_maintenance_mode(data: Optional[dict] = None) -> dict[str, Any]:
    """현재 점검 모드 설정(enabled, reason, eta, started_at)을 반환합니다."""
    d = data if isinstance(data, dict) else get_cached_data_ro()
    settings = as_dict(d.get("settings"))
    m = as_dict(settings.get("maintenance_mode"))
    return {
        "enabled": bool(m.get("enabled", False)),
        "reason": str(m.get("reason") or "시스템 업데이트 및 데이터 안정화 점검").strip()[:200],
        "eta": str(m.get("eta") or "잠시 후").strip()[:80],
        "started_at": str(m.get("started_at") or "").strip(),
    }


def set_maintenance_mode(enabled: bool, reason: str = "", eta: str = "") -> dict[str, Any]:
    """봇 점검 모드를 켜거나 끕니다 (점검 중에는 봇 주인 외 모든 명령/버튼 상호작용을 안전하게 대기 안내)."""
    with _DATA_LOCK:
        data = load_data()
        settings = ensure_dict_path(data, "settings")
        cur = as_dict(settings.get("maintenance_mode"))
        now_str = datetime.datetime.now(KST).strftime("%Y-%m-%d %H:%M:%S KST")
        new_state = {
            "enabled": bool(enabled),
            "reason": str(reason or cur.get("reason") or "시스템 업데이트 및 데이터 안정화 점검").strip()[:200],
            "eta": str(eta or cur.get("eta") or "약 5~10분 내").strip()[:80],
            "started_at": now_str if enabled else "",
        }
        settings["maintenance_mode"] = new_state
        save_data(data)
        return dict(new_state)


def get_backups_dir() -> str:
    base_dir = os.path.dirname(os.path.abspath(DATA_FILE))
    b_dir = os.path.join(base_dir, "backups")
    os.makedirs(b_dir, exist_ok=True)
    return b_dir


def create_daily_db_snapshot(tag: str = "", keep_days: int = 10) -> dict[str, Any]:
    """현재 DB의 압축 스냅샷(backups/ddays_YYYY-MM-DD[_tag].json.gz)을 생성하고 오래된 백업을 정리합니다."""
    import gzip

    with _DATA_LOCK:
        data = load_data()
        _sync_ops_metrics_into_data(data)
        raw_bytes = json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode("utf-8")

    b_dir = get_backups_dir()
    date_part = datetime.datetime.now(KST).strftime("%Y-%m-%d")
    clean_tag = re.sub(r"[^a-zA-Z0-9_-]", "", str(tag or "").strip())[:24]
    fname = f"ddays_{date_part}_{clean_tag}.json.gz" if clean_tag else f"ddays_{date_part}.json.gz"
    full_path = os.path.join(b_dir, fname)

    with gzip.open(full_path, "wb", compresslevel=6) as gz:
        gz.write(raw_bytes)
    try:
        os.chmod(full_path, 0o600)
    except OSError:
        pass

    # 오래된 스냅샷 정리
    all_files = sorted(
        [
            os.path.join(b_dir, f)
            for f in os.listdir(b_dir)
            if f.startswith("ddays_") and f.endswith(".json.gz")
        ],
        key=lambda p: os.path.getmtime(p),
        reverse=True,
    )
    removed = 0
    for old_p in all_files[max(3, keep_days):]:
        try:
            os.remove(old_p)
            removed += 1
        except OSError:
            pass

    size_kb = round(os.path.getsize(full_path) / 1024, 1)
    return {
        "ok": True,
        "filename": fname,
        "path": full_path,
        "size_kb": size_kb,
        "raw_kb": round(len(raw_bytes) / 1024, 1),
        "removed_old": removed,
        "total_snapshots": max(1, len(all_files) - removed),
    }


def list_db_snapshots() -> list[dict[str, Any]]:
    """보관 중인 압축 스냅샷 목록을 최신순으로 반환합니다."""
    b_dir = get_backups_dir()
    out: list[dict[str, Any]] = []
    try:
        for f in os.listdir(b_dir):
            if f.startswith("ddays_") and f.endswith(".json.gz"):
                p = os.path.join(b_dir, f)
                if os.path.isfile(p):
                    st = os.stat(p)
                    dt_str = datetime.datetime.fromtimestamp(st.st_mtime, tz=KST).strftime("%Y-%m-%d %H:%M")
                    out.append(
                        {
                            "filename": f,
                            "path": p,
                            "size_kb": round(st.st_size / 1024, 1),
                            "mtime": st.st_mtime,
                            "updated_at": dt_str,
                            "mtime_kst": dt_str,
                        }
                    )
        out.sort(key=lambda x: -x["mtime"])
    except Exception:
        pass
    return out


def restore_db_from_snapshot(filename: str) -> dict[str, Any]:
    """지정한 스냅샷 파일(backups/ddays_*.json.gz)로부터 DB를 복원합니다."""
    import gzip

    clean_name = os.path.basename(str(filename or "").strip())
    if not clean_name.startswith("ddays_") or not clean_name.endswith(".json.gz"):
        return {"ok": False, "error": "유효한 스냅샷 파일명이 아닙니다."}
    b_dir = get_backups_dir()
    full_path = os.path.join(b_dir, clean_name)
    if not os.path.isfile(full_path):
        return {"ok": False, "error": f"스냅샷 파일({clean_name})을 찾을 수 없습니다."}

    try:
        with gzip.open(full_path, "rb") as gz:
            raw_json = gz.read().decode("utf-8")
        parsed = json.loads(raw_json)
        if not isinstance(parsed, dict):
            return {"ok": False, "error": "스냅샷 JSON 최상위 구조가 올바르지 않습니다."}
    except Exception as e:
        return {"ok": False, "error": f"스냅샷 파일 압축 해제 실패: {redact_secrets(str(e))[:120]}"}

    # 복원 직전 현재 상태 안전 백업
    try:
        create_daily_db_snapshot(tag="pre_restore")
    except Exception:
        pass

    with _DATA_LOCK:
        global _DATA_CACHE, _OPS_HYDRATED_FROM_DB, _OPS_DIRTY
        _DATA_CACHE = normalize_data(parsed)
        with _OPS_LOCK:
            _OPS_USAGE_BUFFER.clear()
            _OPS_ERROR_BUFFER.clear()
            _OPS_ACTIVE_USERS.clear()
            _OPS_RECENT_ERRORS.clear()
            _OPS_DIRTY = False
            _OPS_HYDRATED_FROM_DB = False
            _hydrate_ops_metrics_from_data_unlocked(_DATA_CACHE)
        save_data(_DATA_CACHE)
        user_count = len(as_dict(_DATA_CACHE.get("user_profiles")))
        top_keys = len(_DATA_CACHE)

    return {
        "ok": True,
        "filename": clean_name,
        "user_count": user_count,
        "top_keys": top_keys,
    }


def adjust_user_currency_by_owner(
    user_id: int | str,
    crystals_delta: int = 0,
    gold_delta: int = 0,
    guild_id: int | str = 0,
    user_name: str = "",
) -> dict[str, Any]:
    """봇 주인이 특정 유저의 크리스탈(💎) 또는 낚시 골드(🪙)를 지급/차감합니다."""
    uid_s = str(user_id).strip()
    gid_s = str(guild_id or GLOBAL_GACHA_BUCKET).strip()
    with _DATA_LOCK:
        data = load_data()
        prof = ensure_user_profile(data, uid_s, user_name or f"유저({uid_s})")
        before_c = int(prof.get("crystals", 0) or 0)
        after_c = max(0, before_c + int(crystals_delta))
        prof["crystals"] = after_c

        before_g = 0
        after_g = 0
        if gold_delta != 0 or gid_s:
            import fishing_core
            fu = fishing_core.ensure_fishing_user(data, int(gid_s) if gid_s.isdigit() else 0, int(uid_s) if uid_s.isdigit() else 0, user_name or f"유저({uid_s})")
            before_g = int(fu.get("gold", 0) or 0)
            after_g = max(0, before_g + int(gold_delta))
            fu["gold"] = after_g

        save_data(data)
        resolved_name = str(prof.get("user_name") or user_name or f"유저({uid_s})")
        return {
            "ok": True,
            "user_id": uid_s,
            "user_name": resolved_name,
            "old_crystals": before_c,
            "new_crystals": after_c,
            "old_gold": before_g,
            "new_gold": after_g,
            "before_crystals": before_c,
            "after_crystals": after_c,
            "before_gold": before_g,
            "after_gold": after_g,
        }


# ==========================================
# 서버별 생일 등록 & 레거시('하은이 놀이터') 자동 마이그레이션 헬퍼
# ==========================================
LEGACY_BIRTHDAY_DEFAULT_GUILD_NAME = "하은이 놀이터"


def is_legacy_birthday_default_guild_name(guild_name: Optional[str]) -> bool:
    """레거시 전역 생일 데이터의 원 소속 서버('하은이 놀이터') 이름인지 판별합니다."""
    if not guild_name:
        return False
    norm_space = " ".join(str(guild_name).strip().split())
    norm_compact = re.sub(r"\s+", "", norm_space)
    target_compact = re.sub(r"\s+", "", LEGACY_BIRTHDAY_DEFAULT_GUILD_NAME)
    return norm_space == LEGACY_BIRTHDAY_DEFAULT_GUILD_NAME or norm_compact == target_compact


def migrate_legacy_birthdays_to_guild_in_data(
    data: dict,
    target_guild_id: int | str,
    target_guild_name: Optional[str] = None,
) -> int:
    """레거시 최상위 data['birthdays'] 항목을 지정 서버(기본: 하은이 놀이터)의 guild_birthdays로 무손실 이관합니다."""
    gid_str = str(target_guild_id or "").strip()
    if not gid_str or not gid_str.isdigit() or int(gid_str) <= 0:
        return 0
    gid_int = int(gid_str)
    legacy = data.get("birthdays")
    moved = 0
    if isinstance(legacy, dict) and legacy:
        gb = ensure_dict_path(data, "guild_birthdays")
        g_map = ensure_dict_path(gb, gid_str)
        for u_key, b_info in list(legacy.items()):
            if not isinstance(b_info, dict) or "month" not in b_info or "day" not in b_info:
                legacy.pop(u_key, None)
                continue
            u_str = str(u_key).strip()
            if u_str not in g_map:
                entry = copy.deepcopy(b_info)
                entry["guild_id"] = gid_int
                if "user_id" not in entry and u_str.isdigit():
                    entry["user_id"] = int(u_str)
                g_map[u_str] = entry
                moved += 1
            legacy.pop(u_key, None)
    settings = ensure_dict_path(data, "settings")
    if moved > 0 or not settings.get("legacy_birthdays_migrated_guild_id"):
        settings["legacy_birthdays_migrated_guild_id"] = gid_int
        settings["legacy_birthdays_migrated_guild_name"] = str(target_guild_name or LEGACY_BIRTHDAY_DEFAULT_GUILD_NAME)
    return moved


def maybe_migrate_legacy_birthdays_for_guild_in_data(data: dict, guild: Any) -> int:
    """주어진 길드가 '하은이 놀이터'(또는 기존 이관 대상 길드)이고 미이관 레거시 생일이 남아 있으면 즉시 이관합니다."""
    if guild is None:
        return 0
    legacy = data.get("birthdays")
    if not isinstance(legacy, dict) or not legacy:
        return 0
    gid = getattr(guild, "id", None)
    gname = getattr(guild, "name", None)
    if not gid:
        return 0
    migrated_gid = as_dict(data.get("settings")).get("legacy_birthdays_migrated_guild_id")
    if is_legacy_birthday_default_guild_name(gname) or (migrated_gid and str(migrated_gid) == str(gid)):
        return migrate_legacy_birthdays_to_guild_in_data(data, gid, gname)
    return 0


def migrate_legacy_birthdays_for_guilds_in_data(data: dict, guilds: Any) -> tuple[int, Optional[int], Optional[str]]:
    """봇이 참여 중인 길드 목록에서 '하은이 놀이터' 서버를 찾아 레거시 생일 데이터를 일괄 이관합니다."""
    legacy = data.get("birthdays")
    if not isinstance(legacy, dict) or not legacy:
        return 0, None, None
    migrated_gid = as_dict(data.get("settings")).get("legacy_birthdays_migrated_guild_id")
    target_guild = None
    for g in (guilds or ()):
        if is_legacy_birthday_default_guild_name(getattr(g, "name", None)):
            target_guild = g
            break
    if target_guild is None and migrated_gid:
        for g in (guilds or ()):
            if str(getattr(g, "id", "")) == str(migrated_gid):
                target_guild = g
                break
    if target_guild is None:
        return 0, None, None
    moved = migrate_legacy_birthdays_to_guild_in_data(data, target_guild.id, getattr(target_guild, "name", None))
    return moved, int(target_guild.id), str(getattr(target_guild, "name", "") or LEGACY_BIRTHDAY_DEFAULT_GUILD_NAME)


def get_guild_birthdays_map(
    data: dict,
    guild_id: int | str | None,
    guild_name: Optional[str] = None,
) -> dict[str, dict]:
    """특정 서버에 등록된 생일 맵({user_id_str: entry})을 반환합니다. 타 서버 생일과는 완전히 분리됩니다."""
    out: dict[str, dict] = {}
    gid_str = str(guild_id).strip() if guild_id else ""
    if gid_str and gid_str != "0":
        gb_map = safe_get_dict(data, "guild_birthdays", gid_str)
        for u_key, b_info in gb_map.items():
            if isinstance(b_info, dict) and "month" in b_info and "day" in b_info:
                out[str(u_key)] = b_info

    legacy = as_dict(data.get("birthdays"))
    if legacy:
        migrated_gid = as_dict(data.get("settings")).get("legacy_birthdays_migrated_guild_id")
        is_default_legacy_guild = (
            is_legacy_birthday_default_guild_name(guild_name)
            or (bool(migrated_gid) and gid_str == str(migrated_gid))
        )
        # 원 소속 서버('하은이 놀이터'), DM 컨텍스트(gid 없음), 또는 구 스키마 단독 픽스처(guild_name=None & guild_birthdays 미존재)만 레거시 폴백 허용
        allow_raw_fixture_fallback = (
            guild_name is None
            and "guild_birthdays" not in data
            and not migrated_gid
        )
        if is_default_legacy_guild or not gid_str or gid_str == "0" or allow_raw_fixture_fallback:
            for u_key, b_info in legacy.items():
                if str(u_key) not in out and isinstance(b_info, dict) and "month" in b_info and "day" in b_info:
                    out[str(u_key)] = b_info
    return out


def get_user_birthday_in_guild(
    data: dict,
    guild_id: int | str | None,
    user_id: int | str,
    guild_name: Optional[str] = None,
) -> Optional[dict]:
    """특정 서버에서 해당 유저의 생일 등록 정보를 조회합니다."""
    b_map = get_guild_birthdays_map(data, guild_id, guild_name=guild_name)
    info = b_map.get(str(user_id).strip())
    return info if isinstance(info, dict) else None


def set_guild_birthday_in_data(
    data: dict,
    guild_id: int | str,
    user_id: int | str,
    user_name: str,
    month: int,
    day: int,
    memo: str = "",
    guild_name: Optional[str] = None,
) -> dict:
    """특정 서버의 유저 생일 정보를 저장(등록/수정)합니다."""
    gid_str = str(guild_id).strip()
    gid_int = int(gid_str) if gid_str.isdigit() else 0
    u_key = str(user_id).strip()
    uid_int = int(u_key) if u_key.isdigit() else 0

    if gid_int > 0 and is_legacy_birthday_default_guild_name(guild_name) and as_dict(data.get("birthdays")):
        migrate_legacy_birthdays_to_guild_in_data(data, gid_int, guild_name)

    gb = ensure_dict_path(data, "guild_birthdays")
    g_map = ensure_dict_path(gb, gid_str)
    prev = as_dict(g_map.get(u_key))
    prev_year = int(prev.get("last_celebrated_year", 0) or 0)
    prev_d1_year = int(prev.get("last_d1_notified_year", 0) or 0)
    # 생일 날짜가 바뀐 경우 새 날짜에 정상 축하되도록 연도 플래그 초기화
    if prev and (prev.get("month") != int(month) or prev.get("day") != int(day)):
        prev_year = 0
        prev_d1_year = 0

    entry = {
        "user_id": uid_int,
        "user_name": str(user_name or "멤버"),
        "guild_id": gid_int,
        "month": int(month),
        "day": int(day),
        "memo": (memo or "").strip()[:60],
        "last_celebrated_year": prev_year,
        "last_d1_notified_year": prev_d1_year,
    }
    g_map[u_key] = entry
    return entry


def delete_guild_birthday_in_data(
    data: dict,
    guild_id: int | str,
    user_id: int | str,
    guild_name: Optional[str] = None,
) -> bool:
    """특정 서버에 등록된 유저 생일 정보를 삭제합니다 (다른 서버의 생일 정보는 유지)."""
    gid_str = str(guild_id).strip()
    gid_int = int(gid_str) if gid_str.isdigit() else 0
    u_key = str(user_id).strip()

    if gid_int > 0 and is_legacy_birthday_default_guild_name(guild_name) and as_dict(data.get("birthdays")):
        migrate_legacy_birthdays_to_guild_in_data(data, gid_int, guild_name)

    deleted = False
    gb = data.get("guild_birthdays")
    if isinstance(gb, dict):
        g_map = gb.get(gid_str)
        if isinstance(g_map, dict) and u_key in g_map:
            del g_map[u_key]
            deleted = True
    return deleted


def iter_all_guild_birthdays(data: dict) -> list[tuple[str, str, dict]]:
    """자정 스케줄러용으로 모든 서버의 생일 레코드 (guild_id_str, user_id_str, entry)를 순회 목록으로 반환합니다."""
    out: list[tuple[str, str, dict]] = []
    seen_pairs: set[tuple[str, str]] = set()
    gb = as_dict(data.get("guild_birthdays"))
    for g_key, g_map in gb.items():
        if not isinstance(g_map, dict):
            continue
        g_str = str(g_key).strip()
        for u_key, b_info in g_map.items():
            if not isinstance(b_info, dict) or "month" not in b_info or "day" not in b_info:
                continue
            u_str = str(u_key).strip()
            seen_pairs.add((g_str, u_str))
            out.append((g_str, u_str, b_info))

    # 아직 이관되지 않은 레거시 생일 항목이 남아 있으면 안전하게 함께 처리
    legacy = as_dict(data.get("birthdays"))
    if legacy:
        migrated_gid = as_dict(data.get("settings")).get("legacy_birthdays_migrated_guild_id")
        for u_key, b_info in legacy.items():
            if not isinstance(b_info, dict) or "month" not in b_info or "day" not in b_info:
                continue
            u_str = str(u_key).strip()
            g_str = str(migrated_gid or b_info.get("guild_id") or "0").strip()
            if (g_str, u_str) not in seen_pairs:
                seen_pairs.add((g_str, u_str))
                out.append((g_str, u_str, b_info))
    return out


# ==========================================
# 생일 전광판 애니메이션 테마 & 서버별 카운트다운 엔진 + 움직이는 GIF 배너 렌더러
# ==========================================
BIRTHDAY_BOARD_THEME_ORDER: tuple[str, ...] = ("auto", "confetti", "aurora", "sakura")

BIRTHDAY_BOARD_THEMES: dict[str, dict[str, Any]] = {
    "auto": {
        "key": "auto",
        "label": "✨ 자동 축제",
        "short": "자동 축제",
        "embed_rgb": (255, 105, 180),
        "accent_rgb": (255, 182, 222),
        "bg_top": (32, 18, 66),
        "bg_mid": (82, 28, 104),
        "bg_bot": (152, 54, 128),
        "particle": "mixed",
        "divider": "✨🎈🎂✨🎈🎂✨",
    },
    "confetti": {
        "key": "confetti",
        "label": "🎊 네온 파티",
        "short": "네온 파티",
        "embed_rgb": (255, 86, 168),
        "accent_rgb": (255, 222, 92),
        "bg_top": (48, 12, 62),
        "bg_mid": (132, 26, 98),
        "bg_bot": (208, 68, 118),
        "particle": "confetti",
        "divider": "🎉🎊🎈🎂🎈🎊🎉",
    },
    "aurora": {
        "key": "aurora",
        "label": "🌌 오로라 야경",
        "short": "오로라 야경",
        "embed_rgb": (88, 200, 255),
        "accent_rgb": (118, 255, 218),
        "bg_top": (12, 20, 52),
        "bg_mid": (24, 58, 98),
        "bg_bot": (62, 34, 116),
        "particle": "aurora",
        "divider": "🌌✨💫🎂💫✨🌌",
    },
    "sakura": {
        "key": "sakura",
        "label": "🌸 벚꽃 파스텔",
        "short": "벚꽃 파스텔",
        "embed_rgb": (255, 148, 194),
        "accent_rgb": (255, 232, 214),
        "bg_top": (64, 24, 58),
        "bg_mid": (146, 56, 106),
        "bg_bot": (214, 118, 148),
        "particle": "sakura",
        "divider": "🌸🌷🎀🎂🎀🌷🌸",
    },
}


def get_guild_birthday_theme(data: dict, guild_id: int | str | None) -> str:
    """서버별 생일 전광판 애니메이션 테마 키를 반환합니다 (기본값: 'auto')."""
    if guild_id is None:
        return "auto"
    raw = as_dict(data.get("birthday_board_themes")).get(str(guild_id).strip(), "auto")
    key = str(raw or "auto").strip().lower()
    return key if key in BIRTHDAY_BOARD_THEMES else "auto"


def set_guild_birthday_theme_in_data(data: dict, guild_id: int | str, theme_key: str) -> str:
    """서버별 생일 전광판 애니메이션 테마를 저장하고 정규화된 키를 반환합니다."""
    norm_key = str(theme_key or "auto").strip().lower()
    if norm_key not in BIRTHDAY_BOARD_THEMES:
        norm_key = "auto"
    themes = ensure_dict_path(data, "birthday_board_themes")
    themes[str(guild_id).strip()] = norm_key
    return norm_key


def cycle_guild_birthday_theme_in_data(data: dict, guild_id: int | str) -> str:
    """서버별 생일 전광판 애니메이션 테마를 다음 테마로 순환 저장합니다."""
    cur = get_guild_birthday_theme(data, guild_id)
    try:
        idx = BIRTHDAY_BOARD_THEME_ORDER.index(cur)
    except ValueError:
        idx = 0
    nxt = BIRTHDAY_BOARD_THEME_ORDER[(idx + 1) % len(BIRTHDAY_BOARD_THEME_ORDER)]
    return set_guild_birthday_theme_in_data(data, guild_id, nxt)


def get_birthday_season_badge(month: int) -> str:
    """월(1~12)에 맞는 계절 이모지 배지를 반환합니다."""
    if month in (3, 4, 5):
        return "🌸 봄"
    if month in (6, 7, 8):
        return "🌊 여름"
    if month in (9, 10, 11):
        return "🍁 가을"
    return "❄️ 겨울"


def render_birthday_countdown_bar(days_left: int, width: int = 10) -> tuple[str, int]:
    """다음 생일까지의 근접도를 컬러 게이지와 퍼센트(0~100)로 렌더링합니다."""
    w = max(5, min(14, int(width)))
    d = max(0, int(days_left))
    if d == 0:
        return "🎉" + ("💖" * (w - 2)) + "🎉", 100
    pct = max(1, min(99, int(round((1.0 - min(d, 365) / 365.0) * 100))))
    filled = max(1, min(w, int(round(pct / 100.0 * w))))
    rainbow = ("🟥", "🟧", "🟨", "🟩", "🟦", "🟪", "🩷", "🩵", "💜", "💛", "🧡", "❤️", "💚", "💙")
    bar = "".join(rainbow[i % len(rainbow)] for i in range(filled)) + ("▫️" * (w - filled))
    return bar, pct


def compute_guild_birthday_countdowns(
    data: dict,
    guild_id: int | str | None,
    *,
    guild_name: str | None = None,
    member_ids: set[int] | None = None,
    member_filter: Callable[[int], Any] | None = None,
    now_kst: datetime.datetime | None = None,
    include_user_id: int | None = None,
    theme_override: str | None = None,
) -> dict[str, Any]:
    """서버별 생일 카운트다운 스냅샷(D-Day, 잔여 시·분, Unix 타임스탬프, 진행률, 테마)을 계산합니다."""
    now_dt = now_kst if isinstance(now_kst, datetime.datetime) else datetime.datetime.now(KST)
    if now_dt.tzinfo is None:
        now_dt = now_dt.replace(tzinfo=KST)
    else:
        now_dt = now_dt.astimezone(KST)
    today = now_dt.date()

    b_map = get_guild_birthdays_map(data, guild_id, guild_name=guild_name)
    entries: list[dict[str, Any]] = []

    tonight_end_dt = datetime.datetime(today.year, today.month, today.day, 0, 0, 0, tzinfo=KST) + datetime.timedelta(days=1)
    party_end_ts = int(tonight_end_dt.timestamp())

    for u_key, info in b_map.items():
        if not isinstance(info, dict) or "month" not in info or "day" not in info:
            continue
        try:
            uid_int = int(info.get("user_id") or u_key)
            month = int(info["month"])
            day = int(info["day"])
        except (ValueError, TypeError):
            continue
        if not (1 <= month <= 12 and 1 <= day <= 31):
            continue
        if include_user_id is None or uid_int != include_user_id:
            if member_ids is not None and uid_int not in member_ids:
                continue
            if member_filter is not None and not member_filter(uid_int):
                continue

        try:
            this_year_date = datetime.date(today.year, month, day)
        except ValueError:
            this_year_date = datetime.date(today.year, 2, 28)

        is_today = (this_year_date == today)
        if is_today:
            target_date = this_year_date
            days_left = 0
            total_seconds = 0
            hours_left = 0
            minutes_left = 0
            target_dt = tonight_end_dt
        else:
            if this_year_date < today:
                try:
                    target_date = datetime.date(today.year + 1, month, day)
                except ValueError:
                    target_date = datetime.date(today.year + 1, 2, 28)
            else:
                target_date = this_year_date
            target_dt = datetime.datetime(target_date.year, target_date.month, target_date.day, 0, 0, 0, tzinfo=KST)
            delta = target_dt - now_dt
            total_seconds = max(0, int(delta.total_seconds()))
            days_left = (target_date - today).days
            rem_after_days = max(0, total_seconds - max(0, days_left - 1) * 86400) if days_left > 0 else total_seconds
            # 실효 잔여 일/시/분 (현재 시각 기준 정확한 남은 시간)
            exact_days = total_seconds // 86400
            rem_sec = total_seconds % 86400
            hours_left = rem_sec // 3600
            minutes_left = (rem_sec % 3600) // 60
            # 자정 전 D-1 표기와 exact_days 차이를 구분 보존
            _ = rem_after_days
            exact_days_val = exact_days

        if is_today:
            exact_days_val = 0
            rem_party_sec = max(0, int((tonight_end_dt - now_dt).total_seconds()))
            party_hours = rem_party_sec // 3600
            party_minutes = (rem_party_sec % 3600) // 60
        else:
            party_hours = hours_left
            party_minutes = minutes_left

        bar_str, pct = render_birthday_countdown_bar(days_left, width=10)
        if is_today:
            urgency = "today"
        elif days_left <= 7:
            urgency = "imminent"
        elif days_left <= 30:
            urgency = "soon"
        else:
            urgency = "upcoming"

        entries.append({
            "user_id": uid_int,
            "user_name": str(info.get("user_name") or "멤버"),
            "month": month,
            "day": day,
            "memo": str(info.get("memo") or "").strip(),
            "days_left": days_left,
            "exact_days": exact_days_val,
            "hours_left": party_hours,
            "minutes_left": party_minutes,
            "total_seconds": total_seconds,
            "target_ts": int(target_dt.timestamp()),
            "is_today": is_today,
            "urgency": urgency,
            "progress_bar": bar_str,
            "progress_pct": pct,
            "season_badge": get_birthday_season_badge(month),
        })

    entries.sort(key=lambda e: (e["days_left"], e["total_seconds"], e["month"], e["day"], e["user_id"]))
    today_list = [e for e in entries if e["is_today"]]
    this_month_count = sum(1 for e in entries if e["month"] == today.month)
    within_30d_count = sum(1 for e in entries if e["days_left"] <= 30)
    next_entry = entries[0] if entries else None

    if today_list:
        effective_mode = "today"
    elif next_entry and next_entry["days_left"] <= 7:
        effective_mode = "imminent"
    elif next_entry:
        effective_mode = "normal"
    else:
        effective_mode = "empty"

    theme_key = str(theme_override or get_guild_birthday_theme(data, guild_id)).strip().lower()
    if theme_key not in BIRTHDAY_BOARD_THEMES:
        theme_key = "auto"

    return {
        "guild_id": str(guild_id) if guild_id is not None else "0",
        "guild_name": str(guild_name or "세카이 통합"),
        "now_kst": now_dt,
        "today_date": today,
        "entries": entries,
        "today_list": today_list,
        "next_entry": next_entry,
        "total_count": len(entries),
        "this_month_count": this_month_count,
        "within_30d_count": within_30d_count,
        "party_end_ts": party_end_ts,
        "theme_key": theme_key,
        "theme_meta": BIRTHDAY_BOARD_THEMES[theme_key],
        "effective_mode": effective_mode,
    }


def _lerp_rgb(c1: tuple[int, int, int], c2: tuple[int, int, int], t: float) -> tuple[int, int, int]:
    t = max(0.0, min(1.0, float(t)))
    return (
        int(c1[0] + (c2[0] - c1[0]) * t),
        int(c1[1] + (c2[1] - c1[1]) * t),
        int(c1[2] + (c2[2] - c1[2]) * t),
    )


def _draw_4pt_sparkle(draw: Any, cx: float, cy: float, r: float, color: tuple[int, int, int, int]) -> None:
    """4각 반짝임(스파클) 별을 그립니다."""
    if r < 1.5:
        return
    inner = max(1.0, r * 0.28)
    pts = [
        (cx, cy - r),
        (cx + inner, cy - inner),
        (cx + r, cy),
        (cx + inner, cy + inner),
        (cx, cy + r),
        (cx - inner, cy + inner),
        (cx - r, cy),
        (cx - inner, cy - inner),
    ]
    draw.polygon(pts, fill=color)


def format_birthday_remaining_time(entry: dict[str, Any] | None, *, compact: bool = False) -> str:
    """생일 카운트다운 엔트리의 정확한 남은 시간을 자연스러운 한국어 문자열로 포맷합니다.

    - 오늘 생일(`is_today=True`): 자정 종료까지 남은 시·분 (예: `자정까지 9시간 30분 남음`)
    - 24시간 이상 남음(`exact_days > 0`): `4일 9시간 30분 남음` (compact: `4일 9시간 30분`)
    - 24시간 미만 남음(`exact_days == 0`): `9시간 30분 남음`
    """
    if not isinstance(entry, dict):
        return "생일 등록 대기중"
    h = max(0, int(entry.get("hours_left", 0) or 0))
    m = max(0, int(entry.get("minutes_left", 0) or 0))
    if entry.get("is_today"):
        if h == 0 and m == 0:
            return "곧 자정 종료"
        if h == 0:
            return f"자정까지 {m}분" if compact else f"자정까지 {m}분 남음"
        return f"자정까지 {h}시간 {m:02d}분" if compact else f"자정까지 {h}시간 {m:02d}분 남음"
    exact_days = max(0, int(entry.get("exact_days", 0) or 0))
    if exact_days > 0:
        if compact:
            return f"{exact_days}일 {h}시간 {m:02d}분"
        return f"{exact_days}일 {h}시간 {m:02d}분 남음"
    if h == 0 and m == 0:
        return "곧 생일 시작!"
    if h == 0:
        return f"{m}분 남음"
    return f"{h}시간 {m:02d}분" if compact else f"{h}시간 {m:02d}분 남음"


def resolve_birthday_theme_display(
    summary: dict[str, Any],
    *,
    focus_entry: dict[str, Any] | None = None,
) -> dict[str, str]:
    """현재 서버 테마 키와 실제 적용 중인 자동 모드(파티/임박/기본), 다음 전환 테마 정보를 반환합니다."""
    theme_key = str(summary.get("theme_key") or "auto").strip().lower()
    if theme_key not in BIRTHDAY_BOARD_THEMES:
        theme_key = "auto"
    theme_meta = BIRTHDAY_BOARD_THEMES[theme_key]
    mode = str(summary.get("effective_mode") or "normal")
    spot = focus_entry if isinstance(focus_entry, dict) else summary.get("next_entry")
    today_list = summary.get("today_list") or []
    is_party = bool((spot and spot.get("is_today")) or (focus_entry is None and today_list))

    if theme_key == "auto":
        if is_party:
            effective_short = "자동(파티)"
            effective_label = "✨ 자동 축제 · 파티 효과 적용중"
        elif mode == "imminent":
            effective_short = "자동(임박)"
            effective_label = "✨ 자동 축제 · 임박 효과 적용중"
        else:
            effective_short = "자동 축제"
            effective_label = "✨ 자동 축제 · 기본 효과"
    else:
        effective_short = str(theme_meta.get("short") or theme_key)
        effective_label = str(theme_meta.get("label") or effective_short)

    try:
        nxt_idx = (BIRTHDAY_BOARD_THEME_ORDER.index(theme_key) + 1) % len(BIRTHDAY_BOARD_THEME_ORDER)
    except ValueError:
        nxt_idx = 0
    next_key = BIRTHDAY_BOARD_THEME_ORDER[nxt_idx]
    next_meta = BIRTHDAY_BOARD_THEMES[next_key]
    return {
        "theme_key": theme_key,
        "effective_short": effective_short,
        "effective_label": effective_label,
        "next_key": next_key,
        "next_label": str(next_meta.get("label") or next_key),
    }


def _clip_pil_text(draw: Any, text: str, font: Any, max_width: int) -> str:
    """Pillow textbbox 측정으로 지정 픽셀 폭을 넘지 않도록 텍스트를 깔끔하게 줄입니다."""
    s = str(text or "")
    if not s or font is None or max_width <= 20:
        return s
    while len(s) > 4:
        try:
            bbox = draw.textbbox((0, 0), s, font=font)
            tw = bbox[2] - bbox[0]
        except Exception:
            break
        if tw <= max_width:
            break
        s = s[:-2].rstrip() + "…"
    return s


def build_birthday_board_banner_gif_bytes(
    summary: dict[str, Any],
    *,
    focus_entry: dict[str, Any] | None = None,
    num_frames: int = 14,
) -> tuple[bytes | None, str | None]:
    """서버별 생일 전광판용 다채로운 애니메이션 GIF 배너(760x210px, 무한 루프)를 생성합니다."""
    if Image is None or ImageDraw is None:
        return None, None
    try:
        W, H = 760, 210
        frames_n = max(6, min(20, int(num_frames)))
        theme_key = str(summary.get("theme_key") or "auto")
        theme_meta = BIRTHDAY_BOARD_THEMES.get(theme_key, BIRTHDAY_BOARD_THEMES["auto"])
        theme_disp = resolve_birthday_theme_display(summary, focus_entry=focus_entry)
        mode = str(summary.get("effective_mode") or "normal")
        guild_name = _sanitize_grid_text(str(summary.get("guild_name") or "서버"))[:22]
        total_cnt = int(summary.get("total_count", 0) or 0)
        this_month_cnt = int(summary.get("this_month_count", 0) or 0)

        spot = focus_entry if isinstance(focus_entry, dict) else summary.get("next_entry")
        today_list = summary.get("today_list") or []
        is_party = bool((spot and spot.get("is_today")) or (focus_entry is None and today_list))

        # 테마 & 상황에 맞는 다채로운 컬러 팔레트 선택
        if theme_key == "auto" and is_party:
            bg_top, bg_mid, bg_bot = (54, 12, 68), (156, 30, 108), (228, 86, 126)
            accent = (255, 224, 96)
            particle_mode = "confetti"
        elif theme_key == "auto" and mode == "imminent":
            bg_top, bg_mid, bg_bot = (36, 18, 72), (124, 42, 118), (210, 96, 124)
            accent = (255, 198, 120)
            particle_mode = "mixed"
        else:
            bg_top = theme_meta["bg_top"]
            bg_mid = theme_meta["bg_mid"]
            bg_bot = theme_meta["bg_bot"]
            accent = theme_meta["accent_rgb"]
            particle_mode = str(theme_meta.get("particle") or "mixed")

        # 기본 그라데이션 배경 미리 1회 생성 (성능 최적화)
        base_bg = Image.new("RGBA", (W, H), (*bg_top, 255))
        base_draw = ImageDraw.Draw(base_bg)
        for y in range(H):
            frac = y / max(1, H - 1)
            if frac < 0.55:
                c = _lerp_rgb(bg_top, bg_mid, frac / 0.55)
            else:
                c = _lerp_rgb(bg_mid, bg_bot, (frac - 0.55) / 0.45)
            base_draw.line([(0, y), (W, y)], fill=(*c, 255))

        # 폰트 준비
        font_tag = _get_grid_font(13, bold=True)
        font_title = _get_grid_font(26, bold=True)
        font_sub = _get_grid_font(16, bold=False)
        font_badge_big = _get_grid_font(34, bold=True)
        font_badge_sm = _get_grid_font(14, bold=True)
        font_badge_xs = _get_grid_font(12, bold=True)
        font_xs = _get_grid_font(13, bold=False)

        # 결정적 시드 기반 파티클 (프레임 간 완벽한 순환 루프)
        rng = random.Random(f"bday_{summary.get('guild_id', '0')}_{theme_key}")
        confetti_palette = [
            (255, 99, 164),
            (255, 214, 79),
            (92, 230, 255),
            (132, 255, 184),
            (196, 140, 255),
            (255, 148, 92),
        ]
        sakura_palette = [
            (255, 182, 212),
            (255, 210, 228),
            (255, 152, 192),
            (255, 232, 240),
        ]
        aurora_palette = [
            (92, 242, 214),
            (108, 196, 255),
            (182, 134, 255),
            (255, 168, 232),
        ]
        bulb_palette = [
            (255, 118, 182),
            (255, 224, 102),
            (102, 232, 255),
            (142, 255, 188),
            (204, 154, 255),
        ]

        particles = []
        for i in range(24):
            particles.append({
                "x0": rng.uniform(18, W - 18),
                "y0": rng.uniform(0, H),
                "spd_y": rng.choice([1.0, 2.0]),
                "spd_x": rng.uniform(-18.0, 22.0),
                "sway": rng.uniform(6.0, 18.0),
                "phase": rng.uniform(0, math.tau),
                "size": rng.uniform(4.0, 9.0),
                "color": (
                    sakura_palette[i % len(sakura_palette)]
                    if particle_mode == "sakura"
                    else (aurora_palette[i % len(aurora_palette)] if particle_mode == "aurora" else confetti_palette[i % len(confetti_palette)])
                ),
            })

        sparkles = [
            (rng.uniform(35, W - 35), rng.uniform(24, H - 24), rng.uniform(5.0, 11.0), rng.uniform(0, math.tau), confetti_palette[i % len(confetti_palette)])
            for i in range(14)
        ]

        # 표시 텍스트 미리 정제 (정확한 잔여 일·시·분 및 실효 테마 표기)
        header_txt = _sanitize_grid_text(f"생일 전광판  ·  {guild_name}")
        theme_short = _sanitize_grid_text(theme_disp["effective_short"])
        badge_sub_fallback = None
        if is_party:
            party_ref = focus_entry if focus_entry is not None else (today_list[0] if today_list else None)
            if focus_entry is not None:
                hero_title = _sanitize_grid_text(f"HAPPY BIRTHDAY! {focus_entry.get('user_name', '멤버')}님")
                hero_sub = _sanitize_grid_text(f"{int(focus_entry['month']):02d}월 {int(focus_entry['day']):02d}일  ·  오늘이 바로 생일 주인공!")
            else:
                names = ", ".join(str(x.get("user_name") or "멤버") for x in today_list[:2])
                if len(today_list) > 2:
                    names += f" 외 {len(today_list) - 2}명"
                hero_title = _sanitize_grid_text(f"HAPPY BIRTHDAY! {names}")
                hero_sub = _sanitize_grid_text(f"오늘의 생일 주인공 {len(today_list)}명  ·  함께 축하해주세요!")
            badge_main = "TODAY!"
            badge_sub = _sanitize_grid_text(format_birthday_remaining_time(party_ref, compact=True))
            prog_pct = 100
        elif spot is not None:
            s_name = _sanitize_grid_text(str(spot.get("user_name") or "멤버"))[:16]
            s_m, s_d = int(spot["month"]), int(spot["day"])
            s_days = int(spot["days_left"])
            s_ed = max(0, int(spot.get("exact_days", 0) or 0))
            s_h = max(0, int(spot.get("hours_left", 0) or 0))
            hero_title = _sanitize_grid_text(f"다음 생일 주인공: {s_name}")
            memo_s = _sanitize_grid_text(str(spot.get("memo") or ""))[:24]
            memo_part = f"  ·  \"{memo_s}\"" if memo_s else f"  ·  이번 달 생일 {this_month_cnt}명"
            hero_sub = _sanitize_grid_text(f"{s_m:02d}월 {s_d:02d}일{memo_part}")
            badge_main = f"D-{s_days}"
            badge_sub = _sanitize_grid_text(format_birthday_remaining_time(spot, compact=False))
            if s_ed > 0:
                badge_sub_fallback = _sanitize_grid_text(f"{s_ed}일 {s_h}시간 남음")
            prog_pct = int(spot.get("progress_pct", 50) or 50)
        else:
            hero_title = _sanitize_grid_text("우리 서버 첫 생일을 등록해보세요!")
            hero_sub = _sanitize_grid_text("아래 [내 생일 등록] 버튼으로 간편하게 등록할 수 있어요")
            badge_main = "D-DAY"
            badge_sub = _sanitize_grid_text("생일 등록 대기중")
            prog_pct = 0

        prog_label = _sanitize_grid_text(f"진행률 {prog_pct}%  ·  테마: {theme_short}  ·  {total_cnt}명 등록")

        # 영역별 폭 클리핑 (우측 카운트다운 박스 rx1=532와 겹침 방지)
        tmp_draw = ImageDraw.Draw(base_bg)
        header_txt = _clip_pil_text(tmp_draw, header_txt, font_tag, 470)
        hero_title = _clip_pil_text(tmp_draw, hero_title, font_title, 470)
        hero_sub = _clip_pil_text(tmp_draw, hero_sub, font_sub, 470)
        prog_label = _clip_pil_text(tmp_draw, prog_label, font_xs, 466)

        # 우측 카운트다운 뱃지 하단 텍스트가 180px을 넘으면 컴팩트 폰트/축약 문자열 자동 선택
        badge_sub_font = font_badge_sm
        if font_badge_sm is not None:
            try:
                sb_w = tmp_draw.textbbox((0, 0), badge_sub, font=font_badge_sm)[2]
                if sb_w > 180:
                    badge_sub_font = font_badge_xs or font_badge_sm
                    sb_w2 = tmp_draw.textbbox((0, 0), badge_sub, font=badge_sub_font)[2]
                    if sb_w2 > 180 and badge_sub_fallback:
                        badge_sub = badge_sub_fallback
                        badge_sub_font = font_badge_sm
                    badge_sub = _clip_pil_text(tmp_draw, badge_sub, badge_sub_font, 180)
            except Exception:
                pass

        palette_frames: list[Any] = []
        for f_idx in range(frames_n):
            t = f_idx / float(frames_n)
            angle = t * math.tau
            pulse = 0.5 + 0.5 * math.sin(angle)

            frame = base_bg.copy()
            overlay = Image.new("RGBA", (W, H), (0, 0, 0, 0))
            od = ImageDraw.Draw(overlay)

            # 1) 오로라 리본 / 부드러운 배경 빛 물결
            for wave_i in range(2):
                wave_pts = []
                w_amp = 16 + wave_i * 8
                w_base_y = 66 + wave_i * 64
                w_col = (
                    (92, 240, 214, 34) if particle_mode == "aurora"
                    else ((255, 198, 224, 30) if particle_mode == "sakura" else (255, 162, 224, 28))
                )
                for x in range(0, W + 24, 24):
                    wy = w_base_y + math.sin((x / W) * math.tau * 1.5 + angle + wave_i * 1.8) * w_amp
                    wave_pts.append((x, wy))
                band_pts = wave_pts + [(x, y + 26) for (x, y) in reversed(wave_pts)]
                od.polygon(band_pts, fill=w_col)

            # 2) 대각선 쉬머 광택 스위프 (매끄러운 전광판 광택 효과)
            sweep_x = int(-140 + t * (W + 280))
            shimmer_poly = [
                (sweep_x, 0),
                (sweep_x + 76, 0),
                (sweep_x - 24, H),
                (sweep_x - 100, H),
            ]
            od.polygon(shimmer_poly, fill=(255, 255, 255, 20))

            # 3) 테마별 움직이는 파티클 (콘페티 / 벚꽃잎 / 오로라 보케 / 풍선)
            for p in particles:
                py = (p["y0"] + t * H * p["spd_y"]) % H
                px = (p["x0"] + math.sin(angle + p["phase"]) * p["sway"] + (t * p["spd_x"] if particle_mode == "sakura" else 0.0)) % W
                sz = p["size"]
                pr, pg, pb = p["color"]
                if particle_mode == "confetti":
                    flip = abs(math.cos(angle * 2.0 + p["phase"]))
                    hw = max(1.5, sz * 0.75 * flip)
                    hh = max(2.0, sz * 0.45)
                    od.rectangle([px - hw, py - hh, px + hw, py + hh], fill=(pr, pg, pb, 210))
                elif particle_mode == "sakura":
                    od.ellipse([px - sz, py - sz * 0.55, px + sz, py + sz * 0.55], fill=(pr, pg, pb, 175))
                elif particle_mode == "aurora":
                    glow_r = sz * (1.2 + 0.35 * math.sin(angle + p["phase"]))
                    od.ellipse([px - glow_r, py - glow_r, px + glow_r, py + glow_r], fill=(pr, pg, pb, 55))
                    od.ellipse([px - sz * 0.4, py - sz * 0.4, px + sz * 0.4, py + sz * 0.4], fill=(255, 255, 255, 165))
                else:
                    # mixed: 반짝이 도트 + 부드러운 파티 보케
                    od.ellipse([px - sz * 0.7, py - sz * 0.7, px + sz * 0.7, py + sz * 0.7], fill=(pr, pg, pb, 145))

            # 4) 반짝이는 4각 스파클 / 폭죽 버스트
            for sx, sy, sr, sphase, scol in sparkles:
                tw = 0.25 + 0.75 * (0.5 + 0.5 * math.sin(angle * 2.0 + sphase))
                _draw_4pt_sparkle(od, sx, sy, sr * tw, (*scol, int(110 + 135 * tw)))

            # 5) 글래스모피즘 전광판 카드 패널
            od.rounded_rectangle([18, 22, W - 18, H - 22], radius=18, fill=(14, 12, 30, 142), outline=(*accent, int(130 + 90 * pulse)), width=2)

            # 6) 상단 & 하단 체이싱 마키 전구 애니메이션 (전자 전광판 감성)
            bulb_count = 20
            for bi in range(bulb_count):
                bx = 34 + bi * ((W - 68) / max(1, bulb_count - 1))
                c_idx = (bi + f_idx) % len(bulb_palette)
                br, bg_c, bb = bulb_palette[c_idx]
                lit = ((bi + f_idx) % 2 == 0)
                alpha_glow = 125 if lit else 45
                alpha_core = 245 if lit else 120
                for by in (11, H - 11):
                    od.ellipse([bx - 6, by - 6, bx + 6, by + 6], fill=(br, bg_c, bb, alpha_glow))
                    od.ellipse([bx - 3, by - 3, bx + 3, by + 3], fill=(br, bg_c, bb, alpha_core))

            # 7) 우측 서버 카운트다운 펄싱 뱃지 박스
            rx1, ry1, rx2, ry2 = 532, 38, 728, 172
            ring_pad = int(2 + 4 * pulse)
            od.rounded_rectangle(
                [rx1 - ring_pad, ry1 - ring_pad, rx2 + ring_pad, ry2 + ring_pad],
                radius=18,
                outline=(*accent, int(70 + 120 * pulse)),
                width=2,
            )
            od.rounded_rectangle(
                [rx1, ry1, rx2, ry2],
                radius=16,
                fill=(26, 18, 52, 208),
                outline=(*accent, 235),
                width=2,
            )

            # 8) 좌측 카운트다운 진행률 게이지 바 (움직이는 광택 헤드 포함)
            gx1, gy1, gx2, gy2 = 40, 148, 502, 166
            od.rounded_rectangle([gx1, gy1, gx2, gy2], radius=9, fill=(255, 255, 255, 36))
            fill_w = max(18, int((gx2 - gx1) * (prog_pct / 100.0))) if prog_pct > 0 else 0
            if fill_w > 0:
                bar_col = (255, 214, 92, 235) if is_party else (*accent, 230)
                od.rounded_rectangle([gx1, gy1, gx1 + fill_w, gy2], radius=9, fill=bar_col)
                # 바 내부 움직이는 하이라이트 점
                tip_x = gx1 + max(8, int((fill_w - 8) * ((t * 1.0) % 1.0)))
                od.ellipse([tip_x - 6, gy1 + 2, tip_x + 6, gy2 - 2], fill=(255, 255, 255, 195))

            frame = Image.alpha_composite(frame, overlay)
            draw = ImageDraw.Draw(frame)

            # 텍스트 렌더링
            draw.text((40, 36), header_txt, font=font_tag, fill=(*accent, 245))
            draw.text((40, 62), hero_title, font=font_title, fill=(255, 255, 255, 255))
            draw.text((40, 102), hero_sub, font=font_sub, fill=(224, 228, 250, 235))
            draw.text((40, 127), prog_label, font=font_xs, fill=(205, 218, 245, 220))

            # 우측 카운트다운 뱃지 텍스트 중앙 정렬
            rcx = (rx1 + rx2) // 2
            top_lbl = _sanitize_grid_text("실시간 카운트다운")
            try:
                tb = draw.textbbox((0, 0), top_lbl, font=font_xs)
                draw.text((rcx - (tb[2] - tb[0]) // 2, ry1 + 14), top_lbl, font=font_xs, fill=(*accent, 230))
                mb = draw.textbbox((0, 0), badge_main, font=font_badge_big)
                draw.text((rcx - (mb[2] - mb[0]) // 2, ry1 + 42), badge_main, font=font_badge_big, fill=(255, 255, 255, 255))
                sb = draw.textbbox((0, 0), badge_sub, font=badge_sub_font)
                draw.text((rcx - (sb[2] - sb[0]) // 2, ry1 + 98), badge_sub, font=badge_sub_font, fill=(255, 236, 178, 245))
            except Exception:
                draw.text((rx1 + 18, ry1 + 14), top_lbl, font=font_xs, fill=(*accent, 230))
                draw.text((rx1 + 24, ry1 + 46), badge_main, font=font_badge_big, fill=(255, 255, 255, 255))
                draw.text((rx1 + 18, ry1 + 98), badge_sub, font=badge_sub_font, fill=(255, 236, 178, 245))

            rgb_frame = frame.convert("RGB")
            adapt_pal = getattr(getattr(Image, "Palette", Image), "ADAPTIVE", getattr(Image, "ADAPTIVE", 1))
            palette_frames.append(rgb_frame.convert("P", palette=adapt_pal, colors=128))

        if not palette_frames:
            return None, None
        buf = io.BytesIO()
        palette_frames[0].save(
            buf,
            format="GIF",
            save_all=True,
            append_images=palette_frames[1:],
            duration=90,
            loop=0,
            optimize=True,
        )
        raw_bytes = buf.getvalue()
        if not raw_bytes:
            return None, None
        return raw_bytes, "birthday_board_banner.gif"
    except Exception as exc:
        print(f"⚠️ [생일 전광판 GIF 렌더 예외] {exc}", flush=True)
        return None, None






