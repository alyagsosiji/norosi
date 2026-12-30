"""
routine_core.py — 통합 일일 루틴 · 주간 미션 · 크리스탈⇄골드 환전소 ·
파트너 농장 시너지 · 통합 수집품 쇼케이스 · 즉석 미니 대전(주사위/초성퀴즈) 코어 엔진
"""

from __future__ import annotations

import datetime
import random
import time
from typing import Any, Dict, List, Optional, Tuple

import core
import fishing_core
import life_core

# ==========================================
# 상수 & 밸런스 설정
# ==========================================
DAILY_ROUTINE_MIN_COMPLETE = 3
DAILY_ROUTINE_BONUS_CRYSTALS = 150
DAILY_ROUTINE_BONUS_GOLD = 300

EXCHANGE_DAILY_LIMIT = 3
EXCHANGE_GOLD_TO_CRYSTAL_COST = 500
EXCHANGE_GOLD_TO_CRYSTAL_GAIN = 100
EXCHANGE_CRYSTAL_TO_GOLD_COST = 100
EXCHANGE_CRYSTAL_TO_GOLD_GAIN = 450

PARTNER_WATER_BONUS_CRYSTALS = 50
PARTNER_WATER_BONUS_GOLD = 100

CHOSUNG_DAILY_REWARD_CAP = 10
CHOSUNG_REWARD_CRYSTALS = 30

# ==========================================
# 초성 퀴즈 단어 DB (카테고리별 72종)
# ==========================================
CHOSUNG_WORDS: List[Tuple[str, str]] = [
    # 게임 / 서브컬처
    ("프로세카", "하츠네 미쿠"), ("프로세카", "원더랜즈 쇼타임"), ("프로세카", "나이트코드"),
    ("프로세카", "비비드 배드 스쿼드"), ("프로세카", "모어 모어 점프"), ("프로세카", "레오니드"),
    ("프로세카", "마스터 랭크"), ("프로세카", "버추얼 싱어"), ("프로세카", "컬러풀 페스"),
    ("원신", "몬드성"), ("원신", "리월항"), ("원신", "이나즈마"), ("원신", "수메르"),
    ("원신", "폰타인"), ("원신", "나타"), ("원신", "신의 궤도"), ("원신", "성유물"),
    ("스타레일", "은하열차"), ("스타레일", "야릴로"), ("스타레일", "선주 나부"),
    ("스타레일", "페나코니"), ("스타레일", "개척자"), ("스타레일", "시뮬레이션 우주"),
    # 음식
    ("음식", "김치찌개"), ("음식", "떡볶이"), ("음식", "삼겹살"), ("음식", "치킨무"),
    ("음식", "불고기"), ("음식", "된장찌개"), ("음식", "비빔밥"), ("음식", "짜장면"),
    ("음식", "탕수육"), ("음식", "돈가스"), ("음식", "아메리카노"), ("음식", "마라탕"),
    ("음식", "크루아상"), ("음식", "타코야키"), ("음식", "오므라이스"), ("음식", "비빔국수"),
    # 일상 / 사물
    ("일상", "스마트폰"), ("일상", "무선이어폰"), ("일상", "보조배터리"), ("일상", "기계식키보드"),
    ("일상", "아이스팩"), ("일상", "알람시계"), ("일상", "텀블러"), ("일상", "지하철역"),
    ("일상", "편의점"), ("일상", "도서관"), ("일상", "우산꽂이"), ("일상", "노트북"),
    # 자연 / 동물
    ("자연·동물", "고래상어"), ("자연·동물", "북극곰"), ("자연·동물", "레서판다"),
    ("자연·동물", "해바라기"), ("자연·동물", "은하수"), ("자연·동물", "오로라"),
    ("자연·동물", "사막여우"), ("자연·동물", "황제펭귄"), ("자연·동물", "무지개"),
    # 취미 / 문화
    ("문화·취미", "플레이리스트"), ("문화·취미", "콘서트홀"), ("문화·취미", "사진작가"),
    ("문화·취미", "보드게임"), ("문화·취미", "타임캡슐"), ("문화·취미", "마라톤"),
    ("문화·취미", "웹소설"), ("문화·취미", "애니메이션"), ("문화·취미", "미니게임"),
    ("문화·취미", "수족관"), ("문화·취미", "낚시터"), ("문화·취미", "공동농장"),
]

_CHOSUNG_LIST = [
    "ㄱ", "ㄲ", "ㄴ", "ㄷ", "ㄸ", "ㄹ", "ㅁ", "ㅂ", "ㅃ", "ㅅ",
    "ㅆ", "ㅇ", "ㅈ", "ㅉ", "ㅊ", "ㅋ", "ㅌ", "ㅍ", "ㅎ",
]


def extract_chosung(text: str) -> str:
    """한글 문자열에서 초성을 추출합니다 (공백 유지)."""
    out: List[str] = []
    for ch in text:
        code = ord(ch)
        if 0xAC00 <= code <= 0xD7A3:
            idx = (code - 0xAC00) // 588
            out.append(_CHOSUNG_LIST[idx])
        elif ch == " ":
            out.append(" ")
        else:
            out.append(ch)
    return "".join(out)


def pick_chosung_question(exclude: Optional[set] = None) -> Dict[str, str]:
    pool = [item for item in CHOSUNG_WORDS if not exclude or item[1] not in exclude]
    if not pool:
        pool = CHOSUNG_WORDS
    cat, answer = random.choice(pool)
    return {
        "category": cat,
        "answer": answer,
        "chosung": extract_chosung(answer),
        "length": str(len(answer.replace(" ", ""))),
    }


def get_kst_week_key(now: Optional[datetime.datetime] = None) -> str:
    dt = now or datetime.datetime.now(core.KST)
    iso = dt.isocalendar()
    return f"{iso.year}-W{iso.week:02d}"


def _get_kst_week_dates(now: Optional[datetime.datetime] = None) -> List[str]:
    dt = now or datetime.datetime.now(core.KST)
    monday = dt - datetime.timedelta(days=dt.weekday())
    return [(monday + datetime.timedelta(days=i)).strftime("%Y-%m-%d") for i in range(7)]


def _ensure_routine_bucket(profile: dict) -> dict:
    rb = profile.get("routine_state")
    if not isinstance(rb, dict):
        rb = {}
        profile["routine_state"] = rb
    return rb


