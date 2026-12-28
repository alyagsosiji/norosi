"""
rank_core.py - norosi 채팅·음성 랭크 핵심 계산, 도배 방지, 음성 세션 추적, 제외 채널/카테고리 판별 순수 로직
"""

from __future__ import annotations

import asyncio
import datetime
import io
import os
import re
import time
from typing import Any, Dict, Iterable, List, Optional, Sequence, Set, Tuple

try:
    from PIL import Image, ImageDraw, ImageFilter, ImageFont
except ImportError:
    Image = None  # type: ignore[assignment]
    ImageDraw = None  # type: ignore[assignment]
    ImageFilter = None  # type: ignore[assignment]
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
        is_attachment_only = (not norm) and has_attachment
        att_cooldown_sec = max(30.0, self.cooldown_sec * 3.0)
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
            if is_attachment_only:
                last_att_ts = float(entry.get("last_att_ts", -1e9))
                if (ts - last_att_ts) < att_cooldown_sec:
                    return False, "attachment_cooldown", 0
                att_recent = [
                    float(a_ts)
                    for a_ts in (entry.get("att_recent") or [])
                    if (ts - float(a_ts)) < self.duplicate_window_sec
                ]
                entry["att_recent"] = att_recent
                if len(att_recent) >= 2:
                    return False, "attachment_duplicate", 0
            elif norm and any(r_txt == norm for _, r_txt in recent):
                return False, "duplicate", 0
        else:
            entry = {"last_ts": -1e9, "recent": [], "last_att_ts": -1e9, "att_recent": []}
            self._state[key] = entry

        # 통과: 상태 기록 및 XP 계산
        entry["last_ts"] = ts
        if is_attachment_only:
            entry["last_att_ts"] = ts
            att_recent = list(entry.get("att_recent") or [])
            att_recent.append(ts)
            entry["att_recent"] = att_recent[-CHAT_RECENT_HISTORY_SIZE:]
        elif norm:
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

    @classmethod
    def is_member_voice_eligible(
        cls,
        member: Any,
        channel: Any,
        guild: Any = None,
        *,
        data: Optional[dict] = None,
        excluded_ids: Optional[Set[str]] = None,
        voice_state: Any = None,
    ) -> bool:
        if member is None or getattr(member, "bot", False):
            return False
        if not cls.is_voice_channel_eligible(channel, guild, data=data, excluded_ids=excluded_ids):
            return False
        vs = voice_state if voice_state is not None else getattr(member, "voice", None)
        if vs is not None and (getattr(vs, "self_deaf", False) or getattr(vs, "deaf", False)):
            return False
        ch_members = getattr(channel, "members", None)
        if ch_members is not None:
            human_count = sum(1 for m in ch_members if not getattr(m, "bot", False))
            if len(ch_members) > 0 and human_count <= 1:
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
        after_state: Any = None,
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

        after_ok = self.is_member_voice_eligible(
            member,
            after_channel,
            guild,
            data=data,
            excluded_ids=excluded_ids,
            voice_state=after_state,
        )
        existing = self._active.get(key)

        settled = 0
        if existing is not None:
            if after_ok:
                # 유효 음성 채널 간 이동: 진행 중인 세션을 끊지 않고 채널만 갱신
                existing["channel_id"] = str(getattr(after_channel, "id", ""))
                existing["name"] = display_name
                return 0
            # 퇴장, 음소거(헤드셋 끔), 혼자 남음, 또는 제외/AFK 채널로 이동: 이전 세션 정산 후 일시정지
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

    def reconcile_channel_members(
        self,
        guild: Any,
        channel: Any,
        *,
        data: Optional[dict] = None,
        excluded_ids: Optional[Set[str]] = None,
        now: Optional[float] = None,
    ) -> Dict[str, Tuple[str, int]]:
        """채널 내 다른 멤버들의 solo/deaf 자격 변화를 즉시 반영(정산·일시정지 또는 재개)합니다."""
        if guild is None or channel is None:
            return {}
        ts = float(time.monotonic() if now is None else now)
        g_key = str(getattr(guild, "id", ""))
        if not g_key:
            return {}
        settled_map: Dict[str, Tuple[str, int]] = {}
        for m in getattr(channel, "members", None) or []:
            if getattr(m, "bot", False):
                continue
            u_key = str(getattr(m, "id", ""))
            if not u_key:
                continue
            key = (g_key, u_key)
            display_name = str(getattr(m, "display_name", None) or getattr(m, "name", None) or f"User-{u_key}")
            eligible = self.is_member_voice_eligible(m, channel, guild, data=data, excluded_ids=excluded_ids)
            existing = self._active.get(key)
            if existing is not None and not eligible:
                elapsed = int(max(0.0, ts - float(existing.get("started_ts", ts))))
                self._active.pop(key, None)
                if elapsed >= self.min_session_sec:
                    settled_map[u_key] = (display_name, elapsed)
            elif existing is None and eligible:
                self._active[key] = {
                    "channel_id": str(getattr(channel, "id", "")),
                    "started_ts": ts,
                    "name": display_name,
                }
        return settled_map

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
                if not self.is_member_voice_eligible(m, ch, guild, data=data, excluded_ids=excluded_ids):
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
# 🪪 고화질 PNG 활동 랭크 카드 생성기 (1000 × 410)
# ==========================================
_KST_TZ = datetime.timezone(datetime.timedelta(hours=9))
_RANK_FONT_CACHE: Dict[Tuple[int, bool], Any] = {}


