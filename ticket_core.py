"""
ticket_core.py - 서버 1:1 문의 티켓 시스템 백엔드 엔진
서버별 티켓 설정, 순차 티켓 번호 발급, 중복/최대 오픈 제한 검증,
담당자 접수, 멤버 초대/제거, 닫기/재개, UTF-8 TXT 트랜스크립트(대화 내역) 아카이브 생성을 제공합니다.
"""

from __future__ import annotations

import copy
import datetime
import io
import re
import uuid
from typing import Any, Dict, List, Optional, Tuple

import core


DEFAULT_TICKET_BUTTON_LABEL = "📩 1:1 문의 티켓 열기"
DEFAULT_TICKET_PANEL_ID = "default"
DEFAULT_TICKET_PANEL_NAME = "기본 1:1 문의"
MAX_TICKET_PANELS_PER_GUILD = 20

_PANEL_ID_CLEAN_RE = re.compile(r"[^a-zA-Z0-9_-]+")
_PANEL_ID_FIELDS = ("panel_channel_id", "panel_message_id", "staff_role_id", "category_id", "log_channel_id")
_PANEL_FIELDS = (
    "panel_channel_id",
    "panel_message_id",
    "staff_role_id",
    "category_id",
    "log_channel_id",
    "mode",
    "max_per_user",
    "panel_title",
    "panel_desc",
    "button_label",
    "updated_at",
)


def normalize_panel_id(panel_id: Optional[str]) -> str:
    """티켓 패널 ID를 안전한 식별자로 정규화합니다. 비어 있으면 기본 패널 ID를 반환합니다."""
    if panel_id is None:
        return DEFAULT_TICKET_PANEL_ID
    raw = str(panel_id).strip()
    if not raw or raw == DEFAULT_TICKET_PANEL_ID:
        return DEFAULT_TICKET_PANEL_ID
    cleaned = _PANEL_ID_CLEAN_RE.sub("", raw)[:32]
    return cleaned or DEFAULT_TICKET_PANEL_ID


def sanitize_ticket_panel_name(raw: Any, fallback: str = DEFAULT_TICKET_PANEL_NAME) -> str:
    """티켓 설정(종류) 표시 이름을 공백 정리·40자 상한으로 정규화합니다."""
    if raw is None:
        return fallback
    cleaned = " ".join(str(raw).split()).strip()
    if not cleaned:
        return fallback
    return cleaned[:40]


def sanitize_ticket_button_label(raw: Any) -> str:
    """티켓 패널 열기 버튼 이름을 공백 정리·80자 상한으로 정규화합니다."""
    if raw is None:
        return DEFAULT_TICKET_BUTTON_LABEL
    cleaned = " ".join(str(raw).split()).strip()
    if not cleaned:
        return DEFAULT_TICKET_BUTTON_LABEL
    return cleaned[:80]


DEFAULT_TICKET_CONFIG: Dict[str, Any] = {
    "panel_channel_id": None,
    "panel_message_id": None,
    "staff_role_id": None,
    "category_id": None,
    "log_channel_id": None,
    "mode": "channel",  # "channel" (비공개 텍스트 채널) | "thread" (비공개 스레드)
    "max_per_user": 2,
    "counter": 0,
    "panel_title": "📩 1:1 문의 & 서포트 티켓",
    "panel_desc": (
        "1:1 비공개 문의가 필요할 때 이용하세요.\n"
        "문의 내용 작성 시 요청자와 담당 운영진만 볼 수 있는 채널이 생성됩니다."
    ),
    "button_label": DEFAULT_TICKET_BUTTON_LABEL,
    "updated_at": "",
}


def sanitize_ticket_panel_title(raw: Any) -> str:
    """티켓 패널 제목을 정리·120자 상한으로 정규화합니다."""
    if raw is None:
        return str(DEFAULT_TICKET_CONFIG["panel_title"])
    cleaned = str(raw).strip()
    if not cleaned:
        return str(DEFAULT_TICKET_CONFIG["panel_title"])
    return cleaned[:120]


def sanitize_ticket_panel_desc(raw: Any) -> str:
    """티켓 패널 안내 문구를 정리·1500자 상한으로 정규화합니다."""
    if raw is None:
        return str(DEFAULT_TICKET_CONFIG["panel_desc"])
    cleaned = str(raw).strip()
    if not cleaned:
        return str(DEFAULT_TICKET_CONFIG["panel_desc"])
    return cleaned[:1500]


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


