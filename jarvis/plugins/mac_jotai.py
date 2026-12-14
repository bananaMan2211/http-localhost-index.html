"""拡張機能: Mac の状態
「ストレージの空きは？」「Mac の名前は？」「Mac 起動してどれくらい？」"""
import re
import shutil
import subprocess
import threading
import time

NAME = "Mac の状態"
HELP = ["ストレージの空きは？", "Mac 起動してどれくらい？", "IP アドレスは？", "Mac をスリープして"]


def handle(text, ctx):
    text = re.sub(r"\s+", "", text)      # 「Mac をスリープ」も「Macをスリープ」も同じ
    if re.search(r"ストレージ|容量|ディスク|空き(容量)?|SSD", text, re.I) and not re.search(r"メモ|天気", text):
        total, used, free = shutil.disk_usage("/")
        gb = 1000 ** 3
        return f"空きは{free / gb:.0f}ギガバイトです。全体の{free / total * 100:.0f}パーセントが空いています。"
    if re.search(r"(起動して|つけて|動いて)(から)?(どれくらい|どのくらい|何時間|何日)|稼働時間", text):
        out = ctx.shell("sysctl", "-n", "kern.boottime")
        m = re.search(r"sec\s*=\s*(\d+)", out)
        if not m:
            return None
        sec = time.time() - int(m.group(1))
        d, h, mi = int(sec // 86400), int(sec % 86400 // 3600), int(sec % 3600 // 60)
        span = (f"{d}日と" if d else "") + (f"{h}時間" if h else "") + f"{mi}分"
        return f"Mac は起動してから{span}たっています。" + (" たまには再起動すると元気になります。" if d >= 7 else "")
    if re.search(r"IPアドレス|アイピーアドレス", text, re.I):
        ip = ctx.shell("ipconfig", "getifaddr", "en0") or ctx.shell("ipconfig", "getifaddr", "en1")
        return f"この Mac の IP アドレスは {ip} です。" if ip else "IP アドレスがわかりませんでした。Wi-Fi につながっていますか？"
    if re.fullmatch(r"(Mac|マック|パソコン)(を)?(スリープ|寝かせて|休ませて)(して|させて)?", text, re.I):
        if not ctx.is_mac:
            return None
        def sleep_now():
            try:
                subprocess.run(["pmset", "sleepnow"], timeout=10)
            except Exception:
                pass
        threading.Timer(4, sleep_now).start()            # 話し終わってから
        return "Mac をスリープします。おやすみなさい。"
    if re.search(r"(Mac|マック|パソコン)の名前", text, re.I):
        name = ctx.shell("scutil", "--get", "ComputerName")
        return f"この Mac の名前は{name}です。" if name else None
    return None
