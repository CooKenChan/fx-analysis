"""テクニカル指標（EMA・RSI・MACD・ボリンジャーバンド）の計算。"""

import pandas as pd
from ta.momentum import RSIIndicator
from ta.trend import ADXIndicator, EMAIndicator, MACD
from ta.volatility import AverageTrueRange, BollingerBands


def add_indicators(df: pd.DataFrame) -> pd.DataFrame:
    """OHLCデータフレームにテクニカル指標列を追加して返す。

    Args:
        df: open/high/low/close/volume列を持つDataFrame

    Returns:
        ema20/ema50/rsi14/macd/macd_signal/macd_diff/bb_high/bb_mid/bb_low/atr14/adx14
        列を追加したDataFrame

    Note:
        トレンド方向判定にはSMAではなくEMA（指数移動平均）を用いる
        （doc/判定ロジック仕様.md の環境認識ルールに準拠。EMAは直近の値動きへの
        追随が速く、押し目/戻りからの環境変化をSMAより早く反映できるため）。
    """
    result = df.copy()
    close = result["close"]

    result["ema20"] = EMAIndicator(close, window=20).ema_indicator()
    result["ema50"] = EMAIndicator(close, window=50).ema_indicator()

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
