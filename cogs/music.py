import os
import re
import copy
import time
import shlex
import random
import asyncio
import queue
import tempfile
import threading
import datetime
from typing import Optional
from urllib.parse import urlparse
import discord
from discord import app_commands
from discord.ext import commands, tasks
import core

_ALLOWED_PLAYLIST_HOSTS = ("youtube.com", "youtu.be", "spotify.com", "soundcloud.com")


def _is_allowed_music_playlist_url(url: str) -> bool:
    raw = str(url or "").strip()
    if not raw:
        return False
    try:
        parsed = urlparse(raw)
    except Exception:
        return False
    if parsed.scheme not in ("http", "https"):
        return False
    host = (parsed.hostname or "").lower().rstrip(".")
    if not host:
        return False
    if not any(host == dom or host.endswith("." + dom) for dom in _ALLOWED_PLAYLIST_HOSTS):
        return False
    return bool(core.is_safe_external_url(raw))

# PCMVolumeTransformer가 하위 오디오 소스의 _current_error를 투명하게 전달하도록 확장
if not hasattr(discord.PCMVolumeTransformer, "_current_error"):
    discord.PCMVolumeTransformer._current_error = property(lambda self: getattr(self.original, "_current_error", None))

# 디스코드 음성 전송용 libopus 라이브러리 초기 로드 보장
try:
    core.ensure_opus_loaded()
except Exception:
    pass


def _parse_platform_input(raw_val: str, default_plat: str = "YouTube") -> str:
    """한글/영문 플랫폼 입력값을 표준 플랫폼 키('YouTube' | 'Spotify' | 'SoundCloud')로 정규화"""
    v = (raw_val or "").strip().lower()
    if not v:
        return default_plat if default_plat in core.PLAYLIST_PLATFORMS else "YouTube"
    if any(k in v for k in ("스튜디오", "스포", "spotify", "sp", "🟢")):
        return "Spotify"
    if any(k in v for k in ("사운드", "사클", "soundcloud", "sc", "☁")):
        return "SoundCloud"
    if any(k in v for k in ("유튜브", "유튭", "youtube", "yt", "📺")):
        return "YouTube"
    return default_plat if default_plat in core.PLAYLIST_PLATFORMS else "YouTube"


def _get_track_url_for_platform(trk: dict, plat: str) -> str:
    """선택한 플랫폼(YouTube / Spotify / SoundCloud)에 맞는 곡 바로가기 링크 반환"""
    norm = core.normalize_playlist_track(trk)
    if plat == "Spotify":
        return norm["sp_url"]
    if plat == "SoundCloud":
        return norm["sc_url"]
    if plat == "YouTube":
        return norm["yt_url"]
    return norm["url"]


# ==========================================
# 음악 추천 & 보관함 & 맞춤 타이머 모달/뷰 클래스
# ==========================================
class MusicRecommendView(core.SafeView):
    _v2_overflow_mode = "none"
    _v2_hero_cta = ("shuffle_music",)
    def __init__(self, track_info, bot_instance, prefs, is_morning=False):
        super().__init__(timeout=3600)
        self.bot_instance = bot_instance
        self.prefs = prefs
        self.is_morning = is_morning
        self.track_info = dict(track_info)

        self.add_item(discord.ui.Button(
            label=f"🎧 {track_info['platform']} 듣기",
            url=track_info["url"],
            style=discord.ButtonStyle.link,
            row=0,
        ))

    @discord.ui.button(label="🔄 다른 곡 추천", style=discord.ButtonStyle.secondary, row=0)
    async def shuffle_music(self, interaction: discord.Interaction, button: discord.ui.Button):
        await core.safe_defer(interaction)
        latest_prefs = core.get_guild_music_prefs(await asyncio.to_thread(core.load_data), interaction.guild_id) or self.prefs
        track_info, error = await core.get_recommended_music(latest_prefs)
        if error or not track_info:
            await interaction.followup.send(f"❌ **다른 곡 추천 실패:** {error}", ephemeral=True)
            return
        embed, view = self.bot_instance.build_music_embed_and_view(track_info, latest_prefs, is_morning=self.is_morning)
        await core.safe_edit_response(interaction, embed=embed, view=view)

    @discord.ui.button(label="❤️ 보관함 담기", style=discord.ButtonStyle.danger, row=0)
    async def like_music(self, interaction: discord.Interaction, button: discord.ui.Button):
        await core.safe_defer(interaction, ephemeral=True)
        u_key = str(interaction.user.id)
        u_name = interaction.user.display_name

        def _toggle_like_music(data: dict) -> bool:
            profile = core.ensure_user_profile(data, u_key, u_name)
            liked_list = profile.get("liked_music")
            if not isinstance(liked_list, list):
                liked_list = []
                profile["liked_music"] = liked_list

            found_idx = next((i for i, t in enumerate(liked_list) if t.get("url") == self.track_info.get("url")), None)
            if found_idx is not None:
                liked_list.pop(found_idx)
                return False

            saved_item = dict(self.track_info)
            saved_item["added_at"] = core.get_now_datetime_str()
            saved_item["added_by"] = u_name
            liked_list.append(saved_item)
            return True

        added = await core.async_mutate_data(_toggle_like_music)
        if not added:
            await interaction.followup.send(
                f"💔 **{self.track_info['title']}** 곡을 보관함에서 삭제했습니다.",
                ephemeral=True
            )
            return

        await interaction.followup.send(
            f"❤️ **{self.track_info['title']}** 곡이 보관함에 저장되었습니다!\n*(💡 다시 버튼을 누르면 보관함에서 언제든 삭제할 수 있습니다)*",
            ephemeral=True
        )

    @discord.ui.button(label="💿 플리 추가", style=discord.ButtonStyle.success, row=1)
    async def add_to_playlist_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        await core.safe_defer(interaction, ephemeral=True)
        u_key = str(interaction.user.id)
        u_name = interaction.user.display_name

        def _add_rec_to_pl(data: dict):
            profile = core.ensure_user_profile(data, u_key, u_name)
            pls = core.ensure_user_playlists(profile, u_name)
            target_pl = pls[0]

            plat = _parse_platform_input(self.track_info.get("platform", ""), target_pl.get("platform", "Spotify"))
            norm_trk = core.normalize_playlist_track({
                "title": self.track_info.get("title", "제목 없음"),
                "artist": self.track_info.get("artist", "아티스트 미지정"),
                "platform": plat,
                "url": self.track_info.get("url", ""),
                "image": self.track_info.get("image"),
                "memo": "추천 음악에서 담은 곡 ✨",
            })
            t_em = target_pl.get("emoji", "🎧")
            t_nm = target_pl.get("name", "플레이리스트")
            if any(t.get("title") == norm_trk["title"] and t.get("artist") == norm_trk["artist"] for t in target_pl["tracks"]):
                return core.skip_save((False, norm_trk, t_em, t_nm))

            target_pl["tracks"].append(norm_trk)
            target_pl["updated_at"] = core.get_today_str()
            return True, norm_trk, t_em, t_nm

        added, norm_trk, t_em, t_nm = await core.async_mutate_data(_add_rec_to_pl)
        if not added:
            await interaction.followup.send(
                f"ℹ️ **{norm_trk['title']}** 곡은 이미 `{t_em} {t_nm}` 플레이리스트에 있습니다.",
                ephemeral=True
            )
            return

        await interaction.followup.send(
            f"💿 **{norm_trk['title']}** — `{norm_trk['artist']}` 곡을 **`{t_em} {t_nm}`** 플레이리스트에 추가했습니다.",
            ephemeral=True
        )

    @discord.ui.button(label="📚 내 보관함", style=discord.ButtonStyle.primary, row=1)
    async def open_my_library(self, interaction: discord.Interaction, button: discord.ui.Button):
        await core.safe_defer(interaction, ephemeral=True)
        data = await asyncio.to_thread(core.load_data)
        u_key = str(interaction.user.id)
        liked_raw = core.safe_get_dict(data, "user_profiles", u_key).get("liked_music")
        liked_list = [m for m in liked_raw if isinstance(m, dict)] if isinstance(liked_raw, list) else []
        view = MusicLibraryPaginationView(f"❤️ {interaction.user.display_name}님의 나만의 음악 보관함", liked_list, items_per_page=5, owner_id=interaction.user.id)
        await core.send_v2(interaction.followup, embed=view.build_embed(), view=view, ephemeral=True, wait=True)


class MusicLibraryPaginationView(core.SafeView):
    """음악 보관함 페이징 + 음성방 바로 재생 + 곡 삭제 + 랜덤 셔플 버튼 (개인 및 파트너 공유 보관함 겸용)"""
    _v2_hero_cta = ("play_voice_btn",)
    _v2_overflow_mode = "none"
    _v2_collapsible_mode = "all"
    _v2_collapsible_keep_open = 1
    def __init__(self, title_str: str = "❤️ 음악 보관함", music_list: list | None = None, items_per_page: int = 5, owner_id: int = 0):
        super().__init__(timeout=600)
        self.title_str = title_str
        self.music_list = sorted(list(music_list or []), key=lambda x: x.get("added_at", ""), reverse=True)
        self.items_per_page = items_per_page
        self.owner_id = int(owner_id or 0)
        self.current_page = 0
        self.update_buttons()

    def _restore_from_message(self, interaction: discord.Interaction):
        msg = getattr(interaction, "message", None)
        embeds = getattr(msg, "embeds", None) or []
        restored_page = 0
        if embeds:
            title = str(getattr(embeds[0], "title", "") or "")
            if title:
                self.title_str = title
            if "공유 음악 보관함" in self.title_str:
                self.owner_id = 0
                d = core.get_cached_data_ro()
                u_key = str(getattr(interaction.user, "id", 0))
                my_prof = core.safe_get_dict(d, "user_profiles", u_key)
                partner_id = str(my_prof.get("partner_id") or "")
                if not partner_id:
                    partners = core.as_dict(d.get("partners"))
                    p_val = partners.get(u_key)
                    if p_val:
                        partner_id = str(p_val)
                my_raw = my_prof.get("liked_music")
                partner_raw = core.safe_get_dict(d, "user_profiles", partner_id).get("liked_music") if partner_id else []
                my_music = [m for m in (my_raw or []) if isinstance(m, dict)] if isinstance(my_raw, list) else []
                partner_music = [m for m in (partner_raw or []) if isinstance(m, dict)] if isinstance(partner_raw, list) else []
                seen_urls = set()
                shared_list = []
                for m in (my_music + partner_music):
                    u = m.get("url")
                    if u and u not in seen_urls:
                        seen_urls.add(u)
                        shared_list.append(m)
                self.music_list = sorted(shared_list, key=lambda x: x.get("added_at", ""), reverse=True)
            footer = getattr(embeds[0], "footer", None)
            ft = str(getattr(footer, "text", "") or "")
            m = re.search(r"페이지\s*(\d+)\s*/\s*(\d+)", ft)
            if m:
                restored_page = max(0, int(m.group(1)) - 1)
        self.current_page = max(0, min(self.max_page, restored_page))
        self.update_buttons()

    @property
    def max_page(self):
        if not self.music_list:
            return 0
        return (len(self.music_list) - 1) // self.items_per_page

    def update_buttons(self):
        is_first = (self.current_page <= 0)
        is_last = (self.current_page >= self.max_page)
        self.back_5.disabled = is_first
        self.prev_page.disabled = is_first
        self.next_page.disabled = is_last
        self.forward_5.disabled = is_last
        has_songs = len(self.music_list) > 0
        self.shuffle_my_library.disabled = not has_songs
        self.play_voice_btn.disabled = not has_songs
        if self.owner_id:
            start_i = self.current_page * self.items_per_page
            p_items = self.music_list[start_i:start_i + self.items_per_page]
            if p_items:
                self.del_track_select.options = [
                    discord.SelectOption(
                        label=f"{start_i + idx}. {str(it.get('title') or '곡')[:70]}",
                        value=str(start_i + idx - 1),
                        description=str(it.get("artist") or "-")[:90],
                    )
                    for idx, it in enumerate(p_items, start=1)
                ]
                self.del_track_select.disabled = False
            else:
                self.del_track_select.options = [discord.SelectOption(label="삭제할 곡이 없습니다", value="NONE")]
                self.del_track_select.disabled = True
            if self.del_track_select not in self.children:
                self.add_item(self.del_track_select)
        else:
            if self.del_track_select in self.children:
                self.remove_item(self.del_track_select)
        core.sync_page_number_buttons(
            self,
            current_page=self.current_page,
            total_pages=self.max_page + 1,
            row=1,
            on_select=self._on_page_num_selected,
            zero_indexed=True,
            max_buttons=5,
            active_style=discord.ButtonStyle.primary,
            custom_id_prefix="norosi:MusicLib:p",
        )

    async def _on_page_num_selected(self, interaction: discord.Interaction, target_page: int):
        self.current_page = max(0, min(target_page, self.max_page))
        await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)

    def build_embed(self):
        self.update_buttons()
        start_idx = self.current_page * self.items_per_page
        page_items = self.music_list[start_idx:start_idx + self.items_per_page]

        embed = discord.Embed(
            title=self.title_str,
            color=discord.Color.from_rgb(255, 105, 180),
            timestamp=datetime.datetime.now(core.KST)
        )
        if not page_items:
            embed.description = "📭 보관함이 비어 있습니다."
        else:
            lines = []
            for idx, m in enumerate(page_items, start=start_idx + 1):
                by_str = f" · 💖 {m['added_by']}" if m.get("added_by") else ""
                lines.append(
                    f"**{idx}. [{m.get('title', '제목 없음')}]({m.get('url', 'https://open.spotify.com')})**\n"
                    f"   └ 🎤 `{m.get('artist', '-')}` · 🌐 `{m.get('platform', '-')}` · 🕒 `{m.get('added_at', '-')[:10]}`{by_str}"
                )
            embed.description = "\n\n".join(lines)
            embed.set_footer(text=f"페이지 {self.current_page + 1} / {self.max_page + 1} • 총 {len(self.music_list)}곡 보관 중")
        return embed

    @discord.ui.button(label="⏪ -5", style=discord.ButtonStyle.secondary, row=0)
    async def back_5(self, interaction: discord.Interaction, button: discord.ui.Button):
        self.current_page = max(0, self.current_page - 5)
        await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)

    @discord.ui.button(label="◀ 이전", style=discord.ButtonStyle.primary, row=0)
    async def prev_page(self, interaction: discord.Interaction, button: discord.ui.Button):
        self.current_page = max(0, self.current_page - 1)
        await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)

    @discord.ui.button(label="다음 ▶", style=discord.ButtonStyle.primary, row=0)
    async def next_page(self, interaction: discord.Interaction, button: discord.ui.Button):
        self.current_page = min(self.max_page, self.current_page + 1)
        await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)

    @discord.ui.button(label="+5 ⏩", style=discord.ButtonStyle.secondary, row=0)
    async def forward_5(self, interaction: discord.Interaction, button: discord.ui.Button):
        self.current_page = min(self.max_page, self.current_page + 5)
        await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)

    @discord.ui.button(label="🔀 보관함 셔플 뽑기", style=discord.ButtonStyle.success, row=0)
    async def shuffle_my_library(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not self.music_list:
            await core.safe_send_response(interaction, content="📭 보관함에 저장된 곡이 없습니다!", ephemeral=True)
            return

        chosen = random.choice(self.music_list)
        platform_name = chosen.get("platform", "Music")
        is_spotify = (platform_name == "Spotify")
        embed_color = discord.Color.from_rgb(29, 185, 84) if is_spotify else discord.Color.from_rgb(255, 85, 0)

        embed = discord.Embed(
            title=f"🔀 보관함 랜덤 셔플 곡 ({platform_name})",
            description=(
                f"### [{chosen.get('title', '제목 없음')}]({chosen.get('url', 'https://open.spotify.com')})\n"
                f"🎤 **아티스트:** `{chosen.get('artist', '알 수 없는 아티스트')}`"
            ),
            color=embed_color,
            url=chosen.get("url", "https://open.spotify.com"),
            timestamp=datetime.datetime.now(core.KST)
        )
        if chosen.get("image"):
            embed.set_thumbnail(url=chosen["image"])
        embed.set_footer(text=f"보관일: {chosen.get('added_at', '-')[:10]} • 보관함({len(self.music_list)}곡) 내 랜덤 추천 • {core.MUSIC_COPYRIGHT_DISCLAIMER}")

        link_view = discord.ui.View(timeout=600)
        link_view.add_item(discord.ui.Button(
            label=f"{platform_name}에서 바로 듣기",
            url=chosen.get("url", "https://open.spotify.com"),
            style=discord.ButtonStyle.link
        ))
        await core.safe_send_response(interaction, embed=embed, view=link_view)

    @discord.ui.button(label="▶️ 음성방 전체 재생", style=discord.ButtonStyle.primary, row=2)
    async def play_voice_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not interaction.guild:
            await core.safe_send_response(interaction, "❌ 서버 음성채널에서만 재생할 수 있습니다.", ephemeral=True)
            return
        if not self.music_list:
            await core.safe_send_response(interaction, "📭 보관함에 저장된 곡이 없습니다.", ephemeral=True)
            return
        tracks = [
            {
                "title": str(m.get("title") or "곡"),
                "artist": str(m.get("artist") or ""),
                "url": str(m.get("url") or ""),
                "platform": str(m.get("platform") or "YouTube"),
            }
            for m in self.music_list
        ]
        pl_data = {
            "id": f"liked_lib_{interaction.user.id}",
            "name": "내 애청곡 보관함",
            "emoji": "❤️",
            "platform": "YouTube",
            "tracks": tracks,
        }
        await start_voice_playlist_from_interaction(interaction, interaction.user, pl_data, start_index=0)

    @discord.ui.select(placeholder="🗑️ 현재 페이지에서 삭제할 애청곡 선택...", row=3, options=[discord.SelectOption(label="선택", value="NONE")])
    async def del_track_select(self, interaction: discord.Interaction, select: discord.ui.Select):
        if self.owner_id and interaction.user.id != self.owner_id:
            await core.safe_send_response(interaction, "❌ 본인의 애청곡 보관함만 편집할 수 있습니다.", ephemeral=True)
            return
        val = select.values[0]
        if not val.isdigit():
            await core.safe_defer(interaction)
            return
        idx = int(val)
        if not (0 <= idx < len(self.music_list)):
            await core.safe_defer(interaction)
            return
        await core.safe_defer(interaction)
        target = self.music_list.pop(idx)
        target_url = target.get("url")
        target_title = target.get("title")
        u_key = str(self.owner_id or interaction.user.id)

        def _remove_liked():
            with core._DATA_LOCK:
                d = core.load_data()
                prof = core.ensure_user_profile(d, u_key, interaction.user.display_name)
                liked = prof.get("liked_music")
                if isinstance(liked, list):
                    for i, item in enumerate(liked):
                        if isinstance(item, dict) and (item.get("url") == target_url and item.get("title") == target_title):
                            liked.pop(i)
                            break
                core.save_data(d)

        await asyncio.to_thread(_remove_liked)
        self.current_page = min(self.current_page, self.max_page)
        await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)


def _normalize_music_time_str(time_str: str):
    raw = (time_str or "").strip()
    m = re.match(r"^(\d{1,2}):(\d{1,2})$", raw)
    if m:
        h, mn = int(m.group(1)), int(m.group(2))
        if 0 <= h <= 23 and 0 <= mn <= 59:
            return f"{h:02d}:{mn:02d}"
    return None


def _has_music_sched_perm(interaction: discord.Interaction) -> bool:
    if str(interaction.user.id) == str(core.BOT_OWNER_ID):
        return True
    if not interaction.guild or not isinstance(interaction.user, discord.Member):
        return False
    perms = interaction.user.guild_permissions
    return bool(perms.administrator or perms.manage_guild)


def _can_control_voice_player(user: discord.abc.User, guild: Optional[discord.Guild]) -> tuple[bool, str]:
    if not guild:
        return False, "❌ 서버 채널에서만 사용할 수 있습니다."
    if str(user.id) == str(core.BOT_OWNER_ID):
        return True, ""
    if isinstance(user, discord.Member):
        perms = user.guild_permissions
        if perms.administrator or perms.manage_guild or perms.move_members:
            return True, ""
        vc = guild.voice_client
        if vc and vc.is_connected() and vc.channel:
            if not user.voice or not user.voice.channel or user.voice.channel.id != vc.channel.id:
                return False, f"❌ 현재 봇이 재생 중인 **{vc.channel.name}** 음성채널에 함께 입장한 멤버만 조작할 수 있습니다."
            return True, ""
        if user.voice and user.voice.channel:
            return True, ""
    return False, "❌ 먼저 음성채널에 입장한 상태에서 사용해 주세요."


async def _is_bot_owner(bot: Optional[discord.Client], user: Optional[discord.abc.User]) -> bool:
    """24/7 상주 모드 ON/OFF 등 봇 주인 전용 기능의 소유자 권한을 검증합니다."""
    if not user:
        return False
    if bot is not None and hasattr(bot, "is_bot_owner_user"):
        try:
            return bool(await bot.is_bot_owner_user(user))
        except Exception:
            pass
    uid = getattr(user, "id", None)
    if uid is None:
        return False
    if core.BOT_OWNER_ID and int(uid) == int(core.BOT_OWNER_ID):
        return True
    extra_owners = os.getenv("BOT_OWNER_IDS", "")
    if extra_owners:
        try:
            if int(uid) in {int(i.strip()) for i in extra_owners.split(",") if i.strip().isdigit()}:
                return True
        except Exception:
            pass
    if bot is not None and hasattr(bot, "is_owner"):
        try:
            return bool(await bot.is_owner(user))
        except Exception:
            pass
    return False


class MusicScheduleAddModal(core.SafeModal, title="⏰ 새 맞춤 음악 추천 타이머 추가"):
    _modal_intro = "매일 정해진 시각에 원하는 장르의 음악 추천 카드를 자동으로 전송하는 타이머를 등록합니다."
    _modal_field_descriptions = {
        "sched_time": "24시간제 HH:MM 형식으로 입력하세요. (예: 08:30, 22:00)",
        "sched_name": "타이머 카드에 표시될 알림 제목입니다.",
        "sched_genre": "추천받고 싶은 분위기나 장르 키워드 (예: 시티팝, 발라드, 보컬로이드)",
    }
    sched_time = discord.ui.TextInput(
        label="추천받을 시간 (24시간제 HH:MM 또는 H:MM)",
        placeholder="예: 08:30, 9:00, 15:00, 22:30",
        required=True,
        max_length=5
    )
    sched_name = discord.ui.TextInput(
        label="알림 타이머 이름",
        placeholder="예: 오후 3시 노동요, 밤 10시 수면 음악",
        default="맞춤 음악 추천",
        required=True,
        max_length=40
    )
    sched_genre = discord.ui.TextInput(
        label="테마/장르 키워드 (선택)",
        placeholder="예: lofi, pop, piano, chill (비워두면 시간대 감성 자동)",
        required=False,
        max_length=40
    )

    def __init__(self, hub_view, default_channel: discord.abc.GuildChannel):
        super().__init__()
        self.hub_view = hub_view
        self.default_channel = default_channel

    async def on_submit(self, interaction: discord.Interaction):
        if not _has_music_sched_perm(interaction):
            await core.safe_send_response(
                interaction,
                "❌ 음악 알림 타이머 추가/수정은 **서버 관리(Manage Guild)** 또는 **관리자(Administrator)** 권한이 있는 멤버만 사용할 수 있습니다.",
                ephemeral=True,
            )
            return
        clean_time = _normalize_music_time_str(self.sched_time.value)
        if not clean_time:
            await core.safe_send_response(
                interaction,
                "❌ 올바른 24시간제 시간 형식(예: `08:30`, `9:00`, `15:00`, `22:00`)으로 입력해 주세요. (00:00 ~ 23:59)",
                ephemeral=True
            )
            return

        await core.safe_defer(interaction)
        sched_id = f"sched_{int(time.time())}_{random.randint(100, 999)}"
        ch_id = self.default_channel.id if self.default_channel else (interaction.channel_id or 0)
        genre_val = self.sched_genre.value.strip() if self.sched_genre.value and self.sched_genre.value.strip() else None
        entry = {
            "id": sched_id,
            "time": clean_time,
            "channel_id": ch_id,
            "guild_id": interaction.guild_id or 0,
            "name": self.sched_name.value.strip() or "맞춤 음악 추천",
            "genre": genre_val,
            "last_sent": ""
        }

        def _add_sched_modal(data: dict) -> list:
            schedules = data.setdefault("music_schedules", [])
            schedules.append(entry)
            return list(schedules)

        schedules = await core.async_mutate_data(_add_sched_modal)
        self.hub_view.set_schedules(schedules)
        await core.safe_edit_response(interaction, embed=self.hub_view.build_embed(), view=self.hub_view)


class MusicScheduleHubView(core.SafeView):
    _v2_hero_cta = ("add_btn",)
    _v2_collapsible_mode = "all"
    _v2_collapsible_keep_open = 1
    """슬래시 인자 없이도 버튼과 모달로 음악 알림 타이머를 추가·삭제할 수 있는 관리 뷰 (현재 서버 타이머만 표시)"""
    def __init__(self, schedules: list, default_channel: discord.abc.GuildChannel, guild: discord.Guild = None):
        super().__init__(timeout=600)
        self.default_channel = default_channel
        self.guild = guild or getattr(default_channel, "guild", None)
        self.schedules = []
        self.set_schedules(schedules)

    def set_schedules(self, all_schedules: list):
        """전체 타이머 중 현재 서버 소속 타이머만 필터링하여 보드에 반영"""
        self.schedules = [s for s in (all_schedules or []) if core.is_schedule_in_guild(s, self.guild)]
        self.update_delete_select()

    def update_delete_select(self):
        if not self.schedules:
            self.delete_select.options = [discord.SelectOption(label="등록된 알림 타이머가 없습니다", value="NONE")]
            self.delete_select.disabled = True
        else:
            opts = []
            for idx, s in enumerate(sorted(self.schedules, key=lambda x: x.get("time", ""))[:25], start=1):
                label = f"{idx}. [{s.get('time', '-')}] {s.get('name', '음악 알림')}"[:95]
                desc = f"장르: {s.get('genre') or '감성 자동'} | 클릭 시 즉시 삭제"[:95]
                opts.append(discord.SelectOption(label=label, value=str(s.get("id")), description=desc, emoji="🗑️"))
            self.delete_select.options = opts
            self.delete_select.disabled = False

    def build_embed(self):
        guild_name = self.guild.name if self.guild else "현재 서버"
        embed = discord.Embed(
            title=f"⏰ [{guild_name}] 맞춤형 자동 음악 추천 타이머 관리 보드",
            color=discord.Color.from_rgb(0, 204, 221),
            timestamp=datetime.datetime.now(core.KST)
        )
        if not self.schedules:
            embed.description = "📭 현재 이 서버에 등록된 맞춤 음악 알림 타이머가 없습니다."
        else:
            lines = []
            for idx, s in enumerate(sorted(self.schedules, key=lambda x: x.get("time", "")), start=1):
                lines.append(
                    f"**{idx}. `{s.get('time')}` — {s.get('name', '음악 알림')}**\n"
                    f"   └ 📢 채널: <#{s.get('channel_id')}> · 🎸 테마: `{s.get('genre') or '요일·시간대 감성 자동'}`"
                )
            embed.description = "\n\n".join(lines)[:4000]
        embed.set_footer(text=f"총 {len(self.schedules)}개 타이머 등록됨")
        return embed

    @discord.ui.button(label="➕ 새 알림 타이머 추가", style=discord.ButtonStyle.primary, row=0)
    async def add_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not _has_music_sched_perm(interaction):
            await core.safe_send_response(
                interaction,
                "❌ 음악 알림 타이머 추가는 **서버 관리(Manage Guild)** 또는 **관리자(Administrator)** 권한이 있는 멤버만 사용할 수 있습니다.",
                ephemeral=True,
            )
            return
        await core.safe_send_modal(interaction, MusicScheduleAddModal(self, self.default_channel or interaction.channel))

    @discord.ui.button(label="🔄 새로고침", style=discord.ButtonStyle.secondary, row=0)
    async def refresh_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        await core.safe_defer(interaction)
        data = await asyncio.to_thread(core.load_data)
        self.set_schedules(data.get("music_schedules", []))
        await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)

    @discord.ui.select(placeholder="🗑️ 삭제할 음악 알림 타이머를 선택하세요...", row=1, options=[discord.SelectOption(label="선택", value="NONE")])
    async def delete_select(self, interaction: discord.Interaction, select: discord.ui.Select):
        if not _has_music_sched_perm(interaction):
            await core.safe_send_response(
                interaction,
                "❌ 음악 알림 타이머 삭제는 **서버 관리(Manage Guild)** 또는 **관리자(Administrator)** 권한이 있는 멤버만 사용할 수 있습니다.",
                ephemeral=True,
            )
            return
        val = select.values[0]
        if val == "NONE":
            await core.safe_defer(interaction)
            return
        await core.safe_defer(interaction)

        def _del_sched_hub(data: dict) -> list:
            schedules = data.get("music_schedules", [])
            data["music_schedules"] = [
                s for s in schedules
                if not (str(s.get("id")) == val and core.is_schedule_in_guild(s, self.guild))
            ]
            if len(data["music_schedules"]) == len(schedules):
                return core.skip_save(list(schedules))
            return list(data["music_schedules"])

        updated_scheds = await core.async_mutate_data(_del_sched_hub)
        self.set_schedules(updated_scheds)
        await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)


# ==========================================
# 💿 커스텀 음악 플레이리스트 (유튜브 / 스포티파이 / 사운드클라우드 선택 & 공유 시스템)
# ==========================================
class PlaylistCreateEditModal(core.SafeModal):
    _modal_intro = '새 플레이리스트를 생성하거나 기존 플레이리스트 정보를 수정합니다.'
    _modal_field_descriptions = {
        'pl_name': '플레이리스트 이름을 입력하세요.',
        'pl_platform': '주 사용 플랫폼을 입력하세요. (예: YouTube, Spotify)',
        'pl_emoji': '목록에 표시할 대표 이모지입니다. (선택)',
        'pl_desc': '플레이리스트에 대한 간단한 설명입니다. (선택)',
    }
    def __init__(self, studio_view: "PlaylistStudioView", is_edit: bool = False, parent_message: Optional[discord.Message] = None):
        super().__init__(title="✏️ 플레이리스트 정보 수정" if is_edit else "📁 새 음악 플레이리스트 만들기")
        self.studio_view = studio_view
        self.is_edit = is_edit
        self.parent_message = parent_message or getattr(studio_view, "message", None)
        cur_pl = studio_view.get_current_playlist()
        cur_plat = cur_pl.get("platform", "YouTube")
        if cur_plat not in ("YouTube", "Spotify", "SoundCloud"):
            cur_plat = "YouTube"

        self.pl_name = discord.ui.TextInput(
            placeholder="예: 새벽 감성 코딩 플리, 프로세카 명곡 모음",
            default=(cur_pl.get("name", "나만의 대표 플레이리스트") if is_edit else None),
            required=True,
            max_length=50,
        )
        self.pl_platform = discord.ui.RadioGroup(
            required=True,
            options=[
                discord.RadioGroupOption(label="▶️ YouTube (유튜브)", value="YouTube", default=(cur_plat == "YouTube")),
                discord.RadioGroupOption(label="🟢 Spotify (스포티파이)", value="Spotify", default=(cur_plat == "Spotify")),
                discord.RadioGroupOption(label="🟠 SoundCloud (사운드클라우드)", value="SoundCloud", default=(cur_plat == "SoundCloud")),
            ],
        )
        self.pl_emoji = discord.ui.TextInput(
            placeholder="예: 🎧, 🌙, 🔥, 🌸, 🎸",
            default=(cur_pl.get("emoji", "🎧") if is_edit else "🎧"),
            required=False,
            max_length=8,
        )
        self.pl_desc = discord.ui.TextInput(
            placeholder="예: 밤에 집중할 때 듣기 좋은 띵곡 리스트 ✨",
            default=(cur_pl.get("desc", "") if is_edit else None),
            required=False,
            max_length=120,
        )
        self.add_item(discord.ui.Label(text="플레이리스트 이름", component=self.pl_name))
        self.add_item(discord.ui.Label(text="기본 스트리밍 플랫폼", component=self.pl_platform))
        self.add_item(discord.ui.Label(text="대표 이모지 (선택)", component=self.pl_emoji))
        self.add_item(discord.ui.Label(text="플레이리스트 한줄 소개 / 분위기", component=self.pl_desc))

    async def on_submit(self, interaction: discord.Interaction):
        await core.safe_defer(interaction, ephemeral=True)
        owner_id = self.studio_view.owner.id
        owner_name = self.studio_view.owner.display_name
        cur_pl_id = self.studio_view.current_pl_id

        clean_name = self.pl_name.value.strip() or "나만의 플레이리스트"
        clean_plat = _parse_platform_input(self.pl_platform.value or "YouTube", "YouTube")
        clean_emoji = (self.pl_emoji.value or "🎧").strip()[:8] or "🎧"
        clean_desc = (self.pl_desc.value or "나만의 감성 음악 플레이리스트 ✨").strip()
        today_s = core.get_today_str()

        def _do_create_or_edit(data: dict):
            u_key = str(owner_id)
            profile = core.ensure_user_profile(data, u_key, owner_name)
            pls = core.ensure_user_playlists(profile, owner_name)
            if self.is_edit:
                target = next((p for p in pls if p["id"] == cur_pl_id), pls[0])
                target["name"] = clean_name
                target["platform"] = clean_plat
                target["emoji"] = clean_emoji
                target["desc"] = clean_desc
                target["updated_at"] = today_s
                return True, (data, target["id"], False)
            if len(pls) >= 20:
                return core.skip_save((False, None))
            new_id = f"pl_{int(time.time())}_{random.randint(100, 999)}"
            new_pl = {
                "id": new_id,
                "name": clean_name,
                "desc": clean_desc,
                "emoji": clean_emoji,
                "platform": clean_plat,
                "tracks": [],
                "likes": [],
                "share_count": 0,
                "created_at": today_s,
                "updated_at": today_s,
            }
            pls.append(new_pl)
            return True, (data, new_id, True)

        ok, res = await core.async_mutate_data(_do_create_or_edit)
        if not ok:
            await interaction.followup.send("❌ 플레이리스트는 1인당 최대 **20개**까지만 생성할 수 있습니다.", ephemeral=True)
            return
        fresh_data, pl_id, reset_page = res
        self.studio_view.current_pl_id = pl_id
        if reset_page:
            self.studio_view.current_page = 0
        self.studio_view.data = fresh_data
        if self.parent_message:
            try:
                await core.edit_v2(self.parent_message, embed=self.studio_view.build_embed(), view=self.studio_view)
            except Exception:
                pass
        else:
            try:
                await core.safe_edit_response(interaction, embed=self.studio_view.build_embed(), view=self.studio_view)
            except Exception:
                pass

        action_msg = f"✏️ **`{clean_name}`** 플레이리스트 정보가 수정되었습니다!" if self.is_edit else f"📁 새 플레이리스트 `{clean_emoji} {clean_name}` 생성 완료!"
        await interaction.followup.send(action_msg, ephemeral=True)


def _playlist_track_insert_index(position: str, track_count: int) -> int | None:
    if not position:
        return track_count
    if not position.isdigit():
        return None
    one_based_position = int(position)
    if not 1 <= one_based_position <= track_count + 1:
        return None
    return one_based_position - 1


class PlaylistAddTrackModal(core.SafeModal, title="➕ 플레이리스트에 새 곡 추가"):
    _modal_intro = '플레이리스트에 새 곡의 제목/URL·아티스트·플랫폼·위치를 입력해 추가합니다.'
    _modal_field_descriptions = {
        'track_input': '추가할 곡 제목 또는 YouTube/Spotify URL을 입력하세요.',
        'artist_input': '아티스트 또는 가수명을 입력하세요. (선택)',
        'platform_input': '플랫폼명입니다. 비우면 자동 감지합니다. (선택)',
        'memo_input': '곡과 함께 기록할 짧은 메모입니다. (선택)',
        'position_input': '삽입할 순번 숫자입니다. 비우면 맨 뒤에 추가됩니다.',
    }
    def __init__(self, studio_view: "PlaylistStudioView", parent_message: Optional[discord.Message] = None):
        super().__init__()
        self.studio_view = studio_view
        self.parent_message = parent_message or getattr(studio_view, "message", None)
        cur_plat = studio_view.get_current_playlist().get("platform", "YouTube")
        if cur_plat not in ("YouTube", "Spotify", "SoundCloud"):
            cur_plat = "YouTube"

        self.track_input = discord.ui.TextInput(
            placeholder="예: 군청찬가, YOASOBI - 아이돌, 또는 유튜브/스포티파이/사클 링크",
            required=True,
            max_length=200,
        )
        self.artist_input = discord.ui.TextInput(
            placeholder="예: Eve, 25시 나이트 코드에서, IU",
            required=False,
            max_length=80,
        )
        self.platform_input = discord.ui.RadioGroup(
            required=True,
            options=[
                discord.RadioGroupOption(label="▶️ YouTube (유튜브)", value="YouTube", default=(cur_plat == "YouTube")),
                discord.RadioGroupOption(label="🟢 Spotify (스포티파이)", value="Spotify", default=(cur_plat == "Spotify")),
                discord.RadioGroupOption(label="🟠 SoundCloud (사운드클라우드)", value="SoundCloud", default=(cur_plat == "SoundCloud")),
            ],
        )
        self.memo_input = discord.ui.TextInput(
            placeholder="예: 도입부 피아노가 너무 좋은 띵곡!",
            required=False,
            max_length=100,
        )
        self.position_input = discord.ui.TextInput(
            placeholder="한 곡 추가 위치 · 비우면 맨 뒤 · 예: 1 (맨 앞)",
            required=False,
            max_length=3,
        )
        self.add_item(discord.ui.Label(text="곡 제목 또는 스트리밍 링크(URL)", component=self.track_input))
        self.add_item(discord.ui.Label(text="아티스트 / 가수명 (선택)", component=self.artist_input))
        self.add_item(discord.ui.Label(text="플랫폼 선택", component=self.platform_input))
        self.add_item(discord.ui.Label(text="곡 한줄 메모 / 추천 코멘트 (선택)", component=self.memo_input))
        self.add_item(discord.ui.Label(text="한 곡 추가 위치 (선택, 비우면 맨 뒤)", component=self.position_input))

    async def on_submit(self, interaction: discord.Interaction):
        await core.safe_defer(interaction, ephemeral=True)
        position_value = (self.position_input.value or "").strip()

        raw_val = (self.track_input.value or "").strip()
        if "http://" in raw_val or "https://" in raw_val:
            m_u = re.search(r"https?://[^\s<>\"']+", raw_val)
            if m_u:
                raw_val = m_u.group(0)

        owner_id = self.studio_view.owner.id
        owner_name = self.studio_view.owner.display_name
        target_pl_id = self.studio_view.current_pl_id

        # 만약 입력한 값이 단일 곡이 아닌 순수 플레이리스트 링크(YouTube, Spotify, SoundCloud)라면 자동으로 일괄 수록곡 추가
        # (단, watch?v=...&list=... 처럼 영상 ID가 포함된 링크는 사용자가 해당 영상 1곡만 추가하려는 것이므로 단일 곡으로 처리)
        is_pl, _pl_plat = core.is_playlist_url(raw_val, allow_watch_with_list=False)
        if is_pl:
            meta, pl_tracks, err = await core.extract_playlist_from_url(raw_val, max_tracks=100)
            if err or not pl_tracks:
                await interaction.followup.send(f"❌ 플레이리스트 링크 추출 실패: {err or '수록곡 없음'}", ephemeral=True)
                return

            def _do_import_modal(data: dict):
                u_key = str(owner_id)
                profile = core.ensure_user_profile(data, u_key, owner_name)
                try:
                    target_pl, added_cnt, _ = core.import_playlist_into_profile_sync(
                        profile,
                        owner_name,
                        meta,
                        pl_tracks,
                        target_pl_id=target_pl_id
                    )
                except Exception as e:
                    return core.skip_save((False, str(e)))
                return True, (
                    data,
                    len(target_pl["tracks"]),
                    target_pl.get("platform", "YouTube"),
                    target_pl.get("emoji", "🎧"),
                    target_pl.get("name", "플레이리스트"),
                    added_cnt,
                )

            ok, res = await core.async_mutate_data(_do_import_modal)
            if not ok:
                await interaction.followup.send(f"❌ 플레이리스트 추가 실패: {res}", ephemeral=True)
                return

            fresh_data, trk_cnt, t_plat, t_em, t_nm, added_cnt = res
            self.studio_view.data = fresh_data
            self.studio_view.current_page = max(0, (trk_cnt - 1) // self.studio_view.items_per_page)
            if self.parent_message:
                try:
                    await core.edit_v2(self.parent_message, embed=self.studio_view.build_embed(), view=self.studio_view)
                except Exception:
                    pass
            else:
                try:
                    await core.safe_edit_response(interaction, embed=self.studio_view.build_embed(), view=self.studio_view)
                except Exception:
                    pass

            p_meta = core.PLAYLIST_PLATFORMS.get(t_plat, core.PLAYLIST_PLATFORMS["YouTube"])
            await interaction.followup.send(
                f"🔗 {p_meta['emoji']} 감지된 **{meta.get('platform')}** 플레이리스트 링크로부터 "
                f"`{t_em} {t_nm}`에 수록곡 **총 {added_cnt}곡**을 일괄 추가했습니다!",
                ephemeral=True
            )
            return

        if position_value and not position_value.isdigit():
            await interaction.followup.send("❌ 추가 위치는 숫자로 입력해 주세요. (예: `1`)", ephemeral=True)
            return

        cur_pl = self.studio_view.get_current_playlist()
        chosen_plat = _parse_platform_input(self.platform_input.value or cur_pl.get("platform", "YouTube"), cur_pl.get("platform", "YouTube"))

        resolved_track = await core.resolve_playlist_track(
            raw_val,
            artist_hint=self.artist_input.value or "",
            preferred_platform=chosen_plat,
            memo=self.memo_input.value or ""
        )

        def _do_add_single(data: dict):
            u_key = str(owner_id)
            profile = core.ensure_user_profile(data, u_key, owner_name)
            pls = core.ensure_user_playlists(profile, owner_name)
            target_pl = next((p for p in pls if p["id"] == target_pl_id), pls[0])
            tracks = target_pl.setdefault("tracks", [])
            if len(tracks) >= 100:
                return core.skip_save((False, None))
            insert_index = _playlist_track_insert_index(position_value, len(tracks))
            if insert_index is None:
                return core.skip_save((False, ("invalid_position", len(tracks))))
            tracks.insert(insert_index, resolved_track)
            target_pl["updated_at"] = core.get_today_str()
            return True, (
                data,
                len(tracks),
                target_pl.get("emoji", "🎧"),
                target_pl.get("name", "플레이리스트"),
                insert_index + 1,
            )

        ok, res = await core.async_mutate_data(_do_add_single)
        if not ok:
            if isinstance(res, tuple) and res and res[0] == "invalid_position":
                await interaction.followup.send(
                    f"❌ 추가 위치는 `1` ~ `{res[1] + 1}` 사이여야 합니다.",
                    ephemeral=True,
                )
                return
            await interaction.followup.send("❌ 하나의 플레이리스트에는 최대 **100곡**까지만 담을 수 있습니다.", ephemeral=True)
            return

        fresh_data, trk_cnt, t_em, t_nm, position = res
        self.studio_view.data = fresh_data
        self.studio_view.current_page = max(0, (position - 1) // self.studio_view.items_per_page)
        if self.parent_message:
            try:
                await core.edit_v2(self.parent_message, embed=self.studio_view.build_embed(), view=self.studio_view)
            except Exception:
                pass
        else:
            try:
                await core.safe_edit_response(interaction, embed=self.studio_view.build_embed(), view=self.studio_view)
            except Exception:
                pass

        p_meta = core.PLAYLIST_PLATFORMS.get(resolved_track["platform"], core.PLAYLIST_PLATFORMS["YouTube"])
        await interaction.followup.send(
            f"✅ {p_meta['emoji']} **[{resolved_track['title']}]({resolved_track['url']})** — `{resolved_track['artist']}` 곡이 "
            f"**`{t_em} {t_nm}`** 플레이리스트의 `#{position:02d}` 위치에 추가되었습니다!",
            ephemeral=True
        )


class PlaylistImportUrlModal(core.SafeModal, title="🔗 플리 링크로 통째로 가져오기"):
    _modal_intro = '외부 플레이리스트 링크에서 트랙 목록을 한꺼번에 가져옵니다.'
    _modal_field_descriptions = {
        'url_input': 'YouTube/Spotify 등 플레이리스트 URL을 붙여넣으세요.',
        'custom_name': '가져올 플레이리스트 이름입니다. (선택)',
        'mode_input': '새로 만들기·병합 등 가져오기 방식을 입력하세요. (선택)',
    }
    def __init__(self, studio_view: "PlaylistStudioView", parent_message: Optional[discord.Message] = None, default_mode: str = "1"):
        super().__init__()
        self.studio_view = studio_view
        self.parent_message = parent_message or getattr(studio_view, "message", None)
        self.url_input = discord.ui.TextInput(
            placeholder="https://www.youtube.com/playlist?list=... 또는 https://open.spotify.com/playlist/...",
            required=True,
            max_length=300,
        )
        self.custom_name = discord.ui.TextInput(
            placeholder="예: 2026 팝 명곡 모음 (기존 플리에 추가 시 비워두기)",
            required=False,
            max_length=50,
        )
        self.mode_input = discord.ui.RadioGroup(
            required=True,
            options=[
                discord.RadioGroupOption(label="📁 새 플레이리스트로 자동 생성", value="1", default=(default_mode != "2")),
                discord.RadioGroupOption(label="➕ 현재 플레이리스트에 수록곡 추가", value="2", default=(default_mode == "2")),
            ],
        )
        self.add_item(discord.ui.Label(text="유튜브 / 스포티파이 / 사운드클라우드 링크", component=self.url_input))
        self.add_item(discord.ui.Label(text="새 플레이리스트 이름 (선택)", component=self.custom_name))
        self.add_item(discord.ui.Label(text="가져오기 방식", component=self.mode_input))

    async def on_submit(self, interaction: discord.Interaction):
        await core.safe_defer(interaction, ephemeral=True)
        raw_url = (self.url_input.value or "").strip()
        m_u = re.search(r"https?://[^\s<>\"']+", raw_url)
        if m_u:
            raw_url = m_u.group(0)
        is_pl, plat = core.is_playlist_url(raw_url)
        if not is_pl:
            await interaction.followup.send(
                "❌ 입력하신 링크가 유효한 **YouTube, Spotify, SoundCloud** 플레이리스트나 앨범 링크가 아닙니다.\n"
                "• 유튜브: `https://www.youtube.com/playlist?list=...` 또는 `&list=...`\n"
                "• 스포티파이: `https://open.spotify.com/playlist/...` 또는 `.../album/...`\n"
                "• 사운드클라우드: `https://soundcloud.com/.../sets/...`",
                ephemeral=True
            )
            return

        meta, tracks, err = await core.extract_playlist_from_url(raw_url, max_tracks=100)
        if err or not tracks:
            await interaction.followup.send(f"❌ 플레이리스트에서 곡을 추출하지 못했습니다: {err or '수록곡 없음'}", ephemeral=True)
            return

        mode_choice = (self.mode_input.value or "1").strip()
        target_pl_id = self.studio_view.current_pl_id if mode_choice == "2" else None
        custom_n = (self.custom_name.value or "").strip() or None
        owner_id = self.studio_view.owner.id
        owner_name = self.studio_view.owner.display_name

        def _do_url_import(data: dict):
            u_key = str(owner_id)
            profile = core.ensure_user_profile(data, u_key, owner_name)
            try:
                t_pl, cnt, a_msg = core.import_playlist_into_profile_sync(
                    profile,
                    owner_name,
                    meta,
                    tracks,
                    target_pl_id=target_pl_id,
                    custom_name=custom_n
                )
            except Exception as e:
                return core.skip_save((False, str(e)))
            return True, (data, t_pl["id"], t_pl["platform"], copy.deepcopy(t_pl), cnt, a_msg)

        ok, res = await core.async_mutate_data(_do_url_import)
        if not ok:
            await interaction.followup.send(f"❌ 플레이리스트 가져오기 실패: {res}", ephemeral=True)
            return

        fresh_data, pl_id, _pl_plat, target_pl, count, action_msg = res
        self.studio_view.data = fresh_data
        self.studio_view.current_pl_id = pl_id
        self.studio_view.current_page = 0

        if self.parent_message:
            try:
                await core.edit_v2(self.parent_message, embed=self.studio_view.build_embed(), view=self.studio_view)
            except Exception:
                pass
        else:
            try:
                await core.safe_edit_response(interaction, embed=self.studio_view.build_embed(), view=self.studio_view)
            except Exception:
                pass

        p_meta = core.PLAYLIST_PLATFORMS.get(target_pl["platform"], core.PLAYLIST_PLATFORMS["YouTube"])
        await interaction.followup.send(
            f"🎉 {p_meta['emoji']} {action_msg}\n"
            f"• 플랫폼: **{meta.get('platform')}**\n"
            f"• 원본 총 곡 수: **`{meta.get('total_count', count)}곡`** 중 **`{count}곡`** 등록 완료!\n"
            f"하단의 **`[🔊 음성채널 순차 자동재생]`** 버튼을 눌러 바로 감상하실 수 있습니다 ✨",
            ephemeral=True
        )



class PulseBeepAudioSource(discord.AudioSource):
    """
    디스코드의 잡음 제거(Krisp / WebRTC Noise Suppression) 필터를 완벽히 통과하도록
    880Hz 고주파 비프음을 펄스 형태(0.36초 비프 + 0.14초 무음, 5초간 10회 반복)로
    메모리에서 즉시 생성하여 송출하는 무결점 자가진단 오디오 소스
    """
    def __init__(self, duration_sec: float = 5.0, freq: float = 880.0):
        import math, struct
        self.sample_rate = 48000
        self.channels = 2
        self.samples_per_frame = 960  # 20ms = 960 samples
        self.total_frames = int(duration_sec * 50)  # 5초 = 250 frames
        self.current_frame = 0

        frames_pcm = bytearray()
        phase = 0.0
        phase_increment = (2.0 * math.pi * freq) / self.sample_rate

        # 25프레임(0.5초) 주기: 18프레임(0.36초) 비프 발청 + 7프레임(0.14초) 무음
        # 지속음이 아닌 리드미컬한 펄스로 Discord Krisp 노이즈 게이트가 음소거하지 못하도록 방지
        for f in range(self.total_frames):
            is_active = (f % 25) < 18
            for _ in range(self.samples_per_frame):
                if is_active:
                    val = int(24000 * math.sin(phase))  # 충분히 크고 선명한 음량 (~75%)
                    sample = struct.pack("<h", val)
                    frames_pcm.extend(sample * 2)  # stereo
                    phase += phase_increment
                    if phase > 2.0 * math.pi:
                        phase -= 2.0 * math.pi
                else:
                    frames_pcm.extend(b"\x00\x00\x00\x00")  # stereo silence

        self.full_bytes = bytes(frames_pcm)
        self.frame_size = self.samples_per_frame * 4  # 3840 bytes

    def read(self) -> bytes:
        if self.current_frame >= self.total_frames:
            return b""
        start = self.current_frame * self.frame_size
        end = start + self.frame_size
        self.current_frame += 1
        return self.full_bytes[start:end]

    def is_opus(self) -> bool:
        return False


class SineWaveAudioSource(discord.AudioSource):
    """FFmpeg 없이 순수 파이썬으로 880Hz 테스트 사운드를 생성하는 무의존성 오디오 소스"""
    def __init__(self, duration_sec: float = 5.0, freq: float = 880.0):
        import math, struct
        self.sample_rate = 48000
        self.channels = 2
        self.samples_per_frame = 960  # 20ms = 960 samples
        self.total_frames = int(duration_sec * 50)
        self.current_frame = 0

        frames_pcm = bytearray()
        phase = 0.0
        phase_increment = (2.0 * math.pi * freq) / self.sample_rate
        for _ in range(self.total_frames):
            for _ in range(self.samples_per_frame):
                val = int(24000 * math.sin(phase))  # 충분히 선명하게 들리는 음량 (~75%)
                sample = struct.pack("<h", val)
                frames_pcm.extend(sample * 2)  # stereo
                phase += phase_increment
                if phase > 2.0 * math.pi:
                    phase -= 2.0 * math.pi

        self.full_bytes = bytes(frames_pcm)
        self.frame_size = self.samples_per_frame * 4  # 3840 bytes

    def read(self) -> bytes:
        if self.current_frame >= self.total_frames:
            return b""
        start = self.current_frame * self.frame_size
        end = start + self.frame_size
        self.current_frame += 1
        return self.full_bytes[start:end]

    def is_opus(self) -> bool:
        return False


def get_test_beep_source() -> tuple[discord.AudioSource, str]:
    """
    3중 안전망으로 구성된 최강의 오디오 테스트 소스 생성기:
    1순위: 사전에 고품질 48kHz Opus로 렌더링된 assets/audio/test_beep.opus (FFmpegOpusAudio)
           -> C 라이브러리 libopus.so 런타임 인코딩 오류 제로, WebRTC 완벽 호환
    2순위: 사전에 고품질 48kHz WAV로 렌더링된 assets/audio/test_beep.wav (FFmpegPCMAudio)
    3순위: 순수 파이썬 메모리 펄스 비프음 PulseBeepAudioSource (무의존성 폴백)
    """
    base_dir = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    opus_path = os.path.join(base_dir, "assets", "audio", "test_beep.opus")
    wav_path = os.path.join(base_dir, "assets", "audio", "test_beep.wav")
    ffmpeg_exe = core.get_ffmpeg_executable()

    if os.path.exists(wav_path):
        try:
            return discord.FFmpegPCMAudio(wav_path, executable=ffmpeg_exe), "FFmpegPCMAudio (고음량 48kHz 팡파르 화음)"
        except Exception:
            pass

    if os.path.exists(opus_path):
        try:
            return discord.FFmpegOpusAudio(opus_path, executable=ffmpeg_exe), "FFmpegOpusAudio (네이티브 Opus 스트림)"
        except Exception:
            pass

    return PulseBeepAudioSource(duration_sec=5.0, freq=880.0), "PulseBeepAudioSource (순수 파이썬 메모리 펄스)"


def _format_duration_mmss(sec: int) -> str:
    if not sec or sec <= 0:
        return "실시간 스트림"
    m, s = divmod(int(sec), 60)
    h, m = divmod(m, 60)
    if h > 0:
        return f"{h:d}:{m:02d}:{s:02d}"
    return f"{m:02d}:{s:02d}"



# ==========================================
# 🛡️ 고음질 무지연 사전 버퍼링 오디오 소스 (네트워크 끊김·속도 튐·이상 소음 원천 방지)
VOICE_AUDIO_FILTERS: dict[str, dict[str, str]] = {
    "off": {"label": "원음", "short": "원음", "emoji": "🎵", "desc": "원본 음질 그대로 재생", "ffmpeg": ""},
    "bass": {"label": "베이스", "short": "베이스", "emoji": "🔊", "desc": "저음(Bass) 강조", "ffmpeg": "bass=g=6:f=110:w=0.6"},
    "nightcore": {"label": "나이트코어", "short": "나이트", "emoji": "✨", "desc": "고음 + 경쾌한 템포", "ffmpeg": "asetrate=48000*1.2,aresample=48000"},
    "lofi": {"label": "로파이", "short": "로파이", "emoji": "🌙", "desc": "포근한 감성 로파이 필터", "ffmpeg": "asetrate=48000*0.88,aresample=48000,lowpass=f=4800"},
    "vocal": {"label": "보컬강조", "short": "보컬", "emoji": "🎤", "desc": "보컬 대역 선명하게 강조", "ffmpeg": "equalizer=f=300:t=h:w=200:g=-3,equalizer=f=3000:t=h:w=1500:g=4"},
    "soft": {"label": "부드럽게", "short": "소프트", "emoji": "☁️", "desc": "볼륨 균일화 + 부드러운 음색", "ffmpeg": "lowpass=f=6000,dynaudnorm"},
}
VOICE_AUDIO_FILTER_ORDER: tuple[str, ...] = ("off", "bass", "nightcore", "lofi", "vocal", "soft")


_FFMPEG_ALLOWED_HEADER_NAMES: frozenset[str] = frozenset(
    {"referer", "origin", "accept", "accept-language", "cookie"}
)


def _build_ffmpeg_audio_options(
    speed: float = 1.0,
    audio_filter: str = "off",
    seek_sec: int = 0,
    user_agent: Optional[str] = None,
    *,
    http_headers: Optional[dict] = None,
    http_proxy: Optional[str] = None,
    protocol: str = "",
) -> tuple[str, str]:
    """배속·음향 프리셋·탐색 시점(seek)·헤더·프록시를 안전하게 조합한 FFmpeg 옵션을 생성합니다."""
    is_hls = "m3u8" in str(protocol or "").lower()
    if is_hls:
        before_parts = ["-reconnect 1", "-reconnect_on_network_error 1", "-reconnect_delay_max 5", "-nostdin"]
    else:
        before_parts = [
            "-reconnect 1",
            "-reconnect_streamed 1",
            "-reconnect_on_network_error 1",
            "-reconnect_delay_max 5",
            "-nostdin",
        ]
    if user_agent:
        safe_ua = str(user_agent).replace("\r", "").replace("\n", "").replace("\x00", "").strip()
        if safe_ua:
            before_parts.append(f"-user_agent {shlex.quote(safe_ua)}")
    if isinstance(http_headers, dict) and http_headers:
        header_lines: list[str] = []
        for raw_k, raw_v in http_headers.items():
            clean_k = str(raw_k or "").replace("\r", "").replace("\n", "").replace("\x00", "").strip()
            if clean_k.lower() not in _FFMPEG_ALLOWED_HEADER_NAMES:
                continue
            clean_v = str(raw_v or "").replace("\r", "").replace("\n", "").replace("\x00", "").strip()
            if not clean_v:
                continue
            header_lines.append(f"{clean_k}: {clean_v}\r\n")
        if header_lines:
            before_parts.append(f"-headers {shlex.quote(''.join(header_lines))}")
    if http_proxy:
        safe_proxy = str(http_proxy).replace("\r", "").replace("\n", "").replace("\x00", "").strip()
        if safe_proxy.lower().startswith(("http://", "https://")):
            before_parts.append(f"-http_proxy {shlex.quote(safe_proxy)}")
    clean_seek = max(0, int(seek_sec or 0))
    if clean_seek > 0:
        before_parts.append(f"-ss {clean_seek}")
    before_opts = " ".join(before_parts)

    clean_speed = round(max(0.5, min(2.0, float(speed or 1.0))), 2)
    f_key = audio_filter if audio_filter in VOICE_AUDIO_FILTERS else "off"
    preset_filter = VOICE_AUDIO_FILTERS[f_key]["ffmpeg"]

    filter_chain: list[str] = []
    if abs(clean_speed - 1.0) > 0.01 or preset_filter:
        filter_chain.append("asetpts=PTS-STARTPTS")
    if preset_filter:
        filter_chain.append(preset_filter)
    if abs(clean_speed - 1.0) > 0.01:
        filter_chain.append(f"atempo={clean_speed}")

    if filter_chain:
        out_opts = f'-vn -filter:a "{",".join(filter_chain)}"'
    else:
        out_opts = "-vn"
    return before_opts, out_opts


def _read_and_close_stderr_file(stderr_file) -> str:
    """FFmpeg stderr 임시 파일을 안전하게 읽고 닫습니다."""
    if stderr_file is None:
        return ""
    text = ""
    try:
        if not getattr(stderr_file, "closed", False):
            try:
                stderr_file.flush()
            except Exception:
                pass
            stderr_file.seek(0)
            raw = stderr_file.read(8192)
            if isinstance(raw, (bytes, bytearray)):
                text = raw.decode("utf-8", errors="replace").strip()
            else:
                text = str(raw or "").strip()
    except Exception:
        text = ""
    finally:
        try:
            if not getattr(stderr_file, "closed", False):
                stderr_file.close()
        except Exception:
            pass
    return text


def _summarize_ffmpeg_playback_error(play_error: Optional[Exception], stderr_text: str = "") -> tuple[bool, str, bool]:
    """FFmpeg 오류 및 stderr를 분석해 (복구가능여부, 사용자친화사유, 차단/403여부)를 반환합니다."""
    combined_raw = f"{play_error or ''}\n{stderr_text or ''}".strip()
    redacted = core.redact_secrets(combined_raw)
    cleaned = re.sub(r"https?://\S+", "<stream_url>", redacted).strip()
    low = cleaned.lower()

    if "403 forbidden" in low or "http error 403" in low:
        return True, "HTTP 403 Forbidden — 원격 스트림 접근 거부(클라이언트/IP 차단 또는 서명 만료)", True
    if "404 not found" in low or "http error 404" in low or "410 gone" in low or "http error 410" in low:
        return True, "HTTP 404/410 — 오디오 스트림 주소 만료", False
    if "429" in low or "too many requests" in low:
        return True, "HTTP 429 — 일시적 요청 제한", True
    if any(tok in low for tok in ("5xx", "http error 500", "http error 502", "http error 503", "http error 504")):
        return True, "HTTP 5xx — 원격 오디오 서버 일시 오류", False
    if "code 183" in low or "failed to open segment" in low:
        return True, "HLS 세그먼트 스트림 수신 오류 (code 183)", False
    if "code 8" in low or "4xx client error" in low:
        return True, "HTTP 스트림 오류 (FFmpeg code 8) — 링크 만료 또는 403 접근 거부", True
    if any(tok in low for tok in ("timed out", "connection reset", "broken pipe", "i/o error", "end of file")):
        return True, "네트워크 연결 일시 끊김", False

    lines = [ln.strip() for ln in cleaned.splitlines() if ln.strip() and ln.strip() != "<no stderr>"]
    tail = " | ".join(lines[-2:]) if lines else ""
    return bool(play_error), (tail[:220] or "알 수 없는 스트리밍 오류"), False


_FATAL_FFMPEG_STDERR_MARKERS: tuple[str, ...] = (
    "403 forbidden",
    "http error 4",
    "http error 5",
    "error opening input",
    "server returned",
    "failed to open segment",
    "invalid data found",
    "could not find codec",
    "connection refused",
    "code 8",
    "code 183",
)


def _has_fatal_ffmpeg_stderr(stderr_text: str) -> bool:
    """FFmpeg stderr 출력에 치명적 스트림/HTTP/코덱 오류가 포함되었는지 판별합니다."""
    if not stderr_text:
        return False
    low = str(stderr_text).lower()
    return any(tok in low for tok in _FATAL_FFMPEG_STDERR_MARKERS)


LIVE_PANEL_REFRESH_INTERVAL_SEC: float = 5.0
LIVE_PANEL_IDLE_247_INTERVAL_SEC: float = 20.0
LIVE_PANEL_MIN_GAP_SEC: float = 3.5


def _build_progress_bar(
    elapsed_sec: int,
    duration_sec: int,
    *,
    is_paused: bool = False,
    is_live: bool = False,
    is_playing: bool = True,
    width: int = 12,
) -> str:
    """현재 재생 진행률을 시각적 프로그레스 바로 렌더링합니다."""
    if not is_playing and not is_paused:
        return "⏹️ `재생 대기 중` · `재연결 버튼을 눌러 다시 시도해 주세요`"
    icon = "⏸️" if is_paused else "▶️"
    el = max(0, int(elapsed_sec or 0))
    dur = max(0, int(duration_sec or 0))
    if dur <= 0:
        if is_live:
            return f"{icon} `{_format_duration_mmss(el)}` · `🔴 실시간 스트림`"
        return f"{icon} `{_format_duration_mmss(el)}` · `🎵 재생 중`"
    clamped = min(el, dur)
    ratio = clamped / dur
    pos = min(width - 1, max(0, int(round(ratio * (width - 1)))))
    bar = "━" * pos + "●" + "─" * (width - 1 - pos)
    pct = int(round(ratio * 100))
    return f"{icon} `{_format_duration_mmss(clamped)}` `{bar}` `{_format_duration_mmss(dur)}` (`{pct}%`)"


# ==========================================
class JitterFreeAudioBuffer(discord.AudioSource):
    """
    네트워크 지터 및 FFmpeg I/O 지연을 완벽하게 흡수하는 무지연 인메모리 사전 버퍼링 오디오 소스.
    - 백그라운드 스레드가 FFmpeg 출력을 약 5초(250 프레임) 분량 선독(Pre-fetch)하여 큐에 유지합니다.
    - 재생 시작 전 최대 0.35초간 쿠션 버퍼를 사전 확보한 후 음성 패킷을 공급하므로,
      Discord AudioPlayer 스레드가 20ms마다 프레임을 요구할 때 메모리에서 즉시 반환됩니다.
    - 네트워크 일시 지연 시에도 패킷 버스트(순간 과속 재생) 및 패킷 결핍(뚝뚝 끊김/로봇 소음)을 원천 방지합니다.
    """
    def __init__(self, original: discord.AudioSource, prefetch_frames: int = 25, max_frames: int = 250):
        self.original = original
        self.queue: queue.Queue[bytes] = queue.Queue(maxsize=max_frames)
        self._stopped = threading.Event()
        self._eof = threading.Event()
        self._ready = threading.Event()
        self.prefetch_frames = prefetch_frames
        self._empty_reads = 0
        self._first_read_done = False
        self.frames_read: int = 0
        self._process_returncode: Optional[int] = None

        self._thread = threading.Thread(target=self._worker, daemon=True, name="NorosiAudioBufferWorker")
        self._thread.start()

    def _worker(self):
        while not self._stopped.is_set():
            try:
                chunk = self.original.read()
                if not chunk:
                    if not self._stopped.is_set():
                        proc = getattr(self.original, "_process", None)
                        if proc is not None and callable(getattr(proc, "poll", None)):
                            try:
                                if proc.poll() is None and callable(getattr(proc, "wait", None)):
                                    proc.wait(timeout=0.25)
                            except Exception:
                                pass
                            try:
                                self._process_returncode = proc.poll()
                            except Exception:
                                pass
                        check_fn = getattr(self.original, "_check_process_returncode", None)
                        if callable(check_fn):
                            try:
                                check_fn()
                            except Exception:
                                pass
                    self._eof.set()
                    self._ready.set()
                    break
                self.frames_read += 1
                while not self._stopped.is_set():
                    try:
                        self.queue.put(chunk, timeout=0.1)
                        if self.queue.qsize() >= self.prefetch_frames:
                            self._ready.set()
                        break
                    except queue.Full:
                        continue
            except Exception:
                self._eof.set()
                self._ready.set()
                break

    def read(self) -> bytes:
        if self._stopped.is_set():
            return b""
        if not self._first_read_done:
            self._first_read_done = True
            self._ready.wait(timeout=0.35)
            if self._stopped.is_set():
                return b""
        try:
            chunk = self.queue.get(timeout=0.2)
            if self._stopped.is_set() or not chunk:
                return b""
            self._empty_reads = 0
            return chunk
        except queue.Empty:
            if self._stopped.is_set() or self._eof.is_set():
                return b""
            self._empty_reads += 1
            max_empty = 35 if self.frames_read == 0 else 150
            if self._empty_reads >= max_empty:
                return b""
            # 극심한 네트워크 순단 발생 시 오디오 플레이어 조기 종료를 막기 위한 20ms 무음 쿠션
            return b"\x00" * 3840

    @property
    def _current_error(self):
        return getattr(self.original, "_current_error", None)

    def is_opus(self) -> bool:
        return getattr(self.original, "is_opus", lambda: False)()

    def cleanup(self):
        self._stopped.set()
        self._eof.set()
        self._ready.set()
        while not self.queue.empty():
            try:
                self.queue.get_nowait()
            except Exception:
                break
        try:
            self.queue.put_nowait(b"")
        except Exception:
            pass
        try:
            self.original.cleanup()
        except Exception:
            pass


# ==========================================
# 🔊 음성채널 플레이리스트 순차 자동재생 엔진 (GuildVoicePlaylistPlayer)
# ==========================================
_VOICE_PLAYERS: dict[int, "GuildVoicePlaylistPlayer"] = {}


def get_voice_player(bot: commands.Bot, guild: discord.Guild) -> "GuildVoicePlaylistPlayer":
    gid = guild.id
    if gid not in _VOICE_PLAYERS:
        _VOICE_PLAYERS[gid] = GuildVoicePlaylistPlayer(bot, guild)
    else:
        _VOICE_PLAYERS[gid].bot = bot
        _VOICE_PLAYERS[gid].guild = guild
    return _VOICE_PLAYERS[gid]


def cleanup_guild_voice_player(guild_id: int) -> None:
    """서버 퇴장 시 메모리에 남아 있는 GuildVoicePlaylistPlayer 인스턴스를 정리합니다."""
    player = _VOICE_PLAYERS.pop(int(guild_id), None)
    if player is not None:
        player._stop_requested = True
        player.stay_247 = False
        for task_attr in ("_sleep_task", "_prefetch_task", "_live_panel_task"):
            t_obj = getattr(player, task_attr, None)
            if t_obj is not None and not t_obj.done():
                try:
                    t_obj.cancel()
                except Exception:
                    pass


class GuildVoicePlaylistPlayer:
    """
    서버(Guild)별 음성채널 플레이리스트 자동재생 상태 및 FFmpeg 스트리밍 컨트롤러.
    - 플레이리스트의 1번 곡부터 마지막 곡까지 순번대로 자동 실행(Auto-Next)합니다.
    - 편의성 설정: 반복 모드(전체 반복 / 1곡 반복 / 반복 끔), 볼륨 조절(10%~200%), 셔플, 특정 트랙 점프,
      곡 변경 시 자동 알림 토글, 무인 음성채널 자동 퇴장 및 취침 예약 타이머(Sleep Timer)를 지원합니다.
    """
    def __init__(self, bot: commands.Bot, guild: discord.Guild):
        self.bot = bot
        self.guild = guild
        self.voice_client: Optional[discord.VoiceClient] = None
        self.text_channel: Optional[discord.abc.Messageable] = None
        self._control_message: Optional[discord.Message] = None

        self.playlist_owner_id: int = 0
        self.playlist_owner_name: str = ""
        self.playlist_id: str = "pl_default"
        self.playlist_name: str = "나만의 대표 플레이리스트"
        self.playlist_emoji: str = "🎧"
        self.playlist_platform: str = "YouTube"

        self.tracks: list[dict] = []
        self.current_index: int = 0
        self.current_stream_meta: Optional[dict] = None
        self.track_started_at: float = 0.0
        self._track_seek_offset: float = 0.0
        self._paused_at: float = 0.0
        self._paused_accumulated: float = 0.0

        # 편의성 설정 상태
        self.loop_mode: str = "all"  # "all"(플리 전체 순환) | "one"(현재 곡 반복) | "off"(1회 완주 후 종료)
        self.volume: float = 0.20    # 기본 음량 20% (0.20)
        self.auto_announce: bool = True  # 다음 곡 자동 전환 시 대시보드 실시간 갱신
        self.deaf_mode: bool = True  # 기본값: 헤드셋 끄기 (청각 차단 On / deafen)
        self.playback_speed: float = 1.0  # 기본값: 1.0배속 (0.5x ~ 2.0x 지원)
        self.audio_filter: str = "off"  # 음향 프리셋 (off / bass / nightcore / lofi / vocal / soft)
        self.stay_247: bool = False  # 24/7 상주 모드 (봇 주인 전용 ON/OFF · 무인 유지 · 재시작 자동복구)
        self.is_playing_flag: bool = False
        self.is_paused_flag: bool = False
        self._stop_requested: bool = False
        self._skip_lock = asyncio.Lock()
        self._restore_lock = asyncio.Lock()
        self._persist_247_lock = asyncio.Lock()
        self._panel_refresh_lock = asyncio.Lock()
        self._persist_247_seq: int = 0
        self._play_generation: int = 0
        self._sleep_task: Optional[asyncio.Task] = None
        self._prefetch_task: Optional[asyncio.Task] = None
        self._live_panel_task: Optional[asyncio.Task] = None
        self.live_panel_enabled: bool = True
        self._last_panel_edit_at: float = 0.0
        self._live_panel_error_streak: int = 0
        self.sleep_until_ts: Optional[float] = None
        self._last_voice_channel_id: Optional[int] = None
        self._last_text_channel_id: Optional[int] = None
        self._last_control_message_id: Optional[int] = None
        self._last_play_attempt_at: float = 0.0
        self._last_error_notify_at: float = 0.0
        self._reconnect_failures: int = 0
        self._next_retry_at: float = 0.0
        self._cache_retry_track_idx: int = -1
        self._track_recovery_idx: int = -1
        self._track_recovery_attempts: int = 0
        self._track_failed_yt_clients: set[str] = set()
        self._consecutive_playback_errors: int = 0
        self._last_playback_error: str = ""

        # 서버에 저장된 24/7 설정이 있으면 초기 상태 동기화
        try:
            saved_247 = core.get_voice_247_config(guild.id) if guild else None
            if isinstance(saved_247, dict) and saved_247.get("enabled"):
                self.stay_247 = True
                if saved_247.get("voice_channel_id"):
                    self._last_voice_channel_id = int(saved_247["voice_channel_id"])
                if saved_247.get("text_channel_id"):
                    self._last_text_channel_id = int(saved_247["text_channel_id"])
                if saved_247.get("control_message_id"):
                    self._last_control_message_id = int(saved_247["control_message_id"])
        except Exception:
            pass

    @property
    def control_message(self) -> Optional[discord.Message]:
        return self._control_message

    @control_message.setter
    def control_message(self, msg: Optional[discord.Message]) -> None:
        self._control_message = msg
        if msg is not None:
            msg_id = getattr(msg, "id", None)
            if msg_id:
                try:
                    self._last_control_message_id = int(msg_id)
                except (ValueError, TypeError):
                    pass
            self._last_panel_edit_at = time.monotonic()
            self._live_panel_error_streak = 0
            if self.is_playing_flag and not self._stop_requested:
                self._ensure_live_panel_task()
        else:
            self._cancel_live_panel_task()

    @property
    def current_track(self) -> Optional[dict]:
        if 0 <= self.current_index < len(self.tracks):
            return self.tracks[self.current_index]
        return None

    def get_current_track(self) -> Optional[dict]:
        return self.current_track

    def _compact_tracks_snapshot(self) -> list[dict]:
        """24/7 자동 복구용으로 현재 재생 중이던 플레이리스트 트랙 스냅샷을 경량 직렬화합니다."""
        compact: list[dict] = []
        for raw in self.tracks[:100]:
            if not isinstance(raw, dict):
                continue
            norm = core.normalize_playlist_track(raw)
            compact.append({
                "title": norm.get("title", "제목 없음"),
                "artist": norm.get("artist", "아티스트 미지정"),
                "url": norm.get("url", ""),
                "platform": norm.get("platform", "YouTube"),
                "image": norm.get("image", ""),
            })
        return compact

    def _build_247_snapshot(self) -> dict:
        vc = self.guild.voice_client if self.guild else None
        vc_id = getattr(getattr(vc, "channel", None), "id", None) or self._last_voice_channel_id
        tc_id = getattr(self.text_channel, "id", None) or self._last_text_channel_id
        cm_id = getattr(self.control_message, "id", None) or self._last_control_message_id
        if vc_id:
            self._last_voice_channel_id = int(vc_id)
        if tc_id:
            self._last_text_channel_id = int(tc_id)
        if cm_id:
            self._last_control_message_id = int(cm_id)
        return {
            "enabled": True,
            "voice_channel_id": int(vc_id) if vc_id else None,
            "text_channel_id": int(tc_id) if tc_id else None,
            "control_message_id": int(cm_id) if cm_id else None,
            "playlist_owner_id": int(self.playlist_owner_id or 0),
            "playlist_owner_name": str(self.playlist_owner_name or ""),
            "playlist_id": str(self.playlist_id or "pl_default"),
            "playlist_name": str(self.playlist_name or "플레이리스트"),
            "playlist_emoji": str(self.playlist_emoji or "🎧"),
            "playlist_platform": str(self.playlist_platform or "YouTube"),
            "tracks": self._compact_tracks_snapshot(),
            "current_index": int(self.current_index or 0),
            "loop_mode": self.loop_mode if self.loop_mode in ("all", "one") else "all",
            "volume": round(float(self.volume or 0.20), 2),
            "deaf_mode": bool(self.deaf_mode),
            "playback_speed": round(float(self.playback_speed or 1.0), 2),
            "audio_filter": self.audio_filter if self.audio_filter in VOICE_AUDIO_FILTERS else "off",
        }

    def _schedule_persist_247(self) -> None:
        """24/7 상주 모드가 활성 상태일 때 현재 재생 중인 플리·곡 순번·설정을 순서 보장하며 비동기로 저장합니다."""
        if not self.stay_247 or not self.guild:
            return
        snap = self._build_247_snapshot()
        if not snap.get("voice_channel_id") or not snap.get("tracks"):
            return
        gid = self.guild.id
        self._persist_247_seq += 1
        my_seq = self._persist_247_seq

        async def _save_job():
            async with self._persist_247_lock:
                if not self.stay_247 or my_seq != self._persist_247_seq:
                    return
                try:
                    await asyncio.to_thread(core.set_voice_247_config, gid, snap)
                except Exception as e:
                    print(f"⚠️ [24/7 저장 예외] guild={gid}: {e}", flush=True)

        if core.spawn_background_task(_save_job(), name=f"music_247_save:{gid}") is None:
            try:
                core.set_voice_247_config(gid, snap)
            except Exception:
                pass

    async def _clear_247_persisted(self) -> None:
        """진행 중인 비동기 저장이 있더라도 최종적으로 24/7 설정이 확실히 제거되도록 직렬화해 해제합니다."""
        self.stay_247 = False
        self._persist_247_seq += 1
        if not self.guild:
            return
        gid = self.guild.id
        async with self._persist_247_lock:
            if self.stay_247:
                return
            try:
                await asyncio.to_thread(core.clear_voice_247_config, gid)
            except Exception as e:
                print(f"⚠️ [24/7 해제 예외] guild={gid}: {e}", flush=True)

    async def set_stay_247(self, enabled: bool) -> tuple[bool, str]:
        """24/7 상주 모드를 켜거나 끕니다 (봇 주인 전용 호출)."""
        if enabled:
            vc = self.guild.voice_client if self.guild else None
            vc_ch = getattr(vc, "channel", None) if (vc and vc.is_connected()) else None
            if not vc_ch:
                return False, "❌ 먼저 음성채널에서 플레이리스트를 재생 중인 상태에서 24/7 모드를 켜 주세요."
            if not self.tracks:
                return False, "❌ 현재 재생 중인 플레이리스트가 없어 24/7 모드를 켤 수 없습니다."
            self.set_sleep_timer(0)
            if self.loop_mode == "off":
                self.loop_mode = "all"
            self.stay_247 = True
            self._last_voice_channel_id = int(vc_ch.id)
            self._persist_247_seq += 1
            my_seq = self._persist_247_seq
            snap = self._build_247_snapshot()
            async with self._persist_247_lock:
                if self.stay_247 and my_seq == self._persist_247_seq:
                    await asyncio.to_thread(core.set_voice_247_config, self.guild.id, snap)
            return (
                True,
                f"📻 **24/7 상주 모드 ON!** (**{vc_ch.name}** · `{self.playlist_emoji} {self.playlist_name}`)\n"
                "• 음성채널에 사람이 모두 나가도 퇴장하지 않고 무한 순환 재생을 유지합니다.\n"
                "• 봇이 재시작/업데이트되어도 원래 재생 중이던 플레이리스트와 순번으로 자동 재입장·이어재생됩니다.",
            )

        await self._clear_247_persisted()
        return (
            True,
            "📴 **24/7 상주 모드 OFF** — 일반 모드로 전환되었습니다. (채널이 비면 5초 후 자동 퇴장되며 재시작 시 자동 재입장하지 않습니다)",
        )

    def set_sleep_timer(self, minutes: int):
        if self._sleep_task and not self._sleep_task.done():
            self._sleep_task.cancel()
        if minutes <= 0:
            self.sleep_until_ts = None
            self._sleep_task = None
            return
        if self.stay_247:
            self.stay_247 = False
            self._persist_247_seq += 1
            gid = self.guild.id if self.guild else 0
            if core.spawn_background_task(self._clear_247_persisted(), name=f"music_247_clear:{gid}") is None and gid:
                try:
                    core.clear_voice_247_config(gid)
                except Exception:
                    pass
        self.sleep_until_ts = time.time() + (minutes * 60)

        async def _timer_job():
            try:
                await asyncio.sleep(minutes * 60)
                ch = self.text_channel
                await self.stop_and_disconnect()
                if ch:
                    try:
                        await core.send_v2(ch, content=f"🌙 **취침 예약 타이머(`{minutes}분`)** 가 완료되어 음성채널 자동재생을 마치고 퇴장했습니다.")
                    except Exception:
                        pass
            except asyncio.CancelledError:
                pass

        self._sleep_task = core.spawn_background_task(_timer_job(), name=f"music_sleep:{self.guild.id}")

    async def set_deafen(self, enable: bool) -> bool:
        """봇의 헤드셋 끄기(청각 차단 / deafen) 상태를 변경합니다."""
        self.deaf_mode = enable
        vc = self.guild.voice_client
        if vc and vc.is_connected():
            try:
                cur_ch = vc.channel
                await self.guild.change_voice_state(channel=cur_ch, self_mute=False, self_deaf=enable)
                self._schedule_persist_247()
                return True
            except Exception as e:
                print(f"⚠️ 헤드셋 상태 변경 예외: {e}", flush=True)
                return False
        self._schedule_persist_247()
        return True

    async def toggle_deafen(self) -> bool:
        """봇의 헤드셋 끄기(청각 차단) 상태를 반전 토글하고 새 상태(True: 끔/차단, False: 켬/해제)를 반환합니다."""
        new_state = not self.deaf_mode
        await self.set_deafen(new_state)
        return new_state

    def get_effective_speed(self) -> float:
        """배속 및 음향 프리셋(나이트코어·로파이)을 반영한 실제 체감 재생 배속을 반환합니다."""
        eff_speed = max(0.5, min(2.0, float(getattr(self, "playback_speed", 1.0) or 1.0)))
        if self.audio_filter == "nightcore":
            eff_speed *= 1.2
        elif self.audio_filter == "lofi":
            eff_speed *= 0.88
        return eff_speed

    def get_elapsed_seconds(self) -> int:
        """현재 곡의 경과 재생 시간(초)을 일시정지·배속·탐색 오프셋을 반영해 계산합니다."""
        if not self.is_playing_flag or self.track_started_at <= 0:
            return 0
        now_ts = self._paused_at if (self.is_paused_flag and self._paused_at > 0) else time.time()
        raw_wall = max(0.0, (now_ts - self.track_started_at) - self._paused_accumulated)
        eff_speed = self.get_effective_speed()
        elapsed = int(self._track_seek_offset + (raw_wall * eff_speed))
        dur = int((self.current_stream_meta or {}).get("duration") or (self.current_track or {}).get("duration") or 0)
        if dur > 0:
            return max(0, min(elapsed, dur))
        return max(0, elapsed)

    def get_remaining_wall_seconds(self) -> Optional[int]:
        """현재 곡이 끝나기까지 남은 실제 시간(초)을 반환합니다 (배속·EQ 반영)."""
        if not self.is_playing_flag or self.is_paused_flag:
            return None
        dur = int((self.current_stream_meta or {}).get("duration") or (self.current_track or {}).get("duration") or 0)
        if dur <= 0:
            return None
        elapsed = self.get_elapsed_seconds()
        rem_track = max(0, dur - elapsed)
        eff_speed = self.get_effective_speed()
        return max(1, int(round(rem_track / eff_speed))) if rem_track > 0 else 0

    def _peek_next_index(self) -> Optional[int]:
        """자동재생 기준 다음에 재생될 트랙 인덱스를 반환합니다."""
        total = len(self.tracks)
        if total <= 0:
            return None
        if self.loop_mode == "one":
            return self.current_index if 0 <= self.current_index < total else None
        if self.current_index + 1 < total:
            return self.current_index + 1
        if self.loop_mode == "all" or self.stay_247:
            return 0
        return None

    def _cancel_prefetch(self) -> None:
        task = self._prefetch_task
        self._prefetch_task = None
        if task is not None and not task.done():
            try:
                task.cancel()
            except Exception:
                pass

    def _cancel_live_panel_task(self) -> None:
        task = self._live_panel_task
        self._live_panel_task = None
        if task is not None and not task.done():
            try:
                task.cancel()
            except Exception:
                pass

    def _get_live_panel_interval(self) -> float:
        """음성채널 청취자 유무 및 일시 오류 여부에 따라 안전한 실시간 리모컨 갱신 주기를 계산합니다."""
        base = LIVE_PANEL_REFRESH_INTERVAL_SEC
        if self.stay_247 and self.guild:
            vc = getattr(self.guild, "voice_client", None)
            vc_ch = getattr(vc, "channel", None) if vc else None
            members = getattr(vc_ch, "members", None)
            if isinstance(members, (list, tuple)) and not any(not getattr(m, "bot", False) for m in members):
                base = LIVE_PANEL_IDLE_247_INTERVAL_SEC
        if self._live_panel_error_streak > 0:
            return min(30.0, base * (2 ** min(self._live_panel_error_streak, 3)))
        return base

    def _ensure_live_panel_task(self) -> None:
        """자동재생 리모컨의 실시간 진행 바 갱신 백그라운드 태스크를 중복 없이 시작합니다."""
        if (
            not self.live_panel_enabled
            or not self.auto_announce
            or self._control_message is None
            or not self.is_playing_flag
            or self._stop_requested
        ):
            return
        if self._live_panel_task is not None and not self._live_panel_task.done():
            return
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return
        self._live_panel_task = loop.create_task(self._live_panel_loop())

    async def _live_panel_loop(self) -> None:
        """재생 중인 자동재생 리모컨의 진행률·남은 시간·사전준비 상태를 주기적으로 실시간 반영합니다."""
        my_task = asyncio.current_task()
        try:
            while (
                self.live_panel_enabled
                and self.auto_announce
                and self._control_message is not None
                and not self._stop_requested
            ):
                interval = self._get_live_panel_interval()
                await asyncio.sleep(interval)
                if (
                    not self.live_panel_enabled
                    or not self.auto_announce
                    or self._control_message is None
                    or self._stop_requested
                    or not self.is_playing_flag
                ):
                    break
                vc = getattr(self.guild, "voice_client", None) if self.guild else None
                if not vc or not vc.is_connected():
                    break
                if self.is_paused_flag:
                    continue
                if (time.monotonic() - self._last_panel_edit_at) < LIVE_PANEL_MIN_GAP_SEC:
                    continue
                await self.refresh_control_panel(from_live_tick=True)
        except asyncio.CancelledError:
            pass
        finally:
            if self._live_panel_task is my_task:
                self._live_panel_task = None

    def _schedule_prefetch_next(self, gen: int) -> None:
        """현재 곡 재생이 안정화된 직후 다음 순번 곡의 스트림 URL을 백그라운드에서 사전 추출합니다."""
        self._cancel_prefetch()
        nxt_idx = self._peek_next_index()
        if nxt_idx is None or nxt_idx == self.current_index or not (0 <= nxt_idx < len(self.tracks)):
            return
        nxt_track = dict(self.tracks[nxt_idx])
        if core.has_cached_voice_stream(nxt_track):
            return

        async def _prefetch_job():
            try:
                await asyncio.sleep(1.2)
                if self._stop_requested or gen != self._play_generation:
                    return
                await core.resolve_voice_stream(nxt_track)
            except asyncio.CancelledError:
                pass
            except Exception:
                pass

        try:
            self._prefetch_task = asyncio.get_running_loop().create_task(_prefetch_job())
        except RuntimeError:
            self._prefetch_task = None

    async def set_playback_speed(self, speed: float, *, refresh_panel: bool = True) -> tuple[bool, str]:
        """플레이어의 재생 배속(0.5x ~ 2.0x)을 설정하고 현재 재생 위치를 유지하며 매끄럽게 재적용합니다."""
        val = round(max(0.5, min(2.0, float(speed))), 2)
        resume_sec = self.get_elapsed_seconds()
        dur = int((self.current_stream_meta or {}).get("duration") or 0)
        if dur > 0 and resume_sec >= max(0, dur - 3):
            resume_sec = 0
        self.playback_speed = val
        self._schedule_persist_247()
        vc = self.guild.voice_client
        if vc and (vc.is_playing() or vc.is_paused()) and self.current_stream_meta:
            await self.skip_to(self.current_index, seek_sec=resume_sec, refresh_panel=refresh_panel)
        elif refresh_panel:
            await self.refresh_control_panel()
        return True, f"⚡ 재생 속도가 `{val}배속`으로 설정되었습니다!"

    async def set_audio_filter(self, filter_key: str, *, refresh_panel: bool = True) -> tuple[bool, str]:
        """음향 효과(EQ) 프리셋을 변경하고 현재 재생 위치를 유지한 채 매끄럽게 재적용합니다."""
        key = filter_key if filter_key in VOICE_AUDIO_FILTERS else "off"
        resume_sec = self.get_elapsed_seconds()
        dur = int((self.current_stream_meta or {}).get("duration") or 0)
        if dur > 0 and resume_sec >= max(0, dur - 3):
            resume_sec = 0
        self.audio_filter = key
        self._schedule_persist_247()
        f_info = VOICE_AUDIO_FILTERS[key]
        vc = self.guild.voice_client
        if vc and (vc.is_playing() or vc.is_paused()) and self.current_stream_meta:
            await self.skip_to(self.current_index, seek_sec=resume_sec, refresh_panel=refresh_panel)
        elif refresh_panel:
            await self.refresh_control_panel()
        return True, f"{f_info['emoji']} 음향 효과가 **`{f_info['label']}`** ({f_info['desc']}) 프리셋으로 변경되었습니다!"

    async def seek_to_seconds(self, seconds: int, *, refresh_panel: bool = True) -> tuple[bool, str]:
        """현재 재생 중인 곡의 지정 초(seconds) 위치로 즉시 이동합니다."""
        if not self.current_track:
            return False, "❌ 현재 재생 중인 곡이 없습니다."
        dur = int((self.current_stream_meta or {}).get("duration") or 0)
        target_sec = max(0, int(seconds or 0))
        if dur > 0:
            target_sec = min(target_sec, max(0, dur - 2))
        await self.skip_to(self.current_index, seek_sec=target_sec, refresh_panel=refresh_panel)
        return True, f"⏩ `{_format_duration_mmss(target_sec)}` 위치로 이동했습니다!"

    async def enqueue_tracks(self, new_tracks: list[dict], *, play_next: bool = False) -> tuple[int, int]:
        """현재 음성 대기열에 곡들을 추가합니다. (추가된 곡 수, 전체 대기열 곡 수 반환)"""
        norm_list = [core.normalize_playlist_track(t) for t in new_tracks if isinstance(t, dict)]
        if not norm_list:
            return 0, len(self.tracks)
        max_queue = 150
        async with self._skip_lock:
            avail = max(0, max_queue - len(self.tracks))
            to_add = norm_list[:avail]
            if not to_add:
                return 0, len(self.tracks)
            if play_next and self.tracks:
                insert_pos = min(len(self.tracks), self.current_index + 1)
                self.tracks[insert_pos:insert_pos] = to_add
            else:
                self.tracks.extend(to_add)
            self._schedule_persist_247()
            self._schedule_prefetch_next(self._play_generation)
            return len(to_add), len(self.tracks)

    async def move_track_next(self, target_idx: int) -> Optional[dict]:
        """대기열의 특정 곡을 바로 다음 재생 순번으로 끌어올립니다."""
        async with self._skip_lock:
            total = len(self.tracks)
            if not (0 <= target_idx < total) or target_idx == self.current_index:
                return None
            item = self.tracks.pop(target_idx)
            if target_idx < self.current_index:
                self.current_index -= 1
            insert_pos = min(len(self.tracks), self.current_index + 1)
            self.tracks.insert(insert_pos, item)
            self._schedule_persist_247()
            self._schedule_prefetch_next(self._play_generation)
            return item

    async def remove_track(self, target_idx: int) -> Optional[dict]:
        """대기열에서 특정 순번의 곡을 안전하게 제거합니다 (현재 재생 중인 곡은 유지)."""
        async with self._skip_lock:
            total = len(self.tracks)
            if not (0 <= target_idx < total) or target_idx == self.current_index:
                return None
            removed = self.tracks.pop(target_idx)
            if target_idx < self.current_index:
                self.current_index -= 1
            self._schedule_persist_247()
            self._schedule_prefetch_next(self._play_generation)
            return removed

    async def deduplicate_queue(self) -> int:
        """현재 곡을 유지한 채 대기열 내 중복 곡을 정리합니다."""
        async with self._skip_lock:
            if len(self.tracks) <= 1:
                return 0
            cur_t = self.current_track
            seen_keys: set[tuple] = set()
            if cur_t is not None:
                seen_keys.add(_track_key(cur_t))
            new_tracks: list[dict] = []
            removed_cnt = 0
            new_cur_idx = 0
            for idx, trk in enumerate(self.tracks):
                if idx == self.current_index:
                    new_cur_idx = len(new_tracks)
                    new_tracks.append(trk)
                    continue
                k = _track_key(trk)
                if k in seen_keys:
                    removed_cnt += 1
                    continue
                seen_keys.add(k)
                new_tracks.append(trk)
            if removed_cnt > 0:
                self.tracks = new_tracks
                self.current_index = new_cur_idx
                self._schedule_persist_247()
                self._schedule_prefetch_next(self._play_generation)
            return removed_cnt

    async def ensure_connected(self, target_vc: discord.abc.Connectable, self_deaf: Optional[bool] = None) -> tuple[bool, str]:
        # libopus 라이브러리 사전 로드 보장
        core.ensure_opus_loaded()

        if self_deaf is not None:
            self.deaf_mode = self_deaf

        # 0) 봇에게 해당 음성채널의 연결(Connect) 및 말하기(Speak) 권한이 있는지 사전 검사
        me = self.guild.me or self.guild.get_member(self.bot.user.id)
        if me and hasattr(target_vc, "permissions_for"):
            perms = target_vc.permissions_for(me)
            if not perms.connect:
                return False, f"🚨 봇에게 **{target_vc.name}** 음성채널의 **'연결(Connect)'** 권한이 없습니다!"
            if not perms.speak:
                return False, f"🚨 봇에게 **{target_vc.name}** 음성채널의 **'말하기(Speak)'** 권한이 허용되어 있지 않습니다! (채널 권한 설정에서 봇의 '말하기'를 켜주세요)"

        try:
            vc = self.guild.voice_client
            if vc and vc.is_connected():
                if vc.channel.id != target_vc.id:
                    await vc.move_to(target_vc)
                self.voice_client = vc
            else:
                self.voice_client = await target_vc.connect(timeout=15.0, self_deaf=self.deaf_mode, self_mute=False)
                await asyncio.sleep(0.4)

            # 1) 디스코드 게이트웨이 레벨에서 헤드셋(self_deaf) 및 마이크(self_mute) 상태 확실히 동기화
            try:
                cur_ch = self.voice_client.channel if (self.voice_client and self.voice_client.channel) else target_vc
                await self.guild.change_voice_state(channel=cur_ch, self_mute=False, self_deaf=self.deaf_mode)
            except Exception:
                pass

            # 2) 서버 강제 음소거 해제 시도
            try:
                me = self.guild.me
                if me and me.voice and me.voice.mute:
                    await me.edit(mute=False)
            except Exception:
                pass

            # 3) 디스코드 음성 프로토콜 동기화 및 DAVE E2EE 세션 준비 대기
            if self.voice_client and hasattr(self.voice_client, "_connection"):
                conn = self.voice_client._connection
                dave_ver = getattr(conn, "dave_protocol_version", 0)
                if dave_ver > 0:
                    # DAVE 프로토콜 활성화 채널: MLS 키 교환 완료(can_encrypt) 대기 (최대 5초)
                    for _ in range(25):
                        if getattr(conn, "can_encrypt", False):
                            break
                        await asyncio.sleep(0.2)
                    # 타임아웃 후에도 can_encrypt가 False인 경우 패킷 폐기 방지를 위해 패스스루 모드 시도
                    if not getattr(conn, "can_encrypt", False):
                        dave_sess = getattr(conn, "dave_session", None)
                        if dave_sess and hasattr(dave_sess, "set_passthrough_mode"):
                            try:
                                dave_sess.set_passthrough_mode(True, 120)
                            except Exception:
                                pass
                else:
                    # 일반 표준 음성 채널: DAVE 미사용 (XChaCha20-Poly1305 표준 암호화 채널), 지연 없이 즉시 통과
                    pass

            return True, "연결 성공"
        except Exception as e:
            err_str = str(e)
            print(f"⚠️ [음성 연결 실패] {err_str}", flush=True)
            if "davey" in err_str:
                err_str = "음성 암호화 모듈 호환 문제로 음성채널에 연결할 수 없습니다."
            elif "PyNaCl" in err_str or "nacl" in err_str:
                err_str = "음성 암호화 모듈이 준비되지 않아 음성채널에 연결할 수 없습니다."

            return False, f"음성채널 연결 실패: {err_str}"

    async def _stop_voice_playback_safely(self, vc, my_gen: int, timeout: float = 1.5) -> bool:
        """기존 음성 송출(AudioPlayer)이 완전히 종료될 때까지 안전하게 중지·대기합니다."""
        if vc is None:
            return True

        def _is_vc_busy() -> bool:
            try:
                if vc.is_playing() or vc.is_paused():
                    return True
            except Exception:
                pass
            player_thread = getattr(vc, "_player", None)
            if player_thread is not None:
                is_alive_fn = getattr(player_thread, "is_alive", None)
                if callable(is_alive_fn):
                    try:
                        if is_alive_fn() is True:
                            return True
                    except Exception:
                        pass
            return False

        if not _is_vc_busy():
            return True

        self._stop_requested = True
        try:
            vc.stop()
        except Exception:
            pass

        deadline = time.monotonic() + max(0.1, float(timeout))
        while _is_vc_busy() and time.monotonic() < deadline:
            await asyncio.sleep(0.04)
            if my_gen != self._play_generation:
                return False
            try:
                if vc.is_playing() or vc.is_paused():
                    vc.stop()
            except Exception:
                pass

        await asyncio.sleep(0.03)
        if my_gen == self._play_generation:
            self._stop_requested = False
            return not _is_vc_busy()
        return False

    async def start_playlist(
        self,
        voice_channel: discord.abc.Connectable,
        text_channel: Optional[discord.abc.Messageable],
        owner: discord.abc.User | object,
        playlist_data: dict,
        start_index: int = 0,
        *,
        preserve_deaf: bool = False,
    ) -> tuple[bool, str]:
        tracks = [core.normalize_playlist_track(t) for t in playlist_data.get("tracks", []) if isinstance(t, dict)]
        if not tracks:
            return False, "플레이리스트에 수록된 곡이 없습니다! 먼저 곡을 추가해 주세요."

        # 진행 중인 이전 트랙 해석/전환을 즉시 무효화한 뒤 직렬화 락으로 진입하여 동시 vc.play 충돌 차단
        self._play_generation += 1
        req_gen = self._play_generation

        async with self._skip_lock:
            if req_gen != self._play_generation:
                if self._stop_requested:
                    return False, "재생이 중지되었습니다."
                return True, f"🔊 **{getattr(voice_channel, 'name', '음성채널')}**에서 최신 재생 요청으로 전환되었습니다."

            target_deaf = self.deaf_mode if preserve_deaf else True
            ok, err_msg = await self.ensure_connected(voice_channel, self_deaf=target_deaf)
            if not ok:
                return False, err_msg

            if req_gen != self._play_generation:
                if self._stop_requested:
                    return False, "재생이 중지되었습니다."
                return True, f"🔊 **{getattr(voice_channel, 'name', '음성채널')}**에서 최신 재생 요청으로 전환되었습니다."

            self.text_channel = text_channel
            self._last_voice_channel_id = getattr(voice_channel, "id", None) or self._last_voice_channel_id
            if text_channel is not None and getattr(text_channel, "id", None):
                self._last_text_channel_id = int(text_channel.id)
            self.playlist_owner_id = int(getattr(owner, "id", 0) or 0)
            self.playlist_owner_name = str(getattr(owner, "display_name", None) or getattr(owner, "name", "") or "유저")
            self.playlist_id = str(playlist_data.get("id", "pl_default"))
            self.playlist_name = str(playlist_data.get("name", "플레이리스트"))
            self.playlist_emoji = str(playlist_data.get("emoji", "🎧"))
            self.playlist_platform = str(playlist_data.get("platform", "YouTube"))
            self.tracks = tracks
            self.current_index = max(0, min(int(start_index or 0), len(tracks) - 1))
            self._stop_requested = False
            self._reconnect_failures = 0
            self._next_retry_at = 0.0
            self._cache_retry_track_idx = -1
            self._track_recovery_idx = -1
            self._track_recovery_attempts = 0
            self._track_failed_yt_clients.clear()
            self._consecutive_playback_errors = 0
            self._last_playback_error = ""
            if self.stay_247 and self.loop_mode == "off":
                self.loop_mode = "all"
            self._play_generation += 1

            play_status = await self._play_current_index(initial=True)
            if play_status == "superseded":
                if self._stop_requested:
                    return False, "재생이 중지되었습니다."
                return True, f"🔊 **{getattr(voice_channel, 'name', '음성채널')}**에서 최신 재생 요청으로 전환되었습니다."
            if play_status != "started" and not self.is_playing_flag:
                return False, f"오디오 스트림을 시작하지 못했습니다. ({self._last_playback_error or '재생 가능한 오디오 스트림을 찾지 못했습니다'})"
            self._schedule_persist_247()
            return True, f"🔊 **{getattr(voice_channel, 'name', '음성채널')}**에서 **`{self.playlist_emoji} {self.playlist_name}`** ({len(tracks)}곡) 순번 자동재생을 시작합니다!"

    async def restore_from_247_config(self, cfg: dict) -> tuple[bool, str]:
        """저장된 24/7 상주 설정으로부터 원래 재생 중이던 플레이리스트와 순번을 자동 복구합니다."""
        async with self._restore_lock:
            if not isinstance(cfg, dict) or not cfg.get("enabled"):
                return False, "disabled"
            vc_id = cfg.get("voice_channel_id")
            if not vc_id or not self.guild:
                return False, "permanent:no_channel"

            voice_ch = self.guild.get_channel(int(vc_id))
            if voice_ch is None:
                try:
                    voice_ch = await self.guild.fetch_channel(int(vc_id))
                except discord.NotFound:
                    return False, "permanent:channel_deleted"
                except Exception:
                    return False, "transient:fetch_failed"
            if not isinstance(voice_ch, (discord.VoiceChannel, discord.StageChannel)):
                return False, "permanent:not_voice_channel"

            me = self.guild.me or (self.guild.get_member(self.bot.user.id) if self.bot and self.bot.user else None)
            if me and hasattr(voice_ch, "permissions_for"):
                perms = voice_ch.permissions_for(me)
                if not perms.connect or not perms.speak:
                    return False, "permanent:missing_perms"

            # 원래 재생 중이던 트랙 스냅샷 최우선 사용 (스냅샷이 비어 있을 때만 유저 프로필 플리에서 폴백)
            saved_tracks = [t for t in (cfg.get("tracks") or []) if isinstance(t, dict)]
            if not saved_tracks and cfg.get("playlist_owner_id") and cfg.get("playlist_id"):
                try:
                    data = await asyncio.to_thread(core.load_data)
                    prof = core.safe_get_dict(data, "user_profiles", str(cfg["playlist_owner_id"]))
                    pls = prof.get("playlists") or []
                    matched = next((p for p in pls if isinstance(p, dict) and p.get("id") == cfg["playlist_id"]), None)
                    if matched and matched.get("tracks"):
                        saved_tracks = [t for t in matched["tracks"] if isinstance(t, dict)]
                except Exception:
                    pass
            if not saved_tracks:
                return False, "permanent:empty_tracks"

            text_ch = None
            tc_id = cfg.get("text_channel_id")
            if tc_id:
                text_ch = self.guild.get_channel(int(tc_id))
                if text_ch is None and hasattr(self.guild, "get_thread"):
                    text_ch = self.guild.get_thread(int(tc_id))

            self.stay_247 = True
            self.loop_mode = cfg.get("loop_mode") if cfg.get("loop_mode") in ("all", "one") else "all"
            self.volume = round(max(0.05, min(2.0, float(cfg.get("volume", 0.20) or 0.20))), 2)
            self.deaf_mode = bool(cfg.get("deaf_mode", True))
            self.playback_speed = round(max(0.5, min(2.0, float(cfg.get("playback_speed", 1.0) or 1.0))), 2)
            saved_filter = str(cfg.get("audio_filter") or "off")
            self.audio_filter = saved_filter if saved_filter in VOICE_AUDIO_FILTERS else "off"
            self._last_voice_channel_id = int(vc_id)
            self._last_text_channel_id = int(tc_id) if tc_id else None
            self._last_control_message_id = int(cfg["control_message_id"]) if cfg.get("control_message_id") else None

            class _SavedOwner:
                def __init__(self, uid: int, name: str):
                    self.id = uid
                    self.display_name = name
                    self.name = name

            owner_stub = _SavedOwner(
                int(cfg.get("playlist_owner_id", 0) or 0),
                str(cfg.get("playlist_owner_name") or "플레이리스트"),
            )
            pl_data = {
                "id": str(cfg.get("playlist_id") or "pl_default"),
                "name": str(cfg.get("playlist_name") or "플레이리스트"),
                "emoji": str(cfg.get("playlist_emoji") or "🎧"),
                "platform": str(cfg.get("playlist_platform") or "YouTube"),
                "tracks": saved_tracks,
            }
            saved_idx = int(cfg.get("current_index", 0) or 0) % len(saved_tracks)

            ok, msg = await self.start_playlist(
                voice_channel=voice_ch,
                text_channel=text_ch,
                owner=owner_stub,
                playlist_data=pl_data,
                start_index=saved_idx,
                preserve_deaf=True,
            )
            if not ok:
                return False, f"transient:{msg}"

            # 기존 리모컨 메시지가 남아 있다면 스팸 없이 제자리 갱신
            if text_ch is not None and self._last_control_message_id and hasattr(text_ch, "fetch_message"):
                try:
                    existing_msg = await text_ch.fetch_message(self._last_control_message_id)
                    if existing_msg is not None:
                        self.control_message = existing_msg
                        await self.refresh_control_panel()
                except Exception:
                    pass
            return True, msg

    def _should_notify_error(self) -> bool:
        """24/7 상주 모드에서는 야간/무인 상태에서 텍스트 채널 오류 도배를 막기 위해 5분 간격으로 안내를 제한합니다."""
        if not self.stay_247:
            return True
        now_ts = time.time()
        if (now_ts - self._last_error_notify_at) < 300.0:
            return False
        self._last_error_notify_at = now_ts
        return True

    async def _report_playback_error(
        self,
        err_text: str,
        *,
        stopped_after_failures: int = 0,
        is_block: bool = False,
    ):
        """스트리밍 복구 실패 시 텍스트 채널에 정제된 진단 안내를 전송합니다."""
        if not self.text_channel or not self._should_notify_error():
            return
        try:
            safe_err = re.sub(r"https?://\S+", "<stream_url>", core.redact_secrets(str(err_text or "알 수 없는 스트리밍 오류"))).strip()
            if stopped_after_failures > 0:
                tail = f"⛔ 연속 `{stopped_after_failures}곡` 재생에 실패하여 자동 전환을 잠시 중단했습니다."
                if is_block:
                    tail += "\n💡 서버 IP에서 YouTube가 차단 중일 수 있습니다. `cookies.txt` 또는 `.env`의 `YTDLP_COOKIES_FILE` 설정을 권장합니다."
                elif self.stay_247:
                    tail += " *(24/7 상주 모드: 잠시 후 자동으로 재시도합니다)*"
            else:
                tail = "💡 자동으로 다음 순번 트랙으로 전환을 시도합니다."
            embed = discord.Embed(
                title="⚠️ 오디오 스트리밍 안내",
                description=(
                    f"현재 곡 스트리밍 복구에 실패했습니다.\n"
                    f"```\n{safe_err[:300]}\n```\n"
                    f"{tail}"
                ),
                color=0xE67E22
            )
            await core.send_v2(self.text_channel, embed=embed)
        except Exception:
            pass

    async def _play_current_index(
        self,
        initial: bool = False,
        retry_count: int = 0,
        *,
        seek_sec: int = 0,
        bypass_cache: bool = False,
        refresh_panel: bool = True,
        exclude_yt_clients: Optional[list[str]] = None,
        prefer_fallback_source: bool = False,
        is_recovery_retry: bool = False,
        force_ipv4: bool = False,
    ) -> str:
        if self._stop_requested or not self.tracks:
            return "failed"

        self._last_play_attempt_at = time.time()
        self._play_generation += 1
        my_gen = self._play_generation

        vc = self.guild.voice_client
        if not vc or not vc.is_connected():
            self.is_playing_flag = False
            self._last_playback_error = "음성채널 연결이 끊어져 있습니다."
            return "failed"
        self.voice_client = vc

        if not (0 <= self.current_index < len(self.tracks)):
            if (self.loop_mode == "all" or self.stay_247) and self.tracks:
                self.current_index = 0
            else:
                self.is_playing_flag = False
                self.current_stream_meta = None
                if refresh_panel:
                    await self.refresh_control_panel()
                return "failed"

        if not is_recovery_retry and self._track_recovery_idx != self.current_index:
            self._track_recovery_idx = -1
            self._track_recovery_attempts = 0
            self._track_failed_yt_clients.clear()

        target_track = self.tracks[self.current_index]
        if bypass_cache:
            core.invalidate_voice_stream_cache(target_track)
        resolve_kwargs: dict = {"bypass_cache": bypass_cache}
        if exclude_yt_clients:
            resolve_kwargs["exclude_yt_clients"] = exclude_yt_clients
        if prefer_fallback_source:
            resolve_kwargs["prefer_fallback_source"] = prefer_fallback_source
        if force_ipv4:
            resolve_kwargs["force_ipv4"] = True
        stream_meta, err = await core.resolve_voice_stream(target_track, **resolve_kwargs)

        # 스트림 변환 중 사용자가 스킵하거나 멈춘 경우 무시
        if my_gen != self._play_generation or self._stop_requested:
            return "failed" if self._stop_requested else "superseded"

        if err or not stream_meta or not stream_meta.get("stream_url"):
            # 자가 복구 1차(대체 YT 클라이언트/IPv4)에서 비차단 추출 실패 시 곡을 건너뛰기 전에 Spotify 메타데이터 정제 + YouTube 재검색을 1회 시도
            if (
                is_recovery_retry
                and not prefer_fallback_source
                and not core.is_ytdlp_bot_check_error(err)
                and "cookies.txt" not in str(err or "")
            ):
                return await self._play_current_index(
                    initial=initial,
                    retry_count=retry_count,
                    seek_sec=seek_sec,
                    bypass_cache=True,
                    refresh_panel=refresh_panel,
                    exclude_yt_clients=exclude_yt_clients,
                    prefer_fallback_source=True,
                    is_recovery_retry=True,
                    force_ipv4=force_ipv4,
                )
            # 현재 곡 추출 실패 시 텍스트 채널에 안내 메시지 전송 후 다음 순번 곡으로 자동 전환
            bad_title = target_track.get("title", "알 수 없는 곡")
            bad_artist = target_track.get("artist", "")
            bad_label = f"{bad_title} — {bad_artist}" if bad_artist and bad_artist != "아티스트 미지정" else bad_title
            self._last_playback_error = str(err or "오디오 스트림 없음")[:220]
            if self.text_channel and self._should_notify_error():
                try:
                    await core.send_v2(
                        self.text_channel,
                        content=f"⚠️ **#{self.current_index + 1}. `{bad_label}`** 스트리밍 링크를 불러오지 못해 다음 곡으로 자동 전환합니다. *(사유: {err or '오디오 스트림 없음'})*"
                    )
                except Exception:
                    pass

            max_retries = min(5, len(self.tracks))
            if retry_count + 1 < max_retries:
                self.current_index = (self.current_index + 1) % len(self.tracks)
                return await self._play_current_index(initial=initial, retry_count=retry_count + 1, refresh_panel=refresh_panel)
            else:
                self.is_playing_flag = False
                self.current_stream_meta = None
                self._cancel_live_panel_task()
                if self.stay_247:
                    self._reconnect_failures = min(self._reconnect_failures + 1, 6)
                    backoff = min(300.0, 45.0 * (2 ** (self._reconnect_failures - 1)))
                    self._next_retry_at = time.time() + backoff
                if not initial and refresh_panel:
                    await self.refresh_control_panel()
                if self.text_channel and self._should_notify_error():
                    try:
                        extra = " *(24/7 상주 모드: 잠시 후 자동으로 재시도합니다)*" if self.stay_247 else ""
                        await core.send_v2(
                            self.text_channel,
                            content=f"⚠️ 연속 `{retry_count + 1}곡`의 오디오 스트림을 불러오지 못해 자동 전환을 잠시 중단했습니다.{extra}"
                        )
                    except Exception:
                        pass
                return "failed"

        self.current_stream_meta = stream_meta
        self.track_started_at = time.time()
        self._track_seek_offset = float(max(0, int(seek_sec or 0)))
        self._paused_at = 0.0
        self._paused_accumulated = 0.0
        self.is_paused_flag = False
        self._reconnect_failures = 0
        self._next_retry_at = 0.0
        if not stream_meta.get("_from_cache") and not is_recovery_retry:
            self._cache_retry_track_idx = -1

        # 트랙 메타에 길이 정보가 없었다면 경량 캐싱하여 대기열 합산 표시 정확도 향상
        meta_dur = int(stream_meta.get("duration") or 0)
        if meta_dur > 0 and isinstance(target_track, dict) and not target_track.get("duration"):
            target_track["duration"] = meta_dur

        ffmpeg_exe = core.get_ffmpeg_executable()
        core.ensure_opus_loaded()

        ua = stream_meta.get("user_agent")
        speed = getattr(self, "playback_speed", 1.0)
        a_filter = getattr(self, "audio_filter", "off")
        before_opts, out_opts = _build_ffmpeg_audio_options(
            speed=speed,
            audio_filter=a_filter,
            seek_sec=int(self._track_seek_offset),
            user_agent=ua,
            http_headers=stream_meta.get("http_headers"),
            http_proxy=stream_meta.get("proxy"),
            protocol=str(stream_meta.get("protocol") or ""),
        )

        # 1순위: FFmpeg PCM 오디오 + 5초 무지연 사전 버퍼링 + 실시간 볼륨 조절기 (디스코드 권장 최고음질)
        # 2순위: FFmpegOpusAudio 폴백
        stream_url_str = str(stream_meta.get("stream_url") or "")
        if not await asyncio.to_thread(core.is_safe_external_url, stream_url_str):
            self.is_playing_flag = False
            self._last_playback_error = "안전하지 않은 오디오 스트림 URL이 차단되었습니다."
            if not initial and refresh_panel:
                await self.refresh_control_panel()
            return "failed"

        raw_audio = None
        buffered_audio = None
        stderr_file = tempfile.TemporaryFile(mode="w+b")
        try:
            try:
                raw_audio = discord.FFmpegPCMAudio(
                    stream_url_str,
                    executable=ffmpeg_exe,
                    before_options=before_opts,
                    options=out_opts,
                    stderr=stderr_file,
                )
                buffered_audio = JitterFreeAudioBuffer(raw_audio, prefetch_frames=25, max_frames=250)
                source = discord.PCMVolumeTransformer(buffered_audio, volume=max(0.05, min(self.volume, 2.0)))
            except Exception:
                raw_audio = None
                buffered_audio = None
                try:
                    stderr_file.seek(0)
                    stderr_file.truncate(0)
                except Exception:
                    pass
                source = discord.FFmpegOpusAudio(
                    stream_url_str,
                    executable=ffmpeg_exe,
                    before_options=before_opts,
                    options=out_opts,
                    stderr=stderr_file,
                )
        except Exception as build_exc:
            _read_and_close_stderr_file(stderr_file)
            self.is_playing_flag = False
            self._last_playback_error = core.redact_secrets(str(build_exc))[:220] or "FFmpeg 오디오 소스 초기화 실패"
            if not initial and refresh_panel:
                await self.refresh_control_panel()
            return "failed"

        # 이미 재생 중이면 내부 stop 플래그를 보호하며 AudioPlayer 완전 종료까지 안전 대기
        await self._stop_voice_playback_safely(vc, my_gen, timeout=1.5)

        # 재생 준비 도중 스킵이나 정지 지시가 있었다면 중단
        if my_gen != self._play_generation or self._stop_requested or not vc.is_connected():
            try:
                source.cleanup()
            except Exception:
                pass
            _read_and_close_stderr_file(stderr_file)
            return "failed" if (self._stop_requested or not vc.is_connected()) else "superseded"

        # 발화 상태(Speaking Indicator) 사전 활성화로 첫 오디오 패킷 드롭 방지
        try:
            if hasattr(vc, "ws") and vc.ws:
                await vc.ws.speak(discord.SpeakingState.voice)
        except Exception:
            pass

        # 발화 상태 대기 직후에도 세대/중지/연결 상태 재확인
        if my_gen != self._play_generation or self._stop_requested or not vc.is_connected():
            try:
                source.cleanup()
            except Exception:
                pass
            _read_and_close_stderr_file(stderr_file)
            return "failed" if (self._stop_requested or not vc.is_connected()) else "superseded"

        def _after_track(play_error: Optional[Exception]):
            stderr_text = _read_and_close_stderr_file(stderr_file)
            eff_error = (
                play_error
                or getattr(buffered_audio, "_current_error", None)
                or getattr(raw_audio, "_current_error", None)
                or getattr(source, "_current_error", None)
            )
            proc_rc = getattr(buffered_audio, "_process_returncode", None)
            if eff_error is None and proc_rc is not None and proc_rc != 0:
                eff_error = RuntimeError(f"FFmpeg exited with code {proc_rc}.")
            frames_read = getattr(buffered_audio, "frames_read", None)
            # 이전 재생 세대의 콜백이거나 중지 상태면 즉시 무시 (임시 stderr 파일은 위에서 반드시 닫음)
            if my_gen != self._play_generation or self._stop_requested:
                return
            self.bot.loop.call_soon_threadsafe(
                lambda: core.spawn_background_task(
                    self._on_track_finished(
                        my_gen,
                        play_error=eff_error,
                        stderr_text=stderr_text,
                        frames_read=frames_read,
                    ),
                    name=f"music_finish:{self.guild.id}",
                )
            )

        self.is_playing_flag = True
        self._last_playback_error = ""
        try:
            vc.play(source, after=_after_track)
        except discord.ClientException as play_exc:
            if "Already playing" not in str(play_exc):
                try:
                    source.cleanup()
                except Exception:
                    pass
                _read_and_close_stderr_file(stderr_file)
                self.is_playing_flag = False
                self._last_playback_error = core.redact_secrets(str(play_exc))[:220]
                if not initial and refresh_panel:
                    await self.refresh_control_panel()
                return "failed"
            # 이전 AudioPlayer 스레드 종료가 지연된 경우 안전 중지 후 1회 재시도
            await self._stop_voice_playback_safely(vc, my_gen, timeout=1.5)
            if my_gen != self._play_generation or self._stop_requested or not vc.is_connected():
                try:
                    source.cleanup()
                except Exception:
                    pass
                _read_and_close_stderr_file(stderr_file)
                return "failed" if (self._stop_requested or not vc.is_connected()) else "superseded"
            try:
                vc.play(source, after=_after_track)
            except Exception as retry_exc:
                try:
                    source.cleanup()
                except Exception:
                    pass
                _read_and_close_stderr_file(stderr_file)
                self.is_playing_flag = False
                self._last_playback_error = core.redact_secrets(str(retry_exc))[:220]
                if not initial and refresh_panel:
                    await self.refresh_control_panel()
                return "failed"
        except Exception as play_exc:
            try:
                source.cleanup()
            except Exception:
                pass
            _read_and_close_stderr_file(stderr_file)
            self.is_playing_flag = False
            self._last_playback_error = core.redact_secrets(str(play_exc))[:220]
            if not initial and refresh_panel:
                await self.refresh_control_panel()
            return "failed"

        self._schedule_persist_247()
        self._schedule_prefetch_next(my_gen)
        self._ensure_live_panel_task()

        # 0.7초 후 음성 송출 상태 워치독 (소리 즉시 끊김 조기 감지)
        async def _verify_playback():
            await asyncio.sleep(0.7)
            if not self._stop_requested and my_gen == self._play_generation and vc and vc.is_connected():
                if not vc.is_playing() and not self.is_paused_flag and self.is_playing_flag:
                    print("⚠️ [오디오 스트림 조기 끊김 감지] URL 만료 또는 코덱 오류 가능성", flush=True)

        core.spawn_background_task(_verify_playback(), name=f"music_verify:{self.guild.id}")

        if not initial and refresh_panel and self.auto_announce:
            await self.refresh_control_panel()
        return "started"

    async def _on_track_finished(
        self,
        gen: Optional[int] = None,
        *,
        play_error: Optional[Exception] = None,
        stderr_text: str = "",
        frames_read: Optional[int] = None,
    ):
        async with self._skip_lock:
            if gen is not None and gen != self._play_generation:
                return
            if self._stop_requested or not self.tracks:
                return
            vc = self.guild.voice_client
            if not vc or not vc.is_connected():
                self.is_playing_flag = False
                return

            cur_meta = self.current_stream_meta or {}
            cur_dur = int(cur_meta.get("duration") or (self.current_track or {}).get("duration") or 0)
            played_wall = time.time() - self.track_started_at if self.track_started_at > 0 else 999.0
            has_fatal_stderr = bool(stderr_text and _has_fatal_ffmpeg_stderr(stderr_text))
            zero_audio = (frames_read is not None and frames_read == 0)
            is_early_failure = (
                (play_error is not None)
                or zero_audio
                or (has_fatal_stderr and (frames_read is None or frames_read < 50 or played_wall < 10.0))
                or (cur_dur >= 15 and played_wall < 3.0)
            )
            failed_track_exhausted = False

            if is_early_failure and self.current_track is not None:
                core.invalidate_voice_stream_cache(self.current_track)
                is_recov, reason_txt, is_block = _summarize_ffmpeg_playback_error(play_error, stderr_text)
                if play_error is None and not stderr_text:
                    is_recov = True
                    reason_txt = "오디오 스트림 조기 종료 — 링크 만료 또는 원격 연결 중단"
                elif has_fatal_stderr and not is_recov:
                    is_recov = True
                print(f"⚠️ [음성 스트리밍 오류] {reason_txt} (played={played_wall:.1f}s, frames={frames_read})", flush=True)

                if self._track_recovery_idx != self.current_index:
                    self._track_recovery_idx = self.current_index
                    self._track_recovery_attempts = 0
                    self._track_failed_yt_clients = set()

                failed_clients = cur_meta.get("yt_clients") or []
                if not cur_meta.get("_from_cache") and failed_clients:
                    core.demote_ytdlp_good_profile(failed_clients)
                    if is_block:
                        core.mark_ytdlp_clients_cooldown(failed_clients, ttl_sec=180.0)
                    self._track_failed_yt_clients.update(str(c) for c in failed_clients if c)

                # 동일 곡 최대 2회 자동 자가 복구 (캐시 갱신 -> 대체 YouTube 클라이언트/IPv4 -> Spotify 메타데이터 정제 + YouTube 재검색)
                if is_recov and self._track_recovery_attempts < 2:
                    self._track_recovery_attempts += 1
                    resume_seek = self.get_elapsed_seconds() if (played_wall >= 5.0 and not zero_audio) else int(self._track_seek_offset)
                    next_force_ipv4 = False
                    if cur_meta.get("_from_cache") and self._track_recovery_attempts == 1:
                        self._cache_retry_track_idx = self.current_index
                        next_exclude = None
                        next_fallback = False
                    elif (
                        self._track_recovery_attempts == 1
                        and cur_meta.get("source_platform") != "SoundCloud"
                        and (self._track_failed_yt_clients or (is_block and zero_audio and not cur_meta.get("force_ipv4")))
                    ):
                        next_exclude = sorted(self._track_failed_yt_clients) or None
                        next_fallback = False
                        if is_block and zero_audio and not cur_meta.get("force_ipv4"):
                            next_force_ipv4 = True
                    else:
                        next_exclude = sorted(self._track_failed_yt_clients) or None
                        next_fallback = True
                        next_force_ipv4 = bool(cur_meta.get("force_ipv4") or (is_block and zero_audio))
                    await self._play_current_index(
                        initial=False,
                        seek_sec=resume_seek,
                        bypass_cache=True,
                        exclude_yt_clients=next_exclude,
                        prefer_fallback_source=next_fallback,
                        is_recovery_retry=True,
                        refresh_panel=True,
                        force_ipv4=next_force_ipv4,
                    )
                    return

                # 현재 곡의 모든 자가 복구 시도가 실패한 경우에만 연속 오류 집계 및 안내
                failed_track_exhausted = True
                self._consecutive_playback_errors += 1
                self._track_recovery_idx = -1
                self._track_recovery_attempts = 0
                self._track_failed_yt_clients.clear()

                max_consec = min(5, max(2, len(self.tracks)))
                if self._consecutive_playback_errors >= max_consec:
                    self._last_playback_error = reason_txt
                    self.is_playing_flag = False
                    self._cancel_live_panel_task()
                    if self.stay_247:
                        self._reconnect_failures = min(self._reconnect_failures + 1, 6)
                        backoff = min(300.0, 45.0 * (2 ** (self._reconnect_failures - 1)))
                        self._next_retry_at = time.time() + backoff
                    await self.refresh_control_panel()
                    await self._report_playback_error(
                        reason_txt,
                        stopped_after_failures=self._consecutive_playback_errors,
                        is_block=is_block,
                    )
                    return

                await self._report_playback_error(reason_txt, is_block=is_block)
            else:
                if cur_meta.get("force_ipv4"):
                    core.set_ytdlp_prefer_ipv4(True)
                self._consecutive_playback_errors = 0
                self._track_recovery_idx = -1
                self._track_recovery_attempts = 0
                self._track_failed_yt_clients.clear()

            # 24/7 상주 모드가 꺼져 있을 때만 무인 음성채널 자동 퇴장 수행
            if not self.stay_247 and vc.channel:
                human_members = [m for m in vc.channel.members if not m.bot]
                if len(human_members) == 0:
                    ch = self.text_channel
                    await self.stop_and_disconnect()
                    if ch:
                        try:
                            await core.send_v2(ch, content="🔇 음성채널에 듣고 계신 멤버가 없어 플레이리스트 자동재생을 마치고 퇴장했습니다.")
                        except Exception:
                            pass
                    return

            if self.loop_mode == "one" and not failed_track_exhausted:
                # 현재 순번 그대로 다시 재생
                pass
            elif self.current_index + 1 < len(self.tracks):
                self.current_index += 1
            elif self.loop_mode == "all" or self.stay_247:
                self.current_index = 0
            else:
                # 1회 순차 완주 완료
                self.is_playing_flag = False
                self.current_stream_meta = None
                self._cancel_prefetch()
                self._cancel_live_panel_task()
                await self.refresh_control_panel()
                if self.text_channel:
                    try:
                        await core.send_v2(
                            self.text_channel,
                            content=f"✅ **`{self.playlist_emoji} {self.playlist_name}`** 플레이리스트 (`{len(self.tracks)}곡`) 마지막 순번까지 모두 재생 완료했습니다!"
                        )
                    except Exception:
                        pass
                return

            await self._play_current_index(initial=False)

    async def skip_to(
        self,
        target_idx: int,
        *,
        seek_sec: int = 0,
        bypass_cache: bool = False,
        refresh_panel: bool = True,
    ):
        async with self._skip_lock:
            if not self.tracks:
                return
            self._play_generation += 1
            new_idx = target_idx % len(self.tracks)
            if new_idx != self.current_index:
                self._track_recovery_idx = -1
                self._track_recovery_attempts = 0
                self._track_failed_yt_clients.clear()
            self.current_index = new_idx
            await self._play_current_index(
                initial=False,
                seek_sec=seek_sec,
                bypass_cache=bypass_cache,
                refresh_panel=refresh_panel,
            )

    async def toggle_pause(self) -> str:
        vc = self.guild.voice_client
        if not vc or not vc.is_connected():
            return "음성채널에 연결되어 있지 않습니다."
        if vc.is_playing():
            vc.pause()
            self.is_paused_flag = True
            self._paused_at = time.time()
            return "⏸️ 일시정지됨"
        elif vc.is_paused():
            vc.resume()
            if self._paused_at > 0:
                self._paused_accumulated += max(0.0, time.time() - self._paused_at)
                self._paused_at = 0.0
            self.is_paused_flag = False
            self._ensure_live_panel_task()
            return "▶️ 다시 재생 중"
        else:
            async with self._skip_lock:
                self._play_generation += 1
                await self._play_current_index(initial=False, refresh_panel=False)
            return "▶️ 현재 곡 재생 시작"

    def adjust_volume(self, delta: float) -> int:
        self.volume = round(max(0.05, min(2.00, self.volume + delta)), 2)
        vc = self.guild.voice_client
        if vc and vc.source and isinstance(vc.source, discord.PCMVolumeTransformer):
            vc.source.volume = self.volume
        self._schedule_persist_247()
        return int(round(self.volume * 100))

    async def stop_and_disconnect(self, *, clear_247: bool = True):
        self._stop_requested = True
        self._play_generation += 1
        self.is_playing_flag = False
        self.is_paused_flag = False
        self.current_stream_meta = None
        self._track_seek_offset = 0.0
        self._paused_at = 0.0
        self._paused_accumulated = 0.0
        self._cache_retry_track_idx = -1
        self._track_recovery_idx = -1
        self._track_recovery_attempts = 0
        self._track_failed_yt_clients.clear()
        self._consecutive_playback_errors = 0
        self._last_playback_error = ""
        self._cancel_prefetch()
        self._cancel_live_panel_task()
        if self._sleep_task and not self._sleep_task.done():
            self._sleep_task.cancel()
        self.sleep_until_ts = None

        if clear_247 and self.stay_247:
            await self._clear_247_persisted()

        vc = self.guild.voice_client
        if vc:
            try:
                if vc.is_playing() or vc.is_paused():
                    vc.stop()
                await vc.disconnect(force=True)
            except Exception:
                pass
        self.voice_client = None
        await self.refresh_control_panel()

    async def refresh_control_panel(self, *, from_live_tick: bool = False):
        if not self._control_message:
            return
        async with self._panel_refresh_lock:
            msg = self._control_message
            if not msg:
                return
            if from_live_tick and (time.monotonic() - self._last_panel_edit_at) < LIVE_PANEL_MIN_GAP_SEC:
                return
            try:
                ctrl_view = VoicePlayerControlView(self)
                await core.edit_v2(msg, embed=ctrl_view.build_embed(), view=ctrl_view)
                self._last_panel_edit_at = time.monotonic()
                self._live_panel_error_streak = 0
            except (discord.NotFound, discord.Forbidden):
                self._control_message = None
                self._cancel_live_panel_task()
            except Exception:
                if from_live_tick:
                    self._live_panel_error_streak = min(self._live_panel_error_streak + 1, 5)


class VoiceQuickPlayModal(core.SafeModal, title="➕ 즉석 곡 재생 / 대기열 추가"):
    """별도 플레이리스트 편집 없이 곡 제목이나 링크로 음성방에 즉시 재생하거나 대기열에 예약하는 모달"""
    _modal_intro = '곡 제목이나 URL을 입력해 음성 채널에서 즉시 재생하거나 대기열에 넣습니다.'
    _modal_field_descriptions = {
        'query_input': '재생할 곡 검색어 또는 YouTube/URL을 입력하세요.',
        'mode_input': '즉시 재생(now) 또는 대기열 추가(queue) 방식을 선택하세요.',
    }
    def __init__(self, player: Optional[GuildVoicePlaylistPlayer] = None):
        super().__init__()
        self.player = player
        self.query_input = discord.ui.TextInput(
            placeholder="곡 제목 또는 유튜브·스포티파이·사클 링크 (플리 URL도 지원)",
            required=True,
            max_length=260,
        )
        self.mode_input = discord.ui.RadioGroup(
            required=True,
            options=[
                discord.RadioGroupOption(label="▶️ 대기열 맨 끝에 추가 (미재생 시 즉시 재생)", value="append", default=True),
                discord.RadioGroupOption(label="⚡ 다음 곡으로 우선 예약 (현재 곡 직후 재생)", value="next", default=False),
            ],
        )
        self.add_item(discord.ui.Label(text="곡 제목 또는 스트리밍 링크", component=self.query_input))
        self.add_item(discord.ui.Label(text="예약 방식", component=self.mode_input))

    async def on_submit(self, interaction: discord.Interaction):
        if not interaction.guild or not isinstance(interaction.user, discord.Member):
            await core.safe_send_response(interaction, "❌ 서버 음성채널에서만 사용할 수 있습니다.", ephemeral=True)
            return

        player = self.player or get_voice_player(interaction.client, interaction.guild)
        if getattr(player, "stay_247", False) and not await _is_bot_owner(interaction.client, interaction.user):
            await core.safe_send_response(
                interaction,
                "🔒 현재 **👑 봇 주인 전용 24/7 상주 모드**가 켜져 있어 대기열을 변경할 수 없습니다.",
                ephemeral=True,
            )
            return

        can_ctrl, ctrl_err = _can_control_voice_player(interaction.user, interaction.guild)
        if not can_ctrl:
            await core.safe_send_response(interaction, ctrl_err, ephemeral=True)
            return

        raw_val = (self.query_input.value or "").strip()
        if not raw_val:
            await core.safe_send_response(interaction, "❌ 곡 제목 또는 링크를 입력해 주세요.", ephemeral=True)
            return
        if "http://" in raw_val or "https://" in raw_val:
            m_u = re.search(r"https?://[^\s<>\"']+", raw_val)
            if m_u:
                raw_val = m_u.group(0)

        play_next = (self.mode_input.value == "next")
        await core.safe_defer(interaction, ephemeral=True)

        # 플레이리스트 URL인지 단일 곡인지 자동 판별
        resolved_tracks: list[dict] = []
        pl_title_hint = ""
        is_pl, _pl_plat = core.is_playlist_url(raw_val, allow_watch_with_list=False)
        if is_pl:
            meta, pl_tracks, err = await core.extract_playlist_from_url(raw_val, max_tracks=50)
            if err or not pl_tracks:
                await interaction.followup.send(f"❌ 플레이리스트 링크를 불러오지 못했습니다: {err or '수록곡 없음'}", ephemeral=True)
                return
            resolved_tracks = [core.normalize_playlist_track(t) for t in pl_tracks]
            pl_title_hint = str((meta or {}).get("name") or "즉석 플레이리스트")
        else:
            trk = await core.resolve_playlist_track(raw_val, preferred_platform="YouTube")
            resolved_tracks = [core.normalize_playlist_track(trk)]

        vc = interaction.guild.voice_client
        if vc and vc.is_connected() and player.tracks:
            added_cnt, total_cnt = await player.enqueue_tracks(resolved_tracks, play_next=play_next)
            if added_cnt <= 0:
                await interaction.followup.send("⚠️ 대기열 최대 상한(150곡)에 도달하여 더 이상 추가할 수 없습니다.", ephemeral=True)
                return
            await player.refresh_control_panel()
            first_t = resolved_tracks[0]
            pos_label = "⚡ **다음 곡 우선 예약**" if play_next else "📜 **대기열 맨 끝 추가**"
            if added_cnt == 1:
                await interaction.followup.send(
                    f"✅ {pos_label} 완료! **{first_t['title']}** — `{first_t['artist']}` *(총 `{total_cnt}곡`)*",
                    ephemeral=True,
                )
            else:
                await interaction.followup.send(
                    f"✅ {pos_label} 완료! `{pl_title_hint or first_t['title']}` 외 **{added_cnt}곡**을 대기열에 추가했습니다 *(총 `{total_cnt}곡`)*.",
                    ephemeral=True,
                )
            return

        # 미재생 상태라면 즉시 음성채널에 입장해 재생 및 리모컨 표시
        v_state = interaction.user.voice
        if not v_state or not v_state.channel:
            await interaction.followup.send("🔊 먼저 **음성채널**에 입장한 뒤 다시 시도해 주세요!", ephemeral=True)
            return

        first_t = resolved_tracks[0]
        pl_data = {
            "id": f"quick_{int(time.time())}",
            "name": pl_title_hint or f"{interaction.user.display_name}님의 즉석 재생목록",
            "emoji": "⚡",
            "platform": first_t.get("platform", "YouTube"),
            "tracks": resolved_tracks,
        }
        ok, msg = await player.start_playlist(
            voice_channel=v_state.channel,
            text_channel=interaction.channel,
            owner=interaction.user,
            playlist_data=pl_data,
            start_index=0,
        )
        if not ok:
            await interaction.followup.send(f"❌ **음성채널 재생 실패:** {msg}", ephemeral=True)
            return

        ctrl_view = VoicePlayerControlView(player)
        if interaction.channel and hasattr(interaction.channel, "send"):
            try:
                sent_msg = await core.send_v2(interaction.channel, content=msg, embed=ctrl_view.build_embed(), view=ctrl_view)
                player.control_message = sent_msg
                if getattr(sent_msg, "id", None):
                    player._last_control_message_id = int(sent_msg.id)
                    player._schedule_persist_247()
            except Exception:
                pass
        await interaction.followup.send(f"🎶 **{first_t['title']}** 재생을 시작했습니다!", ephemeral=True)


class VoiceQueueView(core.SafeView):
    """현재 음성채널 재생 대기열 전체 조회·우선 예약·곡 제거·중복 정리·플리 저장 인터랙티브 매니저"""
    _v2_hero_cta = ("play_selected_btn",)
    _v2_collapsible_mode = "all"
    _v2_collapsible_keep_open = 1
    _v2_overflow_menus = (
        {
            "row": 0,
            "groups": (
                ("🛠️ 대기열 관리", ("shuffle_btn", "dedup_btn", "move_next_btn", "save_pl_btn", "remove_selected_btn")),
            ),
        },
    )
    _v2_overflow_descriptions = {
        "shuffle_btn": "대기열 곡 순서를 무작위로 섞습니다.",
        "dedup_btn": "대기열에 중복 등록된 곡을 정리합니다.",
        "move_next_btn": "선택한 곡을 바로 다음 순서로 예약합니다.",
        "save_pl_btn": "현재 대기열을 플레이리스트로 저장합니다.",
        "remove_selected_btn": "선택한 곡을 대기열에서 제거합니다.",
    }

    def __init__(self, player: Optional[GuildVoicePlaylistPlayer] = None, page: int = 0):
        super().__init__(timeout=300)
        self.player = player
        self.items_per_page = 10
        self.current_page = max(0, int(page or 0))
        self.selected_idx: Optional[int] = None
        self.update_components()

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if not await super().interaction_check(interaction):
            return False
        if self.player is None and interaction.guild is not None:
            self.player = get_voice_player(interaction.client, interaction.guild)
        can_ctrl, ctrl_err = _can_control_voice_player(interaction.user, interaction.guild)
        if not can_ctrl:
            await core.safe_send_response(interaction, ctrl_err, ephemeral=True)
            return False
        return True

    @property
    def max_page(self) -> int:
        total = len(self.player.tracks) if self.player else 0
        if total <= 0:
            return 0
        return (total - 1) // self.items_per_page

    def update_components(self):
        tracks = self.player.tracks if self.player else []
        total = len(tracks)
        self.current_page = max(0, min(self.current_page, self.max_page))
        self.prev_page_btn.disabled = (self.current_page <= 0)
        self.next_page_btn.disabled = (self.current_page >= self.max_page)
        self.page_ind_btn.label = f"{self.current_page + 1}/{self.max_page + 1}"
        self.shuffle_btn.disabled = (total <= 1)
        self.dedup_btn.disabled = (total <= 1)
        self.save_pl_btn.disabled = (total <= 0)

        start_i = self.current_page * self.items_per_page
        page_slice = tracks[start_i:start_i + self.items_per_page]
        cur_idx = self.player.current_index if self.player else -1

        if not page_slice:
            self.track_pick_select.options = [discord.SelectOption(label="대기열이 비어 있습니다", value="NONE")]
            self.track_pick_select.disabled = True
            self.selected_idx = None
        else:
            opts = []
            for offset, trk in enumerate(page_slice):
                real_idx = start_i + offset
                is_cur = (real_idx == cur_idx)
                prefix = "▶" if is_cur else f"#{real_idx + 1:02d}"
                p_em = "🔊" if is_cur else core.PLAYLIST_PLATFORMS.get(trk.get("platform", "YouTube"), core.PLAYLIST_PLATFORMS["YouTube"])["emoji"]
                opts.append(discord.SelectOption(
                    label=f"{prefix} {str(trk.get('title') or '제목 없음')}"[:80],
                    value=str(real_idx),
                    description=str(trk.get("artist") or "-")[:80],
                    emoji=p_em,
                    default=(self.selected_idx == real_idx),
                ))
            self.track_pick_select.options = opts
            self.track_pick_select.disabled = False
            if self.selected_idx is not None and not (start_i <= self.selected_idx < start_i + len(page_slice)):
                self.selected_idx = None

        has_sel = self.selected_idx is not None and 0 <= self.selected_idx < total
        sel_is_cur = has_sel and (self.selected_idx == cur_idx)
        self.play_selected_btn.disabled = not has_sel
        self.move_next_btn.disabled = (not has_sel) or sel_is_cur
        self.remove_selected_btn.disabled = (not has_sel) or sel_is_cur

    def build_embed(self) -> discord.Embed:
        self.update_components()
        if not self.player or not self.player.tracks:
            return discord.Embed(
                title="📜 실시간 재생 대기열",
                description="📭 현재 대기열에 등록된 곡이 없습니다.\n`[➕ 곡 추가]` 버튼으로 바로 곡을 추가해 보세요!",
                color=discord.Color.dark_grey(),
                timestamp=datetime.datetime.now(core.KST),
            )

        tracks = self.player.tracks
        total = len(tracks)
        cur_idx = self.player.current_index
        start_i = self.current_page * self.items_per_page
        page_slice = tracks[start_i:start_i + self.items_per_page]

        known_sec = sum(int(t.get("duration") or 0) for t in tracks if isinstance(t, dict))
        dur_hint = f" · ⏱️ 확인된 총 길이 `{_format_duration_mmss(known_sec)}`" if known_sec > 0 else ""

        lines = []
        for offset, trk in enumerate(page_slice):
            real_idx = start_i + offset
            is_cur = (real_idx == cur_idx)
            is_sel = (self.selected_idx == real_idx)
            t_em = core.PLAYLIST_PLATFORMS.get(trk.get("platform", "YouTube"), core.PLAYLIST_PLATFORMS["YouTube"])["emoji"]
            title_s = str(trk.get("title") or "제목 없음")[:48]
            artist_s = str(trk.get("artist") or "-")[:24]
            cached_tag = " ⚡" if (not is_cur and core.has_cached_voice_stream(trk)) else ""
            if is_cur:
                lines.append(f"🔊 **`#{real_idx + 1:02d}` {title_s}** — `{artist_s}` *(재생 중)*")
            elif is_sel:
                lines.append(f"👉 **`#{real_idx + 1:02d}` {t_em} {title_s}** — `{artist_s}`{cached_tag} *(선택됨)*")
            else:
                lines.append(f"`#{real_idx + 1:02d}` {t_em} **{title_s}** — `{artist_s}`{cached_tag}")

        embed = discord.Embed(
            title=f"📜 [{self.player.playlist_emoji} {self.player.playlist_name}] 실시간 대기열"[:256],
            description=(
                f"🎶 **현재 순번:** `{cur_idx + 1} / {total}곡`{dur_hint}\n"
                "아래 드롭다운에서 곡을 선택해 **바로 재생 · 다음곡 우선예약 · 대기열 제거**할 수 있습니다.\n\n"
                + "\n".join(lines)
            )[:4096],
            color=discord.Color.from_rgb(88, 101, 242),
            timestamp=datetime.datetime.now(core.KST),
        )
        embed.set_footer(text=f"페이지 {self.current_page + 1} / {self.max_page + 1} • ⚡ 표시는 스트림 사전 캐시 완료 트랙")
        return embed

    @discord.ui.button(label="◀ 이전", style=discord.ButtonStyle.secondary, row=0)
    async def prev_page_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        self.current_page = max(0, self.current_page - 1)
        await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)

    @discord.ui.button(label="1/1", style=discord.ButtonStyle.secondary, disabled=True, row=0)
    async def page_ind_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        await core.safe_defer(interaction)

    @discord.ui.button(label="다음 ▶", style=discord.ButtonStyle.secondary, row=0)
    async def next_page_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        self.current_page = min(self.max_page, self.current_page + 1)
        await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)

    @discord.ui.button(label="🔀 셔플", style=discord.ButtonStyle.secondary, row=0)
    async def shuffle_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not self.player or len(self.player.tracks) <= 1:
            await core.safe_defer(interaction)
            return
        async with self.player._skip_lock:
            cur_track = self.player.current_track
            rest = [t for i, t in enumerate(self.player.tracks) if i != self.player.current_index]
            random.shuffle(rest)
            self.player.tracks = ([cur_track] if cur_track else []) + rest
            self.player.current_index = 0
            self.player._schedule_persist_247()
            self.player._schedule_prefetch_next(self.player._play_generation)
        self.current_page = 0
        self.selected_idx = None
        await self.player.refresh_control_panel()
        await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)

    @discord.ui.button(label="🧹 중복정리", style=discord.ButtonStyle.secondary, row=0)
    async def dedup_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not self.player:
            await core.safe_defer(interaction)
            return
        removed = await self.player.deduplicate_queue()
        self.selected_idx = None
        if removed > 0:
            await self.player.refresh_control_panel()
        await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)
        await interaction.followup.send(
            f"🧹 중복 곡 `{removed}곡`을 대기열에서 정리했습니다!" if removed > 0 else "✨ 대기열에 중복된 곡이 없습니다.",
            ephemeral=True,
        )

    @discord.ui.select(placeholder="🎵 관리할 대기열 곡을 선택하세요...", row=1, options=[discord.SelectOption(label="선택", value="NONE")])
    async def track_pick_select(self, interaction: discord.Interaction, select: discord.ui.Select):
        val = select.values[0]
        self.selected_idx = int(val) if val.isdigit() else None
        await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)

    @discord.ui.button(label="▶️ 바로재생", style=discord.ButtonStyle.success, row=2)
    async def play_selected_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not self.player or self.selected_idx is None:
            await core.safe_defer(interaction)
            return
        await core.safe_defer(interaction)
        await self.player.skip_to(self.selected_idx)
        self.selected_idx = None
        await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)

    @discord.ui.button(label="⚡ 다음곡예약", style=discord.ButtonStyle.primary, row=2)
    async def move_next_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not self.player or self.selected_idx is None:
            await core.safe_defer(interaction)
            return
        moved = await self.player.move_track_next(self.selected_idx)
        self.selected_idx = None
        if moved:
            await self.player.refresh_control_panel()
        await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)

    @discord.ui.button(label="🗑️ 곡제거", style=discord.ButtonStyle.danger, row=2)
    async def remove_selected_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not self.player or self.selected_idx is None:
            await core.safe_defer(interaction)
            return
        removed = await self.player.remove_track(self.selected_idx)
        self.selected_idx = None
        if removed:
            await self.player.refresh_control_panel()
        await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)

    @discord.ui.button(label="➕ 곡추가", style=discord.ButtonStyle.secondary, row=2)
    async def add_quick_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        await core.safe_send_modal(interaction, VoiceQuickPlayModal(self.player))

    @discord.ui.button(label="💾 플리저장", style=discord.ButtonStyle.secondary, row=2)
    async def save_pl_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not self.player or not self.player.tracks:
            await core.safe_send_response(interaction, "📭 저장할 대기열 곡이 없습니다.", ephemeral=True)
            return
        await core.safe_defer(interaction, ephemeral=True)
        tracks_copy = [core.normalize_playlist_track(t) for t in self.player.tracks[:100]]
        pl_name = f"{self.player.playlist_name[:30]} (저장본)"
        pl_emoji = self.player.playlist_emoji or "🎧"
        pl_plat = self.player.playlist_platform or "YouTube"
        today_s = core.get_today_str()

        def _save_queue_as_pl(data: dict):
            prof = core.ensure_user_profile(data, interaction.user.id, interaction.user.display_name)
            pls = core.ensure_user_playlists(prof, interaction.user.display_name)
            if len(pls) >= 20:
                return core.skip_save((False, 0))
            new_pl = {
                "id": f"pl_{int(time.time())}_{random.randint(100, 999)}",
                "name": pl_name,
                "desc": "음성채널 실시간 대기열에서 저장한 플레이리스트 ✨",
                "emoji": pl_emoji,
                "platform": pl_plat,
                "tracks": tracks_copy,
                "likes": [],
                "share_count": 0,
                "created_at": today_s,
                "updated_at": today_s,
            }
            pls.append(new_pl)
            return True, len(tracks_copy)

        ok, cnt = await core.async_mutate_data(_save_queue_as_pl)
        if not ok:
            await interaction.followup.send("❌ 플레이리스트는 1인당 최대 **20개**까지만 생성할 수 있습니다.", ephemeral=True)
            return
        await interaction.followup.send(
            f"💾 현재 대기열 `{cnt}곡`을 새 플레이리스트 **`{pl_emoji} {pl_name}`** 이름으로 저장했습니다!",
            ephemeral=True,
        )


class VoicePlayerControlView(core.SafeView):
    """
    음성채널 실시간 플레이리스트 자동재생 리모컨 대시보드 뷰.
    - 순번대로 자동 실행되는 현재 곡 정보, 실시간 진행 바, 음향 프리셋, 다음 곡 캐시 상태, Up Next 표시
    - Row 0: [이전] [일시정지/다시재생] [다음] [처음] [퇴장]
    - Row 1: [반복모드] [셔플] [곡추가] [대기열] [담기]
    - Row 2: 원하는 순번의 곡으로 즉시 점프하는 드롭다운
    - Row 3: [-15%] [+15%] [배속] [음향] [취침]
    - Row 4: [헤드셋] [재연결] [24/7] [새로고침]
    """
    _v2_hero_cta = ("pause_resume_btn",)
    _v2_collapsible_mode = "all"
    _v2_collapsible_keep_open = 1
    _v2_overflow_menus = (
        {
            "row": 1,
            "groups": (
                (
                    "🛠️ 세션·저장 관리",
                    (
                        "grab_current_track_btn",
                        "sleep_timer_btn",
                        "toggle_deaf_btn",
                        "refresh_audio_btn",
                        "toggle_247_btn",
                        "refresh_panel_btn",
                    ),
                ),
            ),
        },
    )
    _v2_overflow_descriptions = {
        "grab_current_track_btn": "현재 재생 중인 곡을 내 플레이리스트에 담습니다.",
        "sleep_timer_btn": "일정 시간 후 자동으로 재생을 종료합니다.",
        "toggle_deaf_btn": "봇의 헤드셋(듣기) 상태를 전환합니다.",
        "refresh_audio_btn": "음성 연결 및 오디오 스트림을 재연결합니다.",
        "toggle_247_btn": "24시간 음성채널 상주 모드를 전환합니다.",
        "refresh_panel_btn": "리모컨 패널 상태를 새로고침합니다.",
    }
    def __init__(self, player: Optional[GuildVoicePlaylistPlayer] = None):
        super().__init__(timeout=None)
        self.player = player
        self.update_components()

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if not await super().interaction_check(interaction):
            return False
        if self.player is None and interaction.guild is not None:
            self.player = get_voice_player(interaction.client, interaction.guild)
        guild_obj = getattr(self.player, "guild", None) or interaction.guild
        vc = getattr(guild_obj, "voice_client", None)
        is_owner = await _is_bot_owner(interaction.client, interaction.user)
        if not vc or not vc.channel:
            if is_owner and self.player and getattr(self.player, "stay_247", False):
                return True
            await core.safe_send_response(interaction, "❌ 봇이 현재 음성채널에 연결되어 있지 않습니다.", ephemeral=True)
            return False
        msg_obj = getattr(interaction, "message", None)
        is_ephem_msg = bool(getattr(getattr(msg_obj, "flags", None), "ephemeral", False))
        if is_owner:
            if self.player and msg_obj and not is_ephem_msg:
                self.player.control_message = msg_obj
            return True
        if not interaction.user.voice or interaction.user.voice.channel != vc.channel:
            await core.safe_send_response(
                interaction,
                f"❌ 봇과 동일한 음성채널(**{vc.channel.name}**)에 접속 중인 유저만 리모컨을 조작할 수 있습니다!",
                ephemeral=True
            )
            return False
        if self.player and msg_obj and not is_ephem_msg:
            self.player.control_message = msg_obj
        return True

    def update_components(self):
        if not self.player:
            self.jump_select.options = [discord.SelectOption(label="재생 대기열이 비어 있습니다", value="NONE")]
            self.jump_select.disabled = True
            return
        guild_obj = getattr(self.player, "guild", None)
        vc = getattr(guild_obj, "voice_client", None)
        connected = bool(vc and vc.is_connected())
        has_tracks = len(self.player.tracks) > 0
        stay_247 = bool(getattr(self.player, "stay_247", False))

        self.prev_track_btn.disabled = not (connected and has_tracks)
        self.pause_resume_btn.disabled = not (connected and has_tracks)
        self.next_track_btn.disabled = not (connected and has_tracks)
        self.rewind_btn.disabled = not (connected and has_tracks)
        self.stop_btn.disabled = not connected

        if self.player.is_paused_flag:
            self.pause_resume_btn.label = "다시재생"
            self.pause_resume_btn.style = discord.ButtonStyle.success
        else:
            self.pause_resume_btn.label = "일시정지"
            self.pause_resume_btn.style = discord.ButtonStyle.primary

        loop_labels = {
            "all": ("전곡", discord.ButtonStyle.success),
            "one": ("1곡", discord.ButtonStyle.primary),
            "off": ("반복끔", discord.ButtonStyle.secondary),
        }
        lbl, st = loop_labels.get(self.player.loop_mode, loop_labels["all"])
        self.loop_btn.label = lbl
        self.loop_btn.style = st

        self.shuffle_queue_btn.disabled = not (connected and len(self.player.tracks) > 1)
        self.quick_add_btn.disabled = not connected
        self.queue_view_btn.disabled = not has_tracks
        self.grab_current_track_btn.disabled = not has_tracks

        self.vol_down_btn.label = "-15%"
        self.vol_up_btn.label = "+15%"
        self.vol_down_btn.disabled = not connected
        self.vol_up_btn.disabled = not connected

        if self.player.sleep_until_ts and self.player.sleep_until_ts > time.time():
            rem_min = max(1, int((self.player.sleep_until_ts - time.time()) // 60) + 1)
            self.sleep_timer_btn.label = f"{rem_min}분"
            self.sleep_timer_btn.style = discord.ButtonStyle.primary
        else:
            self.sleep_timer_btn.label = "취침"
            self.sleep_timer_btn.style = discord.ButtonStyle.secondary

        # 트랙 점프 드롭다운 (현재 순번 주변 최대 15곡 표시 · Discord 컴포넌트 6,000B 한도 준수)
        if not has_tracks:
            self.jump_select.options = [discord.SelectOption(label="재생 대기열이 비어 있습니다", value="NONE")]
            self.jump_select.disabled = True
        else:
            opts = []
            total = len(self.player.tracks)
            start_i = max(0, min(self.player.current_index - 4, max(0, total - 15)))
            end_i = min(total, start_i + 15)
            for idx in range(start_i, end_i):
                t = self.player.tracks[idx]
                is_cur = (idx == self.player.current_index)
                prefix = "▶" if is_cur else f"#{idx + 1:02d}"
                t_plat = t.get("platform", "YouTube")
                t_emoji = "🔊" if is_cur else core.PLAYLIST_PLATFORMS.get(t_plat, core.PLAYLIST_PLATFORMS["YouTube"])["emoji"]
                opts.append(discord.SelectOption(
                    label=f"{prefix} {t.get('title', '제목 없음')}"[:24],
                    value=str(idx),
                    description=f"{t.get('artist', '-')}"[:14],
                    emoji=t_emoji,
                    default=is_cur
                ))
            self.jump_select.options = opts
            self.jump_select.disabled = not connected
            self.jump_select.placeholder = f"🎵 곡 이동 ({self.player.current_index + 1}/{total})"

        # Row 3: 음량/배속/음향효과/취침예약
        speed = getattr(self.player, "playback_speed", 1.0)
        self.speed_toggle_btn.label = f"{speed}x"
        self.speed_toggle_btn.style = discord.ButtonStyle.primary if abs(speed - 1.0) > 0.01 else discord.ButtonStyle.secondary
        self.speed_toggle_btn.disabled = not connected

        f_key = getattr(self.player, "audio_filter", "off")
        f_info = VOICE_AUDIO_FILTERS.get(f_key, VOICE_AUDIO_FILTERS["off"])
        self.eq_filter_btn.label = f_info.get("short", f_info["label"])
        self.eq_filter_btn.style = discord.ButtonStyle.primary if f_key != "off" else discord.ButtonStyle.secondary
        self.eq_filter_btn.disabled = not connected

        # Row 4: 헤드셋/재연결/24/7 상주 모드/새로고침
        self.toggle_deaf_btn.disabled = not connected
        if self.player.deaf_mode:
            self.toggle_deaf_btn.label = "헤드셋끔"
            self.toggle_deaf_btn.style = discord.ButtonStyle.secondary
        else:
            self.toggle_deaf_btn.label = "헤드셋켬"
            self.toggle_deaf_btn.style = discord.ButtonStyle.success
        self.refresh_audio_btn.disabled = not connected
        self.refresh_panel_btn.disabled = not connected

        self.toggle_247_btn.label = "24/7 ON" if stay_247 else "24/7"
        self.toggle_247_btn.style = discord.ButtonStyle.success if stay_247 else discord.ButtonStyle.secondary
        self.toggle_247_btn.disabled = not (connected or stay_247)

    def build_embed(self) -> discord.Embed:
        self.update_components()
        if not self.player:
            return discord.Embed(
                title="⏹️ 음성채널 재생 종료",
                description="음성채널 재생 세션이 종료되었습니다.",
                color=discord.Color.dark_grey(),
                timestamp=datetime.datetime.now(core.KST),
            )
        guild_obj = getattr(self.player, "guild", None)
        vc = getattr(guild_obj, "voice_client", None)
        connected = bool(vc and vc.is_connected())
        vc_name = vc.channel.name if (connected and vc.channel) else "연결 종료됨"
        p_meta = core.PLAYLIST_PLATFORMS.get(self.player.playlist_platform, core.PLAYLIST_PLATFORMS["YouTube"])
        r, g, b = p_meta["color"]

        cur_t = self.player.current_track
        total_cnt = len(self.player.tracks)
        cur_num = self.player.current_index + 1 if cur_t else 0
        vol_pct = int(round(self.player.volume * 100))
        loop_desc = {"all": "🔁 전곡 순환", "one": "🔂 1곡 반복", "off": "➡️ 1회 완주"}.get(self.player.loop_mode, "🔁 전곡 순환")
        deaf_badge = "🎧 **헤드셋:** `끄기 (차단 On)`" if self.player.deaf_mode else "🎧 **헤드셋:** `켜기 (차단 Off)`"
        speed = getattr(self.player, "playback_speed", 1.0)
        speed_badge = f"⚡ **배속:** `{speed}x`" if abs(speed - 1.0) > 0.01 else "⚡ **배속:** `1.0x`"
        f_key = getattr(self.player, "audio_filter", "off")
        f_info = VOICE_AUDIO_FILTERS.get(f_key, VOICE_AUDIO_FILTERS["off"])
        filter_badge = f"🎛️ **음향:** `{f_info['emoji']} {f_info['label']}`"
        stay_247 = bool(getattr(self.player, "stay_247", False))
        mode_247_line = "\n• 📻 **24/7 상주 모드:** `ON` *(👑 봇주 전용 · 무인 유지 · 재시작 자동 이어재생)*" if stay_247 else ""

        if not connected or not cur_t:
            embed = discord.Embed(
                title=f"⏹️ [{self.player.playlist_name}] 음성채널 재생 종료",
                description="음성채널 재생이 종료되었습니다."
                + ("\n\n📻 **24/7 상주 모드가 켜져 있습니다.** 잠시 후 자동으로 원래 플레이리스트로 재접속합니다." if stay_247 else ""),
                color=discord.Color.dark_grey(),
                timestamp=datetime.datetime.now(core.KST)
            )
            return embed

        t_norm = core.normalize_playlist_track(cur_t)
        s_meta = self.player.current_stream_meta or {}
        dur_sec = int(s_meta.get("duration") or cur_t.get("duration") or t_norm.get("duration") or 0)
        is_live = bool(s_meta.get("is_live"))
        is_playing_now = bool(self.player.is_playing_flag)
        elapsed_sec = self.player.get_elapsed_seconds()
        progress_line = _build_progress_bar(
            elapsed_sec,
            dur_sec,
            is_paused=self.player.is_paused_flag,
            is_live=is_live,
            is_playing=is_playing_now,
        )
        rem_wall = self.player.get_remaining_wall_seconds()
        live_countdown = f"  ·  ⏳ 종료 <t:{int(time.time() + rem_wall)}:R>" if (rem_wall is not None and rem_wall > 0) else ""
        if self.player.is_paused_flag:
            status_badge = "⏸️ **일시정지 중**"
        elif not is_playing_now:
            status_badge = "⚠️ **재생 중단됨**"
        else:
            status_badge = "🟢 **실시간 재생 중**"

        err_line = ""
        last_err_txt = str(getattr(self.player, "_last_playback_error", "") or "").strip()
        if not is_playing_now and last_err_txt:
            safe_last_err = re.sub(r"https?://\S+", "<stream_url>", core.redact_secrets(last_err_txt)).replace("`", "'").strip()
            err_line = f"\n• ⚠️ **오류 사유:** `{safe_last_err[:120]}`"

        sleep_str = ""
        if self.player.sleep_until_ts and self.player.sleep_until_ts > time.time():
            rem_m = max(1, int((self.player.sleep_until_ts - time.time()) // 60) + 1)
            sleep_str = f"  |  🌙 **취침예약:** `{rem_m}분 후`"

        nxt_idx = self.player._peek_next_index()
        prefetch_badge = ""
        if nxt_idx is not None and nxt_idx != self.player.current_index and 0 <= nxt_idx < total_cnt:
            if core.has_cached_voice_stream(self.player.tracks[nxt_idx]):
                prefetch_badge = "  |  ⚡ **다음 곡:** `사전 준비 완료`"

        embed = discord.Embed(
            title=f"🔊 [{vc_name}] {self.player.playlist_emoji} {self.player.playlist_name} — 자동재생 리모컨"[:256],
            description=(
                f"{status_badge}{live_countdown}  ·  **순번 `{cur_num:02d} / {total_cnt:02d}번 곡`**  ·  {deaf_badge}\n\n"
                f"### 🎶 [{t_norm['title']}]({t_norm['url']})\n"
                f"{progress_line}\n"
                f"• 🎤 **아티스트:** `{t_norm['artist']}`  |  🔊 **볼륨:** `{vol_pct}%`  |  {speed_badge}\n"
                f"• 🔁 **반복:** `{loop_desc}`  |  {filter_badge}{sleep_str}{prefetch_badge}{mode_247_line}{err_line}\n"
                f"• 🔗 **원본 바로가기:** [📺YouTube]({t_norm['yt_url']}) · [🟢Spotify]({t_norm['sp_url']}) · [☁️SoundCloud]({t_norm['sc_url']})"
            ),
            color=discord.Color.from_rgb(r, g, b),
            timestamp=datetime.datetime.now(core.KST)
        )

        # 다음 순번 대기열 미리보기 (Up Next)
        upcoming_lines = []
        for offset in range(1, min(6, total_cnt)):
            u_idx = self.player.current_index + offset
            if u_idx >= total_cnt:
                if self.player.loop_mode == "all" or stay_247:
                    u_idx = u_idx % total_cnt
                else:
                    break
            nt = self.player.tracks[u_idx]
            nt_emoji = core.PLAYLIST_PLATFORMS.get(nt.get("platform", "YouTube"), core.PLAYLIST_PLATFORMS["YouTube"])["emoji"]
            c_mark = " ⚡" if core.has_cached_voice_stream(nt) else ""
            upcoming_lines.append(f"`#{u_idx + 1:02d}.` {nt_emoji} **{nt.get('title', '제목 없음')}** — `{nt.get('artist', '-')}`{c_mark}")

        if upcoming_lines:
            embed.add_field(
                name=f"⏭️ 다음 자동재생 순번 대기열 (총 {total_cnt}곡)",
                value="\n".join(upcoming_lines)[:1024],
                inline=False
            )
        else:
            embed.add_field(
                name="⏭️ 다음 자동재생 순번 대기열",
                value="현재 곡이 마지막 순번입니다." if (self.player.loop_mode == "off" and not stay_247) else "단일 곡 반복 재생 중입니다.",
                inline=False
            )

        thumb = s_meta.get("image") or t_norm.get("image")
        if thumb:
            embed.set_thumbnail(url=thumb)

        live_footer_tag = "🟢 실시간 자동갱신(5초) • " if (self.player.live_panel_enabled and is_playing_now and not self.player.is_paused_flag) else ""
        embed.set_footer(text=f"{live_footer_tag}플리: {self.player.playlist_owner_name} • 💡 소리가 안 들릴 땐 봇 우클릭 > [사용자 음량 100%] 확인 • {core.MUSIC_COPYRIGHT_DISCLAIMER}")
        return embed

    # Row 0: 핵심 재생 컨트롤 (이전 / 일시정지 / 다음 / 처음 / 퇴장)
    @discord.ui.button(label="이전", style=discord.ButtonStyle.secondary, row=0)
    async def prev_track_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        await core.safe_defer(interaction)
        new_idx = (self.player.current_index - 1) % max(1, len(self.player.tracks))
        await self.player.skip_to(new_idx, refresh_panel=False)
        try:
            await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)
        except Exception:
            pass

    @discord.ui.button(label="일시정지", style=discord.ButtonStyle.primary, row=0)
    async def pause_resume_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        await core.safe_defer(interaction)
        await self.player.toggle_pause()
        try:
            await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)
        except Exception:
            pass

    @discord.ui.button(label="다음", style=discord.ButtonStyle.secondary, row=0)
    async def next_track_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        await core.safe_defer(interaction)
        new_idx = (self.player.current_index + 1) % max(1, len(self.player.tracks))
        await self.player.skip_to(new_idx, refresh_panel=False)
        try:
            await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)
        except Exception:
            pass

    @discord.ui.button(label="처음", style=discord.ButtonStyle.secondary, row=0)
    async def rewind_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        await core.safe_defer(interaction)
        await self.player.seek_to_seconds(0, refresh_panel=False)
        try:
            await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)
        except Exception:
            pass

    @discord.ui.button(label="퇴장", style=discord.ButtonStyle.danger, row=0)
    async def stop_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        if getattr(self.player, "stay_247", False) and not await _is_bot_owner(interaction.client, interaction.user):
            await core.safe_send_response(
                interaction,
                "🔒 현재 **👑 봇 주인이 24/7 상주 모드**를 켜두어 일반 멤버는 퇴장시킬 수 없습니다.",
                ephemeral=True,
            )
            return
        await core.safe_defer(interaction)
        await self.player.stop_and_disconnect(clear_247=True)
        try:
            await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)
        except Exception:
            pass

    # Row 1: 재생 모드 & 대기열 편의 기능 (전곡 / 셔플 / 곡추가 / 대기열 / 담기)
    @discord.ui.button(label="전곡", style=discord.ButtonStyle.success, row=1)
    async def loop_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        order = ["all", "one"] if getattr(self.player, "stay_247", False) else ["all", "one", "off"]
        cur = self.player.loop_mode
        self.player.loop_mode = order[(order.index(cur) + 1) % len(order)] if cur in order else "all"
        self.player._schedule_persist_247()
        self.player._schedule_prefetch_next(self.player._play_generation)
        try:
            await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)
        except Exception:
            pass

    @discord.ui.button(label="셔플", style=discord.ButtonStyle.secondary, row=1)
    async def shuffle_queue_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        async with self.player._skip_lock:
            if len(self.player.tracks) > 1:
                cur_track = self.player.current_track
                rest = [t for i, t in enumerate(self.player.tracks) if i != self.player.current_index]
                random.shuffle(rest)
                self.player.tracks = ([cur_track] if cur_track else []) + rest
                self.player.current_index = 0
                self.player._schedule_persist_247()
                self.player._schedule_prefetch_next(self.player._play_generation)
        await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)

    @discord.ui.button(label="곡추가", style=discord.ButtonStyle.primary, row=1)
    async def quick_add_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        if getattr(self.player, "stay_247", False) and not await _is_bot_owner(interaction.client, interaction.user):
            await core.safe_send_response(
                interaction,
                "🔒 현재 **👑 봇 주인이 24/7 상주 모드**를 켜두어 일반 멤버는 대기열에 곡을 추가할 수 없습니다.",
                ephemeral=True,
            )
            return
        await core.safe_send_modal(interaction, VoiceQuickPlayModal(self.player))

    @discord.ui.button(label="대기열", style=discord.ButtonStyle.secondary, row=1)
    async def queue_view_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        cur_page = self.player.current_index // 10 if self.player else 0
        q_view = VoiceQueueView(self.player, page=cur_page)
        await core.safe_send_response(interaction, embed=q_view.build_embed(), view=q_view, ephemeral=True)

    @discord.ui.button(label="담기", style=discord.ButtonStyle.success, row=1)
    async def grab_current_track_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        cur_t = self.player.current_track
        if not cur_t:
            await core.safe_send_response(interaction, "❌ 현재 재생 중인 곡이 없습니다.", ephemeral=True)
            return
        await core.safe_defer(interaction, ephemeral=True)
        norm_t = core.normalize_playlist_track(cur_t)

        def _grab_track(data: dict):
            prof = core.ensure_user_profile(data, interaction.user.id, interaction.user.display_name)
            my_pls = core.ensure_user_playlists(prof, interaction.user.display_name)
            my_pl = my_pls[0]
            t_em = my_pl.get("emoji", "🎧")
            t_nm = my_pl.get("name", "플레이리스트")
            if len(my_pl.get("tracks", [])) >= 100:
                return core.skip_save(("full", t_em, t_nm))
            if any(t.get("title") == norm_t["title"] and t.get("artist") == norm_t["artist"] for t in my_pl["tracks"]):
                return core.skip_save(("dup", t_em, t_nm))
            my_pl["tracks"].append(copy.deepcopy(norm_t))
            my_pl["updated_at"] = core.get_today_str()
            return "ok", t_em, t_nm

        status, t_em, t_nm = await core.async_mutate_data(_grab_track)
        if status == "full":
            await interaction.followup.send(f"❌ 내 플레이리스트(`{t_em} {t_nm}`)가 최대 곡 수(100곡)에 도달했습니다.", ephemeral=True)
            return
        if status == "dup":
            await interaction.followup.send(f"ℹ️ **{norm_t['title']}** 곡은 이미 `{t_em} {t_nm}`에 들어있습니다!", ephemeral=True)
            return
        await interaction.followup.send(
            f"💿 현재 재생 중인 **{norm_t['title']}** — `{norm_t['artist']}` 곡을 내 `{t_em} {t_nm}`에 저장했습니다!",
            ephemeral=True
        )

    # Row 2: 원하는 순번의 곡으로 즉시 점프하는 드롭다운
    @discord.ui.select(placeholder="🎵 곡 순번 바로 이동...", row=2, options=[discord.SelectOption(label="곡 선택", value="0")])
    async def jump_select(self, interaction: discord.Interaction, select: discord.ui.Select):
        val = select.values[0]
        if val == "NONE" or not val.isdigit():
            await core.safe_defer(interaction)
            return
        await core.safe_defer(interaction)
        await self.player.skip_to(int(val), refresh_panel=False)
        try:
            await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)
        except Exception:
            pass

    # Row 3: 음량 조절 & 재생 배속 & 음향효과 & 취침
    @discord.ui.button(label="-15%", style=discord.ButtonStyle.secondary, row=3)
    async def vol_down_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        self.player.adjust_volume(-0.15)
        await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)

    @discord.ui.button(label="+15%", style=discord.ButtonStyle.secondary, row=3)
    async def vol_up_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        self.player.adjust_volume(+0.15)
        await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)

    @discord.ui.button(label="1.0x", style=discord.ButtonStyle.secondary, row=3)
    async def speed_toggle_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        await core.safe_defer(interaction)
        speeds = [1.0, 1.25, 1.5, 1.75, 2.0, 0.5, 0.75]
        cur = getattr(self.player, "playback_speed", 1.0)
        try:
            nxt_idx = (speeds.index(cur) + 1) % len(speeds)
        except ValueError:
            nxt_idx = 0
        nxt_speed = speeds[nxt_idx]
        await self.player.set_playback_speed(nxt_speed, refresh_panel=False)
        try:
            await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)
        except Exception:
            pass

    @discord.ui.button(label="원음", style=discord.ButtonStyle.secondary, row=3)
    async def eq_filter_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        await core.safe_defer(interaction)
        cur_f = getattr(self.player, "audio_filter", "off")
        try:
            nxt_idx = (VOICE_AUDIO_FILTER_ORDER.index(cur_f) + 1) % len(VOICE_AUDIO_FILTER_ORDER)
        except ValueError:
            nxt_idx = 0
        await self.player.set_audio_filter(VOICE_AUDIO_FILTER_ORDER[nxt_idx], refresh_panel=False)
        try:
            await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)
        except Exception:
            pass

    @discord.ui.button(label="취침", style=discord.ButtonStyle.secondary, row=3)
    async def sleep_timer_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        if getattr(self.player, "stay_247", False) and not await _is_bot_owner(interaction.client, interaction.user):
            await core.safe_send_response(
                interaction,
                "🔒 현재 **👑 봇 주인이 24/7 상주 모드**를 켜두어 일반 멤버는 취침 타이머를 설정할 수 없습니다.",
                ephemeral=True,
            )
            return
        # 클릭 시 0분(해제) -> 15분 -> 30분 -> 60분 순환
        now_ts = time.time()
        rem = (self.player.sleep_until_ts - now_ts) / 60.0 if (self.player.sleep_until_ts and self.player.sleep_until_ts > now_ts) else 0
        if rem <= 0:
            next_min = 15
        elif rem <= 16:
            next_min = 30
        elif rem <= 31:
            next_min = 60
        else:
            next_min = 0
        self.player.set_sleep_timer(next_min)
        await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)

    # Row 4: 헤드셋(청각 차단) 토글, 오디오 재연결(캐시 갱신), 24/7 상주 모드(봇주 전용), 새로고침
    @discord.ui.button(label="헤드셋끔", style=discord.ButtonStyle.secondary, row=4)
    async def toggle_deaf_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        await core.safe_defer(interaction)
        await self.player.toggle_deafen()
        try:
            await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)
        except Exception:
            pass

    @discord.ui.button(label="재연결", style=discord.ButtonStyle.primary, row=4)
    async def refresh_audio_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        await core.safe_defer(interaction)
        resume_sec = self.player.get_elapsed_seconds()
        await self.player.skip_to(self.player.current_index, seek_sec=resume_sec, bypass_cache=True, refresh_panel=False)
        try:
            await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)
        except Exception:
            pass

    @discord.ui.button(label="24/7", style=discord.ButtonStyle.secondary, row=4)
    async def toggle_247_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not await _is_bot_owner(interaction.client, interaction.user):
            await core.safe_send_response(
                interaction,
                "🚨 **권한 부족:** 24/7 상주 모드 ON/OFF는 **👑 봇 주인(소유자) 전용**입니다.",
                ephemeral=True,
            )
            return
        await core.safe_defer(interaction)
        if interaction.message and getattr(interaction.message, "id", None):
            self.player.control_message = interaction.message
            self.player._last_control_message_id = int(interaction.message.id)
        _ok, msg = await self.player.set_stay_247(not self.player.stay_247)
        try:
            await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)
        except Exception:
            pass
        try:
            await interaction.followup.send(msg, ephemeral=True)
        except Exception:
            pass

    @discord.ui.button(label="새로고침", style=discord.ButtonStyle.secondary, row=4)
    async def refresh_panel_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)


async def start_voice_playlist_from_interaction(
    interaction: discord.Interaction,
    owner: discord.abc.User,
    playlist_data: dict,
    start_index: int = 0
):
    """어느 뷰(스튜디오, 공유 카드, 상세 카드, 슬래시 명령어)에서든 원클릭으로 음성채널 자동재생을 시작하는 공통 헬퍼"""
    if not interaction.guild or not isinstance(interaction.user, discord.Member):
        await core.safe_send_response(interaction, "❌ 음성채널 자동재생은 서버(길드) 채널에서만 사용할 수 있습니다.", ephemeral=True)
        return

    voice_state = interaction.user.voice
    if not voice_state or not voice_state.channel:
        await core.safe_send_response(
            interaction,
            "🔊 먼저 **디스코드 음성채널**에 입장하신 뒤 버튼을 눌러주세요!\n*(유저님이 들어가 계신 음성채널로 봇이 찾아가서 1번 곡부터 순번대로 자동 재생합니다)*",
            ephemeral=True
        )
        return

    tracks = playlist_data.get("tracks", [])
    if not tracks:
        await core.safe_send_response(
            interaction,
            "⚠️ 플레이리스트에 수록된 곡이 없습니다! 먼저 `[➕ 곡 추가]`로 곡을 담은 뒤 자동재생을 실행해 주세요.",
            ephemeral=True
        )
        return

    player = get_voice_player(interaction.client, interaction.guild)
    if getattr(player, "stay_247", False):
        is_owner_fn = getattr(interaction.client, "is_bot_owner_user", None)
        is_owner = await is_owner_fn(interaction.user) if callable(is_owner_fn) else bool(
            core.BOT_OWNER_ID and interaction.user.id == core.BOT_OWNER_ID
        )
        if not is_owner:
            await core.safe_send_response(
                interaction,
                "🔒 현재 **봇 주인 전용 24시간 상주 라디오 모드**가 활성화되어 있어 재생 목록을 변경할 수 없습니다.",
                ephemeral=True,
            )
            return
    existing_vc = interaction.guild.voice_client
    if existing_vc and existing_vc.is_connected() and existing_vc.channel and existing_vc.channel.id != voice_state.channel.id:
        active_listeners = [m for m in existing_vc.channel.members if not m.bot]
        perms = getattr(interaction.user, "guild_permissions", None)
        is_admin = bool(perms and (perms.administrator or perms.manage_guild))
        if active_listeners and (existing_vc.is_playing() or getattr(player, "is_playing_flag", False)) and not is_admin:
            await core.safe_send_response(
                interaction,
                f"🔊 봇이 이미 **{existing_vc.channel.name}** 채널에서 다른 멤버들과 음악을 재생 중입니다. 같은 채널에 입장하거나 재생 종료 후 시도해 주세요!",
                ephemeral=True,
            )
            return

    await core.safe_defer(interaction)
    ok, msg = await player.start_playlist(
        voice_channel=voice_state.channel,
        text_channel=interaction.channel,
        owner=owner,
        playlist_data=playlist_data,
        start_index=start_index
    )
    if not ok:
        await interaction.followup.send(f"❌ **음성채널 재생 실패:** {msg}", ephemeral=True)
        return

    ctrl_view = VoicePlayerControlView(player)
    sent_msg = await core.send_v2(interaction.followup, content=msg, embed=ctrl_view.build_embed(), view=ctrl_view, wait=True)
    player.control_message = sent_msg
    if getattr(sent_msg, "id", None):
        player._last_control_message_id = int(sent_msg.id)
        player._schedule_persist_247()


async def start_voice_playlist_from_context(
    ctx: commands.Context,
    owner: discord.abc.User,
    playlist_data: dict,
    start_index: int = 0
):
    """접두사(Prefix) 명령어에서 음성채널 자동재생을 시작하는 공통 헬퍼"""
    if not ctx.guild or not isinstance(ctx.author, discord.Member):
        await core.send_v2(ctx, content="❌ 음성채널 자동재생은 서버 채널에서만 사용할 수 있습니다.")
        return

    voice_state = ctx.author.voice
    if not voice_state or not voice_state.channel:
        await core.send_v2(
            ctx,
            content="🔊 먼저 **디스코드 음성채널**에 입장하신 뒤 명령어를 입력해 주세요!\n*(유저님이 계신 음성채널로 봇이 찾아가서 1번 곡부터 순번대로 자동 재생합니다)*"
        )
        return

    tracks = playlist_data.get("tracks", [])
    if not tracks:
        await core.send_v2(
            ctx,
            content="⚠️ 플레이리스트에 수록된 곡이 없습니다! 먼저 곡을 담은 뒤 자동재생을 실행해 주세요."
        )
        return

    player = get_voice_player(ctx.bot, ctx.guild)
    ok, msg = await player.start_playlist(
        voice_channel=voice_state.channel,
        text_channel=ctx.channel,
        owner=owner,
        playlist_data=playlist_data,
        start_index=start_index
    )
    if not ok:
        await core.send_v2(ctx, content=f"❌ **음성채널 재생 실패:** {msg}")
        return

    ctrl_view = VoicePlayerControlView(player)
    sent_msg = await core.send_v2(ctx, content=msg, embed=ctrl_view.build_embed(), view=ctrl_view)
    player.control_message = sent_msg
    if getattr(sent_msg, "id", None):
        player._last_control_message_id = int(sent_msg.id)
        player._schedule_persist_247()


# ==========================================
# 📻 원클릭 분위기(무드) 음성 라디오 (6대 큐레이션 채널)
# ==========================================
MOOD_RADIO_STATIONS: list[dict] = [
    {
        "key": "lofi",
        "short_label": "로파이",
        "name": "Lo-Fi 집중 스터디 라디오",
        "emoji": "☕",
        "color": 0x8D6E63,
        "desc": "공부·코딩·작업할 때 틀어두기 좋은 포근한 로파이 힙합 & 칠 비트 스테이션",
        "tracks": [
            {"title": "Lofi Hip Hop Beats to Relax Study to", "artist": "Lofi Girl"},
            {"title": "Snowman", "artist": "WYS"},
            {"title": "Affection", "artist": "Jinsang"},
            {"title": "Aruarian Dance", "artist": "Nujabes"},
            {"title": "Feather", "artist": "Nujabes"},
            {"title": "Luv(sic) Part 3", "artist": "Nujabes"},
            {"title": "Warm Nights", "artist": "Xori"},
            {"title": "Coffee Shop Lofi Chill Beats", "artist": "Chillhop Music"},
        ],
    },
    {
        "key": "sekai",
        "short_label": "프세카",
        "name": "프로세카 · 보컬로이드 라디오",
        "emoji": "🎤",
        "color": 0x00CCDD,
        "desc": "세카이 대표 명곡부터 보컬로이드 레전드까지 끊임없이 이어지는 텐션 업 스테이션",
        "tracks": [
            {"title": "군청찬가 (Gunjo Sanka)", "artist": "Eve"},
            {"title": "Tell Your World", "artist": "livetune feat. Hatsune Miku"},
            {"title": "천본앵 (Senbonzakura)", "artist": "WhiteFlame"},
            {"title": "Melt", "artist": "ryo (supercell)"},
            {"title": "KING", "artist": "Kanaria"},
            {"title": "밤을 달리다 (Racing into the Night)", "artist": "YOASOBI"},
            {"title": "아이돌 (Idol)", "artist": "YOASOBI"},
            {"title": "Roki", "artist": "mikitoP"},
        ],
    },
    {
        "key": "rain",
        "short_label": "새벽감성",
        "name": "비 오는 새벽 감성 라디오",
        "emoji": "🌧️",
        "color": 0x5C6BC0,
        "desc": "빗소리처럼 차분하게 스며드는 인디·어쿠스틱·발라드 새벽 감성 스테이션",
        "tracks": [
            {"title": "밤편지 (Through the Night)", "artist": "아이유 (IU)"},
            {"title": "비도 오고 그래서", "artist": "헤이즈 (Heize)"},
            {"title": "주저하는 연인들을 위해", "artist": "잔나비"},
            {"title": "숲 (Forest)", "artist": "최유리"},
            {"title": "사랑하게 될 줄 알았어", "artist": "전미도"},
            {"title": "어떻게 이별까지 사랑하겠어 널 사랑하는 거지", "artist": "AKMU"},
            {"title": "Rain", "artist": "태연 (TAEYEON)"},
            {"title": "야생화", "artist": "박효신"},
        ],
    },
    {
        "key": "jpop",
        "short_label": "시티팝",
        "name": "시티팝 · J-Pop 드라이브 라디오",
        "emoji": "🌆",
        "color": 0xEC407A,
        "desc": "청량한 야경과 잘 어울리는 J-Pop · 시티팝 히트곡 논스톱 드라이브 스테이션",
        "tracks": [
            {"title": "Pretender", "artist": "Official HIGE DANdism"},
            {"title": "Lemon", "artist": "Kenshi Yonezu"},
            {"title": "Shinunoga E-Wa", "artist": "Fujii Kaze"},
            {"title": "Marigold", "artist": "Aimyon"},
            {"title": "Betelgeuse", "artist": "Yuuri"},
            {"title": "Kaiju no Hanauta", "artist": "Vaundy"},
            {"title": "Plastic Love", "artist": "Mariya Takeuchi"},
            {"title": "Stay With Me", "artist": "Miki Matsubara"},
        ],
    },
    {
        "key": "anime",
        "short_label": "게임OST",
        "name": "게임 · 애니 OST 명곡 라디오",
        "emoji": "✨",
        "color": 0xAB47BC,
        "desc": "원신·스타레일·신카이 마코토·지브리 등 몰입감 최고조 OST 큐레이션 스테이션",
        "tracks": [
            {"title": "Sparkle", "artist": "RADWIMPS"},
            {"title": "Suzume", "artist": "RADWIMPS feat. Toaka"},
            {"title": "Merry-Go-Round of Life", "artist": "Joe Hisaishi"},
            {"title": "Summer", "artist": "Joe Hisaishi"},
            {"title": "Liyue Main Theme", "artist": "HOYO-MiX"},
            {"title": "Hope Is the Thing With Feathers", "artist": "HOYO-MiX"},
            {"title": "Wildfire", "artist": "HOYO-MiX"},
            {"title": "Hopes and Dreams", "artist": "Toby Fox"},
        ],
    },
    {
        "key": "cafe",
        "short_label": "카페피아노",
        "name": "잔잔한 카페 피아노 라디오",
        "emoji": "🎹",
        "color": 0x26A69A,
        "desc": "대화·독서·휴식을 방해하지 않는 부드러운 피아노 & 재즈 연주곡 스테이션",
        "tracks": [
            {"title": "River Flows in You", "artist": "Yiruma"},
            {"title": "Kiss the Rain", "artist": "Yiruma"},
            {"title": "Merry Christmas Mr. Lawrence", "artist": "Ryuichi Sakamoto"},
            {"title": "Clair de Lune", "artist": "Claude Debussy"},
            {"title": "One Summer's Day", "artist": "Joe Hisaishi"},
            {"title": "Gymnopedie No. 1", "artist": "Erik Satie"},
            {"title": "Studio Ghibli Relaxing Piano Collection", "artist": "Piano"},
            {"title": "Autumn Leaves Jazz Piano", "artist": "Bill Evans"},
        ],
    },
]
MOOD_RADIO_MAP: dict[str, dict] = {st["key"]: st for st in MOOD_RADIO_STATIONS}


class MoodRadioView(core.SafeView):
    _v2_hero_cta = ("norosi:MoodRadioView:play",)
    _v2_collapsible_mode = "all"
    _v2_collapsible_keep_open = 1
    _v2_overflow_menus = (
        {
            "row": 2,
            "groups": (
                ("⚙️ 라디오 옵션", ("shuffle", "stay247")),
            ),
        },
    )
    _v2_overflow_descriptions = {
        "shuffle": "무드 스테이션 셔플 재생을 전환합니다.",
        "stay247": "24시간 음성채널 상주 모드를 전환합니다.",
    }
    """원클릭 분위기(무드) 음성 라디오 선택 & 즉시 스트리밍 컨트롤 뷰"""

    def __init__(
        self,
        user: Optional[discord.abc.User] = None,
        guild: Optional[discord.Guild] = None,
        selected_mood: str = "lofi",
        shuffle_on: bool = True,
    ):
        super().__init__(timeout=None)
        self.user = user
        self.guild = guild
        self.selected_mood = selected_mood if selected_mood in MOOD_RADIO_MAP else "lofi"
        self.shuffle_on = bool(shuffle_on)
        self._rebuild_items()

    def _restore_from_message(self, interaction: discord.Interaction):
        msg = getattr(interaction, "message", None)
        if not msg:
            return
        for row in getattr(msg, "components", []) or []:
            for comp in getattr(row, "children", []) or []:
                cid = str(getattr(comp, "custom_id", "") or "")
                lbl = str(getattr(comp, "label", "") or "")
                style = getattr(comp, "style", None)
                if cid.startswith("norosi:MoodRadioView:mood_") and style == discord.ButtonStyle.primary:
                    mk = cid.split("mood_", 1)[1]
                    if mk in MOOD_RADIO_MAP:
                        self.selected_mood = mk
                elif cid == "norosi:MoodRadioView:shuffle" or "셔플" in lbl:
                    self.shuffle_on = "ON" in lbl
        self._rebuild_items()

    def _rebuild_items(self):
        self.clear_items()
        # Row 0 & Row 1: 6대 무드 스테이션 (각 줄 3개씩 균일 배치)
        for idx, st in enumerate(MOOD_RADIO_STATIONS):
            row_num = 0 if idx < 3 else 1
            is_sel = (st["key"] == self.selected_mood)
            btn = discord.ui.Button(
                label=st["short_label"],
                emoji=st["emoji"],
                style=discord.ButtonStyle.primary if is_sel else discord.ButtonStyle.secondary,
                row=row_num,
                custom_id=f"norosi:MoodRadioView:mood_{st['key']}",
            )
            btn.callback = self._make_select_cb(st["key"])
            self.add_item(btn)

        # Row 2: 재생 / 셔플 / 다음 곡 / 24/7 / 정지
        btn_play = discord.ui.Button(
            label="재생",
            emoji="▶️",
            style=discord.ButtonStyle.success,
            row=2,
            custom_id="norosi:MoodRadioView:play",
        )
        btn_play.callback = self._on_play_clicked
        self.add_item(btn_play)

        btn_shuf = discord.ui.Button(
            label="셔플 ON" if self.shuffle_on else "셔플 OFF",
            emoji="🔀",
            style=discord.ButtonStyle.primary if self.shuffle_on else discord.ButtonStyle.secondary,
            row=2,
            custom_id="norosi:MoodRadioView:shuffle",
        )
        btn_shuf.callback = self._on_shuffle_clicked
        self.add_item(btn_shuf)

        btn_next = discord.ui.Button(
            label="다음 곡",
            emoji="⏭️",
            style=discord.ButtonStyle.secondary,
            row=2,
            custom_id="norosi:MoodRadioView:next",
        )
        btn_next.callback = self._on_next_clicked
        self.add_item(btn_next)

        stay_on = bool(self.guild and _VOICE_PLAYERS.get(self.guild.id) and getattr(_VOICE_PLAYERS[self.guild.id], "stay_247", False))
        btn_247 = discord.ui.Button(
            label="24/7: ON" if stay_on else "24/7: OFF",
            emoji="📻",
            style=discord.ButtonStyle.success if stay_on else discord.ButtonStyle.secondary,
            row=2,
            custom_id="norosi:MoodRadioView:stay247",
        )
        btn_247.callback = self._on_247_clicked
        self.add_item(btn_247)

        btn_stop = discord.ui.Button(
            label="정지",
            emoji="⏹️",
            style=discord.ButtonStyle.danger,
            row=2,
            custom_id="norosi:MoodRadioView:stop",
        )
        btn_stop.callback = self._on_stop_clicked
        self.add_item(btn_stop)

    def build_embed(self) -> discord.Embed:
        st = MOOD_RADIO_MAP.get(self.selected_mood, MOOD_RADIO_STATIONS[0])
        track_lines = [
            f"`{i:02d}.` **{t['title']}** — *{t['artist']}*"
            for i, t in enumerate(st["tracks"], 1)
        ]

        vc_status = "⏸️ 현재 음성채널 대기 중"
        if self.guild:
            player = _VOICE_PLAYERS.get(self.guild.id)
            if player and player.is_playing_flag and player.voice_client and player.voice_client.is_connected():
                cur = player.get_current_track()
                cur_title = cur.get("title", "재생 중") if cur else "재생 중"
                badge_247 = " · `📻 24/7 ON`" if getattr(player, "stay_247", False) else ""
                vc_status = f"🔊 재생 중: **{player.playlist_emoji} {player.playlist_name}** — `{cur_title}`{badge_247}"

        embed = discord.Embed(
            title=f"📻 무드 음성 라디오 — {st['emoji']} {st['name']}",
            description=(
                f"{st['desc']}\n\n"
                f"📡 **음성 상태:** {vc_status}\n"
                f"🔀 **재생 순서:** `{'셔플 랜덤' if self.shuffle_on else '순번 재생'}`  ·  🔁 **무한 반복:** `전체 반복 ON`\n\n"
                f"**🎵 수록 큐레이션 ({len(st['tracks'])}곡)**\n" + "\n".join(track_lines)
            ),
            color=st["color"],
            timestamp=datetime.datetime.now(core.KST),
        )
        return embed

    def _make_select_cb(self, mood_key: str):
        async def _cb(interaction: discord.Interaction):
            if not self.guild and interaction.guild:
                self.guild = interaction.guild
            self.selected_mood = mood_key
            self._rebuild_items()
            await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)
        return _cb

    async def _on_shuffle_clicked(self, interaction: discord.Interaction):
        if not self.guild and interaction.guild:
            self.guild = interaction.guild
        self.shuffle_on = not self.shuffle_on
        self._rebuild_items()
        await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)

    async def _on_play_clicked(self, interaction: discord.Interaction):
        if not self.guild and interaction.guild:
            self.guild = interaction.guild
        st = MOOD_RADIO_MAP.get(self.selected_mood, MOOD_RADIO_STATIONS[0])
        raw_tracks = [dict(t, platform="YouTube") for t in st["tracks"]]
        if self.shuffle_on:
            random.shuffle(raw_tracks)
        pl_data = {
            "id": f"mood_radio_{st['key']}",
            "name": st["name"],
            "emoji": st["emoji"],
            "platform": "YouTube",
            "tracks": raw_tracks,
        }
        if interaction.guild:
            player = get_voice_player(interaction.client, interaction.guild)
            player.loop_mode = "all"
        await start_voice_playlist_from_interaction(interaction, interaction.user, pl_data, start_index=0)

    async def _on_stop_clicked(self, interaction: discord.Interaction):
        if not interaction.guild:
            await core.safe_send_response(interaction, "❌ 서버 채널에서만 음성 라디오를 제어할 수 있습니다.", ephemeral=True)
            return
        player = _VOICE_PLAYERS.get(interaction.guild.id)
        if player and getattr(player, "stay_247", False):
            if not await _is_bot_owner(interaction.client, interaction.user):
                await core.safe_send_response(
                    interaction,
                    "🔒 현재 **👑 봇 주인이 24/7 상주 모드**를 켜두어 일반 멤버는 재생을 정지할 수 없습니다.",
                    ephemeral=True,
                )
                return
        else:
            can_ctrl, ctrl_err = _can_control_voice_player(interaction.user, interaction.guild)
            if not can_ctrl:
                await core.safe_send_response(interaction, ctrl_err, ephemeral=True)
                return
        if not player or not (player.voice_client and player.voice_client.is_connected()):
            await core.safe_send_response(interaction, "ℹ️ 현재 음성채널에서 재생 중인 라디오가 없습니다.", ephemeral=True)
            return
        await core.safe_defer(interaction, ephemeral=True)
        await player.stop_and_disconnect(clear_247=True)
        await interaction.followup.send("⏹️ 음성 라디오 재생을 정지하고 음성채널에서 퇴장했습니다.", ephemeral=True)

    async def _on_next_clicked(self, interaction: discord.Interaction):
        if not interaction.guild:
            await core.safe_send_response(interaction, "❌ 서버 채널에서만 제어할 수 있습니다.", ephemeral=True)
            return
        can_ctrl, ctrl_err = _can_control_voice_player(interaction.user, interaction.guild)
        if not can_ctrl:
            await core.safe_send_response(interaction, ctrl_err, ephemeral=True)
            return
        player = _VOICE_PLAYERS.get(interaction.guild.id)
        if not player or not player.tracks or not (player.voice_client and player.voice_client.is_connected()):
            await core.safe_send_response(interaction, "ℹ️ 현재 재생 중인 라디오가 없습니다.", ephemeral=True)
            return
        await core.safe_defer(interaction)
        self.guild = interaction.guild
        new_idx = (player.current_index + 1) % max(1, len(player.tracks))
        await player.skip_to(new_idx)
        self._rebuild_items()
        await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)

    async def _on_247_clicked(self, interaction: discord.Interaction):
        if not interaction.guild:
            await core.safe_send_response(interaction, "❌ 서버 채널에서만 설정할 수 있습니다.", ephemeral=True)
            return
        if not await _is_bot_owner(interaction.client, interaction.user):
            await core.safe_send_response(interaction, "🚨 **권한 부족:** 24/7 상주 모드는 **👑 봇 주인 전용**입니다.", ephemeral=True)
            return
        player = _VOICE_PLAYERS.get(interaction.guild.id)
        if not player or not (player.voice_client and player.voice_client.is_connected()):
            await core.safe_send_response(interaction, "ℹ️ 먼저 `[▶️ 라디오 재생]`으로 음성채널에 연결해 주세요.", ephemeral=True)
            return
        await core.safe_defer(interaction)
        self.guild = interaction.guild
        new_state = not bool(getattr(player, "stay_247", False))
        _, msg = await player.set_stay_247(new_state)
        self._rebuild_items()
        await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)
        await interaction.followup.send(msg, ephemeral=True)


async def open_mood_radio_from_interaction(
    interaction: discord.Interaction,
    initial_mood: str = "lofi",
    *,
    ephemeral: bool = False,
):
    """어느 뷰(/설정, 명령어 등)에서든 무드 음성 라디오 패널을 여는 공통 헬퍼"""
    view = MoodRadioView(user=interaction.user, guild=interaction.guild, selected_mood=initial_mood)
    embed = view.build_embed()
    if interaction.response.is_done():
        await core.send_v2(interaction.followup, embed=embed, view=view, ephemeral=ephemeral, wait=True)
    else:
        await core.safe_send_response(interaction, embed=embed, view=view, ephemeral=ephemeral)


class PlaylistReorderModal(core.SafeModal, title="🔢 곡 순번 변경 (자동재생 순서 조정)"):
    _modal_intro = "플레이리스트에서 특정 곡을 원하는 위치로 이동해 자동 재생 순서를 바꿉니다."
    _modal_field_descriptions = {
        "from_num": "이동할 곡의 현재 번호를 입력하세요.",
        "to_num": "옮기고 싶은 목표 번호를 입력하세요.",
    }
    from_num = discord.ui.TextInput(
        label="이동할 곡의 현재 순번 (숫자)",
        placeholder="예: 3 (3번 곡을 이동하고 싶을 때)",
        required=True,
        max_length=4
    )
    to_num = discord.ui.TextInput(
        label="바꾸고 싶은 목표 순번 (숫자)",
        placeholder="예: 1 (1번 첫 곡 위치로 옮기고 싶을 때)",
        required=True,
        max_length=4
    )

    def __init__(self, studio_view: "PlaylistStudioView", parent_message: Optional[discord.Message] = None):
        super().__init__()
        self.studio_view = studio_view
        self.parent_message = parent_message

    async def on_submit(self, interaction: discord.Interaction):
        s_from = (self.from_num.value or "").strip()
        s_to = (self.to_num.value or "").strip()
        if not s_from.isdigit() or not s_to.isdigit():
            await core.safe_send_response(interaction, "❌ 순번은 숫자로만 입력해 주세요. (예: `3` ➔ `1`)", ephemeral=True)
            return

        await core.safe_defer(interaction, ephemeral=True)
        owner_id = self.studio_view.owner.id
        owner_name = self.studio_view.owner.display_name
        target_pl_id = self.studio_view.current_pl_id

        def _do_reorder(data: dict):
            prof = core.ensure_user_profile(data, owner_id, owner_name)
            pls = core.ensure_user_playlists(prof, owner_name)
            target_pl = next((p for p in pls if p["id"] == target_pl_id), pls[0])
            tracks = target_pl.get("tracks", [])
            total = len(tracks)
            if total < 2:
                return core.skip_save(("too_short", total, data, 0, None, 0))
            idx_from = int(s_from) - 1
            idx_to = max(0, min(total - 1, int(s_to) - 1))
            if not (0 <= idx_from < total):
                return core.skip_save(("bad_idx", total, data, 0, None, 0))
            moved_track = tracks.pop(idx_from)
            tracks.insert(idx_to, moved_track)
            target_pl["updated_at"] = core.get_today_str()
            return "ok", total, data, idx_from, moved_track.get("title"), idx_to

        status, total, fresh_data, idx_from, moved_title, idx_to = await core.async_mutate_data(_do_reorder)
        if status == "too_short":
            await interaction.followup.send("ℹ️ 순번을 변경하려면 최소 2곡 이상 수록되어 있어야 합니다.", ephemeral=True)
            return
        if status == "bad_idx":
            await interaction.followup.send(f"❌ 현재 순번은 `1` ~ `{total}` 사이의 숫자여야 합니다.", ephemeral=True)
            return

        self.studio_view.data = fresh_data
        self.studio_view.current_page = idx_to // self.studio_view.items_per_page
        if self.parent_message:
            try:
                await core.edit_v2(self.parent_message, embed=self.studio_view.build_embed(), view=self.studio_view)
            except Exception:
                pass
        else:
            try:
                await core.safe_edit_response(interaction, embed=self.studio_view.build_embed(), view=self.studio_view)
            except Exception:
                pass

        await interaction.followup.send(
            f"🔢 **{moved_title}** 곡의 재생 순번을 `#{idx_from + 1:02d}번` ➔ `#{idx_to + 1:02d}번`으로 변경했습니다!",
            ephemeral=True
        )


class PlaylistBulkAddModal(core.SafeModal, title="📋 여러 곡 한꺼번에 연속 추가"):
    _modal_intro = "한 줄에 한 곡씩 제목이나 URL을 입력하면 플레이리스트에 일괄 등록합니다."
    _modal_field_descriptions = {
        "bulk_lines": "줄바꿈으로 구분해 여러 곡을 한 번에 붙여 넣을 수 있습니다.",
    }
    bulk_lines = discord.ui.TextInput(
        label="한 줄에 한 곡씩 입력 (아티스트 - 곡제목 또는 링크, 최대 10줄)",
        style=discord.TextStyle.paragraph,
        placeholder="YOASOBI - 아이돌\nEve - 군청찬가\nIU - 밤편지\nhttps://youtu.be/...",
        required=True,
        max_length=1000
    )

    def __init__(self, studio_view: "PlaylistStudioView", parent_message: Optional[discord.Message] = None):
        super().__init__()
        self.studio_view = studio_view
        self.parent_message = parent_message

    async def on_submit(self, interaction: discord.Interaction):
        raw_lines = [ln.strip() for ln in (self.bulk_lines.value or "").splitlines() if ln.strip()]
        if not raw_lines:
            await core.safe_send_response(interaction, "❌ 추가할 곡 목록을 입력해 주세요.", ephemeral=True)
            return
        lines_to_process = raw_lines[:10]

        await core.safe_defer(interaction, ephemeral=True)
        cur_pl = self.studio_view.get_current_playlist()
        pref_plat = cur_pl.get("platform", "YouTube")

        resolved_list = []
        for ln in lines_to_process:
            tr = await core.resolve_playlist_track(ln, preferred_platform=pref_plat)
            resolved_list.append(tr)

        owner_id = self.studio_view.owner.id
        owner_name = self.studio_view.owner.display_name
        target_pl_id = self.studio_view.current_pl_id

        def _do_bulk_add(data: dict):
            prof = core.ensure_user_profile(data, owner_id, owner_name)
            pls = core.ensure_user_playlists(prof, owner_name)
            target_pl = next((p for p in pls if p["id"] == target_pl_id), pls[0])
            existing_tracks = target_pl.setdefault("tracks", [])

            added = 0
            skipped_dup = 0
            for tr in resolved_list:
                if len(existing_tracks) >= 100:
                    break
                if any(_track_matches(tr, et) for et in existing_tracks):
                    skipped_dup += 1
                    continue
                existing_tracks.append(tr)
                added += 1

            target_pl["updated_at"] = core.get_today_str()
            return data, len(target_pl["tracks"]), target_pl.get("emoji", "🎧"), target_pl.get("name", "플레이리스트"), added, skipped_dup

        fresh_data, total_cnt, t_em, t_nm, added, skipped_dup = await core.async_mutate_data(_do_bulk_add)
        self.studio_view.data = fresh_data
        self.studio_view.current_page = max(0, (total_cnt - 1) // self.studio_view.items_per_page)
        if self.parent_message:
            try:
                await core.edit_v2(self.parent_message, embed=self.studio_view.build_embed(), view=self.studio_view)
            except Exception:
                pass
        else:
            try:
                await core.safe_edit_response(interaction, embed=self.studio_view.build_embed(), view=self.studio_view)
            except Exception:
                pass

        dup_text = f" (중복 {skipped_dup}곡 자동 제외)" if skipped_dup > 0 else ""
        await interaction.followup.send(
            f"✅ 총 `{added}곡`을 순번대로 **`{t_em} {t_nm}`** 플레이리스트에 일괄 추가했습니다!{dup_text}",
            ephemeral=True
        )


def _extract_track_identity(t: dict) -> tuple[str, str]:
    """곡의 고유 식별자 추출 (플랫폼별 영상/트랙 ID 또는 정제된 메타데이터)"""
    if not isinstance(t, dict):
        return ("none", "")

    # 1. YouTube 영상 ID 우선 추출
    for key in ("yt_url", "url"):
        val = str(t.get(key) or "")
        m = re.search(r"(?:v=|/v/|youtu\.be/|/embed/|/shorts/)([a-zA-Z0-9_-]{11})", val)
        if m:
            return ("yt", m.group(1))

    # 2. Spotify 트랙 ID 추출
    for key in ("sp_url", "url"):
        val = str(t.get(key) or "")
        m = re.search(r"spotify\.com/track/([a-zA-Z0-9]+)", val)
        if m:
            return ("sp", m.group(1))

    # 3. 제목 및 아티스트 정제 매칭
    title = str(t.get("title") or "").strip().lower()
    artist = str(t.get("artist") or "").strip().lower()
    clean_title = re.sub(r'[\(\[\{](?:feat\.?|official|remastered|explicit|mv|m/v|lyrics|가사|full ver\.?|audio).*?[\)\]\}]', '', title, flags=re.IGNORECASE).strip()
    clean_title = re.sub(r'[\s_+\-–—]+', ' ', clean_title).strip()
    clean_artist = re.sub(r'[\s_+\-–—]+', ' ', artist).strip()
    if clean_artist in ("아티스트 미지정", "알 수 없는 아티스트", "-", "none", ""):
        clean_artist = ""
    return ("meta", f"{clean_title}::{clean_artist}")


def _track_matches(t1: dict, t2: dict) -> bool:
    """두 곡이 동일한 곡인지 정밀 판별 (ID 또는 제목+아티스트)"""
    k1 = _extract_track_identity(t1)
    k2 = _extract_track_identity(t2)
    if k1[0] in ("yt", "sp") and k1 == k2:
        return True

    t1_title = re.sub(r'[\(\[\{].*?[\)\]\}]', '', str(t1.get("title", ""))).strip().lower()
    t2_title = re.sub(r'[\(\[\{].*?[\)\]\}]', '', str(t2.get("title", ""))).strip().lower()
    t1_clean = re.sub(r'[\s_+\-–—]+', '', t1_title)
    t2_clean = re.sub(r'[\s_+\-–—]+', '', t2_title)

    if t1_clean and t1_clean == t2_clean:
        a1 = str(t1.get("artist", "")).strip().lower()
        a2 = str(t2.get("artist", "")).strip().lower()
        if not a1 or not a2 or a1 in ("아티스트 미지정", "-") or a2 in ("아티스트 미지정", "-"):
            return True
        a1_c = re.sub(r'[\s_+\-–—]+', '', a1)
        a2_c = re.sub(r'[\s_+\-–—]+', '', a2)
        if a1_c in a2_c or a2_c in a1_c:
            return True

    return False


def _track_key(t: dict) -> tuple:
    """곡 식별용 고유 키 (선택 삭제 및 딕셔너리 키용)"""
    kind, ident = _extract_track_identity(t)
    if kind in ("yt", "sp") and ident:
        return (kind, ident)
    return (str(t.get("title", "")).strip().lower(), str(t.get("artist", "")).strip().lower())


_PLAYLIST_MUTATE_OK = object()
_PLAYLIST_MUTATE_SKIP = object()


async def _mutate_owner_target_playlist(
    studio_view: "PlaylistStudioView",
    mutator,
    parent_message: Optional[discord.Message] = None,
):
    """_DATA_LOCK 보호 아래 선택된 플레이리스트를 원자적으로 수정하고 스튜디오 패널을 즉시 새로고침합니다."""
    owner_id = studio_view.owner.id
    owner_name = studio_view.owner.display_name
    target_pl_id = studio_view.current_pl_id

    def _run(data: dict):
        prof = core.ensure_user_profile(data, owner_id, owner_name)
        pls = core.ensure_user_playlists(prof, owner_name)
        target_pl = next((p for p in pls if p["id"] == target_pl_id), pls[0])
        res = mutator(data, prof, pls, target_pl)
        if isinstance(res, core._SkipSaveSentinel):
            return core.skip_save((_PLAYLIST_MUTATE_SKIP, None, res.value))
        return (_PLAYLIST_MUTATE_OK, data, res)

    tag, data, res = await core.async_mutate_data(_run)
    if tag is _PLAYLIST_MUTATE_SKIP:
        return res
    studio_view.data = data
    if studio_view.current_page > studio_view.max_page:
        studio_view.current_page = studio_view.max_page
    if hasattr(studio_view, "update_components"):
        studio_view.update_components()
    target_msg = parent_message or getattr(studio_view, "message", None)
    if target_msg:
        try:
            await core.edit_v2(target_msg, embed=studio_view.build_embed(), view=studio_view)
        except Exception:
            pass
    return res


def _remove_tracks_by_selection(tracks: list, selections: list) -> list:
    """
    selections: [(index, track_key), ...]
    해당 index의 곡이 key와 일치하면 그 곡을, 순서가 바뀌었다면 같은 key의 첫 곡을 삭제합니다.
    tracks 리스트를 제자리에서 수정하고, 삭제된 곡 목록을 반환합니다.
    """
    remove_idx = set()
    for idx, key in selections:
        if 0 <= idx < len(tracks) and idx not in remove_idx and _track_key(tracks[idx]) == key:
            remove_idx.add(idx)
            continue
        for j, t in enumerate(tracks):
            if j not in remove_idx and _track_key(t) == key:
                remove_idx.add(j)
                break
    removed = [tracks[i] for i in sorted(remove_idx)]
    tracks[:] = [t for i, t in enumerate(tracks) if i not in remove_idx]
    return removed


def _parse_index_spec(spec: str, total: int) -> list:
    """'3', '1, 4, 7', '10-15', '2 5~8', '3번', '3번곡' 형식의 번호 입력을 0-based 인덱스 목록으로 변환합니다."""
    result = set()
    for token in re.split(r"[,\s/]+", (spec or "").strip()):
        if not token:
            continue
        token = token.replace("~", "-").replace("번곡", "").replace("번", "").replace("곡", "").replace("#", "").strip()
        m = re.fullmatch(r"(\d+)-(\d+)", token)
        if m:
            a, b = int(m.group(1)), int(m.group(2))
            if a > b:
                a, b = b, a
            for n in range(a, b + 1):
                if 1 <= n <= total:
                    result.add(n - 1)
        elif token.isdigit():
            n = int(token)
            if 1 <= n <= total:
                result.add(n - 1)
    return sorted(result)


def _format_removed_preview(removed: list, limit: int = 10) -> str:
    lines = [f"• ~~{t.get('title', '제목 없음')}~~ — `{t.get('artist', '-')}`" for t in removed[:limit]]
    if len(removed) > limit:
        lines.append(f"*…외 {len(removed) - limit}곡*")
    return "\n".join(lines)


class PlaylistTrackDeleteView(core.SafeView):
    """
    🗑️ 곡 골라서 삭제하기 뷰
    - 드롭다운에서 원하는 곡을 여러 개 체크 (25곡 단위 페이지, 페이지 이동 시 선택 유지)
    - [이 페이지 전체 선택] / [선택 해제] / [🔢 번호로 삭제] 지원
    - [🗑️ 선택한 N곡 삭제] 클릭 시 확정 삭제 후 스튜디오 패널 자동 새로고침
    """
    _v2_hero_cta = ('confirm_delete_btn',)
    _v2_overflow_menus = (
        {
            'row': 1,
            'groups': (
                ('⚙️ 선택·번호삭제', ('select_page_btn', 'clear_sel_btn', 'delete_by_number_btn')),
            ),
        },
    )
    _v2_overflow_descriptions = {
        'select_page_btn': '현재 페이지 곡을 모두 선택합니다.',
        'clear_sel_btn': '선택한 곡 체크를 해제합니다.',
        'delete_by_number_btn': '곡 번호를 입력해 삭제합니다.',
    }
    PAGE_SIZE = 25

    def __init__(self, studio_view: "PlaylistStudioView", parent_message: Optional[discord.Message] = None):
        super().__init__(timeout=600)
        self.studio_view = studio_view
        self.parent_message = parent_message
        self.page = 0
        self.selected: dict = {}  # index -> track_key
        self._rebuild()

    def _tracks(self) -> list:
        return self.studio_view.get_current_playlist().get("tracks", [])

    @property
    def max_page(self) -> int:
        n = len(self._tracks())
        return max(0, (n - 1) // self.PAGE_SIZE)

    def _rebuild(self):
        tracks = self._tracks()
        self.page = min(self.page, self.max_page)
        start = self.page * self.PAGE_SIZE
        chunk = tracks[start:start + self.PAGE_SIZE]

        if not chunk:
            self.track_multi_select.options = [discord.SelectOption(label="삭제할 곡이 없습니다", value="NONE")]
            self.track_multi_select.min_values = 1
            self.track_multi_select.max_values = 1
            self.track_multi_select.disabled = True
        else:
            opts = []
            for i, t in enumerate(chunk, start=start):
                is_sel = i in self.selected
                opts.append(discord.SelectOption(
                    label=f"#{i + 1:02d}. {t.get('title', '제목 없음')}"[:95],
                    value=str(i),
                    description=f"{t.get('artist', '-')}"[:95],
                    emoji="🗑️" if is_sel else "🎵",
                    default=is_sel
                ))
            self.track_multi_select.options = opts
            self.track_multi_select.min_values = 0
            self.track_multi_select.max_values = len(opts)
            self.track_multi_select.disabled = False

        self.track_multi_select.placeholder = f"🗑️ 삭제할 곡 선택 (페이지 {self.page + 1}/{self.max_page + 1} · 여러 곡 체크 가능)"
        self.prev_page_btn.disabled = self.page <= 0
        self.next_page_btn.disabled = self.page >= self.max_page
        self.select_page_btn.disabled = not chunk
        n_sel = len(self.selected)
        self.clear_sel_btn.disabled = n_sel == 0
        self.confirm_delete_btn.disabled = n_sel == 0
        self.confirm_delete_btn.label = f"🗑️ 선택한 {n_sel}곡 삭제" if n_sel else "🗑️ 삭제할 곡을 먼저 선택하세요"

    def build_content(self) -> str:
        cur_pl = self.studio_view.get_current_playlist()
        tracks = self._tracks()
        n_sel = len(self.selected)
        header = (
            f"🗑️ **곡 골라서 삭제하기** — `{cur_pl.get('emoji', '🎧')} {cur_pl.get('name')}` (총 {len(tracks)}곡)\n"
            "• 아래 드롭다운에서 지울 곡을 **여러 개 체크**한 뒤 `[🗑️ 선택한 N곡 삭제]`를 누르세요.\n"
            "• 25곡이 넘으면 `◀ ▶`로 페이지를 넘겨도 선택이 유지됩니다.\n"
            "• 번호를 알고 있다면 `[🔢 번호로 삭제]`에서 `1, 4, 7-10`처럼 한 번에 지울 수 있어요."
        )
        if not n_sel:
            return header + "\n\n📭 **선택된 곡:** 없음"
        lines = []
        for idx in sorted(self.selected)[:10]:
            if 0 <= idx < len(tracks):
                t = tracks[idx]
                lines.append(f"`#{idx + 1:02d}` {t.get('title', '제목 없음')} — `{t.get('artist', '-')}`")
        if n_sel > 10:
            lines.append(f"*…외 {n_sel - 10}곡*")
        return header + f"\n\n🗑️ **선택된 곡 ({n_sel}곡):**\n" + "\n".join(lines)

    async def _refresh_ui(self, interaction: discord.Interaction):
        self._rebuild()
        await core.safe_edit_response(interaction, content=self.build_content(), view=self)

    @discord.ui.select(placeholder="🗑️ 삭제할 곡 선택...", min_values=0, max_values=1, row=0,
                       options=[discord.SelectOption(label="불러오는 중", value="NONE")])
    async def track_multi_select(self, interaction: discord.Interaction, select: discord.ui.Select):
        tracks = self._tracks()
        start = self.page * self.PAGE_SIZE
        page_range = set(range(start, min(start + self.PAGE_SIZE, len(tracks))))
        for idx in list(self.selected):
            if idx in page_range:
                self.selected.pop(idx, None)
        for v in select.values:
            if v == "NONE":
                continue
            idx = int(v)
            if 0 <= idx < len(tracks):
                self.selected[idx] = _track_key(tracks[idx])
        await self._refresh_ui(interaction)

    @discord.ui.button(label="◀ 이전", style=discord.ButtonStyle.secondary, row=1)
    async def prev_page_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        self.page = max(0, self.page - 1)
        await self._refresh_ui(interaction)

    @discord.ui.button(label="다음 ▶", style=discord.ButtonStyle.secondary, row=1)
    async def next_page_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        self.page = min(self.max_page, self.page + 1)
        await self._refresh_ui(interaction)

    @discord.ui.button(label="☑️ 이 페이지 전체 선택", style=discord.ButtonStyle.secondary, row=1)
    async def select_page_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        tracks = self._tracks()
        start = self.page * self.PAGE_SIZE
        for idx in range(start, min(start + self.PAGE_SIZE, len(tracks))):
            self.selected[idx] = _track_key(tracks[idx])
        await self._refresh_ui(interaction)

    @discord.ui.button(label="↩️ 선택 해제", style=discord.ButtonStyle.secondary, row=1)
    async def clear_sel_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        self.selected.clear()
        await self._refresh_ui(interaction)

    @discord.ui.button(label="🗑️ 선택한 곡 삭제", style=discord.ButtonStyle.danger, row=2)
    async def confirm_delete_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        if interaction.user.id != self.studio_view.owner.id:
            await core.safe_send_response(interaction, "❌ 플레이리스트 소유자 본인만 곡을 삭제할 수 있습니다.", ephemeral=True)
            return
        if not self.selected:
            await core.safe_send_response(interaction, "ℹ️ 먼저 삭제할 곡을 선택해 주세요.", ephemeral=True)
            return
        await core.safe_defer(interaction, ephemeral=True)
        selected_items = list(self.selected.items())

        def _do_remove(_data, _prof, _pls, target_pl):
            removed = _remove_tracks_by_selection(target_pl["tracks"], selected_items)
            if not removed:
                return core.skip_save(([], "", "", 0))
            target_pl["updated_at"] = core.get_today_str()
            return removed, target_pl.get("emoji", "🎧"), target_pl.get("name", "플레이리스트"), len(target_pl["tracks"])

        removed, t_em, t_nm, rem_cnt = await _mutate_owner_target_playlist(self.studio_view, _do_remove, self.parent_message)
        if not removed:
            await core.safe_edit_response(interaction, content="ℹ️ 선택한 곡이 이미 삭제되었거나 찾을 수 없습니다.", view=None)
            return
        self.selected.clear()
        await core.safe_edit_response(interaction, content=(
                f"✅ `{t_em} {t_nm}`에서 **{len(removed)}곡**을 삭제했습니다! "
                f"(남은 곡: {rem_cnt}곡)\n{_format_removed_preview(removed)}"
            ),
            view=None
        )

    @discord.ui.button(label="🔢 번호로 삭제", style=discord.ButtonStyle.primary, row=2)
    async def delete_by_number_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        await core.safe_send_modal(interaction, PlaylistDeleteByNumberModal(self.studio_view, parent_message=self.parent_message))


class PlaylistDeleteByNumberModal(core.SafeModal, title="🔢 번호로 곡 삭제"):
    _modal_intro = "플레이리스트에서 삭제할 곡 번호를 입력합니다. 쉼표나 범위 지정도 가능합니다."
    _modal_field_descriptions = {
        "spec_input": "예: 3 또는 1, 4, 7 또는 2-5 형식으로 입력하세요.",
    }
    spec_input = discord.ui.TextInput(
        label="삭제할 곡 번호 (쉼표 · 범위 입력 가능)",
        placeholder="예: 3   /   1, 4, 7   /   10-15   /   2, 5~8",
        required=True,
        max_length=200
    )

    def __init__(self, studio_view: "PlaylistStudioView", parent_message: Optional[discord.Message] = None):
        super().__init__()
        self.studio_view = studio_view
        self.parent_message = parent_message

    async def on_submit(self, interaction: discord.Interaction):
        await core.safe_defer(interaction, ephemeral=True)
        raw_spec = self.spec_input.value

        def _del_by_num(_data, _prof, _pls, target_pl):
            tracks = target_pl["tracks"]
            indices = _parse_index_spec(raw_spec, len(tracks))
            if not indices:
                return core.skip_save((False, len(tracks), None, "", "", 0))
            idx_set = set(indices)
            removed = [t for i, t in enumerate(tracks) if i in idx_set]
            target_pl["tracks"] = [t for i, t in enumerate(tracks) if i not in idx_set]
            target_pl["updated_at"] = core.get_today_str()
            return True, 0, removed, target_pl.get("emoji", "🎧"), target_pl.get("name", "플레이리스트"), len(target_pl["tracks"])

        ok, tot, removed, t_em, t_nm, rem_cnt = await _mutate_owner_target_playlist(self.studio_view, _del_by_num, self.parent_message)
        if not ok:
            await interaction.followup.send(
                f"❌ 올바른 곡 번호가 없습니다. 현재 플레이리스트는 **1 ~ {tot}번**까지 있습니다.\n"
                "예시: `3`, `1, 4, 7`, `10-15`",
                ephemeral=True
            )
            return
        await interaction.followup.send(
            f"✅ `{t_em} {t_nm}`에서 **{len(removed)}곡**을 삭제했습니다! "
            f"(남은 곡: {rem_cnt}곡)\n{_format_removed_preview(removed)}",
            ephemeral=True
        )


class PlaylistSearchModal(core.SafeModal, title="🔍 플레이리스트 곡 검색"):
    _modal_intro = "현재 플레이리스트 안에서 곡 제목이나 가수 이름으로 빠르게 찾아봅니다."
    _modal_field_descriptions = {
        "keyword_input": "비워두고 제출하면 검색 필터가 해제됩니다.",
    }
    keyword_input = discord.ui.TextInput(
        label="검색어 (곡 제목 · 아티스트 · 메모)",
        placeholder="예: 아이유, YOASOBI, 밤편지",
        required=True,
        max_length=60
    )

    def __init__(self, studio_view: "PlaylistStudioView", parent_message: Optional[discord.Message] = None):
        super().__init__()
        self.studio_view = studio_view
        self.parent_message = parent_message

    async def on_submit(self, interaction: discord.Interaction):
        kw = (self.keyword_input.value or "").strip().lower()
        cur_pl = self.studio_view.get_current_playlist()
        tracks = cur_pl.get("tracks", [])
        matches = [
            (i, t) for i, t in enumerate(tracks)
            if kw in str(t.get("title", "")).lower() or kw in str(t.get("artist", "")).lower() or kw in str(t.get("memo", "")).lower()
        ]
        if not matches:
            await core.safe_send_response(interaction, f"🔍 `{self.keyword_input.value}` 검색 결과와 일치하는 곡이 없습니다.", ephemeral=True)
            return
        view = PlaylistSearchResultView(self.studio_view, matches, parent_message=self.parent_message)
        await core.safe_send_response(interaction, view.build_content(self.keyword_input.value), view=view, ephemeral=True)


class PlaylistSearchResultView(core.SafeView):
    """검색 결과에서 곡을 골라 상세(재생 / 순번 이동 / 삭제)를 열거나, 검색된 곡을 한 번에 삭제하는 뷰"""
    def __init__(self, studio_view: Optional["PlaylistStudioView"] = None, matches: Optional[list] = None, parent_message: Optional[discord.Message] = None):
        super().__init__(timeout=300)
        self.studio_view = studio_view
        self.matches = (matches or [])[:25]
        self.total_matches = len(matches or [])
        self.parent_message = parent_message
        if self.matches:
            self.result_select.options = [
                discord.SelectOption(
                    label=f"#{i + 1:02d}. {t.get('title', '제목 없음')}"[:85],
                    value=str(i),
                    description=f"{t.get('artist', '-')} · 재생/순번 변경/삭제"[:70],
                    emoji="🎵"
                )
                for i, t in self.matches
            ]
            self.result_select.disabled = False
        else:
            self.result_select.options = [discord.SelectOption(label="검색 결과가 없습니다", value="NONE")]
            self.result_select.disabled = True
        self.delete_all_matches_btn.label = f"🗑️ 검색된 {len(self.matches)}곡 모두 삭제"
        self.delete_all_matches_btn.disabled = not bool(self.matches)

    def build_content(self, keyword: str) -> str:
        lines = [f"`#{i + 1:02d}` **{t.get('title', '제목 없음')}** — `{t.get('artist', '-')}`" for i, t in self.matches[:15]]
        more = f"\n*…외 {self.total_matches - 15}곡*" if self.total_matches > 15 else ""
        return f"🔍 **`{keyword}`** 검색 결과 **{self.total_matches}곡**\n" + "\n".join(lines) + more

    @discord.ui.select(placeholder="🎵 곡을 선택하면 재생 / 순번 변경 / 삭제 메뉴가 열립니다...", row=0,
                       options=[discord.SelectOption(label="결과 없음", value="NONE")])
    async def result_select(self, interaction: discord.Interaction, select: discord.ui.Select):
        if not select.values or select.values[0] == "NONE" or not self.studio_view:
            await core.safe_defer(interaction, ephemeral=True)
            return
        idx = int(select.values[0])
        cur_pl = self.studio_view.get_current_playlist()
        tracks = cur_pl.get("tracks", [])
        if not (0 <= idx < len(tracks)):
            await core.safe_send_response(interaction, "❌ 선택한 곡을 찾을 수 없습니다.", ephemeral=True)
            return
        detail_view = PlaylistTrackDetailView(
            tracks[idx], self.studio_view.owner.id, cur_pl["id"],
            parent_studio=self.studio_view, parent_message=self.parent_message
        )
        await core.safe_send_response(interaction, embed=detail_view.build_embed(), view=detail_view, ephemeral=True)

    @discord.ui.button(label="🗑️ 검색된 곡 모두 삭제", style=discord.ButtonStyle.danger, row=1)
    async def delete_all_matches_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        if interaction.user.id != self.studio_view.owner.id:
            await core.safe_send_response(interaction, "❌ 플레이리스트 소유자 본인만 곡을 삭제할 수 있습니다.", ephemeral=True)
            return
        if not await self.confirm_destructive_action(
            interaction,
            "delete_all_matches",
            f"⚠️ **검색된 곡 `{len(self.matches)}곡`이 플레이리스트에서 한꺼번에 삭제됩니다!**\n"
            "정말 삭제하시려면 **15초 이내에 `[🗑️ 검색된 곡 모두 삭제]` 버튼을 한 번 더** 눌러주세요.",
        ):
            return
        await core.safe_defer(interaction, ephemeral=True)
        match_sels = [(i, _track_key(t)) for i, t in self.matches]

        def _del_matches(_data, _prof, _pls, target_pl):
            removed = _remove_tracks_by_selection(target_pl["tracks"], match_sels)
            target_pl["updated_at"] = core.get_today_str()
            return removed

        removed = await _mutate_owner_target_playlist(self.studio_view, _del_matches, self.parent_message)
        await core.safe_edit_response(interaction, content=f"✅ 검색된 곡 중 **{len(removed)}곡**을 삭제했습니다!\n{_format_removed_preview(removed)}",
            view=None
        )


class PlaylistClearConfirmView(core.SafeView):
    """플레이리스트 전체 비우기 확인 뷰"""
    _v2_hero_cta = ("confirm_btn",)
    def __init__(self, studio_view: "PlaylistStudioView", parent_message: Optional[discord.Message] = None):
        super().__init__(timeout=60)
        self.studio_view = studio_view
        self.parent_message = parent_message

    @discord.ui.button(label="💣 네, 전부 비울게요", style=discord.ButtonStyle.danger, row=0)
    async def confirm_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        await core.safe_defer(interaction, ephemeral=True)
        self.studio_view.current_page = 0

        def _clear_all(_data, _prof, _pls, target_pl):
            cnt = len(target_pl["tracks"])
            target_pl["tracks"] = []
            target_pl["updated_at"] = core.get_today_str()
            return cnt, target_pl.get("name", "플레이리스트")

        cnt, pl_name = await _mutate_owner_target_playlist(self.studio_view, _clear_all, self.parent_message)
        await core.safe_edit_response(interaction, content=f"🧹 `{pl_name}`의 수록곡 **{cnt}곡**을 모두 비웠습니다.", view=None)

    @discord.ui.button(label="취소", style=discord.ButtonStyle.secondary, row=0)
    async def cancel_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        await core.safe_edit_response(interaction, content="↩️ 전체 비우기를 취소했습니다.", view=None)


class PlaylistConvenienceView(core.SafeView):
    """
    [⚙️ 순번·편의기능] 버튼 클릭 시 열리는 플레이리스트 편의성 도구 모음 뷰
    - 🔢 곡 순번 직접 지정 이동 (모달)
    - 📋 여러 곡 한꺼번에 연속 추가 (모달) / 🔗 플리 링크로 대량 추가
    - 🗑️ 곡 골라서 삭제 (다중 선택) / 🔢 번호로 삭제
    - 🔀 트랙 순번 랜덤 섞기 / 🔤 가나다순 정렬 / 🎤 아티스트순 / 🔄 역순 정렬
    - 🔍 곡 검색 / 🧹 중복 곡 정리 / 📄 플리 복제 / 📃 목록 내보내기 / 💣 전체 비우기
    - 🎛️ 음성채널 리모컨 열기
    """
    _v2_hero_cta = ('bulk_add_btn',)
    _v2_overflow_menus = (
        {
            'row': 0,
            'groups': (
                ('🔀 정렬·정리', ('sort_title_btn', 'sort_artist_btn', 'reverse_order_btn', 'shuffle_order_btn', 'dedupe_btn')),
                ('🗑️ 삭제·리모컨', ('pick_delete_btn', 'number_delete_btn', 'voice_remote_btn')),
            ),
        },
    )
    _v2_overflow_descriptions = {
        'sort_title_btn': '곡을 제목 가나다순으로 정렬합니다.',
        'sort_artist_btn': '곡을 가수명순으로 정렬합니다.',
        'reverse_order_btn': '플레이리스트 순서를 역순으로 뒤집습니다.',
        'shuffle_order_btn': '플레이리스트 곡 순서를 무작위로 섞습니다.',
        'dedupe_btn': '중복 등록된 곡을 한 번에 정리합니다.',
        'pick_delete_btn': '곡을 여러 개 골라 삭제합니다.',
        'number_delete_btn': '번호를 입력해 곡을 삭제합니다.',
        'voice_remote_btn': '음성채널 재생 리모컨을 엽니다.',
    }
    def __init__(self, studio_view: "PlaylistStudioView", parent_message: Optional[discord.Message] = None):
        super().__init__(timeout=300)
        self.studio_view = studio_view
        self.parent_message = parent_message

    # Row 0: 추가 · 이동 (3개)
    @discord.ui.button(label="📋 여러곡추가", style=discord.ButtonStyle.success, row=0)
    async def bulk_add_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        await core.safe_send_modal(interaction, PlaylistBulkAddModal(self.studio_view, parent_message=self.parent_message))

    @discord.ui.button(label="🔗 링크추가", style=discord.ButtonStyle.success, row=0)
    async def bulk_import_url_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        await core.safe_send_modal(interaction, PlaylistImportUrlModal(self.studio_view, parent_message=self.parent_message, default_mode="2"))

    @discord.ui.button(label="🔢 순번이동", style=discord.ButtonStyle.primary, row=0)
    async def reorder_modal_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        await core.safe_send_modal(interaction, PlaylistReorderModal(self.studio_view, parent_message=self.parent_message))

    # Row 1: 삭제 도구 (3개)
    @discord.ui.button(label="🗑️ 선택삭제", style=discord.ButtonStyle.danger, row=1)
    async def pick_delete_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not self.studio_view.get_current_playlist().get("tracks"):
            await core.safe_send_response(interaction, "📭 삭제할 곡이 없습니다.", ephemeral=True)
            return
        del_view = PlaylistTrackDeleteView(self.studio_view, parent_message=self.parent_message)
        await core.safe_send_response(interaction, del_view.build_content(), view=del_view, ephemeral=True)

    @discord.ui.button(label="🔢 번호삭제", style=discord.ButtonStyle.danger, row=1)
    async def number_delete_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        await core.safe_send_modal(interaction, PlaylistDeleteByNumberModal(self.studio_view, parent_message=self.parent_message))

    # Row 2: 정렬 · 셔플 (4개)
    @discord.ui.button(label="제목순", style=discord.ButtonStyle.secondary, row=2)
    async def sort_title_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        await core.safe_defer(interaction, ephemeral=True)

        def _sort_title(_data, _prof, _pls, target_pl):
            target_pl["tracks"].sort(key=lambda x: str(x.get("title", "")).lower())

        await _mutate_owner_target_playlist(self.studio_view, _sort_title, self.parent_message)
        await core.safe_edit_response(interaction, content="✅ 플레이리스트 수록곡 순번을 **제목 가나다/알파벳순**으로 정렬했습니다!\n*(아래 편의 도구를 계속 사용할 수 있습니다)*",
            view=self
        )

    @discord.ui.button(label="가수순", style=discord.ButtonStyle.secondary, row=2)
    async def sort_artist_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        await core.safe_defer(interaction, ephemeral=True)

        def _sort_artist(_data, _prof, _pls, target_pl):
            target_pl["tracks"].sort(key=lambda x: (str(x.get("artist", "")).lower(), str(x.get("title", "")).lower()))

        await _mutate_owner_target_playlist(self.studio_view, _sort_artist, self.parent_message)
        await core.safe_edit_response(interaction, content="✅ 플레이리스트 수록곡 순번을 **아티스트 이름순**으로 정렬했습니다!\n*(아래 편의 도구를 계속 사용할 수 있습니다)*",
            view=self
        )

    @discord.ui.button(label="역순정렬", style=discord.ButtonStyle.secondary, row=2)
    async def reverse_order_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        await core.safe_defer(interaction, ephemeral=True)

        def _reverse(_data, _prof, _pls, target_pl):
            target_pl["tracks"].reverse()

        await _mutate_owner_target_playlist(self.studio_view, _reverse, self.parent_message)
        await core.safe_edit_response(interaction, content="✅ 플레이리스트 수록곡 순번을 **역순**으로 뒤집었습니다!\n*(아래 편의 도구를 계속 사용할 수 있습니다)*",
            view=self
        )

    @discord.ui.button(label="랜덤셔플", style=discord.ButtonStyle.secondary, row=2)
    async def shuffle_order_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        await core.safe_defer(interaction, ephemeral=True)

        def _shuffle(_data, _prof, _pls, target_pl):
            random.shuffle(target_pl["tracks"])

        await _mutate_owner_target_playlist(self.studio_view, _shuffle, self.parent_message)
        await core.safe_edit_response(interaction, content="✅ 플레이리스트 수록곡 순번을 **랜덤으로 골고루 섞었습니다!**\n*(아래 편의 도구를 계속 사용할 수 있습니다)*",
            view=self
        )

    # Row 4: 리모컨 · 목록 내보내기 (2개)
    @discord.ui.button(label="🎛️ 음성 리모컨", style=discord.ButtonStyle.secondary, row=4)
    async def voice_remote_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not interaction.guild:
            await core.safe_send_response(interaction, "❌ 서버 채널에서만 사용할 수 있습니다.", ephemeral=True)
            return
        player = get_voice_player(interaction.client, interaction.guild)
        ctrl_view = VoicePlayerControlView(player)
        await core.safe_send_response(interaction, embed=ctrl_view.build_embed(), view=ctrl_view, ephemeral=True)

    # Row 3: 검색 · 정리 · 복제 (3개)
    @discord.ui.button(label="🔍 곡 검색", style=discord.ButtonStyle.primary, row=3)
    async def search_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        await core.safe_send_modal(interaction, PlaylistSearchModal(self.studio_view, parent_message=self.parent_message))

    @discord.ui.button(label="🧹 중복정리", style=discord.ButtonStyle.secondary, row=3)
    async def dedupe_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        await core.safe_defer(interaction, ephemeral=True)

        def _dedupe(_data, _prof, _pls, target_pl):
            kept, removed = [], []
            for t in target_pl.get("tracks", []):
                if any(_track_matches(t, kept_t) for kept_t in kept):
                    removed.append(t)
                else:
                    kept.append(t)
            if not removed:
                return core.skip_save([])
            target_pl["tracks"] = kept
            target_pl["updated_at"] = core.get_today_str()
            return removed

        removed = await _mutate_owner_target_playlist(self.studio_view, _dedupe, self.parent_message)
        if not removed:
            await core.safe_edit_response(interaction, content="✨ 중복된 곡이 없습니다! 플레이리스트가 이미 깔끔해요.",
                view=self
            )
            return
        await core.safe_edit_response(interaction, content=f"🧹 중복 곡 **{len(removed)}곡**을 정리했습니다! (첫 번째 곡만 남김)\n{_format_removed_preview(removed)}\n*(아래 편의 도구를 계속 사용할 수 있습니다)*",
            view=self
        )

    @discord.ui.button(label="📄 플리복제", style=discord.ButtonStyle.secondary, row=3)
    async def duplicate_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        await core.safe_defer(interaction, ephemeral=True)
        owner_id = self.studio_view.owner.id
        owner_name = self.studio_view.owner.display_name
        cur_pl_id = self.studio_view.current_pl_id

        def _dup_pl(data: dict):
            prof = core.ensure_user_profile(data, owner_id, owner_name)
            pls = core.ensure_user_playlists(prof, owner_name)
            target_pl = next((p for p in pls if p["id"] == cur_pl_id), pls[0])
            if len(pls) >= 20:
                return core.skip_save((False, None, None))
            today_s = core.get_today_str()
            new_pl = copy.deepcopy(target_pl)
            new_pl["id"] = f"pl_{int(time.time())}_{random.randint(100, 999)}"
            new_pl["name"] = f"{target_pl.get('name', '플레이리스트')} (복사본)"[:50]
            new_pl["likes"] = []
            new_pl["share_count"] = 0
            new_pl["created_at"] = today_s
            new_pl["updated_at"] = today_s
            for n, t in enumerate(new_pl.get("tracks", []), start=1):
                t["id"] = f"trk_{int(time.time())}_{n}_{random.randint(100, 999)}"
            pls.append(new_pl)
            return True, copy.deepcopy(new_pl), data

        ok, new_pl_copy, fresh_data = await core.async_mutate_data(_dup_pl)
        if not ok:
            await core.safe_edit_response(interaction, content="❌ 플레이리스트는 1인당 최대 **20개**까지만 만들 수 있습니다.",
                view=self
            )
            return
        self.studio_view.current_pl_id = new_pl_copy["id"]
        self.studio_view.current_page = 0
        self.studio_view.data = fresh_data
        self.studio_view.update_components()
        target_msg = self.parent_message or getattr(self.studio_view, "message", None)
        if target_msg:
            try:
                await core.edit_v2(target_msg, embed=self.studio_view.build_embed(), view=self.studio_view)
            except Exception:
                pass
        await core.safe_edit_response(interaction, content=f"📄 `{new_pl_copy['emoji']} {new_pl_copy['name']}` 복제 완료! ({len(new_pl_copy.get('tracks', []))}곡 복제)\n*(스튜디오가 복제된 플레이리스트로 자동 전환되었습니다)*",
            view=self
        )

    @discord.ui.button(label="📃 목록 내보내기", style=discord.ButtonStyle.secondary, row=4)
    async def export_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        import io
        cur_pl = self.studio_view.get_current_playlist()
        tracks = cur_pl.get("tracks", [])
        if not tracks:
            await core.safe_send_response(interaction, "📭 내보낼 곡이 없습니다.", ephemeral=True)
            return
        lines = [f"{cur_pl.get('emoji', '🎧')} {cur_pl.get('name')} — 총 {len(tracks)}곡", ""]
        for i, t in enumerate(tracks, start=1):
            lines.append(f"{i:02d}. {t.get('artist', '-')} - {t.get('title', '제목 없음')} | {t.get('url', '')}")
        buf = io.BytesIO("\n".join(lines).encode("utf-8"))
        safe_name = re.sub(r"[^\w가-힣\- ]", "", str(cur_pl.get("name", "playlist")))[:40].strip() or "playlist"
        await core.safe_send_response(
            interaction,
            "📃 플레이리스트 수록곡 목록을 텍스트 파일로 내보냈습니다! (`[📋 여러곡추가]`에 재사용 가능)",
            file=discord.File(buf, filename=f"{safe_name}.txt"),
            ephemeral=True
        )

    @discord.ui.button(label="💣 전체비우기", style=discord.ButtonStyle.danger, row=1)
    async def clear_all_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        cur_pl = self.studio_view.get_current_playlist()
        cnt = len(cur_pl.get("tracks", []))
        if not cnt:
            await core.safe_send_response(interaction, "📭 이미 비어 있는 플레이리스트입니다.", ephemeral=True)
            return
        await core.safe_send_response(
            interaction,
            f"⚠️ 정말 `{cur_pl.get('name')}`의 수록곡 **{cnt}곡**을 모두 비우시겠어요? (되돌릴 수 없습니다)",
            view=PlaylistClearConfirmView(self.studio_view, parent_message=self.parent_message),
            ephemeral=True
        )


class PlaylistTrackDetailView(core.SafeView):
    """플레이리스트 내 개별 곡 선택 시: 3대 플랫폼 바로 듣기 + 이 곡부터 음성채널 재생 + 순번 이동(⬆️/⬇️/⏫) + 삭제 뷰"""
    _v2_hero_cta = ('play_from_here_btn',)
    _v2_collapsible_mode = "all"
    _v2_collapsible_keep_open = 1
    _v2_overflow_menus = (
        {
            'row': 1,
            'groups': (
                ('↕️ 순서 이동', ('move_top_btn', 'move_up_btn', 'move_down_btn')),
                ('⚠️ 삭제', ('delete_track_btn',)),
            ),
        },
    )
    _v2_overflow_descriptions = {
        'move_top_btn': '선택한 곡을 맨 위(1번)로 이동합니다.',
        'move_up_btn': '선택한 곡을 한 칸 위로 이동합니다.',
        'move_down_btn': '선택한 곡을 한 칸 아래로 이동합니다.',
        'delete_track_btn': '선택한 곡을 플레이리스트에서 삭제합니다.',
    }
    def __init__(self, track: dict, owner_id: int, playlist_id: str, parent_studio: Optional["PlaylistStudioView"] = None, parent_message: Optional[discord.Message] = None):
        super().__init__(timeout=600)
        self.track = core.normalize_playlist_track(track)
        self.owner_id = owner_id
        self.playlist_id = playlist_id
        self.parent_studio = parent_studio
        self.parent_message = parent_message

        # Row 0: 유튜브 / 스포티파이 / 사운드클라우드 3사 바로 듣기 링크 버튼
        self.add_item(discord.ui.Button(
            label="📺 YouTube에서 듣기",
            url=self.track["yt_url"],
            style=discord.ButtonStyle.link,
            row=0
        ))
        self.add_item(discord.ui.Button(
            label="🟢 Spotify에서 듣기",
            url=self.track["sp_url"],
            style=discord.ButtonStyle.link,
            row=0
        ))
        self.add_item(discord.ui.Button(
            label="☁️ SoundCloud에서 듣기",
            url=self.track["sc_url"],
            style=discord.ButtonStyle.link,
            row=0
        ))

        if parent_studio is None:
            self.remove_item(self.move_top_btn)
            self.remove_item(self.move_up_btn)
            self.remove_item(self.move_down_btn)
            self.remove_item(self.delete_track_btn)

    def _get_track_position_info(self) -> tuple[int, int]:
        if not self.parent_studio:
            return 0, 0
        tracks = self.parent_studio.get_current_playlist().get("tracks", [])
        idx = next((i for i, t in enumerate(tracks) if t.get("id") == self.track.get("id")), -1)
        return idx + 1, len(tracks)

    def build_embed(self) -> discord.Embed:
        plat = self.track.get("platform", "YouTube")
        p_meta = core.PLAYLIST_PLATFORMS.get(plat, core.PLAYLIST_PLATFORMS["YouTube"])
        r, g, b = p_meta["color"]
        pos_num, total_num = self._get_track_position_info()
        pos_line = f"\n🔢 **현재 재생 순번:** **`#{pos_num:02d}번`** / 총 `{total_num}곡`" if pos_num > 0 else ""
        memo_line = f"\n💬 **코멘트:** `\"{self.track['memo']}\"`" if self.track.get("memo") else ""
        embed = discord.Embed(
            title=f"{p_meta['emoji']} {self.track['title']}",
            description=(
                f"🎤 **아티스트:** `{self.track['artist']}`\n"
                f"🌐 **등록 플랫폼:** `{p_meta['label']}`"
                f"{pos_line}{memo_line}\n\n"
                f"🔗 **원클릭 멀티 플랫폼 바로가기:**\n"
                f"└ [📺 유튜브 바로가기]({self.track['yt_url']}) · [🟢 스포티파이 바로가기]({self.track['sp_url']}) · [☁️ 사운드클라우드 바로가기]({self.track['sc_url']})"
            ),
            color=discord.Color.from_rgb(r, g, b),
            url=self.track["url"],
            timestamp=datetime.datetime.now(core.KST)
        )
        if self.track.get("image"):
            embed.set_thumbnail(url=self.track["image"])
        embed.set_footer(text=f"수록일: {self.track.get('added_at', '-')[:10]}")
        return embed

    @discord.ui.button(label="🔊 여기서 재생", style=discord.ButtonStyle.success, row=1)
    async def play_from_here_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not interaction.guild or not isinstance(interaction.user, discord.Member):
            await core.safe_send_response(interaction, "❌ 음성채널 자동재생은 서버 채널에서만 사용할 수 있습니다.", ephemeral=True)
            return
        voice_state = interaction.user.voice
        if not voice_state or not voice_state.channel:
            await core.safe_send_response(
                interaction,
                "🔊 먼저 **디스코드 음성채널**에 입장하신 뒤 버튼을 눌러주세요!",
                ephemeral=True,
            )
            return
        data = core.get_cached_data()
        prof = core.ensure_user_profile(data, self.owner_id)
        pls = core.ensure_user_playlists(prof)
        target_pl = next((p for p in pls if p["id"] == self.playlist_id), pls[0])
        tracks = target_pl.get("tracks", [])
        start_idx = next((i for i, t in enumerate(tracks) if t.get("id") == self.track.get("id")), 0)
        owner_user = self.parent_studio.owner if self.parent_studio else interaction.user
        await start_voice_playlist_from_interaction(interaction, owner_user, target_pl, start_index=start_idx)

    async def _shift_track(self, interaction: discord.Interaction, mode: str):
        if interaction.user.id != self.owner_id:
            await core.safe_send_response(interaction, "❌ 플레이리스트 소유자 본인만 순번을 조정할 수 있습니다.", ephemeral=True)
            return
        await core.safe_defer(interaction, ephemeral=True)
        u_name = interaction.user.display_name
        trk_id = self.track.get("id")

        def _do_shift(data: dict):
            prof = core.ensure_user_profile(data, self.owner_id, u_name)
            pls = core.ensure_user_playlists(prof, u_name)
            target_pl = next((p for p in pls if p["id"] == self.playlist_id), pls[0])
            tracks = target_pl.get("tracks", [])
            idx = next((i for i, t in enumerate(tracks) if t.get("id") == trk_id), -1)
            if idx < 0:
                return core.skip_save((-1, data))
            if mode == "top":
                new_idx = 0
            elif mode == "up":
                new_idx = max(0, idx - 1)
            else:
                new_idx = min(len(tracks) - 1, idx + 1)
            item = tracks.pop(idx)
            tracks.insert(new_idx, item)
            target_pl["updated_at"] = core.get_today_str()
            return new_idx, data

        new_idx, fresh_data = await core.async_mutate_data(_do_shift)
        if new_idx < 0:
            await interaction.followup.send("❌ 해당 곡을 찾을 수 없습니다.", ephemeral=True)
            return

        if self.parent_studio:
            self.parent_studio.data = fresh_data
            self.parent_studio.current_page = new_idx // self.parent_studio.items_per_page
            if self.parent_message:
                try:
                    await core.edit_v2(self.parent_message, embed=self.parent_studio.build_embed(), view=self.parent_studio)
                except Exception:
                    pass

        await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)

    @discord.ui.button(label="⏫ 맨 위로", style=discord.ButtonStyle.secondary, row=1)
    async def move_top_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self._shift_track(interaction, "top")

    @discord.ui.button(label="⬆️ 위로", style=discord.ButtonStyle.secondary, row=1)
    async def move_up_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self._shift_track(interaction, "up")

    @discord.ui.button(label="⬇️ 아래로", style=discord.ButtonStyle.secondary, row=1)
    async def move_down_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        await self._shift_track(interaction, "down")

    @discord.ui.button(label="🗑️ 삭제", style=discord.ButtonStyle.danger, row=1)
    async def delete_track_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        if interaction.user.id != self.owner_id:
            await core.safe_send_response(interaction, "❌ 플레이리스트 소유자 본인만 곡을 삭제할 수 있습니다.", ephemeral=True)
            return

        await core.safe_defer(interaction, ephemeral=True)
        u_name = interaction.user.display_name
        trk_id = self.track.get("id")

        def _do_delete_track(data: dict):
            profile = core.ensure_user_profile(data, self.owner_id, u_name)
            pls = core.ensure_user_playlists(profile, u_name)
            target_pl = next((p for p in pls if p["id"] == self.playlist_id), pls[0])
            before_len = len(target_pl["tracks"])
            target_pl["tracks"] = [t for t in target_pl["tracks"] if t.get("id") != trk_id]
            if len(target_pl["tracks"]) == before_len:
                return core.skip_save((False, data))
            target_pl["updated_at"] = core.get_today_str()
            return True, data

        deleted, fresh_data = await core.async_mutate_data(_do_delete_track)
        if not deleted:
            await interaction.followup.send("ℹ️ 이미 삭제된 곡입니다.", ephemeral=True)
            return

        self.delete_track_btn.disabled = True
        self.delete_track_btn.label = "🗑️ 삭제됨"
        await core.safe_edit_response(interaction, view=self)

        if self.parent_studio:
            self.parent_studio.data = fresh_data
            if self.parent_studio.current_page > self.parent_studio.max_page:
                self.parent_studio.current_page = self.parent_studio.max_page
            if self.parent_message:
                try:
                    await core.edit_v2(self.parent_message, embed=self.parent_studio.build_embed(), view=self.parent_studio)
                except Exception:
                    pass

        await interaction.followup.send(f"✅ **`{self.track.get('title')}`** 곡을 플레이리스트에서 삭제했습니다!", ephemeral=True)


class ImportLikedMusicView(core.SafeView):
    """내 음악보관함(하트 누른 곡)에서 원하는 곡들을 골라 플레이리스트로 한 번에 가져오는 뷰"""
    def __init__(self, studio_view: Optional["PlaylistStudioView"] = None, liked_music: Optional[list] = None, parent_message: Optional[discord.Message] = None):
        super().__init__(timeout=300)
        self.studio_view = studio_view
        self.liked_music = list(reversed(liked_music or []))[:25]
        self.parent_message = parent_message

        opts = []
        for idx, m in enumerate(self.liked_music, start=1):
            title = str(m.get("title", "제목 없음"))[:60]
            artist = str(m.get("artist", "-"))[:35]
            plat = str(m.get("platform", "Spotify"))
            opts.append(discord.SelectOption(
                label=f"{idx}. {title}"[:80],
                value=str(idx - 1),
                description=f"{artist} · {plat}"[:70],
                emoji="❤️"
            ))
        if opts:
            self.import_select.options = opts
            self.import_select.max_values = min(10, len(opts))
            self.import_select.disabled = False
        else:
            self.import_select.options = [discord.SelectOption(label="음악보관함이 비어 있습니다", value="NONE")]
            self.import_select.max_values = 1
            self.import_select.disabled = True

    @discord.ui.select(
        placeholder="❤️ 플레이리스트에 담을 보관함 곡을 선택하세요 (최대 10곡 동시 선택)...",
        min_values=1,
        max_values=1,
        row=0,
        options=[discord.SelectOption(label="음악보관함 곡 선택", value="NONE")],
    )
    async def import_select(self, interaction: discord.Interaction, select: discord.ui.Select):
        if not select.values or select.values[0] == "NONE" or not self.studio_view:
            await core.safe_defer(interaction, ephemeral=True)
            return
        await core.safe_defer(interaction, ephemeral=True)
        selected_indices = list(select.values)
        owner_id = self.studio_view.owner.id
        owner_name = self.studio_view.owner.display_name
        target_pl_id = self.studio_view.current_pl_id

        def _do_import_liked(data: dict):
            u_key = str(owner_id)
            profile = core.ensure_user_profile(data, u_key, owner_name)
            pls = core.ensure_user_playlists(profile, owner_name)
            target_pl = next((p for p in pls if p["id"] == target_pl_id), pls[0])

            added_cnt = 0
            for idx_str in selected_indices:
                if idx_str == "NONE":
                    continue
                idx = int(idx_str)
                if 0 <= idx < len(self.liked_music):
                    src = self.liked_music[idx]
                    plat = _parse_platform_input(src.get("platform", ""), target_pl.get("platform", "Spotify"))
                    norm_t = core.normalize_playlist_track({
                        "title": src.get("title", "제목 없음"),
                        "artist": src.get("artist", "아티스트 미지정"),
                        "platform": plat,
                        "url": src.get("url", ""),
                        "image": src.get("image"),
                        "memo": "❤️ 내 음악보관함에서 가져온 곡",
                    })
                    if not any(t.get("title") == norm_t["title"] and t.get("artist") == norm_t["artist"] for t in target_pl["tracks"]):
                        target_pl["tracks"].append(norm_t)
                        added_cnt += 1

            target_pl["updated_at"] = core.get_today_str()
            return data, added_cnt, target_pl.get("emoji", "🎧"), target_pl.get("name", "플레이리스트")

        fresh_data, added_cnt, t_em, t_nm = await core.async_mutate_data(_do_import_liked)
        self.studio_view.data = fresh_data

        if self.parent_message:
            try:
                await core.edit_v2(self.parent_message, embed=self.studio_view.build_embed(), view=self.studio_view)
            except Exception:
                pass

        await core.safe_edit_response(interaction, content=f"✅ 선택한 곡 중 `{added_cnt}곡`을 **`{t_em} {t_nm}`** 플레이리스트에 담았습니다!",
            view=None
        )


class SharedPlaylistView(core.SafeView):
    _v2_hero_cta = ('voice_play_shared_btn',)
    _v2_overflow_menus = (
        {
            'row': 2,
            'groups': (
                ('🛠️ 공유 플리 도구', ('platform_view_btn', 'shuffle_btn', 'clone_pl_btn', 'open_my_studio_btn')),
            ),
        },
    )
    _v2_overflow_descriptions = {
        'platform_view_btn': '표시 플랫폼(YT/SP/SC)을 전환합니다.',
        'shuffle_btn': '재생 목록을 무작위로 섞어 봅니다.',
        'clone_pl_btn': '이 공유 플레이리스트를 내 보관함에 복제합니다.',
        'open_my_studio_btn': '내 플레이리스트 스튜디오를 엽니다.',
    }
    _v2_collapsible_mode = "all"
    _v2_collapsible_keep_open = 1
    """
    [공유하기] 버튼 클릭 시 채널에 전송되는 공개 플레이리스트 쇼케이스 뷰.
    서버 멤버 누구나 페이지를 넘기며 감상하고, [🔊 음성채널 순차 자동재생]으로 함께 듣거나,
    플랫폼(유튜브/스포티파이/사운드클라우드) 전환, 좋아요(❤️), 내 플레이리스트로 스크랩(📥)할 수 있습니다.
    """
    def __init__(self, owner: discord.User, playlist_data: dict, items_per_page: int = 5):
        super().__init__(timeout=3600)
        self.owner = owner
        self.playlist = copy.deepcopy(playlist_data)
        self._is_placeholder = bool(
            isinstance(self.playlist, dict)
            and self.playlist.get("id") == "pl_1"
            and not self.playlist.get("tracks")
            and self.playlist.get("name") == "공유 플레이리스트"
        )
        self.display_platform = self.playlist.get("platform", "YouTube")
        if self.display_platform not in core.PLAYLIST_PLATFORMS:
            self.display_platform = "YouTube"
        self.items_per_page = items_per_page
        self.current_page = 0
        self.update_components()

    def _restore_from_message(self, interaction: discord.Interaction):
        import types
        msg = getattr(interaction, "message", None)
        if not msg:
            return
        embeds = getattr(msg, "embeds", None) or []
        pl_name = ""
        owner_name = ""
        if embeds:
            emb = embeds[0]
            title = getattr(emb, "title", None) or ""
            desc = getattr(emb, "description", None) or ""
            mt = re.search(r"\[(.+?)님의 공유 플리\]\s*(.+)$", title)
            if mt:
                owner_name = mt.group(1).strip()
                pl_name = mt.group(2).strip()
            mo = re.search(r"제작자:\*\*\s*<@!?(\d+)>", desc)
            if mo:
                oid = int(mo.group(1))
                guild = getattr(interaction, "guild", None)
                client = getattr(interaction, "client", None)
                resolved = (guild.get_member(oid) if guild else None) or (client.get_user(oid) if client else None)
                if resolved is None:
                    resolved = types.SimpleNamespace(
                        id=oid,
                        display_name=(owner_name or f"유저({oid})"),
                        mention=f"<@{oid}>",
                        display_avatar=None,
                    )
                self.owner = resolved

            track_ids_in_select: set[str] = set()
            page_from_btn: Optional[int] = None
            for row in getattr(msg, "components", []) or []:
                for comp in getattr(row, "children", []) or []:
                    cid = getattr(comp, "custom_id", "") or ""
                    lbl = getattr(comp, "label", "") or ""
                    if cid.endswith(":track_select") or getattr(comp, "options", None):
                        for opt in getattr(comp, "options", []) or []:
                            val = str(getattr(opt, "value", "") or "")
                            if val and val != "NONE":
                                track_ids_in_select.add(val)
                    mp_btn = re.search(r"📄\s*(\d+)\s*/", lbl)
                    if mp_btn:
                        page_from_btn = max(0, int(mp_btn.group(1)) - 1)

            if self.owner:
                owner_prof = core.safe_get_dict(core.get_cached_data_ro(), "user_profiles", str(self.owner.id))
                pls = owner_prof.get("playlists")
                if isinstance(pls, list):
                    found_pl = None
                    if pl_name:
                        found_pl = next((p for p in pls if isinstance(p, dict) and p.get("name") == pl_name), None)
                    if found_pl is None and track_ids_in_select:
                        found_pl = next(
                            (
                                p for p in pls
                                if isinstance(p, dict)
                                and any(str(t.get("id")) in track_ids_in_select for t in (p.get("tracks") or []) if isinstance(t, dict))
                            ),
                            None,
                        )
                    if found_pl is not None:
                        self.playlist = copy.deepcopy(found_pl)
                        self._is_placeholder = False

            for ln in desc.splitlines():
                if "현재 선택 플랫폼" in ln:
                    if "Spotify" in ln:
                        self.display_platform = "Spotify"
                    elif "SoundCloud" in ln:
                        self.display_platform = "SoundCloud"
                    else:
                        self.display_platform = "YouTube"
                    break

            restored_page = None
            for f in getattr(emb, "fields", []) or []:
                mp_f = re.search(r"\(페이지\s*(\d+)\s*/\s*(\d+)\)", getattr(f, "name", "") or "")
                if mp_f:
                    restored_page = max(0, int(mp_f.group(1)) - 1)
                    break
            if restored_page is None and page_from_btn is not None:
                restored_page = page_from_btn
            if restored_page is not None:
                self.current_page = restored_page
        self.current_page = max(0, min(self.current_page, self.max_page))
        self.update_components()

    @property
    def max_page(self) -> int:
        tracks = self.playlist.get("tracks", [])
        if not tracks:
            return 0
        return (len(tracks) - 1) // self.items_per_page

    def get_page_tracks(self) -> list:
        tracks = self.playlist.get("tracks", [])
        start = self.current_page * self.items_per_page
        return tracks[start:start + self.items_per_page]

    def update_components(self):
        tracks = self.playlist.get("tracks", [])
        self.prev_btn.disabled = (self.current_page <= 0)
        self.next_btn.disabled = (self.current_page >= self.max_page)
        self.page_btn.label = f"{self.current_page + 1}/{self.max_page + 1}"
        self.shuffle_btn.disabled = (len(tracks) == 0)
        self.voice_play_shared_btn.disabled = (len(tracks) == 0)

        p_meta = core.PLAYLIST_PLATFORMS.get(self.display_platform, core.PLAYLIST_PLATFORMS["YouTube"])
        self.platform_view_btn.label = f"{p_meta['short']}"
        self.platform_view_btn.emoji = None

        likes_cnt = len(self.playlist.get("likes", []))
        self.like_pl_btn.label = f"❤️ 좋아요 ({likes_cnt})"

        page_tracks = self.get_page_tracks()
        if not page_tracks:
            self.track_select.options = [discord.SelectOption(label="수록된 곡이 없습니다", value="NONE")]
            self.track_select.disabled = True
        else:
            opts = []
            start_idx = self.current_page * self.items_per_page
            for idx, t in enumerate(page_tracks, start=start_idx + 1):
                t_plat = t.get("platform", "YouTube")
                t_emoji = core.PLAYLIST_PLATFORMS.get(t_plat, core.PLAYLIST_PLATFORMS["YouTube"])["emoji"]
                label = f"{idx:02d}. {t.get('title', '제목 없음')}"[:95]
                desc = f"{t.get('artist', '-')} · 이 순번부터 음성채널 재생 또는 링크 듣기"[:95]
                opts.append(discord.SelectOption(label=label, value=str(t.get("id")), description=desc, emoji=t_emoji))
            self.track_select.options = opts
            self.track_select.disabled = False

    def build_embed(self) -> discord.Embed:
        self.update_components()
        tracks = self.playlist.get("tracks", [])
        p_meta = core.PLAYLIST_PLATFORMS.get(self.display_platform, core.PLAYLIST_PLATFORMS["YouTube"])
        r, g, b = p_meta["color"]
        likes_cnt = len(self.playlist.get("likes", []))
        share_cnt = int(self.playlist.get("share_count", 1))

        embed = discord.Embed(
            title=f"📢 {self.playlist.get('emoji', '🎧')} [{self.owner.display_name}님의 공유 플리] {self.playlist.get('name', '플레이리스트')}",
            description=(
                f"> 💬 *\"{self.playlist.get('desc', '함께 듣고 싶은 나만의 음악 플레이리스트 ✨')}\"*\n\n"
                f"• 👤 **제작자:** {self.owner.mention}  |  ❤️ **추천수:** **`{likes_cnt:,}개`** (공유 `{share_cnt:,}회`)\n"
                f"• 🌐 **현재 선택 플랫폼:** **{p_meta['label']}**\n"
                f"• 💿 **총 수록곡:** **`{len(tracks):,}곡`**"
            ),
            color=discord.Color.from_rgb(r, g, b),
            timestamp=datetime.datetime.now(core.KST)
        )
        embed.set_author(
            name=f"{self.owner.display_name}님의 뮤직 쇼케이스",
            icon_url=getattr(getattr(self.owner, "display_avatar", None), "url", None),
        )

        page_tracks = self.get_page_tracks()
        if not page_tracks:
            embed.add_field(name="📭 수록곡 없음", value="아직 플레이리스트에 담긴 곡이 없습니다.", inline=False)
        else:
            start_idx = self.current_page * self.items_per_page
            lines = []
            for idx, raw_t in enumerate(page_tracks, start=start_idx + 1):
                t = core.normalize_playlist_track(raw_t)
                orig_emoji = core.PLAYLIST_PLATFORMS.get(t["platform"], core.PLAYLIST_PLATFORMS["YouTube"])["emoji"]
                active_url = _get_track_url_for_platform(t, self.display_platform)
                memo_str = f"\n   └ 💬 *\"{t['memo']}\"*" if t.get("memo") else ""
                lines.append(
                    f"**`#{idx:02d}.`** {orig_emoji} **[{t['title']}]({active_url})** — `{t['artist']}`\n"
                    f"   └ 🔗 [📺YouTube]({t['yt_url']}) · [🟢Spotify]({t['sp_url']}) · [☁️SoundCloud]({t['sc_url']}){memo_str}"
                )
            embed.add_field(
                name=f"🎶 순번별 수록곡 리스트 (페이지 {self.current_page + 1} / {self.max_page + 1})",
                value="\n\n".join(lines)[:1020],
                inline=False
            )
            first_img = next((t.get("image") for t in page_tracks if t.get("image")), None)
            if first_img:
                embed.set_thumbnail(url=first_img)

        return embed

    async def _guard_placeholder(self, interaction: discord.Interaction) -> bool:
        if self._is_placeholder:
            await core.safe_send_response(
                interaction,
                "⚠️ 원본 플레이리스트 정보를 찾을 수 없습니다 (삭제되었거나 이름이 변경되었을 수 있습니다).",
                ephemeral=True,
            )
            return False
        return True

    @discord.ui.button(label="◀", style=discord.ButtonStyle.secondary, row=0)
    async def prev_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not await self._guard_placeholder(interaction):
            return
        self.current_page = max(0, self.current_page - 1)
        await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)

    @discord.ui.button(label="1/1", style=discord.ButtonStyle.secondary, disabled=True, row=0)
    async def page_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        await core.safe_defer(interaction)

    @discord.ui.button(label="▶", style=discord.ButtonStyle.secondary, row=0)
    async def next_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not await self._guard_placeholder(interaction):
            return
        self.current_page = min(self.max_page, self.current_page + 1)
        await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)

    @discord.ui.button(label="YouTube", style=discord.ButtonStyle.primary, row=0)
    async def platform_view_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not await self._guard_placeholder(interaction):
            return
        order = ["YouTube", "Spotify", "SoundCloud"]
        cur_idx = order.index(self.display_platform) if self.display_platform in order else 0
        self.display_platform = order[(cur_idx + 1) % len(order)]
        await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)

    @discord.ui.button(label="랜덤", style=discord.ButtonStyle.secondary, row=0)
    async def shuffle_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not await self._guard_placeholder(interaction):
            return
        tracks = self.playlist.get("tracks", [])
        if not tracks:
            await core.safe_send_response(interaction, "📭 플레이리스트에 수록된 곡이 없습니다.", ephemeral=True)
            return
        chosen = random.choice(tracks)
        detail_view = PlaylistTrackDetailView(chosen, self.owner.id, self.playlist.get("id", "pl_default"))
        embed = detail_view.build_embed()
        embed.title = f"🔀 [{self.playlist.get('name')}] 랜덤 추천곡 — {chosen.get('title')}"
        await core.safe_send_response(interaction, embed=embed, view=detail_view, ephemeral=True)

    @discord.ui.select(placeholder="🎧 수록곡 선택 (음성채널 재생 및 3대 플랫폼 바로 듣기)...", row=1, options=[discord.SelectOption(label="곡 선택", value="NONE")])
    async def track_select(self, interaction: discord.Interaction, select: discord.ui.Select):
        val = select.values[0]
        if val == "NONE":
            await core.safe_defer(interaction)
            return
        chosen = next((t for t in self.playlist.get("tracks", []) if str(t.get("id")) == val), None)
        if not chosen and self.owner:
            d = core.get_cached_data_ro()
            owner_prof = core.safe_get_dict(d, "user_profiles", str(self.owner.id))
            for pl in owner_prof.get("playlists", []) if isinstance(owner_prof.get("playlists"), list) else []:
                if isinstance(pl, dict):
                    hit = next((t for t in pl.get("tracks", []) if isinstance(t, dict) and str(t.get("id")) == val), None)
                    if hit:
                        self.playlist = pl
                        chosen = hit
                        break
        if not chosen:
            await core.safe_send_response(interaction, "❌ 선택한 곡 정보를 찾을 수 없습니다.", ephemeral=True)
            return
        detail_view = PlaylistTrackDetailView(chosen, self.owner.id, self.playlist.get("id", "pl_default"))
        await core.safe_send_response(interaction, embed=detail_view.build_embed(), view=detail_view, ephemeral=True)

    @discord.ui.button(label="🔊 음성재생", style=discord.ButtonStyle.success, row=2)
    async def voice_play_shared_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not await self._guard_placeholder(interaction):
            return
        await start_voice_playlist_from_interaction(interaction, self.owner, self.playlist, start_index=0)

    @discord.ui.button(label="❤️ 좋아요 (0)", style=discord.ButtonStyle.danger, row=2)
    async def like_pl_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not await self._guard_placeholder(interaction):
            return
        await core.safe_defer(interaction)
        u_str = str(interaction.user.id)

        def _toggle_like(data: dict):
            owner_prof = core.ensure_user_profile(data, self.owner.id, self.owner.display_name)
            pls = core.ensure_user_playlists(owner_prof, self.owner.display_name)
            target_pl = next((p for p in pls if p["id"] == self.playlist.get("id")), None)
            if target_pl is None:
                return core.skip_save((None, None))
            likes = list(target_pl.get("likes") or [])
            if u_str in likes:
                likes = [x for x in likes if x != u_str]
                liked_now = False
            else:
                likes.append(u_str)
                liked_now = True
            target_pl["likes"] = likes
            return likes, liked_now

        new_likes, liked_now = await core.async_mutate_data(_toggle_like)
        if new_likes is None:
            likes = self.playlist.setdefault("likes", [])
            if u_str in likes:
                likes.remove(u_str)
                liked_now = False
            else:
                likes.append(u_str)
                liked_now = True
        else:
            self.playlist["likes"] = list(new_likes)

        action_msg = (
            f"❤️ **{self.owner.display_name}**님의 **`{self.playlist.get('name')}`** 플레이리스트에 좋아요를 눌렀습니다!"
            if liked_now
            else f"💔 **{self.playlist.get('name')}** 플레이리스트 좋아요를 취소했습니다."
        )

        await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)
        await interaction.followup.send(action_msg, ephemeral=True)

    @discord.ui.button(label="📥 스크랩", style=discord.ButtonStyle.secondary, row=2)
    async def clone_pl_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        if not await self._guard_placeholder(interaction):
            return
        if interaction.user.id == self.owner.id:
            await core.safe_send_response(interaction, "ℹ️ 본인이 만든 플레이리스트입니다.", ephemeral=True)
            return

        await core.safe_defer(interaction, ephemeral=True)
        today_s = core.get_today_str()
        cloned_pl = {
            "id": f"pl_{int(time.time())}_{random.randint(100, 999)}",
            "name": f"[{self.owner.display_name}] {self.playlist.get('name', '공유 플리')}"[:50],
            "desc": self.playlist.get("desc", "공유받은 플레이리스트"),
            "emoji": self.playlist.get("emoji", "🎧"),
            "platform": self.playlist.get("platform", "YouTube"),
            "tracks": copy.deepcopy(self.playlist.get("tracks", [])),
            "likes": [],
            "share_count": 0,
            "created_at": today_s,
            "updated_at": today_s,
        }

        def _clone_pl(data: dict) -> bool:
            my_prof = core.ensure_user_profile(data, interaction.user.id, interaction.user.display_name)
            my_pls = core.ensure_user_playlists(my_prof, interaction.user.display_name)
            if len(my_pls) >= 20:
                return core.skip_save(False)
            my_pls.append(cloned_pl)
            return True

        if not await core.async_mutate_data(_clone_pl):
            await interaction.followup.send("❌ 내 플레이리스트 슬롯(최대 20개)이 가득 찼습니다.", ephemeral=True)
            return

        await interaction.followup.send(
            f"📥 **{self.owner.display_name}**님의 **`{self.playlist.get('name')}`** 플레이리스트(`{len(cloned_pl['tracks'])}곡`)를 내 보관함으로 복사했습니다.",
            ephemeral=True
        )

    @discord.ui.button(label="🛠️ 플리 만들기", style=discord.ButtonStyle.primary, row=2)
    async def open_my_studio_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        await core.safe_defer(interaction, ephemeral=True)
        data = await asyncio.to_thread(core.load_data)
        studio = PlaylistStudioView(interaction.user, interaction.user, data)
        await core.send_v2(interaction.followup, embed=studio.build_embed(), view=studio, ephemeral=True, wait=True)


class PlaylistStudioView(core.SafeView):
    _v2_hero_cta = ('voice_autoplay_btn',)
    _v2_overflow_menus = (
        {
            'row': 3,
            'groups': (
                ('🛠️ 플리 관리', ('import_liked_btn', 'create_pl_btn', 'edit_pl_btn', 'share_pl_btn', 'import_url_btn', 'convenience_tools_btn')),
                ('⚠️ 삭제', ('delete_pl_btn', 'delete_tracks_btn')),
            ),
        },
    )
    _v2_overflow_descriptions = {
        'import_liked_btn': '좋아요한 음악 보관함에서 곡을 가져옵니다.',
        'create_pl_btn': '새 플레이리스트를 만듭니다.',
        'edit_pl_btn': '현재 플레이리스트 이름을·설명을 수정합니다.',
        'share_pl_btn': '플레이리스트를 채널에 공유합니다.',
        'import_url_btn': '외부 플레이리스트 링크로 곡을 불러옵니다.',
        'convenience_tools_btn': '정렬·중복정리 등 편집 도구를 엽니다.',
        'delete_pl_btn': '현재 플레이리스트를 삭제합니다.',
        'delete_tracks_btn': '여러 곡을 선택해 삭제합니다.',
    }
    _v2_collapsible_mode = "all"
    _v2_collapsible_keep_open = 1
    """
    이용자가 직접 디스코드 봇 내에서 플레이리스트를 생성·편집하고,
    플랫폼(유튜브 / 스포티파이 / 사운드클라우드)을 선택해 곡을 담으며,
    [🔊 음성채널 순차 자동재생] 및 [📢 채널에 공유하기]를 실행할 수 있는 올인원 스튜디오 뷰
    """
    def __init__(self, viewer: discord.User, owner: discord.User, data: dict, initial_pl_id: Optional[str] = None, items_per_page: int = 5):
        super().__init__(timeout=600)
        self.viewer = viewer
        self.owner = owner
        self.is_owner = (viewer.id == owner.id)
        self.data = data
        self.items_per_page = items_per_page
        self.current_page = 0

        pls = self.get_playlists()
        if initial_pl_id and any(p["id"] == initial_pl_id for p in pls):
            self.current_pl_id = initial_pl_id
        else:
            self.current_pl_id = pls[0]["id"]

        self.update_components()

    def _restore_from_message(self, interaction: discord.Interaction):
        msg = getattr(interaction, "message", None)
        if not msg:
            return
        embeds = getattr(msg, "embeds", None) or []
        if embeds:
            emb = embeds[0]
            auth_name = getattr(getattr(emb, "author", None), "name", None) or ""
            title = getattr(emb, "title", None) or ""
            owner_name = ""
            ma = re.match(r"^(.+?)님의 뮤직 스튜디오$", auth_name)
            if ma:
                owner_name = ma.group(1).strip()
            else:
                mt = re.search(r"^\S+\s+(.+?)님의 플레이리스트\s*—", title)
                if mt:
                    owner_name = mt.group(1).strip()
            if owner_name and owner_name != getattr(self.owner, "display_name", "") and interaction.guild:
                matches = [mem for mem in getattr(interaction.guild, "members", []) if mem.display_name == owner_name]
                if len(matches) == 1:
                    self.owner = matches[0]
                    self.is_owner = (self.viewer.id == self.owner.id)

        pls = self.get_playlists()
        valid_ids = {p["id"] for p in pls}
        page_from_btn: Optional[int] = None
        for row in getattr(msg, "components", []) or []:
            for comp in getattr(row, "children", []) or []:
                cid = getattr(comp, "custom_id", "") or ""
                lbl = getattr(comp, "label", "") or ""
                if cid.endswith(":playlist_select"):
                    for opt in getattr(comp, "options", []) or []:
                        if getattr(opt, "default", False) and getattr(opt, "value", None) in valid_ids:
                            self.current_pl_id = str(opt.value)
                            break
                mp_btn = re.search(r"📄\s*(\d+)\s*/", lbl)
                if mp_btn:
                    page_from_btn = max(0, int(mp_btn.group(1)) - 1)

        restored_page = None
        if embeds:
            for f in getattr(embeds[0], "fields", []) or []:
                mp_f = re.search(r"\(페이지\s*(\d+)\s*/\s*(\d+)\)", getattr(f, "name", "") or "")
                if mp_f:
                    restored_page = max(0, int(mp_f.group(1)) - 1)
                    break
        if restored_page is None and page_from_btn is not None:
            restored_page = page_from_btn
        if restored_page is not None:
            self.current_page = restored_page
        self.current_page = max(0, min(self.current_page, self.max_page))
        self.update_components()

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        if not await super().interaction_check(interaction):
            return False
        if interaction.user.id != self.viewer.id:
            await core.safe_send_response(
                interaction,
                f"❌ **{self.viewer.display_name}**님 전용 플레이리스트입니다.",
                ephemeral=True
            )
            return False
        return True

    def get_playlists(self) -> list:
        profile = core.ensure_user_profile(self.data, self.owner.id, self.owner.display_name)
        return core.ensure_user_playlists(profile, self.owner.display_name)

    def get_current_playlist(self) -> dict:
        pls = self.get_playlists()
        found = next((p for p in pls if p["id"] == self.current_pl_id), None)
        if not found:
            self.current_pl_id = pls[0]["id"]
            return pls[0]
        return found

    @property
    def max_page(self) -> int:
        tracks = self.get_current_playlist().get("tracks", [])
        if not tracks:
            return 0
        return (len(tracks) - 1) // self.items_per_page

    def get_page_tracks(self) -> list:
        tracks = self.get_current_playlist().get("tracks", [])
        start = self.current_page * self.items_per_page
        return tracks[start:start + self.items_per_page]

    def update_components(self):
        pls = self.get_playlists()
        cur_pl = self.get_current_playlist()
        tracks = cur_pl.get("tracks", [])
        plat = cur_pl.get("platform", "YouTube")
        p_meta = core.PLAYLIST_PLATFORMS.get(plat, core.PLAYLIST_PLATFORMS["YouTube"])

        self.prev_btn.disabled = (self.current_page <= 0)
        self.next_btn.disabled = (self.current_page >= self.max_page)
        self.page_btn.label = f"{self.current_page + 1}/{self.max_page + 1}"
        self.shuffle_btn.disabled = (len(tracks) == 0)
        self.voice_autoplay_btn.disabled = (len(tracks) == 0)

        self.platform_cycle_btn.label = f"{p_meta['short']}"
        self.platform_cycle_btn.emoji = None

        # Row 1: 플레이리스트 선택 드롭다운
        pl_opts = []
        for idx, p in enumerate(pls[:25], start=1):
            p_cnt = len(p.get("tracks", []))
            p_plat = p.get("platform", "YouTube")
            p_short = core.PLAYLIST_PLATFORMS.get(p_plat, {}).get("short", p_plat[:2])
            is_sel = (p["id"] == cur_pl["id"])
            p_em = p.get("emoji", "🎧")
            pl_opts.append(discord.SelectOption(
                label=f"{p_em}{idx}.{p.get('name', '플리')[:14]}({p_cnt}·{p_short})"[:34],
                value=str(p["id"])[:60],
                default=is_sel
            ))
        self.playlist_select.options = pl_opts or [discord.SelectOption(label="플레이리스트 없음", value="NONE")]
        self.playlist_select.placeholder = f"📁 플리 전환 ({str(cur_pl.get('name', ''))[:16]} · {len(pls)}개)"[:60]

        # Row 2: 수록곡 선택 드롭다운
        page_tracks = self.get_page_tracks()
        if not page_tracks:
            self.track_select.options = [discord.SelectOption(label="수록곡 없음 — [➕ 곡 추가]를 눌러보세요", value="NONE")]
            self.track_select.disabled = True
        else:
            t_opts = []
            start_idx = self.current_page * self.items_per_page
            for idx, t in enumerate(page_tracks, start=start_idx + 1):
                t_plat = t.get("platform", "YouTube")
                t_emoji = core.PLAYLIST_PLATFORMS.get(t_plat, core.PLAYLIST_PLATFORMS["YouTube"])["emoji"]
                t_opts.append(discord.SelectOption(
                    label=f"{t_emoji}#{idx:02d} {t.get('title', '제목 없음')[:18]} - {str(t.get('artist', '-'))[:10]}"[:40],
                    value=str(t.get("id"))[:60],
                ))
            self.track_select.options = t_opts
            self.track_select.disabled = False

        # 소유자 여부에 따른 편집 버튼 제어
        self.add_track_btn.label = "곡추가"
        self.add_track_btn.disabled = not self.is_owner
        self.import_liked_btn.disabled = not self.is_owner
        self.create_pl_btn.disabled = not self.is_owner
        self.edit_pl_btn.disabled = not self.is_owner
        self.delete_pl_btn.disabled = (not self.is_owner) or (len(pls) <= 1 and len(tracks) == 0)
        self.convenience_tools_btn.disabled = not self.is_owner
        self.import_url_btn.disabled = not self.is_owner
        self.delete_tracks_btn.disabled = (not self.is_owner) or (len(tracks) == 0)

    def build_embed(self) -> discord.Embed:
        self.update_components()
        pls = self.get_playlists()
        cur_pl = self.get_current_playlist()
        tracks = cur_pl.get("tracks", [])
        plat = cur_pl.get("platform", "YouTube")
        p_meta = core.PLAYLIST_PLATFORMS.get(plat, core.PLAYLIST_PLATFORMS["YouTube"])
        r, g, b = p_meta["color"]
        likes_cnt = len(cur_pl.get("likes", []))
        share_cnt = int(cur_pl.get("share_count", 0))

        guide_line = core.build_button_guide(
            ("보관함", "찜한 곡 불러오기"),
            ("URL", "링크로 한꺼번에 담기"),
            ("편집도구", "정렬·중복정리·리모컨"),
        )
        embed = discord.Embed(
            title=f"{cur_pl.get('emoji', '🎧')} {self.owner.display_name}님의 플레이리스트 — {cur_pl.get('name')}",
            description=(
                f"> 💬 *\"{cur_pl.get('desc', '나만의 감성 음악 플레이리스트 ✨')}\"*\n\n"
                f"• 🌐 **선택된 스트리밍 플랫폼:** **{p_meta['label']}**\n"
                f"• 💿 **수록곡 수:** **`{len(tracks):,} / 100곡`**  |  📁 **보유 플리:** `{len(pls)} / 20개`\n"
                f"• ❤️ **받은 좋아요:** `{likes_cnt:,}개`  |  📢 **공유 횟수:** `{share_cnt:,}회`\n"
                f"{guide_line}"
            ),
            color=discord.Color.from_rgb(r, g, b),
            timestamp=datetime.datetime.now(core.KST)
        )
        embed.set_author(
            name=f"{self.owner.display_name}님의 뮤직 스튜디오",
            icon_url=getattr(getattr(self.owner, "display_avatar", None), "url", None),
        )

        page_tracks = self.get_page_tracks()
        if not page_tracks:
            embed.add_field(
                name="📭 수록곡 없음",
                value="수록된 곡이 없습니다.",
                inline=False
            )
        else:
            start_idx = self.current_page * self.items_per_page
            lines = []
            for idx, raw_t in enumerate(page_tracks, start=start_idx + 1):
                t = core.normalize_playlist_track(raw_t)
                orig_emoji = core.PLAYLIST_PLATFORMS.get(t["platform"], core.PLAYLIST_PLATFORMS["YouTube"])["emoji"]
                active_url = _get_track_url_for_platform(t, plat)
                memo_str = f"\n   └ 💬 *\"{t['memo']}\"*" if t.get("memo") else ""
                lines.append(
                    f"**`#{idx:02d}.`** {orig_emoji} **[{t['title']}]({active_url})** — `{t['artist']}`\n"
                    f"   └ 🔗 [📺YouTube]({t['yt_url']}) · [🟢Spotify]({t['sp_url']}) · [☁️SoundCloud]({t['sc_url']}){memo_str}"
                )
            field_text = ""
            for entry_line in lines:
                if len(field_text) + len(entry_line) + 2 > 1020:
                    field_text += "\n*(이하 생략...)*"
                    break
                field_text = f"{field_text}\n\n{entry_line}".strip() if field_text else entry_line

            embed.add_field(
                name=f"🎶 자동재생 순번별 수록곡 목록 (페이지 {self.current_page + 1} / {self.max_page + 1})",
                value=field_text or "수록곡을 불러올 수 없습니다.",
                inline=False
            )
            first_img = next((t.get("image") for t in page_tracks if t.get("image")), None)
            if first_img:
                embed.set_thumbnail(url=first_img)

        return embed

    @discord.ui.button(label="◀", style=discord.ButtonStyle.secondary, row=0)
    async def prev_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        self.current_page = max(0, self.current_page - 1)
        await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)

    @discord.ui.button(label="1/1", style=discord.ButtonStyle.secondary, disabled=True, row=0)
    async def page_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        await core.safe_defer(interaction)

    @discord.ui.button(label="▶", style=discord.ButtonStyle.secondary, row=0)
    async def next_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        self.current_page = min(self.max_page, self.current_page + 1)
        await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)

    @discord.ui.button(label="YouTube", style=discord.ButtonStyle.primary, row=0)
    async def platform_cycle_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        order = ["YouTube", "Spotify", "SoundCloud"]
        cur_pl = self.get_current_playlist()
        cur_plat = cur_pl.get("platform", "YouTube")
        next_plat = order[(order.index(cur_plat) + 1) % len(order)] if cur_plat in order else "YouTube"
        cur_pl["platform"] = next_plat

        await core.safe_defer(interaction)
        await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)

        if interaction.user.id == self.owner.id:
            async def _bg_save():
                try:
                    def _set_pl_plat(data: dict):
                        prof = core.ensure_user_profile(data, self.owner.id, self.owner.display_name)
                        pls = core.ensure_user_playlists(prof, self.owner.display_name)
                        target = next((p for p in pls if p["id"] == self.current_pl_id), pls[0] if pls else None)
                        if target:
                            target["platform"] = next_plat
                        return data

                    self.data = await core.async_mutate_data(_set_pl_plat)
                except Exception as e:
                    print(f"⚠️ 플랫폼 변경 비동기 저장 중 예외 발생: {e}", flush=True)
            core.spawn_background_task(_bg_save(), name="music_playlist_save")

    @discord.ui.button(label="랜덤", style=discord.ButtonStyle.secondary, row=0)
    async def shuffle_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        cur_pl = self.get_current_playlist()
        tracks = cur_pl.get("tracks", [])
        if not tracks:
            await core.safe_send_response(interaction, "📭 플레이리스트에 수록된 곡이 없습니다.", ephemeral=True)
            return
        chosen = random.choice(tracks)
        detail_view = PlaylistTrackDetailView(
            chosen,
            self.owner.id,
            cur_pl["id"],
            parent_studio=self if interaction.user.id == self.owner.id else None,
            parent_message=interaction.message
        )
        embed = detail_view.build_embed()
        embed.title = f"🔀 [{cur_pl.get('name')}] 랜덤 선곡 — {chosen.get('title')}"
        await core.safe_send_response(interaction, embed=embed, view=detail_view, ephemeral=True)

    @discord.ui.select(placeholder="📁 내 플레이리스트 전환...", row=1, options=[discord.SelectOption(label="기본 플레이리스트", value="pl_default")])
    async def playlist_select(self, interaction: discord.Interaction, select: discord.ui.Select):
        val = select.values[0]
        if val == "NONE":
            await core.safe_defer(interaction)
            return
        await core.safe_defer(interaction)
        pls = self.get_playlists()
        if any(p["id"] == val for p in pls):
            self.current_pl_id = val
        else:
            self.current_pl_id = pls[0]["id"]
        self.current_page = 0
        await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)

    @discord.ui.select(placeholder="🎵 수록곡 선택 (이 순번부터 음성채널 재생 / 순번 변경 / 삭제)...", row=2, options=[discord.SelectOption(label="수록곡 없음", value="NONE")])
    async def track_select(self, interaction: discord.Interaction, select: discord.ui.Select):
        val = select.values[0]
        if val == "NONE":
            await core.safe_defer(interaction)
            return
        cur_pl = self.get_current_playlist()
        chosen = next((t for t in cur_pl.get("tracks", []) if str(t.get("id")) == val), None)
        if not chosen:
            for pl in self.get_playlists():
                hit = next((t for t in pl.get("tracks", []) if isinstance(t, dict) and str(t.get("id")) == val), None)
                if hit:
                    cur_pl = pl
                    self.current_pl_id = pl["id"]
                    chosen = hit
                    break
        if not chosen:
            await core.safe_send_response(interaction, "❌ 선택한 곡을 찾을 수 없습니다.", ephemeral=True)
            return
        detail_view = PlaylistTrackDetailView(
            chosen,
            self.owner.id,
            cur_pl["id"],
            parent_studio=self if interaction.user.id == self.owner.id else None,
            parent_message=interaction.message
        )
        await core.safe_send_response(interaction, embed=detail_view.build_embed(), view=detail_view, ephemeral=True)

    @discord.ui.button(label="곡추가", style=discord.ButtonStyle.primary, row=3)
    async def add_track_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        if interaction.user.id != self.owner.id:
            await core.safe_send_response(interaction, "❌ 플레이리스트 소유자 본인만 곡을 추가할 수 있습니다.", ephemeral=True)
            return
        self.message = interaction.message
        await core.safe_send_modal(interaction, PlaylistAddTrackModal(self, parent_message=interaction.message))

    @discord.ui.button(label="보관함", style=discord.ButtonStyle.secondary, row=3)
    async def import_liked_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        if interaction.user.id != self.owner.id:
            await core.safe_send_response(interaction, "❌ 플레이리스트 소유자 본인만 이용할 수 있습니다.", ephemeral=True)
            return
        self.message = interaction.message
        await core.safe_defer(interaction, ephemeral=True)
        data = await asyncio.to_thread(core.load_data)
        self.data = data
        liked_raw = core.safe_get_dict(data, "user_profiles", str(self.owner.id)).get("liked_music")
        liked = [m for m in liked_raw if isinstance(m, dict)] if isinstance(liked_raw, list) else []
        if not liked:
            await core.safe_send_response(
                interaction,
                "📭 아직 `❤️ 내 음악 보관함`에 하트(❤️)를 눌러 저장한 곡이 없습니다!\n"
                "`/설정` (`🎧 음악 지금 추천`)에서 마음에 드는 곡에 `❤️ 보관함에 담기`를 누르거나 **`[곡추가]`** 버튼으로 직접 곡을 추가해 보세요.",
                ephemeral=True
            )
            return
        imp_view = ImportLikedMusicView(self, liked, parent_message=interaction.message)
        await core.safe_send_response(
            interaction,
            "❤️ **내 음악보관함**에서 현재 플레이리스트로 가져올 곡들을 선택해 주세요 (최대 10곡 동시 선택 가능):",
            view=imp_view,
            ephemeral=True
        )

    @discord.ui.button(label="새플리", style=discord.ButtonStyle.secondary, row=3)
    async def create_pl_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        if interaction.user.id != self.owner.id:
            await core.safe_send_response(interaction, "❌ 본인만 새 플레이리스트를 만들 수 있습니다.", ephemeral=True)
            return
        self.message = interaction.message
        await core.safe_send_modal(interaction, PlaylistCreateEditModal(self, is_edit=False, parent_message=interaction.message))

    @discord.ui.button(label="수정", style=discord.ButtonStyle.secondary, row=3)
    async def edit_pl_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        if interaction.user.id != self.owner.id:
            await core.safe_send_response(interaction, "❌ 플레이리스트 소유자 본인만 수정할 수 있습니다.", ephemeral=True)
            return
        self.message = interaction.message
        await core.safe_send_modal(interaction, PlaylistCreateEditModal(self, is_edit=True, parent_message=interaction.message))

    @discord.ui.button(label="삭제", style=discord.ButtonStyle.danger, row=3)
    async def delete_pl_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        if interaction.user.id != self.owner.id:
            await core.safe_send_response(interaction, "❌ 플레이리스트 소유자 본인만 삭제할 수 있습니다.", ephemeral=True)
            return
        cur_preview = self.get_current_playlist()
        pl_name = str(cur_preview.get("name") or "플레이리스트")
        pl_cnt = len(cur_preview.get("tracks") or [])
        if not await self.confirm_destructive_action(
            interaction,
            f"delete_pl:{self.current_pl_id}",
            f"⚠️ **`{pl_name}` 플레이리스트(총 `{pl_cnt}곡`)를 삭제합니다!**\n"
            "정말 삭제하시려면 **15초 이내에 `[삭제]` 버튼을 한 번 더** 눌러주세요.",
        ):
            return
        await core.safe_defer(interaction)

        def _delete_or_reset_pl(data: dict):
            prof = core.ensure_user_profile(data, self.owner.id, self.owner.display_name)
            pls = core.ensure_user_playlists(prof, self.owner.display_name)
            cur_pl = next((p for p in pls if p["id"] == self.current_pl_id), pls[0])
            deleted_name = cur_pl.get("name", "플레이리스트")

            if len(pls) <= 1:
                pls[0]["tracks"] = []
                pls[0]["name"] = "나만의 대표 플레이리스트"
                pls[0]["desc"] = "좋아하는 유튜브·스포티파이·사운드클라우드 곡들을 모아둔 리스트입니다 ✨"
                pls[0]["updated_at"] = core.get_today_str()
                next_pl_id = pls[0]["id"]
            else:
                prof["playlists"] = [p for p in pls if p["id"] != self.current_pl_id]
                next_pl_id = prof["playlists"][0]["id"]
            return data, deleted_name, next_pl_id

        fresh_data, deleted_name, next_pl_id = await core.async_mutate_data(_delete_or_reset_pl)
        self.current_pl_id = next_pl_id
        self.current_page = 0
        self.data = fresh_data
        await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)
        await interaction.followup.send(f"🗑️ **`{deleted_name}`** 플레이리스트를 정리했습니다.", ephemeral=True)

    # Row 4: 음성채널 순차 자동재생 & 채널 공유 & 순번/편의기능 & 음성리모컨
    @discord.ui.button(label="재생", style=discord.ButtonStyle.success, row=4)
    async def voice_autoplay_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        cur_pl = self.get_current_playlist()
        await start_voice_playlist_from_interaction(interaction, self.owner, cur_pl, start_index=0)

    @discord.ui.button(label="공유", style=discord.ButtonStyle.primary, row=4)
    async def share_pl_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        await core.safe_defer(interaction)

        def _inc_share(data: dict):
            prof = core.ensure_user_profile(data, self.owner.id, self.owner.display_name)
            pls = core.ensure_user_playlists(prof, self.owner.display_name)
            cur_pl = next((p for p in pls if p["id"] == self.current_pl_id), pls[0])
            if not cur_pl.get("tracks"):
                return core.skip_save((False, (data, None)))
            cur_pl["share_count"] = int(cur_pl.get("share_count", 0)) + 1
            return True, (data, copy.deepcopy(cur_pl))

        ok, res = await core.async_mutate_data(_inc_share)
        fresh_data, cur_pl = res
        self.data = fresh_data
        if not ok:
            await interaction.followup.send(
                "⚠️ 아직 플레이리스트에 담긴 곡이 없습니다! **`[곡추가]`** 버튼으로 최소 1곡 이상 담은 뒤 공유해 보세요.",
                ephemeral=True
            )
            return

        shared_view = SharedPlaylistView(self.owner, cur_pl)
        shared_embed = shared_view.build_embed()

        try:
            await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)
        except Exception:
            pass

        if interaction.channel:
            await core.send_v2(interaction.channel, content=f"🎧 {interaction.user.mention}님이 나만의 커스텀 플레이리스트 `{cur_pl.get('emoji', '🎧')} {cur_pl.get('name')}` 플레이리스트를 공유했습니다!",
                embed=shared_embed,
                view=shared_view)
            await interaction.followup.send("✅ 현재 채널에 플레이리스트를 멋지게 공유했습니다!", ephemeral=True)
        else:
            await core.send_v2(interaction.followup, embed=shared_embed, view=shared_view, wait=True)

    @discord.ui.button(label="URL", style=discord.ButtonStyle.secondary, row=4)
    async def import_url_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        if interaction.user.id != self.owner.id:
            await core.safe_send_response(interaction, "❌ 플레이리스트 소유자 본인만 이용할 수 있습니다.", ephemeral=True)
            return
        self.message = interaction.message
        await core.safe_send_modal(interaction, PlaylistImportUrlModal(self, parent_message=interaction.message))

    @discord.ui.button(label="편집도구", style=discord.ButtonStyle.secondary, row=4)
    async def convenience_tools_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        if interaction.user.id != self.owner.id:
            await core.safe_send_response(interaction, "❌ 플레이리스트 소유자 본인만 순번 및 일괄 편집 도구를 사용할 수 있습니다.", ephemeral=True)
            return
        conv_view = PlaylistConvenienceView(self, parent_message=interaction.message)
        await core.safe_send_response(
            interaction,
            "⚙️ **플레이리스트 편집 도구 모음**\n"
            "• **추가/이동:** `📋 여러곡추가` · `🔗 링크추가` · `🔢 순번이동`\n"
            "• **삭제:** `🗑️ 선택삭제`(여러 곡 체크) · `🔢 번호삭제`(예: `1, 4, 7-10`) · `💣 전체비우기`\n"
            "• **정렬:** `제목순` · `가수순` · `역순정렬` · `랜덤셔플`\n"
            "• **관리:** `🔍 곡 검색` · `🧹 중복정리` · `📄 플리복제` · `📃 목록 내보내기(.txt)` · `🎛️ 음성 리모컨`",
            view=conv_view,
            ephemeral=True
        )

    @discord.ui.button(label="곡삭제", style=discord.ButtonStyle.danger, row=4)
    async def delete_tracks_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        if interaction.user.id != self.owner.id:
            await core.safe_send_response(interaction, "❌ 플레이리스트 소유자 본인만 곡을 삭제할 수 있습니다.", ephemeral=True)
            return
        if not self.get_current_playlist().get("tracks"):
            await core.safe_send_response(interaction, "📭 삭제할 곡이 없습니다.", ephemeral=True)
            return
        self.message = interaction.message
        del_view = PlaylistTrackDeleteView(self, parent_message=interaction.message)
        await core.safe_send_response(interaction, del_view.build_content(), view=del_view, ephemeral=True)


# ==========================================
# 음악 Cog 명령어 등록
# ==========================================
class MusicCog(commands.Cog):
    def __init__(self, bot):
        self.bot = bot
        self._startup_247_restored = False

    async def cog_load(self):
        if not self._voice_247_watchdog.is_running():
            self._voice_247_watchdog.start()

    async def cog_unload(self):
        if self._voice_247_watchdog.is_running():
            self._voice_247_watchdog.cancel()

    @commands.Cog.listener()
    async def on_guild_remove(self, guild: discord.Guild):
        gid = getattr(guild, "id", None)
        if not gid:
            return
        player = _VOICE_PLAYERS.pop(int(gid), None)
        if player is not None:
            try:
                await player.stop_and_disconnect(clear_247=True)
            except Exception as e:
                print(f"⚠️ [음악 플레이어 퇴장 정리 예외] guild={gid}: {e}", flush=True)
        try:
            await asyncio.to_thread(core.clear_voice_247_config, int(gid))
        except Exception as e:
            print(f"⚠️ [24/7 설정 정리 예외] guild={gid}: {e}", flush=True)

    @tasks.loop(seconds=45)
    async def _voice_247_watchdog(self):
        """봇 재시작 시 원래 재생 중이던 24/7 플리를 자동 재입장·이어재생하고, 일시 단절 시 자동 복구합니다."""
        try:
            all_cfgs = await asyncio.to_thread(core.get_all_voice_247_configs)
        except Exception:
            return
        if not all_cfgs:
            self._startup_247_restored = True
            return

        now_ts = time.time()
        for gid_str, cfg in list(all_cfgs.items()):
            try:
                gid = int(gid_str)
            except (TypeError, ValueError):
                continue
            guild = self.bot.get_guild(gid)
            if not guild:
                continue

            player = get_voice_player(self.bot, guild)
            if player._stop_requested:
                continue
            player.stay_247 = True
            if now_ts < player._next_retry_at:
                continue

            try:
                vc = guild.voice_client
                if not vc or not vc.is_connected():
                    ok, reason = await player.restore_from_247_config(cfg)
                    if ok:
                        print(
                            f"✅ [24/7 자동복구] guild={guild.name}({gid}) pl={player.playlist_name} idx={player.current_index + 1}/{len(player.tracks)}",
                            flush=True,
                        )
                    elif reason.startswith("permanent:"):
                        print(f"⚠️ [24/7 자동해제] guild={guild.name}({gid}) reason={reason}", flush=True)
                        player.stay_247 = False
                        await asyncio.to_thread(core.clear_voice_247_config, gid)
                    else:
                        player._reconnect_failures = min(player._reconnect_failures + 1, 6)
                        backoff = min(300.0, 45.0 * (2 ** (player._reconnect_failures - 1)))
                        player._next_retry_at = time.time() + backoff
                        print(f"⚠️ [24/7 재접속 지연] guild={guild.name}({gid}) reason={reason} retry_in={int(backoff)}s", flush=True)
                elif not vc.is_playing() and not vc.is_paused() and not player.is_paused_flag:
                    if player.tracks and (now_ts - player._last_play_attempt_at) >= 20.0:
                        try:
                            async with player._skip_lock:
                                if not player._stop_requested and not vc.is_playing() and not vc.is_paused() and not player.is_paused_flag:
                                    await player._play_current_index(initial=False)
                        except Exception as e:
                            print(f"⚠️ [24/7 이어재생 워치독 예외] guild={gid}: {e}", flush=True)
                    elif not player.tracks:
                        await player.restore_from_247_config(cfg)
            except Exception as e:
                print(f"⚠️ [24/7 워치독 서버 처리 예외] guild={gid}: {e}", flush=True)

        self._startup_247_restored = True

    @_voice_247_watchdog.before_loop
    async def _before_voice_247_watchdog(self):
        await self.bot.wait_until_ready()
        await asyncio.sleep(5)

    @_voice_247_watchdog.error
    async def _on_voice_247_watchdog_error(self, error: BaseException):
        print(f"⚠️ [24/7 워치독 루프 예외 포착 — 다음 주기 계속 실행]: {error}", flush=True)

    @commands.Cog.listener()
    async def on_voice_state_update(self, member: discord.Member, before: discord.VoiceState, after: discord.VoiceState):
        """음성채널에 봇 혼자만 남겨졌을 때 자동 퇴장(24/7 상주 모드 ON 시 유지) 및 채널 이동 추적"""
        if not member.guild:
            return
        player = _VOICE_PLAYERS.get(member.guild.id)

        # 봇 자신이 관리자에 의해 다른 음성채널로 이동된 경우 24/7 대상 채널도 함께 갱신
        if self.bot.user and member.id == self.bot.user.id:
            if player and player.stay_247 and after.channel is not None and before.channel != after.channel:
                player._last_voice_channel_id = int(after.channel.id)
                player._schedule_persist_247()
            return

        vc = member.guild.voice_client
        if not vc or not vc.is_connected() or not vc.channel:
            return
        if player and getattr(player, "stay_247", False):
            return

        # 채널 내 일반 유저가 0명이 된 경우 5초 유예 후 자동 퇴장 (동시 퇴장 중복 실행 방지)
        human_cnt = sum(1 for m in vc.channel.members if not m.bot)
        if human_cnt == 0:
            pending_set = getattr(self, "_empty_dc_guilds", None)
            if pending_set is None:
                pending_set = set()
                self._empty_dc_guilds = pending_set
            gid = member.guild.id
            if gid in pending_set:
                return
            pending_set.add(gid)
            try:
                await asyncio.sleep(5)
                if player and getattr(player, "stay_247", False):
                    return
                vc_now = member.guild.voice_client
                if vc_now and vc_now.is_connected() and vc_now.channel:
                    if sum(1 for m in vc_now.channel.members if not m.bot) == 0:
                        if player and player.is_playing_flag:
                            ch = player.text_channel
                            await player.stop_and_disconnect()
                            if ch:
                                try:
                                    await core.send_v2(ch, content="🔇 음성채널에 모든 멤버가 퇴장하여 플레이리스트 자동재생을 마치고 대기 모드로 전환했습니다.")
                                except Exception:
                                    pass
                        else:
                            try:
                                if player:
                                    await player.stop_and_disconnect()
                                else:
                                    await vc_now.disconnect(force=False)
                            except Exception:
                                pass
            finally:
                pending_set.discard(gid)

    @app_commands.command(name="플레이리스트", description="유튜브·스포티파이·사운드클라우드로 나만의 플레이리스트를 만들고 음성채널 순차 자동재생 및 공유를 실행합니다.")
    @app_commands.autocomplete(플리선택=core.user_playlist_autocomplete)
    @app_commands.describe(
        동작="(선택) 스튜디오 열기 / 음성채널 순차 자동재생 / 리모컨 / 24/7 상주(봇주) / 곡 추가 / 플리 링크 가져오기 / 새 플리 / 공유",
        플랫폼="(선택) 기본 스트리밍 플랫폼 선택 (유튜브 / 스포티파이 / 사운드클라우드)",
        플리선택="(선택) 열거나 음성채널에서 재생/추가/공유할 내 플레이리스트 선택",
        곡제목또는링크="(곡 추가/가져오기 시) 곡 제목 또는 유튜브·스포티파이·사클 플리 링크 / (새 플리 생성 시) 플레이리스트 이름",
        아티스트="(빠른 곡 추가 시) 아티스트명 / (새 플리 생성 시) 플레이리스트 한줄 설명",
        유저="(선택) 다른 유저가 만든 플레이리스트를 구경하거나 내 음성채널에서 재생합니다."
    )
    @app_commands.choices(
        동작=[
            app_commands.Choice(name="🧭 내 플레이리스트 스튜디오 열기 (곡 관리·순번·자동재생·공유)", value="studio"),
            app_commands.Choice(name="🔗 링크로 플레이리스트 통째로 가져오기", value="import_url"),
            app_commands.Choice(name="🔊 음성채널에서 플리 1번 곡부터 순번대로 자동재생 시작", value="voice_play"),
            app_commands.Choice(name="🎛️ 현재 음성채널 재생 리모컨/대기열 열기", value="voice_remote"),
            app_commands.Choice(name="📻 24/7 상주 모드 켜기/끄기 (봇주 전용 · 재시작 자동복구)", value="voice_247"),
            app_commands.Choice(name="⏹️ 음성채널 자동재생 정지 및 퇴장", value="voice_stop"),
            app_commands.Choice(name="➕ 선택한 플레이리스트에 빠른 곡 추가", value="add_track"),
            app_commands.Choice(name="🗑️ 선택한 플레이리스트에서 곡 삭제하기", value="delete_tracks"),
            app_commands.Choice(name="📁 새 플레이리스트 만들기", value="create_pl"),
            app_commands.Choice(name="📢 현재 채널에 내 플레이리스트 바로 공유하기", value="share")
        ],
        플랫폼=[
            app_commands.Choice(name="📺 유튜브 (YouTube)", value="YouTube"),
            app_commands.Choice(name="🟢 스포티파이 (Spotify)", value="Spotify"),
            app_commands.Choice(name="☁️ 사운드클라우드 (SoundCloud)", value="SoundCloud")
        ]
    )
    async def playlist_cmd(
        self,
        interaction: discord.Interaction,
        동작: Optional[app_commands.Choice[str]] = None,
        플랫폼: Optional[app_commands.Choice[str]] = None,
        플리선택: Optional[str] = None,
        곡제목또는링크: Optional[str] = None,
        아티스트: Optional[str] = None,
        유저: Optional[discord.User] = None
    ):
        target_user = 유저 or interaction.user
        mode = 동작.value if 동작 else ("add_track" if 곡제목또는링크 else "studio")

        if mode == "voice_remote":
            if not interaction.guild:
                await core.safe_send_response(interaction, "❌ 서버 채널에서만 사용할 수 있습니다.", ephemeral=True)
                return
            player = get_voice_player(self.bot, interaction.guild)
            ctrl_view = VoicePlayerControlView(player)
            await core.safe_send_response(interaction, embed=ctrl_view.build_embed(), view=ctrl_view)
            return

        if mode == "voice_247":
            if not interaction.guild:
                await core.safe_send_response(interaction, "❌ 서버 채널에서만 사용할 수 있습니다.", ephemeral=True)
                return
            if not await _is_bot_owner(self.bot, interaction.user):
                await core.safe_send_response(
                    interaction,
                    "🚨 **권한 부족:** 24/7 상주 모드 ON/OFF는 **👑 봇 주인(소유자) 전용**입니다.",
                    ephemeral=True,
                )
                return
            player = get_voice_player(self.bot, interaction.guild)
            if player.stay_247:
                await core.safe_defer(interaction, ephemeral=True)
                _, msg = await player.set_stay_247(False)
                await player.refresh_control_panel()
                await interaction.followup.send(msg, ephemeral=True)
                return

            vc = interaction.guild.voice_client
            if vc and vc.is_connected() and player.tracks:
                await core.safe_defer(interaction, ephemeral=True)
                _, msg = await player.set_stay_247(True)
                await player.refresh_control_panel()
                await interaction.followup.send(msg, ephemeral=True)
                return

            # 재생 중이 아니라면, 봇 주인이 음성채널에 입장해 있고 플리에 곡이 있을 때 바로 재생 + 24/7 ON
            voice_state = interaction.user.voice if isinstance(interaction.user, discord.Member) else None
            if voice_state and voice_state.channel:
                data = await asyncio.to_thread(core.load_data)
                prof = core.ensure_user_profile(data, target_user.id, target_user.display_name)
                pls = core.ensure_user_playlists(prof, target_user.display_name)
                selected_pl = next((p for p in pls if p["id"] == 플리선택 or p["name"] == 플리선택), pls[0])
                if selected_pl.get("tracks"):
                    await core.safe_defer(interaction)
                    ok, start_msg = await player.start_playlist(
                        voice_channel=voice_state.channel,
                        text_channel=interaction.channel,
                        owner=target_user,
                        playlist_data=selected_pl,
                        start_index=0,
                    )
                    if not ok:
                        await interaction.followup.send(f"❌ **음성채널 재생 실패:** {start_msg}", ephemeral=True)
                        return
                    _, msg_247 = await player.set_stay_247(True)
                    ctrl_view = VoicePlayerControlView(player)
                    sent_msg = await core.send_v2(interaction.followup, content=f"{start_msg}\n{msg_247}",
                        embed=ctrl_view.build_embed(),
                        view=ctrl_view,
                        wait=True,)
                    player.control_message = sent_msg
                    if getattr(sent_msg, "id", None):
                        player._last_control_message_id = int(sent_msg.id)
                        player._schedule_persist_247()
                    return

            await core.safe_send_response(
                interaction,
                "❌ 먼저 음성채널에 입장해 플레이리스트를 재생 중인 상태에서 24/7 상주 모드를 켜 주세요!",
                ephemeral=True,
            )
            return

        if mode == "voice_stop":
            if not interaction.guild:
                await core.safe_send_response(interaction, "❌ 서버 채널에서만 사용할 수 있습니다.", ephemeral=True)
                return
            player = get_voice_player(self.bot, interaction.guild)
            if getattr(player, "stay_247", False):
                if not await _is_bot_owner(self.bot, interaction.user):
                    await core.safe_send_response(
                        interaction,
                        "🔒 현재 **👑 봇 주인이 24/7 상주 모드**를 켜두어 일반 멤버는 퇴장시킬 수 없습니다.",
                        ephemeral=True,
                    )
                    return
            else:
                can_ctrl, ctrl_err = _can_control_voice_player(interaction.user, interaction.guild)
                if not can_ctrl:
                    await core.safe_send_response(interaction, ctrl_err, ephemeral=True)
                    return
            await core.safe_defer(interaction)
            await player.stop_and_disconnect(clear_247=True)
            await interaction.followup.send("⏹️ 음성채널 플레이리스트 자동재생을 정지하고 퇴장했습니다.")
            return

        if 플랫폼 and target_user.id == interaction.user.id:
            def _set_plat(data: dict):
                prof = core.ensure_user_profile(data, target_user.id, target_user.display_name)
                pls = core.ensure_user_playlists(prof, target_user.display_name)
                sel = next((p for p in pls if p["id"] == 플리선택 or p["name"] == 플리선택), pls[0])
                sel["platform"] = 플랫폼.value
                return data, copy.deepcopy(sel), sel["id"]

            data, selected_pl_snap, selected_pl_id = await core.async_mutate_data(_set_plat)
        else:
            data = await asyncio.to_thread(core.load_data)
            prof = core.ensure_user_profile(data, target_user.id, target_user.display_name)
            pls = core.ensure_user_playlists(prof, target_user.display_name)
            sel = next((p for p in pls if p["id"] == 플리선택 or p["name"] == 플리선택), pls[0])
            selected_pl_snap = copy.deepcopy(sel)
            selected_pl_id = sel["id"]
        selected_pl_track_count = len(selected_pl_snap.get("tracks") or [])

        if mode == "voice_play":
            await start_voice_playlist_from_interaction(interaction, target_user, selected_pl_snap, start_index=0)
            return

        await core.safe_defer(interaction)

        # 만약 곡제목또는링크가 플레이리스트 링크(YouTube / Spotify / SoundCloud)이거나 동작이 import_url인 경우 자동 처리
        raw_target_str = (곡제목또는링크 or "").strip()
        allow_watch = (mode == "import_url")
        is_pl, _pl_plat = core.is_playlist_url(raw_target_str, allow_watch_with_list=allow_watch)
        if (is_pl or mode == "import_url") and target_user.id == interaction.user.id:
            if not raw_target_str:
                await interaction.followup.send("❌ 가져올 플레이리스트 링크(URL)를 `곡제목또는링크`에 입력해 주세요.", ephemeral=True)
                return
            meta, tracks, err = await core.extract_playlist_from_url(raw_target_str, max_tracks=100)
            if err or not tracks:
                await interaction.followup.send(f"❌ 플레이리스트에서 곡을 추출하지 못했습니다: {err or '수록곡 없음'}", ephemeral=True)
                return

            target_pl_id_arg = selected_pl_id if (mode == "add_track" and 플리선택) else None

            def _import_url_pl(fresh: dict):
                prof_f = core.ensure_user_profile(fresh, target_user.id, target_user.display_name)
                try:
                    t_pl, _cnt, action_msg = core.import_playlist_into_profile_sync(
                        prof_f,
                        target_user.display_name,
                        meta,
                        tracks,
                        target_pl_id=target_pl_id_arg,
                        custom_name=아티스트 or None
                    )
                except Exception as e:
                    return core.skip_save((False, str(e)))
                return True, (fresh, t_pl["id"], action_msg)

            ok, res = await core.async_mutate_data(_import_url_pl)
            if not ok:
                await interaction.followup.send(f"❌ 플레이리스트 가져오기 실패: {res}", ephemeral=True)
                return

            fresh_data, imp_pl_id, action_msg = res
            studio = PlaylistStudioView(interaction.user, target_user, fresh_data, initial_pl_id=imp_pl_id)
            embed = studio.build_embed()
            embed.set_author(name=f"🎉 플레이리스트 일괄 가져오기 완료! ({meta['platform']})", icon_url=getattr(getattr(target_user, "display_avatar", None), "url", None))
            sent_msg = await core.send_v2(interaction.followup, content=f"🎉 **{action_msg}**\n하단의 **`[🔊 음성채널 순차 자동재생]`** 버튼을 눌러 바로 감상하실 수 있습니다 ✨",
                embed=embed,
                view=studio,
                wait=True)
            studio.message = sent_msg
            return

        if mode == "create_pl" and target_user.id == interaction.user.id:
            if 곡제목또는링크 and 곡제목또는링크.strip():
                today_s = core.get_today_str()
                new_id = f"pl_{int(time.time())}_{random.randint(100, 999)}"
                new_plat = 플랫폼.value if 플랫폼 else "YouTube"
                new_pl = {
                    "id": new_id,
                    "name": 곡제목또는링크.strip()[:50],
                    "desc": (아티스트 or "나만의 감성 음악 플레이리스트 ✨").strip()[:120],
                    "emoji": "🎧",
                    "platform": new_plat,
                    "tracks": [],
                    "likes": [],
                    "share_count": 0,
                    "created_at": today_s,
                    "updated_at": today_s,
                }

                def _create_pl(fresh: dict):
                    prof_f = core.ensure_user_profile(fresh, target_user.id, target_user.display_name)
                    pls_f = core.ensure_user_playlists(prof_f, target_user.display_name)
                    if len(pls_f) >= 20:
                        return core.skip_save((False, None))
                    pls_f.append(new_pl)
                    return True, (fresh, new_pl["id"], 0)

                created_ok, res = await core.async_mutate_data(_create_pl)
                if not created_ok:
                    await interaction.followup.send("❌ 플레이리스트는 1인당 최대 **20개**까지만 만들 수 있습니다.", ephemeral=True)
                    return
                data, selected_pl_id, _ = res
            else:
                if len(core.ensure_user_playlists(core.ensure_user_profile(data, target_user.id, target_user.display_name), target_user.display_name)) >= 20:
                    await interaction.followup.send("❌ 플레이리스트는 1인당 최대 **20개**까지만 만들 수 있습니다.", ephemeral=True)
                    return

        elif mode == "add_track" and target_user.id == interaction.user.id:
            if not 곡제목또는링크 or not 곡제목또는링크.strip():
                studio = PlaylistStudioView(interaction.user, target_user, data, initial_pl_id=selected_pl_id)
                await core.send_v2(interaction.followup, "ℹ️ 추가할 곡 제목이 입력되지 않아 플레이리스트를 열었습니다.",
                    embed=studio.build_embed(),
                    view=studio, wait=True)
                return
            if len(selected_pl_snap.get("tracks", [])) >= 100:
                await interaction.followup.send("❌ 하나의 플레이리스트에는 최대 **100곡**까지만 담을 수 있습니다.", ephemeral=True)
                return
            use_plat = 플랫폼.value if 플랫폼 else selected_pl_snap.get("platform", "YouTube")
            resolved = await core.resolve_playlist_track(
                곡제목또는링크.strip(),
                artist_hint=(아티스트 or "").strip(),
                preferred_platform=use_plat
            )

            def _append_pl_track(fresh: dict):
                prof_f = core.ensure_user_profile(fresh, target_user.id, target_user.display_name)
                pls_f = core.ensure_user_playlists(prof_f, target_user.display_name)
                sel_f = next((p for p in pls_f if p["id"] == selected_pl_id or p["id"] == 플리선택 or p["name"] == 플리선택), pls_f[0])
                t_list = sel_f.setdefault("tracks", [])
                if len(t_list) >= 100:
                    return core.skip_save((fresh, sel_f["id"], len(t_list)))
                t_list.append(resolved)
                sel_f["updated_at"] = core.get_today_str()
                return fresh, sel_f["id"], len(t_list)

            data, selected_pl_id, added_len = await core.async_mutate_data(_append_pl_track)
            selected_pl_track_count = added_len

        elif mode == "delete_tracks" and target_user.id == interaction.user.id:
            if not selected_pl_snap.get("tracks"):
                await interaction.followup.send(f"📭 `{selected_pl_snap['emoji']} {selected_pl_snap['name']}`에 삭제할 곡이 없습니다.", ephemeral=True)
                return
            if 곡제목또는링크 and 곡제목또는링크.strip():
                raw_in = 곡제목또는링크.strip()

                def _del_pl_tracks(fresh: dict):
                    prof_f = core.ensure_user_profile(fresh, target_user.id, target_user.display_name)
                    pls_f = core.ensure_user_playlists(prof_f, target_user.display_name)
                    sel_f = next((p for p in pls_f if p["id"] == selected_pl_id or p["id"] == 플리선택 or p["name"] == 플리선택), pls_f[0])
                    tracks_f = sel_f.get("tracks", [])
                    if not tracks_f:
                        return core.skip_save(("empty", (fresh, sel_f["id"], sel_f.get("emoji", "🎧"), sel_f.get("name", "플레이리스트"), [])))
                    indices = _parse_index_spec(raw_in, len(tracks_f))
                    if indices:
                        idx_set = set(indices)
                        removed = [t for i, t in enumerate(tracks_f) if i in idx_set]
                        sel_f["tracks"] = [t for i, t in enumerate(tracks_f) if i not in idx_set]
                    else:
                        kw = raw_in.lower()
                        removed = []
                        kept = []
                        for t in tracks_f:
                            if kw in str(t.get("title", "")).lower() or kw in str(t.get("artist", "")).lower() or str(t.get("id")) == kw:
                                removed.append(t)
                            else:
                                kept.append(t)
                        if not removed:
                            return core.skip_save(("not_found", (fresh, sel_f["id"], sel_f.get("emoji", "🎧"), sel_f.get("name", "플레이리스트"), [])))
                        sel_f["tracks"] = kept
                    sel_f["updated_at"] = core.get_today_str()
                    return "ok", (fresh, sel_f["id"], sel_f.get("emoji", "🎧"), sel_f.get("name", "플레이리스트"), removed)

                del_status, del_res = await core.async_mutate_data(_del_pl_tracks)
                fresh_data, del_pl_id, d_emoji, d_name, removed = del_res
                if del_status == "empty":
                    await interaction.followup.send(f"📭 `{d_emoji} {d_name}`에 삭제할 곡이 없습니다.", ephemeral=True)
                    return
                if del_status == "not_found":
                    await interaction.followup.send(
                        f"❌ `{d_name}`에서 `{곡제목또는링크}`에 해당하는 곡 번호나 제목을 찾지 못했습니다.\n"
                        f"• 번호 입력 예시: `3`, `1, 4, 7`, `10-15`",
                        ephemeral=True
                    )
                    return
                studio = PlaylistStudioView(interaction.user, target_user, fresh_data, initial_pl_id=del_pl_id)
                await core.send_v2(interaction.followup, f"✅ `{d_emoji} {d_name}`에서 **{len(removed)}곡**을 삭제했습니다!\n"
                    f"{_format_removed_preview(removed)}",
                    embed=studio.build_embed(),
                    view=studio, wait=True)
                return
            else:
                studio = PlaylistStudioView(interaction.user, target_user, data, initial_pl_id=selected_pl_id)
                del_view = PlaylistTrackDeleteView(studio)
                await core.send_v2(interaction.followup, del_view.build_content(), view=del_view, ephemeral=True, wait=True)
                return

        elif mode == "share":
            def _share_pl(fresh: dict):
                prof_f = core.ensure_user_profile(fresh, target_user.id, target_user.display_name)
                pls_f = core.ensure_user_playlists(prof_f, target_user.display_name)
                sel_f = next((p for p in pls_f if p["id"] == selected_pl_id or p["id"] == 플리선택 or p["name"] == 플리선택), pls_f[0])
                if not sel_f.get("tracks"):
                    return core.skip_save((False, (fresh, sel_f["id"], None)))
                sel_f["share_count"] = int(sel_f.get("share_count", 0)) + 1
                return True, (fresh, sel_f["id"], copy.deepcopy(sel_f))

            share_ok, s_res = await core.async_mutate_data(_share_pl)
            fresh_data, s_pl_id, shared_pl_copy = s_res
            if not share_ok:
                studio = PlaylistStudioView(interaction.user, target_user, fresh_data, initial_pl_id=s_pl_id)
                await core.send_v2(interaction.followup, "⚠️ 아직 플레이리스트에 담긴 곡이 없습니다! 먼저 **`[➕ 곡 추가]`** 버튼으로 곡을 담은 뒤 공유해 보세요.",
                    embed=studio.build_embed(),
                    view=studio, wait=True)
                return
            shared_view = SharedPlaylistView(target_user, shared_pl_copy)
            await core.send_v2(interaction.followup, content=f"🎧 {interaction.user.mention}님이 플레이리스트 `{shared_pl_copy.get('emoji', '🎧')} {shared_pl_copy.get('name')}` 플레이리스트를 공유했습니다!",
                embed=shared_view.build_embed(),
                view=shared_view, wait=True)
            return

        studio = PlaylistStudioView(interaction.user, target_user, data, initial_pl_id=selected_pl_id)
        if mode == "add_track" and 곡제목또는링크:
            studio.current_page = max(0, (selected_pl_track_count - 1) // studio.items_per_page)
        sent_msg = await core.send_v2(interaction.followup, embed=studio.build_embed(), view=studio, wait=True)
        studio.message = sent_msg

    @app_commands.command(name="플리가져오기", description="유튜브·스포티파이·사운드클라우드 플레이리스트 링크를 입력하면 통째로 나만의 플레이리스트로 변환합니다.")
    @app_commands.autocomplete(기존플리선택=core.user_playlist_autocomplete)
    @app_commands.describe(
        링크="가져올 유튜브/스포티파이/사운드클라우드 플레이리스트 또는 앨범 링크 (URL)",
        이름="(선택) 새로 생성할 플레이리스트 이름 (미입력 시 원본 플리 제목으로 자동 지정)",
        기존플리선택="(선택) 새 플리 대신 기존에 있던 플레이리스트에 곡들을 이어서 담고 싶을 때 선택"
    )
    async def import_playlist_cmd(
        self,
        interaction: discord.Interaction,
        링크: str,
        이름: Optional[str] = None,
        기존플리선택: Optional[str] = None
    ):
        await core.safe_defer(interaction)
        raw_url = (링크 or "").strip()
        m_u = re.search(r"https?://[^\s<>\"']+", raw_url)
        if m_u:
            raw_url = m_u.group(0)
        if "list=rd" in raw_url.lower():
            await interaction.followup.send(
                "⚠️ 유튜브 자동 생성 믹스/라디오(`&list=RD...`) 링크는 유저 맞춤 임시 목록이어서 외부 일괄 가져오기를 지원하지 않습니다.\n"
                "유튜브 정규 공개 플레이리스트(`https://www.youtube.com/playlist?list=PL...`) 링크를 입력하시거나, 개별 곡 링크로 담아주세요!",
                ephemeral=True
            )
            return

        is_pl, plat = core.is_playlist_url(raw_url, allow_watch_with_list=True)
        if not is_pl:
            await interaction.followup.send(
                "❌ 입력하신 링크가 유효한 **YouTube, Spotify, SoundCloud** 플레이리스트나 앨범 링크가 아닙니다.\n"
                "• 유튜브: `https://www.youtube.com/playlist?list=...` 또는 `&list=...`\n"
                "• 스포티파이: `https://open.spotify.com/playlist/...` 또는 `.../album/...`\n"
                "• 사운드클라우드: `https://soundcloud.com/.../sets/...`",
                ephemeral=True
            )
            return

        meta, tracks, err = await core.extract_playlist_from_url(raw_url, max_tracks=100)
        if err or not tracks:
            await interaction.followup.send(f"❌ 플레이리스트에서 곡을 추출하지 못했습니다: {err or '수록곡 없음'}", ephemeral=True)
            return

        def _import_playlist(data: dict):
            prof = core.ensure_user_profile(data, interaction.user.id, interaction.user.display_name)
            target_pl_id = None
            if 기존플리선택:
                pls = core.ensure_user_playlists(prof, interaction.user.display_name)
                if any(p["id"] == 기존플리선택 for p in pls):
                    target_pl_id = 기존플리선택
            try:
                target_pl, _count, action_msg = core.import_playlist_into_profile_sync(
                    prof,
                    interaction.user.display_name,
                    meta,
                    tracks,
                    target_pl_id=target_pl_id,
                    custom_name=이름
                )
            except Exception as e:
                return core.skip_save((False, str(e)))
            return True, (data, target_pl["id"], action_msg)

        ok, res = await core.async_mutate_data(_import_playlist)
        if not ok:
            await interaction.followup.send(f"❌ 플레이리스트 생성/추가 실패: {res}", ephemeral=True)
            return

        fresh_data, target_pl_id, action_msg = res
        studio = PlaylistStudioView(interaction.user, interaction.user, fresh_data, initial_pl_id=target_pl_id)
        embed = studio.build_embed()
        embed.set_author(name=f"🎉 플레이리스트 일괄 가져오기 완료! ({meta['platform']})", icon_url=interaction.user.display_avatar.url)
        sent = await core.send_v2(interaction.followup, content=f"🎉 **{action_msg}**\n하단의 **`[🔊 음성채널 순차 자동재생]`** 버튼을 눌러 음성채널에서 바로 감상하실 수 있습니다 ✨",
            embed=embed,
            view=studio,
            wait=True)
        studio.message = sent

    @app_commands.command(name="플리곡삭제", description="내 플레이리스트에서 원하는 곡을 선택하거나 번호(예: 3 / 1,4,7 / 10-15) 또는 제목으로 삭제합니다.")
    @app_commands.autocomplete(플리선택=core.user_playlist_autocomplete, 곡=core.user_playlist_track_autocomplete)
    @app_commands.describe(
        곡="(선택) 삭제할 곡을 선택하거나 곡 번호(예: 3, 1-5, 1,4,7), 제목 입력 (미입력 시 곡 선택 삭제창 호출)",
        플리선택="(선택) 곡을 삭제할 내 플레이리스트 선택 (기본: 대표 플리)"
    )
    async def delete_playlist_track_cmd(
        self,
        interaction: discord.Interaction,
        곡: Optional[str] = None,
        플리선택: Optional[str] = None
    ):
        await core.safe_defer(interaction, ephemeral=True)

        if not 곡 or not 곡.strip():
            data = await asyncio.to_thread(core.load_data)
            prof = core.ensure_user_profile(data, interaction.user.id, interaction.user.display_name)
            pls = core.ensure_user_playlists(prof, interaction.user.display_name)
            target_pl = next((p for p in pls if p["id"] == 플리선택 or p["name"] == 플리선택), pls[0])
            if not target_pl.get("tracks"):
                await interaction.followup.send(f"📭 `{target_pl['emoji']} {target_pl['name']}`에 삭제할 곡이 없습니다.", ephemeral=True)
                return
            studio = PlaylistStudioView(interaction.user, interaction.user, data, initial_pl_id=target_pl["id"])
            del_view = PlaylistTrackDeleteView(studio)
            await core.send_v2(interaction.followup, del_view.build_content(), view=del_view, ephemeral=True, wait=True)
            return

        raw_in = 곡.strip()

        def _delete_tracks(data: dict):
            prof = core.ensure_user_profile(data, interaction.user.id, interaction.user.display_name)
            pls = core.ensure_user_playlists(prof, interaction.user.display_name)
            target_pl = next((p for p in pls if p["id"] == 플리선택 or p["name"] == 플리선택), pls[0])
            tracks = target_pl.get("tracks", [])
            if not tracks:
                return core.skip_save(("empty", (target_pl.get("emoji", "🎧"), target_pl.get("name", "플레이리스트"))))

            matched_by_id = [t for t in tracks if str(t.get("id")) == raw_in]
            if matched_by_id:
                removed = matched_by_id
                target_pl["tracks"] = [t for t in tracks if str(t.get("id")) != raw_in]
            else:
                indices = _parse_index_spec(raw_in, len(tracks))
                if indices:
                    idx_set = set(indices)
                    removed = [t for i, t in enumerate(tracks) if i in idx_set]
                    target_pl["tracks"] = [t for i, t in enumerate(tracks) if i not in idx_set]
                else:
                    kw = raw_in.lower()
                    removed = []
                    kept = []
                    for t in tracks:
                        if kw in str(t.get("title", "")).lower() or kw in str(t.get("artist", "")).lower():
                            removed.append(t)
                        else:
                            kept.append(t)
                    if not removed:
                        return core.skip_save(("not_found", target_pl.get("name", "플레이리스트")))
                    target_pl["tracks"] = kept

            target_pl["updated_at"] = core.get_today_str()
            return "ok", (target_pl.get("emoji", "🎧"), target_pl.get("name", "플레이리스트"), removed, len(target_pl["tracks"]))

        status, res = await core.async_mutate_data(_delete_tracks)
        if status == "empty":
            t_em, t_nm = res
            await interaction.followup.send(f"📭 `{t_em} {t_nm}`에 삭제할 곡이 없습니다.", ephemeral=True)
            return
        if status == "not_found":
            await interaction.followup.send(
                f"❌ `{res}`에서 `{곡}`에 해당하는 곡 번호나 제목을 찾지 못했습니다.\n"
                f"• 번호 입력 예시: `3`, `1, 4, 7`, `10-15`\n"
                f"• 곡 제목이나 아티스트명을 입력하거나 자동완성 목록에서 선택해 보세요.",
                ephemeral=True
            )
            return

        t_em, t_nm, removed, remaining_cnt = res
        await interaction.followup.send(
            f"✅ `{t_em} {t_nm}`에서 **{len(removed)}곡**을 삭제했습니다! (남은 곡: {remaining_cnt}곡)\n"
            f"{_format_removed_preview(removed)}",
            ephemeral=True
        )


    @app_commands.command(name="플리재생", description="내 음성채널에서 플레이리스트를 1번 곡부터 순번대로 즉시 자동재생합니다.")
    @app_commands.autocomplete(플리선택=core.user_playlist_autocomplete)
    @app_commands.describe(
        플리선택="(선택) 재생할 플레이리스트 선택 (기본: 내 대표 플레이리스트)",
        시작순번="(선택) 몇 번째 곡부터 재생할지 지정 (기본값: 1)",
        유저="(선택) 다른 유저의 플레이리스트를 재생할 경우 유저 선택"
    )
    async def play_playlist_cmd(
        self,
        interaction: discord.Interaction,
        플리선택: Optional[str] = None,
        시작순번: Optional[int] = 1,
        유저: Optional[discord.User] = None
    ):
        target_user = 유저 or interaction.user
        data = await asyncio.to_thread(core.load_data)
        prof = core.ensure_user_profile(data, target_user.id, target_user.display_name)
        pls = core.ensure_user_playlists(prof, target_user.display_name)
        selected_pl = next((p for p in pls if p["id"] == 플리선택 or p["name"] == 플리선택), pls[0])

        idx = max(0, (시작순번 or 1) - 1)
        if idx >= len(selected_pl.get("tracks", [])):
            idx = 0

        await start_voice_playlist_from_interaction(interaction, target_user, selected_pl, start_index=idx)


    @app_commands.command(name="플리곡추가", description="내 플레이리스트에 곡(제목 또는 유튜브·스포티파이·사클 링크)을 빠르게 추가합니다.")
    @app_commands.autocomplete(플리선택=core.user_playlist_autocomplete)
    @app_commands.describe(
        곡="곡 제목 또는 영상/트랙 링크 (유튜브·스포티파이·사클 플레이리스트 링크 입력 시 통째로 일괄 추가)",
        아티스트="(선택) 아티스트명 (검색 정확도 향상)",
        플리선택="(선택) 곡을 추가할 플레이리스트 선택 (기본: 대표 플리)",
        중복허용="(선택) 이미 등록된 곡이어도 중복으로 추가할지 여부 (기본: 거짓)"
    )
    async def add_playlist_track_cmd(
        self,
        interaction: discord.Interaction,
        곡: str,
        아티스트: Optional[str] = None,
        플리선택: Optional[str] = None,
        중복허용: Optional[bool] = False
    ):
        await core.safe_defer(interaction, ephemeral=True)
        raw_val = (곡 or "").strip()
        if "http://" in raw_val or "https://" in raw_val:
            m_u = re.search(r"https?://[^\s<>\"']+", raw_val)
            if m_u:
                raw_val = m_u.group(0)
        if not raw_val:
            await interaction.followup.send("❌ 추가할 곡 제목이나 링크를 입력해 주세요.", ephemeral=True)
            return

        is_pl, _ = core.is_playlist_url(raw_val, allow_watch_with_list=False)
        if is_pl:
            meta, pl_tracks, err = await core.extract_playlist_from_url(raw_val, max_tracks=100)
            if err or not pl_tracks:
                await interaction.followup.send(f"❌ 플레이리스트 링크 추출 실패: {err or '수록곡 없음'}", ephemeral=True)
                return

            def _import_into_pl(data: dict):
                prof = core.ensure_user_profile(data, interaction.user.id, interaction.user.display_name)
                pls = core.ensure_user_playlists(prof, interaction.user.display_name)
                target_pl = next((p for p in pls if p["id"] == 플리선택 or p["name"] == 플리선택), pls[0])
                try:
                    t_pl, _cnt, action_msg = core.import_playlist_into_profile_sync(
                        prof,
                        interaction.user.display_name,
                        meta,
                        pl_tracks,
                        target_pl_id=target_pl["id"],
                        skip_duplicates=not (중복허용 or False)
                    )
                except Exception as e:
                    return core.skip_save((False, str(e)))
                return True, (t_pl["id"], len(t_pl["tracks"]), action_msg, data)

            ok, res = await core.async_mutate_data(_import_into_pl)
            if not ok:
                await interaction.followup.send(f"❌ 플레이리스트 추가 실패: {res}", ephemeral=True)
                return
            t_pl_id, total_cnt, action_msg, fresh_data = res
            studio = PlaylistStudioView(interaction.user, interaction.user, fresh_data, initial_pl_id=t_pl_id)
            await core.send_v2(interaction.followup, content=f"🎉 **{action_msg}** (총 {total_cnt}곡 수록)",
                embed=studio.build_embed(),
                view=studio, wait=True)
            return

        ro_data = core.get_cached_data_ro()
        ro_pls = core.safe_get_dict(ro_data, "user_profiles", str(interaction.user.id)).get("playlists")
        ro_pls_list = [p for p in (ro_pls or []) if isinstance(p, dict)] if isinstance(ro_pls, list) else []
        ro_target = next((p for p in ro_pls_list if p.get("id") == 플리선택 or p.get("name") == 플리선택), ro_pls_list[0] if ro_pls_list else {})
        if len(ro_target.get("tracks", [])) >= 100:
            await interaction.followup.send("❌ 하나의 플레이리스트에는 최대 **100곡**까지만 담을 수 있습니다.", ephemeral=True)
            return

        resolved = await core.resolve_playlist_track(
            raw_val,
            artist_hint=(아티스트 or "").strip(),
            preferred_platform=ro_target.get("platform", "YouTube")
        )

        def _append_single_track(data: dict):
            prof = core.ensure_user_profile(data, interaction.user.id, interaction.user.display_name)
            pls = core.ensure_user_playlists(prof, interaction.user.display_name)
            target_pl = next((p for p in pls if p["id"] == 플리선택 or p["name"] == 플리선택), pls[0])
            existing_tracks = target_pl.setdefault("tracks", [])
            if len(existing_tracks) >= 100:
                return core.skip_save(("full", None))
            is_dup = any(_track_matches(resolved, et) for et in existing_tracks)
            if is_dup and not 중복허용:
                return core.skip_save(("dup", (target_pl.get("emoji", "🎧"), target_pl.get("name", "플레이리스트"))))
            existing_tracks.append(resolved)
            target_pl["updated_at"] = core.get_today_str()
            return "ok", (data, target_pl["id"], target_pl.get("emoji", "🎧"), target_pl.get("name", "플레이리스트"), target_pl.get("platform", "YouTube"), len(existing_tracks), is_dup)

        status, res = await core.async_mutate_data(_append_single_track)
        if status == "full":
            await interaction.followup.send("❌ 하나의 플레이리스트에는 최대 **100곡**까지만 담을 수 있습니다.", ephemeral=True)
            return
        if status == "dup":
            t_em, t_nm = res
            await interaction.followup.send(
                f"⚠️ `{resolved['title']}` 곡은 이미 `{t_em} {t_nm}`에 등록되어 있습니다.",
                ephemeral=True
            )
            return

        fresh_data, target_pl_id, t_emoji, t_name, t_plat, track_cnt, is_dup = res
        studio = PlaylistStudioView(interaction.user, interaction.user, fresh_data, initial_pl_id=target_pl_id)
        studio.current_page = max(0, (track_cnt - 1) // studio.items_per_page)
        p_meta = core.PLAYLIST_PLATFORMS.get(t_plat, core.PLAYLIST_PLATFORMS["YouTube"])

        dup_note = " *(중복 곡)*" if is_dup else ""
        await core.send_v2(interaction.followup, content=f"✅ {p_meta['emoji']} `{t_emoji} {t_name}`의 **#{track_cnt}번째 곡**으로 추가되었습니다!{dup_note}\n"
                    f"🎵 **{resolved.get('title', '제목 없음')}** — `{resolved.get('artist', '-')}`",
            embed=studio.build_embed(),
            view=studio, wait=True)

    @app_commands.command(name="플리목록", description="플레이리스트 목록과 수록곡 현황을 확인합니다.")
    @app_commands.describe(유저="플레이리스트 목록을 확인할 유저 (미지정 시 본인)")
    async def list_playlists_cmd(self, interaction: discord.Interaction, 유저: Optional[discord.User] = None):
        target_user = 유저 or interaction.user
        data = await asyncio.to_thread(core.load_data)
        prof = core.ensure_user_profile(data, target_user.id, target_user.display_name)
        pls = core.ensure_user_playlists(prof, target_user.display_name)

        embed = discord.Embed(
            title=f"📁 {target_user.display_name}님의 플레이리스트 ({len(pls)}/20)",
            color=0x5865F2,
            timestamp=datetime.datetime.now(core.KST)
        )
        _avatar_url = getattr(getattr(target_user, "display_avatar", None), "url", None)
        if _avatar_url:
            embed.set_thumbnail(url=_avatar_url)

        for i, pl in enumerate(pls, start=1):
            p_plat = pl.get("platform", "YouTube")
            p_meta = core.PLAYLIST_PLATFORMS.get(p_plat, core.PLAYLIST_PLATFORMS["YouTube"])
            t_cnt = len(pl.get("tracks", []))
            likes = len(pl.get("likes", []))
            desc = pl.get("desc") or "설명 없음"
            embed.add_field(
                name=f"{i}. {pl.get('emoji', '🎧')} {pl.get('name', '플레이리스트')} ({p_meta['emoji']} {p_plat})",
                value=f"• 수록곡: **{t_cnt}곡** | 좋아요: **{likes}개**\n• 설명: *{desc[:60]}*",
                inline=False
            )

        studio = PlaylistStudioView(interaction.user, target_user, data, initial_pl_id=pls[0]["id"])
        await core.safe_send_response(interaction, embed=embed, view=studio)


    @app_commands.command(name="음악알림추가", description="원하는 시간(HH:MM)과 채널을 여러 개 등록해 맞춤형 자동 음악 추천 알람을 받습니다.")
    @app_commands.autocomplete(삭제할알림=core.music_schedule_autocomplete)
    @app_commands.describe(
        동작="(선택) 미선택 시 버튼으로 조작 가능한 타이머 관리 보드를 엽니다.",
        시간="(추가 시) 음악을 추천받을 시간 (24시간제 HH:MM 형식, 예: 22:00, 15:30)",
        채널="(추가 시) 음악 추천을 받을 텍스트 채널 (미지정 시 현재 채널)",
        이름="(추가 시) 알림 이름 (예: 밤 10시 수면 음악, 오후 3시 노동요)",
        장르="(추가 시/선택) 추천받을 테마 키워드 (예: sleep, lofi, pop, piano / 미입력 시 감성 자동 맞춤)",
        삭제할알림="(삭제 시) 목록에서 삭제할 음악 알림을 선택하세요."
    )
    @app_commands.choices(동작=[
        app_commands.Choice(name="🧭 인터랙티브 타이머 관리 보드 열기", value="hub"),
        app_commands.Choice(name="➕ 새 음악 알림 타이머 추가", value="add"),
        app_commands.Choice(name="📋 등록된 음악 알림 타이머 목록", value="list"),
        app_commands.Choice(name="🗑️ 음악 알림 타이머 삭제", value="delete")
    ])
    async def custom_music_schedule_cmd(
        self,
        interaction: discord.Interaction,
        동작: app_commands.Choice[str] = None,
        시간: str = None,
        채널: discord.TextChannel = None,
        이름: str = "맞춤 음악 추천",
        장르: str = None,
        삭제할알림: str = None
    ):
        mode = 동작.value if 동작 else ("add" if 시간 else "hub")
        if mode in ("add", "delete") and not _has_music_sched_perm(interaction):
            await core.safe_send_response(
                interaction,
                "❌ 음악 알림 타이머 추가/삭제는 **서버 관리(Manage Guild)** 또는 **관리자(Administrator)** 권한이 있는 멤버만 사용할 수 있습니다.",
                ephemeral=True,
            )
            return

        await core.safe_defer(interaction)
        target_ch = 채널 or interaction.channel

        if mode in ("hub", "list"):
            data = core.get_cached_data_ro()
            schedules = list(data.get("music_schedules") or [])
            hub_view = MusicScheduleHubView(schedules, target_ch, interaction.guild)
            await core.send_v2(interaction.followup, embed=hub_view.build_embed(), view=hub_view, wait=True)
            return

        if mode == "add":
            if not 시간:
                data = core.get_cached_data_ro()
                schedules = list(data.get("music_schedules") or [])
                hub_view = MusicScheduleHubView(schedules, target_ch, interaction.guild)
                await core.send_v2(interaction.followup, "ℹ️ `시간(HH:MM)`이 입력되지 않아 타이머 관리 보드를 열었습니다. **`[➕ 새 알림 타이머 추가]`** 버튼을 눌러보세요!",
                    embed=hub_view.build_embed(),
                    view=hub_view, wait=True)
                return
            clean_time = _normalize_music_time_str(시간)
            if not clean_time:
                await interaction.followup.send("❌ 시간은 24시간제 `HH:MM` 형식(예: `9:00`, `09:00`, `15:30`, `22:00`)으로 입력해 주세요.", ephemeral=True)
                return
            sched_id = f"sched_{int(time.time())}_{random.randint(100, 999)}"
            ch_id = target_ch.id if target_ch else (interaction.channel_id or 0)
            entry = {
                "id": sched_id,
                "time": clean_time,
                "channel_id": ch_id,
                "guild_id": interaction.guild_id or 0,
                "name": 이름,
                "genre": 장르.strip() if 장르 and 장르.strip() else None,
                "last_sent": ""
            }

            def _add_sched(data: dict) -> list:
                schedules = data.setdefault("music_schedules", [])
                schedules.append(entry)
                return list(schedules)

            schedules = await core.async_mutate_data(_add_sched)
            hub_view = MusicScheduleHubView(schedules, target_ch, interaction.guild)
            embed = hub_view.build_embed()
            embed.title = f"✅ 새 음악 타이머 등록 완료 (`{clean_time}` — {이름})"
            await core.send_v2(interaction.followup, embed=embed, view=hub_view, wait=True)

        elif mode == "delete":
            if not 삭제할알림:
                data = core.get_cached_data_ro()
                schedules = list(data.get("music_schedules") or [])
                hub_view = MusicScheduleHubView(schedules, target_ch, interaction.guild)
                await core.send_v2(interaction.followup, "ℹ️ 아래 드롭다운 메뉴에서 삭제할 음악 알림을 선택해 주세요.", embed=hub_view.build_embed(), view=hub_view, wait=True)
                return

            def _del_sched(data: dict) -> tuple[bool, list]:
                schedules = data.get("music_schedules", [])
                kept = [
                    s for s in schedules
                    if not (s.get("id") == 삭제할알림 and core.is_schedule_in_guild(s, interaction.guild))
                ]
                if len(kept) == len(schedules):
                    return core.skip_save((False, []))
                data["music_schedules"] = kept
                return True, list(kept)

            removed_ok, updated_schedules = await core.async_mutate_data(_del_sched)
            if not removed_ok:
                await interaction.followup.send("❌ 현재 서버에서 해당 알림을 찾을 수 없습니다.", ephemeral=True)
                return
            hub_view = MusicScheduleHubView(updated_schedules, target_ch, interaction.guild)
            await core.send_v2(interaction.followup, "🗑️ 선택한 음악 알림 타이머가 삭제되었습니다.", embed=hub_view.build_embed(), view=hub_view, wait=True)

    @app_commands.command(name="음악추천설정", description="매일 오전 7시 음악 추천을 받을 채널과 조건을 설정합니다.")
    @app_commands.default_permissions(manage_guild=True)
    @app_commands.describe(
        채널="매일 오전 7시 추천 음악을 전송받을 텍스트 채널을 선택하세요.",
        플랫폼="추천받을 사이트 선택 (기본: 모두 랜덤)",
        장르="원하는 장르 (선택사항, 예: lofi, pop, k-pop, jazz)",
        아티스트="원하는 아티스트 (선택사항, 예: IU, Charlie Puth)",
        플레이리스트링크="YouTube, Spotify 또는 SoundCloud 플레이리스트 URL (입력 시 해당 플리 안에서만 랜덤 추천)"
    )
    @app_commands.choices(플랫폼=[
        app_commands.Choice(name="랜덤 (YouTube + Spotify + SoundCloud)", value="all"),
        app_commands.Choice(name="유튜브 (YouTube) 전용", value="youtube"),
        app_commands.Choice(name="스포티파이 (Spotify) 전용", value="spotify"),
        app_commands.Choice(name="사운드클라우드 (SoundCloud) 전용", value="soundcloud")
    ])
    async def set_music_prefs(
        self,
        interaction: discord.Interaction,
        채널: discord.TextChannel,
        플랫폼: app_commands.Choice[str] = None,
        장르: str = None,
        아티스트: str = None,
        플레이리스트링크: str = None
    ):
        if not interaction.guild:
            await core.safe_send_response(interaction, "❌ 모닝 음악 추천 설정은 **서버 내 채널**에서만 변경할 수 있습니다.", ephemeral=True)
            return
        if not interaction.user.guild_permissions.manage_guild and not await self.bot.is_bot_owner_user(interaction.user):
            await core.safe_send_response(interaction, "❌ 서버 관리 권한(`서버 관리`)이 있는 유저만 음악 추천 설정을 변경할 수 있습니다.", ephemeral=True)
            return

        if 플레이리스트링크 and not await asyncio.to_thread(_is_allowed_music_playlist_url, 플레이리스트링크):
            await core.safe_send_response(
                interaction,
                content="❌ 플레이리스트 링크는 **YouTube, Spotify** 또는 **SoundCloud** 주소여야 합니다.",
                ephemeral=True
            )
            return

        await core.safe_defer(interaction)
        selected_platform = 플랫폼.value if 플랫폼 else "all"
        g_id = str(interaction.guild_id or 0)
        pref_obj = {
            "channel_id": 채널.id,
            "platform": selected_platform,
            "genre": 장르,
            "artist": 아티스트,
            "playlist_url": 플레이리스트링크
        }

        def _save_music_prefs(data: dict):
            guild_prefs = core.ensure_dict_path(data, "guild_music_prefs")
            guild_prefs[g_id] = pref_obj

        await core.async_mutate_data(_save_music_prefs)

        embed = discord.Embed(title="🎧 모닝 음악 추천 설정 완료", color=discord.Color.from_rgb(0, 204, 221))
        embed.add_field(name="📢 전송 채널", value=채널.mention, inline=False)
        if 플레이리스트링크:
            embed.add_field(
                name="🔗 지정 플레이리스트",
                value=f"내일 오전 7시부터 [입력하신 플레이리스트]({플레이리스트링크}) 안의 곡들 중 랜덤으로 추천합니다!",
                inline=False
            )
        else:
            platform_label = 플랫폼.name if 플랫폼 else "랜덤 (YouTube + Spotify + SoundCloud)"
            embed.add_field(name="🌐 플랫폼", value=f"`{platform_label}`", inline=True)
            embed.add_field(name="🎸 장르", value=f"`{장르 if 장르 else '요일·시간대별 감성 자동'}`", inline=True)
            embed.add_field(name="🎤 아티스트", value=f"`{아티스트 if 아티스트 else '랜덤 (미지정)'}`", inline=True)

        await core.safe_send_response(interaction, embed=embed)

    @app_commands.command(name="음악지금추천", description="현재 설정된 조건으로 추천 음악을 즉시 1곡 뽑아봅니다.")
    async def test_music_now(self, interaction: discord.Interaction):
        await core.safe_defer(interaction)
        data = await asyncio.to_thread(core.load_data)
        g_id = str(interaction.guild_id or 0)
        prefs = core.as_dict(core.safe_get_dict(data, "guild_music_prefs").get(g_id)) or core.as_dict(data.get("music_prefs")) or core.DEFAULT_CONFIG["music_prefs"]
        track_info, error = await core.get_recommended_music(prefs)

        if error or not track_info:
            await interaction.followup.send(f"❌ **음악 추천 실패:** {error}", ephemeral=True)
            return

        embed, view = self.bot.build_music_embed_and_view(track_info, prefs, is_morning=False)
        await core.send_v2(interaction.followup, embed=embed, view=view, wait=True)

    @app_commands.command(name="내음악보관함", description="추천 음악에서 하트(❤️)를 눌러 보관함에 담은 곡들을 확인하고 셔플로 뽑아 듣습니다.")
    async def my_music_library_cmd(self, interaction: discord.Interaction):
        await core.safe_defer(interaction)
        data = await asyncio.to_thread(core.load_data)
        u_key = str(interaction.user.id)
        liked_raw = core.safe_get_dict(data, "user_profiles", u_key).get("liked_music")
        liked_list = [m for m in liked_raw if isinstance(m, dict)] if isinstance(liked_raw, list) else []

        view = MusicLibraryPaginationView(f"❤️ {interaction.user.display_name}님의 나만의 음악 보관함", liked_list, items_per_page=5, owner_id=interaction.user.id)
        await core.send_v2(interaction.followup, embed=view.build_embed(), view=view, wait=True)

    @app_commands.command(name="오디오테스트", description="음성채널에 접속하여 봇의 오디오 출력, DAVE 암호화 및 비프음(소리)을 즉시 점검합니다.")
    async def audio_test_cmd(self, interaction: discord.Interaction):
        """
        Krisp 잡음 제거를 통과하는 880Hz 펄스 비프음을 5초 동안 재생하여
        1) 봇의 음성 게이트웨이 연결,
        2) 디스코드 DAVE 종단간 암호화(E2EE) 및 일반 채널 암호화 상태,
        3) PyNaCl & libopus 패킷 인코딩,
        4) 사용자 디스코드 클라이언트 음량/권한 설정을 완벽하게 자가진단합니다.
        """
        voice_state = interaction.user.voice if isinstance(interaction.user, discord.Member) else None
        if not voice_state or not voice_state.channel:
            await core.safe_send_response(
                interaction,
                "❌ 먼저 음성채널에 입장해 주세요.",
                ephemeral=True
            )
            return
        can_ctrl, ctrl_err = _can_control_voice_player(interaction.user, interaction.guild)
        if not can_ctrl:
            await core.safe_send_response(interaction, ctrl_err, ephemeral=True)
            return

        await core.safe_defer(interaction)

        # 시스템 환경 진단
        opus_ok = core.ensure_opus_loaded()
        core.get_ffmpeg_executable()
        has_dave_flag = getattr(discord.voice_client, "has_dave", False)

        player = get_voice_player(self.bot, interaction.guild)
        if getattr(player, "stay_247", False) and not await _is_bot_owner(self.bot, interaction.user):
            await interaction.followup.send(
                "🔒 현재 **24/7 상주 모드**가 활성화되어 있어 봇 주인 외에는 오디오 테스트로 세션을 재연결할 수 없습니다.",
                ephemeral=True,
            )
            return
        # 꼬인 기존 음성 세션(청각차단 잔여 플래그 등)을 강제 리셋하여 클린 세션 생성
        if interaction.guild.voice_client and interaction.guild.voice_client.is_connected():
            try:
                await interaction.guild.voice_client.disconnect(force=True)
                await asyncio.sleep(0.3)
            except Exception:
                pass
        ok, msg = await player.ensure_connected(voice_state.channel, self_deaf=False)
        if not ok:
            await interaction.followup.send(f"❌ **음성채널 연결 실패:** {msg}", ephemeral=True)
            return

        vc = player.voice_client

        # 라이브러리 버전 정확 추출 (importlib.metadata 기반)
        davey_ver = "미설치"
        try:
            import importlib.metadata
            davey_ver = importlib.metadata.version("davey")
        except Exception:
            if has_dave_flag:
                davey_ver = "정상 로드됨"

        transport_mode = getattr(vc, "mode", "알 수 없음")

        # DAVE E2EE 프로토콜 버전 및 암호화 상태 정밀 판별
        dave_ver = 0
        can_encrypt = False
        session_ready = False

        if vc and hasattr(vc, "_connection"):
            conn = vc._connection
            dave_ver = getattr(conn, "dave_protocol_version", 0)

            def _check_encrypt() -> bool:
                ce = getattr(conn, "can_encrypt", None)
                if ce is None and hasattr(conn, "dave_session"):
                    ce = getattr(conn.dave_session, "can_encrypt", None)
                if ce is None and hasattr(vc, "ws"):
                    ce = getattr(vc.ws, "can_encrypt", None)
                if callable(ce):
                    try:
                        return bool(ce())
                    except Exception:
                        return False
                return bool(ce)

            if dave_ver > 0 and not _check_encrypt():
                # DAVE 프로토콜 채널: MLS 키 교환 완료(can_encrypt) 최대 3초 대기
                for _ in range(15):
                    if _check_encrypt():
                        break
                    await asyncio.sleep(0.2)

            can_encrypt = _check_encrypt()
            dave_sess = getattr(conn, "dave_session", None)
            session_ready = getattr(dave_sess, "ready", False) if dave_sess else False

        if dave_ver == 0:
            dave_desc = "✅ 일반 표준 음성 모드 (이 채널은 DAVE E2EE 미적용 채널입니다)"
        elif can_encrypt or session_ready:
            dave_desc = f"🔒 v{dave_ver} DAVE E2EE 종단간 암호화 가동 중 (Ready)"
        else:
            dave_desc = f"⚠️ v{dave_ver} DAVE E2EE 키 교환 대기 (패스스루 모드)"

        # 3중 안전망으로 사전 렌더링된 고품질 비프음 소스 획득 (Opus 우선, WAV 및 순수 파이썬 폴백)
        source, engine_name = get_test_beep_source()
        source_vol = source if source.is_opus() else discord.PCMVolumeTransformer(source, volume=1.3)

        play_error_box = []
        def _after(err):
            if err:
                play_error_box.append(str(err))

        player._play_generation += 1
        test_gen = player._play_generation
        async with player._skip_lock:
            await player._stop_voice_playback_safely(vc, test_gen, timeout=1.5)
            try:
                if hasattr(vc, "ws") and vc.ws:
                    await vc.ws.speak(discord.SpeakingState.voice)
                await asyncio.sleep(0.3)
            except Exception:
                pass
            try:
                vc.play(source_vol, after=_after)
            except discord.ClientException as test_play_exc:
                if "Already playing" not in str(test_play_exc):
                    raise
                await player._stop_voice_playback_safely(vc, test_gen, timeout=1.5)
                vc.play(source_vol, after=_after)

        # 0.6초 대기 후 백그라운드 AudioPlayer 스레드가 정상 재생 중인지 검증
        await asyncio.sleep(0.6)
        is_actively_playing = vc.is_playing()

        embed = discord.Embed(
            title="🔊 오디오 진단",
            description=(
                f"**{voice_state.channel.name}** 음성채널에서 **5.0초간 테스트 화음(도-미-솔-도)** 을 재생 중입니다.\n\n"
                f"• 소리가 들리면 음성 송출이 정상입니다.\n"
                f"• 소리가 들리지 않으면 아래 진단 결과와 체크리스트를 확인해 주세요."
            ),
            color=discord.Color.green() if is_actively_playing else discord.Color.gold(),
            timestamp=datetime.datetime.now(core.KST)
        )
        embed.add_field(
            name="📊 모듈 진단 결과",
            value=(
                f"• **음성 채널 모드:** `{dave_desc}`\n"
                f"• **트랜스포트 암호화:** `{transport_mode}`\n"
                f"• **오디오 재생 엔진:** `{engine_name}`\n"
                f"• **송출 상태:** `{'🟢 송출 중' if is_actively_playing else '⚠️ 송출 중단'}`\n"
                f"• **libopus 인코더:** `{'✅ 로드됨' if opus_ok else '❌ 미로드'}`\n"
                f"• **헤드셋 상태:** `🔊 헤드셋 켬`"
            ),
            inline=False
        )

        if davey_ver.startswith("0.2"):
            embed.add_field(
                name="⚠️ 음성 암호화 모듈 호환 알림",
                value="현재 음성 암호화 모듈 버전 호환 문제로 무음이 발생할 수 있습니다. 봇 관리자에게 문의해 주세요.",
                inline=False
            )

        if play_error_box:
            embed.add_field(
                name="🚨 오디오 스레드 오류",
                value=f"```\n{play_error_box[0]}\n```",
                inline=False
            )

        embed.add_field(
            name="⚠️ 소리가 안 날 때 확인사항",
            value=(
                "1. **봇 사용자 음량 확인:** 음성방 목록에서 봇 우클릭 ➔ **[사용자 음량]** 항목이 0%가 아닌지 확인\n"
                "2. **개인 음소거 확인:** 봇 우클릭 시 **[음소거]** 해제 여부 확인\n"
                "3. **출력 장치 확인:** 디스코드 설정 ➔ [음성 및 비디오] ➔ [출력 장치] 확인\n"
                "4. **잡음 제거(Krisp):** 통화방 하단 잡음 제거 옵션을 잠시 끄고 확인\n"
                "5. **음성 채널 지역:** 채널 편집 ➔ [지역 재정의]를 `대한민국` 또는 `싱가포르`로 변경"
            ),
            inline=False
        )
        embed.set_footer(text="5.0초 후 테스트 톤이 종료됩니다.")
        await core.send_v2(interaction.followup, embed=embed)

    @app_commands.command(name="헤드셋", description="봇의 헤드셋 끄기(청각 차단 / deafen) 상태를 켜거나 끕니다.")
    @app_commands.describe(모드="설정할 헤드셋 모드 ('토글', '끄기', '켜기' 중 선택)")
    @app_commands.choices(모드=[
        app_commands.Choice(name="🔄 현재 상태 반전 (토글)", value="toggle"),
        app_commands.Choice(name="🎧 헤드셋 끄기 (청각차단 On)", value="deaf_on"),
        app_commands.Choice(name="🔊 헤드셋 켜기 (청각차단 Off)", value="deaf_off"),
    ])
    async def headset_toggle_cmd(self, interaction: discord.Interaction, 모드: Optional[app_commands.Choice[str]] = None):
        """봇의 헤드셋 끄기(청각 차단 / deafen) 상태를 실시간 제어"""
        if not interaction.guild:
            await core.safe_send_response(interaction, "❌ 이 명령어는 서버 채널에서만 사용할 수 있습니다.", ephemeral=True)
            return
        can_ctrl, ctrl_err = _can_control_voice_player(interaction.user, interaction.guild)
        if not can_ctrl:
            await core.safe_send_response(interaction, ctrl_err, ephemeral=True)
            return

        player = get_voice_player(self.bot, interaction.guild)
        choice_val = 모드.value if 모드 else "toggle"

        if choice_val == "deaf_on":
            await player.set_deafen(True)
        elif choice_val == "deaf_off":
            await player.set_deafen(False)
        else:
            await player.toggle_deafen()

        state_str = "🎧 **헤드셋 끄기 (청각 차단 On)**" if player.deaf_mode else "🔊 **헤드셋 켜기 (청각 차단 Off)**"

        embed = discord.Embed(
            title="🎧 봇 헤드셋 설정 변경",
            description=f"현재 봇의 음성 상태가 {state_str} 상태로 변경되었습니다.",
            color=discord.Color.blue(),
            timestamp=datetime.datetime.now(core.KST)
        )
        embed.set_footer(text=f"설정 변경자: {interaction.user.display_name}")
        await core.safe_send_response(interaction, embed=embed)

    @app_commands.command(name="배속", description="플레이리스트의 재생 속도(배속)를 조절합니다. (기본: 1.0배속)")
    @app_commands.describe(속도="설정할 재생 속도 (0.5배속 ~ 2.0배속)")
    @app_commands.choices(속도=[
        app_commands.Choice(name="⚡ 1.0배속 (기본값)", value="1.0"),
        app_commands.Choice(name="⚡ 1.25배속", value="1.25"),
        app_commands.Choice(name="⚡ 1.5배속", value="1.5"),
        app_commands.Choice(name="⚡ 1.75배속", value="1.75"),
        app_commands.Choice(name="⚡ 2.0배속", value="2.0"),
        app_commands.Choice(name="🐌 0.75배속", value="0.75"),
        app_commands.Choice(name="🐌 0.5배속", value="0.5"),
    ])
    async def playback_speed_cmd(self, interaction: discord.Interaction, 속도: str = "1.0"):
        if not interaction.guild:
            await core.safe_send_response(interaction, "❌ 음성채널 배속 설정은 서버(길드)에서만 사용할 수 있습니다.", ephemeral=True)
            return
        can_ctrl, ctrl_err = _can_control_voice_player(interaction.user, interaction.guild)
        if not can_ctrl:
            await core.safe_send_response(interaction, ctrl_err, ephemeral=True)
            return

        try:
            val = float(속도)
        except ValueError:
            val = 1.0

        await core.safe_defer(interaction)
        player = get_voice_player(self.bot, interaction.guild)
        _ok, msg = await player.set_playback_speed(val)
        embed = discord.Embed(
            title="⚡ 플레이리스트 재생 배속 설정",
            description=msg,
            color=discord.Color.green() if val == 1.0 else discord.Color.gold(),
            timestamp=datetime.datetime.now(core.KST)
        )
        embed.set_footer(text=f"설정 변경자: {interaction.user.display_name}")
        await core.safe_send_response(interaction, embed=embed)

    @app_commands.command(name="음향효과", description="음성채널 음악의 음향 효과(EQ 프리셋)를 실시간으로 변경합니다.")
    @app_commands.describe(프리셋="적용할 음향 효과 프리셋")
    @app_commands.choices(프리셋=[
        app_commands.Choice(name="🎵 원음 (기본)", value="off"),
        app_commands.Choice(name="🔊 베이스 부스트", value="bass"),
        app_commands.Choice(name="✨ 나이트코어", value="nightcore"),
        app_commands.Choice(name="🌙 로파이", value="lofi"),
        app_commands.Choice(name="🎤 보컬 강조", value="vocal"),
        app_commands.Choice(name="☁️ 부드럽게", value="soft"),
    ])
    async def audio_filter_cmd(self, interaction: discord.Interaction, 프리셋: str = "off"):
        if not interaction.guild:
            await core.safe_send_response(interaction, "❌ 음성채널 음향 효과는 서버(길드)에서만 사용할 수 있습니다.", ephemeral=True)
            return
        can_ctrl, ctrl_err = _can_control_voice_player(interaction.user, interaction.guild)
        if not can_ctrl:
            await core.safe_send_response(interaction, ctrl_err, ephemeral=True)
            return
        await core.safe_defer(interaction)
        player = get_voice_player(self.bot, interaction.guild)
        _ok, msg = await player.set_audio_filter(프리셋)
        embed = discord.Embed(
            title="🎛️ 음성채널 음향 효과 설정",
            description=msg,
            color=discord.Color.blurple(),
            timestamp=datetime.datetime.now(core.KST),
        )
        embed.set_footer(text=f"설정 변경자: {interaction.user.display_name}")
        await core.safe_send_response(interaction, embed=embed)


async def setup(bot):
    try:
        core.ensure_opus_loaded()
    except Exception:
        pass
    await bot.add_cog(MusicCog(bot))
