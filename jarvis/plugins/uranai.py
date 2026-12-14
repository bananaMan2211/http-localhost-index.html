"""拡張機能: おみくじと占い
「おみくじ引いて」「今日の運勢は？」「ラッキーカラーは？」"""
import datetime
import random
import re

NAME = "おみくじ"
HELP = ["おみくじ引いて", "今日の運勢は？", "ラッキーカラーは？", "ラッキーアイテムは？"]

KUJI = [("大吉", 2), ("中吉", 4), ("小吉", 5), ("吉", 6), ("末吉", 4), ("凶", 1)]
COMMENT = {"大吉": "最高の一日になりそうです！", "中吉": "いいことがありそうです。", "小吉": "小さな幸せが見つかりそうです。",
           "吉": "おだやかな一日になりそうです。", "末吉": "あとからだんだん良くなります。", "凶": "今日は無理をせず、のんびりいきましょう。"}
COLORS = ["赤", "青", "黄色", "緑", "白", "黒", "ピンク", "オレンジ", "紫", "水色", "金色", "銀色"]
ITEMS = ["ハンカチ", "コーヒー", "イヤホン", "スニーカー", "チョコレート", "ノート", "腕時計", "傘", "お気に入りの曲",
         "温かいお茶", "リュック", "ペン"]


def today_random(ctx, salt):
    """同じ日なら同じ答え (何度聞いても運勢が変わらないように)"""
    d = ctx.now().date()
    return random.Random(f"{d.isoformat()}-{salt}")


def handle(text, ctx):
    if re.search(r"おみくじ|御神籤|みくじ", text):
        r = random.Random()
        kuji = r.choices([k for k, _ in KUJI], weights=[w for _, w in KUJI])[0]
        return f"おみくじの結果は、{kuji}です！{COMMENT[kuji]}"
    if re.search(r"(今日の)?運勢|占って|うらなって", text):
        r = today_random(ctx, "luck")
        kuji = r.choices([k for k, _ in KUJI], weights=[w for _, w in KUJI])[0]
        return (f"今日の運勢は{kuji}。{COMMENT[kuji]}ラッキーカラーは{r.choice(COLORS)}、"
                f"ラッキーアイテムは{r.choice(ITEMS)}です。")
    if re.search(r"ラッキーカラー", text):
        return f"今日のラッキーカラーは{today_random(ctx, 'luck2').choice(COLORS)}です。"
    if re.search(r"ラッキーアイテム", text):
        return f"今日のラッキーアイテムは{today_random(ctx, 'luck3').choice(ITEMS)}です。"
    return None
