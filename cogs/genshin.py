"""원신 (Genshin Impact) 기원 · 성유물 감정 · 보관함 · 도감 · 페이몬의 상점 · 파티 원소 공명 Cog

- 그룹 커맨드 `/원신` (11개 서브커맨드)
- 티바트 성좌 네이비-골드 스타일 UI · 유성 승격 3.5초 연출 · 공유 가챠 쿨타임 (일반 3.5초 / 스킵 5.0초)
- 시각별 KST 2시간 자동 로테이션 (캐릭터 · 전용 무기 · 비경 성유물 동시 회전)
- 봇 주인 전용 `/원신 픽업설정` + 신의 궤도(1/1) + 별빛 포착 + 페이몬의 상점 + 4인 원소 공명 파티
"""
from __future__ import annotations

import asyncio
import copy
import datetime
import io
import re
from typing import Optional

import discord
from discord import app_commands
from discord.ext import commands

import core
import genshin_core

_MAX_FILES = 10
_MAX_TOTAL_BYTES = 7_800_000


def _get_genshin_cached_state(guild_id: int, user_id: int) -> tuple[dict, dict]:
    with core._DATA_LOCK:
        data = core.get_cached_data()
        u_data = genshin_core.ensure_genshin_user(data, guild_id, user_id)
        return data, u_data


def _build_genshin_intro_embed(result: dict) -> discord.Embed:
    drawn = result["drawn"]
    b_cfg = genshin_core.GENSHIN_BANNER_CONFIGS.get(result["banner_key"], genshin_core.GENSHIN_BANNER_CONFIGS["char1"])
    r5 = [it for it in drawn if it["rank"] == 5]
    r4 = [it for it in drawn if it["rank"] == 4]

    quote_block = "\n\n✨ *밤하늘을 가르는 운명의 별빛이 모이고 있습니다...*"
    if r5:
        top = sorted(r5, key=lambda x: not x.get("is_pickup"))[0]
        is_rad = any(x.get("is_radiance") for x in r5)
        if is_rad:
            orb = "🟣 분홍빛 궤적 ➔ 🌟 **별빛 포착!! 금빛 유성으로 승격!!**"
            color = discord.Color.from_rgb(255, 130, 210)
        elif result["banner_key"] == "artifact":
            orb = "🌳 고목의 비경 ➔ 🌟 **찬란한 금빛 성유물 출현!!**"
            color = discord.Color.from_rgb(88, 224, 186)
        else:
            orb = "🔵 파란 유성 ➔ 🟣 보라 유성 ➔ 🌟 **찬란한 금빛 유성 강림!!**"
            color = discord.Color.from_rgb(255, 206, 84)
        det = genshin_core.fetch_genshin_detail_kr(top["id"], top["kind"])
        if top["kind"] == "char":
            c_title = det.get("title") or top.get("region_name", "티바트")
            c_const = det.get("constellation") or ""
            c_det = (det.get("detail") or "").strip()
            snippet = (c_det[:95] + "…") if len(c_det) > 95 else c_det
            meta = f"*{c_title} · {c_const}*" if c_const else f"*{c_title}*"
            quote_block = f"\n\n🌠 {meta}" + (f"\n💬 \"{snippet}\"" if snippet else "")
        elif top["kind"] == "artifact":
            b2 = top.get("bonus_2p") or det.get("bonus_2p") or ""
            slot_txt = top.get("slot_name", "성유물")
            main_txt = top.get("main_stat", "")
            quote_block = f"\n\n🏺 *{top['name']} ({slot_txt} · {main_txt})*" + (f"\n✨ 2세트: \"{b2[:90]}\"" if b2 else "")
        else:
            w_desc = (det.get("description") or "").strip()
            snippet = (w_desc[:95] + "…") if len(w_desc) > 95 else w_desc
            quote_block = "\n\n⚔️ *전설의 무기가 공명합니다...*" + (f"\n💬 \"{snippet}\"" if snippet else "")
        tier_txt = "🌠 **★★★★★ 최고 등급 출현 확정!!**"
    elif r4:
        orb = "🔵 파란 유성 ➔ 🟣 **보라빛 유성 강림!!**"
        tier_txt = "⚡ **★★★★ 등급 이상 출현!**"
        color = discord.Color.from_rgb(174, 118, 255)
        top = sorted(r4, key=lambda x: (x["kind"] != "char", not x.get("is_pickup")))[0]
        det = genshin_core.fetch_genshin_detail_kr(top["id"], top["kind"])
        if top["kind"] == "char" and det.get("title"):
            quote_block = f"\n\n✨ *{det['title']}*의 별빛이 반짝입니다..."
        elif top["kind"] == "artifact":
            quote_block = f"\n\n🏺 *{top['name']}* ({top.get('slot_name', '')})의 유산이 공명합니다..."
    else:
        orb = "🔵 **푸른 유성이 밤하늘을 스쳐 지나갑니다...**"
        tier_txt = "🗡️ **기원이 진행 중입니다...**"
        color = discord.Color.from_rgb(84, 168, 255)

    embed = discord.Embed(
        title=f"🌠 {b_cfg['name']} ({len(drawn)}회)",
        description=f"{orb}\n{tier_txt}{quote_block}",
        color=color,
        timestamp=datetime.datetime.now(core.KST),
    )
    embed.set_footer(text="잠시 후 기원 결과판과 일러스트가 공개됩니다...")
    return embed


def _build_genshin_result_embed(result: dict, user: discord.abc.User | None) -> tuple[discord.Embed, list[dict]]:
    drawn = result["drawn"]
    banner_key = result["banner_key"]
    eff = result["eff_pickup"]
    u_state = result["user_state"]
    practice = result["practice"]

    b_cfg = genshin_core.GENSHIN_BANNER_CONFIGS.get(banner_key, genshin_core.GENSHIN_BANNER_CONFIGS["char1"])
    r5 = [it for it in drawn if it["rank"] == 5]
    r4 = [it for it in drawn if it["rank"] == 4]
    r3 = [it for it in drawn if it["rank"] <= 3]
    pickups = [it for it in drawn if it.get("is_pickup")]

    if r5:
        color = discord.Color.from_rgb(255, 204, 82)
    elif r4:
        color = discord.Color.from_rgb(172, 118, 255)
    else:
        color = discord.Color.from_rgb(*b_cfg["color"])

    lines = []
    for idx, it in enumerate(drawn, start=1):
        p_mark = "🎯 **[픽업]** " if it.get("is_pickup") else ""
        rad_mark = "🌈 **[포착된광휘!]** " if it.get("is_radiance") else ""
        fate_mark = "🧭 **[궤도확정!]** " if it.get("is_fate_guaranteed") else ""
        new_mark = "✨ **[NEW]** " if it.get("is_new") else ""

        if it["kind"] == "char":
            dup_txt = f"C{it.get('new_constellation', 0)}"
            tag = f"{it.get('element_emoji', '')}{it.get('element_name', '')} · {it.get('weapon_type_emoji', '')}{it.get('weapon_type_name', '')}"
        elif it["kind"] == "artifact":
            dup_txt = f"+{it.get('new_level', 4)}"
            subs = ", ".join((it.get("sub_stats") or [])[:2])
            tag = f"{it.get('slot_name', '🏺성유물')} · 주옵: {it.get('main_stat', '-')}" + (f" ({subs})" if subs else "")
        else:
            dup_txt = f"R{it.get('new_refinement', 1)}"
            tag = f"{it.get('weapon_type_emoji', '')}{it.get('weapon_type_name', '')}"

        pity_txt = f" · `{it['pity_used']}스택`" if it.get("pity_used") else ""
        rew = []
        if it.get("gained_starglitter"):
            rew.append(f"+{it['gained_starglitter']}✨스타라이트")
        if it.get("gained_stardust"):
            rew.append(f"+{it['gained_stardust']}💠더스트")
        rew_txt = f" ({', '.join(rew)})" if rew else ""

        lines.append(
            f"**{idx:02d}.** {rad_mark}{fate_mark}{p_mark}{new_mark}**{it['rarity_label']} {it['name']}** `{dup_txt}`{pity_txt}\n"
            f"└ `{tag}`{rew_txt}"
        )

    # 현재 천장 요약
    if banner_key in ("char1", "char2"):
        p_txt = f"`{u_state.get('pity_char', 0)}/90`"
        g_txt = "🔒 **확정**" if u_state.get("guaranteed_char") else "🎲 **반천장 (50/50)**"
        loss_s = int(u_state.get("loss_streak", 0))
        extra_p = f" · 광휘스택 `{loss_s}`" if loss_s > 0 else ""
        pity_line = f"• **캐릭터 기원 스택:** {p_txt} ({g_txt}{extra_p})"
    elif banner_key == "weapon":
        p_txt = f"`{u_state.get('pity_weapon', 0)}/80`"
        g_txt = "🔒 **75%픽업확정**" if u_state.get("guaranteed_weapon") else "🎲 **75/25**"
        fp = int(u_state.get("fate_point", 0))
        ft = u_state.get("fate_target_id")
        w_obj = next((w for w in (eff.get("weapon_1"), eff.get("weapon_2")) if w and w["id"] == ft), None)
        ft_name = w_obj["name"] if w_obj else "미설정"
        pity_line = f"• **무기 기원 스택:** {p_txt} ({g_txt}) · 🧭 궤도: `{ft_name}` (`{fp}/1`)"
    elif banner_key == "artifact":
        p_txt = f"`{u_state.get('pity_artifact', 0)}/50`"
        g_txt = "🔒 **픽업세트확정**" if u_state.get("guaranteed_artifact") else "🎲 **80/20 픽업우대**"
        pity_line = f"• **성유물 축복 스택:** {p_txt} ({g_txt} · 35스택 소프트 천장)"
    else:
        pity_line = f"• **상시 기원 스택:** `{u_state.get('pity_standard', 0)}/90`"

    if banner_key == "char1":
        feat_str = f"★★★★★ {eff['char1']['name']}" if eff.get("char1") else "픽업 없음"
    elif banner_key == "char2":
        feat_str = f"★★★★★ {eff['char2']['name']}" if eff.get("char2") else "픽업 없음"
    elif banner_key == "weapon":
        w_names = [w["name"] for w in (eff.get("weapon_1"), eff.get("weapon_2")) if w]
        feat_str = " / ".join(w_names) if w_names else "상시 무기"
    elif banner_key == "artifact":
        a_names = [a["name"] for a in (eff.get("artifact_1"), eff.get("artifact_2")) if a]
        feat_str = " / ".join(a_names) if a_names else "비경 성유물 세트"
    else:
        feat_str = "상시 5성 캐릭터 & 무기"

    rot_win = eff.get("time_window") or ""
    rot_tag = f" · ⏰ `{rot_win}`" if rot_win else ""
    mode_banner = "🧪 **[리세마라 연습 모드 — 미저장/천장 미반영]**\n" if practice else ""
    rew_sum = (
        f" · 💫 **보상:** `+{result['total_glitter']} 스타라이트` / `+{result['total_dust']} 스타더스트`"
        if not practice else ""
    )
    stat_bar = f"★★★★★ `{len(r5)}` · ★★★★ `{len(r4)}` · ★★★ `{len(r3)}` · 🎯픽업 `{len(pickups)}`{rew_sum}"

    header = f"{mode_banner}🎰 **기원:** `{b_cfg['name']}`{rot_tag}\n🎯 **현재 픽업:** `{feat_str}`\n\n"
    body = "\n".join(lines)
    max_b = max(200, 4040 - len(header))
    if len(body) > max_b:
        body = body[:max_b - 14].rstrip() + "\n...*(생략)*"

    embed = discord.Embed(
        title=f"🌠 원신 {len(drawn)}회 기원 결과 ({b_cfg['short_name']})" + (" 🎊 ★5 등장!" if r5 else ""),
        description=(header + body)[:4090],
        color=color,
        timestamp=datetime.datetime.now(core.KST),
    )
    embed.add_field(name="📊 이번 기원 요약", value=stat_bar, inline=False)
    if r5 or r4:
        hl_items = (r5 + r4)[:6]
        hl_lines = []
        for hi in hl_items:
            h_badge = "🌟 `★5`" if hi["rank"] == 5 else "💜 `★4`"
            h_tags = []
            if hi.get("is_radiance"):
                h_tags.append("🌈별빛포착")
            if hi.get("is_fate_guaranteed"):
                h_tags.append("🧭궤도확정")
            if hi.get("is_pickup"):
                h_tags.append("🎯픽업")
            if hi.get("is_new"):
                h_tags.append("✨NEW")
            h_tag_str = f" ({'·'.join(h_tags)})" if h_tags else ""
            hl_lines.append(f"• {h_badge} **{hi['name']}**{h_tag_str}")
        if len(r5) + len(r4) > 6:
            hl_lines.append(f"└ 외 `{len(r5) + len(r4) - 6}개` 추가 획득")
        embed.add_field(
            name=f"🌟 주요 획득 하이라이트 (★5 {len(r5)} · ★4 {len(r4)})",
            value="\n".join(hl_lines),
            inline=False,
        )
    wallet_line = (
        f"• **보유 재화:** ✨ 스타라이트 `{u_state.get('starglitter', 0):,}` · 💠 스타더스트 `{u_state.get('stardust', 0):,}`"
        f" · 🌈 뒤얽힌 인연 `{u_state.get('intertwined_fate', 0):,}` · 💫 만남의 인연 `{u_state.get('acquaint_fate', 0):,}`"
    )
    embed.add_field(name="🧭 천장 스택 & 재화 현황", value=f"{pity_line}\n{wallet_line}", inline=False)
    if user:
        embed.set_author(name=f"{user.display_name}님의 티바트 기원", icon_url=getattr(getattr(user, "display_avatar", None), "url", None))
    embed.set_footer(text=core.FAN_SIMULATOR_DISCLAIMER)

    high_items = [it for it in drawn if it["rank"] >= 5]
    if not high_items and len(drawn) == 1:
        high_items = [drawn[0]]
    elif not high_items and r4:
        high_items = sorted(r4, key=lambda x: (x["kind"] != "char", not x.get("is_pickup")))[:2]
    return embed, high_items


async def send_genshin_pull_result(
    interaction: discord.Interaction,
    result: dict,
    view: discord.ui.View,
    skip_anim: bool = False,
    edit_in_place: bool = False,
):
    drawn = result["drawn"]
    banner_key = result["banner_key"]
    main_embed, high_items = _build_genshin_result_embed(result, interaction.user)
    want_grid = len(drawn) >= 2
    splash_targets = high_items[:9]

    async def _empty_grid():
        return None, None

    async def _empty_list():
        return []

    img_coro = (
        asyncio.gather(*(asyncio.to_thread(genshin_core.fetch_genshin_item_image_bytes, it, True) for it in splash_targets))
        if splash_targets else _empty_list()
    )
    det_coro = (
        asyncio.gather(*(asyncio.to_thread(genshin_core.fetch_genshin_detail_kr, it["id"], it["kind"]) for it in splash_targets))
        if splash_targets else _empty_list()
    )
    tag = "연습 모드" if result["practice"] else f"{result['user_state'].get('total_pulls', 0)}회 누적"
    grid_coro = (
        asyncio.to_thread(genshin_core.build_genshin_10pull_grid_bytes, drawn, banner_key, tag)
        if want_grid else _empty_grid()
    )

    intro_msg = None
    in_place_edited = False
    if not skip_anim:
        intro_embed = await asyncio.to_thread(_build_genshin_intro_embed, result)
        if edit_in_place:
            try:
                await core.safe_edit_response(
                    interaction,
                    embeds=[intro_embed],
                    attachments=[],
                    view=None,
                    raise_on_error=True,
                )
                in_place_edited = True
            except Exception:
                pass
        else:
            try:
                intro_msg = await core.send_v2(interaction.followup, embed=intro_embed, wait=True)
            except Exception:
                intro_msg = None
        img_results, det_results, grid_res, _ = await asyncio.gather(img_coro, det_coro, grid_coro, asyncio.sleep(3.5))
    else:
        img_results, det_results, grid_res = await asyncio.gather(img_coro, det_coro, grid_coro)

    file_specs: list[tuple[bytes, str]] = []
    total_bytes = 0
    if grid_res is not None:
        if isinstance(grid_res, tuple):
            g_bytes, g_fn = grid_res
        else:
            g_bytes, g_fn = grid_res.getvalue(), "genshin_grid.png"
        if g_bytes and len(g_bytes) <= _MAX_TOTAL_BYTES:
            safe_g_fn = g_fn or "genshin_grid.png"
            file_specs.append((g_bytes, safe_g_fn))
            total_bytes += len(g_bytes)
            main_embed.set_image(url=f"attachment://{safe_g_fn}")

    embeds = [main_embed]
    splash_pairs: list[tuple[discord.Embed, dict]] = []
    if not want_grid and splash_targets and img_results:
        sb, sfn = img_results[0]
        if sb and len(file_specs) < _MAX_FILES and total_bytes + len(sb) <= _MAX_TOTAL_BYTES:
            safe_fn = f"gi_1_{sfn}"
            file_specs.append((sb, safe_fn))
            total_bytes += len(sb)
            main_embed.set_image(url=f"attachment://{safe_fn}")
        else:
            main_embed.set_image(url=genshin_core.get_genshin_primary_image_url(splash_targets[0], True))
    else:
        for idx, (it, (sb, sfn), det) in enumerate(zip(splash_targets, img_results, det_results), start=1):
            if len(embeds) >= 10:
                break
            p_tag = "🎯 [픽업!] " if it.get("is_pickup") else ""
            n_tag = "✨ [NEW] " if it.get("is_new") else ""
            c_title = f"{p_tag}{n_tag}{it['rarity_label']} {it['name']}"
            if it["kind"] == "char":
                el_t = f"{it.get('element_emoji', '')} {it.get('element_name', '')}"
                wt_t = f"{it.get('weapon_type_emoji', '')} {it.get('weapon_type_name', '')}"
                extra_lines = [f"• **원소/무기:** {el_t} · {wt_t} · 📍 `{it.get('region_name', '티바트')}`"]
                if det.get("title"):
                    extra_lines.append(f"• **이명/별자리:** `{det['title']}`" + (f" ({det['constellation']})" if det.get("constellation") else ""))
                if det.get("cv_kr"):
                    extra_lines.append(f"• **한국어 성우:** `CV. {det['cv_kr']}`")
                if det.get("detail"):
                    d_txt = det["detail"]
                    extra_lines.append(f"• 💬 *\"{d_txt[:140]}{'…' if len(d_txt) > 140 else ''}\"*")
            elif it["kind"] == "artifact":
                extra_lines = [
                    f"• **감정 부위/주옵션:** {it.get('slot_name', '🏺성유물')} · **`{it.get('main_stat', '-')}`**",
                    f"• **부옵션 감정:** `{', '.join(it.get('sub_stats') or ['-'])}`",
                ]
                b2 = it.get("bonus_2p") or det.get("bonus_2p")
                b4 = it.get("bonus_4p") or det.get("bonus_4p")
                if b2:
                    extra_lines.append(f"• **2세트 효과:** {b2}")
                if b4:
                    extra_lines.append(f"• **4세트 효과:** {b4[:120]}{'…' if len(b4) > 120 else ''}")
            else:
                extra_lines = [
                    f"• **무기군:** {it.get('weapon_type_emoji', '')} {it.get('weapon_type_name', '')} · **부옵션:** `{it.get('special_prop_name', '-')}`"
                ]
                if det.get("description"):
                    d_txt = det["description"]
                    extra_lines.append(f"• 📜 *\"{d_txt[:140]}{'…' if len(d_txt) > 140 else ''}\"*")

            sp_embed = discord.Embed(
                title=c_title[:256],
                description="\n".join(extra_lines),
                color=discord.Color.from_rgb(255, 206, 86) if it["rank"] == 5 else discord.Color.from_rgb(176, 118, 255),
            )
            if sb and len(file_specs) < _MAX_FILES and total_bytes + len(sb) <= _MAX_TOTAL_BYTES:
                safe_fn = f"gi_{idx}_{sfn}"
                file_specs.append((sb, safe_fn))
                total_bytes += len(sb)
                sp_embed.set_image(url=f"attachment://{safe_fn}")
            else:
                sp_embed.set_image(url=genshin_core.get_genshin_primary_image_url(it, True))
            embeds.append(sp_embed)
            splash_pairs.append((sp_embed, it))

    if hasattr(view, "last_res"):
        view.last_res = result
    if hasattr(view, "last_file_specs"):
        view.last_file_specs = list(file_specs)
    def _make_files():
        return [discord.File(io.BytesIO(b), filename=fn) for b, fn in file_specs]

    if edit_in_place or in_place_edited:
        try:
            await core.safe_edit_response(
                interaction,
                embeds=embeds,
                attachments=_make_files(),
                view=view,
                raise_on_error=True,
            )
            return
        except discord.HTTPException:
            main_embed.set_image(url=None)
            for sp_e, sp_it in splash_pairs:
                sp_e.set_image(url=genshin_core.get_genshin_primary_image_url(sp_it, True))
            try:
                await core.safe_edit_response(
                    interaction,
                    embeds=embeds,
                    attachments=[],
                    view=view,
                    raise_on_error=True,
                )
                return
            except Exception:
                pass
        except Exception:
            pass

    if intro_msg is not None:
        try:
            await core.edit_v2(intro_msg, embeds=embeds, attachments=_make_files(), view=view)
            return
        except Exception:
            try:
                await intro_msg.delete()
            except Exception:
                pass

    try:
        if file_specs:
            await core.send_v2(interaction.followup, embeds=embeds, files=_make_files(), view=view, wait=True)
        else:
            await core.send_v2(interaction.followup, embeds=embeds, view=view, wait=True)
    except discord.HTTPException:
        main_embed.set_image(url=None)
        for sp_e, sp_it in splash_pairs:
            sp_e.set_image(url=genshin_core.get_genshin_primary_image_url(sp_it, True))
        await core.send_v2(interaction.followup, embeds=embeds, view=view, wait=True)


