# -*- coding: utf-8 -*-
"""
自律学習トレードAI v2  リアルタイム デモ運用

過去データのデモと同じ AI（engine.py）を、今の相場でリアルタイムに動かす。
動かしながら毎時間学習を続ける。

2 つのモード
- paper（標準）: 口座いらず。今の相場データを取ってきて、手元で仮想の売買をする
- oanda       : OANDA証券の「デモ口座（fxTrade Practice）」に本当に注文を出す
                 ※ 接続先はデモ口座のサーバーに固定。本物のお金の口座にはつながらない

安全装置
- 1 日の損失が資金の 2% を超えたら、その日は新しい取引をしない
- 運用開始からの最高値より 10% 減ったら、新しい取引を止める（手で state を消すまで再開しない）
  持っているポジションは、損切り・利確・時間切れで閉じる
- 口座に把握していない取引があったら、新しい注文はしない（二重注文の防止）
- 1 回の取引量の上限 MAX_UNITS
- 損切り・利確の注文は、建てると同時に口座側に入れる（このプログラムが止まっても効く）

使い方
    python3 live_demo.py                       # paper モードで 1 回だけ判断
    python3 live_demo.py --loop                # paper モードで毎時間動かし続ける
    OANDA_ACCOUNT=xxx-xxx-xxxxxxx-xxx OANDA_TOKEN=... python3 live_demo.py --oanda --loop
"""

import argparse
import csv
import datetime as dt
import json
import os
import pickle
import time
import warnings

import numpy as np
import pandas as pd

import engine as E

warnings.filterwarnings("ignore")

PRACTICE_URL = "https://api-fxpractice.oanda.com"   # デモ口座専用。本番口座の URL は書かない
MAX_UNITS = 100_000
DAILY_LOSS_LIMIT = 0.02
TOTAL_STOP = 0.10
DECIDE_HOUR_UTC = 0          # 1 日 1 回、この時刻（UTC）の足が確定したら判断（日本時間 9 時）
PAPER_START = 1_000_000      # paper モードの仮想資金（円）


def now_utc():
    return dt.datetime.now(dt.timezone.utc)


def log(msg):
    print("[{}] {}".format(now_utc().astimezone().strftime("%m-%d %H:%M"), msg), flush=True)


# ============================================================
# 口座（paper と OANDA デモ口座で同じ使い方）
# ============================================================
class PaperBroker:
    """手元で仮想売買する。データは yfinance（約 1 時間遅れることがある）"""

    name = "paper"

    def __init__(self, pair, state):
        self.pair, self.state = pair, state
        self.state.setdefault("paper_cash", PAPER_START)

    def candles(self):
        return E.load_history(self.pair, refresh=True)

    def equity(self, price):
        eq = self.state["paper_cash"]
        p = self.state.get("position")
        if p:
            eq += p["side"] * (price - p["entry"]) * p["units"]
        return eq

    def open(self, side, units, price, stop, take, spread):
        entry = price + side * spread / 2
        return {"id": "paper-%d" % int(time.time()), "entry": entry}

    def check_exit(self, p, df, spread):
        """前回から今回までの足で、損切り・利確に触れたか"""
        since = pd.Timestamp(p["checked"])
        for t, row in df[df.index > since].iterrows():
            if p["side"] > 0:
                if row["Low"] <= p["stop"]:
                    return p["stop"] - spread, "損切り"
                if row["High"] >= p["take"]:
                    return p["take"] - spread / 2, "利確"
            else:
                if row["High"] >= p["stop"]:
                    return p["stop"] + spread, "損切り"
                if row["Low"] <= p["take"]:
                    return p["take"] + spread / 2, "利確"
        return None, None

    def close(self, p, price, spread):
        exit_price = price - p["side"] * spread / 2
        return exit_price

    def settle(self, p, exit_price):
        pnl = p["side"] * (exit_price - p["entry"]) * p["units"]
        self.state["paper_cash"] += pnl
        return pnl

    def untracked_trades(self, p):
        return []


