"""
forum_core.py - 스레드 기반 포럼 게시판 백엔드 엔진
Discord 기본 포럼 채널의 버그(모바일 작성 먹통·태그 동기화 오류·검색 누락 등) 없이
일반 텍스트 채널 + 공개 스레드(Public Thread)로 완전한 포럼 게시판을 구현합니다.

주요 기능:
- 서버당 최대 20개 스레드 포럼 게시판 생성·수정·삭제
- 게시판별 최대 12개 커스텀 태그(이모지·관리자 전용 태그·프리셋 지원)
- 게시글 순차 번호 발급/롤백, 제목·본문·태그·상태(진행중/해결됨/삭제)·상단고정·잠금·보관 관리
- 중복 없는 추천(Upvote) 토글, 댓글 수·최근 활동 시각 추적, 키워드/태그/상태 필터 및 정렬
"""

from __future__ import annotations

import copy
import datetime
import re
import time
import uuid
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple

import core


DEFAULT_BOARD_ID = "default"
DEFAULT_BOARD_NAME = "자유 포럼"
DEFAULT_BUTTON_LABEL = "📝 새 게시글 작성"
MAX_BOARDS_PER_GUILD = 20
MAX_TAGS_PER_BOARD = 12
MAX_TAGS_PER_POST = 3
MAX_PINNED_POSTS_PER_BOARD = 5
MAX_POSTS_PER_GUILD = 2000
VALID_ARCHIVE_MINUTES = (60, 1440, 4320, 10080)

_ID_CLEAN_RE = re.compile(r"[^a-zA-Z0-9_-]+")
_CTRL_CHARS_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")

# 글쓰기 쿨다운 추적: {(guild_id, board_id, user_id): last_post_monotonic}
_POST_COOLDOWNS: Dict[Tuple[int, str, int], float] = {}


TAG_PRESETS: Dict[str, Tuple[str, List[Dict[str, Any]]]] = {
    "general": (
        "💬 기본 커뮤니티 (자유·질문·건의·버그·공지)",
        [
            {"id": "free", "name": "자유", "emoji": "💬", "mod_only": False},
            {"id": "qna", "name": "질문", "emoji": "❓", "mod_only": False},
            {"id": "idea", "name": "건의", "emoji": "💡", "mod_only": False},
            {"id": "bug", "name": "버그", "emoji": "🐛", "mod_only": False},
            {"id": "notice", "name": "공지", "emoji": "📌", "mod_only": True},
        ],
    ),
    "game": (
        "🎮 게임 길드·공략 (공략·파티·질문·자랑·공지)",
        [
            {"id": "guide", "name": "공략", "emoji": "📖", "mod_only": False},
            {"id": "party", "name": "파티모집", "emoji": "🤝", "mod_only": False},
            {"id": "qna", "name": "질문", "emoji": "❓", "mod_only": False},
            {"id": "brag", "name": "자랑", "emoji": "🎉", "mod_only": False},
            {"id": "notice", "name": "공지", "emoji": "📌", "mod_only": True},
        ],
    ),
    "creative": (
        "🎨 창작·작품 공유 (그림·글·음악·피드백·공지)",
        [
            {"id": "art", "name": "그림", "emoji": "🎨", "mod_only": False},
            {"id": "writing", "name": "글·소설", "emoji": "✍️", "mod_only": False},
            {"id": "music", "name": "음악", "emoji": "🎵", "mod_only": False},
            {"id": "feedback", "name": "피드백", "emoji": "💬", "mod_only": False},
            {"id": "notice", "name": "공지", "emoji": "📌", "mod_only": True},
        ],
    ),
}


def _now_kst_str() -> str:
    return datetime.datetime.now(core.KST).strftime("%Y-%m-%d %H:%M:%S")


def _safe_optional_id(val: Any) -> Optional[int]:
    if val is None or isinstance(val, bool):
        return None
    if isinstance(val, int):
        return val if val > 0 else None
    s = str(val).strip()
    if s.isdigit():
        iv = int(s)
        return iv if iv > 0 else None
    return None


def normalize_board_id(board_id: Optional[str]) -> str:
    if board_id is None:
        return DEFAULT_BOARD_ID
    raw = str(board_id).strip()
    if not raw or raw == DEFAULT_BOARD_ID:
        return DEFAULT_BOARD_ID
    cleaned = _ID_CLEAN_RE.sub("", raw)[:28]
    return cleaned or DEFAULT_BOARD_ID


def normalize_tag_id(tag_id: Optional[str], fallback_name: str = "") -> str:
    raw = str(tag_id or "").strip().lower()
    cleaned = _ID_CLEAN_RE.sub("", raw)[:24]
    if cleaned:
        return cleaned
    # 한글 등 비ASCII 이름이면 결정론적 짧은 해시 ID 생성
    if fallback_name:
        h = uuid.uuid5(uuid.NAMESPACE_DNS, f"norosi-forum-tag:{fallback_name.strip().lower()}").hex[:8]
        return f"t_{h}"
    return f"t_{uuid.uuid4().hex[:8]}"


def sanitize_board_name(raw: Any, fallback: str = DEFAULT_BOARD_NAME) -> str:
    s = _CTRL_CHARS_RE.sub("", str(raw or "")).strip()
    s = " ".join(s.split())
    return s[:40] if s else fallback


def sanitize_board_title(raw: Any, fallback: str = "💬 스레드 포럼 게시판") -> str:
    s = _CTRL_CHARS_RE.sub("", str(raw or "")).strip()
    s = " ".join(s.split())
    return s[:120] if s else fallback


def sanitize_board_desc(raw: Any) -> str:
    s = _CTRL_CHARS_RE.sub("", str(raw or "")).strip()
    if not s:
        return (
            "아래 **새 게시글 작성** 버튼을 눌러 깔끔한 스레드 게시글을 올려 보세요.\n"
            "태그 분류 · 추천(👍) · 해결됨 표시 · 실시간 검색을 모두 지원합니다."
        )
    return s[:1500]


