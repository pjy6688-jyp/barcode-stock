"""
=============================================================================
바코드 지그미니!! (KRX 시장분석 & 스크리너)
- 첫 화면 전체 비밀번호 잠금 + 키움증권 공식 REST API(openapi.kiwoom.com) 연동
- 매일 정시 갱신(KST): 09:10, 12:00, 15:00, 15:30, 18:00, 20:05 (종목·지수·선물 동시 반영)

[GitHub에 함께 올릴 requirements.txt 내용]
streamlit>=1.35.0
finance-datareader>=0.9.90
pandas>=2.0.0
numpy>=1.24.0
plotly>=5.20.0
openpyxl>=3.1.0
=============================================================================
"""

import io
import json
import re
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import numpy as np
import pandas as pd
import plotly.graph_objects as go
from plotly.subplots import make_subplots
import streamlit as st
import streamlit.components.v1 as components

# -----------------------------------------------------------------------------
# 1. 기본 페이지 설정 & 스타일 (모바일 스크롤/차트 보호 포함)
# -----------------------------------------------------------------------------
st.set_page_config(
    page_title="바코드 지그미니!! | KRX 시장분석 & 스크리너",
    page_icon="📊",
    layout="wide",
    initial_sidebar_state="collapsed",
)

BLOG_URL = "https://blog.naver.com/pjy6688"
BLOG_LABEL = "blog.naver.com/pjy6688"
KST = timezone(timedelta(hours=9))

st.markdown(
    """
    <style>
      .block-container { padding-top: 1.4rem; padding-bottom: 2.5rem; max-width: 1320px; }
      .main-title {
        font-size: 1.55rem; font-weight: 800; color: #191f28; letter-spacing: -0.4px;
        margin-bottom: 0.7rem; display: flex; flex-wrap: wrap; align-items: baseline; gap: 10px;
      }
      .blog-link {
        font-size: 0.85rem; font-weight: 600; color: #2563eb !important; text-decoration: none;
        background: #eff6ff; padding: 3px 9px; border-radius: 99px;
      }
      .blog-link:hover { background: #dbeafe; text-decoration: underline; }
      .sub-meta { font-size: 0.82rem; font-weight: 500; color: #6b7280; }
      .market-card {
        background: #ffffff; border: 1px solid #e5e8eb; border-radius: 16px;
        padding: 18px 20px; margin-bottom: 14px; box-shadow: 0 2px 8px rgba(15, 23, 42, 0.03);
      }
      .idx-label { font-size: 1.02rem; font-weight: 800; color: #191f28; }
      .idx-price { font-size: 1.75rem; font-weight: 800; color: #191f28; margin-right: 8px; }
      .idx-up { font-size: 1.02rem; font-weight: 700; color: #e11d48; }
      .idx-down { font-size: 1.02rem; font-weight: 700; color: #2563eb; }
      .ma-desc { font-size: 0.84rem; color: #4e5968; margin-top: 6px; }
      .dist-pill {
        display: inline-block; margin-top: 8px; padding: 4px 10px; border-radius: 99px;
        background: #f8fafc; border: 1px solid #e5e8eb; font-size: 0.8rem; color: #4e5968; font-weight: 600;
      }
      .regime-badge {
        display: inline-block; padding: 3px 10px; border-radius: 99px; color: #ffffff;
        font-size: 0.78rem; font-weight: 700;
      }
      .regime-legend {
        display: flex; flex-wrap: wrap; align-items: center; gap: 6px;
        margin: 8px 0 8px 0; font-size: 0.82rem; color: #4e5968;
      }
      .legend-chip {
        padding: 2px 9px; border-radius: 99px; color: #ffffff; font-size: 0.76rem; font-weight: 700;
      }
      /* 모바일 차트 및 슬라이더 세로 스크롤 허용 & 길게 누르기 시각 피드백 */
      .js-plotly-plot, .js-plotly-plot * {
        touch-action: pan-y manipulation !important;
      }
      [data-testid="stSlider"], [data-testid="stSlider"] *,
      [data-baseweb="slider"], [data-baseweb="slider"] * {
        touch-action: pan-y !important;
      }
      [data-testid="stSlider"].lp-slider-active,
      [data-testid="stSlider"].lp-slider-active * {
        touch-action: none !important;
      }
      [data-testid="stSlider"].lp-slider-active {
        outline: 2px solid #e11d48;
        border-radius: 8px;
        padding: 2px 4px;
        background: rgba(225, 29, 72, 0.05);
      }
    </style>
    """,
    unsafe_allow_html=True,
)

try:
    import FinanceDataReader as fdr
except ImportError:
    st.error("`finance-datareader` 패키지가 설치되어 있지 않습니다. requirements.txt를 확인해 주세요.")
    st.stop()

# -----------------------------------------------------------------------------
# 2. 상수, 갱신 슬롯 & 비밀번호 관리
# -----------------------------------------------------------------------------
REGIME_ORDER = ["강한 상승", "상승 속 눌림", "조정", "반등 시도", "추세 이탈", "하락"]
REGIME_COLORS = {
    "강한 상승": "#059669",
    "상승 속 눌림": "#10b981",
    "조정": "#f59e0b",
    "반등 시도": "#3b82f6",
    "추세 이탈": "#f97316",
    "하락": "#dc2626",
}

FALLBACK_UNIVERSE = [
    ("005930", "삼성전자", "KOSPI", "반도체", 420.0),
    ("000660", "SK하이닉스", "KOSPI", "반도체", 160.0),
    ("373220", "LG에너지솔루션", "KOSPI", "2차전지", 85.0),
    ("207940", "삼성바이오로직스", "KOSPI", "바이오", 72.0),
    ("005380", "현대차", "KOSPI", "자동차", 52.0),
    ("068270", "셀트리온", "KOSPI", "바이오", 44.0),
    ("000270", "기아", "KOSPI", "자동차", 41.0),
    ("105560", "KB금융", "KOSPI", "금융", 36.0),
    ("035420", "NAVER", "KOSPI", "플랫폼", 33.0),
    ("012450", "한화에어로스페이스", "KOSPI", "방산", 32.0),
    ("055550", "신한지주", "KOSPI", "금융", 28.0),
    ("005490", "POSCO홀딩스", "KOSPI", "철강", 27.0),
    ("028260", "삼성물산", "KOSPI", "건설/상사", 25.0),
    ("035720", "카카오", "KOSPI", "플랫폼", 20.0),
    ("329180", "HD현대중공업", "KOSPI", "조선", 24.0),
    ("267260", "HD현대일렉트릭", "KOSPI", "전력기기", 15.0),
    ("064350", "현대로템", "KOSPI", "방산", 10.0),
    ("259960", "크래프톤", "KOSPI", "게임", 15.0),
    ("003230", "삼양식품", "KOSPI", "음식료", 7.0),
    ("298040", "효성중공업", "KOSPI", "전력기기", 5.5),
    ("000100", "유한양행", "KOSPI", "제약", 9.0),
    ("034020", "두산에너빌리티", "KOSPI", "원전/기계", 14.0),
    ("042660", "한화오션", "KOSPI", "조선", 13.0),
    ("010120", "LS ELECTRIC", "KOSPI", "전력기기", 6.5),
    ("079550", "LIG넥스원", "KOSPI", "방산", 6.0),
    ("042700", "한미반도체", "KOSPI", "반도체장비", 10.5),
    ("007660", "이수페타시스", "KOSPI", "기판/AI", 3.5),
    ("196170", "알테오젠", "KOSDAQ", "바이오", 20.0),
    ("247540", "에코프로비엠", "KOSDAQ", "2차전지", 16.0),
    ("086520", "에코프로", "KOSDAQ", "2차전지", 11.0),
    ("028300", "HLB", "KOSDAQ", "바이오", 9.5),
    ("277810", "레인보우로보틱스", "KOSDAQ", "로봇", 6.0),
    ("141080", "리가켐바이오", "KOSDAQ", "바이오", 4.8),
    ("000250", "삼천당제약", "KOSDAQ", "바이오", 4.5),
    ("214150", "클래시스", "KOSDAQ", "미용의료", 3.8),
    ("145020", "휴젤", "KOSDAQ", "바이오", 3.6),
    ("058470", "리노공업", "KOSDAQ", "반도체", 3.5),
    ("087010", "펩트론", "KOSDAQ", "바이오", 3.2),
    ("403870", "HPSP", "KOSDAQ", "반도체장비", 2.9),
    ("257720", "실리콘투", "KOSDAQ", "화장품", 2.5),
]

SCHEDULED_UPDATE_TIMES = [
    (9, 10),
    (12, 0),
    (15, 0),
    (15, 30),
    (18, 0),
    (20, 5),
]


def get_refresh_slots() -> tuple[str, str]:
    """한국시간(KST) 기준 지정 시각(09:10, 12:00, 15:00, 15:30, 18:00, 20:05)에만 갱신되는 슬롯 키를 생성합니다."""
    now_kst = datetime.now(KST)
    cur_mins = now_kst.hour * 60 + now_kst.minute

    active_label = None
    for h, m in SCHEDULED_UPDATE_TIMES:
        if cur_mins >= (h * 60 + m):
            active_label = f"{h:02d}:{m:02d}"

    if active_label is None:
        # 오전 9시 10분 이전에는 전일 마지막 갱신(20:05) 슬롯 유지
        prev_day = (now_kst - timedelta(days=1)).strftime("%Y-%m-%d")
        slot_key = f"{prev_day}_20:05"
    else:
        today_str = now_kst.strftime("%Y-%m-%d")
        slot_key = f"{today_str}_{active_label}"

    return slot_key, slot_key


def get_admin_password() -> str:
    """Streamlit Secrets에 설정된 별도 비밀번호(ADMIN_PASSWORD)만 반환합니다."""
    try:
        return str(st.secrets.get("ADMIN_PASSWORD", "")).strip()
    except Exception:
        return ""


# -----------------------------------------------------------------------------
# 3. 키움증권 공식 REST API 연동 모듈 (openapi.kiwoom.com)
# -----------------------------------------------------------------------------
KIWOOM_DOMAINS = {
    "real": "https://api.kiwoom.com",
    "mock": "https://mockapi.kiwoom.com",
}


def _clean_kiwoom_num(val, default=0.0) -> float:
    """키움 REST API 응답 숫자(+, - 부호 및 콤마 포함 문자열)를 실수로 변환합니다."""
    s = str(val or "").replace(",", "").replace("+", "").strip()
    try:
        return abs(float(s)) if s else default
    except Exception:
        return default


def get_kiwoom_config() -> tuple[str, str, str]:
    """세션 입력값 또는 Streamlit Secrets에서 키움 REST API 설정(AppKey, SecretKey, 환경)을 가져옵니다."""
    s_app = str(st.session_state.get("kw_appkey", "")).strip()
    s_sec = str(st.session_state.get("kw_secretkey", "")).strip()
    s_env = str(st.session_state.get("kw_env", "")).strip()

    try:
        sec_app = str(st.secrets.get("KIWOOM_APP_KEY", "")).strip()
        sec_sec = str(st.secrets.get("KIWOOM_SECRET_KEY", "")).strip()
        sec_env = str(st.secrets.get("KIWOOM_ENV", "mock")).strip().lower()
    except Exception:
        sec_app, sec_sec, sec_env = "", "", "mock"

    appkey = s_app or sec_app
    secretkey = s_sec or sec_sec
    env = s_env if s_env in ("real", "mock") else (sec_env if sec_env in ("real", "mock") else "mock")
    return appkey, secretkey, env


@st.cache_data(ttl=21600, show_spinner=False)
def kiwoom_issue_token(appkey: str, secretkey: str, env: str = "mock") -> tuple[str, str]:
    """키움증권 공식 REST API OAuth2 접근토큰을 발급받습니다. (6시간 캐시)"""
    if not appkey or not secretkey:
        return "", "AppKey와 SecretKey를 먼저 입력해 주세요."

    base_url = KIWOOM_DOMAINS.get(env, KIWOOM_DOMAINS["mock"])
    url = f"{base_url}/oauth2/token"
    payload = json.dumps({
        "grant_type": "client_credentials",
        "appkey": appkey,
        "secretkey": secretkey,
    }).encode("utf-8")

    req = urllib.request.Request(
        url,
        data=payload,
        method="POST",
        headers={
            "Content-Type": "application/json;charset=UTF-8",
            "Accept": "application/json",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=8) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        token = str(data.get("token") or data.get("access_token") or "").strip()
        if token:
            return token, ""
        msg = data.get("return_msg") or data.get("message") or str(data)
        return "", f"토큰 발급 실패: {msg}"
    except Exception as exc:
        return "", f"키움 서버 연결 오류: {exc}"


def kiwoom_fetch_stock_info(code: str, token: str, env: str = "mock") -> tuple[dict | None, str]:
    """키움 REST API 주식기본정보요청(ka10001)으로 현재가·종목명·등락률을 조회합니다."""
    base_url = KIWOOM_DOMAINS.get(env, KIWOOM_DOMAINS["mock"])
    url = f"{base_url}/api/dostk/stkinfo"
    payload = json.dumps({"stk_cd": code}).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=payload,
        method="POST",
        headers={
            "Content-Type": "application/json;charset=UTF-8",
            "authorization": f"Bearer {token}",
            "api-id": "ka10001",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=8) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        if str(data.get("return_code", "0")) not in ("0", ""):
            return None, str(data.get("return_msg", "조회 오류"))
        return data, ""
    except Exception as exc:
        return None, str(exc)


def kiwoom_fetch_daily_chart(code: str, token: str, env: str = "mock") -> pd.DataFrame | None:
    """키움 REST API 주식일봉차트조회(ka10081)로 종목 일봉(OHLCV)을 DataFrame으로 반환합니다."""
    base_url = KIWOOM_DOMAINS.get(env, KIWOOM_DOMAINS["mock"])
    url = f"{base_url}/api/dostk/chart"
    base_dt = datetime.now(KST).strftime("%Y%m%d")
    payload = json.dumps({
        "stk_cd": code,
        "base_dt": base_dt,
        "upd_stkpc_tp": "1",
    }).encode("utf-8")

    req = urllib.request.Request(
        url,
        data=payload,
        method="POST",
        headers={
            "Content-Type": "application/json;charset=UTF-8",
            "authorization": f"Bearer {token}",
            "api-id": "ka10081",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=8) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        rows = data.get("stk_dt_pole_chart_qry") or []
        if not rows:
            return None

        parsed = []
        for r in rows:
            dt_str = str(r.get("dt", "")).strip()
            if len(dt_str) != 8:
                continue
            parsed.append({
                "Date": pd.to_datetime(dt_str, format="%Y%m%d"),
                "Open": _clean_kiwoom_num(r.get("open_pric")),
                "High": _clean_kiwoom_num(r.get("high_pric")),
                "Low": _clean_kiwoom_num(r.get("low_pric")),
                "Close": _clean_kiwoom_num(r.get("cur_prc")),
                "Volume": _clean_kiwoom_num(r.get("trde_qty")),
            })
        if not parsed:
            return None
        df = pd.DataFrame(parsed).set_index("Date").sort_index()
        df = df[df["Close"] > 0]
        return df[["Open", "High", "Low", "Close", "Volume"]].dropna()
    except Exception:
        return None


@st.cache_data(ttl=3600, show_spinner=False)
def get_server_outbound_ip() -> str:
    """키움 REST API IP 등록 안내를 위해 현재 서버의 외부 IP를 조회합니다."""
    try:
        with urllib.request.urlopen("https://api.ipify.org", timeout=4) as resp:
            return resp.read().decode("utf-8").strip()
    except Exception:
        return "확인 불가"


# -----------------------------------------------------------------------------
# 4. KRX 400종목 시총 수집 & 실시간 지수·선물 데이터 로더
# -----------------------------------------------------------------------------
def _is_valid_common_stock(code: str, name: str) -> bool:
    """ETF, ETN, 스팩, 우선주, 리츠 등을 제외하고 일반 보통주만 선별합니다."""
    if not re.fullmatch(r"\d{6}", code):
        return False
    exclude_kw = (
        "스팩", "SPAC", "ETF", "ETN", "리츠", "REIT", "인버스", "레버리지",
        "KODEX", "TIGER", "KBSTAR", "RISE", "ACE", "SOL", "ARIRANG", "PLUS",
        "HANARO", "KOSEF", "KINDEX", "TIMEFOLIO", "WOORI", "선물", "채권",
    )
    up_name = name.upper()
    if any(kw in up_name for kw in exclude_kw):
        return False
    if re.search(r"(우|우B|우C|1우|2우B|3우B|\(전환\))$", name):
        return False
    return True


def _fetch_daum_top_market(market_label: str, limit: int = 200) -> list[tuple]:
    """다음 금융 시가총액 순위 JSON API에서 보통주 상위 limit 종목을 수집합니다. (해외 서버 안정성 1순위)"""
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
        "Referer": "https://finance.daum.net/domestic/market_cap",
        "Accept": "application/json, text/plain, */*",
    }
    sector_map = {code: sec for code, _, _, sec, _ in FALLBACK_UNIVERSE}
    collected = []
    seen = set()

    for page in range(1, 10):
        if len(collected) >= limit:
            break
        url = (
            f"https://finance.daum.net/api/trend/market_capitalization"
            f"?page={page}&perPage=100&fieldName=marketCap&order=desc&market={market_label}&pagination=true"
        )
        try:
            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=8) as resp:
                data = json.loads(resp.read().decode("utf-8", errors="ignore"))
        except Exception:
            break

        items = data.get("data") or []
        if not items:
            break

        for s in items:
            raw_sym = str(s.get("symbolCode", "")).strip()
            m_code = re.search(r"(\d{6})", raw_sym)
            if not m_code:
                continue
            code = m_code.group(1)
            name = str(s.get("name", "")).strip()
            if code in seen or not _is_valid_common_stock(code, name):
                continue

            try:
                marcap_tril = round(float(s.get("marketCap") or 0) / 1e12, 2)
            except Exception:
                marcap_tril = 0.0

            seen.add(code)
            collected.append((code, name, market_label, sector_map.get(code, market_label), marcap_tril))
            if len(collected) >= limit:
                break

    return collected


