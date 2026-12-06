"""한국어 마감 표현 → YYYY-MM-DD (규칙 기반).

LLM은 '마감 표현 원문(due_text)'만 뽑고, 실제 날짜 계산은 코드가 한다.
소형 LLM이 요일 계산을 자주 틀려서 도입했다 (포트폴리오 오류 수정 로그 #4).
"""
from __future__ import annotations

import calendar
import re
from datetime import date, timedelta

WD = {"월": 0, "화": 1, "수": 2, "목": 3, "금": 4, "토": 5, "일": 6}


def _month_end(y, m):
    """해당 연·월의 마지막 날(date)을 반환합니다."""
    return date(y, m, calendar.monthrange(y, m)[1])


def _infer_year(today: date, m: int, d: int) -> date | None:
    """월·일만 있는 날짜에 연도를 붙입니다. 이미 많이 지난 날짜면 내년으로 봅니다."""
    try:
        cand = date(today.year, m, d)
    except ValueError:
        return None
    if cand < today - timedelta(days=60):  # 한참 지난 날짜면 내년으로 본다 (12월에 '1월 5일')
        cand = date(today.year + 1, m, d)
    return cand


def resolve(text: str | None, today: date) -> str | None:
    """한국어 마감 표현(due_text)을 YYYY-MM-DD 로 바꿉니다. 해석할 수 없으면 None 입니다."""
    if not text:
        return None
    s = re.sub(r"\s+", " ", str(text)).strip()
    if not s or s.lower() in ("null", "none", "없음"):
        return None
    if "~" in s:  # 기간이면 끝나는 날을 마감으로 본다 ('11월 24일 ~ 11월 27일')
        s = s.split("~")[-1].strip() or s

    # 1) 절대 날짜
    m = re.search(r"(\d{4})\s*[-./년]\s*(\d{1,2})\s*[-./월]\s*(\d{1,2})", s)
    if m:
        try:
            return date(int(m[1]), int(m[2]), int(m[3])).isoformat()
        except ValueError:
            return None
    m = re.search(r"(\d{1,2})\s*월\s*(\d{1,2})\s*일", s) or re.search(r"(?<!\d)(\d{1,2})\s*[/.]\s*(\d{1,2})(?!\d)", s)
    if m:
        d = _infer_year(today, int(m[1]), int(m[2]))
        return d.isoformat() if d else None
    m = re.search(r"(?<![\d월])(\d{1,2})\s*일(?!\s*(후|뒤|전|이내|안))", s)
    if m and "월" not in s:  # '25일까지' → 이번 달(지났으면 다음 달)
        dd = int(m[1])
        try:
            cand = date(today.year, today.month, dd)
            if cand < today:
                nm = _month_end(today.year, today.month) + timedelta(days=1)
                cand = date(nm.year, nm.month, dd)
            return cand.isoformat()
        except ValueError:
            pass

    # 2) 상대 일수
    for word, n in (("글피", 3), ("모레", 2), ("내일", 1), ("명일", 1), ("오늘", 0), ("금일", 0), ("자정", 0), ("오늘 밤", 0)):
        if word in s:
            return (today + timedelta(days=n)).isoformat()
    m = re.search(r"(\d+)\s*일\s*(후|뒤|이내|안에)", s)
    if m:
        return (today + timedelta(days=int(m[1]))).isoformat()
    m = re.search(r"(\d+)\s*주\s*(후|뒤)", s)
    if m:
        return (today + timedelta(weeks=int(m[1]))).isoformat()

    # 3) 주 단위
    monday = today - timedelta(days=today.weekday())
    week_off = None
    W = r"\s*주(?!제|소|식|간|인|장|문|요)"
    if re.search(r"다다음" + W, s):
        week_off = 2
    elif re.search(r"(다음|담|차)" + W, s):
        week_off = 1
    elif re.search(r"(이번|금)" + W, s):
        week_off = 0
    m = re.search(r"([월화수목금토일])\s*요일", s)
    if m:
        wd = WD[m[1]]
        if week_off is None:  # '금요일까지' → 이번 주. 이미 지난 요일이면 다음 주
            week_off = 0 if wd >= today.weekday() else 1
        return (monday + timedelta(weeks=week_off, days=wd)).isoformat()
    if re.search(r"주말", s):
        return (monday + timedelta(weeks=week_off or 0, days=5)).isoformat()
    if week_off is not None:  # '이번 주 안에', '다음 주까지' → 그 주 일요일
        return (monday + timedelta(weeks=week_off, days=6)).isoformat()

    # 4) 월 단위
    if re.search(r"(다음|담)\s*달", s) and re.search(r"(말|까지|안)", s):
        nm = _month_end(today.year, today.month) + timedelta(days=1)
        return _month_end(nm.year, nm.month).isoformat()
    if re.search(r"(이번|이)\s*달|월말|이달", s):
        return _month_end(today.year, today.month).isoformat()
    return None
