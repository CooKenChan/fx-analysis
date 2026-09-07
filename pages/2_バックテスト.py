"""バックテスト画面。

既存のルールベース判定エンジンを過去の日足データにそのまま当てはめ、
シグナル発生から利確/損切りまでをシミュレーションして成績を表示する。
"""

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from src.analysis_service import load_data
from src.backtest import run_backtest
from src.data_fetcher import PAIR_TICKERS, price_decimals

st.set_page_config(page_title="バックテスト", page_icon="🧪")

st.title("🧪 バックテスト")
st.caption("既存のルールベース判定エンジンを過去の日足データに当てはめたシミュレーション結果です。")

if "selected_pair" not in st.session_state:
    st.session_state.selected_pair = next(iter(PAIR_TICKERS))

pair = st.selectbox(
    "通貨ペア",
    list(PAIR_TICKERS.keys()),
    key="selected_pair",
)
col1, col2, col3 = st.columns(3)
warmup = col1.number_input("ウォームアップ日数", min_value=30, max_value=200, value=60, step=10)
max_holding_days = col2.number_input("最大保有日数", min_value=1, max_value=60, value=20, step=1)
entry_expiry_days = col3.number_input("指値の有効期限（日）", min_value=1, max_value=30, value=10, step=1)

decimals = price_decimals(pair)


@st.cache_data(ttl=300, show_spinner=False)
def _run(pair: str, warmup: int, max_holding_days: int, entry_expiry_days: int):
    df = load_data(pair, "日足")
    decimals = price_decimals(pair)
    return run_backtest(
        df,
        decimals=decimals,
        warmup=warmup,
        max_holding_days=max_holding_days,
        entry_expiry_days=entry_expiry_days,
    )


try:
    with st.spinner("バックテストを実行中..."):
        result = _run(pair, warmup, max_holding_days, entry_expiry_days)
except Exception as e:
    st.error(f"バックテストの実行に失敗しました: {e}")
    st.stop()

if result.total_trades == 0:
    st.info("この期間内にシグナルは発生しませんでした。")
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
        "エントリー日": t.entry_date,
        "方向": t.direction,
        "指値": f"{t.entry:.{decimals}f}",
        "利確": f"{t.take_profit:.{decimals}f}",
        "損切り": f"{t.stop_loss:.{decimals}f}",
        "決済日": t.exit_date,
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
    "- MTF判定は1時間足データの取得期間が短いため、日足トレンドを3時間足すべての代用値として近似しています（実運用のMTF判定とは異なります）\n"
    "- 新規指値は、シグナル発生後に実際に価格がその水準へ到達した日に約定したものとして扱います"
    "（指値の有効期限を超えても到達しなければ、その注文は不成立として扱います）。"
    "損切り・利確はシグナル発生時点の水準のまま固定します（実際のIFD-OCO注文と同様、約定を待つ間に条件を再計算することはありません）\n"
    "- 同日に利確・損切り双方に到達した場合は、保守的に損切りが先に約定したものとみなしています\n"
    "- 最大保有日数を超えても未決済の場合は、その時点の終値で強制決済しています\n"
    "- スプレッド・手数料・スリッページ・複利計算は考慮していません\n"
    "- 過去の成績は将来の成果を保証するものではありません"
)
