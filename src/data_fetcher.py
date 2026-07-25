"""為替OHLCVデータ取得（複数通貨ペア対応）。"""

import pandas as pd
import yfinance as yf

# Yahoo Financeの為替ティッカー規則: USDが基軸通貨のペアは "{QUOTE}=X"、
# それ以外は "{BASE}{QUOTE}=X"。
PAIR_TICKERS = {
    "USD/JPY": "JPY=X",
    "EUR/JPY": "EURJPY=X",
    "GBP/JPY": "GBPJPY=X",
    "AUD/JPY": "AUDJPY=X",
    "NZD/JPY": "NZDJPY=X",
    "EUR/USD": "EURUSD=X",
    "GBP/USD": "GBPUSD=X",
    "AUD/USD": "AUDUSD=X",
    "NZD/USD": "NZDUSD=X",
    "AUD/NZD": "AUDNZD=X",
}

INTERVAL_PERIOD_MAP = {
    "1時間足": {"interval": "1h", "period": "1mo"},
    "日足": {"interval": "1d", "period": "1y"},
}


def price_decimals(pair: str) -> int:
    """通貨ペアの慣習的な価格表示桁数を返す（JPYペア=3桁、それ以外=5桁）。"""
    return 3 if pair.endswith("/JPY") else 5


def fetch_ohlc(pair: str, timeframe: str) -> pd.DataFrame:
    """指定した通貨ペア・足種でOHLCVデータを取得する。

    Args:
        pair: PAIR_TICKERSのキー（例: "USD/JPY", "EUR/USD"）
        timeframe: INTERVAL_PERIOD_MAPのキー（例: "日足", "1時間足"）

    Returns:
        Open/High/Low/Close/Volumeを列に持つDataFrame（インデックスは日時）

    Raises:
        ValueError: 不正なpair/timeframeが指定された場合、またはデータが空の場合
    """
    if pair not in PAIR_TICKERS:
        raise ValueError(f"不正な通貨ペアです: {pair}")
    if timeframe not in INTERVAL_PERIOD_MAP:
        raise ValueError(f"不正な足種です: {timeframe}")

    config = INTERVAL_PERIOD_MAP[timeframe]
    df = yf.download(
        PAIR_TICKERS[pair],
        period=config["period"],
        interval=config["interval"],
        progress=False,
        auto_adjust=True,
    )

    if df.empty:
        raise ValueError("為替データの取得に失敗しました（データが空です）")

    if isinstance(df.columns, pd.MultiIndex):
        df.columns = df.columns.get_level_values(0)

    df = df.rename(columns=str.lower)
    return df[["open", "high", "low", "close", "volume"]]
