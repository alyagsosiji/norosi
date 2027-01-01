"""서버별 채팅 내역 SQLite 아카이브 · 대화록(.txt/.json) 포맷터 · 기존 감사로그 역추출 엔진.

모든 기록/조회는 `threading.RLock()`으로 직렬화되며 await 구간을 절대 점유하지 않습니다.
기본적으로 아카이브 저장은 서버 관리자(Administrator / 서버 소유자)가 직접 켜는 Opt-in(OFF)입니다.
"""
from __future__ import annotations

import datetime
import json
import os
import re
import sqlite3
import threading
import time
from typing import Any, Iterable, Optional

import core

_ARCHIVE_LOCK = threading.RLock()
CHAT_ARCHIVE_DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "chat_archive.sqlite3")
MAX_EXPORT_BYTES = 15 * 1024 * 1024  # 15 MiB (20 MiB 기본 업로드 한도 대비 여유 확보)

_PRUNE_INTERVAL_INSERTS = 200
_insert_counts: dict[int, int] = {}
_audit_snap_insert_counts: dict[int, int] = {}

DEFAULT_RETENTION_DAYS = 90
MIN_RETENTION_DAYS = 1
MAX_RETENTION_DAYS = 3650

DEFAULT_MAX_MESSAGES_PER_GUILD = 50000
MIN_MAX_MESSAGES_PER_GUILD = 500
MAX_MAX_MESSAGES_PER_GUILD = 200000

DEFAULT_AUDIT_SNAPSHOT_RETENTION_DAYS = 14
DEFAULT_AUDIT_SNAPSHOT_MAX_PER_GUILD = 50000

_GUILD_ARCHIVE_CFG_KEY = "chat_archive_configs"


_INITIALIZED_DB_PATHS: set[str] = set()


def _chmod_db_owner_only(target: str) -> None:
    for path in (target, f"{target}-wal", f"{target}-shm"):
        try:
            if os.path.exists(path):
                os.chmod(path, 0o600)
        except OSError:
            pass


