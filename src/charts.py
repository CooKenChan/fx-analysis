"""ローソク足＋テクニカル指標のplotlyチャート生成。"""

import pandas as pd
import plotly.graph_objects as go
from plotly.subplots import make_subplots


def _detect_gaps(index: pd.DatetimeIndex) -> list:
    """データ上の実際の欠損区間（土日等の休場）を検出する。

    為替市場の休場（金曜夜〜日曜夜の週末等）はカレンダー上の曜日境界と
    ずれるため、固定の曜日パターンでは正確に詰められない（例:
    1時間足の週末休場は金曜20時UTC〜日曜23時UTCで、土曜0時からではない）。
    実データの間隔を調べ、通常間隔より大きく空いている箇所をそのまま
    rangebreaksの対象にすることで、足種によらず実際の欠損だけを詰める。

    Args:
        index: DataFrameの日時インデックス（昇順）

    Returns:
        plotly rangebreaks用の{"bounds": [開始, 終了]}のリスト
    """
    if len(index) < 3:
        return []

    diffs = index.to_series().diff().dropna()
    typical = diffs.mode().iloc[0]

    # boundsはpandas Timestampのまま渡すとplotlyのバージョンによって
    # シリアライズされずrangebreakが無視されることがあるため、
    # 明示的にISO風の文字列に変換して渡す（tz情報は落とし時刻のみ使う）
    gaps = []
    for i in range(1, len(index)):
        gap = index[i] - index[i - 1]
        if gap > typical * 1.5:
            start = index[i - 1].strftime("%Y-%m-%d %H:%M:%S")
            end = index[i].strftime("%Y-%m-%d %H:%M:%S")
            gaps.append({"bounds": [start, end]})
    return gaps


def build_chart(
    df: pd.DataFrame, trade_plan=None, pair_label: str = "USD/JPY", sr_levels: dict = None
) -> go.Figure:
    """OHLC＋指標データからローソク足チャート（価格/RSI/MACDの3段）を構築する。

    Args:
        df: indicators.add_indicators()適用済みのDataFrame
        trade_plan: strategy.TradePlan（あれば指値/利確/損切りの水平線を追加）
        pair_label: チャートタイトルに表示する通貨ペア名（例: "USD/JPY"）
        sr_levels: {"support": {...}, "resistance": {...}}（あれば判定に使った
            サポート/レジスタンスの水平線を追加。strategy.StanceResult.sr_levels）

    Returns:
        plotly Figure
    """
    fig = make_subplots(
        rows=3,
        cols=1,
        shared_xaxes=True,
        row_heights=[0.6, 0.2, 0.2],
        vertical_spacing=0.03,
        subplot_titles=(pair_label, "RSI(14)", "MACD"),
    )

    fig.add_trace(
        go.Candlestick(
            x=df.index,
            open=df["open"],
            high=df["high"],
            low=df["low"],
            close=df["close"],
            name=pair_label,
        ),
        row=1,
        col=1,
    )
    fig.add_trace(
        go.Scatter(x=df.index, y=df["ema20"], name="EMA20", line=dict(width=1)),
        row=1,
        col=1,
    )
    fig.add_trace(
        go.Scatter(x=df.index, y=df["ema50"], name="EMA50", line=dict(width=1)),
        row=1,
        col=1,
    )
    fig.add_trace(
        go.Scatter(
            x=df.index,
            y=df["bb_high"],
            name="BB上限",
            line=dict(width=1, dash="dot", color="gray"),
        ),
        row=1,
        col=1,
    )
    fig.add_trace(
        go.Scatter(
            x=df.index,
            y=df["bb_low"],
            name="BB下限",
            line=dict(width=1, dash="dot", color="gray"),
        ),
        row=1,
        col=1,
    )

    if sr_levels:
        support = sr_levels.get("support")
        resistance = sr_levels.get("resistance")
        if support:
            fig.add_hline(
                y=support["price"],
                line_dash="dot",
                line_color="royalblue",
                annotation_text=f"サポート(タッチ{support['touches']}回)",
                row=1,
                col=1,
            )
        if resistance:
            fig.add_hline(
                y=resistance["price"],
                line_dash="dot",
                line_color="darkorange",
                annotation_text=f"レジスタンス(タッチ{resistance['touches']}回)",
                row=1,
                col=1,
            )

    if trade_plan is not None:
        fig.add_hline(
            y=trade_plan.entry,
            line_dash="dash",
            line_color="gold",
            annotation_text="新規指値",
            row=1,
            col=1,
        )
        fig.add_hline(
            y=trade_plan.take_profit,
            line_dash="dash",
            line_color="green",
            annotation_text="利確",
            row=1,
            col=1,
        )
        fig.add_hline(
            y=trade_plan.stop_loss,
            line_dash="dash",
            line_color="red",
            annotation_text="損切り",
            row=1,
            col=1,
        )

    fig.add_trace(
        go.Scatter(x=df.index, y=df["rsi14"], name="RSI14", line=dict(color="purple")),
        row=2,
        col=1,
    )
    fig.add_hline(y=70, line_dash="dash", line_color="red", row=2, col=1)
    fig.add_hline(y=30, line_dash="dash", line_color="blue", row=2, col=1)

    fig.add_trace(
        go.Scatter(x=df.index, y=df["macd"], name="MACD", line=dict(color="blue")),
        row=3,
        col=1,
    )
    fig.add_trace(
        go.Scatter(
            x=df.index, y=df["macd_signal"], name="Signal", line=dict(color="orange")
        ),
        row=3,
        col=1,
    )
    fig.add_trace(
        go.Bar(x=df.index, y=df["macd_diff"], name="MACDヒストグラム"),
        row=3,
        col=1,
    )

    fig.update_layout(
        height=800,
        dragmode=False,
        legend=dict(orientation="h", yanchor="bottom", y=1.02),
        margin=dict(t=60, b=20, l=40, r=20),
    )
    # 表示期間はapp.py側のボタンでデータ自体を絞り込む方式に統一したため、
    # ジェスチャー操作に頼るレンジスライダーは持たない（価格チャートの
    # 自動レンジスライダーのみ明示的に無効化する）
    fig.update_xaxes(rangeslider_visible=False, row=1, col=1)

    # 為替市場の休場期間は実データが存在せず空白になるため、
    # 実データから検出した欠損区間を3段共有のx軸すべてから除外し詰めて表示する
    gaps = _detect_gaps(df.index)
    if gaps:
        fig.update_xaxes(rangebreaks=gaps)

    return fig
