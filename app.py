"""
=============================================================================
바코드 지그미니!! (KRX 시장분석 & 스크리너)
- 실제 KRX(한국거래소) 지수 및 종목 일봉 데이터를 서버에서 직접 조회합니다.
- 무료 배포(Streamlit Community Cloud) 시 별도 PC 실행 없이 24시간 접속 가능합니다.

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
from datetime import datetime, timedelta, timezone
from concurrent.futures import ThreadPoolExecutor

import numpy as np
import pandas as pd
import plotly.graph_objects as go
from plotly.subplots import make_subplots
import streamlit as st
import streamlit.components.v1 as components

# 개인 블로그 주소 및 관리자 잠금 비밀번호 (Streamlit Secrets 설정 시 우선 적용)
BLOG_URL = "https://blog.naver.com/pjy6688"
BLOG_LABEL = "blog.naver.com/pjy6688"
DEFAULT_ADMIN_PW = "1234"  # 배포 후 Streamlit Cloud > Settings > Secrets에 ADMIN_PASSWORD = "원하는비번" 추가 권장
KST = timezone(timedelta(hours=9))


def get_refresh_slots() -> tuple[str, str]:
    """한국시간(KST) 기준으로 아침 9시 10분 자동 갱신 및 2시간 주기 갱신 슬롯 키를 생성합니다."""
    now_kst = datetime.now(KST)
    today_str = now_kst.strftime("%Y-%m-%d")
    cur_mins = now_kst.hour * 60 + now_kst.minute
    open_mins = 9 * 60 + 10  # 오전 9시 10분 기준

    if cur_mins < open_mins:
        return f"{today_str}_pre0910", f"{today_str}_pre0910"

    elapsed = cur_mins - open_mins
    idx_slot = f"{today_str}_idx_{elapsed // 10}"     # 09:10 즉시 갱신 + 이후 10분마다 실시간 지수 갱신
    univ_slot = f"{today_str}_univ_{elapsed // 120}"  # 09:10 즉시 갱신 + 이후 2시간(120분)마다 400종목 갱신
    return idx_slot, univ_slot


try:
    import FinanceDataReader as fdr
except ImportError:
    st.error("`finance-datareader` 패키지가 설치되어 있지 않습니다. requirements.txt를 확인해 주세요.")
    st.stop()

# -----------------------------------------------------------------------------
# 1. 페이지 설정 및 커스텀 CSS (깔끔한 라이트 핀테크 UI)
# -----------------------------------------------------------------------------
st.set_page_config(
    page_title="바코드 지그미니!! | KRX 시장분석 & 스크리너",
    page_icon="📈",
    layout="wide",
    initial_sidebar_state="collapsed",
)

st.markdown(
    """
    <style>
    @import url('https://cdn.jsdelivr.net/gh/orioncactus/pretendard/dist/web/static/pretendard.css');
    html, body, [class*="css"] {
        font-family: 'Pretendard', -apple-system, BlinkMacSystemFont, sans-serif;
    }
    .block-container {
        padding-top: 2rem;
        padding-bottom: 3rem;
        max-width: 1280px;
    }
    .main-title {
        font-size: 1.85rem;
        font-weight: 800;
        color: #191f28;
        letter-spacing: -0.5px;
        margin-bottom: 0.25rem;
    }
    .sub-meta {
        font-size: 0.9rem;
        color: #6b7280;
        margin-left: 10px;
        font-weight: 500;
    }
    .blog-link {
        font-size: 0.9rem;
        color: #4e5968 !important;
        text-decoration: none;
        margin-left: 10px;
        font-weight: 600;
    }
    .blog-link:hover {
        color: #e11d48 !important;
        text-decoration: underline;
    }
    .market-card {
        background: #f8f9fb;
        border: 1px solid #eceff3;
        border-radius: 16px;
        padding: 20px 24px;
        margin-top: 8px;
        margin-bottom: 20px;
    }
    .idx-label {
        font-size: 0.95rem;
        font-weight: 700;
        color: #333d4b;
    }
    .idx-price {
        font-size: 1.75rem;
        font-weight: 800;
        color: #191f28;
        font-variant-numeric: tabular-nums;
    }
    .idx-up { color: #e11d48; font-weight: 700; font-size: 1.15rem; margin-left: 6px; }
    .idx-down { color: #2563eb; font-weight: 700; font-size: 1.15rem; margin-left: 6px; }
    .ma-desc {
        font-size: 0.85rem;
        color: #6b7280;
        margin-top: 6px;
    }
    .dist-pill {
        display: inline-block;
        margin-top: 10px;
        padding: 4px 12px;
        background: #ffffff;
        border: 1px solid #e5e8eb;
        border-radius: 999px;
        font-size: 0.82rem;
        font-weight: 600;
        color: #4e5968;
    }
    .regime-badge {
        display: inline-block;
        padding: 3px 10px;
        border-radius: 999px;
        font-size: 0.8rem;
        font-weight: 700;
        color: #ffffff;
        margin-left: 8px;
    }
    .regime-legend {
        display: flex;
        flex-wrap: wrap;
        gap: 6px;
        align-items: center;
        margin: 8px 0 12px 0;
        font-size: 0.85rem;
        color: #4e5968;
    }
    .legend-chip {
        padding: 3px 10px;
        border-radius: 8px;
        font-weight: 700;
        font-size: 0.8rem;
        color: #ffffff;
    }
    /* 소제목 옆 자동 책갈피(#...) 링크 숨김 — 주소창을 깔끔하게 유지 */
    [data-testid="stHeaderActionElements"],
    .stHeadingContainer a,
    h1 a, h2 a, h3 a, h4 a, h5 a, h6 a {
        display: none !important;
        pointer-events: none !important;
    }
    /* 모바일에서 세로 스크롤 보호 및 더블탭 시 브라우저 전체 확대 방지 */
    .js-plotly-plot,
    .js-plotly-plot * {
        touch-action: pan-y !important;
    }
    /* 모바일 슬라이더 내부(BaseWeb)의 touch-action: none을 덮어써 세로 스크롤 정상 허용 */
    [data-testid="stSlider"],
    [data-testid="stSlider"] *,
    [data-baseweb="slider"],
    [data-baseweb="slider"] * {
        touch-action: pan-y !important;
    }
    [data-testid="stSlider"].lp-slider-active,
    [data-testid="stSlider"].lp-slider-active * {
        touch-action: none !important;
    }
    [data-testid="stSlider"].lp-slider-active [role="slider"] {
        box-shadow: 0 0 0 6px rgba(225, 29, 72, 0.28) !important;
        transform: scale(1.22);
        transition: transform 0.12s ease, box-shadow 0.12s ease;
    }
    </style>
    """,
    unsafe_allow_html=True,
)

# -----------------------------------------------------------------------------
# 2. 국면(Regime) 정의 및 색상 팔레트
# -----------------------------------------------------------------------------
REGIME_COLORS = {
    "강한 상승": "#3d8b40",
    "상승 속 눌림": "#8fd974",
    "조정": "#eab308",
    "추세 이탈": "#ea7b2d",
    "하락": "#d63638",
    "반등 시도": "#5b9bd5",
}
REGIME_ORDER = ["강한 상승", "상승 속 눌림", "조정", "추세 이탈", "하락", "반등 시도"]

# 네트워크 일시 오류 시 사용할 기본 KRX 대표 40종목 (정상 시 아래 함수에서 코스피 200 + 코스닥 200 총 400종목 자동 수집)
KRX_UNIVERSE = [
    ("005930", "삼성전자", "KOSPI", "반도체"),
    ("000660", "SK하이닉스", "KOSPI", "반도체"),
    ("012450", "한화에어로스페이스", "KOSPI", "방산"),
    ("267260", "HD현대일렉트릭", "KOSPI", "전력기기"),
    ("298040", "효성중공업", "KOSPI", "전력기기"),
    ("064350", "현대로템", "KOSPI", "방산"),
    ("003230", "삼양식품", "KOSPI", "음식료"),
    ("005380", "현대차", "KOSPI", "자동차"),
    ("000270", "기아", "KOSPI", "자동차"),
    ("035420", "NAVER", "KOSPI", "플랫폼"),
    ("035720", "카카오", "KOSPI", "플랫폼"),
    ("373220", "LG에너지솔루션", "KOSPI", "2차전지"),
    ("207940", "삼성바이오로직스", "KOSPI", "바이오"),
    ("068270", "셀트리온", "KOSPI", "바이오"),
    ("105560", "KB금융", "KOSPI", "금융"),
    ("055550", "신한지주", "KOSPI", "금융"),
    ("329180", "HD현대중공업", "KOSPI", "조선"),
    ("042660", "한화오션", "KOSPI", "조선"),
    ("009540", "HD한국조선해양", "KOSPI", "조선"),
    ("034020", "두산에너빌리티", "KOSPI", "원전/기계"),
    ("010120", "LS ELECTRIC", "KOSPI", "전력기기"),
    ("079550", "LIG넥스원", "KOSPI", "방산"),
    ("047810", "한국항공우주", "KOSPI", "방산"),
    ("259960", "크래프톤", "KOSPI", "게임"),
    ("042700", "한미반도체", "KOSPI", "반도체"),
    ("007660", "이수페타시스", "KOSPI", "반도체"),
    ("000100", "유한양행", "KOSPI", "제약"),
    ("278470", "에이피알", "KOSPI", "화장품"),
    ("196170", "알테오젠", "KOSDAQ", "바이오"),
    ("277810", "레인보우로보틱스", "KOSDAQ", "로봇"),
    ("141080", "리가켐바이오", "KOSDAQ", "바이오"),
    ("087010", "펩트론", "KOSDAQ", "바이오"),
    ("086520", "에코프로", "KOSDAQ", "2차전지"),
    ("247540", "에코프로비엠", "KOSDAQ", "2차전지"),
    ("028300", "HLB", "KOSDAQ", "바이오"),
    ("058470", "리노공업", "KOSDAQ", "반도체"),
    ("214450", "파마리서치", "KOSDAQ", "미용의료"),
    ("214150", "클래시스", "KOSDAQ", "미용의료"),
    ("257720", "실리콘투", "KOSDAQ", "화장품"),
    ("000250", "삼천당제약", "KOSDAQ", "바이오"),
]

KNOWN_SECTOR_MAP = {code: sector for code, _, _, sector in KRX_UNIVERSE}


def _fetch_naver_sise_market_sum(market: str, limit: int = 200) -> list[tuple[str, str, str, str, float]]:
    """네이버 금융 시가총액 순위 페이지(PC)에서 코스피/코스닥 보통주 상위 종목을 안정적으로 수집합니다."""
    sosok = 0 if market == "KOSPI" else 1
    items = []
    seen = set()

    for page in range(1, 9):
        if len(items) >= limit:
            break
        url = f"https://finance.naver.com/sise/sise_market_sum.naver?sosok={sosok}&page={page}"
        req = urllib.request.Request(
            url,
            headers={
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
                "Referer": "https://finance.naver.com/",
            },
        )
        try:
            with urllib.request.urlopen(req, timeout=8) as resp:
                html = resp.read().decode("cp949", errors="ignore")
        except Exception:
            break

        tr_blocks = re.findall(r"<tr[^>]*>(.*?)</tr>", html, flags=re.S)
        found_on_page = 0
        for tr in tr_blocks:
            m = re.search(r'href="/item/main\.naver\?code=(\d{6})"[^>]*>([^<]+)</a>', tr)
            if not m:
                continue
            code = m.group(1).strip()
            name = m.group(2).strip()
            found_on_page += 1

            if code in seen or not name:
                continue
            # 보통주만 선별 (우선주·스팩·리츠·ETF 제외)
            if not code.endswith("0"):
                continue
            if any(kw in name.upper() for kw in ("스팩", "SPAC", "리츠", "KODEX", "TIGER", "KBSTAR", "ACE ", "SOL ", "RISE ", "PLUS ", "HANARO", "ETN")):
                continue

            marcap_tril = 0.0
            nums = re.findall(r'<td[^>]*class="number"[^>]*>(.*?)</td>', tr, flags=re.S)
            if len(nums) >= 5:
                mv_txt = re.sub(r"<[^>]+>", "", nums[4]).replace(",", "").strip()
                try:
                    marcap_tril = round(float(mv_txt) / 10000.0, 2)  # 억원 -> 조원
                except Exception:
                    marcap_tril = 0.0

            sector = KNOWN_SECTOR_MAP.get(code, market)
            items.append((code, name, market, sector, marcap_tril))
            seen.add(code)
            if len(items) >= limit:
                break

        if found_on_page == 0:
            break

    return items


def _fetch_naver_top_market(market: str, limit: int = 200) -> list[tuple[str, str, str, str, float]]:
    """네이버 증권 모바일 시가총액 순위 API(보조 수집원)에서 보통주 상위 종목을 수집합니다."""
    items = []
    seen = set()
    for page in range(1, 10):
        if len(items) >= limit:
            break
        url = f"https://m.stock.naver.com/api/stocks/marketValue/{market}?page={page}&pageSize=50"
        req = urllib.request.Request(
            url,
            headers={
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
                "Accept": "application/json, text/plain, */*",
                "Referer": "https://m.stock.naver.com/",
            },
        )
        try:
            with urllib.request.urlopen(req, timeout=6) as resp:
                data = json.loads(resp.read().decode("utf-8"))
        except Exception:
            break

        stocks = data.get("stocks") or []
        if not stocks:
            break

        for s in stocks:
            code = str(s.get("itemCode", "")).strip().zfill(6)
            name = str(s.get("stockName", "")).strip()
            end_type = str(s.get("stockEndType", "stock")).lower()
            if not code or code in seen or not name:
                continue
            if end_type not in ("stock", ""):
                continue
            if not (len(code) == 6 and code.isdigit() and code.endswith("0")):
                continue
            if "스팩" in name or "SPAC" in name.upper() or "리츠" in name:
                continue

            mv_raw = str(s.get("marketValue", "0")).replace(",", "").strip()
            try:
                marcap_tril = round(float(mv_raw) / 10000.0, 2)
            except Exception:
                marcap_tril = 0.0

            sector = KNOWN_SECTOR_MAP.get(code, market)
            items.append((code, name, market, sector, marcap_tril))
            seen.add(code)
            if len(items) >= limit:
                break

    return items


@st.cache_data(ttl=7200, show_spinner=False)
def get_top400_krx_universe(refresh_slot: str = "") -> tuple[list[tuple[str, str, str, str, float]], str]:
    """코스피 시총 상위 200종목 + 코스닥 시총 상위 200종목(총 400종목)을 추출합니다. (2시간 주기 캐시)"""
    # 1순위: 네이버 금융 PC 시가총액 순위 페이지 (해외 서버 차단 없이 가장 안정적)
    kospi_pc = _fetch_naver_sise_market_sum("KOSPI", 200)
    kosdaq_pc = _fetch_naver_sise_market_sum("KOSDAQ", 200)
    combined_pc = kospi_pc + kosdaq_pc
    if len(combined_pc) >= 150:
        combined_pc.sort(key=lambda x: x[4], reverse=True)
        return combined_pc, "네이버 시총 순위"

    # 2순위: 네이버 증권 모바일 시가총액 API
    kospi_naver = _fetch_naver_top_market("KOSPI", 200)
    kosdaq_naver = _fetch_naver_top_market("KOSDAQ", 200)
    combined_naver = kospi_naver + kosdaq_naver
    if len(combined_naver) >= 150:
        combined_naver.sort(key=lambda x: x[4], reverse=True)
        return combined_naver, "네이버 모바일 API"

    # 3순위: FinanceDataReader KRX 전체 목록 (로컬 PC 등 KRX 직접 접근 가능 환경)
    try:
        listing = fdr.StockListing("KRX")
        if listing is None or listing.empty:
            raise ValueError("Empty KRX listing")

        code_col = "Code" if "Code" in listing.columns else "Symbol"
        listing = listing.copy()
        listing["Market"] = listing["Market"].replace({"KOSDAQ GLOBAL": "KOSDAQ"})
        listing = listing[listing["Market"].isin(["KOSPI", "KOSDAQ"])]
        listing[code_col] = listing[code_col].astype(str).str.zfill(6)
        listing["Name"] = listing["Name"].astype(str)
        listing["Marcap"] = pd.to_numeric(listing.get("Marcap", 0), errors="coerce").fillna(0.0)

        # 보통주만 선별 (우선주·스팩 제외)
        is_common = (
            listing[code_col].str.match(r"^\d{5}0$")
            & ~listing["Name"].str.contains("스팩|SPAC", case=False, na=False)
        )
        listing = listing[is_common]

        # 업종(섹터) 매핑 (실패 시 기본 맵 사용)
        sector_map = dict(KNOWN_SECTOR_MAP)
        try:
            desc = fdr.StockListing("KRX-DESC")
            if desc is not None and not desc.empty and "Sector" in desc.columns:
                d_code = "Code" if "Code" in desc.columns else "Symbol"
                for _, r in desc[[d_code, "Sector"]].dropna().iterrows():
                    c_str = str(r[d_code]).zfill(6)
                    if c_str not in sector_map and str(r["Sector"]).strip():
                        sector_map[c_str] = str(r["Sector"]).strip()
        except Exception:
            pass

        kospi_top = listing[listing["Market"] == "KOSPI"].sort_values("Marcap", ascending=False).head(200)
        kosdaq_top = listing[listing["Market"] == "KOSDAQ"].sort_values("Marcap", ascending=False).head(200)
        combined = pd.concat([kospi_top, kosdaq_top], ignore_index=True).sort_values("Marcap", ascending=False)

        out = []
        for _, r in combined.iterrows():
            code = r[code_col]
            name = r["Name"]
            market = r["Market"]
            sector = sector_map.get(code, market)
            marcap_tril = round(float(r["Marcap"]) / 1e12, 2)
            out.append((code, name, market, sector, marcap_tril))

        if len(out) >= 50:
            return out, "KRX 전체 목록"
    except Exception:
        pass

    return [(c, n, m, s, 0.0) for c, n, m, s in KRX_UNIVERSE], "기본 40종목(대체)"


# -----------------------------------------------------------------------------
# 3. 실제 KRX 지수 및 종목 데이터 수집 (1시간 캐시)
# -----------------------------------------------------------------------------
def classify_daily_regimes(df: pd.DataFrame) -> pd.DataFrame:
    """일별 이동평균선 위치와 추세를 기반으로 6단계 시장 국면을 분류합니다."""
    d = df.copy()
    d["EMA20"] = d["Close"].ewm(span=20, adjust=False).mean()
    d["SMA50"] = d["Close"].rolling(50).mean()
    d["SMA150"] = d["Close"].rolling(150).mean()
    d["Ret"] = d["Close"].pct_change() * 100
    d["DistDay"] = (d["Ret"] <= -0.2) & (d["Volume"] > d["Volume"].shift(1))

    regimes = []
    for i in range(len(d)):
        c = d["Close"].iloc[i]
        e20 = d["EMA20"].iloc[i]
        s50 = d["SMA50"].iloc[i]
        s150 = d["SMA150"].iloc[i]
        prev_c = d["Close"].iloc[i - 5] if i >= 5 else c

        if pd.isna(s150):
            regimes.append("조정")
            continue

        if c > e20 and e20 > s50 and s50 > s150:
            regimes.append("강한 상승")
        elif c > s50 and s50 > s150:
            regimes.append("상승 속 눌림")
        elif c > s150 and c <= s50:
            regimes.append("조정")
        elif c <= s150 and c > e20:
            regimes.append("반등 시도")
        elif c <= e20 and c <= s50 and c <= s150:
            if c > prev_c * 1.015:
                regimes.append("반등 시도")
            elif d["Ret"].iloc[i] < -1.0 or c < s50 * 0.96:
                regimes.append("하락")
            else:
                regimes.append("추세 이탈")
        else:
            regimes.append("추세 이탈")

    d["Regime"] = regimes
    return d


def count_consecutive_regime(series: pd.Series) -> int:
    """현재 국면이 몇 거래일째 연속 유지되고 있는지 계산합니다."""
    if series.empty:
        return 0
    last = series.iloc[-1]
    cnt = 0
    for val in reversed(series.tolist()):
        if val == last:
            cnt += 1
        else:
            break
    return cnt


def _fetch_naver_index_basic(code: str) -> dict | None:
    """네이버 증권 기본 지수/선물 API에서 실시간 현재가·등락률·거래시각 조회 (실패 시 None)."""
    url = f"https://m.stock.naver.com/api/index/{code}/basic"
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
            "Referer": "https://m.stock.naver.com/",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=5) as resp:
            data = json.loads(resp.read().decode("utf-8"))

        def _parse_num(val, default=0.0):
            s = str(val or "").replace(",", "").strip()
            try:
                return float(s) if s else default
            except Exception:
                return default

        price = _parse_num(data.get("closePrice"), -1.0)
        if price <= 0:
            return None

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
        return None


def _fetch_realtime_kr_index(key: str) -> dict | None:
    """코스피/코스닥 실시간 지수를 4중 안전망(Polling → PC페이지 → Mobile API → Yahoo)으로 안정 수집합니다."""
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
        "Referer": "https://finance.naver.com/",
    }

    def _num(val, default=0.0):
        s = str(val or "").replace(",", "").strip()
        try:
            return float(s) if s else default
        except Exception:
            return default

    # 1순위: 네이버 실시간 Polling API
    try:
        url = f"https://polling.finance.naver.com/api/realtime/domestic/index/{key}"
        req = urllib.request.Request(url, headers=headers)
        with urllib.request.urlopen(req, timeout=5) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
        datas = payload.get("datas") or []
        if datas:
            d = datas[0]
            price = _num(d.get("closePrice"), -1.0)
            if price > 0:
                local_dt = str(d.get("localTradedAt", "")).strip()
                return {
                    "price": price,
                    "open": _num(d.get("openPrice"), price),
                    "high": _num(d.get("highPrice"), price),
                    "low": _num(d.get("lowPrice"), price),
                    "volume": _num(d.get("accumulatedTradingVolume"), 0.0),
                    "trade_date": local_dt[:10] if len(local_dt) >= 10 else "",
                    "trade_time": local_dt[11:16] if len(local_dt) >= 16 else "",
                }
    except Exception:
        pass

    # 2순위: 네이버 금융 PC 지수 페이지 HTML (해외 서버 차단 없음)
    try:
        url = f"https://finance.naver.com/sise/sise_index.naver?code={key}"
        req = urllib.request.Request(url, headers=headers)
        with urllib.request.urlopen(req, timeout=6) as resp:
            html = resp.read().decode("cp949", errors="ignore")
        m_now = re.search(r'id="now_value"[^>]*>\s*([0-9,]+\.?\d*)\s*<', html)
        if m_now:
            price = _num(m_now.group(1), -1.0)
            if price > 0:
                m_high = re.search(r'id="high_value"[^>]*>\s*([0-9,]+\.?\d*)\s*<', html)
                m_low = re.search(r'id="low_value"[^>]*>\s*([0-9,]+\.?\d*)\s*<', html)
                m_time = re.search(r'id="time"[^>]*>\s*([^<]+)<', html)
                t_date, t_time = "", ""
                if m_time:
                    t_txt = m_time.group(1).strip()
                    dm = re.search(r"(\d{4})\.(\d{2})\.(\d{2})", t_txt)
                    tm = re.search(r"(\d{2}:\d{2})", t_txt)
                    if dm:
                        t_date = f"{dm.group(1)}-{dm.group(2)}-{dm.group(3)}"
                    if tm:
                        t_time = tm.group(1)
                return {
                    "price": price,
                    "open": price,
                    "high": _num(m_high.group(1), price) if m_high else price,
                    "low": _num(m_low.group(1), price) if m_low else price,
                    "volume": 0.0,
                    "trade_date": t_date,
                    "trade_time": t_time,
                }
    except Exception:
        pass

    # 3순위: 네이버 모바일 Basic API
    basic = _fetch_naver_index_basic(key)
    if basic:
        return basic

    # 4순위: Yahoo Finance 실시간 지수 API (^KS11 / ^KQ11)
    try:
        y_sym = "%5EKS11" if key == "KOSPI" else "%5EKQ11"
        url = f"https://query1.finance.yahoo.com/v8/finance/chart/{y_sym}?range=5d&interval=1d"
        req = urllib.request.Request(url, headers={"User-Agent": headers["User-Agent"]})
        with urllib.request.urlopen(req, timeout=6) as resp:
            y_data = json.loads(resp.read().decode("utf-8"))
        res0 = (y_data.get("chart", {}).get("result") or [None])[0]
        if res0:
            meta = res0.get("meta", {})
            price = _num(meta.get("regularMarketPrice"), -1.0)
            ts = meta.get("regularMarketTime")
            if price > 0 and ts:
                dt_kst = datetime.fromtimestamp(int(ts), tz=KST)
                return {
                    "price": price,
                    "open": _num(meta.get("regularMarketDayLow"), price),
                    "high": _num(meta.get("regularMarketDayHigh"), price),
                    "low": _num(meta.get("regularMarketDayLow"), price),
                    "volume": _num(meta.get("regularMarketVolume"), 0.0),
                    "trade_date": dt_kst.strftime("%Y-%m-%d"),
                    "trade_time": dt_kst.strftime("%H:%M"),
                }
    except Exception:
        pass

    return None


@st.cache_data(ttl=600, show_spinner=False)
def load_index_data(refresh_slot: str = "") -> dict:
    """KOSPI(KS11)와 KOSDAQ(KQ11) 최근 2년 일봉 + 오전 9시 10분 이후 실시간 지수를 병합합니다."""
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

        # 오전 9시 10분 이후(또는 최신 거래일 존재 시) 4중 안전망으로 오늘 날짜 및 실시간 지수 반영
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


@st.cache_data(ttl=600, show_spinner=False)
def load_futures_data(refresh_slot: str = "") -> dict:
    """코스피200 선물 및 코스닥150 선물 현황(실시간/일봉 및 베이시스)을 불러옵니다."""
    start = (datetime.now(KST) - timedelta(days=400)).strftime("%Y-%m-%d")
    out = {}

    # 1) 코스피200 기초지수(KS200) 일봉 + 네이버 선물 실시간(FUT) 조회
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

    # 2) 코스닥150 기초지수(KQ150 / 대체 KODEX 코스닥150) 일봉 조회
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


@st.cache_data(ttl=7200, show_spinner=False)
def load_krx_universe_data(refresh_slot: str = "") -> tuple[dict, pd.DataFrame, pd.Series, str]:
    """코스피 200 + 코스닥 200(총 400종목)의 실제 일봉 데이터를 2시간마다 1회 병렬 수집하고 지표를 계산합니다."""
    universe_items, source_label = get_top400_krx_universe(refresh_slot)
    start = (datetime.now(KST) - timedelta(days=460)).strftime("%Y-%m-%d")

    def fetch_one(item):
        code, name, market, sector, marcap_tril = item
        for attempt in range(2):
            try:
                df = fdr.DataReader(code, start)
                if df is None or len(df) < 60:
                    return None
                df = df[["Open", "High", "Low", "Close", "Volume"]].dropna()
                df["EMA10"] = df["Close"].ewm(span=10, adjust=False).mean()
                df["EMA20"] = df["Close"].ewm(span=20, adjust=False).mean()
                df["SMA50"] = df["Close"].rolling(50).mean()
                df["SMA150"] = df["Close"].rolling(150).mean()
                df["SMA200"] = df["Close"].rolling(200).mean()
                df["Above50"] = (df["Close"] > df["SMA50"]).astype(float)
                return code, name, market, sector, marcap_tril, df
            except Exception:
                if attempt == 0:
                    time.sleep(0.25)
                else:
                    return None

    hist_map = {}
    rows = []
    above50_list = []

    # 네이버 차트 서버 속도 제한 방지를 위해 안정적인 12스레드 병렬 수집 적용
    with ThreadPoolExecutor(max_workers=12) as ex:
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

        # 52주(약 250거래일) 고/저점 및 기간 수익률
        tail250 = df.tail(250)
        high52 = float(tail250["High"].max())
        low52 = float(tail250["Low"].min())
        from_low52 = ((close - low52) / max(1.0, low52)) * 100
        from_high52 = ((high52 - close) / max(1.0, high52)) * 100

        p60 = float(df["Close"].iloc[-60]) if len(df) >= 60 else float(df["Close"].iloc[0])
        p120 = float(df["Close"].iloc[-120]) if len(df) >= 120 else float(df["Close"].iloc[0])
        ret3m = ((close - p60) / max(1.0, p60)) * 100
        ret6m = ((close - p120) / max(1.0, p120)) * 100

        # ADR(20)% 및 최근 10일 변동폭(VCP/핸들 수축 근사)
        adr20 = float(((df["High"] - df["Low"]) / df["Low"].replace(0, np.nan) * 100).tail(20).mean())
        t10 = df.tail(10)
        vcp_range = ((float(t10["High"].max()) - float(t10["Low"].min())) / max(1.0, float(t10["High"].max()))) * 100

        # 이동평균선 정배열 및 200일선 상승 여부
        s50 = float(last["SMA50"]) if pd.notna(last["SMA50"]) else close
        s150 = float(last["SMA150"]) if pd.notna(last["SMA150"]) else s50
        s200 = float(last["SMA200"]) if pd.notna(last["SMA200"]) else s150
        s200_prev = float(df["SMA200"].iloc[-20]) if len(df) >= 220 and pd.notna(df["SMA200"].iloc[-20]) else s200
        ma_aligned = (close > s50) and (s50 > s150) and (s150 >= s200)
        ma200_up = s200 > s200_prev
        ema_support = close >= min(float(last["EMA10"]), float(last["EMA20"])) * 0.985

        # 거래대금(억원) & 최근 5일 거래량 감소 여부
        avg_val_eok = float((df["Close"] * df["Volume"]).tail(20).mean() / 1e8)
        vol_dry = float(df["Volume"].tail(5).mean()) < float(df["Volume"].tail(30).mean())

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
            "RS점수원본": ret3m * 0.6 + ret6m * 0.4,
        })

    summary_df = pd.DataFrame(rows)
    if not summary_df.empty:
        summary_df["RS"] = (summary_df["RS점수원본"].rank(pct=True) * 99).round().astype(int).clip(1, 99)
        summary_df.drop(columns=["RS점수원본"], inplace=True)

    # 시장 전체(수집 종목 기준) 50SMA 위 종목 비율 (%) 시계열
    if above50_list:
        breadth_df = pd.concat(above50_list, axis=1)
        breadth_pct = (breadth_df.mean(axis=1) * 100).dropna()
    else:
        breadth_pct = pd.Series(dtype=float)

    return hist_map, summary_df, breadth_pct, source_label


# -----------------------------------------------------------------------------
# 4. 차트 그리기 함수 (국면 타임라인 / 지수 차트 / 브레드스 / 종목 캔들)
# -----------------------------------------------------------------------------
def build_regime_timeline_fig(kospi_df: pd.DataFrame, kosdaq_df: pd.DataFrame, days: int) -> go.Figure:
    """'국면' 컬러 타임라인 바(코스피 / 코스닥)를 Plotly로 생성합니다."""
    fig = go.Figure()

    for row_idx, (label, df) in enumerate([("코스닥", kosdaq_df), ("코스피", kospi_df)]):
        if df.empty:
            continue
        sub = df.tail(days)
        dates = sub.index
        regimes = sub["Regime"].tolist()
        colors = [REGIME_COLORS.get(r, "#cbd5e1") for r in regimes]

        fig.add_trace(
            go.Bar(
                x=dates,
                y=[0.75] * len(dates),
                base=[row_idx] * len(dates),
                marker=dict(color=colors, line=dict(width=0)),
                hovertemplate=f"<b>{label}</b><br>%{{x|%Y-%m-%d}}<br>국면: %{{customdata}}<extra></extra>",
                customdata=regimes,
                showlegend=False,
            )
        )

    fig.update_layout(
        height=125,
        margin=dict(l=50, r=15, t=6, b=26),
        bargap=0,
        plot_bgcolor="#ffffff",
        paper_bgcolor="#ffffff",
        xaxis=dict(tickformat="%y.%m", showgrid=False, fixedrange=True),
        yaxis=dict(
            tickvals=[0.38, 1.38],
            ticktext=["코스닥", "코스피"],
            showgrid=False,
            fixedrange=True,
            range=[-0.05, 1.9],
        ),
    )
    return fig


def build_index_chart(df: pd.DataFrame, title: str, days: int) -> go.Figure:
    """지수 종가 + 20EMA / 50SMA / 150SMA 이동평균선 차트를 생성합니다."""
    sub = df.tail(days)
    fig = go.Figure()
    fig.add_trace(go.Scatter(x=sub.index, y=sub["Close"], name="종가", line=dict(color="#191f28", width=2)))
    fig.add_trace(go.Scatter(x=sub.index, y=sub["EMA20"], name="20EMA", line=dict(color="#f59e0b", width=1.3)))
    fig.add_trace(go.Scatter(x=sub.index, y=sub["SMA50"], name="50SMA", line=dict(color="#10b981", width=1.4)))
    fig.add_trace(go.Scatter(x=sub.index, y=sub["SMA150"], name="150SMA", line=dict(color="#ef4444", width=1.4)))

    fig.update_layout(
        title=dict(text=title, font=dict(size=14, color="#191f28")),
        height=310,
        margin=dict(l=10, r=10, t=36, b=20),
        plot_bgcolor="#ffffff",
        paper_bgcolor="#ffffff",
        legend=dict(orientation="h", yanchor="bottom", y=1.01, xanchor="right", x=1),
        xaxis=dict(tickformat="%y.%m", showgrid=True, gridcolor="#f1f5f9"),
        yaxis=dict(showgrid=True, gridcolor="#f1f5f9"),
    )
    return fig


def build_breadth_chart(breadth_pct: pd.Series, days: int) -> go.Figure:
    """50SMA 위 종목 비율(%) 시장 브레드스 차트를 생성합니다."""
    sub = breadth_pct.tail(days)
    fig = go.Figure()
    fig.add_trace(
        go.Scatter(
            x=sub.index,
            y=sub.values,
            name="50SMA 위 종목 %",
            line=dict(color="#2563eb", width=2),
            fill="tozeroy",
            fillcolor="rgba(37, 99, 235, 0.08)",
        )
    )
    fig.add_hline(y=70, line_dash="dot", line_color="#e11d48", annotation_text="과열 (70%)")
    fig.add_hline(y=30, line_dash="dot", line_color="#059669", annotation_text="침체/바닥 (30%)")

    fig.update_layout(
        title=dict(text="50SMA 위 종목 % (시장 강도)", font=dict(size=14, color="#191f28")),
        height=310,
        margin=dict(l=10, r=10, t=36, b=20),
        plot_bgcolor="#ffffff",
        paper_bgcolor="#ffffff",
        xaxis=dict(tickformat="%y.%m", showgrid=True, gridcolor="#f1f5f9"),
        yaxis=dict(range=[0, 100], ticksuffix="%", showgrid=True, gridcolor="#f1f5f9"),
    )
    return fig


def build_stock_candle_chart(df: pd.DataFrame, title: str, days: int = 120) -> go.Figure:
    """개별 종목 캔들스틱 + 20EMA / 50SMA / 200SMA 차트를 생성합니다."""
    sub = df.tail(days)
    fig = go.Figure()
    fig.add_trace(
        go.Candlestick(
            x=sub.index,
            open=sub["Open"],
            high=sub["High"],
            low=sub["Low"],
            close=sub["Close"],
            increasing_line_color="#e11d48",
            decreasing_line_color="#2563eb",
            name="주가",
        )
    )
    fig.add_trace(go.Scatter(x=sub.index, y=sub["EMA20"], name="20EMA", line=dict(color="#f59e0b", width=1.2)))
    fig.add_trace(go.Scatter(x=sub.index, y=sub["SMA50"], name="50SMA", line=dict(color="#10b981", width=1.4)))
    fig.add_trace(go.Scatter(x=sub.index, y=sub["SMA200"], name="200SMA", line=dict(color="#ef4444", width=1.3)))
    fig.update_layout(
        title=dict(text=title, font=dict(size=14, color="#191f28")),
        height=300,
        margin=dict(l=8, r=8, t=36, b=16),
        xaxis_rangeslider_visible=False,
        plot_bgcolor="#ffffff",
        paper_bgcolor="#ffffff",
        legend=dict(orientation="h", yanchor="bottom", y=1.01, xanchor="right", x=1),
        xaxis=dict(tickformat="%y.%m", showgrid=True, gridcolor="#f1f5f9"),
        yaxis=dict(showgrid=True, gridcolor="#f1f5f9"),
    )
    return fig


# -----------------------------------------------------------------------------
# 5. 3대 트레이더 전략 매칭률 계산 및 필터링
# -----------------------------------------------------------------------------
def score_strategies(
    df: pd.DataFrame,
    strategy: str,
    min_rs: int,
    max_pullback: float,
    strict_filter: bool = True,
) -> pd.DataFrame:
    """윌리엄 오닐 / 마크 미너비니 / 쿨라메기 조건에 따른 매칭률(%) 계산 및 필터링."""
    res = df.copy()
    scores = []
    for _, r in res.iterrows():
        pts = 0
        total = 5
        if strategy == "윌리엄 오닐 (컵 위드 핸들)":
            pts += 1 if r["6개월수익(%)"] >= 20 else 0
            pts += 1 if r["52주고점괴리(%)"] <= max_pullback else 0
            pts += 1 if r["최근수축폭(%)"] <= 15 else 0
            pts += 1 if r["거래량감소"] else 0
            pts += 1 if r["RS"] >= min_rs else 0
        elif strategy == "마크 미너비니 (트렌드 & VCP)":
            pts += 1 if r["정배열"] else 0
            pts += 1 if r["200일상승"] else 0
            pts += 1 if r["52주저점대비(%)"] >= 30 else 0
            pts += 1 if r["52주고점괴리(%)"] <= max_pullback else 0
            pts += 1 if (r["최근수축폭(%)"] <= 12 and r["RS"] >= min_rs) else 0
        else:  # 크리스티안 쿨라메기 (브레이크아웃)
            pts += 1 if r["3개월수익(%)"] >= 20 else 0
            pts += 1 if r["ADR(%)"] >= 3.5 else 0
            pts += 1 if r["EMA지지"] else 0
            pts += 1 if r["최근수축폭(%)"] <= max_pullback else 0
            pts += 1 if r["RS"] >= min_rs else 0
        scores.append(int(round((pts / total) * 100)))

    res["매칭률(%)"] = scores

    # 슬라이더 조건(RS & 고점 괴리/수축폭)에 맞춰 실제 종목 목록 필터링
    if strict_filter:
        if strategy == "크리스티안 쿨라메기 (브레이크아웃)":
            res = res[(res["RS"] >= min_rs) & (res["최근수축폭(%)"] <= max_pullback)]
        else:
            res = res[(res["RS"] >= min_rs) & (res["52주고점괴리(%)"] <= max_pullback)]

    return res.sort_values(by=["매칭률(%)", "RS"], ascending=[False, False])


# -----------------------------------------------------------------------------
# 5-2. 차트모양 검색기 (프리셋 패턴 + 피어슨/코사인 실제 KRX 일봉 매칭)
# -----------------------------------------------------------------------------
SHAPE_PRESETS = {
    "쌍바닥 (W자 반등)": [0.85, 0.25, 0.20, 0.58, 0.22, 0.26, 0.72, 0.92],
    "상승 후 눌림목 (N자)": [0.15, 0.42, 0.78, 0.56, 0.46, 0.62, 0.80, 0.95],
    "컵 앤 핸들 (Cup & Handle)": [0.82, 0.45, 0.22, 0.24, 0.55, 0.82, 0.68, 0.94],
    "박스권 횡보 후 돌파": [0.28, 0.34, 0.26, 0.33, 0.27, 0.32, 0.64, 0.94],
    "역헤드앤숄더": [0.72, 0.42, 0.66, 0.14, 0.66, 0.42, 0.74, 0.92],
    "급락 후 V자 반등": [0.90, 0.58, 0.26, 0.12, 0.34, 0.58, 0.78, 0.92],
    "강세: 해머 (바닥 반전)": [0.84, 0.64, 0.44, 0.16, 0.42, 0.62, 0.76, 0.88],
    "강세: 모닝 스타 (샛별형)": [0.88, 0.60, 0.22, 0.18, 0.22, 0.54, 0.76, 0.90],
    "강세: 쓰리 화이트 솔저 (적삼병)": [0.32, 0.18, 0.30, 0.46, 0.58, 0.70, 0.82, 0.94],
    "강세: 라이징 쓰리 (상승 지속)": [0.18, 0.60, 0.52, 0.45, 0.40, 0.58, 0.78, 0.94],
    "약세: 슈팅 스타 (고점 반전)": [0.20, 0.48, 0.74, 0.94, 0.64, 0.44, 0.28, 0.14],
    "약세: 이브닝 스타 (석별형)": [0.14, 0.46, 0.82, 0.86, 0.80, 0.48, 0.26, 0.12],
    "약세: 쓰리 블랙 크로우 (흑삼병)": [0.70, 0.84, 0.72, 0.56, 0.44, 0.32, 0.20, 0.10],
    "중립: 도지 / 횡보 수렴": [0.28, 0.50, 0.54, 0.62, 0.42, 0.52, 0.50, 0.54],
}


def interpolate_pattern(points: list[float], target_len: int) -> np.ndarray:
    """8개 기준점 패턴을 선택한 거래일(period) 길이로 부드럽게 보간합니다."""
    x_old = np.linspace(0, 1, len(points))
    x_new = np.linspace(0, 1, target_len)
    return np.interp(x_new, x_old, np.array(points, dtype=float))


def pearson_similarity(a: np.ndarray, b: np.ndarray) -> float:
    """두 시계열의 피어슨 상관계수를 0~100 유사도 점수로 변환합니다."""
    if len(a) != len(b) or np.std(a) < 1e-9 or np.std(b) < 1e-9:
        return 0.0
    corr = float(np.corrcoef(a, b)[0, 1])
    return float(np.clip(((corr + 1.0) / 2.0) * 100.0, 0.0, 100.0))


def cosine_similarity(a: np.ndarray, b: np.ndarray) -> float:
    """거래대금 패턴 코사인 유사도를 0~100 점수로 반환합니다."""
    na, nb = float(np.linalg.norm(a)), float(np.linalg.norm(b))
    if na < 1e-9 or nb < 1e-9:
        return 0.0
    return float(np.clip((float(np.dot(a, b)) / (na * nb)) * 100.0, 0.0, 100.0))


def build_shape_match_chart(
    df: pd.DataFrame,
    start_idx: int,
    period: int,
    drawn_norm: np.ndarray,
    title: str,
    future_days: int = 0,
) -> go.Figure:
    """실제 주가(Y축 가격, X축 YY.MM) + 그린 패턴(점선) + 거래대금 + 과거 이후 궤적을 그립니다."""
    end_idx = start_idx + period
    total_end = min(len(df), end_idx + future_days)
    sub_all = df.iloc[start_idx:total_end]
    sub_match = df.iloc[start_idx:end_idx]

    p_min, p_max = float(sub_match["Close"].min()), float(sub_match["Close"].max())
    mapped_pattern = p_min + drawn_norm * max(1.0, p_max - p_min)
    trade_val_eok = (sub_all["Close"] * sub_all["Volume"]) / 1e8

    fig = make_subplots(rows=2, cols=1, shared_xaxes=True, vertical_spacing=0.04, row_heights=[0.74, 0.26])

    fig.add_trace(
        go.Scatter(
            x=sub_match.index,
            y=mapped_pattern,
            name="그린 패턴",
            line=dict(color="#94a3b8", width=1.4, dash="dot"),
            hoverinfo="skip",
        ),
        row=1, col=1,
    )

    fig.add_trace(
        go.Scatter(
            x=sub_match.index,
            y=sub_match["Close"],
            name="실제 주가",
            line=dict(color="#d97706", width=2.2),
            hovertemplate="%{x|%Y-%m-%d}<br>종가: %{y:,.0f}원<extra></extra>",
        ),
        row=1, col=1,
    )

    if future_days > 0 and total_end > end_idx:
        sub_fut = df.iloc[end_idx - 1 : total_end]
        is_up = float(sub_fut["Close"].iloc[-1]) >= float(sub_fut["Close"].iloc[0])
        fut_col = "#e11d48" if is_up else "#2563eb"
        fig.add_vline(x=sub_match.index[-1], line_dash="dash", line_color="#64748b", line_width=1)
        fig.add_trace(
            go.Scatter(
                x=sub_fut.index,
                y=sub_fut["Close"],
                name="이후 흐름",
                line=dict(color=fut_col, width=2.2),
                hovertemplate="%{x|%Y-%m-%d}<br>이후 종가: %{y:,.0f}원<extra></extra>",
            ),
            row=1, col=1,
        )

    fig.add_trace(
        go.Bar(
            x=sub_all.index,
            y=trade_val_eok,
            name="거래대금(억)",
            marker_color="rgba(78, 121, 167, 0.72)",
            hovertemplate="%{x|%Y-%m-%d}<br>거래대금: %{y:,.1f}억<extra></extra>",
        ),
        row=2, col=1,
    )

    fig.update_layout(
        title=dict(text=title, font=dict(size=13.5, color="#191f28")),
        height=275,
        margin=dict(l=8, r=12, t=34, b=18),
        showlegend=False,
        plot_bgcolor="#ffffff",
        paper_bgcolor="#ffffff",
    )
    fig.update_yaxes(side="right", tickformat=",", showgrid=True, gridcolor="#f1f5f9", row=1, col=1)
    fig.update_yaxes(side="right", showticklabels=False, showgrid=False, row=2, col=1)
    fig.update_xaxes(tickformat="%y.%m", showgrid=False, row=2, col=1)
    return fig


def get_admin_password() -> str:
    """Streamlit Secrets에 ADMIN_PASSWORD가 있으면 사용하고, 없으면 기본값을 반환합니다."""
    try:
        return str(st.secrets.get("ADMIN_PASSWORD", DEFAULT_ADMIN_PW))
    except Exception:
        return DEFAULT_ADMIN_PW


def render_chart(fig: go.Figure) -> None:
    """모바일 터치 오작동 방지(확대 잠금) 및 더블클릭 자동 스케일 초기화가 적용된 차트 출력."""
    zoom_locked = st.session_state.get("chart_zoom_lock", True)
    if zoom_locked:
        fig.update_xaxes(fixedrange=True)
        fig.update_yaxes(fixedrange=True)
        fig.update_layout(dragmode=False)
        config = {
            "displayModeBar": False,
            "scrollZoom": False,
            "doubleClick": "reset+autosize",
            "doubleClickDelay": 450,
            "displaylogo": False,
        }
    else:
        fig.update_layout(dragmode="zoom")
        config = {
            "displayModeBar": True,
            "scrollZoom": False,
            "doubleClick": "reset+autosize",
            "doubleClickDelay": 450,
            "displaylogo": False,
            "modeBarButtonsToRemove": ["lasso2d", "select2d", "toImage"],
        }
    st.plotly_chart(fig, use_container_width=True, config=config)


def inject_mobile_slider_longpress_guard() -> None:
    """모바일 터치 시 슬라이더 위에서도 세로 스크롤을 허용하고, 0.3초 이상 길게 누를 때만 움직이게 보호합니다."""
    components.html(
        """
        <script>
        (function() {
            try {
                const doc = window.parent.document;
                if (!doc || doc.__mystockSliderLongPressBoundV2) return;
                doc.__mystockSliderLongPressBoundV2 = true;

                const HOLD_MS = 300;
                const MOVE_LIMIT = 8;
                let timer = null;
                let activeSlider = null;
                let unlockedSlider = null;
                let startX = 0, startY = 0;
                let curX = 0, curY = 0;
                let lastBlockedTouchTs = 0;

                function clearHold() {
                    if (timer) {
                        clearTimeout(timer);
                        timer = null;
                    }
                    activeSlider = null;
                }

                function releaseUnlock() {
                    if (unlockedSlider) {
                        unlockedSlider.classList.remove('lp-slider-active');
                        unlockedSlider.__lpUnlocked = false;
                        unlockedSlider = null;
                    }
                }

                function dispatchUnlockEvent(target, x, y) {
                    try {
                        if (typeof window.parent.Touch === 'function' && typeof window.parent.TouchEvent === 'function') {
                            const touchObj = new window.parent.Touch({
                                identifier: Date.now(),
                                target: target,
                                clientX: x,
                                clientY: y,
                                pageX: x + window.parent.scrollX,
                                pageY: y + window.parent.scrollY,
                                radiusX: 2.5,
                                radiusY: 2.5,
                                rotationAngle: 0,
                                force: 1
                            });
                            const te = new window.parent.TouchEvent('touchstart', {
                                cancelable: true,
                                bubbles: true,
                                touches: [touchObj],
                                targetTouches: [touchObj],
                                changedTouches: [touchObj]
                            });
                            target.dispatchEvent(te);
                        }
                    } catch (err) {}
                    try {
                        const pe = new window.parent.PointerEvent('pointerdown', {
                            bubbles: true,
                            cancelable: true,
                            pointerType: 'touch',
                            isPrimary: true,
                            clientX: x,
                            clientY: y,
                            buttons: 1
                        });
                        target.dispatchEvent(pe);
                    } catch (err) {}
                    try {
                        const me = new window.parent.MouseEvent('mousedown', {
                            bubbles: true,
                            cancelable: true,
                            clientX: x,
                            clientY: y,
                            buttons: 1
                        });
                        target.dispatchEvent(me);
                    } catch (err) {}
                }

                doc.addEventListener('touchstart', function(e) {
                    const slider = e.target && e.target.closest ? e.target.closest('[data-testid="stSlider"]') : null;
                    if (!slider || slider.__lpUnlocked) return;

                    // BaseWeb의 즉시 반응만 차단하고 브라우저 기본 세로 스크롤(pan-y)은 그대로 통과
                    e.stopImmediatePropagation();
                    lastBlockedTouchTs = Date.now();
                    clearHold();

                    const t = e.touches && e.touches[0];
                    if (!t) return;
                    activeSlider = slider;
                    startX = curX = t.clientX;
                    startY = curY = t.clientY;
                    const origTarget = e.target;

                    timer = setTimeout(function() {
                        if (!activeSlider) return;
                        unlockedSlider = activeSlider;
                        unlockedSlider.__lpUnlocked = true;
                        unlockedSlider.classList.add('lp-slider-active');
                        if (window.parent.navigator && window.parent.navigator.vibrate) {
                            try { window.parent.navigator.vibrate(25); } catch (err) {}
                        }
                        dispatchUnlockEvent(origTarget, curX, curY);
                        timer = null;
                    }, HOLD_MS);
                }, { capture: true, passive: true });

                doc.addEventListener('touchmove', function(e) {
                    const slider = e.target && e.target.closest ? e.target.closest('[data-testid="stSlider"]') : null;
                    if (activeSlider && timer) {
                        const t = e.touches && e.touches[0];
                        if (t) {
                            curX = t.clientX;
                            curY = t.clientY;
                            if (Math.hypot(curX - startX, curY - startY) > MOVE_LIMIT) {
                                clearHold();
                            }
                        }
                    }
                    if (slider && !slider.__lpUnlocked) {
                        e.stopImmediatePropagation();
                    }
                }, { capture: true, passive: true });

                function onTouchFinish() {
                    clearHold();
                    setTimeout(releaseUnlock, 60);
                }
                doc.addEventListener('touchend', onTouchFinish, { capture: true, passive: true });
                doc.addEventListener('touchcancel', onTouchFinish, { capture: true, passive: true });

                ['pointerdown', 'pointermove', 'mousedown', 'click'].forEach(function(evtName) {
                    doc.addEventListener(evtName, function(e) {
                        const slider = e.target && e.target.closest ? e.target.closest('[data-testid="stSlider"]') : null;
                        if (!slider || slider.__lpUnlocked) return;
                        if (e.pointerType === 'touch' || (Date.now() - lastBlockedTouchTs < 650)) {
                            e.stopImmediatePropagation();
                        }
                    }, { capture: true });
                });
            } catch (err) {}
        })();
        </script>
        """,
        height=0,
    )


# -----------------------------------------------------------------------------
# 6. 메인 앱 실행 및 내비게이션
# -----------------------------------------------------------------------------
inject_mobile_slider_longpress_guard()

idx_refresh_slot, univ_refresh_slot = get_refresh_slots()

with st.spinner("KRX 실제 지수·선물 및 코스피 200 + 코스닥 200(총 400종목) 데이터를 불러오는 중입니다... (최초 1회 약 25~40초 소요)"):
    idx_data = load_index_data(idx_refresh_slot)
    fut_data = load_futures_data(idx_refresh_slot)
    hist_map, universe_df, breadth_pct, universe_source = load_krx_universe_data(univ_refresh_slot)

kospi_df = idx_data.get("KOSPI", pd.DataFrame())
kosdaq_df = idx_data.get("KOSDAQ", pd.DataFrame())
live_time_str = idx_data.get("LIVE_TIME", "")
latest_date = kospi_df.index[-1].strftime("%Y-%m-%d") if not kospi_df.empty else datetime.now(KST).strftime("%Y-%m-%d")
live_badge_txt = f" {live_time_str} 실시간" if live_time_str else ""
n_kospi = int((universe_df["시장"] == "KOSPI").sum()) if not universe_df.empty else 0
n_kosdaq = int((universe_df["시장"] == "KOSDAQ").sum()) if not universe_df.empty else 0

# 상단 헤더 (제목 + 개인 블로그 링크 + 데이터 기준일 및 실제 로드 종목 수)
st.markdown(
    f'<div class="main-title">바코드 지그미니!! '
    f'<a class="blog-link" href="{BLOG_URL}" target="_blank" rel="noopener noreferrer">{BLOG_LABEL} ↗</a>'
    f'<span class="sub-meta">데이터 {latest_date}{live_badge_txt} KRX 실제 기준 · {universe_source} · 분석 대상 {len(universe_df)}종목 (코스피 {n_kospi} / 코스닥 {n_kosdaq}) · 종목 2시간 주기 갱신</span></div>',
    unsafe_allow_html=True,
)

# 만약 일시적 네트워크 오류로 400종목이 다 로드되지 않았을 경우 즉시 재시도 안내 표시
if len(universe_df) < 150:
    warn_c1, warn_c2 = st.columns([4, 1])
    with warn_c1:
        st.warning(f"현재 {len(universe_df)}종목만 로드되었습니다 ({universe_source}). 오른쪽 버튼을 눌러 코스피 200 + 코스닥 200(400종목)을 다시 불러오세요.")
    with warn_c2:
        if st.button("🔄 400종목 다시 받기", type="primary", use_container_width=True):
            st.cache_data.clear()
            st.rerun()

# 상단 버튼형 탭 메뉴 + 우측 🔒 관리자 잠금 버튼
if "view" not in st.session_state:
    st.session_state["view"] = "시장 상황"
if "is_unlocked" not in st.session_state:
    st.session_state["is_unlocked"] = False
if "research_memo" not in st.session_state:
    st.session_state["research_memo"] = "오늘 시장 주도주 및 매매 복기 메모를 자유롭게 기록하세요."
if "chart_zoom_lock" not in st.session_state:
    st.session_state["chart_zoom_lock"] = True

nav_cols = st.columns([0.85, 1.15, 0.95, 0.9, 1.4, 1.15, 0.85, 1.75])

# 🏠 홈 버튼 (언제든 첫 화면 '시장 상황'으로 이동)
with nav_cols[0]:
    if st.button("🏠 홈", key="nav_home", type="secondary", use_container_width=True, help="첫 화면(시장 상황)으로 이동"):
        st.session_state["view"] = "시장 상황"
        st.rerun()

views = ["시장 상황", "스크리너", "차트북", "차트모양 검색기", "엑셀 내보내기"]
for col, v_name in zip(nav_cols[1:6], views):
    btn_type = "primary" if st.session_state["view"] == v_name else "secondary"
    if col.button(v_name, key=f"nav_{v_name}", type=btn_type, use_container_width=True):
        st.session_state["view"] = v_name
        st.rerun()

# 🔒 잠금 / 개인 연구 탭 버튼
with nav_cols[6]:
    lock_label = "🔓 연구" if st.session_state["is_unlocked"] else "🔒"
    lock_type = "primary" if st.session_state["view"] == "연구" else "secondary"
    if st.button(lock_label, key="nav_lock", type=lock_type, use_container_width=True, help="비밀번호 잠금 및 개인 연구 노트"):
        st.session_state["view"] = "연구"
        st.rerun()

# 📱 모바일 차트 확대 잠금 / 허용 전환 버튼
with nav_cols[7]:
    z_label = "📱 차트 잠금중" if st.session_state["chart_zoom_lock"] else "🔍 차트 확대허용"
    z_help = "잠금 시 모바일 스크롤 중 오작동 확대를 막습니다. 확대 허용 시 두 번 터치 또는 🏠 버튼으로 초기화됩니다."
    if st.button(z_label, key="nav_zoom_lock", type="secondary", use_container_width=True, help=z_help):
        st.session_state["chart_zoom_lock"] = not st.session_state["chart_zoom_lock"]
        st.rerun()

st.markdown("<hr style='margin: 10px 0 20px 0; border-color: #eceff3;'/>", unsafe_allow_html=True)

# -----------------------------------------------------------------------------
# VIEW 1: 시장 · 시장 상황
# -----------------------------------------------------------------------------
if st.session_state["view"] == "시장 상황":
    st.markdown(f"#### 지금 시장 <span style='font-size:0.9rem; color:#6b7280; font-weight:500;'>{latest_date} 기준</span>", unsafe_allow_html=True)

    def render_index_block(name: str, df: pd.DataFrame) -> str:
        if df.empty or len(df) < 2:
            return f"<div><b>{name}</b> 데이터를 불러오지 못했습니다.</div>"
        last = df.iloc[-1]
        prev = df.iloc[-2]
        price = float(last["Close"])
        pct = ((price - float(prev["Close"])) / max(1.0, float(prev["Close"]))) * 100
        regime = last["Regime"]
        streak = count_consecutive_regime(df["Regime"])
        badge_col = REGIME_COLORS.get(regime, "#64748b")
        pct_cls = "idx-up" if pct >= 0 else "idx-down"
        sign = "+" if pct >= 0 else ""

        pos20 = "위" if price >= last["EMA20"] else "아래"
        pos50 = "위" if price >= last["SMA50"] else "아래"
        pos150 = "위" if price >= last["SMA150"] else "아래"
        dist_cnt = int(df["DistDay"].tail(15).sum())
        high_1y = float(df["High"].tail(250).max())
        dd_1y = ((price - high_1y) / max(1.0, high_1y)) * 100

        return f"""
        <div>
          <div style="display:flex; align-items:center; justify-content:space-between;">
            <span class="idx-label">{name}</span>
            <div>
              <span class="regime-badge" style="background:{badge_col};">{regime}</span>
              <span style="font-size:0.82rem; color:#6b7280; margin-left:4px;">{streak}거래일째</span>
            </div>
          </div>
          <div style="margin-top:6px;">
            <span class="idx-price">{price:,.2f}</span>
            <span class="{pct_cls}">{sign}{pct:.2f}%</span>
          </div>
          <div class="ma-desc">종가가 20EMA {pos20} · 50SMA {pos50} · 150SMA {pos150}</div>
          <div class="dist-pill">분산일 {dist_cnt}번 (최근 15거래일) · 1년 고점 {dd_1y:.1f}%</div>
        </div>
        """

    c1, c2 = st.columns(2)
    with c1:
        st.markdown(f'<div class="market-card">{render_index_block("코스피", kospi_df)}</div>', unsafe_allow_html=True)
    with c2:
        st.markdown(f'<div class="market-card">{render_index_block("코스닥", kosdaq_df)}</div>', unsafe_allow_html=True)

    # 코스피200 선물 & 코스닥150 선물 현황 카드
    st.markdown("#### 선물 현황 <span style='font-size:0.88rem; color:#6b7280; font-weight:500;'>코스피200 · 코스닥150</span>", unsafe_allow_html=True)

    def render_futures_block(item: dict | None, fallback_title: str) -> str:
        if not item or item.get("df") is None or item["df"].empty:
            return f"<div><b>{fallback_title}</b> 데이터를 불러오지 못했습니다.</div>"
        df = item["df"]
        last = df.iloc[-1]
        price = item["price"]
        diff = item["diff"]
        pct = item["pct"]
        basis = item["basis"]
        regime = last["Regime"]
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

    # 흐름 기간 선택
    st.markdown("#### 흐름")
    period_label = st.selectbox("기간 선택", ["최근 1년", "최근 6개월", "최근 3개월"], label_visibility="collapsed", index=0)
    days_map = {"최근 1년": 250, "최근 6개월": 125, "최근 3개월": 60}
    days = days_map[period_label]

    # 국면 범례
    legend_html = "".join(
        f'<span class="legend-chip" style="background:{REGIME_COLORS[r]};">{r}</span>' for r in REGIME_ORDER
    )
    st.markdown(f'<div class="regime-legend"><strong>국면:</strong> {legend_html}</div>', unsafe_allow_html=True)

    # 국면 타임라인 바
    render_chart(build_regime_timeline_fig(kospi_df, kosdaq_df, days))

    # 하단 2컬럼 차트 (지수 추세 / 50SMA 위 종목 %)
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
# VIEW 2: 스크리너 (윌리엄 오닐 / 마크 미너비니 / 쿨라메기)
# -----------------------------------------------------------------------------
elif st.session_state["view"] == "스크리너":
    st.markdown("#### 🔍 3대 전설적 트레이더 KRX 실시간 스크리너")
    f1, f2, f3, f4 = st.columns([2.2, 1.2, 1.2, 1.4])
    with f1:
        strategy = st.selectbox(
            "전략 선택",
            ["윌리엄 오닐 (컵 위드 핸들)", "마크 미너비니 (트렌드 & VCP)", "크리스티안 쿨라메기 (브레이크아웃)"],
        )
    with f2:
        min_rs = st.slider("최소 RS 강도", 30, 95, 70)
    with f3:
        max_pullback = st.slider("최대 고점 괴리/수축 (%)", 5, 50, 20)
    with f4:
        search_q = st.text_input("종목명 / 섹터 검색", placeholder="예: 삼성전자, 방산")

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
        st.warning("현재 슬라이더 조건을 만족하는 종목이 없습니다. '최소 RS 강도'를 낮추거나 '최대 고점 괴리/수축 (%)'을 높여 보세요.")
    else:
        st.dataframe(
            scored[["코드", "종목명", "시장", "섹터", "시총(조)", "현재가", "등락률(%)", "매칭률(%)", "RS", "52주고점괴리(%)", "최근수축폭(%)", "ADR(%)", "20일거래대금(억)"]],
            use_container_width=True,
            hide_index=True,
        )

        # 1개 상세 보기 / 상위 6개 / 상위 12개 멀티 차트 선택
        chart_view_mode = st.radio(
            "차트 보기 방식",
            ["1개 상세 보기", "상위 6개 모아보기", "상위 12개 모아보기"],
            horizontal=True,
            key="scr_chart_view_mode",
        )

        if chart_view_mode == "1개 상세 보기":
            pick_name = st.selectbox("차트 상세 보기 종목 선택", scored["종목명"].tolist())
            pick_code = scored.loc[scored["종목명"] == pick_name, "코드"].iloc[0]
            if pick_code in hist_map:
                render_chart(
                    build_stock_candle_chart(hist_map[pick_code], f"{pick_name} ({pick_code}) 일봉 & 이동평균선", 120)
                )
        else:
            multi_n = 6 if chart_view_mode == "상위 6개 모아보기" else 12
            top_scored = scored.head(multi_n)
            st.caption(f"조건 충족 상위 **{len(top_scored)}종목** 일봉 차트 (매칭률 · RS 순)")
            m_cols = st.columns(2)
            for idx_m, (_, r) in enumerate(top_scored.iterrows()):
                code = r["코드"]
                if code not in hist_map:
                    continue
                m_title = (
                    f"{r['종목명']} ({code}) · {r['현재가']:,}원 ({r['등락률(%)']:+.2f}%) "
                    f"· 매칭 {r['매칭률(%)']}% · RS {r['RS']}"
                )
                with m_cols[idx_m % 2]:
                    render_chart(build_stock_candle_chart(hist_map[code], m_title, 120))

# -----------------------------------------------------------------------------
# VIEW 3: 차트북 (상위 주도주 2열 멀티 차트)
# -----------------------------------------------------------------------------
elif st.session_state["view"] == "차트북":
    st.markdown(
        f"#### 📖 주도주 차트북 <span style='font-size:0.88rem; color:#6b7280; font-weight:500;'>전체 {len(universe_df)}종목 대상 (코스피 {n_kospi} · 코스닥 {n_kosdaq})</span>",
        unsafe_allow_html=True,
    )
    c_opt1, c_opt2, c_opt3 = st.columns([1.1, 1.5, 2.0])
    with c_opt1:
        top_n = st.selectbox("표시 종목 수", [6, 10, 16, 24], index=0)
    with c_opt2:
        sort_by = st.selectbox("정렬 기준", ["RS 강도순", "당일 등락률순", "시가총액순", "20일 거래대금순"], index=0)
    with c_opt3:
        mkt_filter = st.radio("시장 필터", ["전체", "KOSPI", "KOSDAQ"], horizontal=True)

    cb_df = universe_df.copy()
    if mkt_filter != "전체":
        cb_df = cb_df[cb_df["시장"] == mkt_filter]

    sort_col_map = {
        "RS 강도순": "RS",
        "당일 등락률순": "등락률(%)",
        "시가총액순": "시총(조)",
        "20일 거래대금순": "20일거래대금(억)",
    }
    cb_df = cb_df.sort_values(by=sort_col_map[sort_by], ascending=False).head(top_n)

    cols = st.columns(2)
    for i, (_, r) in enumerate(cb_df.iterrows()):
        code = r["코드"]
        if code not in hist_map:
            continue
        title = f"{r['종목명']} ({code}) · {r['현재가']:,}원 ({r['등락률(%)']:+.2f}%) · RS {r['RS']}"
        with cols[i % 2]:
            render_chart(build_stock_candle_chart(hist_map[code], title, 100))

# -----------------------------------------------------------------------------
# VIEW 4: 차트모양 검색기 (실제 KRX 일봉 데이터 기반 패턴 매칭)
# -----------------------------------------------------------------------------
elif st.session_state["view"] == "차트모양 검색기":
    st.markdown(
        f"#### 🎨 차트모양 KRX 실시간 종목 검색기 <span style='font-size:0.88rem; color:#6b7280; font-weight:500;'>기준일 {latest_date} · 분석 대상 {len(universe_df)}종목 (코스피 {n_kospi} / 코스닥 {n_kosdaq})</span>",
        unsafe_allow_html=True,
    )

    left_sh, right_sh = st.columns([1.25, 1.0])
    with right_sh:
        preset_name = st.selectbox("시작 모양 (예시 패턴 선택)", list(SHAPE_PRESETS.keys()), index=0)
        period = st.slider("기간 (거래일) — 선택한 모양이 며칠짜리인지", 20, 180, 60, step=5)
        vol_weight = st.slider("거래대금 무게 (0이면 가격 모양만 비교)", 0.0, 1.0, 0.35, step=0.05)
        min_volat = st.slider("기간 안 최소 변동폭 (%)", 0, 60, 10, step=5)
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

    buffer = io.BytesIO()
    with pd.ExcelWriter(buffer, engine="openpyxl") as writer:
        universe_df.to_excel(writer, index=False, sheet_name="KRX_스크리닝")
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
    st.dataframe(universe_df, use_container_width=True, hide_index=True)

# -----------------------------------------------------------------------------
# VIEW 6: 🔒 비밀번호 잠금 & 개인 연구 노트
# -----------------------------------------------------------------------------
elif st.session_state["view"] == "연구":
    st.markdown("#### 🔒 개인 연구 서재 & 관리자 잠금")
    if not st.session_state["is_unlocked"]:
        st.info("개인 매매 일지와 비공개 전략 연구 노트를 보려면 비밀번호를 입력하세요.")
        pw_col1, pw_col2 = st.columns([2, 1])
        with pw_col1:
            pw_input = st.text_input("관리자 비밀번호", type="password", placeholder="비밀번호 입력")
        with pw_col2:
            st.write("")
            st.write("")
            if st.button("🔓 잠금 해제", type="primary", use_container_width=True):
                if pw_input == get_admin_password():
                    st.session_state["is_unlocked"] = True
                    st.success("잠금이 해제되었습니다.")
                    st.rerun()
                else:
                    st.error("비밀번호가 일치하지 않습니다.")
    else:
        top_r1, top_r2 = st.columns([4, 1])
        with top_r1:
            st.success("🔓 관리자 인증 완료 — 나만의 전략 연구 노트 및 데이터 캐시 제어")
        with top_r2:
            if st.button("🔒 다시 잠그기", use_container_width=True):
                st.session_state["is_unlocked"] = False
                st.rerun()

        st.markdown("##### 📝 나만의 시장 복기 & 매매 원칙 메모")
        memo_val = st.text_area("메모 내용", value=st.session_state["research_memo"], height=180, label_visibility="collapsed")
        st.session_state["research_memo"] = memo_val

        st.markdown("##### ⚡ KRX 데이터 캐시 즉시 새로고침")
        if st.button("🔄 서버 캐시 비우고 최신 KRX 데이터 다시 받기"):
            st.cache_data.clear()
            st.success("캐시를 초기화했습니다. 최신 KRX 데이터를 다시 불러옵니다.")
            st.rerun()
