import ast
import asyncio
import copy
import pathlib
import sys
import types
import unittest
from unittest.mock import AsyncMock, MagicMock, patch

BASE_DIR = pathlib.Path(__file__).resolve().parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))


def _ensure_discord_available() -> bool:
    """실제 discord.py가 없는 경량 컨테이너에서도 순수 로직·Mock 단위 테스트가 돌아가도록 폴백 스텁을 제공합니다."""
    try:
        import discord  # noqa: F401
        return True
    except ModuleNotFoundError:
        pass

    discord_mod = types.ModuleType("discord")
    ui_mod = types.ModuleType("discord.ui")
    ext_mod = types.ModuleType("discord.ext")
    commands_mod = types.ModuleType("discord.ext.commands")
    tasks_mod = types.ModuleType("discord.ext.tasks")
    app_commands_mod = types.ModuleType("discord.app_commands")
    abc_mod = types.ModuleType("discord.abc")

    class HTTPException(Exception):
        def __init__(self, response=400, msg: str = "http error"):
            super().__init__(msg)
            self.response = response
            self.status = response if isinstance(response, int) else int(getattr(response, "status", 400))

    class Forbidden(HTTPException):
        def __init__(self, response=403, msg: str = "forbidden"):
            super().__init__(response, msg)

    class NotFound(HTTPException):
        def __init__(self, response=404, msg: str = "not found"):
            super().__init__(response, msg)

    class ButtonStyle:
        primary = 1
        secondary = 2
        success = 3
        danger = 4
        link = 5

    class TextStyle:
        short = 1
        paragraph = 2

    class ChannelType:
        text = "text"
        public_thread = "public_thread"

    class SeparatorSpacing:
        small = 1
        large = 2

    class InteractionType:
        application_command = 2
        component = 3
        modal_submit = 5

    class Color:
        @staticmethod
        def blurple():
            return 0x5865F2

        @staticmethod
        def green():
            return 0x57F287

    class AllowedMentions:
        def __init__(self, **kwargs):
            self.kwargs = kwargs

        @classmethod
        def none(cls):
            return cls(everyone=False, users=False, roles=False)

    class Embed:
        def __init__(self, title=None, description=None, color=None, **kwargs):
            self.title = title
            self.description = description
            self.color = color
            self.fields = []
            self.footer = None

        def add_field(self, *, name, value, inline=True):
            self.fields.append({"name": name, "value": value, "inline": inline})
            return self

        def set_footer(self, *, text, icon_url=None):
            self.footer = text
            return self

    class File:
        def __init__(self, fp, filename="file"):
            self.fp = fp
            self.filename = filename

    class Permissions:
        def __init__(self, **kwargs):
            for k, v in kwargs.items():
                setattr(self, k, v)

        def __getattr__(self, name):
            return False

    class TextChannel:
        pass

    class Thread:
        pass

    class Guild:
        pass

    class Member:
        pass

    class User:
        pass

    class Message:
        pass

    class Interaction:
        pass

    class Item:
        pass

    class _BaseComp(Item):
        def __init__(self, **kwargs):
            self.callback = None
            for k, v in kwargs.items():
                setattr(self, k, v)

    class Button(_BaseComp):
        def __init__(self, **kwargs):
            kwargs.setdefault("label", "")
            kwargs.setdefault("disabled", False)
            kwargs.setdefault("custom_id", None)
            super().__init__(**kwargs)

    class SelectOption:
        def __init__(self, *, label, value=None, emoji=None, description=None, default=False):
            self.label = label
            self.value = value if value is not None else label
            self.emoji = emoji
            self.description = description
            self.default = default

    class Select(_BaseComp):
        def __init__(self, **kwargs):
            self._values = list(kwargs.pop("values", []))
            kwargs.setdefault("options", [])
            super().__init__(**kwargs)

        @property
        def values(self):
            return self._values

    class ChannelSelect(Select):
        pass

    class RoleSelect(Select):
        pass

    class TextInput(_BaseComp):
        def __init__(self, **kwargs):
            self._value = kwargs.pop("value", kwargs.get("default", ""))
            super().__init__(**kwargs)

        @property
        def value(self):
            return self._value

    class FileUpload(_BaseComp):
        def __init__(self, **kwargs):
            self._values = list(kwargs.pop("values", []))
            super().__init__(**kwargs)

        @property
        def values(self):
            return self._values

    class Label(_BaseComp):
        def __init__(self, *, text="", description=None, component=None):
            super().__init__(text=text, description=description, component=component)

    class TextDisplay(_BaseComp):
        def __init__(self, content=""):
            super().__init__(content=content)

    class Thumbnail(_BaseComp):
        def __init__(self, media=""):
            super().__init__(media=media)

    class Section(_BaseComp):
        def __init__(self, *items, accessory=None):
            super().__init__(items=items, accessory=accessory)

    class Separator(_BaseComp):
        def __init__(self, visible=True, spacing=1):
            super().__init__(visible=visible, spacing=spacing)

    class ActionRow(_BaseComp):
        def __init__(self, *children):
            super().__init__(children=list(children))

    class Container(_BaseComp):
        def __init__(self, *children, accent_color=None):
            super().__init__(children=list(children), accent_color=accent_color)

    class View:
        def __init__(self, *, timeout=180):
            asyncio.get_running_loop()
            self.timeout = timeout
            self.children = []
            self.message = None
            for attr_name in dir(type(self)):
                val = getattr(type(self), attr_name, None)
                meta = getattr(val, "__button_meta__", None)
                if meta is not None:
                    b = Button(**meta)
                    b.callback = val.__get__(self, type(self))
                    setattr(self, attr_name, b)
                    self.children.append(b)

        def add_item(self, item):
            self.children.append(item)
            return self

        def clear_items(self):
            self.children.clear()

        def to_components(self):
            return list(self.children)

    class LayoutView(View):
        pass

    class Modal:
        def __init_subclass__(cls, title="", **kwargs):
            super().__init_subclass__(**kwargs)
            cls.title = title

        def __init__(self, **kwargs):
            self.children = []

        def add_item(self, item):
            self.children.append(item)
            return self

    def ui_button(**kwargs):
        def _deco(fn):
            fn.__button_meta__ = kwargs
            return fn
        return _deco

    class Cog:
        @staticmethod
        def listener(*args, **kwargs):
            def _deco(fn):
                return fn
            return _deco

    class Bot:
        pass

    class Context:
        pass

    def cmd_deco(**kwargs):
        def _deco(fn):
            return fn
        return _deco

    discord_mod.HTTPException = HTTPException
    discord_mod.Forbidden = Forbidden
    discord_mod.NotFound = NotFound
    discord_mod.ButtonStyle = ButtonStyle
    discord_mod.TextStyle = TextStyle
    discord_mod.ChannelType = ChannelType
    discord_mod.SeparatorSpacing = SeparatorSpacing
    discord_mod.InteractionType = InteractionType
    discord_mod.Color = Color
    discord_mod.AllowedMentions = AllowedMentions
    discord_mod.Embed = Embed
    discord_mod.File = File
    discord_mod.Permissions = Permissions
    discord_mod.TextChannel = TextChannel
    discord_mod.Thread = Thread
    discord_mod.Guild = Guild
    discord_mod.Member = Member
    discord_mod.User = User
    discord_mod.Message = Message
    discord_mod.Interaction = Interaction
    discord_mod.ui = ui_mod
    discord_mod.SelectOption = SelectOption
    discord_mod.ext = ext_mod
    discord_mod.app_commands = app_commands_mod
    discord_mod.abc = abc_mod
    abc_mod.User = User

    ui_mod.Item = Item
    ui_mod.Button = Button
    ui_mod.SelectOption = SelectOption
    ui_mod.Select = Select
    ui_mod.ChannelSelect = ChannelSelect
    ui_mod.RoleSelect = RoleSelect
    ui_mod.TextInput = TextInput
    ui_mod.FileUpload = FileUpload
    ui_mod.Label = Label
    ui_mod.TextDisplay = TextDisplay
    ui_mod.Thumbnail = Thumbnail
    ui_mod.Section = Section
    ui_mod.Separator = Separator
    ui_mod.ActionRow = ActionRow
    ui_mod.Container = Container
    ui_mod.View = View
    ui_mod.LayoutView = LayoutView
    ui_mod.Modal = Modal
    ui_mod.button = ui_button

    commands_mod.Cog = Cog
    commands_mod.Bot = Bot
    commands_mod.Context = Context
    commands_mod.command = cmd_deco
    ext_mod.commands = commands_mod
    ext_mod.tasks = tasks_mod

    sys.modules["discord"] = discord_mod
    sys.modules["discord.ui"] = ui_mod
    sys.modules["discord.ext"] = ext_mod
    sys.modules["discord.ext.commands"] = commands_mod
    sys.modules["discord.ext.tasks"] = tasks_mod
    sys.modules["discord.app_commands"] = app_commands_mod
    sys.modules["discord.abc"] = abc_mod

    # core 경량 스텁 (forum_core 및 cogs.forum 테스트용)
    if "core" not in sys.modules:
        import datetime
        import threading

        core_stub = types.ModuleType("core")
        core_stub._DATA_LOCK = threading.RLock()
        core_stub.KST = datetime.timezone(datetime.timedelta(hours=9))
        core_stub.BOT_OWNER_ID = 0
        core_stub._store = {"forum_boards": {}, "forum_posts": {}}

        def _load():
            return copy.deepcopy(core_stub._store)

        def _save(d):
            core_stub._store.clear()
            core_stub._store.update(copy.deepcopy(d))

        def _ensure_dict_path(d, *keys):
            cur = d
            for k in keys:
                if not isinstance(cur.get(k), dict):
                    cur[k] = {}
                cur = cur[k]
            return cur

        def _safe_get_dict(d, *keys):
            cur = d
            for k in keys:
                if not isinstance(cur, dict):
                    return {}
                cur = cur.get(k)
            return cur if isinstance(cur, dict) else {}

        core_stub.load_data = _load
        core_stub.save_data = _save
        core_stub.get_cached_data_ro = lambda: core_stub._store
        core_stub.as_dict = lambda v: v if isinstance(v, dict) else {}
        core_stub.coerce_dict_like = lambda v: v if isinstance(v, dict) else {}
        core_stub.ensure_dict_path = _ensure_dict_path
        core_stub.safe_get_dict = _safe_get_dict
        core_stub.SafeView = View
        core_stub.SafeLayoutView = LayoutView
        core_stub.SafeModal = Modal
        async def _stub_send_v2(target, content=None, **kw):
            send_kw = dict(kw)
            if content is not None:
                send_kw["content"] = content
            if hasattr(target, "send") and callable(target.send):
                return await target.send(**send_kw)
            if hasattr(target, "send_message") and callable(target.send_message):
                return await target.send_message(**send_kw)
            return await target(**send_kw)

        async def _stub_edit_v2(target, **kw):
            if hasattr(target, "edit") and callable(target.edit):
                return await target.edit(**kw)
            if hasattr(target, "edit_message") and callable(target.edit_message):
                return await target.edit_message(**kw)
            return await target(**kw)

        core_stub.safe_defer = AsyncMock()
        core_stub.safe_send_response = AsyncMock()
        core_stub.safe_edit_response = AsyncMock()
        core_stub.send_v2 = AsyncMock(side_effect=_stub_send_v2)
        core_stub.edit_v2 = AsyncMock(side_effect=_stub_edit_v2)
        core_stub.sanitize_attachment_filename = lambda name: (name or "file.bin").replace("/", "_")
        core_stub.strip_v2_collapsible_plain_text = lambda text, max_len=100, strip_trailing_colon=False: str(text or "").strip()[:max_len]
        core_stub.summarize_v2_collapsible_description = lambda text, max_len=80: (str(text or "").splitlines()[0] if str(text or "").strip() else "")[:max_len]

        def _stub_split_sections(md):
            lines = str(md or "").splitlines()
            lead, secs, cur_h, cur_b = [], [], None, []
            for ln in lines:
                s = ln.strip()
                if s.startswith("### "):
                    if cur_h is not None:
                        secs.append((cur_h, "\n".join(cur_b).strip()))
                    cur_h, cur_b = s[4:].strip(), []
                elif cur_h is None:
                    lead.append(ln)
                else:
                    cur_b.append(ln)
            if cur_h is not None:
                secs.append((cur_h, "\n".join(cur_b).strip()))
            return "\n".join(lead).strip(), secs

        core_stub._split_v2_description_sections = _stub_split_sections
        sys.modules["core"] = core_stub
    return False