def sanitize_board_guidelines(raw: Any) -> str:
    s = _CTRL_CHARS_RE.sub("", str(raw or "")).strip()
    return s[:1000]


def sanitize_button_label(raw: Any) -> str:
    s = _CTRL_CHARS_RE.sub("", str(raw or "")).strip()
    s = " ".join(s.split())
    return s[:80] if s else DEFAULT_BUTTON_LABEL


def sanitize_tag_name(raw: Any) -> str:
    s = _CTRL_CHARS_RE.sub("", str(raw or "")).strip()
    s = " ".join(s.split())
    return s[:20]


def sanitize_tag_emoji(raw: Any) -> str:
    s = _CTRL_CHARS_RE.sub("", str(raw or "")).strip()
    if not s:
        return "🏷️"
    # 공백 포함 시 첫 토큰만 사용 (커스텀 <:name:id> 또는 유니코드 이모지)
    tok = s.split()[0]
    return tok[:64]


def sanitize_post_title(raw: Any) -> str:
    s = _CTRL_CHARS_RE.sub("", str(raw or "")).replace("\n", " ").replace("\r", " ")
    s = " ".join(s.split()).strip()
    return s[:80]


def sanitize_post_body(raw: Any) -> str:
    s = _CTRL_CHARS_RE.sub("", str(raw or "")).strip()
    return s[:3500]


def normalize_archive_minutes(val: Any) -> int:
    try:
        iv = int(val) if not isinstance(val, bool) else 1440
    except (TypeError, ValueError):
        return 1440
    if iv in VALID_ARCHIVE_MINUTES:
        return iv
    return min(VALID_ARCHIVE_MINUTES, key=lambda x: abs(x - iv))


def archive_duration_fallback_chain(preferred_minutes: int) -> Tuple[int, ...]:
    """서버 부스트 레벨 제한으로 7일/3일 보관이 거부될 때 자동으로 안전한 기간으로 폴백하는 순서를 반환합니다."""
    pref = normalize_archive_minutes(preferred_minutes)
    chain = [pref]
    for fallback in (4320, 1440, 60):
        if fallback not in chain and fallback < pref:
            chain.append(fallback)
    for fallback in (1440, 60):
        if fallback not in chain:
            chain.append(fallback)
    return tuple(chain)


def format_archive_minutes_kr(minutes: int) -> str:
    m = normalize_archive_minutes(minutes)
    return {60: "1시간", 1440: "1일", 4320: "3일", 10080: "7일"}.get(m, f"{m}분")


def _normalize_tag_dict(raw: Any) -> Optional[Dict[str, Any]]:
    if not isinstance(raw, dict):
        return None
    name = sanitize_tag_name(raw.get("name"))
    if not name:
        return None
    return {
        "id": normalize_tag_id(raw.get("id"), fallback_name=name),
        "name": name,
        "emoji": sanitize_tag_emoji(raw.get("emoji")),
        "mod_only": bool(raw.get("mod_only", False)),
    }


def _normalize_tags_list(raw_tags: Any, *, default_if_none: bool = False) -> List[Dict[str, Any]]:
    if raw_tags is None:
        if default_if_none:
            return copy.deepcopy(TAG_PRESETS["general"][1])
        return []
    if not isinstance(raw_tags, list):
        return []
    seen_ids: set[str] = set()
    seen_names: set[str] = set()
    out: List[Dict[str, Any]] = []
    for item in raw_tags:
        if len(out) >= MAX_TAGS_PER_BOARD:
            break
        t = _normalize_tag_dict(item)
        if not t:
            continue
        nl = t["name"].lower()
        if nl in seen_names:
            continue
        tid = t["id"]
        while tid in seen_ids:
            tid = f"{t['id'][:18]}_{len(seen_ids)}"
        t["id"] = tid
        seen_ids.add(tid)
        seen_names.add(nl)
        out.append(t)
    return out


def _normalize_board_dict(bid: str, raw: Optional[dict]) -> Dict[str, Any]:
    norm_id = normalize_board_id(bid)
    src = raw if isinstance(raw, dict) else {}
    fallback_name = DEFAULT_BOARD_NAME if norm_id == DEFAULT_BOARD_ID else f"포럼 {norm_id}"
    name = sanitize_board_name(src.get("name"), fallback=fallback_name)
    raw_title = src.get("title")
    title = sanitize_board_title(raw_title, fallback=f"💬 {name}")
    try:
        slowmode = max(0, min(21600, int(src.get("slowmode_seconds", 0) or 0)))
    except (TypeError, ValueError):
        slowmode = 0
    try:
        cooldown = max(0, min(3600, int(src.get("cooldown_seconds", 30) if src.get("cooldown_seconds") is not None else 30)))
    except (TypeError, ValueError):
        cooldown = 30
    try:
        counter = max(0, int(src.get("counter", 0) or 0))
    except (TypeError, ValueError):
        counter = 0
    has_explicit_tags = "tags" in src and src.get("tags") is not None
    tags = _normalize_tags_list(src.get("tags"), default_if_none=not has_explicit_tags)
    return {
        "id": norm_id,
        "name": name,
        "channel_id": _safe_optional_id(src.get("channel_id")),
        "panel_message_id": _safe_optional_id(src.get("panel_message_id")),
        "title": title,
        "description": sanitize_board_desc(src.get("description")),
        "guidelines": sanitize_board_guidelines(src.get("guidelines")),
        "button_label": sanitize_button_label(src.get("button_label")),
        "tags": tags,
        "require_tag": bool(src.get("require_tag", False)),
        "auto_archive_minutes": normalize_archive_minutes(src.get("auto_archive_minutes", 1440)),
        "slowmode_seconds": slowmode,
        "cooldown_seconds": cooldown,
        "keep_panel_at_bottom": bool(src.get("keep_panel_at_bottom", True)),
        "forum_only_mode": bool(src.get("forum_only_mode", False)),
        "mod_role_id": _safe_optional_id(src.get("mod_role_id")),
        "post_role_id": _safe_optional_id(src.get("post_role_id")),
        "counter": counter,
        "created_at": str(src.get("created_at") or ""),
        "updated_at": str(src.get("updated_at") or ""),
    }


