"""3段階カスケード判定エンジンのウォークフォワード・バックテスト（5分足解像度）。

src.strategy.decide_stance()を一切変更せず、1時間足・15分足・5分足の実データに
5分足の粒度でウォークフォワード（過去のある時点までの情報だけを使い、時系列順に
1本ずつ進めながら判定する方式）で当てはめ、③トリガーが成立した時点で
エントリーしたと仮定して利確/損切りまでをシミュレーションする。

前提・簡略化（pages/2_バックテスト.py の免責事項にも明記）:
- yfinanceの制約により15分足・5分足データは直近60日分しか取得できないため、
  検証できる期間・トレード数は従来の日足バックテスト（過去5年）よりはるかに
  少ない（数十件規模）。これは既知の制約として受け入れている
- 1時間足・15分足の窓は「現在の5分足バーの時点で既に確定（クローズ）している
  バーのみ」を使う（例: 10:35の5分足バーを評価する際、10:00〜11:00の1時間足バー
  はまだ確定していないため使わず、9:00始まりの1時間足バーまでを使う）。
  これを怠ると未確定の足の値動きを使ってしまう先読みバイアスが生じる
- ③トリガーは反発ローソク足＋直近高安のブレイクという「今この瞬間に確定した」
  条件のため、実際の裁量トレードのブレイクアウト成行/逆指値エントリーに相当する。
  よってエントリーはトリガー確定時点（その5分足バーの終値）で即座に約定したものと
  みなす（従来の日足バックテストのような「指値が別の日に到達するのを待つ」
  pending状態は、この手法の性質上不要）
- 同一バーでTP/SL両方に到達した場合は保守的に損切りが先に約定したとみなす
- 保有期間の上限（バー数）に達した場合はそのバーの終値で強制決済する
- 同時に保有できるポジションは1つ（保有中は新規シグナルを評価しない）
- スプレッド・手数料・スリッページ・複利計算は考慮しない
"""

from dataclasses import dataclass, field

import pandas as pd

from src.mtf_analysis import resample_to_4h
from src.strategy import BUY, decide_stance
from src.support_resistance import detect_levels

# サポレジ検出パラメータ（analysis_service.SR_PARAMSと同じ値）。
# 4時間足はdoc/判定ロジック仕様.mdが最優先とするサポレジ候補。
FOUR_H_SR_PARAMS = {"window": 5, "tolerance_pct": 0.0015, "min_touches": 2}
HOURLY_SR_PARAMS = {"window": 5, "tolerance_pct": 0.0007, "min_touches": 3}

# 各段階の判定に使う窓の長さ（バー数）。長すぎると1ステップの計算コストが
# 増えるため、指標の安定・サポレジ検出に必要な範囲に絞る。
HOURLY_WINDOW_BARS = 500
# 4時間足は「大きな構造」を捉えるためのレベルなので、1時間足SRより長い
# 期間（1時間足換算で2000本=4時間足で約500本）を元にリサンプルする。
FOUR_H_LOOKBACK_HOURLY_BARS = 2000
M15_WINDOW_BARS = 50
M5_WINDOW_BARS = 50

# 各時間足で指標が安定するまでに必要な最低本数
MIN_HOURLY_BARS = 60
MIN_M15_BARS = 5

EXIT_TAKE_PROFIT = "利確"
EXIT_STOP_LOSS = "損切り"
EXIT_TIME_LIMIT = "期間満了"


@dataclass
class Trade:
    entry_date: object
    direction: str
    entry: float
    stop_loss: float
    take_profit: float
    exit_date: object
    exit_price: float
    exit_reason: str
    pnl_pct: float


@dataclass
class BacktestResult:
    trades: list = field(default_factory=list)

    @property
    def total_trades(self) -> int:
        return len(self.trades)

    @property
    def win_rate(self) -> float:
        if not self.trades:
            return 0.0
        wins = sum(1 for t in self.trades if t.pnl_pct > 0)
        return wins / len(self.trades)

    @property
    def profit_factor(self) -> float:
        gains = sum(t.pnl_pct for t in self.trades if t.pnl_pct > 0)
        losses = -sum(t.pnl_pct for t in self.trades if t.pnl_pct < 0)
        if losses == 0:
            return float("inf") if gains > 0 else 0.0
        return gains / losses

    @property
    def total_return_pct(self) -> float:
        return sum(t.pnl_pct for t in self.trades) * 100

    @property
    def max_drawdown_pct(self) -> float:
        cumulative = 0.0
        peak = 0.0
        max_dd = 0.0
        for t in self.trades:
            cumulative += t.pnl_pct
            peak = max(peak, cumulative)
            max_dd = max(max_dd, peak - cumulative)
        return max_dd * 100

    @property
    def equity_curve(self) -> list:
        """トレードごとの累積損益(%)の推移。先頭に0を含む。"""
        cumulative = 0.0
        curve = [{"date": None, "cum_pct": 0.0}]
        for t in self.trades:
            cumulative += t.pnl_pct * 100
            curve.append({"date": t.exit_date, "cum_pct": cumulative})
        return curve


