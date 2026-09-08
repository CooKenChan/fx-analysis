"""為替データ取得・3段階カスケード判定・通貨ペアランキングのキャッシュ付き共通ロジック。

app.py（メイン提案画面）とpages/1_おすすめ順ランキング.py（ランキング画面）の
両方から利用する。Streamlitのマルチページ機能では各ページが別スクリプトとして
実行されるため、共通ロジックはこのモジュールに集約する。
"""

import streamlit as st

from src.data_fetcher import PAIR_TICKERS, fetch_ohlc, price_decimals
from src.indicators import add_indicators
from src.mtf_analysis import resample_to_4h
from src.strategy import decide_stance
from src.support_resistance import detect_levels

STAGE_BADGE = {3: "🔥", 2: "⏳", 1: "👁", 0: "➖"}
STAGE_LABEL = {
    3: "提案発動中",
    2: "準備中（セットアップ待ち）",
    1: "準備中（バイアスのみ）",
    0: "提案なし",
}
STANCE_BADGE = {"買い": "🟢", "売り": "🔴", "様子見": "🟡"}

# サポレジ検出パラメータ（データの粒度に応じて調整）。
# 4時間足はdoc/判定ロジック仕様.mdが最優先とするサポレジ候補
# （strategy.evaluate_hourly_bias()が4時間足を優先し1時間足にフォールバックする）。
SR_PARAMS = {
    "日足": {"window": 5, "tolerance_pct": 0.0015, "min_touches": 2},
    "4時間足": {"window": 5, "tolerance_pct": 0.0015, "min_touches": 2},
    "1時間足": {"window": 5, "tolerance_pct": 0.0007, "min_touches": 3},
}


@st.cache_data(ttl=300, show_spinner=False)
def load_data(pair: str, timeframe: str):
    df = fetch_ohlc(pair, timeframe)
    return add_indicators(df)


@st.cache_data(ttl=1800, show_spinner=False)
def load_hourly_data(pair: str):
    """1時間足データ（環境認識用）。頻繁な再取得は不要なため30分キャッシュする。"""
    return load_data(pair, "1時間足")


@st.cache_data(ttl=300, show_spinner=False)
def load_intraday_data(pair: str, timeframe: str):
    """15分足・5分足データ（セットアップ・トリガー用）。5分ごとに再取得する。"""
    return load_data(pair, timeframe)


@st.cache_data(ttl=300, show_spinner=False)
def load_cascade(pair: str):
    """選択した通貨ペアについて3段階カスケードを評価し、取引提案を組み立てる。

    Returns:
        (hourly_df, m15_df, m5_df, stance) のタプル
    """
    hourly_df = load_hourly_data(pair)
    m15_df = load_intraday_data(pair, "15分足")
    m5_df = load_intraday_data(pair, "5分足")

    four_h_df = add_indicators(resample_to_4h(hourly_df))
    levels_4h = detect_levels(four_h_df, **SR_PARAMS["4時間足"])
    levels_1h = detect_levels(hourly_df, **SR_PARAMS["1時間足"])
    stance = decide_stance(hourly_df, m15_df, m5_df, levels_4h, levels_1h, decimals=price_decimals(pair))

    return hourly_df, m15_df, m5_df, stance


@st.cache_data(ttl=300, show_spinner=False)
def compute_ranking():
    """全通貨ペアを評価し、取引提案の状態（段階）が進んでいる順に並べる。

    段階（stage）でティア分けし、各ティア内は以下でタイブレークする。
    - stage3（トリガー成立）: リスクリワード比が高い順
    - stage2（セットアップ成立）: 重要ラインへの近さ（ATR単位、近いほど上位）
    - stage1（バイアスのみ）: 次のレベルまでの値幅（ATR単位、広いほど上位）
    - stage0: 順位付けの対象外（末尾に表示）
    """
    rows = []
    for pair in PAIR_TICKERS:
        try:
            _, _, _, stance = load_cascade(pair)
        except Exception:
            continue

        bias = stance.bias
        rr = stance.trade_plan.risk_reward_ratio if stance.trade_plan else -1.0

        if stance.stage == 0 or bias.atr <= 0:
            tiebreak = -1.0
        elif stance.stage == 1:
            room = abs(bias.target_level["price"] - bias.current_price) if bias.target_level else 0.0
            tiebreak = room / bias.atr
        else:
            distance = abs(bias.current_price - bias.key_level["price"]) if bias.key_level else 0.0
            tiebreak = -(distance / bias.atr)  # 近いほど大きい値になるよう符号反転

        rows.append(
            {
                "pair": pair,
                "stance": stance.stance,
                "stage": stance.stage,
                "rr": rr,
                "tiebreak": tiebreak,
                "entry": stance.trade_plan.entry if stance.trade_plan else None,
            }
        )

    def sort_key(r):
        if r["stage"] == 3:
            return (-r["stage"], -r["rr"])
        return (-r["stage"], -r["tiebreak"])

    rows.sort(key=sort_key)
    return rows


@st.cache_data(ttl=300, show_spinner=False)
def compute_return_ranking(warmup_bars: int, max_holding_bars: int) -> list:
    """全通貨ペアを3段階カスケードでバックテストし、累計リターンの高い順にランク付けする。

    Args:
        warmup_bars: run_backtest()に渡すウォームアップ本数（5分足）
        max_holding_bars: run_backtest()に渡す最大保有本数（5分足）

    Returns:
        {"pair", "total_trades", "win_rate", "profit_factor", "total_return_pct"} のリスト
        （累計リターン降順。シグナルが0件のペアは0%として自然な順位に含まれる）
    """
    from src.backtest import run_backtest  # モジュールトップレベルだと循環importになるため関数内import

    rows = []
    for pair in PAIR_TICKERS:
        try:
            hourly_df = load_hourly_data(pair)
            m15_df = load_intraday_data(pair, "15分足")
            m5_df = load_intraday_data(pair, "5分足")
            result = run_backtest(
                hourly_df,
                m15_df,
                m5_df,
                decimals=price_decimals(pair),
                warmup_bars=warmup_bars,
                max_holding_bars=max_holding_bars,
            )
        except Exception:
            continue
        rows.append(
            {
                "pair": pair,
                "total_trades": result.total_trades,
                "win_rate": result.win_rate,
                "profit_factor": result.profit_factor,
                "total_return_pct": result.total_return_pct,
            }
        )

    rows.sort(key=lambda r: -r["total_return_pct"])
    return rows
