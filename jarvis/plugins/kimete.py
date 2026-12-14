"""拡張機能: 決めてもらう
「1から100で数字を選んで」「ラーメンかカレーか決めて」「AとBとCから選んで」「くじ引き」"""
import random
import re

NAME = "決めて"
HELP = ["ラーメンかカレーか決めて", "1から100で数字選んで", "赤と青と黄色から選んで"]


def handle(text, ctx):
    m = re.search(r"(\d+)から(\d+)(まで)?(の|で)?(数字|数)?(を)?(選んで|決めて|言って|出して)", text)
    if m:
        a, b = sorted((int(m.group(1)), int(m.group(2))))
        return f"{random.randint(a, b)}です。"
    if not re.search(r"(決めて|選んで|えらんで|どれにする|どっちにする|ランダム)$", text):
        return None
    body = re.sub(r"(の中)?(から|で)?(どれか|どっちか|ひとつ|一つ)?(を)?(決めて|選んで|えらんで|どれにする|どっちにする|ランダムで?)$", "", text)
    body = re.sub(r"(か|と)$", "", body)
    items = [x for x in re.split(r"か|と|、|,|それとも|or", body) if x]
    if len(items) < 2 or len(items) > 10 or any(len(x) > 20 for x in items):
        return None
    pick = random.choice(items)
    return random.choice([f"{pick}にしましょう！", f"今日は{pick}の気分です。", f"{pick}がいいと思います。"])
