"""拡張機能: 記念日と誕生日を覚える (ジャービスを更新しても消えない)
「5月21日は母の誕生日って覚えて」「私の誕生日は8月3日って覚えて」「記念日は？」「母の誕生日まであと何日？」"""
import datetime
import re

NAME = "記念日"
HELP = ["5月21日は母の誕生日って覚えて", "記念日は？ / 次の記念日は？", "母の誕生日まであと何日？", "母の誕生日を記念日から消して"]
FIRST = True             # 「〜って覚えて」が、ふつうのメモと取りちがえられないように

SAVE = r"(って|と|だって|だと)?(覚えて|覚えといて|覚えておいて|登録して|登録|記録して)"
ME = r"^(私|わたし|僕|ぼく|俺|おれ|自分)の"


def norm(name):
    return re.sub(ME, "あなたの", name)


def until(item, today):
    d = datetime.date(today.year, item["m"], item["d"])
    if d < today:
        d = datetime.date(today.year + 1, item["m"], item["d"])
    return (d - today).days, d


def find(items, word):
    word = norm(word)
    if word in ("誕生日", "あなたの誕生日"):    # ただの「誕生日」は、あなた自身の誕生日
        mine = [x for x in items if x["name"] == "あなたの誕生日"]
        return mine[0] if mine else None
    hits = [x for x in items if x["name"] == word or word in x["name"] or x["name"] in word]
    if not hits and "誕生日" in word:
        hits = [x for x in items if x["name"] == "あなたの誕生日"]
    return hits[0] if hits else None


def handle(text, ctx):
    items = ctx.load("kinenbi", [])
    today = ctx.now().date()
    m = re.fullmatch(rf"(\d{{1,2}})月(\d{{1,2}})日(は|が)(.+?){SAVE}", text) or \
        re.fullmatch(rf"(?P<n>.+?)(は|が)(\d{{1,2}})月(\d{{1,2}})日{SAVE}", text)
    if m:
        if m.re.pattern.startswith("(?P<n>"):
            name, mo, da = m.group("n"), int(m.group(3)), int(m.group(4))
        else:
            mo, da, name = int(m.group(1)), int(m.group(2)), m.group(4)
        try:
            datetime.date(2024, mo, da)
        except ValueError:
            return "その日はカレンダーにありません。"
        name = norm(name)
        items = [x for x in items if x["name"] != name] + [{"name": name, "m": mo, "d": da}]
        ctx.save("kinenbi", items)
        n, _ = until(items[-1], today)
        return f"{mo}月{da}日は{name}、と覚えました。あと{n}日です。" if n else f"{mo}月{da}日は{name}、と覚えました。今日です！"
    if re.fullmatch(r"(次の|今度の|登録した)?(記念日|誕生日)(は|を)?(いつ|教えて|一覧|ある|何がある)?", text) and items:
        soon = sorted(items, key=lambda x: until(x, today)[0])[:4]
        parts = [f"{x['name']}が{x['m']}月{x['d']}日で、あと{until(x, today)[0]}日" for x in soon]
        return "近い順に、" + "。".join(parts) + "です。"
    if re.fullmatch(r"(記念日|誕生日)(は|を)?(いつ|教えて|一覧|ある)?", text):
        return "記念日はまだありません。「5月21日は母の誕生日って覚えて」のように言うと覚えます。"
    m = re.fullmatch(r"(.+?)(まで|までは)(あと|残り)?(何日|なんにち)(ある)?", text)
    if m:
        hit = find(items, m.group(1))
        if hit:
            n, d = until(hit, today)
            return f"今日は{hit['name']}です！" if n == 0 else f"{hit['name']}まで、あと{n}日です。"
        if "誕生日" in m.group(1) and not re.search(r"クリスマス|キリスト|天皇", m.group(1)):
            return "その誕生日はまだ覚えていません。「8月3日は私の誕生日って覚えて」のように言ってください。"
        return None
    m = re.fullmatch(r"(.+?)(を)?(記念日)?(から)?(消して|削除して|忘れて)", text)
    if m and items:
        hit = find(items, m.group(1))
        if hit and (m.group(3) or hit["name"] == norm(m.group(1))):
            ctx.save("kinenbi", [x for x in items if x is not hit])
            return f"{hit['name']}を消しました。"
    if re.fullmatch(r"今日(は|って)?(何の日|なんの日|何かある|記念日)", text):
        today_items = [x["name"] for x in items if (x["m"], x["d"]) == (today.month, today.day)]
        if today_items:
            return f"今日は{'と'.join(today_items)}です！"
    return None
