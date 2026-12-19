"""
rank_core.py - norosi 채팅·음성 랭크 핵심 계산, 도배 방지, 음성 세션 추적, 제외 채널/카테고리 판별 순수 로직
"""

from __future__ import annotations

import re
import time
from typing import Any, Dict, Iterable, List, Optional, Sequence, Set, Tuple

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
