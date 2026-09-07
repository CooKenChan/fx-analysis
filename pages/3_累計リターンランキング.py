"""通貨ペア 累計リターンランキング画面。

全10通貨ペアを日足でバックテストし、累計リターンの高い順に一覧表示する。
バックテストは過去データに基づくため、おすすめ順ランキング画面のような
5分ごとの自動更新は行わず、手動で再計算する方式とする。
"""

import streamlit as st

from src.analysis_service import compute_return_ranking
from src.data_fetcher import PAIR_TICKERS

st.set_page_config(page_title="累計リターンランキング", page_icon="🏆")

st.title("🏆 累計リターンランキング")
st.caption(
    "全10通貨ペアを日足でバックテストし、累計リターンの高い順に並べています。"
    "既存のルールベース判定エンジンをそのまま過去データに当てはめたシミュレーション結果であり、"
    "将来の成果を保証するものではありません。"
)

if "selected_pair" not in st.session_state:
    st.session_state.selected_pair = next(iter(PAIR_TICKERS))

col1, col2, col3 = st.columns(3)
warmup = col1.number_input("ウォームアップ日数", min_value=30, max_value=200, value=60, step=10)
max_holding_days = col2.number_input("最大保有日数", min_value=1, max_value=60, value=20, step=1)
entry_expiry_days = col3.number_input("指値の有効期限（日）", min_value=1, max_value=30, value=10, step=1)

if st.button("🔄 今すぐ再計算"):
    st.cache_data.clear()

with st.spinner("全通貨ペアをバックテスト中..."):
    ranking = compute_return_ranking(warmup, max_holding_days, entry_expiry_days)

for rank, row in enumerate(ranking, start=1):
    with st.container(border=True):
        st.markdown(f"**{rank}. {row['pair']}**")
        has_trades = row["total_trades"] > 0
        pf_text = "∞" if row["profit_factor"] == float("inf") else f"{row['profit_factor']:.2f}"
        col1, col2 = st.columns(2)
        col1.metric(
            "累計リターン",
            f"{row['total_return_pct']:+.2f}%",
            delta=f"{row['total_return_pct']:+.2f}%" if has_trades else None,
            delta_color="normal",
        )
        col2.metric("勝率", f"{row['win_rate'] * 100:.1f}%" if has_trades else "—")
        st.caption(f"プロフィットファクター: {pf_text} ｜ トレード数: {row['total_trades']}件")
        if st.button("このペアの詳細を見る", key=f"select_{row['pair']}", use_container_width=True):
            st.session_state.selected_pair = row["pair"]
            st.switch_page("pages/2_バックテスト.py")
