"""Hermes Agent plugin — voice input via NeMo-Speech.cpp.

Adds a `voice_input` tool that records audio from the microphone and returns
the transcribed text (ASR → optional translate → optional cleanup).
"""

import subprocess
from pathlib import Path

CORE = Path(__file__).parent.parent / "voice_core.py"


def register(ctx):
    ctx.register_tool(
        name="voice_input",
        toolset="voice-input",
        schema={
            "name": "voice_input",
            "description": (
                "Record audio from the configured microphone and return the transcribed text. "
                "The pipeline is: record → ASR (NeMo-Speech.cpp) → optional translation (cs→en) → optional cleanup (Ollama). "
                "Returns the final text to use as a prompt/input to the agent."
            ),
            "input_schema": {
                "type": "object",
                "properties": {},
                "required": [],
            },
        },
        handler=handle_voice_input,
    )


async def handle_voice_input(ctx, **args):
    """Run the voice pipeline and return the text."""
    if not CORE.exists():
        return "Voice core not found at " + str(CORE)

    try:
        result = subprocess.run(
            ["python3", str(CORE), "full"],
            capture_output=True,
            text=True,
            timeout=180,
        )
    except subprocess.TimeoutExpired:
        return "Voice input failed: recording timed out (180s limit)"
    except Exception as e:
        return f"Voice input failed: {e}"

    text = result.stdout.strip()
    if not text:
        err = result.stderr.strip()
        return f"Voice input failed: {err or 'no speech detected'}"
    return text