def _normalize_panel_dict(pid: str, raw: Optional[dict], *, counter: int = 0) -> Dict[str, Any]:
    norm_id = normalize_panel_id(pid)
    fallback_name = DEFAULT_TICKET_PANEL_NAME if norm_id == DEFAULT_TICKET_PANEL_ID else f"티켓 {norm_id}"
    src = raw if isinstance(raw, dict) else {}
    cfg: Dict[str, Any] = {
        "id": norm_id,
        "name": sanitize_ticket_panel_name(src.get("name"), fallback=fallback_name),
        "created_at": str(src.get("created_at") or ""),
        "counter": max(0, int(counter or 0)),
    }
    for k in _PANEL_FIELDS:
        if k in src and src[k] is not None:
            cfg[k] = src[k]
        else:
            cfg[k] = copy.deepcopy(DEFAULT_TICKET_CONFIG.get(k))
    for id_key in _PANEL_ID_FIELDS:
        cfg[id_key] = _safe_optional_id(cfg.get(id_key))
    cfg["mode"] = "thread" if cfg.get("mode") == "thread" else "channel"
    cfg["button_label"] = sanitize_ticket_button_label(cfg.get("button_label"))
    cfg["panel_title"] = sanitize_ticket_panel_title(cfg.get("panel_title"))
    cfg["panel_desc"] = sanitize_ticket_panel_desc(cfg.get("panel_desc"))
    cfg["updated_at"] = str(cfg.get("updated_at") or "")
    try:
        raw_max = cfg.get("max_per_user", 2)
        parsed_max = int(raw_max) if not isinstance(raw_max, bool) else 2
    except (TypeError, ValueError):
        parsed_max = 2
    cfg["max_per_user"] = max(1, min(5, parsed_max or 2))
    return cfg


def _load_guild_ticket_bundle(
    guild_id: int | str,
    data: Optional[dict] = None,
) -> Tuple[int, Dict[str, Dict[str, Any]], str]:
    if data is None:
        data = core.get_cached_data_ro()
    g_key = str(guild_id or 0)
    raw = core.safe_get_dict(data, "ticket_configs", g_key)
    raw_d = raw if isinstance(raw, dict) else {}
    try:
        counter = max(0, int(raw_d.get("counter", 0) or 0))
    except (TypeError, ValueError):
        counter = 0
    root_updated_at = str(raw_d.get("updated_at") or "")
    raw_panels = core.coerce_dict_like(raw_d.get("panels"))

    panels: Dict[str, Dict[str, Any]] = {}
    if isinstance(raw_panels.get(DEFAULT_TICKET_PANEL_ID), dict):
        panels[DEFAULT_TICKET_PANEL_ID] = _normalize_panel_dict(
            DEFAULT_TICKET_PANEL_ID,
            raw_panels.get(DEFAULT_TICKET_PANEL_ID),
            counter=counter,
        )
    else:
        legacy_src = {k: raw_d.get(k) for k in _PANEL_FIELDS if k in raw_d}
        if "name" in raw_d:
            legacy_src["name"] = raw_d.get("name")
        if "created_at" in raw_d:
            legacy_src["created_at"] = raw_d.get("created_at")
        panels[DEFAULT_TICKET_PANEL_ID] = _normalize_panel_dict(
            DEFAULT_TICKET_PANEL_ID,
            legacy_src,
            counter=counter,
        )

    for raw_pid, p_val in raw_panels.items():
        if len(panels) >= MAX_TICKET_PANELS_PER_GUILD:
            break
        norm_pid = normalize_panel_id(raw_pid)
        if norm_pid == DEFAULT_TICKET_PANEL_ID or not isinstance(p_val, dict):
            continue
        panels[norm_pid] = _normalize_panel_dict(norm_pid, p_val, counter=counter)

    return counter, panels, root_updated_at


def _save_guild_ticket_bundle(
    t_cfgs: dict,
    g_key: str,
    counter: int,
    panels: Dict[str, Dict[str, Any]],
    now_s: str,
) -> None:
    default_p = panels.get(DEFAULT_TICKET_PANEL_ID) or _normalize_panel_dict(DEFAULT_TICKET_PANEL_ID, {}, counter=counter)
    stored_panels: Dict[str, Dict[str, Any]] = {}
    for pid, p_cfg in panels.items():
        norm_pid = normalize_panel_id(pid)
        clean_p = {k: v for k, v in p_cfg.items() if k != "counter"}
        clean_p["id"] = norm_pid
        stored_panels[norm_pid] = clean_p

    root: Dict[str, Any] = {}
    for k in _PANEL_FIELDS:
        root[k] = copy.deepcopy(default_p.get(k))
    root["counter"] = max(0, int(counter or 0))
    root["updated_at"] = now_s
    root["panels"] = stored_panels
    t_cfgs[g_key] = root


