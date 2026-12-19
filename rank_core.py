"""
rank_core.py - norosi 채팅·음성 랭크 핵심 계산, 도배 방지, 음성 세션 추적, 제외 채널/카테고리 판별 순수 로직
"""

from __future__ import annotations

import asyncio
import datetime
import io
import re
import time
from typing import Any, Dict, Iterable, List, Optional, Sequence, Set, Tuple

try:
    from PIL import Image, ImageDraw, ImageFont
except ImportError:
    Image = None  # type: ignore[assignment]
    ImageDraw = None  # type: ignore[assignment]
    ImageFont = None  # type: ignore[assignment]

try:
    import aiohttp
except ImportError:
    aiohttp = None  # type: ignore[assignment]

# ==========================================
# 랭크 밸런스 & 도배 방지 상수
# ==========================================
CHAT_COOLDOWN_SEC: float = 10.0          # 유효 채팅 집계 최소 간격 (초)
CHAT_DUPLICATE_WINDOW_SEC: float = 60.0  # 동일 문구 반복 도배 차단 창 (초)
CHAT_RECENT_HISTORY_SIZE: int = 3        # 최근 문구 비교 개수
CHAT_MIN_MEANINGFUL_LEN: int = 2         # 첨부파일 없을 때 최소 유효 문자 수
CHAT_BASE_XP: int = 15                   # 1회 유효 채팅 기본 XP
CHAT_MAX_LEN_BONUS_XP: int = 10          # 길이 보너스 최대 XP (회당 15~25 XP)

VOICE_XP_PER_MINUTE: int = 10            # 음성 1분당 XP (6초당 1 XP)
VOICE_SECONDS_PER_XP: int = 6            # 6초당 1 XP (분당 10 XP, 오차 없는 정수 계산)
VOICE_MIN_SESSION_SEC: int = 5           # 5초 미만 초단기 입퇴장(핑퐁 도배) 무시

_ZERO_WIDTH_RE = re.compile(r"[\u200b\u200c\u200d\u2060\ufeff]")
_WHITESPACE_RE = re.compile(r"\s+")
_MEANINGFUL_CHAR_RE = re.compile(r"[0-9A-Za-z가-힣ㄱ-ㅎㅏ-ㅣ]")

# 티어 테이블 (최소 레벨, 이모지, 이름)
RANK_TIERS: Tuple[Tuple[int, str, str], ...] = (
    (60, "🌠", "마스터"),
    (45, "👑", "다이아"),
    (30, "💎", "플래티넘"),
    (20, "🥇", "골드"),
    (10, "🥈", "실버"),
    (5, "🥉", "브론즈"),
    (1, "🌱", "새싹"),
)

# 티어별 시그니처 RGB 컬러 (임베드 및 PNG 랭크 카드 공용)
RANK_TIER_COLORS: Dict[str, Tuple[int, int, int]] = {
    "마스터": (244, 114, 182),
    "다이아": (168, 85, 247),
    "플래티넘": (56, 189, 248),
    "골드": (250, 204, 21),
    "실버": (148, 163, 184),
    "브론즈": (217, 119, 6),
    "새싹": (74, 222, 128),
}


# ==========================================
# 레벨 · 티어 · 포맷 순수 계산
# ==========================================
def xp_needed_for_level(level: int) -> int:
    """현재 level -> level + 1 승급에 필요한 XP를 반환합니다."""
    lv = max(1, int(level))
    return 100 + (lv - 1) * 60


def voice_xp_from_seconds(voice_seconds: int) -> int:
    """누적 음성 시간(초)에서 오차 없이 음성 XP를 계산합니다 (분당 10 XP)."""
    sec = max(0, int(voice_seconds or 0))
    return sec // VOICE_SECONDS_PER_XP


def get_rank_tier(level: int) -> Tuple[str, str]:
    """레벨에 대응하는 (티어 이모지, 티어 이름)을 반환합니다."""
    lv = max(1, int(level))
    for min_lv, emoji, name in RANK_TIERS:
        if lv >= min_lv:
            return emoji, name
    return "🌱", "새싹"


def get_rank_tier_color(level: int) -> Tuple[int, int, int]:
    """레벨에 대응하는 티어 시그니처 RGB 튜플을 반환합니다."""
    _, name = get_rank_tier(level)
    return RANK_TIER_COLORS.get(name, (74, 222, 128))


def build_progress_bar(cur: int, total: int, length: int = 10) -> str:
    """유니코드 블록 진행률 바를 생성합니다."""
    slots = max(4, int(length))
    if total <= 0:
        return "▰" * slots
    ratio = max(0.0, min(1.0, float(cur) / float(total)))
    filled = int(round(ratio * slots))
    filled = max(0, min(slots, filled))
    return ("▰" * filled) + ("▱" * (slots - filled))


def compute_level_info(total_xp: int) -> Dict[str, Any]:
    """누적 XP로부터 레벨, 진행도, 프로그레스 바, 티어 정보를 계산합니다."""
    xp = max(0, int(total_xp or 0))
    level = 1
    rem = xp
    while True:
        need = xp_needed_for_level(level)
        if rem < need:
            break
        rem -= need
        level += 1
        if level >= 999:
            rem = 0
            break
    need = xp_needed_for_level(level)
    pct = round((rem / need) * 100.0, 1) if need > 0 else 100.0
    tier_emoji, tier_name = get_rank_tier(level)
    return {
        "level": level,
        "total_xp": xp,
        "cur_xp": rem,
        "next_xp": need,
        "pct": pct,
        "progress_bar": build_progress_bar(rem, need, length=10),
        "tier_emoji": tier_emoji,
        "tier_name": tier_name,
        "tier_label": f"{tier_emoji} {tier_name}",
    }


def format_voice_duration(seconds: int) -> str:
    """초 단위 음성 시간을 한국어 읽기 쉬운 형식으로 변환합니다."""
    sec = max(0, int(seconds or 0))
    if sec <= 0:
        return "0분"
    if sec < 60:
        return f"{sec}초"
    mins_total = sec // 60
    hours = mins_total // 60
    mins = mins_total % 60
    if hours <= 0:
        return f"{mins}분"
    if mins == 0:
        return f"{hours:,}시간"
    return f"{hours:,}시간 {mins}분"


# ==========================================
# 집계 제외 채널 · 카테고리 관리 & 판별
# ==========================================
def get_rank_excluded_channel_ids(data: Optional[dict], guild_id: Any) -> Set[str]:
    """서버에 설정된 랭크 집계 제외 채널/카테고리 ID 집합을 반환합니다."""
    if not isinstance(data, dict) or guild_id is None:
        return set()
    ranks = data.get("activity_ranks")
    if not isinstance(ranks, dict):
        return set()
    g_cfg = ranks.get(str(guild_id))
    if not isinstance(g_cfg, dict):
        return set()
    raw = g_cfg.get("excluded_channels")
    if not isinstance(raw, (list, tuple, set)):
        return set()
    return {str(x).strip() for x in raw if str(x).strip().isdigit()}