def _normalize_post_dict(tid_key: str, raw: Optional[dict]) -> Optional[Dict[str, Any]]:
    if not isinstance(raw, dict):
        return None
    tid = _safe_optional_id(raw.get("thread_id") or tid_key)
    if not tid:
        return None
    status = str(raw.get("status") or "open").strip().lower()
    if status not in ("open", "solved", "deleted"):
        status = "open"
    raw_upvoters = raw.get("upvoters")
    upvoters: List[int] = []
    if isinstance(raw_upvoters, list):
        seen_u: set[int] = set()
        for u in raw_upvoters:
            uid = _safe_optional_id(u)
            if uid and uid not in seen_u:
                seen_u.add(uid)
                upvoters.append(uid)
    raw_tids = raw.get("tag_ids")
    tag_ids: List[str] = []
    if isinstance(raw_tids, list):
        seen_t: set[str] = set()
        for t in raw_tids:
            ts = str(t or "").strip()
            if ts and ts not in seen_t and len(tag_ids) < MAX_TAGS_PER_POST:
                seen_t.add(ts)
                tag_ids.append(ts)
    raw_atts = raw.get("attachment_urls")
    att_urls = [str(u).strip() for u in (raw_atts if isinstance(raw_atts, list) else []) if str(u or "").strip()][:10]
    try:
        post_no = max(1, int(raw.get("post_no", 1) or 1))
    except (TypeError, ValueError):
        post_no = 1
    try:
        reply_cnt = max(0, int(raw.get("reply_count", 0) or 0))
    except (TypeError, ValueError):
        reply_cnt = 0
    created_at = str(raw.get("created_at") or "")
    updated_at = str(raw.get("updated_at") or created_at)
    last_act = str(raw.get("last_activity_at") or updated_at or created_at)
    return {
        "thread_id": tid,
        "board_id": normalize_board_id(raw.get("board_id")),
        "channel_id": _safe_optional_id(raw.get("channel_id")) or 0,
        "starter_message_id": _safe_optional_id(raw.get("starter_message_id")),
        "header_message_id": _safe_optional_id(raw.get("header_message_id")),
        "post_no": post_no,
        "author_id": _safe_optional_id(raw.get("author_id")) or 0,
        "author_name": str(raw.get("author_name") or "알 수 없음")[:64],
        "title": sanitize_post_title(raw.get("title")) or f"게시글 #{post_no}",
        "body": sanitize_post_body(raw.get("body")),
        "tag_ids": tag_ids,
        "status": status,
        "pinned": bool(raw.get("pinned", False)),
        "locked": bool(raw.get("locked", False)),
        "archived": bool(raw.get("archived", False)),
        "upvoters": upvoters,
        "reply_count": reply_cnt,
        "attachment_urls": att_urls,
        "created_at": created_at,
        "updated_at": updated_at,
        "last_activity_at": last_act,
    }


def _load_guild_boards_map(guild_id: int | str, data: Optional[dict] = None) -> Dict[str, Dict[str, Any]]:
    if data is None:
        data = core.get_cached_data_ro()
    g_key = str(guild_id or 0)
    raw_root = core.safe_get_dict(data, "forum_boards", g_key)
    raw_boards = core.coerce_dict_like(raw_root.get("boards") if isinstance(raw_root, dict) else None)
    boards: Dict[str, Dict[str, Any]] = {}
    for raw_bid, b_val in raw_boards.items():
        if len(boards) >= MAX_BOARDS_PER_GUILD:
            break
        if not isinstance(b_val, dict):
            continue
        nbid = normalize_board_id(raw_bid)
        boards[nbid] = _normalize_board_dict(nbid, b_val)
    return boards


def _save_guild_boards_map(f_boards: dict, g_key: str, boards: Dict[str, Dict[str, Any]], now_s: str) -> None:
    stored: Dict[str, Dict[str, Any]] = {}
    for bid, cfg in boards.items():
        nbid = normalize_board_id(bid)
        clean = copy.deepcopy(cfg)
        clean["id"] = nbid
        stored[nbid] = clean
    f_boards[g_key] = {
        "boards": stored,
        "updated_at": now_s,
    }


def list_boards(guild_id: int | str, data: Optional[dict] = None) -> List[Dict[str, Any]]:
    boards = _load_guild_boards_map(guild_id, data=data)
    items = [copy.deepcopy(b) for b in boards.values()]
    items.sort(key=lambda b: (str(b.get("created_at") or ""), str(b.get("id") or "")))
    return items


def get_board(
    guild_id: int | str,
    board_id: Optional[str],
    data: Optional[dict] = None,
) -> Optional[Dict[str, Any]]:
    if not board_id:
        return None
    boards = _load_guild_boards_map(guild_id, data=data)
    nbid = normalize_board_id(board_id)
    found = boards.get(nbid)
    return copy.deepcopy(found) if found else None


def get_board_by_channel(
    guild_id: int | str,
    channel_id: int | str,
    data: Optional[dict] = None,
) -> Optional[Dict[str, Any]]:
    cid = _safe_optional_id(channel_id)
    if not cid:
        return None
    boards = _load_guild_boards_map(guild_id, data=data)
    for b in boards.values():
        if b.get("channel_id") == cid:
            return copy.deepcopy(b)
    return None


