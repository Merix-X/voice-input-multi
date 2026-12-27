# Voice Input — Multi-Harness Plugin

Cross-harness voice input plugin. Same voice input functionality (record → ASR → translate → cleanup → text) for multiple AI coding harnesses.

## Harnesses

| Harness | Plugin format | Location |
|---------|---------------|----------|
| **OpenCode** | TUI plugin (`tui.tsx`) | `opencode/tui.tsx` |
| **Claude Code** | Plugin directory + MCP server | `claude-code/` |
| **Hermes Agent** | Native Python plugin | `hermes/` |
| **OpenClaw** | Native JS plugin | `openclaw/` |
| **Cursor** | Plugin directory + MCP server | `cursor/` |
| **Gemini CLI** | Extension + MCP server | `gemini-cli/` |

## Shared core

All harnesses share the same Python core script (`voice_core.py`) and MCP server (`mcp-server/server.js`).

### voice_core.py

Zero-dependency Python script (stdlib only). Subcommands:

- `voice_core.py full` — Record audio → ASR → (optional) translate → (optional) cleanup → print text
- `voice_core.py transcribe <wav>` — Transcribe an existing WAV file
- `voice_core.py record [wav-path]` — Record audio only

### mcp-server/server.js

Node.js MCP server exposing tools:

- `voice_record` — Record audio, returns WAV path
- `voice_transcribe` — Transcribe an existing WAV file
- `voice_full` — Record + transcribe (full pipeline)

Requires `@modelcontextprotocol/sdk` (installed via `npm install` in `mcp-server/`).

## Configuration

Same env vars as the OpenCode plugin (first-run seeds):

| Variable | Default | Meaning |
|----------|---------|---------|
| `OPENCODE_VOICE_ASR_URL` | `http://192.168.1.65:8080` | NeMo-Speech.cpp base URL |
| `OPENCODE_VOICE_ASR_KEY` | _(none)_ | Optional Bearer token |
| `OPENCODE_VOICE_ASR_LANG` | `cs` | Dictation language code |
| `OPENCODE_VOICE_ASR_MODEL` | `parakeet-tdt-0.6b-v3.oss-align.q8_0` | ASR/STT model name |
| `OPENCODE_VOICE_TRANSLATE` | `1` | `1` = translate via NMT before cleanup |
| `OPENCODE_VOICE_TRANSLATE_SRC` | `cs` | Translation source language |
| `OPENCODE_VOICE_TRANSLATE_TGT` | `en` | Translation target language |
| `OPENCODE_VOICE_TRANSLATE_MODEL` | `rina-translate` | NMT model name |
| `OPENCODE_VOICE_OLLAMA_URL` | `http://192.168.1.65:11434` | Ollama base URL |
| `OPENCODE_VOICE_CLEANUP` | `1` | `1` = cleanup via Ollama |
| `OPENCODE_VOICE_CLEANUP_MODEL` | `qwen2.5:7b-instruct-q4_K_M` | Ollama cleanup model |
| `OPENCODE_VOICE_MAX_SECONDS` | `120` | Auto-stop safeguard |
| `OPENCODE_VOICE_AUDIO_BACKEND` | `alsa` | `alsa`, `pulse`, or `auto` |
| `OPENCODE_VOICE_AUDIO_DEVICE` | `front:CARD=J370,DEV=0` | ALSA device string |

## Per-Harness Install

### OpenCode

```bash
cp -r opencode/* ~/.config/opencode/plugins/voice/
```

### Claude Code

```bash
claude --plugin-dir ./claude-code
```

Or install to `~/.claude/plugins/voice-input/`.

### Hermes Agent

```bash
cp -r hermes ~/.hermes/plugins/voice-input
hermes plugins enable voice-input
```

### OpenClaw

```bash
openclaw plugins install ./openclaw
openclaw plugins enable voice-input
```

Or via ClawHub/npm.

### Cursor

```bash
cp -r cursor ~/.cursor/plugins/local/voice-input
```

Reload Cursor window.

### Gemini CLI

```bash
gemini extensions install ./gemini-cli
```

## Testing

```bash
# Core script (transcription of an existing WAV)
python3 voice_core.py transcribe /path/to/file.wav

# MCP server
cd mcp-server && echo '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2024-11-05","capabilities":{},"clientInfo":{"name":"test","version":"1.0"}}}' | node server.js
```
