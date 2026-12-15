#!/bin/bash
# ダブルクリックで、iPhone 用のジャービスを動かす (Mac)
# 同じ Wi-Fi の iPhone の Safari で、画面に出るアドレスを開く
cd "$(dirname "$0")"
python3 jarvis_phone.py
