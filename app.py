# ... existing code ...
import io
import json
import os
import re
import time
import urllib.request
# ... existing code ...
SCHEDULED_UPDATE_TIMES = [
    (9, 10),
    (12, 0),
    (15, 0),
    (15, 30),
    (18, 0),
    (20, 5),
]
CACHE_SCHEMA_VER = "v3_buy2_signal"

# 매수2국면 모의 매매일지 상수
SIM_JOURNAL_FILE = "buy2_sim_journal.json"
SIM_CAPITAL_PER_STOCK = 3_000_000
SIM_STOP_LOSS_PCT = -8.0
SIM_TAKE_PROFIT_PCT = 24.0
SIM_MAX_STOCKS = 30
SIM_MIN_MARCAP_TRIL = 0.5      # 시가총액 5,000억 이상 (0.5조)
SIM_MIN_TRADE_VAL_EOK = 100.0  # 하루 거래대금 100억 이상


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
    """매수2국면 조건 + 시총 5천억 이상 + 하루 거래대금 100억 이상 필터를 통과한 모의 매수 후보를 반환합니다."""
    if universe_df is None or universe_df.empty:
        return pd.DataFrame()
    scored = score_strategies(universe_df, "매수2국면", min_rs=60, max_pullback=6.0, strict_filter=True)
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

            # 매수 발생일 다음 거래일부터 실제 고가/저가를 스캔해 -8% 손절 / +24% 익절 판정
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


def get_refresh_slots() -> tuple[str, str]:
# ... existing code ...
if "research_memo" not in st.session_state:
    st.session_state["research_memo"] = "오늘 시장 주도주 및 매매 복기 메모를 자유롭게 기록하세요."
if "sim_journal" not in st.session_state:
    st.session_state["sim_journal"] = load_sim_journal_file()
if "chart_zoom_lock" not in st.session_state:
    st.session_state["chart_zoom_lock"] = True
