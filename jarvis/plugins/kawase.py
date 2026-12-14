"""拡張機能: 為替 (お金の換算)
「1ドルは何円？」「100ユーロは何円」「1万円は何ドル」「ドル円は？」"""
import re
import time

NAME = "為替"
HELP = ["1ドルは何円？", "100ユーロは何円？", "1万円は何ドル？"]

CUR = {"ドル": "USD", "米ドル": "USD", "ユーロ": "EUR", "ポンド": "GBP", "ウォン": "KRW", "元": "CNY",
       "人民元": "CNY", "台湾ドル": "TWD", "香港ドル": "HKD", "豪ドル": "AUD", "オーストラリアドル": "AUD",
       "カナダドル": "CAD", "スイスフラン": "CHF", "バーツ": "THB", "シンガポールドル": "SGD", "ルピー": "INR",
       "円": "JPY"}
_rates = {"t": 0, "r": None}


def rates(ctx):
    """1 ドルがいくらか、の一覧 (1時間ためておく)"""
    if _rates["r"] and time.time() - _rates["t"] < 3600:
        return _rates["r"]
    for url in ("https://open.er-api.com/v6/latest/USD", "https://api.frankfurter.app/latest?from=USD"):
        try:
            r = ctx.fetch_json(url)["rates"]
            r["USD"] = 1.0
            _rates.update(t=time.time(), r=r)
            return r
        except Exception:
            continue
    return None


def _num(s):
    s = (s or "1").replace(",", "")
    total, rest = 0.0, s
    for unit, mul in (("億", 1e8), ("万", 1e4), ("千", 1e3)):
        if unit in rest:
            head, rest = rest.split(unit, 1)
            total += (float(head) if head else 1) * mul
    return total + (float(rest) if rest else 0)


def fmt(v):
    return f"{v:,.0f}" if v >= 100 else f"{v:,.2f}".rstrip("0").rstrip(".")


def handle(text, ctx):
    names = "|".join(sorted(CUR, key=len, reverse=True))
    m = re.fullmatch(rf"(\d[\d,\.]*[万千億]?\d*)?({names})(は|って)?(日本円で|今)?(何|なん|いくら)({names})?(くらい|ぐらい)?(になる|ですか)?", text)
    if m:
        amount, src_name, dst = _num(m.group(1)), m.group(2), CUR.get(m.group(6) or "円")
        if CUR[src_name] == "JPY" and not m.group(6):
            return None
    else:
        m = re.fullmatch(rf"({names})({names})(は|って)?(今|いくら|何円)?", text)          # 「ドル円は？」
        if not m or m.group(1) == m.group(2):
            return None
        amount, src_name, dst = 1.0, m.group(1), CUR[m.group(2)]
    src = CUR[src_name]
    if src == dst:
        return None
    r = rates(ctx)
    if not r or src not in r or dst not in r:
        return "為替の情報を取れませんでした。"
    value = amount / r[src] * r[dst]
    dst_name = next(k for k, v in CUR.items() if v == dst)
    return f"{fmt(amount)}{src_name}は、だいたい{fmt(value)}{dst_name}です。"