# ==========================================
# 인터랙티브 SafeView 클래스들 (봇 재시작 복구 대응 기본값 완비)
# ==========================================
class _GenshinBannerSelect(discord.ui.Select):
    def __init__(self, current_banner: str = "char1", eff_pickup: dict | None = None):
        eff = eff_pickup or genshin_core.resolve_effective_genshin_pickup(None)
        c1_name = eff["char1"]["name"] if eff.get("char1") else "픽업 캐릭터 ①"
        c2_name = eff["char2"]["name"] if eff.get("char2") else "픽업 캐릭터 ②"
        w_names = " / ".join(w["name"] for w in (eff.get("weapon_1"), eff.get("weapon_2")) if w) or "픽업 무기"
        a_names = " / ".join(a["name"] for a in (eff.get("artifact_1"), eff.get("artifact_2")) if a) or "비경 성유물"
        options = [
            discord.SelectOption(label="🌠 캐릭터 이벤트 기원 ①", value="char1", description=f"픽업: {c1_name}"[:95], default=(current_banner == "char1")),
            discord.SelectOption(label="🌙 캐릭터 이벤트 기원 ②", value="char2", description=f"픽업: {c2_name}"[:95], default=(current_banner == "char2")),
            discord.SelectOption(label="⚔️ 신의 주조 (무기 기원)", value="weapon", description=f"픽업: {w_names}"[:95], default=(current_banner == "weapon")),
            discord.SelectOption(label="🏺 비경 성유물 축복 (성유물 감정)", value="artifact", description=f"픽업 세트: {a_names}"[:95], default=(current_banner == "artifact")),
            discord.SelectOption(label="🌌 세상 여행 (상시 기원)", value="standard", description="상시 5성 캐릭터·무기 · 초기 4성 포함", default=(current_banner == "standard")),
        ]
        super().__init__(
            placeholder="🎰 기원 배너 전환 (캐릭터·무기·성유물·상시)...",
            options=options,
            row=0,
            custom_id="norosi:GenshinPullAgainView:banner_select",
        )

    async def callback(self, interaction: discord.Interaction):
        view: GenshinPullAgainView = self.view
        if not await view._check_owner(interaction):
            return
        view.banner_key = self.values[0]
        await view._run_repull_with_cooldown(interaction, view.last_count, edit_in_place=True)


async def return_to_genshin_gacha_view(
    interaction: discord.Interaction,
    parent_gacha_view: Optional["GenshinPullAgainView"] = None,
    guild_id: int = 0,
    user: Optional[discord.abc.User] = None,
):
    """원신 기원 서브 화면(신의 궤도·보관함·페이몬 상점·파티 편성·도감)에서 원신 기원 화면으로 즉시 복귀"""
    target_user = user or (getattr(parent_gacha_view, "user", None) if parent_gacha_view else None) or interaction.user
    gid = guild_id or (interaction.guild_id or 0)
    def _get_u_state():
        with core._DATA_LOCK:
            data = core.get_cached_data_ro()
            return copy.deepcopy(genshin_core.ensure_genshin_user(data, gid, target_user.id))

    u_state = await asyncio.to_thread(_get_u_state)

    if parent_gacha_view is not None and getattr(parent_gacha_view, "last_res", None):
        res = dict(parent_gacha_view.last_res)
        res["user_state"] = u_state
        parent_gacha_view._build_items()
        await send_genshin_pull_result(
            interaction,
            res,
            view=parent_gacha_view,
            skip_anim=True,
            edit_in_place=True,
        )
        return

    repull_view = parent_gacha_view or GenshinPullAgainView(user=target_user)
    repull_view.user = target_user
    repull_view._build_items()

    b_key = repull_view.banner_key if repull_view.banner_key in genshin_core.GENSHIN_BANNER_CONFIGS else "char1"
    b_cfg = genshin_core.GENSHIN_BANNER_CONFIGS[b_key]
    pity_line = (
        f"• **천장 스택:** 캐릭터 `{u_state.get('pity_char', 0)}/90` · 무기 `{u_state.get('pity_weapon', 0)}/80`"
        f" · 성유물 `{u_state.get('pity_artifact', 0)}/50` · 상시 `{u_state.get('pity_standard', 0)}/90`"
    )
    wallet_line = (
        f"• **보유 재화:** ✨ 스타라이트 `{u_state.get('starglitter', 0):,}` · 💠 스타더스트 `{u_state.get('stardust', 0):,}`"
        f" · 🌈 뒤얽힌 인연 `{u_state.get('intertwined_fate', 0):,}` · 💫 만남의 인연 `{u_state.get('acquaint_fate', 0):,}`"
    )
    embed = discord.Embed(
        title=f"🌠 원신 티바트 기원 — {b_cfg['name']}",
        description=f"👤 **{target_user.display_name}**님의 기원 대기 화면입니다.",
        color=discord.Color.from_rgb(244, 198, 92),
        timestamp=datetime.datetime.now(core.KST),
    )
    embed.add_field(name="🧭 천장 스택 & 재화 현황", value=f"{pity_line}\n{wallet_line}", inline=False)
    embed.set_footer(text=core.FAN_SIMULATOR_DISCLAIMER)
    await core.safe_edit_response(interaction, content=None, embeds=[embed], attachments=[], view=repull_view)


class GenshinPullAgainView(core.SafeView):
    _v2_hero_cta = ("norosi:GenshinPullAgainView:pull_10",)
    _v2_overflow_menus = (
        {
            "row": 0,
            "groups": (
                ("🧭 원신 바로가기", ("inv", "shop", "party", "dex")),
            ),
        },
    )
    _v2_overflow_descriptions = {
        "inv": "보유 중인 캐릭터·무기 보관함을 엽니다.",
        "shop": "스타라이트·페이몬 상점을 엽니다.",
        "party": "출전 파티 편성을 관리합니다.",
        "dex": "캐릭터·무기 도감을 확인합니다.",
    }
    def __init__(
        self,
        user: discord.User | None = None,
        banner_key: str = "char1",
        skip_anim: bool | None = None,
        practice: bool = False,
        last_count: int = 10,
    ):
        super().__init__(timeout=300)
        self.user = user
        self.banner_key = banner_key
        uid = getattr(user, 'id', 0) or 0
        self.skip_anim = bool(skip_anim) if skip_anim is not None else bool(core.get_user_ui_pref(uid, 'gi_skip_anim', False))
        self.practice = practice
        self.last_count = last_count
        self.last_res: dict | None = None
        self.last_file_specs: list = []
        self._lock = asyncio.Lock()
        self._build_items()

    def _restore_from_message(self, interaction: discord.Interaction):
        msg = getattr(interaction, "message", None)
        if not msg:
            return
        for row in getattr(msg, "components", []) or []:
            for comp in getattr(row, "children", []) or []:
                for opt in getattr(comp, "options", []) or []:
                    if getattr(opt, "default", False):
                        val = str(getattr(opt, "value", "") or "")
                        if val in genshin_core.GENSHIN_BANNER_CONFIGS:
                            self.banner_key = val
                lbl = str(getattr(comp, "label", "") or "")
                if "실전 모드 전환" in lbl:
                    self.practice = True
                elif "연습 모드 전환" in lbl:
                    self.practice = False
                elif "연출 스킵 ON" in lbl:
                    self.skip_anim = True
                elif "연출 보기" in lbl:
                    self.skip_anim = False
        self._build_items()

    def _build_items(self):
        self.clear_items()
        data = core.get_cached_data()
        eff = genshin_core.resolve_effective_genshin_pickup(data.get("genshin_pickup"))
        self.add_item(_GenshinBannerSelect(self.banner_key, eff))

        b10 = discord.ui.Button(
            label="🌠 10회 기원",
            style=discord.ButtonStyle.primary,
            row=1,
            custom_id="norosi:GenshinPullAgainView:pull_10",
        )
        b10.callback = self._on_10
        self.add_item(b10)

        b1 = discord.ui.Button(
            label="✨ 1회 기원",
            style=discord.ButtonStyle.secondary,
            row=1,
            custom_id="norosi:GenshinPullAgainView:pull_1",
        )
        b1.callback = self._on_1
        self.add_item(b1)

        bskip = discord.ui.Button(
            label="⏩ 연출 스킵 ON" if self.skip_anim else "🎬 연출 보기 (3.5초)",
            style=discord.ButtonStyle.success if self.skip_anim else discord.ButtonStyle.secondary,
            row=1,
            custom_id="norosi:GenshinPullAgainView:toggle_skip",
        )
        bskip.callback = self._on_toggle_skip
        self.add_item(bskip)

        if not self.practice:
            bprac = discord.ui.Button(
                label="🧪 연습 모드 전환",
                style=discord.ButtonStyle.secondary,
                row=1,
                custom_id="norosi:GenshinPullAgainView:toggle_practice",
            )
            bprac.callback = self._on_toggle_practice
            self.add_item(bprac)
        else:
            breal = discord.ui.Button(
                label="⭐ 실전 모드 전환",
                style=discord.ButtonStyle.success,
                row=1,
                custom_id="norosi:GenshinPullAgainView:toggle_practice",
            )
            breal.callback = self._on_toggle_practice
            self.add_item(breal)

        if self.banner_key == "weapon":
            bfate = discord.ui.Button(
                label="🧭 신의 궤도 변경",
                style=discord.ButtonStyle.secondary,
                row=2,
                custom_id="norosi:GenshinPullAgainView:fate_btn",
            )
            bfate.callback = self._on_fate_btn
            self.add_item(bfate)

        binv = discord.ui.Button(
            label="🎒 보관함",
            style=discord.ButtonStyle.secondary,
            row=2,
            custom_id="norosi:GenshinPullAgainView:inv",
        )
        binv.callback = self._on_inv
        self.add_item(binv)

        bshop = discord.ui.Button(
            label="🛍️ 페이몬 상점",
            style=discord.ButtonStyle.secondary,
            row=2,
            custom_id="norosi:GenshinPullAgainView:shop",
        )
        bshop.callback = self._on_shop
        self.add_item(bshop)

        bparty = discord.ui.Button(
            label="⚔️ 파티 편성",
            style=discord.ButtonStyle.secondary,
            row=2,
            custom_id="norosi:GenshinPullAgainView:party",
        )
        bparty.callback = self._on_party
        self.add_item(bparty)

        bdex = discord.ui.Button(
            label="📖 도감",
            style=discord.ButtonStyle.secondary,
            row=2,
            custom_id="norosi:GenshinPullAgainView:dex",
        )
        bdex.callback = self._on_dex
        self.add_item(bdex)

    async def _check_owner(self, interaction: discord.Interaction) -> bool:
        if self.user and interaction.user.id != self.user.id:
            await core.safe_send_response(interaction, "❌ 본인의 기원 화면에서만 조작할 수 있습니다!", ephemeral=True)
            return False
        if self.user is None:
            self.user = interaction.user
        return True

    async def _run_repull_with_cooldown(
        self,
        interaction: discord.Interaction,
        count: int,
        edit_in_place: bool = False,
    ):
        if self._lock.locked():
            await core.safe_send_response(interaction, "⏳ 이전 요청을 처리 중입니다. 잠시 후 다시 눌러 주세요.", ephemeral=True)
            return
        async with self._lock:
            if not self.practice:
                ok, rem = core.check_and_update_gacha_cooldown(interaction.user.id, skip_anim=self.skip_anim)
                if not ok:
                    return await core.safe_send_response(
                        interaction,
                        f"⏳ 가챠 쿨타임 중입니다! **`{rem:.1f}초`** 후 다시 기원해 주세요. ({'스킵 5.0초' if self.skip_anim else '기본 3.5초'})",
                        ephemeral=True,
                    )
            await core.safe_defer(interaction)
            self.last_count = count
            self._build_items()
            res = await asyncio.to_thread(
                genshin_core.execute_genshin_pull,
                interaction.guild_id or 0,
                interaction.user.id,
                self.banner_key,
                count,
                self.practice,
            )
            await send_genshin_pull_result(
                interaction,
                res,
                view=self,
                skip_anim=self.skip_anim,
                edit_in_place=edit_in_place,
            )

    async def _on_10(self, interaction: discord.Interaction):
        if not await self._check_owner(interaction):
            return
        await self._run_repull_with_cooldown(interaction, 10, edit_in_place=True)

    async def _on_1(self, interaction: discord.Interaction):
        if not await self._check_owner(interaction):
            return
        await self._run_repull_with_cooldown(interaction, 1, edit_in_place=True)

    async def _on_toggle_skip(self, interaction: discord.Interaction):
        if not await self._check_owner(interaction):
            return
        await core.safe_defer(interaction)
        self.skip_anim = not self.skip_anim
        await asyncio.to_thread(core.set_user_ui_pref, interaction.user.id, "gi_skip_anim", self.skip_anim)
        self._build_items()
        await core.safe_edit_response(interaction, view=self)

    async def _on_toggle_practice(self, interaction: discord.Interaction):
        if not await self._check_owner(interaction):
            return
        await core.safe_defer(interaction)
        self.practice = not self.practice
        self._build_items()
        await core.safe_edit_response(interaction, view=self)

    async def _on_fate_btn(self, interaction: discord.Interaction):
        if not await self._check_owner(interaction):
            return
        await core.safe_defer(interaction)
        v = GenshinFatePathView(interaction.guild_id or 0, interaction.user, parent_gacha_view=self)
        await core.safe_edit_response(interaction, content=None, embeds=[v.build_embed()], attachments=[], view=v)

    async def _on_inv(self, interaction: discord.Interaction):
        if not await self._check_owner(interaction):
            return
        await core.safe_defer(interaction)
        v = GenshinInventoryView(interaction.guild_id or 0, interaction.user, parent_gacha_view=self)
        await core.safe_edit_response(interaction, content=None, embeds=[v.build_embed()], attachments=[], view=v)

    async def _on_shop(self, interaction: discord.Interaction):
        if not await self._check_owner(interaction):
            return
        await core.safe_defer(interaction)
        v = GenshinShopView(interaction.guild_id or 0, interaction.user, parent_gacha_view=self)
        await core.safe_edit_response(interaction, content=None, embeds=[v.build_embed()], attachments=[], view=v)

    async def _on_party(self, interaction: discord.Interaction):
        if not await self._check_owner(interaction):
            return
        await core.safe_defer(interaction)
        v = GenshinPartyView(interaction.guild_id or 0, interaction.user, parent_gacha_view=self)
        await core.safe_edit_response(interaction, content=None, embeds=[v.build_embed()], attachments=[], view=v)

    async def _on_dex(self, interaction: discord.Interaction):
        if not await self._check_owner(interaction):
            return
        await core.safe_defer(interaction)
        v = GenshinPokedexView(interaction.guild_id or 0, interaction.user, tab="owned", parent_gacha_view=self)
        await core.safe_edit_response(interaction, content=None, embeds=[v.build_embed()], attachments=[], view=v)


