"""グランビルの法則（移動平均線と価格の位置関係）による売買シグナル分析。

古典的な8パターンのうち、MAからの大きな乖離を根拠にした逆張り反発の
2パターン（買い④・売り④）は、既存のRSI・ボリンジャーバンドの
「買われすぎ/売られすぎ」判定と実質的に同じ情報のため対象外とし、
MAとの位置関係・傾きのみに基づく6パターン（買い①〜③・売り①〜③）を扱う。
1回の判定で最も強いパターンを1つだけ返す（スコアの重複加算はしない）。

基準線は既存指標のEMA20をそのまま使う（新規指標を追加しない）。
"""

import pandas as pd

BUY_1 = "グランビル買い①（上昇転換での上抜け）"
BUY_2 = "グランビル買い②（押し目からの回復）"
BUY_3 = "グランビル買い③（支持線での反発）"
SELL_1 = "グランビル売り①（下降転換での下抜け）"
SELL_2 = "グランビル売り②（戻りからの反落）"
SELL_3 = "グランビル売り③（抵抗線での反落）"

NO_SIGNAL = {"pattern": None, "score": 0, "reason": None, "caution": None}

# MAの傾きが「横ばい」とみなせる変化率の閾値（これ未満の変化は方向なしとする）
SLOPE_LOOKBACK = 5
FLAT_THRESHOLD_PCT = 0.0005

# 押し目/戻り・支持線/抵抗線での反発を判定する際に遡る本数
TOUCH_LOOKBACK = 5
# MAへの「接近」とみなす価格乖離の許容範囲
NEAR_MA_PCT = 0.001


def _ma_slope(df: pd.DataFrame) -> str:
    if len(df) <= SLOPE_LOOKBACK:
        return "横ばい"

    ma_now = df["ema20"].iloc[-1]
    ma_prev = df["ema20"].iloc[-1 - SLOPE_LOOKBACK]
    if ma_prev == 0:
        return "横ばい"

    change = (ma_now - ma_prev) / ma_prev
    if change > FLAT_THRESHOLD_PCT:
        return "上昇"
    if change < -FLAT_THRESHOLD_PCT:
        return "下降"
    return "横ばい"


def detect_granville_signal(df: pd.DataFrame) -> dict:
    """直近の価格とEMA20の位置関係からグランビルの法則のシグナルを検出する。

    Args:
        df: close列とema20列を持つDataFrame（末尾が最新）

    Returns:
        {"pattern": str or None, "score": int, "reason": str or None, "caution": str or None}
    """
    min_len = SLOPE_LOOKBACK + TOUCH_LOOKBACK + 1
    if len(df) < min_len:
        return NO_SIGNAL

    curr = df.iloc[-1]
    prev = df.iloc[-2]
    slope = _ma_slope(df)
    recent = df.iloc[-(TOUCH_LOOKBACK + 1) : -1]

    # 買い①: MAが下降ではない（横ばい/上昇）中で、前足まではMA以下、
    # 当該足でMAを上抜け
    if slope != "下降" and prev["close"] <= prev["ema20"] and curr["close"] > curr["ema20"]:
        return {
            "pattern": BUY_1,
            "score": 2,
            "reason": f"{BUY_1}が出現（+2）",
            "caution": None,
        }

    # 売り①: 買い①の逆
    if slope != "上昇" and prev["close"] >= prev["ema20"] and curr["close"] < curr["ema20"]:
        return {
            "pattern": SELL_1,
            "score": -2,
            "reason": f"{SELL_1}が出現（-2）",
            "caution": None,
        }

    # 買い②: MA上昇中、現在値はMA上だが、直近数本のうちに一時的にMAを
    # 割り込んだ後に回復した（押し目からの回復）
    if slope == "上昇" and curr["close"] > curr["ema20"]:
        if (recent["close"] < recent["ema20"]).any():
            return {
                "pattern": BUY_2,
                "score": 1,
                "reason": f"{BUY_2}が出現（+1）",
                "caution": None,
            }

    # 売り②: 買い②の逆
    if slope == "下降" and curr["close"] < curr["ema20"]:
        if (recent["close"] > recent["ema20"]).any():
            return {
                "pattern": SELL_2,
                "score": -1,
                "reason": f"{SELL_2}が出現（-1）",
                "caution": None,
            }

    # 買い③: MA上昇中、直近はMAを割り込まずに推移しつつMAへ接近し、
    # そこから再び上向きに転じた（支持線での反発）
    if slope == "上昇" and curr["close"] > curr["ema20"]:
        never_crossed_below = (recent["close"] >= recent["ema20"]).all()
        approached = ((recent["close"] - recent["ema20"]) / recent["ema20"] <= NEAR_MA_PCT).any()
        turning_up = curr["close"] > prev["close"]
        if never_crossed_below and approached and turning_up:
            return {
                "pattern": BUY_3,
                "score": 1,
                "reason": f"{BUY_3}が出現（+1）",
                "caution": None,
            }

    # 売り③: 買い③の逆
    if slope == "下降" and curr["close"] < curr["ema20"]:
        never_crossed_above = (recent["close"] <= recent["ema20"]).all()
        approached = ((recent["ema20"] - recent["close"]) / recent["ema20"] <= NEAR_MA_PCT).any()
        turning_down = curr["close"] < prev["close"]
        if never_crossed_above and approached and turning_down:
            return {
                "pattern": SELL_3,
                "score": -1,
                "reason": f"{SELL_3}が出現（-1）",
                "caution": None,
            }

    return NO_SIGNAL
