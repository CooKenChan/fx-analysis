"""テクニカル分析・MTF分析・サポレジ分析を統合したルールベース売買方針判定。"""

from dataclasses import dataclass, field

import pandas as pd

from src.candlestick import detect_pattern
from src.granville import detect_granville_signal
from src.support_resistance import nearest_levels

BUY = "買い"
SELL = "売り"
HOLD = "様子見"

RSI_NEUTRAL_LOW = 45
RSI_NEUTRAL_HIGH = 55
RSI_OVERBOUGHT = 70
RSI_OVERSOLD = 30

# ADX: トレンドの「強さ」を測る指標（方向は示さない）。
# 20未満は方向系シグナルの信頼性が下がるレンジ相場、25以上は強いトレンドとみなす。
ADX_WEAK_TREND = 20
ADX_STRONG_TREND = 25

BUY_THRESHOLD = 3
SELL_THRESHOLD = -3

# サポート/レジスタンスへの「近接」とみなす許容範囲（ATR倍率基準）。
# 実際の約定履歴49件を分析したところ、エントリー価格が直近サポレジから
# 2ATR以内だと成績が良く、5ATR以上離れていると悪化する傾向が見られたため、
# 通貨ペア間で公平に働くATR基準の閾値を採用する（価格%基準だと、値動きの
# 荒いペアほど「近接」の実質的な範囲が広くなりすぎる）。
SR_PROXIMITY_ATR_MULT = 2.0

# 取引プラン計算用のATR倍率・バッファ
ENTRY_ATR_MULTIPLIER = 0.5  # 新規指値: 現在値からの押し目/戻り幅
STOP_ATR_MULTIPLIER = 1.5  # サポレジがない場合の損切り幅
TARGET_ATR_MULTIPLIER = 2.5  # サポレジがない場合の利確幅
SR_STOP_BUFFER_PCT = 0.001  # サポレジのすぐ外側に損切りを置くための余白
MIN_RECOMMENDED_RR = 1.5  # これを下回るリスクリワード比は注意喚起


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
    score: float
    reasons: list = field(default_factory=list)
    cautions: list = field(default_factory=list)
    sr_levels: dict = field(default_factory=dict)
    mtf: dict = field(default_factory=dict)
    trade_plan: TradePlan = None


