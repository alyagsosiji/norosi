"""
cogs/dashboard.py - norosi 통합 설정 (/설정) 컨트롤 허브 (Component V2 스타일 계층형 내비게이션 & 통합 페이지네이션)
- 1단계 (홈): [🌐 일반] · [⚙️ 고급] · [🎮 미니게임] · [👤 개인] 4대 메인 카테고리 버튼 + 개인 커스텀 즐겨찾기 단축바 + 통합 페이지네이션
- 2단계 (카테고리 내부): 카테고리별 세부 기능 버튼 (페이지당 6~7개, 총 15페이지 · 93개 기능) + [⬅️ 뒤로가기] + [◀ 이전 / 📄 현재·통합 / 다음 ▶]
- 3단계 (세부 제어판): 도감/랭킹/티켓/픽업/백업/초기화 등 하위 버튼 패널 + [⬅️ 뒤로가기] + [🏠 설정 홈으로]
- 권한 3단계 완벽 분리: [👤 일반 이용자] / [🛡️ 서버 관리자] / [👑 봇 주인] 배지 표시 및 서버 측 이중 권한 검증
"""

import os
import re
import copy
import random
import asyncio
import datetime
import discord
from discord.ext import commands
from discord import app_commands
from typing import Optional, Callable, Awaitable, List, Dict, Any, Tuple

import core
import genshin_core
import hsr_core
import fishing_core
import economy_core
import life_core
import other_life_core
import community_core
import routine_core

from cogs import (
    gacha,
    genshin,
    hsr,
    fishing,
    economy,
    life,
    other_life,
    community,
    dday,
    music,
    roles,
    logger,
    stats,
    emoji_upscale,
    routine,
    help as help_cog,
)


# ==========================================
# 권한 등급 상수 및 헬퍼 함수
# ==========================================
PERM_USER = "user"      # 👤 일반 이용자 (누구나 사용 가능)
PERM_ADMIN = "admin"    # 🛡️ 서버 관리자 (Administrator / Manage Guild / Manage Roles / Manage Channels / Manage Messages)
PERM_OWNER = "owner"    # 👑 봇 주인 (Bot Owner 전용 시스템/글로벌 픽업/백업/터미널 제어)

PERM_BADGES = {
    PERM_USER: "👤 일반 이용자",
    PERM_ADMIN: "🛡️ 서버 관리자 전용",
    PERM_OWNER: "👑 봇 주인 전용",
}

PERM_SHORT_BADGES = {
    PERM_USER: "👤일반",
    PERM_ADMIN: "🛡️관리자",
    PERM_OWNER: "👑봇주인",
}

CATEGORY_ORDER = ["general", "advanced", "minigame", "personal"]

CATEGORY_INFO = {
    "general": {
        "label": "🌐 일반",
        "title": "🌐 일반 설정 & 공통 기능",
        "emoji": "🌐",
        "perm_summary": "👤 일반 이용자",
        "color": (0, 204, 221),
        "short_desc": "출석체크 · 달력 · D-Day · 생일 · 프로세카 미래시 · 음악 · 날씨 · 서버통계 · 채팅·음성 랭크 · 파티모집",
    },
    "advanced": {
        "label": "⚙️ 고급",
        "title": "⚙️ 고급 설정 (관리자 · 봇 주인)",
        "emoji": "⚙️",
        "perm_summary": "🛡️ 서버 관리자 (1~3p)  ·  👑 봇 주인 (4p)",
        "color": (237, 66, 69),
        "short_desc": "기능ON/OFF · 자동역할 · 역할전체지급/반응역할 · 공지 · 1:1티켓 · 카운트다운 · 임시음성방 · 고정글 · 링크보정 · 레이드방어 · 업스케일 · 감사로그 · 환영배너 · 청소 · 잠수감사 · D-Day/음악스케줄 · 초기화 · 백업 · 픽업",
    },
    "minigame": {
        "label": "🎮 미니게임",
        "title": "🎮 미니게임 & 가챠 · 생활",
        "emoji": "🎮",
        "perm_summary": "👤 일반 이용자",
        "color": (87, 242, 135),
        "short_desc": "프로세카 · 원신 · 스타레일 · 낚시 & 대회 · 농장/펫/요리 · 타인의 삶 · 끝말잇기 · 룰렛 · 도감/랭킹",
    },
    "personal": {
        "label": "👤 개인",
        "title": "👤 개인 설정 & 보관함",
        "emoji": "👤",
        "perm_summary": "👤 일반 이용자",
        "color": (155, 89, 182),
        "short_desc": "프로필카드 · 오시 · 칭호/배지 · 송금 · 보관함 & 덱/파티 · 식사추천 · 오늘목표 · 집중모드 · 비밀디데이 · 파트너",
    },
}

# 3단계 세부 제어판(sub_mode) → 직속 부모 (카테고리, 페이지 인덱스) 매핑
# 봇 재시작·구버전 메시지 복구 시에도 홈이 아닌 직전 부모 페이지로 복귀하도록 보장합니다.
SUB_MODE_PARENT_MAP: Dict[str, Tuple[str, int]] = {
    "admin_dday": ("advanced", 2),
    "admin_music_sched": ("advanced", 2),
    "admin_reset": ("advanced", 2),
    "admin_roles": ("advanced", 0),
    "admin_sticky": ("advanced", 1),
    "admin_ticket": ("advanced", 0),
    "bday_partner": ("personal", 2),
    "fishing_personal": ("personal", 1),
    "gi_banner_hub": ("minigame", 1),
    "gi_personal": ("personal", 1),
    "hsr_banner_hub": ("minigame", 1),
    "hsr_personal": ("personal", 1),
    "life_personal_hub": ("minigame", 2),
    "meal_recommendation": ("personal", 2),
    "music_voice": ("general", 1),
    "owner_backup_sync": ("advanced", 3),
    "owner_fishing_banner": ("advanced", 3),
    "owner_gi_pickup": ("advanced", 3),
    "owner_hsr_pickup": ("advanced", 3),
    "owner_sekai_pickup": ("advanced", 3),
    "owner_terminal": ("advanced", 3),
    "pokedex_hub": ("minigame", 3),
    "ranking_hub": ("minigame", 3),
    "relay_novel": ("general", 2),
    "sekai_deck": ("personal", 1),
    "sekai_pull_hub": ("minigame", 0),
    "sekai_schedule": ("general", 0),
}

_NAV_CAT_TO_CODE: Dict[str, str] = {
    "home": "h",
    "general": "g",
    "advanced": "a",
    "minigame": "m",
    "personal": "p",
}
_NAV_CODE_TO_CAT: Dict[str, str] = {v: k for k, v in _NAV_CAT_TO_CODE.items()}

_MEAL_RECOMMENDATION_OPTIONS: dict[str, tuple[str, ...]] = {
    "breakfast": (
        "토스트", "김밥", "편의점 삼각김밥", "샌드위치", "죽", "콩나물국밥",
        "북엇국과 밥", "계란밥", "오트밀", "시리얼과 우유", "요거트와 과일",
        "베이글", "바나나와 우유", "주먹밥", "떡국", "만둣국",
        "감자수프와 빵", "스크램블에그와 식빵", "김치볶음밥", "컵라면",
    ),
    "lunch": (
        "제육볶음 백반", "김치찌개", "순두부찌개", "된장찌개 백반", "비빔밥",
        "돈까스", "짜장면", "짬뽕", "쌀국수", "마라탕", "냉면", "칼국수",
        "부대찌개", "카레라이스", "불고기 덮밥", "김밥과 라면", "회덮밥",
        "샤브샤브", "치킨마요 덮밥", "햄버거",
    ),
    "dinner": (
        "삼겹살", "치킨", "닭갈비", "찜닭", "감자탕", "곱창구이", "족발과 보쌈",
        "생선구이 백반", "불고기", "갈비찜", "초밥", "피자", "파스타",
        "마라샹궈", "아귀찜", "샤브샤브", "부대찌개", "닭볶음탕",
        "김치볶음밥", "떡볶이와 튀김",
    ),
}


def detect_user_perm_tier_sync(user: Optional[discord.abc.User], guild: Optional[discord.Guild]) -> str:
    """동기 컨텍스트(임베드/버튼 렌더링)에서 호출자의 권한 등급(owner / admin / user) 판별"""
    if not user:
        return PERM_USER
    if core.BOT_OWNER_ID and user.id == core.BOT_OWNER_ID:
        return PERM_OWNER
    extra_owners = os.getenv("BOT_OWNER_IDS", "")
    if extra_owners:
        try:
            owner_ids = {int(x.strip()) for x in extra_owners.split(",") if x.strip().isdigit()}
            if user.id in owner_ids:
                return PERM_OWNER
        except Exception:
            pass
    if guild:
        if getattr(guild, "owner_id", None) == user.id:
            return PERM_ADMIN
        perms = getattr(user, "guild_permissions", None)
        if perms and (
            perms.administrator
            or perms.manage_guild
            or perms.manage_roles
            or perms.manage_channels
            or perms.manage_messages
        ):
            return PERM_ADMIN
    return PERM_USER


# ==========================================
# 📝 대시보드 전용 보조 모달 & 선택 뷰
# ==========================================
class DashboardDDayAddModal(core.SafeModal, title="📅 새 D-Day 일정 & 전광판 채널 등록"):
    _modal_intro = '새 D-Day 일정을 등록하고 필요 시 자동 갱신 전광판 채널을 함께 생성합니다.'
    _modal_field_descriptions = {
        'd_name': '표시할 D-Day 일정 이름을 입력하세요.',
        'd_date': '목표 날짜를 YYYY-MM-DD 형식으로 입력하세요.',
        'd_emoji': '일정 앞에 표시할 이모지입니다. (선택)',
        'd_options': '음력·매년 반복·D+1 등 추가 옵션을 입력하세요. (선택)',
        'd_make_channel': '체크하면 실시간 전광판 음성 채널을 자동으로 생성합니다.',
    }
    def __init__(self, dashboard_view: "MasterDashboardView"):
        super().__init__()
        self.dashboard_view = dashboard_view
        self.d_name = discord.ui.TextInput(
            placeholder="예: 기말고사, 프로세카 주년, 자격증 시험",
            required=True,
            max_length=40,
        )
        self.d_date = discord.ui.TextInput(
            placeholder="예: 2026-12-25",
            required=True,
            max_length=10,
        )
        self.d_emoji = discord.ui.TextInput(
            placeholder="예: 🌠, 🔥, 🎂, 🎯",
            required=False,
            default="🌠",
            max_length=5,
        )
        self.d_options = discord.ui.CheckboxGroup(
            required=False,
            options=[
                discord.CheckboxGroupOption(label="지나간 날짜 +1일 (D+1 기준)", value="plus_one"),
                discord.CheckboxGroupOption(label="매년 자동 반복", value="repeat"),
            ],
        )
        self.d_make_channel = discord.ui.Checkbox(default=True)
        self.add_item(discord.ui.Label(text="D-Day 일정 이름", component=self.d_name))
        self.add_item(discord.ui.Label(text="목표 날짜 (YYYY-MM-DD)", component=self.d_date))
        self.add_item(discord.ui.Label(text="대표 이모지 (선택)", component=self.d_emoji))
        self.add_item(discord.ui.Label(text="일정 계산 옵션 (선택)", component=self.d_options))
        self.add_item(discord.ui.Label(
            text="전광판 음성채널 자동 생성",
            description="체크 시 실시간 카운트다운 음성채널을 함께 만듭니다",
            component=self.d_make_channel,
        ))

    async def on_submit(self, interaction: discord.Interaction):
        name_val = self.d_name.value.strip()
        date_val = self.d_date.value.strip()
        emoji_val = self.d_emoji.value.strip() or "🌠"
        opts = set(self.d_options.values or [])
        use_plus_one = "plus_one" in opts
        use_repeat = "repeat" in opts
        make_channel = bool(self.d_make_channel.value)

        try:
            datetime.datetime.strptime(date_val, "%Y-%m-%d")
        except ValueError:
            await core.safe_send_response(
                interaction,
                "❌ 날짜 형식이 올바르지 않습니다. `YYYY-MM-DD` (예: `2026-12-25`) 형식으로 입력해 주세요.",
                ephemeral=True,
            )
            return

        bot_ref = self.dashboard_view.bot or interaction.client
        dday_cog = next((c for c in bot_ref.cogs.values() if hasattr(c, "_create_or_update_dday")), None)
        if dday_cog:
            if make_channel and interaction.guild is not None:
                from cogs.dday import DDayCategoryPickView
                pick_view = DDayCategoryPickView(
                    bot_instance=bot_ref,
                    user=interaction.user,
                    guild=interaction.guild,
                    pending_dday={
                        "name": name_val,
                        "date": date_val,
                        "emoji": emoji_val,
                        "repeat": use_repeat,
                        "plus_one": use_plus_one,
                    },
                    parent_view=self.dashboard_view,
                    mode="create",
                )
                await core.safe_send_response(
                    interaction,
                    embed=pick_view.build_embed(),
                    view=pick_view,
                    ephemeral=True,
                )
                return

            await dday_cog._create_or_update_dday(
                interaction,
                이름=name_val,
                날짜=date_val,
                카테고리=None,
                이모지=emoji_val,
                시작일=None,
                매년반복=use_repeat,
                채널생성=False,
                플러스1=use_plus_one,
            )
            self.dashboard_view.data = await asyncio.to_thread(core.load_data)
            self.dashboard_view.refresh_components()
            if self.dashboard_view.message:
                try:
                    await core.edit_v2(self.dashboard_view.message, embed=self.dashboard_view.build_current_embed(),
                        view=self.dashboard_view,)
                except Exception:
                    pass
            return

        await core.safe_defer(interaction, ephemeral=True)
        try:
            datetime.datetime.strptime(date_val, "%Y-%m-%d")
        except ValueError:
            await interaction.followup.send(
                "❌ 날짜 형식이 올바르지 않습니다. `YYYY-MM-DD` (예: `2026-12-25`) 형식으로 입력해 주세요.",
                ephemeral=True,
            )
            return

        def _save_dday():
            with core._DATA_LOCK:
                data = core.load_data()
                ddays_dict = core.ensure_dict_path(data, "ddays")
                s_key = core.resolve_dday_storage_key(ddays_dict, name_val, interaction.guild_id)
                existing = core.as_dict(ddays_dict.get(s_key))
                ddays_dict[s_key] = {
                    "display_name": name_val,
                    "date": date_val,
                    "start_date": existing.get("start_date") or min(core.get_today_str(), date_val),
                    "emoji": emoji_val,
                    "channel_id": existing.get("channel_id"),
                    "category_id": existing.get("category_id"),
                    "guild_id": interaction.guild_id or existing.get("guild_id"),
                    "repeat": use_repeat,
                    "plus_one": use_plus_one,
                }
                core.save_data(data)
                return data

        data = await asyncio.to_thread(_save_dday)
        _, dday_str = core.get_dday_info(date_val, plus_one=use_plus_one)
        self.dashboard_view.data = data
        self.dashboard_view.refresh_components()
        await interaction.followup.send(
            f"✅ **{emoji_val} {name_val}** 일정이 성공적으로 등록되었습니다! (현재 상태: **`{dday_str}`**)",
            ephemeral=True,
        )


class DashboardPomodoroModal(core.SafeModal, title="⏳ 뽀모도로 집중모드 타이머 시작"):
    _modal_intro = "집중·휴식 시간과 반복 횟수를 정하면 단계별로 자동 알림을 보내드립니다."
    _modal_field_descriptions = {
        "focus_min": "한 세션당 집중할 시간(분)입니다. 기본값 25분",
        "break_min": "집중 후 쉬는 시간(분)입니다. 기본값 5분",
        "cycles": "총 반복할 사이클 수입니다. (1~8회)",
    }
    focus_min = discord.ui.TextInput(
        label="집중 시간 (분, 1~180)",
        placeholder="예: 25",
        default="25",
        required=True,
        max_length=3,
    )
    break_min = discord.ui.TextInput(
        label="휴식 시간 (분, 1~60)",
        placeholder="예: 5",
        default="5",
        required=True,
        max_length=2,
    )
    cycles = discord.ui.TextInput(
        label="반복 세트 수 (1~10)",
        placeholder="예: 4",
        default="2",
        required=True,
        max_length=2,
    )

    def __init__(self, bot: commands.Bot):
        super().__init__()
        self.bot = bot

    async def on_submit(self, interaction: discord.Interaction):
        try:
            f_m = max(1, min(180, int(self.focus_min.value.strip())))
            b_m = max(1, min(60, int(self.break_min.value.strip())))
            c_cnt = max(1, min(10, int(self.cycles.value.strip())))
        except ValueError:
            await core.safe_send_response(interaction, "❌ 시간과 세트 수는 숫자로만 입력해 주세요.", ephemeral=True)
            return

        target_cog = next((c for c in self.bot.cogs.values() if hasattr(c, "pomodoro_cmd")), None)
        if target_cog:
            choice_start = app_commands.Choice(name="▶️ 집중모드 시작", value="start")
            await target_cog.pomodoro_cmd.callback(
                target_cog,
                interaction,
                동작=choice_start,
                집중시간=f_m,
                휴식시간=b_m,
                세트수=c_cnt,
                음성채널=None,
            )
        else:
            await core.safe_send_response(interaction, "❌ 집중모드 모듈을 찾을 수 없습니다.", ephemeral=True)


class DashboardHardcoreStudyModal(core.SafeModal, title="🔥 하드코어 스터디 타이머 시작"):
    _modal_intro = '목표와 시간을 정해 하드코어 집중 스터디 타이머를 즉시 시작합니다.'
    _modal_field_descriptions = {
        'study_goal': '이번 집중 스터디에서 달성할 목표를 입력하세요.',
        'target_min': '총 집중할 목표 시간(분)을 숫자로 입력하세요.',
        'voice_opts': '음성 채널 마이크 음소거 등 집중 옵션을 선택하세요.',
    }
    def __init__(self, bot: commands.Bot):
        super().__init__()
        self.bot = bot
        self.study_goal = discord.ui.TextInput(
            placeholder="예: 자격증 기출 2회독 / 알고리즘 코딩 / 시험 공부",
            default="자격증 / 집중 코딩",
            required=True,
            max_length=60,
        )
        self.target_min = discord.ui.TextInput(
            placeholder="예: 100 (50분 집중 + 10분 휴식 사이클)",
            default="100",
            required=True,
            max_length=3,
        )
        self.voice_opts = discord.ui.CheckboxGroup(
            required=False,
            options=[
                discord.CheckboxGroupOption(label="🔊 음성 채널 TTS 안내 켜기", value="tts", default=True),
                discord.CheckboxGroupOption(label="🔇 집중 시간 자동 서버 음소거", value="mute", default=True),
            ],
        )
        self.add_item(discord.ui.Label(text="오늘의 집중 스터디 목표", component=self.study_goal))
        self.add_item(discord.ui.Label(text="목표 집중 시간 (분, 50~600)", component=self.target_min))
        self.add_item(discord.ui.Label(text="음성 안내 & 자동 음소거 옵션", component=self.voice_opts))

    async def on_submit(self, interaction: discord.Interaction):
        try:
            t_min = max(50, min(600, int(self.target_min.value.strip())))
        except ValueError:
            t_min = 100
        opts = set(self.voice_opts.values or [])
        use_tts = "tts" in opts
        use_mute = "mute" in opts

        target_cog = next((c for c in self.bot.cogs.values() if hasattr(c, "hardcore_study_cmd")), None)
        if target_cog:
            choice_start = app_commands.Choice(name="🔥 하드코어 스터디 시작", value="start")
            await target_cog.hardcore_study_cmd.callback(
                target_cog,
                interaction,
                동작=choice_start,
                목표=self.study_goal.value.strip() or "자격증 / 집중 코딩",
                목표시간=t_min,
                음성채널=None,
                음성안내=use_tts,
                자동음소거=use_mute,
            )
        else:
            await core.safe_send_response(interaction, "❌ 스터디 모듈을 찾을 수 없습니다.", ephemeral=True)


class DashboardInactiveAuditModal(core.SafeModal, title="👻 비활성(잠수) 유저 스캔"):
    _modal_intro = '일정 기간 활동이 없는 비활성(잠수) 멤버를 스캔할 기준 기간을 선택합니다.'
    _modal_field_descriptions = {
        'days_radio': '마지막 활동 이후 경과 일수 기준을 선택하세요.',
    }
    def __init__(self, bot: commands.Bot):
        super().__init__()
        self.bot = bot
        self.days_radio = discord.ui.RadioGroup(
            required=True,
            options=[
                discord.RadioGroupOption(label="최근 7일 이상 미활동", value="7"),
                discord.RadioGroupOption(label="최근 14일 이상 미활동", value="14"),
                discord.RadioGroupOption(label="최근 30일 이상 미활동 (권장)", value="30", default=True),
                discord.RadioGroupOption(label="최근 60일 이상 미활동", value="60"),
                discord.RadioGroupOption(label="최근 90일 이상 미활동", value="90"),
            ],
        )
        self.add_item(discord.ui.Label(text="비활성 기준 미활동 일수", component=self.days_radio))

    async def on_submit(self, interaction: discord.Interaction):
        try:
            d_val = max(1, min(365, int(self.days_radio.value or 30)))
        except (TypeError, ValueError):
            d_val = 30

        target_cog = next((c for c in self.bot.cogs.values() if hasattr(c, "inactive_users_cmd")), None)
        if target_cog:
            choice_days = app_commands.Choice(name=f"⏳ 최근 {d_val}일 이상 미활동", value=d_val)
            await target_cog.inactive_users_cmd.callback(target_cog, interaction, 기준일수=choice_days)
        else:
            await core.safe_send_response(interaction, "❌ 감사 모듈을 찾을 수 없습니다.", ephemeral=True)


class DashboardMessagePurgeModal(core.SafeModal, title="🧹 채널 메시지 조건부 일괄 청소"):
    _modal_intro = '개수·유형·대상 유저·키워드 조건에 맞는 메시지를 일괄 삭제합니다.'
    _modal_field_descriptions = {
        'count_input': '검사 및 삭제할 최대 메시지 개수를 숫자로 입력하세요.',
        'filter_radio': '삭제할 메시지 필터 유형을 선택하세요.',
        'user_select': '특정 유저의 메시지만 삭제할 때 선택하세요. (선택)',
        'keyword_input': '특정 단어가 포함된 메시지만 삭제할 때 입력하세요. (선택)',
        'protect_pinned': '체크 시 고정된 중요 메시지는 삭제하지 않고 보호합니다.',
    }
    def __init__(self, bot: commands.Bot):
        super().__init__()
        self.bot = bot
        self.count_input = discord.ui.TextInput(
            placeholder="예: 30",
            default="20",
            required=True,
            max_length=4,
        )
        self.filter_radio = discord.ui.RadioGroup(
            required=True,
            options=[
                discord.RadioGroupOption(label="전체 메시지", value="all", default=True),
                discord.RadioGroupOption(label="🤖 봇 메시지만", value="bots"),
                discord.RadioGroupOption(label="🖼️ 미디어·임베드 포함 메시지만", value="media"),
            ],
        )
        self.user_select = discord.ui.UserSelect(
            required=False,
            max_values=1,
            placeholder="특정 유저의 메시지만 삭제하려면 선택",
        )
        self.keyword_input = discord.ui.TextInput(
            placeholder="특정 단어가 포함된 메시지만 지우려면 입력",
            required=False,
            max_length=60,
        )
        self.protect_pinned = discord.ui.Checkbox(default=True)

        self.add_item(discord.ui.Label(text="검사 및 삭제할 메시지 개수 (1~1000)", component=self.count_input))
        self.add_item(discord.ui.Label(text="메시지 유형 필터", component=self.filter_radio))
        self.add_item(discord.ui.Label(text="특정 유저 필터 (선택)", component=self.user_select))
        self.add_item(discord.ui.Label(text="포함 키워드 필터 (선택)", component=self.keyword_input))
        self.add_item(discord.ui.Label(
            text="고정된 메시지 보호",
            description="체크 시 채널에 고정된 메시지는 삭제하지 않습니다",
            component=self.protect_pinned,
        ))

    async def on_submit(self, interaction: discord.Interaction):
        if not interaction.guild or not isinstance(interaction.user, discord.Member):
            await core.safe_send_response(interaction, "❌ 서버 채널에서만 사용할 수 있습니다.", ephemeral=True)
            return
        perms = interaction.user.guild_permissions
        is_owner = await self.bot.is_bot_owner_user(interaction.user)
        if not (perms.administrator or perms.manage_messages or is_owner):
            await core.safe_send_response(interaction, "❌ **메시지 관리(Manage Messages)** 또는 **서버 관리자** 권한이 필요합니다.", ephemeral=True)
            return

        try:
            limit_cnt = max(1, min(1000, int(self.count_input.value.strip())))
        except ValueError:
            await core.safe_send_response(interaction, "❌ 삭제할 메시지 개수는 1~1000 사이의 숫자로 입력해 주세요.", ephemeral=True)
            return

        kw = (self.keyword_input.value or "").strip() or None
        filter_mode = self.filter_radio.value or "all"
        bots_only = filter_mode == "bots"
        media_only = filter_mode == "media"
        sel_users = list(self.user_select.values or [])
        target_user_id: Optional[int] = int(sel_users[0].id) if sel_users else None
        protect_pinned = bool(self.protect_pinned.value)

        if not isinstance(interaction.channel, (discord.TextChannel, discord.VoiceChannel, discord.Thread)):
            await core.safe_send_response(interaction, "❌ 텍스트 채널 또는 스레드에서만 사용할 수 있습니다.", ephemeral=True)
            return

        await core.safe_defer(interaction, ephemeral=True)

        def _check(m: discord.Message) -> bool:
            if protect_pinned and getattr(m, "pinned", False):
                return False
            if bots_only and not m.author.bot:
                return False
            if media_only and not (m.attachments or m.embeds):
                return False
            if target_user_id is not None and m.author.id != target_user_id:
                return False
            if kw and kw.lower() not in (m.content or "").lower():
                return False
            return True

        try:
            deleted = await interaction.channel.purge(limit=limit_cnt, check=_check)
            await interaction.followup.send(
                f"🧹 {interaction.channel.mention} 채널에서 최근 `{limit_cnt}개` 메시지 중 조건에 맞는 **`{len(deleted)}개`** 메시지를 삭제했습니다!",
                ephemeral=True,
            )
        except discord.Forbidden:
            await interaction.followup.send("❌ 봇에게 `메시지 관리(Manage Messages)` 권한이 없습니다.", ephemeral=True)
        except Exception as e:
            await interaction.followup.send(core.format_user_error(e, action="메시지 청소"), ephemeral=True)


class DashboardSekaiSearchModal(core.SafeModal, title="🔍 내 보유 프로세카 카드 키워드 검색"):
    _modal_intro = "캐릭터 이름, 유닛명 또는 카드 제목의 일부만 입력해도 보유 카드를 찾아드립니다."
    _modal_field_descriptions = {
        "keyword": "예: 미쿠, 카나데, 니고, 페스 등 검색어를 입력하세요.",
    }
    keyword = discord.ui.TextInput(
        label="검색할 캐릭터 이름, 카드명, 유닛 또는 등급",
        placeholder="예: 카나데, 미쿠, 니고, ★4, 생일, 페스",
        required=True,
        max_length=50,
    )

    def __init__(self, bot: commands.Bot):
        super().__init__()
        self.bot = bot

    async def on_submit(self, interaction: discord.Interaction):
        gacha_cog = next((c for c in self.bot.cogs.values() if hasattr(c, "my_characters_cmd")), None)
        if gacha_cog:
            await gacha_cog.my_characters_cmd.callback(
                gacha_cog,
                interaction,
                유저=None,
                캐릭터=None,
                검색어=self.keyword.value.strip(),
            )
        else:
            await core.safe_send_response(interaction, "❌ 가챠 모듈을 찾을 수 없습니다.", ephemeral=True)


class DashboardTicketCustomPanelModal(core.SafeModal, title="🎫 커스텀 1:1 문의 티켓 패널 생성"):
    _modal_intro = '원하는 채널에 커스텀 제목·설명·버튼명의 1:1 문의 티켓 패널을 설치합니다.'
    _modal_field_descriptions = {
        'channel_select': '티켓 열기 패널을 설치할 텍스트 채널을 선택하세요.',
        'panel_title': '패널 상단에 크게 표시할 제목을 입력하세요.',
        'panel_desc': '문의 안내 및 주의사항 본문을 입력하세요.',
        'button_label': '티켓 열기 버튼 이름을 입력하세요. 비우면 기본값이 사용됩니다.',
    }
    def __init__(self, bot: commands.Bot):
        super().__init__()
        self.bot = bot
        self.channel_select = discord.ui.ChannelSelect(
            required=False,
            max_values=1,
            channel_types=[discord.ChannelType.text],
            placeholder="비워두면 현재 채널에 게시됩니다",
        )
        self.panel_title = discord.ui.TextInput(
            placeholder="예: 🎫 서버 운영진 1:1 비공개 문의 & 건의 센터",
            default="🎫 1:1 비공개 문의 & 건의 티켓 센터",
            required=True,
            max_length=80,
        )
        self.panel_desc = discord.ui.TextInput(
            style=discord.TextStyle.paragraph,
            placeholder="예: 아래 버튼을 누르면 운영진과 본인만 볼 수 있는 비공개 티켓 채널이 열립니다.",
            required=False,
            max_length=800,
        )
        self.button_label = discord.ui.TextInput(
            placeholder="비우면 설정된 버튼 이름 사용 (예: 🎫 1:1 문의하기)",
            required=False,
            max_length=80,
        )
        self.add_item(discord.ui.Label(text="패널 게시 채널 (선택)", component=self.channel_select))
        self.add_item(discord.ui.Label(text="티켓 패널 제목", component=self.panel_title))
        self.add_item(discord.ui.Label(text="티켓 패널 안내 문구", component=self.panel_desc))
        self.add_item(discord.ui.Label(text="티켓 열기 버튼 이름 (선택)", component=self.button_label))

    async def on_submit(self, interaction: discord.Interaction):
        ticket_cog = next((c for c in self.bot.cogs.values() if hasattr(c, "ticket_panel_cmd")), None)
        if ticket_cog:
            target_ch = None
            sel_chs = list(self.channel_select.values or [])
            if sel_chs and interaction.guild and hasattr(interaction.guild, "get_channel"):
                target_ch = interaction.guild.get_channel(int(sel_chs[0].id))
            if target_ch is None and isinstance(interaction.channel, discord.TextChannel):
                target_ch = interaction.channel
            await ticket_cog.ticket_panel_cmd.callback(
                ticket_cog,
                interaction,
                채널=target_ch,
                제목=self.panel_title.value.strip(),
                설명=(self.panel_desc.value or "").strip() or None,
                버튼이름=(self.button_label.value or "").strip() or None,
            )
        else:
            await core.safe_send_response(interaction, "❌ 티켓 모듈을 찾을 수 없습니다.", ephemeral=True)


class DashboardTicketMemberModal(core.SafeModal, title="👥 현재 티켓 채널에 멤버 추가/제거"):
    _modal_intro = '현재 비공개 티켓 채널에 서버 멤버를 초대하거나 제외합니다.'
    _modal_field_descriptions = {
        'member_select': '초대 또는 제외할 서버 멤버를 선택하세요.',
        'action_radio': '선택한 멤버를 추가할지 제외할지 선택하세요.',
    }
    def __init__(self, bot: commands.Bot):
        super().__init__()
        self.bot = bot
        self.member_select = discord.ui.UserSelect(
            required=True,
            min_values=1,
            max_values=1,
            placeholder="대상 멤버를 선택하세요",
        )
        self.action_radio = discord.ui.RadioGroup(
            required=True,
            options=[
                discord.RadioGroupOption(label="➕ 티켓에 멤버 초대", value="add", default=True),
                discord.RadioGroupOption(label="➖ 티켓에서 멤버 제외", value="remove"),
            ],
        )
        self.add_item(discord.ui.Label(text="대상 멤버 선택", component=self.member_select))
        self.add_item(discord.ui.Label(text="동작 선택", component=self.action_radio))

    async def on_submit(self, interaction: discord.Interaction):
        if not interaction.guild:
            await core.safe_send_response(interaction, "❌ 서버 티켓 채널에서만 사용할 수 있습니다.", ephemeral=True)
            return
        sel_users = list(self.member_select.values or [])
        if not sel_users:
            await core.safe_send_response(interaction, "❌ 대상 멤버를 선택해 주세요.", ephemeral=True)
            return
        u_obj = sel_users[0]
        target_member = u_obj if isinstance(u_obj, discord.Member) else (
            interaction.guild.get_member(int(u_obj.id)) if hasattr(interaction.guild, "get_member") else None
        )
        if target_member is None:
            await core.safe_send_response(interaction, "❌ 서버에서 선택한 멤버를 찾을 수 없습니다.", ephemeral=True)
            return

        is_remove = (self.action_radio.value == "remove")
        ticket_cog = next((c for c in self.bot.cogs.values() if hasattr(c, "ticket_add_member_cmd")), None)
        if not ticket_cog:
            await core.safe_send_response(interaction, "❌ 티켓 모듈을 찾을 수 없습니다.", ephemeral=True)
            return
        if is_remove and hasattr(ticket_cog, "ticket_remove_member_cmd"):
            await ticket_cog.ticket_remove_member_cmd.callback(ticket_cog, interaction, 멤버=target_member)
        else:
            await ticket_cog.ticket_add_member_cmd.callback(ticket_cog, interaction, 멤버=target_member)


class DashboardMorningMusicPrefsModal(core.SafeModal, title="🌅 오전 7시 모닝 음악 추천 상세 설정"):
    _modal_intro = '매일 오전 7시 모닝 추천 음악의 플랫폼·장르·아티스트 취향을 설정합니다.'
    _modal_field_descriptions = {
        'platform_select': '추천 음악을 가져올 기본 스트리밍 플랫폼을 선택하세요.',
        'genre_input': '선호하는 음악 장르나 분위기를 입력하세요. (선택)',
        'artist_input': '선호하는 아티스트명을 입력하세요. (선택)',
        'playlist_url': '참고할 개인 플레이리스트 URL을 입력하세요. (선택)',
    }
    def __init__(self, bot: commands.Bot):
        super().__init__()
        self.bot = bot
        self.platform_select = discord.ui.Select(
            required=True,
            options=[
                discord.SelectOption(label="🎲 랜덤 (YouTube + Spotify + SoundCloud)", value="all", default=True),
                discord.SelectOption(label="▶️ YouTube (유튜브) 전용", value="youtube"),
                discord.SelectOption(label="🟢 Spotify (스포티파이) 전용", value="spotify"),
                discord.SelectOption(label="🟠 SoundCloud (사운드클라우드) 전용", value="soundcloud"),
            ],
        )
        self.genre_input = discord.ui.TextInput(
            placeholder="예: 프로세카, 보컬로이드, J-POP, 시티팝, 로파이",
            required=False,
            max_length=80,
        )
        self.artist_input = discord.ui.TextInput(
            placeholder="예: 25시 밤 코드로, 하츠네 미쿠, YOASOBI",
            required=False,
            max_length=80,
        )
        self.playlist_url = discord.ui.TextInput(
            placeholder="유튜브/스포티파이/사클 플리 URL (초기화는 '초기화')",
            required=False,
            max_length=300,
        )
        self.add_item(discord.ui.Label(text="추천 플랫폼", component=self.platform_select))
        self.add_item(discord.ui.Label(text="선호 음악 장르/분위기 (선택)", component=self.genre_input))
        self.add_item(discord.ui.Label(text="선호 아티스트/유닛 (선택)", component=self.artist_input))
        self.add_item(discord.ui.Label(text="커스텀 플레이리스트 링크 (선택)", component=self.playlist_url))

    async def on_submit(self, interaction: discord.Interaction):
        music_cog = next((c for c in self.bot.cogs.values() if hasattr(c, "set_music_prefs")), None)
        if not music_cog:
            await core.safe_send_response(interaction, "❌ 음악 모듈을 찾을 수 없습니다.", ephemeral=True)
            return
        plat_raw = (self.platform_select.values[0] if self.platform_select.values else "all").strip().lower()
        plat_map = {
            "all": "랜덤 (YouTube + Spotify + SoundCloud)",
            "youtube": "유튜브 (YouTube) 전용",
            "spotify": "스포티파이 (Spotify) 전용",
            "soundcloud": "사운드클라우드 (SoundCloud) 전용",
        }
        if plat_raw not in plat_map:
            plat_raw = "all"
        p_choice = app_commands.Choice(name=plat_map[plat_raw], value=plat_raw)
        ch_obj = interaction.channel if isinstance(interaction.channel, discord.TextChannel) else None
        if ch_obj is None and interaction.guild and interaction.guild.text_channels:
            ch_obj = interaction.guild.text_channels[0]
        if ch_obj is None:
            await core.safe_send_response(interaction, "❌ 모닝 음악을 전송할 텍스트 채널을 찾을 수 없습니다.", ephemeral=True)
            return
        raw_pl = (self.playlist_url.value or "").strip()
        if raw_pl.lower() in ("초기화", "제거", "삭제", "reset", "none", "clear"):
            raw_pl = ""
        await music_cog.set_music_prefs.callback(
            music_cog,
            interaction,
            채널=ch_obj,
            플랫폼=p_choice,
            장르=(self.genre_input.value or "").strip() or None,
            아티스트=(self.artist_input.value or "").strip() or None,
            플레이리스트링크=raw_pl or None,
        )


class DashboardGenshinProfileModal(core.SafeModal, title="✏️ 원신 여행자 프로필 설정"):
    _modal_intro = "원신 프로필 카드에 표시할 대표 캐릭터와 상태 메시지를 꾸며 보세요."
    _modal_field_descriptions = {
        "fav_char": "프로필 카드에 강조할 최애 캐릭터 이름 (비움=자동 선택)",
        "bio_text": "여행자 카드 하단에 표시될 한줄 소개글입니다.",
    }
    fav_char = discord.ui.TextInput(
        label="대표(오시) 원신 캐릭터 이름 (선택)",
        placeholder="예: 푸리나, 나히다, 라이덴 쇼군, 아를레키노",
        required=False,
        max_length=40,
    )
    bio_text = discord.ui.TextInput(
        label="여행자 상태 메시지 (선택, 최대 80자)",
        placeholder="예: 별과 심연을 향하여! 픽뚫 없는 기원 기원합니다 ✨",
        required=False,
        max_length=80,
    )

    def __init__(self, bot: commands.Bot):
        super().__init__()
        self.bot = bot

    async def on_submit(self, interaction: discord.Interaction):
        try:
            gi_cog = self.bot.get_cog("GenshinCog")
            if gi_cog and hasattr(gi_cog, "profile_cmd"):
                fav_raw = (self.fav_char.value or "").strip() or None
                bio_raw = (self.bio_text.value or "").strip() or None
                await gi_cog.profile_cmd.callback(
                    gi_cog,
                    interaction,
                    대상=None,
                    대표캐릭터=fav_raw,
                    상태문구=bio_raw,
                )
            else:
                await core.safe_send_response(interaction, "❌ 원신 모듈을 찾을 수 없습니다.", ephemeral=True)
        except Exception as e:
            await core.safe_send_response(interaction, core.format_user_error(e, action="원신 프로필 설정"), ephemeral=True)


class DashboardHSRProfileModal(core.SafeModal, title="✏️ 스타레일 개척자 프로필 설정"):
    _modal_intro = "스타레일 개척자 프로필 카드에 표시할 대표 캐릭터와 소개 문구를 설정합니다."
    _modal_field_descriptions = {
        "fav_char": "프로필 카드에 강조할 대표 캐릭터 이름 (비움=자동 선택)",
        "bio_text": "개척자 카드 하단에 표시될 상태 문구입니다.",
    }
    fav_char = discord.ui.TextInput(
        label="대표(오시) 스타레일 캐릭터 이름 (선택)",
        placeholder="예: 반디, 아케론, 카프카, 비소, 로빈",
        required=False,
        max_length=40,
    )
    bio_text = discord.ui.TextInput(
        label="개척자 상태 메시지 (선택, 최대 80자)",
        placeholder="예: 이 여정이 언젠가 뭇별에 닿기를! 🚂",
        required=False,
        max_length=80,
    )

    def __init__(self, bot: commands.Bot):
        super().__init__()
        self.bot = bot

    async def on_submit(self, interaction: discord.Interaction):
        try:
            hsr_cog = self.bot.get_cog("HSRCog")
            if hsr_cog and hasattr(hsr_cog, "profile_cmd"):
                fav_raw = (self.fav_char.value or "").strip() or None
                bio_raw = (self.bio_text.value or "").strip() or None
                await hsr_cog.profile_cmd.callback(
                    hsr_cog,
                    interaction,
                    대상=None,
                    대표캐릭터=fav_raw,
                    상태문구=bio_raw,
                )
            else:
                await core.safe_send_response(interaction, "❌ 스타레일 모듈을 찾을 수 없습니다.", ephemeral=True)
        except Exception as e:
            await core.safe_send_response(interaction, core.format_user_error(e, action="스타레일 프로필 설정"), ephemeral=True)


class DashboardSekaiOwnerPickupModal(core.SafeModal, title="🎛️ [봇주인] 프로세카 수동 픽업 배너 설정"):
    _modal_intro = '[봇주 전용] 프로세카 수동 픽업 배너 모드와 대상 캐릭터를 설정합니다.'
    _modal_field_descriptions = {
        'mode_select': '수동 픽업 운영 모드를 선택하세요.',
        'unit_input': '대상 유닛명을 입력하세요. (선택)',
        'chars_input': '픽업에 포함할 캐릭터 이름을 쉼표로 구분해 입력하세요.',
        'include_limited': '한정 카드 포함 여부를 선택하세요.',
    }
    def __init__(self, bot: commands.Bot):
        super().__init__()
        self.bot = bot
        gp = core.as_dict(core.get_cached_data().get("gacha_pickup"))
        cur_b = core.get_active_proseka_banner(gp)
        if cur_b not in ("normal", "fes", "birthday"):
            cur_b = "normal"
        self.mode_select = discord.ui.Select(
            required=True,
            options=[
                discord.SelectOption(label="🎲 일반 픽업 (normal)", value="normal", default=(cur_b == "normal")),
                discord.SelectOption(label="🌈 컬러풀 페스 (fes · ★4 2배)", value="fes", default=(cur_b == "fes")),
                discord.SelectOption(label="🎂 생일 / 기념일 (birthday)", value="birthday", default=(cur_b == "birthday")),
                discord.SelectOption(label="🎯 한섭 실시간 이벤트 자동 맞추기", value="event_sync"),
                discord.SelectOption(label="🧹 픽업 초기화 (전체 해제)", value="reset"),
            ],
        )
        self.unit_input = discord.ui.TextInput(
            placeholder="25시 / 원더쇼 / 비배스 / 모모점 / 레오니 / 버싱 / 해제",
            default=(str(gp.get("unit")) if gp.get("unit") else None),
            required=False,
            max_length=40,
        )
        self.chars_input = discord.ui.TextInput(
            placeholder="예: 카나데, 마후유 (성 생략 가능, '해제' 입력 시 해제)",
            default=(str(gp.get("character")) if gp.get("character") else None),
            required=False,
            max_length=120,
        )
        self.include_limited = discord.ui.Checkbox(default=bool(gp.get("include_limited", True)))
        self.add_item(discord.ui.Label(text="배너 모드", component=self.mode_select))
        self.add_item(discord.ui.Label(text="픽업 유닛 (선택 · '해제' 시 해제)", component=self.unit_input))
        self.add_item(discord.ui.Label(text="픽업 캐릭터 이름 (선택 · 쉼표 구분)", component=self.chars_input))
        self.add_item(discord.ui.Label(text="한정카드 픽업 포함", component=self.include_limited))

    async def on_submit(self, interaction: discord.Interaction):
        if not await gacha._is_interaction_bot_owner(interaction, self.bot):
            await core.safe_send_response(
                interaction,
                "❌ 프로세카 픽업 배너 설정은 **봇주인(Bot Owner)** 만 사용할 수 있습니다.",
                ephemeral=True,
            )
            return
        gacha_cog = next((c for c in self.bot.cogs.values() if hasattr(c, "set_pickup_cmd")), None)
        if not gacha_cog:
            await core.safe_send_response(interaction, "❌ 가챠 모듈을 찾을 수 없습니다.", ephemeral=True)
            return
        m_norm = (self.mode_select.values[0] if self.mode_select.values else "normal").strip().lower()
        mode_choice = None
        banner_choice = None
        if m_norm == "event_sync":
            mode_choice = app_commands.Choice(name="🎯 현재 한섭 이벤트에 자동 맞추기 (실시간 DB)", value="event_sync")
        elif m_norm == "reset":
            mode_choice = app_commands.Choice(name="🧹 픽업 초기화 (전체 해제)", value="reset")
        else:
            if m_norm not in ("normal", "fes", "birthday"):
                m_norm = "normal"
            banner_choice = app_commands.Choice(name=m_norm, value=m_norm)
            mode_choice = app_commands.Choice(name="🎛️ 수동 설정 (유닛 / 캐릭터 직접 선택)", value="manual")

        u_raw = (self.unit_input.value or "").strip()
        unit_choice = None
        if u_raw:
            if u_raw.lower() in ("해제", "초기화", "없음", "전체", "none", "clear"):
                unit_choice = app_commands.Choice(name="해제 (유닛 픽업 안 함)", value="NONE")
            else:
                unit_aliases = {
                    "레오니": "Leo/need",
                    "레오니드": "Leo/need",
                    "모모점": "MORE MORE JUMP!",
                    "비배스": "Vivid BAD SQUAD",
                    "원더쇼": "원더랜즈×쇼타임",
                    "25시": "25시, 나이트 코드에서.",
                    "니고": "25시, 나이트 코드에서.",
                    "버싱": "버츄얼 싱어",
                    "버츄얼": "버츄얼 싱어",
                }
                unit_list = getattr(core, "UNIT_ORDER", [
                    "버츄얼 싱어", "Leo/need", "MORE MORE JUMP!", "Vivid BAD SQUAD", "원더랜즈×쇼타임", "25시, 나이트 코드에서."
                ])
                matched_u = unit_aliases.get(u_raw) or next(
                    (u for u in unit_list if u_raw.lower() in u.lower() or u.lower() in u_raw.lower()),
                    u_raw,
                )
                unit_choice = app_commands.Choice(name=matched_u, value=matched_u)

        inc_lim: bool = bool(self.include_limited.value)

        raw_char = (self.chars_input.value or "").strip()
        if raw_char.lower() in ("해제", "초기화", "없음", "전체", "none", "clear"):
            raw_char = "NONE"

        await gacha_cog.set_pickup_cmd.callback(
            gacha_cog,
            interaction,
            모드=mode_choice,
            유닛=unit_choice,
            캐릭터=raw_char or None,
            한정포함=inc_lim,
            배너=banner_choice,
        )


class DashboardGenshinOwnerPickupModal(core.SafeModal, title="🎛️ [봇주인] 원신 글로벌 픽업 상세 설정"):
    _modal_intro = '[봇주 전용] 원신 글로벌 기원 픽업 제목과 라인업을 직접 설정합니다.'
    _modal_field_descriptions = {
        "preset_or_title": "배너 제목 또는 프리셋 키워드를 입력하세요.",
        "five_stars": "쉼표(,)로 구분해 5성 픽업 캐릭터 이름을 입력하세요.",
        "four_stars": "쉼표(,)로 구분해 4성 픽업 캐릭터 이름을 입력하세요.",
        "weapons_5": "쉼표(,)로 구분해 5성 픽업 무기를 입력하세요. (선택)",
        "artifacts_5": "쉼표(,)로 구분해 추천 성유물을 입력하세요. (선택)",
    }
    preset_or_title = discord.ui.TextInput(
        label="프리셋 ID 또는 커스텀 배너 이름 (선택)",
        placeholder="예: time_rotation, latest, fontaine_archon 또는 배너명",
        required=False,
        max_length=80,
    )
    five_stars = discord.ui.TextInput(
        label="5성 픽업 캐릭터 ① / ② (쉼표 구분, 선택)",
        placeholder="예: 푸리나, 나히다 (전반/후반 5성 픽업)",
        required=False,
        max_length=80,
    )
    four_stars = discord.ui.TextInput(
        label="4성 픽업 캐릭터 (쉼표 구분 3명, 선택)",
        placeholder="예: 베넷, 행추, 피슬",
        required=False,
        max_length=80,
    )
    weapons_5 = discord.ui.TextInput(
        label="신의 주조 5성 픽업 무기 2종 (쉼표 구분, 선택)",
        placeholder="예: 고요히 샘솟는 빛, 떠오르는 천일밤의 꿈",
        required=False,
        max_length=100,
    )
    artifacts_5 = discord.ui.TextInput(
        label="성유물 기원 5성 픽업 성유물 (쉼표 구분, 선택)",
        placeholder="예: 황금 극단, 그림자 사냥꾼",
        required=False,
        max_length=100,
    )

    def __init__(self, bot: commands.Bot):
        super().__init__()
        self.bot = bot

    async def on_submit(self, interaction: discord.Interaction):
        gi_cog = self.bot.get_cog("GenshinCog")
        if not gi_cog or not hasattr(gi_cog, "setup_pickup_cmd"):
            await core.safe_send_response(interaction, "❌ 원신 모듈을 찾을 수 없습니다.", ephemeral=True)
            return
        pt_raw = (self.preset_or_title.value or "").strip()
        preset_keys = set(getattr(genshin_core, "GENSHIN_BANNER_PRESETS", {}).keys()) | {"time_rotation", "reset"}
        preset_val = pt_raw if pt_raw in preset_keys else None
        banner_name = None if preset_val else (pt_raw or None)

        await core.safe_defer(interaction, ephemeral=True)
        chars, weapons = await asyncio.to_thread(genshin_core.load_genshin_kr_db)
        def _match_gi_char(q: str) -> Optional[str]:
            if not q:
                return None
            ql = q.lower()
            found = next((c["id"] for c in chars if c["id"].lower() == ql or c.get("name", "").lower() == ql), None)
            if not found:
                found = next((c["id"] for c in chars if ql in c.get("name", "").lower() or ql in c["id"].lower()), q)
            return found

        def _match_gi_weapon(q: str) -> Optional[str]:
            if not q:
                return None
            ql = q.lower()
            found = next((w["id"] for w in weapons if w["id"].lower() == ql or w.get("name", "").lower() == ql), None)
            if not found:
                found = next((w["id"] for w in weapons if ql in w.get("name", "").lower() or ql in w["id"].lower()), q)
            return found

        def _match_gi_art(q: str) -> Optional[str]:
            if not q:
                return None
            ql = q.lower()
            arts = getattr(genshin_core, "GENSHIN_ARTIFACTS", []) or []
            found = next((a["id"] for a in arts if a["id"].lower() == ql or a.get("name", "").lower() == ql), None)
            if not found:
                found = next((a["id"] for a in arts if ql in a.get("name", "").lower() or ql in a["id"].lower()), q)
            return found

        f5_parts = [p.strip() for p in (self.five_stars.value or "").split(",") if p.strip()]
        p5_1 = _match_gi_char(f5_parts[0]) if len(f5_parts) >= 1 else None
        p5_2 = _match_gi_char(f5_parts[1]) if len(f5_parts) >= 2 else None

        f4_parts = [p.strip() for p in (self.four_stars.value or "").split(",") if p.strip()]
        f4_1 = _match_gi_char(f4_parts[0]) if len(f4_parts) >= 1 else None
        f4_2 = _match_gi_char(f4_parts[1]) if len(f4_parts) >= 2 else None
        f4_3 = _match_gi_char(f4_parts[2]) if len(f4_parts) >= 3 else None

        w_parts = [p.strip() for p in (self.weapons_5.value or "").split(",") if p.strip()]
        w1 = _match_gi_weapon(w_parts[0]) if len(w_parts) >= 1 else None
        w2 = _match_gi_weapon(w_parts[1]) if len(w_parts) >= 2 else None

        a_parts = [p.strip() for p in (self.artifacts_5.value or "").split(",") if p.strip()]
        a1 = _match_gi_art(a_parts[0]) if len(a_parts) >= 1 else None
        a2 = _match_gi_art(a_parts[1]) if len(a_parts) >= 2 else None

        await gi_cog.setup_pickup_cmd.callback(
            gi_cog,
            interaction,
            프리셋=preset_val,
            캐릭터1=p5_1,
            캐릭터2=p5_2,
            사성1=f4_1,
            사성2=f4_2,
            사성3=f4_3,
            무기1=w1,
            무기2=w2,
            성유물1=a1,
            성유물2=a2,
            배너이름=banner_name,
        )


class DashboardHSROwnerPickupModal(core.SafeModal, title="🎛️ [봇주인] 스타레일 글로벌 픽업 상세 설정"):
    _modal_intro = '[봇주 전용] 스타레일 글로벌 워프 픽업 제목과 라인업을 직접 설정합니다.'
    _modal_field_descriptions = {
        "preset_or_title": "도약 배너 제목 또는 프리셋 키워드를 입력하세요.",
        "five_stars": "쉼표(,)로 구분해 5성 픽업 캐릭터 이름을 입력하세요.",
        "four_stars": "쉼표(,)로 구분해 4성 픽업 캐릭터 이름을 입력하세요.",
        "lightcones_5": "쉼표(,)로 구분해 5성 광추 이름을 입력하세요. (선택)",
        "relics_5": "쉼표(,)로 구분해 추천 유물을 입력하세요. (선택)",
    }
    preset_or_title = discord.ui.TextInput(
        label="프리셋 ID 또는 커스텀 배너 이름 (선택)",
        placeholder="예: time_rotation, latest, penacony_dream, fate_collab",
        required=False,
        max_length=80,
    )
    five_stars = discord.ui.TextInput(
        label="5성 픽업 캐릭터 ① / ② (쉼표 구분, 선택)",
        placeholder="예: 반디, 완·매 (전반/후반 5성 픽업)",
        required=False,
        max_length=80,
    )
    four_stars = discord.ui.TextInput(
        label="4성 픽업 캐릭터 (쉼표 구분 3명, 선택)",
        placeholder="예: 갤러거, 페라, 정운",
        required=False,
        max_length=80,
    )
    lightcones_5 = discord.ui.TextInput(
        label="세월의 응고 5성 픽업 광추 (쉼표 구분, 선택)",
        placeholder="예: 꿈이 어디로 돌아가야 하는지, 거울 속 지난날의 나",
        required=False,
        max_length=100,
    )
    relics_5 = discord.ui.TextInput(
        label="터널 유물 5성 픽업 세트 (쉼표 구분, 선택)",
        placeholder="예: 곤충 재앙을 잠재우는 철기군, 선구자",
        required=False,
        max_length=100,
    )

    def __init__(self, bot: commands.Bot):
        super().__init__()
        self.bot = bot

    async def on_submit(self, interaction: discord.Interaction):
        hsr_cog = self.bot.get_cog("HSRCog")
        if not hsr_cog or not hasattr(hsr_cog, "setup_pickup_cmd"):
            await core.safe_send_response(interaction, "❌ 스타레일 모듈을 찾을 수 없습니다.", ephemeral=True)
            return
        pt_raw = (self.preset_or_title.value or "").strip()
        preset_keys = set(getattr(hsr_core, "HSR_BANNER_PRESETS", {}).keys()) | {"time_rotation", "reset"}
        preset_val = pt_raw if pt_raw in preset_keys else None
        banner_name = None if preset_val else (pt_raw or None)

        await core.safe_defer(interaction, ephemeral=True)
        chars, lcs = await asyncio.to_thread(hsr_core.load_hsr_kr_db)
        def _match_hsr_char(q: str) -> Optional[str]:
            if not q:
                return None
            ql = q.lower()
            found = next((c["id"] for c in chars if c["id"].lower() == ql or c.get("name", "").lower() == ql), None)
            if not found:
                found = next((c["id"] for c in chars if ql in c.get("name", "").lower() or ql in c["id"].lower()), q)
            return found

        def _match_hsr_lc(q: str) -> Optional[str]:
            if not q:
                return None
            ql = q.lower()
            found = next((l["id"] for l in lcs if l["id"].lower() == ql or l.get("name", "").lower() == ql), None)
            if not found:
                found = next((l["id"] for l in lcs if ql in l.get("name", "").lower() or ql in l["id"].lower()), q)
            return found

        def _match_hsr_relic(q: str) -> Optional[str]:
            if not q:
                return None
            ql = q.lower()
            rels = getattr(hsr_core, "HSR_RELICS", []) or []
            found = next((r["id"] for r in rels if r["id"].lower() == ql or r.get("name", "").lower() == ql), None)
            if not found:
                found = next((r["id"] for r in rels if ql in r.get("name", "").lower() or ql in r["id"].lower()), q)
            return found

        f5_parts = [p.strip() for p in (self.five_stars.value or "").split(",") if p.strip()]
        p5_1 = _match_hsr_char(f5_parts[0]) if len(f5_parts) >= 1 else None
        p5_2 = _match_hsr_char(f5_parts[1]) if len(f5_parts) >= 2 else None

        f4_parts = [p.strip() for p in (self.four_stars.value or "").split(",") if p.strip()]
        f4_1 = _match_hsr_char(f4_parts[0]) if len(f4_parts) >= 1 else None
        f4_2 = _match_hsr_char(f4_parts[1]) if len(f4_parts) >= 2 else None
        f4_3 = _match_hsr_char(f4_parts[2]) if len(f4_parts) >= 3 else None

        lc_parts = [p.strip() for p in (self.lightcones_5.value or "").split(",") if p.strip()]
        lc1 = _match_hsr_lc(lc_parts[0]) if len(lc_parts) >= 1 else None
        lc2 = _match_hsr_lc(lc_parts[1]) if len(lc_parts) >= 2 else None

        r_parts = [p.strip() for p in (self.relics_5.value or "").split(",") if p.strip()]
        r1 = _match_hsr_relic(r_parts[0]) if len(r_parts) >= 1 else None
        r2 = _match_hsr_relic(r_parts[1]) if len(r_parts) >= 2 else None

        await hsr_cog.setup_pickup_cmd.callback(
            hsr_cog,
            interaction,
            프리셋=preset_val,
            캐릭터1=p5_1,
            캐릭터2=p5_2,
            사성1=f4_1,
            사성2=f4_2,
            사성3=f4_3,
            광추1=lc1,
            광추2=lc2,
            유물1=r1,
            유물2=r2,
            배너이름=banner_name,
        )


class OshiQuickSelectView(core.SafeView):
    """26인 프로세카 캐릭터 중 최애(오시)를 드롭다운으로 즉시 선택하는 뷰"""

    def __init__(self, user: Optional[discord.abc.User] = None, parent_dashboard: Optional["MasterDashboardView"] = None):
        super().__init__(timeout=300)
        self.user = user
        self.parent_dashboard = parent_dashboard

        char_unit_map = {c["name"]: c.get("unit", "세카이") for c in core.CHARACTER_MAP.values()}
        all_chars = list(char_unit_map.keys())
        group_a = all_chars[:14]
        group_b = all_chars[14:]

        sel_a = discord.ui.Select(
            placeholder="💖 [그룹 A] 버츄얼 싱어 · 레오니 · 모모점 선택...",
            options=[
                discord.SelectOption(
                    label=ch_name,
                    value=ch_name,
                    description=char_unit_map.get(ch_name, "세카이"),
                    emoji="🌟",
                )
                for ch_name in group_a
            ],
            row=0,
            custom_id="norosi:OshiQuickSelectView:oshi_group_a",
        )
        sel_a.callback = self._on_select_oshi
        self.add_item(sel_a)

        if group_b:
            sel_b = discord.ui.Select(
                placeholder="💖 [그룹 B] 비배스 · 원더쇼 · 니고 선택...",
                options=[
                    discord.SelectOption(
                        label=ch_name,
                        value=ch_name,
                        description=char_unit_map.get(ch_name, "세카이"),
                        emoji="🎶",
                    )
                    for ch_name in group_b
                ],
                row=1,
                custom_id="norosi:OshiQuickSelectView:oshi_group_b",
            )
            sel_b.callback = self._on_select_oshi
            self.add_item(sel_b)

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if not await super().interaction_check(interaction):
            return False
        if self.user and interaction.user.id != self.user.id:
            await core.safe_send_response(interaction, "❌ 본인의 오시 설정 창만 조작할 수 있습니다.", ephemeral=True)
            return False
        return True

    async def _on_select_oshi(self, interaction: discord.Interaction):
        picked = (interaction.data.get("values") or [None])[0] if isinstance(interaction.data, dict) else None
        if not picked:
            await core.safe_defer(interaction, ephemeral=True)
            return

        await core.safe_defer(interaction, ephemeral=True)

        def _save():
            with core._DATA_LOCK:
                data = core.load_data()
                prof = core.ensure_user_profile(data, interaction.user.id, interaction.user.display_name)
                prof["oshi"] = picked
                core.save_data(data)
                return data

        data = await asyncio.to_thread(_save)
        if self.parent_dashboard:
            self.parent_dashboard.data = data
            if self.parent_dashboard.message:
                try:
                    await core.edit_v2(self.parent_dashboard.message, embed=self.parent_dashboard.build_current_embed(),
                        view=self.parent_dashboard,)
                except Exception:
                    pass

        unit_name = next((c.get("unit", "세카이") for c in core.CHARACTER_MAP.values() if c.get("name") == picked), "세카이")
        embed = discord.Embed(
            title="💖 최애(오시) 캐릭터 설정 완료!",
            description=(
                f"**{interaction.user.display_name}**님의 대표 오시 캐릭터가 **`{picked}`** ({unit_name})로 변경되었습니다!\n"
                "• `/설정` (`👤 개인` ➔ `🪪 내 통합 프로필` 및 `🎨 비주얼 프로필 카드`)에 우선 반영됩니다."
            ),
            color=discord.Color.from_rgb(255, 105, 180),
            timestamp=datetime.datetime.now(core.KST),
        )
        await core.safe_edit_response(interaction, embed=embed, view=self)


class CrystalTransferAmountModal(core.SafeModal, title="💸 크리스탈 송금 금액 입력"):
    _modal_intro = "선택한 상대에게 보유 중인 크리스탈을 즉시 송금합니다."
    _modal_field_descriptions = {
        "amount_input": "송금할 크리스탈 수량을 양의 정수로 입력하세요.",
    }
    amount_input = discord.ui.TextInput(
        label="송금할 크리스탈 금액 (10 ~ 5,000💎)",
        placeholder="예: 500 (5% 송금 수수료 자동 차감)",
        required=True,
        max_length=5,
    )

    def __init__(self, target_member: discord.abc.User):
        super().__init__()
        self.target_member = target_member

    async def on_submit(self, interaction: discord.Interaction):
        try:
            amt = int(self.amount_input.value.strip().replace(",", ""))
        except ValueError:
            await core.safe_send_response(interaction, "❌ 금액은 숫자로만 입력해 주세요.", ephemeral=True)
            return

        await core.safe_defer(interaction)
        ok, msg, _ = await asyncio.to_thread(
            economy_core.transfer_crystals,
            interaction.user.id,
            interaction.user.display_name,
            self.target_member.id,
            self.target_member.display_name,
            amt,
            bool(getattr(self.target_member, "bot", False)),
        )
        if not ok:
            await interaction.followup.send(msg, ephemeral=True)
            return
        embed = discord.Embed(
            title="💸 크리스탈 송금 영수증",
            description=msg,
            color=discord.Color.green(),
            timestamp=datetime.datetime.now(core.KST),
        )
        embed.set_footer(text="송금 수수료 5% 차감 · 일일 한도 5,000💎")
        await core.send_v2(interaction.followup, embed=embed)


class CrystalTransferUserSelectView(core.SafeView):
    """크리스탈을 송금할 대상을 UserSelect 드롭다운으로 선택하는 뷰"""

    def __init__(self, user: Optional[discord.abc.User] = None):
        super().__init__(timeout=600)
        self.user = user
        u_sel = discord.ui.UserSelect(
            placeholder="💸 크리스탈을 송금할 서버 멤버를 선택하세요...",
            min_values=1,
            max_values=1,
            row=0,
            custom_id="norosi:CrystalTransferUserSelectView:user_select",
        )
        u_sel.callback = self._on_user_picked
        self.add_item(u_sel)

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if not await super().interaction_check(interaction):
            return False
        if self.user and interaction.user.id != self.user.id:
            await core.safe_send_response(interaction, "❌ 본인의 송금 창만 조작할 수 있습니다.", ephemeral=True)
            return False
        if self.user is None:
            self.user = interaction.user
        return True

    async def _on_user_picked(self, interaction: discord.Interaction):
        resolved_users = (
            interaction.data.get("resolved", {}).get("users", {})
            if isinstance(interaction.data, dict)
            else {}
        )
        uid_str = (interaction.data.get("values") or [None])[0] if isinstance(interaction.data, dict) else None
        if not uid_str or not str(uid_str).isdigit():
            await core.safe_send_response(interaction, "❌ 대상을 확인할 수 없습니다.", ephemeral=True)
            return
        target_id = int(uid_str)
        target_obj = (interaction.guild.get_member(target_id) if interaction.guild else None) or interaction.client.get_user(target_id)
        if target_obj is None:
            u_raw = resolved_users.get(str(target_id), {})
            if u_raw:
                try:
                    target_obj = await interaction.client.fetch_user(target_id)
                except Exception:
                    pass
        if target_obj is None:
            await core.safe_send_response(interaction, "❌ 선택한 유저 정보를 불러올 수 없습니다.", ephemeral=True)
            return
        await core.safe_send_modal(interaction, CrystalTransferAmountModal(target_obj))


class CardEnhanceQuickModal(core.SafeModal, title="🔨 보유 프로세카 카드 빠른 강화"):
    _modal_intro = '보유 중인 프로세카 카드를 이름 또는 ID로 검색해 빠르게 강화합니다.'
    _modal_field_descriptions = {
        'card_query': '강화할 카드 이름·캐릭터명 또는 숫자 ID를 입력하세요.',
        'step_radio': '적용할 강화 단계 방식을 선택하세요.',
    }
    def __init__(self, bot: commands.Bot):
        super().__init__()
        self.bot = bot
        self.card_query = discord.ui.TextInput(
            placeholder="예: 101 또는 카나데",
            required=True,
            max_length=60,
        )
        self.step_radio = discord.ui.RadioGroup(
            options=[
                discord.RadioGroupOption(label="1회 강화", value="1", description="재료를 소모해 1단계만 강화합니다."),
                discord.RadioGroupOption(label="10회 강화", value="10", description="한 번에 10단계 연속 강화합니다."),
                discord.RadioGroupOption(label="MAX 최대 강화", value="MAX", description="보유 재료로 가능한 최대치까지 강화합니다.", default=True),
            ],
            required=True,
        )
        self.add_item(discord.ui.Label(text="강화할 카드 ID 또는 캐릭터/카드명", component=self.card_query))
        self.add_item(discord.ui.Label(text="강화 단계", component=self.step_radio))

    async def on_submit(self, interaction: discord.Interaction):
        raw_step = (self.step_radio.value or "MAX").strip().upper()
        if raw_step not in ("1", "10", "MAX"):
            raw_step = "MAX"
        gacha_cog = self.bot.get_cog("GachaCog")
        if gacha_cog and hasattr(gacha_cog, "enhance_card_cmd"):
            choice_obj = app_commands.Choice(name=f"강화 ({raw_step})", value=raw_step)
            await gacha_cog.enhance_card_cmd.callback(
                gacha_cog,
                interaction,
                카드선택=self.card_query.value.strip(),
                강화단계=choice_obj,
            )
        else:
            await core.safe_send_response(interaction, "❌ 가챠 모듈을 찾을 수 없습니다.", ephemeral=True)


class RelayStartQuickModal(core.SafeModal, title="✍️ 새 협동 릴레이 소설 시작"):
    _modal_intro = "서버 멤버들과 한 줄씩 이어 쓰는 협동 릴레이 소설을 현재 채널에 시작합니다."
    _modal_field_descriptions = {
        "novel_title": "릴레이 소설 카드의 제목을 정해 주세요.",
        "first_line": "이야기의 문을 여는 첫 문장을 입력해 주세요.",
        "max_turns": "완결까지 이어 쓸 최대 턴 수입니다. (기본 10~30턴)",
    }
    novel_title = discord.ui.TextInput(
        label="릴레이 소설 제목",
        placeholder="예: 자정의 세카이에서 생긴 일",
        required=True,
        max_length=80,
    )
    first_line = discord.ui.TextInput(
        label="이야기를 여는 첫 문장 (2~280자)",
        style=discord.TextStyle.paragraph,
        placeholder="예: 시계탑 바늘이 12시를 가리키자 교실 창문 너머로 푸른 별똥별이 떨어졌다.",
        required=True,
        min_length=2,
        max_length=280,
    )
    max_turns = discord.ui.TextInput(
        label="완결까지 목표 줄 수 (3~30, 기본 10)",
        default="10",
        required=False,
        max_length=2,
    )

    def __init__(self, bot: commands.Bot):
        super().__init__()
        self.bot = bot

    async def on_submit(self, interaction: discord.Interaction):
        try:
            turns = max(3, min(30, int((self.max_turns.value or "10").strip())))
        except ValueError:
            turns = 10
        comm_cog = next((c for c in self.bot.cogs.values() if hasattr(c, "relay_start_cmd")), None)
        if comm_cog:
            await comm_cog.relay_start_cmd.callback(
                comm_cog,
                interaction,
                제목=self.novel_title.value.strip(),
                첫문장=self.first_line.value.strip(),
                목표턴=turns,
                공개모드=None,
                연속작성=None,
            )
        else:
            await core.safe_send_response(interaction, "❌ 릴레이 소설 모듈을 찾을 수 없습니다.", ephemeral=True)


class PartnerProposeUserSelectView(core.SafeView):
    """/설정 안에서 파트너를 신청할 유저를 UserSelect로 선택하는 뷰"""

    def __init__(self, user: Optional[discord.abc.User] = None, bot: Optional[commands.Bot] = None):
        super().__init__(timeout=600)
        self.user = user
        self.bot = bot
        u_sel = discord.ui.UserSelect(
            placeholder="💌 파트너(짝꿍)를 신청할 서버 멤버를 선택하세요...",
            min_values=1,
            max_values=1,
            row=0,
            custom_id="norosi:PartnerProposeUserSelectView:user_select",
        )
        u_sel.callback = self._on_user_picked
        self.add_item(u_sel)

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if not await super().interaction_check(interaction):
            return False
        if self.user and interaction.user.id != self.user.id:
            await core.safe_send_response(interaction, "❌ 본인의 파트너 신청 창만 조작할 수 있습니다.", ephemeral=True)
            return False
        if self.user is None:
            self.user = interaction.user
        return True

    async def _on_user_picked(self, interaction: discord.Interaction):
        uid_str = (interaction.data.get("values") or [None])[0] if isinstance(interaction.data, dict) else None
        if not uid_str or not str(uid_str).isdigit():
            await core.safe_send_response(interaction, "❌ 대상을 확인할 수 없습니다.", ephemeral=True)
            return
        target_id = int(uid_str)
        target_obj = (interaction.guild.get_member(target_id) if interaction.guild else None) or interaction.client.get_user(target_id)
        if target_obj is None:
            try:
                target_obj = await interaction.client.fetch_user(target_id)
            except Exception:
                pass
        if target_obj is None:
            await core.safe_send_response(interaction, "❌ 선택한 유저 정보를 불러올 수 없습니다.", ephemeral=True)
            return
        bot_ref = self.bot or interaction.client
        dday_cog = next((c for c in bot_ref.cogs.values() if hasattr(c, "partner_cmd")), None)
        if dday_cog:
            choice_req = app_commands.Choice(name="💌 파트너 신청하기", value="request")
            await dday_cog.partner_cmd.callback(dday_cog, interaction, 동작=choice_req, 유저=target_obj)
        else:
            await core.safe_send_response(interaction, "❌ 파트너 모듈을 찾을 수 없습니다.", ephemeral=True)


class CardTradeUserSelectView(core.SafeView):
    """/설정 안에서 1:1 카드 교환 상대방을 UserSelect로 선택해 교환 장터 스튜디오를 여는 뷰"""

    def __init__(self, user: Optional[discord.abc.User] = None, bot: Optional[commands.Bot] = None):
        super().__init__(timeout=600)
        self.user = user
        self.bot = bot
        u_sel = discord.ui.UserSelect(
            placeholder="🔄 1:1 카드를 교환할 서버 멤버를 선택하세요 (100💎)...",
            min_values=1,
            max_values=1,
            row=0,
            custom_id="norosi:CardTradeUserSelectView:user_select",
        )
        u_sel.callback = self._on_user_picked
        self.add_item(u_sel)

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if not await super().interaction_check(interaction):
            return False
        if self.user and interaction.user.id != self.user.id:
            await core.safe_send_response(interaction, "❌ 본인의 카드 교환 창만 조작할 수 있습니다.", ephemeral=True)
            return False
        if self.user is None:
            self.user = interaction.user
        return True

    async def _on_user_picked(self, interaction: discord.Interaction):
        uid_str = (interaction.data.get("values") or [None])[0] if isinstance(interaction.data, dict) else None
        if not uid_str or not str(uid_str).isdigit():
            await core.safe_send_response(interaction, "❌ 대상을 확인할 수 없습니다.", ephemeral=True)
            return
        target_id = int(uid_str)
        target_obj = (interaction.guild.get_member(target_id) if interaction.guild else None) or interaction.client.get_user(target_id)
        if target_obj is None:
            try:
                target_obj = await interaction.client.fetch_user(target_id)
            except Exception:
                pass
        if target_obj is None:
            await core.safe_send_response(interaction, "❌ 선택한 유저 정보를 불러올 수 없습니다.", ephemeral=True)
            return
        bot_ref = self.bot or interaction.client
        gacha_cog = next((c for c in bot_ref.cogs.values() if hasattr(c, "card_trade_cmd")), None) if bot_ref else None
        if gacha_cog:
            await gacha_cog.card_trade_cmd.callback(gacha_cog, interaction, 상대유저=target_obj, 내카드=None, 상대카드=None)
        else:
            await core.safe_send_response(interaction, "❌ 가챠 모듈을 찾을 수 없습니다.", ephemeral=True)


class CardGiftQuickModal(core.SafeModal, title="🎁 파트너에게 보유 카드 선물 (50💎)"):
    _modal_intro = "중복 보유 중인 카드를 파트너에게 선물합니다. 전송 수수료 50💎이 차감됩니다."
    _modal_field_descriptions = {
        "card_query": "선물할 보유 카드의 캐릭터명이나 제목 일부를 입력하세요.",
        "gift_msg": "카드와 함께 전달할 짧은 응원 메시지입니다. (선택)",
    }
    card_query = discord.ui.TextInput(
        label="선물할 보유 카드 ID 또는 캐릭터/카드명",
        placeholder="예: 101 또는 카나데",
        required=True,
        max_length=60,
    )
    gift_msg = discord.ui.TextInput(
        label="파트너에게 함께 전할 선물 메시지 (선택)",
        placeholder="예: 생일 축하해! 이 카드 선물할게 💖",
        required=False,
        max_length=100,
    )

    def __init__(self, bot: commands.Bot):
        super().__init__()
        self.bot = bot

    async def on_submit(self, interaction: discord.Interaction):
        bot_ref = self.bot or interaction.client
        gacha_cog = next((c for c in bot_ref.cogs.values() if hasattr(c, "card_gift_cmd")), None) if bot_ref else None
        if not gacha_cog:
            await core.safe_send_response(interaction, "❌ 가챠 모듈을 찾을 수 없습니다.", ephemeral=True)
            return
        data = core.get_cached_data_ro()
        u_key = str(interaction.user.id)
        u_cards = core.safe_get_dict(data, "gacha_users", core.GLOBAL_GACHA_BUCKET, u_key, "cards")
        cid, _ = gacha.GachaCog._find_user_card_by_query(u_cards, self.card_query.value.strip())
        await gacha_cog.card_gift_cmd.callback(
            gacha_cog,
            interaction,
            내카드=cid or self.card_query.value.strip(),
            메시지=(self.gift_msg.value or "").strip() or None,
        )


class SekaiDeckCustomModal(core.SafeModal, title="✏️ 프로세카 5인 유닛 덱 직접 편성"):
    _modal_intro = '프로세카 5인 유닛 덱의 각 슬롯에 배치할 카드를 직접 지정합니다.'
    _modal_field_descriptions = {
        "slot1": "1번 리더 슬롯에 배치할 캐릭터명 또는 카드명",
        "slot2": "2번 슬롯에 배치할 캐릭터명 또는 카드명",
        "slot3": "3번 슬롯에 배치할 캐릭터명 또는 카드명",
        "slot4": "4번 슬롯에 배치할 캐릭터명 또는 카드명",
        "slot5": "5번 슬롯에 배치할 캐릭터명 또는 카드명",
    }
    slot1 = discord.ui.TextInput(label="1번 슬롯 (👑 리더) 카드 ID 또는 이름", placeholder="예: 101 또는 카나데", required=True, max_length=50)
    slot2 = discord.ui.TextInput(label="2번 슬롯 카드 ID 또는 이름 (선택)", placeholder="비워두면 1인/일부 슬롯만 편성", required=False, max_length=50)
    slot3 = discord.ui.TextInput(label="3번 슬롯 카드 ID 또는 이름 (선택)", required=False, max_length=50)
    slot4 = discord.ui.TextInput(label="4번 슬롯 카드 ID 또는 이름 (선택)", required=False, max_length=50)
    slot5 = discord.ui.TextInput(label="5번 슬롯 카드 ID 또는 이름 (선택)", required=False, max_length=50)

    def __init__(self, bot: commands.Bot):
        super().__init__()
        self.bot = bot

    async def on_submit(self, interaction: discord.Interaction):
        bot_ref = self.bot or interaction.client
        gacha_cog = next((c for c in bot_ref.cogs.values() if hasattr(c, "set_deck_cmd")), None) if bot_ref else None
        if not gacha_cog:
            await core.safe_send_response(interaction, "❌ 가챠 모듈을 찾을 수 없습니다.", ephemeral=True)
            return
        data = core.get_cached_data_ro()
        u_key = str(interaction.user.id)
        u_cards = core.safe_get_dict(data, "gacha_users", core.GLOBAL_GACHA_BUCKET, u_key, "cards")
        raw_inputs = [self.slot1.value, self.slot2.value, self.slot3.value, self.slot4.value, self.slot5.value]
        resolved_ids: List[Optional[str]] = []
        for q in raw_inputs:
            q_s = (q or "").strip()
            if not q_s:
                resolved_ids.append(None)
                continue
            cid, _ = gacha.GachaCog._find_user_card_by_query(u_cards, q_s)
            resolved_ids.append(cid or q_s)
        await gacha_cog.set_deck_cmd.callback(
            gacha_cog,
            interaction,
            리더=resolved_ids[0] or "",
            멤버2=resolved_ids[1],
            멤버3=resolved_ids[2],
            멤버4=resolved_ids[3],
            멤버5=resolved_ids[4],
        )


class SekaiDeckManageView(core.SafeView):
    """5인 유닛 덱 현황 창에서 자동 최고 종합력 편성 또는 직접 편성을 수행하는 뷰"""
    _v2_hero_cta = ("auto_deck_btn",)

    def __init__(self, user: discord.abc.User, bot: commands.Bot):
        super().__init__(timeout=600)
        self.user = user
        self.bot = bot

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if not await super().interaction_check(interaction):
            return False
        if self.user and interaction.user.id != self.user.id:
            await core.safe_send_response(interaction, "❌ 본인의 덱 편성 창만 조작할 수 있습니다.", ephemeral=True)
            return False
        if self.user is None:
            self.user = interaction.user
        return True

    @discord.ui.button(label="⚡ 최고 종합력 5인 자동 편성", style=discord.ButtonStyle.success, row=0)
    async def auto_deck_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        await core.safe_defer(interaction, ephemeral=True)
        u_key = str(interaction.user.id)
        u_disp = interaction.user.display_name

        def _auto_build_deck():
            with core._DATA_LOCK:
                data = core.load_data()
                u_cards = core.safe_get_dict(data, "gacha_users", core.GLOBAL_GACHA_BUCKET, u_key, "cards")
                if not u_cards:
                    return "NO_CARDS", None, None
                sorted_items = sorted(
                    [(str(cid), c) for cid, c in u_cards.items() if isinstance(c, dict)],
                    key=lambda item: (-core.get_card_power(item[1]), -int(item[1].get("star_num", 1))),
                )
                chosen_ids: List[str] = []
                chosen_chars = set()
                for cid, c in sorted_items:
                    char_ident = c.get("char_id") or c.get("char_name")
                    if char_ident in chosen_chars:
                        continue
                    chosen_chars.add(char_ident)
                    chosen_ids.append(cid)
                    if len(chosen_ids) >= 5:
                        break
                if not chosen_ids:
                    return "NO_VALID", None, None
                profile = core.ensure_user_profile(data, u_key, u_disp)
                profile["deck"] = chosen_ids
                u_gacha = core.ensure_dict_path(data, "gacha_users", core.GLOBAL_GACHA_BUCKET, u_key)
                u_gacha["deck"] = chosen_ids
                core.save_data(data)
                return "OK", chosen_ids, dict(u_cards)

        status, chosen_ids, u_cards = await asyncio.to_thread(_auto_build_deck)
        if status == "NO_CARDS":
            await interaction.followup.send("❌ 보유한 카드가 없습니다. 프로세카 뽑기로 먼저 카드를 획득해 주세요!", ephemeral=True)
            return
        if status != "OK" or not chosen_ids or not u_cards:
            await interaction.followup.send("❌ 편성 가능한 카드를 찾을 수 없습니다.", ephemeral=True)
            return

        total_power = 0
        lines = []
        for idx, cid in enumerate(chosen_ids, start=1):
            c = u_cards[cid]
            p_val = core.get_card_power(c)
            total_power += p_val
            badge = "👑 **[리더]**" if idx == 1 else f"🎸 **[슬롯 {idx}]**"
            lines.append(f"{badge} **{c.get('rarity_label', '★1')} [{c.get('prefix', '')}] {c.get('char_name', '')}** (`Lv.{c.get('level', 1)}` · `⚔️ {p_val:,}`)")
        embed = discord.Embed(
            title=f"⚡ {interaction.user.display_name}님의 최고 종합력 5인 덱 자동 편성 완료! (⚔️ {total_power:,})",
            description="\n".join(lines),
            color=discord.Color.from_rgb(0, 204, 221),
            timestamp=datetime.datetime.now(core.KST),
        )
        await core.safe_edit_response(interaction, embed=embed, view=self)

    @discord.ui.button(label="5인 직접 편성", style=discord.ButtonStyle.primary, emoji="✏️", row=0)
    async def manual_deck_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        await core.safe_send_modal(interaction, SekaiDeckCustomModal(self.bot or interaction.client))


class BotBannerModal(core.SafeModal, title="🖼️ [봇주 전용] 봇 프로필 배너 변경/초기화"):
    _modal_intro = '[봇주 전용] 봇 프로필 배너를 파일 업로드·URL로 변경하거나 초기화합니다.'
    _modal_field_descriptions = {
        'banner_file': 'PNG/JPG/GIF/WEBP 배너 이미지를 직접 업로드합니다. (선택)',
        'banner_url': '직접 업로드 대신 사용할 외부 이미지 URL입니다. (선택)',
        'reset_banner': '체크 시 현재 설정된 봇 배너를 제거합니다.',
    }
    def __init__(self):
        super().__init__()
        self.banner_file = discord.ui.FileUpload(
            required=False,
            max_values=1,
        )
        self.banner_url = discord.ui.TextInput(
            placeholder="https://... (직접 업로드 대신 URL 입력 시)",
            required=False,
            max_length=400,
        )
        self.reset_banner = discord.ui.Checkbox(default=False)
        self.add_item(discord.ui.Label(
            text="배너 이미지 파일 직접 업로드 (선택)",
            description="PNG/JPG/GIF/WEBP 이미지를 바로 올릴 수 있어요",
            component=self.banner_file,
        ))
        self.add_item(discord.ui.Label(text="또는 이미지 URL 입력 (선택)", component=self.banner_url))
        self.add_item(discord.ui.Label(
            text="기존 배너 초기화",
            description="체크 시 현재 봇 배너를 제거합니다",
            component=self.reset_banner,
        ))

    async def on_submit(self, interaction: discord.Interaction):
        import bot as bot_mod
        raw = (self.banner_url.value or "").strip()
        uploaded = list(self.banner_file.values or [])
        if self.reset_banner.value or raw.lower() in ("초기화", "제거", "삭제", "reset", "none", "clear"):
            await bot_mod.set_bot_banner_slash(interaction, 이미지=None, 이미지url=None, 초기화=True)
        elif uploaded:
            await bot_mod.set_bot_banner_slash(interaction, 이미지=uploaded[0], 이미지url=None, 초기화=False)
        elif raw:
            await bot_mod.set_bot_banner_slash(interaction, 이미지=None, 이미지url=raw, 초기화=False)
        else:
            await core.safe_send_response(
                interaction,
                "❌ 배너 이미지 파일 업로드, 이미지 URL 입력, 또는 `기존 배너 초기화` 체크 중 하나를 선택해 주세요.",
                ephemeral=True,
            )

# ==========================================
# ⭐ 나만의 `/설정` 홈 즐겨찾기 단축바 카탈로그 & 편집 뷰
# ==========================================
HOME_SHORTCUT_CATALOG: List[Dict[str, Any]] = [
    {"key": "att", "label": "출석체크", "short": "출석", "emoji": "📅", "style": discord.ButtonStyle.success, "desc": "오늘 출석 도장 & 크리스탈 수령", "cb_name": "_act_attendance"},
    {"key": "prof", "label": "프로필카드", "short": "명함", "emoji": "🪪", "style": discord.ButtonStyle.primary, "desc": "통합 PNG 프로필 카드 발급", "cb_name": "_act_profile_card_png"},
    {"key": "p10", "label": "프세카10연", "short": "가챠", "emoji": "🌈", "style": discord.ButtonStyle.secondary, "desc": "프로세카 10연차 즉시 뽑기", "cb_name": "_act_sekai_pull_10"},
    {"key": "fish", "label": "낚시 출조", "short": "낚시", "emoji": "🎣", "style": discord.ButtonStyle.secondary, "desc": "호수·강·바다 낚시 출조", "cb_name": "_act_fishing_cast"},
    {"key": "rank", "label": "통합 랭킹", "short": "랭킹", "emoji": "🏆", "style": discord.ButtonStyle.primary, "desc": "전 분야 8종 서버 랭킹 허브", "cb_name": "_act_ranking_hub"},
    {"key": "routine", "label": "일일 루틴", "short": "루틴", "emoji": "☀️", "style": discord.ButtonStyle.success, "desc": "오늘의 일일 루틴 한눈에 보기", "cb_name": "_act_daily_routine"},
    {"key": "weekly", "label": "주간 미션", "short": "미션", "emoji": "🎯", "style": discord.ButtonStyle.primary, "desc": "통합 주간 미션 & 올클리어 보상", "cb_name": "_act_weekly_missions"},
    {"key": "radio", "label": "무드 라디오", "short": "BGM", "emoji": "📻", "style": discord.ButtonStyle.primary, "desc": "분위기별 음성 라디오", "cb_name": "_act_mood_radio"},
    {"key": "event", "label": "예약 이벤트", "short": "행사", "emoji": "🗓️", "style": discord.ButtonStyle.primary, "desc": "RSVP 참가 신청표 & 자동 리마인드", "cb_name": "_act_guild_events"},
    {"key": "pl", "label": "플리스튜디오", "short": "플리", "emoji": "💿", "style": discord.ButtonStyle.secondary, "desc": "내 플레이리스트 제작 & 자동재생", "cb_name": "_act_playlist_studio"},
    {"key": "gi10", "label": "원신 10연", "short": "원신", "emoji": "🌠", "style": discord.ButtonStyle.secondary, "desc": "원신 기원 10연차 뽑기", "cb_name": "_act_gi_pull_10"},
    {"key": "hsr10", "label": "스타레일10", "short": "스타", "emoji": "🚄", "style": discord.ButtonStyle.secondary, "desc": "스타레일 워프 10연차 뽑기", "cb_name": "_act_hsr_warp_10"},
    {"key": "farm", "label": "개인 농장", "short": "농장", "emoji": "🌾", "style": discord.ButtonStyle.success, "desc": "개인 농장 작물 재배 & 수확", "cb_name": "_act_life_farm"},
    {"key": "todo", "label": "오늘 목표", "short": "목표", "emoji": "🌱", "style": discord.ButtonStyle.success, "desc": "오늘 할 일 & 은하수 잔디 보드", "cb_name": "_act_todo_grass"},
    {"key": "pomo", "label": "뽀모도로", "short": "집중", "emoji": "⏳", "style": discord.ButtonStyle.secondary, "desc": "집중/휴식 스터디 타이머 실행", "cb_name": "_act_pomodoro"},
    {"key": "weather", "label": "실시간날씨", "short": "날씨", "emoji": "🌤️", "style": discord.ButtonStyle.secondary, "desc": "기상청 기온·미세먼지 조회", "cb_name": "_act_weather"},
    {"key": "dday", "label": "D-Day보드", "short": "일정", "emoji": "📋", "style": discord.ButtonStyle.secondary, "desc": "서버 D-Day 일정 전광판", "cb_name": "_act_dday_list"},
    {"key": "dday_past", "label": "지나간D-Day", "short": "과거", "emoji": "🕰️", "style": discord.ButtonStyle.secondary, "desc": "지나간 D-Day 추억 보관소 전체 조회", "cb_name": "_sub_dday_past"},
    {"key": "showcase", "label": "쇼케이스", "short": "자랑", "emoji": "🌟", "style": discord.ButtonStyle.secondary, "desc": "내 수집품 통합 자랑 카드", "cb_name": "_act_showcase"},
    {"key": "exchange", "label": "화폐 환전", "short": "환전", "emoji": "💱", "style": discord.ButtonStyle.secondary, "desc": "골드⇄크리스탈 안전 환전소", "cb_name": "_act_currency_exchange"},
    {"key": "battle", "label": "즉석 대전", "short": "대전", "emoji": "🎲", "style": discord.ButtonStyle.success, "desc": "주사위 · 초성 · OX · 숫자야구 · 라이어 · 빙고", "cb_name": "_act_mini_battle_hub"},
    {"key": "sponsor", "label": "후원하기", "short": "후원", "emoji": "💖", "style": discord.ButtonStyle.secondary, "desc": "순수 자발적 후원 · 전용 치장 칭호/배지", "cb_name": "_act_sponsor"},
    {"key": "invite", "label": "봇 초대", "short": "초대", "emoji": "🤖", "style": discord.ButtonStyle.primary, "desc": "외부 서버 봇 초대 링크 & 공식 서포트 서버", "cb_name": "_act_invite"},
    {"key": "terms", "label": "약관·개인정보", "short": "약관", "emoji": "📜", "style": discord.ButtonStyle.secondary, "desc": "이용약관 · 개인정보 처리방침 · 면책 고지", "cb_name": "_act_terms_privacy"},
    {"key": "data_delete", "label": "데이터 삭제", "short": "삭제", "emoji": "🗑️", "style": discord.ButtonStyle.danger, "desc": "내 개인 데이터 즉시 영구 삭제 (/데이터삭제)", "cb_name": "_act_user_data_delete"},
    {"key": "search", "label": "기능 검색", "short": "검색", "emoji": "🔍", "style": discord.ButtonStyle.primary, "desc": "키워드로 90+ 기능 즉시 검색 & 실행", "cb_name": "_act_feature_search"},
    {"key": "achievements", "label": "업적 뱃지", "short": "업적", "emoji": "🏅", "style": discord.ButtonStyle.primary, "desc": "크로스 기능 13종 업적·뱃지 달성 현황", "cb_name": "_act_achievements"},
]
HOME_SHORTCUT_MAP: Dict[str, Dict[str, Any]] = {item["key"]: item for item in HOME_SHORTCUT_CATALOG}
HOME_SHORTCUT_KEYS: set[str] = set(HOME_SHORTCUT_MAP.keys())

_COMPACT_BTN_LABEL_OVERRIDES: Dict[str, str] = {
    # 2단계 카테고리 버튼 (모바일 3x2 균일 4글자 · 92px 격자 정렬, 검색/임베드 원본 라벨 유지)
    # 🌐 일반 1~3p
    "오늘 출석체크": "출석체크",
    "월간 출석달력": "출석달력",
    "출석체크 랭킹": "출석랭킹",
    "D-Day 전광판": "디데이판",
    "생일 전광판": "생일보드",
    "프로세카 미래시·이벤트": "세카이표",
    "플리 스튜디오": "플리관리",
    "무드 음성 라디오": "무드방송",
    "지금 음악추천": "음악추천",
    "내 애청곡 보관함": "애청곡함",
    "즉석재생·리모컨·EQ": "음성제어",
    "배속·헤드셋·음성방": "배속제어",
    "내 임시음성방 리모컨": "내음성방",
    "실시간 서버통계": "서버통계",
    "채팅·음성 랭크": "활동랭크",
    "게임 파티모집": "파티모집",
    "예약 이벤트 RSVP": "예약일정",
    "실시간 날씨": "날씨예보",
    "협동 릴레이소설": "릴레이글",
    "봇 건의 & 피드백": "봇건의함",
    # ⚙️ 고급 1~3p (4글자) & 4p (3글자 · 4열 정렬)
    "서버 기능 ON/OFF": "기능관리",
    "자동 역할 지급": "자동역할",
    "역할 관리·전체지급": "역할관리",
    "역할버튼 빠른제작": "역할버튼",
    "반응역할 스튜디오": "반응역할",
    "스마트 공지발송": "공지발송",
    "1:1 문의티켓 설정": "문의티켓",
    "실시간 카운트다운": "타이머판",
    "임시음성방 설정": "자동음성",
    "자동 고정메시지": "고정공지",
    "SNS 링크보정 설정": "링크보정",
    "레이드 비상방어": "비상방어",
    "이모지 업스케일": "화질확대",
    "실시간 감사로그": "감사로그",
    "채팅 내역 아카이브": "채팅내역",
    "환영/작별 배너 설정": "환영배너",
    "채널 메시지청소": "채팅청소",
    "비활성 멤버감사": "잠수감사",
    "D-Day & 채널 설정": "일정채널",
    "음악 스케줄러 설정": "음악예약",
    "서버 데이터초기화": "초기화창",
    "[봇주인] 프로세카 픽업": "프세카",
    "[봇주인] 원신 픽업": "원신픽",
    "[봇주인] 스타레일 픽업": "스타픽",
    "[봇주인] 낚시 배너": "낚시픽",
    "[봇주인] 터미널·GitHub": "터미널",
    "[봇주인] 백업 & 동기화": "백업실",
    "[봇주인] 봇 상태 진단": "봇진단",
    # 🎮 미니게임 1~4p
    "프로세카 10회 뽑기": "세카뽑기",
    "가챠등록·천장·셀렉트": "천장교환",
    "세카이 라이브": "협동공연",
    "마스터 랭크 돌파": "랭크돌파",
    "3D 의상실 & 헤어": "의상헤어",
    "마이세카이 미니룸": "세카이룸",
    "원신 10회 기원": "원신기원",
    "원신 배너·무기·성유물": "원신배너",
    "원신 페이몬 상점": "원신상점",
    "스타레일 10회 워프": "스타워프",
    "스타레일 배너·광추·유물": "스타배너",
    "스타레일 상점": "스타상점",
    "낚시 출조 (3대수역)": "낚시출조",
    "주말·제철 낚시대회": "낚시대회",
    "내 프라이빗 수족관": "내수족관",
    "낚시 장비·미끼상점": "낚시상점",
    "생활 통합 대시보드": "생활허브",
    "농장·공동농장·펫·요리": "농장요리",
    "타인의 삶 플레이": "타인의삶",
    "타인의 삶 엔딩도감": "인생도감",
    "실시간 끝말잇기": "끝말잇기",
    "스릴 러시안룰렛": "룰렛게임",
    "통합 도감 & 확률표": "통합도감",
    "통합 랭킹 보드": "통합랭킹",
    # 👤 개인 1~4p
    "통합 PNG 프로필카드": "내프로필",
    "프로세카 내 프로필": "세카정보",
    "최애(오시) 설정": "최애설정",
    "칭호 상점 & 배지": "칭호상점",
    "크리스탈 송금": "재화송금",
    "내 디스코드 정보": "계정정보",
    "프로세카 보관함": "카드창고",
    "중복카드 선택·일괄환전": "중복환전",
    "5인 덱 & 카드강화": "카드강화",
    "원신 보관함 & 파티": "원신창고",
    "스타레일 보관함·편대": "스타창고",
    "낚시 가방 & 퀘스트": "낚시가방",
    "오늘목표 & 은하수잔디": "오늘목표",
    "뽀모도로 집중모드": "집중모드",
    "하드코어 스터디": "열공모드",
    "개인 스마트 알림예약": "알림설정",
    "나만의 비밀 D-Day": "비밀일정",
    "내 생일 & 파트너": "생일짝꿍",
    "오늘의 일일 루틴": "일일루틴",
    "통합 주간 미션": "주간미션",
    "골드⇄크리스탈 환전": "화폐환전",
    "내 수집품 쇼케이스": "쇼케이스",
    "파트너 농장 물주기": "짝꿍농장",
    "즉석 미니 대전": "즉석대전",
    # 3단계 세부 제어판 & 토글 공통 간결 라벨
    "역할버튼": "역할버튼",
    "원신 10연": "원신 10연",
    "마스터 랭크": "마스터 랭크",
    "3D 의상실": "3D 의상실",
    "프로세카 10연": "프세카 10연",
    "스타레일 10연": "스타 10연",
    "스타레일 워프 확률표": "스타 확률표",
    "스타레일 워프랭킹": "스타 랭킹",
    "한섭(KR) 실시간 이벤트": "한섭 이벤트",
    "일섭(JP) 실시간 이벤트": "일섭 이벤트",
    "현재 채널 소설 현황/이어쓰기": "소설 현황",
    "완결 릴레이소설 명작집": "완결 명작집",
    "현재 채널에 티켓패널 생성": "티켓 생성",
    "커스텀 제목/설명 패널 생성": "커스텀 패널",
    "담당자·채널·방식 통합 설정": "담당자 설정",
    "서버 티켓 전체 목록 (담당자)": "티켓 목록",
    "현재 티켓 멤버 추가/제거 (담당자)": "멤버 관리",
    "현재 티켓 채널 닫기 (상담자/담당자)": "티켓 닫기",
    "현재 티켓 삭제 (담당자 전용)": "티켓 삭제",
    "고정메시지 상세 설정 패널": "상세 설정",
    "현재 채널 제목·본문 빠른작성": "본문 작성",
    "현재 채널 켜기/일시중지 토글": "켜기·중지",
    "서버 고정메시지 목록": "고정글 목록",
    "현재 채널 고정메시지 해제": "고정글 해제",
    "채널·카테고리·알림 설정": "채널·알림",
    "새 D-Day & 전광판 등록": "새 D-Day",
    "D-Day 전광판 & 삭제": "전광판·삭제",
    "지나간 D-Day 보관소": "지난 보관소",
    "현재 채널 9시 알림 지정": "9시 알림",
    "현재 카테고리 기본지정": "기본 카테고리",
    "현재 채널을 7시 모닝추천 지정": "7시 추천방",
    "모닝음악 장르·아티스트·플리 설정": "장르·플리",
    "맞춤 시각 음악알람 스케줄러": "음악 알람",
    "440Hz 음성 오디오 진단": "오디오 진단",
    "서버 설정·권한 자가진단": "권한·설정 진단",
    "권한·설정 진단": "권한 진단",
    "D-Day & 음악설정 초기화": "일정·음악",
    "D-Day·음악 리셋": "일정·음악",
    "프로세카 초기화": "프세카 리셋",
    "프로세카 통합 보관함 초기화 (봇주)": "프세카 리셋",
    "원신 통합 보관함 초기화 (봇주)": "원신 리셋",
    "스타레일 통합 보관함 초기화 (봇주)": "스타 리셋",
    "서버 전체 데이터 영구 파기": "전체 파기",
    "한섭 실시간 이벤트 자동맞춤": "한섭 자동",
    "일반 픽업 배너 (★4·생일 3%)": "일반(3%)",
    "컬러풀 페스 (★4·생일 6% 2배)": "페스(6%)",
    "생일 기념 배너 전환": "생일 배너",
    "셀렉트 티켓 지급·관리": "셀렉트 티켓",
    "수동 유닛·캐릭터·한정 설정": "수동 픽업",
    "기본 상시 픽업으로 초기화": "기본 복원",
    "현재 배너 확률표 확인": "배너 확률표",
    "KST 2시간 자동 로테이션 적용": "2시간 순환",
    "수동 5성·4성·무기·성유물 설정": "수동 픽업",
    "수동 5성·4성·광추·유물 설정": "수동 픽업",
    "원신 기본 픽업 초기화": "기본 복원",
    "스타레일 기본 픽업 초기화": "기본 복원",
    "현재 원신 확률 & 픽업 확인": "확률 확인",
    "현재 스타레일 확률 & 픽업 확인": "확률 확인",
    "전천후 기상 배너 (날씨·시간 무관)": "전천후 기상",
    "성급 확률 UP 배너 (★3~★5 ↑)": "성급 확률",
    "대물·변이 특화 배너 (체장·변이 ↑)": "대물·변이",
    "일반 출조로 초기화 (기본값)": "일반 복원",
    "현재 낚시 배너 상태 확인": "배너 상태",
    "원격 콘솔 채널 연동": "콘솔 연동",
    "원격 콘솔 연동 해제": "콘솔 해제",
    "터미널로그 연동 · 상세 버전": "터미널 상세",
    "터미널로그 연동 · 요약 버전": "터미널 요약",
    "현재 서버 터미널로그 해제": "터미널 해제",
    "현재 채널 GitHub 배포알림 연동": "GitHub 연동",
    "현재 서버 GitHub 배포알림 해제": "GitHub 해제",
    "통합 운영 콘솔 (!운영리포트)": "운영 콘솔",
    "일별 압축 스냅샷 보관함 (!백업)": "스냅샷 백업",
    "글로벌 점검 모드 ON/OFF (!점검)": "점검 모드",
    "현재 서버 구조 JSON 백업": "JSON 백업",
    "서버 JSON백업": "JSON 백업",
    "봇 전체 DB JSON 백업": "DB 백업",
    "전체 DB백업": "DB 백업",
    "Firebase 연결점검 & 즉시동기화": "FB 동기화",
    "Firebase 동기화": "FB 동기화",
    "슬래시 명령어 즉시 동기화 패널": "명령어 동기화",
    "봇 프로필 배너 변경/초기화": "봇 배너",
    "후원자 칭호·배지 관리 (!후원자-관리)": "후원자 관리",
    "유저·서버 차단 관리 (블랙리스트)": "차단 관리",
    "현재 서버 설정·권한 자가진단": "자가진단",
    "프로세카 카드도감": "프세카 도감",
    "스타레일 은하 아카이브": "스타 도감",
    "낚시 36,700종 어류도감": "어류 도감",
    "타인의 삶 1,000엔딩 도감": "인생 도감",
    "프로세카 배너 확률표": "프세카 확률",
    "낚시 현재 배너 현황": "낚시 배너",
    "출석체크 랭킹 Top 10": "출석 랭킹",
    "프로세카 가챠랭킹": "프세카 랭킹",
    "원신 수집·명예의전당": "원신 랭킹",
    "낚시 최대어(cm·kg) 랭킹": "대물 랭킹",
    "주말·제철 낚시대회 순위": "대회 순위",
    "타인의 삶 엔딩랭킹": "인생 랭킹",
    "통합 순자산·크리스탈 랭킹": "자산 랭킹",
    "프로세카 가챠 등록 (★1 지급)": "사전 등록",
    "프로세카 10회 연속뽑기": "10연 뽑기",
    "프로세카 1회 단차뽑기": "1회 뽑기",
    "200배지 천장 교환소": "천장 교환",
    "셀렉트 리스트 가챠 (티켓)": "셀렉트",
    "캐릭터 랭크 & 칭호 깃발": "캐랭·깃발",
    "일일 운명 다시뽑기 (3세트 택1)": "운명 리롤",
    "리세마라 연습 시뮬레이터": "리세 연습",
    "오늘의 생일 무료 단차": "생일 무료",
    "현재 배너 상세 확률표": "상세 확률",
    "캐릭터 기원 ① (10연차)": "캐릭① 10연",
    "캐릭터 기원 ② (10연차)": "캐릭② 10연",
    "신의 주조 무기 (10연차)": "무기 10연",
    "비경 성유물 기원 (10연차)": "성유물 10연",
    "상시 세상 여행 (10연차)": "상시 10연",
    "캐릭터 기원 ① (1회 단차)": "캐릭① 단차",
    "리세마라 연습모드 (10연 무료)": "연습 10연",
    "신의 궤도 (무기 정가 지정)": "신의 궤도",
    "캐릭터 워프 ① (10연차)": "캐릭① 10연",
    "캐릭터 워프 ② (10연차)": "캐릭② 10연",
    "세월의 응고 광추 (10연차)": "광추 10연",
    "터널 유물 워프 (10연차)": "유물 10연",
    "상시 뭇별의 워프 (10연차)": "상시 10연",
    "캐릭터 워프 ① (1회 단차)": "캐릭① 단차",
    "상시 300회 5성 선택권": "300회 선택",
    "개인 농장 (파종·물주기·수확)": "개인 농장",
    "서버 공동농장 (협동 농사)": "공동 농장",
    "펫 입양 & 돌보기 (6종)": "펫 돌보기",
    "생선 요리 & 요리도감": "생선 요리",
    "내 활성 통합 버프 확인": "활성 버프",
    "오늘의 일일 루틴 허브": "일일 루틴",
    "내 5인 덱 현황 & 편성": "5인 덱",
    "보유 카드 레벨업 강화": "카드 강화",
    "마스터 랭크(✦MR) 돌파": "MR 돌파",
    "중복 카드 크리스탈 환전": "중복 환전",
    "1:1 카드 교환 장터 (100💎)": "카드 교환",
    "파트너 카드 선물 (50💎)": "카드 선물",
    "내 보유 카드 키워드 검색": "카드 검색",
    "특수 뽑기·천장·셀렉트": "특수 뽑기",
    "원신 보관함 (육성·잠금)": "원신 보관함",
    "원신 4인 파티 편성": "원신 파티",
    "원신 여행자 프로필 조회": "여행자 정보",
    "여행자 프로필 설정 (대표캐/문구)": "프로필 설정",
    "배너별 기원 & 연습모드": "배너별 기원",
    "스타레일 보관함 (육성·잠금)": "스타 보관함",
    "스타레일 4인 개척 편대": "4인 편대",
    "스타레일 개척자 프로필 조회": "개척자 정보",
    "개척자 프로필 설정 (대표캐/문구)": "프로필 설정",
    "상시 300회 5성 선택": "300회 선택",
    "스타레일 스타라이트·헤르타 상점": "스타 상점",
    "배너별 워프 & 연습모드": "배너별 워프",
    "내 물고기 가방 (스마트정리·선물)": "물고기 가방",
    "실시간 어시장 시세 & 특가": "어시장 시세",
    "서버 협동 대어 보스 레이드": "보스 레이드",
    "장비 강화·미끼 제작 공방": "강화·공방",
    "내 프라이빗 수족관 (PNG·먹이)": "내 수족관",
    "일일 낚시 퀘스트 (3종)": "낚시 의뢰",
    "낚시 장비·미끼 상점": "장비·상점",
    "내 낚시꾼 라이선스 프로필": "낚시 정보",
    "실시간 낚시 기상 & 조황 예보": "기상·예보",
    "1:1 대물 낚시 대결 (무료 친선)": "낚시 대결",
    "생일 전광판 & 내 생일 등록": "생일 전광판",
    "내 파트너 스튜디오 열기": "파트너 허브",
    "파트너 농장 대신 물주기": "대신 물주기",
    "파트너(짝꿍) 신청하기": "파트너 신청",
    "파트너 관계 해제하기": "파트너 해제",
    "나만의 비밀 D-Day 보드": "비밀 D-Day",
    "한섭 미래시 캘린더": "한섭 미래시",
    "새 릴레이소설 시작": "소설 시작",
    "진행 중 소설 중단": "소설 중단",
    "0.75x 감성 배속": "0.75x 배속",
    "1.0x 표준 배속": "1.0x 표준",
    "1.25x 경쾌 배속": "1.25x 배속",
    "1.5x 나이트코어": "1.5x 배속",
    "2.0x 초고속 배속": "2.0x 배속",
    "봇 헤드셋 토글": "헤드셋 토글",
    # 서버 기능 ON/OFF 모듈명 자연 축약
    "출석 · D-Day · 생일 · 일정": "출석·일정",
    "음악 · 플리 · 무드라디오 · 음성": "음악·라디오",
    "서버통계 · 파티 · 예약 · 날씨 · 소설": "통계·파티",
    "프로세카 가챠 · 라이브 · 의상 · 덱": "프로세카",
    "원신 기원 · 상점 · 보관함 · 파티": "원신",
    "스타레일 워프 · 상점 · 보관함 · 편대": "스타레일",
    "통합 낚시 · 수족관 · 대회 · 어시장": "통합 낚시",
    "농장 · 공동농장 · 펫 · 요리 생활": "농장·펫·요리",
    "타인의삶 · 끝말잇기 · 룰렛 · 도감/랭킹": "게임·도감",
    "프로필 · 오시 · 칭호 · 송금 · 환전": "프로필·경제",
    "일일루틴 · 주간미션 · 잔디 · 스터디 · 파트너": "루틴·스터디",
    "서버 관리 도구 (역할·공지·티켓·청소)": "관리 도구",
    "서버 자동화 6종 (기본 OFF 기능 모음)": "자동화 6종",
    # 개별 서버 기능 ON/OFF 버튼 자연 축약
    "배속 · 헤드셋 제어": "배속·헤드셋",
    "프로세카 뽑기 · 천장 · 셀렉트": "프세카 뽑기",
    "세카이 협동 라이브": "세카이 곡",
    "마스터 랭크 & 캐랭 깃발": "마스터·캐랭",
    "프로세카 보관함 · 5인 덱 · 교환": "보관함·덱",
    "프로세카 도감 · 확률표 · 랭킹": "도감·랭킹",
    "전 분야 통합 랭킹 보드": "통합 랭킹",
    "프로세카 내 프로필 & 오시 설정": "프세카 정보",
    "내 생일 & 파트너 스튜디오": "생일·파트너",
    "역할 관리 · 자동/전체 지급": "역할·자동",
    "역할버튼 빠른제작 & 반응역할": "역할·반응",
    "1:1 문의티켓 시스템": "1:1 티켓",
    "자동 고정메시지 (Sticky)": "고정메시지",
    "채널 메시지청소 & 잠수감사": "청소·감사",
    "D-Day/음악 스케줄러 & 초기화": "일정·음악",
}

_PAREN_TAIL_RE = re.compile(r"\s*\([^)]*\)\s*$")
_BRACKET_PREFIX_RE = re.compile(r"^\[[^\]]+\]\s*")


def _display_units(text: str) -> int:
    return sum(2 if ord(ch) > 127 else 1 for ch in text)


def _compact_btn_label(label: str, max_units: int = 12) -> str:
    """디스코드 버튼 가로 폭에서 글자가 잘리지 않도록 자연스러운 단축 라벨을 반환합니다."""
    raw = (label or "").strip()
    if not raw:
        return "실행"
    mapped = _COMPACT_BTN_LABEL_OVERRIDES.get(raw)
    if mapped and _display_units(mapped) <= max_units:
        return mapped
    cand = mapped or raw
    if _display_units(cand) <= max_units:
        return cand
    # 1) 선두 [태그] 및 후미 괄호 부가설명 제거
    cand = _BRACKET_PREFIX_RE.sub("", cand).strip()
    if _display_units(cand) <= max_units:
        return cand
    cand = _PAREN_TAIL_RE.sub("", cand).strip()
    if _display_units(cand) <= max_units:
        return cand
    # 2) 구분자(·, &, /, -) 기준으로 앞부분 핵심어 우선 유지
    for sep in (" · ", " & ", " / ", " - ", "·", "&"):
        if sep in cand:
            parts = [p.strip() for p in cand.split(sep) if p.strip()]
            built = parts[0]
            for nxt in parts[1:]:
                trial = f"{built}·{nxt}"
                if _display_units(trial) <= max_units:
                    built = trial
                else:
                    break
            if _display_units(built) <= max_units:
                return built
            cand = built
    # 3) 공백 단어 경계 축약
    words = cand.split()
    if len(words) > 1:
        built = words[0]
        for w in words[1:]:
            trial = f"{built} {w}"
            if _display_units(trial) <= max_units:
                built = trial
            else:
                break
        if _display_units(built) <= max_units:
            return built
    # 4) 최후 안전 절단 (글자 수 기준)
    out_chars: List[str] = []
    acc = 0
    for ch in cand:
        w = 2 if ord(ch) > 127 else 1
        if acc + w > max_units:
            break
        out_chars.append(ch)
        acc += w
    return "".join(out_chars).rstrip("·&/- ") or raw[:8]


class DashboardFeatureSearchModal(core.SafeModal, title="🔍 /설정 통합 기능 검색"):
    _modal_intro = "원하는 기능 이름이나 키워드를 입력하면 바로 실행할 수 있는 설정 메뉴를 찾아드립니다."
    _modal_field_descriptions = {
        "keyword_input": "예: 자동역할, 랭크, 출석, 티켓, 낚시, 디데이 등",
    }
    keyword_input = discord.ui.TextInput(
        label="찾을 기능 키워드",
        placeholder="예: 낚시, 라디오, 티켓, 환전, 날씨, 업적, 후원...",
        required=True,
        min_length=1,
        max_length=40,
    )

    def __init__(self, parent_view: "MasterDashboardView"):
        super().__init__()
        self.parent_view = parent_view

    async def on_submit(self, interaction: discord.Interaction):
        kw = (self.keyword_input.value or "").strip()
        if not kw:
            await core.safe_send_response(interaction, "❌ 검색할 키워드를 입력해 주세요.", ephemeral=True)
            return
        matches = search_dashboard_features(self.parent_view, kw)
        view = DashboardSearchResultView(self.parent_view, kw, matches, owner_id=interaction.user.id)
        await core.safe_send_response(interaction, embed=view.build_embed(), view=view, ephemeral=True)


_SEARCH_SYNONYM_MAP: Dict[str, tuple[str, ...]] = {
    "타인의인생": ("타인의 삶", "인생", "엔딩"),
    "인생": ("타인의 삶", "엔딩"),
    "삶": ("타인의 삶", "엔딩"),
    "프세카": ("프로세카", "세카이", "가챠"),
    "세카이": ("프로세카", "프세카", "라이브"),
    "proseka": ("프로세카", "세카이"),
    "pjsk": ("프로세카", "세카이"),
    "원신": ("기원", "페이몬", "성유물"),
    "genshin": ("원신", "기원"),
    "스타레일": ("워프", "광추", "유물", "헤르타"),
    "붕스": ("스타레일", "워프"),
    "hsr": ("스타레일", "워프"),
    "가챠": ("뽑기", "기원", "워프", "프로세카", "원신", "스타레일"),
    "뽑기": ("가챠", "기원", "워프", "10회"),
    "gacha": ("뽑기", "기원", "워프"),
    "출첵": ("출석", "출석체크", "달력"),
    "출석": ("출석체크", "달력", "루틴"),
    "노래": ("음악", "플리", "라디오"),
    "브금": ("음악", "라디오", "플리"),
    "bgm": ("음악", "라디오", "플리"),
    "music": ("음악", "플리", "라디오"),
    "어항": ("수족관", "낚시"),
    "물고기": ("낚시", "가방", "수족관"),
    "fish": ("낚시", "수족관"),
    "청소": ("메시지청소", "삭제"),
    "문의": ("티켓", "건의"),
    "ticket": ("티켓",),
    "버그": ("건의", "피드백"),
    "제보": ("건의", "피드백"),
    "최애": ("오시", "프로필"),
    "공부": ("뽀모도로", "스터디", "목표"),
    "study": ("뽀모도로", "스터디"),
    "디데이": ("d-day", "전광판"),
    "dday": ("d-day", "전광판"),
    "순위": ("랭킹",),
    "rank": ("랭킹",),
    "지갑": ("송금", "환전", "프로필"),
    "골드": ("환전", "낚시"),
    "크리스탈": ("송금", "환전", "출석"),
    "보안": ("레이드", "감사로그", "방어"),
    "로그": ("감사로그", "터미널"),
    "환영": ("환영/작별", "배너"),
    "음성": ("임시음성방", "라디오", "배속"),
    "일정": ("예약 이벤트", "rsvp", "d-day", "미래시"),
    "이벤트": ("예약 이벤트", "rsvp", "미래시"),
    "todo": ("오늘목표", "잔디"),
    "할일": ("오늘목표", "루틴"),
    "밥": ("식사", "아침", "점심", "저녁", "추천"),
    "식사": ("아침", "점심", "저녁", "추천"),
    "점메추": ("식사", "점심", "추천"),
    "저메추": ("식사", "저녁", "추천"),
    "아침": ("식사", "추천"),
    "점심": ("식사", "추천"),
    "저녁": ("식사", "추천"),
    "메뉴": ("식사", "추천"),
    "제외": ("감사로그", "제외채널", "로그"),
    "제외채널": ("감사로그", "로그"),
    "음향": ("음악", "음향효과", "배속"),
    "eq": ("음향", "음악", "배속"),
    "배속": ("음악", "음향"),
}


_RE_DASH_LABEL_PREFIX = re.compile(r"^\[(?:봇주인|서버관리자)\]\s*")
_RE_DASH_DESC_PREFIX = re.compile(r"^\[[^\]]+\]\s*")


def _token_matches_haystack(tok: str, haystack: str, compact_haystack: str) -> bool:
    if tok in haystack or tok in compact_haystack:
        return True
    for syn in _SEARCH_SYNONYM_MAP.get(tok, ()):
        s_low = syn.lower()
        if s_low in haystack or s_low.replace(" ", "") in compact_haystack:
            return True
    return False


def _score_search_match(tokens: List[str], label: str, haystack: str) -> int:
    lbl_low = label.lower()
    lbl_compact = lbl_low.replace(" ", "")
    score = 0
    for tok in tokens:
        if tok == lbl_low or tok == lbl_compact:
            score += 100
        elif tok in lbl_low or tok in lbl_compact:
            score += 40
        elif any(
            s.lower() in lbl_low or s.lower().replace(" ", "") in lbl_compact
            for s in _SEARCH_SYNONYM_MAP.get(tok, ())
        ):
            score += 30
        elif tok in haystack:
            score += 20
        else:
            score += 8
    return score


def search_dashboard_features(dashboard_view: "MasterDashboardView", kw: str) -> List[Dict[str, Any]]:
    """/설정 전체 4대 카테고리 페이지 및 홈 단축바에서 키워드·동의어와 일치하는 실행 항목을 관련도 순으로 검색합니다."""
    tokens = [t.lower() for t in str(kw or "").split() if t.strip()]
    if not tokens:
        return []
    cat_labels = {
        "general": "🌐 일반",
        "advanced": "⚙️ 고급",
        "minigame": "🎮 미니게임",
        "personal": "👤 개인",
    }
    scored_matches: List[tuple[int, int, Dict[str, Any]]] = []
    seen_labels: set[str] = set()
    seq = 0
    for cat_key, pages in (dashboard_view._pages_cache or {}).items():
        for p_idx, page in enumerate(pages, start=1):
            for item in page.get("items", []):
                lbl = str(item.get("label") or "")
                desc = str(item.get("desc") or "")
                haystack = f"{lbl} {desc} {page.get('page_title', '')}".lower()
                compact = haystack.replace(" ", "")
                if all(_token_matches_haystack(tok, haystack, compact) for tok in tokens):
                    if lbl in seen_labels:
                        continue
                    seen_labels.add(lbl)
                    score = _score_search_match(tokens, lbl, haystack) + 15
                    scored_matches.append((
                        -score,
                        seq,
                        {
                            "cat_label": cat_labels.get(cat_key, cat_key),
                            "page_num": p_idx,
                            "item": item,
                        },
                    ))
                    seq += 1
    # 홈 단축키(업적/후원 등)도 함께 검색 보강
    for sc_item in HOME_SHORTCUT_CATALOG:
        if sc_item["key"] == "search":
            continue
        lbl = sc_item["label"]
        haystack = f"{lbl} {sc_item['desc']}".lower()
        compact = haystack.replace(" ", "")
        if all(_token_matches_haystack(tok, haystack, compact) for tok in tokens) and lbl not in seen_labels:
            cb = getattr(dashboard_view, sc_item["cb_name"], None)
            if callable(cb):
                seen_labels.add(lbl)
                score = _score_search_match(tokens, lbl, haystack) + 10
                scored_matches.append((
                    -score,
                    seq,
                    {
                        "cat_label": "🏠 홈 바로가기",
                        "page_num": 1,
                        "item": {
                            "label": lbl,
                            "emoji": sc_item["emoji"],
                            "style": sc_item["style"],
                            "perm": PERM_USER,
                            "desc": sc_item["desc"],
                            "cb": cb,
                        },
                    },
                ))
                seq += 1
    # 3단계 세부 제어판(sub_mode 24종, 약 150개 하위 버튼)까지 검색 범위 확장
    for sub_key, (p_cat, p_page) in SUB_MODE_PARENT_MAP.items():
        sub_def = dashboard_view._get_sub_mode_definition(sub_key)
        if not sub_def:
            continue
        sub_title = str(sub_def.get("title") or "")
        sub_desc = str(sub_def.get("desc") or "")
        sub_perm = sub_def.get("perm", PERM_USER)
        for b_lbl, b_em, b_style, b_cb in sub_def.get("buttons", []):
            lbl_s = str(b_lbl or "")
            if not lbl_s or lbl_s in seen_labels:
                continue
            haystack = f"{lbl_s} {sub_title} {sub_desc}".lower()
            compact = haystack.replace(" ", "")
            if all(_token_matches_haystack(tok, haystack, compact) for tok in tokens):
                seen_labels.add(lbl_s)
                score = _score_search_match(tokens, lbl_s, haystack)
                scored_matches.append((
                    -score,
                    seq,
                    {
                        "cat_label": f"{cat_labels.get(p_cat, p_cat)} ▸ 세부패널",
                        "page_num": int(p_page) + 1,
                        "item": {
                            "label": lbl_s,
                            "emoji": b_em,
                            "style": b_style,
                            "perm": sub_perm,
                            "desc": sub_title[:90],
                            "cb": b_cb,
                        },
                    },
                ))
                seq += 1
    scored_matches.sort(key=lambda t: (t[0], t[1]))
    return [m for _, _, m in scored_matches]


class DashboardSearchResultView(core.SafeView):
    _v2_collapsible_mode = "accordion"
    """통합 기능 검색 결과 즉시 실행 뷰 (최대 10개 원클릭 버튼 + 다시 검색 + 설정 홈)"""
    _v2_hero_cta = ("norosi:DashboardSearchResultView:again",)

    def __init__(
        self,
        parent_view: Optional["MasterDashboardView"] = None,
        keyword: str = "",
        matches: Optional[List[Dict[str, Any]]] = None,
        owner_id: int = 0,
    ):
        super().__init__(timeout=600)
        self.parent_view = parent_view
        self.keyword = keyword
        self.matches = (matches or [])[:10]
        self.owner_id = owner_id

        self._rebuild_items()

    def _rebuild_items(self):
        self.clear_items()
        gid = (self.parent_view.guild.id if (self.parent_view and self.parent_view.guild) else 0)
        d = (self.parent_view.data if (self.parent_view and isinstance(self.parent_view.data, dict)) else core.get_cached_data_ro())
        for idx, m in enumerate(self.matches):
            item = m["item"]
            row = idx // 3
            cb = item.get("cb")
            cb_name = getattr(cb, "_feat_cb_name", None) or getattr(cb, "__name__", "")
            is_on = core.is_guild_feature_enabled(gid, cb_name, d) if cb_name else True
            raw_lbl = str(item.get("label") or "실행")
            short_lbl = _compact_btn_label(raw_lbl, max_units=12)
            eff_emoji = (item.get("emoji") or "▶️") if is_on else "🚫"
            eff_style = (item.get("style") or discord.ButtonStyle.secondary) if is_on else discord.ButtonStyle.secondary
            btn = discord.ui.Button(
                label=short_lbl[:40],
                emoji=eff_emoji,
                style=eff_style,
                row=row,
                custom_id=f"norosi:DashboardSearchResultView:res_{idx}",
            )

            async def _on_click(inter: discord.Interaction, _cb=cb, _lbl=raw_lbl):
                if callable(_cb):
                    pv = await self._ensure_parent_view(inter)
                    guarded = pv._wrap_feature_guard(_cb, _lbl)
                    await guarded(inter)
                else:
                    await core.safe_send_response(inter, "❌ 실행할 수 없는 항목입니다.", ephemeral=True)

            btn.callback = _on_click
            self.add_item(btn)

        if not self.matches:
            quick_keywords = (
                ("출석체크", "출석", "📅"),
                ("낚시터", "낚시", "🎣"),
                ("프로세카", "프로세카", "🎰"),
                ("1:1 티켓", "티켓", "🎫"),
                ("날씨예보", "날씨", "🌤️"),
            )
            for q_idx, (kw_lbl, kw_val, kw_em) in enumerate(quick_keywords):
                q_btn = discord.ui.Button(
                    label=f"{kw_em} {kw_lbl}",
                    style=discord.ButtonStyle.secondary,
                    row=0 if q_idx < 3 else 1,
                    custom_id=f"norosi:DashboardSearchResultView:kw_{kw_val}",
                )

                async def _on_quick_kw(inter: discord.Interaction, _kw=kw_val):
                    pv = await self._ensure_parent_view(inter)
                    new_matches = search_dashboard_features(pv, _kw)
                    self.keyword = _kw
                    self.matches = new_matches[:10]
                    self._rebuild_items()
                    await core.safe_edit_response(inter, embed=self.build_embed(), view=self)

                q_btn.callback = _on_quick_kw
                self.add_item(q_btn)

        nav_row = min(4, ((len(self.matches) - 1) // 3 + 1) if self.matches else 2)
        again_btn = discord.ui.Button(
            label="🔍 다시 검색",
            style=discord.ButtonStyle.primary,
            row=nav_row,
            custom_id="norosi:DashboardSearchResultView:again",
        )
        again_btn.callback = self._on_search_again
        self.add_item(again_btn)

        home_btn = discord.ui.Button(
            label="🏠 설정 홈",
            style=discord.ButtonStyle.secondary,
            row=nav_row,
            custom_id="norosi:DashboardSearchResultView:home",
        )
        home_btn.callback = self._on_open_dashboard_home
        self.add_item(home_btn)

    def _restore_from_message(self, interaction: discord.Interaction):
        if self.matches:
            return
        if self.parent_view is None:
            self.parent_view = MasterDashboardView(
                bot=interaction.client,
                user=interaction.user,
                guild=interaction.guild,
                data=core.get_cached_data(),
            )
        msg = getattr(interaction, "message", None)
        if msg and msg.embeds:
            title = getattr(msg.embeds[0], "title", "") or ""
            m_kw = re.search(r"기능 검색 결과:\s*(.+?)(?:\s*\(\d+건\))?$", title)
            if m_kw:
                self.keyword = m_kw.group(1).strip()
                self.matches = search_dashboard_features(self.parent_view, self.keyword)[:10]
                if self.matches:
                    self._rebuild_items()

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if not await super().interaction_check(interaction):
            return False
        if self.owner_id and interaction.user.id != self.owner_id:
            await core.safe_send_response(
                interaction,
                "❌ 본인이 검색한 결과 창에서만 버튼을 조작할 수 있습니다.",
                ephemeral=True,
            )
            return False
        return True

    async def _ensure_parent_view(self, interaction: discord.Interaction) -> "MasterDashboardView":
        if self.parent_view is None:
            data = await asyncio.to_thread(core.load_data)
            self.parent_view = MasterDashboardView(
                bot=interaction.client,
                user=interaction.user,
                guild=interaction.guild,
                data=data,
            )
        return self.parent_view

    async def _on_search_again(self, interaction: discord.Interaction):
        pv = await self._ensure_parent_view(interaction)
        await core.safe_send_modal(interaction, DashboardFeatureSearchModal(pv))

    async def _on_open_dashboard_home(self, interaction: discord.Interaction):
        await core.safe_defer(interaction, ephemeral=True)
        data = await asyncio.to_thread(core.load_data)
        view = MasterDashboardView(
            bot=interaction.client,
            user=interaction.user,
            guild=interaction.guild,
            data=data,
            initial_tab="home",
        )
        msg = await core.send_v2(interaction.followup, embed=view.build_current_embed(), view=view, ephemeral=True, wait=True)
        view.message = msg

    def build_embed(self) -> discord.Embed:
        if not self.matches:
            return discord.Embed(
                title=f"🔍 기능 검색 결과: {self.keyword}",
                description=(
                    "일치하는 기능을 찾지 못했습니다.\n"
                    "• 더 짧은 키워드로 다시 검색해 보세요! *(예: `디데이`, `낚시`, `라디오`, `티켓`, `환전`, `업적`, `후원`)*"
                ),
                color=discord.Color.orange(),
                timestamp=datetime.datetime.now(core.KST),
            )
        num_icons = ["1️⃣", "2️⃣", "3️⃣", "4️⃣", "5️⃣", "6️⃣", "7️⃣", "8️⃣", "9️⃣", "🔟"]
        lines = []
        gid = (self.parent_view.guild.id if (self.parent_view and self.parent_view.guild) else 0)
        d = (self.parent_view.data if (self.parent_view and isinstance(self.parent_view.data, dict)) else core.get_cached_data_ro())
        for idx, m in enumerate(self.matches, start=1):
            it = m["item"]
            nb = num_icons[idx - 1] if idx <= 10 else f"`{idx:02d}.`"
            perm_tag = " `👑봇주`" if it.get("perm") == PERM_OWNER else (" `🛡️관리자`" if it.get("perm") == PERM_ADMIN else "")
            cb = it.get("cb")
            cb_name = getattr(cb, "_feat_cb_name", None) or getattr(cb, "__name__", "")
            is_on = core.is_guild_feature_enabled(gid, cb_name, d) if cb_name else True
            off_tag = "" if is_on else " `🔴OFF`"
            lbl_clean = _RE_DASH_LABEL_PREFIX.sub("", str(it.get("label") or "-")).strip()
            desc_clean = _RE_DASH_DESC_PREFIX.sub("", str(it.get("desc") or "")).strip()
            if len(desc_clean) > 65:
                desc_clean = desc_clean[:64].rstrip() + "…"
            lines.append(
                f"{nb} {it.get('emoji', '•')} **{lbl_clean}**{perm_tag}{off_tag}  ·  `{m['cat_label']} {m['page_num']}p`\n"
                f"　└ {desc_clean}"
            )
        embed = discord.Embed(
            title=f"🔍 기능 검색 결과: {self.keyword} ({len(self.matches)}건)",
            description="\n".join(lines)[:4096],
            color=discord.Color.from_rgb(0, 204, 221),
            timestamp=datetime.datetime.now(core.KST),
        )
        return embed


class HomeShortcutEditView(core.SafeView):
    """유저별 `/설정` 홈 2번째 줄(Row 1) 즐겨찾기 단축바(최대 5개) 커스터마이징 뷰"""
    _v2_hero_cta = ('save',)
    _v2_overflow_menus = (
        {
            'row': 0,
            'groups': (
                ('⚙️ 바로가기 관리', ('reset', 'clear', 'home')),
            ),
        },
    )
    _v2_overflow_descriptions = {
        'reset': '즐겨찾기 단축바를 기본 구성으로 복원합니다.',
        'clear': '즐겨찾기 단축바를 숨김 처리합니다.',
        'home': '/설정 홈 화면으로 돌아갑니다.',
    }

    def __init__(
        self,
        bot: Optional[commands.Bot] = None,
        user: Optional[discord.abc.User] = None,
        guild: Optional[discord.Guild] = None,
        data: Optional[dict] = None,
        parent_view: Optional["MasterDashboardView"] = None,
    ):
        super().__init__(timeout=300)
        self.bot = bot
        self.user = user
        self.guild = guild
        self.data = data if isinstance(data, dict) else core.get_cached_data()
        self.parent_view = parent_view
        uid = self.user.id if self.user else 0
        self.selected_keys: List[str] = core.get_user_home_shortcuts(
            self.data, uid, valid_keys=HOME_SHORTCUT_KEYS
        )
        self._rebuild_items()

    def _restore_from_message(self, interaction: discord.Interaction):
        msg = getattr(interaction, "message", None)
        if not msg:
            return
        restored: List[str] = []
        found_options = False
        for row in getattr(msg, "components", []) or []:
            for comp in getattr(row, "children", []) or []:
                opts = getattr(comp, "options", None)
                if opts:
                    found_options = True
                    for opt in opts:
                        if getattr(opt, "default", False):
                            val = str(getattr(opt, "value", "") or "")
                            if val in HOME_SHORTCUT_KEYS and val not in restored:
                                restored.append(val)
        if found_options:
            self.selected_keys = restored[:5]
            self._rebuild_items()

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if not await super().interaction_check(interaction):
            return False
        if self.user and interaction.user.id != self.user.id:
            await core.safe_send_response(
                interaction,
                "❌ 본인이 연 즐겨찾기 편집창만 조작할 수 있습니다. `/설정`에서 직접 열어주세요.",
                ephemeral=True,
            )
            return False
        return True

    def _rebuild_items(self):
        self.clear_items()
        split_idx = 15
        group_a = HOME_SHORTCUT_CATALOG[:split_idx]
        group_b = HOME_SHORTCUT_CATALOG[split_idx:split_idx + 25]
        group_a_keys = {item["key"] for item in group_a}
        group_b_keys = {item["key"] for item in group_b}

        opts_a = [
            discord.SelectOption(
                label=f"{item['label']}",
                value=item["key"],
                description=item["desc"][:100],
                emoji=item["emoji"],
                default=(item["key"] in self.selected_keys),
            )
            for item in group_a
        ]
        sel_a = discord.ui.Select(
            placeholder="⭐ 핵심 · 게임 · 생활 단축키 선택 (최대 5개 합산)...",
            min_values=0,
            max_values=min(5, len(opts_a)),
            options=opts_a,
            row=0,
            custom_id="norosi:HomeShortcutEditView:select_a",
        )
        sel_a.callback = lambda inter: self._on_group_select_changed(inter, group_a_keys)
        self.add_item(sel_a)

        if group_b:
            opts_b = [
                discord.SelectOption(
                    label=f"{item['label']}",
                    value=item["key"],
                    description=item["desc"][:100],
                    emoji=item["emoji"],
                    default=(item["key"] in self.selected_keys),
                )
                for item in group_b
            ]
            sel_b = discord.ui.Select(
                placeholder="⭐ 편의 · 검색 · 업적 · 안내 단축키 선택 (최대 5개 합산)...",
                min_values=0,
                max_values=min(5, len(opts_b)),
                options=opts_b,
                row=1,
                custom_id="norosi:HomeShortcutEditView:select_b",
            )
            sel_b.callback = lambda inter: self._on_group_select_changed(inter, group_b_keys)
            self.add_item(sel_b)

        btn_row = 2 if group_b else 1
        btn_save = discord.ui.Button(
            label="💾 저장",
            style=discord.ButtonStyle.success,
            row=btn_row,
            custom_id="norosi:HomeShortcutEditView:save",
        )
        btn_save.callback = self._on_save_clicked
        self.add_item(btn_save)

        btn_reset = discord.ui.Button(
            label="🔄 기본값",
            style=discord.ButtonStyle.secondary,
            row=btn_row,
            custom_id="norosi:HomeShortcutEditView:reset",
        )
        btn_reset.callback = self._on_reset_clicked
        self.add_item(btn_reset)

        btn_clear = discord.ui.Button(
            label="🗑️ 숨기기",
            style=discord.ButtonStyle.danger,
            row=btn_row,
            custom_id="norosi:HomeShortcutEditView:clear",
        )
        btn_clear.callback = self._on_clear_clicked
        self.add_item(btn_clear)

        btn_home = discord.ui.Button(
            label="🏠 홈",
            style=discord.ButtonStyle.primary,
            row=btn_row,
            custom_id="norosi:HomeShortcutEditView:home",
        )
        btn_home.callback = self._on_go_home_clicked
        self.add_item(btn_home)

    def build_embed(self) -> discord.Embed:
        preview_chips = "  ".join(
            f"`[{HOME_SHORTCUT_MAP[k]['emoji']} {HOME_SHORTCUT_MAP[k]['label']}]`"
            for k in self.selected_keys
            if k in HOME_SHORTCUT_MAP
        )
        is_default = (self.selected_keys == core.DEFAULT_HOME_SHORTCUTS)
        badge = "기본 프리셋" if is_default else f"커스텀 ({len(self.selected_keys)}개)"
        embed = discord.Embed(
            title="⭐ 나만의 /설정 홈 즐겨찾기 단축바 편집",
            description=(
                "자주 쓰는 기능 **1~5개**를 `/설정` 홈 2번째 줄 단축 버튼으로 고정합니다.\n"
                "*(두 드롭다운 합산 최대 5개까지 선택 가능)*\n\n"
                f"📌 **현재 선택 ({badge})**\n"
                f"{preview_chips or '*(선택 없음)*'}"
            ),
            color=0xF1C40F,
            timestamp=datetime.datetime.now(core.KST),
        )
        return embed

    async def _on_group_select_changed(self, interaction: discord.Interaction, group_keys: set[str]):
        vals = (interaction.data or {}).get("values") or []
        picked = [v for v in vals if v in group_keys]
        other_kept = [k for k in self.selected_keys if k not in group_keys]
        merged = (other_kept + picked)[-5:]
        self.selected_keys = merged
        self._rebuild_items()
        await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)

    async def _on_save_clicked(self, interaction: discord.Interaction):
        uid = interaction.user.id
        uname = interaction.user.display_name
        keys_to_save = list(self.selected_keys)

        def _commit():
            with core._DATA_LOCK:
                d = core.load_data()
                saved = core.set_user_home_shortcuts(
                    d, uid, keys_to_save, user_name=uname, valid_keys=HOME_SHORTCUT_KEYS
                )
                core.save_data(d)
                return d, saved

        new_data, saved_keys = await asyncio.to_thread(_commit)
        self.data = new_data
        self.selected_keys = saved_keys
        self._rebuild_items()

        if self.parent_view is not None:
            self.parent_view.data = new_data
            self.parent_view.current_category = "home"
            self.parent_view.sub_mode = None
            self.parent_view.refresh_components()
            if self.parent_view.message:
                try:
                    await core.edit_v2(self.parent_view.message, embed=self.parent_view.build_current_embed(),
                        view=self.parent_view,)
                except Exception:
                    pass

        await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)
        chips = " · ".join(f"{HOME_SHORTCUT_MAP[k]['emoji']}{HOME_SHORTCUT_MAP[k]['label']}" for k in saved_keys if k in HOME_SHORTCUT_MAP)
        await interaction.followup.send(f"✅ 나만의 홈 단축바가 저장·적용되었습니다!\n> {chips}", ephemeral=True)

    async def _on_reset_clicked(self, interaction: discord.Interaction):
        uid = interaction.user.id
        uname = interaction.user.display_name

        def _commit_reset():
            with core._DATA_LOCK:
                d = core.load_data()
                saved = core.set_user_home_shortcuts(
                    d, uid, [], user_name=uname, valid_keys=HOME_SHORTCUT_KEYS
                )
                core.save_data(d)
                return d, saved

        new_data, saved_keys = await asyncio.to_thread(_commit_reset)
        self.data = new_data
        self.selected_keys = saved_keys
        self._rebuild_items()

        if self.parent_view is not None:
            self.parent_view.data = new_data
            self.parent_view.current_category = "home"
            self.parent_view.sub_mode = None
            self.parent_view.refresh_components()
            if self.parent_view.message:
                try:
                    await core.edit_v2(self.parent_view.message, embed=self.parent_view.build_current_embed(),
                        view=self.parent_view,)
                except Exception:
                    pass

        await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)
        await interaction.followup.send("🔄 홈 단축바를 기본 프리셋 5종으로 복원했습니다.", ephemeral=True)

    async def _on_clear_clicked(self, interaction: discord.Interaction):
        uid = interaction.user.id
        uname = interaction.user.display_name

        def _commit_clear():
            with core._DATA_LOCK:
                d = core.load_data()
                prof = core.ensure_user_profile(d, uid, uname)
                prof["home_shortcuts_disabled"] = True
                prof.pop("home_shortcuts", None)
                core.save_data(d)
                return d

        new_data = await asyncio.to_thread(_commit_clear)
        self.data = new_data
        self.selected_keys = []
        self._rebuild_items()

        if self.parent_view is not None:
            self.parent_view.data = new_data
            self.parent_view.current_category = "home"
            self.parent_view.sub_mode = None
            self.parent_view.refresh_components()
            if self.parent_view.message:
                try:
                    await core.edit_v2(self.parent_view.message, embed=self.parent_view.build_current_embed(),
                        view=self.parent_view,)
                except Exception:
                    pass

        await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)
        await interaction.followup.send("🗑️ 홈 즐겨찾기 단축바를 숨겼습니다. (`[🔄 기본값]`으로 언제든 다시 켤 수 있습니다)", ephemeral=True)

    async def _on_go_home_clicked(self, interaction: discord.Interaction):
        data = await asyncio.to_thread(core.load_data)
        view = MasterDashboardView(
            bot=self.bot or interaction.client,
            user=interaction.user,
            guild=interaction.guild,
            data=data,
            initial_tab="home",
        )
        await core.safe_edit_response(interaction, embed=view.build_current_embed(), view=view)


# ==========================================
# 🎛️ 서버 관리자 전용 봇 기능 ON/OFF 제어판 & 비활성 기능 안내 뷰
# ==========================================
CATEGORY_PAGE_TO_MODULE_MAP: Dict[Tuple[str, int], str] = {
    ("general", 0): "mod_general",
    ("general", 1): "mod_music",
    ("general", 2): "mod_community",
    ("advanced", 0): "mod_admin_tools",
    ("advanced", 1): "mod_admin_auto_off",
    ("advanced", 2): "mod_admin_tools",
    ("minigame", 0): "mod_sekai",
    ("minigame", 1): "mod_genshin",
    ("minigame", 2): "mod_fishing",
    ("minigame", 3): "mod_minigame_etc",
    ("personal", 0): "mod_personal_eco",
    ("personal", 1): "mod_sekai",
    ("personal", 2): "mod_routine_study",
    ("personal", 3): "mod_routine_study",
}


def build_feature_disabled_embed(
    guild: Optional[discord.Guild],
    feat_key: str,
    clicked_label: str,
    caller_tier: str,
) -> discord.Embed:
    """비활성화(OFF)된 기능 버튼을 클릭했을 때 표시되는 안내 임베드"""
    feat_meta = core.GUILD_FEATURE_MAP.get(feat_key, {})
    mod_key = feat_meta.get("module", "mod_general")
    mod_meta = core.GUILD_FEATURE_MODULE_MAP.get(mod_key, {})
    feat_label = feat_meta.get("label") or clicked_label or "해당 기능"
    feat_emoji = feat_meta.get("emoji") or "⛔"
    mod_label = mod_meta.get("label") or "모듈"
    mod_emoji = mod_meta.get("emoji") or "🗂️"
    g_name = getattr(guild, "name", "현재 서버") if guild else "현재 서버"
    is_default_off = (feat_key in core.DEFAULT_OFF_FEATURE_KEYS)
    reason_line = (
        "🔒 **사유:** 기본 OFF 서버 자동화 기능 (관리자 활성화 전까지 비활성)"
        if is_default_off
        else "🛡️ **사유:** 서버 관리자가 해당 기능(또는 상위 모듈)을 **OFF**로 설정함"
    )

    if caller_tier in (PERM_ADMIN, PERM_OWNER):
        guide_line = "💡 **권한:** 관리자 빠른 제어 가능 (즉시 켜기 / 제어판 열기)"
    else:
        guide_line = "💡 **활성화 경로:** 서버 관리자 `/설정` ➔ `⚙️ 고급` ➔ `🎛️ 서버 기능 ON/OFF`"

    embed = discord.Embed(
        title=f"⛔ [{g_name}] 비활성화(OFF)된 기능 안내",
        description=(
            f"{feat_emoji} **`{feat_label}`** — 현재 **`🔴 OFF (비활성)`**\n\n"
            f"• **소속 모듈:** {mod_emoji} `{mod_label}`\n"
            f"• {reason_line}\n"
            f"• {guide_line}"
        ),
        color=discord.Color.orange(),
        timestamp=datetime.datetime.now(core.KST),
    )
    return embed


class FeatureDisabledQuickAdminView(core.SafeView):
    """비활성화(OFF) 안내 메시지에서 서버 관리자가 원클릭으로 즉시 기능을 켜거나 ON/OFF 제어판을 열 수 있는 뷰"""
    _v2_hero_cta = ("기능 켜기", "켜고 실행")

    def __init__(
        self,
        feat_key: str = "feat_attendance",
        parent_view: Optional["MasterDashboardView"] = None,
        original_cb: Optional[Callable[[discord.Interaction], Awaitable[None]]] = None,
    ):
        super().__init__(timeout=300)
        self.feat_key = feat_key if feat_key in core.GUILD_FEATURE_MAP else "feat_attendance"
        self.parent_view = parent_view
        self.original_cb = original_cb
        self._rebuild_buttons()

    def _rebuild_buttons(self):
        self.clear_items()
        btn_on = discord.ui.Button(
            label="기능 켜기",
            emoji="🟢",
            style=discord.ButtonStyle.success,
            row=0,
            custom_id=f"norosi:FeatureDisabledQuickAdminView:on:{self.feat_key}",
        )
        btn_on.callback = self._on_enable_only
        self.add_item(btn_on)

        if callable(self.original_cb):
            btn_run = discord.ui.Button(
                label="켜고 실행",
                emoji="▶️",
                style=discord.ButtonStyle.primary,
                row=0,
                custom_id=f"norosi:FeatureDisabledQuickAdminView:run:{self.feat_key}",
            )
            btn_run.callback = self._on_enable_and_run
            self.add_item(btn_run)

            btn_cfg = discord.ui.Button(
                label="설정 열기",
                emoji="⚙️",
                style=discord.ButtonStyle.secondary,
                row=1,
                custom_id=f"norosi:FeatureDisabledQuickAdminView:cfg:{self.feat_key}",
            )
            btn_cfg.callback = self._on_open_studio_only
            self.add_item(btn_cfg)

        btn_hub = discord.ui.Button(
            label="기능 ON/OFF",
            emoji="🎛️",
            style=discord.ButtonStyle.secondary,
            row=1,
            custom_id=f"norosi:FeatureDisabledQuickAdminView:hub:{self.feat_key}",
        )
        btn_hub.callback = self._on_open_toggle_hub
        self.add_item(btn_hub)

    def _restore_from_message(self, interaction: discord.Interaction):
        if isinstance(getattr(interaction, "data", None), dict):
            cid = interaction.data.get("custom_id") or ""
            parts = cid.split(":")
            if len(parts) >= 4 and parts[-1] in core.GUILD_FEATURE_MAP:
                self.feat_key = parts[-1]
                self._rebuild_buttons()

    async def _check_admin(self, interaction: discord.Interaction) -> bool:
        tier = detect_user_perm_tier_sync(interaction.user, interaction.guild)
        if tier not in (PERM_ADMIN, PERM_OWNER):
            await core.safe_send_response(
                interaction,
                "❌ 서버 기능 ON/OFF 설정은 **서버 관리자**만 변경할 수 있습니다.",
                ephemeral=True,
            )
            return False
        if not interaction.guild:
            await core.safe_send_response(
                interaction,
                "❌ 서버 채널 내에서만 기능 ON/OFF를 변경할 수 있습니다.",
                ephemeral=True,
            )
            return False
        return True

    async def _refresh_parent_dashboard(self, new_data: dict):
        if self.parent_view is not None:
            self.parent_view.data = new_data
            self.parent_view.refresh_components()
            if self.parent_view.message:
                try:
                    await core.edit_v2(self.parent_view.message, embed=self.parent_view.build_current_embed(),
                        view=self.parent_view,)
                except Exception:
                    pass

    async def _on_enable_only(self, interaction: discord.Interaction):
        if not await self._check_admin(interaction):
            return
        await core.safe_defer(interaction, ephemeral=True)
        new_data = await asyncio.to_thread(
            core.set_guild_feature_enabled, interaction.guild.id, self.feat_key, True
        )
        await self._refresh_parent_dashboard(new_data)
        feat_meta = core.GUILD_FEATURE_MAP.get(self.feat_key, {})
        embed = discord.Embed(
            title="🟢 기능 즉시 활성화(ON) 완료",
            description=(
                f"{feat_meta.get('emoji', '✅')} **`{feat_meta.get('label', self.feat_key)}`** 기능이 **`🟢 ON (활성)`** 상태로 전환되었습니다!\n"
                "이제 모든 멤버가 `/설정` 대시보드에서 이 기능을 정상적으로 이용할 수 있습니다."
            ),
            color=discord.Color.green(),
            timestamp=datetime.datetime.now(core.KST),
        )
        await core.safe_edit_response(interaction, embed=embed, view=None)

    async def _on_enable_and_run(self, interaction: discord.Interaction):
        if not await self._check_admin(interaction):
            return
        new_data = await asyncio.to_thread(
            core.set_guild_feature_enabled, interaction.guild.id, self.feat_key, True
        )
        await self._refresh_parent_dashboard(new_data)
        if callable(self.original_cb):
            await self.original_cb(interaction)
        else:
            await self._on_enable_only(interaction)

    async def _on_open_studio_only(self, interaction: discord.Interaction):
        if not await self._check_admin(interaction):
            return
        if callable(self.original_cb):
            await self.original_cb(interaction)
        else:
            await self._on_open_toggle_hub(interaction)

    async def _on_open_toggle_hub(self, interaction: discord.Interaction):
        if not await self._check_admin(interaction):
            return
        feat_meta = core.GUILD_FEATURE_MAP.get(self.feat_key, {})
        mod_key = feat_meta.get("module", "mod_general")
        data = await asyncio.to_thread(core.load_data)
        t_view = GuildFeatureToggleView(
            bot=interaction.client,
            user=interaction.user,
            guild=interaction.guild,
            data=data,
            parent_view=self.parent_view,
            initial_module_key=mod_key,
        )
        await core.safe_edit_response(interaction, embed=t_view.build_embed(), view=t_view)


class GuildFeatureToggleView(core.SafeView):
    """
    서버 관리자 전용 봇 기능 ON/OFF 통합 제어판 (대시보드 인플레이스 토글):
    - 모듈 단위(13개 모듈) 일괄 ON/OFF 및 개별 세부 기능(77종) 원클릭 ON/OFF 모두 지원
    - 기본 OFF인 서버 자동화 6종을 제외한 모든 기능은 기본 ON으로 동작하며, [🔄 기본값 복원] 원클릭 지원
    - 봇 주인 전용(PERM_OWNER) 기능은 목록에서 완전히 제외되어 절대 비활성화되지 않음
    """
    _v2_hero_cta = ('toggle_overview',)
    _v2_overflow_menus = (
        {
            'row': 3,
            'groups': (
                ('⚙️ 모듈 관리', ('reset_default', 'back_dash')),
            ),
        },
    )
    _v2_overflow_descriptions = {
        'reset_default': '기능 ON/OFF 설정을 기본값으로 복원합니다.',
        'back_dash': '/설정 홈 대시보드로 돌아갑니다.',
    }

    def __init__(
        self,
        bot: Optional[commands.Bot] = None,
        user: Optional[discord.abc.User] = None,
        guild: Optional[discord.Guild] = None,
        data: Optional[dict] = None,
        parent_view: Optional["MasterDashboardView"] = None,
        initial_module_key: Optional[str] = None,
    ):
        super().__init__(timeout=900)
        self.bot = bot
        self.user = user
        self.guild = guild
        self.data = data if isinstance(data, dict) else core.get_cached_data()
        self.parent_view = parent_view
        self.overview_mode: bool = False
        self.current_module_idx: int = 0
        if initial_module_key:
            for idx, m in enumerate(core.GUILD_FEATURE_MODULES):
                if m["key"] == initial_module_key:
                    self.current_module_idx = idx
                    break
        self._rebuild_items()

    def _hydrate_context(self, interaction: discord.Interaction):
        if self.bot is None:
            self.bot = interaction.client
        if self.user is None:
            self.user = interaction.user
        if self.guild is None and interaction.guild is not None:
            self.guild = interaction.guild
        if not isinstance(self.data, dict) or not self.data:
            self.data = core.get_cached_data()

    def _restore_from_message(self, interaction: discord.Interaction):
        self._hydrate_context(interaction)
        msg = getattr(interaction, "message", None)
        if msg:
            for row in getattr(msg, "components", []) or []:
                for comp in getattr(row, "children", []):
                    cid = getattr(comp, "custom_id", "") or ""
                    if cid.startswith("norosi:GuildFeatureToggleView:mod_on:"):
                        mod_k = cid.split(":")[-1]
                        for idx, m in enumerate(core.GUILD_FEATURE_MODULES):
                            if m["key"] == mod_k:
                                self.current_module_idx = idx
                                break
        if isinstance(getattr(interaction, "data", None), dict):
            clicked_cid = interaction.data.get("custom_id") or ""
            if clicked_cid.startswith("norosi:GuildFeatureToggleView:feat:"):
                fk = clicked_cid.split(":")[-1]
                f_meta = core.GUILD_FEATURE_MAP.get(fk)
                if f_meta:
                    for idx, m in enumerate(core.GUILD_FEATURE_MODULES):
                        if m["key"] == f_meta["module"]:
                            self.current_module_idx = idx
                            break
        self._rebuild_items()

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if not await super().interaction_check(interaction):
            return False
        self._hydrate_context(interaction)
        if not interaction.guild:
            await core.safe_send_response(
                interaction,
                "❌ 서버 기능 ON/OFF 제어판은 디스코드 서버 채널 내에서만 사용할 수 있습니다.",
                ephemeral=True,
            )
            return False
        tier = detect_user_perm_tier_sync(interaction.user, interaction.guild)
        if tier not in (PERM_ADMIN, PERM_OWNER):
            await core.safe_send_response(
                interaction,
                "🛡️ **`서버 기능 ON/OFF 제어판`** 은 **서버 관리자(Administrator / 서버 관리)** 권한을 보유한 관리자만 조작할 수 있습니다.",
                ephemeral=True,
            )
            return False
        return True

    def _current_module(self) -> dict:
        mods = core.GUILD_FEATURE_MODULES
        self.current_module_idx = max(0, min(self.current_module_idx, len(mods) - 1))
        return mods[self.current_module_idx]

    def _rebuild_items(self):
        self.clear_items()
        gid = self.guild.id if self.guild else 0
        summary = core.get_guild_feature_status_summary(gid, self.data)
        mod_summaries = summary["modules"]
        cur_mod = self._current_module()
        cur_mod_key = cur_mod["key"]
        cur_mod_sum = next((m for m in mod_summaries if m["key"] == cur_mod_key), mod_summaries[0])

        # Row 0: 13개 모듈 선택 드롭다운
        opts: List[discord.SelectOption] = []
        for idx, m_sum in enumerate(mod_summaries[:25]):
            on_c = m_sum["enabled_count"]
            tot_c = m_sum["total_count"]
            if on_c == tot_c:
                st_badge = "🟢전체ON"
            elif on_c == 0:
                st_badge = "🔴전체OFF"
            else:
                st_badge = f"🟡일부ON({on_c}/{tot_c})"
            def_tag = "기본OFF" if not m_sum["default_on"] else "기본ON"
            opts.append(
                discord.SelectOption(
                    label=f"{idx + 1}. {m_sum['label']} [{on_c}/{tot_c}]"[:100],
                    value=m_sum["key"],
                    description=f"{st_badge} · {def_tag} | {core.GUILD_FEATURE_MODULE_MAP[m_sum['key']]['desc']}"[:100],
                    emoji=m_sum["emoji"],
                    default=(not self.overview_mode and idx == self.current_module_idx),
                )
            )
        sel = discord.ui.Select(
            placeholder=f"🎛️ ON/OFF를 제어할 기능 모듈을 선택하세요 ({len(core.GUILD_FEATURE_MODULES)}개 모듈)...",
            min_values=1,
            max_values=1,
            options=opts,
            row=0,
            custom_id="norosi:GuildFeatureToggleView:mod_select",
        )
        sel.callback = self._on_module_selected
        self.add_item(sel)

        # Row 1 & Row 2: 현재 선택된 모듈의 개별 세부 기능 토글 버튼들 (초록=ON · 회색=OFF, 6개 이하는 3개씩, 7~8개는 4개씩)
        feats = cur_mod_sum["features"][:8]
        feat_per_row = 3 if len(feats) <= 6 else 4
        feat_max_units = 14 if feat_per_row == 3 else 8
        for f_idx, f_info in enumerate(feats):
            row_num = 1 if f_idx < feat_per_row else 2
            is_on = bool(f_info["enabled"])
            f_key = f_info["key"]
            short_f = _compact_btn_label(f_info["label"], max_units=feat_max_units)
            btn = discord.ui.Button(
                label=short_f[:80],
                style=discord.ButtonStyle.success if is_on else discord.ButtonStyle.secondary,
                row=row_num,
                custom_id=f"norosi:GuildFeatureToggleView:feat:{f_key}",
            )
            btn.callback = self._make_feature_toggle_cb(f_key)
            self.add_item(btn)

        # Row 3: 모듈 일괄 켜기 / 일괄 끄기 / 기본복원 / 전체현황
        btn_mod_on = discord.ui.Button(
            label="전체켜기",
            style=discord.ButtonStyle.success,
            disabled=(cur_mod_sum["enabled_count"] == cur_mod_sum["total_count"]),
            row=3,
            custom_id=f"norosi:GuildFeatureToggleView:mod_on:{cur_mod_key}",
        )
        btn_mod_on.callback = self._on_module_all_on
        self.add_item(btn_mod_on)

        btn_mod_off = discord.ui.Button(
            label="전체끄기",
            style=discord.ButtonStyle.danger,
            disabled=(cur_mod_sum["enabled_count"] == 0),
            row=3,
            custom_id=f"norosi:GuildFeatureToggleView:mod_off:{cur_mod_key}",
        )
        btn_mod_off.callback = self._on_module_all_off
        self.add_item(btn_mod_off)

        btn_reset = discord.ui.Button(
            label="기본복원",
            style=discord.ButtonStyle.primary,
            row=3,
            custom_id="norosi:GuildFeatureToggleView:reset_default",
        )
        btn_reset.callback = self._on_reset_defaults
        self.add_item(btn_reset)

        btn_ov = discord.ui.Button(
            label="상세보기" if self.overview_mode else "전체현황",
            style=discord.ButtonStyle.secondary,
            row=3,
            custom_id="norosi:GuildFeatureToggleView:toggle_overview",
        )
        btn_ov.callback = self._on_toggle_overview
        self.add_item(btn_ov)

        # Row 4: 이전 모듈 / 현재 모듈 위치 / 다음 모듈 / 설정홈 / 상태진단
        btn_prev = discord.ui.Button(
            label="◀",
            style=discord.ButtonStyle.secondary,
            row=4,
            custom_id="norosi:GuildFeatureToggleView:prev_mod",
        )
        btn_prev.callback = self._on_prev_module
        self.add_item(btn_prev)

        btn_ind = discord.ui.Button(
            label=f"{self.current_module_idx + 1}/{len(core.GUILD_FEATURE_MODULES)}",
            style=discord.ButtonStyle.secondary,
            disabled=True,
            row=4,
            custom_id="norosi:GuildFeatureToggleView:ind_mod",
        )
        self.add_item(btn_ind)

        btn_next = discord.ui.Button(
            label="▶",
            style=discord.ButtonStyle.secondary,
            row=4,
            custom_id="norosi:GuildFeatureToggleView:next_mod",
        )
        btn_next.callback = self._on_next_module
        self.add_item(btn_next)

        btn_back = discord.ui.Button(
            label="설정홈",
            style=discord.ButtonStyle.primary,
            row=4,
            custom_id="norosi:GuildFeatureToggleView:back_dash",
        )
        btn_back.callback = self._on_back_to_dashboard
        self.add_item(btn_back)

        btn_diag = discord.ui.Button(
            label="상태진단",
            style=discord.ButtonStyle.success,
            row=4,
            custom_id="norosi:GuildFeatureToggleView:health_check",
        )
        btn_diag.callback = self._on_open_health_check
        self.add_item(btn_diag)

    def build_embed(self) -> discord.Embed:
        gid = self.guild.id if self.guild else 0
        g_name = getattr(self.guild, "name", "서버") if self.guild else "서버"
        summary = core.get_guild_feature_status_summary(gid, self.data)
        tot_f = summary["total_features"]
        en_f = summary["enabled_features"]
        def_on_en = summary["default_on_enabled"]
        def_on_tot = summary["default_on_total"]
        def_off_en = summary["default_off_enabled"]
        def_off_tot = summary["default_off_total"]

        mod_total = len(core.GUILD_FEATURE_MODULES)
        header_block = (
            f"📊 **전체 활성:** `{en_f}/{tot_f}개 ON`  ·  "
            f"🟢 **기본 ON:** `{def_on_en}/{def_on_tot}`  ·  "
            f"🔒 **기본 OFF:** `{def_off_en}/{def_off_tot}`\n"
            "👑 **봇 주인 전용 기능 (`⚙️ 고급 4p`):** 서버 설정과 무관하게 항상 보호"
        )

        if self.overview_mode:
            mod_lines: List[str] = []
            for idx, m_sum in enumerate(summary["modules"], start=1):
                on_c = m_sum["enabled_count"]
                tot_c = m_sum["total_count"]
                if on_c == tot_c:
                    badge = "`🟢 전체 ON`"
                elif on_c == 0:
                    badge = "`🔴 전체 OFF`"
                else:
                    badge = f"`🟡 {on_c}/{tot_c} ON`"
                def_note = " *(기본 OFF)*" if not m_sum["default_on"] else ""
                mod_lines.append(
                    f"`{idx:02d}.` {m_sum['emoji']} **{m_sum['label']}**{def_note} — {badge} (`{on_c}/{tot_c}`)"
                )
            embed = discord.Embed(
                title=f"🎛️ [{g_name}] 서버 기능 ON/OFF 현황판 ({mod_total}개 모듈)",
                description=(
                    f"{header_block}\n\n"
                    f"### 🗂️ {mod_total}대 기능 모듈 활성 요약\n"
                    + "\n".join(mod_lines)
                ),
                color=discord.Color.from_rgb(0, 204, 221),
                timestamp=datetime.datetime.now(core.KST),
            )
            embed.set_footer(text="OFF 기능은 /설정 대시보드에 [OFF]로 표시됩니다.")
            return embed

        cur_mod = self._current_module()
        cur_mod_key = cur_mod["key"]
        cur_mod_sum = next((m for m in summary["modules"] if m["key"] == cur_mod_key), summary["modules"][0])
        on_c = cur_mod_sum["enabled_count"]
        tot_c = cur_mod_sum["total_count"]

        if on_c == tot_c:
            mod_status_txt = "🟢 **전체 켜짐 (ON)**"
            embed_color = discord.Color.from_rgb(46, 204, 113)
        elif on_c == 0:
            mod_status_txt = "🔴 **전체 꺼짐 (OFF)**"
            embed_color = discord.Color.from_rgb(231, 76, 60)
        else:
            mod_status_txt = f"🟡 **일부 켜짐 (`{on_c}/{tot_c}` ON)**"
            embed_color = discord.Color.from_rgb(241, 196, 15)

        feat_lines: List[str] = []
        for f_idx, f_info in enumerate(cur_mod_sum["features"], start=1):
            is_on = bool(f_info["enabled"])
            st_chip = "`🟢 ON`" if is_on else "`🔴 OFF`"
            def_chip = " `🔒기본OFF`" if not f_info["default_on"] else ""
            feat_lines.append(
                f"`{f_idx}.` {f_info['emoji']} **{f_info['label']}**{def_chip} — {st_chip}"
            )

        embed = discord.Embed(
            title=f"🎛️ [{g_name}] 서버 기능 ON/OFF 제어판 ({self.current_module_idx + 1}/{mod_total})",
            description=(
                f"{header_block}\n\n"
                f"### {cur_mod['emoji']} {cur_mod['label']} — {mod_status_txt} (`{on_c}/{tot_c}`)\n"
                f"> {cur_mod['desc']}\n\n"
                + "\n".join(feat_lines)
            ),
            color=embed_color,
            timestamp=datetime.datetime.now(core.KST),
        )
        return embed

    async def _sync_parent_view(self, new_data: dict):
        self.data = new_data
        if self.parent_view is not None:
            self.parent_view.data = new_data
            self.parent_view.refresh_components()

    async def _on_module_selected(self, interaction: discord.Interaction):
        val = (interaction.data.get("values") or [None])[0] if isinstance(interaction.data, dict) else None
        if val:
            for idx, m in enumerate(core.GUILD_FEATURE_MODULES):
                if m["key"] == val:
                    self.current_module_idx = idx
                    self.overview_mode = False
                    break
        self._rebuild_items()
        await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)

    def _make_feature_toggle_cb(self, feat_key: str) -> Callable[[discord.Interaction], Awaitable[None]]:
        async def _cb(interaction: discord.Interaction):
            if not interaction.guild:
                await core.safe_send_response(interaction, "❌ 서버 채널에서만 사용할 수 있습니다.", ephemeral=True)
                return
            cur_on = core.is_guild_feature_enabled(interaction.guild.id, feat_key, self.data)
            next_on = not cur_on
            new_data = await asyncio.to_thread(
                core.set_guild_feature_enabled, interaction.guild.id, feat_key, next_on
            )
            await self._sync_parent_view(new_data)
            self._rebuild_items()
            await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)
        return _cb

    async def _on_module_all_on(self, interaction: discord.Interaction):
        if not interaction.guild:
            await core.safe_send_response(interaction, "❌ 서버 채널에서만 사용할 수 있습니다.", ephemeral=True)
            return
        cur_mod = self._current_module()
        new_data = await asyncio.to_thread(
            core.set_guild_module_enabled, interaction.guild.id, cur_mod["key"], True
        )
        await self._sync_parent_view(new_data)
        self._rebuild_items()
        await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)

    async def _on_module_all_off(self, interaction: discord.Interaction):
        if not interaction.guild:
            await core.safe_send_response(interaction, "❌ 서버 채널에서만 사용할 수 있습니다.", ephemeral=True)
            return
        cur_mod = self._current_module()
        new_data = await asyncio.to_thread(
            core.set_guild_module_enabled, interaction.guild.id, cur_mod["key"], False
        )
        await self._sync_parent_view(new_data)
        self._rebuild_items()
        await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)

    async def _on_reset_defaults(self, interaction: discord.Interaction):
        if not interaction.guild:
            await core.safe_send_response(interaction, "❌ 서버 채널에서만 사용할 수 있습니다.", ephemeral=True)
            return
        new_data = await asyncio.to_thread(
            core.reset_guild_feature_toggles_to_default, interaction.guild.id
        )
        await self._sync_parent_view(new_data)
        self._rebuild_items()
        await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)
        await interaction.followup.send(
            "✅ **서버 기능 ON/OFF 설정이 표준 기본값으로 복원되었습니다!**\n"
            "• 🔒 기본 OFF 자동화 기능 6종(`임시음성방`, `SNS 링크보정`, `레이드 비상방어`, `이모지 업스케일`, `실시간 감사로그`, `환영/작별 배너`) ➔ **`🔴 OFF`**\n"
            "• 🟢 그 외 모든 일반 · 미니게임 · 개인 · 관리 도구 기능 ➔ **`🟢 ON`**\n"
            "• 👑 봇 주인 전용 기능 ➔ **변경 없음 (항상 활성)**",
            ephemeral=True,
        )

    async def _on_toggle_overview(self, interaction: discord.Interaction):
        self.overview_mode = not self.overview_mode
        self._rebuild_items()
        await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)

    async def _on_prev_module(self, interaction: discord.Interaction):
        self.overview_mode = False
        self.current_module_idx = (self.current_module_idx - 1) % len(core.GUILD_FEATURE_MODULES)
        self._rebuild_items()
        await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)

    async def _on_next_module(self, interaction: discord.Interaction):
        self.overview_mode = False
        self.current_module_idx = (self.current_module_idx + 1) % len(core.GUILD_FEATURE_MODULES)
        self._rebuild_items()
        await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)

    async def _on_back_to_dashboard(self, interaction: discord.Interaction):
        data = await asyncio.to_thread(core.load_data)
        pv = self.parent_view
        if pv is not None and getattr(pv, "message", None) and interaction.message and pv.message.id != interaction.message.id:
            pv = None
        if pv is not None:
            self.parent_view.data = data
            self.parent_view.refresh_components()
            await core.safe_edit_response(
                interaction,
                embed=self.parent_view.build_current_embed(),
                view=self.parent_view,
            )
            return
        dash = MasterDashboardView(
            bot=self.bot or interaction.client,
            user=interaction.user,
            guild=interaction.guild,
            data=data,
            initial_tab="advanced",
            initial_page=0,
        )
        await core.safe_edit_response(interaction, embed=dash.build_current_embed(), view=dash)

    async def _on_open_health_check(self, interaction: discord.Interaction):
        self._hydrate_context(interaction)
        if not interaction.guild:
            await core.safe_send_response(interaction, "❌ 서버 채널에서만 자가진단을 실행할 수 있습니다.", ephemeral=True)
            return
        await core.safe_defer(interaction, ephemeral=True)
        fresh_data = await asyncio.to_thread(core.load_data)
        hc_view = GuildHealthCheckView(
            bot=self.bot or interaction.client,
            guild=interaction.guild,
            user=interaction.user,
            data=fresh_data,
        )
        await core.send_v2(interaction.followup, embed=hc_view.build_embed(), view=hc_view, ephemeral=True)


def build_guild_health_check_embed(
    bot: Optional[commands.Bot],
    guild: Optional[discord.Guild],
    data: Optional[dict] = None,
) -> discord.Embed:
    """서버의 봇 권한, 역할 계층, 활성화된 8대 자동화 기능의 채널/권한 상태를 정밀 스캔하여 리포트 임베드를 생성합니다."""
    if guild is None:
        return discord.Embed(
            title="🩺 서버 설정 · 권한 자가진단",
            description="❌ 서버 정보를 확인할 수 없습니다. 서버 텍스트 채널에서 실행해 주세요.",
            color=discord.Color.red(),
        )
    d = data if isinstance(data, dict) else core.get_cached_data()
    gid_str = str(guild.id)
    me = getattr(guild, "me", None)
    perms = getattr(me, "guild_permissions", None) if me else None

    issues: list[str] = []

    perm_checks = [
        ("send_messages", "메시지 보내기"),
        ("embed_links", "링크 첨부(임베드)"),
        ("attach_files", "파일 첨부(배너/가챠 이미지)"),
        ("manage_messages", "메시지 관리(고정메시지/청소)"),
        ("manage_roles", "역할 관리(자동역할/반응역할)"),
        ("manage_channels", "채널 관리(티켓/임시음성방/전광판)"),
        ("manage_webhooks", "웹훅 관리(감사로그/업스케일/링크보정)"),
        ("view_audit_log", "감사 로그 보기(서버 로그 추적)"),
        ("connect", "음성 채널 연결"),
        ("speak", "음성 채널 말하기"),
    ]
    missing_perms: list[str] = []
    granted_perms_cnt = 0
    for attr_nm, kor_lbl in perm_checks:
        has_p = bool(getattr(perms, attr_nm, False)) if perms else False
        if has_p:
            granted_perms_cnt += 1
        else:
            missing_perms.append(kor_lbl)

    if perms and getattr(perms, "administrator", False):
        perm_summary = f"🟢 **관리자(Administrator) 권한 보유** (`모든 핵심 권한 {len(perm_checks)}/{len(perm_checks)} 정상`)"
    elif not missing_perms:
        perm_summary = f"🟢 **핵심 권한 모두 정상** (`{granted_perms_cnt}/{len(perm_checks)}`)"
    else:
        perm_summary = f"🟡 **일부 권한 부족** (`{granted_perms_cnt}/{len(perm_checks)}` · 누락: `{', '.join(missing_perms[:4])}`)"
        issues.append(f"봇 역할에 **{', '.join(missing_perms)}** 권한을 부여해 주세요.")

    roles_list = list(getattr(guild, "roles", []) or [])
    top_role = getattr(me, "top_role", None) if me else None
    top_pos = int(getattr(top_role, "position", 0) or 0) if top_role else 0
    role_summary = (
        f"• **최상위 봇 역할:** `{getattr(top_role, 'name', '확인 불가')}` (계층 위치 `{top_pos}` / 전체 `{len(roles_list)}개`)"
    )

    def _check_channel(
        ch_id: Any,
        label: str,
        need_manage_msg: bool = False,
        need_attach: bool = False,
        need_webhooks: bool = False,
    ) -> str:
        if not ch_id or not str(ch_id).isdigit():
            return "⚪ 미설정"
        ch_obj = guild.get_channel(int(ch_id)) or (guild.get_channel_or_thread(int(ch_id)) if hasattr(guild, "get_channel_or_thread") else None)
        if ch_obj is None:
            issues.append(f"**{label}**에 지정된 채널(<#{ch_id}>)이 삭제되었거나 접근할 수 없습니다.")
            return f"🔴 채널 유실 (`{ch_id}`)"
        if me and hasattr(ch_obj, "permissions_for"):
            cp = ch_obj.permissions_for(me)
            if not getattr(cp, "send_messages", True) or not getattr(cp, "embed_links", True):
                issues.append(f"{ch_obj.mention} (**{label}**) 채널에 `메시지 보내기` 또는 `링크 첨부` 권한이 없습니다.")
                return f"🟡 권한 부족 (<#{ch_obj.id}>)"
            if need_manage_msg and not getattr(cp, "manage_messages", True):
                issues.append(f"{ch_obj.mention} (**{label}**) 채널에 `메시지 관리` 권한이 필요합니다.")
                return f"🟡 메시지관리 권한 부족 (<#{ch_obj.id}>)"
            if need_attach and not getattr(cp, "attach_files", True):
                issues.append(f"{ch_obj.mention} (**{label}**) 채널에 `파일 첨부` 권한이 필요합니다.")
                return f"🟡 파일첨부 권한 부족 (<#{ch_obj.id}>)"
            if need_webhooks and not getattr(cp, "manage_webhooks", True):
                issues.append(f"{ch_obj.mention} (**{label}**) 채널에 **무로시** 전용 웹훅 전송을 위한 `웹훅 관리` 권한이 필요합니다.")
                return f"🟡 웹훅관리 권한 부족 (<#{ch_obj.id}>)"
        return f"🟢 정상 (<#{ch_obj.id}>)"

    feat_lines: list[str] = []

    # ① 실시간 감사로그
    s_log = core.as_dict(core.as_dict(d.get("server_logs")).get(gid_str))
    if s_log.get("enabled"):
        base_ch = s_log.get("channel_id")
        cat_chs = [v for v in core.as_dict(s_log.get("category_channels")).values() if v]
        target_cid = base_ch or (cat_chs[0] if cat_chs else None)
        ch_st = _check_channel(target_cid, "실시간 감사로그", need_webhooks=True)
        if perms and not getattr(perms, "view_audit_log", False):
            issues.append("**실시간 감사로그**가 켜져 있으나 봇에 `감사 로그 보기` 권한이 없어 실행자 추적이 제한됩니다.")
            ch_st += " · ⚠️ 감사로그권한 없음"
        feat_lines.append(f"• 📜 **실시간 감사로그:** 🟢 ON — {ch_st}")
    else:
        feat_lines.append("• 📜 **실시간 감사로그:** ⚪ OFF (`/설정 ➔ ⚙️ 고급 2p ➔ 📜 실시간 감사로그`)")

    # ② 자동 고정메시지
    g_stickies = core.as_dict(core.as_dict(d.get("sticky_messages")).get(gid_str))
    active_stickies = [cid for cid, cfg in g_stickies.items() if isinstance(cfg, dict) and cfg.get("enabled", True)]
    if active_stickies:
        st_statuses = [_check_channel(cid, "자동 고정메시지", need_webhooks=True) for cid in active_stickies[:3]]
        feat_lines.append(f"• 📌 **자동 고정메시지:** 🟢 `{len(active_stickies)}개 채널 활성` ({', '.join(st_statuses)})")
    else:
        feat_lines.append("• 📌 **자동 고정메시지:** ⚪ 활성 채널 없음")

    # ③ 1:1 문의 티켓
    import ticket_core as _ticket_core
    t_panels = _ticket_core.list_ticket_panels(guild.id, data=d)
    configured_panels = [
        p for p in t_panels
        if p.get("panel_channel_id") or p.get("category_id") or p.get("log_channel_id") or p.get("panel_message_id")
    ]
    if len(t_panels) > 1 or configured_panels:
        posted_cnt = sum(1 for p in t_panels if p.get("panel_message_id"))
        if len(t_panels) > 1:
            feat_lines.append(
                f"• 🎫 **1:1 문의 티켓:** 🟢 `{len(t_panels)}개 설정됨` (게시 `{posted_cnt}개`)"
            )
        else:
            t_cfg = configured_panels[0] if configured_panels else t_panels[0]
            p_st = _check_channel(t_cfg.get("panel_channel_id"), "티켓 패널") if t_cfg.get("panel_channel_id") else "패널 미지정"
            feat_lines.append(f"• 🎫 **1:1 문의 티켓:** 🟢 설정됨 ({p_st})")
    else:
        feat_lines.append("• 🎫 **1:1 문의 티켓:** ⚪ 미설정")

    # ④ 환영/작별 배너 & 자동 역할
    w_cfg = community_core.get_welcome_config(d, guild.id)
    ar_ids = w_cfg.get("auto_role_ids") or []
    ar_on = bool(w_cfg.get("auto_role_enabled", True))
    if w_cfg.get("welcome_enabled") or w_cfg.get("goodbye_enabled") or ar_ids:
        w_st = _check_channel(w_cfg.get("welcome_channel_id"), "환영 배너", need_attach=True) if w_cfg.get("welcome_enabled") else "환영OFF"
        ar_st = ""
        if ar_ids:
            ok_names: list[str] = []
            has_err = False
            for ar_id in ar_ids:
                ar_obj = guild.get_role(int(ar_id))
                if ar_obj is None:
                    issues.append(f"**자동 역할**(`{ar_id}`)이 서버에서 삭제되었습니다.")
                    has_err = True
                elif top_role and int(getattr(ar_obj, "position", 0) or 0) >= top_pos:
                    issues.append(f"**자동 역할**(`@{ar_obj.name}`)이 봇의 최상위 역할보다 위에 있어 역할을 부여할 수 없습니다.")
                    has_err = True
                else:
                    ok_names.append(f"@{ar_obj.name}")
            if not ar_on:
                ar_st = f" · ⚪ 자동역할 OFF(`{len(ar_ids)}개`)"
            elif has_err:
                ar_st = f" · 🔴 자동역할 점검필요(`{len(ar_ids)}개`)"
            elif len(ok_names) == 1:
                ar_st = f" · 🟢 자동역할(`{ok_names[0]}`)"
            else:
                ar_st = f" · 🟢 자동역할(`{len(ok_names)}개`)"
            if ar_on and not has_err and ok_names and w_cfg.get("auto_role_revoke_on_other_role"):
                rev_id = w_cfg.get("auto_role_revoke_role_id")
                rev_obj = guild.get_role(int(rev_id)) if rev_id and str(rev_id).isdigit() else None
                if rev_obj is not None:
                    ar_st += f" · 타역할회수(@{rev_obj.name})"
                else:
                    ar_st += " · 타역할회수"
        feat_lines.append(f"• 🎨 **환영 배너 & 자동역할:** {w_st}{ar_st}")
    else:
        feat_lines.append("• 🎨 **환영 배너 & 자동역할:** ⚪ OFF")

    # ⑤ 임시 음성방
    tv_cfg = core.as_dict(core.as_dict(d.get("temp_voice_configs")).get(gid_str))
    if tv_cfg.get("enabled") and tv_cfg.get("trigger_channel_id"):
        trig_id = tv_cfg.get("trigger_channel_id")
        trig_ch = guild.get_channel(int(trig_id)) if str(trig_id).isdigit() else None
        if trig_ch is None:
            issues.append(f"**임시 음성방** 생성 트리거 채널(`{trig_id}`)이 삭제되었습니다.")
            feat_lines.append(f"• 🔊 **임시 음성방:** 🔴 트리거 채널 유실 (`{trig_id}`)")
        else:
            feat_lines.append(f"• 🔊 **임시 음성방:** 🟢 활성 (<#{trig_ch.id}>)")
    else:
        feat_lines.append("• 🔊 **임시 음성방:** ⚪ OFF")

    # ⑥ 레이드 비상방어
    rd_cfg = core.as_dict(core.as_dict(d.get("raid_defense_configs")).get(gid_str))
    if rd_cfg.get("enabled"):
        rd_ch_st = _check_channel(rd_cfg.get("alert_channel_id"), "레이드 경보 채널")
        feat_lines.append(f"• 🛡️ **레이드 비상방어:** 🟢 ON ({rd_ch_st})")
    else:
        feat_lines.append("• 🛡️ **레이드 비상방어:** ⚪ OFF")

    # ⑦ D-Day 오전 9시 알림 & 전광판
    g_set = core.as_dict(core.as_dict(d.get("guild_settings")).get(gid_str))
    dd_ch = g_set.get("dday_alert_channel_id")
    if dd_ch:
        feat_lines.append(f"• 📅 **D-Day 9시 알림:** {_check_channel(dd_ch, 'D-Day 알림 채널')}")
    else:
        feat_lines.append("• 📅 **D-Day 9시 알림:** ⚪ 미설정")

    # ⑧ 모닝 음악추천
    m_pref = core.as_dict(core.as_dict(d.get("guild_music_prefs")).get(gid_str))
    m_ch = m_pref.get("channel_id")
    if m_ch:
        feat_lines.append(f"• 🌅 **7시 모닝 음악추천:** {_check_channel(m_ch, '모닝 음악추천 채널')}")
    else:
        feat_lines.append("• 🌅 **7시 모닝 음악추천:** ⚪ 미설정")

    if not issues:
        diag_color = discord.Color.green()
        fix_text = "✅ **발견된 권한 누락이나 채널 설정 오류가 없습니다! 모든 기능이 정상 작동합니다.**"
    else:
        diag_color = discord.Color.gold()
        fix_text = "\n".join(f"`{i}.` ⚠️ {msg}" for i, msg in enumerate(issues[:8], 1))

    embed = discord.Embed(
        title=f"🩺 [{guild.name}] 서버 설정 · 권한 · 역할 계층 자가진단 리포트",
        description=(
            f"• **기본 권한 상태:** {perm_summary}\n"
            f"{role_summary}\n"
            "-# 서버 자동화 기능이 작동하지 않을 때 아래 진단 항목과 권장 조치를 확인해 주세요."
        ),
        color=diag_color,
        timestamp=datetime.datetime.now(core.KST),
    )
    embed.add_field(
        name="📡 서버 주요 자동화 · 채널 연동 상태 (8종)",
        value="\n".join(feat_lines)[:1024],
        inline=False,
    )
    embed.add_field(
        name=f"🛠️ 발견된 문제 및 해결 가이드 ({len(issues)}건)",
        value=fix_text[:1024],
        inline=False,
    )
    return embed


class GuildHealthCheckView(core.SafeView):
    _v2_collapsible_mode = "accordion"
    """서버 관리자용 서버 권한·채널·역할 계층 자가진단 뷰"""
    _v2_hero_cta = ("btn_rescan",)

    def __init__(
        self,
        bot: Optional[commands.Bot] = None,
        guild: Optional[discord.Guild] = None,
        user: Optional[discord.abc.User] = None,
        data: Optional[dict] = None,
    ):
        super().__init__(timeout=600)
        self.bot = bot
        self.guild = guild
        self.user = user
        self.data = data if isinstance(data, dict) else core.get_cached_data()

    def build_embed(self) -> discord.Embed:
        return build_guild_health_check_embed(self.bot, self.guild, self.data)

    @discord.ui.button(label="🔄 다시 진단하기", style=discord.ButtonStyle.success, row=0)
    async def btn_rescan(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not interaction.guild:
            await core.safe_send_response(interaction, "❌ 서버 채널에서만 실행할 수 있습니다.", ephemeral=True)
            return
        tier = detect_user_perm_tier_sync(interaction.user, interaction.guild)
        if tier not in (PERM_ADMIN, PERM_OWNER):
            await core.safe_send_response(interaction, "❌ 서버 관리자만 자가진단을 실행할 수 있습니다.", ephemeral=True)
            return
        self.bot = self.bot or interaction.client
        self.guild = interaction.guild
        await core.safe_defer(interaction)
        self.data = await asyncio.to_thread(core.load_data)
        await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)


# 🎛️ 통합 설정 허브 뷰 (MasterDashboardView / SettingsHubView)
# ==========================================
class MasterDashboardView(core.SafeView):
    _v2_overflow_mode = 'none'
    _v2_collapsible_mode = "all"
    _v2_collapsible_keep_open = 1
    _v2_hero_cta = ("norosi:Settings:nav_refresh", "norosi:Settings:sub_home")
    """
    Component V2 스타일 계층형 통합 `/설정` 뷰:
    - 1단계 (홈 `current_category == 'home'`):
      [🌐 일반] · [⚙️ 고급] · [🎮 미니게임] · [👤 개인] 4대 카테고리 진입 버튼 + 개인 커스텀 즐겨찾기 단축바 + 통합 페이지네이션
    - 2단계 (카테고리 내부 `current_category in ('general', 'advanced', 'minigame', 'personal')`):
      세부 기능 버튼 (페이지당 6~7개, 총 15페이지 · 93종 기능) + 카테고리 스위처 + [⬅️ 뒤로가기] + [◀ 이전 / 📄 페이지 / 다음 ▶]
    - 3단계 (`sub_mode is not None`):
      도감/랭킹/티켓/픽업/백업/초기화 등 세부 제어 패널 + [⬅️ 뒤로가기] + [🏠 설정 홈으로]
    """

    def __init__(
        self,
        bot: Optional[commands.Bot] = None,
        user: Optional[discord.abc.User] = None,
        guild: Optional[discord.Guild] = None,
        data: Optional[dict] = None,
        initial_tab: str = "home",
        initial_page: int = 0,
    ):
        super().__init__(timeout=900)
        self.bot = bot
        self.user = user
        self.guild = guild
        self.data = data if isinstance(data, dict) else core.get_cached_data()
        self.message: Optional[discord.Message] = None

        # 레거시 탭 키 호환 매핑 (기존 코드/복구 핸들러 완벽 호환)
        mapped_cat, mapped_page = self._resolve_initial_target(initial_tab, initial_page)
        self.current_category: str = mapped_cat
        self.current_page: int = mapped_page
        tk_norm = (initial_tab or "").strip().lower()
        if tk_norm in ("ranking", "rank", "랭킹"):
            self.sub_mode: Optional[str] = "ranking_hub"
        elif tk_norm in ("pokedex", "codex", "도감"):
            self.sub_mode = "pokedex_hub"
        else:
            self.sub_mode = None

        self._meal_recommendations: dict[str, str] | None = None

        # 직전 화면 복귀용 네비게이션 히스토리 스택 [(category, page, sub_mode), ...]
        self._nav_history: List[Tuple[str, int, Optional[str]]] = []

        self._pages_cache: Dict[str, List[Dict[str, Any]]] = self._build_catalog_pages()
        self.refresh_components()

    def _current_nav_state(self) -> Tuple[str, int, Optional[str]]:
        return (self.current_category, self.current_page, self.sub_mode)

    def _push_nav_history(self, state: Optional[Tuple[str, int, Optional[str]]] = None):
        entry = state if state is not None else self._current_nav_state()
        if not self._nav_history or self._nav_history[-1] != entry:
            self._nav_history.append(entry)
            if len(self._nav_history) > 25:
                self._nav_history = self._nav_history[-25:]

    @staticmethod
    def _encode_nav_state(state: Tuple[str, int, Optional[str]]) -> str:
        cat, page, sub = state
        code = _NAV_CAT_TO_CODE.get(cat, "h")
        if sub:
            return f"{code}{page}.{sub}"
        return f"{code}{page}"

    @staticmethod
    def _decode_nav_state(token: str) -> Optional[Tuple[str, int, Optional[str]]]:
        token = (token or "").strip()
        if not token:
            return None
        sub: Optional[str] = None
        head = token
        if "." in token:
            head, sub_part = token.split(".", 1)
            sub = sub_part or None
            if sub and sub not in SUB_MODE_PARENT_MAP:
                return None
        if len(head) < 2:
            return None
        cat = _NAV_CODE_TO_CAT.get(head[0])
        page_s = head[1:]
        if not cat or not page_s.isdigit():
            return None
        return (cat, int(page_s), sub)

    def _get_back_button_custom_id(self) -> str:
        """직전 화면 히스토리 스택을 custom_id에 압축 인코딩 (봇 재시작·타임아웃 복구 후에도 이전 화면 유지)"""
        prefix = "norosi:Settings:nav_back:"
        max_payload = 100 - len(prefix)
        states: List[Tuple[str, int, Optional[str]]] = list(self._nav_history)
        if not states:
            if self.sub_mode is not None:
                p_cat, p_page = SUB_MODE_PARENT_MAP.get(
                    self.sub_mode, (self.current_category, self.current_page)
                )
                states = [(p_cat, p_page, None)]
            else:
                states = [("home", 0, None)]

        encoded_rev: List[str] = []
        cur_len = 0
        for st in reversed(states):
            tok = self._encode_nav_state(st)
            add_len = len(tok) + (1 if encoded_rev else 0)
            if cur_len + add_len > max_payload:
                break
            encoded_rev.append(tok)
            cur_len += add_len
        if not encoded_rev:
            return "norosi:Settings:nav_back:h0"
        encoded_rev.reverse()
        return f"{prefix}{'|'.join(encoded_rev)}"

    @staticmethod
    def _resolve_initial_target(tab_key: str, page_idx: int = 0) -> Tuple[str, int]:
        tk = (tab_key or "home").strip().lower()
        if tk in ("home", "main", "홈"):
            return "home", 0
        if tk in ("ranking", "rank", "랭킹"):
            return "minigame", 3
        if tk in ("pokedex", "codex", "도감"):
            return "minigame", 3
        if tk in ("general", "일반", "life"):
            return "general", max(0, min(2, page_idx))
        if tk == "music":
            return "general", 1
        if tk == "stats":
            return "general", 2
        if tk in ("advanced", "admin", "고급", "관리"):
            return "advanced", max(0, min(3, page_idx))
        if tk in ("minigame", "미니게임", "gacha"):
            return "minigame", max(0, min(3, page_idx))
        if tk in ("genshin", "hsr"):
            return "minigame", 1
        if tk == "fishing":
            return "minigame", 2
        if tk == "game":
            return "minigame", 3
        if tk in ("personal", "개인", "profile"):
            return "personal", max(0, min(3, page_idx))
        return "home", 0

    @property
    def current_tab(self) -> str:
        """하위 호환 프로퍼티"""
        return self.current_category

    @current_tab.setter
    def current_tab(self, val: str):
        cat, pg = self._resolve_initial_target(val, 0)
        self.current_category = cat
        self.current_page = pg
        self.sub_mode = None

    def _hydrate_context(self, interaction: discord.Interaction):
        if self.bot is None:
            self.bot = interaction.client
        if self.user is None:
            self.user = interaction.user
        if self.guild is None and interaction.guild is not None:
            self.guild = interaction.guild
        if not self.data:
            self.data = core.get_cached_data()

    def _restore_from_message(self, interaction: discord.Interaction):
        self._hydrate_context(interaction)
        msg = getattr(interaction, "message", None)
        if not msg:
            return
        restored = False
        is_home = False
        restored_sub: Optional[str] = None
        restored_cat_page: Optional[Tuple[str, int]] = None
        parsed_history: Optional[List[Tuple[str, int, Optional[str]]]] = None

        def _parse_nav_back_cid(cid_val: str) -> Optional[List[Tuple[str, int, Optional[str]]]]:
            if not cid_val.startswith("norosi:Settings:nav_back:"):
                return None
            payload = cid_val[len("norosi:Settings:nav_back:"):]
            hist: List[Tuple[str, int, Optional[str]]] = []
            for tok in payload.split("|"):
                dec = self._decode_nav_state(tok)
                if dec is not None:
                    hist.append(dec)
            return hist or None

        for row in getattr(msg, "components", []) or []:
            for comp in getattr(row, "children", []):
                cid = getattr(comp, "custom_id", "") or ""
                if cid in ("norosi:Settings:quick_jump_select", "norosi:Settings:cat_general"):
                    is_home = True
                elif cid.startswith("norosi:Settings:sub_") and restored_sub is None:
                    rest = cid[len("norosi:Settings:sub_"):]
                    if "_" in rest:
                        sub_name, idx_s = rest.rsplit("_", 1)
                        if idx_s.isdigit():
                            restored_sub = sub_name
                elif cid.startswith("norosi:Settings:act_") and restored_cat_page is None:
                    rest = cid[len("norosi:Settings:act_"):]
                    parts = rest.rsplit("_", 2)
                    if len(parts) == 3:
                        cat, page_s, _idx = parts
                        if page_s.isdigit():
                            restored_cat_page = (cat, int(page_s))
                elif cid.startswith("norosi:Settings:nav_back:") and parsed_history is None:
                    parsed_history = _parse_nav_back_cid(cid)

        if isinstance(getattr(interaction, "data", None), dict):
            clicked_cid = interaction.data.get("custom_id") or ""
            if parsed_history is None:
                parsed_history = _parse_nav_back_cid(clicked_cid)
            if restored_sub is None and clicked_cid.startswith("norosi:Settings:sub_"):
                rest = clicked_cid[len("norosi:Settings:sub_"):]
                if "_" in rest:
                    sub_name, idx_s = rest.rsplit("_", 1)
                    if idx_s.isdigit():
                        restored_sub = sub_name
            if restored_cat_page is None and clicked_cid.startswith("norosi:Settings:act_"):
                rest = clicked_cid[len("norosi:Settings:act_"):]
                parts = rest.rsplit("_", 2)
                if len(parts) == 3 and parts[1].isdigit():
                    restored_cat_page = (parts[0], int(parts[1]))
            if restored_cat_page is None and clicked_cid.startswith("norosi:Settings:catpage_"):
                rest = clicked_cid[len("norosi:Settings:catpage_"):]
                if ":" in rest:
                    cat, p_s = rest.split(":", 1)
                    if p_s.isdigit():
                        restored_cat_page = (cat, int(p_s))

        if is_home:
            self.current_category = "home"
            self.current_page = 0
            self.sub_mode = None
            self._nav_history = []
            restored = True
        elif restored_sub is not None:
            self.sub_mode = restored_sub
            if parsed_history:
                self._nav_history = parsed_history
                top_cat, top_page, _top_sub = parsed_history[-1]
                self.current_category = top_cat
                self.current_page = top_page
            else:
                p_cat, p_page = SUB_MODE_PARENT_MAP.get(restored_sub, ("home", 0))
                self.current_category = p_cat
                self.current_page = p_page
                self._nav_history = []
            restored = True
        elif restored_cat_page is not None:
            self.current_category, self.current_page = restored_cat_page
            self.sub_mode = None
            self._nav_history = parsed_history if parsed_history else []
            restored = True

        if restored:
            self.refresh_components()

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if not await super().interaction_check(interaction):
            return False
        self._hydrate_context(interaction)
        if self.user and interaction.user.id != self.user.id:
            await core.safe_send_response(
                interaction,
                f"❌ 이 설정 패널은 **{self.user.display_name}**님의 세션입니다.\n"
                "👉 본인의 설정 패널은 **`/설정`** 명령어로 언제든 새로 열 수 있습니다!",
                ephemeral=True,
            )
            return False
        return True

    def _find_cog_with_attr(self, attr_name: str):
        if not self.bot:
            return None
        return next((c for c in self.bot.cogs.values() if hasattr(c, attr_name)), None)

    # ----------------------------------------------------
    # 🛡️ 권한 검증 (일반 이용자 / 서버 관리자 / 봇 주인)
    # ----------------------------------------------------
    async def check_bot_owner_permission(self, interaction: discord.Interaction, action_name: str = "봇 주인 전용 기능") -> bool:
        bot_ref = self.bot or interaction.client
        is_owner = await bot_ref.is_bot_owner_user(interaction.user) if hasattr(bot_ref, "is_bot_owner_user") else (
            bool(core.BOT_OWNER_ID and interaction.user.id == core.BOT_OWNER_ID)
        )
        if is_owner:
            return True
        embed = discord.Embed(
            title="👑 [봇 주인 전용] 접근 제한 안내",
            description=(
                f"**`{action_name}`** 기능은 **👑 봇 주인(Bot Owner)** 만 조작할 수 있는 시스템/글로벌 설정입니다.\n\n"
                "• **👤 일반 이용자:** `🌐 일반`, `🎮 미니게임`, `👤 개인` 카테고리의 모든 기능 이용 가능\n"
                "• **🛡️ 서버 관리자:** `⚙️ 고급 (1~3페이지)`의 서버 관리 기능 이용 가능\n"
                "• **👑 봇 주인:** `⚙️ 고급 (4페이지)` 글로벌 픽업 · VM 터미널 · 전체 DB 백업 제어 가능"
            ),
            color=discord.Color.red(),
            timestamp=datetime.datetime.now(core.KST),
        )
        await core.safe_send_response(interaction, embed=embed, ephemeral=True)
        return False

    async def check_admin_permission(
        self,
        interaction: discord.Interaction,
        action_name: str = "서버 관리자 기능",
        require_roles_perm: bool = False,
        require_channels_perm: bool = False,
        require_messages_perm: bool = False,
        require_strict_admin: bool = False,
    ) -> bool:
        perms = getattr(interaction.user, "guild_permissions", None)
        if not interaction.guild or perms is None:
            await core.safe_send_response(
                interaction,
                f"❌ **`{action_name}`** 기능은 디스코드 서버 채널 내에서만 사용할 수 있습니다.",
                ephemeral=True,
            )
            return False

        bot_ref = self.bot or interaction.client
        is_owner = await bot_ref.is_bot_owner_user(interaction.user) if hasattr(bot_ref, "is_bot_owner_user") else (
            bool(core.BOT_OWNER_ID and interaction.user.id == core.BOT_OWNER_ID)
        )
        is_guild_owner = (getattr(interaction.guild, "owner_id", None) == interaction.user.id)

        if is_owner or is_guild_owner or perms.administrator:
            has_user_perm = True
        elif require_strict_admin:
            has_user_perm = False
        elif require_roles_perm:
            has_user_perm = perms.manage_roles or perms.manage_guild
        elif require_channels_perm:
            has_user_perm = perms.manage_channels or perms.manage_guild
        elif require_messages_perm:
            has_user_perm = perms.manage_messages or perms.manage_guild
        else:
            has_user_perm = (
                perms.manage_guild
                or perms.manage_roles
                or perms.manage_channels
                or perms.manage_messages
            )

        if not has_user_perm:
            req_txt = "서버 관리자(Administrator)" if require_strict_admin else "서버 관리자(Administrator / 서버·역할·채널 관리)"
            embed = discord.Embed(
                title="🛡️ [서버 관리자 전용] 권한 부족 안내",
                description=(
                    f"**`{action_name}`** 설정은 **{req_txt}** 권한을 보유한 관리자만 변경할 수 있습니다.\n\n"
                    "• 현재 회원님은 **`🌐 일반`**, **`🎮 미니게임`**, **`👤 개인`** 카테고리의 모든 기능을 자유롭게 이용하실 수 있습니다!"
                ),
                color=discord.Color.orange(),
                timestamp=datetime.datetime.now(core.KST),
            )
            await core.safe_send_response(interaction, embed=embed, ephemeral=True)
            return False

        if require_roles_perm and interaction.guild.me:
            bot_perms = interaction.guild.me.guild_permissions
            if not (bot_perms.manage_roles or bot_perms.administrator):
                await core.safe_send_response(
                    interaction,
                    "⚠️ **봇 권한 확인 필요:** 봇에게 서버 설정 > 역할에서 **`역할 관리(Manage Roles)`** 권한을 부여해 주세요!",
                    ephemeral=True,
                )
                return False

        return True

    # ----------------------------------------------------
    # 🎛️ 서버별 기능 ON/OFF 상태 판별 & 실행 차단 가드
    # ----------------------------------------------------
    @staticmethod
    def _extract_callback_name(cb: Any) -> str:
        if cb is None:
            return ""
        tagged = getattr(cb, "_feat_cb_name", None)
        if tagged:
            return str(tagged)
        return str(getattr(cb, "__name__", "") or "")

    def _is_callback_enabled_in_guild(self, cb: Any) -> Tuple[bool, Optional[str]]:
        cb_name = self._extract_callback_name(cb)
        if not cb_name or cb_name in core.OWNER_IMMUNE_CALLBACK_NAMES or cb_name in core.SYSTEM_ALWAYS_ON_CALLBACK_NAMES:
            return True, None
        feat_key = core.resolve_guild_feature_key(cb_name)
        if not feat_key:
            return True, None
        gid = self.guild.id if self.guild else 0
        is_on = core.is_guild_feature_enabled(gid, feat_key, self.data)
        return is_on, feat_key

    _RECENT_EXCLUDE_CBS = frozenset({
        "_act_feature_search",
        "_act_home_shortcuts",
        "_act_open_help",
        "_act_admin_feature_toggle",
        "_act_invite",
        "_act_terms_privacy",
        "_act_user_data_delete",
        "_act_sponsor",
    })

    def _find_catalog_item_by_cb_name(self, cb_name: str) -> Optional[Dict[str, Any]]:
        if not cb_name:
            return None
        for cat_key, cat_pages in (getattr(self, "_pages_cache", None) or {}).items():
            for p_idx, page_obj in enumerate(cat_pages):
                for item in page_obj.get("items", []):
                    if self._extract_callback_name(item.get("cb")) == cb_name:
                        enriched = dict(item)
                        enriched["_category"] = cat_key
                        enriched["_page"] = p_idx
                        return enriched
        return None

    def _record_recent_feature(self, interaction: discord.Interaction, cb_name: str) -> None:
        if not cb_name or cb_name in self._RECENT_EXCLUDE_CBS:
            return
        if not self._find_catalog_item_by_cb_name(cb_name):
            return
        u_obj = getattr(interaction, "user", None) or self.user
        uid = getattr(u_obj, "id", 0) or 0
        if not uid:
            return
        uname = getattr(u_obj, "display_name", "유저") or "유저"
        if isinstance(self.data, dict):
            core.record_user_recent_dashboard_feature_in_data(self.data, uid, cb_name, uname, limit=5)
        core.spawn_background_task(
            core.async_mutate_data(
                lambda d: core.record_user_recent_dashboard_feature_in_data(d, uid, cb_name, uname, limit=5)
            ),
            name=f"dashboard_recent:{uid}",
        )

    def _wrap_feature_guard(
        self,
        cb: Callable[[discord.Interaction], Awaitable[None]],
        label: str = "",
    ) -> Callable[[discord.Interaction], Awaitable[None]]:
        cb_name = self._extract_callback_name(cb)
        if not cb_name or cb_name in core.OWNER_IMMUNE_CALLBACK_NAMES or cb_name in core.SYSTEM_ALWAYS_ON_CALLBACK_NAMES:
            return cb

        async def _guarded(interaction: discord.Interaction):
            gid = interaction.guild_id or (self.guild.id if self.guild else 0)
            feat_key = core.resolve_guild_feature_key(cb_name)
            if feat_key and gid:
                fresh_data = core.get_cached_data_ro()
                if not core.is_guild_feature_enabled(gid, feat_key, fresh_data):
                    caller_tier = detect_user_perm_tier_sync(interaction.user, interaction.guild or self.guild)
                    embed = build_feature_disabled_embed(
                        interaction.guild or self.guild,
                        feat_key,
                        label,
                        caller_tier,
                    )
                    if caller_tier in (PERM_ADMIN, PERM_OWNER):
                        q_view = FeatureDisabledQuickAdminView(
                            feat_key=feat_key,
                            parent_view=self,
                            original_cb=cb,
                        )
                        await core.safe_send_response(interaction, embed=embed, view=q_view, ephemeral=True)
                    else:
                        await core.safe_send_response(interaction, embed=embed, ephemeral=True)
                    return
            self._record_recent_feature(interaction, cb_name)
            await cb(interaction)

        _guarded._feat_cb_name = cb_name
        return _guarded

    # ----------------------------------------------------
    # 🗂️ 4대 카테고리 × 15페이지 (총 93개 기능) 통합 카탈로그
    # ----------------------------------------------------
    def _build_catalog_pages(self) -> Dict[str, List[Dict[str, Any]]]:
        return {
            # ==========================================
            # 1. 🌐 일반 (General) — 3 Pages (18 items)
            # ==========================================
            "general": [
                {
                    "page_title": "📅 출석체크 · D-Day · 생일 · 프로세카 일정",
                    "perm": PERM_USER,
                    "items": [
                        {
                            "label": "오늘 출석체크",
                            "emoji": "📅",
                            "style": discord.ButtonStyle.success,
                            "perm": PERM_USER,
                            "desc": "하루 1회 서버별 출석 도장 및 크리스탈(100~2000💎) 수령 (/출석체크 지원)",
                            "cb": self._act_attendance,
                        },
                        {
                            "label": "월간 출석달력",
                            "emoji": "🗓️",
                            "style": discord.ButtonStyle.primary,
                            "perm": PERM_USER,
                            "desc": "이번 달 출석 캘린더 및 7/14/21/28일 개근 마일스톤 확인",
                            "cb": self._act_att_calendar,
                        },
                        {
                            "label": "출석체크 랭킹",
                            "emoji": "🏆",
                            "style": discord.ButtonStyle.secondary,
                            "perm": PERM_USER,
                            "desc": "현재 서버 및 전체 서버 누적·연속 출석 순위표",
                            "cb": self._act_att_ranking,
                        },
                        {
                            "label": "D-Day 전광판",
                            "emoji": "📋",
                            "style": discord.ButtonStyle.primary,
                            "perm": PERM_USER,
                            "desc": "등록된 모든 D-Day 은하수 잔디 진행률 보드 · 지나간 디데이(추억 보관소)",
                            "cb": self._act_dday_list,
                        },
                        {
                            "label": "생일 전광판",
                            "emoji": "🎂",
                            "style": discord.ButtonStyle.secondary,
                            "perm": PERM_USER,
                            "desc": "다가오는 서버 멤버 생일 목록 확인 및 내 생일 등록(+500💎)",
                            "cb": self._act_birthday_board,
                        },
                        {
                            "label": "프로세카 미래시·이벤트",
                            "emoji": "🔭",
                            "style": discord.ButtonStyle.secondary,
                            "perm": PERM_USER,
                            "desc": "프로세카 한섭 미래시 캘린더 및 한섭/일섭 실시간 이벤트",
                            "cb": self._act_sekai_schedule_hub,
                        },
                    ],
                },
                {
                    "page_title": "🎵 음악 추천 · 플리 · 무드 라디오 · 음성 컨트롤",
                    "perm": PERM_USER,
                    "items": [
                        {
                            "label": "플리 스튜디오",
                            "emoji": "💿",
                            "style": discord.ButtonStyle.primary,
                            "perm": PERM_USER,
                            "desc": "유튜브·스포티파이·사클 플레이리스트 제작·가져오기·자동재생",
                            "cb": self._act_playlist_studio,
                        },
                        {
                            "label": "무드 음성 라디오",
                            "emoji": "📻",
                            "style": discord.ButtonStyle.success,
                            "perm": PERM_USER,
                            "desc": "로파이·프세카·새벽감성·시티팝·게임OST·피아노 음성 라디오",
                            "cb": self._act_mood_radio,
                        },
                        {
                            "label": "지금 음악추천",
                            "emoji": "🎧",
                            "style": discord.ButtonStyle.secondary,
                            "perm": PERM_USER,
                            "desc": "현재 시간대 감성에 어울리는 프로세카/보컬로이드 곡 즉시 선곡",
                            "cb": self._act_music_now,
                        },
                        {
                            "label": "내 애청곡 보관함",
                            "emoji": "❤️",
                            "style": discord.ButtonStyle.secondary,
                            "perm": PERM_USER,
                            "desc": "하트(❤️)로 스크랩한 추천 음악 목록 조회 및 셔플 감상",
                            "cb": self._act_music_vault,
                        },
                        {
                            "label": "즉석재생·리모컨·EQ",
                            "emoji": "🎛️",
                            "style": discord.ButtonStyle.secondary,
                            "perm": PERM_USER,
                            "desc": "즉석 곡 재생·예약, 실시간 대기열, 음성 리모컨, 배속(0.75x~2.0x), 음향효과(EQ), 헤드셋 제어",
                            "cb": self._act_music_voice_hub,
                        },
                        {
                            "label": "내 임시음성방 리모컨",
                            "emoji": "🎛️",
                            "style": discord.ButtonStyle.secondary,
                            "perm": PERM_USER,
                            "desc": "내가 방장인 임시음성방의 제목·인원·잠금·초대·강퇴 리모컨 호출",
                            "cb": self._act_my_temp_voice_remote,
                        },
                    ],
                },
                {
                    "page_title": "📊 서버 통계 · 파티 · 예약 이벤트 · 날씨 · 협동",
                    "perm": PERM_USER,
                    "items": [
                        {
                            "label": "실시간 서버통계",
                            "emoji": "📊",
                            "style": discord.ButtonStyle.primary,
                            "perm": PERM_USER,
                            "desc": "서버 전체 채널 기준 일간/주간 채팅량, 활성 채널 Top3, 음성 통화 현황 분석 (관리자 제외 채널 설정)",
                            "cb": self._act_server_stats,
                        },
                        {
                            "label": "채팅·음성 랭크",
                            "emoji": "🏆",
                            "style": discord.ButtonStyle.primary,
                            "perm": PERM_USER,
                            "desc": "내 채팅 횟수(도배 방지)·음성 시간·종합/채팅/음성 순위표 조회 및 관리자 제외 채널·카테고리 설정 (/랭크)",
                            "cb": self._act_activity_rank,
                        },
                        {
                            "label": "게임 파티모집",
                            "emoji": "🎮",
                            "style": discord.ButtonStyle.success,
                            "perm": PERM_USER,
                            "desc": "프로세카·원신·롤·발로란트 등 자유 양식 팀원 실시간 모집",
                            "cb": self._act_recruit,
                        },
                        {
                            "label": "예약 이벤트 RSVP",
                            "emoji": "🗓️",
                            "style": discord.ButtonStyle.primary,
                            "perm": PERM_USER,
                            "desc": "참가·보류·불참 신청표, 정원 대기열 자동승격, 15분 전 자동 리마인드",
                            "cb": self._act_guild_events,
                        },
                        {
                            "label": "실시간 날씨",
                            "emoji": "🌤️",
                            "style": discord.ButtonStyle.secondary,
                            "perm": PERM_USER,
                            "desc": "기상청/ECMWF 실시간 기온·체감온도·미세먼지·강수확률 조회",
                            "cb": self._act_weather,
                        },
                        {
                            "label": "협동 릴레이소설",
                            "emoji": "✍️",
                            "style": discord.ButtonStyle.secondary,
                            "perm": PERM_USER,
                            "desc": "한 줄씩 이어 쓰는 채널 협동 릴레이 소설 시작·이어쓰기·명작집",
                            "cb": self._act_relay_novel_hub,
                        },
                        {
                            "label": "봇 건의 & 피드백",
                            "emoji": "📬",
                            "style": discord.ButtonStyle.secondary,
                            "perm": PERM_USER,
                            "desc": "개발진/운영진에게 버그 제보·기능 제안 전달 (/건의 지원 · 이메일/봇DM 답장)",
                            "cb": self._act_suggestion,
                        },
                    ],
                },
            ],

            # ==========================================
            # 2. ⚙️ 고급 (Advanced) — 4 Pages (24 items)
            #    * 1~3페이지: 🛡️ 서버 관리자 전용
            #    * 4페이지: 👑 봇 주인 전용 (+ 호스트 상태)
            # ==========================================
            "advanced": [
                {
                    "page_title": "🛡️ [서버 관리자] 기능 ON/OFF · 자동역할 · 역할관리 · 공지 · 티켓 · 카운트다운",
                    "perm": PERM_ADMIN,
                    "items": [
                        {
                            "label": "서버 기능 ON/OFF",
                            "emoji": "🎛️",
                            "style": discord.ButtonStyle.success,
                            "perm": PERM_ADMIN,
                            "desc": "모듈별·세부 기능별 봇 기능 ON/OFF 토글 제어판 (기본OFF 제외 전체 ON · 봇주 기능 제외)",
                            "cb": self._act_admin_feature_toggle,
                        },
                        {
                            "label": "자동 역할 지급",
                            "emoji": "✨",
                            "style": discord.ButtonStyle.success,
                            "perm": PERM_ADMIN,
                            "desc": "신규 멤버 입장 시 자동 역할 부여(최대 10개) · 타역할 시 자동 회수/무역할 시 재지급 · 봇 포함 · 일괄 지급 (/자동역할)",
                            "cb": self._act_admin_auto_role,
                        },
                        {
                            "label": "역할 관리·전체지급",
                            "emoji": "🎭",
                            "style": discord.ButtonStyle.primary,
                            "perm": PERM_ADMIN,
                            "desc": "역할 전체 지급·전체 제거(/역할전체지급·/역할전체제거), 역할버튼 제작, 반응역할 스튜디오 통합 관리",
                            "cb": self._act_admin_role_hub,
                        },
                        {
                            "label": "스마트 공지발송",
                            "emoji": "📢",
                            "style": discord.ButtonStyle.primary,
                            "perm": PERM_ADMIN,
                            "desc": "테마 컬러·추천 템플릿·사전 미리보기 공지 작성",
                            "cb": self._act_admin_announce,
                        },
                        {
                            "label": "1:1 문의티켓 설정",
                            "emoji": "🎫",
                            "style": discord.ButtonStyle.primary,
                            "perm": PERM_ADMIN,
                            "desc": "1:1 비공개 문의 티켓 패널 설치·담당자 역할 설정·내역 조회",
                            "cb": self._act_admin_ticket_hub,
                        },
                        {
                            "label": "실시간 카운트다운",
                            "emoji": "⏳",
                            "style": discord.ButtonStyle.success,
                            "perm": PERM_ADMIN,
                            "desc": "시험·방송·내전 실시간 카운트다운 타이머 임베드 발행 및 종료 알림",
                            "cb": self._act_admin_countdown,
                        },
                    ],
                },
                {
                    "page_title": "🛡️ [서버 관리자] 음성방 · 고정글 · 보안 · 업스케일 · 감사로그",
                    "perm": PERM_ADMIN,
                    "items": [
                        {
                            "label": "임시음성방 설정",
                            "emoji": "🔊",
                            "style": discord.ButtonStyle.primary,
                            "perm": PERM_ADMIN,
                            "desc": "카테고리 지정 자동채널 생성 및 자동생성 트리거 채널 추가·관리",
                            "cb": self._act_admin_temp_voice,
                        },
                        {
                            "label": "자동 고정메시지",
                            "emoji": "📌",
                            "style": discord.ButtonStyle.primary,
                            "perm": PERM_ADMIN,
                            "desc": "채널 하단에 항상 유지되는 안내 고정 메시지(전용 웹훅 무로시 발송 · 웹훅 관리 권한 필요 · 임베드 ON/OFF·개수·대기초·색상) 관리",
                            "cb": self._act_admin_sticky_hub,
                        },
                        {
                            "label": "SNS 링크보정 설정",
                            "emoji": "🔗",
                            "style": discord.ButtonStyle.secondary,
                            "perm": PERM_ADMIN,
                            "desc": "X/인스타/픽시브 임베드 보정 및 추적 파라미터 제거 설정",
                            "cb": self._act_admin_link_fix,
                        },
                        {
                            "label": "레이드 비상방어",
                            "emoji": "🚨",
                            "style": discord.ButtonStyle.danger,
                            "perm": PERM_ADMIN,
                            "desc": "동시 입장(Raid) 자동 감지 및 서버 긴급 잠금(Lockdown)",
                            "cb": self._act_admin_raid_def,
                        },
                        {
                            "label": "이모지 업스케일",
                            "emoji": "🔍",
                            "style": discord.ButtonStyle.secondary,
                            "perm": PERM_ADMIN,
                            "desc": "커스텀 이모지 160px Lanczos3 WebP 자동 업스케일 ON/OFF",
                            "cb": self._act_admin_emoji_upscale,
                        },
                        {
                            "label": "실시간 감사로그",
                            "emoji": "📜",
                            "style": discord.ButtonStyle.secondary,
                            "perm": PERM_ADMIN,
                            "desc": "7대 카테고리별 감사 로그 채널·ON/OFF·35개 세부 항목 설정 (삭제 원본·상세 사유 복원)",
                            "cb": self._act_admin_audit_log,
                        },
                        {
                            "label": "채팅 내역 아카이브",
                            "emoji": "🗃️",
                            "style": discord.ButtonStyle.secondary,
                            "perm": PERM_ADMIN,
                            "desc": "[서버 관리자 전용] 실시간/아카이브(삭제된 채널 포함) 추출·채널 삭제 자동백업·기존 감사로그 역추출",
                            "cb": self._act_admin_chat_archive,
                        },
                    ],
                },
                {
                    "page_title": "🛡️ [서버 관리자] 환영배너 · 메시지 청소 · 잠수 감사 · 스케줄 · 데이터 초기화",
                    "perm": PERM_ADMIN,
                    "items": [
                        {
                            "label": "환영/작별 배너 설정",
                            "emoji": "👋",
                            "style": discord.ButtonStyle.success,
                            "perm": PERM_ADMIN,
                            "desc": "신규 멤버 입장/퇴장 PNG 배너 카드 · 임베드 제목 커스텀/숨김 · 카드 문구 · 자동 역할 설정",
                            "cb": self._act_admin_welcome,
                        },
                        {
                            "label": "채널 메시지청소",
                            "emoji": "🧹",
                            "style": discord.ButtonStyle.primary,
                            "perm": PERM_ADMIN,
                            "desc": "채널 메시지를 개수·키워드·봇·미디어·특정유저 조건으로 일괄 삭제",
                            "cb": self._act_admin_purge,
                        },
                        {
                            "label": "비활성 멤버감사",
                            "emoji": "👻",
                            "style": discord.ButtonStyle.secondary,
                            "perm": PERM_ADMIN,
                            "desc": "최근 7~90일간 출석·채팅 기록이 없는 잠수 멤버 스캔",
                            "cb": self._act_admin_inactive,
                        },
                        {
                            "label": "D-Day & 채널 설정",
                            "emoji": "📅",
                            "style": discord.ButtonStyle.primary,
                            "perm": PERM_ADMIN,
                            "desc": "새 D-Day·전광판 채널 추가, 카테고리/9시 알림채널 설정, 삭제",
                            "cb": self._act_admin_dday_hub,
                        },
                        {
                            "label": "음악 스케줄러 설정",
                            "emoji": "🌅",
                            "style": discord.ButtonStyle.secondary,
                            "perm": PERM_ADMIN,
                            "desc": "오전 7시 모닝 음악추천 채널·장르 및 맞춤 시간 음악알람 설정",
                            "cb": self._act_admin_music_sched_hub,
                        },
                        {
                            "label": "서버 데이터초기화",
                            "emoji": "⚠️",
                            "style": discord.ButtonStyle.danger,
                            "perm": PERM_ADMIN,
                            "desc": "서버 D-Day/음악 · 프로세카 · 원신 · 스타레일 데이터 초기화",
                            "cb": self._act_admin_reset_hub,
                        },
                    ],
                },
                {
                    "page_title": "👑 [봇 주인 전용] 글로벌 픽업 · VM 터미널 · GitHub 연동 · 봇 상태 · DB 백업",
                    "perm": PERM_OWNER,
                    "items": [
                        {
                            "label": "[봇주인] 프로세카 픽업",
                            "emoji": "🎯",
                            "style": discord.ButtonStyle.danger,
                            "perm": PERM_OWNER,
                            "desc": "한섭 실시간 이벤트 픽업 자동 연동 및 페스/생일/수동 픽업 제어",
                            "cb": self._act_owner_sekai_pickup_hub,
                        },
                        {
                            "label": "[봇주인] 원신 픽업",
                            "emoji": "🌠",
                            "style": discord.ButtonStyle.danger,
                            "perm": PERM_OWNER,
                            "desc": "원신 기원 KST 2시간 자동 로테이션 및 수동 배너 픽업 제어",
                            "cb": self._act_owner_gi_pickup_hub,
                        },
                        {
                            "label": "[봇주인] 스타레일 픽업",
                            "emoji": "🚄",
                            "style": discord.ButtonStyle.danger,
                            "perm": PERM_OWNER,
                            "desc": "스타레일 워프 KST 2시간 자동 로테이션 및 수동 픽업 제어",
                            "cb": self._act_owner_hsr_pickup_hub,
                        },
                        {
                            "label": "[봇주인] 낚시 배너",
                            "emoji": "🎣",
                            "style": discord.ButtonStyle.danger,
                            "perm": PERM_OWNER,
                            "desc": "낚시터 글로벌 출조 배너 KST 2시간 자동 로테이션 및 전천후·성급UP·대물변이 제어",
                            "cb": self._act_owner_fishing_banner_hub,
                        },
                        {
                            "label": "[봇주인] 터미널·GitHub",
                            "emoji": "🖥️",
                            "style": discord.ButtonStyle.danger,
                            "perm": PERM_OWNER,
                            "desc": "VM 서버 터미널 로그(상세/요약 버전) 및 GitHub 배포알림 채널 연동",
                            "cb": self._act_owner_terminal_hub,
                        },
                        {
                            "label": "[봇주인] 백업 & 동기화",
                            "emoji": "💾",
                            "style": discord.ButtonStyle.danger,
                            "perm": PERM_OWNER,
                            "desc": "전체 DB / 서버 구조 JSON 백업 및 슬래시 명령어 즉시 동기화",
                            "cb": self._act_owner_backup_sync_hub,
                        },
                        {
                            "label": "[봇주인] 봇 상태 진단",
                            "emoji": "🤖",
                            "style": discord.ButtonStyle.danger,
                            "perm": PERM_OWNER,
                            "desc": "봇 호스트 RAM, CPU, 디스크, 핑, 업타임 상태 진단 (상세/요약 버전)",
                            "cb": self._act_bot_host_status,
                        },
                    ],
                },
            ],

            # ==========================================
            # 3. 🎮 미니게임 (Minigames) — 4 Pages (24 items)
            # ==========================================
            "minigame": [
                {
                    "page_title": "🎤 프로젝트 세카이 가챠 & 세카이 컨텐츠",
                    "perm": PERM_USER,
                    "items": [
                        {
                            "label": "프로세카 10회 뽑기",
                            "emoji": "🌈",
                            "style": discord.ButtonStyle.success,
                            "perm": PERM_USER,
                            "desc": "한섭 10연차 (사전등록 ★1 지급 · 50/100pt 게이지 · 200배지 천장 · 특훈 전/후 전환)",
                            "cb": self._act_sekai_pull_10,
                        },
                        {
                            "label": "가챠등록·천장·셀렉트",
                            "emoji": "🔮",
                            "style": discord.ButtonStyle.primary,
                            "perm": PERM_USER,
                            "desc": "사전등록(★1 지급) · 단차 · 200배지 천장 · 셀렉트(특수티켓) · 캐랭 · 운명 · 연습",
                            "cb": self._act_sekai_pull_hub,
                        },
                        {
                            "label": "세카이 라이브",
                            "emoji": "⚔️",
                            "style": discord.ButtonStyle.success,
                            "perm": PERM_USER,
                            "desc": "5인 유닛 덱 & 3D 의상 시너지 라이브 플레이 (전체 랭크 상승 · 스탬프 보상)",
                            "cb": self._act_sekai_live,
                        },
                        {
                            "label": "마스터 랭크 돌파",
                            "emoji": "🏆",
                            "style": discord.ButtonStyle.primary,
                            "perm": PERM_USER,
                            "desc": "중복 카드(0💎)·크리스탈 마스터 랭크(✦1~5) 돌파 & 특훈 전·후 감상 · 헤어 해금",
                            "cb": self._act_sekai_master_rank,
                        },
                        {
                            "label": "3D 의상실 & 헤어",
                            "emoji": "👗",
                            "style": discord.ButtonStyle.secondary,
                            "perm": PERM_USER,
                            "desc": "캐릭터별 3D 의상 착용, 어나더 컬러·특훈 전/후 전환 및 새 의상 제작(300💎)",
                            "cb": self._act_sekai_wardrobe,
                        },
                        {
                            "label": "마이세카이 미니룸",
                            "emoji": "🏠",
                            "style": discord.ButtonStyle.secondary,
                            "perm": PERM_USER,
                            "desc": "세카이 미니룸 테마·가구 배치, 오시 액자(특훈 전/후) 및 출석 추가 크리스탈 보너스",
                            "cb": self._act_sekai_myroom,
                        },
                    ],
                },
                {
                    "page_title": "🌠 원신 기원 & 🚄 붕괴: 스타레일 워프",
                    "perm": PERM_USER,
                    "items": [
                        {
                            "label": "원신 10회 기원",
                            "emoji": "🌠",
                            "style": discord.ButtonStyle.primary,
                            "perm": PERM_USER,
                            "desc": "원신 캐릭터 이벤트 기원 10연차 즉시 실행 (90천장·별빛 포착)",
                            "cb": self._act_gi_pull_10,
                        },
                        {
                            "label": "원신 배너·무기·성유물",
                            "emoji": "🧭",
                            "style": discord.ButtonStyle.primary,
                            "perm": PERM_USER,
                            "desc": "캐릭터①② · 무기(운명의궤도) · 성유물 · 상시 · 리세마라 연습 기원 허브",
                            "cb": self._act_gi_banner_hub,
                        },
                        {
                            "label": "원신 페이몬 상점",
                            "emoji": "🧚",
                            "style": discord.ButtonStyle.secondary,
                            "perm": PERM_USER,
                            "desc": "스타라이트 월간 ★4 캐릭터·무기 및 스타더스트 인연·경험치 교환",
                            "cb": self._act_gi_shop,
                        },
                        {
                            "label": "스타레일 10회 워프",
                            "emoji": "🚆",
                            "style": discord.ButtonStyle.primary,
                            "perm": PERM_USER,
                            "desc": "붕괴: 스타레일 캐릭터 이벤트 워프 10연차 즉시 실행",
                            "cb": self._act_hsr_warp_10,
                        },
                        {
                            "label": "스타레일 배너·광추·유물",
                            "emoji": "🎁",
                            "style": discord.ButtonStyle.primary,
                            "perm": PERM_USER,
                            "desc": "캐릭터①② · 광추 · 터널유물 · 상시(300선택) · 리세마라 연습 워프 허브",
                            "cb": self._act_hsr_banner_hub,
                        },
                        {
                            "label": "스타레일 상점",
                            "emoji": "🛍️",
                            "style": discord.ButtonStyle.secondary,
                            "perm": PERM_USER,
                            "desc": "스타라이트 교환(5성 광추), 헤르타의 상점(채권 광추·중첩기), 잔화 교환",
                            "cb": self._act_hsr_shop,
                        },
                    ],
                },
                {
                    "page_title": "🎣 통합 낚시 (36,700종) & 🌾 농장·펫·요리 생활",
                    "perm": PERM_USER,
                    "items": [
                        {
                            "label": "낚시 출조 (3대수역)",
                            "emoji": "🎣",
                            "style": discord.ButtonStyle.success,
                            "perm": PERM_USER,
                            "desc": "🏞️호수·🌊강·⚓바다 13개 세부 수역 출조 & 입질 타이밍 미니게임",
                            "cb": self._act_fishing_cast,
                        },
                        {
                            "label": "주말·제철 낚시대회",
                            "emoji": "🏅",
                            "style": discord.ButtonStyle.primary,
                            "perm": PERM_USER,
                            "desc": "실시간 낚시 토너먼트 순위표 & 계절 한정 제철 어종 보너스 확인",
                            "cb": self._act_fishing_tourney,
                        },
                        {
                            "label": "내 프라이빗 수족관",
                            "emoji": "🐠",
                            "style": discord.ButtonStyle.secondary,
                            "perm": PERM_USER,
                            "desc": "포획한 대물을 어항에 전시하고 시간당 낚시 골드(🪙) 패시브 수익 수확",
                            "cb": self._act_fishing_aquarium,
                        },
                        {
                            "label": "낚시 장비·미끼상점",
                            "emoji": "🛒",
                            "style": discord.ButtonStyle.secondary,
                            "perm": PERM_USER,
                            "desc": "낚싯대 6티어·릴 5티어 업그레이드, 특급 미끼 및 어항 확장권 구매",
                            "cb": self._act_fishing_shop,
                        },
                        {
                            "label": "생활 통합 대시보드",
                            "emoji": "🌿",
                            "style": discord.ButtonStyle.success,
                            "perm": PERM_USER,
                            "desc": "개인 농장 · 서버 공동농장 · 펫 돌보기 · 생선 요리 통합 현황판",
                            "cb": self._act_life_dashboard,
                        },
                        {
                            "label": "농장·공동농장·펫·요리",
                            "emoji": "🌾",
                            "style": discord.ButtonStyle.primary,
                            "perm": PERM_USER,
                            "desc": "개인농장 · 서버 공동농장 · 6종 펫 육성 · 생선 요리 · 활성 버프 허브",
                            "cb": self._act_life_personal_hub,
                        },
                    ],
                },
                {
                    "page_title": "👶 타인의 삶 & 🎲 캐주얼 미니게임 · 통합 도감/랭킹",
                    "perm": PERM_USER,
                    "items": [
                        {
                            "label": "타인의 삶 플레이",
                            "emoji": "👶",
                            "style": discord.ButtonStyle.success,
                            "perm": PERM_USER,
                            "desc": "타인의 일생을 살아가는 스토리 시뮬레이션",
                            "cb": self._act_other_life_play,
                        },
                        {
                            "label": "타인의 삶 엔딩도감",
                            "emoji": "📜",
                            "style": discord.ButtonStyle.secondary,
                            "perm": PERM_USER,
                            "desc": "해금한 멀티 엔딩 도감 수집률 및 내가 살아온 인생 연대기 아카이브",
                            "cb": self._act_other_life_codex,
                        },
                        {
                            "label": "실시간 끝말잇기",
                            "emoji": "🔤",
                            "style": discord.ButtonStyle.primary,
                            "perm": PERM_USER,
                            "desc": "표준 두음법칙이 자동 적용되는 1:1 / 멀티 단어 배틀 (+80💎 · 일 3회)",
                            "cb": self._act_word_chain,
                        },
                        {
                            "label": "스릴 러시안룰렛",
                            "emoji": "🔫",
                            "style": discord.ButtonStyle.danger,
                            "perm": PERM_USER,
                            "desc": "6연발 실린더 무료 벌칙 서바이벌 파티 게임 (재화 베팅 없음)",
                            "cb": self._act_roulette,
                        },
                        {
                            "label": "통합 도감 & 확률표",
                            "emoji": "📖",
                            "style": discord.ButtonStyle.primary,
                            "perm": PERM_USER,
                            "desc": "프로세카 · 원신 · 스타레일 · 낚시 · 타인의삶 도감 및 확률표 허브",
                            "cb": self._act_pokedex_hub,
                        },
                        {
                            "label": "통합 랭킹 보드",
                            "emoji": "🏆",
                            "style": discord.ButtonStyle.primary,
                            "perm": PERM_USER,
                            "desc": "가챠 · 원신 · 스타레일 · 낚시 · 타인의삶 · 순자산 서버 랭킹 허브",
                            "cb": self._act_ranking_hub,
                        },
                    ],
                },
            ],

            # ==========================================
            # 4. 👤 개인 (Personal) — 4 Pages (25 items)
            # ==========================================
            "personal": [
                {
                    "page_title": "🪪 내 프로필 · 오시 · 칭호/배지 · 크리스탈 송금",
                    "perm": PERM_USER,
                    "items": [
                        {
                            "label": "통합 PNG 프로필카드",
                            "emoji": "🪪",
                            "style": discord.ButtonStyle.success,
                            "perm": PERM_USER,
                            "desc": "프로세카·원신·스타레일·낚시·생활·칭호·배지 PNG 카드 발급 · 3대 가챠 성적표 · 카드 커스텀",
                            "cb": self._act_profile_card_png,
                        },
                        {
                            "label": "프로세카 내 프로필",
                            "emoji": "🎸",
                            "style": discord.ButtonStyle.primary,
                            "perm": PERM_USER,
                            "desc": "오시 일러스트(특훈 전/후), 5인 덱, 마이세카이, 라이브·전체 랭크 종합 프로필",
                            "cb": self._act_sekai_profile,
                        },
                        {
                            "label": "최애(오시) 설정",
                            "emoji": "💖",
                            "style": discord.ButtonStyle.primary,
                            "perm": PERM_USER,
                            "desc": "26인 프로세카 캐릭터 중 내 대표 오시 캐릭터를 드롭다운으로 설정",
                            "cb": self._act_oshi_setup,
                        },
                        {
                            "label": "칭호 상점 & 배지",
                            "emoji": "🏷️",
                            "style": discord.ButtonStyle.secondary,
                            "perm": PERM_USER,
                            "desc": "한정 칭호 구매·장착 및 업적 자동 해금 배지 쇼케이스 열람",
                            "cb": self._act_title_shop,
                        },
                        {
                            "label": "크리스탈 송금",
                            "emoji": "💸",
                            "style": discord.ButtonStyle.secondary,
                            "perm": PERM_USER,
                            "desc": "서버 멤버를 선택해 보유 크리스탈 송금 (수수료 5% · 일일 5,000💎)",
                            "cb": self._act_crystal_transfer,
                        },
                        {
                            "label": "내 디스코드 정보",
                            "emoji": "📊",
                            "style": discord.ButtonStyle.secondary,
                            "perm": PERM_USER,
                            "desc": "내 디스코드 가입일, 서버 입장 순번(#N번째), 보유 역할, 활동량 조회",
                            "cb": self._act_user_info,
                        },
                    ],
                },
                {
                    "page_title": "🎒 4대 게임 개인 보관함 · 덱/파티 편성 · 카드 강화",
                    "perm": PERM_USER,
                    "items": [
                        {
                            "label": "프로세카 보관함",
                            "emoji": "🎒",
                            "style": discord.ButtonStyle.primary,
                            "perm": PERM_USER,
                            "desc": "보유 카드 조회(★3·★4 기본 특훈 전 · 특훈 전/후 버튼 전환 · ★3 우선 정렬 · 🔒잠금)",
                            "cb": self._act_sekai_inv,
                        },
                        {
                            "label": "중복카드 선택·일괄환전",
                            "emoji": "💎",
                            "style": discord.ButtonStyle.success,
                            "perm": PERM_USER,
                            "desc": "2장 이상 중복 보유 카드(원본·잠금 제외) 중 원하는 카드만 다중 선택하거나 전체 일괄 환전",
                            "cb": self._act_sekai_dup_convert,
                        },
                        {
                            "label": "5인 덱 & 카드강화",
                            "emoji": "🎴",
                            "style": discord.ButtonStyle.primary,
                            "perm": PERM_USER,
                            "desc": "내 프로세카 5인 유닛 덱 현황 확인 및 보유 카드 레벨업 강화",
                            "cb": self._act_sekai_deck_hub,
                        },
                        {
                            "label": "원신 보관함 & 파티",
                            "emoji": "🌠",
                            "style": discord.ButtonStyle.secondary,
                            "perm": PERM_USER,
                            "desc": "원신 보유 캐릭터·무기·성유물 육성 및 4인 원소 공명 파티 편성",
                            "cb": self._act_gi_personal_hub,
                        },
                        {
                            "label": "스타레일 보관함·편대",
                            "emoji": "🚄",
                            "style": discord.ButtonStyle.secondary,
                            "perm": PERM_USER,
                            "desc": "스타레일 보유 캐릭터·광추·유물 육성 및 4인 개척 편대 시너지 편성",
                            "cb": self._act_hsr_personal_hub,
                        },
                        {
                            "label": "낚시 가방 & 퀘스트",
                            "emoji": "👜",
                            "style": discord.ButtonStyle.secondary,
                            "perm": PERM_USER,
                            "desc": "포획한 물고기 보관함 판매·잠금 및 일일 낚시 의뢰 3종 보상 수령",
                            "cb": self._act_fishing_personal_hub,
                        },
                    ],
                },
                {
                    "page_title": "🌱 목표·스터디 · 🍽️ 식사추천 · 개인 일정·파트너",
                    "perm": PERM_USER,
                    "items": [
                        {
                            "label": "오늘목표 & 은하수잔디",
                            "emoji": "🌱",
                            "style": discord.ButtonStyle.success,
                            "perm": PERM_USER,
                            "desc": "오늘의 할 일(To-Do) · 반복 할 일 루틴 관리 및 최근 7일 은하수 잔디 보드",
                            "cb": self._act_todo_grass,
                        },
                        {
                            "label": "뽀모도로 집중모드",
                            "emoji": "⏳",
                            "style": discord.ButtonStyle.primary,
                            "perm": PERM_USER,
                            "desc": "집중/휴식 스터디 타이머 실행 및 음성채널 자동 음소거 제어",
                            "cb": self._act_pomodoro,
                        },
                        {
                            "label": "하드코어 스터디",
                            "emoji": "🔥",
                            "style": discord.ButtonStyle.danger,
                            "perm": PERM_USER,
                            "desc": "50분 집중/10분 휴식 음성 안내 사이클 & 은하수 보라잔디(🟪) 획득",
                            "cb": self._act_hardcore_study,
                        },
                        {
                            "label": "개인 스마트 알림예약",
                            "emoji": "⏰",
                            "style": discord.ButtonStyle.secondary,
                            "perm": PERM_USER,
                            "desc": "지정한 시각이나 N분 뒤에 개인 알림 발송 및 통합 개인 DM 알림 설정",
                            "cb": self._act_reminder_hub,
                        },
                        {
                            "label": "나만의 비밀 D-Day",
                            "emoji": "🔒",
                            "style": discord.ButtonStyle.secondary,
                            "perm": PERM_USER,
                            "desc": "나만 볼 수 있는 비공개 개인 D-Day 및 목표일 오전 9시 타임캡슐",
                            "cb": self._act_secret_dday,
                        },
                        {
                            "label": "내 생일 & 파트너",
                            "emoji": "💑",
                            "style": discord.ButtonStyle.primary,
                            "perm": PERM_USER,
                            "desc": "내 생일 등록/수정(+500💎) 및 연인·친구 파트너 공동 D-Day·공유음악",
                            "cb": self._act_bday_partner_hub,
                        },
                        {
                            "label": "아침·점심·저녁 추천",
                            "emoji": "🍽️",
                            "style": discord.ButtonStyle.success,
                            "perm": PERM_USER,
                            "desc": "한국에서 먹을 수 있는 메뉴를 아침·점심·저녁별로 조건 없이 균등 무작위 추천",
                            "cb": self._act_meal_recommendation,
                        },
                    ],
                },
                {
                    "page_title": "☀️ 일일 루틴 · 주간 미션 · 환전소 · 쇼케이스 · 즉석 대전",
                    "perm": PERM_USER,
                    "items": [
                        {
                            "label": "오늘의 일일 루틴",
                            "emoji": "☀️",
                            "style": discord.ButtonStyle.success,
                            "perm": PERM_USER,
                            "desc": "출석·낚시 의뢰·농장·공동농장·목표 일괄 수령 · 주간추첨 · 개인 알림 설정",
                            "cb": self._act_daily_routine,
                        },
                        {
                            "label": "통합 주간 미션",
                            "emoji": "🎯",
                            "style": discord.ButtonStyle.primary,
                            "perm": PERM_USER,
                            "desc": "주간 출석·낚시·농장·도감 미션 달성률 확인 및 주간 완주 보너스(3개 이상) 수령",
                            "cb": self._act_weekly_missions,
                        },
                        {
                            "label": "골드⇄크리스탈 환전",
                            "emoji": "💱",
                            "style": discord.ButtonStyle.primary,
                            "perm": PERM_USER,
                            "desc": "낚시 골드(500🪙➔100💎) · 크리스탈(100💎➔450🪙) 일일 한도 안전 환전소",
                            "cb": self._act_currency_exchange,
                        },
                        {
                            "label": "내 수집품 쇼케이스",
                            "emoji": "🏆",
                            "style": discord.ButtonStyle.secondary,
                            "perm": PERM_USER,
                            "desc": "프로세카 5인 덱 · 원신/스타레일 파티 · 수족관 대물 · 타인의 삶 통합 자랑 카드",
                            "cb": self._act_showcase,
                        },
                        {
                            "label": "파트너 농장 물주기",
                            "emoji": "💑",
                            "style": discord.ButtonStyle.secondary,
                            "perm": PERM_USER,
                            "desc": "파트너의 개인 농장에 대신 물을 주고 양쪽 모두 우정 보너스(+50💎·+100🪙) 획득",
                            "cb": self._act_partner_farm_water,
                        },
                        {
                            "label": "즉석 미니 대전",
                            "emoji": "🎲",
                            "style": discord.ButtonStyle.success,
                            "perm": PERM_USER,
                            "desc": "채널 멤버들과 바로 즐기는 주사위 · 초성 퀴즈 · OX 퀴즈 · 숫자 야구 · 라이어 게임 · 스피드 빙고",
                            "cb": self._act_mini_battle_hub,
                        },
                    ],
                },
            ],
        }

    # ----------------------------------------------------
    # 🔢 통합 페이지네이션 인덱스 계산 헬퍼 (총 15페이지)
    # ----------------------------------------------------
    def _get_flat_pages(self) -> List[Tuple[str, int]]:
        flat: List[Tuple[str, int]] = []
        for cat_k in CATEGORY_ORDER:
            pages = self._pages_cache.get(cat_k, [])
            for p_idx in range(len(pages)):
                flat.append((cat_k, p_idx))
        return flat

    def _get_global_page_info(self, category: str, page: int) -> Tuple[int, int]:
        flat = self._get_flat_pages()
        total = len(flat)
        try:
            idx = flat.index((category, page))
            return idx + 1, total
        except ValueError:
            return 1, total

    def _step_global_page(self, delta: int):
        flat = self._get_flat_pages()
        if not flat:
            return
        if self.current_category == "home":
            target_idx = 0 if delta > 0 else (len(flat) - 1)
        else:
            try:
                cur_idx = flat.index((self.current_category, self.current_page))
            except ValueError:
                cur_idx = 0
            target_idx = (cur_idx + delta) % len(flat)
        self.current_category, self.current_page = flat[target_idx]
        self.sub_mode = None

    # ----------------------------------------------------
    # 🧩 동적 UI 컴포넌트 빌더 (1단계 홈 / 2단계 카테고리 / 3단계 세부패널)
    # ----------------------------------------------------
    def refresh_components(self):
        self.clear_items()
        caller_tier = detect_user_perm_tier_sync(self.user, self.guild)

        # [3단계] 세부 제어판(Sub-View) 활성 상태
        if self.sub_mode is not None:
            self._build_sub_mode_components(caller_tier)
            return

        # [1단계] /설정 홈 화면 (4대 메인 카테고리 버튼 + 개인 커스텀 단축바 + 통합 페이지네이션)
        if self.current_category == "home":
            # Row 0: 일반, 고급, 미니게임, 개인 (핵심 4대 버튼)
            btn_gen = discord.ui.Button(
                label="일반",
                emoji="🌐",
                style=discord.ButtonStyle.primary,
                row=0,
                custom_id="norosi:Settings:cat_general",
            )
            btn_gen.callback = self._make_cat_enter_cb("general")
            self.add_item(btn_gen)

            adv_style = discord.ButtonStyle.danger if caller_tier in (PERM_ADMIN, PERM_OWNER) else discord.ButtonStyle.secondary
            btn_adv = discord.ui.Button(
                label="고급",
                emoji="⚙️",
                style=adv_style,
                row=0,
                custom_id="norosi:Settings:cat_advanced",
            )
            btn_adv.callback = self._make_cat_enter_cb("advanced")
            self.add_item(btn_adv)

            btn_mini = discord.ui.Button(
                label="게임",
                emoji="🎮",
                style=discord.ButtonStyle.success,
                row=0,
                custom_id="norosi:Settings:cat_minigame",
            )
            btn_mini.callback = self._make_cat_enter_cb("minigame")
            self.add_item(btn_mini)

            btn_pers = discord.ui.Button(
                label="개인",
                emoji="👤",
                style=discord.ButtonStyle.primary,
                row=0,
                custom_id="norosi:Settings:cat_personal",
            )
            btn_pers.callback = self._make_cat_enter_cb("personal")
            self.add_item(btn_pers)

            # Row 1: 개인 커스텀 즐겨찾기 단축바 (기본 5종, 유저별 최대 5개 자유 편집 가능)
            uid = self.user.id if self.user else 0
            shortcut_keys = core.get_user_home_shortcuts(
                self.data, uid, valid_keys=HOME_SHORTCUT_KEYS
            )
            for s_key in shortcut_keys[:5]:
                s_meta = HOME_SHORTCUT_MAP.get(s_key)
                if not s_meta:
                    continue
                q_cb = getattr(self, s_meta["cb_name"], None)
                if not q_cb:
                    continue
                is_sc_on, _ = self._is_callback_enabled_in_guild(q_cb)
                short_sc = s_meta.get("short") or _compact_btn_label(s_meta["label"], max_units=6)
                sc_label = short_sc
                sc_style = s_meta["style"] if is_sc_on else discord.ButtonStyle.secondary
                qb = discord.ui.Button(
                    label=sc_label[:80],
                    style=sc_style,
                    row=1,
                    custom_id=f"norosi:Settings:q_{s_key}",
                )
                qb.callback = self._wrap_feature_guard(q_cb, s_meta["label"])
                self.add_item(qb)

            # Row 2: 최근 사용 기능 추천(최대 5종) + 올인원 빠른 실행 셀렉터 (총 25개 제한 준수)
            tier_rank = {PERM_USER: 0, PERM_ADMIN: 1, PERM_OWNER: 2}
            caller_rank = tier_rank.get(caller_tier, 0)
            recent_opts: List[discord.SelectOption] = []
            for r_cb in core.get_user_recent_dashboard_features(self.data, uid, limit=5):
                r_item = self._find_catalog_item_by_cb_name(r_cb)
                if not r_item:
                    continue
                if caller_rank < tier_rank.get(r_item.get("perm", PERM_USER), 0):
                    continue
                is_r_on, _ = self._is_callback_enabled_in_guild(r_item.get("cb"))
                if not is_r_on:
                    continue
                recent_opts.append(
                    discord.SelectOption(
                        label=f"🕘 [최근] {r_item['emoji']} {r_item['label']}"[:100],
                        value=f"recent:{r_cb}"[:100],
                        description=f"최근 사용 · {r_item.get('desc', '')}"[:100],
                    )
                )

            static_opts = [
                discord.SelectOption(label="🔍 통합 기능 검색 (키워드 점프)", value="feature_search", description="키워드로 90+ 기능 즉시 실행"),
                discord.SelectOption(label="🎛️ [관리자] 서버 기능 ON/OFF 제어판", value="admin_feature_toggle", description="모듈·세부 기능 ON/OFF (기본OFF 제외 전체ON)"),
                discord.SelectOption(label="⭐ 홈 즐겨찾기 단축바 편집", value="home_shortcuts", description="홈 버튼 5개 커스텀"),
                discord.SelectOption(label="🏅 내 업적 & 뱃지 (13종)", value="achievements", description="크로스 기능 업적 달성 현황"),
                discord.SelectOption(label="📅 D-Day 채널·알림·보관소 설정", value="admin_dday", description="전광판 채널·카테고리·9시 알림·보관소"),
                discord.SelectOption(label="📻 무드 음성 라디오", value="mood_radio", description="6대 분위기 BGM"),
                discord.SelectOption(label="🗓️ 예약 이벤트 신청표", value="guild_events", description="RSVP·대기열·알림"),
                discord.SelectOption(label="🏆 전 분야 통합 랭킹", value="ranking_hub", description="8대 순위표"),
                discord.SelectOption(label="📅 출석체크 랭킹", value="att_rank"),
                discord.SelectOption(label="🎤 프로세카 가챠 랭킹", value="sekai_rank"),
                discord.SelectOption(label="🌠 원신 수집 랭킹", value="gi_rank"),
                discord.SelectOption(label="🚄 스타레일 워프 랭킹", value="hsr_rank"),
                discord.SelectOption(label="🎣 낚시 대물·대회 랭킹", value="fish_rank"),
                discord.SelectOption(label="👶 타인의 삶 엔딩 랭킹", value="ol_rank"),
                discord.SelectOption(label="🏦 통합 순자산 랭킹", value="eco_rank"),
                discord.SelectOption(label="📖 5대 통합 도감·확률표", value="pokedex_hub"),
                discord.SelectOption(label="🎒 프로세카 카드 보관함", value="sekai_inv"),
                discord.SelectOption(label="👗 캐릭터 3D 의상실", value="sekai_costume"),
                discord.SelectOption(label="⚔️ 세카이 협동 라이브", value="sekai_live"),
                discord.SelectOption(label="💿 플레이리스트 스튜디오", value="music_pl"),
                discord.SelectOption(label="🤖 봇 초대 & 서포트 서버 (/초대)", value="invite", description="외부 서버 초대 링크 및 공식 서포트 안내"),
                discord.SelectOption(label="📜 이용약관 · 개인정보 처리방침 (/약관)", value="terms", description="약관 · 개인정보 · 비공식 팬 시뮬레이터 면책"),
                discord.SelectOption(label="🗑️ 내 데이터 영구 삭제 (/데이터삭제)", value="data_delete", description="내 모든 프로필·보관함 데이터 즉시 파기"),
                discord.SelectOption(label="💖 팀 봉화 후원하기 (/후원)", value="sponsor", description="순수 자발적 후원 · 전용 치장 칭호/배지"),
            ]
            core_tail_values = {"invite", "terms", "data_delete", "sponsor"}
            head_static = [o for o in static_opts if o.value not in core_tail_values]
            tail_static = [o for o in static_opts if o.value in core_tail_values]
            # 항상 하단 필수 4종(초대/약관/데이터삭제/후원)을 보존하면서 25개 제한 준수
            merged_budget = max(0, 25 - len(tail_static))
            combined_opts = (recent_opts + head_static)[:merged_budget] + tail_static
            quick_sel = discord.ui.Select(
                placeholder="🔍 최근 사용 · 빠른 실행 · 랭킹 · 도감 · 약관/초대...",
                custom_id="norosi:Settings:quick_jump_select",
                row=2,
                options=combined_opts[:25],
            )
            quick_sel.callback = self._on_home_quick_jump_selected
            self.add_item(quick_sel)

            # Row 3: 통합 페이지네이션 시작 바 + 도움말 + 새로고침
            flat_total = len(self._get_flat_pages())
            prev_btn = discord.ui.Button(
                label="◀",
                style=discord.ButtonStyle.secondary,
                row=3,
                custom_id="norosi:Settings:nav_prev",
            )
            prev_btn.callback = self._on_prev_page_clicked
            self.add_item(prev_btn)

            ind_btn = discord.ui.Button(
                label=f"홈 {flat_total}p",
                style=discord.ButtonStyle.secondary,
                disabled=True,
                row=3,
                custom_id="norosi:Settings:nav_ind",
            )
            ind_btn.callback = core.safe_defer
            self.add_item(ind_btn)

            next_btn = discord.ui.Button(
                label="▶",
                style=discord.ButtonStyle.secondary,
                row=3,
                custom_id="norosi:Settings:nav_next",
            )
            next_btn.callback = self._on_next_page_clicked
            self.add_item(next_btn)

            help_btn = discord.ui.Button(
                label="도움말",
                style=discord.ButtonStyle.secondary,
                row=3,
                custom_id="norosi:Settings:nav_help",
            )
            help_btn.callback = self._act_open_help
            self.add_item(help_btn)

            ref_btn = discord.ui.Button(
                label="새로고침",
                style=discord.ButtonStyle.primary,
                row=3,
                custom_id="norosi:Settings:nav_refresh",
            )
            ref_btn.callback = self._on_refresh_clicked
            self.add_item(ref_btn)

            return

        # [2단계] 카테고리 내부 화면 (일반 / 고급 / 미니게임 / 개인)
        cat_pages = self._pages_cache.get(self.current_category, [])
        if not cat_pages:
            self.current_category = "general"
            cat_pages = self._pages_cache["general"]

        self.current_page = max(0, min(self.current_page, len(cat_pages) - 1))
        page_obj = cat_pages[self.current_page]
        items = page_obj.get("items", [])

        # Row 0 & Row 1: 현재 페이지의 기능 버튼 (6개 이하는 3개씩, 7~8개는 4개씩 깔끔하게 배치)
        capped_items = items[:8]
        per_row = 3 if len(capped_items) <= 6 else 4
        btn_max_units = 12 if per_row == 3 else 8
        for idx, item in enumerate(capped_items):
            row_num = idx // per_row
            req_perm = item.get("perm", PERM_USER)
            is_feat_on, _ = self._is_callback_enabled_in_guild(item.get("cb"))
            show_off = (
                not is_feat_on
                and not (req_perm == PERM_OWNER and caller_tier != PERM_OWNER)
                and not (req_perm == PERM_ADMIN and caller_tier == PERM_USER)
            )
            btn_label = _compact_btn_label(item["label"], max_units=btn_max_units)
            btn_emoji = item["emoji"] if per_row <= 3 else None
            btn_style = item["style"]

            # 권한 시각적 구분 및 비활성화(OFF) 상태 표시
            if req_perm == PERM_OWNER and caller_tier != PERM_OWNER:
                btn_emoji = "🔒" if per_row <= 3 else None
                btn_style = discord.ButtonStyle.secondary
            elif req_perm == PERM_ADMIN and caller_tier == PERM_USER:
                btn_emoji = "🔒" if per_row <= 3 else None
                btn_style = discord.ButtonStyle.secondary
            elif show_off:
                btn_emoji = "🚫" if per_row <= 3 else None
                btn_style = discord.ButtonStyle.secondary

            b = discord.ui.Button(
                label=btn_label[:80],
                emoji=btn_emoji,
                style=btn_style,
                row=row_num,
                custom_id=f"norosi:Settings:act_{self.current_category}_{self.current_page}_{idx}",
            )
            b.callback = self._wrap_feature_guard(item["cb"], item["label"])
            self.add_item(b)

        # Row 2: 4대 카테고리 빠른 전환 바 (일반 · 고급 · 게임 · 개인) + 관리자 전용 [🎛️ ON/OFF]
        show_onoff = caller_tier in (PERM_ADMIN, PERM_OWNER) and not (self.current_category == "advanced" and self.current_page == 3)
        for cat_key in CATEGORY_ORDER:
            c_meta = CATEGORY_INFO[cat_key]
            is_cur = (cat_key == self.current_category)
            c_lbl = "게임" if cat_key == "minigame" else c_meta["label"].split(" ", 1)[-1]
            c_btn = discord.ui.Button(
                label=c_lbl if show_onoff else f"{c_meta['emoji']} {c_lbl}",
                style=discord.ButtonStyle.primary if is_cur else discord.ButtonStyle.secondary,
                row=2,
                custom_id=f"norosi:Settings:switch_{cat_key}",
            )
            c_btn.callback = self._make_cat_enter_cb(cat_key)
            self.add_item(c_btn)

        if show_onoff:
            toggle_quick_btn = discord.ui.Button(
                label="기능관리",
                style=discord.ButtonStyle.success,
                row=2,
                custom_id="norosi:Settings:open_feat_toggle",
            )
            toggle_quick_btn.callback = self._act_admin_feature_toggle
            self.add_item(toggle_quick_btn)

        # Row 3: [뒤로] + 통합 페이지네이션 [◀] [N/M] [▶] + [새로고침]
        back_btn = discord.ui.Button(
            label="뒤로",
            style=discord.ButtonStyle.danger,
            row=3,
            custom_id=self._get_back_button_custom_id(),
        )
        back_btn.callback = self._on_back_clicked
        self.add_item(back_btn)

        prev_btn = discord.ui.Button(
            label="◀",
            style=discord.ButtonStyle.secondary,
            row=3,
            custom_id="norosi:Settings:nav_prev",
        )
        prev_btn.callback = self._on_prev_page_clicked
        self.add_item(prev_btn)

        ind_btn = discord.ui.Button(
            label=f"{self.current_page + 1}/{len(cat_pages)}",
            style=discord.ButtonStyle.secondary,
            disabled=True,
            row=3,
            custom_id="norosi:Settings:nav_ind",
        )
        self.add_item(ind_btn)

        next_btn = discord.ui.Button(
            label="▶",
            style=discord.ButtonStyle.secondary,
            row=3,
            custom_id="norosi:Settings:nav_next",
        )
        next_btn.callback = self._on_next_page_clicked
        self.add_item(next_btn)

        ref_btn = discord.ui.Button(
            label="새로고침",
            style=discord.ButtonStyle.primary,
            row=3,
            custom_id="norosi:Settings:nav_refresh",
        )
        ref_btn.callback = self._on_refresh_clicked
        self.add_item(ref_btn)

        # Row 4: 현재 카테고리 내 페이지 번호 직접 이동 버튼 (1p / 2p / 3p / 4p)
        short_labels = self._get_category_page_short_labels(self.current_category, len(cat_pages))
        core.sync_page_number_buttons(
            self,
            current_page=self.current_page,
            total_pages=len(cat_pages),
            row=4,
            on_select=self._on_page_num_selected,
            zero_indexed=True,
            max_buttons=5,
            active_style=discord.ButtonStyle.success,
            label_fn=lambda p_idx, is_act: short_labels[p_idx],
            custom_id_prefix=f"norosi:Settings:catpage_{self.current_category}",
        )

    @staticmethod
    def _get_category_page_short_labels(cat_key: str, total_pages: int) -> List[str]:
        preset = {
            "general": ["1p 출석", "2p 음악", "3p 통계"],
            "advanced": ["1p 기능", "2p 보안", "3p 관리", "4p 봇주"],
            "minigame": ["1p 가챠", "2p 원신", "3p 낚시", "4p 게임"],
            "personal": ["1p 명함", "2p 창고", "3p 목표", "4p 루틴"],
        }.get(cat_key, [])
        return [preset[i] if i < len(preset) else f"{i + 1}p" for i in range(total_pages)]

    async def _on_page_num_selected(self, interaction: discord.Interaction, target_page: int):
        target_state = (self.current_category, target_page, None)
        if self._current_nav_state() != target_state:
            self._push_nav_history()
        self.current_page = target_page
        self.sub_mode = None
        self.refresh_components()
        await core.safe_edit_response(interaction, embed=self.build_current_embed(), view=self)

    def _make_cat_enter_cb(self, cat_key: str) -> Callable[[discord.Interaction], Awaitable[None]]:
        async def _cb(interaction: discord.Interaction):
            target_state = (cat_key, 0, None)
            if self._current_nav_state() != target_state:
                self._push_nav_history()
            self.current_category = cat_key
            self.current_page = 0
            self.sub_mode = None
            self.refresh_components()
            await core.safe_edit_response(interaction, embed=self.build_current_embed(), view=self)
        return _cb

    async def _on_back_clicked(self, interaction: discord.Interaction):
        if self._nav_history:
            prev_cat, prev_page, prev_sub = self._nav_history.pop()
            self.current_category = prev_cat
            self.current_page = prev_page
            self.sub_mode = prev_sub
        elif self.sub_mode is not None:
            p_cat, p_page = SUB_MODE_PARENT_MAP.get(
                self.sub_mode, (self.current_category, self.current_page)
            )
            self.current_category = p_cat
            self.current_page = p_page
            self.sub_mode = None
        else:
            self.current_category = "home"
            self.current_page = 0
        self.refresh_components()
        await core.safe_edit_response(interaction, embed=self.build_current_embed(), view=self)

    async def _on_home_clicked(self, interaction: discord.Interaction):
        self._nav_history.clear()
        self.sub_mode = None
        self.current_category = "home"
        self.current_page = 0
        self.refresh_components()
        await core.safe_edit_response(interaction, embed=self.build_current_embed(), view=self)

    async def _on_prev_page_clicked(self, interaction: discord.Interaction):
        prev_state = self._current_nav_state()
        self._step_global_page(-1)
        if self._current_nav_state() != prev_state:
            self._push_nav_history(prev_state)
        self.refresh_components()
        await core.safe_edit_response(interaction, embed=self.build_current_embed(), view=self)

    async def _on_next_page_clicked(self, interaction: discord.Interaction):
        prev_state = self._current_nav_state()
        self._step_global_page(1)
        if self._current_nav_state() != prev_state:
            self._push_nav_history(prev_state)
        self.refresh_components()
        await core.safe_edit_response(interaction, embed=self.build_current_embed(), view=self)

    async def _on_home_quick_jump_selected(self, interaction: discord.Interaction):
        val = (interaction.data.get("values") or [None])[0] if isinstance(interaction.data, dict) else None
        if not val:
            await core.safe_defer(interaction, ephemeral=True)
            return
        if isinstance(val, str) and val.startswith("recent:"):
            cb_name = val.split(":", 1)[1].strip()
            r_item = self._find_catalog_item_by_cb_name(cb_name)
            if not r_item or not callable(r_item.get("cb")):
                await core.safe_send_response(interaction, "❌ 해당 최근 기능을 찾을 수 없습니다.", ephemeral=True)
                return
            caller_tier = detect_user_perm_tier_sync(interaction.user, interaction.guild or self.guild)
            tier_rank = {PERM_USER: 0, PERM_ADMIN: 1, PERM_OWNER: 2}
            if tier_rank.get(caller_tier, 0) < tier_rank.get(r_item.get("perm", PERM_USER), 0):
                await core.safe_send_response(interaction, "⛔ 해당 기능은 권한이 필요합니다.", ephemeral=True)
                return
            guarded = self._wrap_feature_guard(r_item["cb"], r_item["label"])
            await guarded(interaction)
            return
        jump_map = {
            "feature_search": self._act_feature_search,
            "admin_feature_toggle": self._act_admin_feature_toggle,
            "home_shortcuts": self._act_home_shortcuts,
            "achievements": self._act_achievements,
            "admin_dday": self._sub_dday_setup_board,
            "dday_past": self._sub_dday_past,
            "mood_radio": self._act_mood_radio,
            "guild_events": self._act_guild_events,
            "ranking_hub": self._act_ranking_hub,
            "att_rank": self._act_att_ranking,
            "sekai_rank": self._act_sekai_rank,
            "gi_rank": self._act_gi_rank,
            "hsr_rank": self._act_hsr_rank,
            "fish_rank": self._act_fishing_rank,
            "ol_rank": self._act_other_life_rank,
            "eco_rank": self._act_economy_rank,
            "pokedex_hub": self._act_pokedex_hub,
            "sekai_inv": self._act_sekai_inv,
            "sekai_mr": self._act_sekai_master_rank,
            "sekai_costume": self._act_sekai_wardrobe,
            "sekai_live": self._act_sekai_live,
            "music_pl": self._act_playlist_studio,
            "weather": self._act_weather,
            "wordchain": self._act_word_chain,
            "roulette": self._act_roulette,
            "sponsor": self._act_sponsor,
            "invite": self._act_invite,
            "terms": self._act_terms_privacy,
            "data_delete": self._act_user_data_delete,
        }
        handler = jump_map.get(val)
        if handler:
            guarded = self._wrap_feature_guard(handler, val)
            await guarded(interaction)
        else:
            await core.safe_defer(interaction, ephemeral=True)

    async def _on_refresh_clicked(self, interaction: discord.Interaction):
        try:
            await core.safe_defer(interaction)
            self.data = await asyncio.to_thread(core.load_data)
            self.refresh_components()
            await core.safe_edit_response(interaction, embed=self.build_current_embed(), view=self)
        except Exception as e:
            await core.safe_send_response(interaction, core.format_user_error(e, action="️ 새로고침"), ephemeral=True)

    # ----------------------------------------------------
    # 🧩 3단계 세부 제어판(Sub-Mode) 버튼 구성
    # ----------------------------------------------------
    def _get_sub_mode_definition(self, sub_key: Optional[str] = None) -> Dict[str, Any]:
        target_key = sub_key if sub_key is not None else (self.sub_mode or "")
        if target_key == "owner_fishing_banner":
            fb = fishing_core.resolve_effective_fishing_banner(self.data.get("fishing_banner"))
            next_rot_line = (
                f"\n• 다음 예정: {fb['next_banner_emoji']} **{fb['next_banner_name']}** *({fb.get('rotation_remain_str', '')} 후)*"
                if fb.get("is_auto_rotation") and fb.get("next_banner_name")
                else ""
            )
            owner_fishing_desc = (
                f"전 서버 낚시터에 동시 적용되는 출조 배너를 KST 2시간 자동 로테이션 또는 고정 배너로 설정합니다.\n"
                f"• 현재 적용: **{fb.get('emoji', '🎣')} {fb.get('name', '일반 출조')}** (`{fb.get('mode_label', '')}`)"
                f"{next_rot_line}"
            )
        else:
            owner_fishing_desc = "전 서버 낚시터에 동시 적용되는 출조 배너를 KST 2시간 자동 로테이션 또는 고정 배너로 설정합니다."

        defs: Dict[str, Dict[str, Any]] = {
            "sekai_schedule": {
                "title": "🔭 프로세카 미래시 & 실시간 이벤트 제어판",
                "desc": "한국 서버(KR) 다가오는 이벤트 미래시 달력과 한섭/일섭 실시간 이벤트·배너를 확인합니다.",
                "perm": PERM_USER,
                "buttons": [
                    ("한섭 미래시 캘린더", "📅", discord.ButtonStyle.primary, self._sub_sekai_forecast_cal),
                    ("한섭(KR) 실시간 이벤트", "🇰🇷", discord.ButtonStyle.success, self._sub_sekai_live_kr),
                    ("일섭(JP) 실시간 이벤트", "🇯🇵", discord.ButtonStyle.secondary, self._sub_sekai_live_jp),
                ],
            },
            "music_voice": {
                "title": "🎛️ 즉석 곡 재생 · 음성 리모컨 · 대기열 · 배속 · EQ 제어판",
                "desc": "검색어·링크로 즉시 곡을 재생하거나 대기열에 예약하고, 실시간 리모컨·대기열·배속(0.75x~1.5x)·음향효과(EQ)·헤드셋을 한 번에 제어합니다.",
                "perm": PERM_USER,
                "buttons": [
                    ("즉석 곡 재생·예약", "⚡", discord.ButtonStyle.success, self._act_music_quick_play),
                    ("음성 리모컨 호출", "🎛️", discord.ButtonStyle.primary, self._act_music_remote),
                    ("실시간 대기열 관리", "📜", discord.ButtonStyle.primary, self._act_music_queue),
                    ("EQ 원음 (OFF)", "🎧", discord.ButtonStyle.secondary, self._make_filter_cb("off")),
                    ("EQ 베이스 부스트", "🔊", discord.ButtonStyle.secondary, self._make_filter_cb("bass")),
                    ("EQ 효과 순환 변경", "✨", discord.ButtonStyle.secondary, self._act_music_filter_cycle),
                    ("0.75x 감성 배속", "🐢", discord.ButtonStyle.secondary, self._make_speed_cb(0.75)),
                    ("1.0x 표준 배속", "▶️", discord.ButtonStyle.primary, self._make_speed_cb(1.0)),
                    ("1.25x 경쾌 배속", "⚡", discord.ButtonStyle.success, self._make_speed_cb(1.25)),
                    ("1.5x 나이트코어", "🚀", discord.ButtonStyle.secondary, self._make_speed_cb(1.5)),
                    ("봇 헤드셋 토글", "🎧", discord.ButtonStyle.secondary, self._act_music_headset_toggle),
                    ("내 임시음성방 리모컨", "🔊", discord.ButtonStyle.secondary, self._act_my_temp_voice_remote),
                ],
            },
            "relay_novel": {
                "title": "✍️ 채널 협동 릴레이 소설 제어판",
                "desc": "현재 채널에서 멤버들과 한 줄씩 번갈아 이어 쓰는 릴레이 소설을 시작하거나 명작집을 열람합니다.",
                "perm": PERM_USER,
                "buttons": [
                    ("새 릴레이소설 시작", "🆕", discord.ButtonStyle.success, self._sub_relay_start),
                    ("현재 채널 소설 현황/이어쓰기", "📖", discord.ButtonStyle.primary, self._sub_relay_status),
                    ("완결 릴레이소설 명작집", "📚", discord.ButtonStyle.secondary, self._sub_relay_archive),
                    ("진행 중 소설 중단", "🛑", discord.ButtonStyle.danger, self._sub_relay_cancel),
                ],
            },
            "admin_roles": {
                "title": "🎭 [서버 관리자] 역할 통합 관리 (전체 지급·제거 · 자동 역할 · 반응역할)",
                "desc": "서버 멤버 전체에게 역할을 일괄 지급하거나 일괄 제거하고, 신규 입장 자동 역할 및 역할 버튼·반응역할 패널을 관리합니다.",
                "perm": PERM_ADMIN,
                "buttons": [
                    ("역할 전체 지급·제거", "👥", discord.ButtonStyle.success, self._sub_role_bulk_manage),
                    ("신규 입장 자동 역할 설정", "✨", discord.ButtonStyle.primary, self._act_admin_auto_role),
                    ("역할버튼 빠른제작", "🚀", discord.ButtonStyle.primary, self._act_admin_quick_role),
                    ("반응역할 종합 스튜디오", "🎭", discord.ButtonStyle.secondary, self._act_admin_role_studio),
                ],
            },
            "admin_ticket": {
                "title": "🎫 [서버 관리자 전용] 1:1 비공개 문의 티켓 제어판",
                "desc": "서버에 **여러 개의 1:1 문의 티켓 종류(패널)** — 추가·선택·수정·삭제하고, 각 티켓별 담당자 역할·카테고리·로그채널·방식·**제목·설명·버튼 이름**을 개별 설정합니다. (일반 상담자/비관리자 담당자는 티켓 채널 내 버튼 또는 `/티켓` 명령어를 이용하세요.)",
                "perm": PERM_ADMIN,
                "buttons": [
                    ("티켓 종류 추가·수정·관리", "🗂️", discord.ButtonStyle.primary, self._sub_ticket_panel_manager),
                    ("현재 채널에 티켓패널 생성", "📌", discord.ButtonStyle.success, self._sub_ticket_create_panel),
                    ("커스텀 제목/설명/버튼 패널", "✏️", discord.ButtonStyle.primary, self._sub_ticket_custom_panel),
                    ("담당자·채널·버튼 통합 설정", "⚙️", discord.ButtonStyle.primary, self._sub_ticket_role_config),
                    ("서버 티켓 전체 목록", "📋", discord.ButtonStyle.secondary, self._act_admin_ticket_list),
                    ("현재 티켓 멤버 추가/제거", "👥", discord.ButtonStyle.secondary, self._sub_ticket_member_modal),
                    ("현재 티켓 채널 닫기", "🔒", discord.ButtonStyle.danger, self._sub_ticket_close_current),
                    ("현재 티켓 삭제", "🗑️", discord.ButtonStyle.secondary, self._sub_ticket_delete_current),
                ],
            },
            "admin_sticky": {
                "title": "📌 [서버 관리자] 채널 자동 고정메시지(Sticky) 제어판",
                "desc": "대화가 올라와도 채널 맨 아래에 항상 유지되는 공지/안내 고정 메시지를 전용 웹훅 **무로시** 명의로 전송합니다 (`웹훅 관리` 권한 필요 · 임베드 ON/OFF·개수·대기초·색상).",
                "perm": PERM_ADMIN,
                "buttons": [
                    ("고정메시지 상세 설정 패널", "⚙️", discord.ButtonStyle.success, self._sub_sticky_detail_panel),
                    ("현재 채널 제목·본문 빠른작성", "✏️", discord.ButtonStyle.primary, self._sub_sticky_set),
                    ("현재 채널 켜기/일시중지 토글", "🔄", discord.ButtonStyle.secondary, self._sub_sticky_toggle),
                    ("서버 고정메시지 목록", "📋", discord.ButtonStyle.secondary, self._sub_sticky_list),
                    ("현재 채널 고정메시지 해제", "🗑️", discord.ButtonStyle.danger, self._sub_sticky_remove),
                ],
            },
            "admin_dday": {
                "title": "📅 [서버 관리자] 서버 공식 D-Day & 전광판 관리",
                "desc": "서버 D-Day 일정을 등록/수정/삭제하고 전광판 음성채널, 기본 카테고리, 오전 9시 알림 채널을 설정합니다.",
                "perm": PERM_ADMIN,
                "buttons": [
                    ("채널·카테고리·알림 설정", "📺", discord.ButtonStyle.success, self._sub_dday_setup_board),
                    ("새 D-Day & 전광판 등록", "➕", discord.ButtonStyle.primary, self._act_add_dday_modal),
                    ("D-Day 전광판 & 삭제", "📋", discord.ButtonStyle.primary, self._act_dday_list),
                    ("지나간 D-Day 보관소", "🕰️", discord.ButtonStyle.secondary, self._sub_dday_past),
                    ("현재 채널 9시 알림 지정", "🔔", discord.ButtonStyle.secondary, self._sub_dday_set_alert_ch),
                    ("현재 카테고리 기본지정", "📁", discord.ButtonStyle.secondary, self._sub_dday_set_default_cat),
                ],
            },
            "admin_music_sched": {
                "title": "🌅 [서버 관리자] 모닝 음악추천 · 맞춤 음악알람 · 오디오 진단",
                "desc": "오전 7시 정기 음악 추천 채널·장르·아티스트·플리링크를 지정하고 맞춤 시각(HH:MM) 음악 알람 및 음성 오디오 자가진단을 실행합니다.",
                "perm": PERM_ADMIN,
                "buttons": [
                    ("현재 채널을 7시 모닝추천 지정", "🌅", discord.ButtonStyle.success, self._sub_music_set_morning_ch),
                    ("모닝음악 장르·아티스트·플리 설정", "🎛️", discord.ButtonStyle.primary, self._sub_music_prefs_modal),
                    ("맞춤 시각 음악알람 스케줄러", "⏰", discord.ButtonStyle.primary, self._sub_music_custom_sched),
                    ("440Hz 음성 오디오 진단", "🔊", discord.ButtonStyle.secondary, self._act_audio_test),
                ],
            },
            "admin_reset": {
                "title": "⚠️ [서버 관리자] 서버 자가진단 & 데이터 초기화 안전 제어판",
                "desc": "서버 권한·채널 설정을 자가진단하거나 현재 서버 데이터를 초기화합니다. (프로세카·원신·스타레일 통합 보관함 초기화는 👑 봇 주인 전용 · 클릭 시 2차 확인창 표시)",
                "perm": PERM_ADMIN,
                "buttons": [
                    ("서버 설정·권한 자가진단", "🩺", discord.ButtonStyle.success, self._sub_admin_health_check),
                    ("D-Day & 음악설정 초기화", "📅", discord.ButtonStyle.danger, self._sub_reset_dday),
                    ("프로세카 통합 보관함 초기화 (봇주)", "🎤", discord.ButtonStyle.danger, self._sub_reset_sekai),
                    ("원신 통합 보관함 초기화 (봇주)", "🌠", discord.ButtonStyle.danger, self._sub_reset_genshin),
                    ("스타레일 통합 보관함 초기화 (봇주)", "🚄", discord.ButtonStyle.danger, self._sub_reset_hsr),
                    ("서버 전체 데이터 영구 파기", "🗑️", discord.ButtonStyle.danger, self._sub_reset_guild_all),
                ],
            },
            "owner_sekai_pickup": {
                "title": "🎯 [봇 주인 전용] 프로세카 글로벌 픽업 & 셀렉트 티켓 제어판",
                "desc": "프로세카 한섭 실시간 이벤트 자동 연동, 일반/페스/생일 전역 배너 전환, 수동 픽업 및 유저별 셀렉트 리스트 특수 티켓을 지급·관리합니다.",
                "perm": PERM_OWNER,
                "buttons": [
                    ("한섭 실시간 이벤트 자동맞춤", "🎯", discord.ButtonStyle.success, self._sub_owner_sekai_auto),
                    ("일반 픽업 배너 (★4·생일 3%)", "🌟", discord.ButtonStyle.primary, self._sub_owner_sekai_normal),
                    ("컬러풀 페스 (★4·생일 6% 2배)", "🎊", discord.ButtonStyle.primary, self._sub_owner_sekai_fes),
                    ("생일 기념 배너 전환", "🎂", discord.ButtonStyle.primary, self._sub_owner_sekai_bday),
                    ("셀렉트 티켓 지급·관리", "🎟️", discord.ButtonStyle.success, self._sub_owner_sekai_select_tickets),
                    ("수동 유닛·캐릭터·한정 설정", "🎛️", discord.ButtonStyle.secondary, self._sub_owner_sekai_custom_modal),
                    ("기본 상시 픽업으로 초기화", "🔄", discord.ButtonStyle.secondary, self._sub_owner_sekai_reset),
                    ("현재 배너 확률표 확인", "📊", discord.ButtonStyle.secondary, self._sub_sekai_rates),
                ],
            },
            "owner_gi_pickup": {
                "title": "🌠 [봇 주인 전용] 원신 기원 글로벌 픽업 제어판",
                "desc": "원신 이벤트 기원 배너를 KST 2시간 주기 자동 로테이션이나 프리셋/수동 5성·4성·무기·성유물로 설정합니다.",
                "perm": PERM_OWNER,
                "buttons": [
                    ("KST 2시간 자동 로테이션 적용", "⏰", discord.ButtonStyle.success, self._sub_owner_gi_auto),
                    ("수동 5성·4성·무기·성유물 설정", "🎛️", discord.ButtonStyle.primary, self._sub_owner_gi_custom_modal),
                    ("원신 기본 픽업 초기화", "🔄", discord.ButtonStyle.secondary, self._sub_owner_gi_reset),
                    ("현재 원신 확률 & 픽업 확인", "📊", discord.ButtonStyle.secondary, self._sub_gi_rates),
                ],
            },
            "owner_hsr_pickup": {
                "title": "🚄 [봇 주인 전용] 스타레일 워프 글로벌 픽업 제어판",
                "desc": "붕괴: 스타레일 이벤트 워프 배너를 KST 2시간 주기 자동 로테이션이나 프리셋/수동 5성·4성·광추·유물로 설정합니다.",
                "perm": PERM_OWNER,
                "buttons": [
                    ("KST 2시간 자동 로테이션 적용", "⏰", discord.ButtonStyle.success, self._sub_owner_hsr_auto),
                    ("수동 5성·4성·광추·유물 설정", "🎛️", discord.ButtonStyle.primary, self._sub_owner_hsr_custom_modal),
                    ("스타레일 기본 픽업 초기화", "🔄", discord.ButtonStyle.secondary, self._sub_owner_hsr_reset),
                    ("현재 스타레일 확률 & 픽업 확인", "📊", discord.ButtonStyle.secondary, self._sub_hsr_rates),
                ],
            },
            "owner_fishing_banner": {
                "title": "🎣 [봇 주인 전용] 낚시터 글로벌 출조 배너 제어판",
                "desc": owner_fishing_desc,
                "perm": PERM_OWNER,
                "buttons": [
                    ("KST 2시간 자동 로테이션 적용", "⏰", discord.ButtonStyle.success, self._sub_owner_fishing_auto),
                    ("전천후 기상 배너 (날씨·시간 무관)", "🌈", discord.ButtonStyle.primary, self._sub_owner_fishing_all_weather),
                    ("성급 확률 UP 배너 (★3~★5 ↑)", "⭐", discord.ButtonStyle.primary, self._sub_owner_fishing_star_up),
                    ("대물·변이 특화 배너 (체장·변이 ↑)", "👑", discord.ButtonStyle.primary, self._sub_owner_fishing_trophy_variant),
                    ("일반 출조로 초기화 (기본값)", "🔄", discord.ButtonStyle.secondary, self._sub_owner_fishing_reset),
                    ("현재 낚시 배너 상태 확인", "📊", discord.ButtonStyle.secondary, self._sub_fishing_banner_status),
                ],
            },
            "owner_terminal": {
                "title": "🖥️ [봇 주인 전용] VM 터미널 로그 · 원격 콘솔 · GitHub 알림 제어판",
                "desc": "VM 실시간 터미널 출력(상세/요약), `!` 없이 채팅으로 봇을 조작하는 대화형 원격 콘솔, 그리고 GitHub 배포 알림 채널을 연동·해제합니다.",
                "perm": PERM_OWNER,
                "buttons": [
                    ("터미널로그 연동 · 상세 버전", "📋", discord.ButtonStyle.success, self._sub_owner_term_bind_detailed),
                    ("터미널로그 연동 · 요약 버전", "⚡", discord.ButtonStyle.primary, self._sub_owner_term_bind_summary),
                    ("현재 서버 터미널로그 해제", "🛑", discord.ButtonStyle.danger, self._sub_owner_term_unbind),
                    ("원격 콘솔 채널 연동", "💬", discord.ButtonStyle.success, self._sub_owner_console_bind),
                    ("원격 콘솔 연동 해제", "🔕", discord.ButtonStyle.secondary, self._sub_owner_console_unbind),
                    ("현재 채널 GitHub 배포알림 연동", "🐙", discord.ButtonStyle.primary, self._act_admin_github_webhook),
                    ("현재 서버 GitHub 배포알림 해제", "🚫", discord.ButtonStyle.secondary, self._sub_owner_github_unbind),
                ],
            },
            "owner_backup_sync": {
                "title": "💾 [봇 주인 전용] 통합 운영 콘솔 · 일별 스냅샷 · 점검 모드 · 백업 · 동기화",
                "desc": "7일 지표·오류 로그·재화 지급을 제어하는 통합 운영 콘솔, 일별 압축 DB 스냅샷 생성/복원, 글로벌 점검 모드, Firebase 및 슬래시 동기화를 제어합니다.",
                "perm": PERM_OWNER,
                "buttons": [
                    ("통합 운영 콘솔 (!운영리포트)", "🛠️", discord.ButtonStyle.primary, self._sub_owner_ops_console),
                    ("일별 압축 스냅샷 보관함 (!백업)", "📦", discord.ButtonStyle.success, self._sub_owner_snapshot_hub),
                    ("글로벌 점검 모드 ON/OFF (!점검)", "🚧", discord.ButtonStyle.danger, self._sub_owner_maintenance_toggle),
                    ("현재 서버 구조 JSON 백업", "🏢", discord.ButtonStyle.primary, self._sub_owner_backup_guild),
                    ("봇 전체 DB JSON 백업", "🗄️", discord.ButtonStyle.success, self._sub_owner_backup_db),
                    ("Firebase 연결점검 & 즉시동기화", "🔥", discord.ButtonStyle.success, self._sub_owner_firebase_sync),
                    ("슬래시 명령어 즉시 동기화 패널", "⚡", discord.ButtonStyle.secondary, self._sub_owner_sync_panel),
                    ("봇 프로필 배너 변경/초기화", "🖼️", discord.ButtonStyle.secondary, self._sub_owner_bot_banner),
                    ("후원자 칭호·배지 관리 (!후원자-관리)", "💖", discord.ButtonStyle.primary, self._sub_owner_supporter_manage),
                    ("유저·서버 차단 관리 (블랙리스트)", "🚫", discord.ButtonStyle.danger, self._sub_owner_blacklist_manage),
                    ("현재 서버 설정·권한 자가진단", "🩺", discord.ButtonStyle.secondary, self._sub_admin_health_check),
                ],
            },
            "pokedex_hub": {
                "title": "📖 5대 게임 통합 도감 & 배너 확률표 허브",
                "desc": "프로세카 · 원신 · 스타레일 · 통합 낚시 · 타인의 삶 도감 수집률과 배너 확률표를 열람합니다.",
                "perm": PERM_USER,
                "buttons": [
                    ("프로세카 카드도감", "🎤", discord.ButtonStyle.primary, self._act_sekai_pokedex),
                    ("원신 티바트 도감", "🌠", discord.ButtonStyle.primary, self._act_gi_pokedex),
                    ("스타레일 은하 아카이브", "🚄", discord.ButtonStyle.primary, self._act_hsr_pokedex),
                    ("낚시 36,700종 어류도감", "🎣", discord.ButtonStyle.success, self._act_fishing_pokedex),
                    ("타인의 삶 1,000엔딩 도감", "📜", discord.ButtonStyle.secondary, self._act_other_life_codex),
                    ("프로세카 배너 확률표", "📊", discord.ButtonStyle.secondary, self._sub_sekai_rates),
                    ("원신 기원 확률표", "📊", discord.ButtonStyle.secondary, self._sub_gi_rates),
                    ("스타레일 워프 확률표", "📊", discord.ButtonStyle.secondary, self._sub_hsr_rates),
                    ("낚시 현재 배너 현황", "🎪", discord.ButtonStyle.secondary, self._sub_fishing_banner_status),
                ],
            },
            "ranking_hub": {
                "title": "🏆 전 분야 서버 통합 랭킹 허브 (8대 순위표)",
                "desc": "출석체크 · 프로세카 · 원신 · 스타레일 · 낚시 대물 · 주말 낚시대회 · 타인의 삶 · 통합 순자산 순위표를 즉시 확인합니다.",
                "perm": PERM_USER,
                "buttons": [
                    ("출석체크 랭킹 Top 10", "📅", discord.ButtonStyle.success, self._act_att_ranking),
                    ("프로세카 가챠랭킹", "🎤", discord.ButtonStyle.primary, self._act_sekai_rank),
                    ("원신 수집·명예의전당", "🌠", discord.ButtonStyle.primary, self._act_gi_rank),
                    ("스타레일 워프랭킹", "🚄", discord.ButtonStyle.primary, self._act_hsr_rank),
                    ("낚시 최대어(cm·kg) 랭킹", "🎣", discord.ButtonStyle.success, self._act_fishing_rank),
                    ("주말·제철 낚시대회 순위", "🏅", discord.ButtonStyle.success, self._act_fishing_tourney),
                    ("타인의 삶 엔딩랭킹", "👶", discord.ButtonStyle.secondary, self._act_other_life_rank),
                    ("통합 순자산·크리스탈 랭킹", "🏦", discord.ButtonStyle.secondary, self._act_economy_rank),
                ],
            },
            "sekai_pull_hub": {
                "title": "🔮 프로세카 가챠 등록 · 뽑기 · 천장 교환 · 셀렉트 리스트 · 캐랭 허브",
                "desc": "사전 등록(★1 26종 기본 지급) · 10연차/단차(기본 특훈 전 표시 & 특훈 전·후 버튼 전환) · 200배지 천장교환 · 셀렉트 리스트 · 캐랭 깃발 · 운명 · 연습 · 생일 무료단차를 실행합니다.",
                "perm": PERM_USER,
                "buttons": [
                    ("프로세카 가챠 등록 (★1 지급)", "📝", discord.ButtonStyle.success, self._act_sekai_register),
                    ("프로세카 10회 연속뽑기", "🌈", discord.ButtonStyle.success, self._act_sekai_pull_10),
                    ("프로세카 1회 단차뽑기", "🎵", discord.ButtonStyle.primary, self._act_sekai_pull_1),
                    ("200배지 천장 교환소", "🏅", discord.ButtonStyle.success, self._sub_sekai_ceiling_exchange),
                    ("셀렉트 리스트 가챠 (티켓)", "🎟️", discord.ButtonStyle.primary, self._sub_sekai_select_list),
                    ("캐릭터 랭크 & 칭호 깃발", "🚩", discord.ButtonStyle.primary, self._act_sekai_char_rank),
                    ("일일 운명 다시뽑기 (3세트 택1)", "🔮", discord.ButtonStyle.primary, self._sub_sekai_destiny_reroll),
                    ("리세마라 연습 시뮬레이터", "🧪", discord.ButtonStyle.secondary, self._sub_sekai_reroll_sim),
                    ("오늘의 생일 무료 단차", "🎂", discord.ButtonStyle.secondary, self._sub_sekai_bday_free),
                    ("현재 배너 상세 확률표", "📊", discord.ButtonStyle.secondary, self._sub_sekai_rates),
                ],
            },
            "gi_banner_hub": {
                "title": "🌠 원신 배너별 기원 · 신의 궤도 · 리세마라 연습 허브",
                "desc": "캐릭터 이벤트 기원 ①/②, 신의 주조(무기), 성유물 기원, 상시 기원 및 무료 리세마라 연습 기원을 실행합니다.",
                "perm": PERM_USER,
                "buttons": [
                    ("캐릭터 기원 ① (10연차)", "🌠", discord.ButtonStyle.primary, self._make_gi_pull_cb("char1", 10, False)),
                    ("캐릭터 기원 ② (10연차)", "✨", discord.ButtonStyle.primary, self._make_gi_pull_cb("char2", 10, False)),
                    ("신의 주조 무기 (10연차)", "⚔️", discord.ButtonStyle.success, self._make_gi_pull_cb("weapon", 10, False)),
                    ("비경 성유물 기원 (10연차)", "👑", discord.ButtonStyle.secondary, self._make_gi_pull_cb("artifact", 10, False)),
                    ("상시 세상 여행 (10연차)", "🌍", discord.ButtonStyle.secondary, self._make_gi_pull_cb("standard", 10, False)),
                    ("캐릭터 기원 ① (1회 단차)", "💫", discord.ButtonStyle.secondary, self._make_gi_pull_cb("char1", 1, False)),
                    ("리세마라 연습모드 (10연 무료)", "🧪", discord.ButtonStyle.secondary, self._make_gi_pull_cb("char1", 10, True)),
                    ("신의 궤도 (무기 정가 지정)", "🧭", discord.ButtonStyle.primary, self._act_gi_fate),
                ],
            },
            "hsr_banner_hub": {
                "title": "🚄 스타레일 배너별 워프 · 상시 300 선택 · 연습 허브",
                "desc": "캐릭터 이벤트 워프 ①/②, 세월의 응고(광추), 터널 유물 워프, 상시 워프 및 무료 리세마라 연습 워프를 실행합니다.",
                "perm": PERM_USER,
                "buttons": [
                    ("캐릭터 워프 ① (10연차)", "🚆", discord.ButtonStyle.primary, self._make_hsr_warp_cb("char1", 10, False)),
                    ("캐릭터 워프 ② (10연차)", "🌠", discord.ButtonStyle.primary, self._make_hsr_warp_cb("char2", 10, False)),
                    ("세월의 응고 광추 (10연차)", "⚔️", discord.ButtonStyle.success, self._make_hsr_warp_cb("lc", 10, False)),
                    ("터널 유물 워프 (10연차)", "👑", discord.ButtonStyle.secondary, self._make_hsr_warp_cb("relic", 10, False)),
                    ("상시 뭇별의 워프 (10연차)", "🌌", discord.ButtonStyle.secondary, self._make_hsr_warp_cb("standard", 10, False)),
                    ("캐릭터 워프 ① (1회 단차)", "🎫", discord.ButtonStyle.secondary, self._make_hsr_warp_cb("char1", 1, False)),
                    ("리세마라 연습모드 (10연 무료)", "🧪", discord.ButtonStyle.secondary, self._make_hsr_warp_cb("char1", 10, True)),
                    ("상시 300회 5성 선택권", "🎁", discord.ButtonStyle.primary, self._act_hsr_300),
                ],
            },
            "life_personal_hub": {
                "title": "🌿 농장 · 공동농장 · 펫 육성 · 생선 요리 · 통합 버프 허브",
                "desc": "개인 농장 파종/수확, 서버 공동농장 협동 물주기, 6종 펫 입양/교감, 생선 요리 제작 및 활성 버프를 관리합니다.",
                "perm": PERM_USER,
                "buttons": [
                    ("생활 통합 대시보드", "🌿", discord.ButtonStyle.success, self._act_life_dashboard),
                    ("개인 농장 (파종·물주기·수확)", "🌾", discord.ButtonStyle.primary, self._act_life_farm),
                    ("서버 공동농장 (협동 농사)", "🏡", discord.ButtonStyle.primary, self._sub_life_coop_farm),
                    ("펫 입양 & 돌보기 (6종)", "🐾", discord.ButtonStyle.secondary, self._sub_life_pet),
                    ("생선 요리 & 요리도감", "🍳", discord.ButtonStyle.secondary, self._sub_life_cook),
                    ("내 활성 통합 버프 확인", "✨", discord.ButtonStyle.secondary, self._sub_life_buffs),
                    ("오늘의 일일 루틴 허브", "☀️", discord.ButtonStyle.success, self._act_daily_routine),
                ],
            },
            "sekai_deck": {
                "title": "🎴 프로세카 5인 유닛 덱 & 카드 강화 · 캐랭 깃발 · 교환 · 선물",
                "desc": "내 5인 덱 구성을 확인·편성(자동/직접)하고 보유 카드를 검색·강화·마스터랭크·캐랭 깃발 관리하거나 1:1 교환·선물합니다.",
                "perm": PERM_USER,
                "buttons": [
                    ("내 5인 덱 현황 & 편성", "🎴", discord.ButtonStyle.primary, self._sub_sekai_deck_view),
                    ("보유 카드 레벨업 강화", "🔨", discord.ButtonStyle.success, self._sub_sekai_card_enhance),
                    ("마스터 랭크(✦MR) 돌파", "🏆", discord.ButtonStyle.secondary, self._act_sekai_master_rank),
                    ("캐릭터 랭크 & 칭호 깃발", "🚩", discord.ButtonStyle.primary, self._act_sekai_char_rank),
                    ("중복 카드 크리스탈 환전", "💎", discord.ButtonStyle.secondary, self._act_sekai_dup_convert),
                    ("1:1 카드 교환 장터 (100💎)", "🔄", discord.ButtonStyle.primary, self._sub_sekai_card_trade),
                    ("파트너 카드 선물 (50💎)", "🎁", discord.ButtonStyle.secondary, self._sub_sekai_card_gift),
                    ("내 보유 카드 키워드 검색", "🔍", discord.ButtonStyle.secondary, self._sub_sekai_card_search),
                    ("특수 뽑기·천장·셀렉트", "🔮", discord.ButtonStyle.secondary, self._act_sekai_pull_hub),
                ],
            },
            "gi_personal": {
                "title": "🌠 원신 개인 보관함 · 4인 파티 · 여행자 프로필",
                "desc": "보유한 원신 캐릭터(운명의 자리)·무기(재련)·성유물을 관리하고 4인 파티와 여행자 프로필을 설정합니다.",
                "perm": PERM_USER,
                "buttons": [
                    ("원신 보관함 (육성·잠금)", "🎒", discord.ButtonStyle.primary, self._act_gi_inv),
                    ("원신 4인 파티 편성", "⚔️", discord.ButtonStyle.success, self._act_gi_party),
                    ("원신 여행자 프로필 조회", "🪪", discord.ButtonStyle.primary, self._sub_gi_profile),
                    ("여행자 프로필 설정 (대표캐/문구)", "✏️", discord.ButtonStyle.secondary, self._sub_gi_profile_edit),
                    ("원신 신의 궤도", "🧭", discord.ButtonStyle.secondary, self._act_gi_fate),
                    ("원신 페이몬 상점", "🧚", discord.ButtonStyle.secondary, self._act_gi_shop),
                    ("배너별 기원 & 연습모드", "🌠", discord.ButtonStyle.secondary, self._act_gi_banner_hub),
                ],
            },
            "hsr_personal": {
                "title": "🚄 스타레일 개인 보관함 · 4인 편대 · 개척자 프로필",
                "desc": "보유한 스타레일 캐릭터(성혼)·광추(중첩)·유물을 관리하고 4인 개척 편대와 개척자 프로필을 설정합니다.",
                "perm": PERM_USER,
                "buttons": [
                    ("스타레일 보관함 (육성·잠금)", "🎒", discord.ButtonStyle.primary, self._act_hsr_inv),
                    ("스타레일 4인 개척 편대", "🚄", discord.ButtonStyle.success, self._act_hsr_party),
                    ("스타레일 개척자 프로필 조회", "🪪", discord.ButtonStyle.primary, self._sub_hsr_profile),
                    ("개척자 프로필 설정 (대표캐/문구)", "✏️", discord.ButtonStyle.secondary, self._sub_hsr_profile_edit),
                    ("상시 300회 5성 선택", "🎁", discord.ButtonStyle.secondary, self._act_hsr_300),
                    ("스타레일 스타라이트·헤르타 상점", "🛍️", discord.ButtonStyle.secondary, self._act_hsr_shop),
                    ("배너별 워프 & 연습모드", "🚆", discord.ButtonStyle.secondary, self._act_hsr_banner_hub),
                ],
            },
            "fishing_personal": {
                "title": "👜 낚시 가방 · 어시장 시세 · 협동 레이드 · 강화 공방 · 수족관",
                "desc": "잡은 물고기 스마트 정리/판매, 실시간 어시장 시세, 서버 협동 보스 레이드, 장비 강화/미끼 제작 공방, PNG 수족관을 한 번에 엽니다.",
                "perm": PERM_USER,
                "buttons": [
                    ("내 물고기 가방 (스마트정리·선물)", "👜", discord.ButtonStyle.primary, self._sub_fishing_bag),
                    ("실시간 어시장 시세 & 특가", "📈", discord.ButtonStyle.success, self._sub_fishing_market),
                    ("서버 협동 대어 보스 레이드", "🐙", discord.ButtonStyle.danger, self._sub_fishing_raid),
                    ("장비 강화·미끼 제작 공방", "🔨", discord.ButtonStyle.primary, self._sub_fishing_workshop),
                    ("내 프라이빗 수족관 (PNG·먹이)", "🐠", discord.ButtonStyle.secondary, self._act_fishing_aquarium),
                    ("일일 낚시 퀘스트 (3종)", "📜", discord.ButtonStyle.success, self._sub_fishing_quest),
                    ("내 낚시꾼 라이선스 프로필", "🪪", discord.ButtonStyle.secondary, self._sub_fishing_profile),
                    ("실시간 낚시 기상 & 조황 예보", "🌤️", discord.ButtonStyle.secondary, self._sub_fishing_env),
                    ("1:1 대물 낚시 대결 (무료 친선)", "⚔️", discord.ButtonStyle.primary, self._sub_fishing_duel),
                    ("낚시 장비·미끼 상점", "🛒", discord.ButtonStyle.secondary, self._act_fishing_shop),
                ],
            },
            "bday_partner": {
                "title": "🎂 내 생일 등록 & 💑 파트너 스튜디오",
                "desc": "내 생일을 등록해 당일 자정 축하와 +500💎 보너스를 받고, 파트너 신청/해제 및 공동 D-Day·공유 음악·농장 물주기를 관리합니다.",
                "perm": PERM_USER,
                "buttons": [
                    ("생일 전광판 & 내 생일 등록", "🎂", discord.ButtonStyle.success, self._act_birthday_board),
                    ("내 파트너 스튜디오 열기", "💑", discord.ButtonStyle.primary, self._act_partner_studio),
                    ("파트너 농장 대신 물주기", "💧", discord.ButtonStyle.success, self._act_partner_farm_water),
                    ("파트너(짝꿍) 신청하기", "💌", discord.ButtonStyle.primary, self._sub_partner_propose),
                    ("파트너 관계 해제하기", "💔", discord.ButtonStyle.danger, self._sub_partner_break),
                    ("나만의 비밀 D-Day 보드", "🔒", discord.ButtonStyle.secondary, self._act_secret_dday),
                ],
            },
            "meal_recommendation": {
                "title": "🍽️ 아침 · 점심 · 저녁 랜덤 추천",
                "desc": "한국에서 쉽게 구할 수 있는 메뉴 목록에서 끼니마다 조건 없이 균등 무작위로 추천합니다.",
                "perm": PERM_USER,
                "buttons": [
                    ("아침 다시 뽑기", "🌅", discord.ButtonStyle.success, self._sub_meal_recommend_breakfast),
                    ("점심 다시 뽑기", "☀️", discord.ButtonStyle.primary, self._sub_meal_recommend_lunch),
                    ("저녁 다시 뽑기", "🌙", discord.ButtonStyle.secondary, self._sub_meal_recommend_dinner),
                    ("세 끼 다시 뽑기", "🎲", discord.ButtonStyle.success, self._sub_meal_recommend_all),
                ],
            },
        }
        return defs.get(target_key, defs["pokedex_hub"])

    def _build_sub_mode_components(self, caller_tier: str):
        sub_def = self._get_sub_mode_definition()
        req_perm = sub_def.get("perm", PERM_USER)
        buttons = sub_def.get("buttons", [])

        capped_buttons = buttons[:12]
        per_row = 3
        for idx, (b_label, b_emoji, b_style, b_cb) in enumerate(capped_buttons):
            row_num = idx // per_row
            eff_emoji = b_emoji
            eff_style = b_style
            is_sub_on, _ = self._is_callback_enabled_in_guild(b_cb)
            show_off = (
                not is_sub_on
                and not (req_perm == PERM_OWNER and caller_tier != PERM_OWNER)
                and not (req_perm == PERM_ADMIN and caller_tier == PERM_USER)
            )
            eff_label = _compact_btn_label(b_label, max_units=12)
            if req_perm == PERM_OWNER and caller_tier != PERM_OWNER:
                eff_emoji = "🔒"
                eff_style = discord.ButtonStyle.secondary
            elif req_perm == PERM_ADMIN and caller_tier == PERM_USER:
                eff_emoji = "🔒"
                eff_style = discord.ButtonStyle.secondary
            elif show_off:
                eff_emoji = "🚫"
                eff_style = discord.ButtonStyle.secondary

            btn = discord.ui.Button(
                label=eff_label[:80],
                emoji=eff_emoji,
                style=eff_style,
                row=row_num,
                custom_id=f"norosi:Settings:sub_{self.sub_mode}_{idx}",
            )
            btn.callback = self._wrap_feature_guard(b_cb, b_label)
            self.add_item(btn)

        nav_row = min(4, ((len(capped_buttons) - 1) // per_row + 1) if capped_buttons else 1)
        # Nav Row: [⬅️ 뒤로] [🏠 홈] [🔄 새로고침]
        back_btn = discord.ui.Button(
            label="뒤로",
            emoji="⬅️",
            style=discord.ButtonStyle.danger,
            row=nav_row,
            custom_id=self._get_back_button_custom_id(),
        )
        back_btn.callback = self._on_back_clicked
        self.add_item(back_btn)

        home_btn = discord.ui.Button(
            label="홈",
            emoji="🏠",
            style=discord.ButtonStyle.secondary,
            row=nav_row,
            custom_id="norosi:Settings:nav_home",
        )
        home_btn.callback = self._on_home_clicked
        self.add_item(home_btn)

        ref_btn = discord.ui.Button(
            label="새로고침",
            emoji="🔄",
            style=discord.ButtonStyle.primary,
            row=nav_row,
            custom_id="norosi:Settings:nav_refresh",
        )
        ref_btn.callback = self._on_refresh_clicked
        self.add_item(ref_btn)

    # ----------------------------------------------------
    # 🎨 임베드 빌더 (Component V2 컨테이너 스타일)
    # ----------------------------------------------------
    def build_embed(self) -> discord.Embed:
        """QuickMenuHubView 등 외부 호출자와의 100% 호환용 별칭"""
        return self.build_current_embed()

    def build_current_embed(self) -> discord.Embed:
        if not self.data:
            self.data = core.get_cached_data()

        if self.sub_mode is not None:
            return self._build_sub_mode_embed()
        if self.current_category == "home":
            return self._build_home_embed()
        return self._build_category_page_embed(self.current_category, self.current_page)

    def _format_caller_tier_banner(self) -> str:
        tier = detect_user_perm_tier_sync(self.user, self.guild)
        if tier == PERM_OWNER:
            return "👑 **내 권한 등급: `봇 주인 (Bot Owner)`** — `일반` · `미니게임` · `개인` · `고급(서버관리자 + 봇주인 시스템)` 전체 제어 가능"
        if tier == PERM_ADMIN:
            return "🛡️ **내 권한 등급: `서버 관리자 (Server Admin)`** — `일반` · `미니게임` · `개인` + `고급(서버 관리 1~3p)` 제어 가능 (`봇주인 전용` 제외)"
        return "👤 **내 권한 등급: `일반 이용자 (Member)`** — `일반` · `미니게임` · `개인` 전체 이용 가능 (`고급` 카테고리는 관리자/봇주인 전용)"

    def _build_home_embed(self) -> discord.Embed:
        u_key = str(self.user.id if self.user else 0)
        g_key = str(self.guild.id if self.guild else 0)
        u_name = self.user.display_name if self.user else "노로시 유저"

        profile = core.ensure_user_profile(self.data, u_key, u_name)
        crystals = int(profile.get("crystals", 0))
        oshi = profile.get("oshi") or "미설정"
        today_str = core.get_today_str()

        guild_att = core.safe_get_dict(self.data, "guild_attendance", g_key, u_key) if self.guild else core.as_dict(profile.get("attendance"))
        is_attended = (guild_att.get("last_date") == today_str)

        sekai_cards = len(core.safe_get_dict(self.data, "gacha_users", core.GLOBAL_GACHA_BUCKET, u_key, "cards"))
        gi_items = len(core.as_dict(core.safe_get_dict(self.data, "genshin_users", core.GLOBAL_GACHA_BUCKET, u_key).get("items")))
        hsr_items = len(core.as_dict(core.safe_get_dict(self.data, "hsr_users", core.GLOBAL_GACHA_BUCKET, u_key).get("items")))
        dday_cnt = len(core.filter_guild_ddays(self.data.get("ddays"), self.guild))

        flat_total = len(self._get_flat_pages())

        shortcut_keys = core.get_user_home_shortcuts(self.data, u_key, valid_keys=HOME_SHORTCUT_KEYS)
        sc_badge = (
            "숨김"
            if not shortcut_keys
            else ("기본 프리셋" if shortcut_keys == core.DEFAULT_HOME_SHORTCUTS else f"커스텀 {len(shortcut_keys)}종")
        )

        fish_gold = int(core.safe_get_dict(self.data, "fishing_users", core.GLOBAL_GACHA_BUCKET, u_key).get("gold", 0) or 0)
        tier = detect_user_perm_tier_sync(self.user, self.guild)
        tier_short = PERM_BADGES.get(tier, "👤 일반 이용자")
        att_short = f"✅ 출석 (`{guild_att.get('streak', 0)}일`)" if is_attended else "⏳ 미출석 (`/출석체크`)"

        desc_lines = [
            f"👋 **{u_name}**님  ·  {tier_short}",
            f"> 💎 **`{crystals:,}`** · 🪙 **`{fish_gold:,}`**  ·  💖 오시 **`{oshi}`**  ·  {att_short}",
            f"> 🎮 프세카 **`{sekai_cards}`** · 원신 **`{gi_items}`** · 스타레일 **`{hsr_items}`**  ·  📅 D-Day **`{dday_cnt}개`** · ⭐ **`{sc_badge}`**",
        ]
        tier_rank = {PERM_USER: 0, PERM_ADMIN: 1, PERM_OWNER: 2}
        caller_rank = tier_rank.get(tier, 0)
        recent_labels: List[str] = []
        for r_cb in core.get_user_recent_dashboard_features(self.data, u_key, limit=4):
            r_item = self._find_catalog_item_by_cb_name(r_cb)
            if not r_item or caller_rank < tier_rank.get(r_item.get("perm", PERM_USER), 0):
                continue
            recent_labels.append(f"`{r_item['emoji']} {_compact_btn_label(r_item['label'], max_units=12)}`")
        if recent_labels:
            desc_lines.append(f"> 🕘 **최근 사용:** {' · '.join(recent_labels)}")

        embed = discord.Embed(
            title="⚙️ norosi 통합 설정",
            description="\n".join(desc_lines),
            color=discord.Color.from_rgb(0, 204, 221),
            timestamp=datetime.datetime.now(core.KST),
        )
        embed.add_field(
            name="🌐 일반 (3p)",
            value=(
                "• **`1p`** 출석체크 · 월간달력 · 출석랭킹 · D-Day · 생일 · 프세카 일정\n"
                "• **`2p`** 플리 스튜디오 · 무드라디오 · 음악추천 · 애청곡 · 배속/음성방 · 임시음성방 리모컨\n"
                "• **`3p`** 서버통계 · 채팅·음성 랭크 · 파티모집 · 예약 이벤트(RSVP) · 날씨 · 릴레이소설 · 건의함"
            ),
            inline=False,
        )
        embed.add_field(
            name="⚙️ 고급 (4p · 관리자/봇주)",
            value=(
                "• **`1p`** 기능 ON/OFF · 자동역할 · 역할전체지급/반응역할 · 공지 · 1:1 티켓 · 카운트다운\n"
                "• **`2p`** 임시음성방 · 고정메시지 · 링크보정 · 레이드방어 · 업스케일 · 감사로그\n"
                "• **`3p`** 환영배너 · 메시지청소 · 잠수감사 · D-Day 설정 · 음악스케줄 · 데이터초기화\n"
                "• **`4p`** 👑 프세카/원신/스타레일/낚시 배너·픽업 · 터미널/GitHub · DB백업/동기화 · 봇 상태"
            ),
            inline=False,
        )
        embed.add_field(
            name="🎮 미니게임 (4p)",
            value=(
                "• **`1p`** 프로세카 10연차 · 천장/셀렉트 · 세카이라이브 · 마스터랭크 · 3D의상 · 마이세카이\n"
                "• **`2p`** 원신 10연차 · 원신 배너/무기 · 페이몬상점 · 스타레일 10연차 · 광추/유물 · 상점\n"
                "• **`3p`** 낚시 출조 · 주말대회 · 수족관 · 낚시상점 · 생활 대시보드 · 농장/펫/요리\n"
                "• **`4p`** 타인의 삶 · 엔딩도감 · 끝말잇기 · 러시안룰렛 · 통합 도감 · 통합 랭킹"
            ),
            inline=False,
        )
        embed.add_field(
            name="👤 개인 (4p)",
            value=(
                "• **`1p`** 프로필카드 · 프세카 프로필 · 오시 · 칭호/배지 · 크리스탈 송금 · 내 정보\n"
                "• **`2p`** 프세카 보관함 · 중복환전 · 5인 덱/강화 · 원신 보관함/파티 · 스타레일 편대 · 낚시가방\n"
                "• **`3p`** 식사추천 · 오늘목표 잔디 · 뽀모도로 · 하드코어 스터디 · 알림설정 · 비밀 D-Day · 생일/파트너\n"
                "• **`4p`** 일일 루틴 · 주간 미션 · 골드⇄크리스탈 환전 · 수집품 쇼케이스 · 파트너 물주기 · 미니대전"
            ),
            inline=False,
        )
        _avatar_url = getattr(getattr(self.user, "display_avatar", None), "url", None)
        if _avatar_url:
            embed.set_thumbnail(url=_avatar_url)
        embed.set_footer(text=f"전체 {flat_total}페이지")
        return embed

    def _build_context_summary_for_page(self, category: str, page: int) -> str:
        """현재 열람 중인 카테고리·페이지에 맞는 실시간 상태 요약 블록 생성"""
        u_key = str(self.user.id if self.user else 0)
        u_name = self.user.display_name if self.user else "유저"
        profile = core.ensure_user_profile(self.data, u_key, u_name)

        if category == "general":
            if page == 0:
                dday_cnt = len(core.filter_guild_ddays(self.data.get("ddays"), self.guild))
                bday_cnt = len(
                    core.get_guild_birthdays_map(
                        self.data,
                        getattr(self.guild, "id", None) if self.guild else None,
                        guild_name=getattr(self.guild, "name", None) if self.guild else None,
                    )
                )
                return f"📌 이 서버 D-Day `{dday_cnt}개` · 생일 등록 `{bday_cnt}명`"
            if page == 1:
                pls = core.ensure_user_playlists(profile, u_name)
                vc_txt = "🎶 음성 연결됨" if getattr(self.guild, "voice_client", None) else "⏸️ 음성 대기 중"
                return f"🎵 내 플리 `{len(pls)}개` · 애청곡 `{len(profile.get('liked_music', []))}곡` · {vc_txt}"
            g_cnt = getattr(self.guild, "member_count", 1) if self.guild else 1
            return f"📊 서버 멤버 `{g_cnt:,}명` · 파티 모집 · 날씨 · 릴레이소설"

        if category == "advanced":
            tier = detect_user_perm_tier_sync(self.user, self.guild)
            tier_label = PERM_BADGES.get(tier, "👤 일반")
            if page == 0:
                access_ok = "✅ 조작 가능" if tier in (PERM_ADMIN, PERM_OWNER) else "🔒 관리자 전용"
                return f"🛡️ 서버 관리자 영역 (기능ON/OFF·자동역할·역할전체지급/반응역할·공지·티켓·카운트다운) · 내 권한: {tier_label} ({access_ok})"
            if page == 1:
                access_ok = "✅ 조작 가능" if tier in (PERM_ADMIN, PERM_OWNER) else "🔒 관리자 전용"
                return f"🛡️ 서버 관리자 영역 (임시음성방·고정글·링크보정·레이드방어·업스케일·감사로그) · 내 권한: {tier_label} ({access_ok})"
            if page == 2:
                access_ok = "✅ 조작 가능" if tier in (PERM_ADMIN, PERM_OWNER) else "🔒 관리자 전용"
                return f"🛡️ 서버 관리자 영역 (환영배너·메시지청소·잠수감사·D-Day/음악스케줄·초기화) · 내 권한: {tier_label} ({access_ok})"
            access_ok = "✅ 조작 가능" if tier == PERM_OWNER else "🔒 봇 주인 전용"
            return f"👑 봇 주인 영역 (픽업·터미널·GitHub·백업·동기화·상태) · 내 권한: {tier_label} ({access_ok})"

        if category == "minigame":
            if page == 0:
                crystals = int(profile.get("crystals", 0))
                u_gacha = core.safe_get_dict(self.data, "gacha_users", core.GLOBAL_GACHA_BUCKET, u_key)
                cards_cnt = len(core.as_dict(u_gacha.get("cards")))
                sekai_pulls = core.get_proseka_user_total_pulls(u_gacha)
                return f"🎤 크리스탈 `{crystals:,}💎` · 보유 카드 `{cards_cnt:,}종` · 누적 뽑기 `{sekai_pulls:,}회`"
            if page == 1:
                gi_u = core.safe_get_dict(self.data, "genshin_users", core.GLOBAL_GACHA_BUCKET, u_key)
                hsr_u = core.safe_get_dict(self.data, "hsr_users", core.GLOBAL_GACHA_BUCKET, u_key)
                return (
                    f"🌠 원신 `{gi_u.get('pity_char', 0)}/90` · "
                    f"🚄 스타레일 `{hsr_u.get('pity_char', 0)}/90` (상시 `{hsr_u.get('standard_total_pulls', 0)}/300`)"
                )
            if page == 2:
                return "🎣 어종 `36,700종` 낚시 · 토너먼트 · 개인/공동 농장 · 펫 육성"
            return "🎲 타인의 삶 `1,000종` 엔딩 · 끝말잇기 · 러시안룰렛 · 통합 도감/랭킹"

        # personal
        if page == 0:
            crystals = int(profile.get("crystals", 0))
            oshi = profile.get("oshi") or "미설정"
            return f"🪪 보유 `{crystals:,}💎` · 오시 `{oshi}` · PNG 프로필카드 즉시 발급"
        if page == 1:
            u_gacha = core.safe_get_dict(self.data, "gacha_users", core.GLOBAL_GACHA_BUCKET, u_key)
            deck_cnt = len(profile.get("deck") or u_gacha.get("deck") or [])
            return f"🎒 프로세카 5인 덱 `{deck_cnt}/5장` · 원신/스타레일/낚시 보관함"
        if page == 2:
            todo = core.ensure_user_todo_today(profile)
            tasks_list = [t for t in (todo.get("tasks") or []) if isinstance(t, dict)]
            done_cnt = sum(1 for t in tasks_list if t.get("done"))
            partner_id = profile.get("partner_id")
            p_txt = f"<@{partner_id}>" if partner_id else "미등록"
            return f"🌱 오늘 목표 `{done_cnt}/{len(tasks_list)}` · 💑 파트너 {p_txt}"
        return "☀️ 일일 루틴 · 주간 미션 · 🪙⇄💎 환전소 · 업적 쇼케이스 · 미니대전"

    def _build_category_page_embed(self, category: str, page: int) -> discord.Embed:
        cat_meta = CATEGORY_INFO.get(category, CATEGORY_INFO["general"])
        cat_pages = self._pages_cache.get(category, [])
        page = max(0, min(page, len(cat_pages) - 1))
        page_obj = cat_pages[page]
        items = page_obj.get("items", [])

        global_cur, global_tot = self._get_global_page_info(category, page)
        r, g, b = cat_meta["color"]

        num_badges = ["1️⃣", "2️⃣", "3️⃣", "4️⃣", "5️⃣", "6️⃣", "7️⃣", "8️⃣"]
        item_lines = []
        for idx, it in enumerate(items[:8]):
            nb = num_badges[idx] if idx < len(num_badges) else "•"
            it_perm = it.get("perm", PERM_USER)
            perm_suffix = (
                " `👑봇주`" if it_perm == PERM_OWNER
                else (" `🛡️관리자`" if it_perm == PERM_ADMIN else "")
            )
            is_it_on, it_fk = self._is_callback_enabled_in_guild(it.get("cb"))
            if not is_it_on:
                state_suffix = " `🔴OFF`"
            elif it_fk in core.DEFAULT_OFF_FEATURE_KEYS:
                state_suffix = " `🟢ON`"
            else:
                state_suffix = ""
            lbl_clean = _RE_DASH_LABEL_PREFIX.sub("", str(it.get("label") or "")).strip()
            desc_clean = _RE_DASH_DESC_PREFIX.sub("", str(it.get("desc") or "")).strip()
            item_lines.append(
                f"{nb} {it['emoji']} **{lbl_clean}**{perm_suffix}{state_suffix} — {desc_clean}"
            )

        ctx_line = self._build_context_summary_for_page(category, page)
        short_labels = self._get_category_page_short_labels(category, len(cat_pages))
        page_tabs = "  ·  ".join(
            f"**`{lbl}`**" if i == page else f"{lbl}"
            for i, lbl in enumerate(short_labels)
        )

        desc_lines = [
            f"📑 {page_tabs}",
            f"> {ctx_line}",
            "",
            f"### {page_obj['page_title']}",
            "\n\n".join(item_lines),
        ]

        embed = discord.Embed(
            title=f"{cat_meta['title']} ({page + 1}/{len(cat_pages)}p)",
            description="\n".join(desc_lines),
            color=discord.Color.from_rgb(r, g, b),
            timestamp=datetime.datetime.now(core.KST),
        )
        embed.set_footer(text=f"전체 {global_cur}/{global_tot}p")
        return embed

    def _build_sub_mode_embed(self) -> discord.Embed:
        sub_def = self._get_sub_mode_definition()
        if self.current_category == "home":
            r, g, b = (0, 204, 221)
            breadcrumb = f"🧭 `홈` › **{sub_def['title']}**"
        else:
            cat_meta = CATEGORY_INFO.get(self.current_category, CATEGORY_INFO["general"])
            r, g, b = cat_meta["color"]
            breadcrumb = f"🧭 `홈` › **{cat_meta['label']}** `{self.current_page + 1}p` › **{sub_def['title']}**"

        req_perm = sub_def.get("perm", PERM_USER)
        perm_txt = PERM_BADGES.get(req_perm, "👤 일반 이용자")

        btn_chips = []
        for b_label, b_emoji, _, b_cb in sub_def.get("buttons", []):
            is_b_on, _ = self._is_callback_enabled_in_guild(b_cb)
            off_tag = "" if is_b_on else " `🔴OFF`"
            btn_chips.append(f"{b_emoji} **{b_label}**{off_tag}")

        grouped_lines = []
        for i in range(0, len(btn_chips), 2):
            pair = btn_chips[i : i + 2]
            grouped_lines.append("• " + "  ·  ".join(pair))

        desc_lines = [
            f"{breadcrumb}  ·  🔐 `{perm_txt}`",
            f"> {sub_def.get('desc', '')}",
            "",
            "\n".join(grouped_lines),
        ]
        if self.sub_mode == "meal_recommendation":
            recommendations = self._get_meal_recommendations()
            desc_lines.extend([
                "",
                "### 오늘의 식사 추천",
                f"🌅 **아침** · {recommendations['breakfast']}",
                f"☀️ **점심** · {recommendations['lunch']}",
                f"🌙 **저녁** · {recommendations['dinner']}",
                "",
                "🎲 취향·인기 가중치 없이 메뉴 목록에서 생 랜덤으로 뽑았습니다.",
            ])

        embed = discord.Embed(
            title=sub_def["title"],
            description="\n".join(desc_lines),
            color=discord.Color.from_rgb(r, g, b),
            timestamp=datetime.datetime.now(core.KST),
        )
        return embed

    async def _enter_sub_mode(self, interaction: discord.Interaction, mode_key: str):
        if self.message and interaction.message and self.message.id != interaction.message.id:
            # 다른(임시) 메시지에서 호출된 경우 원본 대시보드를 건드리지 않고 새 인스턴스로 표시
            fresh = MasterDashboardView(
                bot=self.bot or interaction.client,
                user=interaction.user,
                guild=interaction.guild or self.guild,
                data=self.data,
            )
            fresh.current_category = self.current_category
            fresh.current_page = self.current_page
            fresh.message = interaction.message
            fresh.sub_mode = mode_key
            fresh.refresh_components()
            await core.safe_edit_response(interaction, embed=fresh.build_current_embed(), view=fresh)
            return
        if self.sub_mode != mode_key:
            self._push_nav_history()
        self.sub_mode = mode_key
        self.refresh_components()
        await core.safe_edit_response(interaction, embed=self.build_current_embed(), view=self)

    # ==========================================================
    # 🌐 1. 일반 (General) 콜백 구현부
    # ==========================================================
    async def _act_attendance(self, interaction: discord.Interaction):
        try:
            await core.safe_defer(interaction)
            embed, file, view = await dday.execute_and_build_attendance_response(interaction, self.bot or interaction.client)
            self.data = await asyncio.to_thread(core.load_data)
            self.refresh_components()
            try:
                await core.safe_edit_response(interaction, embed=self.build_current_embed(), view=self)
            except Exception:
                pass
            if file:
                await core.send_v2(interaction.followup, embed=embed, file=file, view=view, wait=True)
            else:
                await core.send_v2(interaction.followup, embed=embed, view=view, wait=True)
        except Exception as e:
            await core.safe_send_response(interaction, core.format_user_error(e, action="출석체크 처리"), ephemeral=True)

    async def _act_att_calendar(self, interaction: discord.Interaction):
        try:
            await core.safe_defer(interaction)
            guild_id = interaction.guild_id or 0
            guild_name = interaction.guild.name if interaction.guild else "개인 메시지(DM)"
            cal_info = await asyncio.to_thread(
                core.build_monthly_attendance_calendar,
                guild_id,
                guild_name,
                interaction.user.id,
                interaction.user.display_name,
            )
            view = dday.AttendanceCalendarView(self.bot or interaction.client, interaction.user, cal_info)
            await core.send_v2(interaction.followup, embed=view.build_embed(), view=view, wait=True)
        except Exception as e:
            await core.safe_send_response(interaction, core.format_user_error(e, action="출석 달력 로드"), ephemeral=True)

    async def _act_att_ranking(self, interaction: discord.Interaction):
        try:
            await core.safe_defer(interaction)
            data = await asyncio.to_thread(core.load_data)
            init_scope = "guild" if interaction.guild else "global"
            view = dday.AttendanceRankingView(interaction, data, initial_scope=init_scope, initial_sort="total")
            await core.send_v2(
                interaction.followup,
                embed=view.build_embed(),
                view=view,
                allowed_mentions=discord.AllowedMentions.none(),
                wait=True,
            )
        except Exception as e:
            await core.safe_send_response(interaction, core.format_user_error(e, action="출석 랭킹 조회"), ephemeral=True)

    async def _act_dday_list(self, interaction: discord.Interaction):
        try:
            await core.safe_defer(interaction)
            data = await asyncio.to_thread(core.load_data)
            view = dday.DDayListBoardView(self.bot or interaction.client, interaction.user, data, guild=interaction.guild)
            msg = await core.send_v2(interaction.followup, embed=view.build_embed(), view=view, wait=True)
            view.message = msg
        except Exception as e:
            await core.safe_send_response(interaction, core.format_user_error(e, action="D-Day 전광판 조회"), ephemeral=True)

    async def _act_birthday_board(self, interaction: discord.Interaction):
        try:
            await core.safe_defer(interaction)
            guild = interaction.guild

            def _load_bday_data() -> dict:
                with core._DATA_LOCK:
                    d = core.load_data()
                    if guild is not None and core.maybe_migrate_legacy_birthdays_for_guild_in_data(d, guild) > 0:
                        core.save_data(d)
                    return d

            data = await asyncio.to_thread(_load_bday_data)
            view = dday.BirthdayBoardView(interaction.user, guild, data)
            embed, banner_file = await view.build_embed_and_banner()
            send_kw: dict = {"embed": embed, "view": view, "wait": True}
            if banner_file is not None:
                send_kw["file"] = banner_file
            msg = await core.send_v2(interaction.followup, **send_kw)
            view.message = msg
        except Exception as e:
            await core.safe_send_response(interaction, core.format_user_error(e, action="생일 전광판 조회"), ephemeral=True)

    async def _act_sekai_schedule_hub(self, interaction: discord.Interaction):
        await self._enter_sub_mode(interaction, "sekai_schedule")

    async def _sub_sekai_forecast_cal(self, interaction: discord.Interaction):
        try:
            await core.safe_defer(interaction)
            now = datetime.datetime.now(core.KST)
            view = dday.EventForecastView(interaction.user, now.year, now.month)
            embed = await asyncio.to_thread(view.build_embed)
            await core.send_v2(interaction.followup, embed=embed, view=view, wait=True)
        except Exception as e:
            await core.safe_send_response(interaction, core.format_user_error(e, action="미래시 조회"), ephemeral=True)

    async def _sub_sekai_live_kr(self, interaction: discord.Interaction):
        await self._send_sekai_live_event(interaction, "kr")

    async def _sub_sekai_live_jp(self, interaction: discord.Interaction):
        await self._send_sekai_live_event(interaction, "jp")

    async def _send_sekai_live_event(self, interaction: discord.Interaction, server_code: str):
        try:
            await core.safe_defer(interaction)
            info = await asyncio.to_thread(core.fetch_live_event_and_gacha_info, server_code)
            ev = info.get("event")
            gachas = info.get("gachas", [])
            embed = discord.Embed(
                title=f"🎶 프로세카 {info.get('server_label', server_code.upper())} 실시간 이벤트 & 가챠",
                color=discord.Color.from_rgb(0, 204, 221),
                timestamp=datetime.datetime.now(core.KST),
            )
            if ev:
                ev_name = ev.get("name", "제목 없음")
                ev_type = core.EVENT_TYPE_MAP.get(ev.get("eventType", ""), "🎵 이벤트")
                start_ms = ev.get("startAt", 0)
                end_ms = ev.get("aggregateAt") or ev.get("closedAt") or 0
                start_dt = datetime.datetime.fromtimestamp(start_ms / 1000, tz=core.KST).strftime("%Y-%m-%d %H:%M") if start_ms else "-"
                end_dt = datetime.datetime.fromtimestamp(end_ms / 1000, tz=core.KST).strftime("%Y-%m-%d %H:%M") if end_ms else "-"
                galaxy_bar = core.get_timestamp_galaxy_bar(start_ms, end_ms)
                embed.add_field(
                    name=f"🏆 [{info.get('event_status', '진행중')}] {ev_name}",
                    value=f"• **종류:** {ev_type} (ID: `{ev.get('id')}`)\n• **기간:** `{start_dt}` ~ `{end_dt}` (KST)\n└ {galaxy_bar}",
                    inline=False,
                )
            if gachas:
                g_lines = []
                for g_item in gachas[:5]:
                    g_name = g_item.get("name", "가챠")
                    g_end_ms = g_item.get("endAt", 0)
                    g_end_dt = datetime.datetime.fromtimestamp(g_end_ms / 1000, tz=core.KST).strftime("%m/%d %H:%M") if g_end_ms else "-"
                    g_lines.append(f"• **{g_name}** (종료: `{g_end_dt}`)")
                embed.add_field(name=f"🎰 진행 중인 가챠 배너 ({len(gachas)}개)", value="\n".join(g_lines), inline=False)
            view = gacha.EventInfoView(self.bot or interaction.client, interaction.user)
            await core.send_v2(interaction.followup, embed=embed, view=view, wait=True)
        except Exception as e:
            await core.safe_send_response(interaction, core.format_user_error(e, action="실시간 이벤트 조회"), ephemeral=True)

    async def _act_playlist_studio(self, interaction: discord.Interaction):
        try:
            await core.safe_defer(interaction)
            data = await asyncio.to_thread(core.load_data)
            view = music.PlaylistStudioView(interaction.user, interaction.user, data)
            await core.send_v2(interaction.followup, embed=view.build_embed(), view=view, wait=True)
        except Exception as e:
            await core.safe_send_response(interaction, core.format_user_error(e, action="플레이리스트 스튜디오"), ephemeral=True)

    async def _act_music_now(self, interaction: discord.Interaction):
        try:
            await core.safe_defer(interaction)
            data = await asyncio.to_thread(core.load_data)
            prefs = core.get_guild_music_prefs(data, interaction.guild_id)
            track_info, err = await core.get_recommended_music(prefs)
            if err or not track_info:
                await interaction.followup.send(f"❌ **음악 선곡 실패:** {err or '추천 곡을 찾을 수 없습니다.'}", ephemeral=True)
                return
            bot_ref = self.bot or interaction.client
            embed, view = bot_ref.build_music_embed_and_view(track_info, prefs, is_morning=False)
            await core.send_v2(interaction.followup, embed=embed, view=view, wait=True)
        except Exception as e:
            await core.safe_send_response(interaction, core.format_user_error(e, action="음악 추천"), ephemeral=True)

    async def _act_home_shortcuts(self, interaction: discord.Interaction):
        try:
            await core.safe_defer(interaction, ephemeral=True)
            data = await asyncio.to_thread(core.load_data)
            edit_view = HomeShortcutEditView(
                bot=self.bot or interaction.client,
                user=interaction.user,
                guild=interaction.guild,
                data=data,
                parent_view=self,
            )
            await core.send_v2(interaction.followup, embed=edit_view.build_embed(), view=edit_view, ephemeral=True, wait=True)
        except Exception as e:
            await core.safe_send_response(interaction, core.format_user_error(e, action="홈 즐겨찾기 편집기 로드"), ephemeral=True)

    async def _act_mood_radio(self, interaction: discord.Interaction):
        try:
            from cogs.music import open_mood_radio_from_interaction
            await open_mood_radio_from_interaction(interaction, ephemeral=False)
        except Exception as e:
            await core.safe_send_response(interaction, core.format_user_error(e, action="무드 음성 라디오 로드"), ephemeral=True)

    async def _act_guild_events(self, interaction: discord.Interaction):
        try:
            from cogs.community import open_guild_event_hub_from_interaction
            await open_guild_event_hub_from_interaction(interaction, ephemeral=False)
        except Exception as e:
            await core.safe_send_response(interaction, core.format_user_error(e, action="예약 이벤트 신청표 로드"), ephemeral=True)

    async def _act_music_vault(self, interaction: discord.Interaction):
        try:
            music_cog = self._find_cog_with_attr("my_music_library_cmd")
            if music_cog:
                await music_cog.my_music_library_cmd.callback(music_cog, interaction)
            else:
                await core.safe_send_response(interaction, "❌ 음악 모듈을 찾을 수 없습니다.", ephemeral=True)
        except Exception as e:
            await core.safe_send_response(interaction, core.format_user_error(e, action="내 음악보관함 로드"), ephemeral=True)

    async def _act_music_voice_hub(self, interaction: discord.Interaction):
        await self._enter_sub_mode(interaction, "music_voice")

    async def _act_music_quick_play(self, interaction: discord.Interaction):
        try:
            if not interaction.guild:
                await core.safe_send_response(interaction, "❌ 서버 채널에서만 사용할 수 있습니다.", ephemeral=True)
                return
            import cogs.music as music_mod
            player = music_mod.get_voice_player(interaction.client, interaction.guild)
            await core.safe_send_modal(interaction, music_mod.VoiceQuickPlayModal(player))
        except Exception as e:
            await core.safe_send_response(interaction, core.format_user_error(e, action="즉석 재생 창 열기"), ephemeral=True)

    async def _act_music_remote(self, interaction: discord.Interaction):
        try:
            if not interaction.guild:
                await core.safe_send_response(interaction, "❌ 서버 채널에서만 사용할 수 있습니다.", ephemeral=True)
                return
            import cogs.music as music_mod
            player = music_mod.get_voice_player(interaction.client, interaction.guild)
            view = music_mod.VoicePlayerControlView(player)
            embed = view.build_embed()
            if player.tracks:
                sent = await core.safe_send_response(interaction, embed=embed, view=view, ephemeral=False)
                if sent:
                    player.control_message = sent
            else:
                await core.safe_send_response(
                    interaction,
                    content="💡 현재 재생 중인 대기열이 없습니다. 아래 리모컨의 **곡추가** 버튼으로 바로 재생을 시작할 수 있어요!",
                    embed=embed,
                    view=view,
                    ephemeral=True,
                )
        except Exception as e:
            await core.safe_send_response(interaction, core.format_user_error(e, action="음성 리모컨 호출"), ephemeral=True)

    async def _act_music_queue(self, interaction: discord.Interaction):
        try:
            if not interaction.guild:
                await core.safe_send_response(interaction, "❌ 서버 채널에서만 사용할 수 있습니다.", ephemeral=True)
                return
            import cogs.music as music_mod
            player = music_mod.get_voice_player(interaction.client, interaction.guild)
            view = music_mod.VoiceQueueView(player, page=max(0, player.current_index // 10) if player.tracks else 0)
            await core.safe_send_response(interaction, embed=view.build_embed(), view=view, ephemeral=True)
        except Exception as e:
            await core.safe_send_response(interaction, core.format_user_error(e, action="실시간 대기열 열기"), ephemeral=True)

    def _make_filter_cb(self, preset_key: str) -> Callable[[discord.Interaction], Awaitable[None]]:
        async def _cb(interaction: discord.Interaction):
            try:
                music_cog = self._find_cog_with_attr("audio_filter_cmd")
                if music_cog:
                    await music_cog.audio_filter_cmd.callback(music_cog, interaction, 효과=preset_key)
                else:
                    await core.safe_send_response(interaction, "❌ 음악 모듈을 찾을 수 없습니다.", ephemeral=True)
            except Exception as e:
                await core.safe_send_response(interaction, core.format_user_error(e, action="음향효과 변경"), ephemeral=True)
        _cb._feat_cb_name = "_sub_music_filter"
        return _cb

    async def _act_music_filter_cycle(self, interaction: discord.Interaction):
        try:
            if not interaction.guild:
                await core.safe_send_response(interaction, "❌ 서버 채널에서만 사용할 수 있습니다.", ephemeral=True)
                return
            import cogs.music as music_mod
            player = music_mod.get_voice_player(interaction.client, interaction.guild)
            order = music_mod.VOICE_AUDIO_FILTER_ORDER
            cur = player.audio_filter if player.audio_filter in order else "off"
            next_key = order[(order.index(cur) + 1) % len(order)]
            music_cog = self._find_cog_with_attr("audio_filter_cmd")
            if music_cog:
                await music_cog.audio_filter_cmd.callback(music_cog, interaction, 효과=next_key)
            else:
                await core.safe_send_response(interaction, "❌ 음악 모듈을 찾을 수 없습니다.", ephemeral=True)
        except Exception as e:
            await core.safe_send_response(interaction, core.format_user_error(e, action="음향효과 순환"), ephemeral=True)

    def _make_speed_cb(self, speed_val: float) -> Callable[[discord.Interaction], Awaitable[None]]:
        async def _cb(interaction: discord.Interaction):
            try:
                music_cog = self._find_cog_with_attr("playback_speed_cmd")
                if music_cog:
                    await music_cog.playback_speed_cmd.callback(music_cog, interaction, 속도=str(speed_val))
                else:
                    await core.safe_send_response(interaction, "❌ 음악 모듈을 찾을 수 없습니다.", ephemeral=True)
            except Exception as e:
                await core.safe_send_response(interaction, core.format_user_error(e, action="배속 변경"), ephemeral=True)
        _cb._feat_cb_name = "_sub_music_speed"
        return _cb

    async def _act_music_headset_toggle(self, interaction: discord.Interaction):
        try:
            music_cog = self._find_cog_with_attr("headset_toggle_cmd")
            if music_cog:
                await music_cog.headset_toggle_cmd.callback(music_cog, interaction, 모드=None)
            else:
                await core.safe_send_response(interaction, "❌ 음악 모듈을 찾을 수 없습니다.", ephemeral=True)
        except Exception as e:
            await core.safe_send_response(interaction, core.format_user_error(e, action="헤드셋 제어"), ephemeral=True)

    async def _act_audio_test(self, interaction: discord.Interaction):
        if not await self.check_admin_permission(interaction, action_name="440Hz 음성 오디오 진단"):
            return
        try:
            voice_state = interaction.user.voice if isinstance(interaction.user, discord.Member) else None
            if not voice_state or not voice_state.channel:
                await core.safe_send_response(
                    interaction,
                    "❌ 먼저 오디오를 진단할 **음성채널**에 입장하신 뒤 버튼을 눌러주세요!",
                    ephemeral=True,
                )
                return
            music_cog = self._find_cog_with_attr("audio_test_cmd")
            if music_cog:
                await music_cog.audio_test_cmd.callback(music_cog, interaction)
            else:
                await core.safe_send_response(interaction, "❌ 오디오 진단 모듈을 찾을 수 없습니다.", ephemeral=True)
        except Exception as e:
            await core.safe_send_response(interaction, core.format_user_error(e, action="오디오 진단"), ephemeral=True)

    async def _act_server_stats(self, interaction: discord.Interaction):
        try:
            if not interaction.guild:
                await core.safe_send_response(interaction, "❌ 서버 채널에서만 조회할 수 있습니다.", ephemeral=True)
                return
            await core.safe_defer(interaction)
            stats_cog = next((c for c in getattr(interaction.client, "cogs", {}).values() if hasattr(c, "_flush_msg_stats")), None)
            if stats_cog:
                await stats_cog._flush_msg_stats()
            data = await asyncio.to_thread(core.load_data)
            view = stats.ServerStatsDashboardView(interaction.guild, data, user=interaction.user)
            embed = view.build_embed()
            await core.send_v2(interaction.followup, embed=embed, view=view, wait=True)
        except Exception as e:
            await core.safe_send_response(interaction, core.format_user_error(e, action="서버 통계 생성"), ephemeral=True)

    async def _act_activity_rank(self, interaction: discord.Interaction):
        try:
            if not interaction.guild:
                await core.safe_send_response(interaction, "❌ 서버 채널에서만 조회할 수 있습니다.", ephemeral=True)
                return
            await core.safe_defer(interaction)
            stats_cog = next((c for c in getattr(interaction.client, "cogs", {}).values() if hasattr(c, "_flush_rank_stats")), None)
            if stats_cog:
                stats_cog._ensure_guild_voice_seeded(interaction.guild)
                await stats_cog._flush_rank_stats(settle_live=True, guild_id=interaction.guild.id)
                live_chat, live_voice = stats_cog._get_live_rank_maps(interaction.guild.id)
            else:
                live_chat, live_voice = {}, {}
            data = await asyncio.to_thread(core.load_data)
            view = stats.ActivityRankView(
                guild=interaction.guild,
                data=data,
                target_user=interaction.user,
                mode="profile",
                page=0,
                user=interaction.user,
                live_chat_map=live_chat,
                live_voice_map=live_voice,
            )
            embed, files = await view.build_embed_and_files()
            view._rebuild_items()
            sent_msg = None
            if files:
                try:
                    sent_msg = await core.send_v2(interaction.followup, embed=embed, files=files, view=view, wait=True)
                except Exception as send_err:
                    print(f"⚠️ [dashboard] 랭크 카드 첨부 전송 실패 (임베드 폴백): {send_err}", flush=True)
                    fallback_embed = view.build_embed(has_card_image=False)
                    sent_msg = await core.send_v2(interaction.followup, embed=fallback_embed, view=view, wait=True)
            else:
                sent_msg = await core.send_v2(interaction.followup, embed=embed, view=view, wait=True)
            if sent_msg is not None:
                view.message = sent_msg
        except Exception as e:
            await core.safe_send_response(interaction, core.format_user_error(e, action="활동 랭크 조회"), ephemeral=True)

    async def _act_recruit(self, interaction: discord.Interaction):
        try:
            if not interaction.guild:
                await core.safe_send_response(interaction, "❌ 서버 채널에서만 모집할 수 있습니다.", ephemeral=True)
                return
            await core.safe_send_modal(interaction, stats.RecruitModal())
        except Exception as e:
            await core.safe_send_response(interaction, core.format_user_error(e, action="파티 모집 모달 열기"), ephemeral=True)

    async def _act_weather(self, interaction: discord.Interaction):
        try:
            await core.safe_defer(interaction)
            w_info, err = await asyncio.to_thread(core.fetch_accurate_weather_sync, "서울")
            if err or not w_info:
                await interaction.followup.send(f"❌ **날씨 조회 실패:** {err}", ephemeral=True)
                return
            view = stats.WeatherRefreshView("서울", w_info, user=interaction.user)
            await core.send_v2(interaction.followup, embed=view.build_embed(), view=view, wait=True)
        except Exception as e:
            await core.safe_send_response(interaction, core.format_user_error(e, action="날씨 조회"), ephemeral=True)

    async def _act_relay_novel_hub(self, interaction: discord.Interaction):
        await self._enter_sub_mode(interaction, "relay_novel")

    async def _sub_relay_start(self, interaction: discord.Interaction):
        if not interaction.guild:
            await core.safe_send_response(interaction, "❌ 서버 채널에서만 사용할 수 있습니다.", ephemeral=True)
            return
        await core.safe_send_modal(interaction, RelayStartQuickModal(self.bot or interaction.client))

    async def _sub_relay_status(self, interaction: discord.Interaction):
        comm_cog = self._find_cog_with_attr("relay_status_cmd")
        if comm_cog:
            await comm_cog.relay_status_cmd.callback(comm_cog, interaction)
        else:
            await core.safe_send_response(interaction, "❌ 릴레이 소설 모듈을 찾을 수 없습니다.", ephemeral=True)

    async def _sub_relay_archive(self, interaction: discord.Interaction):
        comm_cog = self._find_cog_with_attr("relay_list_cmd")
        if comm_cog:
            await comm_cog.relay_list_cmd.callback(comm_cog, interaction)
        else:
            await core.safe_send_response(interaction, "❌ 릴레이 소설 모듈을 찾을 수 없습니다.", ephemeral=True)

    async def _sub_relay_cancel(self, interaction: discord.Interaction):
        comm_cog = self._find_cog_with_attr("relay_cancel_cmd")
        if comm_cog:
            await comm_cog.relay_cancel_cmd.callback(comm_cog, interaction)
        else:
            await core.safe_send_response(interaction, "❌ 릴레이 소설 모듈을 찾을 수 없습니다.", ephemeral=True)

    async def _act_suggestion(self, interaction: discord.Interaction):
        try:
            sugg_view = stats.SuggestionTypeSelectView(self.bot or interaction.client)
            await core.safe_send_response(interaction, embed=sugg_view.build_overview_embed(), view=sugg_view, ephemeral=True)
        except Exception as e:
            await core.safe_send_response(interaction, core.format_user_error(e, action="건의함 열기"), ephemeral=True)

    async def _act_sponsor(self, interaction: discord.Interaction):
        try:
            bot_ref = self.bot or interaction.client
            bot_user = getattr(bot_ref, "user", None) if bot_ref else None
            embed = stats.build_sponsor_embed(bot_user)
            view = stats.SponsorView()
            await core.safe_send_response(interaction, embed=embed, view=view, ephemeral=True)
        except Exception as e:
            await core.safe_send_response(interaction, core.format_user_error(e, action="후원 안내 열기"), ephemeral=True)

    async def _act_invite(self, interaction: discord.Interaction):
        try:
            bot_ref = self.bot or interaction.client
            bot_user = getattr(bot_ref, "user", None) if bot_ref else None
            app_id = getattr(bot_ref, "application_id", None) or (getattr(bot_user, "id", None) if bot_user else None)
            embed = stats.build_invite_embed(bot_user, app_id=app_id)
            view = stats.InviteHubView(bot_user or app_id)
            await core.safe_send_response(interaction, embed=embed, view=view, ephemeral=True)
        except Exception as e:
            await core.safe_send_response(interaction, core.format_user_error(e, action="봇 초대 안내 열기"), ephemeral=True)

    async def _act_terms_privacy(self, interaction: discord.Interaction):
        try:
            view = stats.TermsPrivacyView(tab="tos")
            await core.safe_send_response(interaction, embed=view.build_embed(), view=view, ephemeral=True)
        except Exception as e:
            await core.safe_send_response(interaction, core.format_user_error(e, action="약관·개인정보 안내 열기"), ephemeral=True)

    async def _act_user_data_delete(self, interaction: discord.Interaction):
        try:
            view = stats.UserDataDeleteView(interaction.user)
            await core.safe_send_response(interaction, embed=view.build_embed(), view=view, ephemeral=True)
        except Exception as e:
            await core.safe_send_response(interaction, core.format_user_error(e, action="데이터 삭제 확인창 열기"), ephemeral=True)

    async def _sub_reset_guild_all(self, interaction: discord.Interaction):
        try:
            if not interaction.guild or not isinstance(interaction.user, discord.Member):
                await core.safe_send_response(interaction, "❌ 서버 채널에서만 실행할 수 있습니다.", ephemeral=True)
                return
            if not interaction.user.guild_permissions.administrator:
                await core.safe_send_response(
                    interaction,
                    "❌ 서버 데이터 전체 파기는 **서버 관리자(Administrator)** 만 실행할 수 있습니다.",
                    ephemeral=True,
                )
                return
            view = stats.GuildDataDeleteView(interaction.user, interaction.guild.id, interaction.guild.name)
            await core.safe_send_response(interaction, embed=view.build_embed(), view=view, ephemeral=True)
        except Exception as e:
            await core.safe_send_response(interaction, core.format_user_error(e, action="서버 데이터 파기 확인창 열기"), ephemeral=True)

    async def _act_feature_search(self, interaction: discord.Interaction):
        try:
            await core.safe_send_modal(interaction, DashboardFeatureSearchModal(self))
        except Exception as e:
            await core.safe_send_response(interaction, core.format_user_error(e, action="기능 검색 창 열기"), ephemeral=True)

    async def _act_achievements(self, interaction: discord.Interaction):
        try:
            await core.safe_defer(interaction, ephemeral=True)
            gid = interaction.guild_id or 0
            view = routine.ShowcaseView(interaction.user, gid, tab="badges")
            await core.send_v2(interaction.followup, embed=view.build_embed(), view=view, ephemeral=True)
        except Exception as e:
            await core.safe_send_response(interaction, core.format_user_error(e, action="업적·뱃지 현황 로드"), ephemeral=True)

    async def _act_open_help(self, interaction: discord.Interaction):
        try:
            embed = help_cog.build_help_embed("all", "", 0)
            view = help_cog.HelpCategoryView(bot_instance=self.bot or interaction.client, category="all", search_kw="", author=interaction.user)
            await core.safe_send_response(interaction, embed=embed, view=view, ephemeral=True)
        except Exception as e:
            await core.safe_send_response(interaction, core.format_user_error(e, action="도움말 열기"), ephemeral=True)

    # ==========================================================
    # ⚙️ 2. 고급 (Advanced) 콜백 구현부 (서버 관리자 vs 봇 주인 엄격 분리)
    # ==========================================================
    async def _act_admin_feature_toggle(self, interaction: discord.Interaction):
        if not await self.check_admin_permission(interaction, action_name="서버 기능 ON/OFF 제어판"):
            return
        data = await asyncio.to_thread(core.load_data)
        self.data = data
        init_mod = CATEGORY_PAGE_TO_MODULE_MAP.get(
            (self.current_category, self.current_page), "mod_general"
        )
        t_view = GuildFeatureToggleView(
            bot=self.bot or interaction.client,
            user=interaction.user,
            guild=interaction.guild,
            data=data,
            parent_view=self,
            initial_module_key=init_mod,
        )
        await core.safe_edit_response(interaction, embed=t_view.build_embed(), view=t_view)

    async def _act_admin_auto_role(self, interaction: discord.Interaction):
        if not await self.check_admin_permission(interaction, action_name="자동 역할 지급 설정", require_roles_perm=True):
            return
        await core.safe_defer(interaction, ephemeral=True)
        data = await asyncio.to_thread(core.load_data)
        cfg = community_core.get_welcome_config(data, interaction.guild.id)
        ar_view = roles.AutoRoleConfigView(interaction.user.id, interaction.guild, cfg)
        await core.send_v2(interaction.followup, embed=ar_view.build_embed(), view=ar_view, ephemeral=True, wait=True)

    async def _act_admin_role_hub(self, interaction: discord.Interaction):
        if not await self.check_admin_permission(interaction, action_name="역할 통합 관리", require_roles_perm=True):
            return
        await self._enter_sub_mode(interaction, "admin_roles")

    async def _sub_role_bulk_manage(self, interaction: discord.Interaction):
        if not await self.check_admin_permission(interaction, action_name="역할 전체 지급·제거", require_roles_perm=True):
            return
        await core.safe_defer(interaction, ephemeral=True)
        await roles._ensure_guild_members(interaction.guild)
        bulk_view = roles.BulkRoleManageView(guild=interaction.guild, author=interaction.user)
        await core.send_v2(interaction.followup, embed=bulk_view.build_embed(), view=bulk_view, ephemeral=True, wait=True)

    async def _act_admin_quick_role(self, interaction: discord.Interaction):
        if not await self.check_admin_permission(interaction, action_name="사진 스타일 역할버튼 제작", require_roles_perm=True):
            return
        await core.safe_send_modal(interaction, roles.QuickRoleButtonModal(target_channel=interaction.channel))

    async def _act_admin_role_studio(self, interaction: discord.Interaction):
        if not await self.check_admin_permission(interaction, action_name="반응역할 종합 스튜디오", require_roles_perm=True):
            return
        studio = roles.ReactionRoleStudioView(interaction.guild, interaction.user)
        await core.safe_send_response(interaction, embed=studio.build_dashboard_embed(), view=studio, ephemeral=True)

    async def _act_admin_announce(self, interaction: discord.Interaction):
        if not await self.check_admin_permission(interaction, action_name="스마트 공지 발송"):
            return
        await core.safe_defer(interaction, ephemeral=True)
        preview_view = logger.AnnouncementPreviewView(
            author=interaction.user,
            guild=interaction.guild,
            target_channel=interaction.channel,
            title="서버 공식 소식 및 안내사항",
            content="공지 본문을 작성하거나 추천 템플릿을 불러와 주세요.",
        )
        await core.send_v2(interaction.followup, content=preview_view.build_preview_content(),
            embed=preview_view.build_embed(),
            view=preview_view,
            ephemeral=True,
            wait=True,)

    async def _act_admin_ticket_hub(self, interaction: discord.Interaction):
        if not await self.check_admin_permission(interaction, action_name="1:1 문의 티켓 설정"):
            return
        await self._enter_sub_mode(interaction, "admin_ticket")

    async def _sub_ticket_create_panel(self, interaction: discord.Interaction):
        if not await self.check_admin_permission(interaction, action_name="1:1 티켓 패널 생성"):
            return
        ticket_cog = self._find_cog_with_attr("ticket_panel_cmd")
        if ticket_cog:
            await ticket_cog.ticket_panel_cmd.callback(
                ticket_cog,
                interaction,
                채널=interaction.channel if isinstance(interaction.channel, discord.TextChannel) else None,
                제목=None,
                설명=None,
                버튼이름=None,
            )
        else:
            await core.safe_send_response(interaction, "❌ 티켓 모듈을 찾을 수 없습니다.", ephemeral=True)

    async def _sub_ticket_panel_manager(self, interaction: discord.Interaction):
        if not await self.check_admin_permission(interaction, action_name="1:1 문의 티켓 관리"):
            return
        ticket_cog = self._find_cog_with_attr("ticket_manage_cmd")
        if ticket_cog:
            await ticket_cog.ticket_manage_cmd.callback(ticket_cog, interaction)
            return
        if not interaction.guild:
            await core.safe_send_response(interaction, "❌ 서버 채널에서만 사용할 수 있습니다.", ephemeral=True)
            return
        try:
            from cogs import tickets as _tickets_mod
            await core.safe_defer(interaction, ephemeral=True)
            view = _tickets_mod.TicketPanelManagerView(
                guild_id=interaction.guild.id,
                author_id=interaction.user.id,
            )
            embed = _tickets_mod._build_ticket_manager_embed(
                interaction.guild.id,
                view.selected_panel_id,
                interaction.guild,
            )
            sent_msg = await core.send_v2(interaction.followup, embed=embed, view=view, ephemeral=True, wait=True)
            view.message = sent_msg
        except Exception:
            await core.safe_send_response(interaction, "❌ 티켓 모듈을 찾을 수 없습니다.", ephemeral=True)

    async def _sub_ticket_role_config(self, interaction: discord.Interaction):
        if not await self.check_admin_permission(interaction, action_name="1:1 티켓 역할 설정"):
            return
        ticket_cog = self._find_cog_with_attr("ticket_config_cmd")
        if ticket_cog:
            await ticket_cog.ticket_config_cmd.callback(
                ticket_cog,
                interaction,
                패널채널=None,
                담당자역할=None,
                카테고리=None,
                로그채널=None,
                방식=None,
                최대티켓수=None,
                버튼이름=None,
            )
        else:
            await core.safe_send_response(interaction, "❌ 티켓 모듈을 찾을 수 없습니다.", ephemeral=True)

    async def _act_admin_ticket_list(self, interaction: discord.Interaction):
        ticket_cog = self._find_cog_with_attr("ticket_list_cmd")
        if ticket_cog:
            await ticket_cog.ticket_list_cmd.callback(ticket_cog, interaction)
        else:
            await core.safe_send_response(interaction, "❌ 티켓 모듈을 찾을 수 없습니다.", ephemeral=True)

    async def _act_admin_temp_voice(self, interaction: discord.Interaction):
        if not await self.check_admin_permission(interaction, action_name="임시 음성방 설정", require_strict_admin=True):
            return
        await core.safe_defer(interaction, ephemeral=True)
        data = await asyncio.to_thread(core.load_data)
        cfg = community_core.get_temp_voice_config(data, interaction.guild.id)
        setup_view = community.TempVoiceSetupView(interaction.user.id, interaction.guild, cfg)
        await core.send_v2(interaction.followup, embed=setup_view.build_embed(), view=setup_view, ephemeral=True, wait=True)

    async def _act_admin_welcome(self, interaction: discord.Interaction):
        if not await self.check_admin_permission(interaction, action_name="환영/작별 배너 설정"):
            return
        await core.safe_defer(interaction, ephemeral=True)
        data = await asyncio.to_thread(core.load_data)
        cfg = community_core.get_welcome_config(data, interaction.guild.id)
        w_view = community.WelcomeConfigView(interaction.user.id, interaction.guild, cfg)
        await core.send_v2(interaction.followup, embed=w_view.build_embed(), view=w_view, ephemeral=True, wait=True)

    async def _act_admin_countdown(self, interaction: discord.Interaction):
        if not await self.check_admin_permission(interaction, action_name="실시간 카운트다운 스튜디오"):
            return
        await core.safe_defer(interaction, ephemeral=True)
        data = await asyncio.to_thread(core.load_data)
        active = community_core.get_guild_countdown_timers(data, interaction.guild.id, active_only=True)
        default_ch_id = interaction.channel.id if isinstance(interaction.channel, discord.TextChannel) else 0
        cd_view = community.CountdownStudioView(
            author_id=interaction.user.id,
            guild=interaction.guild,
            target_channel_id=default_ch_id,
            active_timers=active,
        )
        await core.send_v2(interaction.followup, embed=cd_view.build_embed(), view=cd_view, ephemeral=True, wait=True)

    async def _act_admin_sticky_hub(self, interaction: discord.Interaction):
        if not await self.check_admin_permission(interaction, action_name="자동 고정메시지 관리", require_messages_perm=True):
            return
        await self._enter_sub_mode(interaction, "admin_sticky")

    async def _sub_sticky_detail_panel(self, interaction: discord.Interaction):
        if not await self.check_admin_permission(interaction, action_name="고정메시지 상세 설정", require_messages_perm=True):
            return
        if not isinstance(interaction.channel, (discord.TextChannel, discord.Thread)):
            await core.safe_send_response(interaction, "❌ 텍스트 채널 또는 스레드에서만 설정할 수 있습니다.", ephemeral=True)
            return
        await core.safe_defer(interaction, ephemeral=True)
        data = await asyncio.to_thread(core.load_data)
        existing = community_core.get_sticky_config(data, interaction.guild.id, interaction.channel.id)
        view = community.StickyDetailConfigView(interaction.user.id, interaction.guild, interaction.channel, existing)
        await core.send_v2(interaction.followup, embed=view.build_embed(), view=view, ephemeral=True, wait=True)

    async def _sub_sticky_set(self, interaction: discord.Interaction):
        if not await self.check_admin_permission(interaction, action_name="고정메시지 설정", require_messages_perm=True):
            return
        if not isinstance(interaction.channel, (discord.TextChannel, discord.Thread)):
            await core.safe_send_response(interaction, "❌ 텍스트 채널 또는 스레드에서만 설정할 수 있습니다.", ephemeral=True)
            return
        data = core.get_cached_data_ro()
        existing = community_core.get_sticky_config(data, interaction.guild.id, interaction.channel.id)
        modal = community.StickyConfigModal(interaction.channel, interval=1, color="gold", existing=existing)
        await core.safe_send_modal(interaction, modal)

    async def _sub_sticky_list(self, interaction: discord.Interaction):
        if not await self.check_admin_permission(interaction, action_name="고정메시지 목록", require_messages_perm=True):
            return
        comm_cog = self._find_cog_with_attr("sticky_list_cmd")
        if comm_cog:
            await comm_cog.sticky_list_cmd.callback(comm_cog, interaction)
        else:
            await core.safe_send_response(interaction, "❌ 커뮤니티 모듈을 찾을 수 없습니다.", ephemeral=True)

    async def _sub_sticky_remove(self, interaction: discord.Interaction):
        if not await self.check_admin_permission(interaction, action_name="고정메시지 해제", require_messages_perm=True):
            return
        comm_cog = self._find_cog_with_attr("sticky_remove_cmd")
        if comm_cog:
            await comm_cog.sticky_remove_cmd.callback(comm_cog, interaction, 채널=None)
        else:
            await core.safe_send_response(interaction, "❌ 커뮤니티 모듈을 찾을 수 없습니다.", ephemeral=True)

    async def _act_admin_link_fix(self, interaction: discord.Interaction):
        if not await self.check_admin_permission(interaction, action_name="SNS 링크보정 설정"):
            return
        await core.safe_defer(interaction, ephemeral=True)
        data = await asyncio.to_thread(core.load_data)
        cfg = community_core.get_link_preview_config(data, interaction.guild.id)
        view = community.LinkPreviewConfigView(interaction.user.id, interaction.guild, cfg)
        await core.send_v2(interaction.followup, embed=view.build_embed(), view=view, ephemeral=True, wait=True)

    async def _act_admin_raid_def(self, interaction: discord.Interaction):
        if not await self.check_admin_permission(interaction, action_name="레이드 비상방어 설정", require_strict_admin=True):
            return
        await core.safe_defer(interaction, ephemeral=True)
        data = await asyncio.to_thread(core.load_data)
        cfg = community_core.get_raid_defense_config(data, interaction.guild.id)
        view = community.RaidDefenseConfigView(interaction.user.id, interaction.guild, cfg)
        await core.send_v2(interaction.followup, embed=view.build_embed(), view=view, ephemeral=True, wait=True)

    async def _act_admin_emoji_upscale(self, interaction: discord.Interaction):
        if not await self.check_admin_permission(interaction, action_name="이모지 업스케일 설정"):
            return
        await core.safe_defer(interaction, ephemeral=True)
        enabled = core.is_emoji_upscale_enabled(interaction.guild.id)
        view = emoji_upscale.EmojiUpscaleConfigView(bot=self.bot or interaction.client, guild_id=interaction.guild.id)
        emb = emoji_upscale.build_emoji_upscale_embed(interaction.guild, interaction.channel, enabled)
        await core.send_v2(interaction.followup, embed=emb, view=view, ephemeral=True, wait=True)

    async def _act_admin_audit_log(self, interaction: discord.Interaction):
        if not await self.check_admin_permission(interaction, action_name="실시간 감사로그 설정"):
            return
        await core.safe_defer(interaction, ephemeral=True)
        data = await asyncio.to_thread(core.load_data)
        g_key = str(interaction.guild.id)
        logs_dict = core.ensure_dict_path(data, "server_logs")
        logs_dict[g_key] = core.normalize_server_log_config(logs_dict.get(g_key))
        guild_cfg = logs_dict[g_key]
        hub_view = logger.ServerLogHubView(interaction.guild, guild_cfg, parent_dashboard=self)
        await core.send_v2(interaction.followup, embed=hub_view.build_embed(), view=hub_view, ephemeral=True, wait=True)

    async def _act_admin_chat_archive(self, interaction: discord.Interaction):
        if not await self.check_admin_permission(interaction, action_name="채팅 내역 아카이브", require_strict_admin=True):
            return
        if not logger._is_strict_server_admin(interaction):
            await core.safe_send_response(
                interaction,
                content="❌ 이 기능은 **서버 관리자(Administrator)** 만 사용할 수 있습니다.",
                ephemeral=True,
            )
            return
        await core.safe_defer(interaction, ephemeral=True)
        bot_obj = self.bot or interaction.client
        logger_cog = bot_obj.get_cog("LoggerCog") if bot_obj and hasattr(bot_obj, "get_cog") else None
        hub_view = await logger._build_chat_archive_hub_view(interaction.guild, logger_cog=logger_cog)
        await core.send_v2(interaction.followup, embed=hub_view.build_embed(), view=hub_view, ephemeral=True, wait=True)

    async def _act_admin_purge(self, interaction: discord.Interaction):
        if not await self.check_admin_permission(interaction, action_name="채널 메시지 청소", require_messages_perm=True):
            return
        await core.safe_send_modal(interaction, DashboardMessagePurgeModal(self.bot or interaction.client))

    async def _act_admin_inactive(self, interaction: discord.Interaction):
        if not await self.check_admin_permission(interaction, action_name="비활성 멤버 감사", require_strict_admin=True):
            return
        await core.safe_send_modal(interaction, DashboardInactiveAuditModal(self.bot or interaction.client))

    async def _act_admin_dday_hub(self, interaction: discord.Interaction):
        if not await self.check_admin_permission(interaction, action_name="서버 D-Day 관리", require_channels_perm=True):
            return
        await self._enter_sub_mode(interaction, "admin_dday")

    async def _act_add_dday_modal(self, interaction: discord.Interaction):
        if not await self.check_admin_permission(interaction, action_name="새 D-Day 등록", require_channels_perm=True):
            return
        await core.safe_send_modal(interaction, DashboardDDayAddModal(self))

    async def _sub_dday_past(self, interaction: discord.Interaction):
        dday_cog = self._find_cog_with_attr("past_dday_cmd")
        if dday_cog:
            await dday_cog.past_dday_cmd.callback(dday_cog, interaction)
        else:
            await core.safe_send_response(interaction, "❌ D-Day 모듈을 찾을 수 없습니다.", ephemeral=True)

    async def _sub_dday_set_alert_ch(self, interaction: discord.Interaction):
        if not await self.check_admin_permission(interaction, action_name="D-Day 알림채널 설정", require_channels_perm=True):
            return
        if not isinstance(interaction.channel, discord.TextChannel):
            await core.safe_send_response(interaction, "❌ 텍스트 채널에서만 지정할 수 있습니다.", ephemeral=True)
            return
        await core.safe_defer(interaction, ephemeral=True)

        def _save_ch():
            with core._DATA_LOCK:
                data = core.load_data()
                core.set_guild_setting(data, interaction.guild_id, "dday_alert_channel_id", interaction.channel.id)
                core.save_data(data)

        await asyncio.to_thread(_save_ch)
        await interaction.followup.send(
            f"✅ 매일 오전 9시 D-Day 정기 브리핑 채널이 {interaction.channel.mention} 채널로 설정되었습니다!",
            ephemeral=True,
        )

    async def _act_admin_music_sched_hub(self, interaction: discord.Interaction):
        if not await self.check_admin_permission(interaction, action_name="음악 스케줄러 설정"):
            return
        await self._enter_sub_mode(interaction, "admin_music_sched")

    async def _sub_music_set_morning_ch(self, interaction: discord.Interaction):
        if not await self.check_admin_permission(interaction, action_name="모닝 음악추천 채널 설정"):
            return
        if not isinstance(interaction.channel, discord.TextChannel):
            await core.safe_send_response(interaction, "❌ 텍스트 채널에서만 지정할 수 있습니다.", ephemeral=True)
            return
        await core.safe_defer(interaction, ephemeral=True)

        def _save_m():
            with core._DATA_LOCK:
                data = core.load_data()
                if interaction.guild_id:
                    g_prefs_map = core.ensure_dict_path(data, "guild_music_prefs")
                    g_key = str(interaction.guild_id)
                    base_p = core.as_dict(g_prefs_map.get(g_key)) or copy.deepcopy(core.get_guild_music_prefs(data, interaction.guild_id))
                    base_p["channel_id"] = interaction.channel.id
                    g_prefs_map[g_key] = base_p
                else:
                    prefs = core.ensure_dict_path(data, "music_prefs")
                    prefs["channel_id"] = interaction.channel.id
                core.save_data(data)

        await asyncio.to_thread(_save_m)
        await interaction.followup.send(
            f"🌅 매일 오전 7시 모닝 음악 추천 채널이 {interaction.channel.mention} 채널로 설정되었습니다!",
            ephemeral=True,
        )

    async def _sub_music_custom_sched(self, interaction: discord.Interaction):
        if not await self.check_admin_permission(interaction, action_name="맞춤 음악알람 스케줄러"):
            return
        await core.safe_defer(interaction, ephemeral=True)
        data = await asyncio.to_thread(core.load_data)
        schedules = data.get("music_schedules") if isinstance(data.get("music_schedules"), list) else []
        view = music.MusicScheduleHubView(schedules, interaction.channel, guild=interaction.guild)
        await core.send_v2(interaction.followup, embed=view.build_embed(), view=view, ephemeral=True, wait=True)

    async def _act_admin_github_webhook(self, interaction: discord.Interaction):
        if not await self.check_bot_owner_permission(interaction, action_name="GitHub 연동 및 배포알림"):
            return
        logger_cog = self._find_cog_with_attr("_execute_github_webhook")
        if logger_cog:
            await logger_cog._execute_github_webhook(interaction, 채널=None, 역할멘션=None, 연동해제=False, 동작=None)
        else:
            await core.safe_send_response(interaction, "❌ 로거 모듈을 찾을 수 없습니다.", ephemeral=True)

    async def _sub_owner_github_unbind(self, interaction: discord.Interaction):
        if not await self.check_bot_owner_permission(interaction, action_name="GitHub 배포알림 연동 해제"):
            return
        logger_cog = self._find_cog_with_attr("_execute_github_webhook")
        if logger_cog:
            await logger_cog._execute_github_webhook(interaction, 채널=None, 역할멘션=None, 연동해제=True, 동작="disable")
        else:
            await core.safe_send_response(interaction, "❌ 로거 모듈을 찾을 수 없습니다.", ephemeral=True)

    async def _act_admin_reset_hub(self, interaction: discord.Interaction):
        if not await self.check_admin_permission(interaction, action_name="서버 데이터 초기화", require_strict_admin=True):
            return
        await self._enter_sub_mode(interaction, "admin_reset")

    async def _sub_reset_dday(self, interaction: discord.Interaction):
        if not await self.check_admin_permission(interaction, action_name="D-Day/음악 데이터 초기화", require_strict_admin=True):
            return
        view = dday.ResetConfirmView(self.bot or interaction.client)
        await core.safe_send_response(
            interaction,
            "⚠️ **정말로 모든 D-Day(생성된 전광판 채널 포함) 및 음악 설정을 초기화하시겠습니까?**",
            view=view,
            ephemeral=True,
        )

    async def _sub_reset_sekai(self, interaction: discord.Interaction):
        if not await self.check_bot_owner_permission(interaction, action_name="전 서버 통합 프로세카 보관함 초기화"):
            return
        view = gacha.GuildGachaResetConfirmView(interaction.guild)
        await core.safe_send_response(
            interaction,
            "⚠️ **정말로 전 서버 통합 프로세카 캐릭터 보관함 및 명예의 전당 데이터를 초기화하시겠습니까? (복구 불가)**",
            view=view,
            ephemeral=True,
        )

    async def _sub_reset_genshin(self, interaction: discord.Interaction):
        if not await self.check_bot_owner_permission(interaction, action_name="전 서버 통합 원신 데이터 초기화"):
            return
        gid = interaction.guild.id if interaction.guild else (interaction.guild_id or 0)
        view = genshin.GenshinGuildResetConfirmView(gid, interaction.user)
        await core.safe_send_response(
            interaction,
            "⚠️ **정말로 전 서버 통합 원신 기원/보관함 데이터를 초기화하시겠습니까? (복구 불가)**",
            view=view,
            ephemeral=True,
        )

    async def _sub_reset_hsr(self, interaction: discord.Interaction):
        if not await self.check_bot_owner_permission(interaction, action_name="전 서버 통합 스타레일 데이터 초기화"):
            return
        gid = interaction.guild.id if interaction.guild else (interaction.guild_id or 0)
        view = hsr.HSRGuildResetConfirmView(gid, interaction.user)
        await core.safe_send_response(
            interaction,
            "⚠️ **정말로 전 서버 통합 스타레일 워프/보관함 데이터를 초기화하시겠습니까? (복구 불가)**",
            view=view,
            ephemeral=True,
        )

    # ----------------------------------------------------
    # 👑 [봇 주인 전용] (Page 4 of Advanced)
    # ----------------------------------------------------
    async def _act_owner_sekai_pickup_hub(self, interaction: discord.Interaction):
        if not await self.check_bot_owner_permission(interaction, action_name="프로세카 글로벌 픽업 설정"):
            return
        await self._enter_sub_mode(interaction, "owner_sekai_pickup")

    async def _sub_owner_sekai_auto(self, interaction: discord.Interaction):
        if not await self.check_bot_owner_permission(interaction, action_name="프로세카 한섭 이벤트 자동 픽업"):
            return
        gacha_cog = self._find_cog_with_attr("set_pickup_cmd")
        if gacha_cog:
            choice_auto = app_commands.Choice(name="🎯 현재 한섭 이벤트에 자동 맞추기 (실시간 DB)", value="event_sync")
            await gacha_cog.set_pickup_cmd.callback(
                gacha_cog,
                interaction,
                모드=choice_auto,
                유닛=None,
                캐릭터=None,
                한정포함=True,
                배너=None,
            )
        else:
            await core.safe_send_response(interaction, "❌ 가챠 모듈을 찾을 수 없습니다.", ephemeral=True)

    async def _sub_owner_sekai_reset(self, interaction: discord.Interaction):
        if not await self.check_bot_owner_permission(interaction, action_name="프로세카 픽업 초기화"):
            return
        gacha_cog = self._find_cog_with_attr("set_pickup_cmd")
        if gacha_cog:
            choice_reset = app_commands.Choice(name="🧹 픽업 초기화 (전체 해제)", value="reset")
            await gacha_cog.set_pickup_cmd.callback(
                gacha_cog,
                interaction,
                모드=choice_reset,
                유닛=None,
                캐릭터=None,
                한정포함=True,
                배너=None,
            )
        else:
            await core.safe_send_response(interaction, "❌ 가챠 모듈을 찾을 수 없습니다.", ephemeral=True)

    async def _act_owner_gi_pickup_hub(self, interaction: discord.Interaction):
        if not await self.check_bot_owner_permission(interaction, action_name="원신 글로벌 픽업 설정"):
            return
        await self._enter_sub_mode(interaction, "owner_gi_pickup")

    async def _sub_owner_gi_auto(self, interaction: discord.Interaction):
        if not await self.check_bot_owner_permission(interaction, action_name="원신 KST 자동 로테이션 설정"):
            return
        bot_ref = self.bot or interaction.client
        gi_cog = bot_ref.get_cog("GenshinCog") or self._find_cog_with_attr("setup_pickup_cmd")
        if gi_cog and hasattr(gi_cog, "setup_pickup_cmd"):
            await gi_cog.setup_pickup_cmd.callback(gi_cog, interaction, 프리셋="time_rotation")
        else:
            await core.safe_send_response(interaction, "❌ 원신 모듈을 찾을 수 없습니다.", ephemeral=True)

    async def _sub_owner_gi_reset(self, interaction: discord.Interaction):
        if not await self.check_bot_owner_permission(interaction, action_name="원신 기본 픽업 초기화"):
            return
        bot_ref = self.bot or interaction.client
        gi_cog = bot_ref.get_cog("GenshinCog") or self._find_cog_with_attr("setup_pickup_cmd")
        if gi_cog and hasattr(gi_cog, "setup_pickup_cmd"):
            await gi_cog.setup_pickup_cmd.callback(gi_cog, interaction, 프리셋="reset")
        else:
            await core.safe_send_response(interaction, "❌ 원신 모듈을 찾을 수 없습니다.", ephemeral=True)

    async def _act_owner_hsr_pickup_hub(self, interaction: discord.Interaction):
        if not await self.check_bot_owner_permission(interaction, action_name="스타레일 글로벌 픽업 설정"):
            return
        await self._enter_sub_mode(interaction, "owner_hsr_pickup")

    async def _sub_owner_hsr_auto(self, interaction: discord.Interaction):
        if not await self.check_bot_owner_permission(interaction, action_name="스타레일 KST 자동 로테이션 설정"):
            return
        bot_ref = self.bot or interaction.client
        hsr_cog = bot_ref.get_cog("HSRCog")
        if hsr_cog and hasattr(hsr_cog, "setup_pickup_cmd"):
            await hsr_cog.setup_pickup_cmd.callback(hsr_cog, interaction, 프리셋="time_rotation")
        else:
            await core.safe_send_response(interaction, "❌ 스타레일 모듈을 찾을 수 없습니다.", ephemeral=True)

    async def _sub_owner_hsr_reset(self, interaction: discord.Interaction):
        if not await self.check_bot_owner_permission(interaction, action_name="스타레일 기본 픽업 초기화"):
            return
        bot_ref = self.bot or interaction.client
        hsr_cog = bot_ref.get_cog("HSRCog")
        if hsr_cog and hasattr(hsr_cog, "setup_pickup_cmd"):
            await hsr_cog.setup_pickup_cmd.callback(hsr_cog, interaction, 프리셋="reset")
        else:
            await core.safe_send_response(interaction, "❌ 스타레일 모듈을 찾을 수 없습니다.", ephemeral=True)

    async def _act_owner_fishing_banner_hub(self, interaction: discord.Interaction):
        if not await self.check_bot_owner_permission(interaction, action_name="낚시터 글로벌 배너 설정"):
            return
        await self._enter_sub_mode(interaction, "owner_fishing_banner")

    async def _apply_owner_fishing_banner(
        self,
        interaction: discord.Interaction,
        *,
        banner_id: Optional[str] = None,
        mode: str = "manual",
        action_name: str = "낚시터 글로벌 배너 설정",
    ):
        if not await self.check_bot_owner_permission(interaction, action_name=action_name):
            return
        await core.safe_defer(interaction, ephemeral=True)
        eff = await asyncio.to_thread(
            fishing_core.set_global_fishing_banner,
            banner_id,
            mode=mode,
            updated_by=str(interaction.user.id),
        )
        self.data = core.get_cached_data()
        if self.sub_mode == "owner_fishing_banner":
            self.refresh_components()
            msg_obj = interaction.message or self.message
            is_eph = bool(getattr(getattr(msg_obj, "flags", None), "ephemeral", False)) if msg_obj is not None else False
            try:
                if is_eph:
                    await core.edit_v2(interaction.edit_original_response, embed=self.build_current_embed(), view=self)
                elif msg_obj is not None:
                    await core.edit_v2(msg_obj, embed=self.build_current_embed(), view=self)
            except Exception:
                pass
        await interaction.followup.send(
            f"✅ **낚시터 글로벌 배너가 적용되었습니다!**\n"
            f"• **적용 배너:** {eff['emoji']} **{eff['name']}** (`{eff['mode_label']}`)\n"
            f"• **효과:** {eff['short_effect']}",
            ephemeral=True,
        )

    async def _sub_owner_fishing_auto(self, interaction: discord.Interaction):
        await self._apply_owner_fishing_banner(
            interaction,
            mode="time_rotation",
            action_name="낚시 배너 KST 자동 로테이션 설정",
        )

    async def _sub_owner_fishing_all_weather(self, interaction: discord.Interaction):
        await self._apply_owner_fishing_banner(
            interaction,
            banner_id="all_weather",
            mode="manual",
            action_name="낚시 전천후 기상 배너 설정",
        )

    async def _sub_owner_fishing_star_up(self, interaction: discord.Interaction):
        await self._apply_owner_fishing_banner(
            interaction,
            banner_id="star_up",
            mode="manual",
            action_name="낚시 성급 확률 UP 배너 설정",
        )

    async def _sub_owner_fishing_trophy_variant(self, interaction: discord.Interaction):
        await self._apply_owner_fishing_banner(
            interaction,
            banner_id="trophy_variant",
            mode="manual",
            action_name="낚시 대물·변이 특화 배너 설정",
        )

    async def _sub_owner_fishing_reset(self, interaction: discord.Interaction):
        await self._apply_owner_fishing_banner(
            interaction,
            banner_id="standard",
            mode="manual",
            action_name="낚시 기본 배너 초기화",
        )

    async def _sub_fishing_banner_status(self, interaction: discord.Interaction):
        await core.safe_defer(interaction, ephemeral=True)
        summary = await asyncio.to_thread(
            fishing_core.get_user_fishing_summary,
            interaction.guild_id or 0,
            interaction.user.id,
            interaction.user.display_name,
        )
        is_owner = await core.is_bot_owner_interaction(interaction)
        v = fishing.FishingBannerView(
            interaction.user,
            interaction.guild_id or 0,
            summary=summary,
            is_owner=is_owner,
        )
        msg = await core.send_v2(interaction.followup, embed=v.build_embed(), view=v, ephemeral=True, wait=True)
        v.message = msg

    async def _act_owner_terminal_hub(self, interaction: discord.Interaction):
        if not await self.check_bot_owner_permission(interaction, action_name="VM 터미널 실시간 로그 연동"):
            return
        await self._enter_sub_mode(interaction, "owner_terminal")

    async def _bind_owner_term_with_mode(self, interaction: discord.Interaction, mode: str = "detailed"):
        if not await self.check_bot_owner_permission(interaction, action_name="터미널 로그 채널 연동"):
            return
        if not isinstance(interaction.channel, discord.TextChannel):
            await core.safe_send_response(interaction, "❌ 텍스트 채널에서만 지정할 수 있습니다.", ephemeral=True)
            return
        await core.safe_defer(interaction, ephemeral=True)
        g_key = str(interaction.guild_id or "global")
        ch_id = interaction.channel.id
        norm_mode = "summary" if mode == "summary" else "detailed"

        def _bind():
            with core._DATA_LOCK:
                data = core.load_data()
                s_dict = core.ensure_dict_path(data, "settings")
                t_map = core.ensure_dict_path(data, "settings", "terminal_log_channels")
                t_modes = core.ensure_dict_path(data, "settings", "terminal_log_modes")
                t_map[g_key] = ch_id
                t_modes[g_key] = norm_mode
                s_dict["terminal_log_channel_id"] = ch_id
                s_dict["terminal_log_default_mode"] = norm_mode
                core.save_data(data)
                return len(t_map)

        cnt = await asyncio.to_thread(_bind)
        mode_label = "⚡ 요약 버전" if norm_mode == "summary" else "📋 상세 버전"
        await interaction.followup.send(
            f"🖥️ **VM 서버 터미널 실시간 로그 채널 지정 완료:** 이제부터 터미널(`stdout`/`stderr`) 로그가 {interaction.channel.mention} 채널에 **{mode_label}**으로 기록됩니다! (연동 서버: `{cnt}개`)",
            ephemeral=True,
        )

    async def _sub_owner_term_bind_detailed(self, interaction: discord.Interaction):
        await self._bind_owner_term_with_mode(interaction, "detailed")

    async def _sub_owner_term_bind_summary(self, interaction: discord.Interaction):
        await self._bind_owner_term_with_mode(interaction, "summary")

    async def _sub_owner_term_unbind(self, interaction: discord.Interaction):
        if not await self.check_bot_owner_permission(interaction, action_name="터미널 로그 채널 해제"):
            return
        await core.safe_defer(interaction, ephemeral=True)
        g_key = str(interaction.guild_id or "global")

        def _unbind():
            with core._DATA_LOCK:
                data = core.load_data()
                s_dict = core.ensure_dict_path(data, "settings")
                t_map = core.ensure_dict_path(data, "settings", "terminal_log_channels")
                t_modes = core.ensure_dict_path(data, "settings", "terminal_log_modes")
                t_map.pop(g_key, None)
                t_modes.pop(g_key, None)
                if not t_map:
                    s_dict["terminal_log_channel_id"] = None
                core.save_data(data)

        await asyncio.to_thread(_unbind)
        await interaction.followup.send("🛑 현재 서버의 VM 터미널 실시간 로그 전송이 해제되었습니다.", ephemeral=True)

    async def _sub_owner_console_bind(self, interaction: discord.Interaction):
        if not await self.check_bot_owner_permission(interaction, action_name="원격 콘솔 채널 연동"):
            return
        if not interaction.guild or not isinstance(interaction.channel, discord.TextChannel):
            await core.safe_send_response(interaction, "❌ 서버 텍스트 채널에서만 지정할 수 있습니다.", ephemeral=True)
            return
        await core.safe_defer(interaction, ephemeral=True)
        g_key = str(interaction.guild_id)
        ch_id = int(interaction.channel.id)

        def _bind_console():
            with core._DATA_LOCK:
                data = core.load_data()
                c_map = core.ensure_dict_path(data, "settings", "owner_console_channels")
                c_map[g_key] = ch_id
                core.save_data(data)
                return len(c_map)

        cnt = await asyncio.to_thread(_bind_console)
        await interaction.followup.send(
            f"💬 **봇 주인 원격 콘솔 채널 연동 완료:** 이제 {interaction.channel.mention} 채널에서 `!` 없이 `도움`, `상태`, `로그`, `유저`, `배너`, `db`, `git status` 등을 바로 입력할 수 있습니다! (연동 서버: `{cnt}개`)",
            ephemeral=True,
        )

    async def _sub_owner_console_unbind(self, interaction: discord.Interaction):
        if not await self.check_bot_owner_permission(interaction, action_name="원격 콘솔 채널 해제"):
            return
        await core.safe_defer(interaction, ephemeral=True)
        g_key = str(interaction.guild_id or "global")

        def _unbind_console():
            with core._DATA_LOCK:
                data = core.load_data()
                c_map = core.ensure_dict_path(data, "settings", "owner_console_channels")
                existed = g_key in c_map
                c_map.pop(g_key, None)
                if existed:
                    core.save_data(data)
                return existed

        existed = await asyncio.to_thread(_unbind_console)
        msg = "🔕 현재 서버의 봇 주인 원격 콘솔 채널 연동을 해제했습니다." if existed else "ℹ️ 현재 서버에 연동된 원격 콘솔 채널이 없습니다."
        await interaction.followup.send(msg, ephemeral=True)

    async def _act_owner_backup_sync_hub(self, interaction: discord.Interaction):
        if not await self.check_bot_owner_permission(interaction, action_name="전체 DB 백업 & 슬래시 동기화"):
            return
        await self._enter_sub_mode(interaction, "owner_backup_sync")

    async def _sub_owner_backup_guild(self, interaction: discord.Interaction):
        if not await self.check_bot_owner_permission(interaction, action_name="서버 구조 JSON 백업"):
            return
        stats_cog = self._find_cog_with_attr("server_backup_cmd")
        if stats_cog:
            choice_g = app_commands.Choice(name="🏢 현재 서버 구조 백업", value="guild")
            await stats_cog.server_backup_cmd.callback(stats_cog, interaction, 모드=choice_g)
        else:
            await core.safe_send_response(interaction, "❌ 백업 모듈을 찾을 수 없습니다.", ephemeral=True)

    async def _sub_owner_backup_db(self, interaction: discord.Interaction):
        if not await self.check_bot_owner_permission(interaction, action_name="전체 봇 DB JSON 백업"):
            return
        stats_cog = self._find_cog_with_attr("server_backup_cmd")
        if stats_cog:
            choice_db = app_commands.Choice(name="🗄️ 봇 전체 DB 백업", value="db")
            await stats_cog.server_backup_cmd.callback(stats_cog, interaction, 모드=choice_db)
        else:
            await core.safe_send_response(interaction, "❌ 백업 모듈을 찾을 수 없습니다.", ephemeral=True)

    async def _sub_owner_sync_panel(self, interaction: discord.Interaction):
        if not await self.check_bot_owner_permission(interaction, action_name="슬래시 명령어 동기화"):
            return
        import bot as bot_mod
        sync_view = bot_mod.SyncControlView(author=interaction.user, guild=interaction.guild)
        embed = discord.Embed(
            title="⚡ [봇 주인 전용] 슬래시 명령어 즉시 동기화 제어판",
            description="현재 서버에 슬래시 명령어를 0초 즉시 반영하거나 글로벌 전역 동기화를 실행할 수 있습니다.",
            color=discord.Color.green(),
            timestamp=datetime.datetime.now(core.KST),
        )
        await core.safe_send_response(interaction, embed=embed, view=sync_view, ephemeral=True)

    async def _sub_owner_bot_banner(self, interaction: discord.Interaction):
        if not await self.check_bot_owner_permission(interaction, action_name="봇 프로필 배너 변경/초기화"):
            return
        await core.safe_send_modal(interaction, BotBannerModal())

    async def _sub_owner_supporter_manage(self, interaction: discord.Interaction):
        if not await self.check_bot_owner_permission(interaction, action_name="후원자 전용 칭호·배지 관리"):
            return
        await core.safe_defer(interaction, ephemeral=True)
        bot_ref = self.bot or interaction.client
        view = stats.SupporterManageView(bot_ref, interaction.user.id)
        embed = await asyncio.to_thread(view.build_embed)
        await core.send_v2(interaction.followup, embed=embed, view=view, ephemeral=True)

    async def _sub_owner_blacklist_manage(self, interaction: discord.Interaction):
        if not await self.check_bot_owner_permission(interaction, action_name="유저·서버 차단(블랙리스트) 관리"):
            return
        await core.safe_defer(interaction, ephemeral=True)
        view = OwnerBlacklistManageView(self.bot or interaction.client, interaction.user.id)
        embed = await asyncio.to_thread(view.build_embed)
        await core.send_v2(interaction.followup, embed=embed, view=view, ephemeral=True)

    async def _sub_owner_firebase_sync(self, interaction: discord.Interaction):
        if not await self.check_bot_owner_permission(interaction, action_name="Firebase 연결점검 & 즉시동기화"):
            return
        await core.safe_defer(interaction, ephemeral=True)
        res = await asyncio.to_thread(core.test_and_sync_firebase_now)
        ok = bool(res.get("ok"))
        embed = discord.Embed(
            title="🔥 Firebase Realtime DB 연결 점검 & 즉시 동기화 리포트",
            description=(
                f"• **점검 및 동기화 결과:** {'🟢 **정상 동기화 완료**' if ok else '🔴 **연결 또는 동기화 실패**'}\n"
                f"• **인증 방식:** `{res.get('auth_mode', '-')}`\n"
                f"• **응답 지연 시간(Latency):** `{res.get('latency_ms', 0)}ms`\n"
                f"• **동기화된 최상위 컬렉션:** `{res.get('top_keys', 0)}개`\n"
                f"• **상세 메시지:** {res.get('message', '-')}"
            ),
            color=discord.Color.green() if ok else discord.Color.red(),
            timestamp=datetime.datetime.now(core.KST),
        )
        await core.send_v2(interaction.followup, embed=embed, ephemeral=True)

    async def _act_bot_host_status(self, interaction: discord.Interaction):
        if not await self.check_bot_owner_permission(interaction, action_name="봇 상태(호스트 시스템 리소스) 진단"):
            return
        stats_cog = self._find_cog_with_attr("host_system_stats_cmd")
        if stats_cog:
            await stats_cog.host_system_stats_cmd.callback(stats_cog, interaction)
        else:
            await core.safe_send_response(interaction, "❌ 통계 모듈을 찾을 수 없습니다.", ephemeral=True)

    async def _sub_admin_health_check(self, interaction: discord.Interaction):
        if not interaction.guild:
            await core.safe_send_response(interaction, "❌ 서버 채널에서만 자가진단을 실행할 수 있습니다.", ephemeral=True)
            return
        if not await self.check_admin_permission(interaction, action_name="서버 설정·권한 자가진단"):
            return
        await core.safe_defer(interaction, ephemeral=True)
        fresh_data = await asyncio.to_thread(core.load_data)
        hc_view = GuildHealthCheckView(
            bot=self.bot or interaction.client,
            guild=interaction.guild,
            user=interaction.user,
            data=fresh_data,
        )
        await core.send_v2(interaction.followup, embed=hc_view.build_embed(), view=hc_view, ephemeral=True)

    async def _sub_owner_ops_console(self, interaction: discord.Interaction):
        if not await self.check_bot_owner_permission(interaction, action_name="통합 운영 콘솔"):
            return
        await core.safe_defer(interaction, ephemeral=True)
        import bot as bot_mod
        bot_ref = self.bot or interaction.client
        data = await asyncio.to_thread(core.load_data)
        report = core.build_owner_ops_report(data, bot_guilds=list(getattr(bot_ref, "guilds", []) or []))
        view = bot_mod.OwnerOpsConsoleView(report=report)
        await core.send_v2(interaction.followup, embed=bot_mod.build_owner_ops_report_embed(report), view=view, ephemeral=True)

    async def _sub_owner_snapshot_hub(self, interaction: discord.Interaction):
        if not await self.check_bot_owner_permission(interaction, action_name="일별 압축 스냅샷 보관함"):
            return
        await core.safe_defer(interaction, ephemeral=True)
        import bot as bot_mod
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
        emb.set_footer(text="드롭다운에서 스냅샷을 선택해 다운로드하거나 DB를 복원할 수 있습니다.")
        await core.send_v2(interaction.followup, embed=emb, view=bot_mod.OwnerSnapshotManageView(snaps), ephemeral=True)

    async def _sub_owner_maintenance_toggle(self, interaction: discord.Interaction):
        if not await self.check_bot_owner_permission(interaction, action_name="글로벌 점검 모드 설정"):
            return
        import bot as bot_mod
        maint = core.get_maintenance_mode()
        if maint.get("enabled"):
            await asyncio.to_thread(core.set_maintenance_mode, False)
            await core.safe_send_response(
                interaction,
                "🟢 **글로벌 점검 모드가 해제되었습니다!** 모든 서버에서 정상적으로 봇을 이용할 수 있습니다.",
                ephemeral=True,
            )
        else:
            await core.safe_send_modal(interaction, bot_mod.OwnerMaintenanceModal())

    # ==========================================================
    # 🎮 3. 미니게임 (Minigames) 콜백 구현부
    # ==========================================================
    async def _act_sekai_pull_10(self, interaction: discord.Interaction):
        try:
            repull_view = gacha.GachaPullAgainView(interaction.user, guild_id=interaction.guild_id or 0)
            await repull_view._handle_repull(interaction, 10, edit_in_place=False)
        except Exception as e:
            await core.safe_send_response(interaction, core.format_user_error(e, action="프로세카 10회 뽑기"), ephemeral=True)

    async def _act_sekai_pull_1(self, interaction: discord.Interaction):
        try:
            repull_view = gacha.GachaPullAgainView(interaction.user, guild_id=interaction.guild_id or 0)
            await repull_view._handle_repull(interaction, 1, edit_in_place=False)
        except Exception as e:
            await core.safe_send_response(interaction, core.format_user_error(e, action="프로세카 1회 뽑기"), ephemeral=True)

    async def _act_sekai_live(self, interaction: discord.Interaction):
        try:
            await core.safe_defer(interaction)
            view = gacha.SekaiLiveView(interaction.user, guild_id=interaction.guild_id or 0)
            await core.send_v2(interaction.followup, embed=view.build_embed(), view=view, wait=True)
        except Exception as e:
            await core.safe_send_response(interaction, core.format_user_error(e, action="세카이 라이브 열기"), ephemeral=True)

    async def _act_sekai_master_rank(self, interaction: discord.Interaction):
        try:
            await core.safe_defer(interaction)
            view = gacha.MasterRankView(interaction.user, guild_id=interaction.guild_id or 0)
            await core.send_v2(interaction.followup, embed=view.build_embed(), view=view, wait=True)
        except Exception as e:
            await core.safe_send_response(interaction, core.format_user_error(e, action="마스터 랭크 창 열기"), ephemeral=True)

    async def _act_sekai_char_rank(self, interaction: discord.Interaction):
        try:
            await core.safe_defer(interaction)
            view = gacha.CharacterRankView(interaction.user, guild_id=interaction.guild_id or 0)
            embed, file_obj = await view.build_embed_and_file()
            if file_obj:
                await core.send_v2(interaction.followup, embed=embed, file=file_obj, view=view, wait=True)
            else:
                await core.send_v2(interaction.followup, embed=embed, view=view, wait=True)
        except Exception as e:
            await core.safe_send_response(interaction, core.format_user_error(e, action="캐릭터 랭크 창 열기"), ephemeral=True)

    async def _act_sekai_wardrobe(self, interaction: discord.Interaction):
        try:
            await core.safe_defer(interaction)
            view = gacha.CharacterCostumeWardrobeView(interaction.user, guild_id=interaction.guild_id or 0)
            await core.send_v2(interaction.followup, embed=view.build_embed(), view=view, wait=True)
        except Exception as e:
            await core.safe_send_response(interaction, core.format_user_error(e, action="3D 의상실 열기"), ephemeral=True)

    async def _act_sekai_myroom(self, interaction: discord.Interaction):
        try:
            await core.safe_defer(interaction)
            data = await asyncio.to_thread(core.load_data)
            view = gacha.MySekaiHubView(interaction.user, interaction.user, interaction.guild_id or 0, data)
            await core.send_v2(interaction.followup, embed=view.build_embed(), view=view, wait=True)
        except Exception as e:
            await core.safe_send_response(interaction, core.format_user_error(e, action="마이세카이 미니룸 열기"), ephemeral=True)

    async def _act_gi_pull_10(self, interaction: discord.Interaction):
        try:
            pv = genshin.GenshinPullAgainView(interaction.user, banner_key="char1", skip_anim=False, practice=False, last_count=10)
            await pv._run_repull_with_cooldown(interaction, 10)
        except Exception as e:
            await core.safe_send_response(interaction, core.format_user_error(e, action="원신 기원 실행"), ephemeral=True)

    async def _act_gi_fate(self, interaction: discord.Interaction):
        try:
            v = genshin.GenshinFatePathView(interaction.guild_id or 0, interaction.user)
            await core.safe_send_response(interaction, embed=v.build_embed(), view=v, ephemeral=True)
        except Exception as e:
            await core.safe_send_response(interaction, core.format_user_error(e, action="신의 궤도 로드"), ephemeral=True)

    async def _act_gi_shop(self, interaction: discord.Interaction):
        try:
            v = genshin.GenshinShopView(interaction.guild_id or 0, interaction.user)
            await core.safe_send_response(interaction, embed=v.build_embed(), view=v)
        except Exception as e:
            await core.safe_send_response(interaction, core.format_user_error(e, action="페이몬 상점 로드"), ephemeral=True)

    async def _act_hsr_warp_10(self, interaction: discord.Interaction):
        try:
            wv = hsr.HSRWarpAgainView(interaction.user, banner_key="char1", skip_anim=False, practice=False, last_count=10)
            await wv._run_rewarp_with_cooldown(interaction, 10)
        except Exception as e:
            await core.safe_send_response(interaction, core.format_user_error(e, action="스타레일 워프 실행"), ephemeral=True)

    async def _act_hsr_300(self, interaction: discord.Interaction):
        try:
            v = hsr.HSRStandard300View(interaction.guild_id or 0, interaction.user)
            await core.safe_send_response(interaction, embed=v.build_embed(), view=v, ephemeral=True)
        except Exception as e:
            await core.safe_send_response(interaction, core.format_user_error(e, action="상시 300회 보상 로드"), ephemeral=True)

    async def _act_hsr_shop(self, interaction: discord.Interaction):
        try:
            v = hsr.HSRShopView(interaction.guild_id or 0, interaction.user)
            await core.safe_send_response(interaction, embed=v.build_embed(), view=v)
        except Exception as e:
            await core.safe_send_response(interaction, core.format_user_error(e, action="스타레일 상점 로드"), ephemeral=True)

    async def _act_fishing_cast(self, interaction: discord.Interaction):
        try:
            await core.safe_defer(interaction)
            guild_id = interaction.guild_id or 0
            summary = await asyncio.to_thread(
                fishing_core.update_user_fishing_prefs,
                guild_id,
                interaction.user.id,
                interaction.user.display_name,
            )
            view = fishing.FishingCastView(interaction.user, guild_id=guild_id, summary=summary)
            msg = await core.send_v2(interaction.followup, embed=view.build_dashboard_embed(), view=view, wait=True)
            view.message = msg
        except Exception as e:
            await core.safe_send_response(interaction, core.format_user_error(e, action="낚시 출조 창 열기"), ephemeral=True)

    async def _act_fishing_tourney(self, interaction: discord.Interaction):
        try:
            await core.safe_defer(interaction)
            guild_id = interaction.guild_id or 0
            status = await asyncio.to_thread(fishing_core.get_fishing_tournament_status, guild_id)
            view = fishing.FishingTournamentView(interaction.user, guild_id=guild_id, status=status, tab="live")
            msg = await core.send_v2(interaction.followup, embed=view.build_embed(), view=view, wait=True)
            view.message = msg
        except Exception as e:
            await core.safe_send_response(interaction, core.format_user_error(e, action="낚시 대회 전광판 열기"), ephemeral=True)

    async def _act_fishing_aquarium(self, interaction: discord.Interaction):
        try:
            await core.safe_defer(interaction)
            guild_id = interaction.guild_id or 0
            summary = await asyncio.to_thread(
                fishing_core.get_user_fishing_summary,
                guild_id,
                interaction.user.id,
                interaction.user.display_name,
            )
            view = fishing.FishingAquariumView(interaction.user, interaction.user, guild_id=guild_id, summary=summary)
            msg = await view.send_initial(interaction, ephemeral=False)
            view.message = msg
        except Exception as e:
            await core.safe_send_response(interaction, core.format_user_error(e, action="수족관 열기"), ephemeral=True)

    async def _act_fishing_shop(self, interaction: discord.Interaction):
        try:
            await core.safe_defer(interaction)
            guild_id = interaction.guild_id or 0
            summary = await asyncio.to_thread(
                fishing_core.get_user_fishing_summary,
                guild_id,
                interaction.user.id,
                interaction.user.display_name,
            )
            view = fishing.FishingShopView(interaction.user, guild_id=guild_id, category="rod", summary=summary)
            msg = await core.send_v2(interaction.followup, embed=view.build_embed(), view=view, wait=True)
            view.message = msg
        except Exception as e:
            await core.safe_send_response(interaction, core.format_user_error(e, action="낚시 상점 열기"), ephemeral=True)

    async def _act_life_dashboard(self, interaction: discord.Interaction):
        try:
            await core.safe_defer(interaction)
            ov = await asyncio.to_thread(
                life_core.get_life_overview,
                interaction.guild_id or 0,
                interaction.user.id,
                interaction.user.display_name,
            )
            view = life.LifeDashboardView(interaction.user, interaction.guild, overview=ov)
            msg = await core.send_v2(interaction.followup, embed=view.build_embed(), view=view, wait=True)
            view.message = msg
        except Exception as e:
            await core.safe_send_response(interaction, core.format_user_error(e, action="생활 대시보드 열기"), ephemeral=True)

    async def _act_life_farm(self, interaction: discord.Interaction):
        try:
            await core.safe_defer(interaction)
            gid = interaction.guild_id or 0
            ov = await asyncio.to_thread(
                life_core.get_life_overview,
                gid,
                interaction.user.id,
                interaction.user.display_name,
            )
            view = life.FarmView(interaction.user, gid, overview=ov)
            msg = await core.send_v2(interaction.followup, embed=view.build_embed(), view=view, wait=True)
            view.message = msg
        except Exception as e:
            await core.safe_send_response(interaction, core.format_user_error(e, action="개인 농장 열기"), ephemeral=True)

    async def _act_other_life_play(self, interaction: discord.Interaction):
        try:
            await core.safe_defer(interaction)
            gid = interaction.guild_id or 0
            u_state, _, idle_logs = await asyncio.to_thread(
                other_life_core.get_other_life_state,
                gid,
                interaction.user.id,
                interaction.user.display_name,
            )
            view = other_life.OtherLifeGameView(interaction.user, gid, user_state=u_state, idle_logs=idle_logs)
            msg = await core.send_v2(interaction.followup, embed=view.build_embed(), view=view, wait=True)
            view.message = msg
        except Exception as e:
            await core.safe_send_response(interaction, core.format_user_error(e, action="타인의 삶 시작"), ephemeral=True)

    async def _act_other_life_codex(self, interaction: discord.Interaction):
        try:
            await core.safe_defer(interaction)
            gid = interaction.guild_id or 0
            u_state, _, _ = await asyncio.to_thread(
                other_life_core.get_other_life_state,
                gid,
                interaction.user.id,
                interaction.user.display_name,
            )
            view = other_life.OtherLifeCollectionView(interaction.user, gid, user_state=u_state)
            msg = await core.send_v2(interaction.followup, embed=view.build_embed(), view=view, wait=True)
            view.message = msg
        except Exception as e:
            await core.safe_send_response(interaction, core.format_user_error(e, action="타인의 삶 엔딩도감 열기"), ephemeral=True)

    async def _act_other_life_rank(self, interaction: discord.Interaction):
        try:
            await core.safe_defer(interaction)
            gid = interaction.guild_id or 0
            view = other_life.OtherLifeRankingView(interaction.user, gid)
            msg = await core.send_v2(interaction.followup, embed=view.build_embed(), view=view, wait=True)
            view.message = msg
        except Exception as e:
            await core.safe_send_response(interaction, core.format_user_error(e, action="타인의 삶 랭킹 조회"), ephemeral=True)

    async def _act_word_chain(self, interaction: discord.Interaction):
        try:
            await core.safe_defer(interaction)
            first_word = random.choice(["세카이", "음악", "별자리", "피아노", "출석", "콘서트", "하늘", "무지개", "기차", "바다"])
            view = stats.WordChainGameView(interaction.user, None, first_word)
            await core.send_v2(interaction.followup, embed=view.build_embed(), view=view, wait=True)
        except Exception as e:
            await core.safe_send_response(interaction, core.format_user_error(e, action="끝말잇기 시작"), ephemeral=True)

    async def _act_roulette(self, interaction: discord.Interaction):
        try:
            await core.safe_defer(interaction)
            view = stats.RussianRouletteView(interaction.user, bullets=1, bet_crystals=0)
            await core.send_v2(interaction.followup, embed=view.build_embed(), view=view, wait=True)
        except Exception as e:
            await core.safe_send_response(interaction, core.format_user_error(e, action="러시안룰렛 시작"), ephemeral=True)

    async def _act_pokedex_hub(self, interaction: discord.Interaction):
        await self._enter_sub_mode(interaction, "pokedex_hub")

    async def _act_ranking_hub(self, interaction: discord.Interaction):
        await self._enter_sub_mode(interaction, "ranking_hub")

    async def _act_sekai_pokedex(self, interaction: discord.Interaction):
        try:
            await core.safe_defer(interaction)
            guild_id = interaction.guild_id or 0
            stats_data = await asyncio.to_thread(core.get_card_pokedex_stats, guild_id, interaction.user.id)
            view = gacha.CardPokedexView(interaction.user, stats_data, guild_id=guild_id, initial_tab="char_rates")
            await core.send_v2(interaction.followup, embed=view.build_embed(), view=view, wait=True)
        except Exception as e:
            await core.safe_send_response(interaction, core.format_user_error(e, action="프로세카 카드도감 로드"), ephemeral=True)

    async def _act_gi_pokedex(self, interaction: discord.Interaction):
        try:
            v = genshin.GenshinPokedexView(interaction.guild_id or 0, interaction.user, tab="owned")
            await core.safe_send_response(interaction, embed=v.build_embed(), view=v)
        except Exception as e:
            await core.safe_send_response(interaction, core.format_user_error(e, action="원신 도감 로드"), ephemeral=True)

    async def _act_hsr_pokedex(self, interaction: discord.Interaction):
        try:
            v = hsr.HSRPokedexView(interaction.guild_id or 0, interaction.user, tab="owned")
            await core.safe_send_response(interaction, embed=v.build_embed(), view=v)
        except Exception as e:
            await core.safe_send_response(interaction, core.format_user_error(e, action="스타레일 도감 로드"), ephemeral=True)

    async def _act_fishing_pokedex(self, interaction: discord.Interaction):
        try:
            await core.safe_defer(interaction)
            guild_id = interaction.guild_id or 0
            st = await asyncio.to_thread(fishing_core.get_fishing_pokedex_stats, guild_id, interaction.user.id)
            view = fishing.FishingPokedexView(interaction.user, guild_id=guild_id, tab="lake", stats=st)
            msg = await core.send_v2(interaction.followup, embed=view.build_embed(), view=view, wait=True)
            view.message = msg
        except Exception as e:
            await core.safe_send_response(interaction, core.format_user_error(e, action="낚시 도감 로드"), ephemeral=True)

    async def _sub_sekai_rates(self, interaction: discord.Interaction):
        gacha_cog = self._find_cog_with_attr("proseka_rate_list_cmd")
        if gacha_cog:
            await gacha_cog.proseka_rate_list_cmd.callback(gacha_cog, interaction, 배너=None)
        else:
            await core.safe_send_response(interaction, "❌ 가챠 모듈을 찾을 수 없습니다.", ephemeral=True)

    async def _sub_gi_rates(self, interaction: discord.Interaction):
        v = genshin.GenshinRateView(banner_key="char1")
        await core.safe_send_response(interaction, embed=v.build_embed(), view=v, ephemeral=True)

    async def _sub_hsr_rates(self, interaction: discord.Interaction):
        v = hsr.HSRRateView(banner_key="char1")
        await core.safe_send_response(interaction, embed=v.build_embed(), view=v, ephemeral=True)

    async def _act_sekai_rank(self, interaction: discord.Interaction):
        gacha_cog = self._find_cog_with_attr("gacha_ranking_cmd")
        if gacha_cog:
            await gacha_cog.gacha_ranking_cmd.callback(gacha_cog, interaction)
        else:
            await core.safe_send_response(interaction, "❌ 가챠 모듈을 찾을 수 없습니다.", ephemeral=True)

    async def _act_gi_rank(self, interaction: discord.Interaction):
        v = genshin.GenshinRankingView(interaction.guild_id or 0, mode="ranking")
        await core.safe_send_response(interaction, embed=v.build_embed(interaction.guild), view=v)

    async def _act_hsr_rank(self, interaction: discord.Interaction):
        v = hsr.HSRRankingView(interaction.guild_id or 0, mode="ranking")
        await core.safe_send_response(interaction, embed=v.build_embed(interaction.guild), view=v)

    async def _act_fishing_rank(self, interaction: discord.Interaction):
        await core.safe_defer(interaction)
        view = fishing.FishingRankingView(interaction.user, guild_id=interaction.guild_id or 0)
        msg = await core.send_v2(interaction.followup, embed=view.build_embed(), view=view, wait=True)
        view.message = msg

    async def _act_economy_rank(self, interaction: discord.Interaction):
        await core.safe_defer(interaction)
        guild_id = interaction.guild_id or 0
        lb = await asyncio.to_thread(economy_core.get_economy_leaderboard, guild_id)
        view = economy.EconomyLeaderboardView(interaction.user, guild_id, "net_worth", lb=lb)
        msg = await core.send_v2(interaction.followup, embed=view.build_embed(), view=view, wait=True)
        view.message = msg

    # ==========================================================
    # 👤 4. 개인 (Personal) 콜백 구현부
    # ==========================================================
    async def _act_profile_card_png(self, interaction: discord.Interaction):
        try:
            await core.safe_defer(interaction)
            await economy._send_profile_card(interaction.followup.send, interaction.user, interaction.guild_id or 0)
        except Exception as e:
            await core.safe_send_response(interaction, core.format_user_error(e, action="통합 프로필카드 생성"), ephemeral=True)

    async def _act_sekai_profile(self, interaction: discord.Interaction):
        try:
            gacha_cog = self._find_cog_with_attr("my_profile_cmd")
            if gacha_cog:
                await gacha_cog.my_profile_cmd.callback(gacha_cog, interaction, None)
            else:
                await core.safe_send_response(interaction, "❌ 프로필 모듈을 찾을 수 없습니다.", ephemeral=True)
        except Exception as e:
            await core.safe_send_response(interaction, core.format_user_error(e, action="프로세카 내 프로필 조회"), ephemeral=True)

    async def _act_oshi_setup(self, interaction: discord.Interaction):
        try:
            view = OshiQuickSelectView(interaction.user, parent_dashboard=self)
            embed = discord.Embed(
                title="💖 나의 최애(오시) 프로세카 캐릭터 설정",
                description="아래 드롭다운 메뉴(그룹 A / 그룹 B)에서 대표 오시 캐릭터를 선택하면 즉시 반영됩니다!",
                color=discord.Color.from_rgb(255, 105, 180),
                timestamp=datetime.datetime.now(core.KST),
            )
            await core.safe_send_response(interaction, embed=embed, view=view, ephemeral=True)
        except Exception as e:
            await core.safe_send_response(interaction, core.format_user_error(e, action="오시 설정 창 열기"), ephemeral=True)

    async def _act_title_shop(self, interaction: discord.Interaction):
        try:
            await core.safe_defer(interaction)
            stats_data = await asyncio.to_thread(
                economy_core.get_title_shop_state,
                interaction.guild_id or 0,
                interaction.user.id,
                interaction.user.display_name,
            )
            view = economy.TitleStudioView(interaction.user, interaction.guild_id or 0, stats=stats_data)
            msg = await core.send_v2(interaction.followup, embed=view.build_embed(), view=view, wait=True)
            view.message = msg
        except Exception as e:
            await core.safe_send_response(interaction, core.format_user_error(e, action="칭호 상점 열기"), ephemeral=True)

    async def _act_crystal_transfer(self, interaction: discord.Interaction):
        if not interaction.guild:
            await core.safe_send_response(interaction, "❌ 서버 채널에서만 송금할 수 있습니다.", ephemeral=True)
            return
        view = CrystalTransferUserSelectView(interaction.user)
        embed = discord.Embed(
            title="💸 크리스탈 송금 대상 선택",
            description="• **수수료:** `5%`  ·  **일일 한도:** `5,000💎`\n• 받을 서버 멤버를 선택하면 금액 입력 창이 열립니다.",
            color=discord.Color.green(),
            timestamp=datetime.datetime.now(core.KST),
        )
        await core.safe_send_response(interaction, embed=embed, view=view, ephemeral=True)

    async def _act_user_info(self, interaction: discord.Interaction):
        try:
            stats_cog = self._find_cog_with_attr("user_profile_info_cmd")
            if stats_cog:
                await stats_cog.user_profile_info_cmd.callback(stats_cog, interaction, interaction.user)
            else:
                await core.safe_send_response(interaction, "❌ 유저정보 모듈을 찾을 수 없습니다.", ephemeral=True)
        except Exception as e:
            await core.safe_send_response(interaction, core.format_user_error(e, action="유저정보 조회"), ephemeral=True)

    async def _act_sekai_inv(self, interaction: discord.Interaction):
        try:
            await core.safe_defer(interaction)
            data = await asyncio.to_thread(core.load_data)
            u_key = str(interaction.user.id)
            user_cards_dict = core.safe_get_dict(data, "gacha_users", core.GLOBAL_GACHA_BUCKET, u_key, "cards")
            view = gacha.MyInventoryView(
                interaction.user,
                [c for c in user_cards_dict.values() if isinstance(c, dict)],
                items_per_page=10,
                guild_id=interaction.guild_id or 0,
            )
            await core.send_v2(interaction.followup, embed=view.build_embed(), view=view, wait=True)
        except Exception as e:
            await core.safe_send_response(interaction, core.format_user_error(e, action="프로세카 보관함 로드"), ephemeral=True)

    async def _act_sekai_dup_convert(self, interaction: discord.Interaction):
        try:
            await core.safe_defer(interaction, ephemeral=True)
            guild_id = interaction.guild_id or 0
            preview = await asyncio.to_thread(core.preview_duplicate_cards, guild_id, interaction.user.id)
            view = gacha.DuplicateConvertConfirmView(
                guild_id,
                interaction.user,
                preview,
                parent_menu_view=self,
                parent_menu_message=interaction.message,
            )
            await core.safe_send_response(interaction, embed=view.build_preview_embed(), view=view, ephemeral=True)
        except Exception as e:
            await core.safe_send_response(interaction, core.format_user_error(e, action="중복 카드 환전"), ephemeral=True)

    async def _act_sekai_deck_hub(self, interaction: discord.Interaction):
        await self._enter_sub_mode(interaction, "sekai_deck")

    async def _sub_sekai_deck_view(self, interaction: discord.Interaction):
        try:
            await core.safe_defer(interaction, ephemeral=True)
            data = await asyncio.to_thread(core.load_data)
            profile = core.ensure_user_profile(data, interaction.user.id, interaction.user.display_name)
            deck_ids = profile.get("deck", [])
            u_key = str(interaction.user.id)
            user_cards_dict = core.safe_get_dict(data, "gacha_users", core.GLOBAL_GACHA_BUCKET, u_key, "cards")

            deck_cards_lines = []
            for slot_idx, cid in enumerate(deck_ids, start=1):
                cinfo = core.as_dict(user_cards_dict.get(str(cid)) or user_cards_dict.get(cid))
                cname = cinfo.get("char_name", "미상")
                cprefix = cinfo.get("prefix", "")
                rlabel = cinfo.get("rarity_label", "★1")
                deck_cards_lines.append(
                    f"**슬롯 {slot_idx} (리더)**: {rlabel} [{cprefix}] **{cname}** (`ID: {cid}`)"
                    if slot_idx == 1
                    else f"**슬롯 {slot_idx}**: {rlabel} [{cprefix}] {cname} (`ID: {cid}`)"
                )

            desc = (
                "현재 편성된 5인 유닛 덱:\n\n" + "\n".join(deck_cards_lines)
                if deck_cards_lines
                else "현재 편성된 덱이 없습니다."
            )
            embed = discord.Embed(
                title=f"🎴 {interaction.user.display_name}님의 5인 유닛 덱 현황 & 편성",
                description=desc,
                color=discord.Color.from_rgb(235, 69, 158),
                timestamp=datetime.datetime.now(core.KST),
            )
            deck_view = SekaiDeckManageView(interaction.user, self.bot or interaction.client)
            await core.send_v2(interaction.followup, embed=embed, view=deck_view, ephemeral=True, wait=True)
        except Exception as e:
            await core.safe_send_response(interaction, core.format_user_error(e, action="덱 현황 조회"), ephemeral=True)

    async def _sub_sekai_card_enhance(self, interaction: discord.Interaction):
        await core.safe_send_modal(interaction, CardEnhanceQuickModal(self.bot or interaction.client))

    async def _sub_sekai_card_trade(self, interaction: discord.Interaction):
        if not interaction.guild:
            await core.safe_send_response(interaction, "❌ 서버 채널에서만 1:1 카드 교환을 이용할 수 있습니다.", ephemeral=True)
            return
        view = CardTradeUserSelectView(interaction.user, self.bot or interaction.client)
        embed = discord.Embed(
            title="🔄 프로세카 1:1 카드 교환 장터 (100💎)",
            description="• **수수료:** `100💎`\n• 카드를 교환할 서버 멤버를 선택하면 1:1 교환 스튜디오가 열립니다.",
            color=discord.Color.from_rgb(0, 204, 221),
            timestamp=datetime.datetime.now(core.KST),
        )
        await core.safe_send_response(interaction, embed=embed, view=view, ephemeral=True)

    async def _sub_sekai_card_gift(self, interaction: discord.Interaction):
        await core.safe_send_modal(interaction, CardGiftQuickModal(self.bot or interaction.client))

    async def _act_gi_personal_hub(self, interaction: discord.Interaction):
        await self._enter_sub_mode(interaction, "gi_personal")

    async def _act_gi_inv(self, interaction: discord.Interaction):
        v = genshin.GenshinInventoryView(interaction.guild_id or 0, interaction.user)
        await core.safe_send_response(interaction, embed=v.build_embed(), view=v)

    async def _act_gi_party(self, interaction: discord.Interaction):
        v = genshin.GenshinPartyView(interaction.guild_id or 0, interaction.user)
        await core.safe_send_response(interaction, embed=v.build_embed(), view=v)

    async def _act_hsr_personal_hub(self, interaction: discord.Interaction):
        await self._enter_sub_mode(interaction, "hsr_personal")

    async def _act_hsr_inv(self, interaction: discord.Interaction):
        v = hsr.HSRInventoryView(interaction.guild_id or 0, interaction.user)
        await core.safe_send_response(interaction, embed=v.build_embed(), view=v)

    async def _act_hsr_party(self, interaction: discord.Interaction):
        v = hsr.HSRPartyView(interaction.guild_id or 0, interaction.user)
        await core.safe_send_response(interaction, embed=v.build_embed(), view=v)

    async def _act_fishing_personal_hub(self, interaction: discord.Interaction):
        await self._enter_sub_mode(interaction, "fishing_personal")

    async def _sub_fishing_bag(self, interaction: discord.Interaction):
        await core.safe_defer(interaction)
        guild_id = interaction.guild_id or 0
        summary = await asyncio.to_thread(
            fishing_core.get_user_fishing_summary,
            guild_id,
            interaction.user.id,
            interaction.user.display_name,
        )
        view = fishing.FishingBagView(interaction.user, guild_id=guild_id, summary=summary)
        msg = await core.send_v2(interaction.followup, embed=view.build_embed(), view=view, wait=True)
        view.message = msg

    async def _sub_fishing_quest(self, interaction: discord.Interaction):
        await core.safe_defer(interaction)
        guild_id = interaction.guild_id or 0
        summary = await asyncio.to_thread(
            fishing_core.get_user_fishing_summary,
            guild_id,
            interaction.user.id,
            interaction.user.display_name,
        )
        view = fishing.FishingQuestView(interaction.user, guild_id=guild_id, summary=summary)
        msg = await core.send_v2(interaction.followup, embed=view.build_embed(), view=view, wait=True)
        view.message = msg

    async def _sub_fishing_profile(self, interaction: discord.Interaction):
        fishing_cog = self._find_cog_with_attr("fishing_profile_cmd")
        if fishing_cog:
            await fishing_cog.fishing_profile_cmd.callback(fishing_cog, interaction, 유저=None)
        else:
            await core.safe_send_response(interaction, "❌ 낚시 모듈을 찾을 수 없습니다.", ephemeral=True)

    async def _sub_fishing_market(self, interaction: discord.Interaction):
        try:
            await core.safe_defer(interaction)
            guild_id = interaction.guild_id or 0
            view = fishing.FishingMarketView(interaction.user, guild_id=guild_id)
            msg = await core.send_v2(interaction.followup, embed=view.build_embed(), view=view, wait=True)
            view.message = msg
        except Exception as e:
            await core.safe_send_response(interaction, core.format_user_error(e, action="어시장 시세 열기"), ephemeral=True)

    async def _sub_fishing_raid(self, interaction: discord.Interaction):
        try:
            await core.safe_defer(interaction)
            guild_id = interaction.guild_id or 0
            status = await asyncio.to_thread(fishing_core.get_fishing_boss_status, guild_id)
            view = fishing.FishingBossRaidView(interaction.user, guild_id=guild_id, status=status)
            msg = await core.send_v2(interaction.followup, embed=view.build_embed(), view=view, wait=True)
            view.message = msg
        except Exception as e:
            await core.safe_send_response(interaction, core.format_user_error(e, action="보스 레이드 전광판 열기"), ephemeral=True)

    async def _sub_fishing_workshop(self, interaction: discord.Interaction):
        try:
            await core.safe_defer(interaction)
            guild_id = interaction.guild_id or 0
            summary = await asyncio.to_thread(
                fishing_core.get_user_fishing_summary,
                guild_id,
                interaction.user.id,
                interaction.user.display_name,
            )
            view = fishing.FishingShopView(interaction.user, guild_id=guild_id, category="enhance", summary=summary)
            msg = await core.send_v2(interaction.followup, embed=view.build_embed(), view=view, wait=True)
            view.message = msg
        except Exception as e:
            await core.safe_send_response(interaction, core.format_user_error(e, action="강화·제작 공방 열기"), ephemeral=True)

    async def _act_todo_grass(self, interaction: discord.Interaction):
        try:
            await core.safe_defer(interaction)

            def _ensure_todo(data: dict) -> dict:
                profile = core.ensure_user_profile(data, interaction.user.id, interaction.user.display_name)
                core.ensure_user_todo_today(profile)
                return profile

            profile = await core.async_mutate_data(_ensure_todo)
            view = dday.TodoTrackerView(interaction.user, profile)
            await core.send_v2(interaction.followup, embed=view.build_embed(), view=view, wait=True)
        except Exception as e:
            await core.safe_send_response(interaction, core.format_user_error(e, action="오늘 목표 보드 로드"), ephemeral=True)

    async def _act_pomodoro(self, interaction: discord.Interaction):
        try:
            key = (interaction.guild_id or 0, interaction.user.id)
            if key in core.ACTIVE_POMODORO_TASKS:
                task_info = core.ACTIVE_POMODORO_TASKS.pop(key, None)
                if task_info:
                    task_info["task"].cancel()
                    v_ch = task_info.get("voice_channel")
                    muted_ids = task_info.get("muted_member_ids", set())
                    if v_ch:
                        for member in v_ch.members:
                            if not member.bot and (not muted_ids or member.id in muted_ids):
                                try:
                                    await member.edit(mute=False, reason="집중모드 수동 중지")
                                except Exception:
                                    pass
                await core.safe_send_response(
                    interaction,
                    "⏹️ **실행 중이던 뽀모도로 집중모드가 중지되었으며 음소거가 해제되었습니다!**",
                    ephemeral=True,
                )
                return
            await core.safe_send_modal(interaction, DashboardPomodoroModal(self.bot or interaction.client))
        except Exception as e:
            await core.safe_send_response(interaction, core.format_user_error(e, action="집중모드 실행"), ephemeral=True)

    async def _act_hardcore_study(self, interaction: discord.Interaction):
        try:
            key = (interaction.guild_id or 0, interaction.user.id)
            if key in core.ACTIVE_HARDCORE_STUDY_TASKS:
                task_info = core.ACTIVE_HARDCORE_STUDY_TASKS.pop(key, None)
                if task_info:
                    task_info["task"].cancel()
                    v_ch = task_info.get("voice_channel")
                    muted_ids = task_info.get("muted_member_ids", set())
                    if v_ch:
                        for member in v_ch.members:
                            if not member.bot and (not muted_ids or member.id in muted_ids):
                                try:
                                    await member.edit(mute=False, reason="하드코어 스터디 수동 중지")
                                except Exception:
                                    pass
                    vc = task_info.get("voice_client")
                    if vc and vc.is_connected():
                        try:
                            await vc.disconnect()
                        except Exception:
                            pass
                await core.safe_send_response(
                    interaction,
                    "⏹️ **실행 중이던 하드코어 스터디가 중지되었으며 음소거가 해제되었습니다!**",
                    ephemeral=True,
                )
                return

            await core.safe_send_modal(interaction, DashboardHardcoreStudyModal(self.bot or interaction.client))
        except Exception as e:
            await core.safe_send_response(interaction, core.format_user_error(e, action="하드코어 스터디 실행"), ephemeral=True)

    async def _act_reminder_hub(self, interaction: discord.Interaction):
        try:
            await core.safe_defer(interaction, ephemeral=True)
            data = await asyncio.to_thread(core.load_data)
            view = dday.ReminderHubView(interaction.user, interaction.channel_id, interaction.guild_id, data)
            await core.send_v2(interaction.followup, embed=view.build_embed(), view=view, ephemeral=True, wait=True)
        except Exception as e:
            await core.safe_send_response(interaction, core.format_user_error(e, action="알림 예약 허브 로드"), ephemeral=True)

    async def _act_secret_dday(self, interaction: discord.Interaction):
        try:
            await core.safe_defer(interaction, ephemeral=True)
            data = await asyncio.to_thread(core.load_data)
            prof = core.ensure_user_profile(data, interaction.user.id, interaction.user.display_name)
            view = dday.SecretDDayHubView(interaction.user, core.as_dict(prof.get("secret_ddays")))
            await core.send_v2(interaction.followup, embed=view.build_embed(), view=view, ephemeral=True, wait=True)
        except Exception as e:
            await core.safe_send_response(interaction, core.format_user_error(e, action="비밀 D-Day 보드 로드"), ephemeral=True)

    async def _act_meal_recommendation(self, interaction: discord.Interaction):
        self._meal_recommendations = None
        await self._enter_sub_mode(interaction, "meal_recommendation")

    def _get_meal_recommendations(self) -> dict[str, str]:
        if self._meal_recommendations is None:
            self._meal_recommendations = {
                meal: random.choice(options)
                for meal, options in _MEAL_RECOMMENDATION_OPTIONS.items()
            }
        return self._meal_recommendations

    async def _reroll_meal_recommendation(
        self,
        interaction: discord.Interaction,
        meal: str,
    ):
        recommendations = self._get_meal_recommendations()
        options = _MEAL_RECOMMENDATION_OPTIONS[meal]
        current = recommendations.get(meal)
        pool = [opt for opt in options if opt != current] if len(options) > 1 else list(options)
        recommendations[meal] = random.choice(pool)
        await core.safe_edit_response(
            interaction,
            embed=self.build_current_embed(),
            view=self,
        )

    async def _sub_meal_recommend_breakfast(self, interaction: discord.Interaction):
        await self._reroll_meal_recommendation(interaction, "breakfast")

    async def _sub_meal_recommend_lunch(self, interaction: discord.Interaction):
        await self._reroll_meal_recommendation(interaction, "lunch")

    async def _sub_meal_recommend_dinner(self, interaction: discord.Interaction):
        await self._reroll_meal_recommendation(interaction, "dinner")

    async def _sub_meal_recommend_all(self, interaction: discord.Interaction):
        prev = dict(self._meal_recommendations or {})
        self._meal_recommendations = {
            meal: random.choice([opt for opt in options if opt != prev.get(meal)] if len(options) > 1 else list(options))
            for meal, options in _MEAL_RECOMMENDATION_OPTIONS.items()
        }
        await core.safe_edit_response(
            interaction,
            embed=self.build_current_embed(),
            view=self,
        )

    async def _act_bday_partner_hub(self, interaction: discord.Interaction):
        await self._enter_sub_mode(interaction, "bday_partner")

    async def _act_partner_studio(self, interaction: discord.Interaction):
        try:
            data = await asyncio.to_thread(core.load_data)
            profile = core.ensure_user_profile(data, interaction.user.id, interaction.user.display_name)
            partner_id = profile.get("partner_id")
            if not partner_id:
                view = PartnerProposeUserSelectView(interaction.user, self.bot or interaction.client)
                embed = discord.Embed(
                    title="💌 파트너(짝꿍) 신청하기",
                    description="현재 등록된 파트너가 없습니다.\n• **혜택:** 카드 선물(`50💎`), 파트너 농장 물주기(`+50💎·+100🪙`), 공동 D-Day·음악 연동",
                    color=discord.Color.from_rgb(255, 105, 180),
                    timestamp=datetime.datetime.now(core.KST),
                )
                await core.safe_send_response(interaction, embed=embed, view=view, ephemeral=True)
                return
            await core.safe_defer(interaction, ephemeral=True)
            view = dday.PartnerHubView(interaction.user, partner_id, data)
            await core.send_v2(interaction.followup, embed=view.build_embed(), view=view, ephemeral=True, wait=True)
        except Exception as e:
            await core.safe_send_response(interaction, core.format_user_error(e, action="파트너 스튜디오 조회"), ephemeral=True)

    async def _sub_partner_propose(self, interaction: discord.Interaction):
        view = PartnerProposeUserSelectView(interaction.user, self.bot or interaction.client)
        embed = discord.Embed(
            title="💌 파트너(짝꿍) 신청 대상 선택",
            description="신청할 서버 멤버를 선택하면 상대방에게 파트너 수락 카드가 발송됩니다.",
            color=discord.Color.from_rgb(255, 105, 180),
            timestamp=datetime.datetime.now(core.KST),
        )
        await core.safe_send_response(interaction, embed=embed, view=view, ephemeral=True)

    async def _sub_partner_break(self, interaction: discord.Interaction):
        dday_cog = self._find_cog_with_attr("partner_cmd")
        if dday_cog:
            choice_brk = app_commands.Choice(name="💔 파트너 해제하기", value="break")
            await dday_cog.partner_cmd.callback(dday_cog, interaction, 동작=choice_brk)
        else:
            await core.safe_send_response(interaction, "❌ 파트너 모듈을 찾을 수 없습니다.", ephemeral=True)

    # ----------------------------------------------------
    # 🧩 추가 통합된 슬래시 명령어 세부 콜백
    # ----------------------------------------------------
    async def _act_my_temp_voice_remote(self, interaction: discord.Interaction):
        comm_cog = self._find_cog_with_attr("temp_voice_slash_cmd")
        if comm_cog:
            choice_remote = app_commands.Choice(name="🎛️ 내 임시 음성방 리모컨 호출 (방장/멤버용)", value="remote")
            await comm_cog.temp_voice_slash_cmd.callback(comm_cog, interaction, 메뉴=choice_remote)
        else:
            await core.safe_send_response(interaction, "❌ 임시 음성방 모듈을 찾을 수 없습니다.", ephemeral=True)

    async def _sub_ticket_custom_panel(self, interaction: discord.Interaction):
        if not await self.check_admin_permission(interaction, action_name="커스텀 티켓 패널 생성"):
            return
        await core.safe_send_modal(interaction, DashboardTicketCustomPanelModal(self.bot or interaction.client))

    async def _sub_ticket_member_modal(self, interaction: discord.Interaction):
        if not interaction.guild or not isinstance(interaction.user, discord.Member):
            await core.safe_send_response(interaction, "❌ 서버 티켓 채널에서만 사용할 수 있습니다.", ephemeral=True)
            return
        import ticket_core
        from cogs import tickets as _tickets_mod
        rec = ticket_core.get_ticket(interaction.guild.id, interaction.channel_id)
        if not _tickets_mod._is_ticket_staff(interaction.user, interaction.guild.id, self.bot or interaction.client, rec):
            await core.safe_send_response(
                interaction,
                "❌ 상담자(문의자)는 **`[🔒 티켓 닫기]`** 기능까지만 가능하며, 멤버 추가/제거는 **티켓 담당자(또는 관리자)** 만 가능합니다.",
                ephemeral=True,
            )
            return
        await core.safe_send_modal(interaction, DashboardTicketMemberModal(self.bot or interaction.client))

    async def _sub_ticket_close_current(self, interaction: discord.Interaction):
        ticket_cog = self._find_cog_with_attr("ticket_close_cmd")
        if ticket_cog:
            await ticket_cog.ticket_close_cmd.callback(ticket_cog, interaction)
        else:
            await core.safe_send_response(interaction, "❌ 티켓 모듈을 찾을 수 없습니다.", ephemeral=True)

    async def _sub_ticket_delete_current(self, interaction: discord.Interaction):
        ticket_cog = self._find_cog_with_attr("ticket_delete_cmd")
        if ticket_cog:
            await ticket_cog.ticket_delete_cmd.callback(ticket_cog, interaction)
        else:
            await core.safe_send_response(interaction, "❌ 티켓 모듈을 찾을 수 없습니다.", ephemeral=True)

    async def _sub_sticky_toggle(self, interaction: discord.Interaction):
        if not await self.check_admin_permission(interaction, action_name="고정메시지 토글", require_messages_perm=True):
            return
        comm_cog = self._find_cog_with_attr("sticky_toggle_cmd")
        if comm_cog:
            data = core.get_cached_data()
            cur_enabled = True
            if interaction.guild and interaction.channel:
                cfg = community_core.get_sticky_config(data, interaction.guild.id, interaction.channel.id)
                if cfg:
                    cur_enabled = bool(cfg.get("enabled", True))
            next_val = "off" if cur_enabled else "on"
            next_name = "🔴 끄기 (일시 중지)" if next_val == "off" else "🟢 켜기 (활성화)"
            choice_st = app_commands.Choice(name=next_name, value=next_val)
            await comm_cog.sticky_toggle_cmd.callback(comm_cog, interaction, 상태=choice_st, 채널=None)
        else:
            await core.safe_send_response(interaction, "❌ 커뮤니티 모듈을 찾을 수 없습니다.", ephemeral=True)

    async def _sub_dday_setup_board(self, interaction: discord.Interaction):
        if not await self.check_admin_permission(interaction, action_name="D-Day 채널·알림 설정", require_channels_perm=True):
            return
        await core.safe_defer(interaction, ephemeral=True)
        data = await asyncio.to_thread(core.load_data)
        view = dday.DDayChannelSetupView(self.bot or interaction.client, interaction.user, interaction.guild, data)
        msg = await core.send_v2(interaction.followup, embed=view.build_embed(), view=view, ephemeral=True, wait=True)
        view.message = msg

    async def _sub_dday_set_default_cat(self, interaction: discord.Interaction):
        if not await self.check_admin_permission(interaction, action_name="D-Day 기본 카테고리 지정", require_channels_perm=True):
            return
        cat = getattr(interaction.channel, "category", None)
        if not cat:
            await core.safe_send_response(interaction, "❌ 현재 채널이 속한 카테고리가 없습니다. 카테고리 내부 채널에서 실행해 주세요!", ephemeral=True)
            return
        await core.safe_defer(interaction, ephemeral=True)
        def _save_default_cat():
            with core._DATA_LOCK:
                data = core.load_data()
                core.set_guild_setting(data, interaction.guild_id, "default_category_id", cat.id)
                core.save_data(data)
        await asyncio.to_thread(_save_default_cat)
        await interaction.followup.send(
            f"✅ D-Day 전광판 기본 카테고리 지정 완료: 📁 **`{cat.name}`**",
            ephemeral=True,
        )

    async def _sub_music_prefs_modal(self, interaction: discord.Interaction):
        if not await self.check_admin_permission(interaction, action_name="모닝 음악 추천 상세 설정"):
            return
        await core.safe_send_modal(interaction, DashboardMorningMusicPrefsModal(self.bot or interaction.client))

    async def _sub_owner_sekai_normal(self, interaction: discord.Interaction):
        if not await self.check_bot_owner_permission(interaction, action_name="프로세카 일반 픽업 배너 전환"):
            return
        gacha_cog = self._find_cog_with_attr("set_pickup_cmd")
        if gacha_cog:
            choice_norm = app_commands.Choice(name="🌟 일반 / 현재 픽업 가챠 (★4 3.0%)", value="normal")
            await gacha_cog.set_pickup_cmd.callback(
                gacha_cog,
                interaction,
                모드=None,
                유닛=None,
                캐릭터=None,
                한정포함=True,
                배너=choice_norm,
            )
        else:
            await core.safe_send_response(interaction, "❌ 가챠 모듈을 찾을 수 없습니다.", ephemeral=True)

    async def _sub_owner_sekai_fes(self, interaction: discord.Interaction):
        if not await self.check_bot_owner_permission(interaction, action_name="프로세카 컬러풀 페스 전환"):
            return
        gacha_cog = self._find_cog_with_attr("set_pickup_cmd")
        if gacha_cog:
            choice_fes = app_commands.Choice(name="🎊 컬러풀 페스티벌 (★4 2배 · 6.0%!)", value="fes")
            await gacha_cog.set_pickup_cmd.callback(
                gacha_cog,
                interaction,
                모드=None,
                유닛=None,
                캐릭터=None,
                한정포함=True,
                배너=choice_fes,
            )
        else:
            await core.safe_send_response(interaction, "❌ 가챠 모듈을 찾을 수 없습니다.", ephemeral=True)

    async def _sub_owner_sekai_bday(self, interaction: discord.Interaction):
        if not await self.check_bot_owner_permission(interaction, action_name="프로세카 생일 배너 전환"):
            return
        gacha_cog = self._find_cog_with_attr("set_pickup_cmd")
        if gacha_cog:
            choice_bday = app_commands.Choice(name="🎂 생일 / 기념일 스페셜 (생일한정 UP!)", value="birthday")
            await gacha_cog.set_pickup_cmd.callback(
                gacha_cog,
                interaction,
                모드=None,
                유닛=None,
                캐릭터=None,
                한정포함=True,
                배너=choice_bday,
            )
        else:
            await core.safe_send_response(interaction, "❌ 가챠 모듈을 찾을 수 없습니다.", ephemeral=True)

    async def _sub_owner_sekai_custom_modal(self, interaction: discord.Interaction):
        if not await self.check_bot_owner_permission(interaction, action_name="프로세카 수동 픽업 설정"):
            return
        await core.safe_send_modal(interaction, DashboardSekaiOwnerPickupModal(self.bot or interaction.client))

    async def _sub_owner_sekai_select_tickets(self, interaction: discord.Interaction):
        if not await self.check_bot_owner_permission(interaction, action_name="셀렉트 리스트 특수 티켓 지급·관리"):
            return
        try:
            await core.safe_defer(interaction, ephemeral=True)
            view = gacha.OwnerSelectTicketGrantView(interaction.user)
            msg_obj = await core.send_v2(interaction.followup, embed=view.build_embed(), view=view, ephemeral=True, wait=True)
            view.message = msg_obj
        except Exception as e:
            await core.safe_send_response(interaction, core.format_user_error(e, action="셀렉트 티켓 제어판 열기"), ephemeral=True)

    async def _sub_owner_gi_custom_modal(self, interaction: discord.Interaction):
        if not await self.check_bot_owner_permission(interaction, action_name="원신 수동 픽업 설정"):
            return
        await core.safe_send_modal(interaction, DashboardGenshinOwnerPickupModal(self.bot or interaction.client))

    async def _sub_owner_hsr_custom_modal(self, interaction: discord.Interaction):
        if not await self.check_bot_owner_permission(interaction, action_name="스타레일 수동 픽업 설정"):
            return
        await core.safe_send_modal(interaction, DashboardHSROwnerPickupModal(self.bot or interaction.client))

    async def _act_sekai_register(self, interaction: discord.Interaction):
        try:
            await core.safe_defer(interaction, ephemeral=True)
            ok, msg, _ = await asyncio.to_thread(
                core.register_proseka_gacha_user, interaction.guild_id or 0, interaction.user.id
            )
            await core.safe_send_response(interaction, f"{'🎉' if ok else 'ℹ️'} {msg}", ephemeral=True)
        except Exception as e:
            await core.safe_send_response(interaction, core.format_user_error(e, action="프로세카 등록"), ephemeral=True)

    async def _act_sekai_pull_hub(self, interaction: discord.Interaction):
        await self._enter_sub_mode(interaction, "sekai_pull_hub")

    async def _sub_sekai_ceiling_exchange(self, interaction: discord.Interaction):
        try:
            if not await gacha.ensure_proseka_registered(interaction):
                return
            await core.safe_defer(interaction)
            view = gacha.GachaCeilingExchangeView(interaction.user, guild_id=interaction.guild_id or 0)
            await core.send_v2(interaction.followup, embed=view.build_embed(), view=view, wait=True)
        except Exception as e:
            await core.safe_send_response(interaction, core.format_user_error(e, action="천장 교환소 열기"), ephemeral=True)

    async def _sub_sekai_select_list(self, interaction: discord.Interaction):
        try:
            if not await gacha.ensure_proseka_registered(interaction):
                return
            await core.safe_defer(interaction)
            view = gacha.SelectListGachaView(interaction.user, guild_id=interaction.guild_id or 0)
            await core.send_v2(interaction.followup, embed=view.build_embed(), view=view, wait=True)
        except Exception as e:
            await core.safe_send_response(interaction, core.format_user_error(e, action="셀렉트 리스트 가챠 열기"), ephemeral=True)

    async def _sub_sekai_destiny_reroll(self, interaction: discord.Interaction):
        gacha_cog = self._find_cog_with_attr("proseka_pull_cmd")
        if gacha_cog:
            choice_dest = app_commands.Choice(name="🔮 운명 다시 뽑기 (1일 1회 · 3세트 중 택1)", value="destiny")
            await gacha_cog.proseka_pull_cmd.callback(gacha_cog, interaction, 횟수=None, 배너=None, 연출=None, 모드=choice_dest)
        else:
            await core.safe_send_response(interaction, "❌ 가챠 모듈을 찾을 수 없습니다.", ephemeral=True)

    async def _sub_sekai_reroll_sim(self, interaction: discord.Interaction):
        gacha_cog = self._find_cog_with_attr("proseka_pull_cmd")
        if gacha_cog:
            choice_sim = app_commands.Choice(name="🧪 리세마라 연습 모드 (저장 안 됨 · 무쿨타임)", value="practice")
            await gacha_cog.proseka_pull_cmd.callback(gacha_cog, interaction, 횟수=None, 배너=None, 연출=None, 모드=choice_sim)
        else:
            await core.safe_send_response(interaction, "❌ 가챠 모듈을 찾을 수 없습니다.", ephemeral=True)

    async def _sub_sekai_bday_free(self, interaction: discord.Interaction):
        gacha_cog = self._find_cog_with_attr("proseka_pull_cmd")
        if gacha_cog:
            choice_bday = app_commands.Choice(name="🎂 오늘의 생일 무료 단차 (생일 당일 1회)", value="birthday_free")
            await gacha_cog.proseka_pull_cmd.callback(gacha_cog, interaction, 횟수=None, 배너=None, 연출=None, 모드=choice_bday)
        else:
            await core.safe_send_response(interaction, "❌ 가챠 모듈을 찾을 수 없습니다.", ephemeral=True)

    async def _sub_sekai_card_search(self, interaction: discord.Interaction):
        await core.safe_send_modal(interaction, DashboardSekaiSearchModal(self.bot or interaction.client))

    async def _act_gi_banner_hub(self, interaction: discord.Interaction):
        await self._enter_sub_mode(interaction, "gi_banner_hub")

    def _make_gi_pull_cb(self, banner_key: str, count: int, practice: bool) -> Callable[[discord.Interaction], Awaitable[None]]:
        async def _cb(interaction: discord.Interaction):
            try:
                pv = genshin.GenshinPullAgainView(
                    interaction.user,
                    banner_key=banner_key,
                    skip_anim=False,
                    practice=practice,
                    last_count=count,
                )
                await pv._run_repull_with_cooldown(interaction, count)
            except Exception as e:
                await core.safe_send_response(interaction, core.format_user_error(e, action="원신 기원 실행"), ephemeral=True)
        _cb._feat_cb_name = "_sub_gi_banner_pull"
        return _cb

    async def _act_hsr_banner_hub(self, interaction: discord.Interaction):
        await self._enter_sub_mode(interaction, "hsr_banner_hub")

    def _make_hsr_warp_cb(self, banner_key: str, count: int, practice: bool) -> Callable[[discord.Interaction], Awaitable[None]]:
        async def _cb(interaction: discord.Interaction):
            try:
                wv = hsr.HSRWarpAgainView(
                    interaction.user,
                    banner_key=banner_key,
                    skip_anim=False,
                    practice=practice,
                    last_count=count,
                )
                await wv._run_rewarp_with_cooldown(interaction, count)
            except Exception as e:
                await core.safe_send_response(interaction, core.format_user_error(e, action="스타레일 워프 실행"), ephemeral=True)
        _cb._feat_cb_name = "_sub_hsr_banner_warp"
        return _cb

    async def _act_life_personal_hub(self, interaction: discord.Interaction):
        await self._enter_sub_mode(interaction, "life_personal_hub")

    async def _sub_life_coop_farm(self, interaction: discord.Interaction):
        try:
            await core.safe_defer(interaction)
            ov = await asyncio.to_thread(
                life_core.get_life_overview,
                interaction.guild_id or 0,
                interaction.user.id,
                interaction.user.display_name,
            )
            view = life.CommunityFarmView(interaction.user, interaction.guild, overview=ov)
            msg = await core.send_v2(interaction.followup, embed=view.build_embed(), view=view, wait=True)
            view.message = msg
        except Exception as e:
            await core.safe_send_response(interaction, core.format_user_error(e, action="공동 농장 열기"), ephemeral=True)

    async def _sub_life_pet(self, interaction: discord.Interaction):
        try:
            await core.safe_defer(interaction)
            gid = interaction.guild_id or 0
            ov = await asyncio.to_thread(
                life_core.get_life_overview,
                gid,
                interaction.user.id,
                interaction.user.display_name,
            )
            view = life.PetCareView(interaction.user, gid, overview=ov)
            msg = await core.send_v2(interaction.followup, embed=view.build_embed(), view=view, wait=True)
            view.message = msg
        except Exception as e:
            await core.safe_send_response(interaction, core.format_user_error(e, action="펫 돌보기 창 열기"), ephemeral=True)

    async def _sub_life_cook(self, interaction: discord.Interaction):
        try:
            await core.safe_defer(interaction)
            gid = interaction.guild_id or 0
            ov = await asyncio.to_thread(
                life_core.get_life_overview,
                gid,
                interaction.user.id,
                interaction.user.display_name,
            )
            view = life.CookingView(interaction.user, gid, overview=ov)
            msg = await core.send_v2(interaction.followup, embed=view.build_embed(), view=view, wait=True)
            view.message = msg
        except Exception as e:
            await core.safe_send_response(interaction, core.format_user_error(e, action="요리 주방 열기"), ephemeral=True)

    async def _sub_life_buffs(self, interaction: discord.Interaction):
        life_cog = self._find_cog_with_attr("life_buffs")
        if life_cog:
            await life_cog.life_buffs.callback(life_cog, interaction)
        else:
            await core.safe_send_response(interaction, "❌ 생활 모듈을 찾을 수 없습니다.", ephemeral=True)

    async def _sub_gi_profile(self, interaction: discord.Interaction):
        bot_ref = self.bot or interaction.client
        gi_cog = bot_ref.get_cog("GenshinCog") if bot_ref else None
        if gi_cog and hasattr(gi_cog, "profile_cmd"):
            await gi_cog.profile_cmd.callback(gi_cog, interaction, 대상=None, 대표캐릭터=None, 상태문구=None)
        else:
            await core.safe_send_response(interaction, "❌ 원신 모듈을 찾을 수 없습니다.", ephemeral=True)

    async def _sub_gi_profile_edit(self, interaction: discord.Interaction):
        await core.safe_send_modal(interaction, DashboardGenshinProfileModal(self.bot or interaction.client))

    async def _sub_hsr_profile(self, interaction: discord.Interaction):
        bot_ref = self.bot or interaction.client
        hsr_cog = bot_ref.get_cog("HSRCog") if bot_ref else None
        if hsr_cog and hasattr(hsr_cog, "profile_cmd"):
            await hsr_cog.profile_cmd.callback(hsr_cog, interaction, 대상=None, 대표캐릭터=None, 상태문구=None)
        else:
            await core.safe_send_response(interaction, "❌ 스타레일 모듈을 찾을 수 없습니다.", ephemeral=True)

    async def _sub_hsr_profile_edit(self, interaction: discord.Interaction):
        await core.safe_send_modal(interaction, DashboardHSRProfileModal(self.bot or interaction.client))

    async def _sub_fishing_env(self, interaction: discord.Interaction):
        fishing_cog = self._find_cog_with_attr("fishing_env_cmd")
        if fishing_cog:
            await fishing_cog.fishing_env_cmd.callback(fishing_cog, interaction)
        else:
            await core.safe_send_response(interaction, "❌ 낚시 모듈을 찾을 수 없습니다.", ephemeral=True)

    async def _sub_fishing_duel(self, interaction: discord.Interaction):
        if not interaction.guild:
            await core.safe_send_response(interaction, "❌ 1:1 대물 낚시 대결은 서버 채널에서만 신청할 수 있습니다.", ephemeral=True)
            return
        view = FishingDuelTargetSelectView(interaction.user, interaction.guild.id)
        embed = discord.Embed(
            title="⚔️ 1:1 낚시 대결 — 상대 선택",
            description="대결할 서버 멤버를 선택하면 3라운드 낚시 대결이 시작됩니다.",
            color=discord.Color.from_rgb(56, 174, 248),
        )
        await core.safe_send_response(interaction, embed=embed, view=view, ephemeral=True)

    # ----------------------------------------------------
    # ☀️ 일일 루틴 · 주간 미션 · 환전소 · 쇼케이스 · 파트너 농장 · 즉석 미니 대전
    # ----------------------------------------------------
    async def _act_daily_routine(self, interaction: discord.Interaction):
        try:
            await core.safe_defer(interaction)
            gid = interaction.guild_id or 0
            st = await asyncio.to_thread(
                routine_core.get_daily_routine_status, gid, interaction.user.id, interaction.user.display_name
            )
            view = routine.DailyRoutineHubView(self.bot or interaction.client, interaction.user, gid, status=st)
            await core.send_v2(interaction.followup, embed=view.build_embed(), view=view, wait=True)
        except Exception as e:
            await core.safe_send_response(interaction, core.format_user_error(e, action="일일 루틴 허브 로드"), ephemeral=True)

    async def _act_weekly_missions(self, interaction: discord.Interaction):
        try:
            await core.safe_defer(interaction)
            gid = interaction.guild_id or 0
            view = routine.WeeklyMissionView(interaction.user, gid)
            await core.send_v2(interaction.followup, embed=view.build_embed(), view=view, wait=True)
        except Exception as e:
            await core.safe_send_response(interaction, core.format_user_error(e, action="주간 미션 보드 로드"), ephemeral=True)

    async def _act_currency_exchange(self, interaction: discord.Interaction):
        try:
            await core.safe_defer(interaction)
            gid = interaction.guild_id or 0
            view = routine.CurrencyExchangeView(interaction.user, gid)
            await core.send_v2(interaction.followup, embed=view.build_embed(), view=view, wait=True)
        except Exception as e:
            await core.safe_send_response(interaction, core.format_user_error(e, action="환전소 로드"), ephemeral=True)

    async def _act_showcase(self, interaction: discord.Interaction):
        try:
            await core.safe_defer(interaction)
            gid = interaction.guild_id or 0
            view = routine.ShowcaseView(interaction.user, gid)
            await core.send_v2(interaction.followup, embed=view.build_embed(), view=view, wait=True)
        except Exception as e:
            await core.safe_send_response(interaction, core.format_user_error(e, action="수집품 쇼케이스 로드"), ephemeral=True)

    async def _act_partner_farm_water(self, interaction: discord.Interaction):
        try:
            await core.safe_defer(interaction)
            gid = interaction.guild_id or 0
            ok, msg = await asyncio.to_thread(
                routine_core.water_partner_farm, gid, interaction.user.id, interaction.user.display_name
            )
            await interaction.followup.send(msg, ephemeral=not ok)
        except Exception as e:
            await core.safe_send_response(interaction, core.format_user_error(e, action="파트너 농장 물주기"), ephemeral=True)

    async def _act_mini_battle_hub(self, interaction: discord.Interaction):
        try:
            await core.safe_defer(interaction)
            view = routine.MiniBattleHubView(interaction.user)
            await core.send_v2(interaction.followup, embed=view.build_embed(), view=view, wait=True)
        except Exception as e:
            await core.safe_send_response(interaction, core.format_user_error(e, action="즉석 미니 대전 로드"), ephemeral=True)


# 외부 참조용 별칭
SettingsHubView = MasterDashboardView
core.SAFE_VIEW_REGISTRY["Settings"] = MasterDashboardView
core.SAFE_VIEW_REGISTRY["GuildFeatureToggleView"] = GuildFeatureToggleView
core.SAFE_VIEW_REGISTRY["FeatureDisabledQuickAdminView"] = FeatureDisabledQuickAdminView


# ==========================================
# 🚀 Dashboard (설정) Cog 메인 클래스
# ==========================================
class Dashboard(commands.Cog, name="설정"):
    """norosi 봇의 모든 기능을 [일반 · 고급 · 미니게임 · 개인] 4대 카테고리와 통합 페이지네이션으로 제어하는 모듈"""

    def __init__(self, bot: commands.Bot):
        self.bot = bot

    _CATEGORY_ALIASES = {
        "home": "home", "홈": "home", "메인": "home",
        "general": "general", "일반": "general",
        "advanced": "advanced", "고급": "advanced", "관리자": "advanced",
        "minigame": "minigame", "미니게임": "minigame", "게임": "minigame",
        "personal": "personal", "개인": "personal",
        "ranking": "ranking", "랭킹": "ranking", "순위": "ranking",
        "pokedex": "pokedex", "도감": "pokedex", "확률": "pokedex",
    }

    async def _ac_settings_search(
        self,
        interaction: discord.Interaction,
        current: str,
    ) -> List[app_commands.Choice[str]]:
        tier = detect_user_perm_tier_sync(interaction.user, interaction.guild)
        allowed_perms = {PERM_USER}
        if tier in (PERM_ADMIN, PERM_OWNER):
            allowed_perms.add(PERM_ADMIN)
        if tier == PERM_OWNER:
            allowed_perms.add(PERM_OWNER)
        cached = core.get_cached_data()
        dash_view = MasterDashboardView(
            bot=self.bot,
            user=interaction.user,
            guild=interaction.guild,
            data=cached if isinstance(cached, dict) else {},
            initial_tab="home",
        )
        kw = (current or "").strip()
        choices: List[app_commands.Choice[str]] = []
        seen_vals: set[str] = set()
        if kw:
            matches = search_dashboard_features(dash_view, kw)
            for m in matches:
                item = m.get("item") or {}
                if item.get("perm", PERM_USER) not in allowed_perms:
                    continue
                lbl = str(item.get("label") or "").strip()
                if not lbl or lbl in seen_vals:
                    continue
                em = str(item.get("emoji") or "🔹").strip()
                cat_lbl = str(m.get("cat_label") or "").strip()
                name = f"{em} {lbl} · {cat_lbl}"[:100] if cat_lbl else f"{em} {lbl}"[:100]
                choices.append(app_commands.Choice(name=name, value=lbl[:100]))
                seen_vals.add(lbl)
                if len(choices) >= 25:
                    break
        else:
            popular_keys = (
                "출석", "아침·점심·저녁 추천", "프로필", "낚시",
                "프로세카", "원신", "스타레일", "음성",
                "농장", "타인의 삶", "D-Day", "감사로그", "티켓",
            )
            for pk in popular_keys:
                for m in search_dashboard_features(dash_view, pk):
                    item = m.get("item") or {}
                    if item.get("perm", PERM_USER) not in allowed_perms:
                        continue
                    lbl = str(item.get("label") or "").strip()
                    if not lbl or lbl in seen_vals:
                        continue
                    em = str(item.get("emoji") or "🔹").strip()
                    cat_lbl = str(m.get("cat_label") or "").strip()
                    name = f"{em} {lbl} · {cat_lbl}"[:100] if cat_lbl else f"{em} {lbl}"[:100]
                    choices.append(app_commands.Choice(name=name, value=lbl[:100]))
                    seen_vals.add(lbl)
                    break
                if len(choices) >= 25:
                    break
        return choices[:25]

    @app_commands.command(
        name="설정",
        description="⚙️ 기능 카테고리 및 키워드 검색으로 모든 봇 기능을 실행·관리합니다.",
    )
    @app_commands.describe(
        카테고리="바로 진입할 카테고리 선택",
        검색="기능 키워드 검색",
    )
    @app_commands.choices(
        카테고리=[
            app_commands.Choice(name="🏠 [홈] 통합 설정 메인", value="home"),
            app_commands.Choice(name="🌐 [일반] 출석·일정·음악·날씨·통계·모집", value="general"),
            app_commands.Choice(name="⚙️ [고급] 서버 관리자 & 봇 주인 설정", value="advanced"),
            app_commands.Choice(name="🎮 [미니게임] 프로세카·원신·스타레일·낚시·농장·게임", value="minigame"),
            app_commands.Choice(name="👤 [개인] 프로필·식사추천·보관함·목표·루틴·환전·대전", value="personal"),
            app_commands.Choice(name="🏆 [랭킹] 통합 랭킹 보드", value="ranking"),
            app_commands.Choice(name="📖 [도감] 통합 도감 & 확률표", value="pokedex"),
        ]
    )
    @app_commands.autocomplete(검색=_ac_settings_search)
    async def slash_settings(
        self,
        interaction: discord.Interaction,
        카테고리: Optional[app_commands.Choice[str]] = None,
        검색: Optional[str] = None,
    ):
        kw_clean = (검색 or "").strip()
        if kw_clean:
            await core.safe_defer(interaction, ephemeral=True)
            data = await asyncio.to_thread(core.load_data)
            dash_view = MasterDashboardView(
                bot=self.bot,
                user=interaction.user,
                guild=interaction.guild,
                data=data,
                initial_tab="home",
            )
            matches = search_dashboard_features(dash_view, kw_clean)
            s_view = DashboardSearchResultView(dash_view, kw_clean, matches, owner_id=interaction.user.id)
            await core.send_v2(interaction.followup, embed=s_view.build_embed(), view=s_view, ephemeral=True, wait=True)
            return

        await core.safe_defer(interaction)
        data = await asyncio.to_thread(core.load_data)
        init_cat = 카테고리.value if 카테고리 else "home"
        view = MasterDashboardView(
            bot=self.bot,
            user=interaction.user,
            guild=interaction.guild,
            data=data,
            initial_tab=init_cat,
        )
        msg = await core.send_v2(interaction.followup, embed=view.build_current_embed(), view=view, wait=True)
        view.message = msg

class FishingDuelTargetSelectView(core.SafeView):
    """/설정에서 1:1 대물 낚시 대결 상대를 선택해 즉시 대결을 개시하는 뷰"""

    def __init__(self, challenger: discord.abc.User, guild_id: int):
        super().__init__(timeout=180)
        self.challenger = challenger
        self.guild_id = int(guild_id or 0)

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if not await super().interaction_check(interaction):
            return False
        if interaction.user.id != self.challenger.id:
            await core.safe_send_response(interaction, "❌ 대결을 신청한 본인만 상대를 선택할 수 있습니다.", ephemeral=True)
            return False
        return True

    @discord.ui.select(
        cls=discord.ui.UserSelect,
        placeholder="⚔️ 1:1 낚시 대결할 서버 멤버를 선택하세요...",
        min_values=1,
        max_values=1,
        row=0,
    )
    async def pick_opponent(self, interaction: discord.Interaction, select: discord.ui.UserSelect):
        target = select.values[0]
        if target.id == interaction.user.id:
            await core.safe_send_response(interaction, "❌ 자기 자신과는 1:1 낚시 대결을 진행할 수 없습니다!", ephemeral=True)
            return
        if getattr(target, "bot", False):
            await core.safe_send_response(interaction, "❌ 봇에게는 낚시 대결을 신청할 수 없습니다!", ephemeral=True)
            return
        await core.safe_defer(interaction)
        duel_view = fishing.FishingDuelView(interaction.user, guild_id=self.guild_id, opponent=target, wager=0)
        await core.send_v2(interaction.followup, content=f"⚔️ {target.mention}님에게 **1:1 대물 낚시 대결** 도전장이 도착했습니다!",
            embed=duel_view.build_embed(),
            view=duel_view,
            wait=True,)


class OwnerBlacklistModal(core.SafeModal):
    """봇 주인 전용 유저/서버 블랙리스트 추가·해제 입력 모달"""
    _modal_intro = '[봇주 전용] 대상 유저 또는 서버의 블랙리스트 차단을 등록합니다.'
    _modal_field_descriptions = {
        'reason_input': '블랙리스트 차단 사유를 입력하세요.',
        'user_select': '차단할 유저를 목록에서 선택합니다. (선택)',
        'target_id_input': '유저 또는 서버 숫자 ID를 직접 입력하세요. (선택)',
    }

    def __init__(self, parent_view: "OwnerBlacklistManageView", target_kind: str, block: bool):
        kind_lbl = "유저" if target_kind == "user" else "서버"
        act_lbl = "차단 등록" if block else "차단 해제"
        super().__init__(title=f"🚫 {kind_lbl} {act_lbl}"[:45])
        self.parent_view = parent_view
        self.target_kind = target_kind
        self.block = block
        if target_kind == "user":
            self.user_select = discord.ui.UserSelect(
                required=False,
                max_values=1,
                placeholder="목록에서 유저 선택 (또는 아래 ID 직접 입력)",
            )
            self.target_id_input = discord.ui.TextInput(
                placeholder="예: 123456789012345678",
                required=False,
                max_length=30,
            )
            self.add_item(discord.ui.Label(text="대상 유저 선택 (선택)", component=self.user_select))
            self.add_item(discord.ui.Label(text="대상 Discord ID 직접 입력 (선택)", component=self.target_id_input))
        else:
            self.user_select = None
            self.target_id_input = discord.ui.TextInput(
                placeholder="예: 123456789012345678",
                required=True,
                max_length=30,
            )
            self.add_item(discord.ui.Label(text="대상 서버 Discord ID (숫자)", component=self.target_id_input))

        self.reason_input = discord.ui.TextInput(
            placeholder="예: 스팸 및 악용",
            required=False,
            max_length=120,
        )
        self.add_item(discord.ui.Label(text="차단 사유 (해제 시 비워두기)", component=self.reason_input))

    async def on_submit(self, interaction: discord.Interaction):
        bot_ref = interaction.client
        is_owner = (
            await bot_ref.is_bot_owner_user(interaction.user)
            if hasattr(bot_ref, "is_bot_owner_user")
            else bool(core.BOT_OWNER_ID and interaction.user.id == core.BOT_OWNER_ID)
        )
        if not is_owner:
            await core.safe_send_response(interaction, "❌ 봇 주인만 사용할 수 있습니다.", ephemeral=True)
            return
        sel_users = list(self.user_select.values or []) if self.user_select is not None else []
        raw_id = str(sel_users[0].id) if sel_users else (self.target_id_input.value or "").strip()
        if not raw_id.isdigit():
            await core.safe_send_response(interaction, "❌ 대상 유저를 선택하거나 숫자 형태의 Discord ID를 입력해 주세요.", ephemeral=True)
            return
        await core.safe_defer(interaction, ephemeral=True)
        reason = (self.reason_input.value or "").strip() or "운영 정책 위반"
        if self.target_kind == "user":
            await asyncio.to_thread(core.set_user_blacklist, raw_id, self.block, reason)
            kind_lbl = "유저"
        else:
            await asyncio.to_thread(core.set_guild_blacklist, raw_id, self.block, reason)
            kind_lbl = "서버"
        act_txt = f"차단 등록 완료 (`{reason}`)" if self.block else "차단 해제 완료"
        embed = await asyncio.to_thread(self.parent_view.build_embed)
        await core.safe_edit_response(
            interaction,
            content=f"✅ **{kind_lbl} `{raw_id}`** {act_txt}",
            embed=embed,
            view=self.parent_view,
        )


class OwnerBlacklistManageView(core.SafeView):
    """봇 주인 전용 유저·서버 블랙리스트 조회 및 차단/해제 제어판"""
    _v2_overflow_menus = (
        {
            'row': 0,
            'groups': (
                ('🔓 해제·갱신', ('btn_unblock_user', 'btn_unblock_guild', 'btn_refresh')),
            ),
        },
    )
    _v2_overflow_descriptions = {
        'btn_unblock_user': '차단된 유저의 이용 제한을 해제합니다.',
        'btn_unblock_guild': '차단된 서버의 이용 제한을 해제합니다.',
        'btn_refresh': '블랙리스트 현황을 새로고침합니다.',
    }
    _v2_collapsible_mode = "all"
    _v2_collapsible_keep_open = 1
    _v2_hero_cta = ("btn_block_user",)

    def __init__(self, bot: Optional[commands.Bot], owner_id: int):
        super().__init__(timeout=300)
        self.bot = bot
        self.owner_id = int(owner_id)

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if not await super().interaction_check(interaction):
            return False
        if interaction.user.id != self.owner_id:
            await core.safe_send_response(interaction, "❌ 이 패널을 연 봇 주인만 조작할 수 있습니다.", ephemeral=True)
            return False
        return True

    def build_embed(self) -> discord.Embed:
        data = core.get_cached_data_ro()
        bl = core.as_dict(data.get("blacklist"))
        u_map = core.as_dict(bl.get("users"))
        g_map = core.as_dict(bl.get("guilds"))
        u_lines = [
            f"• `{uid}` — {info.get('reason', '-') if isinstance(info, dict) else info}"
            for uid, info in list(u_map.items())[:15]
        ] or ["*(차단된 유저 없음)*"]
        g_lines = [
            f"• `{gid}` — {info.get('reason', '-') if isinstance(info, dict) else info}"
            for gid, info in list(g_map.items())[:15]
        ] or ["*(차단된 서버 없음)*"]
        embed = discord.Embed(
            title="🚫 [봇 주인 전용] 유저·서버 차단(블랙리스트) 관리",
            description="봇 악용 유저 또는 서버 ID를 즉시 차단하거나 해제합니다.",
            color=discord.Color.from_rgb(237, 66, 69),
            timestamp=datetime.datetime.now(core.KST),
        )
        embed.add_field(name=f"👤 차단된 유저 ({len(u_map)}명)", value="\n".join(u_lines)[:1024], inline=False)
        embed.add_field(name=f"🏰 차단된 서버 ({len(g_map)}곳)", value="\n".join(g_lines)[:1024], inline=False)
        return embed

    @discord.ui.button(label="👤 유저 차단", style=discord.ButtonStyle.danger, row=0)
    async def btn_block_user(self, interaction: discord.Interaction, button: discord.ui.Button):
        await core.safe_send_modal(interaction, OwnerBlacklistModal(self, "user", True))

    @discord.ui.button(label="✅ 유저 해제", style=discord.ButtonStyle.success, row=0)
    async def btn_unblock_user(self, interaction: discord.Interaction, button: discord.ui.Button):
        await core.safe_send_modal(interaction, OwnerBlacklistModal(self, "user", False))

    @discord.ui.button(label="🏰 서버 차단", style=discord.ButtonStyle.danger, row=1)
    async def btn_block_guild(self, interaction: discord.Interaction, button: discord.ui.Button):
        await core.safe_send_modal(interaction, OwnerBlacklistModal(self, "guild", True))

    @discord.ui.button(label="✅ 서버 해제", style=discord.ButtonStyle.success, row=1)
    async def btn_unblock_guild(self, interaction: discord.Interaction, button: discord.ui.Button):
        await core.safe_send_modal(interaction, OwnerBlacklistModal(self, "guild", False))

    @discord.ui.button(label="🔄 새로고침", style=discord.ButtonStyle.secondary, row=1)
    async def btn_refresh(self, interaction: discord.Interaction, button: discord.ui.Button):
        await core.safe_defer(interaction)
        embed = await asyncio.to_thread(self.build_embed)
        await core.safe_edit_response(interaction, embed=embed, view=self)


async def setup(bot: commands.Bot):
    await bot.add_cog(Dashboard(bot))