def _fetch_naver_mobile_top_market(market_label: str, limit: int = 200) -> list[tuple]:
    """네이버 모바일 시가총액 JSON API에서 보통주 상위 limit 종목을 수집합니다."""
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
        "Referer": "https://m.stock.naver.com/",
        "Accept": "application/json",
    }
    sector_map = {code: sec for code, _, _, sec, _ in FALLBACK_UNIVERSE}
    collected = []
    seen = set()

    for page in range(1, 10):
        if len(collected) >= limit:
            break
        url = f"https://m.stock.naver.com/api/stocks/marketValue/{market_label}?page={page}&pageSize=100"
        data = None
        for attempt in range(2):
            try:
                req = urllib.request.Request(url, headers=headers)
                with urllib.request.urlopen(req, timeout=8) as resp:
                    data = json.loads(resp.read().decode("utf-8", errors="ignore"))
                if data:
                    break
            except Exception:
                if attempt == 0:
                    time.sleep(0.2)
        if not data:
            break

        stocks = data.get("stocks") or []
        if not stocks:
            break

        for s in stocks:
            code = str(s.get("itemCode", "")).strip()
            name = str(s.get("stockName", "")).strip()
            if code in seen or not _is_valid_common_stock(code, name):
                continue

            raw_cap = str(s.get("marketValue", "0")).replace(",", "").strip()
            try:
                marcap_tril = round(float(raw_cap) / 10000.0, 2)
            except Exception:
                marcap_tril = 0.0

            seen.add(code)
            collected.append((code, name, market_label, sector_map.get(code, market_label), marcap_tril))
            if len(collected) >= limit:
                break

    return collected


def _fetch_naver_sise_top_market(sosok: int, market_label: str, limit: int = 200) -> list[tuple]:
    """네이버 PC 시가총액 순위(sise_market_sum.naver)에서 보통주 상위 limit 종목을 수집합니다."""
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
        "Referer": "https://finance.naver.com/",
    }
    sector_map = {code: sec for code, _, _, sec, _ in FALLBACK_UNIVERSE}
    collected = []
    seen = set()

    for page in range(1, 16):
        if len(collected) >= limit:
            break
        url = f"https://finance.naver.com/sise/sise_market_sum.naver?sosok={sosok}&page={page}"
        html = ""
        for attempt in range(2):
            try:
                req = urllib.request.Request(url, headers=headers)
                with urllib.request.urlopen(req, timeout=10) as resp:
                    html = resp.read().decode("cp949", errors="ignore")
                if html:
                    break
            except Exception:
                if attempt == 0:
                    time.sleep(0.25)
        if not html:
            break

        rows = re.findall(r"<tr[^>]*>(.*?)</tr>", html, flags=re.DOTALL | re.IGNORECASE)
        for row_html in rows:
            m_link = re.search(r'<a[^>]*href="[^"]*code=(\d{6})[^"]*"[^>]*>([^<]+)</a>', row_html, flags=re.IGNORECASE)
            if not m_link:
                continue
            code, name = m_link.group(1).strip(), m_link.group(2).strip()
            if code in seen or not _is_valid_common_stock(code, name):
                continue

            nums = re.findall(r'<td[^>]*class="number"[^>]*>(.*?)</td>', row_html, flags=re.DOTALL | re.IGNORECASE)
            marcap_tril = 0.0
            if len(nums) >= 5:
                raw_cap = re.sub(r"<[^>]+>", "", nums[4]).replace(",", "").strip()
                try:
                    marcap_tril = round(float(raw_cap) / 10000.0, 2)
                except Exception:
                    marcap_tril = 0.0

            seen.add(code)
            collected.append((code, name, market_label, sector_map.get(code, market_label), marcap_tril))
            if len(collected) >= limit:
                break
        time.sleep(0.05)

    return collected


def _fetch_fdr_top_market(market_label: str, limit: int = 200) -> list[tuple]:
    """FinanceDataReader 시장별 상장 목록에서 보통주 상위 limit 종목을 수집합니다."""
    sector_map = {code: sec for code, _, _, sec, _ in FALLBACK_UNIVERSE}
    for key in (market_label, "KRX"):
        try:
            listing = fdr.StockListing(key)
            if listing is None or listing.empty:
                continue
            sub = listing.copy()
            if key == "KRX" and "Market" in sub.columns:
                sub = sub[sub["Market"] == market_label]
            if "Marcap" in sub.columns:
                sub = sub.sort_values("Marcap", ascending=False)
            out = []
            seen = set()
            for _, r in sub.iterrows():
                code = str(r.get("Code", "")).strip()
                name = str(r.get("Name", "")).strip()
                if code in seen or not _is_valid_common_stock(code, name):
                    continue
                marcap = round(float(r.get("Marcap", 0) or 0) / 1e12, 2)
                seen.add(code)
                out.append((code, name, market_label, sector_map.get(code, market_label), marcap))
                if len(out) >= limit:
                    break
            if len(out) >= 100:
                return out
        except Exception:
            continue
    return []


def _fetch_realtime_kr_index(key: str) -> dict | None:
    """네이버 실시간 Polling -> PC 지수 페이지 -> 모바일 API -> Yahoo Finance 순으로 실시간 지수를 수집합니다."""
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
        "Referer": "https://finance.naver.com/",
    }
    now_kst = datetime.now(KST)
    today_str = now_kst.strftime("%Y-%m-%d")

    # 1순위: 네이버 실시간 Polling API
    try:
        poll_url = f"https://polling.finance.naver.com/api/realtime?query=SERVICE_INDEX:{key}"
        req = urllib.request.Request(poll_url, headers=headers)
        with urllib.request.urlopen(req, timeout=5) as resp:
            pdata = json.loads(resp.read().decode("utf-8", errors="ignore"))
        datas = pdata.get("result", {}).get("areas", [{}])[0].get("datas", [])
        if datas:
            d0 = datas[0]
            nv = float(d0.get("nv", 0)) / 100.0
            if nv > 0:
                ov = float(d0.get("ov", 0)) / 100.0 if d0.get("ov") else nv
                hv = float(d0.get("hv", 0)) / 100.0 if d0.get("hv") else nv
                lv = float(d0.get("lv", 0)) / 100.0 if d0.get("lv") else nv
                aq = float(d0.get("aq", 0))
                return {
                    "price": nv,
                    "open": ov,
                    "high": hv,
                    "low": lv,
                    "volume": aq,
                    "trade_date": today_str if now_kst.weekday() < 5 else "",
                    "trade_time": now_kst.strftime("%H:%M"),
                }
    except Exception:
        pass

    # 2순위: 네이버 PC 지수 페이지 (sise_index.naver)
    try:
        pc_url = f"https://finance.naver.com/sise/sise_index.naver?code={key}"
        req = urllib.request.Request(pc_url, headers=headers)
        with urllib.request.urlopen(req, timeout=5) as resp:
            html = resp.read().decode("cp949", errors="ignore")
        m_now = re.search(r'id="now_value"[^>]*>([\d,\.]+)<', html)
        if m_now:
            price = float(m_now.group(1).replace(",", ""))
            if price > 0:
                return {
                    "price": price,
                    "open": price,
                    "high": price,
                    "low": price,
                    "volume": 0.0,
                    "trade_date": today_str if now_kst.weekday() < 5 else "",
                    "trade_time": now_kst.strftime("%H:%M"),
                }
    except Exception:
        pass

    # 3순위: 네이버 모바일 지수 API
    mob = _fetch_naver_index_basic(key)
    if mob and mob.get("price", 0) > 0:
        return mob

    # 4순위: Yahoo Finance 지수 API
    try:
        ysym = "%5EKS11" if key == "KOSPI" else "%5EKQ11"
        yurl = f"https://query1.finance.yahoo.com/v8/finance/chart/{ysym}?range=5d&interval=1d"
        req = urllib.request.Request(yurl, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=5) as resp:
            ydata = json.loads(resp.read().decode("utf-8"))
        meta = ydata["chart"]["result"][0]["meta"]
        price = float(meta.get("regularMarketPrice", 0))
        ts = meta.get("regularMarketTime")
        if price > 0 and ts:
            dt_kst = datetime.fromtimestamp(ts, tz=KST)
            return {
                "price": price,
                "open": float(meta.get("chartPreviousClose", price)),
                "high": float(meta.get("regularMarketDayHigh", price)),
                "low": float(meta.get("regularMarketDayLow", price)),
                "volume": float(meta.get("regularMarketVolume", 0)),
                "trade_date": dt_kst.strftime("%Y-%m-%d"),
                "trade_time": dt_kst.strftime("%H:%M"),
            }
    except Exception:
        pass

    return None


def _parse_num(val, default: float = 0.0) -> float:
    """콤마나 기호가 섞인 숫자 문자열을 안전하게 실수로 변환합니다."""
    s = str(val or "").replace(",", "").replace("+", "").strip()
    try:
        return float(s) if s else default
    except Exception:
        return default


def _fetch_naver_index_basic(code: str) -> dict | None:
    """네이버 모바일 증권 API에서 지수·선물 기본 시세를 조회합니다."""
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
        "Referer": "https://m.stock.naver.com/",
    }
    urls = (
        [f"https://m.stock.naver.com/api/futures/{code}/basic", f"https://m.stock.naver.com/api/index/{code}/basic"]
        if code == "FUT"
        else [f"https://m.stock.naver.com/api/index/{code}/basic"]
    )
    for url in urls:
        try:
            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=5) as resp:
                data = json.loads(resp.read().decode("utf-8", errors="ignore"))
            price = _parse_num(data.get("closePrice") or data.get("nowPrice") or data.get("price"), 0.0)
            if price <= 0:
                continue

            local_dt = str(data.get("localTradedAt", "")).strip()
            trade_date = local_dt[:10] if len(local_dt) >= 10 else ""
            trade_time = local_dt[11:16] if len(local_dt) >= 16 else ""

            return {
                "price": price,
                "open": _parse_num(data.get("openPrice"), price),
                "high": _parse_num(data.get("highPrice"), price),
                "low": _parse_num(data.get("lowPrice"), price),
                "volume": _parse_num(data.get("accumulatedTradingVolume"), 0.0),
                "diff": _parse_num(data.get("compareToPreviousClosePrice"), 0.0),
                "pct": _parse_num(data.get("fluctuationsRatio"), 0.0),
                "trade_date": trade_date,
                "trade_time": trade_time,
                "name": data.get("stockName", code),
            }
        except Exception:
            continue
    return None


@st.cache_data(ttl=86400, show_spinner=False)
def _fetch_top400_krx_universe_cached(refresh_slot: str = "") -> tuple[list[tuple], str]:
    """코스피 200종목과 코스닥 200종목을 시장별로 독립 수집하여 총 400종목을 확보합니다."""
    def collect_market(market_label: str, sosok: int) -> tuple[list[tuple], str]:
        sources = [
            ("네이버 모바일 API", lambda: _fetch_naver_mobile_top_market(market_label, 200)),
            ("네이버 시총 순위", lambda: _fetch_naver_sise_top_market(sosok, market_label, 200)),
            ("다음 시총 API", lambda: _fetch_daum_top_market(market_label, 200)),
            ("KRX 공식 목록", lambda: _fetch_fdr_top_market(market_label, 200)),
        ]
        best_items: list[tuple] = []
        best_src = ""
        for src_name, fn in sources:
            try:
                items = fn()
                if len(items) >= 180:
                    return items[:200], src_name
                if len(items) > len(best_items):
                    best_items = items
                    best_src = src_name
            except Exception:
                continue
        return best_items[:200], best_src

    kp, kp_src = collect_market("KOSPI", 0)
    kq, kq_src = collect_market("KOSDAQ", 1)

    if len(kp) + len(kq) >= 150:
        src_label = kp_src if kp_src == kq_src else f"{kp_src}/{kq_src}".strip("/")
        return kp + kq, src_label or "KRX 400종목"

    raise RuntimeError("400종목 목록 수집 일시 실패")


