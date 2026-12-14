"""拡張機能の見本 (このファイルは名前が _ で始まるので、使われません)

自分の拡張機能を作るには:
  1. このファイルをコピーして、名前を変える (例: aisatsu.py)。名前は _ で始めない
  2. NAME と HELP と handle を書きかえる
  3. ジャービスを起動しなおす

handle(text, ctx) には、聞きとった言葉 (ていねいな言い方や、ジャービスの名前を外したもの) が来ます。
答えるときは、話す文を返します。自分の担当でなければ None を返すと、ほかの機能や Claude が答えます。

ctx でできること:
  ctx.now()                         今の日時
  ctx.run("set_timer", seconds=60, label="1分たちました。")   タイマー
  ctx.run("open_url", url="https://...")                     Web ページを開く
  ctx.run("open_app", name="Safari")                         アプリを開く
  ctx.fetch_json("https://...")     Web の API から JSON を取ってくる
  ctx.shell("コマンド", "引数")      Mac のコマンドを動かして、出力を受け取る
  ctx.home_city                     天気の場所 (jarvis.py の HOME_CITY)
  ctx.lat, ctx.lon                  その場所の緯度と経度
  ctx.copy("文字")                  文字をコピーする (あとで command + V で貼れる)
  ctx.save("名前", データ)          リストや数字を保存する (閉じても、最新にしても消えない)
  ctx.load("名前", 最初の値)        保存したものを読み出す。まだなければ「最初の値」

FIRST = True にすると、ジャービスの元からある機能より先に、この機能が調べられます。
"""
import re

NAME = "あいさつ"
HELP = ["ただいま"]
FIRST = False


def handle(text, ctx):
    if re.fullmatch(r"ただいま", text):
        return "おかえりなさい。今日もおつかれさまでした。"
    return None