def create_board(
    guild_id: int | str,
    *,
    name: str,
    channel_id: Any,
    title: Optional[str] = None,
    description: Optional[str] = None,
    guidelines: Optional[str] = None,
    button_label: Optional[str] = None,
    tag_preset: str = "general",
    require_tag: bool = False,
    auto_archive_minutes: int = 1440,
    slowmode_seconds: int = 0,
    cooldown_seconds: int = 30,
    keep_panel_at_bottom: bool = True,
    forum_only_mode: bool = False,
    mod_role_id: Any = None,
    post_role_id: Any = None,
) -> Tuple[bool, str, Optional[Dict[str, Any]]]:
    g_key = str(guild_id or 0)
    cid = _safe_optional_id(channel_id)
    if not cid:
        return False, "❌ 포럼을 설치할 텍스트 채널을 지정해 주세요.", None
    with core._DATA_LOCK:
        data = core.load_data()
        f_boards = core.ensure_dict_path(data, "forum_boards")
        boards = _load_guild_boards_map(g_key, data=data)
        if len(boards) >= MAX_BOARDS_PER_GUILD:
            return (
                False,
                f"⚠️ 한 서버에는 최대 `{MAX_BOARDS_PER_GUILD}개`의 스레드 포럼 게시판만 만들 수 있습니다.",
                None,
            )
        for existing in boards.values():
            if existing.get("channel_id") == cid:
                return (
                    False,
                    f"⚠️ 해당 채널(<#{cid}>)에는 이미 **`{existing['name']}`** 스레드 포럼이 연결되어 있습니다.",
                    None,
                )
        bid = f"fb_{uuid.uuid4().hex[:8]}"
        while bid in boards:
            bid = f"fb_{uuid.uuid4().hex[:8]}"
        now_s = _now_kst_str()
        clean_name = sanitize_board_name(name, fallback=f"포럼 {len(boards) + 1}")
        if str(tag_preset or "").strip().lower() == "none":
            preset_tags = []
        else:
            preset_tags = copy.deepcopy(TAG_PRESETS.get(tag_preset, TAG_PRESETS["general"])[1])
        raw_new = {
            "id": bid,
            "name": clean_name,
            "channel_id": cid,
            "panel_message_id": None,
            "title": sanitize_board_title(title if title is not None else f"💬 {clean_name}"),
            "description": sanitize_board_desc(description),
            "guidelines": sanitize_board_guidelines(guidelines),
            "button_label": sanitize_button_label(button_label),
            "tags": preset_tags,
            "require_tag": bool(require_tag),
            "auto_archive_minutes": normalize_archive_minutes(auto_archive_minutes),
            "slowmode_seconds": slowmode_seconds,
            "cooldown_seconds": cooldown_seconds,
            "keep_panel_at_bottom": bool(keep_panel_at_bottom),
            "forum_only_mode": bool(forum_only_mode),
            "mod_role_id": _safe_optional_id(mod_role_id),
            "post_role_id": _safe_optional_id(post_role_id),
            "counter": 0,
            "created_at": now_s,
            "updated_at": now_s,
        }
        cfg = _normalize_board_dict(bid, raw_new)
        boards[bid] = cfg
        _save_guild_boards_map(f_boards, g_key, boards, now_s)
        core.save_data(data)
        return True, f"✅ **`{cfg['name']}`** 스레드 포럼 게시판을 생성했습니다.", copy.deepcopy(cfg)


def update_board(
    guild_id: int | str,
    board_id: str,
    **updates,
) -> Optional[Dict[str, Any]]:
    g_key = str(guild_id or 0)
    nbid = normalize_board_id(board_id)
    with core._DATA_LOCK:
        data = core.load_data()
        f_boards = core.ensure_dict_path(data, "forum_boards")
        boards = _load_guild_boards_map(g_key, data=data)
        if nbid not in boards:
            return None
        cur = copy.deepcopy(boards[nbid])
        # 채널 변경 시 다른 게시판과 중복 충돌 방지
        if "channel_id" in updates:
            new_cid = _safe_optional_id(updates["channel_id"])
            if new_cid:
                for obid, ocfg in boards.items():
                    if obid != nbid and ocfg.get("channel_id") == new_cid:
                        return None
                cur["channel_id"] = new_cid
        for k, v in updates.items():
            if k in ("id", "created_at", "updated_at", "channel_id"):
                continue
            cur[k] = v
        now_s = _now_kst_str()
        cur["updated_at"] = now_s
        norm_cur = _normalize_board_dict(nbid, cur)
        boards[nbid] = norm_cur
        _save_guild_boards_map(f_boards, g_key, boards, now_s)
        core.save_data(data)
        return copy.deepcopy(norm_cur)


def delete_board(
    guild_id: int | str,
    board_id: str,
) -> Tuple[bool, str, Optional[Dict[str, Any]]]:
    g_key = str(guild_id or 0)
    nbid = normalize_board_id(board_id)
    with core._DATA_LOCK:
        data = core.load_data()
        f_boards = core.ensure_dict_path(data, "forum_boards")
        boards = _load_guild_boards_map(g_key, data=data)
        removed = boards.pop(nbid, None)
        if not removed:
            return False, "❌ 삭제할 스레드 포럼 게시판을 찾을 수 없습니다.", None
        now_s = _now_kst_str()
        _save_guild_boards_map(f_boards, g_key, boards, now_s)
        core.save_data(data)
        return True, f"🗑️ **`{removed['name']}`** 게시판 설정을 삭제했습니다. (기존 스레드는 채널에 그대로 보존됩니다.)", copy.deepcopy(removed)


