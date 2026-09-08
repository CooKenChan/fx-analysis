"""3段階カスケード型の売買判定エンジン（doc/判定ロジック仕様.md に準拠）。

これまでのテクニカル指標スコア合算方式（複数の指標を加点・減点して閾値判定する
「シグナル検知」型）を廃止し、ユーザーが実際に使っている裁量トレード手法を
そのままルール化した。この手法は「シグナルを検知する」のではなく「選択した
通貨ペアについて、今この瞬間に成立している/成立しつつある取引提案を1つ組み立てる」
ことを目的とする。

判定は3段階のカスケードで行い、前段が成立して初めて次段の判定に意味を持たせる。

    ①環境認識（1時間足）: EMA20/EMA50の並びで方向性を判定し、価格が重要サポート/
      レジスタンスのどちら側にあるか、反対側の次のレベルまで十分な値幅
      （ATRのMIN_ROOM_ATR_MULT倍以上）があるかを確認する。サポート/レジスタンスは
      doc記載の優先順位に従い4時間足のレベルを優先し、なければ1時間足の
      レベルにフォールバックする（4時間足は1時間足データをresample_to_4h()で
      合成するため、新たなデータ取得は不要）。
    ②セットアップ（15分足）: ①の方向に沿って、価格が重要ラインまで押し目/戻り
      （許容誤差PULLBACK_TOLERANCE_PCT）を作り、RSI(15分足)が反転方向に向き
      始めているかを確認する。
    ③トリガー（5分足）: 反発/反落ローソク足（candlestick.detect_pattern()の
      スコアが方向と一致）＋直近RECENT_HIGH_LOW_BARS本の高値/安値のブレイク＋
      RSI(5分足)が方向を確認、の3条件が揃って初めてエントリーとする。

取引プランは常に算出する。①が成立していれば（②③が未成立でも）暫定のプランを
組み立て、「条件が整えばこの水準で提案する見込み」として提示する。③まで揃った
場合のみ「今すぐ提案できる状態」として扱う。

なお、以前の指標スコア方式で導入していたMIN_RISK_REWARD_RATIO・
MAX_SR_DISTANCE_ATR_MULTIPLIERのような後付けの安全フィルターは設けない。
値幅・RRの妥当性は①の値幅確認に一本化されており、doc記載の推奨RR
（1:1.5以上）は取引プランへの注意書きとして表示するに留める。
"""

from dataclasses import dataclass, field

import pandas as pd

from src.candlestick import detect_pattern
from src.support_resistance import nearest_levels

BUY = "買い"
SELL = "売り"
HOLD = "様子見"

# ①環境認識: 反対側の次のレベルまでこの倍率(ATR基準)以上の値幅が必要
MIN_ROOM_ATR_MULT = 1.5

# ②セットアップ: 重要ラインへの押し目/戻りとみなす許容誤差
PULLBACK_TOLERANCE_PCT = 0.0015

# ③トリガー: 直近何本(5分足)の高値/安値をブレイク対象とするか（6本=30分）
RECENT_HIGH_LOW_BARS = 6

# 損切り: サポート/レジスタンスの外側に置くATR倍率（doc推奨0.3〜0.5の中間値）
STOP_ATR_MULT = 0.4

# doc記載の推奨リスクリワード比（取引プランを様子見に格下げはしないが、
# 下回る場合は注意書きとして表示する）
RECOMMENDED_RISK_REWARD_RATIO = 1.5


@dataclass
class TradePlan:
    entry: float
    stop_loss: float
    take_profit: float
    risk_reward_ratio: float
    notes: list = field(default_factory=list)


@dataclass
class BiasResult:
    """①環境認識（1時間足）の結果。"""

    direction: str  # BUY/SELL/HOLD（HOLDは方向感なし＝以降の段階は評価対象外）
    reasons: list = field(default_factory=list)
    current_price: float = 0.0
    atr: float = 0.0
    key_level: dict = None  # BUY: 直近サポート, SELL: 直近レジスタンス
    target_level: dict = None  # BUY: 直近レジスタンス, SELL: 直近サポート


@dataclass
class SetupResult:
    """②セットアップ（15分足）の結果。"""

    ready: bool
    reasons: list = field(default_factory=list)


@dataclass
class TriggerResult:
    """③トリガー（5分足）の結果。"""

    ready: bool
    reasons: list = field(default_factory=list)


@dataclass
class StanceResult:
    stance: str
    stage: int  # 0=方向感なし, 1=環境認識のみ, 2=セットアップ成立, 3=トリガー成立
    bias: BiasResult
    setup: SetupResult
    trigger: TriggerResult
    cautions: list = field(default_factory=list)
    sr_levels: dict = field(default_factory=dict)
    trade_plan: TradePlan = None


