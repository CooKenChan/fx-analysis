"""テクニカル分析・サポレジ分析を統合したルールベース売買方針判定。

実データ検証（過去5年・全10通貨ペアの日足）により、各判定要素と実際の
将来リターンとの相関を確認したところ、トレンド追随型の要素（トレンド・MTF・
ADX・RSI・MACD）が軒並み逆相関、逆張り型の要素（ボリンジャーバンド・
ローソク足パターン）は正しい方向に機能していることが判明した。この発見に
基づき、トレンド・RSIの符号を反転し、ADX・MACD・グランビルの法則・MTF・
サポレジ近接をスコアから除外している（詳細はREQUIREMENTS.md参照）。
"""

from dataclasses import dataclass, field

import pandas as pd

from src.candlestick import detect_pattern
from src.support_resistance import nearest_levels

BUY = "買い"
SELL = "売り"
HOLD = "様子見"

RSI_NEUTRAL_LOW = 45
RSI_NEUTRAL_HIGH = 55
RSI_OVERBOUGHT = 70
RSI_OVERSOLD = 30

BUY_THRESHOLD = 2
SELL_THRESHOLD = -2

# 取引プラン計算用のATR倍率・バッファ
ENTRY_ATR_MULTIPLIER = 0.5  # 新規指値: 現在値からの押し目/戻り幅
STOP_ATR_MULTIPLIER = 1.5  # サポレジがない場合の損切り幅
TARGET_ATR_MULTIPLIER = 2.5  # サポレジがない場合の利確幅
SR_STOP_BUFFER_PCT = 0.001  # サポレジのすぐ外側に損切りを置くための余白

# サポート/レジスタンスがエントリーからこの倍率(ATR基準)より遠い場合は、
# 「近傍にある」とはみなさずATRベースの距離にフォールバックする。
# 実データ検証で、取得期間の短い足種（1時間足等）ではサポレジ候補が
# 極端に遠い水準しか見つからないケースがあり（例: ATRの15倍以上）、
# 現実的でない利確/損切り水準が算出されることを確認したため導入した。
MAX_SR_DISTANCE_ATR_MULTIPLIER = 8

# リスクリワード比がこれを下回る取引プランは、様子見に格下げする。
# 実データ検証で、この閾値を導入すると勝率は下がるもののプロフィット
# ファクター・累計損益ともに改善することを確認したため導入した。
MIN_RISK_REWARD_RATIO = 2.0


@dataclass
class TradePlan:
    entry: float
    stop_loss: float
    take_profit: float
    risk_reward_ratio: float
    notes: list = field(default_factory=list)


@dataclass
class StanceResult:
    stance: str
    score: int
    reasons: list = field(default_factory=list)
    cautions: list = field(default_factory=list)
    sr_levels: dict = field(default_factory=dict)
    mtf: dict = field(default_factory=dict)
    trade_plan: TradePlan = None


