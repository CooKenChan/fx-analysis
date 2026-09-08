"""テクニカル指標（SMA・RSI・MACD・ボリンジャーバンド）の計算。"""

import pandas as pd
from ta.momentum import RSIIndicator
from ta.trend import ADXIndicator, MACD, SMAIndicator
from ta.volatility import AverageTrueRange, BollingerBands


def add_indicators(df: pd.DataFrame) -> pd.DataFrame:
    """OHLCデータフレームにテクニカル指標列を追加して返す。

    Args:
        df: open/high/low/close/volume列を持つDataFrame

    Returns:
        sma20/sma50/rsi14/macd/macd_signal/macd_diff/bb_high/bb_mid/bb_low/atr14/adx14
        列を追加したDataFrame
    """
    result = df.copy()
    close = result["close"]

    result["sma20"] = SMAIndicator(close, window=20).sma_indicator()
    result["sma50"] = SMAIndicator(close, window=50).sma_indicator()

    rsi = RSIIndicator(close, window=14)
    result["rsi14"] = rsi.rsi()

    macd = MACD(close)
    result["macd"] = macd.macd()
    result["macd_signal"] = macd.macd_signal()
    result["macd_diff"] = macd.macd_diff()

    bb = BollingerBands(close, window=20, window_dev=2)
    result["bb_high"] = bb.bollinger_hband()
    result["bb_mid"] = bb.bollinger_mavg()
    result["bb_low"] = bb.bollinger_lband()

    atr = AverageTrueRange(result["high"], result["low"], close, window=14)
    result["atr14"] = atr.average_true_range()

    adx = ADXIndicator(result["high"], result["low"], close, window=14)
    result["adx14"] = adx.adx()

    return result
