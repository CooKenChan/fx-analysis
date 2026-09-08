"""バックテスト画面。

3段階カスケード判定エンジンを1時間足・15分足・5分足の実データに5分足の
粒度で当てはめ、③トリガー成立から利確/損切りまでをシミュレーションして
成績を表示する。
"""

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from src.analysis_service import load_hourly_data, load_intraday_data
from src.backtest import run_backtest
from src.data_fetcher import PAIR_TICKERS, price_decimals

st.set_page_config(page_title="バックテスト", page_icon="🧪")

st.title("🧪 バックテスト")
st.caption("3段階カスケード判定エンジンを過去データに当てはめたシミュレーション結果です。")
st.warning(
    "⚠️ yfinanceの制約により15分足・5分足データは**直近60日分**しか取得できません。"
    "そのため、このバックテストの検証件数は数十件規模に留まり、統計的な信頼性は"
    "限定的です（従来の日足バックテストのような数年規模の検証はできません）。"
)

if "selected_pair" not in st.session_state:
    st.session_state.selected_pair = next(iter(PAIR_TICKERS))

pair = st.selectbox(
    "通貨ペア",
    list(PAIR_TICKERS.keys()),
    key="selected_pair",
)
col1, col2 = st.columns(2)
warmup_bars = col1.number_input(
    "ウォームアップ本数（5分足）", min_value=20, max_value=500, value=100, step=10
)
max_holding_bars = col2.number_input(
    "最大保有本数（5分足、576本=48時間）", min_value=12, max_value=2000, value=576, step=12
)

decimals = price_decimals(pair)


@st.cache_data(ttl=300, show_spinner=False)
def _run(pair: str, warmup_bars: int, max_holding_bars: int):
    hourly_df = load_hourly_data(pair)
    m15_df = load_intraday_data(pair, "15分足")
    m5_df = load_intraday_data(pair, "5分足")
    decimals = price_decimals(pair)
    return run_backtest(
        hourly_df,
        m15_df,
        m5_df,
        decimals=decimals,
        warmup_bars=warmup_bars,
        max_holding_bars=max_holding_bars,
    )


try:
    with st.spinner("バックテストを実行中..."):
        result = _run(pair, warmup_bars, max_holding_bars)
except Exception as e:
    st.error(f"バックテストの実行に失敗しました: {e}")
    st.stop()

if result.total_trades == 0:
    st.info("この期間内に③トリガーが成立した取引はありませんでした。")
    st.stop()

st.subheader("📊 サマリ")
col1, col2, col3, col4, col5 = st.columns(5)
col1.metric("トレード数", f"{result.total_trades}")
col2.metric("勝率", f"{result.win_rate * 100:.1f}%")
pf_text = "∞" if result.profit_factor == float("inf") else f"{result.profit_factor:.2f}"
col3.metric("プロフィットファクター", pf_text)
col4.metric("累計リターン", f"{result.total_return_pct:+.2f}%")
col5.metric("最大ドローダウン", f"-{result.max_drawdown_pct:.2f}%")

st.subheader("📈 累積損益の推移")
curve = result.equity_curve
fig = go.Figure()
fig.add_trace(
    go.Scatter(
        x=[c["date"] if c["date"] is not None else "開始" for c in curve],
        y=[c["cum_pct"] for c in curve],
        mode="lines+markers",
        name="累積損益(%)",
    )
)
fig.update_layout(
    height=400,
    dragmode=False,
    margin=dict(t=20, b=20, l=40, r=20),
    yaxis_title="累積損益(%)",
)
st.plotly_chart(
    fig,
    use_container_width=True,
    config={"modeBarButtonsToRemove": ["zoom2d", "pan2d", "select2d", "lasso2d"]},
)

st.subheader("📋 トレード一覧")
rows = [
    {
        "エントリー日時": t.entry_date,
        "方向": t.direction,
        "指値": f"{t.entry:.{decimals}f}",
        "利確": f"{t.take_profit:.{decimals}f}",
        "損切り": f"{t.stop_loss:.{decimals}f}",
        "決済日時": t.exit_date,
        "決済理由": t.exit_reason,
        "決済価格": f"{t.exit_price:.{decimals}f}",
        "損益率": f"{t.pnl_pct * 100:+.2f}%",
    }
    for t in result.trades
]
st.dataframe(pd.DataFrame(rows), use_container_width=True, hide_index=True)

st.divider()
st.markdown("**このバックテストの前提・簡略化**")
st.caption(
    "- yfinanceの制約により15分足・5分足データは直近60日分しか取得できないため、"
    "検証できる期間・トレード数は限られています\n"
    "- 1時間足・15分足の窓は、現在の5分足バーの時点で既に確定（クローズ）しているバーのみを"
    "使用しています（未確定の足を使う先読みバイアスを避けるため）\n"
    "- ③トリガーはブレイクアウト成行/逆指値エントリーに相当するため、トリガー確定時点"
    "（その5分足バーの終値）で即座に約定したものとみなしています\n"
    "- 同一バーで利確・損切り双方に到達した場合は、保守的に損切りが先に約定したものとみなしています\n"
    "- 最大保有本数を超えても未決済の場合は、その時点の終値で強制決済しています\n"
    "- スプレッド・手数料・スリッページ・複利計算は考慮していません\n"
    "- 過去の成績は将来の成果を保証するものではありません"
)