def build_trade_plan(
    stance: str, current_price: float, atr: float, sr: dict, decimals: int = 3
):
    """判定された方針から新規指値・利確・損切りの価格プランを組み立てる。

    サポート/レジスタンスが近傍（エントリーからATRのMAX_SR_DISTANCE_ATR_MULTIPLIER倍
    以内）に存在すればそれを損切り・利確の基準に使い、存在しない場合や遠すぎる場合は
    ATR（値幅のボラティリティ指標）ベースの距離で代替する。

    Args:
        stance: BUY/SELL/HOLD
        current_price: 現在値
        atr: 直近のATR14
        sr: support_resistance.nearest_levels()の結果
        decimals: 通貨ペアに応じた価格表示桁数（notes文字列の整形に使用）

    Returns:
        TradePlan、様子見の場合はNone
    """
    if stance == HOLD:
        return None

    support = sr.get("support")
    resistance = sr.get("resistance")
    notes = []
    max_distance = MAX_SR_DISTANCE_ATR_MULTIPLIER * atr

    if stance == BUY:
        entry = current_price - ENTRY_ATR_MULTIPLIER * atr

        if support and support["price"] < entry and (entry - support["price"]) <= max_distance:
            stop_loss = support["price"] * (1 - SR_STOP_BUFFER_PCT)
            notes.append(f"損切りは直近サポート({support['price']:.{decimals}f})の少し下に設定")
        elif support and support["price"] < entry:
            stop_loss = entry - STOP_ATR_MULTIPLIER * atr
            notes.append(f"直近サポート({support['price']:.{decimals}f})が遠すぎるためATRベースで損切りを設定")
        else:
            stop_loss = entry - STOP_ATR_MULTIPLIER * atr
            notes.append("近傍にサポートがないためATRベースで損切りを設定")

        if resistance and (resistance["price"] - entry) <= max_distance:
            take_profit = resistance["price"]
            notes.append(f"利確は直近レジスタンス({resistance['price']:.{decimals}f})を目標")
        elif resistance:
            take_profit = entry + TARGET_ATR_MULTIPLIER * atr
            notes.append(f"直近レジスタンス({resistance['price']:.{decimals}f})が遠すぎるためATRベースで利確を設定")
        else:
            take_profit = entry + TARGET_ATR_MULTIPLIER * atr
            notes.append("近傍にレジスタンスがないためATRベースで利確を設定")

    else:  # SELL
        entry = current_price + ENTRY_ATR_MULTIPLIER * atr

        if resistance and resistance["price"] > entry and (resistance["price"] - entry) <= max_distance:
            stop_loss = resistance["price"] * (1 + SR_STOP_BUFFER_PCT)
            notes.append(f"損切りは直近レジスタンス({resistance['price']:.{decimals}f})の少し上に設定")
        elif resistance and resistance["price"] > entry:
            stop_loss = entry + STOP_ATR_MULTIPLIER * atr
            notes.append(f"直近レジスタンス({resistance['price']:.{decimals}f})が遠すぎるためATRベースで損切りを設定")
        else:
            stop_loss = entry + STOP_ATR_MULTIPLIER * atr
            notes.append("近傍にレジスタンスがないためATRベースで損切りを設定")

        if support and (entry - support["price"]) <= max_distance:
            take_profit = support["price"]
            notes.append(f"利確は直近サポート({support['price']:.{decimals}f})を目標")
        elif support:
            take_profit = entry - TARGET_ATR_MULTIPLIER * atr
            notes.append(f"直近サポート({support['price']:.{decimals}f})が遠すぎるためATRベースで利確を設定")
        else:
            take_profit = entry - TARGET_ATR_MULTIPLIER * atr
            notes.append("近傍にサポートがないためATRベースで利確を設定")

    risk = abs(entry - stop_loss)
    reward = abs(take_profit - entry)
    risk_reward_ratio = reward / risk if risk > 0 else 0.0

    return TradePlan(
        entry=entry,
        stop_loss=stop_loss,
        take_profit=take_profit,
        risk_reward_ratio=risk_reward_ratio,
        notes=notes,
    )


