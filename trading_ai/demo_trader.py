# -*- coding: utf-8 -*-
"""
自律学習トレードAI（デモ専用）

本物の過去の為替データで、AI にお金を使わずに売買させて学習させる。
本番（実際のお金）に進んでいいかを、合格ラインで判定する。

しくみ
- 6 体のエージェントが「次の 1 時間に上がるか下がるか」を予想する
- 結果が出るたびに、各エージェントが自分のモデルを更新する（自律学習）
- 当たっているエージェントほど発言力（重み）が上がる
- 全員の意見を重みつきで合わせ、自信があるときだけ売買する
- 手数料（スプレッド）込みで損益を計算する

判定は、設定を決めた後の「まだ見ていない期間（テスト期間）」の成績だけで行う。

使い方
    python3 demo_trader.py                # ドル円 1 時間足で実行
    python3 demo_trader.py --pair EURUSD=X
"""

import argparse
import math
import os
import pickle
import sys
import warnings

import numpy as np
import pandas as pd
from sklearn.linear_model import SGDClassifier
from sklearn.preprocessing import StandardScaler

warnings.filterwarnings("ignore")

HERE = os.path.dirname(os.path.abspath(__file__))

# ============================================================
# 設定（結果を見てから変えるとズルになるので、先に決めておく）
# ============================================================
START_CASH = 1_000_000      # 円
UNITS = 10_000              # 1 回の取引量（通貨単位）
SPREAD = {"USDJPY=X": 0.002, "EURUSD=X": 0.00002}  # 往復の手数料（約 0.2 pips）
WARMUP = 1_000              # 最初はこの本数だけ見て学習（売買しない）
TEST_SHARE = 0.4            # 最後の 40% をテスト期間にする
CONFIDENCE = 0.03           # 「上がる確率」が 50% から 3% 以上離れたときだけ売買
HEDGE_ETA = 0.05            # 発言力の変わりやすさ
RANDOM_RUNS = 200           # 適当売買の比較回数

GATE = {
    "min_trades": 300,          # 取引回数（少なすぎると運の可能性）
    "min_profit_factor": 1.2,   # 総利益 ÷ 総損失
    "max_drawdown": 0.10,       # 資金の最大落ち込み 10% まで
    "beat_random": 0.95,        # 適当売買の 95% より良いこと
}


# ============================================================
# データ
# ============================================================
def load_prices(pair):
    cache = os.path.join(HERE, "data", pair.replace("=", "_") + "_1h.csv")
    if os.path.exists(cache):
        df = pd.read_csv(cache, index_col=0, parse_dates=True)
    else:
        import yfinance as yf
        raw = yf.download(pair, period="730d", interval="1h", progress=False, auto_adjust=False)
        if raw.empty:
            sys.exit("データを取得できませんでした")
        raw.columns = [c[0] if isinstance(c, tuple) else c for c in raw.columns]
        df = raw[["Open", "High", "Low", "Close"]].dropna()
        os.makedirs(os.path.dirname(cache), exist_ok=True)
        df.to_csv(cache)
    df.index = pd.to_datetime(df.index, utc=True)
    return df[["Open", "High", "Low", "Close"]].astype(float)


def make_features(df):
    """時刻 t の特徴量は t の終値までの情報だけで作る（未来は見ない）"""
    c = df["Close"]
    r = np.log(c).diff()
    f = pd.DataFrame(index=df.index)
    for n in (1, 3, 6, 12, 24):
        f["ret_%d" % n] = np.log(c / c.shift(n))
    f["sma24"] = c / c.rolling(24).mean() - 1
    f["sma120"] = c / c.rolling(120).mean() - 1
    gain = r.clip(lower=0).rolling(14).mean()
    loss = (-r.clip(upper=0)).rolling(14).mean()
    f["rsi"] = gain / (gain + loss + 1e-12) - 0.5
    f["vol24"] = r.rolling(24).std()
    f["range"] = (df["High"] - df["Low"]) / c
    hour = df.index.hour
    f["hour_sin"] = np.sin(2 * np.pi * hour / 24)
    f["hour_cos"] = np.cos(2 * np.pi * hour / 24)
    nxt = c.shift(-1) - c                    # 答え（次の 1 時間の値動き）
    f["_move"] = nxt
    f["_close"] = c
    return f.dropna()


# ============================================================
# エージェント
# ============================================================
class LearningAgent:
    """オンライン学習する機械学習エージェント"""

    def __init__(self, name, model, cols):
        self.name, self.model, self.cols = name, model, cols
        self.scaler = StandardScaler()
        self.ready = False

    def predict(self, row):
        if not self.ready:
            return 0.5
        x = self.scaler.transform(row[self.cols].values.reshape(1, -1))
        if hasattr(self.model, "predict_proba"):
            return float(self.model.predict_proba(x)[0, 1])
        z = float(self.model.decision_function(x)[0])
        return 1 / (1 + math.exp(-max(-30, min(30, z))))

    def learn(self, row, up):
        x_raw = row[self.cols].values.reshape(1, -1)
        self.scaler.partial_fit(x_raw)
        x = self.scaler.transform(x_raw)
        self.model.partial_fit(x, [int(up)], classes=[0, 1])
        self.ready = True