def list_ticket_panels(guild_id: int | str, data: Optional[dict] = None) -> List[Dict[str, Any]]:
    counter, panels, _ = _load_guild_ticket_bundle(guild_id, data=data)
    items: List[Dict[str, Any]] = []
    if DEFAULT_TICKET_PANEL_ID in panels:
        d_copy = copy.deepcopy(panels[DEFAULT_TICKET_PANEL_ID])
        d_copy["counter"] = counter
        items.append(d_copy)
    extras = [
        copy.deepcopy(p)
        for pid, p in panels.items()
        if pid != DEFAULT_TICKET_PANEL_ID
    ]
    extras.sort(key=lambda p: (str(p.get("created_at") or ""), str(p.get("id") or "")))
    for p in extras:
        p["counter"] = counter
        items.append(p)
    return items


def ticket_panel_exists(
    guild_id: int | str,
    panel_id: Optional[str],
    data: Optional[dict] = None,
) -> bool:
    norm_id = normalize_panel_id(panel_id)
    if norm_id == DEFAULT_TICKET_PANEL_ID:
        return True
    _, panels, _ = _load_guild_ticket_bundle(guild_id, data=data)
    return norm_id in panels


def get_ticket_panel(
    guild_id: int | str,
    panel_id: Optional[str] = None,
    data: Optional[dict] = None,
) -> Dict[str, Any]:
    counter, panels, _ = _load_guild_ticket_bundle(guild_id, data=data)
    norm_id = normalize_panel_id(panel_id)
    chosen = panels.get(norm_id) or panels.get(DEFAULT_TICKET_PANEL_ID)
    if chosen is None:
        chosen = _normalize_panel_dict(DEFAULT_TICKET_PANEL_ID, {}, counter=counter)
    res = copy.deepcopy(chosen)
    res["counter"] = counter
    return res


def get_ticket_config(
    guild_id: int | str,
    data: Optional[dict] = None,
    panel_id: Optional[str] = None,
) -> Dict[str, Any]:
    return get_ticket_panel(guild_id, panel_id=panel_id, data=data)


def get_all_staff_role_ids(guild_id: int | str, data: Optional[dict] = None) -> List[int]:
    _, panels, _ = _load_guild_ticket_bundle(guild_id, data=data)
    seen: set[int] = set()
    result: List[int] = []
    for p in panels.values():
        rid = _safe_optional_id(p.get("staff_role_id"))
        if rid and rid not in seen:
            seen.add(rid)
            result.append(rid)
    return result


def create_ticket_panel(
    guild_id: int | str,
    *,
    name: str,
    panel_title: Optional[str] = None,
    panel_desc: Optional[str] = None,
    button_label: Optional[str] = None,
    panel_channel_id: Any = None,
    staff_role_id: Any = None,
    category_id: Any = None,
    log_channel_id: Any = None,
    mode: str = "channel",
    max_per_user: int = 2,
) -> Tuple[bool, str, Optional[Dict[str, Any]]]:
    g_key = str(guild_id or 0)
    with core._DATA_LOCK:
        data = core.load_data()
        t_cfgs = core.ensure_dict_path(data, "ticket_configs")
        counter, panels, _ = _load_guild_ticket_bundle(g_key, data=data)
        if len(panels) >= MAX_TICKET_PANELS_PER_GUILD:
            return (
                False,
                f"⚠️ 한 서버에는 최대 `{MAX_TICKET_PANELS_PER_GUILD}개`의 티켓 설정만 등록할 수 있습니다.",
                None,
            )
        pid = f"p_{uuid.uuid4().hex[:8]}"
        while pid in panels:
            pid = f"p_{uuid.uuid4().hex[:8]}"
        now_s = datetime.datetime.now(core.KST).strftime("%Y-%m-%d %H:%M:%S")
        clean_name = sanitize_ticket_panel_name(name, fallback=f"티켓 {len(panels) + 1}")
        raw_new = {
            "id": pid,
            "name": clean_name,
            "panel_title": sanitize_ticket_panel_title(panel_title if panel_title is not None else clean_name),
            "panel_desc": sanitize_ticket_panel_desc(panel_desc),
            "button_label": sanitize_ticket_button_label(button_label),
            "panel_channel_id": _safe_optional_id(panel_channel_id),
            "panel_message_id": None,
            "staff_role_id": _safe_optional_id(staff_role_id),
            "category_id": _safe_optional_id(category_id),
            "log_channel_id": _safe_optional_id(log_channel_id),
            "mode": "thread" if mode == "thread" else "channel",
            "max_per_user": max_per_user,
            "created_at": now_s,
            "updated_at": now_s,
        }
        panel_cfg = _normalize_panel_dict(pid, raw_new, counter=counter)
        panels[pid] = panel_cfg
        _save_guild_ticket_bundle(t_cfgs, g_key, counter, panels, now_s)
        core.save_data(data)
        res = copy.deepcopy(panel_cfg)
        res["counter"] = counter
        return True, f"✅ `{res['name']}` 티켓 설정을 추가했습니다.", res


