"""ローソク足＋テクニカル指標のplotlyチャート生成。"""

import pandas as pd
import plotly.graph_objects as go
from plotly.subplots import make_subplots


def build_chart(df: pd.DataFrame, trade_plan=None, pair_label: str = "USD/JPY") -> go.Figure:
    """OHLC＋指標データからローソク足チャート（価格/RSI/MACDの3段）を構築する。

    Args:
        df: indicators.add_indicators()適用済みのDataFrame
        trade_plan: strategy.TradePlan（あれば指値/利確/損切りの水平線を追加）
        pair_label: チャートタイトルに表示する通貨ペア名（例: "USD/JPY"）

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
        go.Scatter(x=df.index, y=df["sma20"], name="SMA20", line=dict(width=1)),
        row=1,
        col=1,
    )
    fig.add_trace(
        go.Scatter(x=df.index, y=df["sma50"], name="SMA50", line=dict(width=1)),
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
        height=850,
        dragmode="pan",
        legend=dict(orientation="h", yanchor="bottom", y=1.02),
        margin=dict(t=60, b=20, l=40, r=20),
    )
    # 価格チャート自体の自動レンジスライダーは無効化し、
    # 3段共有のMACDチャート（一番下）にのみレンジスライダーを表示する
    fig.update_xaxes(rangeslider_visible=False, row=1, col=1)
    fig.update_xaxes(rangeslider_visible=True, rangeslider_thickness=0.08, row=3, col=1)

    return fig
