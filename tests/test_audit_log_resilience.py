import ast
import asyncio
import os
import pathlib
import sqlite3
import sys
import tempfile
import time
import types
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

BASE_DIR = pathlib.Path(__file__).resolve().parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))


def _ensure_discord_for_logger() -> bool:
    """실제 discord.py가 있으면 그대로 사용하고, 없는 경량 환경에서만 LoggerCog 테스트용 스텁을 보강합니다."""
    has_real_discord = False
    try:
        import discord  # noqa: F401
        if getattr(discord, "__file__", None):
            has_real_discord = True
    except ModuleNotFoundError:
        discord = types.ModuleType("discord")
        sys.modules["discord"] = discord

    if has_real_discord:
        return True

    # 하위 모듈 보강 (이전 테스트 파일이 경량 스텁을 등록한 경우도 안전하게 보완)
    def _ensure_submod(name: str):
        mod = sys.modules.get(name)
        if mod is None:
            mod = types.ModuleType(name)
            sys.modules[name] = mod
        return mod

    ui_mod = _ensure_submod("discord.ui")
    ext_mod = _ensure_submod("discord.ext")
    commands_mod = _ensure_submod("discord.ext.commands")
    tasks_mod = _ensure_submod("discord.ext.tasks")
    app_commands_mod = _ensure_submod("discord.app_commands")
    abc_mod = _ensure_submod("discord.abc")
    utils_mod = _ensure_submod("discord.utils")

    discord.ui = ui_mod
    discord.ext = ext_mod
    ext_mod.commands = commands_mod
    ext_mod.tasks = tasks_mod
    discord.app_commands = app_commands_mod
    discord.abc = abc_mod
    discord.utils = utils_mod
    if not hasattr(utils_mod, "MISSING"):
        utils_mod.MISSING = object()
    if not hasattr(utils_mod, "escape_markdown"):
        utils_mod.escape_markdown = lambda s: str(s)
    if not hasattr(utils_mod, "get"):
        utils_mod.get = lambda iterable, **attrs: next(
            (x for x in iterable if all(getattr(x, k, None) == v for k, v in attrs.items())),
            None,
        )

    if not hasattr(discord, "HTTPException"):
        class HTTPException(Exception):
            def __init__(self, response=400, msg: str = "http error", code: int = 0):
                super().__init__(msg)
                self.response = response
                self.status = response if isinstance(response, int) else int(getattr(response, "status", 400))
                self.code = code

        discord.HTTPException = HTTPException
    if not hasattr(discord, "Forbidden"):
        class Forbidden(discord.HTTPException):
            pass

        discord.Forbidden = Forbidden
    if not hasattr(discord, "NotFound"):
        class NotFound(discord.HTTPException):
            pass

        discord.NotFound = NotFound

    if not hasattr(discord, "Color"):
        class Color:
            pass

        discord.Color = Color

    for cname, val in (
        ("from_rgb", None),
        ("blurple", 0x5865F2),
        ("green", 0x57F287),
        ("red", 0xED4245),
        ("dark_red", 0x992D22),
        ("gold", 0xF1C40F),
        ("teal", 0x1ABC9C),
        ("greyple", 0x99AAB5),
        ("blue", 0x3498DB),
        ("orange", 0xE67E22),
        ("purple", 0x9B59B6),
        ("dark_grey", 0x607D8B),
        ("light_grey", 0x979C9F),
    ):
        if not hasattr(discord.Color, cname):
            if cname == "from_rgb":
                setattr(discord.Color, cname, staticmethod(lambda r, g, b: (r << 16) | (g << 8) | b))
            else:
                setattr(discord.Color, cname, staticmethod(lambda _v=val: _v))

    if not hasattr(discord, "Colour"):
        discord.Colour = discord.Color

    if not hasattr(discord, "Embed"):
        class Embed:
            def __init__(self, title=None, description=None, color=None, colour=None, timestamp=None, url=None):
                self.title = title
                self.description = description
                self.color = color if color is not None else colour
                self.timestamp = timestamp
                self.url = url
                self.fields = []
                self.footer = None
                self.image_url = None
                self.thumbnail_url = None
                self.author = None

            def add_field(self, *, name, value, inline=True):
                self.fields.append({"name": name, "value": value, "inline": inline})
                return self

            def set_footer(self, *, text, icon_url=None):
                self.footer = text
                return self

            def set_image(self, *, url):
                self.image_url = url
                return self

            def set_thumbnail(self, *, url):
                self.thumbnail_url = url
                return self

            def set_author(self, *, name, url=None, icon_url=None):
                self.author = {"name": name, "url": url, "icon_url": icon_url}
                return self

        discord.Embed = Embed
    else:
        if not hasattr(discord.Embed, "set_image"):
            def _set_image(self, *, url):
                self.image_url = url
                return self

            discord.Embed.set_image = _set_image
        if not hasattr(discord.Embed, "set_thumbnail"):
            def _set_thumbnail(self, *, url):
                self.thumbnail_url = url
                return self

            discord.Embed.set_thumbnail = _set_thumbnail
        if not hasattr(discord.Embed, "set_author"):
            def _set_author(self, *, name, url=None, icon_url=None):
                self.author = {"name": name, "url": url, "icon_url": icon_url}
                return self

            discord.Embed.set_author = _set_author

    if not hasattr(discord, "File"):
        class File:
            def __init__(self, fp, filename="file"):
                self.fp = fp
                self.filename = filename

        discord.File = File

    if not hasattr(discord, "AllowedMentions"):
        class AllowedMentions:
            def __init__(self, **kwargs):
                self.kwargs = kwargs

            @classmethod
            def none(cls):
                return cls(everyone=False, users=False, roles=False)

        discord.AllowedMentions = AllowedMentions

    class _DynamicEnumMeta(type):
        def __getattr__(cls, name):
            return f"{cls.__name__}:{name}"

    for enum_name in (
        "AuditLogAction",
        "VerificationLevel",
        "ContentFilter",
        "NotificationLevel",
    ):
        if not hasattr(discord, enum_name):
            setattr(discord, enum_name, _DynamicEnumMeta(enum_name, (), {}))

    if not hasattr(discord, "ButtonStyle"):
        class ButtonStyle:
            primary = 1
            secondary = 2
            success = 3
            danger = 4
            link = 5

        discord.ButtonStyle = ButtonStyle

    if not hasattr(discord, "TextStyle"):
        class TextStyle:
            short = 1
            paragraph = 2

        discord.TextStyle = TextStyle

    if not hasattr(discord, "ChannelType"):
        class ChannelType:
            pass

        discord.ChannelType = ChannelType
    for ct_name in (
        "text",
        "voice",
        "news",
        "forum",
        "stage_voice",
        "category",
        "public_thread",
        "private_thread",
        "news_thread",
    ):
        if not hasattr(discord.ChannelType, ct_name):
            setattr(discord.ChannelType, ct_name, ct_name)

    if not hasattr(discord, "InteractionType"):
        class InteractionType:
            application_command = 2
            component = 3
            modal_submit = 5

        discord.InteractionType = InteractionType

    if not hasattr(discord, "SelectOption"):
        class SelectOption:
            def __init__(self, *, label, value=None, emoji=None, description=None, default=False):
                self.label = label
                self.value = value if value is not None else label
                self.emoji = emoji
                self.description = description
                self.default = default

        discord.SelectOption = SelectOption

    for cls_name in (
        "Guild",
        "Member",
        "User",
        "Role",
        "Message",
        "Interaction",
        "TextChannel",
        "VoiceChannel",
        "StageChannel",
        "ForumChannel",
        "CategoryChannel",
        "Thread",
        "Webhook",
        "Invite",
        "Emoji",
        "GuildSticker",
        "ScheduledEvent",
        "AutoModRule",
        "AutoModAction",
        "VoiceState",
        "GuildChannel",
        "Attachment",
        "AuditLogDiff",
        "AuditLogEntry",
        "MediaGalleryItem",
        "CheckboxGroupOption",
        "RadioGroupOption",
        "RawMessageDeleteEvent",
        "RawMessageUpdateEvent",
        "RawBulkMessageDeleteEvent",
        "RawReactionActionEvent",
        "RawReactionClearEvent",
        "RawReactionClearEmojiEvent",
        "RawThreadUpdateEvent",
        "RawThreadDeleteEvent",
        "RawMemberRemoveEvent",
        "Object",
    ):
        if not hasattr(discord, cls_name):
            setattr(discord, cls_name, type(cls_name, (), {}))

    if not hasattr(discord, "Permissions"):
        class Permissions:
            def __init__(self, **kwargs):
                for k, v in kwargs.items():
                    setattr(self, k, v)

            def __getattr__(self, name):
                return False

        discord.Permissions = Permissions

    if not hasattr(discord, "SeparatorSpacing"):
        class SeparatorSpacing:
            small = 1
            large = 2

        discord.SeparatorSpacing = SeparatorSpacing

    if not hasattr(abc_mod, "GuildChannel"):
        abc_mod.GuildChannel = discord.GuildChannel
    if not hasattr(abc_mod, "Messageable"):
        abc_mod.Messageable = type("Messageable", (), {})

    # discord.ui
    for ui_name in (
        "View",
        "LayoutView",
        "Modal",
        "Item",
        "Button",
        "Select",
        "ChannelSelect",
        "RoleSelect",
        "UserSelect",
        "MentionableSelect",
        "TextInput",
        "Container",
        "Section",
        "TextDisplay",
        "ActionRow",
        "Separator",
        "Thumbnail",
        "MediaGallery",
        "File",
        "FileUpload",
        "Label",
        "CheckboxGroup",
        "RadioGroup",
    ):
        if not hasattr(ui_mod, ui_name):
            def _make_init():
                def __init__(self, *args, **kwargs):
                    for k, v in kwargs.items():
                        setattr(self, k, v)
                return __init__

            def _init_subclass(cls, **kwargs):
                for k, v in kwargs.items():
                    setattr(cls, k, v)

            setattr(
                ui_mod,
                ui_name,
                type(
                    ui_name,
                    (),
                    {
                        "__init__": _make_init(),
                        "__init_subclass__": classmethod(_init_subclass),
                    },
                ),
            )
        else:
            existing_cls = getattr(ui_mod, ui_name)
            if ui_name in ("Modal", "View", "LayoutView"):
                def _init_subclass_compat(cls, **kwargs):
                    for k, v in kwargs.items():
                        setattr(cls, k, v)
                existing_cls.__init_subclass__ = classmethod(_init_subclass_compat)

    if not hasattr(ui_mod, "button"):
        def _deco(*args, **kwargs):
            def _wrap(fn):
                return fn
            return _wrap

        ui_mod.button = _deco
    if not hasattr(ui_mod, "select"):
        def _sdeco(*args, **kwargs):
            def _wrap(fn):
                return fn
            return _wrap

        ui_mod.select = _sdeco

    # discord.app_commands
    def _noop_decorator(*args, **kwargs):
        def _attach(fn):
            try:
                if not hasattr(fn, "autocomplete"):
                    fn.autocomplete = _noop_decorator
                if not hasattr(fn, "error"):
                    fn.error = _noop_decorator
            except Exception:
                pass
            return fn

        if len(args) == 1 and callable(args[0]) and not kwargs:
            return _attach(args[0])

        return _attach

    for ac_name in (
        "command",
        "describe",
        "choices",
        "default_permissions",
        "guild_only",
        "autocomplete",
        "rename",
        "check",
    ):
        if not hasattr(app_commands_mod, ac_name):
            setattr(app_commands_mod, ac_name, _noop_decorator)
    if not hasattr(app_commands_mod, "Choice"):
        class _Choice:
            def __init__(self, name, value):
                self.name = name
                self.value = value

            def __class_getitem__(cls, item):
                return cls

        app_commands_mod.Choice = _Choice
    if not hasattr(app_commands_mod, "Range"):
        class _Range:
            def __class_getitem__(cls, item):
                return cls

        app_commands_mod.Range = _Range
    if not hasattr(app_commands_mod, "Group"):
        class _Group:
            def __init__(self, *args, **kwargs):
                pass

            def command(self, *args, **kwargs):
                return _noop_decorator

        app_commands_mod.Group = _Group

    # discord.ext.commands
    if not hasattr(commands_mod, "Cog"):
        class _Cog:
            @classmethod
            def listener(cls, *args, **kwargs):
                return _noop_decorator

        commands_mod.Cog = _Cog
    elif not hasattr(commands_mod.Cog, "listener"):
        commands_mod.Cog.listener = classmethod(lambda cls, *args, **kwargs: _noop_decorator)

    if not hasattr(commands_mod, "Bot"):
        commands_mod.Bot = type("Bot", (), {})
    if not hasattr(commands_mod, "GroupCog"):
        commands_mod.GroupCog = commands_mod.Cog
    for cmd_deco in ("command", "hybrid_command", "has_permissions", "guild_only", "cooldown", "BucketType"):
        if not hasattr(commands_mod, cmd_deco):
            setattr(commands_mod, cmd_deco, _noop_decorator)

    if not hasattr(tasks_mod, "loop"):
        def _loop(*args, **kwargs):
            def _wrap(fn):
                fn.start = lambda *a, **kw: None
                fn.cancel = lambda *a, **kw: None
                fn.is_running = lambda: False
                fn.before_loop = lambda f: f
                return fn

            return _wrap

        tasks_mod.loop = _loop

    return False