def update_ticket_panel(
    guild_id: int | str,
    panel_id: Optional[str] = None,
    **updates,
) -> Optional[Dict[str, Any]]:
    g_key = str(guild_id or 0)
    with core._DATA_LOCK:
        data = core.load_data()
        t_cfgs = core.ensure_dict_path(data, "ticket_configs")
        counter, panels, _ = _load_guild_ticket_bundle(g_key, data=data)
        norm_pid = normalize_panel_id(panel_id)
        if norm_pid not in panels:
            if norm_pid != DEFAULT_TICKET_PANEL_ID:
                return None
            panels[DEFAULT_TICKET_PANEL_ID] = _normalize_panel_dict(DEFAULT_TICKET_PANEL_ID, {}, counter=counter)
        cur = copy.deepcopy(panels[norm_pid])
        for k, v in updates.items():
            if k == "counter":
                try:
                    counter = max(0, int(v or 0))
                except (TypeError, ValueError):
                    pass
            elif k == "name":
                fallback_name = DEFAULT_TICKET_PANEL_NAME if norm_pid == DEFAULT_TICKET_PANEL_ID else cur.get("name") or f"티켓 {norm_pid}"
                cur["name"] = sanitize_ticket_panel_name(v, fallback=fallback_name)
            elif k in _PANEL_FIELDS and k != "updated_at":
                if k == "mode":
                    cur[k] = "thread" if v == "thread" else "channel"
                elif k == "max_per_user":
                    try:
                        parsed_max = int(v) if not isinstance(v, bool) else 2
                    except (TypeError, ValueError):
                        parsed_max = 2
                    cur[k] = max(1, min(5, parsed_max or 2))
                elif k in _PANEL_ID_FIELDS:
                    cur[k] = _safe_optional_id(v)
                elif k == "button_label":
                    cur[k] = sanitize_ticket_button_label(v)
                elif k == "panel_title":
                    cur[k] = sanitize_ticket_panel_title(v)
                elif k == "panel_desc":
                    cur[k] = sanitize_ticket_panel_desc(v)
                else:
                    cur[k] = v
        now_s = datetime.datetime.now(core.KST).strftime("%Y-%m-%d %H:%M:%S")
        cur["updated_at"] = now_s
        cur["counter"] = counter
        panels[norm_pid] = cur
        _save_guild_ticket_bundle(t_cfgs, g_key, counter, panels, now_s)
        core.save_data(data)
        res = copy.deepcopy(cur)
        res["counter"] = counter
        return res


def update_ticket_config(
    guild_id: int | str,
    panel_id: Optional[str] = None,
    **updates,
) -> Optional[Dict[str, Any]]:
    return update_ticket_panel(guild_id, panel_id=panel_id, **updates)


def delete_ticket_panel(
    guild_id: int | str,
    panel_id: str,
) -> Tuple[bool, str, Optional[Dict[str, Any]]]:
    norm_pid = normalize_panel_id(panel_id)
    if norm_pid == DEFAULT_TICKET_PANEL_ID:
        return False, "⚠️ 기본 티켓 설정은 삭제할 수 없습니다. 내용 수정 기능을 이용해 주세요.", None
    g_key = str(guild_id or 0)
    with core._DATA_LOCK:
        data = core.load_data()
        t_cfgs = core.ensure_dict_path(data, "ticket_configs")
        counter, panels, _ = _load_guild_ticket_bundle(g_key, data=data)
        removed = panels.pop(norm_pid, None)
        if not isinstance(removed, dict):
            return False, "❌ 해당 티켓 설정을 찾을 수 없습니다.", None
        now_s = datetime.datetime.now(core.KST).strftime("%Y-%m-%d %H:%M:%S")
        _save_guild_ticket_bundle(t_cfgs, g_key, counter, panels, now_s)
        core.save_data(data)
        return True, f"🗑️ `{removed.get('name', norm_pid)}` 티켓 설정을 삭제했습니다.", copy.deepcopy(removed)