# ... existing code ...
# VIEW 6: 연구 (관리자 로그인 후 모의 매매일지 · 키움증권 공식 REST API 연동 · 연구 노트 · 캐시 관리)
# -----------------------------------------------------------------------------
elif st.session_state["view"] == "연구":
    if not st.session_state.get("is_unlocked", False):
        st.markdown("#### 🔒 연구 (관리자 전용)")
        st.info("우측 상단 **`🔒`** 버튼 또는 아래 입력창에서 관리자 로그인 번호를 입력하시면 모의 매매일지, 연구 노트 및 키움증권 API 설정을 이용하실 수 있습니다.")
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
            st.markdown("#### 🔬 연구실 (모의 매매일지 · 키움 API · 복기 메모)")
        with top_r2:
            if st.button("🔒 관리자 로그아웃", use_container_width=True):
                st.session_state["is_unlocked"] = False
                st.rerun()

        tab_sim, tab_kw, tab_memo = st.tabs([
            "📒 매수2국면 모의 매매일지",
            "🏦 키움증권 API 설정",
            "📝 연구 메모 & 캐시",
        ])

        # --- TAB 1: 매수2국면 모의 매매일지 ---
        with tab_sim:
            st.caption(
                f"매매 규칙: **종목당 {SIM_CAPITAL_PER_STOCK:,}원 매수** · **손절 {SIM_STOP_LOSS_PCT:.0f}% / 익절 +{SIM_TAKE_PROFIT_PCT:.0f}% 자동 청산** · "
                f"**최대 {SIM_MAX_STOCKS}종목** · 매수 대상 필터: **시총 5,000억 이상 & 하루 거래대금 100억 이상**"
            )

            sim_entries = st.session_state.get("sim_journal", [])
            sim_df, sim_stat = evaluate_sim_journal(sim_entries, hist_map, universe_df)
            candidates_df = get_buy2_sim_candidates(universe_df)

            # 전체 누적 성과 KPI 카드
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

            # 일괄 자동 채우기 / 전체 초기화 / JSON 백업 버튼
            ac1, ac2, ac3 = st.columns([2.0, 1.0, 1.2])
            with ac1:
                if st.button(
                    f"✨ 매수2국면 조건 충족 종목 자동 추가 (최대 {SIM_MAX_STOCKS}종목)",
                    type="primary",
                    use_container_width=True,
                ):
                    if candidates_df.empty:
                        st.warning("현재 시총 5천억 이상 & 거래대금 100억 이상인 매수2국면 후보 종목이 없습니다.")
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

            # 개별 종목 추가 & 삭제 영역
            add_col, del_col = st.columns([1.45, 1.0])
            with add_col:
                with st.expander("➕ 종목 개별 추가 (시총 5천억↑ · 거래대금 100억↑)", expanded=False):
                    if len(sim_entries) >= SIM_MAX_STOCKS:
                        st.warning(f"최대 {SIM_MAX_STOCKS}종목까지 등록할 수 있습니다. 기존 종목을 삭제한 뒤 추가해 주세요.")
                    else:
                        pool_mode = st.radio(
                            "후보 범위",
                            ["매수2국면 조건 충족 종목", "전체 필터 통과 종목 (시총 5천억↑·거래대금 100억↑)"],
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

            # 모의 매매일지 결과 표 출력
            if sim_df.empty:
                st.info(
                    "아직 모의 매매일지에 등록된 종목이 없습니다. 위의 **`✨ 매수2국면 조건 충족 종목 자동 추가`** 버튼을 누르거나 개별 종목을 추가해 보세요."
                )
            else:
                st.dataframe(sim_df, use_container_width=True, hide_index=True)

            # 현재 필터를 통과한 매수2국면 후보 미리보기
            with st.expander(f"📋 현재 매수2국면 모의매수 후보 목록 ({len(candidates_df)}종목 · 시총 5천억↑ & 거래대금 100억↑)", expanded=False):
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

        # --- TAB 2: 키움증권 공식 REST API 설정 ---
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
                    f"""
                    1. **[키움증권 REST API 포털(openapi.kiwoom.com)](https://openapi.kiwoom.com)** 로그인 → **모의투자 또는 실전투자 신청** → **AppKey / SecretKey 발급**
                    2. **IP 등록 안내**: 키움 REST API는 접속 IP 등록이 필요합니다. 현재 이 사이트 서버의 외부 IP는 **`{server_ip}`** 입니다. *(Streamlit 무료 클라우드는 재시작 시 IP가 바뀔 수 있으므로, 고정 IP가 필요하면 로컬 PC 실행이나 고정 IP 서버를 권장합니다.)*
                    3. **매번 입력하지 않고 영구 저장하기**: Streamlit Cloud 우측 하단 **`Manage app`** → **`⋮`** → **`Settings`** → **`Secrets`**에 아래 내용을 입력하고 저장하세요.
                    \\`\\`\\`toml
                    ADMIN_PASSWORD = "원하는_관리자_비밀번호"
                    KIWOOM_ENV = "mock"          # 실전투자 시 "real"
                    KIWOOM_APP_KEY = "발급받은_앱키"
                    KIWOOM_SECRET_KEY = "발급받은_시크릿키"
                    \\`\\`\\`
                    """
                )

        # --- TAB 3: 연구 메모 & 캐시 관리 ---
        with tab_memo:
            st.markdown("##### 📝 나만의 시장 복기 & 매매 원칙 메모")
            memo_val = st.text_area("메모 내용", value=st.session_state["research_memo"], height=160, label_visibility="collapsed")
            st.session_state["research_memo"] = memo_val

            st.markdown("##### ⚡ KRX 데이터 캐시 즉시 새로고침")
            if st.button("🔄 서버 캐시 비우고 최신 KRX 데이터 다시 받기"):
                st.cache_data.clear()
                st.success("캐시를 초기화했습니다. 최신 KRX 데이터를 다시 불러옵니다.")
                st.rerun()