def add_board_tag(
    guild_id: int | str,
    board_id: str,
    *,
    name: str,
    emoji: str = "🏷️",
    mod_only: bool = False,
) -> Tuple[bool, str, Optional[Dict[str, Any]]]:
    clean_name = sanitize_tag_name(name)
    if not clean_name:
        return False, "❌ 태그 이름을 입력해 주세요. (최대 20자)", None
    g_key = str(guild_id or 0)
    nbid = normalize_board_id(board_id)
    with core._DATA_LOCK:
        data = core.load_data()
        f_boards = core.ensure_dict_path(data, "forum_boards")
        boards = _load_guild_boards_map(g_key, data=data)
        if nbid not in boards:
            return False, "❌ 게시판을 찾을 수 없습니다.", None
        cur = copy.deepcopy(boards[nbid])
        tags = list(cur.get("tags") or [])
        if len(tags) >= MAX_TAGS_PER_BOARD:
            return False, f"⚠️ 한 게시판에는 최대 `{MAX_TAGS_PER_BOARD}개`의 태그만 등록할 수 있습니다.", None
        if any(str(t.get("name") or "").lower() == clean_name.lower() for t in tags):
            return False, f"⚠️ 이미 **`{clean_name}`** 태그가 존재합니다.", None
        tid = normalize_tag_id(None, fallback_name=clean_name)
        existing_ids = {t["id"] for t in tags}
        while tid in existing_ids:
            tid = f"t_{uuid.uuid4().hex[:8]}"
        tags.append({
            "id": tid,
            "name": clean_name,
            "emoji": sanitize_tag_emoji(emoji),
            "mod_only": bool(mod_only),
        })
        now_s = _now_kst_str()
        cur["tags"] = tags
        cur["updated_at"] = now_s
        boards[nbid] = _normalize_board_dict(nbid, cur)
        _save_guild_boards_map(f_boards, g_key, boards, now_s)
        core.save_data(data)
        return True, f"✅ `{sanitize_tag_emoji(emoji)} {clean_name}` 태그를 추가했습니다.", copy.deepcopy(boards[nbid])


def remove_board_tag(
    guild_id: int | str,
    board_id: str,
    tag_id: str,
) -> Tuple[bool, str, Optional[Dict[str, Any]]]:
    g_key = str(guild_id or 0)
    nbid = normalize_board_id(board_id)
    target = str(tag_id or "").strip()
    with core._DATA_LOCK:
        data = core.load_data()
        f_boards = core.ensure_dict_path(data, "forum_boards")
        boards = _load_guild_boards_map(g_key, data=data)
        if nbid not in boards:
            return False, "❌ 게시판을 찾을 수 없습니다.", None
        cur = copy.deepcopy(boards[nbid])
        tags = list(cur.get("tags") or [])
        removed = next((t for t in tags if t.get("id") == target), None)
        if not removed:
            return False, "❌ 해당 태그를 찾을 수 없습니다.", None
        cur["tags"] = [t for t in tags if t.get("id") != target]
        now_s = _now_kst_str()
        cur["updated_at"] = now_s
        boards[nbid] = _normalize_board_dict(nbid, cur)
        _save_guild_boards_map(f_boards, g_key, boards, now_s)
        # 삭제된 태그를 사용하던 같은 게시판 게시글에서도 안전하게 제거
        f_posts = core.ensure_dict_path(data, "forum_posts")
        g_posts = _load_guild_posts_map(g_key, data=data)
        posts_changed = False
        for p in g_posts.values():
            if p.get("board_id") == nbid and target in (p.get("tag_ids") or []):
                p["tag_ids"] = [tid for tid in (p.get("tag_ids") or []) if tid != target]
                posts_changed = True
        if posts_changed:
            f_posts[g_key] = g_posts
        core.save_data(data)
        return True, f"🗑️ `{removed.get('emoji', '🏷️')} {removed.get('name', target)}` 태그를 삭제했습니다.", copy.deepcopy(boards[nbid])


def apply_tag_preset(
    guild_id: int | str,
    board_id: str,
    preset_key: str,
) -> Tuple[bool, str, Optional[Dict[str, Any]]]:
    if preset_key not in TAG_PRESETS:
        return False, "❌ 알 수 없는 태그 프리셋입니다.", None
    preset_label, preset_tags = TAG_PRESETS[preset_key]
    updated = update_board(guild_id, board_id, tags=copy.deepcopy(preset_tags))
    if not updated:
        return False, "❌ 게시판을 찾을 수 없습니다.", None
    return True, f"✅ **{preset_label}** 태그 구성을 적용했습니다.", updated


def reserve_next_post_number(guild_id: int | str, board_id: str) -> int:
    g_key = str(guild_id or 0)
    nbid = normalize_board_id(board_id)
    with core._DATA_LOCK:
        data = core.load_data()
        f_boards = core.ensure_dict_path(data, "forum_boards")
        boards = _load_guild_boards_map(g_key, data=data)
        if nbid not in boards:
            return 1
        cur = copy.deepcopy(boards[nbid])
        next_no = max(0, int(cur.get("counter", 0) or 0)) + 1
        cur["counter"] = next_no
        now_s = _now_kst_str()
        cur["updated_at"] = now_s
        boards[nbid] = _normalize_board_dict(nbid, cur)
        _save_guild_boards_map(f_boards, g_key, boards, now_s)
        core.save_data(data)
        return next_no


def rollback_post_number(guild_id: int | str, board_id: str, reserved_no: int) -> None:
    g_key = str(guild_id or 0)
    nbid = normalize_board_id(board_id)
    with core._DATA_LOCK:
        data = core.load_data()
        f_boards = core.ensure_dict_path(data, "forum_boards")
        boards = _load_guild_boards_map(g_key, data=data)
        if nbid not in boards:
            return
        cur = copy.deepcopy(boards[nbid])
        if int(cur.get("counter", 0) or 0) == int(reserved_no or 0) and reserved_no > 0:
            cur["counter"] = reserved_no - 1
            now_s = _now_kst_str()
            cur["updated_at"] = now_s
            boards[nbid] = _normalize_board_dict(nbid, cur)
            _save_guild_boards_map(f_boards, g_key, boards, now_s)
            core.save_data(data)