def count_user_open_tickets(
    guild_id: int | str,
    user_id: int | str,
    data: Optional[dict] = None,
    panel_id: Optional[str] = None,
) -> int:
    if data is None:
        data = core.get_cached_data_ro()
    g_key = str(guild_id or 0)
    u_id = int(user_id)
    g_tickets = core.safe_get_dict(data, "tickets", g_key)
    target_pid = normalize_panel_id(panel_id) if panel_id is not None else None
    cnt = 0
    for rec in g_tickets.values():
        if not (isinstance(rec, dict) and rec.get("status") == "open" and int(rec.get("opener_id", 0) or 0) == u_id):
            continue
        if target_pid is not None and normalize_panel_id(rec.get("panel_id")) != target_pid:
            continue
        cnt += 1
    return cnt


def can_open_ticket(
    guild_id: int | str,
    user_id: int | str,
    panel_id: Optional[str] = None,
) -> Tuple[bool, str, Dict[str, Any]]:
    data = core.get_cached_data_ro()
    req_pid = normalize_panel_id(panel_id) if panel_id is not None else DEFAULT_TICKET_PANEL_ID
    if req_pid != DEFAULT_TICKET_PANEL_ID and not ticket_panel_exists(guild_id, req_pid, data=data):
        return (
            False,
            "⚠️ 이 티켓 패널은 삭제되었거나 더 이상 사용할 수 없습니다. 서버 관리자에게 문의해 주세요.",
            get_ticket_config(guild_id, data=data),
        )
    cfg = get_ticket_panel(guild_id, panel_id=req_pid, data=data)
    open_cnt = count_user_open_tickets(guild_id, user_id, data=data, panel_id=cfg["id"])
    limit = int(cfg["max_per_user"])
    if open_cnt >= limit:
        p_label = str(cfg.get("name") or DEFAULT_TICKET_PANEL_NAME).replace("`", "")
        return (
            False,
            f"⚠️ **`{p_label}`** — 현재 열려 있는 티켓이 이미 `{open_cnt}/{limit}개`입니다. 기존 티켓을 닫은 뒤 새로 열어주세요!",
            cfg,
        )
    return True, "", cfg


def reserve_next_ticket_number(guild_id: int | str) -> int:
    g_key = str(guild_id or 0)
    with core._DATA_LOCK:
        data = core.load_data()
        t_cfgs = core.ensure_dict_path(data, "ticket_configs")
        counter, panels, root_updated_at = _load_guild_ticket_bundle(g_key, data=data)
        nxt = int(counter) + 1
        _save_guild_ticket_bundle(t_cfgs, g_key, nxt, panels, root_updated_at)
        core.save_data(data)
        return nxt


def rollback_ticket_number(guild_id: int | str, expected_no: int) -> None:
    """티켓 채널 생성 실패 시 직전에 예약한 티켓 번호를 안전하게 롤백합니다."""
    g_key = str(guild_id or 0)
    with core._DATA_LOCK:
        data = core.load_data()
        t_cfgs = core.ensure_dict_path(data, "ticket_configs")
        counter, panels, root_updated_at = _load_guild_ticket_bundle(g_key, data=data)
        if int(counter) == int(expected_no):
            _save_guild_ticket_bundle(t_cfgs, g_key, max(0, int(expected_no) - 1), panels, root_updated_at)
            core.save_data(data)


def update_ticket_message_id(guild_id: int | str, channel_id: int | str, message_id: int) -> None:
    """티켓 환영 카드의 메시지 ID를 저장합니다."""
    g_key = str(guild_id or 0)
    c_key = str(channel_id)
    with core._DATA_LOCK:
        data = core.load_data()
        g_tickets = core.ensure_dict_path(data, "tickets", g_key)
        rec = g_tickets.get(c_key)
        if isinstance(rec, dict):
            rec["message_id"] = int(message_id)
            core.save_data(data)


