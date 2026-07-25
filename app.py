"""FX売買方針提案アプリ（USD/JPY）のStreamlitエントリーポイント。

テクニカル指標・マルチタイムフレーム分析・サポート/レジスタンス分析を
ルールベースで組み合わせて売買方針を判定する（外部AI APIは使用しない）。
"""

import streamlit as st

from src.charts import build_chart
from src.data_fetcher import INTERVAL_PERIOD_MAP, PAIR_TICKERS, fetch_ohlc, price_decimals
from src.indicators import add_indicators
from src.mtf_analysis import analyze_mtf, classify_trend, resample_to_4h
from src.strategy import decide_stance
from src.support_resistance import detect_levels

st.set_page_config(page_title="FX売買方針提案", layout="wide")

STANCE_BADGE = {"買い": "🟢", "売り": "🔴", "様子見": "🟡"}

# 足種ごとのサポレジ検出パラメータ（データの粒度に応じて調整）
SR_PARAMS = {
    "日足": {"window": 5, "tolerance_pct": 0.0015, "min_touches": 2},
    "1時間足": {"window": 3, "tolerance_pct": 0.0007, "min_touches": 2},
}


@st.cache_data(ttl=300, show_spinner=False)
def load_data(pair: str, timeframe: str):
    df = fetch_ohlc(pair, timeframe)
    return add_indicators(df)


@st.cache_data(ttl=300, show_spinner=False)
def load_analysis(pair: str, display_timeframe: str):
    daily_df = load_data(pair, "日足")
    hourly_df = load_data(pair, "1時間足")
    four_h_df = add_indicators(resample_to_4h(hourly_df))

    base_df = daily_df if display_timeframe == "日足" else hourly_df

    trends = {
        "日足": classify_trend(daily_df),
        "4時間足": classify_trend(four_h_df),
        "1時間足": classify_trend(hourly_df),
    }
    mtf = analyze_mtf(trends)

    levels = detect_levels(base_df, **SR_PARAMS[display_timeframe])
    stance = decide_stance(base_df, mtf, levels, decimals=price_decimals(pair))

    return base_df, stance


@st.cache_data(ttl=300, show_spinner=False)
def compute_ranking():
    """全通貨ペアを日足基準で評価し、シグナルの強い順にランク付けする。

    合計スコアの絶対値が大きいほどシグナルが強いとみなす（買い/売り判定の
    閾値が±3のため、様子見は自然と下位になる）。同点はリスクリワード比
    （様子見で取引プランがない場合は最下位扱い）でタイブレークする。
    """
    rows = []
    for pair in PAIR_TICKERS:
        try:
            _, stance = load_analysis(pair, "日足")
        except Exception:
            continue
        rr = stance.trade_plan.risk_reward_ratio if stance.trade_plan else -1
        rows.append({"pair": pair, "stance": stance.stance, "score": stance.score, "rr": rr})

    rows.sort(key=lambda r: (-abs(r["score"]), -r["rr"]))
    return rows


def _select_pair(pair: str):
    st.session_state.selected_pair = pair


def main():
    st.title("💹 FX売買方針提案")
    st.caption("テクニカル指標・マルチタイムフレーム・サポレジ分析によるルールベースの参考情報ツールです。")

    if "selected_pair" not in st.session_state:
        st.session_state.selected_pair = next(iter(PAIR_TICKERS))

    with st.expander("📈 通貨ペア おすすめ順（日足基準）", expanded=True):
        with st.spinner("全通貨ペアを評価中..."):
            ranking = compute_ranking()
        for rank, row in enumerate(ranking, start=1):
            col1, col2, col3, col4 = st.columns([1, 3, 2, 2])
            col1.markdown(f"**{rank}**")
            col2.markdown(f"{STANCE_BADGE[row['stance']]} **{row['pair']}** {row['stance']}（{row['score']:+d}）")
            col3.markdown(f"RR 1:{row['rr']:.2f}" if row["rr"] >= 0 else "—")
            col4.button(
                "選択", key=f"select_{row['pair']}", on_click=_select_pair, args=(row["pair"],)
            )

    with st.sidebar:
        st.header("設定")
        pair = st.selectbox("通貨ペア", list(PAIR_TICKERS.keys()), key="selected_pair")
        timeframe = st.selectbox("足種", list(INTERVAL_PERIOD_MAP.keys()))
        if st.button("🔄 再取得"):
            st.cache_data.clear()

    decimals = price_decimals(pair)

    try:
        with st.spinner("為替データを取得・分析中..."):
            df, stance = load_analysis(pair, timeframe)
    except Exception as e:
        st.error(f"データ取得・分析に失敗しました: {e}")
        return

    st.subheader(pair)
    st.plotly_chart(build_chart(df, stance.trade_plan, pair_label=pair), use_container_width=True)

    st.subheader("📊 売買方針")
    badge = STANCE_BADGE[stance.stance]
    st.markdown(f"### {badge} {stance.stance}　（スコア: {stance.score:+d}）")

    st.markdown("**根拠**")
    for reason in stance.reasons:
        st.markdown(f"- {reason}")

    st.subheader("💰 取引プラン")
    if stance.trade_plan is None:
        st.info("様子見のため、新規ポジションは見送りです。")
    else:
        plan = stance.trade_plan
        col1, col2, col3 = st.columns(3)
        col1.metric("新規指値", f"{plan.entry:.{decimals}f}")
        col2.metric("利確", f"{plan.take_profit:.{decimals}f}")
        col3.metric("損切り", f"{plan.stop_loss:.{decimals}f}")
        st.caption(f"リスクリワード比: 1 : {plan.risk_reward_ratio:.2f}")
        for note in plan.notes:
            st.markdown(f"- {note}")

    st.markdown("**マルチタイムフレーム判定**")
    st.table(stance.mtf["trends"])

    st.markdown("**サポート・レジスタンス**")
    support = stance.sr_levels["support"]
    resistance = stance.sr_levels["resistance"]
    col1, col2 = st.columns(2)
    with col1:
        if support:
            st.metric("直近サポート", f"{support['price']:.{decimals}f}", f"タッチ{support['touches']}回")
        else:
            st.metric("直近サポート", "検出なし")
    with col2:
        if resistance:
            st.metric("直近レジスタンス", f"{resistance['price']:.{decimals}f}", f"タッチ{resistance['touches']}回")
        else:
            st.metric("直近レジスタンス", "検出なし")

    if stance.cautions:
        st.markdown("**注意点**")
        for caution in stance.cautions:
            st.markdown(f"- {caution}")

    st.divider()
    st.caption(
        "⚠️ 本アプリはルールベースの分析による情報提供であり、投資助言ではありません。"
        "投資判断はご自身の責任で行ってください。"
    )


if __name__ == "__main__":
    main()