def check_post_cooldown(
    guild_id: int,
    board_id: str,
    user_id: int,
    cooldown_seconds: int,
    *,
    now_ts: Optional[float] = None,
) -> Tuple[bool, int]:
    """글쓰기 도배 방지 쿨다운을 검사합니다. (통과 여부, 남은 초)"""
    cd = max(0, int(cooldown_seconds or 0))
    if cd <= 0:
        return True, 0
    now = time.monotonic() if now_ts is None else float(now_ts)
    key = (int(guild_id or 0), normalize_board_id(board_id), int(user_id or 0))
    last = _POST_COOLDOWNS.get(key)
    if last is not None:
        elapsed = now - last
        if elapsed < cd:
            return False, max(1, int(cd - elapsed + 0.999))
    return True, 0


def mark_post_cooldown(
    guild_id: int,
    board_id: str,
    user_id: int,
    *,
    now_ts: Optional[float] = None,
) -> None:
    now = time.monotonic() if now_ts is None else float(now_ts)
    key = (int(guild_id or 0), normalize_board_id(board_id), int(user_id or 0))
    _POST_COOLDOWNS[key] = now
    if len(_POST_COOLDOWNS) > 4000:
        cutoff = now - 3600.0
        stale = [k for k, v in _POST_COOLDOWNS.items() if v < cutoff]
        for k in stale[:2000]:
            _POST_COOLDOWNS.pop(k, None)


def resolve_post_tags(board: Optional[dict], tag_ids: Sequence[str]) -> List[Dict[str, Any]]:
    if not board or not tag_ids:
        return []
    tag_map = {str(t.get("id")): t for t in (board.get("tags") or []) if isinstance(t, dict) and t.get("id")}
    resolved: List[Dict[str, Any]] = []
    for tid in tag_ids:
        t = tag_map.get(str(tid))
        if t:
            resolved.append(dict(t))
    return resolved


def format_tag_badges(board: Optional[dict], tag_ids: Sequence[str], *, empty_text: str = "태그 없음") -> str:
    tags = resolve_post_tags(board, tag_ids)
    if not tags:
        return f"`{empty_text}`"
    return " · ".join(f"`{t.get('emoji', '🏷️')} {t.get('name', '')}`" for t in tags)


def build_thread_name(post: dict, board: Optional[dict] = None) -> str:
    """Discord 스레드 제목 100자 제한을 항상 준수하는 깔끔한 포럼 스레드 이름을 생성합니다."""
    prefixes: List[str] = []
    if post.get("status") == "solved":
        prefixes.append("[해결]")
    tags = resolve_post_tags(board, post.get("tag_ids") or [])
    if tags:
        first_tag = tags[0]
        t_name = str(first_tag.get("name") or "").strip()
        if t_name:
            prefixes.append(f"[{t_name}]")
    prefix_str = (" ".join(prefixes) + " ") if prefixes else ""
    post_no = int(post.get("post_no", 1) or 1)
    suffix = f" (#{post_no})"
    title = sanitize_post_title(post.get("title")) or f"게시글 #{post_no}"
    avail = max(8, 100 - len(prefix_str) - len(suffix))
    if len(title) > avail:
        title = title[: max(1, avail - 1)].rstrip() + "…"
    full = f"{prefix_str}{title}{suffix}".strip()
    return full[:100]


def _load_guild_posts_map(guild_id: int | str, data: Optional[dict] = None) -> Dict[str, Dict[str, Any]]:
    if data is None:
        data = core.get_cached_data_ro()
    g_key = str(guild_id or 0)
    raw = core.safe_get_dict(data, "forum_posts", g_key)
    out: Dict[str, Dict[str, Any]] = {}
    if isinstance(raw, dict):
        for tid_k, val in raw.items():
            norm = _normalize_post_dict(str(tid_k), val)
            if norm:
                out[str(norm["thread_id"])] = norm
    return out


def _prune_posts_if_needed(g_posts: Dict[str, Dict[str, Any]]) -> None:
    if len(g_posts) <= MAX_POSTS_PER_GUILD:
        return
    # 삭제됨 → 보관됨 → 오래된 활동 순으로 정리 (고정글은 최후 보존)
    ranked = sorted(
        g_posts.items(),
        key=lambda kv: (
            0 if kv[1].get("status") == "deleted" else (1 if kv[1].get("archived") else (3 if kv[1].get("pinned") else 2)),
            str(kv[1].get("last_activity_at") or kv[1].get("created_at") or ""),
        ),
    )
    excess = len(g_posts) - MAX_POSTS_PER_GUILD
    for tid_k, _ in ranked[:excess]:
        g_posts.pop(tid_k, None)


def create_post_record(
    guild_id: int | str,
    *,
    thread_id: int,
    board_id: str,
    channel_id: int,
    post_no: int,
    author_id: int,
    author_name: str,
    title: str,
    body: str,
    tag_ids: Optional[Sequence[str]] = None,
    starter_message_id: Optional[int] = None,
    header_message_id: Optional[int] = None,
    attachment_urls: Optional[Sequence[str]] = None,
) -> Dict[str, Any]:
    g_key = str(guild_id or 0)
    now_s = _now_kst_str()
    raw = {
        "thread_id": int(thread_id),
        "board_id": normalize_board_id(board_id),
        "channel_id": int(channel_id),
        "starter_message_id": _safe_optional_id(starter_message_id),
        "header_message_id": _safe_optional_id(header_message_id),
        "post_no": max(1, int(post_no or 1)),
        "author_id": int(author_id or 0),
        "author_name": str(author_name or "알 수 없음")[:64],
        "title": sanitize_post_title(title),
        "body": sanitize_post_body(body),
        "tag_ids": list(tag_ids or [])[:MAX_TAGS_PER_POST],
        "status": "open",
        "pinned": False,
        "locked": False,
        "archived": False,
        "upvoters": [],
        "reply_count": 0,
        "attachment_urls": list(attachment_urls or [])[:10],
        "created_at": now_s,
        "updated_at": now_s,
        "last_activity_at": now_s,
    }
    norm = _normalize_post_dict(str(thread_id), raw)
    assert norm is not None
    with core._DATA_LOCK:
        data = core.load_data()
        f_posts = core.ensure_dict_path(data, "forum_posts")
        g_posts = _load_guild_posts_map(g_key, data=data)
        g_posts[str(norm["thread_id"])] = norm
        _prune_posts_if_needed(g_posts)
        f_posts[g_key] = g_posts
        core.save_data(data)
    return copy.deepcopy(norm)