class GenshinFatePathView(core.SafeView):
    _v2_hero_cta = ("🧭",)
    def __init__(self, guild_id: int = 0, user: discord.User | None = None, parent_gacha_view=None):
        super().__init__(timeout=600)
        self.guild_id = guild_id
        self.user = user
        self.parent_gacha_view = parent_gacha_view
        self._build()

    def _restore_from_message(self, interaction: discord.Interaction):
        if self.user is None:
            self.user = interaction.user
        if not self.guild_id and interaction.guild_id:
            self.guild_id = interaction.guild_id
        self._build()

    def _build(self):
        self.clear_items()
        data, u_data = _get_genshin_cached_state(self.guild_id, self.user.id if self.user else 0)
        eff = genshin_core.resolve_effective_genshin_pickup(data.get("genshin_pickup"))
        cur_id = u_data.get("fate_target_id")

        for idx, w in enumerate((eff.get("weapon_1"), eff.get("weapon_2")), start=1):
            if not w:
                continue
            is_sel = (cur_id == w["id"])
            btn = discord.ui.Button(
                label=f"🧭 {w['name']}"[:80],
                style=discord.ButtonStyle.success if is_sel else discord.ButtonStyle.primary,
                row=0,
                custom_id=f"norosi:GenshinFatePathView:weapon_{idx}",
            )
            wid = w["id"]

            async def _cb(interaction: discord.Interaction, target_id=wid):
                await self._select(interaction, target_id)

            btn.callback = _cb
            self.add_item(btn)

        b_clear = discord.ui.Button(
            label="❌ 궤도 해제",
            style=discord.ButtonStyle.danger,
            row=1,
            custom_id="norosi:GenshinFatePathView:clear",
        )

        async def _cb_clr(interaction: discord.Interaction):
            await self._select(interaction, "NONE")

        b_clear.callback = _cb_clr
        self.add_item(b_clear)

        b_back = discord.ui.Button(
            label="↩️ 기원으로 돌아가기",
            style=discord.ButtonStyle.secondary,
            row=1,
            custom_id="norosi:GenshinFatePathView:back_to_gacha",
        )
        b_back.callback = self._on_back_to_gacha
        self.add_item(b_back)

    async def _on_back_to_gacha(self, interaction: discord.Interaction):
        if self.user and interaction.user.id != self.user.id:
            return await core.safe_send_response(interaction, "❌ 본인만 조작할 수 있습니다.", ephemeral=True)
        lock = self.get_action_lock()
        if lock.locked():
            return await core.safe_send_response(interaction, "⏳ 이전 요청을 처리 중입니다. 잠시 후 다시 시도해 주세요!", ephemeral=True)
        async with lock:
            await core.safe_defer(interaction)
            await return_to_genshin_gacha_view(interaction, self.parent_gacha_view, self.guild_id, self.user)

    async def _select(self, interaction: discord.Interaction, target_id: str):
        if self.user and interaction.user.id != self.user.id:
            return await core.safe_send_response(interaction, "❌ 본인만 궤도를 설정할 수 있습니다.", ephemeral=True)
        lock = self.get_action_lock()
        if lock.locked():
            return await core.safe_send_response(interaction, "⏳ 이전 요청을 처리 중입니다. 잠시 후 다시 시도해 주세요!", ephemeral=True)
        async with lock:
            await core.safe_defer(interaction)
            if self.user is None:
                self.user = interaction.user
            gid = self.guild_id or (interaction.guild_id or 0)
            self.guild_id = gid
            ok, msg, _ = await asyncio.to_thread(genshin_core.set_genshin_fate_path, gid, interaction.user.id, target_id)
            self._build()
            await core.safe_edit_response(interaction, content=msg, embed=self.build_embed(), view=self)

    def build_embed(self) -> discord.Embed:
        data, u_data = _get_genshin_cached_state(self.guild_id, self.user.id if self.user else 0)
        eff = genshin_core.resolve_effective_genshin_pickup(data.get("genshin_pickup"))
        ft = u_data.get("fate_target_id")
        fp = int(u_data.get("fate_point", 0))
        w1, w2 = eff.get("weapon_1"), eff.get("weapon_2")
        cur_obj = next((w for w in (w1, w2) if w and w["id"] == ft), None)
        cur_txt = f"`★★★★★ {cur_obj['name']}` (`운명 포인트 {fp}/1`)" if cur_obj else "미설정 (`0/1`)"
        return discord.Embed(
            title="🧭 신의 주조 — 신의 궤도 정하기",
            description=(
                "원하는 픽업 5성 무기를 1종 선택하면, 다른 5성 무기가 나왔을 때 **운명 포인트 1**이 쌓이고\n"
                "다음 5성 무기는 **100% 정해진 무기**로 확정 획득됩니다! *(궤도 변경 시 운명 포인트는 초기화)*\n\n"
                f"• **현재 정해진 무기:** {cur_txt}\n"
                f"• **픽업 ①:** `★★★★★ {w1['name'] if w1 else '-'}`\n"
                f"• **픽업 ②:** `★★★★★ {w2['name'] if w2 else '-'}`"
            ),
            color=discord.Color.from_rgb(255, 165, 76),
        )


class GenshinInventorySearchModal(core.SafeModal, title="🔍 원신 보관함 이름 검색"):
    _modal_intro = "보유 중인 원신 캐릭터·무기·성유물을 이름이나 원소 키워드로 빠르게 필터링합니다."
    _modal_field_descriptions = {
        "keyword_input": "비워두고 제출하면 검색 필터가 초기화됩니다.",
    }
    keyword_input = discord.ui.TextInput(
        label="캐릭터·무기·성유물 이름 (비우면 전체 보기)",
        placeholder="예: 푸리나, 라이덴, 화박연...",
        required=False,
        max_length=40,
    )

    def __init__(self, parent_view: "GenshinInventoryView"):
        super().__init__()
        self.parent_view = parent_view
        if parent_view.search_keyword:
            self.keyword_input.default = parent_view.search_keyword[:40]

    async def on_submit(self, interaction: discord.Interaction):
        self.parent_view.search_keyword = str(self.keyword_input.value or "").strip()
        self.parent_view.page = 0
        self.parent_view._build()
        await core.safe_edit_response(interaction, embed=self.parent_view.build_embed(), view=self.parent_view)


