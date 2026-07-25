"""価格のスイングポイントからサポート/レジスタンスラインを検出する。"""

import pandas as pd


def find_swing_points(df: pd.DataFrame, window: int = 5) -> pd.DataFrame:
    """Nバー・フラクタル方式でスイングハイ/ローを検出する。

    window=5の場合、前後5本ずつ（計11本）の中で最高値/最安値となる足を
    スイングポイントとみなす。

    Args:
        df: high/low列を持つDataFrame
        window: 前後何本を比較対象とするか

    Returns:
        swing_high/swing_low列（bool）を追加したDataFrame
    """
    span = 2 * window + 1
    roll_max = df["high"].rolling(span, center=True).max()
    roll_min = df["low"].rolling(span, center=True).min()

    result = df.copy()
    result["swing_high"] = df["high"] == roll_max
    result["swing_low"] = df["low"] == roll_min
    return result


def cluster_levels(prices: list, tolerance_pct: float = 0.0015) -> list:
    """近接する価格をひとつのレベルにまとめる。

    価格を昇順に並べ、直前のクラスタ平均からtolerance_pct以内であれば
    同じクラスタとしてマージする。

    Args:
        prices: スイングハイ/ローの価格リスト
        tolerance_pct: 同一レベルとみなす許容誤差（例: 0.0015 = 0.15%）

    Returns:
        {"price": クラスタ平均値, "touches": タッチ回数} のリスト
    """
    if not prices:
        return []

    prices_sorted = sorted(prices)
    clusters = []
    current = [prices_sorted[0]]

    for price in prices_sorted[1:]:
        center = sum(current) / len(current)
        if abs(price - center) / center <= tolerance_pct:
            current.append(price)
        else:
            clusters.append(current)
            current = [price]
    clusters.append(current)

    return [{"price": sum(c) / len(c), "touches": len(c)} for c in clusters]


def detect_levels(
    df: pd.DataFrame,
    window: int = 5,
    tolerance_pct: float = 0.0015,
    min_touches: int = 2,
) -> list:
    """OHLCデータからサポート/レジスタンスのレベル一覧を検出する。

    Args:
        df: high/low列を持つDataFrame
        window: find_swing_pointsに渡すウィンドウ幅
        tolerance_pct: cluster_levelsに渡す許容誤差
        min_touches: レベルとして採用する最小タッチ回数

    Returns:
        {"price": ..., "touches": ...} のリスト（価格昇順）
    """
    swung = find_swing_points(df, window)
    highs = swung.loc[swung["swing_high"], "high"].tolist()
    lows = swung.loc[swung["swing_low"], "low"].tolist()

    levels = cluster_levels(highs + lows, tolerance_pct)
    levels = [lv for lv in levels if lv["touches"] >= min_touches]
    return sorted(levels, key=lambda lv: lv["price"])


def nearest_levels(levels: list, current_price: float) -> dict:
    """現在値に最も近いサポート（下）とレジスタンス（上）を返す。

    Args:
        levels: detect_levels()の結果
        current_price: 現在値

    Returns:
        {"support": レベルdict or None, "resistance": レベルdict or None}
    """
    supports = [lv for lv in levels if lv["price"] < current_price]
    resistances = [lv for lv in levels if lv["price"] > current_price]

    return {
        "support": max(supports, key=lambda lv: lv["price"]) if supports else None,
        "resistance": min(resistances, key=lambda lv: lv["price"])
        if resistances
        else None,
    }
