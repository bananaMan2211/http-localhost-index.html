"""拡張機能: 世界の時計
「ニューヨークは今何時？」「ロンドンの時間」「ハワイは何時」"""
import datetime
import re

NAME = "世界の時計"
HELP = ["ニューヨークは今何時？", "ロンドンの時間は？", "ハワイは何時？"]

CITIES = {
    "ニューヨーク": "America/New_York", "ワシントン": "America/New_York", "ボストン": "America/New_York",
    "ロサンゼルス": "America/Los_Angeles", "ロス": "America/Los_Angeles", "サンフランシスコ": "America/Los_Angeles",
    "シアトル": "America/Los_Angeles", "ラスベガス": "America/Los_Angeles", "シカゴ": "America/Chicago",
    "トロント": "America/Toronto", "バンクーバー": "America/Vancouver", "メキシコ": "America/Mexico_City",
    "ハワイ": "Pacific/Honolulu", "ホノルル": "Pacific/Honolulu", "グアム": "Pacific/Guam",
    "サンパウロ": "America/Sao_Paulo", "ブラジル": "America/Sao_Paulo",
    "ロンドン": "Europe/London", "イギリス": "Europe/London", "パリ": "Europe/Paris", "フランス": "Europe/Paris",
    "ベルリン": "Europe/Berlin", "ドイツ": "Europe/Berlin", "ローマ": "Europe/Rome", "イタリア": "Europe/Rome",
    "マドリード": "Europe/Madrid", "スペイン": "Europe/Madrid", "モスクワ": "Europe/Moscow",
    "ドバイ": "Asia/Dubai", "インド": "Asia/Kolkata", "ムンバイ": "Asia/Kolkata",
    "バンコク": "Asia/Bangkok", "タイ": "Asia/Bangkok", "シンガポール": "Asia/Singapore",
    "北京": "Asia/Shanghai", "上海": "Asia/Shanghai", "中国": "Asia/Shanghai", "香港": "Asia/Hong_Kong",
    "台湾": "Asia/Taipei", "台北": "Asia/Taipei", "ソウル": "Asia/Seoul", "韓国": "Asia/Seoul",
    "シドニー": "Australia/Sydney", "オーストラリア": "Australia/Sydney", "ニュージーランド": "Pacific/Auckland",
    "アメリカ": "America/New_York", "日本": "Asia/Tokyo",
}


def handle(text, ctx):
    if not re.search(r"何時|なんじ|時間|時刻", text) or re.search(r"まで|かかる|後に|タイマー", text):
        return None
    city = next((c for c in sorted(CITIES, key=len, reverse=True) if c in text), None)
    if not city or city == "日本":
        return None
    try:
        from zoneinfo import ZoneInfo
        now = datetime.datetime.now(ZoneInfo(CITIES[city]))
        here = datetime.datetime.now(ZoneInfo("Asia/Tokyo"))
    except Exception:
        return None
    ampm = "午前" if now.hour < 12 else "午後"
    h12 = now.hour % 12 or 12
    diff = (now.utcoffset() - here.utcoffset()).total_seconds() / 3600
    diff_txt = "日本と同じ時間です" if diff == 0 else (f"日本より{abs(diff):g}時間{'遅れて' if diff < 0 else '進んで'}います")
    day = ""
    if now.date() != here.date():
        day = "前の日の" if now.date() < here.date() else "次の日の"
    return f"{city}は今、{day}{ampm}{h12}時{now.minute}分です。{diff_txt}。"