_HAS_REAL_DISCORD = _ensure_discord_for_logger()

import importlib.util  # noqa: E402
import discord  # noqa: E402
import core as _maybe_core  # noqa: E402

if hasattr(_maybe_core, "SERVER_LOG_SUB_EVENTS_DEFAULT") and hasattr(_maybe_core, "redact_secrets"):
    core = _maybe_core
else:
    _core_spec = importlib.util.spec_from_file_location("core", str(BASE_DIR / "core.py"))
    assert _core_spec and _core_spec.loader
    core = importlib.util.module_from_spec(_core_spec)
    sys.modules["core"] = core
    _core_spec.loader.exec_module(core)

import chat_archive_core  # noqa: E402
import cogs.logger as logger_mod  # noqa: E402


def _make_snowflake(unix_sec: int, seq: int = 1) -> int:
    discord_epoch_ms = 1420070400000
    ts_ms = max(0, int(unix_sec) * 1000 - discord_epoch_ms)
    return (ts_ms << 22) | (int(seq) & 0xFFF)


def _make_http_exception(status: int, code: int = 0, msg: str = "http error") -> discord.HTTPException:
    if _HAS_REAL_DISCORD:
        resp = types.SimpleNamespace(status=status, reason="Error")
        return discord.HTTPException(resp, {"code": code, "message": msg})
    exc = discord.HTTPException(status, msg)
    exc.status = status
    exc.code = code
    return exc