def record_weekly_activity(data: dict, user_id: int, user_name: str, key: str, delta: int = 1) -> None:
    """주간 미션 활동 카운터를 누적합니다 (이미 로드된 data 딕셔너리 내부 갱신)."""
    prof = core.ensure_user_profile(data, user_id, user_name)
    rb = _ensure_routine_bucket(prof)
    wk = get_kst_week_key()
    wmap = rb.setdefault("weekly", {})
    wcur = wmap.setdefault(wk, {"claimed": [], "counts": {}})
    counts = wcur.setdefault("counts", {})
    counts[key] = int(counts.get(key, 0) or 0) + int(delta)


# ==========================================
# 1. 오늘의 일일 루틴 통합 상태 & 일괄 수령
# ==========================================
def get_daily_routine_status(
    guild_id: int,
    user_id: int,
    user_name: str = "유저",
    data: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    with core._DATA_LOCK:
        d = data if isinstance(data, dict) else core.get_cached_data()
        today = core.get_today_str()
        g_key = str(guild_id or 0)
        u_key = str(user_id)
        now_ts = time.time()

        prof = core.ensure_user_profile(d, user_id, user_name)
        rb = _ensure_routine_bucket(prof)
        data = d

        # 1) 출석체크
        g_att = core.safe_get_dict(data, "guild_attendance", g_key, u_key) if guild_id else core.as_dict(prof.get("attendance"))
        att_done = (g_att.get("last_date") == today)
        att_streak = int(g_att.get("streak", 0) or 0)

        # 2) 낚시 일일 의뢰
        fu = fishing_core.ensure_fishing_user(data, guild_id, user_id, user_name)
        dq = core.as_dict(fu.get("daily_quests"))
        q_items = [q for q in (dq.get("items") or []) if isinstance(q, dict)]
        q_claimed = sum(1 for q in q_items if q.get("claimed"))
        q_claimable = sum(1 for q in q_items if not q.get("claimed") and int(q.get("progress", 0) or 0) >= int(q.get("target", 1) or 1))
        q_done = (len(q_items) > 0 and (q_claimed + q_claimable) >= len(q_items))

        # 3) 개인 농장
        lu = life_core.ensure_life_user(data, guild_id, user_id, user_name)
        plots = [p for p in (lu.get("plots") or []) if isinstance(p, dict)]
        farm_ready = sum(1 for p in plots if p.get("seed_id") and float(p.get("ready_at", 0) or 0) <= now_ts)
        farm_growing = sum(1 for p in plots if p.get("seed_id") and float(p.get("ready_at", 0) or 0) > now_ts)
        farm_need_water = sum(1 for p in plots if p.get("seed_id") and float(p.get("ready_at", 0) or 0) > now_ts and not p.get("watered"))
        farm_done = (farm_growing > 0 and farm_ready == 0 and farm_need_water == 0)

        # 4) 서버 공동농장 일일 배당금 (글로벌 일일 1회 상한 포함)
        gf = life_core.ensure_guild_farm(data, guild_id)
        gf_claimed = bool(core.as_dict(core.as_dict(gf.get("daily_claimed")).get(today)).get(u_key)) or (prof.get("guild_farm_daily_claimed_date") == today)
        gf_can_claim = (not gf_claimed) and (int(gf.get("exp", 0) or 0) > 0 or int(gf.get("level", 1) or 1) > 1)

        # 5) 프로세카 일일 운명 다시뽑기
        ug = core.safe_get_dict(data, "gacha_users", core.GLOBAL_GACHA_BUCKET, u_key)
        destiny_done = (ug.get("last_destiny_date") == today or ug.get("destiny_reroll_date") == today)

        # 6) 오늘의 목표 잔디
        todo = core.ensure_user_todo_today(prof)
        t_list = [t for t in (todo.get("tasks") or []) if isinstance(t, dict)]
        t_done_cnt = sum(1 for t in t_list if t.get("done"))
        t_done = (len(t_list) > 0 and t_done_cnt >= len(t_list))

        # 7) 파트너 농장 물주기 여부
        partner_id = prof.get("partner_id")
        partner_watered = (rb.get("last_partner_water_date") == today)
        bonus_claimed = (rb.get("last_daily_bonus_date") == today)
        crystals_val = int(prof.get("crystals", 0) or 0)
        gold_val = int(fu.get("gold", 0) or 0)

    items = [
        {
            "key": "attendance",
            "emoji": "📅",
            "name": "일일 출석체크",
            "done": att_done,
            "detail": f"완료 (연속 {att_streak}일 🔥)" if att_done else "미완료 — 지금 출석하고 크리스탈 받기!",
            "claimable": False,
        },
        {
            "key": "fishing_quest",
            "emoji": "🎣",
            "name": "낚시 일일 의뢰 (3종)",
            "done": q_done,
            "detail": (
                f"🎁 수령 가능 {q_claimable}건!" if q_claimable > 0
                else (f"전체 완료 ({q_claimed}/{len(q_items)})" if q_done else f"진행 중 ({q_claimed}/{len(q_items)} 수령)")
            ),
            "claimable": q_claimable > 0,
        },
        {
            "key": "personal_farm",
            "emoji": "🌾",
            "name": "개인 농장 관리",
            "done": farm_done,
            "detail": (
                f"🧺 수확 가능 {farm_ready}칸" + (f" · 💧물 필요 {farm_need_water}칸" if farm_need_water else "")
                if farm_ready > 0
                else (f"💧 물주기 필요 {farm_need_water}칸" if farm_need_water > 0 else (f"🌱 성장 중 {farm_growing}칸 (관리 완료)" if farm_growing > 0 else "🟫 빈 밭 — 씨앗을 심어보세요"))
            ),
            "claimable": farm_ready > 0 or farm_need_water > 0,
        },
        {
            "key": "guild_farm",
            "emoji": "🏡",
            "name": "서버 공동농장 배당금",
            "done": gf_claimed,
            "detail": "오늘 배당금 수령 완료" if gf_claimed else ("🎁 오늘 배당금 수령 가능!" if gf_can_claim else "공동농장에 물주기로 첫 기여 필요"),
            "claimable": gf_can_claim,
        },
        {
            "key": "sekai_destiny",
            "emoji": "🔮",
            "name": "프로세카 일일 운명 뽑기",
            "done": destiny_done,
            "detail": "오늘 1회 사용 완료" if destiny_done else "미사용 (1일 1회 · 3세트 중 택1)",
            "claimable": False,
        },
        {
            "key": "todo",
            "emoji": "🌱",
            "name": "오늘의 목표 & 잔디",
            "done": t_done,
            "detail": f"목표 완료 ({t_done_cnt}/{len(t_list)})" if t_list else "등록된 목표 없음",
            "claimable": False,
        },
    ]

    completed_cnt = sum(1 for it in items if it["done"])
    bonus_eligible = (completed_cnt >= DAILY_ROUTINE_MIN_COMPLETE) and (not bonus_claimed)

    return {
        "today": today,
        "user_name": user_name,
        "crystals": crystals_val,
        "gold": gold_val,
        "items": items,
        "completed_cnt": completed_cnt,
        "total_cnt": len(items),
        "bonus_claimed": bonus_claimed,
        "bonus_eligible": bonus_eligible,
        "partner_id": partner_id,
        "partner_watered": partner_watered,
    }


def bulk_claim_daily_rewards(guild_id: int, user_id: int, user_name: str = "유저") -> Tuple[bool, List[str]]:
    """현재 즉시 수령 가능한 보상(낚시 의뢰 + 농장 수확/물주기 + 공동농장 배당금 + 일일 루틴 완주 보너스)을 한 번에 처리합니다."""
    logs: List[str] = []

    # 1) 낚시 완료 의뢰 일괄 수령
    q_ok, q_msg, q_gold, q_cry = fishing_core.claim_all_completed_quests(guild_id, user_id, user_name)
    if q_ok:
        logs.append(f"🎣 낚시 의뢰 보상: `+{q_gold:,}🪙` `+{q_cry:,}💎`")

    # 2) 개인 농장 수확 + 물주기
    h_ok, h_msg, _ = life_core.harvest_plots(guild_id, user_id, user_name)
    if h_ok:
        logs.append(f"🌾 개인 농장: {h_msg}")
    w_ok, w_msg = life_core.water_farm_plot(guild_id, user_id, None, user_name)
    if w_ok:
        logs.append(f"💧 개인 농장: {w_msg}")

    # 3) 서버 공동농장 배당금 수령
    gf_ok, gf_msg = life_core.claim_community_farm_daily(guild_id, user_id, user_name)
    if gf_ok:
        logs.append(f"🏡 공동농장: {gf_msg}")

    # 4) 일일 루틴 완주 보너스 (3개 이상 완료 시 1일 1회)
    st = get_daily_routine_status(guild_id, user_id, user_name)
    if st["bonus_eligible"]:
        with core._DATA_LOCK:
            data = core.load_data()
            prof = core.ensure_user_profile(data, user_id, user_name)
            fu = fishing_core.ensure_fishing_user(data, guild_id, user_id, user_name)
            rb = _ensure_routine_bucket(prof)
            today = core.get_today_str()
            if rb.get("last_daily_bonus_date") != today:
                rb["last_daily_bonus_date"] = today
                prof["crystals"] = int(prof.get("crystals", 0) or 0) + DAILY_ROUTINE_BONUS_CRYSTALS
                fu["gold"] = int(fu.get("gold", 0) or 0) + DAILY_ROUTINE_BONUS_GOLD
                record_weekly_activity(data, user_id, user_name, "daily_bonus", 1)
                core.save_data(data)
                logs.append(
                    f"☀️ **일일 루틴 완주 보너스({st['completed_cnt']}/{st['total_cnt']}):** "
                    f"`+{DAILY_ROUTINE_BONUS_CRYSTALS:,}💎` `+{DAILY_ROUTINE_BONUS_GOLD:,}🪙`"
                )

    if not logs:
        return False, ["ℹ️ 현재 즉시 수령하거나 처리할 일일 보상이 없습니다. (출석·낚시·농장 활동 후 다시 눌러주세요!)"]
    return True, logs


# ==========================================
# 2. 크리스탈 ⇄ 낚시 골드 환전소 (일일 한도)
# ==========================================
def get_exchange_state(
    guild_id: int,
    user_id: int,
    user_name: str = "유저",
    data: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    with core._DATA_LOCK:
        d = data if isinstance(data, dict) else core.get_cached_data()
        today = core.get_today_str()
        prof = core.ensure_user_profile(d, user_id, user_name)
        fu = fishing_core.ensure_fishing_user(d, guild_id, user_id, user_name)
        rb = _ensure_routine_bucket(prof)
        ex = rb.get("exchange")
        if not isinstance(ex, dict) or ex.get("date") != today:
            ex = {"date": today, "g2c": 0, "c2g": 0}
        return {
            "today": today,
            "crystals": int(prof.get("crystals", 0) or 0),
            "gold": int(fu.get("gold", 0) or 0),
            "g2c_used": int(ex.get("g2c", 0) or 0),
            "c2g_used": int(ex.get("c2g", 0) or 0),
            "limit": EXCHANGE_DAILY_LIMIT,
        }


def exchange_currency(guild_id: int, user_id: int, direction: str, user_name: str = "유저") -> Tuple[bool, str]:
    """direction: 'gold_to_crystal' | 'crystal_to_gold'"""
    with core._DATA_LOCK:
        data = core.load_data()
        today = core.get_today_str()
        prof = core.ensure_user_profile(data, user_id, user_name)
        fu = fishing_core.ensure_fishing_user(data, guild_id, user_id, user_name)
        rb = _ensure_routine_bucket(prof)
        ex = rb.get("exchange")
        if not isinstance(ex, dict) or ex.get("date") != today:
            ex = {"date": today, "g2c": 0, "c2g": 0}
            rb["exchange"] = ex

        crystals = int(prof.get("crystals", 0) or 0)
        gold = int(fu.get("gold", 0) or 0)

        if direction == "gold_to_crystal":
            if int(ex.get("g2c", 0) or 0) >= EXCHANGE_DAILY_LIMIT:
                return False, f"⏳ 오늘 **골드 ➔ 크리스탈** 환전 한도(`{EXCHANGE_DAILY_LIMIT}회`)를 모두 사용했습니다. 내일 자정(KST)에 초기화됩니다."
            if gold < EXCHANGE_GOLD_TO_CRYSTAL_COST:
                return False, f"❌ 낚시 골드가 부족합니다. (필요 `{EXCHANGE_GOLD_TO_CRYSTAL_COST:,}🪙` · 보유 `{gold:,}🪙`)"
            fu["gold"] = gold - EXCHANGE_GOLD_TO_CRYSTAL_COST
            prof["crystals"] = crystals + EXCHANGE_GOLD_TO_CRYSTAL_GAIN
            ex["g2c"] = int(ex.get("g2c", 0) or 0) + 1
            record_weekly_activity(data, user_id, user_name, "exchange", 1)
            core.save_data(data)
            return True, (
                f"✅ 환전 완료! **`{EXCHANGE_GOLD_TO_CRYSTAL_COST:,}🪙`** ➔ **`+{EXCHANGE_GOLD_TO_CRYSTAL_GAIN:,}💎`** "
                f"(잔액: `{fu['gold']:,}🪙` · `{prof['crystals']:,}💎` · 오늘 `{ex['g2c']}/{EXCHANGE_DAILY_LIMIT}회`)"
            )

        if direction == "crystal_to_gold":
            if int(ex.get("c2g", 0) or 0) >= EXCHANGE_DAILY_LIMIT:
                return False, f"⏳ 오늘 **크리스탈 ➔ 골드** 환전 한도(`{EXCHANGE_DAILY_LIMIT}회`)를 모두 사용했습니다. 내일 자정(KST)에 초기화됩니다."
            if crystals < EXCHANGE_CRYSTAL_TO_GOLD_COST:
                return False, f"❌ 크리스탈이 부족합니다. (필요 `{EXCHANGE_CRYSTAL_TO_GOLD_COST:,}💎` · 보유 `{crystals:,}💎`)"
            prof["crystals"] = crystals - EXCHANGE_CRYSTAL_TO_GOLD_COST
            fu["gold"] = gold + EXCHANGE_CRYSTAL_TO_GOLD_GAIN
            ex["c2g"] = int(ex.get("c2g", 0) or 0) + 1
            record_weekly_activity(data, user_id, user_name, "exchange", 1)
            core.save_data(data)
            return True, (
                f"✅ 환전 완료! **`{EXCHANGE_CRYSTAL_TO_GOLD_COST:,}💎`** ➔ **`+{EXCHANGE_CRYSTAL_TO_GOLD_GAIN:,}🪙`** "
                f"(잔액: `{prof['crystals']:,}💎` · `{fu['gold']:,}🪙` · 오늘 `{ex['c2g']}/{EXCHANGE_DAILY_LIMIT}회`)"
            )

        return False, "❌ 알 수 없는 환전 방향입니다."


# ==========================================
# 3. 통합 주간 미션 (ISO 주간 KST 자동 리셋)
# ==========================================
WEEKLY_MISSION_DEFS = [
    {"id": "w_att", "emoji": "📅", "title": "이번 주 출석 3일 달성", "target": 3, "crystals": 250, "gold": 0},
    {"id": "w_fish", "emoji": "🎣", "title": "이번 주 낚시 포획 10마리 이상", "target": 10, "crystals": 150, "gold": 400},
    {"id": "w_farm", "emoji": "🌾", "title": "농장 수확·생활 활동 달성", "target": 3, "crystals": 150, "gold": 350},
    {"id": "w_collect", "emoji": "✨", "title": "3대 가챠 도감 15종 이상 보유", "target": 15, "crystals": 200, "gold": 0},
    {"id": "w_all", "emoji": "🏆", "title": "주간 미션 3개 이상 달성 (주간 완주 보너스)", "target": 3, "crystals": 300, "gold": 500},
]


def _compute_weekly_progress(data: dict, guild_id: int, user_id: int, user_name: str) -> Dict[str, Any]:
    wk = get_kst_week_key()
    week_dates = set(_get_kst_week_dates())
    g_key = str(guild_id or 0)
    u_key = str(user_id)

    prof = core.ensure_user_profile(data, user_id, user_name)
    rb = _ensure_routine_bucket(prof)
    wmap = rb.setdefault("weekly", {})
    had_prior_weeks = any(k != wk for k in wmap.keys())
    dirty = wk not in wmap
    wcur = wmap.setdefault(wk, {"claimed": [], "counts": {}})
    claimed = set(wcur.get("claimed") or [])

    # 1) 이번 주 출석 일수 (guild_attendance.monthly_dates + user_profiles.attendance.monthly_dates 통합 집계)
    g_att = core.safe_get_dict(data, "guild_attendance", g_key, u_key) if guild_id else {}
    p_att = core.as_dict(prof.get("attendance"))
    att_dates: set[str] = set()
    for src_att in (g_att, p_att):
        if isinstance(src_att, dict):
            for d_key in ("monthly_dates", "dates"):
                raw_ds = src_att.get(d_key)
                if isinstance(raw_ds, (list, set, tuple)):
                    att_dates.update(str(x) for x in raw_ds if x)
            if src_att.get("last_date"):
                att_dates.add(str(src_att["last_date"]))
    w_att_cnt = len(att_dates & week_dates)

    # 2) 낚시 포획 수 (최초 주간 진입 시에만 기존 누적 일부 인정, 이후 새 주간은 주간 시작 기준점 기록)
    fu = fishing_core.ensure_fishing_user(data, guild_id, user_id, user_name)
    total_catches = int(fu.get("total_catches", 0) or 0)
    base_catches = wcur.get("base_catches")
    if base_catches is None:
        base_catches = total_catches if had_prior_weeks else max(0, total_catches - min(total_catches, 10))
        wcur["base_catches"] = base_catches
        dirty = True
    w_fish_cnt = max(0, total_catches - int(base_catches))

    # 3) 농장/생활 활동 (전 서버 누적 농장 수확 합산 + 일일 보너스 + 파트너 물주기 종합)
    life_core.ensure_life_user(data, guild_id, user_id, user_name)
    life_users_root = core.as_dict(data.get("life_users"))
    farm_harvests = 0
    for g_map in life_users_root.values():
        if isinstance(g_map, dict):
            u_entry = g_map.get(u_key)
            if isinstance(u_entry, dict):
                farm_harvests += int(u_entry.get("total_harvested", 0) or 0)
    base_harvests = wcur.get("base_harvests")
    if base_harvests is None:
        base_harvests = farm_harvests if had_prior_weeks else max(0, farm_harvests - min(farm_harvests, 3))
        wcur["base_harvests"] = base_harvests
        dirty = True
    counts = wcur.get("counts") or {}
    w_farm_cnt = max(0, farm_harvests - int(base_harvests)) + int(counts.get("partner_water", 0) or 0) + int(counts.get("daily_bonus", 0) or 0)

    # 4) 3대 가챠 통합 도감 수집 수
    sekai_cnt = len(core.safe_get_dict(data, "gacha_users", core.GLOBAL_GACHA_BUCKET, u_key, "cards"))
    gi_cnt = len(core.as_dict(core.safe_get_dict(data, "genshin_users", core.GLOBAL_GACHA_BUCKET, u_key).get("items")))
    hsr_cnt = len(core.as_dict(core.safe_get_dict(data, "hsr_users", core.GLOBAL_GACHA_BUCKET, u_key).get("items")))
    total_collect = sekai_cnt + gi_cnt + hsr_cnt

    prog_map = {
        "w_att": w_att_cnt,
        "w_fish": w_fish_cnt,
        "w_farm": w_farm_cnt,
        "w_collect": total_collect,
    }
    done_base = sum(1 for m in WEEKLY_MISSION_DEFS[:4] if prog_map[m["id"]] >= m["target"])
    prog_map["w_all"] = done_base

    missions = []
    for m in WEEKLY_MISSION_DEFS:
        cur = min(m["target"], int(prog_map[m["id"]]))
        is_done = cur >= m["target"]
        is_claimed = m["id"] in claimed
        missions.append({
            **m,
            "current": cur,
            "done": is_done,
            "claimed": is_claimed,
            "claimable": is_done and not is_claimed,
        })

    return {
        "week_key": wk,
        "user_name": user_name,
        "crystals": int(prof.get("crystals", 0) or 0),
        "gold": int(fu.get("gold", 0) or 0),
        "missions": missions,
        "claimable_cnt": sum(1 for m in missions if m["claimable"]),
        "done_cnt": sum(1 for m in missions if m["done"]),
        "_dirty": dirty,
    }


def get_weekly_mission_status(guild_id: int, user_id: int, user_name: str = "유저") -> Dict[str, Any]:
    with core._DATA_LOCK:
        data = core.load_data()
        res = _compute_weekly_progress(data, guild_id, user_id, user_name)
        if res.pop("_dirty", False):
            core.save_data(data)
        return res


def claim_weekly_missions(guild_id: int, user_id: int, user_name: str = "유저") -> Tuple[bool, str]:
    with core._DATA_LOCK:
        data = core.load_data()
        st = _compute_weekly_progress(data, guild_id, user_id, user_name)
        claimables = [m for m in st["missions"] if m["claimable"]]
        if not claimables:
            if st.get("_dirty"):
                core.save_data(data)
            return False, "ℹ️ 현재 수령 가능한 완료 주간 미션이 없습니다."

        prof = core.ensure_user_profile(data, user_id, user_name)
        fu = fishing_core.ensure_fishing_user(data, guild_id, user_id, user_name)
        rb = _ensure_routine_bucket(prof)
        wk = st["week_key"]
        wcur = rb.setdefault("weekly", {}).setdefault(wk, {"claimed": [], "counts": {}})
        claimed_list = list(wcur.get("claimed") or [])

        tot_c = 0
        tot_g = 0
        names = []
        for m in claimables:
            if m["id"] not in claimed_list:
                claimed_list.append(m["id"])
                tot_c += int(m["crystals"])
                tot_g += int(m["gold"])
                names.append(f"{m['emoji']} {m['title']}")

        wcur["claimed"] = claimed_list
        prof["crystals"] = int(prof.get("crystals", 0) or 0) + tot_c
        fu["gold"] = int(fu.get("gold", 0) or 0) + tot_g
        core.save_data(data)

    reward_parts = []
    if tot_c:
        reward_parts.append(f"**`+{tot_c:,}💎`**")
    if tot_g:
        reward_parts.append(f"**`+{tot_g:,}🪙`**")
    return True, f"🎉 주간 미션 `{len(names)}종` 보상 수령 완료! ({' · '.join(reward_parts)})\n" + "\n".join(f"• {n}" for n in names)


# ==========================================
# 4. 파트너 시너지 — 파트너 농장 대신 물주기
# ==========================================
def water_partner_farm(guild_id: int, user_id: int, user_name: str = "유저") -> Tuple[bool, str]:
    today = core.get_today_str()
    w_ok = False
    with core._DATA_LOCK:
        data = core.load_data()
        prof = core.ensure_user_profile(data, user_id, user_name)
        partner_id = prof.get("partner_id")
        if not partner_id:
            return False, "💔 등록된 파트너가 없습니다. `/설정` (`👤 개인` ➔ `💑 내 생일 & 파트너`)에서 파트너를 먼저 맺어보세요!"

        rb = _ensure_routine_bucket(prof)
        if rb.get("last_partner_water_date") == today:
            return False, "💧 오늘은 이미 파트너의 농장에 물을 주었습니다! 내일 다시 도와줄 수 있어요."

        try:
            p_uid = int(str(partner_id).strip())
        except (TypeError, ValueError):
            return False, "❌ 등록된 파트너 정보가 올바르지 않습니다. 파트너를 다시 등록해 주세요."
        if p_uid <= 0 or p_uid == int(user_id):
            return False, "❌ 올바른 파트너가 등록되어 있지 않습니다."

        p_prof = core.ensure_user_profile(data, p_uid, f"파트너({p_uid})")
        if str(p_prof.get("partner_id") or "").strip() != str(user_id):
            return False, "💔 상대방과의 상호 파트너 연결이 확인되지 않습니다. `/파트너`에서 연결 상태를 다시 확인해 주세요."
        p_name = p_prof.get("name") or f"<@{p_uid}>"
        rb["last_partner_water_date"] = today

        # 파트너 농장에 물주기 직접 원자적 적용
        p_lu = life_core.ensure_life_user(data, guild_id, p_uid, p_name)
        now_ts = time.time()
        watered_cnt = 0
        for p in (p_lu.get("plots") or []):
            if not isinstance(p, dict) or not p.get("seed_id") or p.get("watered"):
                continue
            try:
                rem = float(p.get("ready_at", 0.0) or 0.0) - now_ts
            except (TypeError, ValueError):
                rem = 0.0
            if rem <= 0:
                continue
            p["watered"] = True
            p["ready_at"] = now_ts + rem * 0.65
            watered_cnt += 1
        w_ok = watered_cnt > 0

        # 우정 보너스 지급 (양쪽 모두, 단 파트너 수신 보너스는 1일 1회 상한 적용해 파트너 재등록 어뷰징 차단)
        fu_me = fishing_core.ensure_fishing_user(data, guild_id, user_id, user_name)
        fu_pt = fishing_core.ensure_fishing_user(data, guild_id, p_uid, p_name)
        p_rb = _ensure_routine_bucket(p_prof)
        partner_got_bonus = p_rb.get("last_partner_water_received_date") != today

        prof["crystals"] = int(prof.get("crystals", 0) or 0) + PARTNER_WATER_BONUS_CRYSTALS
        fu_me["gold"] = int(fu_me.get("gold", 0) or 0) + PARTNER_WATER_BONUS_GOLD
        if partner_got_bonus:
            p_rb["last_partner_water_received_date"] = today
            p_prof["crystals"] = int(p_prof.get("crystals", 0) or 0) + PARTNER_WATER_BONUS_CRYSTALS
            fu_pt["gold"] = int(fu_pt.get("gold", 0) or 0) + PARTNER_WATER_BONUS_GOLD
        prof["last_fish_life_date"] = today

        record_weekly_activity(data, user_id, user_name, "partner_water", 1)
        core.save_data(data)

    water_note = "파트너의 성장 중인 밭에 물을 주었습니다!" if w_ok else "파트너의 농장을 응원 방문했습니다! *(현재 물이 필요한 작물은 없었지만 우정 보너스가 지급됩니다)*"
    if partner_got_bonus:
        bonus_line = f"• 나 & <@{p_uid}> 모두 우정 보너스 **`+{PARTNER_WATER_BONUS_CRYSTALS}💎` · `+{PARTNER_WATER_BONUS_GOLD}🪙`** 획득!"
    else:
        bonus_line = (
            f"• 나 우정 보너스 **`+{PARTNER_WATER_BONUS_CRYSTALS}💎` · `+{PARTNER_WATER_BONUS_GOLD}🪙`** 획득! "
            f"*(<@{p_uid}>님은 오늘 파트너 물주기 수령 한도에 도달해 중복 지급이 제외되었습니다)*"
        )
    return True, f"💑 **{water_note}**\n{bonus_line}"


# ==========================================
# 5. 통합 수집품 쇼케이스 요약 빌더
# ==========================================
def build_showcase_data(
    guild_id: int,
    user_id: int,
    user_name: str = "유저",
    data: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    with core._DATA_LOCK:
        d = data if isinstance(data, dict) else core.get_cached_data()
        g_key = str(guild_id or 0)
        u_key = str(user_id)
        prof = core.ensure_user_profile(d, user_id, user_name)

        # 1) 프로세카 5인 덱 & 최강 카드
        ug = core.safe_get_dict(d, "gacha_users", core.GLOBAL_GACHA_BUCKET, u_key)
        cards_dict = core.as_dict(ug.get("cards"))
        deck_ids = [str(x) for x in (prof.get("deck") or [])]
        deck_cards = [dict(cards_dict[cid]) for cid in deck_ids if cid in cards_dict and isinstance(cards_dict[cid], dict)]
        all_cards = [dict(c) for c in cards_dict.values() if isinstance(c, dict)]
        all_cards.sort(key=lambda c: -core.get_card_power(c))
        deck_power = sum(core.get_card_power(c) for c in deck_cards)

        # 2) 원신 4인 파티 & 보유 요약
        gi_u = core.safe_get_dict(d, "genshin_users", core.GLOBAL_GACHA_BUCKET, u_key)
        gi_items = core.as_dict(gi_u.get("items"))
        gi_party_keys = [str(x) for x in (gi_u.get("party") or [])]
        gi_party = [dict(gi_items[k]) for k in gi_party_keys if k in gi_items and isinstance(gi_items[k], dict)]
        gi_r5 = sum(1 for v in gi_items.values() if isinstance(v, dict) and int(v.get("rank", 0) or 0) == 5)

        # 3) 스타레일 4인 편대 & 보유 요약
        hsr_u = core.safe_get_dict(d, "hsr_users", core.GLOBAL_GACHA_BUCKET, u_key)
        hsr_items = core.as_dict(hsr_u.get("items"))
        hsr_party_keys = [str(x) for x in (hsr_u.get("party") or [])]
        hsr_party = [dict(hsr_items[k]) for k in hsr_party_keys if k in hsr_items and isinstance(hsr_items[k], dict)]
        hsr_r5 = sum(1 for v in hsr_items.values() if isinstance(v, dict) and int(v.get("rank", 0) or 0) == 5)

        # 4) 낚시 수족관 대표 대물 (동일 캐시 스냅샷에서 직접 읽어 중복 로드 제거)
        fu = fishing_core.ensure_fishing_user(d, guild_id, user_id, user_name)
        tank = [dict(it) for it in (fu.get("tank") or []) if isinstance(it, dict)]
        tank_sorted = sorted(tank, key=lambda it: (-int(it.get("rarity", 1) or 1), -float(it.get("length_cm", 0) or 0)))
        _, tank_hourly = fishing_core.get_tank_pending_gold(fu)
        fish_dex = len(core.as_dict(fu.get("pokedex")))

        # 5) 타인의 삶 요약
        ol_u = core.safe_get_dict(d, "other_life_users", g_key, u_key)
        ol_endings = sum(1 for v in core.as_dict(ol_u.get("unlocked_endings")).values() if v)
        ol_best = int(ol_u.get("best_score", 0) or 0)

        oshi = prof.get("oshi") or "미설정"
        crystals = int(prof.get("crystals", 0) or 0)
        gold = int(fu.get("gold", 0) or 0)
        gi_total = len(gi_items)
        hsr_total = len(hsr_items)

    return {
        "user_name": user_name,
        "oshi": oshi,
        "crystals": crystals,
        "gold": gold,
        "sekai_total": len(all_cards),
        "sekai_deck": deck_cards,
        "sekai_deck_power": deck_power,
        "sekai_top3": all_cards[:3],
        "gi_total": gi_total,
        "gi_r5": gi_r5,
        "gi_party": gi_party,
        "hsr_total": hsr_total,
        "hsr_r5": hsr_r5,
        "hsr_party": hsr_party,
        "tank_top3": tank_sorted[:3],
        "tank_hourly": int(tank_hourly or 0),
        "fish_dex": fish_dex,
        "ol_endings": ol_endings,
        "ol_best": ol_best,
    }


# ==========================================
# 6. 초성 퀴즈 & 주사위 대결 보상 처리
# ==========================================
def grant_chosung_reward(user_id: int, user_name: str = "유저") -> Tuple[bool, int, int]:
    """초성 퀴즈 정답 시 일일 한도 내 크리스탈 보상 지급. 반환: (보상지급여부, 지급액, 오늘횟수)"""
    with core._DATA_LOCK:
        data = core.load_data()
        today = core.get_today_str()
        prof = core.ensure_user_profile(data, user_id, user_name)
        rb = _ensure_routine_bucket(prof)
        ch = rb.get("chosung")
        if not isinstance(ch, dict) or ch.get("date") != today:
            ch = {"date": today, "count": 0}
            rb["chosung"] = ch

        cnt = int(ch.get("count", 0) or 0)
        if cnt >= CHOSUNG_DAILY_REWARD_CAP:
            return False, 0, cnt

        ch["count"] = cnt + 1
        prof["crystals"] = int(prof.get("crystals", 0) or 0) + CHOSUNG_REWARD_CRYSTALS
        core.save_data(data)
        return True, CHOSUNG_REWARD_CRYSTALS, ch["count"]


def escrow_dice_bet(user_id: int, user_name: str, bet: int) -> Tuple[bool, str]:
    """주사위 대결은 건전 게임 운영 정책에 따라 100% 무료 친선전으로만 진행됩니다."""
    return True, ""


def refund_dice_bets(escrowed: Dict[int, Tuple[str, int]]) -> None:
    """무료 친선전 전환으로 재화 차감이 없으므로 환불 처리가 불필요합니다."""
    return None


def settle_dice_duel(
    rolls: Dict[int, Tuple[str, int, int]],
    bet: int = 0,
    already_escrowed: bool = False,
) -> Dict[str, Any]:
    """
    주사위 대결 결과 정산 (100% 무료 친선전 — 재화 베팅 없음).
    rolls: {user_id: (display_name, d1, d2)}
    """
    if not rolls:
        return {"ok": False, "msg": "참가자가 없습니다."}

    scored = sorted(
        [(uid, name, d1, d2, d1 + d2) for uid, (name, d1, d2) in rolls.items()],
        key=lambda x: (-x[4], -max(x[2], x[3])),
    )
    top_sum = scored[0][4]
    winners = [row for row in scored if row[4] == top_sum]

    return {
        "ok": True,
        "scored": scored,
        "winners": winners,
        "pot": 0,
        "payout_each": 0,
        "is_tie": len(winners) > 1,
    }


# ==========================================
# 7. 파티 미니게임 4종 (OX 퀴즈 · 숫자 야구 · 라이어 게임 · 빙고)
# ==========================================
OX_QUIZ_BANK: List[Tuple[str, bool, str]] = [
    ("프로젝트 세카이에서 기본 가챠 최고 레어도는 ★4(4성)이다.", True, "★4와 생일 카드가 최상위 레어도입니다."),
    ("원신의 티바트 대륙에서 몬드의 수호신은 바람의 신 바르바토스이다.", True, "벤티가 바로 바람의 신 바르바토스입니다."),
    ("붕괴: 스타레일의 주인공이 탑승하는 우주 열차의 이름은 '은하 특급'이다.", False, "정식 명칭은 '은하열차(Astral Express)'입니다."),
    ("대한민국의 표준시는 UTC+9(KST)이다.", True, "한국 표준시는 협정 세계시보다 9시간 빠릅니다."),
    ("문어는 심장을 1개만 가지고 있다.", False, "문어는 심장이 무려 3개입니다."),
    ("지구에서 가장 큰 대양은 대서양이다.", False, "가장 큰 대양은 태평양입니다."),
    ("물은 섭씨 0도에서 얼고 1기압에서 섭씨 100도에 끓는다.", True, "표준 대기압 기준 어는점 0℃, 끓는점 100℃입니다."),
    ("토마토는 식물학적으로 과일(열매)에 해당한다.", True, "씨앗을 품은 씨방에서 자라므로 식물학적으로는 과일입니다."),
    ("달의 중력은 지구 중력의 약 6분의 1 수준이다.", True, "약 16.5%로 지구의 1/6 정도입니다."),
    ("피아노의 표준 건반 수는 총 88개이다.", True, "흰 건반 52개 + 검은 건반 36개 = 88개입니다."),
    ("금(Au)은 상온에서 액체 상태인 금속이다.", False, "상온에서 액체인 금속은 수은(Hg)입니다."),
    ("빛은 소리보다 훨씬 빠르게 이동한다.", True, "빛은 초속 약 30만 km, 소리는 공기 중 초속 약 340m입니다."),
    ("대한민국에서 가장 높은 산은 설악산이다.", False, "남한 최고봉은 한라산(1,947m), 한반도 전체는 백두산입니다."),
    ("펭귄은 북극에만 서식한다.", False, "펭귄은 주로 남반구(남극·남미·호주 등)에 서식합니다."),
    ("1년 중 낮의 길이가 가장 긴 절기는 하지이다.", True, "하지에 북반구의 낮 길이가 가장 깁니다."),
    ("고래는 어류가 아니라 포유류이다.", True, "폐로 호흡하고 새끼를 낳아 젖을 먹이는 포유류입니다."),
    ("비타민 C가 부족하면 괴혈병에 걸릴 수 있다.", True, "대항해시대 선원들이 신선한 과일 부족으로 겪던 질환입니다."),
    ("프로세카의 유닛 '25시, 나이트 코드에서.'의 멤버 수는 4명이다.", True, "카나데·마후유·에나·미즈키 4인조입니다."),
    ("성장 중인 어린 해바라기 꽃봉오리는 해를 따라 움직이지만, 완전히 핀 해바라기는 동쪽을 향해 고정된다.", True, "어린 해바라기는 굴광성(향일성)으로 해를 따라 움직이지만, 활짝 핀 꽃머리는 동쪽을 바라본 채 멈춥니다."),
    ("사하라 사막은 남아메리카 대륙에 위치해 있다.", False, "사하라 사막은 아프리카 북부에 있습니다."),
    ("인간의 몸에서 가장 큰 장기는 피부이다.", True, "면적과 무게 기준으로 피부가 가장 큰 기관입니다."),
    ("오존층은 지구의 대류권에 주로 분포한다.", False, "오존층은 성층권(고도 약 20~30km)에 분포합니다."),
    ("아보카도는 씨가 1개 들어 있는 과일이다.", True, "가운데에 커다란 핵(씨)이 1개 들어 있습니다."),
    ("체스에서 가장 자유롭게 이동할 수 있는 기물은 퀸(Queen)이다.", True, "가로·세로·대각선 모든 방향으로 원하는 칸만큼 이동합니다."),
    ("바나나는 나무가 아니라 거대한 풀(초본 식물)에서 자란다.", True, "바나나 줄기는 목질이 아닌 잎집이 겹쳐진 헛줄기입니다."),
    ("벌새는 뒤로 날 수 있는 유일한 새이다.", True, "날개 관절 구조 덕분에 후진 비행과 제자리 비행이 가능합니다."),
    ("영하 40도는 섭씨(-40℃)와 화씨(-40℉)가 같은 온도이다.", True, "(-40 × 9/5) + 32 = -40으로 정확히 일치합니다."),
    ("대한민국의 국화는 진달래이다.", False, "대한민국의 국화는 무궁화입니다."),
    ("컴퓨터에서 1바이트(Byte)는 8비트(Bit)로 구성된다.", True, "1 Byte = 8 Bits입니다."),
    ("지구 자전 방향은 동쪽에서 서쪽이다.", False, "지구는 서쪽에서 동쪽으로 자전하므로 해가 동쪽에서 뜹니다."),
]

LIAR_TOPIC_BANK: Dict[str, List[str]] = {
    "🍔 음식": ["떡볶이", "김치찌개", "초밥", "치킨", "피자", "라면", "삼겹살", "파스타", "짜장면", "마라탕"],
    "🐾 동물": ["고양이", "강아지", "펭귄", "판다", "돌고래", "호랑이", "부엉이", "토끼", "코끼리", "수달"],
    "🎮 게임/취미": ["프로세카", "원신", "스타레일", "마인크래프트", "낚시", "노래방", "보드게임", "독서", "등산", "사진촬영"],
    "🏫 장소": ["도서관", "놀이공원", "영화관", "카페", "편의점", "바닷가", "공항", "병원", "미술관", "지하철"],
    "🎸 물건": ["스마트폰", "우산", "이어폰", "거울", "시계", "가위", "칫솔", "지갑", "키보드", "텀블러"],
    "💼 직업": ["요리사", "소방관", "프로그래머", "가수", "의사", "탐정", "선생님", "파일럿", "바리스타", "작가"],
}


def pick_ox_question(used_indices: Optional[set] = None) -> Dict[str, Any]:
    used = used_indices or set()
    pool = [i for i in range(len(OX_QUIZ_BANK)) if i not in used]
    if not pool:
        pool = list(range(len(OX_QUIZ_BANK)))
    idx = random.choice(pool)
    q, ans, exp = OX_QUIZ_BANK[idx]
    return {"idx": idx, "question": q, "answer": ans, "explain": exp}


def pick_liar_round(category: Optional[str] = None) -> Tuple[str, str]:
    cats = list(LIAR_TOPIC_BANK.keys())
    cat = category if category in LIAR_TOPIC_BANK else random.choice(cats)
    word = random.choice(LIAR_TOPIC_BANK[cat])
    return cat, word


def generate_baseball_secret(digits: int = 3) -> str:
    d = max(3, min(4, int(digits)))
    nums = random.sample("0123456789", d)
    return "".join(nums)


def evaluate_baseball_guess(secret: str, guess: str) -> Tuple[bool, str, int, int]:
    """숫자 야구 추측 판정 -> (유효여부, 오류/결과메시지, 스트라이크, 볼)."""
    clean = str(guess or "").strip()
    d = len(secret)
    if len(clean) != d or not (clean.isascii() and clean.isdigit()):
        return False, f"❌ 중복 없는 `{d}자리` 숫자를 입력해 주세요! (예: `{'123' if d == 3 else '1234'}`)", 0, 0
    if len(set(clean)) != d:
        return False, "❌ 같은 숫자를 중복해서 사용할 수 없습니다!", 0, 0
    strikes = sum(1 for a, b in zip(secret, clean) if a == b)
    balls = sum(1 for ch in clean if ch in secret) - strikes
    if strikes == d:
        return True, f"⚾ **홈런! ({d}S)**", strikes, balls
    if strikes == 0 and balls == 0:
        return True, "💨 **아웃 (OUT)**", 0, 0
    return True, f"**{strikes}S {balls}B**", strikes, balls


def generate_bingo_board(size: int = 3) -> List[int]:
    """3x3(1~9) 또는 4x4(1~16) 무작위 빙고판을 생성합니다."""
    n = 3 if size <= 3 else 4
    nums = list(range(1, n * n + 1))
    random.shuffle(nums)
    return nums


def count_bingo_lines(board: List[int], called: set[int], size: int = 3) -> int:
    """현재 호출된 숫자 집합 기준으로 완성된 빙고 줄(가로/세로/대각선) 개수를 계산합니다."""
    n = 3 if size <= 3 else 4
    if len(board) < n * n:
        return 0
    grid = [[board[r * n + c] in called for c in range(n)] for r in range(n)]
    lines = 0
    for r in range(n):
        if all(grid[r]):
            lines += 1
    for c in range(n):
        if all(grid[r][c] for r in range(n)):
            lines += 1
    if all(grid[i][i] for i in range(n)):
        lines += 1
    if all(grid[i][n - 1 - i] for i in range(n)):
        lines += 1
    return lines

