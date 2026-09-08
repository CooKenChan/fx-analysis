"""通貨ペア おすすめ順ランキング画面。

全10通貨ペアを3段階カスケード（①1時間足環境認識→②15分足セットアップ→
③5分足トリガー）で評価し、取引提案の状態が進んでいる順に並べて表示する。
スマートフォンの狭い画面でも崩れないよう、複数カラムのグリッドではなく
1ペア=1枚の縦積みカードで表示する。

このページを開いている間、5分ごと（内部キャッシュの有効期限と同じ間隔）に
自動で再評価する。st.fragment(run_every=...)によりランキング部分だけが
部分的に再実行されるため、ページ全体がちらつくことはない。
"""

from datetime import datetime
from zoneinfo import ZoneInfo

import streamlit as st

JST = ZoneInfo("Asia/Tokyo")

from src.analysis_service import STAGE_BADGE, STAGE_LABEL, STANCE_BADGE, compute_ranking
from src.data_fetcher import PAIR_TICKERS, price_decimals

st.set_page_config(page_title="通貨ペア おすすめ順", page_icon="📈")

st.title("📈 通貨ペア おすすめ順")
st.caption(
    "全10通貨ペアを3段階カスケードで評価し、取引提案の状態が進んでいる順"
    "（🔥提案発動中 → ⏳セットアップ待ち → 👁バイアスのみ → ➖提案なし）に並べています。"
    "このページを開いている間、5分ごとに自動で再評価します。"
)

if st.button("🔄 今すぐ再取得"):
    st.cache_data.clear()

if "selected_pair" not in st.session_state:
    st.session_state.selected_pair = next(iter(PAIR_TICKERS))


@st.fragment(run_every="5m")
def _render_ranking():
    # compute_ranking()自体もttl=300(5分)でキャッシュされているため、
    # このfragmentが5分ごとに再実行されるタイミングでキャッシュが
    # ちょうど失効し、自然に最新データへ再取得される。
    with st.spinner("全通貨ペアを評価中..."):
        ranking = compute_ranking()

    st.caption(f"最終更新: {datetime.now(JST).strftime('%H:%M:%S')}")

    for rank, row in enumerate(ranking, start=1):
        decimals = price_decimals(row["pair"])
        with st.container(border=True):
            st.markdown(f"**{rank}. {STAGE_BADGE[row['stage']]} {row['pair']}**")
            st.markdown(f"{STAGE_LABEL[row['stage']]}")
            if row["stage"] > 0:
                rr_text = f"RR 1:{row['rr']:.2f}" if row["rr"] >= 0 else "RR —"
                entry_text = f"エントリー目安 {row['entry']:.{decimals}f}" if row["entry"] is not None else ""
                st.caption(f"{STANCE_BADGE[row['stance']]} {row['stance']} ｜ {rr_text} ｜ {entry_text}")
            if st.button("このペアを見る", key=f"select_{row['pair']}", use_container_width=True):
                st.session_state.selected_pair = row["pair"]
                st.switch_page("app.py")


_render_ranking()