class TestAuditSnapshotPersistence(unittest.TestCase):
    """chat_archive_core의 감사로그 전용 SQLite 스냅샷 영구 저장·폴백·정리 테스트."""

    def test_upsert_get_update_delete_and_archive_isolation(self):
        with tempfile.TemporaryDirectory(prefix="norosi_audit_snap_") as td:
            db_path = os.path.join(td, "archive.db")
            snap = {
                "id": 900001,
                "guild_id": 1001,
                "channel_id": 2001,
                "author_id": 3001,
                "author_name": "alice",
                "author_display_name": "앨리스",
                "author_mention": "<@3001>",
                "author_avatar": "https://cdn.example/a.png",
                "is_bot": False,
                "content": "안녕하세요 원본 메시지",
                "att_str": "• [photo.png](https://cdn.example/photo.png)",
                "img_url": "https://cdn.example/photo.png",
                "stickers": ["`귀여움`"],
                "embeds_summary": ["임베드제목"],
                "poll_question": "점심 메뉴?",
                "ref_message_id": 899999,
                "pinned": False,
                "created_unix": 1700000000,
                "created_hms": "12:00:00",
            }
            chat_archive_core.upsert_audit_snapshot(snap, db_path=db_path)

            got = chat_archive_core.get_audit_snapshot(900001, db_path=db_path)
            self.assertIsNotNone(got)
            self.assertEqual(got["content"], "안녕하세요 원본 메시지")
            self.assertEqual(got["author_display_name"], "앨리스")
            self.assertEqual(got["img_url"], "https://cdn.example/photo.png")
            self.assertEqual(got["stickers"], ["`귀여움`"])
            self.assertEqual(got["embeds_summary"], ["임베드제목"])
            self.assertEqual(got["poll_question"], "점심 메뉴?")
            self.assertEqual(got["ref_message_id"], 899999)
            self.assertFalse(got["pinned"])

            # 첨부 제거 편집 시 img_url이 None으로 정상 갱신되어야 함
            snap_edited = dict(snap, content="수정된 내용", att_str="", img_url=None)
            chat_archive_core.upsert_audit_snapshot(snap_edited, db_path=db_path)
            got2 = chat_archive_core.get_audit_snapshot(900001, db_path=db_path)
            self.assertEqual(got2["content"], "수정된 내용")
            self.assertIsNone(got2["img_url"])

            # 부분 업데이트(고정 상태)
            self.assertTrue(chat_archive_core.update_audit_snapshot_content(900001, pinned=True, db_path=db_path))
            got3 = chat_archive_core.get_audit_snapshot(900001, db_path=db_path)
            self.assertTrue(got3["pinned"])

            # archived_messages 테이블은 감사 스냅샷으로 오염되지 않아야 함
            conn = sqlite3.connect(db_path)
            try:
                arch_cnt = conn.execute("SELECT COUNT(*) FROM archived_messages").fetchone()[0]
                self.assertEqual(arch_cnt, 0)
            finally:
                conn.close()

            # archived_messages에만 있는 메시지도 get_audit_snapshot / bulk 조회 폴백으로 복원되어야 함
            chat_archive_core.record_message(
                message_id=900002,
                guild_id=1001,
                channel_id=2001,
                channel_name="일반",
                author_id=3002,
                author_name="bob",
                author_display_name="밥",
                content="아카이브 전용 원본",
                created_at=1700000100,
                db_path=db_path,
            )
            fallback_snap = chat_archive_core.get_audit_snapshot(900002, db_path=db_path)
            self.assertIsNotNone(fallback_snap)
            self.assertEqual(fallback_snap["content"], "아카이브 전용 원본")
            self.assertEqual(fallback_snap["author_display_name"], "밥")

            bulk = chat_archive_core.get_audit_snapshots_bulk([900001, 900002, 999999], db_path=db_path)
            self.assertEqual(set(bulk.keys()), {900001, 900002})

            # delete_audit_snapshots는 audit_message_snapshots만 지우고 archived_messages는 절대 건드리지 않음
            deleted = chat_archive_core.delete_audit_snapshots([900001, 900002], db_path=db_path)
            self.assertEqual(deleted, 1)
            self.assertIsNone(chat_archive_core.get_audit_snapshot(900001, db_path=db_path))
            self.assertIsNotNone(chat_archive_core.get_audit_snapshot(900002, db_path=db_path))

    def test_prune_audit_snapshots_enforces_ttl_and_max_cap(self):
        with tempfile.TemporaryDirectory(prefix="norosi_audit_prune_") as td:
            db_path = os.path.join(td, "archive.db")
            now = int(time.time())
            for i in range(1, 6):
                chat_archive_core.upsert_audit_snapshot(
                    {
                        "id": 700000 + i,
                        "guild_id": 1001,
                        "channel_id": 2001,
                        "author_id": 3001,
                        "author_name": "u",
                        "author_display_name": "유저",
                        "author_mention": "<@3001>",
                        "content": f"msg-{i}",
                        "created_unix": now - (100 - i),
                    },
                    db_path=db_path,
                )
            # 1번 스냅샷을 30일 전으로 강제 조정
            conn = sqlite3.connect(db_path)
            try:
                conn.execute(
                    "UPDATE audit_message_snapshots SET updated_at = ? WHERE message_id = ?",
                    (now - 30 * 86400, 700001),
                )
                conn.commit()
            finally:
                conn.close()

            removed = chat_archive_core.prune_audit_snapshots(
                1001, retention_days=14, max_messages=2, db_path=db_path
            )
            self.assertEqual(removed, 3)  # TTL 1건 + max_messages 초과 2건
            rem = chat_archive_core.get_audit_snapshots_bulk([700001, 700002, 700003, 700004, 700005], db_path=db_path)
            self.assertEqual(set(rem.keys()), {700004, 700005})