class RuleAgent:
    """ルールで判断するエージェント（学習はしないが、発言力は成績で変わる）"""

    def __init__(self, name, fn):
        self.name, self.fn = name, fn

    def predict(self, row):
        return self.fn(row)

    def learn(self, row, up):
        pass


ALL = ["ret_1", "ret_3", "ret_6", "ret_12", "ret_24", "sma24", "sma120",
       "rsi", "vol24", "range", "hour_sin", "hour_cos"]


def trend_rule(r):
    return 0.5 + 0.1 * np.sign(r["sma24"])


def reversal_rule(r):
    return 0.5 - 0.1 * np.sign(r["rsi"]) * (abs(r["rsi"]) > 0.2)


def build_agents():
    return [
        LearningAgent("全部見る係", SGDClassifier(loss="log_loss", alpha=1e-3,
                                              learning_rate="constant", eta0=0.01), ALL),
        LearningAgent("短期の勢い係", SGDClassifier(loss="log_loss", alpha=1e-3,
                                               learning_rate="constant", eta0=0.01),
                      ["ret_1", "ret_3", "ret_6", "vol24"]),
        LearningAgent("トレンド係", SGDClassifier(loss="log_loss", alpha=1e-3,
                                             learning_rate="constant", eta0=0.01),
                      ["ret_12", "ret_24", "sma24", "sma120"]),
        LearningAgent("時間帯係", SGDClassifier(loss="modified_huber", alpha=1e-3,
                                              learning_rate="constant", eta0=0.005),
                      ["hour_sin", "hour_cos", "vol24", "range"]),
        RuleAgent("順張り係", trend_rule),
        RuleAgent("逆張り係", reversal_rule),
    ]


# ============================================================
# デモ売買
# ============================================================
def simulate(feat, spread, seed=None, positions=None):
    """
    seed なし: AI が売買（毎時間 予想 → 売買 → 結果 → 学習）
    positions あり: その売買を手数料込みで計算するだけ
    """
    n = len(feat)
    moves = feat["_move"].values
    if positions is None:
        agents = build_agents()
        weights = np.ones(len(agents)) / len(agents)
        positions = np.zeros(n)
        history = []
        for i in range(n):
            row = feat.iloc[i]
            preds = np.array([a.predict(row) for a in agents])
            p = float(np.dot(weights, preds))
            if i >= WARMUP:
                if p > 0.5 + CONFIDENCE:
                    positions[i] = 1
                elif p < 0.5 - CONFIDENCE:
                    positions[i] = -1
            up = moves[i] > 0
            # 結果を見て学習
            loss = -np.log(np.where(up, preds, 1 - preds).clip(1e-6, 1))
            weights *= np.exp(-HEDGE_ETA * loss)
            weights /= weights.sum()
            for a in agents:
                a.learn(row, up)
            if i % 500 == 0:
                history.append(weights.copy())
        brain = {"agents": agents, "weights": weights,
                 "names": [a.name for a in agents], "history": history}
    else:
        brain = None

    change = np.abs(np.diff(np.concatenate([[0], positions])))
    pnl = positions * moves * UNITS - change * (spread / 2) * UNITS
    return positions, pnl, brain


def stats(positions, pnl, start, end):
    p = pnl[start:end]
    pos = positions[start:end]
    equity = START_CASH + np.cumsum(p)
    peak = np.maximum.accumulate(np.concatenate([[START_CASH], equity]))[1:]
    dd = float(((peak - equity) / peak).max()) if len(equity) else 0.0
    # 1 回の取引 = 同じ向きのポジションが続いた区間
    trades = []
    cur, acc = 0, 0.0
    for q, x in zip(pos, p):
        if q != cur:
            if cur != 0:
                trades.append(acc)
            cur, acc = q, 0.0
        acc += x
    if cur != 0:
        trades.append(acc)
    trades = np.array(trades)
    wins, losses = trades[trades > 0].sum(), -trades[trades < 0].sum()
    return {
        "profit": float(p.sum()),
        "trades": int(len(trades)),
        "win_rate": float((trades > 0).mean()) if len(trades) else 0.0,
        "profit_factor": float(wins / losses) if losses > 0 else float("inf"),
        "max_drawdown": dd,
        "in_market": float((pos != 0).mean()),
    }