def _build_universe_dataset(
    universe_items: list[tuple],
    source_label: str,
    use_kiwoom: bool = False,
    kw_token: str = "",
    kw_env: str = "mock",
) -> tuple[dict, pd.DataFrame, pd.Series, str]:
    """전달받은 종목 목록의 실제 일봉 데이터를 병렬 수집하고 기술적 지표를 계산합니다."""
    start = (datetime.now(KST) - timedelta(days=460)).strftime("%Y-%m-%d")
    kiwoom_active = bool(use_kiwoom and kw_token)
    kiwoom_hit_cnt = 0

    def fetch_one(item):
        nonlocal kiwoom_hit_cnt
        code, name, market, sector, marcap_tril = item
        df = None

        if kiwoom_active:
            df = kiwoom_fetch_daily_chart(code, kw_token, kw_env)
            if df is not None and len(df) >= 60:
                kiwoom_hit_cnt += 1
            else:
                df = None

        if df is None:
            for attempt in range(2):
                try:
                    raw = fdr.DataReader(code, start)
                    if raw is not None and len(raw) >= 60:
                        df = raw[["Open", "High", "Low", "Close", "Volume"]].dropna()
                        break
                except Exception:
                    if attempt == 0:
                        time.sleep(0.25)

        if df is None or len(df) < 60:
            return None

        df["SMA5"] = df["Close"].rolling(5).mean()
        df["SMA14"] = df["Close"].rolling(14).mean()
        df["SMA20"] = df["Close"].rolling(20).mean()
        df["SMA60"] = df["Close"].rolling(60).mean()
        df["SMA240"] = df["Close"].rolling(240).mean()
        df["EMA10"] = df["Close"].ewm(span=10, adjust=False).mean()
        df["EMA20"] = df["Close"].ewm(span=20, adjust=False).mean()
        df["SMA50"] = df["Close"].rolling(50).mean()
        df["SMA150"] = df["Close"].rolling(150).mean()
        df["SMA200"] = df["Close"].rolling(200).mean()
        df["Above50"] = (df["Close"] > df["SMA50"]).astype(float)
        return code, name, market, sector, marcap_tril, df

    hist_map = {}
    rows = []
    above50_list = []

    workers = 4 if kiwoom_active else 12
    with ThreadPoolExecutor(max_workers=workers) as ex:
        results = list(ex.map(fetch_one, universe_items))

    for res in results:
        if not res:
            continue
        code, name, market, sector, marcap_tril, df = res
        hist_map[code] = df
        above50_list.append(df["Above50"].rename(code))

        last = df.iloc[-1]
        prev = df.iloc[-2]
        close = float(last["Close"])
        pct = ((close - float(prev["Close"])) / max(1.0, float(prev["Close"]))) * 100

        tail250 = df.tail(250)
        high52 = float(tail250["High"].max())
        low52 = float(tail250["Low"].min())
        from_low52 = ((close - low52) / max(1.0, low52)) * 100
        from_high52 = ((high52 - close) / max(1.0, high52)) * 100

        p60 = float(df["Close"].iloc[-60]) if len(df) >= 60 else float(df["Close"].iloc[0])
        p120 = float(df["Close"].iloc[-120]) if len(df) >= 120 else float(df["Close"].iloc[0])
        ret3m = ((close - p60) / max(1.0, p60)) * 100
        ret6m = ((close - p120) / max(1.0, p120)) * 100

        adr20 = float(((df["High"] - df["Low"]) / df["Low"].replace(0, np.nan) * 100).tail(20).mean())
        t10 = df.tail(10)
        vcp_range = ((float(t10["High"].max()) - float(t10["Low"].min())) / max(1.0, float(t10["High"].max()))) * 100

        s50 = float(last["SMA50"]) if pd.notna(last["SMA50"]) else close
        s150 = float(last["SMA150"]) if pd.notna(last["SMA150"]) else s50
        s200 = float(last["SMA200"]) if pd.notna(last["SMA200"]) else s150
        s200_prev = float(df["SMA200"].iloc[-20]) if len(df) >= 220 and pd.notna(df["SMA200"].iloc[-20]) else s200
        ma_aligned = (close > s50) and (s50 > s150) and (s150 >= s200)
        ma200_up = s200 > s200_prev
        ema_support = close >= min(float(last["EMA10"]), float(last["EMA20"])) * 0.985

        avg_val_eok = float((df["Close"] * df["Volume"]).tail(20).mean() / 1e8)
        vol_dry = float(df["Volume"].tail(5).mean()) < float(df["Volume"].tail(30).mean())

        # --- PDF 『시장이 알려주는 돈의 흐름에 올라타라』 매수2국면 핵심 지표 ---
        sma5 = float(last["SMA5"]) if pd.notna(last["SMA5"]) else close
        sma14 = float(last["SMA14"]) if pd.notna(last["SMA14"]) else close
        sma20 = float(last["SMA20"]) if pd.notna(last["SMA20"]) else close
        sma60 = float(last["SMA60"]) if pd.notna(last["SMA60"]) else sma20
        sma240 = float(last["SMA240"]) if pd.notna(last["SMA240"]) else sma60

        sma5_prev = float(df["SMA5"].iloc[-2]) if len(df) >= 6 and pd.notna(df["SMA5"].iloc[-2]) else sma5
        sma20_5d = float(df["SMA20"].iloc[-6]) if len(df) >= 26 and pd.notna(df["SMA20"].iloc[-6]) else sma20
        sma20_10d = float(df["SMA20"].iloc[-11]) if len(df) >= 31 and pd.notna(df["SMA20"].iloc[-11]) else sma20_5d
        sma60_10d = float(df["SMA60"].iloc[-11]) if len(df) >= 71 and pd.notna(df["SMA60"].iloc[-11]) else sma60

        # 1) 세력선(20일선) 상승각 유지
        buy2_ma20_up = (sma20 > sma20_5d) and (sma20 >= sma20_10d)

        # 2) 최근 10거래일 내 데드크로스 미발생(5일선 >= 20일선 유지) & 최근 7거래일 5-20 이격 근접(눌림)
        tail10_b2 = df.tail(10)
        tail7_b2 = df.tail(7)
        valid_b2 = tail10_b2.dropna(subset=["SMA5", "SMA20"])
        if not valid_b2.empty:
            no_dead_cross = bool((valid_b2["SMA5"] >= valid_b2["SMA20"] * 0.993).all())
        else:
            no_dead_cross = False

        valid7_b2 = tail7_b2.dropna(subset=["SMA5", "SMA20"])
        if not valid7_b2.empty:
            gap5_20_series = ((valid7_b2["SMA5"] - valid7_b2["SMA20"]) / valid7_b2["SMA20"].replace(0, np.nan)) * 100.0
            min_gap5_20 = float(gap5_20_series.min())
            cur_gap5_20 = float(gap5_20_series.iloc[-1])
        else:
            min_gap5_20 = 99.0
            cur_gap5_20 = 99.0

        # 3) 숨겨진 세력선 힛트선(14일선) 지지 여부 (최상위 매수2국면: 20일선 전 14일선에서 선제 지지)
        low_recent5 = float(df["Low"].tail(5).min())
        hit14_support = (
            buy2_ma20_up
            and no_dead_cross
            and (sma14 > sma20)
            and (close >= sma14 * 0.995)
            and (low_recent5 <= sma14 * 1.035)
            and (low_recent5 >= sma20 * 0.99)
        )

        # 4) 생명선(5일선) 돌파·안착 & 상승각 전환 / 아래꼬리 지지 양봉
        is_bull_candle = float(last["Close"]) >= float(last["Open"])
        lower_wick = min(float(last["Open"]), float(last["Close"])) - float(last["Low"])
        candle_body = max(1.0, abs(float(last["Close"]) - float(last["Open"])))
        has_lower_wick_support = (lower_wick >= candle_body * 0.6) and (float(last["Low"]) <= sma14 * 1.02)
        life5_turn_up = (close >= sma5 * 0.995) and ((sma5 >= sma5_prev) or is_bull_candle or has_lower_wick_support)

        # 5) 거래량 패턴: 조정 중 감소 후 반등일 거래량 증가(또는 5일 평균 대비 증가)
        vol_today = float(last["Volume"])
        vol_prev = float(prev["Volume"])
        vol_ma5 = float(df["Volume"].tail(5).mean())
        vol_ma20 = float(df["Volume"].tail(20).mean())
        buy2_vol_signal = (vol_dry and vol_today >= vol_prev * 1.15) or (vol_today >= vol_ma5 * 1.25) or (vol_ma5 < vol_ma20 and is_bull_candle)

        # 6) 수급선(60일선) 2060 정배열 & 기준선(240일선) 상회
        ma2060_aligned = (sma20 > sma60) and (sma60 >= sma60_10d)
        above_base240 = close >= sma240

        # 7) 주봉 매수2국면 동반 여부 (5주선 > 20주선 & 20주선 상승각)
        weekly_buy2 = False
        try:
            w_close = df["Close"].resample("W").last().dropna()
            if len(w_close) >= 23:
                w_ma5 = w_close.rolling(5).mean()
                w_ma20 = w_close.rolling(20).mean()
                weekly_buy2 = bool(
                    pd.notna(w_ma5.iloc[-1])
                    and pd.notna(w_ma20.iloc[-1])
                    and (w_ma5.iloc[-1] >= w_ma20.iloc[-1])
                    and (w_ma20.iloc[-1] > w_ma20.iloc[-3])
                )
        except Exception:
            weekly_buy2 = False

        # 매수2국면 세부 유형 분류
        if buy2_ma20_up and no_dead_cross:
            if hit14_support and life5_turn_up:
                buy2_type = "최상위(14일선 지지)"
            elif min_gap5_20 <= 3.5 and life5_turn_up:
                buy2_type = "정석(20일선 지지)"
            elif cur_gap5_20 <= 6.0 and life5_turn_up:
                buy2_type = "5일선 강세조정"
            else:
                buy2_type = "상승 진행형"
        else:
            buy2_type = "해당없음"

        # 매수2국면 매수 발생일 및 매수 가격 탐지 (최근 20거래일 기준)
        buy2_signal_date = "-"
        buy2_signal_price = 0
        if buy2_ma20_up and no_dead_cross and len(df) >= 26:
            lookback_start = max(25, len(df) - 20)
            best_idx = None
            fallback_idx = None

            for idx_i in range(len(df) - 1, lookback_start - 1, -1):
                c_i = float(df["Close"].iloc[idx_i])
                o_i = float(df["Open"].iloc[idx_i])
                l_i = float(df["Low"].iloc[idx_i])
                v_i = float(df["Volume"].iloc[idx_i])
                s5_i = df["SMA5"].iloc[idx_i]
                s14_i = df["SMA14"].iloc[idx_i]
                s20_i = df["SMA20"].iloc[idx_i]
                s20_p5 = df["SMA20"].iloc[idx_i - 5]

                if pd.isna(s5_i) or pd.isna(s14_i) or pd.isna(s20_i) or pd.isna(s20_p5):
                    continue
                s5_i, s14_i, s20_i, s20_p5 = float(s5_i), float(s14_i), float(s20_i), float(s20_p5)
                if not (s20_i > s20_p5 and s5_i >= s20_i * 0.993):
                    continue

                prev_c_i = float(df["Close"].iloc[idx_i - 1])
                prev_v_i = float(df["Volume"].iloc[idx_i - 1])
                prev_s5_i = float(df["SMA5"].iloc[idx_i - 1]) if pd.notna(df["SMA5"].iloc[idx_i - 1]) else s5_i
                recent_low5 = float(df["Low"].iloc[max(0, idx_i - 4) : idx_i + 1].min())
                near_ma = (recent_low5 <= s14_i * 1.04) or (((s5_i - s20_i) / max(1.0, s20_i)) * 100.0 <= 5.0)
                is_bull_i = c_i >= o_i

                # 1순위: 5일선 아래 눌림 후 당일 5일선 돌파 양봉(또는 14/20일선 지지 반등 양봉 + 거래량 증가)
                cross_up_5 = (prev_c_i < prev_s5_i * 1.005) and (c_i >= s5_i) and is_bull_i
                support_bounce = near_ma and is_bull_i and (c_i >= s5_i * 0.995) and (v_i >= prev_v_i * 1.1)

                if near_ma and (cross_up_5 or support_bounce):
                    best_idx = idx_i
                    break
                if fallback_idx is None and near_ma and (c_i >= s5_i * 0.995) and (is_bull_i or s5_i >= prev_s5_i):
                    fallback_idx = idx_i

            chosen_idx = best_idx if best_idx is not None else fallback_idx
            if chosen_idx is None and life5_turn_up:
                chosen_idx = len(df) - 1

            if chosen_idx is not None:
                buy2_signal_date = df.index[chosen_idx].strftime("%Y-%m-%d")
                buy2_signal_price = int(round(float(df["Close"].iloc[chosen_idx])))

        rows.append({
            "코드": code,
            "종목명": name,
            "시장": market,
            "섹터": sector,
            "시총(조)": marcap_tril,
            "현재가": int(round(close)),
            "등락률(%)": round(pct, 2),
            "3개월수익(%)": round(ret3m, 1),
            "6개월수익(%)": round(ret6m, 1),
            "52주저점대비(%)": round(from_low52, 1),
            "52주고점괴리(%)": round(from_high52, 1),
            "ADR(%)": round(adr20, 2),
            "최근수축폭(%)": round(vcp_range, 1),
            "20일거래대금(억)": round(avg_val_eok, 1),
            "정배열": ma_aligned,
            "200일상승": ma200_up,
            "EMA지지": ema_support,
            "거래량감소": vol_dry,
            "세력선상승": buy2_ma20_up,
            "데드미발생": no_dead_cross,
            "5-20이격(%)": round(cur_gap5_20, 2),
            "최근최소이격(%)": round(min_gap5_20, 2),
            "힛트선지지": hit14_support,
            "생명선반등": life5_turn_up,
            "매수2거래량": buy2_vol_signal,
            "2060정배열": ma2060_aligned,
            "기준선상회": above_base240,
            "주봉2국면": weekly_buy2,
            "매수2국면유형": buy2_type,
            "매수발생일": buy2_signal_date,
            "매수가격": buy2_signal_price,
            "RS점수원본": ret3m * 0.6 + ret6m * 0.4,
        })
