#!/usr/bin/env python3
"""
Voice Input Core — shared recording/transcription pipeline
for all AI harness plugins.

Subcommands:
  full                    Record audio → ASR → (optional) translate → (optional) cleanup → print text
  transcribe <wav-file>   Transcribe an existing WAV file and print text (no recording)
  record <wav-file>       Record audio only (stops after MAX_SECONDS or Ctrl+C)

Environment variables (first-run seeds; override via your harness's settings):
  OPENCODE_VOICE_ASR_URL             NeMo-Speech.cpp base URL (default: http://192.168.1.65:8080)
  OPENCODE_VOICE_ASR_KEY             Optional Bearer token for NeMo server
  OPENCODE_VOICE_ASR_LANG            Dictation language code (default: cs)
  OPENCODE_VOICE_ASR_MODEL           ASR/STT model name (default: parakeet-tdt-0.6b-v3.oss-align.q8_0)
  OPENCODE_VOICE_TRANSLATE           1 = translate before cleanup (default: 1)
  OPENCODE_VOICE_TRANSLATE_SRC       Source language (default: cs)
  OPENCODE_VOICE_TRANSLATE_TGT       Target language (default: en)
  OPENCODE_VOICE_TRANSLATE_MODEL     Translation (NMT) model name (default: rina-translate)
  OPENCODE_VOICE_OLLAMA_URL          Ollama base URL (default: http://192.168.1.65:11434)
  OPENCODE_VOICE_CLEANUP             1 = cleanup pass (default: 1)
  OPENCODE_VOICE_CLEANUP_MODEL       Ollama model for cleanup (default: qwen2.5:7b-instruct-q4_K_M)
  OPENCODE_VOICE_MAX_SECONDS         Auto-stop safeguard (default: 120)
  OPENCODE_VOICE_AUDIO_BACKEND       alsa | pulse | auto (default: alsa)
  OPENCODE_VOICE_AUDIO_DEVICE        ALSA device string (default: front:CARD=J370,DEV=0)
  OPENCODE_VOICE_TRANSLATE_TIMEOUT_MS  Translation timeout in ms (default: 15000)
  OPENCODE_VOICE_CLEANUP_TIMEOUT_MS   Cleanup timeout in ms (default: 20000)
"""

import argparse
import json
import os
import subprocess
import sys
import tempfile
import time
import urllib.request
import urllib.error
from pathlib import Path

# ---- Configuration from env (first-run seeds) ----
ASR_URL = os.environ.get("OPENCODE_VOICE_ASR_URL", "http://192.168.1.65:8080")
ASR_KEY = os.environ.get("OPENCODE_VOICE_ASR_KEY") or None
ASR_LANG = os.environ.get("OPENCODE_VOICE_ASR_LANG", "cs")
ASR_MODEL = os.environ.get("OPENCODE_VOICE_ASR_MODEL", "parakeet-tdt-0.6b-v3.oss-align.q8_0")
TRANSLATE = os.environ.get("OPENCODE_VOICE_TRANSLATE", "1") != "0"
TRANSLATE_SRC = os.environ.get("OPENCODE_VOICE_TRANSLATE_SRC", "cs")
TRANSLATE_TGT = os.environ.get("OPENCODE_VOICE_TRANSLATE_TGT", "en")
TRANSLATE_MODEL = os.environ.get("OPENCODE_VOICE_TRANSLATE_MODEL", "rina-translate")
OLLAMA_URL = os.environ.get("OPENCODE_VOICE_OLLAMA_URL", "http://192.168.1.65:11434")
CLEANUP = os.environ.get("OPENCODE_VOICE_CLEANUP", "1") != "0"
CLEANUP_MODEL = os.environ.get("OPENCODE_VOICE_CLEANUP_MODEL", "qwen2.5:7b-instruct-q4_K_M")
MAX_SECONDS = max(10, int(os.environ.get("OPENCODE_VOICE_MAX_SECONDS", "120")))
AUDIO_BACKEND = os.environ.get("OPENCODE_VOICE_AUDIO_BACKEND", "alsa")
AUDIO_DEVICE = os.environ.get("OPENCODE_VOICE_AUDIO_DEVICE", "front:CARD=J370,DEV=0")
TRANSLATE_TIMEOUT = int(os.environ.get("OPENCODE_VOICE_TRANSLATE_TIMEOUT_MS", "15000")) / 1000
CLEANUP_TIMEOUT = int(os.environ.get("OPENCODE_VOICE_CLEANUP_TIMEOUT_MS", "20000")) / 1000