def random_profits(feat, spread, ai_pos, start, end, runs):
    """AI と同じくらいの頻度で、向きだけ適当に売買した場合"""
    rng = np.random.default_rng(0)
    active = ai_pos[start:end] != 0
    out = []
    for _ in range(runs):
        pos = np.zeros(len(feat))
        seg = np.where(active, rng.choice([-1, 1], size=active.size), 0)
        # AI と同じく、向きが続く長さも似せる（同じ区間内では向きを保つ）
        for k in range(1, seg.size):
            if seg[k] != 0 and seg[k - 1] != 0 and ai_pos[start + k] == ai_pos[start + k - 1]:
                seg[k] = seg[k - 1]
        pos[start:end] = seg
        _, pnl, _ = simulate(feat, spread, positions=pos)
        out.append(pnl[start:end].sum())
    return np.array(out)


# ============================================================
# レポート
# ============================================================
def yen(x):
    return "{:+,.0f}円".format(x)


def report(pair, feat, positions, pnl, brain, spread):
    n = len(feat)
    split = int(n * (1 - TEST_SHARE))
    learn = stats(positions, pnl, WARMUP, split)
    test = stats(positions, pnl, split, n)
    closes = feat["_close"].values
    hold = (closes[-1] + feat["_move"].values[-1] - closes[split]) * UNITS - spread / 2 * UNITS * 2
    rand = random_profits(feat, spread, positions, split, n, RANDOM_RUNS)
    beat = float((test["profit"] > rand).mean())

    d = feat.index
    print("=" * 56)
    print("自律学習トレードAI デモ結果  {}  1時間足".format(pair.replace("=X", "")))
    print("=" * 56)
    print("最初の資金 {:,}円 / 1回 {:,}通貨 / 手数料 往復{}".format(START_CASH, UNITS, spread))
    print("練習期間 : {} 〜 {}（{}本）".format(d[WARMUP].date(), d[split - 1].date(), split - WARMUP))
    print("テスト期間: {} 〜 {}（{}本・設定は一切変えずに判定する期間。100万円から始めた想定）".format(
        d[split].date(), d[-1].date(), n - split))

    for title, s in (("練習期間", learn), ("テスト期間", test)):
        print("\n[{}]".format(title))
        print("  損益        {}".format(yen(s["profit"])))
        print("  取引回数    {:,}回 / 勝率 {:.1%}".format(s["trades"], s["win_rate"]))
        print("  利益÷損失   {:.2f}".format(s["profit_factor"]))
        print("  最大の落ち込み {:.1%}".format(s["max_drawdown"]))
        print("  ポジションを持っていた時間 {:.0%}".format(s["in_market"]))

    print("\n[テスト期間の比較]")
    print("  AI                         {}".format(yen(test["profit"])))
    print("  ただ買って持っていた場合   {}".format(yen(hold)))
    print("  適当に売買（{}回の平均）  {}".format(RANDOM_RUNS, yen(rand.mean())))
    print("  AI が適当売買に勝った割合  {:.0%}".format(beat))

    print("\n[最後の発言力（学習の結果、誰を信用するようになったか）]")
    for name, w in sorted(zip(brain["names"], brain["weights"]), key=lambda x: -x[1]):
        print("  {:<8} {:5.1%} {}".format(name, w, "■" * int(w * 60)))

    checks = [
        ("取引回数 {}回以上".format(GATE["min_trades"]), test["trades"] >= GATE["min_trades"]),
        ("テスト期間で黒字", test["profit"] > 0),
        ("利益÷損失 {}以上".format(GATE["min_profit_factor"]),
         test["profit_factor"] >= GATE["min_profit_factor"]),
        ("最大の落ち込み {:.0%}以内".format(GATE["max_drawdown"]),
         test["max_drawdown"] <= GATE["max_drawdown"]),
        ("適当売買の{:.0%}より良い".format(GATE["beat_random"]), beat >= GATE["beat_random"]),
    ]
    print("\n[本番に進んでいいか 合格判定]")
    for label, ok in checks:
        print("  {} {}".format("✅" if ok else "❌", label))
    passed = all(ok for _, ok in checks)
    print()
    if passed:
        print("👉 合格。ただし次は「デモ口座でリアルタイム」に数か月。本物のお金はその後、少額から。")
    else:
        print("👉 不合格。本物のお金はかけないでください。デモで改良を続けます。")
    return passed, test, beat


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--pair", default="USDJPY=X")
    args = ap.parse_args()
    spread = SPREAD.get(args.pair, 0.002)

    feat = make_features(load_prices(args.pair))
    positions, pnl, brain = simulate(feat, spread)
    report(args.pair, feat, positions, pnl, brain, spread)

    with open(os.path.join(HERE, "brain.pkl"), "wb") as fh:
        pickle.dump({"pair": args.pair, "weights": brain["weights"],
                     "names": brain["names"], "agents": brain["agents"]}, fh)
    print("\n学習した脳を brain.pkl に保存しました")


if __name__ == "__main__":
    main()
