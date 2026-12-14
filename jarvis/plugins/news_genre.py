"""拡張機能: ジャンル別と、キーワードのニュース (Google ニュース)
「スポーツのニュース」「ITのニュース」「大谷のニュース」「経済ニュースを5つ」"""
import re
import time
import urllib.parse
import xml.etree.ElementTree as ET

NAME = "ジャンル別ニュース"
HELP = ["スポーツのニュース", "IT のニュース / 経済ニュース", "大谷のニュース", "芸能ニュースを5つ"]
FIRST = True

TOPICS = {"スポーツ": "SPORTS", "芸能": "ENTERTAINMENT", "エンタメ": "ENTERTAINMENT", "経済": "BUSINESS",
          "ビジネス": "BUSINESS", "IT": "TECHNOLOGY", "テクノロジー": "TECHNOLOGY", "テック": "TECHNOLOGY",
          "科学": "SCIENCE", "サイエンス": "SCIENCE", "健康": "HEALTH", "国際": "WORLD", "海外": "WORLD",
          "世界": "WORLD", "国内": "NATION"}
SKIP = r"今日|きょう|最近|最新|主な|おもな|今朝|昨日|朝|今|日本|トップ|大きな|新しい|何か|なにか|ニュース"
_cache = {}


def titles(ctx, url):
    hit = _cache.get(url)
    if hit and time.time() - hit[0] < 600:
        return hit[1]
    root = ET.fromstring(ctx.fetch(url, timeout=5))
    out = []
    for item in root.iter("item"):
        t = re.sub(r"\s+-\s+[^-]+$", "", item.findtext("title") or "").strip()
        if t and t not in out:
            out.append(t)
    _cache[url] = (time.time(), out)
    return out


def handle(text, ctx):
    m = re.fullmatch(r"(.+?)(の|に関する|についての|関連の)?(最新)?ニュース(を|は)?(\d+)?(つ|個|件)?"
                     r"(教えて|読んで|ある|聞かせて|ちょうだい|見せて)?", text, re.I)
    if not m:
        return None
    what = m.group(1)
    n = max(1, min(5, int(m.group(5)))) if m.group(5) else 3
    key = next((k for k in TOPICS if k.lower() == what.lower()), None)
    q = "hl=ja&gl=JP&ceid=JP:ja"
    if key:
        url = f"https://news.google.com/rss/headlines/section/topic/{TOPICS[key]}?{q}"
        label = f"{key}のニュース"
    elif re.fullmatch(SKIP, what) or len(what) > 20:
        return None
    else:
        url = f"https://news.google.com/rss/search?q={urllib.parse.quote(what)}&{q}"
        label = f"{what}のニュース"
    try:
        found = titles(ctx, url)[:n]
    except Exception:
        try:                                   # ジャンルの一覧が取れないときは、言葉で探す
            found = titles(ctx, f"https://news.google.com/rss/search?q={urllib.parse.quote(what)}&{q}")[:n]
        except Exception:
            return "ニュースを取れませんでした。"
    if not found:
        return f"{label}は見つかりませんでした。"
    return f"{label}です。" + "".join(f"{t}。" for t in found)