CLEANUP_SYSTEM = (
    "You are a transcript cleanup engine. The user dictates in English (occasionally mixing Czech). "
    "Fix only clear errors: spelling, grammar, punctuation, casing. Keep the speaker's wording, style and "
    "meaning as much as possible. Do NOT add information, do NOT answer questions, do NOT translate, do NOT "
    "reformat or wrap in quotes. If anything is ambiguous, keep it. Output ONLY the cleaned text, nothing else."
)


# ---- Recording ----

def start_recorder(file_path, backend=None, device=None):
    backend = backend or AUDIO_BACKEND
    device = device or AUDIO_DEVICE
    attempts = []
    if backend in ("alsa", "auto"):
        attempts.append(["ffmpeg", "-f", "alsa", "-i", device, "-ar", "16000", "-ac", "1", "-y", str(file_path)])
    if backend in ("pulse", "auto"):
        attempts.append(["ffmpeg", "-f", "pulse", "-i", "default", "-ar", "16000", "-ac", "1", "-y", str(file_path)])
        attempts.append(["parecord", "--file-format=wav", "--rate=16000", "--channels=1", str(file_path)])

    for cmd in attempts:
        try:
            proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return proc
        except FileNotFoundError:
            continue
        except Exception:
            continue
    print(f"[voice] could not start recorder (backend={backend}, device={device})", file=sys.stderr)
    return None


def stop_recorder(proc, timeout=10):
    if proc is None:
        return -1
    try:
        proc.send_signal(2)  # SIGINT
        proc.wait(timeout=timeout)
        return proc.returncode if proc.returncode is not None else -1
    except subprocess.TimeoutExpired:
        proc.kill()
        try:
            proc.wait(timeout=5)
        except Exception:
            pass
        return -1
    except Exception:
        return -1


def record(wav_path, max_seconds=None, auto_stop_on_silence=False):
    """Record audio. Returns the wav path on success."""
    max_seconds = max_seconds or MAX_SECONDS
    proc = start_recorder(wav_path)
    if proc is None:
        print("[voice] error: could not start recorder", file=sys.stderr)
        return None

    try:
        proc.wait(timeout=max_seconds)
    except subprocess.TimeoutExpired:
        returncode = stop_recorder(proc)

    if proc is not None and proc.poll() is None:
        stop_recorder(proc)

    if proc is not None:
        returncode = stop_recorder(proc)
    else:
        returncode = -1

    if not os.path.exists(wav_path) or os.path.getsize(wav_path) < 100:
        print("[voice] error: recorded file missing or too small", file=sys.stderr)
        return None

    return wav_path


# ---- ASR ----

def transcribe(wav_path, asr_url=None, asr_key=None, lang=None, model=None):
    """Transcribe a WAV file via NeMo-Speech.cpp. Returns text."""
    asr_url = (asr_url or ASR_URL).rstrip("/")
    lang = lang or ASR_LANG
    model = model or ASR_MODEL

    with open(wav_path, "rb") as f:
        data = f.read()

    # Build multipart form-data manually (stdlib only)
    boundary = "----VoiceInputBoundary1234"
    body = b""
    # file field
    body += f"--{boundary}\r\n".encode()
    body += b'Content-Disposition: form-data; name="file"; filename="voice.wav"\r\n'
    body += b"Content-Type: audio/wav\r\n\r\n"
    body += data
    body += b"\r\n"
    # response_format
    body += f"--{boundary}\r\n".encode()
    body += b'Content-Disposition: form-data; name="response_format"\r\n\r\njson\r\n'
    # language
    body += f"--{boundary}\r\n".encode()
    body += b'Content-Disposition: form-data; name="language"\r\n\r\n'
    body += lang.encode() + b"\r\n"
    # model
    body += f"--{boundary}\r\n".encode()
    body += b'Content-Disposition: form-data; name="model"\r\n\r\n'
    body += model.encode() + b"\r\n"
    body += f"--{boundary}--\r\n".encode()

    headers = {
        "Content-Type": f"multipart/form-data; boundary={boundary}",
        "Content-Length": str(len(body)),
    }
    if asr_key:
        headers["Authorization"] = f"Bearer {asr_key}"

    req = urllib.request.Request(f"{asr_url}/v1/audio/transcriptions", data=body, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            json_data = json.loads(resp.read().decode("utf-8"))
            return json_data.get("text", "").strip()
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"ASR HTTP {e.code}: {e.read().decode()[:200]}")
    except urllib.error.URLError as e:
        raise RuntimeError(f"ASR connection failed: {e.reason}")
    except Exception as e:
        raise RuntimeError(f"ASR failed: {e}")


# ---- Translation ----

