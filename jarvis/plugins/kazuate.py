"""拡張機能: 数当てゲーム
「数当てゲームしよう」と言うと、1から100の数を考えるので当てる。「降参」で答えを聞く"""
import random
import re
import time

NAME = "数当てゲーム"
HELP = ["数当てゲームしよう", "50 (数を言う)", "降参"]
FIRST = False            # ゲーム中だけ True

_g = {"n": None, "tries": 0, "until": 0}


def stop(msg):
    global FIRST
    _g["n"] = None
    FIRST = False
    return msg


def handle(text, ctx):
    global FIRST
    if re.search(r"数当て|数字当て|かずあて|数あて", text):
        _g.update(n=random.randint(1, 100), tries=0, until=time.time() + 300)
        FIRST = True
        return "1から100までの数をひとつ考えました。当ててみてください。"
    if _g["n"] is None:
        return None
    if time.time() > _g["until"]:
        stop("")
        return None
    if re.search(r"降参|こうさん|ギブアップ|わからない|やめる|やめた|おしまい", text):
        return stop(f"答えは{_g['n']}でした。また遊びましょう。")
    m = re.fullmatch(r"(\d{1,3})(番)?(かな|です|だ|!|！)?", text)
    if not m:
        if len(text) > 8:                                  # ゲームと関係のない話
            stop("")
        return None
    guess = int(m.group(1))
    _g["tries"] += 1
    _g["until"] = time.time() + 300
    if guess == _g["n"]:
        return stop(f"正解です！{_g['tries']}回で当たりました。" + (" すごい！" if _g["tries"] <= 6 else ""))
    hint = "もっと大きいです。" if guess < _g["n"] else "もっと小さいです。"
    close = " かなり近いです。" if abs(guess - _g["n"]) <= 3 else ""
    return hint + close
