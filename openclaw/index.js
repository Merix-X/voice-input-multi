/**
 * Voice Input native plugin for OpenClaw.
 *
 * Registers a `voice_input` tool that runs the full pipeline (record → ASR → translate → cleanup)
 * via the shared voice_core.py core script.
 */

const { spawn } = require("child_process");
const path = require("path");

const CORE = path.join(__dirname, "..", "voice_core.py");

function runCore(args, timeout = 180000) {
  return new Promise((resolve, reject) => {
    const child = spawn("python3", [CORE, ...args], {
      stdio: ["ignore", "pipe", "pipe"],
    });
    let stdout = "";
    let stderr = "";
    child.stdout.on("data", (d) => (stdout += d));
    child.stderr.on("data", (d) => (stderr += d));
    child.on("error", (err) => reject(err));
    child.on("close", (code) => {
      resolve({ code, stdout: stdout.trim(), stderr: stderr.trim() });
    });
    setTimeout(() => {
      child.kill();
      reject(new Error("timeout"));
    }, timeout);
  });
}

module.exports = {
  id: "voice-input",
  name: "Voice Input",
  version: "1.0.0",

  register(api) {
    if (!api?.registerTool) {
      console.error("[voice-input] api.registerTool not available");
      return;
    }

    api.registerTool({
      name: "voice_input",
      description:
        "Record audio from the configured microphone and return the transcribed text. " +
        "Pipeline: record → ASR (NeMo-Speech.cpp) → optional translation (cs→en) → optional cleanup (Ollama). " +
        "Returns the final text to use as a prompt/input to the agent.",
      inputSchema: {
        type: "object",
        properties: {},
        required: [],
      },
      async handler(_args) {
        if (!CORE) {
          return { text: "Voice core not found", isError: true };
        }
        try {
          const result = await runCore(["full"], 190000);
          const ok = result.code === 0 && result.stdout;
          return {
            text: ok ? result.stdout : `Voice input failed: ${result.stderr}`,
            isError: !ok,
          };
        } catch (err) {
          return { text: `Voice input failed: ${err.message}`, isError: true };
        }
      },
    });
  },
};