def build_trade_plan(
    stance: str, current_price: float, atr: float, sr: dict, decimals: int = 3
):
    """判定された方針から新規指値・利確・損切りの価格プランを組み立てる。

    サポート/レジスタンスが近傍に存在すればそれを損切り・利確の基準に使い、
    存在しない場合はATR（値幅のボラティリティ指標）ベースの距離で代替する。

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

    if stance == BUY:
        entry = current_price - ENTRY_ATR_MULTIPLIER * atr

        if support and support["price"] < entry:
            stop_loss = support["price"] * (1 - SR_STOP_BUFFER_PCT)
            notes.append(f"損切りは直近サポート({support['price']:.{decimals}f})の少し下に設定")
        else:
            stop_loss = entry - STOP_ATR_MULTIPLIER * atr
            notes.append("近傍にサポートがないためATRベースで損切りを設定")

        if resistance:
            take_profit = resistance["price"]
            notes.append(f"利確は直近レジスタンス({resistance['price']:.{decimals}f})を目標")
        else:
            take_profit = entry + TARGET_ATR_MULTIPLIER * atr
            notes.append("近傍にレジスタンスがないためATRベースで利確を設定")

    else:  # SELL
        entry = current_price + ENTRY_ATR_MULTIPLIER * atr

        if resistance and resistance["price"] > entry:
            stop_loss = resistance["price"] * (1 + SR_STOP_BUFFER_PCT)
            notes.append(f"損切りは直近レジスタンス({resistance['price']:.{decimals}f})の少し上に設定")
        else:
            stop_loss = entry + STOP_ATR_MULTIPLIER * atr
            notes.append("近傍にレジスタンスがないためATRベースで損切りを設定")

        if support:
            take_profit = support["price"]
            notes.append(f"利確は直近サポート({support['price']:.{decimals}f})を目標")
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

    # トレンド（EMA20 vs EMA50）
    # 実際の約定履歴49件を分析したところ、EMA順張りエントリー(45件)はPF 1.58、
    # 逆張りエントリー(4件)はPF 0.10と際立った差があったため、重みを+-2から+-3に強化した。
    if latest["ema20"] > latest["ema50"]:
        score += 3
        local_trend = "上昇"
        reasons.append("EMA20がEMA50を上回っており上昇トレンドを示唆（+3）")
    elif latest["ema20"] < latest["ema50"]:
        score -= 3
        local_trend = "下降"
        reasons.append("EMA20がEMA50を下回っており下降トレンドを示唆（-3）")
    else:
        local_trend = "横ばい"
        reasons.append("EMA20とEMA50がほぼ同水準で明確なトレンドなし（0）")

    # ADX（トレンドの強さ）。方向は判定せず、既存のトレンド方向を補強/減信するのみ。
    # 独立した方向シグナルにすると他の指標と重複しうるため、あくまで確信度フィルターとして扱う。
    # 実際の約定履歴では、ADXが弱い(<20)場面の方がADXが強い(25以上)場面より
    # 成績が良く、当初想定した「ADX強=確信度アップ」を裏付けられなかった。
    # ただしサンプルが49件と少なく完全否定はできないため、重みは維持しつつ
    # 影響を+-1から+-0.5に弱めるに留める。
    adx = latest["adx14"]
    if adx < ADX_WEAK_TREND:
        reasons.append(f"ADX({adx:.1f})は{ADX_WEAK_TREND}未満でトレンドが弱い（0）")
        cautions.append(
            f"ADX({adx:.1f})が{ADX_WEAK_TREND}未満でトレンドが弱く、レンジ相場の可能性があるため"
            "方向系シグナルの精度に注意してください。"
        )
    elif adx >= ADX_STRONG_TREND:
        if local_trend == "上昇":
            score += 0.5
            reasons.append(f"ADX({adx:.1f})が{ADX_STRONG_TREND}以上で上昇トレンドの強さを確認（+0.5）")
        elif local_trend == "下降":
            score -= 0.5
            reasons.append(f"ADX({adx:.1f})が{ADX_STRONG_TREND}以上で下降トレンドの強さを確認（-0.5）")
        else:
            reasons.append(
                f"ADX({adx:.1f})は{ADX_STRONG_TREND}以上ですが明確なトレンド方向がないため評価見送り（0）"
            )
    else:
        reasons.append(f"ADX({adx:.1f})は中間圏でトレンドの強弱を判定せず（0）")

    # MACD
    if latest["macd_diff"] > 0:
        score += 1
        reasons.append("MACDがシグナルを上回っており上向きの勢い（+1）")
    elif latest["macd_diff"] < 0:
        score -= 1
        reasons.append("MACDがシグナルを下回っており下向きの勢い（-1）")

    # RSI（中立帯: 45〜55）
    rsi = latest["rsi14"]
    if rsi >= RSI_NEUTRAL_HIGH:
        score += 1
        reasons.append(f"RSI({rsi:.1f})が55以上で買い優勢（+1）")
    elif rsi <= RSI_NEUTRAL_LOW:
        score -= 1
        reasons.append(f"RSI({rsi:.1f})が45以下で売り優勢（-1）")
    else:
        reasons.append(f"RSI({rsi:.1f})は中立圏（0）")

    if rsi >= RSI_OVERBOUGHT:
        cautions.append(f"RSIが{RSI_OVERBOUGHT}以上で過熱感があり、短期的な反落に注意してください。")
    elif rsi <= RSI_OVERSOLD:
        cautions.append(f"RSIが{RSI_OVERSOLD}以下で売られすぎており、反発の可能性にも留意してください。")

    # ボリンジャーバンド（終値がバンドの外に出ている＝行き過ぎとみなし、
    # RSIと同様に平均回帰的な反発/反落期待としてスコア化する）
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

    # グランビルの法則（EMA20と価格の位置関係・傾き）
    granville = detect_granville_signal(base_df)
    if granville["reason"]:
        score += granville["score"]
        reasons.append(granville["reason"])
    if granville["caution"]:
        cautions.append(granville["caution"])

    # MTF
    mtf_score = mtf["mtf_score"]
    score += mtf_score
    reasons.append(f"MTF判定: {mtf['summary']}（{mtf_score:+d}）")

    # サポート/レジスタンス近接（ATR基準）
    # 実際の約定履歴では、エントリーが直近サポレジから2ATR以内だと成績が良く、
    # 5ATR以上離れると悪化する傾向が見られたため、価格%基準からATR基準に変更し、
    # 重みも+-1から+-2に強化した。
    atr = latest["atr14"]
    sr = nearest_levels(levels, current_price)
    support, resistance = sr["support"], sr["resistance"]

    if support and atr > 0 and (current_price - support["price"]) / atr <= SR_PROXIMITY_ATR_MULT:
        score += 2
        reasons.append(
            f"直近サポート({support['price']:.{decimals}f}、タッチ{support['touches']}回)付近で反発期待（+2）"
        )
    if resistance and atr > 0 and (resistance["price"] - current_price) / atr <= SR_PROXIMITY_ATR_MULT:
        score -= 2
        reasons.append(
            f"直近レジスタンス({resistance['price']:.{decimals}f}、タッチ{resistance['touches']}回)付近で上値の重さ（-2）"
        )

    # 判定
    if score >= BUY_THRESHOLD:
        stance = BUY
    elif score <= SELL_THRESHOLD:
        stance = SELL
    else:
        stance = HOLD

    # セーフティルール: 総合判定とMTFの方向が逆行していれば様子見に格下げ
    if stance == BUY and mtf_score < 0:
        stance = HOLD
        cautions.append(
            "総合スコアは買い方向でしたが、マルチタイムフレームの大勢が下降のため様子見に格下げしました。"
        )
    elif stance == SELL and mtf_score > 0:
        stance = HOLD
        cautions.append(
            "総合スコアは売り方向でしたが、マルチタイムフレームの大勢が上昇のため様子見に格下げしました。"
        )

    trade_plan = build_trade_plan(stance, current_price, latest["atr14"], sr, decimals)
    if trade_plan and trade_plan.risk_reward_ratio < MIN_RECOMMENDED_RR:
        cautions.append(
            f"リスクリワード比が{trade_plan.risk_reward_ratio:.2f}倍と低め"
            f"（目安{MIN_RECOMMENDED_RR}倍以上）のため、エントリーは慎重に検討してください。"
        )

    return StanceResult(
        stance=stance,
        score=score,
        reasons=reasons,
        cautions=cautions,
        sr_levels=sr,
        mtf=mtf,
        trade_plan=trade_plan,
    )