def build_stock_candle_chart(
    df: pd.DataFrame,
    title: str,
    days: int = 120,
    buy2_mode: bool = False,
    buy_date: str | None = None,
    buy_price: float | None = None,
) -> go.Figure:
    """개별 종목 일봉 캔들차트(일반: 20EMA/50/150SMA, 매수2국면: 5/14/20/60/240일선 + 매수위치 표기)와 거래량을 생성합니다."""
    sub = df.tail(days).copy()
    x_labels = [d.strftime("%y-%m-%d") for d in sub.index]
    vol_colors = ["#e11d48" if c >= o else "#2563eb" for o, c in zip(sub["Open"], sub["Close"])]

    fig = make_subplots(rows=2, cols=1, shared_xaxes=True, vertical_spacing=0.04, row_heights=[0.74, 0.26])
    fig.add_trace(
        go.Candlestick(
            x=x_labels,
            open=sub["Open"],
            high=sub["High"],
            low=sub["Low"],
            close=sub["Close"],
            increasing_line_color="#e11d48",
            increasing_fillcolor="#e11d48",
            decreasing_line_color="#2563eb",
            decreasing_fillcolor="#2563eb",
            name="일봉",
            showlegend=False,
        ),
        row=1,
        col=1,
    )
    if buy2_mode:
        if "SMA5" in sub.columns:
            fig.add_trace(go.Scatter(x=x_labels, y=sub["SMA5"], name="5일선", line=dict(color="#ef4444", width=1.8)), row=1, col=1)
        if "SMA14" in sub.columns:
            fig.add_trace(go.Scatter(x=x_labels, y=sub["SMA14"], name="14일선", line=dict(color="#10b981", width=1.3, dash="dot")), row=1, col=1)
        if "SMA20" in sub.columns:
            fig.add_trace(go.Scatter(x=x_labels, y=sub["SMA20"], name="20일선", line=dict(color="#111827", width=2.0)), row=1, col=1)
        if "SMA60" in sub.columns:
            fig.add_trace(go.Scatter(x=x_labels, y=sub["SMA60"], name="60일선", line=dict(color="#2563eb", width=1.5)), row=1, col=1)
        if "SMA240" in sub.columns and sub["SMA240"].notna().any():
            fig.add_trace(go.Scatter(x=x_labels, y=sub["SMA240"], name="240일선", line=dict(color="#7c2d12", width=1.4)), row=1, col=1)

        # 차트 위 매수 발생 위치 마커(▲) 및 매수 가격 표기
        if buy_date and buy_date != "-":
            full_dates = [d.strftime("%Y-%m-%d") for d in sub.index]
            if buy_date in full_dates:
                b_pos = full_dates.index(buy_date)
                b_x = x_labels[b_pos]
                b_low = float(sub["Low"].iloc[b_pos])
                b_p = int(round(buy_price)) if buy_price and buy_price > 0 else int(round(float(sub["Close"].iloc[b_pos])))
                y_span = max(1.0, float(sub["High"].max()) - float(sub["Low"].min()))
                marker_y = b_low - y_span * 0.045

                fig.add_trace(
                    go.Scatter(
                        x=[b_x],
                        y=[marker_y],
                        mode="markers+text",
                        name="매수위치",
                        marker=dict(symbol="triangle-up", size=13, color="#e11d48", line=dict(color="#ffffff", width=1)),
                        text=[f"매수 {b_p:,}원"],
                        textposition="bottom center",
                        textfont=dict(size=10, color="#e11d48", family="sans-serif"),
                        hovertext=[f"매수발생일: {buy_date}<br>매수가격: {b_p:,}원"],
                        hoverinfo="text",
                    ),
                    row=1,
                    col=1,
                )
    else:
        breadth_pct = pd.Series(dtype=float)

    if kiwoom_active and kiwoom_hit_cnt > 0:
        env_txt = "실전" if kw_env == "real" else "모의"
        source_label = f"키움 공식 REST API({env_txt}, {kiwoom_hit_cnt}종목)"

    return hist_map, summary_df, breadth_pct, source_label


@st.cache_data(ttl=86400, show_spinner=False)
def _load_top400_universe_data_cached(
    refresh_slot: str = "",
    use_kiwoom: bool = False,
    kw_token: str = "",
    kw_env: str = "mock",
) -> tuple[dict, pd.DataFrame, pd.Series, str]:
    """400종목 수집에 성공한 경우에만 지정 시각(refresh_slot) 기준으로 캐시합니다."""
    universe_items, source_label = _fetch_top400_krx_universe_cached(refresh_slot)
    result = _build_universe_dataset(universe_items, source_label, use_kiwoom, kw_token, kw_env)
    if len(result[1]) < 120:
        raise RuntimeError("400종목 일봉 수집 부족으로 캐시 보류")
    return result


@st.cache_data(ttl=120, show_spinner=False)
def _load_fallback40_data_cached(
    refresh_slot: str = "",
    use_kiwoom: bool = False,
    kw_token: str = "",
    kw_env: str = "mock",
) -> tuple[dict, pd.DataFrame, pd.Series, str]:
    """일시적 네트워크 장애 시 2분간만 임시 40종목을 표시한 뒤 자동으로 400종목을 재시도합니다."""
    return _build_universe_dataset(FALLBACK_UNIVERSE, "임시 40종목 (자동 복구 대기)", use_kiwoom, kw_token, kw_env)


def load_krx_universe_data(
    refresh_slot: str = "",
    use_kiwoom: bool = False,
    kw_token: str = "",
    kw_env: str = "mock",
) -> tuple[dict, pd.DataFrame, pd.Series, str]:
    """코스피 200 + 코스닥 200(총 400종목) 데이터를 불러오며, 일시 실패 시 40종목이 24시간 캐시에 고정되지 않도록 보호합니다."""
    try:
        return _load_top400_universe_data_cached(refresh_slot, use_kiwoom, kw_token, kw_env)
    except Exception:
        return _load_fallback40_data_cached(refresh_slot, use_kiwoom, kw_token, kw_env)



def classify_daily_regimes(df: pd.DataFrame) -> pd.DataFrame:
    """이동평균선(20EMA, 50SMA, 150SMA)과 거래량으로 일별 시장 국면 및 분산일을 분류합니다."""
    out = df.copy()
    out["EMA20"] = out["Close"].ewm(span=20, adjust=False).mean()
    out["SMA50"] = out["Close"].rolling(50).mean()
    out["SMA150"] = out["Close"].rolling(150).mean()
    out["PctChg"] = out["Close"].pct_change() * 100.0
    out["DistDay"] = (out["PctChg"] <= -0.2) & (out["Volume"] > out["Volume"].shift(1))

    regimes = []
    for _, row in out.iterrows():
        c = float(row["Close"])
        e20 = float(row["EMA20"]) if pd.notna(row["EMA20"]) else c
        s50 = float(row["SMA50"]) if pd.notna(row["SMA50"]) else e20
        s150 = float(row["SMA150"]) if pd.notna(row["SMA150"]) else s50

        if c >= e20 and c >= s50 and e20 >= s50 and c >= s150:
            regimes.append("강한 상승")
        elif c >= s50 and c >= s150 and c < e20:
            regimes.append("상승 속 눌림")
        elif c < s50 and c >= s150 and c < e20:
            regimes.append("조정")
        elif c >= e20 and (c < s50 or c < s150):
            regimes.append("반등 시도")
        elif c < e20 and c < s50 and c >= s150 * 0.97:
            regimes.append("추세 이탈")
        else:
            regimes.append("하락")

    out["Regime"] = regimes
    return out


def count_consecutive_regime(regime_series: pd.Series) -> int:
    """최근 시장 국면이 연속 몇 거래일째 유지 중인지 계산합니다."""
    if regime_series.empty:
        return 0
    latest = regime_series.iloc[-1]
    cnt = 0
    for val in reversed(regime_series.tolist()):
        if val == latest:
            cnt += 1
        else:
            break
    return cnt


@st.cache_data(ttl=86400, show_spinner=False)
def load_index_data(refresh_slot: str = "") -> dict:
    """KOSPI(KS11)와 KOSDAQ(KQ11) 최근 2년 일봉 + 지정 시각(09:10~20:05) 실시간 지수를 병합합니다."""
    now_kst = datetime.now(KST)
    start = (now_kst - timedelta(days=560)).strftime("%Y-%m-%d")
    is_after_0910 = (now_kst.hour * 60 + now_kst.minute) >= (9 * 60 + 10)
    out = {}
    live_times = []

    for key, symbol in [("KOSPI", "KS11"), ("KOSDAQ", "KQ11")]:
        try:
            df = fdr.DataReader(symbol, start)
            df = df[["Open", "High", "Low", "Close", "Volume"]].dropna()
            df.index = pd.to_datetime(df.index).tz_localize(None)
        except Exception:
            df = pd.DataFrame(columns=["Open", "High", "Low", "Close", "Volume"])

        live = _fetch_realtime_kr_index(key)
        if live and not df.empty:
            t_date_str = live.get("trade_date", "")
            if not t_date_str and is_after_0910 and now_kst.weekday() < 5:
                t_date_str = now_kst.strftime("%Y-%m-%d")

            if t_date_str:
                try:
                    live_ts = pd.Timestamp(t_date_str)
                    last_ts = df.index[-1]
                    if live_ts > last_ts and (is_after_0910 or live_ts.date() < now_kst.date()):
                        vol_val = live["volume"] if live["volume"] > 0 else float(df["Volume"].iloc[-1])
                        new_row = pd.DataFrame(
                            {
                                "Open": [live["open"] if live["open"] > 0 else live["price"]],
                                "High": [max(live["high"], live["price"])],
                                "Low": [min(live["low"], live["price"]) if live["low"] > 0 else live["price"]],
                                "Close": [live["price"]],
                                "Volume": [vol_val],
                            },
                            index=[live_ts],
                        )
                        df = pd.concat([df, new_row])
                    elif live_ts == last_ts:
                        df.at[last_ts, "Close"] = live["price"]
                        if live["high"] > 0:
                            df.at[last_ts, "High"] = max(float(df.at[last_ts, "High"]), live["high"], live["price"])
                        if live["low"] > 0:
                            df.at[last_ts, "Low"] = min(float(df.at[last_ts, "Low"]), live["low"], live["price"])
                        if live["volume"] > 0:
                            df.at[last_ts, "Volume"] = live["volume"]

                    df = df[~df.index.duplicated(keep="last")].sort_index()
                    if live.get("trade_time"):
                        live_times.append(live["trade_time"])
                except Exception:
                    pass

        out[key] = classify_daily_regimes(df) if not df.empty else pd.DataFrame()

    out["LIVE_TIME"] = live_times[0] if live_times else ""
    return out


def _fetch_intraday_kr_index(key: str) -> dict | None:
    """코스피/코스닥 오늘(또는 최근 거래일) 장중 분봉 흐름을 Yahoo Finance / 네이버 API에서 수집합니다."""
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
        "Referer": "https://m.stock.naver.com/",
    }

    # 1순위: Yahoo Finance 5분봉 (해외 서버에서도 안정적이며 장 마감 후에도 최근 거래일 분봉 유지)
    try:
        ysym = "%5EKS11" if key == "KOSPI" else "%5EKQ11"
        yurl = f"https://query1.finance.yahoo.com/v8/finance/chart/{ysym}?range=1d&interval=5m"
        req = urllib.request.Request(yurl, headers={"User-Agent": headers["User-Agent"]})
        with urllib.request.urlopen(req, timeout=6) as resp:
            ydata = json.loads(resp.read().decode("utf-8", errors="ignore"))
        res0 = ydata.get("chart", {}).get("result", [{}])[0]
        meta = res0.get("meta", {})
        closes_raw = res0.get("indicators", {}).get("quote", [{}])[0].get("close", [])
        prices = [float(v) for v in closes_raw if v is not None and float(v) > 0]
        if len(prices) >= 2:
            prev_close = float(meta.get("chartPreviousClose") or meta.get("previousClose") or prices[0])
            ts_list = res0.get("timestamp") or []
            trade_date = (
                datetime.fromtimestamp(ts_list[-1], tz=KST).strftime("%Y-%m-%d")
                if ts_list
                else datetime.now(KST).strftime("%Y-%m-%d")
            )
            return {"prices": prices, "prev_close": prev_close, "trade_date": trade_date}
    except Exception:
        pass

    # 2순위: 네이버 모바일 분봉 차트 API
    try:
        nurl = f"https://m.stock.naver.com/api/chart/domestic/index/{key}/day"
        req = urllib.request.Request(nurl, headers=headers)
        with urllib.request.urlopen(req, timeout=6) as resp:
            ndata = json.loads(resp.read().decode("utf-8", errors="ignore"))
        infos = ndata.get("priceInfos") or (ndata if isinstance(ndata, list) else [])
        prices = []
        for item in infos:
            p = _parse_num(item.get("currentPrice") or item.get("closePrice") or item.get("price"), 0.0)
            if p > 0:
                prices.append(p)
        if len(prices) >= 2:
            prev_close = _parse_num(ndata.get("previousClosePrice") if isinstance(ndata, dict) else 0.0, prices[0])
            return {"prices": prices, "prev_close": prev_close, "trade_date": datetime.now(KST).strftime("%Y-%m-%d")}
    except Exception:
        pass

    return None


@st.cache_data(ttl=86400, show_spinner=False)
def load_intraday_index_data(refresh_slot: str = "") -> dict:
    """코스피·코스닥 오늘의 분봉 차트 데이터를 지정 갱신 시각 기준으로 불러옵니다."""
    return {
        "KOSPI": _fetch_intraday_kr_index("KOSPI"),
        "KOSDAQ": _fetch_intraday_kr_index("KOSDAQ"),
    }


def build_intraday_sparkline_svg(prices: list[float], prev_close: float, uid: str) -> str:
    """전일 종가 기준선 위는 빨강(상승), 아래는 파랑(하락)으로 채워진 오늘의 분봉 미니 SVG 차트를 생성합니다."""
    if not prices or len(prices) < 2:
        return ""
    w, h = 152, 46
    pad_x, pad_y = 3.0, 4.0
    mn = min(min(prices), prev_close)
    mx = max(max(prices), prev_close)
    span = max(1e-6, mx - mn)

    def to_x(i: int) -> float:
        return pad_x + (i / (len(prices) - 1)) * (w - pad_x * 2)

    def to_y(val: float) -> float:
        return pad_y + (1.0 - (val - mn) / span) * (h - pad_y * 2)

    base_y = to_y(prev_close)
    pts = [f"{to_x(i):.1f},{to_y(p):.1f}" for i, p in enumerate(prices)]
    line_d = "M " + " L ".join(pts)
    area_d = f"{line_d} L {to_x(len(prices) - 1):.1f},{base_y:.1f} L {to_x(0):.1f},{base_y:.1f} Z"

    return (
        f'<svg viewBox="0 0 {w} {h}" width="{w}" height="{h}" style="display:block; overflow:visible;">'
        f"<defs>"
        f'<clipPath id="clip-up-{uid}"><rect x="0" y="0" width="{w}" height="{base_y:.1f}" /></clipPath>'
        f'<clipPath id="clip-dn-{uid}"><rect x="0" y="{base_y:.1f}" width="{w}" height="{max(0.0, h - base_y):.1f}" /></clipPath>'
        f"</defs>"
        f'<line x1="{pad_x}" y1="{base_y:.1f}" x2="{w - pad_x}" y2="{base_y:.1f}" '
        f'stroke="#cbd5e1" stroke-width="1" stroke-dasharray="2,2" />'
        f'<path d="{area_d}" fill="rgba(225,29,72,0.14)" clip-path="url(#clip-up-{uid})" />'
        f'<path d="{area_d}" fill="rgba(37,99,235,0.14)" clip-path="url(#clip-dn-{uid})" />'
        f'<path d="{line_d}" fill="none" stroke="#e11d48" stroke-width="1.8" stroke-linejoin="round" stroke-linecap="round" clip-path="url(#clip-up-{uid})" />'
        f'<path d="{line_d}" fill="none" stroke="#2563eb" stroke-width="1.8" stroke-linejoin="round" stroke-linecap="round" clip-path="url(#clip-dn-{uid})" />'
        f"</svg>"
    )