def register_ticket(
    guild_id: int | str,
    channel_id: int | str,
    opener_id: int | str,
    opener_name: str,
    subject: str,
    details: str,
    *,
    ticket_no: int,
    mode: str = "channel",
    message_id: Optional[int] = None,
    category_label: str = "",
    staff_ping_text: str = "",
    image_filenames: Optional[List[str]] = None,
    file_filenames: Optional[List[str]] = None,
    panel_id: str = DEFAULT_TICKET_PANEL_ID,
    panel_name: str = "",
) -> Dict[str, Any]:
    g_key = str(guild_id or 0)
    c_key = str(channel_id)
    now_s = datetime.datetime.now(core.KST).strftime("%Y-%m-%d %H:%M:%S")
    rec = {
        "ticket_no": int(ticket_no),
        "guild_id": int(guild_id or 0),
        "channel_id": int(channel_id),
        "opener_id": int(opener_id),
        "opener_name": opener_name,
        "subject": subject.strip()[:120] or "1:1 문의",
        "details": details.strip()[:1500] or "-",
        "mode": "thread" if mode == "thread" else "channel",
        "status": "open",
        "claimed_by": None,
        "claimed_name": None,
        "members": [],
        "created_at": now_s,
        "closed_at": None,
        "closed_by": None,
        "closed_by_name": None,
        "message_id": int(message_id) if message_id else None,
        "category_label": str(category_label or "").strip()[:80],
        "staff_ping_text": str(staff_ping_text or "").strip()[:200],
        "image_filenames": [str(x) for x in (image_filenames or []) if x][:10],
        "file_filenames": [str(x) for x in (file_filenames or []) if x][:3],
        "panel_id": normalize_panel_id(panel_id),
        "panel_name": sanitize_ticket_panel_name(panel_name, fallback="") if panel_name else "",
    }
    with core._DATA_LOCK:
        data = core.load_data()
        g_tickets = core.ensure_dict_path(data, "tickets", g_key)
        g_tickets[c_key] = rec
        core.save_data(data)
    return copy.deepcopy(rec)


def get_ticket(guild_id: int | str, channel_id: int | str) -> Optional[Dict[str, Any]]:
    data = core.get_cached_data_ro()
    rec = core.safe_get_dict(data, "tickets", str(guild_id or 0), str(channel_id))
    return copy.deepcopy(rec) if isinstance(rec, dict) and rec else None


def claim_ticket(guild_id: int | str, channel_id: int | str, staff_id: int, staff_name: str) -> Tuple[bool, str, Optional[Dict[str, Any]]]:
    g_key = str(guild_id or 0)
    c_key = str(channel_id)
    with core._DATA_LOCK:
        data = core.load_data()
        g_tickets = core.ensure_dict_path(data, "tickets", g_key)
        rec = g_tickets.get(c_key)
        if not isinstance(rec, dict):
            return False, "❌ 이 채널에 등록된 티켓 정보를 찾을 수 없습니다.", None
        if rec.get("status") != "open":
            return False, "⚠️ 이미 닫힌 티켓은 접수할 수 없습니다.", copy.deepcopy(rec)
        rec["claimed_by"] = int(staff_id)
        rec["claimed_name"] = staff_name
        core.save_data(data)
        return True, f"🙋 **{staff_name}**님이 티켓 `#{int(rec.get('ticket_no', 0)):04d}`의 담당자로 접수했습니다!", copy.deepcopy(rec)


def add_ticket_member(guild_id: int | str, channel_id: int | str, target_id: int) -> Tuple[bool, str]:
    g_key = str(guild_id or 0)
    c_key = str(channel_id)
    with core._DATA_LOCK:
        data = core.load_data()
        g_tickets = core.ensure_dict_path(data, "tickets", g_key)
        rec = g_tickets.get(c_key)
        if not isinstance(rec, dict):
            return False, "❌ 등록된 티켓 채널이 아닙니다."
        members = [int(m) for m in (rec.get("members") or []) if str(m).isdigit()]
        if int(target_id) not in members:
            members.append(int(target_id))
        rec["members"] = members
        core.save_data(data)
        return True, f"👥 <@{target_id}>님이 티켓 멤버로 추가되었습니다."


