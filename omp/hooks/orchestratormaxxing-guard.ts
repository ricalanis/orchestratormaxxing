// orchestratormaxxing — oh-my-pi (omp) security guard hook.
// Port of opencode/plugins/orchestratormaxxing-guard.js onto omp's ExtensionAPI
// (https://omp.sh/docs/hooks): the same deterministic cross-host runner
// (bin/agent-guard) Claude Code, Codex, OpenCode and Hermes call.
//
//   * tool_call   — `bash` → `agent-guard pre --format json`; a "deny" verdict
//                   returns { block: true, reason } (the documented block shape).
//   * tool_result — `write`/`edit` → Claude-shaped payload → `agent-guard post
//                   --format json`; a non-empty `.context` is appended to the
//                   result content the model sees.
//
// Fail-open by design (mirrors bin/agent-guard): a guard that cannot run, times
// out (8 s, well under omp's fail-closed 30 s tool_call budget) or cannot be
// parsed allows. The handler NEVER throws — in omp a tool_call throw/timeout
// BLOCKS the call, so an uncaught error here would brick the bash tool. Coverage
// is measured by `agent-guard status --gate`, never inferred from silence.
// Payloads go to the guard's STDIN, never argv (E2BIG on large commands).
// Stdout-silent: nothing is printed into the TUI; no network calls.
//
// Source of truth: <repo>/omp/hooks/orchestratormaxxing-guard.ts; the installer
// deploys a copy to ~/.omp/agent/hooks/pre/ (a gate belongs in pre/).

import { spawn } from "node:child_process";

const GUARD_TIMEOUT_MS = 8000;

function runGuard(verb: "pre" | "post", payload: unknown): Promise<any> {
  return new Promise((resolve) => {
    let settled = false;
    let stdout = "";
    let child: ReturnType<typeof spawn> | undefined;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const done = (value: any) => {
      if (settled) return;
      settled = true;
      if (timer) clearTimeout(timer);
      resolve(value);
    };
    try {
      child = spawn("agent-guard", [verb, "--format", "json"], {
        stdio: ["pipe", "pipe", "ignore"],
      });
    } catch {
      return done(null);
    }
    timer = setTimeout(() => {
      try { child?.kill("SIGKILL"); } catch {}
      done(null);
    }, GUARD_TIMEOUT_MS);
    child.on("error", () => done(null));
    child.stdin?.on("error", () => {});
    child.stdout?.setEncoding("utf8");
    child.stdout?.on("data", (chunk: string) => { stdout += chunk; });
    child.on("close", () => {
      try { done(JSON.parse(stdout)); } catch { done(null); }
    });
    try {
      child.stdin?.end(JSON.stringify(payload));
    } catch {
      done(null);
    }
  });
}

function str(v: unknown): string | undefined {
  return typeof v === "string" ? v : undefined;
}

// omp tool inputs observed live (omp 18.18.0): write {path, content};
// edit {path, old_string, new_string}. Other edit modes use newText / edits[]
// / patch-style strings, so every plausible new-content field is collected.
function postPayload(toolName: string, input: any): unknown | null {
  const name = String(toolName ?? "").toLowerCase();
  const args = input && typeof input === "object" ? input : {};
  const filePath = str(args.path) ?? str(args.filePath) ?? str(args.file_path);
  if (name === "write") {
    const content = str(args.content);
    if (filePath && content !== undefined) {
      return { tool_name: "Write", tool_input: { file_path: filePath, content } };
    }
    return null;
  }
  if (name === "edit") {
    const pieces: string[] = [];
    for (const key of ["new_string", "newString", "newText", "new_text", "content"]) {
      const v = str(args[key]);
      if (v !== undefined) pieces.push(v);
    }
    if (Array.isArray(args.edits)) {
      for (const e of args.edits) {
        for (const key of ["new_string", "newString", "newText", "new_text", "content"]) {
          const v = str(e?.[key]);
          if (v !== undefined) pieces.push(v);
        }
      }
    }
    if (filePath && pieces.length) {
      return { tool_name: "Edit", tool_input: { file_path: filePath, new_string: pieces.join("\n") } };
    }
    return null;
  }
  if (name === "apply_patch") {
    const patch = str(args.patch) ?? str(args.input) ?? str(args.patchText) ?? str(args.command);
    if (patch) return { tool_name: "apply_patch", tool_input: { command: patch } };
  }
  return null;
}

export default function orchestratormaxxingGuard(pi: any) {
  pi.on("tool_call", async (event: any) => {
    try {
      if (String(event?.toolName ?? "").toLowerCase() !== "bash") return;
      const command = event?.input?.command;
      if (typeof command !== "string") return;
      const verdict = await runGuard("pre", { tool_name: "Bash", tool_input: { command } });
      if (verdict && verdict.decision === "deny") {
        const reason =
          typeof verdict.reason === "string" && verdict.reason
            ? verdict.reason
            : "agent-guard: blocked by the dangerous-command guard";
        return { block: true, reason };
      }
    } catch {
      // fail open: a broken guard must never brick the terminal tool
    }
    return;
  });

  pi.on("tool_result", async (event: any) => {
    try {
      const payload = postPayload(event?.toolName, event?.input);
      if (!payload) return;
      const result = await runGuard("post", payload);
      const context = typeof result?.context === "string" ? result.context : "";
      if (!context) return;
      const content = Array.isArray(event?.content) ? event.content : [];
      return { content: [...content, { type: "text", text: "\n\n" + context }] };
    } catch {
      // never throws out of a handler
    }
    return;
  });
}