def get_post(
    guild_id: int | str,
    thread_id: int | str,
    data: Optional[dict] = None,
) -> Optional[Dict[str, Any]]:
    tid = _safe_optional_id(thread_id)
    if not tid:
        return None
    g_posts = _load_guild_posts_map(guild_id, data=data)
    found = g_posts.get(str(tid))
    return copy.deepcopy(found) if found else None


def list_posts(
    guild_id: int | str,
    *,
    board_id: Optional[str] = None,
    include_deleted: bool = False,
    data: Optional[dict] = None,
) -> List[Dict[str, Any]]:
    g_posts = _load_guild_posts_map(guild_id, data=data)
    nbid = normalize_board_id(board_id) if board_id else None
    out: List[Dict[str, Any]] = []
    for p in g_posts.values():
        if not include_deleted and p.get("status") == "deleted":
            continue
        if nbid and p.get("board_id") != nbid:
            continue
        out.append(copy.deepcopy(p))
    return out


def update_post(
    guild_id: int | str,
    thread_id: int | str,
    **updates,
) -> Optional[Dict[str, Any]]:
    tid = _safe_optional_id(thread_id)
    if not tid:
        return None
    g_key = str(guild_id or 0)
    with core._DATA_LOCK:
        data = core.load_data()
        f_posts = core.ensure_dict_path(data, "forum_posts")
        g_posts = _load_guild_posts_map(g_key, data=data)
        cur = g_posts.get(str(tid))
        if not cur:
            return None
        merged = copy.deepcopy(cur)
        for k, v in updates.items():
            if k in ("thread_id", "created_at"):
                continue
            merged[k] = v
        merged["updated_at"] = _now_kst_str()
        norm = _normalize_post_dict(str(tid), merged)
        if not norm:
            return None
        g_posts[str(tid)] = norm
        f_posts[g_key] = g_posts
        core.save_data(data)
        return copy.deepcopy(norm)


def delete_post_record(guild_id: int | str, thread_id: int | str) -> Optional[Dict[str, Any]]:
    return update_post(
        guild_id,
        thread_id,
        status="deleted",
        pinned=False,
        archived=True,
        locked=True,
    )


def toggle_post_upvote(
    guild_id: int | str,
    thread_id: int | str,
    user_id: int,
) -> Tuple[bool, bool, int, Optional[Dict[str, Any]]]:
    """게시글 추천(👍)을 토글합니다. (성공, 추가됨여부, 총추천수, 갱신된게시글)"""
    tid = _safe_optional_id(thread_id)
    uid = _safe_optional_id(user_id)
    if not tid or not uid:
        return False, False, 0, None
    g_key = str(guild_id or 0)
    with core._DATA_LOCK:
        data = core.load_data()
        f_posts = core.ensure_dict_path(data, "forum_posts")
        g_posts = _load_guild_posts_map(g_key, data=data)
        cur = g_posts.get(str(tid))
        if not cur or cur.get("status") == "deleted":
            return False, False, 0, None
        upvoters = list(cur.get("upvoters") or [])
        if uid in upvoters:
            upvoters = [u for u in upvoters if u != uid]
            added = False
        else:
            upvoters.append(uid)
            added = True
        cur["upvoters"] = upvoters
        cur["updated_at"] = _now_kst_str()
        g_posts[str(tid)] = cur
        f_posts[g_key] = g_posts
        core.save_data(data)
        return True, added, len(upvoters), copy.deepcopy(cur)


def toggle_post_solved(
    guild_id: int | str,
    thread_id: int | str,
) -> Tuple[bool, str, Optional[Dict[str, Any]]]:
    """게시글 상태를 진행중(open) <-> 해결됨(solved)으로 전환합니다."""
    tid = _safe_optional_id(thread_id)
    if not tid:
        return False, "open", None
    g_key = str(guild_id or 0)
    with core._DATA_LOCK:
        data = core.load_data()
        f_posts = core.ensure_dict_path(data, "forum_posts")
        g_posts = _load_guild_posts_map(g_key, data=data)
        cur = g_posts.get(str(tid))
        if not cur or cur.get("status") == "deleted":
            return False, "deleted", None
        new_status = "open" if cur.get("status") == "solved" else "solved"
        cur["status"] = new_status
        cur["updated_at"] = _now_kst_str()
        g_posts[str(tid)] = cur
        f_posts[g_key] = g_posts
        core.save_data(data)
        return True, new_status, copy.deepcopy(cur)