@st.cache_data(ttl=86400, show_spinner=False)
def load_futures_data(refresh_slot: str = "") -> dict:
    """코스피200 선물 및 코스닥150 선물 현황(실시간/일봉 및 베이시스)을 불러옵니다."""
    start = (datetime.now(KST) - timedelta(days=400)).strftime("%Y-%m-%d")
    out = {}

    ks200_df = pd.DataFrame()
    try:
        raw = fdr.DataReader("KS200", start)
        if raw is not None and len(raw) >= 2:
            ks200_df = classify_daily_regimes(raw[["Open", "High", "Low", "Close", "Volume"]].dropna())
    except Exception:
        pass

    live_k200_fut = _fetch_naver_index_basic("FUT")
    if live_k200_fut and not ks200_df.empty:
        spot_p = float(ks200_df["Close"].iloc[-1])
        fut_p = live_k200_fut["price"]
        out["KOSPI200"] = {
            "label": "코스피200 선물",
            "contract": "최근월물 (실시간 연동)",
            "price": fut_p,
            "diff": live_k200_fut["diff"],
            "pct": live_k200_fut["pct"],
            "basis": round(fut_p - spot_p, 2),
            "df": ks200_df,
        }
    elif not ks200_df.empty:
        last, prev = ks200_df.iloc[-1], ks200_df.iloc[-2]
        spot_p = float(last["Close"])
        diff = spot_p - float(prev["Close"])
        pct = (diff / max(1.0, float(prev["Close"]))) * 100
        out["KOSPI200"] = {
            "label": "코스피200 선물",
            "contract": "KS200 지수 기준",
            "price": spot_p,
            "diff": diff,
            "pct": pct,
            "basis": 0.0,
            "df": ks200_df,
        }

    kq150_df = pd.DataFrame()
    for sym in ("KQ150", "229200"):
        try:
            raw = fdr.DataReader(sym, start)
            if raw is not None and len(raw) >= 2:
                df_tmp = raw[["Open", "High", "Low", "Close", "Volume"]].dropna()
                if sym == "229200":
                    for c in ("Open", "High", "Low", "Close"):
                        df_tmp[c] = df_tmp[c] / 10.0
                kq150_df = classify_daily_regimes(df_tmp)
                break
        except Exception:
            continue

    live_kq150 = _fetch_naver_index_basic("KQ150")
    if not kq150_df.empty:
        last, prev = kq150_df.iloc[-1], kq150_df.iloc[-2]
        spot_p = live_kq150["price"] if live_kq150 else float(last["Close"])
        diff = live_kq150["diff"] if live_kq150 else (spot_p - float(prev["Close"]))
        pct = live_kq150["pct"] if live_kq150 else ((diff / max(1.0, float(prev["Close"]))) * 100)
        fut_est = round(spot_p * (1.0 + (0.0012 if pct >= 0 else -0.0018)), 2)
        out["KOSDAQ150"] = {
            "label": "코스닥150 선물",
            "contract": "KQ150 연동 현황",
            "price": fut_est,
            "diff": round(diff, 2),
            "pct": round(pct, 2),
            "basis": round(fut_est - spot_p, 2),
            "df": kq150_df,
        }

    return out


# -----------------------------------------------------------------------------
# 5. 모바일 보호, 차트 빌더, 스크리너 점수 & 차트모양 검색기 유틸
# -----------------------------------------------------------------------------
def inject_mobile_slider_longpress_guard() -> None:
    """모바일 터치 스크롤 시 슬라이더가 의도치 않게 움직이지 않도록 0.3초 길게 누르기 보호를 적용합니다."""
    components.html(
        """
        <script>
        (function() {
          const doc = window.parent && window.parent.document;
          if (!doc || doc.__lpSliderGuardInstalled) return;
          doc.__lpSliderGuardInstalled = true;

          let timer = null;
          let unlocked = false;
          let activeSlider = null;
          let startX = 0, startY = 0;

          function clearGuard() {
            if (timer) { clearTimeout(timer); timer = null; }
            if (activeSlider) { activeSlider.classList.remove("lp-slider-active"); }
            unlocked = false;
            activeSlider = null;
          }

          doc.addEventListener("pointerdown", function(e) {
            if (e.pointerType !== "touch") return;
            const slider = e.target.closest('[data-testid="stSlider"]');
            if (!slider) return;
            if (unlocked && activeSlider === slider) return;

            startX = e.clientX;
            startY = e.clientY;
            activeSlider = slider;
            e.stopPropagation();

            timer = setTimeout(function() {
              unlocked = true;
              if (activeSlider) activeSlider.classList.add("lp-slider-active");
              if (navigator.vibrate) { try { navigator.vibrate(25); } catch(_) {} }
            }, 300);
          }, true);

          doc.addEventListener("pointermove", function(e) {
            if (e.pointerType !== "touch" || !activeSlider) return;
            if (!unlocked) {
              if (Math.hypot(e.clientX - startX, e.clientY - startY) > 10) {
                clearGuard();
              }
              e.stopPropagation();
            }
          }, true);

          doc.addEventListener("pointerup", function(e) {
            if (e.pointerType === "touch") clearGuard();
          }, true);
          doc.addEventListener("pointercancel", function() { clearGuard(); }, true);
        })();
        </script>
        """,
        height=0,
        width=0,
    )


def render_chart(fig: go.Figure) -> None:
    """모바일 잠금/확대허용 상태에 맞춰 모든 Plotly 차트를 안전하게 렌더링합니다."""
    locked = bool(st.session_state.get("chart_zoom_lock", True))
    if locked:
        fig.update_xaxes(fixedrange=True)
        fig.update_yaxes(fixedrange=True)
        fig.update_layout(dragmode=False)
        cfg = {"displayModeBar": False, "scrollZoom": False, "doubleClick": "reset+autosize"}
    else:
        fig.update_xaxes(fixedrange=False)
        fig.update_yaxes(fixedrange=False)
        cfg = {"displayModeBar": True, "scrollZoom": False, "doubleClick": "reset+autosize"}
    st.plotly_chart(fig, use_container_width=True, config=cfg)


def build_regime_timeline_fig(kospi_df: pd.DataFrame, kosdaq_df: pd.DataFrame, days: int) -> go.Figure:
    """코스피·코스닥의 일별 시장 국면 변화를 색상 타임라인으로 시각화합니다."""
    fig = go.Figure()
    for row_idx, (label, df) in enumerate([("코스닥", kosdaq_df), ("코스피", kospi_df)]):
        if df is None or df.empty:
            continue
        sub = df.tail(days)
        colors = [REGIME_COLORS.get(r, "#94a3b8") for r in sub["Regime"]]
        hover = [f"{label} · {d.strftime('%Y-%m-%d')}<br>국면: {r}<br>종가: {c:,.2f}" for d, r, c in zip(sub.index, sub["Regime"], sub["Close"])]
        fig.add_trace(
            go.Bar(
                x=sub.index,
                y=[0.78] * len(sub),
                base=[row_idx] * len(sub),
                marker=dict(color=colors, line=dict(width=0)),
                hovertext=hover,
                hoverinfo="text",
                showlegend=False,
            )
        )
    fig.update_layout(
        height=135,
        barmode="overlay",
        bargap=0.0,
        margin=dict(l=12, r=12, t=8, b=24),
        plot_bgcolor="#ffffff",
        paper_bgcolor="#ffffff",
        yaxis=dict(tickvals=[0.39, 1.39], ticktext=["코스닥", "코스피"], range=[-0.05, 1.95], showgrid=False),
        xaxis=dict(showgrid=False),
    )
    return fig


def build_index_chart(df: pd.DataFrame, title: str, days: int) -> go.Figure:
    """지수/선물 종가 및 20EMA · 50SMA · 150SMA 추세 차트를 생성합니다."""
    sub = df.tail(days)
    fig = go.Figure()
    fig.add_trace(go.Scatter(x=sub.index, y=sub["Close"], name="종가", line=dict(color="#191f28", width=2.2)))
    if "EMA20" in sub.columns:
        fig.add_trace(go.Scatter(x=sub.index, y=sub["EMA20"], name="20EMA", line=dict(color="#10b981", width=1.3)))
    if "SMA50" in sub.columns:
        fig.add_trace(go.Scatter(x=sub.index, y=sub["SMA50"], name="50SMA", line=dict(color="#3b82f6", width=1.3)))
    if "SMA150" in sub.columns:
        fig.add_trace(go.Scatter(x=sub.index, y=sub["SMA150"], name="150SMA", line=dict(color="#ef4444", width=1.3, dash="dot")))
    fig.update_layout(
        title=dict(text=title, font=dict(size=14, color="#191f28")),
        height=310,
        margin=dict(l=10, r=10, t=36, b=20),
        plot_bgcolor="#ffffff",
        paper_bgcolor="#ffffff",
        legend=dict(orientation="h", yanchor="bottom", y=1.01, xanchor="right", x=1),
        yaxis=dict(showgrid=True, gridcolor="#f1f5f9"),
        xaxis=dict(showgrid=False),
    )
    return fig


def build_breadth_chart(breadth_pct: pd.Series, days: int) -> go.Figure:
    """분석 대상 종목 중 50일 이동평균선 상회 비율(%) 추이 차트를 생성합니다."""
    sub = breadth_pct.tail(days)
    fig = go.Figure()
    fig.add_trace(
        go.Scatter(
            x=sub.index,
            y=sub.values,
            name="50일선 상회 비율(%)",
            line=dict(color="#4f46e5", width=2.2),
            fill="tozeroy",
            fillcolor="rgba(79, 70, 229, 0.08)",
        )
    )
    fig.add_hline(y=80, line_dash="dash", line_color="#e11d48", annotation_text="과열 (80%)")
    fig.add_hline(y=20, line_dash="dash", line_color="#2563eb", annotation_text="과매도 (20%)")
    fig.update_layout(
        title=dict(text="시장 체력 (50일선 상회 종목 비율 %)", font=dict(size=14, color="#191f28")),
        height=310,
        margin=dict(l=10, r=10, t=36, b=20),
        plot_bgcolor="#ffffff",
        paper_bgcolor="#ffffff",
        yaxis=dict(range=[0, 100], showgrid=True, gridcolor="#f1f5f9"),
        xaxis=dict(showgrid=False),
    )
    return fig


