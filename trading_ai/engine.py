# -*- coding: utf-8 -*-
"""
自律学習トレードAI v2 の共通エンジン

過去データでのデモ（backtest.py）と、デモ口座でのリアルタイム運用（live_demo.py）が
まったく同じ AI・同じ売買ルールを使うための部品。

v1 からの改良（v1 は「小さく勝って大きく負ける」で不合格だった）
- 損切り: 平均的な値幅（ATR）の 1.5 倍逆に動いたら自動で逃げる
- 利確: 損切りの 2 倍の幅。勝つときは大きく勝つ
- 予想する先を 1 時間後 → 4 時間後に変更（細かいノイズに振り回されない）
- 学習は「大きく動いた回」を重くする（小さい動きばかり当てるのを防ぐ）
- 1 回の取引で失ってよいのは資金の 0.5% まで（損切り幅から取引量を決める）
- レバレッジは日本の上限 25 倍まで
- 資金が最高値から 15% 減ったら、それ以降は取引を止める（緊急停止）
"""

import math
import os

import numpy as np
import pandas as pd
from sklearn.linear_model import SGDClassifier
from sklearn.preprocessing import StandardScaler

HERE = os.path.dirname(os.path.abspath(__file__))

# ============================================================
# 設定（判定用データを見る前に固定する）
# ============================================================
CFG = {
    "horizon": 24,           # 何時間後を予想するか（この間隔で売買判断）
    "warmup": 1500,          # 最初はこの本数だけ学習（売買しない）
    "confidence": 0.05,      # 上がる確率が 50% から 5% 以上離れたら売買
    "stop_atr": 1.5,         # 損切り幅 = ATR × 1.5
    "take_atr": 3.0,         # 利確幅   = ATR × 3.0
    "risk": 0.005,           # 1 回で失ってよい資金の割合
    "max_leverage": 25.0,
    "kill_drawdown": 0.15,   # 最高値からこれだけ減ったら取引停止
    "hedge_eta": 0.05,
}

# 往復の手数料（スプレッド）。損切りのときはさらに半分ずれる想定
SPREAD = {
    "USDJPY": 0.003, "EURJPY": 0.005, "GBPJPY": 0.008, "AUDJPY": 0.005,
    "EURUSD": 0.00003, "GBPUSD": 0.00006, "AUDUSD": 0.00005,
}


# ============================================================
# データ
# ============================================================
def load_history(pair, refresh=False):
    """yfinance の 1 時間足（約 2 年分）。pair は "USDJPY" の形"""
    cache = os.path.join(HERE, "data", pair + "_1h.csv")
    if os.path.exists(cache) and not refresh:
        df = pd.read_csv(cache, index_col=0)
    else:
        import yfinance as yf
        raw = yf.download(pair + "=X", period="730d", interval="1h",
                          progress=False, auto_adjust=False)
        if raw.empty:
            raise RuntimeError(pair + " のデータを取得できませんでした")
        raw.columns = [c[0] if isinstance(c, tuple) else c for c in raw.columns]
        df = raw[["Open", "High", "Low", "Close"]].dropna()
        os.makedirs(os.path.dirname(cache), exist_ok=True)
        df.to_csv(cache)
    df.index = pd.to_datetime(df.index, utc=True)
    return df[["Open", "High", "Low", "Close"]].astype(float)


FEATURES = ["ret_1", "ret_4", "ret_12", "ret_24", "ret_72", "sma24", "sma120",
            "rsi", "vol24", "atr_rel", "hour_sin", "hour_cos"]
GROUPS = {
    "all": FEATURES,
    "short": ["ret_1", "ret_4", "ret_12", "vol24"],
    "trend": ["ret_24", "ret_72", "sma24", "sma120"],
    "session": ["hour_sin", "hour_cos", "vol24", "atr_rel"],
}


def make_features(df):
    """時刻 t の値は t の足が確定した時点の情報だけで作る（未来は見ない）"""
    c, h, l = df["Close"], df["High"], df["Low"]
    r = np.log(c).diff()
    f = pd.DataFrame(index=df.index)
    for n in (1, 4, 12, 24, 72):
        f["ret_%d" % n] = np.log(c / c.shift(n))
    f["sma24"] = c / c.rolling(24).mean() - 1
    f["sma120"] = c / c.rolling(120).mean() - 1
    gain = r.clip(lower=0).rolling(14).mean()
    loss = (-r.clip(upper=0)).rolling(14).mean()
    f["rsi"] = gain / (gain + loss + 1e-12) - 0.5
    f["vol24"] = r.rolling(24).std()
    tr = pd.concat([h - l, (h - c.shift()).abs(), (l - c.shift()).abs()], axis=1).max(axis=1)
    atr = tr.rolling(24).mean()
    f["atr_rel"] = atr / c
    hour = df.index.hour
    f["hour_sin"] = np.sin(2 * np.pi * hour / 24)
    f["hour_cos"] = np.cos(2 * np.pi * hour / 24)
    f["atr"] = atr
    f = f.join(df[["High", "Low", "Close"]])
    return f.dropna()


