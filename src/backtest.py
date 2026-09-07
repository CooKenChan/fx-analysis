"""ルールベース判定エンジンのウォークフォワード・バックテスト。

src.strategy.decide_stance()/build_trade_plan()を一切変更せず、過去の日足データに
日次で当てはめてシグナル発生から利確/損切りまでをシミュレーションする。

前提・簡略化（pages/2_バックテスト.py の免責事項にも明記）:
- MTFは1時間足の取得期間が短い（INTERVAL_PERIOD_MAP参照）ため全期間を検証できず、
  日足トレンドを3時間足すべての代用値として近似する
- 新規指値はシグナル発生後、実際に価格がその水準に到達した日に約定したものとして扱う
  （entry_expiry_days以内に到達しなければ、その注文は失効し不成立として扱う）。
  損切り・利確はシグナル発生時点の水準のまま固定する（実際のIFD-OCO注文と同様、
  約定を待つ間に条件を再計算することはない）
  - **実データ検証で判明した制約**: 以前は指値が実際に到達したかを検証せず、
    シグナル発生日に無条件で約定したものとして扱っていた。実データで検証したところ
    約定価格の73%がその日の実際の値幅の外にあり、成績を大きく水増ししていたことが
    判明したため、指値到達を確認する方式に修正した
- 同日にTP/SL両方に到達した場合は保守的に損切りが先に約定したとみなす
- 保有期間の上限に達した場合はその日の終値で強制決済する
- 同時に保有できるポジション・保留中の新規注文は1つ（保有中/保留中は新規シグナルを評価しない）
- スプレッド・手数料・スリッページ・複利計算は考慮しない
"""

from dataclasses import dataclass, field

import pandas as pd

from src.analysis_service import SR_PARAMS
from src.mtf_analysis import analyze_mtf, classify_trend
from src.strategy import BUY, SELL, decide_stance
from src.support_resistance import detect_levels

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


def _approx_mtf(window_df: pd.DataFrame) -> dict:
    """MTF判定を日足トレンドのみで近似する（1時間足の取得期間が短いため）。"""
    trend = classify_trend(window_df)
    return analyze_mtf({"日足": trend, "4時間足": trend, "1時間足": trend})


def run_backtest(
    daily_df: pd.DataFrame,
    decimals: int = 3,
    warmup: int = 60,
    max_holding_days: int = 20,
    entry_expiry_days: int = 10,
) -> BacktestResult:
    """日足データに対しルールベース判定エンジンをウォークフォワードで検証する。

    Args:
        daily_df: indicators.add_indicators()適用済みの日足DataFrame
        decimals: 通貨ペアに応じた価格表示桁数
        warmup: この本数のデータが揃うまではシグナル評価をスキップする
        max_holding_days: この日数を超えて未決済ならその日の終値で強制決済する
        entry_expiry_days: 新規指値がこの日数以内に約定しなければ失効させる

    Returns:
        BacktestResult
    """
    trades = []
    position = None
    pending = None  # 約定待ちの新規指値注文（{"signal_index", "direction", "entry", "stop_loss", "take_profit"}）
    sr_params = SR_PARAMS["日足"]

    for i in range(warmup, len(daily_df)):
        current_date = daily_df.index[i]
        row = daily_df.iloc[i]

        if position is not None:
            is_buy = position["direction"] == BUY
            hit_sl = row["low"] <= position["stop_loss"] if is_buy else row["high"] >= position["stop_loss"]
            hit_tp = row["high"] >= position["take_profit"] if is_buy else row["low"] <= position["take_profit"]
            holding_days = i - position["entry_index"]

            exit_price = None
            exit_reason = None
            if hit_sl:
                exit_price, exit_reason = position["stop_loss"], EXIT_STOP_LOSS
            elif hit_tp:
                exit_price, exit_reason = position["take_profit"], EXIT_TAKE_PROFIT
            elif holding_days >= max_holding_days:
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
                        exit_date=current_date,
                        exit_price=exit_price,
                        exit_reason=exit_reason,
                        pnl_pct=pnl_pct,
                    )
                )
                position = None
            continue

        if pending is not None:
            is_buy = pending["direction"] == BUY
            touched = row["low"] <= pending["entry"] if is_buy else row["high"] >= pending["entry"]
            waited_days = i - pending["signal_index"]

            if touched:
                position = {
                    "entry_date": current_date,
                    "entry_index": i,
                    "direction": pending["direction"],
                    "entry": pending["entry"],
                    "stop_loss": pending["stop_loss"],
                    "take_profit": pending["take_profit"],
                }
                pending = None
            elif waited_days >= entry_expiry_days:
                pending = None  # 指値が届かないまま失効（不成立）
            continue

        window = daily_df.iloc[: i + 1]
        mtf = _approx_mtf(window)
        levels = detect_levels(window, **sr_params)
        stance = decide_stance(window, mtf, levels, decimals=decimals)

        if stance.stance in (BUY, SELL) and stance.trade_plan:
            pending = {
                "signal_index": i,
                "direction": stance.stance,
                "entry": stance.trade_plan.entry,
                "stop_loss": stance.trade_plan.stop_loss,
                "take_profit": stance.trade_plan.take_profit,
            }

    return BacktestResult(trades=trades)
