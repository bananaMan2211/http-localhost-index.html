"""拡張機能: クイズと計算問題 (答えを言うと、合っているか教えてくれる)
「クイズ出して」「計算問題出して」「わからない」「答えは？」"""
import random
import re
import time

NAME = "クイズ"
HELP = ["クイズ出して", "英単語クイズ / 県庁所在地クイズ", "計算問題出して", "わからない (答えを聞く)"]
FIRST = False            # 答えを待っているあいだだけ True になる

QUIZ = [
    ("日本でいちばん長い川は？", ["信濃川", "しなのがわ", "しなの"]),
    ("日本でいちばん大きい湖は？", ["琵琶湖", "びわこ", "ビワコ"]),
    ("太陽系でいちばん大きい惑星は？", ["木星", "もくせい", "ジュピター"]),
    ("太陽にいちばん近い惑星は？", ["水星", "すいせい", "マーキュリー"]),
    ("オーストラリアの首都は？", ["キャンベラ"]),
    ("カナダの首都は？", ["オタワ"]),
    ("日本の都道府県は、全部でいくつ？", ["47", "四十七", "よんじゅうなな"]),
    ("1ダースは何個？", ["12", "十二", "じゅうに"]),
    ("三角形の3つの角を足すと、何度？", ["180", "百八十"]),
    ("1年でいちばん昼が長い日を、何という？", ["夏至", "げし"]),
    ("「枕草子」を書いた人は？", ["清少納言", "せいしょうなごん"]),
    ("「源氏物語」を書いた人は？", ["紫式部", "むらさきしきぶ"]),
    ("パンダがよく食べる植物は？", ["笹", "ささ", "竹", "たけ", "ササ", "タケ"]),
    ("1時間は何秒？", ["3600", "3,600", "三千六百"]),
    ("いちばん小さい素数は？", ["2", "二", "に"]),
    ("漢字で「海豚」と書く動物は？", ["イルカ", "いるか"]),
    ("富士山がある県は、静岡県とどこ？", ["山梨", "やまなし"]),
    ("光の三原色は、赤と緑と、あと何色？", ["青", "あお", "ブルー"]),
    ("虹は、ふつう何色といわれる？", ["7", "七", "なな"]),
    ("水は1気圧のとき、何度で沸騰する？", ["100", "百"]),
]
EIGO = [("りんご", ["アップル", "apple"]), ("犬", ["ドッグ", "dog"]), ("猫", ["キャット", "cat"]),
        ("本", ["ブック", "book"]), ("水", ["ウォーター", "ウオーター", "water"]), ("鳥", ["バード", "bird"]),
        ("月 (夜空の)", ["ムーン", "moon"]), ("星", ["スター", "star"]), ("花", ["フラワー", "flower"]),
        ("友達", ["フレンド", "friend"]), ("家", ["ハウス", "ホーム", "house", "home"]), ("時計", ["クロック", "ウォッチ", "clock", "watch"]),
        ("海", ["シー", "オーシャン", "sea", "ocean"]), ("山", ["マウンテン", "mountain"]), ("雨", ["レイン", "rain"]),
        ("木", ["ツリー", "tree"]), ("夢", ["ドリーム", "dream"]), ("馬", ["ホース", "horse"])]
KENCHO = [("北海道", "札幌"), ("岩手県", "盛岡"), ("宮城県", "仙台"), ("茨城県", "水戸"), ("栃木県", "宇都宮"),
          ("群馬県", "前橋"), ("埼玉県", "さいたま"), ("神奈川県", "横浜"), ("石川県", "金沢"), ("山梨県", "甲府"),
          ("愛知県", "名古屋"), ("三重県", "津"), ("滋賀県", "大津"), ("兵庫県", "神戸"), ("島根県", "松江"),
          ("香川県", "高松"), ("愛媛県", "松山"), ("沖縄県", "那覇")]
_q = {"answers": None, "say": "", "until": 0, "tries": 0}
_bag = []


def ask(answers, say, question):
    global FIRST
    _q.update(answers=answers, say=say, until=time.time() + 90, tries=0)
    FIRST = True
    return question


def done(msg):
    global FIRST
    _q.update(answers=None)
    FIRST = False
    return msg


def handle(text, ctx):
    if re.search(r"クイズ(を)?(出して|して|やろう|やりたい|しよう)|問題(を)?出して|クイズ$", text) and \
            not re.search(r"計算|英単語|英語|県庁|都道府県", text):
        if not _bag:
            _bag.extend(random.sample(QUIZ, len(QUIZ)))
        q, answers = _bag.pop()
        return ask(answers, answers[0], "問題です。" + q)
    if re.search(r"英単語|英語(の)?クイズ", text):
        jp, answers = random.choice(EIGO)
        return ask(answers + [a.lower() for a in answers], answers[0], f"問題です。{jp}は英語で何という？")
    if re.search(r"県庁所在地|都道府県クイズ", text):
        pref, city = random.choice(KENCHO)
        return ask([city, city + "市"], city + "市", f"問題です。{pref}の県庁所在地は？")
    if re.search(r"計算問題|暗算", text):
        a, b = random.randint(12, 99), random.randint(3, 19)
        op = random.choice(["たす", "ひく", "かける"])
        v = {"たす": a + b, "ひく": a - b, "かける": a * b}[op]
        return ask([str(v)], str(v), f"問題です。{a}{op}{b}は？")
    if not _q["answers"]:
        return None
    if time.time() > _q["until"] or len(text) > 20:          # しばらくたったか、関係のない話
        done("")
        return None
    if re.search(r"(して|教えて|開いて|かけて|何時|天気|ニュース|止めて|タイマー|音量)$", text) and \
            not any(x in text for x in _q["answers"]):
        done("")                                            # クイズとは関係のないお願い
        return None
    if re.search(r"わからない|分からない|わかんない|降参|こうさん|ギブアップ|答え(は|を教えて)|パス", text):
        return done(f"答えは、{_q['say']}でした。")
    low = text.lower().replace(",", "").replace(" ", "")
    if any(a.lower() in low for a in _q["answers"]):
        return done(random.choice(["正解です！", "大正解！すごいです。", "正解！さすがです。"]))
    _q["tries"] += 1
    if _q["tries"] >= 2:
        return done(f"残念、答えは{_q['say']}でした。")
    return "ちがいます。もう一回どうぞ。"