HAS_REAL_DISCORD = _ensure_discord_available()

import discord  # noqa: E402
import core  # noqa: E402
import forum_core  # noqa: E402
from cogs import forum as forum_cog  # noqa: E402


class TestForumCoreEngine(unittest.TestCase):
    def setUp(self):
        self.store = {"forum_boards": {}, "forum_posts": {}}
        self.p_load = patch.object(core, "load_data", side_effect=lambda: copy.deepcopy(self.store))
        self.p_save = patch.object(core, "save_data", side_effect=self._save)
        self.p_ro = patch.object(core, "get_cached_data_ro", side_effect=lambda: self.store)
        self.p_load.start()
        self.p_save.start()
        self.p_ro.start()
        forum_core._POST_COOLDOWNS.clear()

    def tearDown(self):
        self.p_load.stop()
        self.p_save.stop()
        self.p_ro.stop()

    def _save(self, d):
        self.store.clear()
        self.store.update(copy.deepcopy(d))

    def test_board_crud_and_duplicate_channel_guard(self):
        ok, _, b1 = forum_core.create_board(1001, channel_id=5001, name="질문 게시판", tag_preset="general")
        self.assertTrue(ok and b1 is not None)
        self.assertEqual(b1["channel_id"], 5001)
        self.assertGreaterEqual(len(b1["tags"]), 4)

        # 동일 채널 중복 생성 차단
        ok_dup, msg_dup, b_dup = forum_core.create_board(1001, channel_id=5001, name="중복")
        self.assertFalse(ok_dup)
        self.assertIsNone(b_dup)
        self.assertIn("이미", msg_dup)

        # 채널 조회
        found = forum_core.get_board_by_channel(1001, 5001)
        self.assertIsNotNone(found)
        self.assertEqual(found["id"], b1["id"])

        # 설정 업데이트 + 스냅/클램핑 검증
        updated = forum_core.update_board(
            1001,
            b1["id"],
            require_tag=True,
            forum_only_mode=True,
            auto_archive_minutes=99999,
            cooldown_seconds=99999,
            slowmode_seconds=-5,
        )
        self.assertTrue(updated["require_tag"])
        self.assertTrue(updated["forum_only_mode"])
        self.assertEqual(updated["auto_archive_minutes"], 10080)
        self.assertEqual(updated["cooldown_seconds"], 3600)
        self.assertEqual(updated["slowmode_seconds"], 0)

        # 게시판 설정 삭제 (기존 스레드 기록은 보존)
        forum_core.create_post_record(
            1001,
            board_id=b1["id"],
            thread_id=9001,
            channel_id=5001,
            post_no=1,
            author_id=777,
            author_name="유저",
            title="제목",
            body="본문",
        )
        self.assertEqual(len(forum_core.list_posts(1001, board_id=b1["id"])), 1)
        ok_del, _, _ = forum_core.delete_board(1001, b1["id"])
        self.assertTrue(ok_del)
        self.assertEqual(len(forum_core.list_boards(1001)), 0)

    def test_board_max_cap_enforced(self):
        for i in range(forum_core.MAX_BOARDS_PER_GUILD):
            ok, _, b = forum_core.create_board(2001, channel_id=6000 + i, name=f"포럼 {i}")
            self.assertTrue(ok and b is not None)
        ok_over, msg_over, b_over = forum_core.create_board(2001, channel_id=9999, name="초과")
        self.assertFalse(ok_over)
        self.assertIsNone(b_over)
        self.assertIn("최대", msg_over)

    def test_tag_crud_presets_cap_and_cascade_removal(self):
        ok, _, b = forum_core.create_board(1001, channel_id=5010, name="게임 포럼", tag_preset="none")
        self.assertTrue(ok)
        self.assertEqual(len(b["tags"]), 0)

        ok1, _, b = forum_core.add_board_tag(1001, b["id"], name="공략", emoji="📖", mod_only=False)
        self.assertTrue(ok1)
        ok_dup, _, _ = forum_core.add_board_tag(1001, b["id"], name="공략", emoji="📖")
        self.assertFalse(ok_dup)

        tag_id = b["tags"][0]["id"]
        forum_core.create_post_record(
            1001,
            board_id=b["id"],
            thread_id=9101,
            channel_id=5010,
            post_no=1,
            author_id=777,
            author_name="유저",
            title="보스 공략",
            body="본문",
            tag_ids=[tag_id],
        )

        # 태그 삭제 시 게시글의 tag_ids에서도 안전하게 정리됨
        ok_rm, _, _ = forum_core.remove_board_tag(1001, b["id"], tag_id)
        self.assertTrue(ok_rm)
        post_after = forum_core.get_post(1001, 9101)
        self.assertEqual(post_after["tag_ids"], [])

        # 프리셋 적용 + 최대 12개 상한 확인
        ok_pre, _, b = forum_core.apply_tag_preset(1001, b["id"], "game")
        self.assertTrue(ok_pre)
        self.assertEqual(len(b["tags"]), len(forum_core.TAG_PRESETS["game"][1]))
        for idx in range(forum_core.MAX_TAGS_PER_BOARD - len(b["tags"])):
            ok_add, _, _ = forum_core.add_board_tag(1001, b["id"], name=f"추가{idx}")
            self.assertTrue(ok_add)
        ok_cap, _, _ = forum_core.add_board_tag(1001, b["id"], name="초과태그")
        self.assertFalse(ok_cap)

    def test_post_numbering_rollback_upvotes_solved_pin_cap_and_filter_sort(self):
        _, _, b = forum_core.create_board(1001, channel_id=5020, name="자유 포럼", tag_preset="general")
        q_tag_id = b["tags"][0]["id"]

        # 번호 예약 & 실패 시 롤백
        n1 = forum_core.reserve_next_post_number(1001, b["id"])
        self.assertEqual(n1, 1)
        forum_core.rollback_post_number(1001, b["id"], n1)
        n1_retry = forum_core.reserve_next_post_number(1001, b["id"])
        self.assertEqual(n1_retry, 1)

        p1 = forum_core.create_post_record(
            1001,
            board_id=b["id"],
            thread_id=8001,
            channel_id=5020,
            post_no=1,
            author_id=101,
            author_name="민수",
            title="파이썬 질문",
            body="스레드 에러 문의",
            tag_ids=[q_tag_id],
        )
        p2 = forum_core.create_post_record(
            1001,
            board_id=b["id"],
            thread_id=8002,
            channel_id=5020,
            post_no=2,
            author_id=102,
            author_name="지영",
            title="인기 팁 공유",
            body="디스코드 꿀팁",
            tag_ids=[],
        )
        self.assertEqual(p1["post_no"], 1)
        self.assertEqual(p2["post_no"], 2)

        # 추천 토글 (중복 불가 + 취소 가능)
        ok_u1, added, cnt, _ = forum_core.toggle_post_upvote(1001, 8002, 501)
        self.assertTrue(ok_u1 and added and cnt == 1)
        ok_u2, added2, cnt2, _ = forum_core.toggle_post_upvote(1001, 8002, 502)
        self.assertTrue(ok_u2 and added2 and cnt2 == 2)
        ok_u3, removed, cnt3, _ = forum_core.toggle_post_upvote(1001, 8002, 501)
        self.assertTrue(ok_u3 and (not removed) and cnt3 == 1)

        # 해결 완료 토글
        ok_s, new_st, _ = forum_core.toggle_post_solved(1001, 8001)
        self.assertTrue(ok_s and new_st == "solved")

        # 댓글 카운트 증가
        forum_core.record_thread_reply(1001, 8001)
        forum_core.record_thread_reply(1001, 8001)
        self.assertEqual(forum_core.get_post(1001, 8001)["reply_count"], 2)

        # 상단 고정 최대 5개 상한 검증
        for idx in range(forum_core.MAX_PINNED_POSTS_PER_BOARD):
            tid = 8100 + idx
            forum_core.create_post_record(
                1001,
                board_id=b["id"],
                thread_id=tid,
                channel_id=5020,
                post_no=10 + idx,
                author_id=103,
                author_name="관리자",
                title=f"공지 {idx}",
                body="내용",
            )
            ok_pin, _, is_p, _ = forum_core.toggle_post_pinned(1001, tid)
            self.assertTrue(ok_pin and is_p)
        ok_over_pin, msg_over_pin, _, _ = forum_core.toggle_post_pinned(1001, 8002)
        self.assertFalse(ok_over_pin)
        self.assertIn("최대", msg_over_pin)

        # 필터 & 정렬 & #번호 검색
        all_posts = forum_core.list_posts(1001, board_id=b["id"])
        by_num = forum_core.filter_and_sort_posts(all_posts, query="#1")
        self.assertEqual([p["thread_id"] for p in by_num], [8001])

        by_tag = forum_core.filter_and_sort_posts(all_posts, tag_id=q_tag_id)
        self.assertEqual([p["thread_id"] for p in by_tag], [8001])

        by_solved = forum_core.filter_and_sort_posts(all_posts, status="solved")
        self.assertEqual([p["thread_id"] for p in by_solved], [8001])

        # 최신순은 고정글이 항상 상단, 추천순은 추천 1위(8002)가 맨 앞
        by_latest = forum_core.filter_and_sort_posts(all_posts, sort_by="latest")
        self.assertTrue(all(p["pinned"] for p in by_latest[:5]))
        by_up = forum_core.filter_and_sort_posts(all_posts, sort_by="upvotes")
        self.assertEqual(by_up[0]["thread_id"], 8002)

        stats = forum_core.get_board_stats(1001, b["id"])
        self.assertEqual(stats["total"], 7)
        self.assertEqual(stats["solved"], 1)
        self.assertEqual(stats["pinned"], 5)
        self.assertEqual(stats["total_replies"], 2)
        self.assertEqual(stats["total_upvotes"], 1)

    def test_thread_name_strict_100_char_limit_and_archive_fallback(self):
        board = {"tags": [{"id": "t1", "name": "버그제보", "emoji": "🐛"}]}
        long_title = "가" * 120
        name = forum_core.build_thread_name(
            {
                "title": long_title,
                "post_no": 1234,
                "tag_ids": ["t1"],
                "status": "solved",
            },
            board=board,
        )
        self.assertLessEqual(len(name), 100)
        self.assertTrue(name.startswith("[해결] [버그제보]"))
        self.assertTrue(name.endswith("(#1234)"))

        self.assertEqual(forum_core.archive_duration_fallback_chain(10080), (10080, 4320, 1440, 60))
        self.assertEqual(forum_core.archive_duration_fallback_chain(4320), (4320, 1440, 60))
        self.assertEqual(forum_core.archive_duration_fallback_chain(1440), (1440, 60))
        self.assertEqual(forum_core.archive_duration_fallback_chain(60), (60, 1440))

    def test_post_cooldown_and_manage_permission(self):
        self.assertEqual(forum_core.check_post_cooldown(1001, "b1", 777, 30), (True, 0))
        forum_core.mark_post_cooldown(1001, "b1", 777)
        ok_cd, rem = forum_core.check_post_cooldown(1001, "b1", 777, 30)
        self.assertFalse(ok_cd)
        self.assertGreater(rem, 0)
        self.assertLessEqual(rem, 30)

        post = {"author_id": 777}
        self.assertTrue(forum_core.can_manage_post(777, post, is_mod=False))
        self.assertFalse(forum_core.can_manage_post(888, post, is_mod=False))
        self.assertTrue(forum_core.can_manage_post(888, post, is_mod=True))