class GenshinInventoryView(core.SafeView):
    _v2_hero_cta = ('search',)
    _v2_collapsible_mode = "all"
    _v2_collapsible_keep_open = 1
    _v2_overflow_menus = (
        {
            'row': 2,
            'groups': (
                ('⚙️ 목록 관리', ('clear_search', 'back_to_gacha')),
            ),
        },
    )
    _v2_overflow_descriptions = {
        'clear_search': '적용된 이름 검색 필터를 해제합니다.',
        'back_to_gacha': '원신 기원 화면으로 돌아갑니다.',
    }
    def __init__(
        self,
        guild_id: int = 0,
        user: discord.User | None = None,
        filter_mode: str = "all",
        page: int = 0,
        search_keyword: str = "",
        parent_gacha_view=None,
    ):
        super().__init__(timeout=300)
        self.guild_id = guild_id
        self.user = user
        self.filter_mode = filter_mode
        self.page = page
        self.search_keyword = str(search_keyword or "").strip()
        self.parent_gacha_view = parent_gacha_view
        self._per_page = 10
        self._build()

    def _get_filtered_items(self) -> tuple[dict, list[dict]]:
        uid = self.user.id if self.user else 0
        _, u_data = _get_genshin_cached_state(self.guild_id, uid)
        items = [
            {**v, "item_key": str(v.get("item_key") or k)}
            for k, v in core.as_dict(u_data.get("items")).items()
            if isinstance(v, dict) and v.get("kind") and v.get("name")
        ]
        if self.filter_mode == "char":
            items = [it for it in items if it.get("kind") == "char"]
        elif self.filter_mode == "weapon":
            items = [it for it in items if it.get("kind") == "weapon"]
        elif self.filter_mode == "artifact":
            items = [it for it in items if it.get("kind") == "artifact"]
        elif self.filter_mode == "r5":
            items = [it for it in items if it.get("rank") == 5]
        elif self.filter_mode == "r4":
            items = [it for it in items if it.get("rank") == 4]
        elif self.filter_mode == "r3":
            items = [it for it in items if int(it.get("rank", 3)) <= 3]
        elif self.filter_mode == "locked":
            items = [it for it in items if it.get("locked")]
        if self.search_keyword:
            kw_low = self.search_keyword.lower()
            items = [it for it in items if kw_low in str(it.get("name") or "").lower()]
        kind_ord = {"char": 0, "weapon": 1, "artifact": 2}
        items.sort(key=lambda x: (-int(x.get("rank", 3)), kind_ord.get(x.get("kind"), 9), -int(x.get("level", 1)), -int(x.get("count", 1)), x.get("name", "")))
        return u_data, items

    def _build(self):
        self.clear_items()
        _, items = self._get_filtered_items()
        max_page = max(0, (len(items) - 1) // self._per_page)
        self.page = max(0, min(self.page, max_page))
        slice_items = items[self.page * self._per_page:(self.page + 1) * self._per_page]

        f_opts = [
            discord.SelectOption(label="📋 전체 보유 목록", value="all", default=(self.filter_mode == "all")),
            discord.SelectOption(label="🧍 캐릭터만 보기", value="char", default=(self.filter_mode == "char")),
            discord.SelectOption(label="⚔️ 무기만 보기", value="weapon", default=(self.filter_mode == "weapon")),
            discord.SelectOption(label="🏺 성유물만 보기", value="artifact", default=(self.filter_mode == "artifact")),
            discord.SelectOption(label="🌟 5성만 보기", value="r5", default=(self.filter_mode == "r5")),
            discord.SelectOption(label="💜 4성만 보기", value="r4", default=(self.filter_mode == "r4")),
            discord.SelectOption(label="💙 3성 이하 보기", value="r3", default=(self.filter_mode == "r3")),
            discord.SelectOption(label="🔒 잠금 항목만", value="locked", default=(self.filter_mode == "locked")),
        ]
        sel_f = discord.ui.Select(
            placeholder="🔍 보관함 필터 선택...",
            options=f_opts,
            row=0,
            custom_id="norosi:GenshinInventoryView:filter_select",
        )
        sel_f.callback = self._on_filter
        self.add_item(sel_f)

        if slice_items:
            d_opts = []
            seen_vals = set()
            for it in slice_items:
                val = str(it.get("item_key") or it.get("id") or it.get("name") or "unknown")[:100]
                if val in seen_vals:
                    continue
                seen_vals.add(val)
                ikind = it.get("kind")
                if ikind == "char":
                    tag = f"C{it.get('constellation', 0)}"
                elif ikind == "artifact":
                    tag = f"+{it.get('level', 4)}"
                else:
                    tag = f"R{it.get('refinement', 1)}"
                lock_icon = "🔒 " if it.get("locked") else ""
                d_opts.append(discord.SelectOption(
                    label=f"{lock_icon}{it.get('rarity_label', '⭐')} {it.get('name', '알 수 없음')} ({tag})"[:95],
                    value=val,
                    description=f"Lv.{it.get('level', 1)} · 보유 {it.get('count', 1)}회 · 클릭해 스플래시/잠금/레벨업"[:95],
                ))
            if d_opts:
                sel_it = discord.ui.Select(
                    placeholder="🖼️ 상세 일러스트 · 🔒잠금 · ⬆️레벨업 선택...",
                    options=d_opts,
                    row=1,
                    custom_id="norosi:GenshinInventoryView:item_select",
                )
                sel_it.callback = self._on_select_item
                self.add_item(sel_it)

        b_prev = discord.ui.Button(
            label="◀",
            style=discord.ButtonStyle.secondary,
            disabled=(self.page <= 0),
            row=2,
            custom_id="norosi:GenshinInventoryView:prev",
        )
        b_prev.callback = self._on_prev
        self.add_item(b_prev)

        b_next = discord.ui.Button(
            label="▶",
            style=discord.ButtonStyle.secondary,
            disabled=(self.page >= max_page),
            row=2,
            custom_id="norosi:GenshinInventoryView:next",
        )
        b_next.callback = self._on_next
        self.add_item(b_next)

        b_search = discord.ui.Button(
            label=f"🔍 검색: {self.search_keyword[:12]}" if self.search_keyword else "🔍 이름 검색",
            style=discord.ButtonStyle.primary if self.search_keyword else discord.ButtonStyle.secondary,
            row=2,
            custom_id="norosi:GenshinInventoryView:search",
        )
        b_search.callback = self._on_search
        self.add_item(b_search)

        if self.search_keyword:
            b_clear = discord.ui.Button(
                label="✖️ 해제",
                style=discord.ButtonStyle.danger,
                row=2,
                custom_id="norosi:GenshinInventoryView:clear_search",
            )
            b_clear.callback = self._on_clear_search
            self.add_item(b_clear)

        b_back = discord.ui.Button(
            label="↩️ 돌아가기",
            style=discord.ButtonStyle.secondary,
            row=2,
            custom_id="norosi:GenshinInventoryView:back_to_gacha",
        )
        b_back.callback = self._on_back_to_gacha
        self.add_item(b_back)

        core.sync_page_number_buttons(
            self,
            current_page=self.page,
            total_pages=max_page + 1,
            row=3,
            on_select=self._on_page_num_selected,
            zero_indexed=True,
            max_buttons=5,
            active_style=discord.ButtonStyle.primary,
            custom_id_prefix="norosi:GenshinInv:p",
        )

    async def _on_back_to_gacha(self, interaction: discord.Interaction):
        if not await self._guard(interaction):
            return
        await core.safe_defer(interaction)
        await return_to_genshin_gacha_view(interaction, self.parent_gacha_view, self.guild_id, self.user)

    async def _on_search(self, interaction: discord.Interaction):
        if not await self._guard(interaction):
            return
        await core.safe_send_modal(interaction, GenshinInventorySearchModal(self))

    async def _on_clear_search(self, interaction: discord.Interaction):
        if not await self._guard(interaction):
            return
        self.search_keyword = ""
        self.page = 0
        self._build()
        await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)

    async def _on_page_num_selected(self, interaction: discord.Interaction, target_page: int):
        if not await self._guard(interaction):
            return
        self.page = target_page
        self._build()
        await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)

    def _restore_from_message(self, interaction: discord.Interaction):
        msg = getattr(interaction, "message", None)
        if not msg:
            return
        if not self.guild_id and interaction.guild_id:
            self.guild_id = interaction.guild_id
        for row in getattr(msg, "components", []) or []:
            for comp in getattr(row, "children", []):
                cid = getattr(comp, "custom_id", "") or ""
                lbl = getattr(comp, "label", "") or ""
                if cid == "norosi:GenshinInventoryView:filter_select":
                    for opt in getattr(comp, "options", []) or []:
                        if getattr(opt, "default", False) and getattr(opt, "value", None):
                            self.filter_mode = str(opt.value)
                elif lbl.startswith("🔍 검색: ") and not self.search_keyword:
                    self.search_keyword = lbl[len("🔍 검색: "):].strip()
        embeds = getattr(msg, "embeds", None) or []
        if embeds and getattr(embeds[0], "description", None):
            m_kw = re.search(r"검색 필터:\*\*\s*`([^`]+)`", embeds[0].description)
            if m_kw:
                self.search_keyword = m_kw.group(1)
            m = re.search(r"페이지:\s*`?(\d+)\s*/\s*(\d+)`?", embeds[0].description)
            if m:
                self.page = max(0, int(m.group(1)) - 1)
        if embeds:
            footer_text = getattr(getattr(embeds[0], "footer", None), "text", None) or ""
            fm = re.search(r"페이지\s*(\d+)\s*/\s*(\d+)", footer_text)
            if fm:
                self.page = max(0, int(fm.group(1)) - 1)
        self._build()

    async def _guard(self, interaction: discord.Interaction) -> bool:
        if self.user and interaction.user.id != self.user.id:
            await core.safe_send_response(interaction, "❌ 본인 보관함만 조작할 수 있습니다.", ephemeral=True)
            return False
        if self.user is None:
            self.user = interaction.user
            self.guild_id = interaction.guild_id or self.guild_id
        return True

    async def _on_filter(self, interaction: discord.Interaction):
        if not await self._guard(interaction):
            return
        await core.safe_defer(interaction)
        self.filter_mode = interaction.data["values"][0]
        self.page = 0
        self._build()
        await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)

    async def _on_prev(self, interaction: discord.Interaction):
        if not await self._guard(interaction):
            return
        await core.safe_defer(interaction)
        self.page = max(0, self.page - 1)
        self._build()
        await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)

    async def _on_next(self, interaction: discord.Interaction):
        if not await self._guard(interaction):
            return
        await core.safe_defer(interaction)
        self.page += 1
        self._build()
        await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)

    async def _on_select_item(self, interaction: discord.Interaction):
        if not await self._guard(interaction):
            return
        ikey = interaction.data["values"][0]
        await core.safe_defer(interaction)
        v = GenshinItemDetailView(
            self.guild_id,
            interaction.user,
            ikey,
            parent_inventory_view=self,
            parent_gacha_view=self.parent_gacha_view,
        )
        emb, f = await v.build_embed_and_file()
        await core.safe_edit_response(
            interaction,
            content=None,
            embed=emb,
            attachments=[f] if f else [],
            view=v,
        )

    def build_embed(self) -> discord.Embed:
        u_data, items = self._get_filtered_items()
        max_page = max(1, (len(items) + self._per_page - 1) // self._per_page)
        slice_items = items[self.page * self._per_page:(self.page + 1) * self._per_page]
        lines = []
        for idx, it in enumerate(slice_items, start=self.page * self._per_page + 1):
            lk = "🔒" if it.get("locked") else "🔓"
            ikind = it.get("kind")
            rlabel = it.get("rarity_label", "⭐")
            iname = it.get("name", "알 수 없음")
            if ikind == "char":
                lines.append(
                    f"**{idx:02d}.** {lk} **{rlabel} {iname}** `C{it.get('constellation', 0)}` · `Lv.{it.get('level', 1)}`\n"
                    f"└ {it.get('element_emoji', '')}{it.get('element_name', '')} · {it.get('weapon_type_emoji', '')}{it.get('weapon_type_name', '')} · 누적 `{it.get('count', 1)}회`"
                )
            elif ikind == "artifact":
                lines.append(
                    f"**{idx:02d}.** {lk} **{rlabel} {iname}** `+{it.get('level', 4)}` · 누적 `{it.get('count', 1)}회`\n"
                    f"└ {it.get('slot_name', '🏺성유물')} · 주옵: `{it.get('main_stat', '-')}` · {it.get('bonus_2p', '')[:36]}"
                )
            else:
                lines.append(
                    f"**{idx:02d}.** {lk} **{rlabel} {iname}** `R{it.get('refinement', 1)}` · 누적 `{it.get('count', 1)}회`\n"
                    f"└ {it.get('weapon_type_emoji', '')}{it.get('weapon_type_name', '')} · {it.get('special_prop_name', '-')}"
                )
        body = "\n".join(lines) if lines else "*(해당 조건에 보유한 캐릭터·무기·성유물이 없습니다)*"
        owner_name = self.user.display_name if self.user else "여행자"
        search_line = f"• **🔍 검색 필터:** `{self.search_keyword}` ({len(items):,}건 일치)\n" if self.search_keyword else ""
        return discord.Embed(
            title=f"🎒 {owner_name}님의 원신 보관함 ({len(items)}종)",
            description=(
                f"✨ 스타라이트 `{u_data.get('starglitter', 0):,}` · 💠 스타더스트 `{u_data.get('stardust', 0):,}` · 📘 영웅의 경험 `{u_data.get('hero_wit', 0):,}권`\n"
                f"• 캐릭터 `{u_data.get('pity_char', 0)}/90` · 무기 `{u_data.get('pity_weapon', 0)}/80` · 성유물 `{u_data.get('pity_artifact', 0)}/50` · 상시 `{u_data.get('pity_standard', 0)}/90`\n"
                f"{search_line}\n"
                f"{body}"
            )[:4050],
            color=discord.Color.from_rgb(40, 74, 150),
            timestamp=datetime.datetime.now(core.KST),
        ).set_footer(text=f"페이지 {self.page + 1}/{max_page}")


class GenshinItemDetailView(core.SafeView):
    _v2_hero_cta = ('lvup',)
    _v2_collapsible_mode = "all"
    _v2_collapsible_keep_open = 1
    _v2_overflow_menus = (
        {
            'row': 0,
            'groups': (
                ('⚙️ 관리·이동', ('lock', 'back_to_inv', 'back_to_gacha')),
            ),
        },
    )
    _v2_overflow_descriptions = {
        'lock': '선택한 캐릭터·무기 잠금을 전환합니다.',
        'back_to_inv': '원신 보관함으로 돌아갑니다.',
        'back_to_gacha': '원신 기원 화면으로 돌아갑니다.',
    }
    def __init__(
        self,
        guild_id: int = 0,
        user: discord.User | None = None,
        item_key: str = "",
        parent_inventory_view=None,
        parent_gacha_view=None,
    ):
        super().__init__(timeout=600)
        self.guild_id = guild_id
        self.user = user
        self.item_key = item_key
        self.parent_inventory_view = parent_inventory_view
        self.parent_gacha_view = parent_gacha_view or getattr(parent_inventory_view, "parent_gacha_view", None)
        self._build()

    def _restore_from_message(self, interaction: discord.Interaction):
        if self.user is None:
            self.user = interaction.user
        if not self.guild_id:
            self.guild_id = interaction.guild_id or 0
        if not self.item_key and interaction.message and interaction.message.embeds:
            title = (interaction.message.embeds[0].title or "").replace("🔒", "").strip()
            for star in ("★★★★★", "★★★★", "★★★", "★★", "★"):
                title = title.replace(star, "").strip()
            if title:
                _, u_data = _get_genshin_cached_state(self.guild_id, self.user.id)
                for k, v in core.as_dict(u_data.get("items")).items():
                    if isinstance(v, dict) and str(v.get("name", "")).strip() == title:
                        self.item_key = str(v.get("item_key") or k)
                        break
        if self.item_key:
            self._build()

    def _build(self):
        self.clear_items()
        _, u_data = _get_genshin_cached_state(self.guild_id, self.user.id if self.user else 0)
        raw_it = core.as_dict(u_data.get("items")).get(self.item_key)
        it = raw_it if isinstance(raw_it, dict) else None
        locked = bool(it.get("locked")) if it else False

        b_lock = discord.ui.Button(
            label="🔓 잠금 해제" if locked else "🔒 잠금 설정",
            style=discord.ButtonStyle.secondary if locked else discord.ButtonStyle.primary,
            row=0,
            custom_id="norosi:GenshinItemDetailView:lock",
        )
        b_lock.callback = self._on_lock
        self.add_item(b_lock)

        if it and it.get("kind") == "char":
            b_lv = discord.ui.Button(
                label="⬆️ +10레벨업" if int(it.get("level", 1)) < 90 else "✅ Lv.90 최대",
                style=discord.ButtonStyle.success,
                disabled=(int(it.get("level", 1)) >= 90),
                row=0,
                custom_id="norosi:GenshinItemDetailView:lvup",
            )
            b_lv.callback = self._on_lvup
            self.add_item(b_lv)
        elif it and it.get("kind") == "artifact":
            art_lv = int(it.get("level", 4))
            b_alv = discord.ui.Button(
                label="🔨 성유물 +4강" if art_lv < 20 else "✅ +20강 최대",
                style=discord.ButtonStyle.success,
                disabled=(art_lv >= 20),
                row=0,
                custom_id="norosi:GenshinItemDetailView:art_lvup",
            )
            b_alv.callback = self._on_art_lvup
            self.add_item(b_alv)

        b_inv = discord.ui.Button(
            label="↩️ 보관함으로",
            style=discord.ButtonStyle.secondary,
            row=1,
            custom_id="norosi:GenshinItemDetailView:back_to_inv",
        )
        b_inv.callback = self._on_back_to_inv
        self.add_item(b_inv)

        b_gacha = discord.ui.Button(
            label="↩️ 기원으로 돌아가기",
            style=discord.ButtonStyle.secondary,
            row=1,
            custom_id="norosi:GenshinItemDetailView:back_to_gacha",
        )
        b_gacha.callback = self._on_back_to_gacha
        self.add_item(b_gacha)

    async def _on_back_to_inv(self, interaction: discord.Interaction):
        if self.user and interaction.user.id != self.user.id:
            return await core.safe_send_response(interaction, "❌ 본인만 조작할 수 있습니다.", ephemeral=True)
        self._restore_from_message(core.wrap_v2_compat_interaction(interaction))
        if self.user and interaction.user.id != self.user.id:
            return await core.safe_send_response(interaction, "❌ 본인만 조작할 수 있습니다.", ephemeral=True)
        await core.safe_defer(interaction)
        inv_view = self.parent_inventory_view or GenshinInventoryView(
            self.guild_id or (interaction.guild_id or 0),
            self.user or interaction.user,
            parent_gacha_view=self.parent_gacha_view,
        )
        inv_view._build()
        await core.safe_edit_response(
            interaction,
            content=None,
            embed=inv_view.build_embed(),
            attachments=[],
            view=inv_view,
        )

    async def _on_back_to_gacha(self, interaction: discord.Interaction):
        if self.user and interaction.user.id != self.user.id:
            return await core.safe_send_response(interaction, "❌ 본인만 조작할 수 있습니다.", ephemeral=True)
        self._restore_from_message(core.wrap_v2_compat_interaction(interaction))
        if self.user and interaction.user.id != self.user.id:
            return await core.safe_send_response(interaction, "❌ 본인만 조작할 수 있습니다.", ephemeral=True)
        await core.safe_defer(interaction)
        await return_to_genshin_gacha_view(interaction, self.parent_gacha_view, self.guild_id, self.user)

    async def build_embed_and_file(self) -> tuple[discord.Embed, discord.File | None]:
        await asyncio.to_thread(genshin_core.load_genshin_kr_db)
        uid_val = self.user.id if self.user else 0

        def _get_owned():
            if not uid_val:
                return None
            with core._DATA_LOCK:
                data = core.get_cached_data_ro()
                u_map = core.safe_get_dict(data, "genshin_users", core.GLOBAL_GACHA_BUCKET)
                u_raw = core.safe_get_dict(u_map, str(uid_val))
                raw_it = core.as_dict(u_raw.get("items")).get(self.item_key)
                return copy.deepcopy(raw_it) if isinstance(raw_it, dict) else None

        owned = await asyncio.to_thread(_get_owned)
        master = genshin_core.GENSHIN_ALL_ITEMS.get(self.item_key) or owned or {"id": "", "kind": "char", "name": "정보 없음", "rank": 4, "rarity_label": "★★★★"}
        it = {**master, **(owned or {})}
        det = await asyncio.to_thread(genshin_core.fetch_genshin_detail_kr, it["id"], it["kind"])
        img_bytes, fn = await asyncio.to_thread(genshin_core.fetch_genshin_item_image_bytes, it, True)

        lines = []
        if it["kind"] == "char":
            lines.append(f"• **원소/무기:** {it.get('element_emoji', '')}{it.get('element_name', '')} · {it.get('weapon_type_emoji', '')}{it.get('weapon_type_name', '')} (`{it.get('region_name', '티바트')}`)")
            lines.append(f"• **성장/돌파:** `Lv.{it.get('level', 1)}/90` · **운명의 자리 `C{it.get('constellation', 0)}/6`** · 전투력 `{genshin_core.compute_genshin_char_power(it):,}`")
            if det.get("title"):
                lines.append(f"• **이명/운명의 자리명:** `{det['title']}` · `{det.get('constellation', '-')}`")
            if det.get("cv_kr"):
                lines.append(f"• **한국어 성우:** `{det['cv_kr']}`")
            if det.get("detail"):
                lines.append(f"\n> {det['detail'][:300]}")
        elif it["kind"] == "artifact":
            lines.append(f"• **성유물 부위/강화:** {it.get('slot_name', '🏺성유물')} · **`+{it.get('level', 4)}/20`** · 누적 `{it.get('count', 1)}회`")
            lines.append(f"• **주옵션:** `{it.get('main_stat', '-')}` · **부옵션:** `{', '.join(it.get('sub_stats') or ['-'])}`")
            if it.get("bonus_2p"):
                lines.append(f"• **2세트 효과:** {it['bonus_2p']}")
            if it.get("bonus_4p"):
                lines.append(f"• **4세트 효과:** {it['bonus_4p'][:250]}")
        else:
            lines.append(f"• **무기군/부옵션:** {it.get('weapon_type_emoji', '')}{it.get('weapon_type_name', '')} · `{it.get('special_prop_name', '-')}`")
            lines.append(f"• **재련 단계:** **`R{it.get('refinement', 1)}/5`** · 누적 `{it.get('count', 1)}회`")
            if det.get("description"):
                lines.append(f"\n> {det['description'][:300]}")

        rk = int(it.get("rank", 4))
        emb_color = (
            discord.Color.from_rgb(255, 204, 82)
            if rk == 5
            else (discord.Color.from_rgb(174, 118, 255) if rk == 4 else discord.Color.from_rgb(84, 168, 255))
        )
        emb = discord.Embed(
            title=f"{'🔒 ' if it.get('locked') else ''}{it.get('rarity_label', '')} {it.get('name', '')}",
            description="\n".join(lines),
            color=emb_color,
        )
        file_obj = None
        if img_bytes:
            file_obj = discord.File(io.BytesIO(img_bytes), filename=fn)
            emb.set_image(url=f"attachment://{fn}")
        else:
            emb.set_image(url=genshin_core.get_genshin_primary_image_url(it, True))
        return emb, file_obj

    async def _on_lock(self, interaction: discord.Interaction):
        if self.user and interaction.user.id != self.user.id:
            return await core.safe_send_response(interaction, "❌ 본인 아이템만 잠금할 수 있습니다.", ephemeral=True)
        self._restore_from_message(core.wrap_v2_compat_interaction(interaction))
        if self.user and interaction.user.id != self.user.id:
            return await core.safe_send_response(interaction, "❌ 본인 아이템만 잠금할 수 있습니다.", ephemeral=True)
        lock = self.get_action_lock()
        if lock.locked():
            return await core.safe_send_response(interaction, "⏳ 이전 요청을 처리 중입니다. 잠시 후 다시 시도해 주세요!", ephemeral=True)
        async with lock:
            await core.safe_defer(interaction)
            self.user = self.user or interaction.user
            gid = self.guild_id or (interaction.guild_id or 0)
            self.guild_id = gid
            await asyncio.to_thread(genshin_core.toggle_genshin_item_lock, gid, interaction.user.id, self.item_key)
            self._build()
            emb, f = await self.build_embed_and_file()
            await core.safe_edit_response(interaction, embed=emb, view=self, attachments=[f] if f else [])

    async def _on_lvup(self, interaction: discord.Interaction):
        if self.user and interaction.user.id != self.user.id:
            return await core.safe_send_response(interaction, "❌ 본인 캐릭터만 레벨업할 수 있습니다.", ephemeral=True)
        self._restore_from_message(core.wrap_v2_compat_interaction(interaction))
        if self.user and interaction.user.id != self.user.id:
            return await core.safe_send_response(interaction, "❌ 본인 캐릭터만 레벨업할 수 있습니다.", ephemeral=True)
        lock = self.get_action_lock()
        if lock.locked():
            return await core.safe_send_response(interaction, "⏳ 이전 요청을 처리 중입니다. 잠시 후 다시 시도해 주세요!", ephemeral=True)
        async with lock:
            await core.safe_defer(interaction)
            self.user = self.user or interaction.user
            gid = self.guild_id or (interaction.guild_id or 0)
            self.guild_id = gid
            ok, msg, _ = await asyncio.to_thread(genshin_core.levelup_genshin_char, gid, interaction.user.id, self.item_key)
            if not ok:
                return await core.safe_send_response(interaction, msg, ephemeral=True)
            self._build()
            emb, f = await self.build_embed_and_file()
            await core.safe_edit_response(interaction, content=msg, embed=emb, view=self, attachments=[f] if f else [])

    async def _on_art_lvup(self, interaction: discord.Interaction):
        if self.user and interaction.user.id != self.user.id:
            return await core.safe_send_response(interaction, "❌ 본인 성유물만 강화할 수 있습니다.", ephemeral=True)
        self._restore_from_message(core.wrap_v2_compat_interaction(interaction))
        if self.user and interaction.user.id != self.user.id:
            return await core.safe_send_response(interaction, "❌ 본인 성유물만 강화할 수 있습니다.", ephemeral=True)
        lock = self.get_action_lock()
        if lock.locked():
            return await core.safe_send_response(interaction, "⏳ 이전 요청을 처리 중입니다. 잠시 후 다시 시도해 주세요!", ephemeral=True)
        async with lock:
            await core.safe_defer(interaction)
            self.user = self.user or interaction.user
            gid = self.guild_id or (interaction.guild_id or 0)
            self.guild_id = gid
            ok, msg, _ = await asyncio.to_thread(genshin_core.levelup_genshin_artifact, gid, interaction.user.id, self.item_key)
            if not ok:
                return await core.safe_send_response(interaction, msg, ephemeral=True)
            self._build()
            emb, f = await self.build_embed_and_file()
            await core.safe_edit_response(interaction, content=msg, embed=emb, view=self, attachments=[f] if f else [])


class GenshinPokedexSearchModal(core.SafeModal, title="🔍 원신 도감 이름 검색"):
    _modal_intro = "전체 원신 도감에서 원하는 캐릭터나 무기의 획득 여부와 상세 정보를 찾습니다."
    _modal_field_descriptions = {
        "keyword_input": "예: 푸리나, 나히다, 호마의 지팡이 등 (비움=필터 해제)",
    }
    keyword_input = discord.ui.TextInput(
        label="캐릭터·무기·성유물 이름 (비우면 전체 보기)",
        placeholder="예: 푸리나, 라이덴, 절연, 화박연...",
        required=False,
        max_length=40,
    )

    def __init__(self, parent_view: "GenshinPokedexView"):
        super().__init__()
        self.parent_view = parent_view
        if parent_view.search_keyword:
            self.keyword_input.default = parent_view.search_keyword[:40]

    async def on_submit(self, interaction: discord.Interaction):
        self.parent_view.search_keyword = str(self.keyword_input.value or "").strip()
        self.parent_view.page = 0
        self.parent_view._build()
        await core.safe_edit_response(interaction, embed=self.parent_view.build_embed(), view=self.parent_view)


class GenshinPokedexView(core.SafeView):
    _v2_hero_cta = ("search",)
    _v2_overflow_mode = "none"
    _v2_collapsible_mode = "all"
    _v2_collapsible_keep_open = 1
    def __init__(
        self,
        guild_id: int = 0,
        user: discord.User | None = None,
        tab: str = "owned",
        kind_filter: str = "all",
        page: int = 0,
        search_keyword: str = "",
        parent_gacha_view=None,
    ):
        super().__init__(timeout=300)
        self.guild_id = guild_id
        self.user = user
        self.tab = tab
        self.kind_filter = kind_filter
        self.page = page
        self.search_keyword = str(search_keyword or "").strip()
        self.parent_gacha_view = parent_gacha_view
        self._per_page = 12
        self._build()

    def _restore_from_message(self, interaction: discord.Interaction):
        msg = getattr(interaction, "message", None)
        if not msg:
            return
        tab_map = {
            "✅ 보유 목록": "owned",
            "✨ 보유 목록": "owned",
            "✨ 보유": "owned",
            "보유함": "owned",
            "보유": "owned",
            "🔒 미보유 목록": "unowned",
            "❔ 미보유": "unowned",
            "미보유": "unowned",
            "📋 전체 도감": "all",
            "📖 전체 도감": "all",
            "📖 전체": "all",
            "전체": "all",
        }
        kf_map = {
            "전체": "all",
            "🧑 캐릭터": "char",
            "캐릭터": "char",
            "🗡️ 무기": "weapon",
            "무기": "weapon",
            "🏺 성유물": "artifact",
            "성유물": "artifact",
            "★5": "r5",
            "★5만": "r5",
            "★4": "r4",
            "★4만": "r4",
            "★3": "r3",
            "★3이하": "r3",
        }
        for row in getattr(msg, "components", []) or []:
            for comp in getattr(row, "children", []) or []:
                lbl = str(getattr(comp, "label", "") or "")
                style = getattr(comp, "style", None)
                if lbl in tab_map and style == discord.ButtonStyle.primary:
                    self.tab = tab_map[lbl]
                elif lbl in kf_map and style == discord.ButtonStyle.success:
                    self.kind_filter = kf_map[lbl]
        if getattr(msg, "embeds", None):
            emb = msg.embeds[0]
            desc = str(getattr(emb, "description", "") or "")
            m_kw = re.search(r"검색 필터:\*\*\s*`([^`]+)`", desc)
            if m_kw:
                self.search_keyword = m_kw.group(1).strip()
            footer_txt = str(getattr(getattr(emb, "footer", None), "text", "") or "")
            m_pg = re.search(r"페이지\s*(\d+)\s*/\s*(\d+)", footer_txt)
            if m_pg:
                self.page = max(0, int(m_pg.group(1)) - 1)
        self._build()

    def _get_list(self) -> tuple[dict, list[dict]]:
        uid = self.user.id if self.user else 0
        stats = genshin_core.get_genshin_pokedex_stats(self.guild_id, uid)
        raw = stats["owned_items"] if self.tab == "owned" else (stats["unowned_items"] if self.tab == "unowned" else (stats["owned_items"] + stats["unowned_items"]))
        if self.kind_filter == "char":
            raw = [it for it in raw if it["kind"] == "char"]
        elif self.kind_filter == "weapon":
            raw = [it for it in raw if it["kind"] == "weapon"]
        elif self.kind_filter == "artifact":
            raw = [it for it in raw if it["kind"] == "artifact"]
        elif self.kind_filter == "r5":
            raw = [it for it in raw if int(it.get("rank", 4)) == 5]
        elif self.kind_filter == "r4":
            raw = [it for it in raw if int(it.get("rank", 4)) == 4]
        elif self.kind_filter == "r3":
            raw = [it for it in raw if int(it.get("rank", 3)) <= 3]
        if self.search_keyword:
            kw = self.search_keyword.lower()
            raw = [
                it for it in raw
                if kw in str(it.get("name", "")).lower()
                or kw in str(it.get("element_name", "")).lower()
                or kw in str(it.get("weapon_type_name", "")).lower()
                or kw in str(it.get("bonus_2p", "")).lower()
            ]
        kind_ord = {"char": 0, "weapon": 1, "artifact": 2}
        raw.sort(key=lambda x: (-int(x.get("rank", 3)), kind_ord.get(x.get("kind"), 9), x.get("name", "")))
        return stats, raw

    def _build(self):
        self.clear_items()
        _, items = self._get_list()
        max_page = max(0, (len(items) - 1) // self._per_page)
        self.page = max(0, min(self.page, max_page))

        for lbl, key in [("보유함", "owned"), ("미보유", "unowned"), ("전체", "all")]:
            b = discord.ui.Button(
                label=lbl,
                style=discord.ButtonStyle.primary if self.tab == key else discord.ButtonStyle.secondary,
                row=0,
                custom_id=f"norosi:GenshinPokedexView:tab_{key}",
            )

            async def _cb(interaction: discord.Interaction, t=key):
                if self.user and interaction.user.id != self.user.id:
                    return await core.safe_send_response(interaction, "❌ 본인 도감 화면에서만 전환 가능합니다.", ephemeral=True)
                await core.safe_defer(interaction)
                self.user = self.user or interaction.user
                self.guild_id = self.guild_id or (interaction.guild_id or 0)
                self.tab = t
                self.page = 0
                self._build()
                await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)

            b.callback = _cb
            self.add_item(b)

        b_search = discord.ui.Button(
            label="🔍 검색" if not self.search_keyword else f"🔍 '{self.search_keyword[:6]}'",
            style=discord.ButtonStyle.primary if self.search_keyword else discord.ButtonStyle.secondary,
            row=0,
            custom_id="norosi:GenshinPokedexView:search",
        )

        async def _on_search(interaction: discord.Interaction):
            if self.user and interaction.user.id != self.user.id:
                return await core.safe_send_response(interaction, "❌ 본인 도감 화면에서만 검색할 수 있습니다.", ephemeral=True)
            self.user = self.user or interaction.user
            self.guild_id = self.guild_id or (interaction.guild_id or 0)
            await core.safe_send_modal(interaction, GenshinPokedexSearchModal(self))

        b_search.callback = _on_search
        self.add_item(b_search)

        if self.search_keyword:
            b_clear = discord.ui.Button(
                label="✖️ 검색 해제",
                style=discord.ButtonStyle.danger,
                row=3,
                custom_id="norosi:GenshinPokedexView:clear_search",
            )

            async def _on_clear(interaction: discord.Interaction):
                if self.user and interaction.user.id != self.user.id:
                    return await core.safe_send_response(interaction, "❌ 본인 도감 화면에서만 조작할 수 있습니다.", ephemeral=True)
                await core.safe_defer(interaction)
                self.search_keyword = ""
                self.page = 0
                self._build()
                await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)

            b_clear.callback = _on_clear
            self.add_item(b_clear)

        for lbl, kf in [("전체", "all"), ("캐릭터", "char"), ("무기", "weapon"), ("성유물", "artifact"), ("★5만", "r5")]:
            b = discord.ui.Button(
                label=lbl,
                style=discord.ButtonStyle.success if self.kind_filter == kf else discord.ButtonStyle.secondary,
                row=1,
                custom_id=f"norosi:GenshinPokedexView:filter_{kf}",
            )

            async def _cb_k(interaction: discord.Interaction, k=kf):
                if self.user and interaction.user.id != self.user.id:
                    return await core.safe_send_response(interaction, "❌ 본인 도감 화면에서만 전환 가능합니다.", ephemeral=True)
                await core.safe_defer(interaction)
                self.user = self.user or interaction.user
                self.guild_id = self.guild_id or (interaction.guild_id or 0)
                self.kind_filter = k
                self.page = 0
                self._build()
                await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)

            b.callback = _cb_k
            self.add_item(b)

        for lbl, kf in [("★4만", "r4"), ("★3이하", "r3")]:
            b_rk = discord.ui.Button(
                label=lbl,
                style=discord.ButtonStyle.success if self.kind_filter == kf else discord.ButtonStyle.secondary,
                row=2,
                custom_id=f"norosi:GenshinPokedexView:filter_{kf}",
            )

            async def _cb_rk(interaction: discord.Interaction, k=kf):
                if self.user and interaction.user.id != self.user.id:
                    return await core.safe_send_response(interaction, "❌ 본인 도감 화면에서만 전환 가능합니다.", ephemeral=True)
                await core.safe_defer(interaction)
                self.user = self.user or interaction.user
                self.guild_id = self.guild_id or (interaction.guild_id or 0)
                self.kind_filter = k if self.kind_filter != k else "all"
                self.page = 0
                self._build()
                await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)

            b_rk.callback = _cb_rk
            self.add_item(b_rk)

        b_prev = discord.ui.Button(
            label="◀ 이전",
            style=discord.ButtonStyle.secondary,
            disabled=(self.page <= 0),
            row=2,
            custom_id="norosi:GenshinPokedexView:prev",
        )
        b_next = discord.ui.Button(
            label="다음 ▶",
            style=discord.ButtonStyle.secondary,
            disabled=(self.page >= max_page),
            row=2,
            custom_id="norosi:GenshinPokedexView:next",
        )

        async def _prev(interaction: discord.Interaction):
            if self.user and interaction.user.id != self.user.id:
                return await core.safe_send_response(interaction, "❌ 본인 도감 화면만 조작 가능합니다.", ephemeral=True)
            await core.safe_defer(interaction)
            self.user = self.user or interaction.user
            self.guild_id = self.guild_id or (interaction.guild_id or 0)
            self.page = max(0, self.page - 1)
            self._build()
            await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)

        async def _next(interaction: discord.Interaction):
            if self.user and interaction.user.id != self.user.id:
                return await core.safe_send_response(interaction, "❌ 본인 도감 화면만 조작 가능합니다.", ephemeral=True)
            await core.safe_defer(interaction)
            self.user = self.user or interaction.user
            self.guild_id = self.guild_id or (interaction.guild_id or 0)
            self.page += 1
            self._build()
            await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)

        b_prev.callback = _prev
        b_next.callback = _next
        self.add_item(b_prev)
        self.add_item(b_next)

        b_back = discord.ui.Button(
            label="↩️ 기원으로 돌아가기",
            style=discord.ButtonStyle.secondary,
            row=3,
            custom_id="norosi:GenshinPokedexView:back_to_gacha",
        )

        async def _back_gacha(interaction: discord.Interaction):
            if self.user and interaction.user.id != self.user.id:
                return await core.safe_send_response(interaction, "❌ 본인 도감 화면만 조작 가능합니다.", ephemeral=True)
            await core.safe_defer(interaction)
            await return_to_genshin_gacha_view(interaction, self.parent_gacha_view, self.guild_id, self.user)

        b_back.callback = _back_gacha
        self.add_item(b_back)

    def build_embed(self) -> discord.Embed:
        stats, items = self._get_list()
        max_page = max(1, (len(items) + self._per_page - 1) // self._per_page)
        sl = items[self.page * self._per_page:(self.page + 1) * self._per_page]
        lines = []
        for it in sl:
            if it["kind"] == "char":
                c_txt = f" `C{it['constellation']}`" if "constellation" in it else ""
                lines.append(f"• {it['rarity_label']} **{it['name']}**{c_txt} ({it.get('element_emoji', '')}{it.get('element_name', '')} · `{it.get('pool_type', '')}`)")
            elif it["kind"] == "artifact":
                l_txt = f" `+{it['level']}`" if "level" in it else ""
                lines.append(f"• {it.get('rarity_label', '★★★★★')} 🏺 **{it['name']}**{l_txt} ({it.get('bonus_2p', '비경 성유물')[:36]})")
            else:
                r_txt = f" `R{it['refinement']}`" if "refinement" in it else ""
                lines.append(f"• {it['rarity_label']} **{it['name']}**{r_txt} ({it.get('weapon_type_emoji', '')}{it.get('weapon_type_name', '')} · `{it.get('pool_type', '')}`)")
        if lines:
            list_body = "\n".join(lines)
        elif self.search_keyword:
            list_body = f"*(검색어 `{self.search_keyword}`에 일치하는 도감 항목이 없습니다 — 상단 `✖️ 검색 해제`를 눌러 전체로 돌아갈 수 있어요)*"
        else:
            list_body = "*(표시할 항목이 없습니다)*"
        owner_n = self.user.display_name if self.user else "여행자"
        w3_own, w3_tot = stats.get("w3", (0, 0))
        w21_own, w21_tot = stats.get("w21", (0, 0))
        a5_own, a5_tot = stats.get("a5", (0, 0))
        a4_own, a4_tot = stats.get("a4", (0, 0))
        a3_own, a3_tot = stats.get("a3", (0, 0))
        search_line = f"• **🔍 검색 필터:** `{self.search_keyword}` ({len(items):,}건 일치)\n" if self.search_keyword else ""
        return discord.Embed(
            title=f"📖 {owner_n}님의 원신 티바트 도감 (공식 DB 전체 동기화)",
            description=(
                f"• **기원 도감 수집률:** `{stats['wishable_owned']}/{stats['wishable_total']}` (**`{stats['rate']:.1f}%`** · 전체 `{stats['owned_total']}/{stats['total_all']}`)\n"
                f"  {stats['bar']}\n"
                f"• **캐릭터 (5★·4★):** ★5 `{stats['c5'][0]}/{stats['c5'][1]}` · ★4 `{stats['c4'][0]}/{stats['c4'][1]}`\n"
                f"• **무기 (5★~1★):** ★5 `{stats['w5'][0]}/{stats['w5'][1]}` · ★4 `{stats['w4'][0]}/{stats['w4'][1]}` · ★3 `{w3_own}/{w3_tot}` · ★2~1 `{w21_own}/{w21_tot}`\n"
                f"• **성유물 세트 (5★~3★):** ★5 `{a5_own}/{a5_tot}` · ★4 `{a4_own}/{a4_tot}` · ★3 `{a3_own}/{a3_tot}`\n"
                f"{search_line}\n"
                f"{list_body}"
            )[:4050],
            color=discord.Color.from_rgb(244, 198, 92),
        ).set_footer(text=f"페이지 {self.page + 1}/{max_page}")


class GenshinShopView(core.SafeView):
    _v2_collapsible_mode = "all"
    _v2_collapsible_keep_open = 1
    def __init__(self, guild_id: int = 0, user: discord.User | None = None, parent_gacha_view=None):
        super().__init__(timeout=300)
        self.guild_id = guild_id
        self.user = user
        self.parent_gacha_view = parent_gacha_view
        self._build()

    def _restore_from_message(self, interaction: discord.Interaction):
        if self.user is None:
            self.user = interaction.user
        if not self.guild_id and interaction.guild_id:
            self.guild_id = interaction.guild_id
        self._build()

    def _build(self):
        self.clear_items()
        cat = genshin_core.get_genshin_shop_catalog()
        opts = []
        for c in cat["chars"]:
            opts.append(discord.SelectOption(
                label=f"✨ [34 스타라이트] ★★★★ {c['name']}",
                value=f"buy_char:{c['id']}",
                description=f"{c['element_name']} · {c['weapon_type_name']} (월 1회 영입/운명의자리 +1)",
            ))
        for w in cat["weapons"]:
            opts.append(discord.SelectOption(
                label=f"⚔️ [24 스타라이트] ★★★★ {w['name']}",
                value=f"buy_wp:{w['id']}",
                description=f"{w['weapon_type_name']} · {w['special_prop_name']} (재련용 중복 구매 가능)",
            ))
        opts.extend([
            discord.SelectOption(label="🌠 [5 스타라이트] 뒤얽힌 인연 ×1", value="glitter_intertwined", description="한도 없음"),
            discord.SelectOption(label="🌌 [5 스타라이트] 만남의 인연 ×1", value="glitter_acquaint", description="한도 없음"),
            discord.SelectOption(label="🌠 [75 스타더스트] 뒤얽힌 인연 ×1", value="dust_intertwined", description="월 5회 제한"),
            discord.SelectOption(label="🌌 [75 스타더스트] 만남의 인연 ×1", value="dust_acquaint", description="월 5회 제한"),
            discord.SelectOption(label="📘 [40 스타더스트] 영웅의 경험 ×5", value="dust_hero_wit", description="보유 캐릭터 Lv.1~90 육성 재료"),
        ])
        sel = discord.ui.Select(
            placeholder="🛒 페이몬의 상점에서 교환할 상품 선택...",
            options=opts[:25],
            row=0,
            custom_id="norosi:GenshinShopView:shop_select",
        )
        sel.callback = self._on_buy
        self.add_item(sel)

        b_back = discord.ui.Button(
            label="↩️ 기원으로 돌아가기",
            style=discord.ButtonStyle.secondary,
            row=1,
            custom_id="norosi:GenshinShopView:back_to_gacha",
        )
        b_back.callback = self._on_back_to_gacha
        self.add_item(b_back)

    async def _on_back_to_gacha(self, interaction: discord.Interaction):
        if self.user and interaction.user.id != self.user.id:
            return await core.safe_send_response(interaction, "❌ 본인의 페이몬 상점 화면만 사용할 수 있습니다.", ephemeral=True)
        lock = self.get_action_lock()
        if lock.locked():
            return await core.safe_send_response(interaction, "⏳ 이전 요청을 처리 중입니다. 잠시 후 다시 시도해 주세요!", ephemeral=True)
        async with lock:
            await core.safe_defer(interaction)
            await return_to_genshin_gacha_view(interaction, self.parent_gacha_view, self.guild_id, self.user)

    async def _on_buy(self, interaction: discord.Interaction):
        if self.user and interaction.user.id != self.user.id:
            return await core.safe_send_response(interaction, "❌ 본인의 페이몬 상점 화면만 사용할 수 있습니다.", ephemeral=True)
        values = list((interaction.data or {}).get("values") or [])
        if not values:
            return await core.safe_send_response(interaction, "❌ 교환할 상품을 선택해 주세요.", ephemeral=True)
        lock = self.get_action_lock()
        if lock.locked():
            return await core.safe_send_response(interaction, "⏳ 이전 요청을 처리 중입니다. 잠시 후 다시 시도해 주세요!", ephemeral=True)
        async with lock:
            await core.safe_defer(interaction)
            self.user = self.user or interaction.user
            gid = self.guild_id or (interaction.guild_id or 0)
            self.guild_id = gid
            offer = values[0]
            ok, msg, _ = await asyncio.to_thread(genshin_core.purchase_genshin_shop_item, gid, interaction.user.id, offer)
            self._build()
            if ok:
                await core.safe_edit_response(interaction, content=msg, embed=self.build_embed(), view=self)
            else:
                await core.safe_send_response(interaction, f"⚠️ {msg}", ephemeral=True)

    def build_embed(self) -> discord.Embed:
        cat = genshin_core.get_genshin_shop_catalog()
        _, u_data = _get_genshin_cached_state(self.guild_id, self.user.id if self.user else 0)
        monthly = core.as_dict(u_data.get("shop_monthly"))
        if monthly.get("month_key") != cat["month_key"]:
            di = da = 0
        else:
            di = int(monthly.get("dust_intertwined", 0))
            da = int(monthly.get("dust_acquaint", 0))

        chars_str = ", ".join(f"**{c['name']}**({c['element_emoji']})" for c in cat["chars"]) or "로테이션 로딩 중"
        wps_str = ", ".join(w["name"] for w in cat["weapons"]) or "-"
        return discord.Embed(
            title=f"🧚 페이몬의 상점 ({cat['month']}월 로테이션)",
            description=(
                f"• **내 보유 재화:** ✨ 스타라이트 **`{u_data.get('starglitter', 0):,}`** · 💠 스타더스트 **`{u_data.get('stardust', 0):,}`**\n"
                f"• **인연 티켓:** 🌠 뒤얽힌 `{u_data.get('intertwined_fate', 0):,}` · 🌌 만남 `{u_data.get('acquaint_fate', 0):,}` · 📘 영웅의 경험 `{u_data.get('hero_wit', 0):,}권`\n\n"
                f"### ✨ 스타라이트 교환\n"
                f"• **이달의 4성 캐릭터 (34개 / 월1회):** {chars_str}\n"
                f"• **이달의 4성 무기 — {cat['weapon_series_name']} (24개):** {wps_str}\n"
                f"• **뒤얽힌/만남의 인연 (5개):** 무제한 교환\n\n"
                f"### 💠 스타더스트 교환\n"
                f"• **뒤얽힌 인연 (75개):** 이달 `{di}/5회`\n"
                f"• **만남의 인연 (75개):** 이달 `{da}/5회`\n"
                f"• **영웅의 경험 ×5권 (40개):** 캐릭터 레벨업(Lv.1~90)용"
            ),
            color=discord.Color.from_rgb(245, 198, 92),
        )


class GenshinPartyView(core.SafeView):
    _v2_collapsible_mode = "all"
    _v2_collapsible_keep_open = 1
    _v2_hero_cta = ("norosi:GenshinPartyView:auto",)
    def __init__(self, guild_id: int = 0, user: discord.User | None = None, parent_gacha_view=None):
        super().__init__(timeout=300)
        self.guild_id = guild_id
        self.user = user
        self.parent_gacha_view = parent_gacha_view
        self._build()

    def _restore_from_message(self, interaction: discord.Interaction):
        if self.user is None:
            self.user = interaction.user
        if not self.guild_id and interaction.guild_id:
            self.guild_id = interaction.guild_id
        self._build()

    def _build(self):
        self.clear_items()
        _, u_data = _get_genshin_cached_state(self.guild_id, self.user.id if self.user else 0)
        owned_chars = [
            {**v, "item_key": str(v.get("item_key") or k)}
            for k, v in core.as_dict(u_data.get("items")).items()
            if isinstance(v, dict) and v.get("kind") == "char"
        ]
        owned_chars.sort(key=lambda c: (-int(c.get("rank", 4)), -int(c.get("level", 1)), -int(c.get("constellation", 0)), c.get("name", "")))

        if owned_chars:
            opts = []
            seen_vals = set()
            for c in owned_chars[:25]:
                val = str(c["item_key"])[:100]
                if val in seen_vals:
                    continue
                seen_vals.add(val)
                opts.append(
                    discord.SelectOption(
                        label=f"{c.get('rarity_label', '⭐')} {c.get('name', '알 수 없음')} (C{c.get('constellation', 0)} · Lv.{c.get('level', 1)})"[:95],
                        value=val,
                        description=f"{c.get('element_emoji', '')}{c.get('element_name', '')} · 전투력 {genshin_core.compute_genshin_char_power(c):,}"[:95],
                    )
                )
            if opts:
                sel = discord.ui.Select(
                    placeholder="⚔️ 파티에 배치할 캐릭터 최대 4명 선택...",
                    options=opts,
                    min_values=1,
                    max_values=min(4, len(opts)),
                    row=0,
                    custom_id="norosi:GenshinPartyView:party_select",
                )
                sel.callback = self._on_pick_party
                self.add_item(sel)

        b_auto = discord.ui.Button(
            label="✨ 최강 전투력 자동 편성",
            style=discord.ButtonStyle.primary,
            row=1,
            custom_id="norosi:GenshinPartyView:auto",
        )
        b_auto.callback = self._on_auto
        self.add_item(b_auto)

        b_clr = discord.ui.Button(
            label="🧹 파티 비우기",
            style=discord.ButtonStyle.danger,
            row=1,
            custom_id="norosi:GenshinPartyView:clear",
        )
        b_clr.callback = self._on_clear
        self.add_item(b_clr)

        b_back = discord.ui.Button(
            label="↩️ 기원으로 돌아가기",
            style=discord.ButtonStyle.secondary,
            row=1,
            custom_id="norosi:GenshinPartyView:back_to_gacha",
        )
        b_back.callback = self._on_back_to_gacha
        self.add_item(b_back)

    async def _on_back_to_gacha(self, interaction: discord.Interaction):
        if not await self._guard(interaction):
            return
        lock = self.get_action_lock()
        if lock.locked():
            return await core.safe_send_response(interaction, "⏳ 이전 요청을 처리 중입니다. 잠시 후 다시 시도해 주세요!", ephemeral=True)
        async with lock:
            await core.safe_defer(interaction)
            await return_to_genshin_gacha_view(interaction, self.parent_gacha_view, self.guild_id, self.user)

    async def _guard(self, interaction: discord.Interaction) -> bool:
        if self.user and interaction.user.id != self.user.id:
            await core.safe_send_response(interaction, "❌ 본인 파티만 편성할 수 있습니다.", ephemeral=True)
            return False
        if self.user is None:
            self.user = interaction.user
            self.guild_id = interaction.guild_id or self.guild_id
        return True

    async def _on_pick_party(self, interaction: discord.Interaction):
        if not await self._guard(interaction):
            return
        values = list((interaction.data or {}).get("values") or [])
        if not values:
            return await core.safe_send_response(interaction, "❌ 파티에 배치할 캐릭터를 선택해 주세요.", ephemeral=True)
        lock = self.get_action_lock()
        if lock.locked():
            return await core.safe_send_response(interaction, "⏳ 이전 요청을 처리 중입니다. 잠시 후 다시 시도해 주세요!", ephemeral=True)
        async with lock:
            await core.safe_defer(interaction)
            picked = values[:4]
            gid = self.guild_id or (interaction.guild_id or 0)
            uid = interaction.user.id

            def _save_picked(data: dict):
                u_data = genshin_core.ensure_genshin_user(data, gid, uid)
                u_data["party"] = picked

            await core.async_mutate_data(_save_picked)
            self._build()
            await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)

    async def _on_auto(self, interaction: discord.Interaction):
        if not await self._guard(interaction):
            return
        lock = self.get_action_lock()
        if lock.locked():
            return await core.safe_send_response(interaction, "⏳ 이전 요청을 처리 중입니다. 잠시 후 다시 시도해 주세요!", ephemeral=True)
        async with lock:
            await core.safe_defer(interaction)
            gid = self.guild_id or (interaction.guild_id or 0)
            uid = interaction.user.id

            def _save_auto(data: dict):
                u_data = genshin_core.ensure_genshin_user(data, gid, uid)
                chars = [
                    {**v, "item_key": str(v.get("item_key") or k)}
                    for k, v in core.as_dict(u_data.get("items")).items()
                    if isinstance(v, dict) and v.get("kind") == "char"
                ]
                chars.sort(key=lambda c: -genshin_core.compute_genshin_char_power(c))
                u_data["party"] = [c["item_key"] for c in chars[:4]]

            await core.async_mutate_data(_save_auto)
            self._build()
            await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)

    async def _on_clear(self, interaction: discord.Interaction):
        if not await self._guard(interaction):
            return
        lock = self.get_action_lock()
        if lock.locked():
            return await core.safe_send_response(interaction, "⏳ 이전 요청을 처리 중입니다. 잠시 후 다시 시도해 주세요!", ephemeral=True)
        async with lock:
            await core.safe_defer(interaction)
            gid = self.guild_id or (interaction.guild_id or 0)
            uid = interaction.user.id

            def _save_clear(data: dict):
                u_data = genshin_core.ensure_genshin_user(data, gid, uid)
                u_data["party"] = []

            await core.async_mutate_data(_save_clear)
            self._build()
            await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)

    def build_embed(self) -> discord.Embed:
        _, u_data = _get_genshin_cached_state(self.guild_id, self.user.id if self.user else 0)
        items = core.as_dict(u_data.get("items"))
        raw_party = u_data.get("party") if isinstance(u_data.get("party"), list) else []
        party_keys = [k for k in raw_party if isinstance(items.get(k), dict)][:4]
        party_objs = [items[k] for k in party_keys]
        analysis = genshin_core.analyze_genshin_party(party_objs)

        slot_lines = []
        for idx in range(4):
            if idx < len(party_objs):
                c = party_objs[idx]
                pwr = genshin_core.compute_genshin_char_power(c)
                slot_lines.append(
                    f"**슬롯 {idx + 1}:** {c['rarity_label']} **{c['name']}** ({c.get('element_emoji', '')}{c.get('element_name', '')} · `C{c.get('constellation', 0)}` · `Lv.{c.get('level', 1)}` · `{pwr:,}`)"
                )
            else:
                slot_lines.append(f"**슬롯 {idx + 1}:** *(비어 있음)*")

        res_lines = [f"• {r['emoji']} **{r['name']}**: {r['desc']}" for r in analysis["resonances"]]
        res_txt = "\n".join(res_lines) if res_lines else "*(동일 원소 2명 이상 또는 서로 다른 4원소 배치 시 원소 공명 발동!)*"
        owner_n = self.user.display_name if self.user else "여행자"
        return discord.Embed(
            title=f"⚔️ {owner_n}님의 원신 4인 파티 & 원소 공명",
            description=(
                f"### 🛡️ 현재 파티 멤버 ({len(party_objs)}/4)\n"
                + "\n".join(slot_lines)
                + f"\n\n### ✨ 원소 공명 ({len(analysis['resonances'])}개 발동 · 시너지 `+{analysis['bonus_pct']}%`)\n"
                + res_txt
                + f"\n\n🔥 **총 파티 전투력:** **`{analysis['total_power']:,}`**"
            ),
            color=discord.Color.from_rgb(56, 174, 248),
        )


