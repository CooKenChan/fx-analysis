"""時間足リサンプリング。"""

import pandas as pd


def resample_to_4h(df_1h: pd.DataFrame) -> pd.DataFrame:
    """1時間足OHLCVを4時間足にリサンプリングする。

    yfinanceが4時間足を直接提供しないため、1時間足から合成する。
    現状は3段階カスケードでは未使用だが、doc/判定ロジック仕様.md が挙げる
    サポート/レジスタンスの優先順位の最上位（4時間足の高値・安値）を
    将来的に取り入れる際のために残している。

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
