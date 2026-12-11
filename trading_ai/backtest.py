# -*- coding: utf-8 -*-
"""
自律学習トレードAI v2  過去データでのデモ

ズルをしないための決まり
- 調整用（dev）: ドル円・ユーロ円。ここの結果を見て設定を考えてよい
- 判定用（final）: ユーロドル・ポンドドル・豪ドル米ドル。設定を固めた後に 1 回だけ見る
  1 回見たら final_lock.json に記録し、設定を変えてもう一度見ることは「ズル」と表示する

使い方
    python3 backtest.py dev      # 調整用の通貨で試す
    python3 backtest.py final    # 判定（1 回だけ）
    python3 backtest.py brain USDJPY   # デモ口座用に、全期間で学習した脳を作る
"""

import hashlib
import json
import os
import pickle
import sys
import warnings

import numpy as np

import engine as E

warnings.filterwarnings("ignore")

DEV = ["USDJPY", "EURJPY"]
FINAL = ["EURUSD", "GBPUSD", "AUDUSD"]
LOCK = os.path.join(E.HERE, "final_lock.json")
START_YEN = 1_000_000


def cfg_hash():
    return hashlib.sha1(json.dumps(E.CFG, sort_keys=True).encode()).hexdigest()[:10]


def run_pair(pair):
    feat = E.make_features(E.load_history(pair))
    spread = E.SPREAD[pair]
    signals, _, brain = E.run_brain(feat)
    res = E.execute(feat, signals, spread)
    start = E.CFG["warmup"]
    s = E.summarize(res, start)
    rand = E.random_returns(feat, signals, spread)
    beat = float((res["equity"] - 1 > rand).mean())
    close = feat["Close"].values
    hold = close[-1] / close[start] - 1
    return feat, s, rand, beat, hold, brain


def show(pair, feat, s, rand, beat, hold, brain):
    d = feat.index
    w = E.CFG["warmup"]
    print("\n" + "=" * 58)
    print("{}  {} 〜 {}（最初の {} 本は学習のみ）".format(pair, d[w].date(), d[-1].date(), w))
    print("=" * 58)
    print("  損益        {:+.1%}（100万円なら {:+,.0f}円）".format(s["return"], s["return"] * START_YEN))
    print("  取引回数    {}回 / 勝率 {:.1%}".format(s["trades"], s["win_rate"]))
    print("  平均の勝ち  {:+.2%} / 平均の負け {:+.2%}（資金に対して）".format(s["avg_win"], s["avg_loss"]))
    print("  利益÷損失   {:.2f}".format(s["profit_factor"]))
    print("  最大の落ち込み {:.1%}".format(s["max_drawdown"]))
    print("  決済の理由  " + " / ".join("{} {}回".format(k, v) for k, v in s["reasons"].items()))
    print("  比較: ただ持っていた {:+.1%}（値動きそのもの）/ 適当売買の平均 {:+.1%}".format(
        hold, rand.mean()))
    print("  適当売買 200 回のうち AI が勝った割合 {:.0%}".format(beat))
    top = sorted(zip(brain.names, brain.weights), key=lambda x: -x[1])[:3]
    print("  信用されているエージェント: " + " / ".join("{} {:.0%}".format(n, w) for n, w in top))
    checks = E.gate_checks(s, beat)
    for label, ok in checks:
        print("    {} {}".format("✅" if ok else "❌", label))
    return all(ok for _, ok in checks)


def cmd_dev():
    print("【調整用】ここは何度見てもよい")
    for pair in DEV:
        show(pair, *run_pair(pair))


def cmd_final():
    h = cfg_hash()
    if os.path.exists(LOCK):
        prev = json.load(open(LOCK, encoding="utf-8"))
        if prev["cfg"] != h:
            print("⚠️ 判定用データは設定 {} ですでに一度見ています。".format(prev["cfg"]))
            print("   設定を変えてもう一度見るのは、テストの答えを見てから問題を解くのと同じです。")
            print("   この結果は合格判定に使えません（参考表示）。\n")
        else:
            print("（同じ設定での再表示です。前回と同じ結果になります）\n")
    print("【判定用】設定 {} で一度だけ見る".format(h))
    results = {}
    all_pass = True
    for pair in FINAL:
        out = run_pair(pair)
        ok = show(pair, *out)
        all_pass &= ok
        s = out[1]
        results[pair] = {"return": s["return"], "pf": s["profit_factor"],
                         "dd": s["max_drawdown"], "trades": s["trades"], "pass": ok}
    if not os.path.exists(LOCK):
        json.dump({"cfg": h, "cfg_values": E.CFG, "results": results},
                  open(LOCK, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print("\n" + "=" * 58)
    if all_pass:
        print("👉 合格（3 通貨すべて）。次はデモ口座でリアルタイムに数か月。本物のお金はその後。")
    else:
        print("👉 不合格。本物のお金はかけないでください。")


def cmd_brain(pair):
    feat = E.make_features(E.load_history(pair, refresh=True))
    _, _, brain = E.run_brain(feat)
    os.makedirs(os.path.join(E.HERE, "brains"), exist_ok=True)
    path = os.path.join(E.HERE, "brains", pair + ".pkl")
    with open(path, "wb") as fh:
        pickle.dump({"pair": pair, "cfg": cfg_hash(), "brain": brain,
                     "trained_until": str(feat.index[-1]),
                     "learned_until": str(feat.index[-1 - E.CFG["horizon"]])}, fh)
    print("{} の脳を保存しました（{} まで学習）: {}".format(pair, feat.index[-1], path))


if __name__ == "__main__":
    what = sys.argv[1] if len(sys.argv) > 1 else "dev"
    if what == "dev":
        cmd_dev()
    elif what == "final":
        cmd_final()
    elif what == "brain":
        cmd_brain(sys.argv[2] if len(sys.argv) > 2 else "USDJPY")
    else:
        print(__doc__)