class TestAuditLogResilienceRuntime(unittest.TestCase):
    """시간 경과·캐시 만료·봇 재시작·웹훅 만료 상황에서도 메시지 수정/삭제 감사로그가 누락되지 않는지 검증."""

    def test_bot_message_cache_size_increased(self):
        src = (BASE_DIR / "bot.py").read_text(encoding="utf-8")
        tree = ast.parse(src)
        found = False
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                for kw in node.keywords:
                    if kw.arg == "max_messages" and isinstance(kw.value, ast.Constant) and int(kw.value.value) >= 10000:
                        found = True
        self.assertTrue(found, "NorosiBot.__init__ should configure max_messages >= 10000")

    def _build_cog_and_guild(self, *, guild_id=100, log_ch_id=900, text_ch_id=200):
        bot = MagicMock()
        bot.user = types.SimpleNamespace(id=999999, bot=True)

        log_ch = MagicMock()
        log_ch.id = log_ch_id
        log_ch.mention = f"<#{log_ch_id}>"
        log_ch.name = "감사로그"
        log_ch.send = AsyncMock()

        text_ch = MagicMock()
        text_ch.id = text_ch_id
        text_ch.mention = f"<#{text_ch_id}>"
        text_ch.name = "자유채팅"
        text_ch.parent = None
        text_ch.category_id = None

        guild = MagicMock()
        guild.id = guild_id
        guild.get_channel = MagicMock(side_effect=lambda cid: {log_ch_id: log_ch, text_ch_id: text_ch}.get(cid))
        guild.get_channel_or_thread = MagicMock(side_effect=lambda cid: {log_ch_id: log_ch, text_ch_id: text_ch}.get(cid))
        guild.get_member = MagicMock(return_value=None)
        bot.get_guild = MagicMock(side_effect=lambda gid: guild if gid == guild_id else None)

        cog = logger_mod.LoggerCog(bot)
        cog._fetch_recent_audit_entry = AsyncMock(return_value=None)
        cog._get_log_channel = MagicMock(return_value=log_ch)

        guild_data = {
            "server_logs": {
                str(guild_id): {
                    "enabled": True,
                    "channel_id": log_ch_id,
                    "events": {
                        "message_delete": True,
                        "message_edit": True,
                        "message_pin": True,
                        "bulk_delete": True,
                    },
                }
            }
        }
        return cog, guild, log_ch, text_ch, guild_data

    def test_remember_bounded_id_evicts_oldest_without_wiping_recent(self):
        cog, *_ = self._build_cog_and_guild()
        bucket: dict[int, float] = {}
        for i in range(1, 7):
            cog._remember_bounded_id(bucket, i, cap=4)
        self.assertEqual(list(bucket.keys()), [3, 4, 5, 6])

    def test_get_log_channel_supports_thread_log_channel(self):
        bot = MagicMock()
        bot.user = types.SimpleNamespace(id=999999, bot=True)
        thread_log = MagicMock()
        thread_log.id = 77777
        guild = MagicMock()
        guild.id = 100
        # 일반 get_channel은 스레드를 못 찾지만 get_channel_or_thread는 찾을 수 있는 상황 시뮬레이션
        guild.get_channel = MagicMock(return_value=None)
        guild.get_channel_or_thread = MagicMock(side_effect=lambda cid: thread_log if cid == 77777 else None)

        cog = logger_mod.LoggerCog(bot)
        data = {
            "server_logs": {
                "100": {
                    "enabled": True,
                    "channel_id": 77777,
                    "events": {"message_delete": True},
                }
            }
        }
        ch = cog._get_log_channel(guild, data, category_key="messages", sub_event_key="message_delete")
        self.assertIsNotNone(ch)
        self.assertIs(ch._ch, thread_log)

    def test_on_raw_message_edit_restores_before_from_sqlite_and_handles_filters(self):
        with tempfile.TemporaryDirectory(prefix="norosi_raw_edit_") as td:
            db_path = os.path.join(td, "archive.db")
            cog, guild, log_ch, _text_ch, guild_data = self._build_cog_and_guild()
            mid = _make_snowflake(int(time.time()) - 7200, seq=11)

            # 봇 재시작 시뮬레이션: RAM(_recent_messages)에는 없고 SQLite 스냅샷에만 존재
            chat_archive_core.upsert_audit_snapshot(
                {
                    "id": mid,
                    "guild_id": 100,
                    "channel_id": 200,
                    "author_id": 5001,
                    "author_name": "minsu",
                    "author_display_name": "민수",
                    "author_mention": "<@5001>",
                    "author_avatar": "https://cdn.example/m.png",
                    "is_bot": False,
                    "content": "수정 전 원본 텍스트",
                    "att_str": "",
                    "img_url": None,
                    "pinned": False,
                    "created_unix": int(time.time()) - 7200,
                    "created_hms": "10:00:00",
                },
                db_path=db_path,
            )

            async def _run():
                with patch.object(core, "get_cached_data_ro", return_value=guild_data), patch.object(
                    chat_archive_core, "CHAT_ARCHIVE_DB_PATH", db_path
                ):
                    # 1) 링크 임베드 자동 확장(edited_timestamp 없음 & 본문 동일)은 무시해야 함
                    unfurl_payload = types.SimpleNamespace(
                        guild_id=100,
                        channel_id=200,
                        message_id=mid,
                        cached_message=None,
                        data={
                            "id": str(mid),
                            "content": "수정 전 원본 텍스트",
                            "author": {"id": "5001", "username": "minsu", "global_name": "민수", "bot": False},
                            "embeds": [{"title": "링크 미리보기"}],
                        },
                    )
                    await cog.on_raw_message_edit(unfurl_payload)
                    self.assertEqual(log_ch.send.await_count, 0)

                    # 2) cached_message가 있으면 on_message_edit와 중복 방지를 위해 무시해야 함
                    cached_payload = types.SimpleNamespace(
                        guild_id=100,
                        channel_id=200,
                        message_id=mid,
                        cached_message=MagicMock(),
                        data={"content": "무시돼야함", "edited_timestamp": "2027-01-01T00:00:00+00:00"},
                    )
                    await cog.on_raw_message_edit(cached_payload)
                    self.assertEqual(log_ch.send.await_count, 0)

                    # 3) 실제 수정 이벤트: SQLite에서 '수정 전 원본 텍스트'를 복원해 감사로그를 전송하고 스냅샷 갱신
                    edit_payload = types.SimpleNamespace(
                        guild_id=100,
                        channel_id=200,
                        message_id=mid,
                        cached_message=None,
                        data={
                            "id": str(mid),
                            "content": "수정 후 새 텍스트",
                            "edited_timestamp": "2027-01-01T01:00:00+00:00",
                            "author": {"id": "5001", "username": "minsu", "global_name": "민수", "bot": False},
                            "attachments": [],
                            "pinned": False,
                        },
                    )
                    await cog.on_raw_message_edit(edit_payload)
                    self.assertEqual(log_ch.send.await_count, 1)
                    sent_embed = log_ch.send.await_args.kwargs["embed"]
                    self.assertEqual(sent_embed.title, "✏️ 메시지 수정")
                    self.assertIn("수정 전 원본 텍스트", sent_embed.description)
                    self.assertIn("수정 후 새 텍스트", sent_embed.description)
                    self.assertIn("민수", sent_embed.description)

                    # SQLite 스냅샷도 최신 수정 본문으로 동기화되어야 함
                    synced = chat_archive_core.get_audit_snapshot(mid, db_path=db_path)
                    self.assertEqual(synced["content"], "수정 후 새 텍스트")

                    # 4) 비캐시 고정 이벤트 감지
                    pin_payload = types.SimpleNamespace(
                        guild_id=100,
                        channel_id=200,
                        message_id=mid,
                        cached_message=None,
                        data={
                            "id": str(mid),
                            "content": "수정 후 새 텍스트",
                            "pinned": True,
                            "author": {"id": "5001", "username": "minsu", "global_name": "민수", "bot": False},
                        },
                    )
                    await cog.on_raw_message_edit(pin_payload)
                    self.assertEqual(log_ch.send.await_count, 2)
                    pin_embed = log_ch.send.await_args.kwargs["embed"]
                    self.assertEqual(pin_embed.title, "📌 메시지 고정됨")

                    # 5) 봇 메시지 수정은 무시
                    bot_mid = _make_snowflake(int(time.time()) - 3600, seq=22)
                    bot_payload = types.SimpleNamespace(
                        guild_id=100,
                        channel_id=200,
                        message_id=bot_mid,
                        cached_message=None,
                        data={
                            "id": str(bot_mid),
                            "content": "봇 업데이트",
                            "edited_timestamp": "2027-01-01T01:05:00+00:00",
                            "author": {"id": "8888", "username": "somebot", "bot": True},
                        },
                    )
                    await cog.on_raw_message_edit(bot_payload)
                    self.assertEqual(log_ch.send.await_count, 2)

            asyncio.run(_run())

    def test_on_raw_message_delete_restores_sqlite_and_falls_back_for_old_messages(self):
        with tempfile.TemporaryDirectory(prefix="norosi_raw_del_") as td:
            db_path = os.path.join(td, "archive.db")
            cog, guild, log_ch, _text_ch, guild_data = self._build_cog_and_guild()
            now_ts = int(time.time())
            cog._started_at_ts = now_ts - 60

            # 케이스 A: RAM 캐시 소실(재시작) 후 SQLite 스냅샷으로 완전 복원
            mid_sql = _make_snowflake(now_ts - 7200, seq=1)
            chat_archive_core.upsert_audit_snapshot(
                {
                    "id": mid_sql,
                    "guild_id": 100,
                    "channel_id": 200,
                    "author_id": 5002,
                    "author_name": "jiwon",
                    "author_display_name": "지원",
                    "author_mention": "<@5002>",
                    "content": "재시작 전 보냈던 비밀 메시지",
                    "created_unix": now_ts - 7200,
                },
                db_path=db_path,
            )

            # 케이스 B: 스냅샷이 없는 오래된 메시지(봇 기동 이전 작성) -> 무시하지 않고 감사로그 기록
            mid_preboot = _make_snowflake(now_ts - 86400, seq=2)

            # 케이스 C: 봇 기동 이후 작성 + 스냅샷 없음 + 관리자 삭제 감사로그 없음 -> 봇 메시지 오탐 방지로 스킵
            mid_postboot_unknown = _make_snowflake(now_ts + 30, seq=3)

            async def _run():
                with patch.object(core, "get_cached_data_ro", return_value=guild_data), patch.object(
                    chat_archive_core, "CHAT_ARCHIVE_DB_PATH", db_path
                ):
                    await cog.on_raw_message_delete(
                        types.SimpleNamespace(guild_id=100, channel_id=200, message_id=mid_sql, cached_message=None)
                    )
                    self.assertEqual(log_ch.send.await_count, 1)
                    emb_a = log_ch.send.await_args.kwargs["embed"]
                    self.assertIn("재시작 전 보냈던 비밀 메시지", emb_a.description)
                    self.assertIn("지원", emb_a.description)
                    # 처리 후 임시 스냅샷 자동 정리
                    self.assertIsNone(chat_archive_core.get_audit_snapshot(mid_sql, db_path=db_path))

                    await cog.on_raw_message_delete(
                        types.SimpleNamespace(guild_id=100, channel_id=200, message_id=mid_preboot, cached_message=None)
                    )
                    self.assertEqual(log_ch.send.await_count, 2)
                    emb_b = log_ch.send.await_args.kwargs["embed"]
                    self.assertEqual(emb_b.title, "🗑️ 메시지 삭제")
                    self.assertIn(str(mid_preboot), emb_b.description)

                    await cog.on_raw_message_delete(
                        types.SimpleNamespace(
                            guild_id=100, channel_id=200, message_id=mid_postboot_unknown, cached_message=None
                        )
                    )
                    self.assertEqual(log_ch.send.await_count, 2)

            asyncio.run(_run())

    def test_on_raw_bulk_message_delete_processes_uncached_even_when_mixed_with_cached(self):
        with tempfile.TemporaryDirectory(prefix="norosi_raw_bulk_") as td:
            db_path = os.path.join(td, "archive.db")
            cog, guild, log_ch, _text_ch, guild_data = self._build_cog_and_guild()
            now_ts = int(time.time())

            mid_cached = _make_snowflake(now_ts - 10, seq=1)
            mid_uncached_sql = _make_snowflake(now_ts - 7200, seq=2)
            chat_archive_core.upsert_audit_snapshot(
                {
                    "id": mid_uncached_sql,
                    "guild_id": 100,
                    "channel_id": 200,
                    "author_id": 5003,
                    "author_name": "sora",
                    "author_display_name": "소라",
                    "author_mention": "<@5003>",
                    "content": "대량 삭제된 오래된 메시지",
                    "created_unix": now_ts - 7200,
                    "created_hms": "09:30:00",
                },
                db_path=db_path,
            )

            cached_msg = types.SimpleNamespace(id=mid_cached)
            payload = types.SimpleNamespace(
                guild_id=100,
                channel_id=200,
                message_ids={mid_cached, mid_uncached_sql},
                cached_messages=[cached_msg],
            )

            async def _run():
                with patch.object(core, "get_cached_data_ro", return_value=guild_data), patch.object(
                    chat_archive_core, "CHAT_ARCHIVE_DB_PATH", db_path
                ):
                    await cog.on_raw_bulk_message_delete(payload)
                    self.assertEqual(log_ch.send.await_count, 1)
                    emb = log_ch.send.await_args.kwargs["embed"]
                    self.assertIn("대량 삭제된 오래된 메시지", emb.description)
                    self.assertIn("소라", emb.description)
                    self.assertIn("1개", emb.description)

            asyncio.run(_run())

    def test_log_dispatcher_invalidates_stale_webhook_on_http_401_and_50027(self):
        channel = MagicMock()
        channel.id = 445566
        channel.guild = MagicMock()
        channel.guild.id = 778899
        channel.guild.me = MagicMock()
        channel.permissions_for = MagicMock(return_value=types.SimpleNamespace(manage_webhooks=True))
        channel.send = AsyncMock()

        stale_wh = MagicMock()
        stale_wh.id = 111
        stale_wh.avatar = "native"
        stale_wh.send = AsyncMock(side_effect=_make_http_exception(401, code=50027, msg="Invalid Webhook Token"))
        fresh_wh = MagicMock()
        fresh_wh.id = 222
        fresh_wh.avatar = "native"
        fresh_wh.send = AsyncMock(return_value="ok_sent")

        dispatcher = logger_mod._ServerLogChannelDispatcher(channel)

        async def _run():
            logger_mod._LOG_WEBHOOK_CACHE[channel.id] = stale_wh
            try:
                with patch.object(
                    logger_mod,
                    "_get_or_create_log_webhook",
                    new=AsyncMock(side_effect=[stale_wh, fresh_wh]),
                ) as mock_get:
                    res = await dispatcher.send(content="감사로그 테스트")
                    self.assertEqual(res, "ok_sent")
                    self.assertEqual(mock_get.await_count, 2)
                    self.assertEqual(stale_wh.send.await_count, 1)
                    self.assertEqual(fresh_wh.send.await_count, 1)
                    self.assertNotIn(channel.id, logger_mod._LOG_WEBHOOK_CACHE)
            finally:
                logger_mod._LOG_WEBHOOK_CACHE.pop(channel.id, None)

        asyncio.run(_run())


if __name__ == "__main__":
    unittest.main()