class GenshinRankingView(core.SafeView):
    _v2_hero_cta = ("norosi:GenshinRankingView:tab_ranking",)
    _v2_overflow_mode = "none"
    _v2_collapsible_mode = "all"
    _v2_collapsible_keep_open = 1

    def __init__(self, guild_id: int = 0, mode: str = "ranking"):
        super().__init__(timeout=300)
        self.guild_id = guild_id
        self.mode = mode if mode in ("ranking", "hof", "recent") else "ranking"
        self._build()

    def _restore_from_message(self, interaction: discord.Interaction):
        msg = getattr(interaction, "message", None)
        if not msg:
            return
        mode_map = {
            "🏆 컬렉션 랭킹": "ranking",
            "🏆 통합 컬렉션 랭킹": "ranking",
            "🏆 서버 컬렉션 랭킹": "ranking",
            "🌟 명예의 전당": "hof",
            "🌟 10연 명예의 전당": "hof",
            "⚡ ★5 속보": "recent",
            "⚡ 최근 ★5 속보": "recent",
        }
        for row in getattr(msg, "components", []) or []:
            for comp in getattr(row, "children", []) or []:
                cid = str(getattr(comp, "custom_id", "") or "")
                lbl = str(getattr(comp, "label", "") or "")
                if getattr(comp, "style", None) == discord.ButtonStyle.primary:
                    if cid.startswith("norosi:GenshinRankingView:tab_"):
                        mk = cid.split("tab_", 1)[1]
                        if mk in ("ranking", "hof", "recent"):
                            self.mode = mk
                    elif lbl in mode_map:
                        self.mode = mode_map[lbl]
        self._build()

    def _build(self):
        self.clear_items()
        for lbl, m in [("🏆 컬렉션 랭킹", "ranking"), ("🌟 명예의 전당", "hof"), ("⚡ ★5 속보", "recent")]:
            b = discord.ui.Button(
                label=lbl,
                style=discord.ButtonStyle.primary if self.mode == m else discord.ButtonStyle.secondary,
                row=0,
                custom_id=f"norosi:GenshinRankingView:tab_{m}",
            )

            async def _cb(interaction: discord.Interaction, target_m=m):
                self.guild_id = self.guild_id or (interaction.guild_id or 0)
                self.mode = target_m
                self._build()
                await core.safe_edit_response(interaction, embed=self.build_embed(interaction.guild, bot=interaction.client), view=self)

            b.callback = _cb
            self.add_item(b)

        ref = discord.ui.Button(
            label="🔄 새로고침",
            style=discord.ButtonStyle.secondary,
            row=0,
            custom_id="norosi:GenshinRankingView:refresh",
        )

        async def _ref_cb(interaction: discord.Interaction):
            self.guild_id = self.guild_id or (interaction.guild_id or 0)
            await core.safe_edit_response(interaction, embed=self.build_embed(interaction.guild, bot=interaction.client), view=self)

        ref.callback = _ref_cb
        self.add_item(ref)

    def build_embed(self, guild: discord.Guild | None = None, bot: discord.Client | None = None) -> discord.Embed:
        with core._DATA_LOCK:
            data = core.get_cached_data_ro()
            g_users = copy.deepcopy(core.safe_get_dict(data, "genshin_users", core.GLOBAL_GACHA_BUCKET))
            hof = copy.deepcopy(genshin_core.get_genshin_hall_of_fame(data, self.guild_id)) if self.mode in ("hof", "recent") else None

        def _resolve_name(uid_i: int) -> str:
            mem = guild.get_member(uid_i) if guild else None
            if mem is not None:
                return mem.display_name
            usr = bot.get_user(uid_i) if bot else None
            if usr is not None:
                return usr.display_name
            return f"여행자({uid_i})"

        if self.mode == "hof" and hof is not None:
            recs = hof["top_records"]
            lines = []
            for idx, r in enumerate(recs[:10], start=1):
                if not isinstance(r, dict) or not str(r.get("uid", "")).isdigit():
                    continue
                uid_i = int(r["uid"])
                uname = _resolve_name(uid_i)
                lines.append(f"**#{idx}** **{uname}** — ★5 **`{r['r5_count']}회`** (픽업 {r['pickup_count']} · 최소 {r['min_pity']}스택)\n└ {' / '.join(r['items'][:4])}")
            desc = "\n".join(lines) if lines else "*(아직 10연 기원에서 ★5 명예의 전당 기록이 없습니다)*"
            emb = discord.Embed(title="🌟 원신 10연 기원 명예의 전당", description=desc, color=discord.Color.gold(), timestamp=datetime.datetime.now(core.KST))
            return emb

        if self.mode == "recent" and hof is not None:
            logs = hof["recent_5_logs"]
            lines = []
            for r in logs[:15]:
                if not isinstance(r, dict) or not str(r.get("uid", "")).isdigit():
                    continue
                uid_i = int(r["uid"])
                uname = _resolve_name(uid_i)
                rad = "🌈광휘 " if r.get("is_radiance") else ("🎯픽업 " if r.get("is_pickup") else "")
                lines.append(f"• **{uname}**: {rad}**★★★★★ {r['name']}** (`{r.get('pity', '?')}스택` · {r.get('banner', '')})")
            desc = "\n".join(lines) if lines else "*(최근 ★5 출현 로그가 없습니다)*"
            emb = discord.Embed(title="⚡ 원신 통합 ★5 최근 획득 속보", description=desc, color=discord.Color.from_rgb(255, 198, 84), timestamp=datetime.datetime.now(core.KST))
            return emb

        rows = []
        for uid_s, u_data in g_users.items():
            if not isinstance(u_data, dict) or not str(uid_s).isdigit():
                continue
            items = core.as_dict(u_data.get("items"))
            if not items and not u_data.get("total_pulls"):
                continue
            r5_cnt = sum(1 for v in items.values() if isinstance(v, dict) and v.get("rank") == 5)
            c6_cnt = sum(1 for v in items.values() if isinstance(v, dict) and v.get("kind") == "char" and int(v.get("constellation", 0)) >= 6)
            uniq_cnt = len(items)
            pulls = int(u_data.get("total_pulls", 0))
            rows.append((r5_cnt, c6_cnt, uniq_cnt, pulls, str(uid_s)))
        rows.sort(key=lambda x: (-x[0], -x[1], -x[2], -x[3]))
        lines = []
        for idx, (r5, c6, uq, pl, uid_s) in enumerate(rows[:15], start=1):
            uname = _resolve_name(int(uid_s))
            medal = ["🥇", "🥈", "🥉"][idx - 1] if idx <= 3 else f"**#{idx}**"
            lines.append(f"{medal} **{uname}** — ★5 `{r5}종` (완전돌파 `{c6}`) · 도감 `{uq}종` · 기원 `{pl:,}회`")
        desc = "\n".join(lines) if lines else "*(아직 원신 기원 기록이 있는 유저가 없습니다)*"
        emb = discord.Embed(title="🏆 원신 통합 컬렉션 랭킹 TOP 15", description=desc, color=discord.Color.from_rgb(68, 152, 255), timestamp=datetime.datetime.now(core.KST))
        return emb


