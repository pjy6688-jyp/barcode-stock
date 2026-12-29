# =============================================================================
# 바코드 지그미니!! | KRX 시장분석 · 400종목 스크리너 · 매수2국면 · 모의 매매일지 · 백테스트
# =============================================================================
import io
import json
import math
import os
import re
import time
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date, datetime, timedelta, timezone

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st
from plotly.subplots import make_subplots

try:
    import FinanceDataReader as fdr
except Exception:
    fdr = None

# -----------------------------------------------------------------------------
# 1. 기본 설정 및 상수
# -----------------------------------------------------------------------------
st.set_page_config(
    page_title="바코드 지그미니!!",
    page_icon="📈",
    layout="wide",
    initial_sidebar_state="collapsed",
)

KST = timezone(timedelta(hours=9))

# 평일 한국시간(KST) 09:00 ~ 20:00 매 30분 단위 자동 갱신 스케줄
SCHEDULED_UPDATE_TIMES = [
    (h, m) for h in range(9, 20) for m in (0, 30)
] + [(20, 0)]
CACHE_SCHEMA_VER = "v7_30min_refresh"

# 한국 증시(KRX) 공식 휴장일 (공휴일 · 대체공휴일 · 연말 휴장일)
KRX_HOLIDAYS = {
    # 2025년
    "2025-01-01", "2025-01-27", "2025-01-28", "2025-01-29", "2025-01-30",
    "2025-03-03", "2025-05-01", "2025-05-05", "2025-05-06", "2025-06-06",
    "2025-08-15", "2025-10-03", "2025-10-06", "2025-10-07", "2025-10-08",
    "2025-10-09", "2025-12-25", "2025-12-31",
    # 2026년
    "2026-01-01", "2026-02-16", "2026-02-17", "2026-02-18", "2026-03-02",
    "2026-05-01", "2026-05-05", "2026-05-25", "2026-06-03", "2026-08-17",
    "2026-09-24", "2026-09-25", "2026-10-05", "2026-10-09", "2026-12-25",
    "2026-12-31",
    # 2027년
    "2027-01-01", "2027-02-08", "2027-02-09", "2027-03-01", "2027-05-05",
    "2027-05-13", "2027-08-16", "2027-09-14", "2027-09-15", "2027-09-16",
    "2027-10-04", "2027-10-11", "2027-12-27", "2027-12-31",
}


def is_krx_holiday(target_date: date) -> bool:
    """주말(토·일) 또는 KRX 공식 휴장일 여부를 반환합니다."""
    if target_date.weekday() >= 5:
        return True
    return target_date.strftime("%Y-%m-%d") in KRX_HOLIDAYS


def get_last_trading_day(ref_date: date) -> date:
    """기준일 또는 직전 KRX 개장일(주말·공휴일 제외)을 반환합니다."""
    d = ref_date
    while is_krx_holiday(d):
        d -= timedelta(days=1)
    return d

# 매수2국면 모의 매매일지 & 백테스트 상수
SIM_JOURNAL_FILE = "buy2_sim_journal.json"
SIM_CAPITAL_PER_STOCK = 3_000_000
SIM_STOP_LOSS_PCT = -8.0
SIM_TAKE_PROFIT_PCT = 24.0
SIM_MAX_STOCKS = 30
SIM_MIN_MARCAP_TRIL = 0.5          # 시가총액 5,000억 이상 (0.5조)
SIM_MIN_TRADE_VAL_EOK = 50.0       # 하루 거래대금 50억 이상
SCREENER_MIN_TRADE_VAL_EOK = 50.0  # 스크리너 최소 거래대금 50억 이상
DEFAULT_BLOG_URL = "https://blog.naver.com/pjy6688"

HTTP_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/125.0.0.0 Safari/537.36"
    ),
    "Referer": "https://finance.naver.com/",
}

# 최후 비상 대체 종목(네트워크 전면 장애 시에만 사용)
FALLBACK_STOCKS = [
    ("005930", "삼성전자", "KOSPI", 350.0),
    ("000660", "SK하이닉스", "KOSPI", 140.0),
    ("373220", "LG에너지솔루션", "KOSPI", 85.0),
    ("207940", "삼성바이오로직스", "KOSPI", 70.0),
    ("005380", "현대차", "KOSPI", 50.0),
    ("000270", "기아", "KOSPI", 40.0),
    ("068270", "셀트리온", "KOSPI", 38.0),
    ("105560", "KB금융", "KOSPI", 35.0),
    ("035420", "NAVER", "KOSPI", 32.0),
    ("012450", "한화에어로스페이스", "KOSPI", 30.0),
    ("055550", "신한지주", "KOSPI", 26.0),
    ("005490", "POSCO홀딩스", "KOSPI", 25.0),
    ("028260", "삼성물산", "KOSPI", 24.0),
    ("012330", "현대모비스", "KOSPI", 23.0),
    ("035720", "카카오", "KOSPI", 18.0),
    ("329180", "HD현대중공업", "KOSPI", 22.0),
    ("267260", "HD현대일렉트릭", "KOSPI", 14.0),
    ("064350", "현대로템", "KOSPI", 10.0),
    ("003230", "삼양식품", "KOSPI", 6.5),
    ("298040", "효성중공업", "KOSPI", 5.5),
    ("196170", "알테오젠", "KOSDAQ", 18.0),
    ("247540", "에코프로비엠", "KOSDAQ", 12.0),
    ("086520", "에코프로", "KOSDAQ", 8.0),
    ("028300", "HLB", "KOSDAQ", 9.0),
    ("277810", "레인보우로보틱스", "KOSDAQ", 6.0),
    ("141080", "리가켐바이오", "KOSDAQ", 4.5),
    ("214150", "클래시스", "KOSDAQ", 3.5),
    ("087010", "펩트론", "KOSDAQ", 3.2),
    ("058470", "리노공업", "KOSDAQ", 3.0),
    ("214450", "파마리서치", "KOSDAQ", 2.8),
]


# -----------------------------------------------------------------------------
# 2. CSS 스타일 주입
# -----------------------------------------------------------------------------
st.markdown(
    "<style>\n"
    "/* 우측 상단 GitHub · Fork · 코드 보기 툴바 숨김 */\n"
    "[data-testid='stToolbarActions'], .stToolbarActions, #MainMenu, footer {\n"
    "    display: none !important;\n"
    "}\n"
    "header[data-testid='stHeader'] a[href*='github'] {\n"
    "    display: none !important;\n"
    "}\n"
    ".block-container {\n"
    "    padding-top: 2.8rem !important;\n"
    "    padding-bottom: 2.5rem;\n"
    "    max-width: 1280px;\n"
    "}\n"
    ".mkt-card {\n"
    "    background: #ffffff;\n"
    "    border: 1px solid #e5e8eb;\n"
    "    border-radius: 18px;\n"
    "    padding: 20px 22px;\n"
    "    box-shadow: 0 2px 12px rgba(15, 23, 42, 0.05);\n"
    "    color: #191f28;\n"
    "    margin-bottom: 12px;\n"
    "}\n"
    ".mkt-card-top {\n"
    "    display: flex;\n"
    "    justify-content: space-between;\n"
    "    align-items: center;\n"
    "    gap: 10px;\n"
    "    margin-bottom: 8px;\n"
    "}\n"
    ".mkt-title {\n"
    "    font-size: 1.12rem;\n"
    "    font-weight: 800;\n"
    "    color: #191f28;\n"
    "}\n"
    ".mkt-badge-up {\n"
    "    background: #e11d48;\n"
    "    color: #ffffff;\n"
    "    font-size: 0.82rem;\n"
    "    font-weight: 800;\n"
    "    padding: 4px 12px;\n"
    "    border-radius: 999px;\n"
    "}\n"
    ".mkt-badge-down {\n"
    "    background: #d92d20;\n"
    "    color: #ffffff;\n"
    "    font-size: 0.82rem;\n"
    "    font-weight: 800;\n"
    "    padding: 4px 12px;\n"
    "    border-radius: 999px;\n"
    "}\n"
    ".mkt-badge-neutral {\n"
    "    background: #64748b;\n"
    "    color: #ffffff;\n"
    "    font-size: 0.82rem;\n"
    "    font-weight: 800;\n"
    "    padding: 4px 12px;\n"
    "    border-radius: 999px;\n"
    "}\n"
    ".mkt-price-row {\n"
    "    display: flex;\n"
    "    align-items: baseline;\n"
    "    justify-content: space-between;\n"
    "    gap: 12px;\n"
    "    flex-wrap: wrap;\n"
    "    margin-bottom: 8px;\n"
    "}\n"
    ".mkt-price {\n"
    "    font-size: 2.0rem;\n"
    "    font-weight: 900;\n"
    "    letter-spacing: -0.5px;\n"
    "    color: #111827;\n"
    "    font-variant-numeric: tabular-nums;\n"
    "}\n"
    ".mkt-chg-up {\n"
    "    font-size: 1.15rem;\n"
    "    font-weight: 800;\n"
    "    color: #e11d48;\n"
    "    margin-left: 8px;\n"
    "}\n"
    ".mkt-chg-down {\n"
    "    font-size: 1.15rem;\n"
    "    font-weight: 800;\n"
    "    color: #2563eb;\n"
    "    margin-left: 8px;\n"
    "}\n"
    ".mkt-sub {\n"
    "    font-size: 0.9rem;\n"
    "    color: #4b5563;\n"
    "    margin-bottom: 10px;\n"
    "}\n"
    ".mkt-pill {\n"
    "    display: inline-block;\n"
    "    background: #f3f4f6;\n"
    "    color: #374151;\n"
    "    font-size: 0.84rem;\n"
    "    font-weight: 600;\n"
    "    padding: 6px 14px;\n"
    "    border-radius: 999px;\n"
    "}\n"
    ".sec-head {\n"
    "    display: flex;\n"
    "    align-items: baseline;\n"
    "    gap: 10px;\n"
    "    margin: 8px 0 12px 0;\n"
    "    flex-wrap: wrap;\n"
    "}\n"
    ".sec-title {\n"
    "    font-size: 1.45rem;\n"
    "    font-weight: 900;\n"
    "    letter-spacing: -0.4px;\n"
    "}\n"
    ".sec-sub {\n"
    "    font-size: 0.92rem;\n"
    "    color: #6b7280;\n"
    "    font-weight: 600;\n"
    "}\n"
    ".brand-bar {\n"
    "    display: flex;\n"
    "    align-items: center;\n"
    "    justify-content: space-between;\n"
    "    gap: 12px;\n"
    "    flex-wrap: wrap;\n"
    "    margin-bottom: 12px;\n"
    "    padding: 12px 18px;\n"
    "    background: linear-gradient(135deg, #ffffff 0%, #f8fafc 100%);\n"
    "    border: 1px solid #e5e8eb;\n"
    "    border-radius: 16px;\n"
    "    box-shadow: 0 2px 10px rgba(15, 23, 42, 0.04);\n"
    "}\n"
    ".brand-title {\n"
    "    font-size: 1.55rem;\n"
    "    font-weight: 900;\n"
    "    letter-spacing: -0.6px;\n"
    "    color: #111827;\n"
    "    margin: 0;\n"
    "    line-height: 1.2;\n"
    "}\n"
    ".brand-sub {\n"
    "    font-size: 0.84rem;\n"
    "    color: #6b7280;\n"
    "    font-weight: 600;\n"
    "    margin-top: 2px;\n"
    "}\n"
    ".blog-link-btn {\n"
    "    display: inline-flex;\n"
    "    align-items: center;\n"
    "    gap: 6px;\n"
    "    background: #111827;\n"
    "    color: #ffffff !important;\n"
    "    text-decoration: none !important;\n"
    "    font-size: 0.88rem;\n"
    "    font-weight: 700;\n"
    "    padding: 8px 15px;\n"
    "    border-radius: 999px;\n"
    "    transition: opacity 0.15s ease;\n"
    "}\n"
    ".blog-link-btn:hover { opacity: 0.86; }\n"
    ".bt-card {\n"
    "    background: #ffffff;\n"
    "    border: 1px solid #e5e8eb;\n"
    "    border-radius: 16px;\n"
    "    padding: 22px 26px;\n"
    "    box-shadow: 0 2px 10px rgba(15, 23, 42, 0.04);\n"
    "    margin: 10px 0 18px 0;\n"
    "    color: #111827;\n"
    "}\n"
    ".bt-head {\n"
    "    display: flex;\n"
    "    justify-content: space-between;\n"
    "    align-items: center;\n"
    "    gap: 10px;\n"
    "    margin-bottom: 20px;\n"
    "    flex-wrap: wrap;\n"
    "}\n"
    ".bt-title {\n"
    "    display: inline-flex;\n"
    "    align-items: center;\n"
    "    gap: 9px;\n"
    "    font-size: 1.15rem;\n"
    "    font-weight: 800;\n"
    "    color: #111827;\n"
    "    letter-spacing: -0.3px;\n"
    "}\n"
    ".bt-icon {\n"
    "    width: 18px;\n"
    "    height: 14px;\n"
    "    border: 1.5px solid #9ca3af;\n"
    "    border-radius: 3px;\n"
    "    background: repeating-linear-gradient(-45deg, #d1d5db, #d1d5db 2px, #ffffff 2px, #ffffff 5px);\n"
    "    display: inline-block;\n"
    "}\n"
    ".bt-period {\n"
    "    font-size: 0.92rem;\n"
    "    font-weight: 600;\n"
    "    color: #6b7280;\n"
    "    font-variant-numeric: tabular-nums;\n"
    "}\n"
    ".bt-grid {\n"
    "    display: grid;\n"
    "    grid-template-columns: repeat(3, 1fr);\n"
    "    gap: 16px;\n"
    "}\n"
    ".bt-lbl {\n"
    "    font-size: 0.92rem;\n"
    "    font-weight: 600;\n"
    "    color: #6b7280;\n"
    "    margin-bottom: 6px;\n"
    "}\n"
    ".bt-val-lg {\n"
    "    font-size: 2.05rem;\n"
    "    font-weight: 900;\n"
    "    letter-spacing: -0.6px;\n"
    "    line-height: 1.15;\n"
    "    font-variant-numeric: tabular-nums;\n"
    "}\n"
    ".bt-val-md {\n"
    "    font-size: 1.4rem;\n"
    "    font-weight: 800;\n"
    "    letter-spacing: -0.4px;\n"
    "    color: #111827;\n"
    "    line-height: 1.2;\n"
    "    font-variant-numeric: tabular-nums;\n"
    "}\n"
    ".bt-divider {\n"
    "    border: none;\n"
    "    border-top: 1px solid #f1f5f9;\n"
    "    margin: 20px 0 18px 0;\n"
    "}\n"
    ".bt-pos { color: #b91c1c; }\n"
    ".bt-neg { color: #2563eb; }\n"
    ".bt-neu { color: #111827; }\n"
    "/* FTD 확인 전용 스타일 */\n"
    ".ftd-status-box {\n"
    "    background: #f8fafc;\n"
    "    border: 1px solid #e5e8eb;\n"
    "    border-radius: 14px;\n"
    "    padding: 16px 20px;\n"
    "    margin: 8px 0 12px 0;\n"
    "    color: #111827;\n"
    "}\n"
    ".ftd-box-up { border-left: 4px solid #16a34a; background: #f8fdf9; }\n"
    ".ftd-box-rally { border-left: 4px solid #eab308; background: #fefdf6; }\n"
    ".ftd-box-corr { border-left: 4px solid #dc2626; background: #fef8f8; }\n"
    ".ftd-head-row {\n"
    "    display: flex;\n"
    "    align-items: baseline;\n"
    "    gap: 10px;\n"
    "    flex-wrap: wrap;\n"
    "    margin-bottom: 10px;\n"
    "}\n"
    ".ftd-dot-up { display:inline-block; width:10px; height:10px; border-radius:50%; background:#16a34a; margin-right:6px; }\n"
    ".ftd-dot-rally { display:inline-block; width:10px; height:10px; border-radius:50%; background:#eab308; margin-right:6px; }\n"
    ".ftd-dot-corr { display:inline-block; width:10px; height:10px; border-radius:50%; background:#dc2626; margin-right:6px; }\n"
    ".ftd-state-title { font-size: 1.05rem; font-weight: 800; color: #111827; }\n"
    ".ftd-state-sub { font-size: 0.88rem; color: #6b7280; font-weight: 600; }\n"
    ".ftd-kv-grid {\n"
    "    display: grid;\n"
    "    grid-template-columns: 112px 1fr;\n"
    "    row-gap: 6px;\n"
    "    column-gap: 12px;\n"
    "    font-size: 0.9rem;\n"
    "    line-height: 1.45;\n"
    "}\n"
    ".ftd-kv-k { color: #6b7280; font-weight: 600; }\n"
    ".ftd-kv-v { color: #1f2937; font-weight: 500; }\n"
    ".ftd-ohlc-bar {\n"
    "    font-size: 0.88rem;\n"
    "    color: #374151;\n"
    "    margin: 4px 0 6px 2px;\n"
    "    display: flex;\n"
    "    flex-wrap: wrap;\n"
    "    gap: 8px;\n"
    "    align-items: center;\n"
    "    font-variant-numeric: tabular-nums;\n"
    "}\n"
    ".ftd-legend-line {\n"
    "    font-size: 0.8rem;\n"
    "    color: #4b5563;\n"
    "    margin: 6px 0 14px 0;\n"
    "    line-height: 1.6;\n"
    "}\n"
    "/* 마크 미너비니 VCP 다크 카드 · 윌리엄 오닐 살 자리 배너 */\n"
    ".vcp-dark-head {\n"
    "    background: #131518;\n"
    "    color: #f8fafc;\n"
    "    padding: 16px 20px 12px 20px;\n"
    "    border-radius: 12px 12px 0 0;\n"
    "    border: 1px solid #26292e;\n"
    "    border-bottom: none;\n"
    "}\n"
    ".vcp-dark-panel {\n"
    "    background: #131518;\n"
    "    color: #f1f5f9;\n"
    "    padding: 14px 18px;\n"
    "    border-radius: 0 0 12px 12px;\n"
    "    border: 1px solid #26292e;\n"
    "    border-top: none;\n"
    "    min-height: 370px;\n"
    "    box-sizing: border-box;\n"
    "    font-size: 13.5px;\n"
    "}\n"
    ".cwh-banner {\n"
    "    background: #f8fafc;\n"
    "    border: 1px solid #e2e8f0;\n"
    "    border-left: 4px solid #e11d48;\n"
    "    border-radius: 12px;\n"
    "    padding: 12px 16px;\n"
    "    margin: 6px 0 10px 0;\n"
    "    color: #111827;\n"
    "    font-size: 0.9rem;\n"
    "    line-height: 1.55;\n"
    "}\n"
    "/* 모바일 전용: 상단 네비게이션 컨테이너(.st-key-top_nav_bar)만 가로 한 줄 스와이프 적용 */\n"
    "@media (max-width: 768px) {\n"
    "    .block-container {\n"
    "        padding-top: 2.2rem !important;\n"
    "        padding-left: 0.75rem !important;\n"
    "        padding-right: 0.75rem !important;\n"
    "    }\n"
    "    .brand-bar { padding: 10px 14px; margin-bottom: 8px; }\n"
    "    .brand-title { font-size: 1.25rem; }\n"
    "    .brand-sub { font-size: 0.76rem; }\n"
    "    .blog-link-btn { font-size: 0.78rem; padding: 6px 12px; }\n"
    "    .bt-card { padding: 16px 16px; }\n"
    "    .bt-val-lg { font-size: 1.45rem; }\n"
    "    .bt-val-md { font-size: 1.12rem; }\n"
    "    .vcp-dark-panel { min-height: auto; }\n"
    "    .st-key-top_nav_bar div[data-testid='stHorizontalBlock'] {\n"
    "        flex-wrap: nowrap !important;\n"
    "        overflow-x: auto !important;\n"
    "        -webkit-overflow-scrolling: touch;\n"
    "        gap: 6px !important;\n"
    "        padding-bottom: 4px;\n"
    "        scrollbar-width: none;\n"
    "    }\n"
    "    .st-key-top_nav_bar div[data-testid='stHorizontalBlock']::-webkit-scrollbar {\n"
    "        display: none;\n"
    "    }\n"
    "    .st-key-top_nav_bar div[data-testid='stHorizontalBlock'] > div {\n"
    "        flex: 0 0 auto !important;\n"
    "        width: auto !important;\n"
    "        min-width: max-content !important;\n"
    "    }\n"
    "    .st-key-top_nav_bar button {\n"
    "        white-space: nowrap !important;\n"
    "        padding-left: 11px !important;\n"
    "        padding-right: 11px !important;\n"
    "        min-height: 36px !important;\n"
    "        font-size: 0.86rem !important;\n"
    "    }\n"
    "}\n"
    "</style>",
    unsafe_allow_html=True,
)


# -----------------------------------------------------------------------------
# 3. 비밀번호 · 시간 스케줄 · HTTP 유틸리티
# -----------------------------------------------------------------------------
def get_admin_password() -> str:
    """Streamlit Secrets 또는 환경변수에서 별도 관리자 비밀번호를 가져옵니다. (초기 비밀번호 없음)"""
    try:
        pw = str(st.secrets.get("ADMIN_PASSWORD", "")).strip()
        if pw:
            return pw
    except Exception:
        pass
    return str(os.environ.get("ADMIN_PASSWORD", "")).strip()


def get_blog_url() -> str:
    """세션, Streamlit Secrets(BLOG_URL), 환경변수 순으로 블로그 주소를 반환합니다."""
    custom = str(st.session_state.get("custom_blog_url", "")).strip()
    if custom:
        return custom
    try:
        url = str(st.secrets.get("BLOG_URL", "")).strip()
        if url:
            return url
    except Exception:
        pass
    env_url = str(os.environ.get("BLOG_URL", "")).strip()
    return env_url if env_url else DEFAULT_BLOG_URL


def get_refresh_slots() -> tuple[str, str]:
    """
    현재 한국시간(KST) 기준으로 평일 09:00 ~ 20:00 사이 30분 단위 갱신 슬롯 키와 라벨을 반환합니다.
    주말·공휴일이나 개장 전(09:00 이전)에는 직전 거래일 마감 슬롯을 유지합니다.
    """
    now_kst = datetime.now(KST)
    today = now_kst.date()

    # 주말·공휴일에는 직전 거래일 20:00 마감 슬롯 고정
    if is_krx_holiday(today):
        chosen_dt = get_last_trading_day(today)
        chosen_hm = SCHEDULED_UPDATE_TIMES[-1]
        dt_str = chosen_dt.strftime("%Y-%m-%d")
        tm_str = f"{chosen_hm[0]:02d}:{chosen_hm[1]:02d}"
        return f"{dt_str}_{tm_str}_{CACHE_SCHEMA_VER}", f"{dt_str} {tm_str} 기준 (휴장일)"

    cur_hm = (now_kst.hour, now_kst.minute)
    chosen_dt = today
    chosen_hm = None
    next_hm = None

    for h, m in SCHEDULED_UPDATE_TIMES:
        if cur_hm >= (h, m):
            chosen_hm = (h, m)
        elif next_hm is None:
            next_hm = (h, m)

    # 09:00 개장 전에는 직전 거래일 마감 슬롯 유지
    if chosen_hm is None:
        chosen_dt = get_last_trading_day(today - timedelta(days=1))
        chosen_hm = SCHEDULED_UPDATE_TIMES[-1]
        dt_str = chosen_dt.strftime("%Y-%m-%d")
        tm_str = f"{chosen_hm[0]:02d}:{chosen_hm[1]:02d}"
        return f"{dt_str}_{tm_str}_{CACHE_SCHEMA_VER}", f"{dt_str} {tm_str} 기준 (09:00 개장 후 30분 갱신)"

    dt_str = chosen_dt.strftime("%Y-%m-%d")
    tm_str = f"{chosen_hm[0]:02d}:{chosen_hm[1]:02d}"
    slot_key = f"{dt_str}_{tm_str}_{CACHE_SCHEMA_VER}"
    if next_hm is not None:
        next_str = f"{next_hm[0]:02d}:{next_hm[1]:02d}"
        slot_label = f"{dt_str} {tm_str} 기준 · 다음 갱신 {next_str}"
    else:
        slot_label = f"{dt_str} {tm_str} 기준"
    return slot_key, slot_label


def _http_get_bytes(url: str, timeout: int = 8, extra_headers: dict | None = None) -> bytes | None:
    """공통 HTTP GET 바이트 요청 (오류 시 None 반환)"""
    headers = dict(HTTP_HEADERS)
    if extra_headers:
        headers.update(extra_headers)
    req = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return resp.read()
    except Exception:
        return None


def _http_get_json(url: str, timeout: int = 8, extra_headers: dict | None = None):
    """공통 HTTP GET JSON 요청 (오류 시 None 반환)"""
    raw = _http_get_bytes(url, timeout=timeout, extra_headers=extra_headers)
    if not raw:
        return None
    try:
        return json.loads(raw.decode("utf-8", errors="ignore"))
    except Exception:
        return None


@st.cache_data(ttl=3600, show_spinner=False)
def get_server_outbound_ip() -> str:
    """키움 REST API IP 등록 안내용 현재 서버 외부 IP 조회"""
    for url in ("https://api.ipify.org?format=json", "https://ifconfig.me/ip"):
        raw = _http_get_bytes(url, timeout=4)
        if not raw:
            continue
        txt = raw.decode("utf-8", errors="ignore").strip()
        if txt.startswith("{"):
            try:
                return str(json.loads(txt).get("ip", "확인 불가"))
            except Exception:
                pass
        elif re.match(r"^\d{1,3}(\.\d{1,3}){3}$", txt):
            return txt
    return "확인 불가"


# -----------------------------------------------------------------------------
# 4. 키움증권 공식 REST API 연동 (api.kiwoom.com / mockapi.kiwoom.com)
# -----------------------------------------------------------------------------
def _clean_kiwoom_num(val) -> float:
    if val is None:
        return 0.0
    s = re.sub(r"[^0-9.\-]", "", str(val))
    try:
        return abs(float(s)) if s else 0.0
    except Exception:
        return 0.0


def get_kiwoom_config() -> tuple[str, str, str]:
    """세션 또는 Streamlit Secrets에서 키움 REST API 설정을 읽습니다."""
    app_key = st.session_state.get("kw_appkey", "")
    sec_key = st.session_state.get("kw_secretkey", "")
    env = st.session_state.get("kw_env", "")
    try:
        if not app_key:
            app_key = str(st.secrets.get("KIWOOM_APP_KEY", "")).strip()
        if not sec_key:
            sec_key = str(st.secrets.get("KIWOOM_SECRET_KEY", "")).strip()
        if not env:
            env = str(st.secrets.get("KIWOOM_ENV", "mock")).strip().lower()
    except Exception:
        pass
    if env not in ("mock", "real"):
        env = "mock"
    return app_key, sec_key, env


def _kiwoom_base_url(env: str) -> str:
    return "https://api.kiwoom.com" if env == "real" else "https://mockapi.kiwoom.com"


@st.cache_data(ttl=43200, show_spinner=False)
def kiwoom_issue_token(app_key: str, secret_key: str, env: str = "mock") -> tuple[str | None, str]:
    """키움 REST API OAuth2 접근 토큰(au10001)을 발급받습니다."""
    if not app_key or not secret_key:
        return None, "AppKey와 SecretKey를 입력해 주세요."
    url = f"{_kiwoom_base_url(env)}/oauth2/token"
    payload = json.dumps({
        "grant_type": "client_credentials",
        "appkey": app_key,
        "secretkey": secret_key,
    }).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=payload,
        headers={"Content-Type": "application/json;charset=UTF-8"},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=8) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        token = data.get("token") or data.get("access_token")
        if token:
            return str(token), ""
        return None, f"토큰 발급 실패: {data.get('return_msg', data)}"
    except Exception as exc:
        return None, f"키움 API 연결 오류: {exc}"


def kiwoom_fetch_stock_info(code: str, token: str, env: str = "mock") -> tuple[dict | None, str]:
    """키움 REST API 주식기본정보요청(ka10001)"""
    url = f"{_kiwoom_base_url(env)}/api/dostk/stkinfo"
    payload = json.dumps({"stk_cd": code}).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=payload,
        headers={
            "Content-Type": "application/json;charset=UTF-8",
            "authorization": f"Bearer {token}",
            "api-id": "ka10001",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=8) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        if str(data.get("return_code", "0")) == "0":
            return data, ""
        return None, str(data.get("return_msg", "조회 실패"))
    except Exception as exc:
        return None, str(exc)


def kiwoom_fetch_daily_chart(code: str, token: str, env: str = "mock") -> pd.DataFrame | None:
    """키움 REST API 주식일봉차트조회(ka10081)"""
    if not token:
        return None
    url = f"{_kiwoom_base_url(env)}/api/dostk/chart"
    base_dt = datetime.now(KST).strftime("%Y%m%d")
    payload = json.dumps({
        "stk_cd": code,
        "base_dt": base_dt,
        "upd_stkpc_tp": "1",
    }).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=payload,
        headers={
            "Content-Type": "application/json;charset=UTF-8",
            "authorization": f"Bearer {token}",
            "api-id": "ka10081",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=8) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        rows = data.get("stk_dt_pole_chart_qry") or data.get("output") or []
        if not rows:
            return None
        parsed = []
        for r in rows:
            dt_s = str(r.get("dt", "")).strip()
            if len(dt_s) != 8:
                continue
            parsed.append({
                "Date": pd.to_datetime(dt_s, format="%Y%m%d"),
                "Open": _clean_kiwoom_num(r.get("open_pric")),
                "High": _clean_kiwoom_num(r.get("high_pric")),
                "Low": _clean_kiwoom_num(r.get("low_pric")),
                "Close": _clean_kiwoom_num(r.get("cur_prc")),
                "Volume": _clean_kiwoom_num(r.get("trde_qty")),
            })
        if not parsed:
            return None
        df = pd.DataFrame(parsed).drop_duplicates(subset=["Date"]).set_index("Date").sort_index()
        return df[df["Close"] > 0]
    except Exception:
        return None


# -----------------------------------------------------------------------------
# 5. 실시간 지수 · 분봉 차트 · 선물 데이터 수집
# -----------------------------------------------------------------------------
def _parse_float(val, default: float = 0.0) -> float:
    if val is None:
        return default
    s = re.sub(r"[^0-9.\-]", "", str(val))
    try:
        return float(s) if s not in ("", "-", ".") else default
    except Exception:
        return default


