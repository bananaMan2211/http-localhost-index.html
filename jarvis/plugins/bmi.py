"""拡張機能: BMI と標準体重
「身長170センチ体重65キロのBMIは？」「身長160の標準体重は？」"""
import re

NAME = "BMI"
HELP = ["身長170体重65のBMIは？", "身長160の標準体重は？"]


def judge(b):
    for limit, name in ((18.5, "低体重"), (25, "ふつう体重"), (30, "肥満 (1度)"), (35, "肥満 (2度)"),
                        (40, "肥満 (3度)"), (999, "肥満 (4度)")):
        if b < limit:
            return name


def handle(text, ctx):
    if not re.search(r"BMI|ビーエムアイ|標準体重|適正体重", text, re.I):
        return None
    h = re.search(r"身長(は)?(\d+(?:\.\d+)?)", text)
    w = re.search(r"体重(は)?(\d+(?:\.\d+)?)", text)
    if not h:
        return "身長も教えてください。例えば、身長170体重65のBMIは、のように言います。"
    height = float(h.group(2))
    height = height / 100 if height > 3 else height
    std = 22 * height * height
    if re.search(r"標準体重|適正体重", text) and not w:
        return f"身長{height * 100:.0f}センチの標準体重は、{std:.1f}キロです。"
    if not w:
        return "体重も教えてください。"
    b = float(w.group(2)) / (height * height)
    return f"BMIは{b:.1f}で、{judge(b)}です。標準体重は{std:.1f}キロです。"
