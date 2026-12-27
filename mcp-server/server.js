#!/usr/bin/env node
/**
 * Voice Input MCP Server — exposes voice transcription tools via MCP.
 *
 * Tools:
 *   voice_record      — start/stop recording, returns a WAV path
 *   voice_transcribe  — transcribe an existing WAV file
 *   voice_full        — record + transcribe (full pipeline)
 *
 * Run from any AI harness that supports MCP (Claude Code, Cursor, Gemini CLI, ...).
 */

const { McpServer } = require("@modelcontextprotocol/sdk/server/mcp.js");
const { StdioServerTransport } = require("@modelcontextprotocol/sdk/server/stdio.js");
const { z } = require("zod");
const { spawn } = require("child_process");
const path = require("path");

const CORE = path.join(__dirname, "..", "voice_core.py");

const server = new McpServer({
  name: "voice-input",
  version: "1.0.0",
});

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

// Tool: voice_record — record audio, return the WAV file path
server.tool(
  "voice_record",
  "Record audio from the configured microphone. Returns the path to the WAV file. Stop recording by calling transcribe/full which will stop the recorder.",
  { wav_path: z.string().optional().describe("Optional path for the WAV file (default: auto-generated in tmpdir)") },
  async ({ wav_path }) => {
    const args = wav_path ? ["record", wav_path] : ["record"];
    const result = await runCore(args, 130000);
    const ok = result.code === 0 && result.stdout;
    return {
      content: [{ type: "text", text: ok ? result.stdout : `Recording failed: ${result.stderr}` }],
      isError: !ok,
    };
  }
);

// Tool: voice_transcribe — transcribe an existing WAV file
server.tool(
  "voice_transcribe",
  "Transcribe an existing WAV file via NeMo-Speech.cpp ASR (and optionally translate/cleanup). Returns the final text.",
  { wav_path: z.string().describe("Path to the WAV file to transcribe") },
  async ({ wav_path }) => {
    const result = await runCore(["transcribe", wav_path], 30000);
    const ok = result.code === 0 && result.stdout;
    return {
      content: [{ type: "text", text: ok ? result.stdout : `Transcription failed: ${result.stderr}` }],
      isError: !ok,
    };
  }
);

// Tool: voice_full — record + transcribe (full pipeline)
server.tool(
  "voice_full",
  "Record audio from the microphone and run the full transcription pipeline (ASR → optional translate → optional cleanup). Returns the final text. This blocks until recording stops.",
  {},
  async () => {
    const result = await runCore(["full"], 150000);
    const ok = result.code === 0 && result.stdout;
    return {
      content: [{ type: "text", text: ok ? result.stdout : `Voice input failed: ${result.stderr}` }],
      isError: !ok,
    };
  }
);

// Start the server
const transport = new StdioServerTransport();
server.connect(transport).catch((err) => {
  console.error("[voice] MCP server failed:", err);
  process.exit(1);
});
