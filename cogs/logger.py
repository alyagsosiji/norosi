import os
import io
import ipaddress
import re
import copy
import time
import asyncio
import datetime
import urllib.parse
from typing import Any, Optional
import discord
from discord import app_commands
from discord.ext import commands
import core
import chat_archive_core

ANNOUNCEMENT_COLORS = {
    "cyan": (discord.Color.from_rgb(0, 204, 221), "청록 (시그니처 민트)"),
    "royal_blue": (discord.Color.from_rgb(88, 101, 242), "로열블루 (클래식)"),
    "emerald": (discord.Color.from_rgb(36, 128, 70), "에메랄드그린 (안정감)"),
    "rose_pink": (discord.Color.from_rgb(235, 69, 158), "로즈핑크 (이벤트)"),
    "gold": (discord.Color.from_rgb(241, 196, 15), "골드옐로우 (점검/VIP)"),
    "dark_navy": (discord.Color.from_rgb(47, 49, 54), "다크나이트 (모던 차콜)")
}

ANNOUNCEMENT_BADGES = {
    "normal": ("📢", "OFFICIAL NOTICE", "일반 공지"),
    "urgent": ("🚨", "URGENT NOTICE", "필독 / 긴급 공지"),
    "event": ("🎉", "SPECIAL EVENT", "이벤트 & 축제"),
    "update": ("🛠️", "SYSTEM UPDATE", "시스템 점검 & 패치"),
    "rules": ("📜", "RULES & GUIDES", "서버 규정 & 수칙"),
    "reward": ("🎁", "SPECIAL REWARD", "보상 & 선물 배포")
}

ANNOUNCEMENT_TEMPLATES = {
    "maintenance": {
        "title": "정기 점검 및 업데이트 안내",
        "badge": "update",
        "color": "gold",
        "content": (
            "안녕하세요.\n"
            "안정적인 운영을 위해 점검 및 업데이트를 진행합니다.\n\n"
            "⏰ **점검 일시:** 2026년 00월 00일 00:00 ~ 00:00\n"
            "🛠️ **작업 내용:** 시스템 안정화 및 기능 점검\n"
            "⚠️ **영향 범위:** 점검 시간 동안 일부 기능 이용이 제한될 수 있습니다."
        )
    },
    "rules": {
        "title": "서버 이용 수칙 안내",
        "badge": "rules",
        "color": "rose_pink",
        "content": (
            "원활한 커뮤니티 운영을 위해 아래 수칙을 준수해 주세요.\n\n"
            "1️⃣ **상호 존중:** 비방, 욕설, 차별적 언행 금지\n"
            "2️⃣ **채널 목적 준수:** 각 채널 주제에 맞는 대화 및 자료 공유\n"
            "3️⃣ **스팸 금지:** 무단 홍보, 초대 링크 도배, 과도한 멘션 금지\n"
            "4️⃣ **개인정보 보호:** 본인 및 타인의 개인정보 공유 금지"
        )
    },
    "event": {
        "title": "🎉 서버 이벤트 안내",
        "badge": "event",
        "color": "cyan",
        "content": (
            "서버 이벤트가 진행됩니다.\n\n"
            "📅 **이벤트 기간:** 2026년 00월 00일 ~ 2026년 00월 00일\n"
            "🎁 **참여 보상:** (보상 내용을 입력하세요)\n"
            "🎯 **참여 방법:** (참여 방법을 입력하세요)"
        )
    },
    "reward": {
        "title": "🎁 이벤트 보상 지급 안내",
        "badge": "reward",
        "color": "emerald",
        "content": (
            "이벤트 참여 보상이 지급됩니다.\n\n"
            "🎁 **지급 내용:** (보상 내용을 입력하세요)\n"
            "📬 **수령 방법:** (수령 방법을 입력하세요)"
        )
    },
    "notice": {
        "title": "서버 공지사항",
        "badge": "normal",
        "color": "royal_blue",
        "content": (
            "안녕하세요.\n\n"
            "📌 **주요 안내:**\n"
            "• 내용 1: (안내 사항을 입력하세요)\n"
            "• 내용 2: (세부 일정을 입력하세요)"
        )
    }
}



LOG_CATEGORY_META = [
    ("mod_admin", "🛡️ Mod/Admin", "타임아웃, 닉네임, 추방/정리, 음성 강제조치, 오토모드·레이드 보안 감지"),
    ("channels", "📢 Channels", "채널(포럼·미디어 포함) 생성/삭제/수정, 권한, 음성방 상태, 스레드, 초대 감지"),
    ("messages", "💬 Messages", "메시지 삭제, 수정, 대량 삭제, 고정/해제, 투표(Poll) 감지"),
    ("members", "👥 Members", "멤버 입·퇴장, 차단/해제, 역할 부여/제거, 서버 전용 프로필 감지"),
    ("voice", "🔊 Voice", "음성 채널 입장, 퇴장, 이동, 화면공유/카메라/스테이지 감지"),
    ("roles", "🛡️ Roles", "역할 생성, 삭제, 이름·색상·아이콘·권한·순서 변경 감지"),
    ("server", "🌐 Server", "서버·보안 설정, 이모지, 스티커·사운드보드, 이벤트, 온보딩·연동 감지"),
]

LOG_CATEGORY_KEYS = tuple(k for k, _, _ in LOG_CATEGORY_META)
LOG_CATEGORY_MAP = {k: (lbl, dsc) for k, lbl, dsc in LOG_CATEGORY_META}

# 카테고리 ON 시 활성화되는 세부 감지 항목(Sub-Events) 메타데이터
LOG_SUB_EVENTS_META: dict[str, list[tuple[str, str, str, bool]]] = {
    "mod_admin": [
        ("timeout", "⏳ 타임아웃 적용/해제", "멤버 타임아웃(활동 제한) 적용 및 해제 감지", True),
        ("nickname", "🏷️ 닉네임(별명) 변경", "멤버 서버 별명 변경 전·후 비교 감지", True),
        ("kick_prune", "🥾 멤버 추방 / 정리", "강제 추방(Kick) 및 비활성 멤버 정리(Prune) 감지", True),
        ("voice_mod", "🔇 음성 강제 조치", "관리자에 의한 서버 마이크 음소거·헤드셋 차단/해제·강제 이동·연결 끊기 감지", True),
        ("automod_action", "🤖 오토모드 & 레이드 보안 조치", "오토모드 실시간 차단·규칙 변경 및 레이드 초대/DM 일시중지 조치 감지", True),
    ],
    "channels": [
        ("channel_create", "➕ 채널 생성", "텍스트·음성·공지·포럼·미디어·스테이지 채널 생성 감지", True),
        ("channel_delete", "➖ 채널 삭제", "채널 영구 삭제 및 유형·이름 기록 감지", True),
        ("channel_update", "✏️ 채널 설정/권한/태그/상태 변경", "이름, 주제, 슬로우모드, 권한 덮어쓰기, 포럼 태그, 음성 채널 상태 변경 감지", True),
        ("threads", "🧵 스레드 생성/삭제/상태", "공개·비공개·포럼 스레드 생성, 삭제, 잠금/보관 상태 감지", True),
        ("invites_webhooks", "🔗 초대 링크 & 웹훅", "초대 코드 생성/만료 및 채널 웹훅 생성/수정/삭제 감지", True),
    ],
    "messages": [
        ("message_delete", "🗑️ 메시지 삭제 (캐시/비캐시)", "삭제된 메시지 원문, 첨부파일 및 오래된 메시지 삭제 감지", True),
        ("message_edit", "✏️ 메시지 수정", "메시지 수정 전·후 원문 비교 및 첨부파일 변동 감지", True),
        ("bulk_delete", "🧹 메시지 대량 삭제", "청소 명령어 등으로 한 번에 삭제된 메시지 수량 감지", True),
        ("message_pin", "📌 메시지 고정 / 해제", "채널 내 중요 메시지 고정(Pin) 및 고정 해제 감지", True),
        ("message_poll", "📊 투표(Poll) 생성 / 마감", "디스코드 공식 투표(Poll) 생성, 선택지 및 투표 종료 결과 감지", True),
    ],
    "members": [
        ("member_join", "📥 멤버 입장 (신규 계정 배지)", "서버 입장, 계정 생성일, 7일 미만 신규 계정 경고 감지", True),
        ("member_leave", "📤 멤버 퇴장 (체류 기간/역할)", "서버 퇴장, 체류 기간 및 보유했던 역할 목록 기록", True),
        ("member_ban", "🔨 멤버 차단 / 차단 해제", "서버 영구 차단(Ban) 및 차단 해제(Unban), 실행자·사유 감지", True),
        ("member_roles", "🛡️ 멤버 역할 부여 / 회수", "멤버에게 추가되거나 제거된 역할 실시간 감지", True),
        ("member_avatar", "🖼️ 서버 전용 프로필 변경", "멤버의 서버 전용 아바타 변경 감지", True),
    ],
    "voice": [
        ("voice_join", "🔊 음성 채널 입장", "음성 및 스테이지 채널 입장 감지", True),
        ("voice_leave", "🔇 음성 채널 퇴장 (체류 시간)", "음성 채널 퇴장 및 통화 체류 시간 자동 계산", True),
        ("voice_move", "🔄 음성 채널 이동", "음성 채널 간 이동 전·후 경로 감지", True),
        ("voice_stream", "📺 화면 공유 & 카메라", "방송(Go Live) 화면 공유 및 카메라 비디오 ON/OFF 감지", True),
        ("voice_state", "🎙️ 개인 마이크/헤드셋 상태", "본인 마이크 음소거·헤드셋 끄기 상태 변경 (스팸 방지 기본 OFF)", False),
    ],
    "roles": [
        ("role_create", "➕ 역할 생성", "신규 역할 생성 및 실행자 감지", True),
        ("role_delete", "➖ 역할 삭제", "기존 역할 삭제 및 실행자 감지", True),
        ("role_update", "✏️ 역할 설정 변경", "역할 이름, 색상, 분리 표시, 멘션 허용, 아이콘 변경 감지", True),
        ("role_permissions", "🔐 역할 권한 변경", "역할에 새로 부여되거나 회수된 세부 권한 한국어 비교", True),
        ("role_position", "↕️ 역할 서열/순서 변경", "역할 목록 드래그 순서 변경 감지 (대량 알림 방지 기본 OFF)", False),
    ],
    "server": [
        ("guild_update", "🏠 서버 기본/보안/알림 설정", "서버 이름, 아이콘, 배너, 보안 수준, 보안 알림 채널, 부스트 레벨 변경 감지", True),
        ("emojis", "🎨 커스텀 이모지 변동", "서버 이모지 추가, 삭제, 이름 변경 감지", True),
        ("stickers_sounds", "🏷️ 스티커 & 사운드보드", "커스텀 스티커 및 사운드보드 추가·삭제·수정 감지", True),
        ("scheduled_events", "📅 서버 일정 이벤트 & 스테이지", "서버 공식 이벤트 및 스테이지 시작·수정·종료 감지", True),
        ("integrations_bots", "🤖 외부 봇·연동 & 온보딩 설정", "신규 봇 초대, 외부 서비스 연동, 서버 온보딩 및 서버 가이드 변경 감지", True),
    ],
}

CHANNEL_TYPE_KR = {
    discord.ChannelType.text: "채팅 채널",
    discord.ChannelType.voice: "음성 채널",
    discord.ChannelType.category: "카테고리",
    discord.ChannelType.news: "공지 채널",
    discord.ChannelType.stage_voice: "스테이지 채널",
    discord.ChannelType.forum: "포럼 채널",
    discord.ChannelType.public_thread: "공개 스레드",
    discord.ChannelType.private_thread: "비공개 스레드",
    discord.ChannelType.news_thread: "공지 스레드",
}
if hasattr(discord.ChannelType, "media"):
    CHANNEL_TYPE_KR[discord.ChannelType.media] = "미디어 채널"

_CHANNEL_TYPE_ID_KR = {
    0: "채팅 채널",
    1: "DM",
    2: "음성 채널",
    3: "그룹 DM",
    4: "카테고리",
    5: "공지 채널",
    10: "공지 스레드",
    11: "공개 스레드",
    12: "비공개 스레드",
    13: "스테이지 채널",
    14: "디렉토리 채널",
    15: "포럼 채널",
    16: "미디어 채널",
}


def format_channel_type_kr(ch_type: Any) -> str:
    """discord.ChannelType 또는 숫자/알 수 없는 채널 유형을 깔끔한 한국어로 변환합니다."""
    try:
        if ch_type in CHANNEL_TYPE_KR:
            return CHANNEL_TYPE_KR[ch_type]
    except TypeError:
        pass
    raw_val = getattr(ch_type, "value", ch_type)
    if isinstance(raw_val, int) and raw_val in _CHANNEL_TYPE_ID_KR:
        return _CHANNEL_TYPE_ID_KR[raw_val]
    raw_name = str(getattr(ch_type, "name", ch_type) or "").replace("ChannelType.", "").strip().lower()
    m_unk = re.fullmatch(r"unknown_(\d+)", raw_name)
    if m_unk:
        code = int(m_unk.group(1))
        return _CHANNEL_TYPE_ID_KR.get(code, f"기타 채널 (유형 #{code})")
    if isinstance(raw_val, int):
        return f"기타 채널 (유형 #{raw_val})"
    return raw_name or "알 수 없는 채널"


def normalize_guild_log_cfg(raw_cfg: dict | None) -> dict:
    """core.normalize_server_log_config를 호출하여 항상 최신 스키마를 보장합니다."""
    return core.normalize_server_log_config(raw_cfg)


def is_category_enabled(guild_cfg: dict, category_key: str) -> bool:
    events = core.as_dict(guild_cfg.get("events"))
    return bool(events.get(category_key, True))


def is_sub_event_enabled(guild_cfg: dict, category_key: str, sub_key: str | None) -> bool:
    if not sub_key:
        return True
    sub_root = core.as_dict(guild_cfg.get("sub_events"))
    cat_subs = core.as_dict(sub_root.get(category_key))
    default_map = core.SERVER_LOG_SUB_EVENTS_DEFAULT.get(category_key, {})
    default_val = default_map.get(sub_key, True)
    return bool(cat_subs.get(sub_key, default_val))


def resolve_category_channel_id(guild_cfg: dict, category_key: str | None = None) -> int | None:
    """카테고리별 개별 지정 채널이 있으면 우선 반환하고, 없으면 기본 channel_id로 폴백합니다."""
    if category_key:
        ch_map = core.as_dict(guild_cfg.get("channels"))
        cat_ch = ch_map.get(category_key)
        if isinstance(cat_ch, int) and cat_ch > 0:
            return cat_ch
    base_ch = guild_cfg.get("channel_id")
    if isinstance(base_ch, int) and base_ch > 0:
        return base_ch
    return None


def has_any_active_log_route(guild_cfg: dict) -> bool:
    """기본 채널 또는 활성 카테고리에 지정된 채널이 최소 1개라도 존재하는지 확인합니다."""
    if not guild_cfg.get("enabled", False):
        return False
    if guild_cfg.get("channel_id"):
        return True
    ch_map = core.as_dict(guild_cfg.get("channels"))
    ev_map = core.as_dict(guild_cfg.get("events"))
    for k in LOG_CATEGORY_KEYS:
        if ev_map.get(k, True) and ch_map.get(k):
            return True
    return False


def _has_log_admin_perm(interaction: discord.Interaction) -> bool:
    if not interaction.guild or not isinstance(interaction.user, discord.Member):
        return False
    if interaction.user.guild_permissions.administrator:
        return True
    bot = getattr(interaction, "client", None)
    if bot and hasattr(bot, "is_bot_owner_id") and bot.is_bot_owner_id(interaction.user.id):
        return True
    owner_ids = set(getattr(bot, "owner_ids", None) or ())
    if getattr(bot, "owner_id", None):
        owner_ids.add(bot.owner_id)
    if getattr(core, "BOT_OWNER_ID", None):
        owner_ids.add(core.BOT_OWNER_ID)
    if interaction.user.id in owner_ids:
        return True
    return False


def _is_strict_server_admin(interaction: discord.Interaction) -> bool:
    """채팅 내역 조회·추출·아카이브 설정 전용 엄격한 서버 관리자 검사 (Administrator 또는 서버 소유자만 허용)."""
    guild = getattr(interaction, "guild", None)
    user = getattr(interaction, "user", None)
    if not guild or not user:
        return False
    owner_id = getattr(guild, "owner_id", None)
    if owner_id and getattr(user, "id", None) == owner_id:
        return True
    perms = getattr(user, "guild_permissions", None)
    return bool(getattr(perms, "administrator", False))


class ServerLogCategoryFocusSelect(discord.ui.Select):
    """통합 보드 또는 7대 개별 카테고리 상세 설정(채널·ON/OFF·세부 항목)으로 전환하는 드롭다운"""
    def __init__(self, parent_view: "ServerLogHubView"):
        self.parent_view = parent_view
        cfg = parent_view.guild_cfg
        events = core.as_dict(cfg.get("events"))
        ch_map = core.as_dict(cfg.get("channels"))
        sub_root = core.as_dict(cfg.get("sub_events"))
        base_ch = cfg.get("channel_id")

        options = [
            discord.SelectOption(
                label="📊 전체 7대 카테고리 통합 현황판 (기본 설정)",
                value="__overview__",
                description="전체 카테고리 요약, 기본 수신 채널 및 일괄 ON/OFF 설정",
                default=(parent_view.selected_category is None),
            )
        ]
        for key, label, desc in LOG_CATEGORY_META:
            is_on = bool(events.get(key, True))
            cat_ch = ch_map.get(key)
            if cat_ch:
                ch_obj = parent_view.guild.get_channel(cat_ch) if parent_view.guild else None
                ch_tag = f"전용 #{core.format_channel_display_name(ch_obj)}" if ch_obj else f"전용 ID:{cat_ch}"
            elif base_ch:
                ch_obj = parent_view.guild.get_channel(base_ch) if parent_view.guild else None
                ch_tag = f"기본 #{core.format_channel_display_name(ch_obj)}" if ch_obj else "기본 채널 공유"
            else:
                ch_tag = "채널 미지정"

            sub_meta = LOG_SUB_EVENTS_META.get(key, [])
            cat_subs = core.as_dict(sub_root.get(key))
            on_cnt = sum(1 for sk, _, _, df in sub_meta if cat_subs.get(sk, df))
            total_cnt = len(sub_meta)

            st_badge = "🟢ON" if is_on else "🔴OFF"
            opt_label = f"{label} [{st_badge} · {on_cnt}/{total_cnt}]"[:100]
            opt_desc = f"[{ch_tag}] {desc}"[:100]
            options.append(
                discord.SelectOption(
                    label=opt_label,
                    value=key,
                    description=opt_desc,
                    default=(parent_view.selected_category == key),
                )
            )
        super().__init__(
            placeholder="🎯 개별 채널·ON/OFF·상세 항목을 설정할 카테고리를 선택하세요...",
            min_values=1,
            max_values=1,
            options=options,
            row=0,
            custom_id="norosi:ServerLogHubView:focus_cat",
        )

    async def callback(self, interaction: discord.Interaction):
        if not _has_log_admin_perm(interaction):
            await core.safe_send_response(interaction, "❌ 서버 관리자(Administrator)만 변경할 수 있습니다.", ephemeral=True)
            return
        await core.safe_defer(interaction, ephemeral=True)
        chosen = self.values[0]
        self.parent_view.selected_category = None if chosen == "__overview__" else chosen
        self.parent_view.rebuild_components()
        await core.safe_edit_response(interaction, embed=self.parent_view.build_embed(), view=self.parent_view)


class ServerLogChannelPicker(discord.ui.ChannelSelect):
    """기본 채널(통합 보드) 또는 선택된 카테고리의 전용 수신 채널을 지정하는 채널 선택기"""
    def __init__(self, parent_view: "ServerLogHubView", category_key: str | None = None):
        self.parent_view = parent_view
        self.category_key = category_key
        if category_key:
            cat_label = LOG_CATEGORY_MAP.get(category_key, (category_key, ""))[0]
            ph = f"📢 [{cat_label}] 전용 수신 채널 선택 (선택 시 해당 카테고리 자동 ON)..."
        else:
            ph = "📢 기본 통합 로그 수신 채널 선택 (개별 채널 미지정 카테고리에 적용)..."
        super().__init__(
            placeholder=ph[:100],
            channel_types=[discord.ChannelType.text, discord.ChannelType.news],
            min_values=1,
            max_values=1,
            row=1,
            custom_id="norosi:ServerLogHubView:channel_picker",
        )

    async def callback(self, interaction: discord.Interaction):
        if not _has_log_admin_perm(interaction):
            await core.safe_send_response(interaction, "❌ 서버 관리자(Administrator)만 변경할 수 있습니다.", ephemeral=True)
            return
        await core.safe_defer(interaction, ephemeral=True)
        picked_ch = self.values[0]
        cat_key = self.category_key

        def _save_picked_channel() -> dict:
            with core._DATA_LOCK:
                data = core.load_data()
                g_key = str(interaction.guild_id)
                logs_root = core.ensure_dict_path(data, "server_logs")
                guild_cfg = normalize_guild_log_cfg(logs_root.get(g_key))
                if cat_key:
                    guild_cfg["channels"][cat_key] = picked_ch.id
                    guild_cfg["events"][cat_key] = True
                    guild_cfg["enabled"] = True
                else:
                    guild_cfg["channel_id"] = picked_ch.id
                    guild_cfg["enabled"] = True
                logs_root[g_key] = guild_cfg
                core.save_data(data)
                return copy.deepcopy(guild_cfg)

        self.parent_view.guild_cfg = await asyncio.to_thread(_save_picked_channel)
        self.parent_view.rebuild_components()
        await core.safe_edit_response(interaction, embed=self.parent_view.build_embed(), view=self.parent_view)
        if self.parent_view.parent_dashboard is not None:
            try:
                await self.parent_view.parent_dashboard.refresh_dashboard_message()
            except Exception:
                pass


def _build_log_excluded_channel_defaults(
    guild: Optional[discord.Guild],
    excluded_ids: set[str],
) -> tuple[list[Any], set[str]]:
    if not guild or not excluded_ids:
        return [], set()

    channel_types = {
        discord.ChannelType.text,
        discord.ChannelType.news,
        discord.ChannelType.voice,
        discord.ChannelType.stage_voice,
        discord.ChannelType.forum,
        discord.ChannelType.category,
    }
    defaults = []
    selectable_ids = set()
    select_default_cls = getattr(discord, "SelectDefaultValue", None)
    select_default_type = getattr(discord, "SelectDefaultValueType", None)
    for channel_id in sorted(excluded_ids):
        if len(defaults) >= 25:
            break
        try:
            parsed_id = int(channel_id)
        except (TypeError, ValueError):
            continue
        channel = guild.get_channel(parsed_id)
        if channel is None or getattr(channel, "type", None) not in channel_types:
            continue
        if select_default_cls is not None and select_default_type is not None and hasattr(select_default_type, "channel"):
            defaults.append(select_default_cls(id=parsed_id, type=select_default_type.channel))
        elif hasattr(discord, "Object"):
            defaults.append(discord.Object(id=parsed_id))
        selectable_ids.add(channel_id)
    return defaults, selectable_ids


class ServerLogExcludedChannelsSelect(discord.ui.ChannelSelect):
    """관리자가 여러 채널을 한 번에 감사 로그 감지 제외 대상으로 설정합니다."""

    def __init__(self, parent_view: "ServerLogHubView"):
        self.parent_view = parent_view
        excluded_ids = {str(channel_id) for channel_id in parent_view.guild_cfg.get("excluded_channel_ids", [])}
        defaults, selectable_ids = _build_log_excluded_channel_defaults(parent_view.guild, excluded_ids)
        self.preserved_ids = excluded_ids - selectable_ids
        count = len(excluded_ids)
        placeholder = (
            f"🚫 제외 채널 선택 ({count}개 제외 중 · 여러 개 선택 가능)"
            if count
            else "🚫 감사 로그 감지에서 제외할 채널 선택 (여러 개 선택 가능)"
        )
        kwargs = {
            "placeholder": placeholder[:100],
            "channel_types": [
                discord.ChannelType.text,
                discord.ChannelType.news,
                discord.ChannelType.voice,
                discord.ChannelType.stage_voice,
                discord.ChannelType.forum,
                discord.ChannelType.category,
            ],
            "min_values": 0,
            "max_values": 25,
            "row": 3,
            "custom_id": "norosi:ServerLogHubView:excluded_channels_select",
        }
        if defaults:
            kwargs["default_values"] = defaults
        try:
            super().__init__(**kwargs)
        except TypeError:
            kwargs.pop("default_values", None)
            super().__init__(**kwargs)

    async def callback(self, interaction: discord.Interaction):
        selected_ids = {
            str(channel.id)
            for channel in (getattr(self, "values", None) or [])
            if getattr(channel, "id", None)
        }

        def _mut(cfg: dict):
            cfg["excluded_channel_ids"] = [
                int(channel_id)
                for channel_id in sorted(
                    self.preserved_ids | selected_ids,
                    key=lambda channel_id: int(channel_id),
                )
            ]

        await self.parent_view._mutate_cfg_and_refresh(interaction, _mut)


class ServerLogCategorySelect(discord.ui.Select):
    """7대 감사 로그 카테고리를 1클릭 멀티 선택으로 즉시 켜고 끄는 드롭다운"""
    def __init__(self, parent_view: "ServerLogHubView"):
        self.parent_view = parent_view
        events = core.as_dict(parent_view.guild_cfg.get("events"))
        ch_map = core.as_dict(parent_view.guild_cfg.get("channels"))
        options = []
        for key, label, desc in LOG_CATEGORY_META:
            is_on = bool(events.get(key, True))
            cat_ch = ch_map.get(key)
            ch_prefix = "[전용채널] " if cat_ch else ""
            options.append(
                discord.SelectOption(
                    label=f"{label} ({'🟢 ON' if is_on else '🔴 OFF'})"[:100],
                    value=key,
                    description=f"{ch_prefix}{desc}"[:100],
                    default=is_on,
                )
            )
        super().__init__(
            placeholder="📋 일괄 ON/OFF 할 로그 카테고리를 선택하세요 (복수 선택 가능)...",
            min_values=0,
            max_values=len(LOG_CATEGORY_META),
            options=options,
            row=2,
            custom_id="norosi:ServerLogHubView:cat_select",
        )

    async def callback(self, interaction: discord.Interaction):
        if not _has_log_admin_perm(interaction):
            await core.safe_send_response(interaction, "❌ 서버 관리자만 변경할 수 있습니다.", ephemeral=True)
            return

        await core.safe_defer(interaction, ephemeral=True)
        selected_set = set(self.values)

        def _update_categories() -> dict:
            with core._DATA_LOCK:
                data = core.load_data()
                g_key = str(interaction.guild_id)
                logs_root = core.ensure_dict_path(data, "server_logs")
                guild_cfg = normalize_guild_log_cfg(logs_root.get(g_key))
                ev_map = core.ensure_dict_path(guild_cfg, "events")
                for key, _, _ in LOG_CATEGORY_META:
                    ev_map[key] = (key in selected_set)
                logs_root[g_key] = guild_cfg
                core.save_data(data)
                return copy.deepcopy(guild_cfg)

        guild_cfg = await asyncio.to_thread(_update_categories)
        self.parent_view.guild_cfg = guild_cfg
        self.parent_view.rebuild_components()
        await core.safe_edit_response(interaction, embed=self.parent_view.build_embed(), view=self.parent_view)


class ServerLogSubEventSelect(discord.ui.Select):
    """특정 카테고리가 ON일 때 활성화되는 세부 감지 항목(Sub-Events) 멀티 선택 드롭다운"""
    def __init__(self, parent_view: "ServerLogHubView", category_key: str):
        self.parent_view = parent_view
        self.category_key = category_key
        cfg = parent_view.guild_cfg
        cat_on = is_category_enabled(cfg, category_key)
        sub_meta = LOG_SUB_EVENTS_META.get(category_key, [])
        sub_root = core.as_dict(cfg.get("sub_events"))
        cat_subs = core.as_dict(sub_root.get(category_key))

        options = []
        for sub_key, sub_label, sub_desc, default_val in sub_meta:
            is_sub_on = bool(cat_subs.get(sub_key, default_val))
            options.append(
                discord.SelectOption(
                    label=f"{sub_label} ({'ON' if is_sub_on else 'OFF'})"[:100],
                    value=sub_key,
                    description=sub_desc[:100],
                    default=is_sub_on,
                )
            )

        cat_title = LOG_CATEGORY_MAP.get(category_key, (category_key, ""))[0]
        if cat_on:
            ph = f"🎛️ [{cat_title}] 감지할 세부 이벤트를 선택하세요 (복수 선택)..."
        else:
            ph = f"🔒 [{cat_title}] 카테고리를 ON으로 켜면 세부 항목을 설정할 수 있습니다."

        super().__init__(
            placeholder=ph[:100],
            min_values=0,
            max_values=max(1, len(options)),
            options=options,
            disabled=(not cat_on),
            row=2,
            custom_id="norosi:ServerLogHubView:sub_select",
        )

    async def callback(self, interaction: discord.Interaction):
        if not _has_log_admin_perm(interaction):
            await core.safe_send_response(interaction, "❌ 서버 관리자만 변경할 수 있습니다.", ephemeral=True)
            return
        await core.safe_defer(interaction, ephemeral=True)
        selected_subs = set(self.values)
        cat_key = self.category_key
        sub_meta = LOG_SUB_EVENTS_META.get(cat_key, [])

        def _save_sub_events() -> dict:
            with core._DATA_LOCK:
                data = core.load_data()
                g_key = str(interaction.guild_id)
                logs_root = core.ensure_dict_path(data, "server_logs")
                guild_cfg = normalize_guild_log_cfg(logs_root.get(g_key))
                cat_subs = core.ensure_dict_path(guild_cfg, "sub_events", cat_key)
                for sk, _, _, _ in sub_meta:
                    cat_subs[sk] = (sk in selected_subs)
                logs_root[g_key] = guild_cfg
                core.save_data(data)
                return copy.deepcopy(guild_cfg)

        self.parent_view.guild_cfg = await asyncio.to_thread(_save_sub_events)
        self.parent_view.rebuild_components()
        await core.safe_edit_response(interaction, embed=self.parent_view.build_embed(), view=self.parent_view)


class ServerLogConfigModal(core.SafeModal, title="⚙️ 서버 7대 카테고리 감사 로그 설정"):
    _modal_intro = '서버 감사 로그로 감지하고 기록할 7대 카테고리 이벤트를 선택합니다.'
    _modal_field_descriptions = {
        'events_group': '활성화할 감사 로그 카테고리를 체크하세요.',
    }
    def __init__(self, parent_view, guild_cfg: dict):
        super().__init__()
        self.parent_view = parent_view
        events = guild_cfg.get("events", {}) if isinstance(guild_cfg, dict) else {}
        self.events_group = discord.ui.CheckboxGroup(
            required=False,
            options=[
                discord.CheckboxGroupOption(label="🛡️ Mod/Admin (경고, 뮤트, 킥, 밴, 닉네임)", value="mod_admin", default=bool(events.get("mod_admin", True))),
                discord.CheckboxGroupOption(label="💬 Messages (삭제, 수정, 대량삭제)", value="messages", default=bool(events.get("messages", True))),
                discord.CheckboxGroupOption(label="👥 Members (입퇴장, 차단, 역할부여/제거)", value="members", default=bool(events.get("members", True))),
                discord.CheckboxGroupOption(label="🔊 Voice (음성 입장, 퇴장, 이동)", value="voice", default=bool(events.get("voice", True))),
                discord.CheckboxGroupOption(label="📢 Channels (채널 생성·삭제·수정)", value="channels", default=bool(events.get("channels", True))),
                discord.CheckboxGroupOption(label="🎭 Roles (역할 생성·삭제·권한 수정)", value="roles", default=bool(events.get("roles", True))),
                discord.CheckboxGroupOption(label="🌐 Server (서버 설정·이모지·초대)", value="server", default=bool(events.get("server", True))),
            ],
        )
        self.add_item(discord.ui.TextDisplay("체크된 카테고리의 서버 감사 로그만 기록됩니다. 원하는 항목을 자유롭게 켜거나 꺼 주세요."))
        self.add_item(discord.ui.Label(
            text="감사 로그 7대 카테고리 활성화 선택",
            component=self.events_group,
        ))

    async def on_submit(self, interaction: discord.Interaction):
        if not _has_log_admin_perm(interaction):
            await core.safe_send_response(interaction, "❌ 서버 관리자(Administrator)만 변경할 수 있습니다.", ephemeral=True)
            return
        await core.safe_defer(interaction, ephemeral=True)
        selected = set(self.events_group.values or [])
        mod_val = "mod_admin" in selected
        msg_val = "messages" in selected
        mem_val = "members" in selected
        voice_val = "voice" in selected
        chan_val = "channels" in selected
        role_val = "roles" in selected
        srv_val = "server" in selected

        def _save_modal_cfg() -> dict:
            with core._DATA_LOCK:
                data = core.load_data()
                g_key = str(interaction.guild_id)
                logs_root = core.ensure_dict_path(data, "server_logs")
                guild_cfg = normalize_guild_log_cfg(logs_root.get(g_key))
                ev_map = core.ensure_dict_path(guild_cfg, "events")
                ev_map["mod_admin"] = mod_val
                ev_map["messages"] = msg_val
                ev_map["members"] = mem_val
                ev_map["voice"] = voice_val
                ev_map["channels"] = chan_val
                ev_map["roles"] = role_val
                ev_map["server"] = srv_val
                logs_root[g_key] = guild_cfg
                core.save_data(data)
                return copy.deepcopy(guild_cfg)

        guild_cfg = await asyncio.to_thread(_save_modal_cfg)
        self.parent_view.guild_cfg = guild_cfg
        self.parent_view.rebuild_components()
        await core.safe_edit_response(interaction, embed=self.parent_view.build_embed(), view=self.parent_view)


class ServerLogHubView(core.SafeView):
    _v2_overflow_menus = (
        {
            'row': 4,
            'groups': (
                ('⚙️ 로그 관리', ('open_modal', 'test_log', 'cat_clear_ch', 'back_overview')),
                ('⚠️ 초기화', ('reset_all',)),
            ),
        },
    )
    _v2_overflow_descriptions = {
        'open_modal': '감사 로그 세부 옵션을 설정합니다.',
        'test_log': '테스트 감사 로그 메시지를 발송합니다.',
        'cat_clear_ch': '카테고리 전용 채널을 기본 채널로 돌립니다.',
        'back_overview': '로그 카테고리 전체 목록으로 돌아갑니다.',
        'reset_all': '모든 감사 로그 설정을 초기화합니다.',
    }
    _v2_collapsible_mode = "all"
    _v2_collapsible_keep_open = 1
    _v2_hero_cta = ("norosi:ServerLogHubView:toggle_master", "norosi:ServerLogHubView:cat_toggle")
    """서버 관리자를 위한 7대 카테고리 감사 로그 통합 & 카테고리별 개별 채널·상세 설정 스튜디오 뷰"""
    def __init__(
        self,
        guild: discord.Guild,
        guild_cfg: dict,
        selected_category: str | None = None,
        parent_dashboard: object | None = None,
    ):
        super().__init__(timeout=600)
        self.guild = guild
        self.guild_cfg = normalize_guild_log_cfg(guild_cfg)
        self.selected_category = selected_category if selected_category in LOG_CATEGORY_MAP else None
        self.parent_dashboard = parent_dashboard
        self.category_select: ServerLogCategorySelect | None = None
        self.excluded_channel_select: ServerLogExcludedChannelsSelect | None = None
        self.rebuild_components()

    def refresh_select_options(self):
        self.rebuild_components()

    def _restore_from_message(self, interaction: discord.Interaction):
        if self.guild is None and interaction.guild is not None:
            self.guild = interaction.guild
        msg = getattr(interaction, "message", None)
        restored_cat: str | None = None
        explicit_overview = False
        if msg:
            for row in getattr(msg, "components", []) or []:
                for comp in getattr(row, "children", []) or []:
                    cid = str(getattr(comp, "custom_id", "") or "")
                    opts = getattr(comp, "options", None) or []
                    if cid.endswith(":focus_cat"):
                        for opt in opts:
                            val = str(getattr(opt, "value", "") or "")
                            if getattr(opt, "default", False):
                                if val == "__overview__":
                                    explicit_overview = True
                                    restored_cat = None
                                    break
                                if val in LOG_CATEGORY_MAP:
                                    restored_cat = val
                                    break
                        if explicit_overview or restored_cat:
                            break
                    elif not explicit_overview and not restored_cat and opts:
                        if cid.endswith(":sub_select") or not cid.endswith(":cat_select"):
                            opt_vals = {str(getattr(o, "value", "") or "") for o in opts}
                            for cat_k, sub_list in LOG_SUB_EVENTS_META.items():
                                sub_keys = {sk for sk, _, _, _ in sub_list}
                                if sub_keys and opt_vals.issubset(sub_keys):
                                    restored_cat = cat_k
                                    break
                if explicit_overview or restored_cat:
                    break
            if not explicit_overview and not restored_cat and getattr(msg, "embeds", None):
                title = getattr(msg.embeds[0], "title", "") or ""
                for cat_k, (cat_lbl, _) in LOG_CATEGORY_MAP.items():
                    if cat_lbl in title:
                        restored_cat = cat_k
                        break
        if explicit_overview:
            self.selected_category = None
        elif restored_cat in LOG_CATEGORY_MAP:
            self.selected_category = restored_cat
        self.rebuild_components()

    def _format_channel_label(self, ch_id: int | None) -> str:
        if not ch_id:
            return "*(미지정)*"
        ch_obj = self.guild.get_channel(ch_id) if self.guild else None
        if ch_obj:
            return f"{ch_obj.mention} (`#{core.format_channel_display_name(ch_obj)}`)"
        return f"<#{ch_id}> (`ID: {ch_id}`)"

    def rebuild_components(self):
        self.clear_items()
        self.guild_cfg = normalize_guild_log_cfg(self.guild_cfg)
        self.excluded_channel_select = None

        # Row 0: 통합 현황판 <-> 7대 카테고리별 상세 설정 전환 드롭다운
        self.add_item(ServerLogCategoryFocusSelect(self))

        if self.selected_category is None:
            # === 통합 현황판 모드 ===
            # Row 1: 기본 로그 채널 선택기
            self.add_item(ServerLogChannelPicker(self, category_key=None))
            # Row 2: 7대 카테고리 일괄 ON/OFF 멀티 선택기
            self.category_select = ServerLogCategorySelect(self)
            self.add_item(self.category_select)

            # Row 3: 여러 감사로그 감지 제외 채널 선택
            self.excluded_channel_select = ServerLogExcludedChannelsSelect(self)
            self.add_item(self.excluded_channel_select)

            # Row 4: 전체 로그 / 상세 설정·테스트·초기화
            is_enabled = bool(self.guild_cfg.get("enabled", False))
            btn_toggle_master = discord.ui.Button(
                label="🔴 끔" if is_enabled else "🟢 켬",
                style=discord.ButtonStyle.danger if is_enabled else discord.ButtonStyle.success,
                row=4,
                custom_id="norosi:ServerLogHubView:toggle_master",
            )
            btn_toggle_master.callback = self._on_toggle_master
            self.add_item(btn_toggle_master)

            # Row 4: 항목 설정 모달 / 테스트 로그 발송 / 전체 초기화
            btn_modal = discord.ui.Button(
                label="⚙️ 설정",
                style=discord.ButtonStyle.secondary,
                row=4,
                custom_id="norosi:ServerLogHubView:open_modal",
            )
            btn_modal.callback = self._on_open_modal
            self.add_item(btn_modal)

            btn_test = discord.ui.Button(
                label="🧪 발송",
                style=discord.ButtonStyle.success,
                row=4,
                custom_id="norosi:ServerLogHubView:test_log",
            )
            btn_test.callback = self._on_send_test_log
            self.add_item(btn_test)

            btn_reset_all = discord.ui.Button(
                label="🔄 초기화",
                style=discord.ButtonStyle.secondary,
                row=4,
                custom_id="norosi:ServerLogHubView:reset_all",
            )
            btn_reset_all.callback = self._on_reset_all_defaults
            self.add_item(btn_reset_all)
        else:
            # === 개별 카테고리 상세 설정 모드 (채널 + ON/OFF + ON시 세부 항목) ===
            cat_key = self.selected_category
            cat_on = is_category_enabled(self.guild_cfg, cat_key)
            cat_ch_id = core.as_dict(self.guild_cfg.get("channels")).get(cat_key)

            # Row 1: 이 카테고리 전용 채널 선택기
            self.add_item(ServerLogChannelPicker(self, category_key=cat_key))
            # Row 2: 이 카테고리 세부 감지 이벤트 멀티 선택기 (ON일 때만 활성)
            self.add_item(ServerLogSubEventSelect(self, category_key=cat_key))

            # Row 3: 카테고리 ON/OFF 토글 / 현재 채널 지정 / 기본 채널 공유 복귀
            btn_cat_toggle = discord.ui.Button(
                label="🟢 로그켜짐" if cat_on else "🔴 로그꺼짐",
                style=discord.ButtonStyle.success if cat_on else discord.ButtonStyle.danger,
                row=3,
                custom_id="norosi:ServerLogHubView:cat_toggle",
            )
            btn_cat_toggle.callback = self._on_toggle_selected_category
            self.add_item(btn_cat_toggle)

            btn_cat_here = discord.ui.Button(
                label="📢 이채널로",
                style=discord.ButtonStyle.primary,
                row=3,
                custom_id="norosi:ServerLogHubView:cat_here",
            )
            btn_cat_here.callback = self._on_set_category_here
            self.add_item(btn_cat_here)

            btn_cat_clear_ch = discord.ui.Button(
                label="🔗 기본채널",
                style=discord.ButtonStyle.secondary,
                disabled=(not cat_ch_id),
                row=3,
                custom_id="norosi:ServerLogHubView:cat_clear_ch",
            )
            btn_cat_clear_ch.callback = self._on_clear_category_channel
            self.add_item(btn_cat_clear_ch)

            # Row 4: 통합 현황판 복귀 / 세부 항목 전체 켜기 / 세부 항목 기본복원 / 이 카테고리 테스트 발송
            btn_back = discord.ui.Button(
                label="목록으로",
                style=discord.ButtonStyle.secondary,
                row=4,
                custom_id="norosi:ServerLogHubView:back_overview",
            )
            btn_back.callback = self._on_back_overview
            self.add_item(btn_back)

            btn_sub_all_on = discord.ui.Button(
                label="전체켜기",
                style=discord.ButtonStyle.success,
                disabled=(not cat_on),
                row=4,
                custom_id="norosi:ServerLogHubView:sub_all_on",
            )
            btn_sub_all_on.callback = self._on_enable_all_sub_events
            self.add_item(btn_sub_all_on)

            btn_sub_default = discord.ui.Button(
                label="기본복원",
                style=discord.ButtonStyle.secondary,
                disabled=(not cat_on),
                row=4,
                custom_id="norosi:ServerLogHubView:sub_default",
            )
            btn_sub_default.callback = self._on_reset_category_sub_events
            self.add_item(btn_sub_default)

            btn_cat_test = discord.ui.Button(
                label="테스트",
                style=discord.ButtonStyle.primary,
                disabled=(not cat_on),
                row=4,
                custom_id="norosi:ServerLogHubView:cat_test",
            )
            btn_cat_test.callback = self._on_send_test_log
            self.add_item(btn_cat_test)

    def build_embed(self) -> discord.Embed:
        self.guild_cfg = normalize_guild_log_cfg(self.guild_cfg)
        enabled = bool(self.guild_cfg.get("enabled", False))
        base_ch_id = self.guild_cfg.get("channel_id")
        base_ch_str = self._format_channel_label(base_ch_id)
        active_route = has_any_active_log_route(self.guild_cfg)
        status_str = "✅ **활성화됨**" if active_route else ("⚠️ **켜짐 (수신 채널을 지정해 주세요)**" if enabled else "❌ **비활성화됨**")
        guild_name = self.guild.name if self.guild else "현재 서버"

        if self.selected_category is None:
            e = core.as_dict(self.guild_cfg.get("events"))
            ch_map = core.as_dict(self.guild_cfg.get("channels"))
            sub_root = core.as_dict(self.guild_cfg.get("sub_events"))

            cat_lines = []
            for key, label, _desc in LOG_CATEGORY_META:
                is_on = bool(e.get(key, True))
                st_badge = "🟢 ON" if is_on else "🔴 OFF"
                cat_ch_id = ch_map.get(key)
                if cat_ch_id:
                    ch_part = f"📢 전용: {self._format_channel_label(cat_ch_id)}"
                elif base_ch_id:
                    ch_part = f"🔗 기본 채널 공유 (<#{base_ch_id}>)"
                else:
                    ch_part = "⚠️ 채널 미지정"

                sub_meta = LOG_SUB_EVENTS_META.get(key, [])
                cat_subs = core.as_dict(sub_root.get(key))
                on_cnt = sum(1 for sk, _, _, df in sub_meta if cat_subs.get(sk, df))
                total_cnt = len(sub_meta)

                cat_lines.append(
                    f"• **{label}:** `{st_badge}` · 세부 `{on_cnt}/{total_cnt}개` ➡️ {ch_part}"
                )

            base_ch_obj = self.guild.get_channel(base_ch_id) if (self.guild and base_ch_id) else None
            if base_ch_obj is not None:
                if _can_use_log_webhook(base_ch_obj, self.guild):
                    delivery_str = "🪝 **전용 웹훅 앱** (`무로시` · 자동 분리 전송)"
                else:
                    delivery_str = "🚫 **웹훅 권한 필요** *(봇 기본 전송 미사용 · 웹훅 관리 권한 부여 시 자동 전송)*"
            else:
                delivery_str = "🪝 **전용 웹훅 앱** (`무로시` · 채널 지정 시 자동 생성)"

            embed = discord.Embed(
                title=f"🛡️ {guild_name} 7대 카테고리 통합 감사 로그 설정",
                description=(
                    f"📢 **기본 통합 로그 채널:** {base_ch_str}\n"
                    f"⚙️ **전체 감사 로그 상태:** {status_str}\n"
                    f"🚫 **감지 제외 채널:** {self._format_excluded_channels()}\n"
                    f"📨 **전송 방식:** {delivery_str}\n\n"
                    "### 📋 카테고리별 채널 · ON/OFF · 상세 설정 현황\n"
                    + "\n".join(cat_lines)
                    + "\n\n💡 카테고리를 선택하면 **전용 수신 채널 분리 · 카테고리 ON/OFF · 세부 감지 이벤트**를 설정할 수 있습니다."
                    + "\n🚫 위 드롭다운에서 제외할 채널을 여러 개 선택하면 해당 채널과 하위 스레드의 감사 로그를 감지하지 않습니다."
                ),
                color=discord.Color.from_rgb(0, 204, 221) if active_route else discord.Color.dark_grey(),
                timestamp=datetime.datetime.now(core.KST),
            )
            embed.set_footer(text="서버 관리자 전용 · 메시지 감사 로그 활성화 시 서버 공지 등을 통해 멤버에게 로그 운영 사실을 고지해 주세요.")
            return embed

        # === 개별 카테고리 상세 설정 임베드 ===
        cat_key = self.selected_category
        cat_label, cat_desc = LOG_CATEGORY_MAP.get(cat_key, (cat_key, ""))
        cat_on = is_category_enabled(self.guild_cfg, cat_key)
        cat_ch_id = core.as_dict(self.guild_cfg.get("channels")).get(cat_key)
        eff_ch_id = resolve_category_channel_id(self.guild_cfg, cat_key)

        if cat_ch_id:
            route_str = f"📢 **전용 채널 사용 중:** {self._format_channel_label(cat_ch_id)}"
        elif base_ch_id:
            route_str = f"🔗 **기본 통합 채널 공유 중:** {self._format_channel_label(base_ch_id)}"
        else:
            route_str = "⚠️ **수신 채널 미지정**"

        eff_ch_obj = self.guild.get_channel(eff_ch_id) if (self.guild and eff_ch_id) else None
        if eff_ch_obj is not None:
            if _can_use_log_webhook(eff_ch_obj, self.guild):
                cat_delivery_str = "🪝 **전용 웹훅 앱** (`무로시` · 자동 분리 전송)"
            else:
                cat_delivery_str = "🚫 **웹훅 권한 필요** *(봇 기본 전송 미사용 · 웹훅 관리 권한 부여 시 자동 전송)*"
        else:
            cat_delivery_str = "🪝 **전용 웹훅 앱** (`무로시` · 채널 지정 시 자동 생성)"

        sub_meta = LOG_SUB_EVENTS_META.get(cat_key, [])
        cat_subs = core.as_dict(core.as_dict(self.guild_cfg.get("sub_events")).get(cat_key))
        sub_lines = []
        for sk, s_label, s_desc, df in sub_meta:
            s_on = bool(cat_subs.get(sk, df))
            s_badge = "🟢 ON" if (cat_on and s_on) else ("⏸️ 대기(ON)" if s_on else "🔴 OFF")
            sub_lines.append(f"• **{s_label}:** `{s_badge}` — *{s_desc}*")

        embed = discord.Embed(
            title=f"🎛️ [{cat_label}] 카테고리 채널 & 상세 설정",
            description=(
                f"📌 **카테고리 설명:** {cat_desc}\n"
                f"⚙️ **카테고리 감지 상태:** {'🟢 **ON (감지 활성)**' if cat_on else '🔴 **OFF (감지 비활성)**'}\n"
                f"📡 **로그 수신 채널:** {route_str}\n"
                f"📨 **전송 방식:** {cat_delivery_str}\n\n"
                f"### 🔍 [{cat_label}] 세부 감지 항목 설정\n"
                + "\n".join(sub_lines)
            ),
            color=discord.Color.from_rgb(46, 204, 113) if (cat_on and eff_ch_id and enabled) else discord.Color.orange(),
            timestamp=datetime.datetime.now(core.KST),
        )
        embed.set_footer(text=f"{guild_name} · 메시지 감사 로그 활성화 시 멤버에게 로그 운영 사실을 고지해 주세요.")
        return embed

    def _format_excluded_channels(self) -> str:
        excluded_ids = self.guild_cfg.get("excluded_channel_ids", [])
        if not excluded_ids:
            return "*(없음)*"
        channels = [self._format_channel_label(channel_id) for channel_id in excluded_ids[:8]]
        if len(excluded_ids) > 8:
            channels.append(f"외 {len(excluded_ids) - 8}개")
        return ", ".join(channels)

    async def _mutate_cfg_and_refresh(self, interaction: discord.Interaction, mutator_fn):
        if not _has_log_admin_perm(interaction):
            await core.safe_send_response(interaction, "❌ 서버 관리자(Administrator)만 변경할 수 있습니다.", ephemeral=True)
            return
        await core.safe_defer(interaction, ephemeral=True)

        def _apply() -> dict:
            with core._DATA_LOCK:
                data = core.load_data()
                g_key = str(interaction.guild_id)
                logs_root = core.ensure_dict_path(data, "server_logs")
                guild_cfg = normalize_guild_log_cfg(logs_root.get(g_key))
                mutator_fn(guild_cfg)
                logs_root[g_key] = guild_cfg
                core.save_data(data)
                return copy.deepcopy(guild_cfg)

        self.guild_cfg = await asyncio.to_thread(_apply)
        self.rebuild_components()
        await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)
        if self.parent_dashboard is not None:
            try:
                await self.parent_dashboard.refresh_dashboard_message()
            except Exception:
                pass

    async def _on_toggle_master(self, interaction: discord.Interaction):
        def _mut(cfg: dict):
            new_state = not bool(cfg.get("enabled", False))
            cfg["enabled"] = new_state
            if new_state and not cfg.get("channel_id") and not any(core.as_dict(cfg.get("channels")).values()):
                if isinstance(interaction.channel, (discord.TextChannel, discord.VoiceChannel)):
                    cfg["channel_id"] = interaction.channel_id
        await self._mutate_cfg_and_refresh(interaction, _mut)

    async def _on_open_modal(self, interaction: discord.Interaction):
        if not _has_log_admin_perm(interaction):
            await core.safe_send_response(interaction, "❌ 서버 관리자만 변경할 수 있습니다.", ephemeral=True)
            return
        await core.safe_send_modal(interaction, ServerLogConfigModal(self, self.guild_cfg))

    async def _on_reset_all_defaults(self, interaction: discord.Interaction):
        def _mut(cfg: dict):
            cfg["events"] = {k: True for k in LOG_CATEGORY_KEYS}
            cfg["channels"] = {k: None for k in LOG_CATEGORY_KEYS}
            cfg["sub_events"] = copy.deepcopy(core.SERVER_LOG_SUB_EVENTS_DEFAULT)
            cfg["excluded_channel_ids"] = []
        await self._mutate_cfg_and_refresh(interaction, _mut)

    async def _on_toggle_selected_category(self, interaction: discord.Interaction):
        cat_key = self.selected_category
        if not cat_key:
            return
        def _mut(cfg: dict):
            cur_val = bool(cfg["events"].get(cat_key, True))
            cfg["events"][cat_key] = not cur_val
            if not cur_val:
                cfg["enabled"] = True
        await self._mutate_cfg_and_refresh(interaction, _mut)

    async def _on_set_category_here(self, interaction: discord.Interaction):
        cat_key = self.selected_category
        if not cat_key:
            return
        ch_id = interaction.channel_id
        def _mut(cfg: dict):
            cfg["channels"][cat_key] = ch_id
            cfg["events"][cat_key] = True
            cfg["enabled"] = True
        await self._mutate_cfg_and_refresh(interaction, _mut)

    async def _on_clear_category_channel(self, interaction: discord.Interaction):
        cat_key = self.selected_category
        if not cat_key:
            return
        def _mut(cfg: dict):
            cfg["channels"][cat_key] = None
        await self._mutate_cfg_and_refresh(interaction, _mut)

    async def _on_back_overview(self, interaction: discord.Interaction):
        if not _has_log_admin_perm(interaction):
            await core.safe_send_response(interaction, "❌ 서버 관리자만 조작할 수 있습니다.", ephemeral=True)
            return
        await core.safe_defer(interaction, ephemeral=True)
        self.selected_category = None
        self.rebuild_components()
        await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)

    async def _on_enable_all_sub_events(self, interaction: discord.Interaction):
        cat_key = self.selected_category
        if not cat_key:
            return
        def _mut(cfg: dict):
            for sk, _, _, _ in LOG_SUB_EVENTS_META.get(cat_key, []):
                cfg["sub_events"][cat_key][sk] = True
        await self._mutate_cfg_and_refresh(interaction, _mut)

    async def _on_reset_category_sub_events(self, interaction: discord.Interaction):
        cat_key = self.selected_category
        if not cat_key:
            return
        def _mut(cfg: dict):
            cfg["sub_events"][cat_key] = copy.deepcopy(core.SERVER_LOG_SUB_EVENTS_DEFAULT.get(cat_key, {}))
        await self._mutate_cfg_and_refresh(interaction, _mut)

    async def _on_send_test_log(self, interaction: discord.Interaction):
        if not _has_log_admin_perm(interaction):
            await core.safe_send_response(interaction, "❌ 서버 관리자만 테스트 로그를 발송할 수 있습니다.", ephemeral=True)
            return
        await core.safe_defer(interaction, ephemeral=True)
        cat_key = self.selected_category or "mod_admin"
        cat_label, cat_desc = LOG_CATEGORY_MAP.get(cat_key, ("🛡️ Mod/Admin", "감사 로그 테스트"))
        target_ch_id = resolve_category_channel_id(self.guild_cfg, cat_key)
        if not target_ch_id or not self.guild:
            await core.safe_send_response(
                interaction,
                "⚠️ 테스트 로그를 보낼 수신 채널이 지정되지 않았습니다. 먼저 상단 채널 선택기 또는 `[📢 현재 채널로 지정]` 버튼으로 채널을 지정해 주세요.",
                ephemeral=True,
            )
            return
        target_ch = self.guild.get_channel(target_ch_id)
        if not target_ch:
            await core.safe_send_response(
                interaction,
                f"⚠️ 지정된 채널(<#{target_ch_id}>)을 찾을 수 없습니다. 채널을 다시 선택해 주세요.",
                ephemeral=True,
            )
            return

        dispatcher = _ServerLogChannelDispatcher(
            target_ch,
            guild=self.guild,
            category_key=cat_key,
            bot=getattr(interaction, "client", None),
            emit_perm_notice=False,
        )
        sample_embed = discord.Embed(
            title=f"🧪 [{cat_label}] 서버 로그 수신 테스트",
            description=(
                f"👮 **실행 관리자:** {interaction.user.mention} (`{interaction.user.display_name}` / **ID: `{interaction.user.id}`**)\n"
                f"📂 **테스트 카테고리:** **{cat_label}** ({cat_desc})\n"
                f"📡 **수신 채널:** {target_ch.mention} (`#{core.format_channel_display_name(target_ch)}`)"
            ),
            color=discord.Color.from_rgb(0, 204, 221),
            timestamp=datetime.datetime.now(core.KST),
        )
        try:
            await dispatcher.send(embed=sample_embed)
            if dispatcher.last_delivery_mode == "webhook":
                done_msg = f"✅ {target_ch.mention} 채널로 **[{cat_label}]** 테스트 감사 로그를 전용 웹훅 앱 **무로시** 명의로 정상 발송했습니다!"
            else:
                done_msg = (
                    f"❌ {target_ch.mention} 채널에서 전용 웹훅 앱 **무로시** 명의로 감사 로그를 발송할 수 없습니다.\n"
                    "• 감사 로그는 봇 기본 계정으로 대체 전송하지 않습니다.\n"
                    "• 이 채널(또는 서버 역할)에서 봇에 **웹훅 관리** (`Manage Webhooks`) 권한을 부여한 뒤 다시 테스트해 주세요."
                )
            await core.safe_send_response(
                interaction,
                done_msg,
                ephemeral=True,
            )
        except discord.Forbidden:
            await core.safe_send_response(
                interaction,
                f"❌ {target_ch.mention} 채널에 메시지/임베드 전송 권한이 없습니다. 봇 권한을 확인해 주세요.",
                ephemeral=True,
            )
        except Exception as e:
            await core.safe_send_response(
                interaction,
                core.format_user_error(e, action="테스트 로그 발송"),
                ephemeral=True,
            )


# Discord API AuditLogEvent 숫자 ID -> 표준 액션 키 매핑 (discord.py 미등록 신규 코드 unknown_<N> 대응)
AUDIT_LOG_ACTION_ID_TO_NAME: dict[int, str] = {
    1: "guild_update",
    10: "channel_create",
    11: "channel_update",
    12: "channel_delete",
    13: "overwrite_create",
    14: "overwrite_update",
    15: "overwrite_delete",
    20: "kick",
    21: "member_prune",
    22: "ban",
    23: "unban",
    24: "member_update",
    25: "member_role_update",
    26: "member_move",
    27: "member_disconnect",
    28: "bot_add",
    30: "role_create",
    31: "role_update",
    32: "role_delete",
    40: "invite_create",
    41: "invite_update",
    42: "invite_delete",
    50: "webhook_create",
    51: "webhook_update",
    52: "webhook_delete",
    60: "emoji_create",
    61: "emoji_update",
    62: "emoji_delete",
    72: "message_delete",
    73: "message_bulk_delete",
    74: "message_pin",
    75: "message_unpin",
    80: "integration_create",
    81: "integration_update",
    82: "integration_delete",
    83: "stage_instance_create",
    84: "stage_instance_update",
    85: "stage_instance_delete",
    90: "sticker_create",
    91: "sticker_update",
    92: "sticker_delete",
    100: "scheduled_event_create",
    101: "scheduled_event_update",
    102: "scheduled_event_delete",
    110: "thread_create",
    111: "thread_update",
    112: "thread_delete",
    121: "app_command_permission_update",
    130: "soundboard_sound_create",
    131: "soundboard_sound_update",
    132: "soundboard_sound_delete",
    140: "automod_rule_create",
    141: "automod_rule_update",
    142: "automod_rule_delete",
    143: "automod_block_message",
    144: "automod_flag_message",
    145: "automod_timeout_member",
    146: "automod_quarantine_user",
    150: "creator_monetization_request_created",
    151: "creator_monetization_terms_accepted",
    163: "onboarding_prompt_create",
    164: "onboarding_prompt_update",
    165: "onboarding_prompt_delete",
    166: "onboarding_create",
    167: "onboarding_update",
    171: "guild_home_feature_item",
    172: "guild_home_remove_item",
    180: "harmful_links_blocked_message",
    190: "home_settings_create",
    191: "home_settings_update",
    192: "voice_channel_status_create",
    193: "voice_channel_status_delete",
    194: "clyde_ai_profile_update",
    200: "guild_scheduled_event_exception_create",
    201: "guild_scheduled_event_exception_update",
    202: "guild_scheduled_event_exception_delete",
    210: "guild_member_verification_update",
    211: "guild_profile_update",
    212: "guild_migrate_pin_permission",
    213: "guild_migrate_bypass_slowmode_permission",
}

# 라이브러리 버전/API 명칭 차이를 표준 키로 통일하기 위한 별칭 테이블
_AUDIT_LOG_ACTION_ALIASES: dict[str, str] = {
    "channel_overwrite_create": "overwrite_create",
    "channel_overwrite_update": "overwrite_update",
    "channel_overwrite_delete": "overwrite_delete",
    "member_kick": "kick",
    "member_ban_add": "ban",
    "member_ban_remove": "unban",
    "guild_scheduled_event_create": "scheduled_event_create",
    "guild_scheduled_event_update": "scheduled_event_update",
    "guild_scheduled_event_delete": "scheduled_event_delete",
    "application_command_permission_update": "app_command_permission_update",
    "guild_soundboard_sound_create": "soundboard_sound_create",
    "guild_soundboard_sound_update": "soundboard_sound_update",
    "guild_soundboard_sound_delete": "soundboard_sound_delete",
    "auto_moderation_rule_create": "automod_rule_create",
    "auto_moderation_rule_update": "automod_rule_update",
    "auto_moderation_rule_delete": "automod_rule_delete",
    "auto_moderation_block_message": "automod_block_message",
    "auto_moderation_flag_to_channel": "automod_flag_message",
    "auto_moderation_user_communication_disabled": "automod_timeout_member",
    "auto_moderation_quarantine_user": "automod_quarantine_user",
    "guild_onboarding_prompt_create": "onboarding_prompt_create",
    "guild_onboarding_prompt_update": "onboarding_prompt_update",
    "guild_onboarding_prompt_delete": "onboarding_prompt_delete",
    "guild_onboarding_question_create": "onboarding_prompt_create",
    "guild_onboarding_question_update": "onboarding_prompt_update",
    "guild_onboarding_question_delete": "onboarding_prompt_delete",
    "guild_onboarding_create": "onboarding_create",
    "guild_onboarding_update": "onboarding_update",
    "guild_home_settings_create": "home_settings_create",
    "guild_home_settings_update": "home_settings_update",
    "voice_channel_status_update": "voice_channel_status_create",
    "scheduled_event_exception_create": "guild_scheduled_event_exception_create",
    "scheduled_event_exception_update": "guild_scheduled_event_exception_update",
    "scheduled_event_exception_delete": "guild_scheduled_event_exception_delete",
    "member_verification_update": "guild_member_verification_update",
}

AUDIT_LOG_ACTION_KOREAN = {
    "guild_update": "서버 설정 변경",
    "channel_create": "채널 생성",
    "channel_update": "채널 설정 변경",
    "channel_delete": "채널 삭제",
    "overwrite_create": "채널 권한 덮어쓰기 생성",
    "overwrite_update": "채널 권한 덮어쓰기 수정",
    "overwrite_delete": "채널 권한 덮어쓰기 삭제",
    "kick": "유저 추방",
    "member_prune": "멤버 정원 정리",
    "ban": "유저 차단",
    "unban": "유저 차단 해제",
    "member_update": "멤버 정보 변경",
    "member_role_update": "멤버 역할 변경",
    "member_move": "음성 채널 이동",
    "member_disconnect": "음성 연결 끊기",
    "bot_add": "봇 서버 추가",
    "role_create": "역할 생성",
    "role_update": "역할 설정 변경",
    "role_delete": "역할 삭제",
    "invite_create": "초대 링크 생성",
    "invite_update": "초대 링크 수정",
    "invite_delete": "초대 링크 삭제",
    "webhook_create": "웹훅 생성",
    "webhook_update": "웹훅 수정",
    "webhook_delete": "웹훅 삭제",
    "emoji_create": "이모지 추가",
    "emoji_update": "이모지 수정",
    "emoji_delete": "이모지 삭제",
    "message_delete": "메시지 삭제",
    "message_bulk_delete": "메시지 대량 삭제",
    "message_pin": "메시지 고정",
    "message_unpin": "메시지 고정 해제",
    "integration_create": "통합(연동) 추가",
    "integration_update": "통합(연동) 수정",
    "integration_delete": "통합(연동) 삭제",
    "stage_instance_create": "스테이지 생성",
    "stage_instance_update": "스테이지 수정",
    "stage_instance_delete": "스테이지 삭제",
    "sticker_create": "스티커 추가",
    "sticker_update": "스티커 수정",
    "sticker_delete": "스티커 삭제",
    "scheduled_event_create": "이벤트 생성",
    "scheduled_event_update": "이벤트 수정",
    "scheduled_event_delete": "이벤트 삭제",
    "thread_create": "스레드 생성",
    "thread_update": "스레드 수정",
    "thread_delete": "스레드 삭제",
    "app_command_permission_update": "명령어 권한 변경",
    "automod_rule_create": "오토모드 규칙 생성",
    "automod_rule_update": "오토모드 규칙 수정",
    "automod_rule_delete": "오토모드 규칙 삭제",
    "automod_block_message": "오토모드 메시지 차단",
    "automod_flag_message": "오토모드 메시지 플래그",
    "automod_timeout_member": "오토모드 유저 타임아웃",
    "automod_quarantine_user": "오토모드 유저 격리",
    "soundboard_sound_create": "사운드보드 사운드 추가",
    "soundboard_sound_update": "사운드보드 사운드 수정",
    "soundboard_sound_delete": "사운드보드 사운드 삭제",
    "voice_channel_status_create": "음성 채널 상태 설정",
    "voice_channel_status_update": "음성 채널 상태 변경",
    "voice_channel_status_delete": "음성 채널 상태 삭제",
    "hang_status_create": "음성 채널 활동 상태 설정",
    "hang_status_delete": "음성 채널 활동 상태 해제",
    "onboarding_prompt_create": "온보딩 질문 생성",
    "onboarding_prompt_update": "온보딩 질문 수정",
    "onboarding_prompt_delete": "온보딩 질문 삭제",
    "onboarding_create": "서버 온보딩 생성",
    "onboarding_update": "서버 온보딩 설정 변경",
    "guild_home_feature_item": "서버 홈 항목 추천(고정)",
    "guild_home_remove_item": "서버 홈 항목 추천 해제",
    "harmful_links_blocked_message": "유해 링크 자동 차단",
    "home_settings_create": "서버 가이드(홈) 생성",
    "home_settings_update": "서버 가이드(홈) 설정 변경",
    "clyde_ai_profile_update": "Clyde AI 프로필 설정 변경",
    "guild_scheduled_event_exception_create": "반복 이벤트 일정 예외 생성",
    "guild_scheduled_event_exception_update": "반복 이벤트 일정 예외 수정",
    "guild_scheduled_event_exception_delete": "반복 이벤트 일정 예외 삭제",
    "guild_member_verification_update": "멤버 가입 심사(인증) 설정 변경",
    "guild_profile_update": "서버 프로필(태그/배지) 변경",
    "guild_migrate_pin_permission": "메시지 고정 권한 자동 마이그레이션",
    "guild_migrate_bypass_slowmode_permission": "슬로우 모드 무시 권한 자동 마이그레이션",
    "guild_incident_action_update": "서버 보안 조치(레이드 방어/초대·DM 제한) 변경",
    "creator_monetization_request_created": "크리에이터 수익화 신청 생성",
    "creator_monetization_terms_accepted": "크리에이터 수익화 약관 동의",
    "role_subscription_template_create": "역할 구독 템플릿 생성",
    "role_subscription_template_update": "역할 구독 템플릿 수정",
}


def resolve_audit_log_action_key(action: Any) -> tuple[str, Optional[int]]:
    """AuditLogAction(또는 discord.py unknown_<N> / 숫자 코드)을 표준 snake_case 키와 숫자 ID로 정규화합니다."""
    action_id: Optional[int] = None
    if isinstance(action, int) and not isinstance(action, bool):
        action_id = int(action)
    else:
        raw_val = getattr(action, "value", None)
        if isinstance(raw_val, int) and not isinstance(raw_val, bool):
            action_id = int(raw_val)

    raw_name = getattr(action, "name", None)
    if not isinstance(raw_name, str) or not raw_name:
        raw_name = str(action or "")
    cleaned = raw_name.replace("AuditLogAction.", "").strip().lower()

    if action_id is None:
        m_unk = re.fullmatch(r"unknown_(\d+)", cleaned)
        if m_unk:
            action_id = int(m_unk.group(1))
        elif cleaned.isdigit():
            action_id = int(cleaned)

    if action_id is not None and action_id in AUDIT_LOG_ACTION_ID_TO_NAME:
        return AUDIT_LOG_ACTION_ID_TO_NAME[action_id], action_id

    canonical = _AUDIT_LOG_ACTION_ALIASES.get(cleaned, cleaned)
    return canonical, action_id


def format_audit_log_action_kr(action: Any) -> str:
    """감사 로그 액션을 읽기 쉬운 한국어 제목으로 변환합니다 (미등록 신규 코드도 깔끔하게 표시)."""
    key, action_id = resolve_audit_log_action_key(action)
    if key in AUDIT_LOG_ACTION_KOREAN:
        return AUDIT_LOG_ACTION_KOREAN[key]
    if action_id is not None:
        return f"기타 서버 감사 이벤트 (코드 #{action_id})"
    if not key or key == "none":
        return "기타 서버 감사 이벤트"
    if key.startswith("unknown_"):
        suffix = key.split("_", 1)[1]
        return f"기타 서버 감사 이벤트 (코드 #{suffix})"
    return key.replace("_", " ")


PERM_KR_MAP = {
    "administrator": "관리자",
    "manage_guild": "서버 관리",
    "manage_roles": "역할 관리",
    "manage_channels": "채널 관리",
    "kick_members": "멤버 추방",
    "ban_members": "멤버 차단",
    "create_instant_invite": "초대 링크 생성",
    "change_nickname": "별명 변경",
    "manage_nicknames": "별명 관리",
    "manage_emojis": "이모지 관리",
    "manage_emojis_and_stickers": "이모지/스티커 관리",
    "manage_expressions": "표현(이모지/스티커/사운드보드) 관리",
    "manage_guild_expressions": "표현(이모지/스티커/사운드보드) 관리",
    "create_expressions": "표현(이모지/스티커/사운드보드) 만들기",
    "create_guild_expressions": "표현(이모지/스티커/사운드보드) 만들기",
    "manage_webhooks": "웹훅 관리",
    "view_audit_log": "감사 로그 보기",
    "view_channel": "채널 보기",
    "view_guild_insights": "서버 인사이트 보기",
    "view_creator_monetization_analytics": "크리에이터 수익화 분석 보기",
    "send_messages": "메시지 보내기",
    "send_messages_in_threads": "스레드에서 메시지 보내기",
    "create_public_threads": "공개 스레드 만들기",
    "create_private_threads": "비공개 스레드 만들기",
    "embed_links": "링크 첨부",
    "attach_files": "파일 첨부",
    "add_reactions": "반응 추가",
    "use_external_emojis": "외부 이모지 사용",
    "external_emojis": "외부 이모지 사용",
    "use_external_stickers": "외부 스티커 사용",
    "external_stickers": "외부 스티커 사용",
    "use_external_apps": "외부 앱 사용",
    "mention_everyone": "@everyone, @here 멘션",
    "manage_messages": "메시지 관리",
    "pin_messages": "메시지 고정",
    "bypass_slowmode": "슬로우 모드 무시",
    "manage_threads": "스레드 관리",
    "read_message_history": "메시지 기록 보기",
    "send_tts_messages": "TTS 메시지 전송",
    "use_application_commands": "명령어(슬래시) 사용",
    "send_polls": "투표(Poll) 만들기",
    "connect": "음성 연결",
    "speak": "음성 발언",
    "mute_members": "멤버 음소거",
    "deafen_members": "멤버 헤드셋 음소거",
    "move_members": "멤버 이동",
    "use_voice_activation": "음성 감지 사용",
    "priority_speaker": "우선 발언권",
    "stream": "화면 공유",
    "request_to_speak": "발언 요청",
    "use_embedded_activities": "음성 활동(Activity) 사용",
    "set_voice_channel_status": "음성 채널 상태 설정",
    "manage_events": "이벤트 관리",
    "create_events": "이벤트 만들기",
    "moderate_members": "멤버 타임아웃(활동 제한)",
    "send_voice_messages": "음성 메시지 전송",
    "use_soundboard": "사운드보드 사용",
    "use_external_sounds": "외부 사운드 사용",
    "use_clyde_ai": "Clyde AI 사용",
}

VERIFICATION_LEVEL_KR = {
    discord.VerificationLevel.none: "없음 (제한 없음)",
    discord.VerificationLevel.low: "낮음 (이메일 인증 필수)",
    discord.VerificationLevel.medium: "중간 (가입 5분 경과)",
    discord.VerificationLevel.high: "높음 (서버 체류 10분 경과)",
    discord.VerificationLevel.highest: "최고 (전화번호 인증 필수)",
}

NOTIFICATION_LEVEL_KR = {
    discord.NotificationLevel.all_messages: "모든 메시지",
    discord.NotificationLevel.only_mentions: "@mentions만",
}

CONTENT_FILTER_KR = {
    discord.ContentFilter.disabled: "비활성화 (스캔 안 함)",
    discord.ContentFilter.no_role: "역할 없는 멤버만 스캔",
    discord.ContentFilter.all_members: "모든 멤버 스캔 (권장)",
}

ATTR_KR_MAP = {
    "name": "이름",
    "title": "제목",
    "topic": "채널 주제",
    "rate_limit_per_user": "슬로우 모드",
    "slowmode_delay": "슬로우 모드",
    "default_thread_rate_limit_per_user": "게시글 기본 슬로우 모드",
    "nsfw": "연령 제한(NSFW)",
    "bitrate": "음성 비트레이트",
    "user_limit": "음성 인원 제한",
    "rtc_region": "음성 서버 지역",
    "video_quality_mode": "비디오 화질 모드",
    "position": "정렬 위치",
    "parent_id": "상위 카테고리",
    "category": "상위 카테고리",
    "color": "역할 색상",
    "colour": "역할 색상",
    "colors": "역할 스타일 색상",
    "primary_color": "역할 주 색상",
    "secondary_color": "역할 보조 색상",
    "tertiary_color": "역할 3차 색상",
    "hoist": "역할 멤버 분리 표시",
    "mentionable": "역할 멘션 허용",
    "permissions": "역할 권한",
    "unicode_emoji": "역할 이모지",
    "display_icon": "역할 아이콘",
    "icon": "아이콘",
    "icon_hash": "아이콘",
    "banner": "배너",
    "banner_hash": "배너",
    "custom_banner_hash": "프로필 커스텀 배너",
    "splash": "초대 배경",
    "splash_hash": "초대 배경",
    "discovery_splash": "발견 배경",
    "discovery_splash_hash": "발견 배경",
    "avatar": "아바타",
    "avatar_hash": "아바타",
    "image": "이미지",
    "image_hash": "이미지",
    "description": "설명",
    "preferred_locale": "기본 언어",
    "verification_level": "보안/인증 수준",
    "explicit_content_filter": "유해 콘텐츠 필터",
    "default_notifications": "기본 알림 설정",
    "afk_timeout": "잠수(AFK) 시간",
    "afk_channel": "잠수(AFK) 채널",
    "afk_channel_id": "잠수(AFK) 채널",
    "system_channel": "시스템 채널",
    "system_channel_id": "시스템 채널",
    "system_channel_flags": "시스템 채널 알림 옵션",
    "rules_channel": "규칙 채널",
    "rules_channel_id": "규칙 채널",
    "public_updates_channel": "업데이트 채널",
    "public_updates_channel_id": "업데이트 채널",
    "safety_alerts_channel": "보안 알림 채널",
    "safety_alerts_channel_id": "보안 알림 채널",
    "widget_enabled": "서버 위젯 활성화",
    "widget_channel": "서버 위젯 채널",
    "widget_channel_id": "서버 위젯 채널",
    "premium_progress_bar_enabled": "부스트 진행 바 표시",
    "owner": "서버 소유자",
    "owner_id": "서버 소유자",
    "features": "서버 기능 플래그",
    "mfa_level": "2단계 인증(MFA) 요구",
    "nick": "별명(닉네임)",
    "mute": "서버 음소거",
    "deaf": "서버 헤드셋 음소거",
    "suppress": "스테이지 발언 제한",
    "timed_out_until": "타임아웃(활동 제한)",
    "communication_disabled_until": "타임아웃(활동 제한)",
    "invites_disabled_until": "초대 일시 중지(레이드 방어)",
    "dms_disabled_until": "DM 일시 중지(레이드 방어)",
    "incidents_data": "서버 보안 조치(레이드 방어)",
    "raid_alerts_disabled": "레이드 경고 알림 비활성화",
    "roles": "역할 목록",
    "type": "유형",
    "flags": "플래그",
    "vanity_url_code": "커스텀 초대 코드(Vanity)",
    "archived": "보관 상태",
    "locked": "잠금 상태",
    "invitable": "초대 가능 여부",
    "auto_archive_duration": "자동 보관 시간",
    "available_tags": "포럼/미디어 태그 목록",
    "default_reaction_emoji": "기본 반응 이모지",
    "default_sort_order": "기본 정렬 순서",
    "default_forum_layout": "포럼 기본 레이아웃",
    "status": "상태 메시지",
    "volume": "사운드 볼륨",
    "sound_id": "사운드 ID",
    "emoji_name": "이모지",
    "emoji_id": "커스텀 이모지 ID",
    "tags": "관련 이모지/태그",
    "format_type": "파일 형식",
    "prompts": "온보딩 질문 목록",
    "options": "선택지 목록",
    "single_select": "단일 선택 여부",
    "required": "필수 응답 여부",
    "in_onboarding": "온보딩 표시 여부",
    "mode": "동작 모드",
    "default_channel_ids": "온보딩 기본 채널",
    "welcome_message": "서버 가이드 환영 메시지",
    "new_member_actions": "신규 멤버 안내 작업",
    "resource_channels": "리소스 채널",
    "enabled": "활성화 상태",
    "allow": "허용된 권한",
    "deny": "거부된 권한",
    "event_type": "감지 이벤트 유형",
    "trigger_type": "감지 트리거 유형",
    "trigger_metadata": "오토모드 감지 설정",
    "actions": "적용 조치 목록",
    "exempt_roles": "예외 역할",
    "exempt_channels": "예외 채널",
    "channel_id": "대상 채널",
    "channel": "대상 채널",
    "code": "초대 코드",
    "max_uses": "최대 사용 횟수",
    "max_age": "만료 시간",
    "temporary": "임시 멤버 여부",
    "uses": "사용 횟수",
    "inviter": "초대자",
    "inviter_id": "초대자",
    "scheduled_start_time": "예정 시작 시각",
    "scheduled_end_time": "예정 종료 시각",
    "is_canceled": "일정 취소 여부",
    "recurrence_rule": "반복 일정 규칙",
    "privacy_level": "공개 범위",
    "entity_type": "이벤트 장소 유형",
    "location": "이벤트 장소",
    "form_fields": "가입 심사 질문 항목",
    "manual_approval_enabled": "수동 승인 활성화",
    "version": "양식 버전",
    "tag": "서버 태그",
    "badge": "서버 배지",
    "badge_hash": "서버 배지 이미지",
    "badge_color_primary": "배지 주 색상",
    "badge_color_secondary": "배지 보조 색상",
    "brand_color_primary": "프로필 브랜드 주 색상",
    "brand_color_secondary": "프로필 브랜드 보조 색상",
    "traits": "서버 특성/태그",
    "visibility": "프로필 공개 범위",
    "game_application_ids": "연결된 게임 앱",
    "wildcard_descriptors": "서버 키워드",
    "expire_behavior": "만료 시 동작",
    "expire_grace_period": "만료 유예 기간",
    "enable_emoticons": "이모티콘 동기화",
}

_AUDIT_ENUM_VALUE_KR: dict[str, dict[Any, str]] = {
    "mfa_level": {0: "미요구", 1: "관리자 2단계 인증 필수", "disabled": "미요구", "require_2fa": "관리자 2단계 인증 필수", "none": "미요구", "elevated": "관리자 2단계 인증 필수"},
    "video_quality_mode": {1: "자동", 2: "720p(고화질)", "auto": "자동", "full": "720p(고화질)"},
    "default_sort_order": {0: "최근 활동순", 1: "생성일순", "latest_activity": "최근 활동순", "creation_date": "생성일순"},
    "default_forum_layout": {0: "미설정", 1: "목록 보기", 2: "갤러리 보기", "not_set": "미설정", "list_view": "목록 보기", "gallery_view": "갤러리 보기"},
    "privacy_level": {2: "서버 멤버 전용", "guild_only": "서버 멤버 전용"},
    "entity_type": {1: "스테이지 채널", 2: "음성 채널", 3: "외부 장소/링크", "stage_instance": "스테이지 채널", "voice": "음성 채널", "external": "외부 장소/링크"},
    "trigger_type": {
        1: "금지어 키워드",
        3: "스팸 메시지",
        4: "기본 제공 금지어 프리셋",
        5: "멘션 도배",
        6: "멤버 프로필 키워드",
        "keyword": "금지어 키워드",
        "spam": "스팸 메시지",
        "keyword_preset": "기본 제공 금지어 프리셋",
        "mention_spam": "멘션 도배",
        "member_profile": "멤버 프로필 키워드",
    },
    "event_type": {
        1: "메시지 전송",
        2: "멤버 프로필 변경",
        "message_send": "메시지 전송",
        "member_update": "멤버 프로필 변경",
    },
    "visibility": {
        0: "비공개",
        1: "공개",
        2: "제한 공개",
    },
}

_HEX_COLOR_ATTRS = frozenset({
    "color",
    "colour",
    "primary_color",
    "secondary_color",
    "tertiary_color",
    "brand_color_primary",
    "brand_color_secondary",
    "badge_color_primary",
    "badge_color_secondary",
})


def _format_audit_value_kr(attr: str, val: Any, guild: Any = None) -> str:
    """감사 로그 개별 속성 값을 사람이 읽기 쉬운 한국어 문자열로 정리합니다 (unknown_<N> 노출 방지)."""
    if val is None:
        return "(없음)"
    if isinstance(val, bool):
        return "활성화" if val else "비활성화"
    if isinstance(val, datetime.datetime):
        dt = val.astimezone(core.KST) if val.tzinfo else val.replace(tzinfo=datetime.timezone.utc).astimezone(core.KST)
        return dt.strftime("%Y-%m-%d %H:%M:%S KST")
    if attr == "type":
        return format_channel_type_kr(val)
    if attr in _HEX_COLOR_ATTRS:
        if hasattr(val, "value") and isinstance(val.value, int):
            return f"#{val.value:06x}" if val.value else "기본값"
        if isinstance(val, int):
            return f"#{val:06x}" if val else "기본값"
    if attr in _AUDIT_ENUM_VALUE_KR:
        enum_map = _AUDIT_ENUM_VALUE_KR[attr]
        raw_v = getattr(val, "value", val)
        raw_n = str(getattr(val, "name", "") or "").lower()
        if raw_v in enum_map:
            return enum_map[raw_v]
        if raw_n in enum_map:
            return enum_map[raw_n]
    if attr.endswith("_channel_id") or attr in ("channel_id", "parent_id"):
        try:
            cid = int(val)
            ch_obj = guild.get_channel(cid) if guild and hasattr(guild, "get_channel") else None
            if ch_obj is not None:
                return f"#{getattr(ch_obj, 'name', cid)}"
            return f"<#{cid}>"
        except (ValueError, TypeError):
            pass
    if isinstance(val, dict):
        parts = []
        dict_items = list(val.items())
        for k, v in dict_items[:15]:
            if v is None or v == "":
                continue
            k_kr = ATTR_KR_MAP.get(str(k), str(k))
            v_str = _format_audit_value_kr(str(k), v, guild=guild)
            parts.append(f"{k_kr}: {v_str}")
        if len(dict_items) > 15:
            parts.append(f"외 {len(dict_items) - 15}개")
        return ", ".join(parts)[:600] if parts else "(세부 항목)"
    if isinstance(val, (list, tuple, set)):
        items = list(val)
        if not items:
            return "(없음)"
        rendered = []
        for item in items[:30]:
            if isinstance(item, dict):
                lbl = item.get("label") or item.get("name") or item.get("title") or item.get("id")
                rendered.append(str(lbl) if lbl is not None else _format_audit_value_kr("", item, guild=guild))
            elif hasattr(item, "name") and getattr(item, "name", None):
                rendered.append(str(item.name))
            else:
                rendered.append(_format_audit_value_kr("", item, guild=guild))
        suffix = f" 외 {len(items) - 30}개" if len(items) > 30 else ""
        return (", ".join(rendered) + suffix)[:600]

    # discord.py Enum / EnumValue(unknown_<N>) 정리
    enum_name = getattr(val, "name", None)
    enum_val = getattr(val, "value", None)
    if isinstance(enum_name, str) and enum_val is not None:
        m_unk = re.fullmatch(r"unknown_(\d+)", enum_name.lower())
        if m_unk:
            return f"코드 #{m_unk.group(1)}"
        return enum_name.replace("_", " ")

    s = str(val)
    m_unk_str = re.search(r"(?:[A-Za-z0-9_]+\.)?unknown_(\d+)$", s.strip())
    if m_unk_str:
        return f"코드 #{m_unk_str.group(1)}"
    return s[:600]


def format_audit_log_diff(entry: discord.AuditLogEntry) -> list[str]:
    """감사 로그 항목의 세부 변경 내역(diff) 및 삭제된 원본 속성(before)을 읽기 쉬운 한국어로 포맷팅"""
    diff_lines = []
    guild = getattr(entry, "guild", None)
    has_after = hasattr(entry, "after") and bool(entry.after)
    has_before = hasattr(entry, "before") and bool(entry.before)

    after_dict = dict(entry.after) if has_after else {}
    before_dict = dict(entry.before) if has_before else {}

    # discord.py가 미등록 액션의 변경 목록을 _changes에만 보존한 경우 폴백 추출
    if not after_dict and not before_dict:
        raw_changes = getattr(entry, "_changes", None)
        if isinstance(raw_changes, list):
            for ch_item in raw_changes:
                if isinstance(ch_item, dict) and "key" in ch_item:
                    k = str(ch_item["key"])
                    if "old_value" in ch_item:
                        before_dict[k] = ch_item.get("old_value")
                    if "new_value" in ch_item:
                        after_dict[k] = ch_item.get("new_value")
            has_after = bool(after_dict)
            has_before = bool(before_dict)

    if not has_after and not has_before:
        return diff_lines

    raw_action, _ = resolve_audit_log_action_key(getattr(entry, "action", ""))
    is_delete_action = raw_action.endswith("_delete") or (has_before and not has_after)

    all_keys = list(dict.fromkeys(list(after_dict.keys()) + list(before_dict.keys())))

    for attr in all_keys:
        if attr.startswith("_"):
            continue
        b_val = before_dict.get(attr)
        has_a_key = attr in after_dict
        val = after_dict.get(attr) if has_a_key else None

        # 삭제 이벤트이거나 after에 해당 키가 없는 경우: 삭제된 원본(before) 정보를 상세히 표시
        if is_delete_action and not has_a_key:
            if b_val is None or b_val == "" or b_val == []:
                continue
            if attr == "name":
                diff_lines.append(f"• **삭제된 이름:** `{b_val}`")
            elif attr == "topic":
                diff_lines.append(f"• **삭제된 주제/설명:** `{b_val}`")
            elif attr == "description":
                diff_lines.append(f"• **삭제된 설명:** `{b_val}`")
            elif attr in ("color", "colour"):
                b_hex = f"#{b_val.value:06x}" if hasattr(b_val, "value") and b_val.value else str(b_val)
                diff_lines.append(f"• **삭제 전 색상:** `{b_hex}`")
            elif attr == "permissions" and isinstance(b_val, discord.Permissions):
                p_list = [PERM_KR_MAP.get(name, name) for name, p in b_val if p]
                if p_list:
                    diff_lines.append(f"• **보유했던 권한:** `{', '.join(p_list)}`")
            elif attr in ("allow", "deny") and isinstance(b_val, discord.Permissions):
                mode_kr = "허용" if attr == "allow" else "거부"
                p_list = [PERM_KR_MAP.get(name, name) for name, p in b_val if p]
                if p_list:
                    diff_lines.append(f"• **삭제 전 권한 {mode_kr}:** `{', '.join(p_list)}`")
            elif attr == "volume":
                b_v = f"{int(float(b_val) * 100)}%" if isinstance(b_val, (int, float)) and b_val <= 1.0 else f"{b_val}"
                diff_lines.append(f"• **삭제된 사운드 볼륨:** `{b_v}`")
            elif attr == "available_tags" and isinstance(b_val, (list, tuple)):
                tag_names = [getattr(t, "name", str(t)) for t in b_val]
                if tag_names:
                    diff_lines.append(f"• **삭제된 태그({len(tag_names)}개):** `{', '.join(tag_names)}`")
            elif attr == "trigger_metadata":
                meta_str = _format_automod_metadata_kr(b_val)
                if meta_str:
                    diff_lines.append(f"• **삭제된 오토모드 감지 조건:** {meta_str}")
            elif attr == "actions" and isinstance(b_val, (list, tuple)):
                diff_lines.append(f"• **삭제된 오토모드 조치 수:** `{len(b_val)}개`")
            else:
                kr_name = ATTR_KR_MAP.get(attr, attr)
                diff_lines.append(f"• **삭제 전 {kr_name}:** `{_format_audit_value_kr(attr, b_val, guild=guild)}`")
            continue

        if attr == "name":
            if b_val is not None:
                diff_lines.append(f"• **이름:** `{b_val or '(없음)'}` ➡️ `{val}`")
            else:
                diff_lines.append(f"• **이름:** `{val}`")
        elif attr == "topic":
            b_top = b_val or "(없음)"
            a_top = val or "(없음)"
            diff_lines.append(f"• **채널 주제:** `{b_top}` ➡️ `{a_top}`")
        elif attr in ("rate_limit_per_user", "slowmode_delay", "default_thread_rate_limit_per_user"):
            lbl = "게시글 기본 슬로우 모드" if attr == "default_thread_rate_limit_per_user" else "슬로우 모드(느린 모드)"
            diff_lines.append(f"• **{lbl}:** `{b_val or 0}초` ➡️ `{val or 0}초`")
        elif attr == "nsfw":
            b_n = "설정" if b_val else "해제"
            a_n = "설정" if val else "해제"
            diff_lines.append(f"• **연령 제한(NSFW):** `{b_n}` ➡️ `{a_n}`")
        elif attr in ("color", "colour"):
            b_hex = f"#{b_val.value:06x}" if hasattr(b_val, "value") and b_val.value else "기본값"
            a_hex = f"#{val.value:06x}" if hasattr(val, "value") and val.value else "기본값"
            diff_lines.append(f"• **역할 색상:** `{b_hex}` ➡️ `{a_hex}`")
        elif attr == "hoist":
            b_h = "분리 표시" if b_val else "일반 표시"
            a_h = "분리 표시" if val else "일반 표시"
            diff_lines.append(f"• **멤버 목록 분리 표시:** `{b_h}` ➡️ `{a_h}`")
        elif attr == "mentionable":
            b_m = "허용" if b_val else "비허용"
            a_m = "허용" if val else "비허용"
            diff_lines.append(f"• **멘션 허용 여부:** `{b_m}` ➡️ `{a_m}`")
        elif attr == "permissions":
            if isinstance(val, discord.Permissions) and isinstance(b_val, discord.Permissions):
                granted = [PERM_KR_MAP.get(name, name) for name, p in val if p and not getattr(b_val, name, False)]
                revoked = [PERM_KR_MAP.get(name, name) for name, p in b_val if p and not getattr(val, name, False)]
                if granted:
                    diff_lines.append(f"• **➕ 새로 부여된 권한:** `{', '.join(granted)}`")
                if revoked:
                    diff_lines.append(f"• **➖ 회수/제거된 권한:** `{', '.join(revoked)}`")
            elif isinstance(val, discord.Permissions):
                granted = [PERM_KR_MAP.get(name, name) for name, p in val if p]
                if granted:
                    diff_lines.append(f"• **설정된 권한:** `{', '.join(granted)}`")
            else:
                diff_lines.append("• **역할 권한(Permissions) 변경**")
        elif attr == "verification_level":
            b_vl = VERIFICATION_LEVEL_KR.get(b_val, _format_audit_value_kr(attr, b_val, guild=guild))
            a_vl = VERIFICATION_LEVEL_KR.get(val, _format_audit_value_kr(attr, val, guild=guild))
            diff_lines.append(f"• **보안/인증 수준:** `{b_vl}` ➡️ `{a_vl}`")
        elif attr == "default_notifications":
            b_dn = NOTIFICATION_LEVEL_KR.get(b_val, _format_audit_value_kr(attr, b_val, guild=guild))
            a_dn = NOTIFICATION_LEVEL_KR.get(val, _format_audit_value_kr(attr, val, guild=guild))
            diff_lines.append(f"• **기본 알림:** `{b_dn}` ➡️ `{a_dn}`")
        elif attr == "explicit_content_filter":
            b_ec = CONTENT_FILTER_KR.get(b_val, _format_audit_value_kr(attr, b_val, guild=guild))
            a_ec = CONTENT_FILTER_KR.get(val, _format_audit_value_kr(attr, val, guild=guild))
            diff_lines.append(f"• **유해 콘텐츠 필터:** `{b_ec}` ➡️ `{a_ec}`")
        elif attr == "afk_timeout":
            diff_lines.append(f"• **잠수(AFK) 시간:** `{(b_val or 0) // 60}분` ➡️ `{(val or 0) // 60}분`")
        elif attr == "description":
            b_d = b_val or "(없음)"
            a_d = val or "(없음)"
            diff_lines.append(f"• **설명:** `{b_d}` ➡️ `{a_d}`")
        elif attr == "vanity_url_code":
            diff_lines.append(f"• **커스텀 초대 코드:** `{b_val or '(없음)'}` ➡️ `{val or '(없음)'}`")
        elif attr == "roles":
            if isinstance(val, (list, tuple)):
                role_names = [f"@{r.name}" if hasattr(r, 'name') else str(r) for r in val]
                diff_lines.append(f"• **역할 목록 변경:** `{', '.join(role_names)}`")
        elif attr == "nick":
            diff_lines.append(f"• **별명(닉네임):** `{b_val or '(없음)'}` ➡️ `{val or '(없음)'}`")
        elif attr == "mute":
            diff_lines.append(f"• **서버 음소거:** `{'설정' if val else '해제'}`")
        elif attr == "deaf":
            diff_lines.append(f"• **서버 헤드셋 음소거:** `{'설정' if val else '해제'}`")
        elif attr in ("timed_out_until", "communication_disabled_until"):
            if val:
                ts_str = val.astimezone(core.KST).strftime('%Y-%m-%d %H:%M:%S KST') if hasattr(val, 'astimezone') else str(val)
                diff_lines.append(f"• **타임아웃(활동 제한):** `{ts_str}`까지")
            else:
                diff_lines.append("• **타임아웃(활동 제한) 해제**")
        elif attr in ("invites_disabled_until", "dms_disabled_until"):
            act_lbl = "초대 일시 중지(레이드 방어)" if attr == "invites_disabled_until" else "DM 일시 중지(레이드 방어)"
            if val:
                ts_str = val.astimezone(core.KST).strftime('%Y-%m-%d %H:%M:%S KST') if hasattr(val, 'astimezone') else str(val)
                diff_lines.append(f"• **🚨 {act_lbl}:** `{ts_str}`까지 활성화")
            else:
                diff_lines.append(f"• **✅ {act_lbl}:** 해제됨")
        elif attr == "status":
            b_st = _format_audit_value_kr("status", b_val, guild=guild) if b_val is not None else "(없음)"
            a_st = _format_audit_value_kr("status", val, guild=guild) if val is not None else "(없음)"
            diff_lines.append(f"• **상태:** `{b_st}` ➡️ `{a_st}`")
        elif attr == "volume":
            b_v = f"{int(float(b_val) * 100)}%" if isinstance(b_val, (int, float)) and b_val <= 1.0 else f"{b_val}"
            a_v = f"{int(float(val) * 100)}%" if isinstance(val, (int, float)) and val <= 1.0 else f"{val}"
            diff_lines.append(f"• **사운드 볼륨:** `{b_v}` ➡️ `{a_v}`")
        elif attr == "available_tags":
            if isinstance(val, (list, tuple)):
                tag_names = [getattr(t, "name", str(t)) for t in val]
                diff_lines.append(f"• **포럼/미디어 태그({len(tag_names)}개):** `{', '.join(tag_names)}`")
        elif attr == "trigger_metadata":
            meta_str = _format_automod_metadata_kr(val or b_val)
            if meta_str:
                diff_lines.append(f"• **오토모드 감지 설정:** {meta_str}")
        elif attr in ("allow", "deny"):
            mode_kr = "허용" if attr == "allow" else "거부"
            if isinstance(val, discord.Permissions):
                p_list = [PERM_KR_MAP.get(name, name) for name, p in val if p]
                if p_list:
                    diff_lines.append(f"• **권한 {mode_kr}:** `{', '.join(p_list)}`")
        elif attr in ("bitrate",):
            diff_lines.append(f"• **비트레이트:** `{(b_val or 0) // 1000}kbps` ➡️ `{(val or 0) // 1000}kbps`")
        elif attr in ("user_limit",):
            b_u = f"{b_val}명" if b_val else "무제한"
            a_u = f"{val}명" if val else "무제한"
            diff_lines.append(f"• **인원 제한:** `{b_u}` ➡️ `{a_u}`")
        else:
            kr_name = ATTR_KR_MAP.get(attr, attr)
            if b_val is not None and val is not None:
                b_fmt = _format_audit_value_kr(attr, b_val, guild=guild)
                a_fmt = _format_audit_value_kr(attr, val, guild=guild)
                diff_lines.append(f"• **{kr_name}:** `{b_fmt}` ➡️ `{a_fmt}`")
            elif val is not None:
                diff_lines.append(f"• **{kr_name}:** `{_format_audit_value_kr(attr, val, guild=guild)}`")
            elif b_val is not None:
                diff_lines.append(f"• **삭제 전 {kr_name}:** `{_format_audit_value_kr(attr, b_val, guild=guild)}`")

    return diff_lines


def _format_automod_metadata_kr(meta) -> str:
    """오토모드 trigger_metadata 객체 또는 딕셔너리에서 키워드·정규식·멘션 제한 등을 추출합니다."""
    if not meta:
        return ""
    parts = []
    kw = getattr(meta, "keyword_filter", None) or (meta.get("keyword_filter") if isinstance(meta, dict) else None)
    if kw:
        kw_list = list(kw)
        kw_sfx = f" 외 {len(kw_list) - 50}개" if len(kw_list) > 50 else ""
        parts.append(f"차단 키워드({len(kw_list)}개): `{', '.join(str(k) for k in kw_list[:50])}{kw_sfx}`")
    regex = getattr(meta, "regex_patterns", None) or (meta.get("regex_patterns") if isinstance(meta, dict) else None)
    if regex:
        rx_list = list(regex)
        rx_sfx = f" 외 {len(rx_list) - 20}개" if len(rx_list) > 20 else ""
        parts.append(f"정규식({len(rx_list)}개): `{', '.join(str(r) for r in rx_list[:20])}{rx_sfx}`")
    allow = getattr(meta, "allow_list", None) or (meta.get("allow_list") if isinstance(meta, dict) else None)
    if allow:
        al_list = list(allow)
        al_sfx = f" 외 {len(al_list) - 50}개" if len(al_list) > 50 else ""
        parts.append(f"예외 단어({len(al_list)}개): `{', '.join(str(a) for a in al_list[:50])}{al_sfx}`")
    m_limit = getattr(meta, "mention_total_limit", None) or (meta.get("mention_total_limit") if isinstance(meta, dict) else None)
    if m_limit:
        parts.append(f"멘션 상한: `{m_limit}회`")
    return " / ".join(parts) if parts else f"`{str(meta)[:500]}`"


class GithubWebhookView(core.SafeView):
    _v2_hero_cta = ("send_test_btn",)
    """깃허브 웹훅 연동 관리 뷰 (원클릭 테스트 알림 발송 및 연동 해제)"""
    def __init__(self, author: discord.User, channel: discord.TextChannel, bot: commands.Bot, role: Optional[discord.Role] = None):
        super().__init__(timeout=300)
        self.author = author
        self.channel = channel
        self.bot = bot
        self.role = role

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if not await super().interaction_check(interaction):
            return False
        if not await self.bot.is_bot_owner_user(interaction.user):
            await core.safe_send_response(
                interaction,
                "🚨 **권한 부족:** GitHub 연동 및 배포 알림 설정은 **👑 봇 주인(소유자)** 만 조작할 수 있습니다.",
                ephemeral=True,
            )
            return False
        return True

    @discord.ui.button(label="테스트 알림 발송", style=discord.ButtonStyle.success, emoji="🚀", row=0)
    async def send_test_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        await core.safe_defer(interaction, ephemeral=True)
        sample_embed = discord.Embed(
            title="🚀 업데이트 완료: feat(core): 하드코어 스터디 및 깃허브 실시간 배포 알림 시스템 탑재",
            url="https://github.com/alyagsosiji/norosi",
            color=discord.Color.from_rgb(46, 204, 113),
            timestamp=datetime.datetime.now(core.KST)
        )
        sample_embed.description = (
            f"📦 **저장소:** [`alyagsosiji/norosi`](https://github.com/alyagsosiji/norosi)  ·  🌿 **브랜치:** `master`\n"
            f"👤 **커밋 작성자:** `{interaction.user.display_name}`  ·  🔖 **커밋:** [`7a9b1c2`](https://github.com/alyagsosiji/norosi)\n\n"
            "### 📝 커밋 상세 내용\n"
            "```feat(study): 50분 집중/10분 휴식 음성 안내 사이클 및 보라색 은하수 잔디(🟪) 지급\nfeat(github): 웹훅 연동 실시간 커밋 및 Actions 배포 알림 자동 발송```\n"
            "📂 **파일 변경:** `+15 추가` · `~4 수정` · `-0 삭제`\n"
            "🔗 [커밋 비교 및 세부 코드 변경내역 보기 (GitHub)](https://github.com/alyagsosiji/norosi)"
        )
        sample_embed.set_thumbnail(url="https://github.githubassets.com/images/modules/logos_page/GitHub-Mark.png")
        sample_embed.set_footer(text="GitHub Push Event • norosi Live Deploy • 테스트 알림")

        content = self.role.mention if self.role else None
        try:
            await core.send_v2(self.channel, content=content, embed=sample_embed)
            await core.safe_send_response(interaction, f"✅ {self.channel.mention} 채널로 **[🚀 업데이트 완료]** 테스트 알림이 성공적으로 발송되었습니다!", ephemeral=True)
        except Exception as e:
            await core.safe_send_response(interaction, core.format_user_error(e, action="테스트 알림 발송"), ephemeral=True)

    @discord.ui.button(label="연동 해제", style=discord.ButtonStyle.danger, emoji="🛑", row=0)
    async def disable_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not await self.bot.is_bot_owner_user(interaction.user):
            await core.safe_send_response(
                interaction,
                "🚨 **권한 부족:** GitHub 연동 해제는 **👑 봇 주인(소유자)** 만 실행할 수 있습니다.",
                ephemeral=True,
            )
            return
        if not await self.confirm_destructive_action(
            interaction,
            "disable_github_webhook",
            "⚠️ **이 서버의 GitHub 웹훅 알림 연동이 해제됩니다!**\n"
            "정말 해제하시려면 **15초 이내에 `[🛑 연동 해제]` 버튼을 한 번 더** 눌러주세요.",
        ):
            return
        await core.safe_defer(interaction)
        await core.async_mutate_data(lambda data: core.remove_github_webhook_config(data, interaction.guild_id))
        for item in self.children:
            item.disabled = True
        await core.safe_edit_response(interaction, content="🛑 **이 서버의 GitHub 웹훅 알림 연동이 해제되었습니다.**", view=self)


GithubWebhookGuideView = GithubWebhookView


def build_github_webhook_endpoint(base_url: str | None = None) -> str | None:
    raw_url = (base_url if base_url is not None else os.getenv("EXTERNAL_URL") or "").strip()
    if not raw_url:
        return None
    try:
        parsed = urllib.parse.urlsplit(raw_url)
        hostname = (parsed.hostname or "").lower().rstrip(".")
        _ = parsed.port
    except ValueError:
        return None
    if (
        parsed.scheme != "https"
        or not parsed.netloc
        or not hostname
        or parsed.username
        or parsed.password
        or parsed.query
        or parsed.fragment
    ):
        return None
    if hostname == "localhost" or hostname.endswith((".localhost", ".local", ".internal")):
        return None
    try:
        if not ipaddress.ip_address(hostname).is_global:
            return None
    except ValueError:
        if "." not in hostname:
            return None

    base = urllib.parse.urlunsplit(("https", parsed.netloc, parsed.path.rstrip("/"), "", ""))
    return f"{base}/api/github/webhook"


SERVER_LOG_WEBHOOK_NAME = "무로시"
_LEGACY_LOG_WEBHOOK_NAMES = ("서버 감사 로그",)
_LOG_WEBHOOK_CACHE: dict[int, discord.Webhook] = {}
_LOG_WEBHOOK_LOCKS: dict[int, asyncio.Lock] = {}
_LOG_WEBHOOK_PERM_NOTICED_CHANNELS: set[int] = set()
_LOG_WEBHOOK_AVATAR_BYTES_CACHE: dict[str, bytes] = {}
_LOG_WEBHOOK_HAS_UPLOADED_AVATAR: set[int] = set()
_WEBHOOK_FORBIDDEN_WORDS = ("discord", "clyde", "everyone", "here")


def _sanitize_log_webhook_username(raw_name: str | None) -> str:
    """디스코드 웹훅 username 제약(2~80자, 금지어·제어문자 회피)을 준수하도록 정규화합니다."""
    cleaned = str(raw_name or "").replace("\r", " ").replace("\n", " ").replace("```", "").strip()
    for banned in _WEBHOOK_FORBIDDEN_WORDS:
        pattern = re.compile(re.escape(banned), re.IGNORECASE)
        if pattern.search(cleaned):
            cleaned = pattern.sub(lambda m: m.group(0)[0] + "\u200b" + m.group(0)[1:], cleaned)
    cleaned = cleaned[:80].strip()
    if len(cleaned) < 2:
        return SERVER_LOG_WEBHOOK_NAME
    return cleaned


def _clean_log_webhook_avatar_url(asset: Any) -> Optional[str]:
    """디스코드 웹훅 avatar_url 규격에 맞춰 쿼리 스트링을 제거하고 정적 .png URL로 정리합니다."""
    raw_url = getattr(asset, "url", None) if asset is not None else None
    if not isinstance(raw_url, str):
        return None
    base = raw_url.split("?", 1)[0].strip()
    if not base.startswith(("http://", "https://")):
        return None
    if "/embed/avatars/" in base:
        return base
    lower = base.lower()
    for ext in (".gif", ".webp", ".jpeg", ".jpg"):
        if lower.endswith(ext):
            base = base[: -len(ext)] + ".png"
            break
    return base


def _resolve_bot_avatar_asset(bot: Any = None, guild: discord.Guild | None = None) -> Any:
    """무로시(봇) 프로필 사진 자산을 우선순위에 따라 조회합니다."""
    candidates: list[Any] = []
    b_user = getattr(bot, "user", None) if bot is not None else None
    if b_user is not None:
        candidates.append(getattr(b_user, "display_avatar", None))
        candidates.append(getattr(b_user, "avatar", None))
    g_me = getattr(guild, "me", None) if guild is not None else None
    if g_me is not None:
        candidates.append(getattr(g_me, "display_avatar", None))
        candidates.append(getattr(g_me, "avatar", None))
    first_non_none = None
    for asset in candidates:
        if asset is None:
            continue
        if first_non_none is None:
            first_non_none = asset
        if _clean_log_webhook_avatar_url(asset):
            return asset
    return first_non_none


async def _fetch_bot_avatar_bytes(bot: Any = None, guild: discord.Guild | None = None) -> Optional[bytes]:
    """웹훅 생성/갱신용 무로시(봇) 프로필 사진 바이트를 조회하고 캐싱합니다."""
    asset = _resolve_bot_avatar_asset(bot=bot, guild=guild)
    if asset is None:
        return None
    cache_key = _clean_log_webhook_avatar_url(asset) or ""
    if cache_key and cache_key in _LOG_WEBHOOK_AVATAR_BYTES_CACHE:
        return _LOG_WEBHOOK_AVATAR_BYTES_CACHE[cache_key]
    target_asset = asset
    if hasattr(asset, "replace") and "/embed/avatars/" not in str(getattr(asset, "url", "")):
        try:
            target_asset = asset.replace(format="png", size=256)
        except Exception:
            target_asset = asset
    read_fn = getattr(target_asset, "read", None)
    if not callable(read_fn):
        return None
    try:
        raw = await asyncio.wait_for(read_fn(), timeout=5.0)
        if isinstance(raw, (bytes, bytearray)) and 0 < len(raw) <= 10 * 1024 * 1024:
            data = bytes(raw)
            if cache_key:
                if len(_LOG_WEBHOOK_AVATAR_BYTES_CACHE) >= 10:
                    _LOG_WEBHOOK_AVATAR_BYTES_CACHE.pop(next(iter(_LOG_WEBHOOK_AVATAR_BYTES_CACHE)), None)
                _LOG_WEBHOOK_AVATAR_BYTES_CACHE[cache_key] = data
            return data
    except Exception:
        return None
    return None


def build_server_log_webhook_identity(
    guild: discord.Guild | None,
    category_key: str | None = None,
    *,
    bot: Any = None,
) -> tuple[str, Optional[str]]:
    """감사 로그 전용 웹훅 표시 이름(무로시)과 무로시(봇) 프로필 사진 URL을 반환합니다."""
    avatar_url = _clean_log_webhook_avatar_url(_resolve_bot_avatar_asset(bot=bot, guild=guild))
    return SERVER_LOG_WEBHOOK_NAME, avatar_url


def _resolve_webhook_target_channel(channel: discord.abc.Messageable | None) -> tuple[Any, Optional[discord.Thread]]:
    """스레드인 경우 부모 채널과 스레드 객체를 함께 반환합니다."""
    if isinstance(channel, discord.Thread) and getattr(channel, "parent", None) is not None:
        return channel.parent, channel
    return channel, None


def _can_use_log_webhook(channel: discord.abc.Messageable | None, guild: discord.Guild | None = None) -> bool:
    """대상 채널에서 전용 감사 로그 웹훅을 생성·사용할 수 있는지 엄격하게 확인합니다."""
    base_channel, _ = _resolve_webhook_target_channel(channel)
    if base_channel is None:
        return False
    if not callable(getattr(base_channel, "webhooks", None)) or not callable(getattr(base_channel, "create_webhook", None)):
        return False
    g = guild if guild is not None else getattr(base_channel, "guild", None)
    me = getattr(g, "me", None) if g is not None else None
    if me is None or not callable(getattr(base_channel, "permissions_for", None)):
        return False
    try:
        perms = base_channel.permissions_for(me)
    except Exception:
        return False
    return getattr(perms, "manage_webhooks", None) is True


def _reset_send_files(send_kwargs: dict) -> None:
    """재시도 또는 폴백 전송 전에 discord.File 스트림 포인터를 처음으로 되돌립니다."""
    f_obj = send_kwargs.get("file")
    if f_obj is not None and callable(getattr(f_obj, "reset", None)):
        try:
            f_obj.reset()
        except Exception:
            pass
    f_list = send_kwargs.get("files")
    if f_list:
        for item in f_list:
            if item is not None and callable(getattr(item, "reset", None)):
                try:
                    item.reset()
                except Exception:
                    pass


async def _get_or_create_log_webhook(
    base_channel: Any,
    guild: discord.Guild | None = None,
    *,
    bot: Any = None,
    bot_user_id: int | None = None,
) -> Optional[discord.Webhook]:
    """채널별 감사 로그 전용 웹훅(무로시)을 캐시 조회·업그레이드·생성합니다."""
    if not _can_use_log_webhook(base_channel, guild):
        return None
    ch_id = getattr(base_channel, "id", None)
    if not ch_id:
        return None
    cached = _LOG_WEBHOOK_CACHE.get(ch_id)
    if cached is not None:
        return cached

    if len(_LOG_WEBHOOK_LOCKS) > 500:
        for k in list(_LOG_WEBHOOK_LOCKS.keys())[:100]:
            if not _LOG_WEBHOOK_LOCKS[k].locked():
                _LOG_WEBHOOK_LOCKS.pop(k, None)
    lock = _LOG_WEBHOOK_LOCKS.setdefault(ch_id, asyncio.Lock())
    async with lock:
        cached = _LOG_WEBHOOK_CACHE.get(ch_id)
        if cached is not None:
            return cached
        try:
            webhooks = await base_channel.webhooks()
            existing = next(
                (w for w in webhooks if getattr(w, "name", None) == SERVER_LOG_WEBHOOK_NAME and getattr(w, "token", None)),
                None,
            )
            if existing is not None:
                if getattr(existing, "avatar", None) is not None:
                    ex_id = getattr(existing, "id", None)
                    if ex_id is not None:
                        _LOG_WEBHOOK_HAS_UPLOADED_AVATAR.add(ex_id)
                elif callable(getattr(existing, "edit", None)):
                    avatar_bytes = await _fetch_bot_avatar_bytes(bot=bot, guild=guild)
                    if avatar_bytes is not None:
                        try:
                            edited = await existing.edit(avatar=avatar_bytes)
                            if edited is not None:
                                existing = edited
                            ex_id = getattr(existing, "id", None)
                            if ex_id is not None:
                                _LOG_WEBHOOK_HAS_UPLOADED_AVATAR.add(ex_id)
                        except Exception:
                            pass
            else:
                legacy = next(
                    (w for w in webhooks if getattr(w, "name", None) in _LEGACY_LOG_WEBHOOK_NAMES and getattr(w, "token", None)),
                    None,
                )
                if legacy is not None:
                    avatar_bytes: Optional[bytes] = None
                    if callable(getattr(legacy, "edit", None)):
                        avatar_bytes = await _fetch_bot_avatar_bytes(bot=bot, guild=guild)
                        edit_kw: dict[str, Any] = {"name": SERVER_LOG_WEBHOOK_NAME}
                        if avatar_bytes is not None:
                            edit_kw["avatar"] = avatar_bytes
                        try:
                            edited = await legacy.edit(**edit_kw)
                            if edited is not None:
                                legacy = edited
                            if avatar_bytes is not None or getattr(legacy, "avatar", None) is not None:
                                leg_id = getattr(legacy, "id", None)
                                if leg_id is not None:
                                    _LOG_WEBHOOK_HAS_UPLOADED_AVATAR.add(leg_id)
                        except Exception:
                            pass
                    elif getattr(legacy, "avatar", None) is not None:
                        leg_id = getattr(legacy, "id", None)
                        if leg_id is not None:
                            _LOG_WEBHOOK_HAS_UPLOADED_AVATAR.add(leg_id)
                    existing = legacy
            if not existing:
                avatar_bytes = await _fetch_bot_avatar_bytes(bot=bot, guild=guild)
                create_kw: dict[str, Any] = {
                    "name": SERVER_LOG_WEBHOOK_NAME,
                    "reason": "무로시 서버 감사 로그 전용 웹훅 생성",
                }
                if avatar_bytes is not None:
                    create_kw["avatar"] = avatar_bytes
                try:
                    existing = await base_channel.create_webhook(**create_kw)
                    if existing is not None and (avatar_bytes is not None or getattr(existing, "avatar", None) is not None):
                        ex_id = getattr(existing, "id", None)
                        if ex_id is not None:
                            _LOG_WEBHOOK_HAS_UPLOADED_AVATAR.add(ex_id)
                except discord.HTTPException:
                    if bot_user_id:
                        existing = next(
                            (
                                w for w in webhooks
                                if getattr(getattr(w, "user", None), "id", None) == bot_user_id and getattr(w, "token", None)
                            ),
                            None,
                        )
                    if existing is not None and getattr(existing, "avatar", None) is not None:
                        ex_id = getattr(existing, "id", None)
                        if ex_id is not None:
                            _LOG_WEBHOOK_HAS_UPLOADED_AVATAR.add(ex_id)
                    if not existing:
                        return None
            if existing is not None:
                if len(_LOG_WEBHOOK_CACHE) >= 500:
                    _LOG_WEBHOOK_CACHE.pop(next(iter(_LOG_WEBHOOK_CACHE)), None)
                _LOG_WEBHOOK_CACHE[ch_id] = existing
                return existing
            return None
        except Exception:
            return None


def _escape_codeblock_text(text: str) -> str:
    """로그 원문 내부의 삼중 백틱이 마크다운 코드 블록을 조기 종료하지 않도록 이스케이프합니다."""
    return str(text or "").replace("```", "``\u200b`")


def _split_server_log_embeds(
    embed: discord.Embed,
    *,
    max_desc_chars: int = 3300,
    max_parts: int = 6,
) -> tuple[list[discord.Embed], Optional[bytes]]:
    """긴 감사 로그 임베드 본문을 코드 블록 균형을 유지한 채 여러 장으로 무손실 분할합니다."""
    full_desc = str(getattr(embed, "description", "") or "")
    if len(full_desc) <= max_desc_chars:
        return [embed], None

    inner_limit = max(200, max_desc_chars - 120)
    raw_lines = full_desc.splitlines(keepends=True)
    chunks: list[str] = []
    cur_parts: list[str] = []
    cur_len = 0
    active_fence: Optional[str] = None

    def _update_fence(line: str, fence: Optional[str]) -> Optional[str]:
        s = line.strip()
        if s.startswith("```"):
            return None if fence is not None else s
        return fence

    def _flush_chunk(close_fence: bool) -> None:
        nonlocal cur_parts, cur_len
        chunk_txt = "".join(cur_parts)
        if close_fence and active_fence is not None:
            if not chunk_txt.endswith("\n"):
                chunk_txt += "\n"
            chunk_txt += "```"
        if chunk_txt.strip():
            chunks.append(chunk_txt)
        cur_parts = [f"{active_fence}\n"] if (close_fence and active_fence is not None) else []
        cur_len = len(cur_parts[0]) if cur_parts else 0

    for line in raw_lines:
        if len(line) <= inner_limit:
            if cur_len + len(line) > inner_limit and cur_parts:
                if not (len(cur_parts) == 1 and active_fence is not None and cur_parts[0].strip() == active_fence):
                    _flush_chunk(close_fence=True)
            cur_parts.append(line)
            cur_len += len(line)
            active_fence = _update_fence(line, active_fence)
        else:
            rest = line
            while rest:
                avail = max(80, inner_limit - cur_len)
                if len(rest) <= avail:
                    cur_parts.append(rest)
                    cur_len += len(rest)
                    break
                if cur_len > (len(active_fence) + 2 if active_fence else 0):
                    _flush_chunk(close_fence=True)
                    avail = max(80, inner_limit - cur_len)
                cut = rest.rfind(" ", 0, avail)
                if cut < avail // 2:
                    cut = avail
                piece = rest[:cut]
                cur_parts.append(piece)
                cur_len += len(piece)
                rest = rest[cut:]
                if rest:
                    _flush_chunk(close_fence=True)

    if cur_parts and not (len(cur_parts) == 1 and active_fence is not None and cur_parts[0].strip() == active_fence):
        _flush_chunk(close_fence=False)

    if not chunks:
        return [embed], None

    overflow_txt_bytes: Optional[bytes] = None
    if len(chunks) > max_parts:
        chunks = chunks[:max_parts]
        overflow_txt_bytes = full_desc.encode("utf-8")
        note = "\n-# ※ 내용이 매우 길어 전체 원문을 첨부 파일(audit_log_full.txt)로 함께 저장했습니다."
        last_chunk = chunks[-1]
        if last_chunk.count("```") % 2 == 1:
            last_chunk = f"{last_chunk.rstrip()}\n```"
        chunks[-1] = f"{last_chunk}{note}"

    total = len(chunks)
    if total == 1 and overflow_txt_bytes is None:
        return [embed], None

    base_title = str(getattr(embed, "title", "") or "").strip()
    orig_author = getattr(embed, "author", None)
    orig_thumb = getattr(getattr(embed, "thumbnail", None), "url", None)
    orig_image = getattr(getattr(embed, "image", None), "url", None)
    orig_footer = getattr(embed, "footer", None)
    orig_fields = list(getattr(embed, "fields", None) or [])

    out_embeds: list[discord.Embed] = []
    for idx, ch_desc in enumerate(chunks, start=1):
        if base_title:
            part_title = f"{base_title} ({idx}/{total})" if idx == 1 else f"{base_title} ({idx}/{total} 계속)"
        else:
            part_title = f"({idx}/{total})" if idx == 1 else f"({idx}/{total} 계속)"
        part = discord.Embed(
            title=part_title[:256],
            description=ch_desc,
            color=embed.color,
            timestamp=embed.timestamp,
        )
        if idx == 1:
            if orig_author and getattr(orig_author, "name", None):
                part.set_author(
                    name=orig_author.name,
                    url=getattr(orig_author, "url", None),
                    icon_url=getattr(orig_author, "icon_url", None),
                )
            if orig_thumb:
                part.set_thumbnail(url=orig_thumb)
        if idx == total:
            for fld in orig_fields:
                part.add_field(name=fld.name, value=fld.value, inline=fld.inline)
            if orig_image:
                part.set_image(url=orig_image)
            if orig_footer and getattr(orig_footer, "text", None):
                part.set_footer(text=orig_footer.text, icon_url=getattr(orig_footer, "icon_url", None))
        out_embeds.append(part)
    return out_embeds, overflow_txt_bytes


def format_standard_server_log_embed(
    embed: discord.Embed,
    guild: discord.Guild | None = None,
    category_key: str | None = None,
) -> discord.Embed:
    """디스코드 기본 서버 로그 스타일의 깔끔하고 직관적인 임베드 포맷을 유지하며 표준 푸터와 타임스탬프를 부착합니다."""
    out = embed.copy()
    if out.timestamp is None:
        out.timestamp = datetime.datetime.now(core.KST)

    footer_obj = getattr(out, "footer", None)
    footer_text = getattr(footer_obj, "text", None) if footer_obj else None
    if not footer_text:
        cat_label = LOG_CATEGORY_MAP.get(category_key or "", ("서버 로그", ""))[0] if category_key else "서버 로그"
        g_name = getattr(guild, "name", None)
        f_text = f"{g_name} 서버 로그 • {cat_label}" if g_name else f"서버 감사 로그 • {cat_label}"
        g_icon = getattr(guild, "icon", None) if guild else None
        icon_url = g_icon.url if g_icon and hasattr(g_icon, "url") else None
        out.set_footer(text=f_text, icon_url=icon_url)
    return out


class _ServerLogChannelDispatcher:
    """감사 로그 임베드를 전용 웹훅(무로시)으로만 전송하고, 권한 부족·실패 시 봇 기본 전송 없이 1회 권한 안내만 발송합니다."""

    def __init__(
        self,
        channel: discord.abc.Messageable,
        guild: discord.Guild | None = None,
        category_key: str | None = None,
        bot: Any = None,
        emit_perm_notice: bool = True,
        **_ignored_kwargs,
    ):
        self._ch = channel
        self.guild = guild if guild is not None else getattr(channel, "guild", None)
        self.category_key = category_key
        self.bot = bot
        self.emit_perm_notice = bool(emit_perm_notice)
        self.last_delivery_mode: str = "blocked_permission"

    def __getattr__(self, name: str):
        return getattr(self._ch, name)

    async def send(self, content=None, *, embed: discord.Embed | None = None, **kwargs):
        if embed is not None:
            embed = format_standard_server_log_embed(embed, guild=self.guild, category_key=self.category_key)

        base_channel, thread_obj = _resolve_webhook_target_channel(self._ch)
        bot_uid = getattr(getattr(self.bot, "user", None), "id", None)
        can_wh = _can_use_log_webhook(base_channel, self.guild)
        wh = (
            await _get_or_create_log_webhook(base_channel, self.guild, bot=self.bot, bot_user_id=bot_uid)
            if can_wh
            else None
        )
        if wh is not None:
            wh_name, wh_avatar = build_server_log_webhook_identity(self.guild, self.category_key, bot=self.bot)
            wh_kwargs = {
                k: v for k, v in kwargs.items()
                if k not in ("reference", "mention_author", "delete_after", "nonce") and v is not None
            }
            wh_kwargs["username"] = wh_name
            has_native_avatar = (
                getattr(wh, "avatar", None) is not None
                or getattr(wh, "id", None) in _LOG_WEBHOOK_HAS_UPLOADED_AVATAR
            )
            if not has_native_avatar and wh_avatar:
                wh_kwargs["avatar_url"] = wh_avatar
            if thread_obj is not None:
                wh_kwargs["thread"] = thread_obj
            wh_kwargs.setdefault("allowed_mentions", discord.AllowedMentions.none())
            wh_kwargs.setdefault("wait", True)

            embed_parts, overflow_txt_bytes = _split_server_log_embeds(embed) if embed is not None else ([None], None)
            base_file = wh_kwargs.pop("file", None)
            base_files = list(wh_kwargs.pop("files", None) or [])
            total_parts = len(embed_parts)
            active_wh = wh
            last_sent = None
            all_sent_ok = True

            for p_idx, part_emb in enumerate(embed_parts):
                is_last_part = (p_idx == total_parts - 1)
                part_kw = dict(wh_kwargs)
                if is_last_part:
                    if overflow_txt_bytes is not None:
                        ov_file = discord.File(io.BytesIO(overflow_txt_bytes), filename="audit_log_full.txt")
                        combined_files = ([base_file] if base_file is not None else []) + list(base_files) + [ov_file]
                        part_kw["files"] = combined_files
                    elif base_files:
                        part_kw["files"] = ([base_file] if base_file is not None else []) + list(base_files)
                    elif base_file is not None:
                        part_kw["file"] = base_file
                part_content = content if p_idx == 0 else None

                try:
                    last_sent = await core.send_webhook_v2(
                        active_wh,
                        content=part_content,
                        embed=part_emb,
                        collapsible_mode="none",
                        **part_kw,
                    )
                    self.last_delivery_mode = "webhook"
                    _LOG_WEBHOOK_PERM_NOTICED_CHANNELS.discard(getattr(self._ch, "id", None))
                    _LOG_WEBHOOK_PERM_NOTICED_CHANNELS.discard(getattr(base_channel, "id", None))
                except discord.HTTPException as we:
                    err_status = getattr(we, "status", None)
                    err_code = getattr(we, "code", None)
                    is_stale_wh = isinstance(we, discord.NotFound) or err_status in (401, 404) or err_code in (10015, 50027)
                    if is_stale_wh:
                        _LOG_WEBHOOK_CACHE.pop(getattr(base_channel, "id", 0), None)
                        _LOG_WEBHOOK_HAS_UPLOADED_AVATAR.discard(getattr(active_wh, "id", None))
                        _reset_send_files(part_kw)
                        fresh_wh = await _get_or_create_log_webhook(base_channel, self.guild, bot=self.bot, bot_user_id=bot_uid)
                        if fresh_wh is not None:
                            active_wh = fresh_wh
                            fresh_has_native = (
                                getattr(fresh_wh, "avatar", None) is not None
                                or getattr(fresh_wh, "id", None) in _LOG_WEBHOOK_HAS_UPLOADED_AVATAR
                            )
                            if fresh_has_native:
                                wh_kwargs.pop("avatar_url", None)
                                part_kw.pop("avatar_url", None)
                            elif wh_avatar:
                                wh_kwargs["avatar_url"] = wh_avatar
                                part_kw["avatar_url"] = wh_avatar
                            try:
                                last_sent = await core.send_webhook_v2(
                                    active_wh,
                                    content=part_content,
                                    embed=part_emb,
                                    collapsible_mode="none",
                                    **part_kw,
                                )
                                self.last_delivery_mode = "webhook"
                                _LOG_WEBHOOK_PERM_NOTICED_CHANNELS.discard(getattr(self._ch, "id", None))
                                _LOG_WEBHOOK_PERM_NOTICED_CHANNELS.discard(getattr(base_channel, "id", None))
                                continue
                            except Exception as retry_err:
                                print(f"⚠️ [감사로그 웹훅 재전송 실패] {type(retry_err).__name__}: {retry_err}", flush=True)
                    else:
                        print(f"⚠️ [감사로그 웹훅 전송 실패] {type(we).__name__}: {we}", flush=True)
                    all_sent_ok = False
                    break
                except Exception as we:
                    print(f"⚠️ [감사로그 웹훅 전송 실패] {type(we).__name__}: {we}", flush=True)
                    all_sent_ok = False
                    break

            if all_sent_ok:
                return last_sent

        self.last_delivery_mode = "blocked_permission" if not can_wh else "webhook_failed"
        if self.emit_perm_notice:
            notice_key = getattr(self._ch, "id", None) or getattr(base_channel, "id", None)
            if notice_key and notice_key not in _LOG_WEBHOOK_PERM_NOTICED_CHANNELS:
                if len(_LOG_WEBHOOK_PERM_NOTICED_CHANNELS) >= 2000:
                    _LOG_WEBHOOK_PERM_NOTICED_CHANNELS.clear()
                _LOG_WEBHOOK_PERM_NOTICED_CHANNELS.add(notice_key)
                notice_embed = discord.Embed(
                    title="⚠️ 감사 로그 웹훅 권한 안내",
                    description=(
                        "이 채널의 감사 로그는 전용 웹훅 **무로시** 명의로만 전송되며, 봇 기본 계정으로는 전송하지 않습니다.\n\n"
                        "🔧 **해결 방법:** 이 채널(또는 서버 역할)에서 봇에게 **웹훅 관리** (`Manage Webhooks`) 권한을 부여해 주세요.\n"
                        "-# 권한이 부여되면 다음 이벤트부터 자동으로 정상 전송됩니다. (이 안내는 채널당 1회만 표시됩니다.)"
                    ),
                    color=discord.Color.orange(),
                    timestamp=datetime.datetime.now(core.KST),
                )
                try:
                    await core.send_v2(self._ch, embed=notice_embed)
                except Exception:
                    pass
        return None


class LoggerCog(commands.Cog):
    """디스코드 7대 카테고리 시스템 활동 실시간 감지 및 유저 ID 포함 로그 Cog"""
    def __init__(self, bot):
        self.bot = bot
        self._started_at_ts: float = time.time()
        self._voice_join_times: dict[tuple[int, int], datetime.datetime] = {}
        self._handled_deleted_msg_ids: dict[int, float] = {}
        self._handled_bulk_msg_ids: dict[int, float] = {}
        self._bot_message_ids: dict[int, float] = {}
        self._recent_messages: dict[int, dict] = {}
        self._recent_audit_entries: dict[tuple[int, str], list[discord.AuditLogEntry]] = {}
        self._consumed_audit_entry_ids: dict[int, float] = {}
        self._audit_entry_events: dict[tuple[int, str], asyncio.Event] = {}
        self._recent_voice_mod_logs: dict[tuple[int, int], float] = {}
        self._pending_fallback_tasks: set[asyncio.Task] = set()

    async def cog_unload(self):
        for t in list(self._pending_fallback_tasks):
            try:
                t.cancel()
            except Exception:
                pass
        self._pending_fallback_tasks.clear()
        _LOG_WEBHOOK_CACHE.clear()
        _LOG_WEBHOOK_LOCKS.clear()
        _LOG_WEBHOOK_PERM_NOTICED_CHANNELS.clear()
        _LOG_WEBHOOK_AVATAR_BYTES_CACHE.clear()
        _LOG_WEBHOOK_HAS_UPLOADED_AVATAR.clear()

    @staticmethod
    def _remember_bounded_id(bucket: dict[int, float], item_id: int | None, *, cap: int = 5000) -> None:
        if not item_id:
            return
        mid = int(item_id)
        if mid in bucket:
            bucket.pop(mid, None)
        elif len(bucket) >= cap:
            evict_n = max(1, cap // 10)
            for old_k in list(bucket.keys())[:evict_n]:
                bucket.pop(old_k, None)
        bucket[mid] = time.monotonic()

    def _record_bot_message_id(self, message_id: int | None) -> None:
        self._remember_bounded_id(self._bot_message_ids, message_id, cap=20000)

    def _is_bot_or_webhook_message(self, message: discord.Message | None) -> bool:
        if message is None:
            return False
        author = getattr(message, "author", None)
        if getattr(author, "bot", False):
            return True
        if getattr(message, "webhook_id", None) is not None:
            return True
        if self.bot and getattr(self.bot, "user", None) and getattr(author, "id", None) == self.bot.user.id:
            return True
        return False

    def _is_message_audit_snapshot_needed(self, guild: discord.Guild | None, data: dict, channel_id: int | None) -> bool:
        """해당 서버의 메시지 감사로그가 켜져 있고 제외/로그 채널이 아닌 경우 영구 스냅샷을 저장합니다."""
        if not guild:
            return False
        raw_cfg = core.safe_get_dict(data, "server_logs", str(guild.id))
        if not raw_cfg or not raw_cfg.get("enabled", False):
            return False
        events_map = core.as_dict(raw_cfg.get("events"))
        if not events_map.get("messages", True):
            return False
        if self._is_configured_log_channel(guild, data, channel_id):
            return False
        return True

    def _cache_message_snapshot(self, message: discord.Message) -> Optional[dict]:
        """메시지 삭제/수정/대량삭제 시 캐시에서 만료되었더라도 원본 내용·첨부파일·스티커·답장 대상을 복원하기 위해 스냅샷을 보관합니다."""
        if not message or not getattr(message, "id", None) or not getattr(message, "guild", None):
            return None
        if self._is_bot_or_webhook_message(message):
            self._record_bot_message_id(message.id)
            return None
        author = getattr(message, "author", None)
        if message.id in self._recent_messages:
            self._recent_messages.pop(message.id, None)
        elif len(self._recent_messages) >= 20000:
            oldest_key = next(iter(self._recent_messages), None)
            if oldest_key is not None:
                self._recent_messages.pop(oldest_key, None)

        att_str, img_url = self._format_attachments(getattr(message, "attachments", []) or [])
        stickers = [f"`{getattr(s, 'name', str(s))}`" for s in (getattr(message, "stickers", None) or [])]
        embeds_summary = []
        for emb in (getattr(message, "embeds", None) or [])[:3]:
            e_title = getattr(emb, "title", None) or ""
            e_desc = getattr(emb, "description", None) or ""
            if e_title or e_desc:
                embeds_summary.append(f"{e_title}: {e_desc[:300]}".strip(": "))

        poll = getattr(message, "poll", None)
        poll_q = None
        if poll is not None:
            q_obj = getattr(poll, "question", None)
            poll_q = getattr(q_obj, "text", None) if hasattr(q_obj, "text") else str(q_obj or "")

        ref = getattr(message, "reference", None)
        ref_msg_id = getattr(ref, "message_id", None) if ref else None

        created_at = getattr(message, "created_at", None)
        created_unix = int(created_at.timestamp()) if created_at and hasattr(created_at, "timestamp") else None
        created_hms = created_at.astimezone(core.KST).strftime("%H:%M:%S") if created_at and hasattr(created_at, "astimezone") else ""

        snap = {
            "id": message.id,
            "guild_id": message.guild.id,
            "channel_id": getattr(message.channel, "id", None),
            "author_id": getattr(author, "id", None),
            "author_name": getattr(author, "name", "알 수 없음"),
            "author_display_name": getattr(author, "display_name", getattr(author, "name", "알 수 없음")),
            "author_mention": getattr(author, "mention", f"<@{getattr(author, 'id', 0)}>"),
            "author_avatar": (
                author.display_avatar.url
                if author and hasattr(author, "display_avatar") and getattr(author, "display_avatar", None)
                else None
            ),
            "is_bot": False,
            "content": getattr(message, "content", "") or "",
            "att_str": att_str,
            "img_url": img_url,
            "stickers": stickers,
            "embeds_summary": embeds_summary,
            "poll_question": poll_q,
            "ref_message_id": ref_msg_id,
            "pinned": bool(getattr(message, "pinned", False)),
            "created_unix": created_unix,
            "created_hms": created_hms,
        }
        self._recent_messages[message.id] = snap
        return snap

    @staticmethod
    def _format_raw_attachments(raw_attachments: Any) -> tuple[str, Optional[str]]:
        """Raw gateway payload의 attachments(dict 리스트)를 감사 로그 표시 문자열과 대표 이미지 URL로 변환합니다."""
        if not isinstance(raw_attachments, list) or not raw_attachments:
            return "", None
        lines = []
        img_url: Optional[str] = None
        for att in raw_attachments[:10]:
            if not isinstance(att, dict):
                continue
            fname = str(att.get("filename") or "file")
            url = str(att.get("url") or att.get("proxy_url") or "")
            ctype = str(att.get("content_type") or "").lower()
            size_b = int(att.get("size") or 0)
            size_str = f" ({size_b / 1024:.1f}KB)" if size_b > 0 else ""
            if url:
                lines.append(f"• [{fname}]({url}){size_str}")
            else:
                lines.append(f"• `{fname}`{size_str}")
            if not img_url and url and (
                ctype.startswith("image/")
                or fname.lower().endswith((".png", ".jpg", ".jpeg", ".gif", ".webp"))
            ):
                img_url = url
        return "\n".join(lines), img_url

    def _is_configured_log_channel(self, guild: discord.Guild, data: dict, channel_id: int | None) -> bool:
        """로그 채널 자체에서 발생하는 봇 메시지 등으로 인한 재귀 로그를 방지합니다."""
        if not guild or not channel_id:
            return False
        g_key = str(guild.id)
        log_cfg = core.safe_get_dict(data, "server_logs", g_key)
        excluded_ids = set(normalize_guild_log_cfg(log_cfg).get("excluded_channel_ids", []))
        if channel_id in excluded_ids:
            return True
        channel = guild.get_channel_or_thread(channel_id) if hasattr(guild, "get_channel_or_thread") else guild.get_channel(channel_id)
        cat_id = getattr(channel, "category_id", None)
        if cat_id in excluded_ids:
            return True
        parent_obj = getattr(channel, "parent", None)
        parent_id = getattr(parent_obj, "id", None)
        if parent_id in excluded_ids:
            return True
        parent_cat_id = getattr(parent_obj, "category_id", None)
        if parent_cat_id in excluded_ids:
            return True
        if log_cfg.get("channel_id") == channel_id:
            return True
        ch_map = core.as_dict(log_cfg.get("channels"))
        return channel_id in ch_map.values()

    def _get_log_channel(
        self,
        guild: discord.Guild,
        data: dict,
        category_key: str | None = None,
        sub_event_key: str | None = None,
    ):
        if not guild:
            return None
        g_key = str(guild.id)
        raw_cfg = core.safe_get_dict(data, "server_logs", g_key)
        if not raw_cfg or not raw_cfg.get("enabled", False):
            return None

        if category_key:
            events_map = core.as_dict(raw_cfg.get("events"))
            if not events_map.get(category_key, True):
                return None
            if sub_event_key and not is_sub_event_enabled(raw_cfg, category_key, sub_event_key):
                return None

        ch_id = resolve_category_channel_id(raw_cfg, category_key)
        if not ch_id:
            return None
        ch = guild.get_channel_or_thread(ch_id) if hasattr(guild, "get_channel_or_thread") else guild.get_channel(ch_id)
        if not ch:
            return None
        return _ServerLogChannelDispatcher(
            ch,
            guild=guild,
            category_key=category_key,
            bot=self.bot,
        )

    @staticmethod
    def _extract_audit_after_map(entry: discord.AuditLogEntry) -> dict[str, Any]:
        after_map: dict[str, Any] = {}
        after_obj = getattr(entry, "after", None)
        if after_obj is None:
            changes_obj = getattr(entry, "changes", None)
            after_obj = getattr(changes_obj, "after", None) if changes_obj is not None else None
        if isinstance(after_obj, dict):
            after_map.update(after_obj)
        elif isinstance(after_obj, discord.AuditLogDiff):
            after_map.update(dict(after_obj))
        elif after_obj is not None:
            try:
                for k, v in vars(after_obj).items():
                    if not str(k).startswith("_") and not callable(v):
                        after_map[k] = v
            except TypeError:
                pass
        raw_changes = getattr(entry, "_changes", None)
        if isinstance(raw_changes, list):
            for ch_item in raw_changes:
                if isinstance(ch_item, dict) and "key" in ch_item:
                    k = str(ch_item["key"])
                    if k not in after_map and "new_value" in ch_item:
                        val = ch_item.get("new_value")
                        after_map[k] = val
                        if k == "communication_disabled_until" and "timed_out_until" not in after_map:
                            after_map["timed_out_until"] = val
        return after_map

    @staticmethod
    def _extract_audit_before_map(entry: discord.AuditLogEntry) -> dict[str, Any]:
        before_map: dict[str, Any] = {}
        before_obj = getattr(entry, "before", None)
        if before_obj is None:
            changes_obj = getattr(entry, "changes", None)
            before_obj = getattr(changes_obj, "before", None) if changes_obj is not None else None
        if isinstance(before_obj, dict):
            before_map.update(before_obj)
        elif isinstance(before_obj, discord.AuditLogDiff):
            before_map.update(dict(before_obj))
        elif before_obj is not None:
            try:
                for k, v in vars(before_obj).items():
                    if not str(k).startswith("_") and not callable(v):
                        before_map[k] = v
            except TypeError:
                pass
        raw_changes = getattr(entry, "_changes", None)
        if isinstance(raw_changes, list):
            for ch_item in raw_changes:
                if isinstance(ch_item, dict) and "key" in ch_item:
                    k = str(ch_item["key"])
                    if k not in before_map and "old_value" in ch_item:
                        before_map[k] = ch_item.get("old_value")
        return before_map

    def _record_recent_audit_entry(self, entry: discord.AuditLogEntry) -> None:
        guild = getattr(entry, "guild", None)
        gid = getattr(guild, "id", None)
        if not gid:
            return
        raw_action, _ = resolve_audit_log_action_key(getattr(entry, "action", ""))
        if not raw_action:
            return
        key = (int(gid), raw_action)
        now_utc = datetime.datetime.now(datetime.timezone.utc)
        bucket = self._recent_audit_entries.get(key)
        if bucket is None:
            if len(self._recent_audit_entries) >= 500:
                oldest_key = next(iter(self._recent_audit_entries), None)
                if oldest_key is not None:
                    self._recent_audit_entries.pop(oldest_key, None)
            bucket = []
            self._recent_audit_entries[key] = bucket
        else:
            fresh = []
            for old_e in bucket:
                c_at = getattr(old_e, "created_at", None)
                if c_at is not None:
                    if getattr(c_at, "tzinfo", None) is None:
                        c_at = c_at.replace(tzinfo=datetime.timezone.utc)
                    if (now_utc - c_at).total_seconds() > 30.0:
                        continue
                fresh.append(old_e)
            bucket[:] = fresh

        entry_id = getattr(entry, "id", None)
        if entry_id is None or all(getattr(e, "id", None) != entry_id for e in bucket):
            bucket.append(entry)
            if len(bucket) > 30:
                del bucket[:-30]

        ev = self._audit_entry_events.get(key)
        if ev is not None:
            ev.set()

    def _consume_audit_entry(self, entry: discord.AuditLogEntry | None) -> None:
        entry_id = getattr(entry, "id", None)
        if entry_id is None:
            return
        now_m = time.monotonic()
        if len(self._consumed_audit_entry_ids) >= 500:
            cutoff = now_m - 120.0
            stale = [eid for eid, ts in self._consumed_audit_entry_ids.items() if ts < cutoff]
            for eid in stale:
                self._consumed_audit_entry_ids.pop(eid, None)
            while len(self._consumed_audit_entry_ids) >= 500:
                oldest_eid = next(iter(self._consumed_audit_entry_ids), None)
                if oldest_eid is None:
                    break
                self._consumed_audit_entry_ids.pop(oldest_eid, None)
        self._consumed_audit_entry_ids[entry_id] = now_m

    def _format_audit_actor(
        self,
        guild: discord.Guild | None,
        entry: discord.AuditLogEntry | None,
    ) -> tuple[str | None, int | None]:
        if entry is None:
            return None, None
        actor = getattr(entry, "user", None)
        actor_id = getattr(actor, "id", None) or getattr(entry, "user_id", None)
        try:
            actor_id_int = int(actor_id) if actor_id is not None else None
        except (ValueError, TypeError):
            actor_id_int = None
        if actor is None and actor_id_int is not None:
            if guild is not None and hasattr(guild, "get_member"):
                actor = guild.get_member(actor_id_int)
            if actor is None and self.bot is not None and hasattr(self.bot, "get_user"):
                actor = self.bot.get_user(actor_id_int)
        if actor is not None and getattr(actor, "id", None) is not None:
            mention = getattr(actor, "mention", None) or f"<@{actor.id}>"
            return f"{mention} (`{actor}` / **ID: `{actor.id}`**)", int(actor.id)
        if actor_id_int is not None:
            return f"<@{actor_id_int}> (**ID: `{actor_id_int}`**)", actor_id_int
        return None, None

    async def _resolve_audit_actor_async(
        self,
        guild: discord.Guild | None,
        entry: discord.AuditLogEntry | None,
    ) -> tuple[str | None, int | None]:
        """감사 로그 실행자를 포맷하되, 게이트웨이 캐시 누락 시 fetch_member/fetch_user로 닉네임까지 보강합니다."""
        actor_str, actor_id = self._format_audit_actor(guild, entry)
        if actor_id is None or (actor_str and "(`" in actor_str):
            return actor_str, actor_id
        resolved = None
        if guild is not None and hasattr(guild, "fetch_member"):
            try:
                resolved = await guild.fetch_member(actor_id)
            except Exception:
                resolved = None
        if resolved is None and self.bot is not None and hasattr(self.bot, "fetch_user"):
            try:
                resolved = await self.bot.fetch_user(actor_id)
            except Exception:
                resolved = None
        if resolved is not None and getattr(resolved, "id", None) is not None:
            mention = getattr(resolved, "mention", None) or f"<@{actor_id}>"
            disp = getattr(resolved, "display_name", None) or getattr(resolved, "name", None) or str(resolved)
            return f"{mention} (`{disp}` / **ID: `{actor_id}`**)", actor_id
        return actor_str, actor_id

    @staticmethod
    def _build_server_voice_mod_embed(
        *,
        target_user_str: str,
        target_id: int | None,
        target_avatar_url: str | None,
        channel: Any | None,
        actor_str: str | None,
        actor_id: int | None,
        reason: str | None,
        has_audit_perm: bool,
        mute_change: tuple[bool | None, bool] | None,
        deaf_change: tuple[bool | None, bool] | None,
        after_mute_state: bool | None = None,
        after_deaf_state: bool | None = None,
        now_kst: datetime.datetime | None = None,
    ) -> discord.Embed:
        """서버 관리자의 음성 채널 강제 마이크 음소거/헤드셋 차단·해제 상세 감사 로그 임베드를 생성합니다."""
        applied_parts: list[str] = []
        released_parts: list[str] = []
        change_lines: list[str] = []

        if mute_change is not None:
            _, new_m = mute_change
            if new_m:
                applied_parts.append("마이크 차단")
                change_lines.append("🔇 **서버 강제 마이크 음소거:** `해제(발언 가능)` ➔ **`적용됨(마이크 차단)`**")
            else:
                released_parts.append("마이크 해제")
                change_lines.append("🔊 **서버 강제 마이크 음소거:** `적용됨(마이크 차단)` ➔ **`해제됨(발언 허용)`**")

        if deaf_change is not None:
            _, new_d = deaf_change
            if new_d:
                applied_parts.append("헤드셋 차단")
                change_lines.append("🙉 **서버 강제 헤드셋 음소거:** `해제(듣기 가능)` ➔ **`적용됨(헤드셋 차단)`**")
            else:
                released_parts.append("헤드셋 해제")
                change_lines.append("🎧 **서버 강제 헤드셋 음소거:** `적용됨(헤드셋 차단)` ➔ **`해제됨(듣기 허용)`**")

        if applied_parts and not released_parts:
            title = f"🔇 음성 채널 서버 강제 음소거 조치 · {'·'.join(applied_parts)}"
            color = discord.Color.red()
        elif released_parts and not applied_parts:
            title = f"🔊 음성 채널 서버 강제 음소거 해제 · {'·'.join(released_parts)}"
            color = discord.Color.green()
        else:
            title = "🔇 음성 채널 서버 강제 음소거 조치 · 마이크/헤드셋 상태 변경"
            color = discord.Color.dark_gold()

        if actor_str:
            self_badge = " *(본인 직접 조작)*" if (actor_id is not None and target_id is not None and actor_id == target_id) else ""
            actor_line = f"👮 **조치 관리자:** {actor_str}{self_badge}"
        elif not has_audit_perm:
            actor_line = "👮 **조치 관리자:** `확인 불가` *(봇에 '감사 로그 보기' 권한 필요)*"
        else:
            actor_line = "👮 **조치 관리자:** `확인 불가` *(디스코드 감사 로그 미기록 또는 지연)*"

        if channel is not None:
            ch_mention = getattr(channel, "mention", f"<#{getattr(channel, 'id', 0)}>")
            ch_line = f"📢 **음성 채널:** {ch_mention} (`#{core.format_channel_display_name(channel)}`)"
        else:
            ch_line = "📢 **음성 채널:** *(채널 정보 없음 · 퇴장/비접속 상태)*"

        desc_lines = [
            actor_line,
            f"🎯 **대상 유저:** {target_user_str}",
            ch_line,
            "",
            "📝 **조치 상세 (어떻게 변경했는지):**",
            *change_lines,
        ]

        state_parts: list[str] = []
        if after_mute_state is not None:
            state_parts.append(f"마이크 `{'🔇 차단중' if after_mute_state else '🎙️ 정상'}`")
        if after_deaf_state is not None:
            state_parts.append(f"헤드셋 `{'🙉 차단중' if after_deaf_state else '🎧 정상'}`")
        if state_parts:
            desc_lines.append(f"🎛️ **변경 후 서버 상태:** {' · '.join(state_parts)}")

        if reason:
            desc_lines.append(f"💬 **상세 사유:** `{reason}`")

        embed = discord.Embed(
            title=title,
            description="\n".join(desc_lines),
            color=color,
            timestamp=now_kst or datetime.datetime.now(core.KST),
        )
        if target_avatar_url:
            embed.set_thumbnail(url=target_avatar_url)
        return embed

    def _audit_entry_matches(
        self,
        entry: discord.AuditLogEntry,
        *,
        now_utc: datetime.datetime,
        max_age_sec: float,
        target_id: int | None,
        extra_channel_id: int | None,
        changed_attrs: tuple[str, ...] | None,
        expected_after: dict[str, Any] | None,
        exclude_consumed: bool,
    ) -> bool:
        if exclude_consumed:
            entry_id = getattr(entry, "id", None)
            if entry_id is not None and entry_id in self._consumed_audit_entry_ids:
                return False

        created_at = getattr(entry, "created_at", None)
        if created_at is not None:
            if getattr(created_at, "tzinfo", None) is None:
                created_at = created_at.replace(tzinfo=datetime.timezone.utc)
            if (now_utc - created_at).total_seconds() > max_age_sec:
                return False

        if target_id is not None:
            t_id = getattr(getattr(entry, "target", None), "id", None)
            if t_id is None:
                t_id = getattr(entry, "_target_id", None)
            try:
                if t_id is None or int(t_id) != int(target_id):
                    return False
            except (ValueError, TypeError):
                return False

        if extra_channel_id is not None:
            ex_ch = getattr(getattr(entry, "extra", None), "channel", None)
            ex_ch_id = getattr(ex_ch, "id", None)
            if ex_ch_id is not None:
                try:
                    if int(ex_ch_id) != int(extra_channel_id):
                        return False
                except (ValueError, TypeError):
                    return False

        if changed_attrs or expected_after:
            after_map = self._extract_audit_after_map(entry)
            if changed_attrs and not any(a in after_map for a in changed_attrs):
                return False
            if expected_after:
                matched_keys = [k for k in expected_after if k in after_map]
                if not matched_keys:
                    return False
                for k in matched_keys:
                    if bool(after_map[k]) != bool(expected_after[k]):
                        return False

        return True

    async def _fetch_recent_audit_entry(
        self,
        guild: discord.Guild,
        action: discord.AuditLogAction,
        target_id: int | None = None,
        max_age_sec: float = 12.0,
        extra_channel_id: int | None = None,
        changed_attrs: tuple[str, ...] | None = None,
        expected_after: dict[str, Any] | None = None,
        retry_delays: tuple[float, ...] = (),
        consume: bool = False,
    ) -> discord.AuditLogEntry | None:
        """권한이 있을 때 최근 감사 로그에서 실행자(Mod/Admin)와 사유를 안전하게 조회합니다."""
        if not guild:
            return None
        me = getattr(guild, "me", None)
        perms = getattr(me, "guild_permissions", None)
        has_perm = bool(perms and getattr(perms, "view_audit_log", False))
        raw_action, _ = resolve_audit_log_action_key(action)
        gid = getattr(guild, "id", None)
        key = (int(gid), raw_action) if gid else None

        async def _search_once() -> discord.AuditLogEntry | None:
            now_utc = datetime.datetime.now(datetime.timezone.utc)
            if key is not None:
                cached = self._recent_audit_entries.get(key) or ()
                for entry in reversed(cached):
                    if self._audit_entry_matches(
                        entry,
                        now_utc=now_utc,
                        max_age_sec=max_age_sec,
                        target_id=target_id,
                        extra_channel_id=extra_channel_id,
                        changed_attrs=changed_attrs,
                        expected_after=expected_after,
                        exclude_consumed=consume,
                    ):
                        return entry
            if not has_perm:
                return None
            try:
                async for entry in guild.audit_logs(limit=10, action=action):
                    if self._audit_entry_matches(
                        entry,
                        now_utc=now_utc,
                        max_age_sec=max_age_sec,
                        target_id=target_id,
                        extra_channel_id=extra_channel_id,
                        changed_attrs=changed_attrs,
                        expected_after=expected_after,
                        exclude_consumed=consume,
                    ):
                        return entry
            except Exception:
                pass
            return None

        matched = await _search_once()
        if matched is None and retry_delays and has_perm:
            for delay in retry_delays:
                ev = None
                if key is not None:
                    while len(self._audit_entry_events) > 200:
                        oldest_k = next(iter(self._audit_entry_events), None)
                        if oldest_k is None:
                            break
                        self._audit_entry_events.pop(oldest_k, None)
                    ev = self._audit_entry_events.setdefault(key, asyncio.Event())
                    ev.clear()
                matched = await _search_once()
                if matched is not None:
                    break
                if ev is not None:
                    try:
                        await asyncio.wait_for(ev.wait(), timeout=delay)
                    except asyncio.TimeoutError:
                        pass
                else:
                    await asyncio.sleep(delay)
                matched = await _search_once()
                if matched is not None:
                    break

        if matched is not None and consume:
            self._consume_audit_entry(matched)
        return matched

    @staticmethod
    def _format_duration_kr(seconds: float) -> str:
        sec = max(0, int(seconds))
        days, rem = divmod(sec, 86400)
        hours, rem = divmod(rem, 3600)
        mins, secs = divmod(rem, 60)
        parts = []
        if days > 0:
            parts.append(f"{days}일")
        if hours > 0:
            parts.append(f"{hours}시간")
        if mins > 0:
            parts.append(f"{mins}분")
        if secs > 0 or not parts:
            parts.append(f"{secs}초")
        return " ".join(parts)

    @app_commands.command(
        name="로그채널설정",
        description="[서버 관리자 전용] 7대 카테고리별 감사 로그 수신 채널·ON/OFF 및 세부 감지 항목을 설정합니다.",
    )
    @app_commands.describe(
        채널="(선택) 감사 로그를 전송받을 텍스트 채널 (카테고리 지정 시 해당 카테고리 전용 채널로 설정)",
        카테고리="(선택) 특정 카테고리만 전용 채널/상태로 설정하거나 상세 설정 창을 바로 엽니다",
        상태="(선택) 로그 기능 또는 선택한 카테고리의 ON/OFF 상태",
    )
    @app_commands.choices(
        카테고리=[
            app_commands.Choice(name="📊 전체 통합 (기본 로그 채널)", value="__all__"),
            app_commands.Choice(name="🛡️ Mod/Admin (제재·타임아웃·닉네임·오토모드)", value="mod_admin"),
            app_commands.Choice(name="📢 Channels (채널·권한·스레드·초대·웹훅)", value="channels"),
            app_commands.Choice(name="💬 Messages (삭제·수정·대량삭제·고정·투표)", value="messages"),
            app_commands.Choice(name="👥 Members (입퇴장·차단·역할부여·프로필)", value="members"),
            app_commands.Choice(name="🔊 Voice (음성 입퇴장·이동·화면공유·카메라)", value="voice"),
            app_commands.Choice(name="🛡️ Roles (역할 생성·삭제·설정·권한·순서)", value="roles"),
            app_commands.Choice(name="🌐 Server (서버설정·이모지·스티커·이벤트·온보딩)", value="server"),
        ],
        상태=[
            app_commands.Choice(name="✅ 활성화 (ON)", value="enable"),
            app_commands.Choice(name="❌ 비활성화 (OFF)", value="disable"),
        ],
    )
    @app_commands.default_permissions(administrator=True)
    async def set_server_log_channel_cmd(
        self,
        interaction: discord.Interaction,
        채널: discord.TextChannel = None,
        카테고리: app_commands.Choice[str] = None,
        상태: app_commands.Choice[str] = None,
    ):
        if not _has_log_admin_perm(interaction):
            await core.safe_send_response(
                interaction,
                content="❌ 이 명령어는 **서버 관리자(Administrator)** 만 사용할 수 있습니다.",
                ephemeral=True,
            )
            return

        await core.safe_defer(interaction, ephemeral=True)
        g_key = str(interaction.guild_id)
        cat_val = 카테고리.value if 카테고리 and 카테고리.value in LOG_CATEGORY_MAP else None

        def _save_log_cfg() -> dict:
            with core._DATA_LOCK:
                data = core.load_data()
                logs_dict = core.ensure_dict_path(data, "server_logs")
                guild_cfg = normalize_guild_log_cfg(logs_dict.get(g_key))

                if cat_val:
                    if 채널:
                        guild_cfg["channels"][cat_val] = 채널.id
                        guild_cfg["events"][cat_val] = True
                        guild_cfg["enabled"] = True
                    if 상태:
                        is_on = (상태.value != "disable")
                        guild_cfg["events"][cat_val] = is_on
                        if is_on:
                            guild_cfg["enabled"] = True
                else:
                    if 채널:
                        guild_cfg["channel_id"] = 채널.id
                        guild_cfg["enabled"] = True
                    if 상태:
                        guild_cfg["enabled"] = (상태.value != "disable")

                logs_dict[g_key] = guild_cfg
                core.save_data(data)
                return copy.deepcopy(guild_cfg)

        guild_cfg = await asyncio.to_thread(_save_log_cfg)
        hub_view = ServerLogHubView(interaction.guild, guild_cfg, selected_category=cat_val)
        await core.send_v2(interaction.followup, embed=hub_view.build_embed(), view=hub_view, ephemeral=True, wait=True)

    async def _collect_merged_channel_messages(
        self,
        guild_id: int,
        channel_id: int,
        *,
        limit: int = 2000,
        since_ts: Optional[int] = None,
        author_id: Optional[int] = None,
        keyword: Optional[str] = None,
        pop_ram: bool = False,
    ) -> list[dict[str, Any]]:
        """SQLite 아카이브와 메모리(_recent_messages) 캐시를 message_id 기준으로 중복 제거·병합해 시간순 반환합니다."""
        db_msgs = await asyncio.to_thread(
            chat_archive_core.query_archived_messages,
            guild_id,
            channel_id,
            limit=limit,
            since_ts=since_ts,
            author_id=author_id,
            keyword=keyword,
        )
        by_id: dict[int, dict[str, Any]] = {int(m["message_id"]): dict(m) for m in db_msgs}
        kw = (keyword or "").strip().lower()
        ram_keys_to_pop: list[int] = []
        for mid, snap in list(self._recent_messages.items()):
            if int(snap.get("guild_id") or 0) != int(guild_id) or int(snap.get("channel_id") or 0) != int(channel_id):
                continue
            ram_keys_to_pop.append(mid)
            if int(mid) in by_id:
                continue
            created_unix = int(snap.get("created_unix") or 0)
            if since_ts is not None and created_unix and created_unix < int(since_ts):
                continue
            if author_id is not None and int(snap.get("author_id") or 0) != int(author_id):
                continue
            content_txt = str(snap.get("content") or "")
            emb_sum = " | ".join(str(x) for x in (snap.get("embeds_summary") or []))
            att_txt = str(snap.get("att_str") or "")
            if kw and kw not in content_txt.lower() and kw not in emb_sum.lower() and kw not in att_txt.lower():
                continue
            by_id[int(mid)] = {
                "message_id": int(mid),
                "guild_id": int(guild_id),
                "channel_id": int(channel_id),
                "channel_name": "",
                "author_id": int(snap.get("author_id") or 0),
                "author_name": str(snap.get("author_name") or ""),
                "author_display_name": str(snap.get("author_display_name") or snap.get("author_name") or "알 수 없음"),
                "is_bot": bool(snap.get("is_bot", False)),
                "content": content_txt,
                "attachments": [att_txt] if att_txt else [],
                "stickers": list(snap.get("stickers") or []),
                "embeds_summary": emb_sum,
                "reply_to_id": int(snap["ref_message_id"]) if snap.get("ref_message_id") else None,
                "created_at": created_unix or int(time.time()),
                "edited_at": None,
                "is_deleted": False,
                "deleted_at": None,
            }
        if pop_ram:
            for rk in ram_keys_to_pop:
                self._recent_messages.pop(rk, None)
        merged = sorted(by_id.values(), key=lambda m: (int(m.get("created_at") or 0), int(m.get("message_id") or 0)))
        if len(merged) > limit:
            merged = merged[-limit:]
        return merged

    @app_commands.command(
        name="채팅내역",
        description="[서버 관리자 전용] 실시간/아카이브/삭제된 채널 채팅 내역 추출 및 기존 감사로그 역추출",
    )
    @app_commands.describe(
        모드="실행할 작업 (관리 허브 / 실시간 추출 / 아카이브 추출 / 기존 감사로그 역추출)",
        채널="추출 대상 채널 (살아 있는 채널용)",
        삭제된채널id="삭제된 채널의 숫자 ID (아카이브·감사로그 역추출용)",
        형식="내보내기 파일 형식 (전체 대화록 TXT / 채팅기록만 TXT / JSON)",
        개수="추출 또는 스캔할 최대 메시지 수 (기본 500)",
        기간일수="최근 N일 이내 메시지만 필터링 (선택)",
        유저="특정 유저의 메시지만 필터링 (선택)",
        키워드="특정 키워드가 포함된 메시지만 필터링 (선택)",
    )
    @app_commands.choices(
        모드=[
            app_commands.Choice(name="🗃️ 관리 허브 패널 열기 (설정·제외채널·삭제된 채널 목록)", value="hub"),
            app_commands.Choice(name="💬 살아 있는 채널 실시간 추출 (history)", value="live"),
            app_commands.Choice(name="🗄️ 아카이브 추출 (삭제된 채널 포함)", value="archive"),
            app_commands.Choice(name="🔎 기존 감사로그 채널 역추출 (삭제·수정 기록)", value="audit"),
        ],
        형식=[
            app_commands.Choice(name="📄 텍스트 대화록 (.txt)", value="txt"),
            app_commands.Choice(name="💬 채팅기록만 (.txt · 순수 대화만)", value="chat_only"),
            app_commands.Choice(name="🧾 구조화 데이터 (.json)", value="json"),
        ],
    )
    @app_commands.guild_only()
    @app_commands.default_permissions(administrator=True)
    async def chat_history_cmd(
        self,
        interaction: discord.Interaction,
        모드: Optional[app_commands.Choice[str]] = None,
        채널: Optional[discord.abc.GuildChannel] = None,
        삭제된채널id: Optional[str] = None,
        형식: Optional[app_commands.Choice[str]] = None,
        개수: app_commands.Range[int, 10, 5000] = 500,
        기간일수: Optional[app_commands.Range[int, 1, 365]] = None,
        유저: Optional[discord.User] = None,
        키워드: Optional[str] = None,
    ):
        if not _is_strict_server_admin(interaction):
            await core.safe_send_response(
                interaction,
                content="❌ 이 기능은 **서버 관리자(Administrator)** 만 사용할 수 있습니다.",
                ephemeral=True,
            )
            return

        await core.safe_defer(interaction, ephemeral=True, thinking=True)
        mode_val = 모드.value if 모드 else "hub"
        fmt_val = 형식.value if 형식 else "txt"
        raw_del_id = (삭제된채널id or "").strip()
        target_cid = int(raw_del_id) if raw_del_id.isdigit() else (getattr(채널, "id", 0) or 0)
        if raw_del_id and not raw_del_id.isdigit():
            await interaction.followup.send("❌ `삭제된채널id`는 숫자 ID만 입력해 주세요.", ephemeral=True)
            return

        if mode_val == "hub":
            view = await _build_chat_archive_hub_view(interaction.guild, self)
            await core.send_v2(interaction.followup, embed=view.build_embed(), view=view, ephemeral=True, wait=True)
            return

        if mode_val == "live":
            live_ch = 채널 or (interaction.guild.get_channel_or_thread(target_cid) if target_cid and hasattr(interaction.guild, "get_channel_or_thread") else None) or interaction.channel
            await _export_live_channel_history(
                interaction,
                live_ch,
                limit=int(개수),
                days=int(기간일수) if 기간일수 else None,
                author_id=유저.id if 유저 else None,
                keyword=키워드,
                fmt=fmt_val,
            )
            return

        if mode_val == "archive":
            if not target_cid:
                await interaction.followup.send("❌ 아카이브에서 추출할 `채널` 또는 `삭제된채널id`를 지정해 주세요.", ephemeral=True)
                return
            await _export_archived_channel_history(
                interaction,
                self,
                channel_id=target_cid,
                channel_name=core.format_channel_display_name(채널) if 채널 else "",
                limit=int(개수),
                days=int(기간일수) if 기간일수 else None,
                author_id=유저.id if 유저 else None,
                keyword=키워드,
                fmt=fmt_val,
            )
            return

        if mode_val == "audit":
            if not target_cid and not (키워드 or "").strip():
                await interaction.followup.send("❌ 역추출할 `채널`, `삭제된채널id`, 또는 채널명을 `키워드`로 지정해 주세요.", ephemeral=True)
                return
            target_nm = core.format_channel_display_name(채널) if 채널 else ((키워드 or "").strip() if not target_cid else "")
            await _export_audit_log_reverse_extract(
                interaction,
                target_channel_id=target_cid,
                target_channel_name=target_nm,
                scan_limit=min(3000, max(50, int(개수))),
                fmt=fmt_val,
            )
            return

    @chat_history_cmd.autocomplete("삭제된채널id")
    async def chat_history_deleted_channel_autocomplete(
        self,
        interaction: discord.Interaction,
        current: str,
    ) -> list[app_commands.Choice[str]]:
        if not _is_strict_server_admin(interaction) or not interaction.guild:
            return []
        del_list = await _discover_deleted_channels(interaction.guild, self, limit=25)
        q = (current or "").strip().lower()
        choices: list[app_commands.Choice[str]] = []
        for ch in del_list:
            cid = int(ch["channel_id"])
            nm = str(ch.get("channel_name") or f"channel-{cid}")
            if q and q not in nm.lower() and q not in str(cid):
                continue
            msg_cnt = int(ch.get("message_count") or 0)
            info = f"아카이브 {msg_cnt:,}건" if msg_cnt > 0 else "감사로그 역추출"
            choices.append(
                app_commands.Choice(
                    name=f"🗑️ #{nm} ({info}) · {cid}"[:100],
                    value=str(cid),
                )
            )
            if len(choices) >= 25:
                break
        return choices

    @app_commands.command(name="메시지삭제", description="[서버 관리자 전용] 채널 메시지를 조건별(유저, 봇, 미디어, 키워드)로 선택하여 일괄 삭제합니다.")
    @app_commands.describe(
        개수="검사 및 삭제할 메시지 수 (1~1000개)",
        유저="(선택) 특정 유저가 작성한 메시지만 삭제",
        봇만="(선택) 봇이 작성한 메시지만 삭제",
        미디어만="(선택) 사진/영상/파일 등 첨부파일이 포함된 메시지만 삭제",
        키워드="(선택) 특정 단어나 문구가 포함된 메시지만 삭제"
    )
    @app_commands.default_permissions(administrator=True)
    async def purge_messages_cmd(
        self,
        interaction: discord.Interaction,
        개수: app_commands.Range[int, 1, 1000],
        유저: discord.User = None,
        봇만: bool = False,
        미디어만: bool = False,
        키워드: str = None
    ):
        if not interaction.guild or not interaction.user.guild_permissions.administrator:
            await core.safe_send_response(interaction, content="❌ 이 명령어는 **서버 관리자(Administrator)** 만 사용할 수 있습니다.", ephemeral=True)
            return

        if not isinstance(interaction.channel, (discord.TextChannel, discord.VoiceChannel, discord.Thread)):
            await core.safe_send_response(interaction, content="❌ 메시지 삭제가 가능한 텍스트 채널에서만 사용할 수 있습니다.", ephemeral=True)
            return

        await core.safe_defer(interaction, ephemeral=True)

        clean_keyword = 키워드.strip() if 키워드 and 키워드.strip() else None

        def check_msg(msg: discord.Message) -> bool:
            if 유저 and msg.author.id != 유저.id:
                return False
            if 봇만 and not msg.author.bot:
                return False
            if 미디어만 and not msg.attachments:
                return False
            if clean_keyword and clean_keyword.lower() not in msg.content.lower():
                return False
            return True

        try:
            deleted = await interaction.channel.purge(limit=개수, check=check_msg)
            deleted_cnt = len(deleted)

            cond_parts = []
            if 유저:
                cond_parts.append(f"• **작성 유저:** {유저.mention} (`{유저.display_name}`)")
            if 봇만:
                cond_parts.append("• **봇 메시지 전용:** `예`")
            if 미디어만:
                cond_parts.append("• **미디어/첨부파일 전용:** `예`")
            if clean_keyword:
                cond_parts.append(f"• **포함 키워드:** `{clean_keyword}`")

            cond_str = "\n".join(cond_parts) if cond_parts else "• **전체 메시지 (필터 없음)**"

            embed = discord.Embed(
                title="🧹 메시지 선택적 일괄 삭제 완료",
                description=(
                    f"📢 **채널:** {interaction.channel.mention}\n"
                    f"🗑️ **검사한 범위:** `{개수}개` 메시지 중 **`{deleted_cnt}개` 삭제 완료**\n\n"
                    f"📋 **적용된 필터 조건:**\n{cond_str}"
                ),
                color=discord.Color.from_rgb(0, 204, 221),
                timestamp=datetime.datetime.now(core.KST)
            )
            embed.set_footer(text=f"실행 관리자: {interaction.user.display_name}")

            await core.send_v2(interaction.followup, embed=embed, ephemeral=True)
        except discord.Forbidden:
            await interaction.followup.send("❌ 봇에게 `메시지 관리(Manage Messages)` 권한이 없어 메시지를 삭제할 수 없습니다.", ephemeral=True)
        except Exception as e:
            await interaction.followup.send(core.format_user_error(e, action="메시지 삭제 실행"), ephemeral=True)

    # ==========================================
    # 테마 5 - 2: /공지발송 [서버 관리자 전용] (가독성 & 디자인 극대화)
    # ==========================================
    @app_commands.command(name="공지발송", description="[관리자 전용] 템플릿과 미리보기를 지원하는 공지 발송 기능입니다.")
    @app_commands.describe(
        채널="공지를 게시할 텍스트 채널 (미지정 시 현재 채널)",
        중요도="공지 배지 및 분류",
        멘션="공지 알림 멘션 대상 (없음 / @everyone / @here)",
        테마색상="공지 임베드 색상",
        제목="공지 제목",
        내용="공지 본문 내용 (마크다운 지원)",
        배너이미지="하단에 첨부할 이미지 파일"
    )
    @app_commands.choices(중요도=[
        app_commands.Choice(name="📢 일반 공지", value="normal"),
        app_commands.Choice(name="🚨 필독 / 긴급 공지", value="urgent"),
        app_commands.Choice(name="🎉 이벤트 공지", value="event"),
        app_commands.Choice(name="🛠️ 점검 & 업데이트", value="update"),
        app_commands.Choice(name="📜 이용 수칙 & 규정", value="rules"),
        app_commands.Choice(name="🎁 보상 안내", value="reward")
    ])
    @app_commands.choices(멘션=[
        app_commands.Choice(name="🔕 멘션 없음 (조용히 게시)", value="none"),
        app_commands.Choice(name="🔔 @everyone (서버 전체 멘션)", value="everyone"),
        app_commands.Choice(name="💬 @here (온라인 멤버만 멘션)", value="here")
    ])
    @app_commands.choices(테마색상=[
        app_commands.Choice(name="💠 청록 (시그니처 민트)", value="cyan"),
        app_commands.Choice(name="🔷 로열블루 (클래식)", value="royal_blue"),
        app_commands.Choice(name="🌿 에메랄드그린 (안정감)", value="emerald"),
        app_commands.Choice(name="🌸 로즈핑크 (이벤트)", value="rose_pink"),
        app_commands.Choice(name="⭐ 골드옐로우 (점검/VIP)", value="gold"),
        app_commands.Choice(name="🌌 다크나이트 (모던 차콜)", value="dark_navy")
    ])
    @app_commands.default_permissions(administrator=True)
    async def announce_cmd(
        self,
        interaction: discord.Interaction,
        채널: discord.TextChannel = None,
        중요도: app_commands.Choice[str] = None,
        멘션: app_commands.Choice[str] = None,
        테마색상: app_commands.Choice[str] = None,
        제목: str = None,
        내용: str = None,
        배너이미지: discord.Attachment = None
    ):
        if not interaction.guild or not interaction.user.guild_permissions.administrator:
            await core.safe_send_response(interaction, "❌ 이 명령어는 **서버 관리자(Administrator)** 만 사용할 수 있습니다.", ephemeral=True)
            return

        target_ch = 채널 or interaction.channel
        badge_key = 중요도.value if 중요도 else "normal"
        mention_mode = 멘션.value if 멘션 else "none"
        color_key = 테마색상.value if 테마색상 else "cyan"
        banner_url = 배너이미지.url if 배너이미지 else None

        init_title = 제목.strip() if 제목 and 제목.strip() else "서버 공식 소식 및 안내사항"
        init_content = 내용.strip() if 내용 and 내용.strip() else (
            "안녕하세요, 서버 멤버 여러분!\n\n"
            "서버의 새로운 소식과 안내사항을 전달해 드립니다.\n"
            "하단의 **`[✏️ 내용/제목 수정]`** 버튼을 눌러 본문을 자유롭게 작성하시거나,\n"
            "**`[📋 추천 공지 템플릿 불러오기]`** 메뉴에서 정기 점검, 서버 규칙, 이벤트 템플릿을 선택하여 1초 만에 완성해 보세요!"
        )

        await core.safe_defer(interaction, ephemeral=True)
        preview_view = AnnouncementPreviewView(
            author=interaction.user,
            guild=interaction.guild,
            target_channel=target_ch,
            title=init_title,
            content=init_content,
            badge_key=badge_key,
            color_key=color_key,
            mention_mode=mention_mode,
            banner_url=banner_url
        )
        await core.send_v2(interaction.followup, content=preview_view.build_preview_content(),
            embed=preview_view.build_embed(),
            view=preview_view,
            ephemeral=True, wait=True)

    # ==========================================
    # 테마 5 - 4: /비활성유저조회 [서버 관리자 전용] (유령 멤버 탐지기)
    # ==========================================
    @app_commands.command(name="비활성유저조회", description="[서버 관리자 전용] 최근 N일간 활동(출석/채팅)이 없는 잠수/유령 멤버 목록과 리포트를 조회합니다.")
    @app_commands.describe(
        기준일수="비활성으로 판정할 최근 미활동 일수 (7일 / 14일 / 30일 / 60일 / 90일)"
    )
    @app_commands.choices(기준일수=[
        app_commands.Choice(name="⏳ 최근 7일 이상 미활동", value=7),
        app_commands.Choice(name="⏳ 최근 14일 이상 미활동", value=14),
        app_commands.Choice(name="⏳ 최근 30일 이상 미활동 (기본)", value=30),
        app_commands.Choice(name="⏳ 최근 60일 이상 미활동", value=60),
        app_commands.Choice(name="⏳ 최근 90일 이상 미활동", value=90)
    ])
    @app_commands.default_permissions(administrator=True)
    async def inactive_users_cmd(
        self,
        interaction: discord.Interaction,
        기준일수: app_commands.Choice[int] = None
    ):
        if not interaction.guild or not interaction.user.guild_permissions.administrator:
            await core.safe_send_response(interaction, "❌ 이 명령어는 **서버 관리자(Administrator)** 만 사용할 수 있습니다.", ephemeral=True)
            return

        await core.safe_defer(interaction, ephemeral=True)
        stats_cog = self.bot.get_cog("StatsCog") if hasattr(self.bot, "get_cog") else None
        if stats_cog and hasattr(stats_cog, "_flush_msg_stats"):
            try:
                await stats_cog._flush_msg_stats()
            except Exception:
                pass
        days_threshold = 기준일수.value if 기준일수 else 30
        data = await asyncio.to_thread(core.load_data)
        inactive_list, total_members = _scan_inactive_members(interaction.guild, data, days_threshold)

        view = InactiveUserListView(
            author=interaction.user,
            guild=interaction.guild,
            days_threshold=days_threshold,
            inactive_list=inactive_list,
            total_members=total_members
        )
        embed = view.build_embed()
        await core.send_v2(interaction.followup, embed=embed, view=view, ephemeral=True, wait=True)

    async def _execute_github_webhook(
        self,
        interaction: discord.Interaction,
        채널: Optional[discord.TextChannel] = None,
        역할멘션: Optional[discord.Role] = None,
        연동해제: bool = False,
        동작: Optional[str] = None
    ):
        if not interaction.guild:
            await core.safe_send_response(interaction, "❌ 이 명령어는 서버(길드)에서만 사용할 수 있습니다.", ephemeral=True)
            return

        if not await self.bot.is_bot_owner_user(interaction.user):
            await core.safe_send_response(
                interaction,
                "🚨 **권한 부족:** GitHub 연동 및 배포 알림 설정은 **👑 봇 주인(소유자)** 만 실행할 수 있습니다.",
                ephemeral=True,
            )
            return

        await core.safe_defer(interaction, ephemeral=True)

        # 1. 연동 해제 요청 처리
        if 연동해제 or (동작 and str(동작).lower() in ("disable", "off", "해제")):
            def _remove_wh(data: dict) -> bool:
                removed = core.remove_github_webhook_config(data, interaction.guild_id)
                return True if removed else core.skip_save(False)

            removed = await core.async_mutate_data(_remove_wh)
            if removed:
                await core.safe_send_response(interaction, "🛑 **이 서버의 GitHub 웹훅 알림 연동이 해제되었습니다.**", ephemeral=True)
            else:
                await core.safe_send_response(interaction, "ℹ️ 현재 설정된 GitHub 알림 채널이 없습니다.", ephemeral=True)
            return

        # 2. 연동 대상 채널 확인 (미지정 시 현재 채널)
        target_ch = 채널 or interaction.channel
        if not isinstance(target_ch, discord.TextChannel):
            await core.safe_send_response(interaction, "❌ 알림을 수신할 **텍스트 채널**을 올바르게 지정해 주세요.", ephemeral=True)
            return

        webhook_secret = (os.getenv("GITHUB_WEBHOOK_SECRET") or "").strip()
        bot_webhook_url = build_github_webhook_endpoint()
        missing_setup = []
        if not webhook_secret:
            missing_setup.append("봇 서버 `.env`의 `GITHUB_WEBHOOK_SECRET` 설정")
        if not bot_webhook_url:
            missing_setup.append("외부에서 접근 가능한 HTTPS 기반 `EXTERNAL_URL` 설정")
        if missing_setup:
            await core.safe_send_response(
                interaction,
                "⚠️ GitHub 웹훅 수신 준비가 완료되지 않았습니다.\n"
                + "\n".join(f"• {item}" for item in missing_setup)
                + "\n설정 후 봇을 재시작하고 `/깃허브연동`을 다시 실행해 주세요.",
                ephemeral=True,
            )
            return

        role_id = 역할멘션.id if 역할멘션 else None

        def _set_wh(data: dict):
            core.set_github_webhook_config(data, interaction.guild_id, target_ch.id, role_id)
            return len(core.get_github_webhook_configs(data))

        total_linked = await core.async_mutate_data(_set_wh)

        embed = discord.Embed(
            title="🚀 [👑 봇 주인 전용] GitHub 알림 채널 설정 완료",
            description=(
                f"• 📢 **수신 채널:** {target_ch.mention} (`#{core.format_channel_display_name(target_ch)}`)\n"
                f"• 👥 **멘션 역할:** {역할멘션.mention if 역할멘션 else '지정 안함'}\n"
                f"• 🌐 **연동 서버:** 총 `{total_linked}개` 채널\n\n"
                f"### 📋 GitHub Webhook 설정\n"
                f"• **Payload URL:** `{bot_webhook_url}`\n"
                "• **Content type:** `application/json`\n"
                "• **Secret:** 봇 서버 `.env`의 `GITHUB_WEBHOOK_SECRET`과 같은 값\n"
                "• **Events:** `Pushes`와 `Workflow runs`\n\n"
                "GitHub 저장소 > Settings > Webhooks에서 위 항목을 저장하세요. Discord 채널 웹훅 URL은 Payload URL로 사용할 수 없습니다."
            ),
            color=discord.Color.from_rgb(46, 204, 113),
            timestamp=datetime.datetime.now(core.KST)
        )
        embed.set_footer(text=f"총 {total_linked}개 채널 연동됨")

        view = GithubWebhookView(interaction.user, target_ch, self.bot, 역할멘션)
        await core.safe_send_response(interaction, embed=embed, view=view, ephemeral=True)

    @app_commands.command(
        name="깃허브연동",
        description="[봇 주인 전용] 현재 채널 또는 지정한 채널에 GitHub 푸시 및 Actions 배포 알림을 즉시 연동합니다."
    )
    @app_commands.describe(
        채널="(선택) 알림을 수신할 채널 (미입력 시 현재 채널로 즉시 연동)",
        역할멘션="(선택) 배포 알림 시 멘션할 역할 (예: @공지, @개발자 등)",
        연동해제="(선택) True 선택 시 이 서버의 GitHub 알림 연동을 해제합니다."
    )
    async def github_webhook_cmd(
        self,
        interaction: discord.Interaction,
        채널: Optional[discord.TextChannel] = None,
        역할멘션: Optional[discord.Role] = None,
        연동해제: bool = False,
        동작: Optional[str] = None
    ):
        await self._execute_github_webhook(interaction, 채널=채널, 역할멘션=역할멘션, 연동해제=연동해제, 동작=동작)

    # ==========================================
    # 1. 🔊 Voice (음성 채널 입장/퇴장/이동/화면공유/카메라/마이크/강제조치)
    # ==========================================
    @commands.Cog.listener()
    async def on_voice_state_update(self, member: discord.Member, before: discord.VoiceState, after: discord.VoiceState):
        if not member.guild:
            return
        is_bot_target = bool(getattr(member, "bot", False))
        has_server_voice_mod = (
            before.channel is not None
            and (bool(before.mute) != bool(after.mute) or bool(before.deaf) != bool(after.deaf))
        )
        if is_bot_target and not has_server_voice_mod:
            return
        data = core.get_cached_data_ro()
        if any(
            self._is_configured_log_channel(member.guild, data, getattr(state.channel, "id", None))
            for state in (before, after)
            if getattr(state, "channel", None) is not None
        ):
            return
        now_kst = datetime.datetime.now(core.KST)
        v_key = (member.guild.id, member.id)
        user_info = f"👤 **유저:** {member.mention} (`{member.display_name}` / **ID: `{member.id}`**)"

        # 1-A. Voice Join
        if not is_bot_target and before.channel is None and after.channel is not None:
            if len(self._voice_join_times) >= 2000 and v_key not in self._voice_join_times:
                cutoff = now_kst - datetime.timedelta(hours=48)
                stale = [k for k, dt in self._voice_join_times.items() if dt < cutoff]
                for k in stale:
                    self._voice_join_times.pop(k, None)
                if len(self._voice_join_times) >= 2000:
                    oldest_k = next(iter(self._voice_join_times), None)
                    if oldest_k is not None:
                        self._voice_join_times.pop(oldest_k, None)
            self._voice_join_times[v_key] = now_kst
            ch = self._get_log_channel(member.guild, data, category_key="voice", sub_event_key="voice_join")
            if ch:
                ch_cnt = len(getattr(after.channel, "members", []) or [])
                embed = discord.Embed(
                    title="🔊 음성 채널 입장",
                    description=(
                        f"{user_info}\n"
                        f"📢 **입장 채널:** {after.channel.mention} (`#{core.format_channel_display_name(after.channel)}` · 현재 `{ch_cnt}명`)"
                    ),
                    color=discord.Color.green(),
                    timestamp=now_kst,
                )
                embed.set_thumbnail(url=member.display_avatar.url if hasattr(member, "display_avatar") else None)
                try:
                    await ch.send(embed=embed)
                except Exception:
                    pass

        # 1-B. Voice Leave (with stay duration)
        elif not is_bot_target and before.channel is not None and after.channel is None:
            joined_dt = self._voice_join_times.pop(v_key, None)
            dur_line = ""
            if joined_dt:
                dur_str = self._format_duration_kr((now_kst - joined_dt).total_seconds())
                dur_line = f"\n⏱️ **통화 체류 시간:** `{dur_str}`"
            ch = self._get_log_channel(member.guild, data, category_key="voice", sub_event_key="voice_leave")
            if ch:
                embed = discord.Embed(
                    title="🔇 음성 채널 퇴장",
                    description=(
                        f"{user_info}\n"
                        f"📢 **퇴장 채널:** {before.channel.mention} (`#{core.format_channel_display_name(before.channel)}`)"
                        f"{dur_line}"
                    ),
                    color=discord.Color.red(),
                    timestamp=now_kst,
                )
                embed.set_thumbnail(url=member.display_avatar.url if hasattr(member, "display_avatar") else None)
                try:
                    await ch.send(embed=embed)
                except Exception:
                    pass

        # 1-C. Voice Move
        elif not is_bot_target and before.channel is not None and after.channel is not None and before.channel.id != after.channel.id:
            ch = self._get_log_channel(member.guild, data, category_key="voice", sub_event_key="voice_move")
            if ch:
                embed = discord.Embed(
                    title="🔄 음성 채널 이동",
                    description=(
                        f"{user_info}\n"
                        f"🔴 **이전 채널:** {before.channel.mention} (`#{core.format_channel_display_name(before.channel)}`)\n"
                        f"🟢 **이동 채널:** {after.channel.mention} (`#{core.format_channel_display_name(after.channel)}`)"
                    ),
                    color=discord.Color.blue(),
                    timestamp=now_kst,
                )
                embed.set_thumbnail(url=member.display_avatar.url if hasattr(member, "display_avatar") else None)
                try:
                    await ch.send(embed=embed)
                except Exception:
                    pass

        # 1-D. 음성 채널 내 상태 변경 (미디어/발언)
        if not is_bot_target and before.channel is not None and after.channel is not None:
            same_channel = before.channel.id == after.channel.id

            # 화면 공유(Go Live) & 카메라 비디오 & 스테이지 발언권 -> voice.voice_stream
            if same_channel:
                stream_changes = []
                if bool(before.self_stream) != bool(after.self_stream):
                    stream_changes.append(
                        "📺 **화면 공유(Go Live):** `🟢 방송 시작`" if after.self_stream else "📺 **화면 공유(Go Live):** `🔴 방송 종료`"
                    )
                if bool(before.self_video) != bool(after.self_video):
                    stream_changes.append(
                        "📷 **카메라 비디오:** `🟢 카메라 켬`" if after.self_video else "📷 **카메라 비디오:** `🔴 카메라 끔`"
                    )
                suppress_changed = getattr(before, "suppress", False) != getattr(after, "suppress", False)
                if suppress_changed:
                    stream_changes.append(
                        "🎤 **스테이지 발언권:** `🟢 발언자 승격`" if not after.suppress else "🎤 **스테이지 발언권:** `⚪ 청중 전환`"
                    )
                if stream_changes:
                    ch_stream = self._get_log_channel(member.guild, data, category_key="voice", sub_event_key="voice_stream")
                    if ch_stream:
                        sup_mod_line = ""
                        if suppress_changed:
                            sup_entry = await self._fetch_recent_audit_entry(
                                member.guild,
                                discord.AuditLogAction.member_update,
                                target_id=member.id,
                                max_age_sec=12.0,
                                expected_after={"suppress": bool(getattr(after, "suppress", False))},
                                retry_delays=(0.35,),
                                consume=True,
                            )
                            sup_actor_str, sup_actor_id = self._format_audit_actor(member.guild, sup_entry)
                            if sup_actor_str and sup_actor_id != member.id:
                                sup_mod_line = f"\n👮 **조치 관리자:** {sup_actor_str}"
                                if getattr(sup_entry, "reason", None):
                                    sup_mod_line += f"\n💬 **상세 사유:** `{sup_entry.reason}`"
                        embed = discord.Embed(
                            title="📺 음성 채널 미디어/발언 상태 변경",
                            description=(
                                f"{user_info}\n"
                                f"📢 **음성 채널:** {after.channel.mention} (`#{core.format_channel_display_name(after.channel)}`)"
                                f"{sup_mod_line}\n"
                                + "\n".join(stream_changes)
                            ),
                            color=discord.Color.teal(),
                            timestamp=now_kst,
                        )
                        embed.set_thumbnail(url=member.display_avatar.url if hasattr(member, "display_avatar") else None)
                        try:
                            await ch_stream.send(embed=embed)
                        except Exception:
                            pass

            # 개인 마이크/헤드셋 상태 변경은 일반 유저 전용 (아래 서버 강제 음소거는 퇴장 동시 발생 및 봇 대상 포함)

        # 1-E. 서버 관리자 강제 마이크/헤드셋 음소거 적용·해제 -> mod_admin.voice_mod (채널 이동·퇴장 동시 발생 포함)
        if before.channel is not None:
            expected_after: dict[str, bool] = {}
            mute_change: tuple[bool | None, bool] | None = None
            deaf_change: tuple[bool | None, bool] | None = None
            if bool(before.mute) != bool(after.mute):
                expected_after["mute"] = bool(after.mute)
                mute_change = (bool(before.mute), bool(after.mute))
            if bool(before.deaf) != bool(after.deaf):
                expected_after["deaf"] = bool(after.deaf)
                deaf_change = (bool(before.deaf), bool(after.deaf))
            if mute_change is not None or deaf_change is not None:
                ch_vmod = self._get_log_channel(member.guild, data, category_key="mod_admin", sub_event_key="voice_mod")
                if ch_vmod:
                    audit_entry = await self._fetch_recent_audit_entry(
                        member.guild,
                        discord.AuditLogAction.member_update,
                        target_id=member.id,
                        max_age_sec=18.0,
                        expected_after=expected_after,
                        retry_delays=(0.4, 0.8, 1.2),
                        consume=True,
                    )
                    actor_str, actor_id = await self._resolve_audit_actor_async(member.guild, audit_entry)
                    me_perms = getattr(getattr(member.guild, "me", None), "guild_permissions", None)
                    has_audit_perm = bool(me_perms and getattr(me_perms, "view_audit_log", False))
                    target_plain = f"{member.mention} (`{member.display_name}` / **ID: `{member.id}`**)"
                    embed = self._build_server_voice_mod_embed(
                        target_user_str=target_plain,
                        target_id=member.id,
                        target_avatar_url=getattr(getattr(member, "display_avatar", None), "url", None),
                        channel=after.channel or before.channel,
                        actor_str=actor_str,
                        actor_id=actor_id,
                        reason=getattr(audit_entry, "reason", None) if audit_entry is not None else None,
                        has_audit_perm=has_audit_perm,
                        mute_change=mute_change,
                        deaf_change=deaf_change,
                        after_mute_state=bool(after.mute),
                        after_deaf_state=bool(after.deaf),
                        now_kst=now_kst,
                    )
                    if len(self._recent_voice_mod_logs) >= 500:
                        self._recent_voice_mod_logs.clear()
                    self._recent_voice_mod_logs[(member.guild.id, member.id)] = time.monotonic()
                    try:
                        await ch_vmod.send(embed=embed)
                    except Exception:
                        pass

        # 1-F. 개인 마이크/헤드셋 상태 변경 (기본 OFF, 유저가 상세설정에서 켰을 때만 작동) -> voice.voice_state
        if not is_bot_target and before.channel is not None and after.channel is not None:
            same_channel = before.channel.id == after.channel.id
            if same_channel:
                self_state_changes = []
                if bool(before.self_mute) != bool(after.self_mute):
                    self_state_changes.append("🎙️ **개인 마이크:** `음소거 켜짐`" if after.self_mute else "🎙️ **개인 마이크:** `음소거 해제`")
                if bool(before.self_deaf) != bool(after.self_deaf):
                    self_state_changes.append("🎧 **개인 헤드셋:** `소리 끔(Deaf)`" if after.self_deaf else "🎧 **개인 헤드셋:** `소리 켬`")
                if self_state_changes:
                    ch_vstate = self._get_log_channel(member.guild, data, category_key="voice", sub_event_key="voice_state")
                    if ch_vstate:
                        embed = discord.Embed(
                            title="🎙️ 음성 개인 마이크/헤드셋 상태 변경",
                            description=(
                                f"{user_info}\n"
                                f"📢 **음성 채널:** {after.channel.mention}\n"
                                + "\n".join(self_state_changes)
                            ),
                            color=discord.Color.light_grey(),
                            timestamp=now_kst,
                        )
                        try:
                            await ch_vstate.send(embed=embed)
                        except Exception:
                            pass

    def _format_attachments(self, attachments: list[discord.Attachment]) -> tuple[str, str | None]:
        if not attachments:
            return "", None
        lines = []
        img_url = None
        for att in attachments:
            lines.append(f"• [{att.filename}]({att.url}) (`{att.size // 1024} KB`)")
            if not img_url and att.content_type and att.content_type.startswith("image/"):
                img_url = att.url
            elif not img_url and any(att.filename.lower().endswith(ext) for ext in (".png", ".jpg", ".jpeg", ".webp", ".gif")):
                img_url = att.url
        return "\n".join(lines), img_url

    # ==========================================
    # 2. 💬 Messages (삭제, 비캐시 삭제, 수정, 고정/해제, 대량삭제, 투표 Poll)
    # ==========================================
    @commands.Cog.listener()
    async def on_message(self, message: discord.Message):
        if not message.guild:
            return
        is_bot_or_wh = self._is_bot_or_webhook_message(message)
        data = core.get_cached_data_ro()
        ch_obj = getattr(message, "channel", None)
        ch_id = getattr(ch_obj, "id", None)
        parent_obj = getattr(ch_obj, "parent", None)
        parent_id = getattr(parent_obj, "id", None)
        ch_cat_id = getattr(ch_obj, "category_id", None)
        parent_cat_id = getattr(parent_obj, "category_id", None)
        if chat_archive_core.is_channel_archived(
            message.guild.id,
            ch_id,
            parent_id,
            data,
            is_bot=is_bot_or_wh,
            category_id=ch_cat_id,
            parent_category_id=parent_cat_id,
        ):
            arch_cfg = chat_archive_core.get_archive_config(data, message.guild.id)
            author = getattr(message, "author", None)
            atts = [
                f"{getattr(a, 'filename', 'file')} ({getattr(a, 'url', '')})".strip()
                for a in (getattr(message, "attachments", None) or [])
            ]
            stks = [str(getattr(s, "name", s)) for s in (getattr(message, "stickers", None) or [])]
            emb_parts = []
            for emb in (getattr(message, "embeds", None) or [])[:3]:
                et = getattr(emb, "title", None) or ""
                ed = getattr(emb, "description", None) or ""
                if et or ed:
                    emb_parts.append(f"{et}: {ed[:120]}".strip(": "))
            ref = getattr(message, "reference", None)
            created_dt = getattr(message, "created_at", None)
            created_ts = int(created_dt.timestamp()) if created_dt and hasattr(created_dt, "timestamp") else int(time.time())
            try:
                await asyncio.to_thread(
                    chat_archive_core.record_message,
                    guild_id=message.guild.id,
                    channel_id=ch_id,
                    channel_name=core.format_channel_display_name(ch_obj),
                    parent_id=parent_id,
                    message_id=message.id,
                    author_id=getattr(author, "id", 0) or 0,
                    author_name=getattr(author, "name", "") or "",
                    author_display_name=getattr(author, "display_name", getattr(author, "name", "")) or "",
                    is_bot=is_bot_or_wh,
                    content=getattr(message, "content", "") or "",
                    attachments=atts,
                    stickers=stks,
                    embeds_summary=" | ".join(emb_parts),
                    reply_to_id=getattr(ref, "message_id", None) if ref else None,
                    created_at=created_ts,
                    retention_days=arch_cfg["retention_days"],
                    max_messages=arch_cfg["max_messages_per_guild"],
                )
            except Exception as arch_err:
                print(f"⚠️ [채팅 아카이브 저장 예외] {type(arch_err).__name__}: {arch_err}", flush=True)
        if is_bot_or_wh:
            self._record_bot_message_id(getattr(message, "id", None))
            return
        snap = self._cache_message_snapshot(message)
        if snap and self._is_message_audit_snapshot_needed(message.guild, data, ch_id):
            try:
                await asyncio.to_thread(chat_archive_core.upsert_audit_snapshot, snap)
            except Exception as snap_err:
                print(f"⚠️ [감사 스냅샷 저장 예외] {type(snap_err).__name__}: {snap_err}", flush=True)
        poll = getattr(message, "poll", None)
        if poll is None:
            return
        if self._is_configured_log_channel(message.guild, data, ch_id):
            return
        ch = self._get_log_channel(message.guild, data, category_key="messages", sub_event_key="message_poll")
        if not ch:
            return

        question_obj = getattr(poll, "question", None)
        q_text = getattr(question_obj, "text", None) if hasattr(question_obj, "text") else str(question_obj or "*(질문 없음)*")
        answers = getattr(poll, "answers", []) or []
        ans_lines = []
        for idx, ans in enumerate(answers[:10], start=1):
            a_txt = getattr(ans, "text", None) or str(ans)
            a_emj = getattr(ans, "emoji", None)
            emj_prefix = f"{a_emj} " if a_emj else ""
            ans_lines.append(f"`{idx}.` {emj_prefix}**{a_txt}**")

        multi_str = "복수 선택 허용" if getattr(poll, "multiple", False) else "단일 선택"
        exp_dt = getattr(poll, "expires_at", None)
        exp_str = f"<t:{int(exp_dt.timestamp())}:F> (<t:{int(exp_dt.timestamp())}:R>)" if exp_dt else "마감 시각 미정"

        embed = discord.Embed(
            title="📊 투표(Poll) 생성",
            description=(
                f"👤 **작성자:** {message.author.mention} (`{message.author.display_name}` / **ID: `{message.author.id}`**)\n"
                f"📢 **채널:** {message.channel.mention} · [🔗 투표 바로가기]({message.jump_url})\n"
                f"⚙️ **방식:** `{multi_str}` · ⏰ **마감:** {exp_str}\n\n"
                f"❓ **투표 질문:** **{q_text}**\n"
                + ("\n".join(ans_lines) if ans_lines else "• *(선택지 없음)*")
            ),
            color=discord.Color.from_rgb(88, 101, 242),
            timestamp=datetime.datetime.now(core.KST),
        )
        embed.set_thumbnail(url=message.author.display_avatar.url if hasattr(message.author, "display_avatar") else None)
        try:
            await ch.send(embed=embed)
        except Exception:
            pass

    @commands.Cog.listener()
    async def on_message_delete(self, message: discord.Message):
        if not message.guild:
            return
        self._remember_bounded_id(self._handled_deleted_msg_ids, message.id, cap=5000)
        snap = self._recent_messages.pop(message.id, None)
        if self._is_bot_or_webhook_message(message) or message.id in self._bot_message_ids:
            self._bot_message_ids.pop(message.id, None)
            return
        if core.consume_suppressed_delete_log(message.id):
            try:
                await asyncio.to_thread(chat_archive_core.delete_audit_snapshots, [message.id])
            except Exception:
                pass
            return

        data = core.get_cached_data_ro()
        ch_id = getattr(message.channel, "id", None)
        if chat_archive_core.get_archive_config(data, message.guild.id)["enabled"]:
            try:
                await asyncio.to_thread(chat_archive_core.mark_messages_deleted, [message.id])
            except Exception:
                pass
        if snap is None:
            try:
                snap = await asyncio.to_thread(chat_archive_core.get_audit_snapshot, message.id)
            except Exception:
                snap = None
        try:
            await asyncio.to_thread(chat_archive_core.delete_audit_snapshots, [message.id])
        except Exception:
            pass
        if self._is_configured_log_channel(message.guild, data, ch_id):
            return
        ch = self._get_log_channel(message.guild, data, category_key="messages", sub_event_key="message_delete")
        if not ch:
            return

        raw_content = message.content or (snap.get("content", "") if snap else "")
        content_str = _escape_codeblock_text(raw_content) if raw_content else "*(텍스트 내용 없음)*"

        att_str, img_url = self._format_attachments(getattr(message, "attachments", []) or [])
        if not att_str and snap:
            att_str = snap.get("att_str", "")
            img_url = snap.get("img_url")
        att_section = f"\n\n📎 **삭제된 첨부파일 및 미디어:**\n{att_str}" if att_str else ""

        extra_meta_lines = []
        created_at = getattr(message, "created_at", None)
        created_unix = int(created_at.timestamp()) if created_at and hasattr(created_at, "timestamp") else (snap.get("created_unix") if snap else None)
        if created_unix:
            extra_meta_lines.append(f"🕒 **원본 작성 시각:** <t:{created_unix}:F> (<t:{created_unix}:R>)")

        ref = getattr(message, "reference", None)
        ref_msg_id = getattr(ref, "message_id", None) if ref else (snap.get("ref_message_id") if snap else None)
        if ref_msg_id:
            extra_meta_lines.append(f"↩️ **답장 대상 메시지 ID:** `{ref_msg_id}`")

        # 감사 로그에서 관리자가 타인의 메시지를 삭제했는지 및 사유 조회
        del_entry = await self._fetch_recent_audit_entry(
            message.guild,
            discord.AuditLogAction.message_delete,
            target_id=message.author.id,
            max_age_sec=12.0,
            extra_channel_id=ch_id,
        )
        if del_entry and del_entry.user:
            extra_meta_lines.append(
                f"👮 **삭제 실행자:** {del_entry.user.mention} (`{del_entry.user}` / **ID: `{del_entry.user.id}`**)"
            )
            extra_meta_lines.append(f"💬 **상세 사유:** `{del_entry.reason or '관리자 메시지 삭제 (사유 미입력)'}`")
        else:
            extra_meta_lines.append("👮 **삭제 실행자:** 작성자 본인 (또는 시스템)")

        extra_content_lines = []
        stickers = [f"`{getattr(s, 'name', str(s))}`" for s in (getattr(message, "stickers", None) or [])] or (snap.get("stickers", []) if snap else [])
        if stickers:
            extra_content_lines.append(f"🏷️ **삭제된 스티커:** {', '.join(stickers)}")

        poll = getattr(message, "poll", None)
        poll_q = None
        if poll is not None:
            q_obj = getattr(poll, "question", None)
            poll_q = getattr(q_obj, "text", None) if hasattr(q_obj, "text") else str(q_obj or "")
        elif snap:
            poll_q = snap.get("poll_question")
        if poll_q:
            extra_content_lines.append(f"📊 **삭제된 투표 질문:** `{poll_q}`")

        embeds_summary = []
        for emb in (getattr(message, "embeds", None) or [])[:3]:
            e_title = getattr(emb, "title", None) or ""
            e_desc = getattr(emb, "description", None) or ""
            if e_title or e_desc:
                embeds_summary.append(f"{e_title}: {e_desc[:300]}".strip(": "))
        if not embeds_summary and snap:
            embeds_summary = snap.get("embeds_summary", [])
        if embeds_summary:
            extra_content_lines.append(f"🗂️ **포함됐던 임베드:** `{' / '.join(embeds_summary)}`")

        meta_block = ("\n" + "\n".join(extra_meta_lines)) if extra_meta_lines else ""
        extra_content_block = ("\n" + "\n".join(extra_content_lines)) if extra_content_lines else ""

        embed = discord.Embed(
            title="🗑️ 메시지 삭제",
            description=(
                f"👤 **작성자:** {message.author.mention} (`{message.author.display_name}` / **ID: `{message.author.id}`**)\n"
                f"📢 **채널:** {message.channel.mention} (**메시지 ID: `{message.id}`**)"
                f"{meta_block}\n\n"
                f"📝 **삭제된 내용 원본:**\n```text\n{content_str}\n```"
                f"{extra_content_block}"
                f"{att_section}"
            ),
            color=discord.Color.red(),
            timestamp=datetime.datetime.now(core.KST),
        )
        if img_url:
            embed.set_image(url=img_url)
        embed.set_thumbnail(url=message.author.display_avatar.url if hasattr(message.author, "display_avatar") else None)
        try:
            await ch.send(embed=embed)
        except Exception as send_err:
            print(f"⚠️ [메시지 삭제 로그 전송 예외] {type(send_err).__name__}: {send_err}", flush=True)

    @commands.Cog.listener()
    async def on_raw_message_delete(self, payload: discord.RawMessageDeleteEvent):
        """캐시에서 밀려났거나 봇 재시작 이전의 일반 유저 메시지가 삭제되었을 때 RAM·SQLite 스냅샷/감사로그로 복원합니다."""
        if not payload.guild_id:
            return
        if payload.message_id in self._handled_deleted_msg_ids:
            self._handled_deleted_msg_ids.pop(payload.message_id, None)
            return
        if payload.message_id in self._bot_message_ids:
            self._bot_message_ids.pop(payload.message_id, None)
            self._recent_messages.pop(payload.message_id, None)
            return
        if payload.cached_message is not None:
            if self._is_bot_or_webhook_message(payload.cached_message):
                self._recent_messages.pop(payload.message_id, None)
            return
        snap = self._recent_messages.pop(payload.message_id, None)
        if core.consume_suppressed_delete_log(payload.message_id):
            try:
                await asyncio.to_thread(chat_archive_core.delete_audit_snapshots, [payload.message_id])
            except Exception:
                pass
            return

        guild = self.bot.get_guild(payload.guild_id)
        if not guild:
            return
        data = core.get_cached_data_ro()
        if chat_archive_core.get_archive_config(data, guild.id)["enabled"]:
            try:
                await asyncio.to_thread(chat_archive_core.mark_messages_deleted, [payload.message_id])
            except Exception:
                pass
        if snap is None:
            try:
                snap = await asyncio.to_thread(chat_archive_core.get_audit_snapshot, payload.message_id)
            except Exception:
                snap = None
        try:
            await asyncio.to_thread(chat_archive_core.delete_audit_snapshots, [payload.message_id])
        except Exception:
            pass

        if snap and snap.get("is_bot"):
            return

        if self._is_configured_log_channel(guild, data, payload.channel_id):
            return
        ch = self._get_log_channel(guild, data, category_key="messages", sub_event_key="message_delete")
        if not ch:
            return

        created_unix = (
            snap.get("created_unix")
            if snap and snap.get("created_unix")
            else int(((int(payload.message_id) >> 22) + 1420070400000) // 1000)
        )
        author_id = snap.get("author_id") if snap else None
        if author_id and self.bot and getattr(self.bot, "user", None) and author_id == self.bot.user.id:
            return
        member_obj = guild.get_member(author_id) if author_id else None
        if member_obj and getattr(member_obj, "bot", False):
            return

        del_entry = await self._fetch_recent_audit_entry(
            guild,
            discord.AuditLogAction.message_delete,
            target_id=author_id,
            max_age_sec=12.0,
            extra_channel_id=payload.channel_id,
        )
        if del_entry and getattr(getattr(del_entry, "target", None), "bot", False):
            return

        # 스냅샷이 없는 경우: 봇 기동 이후 작성된 메시지이면서 관리자 삭제 감사로그도 없다면 봇/웹훅/제외 메시지일 가능성이 높으므로 오탐 방지
        if snap is None and del_entry is None and created_unix >= int(self._started_at_ts) + 5:
            return

        target_ch = guild.get_channel_or_thread(payload.channel_id) if hasattr(guild, "get_channel_or_thread") else guild.get_channel(payload.channel_id)
        ch_mention = target_ch.mention if target_ch else f"<#{payload.channel_id}>"

        mod_lines = []
        if del_entry and del_entry.user:
            mod_lines.append(f"👮 **삭제 실행자:** {del_entry.user.mention} (`{del_entry.user}` / **ID: `{del_entry.user.id}`**)")
            mod_lines.append(f"💬 **상세 사유:** `{del_entry.reason or '관리자 메시지 삭제 (사유 미입력)'}`")
        else:
            mod_lines.append("👮 **삭제 실행자:** 작성자 본인 (또는 시스템)")
        mod_block = "\n" + "\n".join(mod_lines)

        author_avatar_url = snap.get("author_avatar") if snap else None
        if snap:
            author_line = f"👤 **작성자:** {snap['author_mention']} (`{snap['author_display_name']}` / **ID: `{snap['author_id']}`**)"
            raw_content = snap.get("content", "")
            content_str = _escape_codeblock_text(raw_content) if raw_content else "*(텍스트 내용 없음)*"
            att_str = snap.get("att_str", "")
            att_section = f"\n\n📎 **삭제된 첨부파일 및 미디어:**\n{att_str}" if att_str else ""
            extra_lines = []
            if snap.get("ref_message_id"):
                extra_lines.append(f"↩️ **답장 대상 메시지 ID:** `{snap['ref_message_id']}`")
            if snap.get("stickers"):
                extra_lines.append(f"🏷️ **삭제된 스티커:** {', '.join(snap['stickers'])}")
            if snap.get("poll_question"):
                extra_lines.append(f"📊 **삭제된 투표 질문:** `{snap['poll_question']}`")
            if snap.get("embeds_summary"):
                extra_lines.append(f"🗂️ **포함됐던 임베드:** `{' / '.join(snap['embeds_summary'])}`")
            extra_block = ("\n" + "\n".join(extra_lines)) if extra_lines else ""
            img_url = snap.get("img_url")
        else:
            t_user = getattr(del_entry, "target", None) if del_entry else None
            if t_user is not None and getattr(t_user, "id", None):
                t_disp = getattr(t_user, "display_name", getattr(t_user, "name", str(t_user)))
                t_mention = getattr(t_user, "mention", f"<@{t_user.id}>")
                author_line = f"👤 **작성자:** {t_mention} (`{t_disp}` / **ID: `{t_user.id}`**)"
                if hasattr(t_user, "display_avatar") and getattr(t_user, "display_avatar", None):
                    author_avatar_url = t_user.display_avatar.url
            else:
                author_line = "👤 **작성자:** *(오래된 메시지로 작성자 캐시 만료)*"
            content_str = "*(장기 경과 또는 봇 재시작 이전 메시지로 원본 내용을 복원할 수 없습니다)*"
            att_section = ""
            extra_block = ""
            img_url = None

        embed = discord.Embed(
            title="🗑️ 메시지 삭제",
            description=(
                f"{author_line}\n"
                f"📢 **채널:** {ch_mention} (**메시지 ID: `{payload.message_id}`**)\n"
                f"🕒 **원본 작성 시각:** <t:{created_unix}:F> (<t:{created_unix}:R>)"
                f"{mod_block}\n\n"
                f"📝 **삭제된 내용 원본:**\n```text\n{content_str}\n```"
                f"{extra_block}"
                f"{att_section}"
            ),
            color=discord.Color.red(),
            timestamp=datetime.datetime.now(core.KST),
        )
        if img_url:
            embed.set_image(url=img_url)
        if author_avatar_url:
            embed.set_thumbnail(url=author_avatar_url)
        try:
            await ch.send(embed=embed)
        except Exception as send_err:
            print(f"⚠️ [비캐시 메시지 삭제 로그 전송 예외] {type(send_err).__name__}: {send_err}", flush=True)

    @commands.Cog.listener()
    async def on_message_edit(self, before: discord.Message, after: discord.Message):
        if not before.guild:
            return
        data = core.get_cached_data_ro()
        edit_ch_obj = after.channel
        edit_ch_id = getattr(edit_ch_obj, "id", None)
        if self._is_bot_or_webhook_message(after):
            self._record_bot_message_id(getattr(after, "id", None))
        else:
            snap = self._cache_message_snapshot(after)
            if snap and self._is_message_audit_snapshot_needed(before.guild, data, edit_ch_id):
                try:
                    await asyncio.to_thread(chat_archive_core.upsert_audit_snapshot, snap)
                except Exception:
                    pass
        edit_parent_obj = getattr(edit_ch_obj, "parent", None)
        edit_parent_id = getattr(edit_parent_obj, "id", None)
        edit_cat_id = getattr(edit_ch_obj, "category_id", None)
        edit_parent_cat_id = getattr(edit_parent_obj, "category_id", None)
        if chat_archive_core.is_channel_archived(
            before.guild.id,
            edit_ch_id,
            edit_parent_id,
            data,
            is_bot=self._is_bot_or_webhook_message(after),
            category_id=edit_cat_id,
            parent_category_id=edit_parent_cat_id,
        ):
            edit_atts = [
                f"{getattr(a, 'filename', 'file')} ({getattr(a, 'url', '')})".strip()
                for a in (getattr(after, "attachments", None) or [])
            ]
            edit_emb_parts = []
            for emb in (getattr(after, "embeds", None) or [])[:3]:
                et = getattr(emb, "title", None) or ""
                ed = getattr(emb, "description", None) or ""
                if et or ed:
                    edit_emb_parts.append(f"{et}: {ed[:120]}".strip(": "))
            try:
                await asyncio.to_thread(
                    chat_archive_core.mark_message_edited,
                    after.id,
                    getattr(after, "content", "") or "",
                    attachments=edit_atts,
                    embeds_summary=" | ".join(edit_emb_parts),
                )
            except Exception:
                pass
        if self._is_configured_log_channel(before.guild, data, getattr(before.channel, "id", None)):
            return

        # 2-A. 메시지 고정 / 고정 해제 감지 (봇 메시지도 고정이 가능하므로 봇 필터보다 먼저 체크)
        if getattr(before, "pinned", False) != getattr(after, "pinned", False):
            ch_pin = self._get_log_channel(before.guild, data, category_key="messages", sub_event_key="message_pin")
            if ch_pin:
                is_pinned = bool(after.pinned)
                pin_title = "📌 메시지 고정됨" if is_pinned else "📍 메시지 고정 해제됨"
                pin_act = discord.AuditLogAction.message_pin if is_pinned else discord.AuditLogAction.message_unpin
                pin_entry = await self._fetch_recent_audit_entry(
                    before.guild, pin_act, max_age_sec=12.0, extra_channel_id=getattr(after.channel, "id", None)
                )
                mod_line = ""
                if pin_entry and pin_entry.user:
                    mod_line = (
                        f"\n👮 **실행 관리자:** {pin_entry.user.mention} (`{pin_entry.user}`)"
                        + (f"\n💬 **상세 사유:** `{pin_entry.reason}`" if pin_entry.reason else "")
                    )
                preview = _escape_codeblock_text(after.content) if after.content else "*(텍스트 내용 없음)*"
                embed = discord.Embed(
                    title=pin_title,
                    description=(
                        f"👤 **메시지 작성자:** {after.author.mention} (`{after.author.display_name}` / **ID: `{after.author.id}`**)\n"
                        f"📢 **채널:** {after.channel.mention} · [🔗 메시지 바로가기]({after.jump_url})"
                        f"{mod_line}\n\n"
                        f"📝 **메시지 내용:**\n```text\n{preview}\n```"
                    ),
                    color=discord.Color.teal() if is_pinned else discord.Color.greyple(),
                    timestamp=datetime.datetime.now(core.KST),
                )
                try:
                    await ch_pin.send(embed=embed)
                except Exception:
                    pass

        # 2-B. 투표(Poll) 마감 및 최종 결과 집계 감지
        b_poll = getattr(before, "poll", None)
        a_poll = getattr(after, "poll", None)
        if a_poll is not None:
            b_fin = bool(getattr(b_poll, "is_finalized", getattr(b_poll, "is_finalised", False))) if b_poll else False
            a_fin = bool(getattr(a_poll, "is_finalized", getattr(a_poll, "is_finalised", False)))
            if not b_fin and a_fin:
                ch_poll = self._get_log_channel(before.guild, data, category_key="messages", sub_event_key="message_poll")
                if ch_poll:
                    q_obj = getattr(a_poll, "question", None)
                    q_text = getattr(q_obj, "text", None) if hasattr(q_obj, "text") else str(q_obj or "*(질문 없음)*")
                    total_v = getattr(a_poll, "total_votes", 0) or 0
                    res_lines = []
                    for idx, ans in enumerate(getattr(a_poll, "answers", []) or [], start=1):
                        a_txt = getattr(ans, "text", None) or str(ans)
                        v_cnt = getattr(ans, "vote_count", 0) or 0
                        res_lines.append(f"`{idx}.` **{a_txt}** — `{v_cnt}표`")
                    embed = discord.Embed(
                        title="📊 투표(Poll) 마감 및 최종 결과",
                        description=(
                            f"👤 **작성자:** {after.author.mention} (`{after.author.display_name}` / **ID: `{after.author.id}`**)\n"
                            f"📢 **채널:** {after.channel.mention} · [🔗 투표 바로가기]({after.jump_url})\n"
                            f"🗳️ **총 투표수:** **`{total_v}표`**\n\n"
                            f"❓ **투표 질문:** **{q_text}**\n"
                            + ("\n".join(res_lines) if res_lines else "• *(집계된 항목 없음)*")
                        ),
                        color=discord.Color.teal(),
                        timestamp=datetime.datetime.now(core.KST),
                    )
                    try:
                        await ch_poll.send(embed=embed)
                    except Exception:
                        pass

        if before.author.bot:
            return
        if before.content == after.content and before.attachments == after.attachments:
            return

        ch = self._get_log_channel(before.guild, data, category_key="messages", sub_event_key="message_edit")
        if not ch:
            return

        before_text = _escape_codeblock_text(before.content) if before.content else "*(내용 없음)*"
        after_text = _escape_codeblock_text(after.content) if after.content else "*(내용 없음)*"

        att_before, img_before = self._format_attachments(before.attachments)
        att_after, img_after = self._format_attachments(after.attachments)

        att_section = ""
        if att_before or att_after:
            att_section = f"\n\n📎 **첨부파일 변동:**\n• 수정 전: {att_before or '없음'}\n• 수정 후: {att_after or '없음'}"

        embed = discord.Embed(
            title="✏️ 메시지 수정",
            description=(
                f"👤 **작성자:** {before.author.mention} (`{before.author.display_name}` / **ID: `{before.author.id}`**)\n"
                f"📢 **채널:** {before.channel.mention} · [🔗 메시지 바로가기]({after.jump_url})\n\n"
                f"🔴 **수정 전 (원본 내용):**\n```text\n{before_text}\n```\n"
                f"🟢 **수정 후 (변경 내용):**\n```text\n{after_text}\n```"
                f"{att_section}"
            ),
            color=discord.Color.gold(),
            timestamp=datetime.datetime.now(core.KST),
        )
        if img_after:
            embed.set_image(url=img_after)
        elif img_before:
            embed.set_image(url=img_before)

        embed.set_thumbnail(url=before.author.display_avatar.url if hasattr(before.author, "display_avatar") else None)
        try:
            await ch.send(embed=embed)
        except Exception as send_err:
            print(f"⚠️ [메시지 수정 로그 전송 예외] {type(send_err).__name__}: {send_err}", flush=True)

    @commands.Cog.listener()
    async def on_raw_message_edit(self, payload: discord.RawMessageUpdateEvent):
        """discord.py 캐시에서 밀려났거나 봇 재시작 이전 메시지가 수정/고정될 때도 감사로그를 누락 없이 기록합니다."""
        if not payload.guild_id:
            return
        if getattr(payload, "cached_message", None) is not None:
            return
        mid = getattr(payload, "message_id", None)
        if not mid:
            return
        if mid in self._bot_message_ids:
            return

        raw_data = payload.data if isinstance(getattr(payload, "data", None), dict) else {}
        raw_author = raw_data.get("author") if isinstance(raw_data.get("author"), dict) else {}
        is_bot_or_wh = bool(raw_author.get("bot")) or (raw_data.get("webhook_id") is not None)
        if is_bot_or_wh:
            self._record_bot_message_id(mid)

        guild = self.bot.get_guild(payload.guild_id)
        if not guild:
            return
        data = core.get_cached_data_ro()
        target_ch = (
            guild.get_channel_or_thread(payload.channel_id)
            if hasattr(guild, "get_channel_or_thread")
            else guild.get_channel(payload.channel_id)
        )
        parent_obj = getattr(target_ch, "parent", None) if target_ch is not None else None

        before_snap = self._recent_messages.get(mid)
        if before_snap is None:
            try:
                before_snap = await asyncio.to_thread(chat_archive_core.get_audit_snapshot, mid)
            except Exception:
                before_snap = None
        if before_snap is not None and before_snap.get("is_bot"):
            return

        has_content = "content" in raw_data
        new_content = str(raw_data.get("content") or "") if has_content else None
        raw_atts = raw_data.get("attachments") if "attachments" in raw_data else None
        att_after, img_after = (
            self._format_raw_attachments(raw_atts)
            if raw_atts is not None
            else (
                (before_snap.get("att_str", ""), before_snap.get("img_url"))
                if before_snap
                else ("", None)
            )
        )
        new_pinned = raw_data.get("pinned") if "pinned" in raw_data else None
        edited_ts = raw_data.get("edited_timestamp")

        if has_content and chat_archive_core.is_channel_archived(
            guild.id,
            payload.channel_id,
            getattr(parent_obj, "id", None),
            data,
            is_bot=is_bot_or_wh,
            category_id=getattr(target_ch, "category_id", None) if target_ch is not None else None,
            parent_category_id=getattr(parent_obj, "category_id", None) if parent_obj is not None else None,
        ):
            arch_atts = (
                [
                    f"{a.get('filename', 'file')} ({a.get('url', '')})".strip()
                    for a in raw_atts
                    if isinstance(a, dict)
                ]
                if isinstance(raw_atts, list)
                else None
            )
            try:
                await asyncio.to_thread(
                    chat_archive_core.mark_message_edited,
                    mid,
                    new_content or "",
                    attachments=arch_atts,
                )
            except Exception:
                pass

        if self._is_configured_log_channel(guild, data, payload.channel_id):
            return

        # 작성자 메타데이터 해석 (raw payload -> guild member -> 이전 스냅샷)
        author_id: Optional[int] = None
        if raw_author.get("id"):
            try:
                author_id = int(raw_author["id"])
            except (TypeError, ValueError):
                author_id = None
        if not author_id and before_snap:
            author_id = before_snap.get("author_id")
        if author_id and self.bot and getattr(self.bot, "user", None) and author_id == self.bot.user.id:
            self._record_bot_message_id(mid)
            is_bot_or_wh = True

        member_obj = guild.get_member(author_id) if author_id else None
        if member_obj and getattr(member_obj, "bot", False):
            self._record_bot_message_id(mid)
            is_bot_or_wh = True

        if member_obj is not None:
            author_name = getattr(member_obj, "name", "알 수 없음")
            author_disp = getattr(member_obj, "display_name", author_name)
            author_mention = getattr(member_obj, "mention", f"<@{member_obj.id}>")
            author_avatar = (
                member_obj.display_avatar.url
                if hasattr(member_obj, "display_avatar") and getattr(member_obj, "display_avatar", None)
                else (before_snap.get("author_avatar") if before_snap else None)
            )
        elif raw_author:
            author_name = str(raw_author.get("username") or (before_snap.get("author_name") if before_snap else "알 수 없음"))
            author_disp = str(raw_author.get("global_name") or author_name)
            author_mention = f"<@{author_id}>" if author_id else author_disp
            author_avatar = before_snap.get("author_avatar") if before_snap else None
        elif before_snap:
            author_name = before_snap.get("author_name", "알 수 없음")
            author_disp = before_snap.get("author_display_name", author_name)
            author_mention = before_snap.get("author_mention", f"<@{author_id}>" if author_id else author_disp)
            author_avatar = before_snap.get("author_avatar")
        else:
            author_name = "알 수 없음"
            author_disp = "알 수 없음"
            author_mention = f"<@{author_id}>" if author_id else "*(알 수 없음)*"
            author_avatar = None

        ch_mention = target_ch.mention if target_ch else f"<#{payload.channel_id}>"
        jump_url = f"https://discord.com/channels/{payload.guild_id}/{payload.channel_id}/{mid}"

        # 2-A. 비캐시 메시지 고정 / 고정 해제 감지
        if new_pinned is not None and before_snap is not None and bool(before_snap.get("pinned", False)) != bool(new_pinned):
            ch_pin = self._get_log_channel(guild, data, category_key="messages", sub_event_key="message_pin")
            if ch_pin:
                is_pinned = bool(new_pinned)
                pin_title = "📌 메시지 고정됨" if is_pinned else "📍 메시지 고정 해제됨"
                pin_act = discord.AuditLogAction.message_pin if is_pinned else discord.AuditLogAction.message_unpin
                pin_entry = await self._fetch_recent_audit_entry(
                    guild, pin_act, max_age_sec=12.0, extra_channel_id=payload.channel_id
                )
                mod_line = ""
                if pin_entry and pin_entry.user:
                    mod_line = (
                        f"\n👮 **실행 관리자:** {pin_entry.user.mention} (`{pin_entry.user}`)"
                        + (f"\n💬 **상세 사유:** `{pin_entry.reason}`" if pin_entry.reason else "")
                    )
                eff_txt = new_content if new_content is not None else before_snap.get("content", "")
                preview = _escape_codeblock_text(eff_txt) if eff_txt else "*(텍스트 내용 없음)*"
                author_id_sfx = f" / **ID: `{author_id}`**" if author_id else ""
                pin_embed = discord.Embed(
                    title=pin_title,
                    description=(
                        f"👤 **메시지 작성자:** {author_mention} (`{author_disp}`{author_id_sfx})\n"
                        f"📢 **채널:** {ch_mention} · [🔗 메시지 바로가기]({jump_url})"
                        f"{mod_line}\n\n"
                        f"📝 **메시지 내용:**\n```text\n{preview}\n```"
                    ),
                    color=discord.Color.teal() if is_pinned else discord.Color.greyple(),
                    timestamp=datetime.datetime.now(core.KST),
                )
                try:
                    await ch_pin.send(embed=pin_embed)
                except Exception as send_err:
                    print(f"⚠️ [비캐시 메시지 고정 로그 전송 예외] {type(send_err).__name__}: {send_err}", flush=True)
            before_snap["pinned"] = bool(new_pinned)
            self._recent_messages[mid] = before_snap
            try:
                await asyncio.to_thread(chat_archive_core.update_audit_snapshot_content, mid, pinned=bool(new_pinned))
            except Exception:
                pass

        if is_bot_or_wh:
            return

        before_content = before_snap.get("content") if before_snap is not None else None
        att_before = before_snap.get("att_str", "") if before_snap is not None else ""
        img_before = before_snap.get("img_url") if before_snap is not None else None
        content_changed = has_content and (before_content is None or new_content != before_content)
        att_changed = (raw_atts is not None) and (before_snap is not None) and (att_after != att_before)

        # 링크 임베드 자동 확장 등 실제 수정이 아닌 MESSAGE_UPDATE 이벤트 필터링
        if not edited_ts and not (before_snap is not None and (content_changed or att_changed)):
            return
        if before_snap is not None and not content_changed and not att_changed:
            return
        if before_snap is None and not has_content and not raw_atts:
            return

        # 최신 수정 본문을 RAM + SQLite 스냅샷에 동기화 (추가 수정·이후 삭제 시 최신 원본 복원)
        created_unix = (
            before_snap.get("created_unix")
            if before_snap and before_snap.get("created_unix")
            else int(((int(mid) >> 22) + 1420070400000) // 1000)
        )
        updated_snap = dict(before_snap) if before_snap else {
            "id": mid,
            "guild_id": guild.id,
            "channel_id": payload.channel_id,
            "author_id": author_id,
            "author_name": author_name,
            "author_display_name": author_disp,
            "author_mention": author_mention,
            "author_avatar": author_avatar,
            "is_bot": False,
            "stickers": [],
            "embeds_summary": [],
            "poll_question": None,
            "ref_message_id": None,
            "pinned": bool(new_pinned) if new_pinned is not None else False,
            "created_unix": created_unix,
            "created_hms": datetime.datetime.fromtimestamp(created_unix, tz=core.KST).strftime("%H:%M:%S"),
        }
        if new_content is not None:
            updated_snap["content"] = new_content
        if raw_atts is not None:
            updated_snap["att_str"] = att_after
            updated_snap["img_url"] = img_after
        if new_pinned is not None:
            updated_snap["pinned"] = bool(new_pinned)
        if author_id:
            updated_snap["author_id"] = author_id
            updated_snap["author_name"] = author_name
            updated_snap["author_display_name"] = author_disp
            updated_snap["author_mention"] = author_mention
        if author_avatar:
            updated_snap["author_avatar"] = author_avatar

        if mid in self._recent_messages:
            self._recent_messages.pop(mid, None)
        elif len(self._recent_messages) >= 20000:
            oldest_k = next(iter(self._recent_messages), None)
            if oldest_k is not None:
                self._recent_messages.pop(oldest_k, None)
        self._recent_messages[mid] = updated_snap
        if self._is_message_audit_snapshot_needed(guild, data, payload.channel_id):
            try:
                await asyncio.to_thread(chat_archive_core.upsert_audit_snapshot, updated_snap)
            except Exception:
                pass

        ch = self._get_log_channel(guild, data, category_key="messages", sub_event_key="message_edit")
        if not ch:
            return

        if before_snap is not None:
            before_text = _escape_codeblock_text(before_content) if before_content else "*(내용 없음)*"
        else:
            before_text = "*(장기 경과 또는 봇 재시작 이전 메시지로 수정 전 원본을 확인할 수 없습니다)*"
        eff_after = new_content if new_content is not None else (before_content or "")
        after_text = _escape_codeblock_text(eff_after) if eff_after else "*(내용 없음)*"

        att_section = ""
        if att_before or att_after:
            att_section = f"\n\n📎 **첨부파일 변동:**\n• 수정 전: {att_before or '없음'}\n• 수정 후: {att_after or '없음'}"

        author_id_sfx = f" / **ID: `{author_id}`**" if author_id else ""
        embed = discord.Embed(
            title="✏️ 메시지 수정",
            description=(
                f"👤 **작성자:** {author_mention} (`{author_disp}`{author_id_sfx})\n"
                f"📢 **채널:** {ch_mention} · [🔗 메시지 바로가기]({jump_url})\n\n"
                f"🔴 **수정 전 (원본 내용):**\n```text\n{before_text}\n```\n"
                f"🟢 **수정 후 (변경 내용):**\n```text\n{after_text}\n```"
                f"{att_section}"
            ),
            color=discord.Color.gold(),
            timestamp=datetime.datetime.now(core.KST),
        )
        if img_after:
            embed.set_image(url=img_after)
        elif img_before:
            embed.set_image(url=img_before)
        if author_avatar:
            embed.set_thumbnail(url=author_avatar)
        try:
            await ch.send(embed=embed)
        except Exception as send_err:
            print(f"⚠️ [비캐시 메시지 수정 로그 전송 예외] {type(send_err).__name__}: {send_err}", flush=True)

    @commands.Cog.listener()
    async def on_bulk_message_delete(self, messages: list[discord.Message]):
        if not messages or not messages[0].guild:
            return
        for m in messages:
            self._remember_bounded_id(self._handled_bulk_msg_ids, m.id, cap=10000)

        user_messages = []
        for m in messages:
            mid = getattr(m, "id", 0)
            if self._is_bot_or_webhook_message(m) or mid in self._bot_message_ids:
                self._bot_message_ids.pop(mid, None)
                self._recent_messages.pop(mid, None)
                continue
            user_messages.append(m)

        try:
            await asyncio.to_thread(chat_archive_core.delete_audit_snapshots, [m.id for m in messages if getattr(m, "id", None)])
        except Exception:
            pass

        # 삭제된 메시지가 모두 봇 메시지인 경우 로그를 출력하지 않음
        if not user_messages:
            return

        guild = user_messages[0].guild
        data = core.get_cached_data_ro()
        if chat_archive_core.get_archive_config(data, guild.id)["enabled"]:
            try:
                await asyncio.to_thread(chat_archive_core.mark_messages_deleted, [m.id for m in user_messages if getattr(m, "id", None)])
            except Exception:
                pass
        if self._is_configured_log_channel(guild, data, getattr(user_messages[0].channel, "id", None)):
            return
        ch = self._get_log_channel(guild, data, category_key="messages", sub_event_key="bulk_delete")
        if not ch:
            return

        target_ch = user_messages[0].channel
        ch_id = getattr(target_ch, "id", None)
        bulk_entry = await self._fetch_recent_audit_entry(
            guild, discord.AuditLogAction.message_bulk_delete, target_id=ch_id, max_age_sec=12.0
        )
        mod_lines = ""
        if bulk_entry and bulk_entry.user:
            mod_lines = (
                f"\n👮 **실행 관리자:** {bulk_entry.user.mention} (`{bulk_entry.user}` / **ID: `{bulk_entry.user.id}`**)"
                f"\n💬 **상세 사유:** `{bulk_entry.reason or '대량 메시지 정리 (사유 미입력)'}`"
            )

        authors = []
        seen_authors = set()
        transcript_lines = []
        preview_lines = []

        sorted_msgs = sorted(user_messages, key=lambda x: getattr(x, "id", 0))
        for m in sorted_msgs:
            snap = self._recent_messages.pop(getattr(m, "id", 0), None)
            m_author = getattr(m, "author", None)
            a_disp = getattr(m_author, "display_name", getattr(m_author, "name", None)) or (
                snap.get("author_display_name") if snap else "알 수 없음"
            )
            if a_disp not in seen_authors:
                seen_authors.add(a_disp)
                authors.append(a_disp)

            c_at = getattr(m, "created_at", None)
            ts_hms = (
                c_at.astimezone(core.KST).strftime("%H:%M:%S")
                if c_at and hasattr(c_at, "astimezone")
                else (snap.get("created_hms", "") if snap else "")
            )
            ts_prefix = f"[{ts_hms}] " if ts_hms else ""

            raw_txt = (getattr(m, "content", None) or (snap.get("content", "") if snap else "") or "").replace("\n", " ")
            atts = getattr(m, "attachments", None) or []
            att_names = [getattr(a, "filename", "파일") for a in atts]
            if not raw_txt and att_names:
                raw_txt = f"(첨부파일: {', '.join(att_names)})"
            elif att_names:
                raw_txt = f"{raw_txt} [첨부: {', '.join(att_names)}]"
            if not raw_txt:
                raw_txt = "(내용 없음/임베드)"

            full_line = f"{ts_prefix}{a_disp}: {raw_txt}"
            transcript_lines.append(full_line)
            if len(preview_lines) < 25:
                short_line = full_line[:300] + ("..." if len(full_line) > 300 else "")
                preview_lines.append(short_line)

        author_sfx = f" 외 {len(authors) - 20}명" if len(authors) > 20 else ""
        author_line = f"\n👥 **포함된 작성자:** `{', '.join(authors[:20])}{author_sfx}`" if authors else ""
        preview_block = ""
        if preview_lines:
            joined_preview = _escape_codeblock_text("\n".join(preview_lines))
            if len(joined_preview) > 2800:
                joined_preview = joined_preview[:2800] + "\n..."
            extra_cnt = len(transcript_lines) - len(preview_lines)
            more_hint = f"\n*(외 {extra_cnt}건 — 전체 내용은 첨부된 텍스트 파일 참조)*" if extra_cnt > 0 else ""
            preview_block = f"\n\n📝 **삭제된 메시지 내용 내역:**\n```text\n{joined_preview}\n```{more_hint}"

        embed = discord.Embed(
            title="🧹 메시지 대량 삭제",
            description=(
                f"📢 **채널:** {target_ch.mention}\n"
                f"🗑️ **삭제된 메시지 수:** **`{len(user_messages):,}개`**"
                f"{author_line}"
                f"{mod_lines}"
                f"{preview_block}"
            ),
            color=discord.Color.dark_red(),
            timestamp=datetime.datetime.now(core.KST),
        )
        try:
            if len(transcript_lines) > 1:
                header = (
                    f"=== 대량 삭제된 메시지 원본 로그 ({len(user_messages)}건) ===\n"
                    f"채널: #{getattr(target_ch, 'name', ch_id)} (ID: {ch_id})\n"
                    + "=" * 52
                    + "\n"
                )
                buf = io.BytesIO((header + "\n".join(transcript_lines)).encode("utf-8"))
                file_obj = discord.File(fp=buf, filename=f"deleted_messages_{ch_id or 'log'}.txt")
                await ch.send(embed=embed, file=file_obj)
            else:
                await ch.send(embed=embed)
        except Exception:
            try:
                await ch.send(embed=embed)
            except Exception:
                pass

    @commands.Cog.listener()
    async def on_raw_bulk_message_delete(self, payload: discord.RawBulkMessageDeleteEvent):
        if not payload.guild_id:
            return
        cached_ids = {getattr(m, "id", 0) for m in (getattr(payload, "cached_messages", None) or []) if getattr(m, "id", None)}
        uncached_ids = []
        for mid in sorted(payload.message_ids or []):
            if mid in cached_ids:
                continue
            if mid in self._handled_bulk_msg_ids:
                self._handled_bulk_msg_ids.pop(mid, None)
                continue
            uncached_ids.append(mid)
        if not uncached_ids:
            return

        guild = self.bot.get_guild(payload.guild_id)
        if not guild:
            return
        data = core.get_cached_data_ro()
        if chat_archive_core.get_archive_config(data, guild.id)["enabled"]:
            try:
                await asyncio.to_thread(chat_archive_core.mark_messages_deleted, uncached_ids)
            except Exception:
                pass

        ram_snaps: dict[int, dict] = {}
        missing_ids: list[int] = []
        candidate_ids: list[int] = []
        for mid in uncached_ids:
            if mid in self._bot_message_ids:
                self._bot_message_ids.pop(mid, None)
                self._recent_messages.pop(mid, None)
                continue
            candidate_ids.append(mid)
            snap = self._recent_messages.pop(mid, None)
            if snap is not None:
                ram_snaps[mid] = snap
            else:
                missing_ids.append(mid)

        db_snaps: dict[int, dict] = {}
        if missing_ids:
            try:
                db_snaps = await asyncio.to_thread(chat_archive_core.get_audit_snapshots_bulk, missing_ids)
            except Exception:
                db_snaps = {}
        try:
            await asyncio.to_thread(chat_archive_core.delete_audit_snapshots, uncached_ids)
        except Exception:
            pass

        recovered_lines = []
        authors = []
        seen_authors = set()
        non_bot_count = 0
        unrecovered_old_count = 0
        for mid in candidate_ids:
            snap = ram_snaps.get(mid) or db_snaps.get(mid)
            if snap is not None:
                if snap.get("is_bot"):
                    continue
                non_bot_count += 1
                a_disp = snap.get("author_display_name", "알 수 없음")
                if a_disp not in seen_authors:
                    seen_authors.add(a_disp)
                    authors.append(a_disp)
                ts_prefix = f"[{snap['created_hms']}] " if snap.get("created_hms") else ""
                raw_txt = (snap.get("content") or "(첨부파일/임베드)").replace("\n", " ")
                recovered_lines.append(f"{ts_prefix}{a_disp}: {raw_txt}")
            else:
                c_unix = int(((int(mid) >> 22) + 1420070400000) // 1000)
                if c_unix < int(self._started_at_ts) + 5:
                    unrecovered_old_count += 1

        if self._is_configured_log_channel(guild, data, payload.channel_id):
            return
        ch = self._get_log_channel(guild, data, category_key="messages", sub_event_key="bulk_delete")
        if not ch:
            return

        bulk_entry = await self._fetch_recent_audit_entry(
            guild, discord.AuditLogAction.message_bulk_delete, target_id=payload.channel_id, max_age_sec=12.0
        )
        total_report_count = non_bot_count + unrecovered_old_count
        if total_report_count == 0:
            return

        target_ch = guild.get_channel_or_thread(payload.channel_id) if hasattr(guild, "get_channel_or_thread") else guild.get_channel(payload.channel_id)
        ch_mention = target_ch.mention if target_ch else f"<#{payload.channel_id}>"

        mod_lines = ""
        if bulk_entry and bulk_entry.user:
            mod_lines = (
                f"\n👮 **실행 관리자:** {bulk_entry.user.mention} (`{bulk_entry.user}` / **ID: `{bulk_entry.user.id}`**)"
                f"\n💬 **상세 사유:** `{bulk_entry.reason or '대량 메시지 정리 (사유 미입력)'}`"
            )

        author_sfx = f" 외 {len(authors) - 20}명" if len(authors) > 20 else ""
        author_line = f"\n👥 **포함된 작성자:** `{', '.join(authors[:20])}{author_sfx}`" if authors else ""
        preview_block = ""
        if recovered_lines:
            joined_preview = _escape_codeblock_text("\n".join(recovered_lines[:25]))
            if len(joined_preview) > 2800:
                joined_preview = joined_preview[:2800] + "\n..."
            extra_cnt = len(recovered_lines) - min(25, len(recovered_lines))
            more_hint = f"\n*(외 {extra_cnt}건 — 전체 내용은 첨부된 텍스트 파일 참조)*" if extra_cnt > 0 else ""
            preview_block = f"\n\n📝 **삭제된 메시지 내용 내역:**\n```text\n{joined_preview}\n```{more_hint}"
        elif unrecovered_old_count > 0:
            preview_block = "\n\n📝 **삭제된 메시지 내용 내역:**\n```text\n*(장기 경과 또는 봇 재시작 이전 메시지로 원본 내용을 복원할 수 없습니다)*\n```"

        embed = discord.Embed(
            title="🧹 메시지 대량 삭제",
            description=(
                f"📢 **채널:** {ch_mention}\n"
                f"🗑️ **삭제된 메시지 수:** **`{total_report_count:,}개`**"
                f"{author_line}"
                f"{mod_lines}"
                f"{preview_block}"
            ),
            color=discord.Color.dark_red(),
            timestamp=datetime.datetime.now(core.KST),
        )
        try:
            if len(recovered_lines) > 1:
                header = (
                    f"=== 대량 삭제된 메시지 복원 로그 ({total_report_count}건) ===\n"
                    f"채널: #{getattr(target_ch, 'name', payload.channel_id)} (ID: {payload.channel_id})\n"
                    + "=" * 52
                    + "\n"
                )
                buf = io.BytesIO((header + "\n".join(recovered_lines)).encode("utf-8"))
                file_obj = discord.File(fp=buf, filename=f"deleted_messages_{payload.channel_id or 'log'}.txt")
                await ch.send(embed=embed, file=file_obj)
            else:
                await ch.send(embed=embed)
        except Exception:
            try:
                await ch.send(embed=embed)
            except Exception as send_err:
                print(f"⚠️ [비캐시 대량 삭제 로그 전송 예외] {type(send_err).__name__}: {send_err}", flush=True)

    # ==========================================
    # 3. 👥 Members (입장, 퇴장/추방 구분, 차단, 해제, 역할부여/제거, 서버 아바타)
    # ==========================================
    @commands.Cog.listener()
    async def on_member_join(self, member: discord.Member):
        if not member.guild:
            return
        data = core.get_cached_data_ro()
        ch = self._get_log_channel(member.guild, data, category_key="members", sub_event_key="member_join")
        if not ch:
            return

        now_utc = datetime.datetime.now(datetime.timezone.utc)
        created_str = member.created_at.astimezone(core.KST).strftime("%Y-%m-%d %H:%M:%S")
        created_unix = int(member.created_at.timestamp())
        acc_age_days = max(0, (now_utc - member.created_at).days)
        new_acc_badge = (
            f"\n⚠️ **신규 생성 계정 주의:** 계정 생성 후 `{acc_age_days}일` 경과 (7일 미만)"
            if acc_age_days < 7
            else ""
        )

        embed = discord.Embed(
            title="📥 유저 입장",
            description=(
                f"👤 **유저:** {member.mention} (`{member.name}` / **ID: `{member.id}`**)\n"
                f"📅 **계정 생성일:** `{created_str}` (<t:{created_unix}:R>)\n"
                f"📊 **현재 서버 인원:** **`{member.guild.member_count:,}명`**"
                f"{new_acc_badge}"
            ),
            color=discord.Color.green(),
            timestamp=datetime.datetime.now(core.KST),
        )
        embed.set_thumbnail(url=member.display_avatar.url if hasattr(member, "display_avatar") else None)
        try:
            await ch.send(embed=embed)
        except Exception:
            pass

    @commands.Cog.listener()
    async def on_member_remove(self, member: discord.Member):
        if not member.guild:
            return
        data = core.get_cached_data_ro()
        now_kst = datetime.datetime.now(core.KST)

        # 감사 로그를 확인하여 강제 추방(Kick)인지 자발적 퇴장인지 구분
        kick_entry = await self._fetch_recent_audit_entry(
            member.guild, discord.AuditLogAction.kick, target_id=member.id, max_age_sec=10.0
        )
        if kick_entry and kick_entry.user:
            ch_kick = self._get_log_channel(member.guild, data, category_key="mod_admin", sub_event_key="kick_prune")
            if ch_kick:
                kick_embed = discord.Embed(
                    title="🥾 멤버 강제 추방 (Kick)",
                    description=(
                        f"👤 **추방된 유저:** {member.mention} (`{member.name}` / **ID: `{member.id}`**)\n"
                        f"👮 **실행 관리자:** {kick_entry.user.mention} (`{kick_entry.user}` / **ID: `{kick_entry.user.id}`**)\n"
                        f"💬 **상세 사유:** `{kick_entry.reason or '사유 미입력'}`\n"
                        f"📊 **현재 서버 인원:** **`{member.guild.member_count:,}명`**"
                    ),
                    color=discord.Color.dark_orange(),
                    timestamp=now_kst,
                )
                kick_embed.set_thumbnail(url=member.display_avatar.url if hasattr(member, "display_avatar") else None)
                try:
                    await ch_kick.send(embed=kick_embed)
                except Exception:
                    pass

        ch = self._get_log_channel(member.guild, data, category_key="members", sub_event_key="member_leave")
        if not ch:
            return

        stay_line = ""
        if member.joined_at:
            stay_dur = self._format_duration_kr((now_kst - member.joined_at.astimezone(core.KST)).total_seconds())
            stay_line = f"\n⏱️ **서버 체류 기간:** `{stay_dur}`"

        roles = [r.mention for r in getattr(member, "roles", []) if not r.is_default()]
        role_line = f"\n🛡️ **보유했던 역할({len(roles)}개):** {', '.join(roles)}" if roles else ""
        kick_reason_line = ""
        if kick_entry and kick_entry.user:
            kick_reason_line = (
                f"\n👮 **추방 실행 관리자:** {kick_entry.user.mention} (`{kick_entry.user}`)"
                f"\n💬 **추방 사유:** `{kick_entry.reason or '사유 미입력'}`"
            )

        embed = discord.Embed(
            title="📤 유저 퇴장" if not kick_entry else "📤 유저 퇴장 (강제 추방됨)",
            description=(
                f"👤 **유저:** `{member.display_name}` (`{member.name}` / **ID: `{member.id}`**)"
                f"{stay_line}"
                f"{role_line}"
                f"{kick_reason_line}\n"
                f"📊 **현재 서버 인원:** **`{member.guild.member_count:,}명`**"
            ),
            color=discord.Color.orange(),
            timestamp=now_kst,
        )
        embed.set_thumbnail(url=member.display_avatar.url if hasattr(member, "display_avatar") else None)
        try:
            await ch.send(embed=embed)
        except Exception:
            pass

    @commands.Cog.listener()
    async def on_member_ban(self, guild: discord.Guild, user: discord.User):
        data = core.get_cached_data_ro()
        ch = self._get_log_channel(guild, data, category_key="members", sub_event_key="member_ban")
        if not ch:
            return

        ban_entry = await self._fetch_recent_audit_entry(guild, discord.AuditLogAction.ban, target_id=user.id)
        ban_reason = getattr(ban_entry, "reason", None) if ban_entry else None
        if not ban_reason and hasattr(guild, "fetch_ban"):
            try:
                ban_info = await guild.fetch_ban(user)
                ban_reason = getattr(ban_info, "reason", None)
            except Exception:
                pass

        mod_lines = ""
        if ban_entry and ban_entry.user:
            mod_lines = (
                f"\n👮 **실행 관리자:** {ban_entry.user.mention} (`{ban_entry.user}` / **ID: `{ban_entry.user.id}`**)"
                f"\n💬 **차단 상세 사유:** `{ban_reason or '사유 미입력'}`"
            )
        else:
            mod_lines = f"\n💬 **차단 상세 사유:** `{ban_reason or '사유 미입력'}`"

        embed = discord.Embed(
            title="🔨 유저 차단 (Ban)",
            description=(
                f"👤 **차단 대상:** {user.mention} (`{user.name}` / **ID: `{user.id}`**)"
                f"{mod_lines}"
            ),
            color=discord.Color.dark_red(),
            timestamp=datetime.datetime.now(core.KST),
        )
        embed.set_thumbnail(url=user.display_avatar.url if hasattr(user, "display_avatar") else None)
        try:
            await ch.send(embed=embed)
        except Exception:
            pass

    @commands.Cog.listener()
    async def on_member_unban(self, guild: discord.Guild, user: discord.User):
        data = core.get_cached_data_ro()
        ch = self._get_log_channel(guild, data, category_key="members", sub_event_key="member_ban")
        if not ch:
            return

        unban_entry = await self._fetch_recent_audit_entry(guild, discord.AuditLogAction.unban, target_id=user.id)
        mod_lines = ""
        if unban_entry and unban_entry.user:
            mod_lines = (
                f"\n👮 **실행 관리자:** {unban_entry.user.mention} (`{unban_entry.user}` / **ID: `{unban_entry.user.id}`**)"
                f"\n💬 **해제 상세 사유:** `{unban_entry.reason or '사유 미입력'}`"
            )
        else:
            mod_lines = "\n💬 **해제 상세 사유:** `사유 미입력`"

        embed = discord.Embed(
            title="🔓 유저 차단 해제 (Unban)",
            description=(
                f"👤 **해제 대상:** {user.mention} (`{user.name}` / **ID: `{user.id}`**)"
                f"{mod_lines}"
            ),
            color=discord.Color.green(),
            timestamp=datetime.datetime.now(core.KST),
        )
        embed.set_thumbnail(url=user.display_avatar.url if hasattr(user, "display_avatar") else None)
        try:
            await ch.send(embed=embed)
        except Exception:
            pass

    @commands.Cog.listener()
    async def on_member_update(self, before: discord.Member, after: discord.Member):
        if not before.guild:
            return
        data = core.get_cached_data_ro()
        now_kst = datetime.datetime.now(core.KST)

        # 1. Nicknames -> Mod/Admin (mod_admin.nickname)
        if before.nick != after.nick:
            ch_mod = self._get_log_channel(before.guild, data, category_key="mod_admin", sub_event_key="nickname")
            if ch_mod:
                b_nick = before.nick or f"{before.name} (기본 이름)"
                a_nick = after.nick or f"{after.name} (기본 이름으로 초기화)"
                nick_entry = await self._fetch_recent_audit_entry(
                    before.guild,
                    discord.AuditLogAction.member_update,
                    target_id=after.id,
                    changed_attrs=("nick",),
                    retry_delays=(0.4, 0.8),
                    consume=True,
                )
                mod_line = ""
                nick_actor_str, nick_actor_id = self._format_audit_actor(before.guild, nick_entry)
                if nick_actor_str:
                    actor_label = "본인 변경" if nick_actor_id == after.id else "관리자 변경"
                    mod_line = f"\n👮 **변경 실행자:** {nick_actor_str} (`{actor_label}`)"
                    if getattr(nick_entry, "reason", None):
                        mod_line += f"\n💬 **상세 사유:** `{nick_entry.reason}`"
                embed = discord.Embed(
                    title="🏷️ 닉네임 변경",
                    description=(
                        f"👤 **유저:** {after.mention} (`{after.name}` / **ID: `{after.id}`**)\n"
                        f"🔴 **변경 전:** `{b_nick}`\n"
                        f"🟢 **변경 후:** `{a_nick}`"
                        f"{mod_line}"
                    ),
                    color=discord.Color.blue(),
                    timestamp=now_kst,
                )
                embed.set_thumbnail(url=after.display_avatar.url if hasattr(after, "display_avatar") else None)
                try:
                    await ch_mod.send(embed=embed)
                except Exception:
                    pass

        # 2. Role Given / Role Removed -> Members (members.member_roles)
        b_roles, a_roles = set(before.roles), set(after.roles)
        added_roles, removed_roles = a_roles - b_roles, b_roles - a_roles
        if added_roles or removed_roles:
            ch_mem = self._get_log_channel(before.guild, data, category_key="members", sub_event_key="member_roles")
            if ch_mem:
                user_hdr = f"👤 **멤버:** {after.mention} (`{after.name}` / **ID: `{after.id}`**)"
                lines = [user_hdr]
                if added_roles:
                    for r in added_roles:
                        lines.append(f"➕ **역할 부여:** {r.mention} (`{r.name}`)")
                if removed_roles:
                    for r in removed_roles:
                        lines.append(f"➖ **역할 제거:** {r.mention} (`{r.name}`)")

                role_entry = await self._fetch_recent_audit_entry(
                    before.guild, discord.AuditLogAction.member_role_update, target_id=after.id
                )
                if role_entry and role_entry.user:
                    lines.append(f"👮 **실행자:** {role_entry.user.mention} (`{role_entry.user}` / **ID: `{role_entry.user.id}`**)")
                    lines.append(f"💬 **상세 사유:** `{role_entry.reason or '사유 미입력'}`")

                embed = discord.Embed(
                    title="🛡️ 멤버 역할 변경",
                    description="\n".join(lines),
                    color=discord.Color.purple(),
                    timestamp=now_kst,
                )
                embed.set_thumbnail(url=after.display_avatar.url if hasattr(after, "display_avatar") else None)
                try:
                    await ch_mem.send(embed=embed)
                except Exception:
                    pass

        # 3. Timeout (타임아웃 / 활동 제한) -> Mod/Admin (mod_admin.timeout)
        b_timeout = getattr(before, "timed_out_until", None)
        a_timeout = getattr(after, "timed_out_until", None)
        if b_timeout != a_timeout:
            ch_mod = self._get_log_channel(before.guild, data, category_key="mod_admin", sub_event_key="timeout")
            if ch_mod:
                to_entry = await self._fetch_recent_audit_entry(
                    before.guild,
                    discord.AuditLogAction.member_update,
                    target_id=after.id,
                    changed_attrs=("timed_out_until", "communication_disabled_until"),
                    retry_delays=(0.4, 0.8) if a_timeout is not None else (0.4,),
                    consume=True,
                )
                mod_line = ""
                to_actor_str, _ = self._format_audit_actor(before.guild, to_entry)
                if to_actor_str:
                    mod_line = (
                        f"\n👮 **실행 관리자:** {to_actor_str}"
                        f"\n💬 **상세 사유:** `{getattr(to_entry, 'reason', None) or '사유 미입력'}`"
                    )
                if a_timeout:
                    ts_str = a_timeout.astimezone(core.KST).strftime("%Y-%m-%d %H:%M:%S KST")
                    rem_sec = max(0, (a_timeout.astimezone(core.KST) - now_kst).total_seconds())
                    dur_str = self._format_duration_kr(rem_sec)
                    desc = (
                        f"👤 **대상 멤버:** {after.mention} (`{after.name}` / **ID: `{after.id}`**)\n"
                        f"⏳ **타임아웃(활동 제한) 해제 시각:** `{ts_str}` (약 `{dur_str}` 동안)"
                        f"{mod_line}"
                    )
                    col = discord.Color.red()
                    t_title = "⏳ 멤버 타임아웃(활동 제한) 적용"
                else:
                    desc = (
                        f"👤 **대상 멤버:** {after.mention} (`{after.name}` / **ID: `{after.id}`**)\n"
                        f"🔓 **타임아웃(활동 제한) 해제됨**"
                        f"{mod_line}"
                    )
                    col = discord.Color.green()
                    t_title = "🔓 멤버 타임아웃(활동 제한) 해제"

                embed = discord.Embed(
                    title=t_title,
                    description=desc,
                    color=col,
                    timestamp=now_kst,
                )
                embed.set_thumbnail(url=after.display_avatar.url if hasattr(after, "display_avatar") else None)
                try:
                    await ch_mod.send(embed=embed)
                except Exception:
                    pass

        # 4. Guild Avatar (서버 전용 프로필 아바타 변경) -> Members (members.member_avatar)
        if getattr(before, "guild_avatar", None) != getattr(after, "guild_avatar", None):
            ch_av = self._get_log_channel(before.guild, data, category_key="members", sub_event_key="member_avatar")
            if ch_av:
                b_av = f"[이전 아바타]({before.guild_avatar.url})" if getattr(before, "guild_avatar", None) else "기본 아바타"
                a_av = f"[새 아바타]({after.guild_avatar.url})" if getattr(after, "guild_avatar", None) else "기본 아바타로 초기화"
                embed = discord.Embed(
                    title="🖼️ 멤버 서버 전용 아바타 변경",
                    description=(
                        f"👤 **멤버:** {after.mention} (`{after.display_name}` / **ID: `{after.id}`**)\n"
                        f"🔄 **변경 내역:** {b_av} ➡️ {a_av}"
                    ),
                    color=discord.Color.blurple(),
                    timestamp=now_kst,
                )
                embed.set_thumbnail(url=after.display_avatar.url if hasattr(after, "display_avatar") else None)
                try:
                    await ch_av.send(embed=embed)
                except Exception:
                    pass

    # ==========================================
    # 4. 🛡️ Mod/Admin & 감사 로그 전용 이벤트 (중복 발송 방지 + 오토모드/웹훅/강제연결종료/사운드보드/온보딩/레이드 보안 라우팅)
    # ==========================================
    # 전용 이벤트 리스너(on_guild_channel_*, on_guild_role_*, on_member_*, on_thread_*, on_invite_*, on_automod_action 등)에서
    # 이미 더 풍부한 임베드로 처리하는 액션은 on_audit_log_entry_create에서 중복 전송하지 않습니다.
    _DEDICATED_LISTENER_AUDIT_ACTIONS = frozenset({
        "guild_update",
        "channel_create",
        "channel_update",
        "channel_delete",
        "overwrite_create",
        "overwrite_update",
        "overwrite_delete",
        "kick",
        "ban",
        "unban",
        "member_update",
        "member_role_update",
        "role_create",
        "role_update",
        "role_delete",
        "invite_create",
        "invite_delete",
        "emoji_create",
        "emoji_update",
        "emoji_delete",
        "sticker_create",
        "sticker_update",
        "sticker_delete",
        "scheduled_event_create",
        "scheduled_event_update",
        "scheduled_event_delete",
        "thread_create",
        "thread_update",
        "thread_delete",
        "message_delete",
        "message_bulk_delete",
        "message_pin",
        "message_unpin",
        "automod_block_message",
        "automod_flag_message",
        "automod_timeout_member",
        "automod_quarantine_user",
    })

    @staticmethod
    def _audit_extra_get(extra: Any, key: str) -> Any:
        if extra is None:
            return None
        if isinstance(extra, dict):
            return extra.get(key)
        return getattr(extra, key, None)

    def _format_audit_target(
        self,
        guild: discord.Guild,
        entry: discord.AuditLogEntry,
        raw_action: str,
    ) -> str:
        target = getattr(entry, "target", None)
        if isinstance(target, (discord.abc.User, discord.Role, discord.abc.GuildChannel, discord.Thread)):
            return f"{target.mention} (`{target}` / **ID: `{target.id}`**)"

        raw_tid = getattr(target, "id", None) if target is not None else getattr(entry, "_target_id", None)
        tid_int: Optional[int] = None
        if raw_tid is not None:
            try:
                tid_int = int(raw_tid)
            except (ValueError, TypeError):
                tid_int = None

        if tid_int is not None:
            if guild is not None and getattr(guild, "id", None) == tid_int:
                return f"🏠 `{guild.name}` (**서버 ID: `{tid_int}`**)"
            resolved = None
            if guild is not None:
                if hasattr(guild, "get_channel"):
                    resolved = guild.get_channel(tid_int)
                if resolved is None and hasattr(guild, "get_thread"):
                    resolved = guild.get_thread(tid_int)
                if resolved is None and hasattr(guild, "get_role"):
                    resolved = guild.get_role(tid_int)
                if resolved is None and hasattr(guild, "get_member"):
                    resolved = guild.get_member(tid_int)
                if resolved is None and hasattr(guild, "get_scheduled_event"):
                    resolved = guild.get_scheduled_event(tid_int)
            if resolved is not None:
                mention = getattr(resolved, "mention", None)
                r_name = getattr(resolved, "name", str(resolved))
                if mention:
                    return f"{mention} (`{r_name}` / **ID: `{tid_int}`**)"
                return f"`{r_name}` (**ID: `{tid_int}`**)"

            t_name = getattr(target, "name", None) if target is not None else None
            if not t_name and hasattr(entry, "before") and entry.before:
                t_name = getattr(entry.before, "name", None)
            if not t_name and hasattr(entry, "after") and entry.after:
                t_name = getattr(entry.after, "name", None)
            return f"`{t_name}` (**ID: `{tid_int}`**)" if t_name else f"**ID: `{tid_int}`**"

        if target is None:
            if raw_action in ("member_move", "member_disconnect"):
                return "*(음성 채널 멤버 — 디스코드 정책상 감사 로그에 개별 대상 미기재)*"
            if raw_action in (
                "guild_profile_update",
                "guild_member_verification_update",
                "guild_migrate_pin_permission",
                "guild_migrate_bypass_slowmode_permission",
                "guild_incident_action_update",
                "onboarding_create",
                "onboarding_update",
                "home_settings_create",
                "home_settings_update",
            ) and guild is not None:
                return f"🏠 `{guild.name}` (**서버 ID: `{guild.id}`**)"
            return "*(없음)*"
        return f"`{target}`"

    @commands.Cog.listener()
    async def on_automod_action(self, execution):
        """디스코드 공식 오토모드(AutoMod) 실시간 조치(메시지 차단·경고 알림·타임아웃·유저 격리)를 감지합니다."""
        guild = getattr(execution, "guild", None)
        if not guild:
            return
        data = core.get_cached_data_ro()
        execution_channel = getattr(execution, "channel", None)
        execution_channel_id = getattr(execution, "channel_id", None) or getattr(execution_channel, "id", None)
        if self._is_configured_log_channel(guild, data, execution_channel_id):
            return
        ch = self._get_log_channel(guild, data, category_key="mod_admin", sub_event_key="automod_action")
        if not ch:
            return

        action_obj = getattr(execution, "action", None)
        raw_act_obj = getattr(action_obj, "type", None)
        act_type_id = getattr(raw_act_obj, "value", raw_act_obj if isinstance(raw_act_obj, int) else None)
        act_id_to_key = {
            1: "block_message",
            2: "send_alert_message",
            3: "timeout",
            4: "block_member_interaction",
        }
        if isinstance(act_type_id, int) and act_type_id in act_id_to_key:
            act_type = act_id_to_key[act_type_id]
        else:
            act_type = str(raw_act_obj or "").replace("AutoModRuleActionType.", "").strip().lower()
        act_kr_map = {
            "block_message": "🚫 메시지 전송 차단",
            "send_alert_message": "⚠️ 관리 채널 경고 알림",
            "timeout": "⏳ 멤버 자동 타임아웃",
            "quarantine_user": "🔒 유저 프로필/활동 격리",
            "block_member_interaction": "🔒 멤버 상호작용 차단(격리)",
        }
        if act_type in act_kr_map:
            act_kr = act_kr_map[act_type]
        elif isinstance(act_type_id, int):
            act_kr = f"🤖 오토모드 조치 (코드 #{act_type_id})"
        else:
            m_unk = re.fullmatch(r"unknown_(\d+)", act_type)
            act_kr = f"🤖 오토모드 조치 (코드 #{m_unk.group(1)})" if m_unk else f"🤖 오토모드 조치 ({act_type or '실행'})"

        member = getattr(execution, "member", None)
        user_id = getattr(execution, "user_id", None) or getattr(member, "id", None)
        if member:
            user_str = f"{member.mention} (`{member.display_name}` / **ID: `{member.id}`**)"
        elif user_id:
            user_str = f"<@{user_id}> (**ID: `{user_id}`**)"
        else:
            user_str = "*(알 수 없음)*"

        target_ch = getattr(execution, "channel", None)
        ch_id = getattr(execution, "channel_id", None)
        ch_str = target_ch.mention if target_ch and hasattr(target_ch, "mention") else (f"<#{ch_id}>" if ch_id else "*(채널 없음)*")

        rule_id = getattr(execution, "rule_id", None)
        matched_kw = getattr(execution, "matched_keyword", None)
        matched_cnt = getattr(execution, "matched_content", None)
        raw_cnt = getattr(execution, "content", None)
        custom_msg = getattr(action_obj, "custom_message", None)

        detail_lines = [
            f"👤 **대상 유저:** {user_str}",
            f"📢 **발생 채널:** {ch_str}",
            f"🛡️ **적용 조치:** `{act_kr}`" + (f" (규칙 ID: `{rule_id}`)" if rule_id else ""),
        ]
        if matched_kw:
            detail_lines.append(f"🔑 **감지 사유(키워드/패턴):** `{matched_kw}`")
        if matched_cnt:
            detail_lines.append(f"🎯 **매칭된 텍스트:** `{matched_cnt}`")
        if custom_msg:
            detail_lines.append(f"💬 **표시된 차단 안내 메시지:** `{custom_msg}`")
        if raw_cnt:
            snippet = _escape_codeblock_text(str(raw_cnt))
            detail_lines.append(f"\n📝 **차단/감지된 원본 메시지 내용:**\n```text\n{snippet}\n```")

        embed = discord.Embed(
            title=f"🤖 오토모드(AutoMod) 작동: {act_kr}",
            description="\n".join(detail_lines),
            color=discord.Color.red() if act_type in ("block_message", "timeout", "quarantine_user", "block_member_interaction") else discord.Color.orange(),
            timestamp=datetime.datetime.now(core.KST),
        )
        _avatar_url = getattr(getattr(member, "display_avatar", None), "url", None)
        if _avatar_url:
            embed.set_thumbnail(url=_avatar_url)
        try:
            await ch.send(embed=embed)
        except Exception:
            pass

    async def _handle_voice_mod_audit_fallback(
        self,
        entry: discord.AuditLogEntry,
        after_map: dict[str, Any],
    ) -> None:
        """on_voice_state_update가 캐시 누락/비접속 등으로 놓친 서버 마이크·헤드셋 강제 조치를 감사 로그로 보완 기록합니다."""
        try:
            await asyncio.sleep(2.2)
        except asyncio.CancelledError:
            return
        guild = getattr(entry, "guild", None)
        if not guild:
            return
        entry_id = getattr(entry, "id", None)
        if entry_id is not None and entry_id in self._consumed_audit_entry_ids:
            return
        target = getattr(entry, "target", None)
        raw_tid = getattr(target, "id", None) if target is not None else getattr(entry, "_target_id", None)
        try:
            tid_int = int(raw_tid) if raw_tid is not None else None
        except (ValueError, TypeError):
            tid_int = None
        if tid_int is not None:
            last_logged = self._recent_voice_mod_logs.get((guild.id, tid_int), 0.0)
            if (time.monotonic() - last_logged) < 4.5:
                return

        member_obj = target if isinstance(target, discord.Member) else (
            guild.get_member(tid_int) if (tid_int is not None and hasattr(guild, "get_member")) else None
        )
        v_state = getattr(member_obj, "voice", None) if member_obj is not None else None
        v_ch = getattr(v_state, "channel", None) if v_state is not None else None

        data = core.get_cached_data_ro()
        if v_ch is not None and self._is_configured_log_channel(guild, data, getattr(v_ch, "id", None)):
            return
        ch_vmod = self._get_log_channel(guild, data, category_key="mod_admin", sub_event_key="voice_mod")
        if not ch_vmod:
            return

        before_map = self._extract_audit_before_map(entry)
        mute_change: tuple[bool | None, bool] | None = None
        deaf_change: tuple[bool | None, bool] | None = None
        if "mute" in after_map and after_map["mute"] is not None:
            bm = before_map.get("mute")
            mute_change = (bool(bm) if bm is not None else (not bool(after_map["mute"])), bool(after_map["mute"]))
        if "deaf" in after_map and after_map["deaf"] is not None:
            bd = before_map.get("deaf")
            deaf_change = (bool(bd) if bd is not None else (not bool(after_map["deaf"])), bool(after_map["deaf"]))
        if mute_change is None and deaf_change is None:
            return

        self._consume_audit_entry(entry)
        if tid_int is not None:
            self._recent_voice_mod_logs[(guild.id, tid_int)] = time.monotonic()

        actor_str, actor_id = await self._resolve_audit_actor_async(guild, entry)
        target_user_str = self._format_audit_target(guild, entry, "member_update")
        target_avatar = getattr(getattr(member_obj or target, "display_avatar", None), "url", None)
        after_mute_state = (
            bool(after_map["mute"])
            if "mute" in after_map and after_map["mute"] is not None
            else (bool(v_state.mute) if v_state is not None else None)
        )
        after_deaf_state = (
            bool(after_map["deaf"])
            if "deaf" in after_map and after_map["deaf"] is not None
            else (bool(v_state.deaf) if v_state is not None else None)
        )
        embed = self._build_server_voice_mod_embed(
            target_user_str=target_user_str,
            target_id=tid_int,
            target_avatar_url=target_avatar,
            channel=v_ch,
            actor_str=actor_str,
            actor_id=actor_id,
            reason=getattr(entry, "reason", None),
            has_audit_perm=True,
            mute_change=mute_change,
            deaf_change=deaf_change,
            after_mute_state=after_mute_state,
            after_deaf_state=after_deaf_state,
            now_kst=datetime.datetime.now(core.KST),
        )
        try:
            await ch_vmod.send(embed=embed)
        except Exception:
            pass

    @commands.Cog.listener()
    async def on_audit_log_entry_create(self, entry: discord.AuditLogEntry):
        if not entry.guild:
            return
        self._record_recent_audit_entry(entry)
        if entry.user and self.bot.user and entry.user.id == self.bot.user.id:
            return

        raw_action, _ = resolve_audit_log_action_key(entry.action)
        if raw_action == "member_update":
            after_map = self._extract_audit_after_map(entry)
            if ("mute" in after_map and after_map["mute"] is not None) or ("deaf" in after_map and after_map["deaf"] is not None):
                try:
                    task = core.spawn_background_task(
                        self._handle_voice_mod_audit_fallback(entry, dict(after_map)),
                        name="logger_voice_mod_fallback",
                    )
                    if task is not None:
                        self._pending_fallback_tasks.add(task)
                        task.add_done_callback(self._pending_fallback_tasks.discard)
                except RuntimeError:
                    pass
            return
        if raw_action in self._DEDICATED_LISTENER_AUDIT_ACTIONS:
            return

        # 액션 성격에 따라 정확한 카테고리와 세부 항목(sub_event_key)으로 라우팅
        if raw_action == "member_prune":
            cat_key, sub_key = "mod_admin", "kick_prune"
        elif raw_action in ("member_move", "member_disconnect"):
            cat_key, sub_key = "mod_admin", "voice_mod"
        elif raw_action.startswith("webhook_") or raw_action == "invite_update":
            cat_key, sub_key = "channels", "invites_webhooks"
        elif raw_action.startswith("voice_channel_status_") or raw_action.startswith("hang_status_"):
            cat_key, sub_key = "channels", "channel_update"
        elif raw_action.startswith("soundboard_sound_"):
            cat_key, sub_key = "server", "stickers_sounds"
        elif raw_action.startswith("stage_instance_") or raw_action.startswith("guild_scheduled_event_exception_"):
            cat_key, sub_key = "server", "scheduled_events"
        elif (
            raw_action == "bot_add"
            or raw_action.startswith("integration_")
            or raw_action.startswith("onboarding_")
            or raw_action.startswith("home_settings_")
            or raw_action.startswith("guild_home_")
            or raw_action == "clyde_ai_profile_update"
        ):
            cat_key, sub_key = "server", "integrations_bots"
        elif (
            raw_action.startswith("creator_monetization_")
            or raw_action.startswith("role_subscription_template_")
            or raw_action in (
                "guild_profile_update",
                "guild_member_verification_update",
                "guild_migrate_pin_permission",
                "guild_migrate_bypass_slowmode_permission",
                "guild_incident_action_update",
            )
        ):
            cat_key, sub_key = "server", "guild_update"
        else:
            cat_key, sub_key = "mod_admin", "automod_action"

        data = core.get_cached_data_ro()
        audit_channel_ids = []
        extra = getattr(entry, "extra", None)
        extra_channel = self._audit_extra_get(extra, "channel") if extra else None
        extra_channel_id = self._audit_extra_get(extra, "channel_id") if extra else None
        if extra_channel_id is None:
            extra_channel_id = getattr(extra_channel, "id", None)
        if extra_channel_id:
            try:
                audit_channel_ids.append(int(extra_channel_id))
            except (TypeError, ValueError):
                pass
        if cat_key == "channels":
            target_id = getattr(getattr(entry, "target", None), "id", None)
            if target_id:
                audit_channel_ids.append(target_id)
        if any(self._is_configured_log_channel(entry.guild, data, channel_id) for channel_id in audit_channel_ids):
            return
        ch = self._get_log_channel(entry.guild, data, category_key=cat_key, sub_event_key=sub_key)
        if not ch:
            return

        kr_action = format_audit_log_action_kr(entry.action)
        target_info = self._format_audit_target(entry.guild, entry, raw_action)

        actor_str, _ = self._format_audit_actor(entry.guild, entry)
        mod_info = actor_str or "시스템 / 오토모드"

        extra_lines = []
        extra = getattr(entry, "extra", None)
        if extra:
            ex_count = self._audit_extra_get(extra, "count")
            if ex_count is not None:
                extra_lines.append(f"• **적용 수량/인원:** `{ex_count}건`")

            ex_ch = self._audit_extra_get(extra, "channel")
            if ex_ch is not None:
                extra_lines.append(f"• **관련 채널:** {getattr(ex_ch, 'mention', f'`{ex_ch}`')}")
            else:
                ex_ch_id = self._audit_extra_get(extra, "channel_id")
                if ex_ch_id:
                    try:
                        cid_int = int(ex_ch_id)
                        resolved_ch = entry.guild.get_channel(cid_int) if hasattr(entry.guild, "get_channel") else None
                        ch_disp = resolved_ch.mention if resolved_ch and hasattr(resolved_ch, "mention") else f"<#{cid_int}>"
                        extra_lines.append(f"• **관련 채널:** {ch_disp}")
                    except (ValueError, TypeError):
                        extra_lines.append(f"• **관련 채널 ID:** `{ex_ch_id}`")

            ex_status = self._audit_extra_get(extra, "status")
            if ex_status is not None and ex_status != "":
                extra_lines.append(f"• **음성 채널 상태:** `{ex_status}`")
            elif raw_action == "voice_channel_status_delete":
                extra_lines.append("• **음성 채널 상태:** `(상태 삭제됨)`")

            ex_rule_name = self._audit_extra_get(extra, "auto_moderation_rule_name")
            if ex_rule_name:
                extra_lines.append(f"• **오토모드 규칙명:** `{ex_rule_name}`")

            ex_role_name = self._audit_extra_get(extra, "role_name")
            if ex_role_name:
                extra_lines.append(f"• **대상 역할명:** `{ex_role_name}`")

            ex_int_type = self._audit_extra_get(extra, "integration_type")
            if ex_int_type:
                extra_lines.append(f"• **연동 유형:** `{ex_int_type}`")

            ex_app_id = self._audit_extra_get(extra, "application_id")
            if ex_app_id:
                extra_lines.append(f"• **대상 앱 ID:** `{ex_app_id}`")

            ex_msg_id = self._audit_extra_get(extra, "message_id")
            if ex_msg_id:
                extra_lines.append(f"• **관련 메시지 ID:** `{ex_msg_id}`")

            ex_del_days = self._audit_extra_get(extra, "delete_member_days")
            if ex_del_days is not None:
                extra_lines.append(f"• **정리 기준 비활성 일수:** `{ex_del_days}일`")

            ex_removed = self._audit_extra_get(extra, "members_removed")
            if ex_removed is not None:
                extra_lines.append(f"• **정리된 멤버 수:** `{ex_removed}명`")

        diff_lines = extra_lines + format_audit_log_diff(entry)
        diff_str = ("\n\n📝 **상세 내용 및 변경 내역:**\n" + "\n".join(diff_lines)) if diff_lines else ""

        embed = discord.Embed(
            title=f"⚖️ 감사 로그 감지: {kr_action}",
            description=(
                f"👮 **실행자:** {mod_info}\n"
                f"🎯 **대상:** {target_info}\n"
                f"💬 **상세 사유:** `{entry.reason or '사유 미입력'}`"
                f"{diff_str}"
            ),
            color=discord.Color.dark_gold(),
            timestamp=datetime.datetime.now(core.KST),
        )
        try:
            await ch.send(embed=embed)
        except Exception:
            pass

    # ==========================================
    # 5. 📢 Channels (생성, 삭제, 수정, 포럼/미디어 태그, 스레드, 초대 링크)
    # ==========================================
    @commands.Cog.listener()
    async def on_guild_channel_create(self, channel: discord.abc.GuildChannel):
        if not channel.guild:
            return
        data = core.get_cached_data_ro()
        if self._is_configured_log_channel(channel.guild, data, channel.id):
            return
        ch = self._get_log_channel(channel.guild, data, category_key="channels", sub_event_key="channel_create")
        if not ch:
            return

        ch_type_kr = format_channel_type_kr(channel.type)
        cat_line = f"\n📁 **상위 카테고리:** `{channel.category.name}`" if getattr(channel, "category", None) else ""
        audit_entry = await self._fetch_recent_audit_entry(
            channel.guild, discord.AuditLogAction.channel_create, target_id=channel.id
        )
        mod_line = ""
        if audit_entry and audit_entry.user:
            mod_line = (
                f"\n👮 **생성 실행자:** {audit_entry.user.mention} (`{audit_entry.user}` / **ID: `{audit_entry.user.id}`**)"
                f"\n💬 **상세 사유:** `{audit_entry.reason or '사유 미입력'}`"
            )
        topic_line = f"\n📝 **채널 주제:** `{channel.topic}`" if getattr(channel, "topic", None) else ""

        embed = discord.Embed(
            title="➕ 채널 생성",
            description=(
                f"📢 **생성된 채널:** {channel.mention} (`#{core.format_channel_display_name(channel)}` / **ID: `{channel.id}`**)\n"
                f"🏷️ **채널 유형:** `{ch_type_kr}`"
                f"{cat_line}"
                f"{topic_line}"
                f"{mod_line}"
            ),
            color=discord.Color.teal(),
            timestamp=datetime.datetime.now(core.KST),
        )
        try:
            await ch.send(embed=embed)
        except Exception:
            pass

    @commands.Cog.listener()
    async def on_webhooks_update(self, channel: discord.abc.GuildChannel):
        ch_id = getattr(channel, "id", None)
        if ch_id:
            old_wh = _LOG_WEBHOOK_CACHE.pop(ch_id, None)
            if old_wh is not None:
                _LOG_WEBHOOK_HAS_UPLOADED_AVATAR.discard(getattr(old_wh, "id", None))
            _LOG_WEBHOOK_PERM_NOTICED_CHANNELS.discard(ch_id)

    @commands.Cog.listener()
    async def on_guild_channel_delete(self, channel: discord.abc.GuildChannel):
        ch_id = getattr(channel, "id", None)
        if ch_id:
            old_wh = _LOG_WEBHOOK_CACHE.pop(ch_id, None)
            if old_wh is not None:
                _LOG_WEBHOOK_HAS_UPLOADED_AVATAR.discard(getattr(old_wh, "id", None))
            _LOG_WEBHOOK_LOCKS.pop(ch_id, None)
            _LOG_WEBHOOK_PERM_NOTICED_CHANNELS.discard(ch_id)
        if not channel.guild:
            return
        _DELETED_CHANNELS_SCAN_CACHE.pop(channel.guild.id, None)
        data = core.get_cached_data_ro()
        ch_display_name = core.format_channel_display_name(channel)
        if ch_id:
            try:
                await asyncio.to_thread(
                    chat_archive_core.mark_channel_deleted,
                    channel.guild.id,
                    ch_id,
                    channel_name=ch_display_name,
                )
            except Exception:
                pass
        if self._is_configured_log_channel(channel.guild, data, ch_id):
            return
        ch = self._get_log_channel(channel.guild, data, category_key="channels", sub_event_key="channel_delete")
        if not ch:
            return

        ch_type_kr = format_channel_type_kr(channel.type)
        cat_line = f"\n📁 **상위 카테고리:** `{channel.category.name}`" if getattr(channel, "category", None) else ""
        audit_entry = await self._fetch_recent_audit_entry(
            channel.guild, discord.AuditLogAction.channel_delete, target_id=channel.id
        )
        mod_line = ""
        if audit_entry and audit_entry.user:
            mod_line = (
                f"\n👮 **삭제 실행자:** {audit_entry.user.mention} (`{audit_entry.user}` / **ID: `{audit_entry.user.id}`**)"
                f"\n💬 **상세 사유:** `{audit_entry.reason or '사유 미입력'}`"
            )

        deleted_details = []
        if getattr(channel, "topic", None):
            deleted_details.append(f"• **삭제된 채널 주제:** `{channel.topic}`")
        if getattr(channel, "slowmode_delay", 0):
            deleted_details.append(f"• **슬로우 모드:** `{channel.slowmode_delay}초`")
        if getattr(channel, "nsfw", False):
            deleted_details.append("• **연령 제한(NSFW):** `활성화되어 있었음`")
        if getattr(channel, "bitrate", 0):
            deleted_details.append(f"• **음성 비트레이트:** `{channel.bitrate // 1000}kbps`")
        if getattr(channel, "user_limit", 0):
            deleted_details.append(f"• **음성 인원 제한:** `{channel.user_limit}명`")
        if getattr(channel, "available_tags", None):
            t_names = [getattr(t, "name", str(t)) for t in channel.available_tags]
            if t_names:
                deleted_details.append(f"• **삭제된 포럼/미디어 태그({len(t_names)}개):** `{', '.join(t_names)}`")
        if getattr(channel, "overwrites", None):
            ow_targets = [
                (t.mention if hasattr(t, "mention") else f"`{getattr(t, 'name', str(t))}`")
                for t in list(channel.overwrites.keys())
            ]
            if ow_targets:
                deleted_details.append(f"• **설정되어 있던 권한 덮어쓰기 대상:** {', '.join(ow_targets)}")

        details_block = ("\n\n📝 **삭제된 채널 상세 정보:**\n" + "\n".join(deleted_details)) if deleted_details else ""

        # 채널 삭제 시 SQLite 아카이브 + 메모리 캐시(_recent_messages) 대화록 자동 백업
        arch_cfg = chat_archive_core.get_archive_config(data, channel.guild.id)
        backup_file = None
        backup_line = ""
        if ch_id and arch_cfg.get("auto_backup_on_channel_delete", True):
            merged_msgs = await self._collect_merged_channel_messages(channel.guild.id, ch_id, limit=2000, pop_ram=True)
            if merged_msgs:
                txt_bytes = await asyncio.to_thread(
                    chat_archive_core.format_transcript_txt,
                    getattr(channel.guild, "name", "서버"),
                    ch_display_name,
                    ch_id,
                    merged_msgs,
                    source_label="채널 삭제 시 자동 백업 (아카이브 + 최근 캐시 병합)",
                    is_deleted_channel=True,
                )
                backup_file = discord.File(io.BytesIO(txt_bytes), filename=f"deleted_channel_{ch_id}_transcript.txt")
                backup_line = f"\n📜 **자동 백업 대화록:** `{len(merged_msgs):,}건` 첨부 완료 (아카이브 + 최근 캐시)"

        embed = discord.Embed(
            title="➖ 채널 삭제",
            description=(
                f"📢 **삭제된 채널:** `#{ch_display_name}` (**ID: `{channel.id}`**)\n"
                f"🏷️ **채널 유형:** `{ch_type_kr}`"
                f"{cat_line}"
                f"{mod_line}"
                f"{backup_line}"
                f"{details_block}"
            ),
            color=discord.Color.dark_red(),
            timestamp=datetime.datetime.now(core.KST),
        )
        try:
            if backup_file is not None:
                await ch.send(embed=embed, file=backup_file)
            else:
                await ch.send(embed=embed)
        except Exception:
            pass

    @commands.Cog.listener()
    async def on_guild_channel_update(self, before: discord.abc.GuildChannel, after: discord.abc.GuildChannel):
        if not before.guild:
            return
        data = core.get_cached_data_ro()
        if self._is_configured_log_channel(before.guild, data, after.id):
            return
        ch = self._get_log_channel(before.guild, data, category_key="channels", sub_event_key="channel_update")
        if not ch:
            return

        changes = []
        if before.name != after.name:
            changes.append(f"• **채널 이름:** `#{core.format_channel_display_name(before)}` ➡️ `#{core.format_channel_display_name(after)}`")
        if hasattr(before, "topic") and hasattr(after, "topic") and before.topic != after.topic:
            b_top = f"`{before.topic}`" if before.topic else "(없음)"
            a_top = f"`{after.topic}`" if after.topic else "(없음)"
            changes.append(f"• **채널 주제:** {b_top} ➡️ {a_top}")
        if getattr(before, "category", None) != getattr(after, "category", None):
            b_cat = f"`{before.category.name}`" if getattr(before, "category", None) else "(카테고리 없음)"
            a_cat = f"`{after.category.name}`" if getattr(after, "category", None) else "(카테고리 없음)"
            changes.append(f"• **상위 카테고리:** {b_cat} ➡️ {a_cat}")
        if getattr(before, "slowmode_delay", 0) != getattr(after, "slowmode_delay", 0):
            changes.append(f"• **슬로우 모드(느린 모드):** `{getattr(before, 'slowmode_delay', 0)}초` ➡️ `{getattr(after, 'slowmode_delay', 0)}초`")
        if getattr(before, "default_thread_slowmode_delay", 0) != getattr(after, "default_thread_slowmode_delay", 0):
            changes.append(
                f"• **게시글/스레드 기본 슬로우 모드:** `{getattr(before, 'default_thread_slowmode_delay', 0)}초` ➡️ `{getattr(after, 'default_thread_slowmode_delay', 0)}초`"
            )
        if getattr(before, "nsfw", False) != getattr(after, "nsfw", False):
            b_nsfw = "연령 제한(NSFW)" if before.nsfw else "일반 채널"
            a_nsfw = "연령 제한(NSFW)" if after.nsfw else "일반 채널"
            changes.append(f"• **연령 제한(NSFW):** `{b_nsfw}` ➡️ `{a_nsfw}`")
        if getattr(before, "bitrate", 0) != getattr(after, "bitrate", 0):
            changes.append(f"• **음성 비트레이트:** `{before.bitrate // 1000}kbps` ➡️ `{after.bitrate // 1000}kbps`")
        if getattr(before, "user_limit", 0) != getattr(after, "user_limit", 0):
            b_lim = f"{before.user_limit}명" if before.user_limit else "무제한"
            a_lim = f"{after.user_limit}명" if after.user_limit else "무제한"
            changes.append(f"• **음성 인원 제한:** `{b_lim}` ➡️ `{a_lim}`")
        if getattr(before, "rtc_region", None) != getattr(after, "rtc_region", None):
            changes.append(f"• **음성 채널 지역:** `{before.rtc_region or '자동'}` ➡️ `{after.rtc_region or '자동'}`")
        if getattr(before, "default_auto_archive_duration", None) != getattr(after, "default_auto_archive_duration", None):
            changes.append(f"• **스레드 자동 보관 시간:** `{before.default_auto_archive_duration}분` ➡️ `{after.default_auto_archive_duration}분`")

        # 포럼 / 미디어 채널 전용 태그 및 레이아웃 변경 감지
        if hasattr(before, "available_tags") and hasattr(after, "available_tags"):
            b_tags = {getattr(t, "name", str(t)) for t in (getattr(before, "available_tags", None) or [])}
            a_tags = {getattr(t, "name", str(t)) for t in (getattr(after, "available_tags", None) or [])}
            added_tags = sorted(a_tags - b_tags)
            removed_tags = sorted(b_tags - a_tags)
            if added_tags:
                changes.append(f"• **➕ 포럼/미디어 태그 추가:** `{', '.join(added_tags)}`")
            if removed_tags:
                changes.append(f"• **➖ 포럼/미디어 태그 삭제:** `{', '.join(removed_tags)}`")
        if getattr(before, "default_reaction_emoji", None) != getattr(after, "default_reaction_emoji", None):
            changes.append(
                f"• **포럼 기본 반응 이모지:** `{getattr(before, 'default_reaction_emoji', None) or '없음'}` ➡️ `{getattr(after, 'default_reaction_emoji', None) or '없음'}`"
            )
        if getattr(before, "default_sort_order", None) != getattr(after, "default_sort_order", None):
            changes.append(
                f"• **포럼 기본 정렬 순서:** `{getattr(before, 'default_sort_order', None) or '기본'}` ➡️ `{getattr(after, 'default_sort_order', None) or '기본'}`"
            )
        if getattr(before, "default_layout", None) != getattr(after, "default_layout", None):
            changes.append(
                f"• **포럼 기본 레이아웃:** `{getattr(before, 'default_layout', None) or '기본'}` ➡️ `{getattr(after, 'default_layout', None) or '기본'}`"
            )

        # 권한 덮어쓰기(Permissions Overwrites) 비교
        has_ow_change = False
        if hasattr(before, "overwrites") and hasattr(after, "overwrites") and before.overwrites != after.overwrites:
            has_ow_change = True
            b_targets = set(before.overwrites.keys())
            a_targets = set(after.overwrites.keys())

            for target in a_targets - b_targets:
                target_str = target.mention if hasattr(target, "mention") else f"`{getattr(target, 'name', str(target))}`"
                a_ow = after.overwrites[target]
                p_allow = [PERM_KR_MAP.get(perm, perm) for perm, val in a_ow if val is True]
                p_deny = [PERM_KR_MAP.get(perm, perm) for perm, val in a_ow if val is False]
                ow_extra = []
                if p_allow:
                    ow_extra.append(f"✅ 허용: {', '.join(p_allow)}")
                if p_deny:
                    ow_extra.append(f"❌ 거부: {', '.join(p_deny)}")
                detail_sfx = f" ({' / '.join(ow_extra)})" if ow_extra else ""
                changes.append(f"• **🔐 권한 덮어쓰기 추가:** {target_str}{detail_sfx}")

            for target in b_targets - a_targets:
                target_str = target.mention if hasattr(target, "mention") else f"`{getattr(target, 'name', str(target))}`"
                b_ow = before.overwrites[target]
                p_allow = [PERM_KR_MAP.get(perm, perm) for perm, val in b_ow if val is True]
                p_deny = [PERM_KR_MAP.get(perm, perm) for perm, val in b_ow if val is False]
                ow_extra = []
                if p_allow:
                    ow_extra.append(f"삭제 전 허용: {', '.join(p_allow)}")
                if p_deny:
                    ow_extra.append(f"삭제 전 거부: {', '.join(p_deny)}")
                detail_sfx = f" ({' / '.join(ow_extra)})" if ow_extra else ""
                changes.append(f"• **🔓 권한 덮어쓰기 제거:** {target_str}{detail_sfx}")

            for target in a_targets & b_targets:
                b_ow, a_ow = before.overwrites[target], after.overwrites[target]
                if b_ow != a_ow:
                    target_str = target.mention if hasattr(target, "mention") else f"`{getattr(target, 'name', str(target))}`"
                    p_allowed, p_denied, p_neutral = [], [], []
                    for perm, val in a_ow:
                        old_val = getattr(b_ow, perm)
                        if val != old_val:
                            kr_perm = PERM_KR_MAP.get(perm, perm)
                            if val is True:
                                p_allowed.append(kr_perm)
                            elif val is False:
                                p_denied.append(kr_perm)
                            elif val is None:
                                p_neutral.append(kr_perm)
                    ow_details = []
                    if p_allowed:
                        ow_details.append(f"✅ 허용: {', '.join(p_allowed)}")
                    if p_denied:
                        ow_details.append(f"❌ 거부: {', '.join(p_denied)}")
                    if p_neutral:
                        ow_details.append(f"⚪ 초기화: {', '.join(p_neutral)}")
                    changes.append(f"• **🔐 권한 덮어쓰기 변경 ({target_str}):** {' / '.join(ow_details)}")

        if changes:
            audit_entry = await self._fetch_recent_audit_entry(
                before.guild, discord.AuditLogAction.channel_update, target_id=after.id
            )
            if not audit_entry and has_ow_change:
                for ow_act in (
                    discord.AuditLogAction.overwrite_update,
                    discord.AuditLogAction.overwrite_create,
                    discord.AuditLogAction.overwrite_delete,
                ):
                    audit_entry = await self._fetch_recent_audit_entry(before.guild, ow_act, target_id=after.id)
                    if audit_entry:
                        break
            mod_line = ""
            if audit_entry and audit_entry.user:
                mod_line = (
                    f"\n👮 **실행 관리자:** {audit_entry.user.mention} (`{audit_entry.user}` / **ID: `{audit_entry.user.id}`**)"
                    + (f"\n💬 **상세 사유:** `{audit_entry.reason}`" if audit_entry.reason else "")
                )

            embed = discord.Embed(
                title="✏️ 채널 설정 변경",
                description=(
                    f"📢 **대상 채널:** {after.mention} (`#{after.name}` / **ID: `{after.id}`**)"
                    f"{mod_line}\n\n"
                    + "\n".join(changes)
                ),
                color=discord.Color.gold(),
                timestamp=datetime.datetime.now(core.KST),
            )
            try:
                await ch.send(embed=embed)
            except Exception:
                pass

    @commands.Cog.listener()
    async def on_thread_create(self, thread: discord.Thread):
        if not thread.guild:
            return
        data = core.get_cached_data_ro()
        if self._is_configured_log_channel(thread.guild, data, thread.id) or self._is_configured_log_channel(
            thread.guild, data, getattr(thread.parent, "id", None)
        ):
            return
        ch = self._get_log_channel(thread.guild, data, category_key="channels", sub_event_key="threads")
        if not ch:
            return

        parent_str = thread.parent.mention if thread.parent else "*(상위 채널 없음)*"
        owner_str = f"<@{thread.owner_id}>" if thread.owner_id else "*(알 수 없음)*"
        embed = discord.Embed(
            title="🧵 스레드 생성",
            description=(
                f"🧵 **생성된 스레드:** {thread.mention} (`{thread.name}` / **ID: `{thread.id}`**)\n"
                f"📢 **상위 채널:** {parent_str}\n"
                f"👤 **생성자:** {owner_str}"
            ),
            color=discord.Color.teal(),
            timestamp=datetime.datetime.now(core.KST),
        )
        try:
            await ch.send(embed=embed)
        except Exception:
            pass

    @commands.Cog.listener()
    async def on_thread_delete(self, thread: discord.Thread):
        if not thread.guild:
            return
        data = core.get_cached_data_ro()
        if self._is_configured_log_channel(thread.guild, data, thread.id) or self._is_configured_log_channel(
            thread.guild, data, getattr(thread.parent, "id", None)
        ):
            return
        ch = self._get_log_channel(thread.guild, data, category_key="channels", sub_event_key="threads")
        if not ch:
            return

        parent_str = thread.parent.mention if thread.parent else "*(상위 채널 없음)*"
        owner_line = f"\n👤 **원본 스레드 작성자:** <@{thread.owner_id}>" if getattr(thread, "owner_id", None) else ""
        audit_entry = await self._fetch_recent_audit_entry(
            thread.guild, discord.AuditLogAction.thread_delete, target_id=thread.id
        )
        mod_line = ""
        if audit_entry and audit_entry.user:
            mod_line = (
                f"\n👮 **삭제 실행자:** {audit_entry.user.mention} (`{audit_entry.user}` / **ID: `{audit_entry.user.id}`**)"
                f"\n💬 **상세 사유:** `{audit_entry.reason or '사유 미입력'}`"
            )
        embed = discord.Embed(
            title="🗑️ 스레드 삭제",
            description=(
                f"🧵 **삭제된 스레드:** `{thread.name}` (**ID: `{thread.id}`**)\n"
                f"📢 **상위 채널:** {parent_str}"
                f"{owner_line}"
                f"{mod_line}"
            ),
            color=discord.Color.dark_red(),
            timestamp=datetime.datetime.now(core.KST),
        )
        try:
            await ch.send(embed=embed)
        except Exception:
            pass

    @commands.Cog.listener()
    async def on_thread_update(self, before: discord.Thread, after: discord.Thread):
        if not before.guild:
            return
        data = core.get_cached_data_ro()
        if self._is_configured_log_channel(before.guild, data, after.id) or self._is_configured_log_channel(
            before.guild, data, getattr(after.parent, "id", None)
        ):
            return
        ch = self._get_log_channel(before.guild, data, category_key="channels", sub_event_key="threads")
        if not ch:
            return

        changes = []
        if before.name != after.name:
            changes.append(f"• **스레드 이름:** `{before.name}` ➡️ `{after.name}`")
        if before.archived != after.archived:
            changes.append(f"• **보관 상태:** `{'보관됨' if after.archived else '보관 해제'}`")
        if before.locked != after.locked:
            changes.append(f"• **잠금 상태:** `{'잠금됨' if after.locked else '잠금 해제'}`")
        if getattr(before, "slowmode_delay", 0) != getattr(after, "slowmode_delay", 0):
            changes.append(f"• **슬로우 모드:** `{before.slowmode_delay}초` ➡️ `{after.slowmode_delay}초`")

        if changes:
            audit_entry = await self._fetch_recent_audit_entry(
                before.guild, discord.AuditLogAction.thread_update, target_id=after.id
            )
            mod_line = ""
            if audit_entry and audit_entry.user:
                mod_line = (
                    f"\n👮 **실행자:** {audit_entry.user.mention} (`{audit_entry.user}`)"
                    + (f"\n💬 **상세 사유:** `{audit_entry.reason}`" if audit_entry.reason else "")
                )
            embed = discord.Embed(
                title="✏️ 스레드 상태/설정 변경",
                description=(
                    f"🧵 **스레드:** {after.mention} (`{after.name}` / **ID: `{after.id}`**)"
                    f"{mod_line}\n\n"
                    + "\n".join(changes)
                ),
                color=discord.Color.gold(),
                timestamp=datetime.datetime.now(core.KST),
            )
            try:
                await ch.send(embed=embed)
            except Exception:
                pass

    @commands.Cog.listener()
    async def on_invite_create(self, invite: discord.Invite):
        if not isinstance(invite.guild, discord.Guild):
            return
        data = core.get_cached_data_ro()
        if self._is_configured_log_channel(invite.guild, data, getattr(invite.channel, "id", None)):
            return
        ch = self._get_log_channel(invite.guild, data, category_key="channels", sub_event_key="invites_webhooks")
        if not ch:
            return

        inviter_str = (
            f"{invite.inviter.mention} (`{invite.inviter}` / **ID: `{invite.inviter.id}`**)"
            if invite.inviter
            else "시스템"
        )
        ch_str = invite.channel.mention if hasattr(invite.channel, "mention") else f"`{invite.channel}`"
        max_uses_str = f"{invite.max_uses}회" if invite.max_uses else "무제한"
        max_age_str = self._format_duration_kr(invite.max_age) if invite.max_age else "무제한(영구)"

        embed = discord.Embed(
            title="🔗 초대 링크 생성",
            description=(
                f"🔑 **초대 코드:** `{invite.code}` ({invite.url})\n"
                f"👤 **생성자:** {inviter_str}\n"
                f"📢 **대상 채널:** {ch_str}\n"
                f"⏳ **유효 기간:** `{max_age_str}` · **최대 사용 횟수:** `{max_uses_str}`"
            ),
            color=discord.Color.teal(),
            timestamp=datetime.datetime.now(core.KST),
        )
        try:
            await ch.send(embed=embed)
        except Exception:
            pass

    @commands.Cog.listener()
    async def on_invite_delete(self, invite: discord.Invite):
        if not isinstance(invite.guild, discord.Guild):
            return
        data = core.get_cached_data_ro()
        if self._is_configured_log_channel(invite.guild, data, getattr(invite.channel, "id", None)):
            return
        ch = self._get_log_channel(invite.guild, data, category_key="channels", sub_event_key="invites_webhooks")
        if not ch:
            return

        ch_str = invite.channel.mention if hasattr(invite.channel, "mention") else f"`{invite.channel}`"
        audit_entry = await self._fetch_recent_audit_entry(invite.guild, discord.AuditLogAction.invite_delete)
        mod_line = ""
        if audit_entry and audit_entry.user:
            mod_line = (
                f"\n👮 **삭제 실행자:** {audit_entry.user.mention} (`{audit_entry.user}` / **ID: `{audit_entry.user.id}`**)"
                f"\n💬 **상세 사유:** `{audit_entry.reason or '사유 미입력'}`"
            )
        inviter_line = f"\n👤 **초대장 생성자:** {invite.inviter.mention} (`{invite.inviter}`)" if getattr(invite, "inviter", None) else ""
        uses_line = f"\n📊 **누적 사용 횟수:** `{invite.uses}회`" if getattr(invite, "uses", None) is not None else ""

        embed = discord.Embed(
            title="🗑️ 초대 링크 삭제/만료",
            description=(
                f"🔑 **삭제된 초대 코드:** `{invite.code}`\n"
                f"📢 **대상 채널:** {ch_str}"
                f"{inviter_line}"
                f"{uses_line}"
                f"{mod_line}"
            ),
            color=discord.Color.orange(),
            timestamp=datetime.datetime.now(core.KST),
        )
        try:
            await ch.send(embed=embed)
        except Exception:
            pass

    # ==========================================
    # 6. 🛡️ Roles (생성, 삭제, 설정, 권한, 순서 스팸 방지)
    # ==========================================
    @commands.Cog.listener()
    async def on_guild_role_create(self, role: discord.Role):
        if not role.guild:
            return
        data = core.get_cached_data_ro()
        ch = self._get_log_channel(role.guild, data, category_key="roles", sub_event_key="role_create")
        if not ch:
            return

        audit_entry = await self._fetch_recent_audit_entry(role.guild, discord.AuditLogAction.role_create, target_id=role.id)
        mod_line = ""
        if audit_entry and audit_entry.user:
            mod_line = (
                f"\n👮 **생성 실행자:** {audit_entry.user.mention} (`{audit_entry.user}` / **ID: `{audit_entry.user.id}`**)"
                f"\n💬 **상세 사유:** `{audit_entry.reason or '사유 미입력'}`"
            )

        embed = discord.Embed(
            title="➕ 역할 생성",
            description=f"🛡️ **생성된 역할:** {role.mention} (`{role.name}` / **ID: `{role.id}`**){mod_line}",
            color=discord.Color.dark_purple(),
            timestamp=datetime.datetime.now(core.KST),
        )
        try:
            await ch.send(embed=embed)
        except Exception:
            pass

    @commands.Cog.listener()
    async def on_guild_role_delete(self, role: discord.Role):
        if not role.guild:
            return
        data = core.get_cached_data_ro()
        ch = self._get_log_channel(role.guild, data, category_key="roles", sub_event_key="role_delete")
        if not ch:
            return

        audit_entry = await self._fetch_recent_audit_entry(role.guild, discord.AuditLogAction.role_delete, target_id=role.id)
        mod_line = ""
        if audit_entry and audit_entry.user:
            mod_line = (
                f"\n👮 **삭제 실행자:** {audit_entry.user.mention} (`{audit_entry.user}` / **ID: `{audit_entry.user.id}`**)"
                f"\n💬 **상세 사유:** `{audit_entry.reason or '사유 미입력'}`"
            )

        color_hex = f"#{role.color.value:06x}" if getattr(role, "color", None) and role.color.value else "기본값"
        flags_str = (
            f"색상: `{color_hex}` · 분리 표시: `{'예' if getattr(role, 'hoist', False) else '아니오'}` · "
            f"멘션 허용: `{'예' if getattr(role, 'mentionable', False) else '아니오'}`"
        )
        perms = [PERM_KR_MAP.get(name, name) for name, p in getattr(role, "permissions", []) if p]
        perm_line = f"\n🔐 **보유했던 권한({len(perms)}개):** `{', '.join(perms)}`" if perms else ""

        embed = discord.Embed(
            title="➖ 역할 삭제",
            description=(
                f"🛡️ **삭제된 역할:** `{role.name}` (**ID: `{role.id}`**)"
                f"{mod_line}\n"
                f"⚙️ **삭제된 역할 속성:** {flags_str}"
                f"{perm_line}"
            ),
            color=discord.Color.dark_magenta(),
            timestamp=datetime.datetime.now(core.KST),
        )
        try:
            await ch.send(embed=embed)
        except Exception:
            pass

    @commands.Cog.listener()
    async def on_guild_role_update(self, before: discord.Role, after: discord.Role):
        if not before.guild:
            return
        data = core.get_cached_data_ro()
        g_key = str(before.guild.id)
        raw_cfg = core.safe_get_dict(data, "server_logs", g_key)
        if not raw_cfg or not raw_cfg.get("enabled", False):
            return
        if not is_category_enabled(raw_cfg, "roles"):
            return

        allow_basic = is_sub_event_enabled(raw_cfg, "roles", "role_update")
        allow_perms = is_sub_event_enabled(raw_cfg, "roles", "role_permissions")
        allow_pos = is_sub_event_enabled(raw_cfg, "roles", "role_position")

        changes = []
        if allow_basic:
            if before.name != after.name:
                changes.append(f"• **역할 이름:** `{before.name}` ➡️ `{after.name}`")
            if before.color != after.color:
                b_hex = f"#{before.color.value:06x}" if before.color.value else "기본값"
                a_hex = f"#{after.color.value:06x}" if after.color.value else "기본값"
                changes.append(f"• **역할 색상:** `{b_hex}` ➡️ `{a_hex}`")
            if before.hoist != after.hoist:
                b_h = "분리 표시" if before.hoist else "일반 표시"
                a_h = "분리 표시" if after.hoist else "일반 표시"
                changes.append(f"• **멤버 목록 분리 표시:** `{b_h}` ➡️ `{a_h}`")
            if before.mentionable != after.mentionable:
                b_m = "허용" if before.mentionable else "비허용"
                a_m = "허용" if after.mentionable else "비허용"
                changes.append(f"• **모든 멤버 멘션 가능 여부:** `{b_m}` ➡️ `{a_m}`")
            if hasattr(before, "icon") and hasattr(after, "icon") and before.icon != after.icon:
                b_icon = f"[이전 아이콘]({before.icon.url})" if before.icon else "없음"
                a_icon = f"[새 아이콘]({after.icon.url})" if after.icon else "제거됨"
                changes.append(f"• **역할 아이콘:** {b_icon} ➡️ {a_icon}")
            if hasattr(before, "unicode_emoji") and hasattr(after, "unicode_emoji") and before.unicode_emoji != after.unicode_emoji:
                changes.append(f"• **역할 이모지:** `{before.unicode_emoji or '없음'}` ➡️ `{after.unicode_emoji or '없음'}`")

        # 역할 서열/순서 변경은 역할 1개 추가/삭제 시 수십 개 역할이 동시에 변동되므로 기본 OFF (세부설정에서 켰을 때만 기록)
        if allow_pos and before.position != after.position:
            changes.append(f"• **역할 서열/순서:** `{before.position}` ➡️ `{after.position}`")

        # 역할 권한 변경 세부 내역
        if allow_perms and before.permissions.value != after.permissions.value:
            granted = [PERM_KR_MAP.get(name, name) for name, p in after.permissions if p and not getattr(before.permissions, name, False)]
            revoked = [PERM_KR_MAP.get(name, name) for name, p in before.permissions if p and not getattr(after.permissions, name, False)]
            if granted:
                changes.append(f"• **➕ 새로 부여된 권한:** `{', '.join(granted)}`")
            if revoked:
                changes.append(f"• **➖ 회수/제거된 권한:** `{', '.join(revoked)}`")

        if changes:
            ch = self._get_log_channel(before.guild, data, category_key="roles")
            if not ch:
                return
            audit_entry = await self._fetch_recent_audit_entry(
                before.guild, discord.AuditLogAction.role_update, target_id=after.id
            )
            mod_line = ""
            if audit_entry and audit_entry.user:
                mod_line = (
                    f"\n👮 **실행 관리자:** {audit_entry.user.mention} (`{audit_entry.user}` / **ID: `{audit_entry.user.id}`**)"
                    + (f"\n💬 **상세 사유:** `{audit_entry.reason}`" if audit_entry.reason else "")
                )
            embed = discord.Embed(
                title="✏️ 역할 설정 변경",
                description=(
                    f"🛡️ **대상 역할:** {after.mention} (`{after.name}` / **ID: `{after.id}`**)"
                    f"{mod_line}\n\n"
                    + "\n".join(changes)
                ),
                color=after.color if after.color.value else discord.Color.gold(),
                timestamp=datetime.datetime.now(core.KST),
            )
            try:
                await ch.send(embed=embed)
            except Exception:
                pass

    # ==========================================
    # 7. 🌐 Server (서버설정 변경, 보안 알림/레이드 조치, 이모지, 스티커, 일정 이벤트)
    # ==========================================
    @commands.Cog.listener()
    async def on_guild_update(self, before: discord.Guild, after: discord.Guild):
        data = core.get_cached_data_ro()
        ch = self._get_log_channel(after, data, category_key="server", sub_event_key="guild_update")
        if not ch:
            return

        changes = []
        if before.name != after.name:
            changes.append(f"• **서버 이름:** `{before.name}` ➡️ `{after.name}`")
        if before.description != after.description:
            b_desc = before.description or "(없음)"
            a_desc = after.description or "(없음)"
            changes.append(f"• **서버 설명:** `{b_desc}` ➡️ `{a_desc}`")
        if before.icon != after.icon:
            b_url = f"[이전 아이콘]({before.icon.url})" if before.icon else "없음"
            a_url = f"[새 아이콘]({after.icon.url})" if after.icon else "제거됨"
            changes.append(f"• **서버 아이콘:** {b_url} ➡️ {a_url}")
        if before.banner != after.banner:
            b_url = f"[이전 배너]({before.banner.url})" if before.banner else "없음"
            a_url = f"[새 배너]({after.banner.url})" if after.banner else "제거됨"
            changes.append(f"• **서버 배너:** {b_url} ➡️ {a_url}")
        if before.splash != after.splash:
            changes.append("• **초대 배경(Splash) 이미지 변경**")
        if getattr(before, "discovery_splash", None) != getattr(after, "discovery_splash", None):
            changes.append("• **서버 찾기 배경(Discovery Splash) 이미지 변경**")
        if before.owner_id != after.owner_id:
            changes.append(f"• **👑 서버 소유자 이전:** <@{before.owner_id}> ➡️ <@{after.owner_id}>")
        if before.afk_channel != after.afk_channel:
            b_afk = before.afk_channel.mention if before.afk_channel else "(없음)"
            a_afk = after.afk_channel.mention if after.afk_channel else "(없음)"
            changes.append(f"• **잠수(AFK) 채널:** {b_afk} ➡️ {a_afk}")
        if before.afk_timeout != after.afk_timeout:
            changes.append(f"• **잠수(AFK) 대기 시간:** `{before.afk_timeout // 60}분` ➡️ `{after.afk_timeout // 60}분`")
        if before.system_channel != after.system_channel:
            b_sys = before.system_channel.mention if before.system_channel else "(없음)"
            a_sys = after.system_channel.mention if after.system_channel else "(없음)"
            changes.append(f"• **시스템 메시지 채널:** {b_sys} ➡️ {a_sys}")
        if before.rules_channel != after.rules_channel:
            b_rul = before.rules_channel.mention if before.rules_channel else "(없음)"
            a_rul = after.rules_channel.mention if after.rules_channel else "(없음)"
            changes.append(f"• **규칙 채널:** {b_rul} ➡️ {a_rul}")
        if before.public_updates_channel != after.public_updates_channel:
            b_upd = before.public_updates_channel.mention if before.public_updates_channel else "(없음)"
            a_upd = after.public_updates_channel.mention if after.public_updates_channel else "(없음)"
            changes.append(f"• **커뮤니티 업데이트 채널:** {b_upd} ➡️ {a_upd}")
        if getattr(before, "safety_alerts_channel", None) != getattr(after, "safety_alerts_channel", None):
            b_saf = before.safety_alerts_channel.mention if getattr(before, "safety_alerts_channel", None) else "(없음)"
            a_saf = after.safety_alerts_channel.mention if getattr(after, "safety_alerts_channel", None) else "(없음)"
            changes.append(f"• **보안 알림 채널:** {b_saf} ➡️ {a_saf}")
        if getattr(before, "invites_disabled_until", None) != getattr(after, "invites_disabled_until", None):
            a_inv = getattr(after, "invites_disabled_until", None)
            if a_inv:
                ts_str = a_inv.astimezone(core.KST).strftime("%Y-%m-%d %H:%M:%S KST") if hasattr(a_inv, "astimezone") else str(a_inv)
                changes.append(f"• **🚨 초대 일시 중지(레이드 방어):** `{ts_str}`까지 활성화")
            else:
                changes.append("• **✅ 초대 일시 중지(레이드 방어):** 해제됨")
        if getattr(before, "dms_disabled_until", None) != getattr(after, "dms_disabled_until", None):
            a_dms = getattr(after, "dms_disabled_until", None)
            if a_dms:
                ts_str = a_dms.astimezone(core.KST).strftime("%Y-%m-%d %H:%M:%S KST") if hasattr(a_dms, "astimezone") else str(a_dms)
                changes.append(f"• **🚨 서버 멤버 간 DM 일시 중지(레이드 방어):** `{ts_str}`까지 활성화")
            else:
                changes.append("• **✅ 서버 멤버 간 DM 일시 중지(레이드 방어):** 해제됨")
        if before.verification_level != after.verification_level:
            b_vl = VERIFICATION_LEVEL_KR.get(before.verification_level, str(before.verification_level))
            a_vl = VERIFICATION_LEVEL_KR.get(after.verification_level, str(after.verification_level))
            changes.append(f"• **보안/인증 수준:** `{b_vl}` ➡️ `{a_vl}`")
        if before.default_notifications != after.default_notifications:
            b_dn = NOTIFICATION_LEVEL_KR.get(before.default_notifications, str(before.default_notifications))
            a_dn = NOTIFICATION_LEVEL_KR.get(after.default_notifications, str(after.default_notifications))
            changes.append(f"• **기본 알림 설정:** `{b_dn}` ➡️ `{a_dn}`")
        if before.explicit_content_filter != after.explicit_content_filter:
            b_ec = CONTENT_FILTER_KR.get(before.explicit_content_filter, str(before.explicit_content_filter))
            a_ec = CONTENT_FILTER_KR.get(after.explicit_content_filter, str(after.explicit_content_filter))
            changes.append(f"• **유해 콘텐츠 필터:** `{b_ec}` ➡️ `{a_ec}`")
        if before.mfa_level != after.mfa_level:
            b_mfa = "2단계 인증 필수" if before.mfa_level else "비활성화"
            a_mfa = "2단계 인증 필수" if after.mfa_level else "비활성화"
            changes.append(f"• **2단계 인증(2FA) 관리자 요구:** `{b_mfa}` ➡️ `{a_mfa}`")
        if before.preferred_locale != after.preferred_locale:
            changes.append(f"• **서버 기본 언어:** `{before.preferred_locale}` ➡️ `{after.preferred_locale}`")
        if getattr(before, "vanity_url_code", None) != getattr(after, "vanity_url_code", None):
            b_van = f"`discord.gg/{before.vanity_url_code}`" if getattr(before, "vanity_url_code", None) else "(없음)"
            a_van = f"`discord.gg/{after.vanity_url_code}`" if getattr(after, "vanity_url_code", None) else "(없음)"
            changes.append(f"• **커스텀 초대 코드(Vanity):** {b_van} ➡️ {a_van}")
        if getattr(before, "premium_tier", None) != getattr(after, "premium_tier", None):
            changes.append(f"• **서버 부스트 레벨:** `레벨 {before.premium_tier}` ➡️ `레벨 {after.premium_tier}`")
        if getattr(before, "premium_subscription_count", 0) != getattr(after, "premium_subscription_count", 0):
            changes.append(f"• **서버 부스트 개수:** `{before.premium_subscription_count}개` ➡️ `{after.premium_subscription_count}개`")

        guild_entry = await self._fetch_recent_audit_entry(after, discord.AuditLogAction.guild_update)
        if not changes and guild_entry:
            audit_changes = format_audit_log_diff(guild_entry)
            if audit_changes:
                changes.extend(audit_changes)

        if not changes:
            changes.append("• **서버 위젯 / 커뮤니티 활성화 / 기타 내부 설정 변경**")

        mod_line = ""
        if guild_entry and guild_entry.user:
            mod_line = (
                f"\n👮 **실행 관리자:** {guild_entry.user.mention} (`{guild_entry.user}` / **ID: `{guild_entry.user.id}`**)"
                + (f"\n💬 **상세 사유:** `{guild_entry.reason}`" if guild_entry.reason else "")
            )

        embed = discord.Embed(
            title="🌐 서버 설정 변경",
            description=(
                f"🏠 **서버:** **{after.name}** (**ID: `{after.id}`**)"
                f"{mod_line}\n\n"
                + "\n".join(changes)
            ),
            color=discord.Color.blue(),
            timestamp=datetime.datetime.now(core.KST),
        )
        if after.icon:
            embed.set_thumbnail(url=after.icon.url)
        try:
            await ch.send(embed=embed)
        except Exception:
            pass

    @commands.Cog.listener()
    async def on_guild_emojis_update(self, guild: discord.Guild, before: list[discord.Emoji], after: list[discord.Emoji]):
        data = core.get_cached_data_ro()
        ch = self._get_log_channel(guild, data, category_key="server", sub_event_key="emojis")
        if not ch:
            return

        b_set, a_set = set(before), set(after)
        added, removed = a_set - b_set, b_set - a_set

        renamed = []
        b_dict = {e.id: e for e in before}
        for a_e in after:
            if a_e.id in b_dict:
                b_e = b_dict[a_e.id]
                if b_e.name != a_e.name:
                    renamed.append(f"✏️ **이모지 이름 변경:** `:{b_e.name}:` ➡️ `:{a_e.name}:` ({a_e})")

        if added or removed or renamed:
            lines = []
            if added:
                lines.append(f"➕ **이모지 추가({len(added)}개):** {', '.join([f'{e} (`:{e.name}:` / ID: `{e.id}`)' for e in added])}")
            if removed:
                lines.append(f"➖ **이모지 삭제({len(removed)}개):** {', '.join([f'`:{e.name}:` (ID: `{e.id}`)' for e in removed])}")
            if renamed:
                lines.extend(renamed)

            act = (
                discord.AuditLogAction.emoji_create
                if added
                else (discord.AuditLogAction.emoji_delete if removed else discord.AuditLogAction.emoji_update)
            )
            audit_entry = await self._fetch_recent_audit_entry(guild, act)
            if audit_entry and audit_entry.user:
                lines.append(f"👮 **실행 관리자:** {audit_entry.user.mention} (`{audit_entry.user}`)")
                if audit_entry.reason:
                    lines.append(f"💬 **상세 사유:** `{audit_entry.reason}`")

            embed = discord.Embed(
                title="🎨 커스텀 이모지 변경",
                description="\n".join(lines),
                color=discord.Color.gold(),
                timestamp=datetime.datetime.now(core.KST),
            )
            try:
                await ch.send(embed=embed)
            except Exception:
                pass

    @commands.Cog.listener()
    async def on_guild_stickers_update(self, guild: discord.Guild, before: list[discord.GuildSticker], after: list[discord.GuildSticker]):
        data = core.get_cached_data_ro()
        ch = self._get_log_channel(guild, data, category_key="server", sub_event_key="stickers_sounds")
        if not ch:
            return

        b_dict = {s.id: s for s in before}
        a_dict = {s.id: s for s in after}
        added = [s for sid, s in a_dict.items() if sid not in b_dict]
        removed = [s for sid, s in b_dict.items() if sid not in a_dict]
        renamed = [
            (b_dict[sid], a_s)
            for sid, a_s in a_dict.items()
            if sid in b_dict and b_dict[sid].name != a_s.name
        ]

        if added or removed or renamed:
            lines = []
            if added:
                lines.append(f"➕ **스티커 추가({len(added)}개):** {', '.join([f'`{s.name}` (ID: `{s.id}`)' for s in added])}")
            if removed:
                lines.append(f"➖ **스티커 삭제({len(removed)}개):** {', '.join([f'`{s.name}` (ID: `{s.id}`)' for s in removed])}")
            for b_s, a_s in renamed:
                lines.append(f"✏️ **스티커 이름 변경:** `{b_s.name}` ➡️ `{a_s.name}`")

            act = (
                discord.AuditLogAction.sticker_create
                if added
                else (discord.AuditLogAction.sticker_delete if removed else discord.AuditLogAction.sticker_update)
            )
            audit_entry = await self._fetch_recent_audit_entry(guild, act)
            if audit_entry and audit_entry.user:
                lines.append(f"👮 **실행 관리자:** {audit_entry.user.mention} (`{audit_entry.user}`)")
                if audit_entry.reason:
                    lines.append(f"💬 **상세 사유:** `{audit_entry.reason}`")

            embed = discord.Embed(
                title="🏷️ 커스텀 스티커 변경",
                description="\n".join(lines),
                color=discord.Color.gold(),
                timestamp=datetime.datetime.now(core.KST),
            )
            if added and getattr(added[0], "url", None):
                embed.set_thumbnail(url=added[0].url)
            try:
                await ch.send(embed=embed)
            except Exception:
                pass

    @commands.Cog.listener()
    async def on_scheduled_event_create(self, event: discord.ScheduledEvent):
        if not event.guild:
            return
        data = core.get_cached_data_ro()
        ch = self._get_log_channel(event.guild, data, category_key="server", sub_event_key="scheduled_events")
        if not ch:
            return

        start_unix = int(event.start_time.timestamp()) if event.start_time else None
        time_str = f"<t:{start_unix}:F> (<t:{start_unix}:R>)" if start_unix else "미정"
        loc_str = event.channel.mention if getattr(event, "channel", None) else f"`{getattr(event, 'location', '외부 장소')}`"
        audit_entry = await self._fetch_recent_audit_entry(
            event.guild, discord.AuditLogAction.scheduled_event_create, target_id=event.id
        )
        mod_line = ""
        if audit_entry and audit_entry.user:
            mod_line = (
                f"\n👮 **생성자:** {audit_entry.user.mention} (`{audit_entry.user}`)"
                + (f"\n💬 **상세 사유:** `{audit_entry.reason}`" if audit_entry.reason else "")
            )

        embed = discord.Embed(
            title="📅 서버 일정 이벤트 생성",
            description=(
                f"📌 **이벤트명:** **{event.name}** (**ID: `{event.id}`**)\n"
                f"⏰ **시작 일시:** {time_str}\n"
                f"📍 **장소/채널:** {loc_str}"
                + (f"\n📝 **설명:** `{event.description}`" if event.description else "")
                + mod_line
            ),
            color=discord.Color.teal(),
            timestamp=datetime.datetime.now(core.KST),
        )
        try:
            await ch.send(embed=embed)
        except Exception:
            pass

    @commands.Cog.listener()
    async def on_scheduled_event_delete(self, event: discord.ScheduledEvent):
        if not event.guild:
            return
        data = core.get_cached_data_ro()
        ch = self._get_log_channel(event.guild, data, category_key="server", sub_event_key="scheduled_events")
        if not ch:
            return

        start_unix = int(event.start_time.timestamp()) if getattr(event, "start_time", None) else None
        time_line = f"\n⏰ **예정되어 있던 시각:** <t:{start_unix}:F>" if start_unix else ""
        loc_obj = getattr(event, "channel", None)
        loc_line = (
            f"\n📍 **예정 장소/채널:** {loc_obj.mention}"
            if loc_obj and hasattr(loc_obj, "mention")
            else (f"\n📍 **예정 장소:** `{event.location}`" if getattr(event, "location", None) else "")
        )
        desc_line = f"\n📝 **삭제된 이벤트 설명:** `{event.description}`" if getattr(event, "description", None) else ""
        audit_entry = await self._fetch_recent_audit_entry(
            event.guild, discord.AuditLogAction.scheduled_event_delete, target_id=event.id
        )
        mod_line = ""
        if audit_entry and audit_entry.user:
            mod_line = (
                f"\n👮 **삭제 실행자:** {audit_entry.user.mention} (`{audit_entry.user}`)"
                f"\n💬 **상세 사유:** `{audit_entry.reason or '사유 미입력'}`"
            )

        embed = discord.Embed(
            title="🗑️ 서버 일정 이벤트 취소/삭제",
            description=(
                f"📌 **삭제된 이벤트:** `{event.name}` (**ID: `{event.id}`**)"
                f"{time_line}"
                f"{loc_line}"
                f"{desc_line}"
                f"{mod_line}"
            ),
            color=discord.Color.dark_red(),
            timestamp=datetime.datetime.now(core.KST),
        )
        try:
            await ch.send(embed=embed)
        except Exception:
            pass

    @commands.Cog.listener()
    async def on_scheduled_event_update(self, before: discord.ScheduledEvent, after: discord.ScheduledEvent):
        if not after.guild:
            return
        data = core.get_cached_data_ro()
        ch = self._get_log_channel(after.guild, data, category_key="server", sub_event_key="scheduled_events")
        if not ch:
            return

        changes = []
        if before.name != after.name:
            changes.append(f"• **이벤트 이름:** `{before.name}` ➡️ `{after.name}`")
        if before.status != after.status:
            changes.append(f"• **진행 상태:** `{before.status}` ➡️ `{after.status}`")
        if before.start_time != after.start_time and after.start_time:
            changes.append(f"• **시작 시각 변경:** <t:{int(after.start_time.timestamp())}:F>")
        if (before.description or "") != (after.description or ""):
            b_d = before.description or "(없음)"
            a_d = after.description or "(없음)"
            changes.append(f"• **이벤트 설명:** `{b_d}` ➡️ `{a_d}`")

        if changes:
            audit_entry = await self._fetch_recent_audit_entry(
                after.guild, discord.AuditLogAction.scheduled_event_update, target_id=after.id
            )
            mod_line = ""
            if audit_entry and audit_entry.user:
                mod_line = (
                    f"\n👮 **실행자:** {audit_entry.user.mention} (`{audit_entry.user}`)"
                    + (f"\n💬 **상세 사유:** `{audit_entry.reason}`" if audit_entry.reason else "")
                )
            embed = discord.Embed(
                title="✏️ 서버 일정 이벤트 변경",
                description=(
                    f"📌 **이벤트:** **{after.name}** (**ID: `{after.id}`**)"
                    f"{mod_line}\n\n"
                    + "\n".join(changes)
                ),
                color=discord.Color.gold(),
                timestamp=datetime.datetime.now(core.KST),
            )
            try:
                await ch.send(embed=embed)
            except Exception:
                pass


# ==========================================
# /공지발송 관련 임베드 빌더 & 모달 & 미리보기 뷰
# ==========================================
def build_announcement_embed(
    guild: discord.Guild,
    author: discord.User | discord.Member,
    title: str,
    content: str,
    badge_key: str = "normal",
    color_key: str = "cyan",
    banner_url: str = None,
    mention_mode: str = "none"
) -> discord.Embed:
    emoji, badge_text, badge_label = ANNOUNCEMENT_BADGES.get(badge_key, ANNOUNCEMENT_BADGES["normal"])
    color, _ = ANNOUNCEMENT_COLORS.get(color_key, ANNOUNCEMENT_COLORS["cyan"])
    now_kst = datetime.datetime.now(core.KST)
    ts = int(now_kst.timestamp())

    mention_display_map = {
        "everyone": "🔔 @everyone (서버 전체)",
        "here": "💬 @here (온라인 멤버)",
        "none": "🔕 일반 안내 (멘션 없음)"
    }
    mention_disp = mention_display_map.get(mention_mode, "🔕 일반 안내")

    meta_line = (
        f"🏷️ **분류:** `[{badge_label}]`  ·  "
        f"📢 **수신:** `{mention_disp}`  ·  "
        f"📅 **일시:** <t:{ts}:F>"
    )

    embed = discord.Embed(
        title=f"{emoji}  {title}",
        description=(
            f"{meta_line}\n"
            "━━━━━━━━━━━━━━━━\n\n"
            f"{content}\n\n"
            "━━━━━━━━━━━━━━━━"
        ),
        color=color,
        timestamp=now_kst
    )

    if guild and guild.icon:
        embed.set_thumbnail(url=guild.icon.url)

    embed.set_author(
        name=f"{guild.name} 공지사항" if guild else "공지사항",
        icon_url=guild.icon.url if (guild and guild.icon) else None
    )

    if banner_url:
        embed.set_image(url=banner_url)

    embed.set_footer(
        text=f"작성: {author.display_name}",
        icon_url=author.display_avatar.url if hasattr(author, "display_avatar") else None
    )
    return embed


class AnnouncementEditModal(core.SafeModal):
    _modal_intro = '발송할 공지사항의 제목·본문·배너 이미지를 수정합니다.'
    _modal_field_descriptions = {
        'title_input': '공지 카드 상단 제목을 입력하세요.',
        'content_input': '공지 본문 내용을 입력하세요. (마크다운 지원)',
        'banner_upload': '배너 이미지를 파일로 직접 업로드할 수 있습니다. (선택)',
        'banner_input': '외부 배너 이미지 URL을 입력할 수 있습니다. (선택)',
    }
    def __init__(self, parent_view: "AnnouncementPreviewView", current_title: str, current_content: str, current_banner: str = None):
        super().__init__(title="✏️ 공지사항 수정")
        self.parent_view = parent_view

        self.title_input = discord.ui.TextInput(
            placeholder="공지사항의 핵심 제목을 입력하세요",
            default=current_title,
            min_length=2,
            max_length=100,
            required=True,
        )
        self.content_input = discord.ui.TextInput(
            style=discord.TextStyle.paragraph,
            placeholder="공지할 내용을 작성하세요. (줄바꿈, **굵게**, > 인용구 등 마크다운 지원)",
            default=current_content,
            min_length=5,
            max_length=3500,
            required=True,
        )
        self.banner_upload = discord.ui.FileUpload(
            required=False,
            max_values=1,
        )
        self.banner_input = discord.ui.TextInput(
            placeholder="예: https://... 이미지 URL (미입력 가능)",
            default=current_banner or "",
            required=False,
            max_length=500,
        )
        self.add_item(discord.ui.Label(text="공지 제목", component=self.title_input))
        self.add_item(discord.ui.Label(text="공지 본문 내용 (마크다운 지원)", component=self.content_input))
        self.add_item(discord.ui.Label(
            text="배너 이미지 직접 업로드 (선택)",
            description="이미지를 직접 첨부하거나 아래 URL을 입력하세요",
            component=self.banner_upload,
        ))
        self.add_item(discord.ui.Label(text="또는 배너 이미지 링크 URL (선택)", component=self.banner_input))

    async def on_submit(self, interaction: discord.Interaction):
        self.parent_view.title = self.title_input.value.strip()
        self.parent_view.content = self.content_input.value.strip()
        uploaded = list(self.banner_upload.values or [])
        if uploaded:
            self.parent_view.banner_url = getattr(uploaded[0], "url", None)
        else:
            self.parent_view.banner_url = self.banner_input.value.strip() if self.banner_input.value else None
        self.parent_view._refresh_components()

        await core.safe_edit_response(
            interaction,
            content=self.parent_view.build_preview_content(),
            embed=self.parent_view.build_embed(),
            view=self.parent_view,
        )


class AnnouncementV2View(core.SafeLayoutView):
    """Discord Components V2 공지사항 카드 (MediaGallery 배너 지원)"""

    def __init__(
        self,
        title: str = "공지사항",
        content: str = "",
        *,
        badge_label: str = "📢 공지",
        accent_color: int | discord.Color = 0x00CCDD,
        guild_name: str = "",
        guild_icon_url: Optional[str] = None,
        author_name: str = "",
        banner_url: Optional[str] = None,
        banner_description: Optional[str] = None,
        mention_content: Optional[str] = None,
        spoiler: bool = False,
    ):
        items: list[discord.ui.Item] = []
        if mention_content:
            items.append(discord.ui.TextDisplay(str(mention_content)))
        header_md = f"## {badge_label} {str(title or '공지사항')[:120]}".strip()
        if guild_icon_url:
            items.append(discord.ui.Section(
                discord.ui.TextDisplay(header_md),
                accessory=discord.ui.Thumbnail(str(guild_icon_url)),
            ))
        else:
            items.append(discord.ui.TextDisplay(header_md))
        items.append(discord.ui.Separator(visible=True, spacing=discord.SeparatorSpacing.small))
        body_md = str(content or "-")[:3200]
        items.append(discord.ui.TextDisplay(body_md))
        ann_coll_rules: list[dict] = []
        lead_intro, ann_secs = core._split_v2_description_sections(body_md)
        if len(ann_secs) >= 2 or (bool(lead_intro) and len(ann_secs) >= 1 and (len(ann_secs[0][1]) >= 240 or ann_secs[0][1].count("\n") >= 5)):
            ann_items = [
                {
                    "label": core.strip_v2_collapsible_plain_text(sn, max_len=100, strip_trailing_colon=True) or f"항목 {i + 1}",
                    "description": core.summarize_v2_collapsible_description(sv, max_len=80),
                    "expanded": (i == 0 and not lead_intro),
                    "components": [{"type": 10, "content": sv[:1600]}],
                }
                for i, (sn, sv) in enumerate(ann_secs[:10])
                if sv
            ]
            if ann_items:
                ann_coll_rules.append({
                    "match_content": body_md,
                    "lead_content": lead_intro,
                    "items": ann_items,
                })
        if isinstance(banner_url, str) and banner_url.startswith(("http://", "https://", "attachment://")):
            g_desc = str(banner_description).strip()[:1024] if banner_description and str(banner_description).strip() else None
            items.append(discord.ui.MediaGallery(discord.MediaGalleryItem(banner_url, description=g_desc)))
        footer_parts = [p for p in (f"작성: {author_name}" if author_name else "", guild_name) if p]
        if footer_parts:
            items.append(discord.ui.TextDisplay(f"-# {' · '.join(footer_parts)}"))

        super().__init__(timeout=None)
        if ann_coll_rules:
            self._v2_layout_collapsibles = ann_coll_rules
        self.add_item(discord.ui.Container(*items, accent_color=accent_color, spoiler=bool(spoiler)))


class AnnouncementPreviewView(core.SafeView):
    _v2_hero_cta = ('send',)
    _v2_overflow_mode = "none"
    def __init__(
        self,
        author: discord.Member,
        guild: discord.Guild,
        target_channel: discord.TextChannel,
        title: str,
        content: str,
        badge_key: str = "normal",
        color_key: str = "cyan",
        mention_mode: str = "none",
        banner_url: str = None
    ):
        super().__init__(timeout=600)
        self.author = author
        self.guild = guild
        self.target_channel = target_channel
        self.title = title
        self.content = content
        self.badge_key = badge_key
        self.color_key = color_key
        self.mention_mode = mention_mode
        self.banner_url = banner_url

        self._refresh_components()

    def _restore_from_message(self, interaction: discord.Interaction):
        if self.target_channel is None and isinstance(interaction.channel, discord.TextChannel):
            self.target_channel = interaction.channel
        msg = getattr(interaction, "message", None)
        if not msg:
            return
        embeds = getattr(msg, "embeds", None) or []
        if embeds:
            emb = embeds[0]
            if emb.title:
                self.title = re.sub(r"^[^\w가-힣]+\s*", "", emb.title).strip() or self.title
            if emb.description:
                parts = emb.description.split("━━━━━━━━━━━━━━━━")
                if len(parts) >= 3:
                    self.content = parts[1].strip() or self.content
            if emb.image and emb.image.url:
                self.banner_url = emb.image.url
        for row in getattr(msg, "components", []) or []:
            for comp in getattr(row, "children", []) or []:
                cid = str(getattr(comp, "custom_id", "") or "")
                lbl = str(getattr(comp, "label", "") or "")
                if cid.endswith(":mention") or "멘션" in lbl or "@here" in lbl or "@everyone" in lbl:
                    if "@everyone" in lbl:
                        self.mention_mode = "everyone"
                    elif "@here" in lbl:
                        self.mention_mode = "here"
                    else:
                        self.mention_mode = "none"
        self._refresh_components()

    def build_preview_content(self) -> str:
        mention_labels = {
            "everyone": "🔔 @everyone (서버 전체 멘션)",
            "here": "💬 @here (온라인 멤버 멘션)",
            "none": "🔕 멘션 없음 (조용히 게시)"
        }
        m_label = mention_labels.get(self.mention_mode, "🔕 멘션 없음")
        badge_label = ANNOUNCEMENT_BADGES.get(self.badge_key, ANNOUNCEMENT_BADGES["normal"])[2]
        color_label = ANNOUNCEMENT_COLORS.get(self.color_key, ANNOUNCEMENT_COLORS["cyan"])[1]
        ch_mention = getattr(self.target_channel, "mention", None) or "현재 채널"

        return (
            "📢 **공지사항 미리보기**\n"
            f"• **발송 채널:** {ch_mention} · **멘션 모드:** `{m_label}`\n"
            f"• **분류 배지:** `{badge_label}` · **테마 색상:** `{color_label}` · **배너:** `{'등록됨' if self.banner_url else '없음'}`"
        )

    def build_embed(self) -> discord.Embed:
        return build_announcement_embed(
            self.guild,
            self.author,
            self.title,
            self.content,
            badge_key=self.badge_key,
            color_key=self.color_key,
            banner_url=self.banner_url,
            mention_mode=self.mention_mode
        )

    def _refresh_components(self):
        self.clear_items()

        # Row 0: Quick Action Buttons
        send_btn = discord.ui.Button(
            label="즉시 발송",
            style=discord.ButtonStyle.success,
            emoji="🚀",
            row=0,
            custom_id="norosi:AnnouncementPreviewView:send",
        )
        send_btn.callback = self.on_send_click
        self.add_item(send_btn)

        edit_btn = discord.ui.Button(
            label="내용 수정",
            style=discord.ButtonStyle.primary,
            emoji="✏️",
            row=0,
            custom_id="norosi:AnnouncementPreviewView:edit",
        )
        edit_btn.callback = self.on_edit_click
        self.add_item(edit_btn)

        mention_short = {
            "none": "🔕 멘션 없음",
            "here": "💬 @here",
            "everyone": "🔔 @everyone",
        }
        mention_btn = discord.ui.Button(
            label=mention_short.get(self.mention_mode, "멘션 전환"),
            style=discord.ButtonStyle.secondary if self.mention_mode == "none" else discord.ButtonStyle.danger,
            row=0,
            custom_id="norosi:AnnouncementPreviewView:mention",
        )
        mention_btn.callback = self.on_mention_toggle
        self.add_item(mention_btn)

        cancel_btn = discord.ui.Button(
            label="취소",
            style=discord.ButtonStyle.secondary,
            emoji="✖️",
            row=0,
            custom_id="norosi:AnnouncementPreviewView:cancel",
        )
        cancel_btn.callback = self.on_cancel_click
        self.add_item(cancel_btn)

        # Row 1: 템플릿 불러오기 드롭다운
        template_select = discord.ui.Select(
            placeholder="📋 추천 공지 템플릿 불러오기 (점검 / 이벤트 / 수칙 / 보상)...",
            min_values=1,
            max_values=1,
            row=1,
            options=[
                discord.SelectOption(label="🛠️ 시스템 정기 점검 및 업데이트 안내", value="maintenance", description="점검 일시, 작업 내용, 영향 범위 템플릿"),
                discord.SelectOption(label="🚨 서버 이용 수칙 및 커뮤니티 가이드라인", value="rules", description="상호 존중, 채널 목적, 금지 행위 수칙"),
                discord.SelectOption(label="🎉 세카이 스페셜 이벤트 개최 안내", value="event", description="이벤트 일정, 참여 방법, 보상 안내"),
                discord.SelectOption(label="🎁 출석 감사 & 깜짝 보너스 선물 배포", value="reward", description="크리스탈 지급 및 수령 방법 안내"),
                discord.SelectOption(label="📢 서버 공식 소식 및 기본 안내", value="notice", description="주요 소식 및 안내사항 기본 뼈대"),
            ]
        )
        template_select.callback = self.on_template_select
        self.add_item(template_select)

        # Row 2: 테마 색상 변경 드롭다운
        color_options = []
        for c_key, (_c_col, c_name) in ANNOUNCEMENT_COLORS.items():
            color_options.append(discord.SelectOption(
                label=f"🎨 {c_name}",
                value=c_key,
                default=(c_key == self.color_key)
            ))
        color_select = discord.ui.Select(
            placeholder="🎨 공지 테마 색상 변경...",
            min_values=1,
            max_values=1,
            row=2,
            options=color_options
        )
        color_select.callback = self.on_color_select
        self.add_item(color_select)

        # Row 3: 발송 채널 변경 드롭다운
        if self.guild and getattr(self.guild, "text_channels", None):
            raw_channels = list(self.guild.text_channels)
            if self.target_channel and self.target_channel in raw_channels:
                raw_channels.remove(self.target_channel)
                raw_channels.insert(0, self.target_channel)
            ch_options = []
            for ch in raw_channels[:25]:
                is_selected = bool(self.target_channel and ch.id == self.target_channel.id)
                ch_options.append(discord.SelectOption(
                    label=f"#{core.format_channel_display_name(ch)}"[:100],
                    value=str(ch.id),
                    description="[현재 선택된 채널]" if is_selected else None,
                    default=is_selected
                ))
            if ch_options:
                ch_select = discord.ui.Select(
                    placeholder="📢 공지 발송 채널 변경...",
                    min_values=1,
                    max_values=1,
                    row=3,
                    options=ch_options
                )
                ch_select.callback = self.on_channel_select
                self.add_item(ch_select)

    async def _check_admin(self, interaction: discord.Interaction) -> bool:
        if interaction.user.id != self.author.id:
            await core.safe_send_response(interaction, content="❌ 공지 작성 관리자만 조작할 수 있습니다.", ephemeral=True)
            return False
        if not interaction.user.guild_permissions.administrator:
            await core.safe_send_response(interaction, content="❌ 서버 관리자(Administrator)만 사용할 수 있습니다.", ephemeral=True)
            return False
        return True

    async def on_send_click(self, interaction: discord.Interaction):
        if not await self._check_admin(interaction):
            return
        target_ch = self.target_channel or (interaction.channel if isinstance(interaction.channel, discord.TextChannel) else None)
        if not target_ch:
            await core.safe_send_response(interaction, content="❌ 공지를 발송할 텍스트 채널을 찾을 수 없습니다.", ephemeral=True)
            return
        self.target_channel = target_ch
        await core.safe_defer(interaction, ephemeral=True)

        mention_content = None
        if self.mention_mode == "everyone":
            mention_content = "@everyone"
        elif self.mention_mode == "here":
            mention_content = "@here"

        embed = self.build_embed()
        badge_tuple = ANNOUNCEMENT_BADGES.get(self.badge_key, ANNOUNCEMENT_BADGES["normal"])
        badge_lbl = f"{badge_tuple[0]} {badge_tuple[2]}".strip() if isinstance(badge_tuple, tuple) and len(badge_tuple) >= 3 else "📢 일반 공지"
        g_icon_url = getattr(getattr(self.guild, "icon", None), "url", None) if self.guild else None
        author_nm = getattr(self.author, "display_name", "") if self.author else ""
        v2_view = AnnouncementV2View(
            title=self.title,
            content=self.content,
            badge_label=badge_lbl,
            accent_color=getattr(embed, "color", None) or 0x00CCDD,
            guild_name=getattr(self.guild, "name", "") if self.guild else "",
            guild_icon_url=g_icon_url,
            author_name=author_nm,
            banner_url=self.banner_url,
            mention_content=mention_content,
        )
        try:
            sent_msg = await core.send_v2(
                target_ch,
                view=v2_view,
                allowed_mentions=discord.AllowedMentions(everyone=bool(mention_content), roles=False, users=False),
            )
            for item in self.children:
                item.disabled = True
            await core.safe_edit_response(interaction, content=(
                    f"🎉 **공지사항 발송 완료!**\n"
                    f"• **게시 채널:** {target_ch.mention}\n"
                    f"• **적용 멘션:** `{self.mention_mode}`\n"
                    f"👉 **[공지글 바로가기]({sent_msg.jump_url})**"
                ),
                embed=embed,
                view=self
            )
        except discord.Forbidden:
            await interaction.followup.send(
                f"❌ 봇에게 {target_ch.mention} 채널의 메시지 전송(Send Messages) 또는 임베드 링크(Embed Links) 권한이 없습니다.",
                ephemeral=True
            )
        except Exception as e:
            await interaction.followup.send(core.format_user_error(e, action="공지 발송"), ephemeral=True)

    async def on_edit_click(self, interaction: discord.Interaction):
        if not await self._check_admin(interaction):
            return
        await core.safe_send_modal(interaction, AnnouncementEditModal(
                parent_view=self,
                current_title=self.title,
                current_content=self.content,
                current_banner=self.banner_url
            )
        )

    async def on_mention_toggle(self, interaction: discord.Interaction):
        if not await self._check_admin(interaction):
            return
        order = ["none", "here", "everyone"]
        idx = order.index(self.mention_mode) if self.mention_mode in order else 0
        self.mention_mode = order[(idx + 1) % len(order)]
        self._refresh_components()
        await core.safe_edit_response(interaction, 
            content=self.build_preview_content(),
            embed=self.build_embed(),
            view=self
        )

    async def on_template_select(self, interaction: discord.Interaction):
        if not await self._check_admin(interaction):
            return
        tpl_key = interaction.data["values"][0]
        tpl = ANNOUNCEMENT_TEMPLATES.get(tpl_key)
        if tpl:
            self.title = tpl["title"]
            self.content = tpl["content"]
            self.badge_key = tpl["badge"]
            self.color_key = tpl["color"]
        self._refresh_components()
        await core.safe_edit_response(interaction, 
            content=self.build_preview_content(),
            embed=self.build_embed(),
            view=self
        )

    async def on_color_select(self, interaction: discord.Interaction):
        if not await self._check_admin(interaction):
            return
        self.color_key = interaction.data["values"][0]
        self._refresh_components()
        await core.safe_edit_response(interaction, 
            content=self.build_preview_content(),
            embed=self.build_embed(),
            view=self
        )

    async def on_channel_select(self, interaction: discord.Interaction):
        if not await self._check_admin(interaction):
            return
        ch_id = int(interaction.data["values"][0])
        ch = self.guild.get_channel(ch_id)
        if ch and isinstance(ch, discord.TextChannel):
            self.target_channel = ch
        self._refresh_components()
        await core.safe_edit_response(interaction, 
            content=self.build_preview_content(),
            embed=self.build_embed(),
            view=self
        )

    async def on_cancel_click(self, interaction: discord.Interaction):
        if not await self._check_admin(interaction):
            return
        for item in self.children:
            item.disabled = True
        await core.safe_edit_response(interaction, content="🛑 공지 발송이 취소되었습니다.", embed=None, view=self)


# ==========================================
# /비활성유저조회 관련 페이지네이션 뷰
# ==========================================
def _scan_inactive_members(
    guild: discord.Guild,
    data: dict,
    days_threshold: int,
) -> tuple[list[dict], int]:
    now_dt = datetime.datetime.now(core.KST)
    g_key = str(guild.id)
    g_attendance = core.safe_get_dict(data, "guild_attendance", g_key)
    u_profiles = core.as_dict(data.get("user_profiles"))
    g_stats = core.safe_get_dict(data, "server_stats", g_key)
    last_chat_dates = core.as_dict(g_stats.get("last_chat_dates"))

    members = [m for m in getattr(guild, "members", []) if not getattr(m, "bot", False)]
    total_members = len(members)
    inactive_list: list[dict] = []

    for m in members:
        m_key = str(m.id)
        candidates: list[tuple[datetime.date, str]] = []

        chat_d = last_chat_dates.get(m_key)
        if isinstance(chat_d, str) and chat_d:
            try:
                c_dt = datetime.datetime.strptime(chat_d, "%Y-%m-%d").date()
                candidates.append((c_dt, f"{chat_d} (채팅)"))
            except Exception:
                pass

        if m_key in g_attendance and isinstance(g_attendance[m_key], dict):
            att_d = g_attendance[m_key].get("last_date")
            if isinstance(att_d, str) and att_d:
                try:
                    a_dt = datetime.datetime.strptime(att_d, "%Y-%m-%d").date()
                    candidates.append((a_dt, f"{att_d} (출석)"))
                except Exception:
                    pass

        if m_key in u_profiles and isinstance(u_profiles[m_key], dict):
            att = core.as_dict(u_profiles[m_key].get("attendance"))
            g_att_d = att.get("last_date")
            if isinstance(g_att_d, str) and g_att_d:
                try:
                    ga_dt = datetime.datetime.strptime(g_att_d, "%Y-%m-%d").date()
                    candidates.append((ga_dt, f"{g_att_d} (출석)"))
                except Exception:
                    pass

        if candidates:
            latest_dt, last_act_str = max(candidates, key=lambda x: x[0])
            days_inactive = max(0, (now_dt.date() - latest_dt).days)
        elif isinstance(getattr(m, "joined_at", None), datetime.datetime):
            j_kst = m.joined_at.astimezone(core.KST)
            days_inactive = max(0, (now_dt.date() - j_kst.date()).days)
            last_act_str = f"{j_kst.strftime('%Y-%m-%d')} (가입 후 무활동)"
        else:
            days_inactive = 999
            last_act_str = "활동 기록 없음"

        try:
            thresh_val = int(days_threshold)
        except Exception:
            thresh_val = 30
        if days_inactive >= thresh_val:
            inactive_list.append({
                "member": m,
                "days_inactive": days_inactive,
                "last_activity_str": last_act_str,
            })

    inactive_list.sort(key=lambda x: x["days_inactive"], reverse=True)
    return inactive_list, total_members


class InactiveUserListView(core.SafeView):
    _v2_hero_cta = ("download_btn",)
    _v2_collapsible_mode = "all"
    _v2_collapsible_keep_open = 1
    def __init__(self, author: discord.Member, guild: discord.Guild, days_threshold: int, inactive_list: list, total_members: int):
        super().__init__(timeout=300)
        self.author = author
        self.guild = guild
        self.days_threshold = days_threshold
        self.inactive_list = inactive_list
        self.total_members = total_members
        self.page = 0
        self.page_size = 10
        self.max_page = max(0, (len(inactive_list) - 1) // self.page_size)
        self._update_buttons()

    def _restore_from_message(self, interaction: discord.Interaction):
        msg = getattr(interaction, "message", None)
        restored_page = 0
        if msg:
            embeds = getattr(msg, "embeds", None) or []
            if embeds:
                desc = str(getattr(embeds[0], "description", "") or "")
                m_days = re.search(r"최근\s*\*\*`(\d+)일 이상`\*\*", desc)
                if m_days:
                    self.days_threshold = max(1, int(m_days.group(1)))
                footer = getattr(embeds[0], "footer", None)
                ft = str(getattr(footer, "text", "") or "")
                m_pg = re.search(r"페이지\s*(\d+)/(\d+)", ft)
                if m_pg:
                    restored_page = max(0, int(m_pg.group(1)) - 1)
            if restored_page == 0:
                for row_comp in (getattr(msg, "components", None) or []):
                    for child in (getattr(row_comp, "children", None) or []):
                        lbl = str(getattr(child, "label", "") or "")
                        mc = re.search(r"📄\s*(\d+)\s*/\s*(\d+)", lbl)
                        if mc:
                            restored_page = max(0, int(mc.group(1)) - 1)
                            break
        if not self.inactive_list and self.guild:
            self.inactive_list, self.total_members = _scan_inactive_members(
                self.guild, core.get_cached_data_ro(), self.days_threshold
            )
            self.max_page = max(0, (len(self.inactive_list) - 1) // self.page_size)
        self.page = max(0, min(self.max_page, restored_page))
        self._update_buttons()

    def _update_buttons(self):
        self.prev_btn.disabled = (self.page <= 0)
        self.page_indicator_btn.label = f"📄 {self.page + 1} / {self.max_page + 1}"
        self.next_btn.disabled = (self.page >= self.max_page)
        core.sync_page_number_buttons(
            self,
            current_page=self.page,
            total_pages=self.max_page + 1,
            row=1,
            on_select=self._on_page_num_selected,
            zero_indexed=True,
            max_buttons=5,
            active_style=discord.ButtonStyle.primary,
            custom_id_prefix="norosi:InactiveList:p",
        )

    async def _on_page_num_selected(self, interaction: discord.Interaction, target_page: int):
        if interaction.user.id != self.author.id:
            await core.safe_send_response(interaction, content="❌ 조회 관리자만 페이지를 넘길 수 있습니다.", ephemeral=True)
            return
        self.page = max(0, min(target_page, self.max_page))
        self._update_buttons()
        await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)

    def build_embed(self) -> discord.Embed:
        now_kst = datetime.datetime.now(core.KST)
        inactive_cnt = len(self.inactive_list)
        active_cnt = max(0, self.total_members - inactive_cnt)
        active_ratio = (active_cnt / self.total_members * 100) if self.total_members > 0 else 0
        inactive_ratio = 100 - active_ratio

        # 시각적 게이지 바 (10칸)
        gauge_blocks = 10
        act_blocks = min(10, max(0, int(active_ratio // 10)))
        inact_blocks = gauge_blocks - act_blocks
        gauge_str = ("🟩" * act_blocks) + ("🟥" * inact_blocks)

        start_idx = self.page * self.page_size
        page_items = self.inactive_list[start_idx:start_idx + self.page_size]

        lines = []
        if not page_items:
            lines.append("🎉 **최근 해당 기준 동안 모든 멤버가 정상적으로 활동 중입니다!** (비활성 유저 0명)")
        else:
            for idx, item in enumerate(page_items, start=start_idx + 1):
                mem = item["member"]
                days = item["days_inactive"]
                last_act = item["last_activity_str"]
                joined = mem.joined_at.strftime("%Y-%m-%d") if mem.joined_at else "정보 없음"
                lines.append(
                    f"**{idx}.** {mem.mention} (`{mem.display_name}` / ID: `{mem.id}`)\n"
                    f"   └ ⏳ **미활동:** `{days}일째`  |  🕒 **마지막 기록:** `{last_act}`  |  📅 **가입:** `{joined}`"
                )

        embed = discord.Embed(
            title=f"👻 [{self.guild.name}] 비활성(잠수) 유저 리포트",
            description=(
                f"📊 **조회 기준:** 최근 **`{self.days_threshold}일 이상`** 활동(출석/채팅)이 없는 멤버 스캔\n"
                f"• **서버 전체 인원:** `{self.total_members:,}명` (봇 제외)\n"
                f"• **활동 멤버:** `{active_cnt:,}명` (**{active_ratio:.1f}%**) · **비활성 유저:** `{inactive_cnt:,}명` (**{inactive_ratio:.1f}%**)\n"
                f"• **활동 비율:** `{gauge_str}`\n\n"
                + "\n".join(lines)
            ),
            color=discord.Color.from_rgb(235, 69, 158) if inactive_cnt > 0 else discord.Color.green(),
            timestamp=now_kst
        )
        embed.set_footer(text=f"페이지 {self.page + 1}/{self.max_page + 1}  ·  비활성 {inactive_cnt}명")
        return embed

    @discord.ui.button(label="◀ 이전", style=discord.ButtonStyle.secondary, row=0)
    async def prev_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        if interaction.user.id != self.author.id:
            await core.safe_send_response(interaction, content="❌ 조회 관리자만 페이지를 넘길 수 있습니다.", ephemeral=True)
            return
        if self.page > 0:
            self.page -= 1
        self._update_buttons()
        await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)

    @discord.ui.button(label="📄 1 / 1", style=discord.ButtonStyle.secondary, disabled=True, row=0)
    async def page_indicator_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        await core.safe_defer(interaction)

    @discord.ui.button(label="다음 ▶", style=discord.ButtonStyle.secondary, row=0)
    async def next_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        if interaction.user.id != self.author.id:
            await core.safe_send_response(interaction, content="❌ 조회 관리자만 페이지를 넘길 수 있습니다.", ephemeral=True)
            return
        if self.page < self.max_page:
            self.page += 1
        self._update_buttons()
        await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)

    @discord.ui.button(label="TXT 다운로드", style=discord.ButtonStyle.primary, emoji="💾", row=0)
    async def download_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        if interaction.user.id != self.author.id:
            await core.safe_send_response(interaction, content="❌ 조회 관리자만 다운로드할 수 있습니다.", ephemeral=True)
            return
        await core.safe_defer(interaction, ephemeral=True)
        now_kst = datetime.datetime.now(core.KST)
        txt_lines = [
            f"=== {self.guild.name} 비활성 유저 명단 리포트 ===",
            f"기준 일수: {self.days_threshold}일 이상 미활동",
            f"스캔 일시: {now_kst.strftime('%Y-%m-%d %H:%M:%S KST')}",
            f"비활성 멤버 수: {len(self.inactive_list)}명 / 전체 {self.total_members}명",
            "--------------------------------------------------",
            "순번 | 유저 닉네임 | 유저 ID | 미활동 일수 | 마지막 활동일 | 서버 가입일"
        ]
        for idx, item in enumerate(self.inactive_list, start=1):
            mem = item["member"]
            joined = mem.joined_at.strftime("%Y-%m-%d") if mem.joined_at else "-"
            txt_lines.append(f"{idx} | {mem.display_name} | {mem.id} | {item['days_inactive']}일 | {item['last_activity_str']} | {joined}")

        txt_content = "\n".join(txt_lines).encode("utf-8")
        fp = io.BytesIO(txt_content)
        file = discord.File(fp, filename=f"inactive_users_{self.guild.id}_{now_kst.strftime('%Y%m%d_%H%M%S')}.txt")
        await interaction.followup.send(
            content=f"💾 **비활성 유저 `{len(self.inactive_list)}명` 명단 텍스트 파일 생성 완료**",
            file=file,
            ephemeral=True
        )


# ==========================================
# 🗃️ 서버 관리자 전용 채팅 내역 아카이브 · 내보내기 · 감사로그 역추출 UI & 실행기
# ==========================================
def _extract_discord_msg_record(m: Any, guild_id: int, channel_id: int, channel_name: str) -> dict[str, Any]:
    author = getattr(m, "author", None)
    atts = [
        f"{getattr(a, 'filename', 'file')} ({getattr(a, 'url', '')})".strip()
        for a in (getattr(m, "attachments", None) or [])
    ]
    stks = [str(getattr(s, "name", s)) for s in (getattr(m, "stickers", None) or [])]
    emb_parts = []
    for emb in (getattr(m, "embeds", None) or [])[:3]:
        et = getattr(emb, "title", None) or ""
        ed = getattr(emb, "description", None) or ""
        if et or ed:
            emb_parts.append(f"{et}: {ed[:120]}".strip(": "))
    if not emb_parts and getattr(m, "components", None):
        v2_txt = chat_archive_core.extract_text_from_discord_message(m)
        if v2_txt and not (getattr(m, "content", None) or "").strip():
            emb_parts.append(v2_txt[:200])
    ref = getattr(m, "reference", None)
    c_dt = getattr(m, "created_at", None)
    e_dt = getattr(m, "edited_at", None)
    return {
        "message_id": int(getattr(m, "id", 0) or 0),
        "guild_id": int(guild_id),
        "channel_id": int(channel_id),
        "channel_name": channel_name,
        "author_id": int(getattr(author, "id", 0) or 0),
        "author_name": str(getattr(author, "name", "") or ""),
        "author_display_name": str(getattr(author, "display_name", getattr(author, "name", "")) or "알 수 없음"),
        "is_bot": bool(getattr(author, "bot", False) or getattr(m, "webhook_id", None) is not None),
        "content": str(getattr(m, "content", "") or ""),
        "attachments": atts,
        "stickers": stks,
        "embeds_summary": " | ".join(emb_parts),
        "reply_to_id": int(getattr(ref, "message_id", 0) or 0) or None if ref else None,
        "created_at": int(c_dt.timestamp()) if c_dt and hasattr(c_dt, "timestamp") else int(time.time()),
        "edited_at": int(e_dt.timestamp()) if e_dt and hasattr(e_dt, "timestamp") else None,
        "is_deleted": False,
        "deleted_at": None,
    }


async def _export_live_channel_history(
    interaction: discord.Interaction,
    channel: Any,
    *,
    limit: int = 500,
    days: Optional[int] = None,
    author_id: Optional[int] = None,
    keyword: Optional[str] = None,
    fmt: str = "txt",
) -> None:
    if not _is_strict_server_admin(interaction):
        await core.safe_send_response(interaction, content="❌ **서버 관리자(Administrator)** 만 사용할 수 있습니다.", ephemeral=True)
        return
    if not channel or not hasattr(channel, "history"):
        await core.safe_send_response(interaction, content="❌ 메시지 기록을 읽을 수 있는 채널을 선택해 주세요.", ephemeral=True)
        return
    guild = interaction.guild
    me = getattr(guild, "me", None)
    if me and hasattr(channel, "permissions_for"):
        perms = channel.permissions_for(me)
        if not (getattr(perms, "view_channel", True) and getattr(perms, "read_message_history", True)):
            await core.safe_send_response(
                interaction,
                content=f"❌ 봇에게 <#{channel.id}> 채널의 **채널 보기 / 메시지 기록 보기** 권한이 필요합니다.",
                ephemeral=True,
            )
            return

    safe_limit = max(10, min(5000, int(limit or 500)))
    after_dt = (datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(days=int(days))) if days else None
    kw = (keyword or "").strip().lower()
    ch_name = core.format_channel_display_name(channel)
    ch_id = int(getattr(channel, "id", 0) or 0)

    collected: list[dict[str, Any]] = []
    try:
        async for msg in channel.history(limit=safe_limit, after=after_dt, oldest_first=False):
            rec = _extract_discord_msg_record(msg, guild.id, ch_id, ch_name)
            if author_id and rec["author_id"] != int(author_id):
                continue
            if kw and kw not in rec["content"].lower() and kw not in rec["embeds_summary"].lower():
                continue
            collected.append(rec)
    except discord.Forbidden:
        await core.safe_send_response(interaction, content="❌ 해당 채널의 메시지 기록을 읽을 권한이 없습니다.", ephemeral=True)
        return
    except Exception as e:
        await core.safe_send_response(interaction, content=core.format_user_error(e, action="실시간 채팅 내역 추출"), ephemeral=True)
        return

    collected.sort(key=lambda m: (m["created_at"], m["message_id"]))
    if not collected:
        await core.safe_send_response(interaction, content="ℹ️ 조건에 맞는 메시지가 없습니다.", ephemeral=True)
        return

    if fmt == "chat_only":
        raw_bytes, kept_cnt = await asyncio.to_thread(chat_archive_core.format_chat_only_txt, collected, include_bots=False)
        if kept_cnt == 0:
            await core.safe_send_response(
                interaction,
                content="ℹ️ 봇·첨부 전용 메시지를 제외하고 추출할 일반 채팅 텍스트가 없습니다. 전체 기록이 필요하면 `텍스트 대화록 (.txt)` 형식을 선택해 주세요.",
                ephemeral=True,
            )
            return
        fn = core.sanitize_attachment_filename(f"chat_live_{ch_id}_only.txt")
        fmt_label = f"채팅기록만 (TXT · 순수 대화 {kept_cnt:,}건)"
        out_cnt = kept_cnt
        extra_note = "\n-# 🧹 봇·첨부 전용·메타데이터 제외 · 민감 시크릿 자동 마스킹 · 관리자 비공개 전송"
    else:
        is_json = (fmt == "json")
        raw_bytes = await asyncio.to_thread(
            chat_archive_core.format_transcript_json if is_json else chat_archive_core.format_transcript_txt,
            guild.name,
            ch_name,
            ch_id,
            collected,
            source_label="살아 있는 채널 실시간 조회 (channel.history)",
            is_deleted_channel=False,
        )
        ext = "json" if is_json else "txt"
        fn = core.sanitize_attachment_filename(f"chat_live_{ch_id}.{ext}")
        fmt_label = ext.upper()
        out_cnt = len(collected)
        extra_note = "\n-# 🔒 민감 시크릿 자동 마스킹 적용 · 관리자 본인에게만 비공개 전송됩니다."
    file = discord.File(io.BytesIO(raw_bytes), filename=fn)
    emb = discord.Embed(
        title="💬 실시간 채팅 내역 추출 완료",
        description=(
            f"• **대상 채널:** <#{ch_id}> (`#{ch_name}`)\n"
            f"• **추출 건수:** **`{out_cnt:,}건`** (`{len(raw_bytes) / 1024:.1f} KB`)\n"
            f"• **형식:** `{fmt_label}` · **조회 상한:** `{safe_limit:,}건`"
            + (f" · **기간:** 최근 `{days}일`" if days else "")
            + (f" · **키워드:** `{keyword}`" if keyword else "")
            + extra_note
        ),
        color=discord.Color.from_rgb(0, 204, 221),
        timestamp=datetime.datetime.now(core.KST),
    )
    await core.send_v2(interaction.followup, embed=emb, file=file, ephemeral=True)


async def _export_archived_channel_history(
    interaction: discord.Interaction,
    logger_cog: Optional["LoggerCog"],
    *,
    channel_id: int,
    channel_name: str = "",
    limit: int = 2000,
    days: Optional[int] = None,
    author_id: Optional[int] = None,
    keyword: Optional[str] = None,
    fmt: str = "txt",
) -> None:
    if not _is_strict_server_admin(interaction):
        await core.safe_send_response(interaction, content="❌ **서버 관리자(Administrator)** 만 사용할 수 있습니다.", ephemeral=True)
        return
    guild = interaction.guild
    since_ts = int(time.time()) - int(days) * 86400 if days else None
    safe_limit = max(10, min(10000, int(limit or 2000)))

    if logger_cog is not None and hasattr(logger_cog, "_collect_merged_channel_messages"):
        msgs = await logger_cog._collect_merged_channel_messages(
            guild.id,
            channel_id,
            limit=safe_limit,
            since_ts=since_ts,
            author_id=author_id,
            keyword=keyword,
            pop_ram=False,
        )
    else:
        msgs = await asyncio.to_thread(
            chat_archive_core.query_archived_messages,
            guild.id,
            channel_id,
            limit=safe_limit,
            since_ts=since_ts,
            author_id=author_id,
            keyword=keyword,
        )

    arch_channels = await asyncio.to_thread(chat_archive_core.list_archived_channels, guild.id, limit=200)
    ch_meta = next((c for c in arch_channels if int(c["channel_id"]) == int(channel_id)), None)
    live_ch = guild.get_channel_or_thread(channel_id) if hasattr(guild, "get_channel_or_thread") else guild.get_channel(channel_id)
    is_deleted = bool((ch_meta and ch_meta.get("is_deleted")) or live_ch is None)
    disp_name = channel_name or (ch_meta.get("channel_name") if ch_meta else "") or (core.format_channel_display_name(live_ch) if live_ch else f"channel-{channel_id}")

    if not msgs:
        await core.safe_send_response(
            interaction,
            content=(
                f"ℹ️ 채널 ID `{channel_id}`에 저장된 아카이브/최근 캐시 기록이 없습니다.\n"
                "-# 이전에 감사로그 채널에 올라온 삭제·수정 로그가 있다면 **`🔎 감사로그 역추출`** 모드를 이용해 주세요."
            ),
            ephemeral=True,
        )
        return

    prefix = "deleted" if is_deleted else "archive"
    ch_badge = "🗑️ 삭제된 채널" if is_deleted else "💬 활성 채널"
    if fmt == "chat_only":
        raw_bytes, kept_cnt = await asyncio.to_thread(chat_archive_core.format_chat_only_txt, msgs, include_bots=False)
        if kept_cnt == 0:
            await core.safe_send_response(
                interaction,
                content="ℹ️ 봇·첨부 전용 메시지를 제외하고 추출할 일반 채팅 텍스트가 없습니다. 전체 기록이 필요하면 `텍스트 대화록 (.txt)` 형식을 선택해 주세요.",
                ephemeral=True,
            )
            return
        fn = core.sanitize_attachment_filename(f"chat_{prefix}_{channel_id}_only.txt")
        desc_body = (
            f"• **대상 채널:** `#{disp_name}` (ID: `{channel_id}`) · {ch_badge}\n"
            f"• **추출 건수:** **`{kept_cnt:,}건`** *(순수 채팅 텍스트만)*\n"
            f"• **파일 크기:** `{len(raw_bytes) / 1024:.1f} KB` · **형식:** `채팅기록만 (TXT · 순수 대화 {kept_cnt:,}건)`\n"
            "-# 🧹 봇·첨부 전용·메타데이터 제외 · 민감 시크릿 자동 마스킹 · 관리자 비공개 전송"
        )
    else:
        is_json = (fmt == "json")
        raw_bytes = await asyncio.to_thread(
            chat_archive_core.format_transcript_json if is_json else chat_archive_core.format_transcript_txt,
            guild.name,
            disp_name,
            channel_id,
            msgs,
            source_label="SQLite 채팅 아카이브 + 최근 메모리 캐시",
            is_deleted_channel=is_deleted,
        )
        ext = "json" if is_json else "txt"
        fn = core.sanitize_attachment_filename(f"chat_{prefix}_{channel_id}.{ext}")
        del_cnt = sum(1 for m in msgs if m.get("is_deleted"))
        desc_body = (
            f"• **대상 채널:** `#{disp_name}` (ID: `{channel_id}`) · {ch_badge}\n"
            f"• **추출 건수:** **`{len(msgs):,}건`** (삭제 표시 메시지 `{del_cnt:,}건` 포함)\n"
            f"• **파일 크기:** `{len(raw_bytes) / 1024:.1f} KB` · **형식:** `{ext.upper()}`\n"
            "-# 🔒 민감 시크릿 자동 마스킹 적용 · 관리자 본인에게만 비공개 전송됩니다."
        )
    file = discord.File(io.BytesIO(raw_bytes), filename=fn)
    emb = discord.Embed(
        title="🗄️ 아카이브 채팅 내역 추출 완료",
        description=desc_body,
        color=discord.Color.green(),
        timestamp=datetime.datetime.now(core.KST),
    )
    await core.send_v2(interaction.followup, embed=emb, file=file, ephemeral=True)


async def _export_audit_log_reverse_extract(
    interaction: discord.Interaction,
    *,
    target_channel_id: int = 0,
    target_channel_name: str = "",
    scan_limit: int = 1000,
    fmt: str = "txt",
) -> None:
    if not _is_strict_server_admin(interaction):
        await core.safe_send_response(interaction, content="❌ **서버 관리자(Administrator)** 만 사용할 수 있습니다.", ephemeral=True)
        return
    guild = interaction.guild
    data = await asyncio.to_thread(core.get_cached_data_ro)
    raw_log_cfg = core.safe_get_dict(data, "server_logs", str(guild.id))
    norm_cfg = normalize_guild_log_cfg(raw_log_cfg)

    cand_log_cids: list[int] = []
    for cid in (
        norm_cfg.get("channels", {}).get("messages"),
        norm_cfg.get("channels", {}).get("channels"),
        norm_cfg.get("channel_id"),
    ):
        if isinstance(cid, int) and cid > 0 and cid not in cand_log_cids:
            cand_log_cids.append(cid)

    if not cand_log_cids:
        await core.safe_send_response(
            interaction,
            content="❌ 설정된 감사로그 수신 채널이 없습니다. 먼저 `/로그채널설정`으로 감사로그 채널을 지정해 주세요.",
            ephemeral=True,
        )
        return

    safe_scan = max(50, min(3000, int(scan_limit or 1000)))
    per_ch_limit = max(50, safe_scan // len(cand_log_cids))
    scanned_msgs: list[Any] = []
    scanned_ch_labels: list[str] = []
    me = getattr(guild, "me", None)
    for lcid in cand_log_cids:
        lch = guild.get_channel_or_thread(lcid) if hasattr(guild, "get_channel_or_thread") else guild.get_channel(lcid)
        if not lch or not hasattr(lch, "history"):
            continue
        if me and hasattr(lch, "permissions_for"):
            perms = lch.permissions_for(me)
            if not (getattr(perms, "view_channel", True) and getattr(perms, "read_message_history", True)):
                continue
        scanned_ch_labels.append(f"<#{lcid}>")
        try:
            async for lm in lch.history(limit=per_ch_limit):
                scanned_msgs.append(lm)
        except Exception:
            continue

    if not scanned_msgs:
        await core.safe_send_response(
            interaction,
            content="❌ 감사로그 채널에서 메시지를 읽을 수 없습니다. 봇 권한(`채널 보기`, `메시지 기록 보기`)을 확인해 주세요.",
            ephemeral=True,
        )
        return

    # 대량 삭제/채널 삭제 첨부 .txt 파일(최대 20개, 개당 1MB 이하)도 함께 읽어 역추출
    att_texts: dict[int, list[tuple[str, str]]] = {}
    fetched_files = 0
    for lm in scanned_msgs:
        if fetched_files >= 20:
            break
        for att in getattr(lm, "attachments", None) or []:
            fn = str(getattr(att, "filename", "") or "")
            sz = int(getattr(att, "size", 0) or 0)
            if fn.lower().endswith(".txt") and 0 < sz <= 1024 * 1024:
                try:
                    raw = await att.read()
                    decoded = raw.decode("utf-8", errors="ignore")
                    att_texts.setdefault(int(lm.id), []).append((fn, decoded))
                    fetched_files += 1
                except Exception:
                    pass
            if fetched_files >= 20:
                break

    entries = await asyncio.to_thread(
        chat_archive_core.extract_audit_log_entries_for_channel,
        scanned_msgs,
        target_channel_id,
        target_channel_name=target_channel_name,
        attachment_texts=att_texts,
    )
    if not entries:
        await core.safe_send_response(
            interaction,
            content=(
                f"ℹ️ 감사로그 `{len(scanned_msgs):,}건`({', '.join(scanned_ch_labels)})을 스캔했지만 "
                f"대상 채널(`{target_channel_id or target_channel_name}`) 관련 기록을 찾지 못했습니다."
            ),
            ephemeral=True,
        )
        return

    tag = str(target_channel_id) if target_channel_id else core.sanitize_attachment_filename(target_channel_name or "channel")
    if fmt == "chat_only":
        raw_bytes, kept_cnt = await asyncio.to_thread(chat_archive_core.format_audit_chat_only_txt, entries)
        if kept_cnt == 0:
            await core.safe_send_response(
                interaction,
                content="ℹ️ 감사로그 역추출 결과 중 메타데이터를 제외한 순수 채팅 기록이 없습니다. 전체 기록이 필요하면 `텍스트 리포트 (.txt)` 형식을 선택해 주세요.",
                ephemeral=True,
            )
            return
        fn = core.sanitize_attachment_filename(f"audit_extract_{tag}_chat_only.txt")
        fmt_desc = f"채팅기록만 (TXT · 순수 대화 {kept_cnt:,}건)"
    else:
        is_json = (fmt == "json")
        raw_bytes = await asyncio.to_thread(
            chat_archive_core.format_audit_extract_json if is_json else chat_archive_core.format_audit_extract_txt,
            guild.name,
            target_channel_id,
            target_channel_name,
            entries,
            scanned_count=len(scanned_msgs),
        )
        ext = "json" if is_json else "txt"
        fn = core.sanitize_attachment_filename(f"audit_extract_{tag}.{ext}")
        fmt_desc = ext.upper()
    file = discord.File(io.BytesIO(raw_bytes), filename=fn)
    emb = discord.Embed(
        title="🔎 기존 감사로그 역추출 완료",
        description=(
            f"• **대상 채널:** `{target_channel_name or f'ID {target_channel_id}'}`"
            + (f" (`{target_channel_id}`)" if target_channel_id else "")
            + f"\n• **스캔 범위:** {', '.join(scanned_ch_labels)} (`{len(scanned_msgs):,}건`)\n"
            f"• **매칭 기록:** **`{len(entries):,}건`** (첨부 대화록 `{fetched_files}개` 분석)\n"
            f"• **파일 크기:** `{len(raw_bytes) / 1024:.1f} KB` · **형식:** `{fmt_desc}`\n"
            "-# 🔒 민감 시크릿 자동 마스킹 적용 · 관리자 본인에게만 비공개 전송됩니다."
        ),
        color=discord.Color.blurple(),
        timestamp=datetime.datetime.now(core.KST),
    )
    await core.send_v2(interaction.followup, embed=emb, file=file, ephemeral=True)


_DELETED_CHANNELS_SCAN_CACHE: dict[int, tuple[float, list[dict[str, Any]]]] = {}
_DELETED_CHANNELS_CACHE_TTL = 60.0


def _collect_guild_live_channel_ids(guild: discord.Guild) -> set[int]:
    live_ids: set[int] = set()
    for attr in ("channels", "threads"):
        for ch_obj in getattr(guild, attr, None) or ():
            cid = getattr(ch_obj, "id", None)
            if isinstance(cid, int) and cid > 0:
                live_ids.add(cid)
    return live_ids


def _format_deleted_channel_source_label(sources: list[str]) -> str:
    label_map = {
        "archive": "아카이브",
        "ram_cache": "캐시",
        "discord_audit": "서버감사로그",
        "audit_log_channel": "로그채널",
    }
    return "·".join(label_map.get(s, s) for s in sources)


async def _discover_deleted_channels(
    guild: discord.Guild,
    logger_cog: Optional["LoggerCog"] = None,
    *,
    force_refresh: bool = False,
    limit: int = 25,
) -> list[dict[str, Any]]:
    """SQLite 아카이브·메모리 캐시·디스코드 감사로그·기존 로그채널 4곳에서 삭제된 채널 목록을 병합 수집합니다."""
    gid = int(getattr(guild, "id", 0) or 0)
    if not gid:
        return []
    now_mono = time.monotonic()
    if not force_refresh:
        cached = _DELETED_CHANNELS_SCAN_CACHE.get(gid)
        if cached and (now_mono - cached[0]) < _DELETED_CHANNELS_CACHE_TTL:
            return [dict(c) for c in cached[1][:limit]]

    live_ids = _collect_guild_live_channel_ids(guild)
    merged: dict[int, dict[str, Any]] = {}

    def _merge(
        cid: int,
        name: str = "",
        *,
        deleted_at: Optional[int] = None,
        msg_count: int = 0,
        source: str = "",
    ) -> None:
        if cid <= 0 or cid in live_ids:
            return
        clean_nm = (name or "").strip().lstrip("#").strip("`")
        if clean_nm == "___hidden___":
            clean_nm = ""
        cur = merged.get(cid)
        if cur is None:
            merged[cid] = {
                "channel_id": cid,
                "channel_name": clean_nm[:100] or f"channel-{cid}",
                "is_deleted": True,
                "deleted_at": int(deleted_at) if deleted_at else None,
                "message_count": max(0, int(msg_count or 0)),
                "sources": [source] if source else [],
            }
        else:
            if clean_nm and cur["channel_name"].startswith("channel-"):
                cur["channel_name"] = clean_nm[:100]
            if deleted_at and (cur["deleted_at"] is None or int(deleted_at) > cur["deleted_at"]):
                cur["deleted_at"] = int(deleted_at)
            if msg_count > cur["message_count"]:
                cur["message_count"] = int(msg_count)
            if source and source not in cur["sources"]:
                cur["sources"].append(source)

    # 1) SQLite 아카이브
    try:
        arch_rows = await asyncio.to_thread(chat_archive_core.list_archived_channels, gid, limit=200)
        for row in arch_rows:
            cid = int(row["channel_id"])
            if row.get("is_deleted") or cid not in live_ids:
                _merge(
                    cid,
                    str(row.get("channel_name") or ""),
                    deleted_at=row.get("deleted_at") or row.get("last_message_at"),
                    msg_count=int(row.get("message_count") or 0),
                    source="archive",
                )
    except Exception:
        pass

    # 2) 메모리 캐시 (_recent_messages)
    if logger_cog is not None and isinstance(getattr(logger_cog, "_recent_messages", None), dict):
        ram_counts: dict[int, int] = {}
        ram_latest: dict[int, int] = {}
        for snap in list(logger_cog._recent_messages.values()):
            if int(snap.get("guild_id") or 0) != gid:
                continue
            scid = int(snap.get("channel_id") or 0)
            if scid > 0 and scid not in live_ids:
                ram_counts[scid] = ram_counts.get(scid, 0) + 1
                cts = int(snap.get("created_unix") or 0)
                if cts > ram_latest.get(scid, 0):
                    ram_latest[scid] = cts
        for scid, cnt in ram_counts.items():
            prev_cnt = merged[scid]["message_count"] if scid in merged else 0
            _merge(scid, deleted_at=ram_latest.get(scid) or None, msg_count=max(prev_cnt, cnt), source="ram_cache")

    # 3) 디스코드 서버 감사로그 (channel_delete)
    me = getattr(guild, "me", None)
    g_perms = getattr(me, "guild_permissions", None) if me is not None else None
    can_audit = bool(g_perms is None or getattr(g_perms, "view_audit_log", False))
    if can_audit and callable(getattr(guild, "audit_logs", None)):
        try:
            async for entry in guild.audit_logs(action=discord.AuditLogAction.channel_delete, limit=50):
                tgt = getattr(entry, "target", None)
                tcid = int(getattr(tgt, "id", 0) or 0)
                if not tcid or tcid in live_ids:
                    continue
                before_obj = getattr(entry, "before", None)
                tnm = getattr(before_obj, "name", None) or getattr(tgt, "name", "") or ""
                c_dt = getattr(entry, "created_at", None)
                cts = int(c_dt.timestamp()) if c_dt and hasattr(c_dt, "timestamp") else None
                _merge(tcid, str(tnm), deleted_at=cts, source="discord_audit")
        except Exception:
            pass

    # 4) 기존 노로시 감사로그 채널 메시지 스캔 (최대 300건)
    try:
        data = await asyncio.to_thread(core.get_cached_data_ro)
        norm_cfg = normalize_guild_log_cfg(core.safe_get_dict(data, "server_logs", str(gid)))
        cand_log_cids: list[int] = []
        for lcid in (
            norm_cfg.get("channels", {}).get("channels"),
            norm_cfg.get("channels", {}).get("messages"),
            norm_cfg.get("channel_id"),
        ):
            if isinstance(lcid, int) and lcid > 0 and lcid not in cand_log_cids:
                cand_log_cids.append(lcid)
        if cand_log_cids:
            per_limit = max(50, min(150, 300 // len(cand_log_cids)))
            log_msgs: list[Any] = []
            for lcid in cand_log_cids:
                lch = guild.get_channel_or_thread(lcid) if hasattr(guild, "get_channel_or_thread") else guild.get_channel(lcid)
                if not lch or not hasattr(lch, "history"):
                    continue
                if me and hasattr(lch, "permissions_for"):
                    perms = lch.permissions_for(me)
                    if not (getattr(perms, "view_channel", True) and getattr(perms, "read_message_history", True)):
                        continue
                try:
                    async for lm in lch.history(limit=per_limit):
                        log_msgs.append(lm)
                except Exception:
                    continue
            if log_msgs:
                parsed = await asyncio.to_thread(
                    chat_archive_core.parse_deleted_channels_from_audit_messages,
                    log_msgs,
                    live_ids,
                )
                for pc in parsed:
                    _merge(
                        int(pc["channel_id"]),
                        str(pc.get("channel_name") or ""),
                        deleted_at=pc.get("deleted_at"),
                        source="audit_log_channel",
                    )
    except Exception:
        pass

    results = list(merged.values())
    results.sort(
        key=lambda c: (
            1 if int(c.get("message_count") or 0) > 0 else 0,
            int(c.get("message_count") or 0),
            int(c.get("deleted_at") or 0),
            int(c["channel_id"]),
        ),
        reverse=True,
    )
    expired_gids = [
        k for k, (ts_val, _) in _DELETED_CHANNELS_SCAN_CACHE.items()
        if (now_mono - ts_val) >= _DELETED_CHANNELS_CACHE_TTL
    ]
    for k in expired_gids:
        _DELETED_CHANNELS_SCAN_CACHE.pop(k, None)
    if len(_DELETED_CHANNELS_SCAN_CACHE) >= 200 and gid not in _DELETED_CHANNELS_SCAN_CACHE:
        _DELETED_CHANNELS_SCAN_CACHE.pop(next(iter(_DELETED_CHANNELS_SCAN_CACHE)), None)
    _DELETED_CHANNELS_SCAN_CACHE[gid] = (now_mono, results)
    return [dict(c) for c in results[:limit]]


async def _build_chat_archive_hub_view(guild: discord.Guild, logger_cog: Optional["LoggerCog"] = None) -> "ChatArchiveHubView":
    data = await asyncio.to_thread(core.get_cached_data_ro)
    cfg = chat_archive_core.get_archive_config(data, guild.id)
    channels = await asyncio.to_thread(chat_archive_core.list_archived_channels, guild.id, limit=50)
    deleted_channels = await _discover_deleted_channels(guild, logger_cog, limit=25)
    stats = await asyncio.to_thread(chat_archive_core.get_guild_archive_stats, guild.id)
    return ChatArchiveHubView(
        guild=guild,
        cfg=cfg,
        archived_channels=channels,
        deleted_channels=deleted_channels,
        stats=stats,
        logger_cog=logger_cog,
    )


class ChatArchiveConfigModal(core.SafeModal, title="⚙️ 채팅 아카이브 상세 설정"):
    _modal_intro = "채팅 내역 SQLite 아카이브의 보존 기간, 최대 저장량, 봇 포함 및 자동 백업 옵션을 설정합니다."
    _modal_field_descriptions = {
        "retention_days": "메시지 보존 일수를 입력하세요. (1 ~ 3650일, 기본 90일)",
        "max_messages": "서버당 최대 저장 메시지 수입니다. (500 ~ 200000)",
        "include_bots": "체크하면 봇·웹훅 메시지도 아카이브에 함께 저장합니다.",
        "auto_backup_on_delete": "체크 시 채널 삭제 시점에 대화록(.txt)을 감사로그에 자동 첨부합니다.",
    }

    def __init__(self, parent_view: Optional["ChatArchiveHubView"] = None):
        super().__init__()
        self.parent_view = parent_view
        cfg = chat_archive_core.normalize_archive_config(getattr(parent_view, "cfg", None))
        self.retention_days = discord.ui.TextInput(
            default=str(cfg["retention_days"]),
            placeholder="예: 90",
            required=True,
            max_length=4,
        )
        self.max_messages = discord.ui.TextInput(
            default=str(cfg["max_messages_per_guild"]),
            placeholder="예: 50000",
            required=True,
            max_length=6,
        )
        self.include_bots = discord.ui.Checkbox(default=bool(cfg["include_bots"]))
        self.auto_backup_on_delete = discord.ui.Checkbox(default=bool(cfg["auto_backup_on_channel_delete"]))
        self.add_item(discord.ui.Label(text="보존 기간 (일)", component=self.retention_days))
        self.add_item(discord.ui.Label(text="서버당 최대 메시지 수", component=self.max_messages))
        self.add_item(discord.ui.Label(text="봇·웹훅 메시지 포함 저장", component=self.include_bots))
        self.add_item(discord.ui.Label(text="채널 삭제 시 자동 대화록 백업", component=self.auto_backup_on_delete))

    async def on_submit(self, interaction: discord.Interaction):
        if not _is_strict_server_admin(interaction):
            await core.safe_send_response(interaction, content="❌ **서버 관리자(Administrator)** 만 설정할 수 있습니다.", ephemeral=True)
            return
        await core.safe_defer(interaction, ephemeral=True)
        gid = interaction.guild.id
        r_days = self.retention_days.value.strip()
        m_cap = self.max_messages.value.strip()
        inc_b = bool(self.include_bots.value)
        auto_bk = bool(self.auto_backup_on_delete.value)

        def _save():
            with core._DATA_LOCK:
                d = core.load_data()
                updated = chat_archive_core.set_archive_config(
                    d,
                    gid,
                    retention_days=r_days,
                    max_messages_per_guild=m_cap,
                    include_bots=inc_b,
                    auto_backup_on_channel_delete=auto_bk,
                )
                core.save_data(d)
                return updated

        new_cfg = await asyncio.to_thread(_save)
        await asyncio.to_thread(
            chat_archive_core.prune_guild_archive,
            gid,
            retention_days=new_cfg["retention_days"],
            max_messages=new_cfg["max_messages_per_guild"],
        )
        if self.parent_view is not None:
            self.parent_view.cfg = new_cfg
            self.parent_view.stats = await asyncio.to_thread(chat_archive_core.get_guild_archive_stats, gid)
            self.parent_view.archived_channels = await asyncio.to_thread(chat_archive_core.list_archived_channels, gid, limit=25)
            self.parent_view._rebuild_items()
            await core.safe_edit_response(interaction, embed=self.parent_view.build_embed(), view=self.parent_view)
        await interaction.followup.send(
            f"✅ 아카이브 설정 저장 완료! (보존 `{new_cfg['retention_days']}일` · 상한 `{new_cfg['max_messages_per_guild']:,}건`)",
            ephemeral=True,
        )


class ChatHistoryExportModal(core.SafeModal, title="📥 채팅 내역 파일 추출"):
    _modal_intro = "채널 ID(삭제된 채널 포함), 추출 개수, 기간, 키워드 및 파일 형식을 지정해 내려받습니다."
    _modal_field_descriptions = {
        "target_channel_id": "추출할 채널의 숫자 ID (비우면 현재 채널 또는 선택된 채널 사용)",
        "limit_input": "추출할 최대 메시지 수 (10 ~ 5000, 아카이브는 최대 10000)",
        "days_input": "최근 N일 이내만 추출 (비우면 전체 기간)",
        "keyword_input": "특정 단어가 포함된 메시지만 필터링 (선택)",
        "format_radio": "내보낼 대화록 파일 형식을 선택하세요.",
    }

    def __init__(self, mode: str = "archive", default_channel_id: Optional[int] = None, logger_cog: Optional["LoggerCog"] = None):
        super().__init__()
        self.mode = mode if mode in ("live", "archive") else "archive"
        self.logger_cog = logger_cog
        self.target_channel_id = discord.ui.TextInput(
            default=str(default_channel_id) if default_channel_id else "",
            placeholder="숫자 채널 ID (삭제된 채널도 가능)",
            required=False,
            max_length=24,
        )
        self.limit_input = discord.ui.TextInput(
            default="1000",
            placeholder="예: 500, 1000, 2000",
            required=True,
            max_length=5,
        )
        self.days_input = discord.ui.TextInput(
            default="",
            placeholder="예: 7, 30 (비우면 전체)",
            required=False,
            max_length=4,
        )
        self.keyword_input = discord.ui.TextInput(
            default="",
            placeholder="포함 단어 (선택)",
            required=False,
            max_length=80,
        )
        self.format_radio = discord.ui.RadioGroup(
            required=True,
            options=[
                discord.RadioGroupOption(label="📄 텍스트 대화록 (.txt)", value="txt", default=True),
                discord.RadioGroupOption(label="💬 채팅기록만 (.txt · 순수 대화만)", value="chat_only"),
                discord.RadioGroupOption(label="🧾 구조화 JSON (.json)", value="json"),
            ],
        )
        self.add_item(discord.ui.Label(text="대상 채널 ID", component=self.target_channel_id))
        self.add_item(discord.ui.Label(text="추출 최대 개수", component=self.limit_input))
        self.add_item(discord.ui.Label(text="최근 N일 필터 (선택)", component=self.days_input))
        self.add_item(discord.ui.Label(text="키워드 필터 (선택)", component=self.keyword_input))
        self.add_item(discord.ui.Label(text="파일 형식", component=self.format_radio))

    async def on_submit(self, interaction: discord.Interaction):
        if not _is_strict_server_admin(interaction):
            await core.safe_send_response(interaction, content="❌ **서버 관리자(Administrator)** 만 사용할 수 있습니다.", ephemeral=True)
            return
        raw_cid = (self.target_channel_id.value or "").strip()
        if raw_cid and not raw_cid.isdigit():
            await core.safe_send_response(interaction, content="❌ 채널 ID는 숫자만 입력해 주세요.", ephemeral=True)
            return
        cid = int(raw_cid) if raw_cid else (getattr(interaction.channel, "id", 0) or 0)
        try:
            lim = int((self.limit_input.value or "1000").strip())
        except ValueError:
            lim = 1000
        raw_days = (self.days_input.value or "").strip()
        days_val = int(raw_days) if raw_days.isdigit() and int(raw_days) > 0 else None
        kw = (self.keyword_input.value or "").strip() or None
        fmt = self.format_radio.value if self.format_radio.value in ("txt", "chat_only", "json") else "txt"
        await core.safe_defer(interaction, ephemeral=True, thinking=True)
        if self.mode == "live":
            live_ch = interaction.guild.get_channel_or_thread(cid) if hasattr(interaction.guild, "get_channel_or_thread") else interaction.guild.get_channel(cid)
            await _export_live_channel_history(interaction, live_ch or interaction.channel, limit=lim, days=days_val, keyword=kw, fmt=fmt)
        else:
            await _export_archived_channel_history(interaction, self.logger_cog, channel_id=cid, limit=lim, days=days_val, keyword=kw, fmt=fmt)


class ChatHistoryAuditExtractModal(core.SafeModal, title="🔎 기존 감사로그 역추출"):
    _modal_intro = "이미 감사로그 채널에 기록된 삭제·수정·채널삭제 로그를 채널 ID나 이름으로 역추출합니다."
    _modal_field_descriptions = {
        "target_channel_id": "추적할 채널의 숫자 ID (삭제된 채널 ID 입력 가능)",
        "target_channel_name": "또는 채널명 (예: 자유채팅, # 제외)",
        "scan_limit": "스캔할 최근 감사로그 메시지 수 (50 ~ 3000)",
        "format_radio": "내보낼 역추출 리포트 파일 형식을 선택하세요.",
    }

    def __init__(self, default_channel_id: Optional[int] = None, default_channel_name: str = ""):
        super().__init__()
        clean_def_nm = (default_channel_name or "").strip().lstrip("#")
        if clean_def_nm.startswith("channel-"):
            clean_def_nm = ""
        self.target_channel_id = discord.ui.TextInput(
            default=str(default_channel_id) if default_channel_id else "",
            placeholder="예: 123456789012345678",
            required=False,
            max_length=24,
        )
        self.target_channel_name = discord.ui.TextInput(
            default=clean_def_nm[:80],
            placeholder="예: 자유채팅 (ID 미입력 시 사용)",
            required=False,
            max_length=80,
        )
        self.scan_limit = discord.ui.TextInput(
            default="1000",
            placeholder="50 ~ 3000",
            required=True,
            max_length=4,
        )
        self.format_radio = discord.ui.RadioGroup(
            required=True,
            options=[
                discord.RadioGroupOption(label="📄 텍스트 리포트 (.txt)", value="txt", default=True),
                discord.RadioGroupOption(label="💬 채팅기록만 (.txt · 순수 대화만)", value="chat_only"),
                discord.RadioGroupOption(label="🧾 구조화 JSON (.json)", value="json"),
            ],
        )
        self.add_item(discord.ui.Label(text="대상 채널 ID (삭제된 채널 가능)", component=self.target_channel_id))
        self.add_item(discord.ui.Label(text="대상 채널 이름 (선택)", component=self.target_channel_name))
        self.add_item(discord.ui.Label(text="스캔할 감사로그 메시지 수", component=self.scan_limit))
        self.add_item(discord.ui.Label(text="파일 형식", component=self.format_radio))

    async def on_submit(self, interaction: discord.Interaction):
        if not _is_strict_server_admin(interaction):
            await core.safe_send_response(interaction, content="❌ **서버 관리자(Administrator)** 만 사용할 수 있습니다.", ephemeral=True)
            return
        raw_cid = (self.target_channel_id.value or "").strip()
        raw_nm = (self.target_channel_name.value or "").strip().lstrip("#")
        if raw_cid and not raw_cid.isdigit():
            await core.safe_send_response(interaction, content="❌ 채널 ID는 숫자만 입력해 주세요.", ephemeral=True)
            return
        if not raw_cid and not raw_nm:
            await core.safe_send_response(interaction, content="❌ 채널 ID 또는 채널 이름 중 하나 이상 입력해 주세요.", ephemeral=True)
            return
        try:
            lim = int((self.scan_limit.value or "1000").strip())
        except ValueError:
            lim = 1000
        fmt = self.format_radio.value if self.format_radio.value in ("txt", "chat_only", "json") else "txt"
        await core.safe_defer(interaction, ephemeral=True, thinking=True)
        await _export_audit_log_reverse_extract(
            interaction,
            target_channel_id=int(raw_cid) if raw_cid else 0,
            target_channel_name=raw_nm,
            scan_limit=lim,
            fmt=fmt,
        )


class ChatArchivePurgeConfirmView(core.SafeView):
    """서버 채팅 아카이브 전체 비우기 2단계 관리자 확인 뷰"""
    _v2_hero_cta = ("btn_confirm_purge",)

    def __init__(self, guild_id: int = 0, parent_view: Optional["ChatArchiveHubView"] = None):
        super().__init__(timeout=60)
        self.guild_id = int(guild_id or 0)
        self.parent_view = parent_view

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if not await super().interaction_check(interaction):
            return False
        if not _is_strict_server_admin(interaction):
            await core.safe_send_response(interaction, content="❌ **서버 관리자(Administrator)** 만 사용할 수 있습니다.", ephemeral=True)
            return False
        return True

    @discord.ui.button(label="🗑️ 영구 삭제 확인", style=discord.ButtonStyle.danger, row=0)
    async def btn_confirm_purge(self, interaction: discord.Interaction, button: discord.ui.Button):
        await core.safe_defer(interaction, ephemeral=True)
        gid = self.guild_id or (interaction.guild.id if interaction.guild else 0)
        deleted_cnt = await asyncio.to_thread(chat_archive_core.purge_guild_archive, gid)
        if self.parent_view is not None:
            self.parent_view.archived_channels = []
            self.parent_view.selected_channel_id = None
            self.parent_view.stats = await asyncio.to_thread(chat_archive_core.get_guild_archive_stats, gid)
            self.parent_view._rebuild_items()
        embed = discord.Embed(
            title="🧹 서버 채팅 아카이브 삭제 완료",
            description=f"저장되어 있던 **`{deleted_cnt:,}건`** 의 아카이브 메시지를 영구 삭제했습니다.",
            color=discord.Color.orange(),
        )
        await core.safe_edit_response(interaction, embed=embed, view=None)

    @discord.ui.button(label="취소", style=discord.ButtonStyle.secondary, row=0)
    async def btn_cancel(self, interaction: discord.Interaction, button: discord.ui.Button):
        await core.safe_edit_response(
            interaction,
            embed=discord.Embed(title="취소됨", description="채팅 아카이브 삭제를 취소했습니다.", color=discord.Color.greyple()),
            view=None,
        )


class ChatArchiveHubView(core.SafeView):
    """[서버 관리자 전용] 채팅 내역 추출·아카이브(삭제된 채널 포함)·자동백업·감사로그 역추출 허브"""
    _v2_hero_cta = ("btn_export_live",)
    _v2_collapsible_mode = "all"
    _v2_collapsible_keep_open = 1
    _v2_overflow_menus = (
        {
            "row": 4,
            "groups": (
                ("⚙️ 아카이브 제어", ("btn_toggle_archive", "btn_toggle_del_backup", "btn_archive_settings")),
                ("⚠️ 데이터 관리", ("btn_purge_archive",)),
            ),
        },
    )
    _v2_overflow_descriptions = {
        "btn_toggle_archive": "앞으로의 채팅 메시지 SQLite 아카이브 저장을 켜거나 끕니다.",
        "btn_toggle_del_backup": "채널 삭제 시 감사로그 자동 대화록(.txt) 첨부를 켜거나 끕니다.",
        "btn_archive_settings": "보존 일수, 최대 저장 건수, 봇 포함 여부를 변경합니다.",
        "btn_purge_archive": "이 서버의 모든 아카이브 메시지를 영구 삭제합니다.",
    }

    def __init__(
        self,
        guild: Optional[discord.Guild] = None,
        cfg: Optional[dict] = None,
        archived_channels: Optional[list[dict]] = None,
        deleted_channels: Optional[list[dict]] = None,
        stats: Optional[dict] = None,
        selected_channel_id: Optional[int] = None,
        selected_channel_name: str = "",
        selected_channel_is_deleted: bool = False,
        logger_cog: Optional["LoggerCog"] = None,
    ):
        super().__init__(timeout=600)
        self.guild = guild
        self.guild_id = int(getattr(guild, "id", 0) or 0)
        self.cfg = chat_archive_core.normalize_archive_config(cfg)
        self.archived_channels = list(archived_channels or [])
        if deleted_channels is not None:
            self.deleted_channels = list(deleted_channels)
        else:
            self.deleted_channels = [c for c in self.archived_channels if c.get("is_deleted")]
        self.stats = dict(stats or {"total_messages": 0, "total_channels": 0, "deleted_channels": 0})
        self.selected_channel_id = int(selected_channel_id) if selected_channel_id else None
        self.selected_channel_name = str(selected_channel_name or "")
        self.selected_channel_is_deleted = bool(selected_channel_is_deleted)
        self.logger_cog = logger_cog
        self._rebuild_items()

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if not await super().interaction_check(interaction):
            return False
        if not _is_strict_server_admin(interaction):
            await core.safe_send_response(
                interaction,
                content="❌ 이 패널은 **서버 관리자(Administrator)** 만 조작할 수 있습니다.",
                ephemeral=True,
            )
            return False
        return True

    def _rebuild_items(self) -> None:
        self.clear_items()
        # Row 0: 삭제된 채널 전용 선택 드롭다운 (아카이브 + 캐시 + 서버 감사로그 + 기존 로그채널)
        del_opts: list[discord.SelectOption] = []
        for ch in self.deleted_channels[:25]:
            cid = int(ch["channel_id"])
            nm = str(ch.get("channel_name") or f"channel-{cid}")
            msg_cnt = int(ch.get("message_count") or 0)
            src_txt = _format_deleted_channel_source_label(list(ch.get("sources") or [])) or "감지됨"
            dt_part = ""
            if ch.get("deleted_at"):
                try:
                    dt_part = datetime.datetime.fromtimestamp(int(ch["deleted_at"]), tz=core.KST).strftime("%m/%d")
                except Exception:
                    dt_part = ""
            parts = [f"ID: {cid}"]
            parts.append(f"아카이브 {msg_cnt:,}건" if msg_cnt > 0 else "감사로그 역추출")
            if dt_part:
                parts.append(dt_part)
            parts.append(src_txt)
            del_opts.append(discord.SelectOption(
                label=f"🗑️ #{nm}"[:100],
                value=str(cid),
                description=" · ".join(parts)[:100],
                default=(self.selected_channel_id == cid and self.selected_channel_is_deleted),
            ))
        if not del_opts:
            del_opts.append(discord.SelectOption(label="감지된 삭제된 채널이 없습니다", value="__none__", description="새로고침하거나 채널 ID로 직접 추출하세요"))
        sel_del = discord.ui.Select(
            placeholder=f"🗑️ 삭제된 채널 선택 ({len(self.deleted_channels)}개 감지)",
            options=del_opts,
            disabled=(not self.deleted_channels),
            row=0,
            custom_id="norosi:ChatArchiveHubView:del_ch_select",
        )
        sel_del.callback = self._on_select_deleted_channel
        self.add_item(sel_del)

        # Row 1: 활성(미삭제) 아카이브 채널 선택 드롭다운
        active_arch = [c for c in self.archived_channels if not c.get("is_deleted")]
        opts: list[discord.SelectOption] = []
        for ch in active_arch[:25]:
            cid = int(ch["channel_id"])
            label = f"💬 #{ch.get('channel_name') or cid}"[:100]
            desc = f"ID: {cid} · 저장 {int(ch.get('message_count') or 0):,}건"[:100]
            opts.append(discord.SelectOption(
                label=label,
                value=str(cid),
                description=desc,
                default=(self.selected_channel_id == cid and not self.selected_channel_is_deleted),
            ))
        if not opts:
            opts.append(discord.SelectOption(label="저장된 활성 아카이브 채널이 없습니다", value="__none__", description="아카이브를 켜면 자동 저장됩니다"))
        sel_ch = discord.ui.Select(
            placeholder="💬 활성 아카이브 채널 선택",
            options=opts,
            disabled=(not active_arch),
            row=1,
            custom_id="norosi:ChatArchiveHubView:arch_ch_select",
        )
        sel_ch.callback = self._on_select_archived_channel
        self.add_item(sel_ch)

        # Row 2: 아카이브 저장 제외 채널 선택기
        excl_defaults = [
            discord.Object(id=int(cid))
            for cid in (self.cfg.get("excluded_channel_ids") or [])
            if str(cid).isdigit() and self.guild and self.guild.get_channel(int(cid))
        ][:25]
        excl_sel = discord.ui.ChannelSelect(
            placeholder="🚫 아카이브 제외 채널 선택 (여러 개 가능)",
            min_values=0,
            max_values=25,
            default_values=excl_defaults,
            row=2,
            custom_id="norosi:ChatArchiveHubView:excl_select",
        )
        excl_sel.callback = self._on_select_excluded_channels
        self.add_item(excl_sel)

        # Row 3: 핵심 추출 액션 4종 (모바일 385px 이내 컴팩트 라벨)
        btn_live = discord.ui.Button(label="실시간", emoji="💬", style=discord.ButtonStyle.primary, row=3, custom_id="norosi:ChatArchiveHubView:btn_export_live")
        btn_live.callback = self._on_export_live
        self.add_item(btn_live)
        self.btn_export_live = btn_live

        btn_arch = discord.ui.Button(label="아카이브", emoji="🗄️", style=discord.ButtonStyle.success, row=3, custom_id="norosi:ChatArchiveHubView:btn_export_archive")
        btn_arch.callback = self._on_export_archive
        self.add_item(btn_arch)

        btn_audit = discord.ui.Button(label="역추출", emoji="🔎", style=discord.ButtonStyle.secondary, row=3, custom_id="norosi:ChatArchiveHubView:btn_export_audit")
        btn_audit.callback = self._on_export_audit
        self.add_item(btn_audit)

        btn_ref = discord.ui.Button(label="갱신", emoji="🔄", style=discord.ButtonStyle.secondary, row=3, custom_id="norosi:ChatArchiveHubView:btn_refresh")
        btn_ref.callback = self._on_refresh
        self.add_item(btn_ref)

        # Row 4: 설정 / 관리 (Overflow Menu 그룹화)
        is_on = bool(self.cfg.get("enabled"))
        btn_tog = discord.ui.Button(
            label="끔" if is_on else "켬",
            emoji="🔴" if is_on else "🟢",
            style=discord.ButtonStyle.danger if is_on else discord.ButtonStyle.success,
            row=4,
            custom_id="norosi:ChatArchiveHubView:btn_toggle_archive",
        )
        btn_tog.callback = self._on_toggle_archive
        self.add_item(btn_tog)
        self.btn_toggle_archive = btn_tog

        bk_on = bool(self.cfg.get("auto_backup_on_channel_delete", True))
        btn_bk = discord.ui.Button(
            label="백업ON" if bk_on else "백업OFF",
            emoji="🗑️",
            style=discord.ButtonStyle.success if bk_on else discord.ButtonStyle.secondary,
            row=4,
            custom_id="norosi:ChatArchiveHubView:btn_toggle_del_backup",
        )
        btn_bk.callback = self._on_toggle_del_backup
        self.add_item(btn_bk)
        self.btn_toggle_del_backup = btn_bk

        btn_set = discord.ui.Button(label="설정", emoji="⚙️", style=discord.ButtonStyle.secondary, row=4, custom_id="norosi:ChatArchiveHubView:btn_archive_settings")
        btn_set.callback = self._on_open_settings
        self.add_item(btn_set)
        self.btn_archive_settings = btn_set

        btn_purge = discord.ui.Button(label="비우기", emoji="🧹", style=discord.ButtonStyle.danger, row=4, custom_id="norosi:ChatArchiveHubView:btn_purge_archive")
        btn_purge.callback = self._on_purge
        self.add_item(btn_purge)
        self.btn_purge_archive = btn_purge

    def build_embed(self) -> discord.Embed:
        g_name = getattr(self.guild, "name", "서버") if self.guild else "서버"
        on_txt = "🟢 **활성 (ON)**" if self.cfg.get("enabled") else "🔴 **비활성 (OFF · 기본값)**"
        bk_txt = "🟢 **켜짐**" if self.cfg.get("auto_backup_on_channel_delete", True) else "⚪ **꺼짐**"
        bot_txt = "포함" if self.cfg.get("include_bots") else "제외"
        excl_ids = self.cfg.get("excluded_channel_ids") or []
        excl_str = ", ".join(f"<#{cid}>" for cid in excl_ids[:10]) + (f" 외 {len(excl_ids) - 10}개" if len(excl_ids) > 10 else "") if excl_ids else "없음"
        if self.selected_channel_id:
            sel_tag = "🗑️" if self.selected_channel_is_deleted else "💬"
            sel_nm = f" #{self.selected_channel_name}" if self.selected_channel_name else ""
            sel_str = f"{sel_tag}{sel_nm} (ID: `{self.selected_channel_id}`) — 아래 `아카이브` 또는 `역추출` 클릭"
        else:
            sel_str = "미선택 (위 드롭다운에서 삭제된/활성 채널 선택)"
        del_preview_lines = []
        for dch in self.deleted_channels[:5]:
            dcid = int(dch["channel_id"])
            dnm = str(dch.get("channel_name") or f"channel-{dcid}")
            dcnt = int(dch.get("message_count") or 0)
            dinfo = f"아카이브 `{dcnt:,}건`" if dcnt > 0 else "감사로그 역추출"
            del_preview_lines.append(f"  - 🗑️ `#{dnm}` (`{dcid}` · {dinfo})")
        del_block = ("\n" + "\n".join(del_preview_lines)) if del_preview_lines else " 없음"
        return discord.Embed(
            title=f"🗃️ {g_name} 채팅 내역 아카이브 & 추출 센터",
            description=(
                "🔒 **서버 관리자(Administrator) 전용** · 모든 파일은 관리자 본인에게만 비공개(`ephemeral`) 전송됩니다.\n\n"
                f"• **실시간 아카이브 저장:** {on_txt}\n"
                f"• **채널 삭제 시 자동 대화록 백업:** {bk_txt}\n"
                f"• **보존 정책:** 최근 **`{self.cfg['retention_days']}일`** · 상한 **`{self.cfg['max_messages_per_guild']:,}건`** · 봇 메시지 `{bot_txt}`\n"
                f"• **제외 채널:** {excl_str}\n"
                f"• **저장 현황:** 메시지 **`{self.stats.get('total_messages', 0):,}건`** · 활성 채널 `{max(0, int(self.stats.get('total_channels', 0)) - int(self.stats.get('deleted_channels', 0)))}`개 · 삭제된 채널 **`{len(self.deleted_channels)}개`** 감지\n"
                f"• **선택된 대상:** {sel_str}\n"
                f"• **감지된 삭제된 채널 (최대 5개 미리보기):**{del_block}\n\n"
                "💡 **4가지 기능 & 순수 채팅 추출 안내:**\n"
                "1️⃣ **실시간 추출:** 살아 있는 채널 대화를 `전체 TXT` / `채팅기록만 TXT` / `JSON` 으로 내보냅니다.\n"
                "2️⃣ **아카이브 추출:** 저장된 **삭제된 채널** 포함 이전 대화를 선택·추출합니다. (`채팅기록만` 지원)\n"
                "3️⃣ **삭제 자동백업:** 채널 삭제 시 아카이브·캐시 대화를 감사로그에 자동 첨부합니다.\n"
                "4️⃣ **감사로그 역추출:** 이미 감사로그 채널에 남은 삭제·수정 기록을 모아 추출합니다."
            ),
            color=discord.Color.from_rgb(0, 204, 221),
            timestamp=datetime.datetime.now(core.KST),
        )

    async def _refresh_state(self, guild_id: int, guild: Optional[discord.Guild] = None) -> None:
        data = await asyncio.to_thread(core.get_cached_data_ro)
        self.cfg = chat_archive_core.get_archive_config(data, guild_id)
        self.archived_channels = await asyncio.to_thread(chat_archive_core.list_archived_channels, guild_id, limit=50)
        g_obj = guild or self.guild
        if g_obj is not None:
            self.deleted_channels = await _discover_deleted_channels(g_obj, self.logger_cog, force_refresh=True, limit=25)
        self.stats = await asyncio.to_thread(chat_archive_core.get_guild_archive_stats, guild_id)
        self._rebuild_items()

    async def _on_select_deleted_channel(self, interaction: discord.Interaction):
        val = interaction.data.get("values", [None])[0] if isinstance(interaction.data, dict) else None
        if val and str(val).isdigit():
            cid = int(val)
            self.selected_channel_id = cid
            self.selected_channel_is_deleted = True
            matched = next((c for c in self.deleted_channels if int(c["channel_id"]) == cid), None)
            self.selected_channel_name = str(matched.get("channel_name") or "") if matched else ""
        self._rebuild_items()
        await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)

    async def _on_select_archived_channel(self, interaction: discord.Interaction):
        val = interaction.data.get("values", [None])[0] if isinstance(interaction.data, dict) else None
        if val and str(val).isdigit():
            cid = int(val)
            self.selected_channel_id = cid
            self.selected_channel_is_deleted = False
            matched = next((c for c in self.archived_channels if int(c["channel_id"]) == cid), None)
            self.selected_channel_name = str(matched.get("channel_name") or "") if matched else ""
        self._rebuild_items()
        await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)

    async def _on_select_excluded_channels(self, interaction: discord.Interaction):
        if not interaction.guild:
            await core.safe_send_response(interaction, content="❌ 서버 채널에서만 사용할 수 있습니다.", ephemeral=True)
            return
        raw_vals = (interaction.data.get("values", []) if isinstance(interaction.data, dict) else []) or []
        excl_ids = [int(v) for v in raw_vals if str(v).isdigit()]
        gid = interaction.guild.id

        def _save():
            with core._DATA_LOCK:
                d = core.load_data()
                cfg = chat_archive_core.set_archive_config(d, gid, excluded_channel_ids=excl_ids)
                core.save_data(d)
                return cfg

        self.cfg = await asyncio.to_thread(_save)
        self._rebuild_items()
        await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)

    async def _on_export_live(self, interaction: discord.Interaction):
        await core.safe_send_modal(
            interaction,
            ChatHistoryExportModal(mode="live", default_channel_id=self.selected_channel_id or getattr(interaction.channel, "id", None), logger_cog=self.logger_cog),
        )

    async def _on_export_archive(self, interaction: discord.Interaction):
        await core.safe_send_modal(
            interaction,
            ChatHistoryExportModal(mode="archive", default_channel_id=self.selected_channel_id, logger_cog=self.logger_cog),
        )

    async def _on_export_audit(self, interaction: discord.Interaction):
        await core.safe_send_modal(
            interaction,
            ChatHistoryAuditExtractModal(
                default_channel_id=self.selected_channel_id,
                default_channel_name=self.selected_channel_name,
            ),
        )

    async def _on_refresh(self, interaction: discord.Interaction):
        if not interaction.guild:
            await core.safe_send_response(interaction, content="❌ 서버 채널에서만 사용할 수 있습니다.", ephemeral=True)
            return
        await self._refresh_state(interaction.guild.id, guild=interaction.guild)
        await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)

    async def _on_toggle_archive(self, interaction: discord.Interaction):
        if not interaction.guild:
            await core.safe_send_response(interaction, content="❌ 서버 채널에서만 사용할 수 있습니다.", ephemeral=True)
            return
        gid = interaction.guild.id
        target_on = not bool(self.cfg.get("enabled"))

        def _save():
            with core._DATA_LOCK:
                d = core.load_data()
                cfg = chat_archive_core.set_archive_config(d, gid, enabled=target_on)
                core.save_data(d)
                return cfg

        self.cfg = await asyncio.to_thread(_save)
        self._rebuild_items()
        await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)

    async def _on_toggle_del_backup(self, interaction: discord.Interaction):
        if not interaction.guild:
            await core.safe_send_response(interaction, content="❌ 서버 채널에서만 사용할 수 있습니다.", ephemeral=True)
            return
        gid = interaction.guild.id
        target_bk = not bool(self.cfg.get("auto_backup_on_channel_delete", True))

        def _save():
            with core._DATA_LOCK:
                d = core.load_data()
                cfg = chat_archive_core.set_archive_config(d, gid, auto_backup_on_channel_delete=target_bk)
                core.save_data(d)
                return cfg

        self.cfg = await asyncio.to_thread(_save)
        self._rebuild_items()
        await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)

    async def _on_open_settings(self, interaction: discord.Interaction):
        await core.safe_send_modal(interaction, ChatArchiveConfigModal(parent_view=self))

    async def _on_purge(self, interaction: discord.Interaction):
        if not interaction.guild:
            await core.safe_send_response(interaction, content="❌ 서버 채널에서만 사용할 수 있습니다.", ephemeral=True)
            return
        confirm_view = ChatArchivePurgeConfirmView(guild_id=interaction.guild.id, parent_view=self)
        emb = discord.Embed(
            title="⚠️ 서버 채팅 아카이브 전체 삭제 확인",
            description=(
                f"이 서버에 저장된 **`{self.stats.get('total_messages', 0):,}건`** 의 채팅 아카이브를 영구 삭제합니다.\n"
                "삭제된 기록은 복구할 수 없습니다. 진행하시겠습니까?"
            ),
            color=discord.Color.red(),
        )
        await core.safe_send_response(interaction, embed=emb, view=confirm_view, ephemeral=True)


async def setup(bot):
    await bot.add_cog(LoggerCog(bot))
