"""拡張機能: 単位の換算
「5マイルは何キロ？」「1インチは何センチ」「華氏100度は何度」「1ポンドは何キロ」"""
import re

NAME = "単位の換算"
HELP = ["5マイルは何キロ？", "1インチは何センチ？", "華氏100度は何度？"]

# 長さはメートル、重さはグラム、量はリットルにそろえる
UNITS = {
    "キロメートル": ("len", 1000), "キロ": ("len", 1000), "km": ("len", 1000), "メートル": ("len", 1),
    "センチ": ("len", 0.01), "センチメートル": ("len", 0.01), "ミリ": ("len", 0.001), "マイル": ("len", 1609.344),
    "ヤード": ("len", 0.9144), "フィート": ("len", 0.3048), "インチ": ("len", 0.0254),
    "キログラム": ("kg", 1000), "グラム": ("kg", 1), "ポンド": ("kg", 453.59237), "オンス": ("kg", 28.349523), "トン": ("kg", 1e6),
    "リットル": ("vol", 1), "ミリリットル": ("vol", 0.001), "ガロン": ("vol", 3.785411), "カップ": ("vol", 0.2),
}


def fmt(v):
    return f"{v:,.0f}" if abs(v) >= 1000 else f"{v:,.2f}".rstrip("0").rstrip(".")


def handle(text, ctx):
    m = re.search(r"(華氏|カ氏)(-?\d+(?:\.\d+)?)度?(は|って)?(摂氏|せっし)?(何度|なんど)", text)
    if m:
        f = float(m.group(2))
        return f"華氏{fmt(f)}度は、摂氏{fmt((f - 32) * 5 / 9)}度です。"
    m = re.search(r"(摂氏)?(-?\d+(?:\.\d+)?)度(は|って)(華氏|カ氏)(で)?(何度|なんど)", text)
    if m:
        c = float(m.group(2))
        return f"摂氏{fmt(c)}度は、華氏{fmt(c * 9 / 5 + 32)}度です。"
    names = "|".join(sorted(UNITS, key=len, reverse=True))
    m = re.fullmatch(rf"(\d+(?:\.\d+)?)({names})(は|って)?(何|なん)({names})(くらい|ぐらい)?(ですか|になる)?", text)
    if not m:
        return None
    (k1, a), (k2, b) = UNITS[m.group(2)], UNITS[m.group(5)]
    if k1 != k2:
        # 「キロ」は重さのこともある
        if m.group(2) == "キロ" and k2 == "kg":
            a = 1000
        elif m.group(5) == "キロ" and k1 == "kg":
            b = 1000
        else:
            return None
    v = float(m.group(1)) * a / b
    return f"{fmt(float(m.group(1)))}{m.group(2)}は、{fmt(v)}{m.group(5)}です。"
