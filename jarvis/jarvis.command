#!/bin/bash
# ダブルクリックでジャービスを起動する (Mac)
cd "$(dirname "$0")"
if ! python3 -c "import pygame, speech_recognition, sounddevice, numpy" 2>/dev/null; then
  echo "必要な部品を入れています (最初の1回だけ)"
  python3 -m pip install pygame SpeechRecognition sounddevice numpy
fi
python3 jarvis_app.py "$@"