def evaluate_hourly_bias(
    hourly_df: pd.DataFrame, levels_4h: list, levels_1h: list, decimals: int = 3
) -> BiasResult:
    """1時間足のEMA20/50・サポレジ・値幅から環境認識を判定する。

    サポート/レジスタンスは、doc/判定ロジック仕様.md が定める優先順位
    （①4時間足の高安 → ②1時間足で複数回反応した価格帯）に従い、
    4時間足のレベルを優先し、なければ1時間足のレベルにフォールバックする。

    Args:
        hourly_df: indicators.add_indicators()適用済みの1時間足DataFrame
        levels_4h: support_resistance.detect_levels()を4時間足に適用した結果
        levels_1h: support_resistance.detect_levels()を1時間足に適用した結果
        decimals: 通貨ペアに応じた価格表示桁数

    Returns:
        BiasResult
    """
    latest = hourly_df.iloc[-1]
    current_price = latest["close"]
    ema20, ema50 = latest["ema20"], latest["ema50"]
    atr = latest["atr14"]
    sr_4h = nearest_levels(levels_4h, current_price)
    sr_1h = nearest_levels(levels_1h, current_price)
    support = sr_4h["support"] or sr_1h["support"]
    resistance = sr_4h["resistance"] or sr_1h["resistance"]
    support_source = "4時間足" if sr_4h["support"] else "1時間足"
    resistance_source = "4時間足" if sr_4h["resistance"] else "1時間足"
    reasons = []

    if current_price > ema20 > ema50:
        direction = BUY
        reasons.append(
            f"価格({current_price:.{decimals}f})がEMA20({ema20:.{decimals}f})>"
            f"EMA50({ema50:.{decimals}f})の上にあり上昇環境"
        )
    elif current_price < ema20 < ema50:
        direction = SELL
        reasons.append(
            f"価格({current_price:.{decimals}f})がEMA20({ema20:.{decimals}f})<"
            f"EMA50({ema50:.{decimals}f})の下にあり下降環境"
        )
    else:
        direction = HOLD
        reasons.append("価格とEMA20・EMA50の並びが揃っておらず環境認識は成立しません")

    if direction == HOLD:
        return BiasResult(direction=HOLD, reasons=reasons, current_price=current_price, atr=atr)

    key_level = support if direction == BUY else resistance
    target_level = resistance if direction == BUY else support
    key_label = "サポート" if direction == BUY else "レジスタンス"
    target_label = "レジスタンス" if direction == BUY else "サポート"
    key_source = support_source if direction == BUY else resistance_source
    target_source = resistance_source if direction == BUY else support_source

    if key_level is None:
        reasons.append(f"重要な{key_label}が見当たらないため環境認識は成立しません")
        return BiasResult(direction=HOLD, reasons=reasons, current_price=current_price, atr=atr)

    is_key_on_correct_side = (
        key_level["price"] < current_price if direction == BUY else key_level["price"] > current_price
    )
    if not is_key_on_correct_side:
        reasons.append(f"直近の{key_label}({key_level['price']:.{decimals}f})が価格の想定側にないため環境認識は成立しません")
        return BiasResult(direction=HOLD, reasons=reasons, current_price=current_price, atr=atr)

    reasons.append(f"価格は{key_source}の重要{key_label}({key_level['price']:.{decimals}f})の側に位置")

    if target_level is None:
        reasons.append(f"次の{target_label}が見当たらず値幅を確認できないため環境認識は成立しません")
        return BiasResult(direction=HOLD, reasons=reasons, current_price=current_price, atr=atr)

    room = abs(target_level["price"] - current_price)
    if atr <= 0 or room < MIN_ROOM_ATR_MULT * atr:
        room_atr = room / atr if atr > 0 else 0.0
        reasons.append(
            f"次の{target_label}（{target_source}、{target_level['price']:.{decimals}f}）までの値幅が"
            f"ATRの{room_atr:.1f}倍（必要{MIN_ROOM_ATR_MULT}倍）しかないため環境認識は成立しません"
        )
        return BiasResult(direction=HOLD, reasons=reasons, current_price=current_price, atr=atr)

    reasons.append(f"次の{target_label}（{target_source}）までの値幅はATRの{room / atr:.1f}倍あり十分（環境認識成立）")

    return BiasResult(
        direction=direction,
        reasons=reasons,
        current_price=current_price,
        atr=atr,
        key_level=key_level,
        target_level=target_level,
    )