# ============================================================
# AI の頭脳（エージェントたち）
# ============================================================
def trend_rule(x):
    return 0.5 + 0.1 * np.sign(x["sma24"])


def reversal_rule(x):
    return 0.5 - 0.1 * np.sign(x["rsi"]) * (abs(x["rsi"]) > 0.2)


class LearningAgent:
    def __init__(self, name, group, loss="log_loss", eta0=0.01):
        self.name = name
        self.idx = [FEATURES.index(k) for k in GROUPS[group]]
        self.model = SGDClassifier(loss=loss, alpha=1e-3, learning_rate="constant", eta0=eta0)
        self.scaler = StandardScaler()
        self.ready = False

    def predict(self, vec, row):
        if not self.ready:
            return 0.5
        x = self.scaler.transform(vec[self.idx].reshape(1, -1))
        return float(self.model.predict_proba(x)[0, 1])

    def learn(self, vec, up, weight):
        x_raw = vec[self.idx].reshape(1, -1)
        self.scaler.partial_fit(x_raw)
        self.model.partial_fit(self.scaler.transform(x_raw), [int(up)],
                               classes=[0, 1], sample_weight=[weight])
        self.ready = True


class RuleAgent:
    def __init__(self, name, fn):
        self.name, self.fn = name, fn

    def predict(self, vec, row):
        return float(self.fn(row))

    def learn(self, vec, up, weight):
        pass


class Brain:
    """6 体のエージェントと、それぞれの発言力"""

    def __init__(self):
        self.agents = [
            LearningAgent("全部見る係", "all"),
            LearningAgent("短期の勢い係", "short"),
            LearningAgent("トレンド係", "trend"),
            LearningAgent("時間帯係", "session", loss="modified_huber", eta0=0.005),
            RuleAgent("順張り係", trend_rule),
            RuleAgent("逆張り係", reversal_rule),
        ]
        self.weights = np.ones(len(self.agents)) / len(self.agents)
        self.seen = 0

    @property
    def names(self):
        return [a.name for a in self.agents]

    def predict(self, vec, row):
        preds = np.array([a.predict(vec, row) for a in self.agents])
        return float(np.dot(self.weights, preds)), preds

    def learn(self, vec, row, move, atr):
        """結果（move）が分かった過去の時点を学習する。大きく動いた回ほど重く"""
        up = move > 0
        weight = float(min(3.0, abs(move) / atr)) if atr > 0 else 1.0
        if weight <= 0:
            return
        preds = np.array([a.predict(vec, row) for a in self.agents])
        loss = -np.log(np.where(up, preds, 1 - preds).clip(1e-6, 1))
        self.weights *= np.exp(-CFG["hedge_eta"] * weight * loss)
        self.weights /= self.weights.sum()
        for a in self.agents:
            a.learn(vec, up, weight)
        self.seen += 1


def decide(p):
    if p > 0.5 + CFG["confidence"]:
        return 1
    if p < 0.5 - CFG["confidence"]:
        return -1
    return 0


def run_brain(feat, brain=None):
    """
    過去データを 1 本ずつ流して、売買の合図（1=買い, -1=売り, 0=何もしない）を作る。
    時点 i で学習に使えるのは、結果がもう分かっている i - horizon までだけ。
    """
    H = CFG["horizon"]
    brain = brain or Brain()
    X = feat[FEATURES].values
    close, atr = feat["Close"].values, feat["atr"].values
    rows = feat[["sma24", "rsi"]].to_dict("records")
    signals = np.zeros(len(feat), dtype=int)
    probs = np.full(len(feat), 0.5)
    for i in range(len(feat)):
        j = i - H
        if j >= 0:
            brain.learn(X[j], rows[j], close[i] - close[j], atr[j])
        if i % H == 0:
            p, _ = brain.predict(X[i], rows[i])
            probs[i] = p
            if i >= CFG["warmup"]:
                signals[i] = decide(p)
    return signals, probs, brain


# ============================================================
# 売買の実行（損切り・利確・資金管理・緊急停止）
# ============================================================
def position_size(equity, price, atr):
    stop_dist = CFG["stop_atr"] * atr
    units = CFG["risk"] * equity / stop_dist
    return min(units, CFG["max_leverage"] * equity / price), stop_dist