def run_backtest(
    hourly_df: pd.DataFrame,
    m15_df: pd.DataFrame,
    m5_df: pd.DataFrame,
    decimals: int = 3,
    warmup_bars: int = 100,
    max_holding_bars: int = 576,
) -> BacktestResult:
    """5分足解像度で3段階カスケード判定をウォークフォワードで検証する。

    Args:
        hourly_df: indicators.add_indicators()適用済みの1時間足DataFrame
        m15_df: indicators.add_indicators()適用済みの15分足DataFrame
        m5_df: indicators.add_indicators()適用済みの5分足DataFrame
        decimals: 通貨ペアに応じた価格表示桁数
        warmup_bars: この本数(5分足)が経過するまでは評価をスキップする
        max_holding_bars: この本数(5分足)を超えて未決済ならそのバーの終値で強制決済する
            （デフォルト576本=48時間）

    Returns:
        BacktestResult
    """
    trades = []
    position = None

    hourly_idx = hourly_df.index
    m15_idx = m15_df.index
    hp = 0  # hourly_df[:hp] が「現在のバー時点で確定済み」の1時間足バー
    mp = 0  # m15_df[:mp] が「現在のバー時点で確定済み」の15分足バー

    last_hour_key = None
    levels_1h = None
    levels_4h = None
    hourly_window = None

    n = len(m5_df)
    for i in range(warmup_bars, n):
        ts = m5_df.index[i]
        row = m5_df.iloc[i]

        cutoff_hour = ts.floor("h")
        cutoff_15 = ts.floor("15min")
        while hp < len(hourly_idx) and hourly_idx[hp] < cutoff_hour:
            hp += 1
        while mp < len(m15_idx) and m15_idx[mp] < cutoff_15:
            mp += 1

        if hp < MIN_HOURLY_BARS or mp < MIN_M15_BARS:
            continue

        if position is not None:
            is_buy = position["direction"] == BUY
            hit_sl = row["low"] <= position["stop_loss"] if is_buy else row["high"] >= position["stop_loss"]
            hit_tp = row["high"] >= position["take_profit"] if is_buy else row["low"] <= position["take_profit"]
            holding_bars = i - position["entry_index"]

            exit_price = None
            exit_reason = None
            if hit_sl:
                exit_price, exit_reason = position["stop_loss"], EXIT_STOP_LOSS
            elif hit_tp:
                exit_price, exit_reason = position["take_profit"], EXIT_TAKE_PROFIT
            elif holding_bars >= max_holding_bars:
                exit_price, exit_reason = row["close"], EXIT_TIME_LIMIT

            if exit_price is not None:
                direction_sign = 1 if is_buy else -1
                pnl_pct = (exit_price - position["entry"]) / position["entry"] * direction_sign
                trades.append(
                    Trade(
                        entry_date=position["entry_date"],
                        direction=position["direction"],
                        entry=position["entry"],
                        stop_loss=position["stop_loss"],
                        take_profit=position["take_profit"],
                        exit_date=ts,
                        exit_price=exit_price,
                        exit_reason=exit_reason,
                        pnl_pct=pnl_pct,
                    )
                )
                position = None
            continue

        hour_key = hourly_idx[hp - 1]
        if hour_key != last_hour_key or hourly_window is None:
            hourly_window = hourly_df.iloc[max(0, hp - HOURLY_WINDOW_BARS):hp]
            levels_1h = detect_levels(hourly_window, **HOURLY_SR_PARAMS)
            four_h_source = hourly_df.iloc[max(0, hp - FOUR_H_LOOKBACK_HOURLY_BARS):hp]
            levels_4h = detect_levels(resample_to_4h(four_h_source), **FOUR_H_SR_PARAMS)
            last_hour_key = hour_key

        m15_window = m15_df.iloc[max(0, mp - M15_WINDOW_BARS):mp]
        m5_window = m5_df.iloc[max(0, i - M5_WINDOW_BARS):i + 1]

        stance = decide_stance(hourly_window, m15_window, m5_window, levels_4h, levels_1h, decimals=decimals)

        if stance.stage == 3 and stance.trade_plan:
            plan = stance.trade_plan
            position = {
                "entry_date": ts,
                "entry_index": i,
                "direction": stance.stance,
                "entry": plan.entry,
                "stop_loss": plan.stop_loss,
                "take_profit": plan.take_profit,
            }

    return BacktestResult(trades=trades)
