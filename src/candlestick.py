"""ローソク足の形状（プライスアクション）パターン分析。

直近1〜3本の値動きから、テクニカル分析で広く知られる反転・継続パターンを検出する。
3本足パターン（明けの明星/宵の明星/赤三兵/三羽烏）が最も確認度が高いため最優先で判定し、
該当しなければ2本足（包み足）→1本足（ハンマー/首吊り線/十字線）の順に判定する。
1回の判定で最も強いパターンを1つだけ返す（スコアの重複加算はしない）。
"""

import pandas as pd

MORNING_STAR = "明けの明星"
EVENING_STAR = "宵の明星"
THREE_WHITE_SOLDIERS = "赤三兵"
THREE_BLACK_CROWS = "三羽烏"
BULLISH_ENGULFING = "陽の包み足"
BEARISH_ENGULFING = "陰の包み足"
HAMMER = "ハンマー"
HANGING_MAN = "首吊り線"
DOJI = "十字線"

NO_PATTERN = {"pattern": None, "score": 0, "reason": None, "caution": None}

# 包み足・明けの明星/宵の明星・赤三兵/三羽烏で「反転/継続を主張する側」の実体に
# 課す最低サイズ（直近ATRに対する比率）。この下限がないと、実体がATRに対して
# 数%しかない誤差レベルの値動きでも形状条件だけを満たしてパターン成立してしまう
# （実データで確認済み: 検出された包み足は軒並み実体がATRの数%〜十数%だった）。
MIN_BODY_ATR_RATIO = 0.3


def _body(candle) -> float:
    return abs(candle["close"] - candle["open"])


def _range(candle) -> float:
    return candle["high"] - candle["low"]


def _is_bullish(candle) -> bool:
    return candle["close"] > candle["open"]


def _is_bearish(candle) -> bool:
    return candle["close"] < candle["open"]


def _detect_three_candle(df: pd.DataFrame) -> dict:
    if len(df) < 3:
        return NO_PATTERN

    c1, c2, c3 = df.iloc[-3], df.iloc[-2], df.iloc[-1]
    body1, body2, body3 = _body(c1), _body(c2), _body(c3)
    range1, range2 = _range(c1), _range(c2)
    atr = c3["atr14"]
    if atr <= 0:
        return NO_PATTERN
    min_body = atr * MIN_BODY_ATR_RATIO

    # 明けの明星: 大陰線 → 実体の小さい星（1本目の実体より下） → 陽線で半値以上戻す
    if (
        range1 > 0
        and _is_bearish(c1)
        and body1 >= range1 * 0.6
        and body1 >= min_body
        and range2 > 0
        and body2 <= range2 * 0.3
        and max(c2["open"], c2["close"]) < c1["close"]
        and _is_bullish(c3)
        and body3 >= min_body
        and c3["close"] >= (c1["open"] + c1["close"]) / 2
    ):
        return {
            "pattern": MORNING_STAR,
            "score": 2,
            "reason": f"{MORNING_STAR}（大陰線→小さな星→陽線の3本パターン）が出現し反転上昇を示唆（+2）",
            "caution": None,
        }

    # 宵の明星: 大陽線 → 実体の小さい星（1本目の実体より上） → 陰線で半値以上押し戻す
    if (
        range1 > 0
        and _is_bullish(c1)
        and body1 >= range1 * 0.6
        and body1 >= min_body
        and range2 > 0
        and body2 <= range2 * 0.3
        and min(c2["open"], c2["close"]) > c1["close"]
        and _is_bearish(c3)
        and body3 >= min_body
        and c3["close"] <= (c1["open"] + c1["close"]) / 2
    ):
        return {
            "pattern": EVENING_STAR,
            "score": -2,
            "reason": f"{EVENING_STAR}（大陽線→小さな星→陰線の3本パターン）が出現し反転下降を示唆（-2）",
            "caution": None,
        }

    # 赤三兵: 3本連続陽線、終値が切り上がり、各始値が前の実体内
    if (
        _is_bullish(c1)
        and _is_bullish(c2)
        and _is_bullish(c3)
        and body1 >= min_body
        and body2 >= min_body
        and body3 >= min_body
        and c2["close"] > c1["close"]
        and c3["close"] > c2["close"]
        and c1["open"] <= c2["open"] <= c1["close"]
        and c2["open"] <= c3["open"] <= c2["close"]
    ):
        return {
            "pattern": THREE_WHITE_SOLDIERS,
            "score": 1,
            "reason": f"{THREE_WHITE_SOLDIERS}（3本連続陽線で終値切り上がり）が出現し上昇継続を示唆（+1）",
            "caution": None,
        }

    # 三羽烏: 3本連続陰線、終値が切り下がり、各始値が前の実体内
    if (
        _is_bearish(c1)
        and _is_bearish(c2)
        and _is_bearish(c3)
        and body1 >= min_body
        and body2 >= min_body
        and body3 >= min_body
        and c2["close"] < c1["close"]
        and c3["close"] < c2["close"]
        and c1["close"] <= c2["open"] <= c1["open"]
        and c2["close"] <= c3["open"] <= c2["open"]
    ):
        return {
            "pattern": THREE_BLACK_CROWS,
            "score": -1,
            "reason": f"{THREE_BLACK_CROWS}（3本連続陰線で終値切り下がり）が出現し下落継続を示唆（-1）",
            "caution": None,
        }

    return NO_PATTERN