def execute(feat, signals, spread):
    """
    合図どおりに売買した結果を返す。資金は 1.0 から始まる割合で計算する
    （100 万円で始めたら、最後の値 × 100 万円）。
    """
    H = CFG["horizon"]
    high, low, close, atr = (feat[k].values for k in ("High", "Low", "Close", "atr"))
    n = len(feat)
    equity, peak, halted = 1.0, 1.0, False
    curve = np.ones(n)
    trades = []
    pos = None  # (side, entry, units, stop, take, exit_i, entry_i)
    for i in range(n):
        if pos is not None and i > pos[6]:
            side, entry, units, stop, take, exit_i, entry_i = pos
            exit_price, why = None, None
            if side > 0:
                if low[i] <= stop:
                    exit_price, why = stop - spread / 2, "損切り"
                elif high[i] >= take:
                    exit_price, why = take, "利確"
            else:
                if high[i] >= stop:
                    exit_price, why = stop + spread / 2, "損切り"
                elif low[i] <= take:
                    exit_price, why = take, "利確"
            if exit_price is None and i >= exit_i:
                exit_price, why = close[i], "時間切れ"
            if exit_price is not None:
                exit_price -= side * spread / 2
                pnl = side * (exit_price - entry) * units
                trades.append((entry_i, i, side, pnl / equity, why))
                equity += pnl
                pos = None
                peak = max(peak, equity)
                if equity < peak * (1 - CFG["kill_drawdown"]):
                    halted = True
        if pos is None and not halted and signals[i] != 0 and atr[i] > 0:
            side = int(signals[i])
            entry = close[i] + side * spread / 2
            units, stop_dist = position_size(equity, close[i], atr[i])
            stop = entry - side * stop_dist
            take = entry + side * CFG["take_atr"] * atr[i]
            pos = (side, entry, units, stop, take, i + H, i)
        mark = equity
        if pos is not None:
            mark += pos[0] * (close[i] - pos[1]) * pos[2]
        curve[i] = mark
    return {"equity": equity, "curve": curve, "trades": trades, "halted": halted}


def summarize(result, start=0):
    trades = [t for t in result["trades"] if t[0] >= start]
    r = np.array([t[3] for t in trades]) if trades else np.zeros(0)
    curve = result["curve"][start:]
    curve = curve / curve[0] if len(curve) else curve
    peak = np.maximum.accumulate(curve) if len(curve) else curve
    dd = float(((peak - curve) / peak).max()) if len(curve) else 0.0
    gains, losses = r[r > 0].sum(), -r[r < 0].sum()
    reasons = {}
    for t in trades:
        reasons[t[4]] = reasons.get(t[4], 0) + 1
    return {
        "return": float(curve[-1] - 1) if len(curve) else 0.0,
        "trades": int(len(r)),
        "win_rate": float((r > 0).mean()) if len(r) else 0.0,
        "avg_win": float(r[r > 0].mean()) if (r > 0).any() else 0.0,
        "avg_loss": float(r[r < 0].mean()) if (r < 0).any() else 0.0,
        "profit_factor": float(gains / losses) if losses > 0 else float("inf"),
        "max_drawdown": dd,
        "reasons": reasons,
        "halted": result["halted"],
    }


def random_returns(feat, signals, spread, runs=200, seed=0):
    """AI と同じタイミングで、向きだけ適当に決めた場合の成績"""
    rng = np.random.default_rng(seed)
    active = signals != 0
    out = []
    for _ in range(runs):
        s = np.where(active, rng.choice([-1, 1], size=len(signals)), 0)
        out.append(execute(feat, s, spread)["equity"] - 1)
    return np.array(out)


GATE = {
    "min_trades": 100,
    "min_profit_factor": 1.2,
    "max_drawdown": 0.10,
    "beat_random": 0.95,
}


def gate_checks(s, beat):
    return [
        ("取引 {}回以上".format(GATE["min_trades"]), s["trades"] >= GATE["min_trades"]),
        ("黒字", s["return"] > 0),
        ("利益÷損失 {}以上".format(GATE["min_profit_factor"]),
         s["profit_factor"] >= GATE["min_profit_factor"]),
        ("最大の落ち込み {:.0%}以内".format(GATE["max_drawdown"]),
         s["max_drawdown"] <= GATE["max_drawdown"]),
        ("適当売買の{:.0%}より良い".format(GATE["beat_random"]), beat >= GATE["beat_random"]),
        ("緊急停止していない", not s["halted"]),
    ]
