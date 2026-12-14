"""拡張機能: 株価とビットコイン
「日経平均は？」「トヨタの株価」「アップルの株価は？」「ビットコインいくら？」"""
import re
import time
import urllib.parse

NAME = "株価"
HELP = ["日経平均は？ / ダウは？", "トヨタの株価は？", "アップルの株価は？", "ビットコインいくら？"]
FIRST = True             # 「ビットコイン」が、コイン投げと取りちがえられないように

SYMBOLS = {
    "日経平均": ("^N225", "円"), "日経": ("^N225", "円"), "TOPIX": ("^TOPX", ""), "トピックス": ("^TOPX", ""),
    "ダウ": ("^DJI", "ドル"), "ニューヨークダウ": ("^DJI", "ドル"), "ナスダック": ("^IXIC", ""), "S&P500": ("^GSPC", ""),
    "トヨタ": ("7203.T", "円"), "ソニー": ("6758.T", "円"), "任天堂": ("7974.T", "円"), "ソフトバンクグループ": ("9984.T", "円"),
    "ソフトバンク": ("9434.T", "円"), "ユニクロ": ("9983.T", "円"), "ファーストリテイリング": ("9983.T", "円"),
    "三菱UFJ": ("8306.T", "円"), "キーエンス": ("6861.T", "円"), "NTT": ("9432.T", "円"), "楽天": ("4755.T", "円"),
    "アップル": ("AAPL", "ドル"), "テスラ": ("TSLA", "ドル"), "エヌビディア": ("NVDA", "ドル"), "マイクロソフト": ("MSFT", "ドル"),
    "グーグル": ("GOOGL", "ドル"), "アマゾン": ("AMZN", "ドル"), "メタ": ("META", "ドル"), "ネットフリックス": ("NFLX", "ドル"),
}
COINS = {"ビットコイン": "bitcoin", "イーサリアム": "ethereum", "ソラナ": "solana", "リップル": "ripple"}
_cache = {}


def fmt(v):
    return f"{v:,.0f}" if v >= 1000 else f"{v:,.2f}".rstrip("0").rstrip(".")


def change_text(now, prev, unit):
    if not prev:
        return ""
    d = now - prev
    if abs(d) < 1e-9:
        return "前の日と同じです。"
    return f"前の日より{fmt(abs(d))}{unit}、{abs(d) / prev * 100:.1f}パーセント{'上がって' if d > 0 else '下がって'}います。"


def stock(ctx, name, symbol, unit):
    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{urllib.parse.quote(symbol)}?range=5d&interval=1d"
    meta = ctx.fetch_json(url, timeout=5)["chart"]["result"][0]["meta"]
    price = meta["regularMarketPrice"]
    prev = meta.get("chartPreviousClose") or meta.get("previousClose")
    unit_word = unit or "ポイント"
    return f"{name}は{fmt(price)}{unit_word}です。" + change_text(price, prev, unit_word)


def coin(ctx, name, cid):
    url = f"https://api.coingecko.com/api/v3/simple/price?ids={cid}&vs_currencies=jpy&include_24hr_change=true"
    d = ctx.fetch_json(url, timeout=5)[cid]
    ch = d.get("jpy_24h_change")
    tail = f"24時間で{abs(ch):.1f}パーセント{'上がって' if ch > 0 else '下がって'}います。" if ch is not None else ""
    return f"{name}は1枚{fmt(d['jpy'])}円です。" + tail


def handle(text, ctx):
    coin_name = next((c for c in COINS if c in text), None)
    if coin_name and re.search(r"いくら|価格|値段|相場|は$|どう|今", text + "$"):
        try:
            return coin(ctx, coin_name, COINS[coin_name])
        except Exception:
            return f"{coin_name}の値段を取れませんでした。"
    if not re.search(r"株価|株|相場|平均|ダウ|ナスダック|TOPIX|トピックス|S&P", text, re.I):
        return None
    name = next((n for n in sorted(SYMBOLS, key=len, reverse=True) if n.lower() in text.lower()), None)
    if not name:
        return None
    symbol, unit = SYMBOLS[name]
    try:
        return stock(ctx, name, symbol, unit)
    except Exception:
        return f"{name}の株価を取れませんでした。"