def decide_stance(
    base_df: pd.DataFrame, mtf: dict, levels: list, decimals: int = 3
) -> StanceResult:
    """テクニカル指標・MTF・サポレジを統合し売買方針をルールベースで判定する。

    各ルールは加点・減点として明示的にreasonsへ積み上げるため、
    最終判定の根拠は常にスコアリング過程そのものとして説明できる。

    Args:
        base_df: 表示中足種のindicators.add_indicators()適用済みDataFrame
        mtf: mtf_analysis.analyze_mtf()の結果
        levels: support_resistance.detect_levels()の結果
        decimals: 通貨ペアに応じた価格表示桁数（JPYペア=3、それ以外=5が目安）

    Returns:
        StanceResult
    """
    latest = base_df.iloc[-1]
    current_price = latest["close"]
    reasons = []
    cautions = []
    score = 0

    # トレンド（SMA20 vs SMA50）※符号反転（逆張り解釈）
    # 実データ検証で、SMA20>SMA50（見かけ上の上昇トレンド）の後は反落しやすく、
    # SMA20<SMA50（見かけ上の下降トレンド）の後は反発しやすい、という平均回帰的な
    # 傾向が確認されたため、素直なトレンド追随ではなく逆張りとしてスコア化する。
    if latest["sma20"] > latest["sma50"]:
        score -= 2
        local_trend = "上昇"
        reasons.append("SMA20がSMA50を上回っているが、実データでは反落しやすい傾向があり売り方向（-2）")
    elif latest["sma20"] < latest["sma50"]:
        score += 2
        local_trend = "下降"
        reasons.append("SMA20がSMA50を下回っているが、実データでは反発しやすい傾向があり買い方向（+2）")
    else:
        local_trend = "横ばい"
        reasons.append("SMA20とSMA50がほぼ同水準で明確なトレンドなし（0）")

    # RSI（中立帯: 45〜55）※符号反転（逆張り解釈）
    rsi = latest["rsi14"]
    if rsi >= RSI_NEUTRAL_HIGH:
        score -= 1
        reasons.append(f"RSI({rsi:.1f})が55以上だが、実データでは反落しやすく売り方向（-1）")
    elif rsi <= RSI_NEUTRAL_LOW:
        score += 1
        reasons.append(f"RSI({rsi:.1f})が45以下だが、実データでは反発しやすく買い方向（+1）")
    else:
        reasons.append(f"RSI({rsi:.1f})は中立圏（0）")

    if rsi >= RSI_OVERBOUGHT:
        cautions.append(f"RSIが{RSI_OVERBOUGHT}以上で過熱感があり、短期的な反落に注意してください。")
    elif rsi <= RSI_OVERSOLD:
        cautions.append(f"RSIが{RSI_OVERSOLD}以下で売られすぎており、反発の可能性にも留意してください。")

    # ボリンジャーバンド（終値がバンドの外に出ている＝行き過ぎとみなし、
    # 平均回帰的な反発/反落期待としてスコア化する）
    if current_price < latest["bb_low"]:
        score += 1
        reasons.append("終値がボリンジャーバンド下限を下回っており売られ過ぎで反発期待（+1）")
    elif current_price > latest["bb_high"]:
        score -= 1
        reasons.append("終値がボリンジャーバンド上限を上回っており買われ過ぎで反落警戒（-1）")
    else:
        reasons.append("終値はボリンジャーバンド内で推移（0）")

    # ローソク足パターン
    pattern = detect_pattern(base_df, local_trend)
    if pattern["reason"]:
        score += pattern["score"]
        reasons.append(pattern["reason"])
    if pattern["caution"]:
        cautions.append(pattern["caution"])

    # サポート/レジスタンス（判定スコアには使わないが、取引プラン算出のために計算する）
    sr = nearest_levels(levels, current_price)

    # 判定
    if score >= BUY_THRESHOLD:
        stance = BUY
    elif score <= SELL_THRESHOLD:
        stance = SELL
    else:
        stance = HOLD

    trade_plan = build_trade_plan(stance, current_price, latest["atr14"], sr, decimals)

    # リスクリワード比が低すぎる取引プランは、様子見に格下げする
    if trade_plan and trade_plan.risk_reward_ratio < MIN_RISK_REWARD_RATIO:
        cautions.append(
            f"リスクリワード比が{trade_plan.risk_reward_ratio:.2f}倍と低すぎる"
            f"（目安{MIN_RISK_REWARD_RATIO}倍以上）ため、様子見に切り替えました。"
        )
        stance = HOLD
        trade_plan = None

    return StanceResult(
        stance=stance,
        score=score,
        reasons=reasons,
        cautions=cautions,
        sr_levels=sr,
        mtf=mtf,
        trade_plan=trade_plan,
    )