_GENSHIN_RATE_BTN_LABELS = {
    "char1": "캐릭터 ①",
    "char2": "캐릭터 ②",
    "weapon": "무기 기원",
    "artifact": "성유물",
    "standard": "상시 기원",
}


class GenshinRateView(core.SafeView):
    _v2_collapsible_mode = "all"
    _v2_collapsible_keep_open = 1
    def __init__(self, banner_key: str = "char1"):
        super().__init__(timeout=600)
        self.banner_key = banner_key
        self._build()

    def _restore_from_message(self, interaction: discord.Interaction):
        msg = getattr(interaction, "message", None)
        if not msg:
            return
        short_to_key = {cfg["short_name"]: k for k, cfg in genshin_core.GENSHIN_BANNER_CONFIGS.items()}
        for k, v in _GENSHIN_RATE_BTN_LABELS.items():
            short_to_key[v] = k
        for row in getattr(msg, "components", []) or []:
            for comp in getattr(row, "children", []) or []:
                cid = str(getattr(comp, "custom_id", "") or "")
                lbl = str(getattr(comp, "label", "") or "")
                if getattr(comp, "style", None) == discord.ButtonStyle.primary:
                    if cid.startswith("norosi:GenshinRateView:tab_"):
                        bk = cid.split("tab_", 1)[1]
                        if bk in genshin_core.GENSHIN_BANNER_CONFIGS:
                            self.banner_key = bk
                    elif lbl in short_to_key:
                        self.banner_key = short_to_key[lbl]
        self._build()

    def _build(self):
        self.clear_items()
        for k, cfg in genshin_core.GENSHIN_BANNER_CONFIGS.items():
            b = discord.ui.Button(
                label=_GENSHIN_RATE_BTN_LABELS.get(k, cfg["short_name"]),
                style=discord.ButtonStyle.primary if self.banner_key == k else discord.ButtonStyle.secondary,
                row=0,
                custom_id=f"norosi:GenshinRateView:tab_{k}",
            )

            async def _cb(interaction: discord.Interaction, bk=k):
                self.banner_key = bk
                self._build()
                await core.safe_edit_response(interaction, embed=self.build_embed(), view=self)

            b.callback = _cb
            self.add_item(b)

    def build_embed(self) -> discord.Embed:
        data = core.get_cached_data()
        eff = genshin_core.resolve_effective_genshin_pickup(data.get("genshin_pickup"))
        cfg = genshin_core.GENSHIN_BANNER_CONFIGS.get(self.banner_key, genshin_core.GENSHIN_BANNER_CONFIGS["char1"])
        c4_txt = ", ".join(c["name"] for c in eff["char_4"]) or "-"
        w4_txt = ", ".join(w["name"] for w in eff["weapon_4"]) or "-"
        rot_win = eff.get("time_window") or "실시간"

        if self.banner_key in ("char1", "char2"):
            feat = eff["char1"] if self.banner_key == "char1" else eff["char2"]
            body = (
                f"• **시각별 로테이션:** `⏰ {rot_win}` ({eff.get('banner_name', '')})\n"
                f"• **픽업 ★★★★★ 캐릭터:** **`{feat['name'] if feat else '-'}`** ({feat['element_emoji'] if feat else ''}{feat['element_name'] if feat else '-'} · {feat['weapon_type_name'] if feat else '-'})\n"
                f"• **픽업 ★★★★ 캐릭터 (50% 확률업):** `{c4_txt}`\n"
                f"• **공식 DB 구성:** ★5/★4 캐릭터 · ★4 상시 무기 · ★3 기원 무기 13종 (10회 내 ★4 이상 1회 확정)\n"
                f"• **기본 5성 확률:** `0.6%` (`74스택`부터 매회 +6% 소프트 천장 · `90스택` 확정)\n"
                f"• **픽뚫 보정:** 50/50 실패 시 다음 ★5 확정! **별빛 포착** 시스템 자동 적용 (연속 픽뚫 방지)\n"
                f"• **공유 규칙:** 캐릭터 이벤트 기원 ①과 ②는 5성 천장·확정·별빛 포착 스택을 공유합니다."
            )
        elif self.banner_key == "weapon":
            w1, w2 = eff.get("weapon_1"), eff.get("weapon_2")
            body = (
                f"• **시각별 전용 무기 연동:** `⏰ {rot_win}`\n"
                f"• **픽업 ★★★★★ 무기 ①:** **`{w1['name'] if w1 else '-'}`** ({w1['weapon_type_name'] if w1 else '-'})\n"
                f"• **픽업 ★★★★★ 무기 ②:** **`{w2['name'] if w2 else '-'}`** ({w2['weapon_type_name'] if w2 else '-'})\n"
                f"• **픽업 ★★★★ 무기 (75% 확률업):** `{w4_txt}`\n"
                f"• **공식 DB 구성:** ★5/★4 무기 · ★4 상시 캐릭터 · ★3 기원 무기 13종 (10회 내 ★4 이상 확정)\n"
                f"• **기본 5성 확률:** `0.7%` (`63스택`부터 매회 +7% 소프트 천장 · `80스택` 확정)\n"
                f"• **신의 궤도 (`0/1 ➔ 1/1`):** 원하는 무기 미획득 시 운명 포인트 1 적립, 다음 ★5는 목표 무기 확정"
            )
        elif self.banner_key == "artifact":
            a1, a2 = eff.get("artifact_1"), eff.get("artifact_2")
            body = (
                f"• **시각별 비경 로테이션:** `⏰ {rot_win}`\n"
                f"• **픽업 ★★★★★ 성유물 세트 ①:** **`{a1['name'] if a1 else '-'}`** ({a1.get('bonus_2p', '-') if a1 else '-'})\n"
                f"• **픽업 ★★★★★ 성유물 세트 ②:** **`{a2['name'] if a2 else '-'}`** ({a2.get('bonus_2p', '-') if a2 else '-'})\n"
                f"• **공식 DB 구성:** ★★★★★ · ★★★★ · ★★★ 성유물 세트 (5부위 꽃/깃털/모래/성배/왕관 + 주옵션·부옵션 감정)\n"
                f"• **기본 5성 확률:** `2.5%` (`35스택` 소프트 · `50스택` 확정 · 픽업 세트 80% 우대)"
            )
        else:
            body = (
                "• **상시 ★★★★★ 캐릭터(8인):** 진, 다이루크, 치치, 모나, 각청, 타이나리, 데히야, 유메미즈키 미즈키\n"
                "• **상시 ★★★★★ 무기(10종):** 매의 검, 천공의 검/긍지/마루/두루마리/날개, 늑대의 말로, 화박연, 사풍 원서, 아모스의 활\n"
                "• **공식 DB 구성:** ★5/★4 상시 캐릭터 & 무기 (앰버·케이아·리사 포함) · ★3 기원 무기 13종\n"
                "• **확률:** `0.6%` (`74스택` 소프트 · `90스택` 확정 · 캐릭터/무기 50:50)"
            )
        emb = discord.Embed(
            title=f"📊 {cfg['name']} — 상세 확률표",
            description=body,
            color=discord.Color.from_rgb(*cfg["color"]),
        )
        emb.set_footer(text=core.FAN_SIMULATOR_DISCLAIMER)
        return emb


