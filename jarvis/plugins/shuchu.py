"""拡張機能: 集中タイマー (ポモドーロ)
「ポモドーロ始めて」「集中モード」「休憩タイマー」"""
import re

NAME = "集中タイマー"
HELP = ["ポモドーロ始めて (25分)", "集中モード", "休憩タイマー (5分)"]

WORK_MIN = 25
BREAK_MIN = 5


def handle(text, ctx):
    if re.fullmatch(r"(ポモドーロ|集中モード|集中タイマー|作業タイマー|勉強タイマー)(を)?(始めて|はじめて|スタート|開始|して|にして|かけて|セット)?|"
                    r"(今から)?(集中したい|集中する|勉強する|作業する)", text):
        out, failed = ctx.run("set_timer", seconds=WORK_MIN * 60,
                              label=f"{WORK_MIN}分たちました。おつかれさまです。{BREAK_MIN}分休憩しましょう。")
        if failed:
            return out
        return f"{WORK_MIN}分の集中タイマーを始めます。終わったら声をかけますね。がんばってください。"
    if re.fullmatch(r"(休憩タイマー|休憩|ひと休み|一休み)(を)?(始めて|スタート|して|かけて|セット)?|休憩する|休憩したい", text):
        out, failed = ctx.run("set_timer", seconds=BREAK_MIN * 60, label="休憩おしまいです。また集中しましょう。")
        return out if failed else f"{BREAK_MIN}分休憩しましょう。時間になったら知らせます。"
    return None
