"""拡張機能: 環境音と作業用 BGM (YouTube で探して開く)
「雨の音流して」「焚き火の音」「作業用BGMかけて」「ローファイ流して」"""
import re
import urllib.parse

NAME = "環境音と作業用BGM"
HELP = ["雨の音流して / 波の音", "焚き火の音 / カフェの音", "作業用BGMかけて", "睡眠用の音楽 / ローファイ流して"]
FIRST = True             # 「BGM 流して」がふつうの音楽再生と取りちがえられないように

SOUNDS = [
    (r"雨の音|雨音", "雨の音 作業用"), (r"波の音|海の音", "波の音 リラックス"), (r"焚き火|たき火|焚火|暖炉", "焚き火の音"),
    (r"川の音|せせらぎ", "川のせせらぎ 自然音"), (r"森の音|鳥の声|自然の音", "森の音 鳥の声"),
    (r"カフェの音|カフェ", "カフェの音 作業用"), (r"ホワイトノイズ", "ホワイトノイズ"),
    (r"作業用|勉強用|集中できる", "作業用BGM 集中"), (r"睡眠用|眠れる|寝る(とき|時)の", "睡眠用BGM"),
    (r"ローファイ|lofi|lo-fi", "lofi hip hop"), (r"ヒーリング|癒し|いやし", "ヒーリングミュージック"),
    (r"瞑想", "瞑想 音楽"), (r"ジャズ", "ジャズ BGM"), (r"クラシック", "クラシック 名曲"),
]


def handle(text, ctx):
    if not re.search(r"(流して|かけて|聞きたい|聴きたい|再生|つけて|ちょうだい|の音|BGM|音楽)$", text, re.I):
        return None
    for pat, query in SOUNDS:
        if re.search(pat, text, re.I):
            out, failed = ctx.run("open_url", url="https://www.youtube.com/results?search_query=" + urllib.parse.quote(query))
            return out if failed else f"YouTube で「{query}」を開きます。"
    return None