class OandaPracticeBroker:
    """OANDA証券 デモ口座（fxTrade Practice）。v20 REST API"""

    name = "oanda"

    def __init__(self, pair, state):
        import requests
        self.requests = requests
        self.pair, self.state = pair, state
        self.instrument = pair[:3] + "_" + pair[3:]
        self.account = os.environ.get("OANDA_ACCOUNT", "")
        if not self.account:
            raise SystemExit("OANDA_ACCOUNT（デモ口座の口座番号）を設定してください")
        base = os.environ.get("OANDA_TEST_URL", PRACTICE_URL)
        if base != PRACTICE_URL and not base.startswith("http://127.0.0.1"):
            raise SystemExit("接続先はデモ口座（{}）だけです".format(PRACTICE_URL))
        self.base = base
        token = os.environ.get("OANDA_TOKEN", "proxy-injected")
        self.headers = {"Authorization": "Bearer " + token,
                        "Content-Type": "application/json",
                        "Accept-Datetime-Format": "RFC3339"}
        self.digits = 3 if pair.endswith("JPY") else 5

    def _get(self, path, **params):
        r = self.requests.get(self.base + path, headers=self.headers, params=params, timeout=20)
        r.raise_for_status()
        return r.json()

    def _send(self, method, path, body):
        r = self.requests.request(method, self.base + path, headers=self.headers,
                                  data=json.dumps(body), timeout=20)
        if r.status_code >= 400:
            raise RuntimeError("OANDA {}: {}".format(r.status_code, r.text[:300]))
        return r.json()

    def candles(self):
        data = self._get("/v3/instruments/{}/candles".format(self.instrument),
                         granularity="H1", count=500, price="M")
        rows = [(c["time"], float(c["mid"]["o"]), float(c["mid"]["h"]),
                 float(c["mid"]["l"]), float(c["mid"]["c"]))
                for c in data["candles"] if c["complete"]]
        df = pd.DataFrame(rows, columns=["t", "Open", "High", "Low", "Close"]).set_index("t")
        df.index = pd.to_datetime(df.index, utc=True)
        return df

    def equity(self, price):
        return float(self._get("/v3/accounts/{}/summary".format(self.account))["account"]["NAV"])

    def open(self, side, units, price, stop, take, spread):
        fmt = "{:.%df}" % self.digits
        body = {"order": {
            "type": "MARKET", "instrument": self.instrument,
            "units": str(int(side * units)), "timeInForce": "FOK", "positionFill": "DEFAULT",
            "stopLossOnFill": {"price": fmt.format(stop)},
            "takeProfitOnFill": {"price": fmt.format(take)},
        }}
        res = self._send("POST", "/v3/accounts/{}/orders".format(self.account), body)
        fill = res.get("orderFillTransaction")
        if not fill:
            raise RuntimeError("注文が約定しませんでした: {}".format(
                res.get("orderCancelTransaction", {}).get("reason", res)))
        return {"id": fill["tradeOpened"]["tradeID"], "entry": float(fill["price"])}

    def check_exit(self, p, df, spread):
        """損切り・利確は口座側で実行される。取引がもう閉じているかを確認する"""
        trade = self._get("/v3/accounts/{}/trades/{}".format(self.account, p["id"]))["trade"]
        if trade["state"] == "CLOSED":
            p["realized"] = float(trade.get("realizedPL", 0))
            return float(trade.get("averageClosePrice", p["entry"])), "口座側の損切り・利確"
        return None, None

    def close(self, p, price, spread):
        res = self._send("PUT", "/v3/accounts/{}/trades/{}/close".format(self.account, p["id"]), {})
        fill = res["orderFillTransaction"]
        closed = fill.get("tradesClosed") or [{}]
        if "realizedPL" in closed[0]:
            p["realized"] = float(closed[0]["realizedPL"])
        return float(fill["price"])

    def settle(self, p, exit_price):
        """口座が計算した確定損益があればそれを使う"""
        if "realized" in p:
            return p["realized"]
        return p["side"] * (exit_price - p["entry"]) * p["units"]

    def untracked_trades(self, p):
        """口座にあるのに、このプログラムが把握していない取引（二重注文の防止）"""
        trades = self._get("/v3/accounts/{}/openTrades".format(self.account)).get("trades", [])
        mine = p["id"] if p else None
        return [t["id"] for t in trades if t["instrument"] == self.instrument and t["id"] != mine]


