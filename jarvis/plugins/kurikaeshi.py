"""拡張機能: くり返しお知らせ
「30分ごとに休憩って教えて」「1時間ごとに水を飲むように教えて」「水分補給をリマインドして」"""
import re

NAME = "くり返しお知らせ"
HELP = ["30分ごとに休憩って教えて", "1時間ごとに水って教えて", "水分補給をリマインドして"]
FIRST = True             # 「30分」をふつうのタイマーと取りちがえないように、先に調べる

MAX_HOURS = 8            # 何時間先までお知らせするか
VERB_END = tuple("うくぐすつぬぶむる")


def schedule(ctx, every, label, count):
    for i in range(1, count + 1):
        out, failed = ctx.run("set_timer", seconds=every * i, label=label)
        if failed:
            return out
    return None


def handle(text, ctx):
    if re.fullmatch(r"(水分補給|水を飲むの|水を飲む)(を|の)?(リマインド|リマインダー|お知らせ|教えて|知らせて)(して)?", text):
        err = schedule(ctx, 3600, "お水を一杯飲みましょう。", MAX_HOURS)
        return err or f"これから{MAX_HOURS}時間、1時間ごとにお水を飲むよう声をかけます。やめるときは「タイマー止めて」です。"
    m = re.fullmatch(r"(\d+)(分|時間)(ごと|おき|毎|置き)に(.+?)(って|と|を|ように|よう)(教えて|知らせて|言って|声かけて|リマインドして|リマインド)",
                     text)
    if not m:
        return None
    every = int(m.group(1)) * (60 if m.group(2) == "分" else 3600)
    if every < 60:
        return None
    what = m.group(4)
    label = f"{what}時間です。" if what.endswith(VERB_END) else f"{what}の時間です。"
    count = max(1, min(24, MAX_HOURS * 3600 // every))
    err = schedule(ctx, every, label, count)
    return err or (f"{m.group(1)}{m.group(2)}ごとに、{count}回お知らせします。"
                   "やめるときは「タイマー止めて」です。")