class GenshinGuildResetConfirmView(core.SafeView):
    _v2_hero_cta = ("confirm",)
    def __init__(self, guild_id: int = 0, caller: discord.User | None = None):
        super().__init__(timeout=60)
        self.guild_id = guild_id
        self.caller = caller

    @discord.ui.button(label="⚠️ 예, 통합 원신 데이터 초기화", style=discord.ButtonStyle.danger, row=0)
    async def confirm(self, interaction: discord.Interaction, button: discord.ui.Button):
        bot_ref = interaction.client
        is_owner = bool(bot_ref and hasattr(bot_ref, "is_bot_owner_user") and await bot_ref.is_bot_owner_user(interaction.user))
        if not is_owner:
            return await core.safe_send_response(
                interaction,
                "ℹ️ 원신 기원 데이터는 **모든 서버 통합**으로 관리되므로 **봇 주인**만 전체 초기화를 실행할 수 있습니다.\n"
                "(본인 기록만 삭제하려면 `/데이터삭제`를 이용해 주세요.)",
                ephemeral=True,
            )
        if self.caller and interaction.user.id != self.caller.id:
            return await core.safe_send_response(interaction, "❌ 요청한 사용자만 확정할 수 있습니다.", ephemeral=True)
        await core.safe_defer(interaction, ephemeral=True)

        def _reset_genshin_guild():
            with core._DATA_LOCK:
                data = core.load_data()
                data["genshin_users"] = {}
                data["genshin_hall_of_fame"] = {}
                core.save_data(data)

        await asyncio.to_thread(_reset_genshin_guild)
        await core.safe_edit_response(interaction, content="🧹 전 서버 통합 원신 기원 데이터가 깔끔하게 초기화되었습니다.", embed=None, view=None)

    @discord.ui.button(label="취소", style=discord.ButtonStyle.secondary, row=0)
    async def cancel(self, interaction: discord.Interaction, button: discord.ui.Button):
        if self.caller and interaction.user.id != self.caller.id:
            return await core.safe_send_response(interaction, "❌ 요청한 사용자만 취소할 수 있습니다.", ephemeral=True)
        await core.safe_edit_response(interaction, content="취소되었습니다.", embed=None, view=None)


async def _fallback_genshin_artifact_autocomplete(interaction: discord.Interaction, current: str):
    load_fn = getattr(genshin_core, "load_genshin_kr_db", None)
    if callable(load_fn):
        try:
            await asyncio.to_thread(load_fn)
        except Exception:
            pass
    artifacts = getattr(genshin_core, "GENSHIN_ARTIFACTS", []) or []
    q = (current or "").strip().lower()
    cands = [a for a in artifacts if a.get("rank") == 5 and (not q or q in str(a.get("name", "")).lower() or q in str(a.get("id", "")).lower())]
    if not cands:
        cands = [a for a in artifacts if not q or q in str(a.get("name", "")).lower() or q in str(a.get("id", "")).lower()]
    return [
        app_commands.Choice(name=f"🏺 {a.get('name', '성유물')} ({str(a.get('set_2p', '성유물 세트'))[:36]})"[:100], value=str(a.get("id", "")))
        for a in cands[:25] if a.get("id")
    ]


def _make_genshin_autocomplete(attr_name: str, fallback_fn=None):
    async def _ac(interaction: discord.Interaction, current: str):
        fn = getattr(genshin_core, attr_name, None)
        if callable(fn):
            return await fn(interaction, current)
        if callable(fallback_fn):
            return await fallback_fn(interaction, current)
        return []
    return _ac


_AC_GENSHIN_OWNED_CHAR = _make_genshin_autocomplete("genshin_owned_char_autocomplete")
_AC_GENSHIN_5STAR_CHAR = _make_genshin_autocomplete("genshin_5star_char_autocomplete")
_AC_GENSHIN_4STAR_CHAR = _make_genshin_autocomplete("genshin_4star_char_autocomplete")
_AC_GENSHIN_5STAR_WEAPON = _make_genshin_autocomplete("genshin_5star_weapon_autocomplete")
_AC_GENSHIN_ARTIFACT = _make_genshin_autocomplete("genshin_artifact_autocomplete", _fallback_genshin_artifact_autocomplete)


def _resolve_genshin_owned_char_key(u_items: dict, raw_query: str) -> Optional[str]:
    """보유 중인 원신 캐릭터 키를 정확 일치 우선, 부분 일치 폴백으로 안전 탐색"""
    q = str(raw_query or "").strip()
    if not q:
        return None
    q_low = q.lower()
    if isinstance(u_items.get(q), dict) and u_items[q].get("kind") == "char":
        return q
    for k, v in u_items.items():
        if isinstance(v, dict) and v.get("kind") == "char":
            if str(k).lower() == q_low or str(v.get("name", "")).strip().lower() == q_low:
                return k
    for k, v in u_items.items():
        if isinstance(v, dict) and v.get("kind") == "char":
            if q_low in str(v.get("name", "")).lower():
                return k
    return None


def _build_genshin_profile_embed(target: discord.abc.User, u_data: dict) -> discord.Embed:
    """원신 여행자 프로필 Embed 생성 (빈 썸네일 URL 및 누락 필드 안전 처리)"""
    items = core.as_dict(u_data.get("items"))
    chars = [v for v in items.values() if isinstance(v, dict) and v.get("kind") == "char"]
    chars.sort(key=lambda c: (-int(c.get("rank", 4) or 4), -int(c.get("constellation", 0) or 0), -int(c.get("level", 1) or 1)))
    p_key = u_data.get("profile_char")
    rep_char = (
        items.get(p_key)
        if p_key and isinstance(items.get(p_key), dict) and items[p_key].get("kind") == "char"
        else (chars[0] if chars else None)
    )

    raw_party = u_data.get("party") if isinstance(u_data.get("party"), list) else []
    party_objs = [items[k] for k in raw_party if isinstance(items.get(k), dict)][:4]
    party_ana = genshin_core.analyze_genshin_party(party_objs)
    top3 = ", ".join(f"{c.get('name', '캐릭터')}(C{c.get('constellation', 0)})" for c in chars[:3]) or "없음"
    note_str = u_data.get("profile_note") or "티바트 모험 중!"
    rep_str = (
        f"{rep_char.get('rarity_label', '★4')} **{rep_char.get('name', '캐릭터')}** (`C{rep_char.get('constellation', 0)}` · `Lv.{rep_char.get('level', 1)}`)"
        if rep_char else "미설정"
    )

    emb = discord.Embed(
        title=f"🪪 {target.display_name}님의 원신 여행자 프로필",
        description=(
            f"💬 *\"{note_str}\"*\n\n"
            f"• **대표 캐릭터:** {rep_str}\n"
            f"• **기원 통계:** 누적 `{u_data.get('total_pulls', 0):,}회` · 고유 수집 `{len(items)}종`\n"
            f"• **현재 천장:** 캐릭터 `{u_data.get('pity_char', 0)}/90` ({'확정' if u_data.get('guaranteed_char') else '반천'}) · 무기 `{u_data.get('pity_weapon', 0)}/80` · 성유물 `{u_data.get('pity_artifact', 0)}/50` · 상시 `{u_data.get('pity_standard', 0)}/90`\n"
            f"• **재화:** ✨ 스타라이트 `{u_data.get('starglitter', 0):,}` · 💠 스타더스트 `{u_data.get('stardust', 0):,}`\n"
            f"• **주력 캐릭터:** {top3}\n"
            f"• **파티 전투력:** `{party_ana['total_power']:,}` (공명 {len(party_ana['resonances'])}개)"
        ),
        color=discord.Color.from_rgb(56, 152, 236),
        timestamp=datetime.datetime.now(core.KST),
    )
    thumb_url = ""
    if rep_char:
        cand = genshin_core.get_genshin_primary_image_url(rep_char, splash=False) or ""
        if cand.startswith(("http://", "https://")):
            thumb_url = cand
    if not thumb_url:
        disp_av = getattr(target, "display_avatar", None)
        if disp_av and getattr(disp_av, "url", None):
            thumb_url = disp_av.url
    if thumb_url:
        emb.set_thumbnail(url=thumb_url)
    return emb


