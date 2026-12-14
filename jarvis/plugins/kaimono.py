"""拡張機能: 買い物リスト (ジャービスを更新しても消えない)
「牛乳を買い物リストに追加」「買い物リストは？」「牛乳買った」「買い物リストをコピー」"""
import re

NAME = "買い物リスト"
HELP = ["牛乳と卵を買い物リストに追加", "買い物リストは？", "牛乳買った", "買い物リストをコピー", "買い物リストを全部消して"]

LIST = r"(買い物リスト|買い物メモ|買い物|かいものリスト|買うもの(リスト)?)"
ADD = r"(追加|入れて|入れといて|入れておいて|足して|書いて|メモ|登録)(して)?"


def split(words):
    return [w for w in re.split(r"と|、|,|や|あと", words) if w and len(w) <= 20]


def handle(text, ctx):
    items = ctx.load("kaimono", [])
    first = re.fullmatch(rf"{LIST}に(.+?)(を|も)?{ADD}", text)          # 「買い物リストに牛乳を追加」
    last = re.fullmatch(rf"(.+?)(を|も)?{LIST}(に)?{ADD}", text)          # 「牛乳を買い物リストに追加」
    words = first.group(3) if first else (last.group(1) if last else None)
    if words:
        new = [w for w in split(words) if w not in items]
        if not new:
            return "それはもうリストに入っています。"
        ctx.save("kaimono", items + new)
        return f"{'と'.join(new)}を買い物リストに入れました。全部で{len(items) + len(new)}個です。"
    if re.fullmatch(rf"{LIST}(を)?(全部)?(消して|クリア|空にして|リセット|削除)", text):
        ctx.save("kaimono", [])
        return "買い物リストを空にしました。"
    if re.fullmatch(rf"{LIST}(を)?(コピー|コピーして)", text):
        if not items:
            return "買い物リストは空です。"
        return "買い物リストをコピーしました。メモやメッセージに貼り付けられます。" \
            if ctx.copy("\n".join("・" + x for x in items)) else "コピーできませんでした。"
    if re.fullmatch(rf"{LIST}(は|を)?(見せて|読んで|教えて|何|ある|確認)?|何(を)?買うんだっけ|買うもの(は|ある|何だっけ)", text):
        if not items:
            return "買い物リストは空です。"
        return f"買い物リストは、{'、'.join(items)}の{len(items)}個です。"
    m = re.fullmatch(r"(.+?)(を|は|も)?(買った|買いました|買えた|買ってきた|買ってきました)", text) or \
        re.fullmatch(rf"(.+?)(を)?{LIST}から(消して|削除して|外して)", text)
    if m and items:
        gone = [x for x in items if x in split(m.group(1)) or any(x in w or w in x for w in split(m.group(1)))]
        if not gone:
            return None
        left = [x for x in items if x not in gone]
        ctx.save("kaimono", left)
        rest = f"残りは{'、'.join(left)}です。" if left else "これで全部買えました。"
        return f"{'と'.join(gone)}をリストから消しました。{rest}"
    return None
