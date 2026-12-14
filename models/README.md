# JARVIS AI Models Directory

Place local offline voice recognition and text-to-speech models in this folder.

## 1. Piper TTS (Recommended Offline Natural Voice)

JARVIS uses `piper-tts` (or a `piper.exe` binary) with ONNX voice models for fast, natural-sounding offline speech synthesis.

1. Download a voice model (both `.onnx` and `.onnx.json` files) from Hugging Face (`rhasspy/piper-voices`), for example:
   - Male (US English, natural): `en_US-ryan-medium.onnx` and `en_US-ryan-medium.onnx.json`
   - Male (UK English, classic JARVIS-like): `en_GB-alan-medium.onnx` and `en_GB-alan-medium.onnx.json`
   - Female (US English, natural): `en_US-amy-medium.onnx` and `en_US-amy-medium.onnx.json`
2. Place both the `.onnx` and `.onnx.json` files directly inside this `models/` directory (or a subfolder such as `models/piper/`).
3. Restart JARVIS or select **Piper TTS** in **Settings -> Voice Settings**.

If no Piper model is found, JARVIS automatically falls back to `pyttsx3` (Windows SAPI5 voices).

## 2. Vosk Offline Speech Recognition (Optional)

1. Download a small English model from https://alphacephei.com/vosk/models (e.g., `vosk-model-small-en-us-0.15`).
2. Extract it into `models/vosk-model-small-en-us-0.15/`.
3. Select **Vosk (Offline)** in **Settings -> Voice Settings**.

## 3. openWakeWord (Optional)

If `openwakeword` is installed, wake-word models can be cached automatically or placed in `models/wakeword/`.
Otherwise, JARVIS uses energy-gated speech detection for the `"Hey Jarvis"` wake phrase without heavy background polling.