class GenshinProfileEditModal(core.SafeModal, title="✏️ 원신 여행자 프로필 설정"):
    _modal_intro = "원신 여행자 프로필 카드에 표시할 대표 캐릭터와 상태 문구를 꾸며 보세요."
    _modal_field_descriptions = {
        "fav_char": "대표로 강조할 캐릭터 이름 (비워두면 최고 성급 자동 표시)",
        "bio_text": "프로필 카드 하단에 표시될 한줄 소개 문구입니다.",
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

    def __init__(self, parent_view: "GenshinProfileView", cur_char_name: str = "", cur_note: str = ""):
        super().__init__()
        self.parent_view = parent_view
        if cur_char_name:
            self.fav_char.default = cur_char_name[:40]
        if cur_note:
            self.bio_text.default = cur_note[:80]

    async def on_submit(self, interaction: discord.Interaction):
        await core.safe_defer(interaction, ephemeral=True)
        guild_id = self.parent_view.guild_id or (interaction.guild_id or 0)
        fav_raw = (self.fav_char.value or "").strip()
        bio_raw = (self.bio_text.value or "").strip()

        def _save_profile() -> tuple[dict, str]:
            warn = ""
            with core._DATA_LOCK:
                data = core.load_data()
                u_data = genshin_core.ensure_genshin_user(data, guild_id, interaction.user.id)
                u_items = core.as_dict(u_data.get("items"))
                changed = False
                if fav_raw:
                    matched_k = _resolve_genshin_owned_char_key(u_items, fav_raw)
                    if matched_k:
                        u_data["profile_char"] = matched_k
                        changed = True
                    else:
                        warn = f"⚠️ 보유 중인 원신 캐릭터에서 `{fav_raw}` 항목을 찾지 못해 대표 캐릭터는 유지되었습니다."
                elif u_data.get("profile_char"):
                    u_data["profile_char"] = ""
                    changed = True
                if bio_raw:
                    u_data["profile_note"] = bio_raw[:80]
                    changed = True
                elif u_data.get("profile_note"):
                    u_data["profile_note"] = ""
                    changed = True
                if changed:
                    core.save_data(data)
                return u_data, warn

        u_data, warn = await asyncio.to_thread(_save_profile)
        self.parent_view.target_user = interaction.user
        emb = _build_genshin_profile_embed(interaction.user, u_data)
        if interaction.message is not None:
            try:
                await core.edit_v2(interaction.message, embed=emb, view=self.parent_view)
            except Exception:
                pass
        msg = "✅ 원신 여행자 프로필이 업데이트되었습니다!"
        if warn:
            msg = f"{msg}\n{warn}"
        await interaction.followup.send(msg, ephemeral=True)


class GenshinProfileView(core.SafeView):
    _v2_overflow_menus = (
        {
            'row': 1,
            'groups': (
                ('🔗 원신 바로가기', ('inv', 'party', 'png_card', 'refresh')),
            ),
        },
    )
    _v2_overflow_descriptions = {
        'inv': '원신 보유 보관함을 엽니다.',
        'party': '원신 파티 편성을 관리합니다.',
        'png_card': '통합 프로필 명함 카드를 생성합니다.',
        'refresh': '원신 프로필을 새로고침합니다.',
    }
    _v2_collapsible_mode = "all"
    _v2_collapsible_keep_open = 1
    _v2_hero_cta = ("edit_btn",)
    """원신 여행자 프로필 인터랙티브 뷰 (멤버 전환 + 대표캐/상태문구 편집 + 보관함/파티 바로가기)"""

    def __init__(self, guild_id: int = 0, target_user: Optional[discord.abc.User] = None):
        super().__init__(timeout=600)
        self.guild_id = int(guild_id or 0)
        self.target_user = target_user

    def _restore_from_message(self, interaction: discord.Interaction):
        if not self.guild_id and interaction.guild_id:
            self.guild_id = int(interaction.guild_id)
        msg = getattr(interaction, "message", None)
        title = str(msg.embeds[0].title or "") if (msg and getattr(msg, "embeds", None)) else ""
        m_name = re.match(r"^(?:🪪|🌠)?\s*(.+?)님의\s+원신", title)
        if m_name and interaction.guild:
            cand_name = m_name.group(1).strip()
            member = discord.utils.find(
                lambda mb: mb.display_name == cand_name or mb.name == cand_name,
                getattr(interaction.guild, "members", []) or [],
            )
            if member is not None:
                self.target_user = member
        if self.target_user is None:
            self.target_user = interaction.user

    async def _render_for(self, interaction: discord.Interaction, target: discord.abc.User):
        gid = self.guild_id or (interaction.guild_id or 0)
        self.guild_id = int(gid)
        self.target_user = target
        _, u_data = await asyncio.to_thread(_get_genshin_cached_state, self.guild_id, target.id)
        emb = _build_genshin_profile_embed(target, u_data)
        await core.safe_edit_response(interaction, embed=emb, view=self)

    @discord.ui.select(
        cls=discord.ui.UserSelect,
        placeholder="👤 다른 서버 멤버의 원신 여행자 프로필로 전환...",
        min_values=1,
        max_values=1,
        row=0,
        custom_id="norosi:GenshinProfileView:switch_member",
    )
    async def switch_member_select(self, interaction: discord.Interaction, select: discord.ui.UserSelect):
        lock = self.get_action_lock()
        if lock.locked():
            return await core.safe_send_response(interaction, "⏳ 이전 요청을 처리 중입니다. 잠시 후 다시 시도해 주세요!", ephemeral=True)
        try:
            if not select.values:
                await core.safe_send_response(interaction, "❌ 조회할 멤버를 선택해 주세요.", ephemeral=True)
                return
            async with lock:
                picked = select.values[0]
                if isinstance(picked, (str, int)):
                    uid = int(picked) if str(picked).isdigit() else 0
                    picked = (interaction.guild.get_member(uid) if interaction.guild and uid else None) or (
                        interaction.client.get_user(uid) if uid else None
                    ) or interaction.user
                elif interaction.guild and not isinstance(picked, discord.Member):
                    picked = interaction.guild.get_member(picked.id) or picked
                is_bystander = bool(self.target_user and interaction.user.id != self.target_user.id)
                if is_bystander:
                    await core.safe_defer(interaction, ephemeral=True)
                    gid = self.guild_id or (interaction.guild_id or 0)
                    _, u_data = await asyncio.to_thread(_get_genshin_cached_state, gid, picked.id)
                    emb = _build_genshin_profile_embed(picked, u_data)
                    await core.send_v2(interaction.followup, embed=emb, view=GenshinProfileView(gid, picked), ephemeral=True)
                    return
                await core.safe_defer(interaction)
                await self._render_for(interaction, picked)
        except Exception as e:
            await core.safe_send_response(interaction, core.format_user_error(e, action="원신 프로필 전환"), ephemeral=True)

    @discord.ui.button(label="✏️ 프로필편집", style=discord.ButtonStyle.primary, row=1, custom_id="norosi:GenshinProfileView:edit")
    async def edit_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        try:
            if self.target_user and interaction.user.id != self.target_user.id:
                await core.safe_send_response(interaction, "❌ 본인 프로필 카드에서만 편집할 수 있습니다.", ephemeral=True)
                return
            gid = self.guild_id or (interaction.guild_id or 0)
            _, u_data = _get_genshin_cached_state(gid, interaction.user.id)
            u_items = core.as_dict(u_data.get("items"))
            p_key = u_data.get("profile_char")
            cur_char = str(u_items.get(p_key, {}).get("name", "")) if p_key and isinstance(u_items.get(p_key), dict) else ""
            cur_note = str(u_data.get("profile_note") or "")
            await core.safe_send_modal(interaction, GenshinProfileEditModal(self, cur_char_name=cur_char, cur_note=cur_note))
        except Exception as e:
            await core.safe_send_response(interaction, core.format_user_error(e, action="프로필 편집 창"), ephemeral=True)

    @discord.ui.button(label="🎒 보관함", style=discord.ButtonStyle.secondary, row=1, custom_id="norosi:GenshinProfileView:inv")
    async def inv_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        try:
            gi_cog = interaction.client.get_cog("GenshinCog")
            if gi_cog and hasattr(gi_cog, "inventory_cmd"):
                await gi_cog.inventory_cmd.callback(gi_cog, interaction, 필터="all")
            else:
                await core.safe_send_response(interaction, "❌ 원신 모듈을 찾을 수 없습니다.", ephemeral=True)
        except Exception as e:
            await core.safe_send_response(interaction, core.format_user_error(e, action="원신 보관함 조회"), ephemeral=True)

    @discord.ui.button(label="⚔️ 파티편성", style=discord.ButtonStyle.secondary, row=1, custom_id="norosi:GenshinProfileView:party")
    async def party_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        try:
            gi_cog = interaction.client.get_cog("GenshinCog")
            if gi_cog and hasattr(gi_cog, "party_cmd"):
                await gi_cog.party_cmd.callback(gi_cog, interaction)
            else:
                await core.safe_send_response(interaction, "❌ 원신 모듈을 찾을 수 없습니다.", ephemeral=True)
        except Exception as e:
            await core.safe_send_response(interaction, core.format_user_error(e, action="원신 파티 편성"), ephemeral=True)

    @discord.ui.button(label="🪪 통합 명함", style=discord.ButtonStyle.success, row=2, custom_id="norosi:GenshinProfileView:png_card")
    async def png_card_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        lock = self.get_action_lock()
        if lock.locked():
            return await core.safe_send_response(interaction, "⏳ 이전 요청을 처리 중입니다. 잠시 후 다시 시도해 주세요!", ephemeral=True)
        try:
            async with lock:
                await core.safe_defer(interaction)
                from cogs import economy
                target = self.target_user or interaction.user
                gid = self.guild_id or (interaction.guild_id or 0)
                await economy._send_profile_card(interaction.followup.send, target, gid)
        except Exception as e:
            await core.safe_send_response(interaction, core.format_user_error(e, action="통합 프로필 카드 조회"), ephemeral=True)

    @discord.ui.button(label="🔄 새로고침", style=discord.ButtonStyle.secondary, row=2, custom_id="norosi:GenshinProfileView:refresh")
    async def refresh_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
        lock = self.get_action_lock()
        if lock.locked():
            return await core.safe_send_response(interaction, "⏳ 이전 요청을 처리 중입니다. 잠시 후 다시 시도해 주세요!", ephemeral=True)
        try:
            async with lock:
                await core.safe_defer(interaction)
                await self._render_for(interaction, self.target_user or interaction.user)
        except Exception as e:
            await core.safe_send_response(interaction, core.format_user_error(e, action="원신 프로필 새로고침"), ephemeral=True)


# ==========================================
# /원신 GroupCog (11 Subcommands + Prefix Shortcuts)
# ==========================================
class GenshinCog(commands.GroupCog, group_name="원신", group_description="🌠 원신 (Genshin Impact) 기원 · 성유물 감정 · 도감 · 페이몬 상점 · 파티 공명"):
    def __init__(self, bot: commands.Bot):
        super().__init__()
        self.bot = bot

    async def _handle_wish(
        self,
        interaction: discord.Interaction,
        banner_key: str = "char1",
        count: int = 10,
        practice_mode: bool = False,
        skip_animation: bool = False,
    ):
        if not practice_mode:
            ok, rem = core.check_and_update_gacha_cooldown(interaction.user.id, skip_anim=skip_animation)
            if not ok:
                return await core.safe_send_response(
                    interaction,
                    f"⏳ 가챠 쿨타임 중입니다! **`{rem:.1f}초`** 후 다시 기원해 주세요. ({'스킵 5.0초' if skip_animation else '기본 3.5초'})",
                    ephemeral=True,
                )
        await core.safe_defer(interaction)
        res = await asyncio.to_thread(genshin_core.execute_genshin_pull, interaction.guild_id or 0, interaction.user.id, banner_key, count, practice_mode)
        v = GenshinPullAgainView(interaction.user, banner_key=banner_key, skip_anim=skip_animation, practice=practice_mode, last_count=count)
        await send_genshin_pull_result(interaction, res, view=v, skip_anim=skip_animation)

    @app_commands.command(name="기원", description="🌠 원신 기원 (캐릭터·무기·성유물·상시 · 시각별 로테이션 · 3.5초 연출)")
    @app_commands.describe(
        배너="기원을 진행할 배너 종류를 선택하세요 (캐릭터/무기/성유물/상시)",
        횟수="10회 또는 1회 기원",
        연습모드="True 선택 시 쿨타임 없이 가상 뽑기만 테스트합니다 (보관함/천장 미저장)",
        연출스킵="True 선택 시 3.5초 연출을 건너뛰고 바로 결과판을 출력합니다 (쿨타임 5.0초)",
    )
    @app_commands.choices(
        배너=[
            app_commands.Choice(name="🌠 캐릭터 이벤트 기원 ①", value="char1"),
            app_commands.Choice(name="🌙 캐릭터 이벤트 기원 ②", value="char2"),
            app_commands.Choice(name="⚔️ 신의 주조 (무기 기원)", value="weapon"),
            app_commands.Choice(name="🏺 비경 성유물 축복 (성유물 감정)", value="artifact"),
            app_commands.Choice(name="🌌 세상 여행 (상시 기원)", value="standard"),
        ],
        횟수=[
            app_commands.Choice(name="10회 기원", value=10),
            app_commands.Choice(name="1회 기원", value=1),
        ],
    )
    async def wish_cmd(
        self,
        interaction: discord.Interaction,
        배너: str = "char1",
        횟수: int = 10,
        연습모드: bool = False,
        연출스킵: bool = False,
    ):
        await self._handle_wish(interaction, banner_key=배너, count=횟수, practice_mode=연습모드, skip_animation=연출스킵)

    @app_commands.command(name="운명의궤도", description="🧭 신의 주조(무기 이벤트 기원) 신의 궤도 목표 무기를 선택/해제합니다")
    async def fate_path_cmd(self, interaction: discord.Interaction):
        v = GenshinFatePathView(interaction.guild_id or 0, interaction.user)
        await core.safe_send_response(interaction, embed=v.build_embed(), view=v, ephemeral=True)

    @app_commands.command(name="확률", description="📊 현재 원신 시각별 픽업 정보와 캐릭터·무기·성유물 천장 확률표를 확인합니다")
    @app_commands.describe(배너="확률표를 확인할 원신 기원 배너")
    @app_commands.choices(배너=[
        app_commands.Choice(name="🌠 캐릭터 기원 ①", value="char1"),
        app_commands.Choice(name="🌙 캐릭터 기원 ②", value="char2"),
        app_commands.Choice(name="⚔️ 신의 주조 (무기)", value="weapon"),
        app_commands.Choice(name="🏺 비경 성유물 축복", value="artifact"),
        app_commands.Choice(name="🌌 세상 여행 (상시)", value="standard"),
    ])
    async def rate_cmd(self, interaction: discord.Interaction, 배너: str = "char1"):
        v = GenshinRateView(배너)
        await core.safe_send_response(interaction, embed=v.build_embed(), view=v)

    @app_commands.command(name="보관함", description="🎒 보유 중인 원신 캐릭터(운명의 자리) · 무기(재련) · 성유물(+20) · 잠금 관리")
    @app_commands.describe(필터="표시할 보유 항목 분류")
    @app_commands.choices(필터=[
        app_commands.Choice(name="전체", value="all"),
        app_commands.Choice(name="캐릭터만", value="char"),
        app_commands.Choice(name="무기만", value="weapon"),
        app_commands.Choice(name="성유물만", value="artifact"),
        app_commands.Choice(name="★5만", value="r5"),
        app_commands.Choice(name="★4만", value="r4"),
        app_commands.Choice(name="★3이하", value="r3"),
        app_commands.Choice(name="잠금🔒만", value="locked"),
    ])
    async def inventory_cmd(self, interaction: discord.Interaction, 필터: str = "all"):
        v = GenshinInventoryView(interaction.guild_id or 0, interaction.user, filter_mode=필터)
        await core.safe_send_response(interaction, embed=v.build_embed(), view=v)

    @app_commands.command(name="도감", description="📖 원신 전체 캐릭터·무기·성유물 실시간 DB 도감과 수집 달성률을 확인합니다")
    @app_commands.describe(탭="처음 표시할 도감 탭 (보유/미보유/전체)")
    @app_commands.choices(탭=[
        app_commands.Choice(name="보유 목록", value="owned"),
        app_commands.Choice(name="미보유", value="unowned"),
        app_commands.Choice(name="전체 도감", value="all"),
    ])
    async def pokedex_cmd(self, interaction: discord.Interaction, 탭: str = "owned"):
        v = GenshinPokedexView(interaction.guild_id or 0, interaction.user, tab=탭)
        await core.safe_send_response(interaction, embed=v.build_embed(), view=v)

    @app_commands.command(name="상점", description="🧚 페이몬의 상점 (스타라이트 월간 4성 캐릭터·흑암/왕실 무기 & 인연 · 영웅의 경험)")
    async def shop_cmd(self, interaction: discord.Interaction):
        v = GenshinShopView(interaction.guild_id or 0, interaction.user)
        await core.safe_send_response(interaction, embed=v.build_embed(), view=v)

    @app_commands.command(name="파티편성", description="⚔️ 보유 원신 캐릭터 4명으로 파티를 편성하고 원소 공명 & 전투력을 계산합니다")
    @app_commands.describe(
        슬롯1="1번 파티원 캐릭터 (자동완성 지원)",
        슬롯2="2번 파티원 캐릭터 (자동완성 지원)",
        슬롯3="3번 파티원 캐릭터 (자동완성 지원)",
        슬롯4="4번 파티원 캐릭터 (자동완성 지원)",
    )
    @app_commands.autocomplete(
        슬롯1=_AC_GENSHIN_OWNED_CHAR,
        슬롯2=_AC_GENSHIN_OWNED_CHAR,
        슬롯3=_AC_GENSHIN_OWNED_CHAR,
        슬롯4=_AC_GENSHIN_OWNED_CHAR,
    )
    async def party_cmd(
        self,
        interaction: discord.Interaction,
        슬롯1: Optional[str] = None,
        슬롯2: Optional[str] = None,
        슬롯3: Optional[str] = None,
        슬롯4: Optional[str] = None,
    ):
        chosen = [s for s in (슬롯1, 슬롯2, 슬롯3, 슬롯4) if s]
        if chosen:
            dedup = []
            for k in chosen:
                if k not in dedup:
                    dedup.append(k)
            gid = interaction.guild_id or 0
            uid = interaction.user.id

            def _save_party(data: dict):
                u_data = genshin_core.ensure_genshin_user(data, gid, uid)
                u_items = core.as_dict(u_data.get("items"))
                valid = [k for k in dedup if isinstance(u_items.get(k), dict) and u_items[k].get("kind") == "char"][:4]
                u_data["party"] = valid

            await core.async_mutate_data(_save_party)
        v = GenshinPartyView(interaction.guild_id or 0, interaction.user)
        await core.safe_send_response(interaction, embed=v.build_embed(), view=v)

    @app_commands.command(name="프로필", description="🪪 나 또는 다른 여행자의 원신 쇼케이스 카드(천장 · 대표캐릭터 · 파티)를 봅니다")
    @app_commands.describe(
        대상="조회할 멤버 (비우면 본인 프로필)",
        대표캐릭터="본인 카드에 표시할 대표 보유 캐릭터",
        상태문구="본인 프로필 카드 하단 상태 문구",
    )
    @app_commands.autocomplete(대표캐릭터=_AC_GENSHIN_OWNED_CHAR)
    async def profile_cmd(
        self,
        interaction: discord.Interaction,
        대상: Optional[discord.Member] = None,
        대표캐릭터: Optional[str] = None,
        상태문구: Optional[str] = None,
    ):
        target = 대상 or interaction.user
        if (대표캐릭터 or 상태문구 is not None) and target.id != interaction.user.id:
            return await core.safe_send_response(interaction, "❌ 대표 캐릭터와 상태 문구는 본인 프로필에서만 수정 가능합니다.", ephemeral=True)

        await core.safe_defer(interaction)
        guild_id = interaction.guild_id or 0
        warn_note = ""

        def _update_and_load() -> tuple[dict, str]:
            note_warn = ""
            with core._DATA_LOCK:
                data = core.load_data()
                u_data = genshin_core.ensure_genshin_user(data, guild_id, target.id)
                if target.id == interaction.user.id and (대표캐릭터 or 상태문구 is not None):
                    changed = False
                    u_items = core.as_dict(u_data.get("items"))
                    if 대표캐릭터:
                        matched_k = _resolve_genshin_owned_char_key(u_items, 대표캐릭터)
                        if matched_k:
                            u_data["profile_char"] = matched_k
                            changed = True
                        else:
                            note_warn = f"⚠️ 보유 중인 원신 캐릭터에서 `{대표캐릭터}` 항목을 찾지 못해 대표 캐릭터는 유지되었습니다."
                    if 상태문구 is not None:
                        u_data["profile_note"] = 상태문구.strip()[:80]
                        changed = True
                    if changed:
                        core.save_data(data)
                return u_data, note_warn

        u_data, warn_note = await asyncio.to_thread(_update_and_load)
        emb = _build_genshin_profile_embed(target, u_data)
        view = GenshinProfileView(guild_id, target)
        await core.send_v2(interaction.followup, embed=emb, view=view)
        if warn_note:
            await interaction.followup.send(warn_note, ephemeral=True)

    @app_commands.command(name="랭킹", description="🏆 전 서버 통합 원신 수집 랭킹 · 10연 명예의 전당 · 최근 ★5 속보를 확인합니다")
    async def ranking_cmd(self, interaction: discord.Interaction):
        v = GenshinRankingView(interaction.guild_id or 0, mode="ranking")
        await core.safe_send_response(interaction, embed=v.build_embed(interaction.guild), view=v)

    @app_commands.command(name="픽업설정", description="🔒 [봇 주인 전용] 원신 기원 픽업(5성/4성/무기/성유물/시각 로테이션)을 변경합니다")
    @app_commands.choices(프리셋=[
        app_commands.Choice(name="⏰ KST 시각 연동 2시간 자동 로테이션 (권장)", value="time_rotation"),
        app_commands.Choice(name="🌟 최신 캐릭터 (로엔 / 린네아)", value="latest"),
        app_commands.Choice(name="❄️ 스네즈나야 (콜롬비나 / 스커크)", value="snezhnaya_star"),
        app_commands.Choice(name="🌙 노드크라이 (바르카 / 플린스)", value="nodkrai_moon"),
        app_commands.Choice(name="💧 폰타인 (푸리나 / 느비예트)", value="fontaine_archon"),
        app_commands.Choice(name="🔥 나타 (마비카 / 시틀라리)", value="natlan_archon"),
        app_commands.Choice(name="⚡ 이나즈마 (라이덴 쇼군 / 아를레키노)", value="inazuma_thunder"),
        app_commands.Choice(name="🌿 수메르 (나히다 / 방랑자)", value="sumeru_dendro"),
        app_commands.Choice(name="🧹 기본값 초기화", value="reset"),
    ])
    @app_commands.describe(
        프리셋="빠르게 적용할 테마 픽업 프리셋",
        캐릭터1="픽업 5성 캐릭터 ①",
        캐릭터2="픽업 5성 캐릭터 ②",
        사성1="픽업 4성 캐릭터 ①",
        사성2="픽업 4성 캐릭터 ②",
        사성3="픽업 4성 캐릭터 ③",
        무기1="픽업 5성 무기 ①",
        무기2="픽업 5성 무기 ②",
        성유물1="픽업 성유물 세트 ①",
        성유물2="픽업 성유물 세트 ②",
        배너이름="커스텀 배너 표시 이름",
    )
    @app_commands.autocomplete(
        캐릭터1=_AC_GENSHIN_5STAR_CHAR,
        캐릭터2=_AC_GENSHIN_5STAR_CHAR,
        사성1=_AC_GENSHIN_4STAR_CHAR,
        사성2=_AC_GENSHIN_4STAR_CHAR,
        사성3=_AC_GENSHIN_4STAR_CHAR,
        무기1=_AC_GENSHIN_5STAR_WEAPON,
        무기2=_AC_GENSHIN_5STAR_WEAPON,
        성유물1=_AC_GENSHIN_ARTIFACT,
        성유물2=_AC_GENSHIN_ARTIFACT,
    )
    async def setup_pickup_cmd(
        self,
        interaction: discord.Interaction,
        프리셋: Optional[str] = None,
        캐릭터1: Optional[str] = None,
        캐릭터2: Optional[str] = None,
        사성1: Optional[str] = None,
        사성2: Optional[str] = None,
        사성3: Optional[str] = None,
        무기1: Optional[str] = None,
        무기2: Optional[str] = None,
        성유물1: Optional[str] = None,
        성유물2: Optional[str] = None,
        배너이름: Optional[str] = None,
    ):
        if not await self.bot.is_bot_owner_user(interaction.user):
            return await core.safe_send_response(
                interaction,
                "⛔ **권한 부족:** 원신 픽업 설정은 **봇 주인 전용** 기능입니다.",
                ephemeral=True,
            )

        await core.safe_defer(interaction, ephemeral=True)
        if 프리셋 and not any([캐릭터1, 캐릭터2, 사성1, 사성2, 사성3, 무기1, 무기2, 성유물1, 성유물2, 배너이름]):
            ok, msg, eff = await asyncio.to_thread(genshin_core.apply_genshin_pickup_preset, 프리셋)
        else:
            chars, weapons = genshin_core.load_genshin_kr_db()
            by_c = {c["id"]: c for c in chars}
            by_w = {w["id"]: w for w in weapons}
            by_a = {a["id"]: a for a in genshin_core.GENSHIN_ARTIFACTS}
            def _save_genshin_pickup(data: dict) -> dict:
                cfg = dict(core.as_dict(data.get("genshin_pickup")))
                if 프리셋 and 프리셋 not in ("reset", "time_rotation"):
                    pr = genshin_core.GENSHIN_BANNER_PRESETS.get(프리셋, {})
                    cfg.update({k: pr[k] for k in ("char1", "char2", "char_4_ids", "weapon_1", "weapon_2", "artifact_1", "artifact_2", "banner_name") if k in pr})
                if 캐릭터1 and 캐릭터1 in by_c:
                    cfg["char1"] = 캐릭터1
                if 캐릭터2 and 캐릭터2 in by_c:
                    cfg["char2"] = 캐릭터2
                custom_4s = [x for x in (사성1, 사성2, 사성3) if x and x in by_c]
                if custom_4s:
                    cfg["char_4_ids"] = custom_4s
                if 무기1 and 무기1 in by_w:
                    cfg["weapon_1"] = 무기1
                if 무기2 and 무기2 in by_w:
                    cfg["weapon_2"] = 무기2
                if 성유물1 and 성유물1 in by_a:
                    cfg["artifact_1"] = 성유물1
                if 성유물2 and 성유물2 in by_a:
                    cfg["artifact_2"] = 성유물2
                if 배너이름:
                    cfg["banner_name"] = 배너이름.strip()[:60]
                cfg["updated_at"] = datetime.datetime.now(core.KST).isoformat()
                data["genshin_pickup"] = cfg
                return cfg

            cfg = await core.async_mutate_data(_save_genshin_pickup)
            eff = genshin_core.resolve_effective_genshin_pickup(cfg)
            msg = "✅ **원신 커스텀 픽업 설정이 적용되었습니다!**"

        emb = discord.Embed(
            title="🎯 원신 이벤트 기원 픽업 적용 완료",
            description=(
                f"{msg}\n\n"
                f"• **캐릭터 ① / ②:** `★★★★★ {eff['char1']['name'] if eff.get('char1') else '-'}` / `★★★★★ {eff['char2']['name'] if eff.get('char2') else '-'}`\n"
                f"• **픽업 ★★★★:** {', '.join(c['name'] for c in eff['char_4'])}\n"
                f"• **무기 ① / ②:** `{eff['weapon_1']['name'] if eff.get('weapon_1') else '-'}` / `{eff['weapon_2']['name'] if eff.get('weapon_2') else '-'}`\n"
                f"• **성유물 ① / ②:** `{eff['artifact_1']['name'] if eff.get('artifact_1') else '-'}` / `{eff['artifact_2']['name'] if eff.get('artifact_2') else '-'}`"
            ),
            color=discord.Color.gold(),
        )
        await core.send_v2(interaction.followup, embed=emb, ephemeral=True)

    @app_commands.command(name="서버초기화", description="🧹 [봇 주인 전용] 전 서버 통합 원신 기원/보관함 데이터를 초기화합니다")
    async def reset_guild_cmd(self, interaction: discord.Interaction):
        is_owner = await self.bot.is_bot_owner_user(interaction.user)
        if not is_owner:
            return await core.safe_send_response(
                interaction,
                "ℹ️ 원신 기원 데이터는 **모든 서버 통합**으로 관리되므로 **봇 주인**만 전체 초기화를 실행할 수 있습니다.\n"
                "(본인 기록만 삭제하려면 `/데이터삭제`를 이용해 주세요.)",
                ephemeral=True,
            )
        v = GenshinGuildResetConfirmView(interaction.guild_id or 0, interaction.user)
        await core.safe_send_response(
            interaction,
            "⚠️ 정말로 **전 서버 통합 원신 기원 데이터**를 초기화하시겠습니까? (복구 불가)",
            view=v,
            ephemeral=True,
        )

async def setup(bot: commands.Bot):
    await bot.add_cog(GenshinCog(bot))