def translate(text, asr_url=None, translate_model=None, src=None, tgt=None):
    """Translate text via NeMo-Speech.cpp /v1/translations. Returns translated text."""
    asr_url = (asr_url or ASR_URL).rstrip("/")
    src = src or TRANSLATE_SRC
    tgt = tgt or TRANSLATE_TGT
    translate_model = translate_model or TRANSLATE_MODEL

    body = json.dumps({
        "input": text,
        "source_language": src,
        "target_language": tgt,
        "model": translate_model,
    }).encode("utf-8")

    headers = {
        "Content-Type": "application/json",
        "Content-Length": str(len(body)),
    }
    if ASR_KEY:
        headers["Authorization"] = f"Bearer {ASR_KEY}"

    req = urllib.request.Request(f"{asr_url}/v1/translations", data=body, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=TRANSLATE_TIMEOUT) as resp:
            json_data = json.loads(resp.read().decode("utf-8"))
            translations = json_data.get("translations", [])
            if translations and translations[0].get("text"):
                return translations[0]["text"].strip()
            return text
    except Exception as e:
        sys.stderr.write(f"[voice] translation failed, using raw text: {e}\n")
        return text


# ---- Cleanup ----

def cleanup(text, ollama_url=None, model=None):
    """Run text through Ollama cleanup. Returns cleaned text."""
    ollama_url = (ollama_url or OLLAMA_URL).rstrip("/")
    model = model or CLEANUP_MODEL

    body = json.dumps({
        "model": model,
        "messages": [
            {"role": "system", "content": CLEANUP_SYSTEM},
            {"role": "user", "content": text},
        ],
        "stream": False,
        "options": {"temperature": 0.15, "num_predict": 512},
    }).encode("utf-8")

    headers = {
        "Content-Type": "application/json",
        "Content-Length": str(len(body)),
    }

    req = urllib.request.Request(f"{ollama_url}/api/chat", data=body, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=CLEANUP_TIMEOUT) as resp:
            json_data = json.loads(resp.read().decode("utf-8"))
            cleaned = (json_data.get("message", {}).get("content", "") or "").strip()
            return cleaned if cleaned else text
    except Exception as e:
        sys.stderr.write(f"[voice] cleanup failed, using raw transcript: {e}\n")
        return text


# ---- Full pipeline ----

def run_full(wav_path=None):
    """Record → ASR → translate → cleanup. Returns final text."""
    if wav_path is None:
        wav_path = tempfile.mktemp(prefix="opencode-voice-", suffix=".wav")
        success = record_full(wav_path)
        if not success:
            return None

    try:
        text = transcribe(wav_path)
        if not text:
            return None
        if TRANSLATE:
            text = translate(text)
        if CLEANUP and text:
            text = cleanup(text)
        return text
    finally:
        try:
            os.unlink(wav_path)
        except Exception:
            pass


def record_full(wav_path):
    """Record audio and wait for completion. Returns True on success."""
    proc = start_recorder(wav_path)
    if proc is None:
        return False

    try:
        proc.wait(timeout=MAX_SECONDS)
    except subprocess.TimeoutExpired:
        stop_recorder(proc)
    finally:
        if proc and proc.poll() is None:
            stop_recorder(proc)

    if not os.path.exists(wav_path) or os.path.getsize(wav_path) < 100:
        sys.stderr.write("[voice] error: recorded file missing or too small\n")
        return False
    return True


# ---- CLI ----

def main():
    parser = argparse.ArgumentParser(description="Voice Input Core")
    parser.add_argument("command", choices=["full", "transcribe", "record"], help="Command to run")
    parser.add_argument("args", nargs="*", help="Arguments (wav file for transcribe, wav path for record)")
    args = parser.parse_args()

    try:
        _run_command(args)
    except Exception as e:
        print(f"[voice] error: {e}", file=sys.stderr)
        sys.exit(1)


def _run_command(args):
    if args.command == "full":
        text = run_full()
        if text:
            print(text)
            sys.exit(0)
        else:
            sys.exit(1)

    elif args.command == "transcribe":
        if not args.args:
            print("Usage: voice_core.py transcribe <wav-file>", file=sys.stderr)
            sys.exit(2)
        text = transcribe(args.args[0])
        if text:
            if TRANSLATE:
                text = translate(text)
            if CLEANUP:
                text = cleanup(text)
            print(text)
            sys.exit(0)
        else:
            sys.exit(1)

    elif args.command == "record":
        wav_path = args.args[0] if args.args else tempfile.mktemp(prefix="opencode-voice-", suffix=".wav")
        if record_full(wav_path):
            print(wav_path)
            sys.exit(0)
        else:
            sys.exit(1)


if __name__ == "__main__":
    main()