def build_stock_candle_chart(df: pd.DataFrame, title: str, days: int = 120, buy2_mode: bool = False) -> go.Figure:
    """개별 종목 일봉 캔들차트(일반: 20EMA/50/150SMA, 매수2국면: 5/14/20/60/240일선)와 거래량을 생성합니다."""
    sub = df.tail(days).copy()
    x_labels = [d.strftime("%y-%m-%d") for d in sub.index]
    vol_colors = ["#e11d48" if c >= o else "#2563eb" for o, c in zip(sub["Open"], sub["Close"])]

    fig = make_subplots(rows=2, cols=1, shared_xaxes=True, vertical_spacing=0.04, row_heights=[0.74, 0.26])
    fig.add_trace(
        go.Candlestick(
            x=x_labels,
            open=sub["Open"],
            high=sub["High"],
            low=sub["Low"],
            close=sub["Close"],
            increasing_line_color="#e11d48",
            increasing_fillcolor="#e11d48",
            decreasing_line_color="#2563eb",
            decreasing_fillcolor="#2563eb",
            name="일봉",
            showlegend=False,
        ),
        row=1,
        col=1,
    )
    if buy2_mode:
        if "SMA5" in sub.columns:
            fig.add_trace(go.Scatter(x=x_labels, y=sub["SMA5"], name="5일선", line=dict(color="#ef4444", width=1.8)), row=1, col=1)
        if "SMA14" in sub.columns:
            fig.add_trace(go.Scatter(x=x_labels, y=sub["SMA14"], name="14일선", line=dict(color="#10b981", width=1.3, dash="dot")), row=1, col=1)
        if "SMA20" in sub.columns:
            fig.add_trace(go.Scatter(x=x_labels, y=sub["SMA20"], name="20일선", line=dict(color="#111827", width=2.0)), row=1, col=1)
        if "SMA60" in sub.columns:
            fig.add_trace(go.Scatter(x=x_labels, y=sub["SMA60"], name="60일선", line=dict(color="#2563eb", width=1.5)), row=1, col=1)
        if "SMA240" in sub.columns and sub["SMA240"].notna().any():
            fig.add_trace(go.Scatter(x=x_labels, y=sub["SMA240"], name="240일선", line=dict(color="#7c2d12", width=1.4)), row=1, col=1)
    else:
        if "EMA20" in sub.columns:
            fig.add_trace(go.Scatter(x=x_labels, y=sub["EMA20"], name="20EMA", line=dict(color="#10b981", width=1.2)), row=1, col=1)
        if "SMA50" in sub.columns:
            fig.add_trace(go.Scatter(x=x_labels, y=sub["SMA50"], name="50SMA", line=dict(color="#3b82f6", width=1.2)), row=1, col=1)
        if "SMA150" in sub.columns:
            fig.add_trace(go.Scatter(x=x_labels, y=sub["SMA150"], name="150SMA", line=dict(color="#f59e0b", width=1.2)), row=1, col=1)

    fig.add_trace(go.Bar(x=x_labels, y=sub["Volume"], marker_color=vol_colors, name="거래량", showlegend=False), row=2, col=1)

    tick_step = max(1, len(x_labels) // 6)
    fig.update_layout(
        title=dict(text=title, font=dict(size=13, color="#191f28")),
        height=330,
        margin=dict(l=8, r=8, t=34, b=20),
        plot_bgcolor="#ffffff",
        paper_bgcolor="#ffffff",
        xaxis_rangeslider_visible=False,
        legend=dict(orientation="h", yanchor="bottom", y=1.01, xanchor="right", x=1, font=dict(size=10)),
    )
    fig.update_xaxes(type="category", nticks=6, tickvals=x_labels[::tick_step], showgrid=False)
    fig.update_yaxes(showgrid=True, gridcolor="#f1f5f9")
    return fig


def score_strategies(
    df: pd.DataFrame,
    strategy: str,
    min_rs: int,
    max_pullback: float,
    strict_filter: bool = True,
) -> pd.DataFrame:
    """매수2국면 및 3대 전설적 트레이더 전략별 매칭률(%)을 계산하고 필터링합니다."""
    if df.empty:
        return df.copy()
    out = df.copy()
    scores = []

    for _, r in out.iterrows():
        rs = float(r["RS"])
        from_high = float(r["52주고점괴리(%)"])
        from_low = float(r["52주저점대비(%)"])
        vcp = float(r["최근수축폭(%)"])
        adr = float(r["ADR(%)"])
        ret3m = float(r["3개월수익(%)"])

        if "매수2국면" in strategy:
            min_gap = float(r.get("최근최소이격(%)", 99.0))
            ma20_up = bool(r.get("세력선상승", False))
            no_dead = bool(r.get("데드미발생", False))
            hit14 = bool(r.get("힛트선지지", False))
            life5_up = bool(r.get("생명선반등", False))
            vol_sig = bool(r.get("매수2거래량", False))
            ma2060 = bool(r.get("2060정배열", False))
            base240 = bool(r.get("기준선상회", False))
            wk_buy2 = bool(r.get("주봉2국면", False))

            # PDF 매수2국면 6대 핵심 조건 채점
            near_support_sc = (
                1.0
                if (hit14 or (-0.7 <= min_gap <= min(4.0, max_pullback)))
                else (0.6 if (-0.7 <= min_gap <= max_pullback) else 0.0)
            )
            checks = [
                1.0 if ma20_up else 0.0,                                      # 1) 세력선(20일선) 상승각 유지
                1.0 if no_dead else 0.0,                                      # 2) 생명선(5일선)-세력선(20일선) 데드크로스 미발생
                near_support_sc,                                              # 3) 14일 힛트선 / 20일 세력선 직전 지지·근접
                1.0 if life5_up else 0.2,                                     # 4) 생명선(5일선) 돌파·안착 및 상승각 전환
                1.0 if vol_sig else 0.3,                                      # 5) 조정 시 거래량 감소 -> 반등 거래량 전환
                1.0 if (ma2060 and base240) else (0.5 if (ma2060 or base240) else 0.0),  # 6) 수급선(60)·기준선(240) 지지
                1.0 if (wk_buy2 and rs >= min_rs) else (0.6 if (wk_buy2 or rs >= min_rs) else 0.0),  # 7) 주봉2국면 & 선도주 RS
            ]
        elif "오닐" in strategy:
            checks = [
                1.0 if from_low >= 30 else (0.5 if from_low >= 20 else 0.0),
                1.0 if from_high <= max_pullback else (0.4 if from_high <= max_pullback + 8 else 0.0),
                1.0 if vcp <= 15 else (0.5 if vcp <= 22 else 0.0),
                1.0 if bool(r["거래량감소"]) else 0.3,
                1.0 if rs >= min_rs else (0.5 if rs >= min_rs - 8 else 0.0),
            ]
        elif "미너비니" in strategy:
            checks = [
                1.0 if bool(r["정배열"]) else 0.0,
                1.0 if bool(r["200일상승"]) else 0.3,
                1.0 if from_low >= 30 else (0.5 if from_low >= 20 else 0.0),
                1.0 if from_high <= max_pullback else 0.3,
                1.0 if vcp <= min(12.0, max_pullback) else (0.5 if vcp <= 16 else 0.0),
                1.0 if rs >= min_rs else (0.5 if rs >= min_rs - 8 else 0.0),
            ]
        else:
            checks = [
                1.0 if ret3m >= 25 else (0.5 if ret3m >= 15 else 0.0),
                1.0 if adr >= 3.5 else (0.5 if adr >= 2.5 else 0.0),
                1.0 if bool(r["EMA지지"]) else 0.2,
                1.0 if vcp <= max_pullback else (0.5 if vcp <= max_pullback + 6 else 0.0),
                1.0 if rs >= min_rs else (0.5 if rs >= min_rs - 8 else 0.0),
            ]
        scores.append(int(round((sum(checks) / len(checks)) * 100)))

    out["매칭률(%)"] = scores
    if strict_filter:
        if "매수2국면" in strategy:
            out = out[
                (out["세력선상승"] == True)
                & (out["데드미발생"] == True)
                & (out["최근최소이격(%)"] <= max_pullback)
                & (out["RS"] >= min_rs)
            ]
        elif "쿨라메기" in strategy:
            out = out[(out["RS"] >= min_rs) & (out["최근수축폭(%)"] <= max_pullback)]
        else:
            out = out[(out["RS"] >= min_rs) & (out["52주고점괴리(%)"] <= max_pullback)]

    return out.sort_values(by=["매칭률(%)", "RS"], ascending=[False, False])


SHAPE_PRESETS = {
    "상승 후 눌림목 (N자)": [0.15, 0.35, 0.70, 0.85, 0.55, 0.50, 0.72, 0.90],
    "쌍바닥 (W자 반등)": [0.80, 0.35, 0.15, 0.55, 0.45, 0.18, 0.62, 0.88],
    "컵 위드 핸들": [0.80, 0.42, 0.20, 0.25, 0.55, 0.78, 0.66, 0.92],
    "박스권 횡보 후 돌파": [0.25, 0.32, 0.24, 0.30, 0.26, 0.34, 0.65, 0.92],
    "급락 후 V자 반등": [0.88, 0.60, 0.32, 0.12, 0.35, 0.62, 0.80, 0.92],
    "역헤드앤숄더": [0.72, 0.42, 0.62, 0.15, 0.62, 0.45, 0.70, 0.92],
}


def interpolate_pattern(points: list[float], length: int) -> np.ndarray:
    """8개 제어점을 거래일 길이(length)에 맞춰 선형 보간합니다."""
    x_old = np.linspace(0.0, 1.0, len(points))
    x_new = np.linspace(0.0, 1.0, max(2, int(length)))
    return np.interp(x_new, x_old, np.array(points, dtype=float))


def pearson_similarity(a: np.ndarray, b: np.ndarray) -> float:
    """두 시계열의 피어슨 상관계수를 0~100 유사도 점수로 환산합니다."""
    if len(a) != len(b) or len(a) < 2:
        return 0.0
    da = a - np.mean(a)
    db = b - np.mean(b)
    denom = float(np.linalg.norm(da) * np.linalg.norm(db))
    if denom < 1e-12:
        return 0.0
    corr = float(np.dot(da, db) / denom)
    return float(np.clip(((corr + 1.0) / 2.0) * 100.0, 0.0, 100.0))


def cosine_similarity(a: np.ndarray, b: np.ndarray) -> float:
    """두 거래대금 벡터의 코사인 유사도를 0~100 점수로 환산합니다."""
    if len(a) != len(b) or len(a) == 0:
        return 0.0
    denom = float(np.linalg.norm(a) * np.linalg.norm(b))
    if denom < 1e-12:
        return 0.0
    sim = float(np.dot(a, b) / denom)
    return float(np.clip(sim * 100.0, 0.0, 100.0))


def build_shape_match_chart(
    df: pd.DataFrame,
    start_idx: int,
    period: int,
    drawn_norm: np.ndarray,
    title: str,
    future_days: int = 0,
) -> go.Figure:
    """차트모양 검색기 매칭 종목의 실제 주가, 그린 패턴 점선, 이후 수익 궤적을 그립니다."""
    end_idx = min(len(df), start_idx + period + future_days)
    seg = df.iloc[start_idx:end_idx]
    closes = seg["Close"].values.astype(float)
    x_dates = [d.strftime("%y.%m.%d") for d in seg.index]

    match_closes = closes[:period]
    c_min, c_max = float(match_closes.min()), float(match_closes.max())
    pattern_scaled = c_min + drawn_norm[: len(match_closes)] * max(1.0, c_max - c_min)

    fig = go.Figure()
    fig.add_trace(
        go.Scatter(
            x=x_dates[: len(match_closes)],
            y=pattern_scaled,
            name="그린 패턴",
            line=dict(color="#94a3b8", width=1.5, dash="dot"),
            showlegend=False,
        )
    )
    fig.add_trace(
        go.Scatter(
            x=x_dates[: len(match_closes)],
            y=match_closes,
            name="매칭 구간",
            line=dict(color="#d97706", width=2.2),
            showlegend=False,
        )
    )

    if future_days > 0 and len(closes) > period:
        fut_x = x_dates[period - 1 :]
        fut_y = closes[period - 1 :]
        fut_col = "#e11d48" if fut_y[-1] >= fut_y[0] else "#2563eb"
        fig.add_trace(
            go.Scatter(
                x=fut_x,
                y=fut_y,
                name="이후 흐름",
                line=dict(color=fut_col, width=2.2),
                showlegend=False,
            )
        )
        fig.add_vline(x=x_dates[period - 1], line_dash="dash", line_color="#64748b", line_width=1)

    tick_step = max(1, len(x_dates) // 4)
    fig.update_layout(
        title=dict(text=title, font=dict(size=12, color="#191f28")),
        height=230,
        margin=dict(l=8, r=8, t=30, b=20),
        plot_bgcolor="#f8fafc",
        paper_bgcolor="#ffffff",
        xaxis=dict(type="category", tickvals=x_dates[::tick_step], showgrid=False),
        yaxis=dict(showgrid=True, gridcolor="#e5e8eb"),
    )
    return fig


# -----------------------------------------------------------------------------
# 6. 메인 앱 실행 & 상단 내비게이션 (관리자 로그인 🔒)
# -----------------------------------------------------------------------------
inject_mobile_slider_longpress_guard()

if "view" not in st.session_state:
    st.session_state["view"] = "시장 상황"
if "is_unlocked" not in st.session_state:
    st.session_state["is_unlocked"] = False
if "research_memo" not in st.session_state:
    st.session_state["research_memo"] = "오늘 시장 주도주 및 매매 복기 메모를 자유롭게 기록하세요."
if "chart_zoom_lock" not in st.session_state:
    st.session_state["chart_zoom_lock"] = True
if "scr_slider_lock" not in st.session_state:
    st.session_state["scr_slider_lock"] = True
if "shape_slider_lock" not in st.session_state:
    st.session_state["shape_slider_lock"] = True
if "kw_use_api" not in st.session_state:
    app_k, sec_k, _ = get_kiwoom_config()
    st.session_state["kw_use_api"] = bool(app_k and sec_k)

kw_appkey, kw_secretkey, kw_env = get_kiwoom_config()
kw_token = ""
kw_token_err = ""
if st.session_state.get("kw_use_api", False) and kw_appkey and kw_secretkey:
    kw_token, kw_token_err = kiwoom_issue_token(kw_appkey, kw_secretkey, kw_env)

idx_refresh_slot, univ_refresh_slot = get_refresh_slots()

with st.spinner("KRX 실제 지수·선물 및 코스피 200 + 코스닥 200(총 400종목) 데이터를 불러오는 중입니다... (최초 1회 약 25~40초 소요)"):
    idx_data = load_index_data(idx_refresh_slot)
    intraday_data = load_intraday_index_data(idx_refresh_slot)
    fut_data = load_futures_data(idx_refresh_slot)
    hist_map, universe_df, breadth_pct, universe_source = load_krx_universe_data(
        univ_refresh_slot,
        use_kiwoom=bool(st.session_state.get("kw_use_api", False) and kw_token),
        kw_token=kw_token,
        kw_env=kw_env,
    )

kospi_df = idx_data.get("KOSPI", pd.DataFrame())
kosdaq_df = idx_data.get("KOSDAQ", pd.DataFrame())
latest_date = kospi_df.index[-1].strftime("%Y-%m-%d") if not kospi_df.empty else datetime.now(KST).strftime("%Y-%m-%d")
n_kospi = int((universe_df["시장"] == "KOSPI").sum()) if not universe_df.empty else 0
n_kosdaq = int((universe_df["시장"] == "KOSDAQ").sum()) if not universe_df.empty else 0
slot_date, slot_time = idx_refresh_slot.split("_")

st.markdown(
    f'<div class="main-title">바코드 지그미니!! '
    f'<a class="blog-link" href="{BLOG_URL}" target="_blank" rel="noopener noreferrer">{BLOG_LABEL} ↗</a>'
    f'<span class="sub-meta">{slot_date} {slot_time} 기준 (정기 갱신: 09:10 · 12:00 · 15:00 · 15:30 · 18:00 · 20:05) · {universe_source} · 분석 대상 {len(universe_df)}종목 (코스피 {n_kospi} / 코스닥 {n_kosdaq})</span></div>',
    unsafe_allow_html=True,
)

nav_cols = st.columns([0.8, 1.1, 0.95, 0.85, 1.35, 1.15, 0.85, 0.75, 1.55])

with nav_cols[0]:
    if st.button("🏠 홈", key="nav_home", type="secondary", use_container_width=True, help="첫 화면(시장 상황)으로 이동"):
        st.session_state["view"] = "시장 상황"
        st.rerun()

views = ["시장 상황", "스크리너", "차트북", "차트모양 검색기", "엑셀 내보내기", "연구"]
for col, v_name in zip(nav_cols[1:7], views):
    btn_type = "primary" if st.session_state["view"] == v_name else "secondary"
    if col.button(v_name, key=f"nav_{v_name}", type=btn_type, use_container_width=True):
        st.session_state["view"] = v_name
        st.rerun()

with nav_cols[7]:
    lock_icon = "🔓" if st.session_state["is_unlocked"] else "🔒"
    with st.popover(lock_icon, use_container_width=True):
        if st.session_state["is_unlocked"]:
            st.success("관리자 로그인 상태입니다.")
            if st.button("🔒 관리자 로그아웃", key="pop_admin_logout", use_container_width=True):
                st.session_state["is_unlocked"] = False
                st.rerun()
        else:
            st.markdown("**관리자 로그인**")
            admin_pw = get_admin_password()
            if not admin_pw:
                st.error("Streamlit Secrets에 `ADMIN_PASSWORD`를 등록해 주세요.")
            else:
                with st.form("popover_admin_login_form", clear_on_submit=True):
                    pw_input = st.text_input("관리자 번호", type="password", placeholder="비밀번호 입력", label_visibility="collapsed")
                    if st.form_submit_button("로그인", type="primary", use_container_width=True):
                        if pw_input == admin_pw:
                            st.session_state["is_unlocked"] = True
                            st.rerun()
                        else:
                            st.error("비밀번호가 일치하지 않습니다.")

with nav_cols[8]:
    z_label = "📱 차트 잠금중" if st.session_state["chart_zoom_lock"] else "🔍 차트 확대허용"
    z_help = "잠금 시 모바일 스크롤 중 오작동 확대를 막습니다. 확대 허용 시 두 번 터치 또는 🏠 버튼으로 초기화됩니다."
    if st.button(z_label, key="nav_zoom_lock", type="secondary", use_container_width=True, help=z_help):
        st.session_state["chart_zoom_lock"] = not st.session_state["chart_zoom_lock"]
        st.rerun()

st.markdown("<hr style='margin: 10px 0 20px 0; border-color: #eceff3;'/>", unsafe_allow_html=True)

# -----------------------------------------------------------------------------
# VIEW 1: 시장 상황
# -----------------------------------------------------------------------------
if st.session_state["view"] == "시장 상황":
    st.markdown(f"#### 지금 시장 <span style='font-size:0.9rem; color:#6b7280; font-weight:500;'>{latest_date} 기준</span>", unsafe_allow_html=True)

    def render_index_block(name: str, df: pd.DataFrame, intraday: dict | None, uid: str) -> str:
        if df.empty or len(df) < 2:
            return f"<div><b>{name}</b> 데이터를 불러오지 못했습니다.</div>"
        last = df.iloc[-1]
        prev = df.iloc[-2]
        price = float(last["Close"])
        prev_c = float(prev["Close"])
        diff = price - prev_c
        pct = (diff / max(1.0, prev_c)) * 100
        regime = last["Regime"]
        streak = count_consecutive_regime(df["Regime"])
        badge_col = REGIME_COLORS.get(regime, "#64748b")
        pct_cls = "idx-up" if pct >= 0 else "idx-down"
        sign = "+" if pct >= 0 else ""
        arrow = "▲" if diff >= 0 else "▼"

        pos20 = "위" if price >= last["EMA20"] else "아래"
        pos50 = "위" if price >= last["SMA50"] else "아래"
        pos150 = "위" if price >= last["SMA150"] else "아래"
        dist_cnt = int(df["DistDay"].tail(15).sum())
        high_1y = float(df["High"].tail(250).max())
        dd_1y = ((price - high_1y) / max(1.0, high_1y)) * 100

        # 오늘의 장중 분봉 차트 SVG 생성 (분봉 미수신 시 최근 15거래일 흐름으로 자동 대체)
        if intraday and len(intraday.get("prices", [])) >= 2:
            spark_svg = build_intraday_sparkline_svg(intraday["prices"], float(intraday.get("prev_close", prev_c)), uid)
            spark_cap = "오늘 장중 흐름"
        else:
            fallback_p = df["Close"].tail(15).astype(float).tolist()
            spark_svg = build_intraday_sparkline_svg(fallback_p, prev_c, uid)
            spark_cap = "최근 흐름"

        return f"""
        <div>
          <div style="display:flex; align-items:center; justify-content:space-between; gap:8px;">
            <span class="idx-label">{name}</span>
            <div>
              <span class="regime-badge" style="background:{badge_col};">{regime}</span>
              <span style="font-size:0.82rem; color:#6b7280; margin-left:4px;">{streak}거래일째</span>
            </div>
          </div>
          <div style="display:flex; align-items:center; justify-content:space-between; gap:10px; margin-top:8px;">
            <div>
              <span class="idx-price">{price:,.2f}</span>
              <div class="{pct_cls}" style="margin-top:2px;">{sign}{pct:.2f}% {arrow} {abs(diff):,.2f}</div>
            </div>
            <div style="display:flex; flex-direction:column; align-items:flex-end; flex-shrink:0;">
              {spark_svg}
              <span style="font-size:0.7rem; color:#94a3b8; margin-top:2px;">{spark_cap}</span>
            </div>
          </div>
          <div class="ma-desc">종가가 20EMA {pos20} · 50SMA {pos50} · 150SMA {pos150}</div>
          <div class="dist-pill">분산일 {dist_cnt}번 (최근 15거래일) · 1년 고점 {dd_1y:.1f}%</div>
        </div>
        """

    c1, c2 = st.columns(2)
    with c1:
        st.markdown(f'<div class="market-card">{render_index_block("코스피", kospi_df, intraday_data.get("KOSPI"), "kp")}</div>', unsafe_allow_html=True)
    with c2:
        st.markdown(f'<div class="market-card">{render_index_block("코스닥", kosdaq_df, intraday_data.get("KOSDAQ"), "kq")}</div>', unsafe_allow_html=True)

    st.markdown("#### 선물 현황 <span style='font-size:0.9rem; color:#6b7280; font-weight:500;'>코스피200 · 코스닥150</span>", unsafe_allow_html=True)

    def render_futures_block(item: dict | None, fallback_label: str) -> str:
        """코스피200·코스닥150 선물 현황 카드 HTML을 생성합니다."""
        if not item or item.get("df") is None or item["df"].empty:
            return f"<div><b>{fallback_label}</b> 데이터를 불러오지 못했습니다.</div>"
        df = item["df"]
        last = df.iloc[-1]
        price = float(item["price"])
        diff = float(item["diff"])
        pct = float(item["pct"])
        basis = float(item["basis"])
        regime = str(last["Regime"])
        badge_col = REGIME_COLORS.get(regime, "#64748b")
        pct_cls = "idx-up" if pct >= 0 else "idx-down"
        sign = "+" if pct >= 0 else ""
        arrow = "▲" if diff >= 0 else "▼"
        basis_sign = "+" if basis >= 0 else ""
        basis_state = "콘탱고" if basis >= 0 else "백워데이션"
        pos20 = "위" if float(last["Close"]) >= float(last["EMA20"]) else "아래"
        pos50 = "위" if float(last["Close"]) >= float(last["SMA50"]) else "아래"
        high_1y = float(df["High"].tail(250).max())
        dd_1y = ((float(last["Close"]) - high_1y) / max(1.0, high_1y)) * 100

        return f"""
        <div>
          <div style="display:flex; align-items:center; justify-content:space-between;">
            <div>
              <span class="idx-label">{item['label']}</span>
              <span style="font-size:0.78rem; color:#6b7280; margin-left:6px;">{item['contract']}</span>
            </div>
            <span class="regime-badge" style="background:{badge_col};">{regime}</span>
          </div>
          <div style="margin-top:6px;">
            <span class="idx-price">{price:,.2f}</span>
            <span class="{pct_cls}">{arrow} {abs(diff):,.2f} ({sign}{pct:.2f}%)</span>
          </div>
          <div class="ma-desc">20EMA {pos20} · 50SMA {pos50} · 1년 고점 대비 {dd_1y:.1f}%</div>
          <div class="dist-pill">베이시스 {basis_sign}{basis:.2f} ({basis_state})</div>
        </div>
        """

    fc1, fc2 = st.columns(2)
    with fc1:
        st.markdown(f'<div class="market-card">{render_futures_block(fut_data.get("KOSPI200"), "코스피200 선물")}</div>', unsafe_allow_html=True)
    with fc2:
        st.markdown(f'<div class="market-card">{render_futures_block(fut_data.get("KOSDAQ150"), "코스닥150 선물")}</div>', unsafe_allow_html=True)

    st.markdown("#### 흐름")
    period_label = st.selectbox("기간 선택", ["최근 1년", "최근 6개월", "최근 3개월"], label_visibility="collapsed", index=0)
    days_map = {"최근 1년": 250, "최근 6개월": 125, "최근 3개월": 60}
    days = days_map[period_label]

    legend_html = "".join(
        f'<span class="legend-chip" style="background:{REGIME_COLORS[r]};">{r}</span>' for r in REGIME_ORDER
    )
    st.markdown(f'<div class="regime-legend"><strong>국면:</strong> {legend_html}</div>', unsafe_allow_html=True)

    render_chart(build_regime_timeline_fig(kospi_df, kosdaq_df, days))

    ch1, ch2 = st.columns(2)
    with ch1:
        target_idx = st.radio("지수 차트 선택", ["코스피", "코스닥", "코스피200 선물", "코스닥150 선물"], horizontal=True, label_visibility="collapsed")
        if target_idx == "코스피":
            df_sel = kospi_df
        elif target_idx == "코스닥":
            df_sel = kosdaq_df
        elif target_idx == "코스피200 선물":
            df_sel = fut_data.get("KOSPI200", {}).get("df", pd.DataFrame())
        else:
            df_sel = fut_data.get("KOSDAQ150", {}).get("df", pd.DataFrame())
        if not df_sel.empty:
            render_chart(build_index_chart(df_sel, f"{target_idx} 추세 및 이동평균선", days))
    with ch2:
        st.write("")
        st.write("")
        if not breadth_pct.empty:
            render_chart(build_breadth_chart(breadth_pct, days))

# -----------------------------------------------------------------------------
# VIEW 2: 스크리너
# -----------------------------------------------------------------------------
elif st.session_state["view"] == "스크리너":
    scr_h1, scr_h2 = st.columns([3.2, 1.5])
    with scr_h1:
        st.markdown("#### 🔍 KRX 실시간 스크리너 (3대 트레이더 · 매수2국면)")
    with scr_h2:
        scr_lock_lbl = "🔒 조건 슬라이더 잠금중" if st.session_state["scr_slider_lock"] else "🔓 조건 슬라이더 조절가능"
        if st.button(
            scr_lock_lbl,
            key="btn_scr_slider_lock",
            type="secondary" if st.session_state["scr_slider_lock"] else "primary",
            use_container_width=True,
            help="모바일 스크롤 중 RS 강도·괴리/수축 슬라이더가 실수로 움직이지 않도록 잠급니다.",
        ):
            st.session_state["scr_slider_lock"] = not st.session_state["scr_slider_lock"]
            st.rerun()

    f1, f2, f3, f4 = st.columns([2.2, 1.2, 1.2, 1.4])
    with f1:
        strategy = st.selectbox(
            "전략 선택",
            [
                "윌리엄 오닐 (컵 위드 핸들)",
                "마크 미너비니 (트렌드 & VCP)",
                "크리스티안 쿨라메기 (브레이크아웃)",
                "매수2국면",
            ],
        )
    is_buy2 = strategy == "매수2국면"
    with f2:
        min_rs = st.slider("최소 RS 강도", 30, 95, 60 if is_buy2 else 70, disabled=st.session_state["scr_slider_lock"])
    with f3:
        pullback_label = "최대 5-20일 이격폭 (%)" if is_buy2 else "최대 고점 괴리/수축 (%)"
        max_pullback = st.slider(
            pullback_label,
            1 if is_buy2 else 5,
            15 if is_buy2 else 50,
            6 if is_buy2 else 20,
            disabled=st.session_state["scr_slider_lock"],
        )
    with f4:
        search_q = st.text_input("종목명 / 섹터 검색", placeholder="예: 삼성전자, 방산")

    if is_buy2 and not st.session_state.get("is_unlocked", False):
        st.info("🔒 **매수2국면** 전략은 비밀번호 인증 후 확인할 수 있습니다. (상단 `🔒` 버튼 또는 아래에서 로그인하세요)")
        admin_pw = get_admin_password()
        if not admin_pw:
            st.error("비밀번호가 설정되어 있지 않습니다. Streamlit Cloud의 Settings → Secrets에 `ADMIN_PASSWORD`를 등록해 주세요.")
        else:
            pw_col1, _ = st.columns([1.4, 2.6])
            with pw_col1:
                with st.form("scr_buy2_login_form", clear_on_submit=True):
                    pw_try = st.text_input("비밀번호 입력", type="password", placeholder="관리자 번호를 입력하세요")
                    if st.form_submit_button("🔓 매수2국면 열기", type="primary", use_container_width=True):
                        if pw_try == admin_pw:
                            st.session_state["is_unlocked"] = True
                            st.rerun()
                        else:
                            st.error("비밀번호가 일치하지 않습니다.")
    else:
        opt1, opt2 = st.columns([2, 3])
        with opt1:
            strict_filter = st.checkbox("슬라이더 조건 충족 종목만 필터링", value=True)

        scored = score_strategies(universe_df, strategy, min_rs, float(max_pullback), strict_filter=strict_filter)
        if search_q.strip():
            q = search_q.strip().lower()
            scored = scored[
                scored["종목명"].str.lower().str.contains(q)
                | scored["코드"].str.contains(q)
                | scored["섹터"].str.lower().str.contains(q)
            ]

        with opt2:
            st.caption(f"조건 충족: **{len(scored)}종목** (전체 {len(universe_df)}종목 중 · 기준일 {latest_date})")

        if scored.empty:
            st.warning("현재 슬라이더 조건을 만족하는 종목이 없습니다. '최소 RS 강도'를 낮추거나 최대 이격/괴리(%)를 높여 보세요.")
        else:
            if is_buy2:
                disp_cols = [
                    "코드", "종목명", "시장", "섹터", "현재가", "등락률(%)",
                    "매칭률(%)", "매수2국면유형", "매수발생일", "매수가격",
                    "5-20이격(%)", "주봉2국면", "RS", "20일거래대금(억)",
                ]
            else:
                disp_cols = [
                    "코드", "종목명", "시장", "섹터", "시총(조)", "현재가", "등락률(%)",
                    "매칭률(%)", "RS", "52주고점괴리(%)", "최근수축폭(%)", "ADR(%)", "20일거래대금(억)",
                ]
            st.dataframe(
                scored[disp_cols],
                use_container_width=True,
                hide_index=True,
            )

            chart_view_mode = st.radio(
                "차트 보기 방식",
                ["1개 상세 보기", "상위 6개 모아보기", "상위 12개 모아보기", "상위 30개 모아보기"],
                horizontal=True,
                key="scr_chart_view_mode",
            )

            if chart_view_mode == "1개 상세 보기":
                pick_name = st.selectbox("차트 상세 보기 종목 선택", scored["종목명"].tolist())
                pick_row = scored.loc[scored["종목명"] == pick_name].iloc[0]
                pick_code = pick_row["코드"]
                if pick_code in hist_map:
                    b_date = str(pick_row.get("매수발생일", "-")) if is_buy2 else None
                    b_price = float(pick_row.get("매수가격", 0)) if is_buy2 else None
                    buy_tag = f" · 매수 {b_date} ({int(b_price):,}원)" if (is_buy2 and b_date and b_date != "-" and b_price) else ""
                    render_chart(
                        build_stock_candle_chart(
                            hist_map[pick_code],
                            f"{pick_name} ({pick_code}) 일봉 & 이동평균선{buy_tag}",
                            120,
                            buy2_mode=is_buy2,
                            buy_date=b_date,
                            buy_price=b_price,
                        )
                    )
            else:
                multi_n_map = {
                    "상위 6개 모아보기": 6,
                    "상위 12개 모아보기": 12,
                    "상위 30개 모아보기": 30,
                }
                multi_n = multi_n_map.get(chart_view_mode, 12)
                top_scored = scored.head(multi_n)
                st.caption(f"조건 충족 상위 **{len(top_scored)}종목** 일봉 차트 (매칭률 · RS 순)")
                m_cols = st.columns(2)
                for idx_m, (_, r) in enumerate(top_scored.iterrows()):
                    code = r["코드"]
                    if code not in hist_map:
                        continue
                    b_date = str(r.get("매수발생일", "-")) if is_buy2 else None
                    b_price = float(r.get("매수가격", 0)) if is_buy2 else None
                    extra_tag = ""
                    if is_buy2:
                        extra_tag = f" · {r['매수2국면유형']}"
                        if b_date and b_date != "-" and b_price:
                            extra_tag += f" · 매수 {b_date[2:]}({int(b_price):,}원)"
                    m_title = (
                        f"{r['종목명']} ({code}) · {r['현재가']:,}원 ({r['등락률(%)']:+.2f}%) "
                        f"· 매칭 {r['매칭률(%)']}% · RS {r['RS']}{extra_tag}"
                    )
                    with m_cols[idx_m % 2]:
                        render_chart(
                            build_stock_candle_chart(
                                hist_map[code],
                                m_title,
                                120,
                                buy2_mode=is_buy2,
                                buy_date=b_date,
                                buy_price=b_price,
                            )
                        )
                    )
            else:
                multi_n_map = {
                    "상위 6개 모아보기": 6,
                    "상위 12개 모아보기": 12,
                    "상위 30개 모아보기": 30,
                }
                multi_n = multi_n_map.get(chart_view_mode, 12)
                top_scored = scored.head(multi_n)
                st.caption(f"조건 충족 상위 **{len(top_scored)}종목** 일봉 차트 (매칭률 · RS 순)")
                m_cols = st.columns(2)
                for idx_m, (_, r) in enumerate(top_scored.iterrows()):
                    code = r["코드"]
                    if code not in hist_map:
                        continue
                    extra_tag = f" · {r['매수2국면유형']}" if is_buy2 else ""
                    m_title = (
                        f"{r['종목명']} ({code}) · {r['현재가']:,}원 ({r['등락률(%)']:+.2f}%) "
                        f"· 매칭 {r['매칭률(%)']}% · RS {r['RS']}{extra_tag}"
                    )
                    with m_cols[idx_m % 2]:
                        render_chart(build_stock_candle_chart(hist_map[code], m_title, 120, buy2_mode=is_buy2))
# -----------------------------------------------------------------------------
# VIEW 4: 차트모양 검색기
# -----------------------------------------------------------------------------
elif st.session_state["view"] == "차트모양 검색기":
    st.markdown(
        f"#### 🎨 차트모양 KRX 실시간 종목 검색기 <span style='font-size:0.88rem; color:#6b7280; font-weight:500;'>기준일 {latest_date} · 분석 대상 {len(universe_df)}종목 (코스피 {n_kospi} / 코스닥 {n_kosdaq})</span>",
        unsafe_allow_html=True,
    )

    left_sh, right_sh = st.columns([1.25, 1.0])
    with right_sh:
        preset_name = st.selectbox("시작 모양 (예시 패턴 선택)", list(SHAPE_PRESETS.keys()), index=0)
        sh_lock_lbl = (
            "🔒 기간·거래대금·변동폭 잠금중"
            if st.session_state["shape_slider_lock"]
            else "🔓 기간·거래대금·변동폭 조절가능"
        )
        if st.button(
            sh_lock_lbl,
            key="btn_shape_slider_lock",
            type="secondary" if st.session_state["shape_slider_lock"] else "primary",
            use_container_width=True,
            help="모바일 스크롤 중 기간·거래대금 무게·최소 변동폭 슬라이더가 실수로 움직이지 않도록 잠급니다.",
        ):
            st.session_state["shape_slider_lock"] = not st.session_state["shape_slider_lock"]
            st.rerun()

        period = st.slider(
            "기간 (거래일) — 선택한 모양이 며칠짜리인지",
            20,
            180,
            60,
            step=5,
            disabled=st.session_state["shape_slider_lock"],
        )
        vol_weight = st.slider(
            "거래대금 무게 (0이면 가격 모양만 비교)",
            0.0,
            1.0,
            0.35,
            step=0.05,
            disabled=st.session_state["shape_slider_lock"],
        )
        min_volat = st.slider(
            "기간 안 최소 변동폭 (%)",
            0,
            60,
            10,
            step=5,
            disabled=st.session_state["shape_slider_lock"],
        )
        mkt_opt = st.selectbox("시장 필터", ["전체", "KOSPI", "KOSDAQ"], index=0)
        do_hist = st.checkbox("과거 전체도 검색 (이후 +20/+60거래일 수익률 분석)", value=True)

    with left_sh:
        base_pts = SHAPE_PRESETS[preset_name]
        sh_cap_c1, sh_cap_c2 = st.columns([3.2, 1.3])
        with sh_cap_c1:
            st.caption("선택한 차트 패턴 미리보기 · 📱 모바일: 점을 **0.3초 이상 길게 누르면**(붉은 테두리) 움직입니다")
        with sh_cap_c2:
            lock_pts = st.checkbox("🔒 높이 완전 잠금", value=False, key="sh_lock_pts")
        pt_cols = st.columns(8)
        new_pts = []
        for idx_p in range(8):
            with pt_cols[idx_p]:
                val_p = st.slider(
                    f"P{idx_p + 1}",
                    0.05,
                    0.95,
                    float(base_pts[idx_p]),
                    step=0.05,
                    key=f"sh_pt_{preset_name}_{idx_p}",
                    label_visibility="collapsed",
                    disabled=lock_pts,
                )
                new_pts.append(val_p)

        preview_y = interpolate_pattern(new_pts, period)
        p_fig = go.Figure(
            go.Scatter(
                x=list(range(1, period + 1)),
                y=preview_y,
                mode="lines",
                line=dict(color="#d97706", width=3),
                fill="tozeroy",
                fillcolor="rgba(217, 119, 6, 0.08)",
            )
        )
        p_fig.update_layout(
            height=210,
            margin=dict(l=10, r=10, t=12, b=20),
            plot_bgcolor="#f8f9fb",
            paper_bgcolor="#ffffff",
            xaxis=dict(title="거래일 진행 (과거 → 오늘)", showgrid=False),
            yaxis=dict(range=[0, 1], showticklabels=False, showgrid=True, gridcolor="#eceff3"),
        )
        render_chart(p_fig)

    drawn_price = interpolate_pattern(new_pts, period)
    drawn_norm = (drawn_price - drawn_price.min()) / max(1e-9, drawn_price.max() - drawn_price.min())
    drawn_vol = np.linspace(0.3, 1.0, period)

    today_hits = []
    hist_hits = []

    for _, row in universe_df.iterrows():
        if mkt_opt != "전체" and row["시장"] != mkt_opt:
            continue
        code = row["코드"]
        df = hist_map.get(code)
        if df is None or len(df) < period + 2:
            continue

        closes = df["Close"].values.astype(float)
        tvals = (df["Close"].values * df["Volume"].values).astype(float) / 1e8

        s_today = len(closes) - period
        seg_p = closes[s_today:]
        volat = ((seg_p.max() - seg_p.min()) / max(1.0, seg_p.min())) * 100.0
        if volat >= min_volat:
            p_sc = pearson_similarity(drawn_price, seg_p)
            v_sc = cosine_similarity(drawn_vol, tvals[s_today:])
            score = (1.0 - vol_weight) * p_sc + vol_weight * v_sc
            today_hits.append({
                "code": code, "name": row["종목명"], "market": row["시장"],
                "start_idx": s_today, "score": score, "price": row["현재가"], "pct": row["등락률(%)"]
            })

        if do_hist and len(closes) > period + 65:
            max_s = len(closes) - period - 60
            best_h = None
            for s in range(0, max_s, 10):
                seg_hp = closes[s : s + period]
                h_volat = ((seg_hp.max() - seg_hp.min()) / max(1.0, seg_hp.min())) * 100.0
                if h_volat < min_volat:
                    continue
                p_sc = pearson_similarity(drawn_price, seg_hp)
                v_sc = cosine_similarity(drawn_vol, tvals[s : s + period])
                sc = (1.0 - vol_weight) * p_sc + vol_weight * v_sc
                if best_h is None or sc > best_h["score"]:
                    p_end = closes[s + period - 1]
                    ret20 = ((closes[s + period - 1 + 20] - p_end) / max(1.0, p_end)) * 100.0
                    ret60 = ((closes[s + period - 1 + 60] - p_end) / max(1.0, p_end)) * 100.0
                    best_h = {
                        "code": code, "name": row["종목명"], "start_idx": s,
                        "score": sc, "end_ym": df.index[s + period - 1].strftime("%y.%m"),
                        "ret20": ret20, "ret60": ret60
                    }
            if best_h:
                hist_hits.append(best_h)

    today_hits.sort(key=lambda x: x["score"], reverse=True)
    target_pool_cnt = len(universe_df) if mkt_opt == "전체" else (n_kospi if mkt_opt == "KOSPI" else n_kosdaq)
    st.markdown(f"##### 오늘({latest_date}) 비슷한 KRX 종목 (검색 대상 {target_pool_cnt}종목 중 조건 충족 {len(today_hits)}종목 · 상위 6개)")
    if not today_hits:
        st.info("조건에 맞는 종목이 없습니다. 최소 변동폭 조건을 낮춰보세요.")
    else:
        t_cols = st.columns(3)
        for idx_t, item in enumerate(today_hits[:6]):
            with t_cols[idx_t % 3]:
                t_title = f"{item['name']} · 유사도 {item['score']:.0f}% ({item['price']:,}원, {item['pct']:+.2f}%)"
                render_chart(
                    build_shape_match_chart(hist_map[item["code"]], item["start_idx"], period, drawn_norm, t_title, 0)
                )

    if do_hist:
        hist_hits.sort(key=lambda x: x["score"], reverse=True)
        top_hist = hist_hits[:6]
        st.markdown("##### 과거에 비슷했던 구간 & 그 뒤 흐름 (+30거래일 실제 궤적)")
        if top_hist:
            avg20 = float(np.mean([h["ret20"] for h in top_hist]))
            avg60 = float(np.mean([h["ret60"] for h in top_hist]))
            win_rate = float(np.mean([1 if h["ret20"] > 0 else 0 for h in top_hist]) * 100.0)
            m1, m2, m3 = st.columns(3)
            m1.metric("평균 +20거래일 수익률", f"{avg20:+.1f}%")
            m2.metric("상승 확률 (+20거래일 기준)", f"{win_rate:.0f}%")
            m3.metric("평균 +60거래일 수익률", f"{avg60:+.1f}%")

            h_cols = st.columns(3)
            for idx_h, item in enumerate(top_hist):
                with h_cols[idx_h % 3]:
                    h_title = f"{item['name']} ({item['end_ym']}) · {item['score']:.0f}% · +20일 {item['ret20']:+.1f}%"
                    render_chart(
                        build_shape_match_chart(hist_map[item["code"]], item["start_idx"], period, drawn_norm, h_title, 30)
                    )

# -----------------------------------------------------------------------------
# VIEW 5: 엑셀 내보내기
# -----------------------------------------------------------------------------
elif st.session_state["view"] == "엑셀 내보내기":
    st.markdown("#### 📥 KRX 전체 스크리닝 데이터 엑셀(.xlsx) 다운로드")
    st.write(f"기준일 **{latest_date}** 기준 KRX 주요 {len(universe_df)}개 종목의 주가, 등락률, RS, 52주 고/저점 괴리, ADR, 거래대금 데이터를 엑셀 파일로 저장합니다.")

    buy2_private_cols = [
        "세력선상승", "데드미발생", "5-20이격(%)", "최근최소이격(%)",
        "힛트선지지", "생명선반등", "매수2거래량", "2060정배열",
        "기준선상회", "주봉2국면", "매수2국면유형", "매수발생일", "매수가격",
    ]
    if st.session_state.get("is_unlocked", False):
        export_df = universe_df
    else:
        export_df = universe_df.drop(columns=[c for c in buy2_private_cols if c in universe_df.columns])

    buffer = io.BytesIO()
    with pd.ExcelWriter(buffer, engine="openpyxl") as writer:
        export_df.to_excel(writer, index=False, sheet_name="KRX_스크리닝")
        if not kospi_df.empty:
            kospi_df.tail(60).to_excel(writer, sheet_name="KOSPI_최근60일")
        if not kosdaq_df.empty:
            kosdaq_df.tail(60).to_excel(writer, sheet_name="KOSDAQ_최근60일")

    st.download_button(
        label=f"⬇️ KRX_추세추종_데이터_{latest_date}.xlsx 다운로드",
        data=buffer.getvalue(),
        file_name=f"KRX_추세추종_데이터_{latest_date}.xlsx",
        mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        type="primary",
    )
    st.dataframe(export_df, use_container_width=True, hide_index=True)

# -----------------------------------------------------------------------------
# VIEW 6: 🔑 키움증권 공식 REST API 연동 & 사이트 잠금 · 연구 노트
# -----------------------------------------------------------------------------
# VIEW 6: 연구 (관리자 로그인 후 키움증권 공식 REST API 연동 · 연구 노트 · 캐시 관리)
# -----------------------------------------------------------------------------
elif st.session_state["view"] == "연구":
    if not st.session_state.get("is_unlocked", False):
        st.markdown("#### 🔒 연구 (관리자 전용)")
        st.info("우측 상단 **`🔒`** 버튼 또는 아래 입력창에서 관리자 로그인 번호를 입력하시면 연구 노트와 키움증권 API 설정을 이용하실 수 있습니다.")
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
            st.markdown("#### 🔬 연구 노트 & 키움증권 공식 REST API 연동")
        with top_r2:
            if st.button("🔒 관리자 로그아웃", use_container_width=True):
                st.session_state["is_unlocked"] = False
                st.rerun()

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
                f"""
                1. **[키움증권 REST API 포털(openapi.kiwoom.com)](https://openapi.kiwoom.com)** 로그인 → **모의투자 또는 실전투자 신청** → **AppKey / SecretKey 발급**
                2. **IP 등록 안내**: 키움 REST API는 접속 IP 등록이 필요합니다. 현재 이 사이트 서버의 외부 IP는 **`{server_ip}`** 입니다. *(Streamlit 무료 클라우드는 재시작 시 IP가 바뀔 수 있으므로, 고정 IP가 필요하면 로컬 PC 실행이나 고정 IP 서버를 권장합니다.)*
                3. **매번 입력하지 않고 영구 저장하기**: Streamlit Cloud 우측 하단 **`Manage app`** → **`⋮`** → **`Settings`** → **`Secrets`**에 아래 내용을 입력하고 저장하세요.
                ```toml
                ADMIN_PASSWORD = "원하는_관리자_비밀번호"
                KIWOOM_ENV = "mock"          # 실전투자 시 "real"
                KIWOOM_APP_KEY = "발급받은_앱키"
                KIWOOM_SECRET_KEY = "발급받은_시크릿키"
                ```
                """
            )

        st.markdown("<hr style='margin: 16px 0; border-color: #eceff3;'/>", unsafe_allow_html=True)
        st.markdown("##### 📝 나만의 시장 복기 & 매매 원칙 메모")
        memo_val = st.text_area("메모 내용", value=st.session_state["research_memo"], height=160, label_visibility="collapsed")
        st.session_state["research_memo"] = memo_val

        st.markdown("##### ⚡ KRX 데이터 캐시 즉시 새로고침")
        if st.button("🔄 서버 캐시 비우고 최신 KRX 데이터 다시 받기"):
            st.cache_data.clear()
            st.success("캐시를 초기화했습니다. 최신 KRX 데이터를 다시 불러옵니다.")
            st.rerun()