def evaluate_15m_setup(m15_df: pd.DataFrame, bias: BiasResult) -> SetupResult:
    """15分足の押し目/戻り＋RSI転換からセットアップを判定する。

    Args:
        m15_df: indicators.add_indicators()適用済みの15分足DataFrame
        bias: evaluate_hourly_bias()の結果

    Returns:
        SetupResult
    """
    if bias.direction == HOLD:
        return SetupResult(ready=False, reasons=["環境認識が成立していないため評価対象外"])
    if len(m15_df) < 2:
        return SetupResult(ready=False, reasons=["15分足データが不足しています"])

    key_level = bias.key_level
    latest = m15_df.iloc[-1]
    prev = m15_df.iloc[-2]
    price = latest["close"]
    reasons = []

    pullback_pct = abs(price - key_level["price"]) / key_level["price"]
    is_pullback = pullback_pct <= PULLBACK_TOLERANCE_PCT
    if is_pullback:
        reasons.append(f"15分足の価格が重要ラインに押し目/戻り（誤差{pullback_pct * 100:.2f}%）")
    else:
        reasons.append(
            f"15分足の価格が重要ラインまで押し目/戻りを作っていません（誤差{pullback_pct * 100:.2f}%）"
        )

    if bias.direction == BUY:
        is_momentum_turning = latest["rsi14"] > prev["rsi14"]
    else:
        is_momentum_turning = latest["rsi14"] < prev["rsi14"]

    if is_momentum_turning:
        reasons.append(f"15分足RSI({prev['rsi14']:.1f}→{latest['rsi14']:.1f})が反転方向に向き始めています")
    else:
        reasons.append(f"15分足RSI({prev['rsi14']:.1f}→{latest['rsi14']:.1f})はまだ反転方向に向いていません")

    ready = is_pullback and is_momentum_turning
    return SetupResult(ready=ready, reasons=reasons)


def evaluate_5m_trigger(m5_df: pd.DataFrame, bias: BiasResult, setup: SetupResult) -> TriggerResult:
    """5分足の反発ローソク足＋高安ブレイク＋RSI確認からトリガーを判定する。

    Args:
        m5_df: indicators.add_indicators()適用済みの5分足DataFrame
        bias: evaluate_hourly_bias()の結果
        setup: evaluate_15m_setup()の結果

    Returns:
        TriggerResult
    """
    if not setup.ready:
        return TriggerResult(ready=False, reasons=["セットアップが成立していないため評価対象外"])
    if len(m5_df) < RECENT_HIGH_LOW_BARS + 2:
        return TriggerResult(ready=False, reasons=["5分足データが不足しています"])

    reasons = []
    latest = m5_df.iloc[-1]
    prev = m5_df.iloc[-2]

    # 反発ローソク足: 押し目/戻り自体が方向に対する逆行なので、
    # detect_patternには逆側のトレンドを渡してその反転パターンを検出する
    opposite_trend = "下降" if bias.direction == BUY else "上昇"
    pattern = detect_pattern(m5_df, opposite_trend)
    candle_ok = pattern["score"] > 0 if bias.direction == BUY else pattern["score"] < 0
    if candle_ok:
        reasons.append(f"反発を示すローソク足パターンを検出: {pattern['reason']}")
    else:
        reasons.append("反発を示すローソク足パターンがまだ確認できません")

    # 直近高値/安値のブレイク（直近RECENT_HIGH_LOW_BARS本、現在の足は含めない）
    recent_window = m5_df.iloc[-(RECENT_HIGH_LOW_BARS + 1):-1]
    if bias.direction == BUY:
        recent_high = recent_window["high"].max()
        breakout_ok = latest["close"] > recent_high
        reasons.append(
            (f"直近{RECENT_HIGH_LOW_BARS}本の高値({recent_high:.5f})を上抜けました" if breakout_ok
             else f"直近{RECENT_HIGH_LOW_BARS}本の高値({recent_high:.5f})をまだ上抜いていません")
        )
    else:
        recent_low = recent_window["low"].min()
        breakout_ok = latest["close"] < recent_low
        reasons.append(
            (f"直近{RECENT_HIGH_LOW_BARS}本の安値({recent_low:.5f})を下抜けました" if breakout_ok
             else f"直近{RECENT_HIGH_LOW_BARS}本の安値({recent_low:.5f})をまだ下抜いていません")
        )

    if bias.direction == BUY:
        rsi_ok = latest["rsi14"] > prev["rsi14"]
    else:
        rsi_ok = latest["rsi14"] < prev["rsi14"]
    reasons.append(
        f"5分足RSI({prev['rsi14']:.1f}→{latest['rsi14']:.1f})は方向{'に一致' if rsi_ok else 'とは不一致'}"
    )

    ready = candle_ok and breakout_ok and rsi_ok
    return TriggerResult(ready=ready, reasons=reasons)


