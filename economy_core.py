"""
economy_core.py - 통합 경제 & 커스터마이징 엔진
1. 칭호(Titles) 상점 & 업적 기반 배지(Badges) 자동 해금/평가
2. 크리스탈 송금 & 세금(5%, 일일 상한 5,000💎) 원자적 처리
3. 주간 무료 행운 추첨(1~20 중 4개 추첨, 무료 참여, 자동 정산/지급)
4. 4대 게임 통합 고화질 프로필 카드 PNG 생성기 (프로세카·원신·스타레일·낚시/생활)
5. 서버/전역 통합 자산 랭킹 집계
"""

from __future__ import annotations

import copy
import datetime
import io
import random
import threading
import uuid
from typing import Any, Dict, List, Optional, Tuple

try:
    import aiohttp
except Exception:
    aiohttp = None

import core
import fishing_core
import genshin_core
import hsr_core
import life_core

try:
    from PIL import Image, ImageDraw
except Exception:
    Image = None
    ImageDraw = None


def _safe_int(val: Any, default: int = 0) -> int:
    try:
        if val is None or isinstance(val, bool):
            return default
        return int(val)
    except (TypeError, ValueError):
        return default


def _safe_float(val: Any, default: float = 0.0) -> float:
    try:
        if val is None or isinstance(val, bool):
            return float(default)
        return float(val)
    except (TypeError, ValueError):
        return default


# ==========================================
# 1. 칭호(Titles) & 배지(Badges) 카탈로그
# ==========================================
TITLES: Dict[str, Dict[str, Any]] = {
    "newbie": {
        "id": "newbie",
        "name": "새싹 여행자",
        "tag": "[새싹 여행자]",
        "emoji": "🌱",
        "price": 0,
        "unlock_hint": "기본 지급 칭호",
        "rgb": (110, 231, 183),
    },
    "collector_sekai": {
        "id": "collector_sekai",
        "name": "세카이 연주자",
        "tag": "[세카이 연주자]",
        "emoji": "🎶",
        "price": 400,
        "unlock_hint": "프로세카 카드 15종 수집 또는 400💎 구매",
        "rgb": (56, 189, 248),
    },
    "traveler_teyvat": {
        "id": "traveler_teyvat",
        "name": "티바트의 별",
        "tag": "[티바트의 별]",
        "emoji": "🌠",
        "price": 500,
        "unlock_hint": "원신 기원 40회 이상 또는 500💎 구매",
        "rgb": (250, 204, 21),
    },
    "trailblazer": {
        "id": "trailblazer",
        "name": "은하열차 개척자",
        "tag": "[은하열차 개척자]",
        "emoji": "🚄",
        "price": 500,
        "unlock_hint": "스타레일 워프 40회 이상 또는 500💎 구매",
        "rgb": (167, 139, 250),
    },
    "fisher_king": {
        "id": "fisher_king",
        "name": "대해의 낚시왕",
        "tag": "[대해의 낚시왕]",
        "emoji": "🎣",
        "price": 600,
        "unlock_hint": "낚시 Lv.5 또는 도감 20종 달성 또는 600💎 구매",
        "rgb": (34, 211, 238),
    },
    "farmer_master": {
        "id": "farmer_master",
        "name": "만능 자급자족 달인",
        "tag": "[자급자족 달인]",
        "emoji": "🌾",
        "price": 450,
        "unlock_hint": "생활 농장 Lv.3 또는 펫 Lv.4 달성 또는 450💎 구매",
        "rgb": (132, 204, 22),
    },
    "attendance_guard": {
        "id": "attendance_guard",
        "name": "성실한 개근왕",
        "tag": "[성실한 개근왕]",
        "emoji": "📅",
        "price": 500,
        "unlock_hint": "누적 출석 14일 달성 또는 500💎 구매",
        "rgb": (45, 212, 191),
    },
    "jackpot_dreamer": {
        "id": "jackpot_dreamer",
        "name": "행운의 주인공",
        "tag": "[행운의 주인공]",
        "emoji": "🎟️",
        "price": 800,
        "unlock_hint": "주간 무료 행운 추첨 상위 당첨 또는 800💎 구매",
        "rgb": (251, 146, 60),
    },
    "wealth_tycoon": {
        "id": "wealth_tycoon",
        "name": "노로시의 거부",
        "tag": "[노로시의 거부]",
        "emoji": "💎",
        "price": 1500,
        "unlock_hint": "보유 크리스탈 10,000💎 이상 또는 1,500💎 구매",
        "rgb": (244, 114, 182),
    },
    "nightcord_vip": {
        "id": "nightcord_vip",
        "name": "밤 25시의 별빛",
        "tag": "[밤 25시의 별빛]",
        "emoji": "🌙",
        "price": 2500,
        "unlock_hint": "상점 전용 프리미엄 칭호 (2,500💎)",
        "rgb": (192, 132, 252),
    },
    "supporter": {
        "id": "supporter",
        "name": "봉화 후원자",
        "tag": "[봉화 후원자]",
        "emoji": "💖",
        "price": 0,
        "supporter_only": True,
        "unlock_hint": "팀 봉화(norosi) 자발적 후원 감사 전용 치장 칭호 (재화·확률 혜택 없음)",
        "rgb": (244, 114, 182),
    },
    "supporter_gold": {
        "id": "supporter_gold",
        "name": "봉화 로얄 서포터",
        "tag": "[봉화 로얄 서포터]",
        "emoji": "💝",
        "price": 0,
        "supporter_only": True,
        "unlock_hint": "팀 봉화(norosi) 로얄 후원자 전용 치장 칭호 (재화·확률 혜택 없음)",
        "rgb": (251, 191, 36),
    },
    "supporter_star": {
        "id": "supporter_star",
        "name": "세카이 명예 후원자",
        "tag": "[세카이 명예 후원자]",
        "emoji": "🌟",
        "price": 0,
        "supporter_only": True,
        "unlock_hint": "팀 봉화(norosi) 명예 후원자 전용 치장 칭호 (재화·확률 혜택 없음)",
        "rgb": (236, 72, 153),
    },
    # 낚시 도감 완성 마일스톤 전용 해금 칭호 (구매 불가 · 도감 달성 수령 시 자동 해금)
    "fishing_ms_all_10": {"id": "fishing_ms_all_10", "name": "강태공 입문자", "tag": "[강태공 입문자]", "emoji": "🎣", "price": 0, "unlock_only": True, "unlock_hint": "낚시 전체 도감 10종 수집 달성 시 해금", "rgb": (56, 189, 248)},
    "fishing_ms_all_30": {"id": "fishing_ms_all_30", "name": "어종 탐험가", "tag": "[어종 탐험가]", "emoji": "🐟", "price": 0, "unlock_only": True, "unlock_hint": "낚시 전체 도감 30종 수집 달성 시 해금", "rgb": (34, 211, 238)},
    "fishing_ms_all_75": {"id": "fishing_ms_all_75", "name": "수역 정복자", "tag": "[수역 정복자]", "emoji": "🌊", "price": 0, "unlock_only": True, "unlock_hint": "낚시 전체 도감 75종 수집 달성 시 해금", "rgb": (14, 165, 233)},
    "fishing_ms_all_150": {"id": "fishing_ms_all_150", "name": "전설의 박물학자", "tag": "[전설의 박물학자]", "emoji": "👑", "price": 0, "unlock_only": True, "unlock_hint": "낚시 전체 도감 150종 수집 달성 시 해금", "rgb": (250, 204, 21)},
    "fishing_ms_all_300": {"id": "fishing_ms_all_300", "name": "심해의 마스터", "tag": "[심해의 마스터]", "emoji": "🌟", "price": 0, "unlock_only": True, "unlock_hint": "낚시 전체 도감 300종 수집 달성 시 해금", "rgb": (168, 85, 247)},
    "fishing_ms_lake_15": {"id": "fishing_ms_lake_15", "name": "호수의 지배자", "tag": "[호수의 지배자]", "emoji": "🏞️", "price": 0, "unlock_only": True, "unlock_hint": "낚시 호수 도감 15종 수집 달성 시 해금", "rgb": (52, 211, 153)},
    "fishing_ms_lake_50": {"id": "fishing_ms_lake_50", "name": "에메랄드 호수왕", "tag": "[에메랄드 호수왕]", "emoji": "💎", "price": 0, "unlock_only": True, "unlock_hint": "낚시 호수 도감 50종 수집 달성 시 해금", "rgb": (16, 185, 129)},
    "fishing_ms_river_15": {"id": "fishing_ms_river_15", "name": "급류의 사냥꾼", "tag": "[급류의 사냥꾼]", "emoji": "🌊", "price": 0, "unlock_only": True, "unlock_hint": "낚시 강 도감 15종 수집 달성 시 해금", "rgb": (96, 165, 250)},
    "fishing_ms_river_50": {"id": "fishing_ms_river_50", "name": "대하의 수호자", "tag": "[대하의 수호자]", "emoji": "🐉", "price": 0, "unlock_only": True, "unlock_hint": "낚시 강 도감 50종 수집 달성 시 해금", "rgb": (59, 130, 246)},
    "fishing_ms_sea_15": {"id": "fishing_ms_sea_15", "name": "대양의 항해사", "tag": "[대양의 항해사]", "emoji": "⚓", "price": 0, "unlock_only": True, "unlock_hint": "낚시 바다 도감 15종 수집 달성 시 해금", "rgb": (129, 140, 248)},
    "fishing_ms_sea_50": {"id": "fishing_ms_sea_50", "name": "포세이돈의 후예", "tag": "[포세이돈의 후예]", "emoji": "🔱", "price": 0, "unlock_only": True, "unlock_hint": "낚시 바다 도감 50종 수집 달성 시 해금", "rgb": (99, 102, 241)},
}

SUPPORTER_TITLE_IDS = ("supporter", "supporter_gold", "supporter_star")

PROFILE_THEMES: Dict[str, Dict[str, Any]] = {
    "default": {
        "id": "default",
        "name": "기본 스카이 네온",
        "emoji": "✨",
        "rgb": (56, 189, 248),
        "supporter_only": False,
        "banner_tag": "STANDARD SKY",
        "desc": "기본 제공되는 스카이 블루 네온 프레임 테마",
    },
    "rosegold": {
        "id": "rosegold",
        "name": "로즈골드 프리미엄",
        "emoji": "💖",
        "rgb": (244, 114, 182),
        "supporter_only": True,
        "banner_tag": "SUPPORTER ROSEGOLD",
        "desc": "후원자 전용 로즈골드 글래스 프레임 테마",
    },
    "aurora": {
        "id": "aurora",
        "name": "오로라 퍼플 네온",
        "emoji": "🌌",
        "rgb": (167, 139, 250),
        "supporter_only": True,
        "banner_tag": "AURORA VIOLET",
        "desc": "후원자 전용 신비로운 오로라 바이올렛 네온 테마",
    },
    "sekai_holo": {
        "id": "sekai_holo",
        "name": "세카이 민트 홀로그램",
        "emoji": "🌸",
        "rgb": (45, 212, 191),
        "supporter_only": True,
        "banner_tag": "SEKAI HOLOGRAM",
        "desc": "후원자 전용 세카이 버추얼 민트 홀로그램 테마",
    },
    "midnight_gold": {
        "id": "midnight_gold",
        "name": "미드나잇 로얄 골드",
        "emoji": "🌙",
        "rgb": (251, 191, 36),
        "supporter_only": True,
        "banner_tag": "MIDNIGHT ROYAL GOLD",
        "desc": "후원자 전용 럭셔리 미드나잇 골드 프레임 테마",
    },
}

SHOWCASE_MODES: Dict[str, Dict[str, Any]] = {
    "sekai": {"id": "sekai", "name": "프세카 대표 오시·덱", "emoji": "🎤"},
    "genshin": {"id": "genshin", "name": "원신 대표 ★5·성유물", "emoji": "🌠"},
    "hsr": {"id": "hsr", "name": "스타레일 대표 ★5·유물", "emoji": "🚄"},
    "fishing": {"id": "fishing", "name": "낚시 도감 최고 대물", "emoji": "🎣"},
}

BADGE_CATALOG: List[Dict[str, Any]] = [
    {"id": "att_7", "emoji": "🔥", "name": "출석 개근(7일+)", "desc": "누적 또는 연속 출석 7일 달성", "target": 7},
    {"id": "sekai_star4", "emoji": "⭐", "name": "세카이 ★4 컬렉터", "desc": "프로세카 ★4 카드 1종 이상 보유", "target": 1},
    {"id": "genshin_5star", "emoji": "🌠", "name": "티바트 ★5 인연", "desc": "원신 ★5 캐릭터·무기 1종 이상 보유", "target": 1},
    {"id": "hsr_5star", "emoji": "🚄", "name": "은하 ★5 개척", "desc": "스타레일 ★5 캐릭터·광추 1종 이상 보유", "target": 1},
    {"id": "fisher_dex", "emoji": "🐠", "name": "어종 탐색가(15종+)", "desc": "낚시 도감 15종 이상 수집", "target": 15},
    {"id": "life_pet", "emoji": "🐾", "name": "펫 & 셰프", "desc": "반려 펫 보유 또는 요리 1회 이상", "target": 1},
    {"id": "rich_vip", "emoji": "💎", "name": "크리스탈 부호(5,000+)", "desc": "보유 크리스탈 5,000💎 이상", "target": 5000},
    {"id": "att_30", "emoji": "👑", "name": "출석 전설(30일+)", "desc": "누적 또는 연속 출석 30일 달성", "target": 30},
    {"id": "sekai_deck_50k", "emoji": "⚔️", "name": "세카이 정예 덱(5만+)", "desc": "프로세카 5인 덱 종합력 50,000 이상", "target": 50000},
    {"id": "fisher_master", "emoji": "🐋", "name": "대해의 도감왕(50종+)", "desc": "낚시 도감 50종 이상 수집", "target": 50},
    {"id": "other_life_5", "emoji": "📖", "name": "다중 인생 여행자(5+)", "desc": "타인의 삶 엔딩 5종 이상 수집", "target": 5},
    {"id": "todo_10", "emoji": "🌱", "name": "꾸준한 목표 달성(10+)", "desc": "오늘 목표(잔디) 누적 10건 이상 완료", "target": 10},
    {"id": "supporter_emblem", "emoji": "💖", "name": "봉화 후원자", "desc": "봇 호스팅·유지보수 자발적 후원 감사 기념 치장 엠블럼", "target": 1},
]


def get_equipped_title_info(profile: dict) -> Dict[str, Any]:
    tid = str(profile.get("equipped_title") or "newbie")
    base = dict(TITLES.get(tid, TITLES["newbie"]))
    if tid in SUPPORTER_TITLE_IDS:
        custom_tag = str(profile.get("supporter_custom_title") or "").strip()
        custom_emoji = str(profile.get("supporter_custom_emoji") or "").strip()
        if custom_tag:
            clean_name = custom_tag.strip("[]").strip() or base["name"]
            base["name"] = clean_name
            base["tag"] = f"[{clean_name}]"
        if custom_emoji:
            base["emoji"] = custom_emoji
    return base