def _fetch_realtime_kr_index(index_code: str) -> dict | None:
    """
    4중 안전망으로 코스피(KOSPI) / 코스닥(KOSDAQ) 실시간 지수를 수집합니다.
    휴장일(주말·공휴일)에는 호출하지 않으며, 실제 체결/거래일 날짜를 우선 사용합니다.
    """
    now_kst = datetime.now(KST)
    if is_krx_holiday(now_kst.date()):
        return None
    today_str = now_kst.strftime("%Y-%m-%d")

    # 1) 네이버 모바일 basic API (실제 거래일 localTradedAt 제공 — 가장 정확)
    try:
        mob_url = f"https://m.stock.naver.com/api/index/{index_code}/basic"
        j = _http_get_json(mob_url, timeout=6)
        if j and j.get("closePrice"):
            nv = _parse_float(j.get("closePrice"))
            local_dt = str(j.get("localTradedAt", "")).strip()[:10]
            if nv > 100 and len(local_dt) == 10 and local_dt == today_str:
                return {
                    "date": local_dt,
                    "open": _parse_float(j.get("openPrice"), nv) or nv,
                    "high": _parse_float(j.get("highPrice"), nv) or nv,
                    "low": _parse_float(j.get("lowPrice"), nv) or nv,
                    "close": nv,
                    "volume": _parse_float(j.get("accumulatedTradingVolume"), 0.0),
                }
    except Exception:
        pass

    # 2) 네이버 실시간 Polling API (thistime에서 실제 거래일 확인)
    try:
        poll_url = f"https://polling.finance.naver.com/api/realtime?query=SERVICE_INDEX:{index_code}"
        j = _http_get_json(poll_url, timeout=6)
        if j and "result" in j:
            areas = j["result"].get("areas", [])
            if areas and areas[0].get("datas"):
                d = areas[0]["datas"][0]
                thistime = str(d.get("thistime", "")).strip()
                rt_dt = (
                    f"{thistime[:4]}-{thistime[4:6]}-{thistime[6:8]}"
                    if len(thistime) >= 8 and thistime[:8].isdigit()
                    else ""
                )
                nv = _parse_float(d.get("nv"))
                if nv > 10000:
                    nv = nv / 100.0
                if nv > 100 and rt_dt == today_str:
                    ov = _parse_float(d.get("ov"), nv)
                    hv = _parse_float(d.get("hv"), nv)
                    lv = _parse_float(d.get("lv"), nv)
                    if ov > 10000:
                        ov /= 100.0
                    if hv > 10000:
                        hv /= 100.0
                    if lv > 10000:
                        lv /= 100.0
                    aq = _parse_float(d.get("aq"), 0.0)
                    return {
                        "date": rt_dt,
                        "open": ov or nv,
                        "high": max(hv or nv, nv),
                        "low": min(lv or nv, nv),
                        "close": nv,
                        "volume": aq,
                    }
    except Exception:
        pass

    # 3) Yahoo Finance (실제 regularMarketTime 날짜 검증)
    try:
        y_sym = "%5EKS11" if index_code == "KOSPI" else "%5EKQ11"
        y_url = f"https://query1.finance.yahoo.com/v8/finance/chart/{y_sym}?range=5d&interval=1d"
        j = _http_get_json(y_url, timeout=6)
        res = (j or {}).get("chart", {}).get("result", [None])[0]
        if res:
            meta = res.get("meta", {})
            nv = _parse_float(meta.get("regularMarketPrice"))
            ts = meta.get("regularMarketTime")
            if nv > 100 and ts:
                dt_str = datetime.fromtimestamp(ts, tz=KST).strftime("%Y-%m-%d")
                if dt_str == today_str:
                    return {
                        "date": dt_str,
                        "open": _parse_float(meta.get("regularMarketDayOpen"), nv) or nv,
                        "high": _parse_float(meta.get("regularMarketDayHigh"), nv) or nv,
                        "low": _parse_float(meta.get("regularMarketDayLow"), nv) or nv,
                        "close": nv,
                        "volume": _parse_float(meta.get("regularMarketVolume"), 0.0),
                    }
    except Exception:
        pass

    return None


def _fetch_yahoo_daily(symbol: str, days: int = 420) -> pd.DataFrame | None:
    """Yahoo Finance 일봉 백업 수집"""
    y_range = "2y" if days > 260 else "1y"
    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{urllib.parse.quote(symbol)}?range={y_range}&interval=1d"
    j = _http_get_json(url, timeout=8)
    res = (j or {}).get("chart", {}).get("result", [None])[0]
    if not res:
        return None
    ts = res.get("timestamp") or []
    q = (res.get("indicators", {}).get("quote") or [{}])[0]
    opens = q.get("open") or []
    highs = q.get("high") or []
    lows = q.get("low") or []
    closes = q.get("close") or []
    vols = q.get("volume") or []
    rows = []
    for i, t in enumerate(ts):
        c = closes[i] if i < len(closes) else None
        if c is None or (isinstance(c, float) and math.isnan(c)) or c <= 0:
            continue
        dt = pd.Timestamp(datetime.fromtimestamp(t, tz=KST).strftime("%Y-%m-%d"))
        o = opens[i] if i < len(opens) and opens[i] else c
        h = highs[i] if i < len(highs) and highs[i] else c
        l = lows[i] if i < len(lows) and lows[i] else c
        v = vols[i] if i < len(vols) and vols[i] else 0.0
        rows.append({"Date": dt, "Open": float(o), "High": float(h), "Low": float(l), "Close": float(c), "Volume": float(v)})
    if not rows:
        return None
    return pd.DataFrame(rows).drop_duplicates(subset=["Date"]).set_index("Date").sort_index()


@st.cache_data(ttl=43200, max_entries=1, show_spinner=False)
def load_index_data(refresh_slot: str) -> tuple[pd.DataFrame, pd.DataFrame]:
    """코스피/코스닥 일봉 + 개장일 오전 9시 이후 실시간 지수 병합"""
    start_dt = (datetime.now(KST) - timedelta(days=520)).strftime("%Y-%m-%d")

    def _load_one(fdr_sym: str, naver_code: str, yahoo_sym: str) -> pd.DataFrame:
        df = pd.DataFrame()
        if fdr is not None:
            try:
                df = fdr.DataReader(fdr_sym, start_dt)
            except Exception:
                df = pd.DataFrame()
        if df is None or df.empty:
            ydf = _fetch_yahoo_daily(yahoo_sym, days=420)
            if ydf is not None:
                df = ydf

        if df is None or df.empty:
            return pd.DataFrame(columns=["Open", "High", "Low", "Close", "Volume"])

        df = df[["Open", "High", "Low", "Close", "Volume"]].copy()
        df.index = pd.to_datetime(df.index).tz_localize(None)
        df = df.dropna(subset=["Close"]).sort_index()
        # 주말 및 KRX 공휴일 행이 섞여 들어온 경우 제거 (거래일 수 정확도 보장)
        df = df[[not is_krx_holiday(ts.date()) for ts in df.index]]

        # 개장일(주말·공휴일 제외) 오전 9시 이후 실시간 지수 병합
        now_kst = datetime.now(KST)
        if not is_krx_holiday(now_kst.date()) and (now_kst.hour, now_kst.minute) >= (9, 0):
            rt = _fetch_realtime_kr_index(naver_code)
            if rt and rt["close"] > 0:
                rt_ts = pd.Timestamp(rt["date"])
                if not is_krx_holiday(rt_ts.date()) and (df.empty or rt_ts >= df.index[-1]):
                    df.loc[rt_ts, "Open"] = rt["open"]
                    df.loc[rt_ts, "High"] = rt["high"]
                    df.loc[rt_ts, "Low"] = rt["low"]
                    df.loc[rt_ts, "Close"] = rt["close"]
                    if rt["volume"] > 0:
                        df.loc[rt_ts, "Volume"] = rt["volume"]
                    elif pd.isna(df.loc[rt_ts, "Volume"]):
                        df.loc[rt_ts, "Volume"] = float(df["Volume"].iloc[-2]) if len(df) > 1 else 0.0
                    df = df.sort_index()
        return df

    ks = _load_one("KS11", "KOSPI", "^KS11")
    kq = _load_one("KQ11", "KOSDAQ", "^KQ11")
    return ks, kq


@st.cache_data(ttl=43200, max_entries=1, show_spinner=False)
def load_ftd_indices_data(refresh_slot: str) -> dict[str, pd.DataFrame]:
    """
    FTD 확인용 4대 지수(NASDAQ, S&P 500, KOSPI, KOSDAQ) 장기 일봉(2014년~현재)을 병렬 수집합니다.
    """
    specs = [
        ("NASDAQ", "^IXIC", "IXIC", False),
        ("S&P 500", "^GSPC", "US500", False),
        ("KOSPI", "^KS11", "KS11", True),
        ("KOSDAQ", "^KQ11", "KQ11", True),
    ]

    def _fetch_long(name: str, y_sym: str, fdr_sym: str, is_kr: bool) -> tuple[str, pd.DataFrame]:
        df = pd.DataFrame()
        # 1) Yahoo Finance 15년 일봉 (4개 지수 모두 빠르고 일관된 OHLCV 제공)
        try:
            url = (
                f"https://query1.finance.yahoo.com/v8/finance/chart/"
                f"{urllib.parse.quote(y_sym)}?range=15y&interval=1d"
            )
            j = _http_get_json(url, timeout=10)
            res = (j or {}).get("chart", {}).get("result", [None])[0]
            if res:
                ts = res.get("timestamp") or []
                q = (res.get("indicators", {}).get("quote") or [{}])[0]
                opens = q.get("open") or []
                highs = q.get("high") or []
                lows = q.get("low") or []
                closes = q.get("close") or []
                vols = q.get("volume") or []
                tz_ref = KST if is_kr else timezone(timedelta(hours=-5))
                rows = []
                for i, t in enumerate(ts):
                    c = closes[i] if i < len(closes) else None
                    if c is None or (isinstance(c, float) and math.isnan(c)) or c <= 0:
                        continue
                    dt = pd.Timestamp(datetime.fromtimestamp(t, tz=tz_ref).strftime("%Y-%m-%d"))
                    o = opens[i] if i < len(opens) and opens[i] and not math.isnan(opens[i]) else c
                    h = highs[i] if i < len(highs) and highs[i] and not math.isnan(highs[i]) else c
                    l = lows[i] if i < len(lows) and lows[i] and not math.isnan(lows[i]) else c
                    v = vols[i] if i < len(vols) and vols[i] and not math.isnan(vols[i]) else 0.0
                    rows.append({
                        "Date": dt,
                        "Open": float(o),
                        "High": float(max(h, o, c)),
                        "Low": float(min(l, o, c)),
                        "Close": float(c),
                        "Volume": float(max(0.0, v)),
                    })
                if rows:
                    df = pd.DataFrame(rows).drop_duplicates(subset=["Date"]).set_index("Date").sort_index()
        except Exception:
            df = pd.DataFrame()

        # 2) 백업: FinanceDataReader
        if (df is None or len(df) < 120) and fdr is not None:
            try:
                fdf = fdr.DataReader(fdr_sym, "2014-01-01")
                if fdf is not None and not fdf.empty:
                    fdf = fdf[["Open", "High", "Low", "Close", "Volume"]].copy()
                    fdf.index = pd.to_datetime(fdf.index).tz_localize(None)
                    df = fdf.dropna(subset=["Close"]).sort_index()
            except Exception:
                pass

        if df is not None and not df.empty:
            df = df[df.index >= pd.Timestamp("2014-01-01")].copy()
            if is_kr:
                df = df[[not is_krx_holiday(ts.date()) for ts in df.index]]
        return name, df

    out: dict[str, pd.DataFrame] = {}
    with ThreadPoolExecutor(max_workers=4) as pool:
        futs = [pool.submit(_fetch_long, *sp) for sp in specs]
        for fut in as_completed(futs):
            nm, df_res = fut.result()
            out[nm] = df_res
    return out


def analyze_ftd_series(df: pd.DataFrame, corr_threshold: float = 0.06, ftd_min_gain: float = 0.0125) -> dict:
    """
    윌리엄 오닐 / IBD 방식의 팔로스루 데이(FTD) 상태 머신을 전체 일봉에 적용합니다.
    - 조정 진입: 상승추세 고점 종가 대비 -6% 이상 하락 마감
    - 랠리 1일차(D1): 상승 마감 또는 하락 마감이지만 장중 변동폭의 상단 절반 이상 회복(D1 pink)
    - 리셋: 랠리 중 일중 저가가 랠리 저점(D1 저가) 아래로 이탈 시 카운트 리셋
    - FTD: 랠리 4일차 이상 + 전일 대비 +1.25% 이상 상승 + 전일 대비 거래량 증가(>= 1.0배)
    - FTD 이후: 전고점 종가 회복 시 성공, 랠리 저점 아래 마감 시 Rejected, 고점 대비 -6% 하락 시 Correction -6%
    """
    empty_res = {
        "state": "데이터 대기",
        "short_badge": "대기",
        "dot_cls": "ftd-dot-rally",
        "box_cls": "ftd-box-rally",
        "latest_date": "-",
        "latest_bar": {},
        "state_since": "-",
        "events": [],
        "ftd_records": [],
        "current_rally": None,
        "current_ftd": None,
        "peak_close": 0.0,
        "peak_date": "-",
        "pre_corr_high": 0.0,
        "corr_trigger_price": 0.0,
        "start_year": 2014,
    }
    if df is None or len(df) < 30:
        return empty_res

    work = df[["Open", "High", "Low", "Close", "Volume"]].copy().dropna(subset=["Close"]).sort_index()
    if len(work) < 30:
        return empty_res

    vol_ma50 = work["Volume"].rolling(50, min_periods=10).mean().fillna(0.0).values
    dates = work.index
    opens = work["Open"].values.astype(float)
    highs = work["High"].values.astype(float)
    lows = work["Low"].values.astype(float)
    closes = work["Close"].values.astype(float)
    vols = work["Volume"].values.astype(float)

    n = len(work)
    mode = "UPTREND"  # UPTREND | CORRECTION | RALLY
    peak_close = closes[0]
    peak_date = dates[0]
    pre_corr_high = closes[0]
    state_since = dates[0]

    rally_day = 0
    rally_low = 0.0
    rally_start_date = None
    rally_start_idx = -1
    day_status_labels: list[str] = [""] * n

    events: list[dict] = []
    ftd_records: list[dict] = []
    active_ftd: dict | None = None

    def _is_d1_candidate(i: int) -> tuple[bool, bool]:
        """(D1 여부, pink_day 여부) 반환"""
        if i <= 0:
            return False, False
        if closes[i] > closes[i - 1]:
            return True, False
        rng = highs[i] - lows[i]
        if rng > 0 and (closes[i] - lows[i]) / rng >= 0.5:
            return True, True
        return False, False

    for i in range(1, n):
        dt = dates[i]
        dt_str = dt.strftime("%Y-%m-%d")
        c = closes[i]
        prev_c = closes[i - 1]
        h = highs[i]
        l = lows[i]
        v = vols[i]
        prev_v = vols[i - 1]
        chg = (c - prev_c) / max(prev_c, 1e-9)
        vol_ratio = (v / prev_v) if prev_v > 0 else 1.0
        good_vol = bool(vol_ma50[i] > 0 and v >= vol_ma50[i])

        if mode == "UPTREND":
            if c > peak_close:
                peak_close = c
                peak_date = dt

            if active_ftd is not None:
                days_since_ftd = i - active_ftd["ftd_idx"]
                if c > active_ftd["peak_close"]:
                    active_ftd["peak_close"] = c
                    active_ftd["peak_date"] = dt_str

                # 분산일(DD) 판정: -0.2% 이하 하락 & 거래량 >= 전일
                is_dd = (chg <= -0.002) and (prev_v > 0 and v >= prev_v)
                if is_dd and active_ftd["first_dd_date"] is None:
                    active_ftd["first_dd_date"] = dt_str
                    active_ftd["dd_notes"].append(f"DD {dt.month}/{dt.day}")
                    events.append({"date": dt_str, "idx": i, "kind": "DD", "label": "DD", "low": l})
                if is_dd and 1 <= days_since_ftd <= 3:
                    active_ftd["dd_notes"].append(f"{dt.month}/{dt.day} FTD 뒤 3일 안에 분산일")
                elif is_dd and 4 <= days_since_ftd <= 5:
                    active_ftd["dd_notes"].append(f"{dt.month}/{dt.day} FTD 뒤 4~5일째에 분산일")

                # FTD 당일 저가 아래 마감 주의
                if not active_ftd["broke_ftd_low"] and c < active_ftd["ftd_low"]:
                    active_ftd["broke_ftd_low"] = True
                    active_ftd["dd_notes"].append(f"{dt.month}/{dt.day} FTD 당일 저가 아래로 마감")

                # 성공 확정 체크 (조정 전 고점 종가 이상 회복)
                if not active_ftd["succeeded"] and c >= active_ftd["pre_corr_high"]:
                    active_ftd["succeeded"] = True
                    active_ftd["success_date"] = dt_str
                    active_ftd["result_code"] = "SUCCESS_HOLD"
                    active_ftd["result_text"] = "성공 · 유지 중"
                    active_ftd["result_detail"] = f"{dt.strftime('%y-%m-%d')} · 조정 전 고점 회복"

                # 실패 / 재조정 판정
                if not active_ftd["succeeded"] and c < active_ftd["rally_low"]:
                    active_ftd["result_code"] = "REJECTED"
                    active_ftd["result_text"] = "Rejected"
                    active_ftd["result_detail"] = f"{dt.strftime('%y-%m-%d')} · 랠리 저점 아래 마감"
                    active_ftd["end_date"] = dt_str
                    events.append({"date": dt_str, "idx": i, "kind": "REJECTED", "label": "Rejected", "low": l})
                    pre_corr_high = max(active_ftd["pre_corr_high"], active_ftd["peak_close"])
                    active_ftd = None
                    mode = "CORRECTION"
                    state_since = dt
                    rally_day = 0
                    day_status_labels[i] = "조정 진입"
                    continue

                if c <= active_ftd["peak_close"] * (1.0 - corr_threshold):
                    if active_ftd["succeeded"]:
                        active_ftd["result_code"] = "SUCCESS"
                        active_ftd["result_text"] = "성공"
                    else:
                        active_ftd["result_code"] = "CORRECTION"
                        active_ftd["result_text"] = "Correction -6%"
                        active_ftd["result_detail"] = f"{dt.strftime('%y-%m-%d')} · FTD 뒤 고점에서 다시 조정, 랠리 끝"
                    active_ftd["end_date"] = dt_str
                    events.append({"date": dt_str, "idx": i, "kind": "CORRECTION", "label": "Correction -6%", "low": l})
                    pre_corr_high = active_ftd["peak_close"]
                    peak_close = c
                    peak_date = dt
                    active_ftd = None
                    mode = "CORRECTION"
                    state_since = dt
                    rally_day = 0
                    day_status_labels[i] = "조정 진입"
                    continue

                day_status_labels[i] = "상승추세" if active_ftd["succeeded"] else "FTD 뒤 추적 중"
            else:
                if c <= peak_close * (1.0 - corr_threshold):
                    events.append({"date": dt_str, "idx": i, "kind": "CORRECTION", "label": "Correction -6%", "low": l})
                    pre_corr_high = peak_close
                    mode = "CORRECTION"
                    state_since = dt
                    rally_day = 0
                    day_status_labels[i] = "조정 진입"
                else:
                    day_status_labels[i] = "상승추세"

        elif mode == "CORRECTION":
            ok_d1, is_pink = _is_d1_candidate(i)
            if ok_d1:
                mode = "RALLY"
                rally_day = 1
                rally_low = l
                rally_start_date = dt
                rally_start_idx = i
                state_since = dt
                events.append({
                    "date": dt_str,
                    "idx": i,
                    "kind": "D1_PINK" if is_pink else "D1",
                    "label": "D1 pink" if is_pink else "D1",
                    "low": l,
                })
                day_status_labels[i] = "랠리 1일차"
            else:
                day_status_labels[i] = "조정"

        elif mode == "RALLY":
            # 일중 저가가 랠리 저점 아래로 내려가면 카운트 리셋
            if l < rally_low:
                ok_d1, is_pink = _is_d1_candidate(i)
                if ok_d1:
                    rally_day = 1
                    rally_low = l
                    rally_start_date = dt
                    rally_start_idx = i
                    state_since = dt
                    events.append({
                        "date": dt_str,
                        "idx": i,
                        "kind": "D1_PINK" if is_pink else "D1",
                        "label": "D1 pink" if is_pink else "D1",
                        "low": l,
                    })
                    day_status_labels[i] = "랠리 1일차"
                else:
                    mode = "CORRECTION"
                    rally_day = 0
                    rally_low = 0.0
                    rally_start_date = None
                    day_status_labels[i] = "조정"
                continue

            rally_day += 1
            if rally_day == 7:
                events.append({"date": dt_str, "idx": i, "kind": "D7", "label": "D7", "low": l})

            # FTD 조건 판정 (4일차 이상, +1.25% 이상, 거래량 전일 대비 증가)
            is_ftd = (rally_day >= 4) and (chg >= ftd_min_gain) and (vol_ratio >= 1.0)
            if is_ftd:
                if rally_day <= 7:
                    grade = "최적"
                elif rally_day <= 10:
                    grade = "양호"
                else:
                    grade = "후기"

                rec = {
                    "ftd_date": dt_str,
                    "ftd_idx": i,
                    "rally_day": rally_day,
                    "grade": grade,
                    "chg_pct": round(chg * 100.0, 2),
                    "vol_ratio": round(vol_ratio, 2),
                    "good_vol": good_vol,
                    "rally_low": rally_low,
                    "rally_start_date": rally_start_date.strftime("%Y-%m-%d") if rally_start_date is not None else dt_str,
                    "ftd_low": l,
                    "pre_corr_high": pre_corr_high,
                    "peak_close": c,
                    "peak_date": dt_str,
                    "succeeded": c >= pre_corr_high,
                    "success_date": dt_str if c >= pre_corr_high else None,
                    "result_code": "SUCCESS_HOLD" if c >= pre_corr_high else "HOLD",
                    "result_text": "성공 · 유지 중" if c >= pre_corr_high else "유지 중",
                    "result_detail": f"{dt.strftime('%y-%m-%d')} · 조정 전 고점 회복" if c >= pre_corr_high else "",
                    "end_date": None,
                    "first_dd_date": None,
                    "broke_ftd_low": False,
                    "dd_notes": [],
                }
                ftd_records.append(rec)
                active_ftd = rec
                mode = "UPTREND"
                peak_close = c
                peak_date = dt
                state_since = dt
                events.append({
                    "date": dt_str,
                    "idx": i,
                    "kind": "FTD",
                    "label": f"FTD D{rally_day}" + ("<br>Good vol" if good_vol else ""),
                    "low": l,
                })
                day_status_labels[i] = f"FTD D{rally_day}"
            else:
                day_status_labels[i] = f"랠리 {rally_day}일차"

    # 최신 거래일 요약
    last_i = n - 1
    last_dt = dates[last_i]
    last_c = closes[last_i]
    prev_c = closes[last_i - 1]
    last_chg = (last_c - prev_c) / max(prev_c, 1e-9) * 100.0
    last_vr = (vols[last_i] / vols[last_i - 1]) if vols[last_i - 1] > 0 else 1.0
    latest_bar = {
        "date": last_dt.strftime("%Y-%m-%d"),
        "open": opens[last_i],
        "high": highs[last_i],
        "low": lows[last_i],
        "close": last_c,
        "chg_pct": round(last_chg, 2),
        "vol": vols[last_i],
        "vol_ratio": round(last_vr, 2),
        "status_label": day_status_labels[last_i] or ("상승추세" if mode == "UPTREND" else "조정"),
    }

    # 상단 배지 및 상태 문자열 생성
    if mode == "UPTREND":
        if active_ftd is not None and not active_ftd["succeeded"]:
            d_plus = last_i - active_ftd["ftd_idx"]
            ftd_dt_obj = pd.Timestamp(active_ftd["ftd_date"])
            short_badge = f"상승추세 · FTD {ftd_dt_obj.month}/{ftd_dt_obj.day} D+{d_plus}"
            state_title = short_badge
        else:
            short_badge = "상승추세"
            state_title = "상승추세"
        dot_cls = "ftd-dot-up"
        box_cls = "ftd-box-up"
    elif mode == "RALLY":
        short_badge = f"랠리 시도 {rally_day}일차"
        state_title = short_badge
        dot_cls = "ftd-dot-rally"
        box_cls = "ftd-box-rally"
    else:
        short_badge = "조정"
        state_title = "조정"
        dot_cls = "ftd-dot-corr"
        box_cls = "ftd-box-corr"

    ref_peak = active_ftd["peak_close"] if active_ftd is not None else peak_close
    ref_peak_dt = active_ftd["peak_date"] if active_ftd is not None else peak_date.strftime("%Y-%m-%d")
    corr_trigger_price = ref_peak * (1.0 - corr_threshold)

    current_rally_info = None
    if mode == "RALLY":
        current_rally_info = {
            "rally_day": rally_day,
            "rally_low": rally_low,
            "rally_start_date": rally_start_date.strftime("%Y-%m-%d") if rally_start_date is not None else "-",
            "pre_corr_high": pre_corr_high,
            "pct_from_pre_high": round((last_c - pre_corr_high) / max(pre_corr_high, 1e-9) * 100.0, 2),
        }

    return {
        "mode": mode,
        "state": state_title,
        "short_badge": short_badge,
        "dot_cls": dot_cls,
        "box_cls": box_cls,
        "latest_date": last_dt.strftime("%Y-%m-%d"),
        "latest_bar": latest_bar,
        "state_since": state_since.strftime("%m/%d"),
        "events": events,
        "ftd_records": list(reversed(ftd_records)),
        "current_rally": current_rally_info,
        "current_ftd": active_ftd,
        "last_ftd": ftd_records[-1] if ftd_records else None,
        "peak_close": ref_peak,
        "peak_date": ref_peak_dt,
        "pre_corr_high": pre_corr_high,
        "corr_trigger_price": corr_trigger_price,
        "start_year": int(dates[0].year),
    }


def _fmt_vol_korean(v: float) -> str:
    if v >= 1e8:
        return f"{v / 1e8:.2f}억 주"
    if v >= 1e4:
        return f"{v / 1e4:,.0f}만 주"
    return f"{int(v):,}주"