def set_rank_excluded_channel_ids(data: dict, guild_id: Any, channel_ids: Iterable[Any]) -> List[str]:
    """서버의 랭크 집계 제외 채널/카테고리 ID 목록을 정규화해 저장합니다."""
    if not isinstance(data, dict):
        return []
    ranks = data.setdefault("activity_ranks", {})
    if not isinstance(ranks, dict):
        ranks = {}
        data["activity_ranks"] = ranks
    g_key = str(guild_id)
    g_cfg = ranks.get(g_key)
    if not isinstance(g_cfg, dict):
        g_cfg = {"excluded_channels": [], "users": {}}
        ranks[g_key] = g_cfg
    cleaned: Set[str] = set()
    for item in channel_ids or ():
        cid = getattr(item, "id", item)
        s = str(cid).strip()
        if s.isdigit():
            cleaned.add(s)
    result = sorted(cleaned, key=lambda x: int(x))
    g_cfg["excluded_channels"] = result
    if not isinstance(g_cfg.get("users"), dict):
        g_cfg["users"] = {}
    return result


def is_channel_excluded_for_rank(
    channel: Any,
    data: Optional[dict] = None,
    guild: Any = None,
    *,
    excluded_ids: Optional[Set[str]] = None,
) -> bool:
    """채널(텍스트·음성·포럼·스테이지·스레드) 또는 소속 카테고리가 랭크 집계 제외 대상인지 판별합니다."""
    if channel is None:
        return False
    g_obj = guild or getattr(channel, "guild", None)
    if excluded_ids is None:
        g_id = getattr(g_obj, "id", None) if g_obj is not None else None
        excluded_ids = get_rank_excluded_channel_ids(data, g_id)
    if not excluded_ids:
        return False

    candidate_ids: Set[str] = set()
    for attr in ("id", "category_id", "parent_id"):
        val = getattr(channel, attr, None)
        if val is not None and str(val).isdigit():
            candidate_ids.add(str(val))

    parent = getattr(channel, "parent", None)
    if parent is None:
        p_id = getattr(channel, "parent_id", None)
        if p_id is not None and g_obj is not None and hasattr(g_obj, "get_channel"):
            try:
                parent = g_obj.get_channel(int(p_id))
            except Exception:
                parent = None
    if parent is not None:
        for attr in ("id", "category_id"):
            val = getattr(parent, attr, None)
            if val is not None and str(val).isdigit():
                candidate_ids.add(str(val))

    return bool(candidate_ids & excluded_ids)


# ==========================================
# 채팅 도배 방지 엔진 (순수 테스트 가능)
# ==========================================
def normalize_chat_content(content: str) -> str:
    """도배 비교용으로 공백·제로폭 문자를 정규화합니다."""
    text = _ZERO_WIDTH_RE.sub("", str(content or ""))
    text = _WHITESPACE_RE.sub(" ", text).strip().lower()
    return text


def extract_meaningful_chars(content: str) -> str:
    """한글·영문·숫자 등 의미 있는 문자만 추출합니다."""
    text = _ZERO_WIDTH_RE.sub("", str(content or ""))
    return "".join(_MEANINGFUL_CHAR_RE.findall(text))


