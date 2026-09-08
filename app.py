"""FX取引提案アプリのStreamlitエントリーポイント（メイン提案画面）。

1時間足（環境認識）→15分足（セットアップ）→5分足（トリガー）の3段階カスケードを
ルールベースで評価し、選択した通貨ペアについて取引提案を1つ組み立てる
（外部AI APIは使用しない）。このアプリは複数ペアの「シグナル検知」ではなく、
選択中の1ペアに対する「取引提案」を主目的とする。
通貨ペアのおすすめ順ランキングは別画面（pages/1_おすすめ順ランキング.py）。
"""

import pandas as pd
import streamlit as st

from src.analysis_service import load_cascade
from src.charts import build_chart
from src.data_fetcher import PAIR_TICKERS, price_decimals
from src.strategy import HOLD

st.set_page_config(page_title="FX取引提案", layout="wide")

# チャート表示期間の選択肢（足種ごと）。値は「直近何日分を表示するか」、
# Noneは全期間。ジェスチャー操作（ピンチ/スクロール/レンジスライダー）は
# PC・スマホ双方で操作しづらいという指摘を受け、明示的なボタンで
# 表示範囲を絞り込む方式に統一した。
PERIOD_OPTIONS = {
    "1時間足": {"1週間": 7, "2週間": 14, "1ヶ月": 30, "3ヶ月": 90, "全期間": None},
    "15分足": {"1日": 1, "3日": 3, "1週間": 7, "全期間": None},
    "5分足": {"1日": 1, "3日": 3, "1週間": 7, "全期間": None},
}
DEFAULT_PERIOD = {"1時間足": "1ヶ月", "15分足": "3日", "5分足": "1日"}


def _filter_by_period(df: pd.DataFrame, timeframe: str, period: str) -> pd.DataFrame:
    days = PERIOD_OPTIONS[timeframe][period]
    if days is None:
        return df
    cutoff = df.index[-1] - pd.Timedelta(days=days)
    return df[df.index >= cutoff]


def _render_stage_section(title: str, reached: bool, ready_or_direction_ok: bool, reasons: list):
    """判断根拠セクション1段分を描画する。

    Args:
        title: セクション見出し
        reached: この段階の評価が意味を持つか（前段が成立しているか）
        ready_or_direction_ok: この段階自体が成立しているか
        reasons: 表示する理由リスト
    """
    if not reached:
        icon = "⏸️"
    elif ready_or_direction_ok:
        icon = "✅"
    else:
        icon = "🕓"

    with st.container(border=True):
        st.markdown(f"**{icon} {title}**")
        for reason in reasons:
            st.caption(f"- {reason}")


def main():
    st.title("💹 FX取引提案")
    st.caption(
        "1時間足（環境認識）→15分足（セットアップ）→5分足（トリガー）の3段階カスケードで、"
        "選択した通貨ペアの取引提案を組み立てるルールベースの参考情報ツールです。"
    )

    if "selected_pair" not in st.session_state:
        st.session_state.selected_pair = next(iter(PAIR_TICKERS))

    with st.sidebar:
        st.header("設定")
        pair = st.selectbox("通貨ペア", list(PAIR_TICKERS.keys()), key="selected_pair")
        if st.button("🔄 再取得"):
            st.cache_data.clear()

    decimals = price_decimals(pair)

    try:
        with st.spinner("為替データを取得・分析中..."):
            hourly_df, m15_df, m5_df, stance = load_cascade(pair)
    except Exception as e:
        st.error(f"データ取得・分析に失敗しました: {e}")
        return

    st.subheader(pair)

    # --- 取引提案（主役セクション） ---
    st.markdown("## 📋 取引提案")
    bias, setup, trigger = stance.bias, stance.setup, stance.trigger

    if stance.stance == HOLD:
        st.info("現在、明確な取引提案はありません。")
    elif stance.stage == 3:
        st.success(f"✅ {stance.stance}提案（提案発動中）")
    elif stance.stage == 2:
        st.warning(f"🕓 {stance.stance}方向を準備中（③5分足のトリガー成立を待機中）")
    else:
        st.warning(f"🕓 {stance.stance}方向を準備中（②15分足のセットアップ成立を待機中）")

    if stance.trade_plan:
        plan = stance.trade_plan
        col1, col2, col3 = st.columns(3)
        col1.metric("エントリー目安", f"{plan.entry:.{decimals}f}")
        col2.metric("利確目標", f"{plan.take_profit:.{decimals}f}")
        col3.metric("損切り目安", f"{plan.stop_loss:.{decimals}f}")
        st.caption(f"リスクリワード比: 1 : {plan.risk_reward_ratio:.2f}")
        for note in plan.notes:
            st.markdown(f"- {note}")

    if stance.cautions:
        for caution in stance.cautions:
            st.caption(f"⚠️ {caution}")

    # --- 判断の根拠（3段階カスケードの詳細） ---
    st.markdown("## 🔍 判断の根拠")
    _render_stage_section("①1時間足 環境認識", True, stance.stage >= 1, bias.reasons)
    _render_stage_section("②15分足 セットアップ", stance.stage >= 1, setup.ready, setup.reasons)
    _render_stage_section("③5分足 トリガー", stance.stage >= 2, trigger.ready, trigger.reasons)

    # --- チャート ---
    st.markdown("## 📈 チャート")
    dataframes = {"1時間足": hourly_df, "15分足": m15_df, "5分足": m5_df}
    tabs = st.tabs(list(dataframes.keys()))
    for tab, timeframe in zip(tabs, dataframes.keys()):
        with tab:
            period_choices = list(PERIOD_OPTIONS[timeframe].keys())
            period = st.segmented_control(
                "表示期間",
                period_choices,
                default=DEFAULT_PERIOD[timeframe],
                key=f"period_{timeframe}",
            )
            if not period:
                period = DEFAULT_PERIOD[timeframe]
            display_df = _filter_by_period(dataframes[timeframe], timeframe, period)
            st.plotly_chart(
                build_chart(
                    display_df,
                    stance.trade_plan,
                    pair_label=pair,
                    sr_levels=stance.sr_levels,
                ),
                use_container_width=True,
                config={"modeBarButtonsToRemove": ["zoom2d", "pan2d", "select2d", "lasso2d"]},
                key=f"chart_{timeframe}",
            )

    st.divider()
    st.caption(
        "⚠️ 本アプリはルールベースの分析による情報提供であり、投資助言ではありません。"
        "投資判断はご自身の責任で行ってください。"
    )


if __name__ == "__main__":
    main()
