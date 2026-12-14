"""拡張機能: 体重の記録 (ジャービスを更新しても消えない)
「体重65.2キロ」「今日の体重は64キロって記録して」「体重の記録は？」"""
import datetime
import re

NAME = "体重の記録"
HELP = ["体重65.2キロ (記録する)", "体重の記録は？", "体重どれくらい減った？"]


def fmt(v):
    return f"{v:.1f}".rstrip("0").rstrip(".")


def handle(text, ctx):
    log = ctx.load("taiju", [])
    today = ctx.now().date()
    m = re.fullmatch(r"(今日の|今朝の)?体重(は|が)?(\d{2,3}(?:\.\d)?)(キロ|kg|キログラム)?(だった|でした|です)?"
                     r"(って|と|を)?(記録|記録して|メモ|メモして|つけて|入れて)?", text, re.I)
    if m:
        kg = float(m.group(3))
        if not 20 <= kg <= 300:
            return None
        log = [x for x in log if x["date"] != today.isoformat()] + [{"date": today.isoformat(), "kg": kg}]
        log.sort(key=lambda x: x["date"])
        ctx.save("taiju", log)
        out = f"体重{fmt(kg)}キロを記録しました。"
        before = [x for x in log if x["date"] < today.isoformat()]
        if before:
            d = kg - before[-1]["kg"]
            out += "前の記録と同じです。" if abs(d) < 0.05 else f"前の記録より{fmt(abs(d))}キロ{'増えて' if d > 0 else '減って'}います。"
        return out
    if re.search(r"体重", text) and re.search(r"記録|変化|減った|増えた|どう|推移|グラフ|先週|先月", text):
        if not log:
            return "体重の記録はまだありません。「体重65キロ」のように言うと記録します。"
        last = log[-1]
        out = f"最新の体重は{fmt(last['kg'])}キロです。"
        week_ago = (today - datetime.timedelta(days=7)).isoformat()
        older = [x for x in log if x["date"] <= week_ago]
        base = older[-1] if older else log[0]
        if base is not last:
            d = last["kg"] - base["kg"]
            days = (datetime.date.fromisoformat(last["date"]) - datetime.date.fromisoformat(base["date"])).days
            out += f"{days}日前とくらべて{fmt(abs(d))}キロ{'増えて' if d > 0 else '減って'}います。" if abs(d) >= 0.05 \
                else f"{days}日前と同じです。"
        out += f"記録は全部で{len(log)}日分です。"
        return out
    return None