def _connect(db_path: Optional[str] = None) -> sqlite3.Connection:
    target = os.path.abspath(db_path or CHAT_ARCHIVE_DB_PATH)
    parent_dir = os.path.dirname(target)
    if parent_dir:
        os.makedirs(parent_dir, exist_ok=True)
    conn = sqlite3.connect(target, timeout=5.0, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA synchronous=NORMAL;")
    conn.execute("PRAGMA busy_timeout=5000;")
    _chmod_db_owner_only(target)
    return conn


def _init_schema_on_conn(conn: sqlite3.Connection) -> None:
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS archived_channels (
            guild_id INTEGER NOT NULL,
            channel_id INTEGER NOT NULL,
            channel_name TEXT NOT NULL DEFAULT '',
            parent_id INTEGER,
            is_deleted INTEGER NOT NULL DEFAULT 0,
            deleted_at INTEGER,
            last_message_at INTEGER,
            PRIMARY KEY (guild_id, channel_id)
        );

        CREATE TABLE IF NOT EXISTS archived_messages (
            message_id INTEGER PRIMARY KEY,
            guild_id INTEGER NOT NULL,
            channel_id INTEGER NOT NULL,
            channel_name TEXT NOT NULL DEFAULT '',
            author_id INTEGER NOT NULL,
            author_name TEXT NOT NULL DEFAULT '',
            author_display_name TEXT NOT NULL DEFAULT '',
            is_bot INTEGER NOT NULL DEFAULT 0,
            content TEXT NOT NULL DEFAULT '',
            attachments_json TEXT NOT NULL DEFAULT '[]',
            stickers_json TEXT NOT NULL DEFAULT '[]',
            embeds_summary TEXT NOT NULL DEFAULT '',
            reply_to_id INTEGER,
            created_at INTEGER NOT NULL,
            edited_at INTEGER,
            is_deleted INTEGER NOT NULL DEFAULT 0,
            deleted_at INTEGER
        );

        CREATE INDEX IF NOT EXISTS idx_arch_msg_guild_ch_ts
            ON archived_messages (guild_id, channel_id, created_at, message_id);
        CREATE INDEX IF NOT EXISTS idx_arch_msg_guild_ts
            ON archived_messages (guild_id, created_at);
        CREATE INDEX IF NOT EXISTS idx_arch_msg_author
            ON archived_messages (author_id);

        CREATE TABLE IF NOT EXISTS audit_message_snapshots (
            message_id INTEGER PRIMARY KEY,
            guild_id INTEGER NOT NULL,
            channel_id INTEGER NOT NULL,
            author_id INTEGER NOT NULL DEFAULT 0,
            author_name TEXT NOT NULL DEFAULT '',
            author_display_name TEXT NOT NULL DEFAULT '',
            author_mention TEXT NOT NULL DEFAULT '',
            author_avatar TEXT,
            is_bot INTEGER NOT NULL DEFAULT 0,
            content TEXT NOT NULL DEFAULT '',
            att_str TEXT NOT NULL DEFAULT '',
            img_url TEXT,
            stickers_json TEXT NOT NULL DEFAULT '[]',
            embeds_summary_json TEXT NOT NULL DEFAULT '[]',
            poll_question TEXT,
            ref_message_id INTEGER,
            pinned INTEGER NOT NULL DEFAULT 0,
            created_unix INTEGER,
            created_hms TEXT NOT NULL DEFAULT '',
            updated_at INTEGER NOT NULL
        );

        CREATE INDEX IF NOT EXISTS idx_audit_snap_guild_ts
            ON audit_message_snapshots (guild_id, updated_at, message_id);
        """
    )


def _open_ready_conn(db_path: Optional[str] = None) -> sqlite3.Connection:
    """_ARCHIVE_LOCK 내부에서 호출: 필요 시 1회만 스키마를 초기화하고 단일 커넥션을 반환합니다."""
    target = os.path.abspath(db_path or CHAT_ARCHIVE_DB_PATH)
    needs_init = (target not in _INITIALIZED_DB_PATHS) or (not os.path.exists(target))
    conn = _connect(target)
    if needs_init:
        try:
            _init_schema_on_conn(conn)
            _chmod_db_owner_only(target)
            _INITIALIZED_DB_PATHS.add(target)
        except Exception:
            conn.close()
            raise
    return conn


def init_db(db_path: Optional[str] = None) -> None:
    """SQLite 아카이브 스키마 및 인덱스를 멱등하게 생성합니다."""
    target = os.path.abspath(db_path or CHAT_ARCHIVE_DB_PATH)
    with _ARCHIVE_LOCK:
        conn = _connect(target)
        try:
            _init_schema_on_conn(conn)
            _chmod_db_owner_only(target)
            _INITIALIZED_DB_PATHS.add(target)
        finally:
            conn.close()


# ==========================================
# ⚙️ 서버별 아카이브 설정 정규화 & 필터링
# ==========================================
def _clamp_int(val: Any, default: int, lo: int, hi: int) -> int:
    try:
        parsed = int(str(val).strip()) if isinstance(val, str) else int(val)
    except (TypeError, ValueError):
        return default
    return max(lo, min(hi, parsed))


def normalize_archive_config(raw_cfg: Any) -> dict[str, Any]:
    cfg = core.coerce_dict_like(raw_cfg) if isinstance(raw_cfg, dict) else {}
    raw_excl = cfg.get("excluded_channel_ids", [])
    if not isinstance(raw_excl, (list, tuple, set)):
        raw_excl = []
    excl_ids: list[int] = []
    for item in raw_excl:
        if type(item) is int and item > 0:
            cid = item
        elif isinstance(item, str) and item.strip().isdigit():
            cid = int(item.strip())
        else:
            continue
        if cid not in excl_ids:
            excl_ids.append(cid)
    return {
        "enabled": bool(cfg.get("enabled", False)),
        "include_bots": bool(cfg.get("include_bots", False)),
        "retention_days": _clamp_int(
            cfg.get("retention_days", DEFAULT_RETENTION_DAYS),
            DEFAULT_RETENTION_DAYS,
            MIN_RETENTION_DAYS,
            MAX_RETENTION_DAYS,
        ),
        "max_messages_per_guild": _clamp_int(
            cfg.get("max_messages_per_guild", DEFAULT_MAX_MESSAGES_PER_GUILD),
            DEFAULT_MAX_MESSAGES_PER_GUILD,
            MIN_MAX_MESSAGES_PER_GUILD,
            MAX_MAX_MESSAGES_PER_GUILD,
        ),
        "excluded_channel_ids": excl_ids,
        "auto_backup_on_channel_delete": bool(cfg.get("auto_backup_on_channel_delete", True)),
    }


def get_archive_config(data: dict | None, guild_id: int | str) -> dict[str, Any]:
    raw = core.safe_get_dict(data if isinstance(data, dict) else {}, _GUILD_ARCHIVE_CFG_KEY, str(guild_id))
    return normalize_archive_config(raw)


def set_archive_config(data: dict, guild_id: int | str, **updates: Any) -> dict[str, Any]:
    root = core.ensure_dict_path(data, _GUILD_ARCHIVE_CFG_KEY)
    g_key = str(guild_id)
    cur = normalize_archive_config(root.get(g_key))
    for k, v in updates.items():
        if v is not None and k in (
            "enabled",
            "include_bots",
            "retention_days",
            "max_messages_per_guild",
            "excluded_channel_ids",
            "auto_backup_on_channel_delete",
        ):
            cur[k] = v
    normalized = normalize_archive_config(cur)
    root[g_key] = normalized
    return normalized


def is_channel_archived(
    guild_id: int | str,
    channel_id: Optional[int],
    parent_id: Optional[int],
    data: dict | None,
    *,
    is_bot: bool = False,
    category_id: Optional[int] = None,
    parent_category_id: Optional[int] = None,
) -> bool:
    """해당 채널의 메시지가 채팅 아카이브 저장 대상인지 판별합니다."""
    if not guild_id or not channel_id:
        return False
    cfg = get_archive_config(data, guild_id)
    if not cfg["enabled"]:
        return False
    if is_bot and not cfg["include_bots"]:
        return False
    excl = set(cfg["excluded_channel_ids"])
    if int(channel_id) in excl:
        return False
    if parent_id and int(parent_id) in excl:
        return False
    if category_id and int(category_id) in excl:
        return False
    if parent_category_id and int(parent_category_id) in excl:
        return False

    # 감사로그 전용 채널 자체는 무한 재귀·중복 방지를 위해 제외
    log_cfg = core.normalize_server_log_config(
        core.safe_get_dict(data if isinstance(data, dict) else {}, "server_logs", str(guild_id))
    )
    if log_cfg.get("channel_id") and int(log_cfg["channel_id"]) == int(channel_id):
        return False
    log_ch_map = core.as_dict(log_cfg.get("channels"))
    if any(v and int(v) == int(channel_id) for v in log_ch_map.values()):
        return False
    return True


# ==========================================
# 💾 SQLite CRUD & 보존 정책 정리
# ==========================================
def _to_json_list(val: Any) -> str:
    if not val:
        return "[]"
    if isinstance(val, str):
        return val
    try:
        return json.dumps(list(val), ensure_ascii=False)
    except Exception:
        return "[]"


def _from_json_list(raw: Any) -> list[str]:
    if not raw:
        return []
    if isinstance(raw, list):
        return [str(x) for x in raw if x]
    try:
        parsed = json.loads(str(raw))
        return [str(x) for x in parsed if x] if isinstance(parsed, list) else []
    except Exception:
        return []


def record_message(
    *,
    guild_id: int,
    channel_id: int,
    channel_name: str,
    parent_id: Optional[int] = None,
    message_id: int,
    author_id: int,
    author_name: str = "",
    author_display_name: str = "",
    is_bot: bool = False,
    content: str = "",
    attachments: Optional[Iterable[str]] = None,
    stickers: Optional[Iterable[str]] = None,
    embeds_summary: str = "",
    reply_to_id: Optional[int] = None,
    created_at: Optional[int] = None,
    retention_days: int = DEFAULT_RETENTION_DAYS,
    max_messages: int = DEFAULT_MAX_MESSAGES_PER_GUILD,
    db_path: Optional[str] = None,
) -> None:
    """새 메시지를 SQLite 아카이브에 저장(UPSERT)하고 채널 메타데이터를 갱신합니다."""
    if not guild_id or not channel_id or not message_id:
        return
    gid = int(guild_id)
    cid = int(channel_id)
    mid = int(message_id)
    ts = int(created_at if created_at is not None else time.time())
    safe_ch_name = str(channel_name or f"channel-{cid}")[:120]
    safe_content = core.redact_secrets(str(content or ""))[:4000]
    safe_embeds = core.redact_secrets(str(embeds_summary or ""))[:1000]
    att_json = _to_json_list(attachments)
    stk_json = _to_json_list(stickers)

    should_prune = False
    with _ARCHIVE_LOCK:
        conn = _open_ready_conn(db_path)
        try:
            conn.execute("BEGIN IMMEDIATE;")
            conn.execute(
                """
                INSERT INTO archived_channels (guild_id, channel_id, channel_name, parent_id, is_deleted, last_message_at)
                VALUES (?, ?, ?, ?, 0, ?)
                ON CONFLICT(guild_id, channel_id) DO UPDATE SET
                    channel_name = CASE WHEN excluded.channel_name != '' THEN excluded.channel_name ELSE archived_channels.channel_name END,
                    parent_id = COALESCE(excluded.parent_id, archived_channels.parent_id),
                    last_message_at = MAX(COALESCE(archived_channels.last_message_at, 0), excluded.last_message_at)
                """,
                (gid, cid, safe_ch_name, int(parent_id) if parent_id else None, ts),
            )
            conn.execute(
                """
                INSERT INTO archived_messages (
                    message_id, guild_id, channel_id, channel_name,
                    author_id, author_name, author_display_name, is_bot,
                    content, attachments_json, stickers_json, embeds_summary,
                    reply_to_id, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(message_id) DO UPDATE SET
                    content = excluded.content,
                    attachments_json = excluded.attachments_json,
                    stickers_json = excluded.stickers_json,
                    embeds_summary = excluded.embeds_summary,
                    channel_name = excluded.channel_name
                """,
                (
                    mid,
                    gid,
                    cid,
                    safe_ch_name,
                    int(author_id or 0),
                    str(author_name or "")[:100],
                    str(author_display_name or author_name or "알 수 없음")[:100],
                    1 if is_bot else 0,
                    safe_content,
                    att_json,
                    stk_json,
                    safe_embeds,
                    int(reply_to_id) if reply_to_id else None,
                    ts,
                ),
            )
            conn.execute("COMMIT;")
        except Exception:
            try:
                conn.execute("ROLLBACK;")
            except Exception:
                pass
            raise
        finally:
            conn.close()

        cnt = _insert_counts.get(gid, 0) + 1
        if cnt >= _PRUNE_INTERVAL_INSERTS:
            _insert_counts[gid] = 0
            should_prune = True
        else:
            _insert_counts[gid] = cnt

    if should_prune:
        prune_guild_archive(
            gid,
            retention_days=retention_days,
            max_messages=max_messages,
            db_path=db_path,
        )


def mark_message_edited(
    message_id: int,
    new_content: str,
    *,
    edited_at: Optional[int] = None,
    attachments: Optional[Iterable[str]] = None,
    embeds_summary: Optional[str] = None,
    db_path: Optional[str] = None,
) -> bool:
    if not message_id:
        return False
    ts = int(edited_at if edited_at is not None else time.time())
    safe_content = core.redact_secrets(str(new_content or ""))[:4000]
    with _ARCHIVE_LOCK:
        conn = _open_ready_conn(db_path)
        try:
            sets = ["content = ?", "edited_at = ?"]
            params: list[Any] = [safe_content, ts]
            if attachments is not None:
                sets.append("attachments_json = ?")
                params.append(_to_json_list(attachments))
            if embeds_summary is not None:
                sets.append("embeds_summary = ?")
                params.append(core.redact_secrets(str(embeds_summary))[:1000])
            params.append(int(message_id))
            cur = conn.execute(
                f"UPDATE archived_messages SET {', '.join(sets)} WHERE message_id = ?",
                tuple(params),
            )
            return cur.rowcount > 0
        finally:
            conn.close()


def mark_messages_deleted(
    message_ids: Iterable[int],
    *,
    deleted_at: Optional[int] = None,
    db_path: Optional[str] = None,
) -> int:
    ids = [int(mid) for mid in message_ids if mid]
    if not ids:
        return 0
    ts = int(deleted_at if deleted_at is not None else time.time())
    with _ARCHIVE_LOCK:
        conn = _open_ready_conn(db_path)
        try:
            total_updated = 0
            conn.execute("BEGIN IMMEDIATE;")
            for offset in range(0, len(ids), 500):
                batch = ids[offset : offset + 500]
                placeholders = ",".join("?" for _ in batch)
                cur = conn.execute(
                    f"UPDATE archived_messages SET is_deleted = 1, deleted_at = ? WHERE message_id IN ({placeholders})",
                    (ts, *batch),
                )
                total_updated += max(0, cur.rowcount)
            conn.execute("COMMIT;")
            return total_updated
        except Exception:
            try:
                conn.execute("ROLLBACK;")
            except Exception:
                pass
            raise
        finally:
            conn.close()


def mark_channel_deleted(
    guild_id: int,
    channel_id: int,
    *,
    channel_name: Optional[str] = None,
    deleted_at: Optional[int] = None,
    db_path: Optional[str] = None,
) -> bool:
    if not guild_id or not channel_id:
        return False
    ts = int(deleted_at if deleted_at is not None else time.time())
    with _ARCHIVE_LOCK:
        conn = _open_ready_conn(db_path)
        try:
            if channel_name:
                cur = conn.execute(
                    """
                    UPDATE archived_channels
                    SET is_deleted = 1, deleted_at = ?, channel_name = ?
                    WHERE guild_id = ? AND channel_id = ?
                    """,
                    (ts, str(channel_name)[:120], int(guild_id), int(channel_id)),
                )
            else:
                cur = conn.execute(
                    """
                    UPDATE archived_channels
                    SET is_deleted = 1, deleted_at = ?
                    WHERE guild_id = ? AND channel_id = ?
                    """,
                    (ts, int(guild_id), int(channel_id)),
                )
            return cur.rowcount > 0
        finally:
            conn.close()


def _row_to_msg_dict(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "message_id": int(row["message_id"]),
        "guild_id": int(row["guild_id"]),
        "channel_id": int(row["channel_id"]),
        "channel_name": str(row["channel_name"] or ""),
        "author_id": int(row["author_id"]),
        "author_name": str(row["author_name"] or ""),
        "author_display_name": str(row["author_display_name"] or row["author_name"] or "알 수 없음"),
        "is_bot": bool(row["is_bot"]),
        "content": str(row["content"] or ""),
        "attachments": _from_json_list(row["attachments_json"]),
        "stickers": _from_json_list(row["stickers_json"]),
        "embeds_summary": str(row["embeds_summary"] or ""),
        "reply_to_id": int(row["reply_to_id"]) if row["reply_to_id"] else None,
        "created_at": int(row["created_at"]),
        "edited_at": int(row["edited_at"]) if row["edited_at"] else None,
        "is_deleted": bool(row["is_deleted"]),
        "deleted_at": int(row["deleted_at"]) if row["deleted_at"] else None,
    }


def _audit_snap_row_to_dict(row: sqlite3.Row) -> dict[str, Any]:
    author_id = int(row["author_id"] or 0)
    author_name = str(row["author_name"] or "알 수 없음")
    author_disp = str(row["author_display_name"] or author_name or "알 수 없음")
    author_mention = str(row["author_mention"] or (f"<@{author_id}>" if author_id else author_disp))
    return {
        "id": int(row["message_id"]),
        "guild_id": int(row["guild_id"]),
        "channel_id": int(row["channel_id"]),
        "author_id": author_id or None,
        "author_name": author_name,
        "author_display_name": author_disp,
        "author_mention": author_mention,
        "author_avatar": row["author_avatar"] or None,
        "is_bot": bool(row["is_bot"]),
        "content": str(row["content"] or ""),
        "att_str": str(row["att_str"] or ""),
        "img_url": row["img_url"] or None,
        "stickers": _from_json_list(row["stickers_json"]),
        "embeds_summary": _from_json_list(row["embeds_summary_json"]),
        "poll_question": row["poll_question"] or None,
        "ref_message_id": int(row["ref_message_id"]) if row["ref_message_id"] else None,
        "pinned": bool(row["pinned"]),
        "created_unix": int(row["created_unix"]) if row["created_unix"] else None,
        "created_hms": str(row["created_hms"] or ""),
    }


def _archived_row_to_audit_snap(row: sqlite3.Row) -> dict[str, Any]:
    author_id = int(row["author_id"] or 0)
    author_name = str(row["author_name"] or "알 수 없음")
    author_disp = str(row["author_display_name"] or author_name or "알 수 없음")
    atts = _from_json_list(row["attachments_json"])
    att_str = "\n".join(f"• {a}" for a in atts[:10]) if atts else ""
    emb_s = str(row["embeds_summary"] or "").strip()
    created_ts = int(row["created_at"]) if row["created_at"] else None
    created_hms = ""
    if created_ts:
        try:
            created_hms = datetime.datetime.fromtimestamp(created_ts, tz=core.KST).strftime("%H:%M:%S")
        except Exception:
            created_hms = ""
    return {
        "id": int(row["message_id"]),
        "guild_id": int(row["guild_id"]),
        "channel_id": int(row["channel_id"]),
        "author_id": author_id or None,
        "author_name": author_name,
        "author_display_name": author_disp,
        "author_mention": f"<@{author_id}>" if author_id else author_disp,
        "author_avatar": None,
        "is_bot": bool(row["is_bot"]),
        "content": str(row["content"] or ""),
        "att_str": att_str,
        "img_url": None,
        "stickers": [f"`{s}`" for s in _from_json_list(row["stickers_json"])],
        "embeds_summary": [emb_s] if emb_s else [],
        "poll_question": None,
        "ref_message_id": int(row["reply_to_id"]) if row["reply_to_id"] else None,
        "pinned": False,
        "created_unix": created_ts,
        "created_hms": created_hms,
    }


def upsert_audit_snapshot(
    snap: dict[str, Any],
    *,
    retention_days: int = DEFAULT_AUDIT_SNAPSHOT_RETENTION_DAYS,
    max_messages: int = DEFAULT_AUDIT_SNAPSHOT_MAX_PER_GUILD,
    db_path: Optional[str] = None,
) -> None:
    """감사로그 복원 전용 메시지 스냅샷을 SQLite에 영구 보관합니다 (봇 재시작·장시간 경과 대응)."""
    if not isinstance(snap, dict):
        return
    mid = int(snap.get("id") or 0)
    gid = int(snap.get("guild_id") or 0)
    cid = int(snap.get("channel_id") or 0)
    if not (mid and gid and cid):
        return
    now_ts = int(time.time())
    safe_content = core.redact_secrets(str(snap.get("content") or ""))[:4000]
    safe_att = core.redact_secrets(str(snap.get("att_str") or ""))[:2000]
    stickers_json = _to_json_list(snap.get("stickers") or [])
    embeds_json = _to_json_list(snap.get("embeds_summary") or [])

    should_prune = False
    with _ARCHIVE_LOCK:
        conn = _open_ready_conn(db_path)
        try:
            conn.execute(
                """
                INSERT INTO audit_message_snapshots (
                    message_id, guild_id, channel_id,
                    author_id, author_name, author_display_name, author_mention, author_avatar,
                    is_bot, content, att_str, img_url,
                    stickers_json, embeds_summary_json, poll_question, ref_message_id,
                    pinned, created_unix, created_hms, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(message_id) DO UPDATE SET
                    author_display_name = CASE WHEN excluded.author_display_name != '' THEN excluded.author_display_name ELSE audit_message_snapshots.author_display_name END,
                    author_avatar = COALESCE(excluded.author_avatar, audit_message_snapshots.author_avatar),
                    content = excluded.content,
                    att_str = excluded.att_str,
                    img_url = excluded.img_url,
                    stickers_json = excluded.stickers_json,
                    embeds_summary_json = excluded.embeds_summary_json,
                    poll_question = COALESCE(excluded.poll_question, audit_message_snapshots.poll_question),
                    pinned = excluded.pinned,
                    updated_at = excluded.updated_at
                """,
                (
                    mid,
                    gid,
                    cid,
                    int(snap.get("author_id") or 0),
                    str(snap.get("author_name") or "")[:100],
                    str(snap.get("author_display_name") or snap.get("author_name") or "알 수 없음")[:100],
                    str(snap.get("author_mention") or "")[:64],
                    str(snap.get("author_avatar") or "")[:500] or None,
                    1 if snap.get("is_bot") else 0,
                    safe_content,
                    safe_att,
                    str(snap.get("img_url") or "")[:500] or None,
                    stickers_json,
                    embeds_json,
                    str(snap.get("poll_question") or "")[:300] or None,
                    int(snap["ref_message_id"]) if snap.get("ref_message_id") else None,
                    1 if snap.get("pinned") else 0,
                    int(snap["created_unix"]) if snap.get("created_unix") else None,
                    str(snap.get("created_hms") or "")[:16],
                    now_ts,
                ),
            )
        finally:
            conn.close()

        cnt = _audit_snap_insert_counts.get(gid, 0) + 1
        if cnt >= _PRUNE_INTERVAL_INSERTS:
            _audit_snap_insert_counts[gid] = 0
            should_prune = True
        else:
            _audit_snap_insert_counts[gid] = cnt

    if should_prune:
        prune_audit_snapshots(
            gid,
            retention_days=retention_days,
            max_messages=max_messages,
            db_path=db_path,
        )


def get_audit_snapshot(
    message_id: int,
    *,
    db_path: Optional[str] = None,
) -> Optional[dict[str, Any]]:
    """단일 메시지 스냅샷을 audit_message_snapshots -> archived_messages 순으로 조회합니다."""
    if not message_id:
        return None
    mid = int(message_id)
    with _ARCHIVE_LOCK:
        conn = _open_ready_conn(db_path)
        try:
            row = conn.execute(
                "SELECT * FROM audit_message_snapshots WHERE message_id = ?",
                (mid,),
            ).fetchone()
            if row is not None:
                return _audit_snap_row_to_dict(row)
            arch_row = conn.execute(
                "SELECT * FROM archived_messages WHERE message_id = ?",
                (mid,),
            ).fetchone()
            if arch_row is not None:
                return _archived_row_to_audit_snap(arch_row)
            return None
        finally:
            conn.close()


def get_audit_snapshots_bulk(
    message_ids: Iterable[int],
    *,
    db_path: Optional[str] = None,
) -> dict[int, dict[str, Any]]:
    """여러 메시지 ID의 스냅샷을 일괄 조회합니다 (대량 삭제 복원용)."""
    ids = [int(m) for m in message_ids if m]
    if not ids:
        return {}
    result: dict[int, dict[str, Any]] = {}
    with _ARCHIVE_LOCK:
        conn = _open_ready_conn(db_path)
        try:
            for offset in range(0, len(ids), 500):
                batch = ids[offset : offset + 500]
                ph = ",".join("?" for _ in batch)
                for row in conn.execute(
                    f"SELECT * FROM audit_message_snapshots WHERE message_id IN ({ph})",
                    tuple(batch),
                ).fetchall():
                    d = _audit_snap_row_to_dict(row)
                    result[d["id"]] = d
            missing = [m for m in ids if m not in result]
            for offset in range(0, len(missing), 500):
                batch = missing[offset : offset + 500]
                ph = ",".join("?" for _ in batch)
                for row in conn.execute(
                    f"SELECT * FROM archived_messages WHERE message_id IN ({ph})",
                    tuple(batch),
                ).fetchall():
                    d = _archived_row_to_audit_snap(row)
                    result[d["id"]] = d
            return result
        finally:
            conn.close()


def update_audit_snapshot_content(
    message_id: int,
    *,
    content: Optional[str] = None,
    att_str: Optional[str] = None,
    img_url: Optional[str] = None,
    pinned: Optional[bool] = None,
    db_path: Optional[str] = None,
) -> bool:
    """수정·고정 이벤트 발생 시 영구 스냅샷의 최신 본문/첨부/고정 상태를 갱신합니다."""
    if not message_id:
        return False
    sets = ["updated_at = ?"]
    params: list[Any] = [int(time.time())]
    if content is not None:
        sets.append("content = ?")
        params.append(core.redact_secrets(str(content))[:4000])
    if att_str is not None:
        sets.append("att_str = ?")
        params.append(core.redact_secrets(str(att_str))[:2000])
    if img_url is not None:
        sets.append("img_url = ?")
        params.append(str(img_url)[:500] or None)
    if pinned is not None:
        sets.append("pinned = ?")
        params.append(1 if pinned else 0)
    params.append(int(message_id))
    with _ARCHIVE_LOCK:
        conn = _open_ready_conn(db_path)
        try:
            cur = conn.execute(
                f"UPDATE audit_message_snapshots SET {', '.join(sets)} WHERE message_id = ?",
                tuple(params),
            )
            return cur.rowcount > 0
        finally:
            conn.close()


def delete_audit_snapshots(
    message_ids: Iterable[int],
    *,
    db_path: Optional[str] = None,
) -> int:
    """삭제가 처리된 메시지의 임시 감사 스냅샷을 정리합니다."""
    ids = [int(m) for m in message_ids if m]
    if not ids:
        return 0
    with _ARCHIVE_LOCK:
        conn = _open_ready_conn(db_path)
        try:
            deleted = 0
            conn.execute("BEGIN IMMEDIATE;")
            for offset in range(0, len(ids), 500):
                batch = ids[offset : offset + 500]
                ph = ",".join("?" for _ in batch)
                cur = conn.execute(
                    f"DELETE FROM audit_message_snapshots WHERE message_id IN ({ph})",
                    tuple(batch),
                )
                deleted += max(0, cur.rowcount)
            conn.execute("COMMIT;")
            return deleted
        except Exception:
            try:
                conn.execute("ROLLBACK;")
            except Exception:
                pass
            raise
        finally:
            conn.close()


def prune_audit_snapshots(
    guild_id: int,
    *,
    retention_days: int = DEFAULT_AUDIT_SNAPSHOT_RETENTION_DAYS,
    max_messages: int = DEFAULT_AUDIT_SNAPSHOT_MAX_PER_GUILD,
    db_path: Optional[str] = None,
) -> int:
    """보존 기간 만료 및 서버당 상한 초과 감사 스냅샷을 정리합니다."""
    if not guild_id:
        return 0
    gid = int(guild_id)
    days = _clamp_int(retention_days, DEFAULT_AUDIT_SNAPSHOT_RETENTION_DAYS, 1, 90)
    cap = _clamp_int(max_messages, DEFAULT_AUDIT_SNAPSHOT_MAX_PER_GUILD, 1, 200000)
    cutoff = int(time.time()) - days * 86400
    deleted = 0
    with _ARCHIVE_LOCK:
        conn = _open_ready_conn(db_path)
        try:
            conn.execute("BEGIN IMMEDIATE;")
            cur1 = conn.execute(
                "DELETE FROM audit_message_snapshots WHERE guild_id = ? AND updated_at < ?",
                (gid, cutoff),
            )
            deleted += max(0, cur1.rowcount)
            row = conn.execute(
                "SELECT COUNT(*) AS cnt FROM audit_message_snapshots WHERE guild_id = ?",
                (gid,),
            ).fetchone()
            total = int(row["cnt"]) if row else 0
            if total > cap:
                excess = total - cap
                cur2 = conn.execute(
                    """
                    DELETE FROM audit_message_snapshots
                    WHERE message_id IN (
                        SELECT message_id FROM audit_message_snapshots
                        WHERE guild_id = ?
                        ORDER BY updated_at ASC, message_id ASC
                        LIMIT ?
                    )
                    """,
                    (gid, excess),
                )
                deleted += max(0, cur2.rowcount)
            conn.execute("COMMIT;")
            return deleted
        except Exception:
            try:
                conn.execute("ROLLBACK;")
            except Exception:
                pass
            raise
        finally:
            conn.close()


def list_archived_channels(
    guild_id: int,
    *,
    deleted_only: bool = False,
    limit: int = 50,
    db_path: Optional[str] = None,
) -> list[dict[str, Any]]:
    if not guild_id:
        return []
    safe_limit = max(1, min(200, int(limit or 50)))
    with _ARCHIVE_LOCK:
        conn = _open_ready_conn(db_path)
        try:
            where_del = "AND c.is_deleted = 1" if deleted_only else ""
            rows = conn.execute(
                f"""
                SELECT
                    c.channel_id,
                    c.channel_name,
                    c.parent_id,
                    c.is_deleted,
                    c.deleted_at,
                    c.last_message_at,
                    COUNT(m.message_id) AS message_count,
                    MIN(m.created_at) AS first_at,
                    MAX(m.created_at) AS newest_at
                FROM archived_channels c
                LEFT JOIN archived_messages m
                    ON c.guild_id = m.guild_id AND c.channel_id = m.channel_id
                WHERE c.guild_id = ? {where_del}
                GROUP BY c.guild_id, c.channel_id
                ORDER BY COALESCE(MAX(m.created_at), c.last_message_at, 0) DESC
                LIMIT ?
                """,
                (int(guild_id), safe_limit),
            ).fetchall()
            return [
                {
                    "channel_id": int(r["channel_id"]),
                    "channel_name": str(r["channel_name"] or f"channel-{r['channel_id']}"),
                    "parent_id": int(r["parent_id"]) if r["parent_id"] else None,
                    "is_deleted": bool(r["is_deleted"]),
                    "deleted_at": int(r["deleted_at"]) if r["deleted_at"] else None,
                    "last_message_at": int(r["newest_at"] or r["last_message_at"] or 0) or None,
                    "first_at": int(r["first_at"]) if r["first_at"] else None,
                    "message_count": int(r["message_count"] or 0),
                }
                for r in rows
            ]
        finally:
            conn.close()


def query_archived_messages(
    guild_id: int,
    channel_id: int,
    *,
    limit: int = 2000,
    since_ts: Optional[int] = None,
    until_ts: Optional[int] = None,
    author_id: Optional[int] = None,
    keyword: Optional[str] = None,
    include_deleted: bool = True,
    db_path: Optional[str] = None,
) -> list[dict[str, Any]]:
    """최신순 limit건을 추출한 뒤 시간 오름차순(대화 순서)으로 정렬해 반환합니다."""
    if not guild_id or not channel_id:
        return []
    safe_limit = max(1, min(10000, int(limit or 2000)))
    clauses = ["guild_id = ?", "channel_id = ?"]
    params: list[Any] = [int(guild_id), int(channel_id)]
    if since_ts is not None:
        clauses.append("created_at >= ?")
        params.append(int(since_ts))
    if until_ts is not None:
        clauses.append("created_at <= ?")
        params.append(int(until_ts))
    if author_id is not None:
        clauses.append("author_id = ?")
        params.append(int(author_id))
    if not include_deleted:
        clauses.append("is_deleted = 0")
    kw = (keyword or "").strip().lower()
    if kw:
        esc_kw = kw.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        clauses.append("(LOWER(content) LIKE ? ESCAPE '\\' OR LOWER(embeds_summary) LIKE ? ESCAPE '\\' OR LOWER(attachments_json) LIKE ? ESCAPE '\\')")
        like_kw = f"%{esc_kw}%"
        params.extend([like_kw, like_kw, like_kw])
    params.append(safe_limit)

    with _ARCHIVE_LOCK:
        conn = _open_ready_conn(db_path)
        try:
            rows = conn.execute(
                f"""
                SELECT * FROM (
                    SELECT * FROM archived_messages
                    WHERE {' AND '.join(clauses)}
                    ORDER BY created_at DESC, message_id DESC
                    LIMIT ?
                ) sub
                ORDER BY created_at ASC, message_id ASC
                """,
                tuple(params),
            ).fetchall()
            return [_row_to_msg_dict(r) for r in rows]
        finally:
            conn.close()


def get_guild_archive_stats(guild_id: int, *, db_path: Optional[str] = None) -> dict[str, Any]:
    if not guild_id:
        return {"total_messages": 0, "total_channels": 0, "deleted_channels": 0, "oldest_at": None, "newest_at": None}
    with _ARCHIVE_LOCK:
        conn = _open_ready_conn(db_path)
        try:
            row_m = conn.execute(
                "SELECT COUNT(*) AS cnt, MIN(created_at) AS oldest_at, MAX(created_at) AS newest_at FROM archived_messages WHERE guild_id = ?",
                (int(guild_id),),
            ).fetchone()
            row_c = conn.execute(
                "SELECT COUNT(*) AS cnt, SUM(CASE WHEN is_deleted = 1 THEN 1 ELSE 0 END) AS del_cnt FROM archived_channels WHERE guild_id = ?",
                (int(guild_id),),
            ).fetchone()
            return {
                "total_messages": int(row_m["cnt"] or 0) if row_m else 0,
                "total_channels": int(row_c["cnt"] or 0) if row_c else 0,
                "deleted_channels": int(row_c["del_cnt"] or 0) if row_c else 0,
                "oldest_at": int(row_m["oldest_at"]) if row_m and row_m["oldest_at"] else None,
                "newest_at": int(row_m["newest_at"]) if row_m and row_m["newest_at"] else None,
            }
        finally:
            conn.close()


def prune_guild_archive(
    guild_id: int,
    *,
    retention_days: int = DEFAULT_RETENTION_DAYS,
    max_messages: int = DEFAULT_MAX_MESSAGES_PER_GUILD,
    db_path: Optional[str] = None,
) -> int:
    if not guild_id:
        return 0
    gid = int(guild_id)
    keep_days = _clamp_int(retention_days, DEFAULT_RETENTION_DAYS, MIN_RETENTION_DAYS, MAX_RETENTION_DAYS)
    cap = _clamp_int(max_messages, DEFAULT_MAX_MESSAGES_PER_GUILD, MIN_MAX_MESSAGES_PER_GUILD, MAX_MAX_MESSAGES_PER_GUILD)
    cutoff_ts = int(time.time()) - keep_days * 86400
    removed = 0
    with _ARCHIVE_LOCK:
        conn = _open_ready_conn(db_path)
        try:
            conn.execute("BEGIN IMMEDIATE;")
            cur1 = conn.execute(
                "DELETE FROM archived_messages WHERE guild_id = ? AND created_at < ?",
                (gid, cutoff_ts),
            )
            removed += cur1.rowcount
            cur2 = conn.execute(
                """
                DELETE FROM archived_messages
                WHERE guild_id = ? AND message_id NOT IN (
                    SELECT message_id FROM archived_messages
                    WHERE guild_id = ?
                    ORDER BY created_at DESC, message_id DESC
                    LIMIT ?
                )
                """,
                (gid, gid, cap),
            )
            removed += cur2.rowcount
            conn.execute(
                """
                DELETE FROM archived_channels
                WHERE guild_id = ? AND is_deleted = 1 AND channel_id NOT IN (
                    SELECT DISTINCT channel_id FROM archived_messages WHERE guild_id = ?
                )
                """,
                (gid, gid),
            )
            conn.execute("COMMIT;")
            return removed
        except Exception:
            try:
                conn.execute("ROLLBACK;")
            except Exception:
                pass
            raise
        finally:
            conn.close()


def purge_guild_archive(guild_id: int, *, db_path: Optional[str] = None) -> int:
    """서버 데이터 영구 파기(/서버데이터삭제 또는 관리자 기록 비우기) 시 해당 서버 아카이브를 모두 삭제합니다."""
    if not guild_id or int(guild_id) < 0:
        return 0
    gid = int(guild_id)
    with _ARCHIVE_LOCK:
        conn = _open_ready_conn(db_path)
        try:
            conn.execute("BEGIN IMMEDIATE;")
            cur = conn.execute("DELETE FROM archived_messages WHERE guild_id = ?", (gid,))
            conn.execute("DELETE FROM archived_channels WHERE guild_id = ?", (gid,))
            conn.execute("COMMIT;")
            _insert_counts.pop(gid, None)
            return cur.rowcount
        except Exception:
            try:
                conn.execute("ROLLBACK;")
            except Exception:
                pass
            raise
        finally:
            conn.close()


def purge_user_archive(user_id: int, *, db_path: Optional[str] = None) -> int:
    """개인정보 영구 파기(/데이터삭제) 시 해당 유저가 작성한 아카이브 메시지를 모두 삭제합니다."""
    if not user_id or int(user_id) < 0:
        return 0
    with _ARCHIVE_LOCK:
        conn = _open_ready_conn(db_path)
        try:
            cur = conn.execute("DELETE FROM archived_messages WHERE author_id = ?", (int(user_id),))
            return cur.rowcount
        finally:
            conn.close()


# ==========================================
# 📄 대화록(.txt / .json) 포맷터
# ==========================================
def _fmt_kst(ts: Optional[int]) -> str:
    if not ts:
        return "시각 미상"
    try:
        return datetime.datetime.fromtimestamp(int(ts), tz=core.KST).strftime("%Y-%m-%d %H:%M:%S")
    except Exception:
        return str(ts)


def _truncate_utf8(raw_bytes: bytes, limit_bytes: int = MAX_EXPORT_BYTES, suffix: str = "\n\n... [용량 상한(15MB) 초과로 이후 내역이 생략되었습니다] ...\n") -> bytes:
    if limit_bytes <= 0:
        return b""
    if len(raw_bytes) <= limit_bytes:
        return raw_bytes
    suf_b = suffix.encode("utf-8")
    if limit_bytes <= len(suf_b):
        return raw_bytes[:limit_bytes].decode("utf-8", errors="ignore").encode("utf-8")
    keep = limit_bytes - len(suf_b)
    cut = raw_bytes[:keep].decode("utf-8", errors="ignore").encode("utf-8")
    return cut + suf_b


def _truncate_json_list_payload(payload: dict[str, Any], list_key: str, max_bytes: int = MAX_EXPORT_BYTES) -> bytes:
    """JSON 내보내기 페이로드가 max_bytes를 초과하면 list_key 항목을 뒤에서부터 안전하게 잘라 유효한 JSON을 유지합니다."""
    limit = max(4096, int(max_bytes or MAX_EXPORT_BYTES))
    raw = json.dumps(payload, ensure_ascii=False, indent=2).encode("utf-8")
    if len(raw) <= limit:
        return raw
    items = payload.get(list_key)
    if not isinstance(items, list) or not items:
        return json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    compact = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    if len(compact) <= limit:
        return compact
    lo, hi = 0, len(items)
    best_bytes = b""
    while lo <= hi:
        mid = (lo + hi) // 2
        trial = dict(payload)
        trial[list_key] = items[:mid]
        trial["truncated"] = True
        trial["truncated_dropped_count"] = len(items) - mid
        if "message_count" in trial:
            trial["message_count"] = mid
        if "matched_count" in trial:
            trial["matched_count"] = mid
        encoded = json.dumps(trial, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        if len(encoded) <= limit:
            best_bytes = encoded
            lo = mid + 1
        else:
            hi = mid - 1
    if best_bytes:
        return best_bytes
    fallback = dict(payload)
    fallback[list_key] = []
    fallback["truncated"] = True
    fallback["truncated_dropped_count"] = len(items)
    if "message_count" in fallback:
        fallback["message_count"] = 0
    if "matched_count" in fallback:
        fallback["matched_count"] = 0
    return json.dumps(fallback, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def format_transcript_txt(
    guild_name: str,
    channel_name: str,
    channel_id: int,
    messages: list[dict[str, Any]],
    *,
    source_label: str = "채팅 아카이브",
    is_deleted_channel: bool = False,
    extra_header_lines: Optional[list[str]] = None,
    max_bytes: int = MAX_EXPORT_BYTES,
) -> bytes:
    now_str = datetime.datetime.now(core.KST).strftime("%Y-%m-%d %H:%M:%S KST")
    ch_state = " (삭제된 채널)" if is_deleted_channel else ""
    lines: list[str] = [
        f"=== [{guild_name}] #{channel_name}{ch_state} 채팅 내역 대화록 ===",
        f"채널 ID: {channel_id}",
        f"수집 출처: {source_label}",
        f"추출 시각: {now_str}",
        f"총 메시지 수: {len(messages):,}건",
    ]
    if extra_header_lines:
        lines.extend(extra_header_lines)
    lines.append("=" * 60)
    lines.append("")

    for m in messages:
        ts_str = _fmt_kst(m.get("created_at"))
        disp = m.get("author_display_name") or m.get("author_name") or "알 수 없음"
        aid = m.get("author_id") or 0
        tags: list[str] = []
        if m.get("is_bot"):
            tags.append("봇")
        if m.get("edited_at"):
            tags.append("수정됨")
        if m.get("is_deleted"):
            tags.append("삭제됨")
        tag_str = f" [{' · '.join(tags)}]" if tags else ""
        reply_id = m.get("reply_to_id")
        reply_str = f" (↩ 답장 대상 ID: {reply_id})" if reply_id else ""
        header = f"[{ts_str}] {disp} (ID: {aid}){tag_str}{reply_str}"
        lines.append(header)

        body = (m.get("content") or "").strip()
        if body:
            for b_line in body.splitlines():
                lines.append(f"  {b_line}")
        atts = m.get("attachments") or []
        if atts:
            lines.append(f"  [첨부파일] {', '.join(str(a) for a in atts)}")
        stks = m.get("stickers") or []
        if stks:
            lines.append(f"  [스티커] {', '.join(str(s) for s in stks)}")
        emb_s = (m.get("embeds_summary") or "").strip()
        if emb_s:
            lines.append(f"  [임베드] {emb_s}")
        if not (body or atts or stks or emb_s):
            lines.append("  (내용 없음)")
        lines.append("")

    text = core.redact_secrets("\n".join(lines))
    return _truncate_utf8(text.encode("utf-8"), limit_bytes=max_bytes)


def format_transcript_json(
    guild_name: str,
    channel_name: str,
    channel_id: int,
    messages: list[dict[str, Any]],
    *,
    source_label: str = "채팅 아카이브",
    is_deleted_channel: bool = False,
    max_bytes: int = MAX_EXPORT_BYTES,
) -> bytes:
    payload = {
        "guild_name": guild_name,
        "channel_name": channel_name,
        "channel_id": str(channel_id),
        "is_deleted_channel": bool(is_deleted_channel),
        "source": source_label,
        "exported_at_kst": datetime.datetime.now(core.KST).strftime("%Y-%m-%d %H:%M:%S KST"),
        "message_count": len(messages),
        "messages": [
            {
                "message_id": str(m.get("message_id", "")),
                "created_at": m.get("created_at"),
                "created_at_kst": _fmt_kst(m.get("created_at")),
                "edited_at": m.get("edited_at"),
                "is_deleted": bool(m.get("is_deleted", False)),
                "deleted_at": m.get("deleted_at"),
                "author_id": str(m.get("author_id", "")),
                "author_name": m.get("author_name", ""),
                "author_display_name": m.get("author_display_name", ""),
                "is_bot": bool(m.get("is_bot", False)),
                "reply_to_id": str(m["reply_to_id"]) if m.get("reply_to_id") else None,
                "content": core.redact_secrets(str(m.get("content") or "")),
                "attachments": [core.redact_secrets(str(a)) for a in (m.get("attachments") or [])],
                "stickers": list(m.get("stickers") or []),
                "embeds_summary": core.redact_secrets(str(m.get("embeds_summary") or "")),
            }
            for m in messages
        ],
    }
    return _truncate_json_list_payload(payload, "messages", max_bytes=max_bytes)


# ==========================================
# 🔎 기존 감사로그 채널 역추출 파서 (V1 Embed + V2 TextDisplay 모두 지원)
# ==========================================
def _walk_v2_component_texts(nodes: Any) -> list[str]:
    out: list[str] = []
    if not nodes:
        return out
    for node in nodes:
        if isinstance(node, dict):
            ntype = node.get("type")
            if ntype == 10 and node.get("content"):
                out.append(str(node["content"]))
            elif ntype == 24:
                if node.get("summary"):
                    out.append(str(node["summary"]))
                if isinstance(node.get("items"), list):
                    for it in node["items"]:
                        if isinstance(it, dict):
                            if it.get("label"):
                                out.append(str(it["label"]))
                            if isinstance(it.get("components"), list):
                                out.extend(_walk_v2_component_texts(it["components"]))
            if isinstance(node.get("components"), list):
                out.extend(_walk_v2_component_texts(node["components"]))
            if isinstance(node.get("accessory"), dict):
                out.extend(_walk_v2_component_texts([node["accessory"]]))
            if isinstance(node.get("children"), list):
                out.extend(_walk_v2_component_texts(node["children"]))
        else:
            # discord.ui / discord.components 객체 지원
            raw_d = getattr(node, "_raw_data", None)
            if isinstance(raw_d, dict) and raw_d.get("type") == 24:
                out.extend(_walk_v2_component_texts([raw_d]))
                continue
            c_txt = getattr(node, "content", None)
            if isinstance(c_txt, str) and c_txt.strip():
                out.append(c_txt)
            summary = getattr(node, "summary", None)
            if isinstance(summary, str) and summary.strip():
                out.append(summary)
            items = getattr(node, "items", None)
            if isinstance(items, (list, tuple)):
                for it in items:
                    if isinstance(it, dict):
                        if it.get("label"):
                            out.append(str(it["label"]))
                        if isinstance(it.get("components"), list):
                            out.extend(_walk_v2_component_texts(it["components"]))
                    else:
                        lbl = getattr(it, "label", None)
                        if isinstance(lbl, str) and lbl.strip():
                            out.append(lbl)
                        sub_c = getattr(it, "components", None) or getattr(it, "children", None)
                        if sub_c:
                            out.extend(_walk_v2_component_texts(sub_c))
            children = getattr(node, "children", None) or getattr(node, "components", None)
            if children:
                out.extend(_walk_v2_component_texts(children))
            acc = getattr(node, "accessory", None)
            if acc is not None:
                out.extend(_walk_v2_component_texts([acc]))
    return out


def extract_text_from_discord_message(msg: Any) -> str:
    """V1 content/Embed 및 Components V2 TextDisplay 메시지에서 평문 텍스트를 통합 추출합니다."""
    parts: list[str] = []
    content = getattr(msg, "content", None)
    if isinstance(content, str) and content.strip():
        parts.append(content.strip())
    for emb in getattr(msg, "embeds", None) or []:
        if getattr(emb, "title", None):
            parts.append(str(emb.title))
        if getattr(emb, "description", None):
            parts.append(str(emb.description))
        for field in getattr(emb, "fields", None) or []:
            fn = getattr(field, "name", "") or ""
            fv = getattr(field, "value", "") or ""
            if fn or fv:
                parts.append(f"{fn}: {fv}".strip(": "))
        footer = getattr(emb, "footer", None)
        ftxt = getattr(footer, "text", None) if footer else None
        if ftxt:
            parts.append(str(ftxt))
    comps = getattr(msg, "components", None) or []
    if comps:
        parts.extend(_walk_v2_component_texts(comps))
    return "\n".join(p for p in parts if p).strip()


def extract_audit_log_entries_for_channel(
    log_messages: Iterable[Any],
    target_channel_id: int,
    *,
    target_channel_name: str = "",
    attachment_texts: Optional[dict[int, list[tuple[str, str]]]] = None,
) -> list[dict[str, Any]]:
    """이미 감사로그 채널에 올라온 V1/V2 로그 중 특정 채널(삭제된 채널 ID 포함) 기록만 역추출합니다."""
    cid = int(target_channel_id or 0)
    clean_name = (target_channel_name or "").strip().lstrip("#").lower()
    if not cid and not clean_name:
        return []

    id_patterns: list[re.Pattern[str]] = []
    if cid:
        id_patterns = [
            re.compile(rf"<#{cid}>"),
            re.compile(rf"ID:\s*`?{cid}`?"),
            re.compile(rf"(?:채널|channel)[^\n]{{0,30}}\b{cid}\b", re.IGNORECASE),
            re.compile(rf"\b{cid}\b"),
        ]
    name_pat = re.compile(rf"#{re.escape(clean_name)}(?![\w-])", re.IGNORECASE) if clean_name else None

    entries: list[dict[str, Any]] = []
    for msg in log_messages:
        mid = int(getattr(msg, "id", 0) or 0)
        text = extract_text_from_discord_message(msg)
        att_list = (attachment_texts or {}).get(mid, [])
        att_blob = "\n".join(body for _fn, body in att_list if body)
        haystack = f"{text}\n{att_blob}" if att_blob else text
        if not haystack.strip():
            continue

        matched = False
        if cid:
            if any(pat.search(haystack) for pat in id_patterns[:3]):
                matched = True
            elif id_patterns[3].search(haystack):
                matched = True
        if not matched and name_pat is not None and name_pat.search(haystack):
            matched = True
        if not matched:
            continue

        created_at = getattr(msg, "created_at", None)
        ts = int(created_at.timestamp()) if created_at and hasattr(created_at, "timestamp") else int(time.time())
        first_line = next((ln.strip().lstrip("#").strip() for ln in text.splitlines() if ln.strip()), "감사로그 항목")
        entries.append(
            {
                "log_message_id": mid,
                "created_at": ts,
                "created_at_kst": _fmt_kst(ts),
                "title": first_line[:120],
                "text": core.redact_secrets(text),
                "jump_url": str(getattr(msg, "jump_url", "") or ""),
                "attachments": [
                    {"filename": fn, "content": core.redact_secrets(body)}
                    for fn, body in att_list
                ],
            }
        )

    entries.sort(key=lambda e: (e["created_at"], e["log_message_id"]))
    return entries


def format_audit_extract_txt(
    guild_name: str,
    target_channel_id: int,
    target_channel_name: str,
    entries: list[dict[str, Any]],
    *,
    scanned_count: int = 0,
    max_bytes: int = MAX_EXPORT_BYTES,
) -> bytes:
    now_str = datetime.datetime.now(core.KST).strftime("%Y-%m-%d %H:%M:%S KST")
    label = f"#{target_channel_name}" if target_channel_name else f"채널 ID {target_channel_id}"
    lines = [
        f"=== [{guild_name}] 기존 감사로그 역추출 리포트 ===",
        f"대상 채널: {label} (ID: {target_channel_id or '미지정'})",
        f"스캔한 감사로그 메시지 수: {scanned_count:,}건",
        f"매칭된 기록 수: {len(entries):,}건",
        f"추출 시각: {now_str}",
        "=" * 60,
        "",
    ]
    for idx, ent in enumerate(entries, 1):
        lines.append(f"[{idx}] {ent['created_at_kst']} | {ent['title']}")
        if ent.get("jump_url"):
            lines.append(f"  원본 로그 링크: {ent['jump_url']}")
        for ln in (ent.get("text") or "").splitlines():
            lines.append(f"  {ln}")
        for att in ent.get("attachments") or []:
            lines.append(f"  --- 첨부 파일: {att['filename']} ---")
            for aln in (att.get("content") or "").splitlines():
                lines.append(f"    {aln}")
        lines.append("")
    text = core.redact_secrets("\n".join(lines))
    return _truncate_utf8(text.encode("utf-8"), limit_bytes=max_bytes)


def format_audit_extract_json(
    guild_name: str,
    target_channel_id: int,
    target_channel_name: str,
    entries: list[dict[str, Any]],
    *,
    scanned_count: int = 0,
    max_bytes: int = MAX_EXPORT_BYTES,
) -> bytes:
    payload = {
        "guild_name": guild_name,
        "target_channel_id": str(target_channel_id) if target_channel_id else None,
        "target_channel_name": target_channel_name,
        "source": "existing_audit_log_reverse_extract",
        "scanned_count": scanned_count,
        "matched_count": len(entries),
        "exported_at_kst": datetime.datetime.now(core.KST).strftime("%Y-%m-%d %H:%M:%S KST"),
        "entries": entries,
    }
    return _truncate_json_list_payload(payload, "entries", max_bytes=max_bytes)


def format_audit_chat_only_txt(
    entries: list[dict[str, Any]],
    *,
    max_bytes: int = MAX_EXPORT_BYTES,
) -> tuple[bytes, int]:
    """감사로그 역추출 항목에서 메타데이터를 걷어내고 순수 텍스트 기록만 추출합니다."""
    lines: list[str] = []
    kept = 0
    for ent in entries:
        ts_str = str(ent.get("created_at_kst") or "").strip()
        raw_txt = str(ent.get("text") or "").strip()
        att_blocks = [str(a.get("content") or "").strip() for a in (ent.get("attachments") or []) if str(a.get("content") or "").strip()]
        combined = "\n".join([p for p in (raw_txt, *att_blocks) if p]).strip()
        if not combined:
            continue
        c_lines = combined.splitlines()
        prefix = f"[{ts_str}] " if ts_str else ""
        lines.append(f"{prefix}{c_lines[0]}")
        for sub_line in c_lines[1:]:
            lines.append(f"  {sub_line}")
        kept += 1
    if not lines:
        return b"", 0
    text = core.redact_secrets("\n".join(lines)) + "\n"
    return _truncate_utf8(text.encode("utf-8"), limit_bytes=max_bytes), kept


_DELETED_CH_LOG_RE = re.compile(
    r"삭제된\s*채널[:：]?(?:\*\*)?\s*(?:\*\*)?`?#?([^\s`()*]+)`?(?:\*\*)?\s*(?:\([^)]*ID[:：]?(?:\*\*)?\s*`?(\d{5,22})`?|[^\n]{0,20}ID[:：]?(?:\*\*)?\s*`?(\d{5,22})`?)",
    re.IGNORECASE,
)
_CH_MENTION_WITH_NAME_RE = re.compile(
    r"<#(\d{5,22})>(?:\s*\(`?#([^\s`()]+)`?\))?"
)


def parse_deleted_channels_from_audit_messages(
    log_messages: Iterable[Any],
    existing_channel_ids: Optional[set[int]] = None,
) -> list[dict[str, Any]]:
    """기존 감사로그 메시지(V1 Embed 및 V2 TextDisplay)에서 삭제된 채널 목록(ID·이름·시각)을 추출합니다."""
    live_ids = {int(x) for x in (existing_channel_ids or set()) if x}
    found: dict[int, dict[str, Any]] = {}

    def _upsert(cid: int, name: str, ts: Optional[int]) -> None:
        if cid <= 0 or cid in live_ids:
            return
        clean_nm = (name or "").strip().lstrip("#").strip("`")
        if clean_nm == "___hidden___":
            clean_nm = ""
        prev = found.get(cid)
        if prev is None:
            found[cid] = {
                "channel_id": cid,
                "channel_name": clean_nm[:100] or f"channel-{cid}",
                "is_deleted": True,
                "deleted_at": ts,
                "message_count": 0,
                "sources": ["audit_log_channel"],
            }
        else:
            if clean_nm and prev["channel_name"].startswith("channel-"):
                prev["channel_name"] = clean_nm[:100]
            if ts and (prev["deleted_at"] is None or ts > prev["deleted_at"]):
                prev["deleted_at"] = ts

    for msg in log_messages:
        text = extract_text_from_discord_message(msg)
        if not text:
            continue
        created_at = getattr(msg, "created_at", None)
        ts = int(created_at.timestamp()) if created_at and hasattr(created_at, "timestamp") else None

        for m in _DELETED_CH_LOG_RE.finditer(text):
            nm = m.group(1) or ""
            cid_s = m.group(2) or m.group(3) or ""
            if cid_s.isdigit():
                _upsert(int(cid_s), nm, ts)

        for m in _CH_MENTION_WITH_NAME_RE.finditer(text):
            cid_s = m.group(1) or ""
            nm = m.group(2) or ""
            if cid_s.isdigit():
                _upsert(int(cid_s), nm, ts)

    results = list(found.values())
    results.sort(key=lambda c: (int(c.get("deleted_at") or 0), int(c["channel_id"])), reverse=True)
    return results


def format_chat_only_txt(
    messages: list[dict[str, Any]],
    *,
    include_bots: bool = False,
    max_bytes: int = MAX_EXPORT_BYTES,
) -> tuple[bytes, int]:
    """헤더·채널 ID·태그·첨부/임베드 전용 메시지를 제외하고 순수 채팅 텍스트만 추출합니다."""
    lines: list[str] = []
    kept = 0
    for m in messages:
        if not include_bots and m.get("is_bot"):
            continue
        body = str(m.get("content") or "").strip()
        if not body:
            continue
        ts_str = _fmt_kst(m.get("created_at"))
        disp = m.get("author_display_name") or m.get("author_name") or "알 수 없음"
        body_lines = body.splitlines()
        lines.append(f"[{ts_str}] {disp}: {body_lines[0]}")
        for sub_line in body_lines[1:]:
            lines.append(f"  {sub_line}")
        kept += 1
    if not lines:
        return b"", 0
    text = core.redact_secrets("\n".join(lines)) + "\n"
    return _truncate_utf8(text.encode("utf-8"), limit_bytes=max_bytes), kept