class ChatAntiSpamTracker:
    """
    서버·유저별 채팅 도배 방지 필터:
    1) 공백/무내용 차단 (첨부파일·스티커 동반 시 예외 허용)
    2) 1글자·기호만 입력 차단 (예: '.', '!', 'ㅇ')
    3) 단일 문자 반복 도배 차단 (예: 'ㅋㅋㅋㅋㅋ', 'aaaaa', '11111')
    4) 유저별 쿨다운 적용 (기본 10초)
    5) 최근 60초 내 동일 문구 반복 도배 차단
    """

    def __init__(
        self,
        *,
        cooldown_sec: float = CHAT_COOLDOWN_SEC,
        duplicate_window_sec: float = CHAT_DUPLICATE_WINDOW_SEC,
        min_meaningful_len: int = CHAT_MIN_MEANINGFUL_LEN,
        max_tracked_keys: int = 5000,
    ):
        self.cooldown_sec = float(cooldown_sec)
        self.duplicate_window_sec = float(duplicate_window_sec)
        self.min_meaningful_len = int(min_meaningful_len)
        self.max_tracked_keys = max(100, int(max_tracked_keys))
        # (g_key, u_key) -> {"last_ts": float, "recent": list[tuple[float, str]]}
        self._state: Dict[Tuple[str, str], Dict[str, Any]] = {}

    def _prune_if_needed(self, now: float) -> None:
        if len(self._state) <= self.max_tracked_keys:
            return
        cutoff = now - max(self.cooldown_sec, self.duplicate_window_sec) * 2.0
        stale = [k for k, v in self._state.items() if float(v.get("last_ts", 0.0)) < cutoff]
        for k in stale:
            self._state.pop(k, None)
        if len(self._state) > self.max_tracked_keys:
            ordered = sorted(self._state.items(), key=lambda kv: float(kv[1].get("last_ts", 0.0)))
            for k, _ in ordered[: len(self._state) - (self.max_tracked_keys // 2)]:
                self._state.pop(k, None)

    def check_and_record(
        self,
        guild_id: Any,
        user_id: Any,
        content: str,
        *,
        has_attachment: bool = False,
        now: Optional[float] = None,
    ) -> Tuple[bool, str, int]:
        """
        메시지가 랭크 집계 대상인지 검사하고 통과 시 기록합니다.
        반환값: (통과 여부, 사유 코드, 획득 채팅 XP)
        """
        ts = float(time.monotonic() if now is None else now)
        norm = normalize_chat_content(content)
        meaningful = extract_meaningful_chars(content)

        if not norm and not has_attachment:
            return False, "empty", 0

        if not has_attachment:
            if len(meaningful) < self.min_meaningful_len:
                return False, "too_short", 0
            if len(set(meaningful.lower())) < 2:
                return False, "repeated_char", 0

        key = (str(guild_id), str(user_id))
        entry = self._state.get(key)
        if entry is not None:
            last_ts = float(entry.get("last_ts", -1e9))
            if (ts - last_ts) < self.cooldown_sec:
                return False, "cooldown", 0
            recent = [
                (r_ts, r_txt)
                for (r_ts, r_txt) in (entry.get("recent") or [])
                if (ts - float(r_ts)) < self.duplicate_window_sec
            ]
            entry["recent"] = recent
            if norm and any(r_txt == norm for _, r_txt in recent):
                return False, "duplicate", 0
        else:
            entry = {"last_ts": -1e9, "recent": []}
            self._state[key] = entry

        # 통과: 상태 기록 및 XP 계산
        entry["last_ts"] = ts
        if norm:
            recent = list(entry.get("recent") or [])
            recent.append((ts, norm))
            entry["recent"] = recent[-CHAT_RECENT_HISTORY_SIZE:]
        self._prune_if_needed(ts)

        len_bonus = min(CHAT_MAX_LEN_BONUS_XP, len(meaningful) // 8)
        gained_xp = CHAT_BASE_XP + len_bonus
        return True, "ok", gained_xp

    def clear_guild(self, guild_id: Any) -> None:
        g_key = str(guild_id)
        for k in [k for k in self._state if k[0] == g_key]:
            self._state.pop(k, None)

    def clear_user(self, user_id: Any) -> None:
        u_key = str(user_id)
        for k in [k for k in self._state if k[1] == u_key]:
            self._state.pop(k, None)


# ==========================================
# 음성 세션 실시간 추적기 (순수 테스트 가능)
# ==========================================
class VoiceSessionTracker:
    """
    서버·유저별 실시간 음성 채널 참여 시간을 추적합니다.
    - 봇, AFK 채널, 관리자가 지정한 제외 채널/카테고리는 자동 제외
    - 채널 이동/퇴장/주기적 플러시 시 초 단위 누락 없이 정산
    """

    def __init__(self, *, min_session_sec: int = VOICE_MIN_SESSION_SEC):
        self.min_session_sec = max(1, int(min_session_sec))
        # (g_key, u_key) -> {"channel_id": str, "started_ts": float, "name": str}
        self._active: Dict[Tuple[str, str], Dict[str, Any]] = {}

    @staticmethod
    def is_voice_channel_eligible(
        channel: Any,
        guild: Any = None,
        *,
        data: Optional[dict] = None,
        excluded_ids: Optional[Set[str]] = None,
    ) -> bool:
        if channel is None:
            return False
        g_obj = guild or getattr(channel, "guild", None)
        afk_ch = getattr(g_obj, "afk_channel", None) if g_obj is not None else None
        if afk_ch is not None and str(getattr(afk_ch, "id", "")) == str(getattr(channel, "id", "")):
            return False
        if is_channel_excluded_for_rank(channel, data=data, guild=g_obj, excluded_ids=excluded_ids):
            return False
        return True

    def handle_voice_state_update(
        self,
        guild: Any,
        member: Any,
        before_channel: Any,
        after_channel: Any,
        *,
        data: Optional[dict] = None,
        excluded_ids: Optional[Set[str]] = None,
        now: Optional[float] = None,
    ) -> int:
        """
        음성 상태 변경을 처리하고 정산된 음성 시간(초)을 반환합니다.
        """
        if guild is None or member is None or getattr(member, "bot", False):
            return 0
        ts = float(time.monotonic() if now is None else now)
        g_key = str(getattr(guild, "id", ""))
        u_key = str(getattr(member, "id", ""))
        if not g_key or not u_key:
            return 0
        key = (g_key, u_key)
        display_name = str(getattr(member, "display_name", None) or getattr(member, "name", None) or f"User-{u_key}")

        after_ok = self.is_voice_channel_eligible(after_channel, guild, data=data, excluded_ids=excluded_ids)
        existing = self._active.get(key)

        settled = 0
        if existing is not None:
            if after_ok:
                # 유효 음성 채널 간 이동: 진행 중인 세션을 끊지 않고 채널만 갱신
                existing["channel_id"] = str(getattr(after_channel, "id", ""))
                existing["name"] = display_name
                return 0
            # 퇴장 또는 제외/AFK 채널로 이동: 이전 세션 정산
            elapsed = int(max(0.0, ts - float(existing.get("started_ts", ts))))
            self._active.pop(key, None)
            if elapsed >= self.min_session_sec:
                settled = elapsed
            return settled

        if after_ok:
            self._active[key] = {
                "channel_id": str(getattr(after_channel, "id", "")),
                "started_ts": ts,
                "name": display_name,
            }
        return 0

    def seed_guild_voice_members(
        self,
        guild: Any,
        *,
        data: Optional[dict] = None,
        excluded_ids: Optional[Set[str]] = None,
        now: Optional[float] = None,
    ) -> int:
        """봇 기동 시 이미 음성/스테이지 채널에 접속해 있는 멤버들을 추적에 등록합니다."""
        if guild is None:
            return 0
        ts = float(time.monotonic() if now is None else now)
        g_key = str(getattr(guild, "id", ""))
        if not g_key:
            return 0
        added = 0
        channels = list(getattr(guild, "voice_channels", None) or []) + list(getattr(guild, "stage_channels", None) or [])
        for ch in channels:
            if not self.is_voice_channel_eligible(ch, guild, data=data, excluded_ids=excluded_ids):
                continue
            for m in getattr(ch, "members", None) or []:
                if getattr(m, "bot", False):
                    continue
                u_key = str(getattr(m, "id", ""))
                if not u_key:
                    continue
                key = (g_key, u_key)
                if key not in self._active:
                    self._active[key] = {
                        "channel_id": str(getattr(ch, "id", "")),
                        "started_ts": ts,
                        "name": str(getattr(m, "display_name", None) or getattr(m, "name", None) or f"User-{u_key}"),
                    }
                    added += 1
        return added

    def prune_excluded_sessions(
        self,
        guild: Any,
        *,
        data: Optional[dict] = None,
        excluded_ids: Optional[Set[str]] = None,
        now: Optional[float] = None,
    ) -> Dict[str, Tuple[str, int]]:
        """
        관리자가 제외 채널/카테고리를 변경했을 때:
        - 새로 제외된 채널에 있는 활성 세션은 즉시 정산 후 종료
        - 제외 해제된 채널에 현재 접속 중인 멤버는 추적 재개
        반환값: {u_key: (name, settled_seconds)}
        """
        if guild is None:
            return {}
        ts = float(time.monotonic() if now is None else now)
        g_key = str(getattr(guild, "id", ""))
        settled_map: Dict[str, Tuple[str, int]] = {}
        for (k_g, k_u), sess in list(self._active.items()):
            if k_g != g_key:
                continue
            ch_id = sess.get("channel_id")
            ch_obj = None
            if ch_id and str(ch_id).isdigit() and hasattr(guild, "get_channel"):
                try:
                    ch_obj = guild.get_channel(int(ch_id))
                except Exception:
                    ch_obj = None
            if ch_obj is None or not self.is_voice_channel_eligible(ch_obj, guild, data=data, excluded_ids=excluded_ids):
                elapsed = int(max(0.0, ts - float(sess.get("started_ts", ts))))
                self._active.pop((k_g, k_u), None)
                if elapsed >= self.min_session_sec:
                    settled_map[k_u] = (str(sess.get("name") or f"User-{k_u}"), elapsed)
        self.seed_guild_voice_members(guild, data=data, excluded_ids=excluded_ids, now=ts)
        return settled_map

    def get_live_voice_seconds(self, guild_id: Any, user_id: Any, *, now: Optional[float] = None) -> int:
        ts = float(time.monotonic() if now is None else now)
        sess = self._active.get((str(guild_id), str(user_id)))
        if not sess:
            return 0
        return int(max(0.0, ts - float(sess.get("started_ts", ts))))

    def get_guild_live_voice_map(self, guild_id: Any, *, now: Optional[float] = None) -> Dict[str, Tuple[str, int]]:
        ts = float(time.monotonic() if now is None else now)
        g_key = str(guild_id)
        out: Dict[str, Tuple[str, int]] = {}
        for (k_g, k_u), sess in list(self._active.items()):
            if k_g != g_key:
                continue
            elapsed = int(max(0.0, ts - float(sess.get("started_ts", ts))))
            if elapsed > 0:
                out[k_u] = (str(sess.get("name") or f"User-{k_u}"), elapsed)
        return out

    def settle_all_active(
        self,
        *,
        guild_id: Any = None,
        now: Optional[float] = None,
        keep_active: bool = True,
    ) -> Dict[str, Dict[str, Tuple[str, int]]]:
        """활성 음성 세션을 정산합니다. keep_active=True이면 started_ts를 정확히 전진시켜 1초도 누락하지 않습니다."""
        ts = float(time.monotonic() if now is None else now)
        target_g = str(guild_id) if guild_id is not None else None
        out: Dict[str, Dict[str, Tuple[str, int]]] = {}
        for key, sess in list(self._active.items()):
            g_key, u_key = key
            if target_g is not None and g_key != target_g:
                continue
            started = float(sess.get("started_ts", ts))
            elapsed = int(max(0.0, ts - started))
            if keep_active:
                if elapsed >= self.min_session_sec:
                    sess["started_ts"] = started + float(elapsed)
                    out.setdefault(g_key, {})[u_key] = (str(sess.get("name") or f"User-{u_key}"), elapsed)
            else:
                self._active.pop(key, None)
                if elapsed >= self.min_session_sec:
                    out.setdefault(g_key, {})[u_key] = (str(sess.get("name") or f"User-{u_key}"), elapsed)
        return out

    def clear_guild(self, guild_id: Any) -> None:
        g_key = str(guild_id)
        for k in [k for k in self._active if k[0] == g_key]:
            self._active.pop(k, None)

    def clear_user(self, user_id: Any) -> None:
        u_key = str(user_id)
        for k in [k for k in self._active if k[1] == u_key]:
            self._active.pop(k, None)


# ==========================================
# 순위표 & 유저 랭크 요약 계산
# ==========================================
def compute_guild_rankings(
    data: Optional[dict],
    guild_id: Any,
    *,
    live_chat_map: Optional[Dict[str, Tuple[str, int, int]]] = None,
    live_voice_map: Optional[Dict[str, Tuple[str, int]]] = None,
    sort_by: str = "total",
) -> List[Dict[str, Any]]:
    """
    서버 내 모든 활동 유저의 채팅/음성/종합 랭크와 순위를 계산해 정렬된 리스트로 반환합니다.
    - live_chat_map: {u_key: (name, bonus_chat_count, bonus_chat_xp)}
    - live_voice_map: {u_key: (name, live_voice_seconds)}
    - sort_by: 'total' | 'chat' | 'voice'
    """
    g_key = str(guild_id)
    raw_ranks = data.get("activity_ranks") if isinstance(data, dict) else {}
    g_cfg = raw_ranks.get(g_key) if isinstance(raw_ranks, dict) else {}
    raw_users = g_cfg.get("users") if isinstance(g_cfg, dict) else {}
    if not isinstance(raw_users, dict):
        raw_users = {}

    all_uids: Set[str] = {str(u) for u in raw_users.keys()}
    if isinstance(live_chat_map, dict):
        all_uids.update(str(u) for u in live_chat_map.keys())
    if isinstance(live_voice_map, dict):
        all_uids.update(str(u) for u in live_voice_map.keys())

    entries: List[Dict[str, Any]] = []
    for uid in all_uids:
        u_row = raw_users.get(uid) if isinstance(raw_users.get(uid), dict) else {}
        name = str(u_row.get("name") or f"User-{uid}")
        try:
            chat_count = max(0, int(u_row.get("chat_count", 0) or 0))
        except (TypeError, ValueError):
            chat_count = 0
        try:
            chat_xp = max(0, int(u_row.get("chat_xp", 0) or 0))
        except (TypeError, ValueError):
            chat_xp = 0
        try:
            voice_seconds = max(0, int(u_row.get("voice_seconds", 0) or 0))
        except (TypeError, ValueError):
            voice_seconds = 0

        if isinstance(live_chat_map, dict) and uid in live_chat_map:
            l_name, b_cnt, b_xp = live_chat_map[uid]
            if l_name:
                name = str(l_name)
            chat_count += max(0, int(b_cnt or 0))
            chat_xp += max(0, int(b_xp or 0))

        live_v_sec = 0
        if isinstance(live_voice_map, dict) and uid in live_voice_map:
            lv_name, lv_sec = live_voice_map[uid]
            if lv_name:
                name = str(lv_name)
            live_v_sec = max(0, int(lv_sec or 0))
            voice_seconds += live_v_sec

        voice_xp = voice_xp_from_seconds(voice_seconds)
        total_xp = chat_xp + voice_xp
        if chat_count <= 0 and chat_xp <= 0 and voice_seconds <= 0:
            continue

        entries.append(
            {
                "user_id": uid,
                "name": name,
                "chat_count": chat_count,
                "chat_xp": chat_xp,
                "voice_seconds": voice_seconds,
                "live_voice_seconds": live_v_sec,
                "voice_xp": voice_xp,
                "total_xp": total_xp,
                "total_info": compute_level_info(total_xp),
                "chat_info": compute_level_info(chat_xp),
                "voice_info": compute_level_info(voice_seconds // VOICE_SECONDS_PER_XP),
            }
        )

    # 1) 종합 순위 부여
    by_total = sorted(
        entries,
        key=lambda e: (-e["total_xp"], -e["chat_count"], -e["voice_seconds"], e["user_id"]),
    )
    for idx, e in enumerate(by_total, 1):
        e["total_rank"] = idx

    # 2) 채팅 순위 부여 (채팅 기록 있는 유저만)
    by_chat = sorted(
        [e for e in entries if e["chat_count"] > 0 or e["chat_xp"] > 0],
        key=lambda e: (-e["chat_xp"], -e["chat_count"], e["user_id"]),
    )
    for e in entries:
        e["chat_rank"] = None
    for idx, e in enumerate(by_chat, 1):
        e["chat_rank"] = idx

    # 3) 음성 순위 부여 (음성 기록 있는 유저만)
    by_voice = sorted(
        [e for e in entries if e["voice_seconds"] > 0],
        key=lambda e: (-e["voice_seconds"], -e["voice_xp"], e["user_id"]),
    )
    for e in entries:
        e["voice_rank"] = None
    for idx, e in enumerate(by_voice, 1):
        e["voice_rank"] = idx

    if sort_by == "chat":
        return by_chat
    if sort_by == "voice":
        return by_voice
    return by_total


def get_user_rank_summary(
    data: Optional[dict],
    guild_id: Any,
    user_id: Any,
    *,
    display_name: str = "",
    live_chat_map: Optional[Dict[str, Tuple[str, int, int]]] = None,
    live_voice_map: Optional[Dict[str, Tuple[str, int]]] = None,
) -> Dict[str, Any]:
    """특정 유저의 종합/채팅/음성 랭크 요약과 서버 전체 집계 인원을 반환합니다."""
    u_key = str(user_id)
    all_ranked = compute_guild_rankings(
        data,
        guild_id,
        live_chat_map=live_chat_map,
        live_voice_map=live_voice_map,
        sort_by="total",
    )
    chat_ranked_count = sum(1 for e in all_ranked if e.get("chat_rank") is not None)
    voice_ranked_count = sum(1 for e in all_ranked if e.get("voice_rank") is not None)

    found = next((e for e in all_ranked if e["user_id"] == u_key), None)
    if found is None:
        empty_lv = compute_level_info(0)
        return {
            "user_id": u_key,
            "name": display_name or f"User-{u_key}",
            "chat_count": 0,
            "chat_xp": 0,
            "voice_seconds": 0,
            "live_voice_seconds": 0,
            "voice_xp": 0,
            "total_xp": 0,
            "total_info": empty_lv,
            "chat_info": empty_lv,
            "voice_info": empty_lv,
            "total_rank": None,
            "chat_rank": None,
            "voice_rank": None,
            "total_ranked_users": len(all_ranked),
            "chat_ranked_users": chat_ranked_count,
            "voice_ranked_users": voice_ranked_count,
        }

    result = dict(found)
    if display_name:
        result["name"] = display_name
    result["total_ranked_users"] = len(all_ranked)
    result["chat_ranked_users"] = chat_ranked_count
    result["voice_ranked_users"] = voice_ranked_count
    return result


# ==========================================
# 🪪 고화질 PNG 활동 랭크 카드 생성기 (960 × 380)
# ==========================================
_KST_TZ = datetime.timezone(datetime.timedelta(hours=9))


def _card_font(size: int, bold: bool = False):
    try:
        import core as _core_mod  # 지연 임포트로 순수 유닛테스트 결합 최소화

        fn = getattr(_core_mod, "_get_grid_font", None)
        if callable(fn):
            f = fn(size, bold=bold)
            if f is not None:
                return f
    except Exception:
        pass
    if ImageFont is not None:
        try:
            return ImageFont.load_default()
        except Exception:
            return None
    return None


def _card_sanitize(text: Any) -> str:
    raw = str(text or "")
    try:
        import core as _core_mod

        fn = getattr(_core_mod, "_sanitize_grid_text", None)
        if callable(fn):
            return str(fn(raw))
    except Exception:
        pass
    return _WHITESPACE_RE.sub(" ", _ZERO_WIDTH_RE.sub("", raw)).strip()


def _card_fit_text(draw: Any, text: Any, font: Any, max_width: int) -> str:
    clean = _card_sanitize(text)
    if not clean or font is None:
        return clean
    try:
        box = draw.textbbox((0, 0), clean, font=font)
        if (box[2] - box[0]) <= max_width:
            return clean
        ell = "..."
        lo, hi = 0, len(clean)
        best = ell
        while lo <= hi:
            mid = (lo + hi) // 2
            cand = clean[:mid].rstrip() + ell
            cbox = draw.textbbox((0, 0), cand, font=font)
            if (cbox[2] - cbox[0]) <= max_width:
                best = cand
                lo = mid + 1
            else:
                hi = mid - 1
        return best
    except Exception:
        return clean[:24]


def _card_contrast_fg(rgb: Tuple[int, int, int]) -> Tuple[int, int, int, int]:
    r, g, b = rgb
    luminance = (0.299 * r) + (0.587 * g) + (0.114 * b)
    return (15, 23, 42, 255) if luminance >= 150 else (248, 250, 252, 255)


def _draw_rounded_progress_bar(
    draw: Any,
    x: int,
    y: int,
    width: int,
    height: int,
    ratio: float,
    accent_rgb: Tuple[int, int, int],
) -> None:
    radius = max(3, height // 2)
    r, g, b = accent_rgb
    draw.rounded_rectangle(
        [x, y, x + width, y + height],
        radius=radius,
        fill=(22, 31, 54, 245),
        outline=(255, 255, 255, 28),
        width=1,
    )
    clamped = max(0.0, min(1.0, float(ratio)))
    if clamped <= 0.0:
        return
    fill_w = max(height, int(round(width * clamped)))
    fill_w = min(width, fill_w)
    draw.rounded_rectangle(
        [x, y, x + fill_w, y + height],
        radius=radius,
        fill=(r, g, b, 255),
    )
    # 상단 은은한 하이라이트 라인으로 입체감 연출
    hi_r = min(255, r + 48)
    hi_g = min(255, g + 48)
    hi_b = min(255, b + 48)
    if fill_w > radius * 2 and height >= 10:
        draw.rounded_rectangle(
            [x + 2, y + 2, x + fill_w - 2, y + max(4, height // 2)],
            radius=max(2, radius // 2),
            fill=(hi_r, hi_g, hi_b, 110),
        )


def render_activity_rank_card_png(
    summary: Dict[str, Any],
    *,
    guild_name: str = "",
    avatar_bytes: Optional[bytes] = None,
) -> Optional[io.BytesIO]:
    """
    서버 활동 랭크 카드 960×380 고화질 PNG 합성기:
    - 상단: 원형 아바타(티어 글로우 링 + LIVE 배지) · 닉네임 · 티어/서버 배지 · 서버 종합 순위(#N) & 레벨 카드
    - 중단: 풀폭 레벨 XP 프로그레스 바 + 다음 레벨 잔여 XP
    - 하단: 💬 CHAT RANK / 🔊 VOICE RANK 2열 글래스 스탯 카드 (횟수/시간 · 순위 · 레벨 · 미니 바)
    """
    if Image is None or ImageDraw is None:
        return None
    if not isinstance(summary, dict):
        return None

    img = None
    glow_layer = None
    try:
        w, h = 960, 380
        total_info = summary.get("total_info") or compute_level_info(int(summary.get("total_xp", 0) or 0))
        chat_info = summary.get("chat_info") or compute_level_info(int(summary.get("chat_xp", 0) or 0))
        voice_info = summary.get("voice_info") or compute_level_info(int(summary.get("voice_xp", 0) or 0))

        level = int(total_info.get("level", 1) or 1)
        tier_name = str(total_info.get("tier_name") or "새싹")
        accent = get_rank_tier_color(level)
        ar, ag, ab = accent
        pill_fg = _card_contrast_fg(accent)

        img = Image.new("RGBA", (w, h), (10, 15, 28, 255))
        draw = ImageDraw.Draw(img)

        # 1) 미드나잇 슬레이트 그라데이션 배경 (티어 컬러 은은히 틴트)
        for y in range(h):
            ratio = y / float(h)
            r = int(11 + ar * 0.10 * (1.0 - ratio) + 12 * ratio)
            g = int(16 + ag * 0.11 * (1.0 - ratio) + 15 * ratio)
            b = int(31 + ab * 0.16 * (1.0 - ratio) + 27 * ratio)
            draw.line([(0, y), (w, y)], fill=(min(255, r), min(255, g), min(255, b), 255))

        # 2) 배경 앰비언트 글로우 (좌상단·우하단 은은한 빛 번짐)
        glow_layer = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        gdraw = ImageDraw.Draw(glow_layer)
        gdraw.ellipse([-90, -110, 340, 260], fill=(ar, ag, ab, 32))
        gdraw.ellipse([660, 170, 1080, 480], fill=(56, 189, 248, 24))
        gdraw.ellipse([360, -140, 820, 180], fill=(168, 85, 247, 18))
        img = Image.alpha_composite(img, glow_layer)
        draw = ImageDraw.Draw(img)

        # 3) 외곽 글래스 프레임
        draw.rounded_rectangle([10, 10, w - 10, h - 10], radius=22, outline=(ar, ag, ab, 210), width=3)
        draw.rounded_rectangle([18, 18, w - 18, h - 18], radius=16, outline=(255, 255, 255, 34), width=1)

        # 폰트 로드
        f_name = _card_font(32, bold=True)
        f_rank = _card_font(34, bold=True)
        f_stat = _card_font(25, bold=True)
        f_sub = _card_font(17, bold=True)
        f_body = _card_font(15, bold=False)
        f_sm_b = _card_font(14, bold=True)
        f_xs = _card_font(12, bold=True)

        # 4) 좌측 원형 아바타 (116 × 116)
        av_x, av_y, av_size = 36, 34, 114
        # 티어 외곽 글로우 링
        draw.ellipse(
            [av_x - 5, av_y - 5, av_x + av_size + 5, av_y + av_size + 5],
            fill=(15, 23, 42, 255),
            outline=(ar, ag, ab, 245),
            width=4,
        )
        av_pasted = False
        if avatar_bytes:
            try:
                with Image.open(io.BytesIO(avatar_bytes)) as raw_av:
                    av_rgba = raw_av.convert("RGBA")
                    aw, ah = av_rgba.size
                    side = min(aw, ah)
                    left = (aw - side) // 2
                    top = (ah - side) // 2
                    av_crop = av_rgba.crop((left, top, left + side, top + side))
                    resampler = getattr(getattr(Image, "Resampling", Image), "LANCZOS", 1)
                    av_resized = av_crop.resize((av_size, av_size), resampler)
                mask = Image.new("L", (av_size, av_size), 0)
                ImageDraw.Draw(mask).ellipse([0, 0, av_size - 1, av_size - 1], fill=255)
                img.paste(av_resized, (av_x, av_y), mask)
                av_resized.close()
                mask.close()
                av_pasted = True
            except Exception:
                av_pasted = False

        if not av_pasted:
            draw.ellipse([av_x, av_y, av_x + av_size, av_y + av_size], fill=(24, 35, 64, 255))
            initial = _card_sanitize(summary.get("name") or "U")[:1].upper() or "U"
            f_init = _card_font(44, bold=True)
            if f_init:
                ib = draw.textbbox((0, 0), initial, font=f_init)
                ix = av_x + (av_size - (ib[2] - ib[0])) // 2
                iy = av_y + (av_size - (ib[3] - ib[1])) // 2 - 4
                draw.text((ix, iy), initial, font=f_init, fill=(ar, ag, ab, 255))

        live_voice_sec = int(summary.get("live_voice_seconds", 0) or 0)
        if live_voice_sec > 0:
            dx = av_x + av_size - 22
            dy = av_y + av_size - 22
            draw.ellipse([dx - 3, dy - 3, dx + 23, dy + 23], fill=(12, 18, 34, 255))
            draw.ellipse([dx, dy, dx + 20, dy + 20], fill=(34, 197, 94, 255))

        # 5) 중앙 유저 아이덴티티 영역 (x=172..634)
        cx = 172
        pill_x = cx
        tier_pill_txt = _card_sanitize(f"{tier_name} TIER")
        tb = draw.textbbox((0, 0), tier_pill_txt, font=f_xs) if f_xs else (0, 0, 74, 14)
        tp_w = (tb[2] - tb[0]) + 20
        draw.rounded_rectangle([pill_x, 36, pill_x + tp_w, 60], radius=12, fill=(ar, ag, ab, 245))
        draw.text((pill_x + 10, 41), tier_pill_txt, font=f_xs, fill=pill_fg)
        pill_x += tp_w + 8

        if guild_name:
            g_pill = _card_fit_text(draw, guild_name, f_xs, 200)
            gb = draw.textbbox((0, 0), g_pill, font=f_xs) if f_xs else (0, 0, 80, 14)
            gp_w = (gb[2] - gb[0]) + 20
            draw.rounded_rectangle(
                [pill_x, 36, pill_x + gp_w, 60],
                radius=12,
                fill=(24, 34, 60, 235),
                outline=(148, 163, 184, 95),
                width=1,
            )
            draw.text((pill_x + 10, 41), g_pill, font=f_xs, fill=(203, 213, 225, 255))
            pill_x += gp_w + 8

        if live_voice_sec > 0 and pill_x < 540:
            live_txt = "LIVE VOICE"
            lb = draw.textbbox((0, 0), live_txt, font=f_xs) if f_xs else (0, 0, 72, 14)
            lp_w = (lb[2] - lb[0]) + 24
            draw.rounded_rectangle(
                [pill_x, 36, pill_x + lp_w, 60],
                radius=12,
                fill=(20, 62, 46, 240),
                outline=(52, 211, 153, 210),
                width=1,
            )
            draw.ellipse([pill_x + 8, 44, pill_x + 15, 51], fill=(52, 211, 153, 255))
            draw.text((pill_x + 19, 41), live_txt, font=f_xs, fill=(167, 243, 208, 255))

        uname = _card_fit_text(draw, summary.get("name") or "멤버", f_name, 456)
        draw.text((cx, 69), uname, font=f_name, fill=(248, 250, 252, 255))

        total_xp = int(summary.get("total_xp", 0) or 0)
        total_users = int(summary.get("total_ranked_users", 0) or 0)
        sub_txt = (
            f"누적 총 경험치 {total_xp:,} XP  ·  서버 활동자 {total_users:,}명 집계"
            if total_users > 0
            else "첫 채팅 또는 음성 채널 참여로 랭크를 시작해 보세요"
        )
        draw.text((cx, 117), _card_fit_text(draw, sub_txt, f_body, 456), font=f_body, fill=(148, 163, 184, 240))

        # 6) 우상단 히어로 순위 & 레벨 박스 (x=646..924, y=34..148)
        rx, ry, rw, rh = 646, 34, 278, 114
        draw.rounded_rectangle(
            [rx, ry, rx + rw, ry + rh],
            radius=16,
            fill=(15, 23, 42, 235),
            outline=(ar, ag, ab, 175),
            width=2,
        )
        # 세로 분할선
        mid_x = rx + 148
        draw.line([(mid_x, ry + 18), (mid_x, ry + rh - 18)], fill=(255, 255, 255, 36), width=1)

        draw.text((rx + 18, ry + 16), "SERVER RANK", font=f_xs, fill=(148, 163, 184, 230))
        t_rank = summary.get("total_rank")
        rank_val = f"#{int(t_rank):,}" if t_rank else "-"
        draw.text((rx + 18, ry + 38), _card_fit_text(draw, rank_val, f_rank, 120), font=f_rank, fill=(ar, ag, ab, 255))
        rank_sub = f"/ {total_users:,}명" if (t_rank and total_users > 0) else "순위권 외"
        draw.text((rx + 18, ry + 84), rank_sub, font=f_xs, fill=(148, 163, 184, 225))

        draw.text((mid_x + 18, ry + 16), "LEVEL", font=f_xs, fill=(148, 163, 184, 230))
        lv_val = f"Lv.{level}"
        draw.text((mid_x + 18, ry + 38), _card_fit_text(draw, lv_val, f_rank, 108), font=f_rank, fill=(248, 250, 252, 255))
        draw.text((mid_x + 18, ry + 84), _card_sanitize(tier_name), font=f_xs, fill=(ar, ag, ab, 235))

        # 7) 중단 풀폭 종합 XP 프로그레스 바 (x=36..924, y=166..210)
        cur_xp = int(total_info.get("cur_xp", 0) or 0)
        next_xp = max(1, int(total_info.get("next_xp", 100) or 100))
        pct = float(total_info.get("pct", 0.0) or 0.0)
        rem_xp = max(0, next_xp - cur_xp)

        xp_left = _card_sanitize(f"LV.{level} -> LV.{level + 1}  ·  다음 레벨까지 {rem_xp:,} XP")
        xp_right = _card_sanitize(f"{cur_xp:,} / {next_xp:,} XP  ({pct:.1f}%)")
        draw.text((38, 164), xp_left, font=f_sm_b, fill=(203, 213, 225, 245))
        if f_sm_b:
            xrb = draw.textbbox((0, 0), xp_right, font=f_sm_b)
            draw.text((w - 38 - (xrb[2] - xrb[0]), 164), xp_right, font=f_sm_b, fill=(ar, ag, ab, 255))
        else:
            draw.text((680, 164), xp_right, font=f_sm_b, fill=(ar, ag, ab, 255))

        _draw_rounded_progress_bar(draw, 36, 189, w - 72, 18, cur_xp / float(next_xp), accent)

        # 8) 하단 2열 글래스 스탯 패널 (CHAT RANK & VOICE RANK)
        panel_y, panel_h = 224, 118
        panel_w = 434
        chat_rgb = (56, 189, 248)
        voice_rgb = (52, 211, 153)

        # --- 좌측: CHAT RANK 패널 ---
        lx = 36
        draw.rounded_rectangle(
            [lx, panel_y, lx + panel_w, panel_y + panel_h],
            radius=16,
            fill=(15, 23, 42, 232),
            outline=(chat_rgb[0], chat_rgb[1], chat_rgb[2], 140),
            width=1,
        )
        draw.rounded_rectangle([lx + 12, panel_y + 16, lx + 18, panel_y + panel_h - 16], radius=3, fill=(*chat_rgb, 255))

        # 미니 벡터 채팅 말풍선 아이콘
        ix, iy = lx + 30, panel_y + 18
        draw.rounded_rectangle([ix, iy, ix + 20, iy + 14], radius=4, fill=(*chat_rgb, 235))
        draw.polygon([(ix + 4, iy + 14), (ix + 10, iy + 14), (ix + 4, iy + 19)], fill=(*chat_rgb, 235))
        draw.text((ix + 28, panel_y + 17), "CHAT RANK", font=f_sm_b, fill=(186, 230, 253, 255))

        c_rank = summary.get("chat_rank")
        c_users = int(summary.get("chat_ranked_users", 0) or 0)
        c_lv = int(chat_info.get("level", 1) or 1)
        c_badge = f"#{int(c_rank):,}위 · Lv.{c_lv}" if c_rank else f"미집계 · Lv.{c_lv}"
        cb = draw.textbbox((0, 0), c_badge, font=f_xs) if f_xs else (0, 0, 96, 14)
        cb_w = (cb[2] - cb[0]) + 18
        draw.rounded_rectangle(
            [lx + panel_w - cb_w - 16, panel_y + 14, lx + panel_w - 16, panel_y + 36],
            radius=10,
            fill=(19, 43, 66, 240),
            outline=(*chat_rgb, 175),
            width=1,
        )
        draw.text((lx + panel_w - cb_w - 7, panel_y + 18), c_badge, font=f_xs, fill=(125, 211, 252, 255))

        chat_cnt = int(summary.get("chat_count", 0) or 0)
        chat_xp = int(summary.get("chat_xp", 0) or 0)
        c_main = f"{chat_cnt:,}회"
        draw.text((lx + 30, panel_y + 46), _card_fit_text(draw, c_main, f_stat, 210), font=f_stat, fill=(248, 250, 252, 255))

        c_xp_txt = f"{chat_xp:,} XP" + (f" · {c_users:,}명 중" if c_rank and c_users > 0 else "")
        cxb = draw.textbbox((0, 0), c_xp_txt, font=f_sm_b) if f_sm_b else (0, 0, 100, 16)
        draw.text((lx + panel_w - 18 - (cxb[2] - cxb[0]), panel_y + 56), c_xp_txt, font=f_sm_b, fill=(125, 211, 252, 245))

        c_cur = int(chat_info.get("cur_xp", 0) or 0)
        c_nxt = max(1, int(chat_info.get("next_xp", 100) or 100))
        _draw_rounded_progress_bar(draw, lx + 30, panel_y + 92, panel_w - 48, 10, c_cur / float(c_nxt), chat_rgb)

        # --- 우측: VOICE RANK 패널 ---
        vx = lx + panel_w + 20
        draw.rounded_rectangle(
            [vx, panel_y, vx + panel_w, panel_y + panel_h],
            radius=16,
            fill=(15, 23, 42, 232),
            outline=(voice_rgb[0], voice_rgb[1], voice_rgb[2], 140),
            width=1,
        )
        draw.rounded_rectangle([vx + 12, panel_y + 16, vx + 18, panel_y + panel_h - 16], radius=3, fill=(*voice_rgb, 255))

        # 미니 벡터 오디오 파형 아이콘
        wx, wy = vx + 30, panel_y + 17
        for bar_i, bar_h in enumerate((8, 16, 12, 18, 9)):
            bx = wx + bar_i * 5
            by = wy + (18 - bar_h) // 2
            draw.rounded_rectangle([bx, by, bx + 3, by + bar_h], radius=1, fill=(*voice_rgb, 240))
        draw.text((wx + 31, panel_y + 17), "VOICE RANK", font=f_sm_b, fill=(167, 243, 208, 255))

        v_rank = summary.get("voice_rank")
        v_users = int(summary.get("voice_ranked_users", 0) or 0)
        v_lv = int(voice_info.get("level", 1) or 1)
        v_badge = f"#{int(v_rank):,}위 · Lv.{v_lv}" if v_rank else f"미집계 · Lv.{v_lv}"
        vb = draw.textbbox((0, 0), v_badge, font=f_xs) if f_xs else (0, 0, 96, 14)
        vb_w = (vb[2] - vb[0]) + 18
        draw.rounded_rectangle(
            [vx + panel_w - vb_w - 16, panel_y + 14, vx + panel_w - 16, panel_y + 36],
            radius=10,
            fill=(16, 54, 46, 240),
            outline=(*voice_rgb, 175),
            width=1,
        )
        draw.text((vx + panel_w - vb_w - 7, panel_y + 18), v_badge, font=f_xs, fill=(110, 231, 183, 255))

        v_dur = format_voice_duration(int(summary.get("voice_seconds", 0) or 0))
        v_xp = int(summary.get("voice_xp", 0) or 0)
        draw.text((vx + 30, panel_y + 46), _card_fit_text(draw, v_dur, f_stat, 220), font=f_stat, fill=(248, 250, 252, 255))

        v_xp_txt = f"{v_xp:,} XP" + (f" · {v_users:,}명 중" if v_rank and v_users > 0 else "")
        vxb = draw.textbbox((0, 0), v_xp_txt, font=f_sm_b) if f_sm_b else (0, 0, 100, 16)
        draw.text((vx + panel_w - 18 - (vxb[2] - vxb[0]), panel_y + 56), v_xp_txt, font=f_sm_b, fill=(110, 231, 183, 245))

        v_cur = int(voice_info.get("cur_xp", 0) or 0)
        v_nxt = max(1, int(voice_info.get("next_xp", 100) or 100))
        _draw_rounded_progress_bar(draw, vx + 30, panel_y + 92, panel_w - 48, 10, v_cur / float(v_nxt), voice_rgb)

        # 9) 하단 푸터 스트립 (y=351)
        now_str = datetime.datetime.now(_KST_TZ).strftime("%Y-%m-%d %H:%M KST")
        footer_left = _card_sanitize("norosi ACTIVITY RANK CARD  ·  도배 방지 자동 적용")
        draw.text((38, 349), footer_left, font=f_xs, fill=(148, 163, 184, 210))
        if f_xs:
            frb = draw.textbbox((0, 0), now_str, font=f_xs)
            draw.text((w - 38 - (frb[2] - frb[0]), 349), now_str, font=f_xs, fill=(148, 163, 184, 195))

        buf = io.BytesIO()
        img.save(buf, format="PNG", compress_level=1)
        buf.seek(0)
        return buf
    except Exception as e:
        print(f"⚠️ [rank_core] 랭크 카드 PNG 생성 예외: {e}", flush=True)
        return None
    finally:
        for obj in (glow_layer, img):
            if obj is not None:
                try:
                    obj.close()
                except Exception:
                    pass


async def build_activity_rank_card_bytes(
    guild: Any,
    data: Optional[dict],
    target: Any,
    *,
    live_chat_map: Optional[Dict[str, Tuple[str, int, int]]] = None,
    live_voice_map: Optional[Dict[str, Tuple[str, int]]] = None,
    avatar_bytes: Optional[bytes] = None,
) -> Tuple[Dict[str, Any], Optional[io.BytesIO]]:
    """유저 아바타를 비동기 로드한 뒤 활동 랭크 요약 dict와 PNG 버퍼를 반환합니다."""
    guild_id = getattr(guild, "id", 0) or 0
    guild_name = str(getattr(guild, "name", "") or "")
    t_id = getattr(target, "id", 0) or 0
    t_name = str(getattr(target, "display_name", None) or getattr(target, "name", None) or "멤버")

    summary = get_user_rank_summary(
        data,
        guild_id,
        t_id,
        display_name=t_name,
        live_chat_map=live_chat_map,
        live_voice_map=live_voice_map,
    )

    if Image is None:
        return summary, None

    if avatar_bytes is None and target is not None:
        disp_av = getattr(target, "display_avatar", None)
        if disp_av is not None and hasattr(disp_av, "read"):
            try:
                avatar_bytes = await asyncio.wait_for(disp_av.read(), timeout=2.5)
            except Exception:
                avatar_bytes = None
        if avatar_bytes is None and disp_av is not None:
            av_url = str(getattr(disp_av, "url", "") or "")
            if aiohttp is not None and av_url.startswith(("http://", "https://")) and "example.com" not in av_url:
                try:
                    timeout = aiohttp.ClientTimeout(total=2.5)
                    async with aiohttp.ClientSession(timeout=timeout) as session:
                        async with session.get(av_url) as resp:
                            if resp.status == 200:
                                avatar_bytes = await resp.read()
                except Exception:
                    avatar_bytes = None

    png_buf = await asyncio.to_thread(
        render_activity_rank_card_png,
        summary,
        guild_name=guild_name,
        avatar_bytes=avatar_bytes,
    )
    return summary, png_buf

