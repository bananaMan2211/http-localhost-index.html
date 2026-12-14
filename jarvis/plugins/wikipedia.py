"""拡張機能: ウィキペディアで調べる
「富士山をウィキペディアで調べて」「ウィキで量子コンピューター」"""
import json
import re
import urllib.parse

NAME = "ウィキペディア"
HELP = ["富士山をウィキペディアで調べて", "ウィキで量子コンピューター"]


def summary(ctx, title):
    url = "https://ja.wikipedia.org/api/rest_v1/page/summary/" + urllib.parse.quote(title.replace(" ", "_"))
    return ctx.fetch_json(url, timeout=5)


def search(ctx, word):
    url = ("https://ja.wikipedia.org/w/api.php?action=opensearch&limit=1&format=json&search="
           + urllib.parse.quote(word))
    res = ctx.fetch_json(url, timeout=5)
    return res[1][0] if len(res) > 1 and res[1] else None


def handle(text, ctx):
    m = re.fullmatch(r"(.+?)(を|って|について|のこと)?(ウィキペディア|ウィキ|wikipedia|wiki)(で)?(調べて|検索して|検索|教えて|見て)?", text, re.I) \
        or re.fullmatch(r"()(?:ウィキペディア|ウィキ|wikipedia|wiki)で(.+?)(を|について)?(調べて|検索して|検索|教えて)?", text, re.I)
    if not m:
        return None
    word = (m.group(1) or m.group(2)).strip("、, ")
    if not word:
        return None
    try:
        try:
            data = summary(ctx, word)
        except Exception:
            title = search(ctx, word)
            if not title:
                return f"ウィキペディアに「{word}」は見つかりませんでした。"
            data = summary(ctx, title)
    except Exception:
        return None          # つながらないときは、Claude が自分で調べて答える
    if data.get("type") == "disambiguation":
        return f"「{word}」にはいくつか意味があります。もう少しくわしく言ってください。"
    extract = re.sub(r"[（(][^（）()]*[）)]", "", data.get("extract", "")).strip()
    extract = re.sub(r"\s+(?=[はがのをにで、。])", "", extract)
    extract = re.sub(r"(?<=[一-龯ぁ-んァ-ヶ])\s+(?=[一-龯ぁ-んァ-ヶ])", "", extract)
    sentences = [s for s in re.split(r"(?<=。)", extract) if s.strip()]
    if not sentences:
        return f"ウィキペディアに「{word}」は見つかりませんでした。"
    return "ウィキペディアによると、" + "".join(sentences[:2])