def _detect_two_candle(df: pd.DataFrame) -> dict:
    if len(df) < 2:
        return NO_PATTERN

    prev, curr = df.iloc[-2], df.iloc[-1]
    atr = curr["atr14"]
    if atr <= 0:
        return NO_PATTERN
    min_body = atr * MIN_BODY_ATR_RATIO
    curr_body = _body(curr)

    if (
        curr_body >= min_body
        and _is_bullish(curr)
        and _is_bearish(prev)
        and curr["open"] < prev["close"]
        and curr["close"] > prev["open"]
    ):
        return {
            "pattern": BULLISH_ENGULFING,
            "score": 2,
            "reason": f"{BULLISH_ENGULFING}（前足を丸ごと飲み込む陽線）が出現し反転上昇を示唆（+2）",
            "caution": None,
        }

    if (
        curr_body >= min_body
        and _is_bearish(curr)
        and _is_bullish(prev)
        and curr["open"] > prev["close"]
        and curr["close"] < prev["open"]
    ):
        return {
            "pattern": BEARISH_ENGULFING,
            "score": -2,
            "reason": f"{BEARISH_ENGULFING}（前足を丸ごと飲み込む陰線）が出現し反転下降を示唆（-2）",
            "caution": None,
        }

    return NO_PATTERN


def _detect_one_candle(df: pd.DataFrame, trend: str) -> dict:
    """為替の日足は実体（始値-終値の差）がその日のレンジに対して恒常的に小さいため、
    ハンマー/首吊り線はヒゲの「レンジに対する比率」で形状を判定する（実体自体の大小には依存しない）。
    十字線は直近20本の実体サイズの中央値と比較し、相対的に極端に小さい場合のみ判定する
    （固定の割合閾値だと、この種のデータでは大半の足が該当してしまうため）。
    """
    curr = df.iloc[-1]
    body = _body(curr)
    candle_range = _range(curr)

    if candle_range <= 0:
        return NO_PATTERN

    lower_shadow = min(curr["open"], curr["close"]) - curr["low"]
    upper_shadow = curr["high"] - max(curr["open"], curr["close"])

    if lower_shadow >= candle_range * 0.6 and upper_shadow <= candle_range * 0.1:
        if trend == "下降":
            return {
                "pattern": HAMMER,
                "score": 1,
                "reason": f"{HAMMER}（下ヒゲがレンジの大半を占める形状）が下降トレンド中に出現し反発を示唆（+1）",
                "caution": None,
            }
        if trend == "上昇":
            return {
                "pattern": HANGING_MAN,
                "score": -1,
                "reason": f"{HANGING_MAN}（下ヒゲがレンジの大半を占める形状）が上昇トレンド中に出現し反落に注意（-1）",
                "caution": None,
            }

    lookback = df.iloc[-21:-1]
    if len(lookback) >= 5:
        typical_body = (lookback["close"] - lookback["open"]).abs().median()
        if typical_body > 0 and body <= typical_body * 0.35 and body <= candle_range * 0.15:
            return {
                "pattern": DOJI,
                "score": 0,
                "reason": None,
                "caution": f"{DOJI}（直近と比べて実体が極めて小さいローソク足）が出現しており方向感の欠如に留意してください。",
            }

    return NO_PATTERN


def detect_pattern(df: pd.DataFrame, trend: str) -> dict:
    """直近のローソク足からパターンを検出する（3本足→2本足→1本足の優先順位）。

    Args:
        df: open/high/low/close列を持つDataFrame（末尾が最新）
        trend: "上昇"/"下降"/"横ばい"（ハンマー/首吊り線の判別に使用）

    Returns:
        {"pattern": str or None, "score": int, "reason": str or None, "caution": str or None}
    """
    if len(df) < 1:
        return NO_PATTERN

    result = _detect_three_candle(df)
    if result["pattern"]:
        return result

    result = _detect_two_candle(df)
    if result["pattern"]:
        return result

    return _detect_one_candle(df, trend)