class TestForumCogFlowsAndInvariants(unittest.TestCase):
    def setUp(self):
        self.store = {"forum_boards": {}, "forum_posts": {}}
        self.p_load = patch.object(core, "load_data", side_effect=lambda: copy.deepcopy(self.store))
        self.p_save = patch.object(core, "save_data", side_effect=self._save)
        self.p_ro = patch.object(core, "get_cached_data_ro", side_effect=lambda: self.store)
        self.p_load.start()
        self.p_save.start()
        self.p_ro.start()
        forum_core._POST_COOLDOWNS.clear()
        forum_cog._FORUM_POST_INFLIGHT.clear()

    def tearDown(self):
        self.p_load.stop()
        self.p_save.stop()
        self.p_ro.stop()

    def _save(self, d):
        self.store.clear()
        self.store.update(copy.deepcopy(d))

    def test_all_forum_views_construct_with_default_args_and_none_guild(self):
        """CI check_safe_view_registry (guild + DM 복원) 안전성 검증"""
        async def _run():
            views = [
                forum_cog.ForumBoardPanelV2View(),
                forum_cog.ForumPostControlV2View(),
                forum_cog.ForumEditTagsView(),
                forum_cog.ForumPostDeleteConfirmView(),
                forum_cog.ForumPostMoreView(),
                forum_cog.ForumPostBrowserView(),
                forum_cog.ForumTagManageView(),
                forum_cog.ForumChannelPickView(),
                forum_cog.ForumRoleConfigView(),
                forum_cog.ForumBoardDeleteConfirmView(),
                forum_cog.ForumBoardStudioView(),
                forum_cog.ForumQuickWriteView(),
            ]
            for v in views:
                comps = v.to_components()
                self.assertIsInstance(comps, list, f"{type(v).__name__} to_components failed")

        asyncio.run(_run())

    def test_create_post_modal_archive_fallback_and_persistent_upvote(self):
        async def _run():
            _, _, board = forum_core.create_board(
                1001,
                channel_id=5555,
                name="Q&A 포럼",
                tag_preset="general",
            )
            forum_core.update_board(1001, board["id"], auto_archive_minutes=10080, keep_panel_at_bottom=False)
            board = forum_core.get_board(1001, board["id"])

            # Mock thread & channel where 10080 & 4320 fail with HTTP 400 and 1440 succeeds
            thread = MagicMock()
            thread.id = 999001
            thread.mention = "<#999001>"
            ctrl_msg = MagicMock()
            ctrl_msg.id = 999002
            ctrl_msg.pin = AsyncMock()
            thread.send = AsyncMock(return_value=ctrl_msg)
            thread.edit = AsyncMock()
            thread.add_user = AsyncMock()

            attempts = []

            async def _fake_create_thread(**kwargs):
                dur = kwargs.get("auto_archive_duration")
                attempts.append(dur)
                if dur in (10080, 4320):
                    raise discord.HTTPException(
                        types.SimpleNamespace(status=400, reason="Bad Request"),
                        "boost required",
                    )
                return thread

            starter_msg = MagicMock()
            starter_msg.id = 999000
            starter_msg.create_thread = AsyncMock(side_effect=_fake_create_thread)
            starter_msg.delete = AsyncMock()

            channel = MagicMock(spec=discord.TextChannel)
            channel.id = 5555
            channel.name = "qa-forum"
            channel.send = AsyncMock(return_value=starter_msg)
            channel.permissions_for = MagicMock(return_value=discord.Permissions(
                view_channel=True,
                send_messages=True,
                embed_links=True,
                create_public_threads=True,
                send_messages_in_threads=True,
                manage_threads=True,
            ))

            user = MagicMock()
            user.id = 7777
            user.display_name = "테스터"
            user.name = "tester"
            user.roles = []
            user.guild_permissions = discord.Permissions(administrator=False)
            user.display_avatar = MagicMock(url="https://example.com/a.png")

            guild = MagicMock()
            guild.id = 1001
            guild.name = "테스트서버"
            guild.me = MagicMock()
            guild.filesize_limit = 8 * 1024 * 1024
            guild.get_channel = MagicMock(return_value=channel)
            guild.get_thread = MagicMock(return_value=thread)
            guild.get_member = MagicMock(return_value=user)

            inter = MagicMock()
            inter.guild = guild
            inter.user = user
            inter.client = MagicMock()
            inter.followup = MagicMock(send=AsyncMock())
            inter.response = MagicMock(is_done=MagicMock(return_value=False))

            modal = forum_cog.ForumCreatePostModal(board, is_mod=False)
            modal.post_title._value = "스레드 포럼 테스트 글"
            modal.post_body._value = "본문 내용입니다 @everyone"
            if modal.tag_select is not None:
                modal.tag_select._values = [board["tags"][0]["id"]]

            with patch.object(core, "safe_defer", new=AsyncMock()):
                await modal.on_submit(inter)

            # 10080 -> 4320 -> 1440 폴백 확인
            self.assertEqual(attempts, [10080, 4320, 1440])
            # DB 저장 확인
            saved = forum_core.get_post(1001, 999001)
            self.assertIsNotNone(saved)
            self.assertEqual(saved["title"], "스레드 포럼 테스트 글")
            self.assertEqual(saved["post_no"], 1)
            self.assertEqual(saved["header_message_id"], 999002)

            # 봇 재시작 후 영구 버튼 폴백으로 추천 + 해결 완료 토글 검증
            with (
                patch.object(core, "safe_defer", new=AsyncMock()),
                patch.object(forum_cog, "sync_post_displays", new=AsyncMock()),
            ):
                cid_up = forum_cog.make_post_custom_id("upvote", 999001)
                handled = await forum_cog.handle_forum_persistent_component(inter, cid_up)
                self.assertTrue(handled)
                self.assertEqual(forum_core.get_post(1001, 999001)["upvoters"], [7777])

                cid_solve = forum_cog.make_post_custom_id("solve", 999001)
                handled2 = await forum_cog.handle_forum_persistent_component(inter, cid_solve)
                self.assertTrue(handled2)
                self.assertEqual(forum_core.get_post(1001, 999001)["status"], "solved")

        asyncio.run(_run())

    def test_repo_wiring_and_static_ci_checks(self):
        """scripts/ci_check.py 정적 AST · 코그 목록 동기화 · 마크다운 무결성 · 슬래시 11종 불변성 검증"""
        from scripts import ci_check

        ci_check.check_syntax_and_ast()
        ci_check.check_cog_list_sync()
        ci_check.check_discord_markdown_integrity()

        # bot.py / force_resync.py에 cogs.forum 포함 및 순서 일치 확인
        def _extract_list(path: pathlib.Path, var_name: str):
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if isinstance(node, ast.Assign):
                    for t in node.targets:
                        if isinstance(t, ast.Name) and t.id == var_name:
                            return [elt.value for elt in node.value.elts]
            return []

        bot_cogs = _extract_list(BASE_DIR / "bot.py", "ext_list")
        resync_cogs = _extract_list(BASE_DIR / "deploy" / "force_resync.py", "ALL_COG_EXTENSIONS")
        self.assertIn("cogs.forum", bot_cogs)
        self.assertEqual(bot_cogs, resync_cogs)

        # cogs/forum.py V2 버튼 UX 불변식 (Hero CTA / Overflow / 이모지 공백)
        forum_src = (BASE_DIR / "cogs" / "forum.py").read_text(encoding="utf-8")
        tree = ast.parse(forum_src)
        for node in tree.body:
            if isinstance(node, ast.ClassDef):
                base_names = [
                    b.attr if isinstance(b, ast.Attribute) else (b.id if isinstance(b, ast.Name) else "")
                    for b in node.bases
                ]
                if "SafeView" not in base_names:
                    continue
                class_attrs = {}
                btn_count = 0
                for sub in ast.walk(node):
                    if isinstance(sub, ast.Assign):
                        for t in sub.targets:
                            if isinstance(t, ast.Name) and t.id.startswith("_v2_"):
                                class_attrs[t.id] = sub.value
                    if isinstance(sub, ast.Call):
                        fn = ast.unparse(sub.func)
                        if fn.endswith("Button") or fn.endswith(".button"):
                            btn_count += 1
                if btn_count >= 2:
                    self.assertIn("_v2_hero_cta", class_attrs, f"{node.name} missing _v2_hero_cta")
                if btn_count >= 5:
                    self.assertTrue(
                        "_v2_overflow_menus" in class_attrs or "_v2_overflow_mode" in class_attrs,
                        f"{node.name} dense view missing overflow policy",
                    )

    def test_v2_routing_and_schema_regression_guards(self):
        """V2 적용 누락/우회(raw followup.send/channel.send/s_msg.edit), 잘못된 type 24 스키마, edit_v2(response) 오호출 회귀 방지"""
        # 1) cogs/forum.py: V2 우회 전송/수정 및 edit_v2(*.response) 금지
        forum_src = (BASE_DIR / "cogs" / "forum.py").read_text(encoding="utf-8")
        forum_tree = ast.parse(forum_src, filename="cogs/forum.py")
        for node in ast.walk(forum_tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute):
                attr = node.func.attr
                kw_names = {kw.arg for kw in node.keywords if kw.arg}
                if attr in ("send", "edit") and (kw_names & {"embed", "embeds", "view"}):
                    self.fail(f"cogs/forum.py:{node.lineno} bypasses V2 helper via .{attr}({sorted(kw_names)})")
                if attr == "edit_v2" and node.args:
                    arg0 = ast.unparse(node.args[0])
                    self.assertFalse(
                        arg0.endswith(".response"),
                        f"cogs/forum.py:{node.lineno} must use core.safe_edit_response instead of core.edit_v2({arg0})",
                    )

        # 2) cogs/roles.py: type 24 Collapsible은 반드시 core.build_v2_collapsible("items" 규격) 사용
        roles_src = (BASE_DIR / "cogs" / "roles.py").read_text(encoding="utf-8")
        self.assertIn("core.build_v2_collapsible(", roles_src)
        self.assertNotIn('"summary": summary_txt', roles_src)

        # 3) cogs/dday.py, cogs/fishing.py, cogs/music.py, cogs/community.py: SafeView V2 우회 전송 없음 확인
        for rel in ("cogs/dday.py", "cogs/fishing.py", "cogs/music.py"):
            src = (BASE_DIR / rel).read_text(encoding="utf-8")
            tree = ast.parse(src, filename=rel)
            for node in ast.walk(tree):
                if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == "send":
                    kw_names = {kw.arg for kw in node.keywords if kw.arg}
                    if "view" in kw_names:
                        self.fail(f"{rel}:{node.lineno} bypasses V2 via raw .send(..., view=...)")

        comm_src = (BASE_DIR / "cogs" / "community.py").read_text(encoding="utf-8")
        self.assertNotIn("await old_vc.send(", comm_src)
        self.assertIn("await core.edit_v2(live_msg, embed=_build_sticky_embed(cfg), content=None)", comm_src)

        # 4) core.py: is_v2_message 1<<15 비트 감지 및 edit_v2/send_v2 InteractionResponse 지원 확인
        core_src = (BASE_DIR / "core.py").read_text(encoding="utf-8")
        self.assertIn("fval & (1 << 15)", core_src)
        self.assertIn('hasattr(target, "edit_message")', core_src)
        self.assertIn('hasattr(target, "send_message")', core_src)
        if HAS_REAL_DISCORD:
            self.assertTrue(core.is_v2_message(types.SimpleNamespace(flags=types.SimpleNamespace(value=(1 << 15)))))
            self.assertFalse(core.is_v2_message(types.SimpleNamespace(flags=types.SimpleNamespace(components_v2=False, value=(1 << 15)))))

    def test_v2_collapsible_coverage_across_layout_views_and_cogs(self):
        """전 기능 V2 Collapsible(접기) 적용, SafeLayoutView 라우팅, 혼합 description+fields 접기 회귀 검증"""
        board = {
            "id": "b_coll",
            "title": "질문 게시판",
            "description": "자유롭게 질문하세요.",
            "guidelines": "1. 질문 전 검색해 주세요.\n2. 에러 로그를 첨부해 주세요.\n3. 해결되면 해결됨 버튼을 눌러 주세요.\n4. 서로 존중하며 대화해 주세요.",
            "tags": [{"id": "t1", "name": "질문", "emoji": "❓"}],
        }
        pin_post = {"post_no": 1, "thread_id": 1001, "title": "필독 공지", "status": "open", "pinned": True, "tag_ids": ["t1"], "upvoters": [1]}
        rec_post = {"post_no": 2, "thread_id": 1002, "title": "최근 질문", "status": "open", "pinned": False, "tag_ids": ["t1"], "upvoters": []}
        long_body = (
            "문제 발생 개요 요약입니다.\n\n"
            "### 1. 발생 환경\n" + ("환경 상세 설명입니다. " * 16) + "\n\n"
            "### 2. 재현 절차\n" + ("재현 단계 상세입니다. " * 16)
        )
        post_rec = {
            "post_no": 7,
            "thread_id": 2001,
            "board_id": "b_coll",
            "title": "복합 오류 제보",
            "body": long_body,
            "author_id": 42,
            "status": "open",
            "attachment_urls": ["https://example.com/1.png", "https://example.com/2.png"],
        }

        async def _build_views():
            bp_v = forum_cog.ForumBoardPanelV2View(board, guild_name="테스트", pinned_posts=[pin_post], recent_posts=[rec_post])
            pc_v = forum_cog.ForumPostControlV2View(post_rec, board)
            return bp_v, pc_v

        bp_view, pc_view = asyncio.run(_build_views())
        self.assertGreaterEqual(len(getattr(bp_view, "_v2_layout_collapsibles", [])), 2)
        self.assertGreaterEqual(len(getattr(pc_view, "_v2_layout_collapsibles", [])), 2)

        if HAS_REAL_DISCORD:
            prev_enabled = core._V2_COLLAPSIBLE_API_ENABLED
            prev_until = core._V2_COLLAPSIBLE_DISABLED_UNTIL
            core._V2_COLLAPSIBLE_API_ENABLED = True
            core._V2_COLLAPSIBLE_DISABLED_UNTIL = 0.0
            try:
                bp_comps = bp_view.to_components()
                self.assertTrue(core.has_v2_collapsible(bp_comps))
                self.assertLessEqual(core._count_v2_components(bp_comps), 40)
                bp_view._v2_collapsible_disabled = True
                self.assertFalse(core.has_v2_collapsible(bp_view.to_components()))

                pc_comps = pc_view.to_components()
                self.assertTrue(core.has_v2_collapsible(pc_comps))
                self.assertLessEqual(core._count_v2_components(pc_comps), 40)
                pc_view._v2_collapsible_disabled = True
                self.assertFalse(core.has_v2_collapsible(pc_view.to_components()))

                mixed_emb = discord.Embed(
                    title="📊 통합 현황",
                    description=(
                        "상단 핵심 요약입니다.\n\n"
                        "### 1. 진행 현황\n" + ("진행 내역 상세 데이터 " * 8) + "\n\n"
                        "### 2. 예정 일정\n" + ("예정 일정 상세 데이터 " * 8)
                    ),
                )
                mixed_emb.add_field(name="📌 추가 안내", value="상세 확인 후 버튼을 눌러 주세요.")
                v2_mixed = core.build_v2_components_from_payload([mixed_emb], collapsible_mode="all")
                self.assertTrue(core.has_v2_collapsible(v2_mixed))
                self.assertLessEqual(core._count_v2_components(v2_mixed), 40)

                short_emb = discord.Embed(title="간단 카드", description="요약")
                short_emb.add_field(name="항목 A", value="값 A")
                short_emb.add_field(name="항목 B", value="값 B")
                v2_short = core.build_v2_components_from_payload([short_emb])
                self.assertFalse(core.has_v2_collapsible(v2_short))
            finally:
                core._V2_COLLAPSIBLE_API_ENABLED = prev_enabled
                core._V2_COLLAPSIBLE_DISABLED_UNTIL = prev_until

        # 4) core.py 혼합 description+fields 및 SafeLayoutView._apply_layout_collapsibles 존재 검증
        core_src = (BASE_DIR / "core.py").read_text(encoding="utf-8")
        self.assertIn("def _apply_layout_collapsibles(", core_src)
        self.assertIn("len(parsed_fields) <= 2", core_src)

        # 4) 전 cogs/*.py 정적 검증: 모든 SafeLayoutView Collapsible 지원 + 원시 .send/.edit 우회 0건 + 다중 필드 SafeView 누락 0건
        import re
        layout_pat = re.compile(
            r'\.(?:send|edit)\([^)]*view\s*=\s*(?:TicketPanelV2View|TicketWelcomeV2View|TicketCloseSummaryV2View|AnnouncementV2View|SuggestionResultV2View|ReactionRolePanelV2View|ForumBoardPanelV2View|ForumPostControlV2View|v2_view|p_view|welcome_v2|close_v2|board_v2|post_v2)'
        )
        for p in sorted((BASE_DIR / "cogs").glob("*.py")):
            src = p.read_text(encoding="utf-8")
            for idx, line in enumerate(src.splitlines(), 1):
                if layout_pat.search(line) and not any(
                    ok in line for ok in ("core.send_v2", "core.edit_v2", "safe_edit_response", "safe_send_response")
                ):
                    self.fail(f"{p.name}:{idx} bypasses V2 routing for SafeLayoutView: {line.strip()}")
            tree = ast.parse(src, filename=str(p))
            for node in tree.body:
                if not isinstance(node, ast.ClassDef):
                    continue
                bases = [ast.unparse(b) for b in node.bases]
                seg = ast.get_source_segment(src, node) or ""
                if any("SafeLayoutView" in b for b in bases):
                    self.assertTrue(
                        "_v2_layout_collapsibles" in seg or "build_v2_collapsible" in seg,
                        f"{p.name}:{node.name} SafeLayoutView missing V2 Collapsible support",
                    )
                if any("SafeView" in b for b in bases) and seg.count("add_field(") >= 3:
                    self.assertIn(
                        "_v2_collapsible_mode",
                        seg,
                        f"{p.name}:{node.name} multi-field SafeView missing _v2_collapsible_mode",
                    )


if __name__ == "__main__":
    unittest.main()