def remove_ticket_member(guild_id: int | str, channel_id: int | str, target_id: int) -> Tuple[bool, str]:
    g_key = str(guild_id or 0)
    c_key = str(channel_id)
    with core._DATA_LOCK:
        data = core.load_data()
        g_tickets = core.ensure_dict_path(data, "tickets", g_key)
        rec = g_tickets.get(c_key)
        if not isinstance(rec, dict):
            return False, "❌ 등록된 티켓 채널이 아닙니다."
        if int(target_id) == int(rec.get("opener_id", 0) or 0):
            return False, "❌ 티켓 개설자는 제외할 수 없습니다."
        members = [int(m) for m in (rec.get("members") or []) if str(m).isdigit() and int(m) != int(target_id)]
        rec["members"] = members
        core.save_data(data)
        return True, f"👋 <@{target_id}>님이 티켓에서 제외되었습니다."


def close_ticket(
    guild_id: int | str,
    channel_id: int | str,
    closer_id: int,
    closer_name: str,
    reason: Optional[str] = None,
) -> Tuple[bool, str, Optional[Dict[str, Any]]]:
    g_key = str(guild_id or 0)
    c_key = str(channel_id)
    now_s = datetime.datetime.now(core.KST).strftime("%Y-%m-%d %H:%M:%S")
    clean_reason = " ".join(str(reason).split()).strip()[:200] if reason else ""
    with core._DATA_LOCK:
        data = core.load_data()
        g_tickets = core.ensure_dict_path(data, "tickets", g_key)
        rec = g_tickets.get(c_key)
        if not isinstance(rec, dict):
            return False, "❌ 이 채널에 등록된 티켓 정보를 찾을 수 없습니다.", None
        if rec.get("status") == "closed":
            return False, "ℹ️ 이미 닫힌 티켓입니다.", copy.deepcopy(rec)
        rec["status"] = "closed"
        rec["closed_at"] = now_s
        rec["closed_by"] = int(closer_id)
        rec["closed_by_name"] = closer_name
        rec["close_reason"] = clean_reason or None
        core.save_data(data)
        return True, f"🔒 티켓 `#{int(rec.get('ticket_no', 0)):04d}` 번이 닫혔습니다.", copy.deepcopy(rec)


def reopen_ticket(guild_id: int | str, channel_id: int | str) -> Tuple[bool, str, Optional[Dict[str, Any]]]:
    g_key = str(guild_id or 0)
    c_key = str(channel_id)
    with core._DATA_LOCK:
        data = core.load_data()
        g_tickets = core.ensure_dict_path(data, "tickets", g_key)
        rec = g_tickets.get(c_key)
        if not isinstance(rec, dict):
            return False, "❌ 등록된 티켓이 아닙니다.", None
        if rec.get("status") != "closed":
            return False, "ℹ️ 이미 열려 있는 티켓입니다.", copy.deepcopy(rec)
        rec["status"] = "open"
        rec["closed_at"] = None
        rec["closed_by"] = None
        rec["closed_by_name"] = None
        rec["close_reason"] = None
        core.save_data(data)
        return True, f"🔓 티켓 `#{int(rec.get('ticket_no', 0)):04d}` 번이 다시 열렸습니다.", copy.deepcopy(rec)


def delete_ticket_record(guild_id: int | str, channel_id: int | str) -> Optional[Dict[str, Any]]:
    g_key = str(guild_id or 0)
    c_key = str(channel_id)
    with core._DATA_LOCK:
        data = core.load_data()
        g_tickets = core.ensure_dict_path(data, "tickets", g_key)
        removed = g_tickets.pop(c_key, None)
        if removed is not None:
            core.save_data(data)
        return copy.deepcopy(removed) if isinstance(removed, dict) else None


mark_ticket_deleted = delete_ticket_record


def list_guild_tickets(guild_id: int | str, status_filter: str = "all") -> List[Dict[str, Any]]:
    data = core.get_cached_data_ro()
    g_tickets = core.safe_get_dict(data, "tickets", str(guild_id or 0))
    rows: List[Dict[str, Any]] = []
    for rec in g_tickets.values():
        if not isinstance(rec, dict):
            continue
        if status_filter != "all" and rec.get("status") != status_filter:
            continue
        rows.append(copy.deepcopy(rec))
    rows.sort(key=lambda r: -int(r.get("ticket_no", 0) or 0))
    return rows


