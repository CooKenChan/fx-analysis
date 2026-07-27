"""為替データ取得・分析・通貨ペアランキングのキャッシュ付き共通ロジック。

app.py（メイン分析画面）とpages/1_おすすめ順ランキング.py（ランキング画面）の
両方から利用する。Streamlitのマルチページ機能では各ページが別スクリプトとして
実行されるため、共通ロジックはこのモジュールに集約する。
"""

import streamlit as st

from src.data_fetcher import PAIR_TICKERS, fetch_ohlc, price_decimals
from src.indicators import add_indicators
from src.mtf_analysis import analyze_mtf, classify_trend, resample_to_4h
from src.strategy import decide_stance
from src.support_resistance import detect_levels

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
    並び順の基準はあくまで日足だが、参考情報として1時間足の判定も併記する。
    """
    rows = []
    for pair in PAIR_TICKERS:
        try:
            _, stance = load_analysis(pair, "日足")
            _, hourly_stance = load_analysis(pair, "1時間足")
        except Exception:
            continue
        rr = stance.trade_plan.risk_reward_ratio if stance.trade_plan else -1
        rows.append(
            {
                "pair": pair,
                "stance": stance.stance,
                "score": stance.score,
                "rr": rr,
                "hourly_stance": hourly_stance.stance,
                "hourly_score": hourly_stance.score,
            }
        )

    rows.sort(key=lambda r: (-abs(r["score"]), -r["rr"]))
    return rows
