"""拡張機能: 計算と割り勘
「3かける4は？」「125たす37」「2の10乗は」「1000円の15%は」「6000円を4人で割り勘」"""
import ast
import operator
import re

NAME = "計算"
HELP = ["3かける4は？ / 2の10乗は？", "1000円の15%は？", "6000円を4人で割り勘", "ルート2は？"]

WORDS = [(r"たす|足す|プラス|\+", "+"), (r"ひく|引く|マイナス|−|ー(?=\d)", "-"),
         (r"かける|掛ける|×|✕|\*|x|X", "*"), (r"わる|割る|÷|/", "/")]
OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv,
       ast.Pow: operator.pow, ast.USub: operator.neg, ast.UAdd: operator.pos}


def _num(s):
    """「1万2000」「3.5」「1,000」-> 数"""
    s = s.replace(",", "")
    total, rest = 0.0, s
    for unit, mul in (("億", 1e8), ("万", 1e4), ("千", 1e3)):
        if unit in rest:
            head, rest = rest.split(unit, 1)
            total += (float(head) if head else 1) * mul
    return total + (float(rest) if rest else 0)


def _calc(node):
    if isinstance(node, ast.Expression):
        return _calc(node.body)
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
        return node.value
    if isinstance(node, ast.BinOp) and type(node.op) in OPS:
        a, b = _calc(node.left), _calc(node.right)
        if isinstance(node.op, ast.Pow) and abs(b) > 100:
            raise ValueError("大きすぎる")
        return OPS[type(node.op)](a, b)
    if isinstance(node, ast.UnaryOp) and type(node.op) in OPS:
        return OPS[type(node.op)](_calc(node.operand))
    raise ValueError("計算できない式")


def say_num(v):
    if abs(v - round(v)) < 1e-9:
        v = int(round(v))
        if abs(v) >= 10 ** 8 and v % 10 ** 4 == 0:
            oku, man = divmod(v // 10 ** 4, 10 ** 4)
            return f"{oku}億" + (f"{man}万" if man else "")
        return f"{v:,}"
    return f"{v:,.4f}".rstrip("0").rstrip(".")


NUM = r"\d[\d,\.]*(?:[万千億]\d*)*"


def handle(text, ctx):
    t = text.replace(" ", "")
    t = re.sub(r"(は|って)?(いくつ|いくら|何|なに|なん)(になる|ですか|だっけ)?$", "", t)
    t = re.sub(r"(を)?(計算して|計算|けいさん)$", "", t)
    t = re.sub(r"(は|=|＝|イコール)$", "", t)

    m = re.fullmatch(rf"({NUM})円?(を|の会計を)?({NUM})人で(割り勘|わりかん|割って|分けて)?(して|にして)?", t)
    if m and (m.group(4) or "割り勘" in text):
        total, people = _num(m.group(1)), _num(m.group(3))
        if people <= 0:
            return None
        each = total / people
        up = -(-int(total) // int(people))
        return f"一人{say_num(round(each))}円です。" + (f" 端数を切り上げると{say_num(up)}円です。" if each != int(each) else "")

    m = re.fullmatch(rf"({NUM})(円)?の({NUM})(%|パーセント|割)(引き|増し|オフ)?", t)
    if m:
        base, rate = _num(m.group(1)), _num(m.group(3)) / (10 if m.group(4) == "割" else 100)
        yen = "円" if m.group(2) else ""
        if m.group(5) in ("引き", "オフ"):
            return f"{say_num(base * (1 - rate))}{yen}です。"
        if m.group(5) == "増し":
            return f"{say_num(base * (1 + rate))}{yen}です。"
        return f"{say_num(base * rate)}{yen}です。"

    m = re.fullmatch(rf"(ルート|√)({NUM})", t)
    if m:
        return f"{say_num(_num(m.group(2)) ** 0.5)}です。"

    expr = re.sub(rf"({NUM})の({NUM})乗", r"(\1)**(\2)", t)
    expr = re.sub(rf"({NUM})の(2|二)乗", r"(\1)**2", expr)
    for pat, op in WORDS:
        expr = re.sub(pat, op, expr)
    if not re.search(r"[-+*/]", expr) or not re.fullmatch(r"[\d,\.万千億()+\-*/ ]+", expr):
        return None
    expr = re.sub(NUM, lambda m: repr(_num(m.group(0))), expr)
    try:
        v = _calc(ast.parse(expr, mode="eval"))
    except (SyntaxError, ValueError, ZeroDivisionError, OverflowError):
        return None
    return f"{say_num(v)}です。"
