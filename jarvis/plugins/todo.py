"""拡張機能: やることリスト (ジャービスを更新しても消えない)
「レポートをやることに追加」「やることは？」「レポート終わった」"""
import random
import re

NAME = "やることリスト"
HELP = ["レポートをやることに追加", "やることは？", "レポート終わった", "やることを全部消して"]

LIST = r"(やること|やることリスト|todo|ToDo|TODO|タスク|to-do)"


def handle(text, ctx):
    items = ctx.load("todo", [])
    m = re.fullmatch(rf"(?P<x>.+?)(を|って|と)?{LIST}(に)?(追加|入れて|入れといて|登録|書いて|足して)(して)?", text, re.I) or \
        re.fullmatch(rf"{LIST}に(?P<x>.+?)(を|って|と)?(追加|入れて|入れといて|登録|書いて|足して)(して)?", text, re.I)
    if m:
        new = m.group("x").strip("、, ")
        if new in items:
            return "それはもうやることに入っています。"
        ctx.save("todo", items + [new])
        return f"「{new}」をやることに入れました。全部で{len(items) + 1}個です。"
    if re.fullmatch(rf"{LIST}(を)?(全部)?(消して|クリア|空にして|リセット|削除)", text, re.I):
        ctx.save("todo", [])
        return "やることリストを空にしました。"
    if re.fullmatch(rf"(今日の)?{LIST}(は|を)?(見せて|読んで|教えて|何|ある|確認|一覧)?|何をやるんだっけ|何やるんだっけ", text, re.I):
        if not items:
            return "やることは何もありません。"
        return f"やることは、{'、'.join(items)}の{len(items)}個です。"
    m = re.fullmatch(r"(.+?)(が|を|は|も)?(終わった|終わりました|完了|完了した|済んだ|やった|できた|できました|片付いた)", text) or \
        re.fullmatch(rf"(.+?)(を)?{LIST}から(消して|削除して|外して)", text, re.I)
    if m and items:
        word = m.group(1)
        hit = next((x for x in items if x == word or word in x or x in word), None)
        if not hit:
            return None
        left = [x for x in items if x != hit]
        ctx.save("todo", left)
        praise = random.choice(["おつかれさまです！", "すばらしいです！", "よくがんばりました！"])
        rest = f"残りは{len(left)}個です。" if left else "やることは全部おわりました。"
        return f"「{hit}」を消しました。{praise}{rest}"
    return None