# ==========================================
# UTF-8 TXT 트랜스크립트 아카이브 포맷터
# ==========================================
def format_ticket_transcript(
    ticket_rec: Dict[str, Any],
    guild_name: str,
    messages: List[Any],
    *,
    truncated: bool = False,
    max_bytes: Optional[int] = None,
) -> Tuple[str, io.BytesIO]:
    """
    디스코드 메시지 목록(또는 dict 목록)을 받아 UTF-8 TXT 대화 기록 파일로 포맷팅합니다.
    """
    tno = int(ticket_rec.get("ticket_no", 0) or 0)
    filename = f"ticket-{tno:04d}-transcript.txt"
    lines: List[str] = [
        "================================================================",
        f"norosi 1:1 문의 티켓 대화 기록 (Ticket #{tno:04d})",
        "================================================================",
        f"서버명     : {guild_name} (ID: {ticket_rec.get('guild_id')})",
    ]
    if ticket_rec.get("panel_name"):
        lines.append(f"티켓 종류  : {ticket_rec.get('panel_name')}")
    lines.extend([
        f"제목       : {ticket_rec.get('subject', '-')}",
        f"개설자     : {ticket_rec.get('opener_name', '-')} (ID: {ticket_rec.get('opener_id')})",
        f"담당자     : {ticket_rec.get('claimed_name') or '미지정'}",
        f"종료 처리  : {ticket_rec.get('closed_by_name') or '-'} ({ticket_rec.get('closed_at') or '-'})",
        *([f"종료 사유  : {ticket_rec.get('close_reason')}"] if ticket_rec.get("close_reason") else []),
        f"개설 시각  : {ticket_rec.get('created_at', '-')}",
        f"상세 사유  : {ticket_rec.get('details', '-')}",
        "----------------------------------------------------------------",
        f"총 메시지 수: {len(messages)}개" + (" (상한 도달로 일부 이후 메시지 생략됨)" if truncated else ""),
        "================================================================",
        "",
    ])
    if truncated:
        lines.append(f"⚠️ [안내] 채널 메시지가 최대 수집 한도({len(messages)}개)를 초과하여 이후 메시지는 생략되었습니다.")
        lines.append("")

    for msg in messages:
        if isinstance(msg, dict):
            ts = str(msg.get("created_at") or "-")
            author = str(msg.get("author") or "알 수 없음")
            content = str(msg.get("content") or "")
            atts = msg.get("attachments") or []
            emb_cnt = int(msg.get("embeds_count") or 0)
        else:
            dt = getattr(msg, "created_at", None)
            if isinstance(dt, datetime.datetime):
                try:
                    dt_kst = dt.astimezone(core.KST)
                    ts = dt_kst.strftime("%Y-%m-%d %H:%M:%S")
                except Exception:
                    ts = dt.strftime("%Y-%m-%d %H:%M:%S")
            else:
                ts = "-"
            author_obj = getattr(msg, "author", None)
            author = f"{getattr(author_obj, 'display_name', '알 수 없음')} ({getattr(author_obj, 'id', '-')})"
            content = getattr(msg, "content", "") or ""
            if not content.strip():
                try:
                    v2_txt = core.extract_message_text(msg)
                    if v2_txt and v2_txt.strip():
                        content = v2_txt.strip()
                except Exception:
                    pass
            atts = [getattr(a, "url", str(a)) for a in (getattr(msg, "attachments", None) or [])]
            emb_cnt = len(getattr(msg, "embeds", None) or [])

        body_parts = []
        if content.strip():
            body_parts.append(content.strip())
        if emb_cnt > 0:
            body_parts.append(f"[임베드 {emb_cnt}개 포함]")
        if atts:
            body_parts.append("첨부파일: " + ", ".join(str(u) for u in atts))
        text_line = " | ".join(body_parts) if body_parts else "(내용 없음)"
        lines.append(f"[{ts}] {author}: {text_line}")

    lines.append("")
    lines.append("==================== END OF TRANSCRIPT ====================")
    payload = core.redact_secrets("\n".join(lines)).encode("utf-8")
    if max_bytes is not None and max_bytes > 0 and len(payload) > max_bytes:
        notice = "\n\n... [파일 용량 제한으로 인해 뒷부분이 생략되었습니다] ...\n==================== END OF TRANSCRIPT ====================\n".encode("utf-8")
        if max_bytes <= len(notice):
            payload = payload[:max_bytes].decode("utf-8", errors="ignore").encode("utf-8")
        else:
            keep = max_bytes - len(notice)
            trimmed = payload[:keep].decode("utf-8", errors="ignore").encode("utf-8")
            payload = trimmed + notice
    buf = io.BytesIO(payload)
    buf.seek(0)
    return filename, buf