# ==========================================
# 유저 통합 통계 수집 & 칭호/배지 동기화
# ==========================================
def collect_user_unified_stats(
    data: dict,
    guild_id: int | str,
    user_id: int | str,
    user_name: str = "",
) -> Dict[str, Any]:
    g_key = str(guild_id or 0)
    u_key = str(user_id)
    prof = core.ensure_user_profile(data, u_key, user_name)

    crystals = max(0, _safe_int(prof.get("crystals"), 0))
    att = core.as_dict(prof.get("attendance"))
    g_att = core.safe_get_dict(data, "guild_attendance", g_key, u_key) if guild_id else {}
    att_total = max(_safe_int(att.get("total_days"), 0), _safe_int(g_att.get("total_days"), 0))
    att_streak = max(_safe_int(att.get("streak"), 0), _safe_int(g_att.get("streak"), 0))
    att_max_streak = max(_safe_int(att.get("max_streak"), 0), _safe_int(g_att.get("max_streak"), 0))

    # 1. 프로세카 (카드/덱/오시/누적뽑기/라이브/마이세카이)
    g_user = core.safe_get_dict(data, "gacha_users", core.GLOBAL_GACHA_BUCKET, u_key)
    cards_map = core.as_dict(g_user.get("cards"))
    sekai_unique = len(cards_map)
    sekai_total_db = max(1, len(getattr(core, "PROSEKA_KR_CARDS", ()) or ()))
    sekai_collect_pct = round((sekai_unique / sekai_total_db) * 100.0, 1)
    sekai_pulls = core.get_proseka_user_total_pulls(g_user)
    sekai_star4 = 0
    sekai_bday = 0
    for c_obj in cards_map.values():
        if isinstance(c_obj, dict):
            r_type = c_obj.get("rarity_type")
            if r_type == "rarity_birthday":
                sekai_bday += 1
            elif r_type == "rarity_4" or (not r_type and _safe_int(c_obj.get("star_num"), 0) >= 4):
                sekai_star4 += 1
    g_deck_raw = g_user.get("deck") if isinstance(g_user.get("deck"), list) else []
    p_deck_raw = prof.get("deck") if isinstance(prof.get("deck"), list) else []
    deck_ids = [str(cid) for cid in g_deck_raw if cid is not None and str(cid) in cards_map and isinstance(cards_map.get(str(cid)), dict)]
    if not deck_ids:
        deck_ids = [str(cid) for cid in p_deck_raw if cid is not None and str(cid) in cards_map and isinstance(cards_map.get(str(cid)), dict)]
    deck_power = 0
    for cid in deck_ids[:5]:
        c_obj = cards_map.get(cid)
        if isinstance(c_obj, dict):
            deck_power += core.get_card_power(c_obj)
    oshi = prof.get("oshi") or "미설정"
    sekai_pity = core.get_user_gacha_pity_state(guild_id, user_id, data=data)
    sekai_rank_flags = core.get_user_equipped_rank_flags(guild_id, user_id, data=data)
    pr_info = core.get_player_rank_info(g_user.get("player_rank_exp", 0))
    sekai_player_rank = _safe_int(pr_info.get("rank"), 1)
    live_stats = core.as_dict(prof.get("sekai_live"))
    live_best_score = _safe_int(live_stats.get("best_score"), 0)
    ms_bonus = core.get_my_sekai_daily_bonus(prof)

    # 2. 원신 (기원/★5/최고 성유물/천장/파티 — 성유물 비경 횟수 제외해 가챠 성적표와 일치)
    gen_user = core.safe_get_dict(data, "genshin_users", core.GLOBAL_GACHA_BUCKET, u_key)
    gen_pulls = max(0, _safe_int(gen_user.get("total_pulls"), 0) - _safe_int(gen_user.get("artifact_pulls"), 0))
    gen_items = core.as_dict(gen_user.get("items"))
    gen_unique = len(gen_items)
    gen_5star = sum(
        1 for it in gen_items.values()
        if isinstance(it, dict) and it.get("kind") != "artifact" and _safe_int(it.get("rarity", it.get("rank")), 0) >= 5
    )
    gen_pity_char = _safe_int(gen_user.get("pity_char"), 0)
    gen_pity_weapon = _safe_int(gen_user.get("pity_weapon"), 0)
    gen_guaranteed = bool(gen_user.get("guaranteed_char", False))
    gen_party_ids = [str(x) for x in (gen_user.get("party") or []) if x]
    gen_party_names: List[str] = []
    for pid in gen_party_ids[:4]:
        it_obj = gen_items.get(pid) or genshin_core.GENSHIN_ALL_ITEMS.get(pid)
        if isinstance(it_obj, dict) and it_obj.get("name"):
            gen_party_names.append(str(it_obj["name"]))
    gen_arts = [a for a in core.coerce_list_like(gen_user.get("artifacts")) if isinstance(a, dict)]
    gen_arts.extend(it for it in gen_items.values() if isinstance(it, dict) and it.get("kind") == "artifact")
    gen_best_art = None
    best_art_tuple = (-1.0, -1.0, "-")
    for art in gen_arts:
        cv, rv, grade = genshin_core.compute_genshin_artifact_score(art)
        if (rv, cv) > (best_art_tuple[1], best_art_tuple[0]):
            best_art_tuple = (cv, rv, grade)
            gen_best_art = {
                "name": art.get("name") or art.get("set_name") or "성유물",
                "cv": round(cv, 1),
                "rv": round(rv, 1),
                "grade": str(grade).split(" ")[0],
            }

    # 3. 스타레일 (워프/★5/최고 유물/천장/편대 — 유물 터널 횟수 제외해 가챠 성적표와 일치)
    hsr_user = core.safe_get_dict(data, "hsr_users", core.GLOBAL_GACHA_BUCKET, u_key)
    hsr_pulls = max(0, _safe_int(hsr_user.get("total_pulls"), 0) - _safe_int(hsr_user.get("relic_pulls"), 0))
    hsr_items = core.as_dict(hsr_user.get("items"))
    hsr_unique = len(hsr_items)
    hsr_5star = sum(
        1 for it in hsr_items.values()
        if isinstance(it, dict) and it.get("kind") != "relic" and _safe_int(it.get("rarity", it.get("rank")), 0) >= 5
    )
    hsr_pity_char = _safe_int(hsr_user.get("pity_char"), 0)
    hsr_pity_lc = _safe_int(hsr_user.get("pity_lc"), 0)
    hsr_std_pulls = _safe_int(hsr_user.get("standard_total_pulls"), 0)
    hsr_guaranteed = bool(hsr_user.get("guaranteed_char", False))
    hsr_party_ids = [str(x) for x in (hsr_user.get("party") or []) if x]
    hsr_party_names: List[str] = []
    for pid in hsr_party_ids[:4]:
        it_obj = hsr_items.get(pid) or hsr_core.HSR_ALL_ITEMS.get(pid)
        if isinstance(it_obj, dict) and it_obj.get("name"):
            hsr_party_names.append(str(it_obj["name"]))
    hsr_rels = [r for r in core.coerce_list_like(hsr_user.get("relics")) if isinstance(r, dict)]
    hsr_rels.extend(it for it in hsr_items.values() if isinstance(it, dict) and it.get("kind") == "relic")
    hsr_best_rel = None
    best_rel_tuple = (-1.0, -1.0, "-")
    for rel in hsr_rels:
        cv, rv, grade = hsr_core.compute_hsr_relic_score(rel)
        if (rv, cv) > (best_rel_tuple[1], best_rel_tuple[0]):
            best_rel_tuple = (cv, rv, grade)
            hsr_best_rel = {
                "name": rel.get("name") or rel.get("set_name") or "유물",
                "cv": round(cv, 1),
                "rv": round(rv, 1),
                "grade": str(grade).split(" ")[0],
            }

    # 4. 낚시 & 생활 라이프
    fish_user = core.safe_get_dict(data, "fishing_users", core.GLOBAL_GACHA_BUCKET, u_key) or core.safe_get_dict(data, "fishing_users", g_key, u_key)
    fish_gold = _safe_int(fish_user.get("gold"), 0)
    fish_lvl = max(1, _safe_int(fish_user.get("level"), 1))
    fish_catches = _safe_int(fish_user.get("total_catches"), 0)
    fish_pd = core.as_dict(fish_user.get("pokedex"))
    fish_dex_cnt = len(fish_pd)
    best_fish_name = "기록 없음"
    best_fish_cm = 0.0
    for fid, pd_rec in fish_pd.items():
        if isinstance(pd_rec, dict):
            mcm = _safe_float(pd_rec.get("max_cm"), 0.0)
            if mcm > best_fish_cm:
                best_fish_cm = mcm
                sp = fishing_core.FISH_BY_ID.get(fid)
                best_fish_name = sp["name"] if sp else fid
    rod = fishing_core.RODS.get(fish_user.get("rod_id", "bamboo"), fishing_core.RODS["bamboo"])
    reel = fishing_core.REELS.get(fish_user.get("reel_id", "basic_reel"), {"name": "기본 릴"}) if hasattr(fishing_core, "REELS") else {"name": "기본 릴"}
    net = fishing_core.NETS.get(fish_user.get("net_id"))

    life_user = core.safe_get_dict(data, "life_users", g_key, u_key)
    farm_lvl = max(1, _safe_int(life_user.get("farm_level"), 1))
    total_cooked = _safe_int(life_user.get("total_cooked"), 0)
    pets_map = core.as_dict(life_user.get("pets"))
    eq_pet_id = life_user.get("equipped_pet")
    pet_label = "미보유"
    pet_max_lvl = 0
    for _pid, p_obj in pets_map.items():
        if isinstance(p_obj, dict):
            pet_max_lvl = max(pet_max_lvl, _safe_int(p_obj.get("level"), 1))
    if eq_pet_id and eq_pet_id in life_core.PETS and isinstance(pets_map.get(eq_pet_id), dict):
        pm = life_core.PETS[eq_pet_id]
        pet_label = f"{pm['name']} Lv.{pets_map[eq_pet_id].get('level', 1)}"
    gf = core.safe_get_dict(data, "guild_farms", g_key)
    gf_lvl = _safe_int(gf.get("level"), 1) if gf else 0

    # 업적 칭호 자동 해금 검사
    owned_titles = prof.setdefault("owned_titles", ["newbie"])
    auto_unlock_checks = {
        "collector_sekai": sekai_unique >= 15,
        "traveler_teyvat": gen_pulls >= 40,
        "trailblazer": hsr_pulls >= 40,
        "fisher_king": fish_lvl >= 5 or fish_dex_cnt >= 20,
        "farmer_master": farm_lvl >= 3 or pet_max_lvl >= 4,
        "attendance_guard": att_total >= 14 or att_max_streak >= 14,
        "wealth_tycoon": crystals >= 10000,
    }
    newly_unlocked_titles: List[str] = []
    for tid, cond in auto_unlock_checks.items():
        if cond and tid not in owned_titles:
            owned_titles.append(tid)
            newly_unlocked_titles.append(tid)

    # 추가 크로스 기능 지표 (타인의 삶 엔딩 · 오늘 목표 잔디 누적 완료)
    ol_unlocked_keys: set[str] = set()
    for ol_g in ({g_key, "0"} if g_key != "0" else {"0"}):
        ol_u = core.safe_get_dict(data, "other_life_users", ol_g, u_key)
        u_ends = ol_u.get("unlocked_endings")
        if isinstance(u_ends, dict):
            for ek, ev in u_ends.items():
                if (isinstance(ev, (int, float)) and ev > 0) or (isinstance(ev, dict) and ev) or ev is True:
                    ol_unlocked_keys.add(str(ek))
        raw_ends = ol_u.get("endings")
        if isinstance(raw_ends, (list, set, tuple)):
            ol_unlocked_keys.update(str(ek) for ek in raw_ends if ek)
        elif isinstance(raw_ends, dict):
            ol_unlocked_keys.update(str(ek) for ek, ev in raw_ends.items() if ev)
    ol_endings_cnt = len(ol_unlocked_keys)

    prof_todo = core.as_dict(prof.get("todo"))
    prof_todo_hist = core.as_dict(prof_todo.get("history"))
    legacy_todo_hist = core.as_dict(core.safe_get_dict(data, "user_todos", u_key).get("history"))
    merged_todo_dates: Dict[str, int] = {}
    for src_hist in (legacy_todo_hist, prof_todo_hist):
        for d_str, rec in src_hist.items():
            done_v = _safe_int(rec.get("done"), 0) if isinstance(rec, dict) else _safe_int(rec, 0)
            if done_v > 0:
                merged_todo_dates[str(d_str)] = max(merged_todo_dates.get(str(d_str), 0), done_v)
    cur_todo_date = str(prof_todo.get("date") or "")
    cur_tasks = [t for t in (prof_todo.get("tasks") or []) if isinstance(t, dict)]
    cur_done = sum(1 for t in cur_tasks if t.get("done"))
    if cur_todo_date and cur_done > 0:
        merged_todo_dates[cur_todo_date] = max(merged_todo_dates.get(cur_todo_date, 0), cur_done)
    todo_total_done = sum(merged_todo_dates.values())

    is_supporter = bool(prof.get("is_supporter", False)) or any(t in owned_titles for t in SUPPORTER_TITLE_IDS)
    has_supporter_badge = bool(prof.get("supporter_badge", is_supporter))

    # 13종 크로스 기능 업적/배지 평가
    att_best = max(att_total, att_max_streak)
    life_act = len(pets_map) + _safe_int(life_user.get("total_cooked"), 0)
    progress_map = {
        "att_7": att_best,
        "sekai_star4": sekai_star4,
        "genshin_5star": gen_5star,
        "hsr_5star": hsr_5star,
        "fisher_dex": fish_dex_cnt,
        "life_pet": life_act,
        "rich_vip": crystals,
        "att_30": att_best,
        "sekai_deck_50k": deck_power,
        "fisher_master": fish_dex_cnt,
        "other_life_5": ol_endings_cnt,
        "todo_10": todo_total_done,
        "supporter_emblem": 1 if has_supporter_badge else 0,
    }
    badges: List[Dict[str, Any]] = []
    locked_badges: List[Dict[str, Any]] = []
    for b in BADGE_CATALOG:
        cur_val = progress_map.get(b["id"], 0)
        tgt_val = int(b.get("target", 1) or 1)
        b_copy = dict(b)
        if b_copy["id"] == "supporter_emblem":
            c_b_name = str(prof.get("supporter_custom_badge_name") or "").strip()
            c_b_emoji = str(prof.get("supporter_custom_badge_emoji") or "").strip()
            if c_b_name:
                b_copy["name"] = c_b_name[:24]
            if c_b_emoji:
                b_copy["emoji"] = c_b_emoji[:8]
        entry = {**b_copy, "current": cur_val, "target": tgt_val, "unlocked": cur_val >= tgt_val}
        if entry["unlocked"]:
            badges.append(entry)
        else:
            locked_badges.append(entry)

    total_badges = len(BADGE_CATALOG)
    unlocked_cnt = len(badges)
    ach_summary = {
        "unlocked": badges,
        "locked": locked_badges,
        "unlocked_count": unlocked_cnt,
        "total_count": total_badges,
        "completion_pct": round((unlocked_cnt / total_badges) * 100, 1) if total_badges else 0.0,
        "badge_strip": " ".join(f"{b['emoji']}`{b['name']}`" for b in badges[:6]) if badges else "아직 해금된 뱃지 없음",
    }

    title_meta = get_equipped_title_info(prof)
    net_worth = crystals + int(fish_gold * 0.20)
    partner_id = str(prof.get("partner_id") or "").strip()
    partner_name = ""
    if partner_id:
        p_prof = core.safe_get_dict(data, "user_profiles", partner_id)
        partner_name = (
            core.as_dict(p_prof.get("attendance")).get("user_name")
            or p_prof.get("name")
            or f"User({partner_id[:4]})"
        )

    # 통합 티어 등급 산출 (업적, 순자산, 출석, 4대 게임 수집도 종합)
    tier_score = (
        unlocked_cnt * 120
        + min(300, att_total * 5)
        + min(400, net_worth // 50)
        + min(300, (sekai_unique + gen_unique + hsr_unique + fish_dex_cnt) * 4)
    )
    if tier_score >= 1200 or unlocked_cnt >= 10:
        tier_rank = "S+"
    elif tier_score >= 850 or unlocked_cnt >= 7:
        tier_rank = "S"
    elif tier_score >= 550 or unlocked_cnt >= 5:
        tier_rank = "A+"
    elif tier_score >= 320 or unlocked_cnt >= 3:
        tier_rank = "A"
    elif tier_score >= 150 or unlocked_cnt >= 1:
        tier_rank = "B"
    else:
        tier_rank = "C"

    # 5. 후원자 커스텀 테마 · 대표 쇼케이스 모드 · 일일 미션 패스 집계
    is_sup_user = bool(prof.get("is_supporter", False)) or bool(prof.get("supporter_badge", False)) or any(
        t in SUPPORTER_TITLE_IDS for t in owned_titles
    )
    raw_theme_id = str(prof.get("profile_theme") or ("rosegold" if is_sup_user else "default")).strip()
    if raw_theme_id not in PROFILE_THEMES or (PROFILE_THEMES[raw_theme_id].get("supporter_only") and not is_sup_user):
        raw_theme_id = "rosegold" if is_sup_user else "default"
    theme_meta = dict(PROFILE_THEMES.get(raw_theme_id, PROFILE_THEMES["default"]))

    showcase_mode = str(prof.get("showcase_mode") or "sekai").strip()
    if showcase_mode not in SHOWCASE_MODES:
        showcase_mode = "sekai"

    # 대표 프로세카 카드 탐색 (커스텀 프로필 명함 & 쇼케이스용)
    all_sekai_cards = [c for c in cards_map.values() if isinstance(c, dict)]
    oshi_cards = [c for c in all_sekai_cards if oshi != "미설정" and c.get("char_name") == oshi]
    sekai_rep_card: Optional[Dict[str, Any]] = None
    if oshi_cards:
        oshi_cards.sort(key=lambda x: (-_safe_int(x.get("star_num"), 1), -int(bool(x.get("is_limited"))), -_safe_int(x.get("count"), 1), -_safe_int(x.get("id"), 0)))
        sekai_rep_card = oshi_cards[0]
    elif deck_ids and deck_ids[0] in cards_map and isinstance(cards_map[deck_ids[0]], dict):
        sekai_rep_card = cards_map[deck_ids[0]]
    elif all_sekai_cards:
        all_sekai_cards.sort(key=lambda x: (-_safe_int(x.get("star_num"), 1), -int(bool(x.get("is_limited"))), -_safe_int(x.get("id"), 0)))
        sekai_rep_card = all_sekai_cards[0]

    if showcase_mode == "genshin":
        showcase_summary = (
            f"🌠 원신 대표: 파티 `{', '.join(gen_party_names[:2]) or '미편성'}` · ★5 `{gen_5star}종` · 성유물 `{gen_best_art['name'] if gen_best_art else '미보유'}`"
        )
    elif showcase_mode == "hsr":
        showcase_summary = (
            f"🚄 스타레일 대표: 편대 `{', '.join(hsr_party_names[:2]) or '미편성'}` · ★5 `{hsr_5star}종` · 유물 `{hsr_best_rel['name'] if hsr_best_rel else '미보유'}`"
        )
    elif showcase_mode == "fishing":
        best_fish_part = f"`{best_fish_name}` (`{best_fish_cm:.1f}cm`)" if best_fish_cm > 0 else "기록 없음"
        showcase_summary = (
            f"🎣 낚시 대표 대물: {best_fish_part} · 어류도감 `{fish_dex_cnt:,}/{len(fishing_core.FISH_SPECIES_DB):,}종`"
        )
    else:
        if sekai_rep_card:
            r_lbl = sekai_rep_card.get("rarity_label", "★4")
            r_pre = str(sekai_rep_card.get("prefix") or "").strip()
            r_chr = str(sekai_rep_card.get("char_name") or "").strip()
            rep_txt = f"{r_lbl} [{r_pre}] {r_chr}" if r_pre else f"{r_lbl} {r_chr}"
        else:
            rep_txt = f"오시 {oshi}"
        showcase_summary = f"🎤 프세카 대표: `{rep_txt.strip()}` · 5인 덱 `{deck_power:,}` · Rank.{sekai_player_rank}"

    # 오늘의 일일 미션 통합 패스 (4대 일일 활동 체크)
    today_str = core.get_today_str()
    att_today_done = (str(att.get("last_date") or "") == today_str) or (str(g_att.get("last_date") or "") == today_str)
    routine_rec = core.as_dict(prof.get("daily_routine"))
    routine_state = core.as_dict(prof.get("routine_state"))
    todo_today_done = (
        (cur_todo_date == today_str and cur_done >= 1)
        or (str(routine_rec.get("last_claim_date") or "") == today_str)
        or (str(routine_state.get("last_daily_bonus_date") or "") == today_str)
        or (merged_todo_dates.get(today_str, 0) >= 1)
    )
    live_today_done = (str(live_stats.get("last_date") or "") == today_str and _safe_int(live_stats.get("daily_count"), 0) >= 1)
    gacha_today_done = (
        str(prof.get("last_gacha_date") or "") == today_str
        or str(g_user.get("last_gacha_date") or "") == today_str
        or str(gen_user.get("last_gacha_date") or "") == today_str
        or str(hsr_user.get("last_gacha_date") or "") == today_str
        or any(
            isinstance(h, dict) and str(h.get("at") or "").startswith(today_str)
            for h in ((gen_user.get("history") or [])[:3] + (hsr_user.get("history") or [])[:3])
        )
    )
    sekai_mission_done = live_today_done or gacha_today_done
    fish_dq = core.as_dict(fish_user.get("daily_quests"))
    fish_dq_today_progress = (
        str(fish_dq.get("date") or "") == today_str
        and any(
            isinstance(q, dict) and (_safe_int(q.get("progress"), 0) > 0 or bool(q.get("claimed")))
            for q in (fish_dq.get("items") or [])
        )
    )
    gf_claimed_today = bool(core.as_dict(core.as_dict(gf.get("daily_claimed")).get(today_str)).get(u_key))
    fish_life_mission_done = (
        str(prof.get("last_fish_life_date") or "") == today_str
        or str(fish_user.get("last_fish_life_date") or "") == today_str
        or str(life_user.get("last_fish_life_date") or "") == today_str
        or fish_dq_today_progress
        or str(fish_user.get("last_tank_collect") or "").startswith(today_str)
        or gf_claimed_today
    )

    pass_store = core.as_dict(prof.get("daily_mission_pass"))
    pass_claimed_today = (str(pass_store.get("last_claim_date") or "") == today_str)
    pass_stamps = _safe_int(pass_store.get("total_stamps"), 0)
    mission_items = [
        {"key": "att", "short": "출석", "label": "오늘 출석체크 완료", "done": att_today_done, "hint": "/설정 ➔ 📅 오늘 출석체크"},
        {"key": "todo", "short": "목표·루틴", "label": "오늘 목표(잔디) 또는 일일루틴 1개 달성", "done": todo_today_done, "hint": "/설정 ➔ ☀️ 오늘의 일일 루틴"},
        {"key": "sekai", "short": "가챠·라이브", "label": "프세카 라이브 또는 가챠 시뮬 활동", "done": sekai_mission_done, "hint": "/설정 ➔ 🌈 프로세카 10회 뽑기"},
        {"key": "life", "short": "낚시·생활", "label": "낚시 출조 또는 농장·펫·요리 활동", "done": fish_life_mission_done, "hint": "/설정 ➔ 🎣 낚시 출조"},
    ]
    done_cnt = sum(1 for m in mission_items if m["done"])
    daily_mission_pass = {
        "date": today_str,
        "missions": mission_items,
        "completed_count": done_cnt,
        "total_count": 4,
        "can_claim": (done_cnt >= 3 and not pass_claimed_today),
        "claimed_today": pass_claimed_today,
        "stamp_total": pass_stamps,
        "reward_crystals": 200 if done_cnt >= 4 else 150,
    }

    custom_bg_hex = str(prof.get("profile_custom_bg_hex") or "").strip()
    custom_bg_rgb = parse_hex_color(custom_bg_hex) if custom_bg_hex else None
    primary_game = str(prof.get("profile_primary_game") or "sekai").strip().lower()
    if primary_game not in ("sekai", "genshin", "hsr", "fishing", "other_life"):
        primary_game = "sekai"

    return {
        "user_id": u_key,
        "user_name": user_name or prof.get("attendance", {}).get("user_name") or f"User({u_key[:4]})",
        "is_supporter": is_sup_user,
        "profile_theme": raw_theme_id,
        "profile_theme_meta": theme_meta,
        "custom_bg_hex": custom_bg_hex,
        "custom_bg_rgb": custom_bg_rgb,
        "primary_game": primary_game,
        "showcase_mode": showcase_mode,
        "showcase_mode_meta": SHOWCASE_MODES[showcase_mode],
        "showcase_summary": showcase_summary,
        "daily_mission_pass": daily_mission_pass,
        "crystals": crystals,
        "fish_gold": fish_gold,
        "net_worth": net_worth,
        "tier_rank": tier_rank,
        "partner_id": partner_id,
        "partner_name": partner_name,
        "other_life_endings": ol_endings_cnt,
        "todo_total_done": todo_total_done,
        "title": title_meta,
        "owned_titles": list(owned_titles),
        "newly_unlocked_titles": newly_unlocked_titles,
        "badges": badges,
        "achievements": ach_summary,
        "att_total": att_total,
        "att_streak": att_streak,
        "att_max_streak": att_max_streak,
        "sekai": {
            "oshi": oshi,
            "total_pulls": sekai_pulls,
            "unique_cards": sekai_unique,
            "total_db_cards": sekai_total_db,
            "collect_pct": sekai_collect_pct,
            "star4_count": sekai_star4,
            "bday_count": sekai_bday,
            "deck_power": deck_power,
            "player_rank": sekai_player_rank,
            "live_best_score": live_best_score,
            "my_sekai_bonus": ms_bonus,
            "gacha_badges": sekai_pity.get("badges", 0),
            "bonus_gauge": sekai_pity.get("bonus_gauge", 0),
            "rank_flags": sekai_rank_flags,
            "rank_flag_line": " · ".join(f"[{f['title']}]" for f in sekai_rank_flags[:2]) if sekai_rank_flags else "",
            "rep_card": sekai_rep_card,
        },
        "genshin": {
            "total_pulls": gen_pulls,
            "unique_count": gen_unique,
            "star5_count": gen_5star,
            "pity_char": gen_pity_char,
            "pity_weapon": gen_pity_weapon,
            "guaranteed_char": gen_guaranteed,
            "party_names": gen_party_names,
            "best_art": gen_best_art,
        },
        "hsr": {
            "total_pulls": hsr_pulls,
            "unique_count": hsr_unique,
            "star5_count": hsr_5star,
            "pity_char": hsr_pity_char,
            "pity_lc": hsr_pity_lc,
            "standard_pulls": hsr_std_pulls,
            "guaranteed_char": hsr_guaranteed,
            "party_names": hsr_party_names,
            "best_relic": hsr_best_rel,
        },
        "fishing_life": {
            "level": fish_lvl,
            "catches": fish_catches,
            "dex_owned": fish_dex_cnt,
            "dex_total": len(fishing_core.FISH_SPECIES_DB),
            "best_fish_name": best_fish_name,
            "best_fish_cm": best_fish_cm,
            "rod_name": rod["name"],
            "reel_name": reel.get("name", "기본 릴"),
            "net_name": net["name"] if net else "미장착",
            "farm_level": farm_lvl,
            "total_cooked": total_cooked,
            "pet_label": pet_label,
            "guild_farm_level": gf_lvl,
            "other_life_endings": ol_endings_cnt,
            "todo_total_done": todo_total_done,
        },
    }


def get_title_shop_state(guild_id: int | str, user_id: int | str, user_name: str = "") -> Dict[str, Any]:
    with core._DATA_LOCK:
        data = core.load_data()
        stats = collect_user_unified_stats(data, guild_id, user_id, user_name)
        if stats["newly_unlocked_titles"]:
            core.save_data(data)
        return stats


def set_user_profile_theme(
    guild_id: int | str,
    user_id: int | str,
    theme_id: str,
    user_name: str = "",
) -> Tuple[bool, str]:
    """프로필 카드(PNG)의 커스텀 네온/프레임 테마를 변경합니다. (후원자 전용 테마는 후원자만 선택 가능)"""
    t_meta = PROFILE_THEMES.get(str(theme_id or "").strip())
    if not t_meta:
        return False, "❌ 존재하지 않는 프로필 테마입니다."
    with core._DATA_LOCK:
        data = core.load_data()
        u_key = str(user_id)
        prof = core.ensure_user_profile(data, u_key, user_name)
        owned = prof.get("owned_titles") if isinstance(prof.get("owned_titles"), list) else []
        is_sup = bool(prof.get("is_supporter", False)) or bool(prof.get("supporter_badge", False)) or any(
            t in SUPPORTER_TITLE_IDS for t in owned
        )
        if t_meta.get("supporter_only") and not is_sup:
            return (
                False,
                f"💖 **{t_meta['emoji']} {t_meta['name']}** 테마는 후원자 전용 치장 혜택입니다! (`/후원` 안내를 확인해 주세요 · 밸런스 영향 0%)",
            )
        prof["profile_theme"] = t_meta["id"]
        core.save_data(data)
        return True, f"🎨 프로필 카드 테마를 **{t_meta['emoji']} `{t_meta['name']}`** 테마로 적용했습니다!"


def cycle_user_showcase_mode(
    guild_id: int | str,
    user_id: int | str,
    target_mode: Optional[str] = None,
    user_name: str = "",
) -> Tuple[str, str]:
    """프로필 카드의 크로스오버 대표 쇼케이스(프세카/원신/스타레일/낚시) 모드를 전환합니다."""
    order = ["sekai", "genshin", "hsr", "fishing"]
    with core._DATA_LOCK:
        data = core.load_data()
        prof = core.ensure_user_profile(data, str(user_id), user_name)
        cur = str(prof.get("showcase_mode") or "sekai")
        if target_mode and target_mode in SHOWCASE_MODES:
            nxt = target_mode
        else:
            idx = order.index(cur) if cur in order else 0
            nxt = order[(idx + 1) % len(order)]
        prof["showcase_mode"] = nxt
        core.save_data(data)
        meta = SHOWCASE_MODES[nxt]
        return nxt, f"🖼️ 프로필 대표 쇼케이스가 **{meta['emoji']} `{meta['name']}`** 모드로 전환되었습니다!"


def claim_daily_mission_pass_reward(
    guild_id: int | str,
    user_id: int | str,
    user_name: str = "",
) -> Tuple[bool, str, Dict[str, Any]]:
    """오늘의 일일 미션 통합 패스 달성 보상(3개 달성 +150💎 / 4개 올클리어 +200💎 + 패스 스탬프)을 수령합니다."""
    with core._DATA_LOCK:
        data = core.load_data()
        u_key = str(user_id)
        prof = core.ensure_user_profile(data, u_key, user_name)
        stats = collect_user_unified_stats(data, guild_id, user_id, user_name)
        mp = stats["daily_mission_pass"]
        today_str = mp["date"]
        if mp["claimed_today"]:
            return False, "✅ 오늘의 일일 미션 패스 보상은 이미 수령하셨습니다! (내일 00:00 KST 초기화)", stats
        if mp["completed_count"] < 3:
            return (
                False,
                f"⏳ 일일 미션 **4개 중 최소 3개 이상** 달성 시 패스 보상을 받을 수 있습니다! (현재 `{mp['completed_count']}/4` 완료)",
                stats,
            )
        reward_cr = 200 if mp["completed_count"] >= 4 else 150
        pass_store = core.ensure_dict_path(prof, "daily_mission_pass")
        pass_store["last_claim_date"] = today_str
        new_stamps = _safe_int(pass_store.get("total_stamps"), 0) + 1
        pass_store["total_stamps"] = new_stamps

        # 7스탬프 달성마다 시즌 완주 보너스 +300💎 추가!
        milestone_bonus = 300 if (new_stamps % 7 == 0) else 0
        total_cr_gain = reward_cr + milestone_bonus
        prof["crystals"] = max(0, _safe_int(prof.get("crystals"), 0)) + total_cr_gain
        core.save_data(data)

        updated_stats = collect_user_unified_stats(data, guild_id, user_id, user_name)
        bonus_note = f"\n🎊 **7일 패스 스탬프 완주 보너스 `+{milestone_bonus}💎`** 추가 지급!" if milestone_bonus else ""
        msg = (
            f"🎁 **오늘의 일일 미션 패스 보상 수령 완료!** (`{mp['completed_count']}/4` 미션 달성)\n"
            f"• 지급 보상: **`+{reward_cr:,} 💎`**  ·  🎫 누적 패스 스탬프: **`{new_stamps}개`** *(7개마다 +300💎 보너스)*"
            f"{bonus_note}"
        )
        return True, msg, updated_stats


def buy_or_equip_title(
    guild_id: int | str,
    user_id: int | str,
    title_id: str,
    user_name: str = "",
) -> Tuple[bool, str]:
    tmeta = TITLES.get(title_id)
    if not tmeta:
        return False, "❌ 존재하지 않는 칭호입니다."

    with core._DATA_LOCK:
        data = core.load_data()
        prof = core.ensure_user_profile(data, str(user_id), user_name)
        collect_user_unified_stats(data, guild_id, user_id, user_name)
        owned = prof.setdefault("owned_titles", ["newbie"])

        if title_id in owned:
            prof["equipped_title"] = title_id
            core.save_data(data)
            return True, f"🏷️ {tmeta['emoji']} **`{tmeta['tag']}`** 칭호를 장착했습니다!"

        if tmeta.get("supporter_only"):
            return (
                False,
                f"💖 **`{tmeta['tag']}`** 칭호는 자발적 후원 감사 전용 치장 칭호입니다! (`/후원` 안내를 확인해 주세요 · 인게임 재화로 구매 불가)",
            )

        if tmeta.get("unlock_only"):
            return (
                False,
                f"🏆 {tmeta['emoji']} **`{tmeta['tag']}`** 칭호는 업적 달성으로만 해금할 수 있습니다!\n-# 해금 조건: *{tmeta['unlock_hint']}*",
            )

        price = int(tmeta["price"])
        have = max(0, _safe_int(prof.get("crystals"), 0))
        if have < price:
            return False, f"❌ 크리스탈이 부족합니다! (필요: `{price:,}💎` / 보유: `{have:,}💎` · 해금 조건: *{tmeta['unlock_hint']}*)"

        prof["crystals"] = have - price
        owned.append(title_id)
        prof["equipped_title"] = title_id
        core.save_data(data)
        return True, f"🎉 {tmeta['emoji']} **`{tmeta['tag']}`** 칭호 구매 및 장착 완료! (`-{price:,}💎` · 남은 크리스탈: `{prof['crystals']:,}💎`)"


get_user_title_and_badge_status = get_title_shop_state


# ==========================================
# 2. 크리스탈 송금 & 세금 (5% 시스템 소각, 발신·수신 일일 한도 5,000💎, RMT 방지)
# ==========================================
TRANSFER_TAX_RATE: float = 0.05
TRANSFER_MIN_AMOUNT: int = 10
TRANSFER_DAILY_LIMIT: int = 5000


def transfer_crystals(
    sender_id: int | str,
    sender_name: str,
    receiver_id: int | str,
    receiver_name: str,
    amount: int,
    receiver_is_bot: bool = False,
) -> Tuple[bool, str, Dict[str, Any]]:
    if receiver_is_bot:
        return False, "❌ 봇 계정에게는 크리스탈을 송금할 수 없습니다.", {}
    s_key = str(sender_id)
    r_key = str(receiver_id)
    if s_key == r_key:
        return False, "❌ 자기 자신에게는 크리스탈을 송금할 수 없습니다.", {}
    try:
        amt = int(amount)
    except (TypeError, ValueError):
        return False, "❌ 송금 금액은 정수로 입력해 주세요.", {}
    if amt < TRANSFER_MIN_AMOUNT:
        return False, f"❌ 최소 송금 금액은 **`{TRANSFER_MIN_AMOUNT:,}💎`** 이상입니다.", {}
    if amt > TRANSFER_DAILY_LIMIT:
        return False, f"❌ 1회 및 1일 최대 송금 한도는 `{TRANSFER_DAILY_LIMIT:,}💎`입니다.", {}

    today = core.get_today_str()
    with core._DATA_LOCK:
        data = core.load_data()
        s_prof = core.ensure_user_profile(data, s_key, sender_name)
        r_prof = core.ensure_user_profile(data, r_key, receiver_name)

        s_log = s_prof.setdefault("transfer_log", {"date": today, "sent_today": 0, "received_today": 0})
        if s_log.get("date") != today:
            s_log["date"] = today
            s_log["sent_today"] = 0
            s_log["received_today"] = 0

        r_log = r_prof.setdefault("transfer_log", {"date": today, "sent_today": 0, "received_today": 0})
        if r_log.get("date") != today:
            r_log["date"] = today
            r_log["sent_today"] = 0
            r_log["received_today"] = 0

        sent_today = _safe_int(s_log.get("sent_today"), 0)
        if sent_today + amt > TRANSFER_DAILY_LIMIT:
            rem_limit = max(0, TRANSFER_DAILY_LIMIT - sent_today)
            return False, f"❌ 일일 발신 한도(`{TRANSFER_DAILY_LIMIT:,}💎`)를 초과합니다! (오늘 남은 발신 한도: `{rem_limit:,}💎`)", {}

        tax = max(1, int(round(amt * TRANSFER_TAX_RATE)))
        net_amount = amt - tax
        if net_amount <= 0:
            return False, "❌ 수수료 차감 후 수령액이 0 이하이므로 송금할 수 없습니다.", {}

        recv_today = _safe_int(r_log.get("received_today"), 0)
        if recv_today + net_amount > TRANSFER_DAILY_LIMIT:
            rem_recv = max(0, TRANSFER_DAILY_LIMIT - recv_today)
            return (
                False,
                f"❌ 상대방(**{receiver_name}**)의 일일 수신 한도(`{TRANSFER_DAILY_LIMIT:,}💎`)를 초과합니다! (상대방 남은 수신 한도: `{rem_recv:,}💎`)",
                {},
            )

        have = max(0, _safe_int(s_prof.get("crystals"), 0))
        if have < amt:
            return False, f"❌ 보유 크리스탈이 부족합니다! (보유: `{have:,}💎` / 요청: `{amt:,}💎`)", {}

        s_prof["crystals"] = have - amt
        r_prof["crystals"] = max(0, _safe_int(r_prof.get("crystals"), 0)) + net_amount
        s_log["sent_today"] = sent_today + amt
        r_log["received_today"] = recv_today + net_amount

        core.save_data(data)
        return (
            True,
            (
                f"💸 **{sender_name}**님이 **{receiver_name}**님께 `{amt:,}💎`를 송금했습니다!\n"
                f"• **실제 수령액:** **`+{net_amount:,}💎`** (송금 수수료 5%: `{tax:,}💎` 시스템 소각)\n"
                f"• **남은 보유량:** `{s_prof['crystals']:,}💎` (오늘 발신: `{s_log['sent_today']:,}/{TRANSFER_DAILY_LIMIT:,}💎`)\n"
                f"*{core.ANTI_RMT_WARNING}*"
            ),
            {
                "amount": amt,
                "tax": tax,
                "net_amount": net_amount,
                "sender_crystals": s_prof["crystals"],
                "receiver_crystals": r_prof["crystals"],
                "sent_today": s_log["sent_today"],
            },
        )


# ==========================================
# 3. 주간 무료 행운 추첨 (1~20 중 4개 추첨 · 재화 차감 0 · 사행성 없는 무료 이벤트)
# ==========================================
LOTTERY_TICKET_PRICE: int = 0
LOTTERY_MAX_TICKETS_PER_ROUND: int = 5
LOTTERY_POOL_MAX_NUM: int = 20
LOTTERY_PICK_COUNT: int = 4

DEFAULT_LOTTERY_STATE: Dict[str, Any] = {
    "round": 1,
    "jackpot": 1000,
    "pool": 0,
    "tickets": [],
    "announce_channels": {},
    "last_draw": None,
    "history": [],
}


def _ensure_lottery_state(data: dict) -> dict:
    lot = data.get("lottery_state")
    if not isinstance(lot, dict):
        lot = copy.deepcopy(core.DEFAULT_CONFIG.get("lottery_state", DEFAULT_LOTTERY_STATE))
        data["lottery_state"] = lot
    else:
        for k, v in DEFAULT_LOTTERY_STATE.items():
            if k not in lot:
                lot[k] = copy.deepcopy(v) if isinstance(v, (dict, list)) else v
    return lot


def _validate_lottery_picks(picks: List[int]) -> Optional[List[int]]:
    if not isinstance(picks, (list, tuple)) or len(picks) != LOTTERY_PICK_COUNT:
        return None
    cleaned = []
    for n in picks:
        try:
            v = int(n)
        except (TypeError, ValueError):
            return None
        if not (1 <= v <= LOTTERY_POOL_MAX_NUM) or v in cleaned:
            return None
        cleaned.append(v)
    return sorted(cleaned)


def get_lottery_overview(user_id: int | str) -> Dict[str, Any]:
    data = core.get_cached_data_ro()
    lot = core.as_dict(data.get("lottery_state"))
    u_key = str(user_id)
    prof = core.safe_get_dict(data, "user_profiles", u_key)
    all_tickets = [t for t in (lot.get("tickets") or []) if isinstance(t, dict)]
    my_tickets = [t for t in all_tickets if str(t.get("user_id")) == u_key]
    return {
        "round": max(1, _safe_int(lot.get("round"), 1)),
        "jackpot": max(1000, _safe_int(lot.get("jackpot"), 1000)),
        "pool": 0,
        "total_tickets": len(all_tickets),
        "my_tickets": copy.deepcopy(my_tickets),
        "last_draw": copy.deepcopy(lot.get("last_draw")),
        "history": copy.deepcopy(lot.get("history") or []),
        "crystals": max(0, _safe_int(prof.get("crystals"), 0)),
    }


def buy_lottery_tickets(
    user_id: int | str,
    user_name: str,
    count: int = 1,
    manual_picks: Optional[List[int]] = None,
) -> Tuple[bool, str, List[Dict[str, Any]]]:
    """주간 무료 행운 추첨 응모권 발급 (재화 차감 없음 · 회차당 최대 5장 무료 응모)"""
    u_key = str(user_id)
    if manual_picks is not None:
        validated = _validate_lottery_picks(manual_picks)
        if not validated:
            return False, f"❌ 번호는 `1~{LOTTERY_POOL_MAX_NUM}` 사이의 **중복 없는 {LOTTERY_PICK_COUNT}개 숫자**여야 합니다. (예: `3 7 12 19`)", []
        qty = 1
    else:
        qty = max(1, min(LOTTERY_MAX_TICKETS_PER_ROUND, int(count)))
        validated = None

    with core._DATA_LOCK:
        data = core.load_data()
        core.ensure_user_profile(data, u_key, user_name)
        lot = _ensure_lottery_state(data)
        tickets = lot.setdefault("tickets", [])
        cur_user_cnt = sum(1 for t in tickets if isinstance(t, dict) and str(t.get("user_id")) == u_key)

        if cur_user_cnt + qty > LOTTERY_MAX_TICKETS_PER_ROUND:
            rem = max(0, LOTTERY_MAX_TICKETS_PER_ROUND - cur_user_cnt)
            return False, f"⚠️ 한 회차당 최대 `{LOTTERY_MAX_TICKETS_PER_ROUND}장`까지 무료 응모할 수 있습니다! (이번 회차 남은 무료 응모권: `{rem}장`)", []

        now_s = datetime.datetime.now(core.KST).strftime("%Y-%m-%d %H:%M")

        issued: List[Dict[str, Any]] = []
        for _ in range(qty):
            nums = validated if validated is not None else sorted(random.sample(range(1, LOTTERY_POOL_MAX_NUM + 1), LOTTERY_PICK_COUNT))
            entry = {
                "ticket_id": uuid.uuid4().hex[:8],
                "user_id": u_key,
                "user_name": user_name,
                "numbers": nums,
                "bought_at": now_s,
            }
            tickets.append(entry)
            issued.append(entry)

        core.save_data(data)
        num_lines = "\n".join(f"• `#{t['ticket_id']}` ➔ **`{', '.join(str(x) for x in t['numbers'])}`**" for t in issued[:5])
        return (
            True,
            (
                f"🎟️ **제 {lot['round']}회차 주간 무료 행운 추첨 {len(issued)}장 응모 완료!** *(무료 · 포인트 차감 없음)*\n"
                f"{num_lines}\n"
                f"• **1등 당첨 보너스:** **`{max(1000, _safe_int(lot.get('jackpot'), 1000)):,}💎`** · 내 응모 현황: `{cur_user_cnt + len(issued)}/{LOTTERY_MAX_TICKETS_PER_ROUND}장`"
            ),
            issued,
        )


def set_lottery_announce_channel(guild_id: int | str, channel_id: Optional[int]) -> None:
    with core._DATA_LOCK:
        data = core.load_data()
        lot = _ensure_lottery_state(data)
        ch_map = core.ensure_dict_path(lot, "announce_channels")
        g_key = str(guild_id or 0)
        if channel_id:
            ch_map[g_key] = int(channel_id)
        else:
            ch_map.pop(g_key, None)
        core.save_data(data)


def execute_lottery_draw(triggered_by: str = "auto", winning_override: Optional[List[int]] = None) -> Dict[str, Any]:
    """
    주간 무료 행운 추첨을 실행하고 당첨자에게 크리스탈을 즉시 지급합니다.
    1등 당첨자가 없으면 잭팟을 다음 회차로 이월합니다.
    """
    with core._DATA_LOCK:
        data = core.load_data()
        lot = _ensure_lottery_state(data)
        round_no = max(1, _safe_int(lot.get("round"), 1))
        jackpot = max(0, _safe_int(lot.get("jackpot"), 1000))
        pool = max(0, _safe_int(lot.get("pool"), 0))
        tickets = [t for t in (lot.get("tickets") or []) if isinstance(t, dict)]

        winning = _validate_lottery_picks(winning_override) if winning_override else None
        if winning is None:
            winning = sorted(random.sample(range(1, LOTTERY_POOL_MAX_NUM + 1), LOTTERY_PICK_COUNT))
        win_set = set(winning)

        rank1: List[Dict[str, Any]] = []
        rank2: List[Dict[str, Any]] = []
        rank3: List[Dict[str, Any]] = []
        for t in tickets:
            nums = set(int(x) for x in (t.get("numbers") or []) if str(x).isdigit())
            matched = len(nums & win_set)
            if matched == 4:
                rank1.append(t)
            elif matched == 3:
                rank2.append(t)
            elif matched == 2:
                rank3.append(t)

        total_prize_pot = max(1000, jackpot) + int(pool * 0.70)
        r1_each = (total_prize_pot // len(rank1)) if rank1 else 0
        r2_each = 500
        r3_each = 120

        payouts: Dict[str, Dict[str, Any]] = {}

        def _credit_winner(t: dict, rank: int, prize: int):
            uid = str(t.get("user_id") or "")
            if not uid or prize <= 0:
                return
            prof = core.ensure_user_profile(data, uid, str(t.get("user_name") or ""))
            prof["crystals"] = max(0, _safe_int(prof.get("crystals"), 0)) + prize
            if rank in (1, 2):
                owned = prof.setdefault("owned_titles", ["newbie"])
                if "jackpot_dreamer" not in owned:
                    owned.append("jackpot_dreamer")
            rec = payouts.setdefault(uid, {
                "user_id": uid,
                "user_name": str(t.get("user_name") or uid),
                "total_prize": 0,
                "best_rank": rank,
            })
            rec["total_prize"] += prize
            rec["best_rank"] = min(rec["best_rank"], rank)

        for t in rank1:
            _credit_winner(t, 1, r1_each)
        for t in rank2:
            _credit_winner(t, 2, r2_each)
        for t in rank3:
            _credit_winner(t, 3, r3_each)

        # 다음 회차 이월 잭팟 계산 (무료 응모라도 1등 미당첨 시 응모가 있었던 회차면 +200💎씩 최대 3,000💎까지 이월)
        if rank1:
            next_jackpot = 1000
            rolled_over = False
        else:
            rollover_step = 200 if len(tickets) > 0 else 0
            next_jackpot = min(3000, max(1000, jackpot + int(pool * 0.55) + rollover_step))
            rolled_over = True

        now_dt = datetime.datetime.now(core.KST)
        draw_record = {
            "round": round_no,
            "drawn_at": now_dt.strftime("%Y-%m-%d %H:%M"),
            "week_key": now_dt.strftime("%Y-W%W"),
            "winning_numbers": winning,
            "ticket_count": len(tickets),
            "total_pot": total_prize_pot,
            "rank1_count": len(rank1),
            "rank1_each": r1_each,
            "rank2_count": len(rank2),
            "rank2_each": r2_each,
            "rank3_count": len(rank3),
            "rank3_each": r3_each,
            "rolled_over": rolled_over,
            "next_jackpot": next_jackpot,
            "winners": sorted(payouts.values(), key=lambda x: -x["total_prize"])[:10],
            "triggered_by": triggered_by,
        }

        lot["round"] = round_no + 1
        lot["jackpot"] = next_jackpot
        lot["pool"] = 0
        lot["tickets"] = []
        lot["last_draw"] = copy.deepcopy(draw_record)
        hist = lot.setdefault("history", [])
        hist.insert(0, copy.deepcopy(draw_record))
        lot["history"] = hist[:10]
        announce_channels = copy.deepcopy(lot.get("announce_channels") or {})

        core.save_data(data)
        result = copy.deepcopy(draw_record)
        result["announce_channels"] = announce_channels
        return result


# ==========================================
# 4. 통합 자산/컬렉션 랭킹 집계
# ==========================================
def get_economy_leaderboard(guild_id: int | str) -> Dict[str, Any]:
    data = core.get_cached_data_ro()
    g_key = str(guild_id or 0)
    profiles = core.as_dict(data.get("user_profiles"))
    f_users = core.safe_get_dict(data, "fishing_users", core.GLOBAL_GACHA_BUCKET) or core.safe_get_dict(data, "fishing_users", g_key)

    rows: List[Dict[str, Any]] = []
    for uid_s, prof in profiles.items():
        if not isinstance(prof, dict):
            continue
        crystals = max(0, _safe_int(prof.get("crystals"), 0))
        fu = core.as_dict(f_users.get(uid_s))
        fgold = max(0, _safe_int(fu.get("gold"), 0))
        att_days = _safe_int(core.as_dict(prof.get("attendance")).get("total_days"), 0)
        if crystals == 0 and fgold == 0 and att_days == 0:
            continue
        tmeta = get_equipped_title_info(prof)
        uname = core.as_dict(prof.get("attendance")).get("user_name") or fu.get("name") or f"User({uid_s[:4]})"
        net_worth = crystals + int(fgold * 0.20)
        rows.append({
            "user_id": uid_s,
            "user_name": uname,
            "title_tag": tmeta["tag"],
            "title_emoji": tmeta["emoji"],
            "crystals": crystals,
            "fish_gold": fgold,
            "att_days": att_days,
            "net_worth": net_worth,
        })

    by_crystal = sorted(rows, key=lambda x: (-x["crystals"], -x["fish_gold"]))
    by_gold = sorted(rows, key=lambda x: (-x["fish_gold"], -x["crystals"]))
    by_total = sorted(rows, key=lambda x: (-x["net_worth"], -x["crystals"]))
    return {
        "by_crystal": by_crystal,
        "by_gold": by_gold,
        "by_total": by_total,
    }


# ==========================================
# 5. 통합 프로필 카드 고화질 PNG 렌더러
# ==========================================
_PROFILE_BG_LOCK = threading.Lock()
_PROFILE_BG_CACHE: Dict[Tuple[int, int, int, int, int], Any] = {}


def _get_profile_base_canvas(w: int, h: int, t_rgb: Tuple[int, int, int]):
    tr, tg, tb = int(t_rgb[0]), int(t_rgb[1]), int(t_rgb[2])
    key = (w, h, tr, tg, tb)
    with _PROFILE_BG_LOCK:
        base = _PROFILE_BG_CACHE.get(key)
        if base is not None:
            return base.copy()
    img = Image.new("RGBA", (w, h), (10, 14, 26, 255))
    draw = ImageDraw.Draw(img)
    for y in range(h):
        ratio = y / h
        r = int(11 + tr * 0.12 * (1.0 - ratio) + 14 * ratio)
        g = int(15 + tg * 0.13 * (1.0 - ratio) + 12 * ratio)
        b = int(28 + tb * 0.20 * (1.0 - ratio) + 32 * ratio)
        draw.line([(0, y), (w, y)], fill=(min(255, r), min(255, g), min(255, b), 255))

    # 외곽 네온 프레임 & 이중 글래스 보더
    draw.rounded_rectangle([12, 12, w - 12, h - 12], radius=26, outline=(tr, tg, tb, 225), width=4)
    draw.rounded_rectangle([22, 22, w - 22, h - 22], radius=20, outline=(255, 255, 255, 38), width=1)

    # 상단 헤더 글래스 패널
    draw.rounded_rectangle([34, 32, w - 34, 226], radius=20, fill=(18, 25, 45, 238), outline=(tr, tg, tb, 155), width=2)
    draw.rounded_rectangle([36, 34, w - 36, 40], radius=4, fill=(tr, tg, tb, 190))

    with _PROFILE_BG_LOCK:
        if len(_PROFILE_BG_CACHE) >= 32:
            _PROFILE_BG_CACHE.pop(next(iter(_PROFILE_BG_CACHE)), None)
        _PROFILE_BG_CACHE[key] = img
        return img.copy()


def _draw_progress_bar(
    draw: Any,
    x: int,
    y: int,
    w: int,
    h: int,
    ratio: float,
    fill_rgb: Tuple[int, int, int],
    bg_rgba: Tuple[int, int, int, int] = (10, 15, 28, 230),
) -> None:
    clamped = max(0.0, min(1.0, float(ratio)))
    r = max(3, h // 2)
    draw.rounded_rectangle([x, y, x + w, y + h], radius=r, fill=bg_rgba, outline=(255, 255, 255, 35), width=1)
    fill_w = int(round(w * clamped))
    if fill_w > 0:
        fill_w = max(h, min(w, fill_w))
        fr, fg, fb = fill_rgb
        draw.rounded_rectangle([x, y, x + fill_w, y + h], radius=r, fill=(fr, fg, fb, 240))


def _fit_text(draw: Any, text: str, font: Any, max_w: int) -> str:
    clean = core._sanitize_grid_text(text)
    if not font or not clean:
        return clean
    if draw.textbbox((0, 0), clean, font=font)[2] <= max_w:
        return clean
    base = clean
    cut = len(base)
    while cut > 4 and draw.textbbox((0, 0), clean, font=font)[2] > max_w:
        cut -= 1
        clean = base[:cut].rstrip() + "..."
    return clean


def _contrast_text_rgba(rgb: Tuple[int, int, int]) -> Tuple[int, int, int, int]:
    """배경 RGB의 상대 휘도에 따라 가독성 높은 전경 텍스트 색상을 반환합니다."""
    r, g, b = int(rgb[0]), int(rgb[1]), int(rgb[2])
    lum = 0.299 * r + 0.587 * g + 0.114 * b
    return (12, 16, 28, 255) if lum >= 145 else (255, 255, 255, 255)


def render_unified_profile_card_png(
    stats: Dict[str, Any],
    avatar_bytes: Optional[bytes] = None,
) -> Optional[io.BytesIO]:
    """4대 게임·출석·칭호·배지·진행률을 한 장에 시각화하는 1120×780 고화질 PNG 프로필 카드 생성."""
    if Image is None or ImageDraw is None:
        return None
    img = None
    try:
        w, h = 1120, 780
        theme_id = str(stats.get("profile_theme") or "default")
        theme_meta = stats.get("profile_theme_meta") or PROFILE_THEMES.get(theme_id, PROFILE_THEMES["default"])
        custom_rgb = stats.get("custom_bg_rgb")
        if isinstance(custom_rgb, (list, tuple)) and len(custom_rgb) == 3:
            t_rgb = custom_rgb
        elif theme_id != "default" and theme_meta.get("rgb"):
            t_rgb = theme_meta["rgb"]
        else:
            t_rgb = stats.get("title", {}).get("rgb", (56, 189, 248))
        tr, tg, tb = int(t_rgb[0]), int(t_rgb[1]), int(t_rgb[2])
        pill_fg = _contrast_text_rgba((tr, tg, tb))
        img = _get_profile_base_canvas(w, h, (tr, tg, tb))
        draw = ImageDraw.Draw(img)

        f_name = core._get_grid_font(33, bold=True)
        f_sub = core._get_grid_font(20, bold=True)
        f_card_title = core._get_grid_font(21, bold=True)
        f_body = core._get_grid_font(17, bold=False)
        f_sm_bold = core._get_grid_font(15, bold=True)
        f_sm = core._get_grid_font(14, bold=False)
        f_xs = core._get_grid_font(13, bold=True)

        # 1. 아바타 이중 링 + 티어 랭크 엠블럼
        ax, ay, ar = 116, 120, 60
        draw.ellipse([ax - ar - 7, ay - ar - 7, ax + ar + 7, ay + ar + 7], fill=(tr, tg, tb, 90))
        draw.ellipse([ax - ar - 4, ay - ar - 4, ax + ar + 4, ay + ar + 4], fill=(tr, tg, tb, 235))
        avatar_loaded = False
        if avatar_bytes:
            try:
                with Image.open(io.BytesIO(avatar_bytes)) as raw_av:
                    av_img = raw_av.convert("RGBA").resize((ar * 2, ar * 2), Image.Resampling.LANCZOS)
                mask = Image.new("L", (ar * 2, ar * 2), 0)
                ImageDraw.Draw(mask).ellipse([0, 0, ar * 2, ar * 2], fill=255)
                img.paste(av_img, (ax - ar, ay - ar), mask)
                av_img.close()
                mask.close()
                avatar_loaded = True
            except Exception:
                avatar_loaded = False

        if not avatar_loaded:
            draw.ellipse([ax - ar, ay - ar, ax + ar, ay + ar], fill=(28, 38, 68, 255))
            init_ch = core._sanitize_grid_text(str(stats.get("user_name") or "U")[:1]).upper() or "N"
            if f_name:
                ib = draw.textbbox((0, 0), init_ch, font=f_name)
                iw, ih = ib[2] - ib[0], ib[3] - ib[1]
                draw.text((ax - iw // 2, ay - ih // 2 - 4), init_ch, font=f_name, fill=(255, 255, 255, 255))

        tier_rank = str(stats.get("tier_rank") or "B")
        tier_lbl = core._sanitize_grid_text(f"RANK {tier_rank}")
        tw_box = draw.textbbox((0, 0), tier_lbl, font=f_xs) if f_xs else (0, 0, 64, 14)
        tw_w = (tw_box[2] - tw_box[0]) + 20
        draw.rounded_rectangle(
            [ax - tw_w // 2, ay + ar - 8, ax + tw_w // 2, ay + ar + 16],
            radius=10,
            fill=(14, 20, 38, 245),
            outline=(tr, tg, tb, 240),
            width=2,
        )
        draw.text((ax - (tw_box[2] - tw_box[0]) // 2, ay + ar - 4), tier_lbl, font=f_xs, fill=(250, 204, 21, 255))

        # 2. 상단 칭호 배지 · 최애(오시) · 파트너/랭크 칩
        hx = 202
        cur_x = hx
        title_tag = core._sanitize_grid_text(stats.get("title", {}).get("tag", "[새싹 여행자]"))
        tb_box = draw.textbbox((0, 0), title_tag, font=f_sm_bold) if f_sm_bold else (0, 0, 120, 18)
        pill_w = (tb_box[2] - tb_box[0]) + 22
        draw.rounded_rectangle([cur_x, 48, cur_x + pill_w, 76], radius=11, fill=(tr, tg, tb, 240))
        draw.text((cur_x + 11, 53), title_tag, font=f_sm_bold, fill=pill_fg)
        cur_x += pill_w + 8

        sek = stats["sekai"]
        oshi_name = str(sek.get("oshi") or "미설정")
        oshi_chip = _fit_text(draw, f"★ 최애: {oshi_name}", f_xs, 185)
        ob_box = draw.textbbox((0, 0), oshi_chip, font=f_xs) if f_xs else (0, 0, 100, 14)
        o_w = (ob_box[2] - ob_box[0]) + 18
        draw.rounded_rectangle([cur_x, 50, cur_x + o_w, 75], radius=10, fill=(30, 41, 68, 235), outline=(244, 114, 182, 180), width=1)
        draw.text((cur_x + 9, 54), oshi_chip, font=f_xs, fill=(251, 207, 232, 255))
        cur_x += o_w + 8

        partner_name = str(stats.get("partner_name") or "").strip()
        if partner_name and cur_x < 620:
            p_chip = _fit_text(draw, f"♥ 파트너: {partner_name}", f_xs, max(90, 710 - cur_x))
            pb_box = draw.textbbox((0, 0), p_chip, font=f_xs) if f_xs else (0, 0, 90, 14)
            p_w = (pb_box[2] - pb_box[0]) + 18
            draw.rounded_rectangle([cur_x, 50, cur_x + p_w, 75], radius=10, fill=(30, 41, 68, 235), outline=(251, 113, 133, 180), width=1)
            draw.text((cur_x + 9, 54), p_chip, font=f_xs, fill=(254, 205, 211, 255))

        # 3. 유저 이름 & 출석/목표/타인의 삶 요약
        uname_clean = _fit_text(draw, stats.get("user_name", "유저"), f_name, 510)
        draw.text((hx, 84), uname_clean, font=f_name, fill=(255, 255, 255, 255))

        ol_cnt = _safe_int(stats.get("other_life_endings"), 0)
        todo_cnt = _safe_int(stats.get("todo_total_done"), 0)
        att_meta = _fit_text(
            draw,
            f"출석 누적 {stats['att_total']:,}일 · 연속 {stats['att_streak']:,}일 (최고 {stats['att_max_streak']:,}일)  |  오늘목표 {todo_cnt:,}건  |  타인의 삶 {ol_cnt:,}종",
            f_sm,
            525,
        )
        draw.text((hx, 130), att_meta, font=f_sm, fill=(134, 239, 172, 245))

        # 4. 업적 프로그레스 바 + 보유 배지 칩 스트립
        ach = stats.get("achievements") or {}
        ach_u = _safe_int(ach.get("unlocked_count"), len(stats.get("badges") or []))
        ach_t = max(1, _safe_int(ach.get("total_count"), len(BADGE_CATALOG)))
        ach_pct = ach.get("completion_pct", round((ach_u / ach_t) * 100, 1))

        ach_lbl = core._sanitize_grid_text(f"업적 {ach_u}/{ach_t} ({ach_pct}%)")
        draw.text((hx, 158), ach_lbl, font=f_xs, fill=(191, 219, 254, 240))
        _draw_progress_bar(draw, hx + 135, 161, 380, 10, ach_u / ach_t, (tr, tg, tb))

        badges = stats.get("badges") or []
        bx = hx
        by = 184
        if badges:
            shown_badges = 0
            for idx_b, b in enumerate(badges):
                b_txt = _fit_text(draw, f"★ {b['name']}", f_xs, 135)
                bb = draw.textbbox((0, 0), b_txt, font=f_xs) if f_xs else (0, 0, 80, 13)
                bw = (bb[2] - bb[0]) + 16
                has_more = (idx_b + 1) < len(badges)
                limit_x = 686 if has_more else 736
                if bx + bw > limit_x:
                    break
                draw.rounded_rectangle([bx, by, bx + bw, by + 24], radius=8, fill=(24, 35, 62, 240), outline=(tr, tg, tb, 165), width=1)
                draw.text((bx + 8, by + 4), b_txt, font=f_xs, fill=(224, 242, 254, 250))
                bx += bw + 6
                shown_badges += 1
            rem_badges = len(badges) - shown_badges
            if rem_badges > 0 and bx + 36 <= 738:
                more_txt = f"+{rem_badges}"
                mb = draw.textbbox((0, 0), more_txt, font=f_xs) if f_xs else (0, 0, 22, 13)
                mw = max(36, (mb[2] - mb[0]) + 14)
                draw.rounded_rectangle([bx, by, bx + mw, by + 24], radius=8, fill=(tr, tg, tb, 225))
                draw.text((bx + (mw - (mb[2] - mb[0])) // 2, by + 4), more_txt, font=f_xs, fill=pill_fg)
        else:
            draw.text((hx, by + 3), core._sanitize_grid_text("획득한 업적 배지 없음 (출석·가챠·낚시·목표 달성 시 자동 해금)"), font=f_sm, fill=(148, 163, 184, 220))

        # 5. 우측 자산 요약 박스 3단 (크리스탈 / 낚시골드 / 통합 순자산)
        rx_box = 746
        rx_end = w - 50

        # (A) 크리스탈 카드 + 벡터 다이아몬드 아이콘
        draw.rounded_rectangle([rx_box, 46, rx_end, 102], radius=13, fill=(13, 20, 38, 242), outline=(56, 189, 248, 185), width=1)
        cx_i, cy_i = rx_box + 22, 74
        draw.polygon([(cx_i, cy_i - 12), (cx_i + 11, cy_i), (cx_i, cy_i + 12), (cx_i - 11, cy_i)], fill=(56, 189, 248, 245), outline=(186, 230, 253, 255))
        draw.text((rx_box + 42, 52), core._sanitize_grid_text("보유 크리스탈 (CRYSTAL)"), font=f_xs, fill=(147, 197, 253, 230))
        draw.text((rx_box + 42, 70), core._sanitize_grid_text(f"{stats['crystals']:,} CR"), font=f_sub, fill=(125, 211, 252, 255))

        # (B) 낚시 & 생활 골드 카드 + 벡터 코인 아이콘
        draw.rounded_rectangle([rx_box, 110, rx_end, 166], radius=13, fill=(13, 20, 38, 242), outline=(250, 204, 21, 185), width=1)
        gx_i, gy_i = rx_box + 22, 138
        draw.ellipse([gx_i - 11, gy_i - 11, gx_i + 11, gy_i + 11], fill=(250, 204, 21, 245), outline=(254, 240, 138, 255), width=2)
        draw.text((gx_i - 4, gy_i - 8), "G", font=f_xs, fill=(20, 24, 38, 255))
        draw.text((rx_box + 42, 116), core._sanitize_grid_text("낚시 & 생활 골드 (GOLD)"), font=f_xs, fill=(253, 230, 138, 230))
        draw.text((rx_box + 42, 134), core._sanitize_grid_text(f"{stats['fish_gold']:,} G"), font=f_sub, fill=(250, 204, 21, 255))

        # (C) 통합 순자산 & 보유 칭호 미니 바
        net_worth = _safe_int(stats.get("net_worth"), stats["crystals"] + int(stats["fish_gold"] * 0.20))
        owned_t_cnt = len(stats.get("owned_titles") or ["newbie"])
        draw.rounded_rectangle([rx_box, 174, rx_end, 212], radius=11, fill=(16, 24, 45, 240), outline=(tr, tg, tb, 145), width=1)
        nw_txt = _fit_text(draw, f"★ 순자산 {net_worth:,} CR  ·  칭호 {owned_t_cnt}/{len(TITLES)}종", f_sm_bold, rx_end - rx_box - 24)
        draw.text((rx_box + 14, 184), nw_txt, font=f_sm_bold, fill=(226, 232, 240, 245))

        # 6. 2×2 게임 패널 (실제 유저 데이터 + 헤더 우측 요약 칩 + 하단 미니 게이지 바)
        gen = stats["genshin"]
        hsr = stats["hsr"]
        fl = stats["fishing_life"]

        sek_rank = _safe_int(sek.get("player_rank"), 1)
        sek_pct = _safe_float(sek.get("collect_pct"), 0.0)
        sek_bday = _safe_int(sek.get("bday_count"), 0)
        sek_live = _safe_int(sek.get("live_best_score"), 0)
        sek_ms_bonus = _safe_int(sek.get("my_sekai_bonus"), 0)
        sek_line3_right = f"라이브 최고 {sek_live:,}점" if sek_live > 0 else f"마이세카이 +{sek_ms_bonus}CR/일"
        sekai_flag_line = (
            f"캐랭 깃발: {sek['rank_flag_line']}"
            if sek.get("rank_flag_line")
            else f"천장 배지: {sek.get('gacha_badges', 0):,}/200  |  보너스 게이지: {sek.get('bonus_gauge', 0)}/100pt"
        )

        gen_pity_c = _safe_int(gen.get("pity_char"), 0)
        gen_pity_w = _safe_int(gen.get("pity_weapon"), 0)
        gen_guar = "확정" if gen.get("guaranteed_char") else "반천장"
        gen_art_line = (
            f"최고 성유물: {gen['best_art']['name']} ({gen['best_art']['grade']} · CV {gen['best_art']['cv']})"
            if gen.get("best_art")
            else "최고 성유물: 비경 성유물 미보유"
        )
        gen_party = gen.get("party_names") or []
        gen_line4 = (
            f"4인 파티: {' · '.join(gen_party[:4])}"
            if gen_party
            else f"천장 스택: 캐릭터 {gen_pity_c}/90 ({gen_guar})  |  무기 {gen_pity_w}/80"
        )

        hsr_pity_c = _safe_int(hsr.get("pity_char"), 0)
        hsr_pity_l = _safe_int(hsr.get("pity_lc"), 0)
        hsr_std = min(300, _safe_int(hsr.get("standard_pulls"), 0))
        hsr_guar = "확정" if hsr.get("guaranteed_char") else "반천장"
        hsr_rel_line = (
            f"최고 유물: {hsr['best_relic']['name']} ({hsr['best_relic']['grade']} · RV {hsr['best_relic']['rv']})"
            if hsr.get("best_relic")
            else "최고 유물: 터널 유물 미보유"
        )
        hsr_party = hsr.get("party_names") or []
        hsr_line4 = (
            f"4인 편대: {' · '.join(hsr_party[:4])}"
            if hsr_party
            else f"천장 스택: 캐릭터 {hsr_pity_c}/90 ({hsr_guar})  |  광추 {hsr_pity_l}/80"
        )

        best_fish_line = (
            f"최장 대물: {fl['best_fish_name']} ({fl['best_fish_cm']:.1f} cm)"
            if fl.get("best_fish_cm", 0) > 0
            else "최장 대물: 아직 포획 기록 없음"
        )
        gf_lvl_val = _safe_int(fl.get("guild_farm_level"), 0)
        gf_txt = f"공동농장 Lv.{gf_lvl_val}" if gf_lvl_val > 0 else "공동농장 미개설"

        panels = [
            {
                "key": "sekai",
                "title": "프로세카 (Project SEKAI)",
                "badge": f"Rank.{sek_rank} · 도감 {sek_pct}%",
                "color": (56, 189, 248),
                "progress": min(1.0, (sek.get("bonus_gauge", 0) / 100.0) if sek.get("unique_cards", 0) == 0 else max(sek_pct / 100.0, (sek.get("bonus_gauge", 0) / 100.0))),
                "lines": [
                    f"누적 뽑기: {sek.get('total_pulls', 0):,}회  |  최애(오시): {sek['oshi']}",
                    f"보유 카드: {sek['unique_cards']:,}종  |  ★4: {sek['star4_count']:,}종  |  생일: {sek_bday:,}종",
                    f"5인 덱 종합력: {sek['deck_power']:,}  |  {sek_line3_right}",
                    sekai_flag_line,
                ],
            },
            {
                "key": "genshin",
                "title": "원신 (Genshin Impact)",
                "badge": f"천장 {gen_pity_c}/90 ({gen_guar})",
                "color": (250, 204, 21),
                "progress": gen_pity_c / 90.0,
                "lines": [
                    f"누적 기원: {gen['total_pulls']:,}회  |  보유 도감: {gen.get('unique_count', 0):,}종",
                    f"★5 보유: {gen['star5_count']:,}종  |  캐릭터 {gen_pity_c}/90 · 무기 {gen_pity_w}/80",
                    gen_art_line,
                    gen_line4,
                ],
            },
            {
                "key": "hsr",
                "title": "붕괴: 스타레일 (Star Rail)",
                "badge": f"천장 {hsr_pity_c}/90 · 상시 {hsr_std}/300",
                "color": (167, 139, 250),
                "progress": hsr_pity_c / 90.0,
                "lines": [
                    f"누적 워프: {hsr['total_pulls']:,}회  |  보유 도감: {hsr.get('unique_count', 0):,}종",
                    f"★5 보유: {hsr['star5_count']:,}종  |  캐릭터 {hsr_pity_c}/90 · 광추 {hsr_pity_l}/80",
                    hsr_rel_line,
                    hsr_line4,
                ],
            },
            {
                "key": "fishing",
                "title": "낚시 & 생활 라이프",
                "badge": f"낚시 Lv.{fl['level']} · 농장 Lv.{fl['farm_level']}",
                "color": (52, 211, 153),
                "progress": min(1.0, (fl["dex_owned"] / max(1, min(100, fl["dex_total"]))) if fl["dex_owned"] > 0 else (fl["level"] / 10.0)),
                "lines": [
                    f"누적 포획: {fl['catches']:,}마리  |  어류도감: {fl['dex_owned']:,} / {fl['dex_total']:,}종",
                    best_fish_line,
                    f"장비: {fl['rod_name']}  |  그물: {fl['net_name']}",
                    f"동반 펫: {fl['pet_label']}  |  개인농장 Lv.{fl['farm_level']} · {gf_txt}",
                ],
            },
        ]
        prim_g = str(stats.get("primary_game") or "sekai").strip().lower()
        if prim_g == "other_life":
            ol_cnt = _safe_int(stats.get("other_life_endings"), 0)
            ol_panel = {
                "key": "other_life",
                "title": "★ 타인의 삶 (대표)",
                "badge": f"엔딩 {ol_cnt:,}/1,000종",
                "color": (244, 114, 182),
                "progress": min(1.0, ol_cnt / 100.0),
                "lines": [
                    f"해금 엔딩 도감: {ol_cnt:,} / 1,000종",
                    f"출석 누적: {stats.get('att_total', 0):,}일  |  연속: {stats.get('att_streak', 0):,}일",
                    f"오늘목표 누적 완료: {stats.get('todo_total_done', 0):,}건",
                    "18챕터 인과 분기 · 6대 출신 · 20개 전공 스토리 시뮬레이션",
                ],
            }
            panels = [ol_panel] + panels[:3]
        elif prim_g in ("genshin", "hsr", "fishing"):
            hit = [p for p in panels if p["key"] == prim_g]
            rest = [p for p in panels if p["key"] != prim_g]
            if hit:
                hit[0]["title"] = f"★ {hit[0]['title']}"
                panels = hit + rest

        pw, ph = 516, 224
        positions = [(34, 244), (570, 244), (34, 486), (570, 486)]
        for idx, p_info in enumerate(panels):
            px, py = positions[idx]
            cr, cg, cb = p_info["color"]
            draw.rounded_rectangle([px, py, px + pw, py + ph], radius=18, fill=(16, 23, 42, 236), outline=(cr, cg, cb, 175), width=2)
            draw.rounded_rectangle([px + 14, py + 14, px + 22, py + 44], radius=4, fill=(cr, cg, cb, 255))

            # 우측 상단 패널 배지 폭 계산 후 좌측 타이틀과 겹치지 않게 맞춤
            p_badge = core._sanitize_grid_text(p_info.get("badge", ""))
            pb_w = 0
            if p_badge and f_xs:
                pb_b = draw.textbbox((0, 0), p_badge, font=f_xs)
                pb_w = (pb_b[2] - pb_b[0]) + 18
                draw.rounded_rectangle(
                    [px + pw - pb_w - 14, py + 15, px + pw - 14, py + 41],
                    radius=9,
                    fill=(11, 17, 32, 240),
                    outline=(cr, cg, cb, 160),
                    width=1,
                )
                draw.text((px + pw - pb_w - 5, py + 20), p_badge, font=f_xs, fill=(cr, cg, cb, 255))

            max_title_w = pw - 56 - (pb_w + 10 if pb_w else 0)
            p_title = _fit_text(draw, p_info["title"], f_card_title, max(120, max_title_w))
            draw.text((px + 32, py + 16), p_title, font=f_card_title, fill=(255, 255, 255, 255))

            draw.line([(px + 16, py + 52), (px + pw - 16, py + 52)], fill=(255, 255, 255, 32), width=1)

            for l_idx, raw_line in enumerate(p_info["lines"]):
                ly = py + 64 + l_idx * 32
                line_clean = _fit_text(draw, raw_line, f_body, pw - 36)
                draw.text((px + 18, ly), line_clean, font=f_body, fill=(226, 232, 240, 245))

            # 패널 하단 미니 게이지 바
            _draw_progress_bar(draw, px + 18, py + ph - 20, pw - 36, 7, p_info.get("progress", 0.0), (cr, cg, cb))

        # 7. 하단 푸터 (테마/커스텀 HEX 배너 & 일일 미션 패스 진행률 표시)
        now_str = datetime.datetime.now(core.KST).strftime("%Y-%m-%d %H:%M KST")
        mp = stats.get("daily_mission_pass") or {}
        mp_txt = f"일일패스 {mp.get('completed_count', 0)}/4 (스탬프 {mp.get('stamp_total', 0)})"
        custom_hex = str(stats.get("custom_bg_hex") or "").strip()
        theme_banner = f"CUSTOM {custom_hex}" if custom_hex else str(theme_meta.get("banner_tag") or "STANDARD SKY")
        footer_left = core._sanitize_grid_text(
            f"norosi Profile [{theme_banner}]  ·  RANK {tier_rank}  ·  업적 {ach_u}/{ach_t} ({ach_pct}%)  ·  {mp_txt}"
        )
        footer_right = core._sanitize_grid_text(f"Issued at {now_str}")
        draw.text((40, h - 42), footer_left, font=f_sm, fill=(148, 163, 184, 225))
        if f_sm:
            fr_box = draw.textbbox((0, 0), footer_right, font=f_sm)
            draw.text((w - 40 - (fr_box[2] - fr_box[0]), h - 42), footer_right, font=f_sm, fill=(148, 163, 184, 200))

        buf = io.BytesIO()
        img.save(buf, format="PNG", compress_level=1)
        buf.seek(0)
        return buf
    except Exception as e:
        print(f"⚠️ [economy_core] 프로필 카드 PNG 렌더링 예외: {e}", flush=True)
        return None
    finally:
        if img is not None:
            try:
                img.close()
            except Exception:
                pass


def render_proseka_custom_profile_png(
    stats: Dict[str, Any],
    rep_card: Optional[Dict[str, Any]] = None,
    card_img_bytes: Optional[bytes] = None,
) -> Optional[io.BytesIO]:
    """
    프로세카 '나만의 커스텀 프로필(커프)' 1040×560 고화질 PNG 합성기:
    - 좌측: 대표 카드(오시 또는 덱 리더) 일러스트 액자 + 레어도/속성/카드명 오버레이
    - 우측: 유저 닉네임 · 장착 칭호 · 오시 캐릭터 · 플레이어 랭크 · 캐랭 칭호 깃발 · 5인 덱 종합력 · 도감 수집률
    """
    if Image is None or ImageDraw is None:
        return None
    img = None
    try:
        w, h = 1040, 560
        theme_id = str(stats.get("profile_theme") or "default")
        theme_meta = stats.get("profile_theme_meta") or PROFILE_THEMES.get(theme_id, PROFILE_THEMES["default"])
        t_rgb = (
            stats.get("custom_bg_rgb")
            or (theme_meta.get("rgb") if theme_id != "default" else stats.get("title", {}).get("rgb", (56, 189, 248)))
        )
        tr, tg, tb = int(t_rgb[0]), int(t_rgb[1]), int(t_rgb[2])
        pill_fg = _contrast_text_rgba((tr, tg, tb))

        img = Image.new("RGBA", (w, h), (11, 16, 30, 255))
        draw = ImageDraw.Draw(img)
        for y in range(h):
            ratio = y / h
            r = int(12 + tr * 0.14 * (1.0 - ratio) + 15 * ratio)
            g = int(16 + tg * 0.15 * (1.0 - ratio) + 14 * ratio)
            b = int(30 + tb * 0.22 * (1.0 - ratio) + 34 * ratio)
            draw.line([(0, y), (w, y)], fill=(min(255, r), min(255, g), min(255, b), 255))

        draw.rounded_rectangle([10, 10, w - 10, h - 10], radius=24, outline=(tr, tg, tb, 230), width=4)
        draw.rounded_rectangle([20, 20, w - 20, h - 20], radius=18, outline=(255, 255, 255, 40), width=1)

        f_title = core._get_grid_font(30, bold=True)
        f_sec = core._get_grid_font(20, bold=True)
        f_body = core._get_grid_font(17, bold=False)
        f_sm_b = core._get_grid_font(15, bold=True)
        f_xs = core._get_grid_font(13, bold=True)

        # 좌측 대표 일러스트 액자 (460 x 476)
        lx, ly, lw, lh = 32, 34, 460, 476
        draw.rounded_rectangle([lx, ly, lx + lw, ly + lh], radius=18, fill=(18, 25, 46, 245), outline=(tr, tg, tb, 195), width=2)

        sek = stats.get("sekai") or {}
        card = rep_card or sek.get("rep_card")
        card_pasted = False
        if card_img_bytes:
            try:
                with Image.open(io.BytesIO(card_img_bytes)) as raw_c:
                    c_rgba = raw_c.convert("RGBA")
                    cw, ch = c_rgba.size
                    target_ratio = (lw - 16) / (lh - 16)
                    src_ratio = cw / max(1, ch)
                    if src_ratio > target_ratio:
                        new_w = int(ch * target_ratio)
                        left = (cw - new_w) // 2
                        c_crop = c_rgba.crop((left, 0, left + new_w, ch))
                    else:
                        new_h = int(cw / target_ratio)
                        top = (ch - new_h) // 2
                        c_crop = c_rgba.crop((0, top, cw, top + new_h))
                    c_resized = c_crop.resize((lw - 16, lh - 16), Image.Resampling.LANCZOS)
                mask = Image.new("L", (lw - 16, lh - 16), 0)
                ImageDraw.Draw(mask).rounded_rectangle([0, 0, lw - 17, lh - 17], radius=14, fill=255)
                img.paste(c_resized, (lx + 8, ly + 8), mask)
                c_resized.close()
                mask.close()
                card_pasted = True
            except Exception:
                card_pasted = False

        if not card_pasted:
            draw.rounded_rectangle([lx + 12, ly + 12, lx + lw - 12, ly + lh - 12], radius=14, fill=(24, 34, 62, 255))
            ph_txt = core._sanitize_grid_text("PROJECT SEKAI CUSTOM PROFILE")
            if f_sm_b:
                ph_b = draw.textbbox((0, 0), ph_txt, font=f_sm_b)
                ph_x = lx + (lw - (ph_b[2] - ph_b[0])) // 2
            else:
                ph_x = lx + 90
            draw.text((ph_x, ly + 195), ph_txt, font=f_sm_b, fill=(148, 163, 184, 220))

        # 좌측 하단 카드 정보 오버레이 바
        draw.rounded_rectangle([lx + 12, ly + lh - 86, lx + lw - 12, ly + lh - 12], radius=12, fill=(10, 15, 28, 225), outline=(tr, tg, tb, 160), width=1)
        if isinstance(card, dict):
            c_top = _fit_text(draw, f"{card.get('rarity_label', '★4')} · {card.get('limit_label', '통상')} · {card.get('unit', '세카이')}", f_xs, lw - 44)
            c_pre = str(card.get("prefix") or "").strip()
            c_chr = str(card.get("char_name") or "").strip()
            c_bot_raw = f"[{c_pre}] {c_chr}" if c_pre else (c_chr or "대표 카드")
            c_bot = _fit_text(draw, c_bot_raw, f_sec, lw - 44)
        else:
            c_top = core._sanitize_grid_text("대표 오시 카드 미설정")
            c_bot = _fit_text(draw, f"최애(오시): {sek.get('oshi', '미설정')}", f_sec, lw - 44)
        draw.text((lx + 24, ly + lh - 76), c_top, font=f_xs, fill=(250, 204, 21, 255))
        draw.text((lx + 24, ly + lh - 52), c_bot, font=f_sec, fill=(255, 255, 255, 255))

        # 우측 커스텀 프로필 명함 보드 (510, 34 ~ 1008, 510)
        rx, ry, rw, rh = 510, 34, 498, 476
        draw.rounded_rectangle([rx, ry, rx + rw, ry + rh], radius=18, fill=(16, 23, 42, 240), outline=(tr, tg, tb, 175), width=2)

        # 우측 상단: 헤더 태그 + 장착 칭호 + 플레이어 랭크
        t_tag = core._sanitize_grid_text(stats.get("title", {}).get("tag", "[새싹 여행자]"))
        tb_box = draw.textbbox((0, 0), t_tag, font=f_sm_b) if f_sm_b else (0, 0, 120, 16)
        pw_pill = (tb_box[2] - tb_box[0]) + 22
        draw.rounded_rectangle([rx + 22, ry + 20, rx + 22 + pw_pill, ry + 48], radius=10, fill=(tr, tg, tb, 240))
        draw.text((rx + 33, ry + 25), t_tag, font=f_sm_b, fill=pill_fg)

        pr_txt = core._sanitize_grid_text(f"PLAYER RANK.{sek.get('player_rank', 1)}")
        pr_box = draw.textbbox((0, 0), pr_txt, font=f_xs) if f_xs else (0, 0, 110, 14)
        pr_w = (pr_box[2] - pr_box[0]) + 20
        draw.rounded_rectangle([rx + rw - pr_w - 22, ry + 20, rx + rw - 22, ry + 48], radius=10, fill=(24, 35, 64, 245), outline=(56, 189, 248, 200), width=1)
        draw.text((rx + rw - pr_w - 12, ry + 26), pr_txt, font=f_xs, fill=(125, 211, 252, 255))

        uname = _fit_text(draw, stats.get("user_name", "유저"), f_title, rw - 44)
        draw.text((rx + 22, ry + 58), uname, font=f_title, fill=(255, 255, 255, 255))
        draw.line([(rx + 22, ry + 104), (rx + rw - 22, ry + 104)], fill=(255, 255, 255, 35), width=1)

        # 오시 & 캐랭 칭호 깃발 섹션
        oshi_str = _fit_text(draw, f"★ 최애(오시): {sek.get('oshi', '미설정')}", f_sec, rw - 44)
        draw.text((rx + 22, ry + 118), oshi_str, font=f_sec, fill=(244, 114, 182, 255))

        flags = sek.get("rank_flags") or []
        if flags:
            flag_str = " · ".join(f"[{f.get('title', '')}] (R.{f.get('current_rank', f.get('tier_rank', 5))})" for f in flags[:2])
        else:
            flag_str = "캐릭터 랭크 칭호 깃발 미장착 (Rank 5+ 해금)"
        draw.text((rx + 22, ry + 148), _fit_text(draw, f"깃발: {flag_str}", f_body, rw - 44), font=f_body, fill=(251, 207, 232, 240))

        # 핵심 스탯 2x2 그리드 카드
        stat_boxes = [
            ("5인 유닛 덱 종합력", f"{sek.get('deck_power', 0):,}", (52, 211, 153)),
            ("도감 수집률", f"{sek.get('collect_pct', 0):.1f}% ({sek.get('unique_cards', 0):,}종)", (56, 189, 248)),
            ("보유 ★4 / 생일 카드", f"★4 {sek.get('star4_count', 0)}종 · 생일 {sek.get('bday_count', 0)}종", (250, 204, 21)),
            ("세카이 라이브 최고점", f"{sek.get('live_best_score', 0):,} pt", (167, 139, 250)),
        ]
        bw_c, bh_c = 218, 78
        for idx, (st_lbl, st_val, st_rgb) in enumerate(stat_boxes):
            col = idx % 2
            row = idx // 2
            bx_c = rx + 22 + col * (bw_c + 18)
            by_c = ry + 188 + row * (bh_c + 14)
            sr, sg, sb = st_rgb
            draw.rounded_rectangle([bx_c, by_c, bx_c + bw_c, by_c + bh_c], radius=12, fill=(11, 17, 32, 242), outline=(sr, sg, sb, 175), width=1)
            draw.text((bx_c + 14, by_c + 12), core._sanitize_grid_text(st_lbl), font=f_xs, fill=(148, 163, 184, 235))
            draw.text((bx_c + 14, by_c + 36), _fit_text(draw, st_val, f_sec, bw_c - 24), font=f_sec, fill=(sr, sg, sb, 255))

        # 하단 대표 쇼케이스 & 출석 스트립
        draw.rounded_rectangle([rx + 22, ry + 382, rx + rw - 22, ry + 454], radius=12, fill=(12, 19, 36, 240), outline=(tr, tg, tb, 145), width=1)
        sc_line = _fit_text(draw, str(stats.get("showcase_summary") or "").replace("`", ""), f_sm_b, rw - 68)
        att_line = _fit_text(
            draw,
            f"출석 누적 {stats.get('att_total', 0):,}일 (연속 {stats.get('att_streak', 0):,}일)  ·  보유 {stats.get('crystals', 0):,} CR  ·  RANK {stats.get('tier_rank', 'B')}",
            f_body,
            rw - 68,
        )
        draw.text((rx + 34, ry + 394), sc_line, font=f_sm_b, fill=(224, 242, 254, 255))
        draw.text((rx + 34, ry + 422), att_line, font=f_body, fill=(134, 239, 172, 245))

        # 하단 푸터 (내부 프레임 540px 안쪽 518px에 정돈 배치)
        now_str = datetime.datetime.now(core.KST).strftime("%Y-%m-%d %H:%M KST")
        custom_hex = str(stats.get("custom_bg_hex") or "").strip()
        theme_label = f"커스텀 ({custom_hex})" if custom_hex else theme_meta.get("name", "기본 스카이 네온")
        footer_left = core._sanitize_grid_text(f"norosi Project SEKAI Custom Profile  ·  Theme: {theme_label}")
        footer_right = core._sanitize_grid_text(now_str)
        draw.text((34, 517), footer_left, font=f_xs, fill=(148, 163, 184, 220))
        if f_xs:
            fr_box = draw.textbbox((0, 0), footer_right, font=f_xs)
            draw.text((w - 34 - (fr_box[2] - fr_box[0]), 517), footer_right, font=f_xs, fill=(148, 163, 184, 200))

        buf = io.BytesIO()
        img.save(buf, format="PNG", compress_level=1)
        buf.seek(0)
        return buf
    except Exception as e:
        print(f"⚠️ [economy_core] 프세카 커스텀 프로필 PNG 생성 예외: {e}", flush=True)
        return None
    finally:
        if img is not None:
            try:
                img.close()
            except Exception:
                pass


async def build_proseka_custom_profile_bytes(
    user: Any,
    guild_id: int | str = 0,
    rep_card_override: Optional[Dict[str, Any]] = None,
) -> Tuple[Dict[str, Any], Optional[io.BytesIO]]:
    """유저의 프세카 대표 카드 이미지를 로드하여 커스텀 프로필 명함(PNG) 바이트 버퍼를 비동기로 생성합니다."""
    import asyncio

    uid = getattr(user, "id", 0)
    uname = getattr(user, "display_name", None) or getattr(user, "name", "유저")

    def _load_stats():
        with core._DATA_LOCK:
            data = core.load_data()
            st = collect_user_unified_stats(data, guild_id, uid, uname)
            if st["newly_unlocked_titles"]:
                core.save_data(data)
            return st

    stats = await asyncio.to_thread(_load_stats)
    card = rep_card_override or (stats.get("sekai") or {}).get("rep_card")
    card_bytes = None
    if isinstance(card, dict):
        try:
            mode = "after_training" if core.can_card_awaken(card) else "normal"
            card_bytes, _ = await asyncio.to_thread(core.fetch_proseka_card_image_bytes, card, mode)
            if not card_bytes:
                card_bytes, _ = await asyncio.to_thread(core.fetch_proseka_card_image_bytes, card, "normal")
        except Exception:
            card_bytes = None

    png_buf = await asyncio.to_thread(render_proseka_custom_profile_png, stats, card, card_bytes)
    return stats, png_buf


def evaluate_user_achievements(
    data: dict,
    guild_id: int | str,
    user_id: int | str,
    user_name: str = "",
) -> Dict[str, Any]:
    """유저의 13종 크로스 기능 업적·뱃지 달성 현황과 진행도를 반환합니다."""
    st = collect_user_unified_stats(data, guild_id, user_id, user_name)
    return st.get("achievements") or {
        "unlocked": [],
        "locked": [],
        "unlocked_count": 0,
        "total_count": len(BADGE_CATALOG),
        "completion_pct": 0.0,
        "badge_strip": "아직 해금된 뱃지 없음",
    }


async def build_unified_profile_card_bytes(
    user: Any,
    guild_id: int | str = 0,
    avatar_bytes: Optional[bytes] = None,
) -> Tuple[Dict[str, Any], Optional[io.BytesIO]]:
    """아바타 이미지 비동기 다운로드 후 통합 프로필 통계 + PNG 버퍼 반환."""
    import asyncio

    uid = getattr(user, "id", 0)
    uname = getattr(user, "display_name", None) or getattr(user, "name", "유저")

    def _collect():
        with core._DATA_LOCK:
            data = core.load_data()
            u_key = str(uid)
            had_prof = isinstance(core.safe_get_dict(data, "user_profiles").get(u_key), dict)
            had_titles = bool(core.safe_get_dict(data, "user_profiles", u_key).get("owned_titles")) if had_prof else False
            st = collect_user_unified_stats(data, guild_id, uid, uname)
            if not had_prof or not had_titles or st["newly_unlocked_titles"]:
                core.save_data(data)
            return st

    stats = await asyncio.to_thread(_collect)

    if avatar_bytes is None:
        disp_av = getattr(user, "display_avatar", None)
        if disp_av is not None and hasattr(disp_av, "read"):
            try:
                avatar_bytes = await asyncio.wait_for(disp_av.read(), timeout=2.5)
            except Exception:
                avatar_bytes = None
        if avatar_bytes is None:
            av_url = str(getattr(disp_av, "url", "") or "")
            if aiohttp is not None and av_url.startswith(("http://", "https://")) and "example.com" not in av_url:
                try:
                    if await asyncio.to_thread(core.is_safe_external_url, av_url):
                        max_avatar_bytes = 5 * 1024 * 1024
                        timeout = aiohttp.ClientTimeout(total=2.5)
                        async with aiohttp.ClientSession(timeout=timeout) as session:
                            async with session.get(av_url, allow_redirects=False) as resp:
                                if resp.status == 200:
                                    cl = resp.content_length
                                    if not cl or cl <= max_avatar_bytes:
                                        raw_av = await resp.content.read(max_avatar_bytes + 1)
                                        if len(raw_av) <= max_avatar_bytes:
                                            avatar_bytes = raw_av
                except Exception:
                    avatar_bytes = None

    png_buf = await asyncio.to_thread(render_unified_profile_card_png, stats, avatar_bytes)
    return stats, png_buf


# ==========================================
# 9. 프로필 카드 커스텀 (배경 색상 · 대표 게임 우선순위)
# ==========================================
PROFILE_CUSTOM_GRADIENTS: Dict[str, Dict[str, Any]] = {
    "auto": {"label": "🎨 테마/칭호 자동 (기본)", "hex": ""},
    "cyan": {"label": "💠 사이버 시안 (#38BDF8)", "hex": "#38BDF8"},
    "sakura": {"label": "🌸 사쿠라 핑크 (#F472B6)", "hex": "#F472B6"},
    "aurora": {"label": "🌌 오로라 퍼플 (#A78BFA)", "hex": "#A78BFA"},
    "emerald": {"label": "🌿 에메랄드 민트 (#34D399)", "hex": "#34D399"},
    "sunset": {"label": "🌅 선셋 코랄 (#FB7185)", "hex": "#FB7185"},
    "gold": {"label": "👑 로얄 골드 (#FACC15)", "hex": "#FACC15"},
    "crimson": {"label": "🔥 크림슨 루비 (#EF4444)", "hex": "#EF4444"},
    "indigo": {"label": "🌙 미드나잇 인디고 (#6366F1)", "hex": "#6366F1"},
}

PROFILE_PRIMARY_GAMES: Dict[str, Dict[str, str]] = {
    "sekai": {"label": "🎤 프로젝트 세카이 (기본)", "emoji": "🎤"},
    "genshin": {"label": "🌠 원신 (Genshin Impact)", "emoji": "🌠"},
    "hsr": {"label": "🚄 붕괴: 스타레일", "emoji": "🚄"},
    "fishing": {"label": "🎣 낚시 & 생활 라이프", "emoji": "🎣"},
    "other_life": {"label": "🌱 타인의 삶 (1,000종 엔딩)", "emoji": "🌱"},
}


def parse_hex_color(raw: str) -> Optional[Tuple[int, int, int]]:
    """'#RRGGBB' 또는 'RRGGBB' 문자열을 (R, G, B) 튜플로 파싱합니다."""
    s = str(raw or "").strip().lstrip("#")
    if len(s) != 6:
        return None
    try:
        return (int(s[0:2], 16), int(s[2:4], 16), int(s[4:6], 16))
    except ValueError:
        return None


def set_profile_card_custom(
    user_id: int | str,
    *,
    bg_hex: Optional[str] = None,
    primary_game: Optional[str] = None,
    user_name: str = "유저",
) -> Tuple[bool, str]:
    """유저 프로필 카드 PNG의 커스텀 배경 HEX 및 대표 게임 우선순위를 저장합니다."""
    u_key = str(user_id)
    if bg_hex is not None:
        clean_hex = str(bg_hex).strip()
        if clean_hex and parse_hex_color(clean_hex) is None:
            return False, "❌ 색상 코드는 `#38BDF8`처럼 6자리 HEX 코드로 입력해 주세요. (비우면 자동 색상)"
        norm_hex = f"#{clean_hex.lstrip('#').upper()}" if clean_hex else ""
    else:
        norm_hex = None

    if primary_game is not None and primary_game not in PROFILE_PRIMARY_GAMES:
        return False, "❌ 지원하지 않는 대표 게임 항목입니다."

    with core._DATA_LOCK:
        data = core.load_data()
        prof = core.ensure_user_profile(data, u_key, user_name)
        changed_parts: List[str] = []
        if norm_hex is not None:
            prof["profile_custom_bg_hex"] = norm_hex
            changed_parts.append(f"배경 색상: **`{norm_hex or '자동'}`**")
        if primary_game is not None:
            prof["profile_primary_game"] = primary_game
            changed_parts.append(f"대표 게임: **`{PROFILE_PRIMARY_GAMES[primary_game]['label']}`**")
        core.save_data(data)

    return True, "✅ 프로필 카드 커스텀 설정이 저장되었습니다! (" + " · ".join(changed_parts) + ")"


# ==========================================
# 10. 3대 가챠 통합 통계 리포트 (내 가챠 성적표)
# ==========================================
def _grade_luck(ratio: float, pulls: int) -> Tuple[str, str]:
    """기대 확률 대비 실측 비율로 운세 등급(SS~D)을 판정합니다."""
    if pulls < 10:
        return "🌱 측정 대기", "10회 이상 뽑으면 운세 등급이 산출됩니다"
    if ratio >= 1.65:
        return "🌈 SS · 전설의 비틱", "기대 확률을 압도하는 기적의 손길!"
    if ratio >= 1.25:
        return "✨ S · 황금 손", "평균보다 훨씬 잘 뽑는 행운아!"
    if ratio >= 0.90:
        return "⭐ A · 준수한 평균", "확률 법칙에 충실한 안정적 결과"
    if ratio >= 0.65:
        return "🌥️ B · 살짝 아쉬움", "곧 반등의 찬스가 찾아올 차례!"
    if ratio >= 0.40:
        return "🌧️ C · 천장 단골", "천장 스택이 든든하게 쌓이고 있어요"
    return "💀 D · 대폭사 생존자", "액땜 완료! 다음 픽업은 무조건 비틱!"


def build_gacha_report_stats(
    data: Dict[str, Any],
    guild_id: int | str,
    user_id: int | str,
    user_name: str = "유저",
) -> Dict[str, Any]:
    """프로세카 · 원신 · 스타레일 3대 가챠 시뮬레이션 통합 통계 리포트를 집계합니다."""
    u_key = str(user_id)

    # 1) 프로세카 (기준 ★4+생일 기대 확률 약 3.5%)
    ug = core.safe_get_dict(data, "gacha_users", core.GLOBAL_GACHA_BUCKET, u_key)
    sek_cards = [c for c in core.as_dict(ug.get("cards")).values() if isinstance(c, dict)]
    sek_pulls = core.get_proseka_user_total_pulls(ug)
    sek_top_copies = 0
    sek_top_unique = 0
    sek_most_dup = None
    for c in sek_cards:
        cnt = max(1, _safe_int(c.get("count"), 1))
        if c.get("rarity_type") in ("rarity_4", "rarity_birthday"):
            sek_top_unique += 1
            sek_top_copies += cnt
        if sek_most_dup is None or cnt > sek_most_dup[1]:
            c_name = f"{c.get('char_name', '')} [{c.get('prefix', '')}]".strip() or str(c.get("id", "카드"))
            sek_most_dup = (c_name, cnt)
    # 중복 카드 변환 후에도 누적 ★4 획득 수치가 깎이지 않도록 영구 카운터와 max 비교
    sek_top_copies = max(sek_top_copies, _safe_int(ug.get("star4_pulls"), 0))
    sek_rate = (sek_top_copies / sek_pulls * 100.0) if sek_pulls > 0 else 0.0
    sek_avg_pity = (sek_pulls / sek_top_copies) if sek_top_copies > 0 else 0.0
    sek_grade, sek_comment = _grade_luck(sek_rate / 3.5, sek_pulls)

    # 2) 원신 (기준 ★5 기대 확률 약 1.6% — 소프트 천장 포함 · 성유물 비경 횟수 제외)
    gi_u = core.safe_get_dict(data, "genshin_users", core.GLOBAL_GACHA_BUCKET, u_key)
    gi_items = [it for it in core.as_dict(gi_u.get("items")).values() if isinstance(it, dict)]
    gi_pulls = max(0, _safe_int(gi_u.get("total_pulls"), 0) - _safe_int(gi_u.get("artifact_pulls"), 0))
    gi_r5_copies = 0
    gi_r5_unique = 0
    gi_most_dup = None
    for it in gi_items:
        if it.get("kind") == "artifact":
            continue
        cnt = max(1, _safe_int(it.get("count"), 1))
        if _safe_int(it.get("rank", it.get("rarity")), 0) == 5:
            gi_r5_unique += 1
            gi_r5_copies += cnt
        if gi_most_dup is None or cnt > gi_most_dup[1]:
            gi_most_dup = (str(it.get("name") or "아이템"), cnt)
    if "gacha_5star_count" in gi_u:
        gi_r5_copies = max(0, _safe_int(gi_u.get("gacha_5star_count"), 0))
    gi_rate = (gi_r5_copies / gi_pulls * 100.0) if gi_pulls > 0 else 0.0
    gi_avg_pity = (gi_pulls / gi_r5_copies) if gi_r5_copies > 0 else 0.0
    gi_grade, gi_comment = _grade_luck(gi_rate / 1.6, gi_pulls)

    # 3) 스타레일 (기준 ★5 기대 확률 약 1.6% · 유물 터널 횟수 제외)
    hsr_u = core.safe_get_dict(data, "hsr_users", core.GLOBAL_GACHA_BUCKET, u_key)
    hsr_items = [it for it in core.as_dict(hsr_u.get("items")).values() if isinstance(it, dict)]
    hsr_pulls = max(0, _safe_int(hsr_u.get("total_pulls"), 0) - _safe_int(hsr_u.get("relic_pulls"), 0))
    hsr_r5_copies = 0
    hsr_r5_unique = 0
    hsr_most_dup = None
    for it in hsr_items:
        if it.get("kind") == "relic":
            continue
        cnt = max(1, _safe_int(it.get("count"), 1))
        if _safe_int(it.get("rank", it.get("rarity")), 0) == 5:
            hsr_r5_unique += 1
            hsr_r5_copies += cnt
        if hsr_most_dup is None or cnt > hsr_most_dup[1]:
            hsr_most_dup = (str(it.get("name") or "아이템"), cnt)
    if "gacha_5star_count" in hsr_u:
        hsr_r5_copies = max(0, _safe_int(hsr_u.get("gacha_5star_count"), 0))
    hsr_rate = (hsr_r5_copies / hsr_pulls * 100.0) if hsr_pulls > 0 else 0.0
    hsr_avg_pity = (hsr_pulls / hsr_r5_copies) if hsr_r5_copies > 0 else 0.0
    hsr_grade, hsr_comment = _grade_luck(hsr_rate / 1.6, hsr_pulls)

    total_pulls = sek_pulls + gi_pulls + hsr_pulls
    weighted_ratios = []
    if sek_pulls >= 10:
        weighted_ratios.append((sek_rate / 3.5) * sek_pulls)
    if gi_pulls >= 10:
        weighted_ratios.append((gi_rate / 1.6) * gi_pulls)
    if hsr_pulls >= 10:
        weighted_ratios.append((hsr_rate / 1.6) * hsr_pulls)
    denom = sum(p for p in (sek_pulls, gi_pulls, hsr_pulls) if p >= 10)
    overall_ratio = (sum(weighted_ratios) / denom) if denom > 0 else 0.0
    overall_grade, overall_comment = _grade_luck(overall_ratio, denom)

    return {
        "user_name": user_name,
        "total_pulls": total_pulls,
        "overall_grade": overall_grade,
        "overall_comment": overall_comment,
        "sekai": {
            "pulls": sek_pulls,
            "top_copies": sek_top_copies,
            "top_unique": sek_top_unique,
            "rate": sek_rate,
            "avg_pity": sek_avg_pity,
            "most_dup": sek_most_dup,
            "grade": sek_grade,
            "comment": sek_comment,
            "pity_badges": _safe_int(ug.get("gacha_badges"), 0),
        },
        "genshin": {
            "pulls": gi_pulls,
            "top_copies": gi_r5_copies,
            "top_unique": gi_r5_unique,
            "rate": gi_rate,
            "avg_pity": gi_avg_pity,
            "most_dup": gi_most_dup,
            "grade": gi_grade,
            "comment": gi_comment,
            "pity_cur": _safe_int(gi_u.get("pity_char"), 0),
        },
        "hsr": {
            "pulls": hsr_pulls,
            "top_copies": hsr_r5_copies,
            "top_unique": hsr_r5_unique,
            "rate": hsr_rate,
            "avg_pity": hsr_avg_pity,
            "most_dup": hsr_most_dup,
            "grade": hsr_grade,
            "comment": hsr_comment,
            "pity_cur": _safe_int(hsr_u.get("pity_char"), 0),
        },
    }