def _card_font(size: int, bold: bool = False):
    key = (int(size), bool(bold))
    cached = _RANK_FONT_CACHE.get(key)
    if cached is not None:
        return cached

    loaded = None
    try:
        import core as _core_mod  # 지연 임포트로 순수 유닛테스트 결합 최소화

        fn = getattr(_core_mod, "_get_grid_font", None)
        if callable(fn):
            f = fn(size, bold=bold)
            if f is not None:
                loaded = f
    except Exception:
        loaded = None

    if loaded is None and ImageFont is not None:
        base_dir = os.path.dirname(os.path.abspath(__file__))
        candidates = (
            [
                os.path.join(base_dir, "assets", "fonts", "NanumGothic-Bold.ttf"),
                os.path.join(base_dir, "assets", "fonts", "NanumGothic-Regular.ttf"),
                "/usr/share/fonts/truetype/nanum/NanumGothicBold.ttf",
                "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
            ]
            if bold
            else [
                os.path.join(base_dir, "assets", "fonts", "NanumGothic-Regular.ttf"),
                os.path.join(base_dir, "assets", "fonts", "NanumGothic-Bold.ttf"),
                "/usr/share/fonts/truetype/nanum/NanumGothic.ttf",
                "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
            ]
        )
        for fp in candidates:
            if os.path.exists(fp):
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

    if loaded is not None and len(_RANK_FONT_CACHE) < 64:
        _RANK_FONT_CACHE[key] = loaded
    return loaded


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


def _text_metrics(draw: Any, text: str, font: Any) -> Tuple[int, int, int, int]:
    """(width, height, x_bearing, y_bearing)를 안전하게 반환합니다."""
    if not text:
        return 0, 0, 0, 0
    if font is None:
        return len(text) * 8, 14, 0, 0
    try:
        bx0, by0, bx1, by1 = draw.textbbox((0, 0), text, font=font)
        return max(0, int(bx1 - bx0)), max(0, int(by1 - by0)), int(bx0), int(by0)
    except Exception:
        return len(text) * 8, 14, 0, 0


def _card_fit_text(draw: Any, text: Any, font: Any, max_width: int) -> str:
    clean = _card_sanitize(text)
    if not clean or font is None or max_width <= 0:
        return clean
    try:
        tw, _, _, _ = _text_metrics(draw, clean, font)
        if tw <= max_width:
            return clean
        ell = "..."
        lo, hi = 0, len(clean)
        best = ell
        while lo <= hi:
            mid = (lo + hi) // 2
            cand = clean[:mid].rstrip() + ell
            cw, _, _, _ = _text_metrics(draw, cand, font)
            if cw <= max_width:
                best = cand
                lo = mid + 1
            else:
                hi = mid - 1
        return best
    except Exception:
        return clean[:24]


def _pick_fitted_font(draw: Any, text: str, max_width: int, sizes: Sequence[int], *, bold: bool = True):
    """긴 숫자/레벨 텍스트가 잘리지 않도록 자연스럽게 폰트 크기를 자동 조절합니다."""
    clean = _card_sanitize(text)
    last_font = None
    for sz in sizes:
        f = _card_font(sz, bold=bold)
        last_font = f
        if f is None:
            continue
        tw, _, _, _ = _text_metrics(draw, clean, f)
        if tw <= max_width:
            return f, clean
    return last_font, _card_fit_text(draw, clean, last_font, max_width)


def _card_contrast_fg(rgb: Tuple[int, int, int]) -> Tuple[int, int, int, int]:
    r, g, b = rgb
    luminance = (0.299 * r) + (0.587 * g) + (0.114 * b)
    return (13, 19, 33, 255) if luminance >= 152 else (248, 250, 252, 255)


def _mix_rgb(c1: Tuple[int, int, int], c2: Tuple[int, int, int], t: float) -> Tuple[int, int, int]:
    k = max(0.0, min(1.0, float(t)))
    return (
        int(round(c1[0] + (c2[0] - c1[0]) * k)),
        int(round(c1[1] + (c2[1] - c1[1]) * k)),
        int(round(c1[2] + (c2[2] - c1[2]) * k)),
    )


def _make_supersampled_mask(size: Tuple[int, int], *, radius: int = 0, circle: bool = False):
    """4x 슈퍼샘플링으로 계단 현상 없는 매끄러운 원형/둥근 사각형 마스크를 생성합니다."""
    w, h = int(size[0]), int(size[1])
    scale = 4
    big = Image.new("L", (w * scale, h * scale), 0)
    bdraw = ImageDraw.Draw(big)
    if circle:
        bdraw.ellipse([0, 0, w * scale - 1, h * scale - 1], fill=255)
    else:
        bdraw.rounded_rectangle([0, 0, w * scale - 1, h * scale - 1], radius=max(1, radius * scale), fill=255)
    resampler = getattr(getattr(Image, "Resampling", Image), "LANCZOS", 1)
    mask = big.resize((w, h), resampler)
    try:
        big.close()
    except Exception:
        pass
    return mask


def _draw_soft_orb(layer_draw: Any, cx: int, cy: int, radius: int, rgb: Tuple[int, int, int], peak_alpha: int) -> None:
    """부드러운 동심원 감쇠로 자연스러운 빛 번짐을 그립니다 (GaussianBlur 미지원 환경도 매끄럽게 유지)."""
    r, g, b = rgb
    steps = 7
    for idx in range(steps, 0, -1):
        frac = idx / float(steps)
        cur_r = int(round(radius * frac))
        # 바깥쪽은 아주 옅고 중심부만 은은하게
        a = max(1, int(round(peak_alpha * ((1.0 - frac * 0.82) ** 1.6) / 2.2)))
        layer_draw.ellipse([cx - cur_r, cy - cur_r, cx + cur_r, cy + cur_r], fill=(r, g, b, a))


