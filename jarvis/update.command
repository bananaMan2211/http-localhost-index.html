#!/bin/bash
# ダブルクリックで、ジャービスを最新にする (拡張機能も全部)
# 自分で作った拡張機能はそのまま残る。名前の先頭に _ をつけて休ませた拡張機能も、休んだまま
cd "$(dirname "$0")"
BRANCH=claude/keen-meitner-tc782t
BASE=https://raw.githubusercontent.com/bananaMan2211/http-localhost-index.html/$BRANCH/jarvis
API="https://api.github.com/repos/bananaMan2211/http-localhost-index.html/contents/jarvis/plugins?ref=$BRANCH"
echo "ジャービスを最新にしています"
for f in jarvis.py jarvis_app.py jarvis_phone.py README.md requirements.txt jarvis.command iphone.command; do
  curl -fsSLO "$BASE/$f" && echo "  $f" || echo "  失敗しました: $f"
done
mkdir -p iphone
curl -fsSL -o iphone/phone.html "$BASE/iphone/phone.html" && echo "  iphone/phone.html" || echo "  失敗しました: iphone/phone.html"
mkdir -p plugins
names=$(curl -fsSL "$API" | python3 -c 'import json,sys; print(" ".join(x["name"] for x in json.load(sys.stdin) if x["name"].endswith(".py")))')
if [ -z "$names" ]; then
  echo "  拡張機能の一覧を取れませんでした。少し待ってから、もう一度ダブルクリックしてください"
fi
for f in $names; do
  if [ -f "plugins/_$f" ]; then
    echo "  plugins/$f (休ませているので、そのまま)"
    continue
  fi
  curl -fsSL -o "plugins/$f" "$BASE/plugins/$f" && echo "  plugins/$f" || echo "  失敗しました: plugins/$f"
done
chmod +x jarvis.command iphone.command 2>/dev/null
# 最後に、この update.command 自身も最新にする
curl -fsSL -o update.command.new "$BASE/update.command" && mv update.command.new update.command && chmod +x update.command
echo ""
echo "最新になりました。jarvis.command をダブルクリックして起動してください。"
echo "iPhone で使うときは、iphone.command をダブルクリックしてください。"