def toggle_post_pinned(
    guild_id: int | str,
    thread_id: int | str,
) -> Tuple[bool, str, bool, Optional[Dict[str, Any]]]:
    """게시글 상단 고정을 토글합니다 (게시판당 최대 5개 상한)."""
    tid = _safe_optional_id(thread_id)
    if not tid:
        return False, "❌ 게시글 정보를 찾을 수 없습니다.", False, None
    g_key = str(guild_id or 0)
    with core._DATA_LOCK:
        data = core.load_data()
        f_posts = core.ensure_dict_path(data, "forum_posts")
        g_posts = _load_guild_posts_map(g_key, data=data)
        cur = g_posts.get(str(tid))
        if not cur or cur.get("status") == "deleted":
            return False, "❌ 삭제되었거나 존재하지 않는 게시글입니다.", False, None
        want_pin = not bool(cur.get("pinned", False))
        if want_pin:
            bid = cur.get("board_id")
            pin_cnt = sum(
                1
                for p in g_posts.values()
                if p.get("board_id") == bid and p.get("status") != "deleted" and p.get("pinned")
            )
            if pin_cnt >= MAX_PINNED_POSTS_PER_BOARD:
                return (
                    False,
                    f"⚠️ 한 게시판에는 최대 `{MAX_PINNED_POSTS_PER_BOARD}개`까지만 상단 고정할 수 있습니다.",
                    False,
                    copy.deepcopy(cur),
                )
        cur["pinned"] = want_pin
        cur["updated_at"] = _now_kst_str()
        g_posts[str(tid)] = cur
        f_posts[g_key] = g_posts
        core.save_data(data)
        msg = "📌 게시글을 게시판 상단에 고정했습니다." if want_pin else "📌 게시글 상단 고정을 해제했습니다."
        return True, msg, want_pin, copy.deepcopy(cur)


def record_thread_reply(guild_id: int | str, thread_id: int | str) -> Optional[Dict[str, Any]]:
    tid = _safe_optional_id(thread_id)
    if not tid:
        return None
    g_key = str(guild_id or 0)
    with core._DATA_LOCK:
        data = core.load_data()
        f_posts = core.ensure_dict_path(data, "forum_posts")
        g_posts = _load_guild_posts_map(g_key, data=data)
        cur = g_posts.get(str(tid))
        if not cur or cur.get("status") == "deleted":
            return None
        cur["reply_count"] = max(0, int(cur.get("reply_count", 0) or 0)) + 1
        cur["last_activity_at"] = _now_kst_str()
        cur["archived"] = False
        g_posts[str(tid)] = cur
        f_posts[g_key] = g_posts
        core.save_data(data)
        return copy.deepcopy(cur)


def can_manage_post(user_id: int, post: Optional[dict], *, is_mod: bool = False) -> bool:
    if is_mod:
        return True
    if not post:
        return False
    return int(user_id or 0) > 0 and int(user_id or 0) == int(post.get("author_id", 0) or 0)


def filter_and_sort_posts(
    posts: Iterable[Dict[str, Any]],
    *,
    board_id: Optional[str] = None,
    tag_id: Optional[str] = None,
    status: str = "all",
    query: str = "",
    sort_by: str = "latest",
) -> List[Dict[str, Any]]:
    """게시글 목록을 게시판·태그·상태·키워드로 필터링하고 지정 기준으로 정렬합니다."""
    nbid = normalize_board_id(board_id) if board_id else None
    t_filter = str(tag_id or "").strip()
    st_filter = str(status or "all").strip().lower()
    q = str(query or "").strip().lower()
    q_num: Optional[int] = None
    if q.startswith("#") and q[1:].isdigit():
        q_num = int(q[1:])
    elif q.isdigit():
        q_num = int(q)

    matched: List[Dict[str, Any]] = []
    for p in posts:
        if not isinstance(p, dict) or p.get("status") == "deleted":
            continue
        if nbid and p.get("board_id") != nbid:
            continue
        if t_filter and t_filter != "__all__" and t_filter not in (p.get("tag_ids") or []):
            continue
        if st_filter == "open" and p.get("status") != "open":
            continue
        elif st_filter == "solved" and p.get("status") != "solved":
            continue
        elif st_filter == "pinned" and not p.get("pinned"):
            continue
        if q:
            hay = " ".join([
                str(p.get("title") or ""),
                str(p.get("body") or ""),
                str(p.get("author_name") or ""),
            ]).lower()
            num_hit = q_num is not None and int(p.get("post_no", 0) or 0) == q_num
            if not num_hit and q not in hay:
                continue
        matched.append(p)

    sort_key = str(sort_by or "latest").strip().lower()
    if sort_key == "upvotes":
        matched.sort(
            key=lambda p: (
                len(p.get("upvoters") or []),
                int(p.get("reply_count", 0) or 0),
                str(p.get("created_at") or ""),
                int(p.get("post_no", 0) or 0),
            ),
            reverse=True,
        )
    elif sort_key == "replies":
        matched.sort(
            key=lambda p: (
                int(p.get("reply_count", 0) or 0),
                len(p.get("upvoters") or []),
                str(p.get("last_activity_at") or p.get("created_at") or ""),
            ),
            reverse=True,
        )
    elif sort_key == "active":
        matched.sort(
            key=lambda p: (
                1 if p.get("pinned") else 0,
                str(p.get("last_activity_at") or p.get("created_at") or ""),
                int(p.get("post_no", 0) or 0),
            ),
            reverse=True,
        )
    else:
        matched.sort(
            key=lambda p: (
                1 if p.get("pinned") else 0,
                str(p.get("created_at") or ""),
                int(p.get("post_no", 0) or 0),
            ),
            reverse=True,
        )
    return matched


def get_board_stats(
    guild_id: int | str,
    board_id: str,
    data: Optional[dict] = None,
) -> Dict[str, int]:
    posts = list_posts(guild_id, board_id=board_id, data=data)
    return {
        "total": len(posts),
        "open": sum(1 for p in posts if p.get("status") == "open"),
        "solved": sum(1 for p in posts if p.get("status") == "solved"),
        "pinned": sum(1 for p in posts if p.get("pinned")),
        "total_upvotes": sum(len(p.get("upvoters") or []) for p in posts),
        "total_replies": sum(int(p.get("reply_count", 0) or 0) for p in posts),
    }