def _draw_glass_box(
    canvas: Any,
    box: Tuple[int, int, int, int],
    *,
    radius: int,
    fill_rgba: Tuple[int, int, int, int],
    outline_rgba: Optional[Tuple[int, int, int, int]] = None,
    top_highlight_rgba: Optional[Tuple[int, int, int, int]] = None,
    shadow_offset: int = 0,
    shadow_alpha: int = 0,
    width: int = 1,
) -> Any:
    """RGBA 알파 덮어쓰기 버그 없이 자연스럽게 합성되는 글래스모피즘 패널을 그립니다."""
    x0, y0, x1, y1 = box
    layer = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
    ldraw = ImageDraw.Draw(layer)
    if shadow_offset > 0 and shadow_alpha > 0:
        ldraw.rounded_rectangle(
            [x0, y0 + shadow_offset, x1, y1 + shadow_offset],
            radius=radius,
            fill=(2, 6, 18, shadow_alpha),
        )
    ldraw.rounded_rectangle(
        [x0, y0, x1, y1],
        radius=radius,
        fill=fill_rgba,
        outline=outline_rgba,
        width=width,
    )
    if top_highlight_rgba is not None and (x1 - x0) > radius * 2:
        ldraw.line([(x0 + radius, y0 + 1), (x1 - radius, y0 + 1)], fill=top_highlight_rgba, width=1)
    out = Image.alpha_composite(canvas, layer)
    try:
        layer.close()
    except Exception:
        pass
    return out


def _draw_centered_pill(
    canvas: Any,
    x: int,
    y: int,
    height: int,
    text: str,
    font: Any,
    *,
    fill_rgba: Tuple[int, int, int, int],
    text_rgba: Tuple[int, int, int, int],
    outline_rgba: Optional[Tuple[int, int, int, int]] = None,
    pad_x: int = 12,
    dot_rgba: Optional[Tuple[int, int, int, int]] = None,
) -> Tuple[Any, int]:
    """폰트 top bearing까지 보정해 한글·영문 텍스트가 정중앙에 놓이는 알약 배지를 합성합니다."""
    clean = _card_sanitize(text)
    tmp_draw = ImageDraw.Draw(canvas)
    tw, th, bx0, by0 = _text_metrics(tmp_draw, clean, font)
    dot_space = 13 if dot_rgba is not None else 0
    pill_w = max(height, tw + pad_x * 2 + dot_space)
    radius = height // 2

    layer = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
    ldraw = ImageDraw.Draw(layer)
    ldraw.rounded_rectangle(
        [x, y, x + pill_w, y + height],
        radius=radius,
        fill=fill_rgba,
        outline=outline_rgba,
        width=1 if outline_rgba else 0,
    )
    if dot_rgba is not None:
        dr = 4
        dcx = x + pad_x + dr
        dcy = y + height // 2
        ldraw.ellipse([dcx - dr, dcy - dr, dcx + dr, dcy + dr], fill=dot_rgba)

    tx = x + pad_x + dot_space - bx0
    ty = y + (height - th) // 2 - by0
    ldraw.text((tx, ty), clean, font=font, fill=text_rgba)

    out = Image.alpha_composite(canvas, layer)
    try:
        layer.close()
    except Exception:
        pass
    return out, pill_w


