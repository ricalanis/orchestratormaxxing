// orchestratormaxxing — oh-my-pi (omp) lifecycle hook.
// Port of the Telegram bridge in opencode/plugins/orchestratormaxxing-notify.js:
// pipes the same stdin JSON shape agent-done-notify already accepts for
// codex/opencode into `agent-done-notify --agent omp`. Delivery, sanitizing,
// caps, cooldown and the "no fleet.env target → no transport, exit 0" rule all
// live in the tool, not here.
//
//   session_stop            → { hook_event_name: "Stop", cwd, session_id,
//                               last_assistant_message: <text> }   (turn done)
//   tool_approval_requested → { hook_event_name: "PermissionRequest", cwd,
//                               session_id, message }              (needs input)
//
// session_stop fires once per submitted prompt when the agent loop ends and
// carries `last_assistant_message` (a message object; text blocks are joined) —
// https://omp.sh/docs/hooks "Events that can change behavior". Return values of
// these handlers are ignored; they never block (no `continue`/`decision`).
// Bounded await (a print-mode process exits right after session_stop): child killed
// after 8 s, stdout/stderr discarded (the TUI stays silent), never throws.
//
// Source of truth: <repo>/omp/hooks/orchestratormaxxing-notify.ts; the installer
// deploys a copy to ~/.omp/agent/hooks/post/ (an observer belongs in post/).

import { spawn } from "node:child_process";

const NOTIFY_TIMEOUT_MS = 8000;

function notify(payload: unknown): Promise<void> {
  return new Promise((resolve) => {
    let settled = false;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const done = () => {
      if (settled) return;
      settled = true;
      if (timer) clearTimeout(timer);
      resolve();
    };
    try {
      const child = spawn("agent-done-notify", ["--agent", "omp"], {
        stdio: ["pipe", "ignore", "ignore"],
      });
      timer = setTimeout(() => {
        try { child.kill("SIGKILL"); } catch {}
        done();
      }, NOTIFY_TIMEOUT_MS);
      child.on("error", done);
      child.on("close", done);
      child.stdin?.on("error", () => {});
      child.stdin?.end(JSON.stringify(payload));
    } catch {
      done();
    }
  });
}

function messageText(message: any): string {
  if (typeof message === "string") return message;
  const content = message?.content;
  if (typeof content === "string") return content;
  if (!Array.isArray(content)) return "";
  return content
    .filter((part: any) => part?.type === "text" && typeof part.text === "string")
    .map((part: any) => part.text)
    .join("\n")
    .trim();
}

export default function orchestratormaxxingNotify(pi: any) {
  pi.on("session_stop", async (event: any, ctx: any) => {
    try {
      await notify({
        hook_event_name: "Stop",
        cwd: ctx?.cwd ?? process.cwd(),
        session_id: String(event?.session_id ?? ""),
        last_assistant_message: messageText(event?.last_assistant_message),
      });
    } catch {}
    return;
  });

  pi.on("tool_approval_requested", async (event: any, ctx: any) => {
    try {
      const reason =
        [typeof event?.toolName === "string" ? event.toolName : "", typeof event?.reason === "string" ? event.reason : ""]
          .filter(Boolean)
          .join(": ") || "permiso pendiente";
      await notify({
        hook_event_name: "PermissionRequest",
        cwd: ctx?.cwd ?? process.cwd(),
        session_id: String(event?.sessionId ?? ""),
        message: reason,
      });
    } catch {}
    return;
  });
}
