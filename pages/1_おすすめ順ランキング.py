"""通貨ペア おすすめ順ランキング画面。

全10通貨ペアを日足基準で評価し、シグナルの強い順に並べて表示する。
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

from src.analysis_service import STANCE_BADGE, compute_ranking
from src.data_fetcher import PAIR_TICKERS

st.set_page_config(page_title="通貨ペア おすすめ順", page_icon="📈")

st.title("📈 通貨ペア おすすめ順")
st.caption(
    "全10通貨ペアを日足基準でルールベース評価し、シグナルの強い順（スコアの絶対値が大きい順）に"
    "並べています。様子見は自然と下位になります。このページを開いている間、5分ごとに自動で再評価します。"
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
        with st.container(border=True):
            st.markdown(f"**{rank}. {STANCE_BADGE[row['stance']]} {row['pair']}**")
            rr_text = f"RR 1:{row['rr']:.2f}" if row["rr"] >= 0 else "RR —"
            st.markdown(f"日足: {row['stance']}（スコア {row['score']:+.1f}） ｜ {rr_text}")
            st.caption(
                f"{STANCE_BADGE[row['hourly_stance']]} 1時間足: {row['hourly_stance']}"
                f"（スコア {row['hourly_score']:+.1f}）"
            )
            if st.button("このペアを見る", key=f"select_{row['pair']}", use_container_width=True):
                st.session_state.selected_pair = row["pair"]
                st.switch_page("app.py")


_render_ranking()