def _draw_gradient_progress_bar(
    canvas: Any,
    x: int,
    y: int,
    width: int,
    height: int,
    ratio: float,
    accent_rgb: Tuple[int, int, int],
) -> Any:
    """알파 구멍 없이 자연스럽게 블렌딩되는 그라데이션 XP 프로그레스 바를 합성합니다."""
    radius = max(3, height // 2)
    layer = Image.new("RGBA", canvas.size, (0, 0, 0, 0))
    ldraw = ImageDraw.Draw(layer)

    # 깊은 슬레이트 트랙 + 은은한 테두리
    ldraw.rounded_rectangle(
        [x, y, x + width, y + height],
        radius=radius,
        fill=(15, 23, 42, 215),
        outline=(255, 255, 255, 34),
        width=1,
    )

    clamped = max(0.0, min(1.0, float(ratio)))
    if clamped > 0.0:
        fill_w = min(width, max(height, int(round(width * clamped))))
        c_start = _mix_rgb(accent_rgb, (24, 34, 62), 0.16)
        c_end = _mix_rgb(accent_rgb, (255, 255, 255), 0.34)

        # 수평 그라데이션 스트립 생성 후 둥근 마스크로 클리핑
        bar_tile = Image.new("RGBA", (fill_w, height), (0, 0, 0, 0))
        bt_draw = ImageDraw.Draw(bar_tile)
        denom = max(1, fill_w - 1)
        for bx in range(fill_w):
            col = _mix_rgb(c_start, c_end, bx / float(denom))
            bt_draw.line([(bx, 0), (bx, height - 1)], fill=(*col, 255))

        # 상단 은은한 유리 하이라이트(별도 레이어 합성으로 알파 구멍 방지)
        if height >= 10:
            hi_tile = Image.new("RGBA", (fill_w, height), (0, 0, 0, 0))
            hi_draw = ImageDraw.Draw(hi_tile)
            hi_draw.rectangle([0, 0, fill_w - 1, max(2, height // 2 - 1)], fill=(255, 255, 255, 58))
            bar_tile = Image.alpha_composite(bar_tile, hi_tile)
            try:
                hi_tile.close()
            except Exception:
                pass

        bar_mask = _make_supersampled_mask((fill_w, height), radius=radius)
        bar_tile.putalpha(bar_mask)
        layer.paste(bar_tile, (x, y), bar_mask)

        # 진행 바 헤드 부분의 은은한 글로우 스팟
        if height >= 14 and fill_w >= height:
            tip_cx = x + fill_w - radius
            tip_cy = y + height // 2
            ldraw.ellipse(
                [tip_cx - 4, tip_cy - 4, tip_cx + 4, tip_cy + 4],
                fill=(255, 255, 255, 165),
            )
        for tmp in (bar_tile, bar_mask):
            try:
                tmp.close()
            except Exception:
                pass

    out = Image.alpha_composite(canvas, layer)
    try:
        layer.close()
    except Exception:
        pass
    return out


def render_activity_rank_card_png(
    summary: Dict[str, Any],
    *,
    guild_name: str = "",
    avatar_bytes: Optional[bytes] = None,
) -> Optional[io.BytesIO]:
    """
    서버 활동 랭크 카드 1000×410 고화질 PNG 합성기:
    - 모든 반투명 글로우/글래스 패널/진행 바를 alpha_composite로 합성(Pillow 알파 덮어쓰기 결함 원천 차단)
    - 4x 슈퍼샘플링 원형 아바타 및 외곽 라운드 코너 마스크로 자연스럽고 선명한 마감
    - 텍스트 폭/폰트 자동 보정 및 top-bearing 정중앙 정렬로 수치 충돌·잘림 제로
    """
    if Image is None or ImageDraw is None:
        return None
    if not isinstance(summary, dict):
        return None

    canvas = None
    try:
        w, h = 1000, 410
        total_info = summary.get("total_info") or compute_level_info(int(summary.get("total_xp", 0) or 0))
        chat_info = summary.get("chat_info") or compute_level_info(int(summary.get("chat_xp", 0) or 0))
        voice_info = summary.get("voice_info") or compute_level_info(int(summary.get("voice_xp", 0) or 0))

        level = int(total_info.get("level", 1) or 1)
        tier_name = str(total_info.get("tier_name") or "새싹")
        accent = get_rank_tier_color(level)
        ar, ag, ab = accent
        accent_soft = _mix_rgb(accent, (255, 255, 255), 0.35)
        pill_fg = _card_contrast_fg(accent)

        # 1) 깊은 미드나잇 슬레이트 그라데이션 배경 (티어 톤 자연스럽게 스며듦)
        canvas = Image.new("RGBA", (w, h), (10, 15, 28, 255))
        bg_draw = ImageDraw.Draw(canvas)
        top_c = _mix_rgb((13, 19, 36), accent, 0.14)
        mid_c = _mix_rgb((15, 22, 40), (30, 41, 72), 0.25)
        bot_c = _mix_rgb((10, 14, 27), (56, 189, 248), 0.06)
        for y in range(h):
            t = y / float(max(1, h - 1))
            col = _mix_rgb(top_c, mid_c, t / 0.55) if t < 0.55 else _mix_rgb(mid_c, bot_c, (t - 0.55) / 0.45)
            bg_draw.line([(0, y), (w - 1, y)], fill=(*col, 255))

        # 2) 자연스러운 오로라 앰비언트 글로우 & 대각선 실크 광택 & 미세 별빛 보케
        atm = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        adraw = ImageDraw.Draw(atm)
        _draw_soft_orb(adraw, 115, 95, 230, accent, 72)
        _draw_soft_orb(adraw, 870, 340, 260, (56, 189, 248), 48)
        _draw_soft_orb(adraw, 540, -10, 210, _mix_rgb(accent, (168, 85, 247), 0.5), 44)

        # 부드러운 대각선 광택 리본
        adraw.polygon([(220, 0), (390, 0), (210, h), (40, h)], fill=(255, 255, 255, 8))
        adraw.polygon([(620, 0), (740, 0), (575, h), (455, h)], fill=(ar, ag, ab, 9))

        # 은은한 코너 별빛 보케 점 (과하지 않게 8개)
        for bx, by, br, ba in (
            (195, 26, 2, 75),
            (468, 22, 2, 55),
            (618, 52, 3, 48),
            (948, 28, 2, 80),
            (964, 192, 2, 50),
            (32, 244, 2, 45),
            (500, 392, 2, 42),
            (892, 388, 2, 60),
        ):
            adraw.ellipse([bx - br, by - br, bx + br, by + br], fill=(255, 255, 255, ba))

        if ImageFilter is not None and hasattr(ImageFilter, "GaussianBlur"):
            try:
                atm = atm.filter(ImageFilter.GaussianBlur(radius=14))
            except Exception:
                pass
        canvas = Image.alpha_composite(canvas, atm)
        try:
            atm.close()
        except Exception:
            pass

        # 3) 외곽 글래스 보더 (상단 은은한 라이트 림 + 티어 틴트 테두리)
        border_layer = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        bdraw = ImageDraw.Draw(border_layer)
        bdraw.rounded_rectangle([1, 1, w - 2, h - 2], radius=26, outline=(ar, ag, ab, 155), width=2)
        bdraw.rounded_rectangle([10, 10, w - 11, h - 11], radius=20, outline=(255, 255, 255, 24), width=1)
        bdraw.line([(46, 2), (w - 46, 2)], fill=(255, 255, 255, 62), width=1)
        canvas = Image.alpha_composite(canvas, border_layer)
        try:
            border_layer.close()
        except Exception:
            pass

        # 폰트 준비
        f_name = _card_font(33, bold=True)
        f_body = _card_font(15, bold=False)
        f_sm_b = _card_font(14, bold=True)
        f_sm = _card_font(13, bold=False)
        f_xs = _card_font(12, bold=True)

        # 4) 좌측 원형 아바타 (120 × 120, 4x 안티앨리어싱 + 투명 PNG 보호)
        av_x, av_y, av_size = 40, 38, 120
        ring_layer = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        rdraw = ImageDraw.Draw(ring_layer)
        rdraw.ellipse(
            [av_x - 10, av_y - 10, av_x + av_size + 10, av_y + av_size + 10],
            fill=(ar, ag, ab, 38),
        )
        rdraw.ellipse(
            [av_x - 5, av_y - 5, av_x + av_size + 5, av_y + av_size + 5],
            fill=(ar, ag, ab, 235),
        )
        rdraw.ellipse(
            [av_x - 2, av_y - 2, av_x + av_size + 2, av_y + av_size + 2],
            fill=(13, 19, 34, 255),
        )
        canvas = Image.alpha_composite(canvas, ring_layer)
        try:
            ring_layer.close()
        except Exception:
            pass

        # 아바타 내부 타일: 불투명 배경 위에 합성 후 원형 마스크 적용 (투명 아바타 구멍 원천 방지)
        av_tile = Image.new("RGBA", (av_size, av_size), (22, 31, 56, 255))
        av_loaded = False
        if avatar_bytes:
            try:
                with Image.open(io.BytesIO(avatar_bytes)) as raw_av:
                    av_rgba = raw_av.convert("RGBA")
                    aw, ah = av_rgba.size
                    side = max(1, min(aw, ah))
                    left = (aw - side) // 2
                    top = (ah - side) // 2
                    av_crop = av_rgba.crop((left, top, left + side, top + side))
                    resampler = getattr(getattr(Image, "Resampling", Image), "LANCZOS", 1)
                    av_resized = av_crop.resize((av_size, av_size), resampler)
                    av_tile = Image.alpha_composite(av_tile, av_resized)
                    for tmp in (av_resized, av_crop, av_rgba):
                        try:
                            tmp.close()
                        except Exception:
                            pass
                av_loaded = True
            except Exception:
                av_loaded = False

        if not av_loaded:
            av_draw = ImageDraw.Draw(av_tile)
            initial = _card_sanitize(summary.get("name") or "U")[:1].upper() or "U"
            f_init = _card_font(46, bold=True)
            iw, ih, ibx0, iby0 = _text_metrics(av_draw, initial, f_init)
            av_draw.text(
                ((av_size - iw) // 2 - ibx0, (av_size - ih) // 2 - iby0),
                initial,
                font=f_init,
                fill=(*accent_soft, 255),
            )

        av_mask = _make_supersampled_mask((av_size, av_size), circle=True)
        canvas.paste(av_tile, (av_x, av_y), av_mask)
        for tmp in (av_tile, av_mask):
            try:
                tmp.close()
            except Exception:
                pass

        # 실시간 음성 참여 중 표시 점
        live_voice_sec = int(summary.get("live_voice_seconds", 0) or 0)
        if live_voice_sec > 0:
            dot_layer = Image.new("RGBA", (w, h), (0, 0, 0, 0))
            ddraw = ImageDraw.Draw(dot_layer)
            dx = av_x + av_size - 24
            dy = av_y + av_size - 24
            ddraw.ellipse([dx - 5, dy - 5, dx + 25, dy + 25], fill=(52, 211, 153, 60))
            ddraw.ellipse([dx - 2, dy - 2, dx + 22, dy + 22], fill=(12, 18, 34, 255))
            ddraw.ellipse([dx + 1, dy + 1, dx + 19, dy + 19], fill=(52, 211, 153, 255))
            canvas = Image.alpha_composite(canvas, dot_layer)
            try:
                dot_layer.close()
            except Exception:
                pass

        # 5) 중앙 유저 아이덴티티 (x=184..648)
        cx = 184
        pill_x = cx
        pill_y = 40
        pill_h = 26
        canvas, tp_w = _draw_centered_pill(
            canvas,
            pill_x,
            pill_y,
            pill_h,
            f"★ {tier_name}",
            f_xs,
            fill_rgba=(ar, ag, ab, 240),
            text_rgba=pill_fg,
            pad_x=11,
        )
        pill_x += tp_w + 8

        if guild_name:
            tmp_d = ImageDraw.Draw(canvas)
            max_g_w = 185 if live_voice_sec > 0 else 280
            g_clean = _card_fit_text(tmp_d, guild_name, f_xs, max_g_w)
            canvas, gp_w = _draw_centered_pill(
                canvas,
                pill_x,
                pill_y,
                pill_h,
                g_clean,
                f_xs,
                fill_rgba=(22, 33, 58, 200),
                text_rgba=(214, 224, 240, 255),
                outline_rgba=(148, 163, 184, 88),
                pad_x=11,
            )
            pill_x += gp_w + 8

        if live_voice_sec > 0 and pill_x < 556:
            canvas, _ = _draw_centered_pill(
                canvas,
                pill_x,
                pill_y,
                pill_h,
                "통화 중",
                f_xs,
                fill_rgba=(16, 62, 48, 215),
                text_rgba=(167, 243, 208, 255),
                outline_rgba=(52, 211, 153, 175),
                pad_x=10,
                dot_rgba=(52, 211, 153, 255),
            )

        # 닉네임 + 은은한 텍스트 드롭 섀도우
        draw = ImageDraw.Draw(canvas)
        uname = _card_fit_text(draw, summary.get("name") or "멤버", f_name, 464)
        sh_layer = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        ImageDraw.Draw(sh_layer).text((cx, 78), uname, font=f_name, fill=(0, 0, 0, 90))
        canvas = Image.alpha_composite(canvas, sh_layer)
        try:
            sh_layer.close()
        except Exception:
            pass
        draw = ImageDraw.Draw(canvas)
        draw.text((cx, 76), uname, font=f_name, fill=(248, 250, 252, 255))

        total_xp = int(summary.get("total_xp", 0) or 0)
        total_users = int(summary.get("total_ranked_users", 0) or 0)
        sub_txt = (
            f"누적 경험치 {total_xp:,} XP  ·  서버 활동자 {total_users:,}명 집계"
            if total_users > 0
            else "채팅이나 음성 채널에 참여하면 랭크가 자동으로 기록돼요"
        )
        draw.text(
            (cx, 126),
            _card_fit_text(draw, sub_txt, f_body, 464),
            font=f_body,
            fill=(166, 182, 206, 255),
        )

        # 6) 우상단 히어로 종합 순위 & 레벨 글래스 카드 (x=666..960, y=36..160)
        rx, ry, rw, rh = 666, 36, 294, 124
        canvas = _draw_glass_box(
            canvas,
            (rx, ry, rx + rw, ry + rh),
            radius=18,
            fill_rgba=(16, 24, 44, 198),
            outline_rgba=(ar, ag, ab, 155),
            top_highlight_rgba=(255, 255, 255, 64),
            shadow_offset=4,
            shadow_alpha=68,
            width=1,
        )
        # 상단 슬림 티어 포인트 바 + 중앙 세로 구분선
        accent_bar = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        ab_draw = ImageDraw.Draw(accent_bar)
        ab_draw.rounded_rectangle([rx + 20, ry + 1, rx + rw - 20, ry + 4], radius=2, fill=(ar, ag, ab, 215))
        mid_x = rx + rw // 2
        ab_draw.line([(mid_x, ry + 22), (mid_x, ry + rh - 22)], fill=(255, 255, 255, 34), width=1)
        canvas = Image.alpha_composite(canvas, accent_bar)
        try:
            accent_bar.close()
        except Exception:
            pass

        draw = ImageDraw.Draw(canvas)
        col_w = (rw // 2) - 24

        # 좌측 칼럼: 종합 순위
        draw.text((rx + 18, ry + 18), "종합 순위", font=f_xs, fill=(148, 163, 184, 255))
        t_rank = summary.get("total_rank")
        rank_raw = f"#{int(t_rank):,}" if t_rank else "-"
        f_rank_fit, rank_val = _pick_fitted_font(draw, rank_raw, col_w, (34, 28, 24, 20), bold=True)
        _, rh_px, rbx0, rby0 = _text_metrics(draw, rank_val, f_rank_fit)
        draw.text((rx + 18 - rbx0, ry + 44 + (38 - rh_px) // 2 - rby0), rank_val, font=f_rank_fit, fill=(*accent_soft, 255))
        rank_sub = f"전체 {total_users:,}명 중" if (t_rank and total_users > 0) else "순위권 대기 중"
        draw.text((rx + 18, ry + 93), _card_fit_text(draw, rank_sub, f_xs, col_w), font=f_xs, fill=(148, 163, 184, 255))

        # 우측 칼럼: 현재 레벨
        draw.text((mid_x + 18, ry + 18), "현재 레벨", font=f_xs, fill=(148, 163, 184, 255))
        lv_raw = f"Lv.{level}"
        f_lv_fit, lv_val = _pick_fitted_font(draw, lv_raw, col_w, (34, 28, 24, 20), bold=True)
        _, lh_px, lbx0, lby0 = _text_metrics(draw, lv_val, f_lv_fit)
        draw.text((mid_x + 18 - lbx0, ry + 44 + (38 - lh_px) // 2 - lby0), lv_val, font=f_lv_fit, fill=(248, 250, 252, 255))
        draw.text((mid_x + 18, ry + 93), _card_fit_text(draw, f"{tier_name} 티어", f_xs, col_w), font=f_xs, fill=(ar, ag, ab, 255))

        # 7) 중단 풀폭 종합 XP 프로그레스 바 (x=40..960, y=182..230)
        cur_xp = int(total_info.get("cur_xp", 0) or 0)
        next_xp = max(1, int(total_info.get("next_xp", 100) or 100))
        pct = float(total_info.get("pct", 0.0) or 0.0)
        rem_xp = max(0, next_xp - cur_xp)

        xp_right = _card_sanitize(f"{cur_xp:,} / {next_xp:,} XP  ({pct:.1f}%)")
        xrw, _, _, _ = _text_metrics(draw, xp_right, f_sm_b)
        max_left_w = max(240, (w - 84) - xrw - 24)
        if level >= 999:
            xp_left = _card_fit_text(draw, "MAX Lv.999  ·  최고 레벨 달성", f_sm_b, max_left_w)
        else:
            xp_left = _card_fit_text(draw, f"Lv.{level} → Lv.{level + 1}  ·  다음 레벨까지 {rem_xp:,} XP", f_sm_b, max_left_w)
        draw.text((42, 182), xp_left, font=f_sm_b, fill=(214, 224, 240, 255))
        draw.text((w - 42 - xrw, 182), xp_right, font=f_sm_b, fill=(*accent_soft, 255))

        canvas = _draw_gradient_progress_bar(canvas, 40, 208, w - 80, 20, cur_xp / float(next_xp), accent)

        # 8) 하단 2열 글래스 스탯 카드 (채팅 활동 & 음성 활동, y=246..368)
        panel_y, panel_h = 246, 122
        panel_w = 448
        chat_rgb = (56, 189, 248)
        voice_rgb = (52, 211, 153)

        # --- 좌측: 채팅 활동 카드 ---
        lx = 40
        canvas = _draw_glass_box(
            canvas,
            (lx, panel_y, lx + panel_w, panel_y + panel_h),
            radius=18,
            fill_rgba=(16, 24, 44, 194),
            outline_rgba=(chat_rgb[0], chat_rgb[1], chat_rgb[2], 120),
            top_highlight_rgba=(186, 230, 253, 56),
            shadow_offset=4,
            shadow_alpha=64,
            width=1,
        )
        icon_layer = Image.new("RGBA", (w, h), (0, 0, 0, 0))
        idraw = ImageDraw.Draw(icon_layer)
        # 좌측 슬림 컬러 포인트 + 벡터 채팅 말풍선 아이콘
        idraw.rounded_rectangle([lx + 12, panel_y + 18, lx + 17, panel_y + panel_h - 18], radius=3, fill=(*chat_rgb, 240))
        ix, iy = lx + 30, panel_y + 20
        idraw.rounded_rectangle([ix, iy, ix + 21, iy + 14], radius=4, fill=(*chat_rgb, 235))
        idraw.polygon([(ix + 4, iy + 14), (ix + 11, iy + 14), (ix + 4, iy + 19)], fill=(*chat_rgb, 235))

        # --- 우측: 음성 활동 카드 ---
        vx = lx + panel_w + 24
        canvas = _draw_glass_box(
            canvas,
            (vx, panel_y, vx + panel_w, panel_y + panel_h),
            radius=18,
            fill_rgba=(16, 24, 44, 194),
            outline_rgba=(voice_rgb[0], voice_rgb[1], voice_rgb[2], 120),
            top_highlight_rgba=(167, 243, 208, 56),
            shadow_offset=4,
            shadow_alpha=64,
            width=1,
        )
        idraw.rounded_rectangle([vx + 12, panel_y + 18, vx + 17, panel_y + panel_h - 18], radius=3, fill=(*voice_rgb, 240))
        wx, wy = vx + 30, panel_y + 19
        for bar_i, bar_h in enumerate((8, 16, 12, 18, 9)):
            bx = wx + bar_i * 5
            by = wy + (18 - bar_h) // 2
            idraw.rounded_rectangle([bx, by, bx + 3, by + bar_h], radius=1, fill=(*voice_rgb, 240))

        canvas = Image.alpha_composite(canvas, icon_layer)
        try:
            icon_layer.close()
        except Exception:
            pass

        # 채팅 카드 배지 & 텍스트
        c_rank = summary.get("chat_rank")
        c_users = int(summary.get("chat_ranked_users", 0) or 0)
        c_lv = int(chat_info.get("level", 1) or 1)
        c_pct = float(chat_info.get("pct", 0.0) or 0.0)
        c_badge = f"#{int(c_rank):,}위 · Lv.{c_lv}" if c_rank else f"미집계 · Lv.{c_lv}"

        tmp_d = ImageDraw.Draw(canvas)
        cbw, _, _, _ = _text_metrics(tmp_d, c_badge, f_xs)
        c_pill_w = max(24, cbw + 20)
        canvas, _ = _draw_centered_pill(
            canvas,
            lx + panel_w - c_pill_w - 16,
            panel_y + 16,
            24,
            c_badge,
            f_xs,
            fill_rgba=(17, 45, 72, 220),
            text_rgba=(125, 211, 252, 255),
            outline_rgba=(*chat_rgb, 145),
            pad_x=10,
        )

        # 음성 카드 배지
        v_rank = summary.get("voice_rank")
        v_users = int(summary.get("voice_ranked_users", 0) or 0)
        v_lv = int(voice_info.get("level", 1) or 1)
        v_pct = float(voice_info.get("pct", 0.0) or 0.0)
        v_badge = f"#{int(v_rank):,}위 · Lv.{v_lv}" if v_rank else f"미집계 · Lv.{v_lv}"

        tmp_d = ImageDraw.Draw(canvas)
        vbw, _, _, _ = _text_metrics(tmp_d, v_badge, f_xs)
        v_pill_w = max(24, vbw + 20)
        canvas, _ = _draw_centered_pill(
            canvas,
            vx + panel_w - v_pill_w - 16,
            panel_y + 16,
            24,
            v_badge,
            f_xs,
            fill_rgba=(15, 56, 48, 220),
            text_rgba=(110, 231, 183, 255),
            outline_rgba=(*voice_rgb, 145),
            pad_x=10,
        )

        draw = ImageDraw.Draw(canvas)
        # 채팅 텍스트 (제목 / 메인 수치 + 우측 XP / 보조 캡션) — 겹침 원천 방지 폭 분리
        draw.text((lx + 60, panel_y + 19), "채팅 활동", font=f_sm_b, fill=(186, 230, 253, 255))
        chat_cnt = int(summary.get("chat_count", 0) or 0)
        chat_xp = int(summary.get("chat_xp", 0) or 0)
        c_xp_txt = _card_fit_text(draw, f"{chat_xp:,} XP", f_sm_b, 140)
        cxw, _, _, _ = _text_metrics(draw, c_xp_txt, f_sm_b)
        c_main_max = max(140, (panel_w - 48) - cxw - 18)
        f_c_stat, c_main_txt = _pick_fitted_font(draw, f"{chat_cnt:,}회", c_main_max, (26, 22, 19), bold=True)
        draw.text((lx + 30, panel_y + 49), c_main_txt, font=f_c_stat, fill=(248, 250, 252, 255))
        draw.text((lx + panel_w - 18 - cxw, panel_y + 58), c_xp_txt, font=f_sm_b, fill=(125, 211, 252, 255))

        c_cap = (
            f"채팅 참여 {c_users:,}명 중  ·  다음 레벨 {c_pct:.0f}%"
            if c_rank and c_users > 0
            else "도배 방지 통과 유효 채팅 자동 집계"
        )
        draw.text((lx + 30, panel_y + 83), _card_fit_text(draw, c_cap, f_sm, panel_w - 48), font=f_sm, fill=(148, 163, 184, 255))

        # 음성 텍스트 (제목 / 메인 시간 + 우측 XP / 보조 캡션) — 겹침 원천 방지 폭 분리
        draw.text((vx + 62, panel_y + 19), "음성 활동", font=f_sm_b, fill=(167, 243, 208, 255))
        v_dur = format_voice_duration(int(summary.get("voice_seconds", 0) or 0))
        v_xp = int(summary.get("voice_xp", 0) or 0)
        v_xp_txt = _card_fit_text(draw, f"{v_xp:,} XP", f_sm_b, 140)
        vxw, _, _, _ = _text_metrics(draw, v_xp_txt, f_sm_b)
        v_main_max = max(140, (panel_w - 48) - vxw - 18)
        f_v_stat, v_main_txt = _pick_fitted_font(draw, v_dur, v_main_max, (26, 22, 19), bold=True)
        draw.text((vx + 30, panel_y + 49), v_main_txt, font=f_v_stat, fill=(248, 250, 252, 255))
        draw.text((vx + panel_w - 18 - vxw, panel_y + 58), v_xp_txt, font=f_sm_b, fill=(110, 231, 183, 255))

        if live_voice_sec > 0:
            v_cap = f"현재 통화 진행 중 (+{format_voice_duration(live_voice_sec)})  ·  {v_pct:.0f}%"
        elif v_rank and v_users > 0:
            v_cap = f"음성 참여 {v_users:,}명 중  ·  다음 레벨 {v_pct:.0f}%"
        else:
            v_cap = f"음성·스테이지 참여 시 분당 {VOICE_XP_PER_MINUTE} XP 적립"
        draw.text((vx + 30, panel_y + 83), _card_fit_text(draw, v_cap, f_sm, panel_w - 48), font=f_sm, fill=(148, 163, 184, 255))

        # 채팅 / 음성 하단 미니 그라데이션 바
        c_cur = int(chat_info.get("cur_xp", 0) or 0)
        c_nxt = max(1, int(chat_info.get("next_xp", 100) or 100))
        canvas = _draw_gradient_progress_bar(canvas, lx + 30, panel_y + 104, panel_w - 48, 8, c_cur / float(c_nxt), chat_rgb)

        v_cur = int(voice_info.get("cur_xp", 0) or 0)
        v_nxt = max(1, int(voice_info.get("next_xp", 100) or 100))
        canvas = _draw_gradient_progress_bar(canvas, vx + 30, panel_y + 104, panel_w - 48, 8, v_cur / float(v_nxt), voice_rgb)

        # 9) 하단 미니 푸터 스트립 (y=381)
        draw = ImageDraw.Draw(canvas)
        now_str = datetime.datetime.now(_KST_TZ).strftime("%Y.%m.%d %H:%M KST")
        footer_left = _card_sanitize("norosi 활동 랭크 카드  ·  도배 방지 자동 적용")
        draw.text((42, 380), footer_left, font=f_xs, fill=(134, 150, 174, 255))
        frw, _, _, _ = _text_metrics(draw, now_str, f_xs)
        draw.text((w - 42 - frw, 380), now_str, font=f_xs, fill=(134, 150, 174, 255))

        # 10) 외곽 4x 슈퍼샘플링 둥근 모서리 마스크 적용 (디스코드 임베드에 자연스럽게 녹아듦)
        card_mask = _make_supersampled_mask((w, h), radius=26)
        canvas.putalpha(card_mask)
        try:
            card_mask.close()
        except Exception:
            pass

        buf = io.BytesIO()
        canvas.save(buf, format="PNG", compress_level=1)
        buf.seek(0)
        return buf
    except Exception as e:
        print(f"⚠️ [rank_core] 랭크 카드 PNG 생성 예외: {e}", flush=True)
        return None
    finally:
        if canvas is not None:
            try:
                canvas.close()
            except Exception:
                pass


async def _fetch_avatar_png_bytes(target: Any) -> Optional[bytes]:
    """디스코드 유저 아바타를 가벼운 256px PNG로 안전하게 불러옵니다 (WebP/GIF 디코딩 실패 방지)."""
    if target is None:
        return None
    disp_av = getattr(target, "display_avatar", None)
    if disp_av is None:
        return None

    asset = disp_av
    replace_fn = getattr(disp_av, "replace", None)
    if callable(replace_fn):
        try:
            asset = replace_fn(format="png", size=256)
        except Exception:
            try:
                asset = replace_fn(static_format="png", size=256)
            except Exception:
                asset = disp_av

    max_avatar_bytes = 5 * 1024 * 1024
    for cand in (asset, disp_av):
        if cand is None or not hasattr(cand, "read"):
            continue
        try:
            raw = await asyncio.wait_for(cand.read(), timeout=2.5)
            if raw and len(raw) <= max_avatar_bytes:
                return raw
        except Exception:
            continue

    av_url = str(getattr(asset, "url", None) or getattr(disp_av, "url", "") or "")
    if aiohttp is not None and av_url.startswith(("http://", "https://")) and "example.com" not in av_url:
        try:
            import core

            if await asyncio.to_thread(core.is_safe_external_url, av_url):
                timeout = aiohttp.ClientTimeout(total=2.5)
                async with aiohttp.ClientSession(timeout=timeout) as session:
                    async with session.get(av_url, allow_redirects=False) as resp:
                        if resp.status == 200:
                            cl = resp.content_length
                            if not cl or cl <= max_avatar_bytes:
                                raw_av = await resp.content.read(max_avatar_bytes + 1)
                                if raw_av and len(raw_av) <= max_avatar_bytes:
                                    return raw_av
        except Exception:
            return None
    return None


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
        avatar_bytes = await _fetch_avatar_png_bytes(target)

    png_buf = await asyncio.to_thread(
        render_activity_rank_card_png,
        summary,
        guild_name=guild_name,
        avatar_bytes=avatar_bytes,
    )
    return summary, png_buf

