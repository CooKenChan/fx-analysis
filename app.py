"""FX売買方針提案アプリのStreamlitエントリーポイント（メイン分析画面）。

テクニカル指標・マルチタイムフレーム分析・サポート/レジスタンス分析を
ルールベースで組み合わせて売買方針を判定する（外部AI APIは使用しない）。
通貨ペアのおすすめ順ランキングは別画面（pages/1_おすすめ順ランキング.py）。
"""

import streamlit as st

from src.analysis_service import load_analysis
from src.charts import build_chart
from src.data_fetcher import INTERVAL_PERIOD_MAP, PAIR_TICKERS, price_decimals

st.set_page_config(page_title="FX売買方針提案", layout="wide")

STANCE_BADGE = {"買い": "🟢", "売り": "🔴", "様子見": "🟡"}


def main():
    st.title("💹 FX売買方針提案")
    st.caption("テクニカル指標・マルチタイムフレーム・サポレジ分析によるルールベースの参考情報ツールです。")

    if "selected_pair" not in st.session_state:
        st.session_state.selected_pair = next(iter(PAIR_TICKERS))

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
    st.plotly_chart(
        build_chart(df, stance.trade_plan, pair_label=pair),
        use_container_width=True,
        config={"scrollZoom": True},
    )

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