# ============================================================
# 1 回分の判断
# ============================================================
def load_brain(pair):
    path = os.path.join(E.HERE, "brains", pair + ".pkl")
    if os.path.exists(path):
        with open(path, "rb") as fh:
            saved = pickle.load(fh)
        return saved["brain"], pd.Timestamp(saved.get("learned_until", saved["trained_until"]))
    log("学習済みの脳がないので、過去データで学習します（1〜2 分）")
    feat = E.make_features(E.load_history(pair, refresh=True))
    _, _, brain = E.run_brain(feat)
    return brain, feat.index[-1 - E.CFG["horizon"]]


def save_brain(pair, brain, learned_until):
    os.makedirs(os.path.join(E.HERE, "brains"), exist_ok=True)
    with open(os.path.join(E.HERE, "brains", pair + ".pkl"), "wb") as fh:
        pickle.dump({"pair": pair, "brain": brain, "trained_until": str(learned_until),
                     "learned_until": str(learned_until)}, fh)


def keep_learning(brain, feat, learned_until):
    """結果が出た新しい足だけ学習する（同じ足を 2 回学習しない）"""
    H = E.CFG["horizon"]
    X = feat[E.FEATURES].values
    close, atr = feat["Close"].values, feat["atr"].values
    rows = feat[["sma24", "rsi"]].to_dict("records")
    n_new = 0
    for j in range(len(feat) - H):
        if feat.index[j] > learned_until:
            brain.learn(X[j], rows[j], close[j + H] - close[j], atr[j])
            learned_until = feat.index[j]
            n_new += 1
    return learned_until, n_new


def write_log(pair, row):
    path = os.path.join(E.HERE, "live_log_{}.csv".format(pair))
    new = not os.path.exists(path)
    with open(path, "a", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh)
        if new:
            w.writerow(["time", "event", "side", "units", "price", "stop", "take", "pnl", "equity", "note"])
        w.writerow(row)