def build_ftd_chart(
    df: pd.DataFrame,
    analysis: dict,
    period_label: str = "1년",
    focus_date: str | None = None,
) -> go.Figure:
    """
    FTD 확인 3단 차트:
      - Row 1 (64%): OHLC 바 + 우측 기준선 (코멘트가 가격 봉을 가리지 않도록 완전 분리)
      - Row 2 (14%): 거래량 (FTD 초록 강조 + 단발성 이상치 스파이크 98분위수 보정)
      - Row 3 (22%): 하단 코멘트 전용 트랙 (D1 / FTD / DD / Correction / Rejected 3단 레인 자동 분산)
    """
    if df is None or df.empty:
        fig = go.Figure()
        fig.update_layout(height=420, margin=dict(l=12, r=12, t=20, b=20))
        return fig

    work = df[["Open", "High", "Low", "Close", "Volume"]].copy().dropna(subset=["Close"]).sort_index()
    if focus_date:
        try:
            f_ts = pd.Timestamp(focus_date)
            sub = work[(work.index >= f_ts - timedelta(days=95)) & (work.index <= f_ts + timedelta(days=110))].copy()
            if len(sub) < 30:
                sub = work.tail(180).copy()
        except Exception:
            sub = work.tail(250).copy()
    else:
        days_map = {"3개월": 65, "6개월": 130, "1년": 255, "3년": 760, "전체": len(work)}
        take_n = days_map.get(period_label, 255)
        sub = work.tail(take_n).copy()

    x_lbls = [d.strftime("%Y-%m-%d") for d in sub.index]
    x_to_idx = {d: i for i, d in enumerate(x_lbls)}
    x_set = set(x_lbls)
    ftd_date_set = {r["ftd_date"] for r in analysis.get("ftd_records", [])}

    fig = make_subplots(
        rows=3,
        cols=1,
        shared_xaxes=True,
        vertical_spacing=0.02,
        row_heights=[0.64, 0.14, 0.22],
    )

    # Row 1: OHLC 바 (가격 차트 영역 깨끗하게 유지)
    fig.add_trace(
        go.Ohlc(
            x=x_lbls,
            open=sub["Open"],
            high=sub["High"],
            low=sub["Low"],
            close=sub["Close"],
            increasing_line_color="#dc2626",
            decreasing_line_color="#2563eb",
            line=dict(width=1.35),
            name="지수",
            showlegend=False,
        ),
        row=1,
        col=1,
    )

    # Row 2: 거래량 (극단 스파이크 보정으로 일반 거래량 막대 가독성 유지)
    vol_raw = sub["Volume"].fillna(0.0).astype(float).values
    pos_vols = vol_raw[vol_raw > 0]
    vol_cap = float(np.nanpercentile(pos_vols, 98)) * 1.25 if len(pos_vols) >= 5 else float(np.max(vol_raw) if len(vol_raw) else 1.0)
    vol_disp = np.minimum(vol_raw, max(vol_cap, 1.0))
    vol_colors = ["#16a34a" if d in ftd_date_set else "#cbd5e1" for d in x_lbls]

    fig.add_trace(
        go.Bar(
            x=x_lbls,
            y=vol_disp,
            customdata=vol_raw,
            marker_color=vol_colors,
            name="거래량",
            hovertemplate="거래량: %{customdata:,.0f}<extra></extra>",
            showlegend=False,
        ),
        row=2,
        col=1,
    )

    # Row 3: 하단 코멘트 전용 트랙 (동일 x축 카테고리 동기화용 투명 트레이스)
    fig.add_trace(
        go.Scatter(
            x=x_lbls,
            y=[0.5] * len(x_lbls),
            mode="markers",
            marker=dict(opacity=0),
            hoverinfo="skip",
            showlegend=False,
        ),
        row=3,
        col=1,
    )

    # 하단 코멘트 배치 (3개 수평 레인 자동 분산으로 글자끼리 겹침 방지)
    dense_view = len(sub) > 360
    color_map = {
        "D1": "#111827",
        "D1_PINK": "#db2777",
        "D7": "#374151",
        "FTD": "#0f172a",
        "DD": "#d97706",
        "REJECTED": "#dc2626",
        "CORRECTION": "#0284c7",
    }

    vis_events = [ev for ev in analysis.get("events", []) if ev["date"] in x_set]
    if dense_view:
        vis_events = [ev for ev in vis_events if ev["kind"] in ("FTD", "CORRECTION", "REJECTED")]
    vis_events = vis_events[-45:]
    vis_events.sort(key=lambda ev: x_to_idx[ev["date"]])

    lanes_y = [0.80, 0.48, 0.16]
    lane_last_idx = [-999, -999, -999]
    min_gap = max(5, len(x_lbls) // 16)

    for ev in vis_events:
        dt_str = ev["date"]
        idx = x_to_idx[dt_str]
        kind = ev["kind"]

        chosen_lane = None
        for li in range(len(lanes_y)):
            if idx - lane_last_idx[li] >= min_gap:
                chosen_lane = li
                break
        if chosen_lane is None:
            chosen_lane = int(np.argmin(lane_last_idx))

        lane_last_idx[chosen_lane] = idx
        y_pos = lanes_y[chosen_lane]
        lbl_txt = f"<b>{ev['label']}</b>" if kind == "FTD" else ev["label"]
        txt_color = color_map.get(kind, "#111827")

        # 하단 코멘트에서 위쪽 거래량/가격 방향으로 얇은 세로 점선 연결
        fig.add_shape(
            type="line",
            x0=dt_str,
            x1=dt_str,
            y0=y_pos + 0.12,
            y1=1.05,
            xref="x3",
            yref="y3",
            line=dict(color="rgba(148,163,184,0.45)", width=1, dash="dot"),
        )
        fig.add_annotation(
            x=dt_str,
            y=y_pos,
            xref="x3",
            yref="y3",
            text=lbl_txt,
            showarrow=False,
            font=dict(size=10, color=txt_color, family="sans-serif"),
            align="center",
            bgcolor="rgba(255,255,255,0.92)",
            borderpad=1,
        )

    # 현재 상태별 우측 수평 기준선 표시 (Row 1)
    if not focus_date and len(x_lbls) >= 10:
        x_end = x_lbls[-1]
        x_line_start = x_lbls[max(0, len(x_lbls) - 25)]
        mode = analysis.get("mode")
        cur_ftd = analysis.get("current_ftd")
        cur_rally = analysis.get("current_rally")

        def _add_ref_line(y_val: float, text: str, color: str):
            if y_val <= 0:
                return
            fig.add_shape(
                type="line",
                x0=x_line_start,
                x1=x_end,
                y0=y_val,
                y1=y_val,
                line=dict(color=color, width=1.2, dash="dot"),
                row=1,
                col=1,
            )
            fig.add_annotation(
                x=x_end,
                y=y_val,
                text=text,
                showarrow=False,
                xanchor="right",
                yanchor="bottom",
                font=dict(size=10.5, color=color, family="sans-serif"),
                bgcolor="rgba(255,255,255,0.88)",
                row=1,
                col=1,
            )

        if mode == "UPTREND":
            corr_p = float(analysis.get("corr_trigger_price", 0.0))
            _add_ref_line(corr_p, f"조정 진입 종가 {corr_p:,.2f} 이하", "#d97706")
            if cur_ftd is not None and not cur_ftd.get("succeeded"):
                _add_ref_line(float(cur_ftd["pre_corr_high"]), f"조정 전 고점 {cur_ftd['pre_corr_high']:,.2f}", "#16a34a")
                _add_ref_line(float(cur_ftd["rally_low"]), f"실패선(랠리 저점) {cur_ftd['rally_low']:,.2f}", "#dc2626")
        elif mode == "RALLY" and cur_rally is not None:
            _add_ref_line(float(cur_rally["rally_low"]), f"랠리 저점(리셋선) {cur_rally['rally_low']:,.2f}", "#dc2626")

    if focus_date and focus_date in x_set:
        fig.add_vline(x=focus_date, line_dash="dot", line_color="#16a34a", line_width=1.5)

    fig.update_layout(
        height=550,
        xaxis_rangeslider_visible=False,
        margin=dict(l=10, r=64, t=12, b=18),
        plot_bgcolor="#ffffff",
        paper_bgcolor="#ffffff",
        hovermode="x unified",
    )
    fig.update_xaxes(type="category", nticks=7, showgrid=False)
    fig.update_yaxes(side="right", showgrid=True, gridcolor="#f1f5f9", row=1, col=1)
    fig.update_yaxes(side="right", showgrid=False, showticklabels=False, row=2, col=1)
    fig.update_yaxes(range=[0.0, 1.08], showgrid=False, showticklabels=False, zeroline=False, row=3, col=1)
    return fig


def render_ftd_section(refresh_slot_key: str, ks_live_df: pd.DataFrame, kq_live_df: pd.DataFrame) -> None:
    """시장 상황 화면에 4대 지수 FTD 확인 패널을 렌더링합니다."""
    st.markdown(
        '<div class="sec-head"><span class="sec-title">FTD 확인</span>'
        '<span class="sec-sub">NASDAQ · S&amp;P 500 · KOSPI · KOSDAQ 팔로스루 데이 추적</span></div>',
        unsafe_allow_html=True,
    )

    ftd_raw_map = load_ftd_indices_data(refresh_slot_key)
    # KOSPI · KOSDAQ은 최신 실시간 병합 데이터와 동기화
    for nm, live_df in (("KOSPI", ks_live_df), ("KOSDAQ", kq_live_df)):
        base = ftd_raw_map.get(nm)
        if live_df is not None and not live_df.empty:
            if base is None or base.empty:
                ftd_raw_map[nm] = live_df.copy()
            else:
                merged = base.copy()
                last_live_dt = live_df.index[-1]
                if last_live_dt >= merged.index[-1]:
                    merged.loc[last_live_dt, ["Open", "High", "Low", "Close", "Volume"]] = live_df.iloc[-1][["Open", "High", "Low", "Close", "Volume"]]
                    ftd_raw_map[nm] = merged.sort_index()

    index_order = ["NASDAQ", "S&P 500", "KOSPI", "KOSDAQ"]
    analyses = {nm: analyze_ftd_series(ftd_raw_map.get(nm)) for nm in index_order}

    # 1) 상단 4개 지수 상태 배지 선택 버튼
    cur_idx = st.session_state.get("ftd_selected_idx", "KOSPI")
    if cur_idx not in index_order:
        cur_idx = "KOSPI"

    btn_cols = st.columns(4)
    for col, nm in zip(btn_cols, index_order):
        an = analyses[nm]
        icon = "🟢" if an.get("mode") == "UPTREND" else ("🟡" if an.get("mode") == "RALLY" else "🔴")
        lbl = f"{icon} {nm} {an['short_badge']}"
        with col:
            if st.button(
                lbl,
                type="primary" if cur_idx == nm else "secondary",
                use_container_width=True,
                key=f"ftd_idx_btn_{nm}",
            ):
                st.session_state["ftd_selected_idx"] = nm
                st.session_state["ftd_focus_date"] = None
                st.rerun()

    sel_df = ftd_raw_map.get(cur_idx)
    sel_an = analyses[cur_idx]

    if sel_df is None or sel_df.empty:
        st.info(f"{cur_idx} 장기 일봉 데이터를 불러오는 중입니다.")
        return

    # 2) 현재 상태 요약 박스
    lb = sel_an["latest_bar"]
    mode = sel_an.get("mode")
    cur_ftd = sel_an.get("current_ftd")
    last_ftd = sel_an.get("last_ftd")
    cur_rally = sel_an.get("current_rally")

    kv_rows_html = ""
    if mode == "UPTREND":
        if cur_ftd is not None and not cur_ftd.get("succeeded"):
            grade_desc = "최적 (4~7일차)" if cur_ftd["grade"] == "최적" else ("양호 (8~10일차)" if cur_ftd["grade"] == "양호" else "후기 (11일차 이후)")
            pct_to_high = (lb["close"] - cur_ftd["pre_corr_high"]) / max(cur_ftd["pre_corr_high"], 1e-9) * 100.0
            kv_rows_html = (
                f'<div class="ftd-kv-k">FTD</div>'
                f'<div class="ftd-kv-v">{cur_ftd["ftd_date"]} · 랠리 {cur_ftd["rally_day"]}일차 · {grade_desc} · {cur_ftd["chg_pct"]:+.2f}% · 거래량 전일의 {cur_ftd["vol_ratio"]:.2f}배</div>'
                f'<div class="ftd-kv-k">실패 기준</div>'
                f'<div class="ftd-kv-v">종가가 <strong>{cur_ftd["rally_low"]:,.2f}</strong>(랠리 저점) 아래로 마감. 고점 종가에서 다시 6% 내려 마감(지금 기준 {sel_an["corr_trigger_price"]:,.2f} 이하)해도 실패로 봅니다</div>'
                f'<div class="ftd-kv-k">성공 확정</div>'
                f'<div class="ftd-kv-v">종가가 조정 전 고점 <strong>{cur_ftd["pre_corr_high"]:,.2f}</strong> 이상 (지금 {pct_to_high:+.2f}%)</div>'
            )
        else:
            dd_now = (lb["close"] - sel_an["peak_close"]) / max(sel_an["peak_close"], 1e-9) * 100.0
            last_ftd_txt = (
                f'{last_ftd["ftd_date"]} · 랠리 {last_ftd["rally_day"]}일차 · 성공 ({last_ftd["success_date"]})'
                if last_ftd and last_ftd.get("success_date")
                else (f'{last_ftd["ftd_date"]} · 랠리 {last_ftd["rally_day"]}일차 · {last_ftd["result_text"]}' if last_ftd else "이력 없음")
            )
            kv_rows_html = (
                f'<div class="ftd-kv-k">조정 진입 기준</div>'
                f'<div class="ftd-kv-v">종가 <strong>{sel_an["corr_trigger_price"]:,.2f}</strong> 이하. 고점 종가 {sel_an["peak_close"]:,.2f}({sel_an["peak_date"]})에서 6% 내려 마감하면 조정으로 봅니다 (지금 {dd_now:+.2f}%)</div>'
                f'<div class="ftd-kv-k">마지막 FTD</div>'
                f'<div class="ftd-kv-v">{last_ftd_txt}</div>'
            )
    elif mode == "RALLY" and cur_rally is not None:
        kv_rows_html = (
            f'<div class="ftd-kv-k">리셋</div>'
            f'<div class="ftd-kv-v">일중 저가가 <strong>{cur_rally["rally_low"]:,.2f}</strong>(랠리 저점) 아래로 내려가면 카운트 리셋. 그날이 다시 1일차 조건을 채우면 그날부터 새로 셉니다</div>'
            f'<div class="ftd-kv-k">레벨</div>'
            f'<div class="ftd-kv-v">랠리 저점 {cur_rally["rally_low"]:,.2f} · 랠리 시작 {cur_rally["rally_start_date"]} · 조정 전 고점 {cur_rally["pre_corr_high"]:,.2f} (지금 {cur_rally["pct_from_pre_high"]:+.2f}%)</div>'
        )
    else:
        dd_corr = (lb["close"] - sel_an["pre_corr_high"]) / max(sel_an["pre_corr_high"], 1e-9) * 100.0
        kv_rows_html = (
            f'<div class="ftd-kv-k">조정 상태</div>'
            f'<div class="ftd-kv-v">조정 전 고점 <strong>{sel_an["pre_corr_high"]:,.2f}</strong> 대비 {dd_corr:+.2f}%. 상승 마감(또는 하단 회복 Pink day) 출현 시 랠리 1일차(D1) 카운트가 시작됩니다.</div>'
            f'<div class="ftd-kv-k">FTD 조건</div>'
            f'<div class="ftd-kv-v">랠리 4일차 이상 + 전일 대비 +1.25% 이상 상승 + 거래량 전일 대비 증가</div>'
        )

    status_box_html = (
        f'<div class="ftd-status-box {sel_an["box_cls"]}">'
        f'<div class="ftd-head-row">'
        f'<span class="ftd-state-title"><span class="{sel_an["dot_cls"]}"></span>{sel_an["state"]}</span>'
        f'<span class="ftd-state-sub">{cur_idx} {lb["date"]} 종가 {lb["close"]:,.2f} 기준 · {sel_an["state_since"]}부터</span>'
        f'</div>'
        f'<div class="ftd-kv-grid">{kv_rows_html}</div>'
        f'</div>'
    )
    st.markdown(status_box_html, unsafe_allow_html=True)

    # 3) 최신일 OHLC 요약 바
    chg_c = "#dc2626" if lb["chg_pct"] >= 0 else "#2563eb"
    st_c = "#16a34a" if mode == "UPTREND" else ("#d97706" if mode == "RALLY" else "#dc2626")
    ohlc_html = (
        f'<div class="ftd-ohlc-bar">'
        f'<strong>{lb["date"]}</strong>'
        f'<span>시 {lb["open"]:,.2f} 고 {lb["high"]:,.2f} 저 {lb["low"]:,.2f} 종 {lb["close"]:,.2f}</span>'
        f'<span style="color:{chg_c}; font-weight:700;">{lb["chg_pct"]:+.2f}%</span>'
        f'<span>거래량 {_fmt_vol_korean(lb["vol"])} (전일의 {lb["vol_ratio"]:.2f}배)</span>'
        f'<span style="color:{st_c}; font-weight:700;">{lb["status_label"]}</span>'
        f'</div>'
    )
    st.markdown(ohlc_html, unsafe_allow_html=True)

    # 4) 차트 출력 (특정 FTD 구간 점프 시 복귀 버튼 표시)
    focus_dt = st.session_state.get("ftd_focus_date")
    period_choice = st.session_state.get("ftd_period", "1년")
    if focus_dt:
        fc_l, fc_r = st.columns([3.5, 1.2])
        with fc_l:
            st.caption(f"🔎 선택된 FTD 구간(**{focus_dt}** 전후)을 표시 중입니다.")
        with fc_r:
            if st.button("↩️ 최신 차트로 돌아가기", use_container_width=True, key="btn_ftd_reset_focus"):
                st.session_state["ftd_focus_date"] = None
                st.rerun()

    ftd_fig = build_ftd_chart(sel_df, sel_an, period_label=period_choice, focus_date=focus_dt)
    render_chart(ftd_fig, key=f"ftd_main_chart_{cur_idx}_{period_choice}_{focus_dt or 'live'}")

    # 5) 기간 선택 버튼 (3개월 · 6개월 · 1년 · 3년 · 전체)
    p_cols = st.columns([0.8, 0.8, 0.7, 0.7, 0.7, 4.3])
    for col, p_lbl in zip(p_cols[:5], ["3개월", "6개월", "1년", "3년", "전체"]):
        with col:
            if st.button(
                p_lbl,
                type="primary" if (period_choice == p_lbl and not focus_dt) else "secondary",
                use_container_width=True,
                key=f"ftd_per_{p_lbl}",
            ):
                st.session_state["ftd_period"] = p_lbl
                st.session_state["ftd_focus_date"] = None
                st.rerun()

    # 6) 범례 설명 줄
    st.markdown(
        '<div class="ftd-legend-line">'
        '<strong>D1</strong> 랠리 1일차 &nbsp;·&nbsp; '
        '<strong style="color:#db2777;">D1 pink</strong> 하락 마감한 1일차 &nbsp;·&nbsp; '
        '<strong>D4·D7</strong> 4·7일차 &nbsp;·&nbsp; '
        '<strong>FTD</strong> 팔로스루 데이 &nbsp;·&nbsp; '
        '<strong>Good vol</strong> 거래량 50일 평균 이상 &nbsp;·&nbsp; '
        '<strong style="color:#d97706;">DD</strong> FTD 뒤 첫 분산일 &nbsp;·&nbsp; '
        '<strong style="color:#dc2626;">Rejected</strong> 랠리 저점 아래 마감 &nbsp;·&nbsp; '
        '<strong style="color:#0284c7;">Correction</strong> FTD 뒤 고점에서 다시 조정'
        '</div>',
        unsafe_allow_html=True,
    )

    # 7) FTD 기록 테이블 (행 선택 시 해당 구간으로 차트 이동)
    recs = sel_an.get("ftd_records", [])
    st.markdown(
        f'<div style="display:flex; align-items:baseline; gap:10px; flex-wrap:wrap; margin-bottom:8px;">'
        f'<span style="font-size:1.05rem; font-weight:800; color:#111827;">FTD 기록</span>'
        f'<span style="font-size:0.85rem; color:#6b7280; font-weight:600;">{sel_an["start_year"]}년부터 {len(recs)}회 · 결과는 {sel_an["latest_date"]} 기준 · 줄을 선택하면 차트가 그 구간으로 이동</span>'
        f'</div>',
        unsafe_allow_html=True,
    )

    if not recs:
        st.caption("표시할 FTD 기록이 없습니다.")
    else:
        tbl_rows = []
        for r in recs:
            res_str = r["result_text"] + (f" ({r['result_detail']})" if r["result_detail"] else "")
            vol_str = f"{r['vol_ratio']:.2f}배" + (" Good vol" if r["good_vol"] else "")
            dd_str = ", ".join(r["dd_notes"]) if r["dd_notes"] else "-"
            tbl_rows.append({
                "FTD": r["ftd_date"],
                "랠리 일차": f"{r['rally_day']}일차 {r['grade']}",
                "상승률": f"{r['chg_pct']:+.2f}%",
                "거래량": vol_str,
                "결과": res_str,
                "DD · 뒤따른 주의": dd_str,
            })
        rec_df = pd.DataFrame(tbl_rows)

        try:
            ev_sel = st.dataframe(
                rec_df,
                use_container_width=True,
                hide_index=True,
                on_select="rerun",
                selection_mode="single-row",
                key=f"ftd_rec_tbl_{cur_idx}",
            )
            sel_rows = ev_sel.selection.rows if ev_sel and hasattr(ev_sel, "selection") else []
            if sel_rows:
                picked_dt = str(rec_df.iloc[sel_rows[0]]["FTD"])
                if st.session_state.get("ftd_focus_date") != picked_dt:
                    st.session_state["ftd_focus_date"] = picked_dt
                    st.rerun()
        except TypeError:
            st.dataframe(rec_df, use_container_width=True, hide_index=True)
            jump_opts = ["최신 구간 보기"] + [f"{r['FTD']} ({r['랠리 일차']} · {r['결과']})" for _, r in rec_df.iterrows()]
            jp = st.selectbox("차트 이동할 FTD 구간 선택", jump_opts, key=f"ftd_jump_sel_{cur_idx}")
            if jp != "최신 구간 보기":
                picked_dt = jp.split(" ")[0]
                if st.session_state.get("ftd_focus_date") != picked_dt:
                    st.session_state["ftd_focus_date"] = picked_dt
                    st.rerun()


@st.cache_data(ttl=43200, max_entries=2, show_spinner=False)
def load_intraday_index_data(index_code: str, refresh_slot: str) -> tuple[list[float], float]:
    """오늘의 코스피/코스닥 장중 분봉 데이터와 전일 종가를 가져옵니다."""
    # 1) Yahoo Finance 5분봉
    try:
        y_sym = "%5EKS11" if index_code == "KOSPI" else "%5EKQ11"
        url = f"https://query1.finance.yahoo.com/v8/finance/chart/{y_sym}?range=1d&interval=5m"
        j = _http_get_json(url, timeout=6)
        res = (j or {}).get("chart", {}).get("result", [None])[0]
        if res:
            meta = res.get("meta", {})
            prev_c = _parse_float(meta.get("chartPreviousClose") or meta.get("previousClose"))
            closes = (res.get("indicators", {}).get("quote") or [{}])[0].get("close") or []
            pts = [float(x) for x in closes if x is not None and not (isinstance(x, float) and math.isnan(x)) and x > 0]
            if len(pts) >= 3 and prev_c > 0:
                return pts, prev_c
    except Exception:
        pass

    # 2) 네이버 모바일 분봉 차트 API
    try:
        url = f"https://api.stock.naver.com/chart/domestic/index/{index_code}/day?startDateTime=202001010000&endDateTime=209912312359"
        j = _http_get_json(url, timeout=6)
        if isinstance(j, list) and len(j) >= 3:
            pts = [_parse_float(x.get("currentPrice")) for x in j if _parse_float(x.get("currentPrice")) > 0]
            if len(pts) >= 3:
                return pts, pts[0]
    except Exception:
        pass

    return [], 0.0


def build_intraday_sparkline_svg(prices: list[float], prev_close: float, width: int = 150, height: int = 44) -> str:
    """전일 종가 점선 기준선 위는 빨강, 아래는 파랑으로 표시하는 오늘의 분봉 미니 SVG 차트"""
    if not prices or len(prices) < 2:
        return ""
    ref = prev_close if prev_close > 0 else prices[0]
    mn = min(min(prices), ref)
    mx = max(max(prices), ref)
    span = max(mx - mn, ref * 0.002, 1e-6)
    pad_x, pad_y = 4, 4
    w_in = width - pad_x * 2
    h_in = height - pad_y * 2

    def to_xy(i: int, val: float) -> tuple[float, float]:
        x = pad_x + (i / max(1, len(prices) - 1)) * w_in
        y = pad_y + (1.0 - (val - mn) / span) * h_in
        return x, y

    ref_y = pad_y + (1.0 - (ref - mn) / span) * h_in
    pts_str = " ".join(f"{to_xy(i, v)[0]:.1f},{to_xy(i, v)[1]:.1f}" for i, v in enumerate(prices))
    last_up = prices[-1] >= ref
    uid = f"sp_{abs(hash((round(ref, 2), round(prices[-1], 2), len(prices)))) % 999999}"

    return (
        f'<svg width="{width}" height="{height}" viewBox="0 0 {width} {height}" style="overflow:visible;">'
        f'<defs>'
        f'<clipPath id="{uid}_up"><rect x="0" y="0" width="{width}" height="{ref_y:.1f}"/></clipPath>'
        f'<clipPath id="{uid}_dn"><rect x="0" y="{ref_y:.1f}" width="{width}" height="{max(0.0, height - ref_y):.1f}"/></clipPath>'
        f'</defs>'
        f'<line x1="{pad_x}" y1="{ref_y:.1f}" x2="{width - pad_x}" y2="{ref_y:.1f}" '
        f'stroke="#cbd5e1" stroke-width="1" stroke-dasharray="2,2"/>'
        f'<polyline fill="none" stroke="#e11d48" stroke-width="2" points="{pts_str}" clip-path="url(#{uid}_up)"/>'
        f'<polyline fill="none" stroke="#2563eb" stroke-width="2" points="{pts_str}" clip-path="url(#{uid}_dn)"/>'
        f'<circle cx="{to_xy(len(prices)-1, prices[-1])[0]:.1f}" cy="{to_xy(len(prices)-1, prices[-1])[1]:.1f}" '
        f'r="2.6" fill="{"#e11d48" if last_up else "#2563eb"}"/>'
        f'</svg>'
    )


@st.cache_data(ttl=43200, max_entries=1, show_spinner=False)
def load_futures_data(refresh_slot: str) -> dict:
    """코스피200 선물 · 코스닥150 선물 실시간 시세 및 등락률 수집"""
    result = {
        "kospi200": {"name": "코스피200 선물", "price": 0.0, "diff": 0.0, "pct": 0.0, "status": "연동 대기"},
        "kosdaq150": {"name": "코스닥150 선물", "price": 0.0, "diff": 0.0, "pct": 0.0, "status": "연동 대기"},
    }

    for key, code in (("kospi200", "KPI200"), ("kosdaq150", "KQ150")):
        # 1) 네이버 모바일 basic JSON API
        try:
            j = _http_get_json(f"https://m.stock.naver.com/api/index/{code}/basic", timeout=5)
            if j and j.get("closePrice"):
                val = _parse_float(j.get("closePrice"))
                diff = _parse_float(j.get("compareToPreviousClosePrice"))
                pct = _parse_float(j.get("fluctuationsRatio"))
                dir_code = str((j.get("compareToPreviousPrice") or {}).get("code", ""))
                if dir_code in ("4", "5") and diff > 0:
                    diff = -diff
                if dir_code in ("4", "5") and pct > 0:
                    pct = -pct
                if val > 10:
                    result[key].update({"price": val, "diff": diff, "pct": pct, "status": "실시간 연동"})
                    continue
        except Exception:
            pass

        # 2) 네이버 PC 지수 페이지 백업
        try:
            raw = _http_get_bytes(f"https://finance.naver.com/sise/sise_index.naver?code={code}", timeout=5)
            if raw:
                html = raw.decode("euc-kr", errors="ignore")
                m = re.search(r'id="now_value"[^>]*>([0-9,\.]+)<', html)
                if m:
                    val = _parse_float(m.group(1))
                    if val > 10:
                        result[key]["price"] = val
                        result[key]["status"] = "실시간 연동"
        except Exception:
            pass

    return result


# -----------------------------------------------------------------------------
# 6. 코스피 200 + 코스닥 200 (총 400종목) 수집 및 분석 엔진
# -----------------------------------------------------------------------------
EXCLUDE_NAME_PATTERNS = (
    "ETF", "ETN", "스팩", "SPAC", "리츠", "REIT", "인버스", "레버리지",
    "KODEX", "TIGER", "KBSTAR", "RISE", "ACE", "SOL", "HANARO", "PLUS",
    "ARIRANG", "KOSEF", "TIMEFOLIO", "WOORI", "KIWOOM", "BNK", "1Q",
)


def _is_valid_common_stock(code: str, name: str) -> bool:
    code = str(code).strip()
    name = str(name).strip()
    if len(code) != 6 or not code.isdigit():
        return False
    if not name:
        return False
    # 우선주 제외 (예: 삼성전자우, 현대차2우B 등)
    if re.search(r"(우|우B|우C|\d우|\d우B)$", name):
        return False
    upper_nm = name.upper()
    for kw in EXCLUDE_NAME_PATTERNS:
        if kw in upper_nm:
            return False
    return True


def _fetch_naver_mobile_top_market(market: str, limit: int = 200) -> list[tuple[str, str, str, float]]:
    """1순위: 네이버 모바일 시가총액 JSON API (pageSize=100)"""
    out = []
    seen = set()
    for page in range(1, 7):
        url = f"https://m.stock.naver.com/api/stocks/marketValue/{market}?page={page}&pageSize=100"
        j = None
        for _ in range(2):
            j = _http_get_json(url, timeout=8)
            if j and j.get("stocks"):
                break
            time.sleep(0.08)
        if not j or not j.get("stocks"):
            break
        for item in j["stocks"]:
            code = str(item.get("itemCode", "")).strip()
            name = str(item.get("stockName", "")).strip()
            if code in seen or not _is_valid_common_stock(code, name):
                continue
            mc_eok = _parse_float(item.get("marketValue"), 0.0)
            mc_tril = round(mc_eok / 10000.0, 2)
            out.append((code, name, market, mc_tril))
            seen.add(code)
            if len(out) >= limit:
                return out
        time.sleep(0.04)
    return out


def _fetch_naver_pc_top_market(market: str, limit: int = 200) -> list[tuple[str, str, str, float]]:
    """2순위: 네이버 PC 시가총액 순위 HTML 파서"""
    sosok = "0" if market == "KOSPI" else "1"
    out = []
    seen = set()
    for page in range(1, 15):
        url = f"https://finance.naver.com/sise/sise_market_sum.naver?sosok={sosok}&page={page}"
        raw = None
        for _ in range(2):
            raw = _http_get_bytes(url, timeout=8)
            if raw:
                break
            time.sleep(0.08)
        if not raw:
            continue
        html = raw.decode("euc-kr", errors="ignore")
        rows = re.findall(r"<tr[^>]*onMouseOver=.*?</tr>", html, flags=re.S | re.I)
        for tr in rows:
            m_link = re.search(r'code=(\d{6})[^>]*class="tltle"[^>]*>([^<]+)<', tr)
            if not m_link:
                m_link = re.search(r'href="/item/main\.naver\?code=(\d{6})"[^>]*>([^<]+)<', tr)
            if not m_link:
                continue
            code = m_link.group(1).strip()
            name = m_link.group(2).strip()
            if code in seen or not _is_valid_common_stock(code, name):
                continue
            nums = re.findall(r'<td[^>]*class="number"[^>]*>([^<]*)</td>', tr)
            mc_eok = _parse_float(nums[4], 0.0) if len(nums) >= 5 else 0.0
            mc_tril = round(mc_eok / 10000.0, 2)
            out.append((code, name, market, mc_tril))
            seen.add(code)
            if len(out) >= limit:
                return out
        time.sleep(0.05)
    return out


def _fetch_daum_top_market(market: str, limit: int = 200) -> list[tuple[str, str, str, float]]:
    """3순위: 다음 금융 시가총액 API"""
    out = []
    seen = set()
    for page in range(1, 12):
        url = f"https://finance.daum.net/api/trend/market_capitalization?page={page}&perPage=30&fieldName=marketCap&order=desc&market={market}&pagination=true"
        j = _http_get_json(url, timeout=6, extra_headers={"Referer": "https://finance.daum.net/domestic/market_cap"})
        items = (j or {}).get("data") or []
        if not items:
            break
        for it in items:
            raw_code = str(it.get("symbolCode", "")).replace("A", "").strip()
            name = str(it.get("name", "")).strip()
            if raw_code in seen or not _is_valid_common_stock(raw_code, name):
                continue
            mc_won = _parse_float(it.get("marketCap"), 0.0)
            mc_tril = round(mc_won / 1e12, 2)
            out.append((raw_code, name, market, mc_tril))
            seen.add(raw_code)
            if len(out) >= limit:
                return out
        time.sleep(0.04)
    return out


def _fetch_fdr_top_market(market: str, limit: int = 200) -> list[tuple[str, str, str, float]]:
    """4순위: FinanceDataReader KRX 상장 목록"""
    if fdr is None:
        return []
    try:
        df = fdr.StockListing(market)
        if df is None or df.empty:
            return []
        if "Marcap" in df.columns:
            df = df.sort_values(by="Marcap", ascending=False)
        out = []
        for _, r in df.iterrows():
            code = str(r.get("Code", "")).strip()
            name = str(r.get("Name", "")).strip()
            if not _is_valid_common_stock(code, name):
                continue
            mc_tril = round(_parse_float(r.get("Marcap"), 0.0) / 1e12, 2)
            out.append((code, name, market, mc_tril))
            if len(out) >= limit:
                return out
        return out
    except Exception:
        return []


def get_top400_krx_universe() -> list[tuple[str, str, str, float]]:
    """코스피 상위 200 + 코스닥 상위 200 = 총 400 보통주 목록을 독립적으로 수집합니다."""
    def _get_one_market(market: str) -> list[tuple[str, str, str, float]]:
        for fn in (
            _fetch_naver_mobile_top_market,
            _fetch_naver_pc_top_market,
            _fetch_daum_top_market,
            _fetch_fdr_top_market,
        ):
            try:
                res = fn(market, limit=200)
                if len(res) >= 150:
                    return res[:200]
            except Exception:
                continue
        return []

    ks_list = _get_one_market("KOSPI")
    kq_list = _get_one_market("KOSDAQ")
    combined = ks_list + kq_list
    if len(combined) >= 200:
        return combined
    return FALLBACK_STOCKS


def _fetch_single_stock_ohlcv(
    code: str,
    market: str,
    start_str: str,
    kw_token: str | None = None,
    kw_env: str = "mock",
    use_kiwoom: bool = False,
) -> pd.DataFrame | None:
    """개별 종목 일봉 수집 (키움 API 우선 옵션 -> 네이버 차트 XML -> FDR -> Yahoo)"""
    if use_kiwoom and kw_token:
        kdf = kiwoom_fetch_daily_chart(code, kw_token, kw_env)
        if kdf is not None and len(kdf) >= 60:
            return kdf

    # 네이버 fchart XML (해외 클라우드에서도 가장 빠르고 안정적 - 550일 확보)
    try:
        url = f"https://fchart.stock.naver.com/sise.nhn?symbol={code}&timeframe=day&count=550&requestType=0"
        raw = _http_get_bytes(url, timeout=6)
        if raw:
            txt = raw.decode("euc-kr", errors="ignore")
            items = re.findall(r'data="([^"]+)"', txt)
            if len(items) >= 40:
                rows = []
                for it in items:
                    parts = it.split("|")
                    if len(parts) < 6:
                        continue
                    c = _parse_float(parts[4])
                    if c <= 0:
                        continue
                    rows.append({
                        "Date": pd.to_datetime(parts[0], format="%Y%m%d"),
                        "Open": _parse_float(parts[1], c) or c,
                        "High": _parse_float(parts[2], c) or c,
                        "Low": _parse_float(parts[3], c) or c,
                        "Close": c,
                        "Volume": _parse_float(parts[5], 0.0),
                    })
                if len(rows) >= 40:
                    return pd.DataFrame(rows).set_index("Date").sort_index()
    except Exception:
        pass

    # FDR 백업
    if fdr is not None:
        try:
            df = fdr.DataReader(code, start_str)
            if df is not None and len(df) >= 40:
                df = df[["Open", "High", "Low", "Close", "Volume"]].copy()
                df.index = pd.to_datetime(df.index).tz_localize(None)
                return df[df["Close"] > 0].sort_index()
        except Exception:
            pass

    # Yahoo Finance 백업
    suffix = ".KS" if market == "KOSPI" else ".KQ"
    return _fetch_yahoo_daily(f"{code}{suffix}", days=550)


def _detect_buy2_phase(df: pd.DataFrame) -> dict:
    """
    업로드된 PDF 전략의 매수2국면 정밀 판정:
    - 20일선 상승각 유지 + 5일선이 20일선 데드크로스 없이 지지·반등
    - 세부 유형: 14일선 지지 / 20일선 지지 / 5일선 강세조정
    - 최근 20거래일 내 매수발생일 및 매수가격 자동 탐지
    """
    out = {
        "buy2_pass": False,
        "buy2_score": 0,
        "buy2_type": "-",
        "buy2_date": "-",
        "buy2_price": 0,
        "buy2_weekly": False,
    }
    if df is None or len(df) < 65:
        return out

    close = df["Close"].astype(float)
    open_s = df["Open"].astype(float)
    low_s = df["Low"].astype(float)
    vol = df["Volume"].astype(float)

    ma5 = close.rolling(5).mean()
    ma14 = close.rolling(14).mean()
    ma20 = close.rolling(20).mean()
    ma60 = close.rolling(60).mean()
    ma240 = close.rolling(240).mean() if len(df) >= 240 else close.rolling(min(len(df), 120)).mean()
    vol20 = vol.rolling(20).mean()

    c_now = float(close.iloc[-1])
    m5_now = float(ma5.iloc[-1])
    m14_now = float(ma14.iloc[-1])
    m20_now = float(ma20.iloc[-1])
    m20_prev5 = float(ma20.iloc[-6]) if len(ma20) >= 6 else m20_now
    m60_now = float(ma60.iloc[-1])
    m240_now = float(ma240.iloc[-1])

    if m20_now <= 0 or m20_prev5 <= 0:
        return out

    ma20_rising = m20_now > m20_prev5 * 1.001
    no_dead_cross = m5_now >= m20_now * 0.992
    above_ma20 = c_now >= m20_now * 0.99
    align_2060 = m20_now > m60_now and (m60_now > float(ma60.iloc[-6]) if len(ma60) >= 6 else True)
    above_240 = c_now >= m240_now

    # 최근 7거래일 내 14일선 / 20일선 근접 지지 후 반등 여부
    recent_gap_14 = float(((low_s.iloc[-7:] - ma14.iloc[-7:]) / ma14.iloc[-7:]).min())
    recent_gap_20 = float(((low_s.iloc[-7:] - ma20.iloc[-7:]) / ma20.iloc[-7:]).min())
    gap_5_20 = (m5_now - m20_now) / m20_now * 100.0

    # 주봉 매수2국면 체크 (5주선 >= 20주선 & 20주선 상승)
    weekly_ok = False
    try:
        w_close = close.resample("W-FRI").last().dropna()
        if len(w_close) >= 25:
            w5 = w_close.rolling(5).mean()
            w20 = w_close.rolling(20).mean()
            weekly_ok = bool(w5.iloc[-1] >= w20.iloc[-1] * 0.99 and w20.iloc[-1] > w20.iloc[-4])
    except Exception:
        pass

    # 최근 20거래일 중 매수발생일 및 매수가격 탐지
    sig_date = "-"
    sig_price = 0
    lookback = min(20, len(df) - 25)
    for k in range(len(df) - 1, len(df) - 1 - max(1, lookback), -1):
        ck = float(close.iloc[k])
        ok = float(open_s.iloc[k])
        lk = float(low_s.iloc[k])
        m5k = float(ma5.iloc[k])
        m14k = float(ma14.iloc[k])
        m20k = float(ma20.iloc[k])
        m20k_prev = float(ma20.iloc[k - 5]) if k >= 5 else m20k
        ck_prev = float(close.iloc[k - 1])
        m5k_prev = float(ma5.iloc[k - 1])
        vk = float(vol.iloc[k])
        v20k = float(vol20.iloc[k]) if not pd.isna(vol20.iloc[k]) else 0.0

        is_bull = ck >= ok and ck > ck_prev
        is_m20_up = m20k > m20k_prev
        is_no_dc = m5k >= m20k * 0.992
        cross_5 = ck >= m5k and (ck_prev <= m5k_prev * 1.005 or lk <= m5k * 1.01)
        touch_14_or_20 = lk <= m14k * 1.025 or lk <= m20k * 1.03
        vol_turn = v20k > 0 and vk >= v20k * 0.9

        if is_bull and is_m20_up and is_no_dc and (cross_5 or touch_14_or_20) and vol_turn:
            sig_date = df.index[k].strftime("%Y-%m-%d")
            sig_price = int(round(ck))
            break

    # 유형 분류
    b_type = "-"
    if ma20_rising and no_dead_cross and above_ma20:
        if -0.025 <= recent_gap_14 <= 0.025 and recent_gap_20 > 0.005:
            b_type = "14일선 지지"
        elif -0.03 <= recent_gap_20 <= 0.035:
            b_type = "20일선 지지"
        elif c_now >= m5_now * 0.985 and 0.0 <= gap_5_20 <= 9.0:
            b_type = "5일선 강세조정"

    score = 0
    if ma20_rising:
        score += 25
    if no_dead_cross and above_ma20:
        score += 20
    if b_type == "14일선 지지":
        score += 20
    elif b_type in ("20일선 지지", "5일선 강세조정"):
        score += 15
    if align_2060:
        score += 12
    if above_240:
        score += 8
    if sig_date != "-":
        score += 10
    if weekly_ok:
        score += 5

    score = min(100, score)
    buy2_pass = bool(ma20_rising and no_dead_cross and above_ma20 and b_type != "-" and score >= 70)

    out.update({
        "buy2_pass": buy2_pass,
        "buy2_score": score,
        "buy2_type": b_type if buy2_pass else "-",
        "buy2_date": sig_date,
        "buy2_price": sig_price,
        "buy2_weekly": weekly_ok,
    })
    return out


def _build_universe_dataset(
    stock_list: list[tuple[str, str, str, float]],
    kw_token: str | None = None,
    kw_env: str = "mock",
    use_kiwoom: bool = False,
) -> tuple[pd.DataFrame, dict, float]:
    """400종목 일봉을 병렬 수집하고 지표·RS·시장 체력(Breadth)을 계산합니다."""
    start_str = (datetime.now(KST) - timedelta(days=800)).strftime("%Y-%m-%d")
    hist_map: dict[str, pd.DataFrame] = {}
    records = []

    def _worker(item: tuple[str, str, str, float]):
        code, name, market, marcap_tril = item
        df = _fetch_single_stock_ohlcv(code, market, start_str, kw_token, kw_env, use_kiwoom)
        if df is None or len(df) < 60:
            return None
        return item, df

    with ThreadPoolExecutor(max_workers=16) as pool:
        futs = [pool.submit(_worker, it) for it in stock_list]
        for fut in as_completed(futs):
            res = fut.result()
            if res is None:
                continue
            (code, name, market, marcap_tril), df = res
            hist_map[code] = df

            close = df["Close"].astype(float)
            high = df["High"].astype(float)
            low = df["Low"].astype(float)
            vol = df["Volume"].astype(float)

            c_now = float(close.iloc[-1])
            c_prev = float(close.iloc[-2]) if len(close) >= 2 else c_now
            chg_pct = ((c_now - c_prev) / c_prev * 100.0) if c_prev > 0 else 0.0

            ma10 = float(close.ewm(span=10, adjust=False).mean().iloc[-1])
            ma20 = float(close.ewm(span=20, adjust=False).mean().iloc[-1])
            ma50 = float(close.rolling(50).mean().iloc[-1])
            ma150 = float(close.rolling(min(150, len(close))).mean().iloc[-1])
            ma200_s = close.rolling(min(200, len(close))).mean()
            ma200 = float(ma200_s.iloc[-1])
            ma200_prev = float(ma200_s.iloc[-21]) if len(ma200_s) >= 22 else ma200

            w52_high = float(high.iloc[-min(250, len(high)):].max())
            w52_low = float(low.iloc[-min(250, len(low)):].min())
            from_high_pct = ((w52_high - c_now) / w52_high * 100.0) if w52_high > 0 else 0.0
            from_low_pct = ((c_now - w52_low) / w52_low * 100.0) if w52_low > 0 else 0.0

            # 최근 10일 변동성 수축폭(%) 및 ADR(%)
            h10 = float(high.iloc[-10:].max())
            l10 = float(low.iloc[-10:].min())
            vcp10 = ((h10 - l10) / l10 * 100.0) if l10 > 0 else 0.0
            adr20 = float(((high.iloc[-20:] - low.iloc[-20:]) / low.iloc[-20:] * 100.0).mean())

            # 20일 평균 거래대금(억원)
            tv20_eok = float((close.iloc[-20:] * vol.iloc[-20:]).mean() / 1e8)

            # 가중 상대강도 원점수 (3개월 40% + 6개월 20% + 9개월 20% + 12개월 20%)
            def _ret(n: int) -> float:
                idx = max(0, len(close) - 1 - n)
                base = float(close.iloc[idx])
                return ((c_now - base) / base * 100.0) if base > 0 else 0.0

            r3m = _ret(60)
            r6m = _ret(120)
            r9m = _ret(180)
            r12m = _ret(240)
            rs_raw = r3m * 0.4 + r6m * 0.2 + r9m * 0.2 + r12m * 0.2

            b2 = _detect_buy2_phase(df)

            records.append({
                "코드": code,
                "종목명": name,
                "시장": market,
                "시총(조)": round(float(marcap_tril), 2),
                "현재가": int(round(c_now)),
                "등락률(%)": round(chg_pct, 2),
                "20일거래대금(억)": round(tv20_eok, 1),
                "고점대비(%)": round(-from_high_pct, 2),
                "저점대비(%)": round(from_low_pct, 2),
                "수축폭(%)": round(vcp10, 2),
                "ADR(%)": round(adr20, 2),
                "3개월(%)": round(r3m, 2),
                "RS_RAW": rs_raw,
                "정배열": bool(c_now > ma50 > ma150 > ma200 and ma200 > ma200_prev),
                "EMA지지": bool(c_now >= ma20 * 0.985 and ma10 >= ma20 * 0.99),
                "위50일선": bool(c_now > ma50),
                "매수2국면충족": b2["buy2_pass"],
                "매수2국면점수": b2["buy2_score"],
                "매수2국면유형": b2["buy2_type"],
                "매수발생일": b2["buy2_date"],
                "매수가격": b2["buy2_price"],
                "주봉2국면": b2["buy2_weekly"],
            })

    if not records:
        return pd.DataFrame(), {}, 0.0

    summary_df = pd.DataFrame(records)
    # 1~99 백분위 RS 계산
    summary_df["RS"] = (summary_df["RS_RAW"].rank(pct=True) * 98 + 1).round().astype(int)
    summary_df = summary_df.drop(columns=["RS_RAW"]).sort_values(by="시총(조)", ascending=False).reset_index(drop=True)
    breadth_pct = round(float(summary_df["위50일선"].mean() * 100.0), 1)
    return summary_df, hist_map, breadth_pct


@st.cache_data(ttl=43200, max_entries=1, show_spinner=False)
def _load_top400_cached(refresh_slot: str, kw_flag: str):
    """400종목 정상 수집 시 현재 30분 슬롯 동안 캐시하고 이전 슬롯 메모리는 즉시 비웁니다."""
    stock_list = get_top400_krx_universe()
    if len(stock_list) < 200:
        raise RuntimeError("400종목 목록 수집 일시 지연")
    kw_app, kw_sec, kw_env = get_kiwoom_config()
    use_kw = bool(st.session_state.get("kw_use_api", False) and kw_app and kw_sec)
    kw_token = None
    if use_kw:
        kw_token, _ = kiwoom_issue_token(kw_app, kw_sec, kw_env)
    return _build_universe_dataset(stock_list, kw_token, kw_env, use_kw)


@st.cache_data(ttl=120, show_spinner=False)
def _load_fallback_short_cached(refresh_slot: str):
    """일시 장애 시 2분만 짧게 캐시 후 자동 재시도합니다."""
    return _build_universe_dataset(FALLBACK_STOCKS)


def load_krx_universe_data(refresh_slot: str, kw_flag: str):
    """400종목 우선 로드 (장애 시 2분 단기 대체)"""
    try:
        return _load_top400_cached(refresh_slot, kw_flag)
    except Exception:
        return _load_fallback_short_cached(refresh_slot)


# -----------------------------------------------------------------------------
# 7. 시장 국면 분석 · 차트 생성기 · VCP 다크 카드 · 윌리엄 오닐 살 자리 분석
# -----------------------------------------------------------------------------
def classify_daily_regimes(df: pd.DataFrame) -> dict:
    """코스피/코스닥 지수의 상승·중립·하락 국면 및 분산일을 계산합니다."""
    if df is None or len(df) < 30:
        return {
            "regime": "중립",
            "streak": 1,
            "close": 0.0,
            "pct": 0.0,
            "ma_text": "데이터 수집 중",
            "dist_days": 0,
            "dd_1y": 0.0,
        }

    close = df["Close"].astype(float)
    vol = df["Volume"].astype(float)
    ema20 = close.ewm(span=20, adjust=False).mean()
    sma50 = close.rolling(50).mean()
    sma150 = close.rolling(min(150, len(close))).mean()

    regimes = []
    for i in range(len(df)):
        c = float(close.iloc[i])
        e20 = float(ema20.iloc[i])
        s50 = float(sma50.iloc[i]) if not pd.isna(sma50.iloc[i]) else c
        if c > e20 and c > s50:
            regimes.append("상승")
        elif c < e20 and c < s50:
            regimes.append("하락")
        else:
            regimes.append("중립")

    cur_reg = regimes[-1]
    streak = 1
    for r in reversed(regimes[:-1]):
        if r == cur_reg:
            streak += 1
        else:
            break

    c_now = float(close.iloc[-1])
    c_prev = float(close.iloc[-2]) if len(close) >= 2 else c_now
    pct = ((c_now - c_prev) / c_prev * 100.0) if c_prev > 0 else 0.0

    # 최근 15거래일 분산일 (전일 대비 -0.2% 이상 하락 & 거래량 증가)
    dist_days = 0
    for i in range(max(1, len(df) - 15), len(df)):
        p_chg = (float(close.iloc[i]) - float(close.iloc[i - 1])) / max(1e-6, float(close.iloc[i - 1])) * 100.0
        if p_chg <= -0.2 and float(vol.iloc[i]) > float(vol.iloc[i - 1]):
            dist_days += 1

    hi_1y = float(close.iloc[-min(250, len(close)):].max())
    dd_1y = ((c_now - hi_1y) / hi_1y * 100.0) if hi_1y > 0 else 0.0

    p20 = "위" if c_now >= float(ema20.iloc[-1]) else "아래"
    p50 = "위" if c_now >= float(sma50.iloc[-1]) else "아래"
    p150 = "위" if c_now >= float(sma150.iloc[-1]) else "아래"
    ma_text = f"종가가 20EMA {p20} · 50SMA {p50} · 150SMA {p150}"

    return {
        "regime": cur_reg,
        "streak": streak,
        "close": c_now,
        "pct": pct,
        "ma_text": ma_text,
        "dist_days": dist_days,
        "dd_1y": dd_1y,
    }


def build_breadth_chart(universe_df: pd.DataFrame) -> go.Figure:
    """코스피/코스닥 시장별 50일선 상회 종목 비율(시장 체력) 차트"""
    fig = go.Figure()
    if universe_df is None or universe_df.empty:
        fig.update_layout(height=240, margin=dict(l=20, r=20, t=30, b=20))
        return fig

    ks_df = universe_df[universe_df["시장"] == "KOSPI"]
    kq_df = universe_df[universe_df["시장"] == "KOSDAQ"]
    ks_b = float(ks_df["위50일선"].mean() * 100.0) if not ks_df.empty else 0.0
    kq_b = float(kq_df["위50일선"].mean() * 100.0) if not kq_df.empty else 0.0
    all_b = float(universe_df["위50일선"].mean() * 100.0)

    fig.add_trace(
        go.Bar(
            x=["전체 400종목", "코스피 200", "코스닥 200"],
            y=[round(all_b, 1), round(ks_b, 1), round(kq_b, 1)],
            text=[f"{all_b:.1f}%", f"{ks_b:.1f}%", f"{kq_b:.1f}%"],
            textposition="outside",
            marker_color=["#4f46e5", "#e11d48", "#2563eb"],
            width=0.45,
        )
    )
    fig.update_layout(
        title="50일 이동평균선 상회 종목 비율 (%)",
        yaxis=dict(range=[0, 110], title="%"),
        height=270,
        margin=dict(l=30, r=20, t=45, b=30),
        plot_bgcolor="rgba(0,0,0,0)",
        paper_bgcolor="rgba(0,0,0,0)",
    )
    return fig


def build_index_regime_chart(df: pd.DataFrame, name: str) -> go.Figure:
    """코스피/코스닥 최근 1년 종가 + 20EMA/50SMA/150SMA + 국면(상승/중립/하락) 추세 차트"""
    fig = go.Figure()
    if df is None or len(df) < 30:
        fig.update_layout(height=300, margin=dict(l=20, r=20, t=36, b=20))
        return fig

    sub = df.tail(180).copy()
    close = df["Close"].astype(float)
    sub["EMA20"] = close.ewm(span=20, adjust=False).mean().reindex(sub.index)
    sub["SMA50"] = close.rolling(50).mean().reindex(sub.index)
    sub["SMA150"] = close.rolling(min(150, len(df))).mean().reindex(sub.index)
    x_lbls = [d.strftime("%Y-%m-%d") for d in sub.index]

    fig.add_trace(
        go.Candlestick(
            x=x_lbls,
            open=sub["Open"],
            high=sub["High"],
            low=sub["Low"],
            close=sub["Close"],
            increasing_line_color="#e11d48",
            decreasing_line_color="#2563eb",
            name=name,
        )
    )
    fig.add_trace(go.Scatter(x=x_lbls, y=sub["EMA20"], mode="lines", name="20EMA", line=dict(color="#10b981", width=1.6)))
    fig.add_trace(go.Scatter(x=x_lbls, y=sub["SMA50"], mode="lines", name="50SMA", line=dict(color="#2563eb", width=1.6)))
    fig.add_trace(go.Scatter(x=x_lbls, y=sub["SMA150"], mode="lines", name="150SMA", line=dict(color="#8b5cf6", width=1.4, dash="dot")))

    fig.update_layout(
        title=dict(text=f"{name} 일봉 추세 (최근 180거래일)", font=dict(size=14)),
        height=320,
        xaxis_rangeslider_visible=False,
        margin=dict(l=12, r=12, t=40, b=16),
        legend=dict(orientation="h", yanchor="bottom", y=1.01, xanchor="right", x=1),
        hovermode="x unified",
    )
    fig.update_xaxes(type="category", nticks=6)
    return fig


def build_breadth_history_chart(hist_map: dict, days: int = 60) -> go.Figure:
    """최근 60거래일간 400종목 중 50일 이동평균선 상회 비율(%) 일별 추이 차트"""
    fig = go.Figure()
    if not hist_map:
        fig.update_layout(height=270, margin=dict(l=20, r=20, t=35, b=20))
        return fig

    series_list = []
    for df in hist_map.values():
        if df is None or len(df) < 60:
            continue
        c = df["Close"].astype(float)
        ma50 = c.rolling(50).mean()
        above = (c > ma50).astype(float).tail(days)
        series_list.append(above)

    if not series_list:
        fig.update_layout(height=270, margin=dict(l=20, r=20, t=35, b=20))
        return fig

    mat = pd.concat(series_list, axis=1).sort_index().tail(days)
    pct_s = (mat.mean(axis=1) * 100.0).dropna()
    x_lbls = [d.strftime("%Y-%m-%d") for d in pct_s.index]

    fig.add_trace(
        go.Scatter(
            x=x_lbls,
            y=pct_s.values.round(1),
            mode="lines",
            fill="tozeroy",
            line=dict(color="#4f46e5", width=2.2),
            fillcolor="rgba(79, 70, 229, 0.12)",
            name="50일선 상회 비율(%)",
        )
    )
    fig.add_hline(y=50, line_dash="dot", line_color="#94a3b8")
    fig.update_layout(
        title="일별 시장 체력 추이 (최근 60거래일 · 50일선 상회 %)",
        yaxis=dict(range=[0, 105], title="%"),
        height=270,
        margin=dict(l=30, r=20, t=45, b=30),
        plot_bgcolor="rgba(0,0,0,0)",
        paper_bgcolor="rgba(0,0,0,0)",
        hovermode="x unified",
    )
    fig.update_xaxes(type="category", nticks=6)
    return fig


def render_chart(fig: go.Figure, key: str | None = None) -> None:
    """모바일 터치 오작동 방지 차트 잠금 설정을 적용해 Plotly 차트를 출력합니다."""
    locked = st.session_state.get("chart_zoom_lock", True)
    if locked:
        fig.update_xaxes(fixedrange=True)
        fig.update_yaxes(fixedrange=True)
    else:
        fig.update_xaxes(fixedrange=False)
        fig.update_yaxes(fixedrange=False)

    st.plotly_chart(
        fig,
        use_container_width=True,
        key=key,
        config={
            "doubleClick": "reset+autosize",
            "displayModeBar": not locked,
            "scrollZoom": False,
        },
    )


def round_krx_tick(price: float, mode: str = "nearest") -> int:
    """KRX 호가 단위에 맞춰 가격 반올림/올림/내림"""
    if price <= 0 or math.isnan(price):
        return 0
    if price < 2000:
        tick = 1
    elif price < 5000:
        tick = 5
    elif price < 20000:
        tick = 10
    elif price < 50000:
        tick = 50
    elif price < 200000:
        tick = 100
    elif price < 500000:
        tick = 500
    else:
        tick = 1000

    if mode == "up":
        return int(math.ceil(price / tick) * tick)
    if mode == "down":
        return int(math.floor(price / tick) * tick)
    return int(round(price / tick) * tick)


def is_index_above_ma200(df: pd.DataFrame) -> bool:
    """코스피 지수가 200일 이동평균선 위에 있는지 판정합니다."""
    if df is None or len(df) < 50:
        return True
    close = df["Close"].astype(float)
    win = min(200, len(close))
    ma200 = float(close.rolling(win).mean().iloc[-1])
    return bool(float(close.iloc[-1]) >= ma200)


def analyze_vcp_setup(
    df: pd.DataFrame,
    kospi_above_200: bool = True,
    risk_per_trade_pct: float = 0.5,
    max_weight_pct: float = 20.0,
) -> dict:
    """마크 미너비니 VCP 수축 파동과 매매 계획(살 자리 · 거래 · 손절 · 절반 팔기 · 나머지 · 비중 · 위쪽 매물) 계산"""
    d = df[["Open", "High", "Low", "Close", "Volume"]].copy().dropna(subset=["Close"]).sort_index()
    close = d["Close"].astype(float)
    high = d["High"].astype(float)
    low = d["Low"].astype(float)
    vol = d["Volume"].astype(float)

    d["MA50"] = close.rolling(min(50, len(d))).mean()
    d["MA150"] = close.rolling(min(150, len(d))).mean()
    d["MA200"] = close.rolling(min(200, len(d))).mean()
    d["TradeVal"] = close * vol

    cur_close = float(close.iloc[-1])
    ma50 = float(d["MA50"].iloc[-1]) if pd.notna(d["MA50"].iloc[-1]) else cur_close
    ma150 = float(d["MA150"].iloc[-1]) if pd.notna(d["MA150"].iloc[-1]) else cur_close
    ma200 = float(d["MA200"].iloc[-1]) if pd.notna(d["MA200"].iloc[-1]) else cur_close

    # 최근 75거래일에서 순차 수축(T1 -> T2 -> T3) 파동 추출
    recent = d.tail(min(75, len(d))).copy()
    n = len(recent)
    contractions = []
    seg_bounds = [(0, int(n * 0.48)), (int(n * 0.44), int(n * 0.80)), (int(n * 0.74), n)]
    for s_i, e_i in seg_bounds:
        seg = recent.iloc[s_i:e_i]
        if len(seg) < 4:
            continue
        hi_pos = int(np.argmax(seg["High"].values))
        sub_seg = seg.iloc[hi_pos:]
        if len(sub_seg) < 2:
            continue
        lo_pos = int(np.argmin(sub_seg["Low"].values))
        hi_val = float(seg["High"].iloc[hi_pos])
        lo_val = float(sub_seg["Low"].iloc[lo_pos])
        depth_pct = (1.0 - lo_val / hi_val) * 100.0 if hi_val > 0 else 0.0
        contractions.append({
            "hi_date": seg.index[hi_pos].strftime("%Y-%m-%d"),
            "hi_val": hi_val,
            "lo_date": sub_seg.index[lo_pos].strftime("%Y-%m-%d"),
            "lo_val": lo_val,
            "depth_pct": round(max(0.5, depth_pct), 1),
        })

    # 살 자리(Pivot): 최근 25거래일 고점
    raw_pivot = float(high.tail(min(25, len(d))).max())
    pivot = round_krx_tick(raw_pivot, mode="up")
    if pivot <= 0:
        pivot = max(1, int(round(cur_close)))
    to_pivot_pct = (pivot / max(cur_close, 1.0) - 1.0) * 100.0

    # 손절가: 마지막 수축 저점 기반 (피벗 대비 -4% ~ -8% 범위로 타이트하게 조정)
    last_low = contractions[-1]["lo_val"] if contractions else float(low.tail(10).min())
    stop_raw = max(last_low, pivot * 0.92)
    stop_raw = min(stop_raw, pivot * 0.96)
    stop_price = round_krx_tick(stop_raw, mode="down")
    if stop_price >= pivot:
        stop_price = round_krx_tick(pivot * 0.95, mode="down")
    stop_pct = (stop_price / max(pivot, 1) - 1.0) * 100.0

    # 절반 팔기: 손절 폭의 3배 (3R)
    risk_won = max(pivot - stop_price, 1)
    half_target = round_krx_tick(pivot + 3.0 * risk_won, mode="up")
    half_target_pct = (half_target / max(pivot, 1) - 1.0) * 100.0

    # 돌파 거래대금 기준: 50일 평균 거래대금의 1.5배 (억원)
    avg_tv_eok = float(d["TradeVal"].tail(min(50, len(d))).mean()) / 1e8
    req_tv_eok = max(1, int(round(avg_tv_eok * 1.5)))

    # 계좌 비중: 손절 시 계좌의 0.5%(1R) 손실 기준
    abs_stop = max(abs(stop_pct), 1.0)
    weight_pct = int(min(max_weight_pct, max(2.0, round((risk_per_trade_pct / abs_stop) * 100.0))))

    # 위쪽 매물 점검 (1년 = 250일, 2년 = 500일)
    hi_1y = float(high.tail(min(250, len(d))).max())
    hi_2y = float(high.tail(min(500, len(d))).max())
    if pivot >= hi_1y * 0.985:
        if len(d) > 260 and hi_2y > pivot * 1.015:
            overhead_main = "없음"
            overhead_sub = f"1년 안에는 없음. 더 앞에 {round_krx_tick(hi_2y):,}원 (2년 전)"
        else:
            overhead_main = "없음"
            overhead_sub = "최근 1~2년 신고가 영역, 위쪽 매물 없음"
    else:
        overhead_main = f"{round_krx_tick(hi_1y):,}원"
        overhead_sub = f"1년 고점까지 +{(hi_1y / max(pivot, 1) - 1.0) * 100:.1f}% 매물 존재"

    # 모자란 것 및 눈 점수 계산
    missing = []
    ma_aligned = bool(cur_close > ma50 > ma150 > ma200)
    if not ma_aligned:
        missing.append("이평선 순서가 아직 안 맞음")
    depths = [c["depth_pct"] for c in contractions]
    is_tightening = len(depths) >= 2 and depths[-1] < depths[0] and depths[-1] <= 12.0
    if not is_tightening:
        missing.append("숨은 눌림이 하나 더 있음")

    eye_score = 1.0
    if not ma_aligned:
        eye_score -= 0.1
    if not is_tightening:
        eye_score -= 0.15
    if abs(to_pivot_pct) > 5.0:
        eye_score -= 0.1
    if overhead_main != "없음":
        eye_score -= 0.05
    eye_score = round(max(0.1, min(1.0, eye_score)), 1)

    rule_reasons = []
    if not kospi_above_200:
        rule_reasons.append("코스피가 200일선 아래")
    if missing:
        rule_reasons.append("우리 VCP 기준에 모자람")

    can_buy = len(rule_reasons) == 0
    if can_buy:
        rule_msg = "우리 규칙에 맞아요. 살 자리를 종가로 넘고 거래가 평소의 1.5배 이상이면 진입해요."
    else:
        rule_msg = f"우리 규칙으로는 안 사요. {', '.join(rule_reasons)}."

    return {
        "cur_close": int(round(cur_close)),
        "pivot": pivot,
        "to_pivot_pct": round(to_pivot_pct, 1),
        "req_tv_eok": req_tv_eok,
        "stop_price": stop_price,
        "stop_pct": round(stop_pct, 1),
        "half_target": half_target,
        "half_target_pct": round(half_target_pct, 1),
        "ma50": round_krx_tick(ma50),
        "weight_pct": weight_pct,
        "risk_per_trade_pct": risk_per_trade_pct,
        "overhead_main": overhead_main,
        "overhead_sub": overhead_sub,
        "missing": missing,
        "eye_score": eye_score,
        "can_buy": can_buy,
        "rule_msg": rule_msg,
        "contractions": contractions,
    }


def build_minervini_vcp_dark_chart(df: pd.DataFrame, vcp: dict, days: int = 120) -> go.Figure:
    """마크 미너비니 VCP 전용 다크 차트 (50일선 · 수축 지그재그 % · 절반/살 자리/손절 기준선)"""
    view = df.tail(min(days, len(df))).copy()
    view["MA50"] = df["Close"].astype(float).rolling(min(50, len(df))).mean().reindex(view.index)

    real_dates = [d.strftime("%Y-%m-%d") for d in view.index]
    real_set = set(real_dates)
    # 우측 기준선 라벨 공간 확보용 투명 패딩 카테고리
    pad_slots = [f"__pad_{k}" for k in range(24)]
    all_x = real_dates + pad_slots

    fig = make_subplots(
        rows=2,
        cols=1,
        shared_xaxes=True,
        vertical_spacing=0.03,
        row_heights=[0.78, 0.22],
    )

    # OHLC 바 (다크 테마 빨강/파랑)
    fig.add_trace(
        go.Ohlc(
            x=real_dates,
            open=view["Open"],
            high=view["High"],
            low=view["Low"],
            close=view["Close"],
            increasing_line_color="#e05a47",
            decreasing_line_color="#4b83d8",
            line=dict(width=1.4),
            name="주가",
            showlegend=False,
        ),
        row=1,
        col=1,
    )

    # 우측 패딩 영역 축 확장용 투명 트레이스
    fig.add_trace(
        go.Scatter(
            x=[pad_slots[-1]],
            y=[vcp["pivot"]],
            mode="markers",
            marker=dict(opacity=0),
            hoverinfo="skip",
            showlegend=False,
        ),
        row=1,
        col=1,
    )

    # 50일 이동평균선 (보라색)
    fig.add_trace(
        go.Scatter(
            x=real_dates,
            y=view["MA50"],
            mode="lines",
            line=dict(color="#b36ae2", width=1.8),
            name="50일선",
            showlegend=False,
        ),
        row=1,
        col=1,
    )

    # VCP 수축 지그재그 흰색 점선 & 깊이(%) 라벨
    ctrs = [c for c in vcp.get("contractions", []) if c["hi_date"] in real_set and c["lo_date"] in real_set]
    if ctrs:
        zx, zy = [], []
        for idx_c, c in enumerate(ctrs):
            zx.extend([c["hi_date"], c["lo_date"]])
            zy.extend([c["hi_val"], c["lo_val"]])
            if idx_c < len(ctrs) - 1:
                zx.append(ctrs[idx_c + 1]["hi_date"])
                zy.append(ctrs[idx_c + 1]["hi_val"])
            fig.add_annotation(
                x=c["lo_date"],
                y=c["lo_val"],
                text=f"<b>{int(round(c['depth_pct']))}%</b>",
                showarrow=False,
                yshift=-14,
                font=dict(size=11, color="#f8fafc", family="sans-serif"),
                row=1,
                col=1,
            )
        fig.add_trace(
            go.Scatter(
                x=zx,
                y=zy,
                mode="lines",
                line=dict(color="rgba(255,255,255,0.88)", width=1.35, dash="dash"),
                hoverinfo="skip",
                showlegend=False,
            ),
            row=1,
            col=1,
        )

    # 우측 수평 점선: 절반 팔기(흰색) · 살 자리(빨강) · 손절(파랑)
    if len(real_dates) >= 10:
        line_start = real_dates[max(0, len(real_dates) - 38)]
        line_end = pad_slots[3]
        lbl_x = pad_slots[4]

        for y_val, color, label in (
            (vcp["half_target"], "#e2e8f0", f"<b>절반 {vcp['half_target']:,}</b>"),
            (vcp["pivot"], "#ef4444", f"<b>살 자리 {vcp['pivot']:,}</b>"),
            (vcp["stop_price"], "#60a5fa", f"<b>손절 {vcp['stop_price']:,}</b>"),
        ):
            fig.add_shape(
                type="line",
                x0=line_start,
                x1=line_end,
                y0=y_val,
                y1=y_val,
                line=dict(color=color, width=1.35, dash="dot"),
                row=1,
                col=1,
            )
            fig.add_annotation(
                x=lbl_x,
                y=y_val,
                text=label,
                xanchor="left",
                yanchor="middle",
                showarrow=False,
                font=dict(size=11.5, color=color, family="sans-serif"),
                row=1,
                col=1,
            )

    # 거래량 바
    bar_colors = [
        "#e05a47" if float(c) >= float(o) else "#4b83d8"
        for o, c in zip(view["Open"], view["Close"])
    ]
    fig.add_trace(
        go.Bar(
            x=real_dates,
            y=view["Volume"],
            marker_color=bar_colors,
            opacity=0.88,
            name="거래량",
            showlegend=False,
        ),
        row=2,
        col=1,
    )

    y_min = min(float(view["Low"].min()), vcp["stop_price"]) * 0.93
    y_max = max(float(view["High"].max()), vcp["half_target"]) * 1.05

    fig.update_layout(
        height=370,
        margin=dict(l=8, r=58, t=10, b=10),
        paper_bgcolor="#131518",
        plot_bgcolor="#131518",
        xaxis_rangeslider_visible=False,
        font=dict(color="#94a3b8"),
        hovermode="x unified",
    )
    fig.update_xaxes(
        type="category",
        categoryorder="array",
        categoryarray=all_x,
        showticklabels=False,
        showgrid=False,
    )
    fig.update_yaxes(
        range=[y_min, y_max],
        side="right",
        gridcolor="rgba(255,255,255,0.06)",
        tickformat=",",
        row=1,
        col=1,
    )
    fig.update_yaxes(showticklabels=False, showgrid=False, row=2, col=1)
    return fig


def render_minervini_vcp_card(
    name: str,
    code: str,
    df: pd.DataFrame,
    kospi_above_200: bool = True,
    badge_text: str = "오늘 새로",
    chart_key: str = "",
) -> None:
    """마크 미너비니 스크리너 전용 다크 VCP 분석 카드(차트 + 매매 규칙표) 렌더링"""
    vcp = analyze_vcp_setup(df, kospi_above_200=kospi_above_200)
    missing_txt = ", ".join(vcp["missing"]) if vcp["missing"] else "충족"
    missing_color = "#e09f3e" if vcp["missing"] else "#4ade80"
    border_color = "#4ade80" if vcp["can_buy"] else "#e09f3e"
    sign = "+" if vcp["to_pivot_pct"] >= 0 else ""

    header_html = (
        f'<div class="vcp-dark-head">'
        f'<div style="display:flex;justify-content:space-between;align-items:flex-start;gap:12px;flex-wrap:wrap;">'
        f'<div>'
        f'<div style="font-size:1.25rem;font-weight:800;letter-spacing:-0.3px;color:#ffffff;">{name} '
        f'<span style="font-size:0.86rem;font-weight:600;color:#94a3b8;">({code})</span></div>'
        f'<div style="font-size:0.92rem;color:#e2e8f0;margin-top:4px;">'
        f'지금 <strong>{vcp["cur_close"]:,}원</strong>, 살 자리 <strong>{vcp["pivot"]:,}원</strong>까지 {sign}{vcp["to_pivot_pct"]:.1f}%</div>'
        f'<div style="font-size:0.86rem;color:{missing_color};margin-top:4px;font-weight:600;">'
        f'모자란 것: {missing_txt}</div>'
        f'</div>'
        f'<div style="font-size:0.86rem;color:#cbd5e1;font-weight:600;">'
        f'{badge_text}, 눈 점수 {vcp["eye_score"]:.1f}</div>'
        f'</div>'
        f'</div>'
    )
    st.markdown(header_html, unsafe_allow_html=True)

    c_left, c_right = st.columns([1.35, 1.0], gap="small")
    with c_left:
        fig = build_minervini_vcp_dark_chart(df, vcp)
        render_chart(fig, key=chart_key or f"vcp_dark_{code}")

    with c_right:
        panel_html = (
            f'<div class="vcp-dark-panel">'
            f'<div style="border-left:3px solid {border_color};padding-left:12px;margin-bottom:14px;line-height:1.5;font-weight:700;color:#f8fafc;">'
            f'{vcp["rule_msg"]}</div>'
            f'<table style="width:100%;border-collapse:collapse;">'
            f'<tr style="border-bottom:1px solid #26292e;">'
            f'<td style="padding:7px 0;color:#94a3b8;width:27%;">살 자리</td>'
            f'<td style="padding:7px 0;color:#ef4444;font-weight:800;width:32%;">{vcp["pivot"]:,}원</td>'
            f'<td style="padding:7px 0;color:#cbd5e1;">종가로 넘은 날에만</td></tr>'
            f'<tr style="border-bottom:1px solid #26292e;">'
            f'<td style="padding:7px 0;color:#94a3b8;">거래</td>'
            f'<td style="padding:7px 0;font-weight:700;color:#f8fafc;">{vcp["req_tv_eok"]:,}억원 이상</td>'
            f'<td style="padding:7px 0;color:#cbd5e1;">평소의 1.5배</td></tr>'
            f'<tr style="border-bottom:1px solid #26292e;">'
            f'<td style="padding:7px 0;color:#94a3b8;">손절</td>'
            f'<td style="padding:7px 0;color:#60a5fa;font-weight:800;">{vcp["stop_price"]:,}원</td>'
            f'<td style="padding:7px 0;color:#cbd5e1;">{vcp["stop_pct"]:.1f}%, 장중에 닿으면</td></tr>'
            f'<tr style="border-bottom:1px solid #26292e;">'
            f'<td style="padding:7px 0;color:#94a3b8;">절반 팔기</td>'
            f'<td style="padding:7px 0;font-weight:700;color:#f8fafc;">{vcp["half_target"]:,}원</td>'
            f'<td style="padding:7px 0;color:#cbd5e1;">+{vcp["half_target_pct"]:.1f}%, 손절 폭의 3배(3R)</td></tr>'
            f'<tr style="border-bottom:1px solid #26292e;">'
            f'<td style="padding:7px 0;color:#94a3b8;">나머지</td>'
            f'<td style="padding:7px 0;font-weight:700;color:#f8fafc;">50일선</td>'
            f'<td style="padding:7px 0;color:#cbd5e1;">지금 {vcp["ma50"]:,}원, 종가가 아래면</td></tr>'
            f'<tr style="border-bottom:1px solid #26292e;">'
            f'<td style="padding:7px 0;color:#94a3b8;">비중</td>'
            f'<td style="padding:7px 0;font-weight:700;color:#f8fafc;">계좌의 {vcp["weight_pct"]}%</td>'
            f'<td style="padding:7px 0;color:#cbd5e1;">손절하면 계좌의 {vcp["risk_per_trade_pct"]}%를 잃음(1R)</td></tr>'
            f'<tr>'
            f'<td style="padding:7px 0;color:#94a3b8;vertical-align:top;">위쪽 매물</td>'
            f'<td style="padding:7px 0;font-weight:700;color:#f8fafc;vertical-align:top;">{vcp["overhead_main"]}</td>'
            f'<td style="padding:7px 0;color:#cbd5e1;">{vcp["overhead_sub"]}</td></tr>'
            f'</table>'
            f'</div>'
        )
        st.markdown(panel_html, unsafe_allow_html=True)

    st.markdown('<div style="height:10px;"></div>', unsafe_allow_html=True)


def analyze_cup_with_handle(df: pd.DataFrame) -> dict:
    """윌리엄 오닐 컵위드핸들(Cup with Handle) 살 자리(Pivot) · 매수 구간 · 손절가 자동 분석"""
    empty = {
        "detected": False,
        "pivot": 0,
        "buy_zone_max": 0,
        "stop_price": 0,
        "target_price": 0,
        "to_pivot_pct": 0.0,
        "cup_depth_pct": 0.0,
        "handle_depth_pct": 0.0,
        "req_tv_eok": 0,
        "entry_status": "-",
        "handle_start": "",
        "handle_end": "",
    }
    if df is None or len(df) < 40:
        return empty

    recent = df.tail(min(130, len(df))).copy()
    handle_len = 15 if len(recent) >= 60 else 10
    cup_part = recent.iloc[:-handle_len]
    handle_part = recent.iloc[-handle_len:]
    if len(cup_part) < 20 or len(handle_part) < 5:
        return empty

    left_half = cup_part.iloc[: max(10, int(len(cup_part) * 0.58))]
    left_lip_pos = int(np.argmax(left_half["High"].values))
    left_lip_high = float(left_half["High"].iloc[left_lip_pos])

    after_lip = cup_part.iloc[left_lip_pos + 2 :]
    if len(after_lip) < 8:
        after_lip = cup_part
    cup_bottom = float(after_lip["Low"].min())
    cup_depth_pct = (1.0 - cup_bottom / max(left_lip_high, 1.0)) * 100.0

    handle_high = float(handle_part["High"].max())
    handle_low = float(handle_part["Low"].min())
    handle_depth_pct = (1.0 - handle_low / max(handle_high, 1.0)) * 100.0
    cup_mid = (left_lip_high + cup_bottom) / 2.0

    # 윌리엄 오닐 피벗(살 자리) = 핸들 고점 + 1호가, 매수 가능 구간 = 피벗 ~ +5%, 손절 = -7%, 1차 목표 = +20%
    pivot = round_krx_tick(handle_high * 1.001, mode="up")
    if pivot <= 0:
        return empty
    buy_zone_max = round_krx_tick(pivot * 1.05, mode="down")
    stop_price = round_krx_tick(pivot * 0.93, mode="down")
    target_price = round_krx_tick(pivot * 1.20, mode="up")

    cur_close = float(recent["Close"].iloc[-1])
    to_pivot_pct = (pivot / max(cur_close, 1.0) - 1.0) * 100.0

    # 오닐 돌파 거래대금 기준: 50일 평균 대비 +40% (1.4배)
    tv_s = df["Close"].astype(float) * df["Volume"].astype(float)
    avg_tv_eok = float(tv_s.tail(min(50, len(df))).mean()) / 1e8
    req_tv_eok = max(1, int(round(avg_tv_eok * 1.4)))

    if pivot <= cur_close <= buy_zone_max:
        entry_status = "🟢 매수 가능 (+5% 이내)"
    elif cur_close > buy_zone_max:
        entry_status = "🟠 추격 금지 (+5% 초과)"
    elif to_pivot_pct <= 5.0:
        entry_status = "🟡 돌파 임박 (5% 이내)"
    else:
        entry_status = "⚪ 핸들 형성 중"

    is_valid_cwh = bool(
        10.0 <= cup_depth_pct <= 38.0
        and handle_depth_pct <= 15.0
        and handle_low >= cup_mid
        and handle_high >= left_lip_high * 0.85
    )

    return {
        "detected": is_valid_cwh,
        "pivot": pivot,
        "buy_zone_max": buy_zone_max,
        "stop_price": stop_price,
        "target_price": target_price,
        "to_pivot_pct": round(to_pivot_pct, 1),
        "cup_depth_pct": round(max(0.0, cup_depth_pct), 1),
        "handle_depth_pct": round(max(0.0, handle_depth_pct), 1),
        "req_tv_eok": req_tv_eok,
        "entry_status": entry_status,
        "handle_start": handle_part.index[0].strftime("%Y-%m-%d"),
        "handle_end": handle_part.index[-1].strftime("%Y-%m-%d"),
    }


def add_oneil_cwh_overlay(fig: go.Figure, cwh: dict, x_labels: list[str]) -> go.Figure:
    """윌리엄 오닐 종목 캔들 차트에 핸들 구간 · 살 자리(Pivot) · 매수 구간(+5%) · 손절(-7%)을 표시합니다."""
    if not cwh or cwh.get("pivot", 0) <= 0 or not x_labels:
        return fig

    x_set = set(x_labels)
    h_start = cwh.get("handle_start", "")
    h_end = cwh.get("handle_end", "")
    if h_start in x_set and h_end in x_set:
        fig.add_vrect(
            x0=h_start,
            x1=h_end,
            fillcolor="rgba(250, 204, 21, 0.14)",
            line_width=0,
            annotation_text=f"핸들 (-{cwh['handle_depth_pct']:.1f}%)",
            annotation_position="top left",
            annotation_font=dict(size=10, color="#a16207"),
            row=1,
            col=1,
        )

    # 매수 가능 구간 (살 자리 ~ +5%) 초록 음영
    fig.add_hrect(
        y0=cwh["pivot"],
        y1=cwh["buy_zone_max"],
        fillcolor="rgba(22, 163, 74, 0.11)",
        line_width=0,
        row=1,
        col=1,
    )

    # 살 자리(Pivot) 빨간 점선
    fig.add_hline(
        y=cwh["pivot"],
        line_dash="dash",
        line_color="#dc2626",
        line_width=1.5,
        annotation_text=f"🎯 살 자리 {cwh['pivot']:,}원 (매수가능 ~{cwh['buy_zone_max']:,}원)",
        annotation_position="top right",
        annotation_font=dict(size=10.5, color="#dc2626"),
        row=1,
        col=1,
    )

    # 손절(-7%) 파란 점선
    fig.add_hline(
        y=cwh["stop_price"],
        line_dash="dot",
        line_color="#2563eb",
        line_width=1.2,
        annotation_text=f"손절 -7% ({cwh['stop_price']:,}원)",
        annotation_position="bottom right",
        annotation_font=dict(size=10, color="#2563eb"),
        row=1,
        col=1,
    )
    return fig


def render_oneil_cwh_banner(name: str, code: str, cur_price: int, cwh: dict) -> None:
    """윌리엄 오닐 컵위드핸들 살 자리 요약 배너 출력"""
    if not cwh or cwh.get("pivot", 0) <= 0:
        return
    sign = "+" if cwh["to_pivot_pct"] >= 0 else ""
    pat_badge = "정석 컵위드핸들 충족" if cwh.get("detected") else "컵/핸들 형성 진행 중"
    banner_html = (
        f'<div class="cwh-banner">'
        f'<strong>🎯 {name} ({code}) 컵위드핸들 살 자리 분석</strong> &nbsp;·&nbsp; '
        f'<span style="color:#475569;font-weight:700;">{pat_badge}</span> &nbsp;·&nbsp; '
        f'<strong>{cwh["entry_status"]}</strong><br/>'
        f'지금 <strong>{cur_price:,}원</strong> &nbsp;|&nbsp; '
        f'살 자리(Pivot) <strong style="color:#dc2626;">{cwh["pivot"]:,}원</strong> ({sign}{cwh["to_pivot_pct"]:.1f}%) &nbsp;|&nbsp; '
        f'매수 가능 구간(~+5%) <strong>{cwh["pivot"]:,} ~ {cwh["buy_zone_max"]:,}원</strong> &nbsp;|&nbsp; '
        f'손절(-7%) <strong style="color:#2563eb;">{cwh["stop_price"]:,}원</strong> &nbsp;|&nbsp; '
        f'1차 목표(+20%) <strong>{cwh["target_price"]:,}원</strong><br/>'
        f'<span style="color:#64748b;font-size:0.84rem;">'
        f'돌파 거래대금 기준: <strong>{cwh["req_tv_eok"]:,}억원 이상</strong> (50일 평균 1.4배) &nbsp;·&nbsp; '
        f'컵 깊이 -{cwh["cup_depth_pct"]:.1f}% &nbsp;·&nbsp; 핸들 깊이 -{cwh["handle_depth_pct"]:.1f}%</span>'
        f'</div>'
    )
    st.markdown(banner_html, unsafe_allow_html=True)


def build_stock_candle_chart(
    df: pd.DataFrame,
    title: str,
    strategy: str = "",
    buy_date: str = "-",
    buy_price: int = 0,
    height: int = 420,
    cwh_info: dict | None = None,
) -> go.Figure:
    """종목 캔들 + 거래량 + 이동평균선 (+ 매수2국면 매수위치 마커 / 윌리엄 오닐 살 자리) 차트"""
    sub = df.tail(120).copy()
    sub["MA5"] = df["Close"].rolling(5).mean().reindex(sub.index)
    sub["MA14"] = df["Close"].rolling(14).mean().reindex(sub.index)
    sub["MA20"] = df["Close"].rolling(20).mean().reindex(sub.index)
    sub["MA50"] = df["Close"].rolling(50).mean().reindex(sub.index)
    sub["MA60"] = df["Close"].rolling(60).mean().reindex(sub.index)
    sub["MA150"] = df["Close"].rolling(min(150, len(df))).mean().reindex(sub.index)
    sub["MA240"] = df["Close"].rolling(min(240, len(df))).mean().reindex(sub.index)

    x_labels = [d.strftime("%Y-%m-%d") for d in sub.index]

    fig = make_subplots(
        rows=2,
        cols=1,
        shared_xaxes=True,
        vertical_spacing=0.04,
        row_heights=[0.76, 0.24],
    )

    fig.add_trace(
        go.Candlestick(
            x=x_labels,
            open=sub["Open"],
            high=sub["High"],
            low=sub["Low"],
            close=sub["Close"],
            increasing_line_color="#e11d48",
            decreasing_line_color="#2563eb",
            name="주가",
        ),
        row=1,
        col=1,
    )

    if strategy == "매수2국면":
        ma_specs = [
            ("MA5", "5일선", "#e11d48", "solid", 1.8),
            ("MA14", "14일선", "#10b981", "dot", 1.6),
            ("MA20", "20일선", "#111827", "solid", 2.0),
            ("MA60", "60일선", "#2563eb", "solid", 1.4),
            ("MA240", "240일선", "#92400e", "solid", 1.4),
        ]
    else:
        ma_specs = [
            ("MA20", "20일선", "#10b981", "solid", 1.5),
            ("MA50", "50일선", "#2563eb", "solid", 1.6),
            ("MA150", "150일선", "#8b5cf6", "dot", 1.4),
        ]

    for col_name, lbl, color, dash, width in ma_specs:
        fig.add_trace(
            go.Scatter(
                x=x_labels,
                y=sub[col_name],
                mode="lines",
                name=lbl,
                line=dict(color=color, width=width, dash=dash),
            ),
            row=1,
            col=1,
        )

    # 매수2국면 매수위치 마커 표기
    if strategy == "매수2국면" and buy_date and buy_date != "-" and buy_price > 0 and buy_date in x_labels:
        b_idx = x_labels.index(buy_date)
        marker_y = float(sub["Low"].iloc[b_idx]) * 0.975
        fig.add_trace(
            go.Scatter(
                x=[buy_date],
                y=[marker_y],
                mode="markers+text",
                marker=dict(symbol="triangle-up", size=14, color="#e11d48"),
                text=[f"▲ 매수 {int(buy_price):,}원"],
                textposition="bottom center",
                textfont=dict(color="#e11d48", size=11, family="sans-serif"),
                name="매수위치",
                showlegend=False,
            ),
            row=1,
            col=1,
        )

    # 윌리엄 오닐 컵위드핸들 살 자리 오버레이
    if strategy == "윌리엄 오닐 (컵 위드 핸들)" and cwh_info:
        add_oneil_cwh_overlay(fig, cwh_info, x_labels)

    vol_colors = [
        "#fca5a5" if float(sub["Close"].iloc[i]) >= float(sub["Open"].iloc[i]) else "#93c5fd"
        for i in range(len(sub))
    ]
    fig.add_trace(
        go.Bar(
            x=x_labels,
            y=sub["Volume"],
            marker_color=vol_colors,
            name="거래량",
            showlegend=False,
        ),
        row=2,
        col=1,
    )

    fig.update_layout(
        title=dict(text=title, font=dict(size=14)),
        height=height,
        xaxis_rangeslider_visible=False,
        margin=dict(l=12, r=12, t=42, b=16),
        legend=dict(orientation="h", yanchor="bottom", y=1.01, xanchor="right", x=1),
        hovermode="x unified",
    )
    fig.update_xaxes(type="category", nticks=6)
    return fig


# -----------------------------------------------------------------------------
# 8. 3대 트레이더 전략 + 매수2국면 점수 계산
# -----------------------------------------------------------------------------
def score_strategies(
    df: pd.DataFrame,
    strategy: str,
    min_rs: int = 70,
    max_pullback: float = 15.0,
    strict_filter: bool = True,
    min_trade_val_eok: float = SCREENER_MIN_TRADE_VAL_EOK,
) -> pd.DataFrame:
    if df is None or df.empty:
        return pd.DataFrame()

    work = df.copy()
    if "20일거래대금(억)" in work.columns and min_trade_val_eok > 0:
        work = work[work["20일거래대금(억)"] >= min_trade_val_eok].copy()
    if work.empty:
        return work

    scores = []
    passed = []

    for _, r in work.iterrows():
        rs = float(r["RS"])
        dd = abs(float(r["고점대비(%)"]))
        vcp = float(r["수축폭(%)"])
        adr = float(r["ADR(%)"])
        r3m = float(r["3개월(%)"])
        aligned = bool(r["정배열"])
        ema_ok = bool(r["EMA지지"])

        if strategy == "윌리엄 오닐 (컵 위드 핸들)":
            s = 0
            s += 30 if rs >= min_rs else (15 if rs >= min_rs - 10 else 0)
            s += 25 if dd <= max_pullback else (12 if dd <= max_pullback + 8 else 0)
            s += 20 if r3m >= 15 else (10 if r3m >= 5 else 0)
            s += 15 if bool(r["위50일선"]) else 0
            s += 10 if vcp <= 15 else 0
            ok = rs >= min_rs and dd <= max_pullback and bool(r["위50일선"])
        elif strategy == "마크 미너비니 (트렌드 템플릿 & VCP)":
            s = 0
            s += 30 if aligned else (12 if bool(r["위50일선"]) else 0)
            s += 25 if rs >= min_rs else (10 if rs >= min_rs - 10 else 0)
            s += 25 if vcp <= max_pullback else (10 if vcp <= max_pullback + 5 else 0)
            s += 20 if dd <= 25 else 0
            ok = aligned and rs >= min_rs and vcp <= max_pullback
        elif strategy == "크리스티안 쿨라메기 (브레이크아웃)":
            s = 0
            s += 30 if r3m >= 25 else (15 if r3m >= 12 else 0)
            s += 25 if ema_ok else 0
            s += 20 if adr >= 3.5 else (10 if adr >= 2.5 else 0)
            s += 25 if rs >= min_rs else 0
            ok = ema_ok and rs >= min_rs and dd <= max_pullback + 5
        else:  # 매수2국면
            s = int(r["매수2국면점수"])
            ok = bool(r["매수2국면충족"]) and rs >= min_rs and dd <= max(max_pullback, 12.0)

        scores.append(int(min(100, s)))
        passed.append(ok)

    work["매칭률(%)"] = scores
    work["_pass"] = passed
    if strict_filter:
        work = work[work["_pass"]]

    return work.sort_values(by=["매칭률(%)", "RS", "20일거래대금(억)"], ascending=False).drop(columns=["_pass"]).reset_index(drop=True)


# -----------------------------------------------------------------------------
# 9. 매수2국면 모의 매매일지 & 기간별 백테스트 엔진
# -----------------------------------------------------------------------------
def load_sim_journal_file() -> list[dict]:
    """저장된 모의 매매일지 JSON 파일을 불러옵니다."""
    if not os.path.exists(SIM_JOURNAL_FILE):
        return []
    try:
        with open(SIM_JOURNAL_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, list):
            return data[:SIM_MAX_STOCKS]
    except Exception:
        pass
    return []


def save_sim_journal_file(entries: list[dict]) -> None:
    """모의 매매일지 목록을 JSON 파일로 저장합니다."""
    try:
        with open(SIM_JOURNAL_FILE, "w", encoding="utf-8") as f:
            json.dump(entries[:SIM_MAX_STOCKS], f, ensure_ascii=False, indent=2)
    except Exception:
        pass


def get_buy2_sim_candidates(universe_df: pd.DataFrame) -> pd.DataFrame:
    """매수2국면 조건 + 시총 5천억 이상 + 하루 거래대금 50억 이상 필터를 통과한 모의 매수 후보를 반환합니다."""
    if universe_df is None or universe_df.empty:
        return pd.DataFrame()
    scored = score_strategies(universe_df, "매수2국면", min_rs=60, max_pullback=12.0, strict_filter=True)
    if scored.empty:
        return scored
    cond = (
        (scored["시총(조)"] >= SIM_MIN_MARCAP_TRIL)
        & (scored["20일거래대금(억)"] >= SIM_MIN_TRADE_VAL_EOK)
        & (scored["매수발생일"].astype(str) != "-")
        & (scored["매수가격"] > 0)
    )
    return scored[cond].copy()


def evaluate_sim_journal(
    entries: list[dict],
    hist_map: dict,
    universe_df: pd.DataFrame,
) -> tuple[pd.DataFrame, dict]:
    """모의 매매일지 종목별 -8% 손절 / +24% 익절 자동 체결 및 전체 누적 수익률·수익금을 계산합니다."""
    if not entries:
        empty_summary = {
            "count": 0,
            "total_invested": 0,
            "total_pnl": 0,
            "total_return_pct": 0.0,
            "realized_pnl": 0,
            "unrealized_pnl": 0,
            "tp_cnt": 0,
            "sl_cnt": 0,
            "hold_cnt": 0,
        }
        return pd.DataFrame(), empty_summary

    univ_lookup = {}
    if universe_df is not None and not universe_df.empty:
        for _, ur in universe_df.iterrows():
            univ_lookup[str(ur["코드"])] = ur

    rows = []
    total_invested = 0
    total_pnl = 0
    realized_pnl = 0
    unrealized_pnl = 0
    tp_cnt = 0
    sl_cnt = 0
    hold_cnt = 0

    for idx_e, ent in enumerate(entries):
        code = str(ent.get("code", "")).strip()
        name = str(ent.get("name", code)).strip()
        buy_date = str(ent.get("buy_date", "")).strip()
        buy_price = int(round(float(ent.get("buy_price", 0) or 0)))
        capital = int(round(float(ent.get("capital", SIM_CAPITAL_PER_STOCK) or SIM_CAPITAL_PER_STOCK)))

        if buy_price <= 0:
            continue

        qty = max(1, capital // buy_price)
        invested = qty * buy_price
        sl_price = buy_price * (1.0 + SIM_STOP_LOSS_PCT / 100.0)
        tp_price = buy_price * (1.0 + SIM_TAKE_PROFIT_PCT / 100.0)

        u_row = univ_lookup.get(code)
        marcap_tril = float(ent.get("marcap_tril", 0.0) or 0.0)
        trade_val_eok = float(ent.get("trade_val_eok", 0.0) or 0.0)
        if u_row is not None:
            marcap_tril = float(u_row.get("시총(조)", marcap_tril))
            trade_val_eok = float(u_row.get("20일거래대금(억)", trade_val_eok))

        status = "보유중"
        exit_date = "-"
        eval_price = buy_price
        ret_pct = 0.0

        df = hist_map.get(code)
        if df is not None and not df.empty:
            eval_price = int(round(float(df["Close"].iloc[-1])))
            ret_pct = ((eval_price - buy_price) / buy_price) * 100.0

            try:
                buy_ts = pd.Timestamp(buy_date)
                after_df = df[df.index > buy_ts]
            except Exception:
                after_df = pd.DataFrame()

            for dt_idx, bar in after_df.iterrows():
                low_v = float(bar["Low"])
                high_v = float(bar["High"])
                if low_v <= sl_price:
                    status = "손절(-8%)"
                    exit_date = dt_idx.strftime("%Y-%m-%d")
                    eval_price = int(round(sl_price))
                    ret_pct = SIM_STOP_LOSS_PCT
                    break
                if high_v >= tp_price:
                    status = "익절(+24%)"
                    exit_date = dt_idx.strftime("%Y-%m-%d")
                    eval_price = int(round(tp_price))
                    ret_pct = SIM_TAKE_PROFIT_PCT
                    break
        elif u_row is not None:
            eval_price = int(round(float(u_row.get("현재가", buy_price))))
            ret_pct = ((eval_price - buy_price) / buy_price) * 100.0

        pnl = int(round((eval_price - buy_price) * qty))
        total_invested += invested
        total_pnl += pnl

        if status == "익절(+24%)":
            tp_cnt += 1
            realized_pnl += pnl
        elif status == "손절(-8%)":
            sl_cnt += 1
            realized_pnl += pnl
        else:
            hold_cnt += 1
            unrealized_pnl += pnl

        rows.append({
            "번호": idx_e + 1,
            "상태": status,
            "종목명": name,
            "코드": code,
            "시총(조)": round(marcap_tril, 2),
            "거래대금(억)": round(trade_val_eok, 1),
            "매수일": buy_date,
            "매수가": buy_price,
            "수량": qty,
            "매수금액": invested,
            "목표가(+24%)": int(round(tp_price)),
            "손절가(-8%)": int(round(sl_price)),
            "현재/청산가": eval_price,
            "청산일": exit_date,
            "수익률(%)": round(ret_pct, 2),
            "수익금(원)": pnl,
        })

    total_ret_pct = (total_pnl / total_invested * 100.0) if total_invested > 0 else 0.0
    summary = {
        "count": len(rows),
        "total_invested": total_invested,
        "total_pnl": total_pnl,
        "total_return_pct": round(total_ret_pct, 2),
        "realized_pnl": realized_pnl,
        "unrealized_pnl": unrealized_pnl,
        "tp_cnt": tp_cnt,
        "sl_cnt": sl_cnt,
        "hold_cnt": hold_cnt,
    }
    return pd.DataFrame(rows), summary


def run_buy2_backtest(
    hist_map: dict,
    universe_df: pd.DataFrame,
    start_date_str: str = "2026-01-02",
    end_date_str: str = "2026-12-24",
    capital_per_stock: int = SIM_CAPITAL_PER_STOCK,
    stop_loss_pct: float = SIM_STOP_LOSS_PCT,
    take_profit_pct: float = SIM_TAKE_PROFIT_PCT,
    min_marcap_tril: float = SIM_MIN_MARCAP_TRIL,
    min_trade_val_eok: float = SIM_MIN_TRADE_VAL_EOK,
    max_concurrent: int = SIM_MAX_STOCKS,
    require_2060: bool = True,
) -> tuple[pd.DataFrame, pd.DataFrame, dict]:
    """
    지정 기간(예: 2026-01-02 ~ 2026-12-24) 동안 실제 일봉 데이터로
    매수2국면 조건 매매 백테스트(익절/손절/보유, 승률, 총 수익금, 전체 종목)를 수행합니다.
    """
    empty_stats = {
        "total_trades": 0,
        "closed_trades": 0,
        "tp_cnt": 0,
        "sl_cnt": 0,
        "hold_cnt": 0,
        "win_rate_closed": 0.0,
        "win_rate_all": 0.0,
        "total_pnl": 0,
        "realized_pnl": 0,
        "unrealized_pnl": 0,
        "avg_ret_pct": 0.0,
        "max_concurrent_used": 0,
        "base_capital": 0,
        "cum_return_pct": 0.0,
        "mdd_pct": 0.0,
        "cagr_pct": 0.0,
        "payoff_ratio": 0.0,
        "period_label": "",
    }
    if universe_df is None or universe_df.empty or not hist_map:
        return pd.DataFrame(), pd.DataFrame(), empty_stats

    start_ts = pd.Timestamp(start_date_str)
    end_ts = pd.Timestamp(end_date_str)

    # 1) 시총 필터 통과 종목 준비 & 일별 매수2국면 신호 사전 계산
    cand_univ = universe_df[universe_df["시총(조)"] >= min_marcap_tril].copy()
    if cand_univ.empty:
        return pd.DataFrame(), pd.DataFrame(), empty_stats

    signals_by_date: dict[pd.Timestamp, list[dict]] = {}
    bar_lookup: dict[str, dict[pd.Timestamp, tuple[float, float, float]]] = {}
    all_dates_set = set()

    for _, row in cand_univ.iterrows():
        code = str(row["코드"])
        df = hist_map.get(code)
        if df is None or len(df) < 70:
            continue

        df_cut = df[df.index <= end_ts]
        if len(df_cut) < 65:
            continue

        close = df_cut["Close"].astype(float)
        open_s = df_cut["Open"].astype(float)
        high_s = df_cut["High"].astype(float)
        low_s = df_cut["Low"].astype(float)
        vol = df_cut["Volume"].astype(float)

        ma5 = close.rolling(5).mean()
        ma14 = close.rolling(14).mean()
        ma20 = close.rolling(20).mean()
        ma60 = close.rolling(60).mean()
        vol20 = vol.rolling(20).mean()
        tv20_eok = (close * vol).rolling(20).mean() / 1e8

        idx_arr = df_cut.index
        c_arr = close.values
        o_arr = open_s.values
        h_arr = high_s.values
        l_arr = low_s.values
        v_arr = vol.values
        m5_arr = ma5.values
        m14_arr = ma14.values
        m20_arr = ma20.values
        m60_arr = ma60.values
        v20_arr = vol20.values
        tv20_arr = tv20_eok.values

        # 기간 내 일별 OHLC 조회용 맵 구성
        b_map = {}
        for i in range(len(idx_arr)):
            dt = idx_arr[i]
            if dt < start_ts:
                continue
            all_dates_set.add(dt)
            b_map[dt] = (float(h_arr[i]), float(l_arr[i]), float(c_arr[i]))
        bar_lookup[code] = b_map

        # 매수2국면 신호 탐지 (i >= 65)
        for i in range(65, len(idx_arr)):
            dt = idx_arr[i]
            if dt < start_ts or dt > end_ts:
                continue
            if np.isnan(m20_arr[i]) or np.isnan(m20_arr[i - 5]) or np.isnan(m60_arr[i]) or np.isnan(v20_arr[i]):
                continue
            if tv20_arr[i] < min_trade_val_eok:
                continue

            ck = c_arr[i]
            ok = o_arr[i]
            lk = l_arr[i]
            m5k = m5_arr[i]
            m14k = m14_arr[i]
            m20k = m20_arr[i]
            m20_prev5 = m20_arr[i - 5]
            m60k = m60_arr[i]
            ck_prev = c_arr[i - 1]
            m5_prev = m5_arr[i - 1]
            vk = v_arr[i]
            v20k = v20_arr[i]

            if m20k <= 0 or m20_prev5 <= 0 or ck <= 0:
                continue

            ma20_rising = m20k > m20_prev5 * 1.001
            no_dc = m5k >= m20k * 0.992
            above_20 = ck >= m20k * 0.99
            align_2060 = m20k > m60k
            if require_2060 and not align_2060:
                continue

            is_bull = ck >= ok and ck > ck_prev
            cross_5 = ck >= m5k and (ck_prev <= m5_prev * 1.005 or lk <= m5k * 1.01)
            touch_14_or_20 = lk <= m14k * 1.025 or lk <= m20k * 1.03
            vol_turn = v20k > 0 and vk >= v20k * 0.9

            if not (ma20_rising and no_dc and above_20 and is_bull and (cross_5 or touch_14_or_20) and vol_turn):
                continue

            # 최근 7일 저가 기준 유형 판정
            win_l = l_arr[i - 6 : i + 1]
            win_m14 = m14_arr[i - 6 : i + 1]
            win_m20 = m20_arr[i - 6 : i + 1]
            gap14 = float(np.min((win_l - win_m14) / np.maximum(win_m14, 1e-6)))
            gap20 = float(np.min((win_l - win_m20) / np.maximum(win_m20, 1e-6)))
            gap_5_20 = (m5k - m20k) / m20k * 100.0

            if -0.025 <= gap14 <= 0.025 and gap20 > 0.005:
                b_type = "14일선 지지"
                prio = 3
            elif -0.03 <= gap20 <= 0.035:
                b_type = "20일선 지지"
                prio = 2
            elif ck >= m5k * 0.985 and 0.0 <= gap_5_20 <= 9.0:
                b_type = "5일선 강세조정"
                prio = 1
            else:
                continue

            signals_by_date.setdefault(dt, []).append({
                "code": code,
                "name": str(row["종목명"]),
                "market": str(row["시장"]),
                "marcap_tril": float(row["시총(조)"]),
                "tv20_eok": round(float(tv20_arr[i]), 1),
                "buy_price": int(round(ck)),
                "type": b_type,
                "prio": prio,
            })

    if not all_dates_set:
        return pd.DataFrame(), pd.DataFrame(), empty_stats

    sorted_dates = sorted(all_dates_set)

    # 2) 날짜순 포트폴리오 시뮬레이션
    active_positions: dict[str, dict] = {}
    closed_trades: list[dict] = []
    equity_curve: list[dict] = []
    cum_realized_pnl = 0
    max_concurrent_used = 0

    for dt in sorted_dates:
        # (A) 기존 보유 종목 손절(-8%) / 익절(+24%) 청산 체크
        to_close = []
        for code, pos in active_positions.items():
            bar = bar_lookup.get(code, {}).get(dt)
            if bar is None:
                continue
            hi_v, lo_v, cl_v = bar
            pos["last_price"] = int(round(cl_v))
            pos["last_date"] = dt
            pos["hold_days"] += 1

            if lo_v <= pos["sl_price"]:
                exit_p = int(round(pos["sl_price"]))
                pnl = int(round((exit_p - pos["buy_price"]) * pos["qty"]))
                pos.update({
                    "status": f"손절({stop_loss_pct:.0f}%)",
                    "exit_date": dt.strftime("%Y-%m-%d"),
                    "exit_price": exit_p,
                    "ret_pct": round(stop_loss_pct, 2),
                    "pnl": pnl,
                })
                to_close.append(code)
            elif hi_v >= pos["tp_price"]:
                exit_p = int(round(pos["tp_price"]))
                pnl = int(round((exit_p - pos["buy_price"]) * pos["qty"]))
                pos.update({
                    "status": f"익절(+{take_profit_pct:.0f}%)",
                    "exit_date": dt.strftime("%Y-%m-%d"),
                    "exit_price": exit_p,
                    "ret_pct": round(take_profit_pct, 2),
                    "pnl": pnl,
                })
                to_close.append(code)

        for code in to_close:
            pos = active_positions.pop(code)
            cum_realized_pnl += pos["pnl"]
            closed_trades.append(pos)

        # (B) 당일 매수2국면 신규 진입 체크 (종가 매수 가정)
        day_sigs = signals_by_date.get(dt, [])
        if day_sigs:
            day_sigs.sort(key=lambda x: (x["prio"], x["tv20_eok"]), reverse=True)
            for sig in day_sigs:
                code = sig["code"]
                if code in active_positions:
                    continue
                if max_concurrent > 0 and len(active_positions) >= max_concurrent:
                    break
                bp = sig["buy_price"]
                if bp <= 0:
                    continue
                qty = max(1, capital_per_stock // bp)
                active_positions[code] = {
                    "code": code,
                    "name": sig["name"],
                    "market": sig["market"],
                    "marcap_tril": sig["marcap_tril"],
                    "tv20_eok": sig["tv20_eok"],
                    "type": sig["type"],
                    "buy_date": dt.strftime("%Y-%m-%d"),
                    "buy_price": bp,
                    "qty": qty,
                    "invested": qty * bp,
                    "sl_price": bp * (1.0 + stop_loss_pct / 100.0),
                    "tp_price": bp * (1.0 + take_profit_pct / 100.0),
                    "last_price": bp,
                    "last_date": dt,
                    "hold_days": 0,
                    "status": "보유중",
                    "exit_date": "-",
                    "exit_price": bp,
                    "ret_pct": 0.0,
                    "pnl": 0,
                }

        max_concurrent_used = max(max_concurrent_used, len(active_positions))

        # 일별 평가손익 집계
        unrealized_today = sum(
            int(round((p["last_price"] - p["buy_price"]) * p["qty"]))
            for p in active_positions.values()
        )
        equity_curve.append({
            "일자": dt.strftime("%Y-%m-%d"),
            "누적수익금(원)": cum_realized_pnl + unrealized_today,
            "실현수익금(원)": cum_realized_pnl,
            "보유종목수": len(active_positions),
        })

    # 3) 종료일 기준 미청산 보유 종목 정리
    open_trades = []
    for pos in active_positions.values():
        ep = pos["last_price"]
        ret_p = ((ep - pos["buy_price"]) / pos["buy_price"]) * 100.0
        pnl = int(round((ep - pos["buy_price"]) * pos["qty"]))
        pos.update({
            "status": "기간말 보유",
            "exit_date": pos["last_date"].strftime("%Y-%m-%d"),
            "exit_price": ep,
            "ret_pct": round(ret_p, 2),
            "pnl": pnl,
        })
        open_trades.append(pos)

    all_trades = closed_trades + open_trades
    all_trades.sort(key=lambda x: (x["buy_date"], x["code"]))

    if not all_trades:
        return pd.DataFrame(), pd.DataFrame(equity_curve), empty_stats

    rows = []
    tp_cnt = 0
    sl_cnt = 0
    hold_cnt = 0
    realized_pnl = 0
    unrealized_pnl = 0

    for idx_t, t in enumerate(all_trades, start=1):
        st_txt = t["status"]
        if st_txt.startswith("익절"):
            tp_cnt += 1
            realized_pnl += t["pnl"]
        elif st_txt.startswith("손절"):
            sl_cnt += 1
            realized_pnl += t["pnl"]
        else:
            hold_cnt += 1
            unrealized_pnl += t["pnl"]

        rows.append({
            "번호": idx_t,
            "상태": st_txt,
            "종목명": t["name"],
            "코드": t["code"],
            "시장": t["market"],
            "시총(조)": round(t["marcap_tril"], 2),
            "유형": t["type"],
            "매수일": t["buy_date"],
            "매수가": t["buy_price"],
            "수량": t["qty"],
            "매수금액": t["invested"],
            "청산/평가일": t["exit_date"],
            "청산/평가가": t["exit_price"],
            "보유(거래일)": t["hold_days"],
            "수익률(%)": t["ret_pct"],
            "수익금(원)": t["pnl"],
        })

    trades_df = pd.DataFrame(rows)
    eq_df = pd.DataFrame(equity_curve)

    closed_cnt = tp_cnt + sl_cnt
    win_all_cnt = int((trades_df["수익금(원)"] > 0).sum())
    total_pnl = realized_pnl + unrealized_pnl

    # 기준 운용자본 (최대 동시 보유 한도 기준, 제한 없음이면 실제 최대 동시 보유 종목 수 기준)
    slots_for_cap = max_concurrent if max_concurrent > 0 else max(1, max_concurrent_used)
    base_capital = max(capital_per_stock, slots_for_cap * capital_per_stock)
    cum_return_pct = (total_pnl / base_capital) * 100.0 if base_capital > 0 else 0.0

    # 최대 낙폭(MDD, %) 계산
    mdd_pct = 0.0
    if not eq_df.empty and base_capital > 0:
        eq_vals = base_capital + eq_df["누적수익금(원)"].astype(float)
        peaks = eq_vals.cummax()
        dds = (eq_vals - peaks) / peaks.replace(0, np.nan) * 100.0
        if not dds.dropna().empty:
            mdd_pct = min(0.0, float(dds.min()))

    # 연평균 수익률(CAGR, %) 및 기간 라벨 계산
    actual_start = sorted_dates[0] if sorted_dates else start_ts
    actual_end = sorted_dates[-1] if sorted_dates else end_ts
    days_span = max(1, (actual_end - actual_start).days)
    years_span = days_span / 365.25
    period_label = f"{actual_start.strftime('%y.%m')} ~ {actual_end.strftime('%y.%m')} ({years_span:.1f}년)"

    final_mult = max(0.01, 1.0 + cum_return_pct / 100.0)
    if years_span >= 0.25:
        cagr_pct = (final_mult ** (1.0 / years_span) - 1.0) * 100.0
    else:
        cagr_pct = cum_return_pct

    # 평균 이익 ÷ 평균 손실 (손익비)
    win_rets = trades_df.loc[trades_df["수익률(%)"] > 0, "수익률(%)"]
    loss_rets = trades_df.loc[trades_df["수익률(%)"] < 0, "수익률(%)"]
    avg_win = float(win_rets.mean()) if not win_rets.empty else 0.0
    avg_loss = abs(float(loss_rets.mean())) if not loss_rets.empty else 0.0
    payoff_ratio = (avg_win / avg_loss) if avg_loss > 0 else (avg_win if avg_win > 0 else 0.0)

    stats = {
        "total_trades": len(trades_df),
        "closed_trades": closed_cnt,
        "tp_cnt": tp_cnt,
        "sl_cnt": sl_cnt,
        "hold_cnt": hold_cnt,
        "win_rate_closed": round((tp_cnt / closed_cnt * 100.0), 1) if closed_cnt > 0 else 0.0,
        "win_rate_all": round((win_all_cnt / len(trades_df) * 100.0), 1) if len(trades_df) > 0 else 0.0,
        "total_pnl": total_pnl,
        "realized_pnl": realized_pnl,
        "unrealized_pnl": unrealized_pnl,
        "avg_ret_pct": round(float(trades_df["수익률(%)"].mean()), 2),
        "max_concurrent_used": max_concurrent_used,
        "base_capital": int(base_capital),
        "cum_return_pct": round(cum_return_pct, 1),
        "mdd_pct": round(mdd_pct, 1),
        "cagr_pct": round(cagr_pct, 1),
        "payoff_ratio": round(payoff_ratio, 2),
        "period_label": period_label,
    }
    return trades_df, eq_df, stats


# -----------------------------------------------------------------------------
# 10. 차트모양 검색기 패턴 생성 및 유사도 계산
# -----------------------------------------------------------------------------
def generate_shape_template(preset: str, length: int) -> np.ndarray:
    t = np.linspace(0.0, 1.0, length)
    if preset == "쌍바닥 (W자 반등)":
        pts_x = [0.0, 0.20, 0.30, 0.50, 0.70, 0.80, 1.0]
        pts_y = [0.85, 0.20, 0.18, 0.55, 0.22, 0.25, 0.90]
        return np.interp(t, pts_x, pts_y)
    if preset == "상승 후 눌림목 (N자)":
        pts_x = [0.0, 0.40, 0.65, 1.0]
        pts_y = [0.15, 0.80, 0.48, 0.95]
        return np.interp(t, pts_x, pts_y)
    if preset == "컵 앤 핸들":
        pts_x = [0.0, 0.20, 0.42, 0.65, 0.80, 1.0]
        pts_y = [0.82, 0.28, 0.18, 0.80, 0.64, 0.94]
        return np.interp(t, pts_x, pts_y)
    if preset == "박스권 횡보 후 돌파":
        pts_x = [0.0, 0.18, 0.35, 0.52, 0.70, 1.0]
        pts_y = [0.30, 0.38, 0.28, 0.36, 0.30, 0.95]
        return np.interp(t, pts_x, pts_y)
    if preset == "역헤드앤숄더":
        pts_x = [0.0, 0.18, 0.32, 0.50, 0.68, 0.82, 1.0]
        pts_y = [0.70, 0.38, 0.68, 0.14, 0.68, 0.40, 0.92]
        return np.interp(t, pts_x, pts_y)
    # 급락 후 V자 반등
    pts_x = [0.0, 0.45, 1.0]
    pts_y = [0.90, 0.12, 0.92]
    return np.interp(t, pts_x, pts_y)


def search_similar_shapes(
    hist_map: dict,
    universe_df: pd.DataFrame,
    template: np.ndarray,
    period: int,
    vol_weight: float,
    min_volat: float,
    min_tv_eok: float,
    market_filter: str,
) -> list[dict]:
    results = []
    t_std = np.std(template)
    if t_std < 1e-8:
        return results
    t_norm = (template - np.mean(template)) / t_std

    for _, row in universe_df.iterrows():
        if market_filter != "전체" and row["시장"] != market_filter:
            continue
        if float(row["20일거래대금(억)"]) < min_tv_eok:
            continue
        code = str(row["코드"])
        df = hist_map.get(code)
        if df is None or len(df) < period:
            continue
        sub = df.tail(period)
        prices = sub["Close"].values.astype(float)
        mn, mx = float(np.min(prices)), float(np.max(prices))
        volat = ((mx - mn) / mn * 100.0) if mn > 0 else 0.0
        if volat < min_volat:
            continue
        p_std = np.std(prices)
        if p_std < 1e-8:
            continue
        p_norm = (prices - np.mean(prices)) / p_std
        corr = float(np.mean(t_norm * p_norm))
        price_sim = max(0.0, min(100.0, (corr + 1.0) / 2.0 * 100.0))

        # 후반부 거래대금 증가 가중치
        tv = (sub["Close"].values * sub["Volume"].values).astype(float)
        half = max(1, period // 2)
        tv_ratio = float(np.mean(tv[half:])) / max(1.0, float(np.mean(tv[:half])))
        vol_sim = min(100.0, tv_ratio * 55.0)

        total_sim = (1.0 - vol_weight) * price_sim + vol_weight * vol_sim
        results.append({
            "코드": code,
            "종목명": row["종목명"],
            "시장": row["시장"],
            "유사도(%)": round(total_sim, 1),
            "변동폭(%)": round(volat, 1),
            "현재가": row["현재가"],
            "20일거래대금(억)": row["20일거래대금(억)"],
            "df": sub,
        })

    results.sort(key=lambda x: x["유사도(%)"], reverse=True)
    return results[:12]


def search_historical_similar_shapes(
    hist_map: dict,
    universe_df: pd.DataFrame,
    template: np.ndarray,
    period: int,
    vol_weight: float,
    min_volat: float,
    min_tv_eok: float,
    market_filter: str,
) -> tuple[list[dict], dict]:
    """
    과거 전체 일봉 구간에서 그린 모양과 유사했던 시점을 탐색하고,
    해당 시점 이후 +20일(1개월) · +60일(3개월) · +120일(6개월) · +240일(1년) 승률과 평균 수익률을 계산합니다.
    """
    t_std = np.std(template)
    if t_std < 1e-8 or universe_df is None or universe_df.empty:
        return [], {}
    t_norm = (template - np.mean(template)) / t_std

    matches = []
    step = max(10, period // 3)

    for _, row in universe_df.iterrows():
        if market_filter != "전체" and row["시장"] != market_filter:
            continue
        if float(row["20일거래대금(억)"]) < min_tv_eok:
            continue
        code = str(row["코드"])
        df = hist_map.get(code)
        if df is None or len(df) < period + 25:
            continue

        closes = df["Close"].values.astype(float)
        vols = df["Volume"].values.astype(float)
        dates = df.index
        n_len = len(closes)
        max_start = n_len - period - 20
        if max_start <= 0:
            continue

        best_item = None
        for s in range(0, max_start + 1, step):
            seg_p = closes[s : s + period]
            mn, mx = float(np.min(seg_p)), float(np.max(seg_p))
            volat = ((mx - mn) / mn * 100.0) if mn > 0 else 0.0
            if volat < min_volat:
                continue
            p_std = np.std(seg_p)
            if p_std < 1e-8:
                continue
            p_norm = (seg_p - np.mean(seg_p)) / p_std
            corr = float(np.mean(t_norm * p_norm))
            price_sim = max(0.0, min(100.0, (corr + 1.0) / 2.0 * 100.0))

            seg_tv = seg_p * vols[s : s + period]
            half = max(1, period // 2)
            tv_ratio = float(np.mean(seg_tv[half:])) / max(1.0, float(np.mean(seg_tv[:half])))
            vol_sim = min(100.0, tv_ratio * 55.0)
            total_sim = (1.0 - vol_weight) * price_sim + vol_weight * vol_sim

            if best_item is None or total_sim > best_item["유사도(%)"]:
                end_i = s + period - 1
                base_p = closes[end_i]
                if base_p <= 0:
                    continue

                def _fwd_ret(days_ahead: int):
                    if end_i + days_ahead < n_len:
                        return round(((closes[end_i + days_ahead] - base_p) / base_p) * 100.0, 2)
                    return None

                fwd_end = min(n_len, end_i + 1 + 120)
                best_item = {
                    "코드": code,
                    "종목명": row["종목명"],
                    "시장": row["시장"],
                    "기준일": dates[end_i].strftime("%Y-%m-%d"),
                    "유사도(%)": round(total_sim, 1),
                    "변동폭(%)": round(volat, 1),
                    "ret_1m": _fwd_ret(20),
                    "ret_3m": _fwd_ret(60),
                    "ret_6m": _fwd_ret(120),
                    "ret_1y": _fwd_ret(240),
                    "pat_df": df.iloc[s : end_i + 1],
                    "fwd_df": df.iloc[end_i:fwd_end],
                }

        if best_item is not None and best_item["유사도(%)"] >= 62.0:
            matches.append(best_item)

    matches.sort(key=lambda x: x["유사도(%)"], reverse=True)
    top_pool = matches[:60]

    def _agg(field: str) -> dict:
        vals = [m[field] for m in top_pool if m[field] is not None]
        if not vals:
            return {"count": 0, "avg": None, "win_rate": None}
        avg_v = round(float(np.mean(vals)), 2)
        win_r = round(float(sum(1 for v in vals if v > 0) / len(vals) * 100.0), 1)
        return {"count": len(vals), "avg": avg_v, "win_rate": win_r}

    stats = {
        "m1": _agg("ret_1m"),
        "m3": _agg("ret_3m"),
        "m6": _agg("ret_6m"),
        "y1": _agg("ret_1y"),
        "total_samples": len(top_pool),
    }
    return top_pool[:12], stats


# -----------------------------------------------------------------------------
# 11. 세션 상태 초기화
# -----------------------------------------------------------------------------
if "view" not in st.session_state:
    st.session_state["view"] = "시장 상황"
if "is_unlocked" not in st.session_state:
    st.session_state["is_unlocked"] = False
if "chart_zoom_lock" not in st.session_state:
    st.session_state["chart_zoom_lock"] = True
if "scr_slider_lock" not in st.session_state:
    st.session_state["scr_slider_lock"] = True
if "shape_slider_lock" not in st.session_state:
    st.session_state["shape_slider_lock"] = True
if "kw_use_api" not in st.session_state:
    st.session_state["kw_use_api"] = False
if "research_memo" not in st.session_state:
    st.session_state["research_memo"] = ""
if "sim_journal" not in st.session_state:
    st.session_state["sim_journal"] = load_sim_journal_file()
if "ftd_selected_idx" not in st.session_state:
    st.session_state["ftd_selected_idx"] = "KOSPI"
if "ftd_period" not in st.session_state:
    st.session_state["ftd_period"] = "1년"
if "ftd_focus_date" not in st.session_state:
    st.session_state["ftd_focus_date"] = None


# -----------------------------------------------------------------------------
# 12. 상단 브랜드 타이틀(바코드 지그미니!!! · 블로그 링크) & 네비게이션 바
# -----------------------------------------------------------------------------
blog_href = get_blog_url()
st.markdown(
    f'<div class="brand-bar">'
    f'<div>'
    f'<div class="brand-title">📈 바코드 지그미니!!!</div>'
    f'<div class="brand-sub">KRX 시장 분석 · 400종목 패턴 스크리너 · 차트모양 검색기</div>'
    f'</div>'
    f'<a class="blog-link-btn" href="{blog_href}" target="_blank" rel="noopener noreferrer">'
    f'📝 블로그 바로가기 ↗'
    f'</a>'
    f'</div>',
    unsafe_allow_html=True,
)

try:
    nav_box = st.container(key="top_nav_bar")
except TypeError:
    nav_box = st.container()

with nav_box:
    nav_cols = st.columns([1.2, 1.1, 1.0, 1.35, 1.25, 0.9, 0.85, 1.35])
    nav_items = [
        ("시장 상황", "시장 상황"),
        ("스크리너", "스크리너"),
        ("차트북", "차트북"),
        ("차트모양 검색기", "차트모양 검색기"),
        ("엑셀 내보내기", "엑셀 내보내기"),
        ("연구", "연구"),
    ]

    for col, (label, view_key) in zip(nav_cols[:6], nav_items):
        with col:
            btn_type = "primary" if st.session_state["view"] == view_key else "secondary"
            if st.button(label, type=btn_type, use_container_width=True, key=f"nav_{view_key}"):
                st.session_state["view"] = view_key
                st.rerun()

    with nav_cols[6]:
        lock_icon = "🔓" if st.session_state.get("is_unlocked", False) else "🔒"
        with st.popover(lock_icon, use_container_width=True):
            if st.session_state.get("is_unlocked", False):
                st.success("관리자 로그인 상태")
                if st.button("🔒 로그아웃", use_container_width=True, key="pop_logout"):
                    st.session_state["is_unlocked"] = False
                    st.rerun()
            else:
                admin_pw = get_admin_password()
                if not admin_pw:
                    st.error("Secrets에 ADMIN_PASSWORD가 설정되어 있지 않습니다.")
                else:
                    with st.form("top_admin_login_form", clear_on_submit=True):
                        pw_in = st.text_input("관리자 로그인 번호", type="password", placeholder="비밀번호 입력")
                        if st.form_submit_button("로그인", type="primary", use_container_width=True):
                            if pw_in == admin_pw:
                                st.session_state["is_unlocked"] = True
                                st.rerun()
                            else:
                                st.error("비밀번호가 일치하지 않습니다.")

    with nav_cols[7]:
        z_locked = st.session_state.get("chart_zoom_lock", True)
        z_label = "📱 차트 잠금중" if z_locked else "🔓 차트 확대허용"
        if st.button(z_label, use_container_width=True, key="btn_zoom_lock"):
            st.session_state["chart_zoom_lock"] = not z_locked
            st.rerun()

# -----------------------------------------------------------------------------
# 13. 정기 스케줄 데이터 로드
# -----------------------------------------------------------------------------
refresh_slot, refresh_label = get_refresh_slots()
kw_app, kw_sec, kw_env = get_kiwoom_config()
kw_token, kw_token_err = (None, "")
if st.session_state.get("kw_use_api", False) and kw_app and kw_sec:
    kw_token, kw_token_err = kiwoom_issue_token(kw_app, kw_sec, kw_env)
kw_flag = f"{kw_env}_{bool(kw_token)}"

with st.spinner("KRX 시장 지수 및 400종목 데이터를 불러오는 중..."):
    kospi_df, kosdaq_df = load_index_data(refresh_slot)
    fut_data = load_futures_data(refresh_slot)
    universe_df, hist_map, breadth_pct = load_krx_universe_data(refresh_slot, kw_flag)

latest_date = (
    kospi_df.index[-1].strftime("%Y-%m-%d")
    if kospi_df is not None and not kospi_df.empty
    else datetime.now(KST).strftime("%Y-%m-%d")
)
now_kst_ui = datetime.now(KST)
is_live_session = (
    not is_krx_holiday(now_kst_ui.date())
    and (9, 0) <= (now_kst_ui.hour, now_kst_ui.minute) < (15, 30)
    and latest_date == now_kst_ui.strftime("%Y-%m-%d")
)
market_basis_label = f"{latest_date} 장중 기준" if is_live_session else f"{latest_date} 장 마감 기준"

ks_cnt = int((universe_df["시장"] == "KOSPI").sum()) if not universe_df.empty else 0
kq_cnt = int((universe_df["시장"] == "KOSDAQ").sum()) if not universe_df.empty else 0

st.caption(
    f"🕒 30분 정기 갱신: **{refresh_label}** (평일 09:00 ~ 20:00 매 30분 자동 갱신)  |  "
    f"📊 분석 대상 **{len(universe_df)}종목** (코스피 {ks_cnt} / 코스닥 {kq_cnt})"
)


# -----------------------------------------------------------------------------
# 14. VIEW 1: 시장 상황
# -----------------------------------------------------------------------------
def render_index_card(name: str, index_code: str, df: pd.DataFrame, refresh_slot_key: str) -> None:
    info = classify_daily_regimes(df)
    reg = info["regime"]
    badge_cls = "mkt-badge-up" if reg == "상승" else ("mkt-badge-down" if reg == "하락" else "mkt-badge-neutral")
    chg_cls = "mkt-chg-up" if info["pct"] >= 0 else "mkt-chg-down"

    intra_pts, prev_c = load_intraday_index_data(index_code, refresh_slot_key)
    if not intra_pts and df is not None and len(df) >= 15:
        intra_pts = [float(x) for x in df["Close"].tail(20).tolist()]
        prev_c = float(df["Close"].iloc[-2]) if len(df) >= 2 else intra_pts[0]
    svg_html = build_intraday_sparkline_svg(intra_pts, prev_c, width=148, height=44)

    card_html = (
        f'<div class="mkt-card">'
        f'<div class="mkt-card-top">'
        f'<div class="mkt-title">{name}</div>'
        f'<div style="display:flex; align-items:center; gap:8px;">'
        f'<span class="{badge_cls}">{reg}</span>'
        f'<span style="font-size:0.88rem; color:#6b7280; font-weight:700;">{info["streak"]}거래일째</span>'
        f'</div>'
        f'</div>'
        f'<div class="mkt-price-row">'
        f'<div>'
        f'<span class="mkt-price">{info["close"]:,.2f}</span>'
        f'<span class="{chg_cls}">{info["pct"]:+.2f}%</span>'
        f'</div>'
        f'<div>{svg_html}</div>'
        f'</div>'
        f'<div class="mkt-sub">{info["ma_text"]}</div>'
        f'<div class="mkt-pill">분산일 {info["dist_days"]}번 (최근 15거래일) · 1년 고점 {info["dd_1y"]:.1f}%</div>'
        f'</div>'
    )
    st.markdown(card_html, unsafe_allow_html=True)


def render_futures_block(f_data: dict) -> None:
    st.markdown(
        '<div class="sec-head"><span class="sec-title">선물 현황</span>'
        '<span class="sec-sub">코스피200 · 코스닥150</span></div>',
        unsafe_allow_html=True,
    )
    fc1, fc2 = st.columns(2)
    for col, key in ((fc1, "kospi200"), (fc2, "kosdaq150")):
        item = f_data.get(key, {})
        val = float(item.get("price", 0.0))
        diff = float(item.get("diff", 0.0))
        pct = float(item.get("pct", 0.0))
        val_txt = f"{val:,.2f}" if val > 0 else "장중 데이터 대기"
        chg_cls = "mkt-chg-up" if pct >= 0 else "mkt-chg-down"
        chg_html = f'<span class="{chg_cls}">{diff:+.2f} ({pct:+.2f}%)</span>' if val > 0 else ""
        fut_html = (
            f'<div class="mkt-card">'
            f'<div class="mkt-card-top">'
            f'<div class="mkt-title">{item.get("name", key)}</div>'
            f'<span style="font-size:0.82rem; color:#6b7280; font-weight:600;">최근월물 ({item.get("status", "연동")})</span>'
            f'</div>'
            f'<div style="display:flex; align-items:baseline; gap:8px; flex-wrap:wrap;">'
            f'<span class="mkt-price" style="font-size:1.75rem;">{val_txt}</span>'
            f'{chg_html}'
            f'</div>'
            f'</div>'
        )
        with col:
            st.markdown(fut_html, unsafe_allow_html=True)


if st.session_state["view"] == "시장 상황":
    st.markdown(
        f'<div class="sec-head"><span class="sec-title">지금 시장</span>'
        f'<span class="sec-sub">{market_basis_label}</span></div>',
        unsafe_allow_html=True,
    )

    c1, c2 = st.columns(2)
    with c1:
        render_index_card("코스피", "KOSPI", kospi_df, refresh_slot)
    with c2:
        render_index_card("코스닥", "KOSDAQ", kosdaq_df, refresh_slot)

    # FTD 확인 (NASDAQ · S&P 500 · KOSPI · KOSDAQ)
    render_ftd_section(refresh_slot, kospi_df, kosdaq_df)

    # 지수 추세 일봉 차트
    ch1, ch2 = st.columns(2)
    with ch1:
        render_chart(build_index_regime_chart(kospi_df, "코스피"), key="home_kospi_regime_chart")
    with ch2:
        render_chart(build_index_regime_chart(kosdaq_df, "코스닥"), key="home_kosdaq_regime_chart")

    render_futures_block(fut_data)

    st.markdown(
        '<div class="sec-head"><span class="sec-title">시장 체력</span>'
        '<span class="sec-sub">400종목 50일선 상회 비율 및 일별 추이</span></div>',
        unsafe_allow_html=True,
    )
    if not universe_df.empty:
        up_cnt = int((universe_df["등락률(%)"] > 0).sum())
        dn_cnt = int((universe_df["등락률(%)"] < 0).sum())
        flat_cnt = len(universe_df) - up_cnt - dn_cnt
        bm1, bm2, bm3, bm4 = st.columns(4)
        bm1.metric("전체 50일선 상회", f"{breadth_pct:.1f}%")
        bm2.metric("상승 종목", f"{up_cnt}개", delta=f"{up_cnt / max(1, len(universe_df)) * 100:.1f}%")
        bm3.metric("하락 종목", f"{dn_cnt}개", delta=f"-{dn_cnt / max(1, len(universe_df)) * 100:.1f}%", delta_color="inverse")
        bm4.metric("보합 종목", f"{flat_cnt}개")

    bc1, bc2 = st.columns([1.0, 1.35])
    with bc1:
        render_chart(build_breadth_chart(universe_df), key="breadth_chart_main")
    with bc2:
        render_chart(build_breadth_history_chart(hist_map, days=60), key="breadth_hist_main")

    # 오늘의 시장 주도주 TOP 10 요약
    if not universe_df.empty:
        st.markdown(
            '<div class="sec-head"><span class="sec-title">오늘의 주도주 TOP 10</span>'
            '<span class="sec-sub">거래대금 50억 이상 · RS 상대강도 상위</span></div>',
            unsafe_allow_html=True,
        )
        leaders_df = (
            universe_df[universe_df["20일거래대금(억)"] >= SCREENER_MIN_TRADE_VAL_EOK]
            .sort_values(by=["RS", "20일거래대금(억)"], ascending=False)
            .head(10)
        )
        lead_cols = [c for c in ["코드", "종목명", "시장", "시총(조)", "현재가", "등락률(%)", "RS", "3개월(%)", "20일거래대금(억)"] if c in leaders_df.columns]
        st.dataframe(leaders_df[lead_cols], use_container_width=True, hide_index=True)


# -----------------------------------------------------------------------------
# 15. VIEW 2: 스크리너 (3대 전략 + VCP 다크 카드 + 오닐 살 자리 + 매수2국면 보호)
# -----------------------------------------------------------------------------
elif st.session_state["view"] == "스크리너":
    st.markdown("#### 🔍 400종목 패턴 스크리너")

    strategy_list = [
        "윌리엄 오닐 (컵 위드 핸들)",
        "마크 미너비니 (트렌드 템플릿 & VCP)",
        "크리스티안 쿨라메기 (브레이크아웃)",
        "매수2국면",
    ]
    strat = st.radio("전략 선택", strategy_list, horizontal=True, key="scr_strategy_radio")

    # 매수2국면 비밀번호 보호
    if strat == "매수2국면" and not st.session_state.get("is_unlocked", False):
        st.warning("🔒 **매수2국면** 전략은 관리자 비밀번호 입력 후 열람할 수 있습니다.")
        admin_pw = get_admin_password()
        if not admin_pw:
            st.error("관리자 비밀번호가 설정되어 있지 않습니다. Streamlit Cloud Secrets에 `ADMIN_PASSWORD`를 등록해 주세요.")
        else:
            cp1, _ = st.columns([1.4, 2.6])
            with cp1:
                with st.form("buy2_pw_form", clear_on_submit=True):
                    pw_try = st.text_input("관리자 로그인 번호", type="password", placeholder="비밀번호를 입력하세요")
                    if st.form_submit_button("🔓 매수2국면 열기", type="primary", use_container_width=True):
                        if pw_try == admin_pw:
                            st.session_state["is_unlocked"] = True
                            st.rerun()
                        else:
                            st.error("비밀번호가 일치하지 않습니다.")
    else:
        # 모바일 슬라이더 잠금 버튼
        sl_col1, sl_col2, sl_col3 = st.columns([1.4, 1.3, 1.3])
        with sl_col1:
            s_locked = st.session_state.get("scr_slider_lock", True)
            if st.button(
                "🔒 조건 슬라이더 잠금중" if s_locked else "🔓 조건 슬라이더 조절 가능",
                use_container_width=True,
                key="btn_scr_slider_lock",
            ):
                st.session_state["scr_slider_lock"] = not s_locked
                st.rerun()
        with sl_col2:
            mkt_opt = st.selectbox("시장 필터", ["전체", "KOSPI", "KOSDAQ"], key="scr_mkt_filter")
        with sl_col3:
            strict_opt = st.checkbox("조건 엄격 충족만 보기", value=True, key="scr_strict_chk")

        f1, f2 = st.columns(2)
        with f1:
            min_rs = st.slider(
                "최소 RS 강도",
                min_value=40,
                max_value=95,
                value=70 if strat != "매수2국면" else 60,
                step=5,
                disabled=st.session_state.get("scr_slider_lock", True),
                key="scr_min_rs",
            )
        with f2:
            max_pb = st.slider(
                "최대 고점 괴리/수축 (%)",
                min_value=3.0,
                max_value=30.0,
                value=15.0 if strat != "매수2국면" else 12.0,
                step=1.0,
                disabled=st.session_state.get("scr_slider_lock", True),
                key="scr_max_pb",
            )

        base_df = universe_df if mkt_opt == "전체" else universe_df[universe_df["시장"] == mkt_opt]
        scored = score_strategies(
            base_df,
            strat,
            min_rs=min_rs,
            max_pullback=max_pb,
            strict_filter=strict_opt,
            min_trade_val_eok=SCREENER_MIN_TRADE_VAL_EOK,
        )

        st.markdown(f"검색 결과: **{len(scored)}종목** (하루 거래대금 {int(SCREENER_MIN_TRADE_VAL_EOK)}억 이상 기준)")
        if scored.empty:
            st.info("조건을 충족하는 종목이 없습니다. 슬라이더 잠금을 해제하고 조건을 완화해 보세요.")
        else:
            kospi_above_200 = is_index_above_ma200(kospi_df)
            cwh_map: dict[str, dict] = {}
            vcp_map: dict[str, dict] = {}

            if strat == "윌리엄 오닐 (컵 위드 핸들)":
                pivots, to_pivs, stops, targets, statuses = [], [], [], [], []
                for _, r in scored.iterrows():
                    code_s = str(r["코드"])
                    df_s = hist_map.get(code_s)
                    cwh = analyze_cup_with_handle(df_s) if df_s is not None else {}
                    cwh_map[code_s] = cwh
                    pivots.append(cwh.get("pivot", 0))
                    to_pivs.append(cwh.get("to_pivot_pct", 0.0))
                    stops.append(cwh.get("stop_price", 0))
                    targets.append(cwh.get("target_price", 0))
                    statuses.append(cwh.get("entry_status", "-"))
                scored["살 자리"] = pivots
                scored["살 자리까지(%)"] = to_pivs
                scored["손절(-7%)"] = stops
                scored["목표(+20%)"] = targets
                scored["진입상태"] = statuses
                disp_cols = [
                    "코드", "종목명", "시장", "현재가", "등락률(%)",
                    "살 자리", "살 자리까지(%)", "손절(-7%)", "목표(+20%)", "진입상태",
                    "매칭률(%)", "RS", "20일거래대금(억)",
                ]
            elif strat == "마크 미너비니 (트렌드 템플릿 & VCP)":
                pivots, to_pivs, stops, halfs, eyes = [], [], [], [], []
                for _, r in scored.iterrows():
                    code_s = str(r["코드"])
                    df_s = hist_map.get(code_s)
                    if df_s is not None and len(df_s) >= 20:
                        vcp = analyze_vcp_setup(df_s, kospi_above_200=kospi_above_200)
                        vcp_map[code_s] = vcp
                        pivots.append(vcp["pivot"])
                        to_pivs.append(vcp["to_pivot_pct"])
                        stops.append(vcp["stop_price"])
                        halfs.append(vcp["half_target"])
                        eyes.append(vcp["eye_score"])
                    else:
                        pivots.append(0)
                        to_pivs.append(0.0)
                        stops.append(0)
                        halfs.append(0)
                        eyes.append(0.0)
                scored["살 자리"] = pivots
                scored["살 자리까지(%)"] = to_pivs
                scored["손절가"] = stops
                scored["절반 팔기(3R)"] = halfs
                scored["눈 점수"] = eyes
                disp_cols = [
                    "코드", "종목명", "시장", "현재가", "등락률(%)",
                    "살 자리", "살 자리까지(%)", "손절가", "절반 팔기(3R)",
                    "눈 점수", "매칭률(%)", "RS", "20일거래대금(억)",
                ]
            elif strat == "매수2국면":
                disp_cols = [
                    "코드", "종목명", "시장", "시총(조)", "현재가", "등락률(%)",
                    "매칭률(%)", "매수2국면유형", "매수발생일", "매수가격", "RS", "20일거래대금(억)",
                ]
            else:
                disp_cols = [
                    "코드", "종목명", "시장", "시총(조)", "현재가", "등락률(%)",
                    "매칭률(%)", "RS", "고점대비(%)", "수축폭(%)", "20일거래대금(억)",
                ]

            valid_disp_cols = [c for c in disp_cols if c in scored.columns]
            st.dataframe(scored[valid_disp_cols], use_container_width=True, hide_index=True)

            st.markdown("---")
            view_mode = st.radio(
                "차트 보기 방식",
                ["1개 상세 보기", "상위 6개 모아보기", "상위 12개 모아보기", "상위 30개 모아보기"],
                horizontal=True,
                key="scr_chart_view_mode",
            )

            if view_mode == "1개 상세 보기":
                pick_list = [f"{r['종목명']} ({r['코드']})" for _, r in scored.iterrows()]
                sel_idx = st.selectbox("종목 선택", range(len(pick_list)), format_func=lambda i: pick_list[i], key="scr_one_pick")
                row = scored.iloc[sel_idx]
                code_s = str(row["코드"])
                df_c = hist_map.get(code_s)
                if df_c is not None:
                    if strat == "마크 미너비니 (트렌드 템플릿 & VCP)":
                        render_minervini_vcp_card(
                            name=str(row["종목명"]),
                            code=code_s,
                            df=df_c,
                            kospi_above_200=kospi_above_200,
                            badge_text=f"일치율 {row['매칭률(%)']}% · RS {row['RS']}",
                            chart_key=f"scr_vcp_single_{code_s}",
                        )
                    else:
                        price_txt = f"{int(row['현재가']):,}원 ({row['등락률(%)']:+.2f}%)"
                        cwh_info = cwh_map.get(code_s) if strat == "윌리엄 오닐 (컵 위드 핸들)" else None
                        if strat == "윌리엄 오닐 (컵 위드 핸들)" and cwh_info:
                            render_oneil_cwh_banner(str(row["종목명"]), code_s, int(row["현재가"]), cwh_info)
                            t_extra = f" | 🎯 살 자리 {cwh_info['pivot']:,}원 ({cwh_info['to_pivot_pct']:+.1f}%)"
                        elif strat == "매수2국면":
                            t_extra = f" · {row['매수2국면유형']} ({row['매수발생일']} / 매수가 {int(row['매수가격']):,}원)"
                        else:
                            t_extra = ""

                        fig = build_stock_candle_chart(
                            df_c,
                            title=f"{row['종목명']} ({code_s}) | 현재가 {price_txt} | 일치율 {row['매칭률(%)']}% | RS {row['RS']}{t_extra}",
                            strategy=strat,
                            buy_date=str(row.get("매수발생일", "-")),
                            buy_price=int(row.get("매수가격", 0) or 0),
                            height=460,
                            cwh_info=cwh_info,
                        )
                        render_chart(fig, key=f"scr_single_{code_s}")
            else:
                limit_n = 6 if "6개" in view_mode else (12 if "12개" in view_mode else 30)
                sub_rows = scored.head(limit_n)

                if strat == "마크 미너비니 (트렌드 템플릿 & VCP)":
                    # 다크 VCP 카드(좌 차트 + 우 매매규칙표)를 1열 풀폭으로 깔끔하게 출력
                    for i, (_, row) in enumerate(sub_rows.iterrows()):
                        code_s = str(row["코드"])
                        df_c = hist_map.get(code_s)
                        if df_c is None:
                            continue
                        render_minervini_vcp_card(
                            name=f"{i+1}. {row['종목명']}",
                            code=code_s,
                            df=df_c,
                            kospi_above_200=kospi_above_200,
                            badge_text=f"일치율 {row['매칭률(%)']}% · RS {row['RS']}",
                            chart_key=f"scr_vcp_grid_{limit_n}_{code_s}_{i}",
                        )
                else:
                    cols_2 = st.columns(2)
                    for i, (_, row) in enumerate(sub_rows.iterrows()):
                        code_s = str(row["코드"])
                        df_c = hist_map.get(code_s)
                        if df_c is None:
                            continue
                        price_txt = f"{int(row['현재가']):,}원({row['등락률(%)']:+.1f}%)"
                        cwh_info = cwh_map.get(code_s) if strat == "윌리엄 오닐 (컵 위드 핸들)" else None
                        if strat == "윌리엄 오닐 (컵 위드 핸들)" and cwh_info and cwh_info.get("pivot", 0) > 0:
                            t_extra = f" | 살 자리 {cwh_info['pivot']:,}원({cwh_info['to_pivot_pct']:+.1f}%)"
                        elif strat == "매수2국면":
                            t_extra = f" · {row['매수2국면유형']}"
                        else:
                            t_extra = ""

                        with cols_2[i % 2]:
                            fig = build_stock_candle_chart(
                                df_c,
                                title=f"{i+1}. {row['종목명']} | 현재가 {price_txt} | 일치율 {row['매칭률(%)']}% · RS {row['RS']}{t_extra}",
                                strategy=strat,
                                buy_date=str(row.get("매수발생일", "-")),
                                buy_price=int(row.get("매수가격", 0) or 0),
                                height=350,
                                cwh_info=cwh_info,
                            )
                            render_chart(fig, key=f"scr_grid_{limit_n}_{code_s}_{i}")
                            if strat == "윌리엄 오닐 (컵 위드 핸들)" and cwh_info and cwh_info.get("pivot", 0) > 0:
                                st.caption(
                                    f"🎯 살 자리 **{cwh_info['pivot']:,}원** (매수가능 ~{cwh_info['buy_zone_max']:,}원) · "
                                    f"손절 **{cwh_info['stop_price']:,}원**(-7%) · {cwh_info['entry_status']}"
                                )


# -----------------------------------------------------------------------------
# 16. VIEW 3: 차트북
# -----------------------------------------------------------------------------
elif st.session_state["view"] == "차트북":
    st.markdown("#### 📖 종목 차트북")
    if universe_df.empty:
        st.info("종목 데이터를 불러오지 못했습니다.")
    else:
        cb1, cb2 = st.columns([2.2, 1.0])
        with cb1:
            q_txt = st.text_input("종목명 또는 코드 검색", placeholder="예: 삼성전자, 005930, 한화...", key="cb_search")
        with cb2:
            cb_mkt = st.selectbox("시장", ["전체", "KOSPI", "KOSDAQ"], key="cb_mkt")

        cb_df = universe_df.copy()
        if cb_mkt != "전체":
            cb_df = cb_df[cb_df["시장"] == cb_mkt]
        if q_txt.strip():
            q_low = q_txt.strip().lower()
            cb_df = cb_df[
                cb_df["종목명"].str.lower().str.contains(q_low, na=False)
                | cb_df["코드"].str.contains(q_low, na=False)
            ]

        if cb_df.empty:
            st.warning("검색된 종목이 없습니다.")
        else:
            opts = [f"{r['종목명']} ({r['코드']}) · {r['현재가']:,}원 ({r['등락률(%)']:+.2f}%)" for _, r in cb_df.iterrows()]
            sel_i = st.selectbox("차트 볼 종목 선택", range(len(opts)), format_func=lambda i: opts[i], key="cb_pick")
            r = cb_df.iloc[sel_i]
            df_c = hist_map.get(str(r["코드"]))
            if df_c is not None:
                m1, m2, m3, m4 = st.columns(4)
                m1.metric("현재가", f"{int(r['현재가']):,}원", f"{r['등락률(%)']:+.2f}%")
                m2.metric("시가총액", f"{r['시총(조)']}조")
                m3.metric("RS 강도", f"{r['RS']}점")
                m4.metric("20일 평균 거래대금", f"{r['20일거래대금(억)']}억")

                fig = build_stock_candle_chart(
                    df_c,
                    title=f"{r['종목명']} ({r['코드']}) 일봉 차트",
                    height=500,
                )
                render_chart(fig, key=f"cb_chart_{r['코드']}")


# -----------------------------------------------------------------------------
# 17. VIEW 4: 차트모양 검색기 (모바일 슬라이더 잠금 버튼 포함)
# -----------------------------------------------------------------------------
elif st.session_state["view"] == "차트모양 검색기":
    st.markdown("#### 🎨 차트모양 검색기")

    sh_top1, sh_top2, sh_top3 = st.columns([1.8, 1.5, 1.0])
    with sh_top1:
        preset = st.selectbox(
            "찾고 싶은 차트 모양 선택",
            [
                "쌍바닥 (W자 반등)",
                "상승 후 눌림목 (N자)",
                "컵 앤 핸들",
                "박스권 횡보 후 돌파",
                "역헤드앤숄더",
                "급락 후 V자 반등",
            ],
            key="shape_preset",
        )
    with sh_top2:
        sh_locked = st.session_state.get("shape_slider_lock", True)
        st.write("")
        if st.button(
            "🔒 기간·거래대금·변동폭 잠금중" if sh_locked else "🔓 기간·거래대금·변동폭 조절 가능",
            use_container_width=True,
            key="btn_shape_slider_lock",
        ):
            st.session_state["shape_slider_lock"] = not sh_locked
            st.rerun()
    with sh_top3:
        sh_mkt = st.selectbox("시장", ["전체", "KOSPI", "KOSDAQ"], key="shape_mkt")

    sc1, sc2, sc3, sc4 = st.columns(4)
    with sc1:
        sh_period = st.slider(
            "기간 (거래일)",
            20, 120, 60, 5,
            disabled=st.session_state.get("shape_slider_lock", True),
            key="shape_period",
        )
    with sc2:
        sh_vw = st.slider(
            "거래대금 무게",
            0.0, 0.8, 0.25, 0.05,
            disabled=st.session_state.get("shape_slider_lock", True),
            key="shape_vol_weight",
        )
    with sc3:
        sh_min_v = st.slider(
            "기간 안 최소 변동폭 (%)",
            0, 60, 10, 5,
            disabled=st.session_state.get("shape_slider_lock", True),
            key="shape_min_volat",
        )
    with sc4:
        sh_min_tv = st.number_input("최소 20일 거래대금 (억)", min_value=0.0, value=50.0, step=10.0, key="shape_min_tv")

    do_hist_search = st.checkbox(
        "과거 전체도 검색 (최근 1개월 · 3개월 · 6개월 · 1년치 승률 및 수익률 분석)",
        value=True,
        key="shape_hist_toggle",
    )

    tpl = generate_shape_template(preset, sh_period)
    tpl_fig = go.Figure()
    tpl_fig.add_trace(go.Scatter(y=tpl, mode="lines", line=dict(color="#e11d48", width=3), name=preset))
    tpl_fig.update_layout(
        title=f"기준 패턴: {preset} ({sh_period}거래일)",
        height=200,
        margin=dict(l=20, r=20, t=38, b=16),
        xaxis=dict(visible=False),
        yaxis=dict(visible=False),
    )
    render_chart(tpl_fig, key="shape_tpl_preview")

    matches = search_similar_shapes(
        hist_map, universe_df, tpl, sh_period, sh_vw, float(sh_min_v), float(sh_min_tv), sh_mkt
    )

    st.markdown(f"##### 📍 오늘({latest_date}) 비슷한 종목 — 상위 **{len(matches)}종목**")
    if not matches:
        st.info("조건에 맞는 유사 차트 종목이 없습니다.")
    else:
        cols_sh = st.columns(2)
        for i, m in enumerate(matches):
            sub_df = m["df"]
            x_lbls = [d.strftime("%Y-%m-%d") for d in sub_df.index]
            p_vals = sub_df["Close"].values.astype(float)
            p_min, p_max = float(np.min(p_vals)), float(np.max(p_vals))
            tpl_scaled = p_min + (tpl - float(np.min(tpl))) / max(1e-6, float(np.max(tpl) - np.min(tpl))) * (p_max - p_min)

            sfig = go.Figure()
            sfig.add_trace(go.Scatter(x=x_lbls, y=p_vals, mode="lines", name="주가", line=dict(color="#111827", width=2.2)))
            sfig.add_trace(go.Scatter(x=x_lbls, y=tpl_scaled, mode="lines", name="패턴", line=dict(color="#e11d48", width=1.5, dash="dot")))
            sfig.update_layout(
                title=f"{i+1}. {m['종목명']} ({m['코드']}) · 유사도 {m['유사도(%)']}% · 변동폭 {m['변동폭(%)']}%",
                height=260,
                margin=dict(l=12, r=12, t=38, b=16),
                legend=dict(orientation="h", yanchor="bottom", y=1.01, xanchor="right", x=1),
            )
            sfig.update_xaxes(type="category", nticks=4)
            with cols_sh[i % 2]:
                render_chart(sfig, key=f"shape_match_{m['코드']}_{i}")

    # 과거 유사 구간 1개월 · 3개월 · 6개월 · 1년 승률 및 수익률 분석
    if do_hist_search:
        st.markdown("---")
        hist_matches, hist_stats = search_historical_similar_shapes(
            hist_map, universe_df, tpl, sh_period, sh_vw, float(sh_min_v), float(sh_min_tv), sh_mkt
        )
        st.markdown(f"##### 📊 과거에 비슷했던 구간 & 이후 승률·수익률 분석 (유사 표본 {hist_stats.get('total_samples', 0)}건)")

        if not hist_matches:
            st.info("과거 구간 중 조건에 맞는 유사 패턴 표본이 부족합니다. 최소 변동폭이나 거래대금 조건을 낮춰보세요.")
        else:
            hk1, hk2, hk3, hk4 = st.columns(4)
            for col, h_key, h_lbl in (
                (hk1, "m1", "+1개월 (20거래일)"),
                (hk2, "m3", "+3개월 (60거래일)"),
                (hk3, "m6", "+6개월 (120거래일)"),
                (hk4, "y1", "+1년 (240거래일)"),
            ):
                st_info = hist_stats.get(h_key, {})
                if st_info.get("count", 0) > 0:
                    col.metric(
                        h_lbl,
                        f"승률 {st_info['win_rate']:.1f}%",
                        delta=f"평균 {st_info['avg']:+.2f}% ({st_info['count']}건)",
                    )
                else:
                    col.metric(h_lbl, "표본 부족", delta="데이터 대기", delta_color="off")

            h_cols = st.columns(2)
            for i, hm in enumerate(hist_matches):
                pat_df = hm["pat_df"]
                fwd_df = hm["fwd_df"]
                x_pat = [d.strftime("%Y-%m-%d") for d in pat_df.index]
                y_pat = pat_df["Close"].values.astype(float)
                x_fwd = [d.strftime("%Y-%m-%d") for d in fwd_df.index]
                y_fwd = fwd_df["Close"].values.astype(float)

                is_up_fwd = (y_fwd[-1] >= y_fwd[0]) if len(y_fwd) >= 2 else True
                fwd_color = "#e11d48" if is_up_fwd else "#2563eb"

                r6_txt = f"6개월 {hm['ret_6m']:+.1f}%" if hm["ret_6m"] is not None else (
                    f"3개월 {hm['ret_3m']:+.1f}%" if hm["ret_3m"] is not None else f"1개월 {hm['ret_1m']:+.1f}%"
                )
                r1y_txt = f" · 1년 {hm['ret_1y']:+.1f}%" if hm["ret_1y"] is not None else ""

                hfig = go.Figure()
                hfig.add_trace(go.Scatter(x=x_pat, y=y_pat, mode="lines", name="유사 구간", line=dict(color="#111827", width=2.2)))
                if len(x_fwd) >= 2:
                    hfig.add_trace(go.Scatter(x=x_fwd, y=y_fwd, mode="lines", name="이후 흐름", line=dict(color=fwd_color, width=2.2)))
                hfig.add_vline(x=hm["기준일"], line_dash="dot", line_color="#94a3b8")
                hfig.update_layout(
                    title=f"{i+1}. {hm['종목명']} ({hm['기준일']}) · 유사도 {hm['유사도(%)']}% | {r6_txt}{r1y_txt}",
                    height=265,
                    margin=dict(l=12, r=12, t=40, b=16),
                    legend=dict(orientation="h", yanchor="bottom", y=1.01, xanchor="right", x=1),
                )
                hfig.update_xaxes(type="category", nticks=5)
                with h_cols[i % 2]:
                    render_chart(hfig, key=f"shape_hist_{hm['코드']}_{i}")


# -----------------------------------------------------------------------------
# 18. VIEW 5: 엑셀 내보내기 (비로그인 시 매수2국면 컬럼 자동 숨김)
# -----------------------------------------------------------------------------
elif st.session_state["view"] == "엑셀 내보내기":
    st.markdown("#### 📥 분석 데이터 엑셀(.xlsx) 내보내기")
    if universe_df.empty:
        st.info("내보낼 데이터가 없습니다.")
    else:
        exp_df = universe_df.copy()
        if not st.session_state.get("is_unlocked", False):
            secret_cols = ["매수2국면충족", "매수2국면점수", "매수2국면유형", "매수발생일", "매수가격", "주봉2국면"]
            exp_df = exp_df.drop(columns=[c for c in secret_cols if c in exp_df.columns])

        buf = io.BytesIO()
        try:
            with pd.ExcelWriter(buf, engine="openpyxl") as writer:
                exp_df.to_excel(writer, index=False, sheet_name="KRX_400")
            st.download_button(
                "📥 엑셀 파일(.xlsx) 다운로드",
                data=buf.getvalue(),
                file_name=f"barcode_krx400_{latest_date}.xlsx",
                mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                type="primary",
            )
        except Exception as exc:
            st.error(f"엑셀 생성 오류: {exc}")

        st.dataframe(exp_df, use_container_width=True, hide_index=True)


# -----------------------------------------------------------------------------
# 19. VIEW 6: 연구 (관리자 로그인 후 모의 매매일지 · 백테스트 · 키움 API · 메모)
# -----------------------------------------------------------------------------
elif st.session_state["view"] == "연구":
    if not st.session_state.get("is_unlocked", False):
        st.markdown("#### 🔒 연구 (관리자 전용)")
        st.info("우측 상단 **`🔒`** 버튼 또는 아래 입력창에서 관리자 로그인 번호를 입력하시면 모의 매매일지, 백테스트, 연구 노트 및 키움증권 API 설정을 이용하실 수 있습니다.")
        admin_pw = get_admin_password()
        if not admin_pw:
            st.error("관리자 비밀번호가 설정되어 있지 않습니다. Streamlit Cloud의 Settings → Secrets에 `ADMIN_PASSWORD`를 등록해 주세요.")
        else:
            c_pw1, _ = st.columns([1.4, 2.6])
            with c_pw1:
                with st.form("research_admin_login_form", clear_on_submit=True):
                    pw_try = st.text_input("관리자 로그인 번호", type="password", placeholder="비밀번호를 입력하세요")
                    if st.form_submit_button("🔓 관리자 로그인", type="primary", use_container_width=True):
                        if pw_try == admin_pw:
                            st.session_state["is_unlocked"] = True
                            st.rerun()
                        else:
                            st.error("비밀번호가 일치하지 않습니다.")
    else:
        top_r1, top_r2 = st.columns([3.8, 1.2])
        with top_r1:
            st.markdown("#### 🔬 연구실 (모의 매매일지 · 백테스트 · 키움 API · 복기 메모)")
        with top_r2:
            if st.button("🔒 관리자 로그아웃", use_container_width=True):
                st.session_state["is_unlocked"] = False
                st.rerun()

        tab_sim, tab_bt, tab_kw, tab_memo = st.tabs([
            "📒 매수2국면 모의 매매일지",
            "📊 매수2국면 백테스트 (2026)",
            "🏦 키움증권 API 설정",
            "📝 연구 메모 & 캐시",
        ])

        # --- TAB 1: 매수2국면 모의 매매일지 ---
        with tab_sim:
            st.caption(
                f"매매 규칙: **종목당 {SIM_CAPITAL_PER_STOCK:,}원 매수** · **손절 {SIM_STOP_LOSS_PCT:.0f}% / 익절 +{SIM_TAKE_PROFIT_PCT:.0f}% 자동 청산** · "
                f"**최대 {SIM_MAX_STOCKS}종목** · 매수 대상 필터: **시총 5,000억 이상 & 하루 거래대금 {int(SIM_MIN_TRADE_VAL_EOK)}억 이상**"
            )

            sim_entries = st.session_state.get("sim_journal", [])
            sim_df, sim_stat = evaluate_sim_journal(sim_entries, hist_map, universe_df)
            candidates_df = get_buy2_sim_candidates(universe_df)

            km1, km2, km3, km4 = st.columns(4)
            km1.metric(
                "전체 누적 수익률",
                f"{sim_stat['total_return_pct']:+.2f}%",
                delta=f"실현 {sim_stat['realized_pnl']:+,}원",
            )
            km2.metric(
                "전체 누적 수익금",
                f"{sim_stat['total_pnl']:+,}원",
                delta=f"평가 {sim_stat['unrealized_pnl']:+,}원",
            )
            km3.metric(
                "편입 종목 수",
                f"{sim_stat['count']} / {SIM_MAX_STOCKS}종목",
                delta=f"익절 {sim_stat['tp_cnt']} · 손절 {sim_stat['sl_cnt']} · 보유 {sim_stat['hold_cnt']}",
                delta_color="off",
            )
            km4.metric(
                "총 투자 원금",
                f"{sim_stat['total_invested']:,}원",
                delta=f"후보 {len(candidates_df)}종목 대기",
                delta_color="off",
            )

            ac1, ac2, ac3 = st.columns([2.0, 1.0, 1.2])
            with ac1:
                if st.button(
                    f"✨ 매수2국면 조건 충족 종목 자동 추가 (최대 {SIM_MAX_STOCKS}종목)",
                    type="primary",
                    use_container_width=True,
                ):
                    if candidates_df.empty:
                        st.warning(f"현재 시총 5천억 이상 & 거래대금 {int(SIM_MIN_TRADE_VAL_EOK)}억 이상인 매수2국면 후보 종목이 없습니다.")
                    else:
                        existing_keys = {(str(e["code"]), str(e["buy_date"])) for e in sim_entries}
                        added_cnt = 0
                        for _, cr in candidates_df.iterrows():
                            if len(sim_entries) >= SIM_MAX_STOCKS:
                                break
                            c_code = str(cr["코드"])
                            c_date = str(cr["매수발생일"])
                            c_price = int(cr["매수가격"])
                            if (c_code, c_date) in existing_keys or c_price <= 0:
                                continue
                            sim_entries.append({
                                "code": c_code,
                                "name": str(cr["종목명"]),
                                "buy_date": c_date,
                                "buy_price": c_price,
                                "capital": SIM_CAPITAL_PER_STOCK,
                                "marcap_tril": float(cr["시총(조)"]),
                                "trade_val_eok": float(cr["20일거래대금(억)"]),
                            })
                            existing_keys.add((c_code, c_date))
                            added_cnt += 1
                        st.session_state["sim_journal"] = sim_entries
                        save_sim_journal_file(sim_entries)
                        if added_cnt > 0:
                            st.success(f"{added_cnt}개 종목을 모의 매매일지에 추가했습니다.")
                            st.rerun()
                        else:
                            st.info("추가할 신규 종목이 없거나 이미 최대 30종목이 등록되어 있습니다.")
            with ac2:
                if st.button("🗑️ 일지 전체 비우기", use_container_width=True):
                    st.session_state["sim_journal"] = []
                    save_sim_journal_file([])
                    st.rerun()
            with ac3:
                backup_bytes = json.dumps(sim_entries, ensure_ascii=False, indent=2).encode("utf-8")
                st.download_button(
                    "📥 일지 JSON 백업",
                    data=backup_bytes,
                    file_name=f"buy2_sim_journal_{latest_date}.json",
                    mime="application/json",
                    use_container_width=True,
                )

            add_col, del_col = st.columns([1.45, 1.0])
            with add_col:
                with st.expander(f"➕ 종목 개별 추가 (시총 5천억↑ · 거래대금 {int(SIM_MIN_TRADE_VAL_EOK)}억↑)", expanded=False):
                    if len(sim_entries) >= SIM_MAX_STOCKS:
                        st.warning(f"최대 {SIM_MAX_STOCKS}종목까지 등록할 수 있습니다. 기존 종목을 삭제한 뒤 추가해 주세요.")
                    else:
                        pool_mode = st.radio(
                            "후보 범위",
                            ["매수2국면 조건 충족 종목", f"전체 필터 통과 종목 (시총 5천억↑·거래대금 {int(SIM_MIN_TRADE_VAL_EOK)}억↑)"],
                            horizontal=True,
                            key="sim_pool_mode",
                        )
                        if pool_mode == "매수2국면 조건 충족 종목":
                            pool_df = candidates_df
                        else:
                            pool_df = universe_df[
                                (universe_df["시총(조)"] >= SIM_MIN_MARCAP_TRIL)
                                & (universe_df["20일거래대금(억)"] >= SIM_MIN_TRADE_VAL_EOK)
                            ].sort_values(by="RS", ascending=False)

                        if pool_df.empty:
                            st.info("조건을 충족하는 후보 종목이 없습니다.")
                        else:
                            opt_labels = [
                                f"{r['종목명']} ({r['코드']}) | 시총 {r['시총(조)']}조 | 거래대금 {r['20일거래대금(억)']}억"
                                for _, r in pool_df.iterrows()
                            ]
                            pick_idx = st.selectbox(
                                "추가할 종목 선택",
                                range(len(opt_labels)),
                                format_func=lambda i: opt_labels[i],
                                key="sim_add_pick",
                            )
                            picked = pool_df.iloc[pick_idx]
                            def_date = str(picked.get("매수발생일", "-"))
                            if def_date == "-":
                                def_date = latest_date
                            def_price = int(picked.get("매수가격", 0) or 0)
                            if def_price <= 0:
                                def_price = int(picked.get("현재가", 0) or 0)

                            in_c1, in_c2 = st.columns(2)
                            with in_c1:
                                add_date = st.text_input("매수일자 (YYYY-MM-DD)", value=def_date, key="sim_add_date")
                            with in_c2:
                                add_price = st.number_input("매수가격 (원)", min_value=100, value=max(100, def_price), step=100, key="sim_add_price")

                            if st.button("➕ 매매일지에 종목 추가", type="primary", use_container_width=True, key="btn_sim_add_one"):
                                sim_entries.append({
                                    "code": str(picked["코드"]),
                                    "name": str(picked["종목명"]),
                                    "buy_date": add_date.strip(),
                                    "buy_price": int(add_price),
                                    "capital": SIM_CAPITAL_PER_STOCK,
                                    "marcap_tril": float(picked["시총(조)"]),
                                    "trade_val_eok": float(picked["20일거래대금(억)"]),
                                })
                                st.session_state["sim_journal"] = sim_entries[:SIM_MAX_STOCKS]
                                save_sim_journal_file(st.session_state["sim_journal"])
                                st.success(f"{picked['종목명']} 종목을 모의 매매일지에 추가했습니다.")
                                st.rerun()

            with del_col:
                with st.expander("➖ 종목 삭제 / JSON 복원", expanded=False):
                    if sim_entries:
                        del_labels = [
                            f"#{i + 1} {e['name']} ({e['code']}) · {e['buy_date']} ({int(e['buy_price']):,}원)"
                            for i, e in enumerate(sim_entries)
                        ]
                        del_indices = st.multiselect(
                            "삭제할 종목 선택",
                            range(len(del_labels)),
                            format_func=lambda i: del_labels[i],
                            key="sim_del_pick",
                        )
                        if st.button("➖ 선택한 종목 삭제", use_container_width=True, key="btn_sim_del"):
                            if del_indices:
                                new_entries = [e for i, e in enumerate(sim_entries) if i not in set(del_indices)]
                                st.session_state["sim_journal"] = new_entries
                                save_sim_journal_file(new_entries)
                                st.success(f"{len(del_indices)}개 종목을 삭제했습니다.")
                                st.rerun()
                            else:
                                st.info("삭제할 종목을 먼저 선택해 주세요.")
                    else:
                        st.caption("삭제할 등록 종목이 없습니다.")

                    up_json = st.file_uploader("백업한 JSON 파일 불러오기", type=["json"], key="sim_json_upload")
                    if up_json is not None:
                        try:
                            loaded = json.loads(up_json.read().decode("utf-8"))
                            if isinstance(loaded, list):
                                st.session_state["sim_journal"] = loaded[:SIM_MAX_STOCKS]
                                save_sim_journal_file(st.session_state["sim_journal"])
                                st.success(f"백업 일지 {len(st.session_state['sim_journal'])}종목을 복원했습니다.")
                                st.rerun()
                        except Exception as exc:
                            st.error(f"JSON 복원 실패: {exc}")

            if sim_df.empty:
                st.info(
                    "아직 모의 매매일지에 등록된 종목이 없습니다. 위의 **`✨ 매수2국면 조건 충족 종목 자동 추가`** 버튼을 누르거나 개별 종목을 추가해 보세요."
                )
            else:
                st.dataframe(sim_df, use_container_width=True, hide_index=True)

            with st.expander(f"📋 현재 매수2국면 모의매수 후보 목록 ({len(candidates_df)}종목 · 시총 5천억↑ & 거래대금 {int(SIM_MIN_TRADE_VAL_EOK)}억↑)", expanded=False):
                if candidates_df.empty:
                    st.caption("현재 필터 조건을 충족하는 종목이 없습니다.")
                else:
                    cand_cols = [
                        c for c in [
                            "코드", "종목명", "시장", "시총(조)", "20일거래대금(억)",
                            "매칭률(%)", "매수2국면유형", "매수발생일", "매수가격", "현재가", "RS",
                        ]
                        if c in candidates_df.columns
                    ]
                    st.dataframe(candidates_df[cand_cols], use_container_width=True, hide_index=True)

        # --- TAB 2: 매수2국면 백테스트 (2026-01-02 ~ 2026-12-24) ---
        with tab_bt:
            st.markdown("##### 📊 매수2국면 기간별 백테스트 (실제 400종목 일봉 기준)")
            bt_c1, bt_c2, bt_c3, bt_c4 = st.columns(4)
            with bt_c1:
                bt_start = st.date_input("시작일", value=date(2026, 1, 2), key="bt_start_dt")
            with bt_c2:
                bt_end = st.date_input("종료일", value=date(2026, 12, 24), key="bt_end_dt")
            with bt_c3:
                bt_max_pos = st.selectbox(
                    "최대 동시 보유 종목 수",
                    [30, 20, 10, 0],
                    index=0,
                    format_func=lambda x: "제한 없음 (전체 신호)" if x == 0 else f"최대 {x}종목",
                    key="bt_max_pos",
                )
            with bt_c4:
                bt_req_2060 = st.checkbox("20일선 > 60일선 정배열 필수", value=True, key="bt_req_2060")

            bt_p1, bt_p2, bt_p3 = st.columns(3)
            with bt_p1:
                bt_cap_man = st.number_input("종목당 매수금액 (만원)", min_value=50, value=300, step=50, key="bt_cap_man")
            with bt_p2:
                bt_sl = st.number_input("손절 기준 (%)", min_value=-30.0, max_value=-1.0, value=-8.0, step=1.0, key="bt_sl")
            with bt_p3:
                bt_tp = st.number_input("익절 기준 (%)", min_value=5.0, max_value=100.0, value=24.0, step=2.0, key="bt_tp")

            bt_trades_df, bt_eq_df, bt_stat = run_buy2_backtest(
                hist_map=hist_map,
                universe_df=universe_df,
                start_date_str=bt_start.strftime("%Y-%m-%d"),
                end_date_str=bt_end.strftime("%Y-%m-%d"),
                capital_per_stock=int(bt_cap_man * 10_000),
                stop_loss_pct=float(bt_sl),
                take_profit_pct=float(bt_tp),
                min_marcap_tril=SIM_MIN_MARCAP_TRIL,
                min_trade_val_eok=SIM_MIN_TRADE_VAL_EOK,
                max_concurrent=int(bt_max_pos),
                require_2060=bool(bt_req_2060),
            )

            st.caption(
                f"백테스트 조건: **{bt_start.strftime('%Y-%m-%d')} ~ {bt_end.strftime('%Y-%m-%d')}** · "
                f"시총 5,000억↑ & 거래대금 {int(SIM_MIN_TRADE_VAL_EOK)}억↑ · "
                f"종목당 {int(bt_cap_man):,}만 원 · 손절 {bt_sl:.0f}% / 익절 +{bt_tp:.0f}%"
            )

            if bt_trades_df.empty:
                st.info("지정한 기간과 조건에서 발생한 매수2국면 매매 신호가 없습니다.")
            else:
                # 요청 이미지 스타일의 백테스트 요약 카드
                cum_ret = bt_stat["cum_return_pct"]
                cum_cls = "bt-pos" if cum_ret >= 0 else "bt-neg"
                win_disp = bt_stat["win_rate_closed"] if bt_stat["closed_trades"] > 0 else bt_stat["win_rate_all"]
                cagr_v = bt_stat["cagr_pct"]
                payoff_txt = f"{bt_stat['payoff_ratio']:.2f}배" if bt_stat["payoff_ratio"] > 0 else "-"

                bt_card_html = (
                    f'<div class="bt-card">'
                    f'<div class="bt-head">'
                    f'<div class="bt-title"><span class="bt-icon"></span><span>백테스트</span></div>'
                    f'<div class="bt-period">{bt_stat["period_label"]}</div>'
                    f'</div>'
                    f'<div class="bt-grid">'
                    f'<div><div class="bt-lbl">누적 수익률</div><div class="bt-val-lg {cum_cls}">{cum_ret:+.1f}%</div></div>'
                    f'<div><div class="bt-lbl">최대 낙폭(MDD)</div><div class="bt-val-lg bt-neg">{bt_stat["mdd_pct"]:.1f}%</div></div>'
                    f'<div><div class="bt-lbl">승률</div><div class="bt-val-lg bt-neu">{win_disp:.1f}%</div></div>'
                    f'</div>'
                    f'<hr class="bt-divider" />'
                    f'<div class="bt-grid">'
                    f'<div><div class="bt-lbl">연평균(CAGR)</div><div class="bt-val-md">{cagr_v:+.1f}%</div></div>'
                    f'<div><div class="bt-lbl">거래 수</div><div class="bt-val-md">{bt_stat["total_trades"]:,}건</div></div>'
                    f'<div><div class="bt-lbl">평균 이익÷평균 손실</div><div class="bt-val-md">{payoff_txt}</div></div>'
                    f'</div>'
                    f'</div>'
                )
                st.markdown(bt_card_html, unsafe_allow_html=True)

                # 총 수익금 · 실현/평가 손익 보조 요약
                bm1, bm2, bm3 = st.columns(3)
                bm1.metric(
                    "총 누적 수익금",
                    f"{bt_stat['total_pnl']:+,}원",
                    delta=f"기준 자본 {bt_stat['base_capital']:,}원",
                    delta_color="off",
                )
                bm2.metric(
                    "실현 / 평가 수익금",
                    f"실현 {bt_stat['realized_pnl']:+,}원",
                    delta=f"기간말 평가 {bt_stat['unrealized_pnl']:+,}원",
                    delta_color="off",
                )
                bm3.metric(
                    "청산 현황",
                    f"익절 {bt_stat['tp_cnt']} · 손절 {bt_stat['sl_cnt']}",
                    delta=f"기간말 보유 {bt_stat['hold_cnt']}건 (최대 동시 {bt_stat['max_concurrent_used']}종목)",
                    delta_color="off",
                )

                # 누적 수익금 추이 차트
                if not bt_eq_df.empty:
                    eq_fig = go.Figure()
                    eq_fig.add_trace(
                        go.Scatter(
                            x=bt_eq_df["일자"],
                            y=bt_eq_df["누적수익금(원)"],
                            mode="lines",
                            name="총 누적수익금(실현+평가)",
                            line=dict(color="#e11d48", width=2.2),
                            fill="tozeroy",
                            fillcolor="rgba(225, 29, 72, 0.08)",
                        )
                    )
                    eq_fig.add_trace(
                        go.Scatter(
                            x=bt_eq_df["일자"],
                            y=bt_eq_df["실현수익금(원)"],
                            mode="lines",
                            name="실현수익금",
                            line=dict(color="#2563eb", width=1.6, dash="dot"),
                        )
                    )
                    eq_fig.add_hline(y=0, line_dash="dash", line_color="#94a3b8")
                    eq_fig.update_layout(
                        title=f"매수2국면 백테스트 누적 수익금 추이 ({bt_start} ~ {bt_end})",
                        yaxis_title="수익금 (원)",
                        height=320,
                        margin=dict(l=16, r=16, t=42, b=16),
                        legend=dict(orientation="h", yanchor="bottom", y=1.01, xanchor="right", x=1),
                        hovermode="x unified",
                    )
                    eq_fig.update_xaxes(type="category", nticks=8)
                    render_chart(eq_fig, key="bt_equity_curve_chart")

                # 전체 매매 종목 표 및 엑셀 다운로드
                bt_head1, bt_head2 = st.columns([3.0, 1.2])
                with bt_head1:
                    st.markdown(f"##### 📋 전체 백테스트 매매 종목 ({len(bt_trades_df)}건)")
                with bt_head2:
                    bt_buf = io.BytesIO()
                    try:
                        with pd.ExcelWriter(bt_buf, engine="openpyxl") as writer:
                            bt_trades_df.to_excel(writer, index=False, sheet_name="Buy2_Backtest")
                        st.download_button(
                            "📥 백테스트 엑셀 다운로드",
                            data=bt_buf.getvalue(),
                            file_name=f"buy2_backtest_{bt_start}_{bt_end}.xlsx",
                            mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                            use_container_width=True,
                        )
                    except Exception:
                        pass

                st.dataframe(bt_trades_df, use_container_width=True, hide_index=True)

        # --- TAB 3: 키움증권 공식 REST API 설정 ---
        with tab_kw:
            st.markdown("##### 🏦 키움증권 공식 REST API (`openapi.kiwoom.com`) 연결 설정")
            st.caption(
                "키움증권 REST API 포털에서 발급받은 **AppKey / SecretKey**를 연결하면 공식 API(`ka10001` 현재가, `ka10081` 일봉 차트)로 종목 데이터를 조회할 수 있습니다."
            )

            cur_app, cur_sec, cur_env = get_kiwoom_config()
            k1, k2, k3 = st.columns([1.2, 1.9, 1.9])
            with k1:
                env_choice = st.radio(
                    "서버 환경",
                    ["mock", "real"],
                    index=0 if cur_env == "mock" else 1,
                    format_func=lambda x: "모의투자 (mockapi)" if x == "mock" else "실전투자 (api)",
                    horizontal=True,
                )
            with k2:
                in_appkey = st.text_input("AppKey", value=cur_app, type="password", placeholder="키움 REST AppKey 입력")
            with k3:
                in_secretkey = st.text_input("SecretKey", value=cur_sec, type="password", placeholder="키움 REST SecretKey 입력")

            kb1, kb2, kb3 = st.columns([1.4, 1.5, 1.6])
            with kb1:
                use_kw_chk = st.checkbox(
                    "키움 API를 일봉 조회 1순위로 사용",
                    value=st.session_state.get("kw_use_api", False),
                    help="체크 시 종목 일봉(ka10081)을 키움 공식 API로 우선 조회하고, 오류 시 기본 수집으로 자동 대체합니다.",
                )
            with kb2:
                if st.button("💾 설정 저장 및 적용", type="primary", use_container_width=True):
                    st.session_state["kw_env"] = env_choice
                    st.session_state["kw_appkey"] = in_appkey.strip()
                    st.session_state["kw_secretkey"] = in_secretkey.strip()
                    st.session_state["kw_use_api"] = use_kw_chk
                    kiwoom_issue_token.clear()
                    st.cache_data.clear()
                    st.success("키움 API 설정이 저장되었습니다. 데이터를 다시 불러옵니다.")
                    st.rerun()
            with kb3:
                if st.button("🔌 연결 테스트 (토큰 & 삼성전자 조회)", use_container_width=True):
                    test_token, test_err = kiwoom_issue_token(in_appkey.strip(), in_secretkey.strip(), env_choice)
                    if not test_token:
                        st.error(test_err)
                    else:
                        info, info_err = kiwoom_fetch_stock_info("005930", test_token, env_choice)
                        if info:
                            stk_nm = info.get("stk_nm", "삼성전자")
                            cur_prc = int(_clean_kiwoom_num(info.get("cur_prc")))
                            flu_rt = info.get("flu_rt", "0")
                            st.success(f"키움 공식 REST API 연결 성공! [{stk_nm}] 현재가: {cur_prc:,}원 ({flu_rt}%)")
                        else:
                            st.warning(f"토큰 발급은 성공했으나 현재가 조회 실패: {info_err}")

            if kw_token:
                st.success(f"✅ 키움 공식 REST API 토큰 활성화됨 ({'실전투자' if kw_env == 'real' else '모의투자'} 서버)")
            elif kw_token_err:
                st.warning(f"⚠️ 키움 API 연결 대기 중: {kw_token_err}")

            with st.expander("📖 키움증권 공식 REST API 발급 및 Streamlit Secrets 영구 저장 방법"):
                server_ip = get_server_outbound_ip()
                st.markdown(
                    f"1. **[키움증권 REST API 포털(openapi.kiwoom.com)](https://openapi.kiwoom.com)** 로그인 → **모의투자 또는 실전투자 신청** → **AppKey / SecretKey 발급**\n"
                    f"2. **IP 등록 안내**: 키움 REST API는 접속 IP 등록이 필요합니다. 현재 이 사이트 서버의 외부 IP는 **`{server_ip}`** 입니다.\n"
                    f"3. **Streamlit Secrets 영구 저장**: 우측 하단 **`Manage app`** → **`⋮`** → **`Settings`** → **`Secrets`**에 아래 내용을 입력하고 저장하세요.\n\n"
                    f"```toml\n"
                    f"ADMIN_PASSWORD = \"원하는_관리자_비밀번호\"\n"
                    f"KIWOOM_ENV = \"mock\"\n"
                    f"KIWOOM_APP_KEY = \"발급받은_앱키\"\n"
                    f"KIWOOM_SECRET_KEY = \"발급받은_시크릿키\"\n"
                    f"```"
                )

        # --- TAB 4: 연구 메모 & 캐시 관리 ---
        with tab_memo:
            st.markdown("##### 🔗 상단 블로그 바로가기 주소 설정")
            b_col1, b_col2 = st.columns([3.0, 1.0])
            with b_col1:
                blog_in = st.text_input("블로그 URL", value=get_blog_url(), placeholder="https://blog.naver.com/내아이디", label_visibility="collapsed")
            with b_col2:
                if st.button("💾 블로그 주소 적용", use_container_width=True):
                    st.session_state["custom_blog_url"] = blog_in.strip()
                    st.success("블로그 주소가 적용되었습니다. (영구 저장은 Secrets에 BLOG_URL 등록)")
                    st.rerun()

            st.markdown("##### 📝 나만의 시장 복기 & 매매 원칙 메모")
            memo_val = st.text_area("메모 내용", value=st.session_state["research_memo"], height=160, label_visibility="collapsed")
            st.session_state["research_memo"] = memo_val

            st.markdown("##### ⚡ KRX 데이터 캐시 즉시 새로고침")
            if st.button("🔄 서버 캐시 비우고 최신 KRX 데이터 다시 받기"):
                st.cache_data.clear()
                st.success("캐시를 초기화했습니다. 최신 KRX 데이터를 다시 불러옵니다.")
                st.rerun()