def build_trade_plan(direction: str, current_price: float, bias: BiasResult, decimals: int = 3) -> TradePlan:
    """環境認識で確定した重要レベルから取引プランを組み立てる。

    エントリーは現在値（③のブレイク発生時点の実勢価格の目安）、損切りは
    重要レベルの少し外側（ATR×STOP_ATR_MULT）、利確は反対側の次のレベルとする。

    Args:
        direction: BUY/SELL
        current_price: 現在値（プランのエントリー目安として使う）
        bias: evaluate_hourly_bias()の結果（key_level/target_level/atrを使用）
        decimals: 通貨ペアに応じた価格表示桁数

    Returns:
        TradePlan
    """
    key_level = bias.key_level
    target_level = bias.target_level
    atr = bias.atr
    entry = current_price
    notes = []

    if direction == BUY:
        stop_loss = key_level["price"] - STOP_ATR_MULT * atr
        take_profit = target_level["price"]
        notes.append(f"エントリー目安は重要サポート({key_level['price']:.{decimals}f})付近")
        notes.append(f"損切りはサポートの少し下（ATR×{STOP_ATR_MULT}）に設定")
        notes.append(f"利確は次のレジスタンス({take_profit:.{decimals}f})を目標")
    else:
        stop_loss = key_level["price"] + STOP_ATR_MULT * atr
        take_profit = target_level["price"]
        notes.append(f"エントリー目安は重要レジスタンス({key_level['price']:.{decimals}f})付近")
        notes.append(f"損切りはレジスタンスの少し上（ATR×{STOP_ATR_MULT}）に設定")
        notes.append(f"利確は次のサポート({take_profit:.{decimals}f})を目標")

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


def _current_price(hourly_df: pd.DataFrame, m15_df: pd.DataFrame, m5_df: pd.DataFrame) -> float:
    """最も粒度の細かい足の終値を現在値として使う。"""
    for df in (m5_df, m15_df, hourly_df):
        if df is not None and len(df) > 0:
            return df.iloc[-1]["close"]
    raise ValueError("有効な価格データがありません")


def decide_stance(
    hourly_df: pd.DataFrame,
    m15_df: pd.DataFrame,
    m5_df: pd.DataFrame,
    levels_4h: list,
    levels_1h: list,
    decimals: int = 3,
) -> StanceResult:
    """3段階カスケードを順に評価し、選択中通貨ペアの取引提案を組み立てる。

    Args:
        hourly_df: indicators.add_indicators()適用済みの1時間足DataFrame
        m15_df: indicators.add_indicators()適用済みの15分足DataFrame
        m5_df: indicators.add_indicators()適用済みの5分足DataFrame
        levels_4h: support_resistance.detect_levels()を4時間足に適用した結果
        levels_1h: support_resistance.detect_levels()を1時間足に適用した結果
        decimals: 通貨ペアに応じた価格表示桁数

    Returns:
        StanceResult
    """
    bias = evaluate_hourly_bias(hourly_df, levels_4h, levels_1h, decimals)
    setup = evaluate_15m_setup(m15_df, bias)
    trigger = evaluate_5m_trigger(m5_df, bias, setup)

    if bias.direction == HOLD:
        stage = 0
    elif not setup.ready:
        stage = 1
    elif not trigger.ready:
        stage = 2
    else:
        stage = 3

    cautions = []
    trade_plan = None
    if bias.direction != HOLD:
        current_price = _current_price(hourly_df, m15_df, m5_df)
        trade_plan = build_trade_plan(bias.direction, current_price, bias, decimals)
        if trade_plan.risk_reward_ratio < RECOMMENDED_RISK_REWARD_RATIO:
            cautions.append(
                f"リスクリワード比が1:{trade_plan.risk_reward_ratio:.2f}とdoc推奨水準"
                f"（1:{RECOMMENDED_RISK_REWARD_RATIO}以上）を下回っています。"
            )

    sr_levels = {"support": bias.key_level if bias.direction == BUY else bias.target_level,
                 "resistance": bias.target_level if bias.direction == BUY else bias.key_level}

    return StanceResult(
        stance=bias.direction,
        stage=stage,
        bias=bias,
        setup=setup,
        trigger=trigger,
        cautions=cautions,
        sr_levels=sr_levels,
        trade_plan=trade_plan,
    )