def cycle(pair, broker, state, save=lambda s: None):
    spread = E.SPREAD[pair]
    df = broker.candles()
    feat = E.make_features(df)
    last_t = feat.index[-1]
    price = float(feat["Close"].iloc[-1])
    atr = float(feat["atr"].iloc[-1])

    brain, learned_until = load_brain(pair)
    learned_until, n_new = keep_learning(brain, feat, learned_until)
    save_brain(pair, brain, learned_until)
    if n_new:
        log("新しく {} 本の結果を学習しました".format(n_new))

    # 決済の確認
    p = state.get("position")
    if p:
        exit_price, why = broker.check_exit(p, df, spread)
        if exit_price is None and last_t >= pd.Timestamp(p["exit_time"]):
            exit_price, why = broker.close(p, price, spread), "時間切れ"
        if exit_price is not None:
            pnl = broker.settle(p, exit_price)
            state["position"] = None
            log("決済（{}）損益 {:+,.0f}円".format(why, pnl))
            write_log(pair, [now_utc().isoformat(), "close", p["side"], p["units"], exit_price,
                             "", "", round(pnl), "", why])
        else:
            p["checked"] = str(last_t)

    equity = broker.equity(price)
    today = now_utc().date().isoformat()
    if state.get("day") != today:
        state["day"], state["day_start"] = today, equity
    state["peak"] = max(state.get("peak", equity), equity)
    state.setdefault("start_equity", equity)

    if equity < state["peak"] * (1 - TOTAL_STOP):
        state["halted"] = True
    if state.get("halted"):
        log("🛑 最高値から {:.0%} 以上減ったので停止中（資金 {:,.0f}円）".format(TOTAL_STOP, equity))
        return state
    if equity < state["day_start"] * (1 - DAILY_LOSS_LIMIT):
        log("⏸ 今日の損失が {:.0%} を超えたので、今日は新しい取引をしません".format(DAILY_LOSS_LIMIT))
        return state

    unknown = broker.untracked_trades(state.get("position"))
    if unknown:
        log("⚠️ 口座に把握していない取引 {} があるので、新しい注文はしません。"
            "口座の画面で確認してください".format(", ".join(unknown)))
        return state

    # 判断（1 日 1 回）
    if state.get("position") or last_t.hour != DECIDE_HOUR_UTC or state.get("decided") == str(last_t):
        log("様子見（資金 {:,.0f}円 / 価格 {:.3f} / {}）".format(
            equity, price, "ポジションあり" if state.get("position") else "判断は日本時間 9 時"))
        return state
    state["decided"] = str(last_t)
    vec = feat[E.FEATURES].values[-1]
    row = feat[["sma24", "rsi"]].iloc[-1].to_dict()
    prob, _ = brain.predict(vec, row)
    side = E.decide(prob)
    top = sorted(zip(brain.names, brain.weights), key=lambda x: -x[1])[0]
    log("AI の予想: 24 時間後に上がる確率 {:.1%}（いちばん信用: {} {:.0%}）".format(prob, *top))
    if side == 0:
        log("自信が足りないので見送り")
        write_log(pair, [now_utc().isoformat(), "skip", 0, 0, price, "", "", "", round(equity),
                         "p={:.3f}".format(prob)])
        return state

    units, stop_dist = E.position_size(equity, price, atr)
    units = int(min(units, MAX_UNITS))
    stop = price - side * stop_dist
    take = price + side * E.CFG["take_atr"] * atr
    opened = broker.open(side, units, price, stop, take, spread)
    state["position"] = {"id": opened["id"], "side": side, "units": units, "entry": opened["entry"],
                         "stop": stop, "take": take, "checked": str(last_t),
                         "exit_time": str(last_t + pd.Timedelta(hours=E.CFG["horizon"]))}
    save(state)  # 約定したらすぐ保存（ここで止まっても次回ポジションを忘れない）
    log("{} {:,}通貨 @ {:.3f}（損切り {:.3f} / 利確 {:.3f}）".format(
        "買い" if side > 0 else "売り", units, opened["entry"], stop, take))
    write_log(pair, [now_utc().isoformat(), "open", side, units, opened["entry"], round(stop, 5),
                     round(take, 5), "", round(equity), "p={:.3f}".format(prob)])
    return state


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--pair", default="USDJPY")
    ap.add_argument("--oanda", action="store_true", help="OANDA デモ口座に注文を出す")
    ap.add_argument("--loop", action="store_true", help="毎時間動かし続ける")
    args = ap.parse_args()
    if not args.pair.endswith("JPY"):
        raise SystemExit("今は円の通貨ペア（USDJPY など）だけ対応しています（口座が円建てのため）")

    state_path = os.path.join(E.HERE, "state_{}_{}.json".format(
        "oanda" if args.oanda else "paper", args.pair))
    state = json.load(open(state_path, encoding="utf-8")) if os.path.exists(state_path) else {}
    broker = (OandaPracticeBroker if args.oanda else PaperBroker)(args.pair, state)
    log("開始: {} / {} モード".format(args.pair, broker.name))

    def save(st):
        with open(state_path, "w", encoding="utf-8") as fh:
            json.dump(st, fh, ensure_ascii=False, indent=1)

    while True:
        try:
            state = cycle(args.pair, broker, state, save)
        except Exception as e:
            log("⚠️ エラー: {}: {}（次の時間にやり直します）".format(type(e).__name__, e))
        broker.state = state
        save(state)
        if not args.loop:
            break
        nxt = (now_utc() + dt.timedelta(hours=1)).replace(minute=2, second=0, microsecond=0)
        time.sleep(max(60, (nxt - now_utc()).total_seconds()))


if __name__ == "__main__":
    main()
