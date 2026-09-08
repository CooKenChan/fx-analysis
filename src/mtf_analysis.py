"""マルチタイムフレーム（MTF）トレンド分析。"""

import pandas as pd

TREND_UP = "上昇"
TREND_DOWN = "下降"
TREND_FLAT = "横ばい"


def resample_to_4h(df_1h: pd.DataFrame) -> pd.DataFrame:
    """1時間足OHLCVを4時間足にリサンプリングする。

    yfinanceが4時間足を直接提供しないため、1時間足から合成する。

    Args:
        df_1h: open/high/low/close/volume列を持つ1時間足DataFrame

    Returns:
        4時間足に集約したDataFrame
    """
    agg = {
        "open": "first",
        "high": "max",
        "low": "min",
        "close": "last",
        "volume": "sum",
    }
    return df_1h.resample("4h").agg(agg).dropna()


def classify_trend(df_with_indicators: pd.DataFrame, flat_threshold_pct: float = 0.0005) -> str:
    """直近のEMA20とEMA50の関係からトレンド方向を判定する。

    Args:
        df_with_indicators: indicators.add_indicators()適用済みのDataFrame
        flat_threshold_pct: この割合未満の乖離は「横ばい」とみなす

    Returns:
        "上昇" / "下降" / "横ばい"
    """
    latest = df_with_indicators.iloc[-1]
    ema20, ema50 = latest["ema20"], latest["ema50"]

    diff_pct = abs(ema20 - ema50) / ema50
    if diff_pct < flat_threshold_pct:
        return TREND_FLAT
    return TREND_UP if ema20 > ema50 else TREND_DOWN


def analyze_mtf(trends: dict) -> dict:
    """複数時間足のトレンド判定から多数決でMTFスコアを算出する。

    Args:
        trends: {"日足": "上昇", "4時間足": "下降", ...} のようなdict

    Returns:
        {"trends": trends, "mtf_score": int(-2〜+2), "summary": str}
    """
    up_count = sum(1 for t in trends.values() if t == TREND_UP)
    down_count = sum(1 for t in trends.values() if t == TREND_DOWN)

    if up_count == len(trends):
        score, summary = 2, "全時間足が上昇トレンドで一致しています。"
    elif down_count == len(trends):
        score, summary = -2, "全時間足が下降トレンドで一致しています。"
    elif up_count > down_count:
        score, summary = 1, "上昇方向の時間足が多いですが、一致はしていません。"
    elif down_count > up_count:
        score, summary = -1, "下降方向の時間足が多いですが、一致はしていません。"
    else:
        score, summary = 0, "時間足間でトレンドが分かれており方向感が不明瞭です。"

    return {"trends": trends, "mtf_score": score, "summary": summary}
