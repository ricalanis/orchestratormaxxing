// orchestratormaxxing — OpenCode lifecycle plugin.
// Bridges OpenCode's runtime events into the same three deterministic helpers
// Claude Code hooks (install.sh → ~/.claude/settings.json) and the Codex
// orchestratormaxxing plugin use, so the Warp experience (tab title, OSC 777 mailbox
// items, Telegram) is identical across the three hosts:
//   agent-tab-status  → the Warp-visible tmux window title (○ / … / !!!)
//   warp-agent-event  → OSC 777 CLI-agent mailbox frames
//   agent-done-notify → Telegram done/needs-input
// The lifecycle mapping mirrors the Claude/Codex hook table one-to-one:
//   session.created        → idle    + session_start   (SessionStart hook)
//   session.status busy    → working + prompt_submit   (UserPromptSubmit hook)
//   permission.asked       → attention + permission_request (PermissionRequest hook)
//   question.asked        → attention + question_asked  (Notification/AskUserQuestion hook)
//   permission.replied / question.replied → working + permission_replied (PostToolUse hook)
//   session.status idle / session.idle → attention + stop (Stop hook: turn done, needs human)
// All events carry sessionID; the title helper resolves the exact pane from
// TMUX_PANE and self-scopes to opencode-* tmux sessions, so an OpenCode server
// running outside `o` is a silent no-op in every helper (best-effort by design:
// a notification path must NEVER break or slow the session — every step is
// wrapped and failures are silent).
//
// Source of truth: <repo>/opencode/plugins/orchestratormaxxing-notify.js;
// install.sh deploys a copy to ~/.config/opencode/plugins/.

export const OrchestratormaxxingNotify = async ({ directory, client, $ }) => {
  // This plugin is installed globally, so it also receives events from a
  // human's ordinary interactive `o` session. Only `o delegate` marks its
  // OpenCode process tree at birth; never ask the machine-only event bridge to
  // bind an unmarked session.
  const delegatedWorker = process.env.ORCHESTRATORMAXXING_O_DELEGATED === "1"

  const safeErrorCode = (error) => {
    if (!error) return ""
    if (typeof error === "string") return error.slice(0, 64)
    if (typeof error !== "object") return ""
    const value = error.statusCode ?? error.code ?? error.name ?? error.type ?? ""
    return String(value).slice(0, 64)
  }

  // Warp/tmux attention state — the same pair the Claude/Codex hooks call.
  const tab = (state) =>
    $`agent-tab-status ${state} >/dev/null 2>&1 || true`
  const warpEvent = (event) =>
    $`warp-agent-event opencode ${event} >/dev/null 2>&1 || true`

  return {
    event: async ({ event }) => {
      try {
        if (!event) return

        // --- lifecycle parity (tab title + Warp mailbox) -------------------
        // session.status (busy|idle) is published by OpenCode's own status
        // service (packages/opencode/src/session/status.ts) on every turn
        // transition; the deprecated session.idle fires alongside idle. Both
        // are handled below; status wins when both arrive.
        if (event.type === "session.status") {
          const t = event.properties?.status?.type
          if (t === "busy") {
            await tab("working")
            await warpEvent("prompt_submit")
          } else if (t === "idle") {
            await tab("attention")
            await warpEvent("stop")
          }
          // retry / unknown status types: leave the current title untouched.
        } else if (event.type === "session.created") {
          const p = event.properties ?? {}
          const sessionID = p.sessionID ?? p.sessionId ?? ""
          // Same registration the Claude/Codex SessionStart hooks perform, so
          // a closed Warp window restores the exact OpenCode session id.
          if (sessionID) {
            const recoveryPayload = JSON.stringify({ cwd: directory, session_id: sessionID })
            try {
              await $`printf '%s' ${recoveryPayload} | warp-agent-recovery register-agent opencode >/dev/null 2>&1 || true`
            } catch {}
          }
          await tab("idle")
          await warpEvent("session_start")
        }

        // Needs-input: OpenCode emits the permission.asked EVENT at runtime
        // (packages/opencode/src/permission/index.ts publishes it with the
        // PermissionRequest fields; the "permission.ask" plugin HOOK is
        // declared upstream but never triggered — do not register it).
        // Bridged as hook_event_name PermissionRequest so the tool's own
        // 120s per-session cooldown applies — parity with Claude/Codex
        // needs-input, no plugin-side copy of the cooldown.
        if (event.type === "permission.asked") {
          const p = event.properties ?? {}
          const sessionID = p.sessionID ?? p.sessionId ?? ""
          const patterns = Array.isArray(p.patterns)
            ? p.patterns.filter((x) => typeof x === "string")
            : []
          const reason =
            [typeof p.permission === "string" ? p.permission : "", patterns.join(", ")]
              .filter(Boolean)
              .join(": ") || "permiso pendiente"
          // Same pair the Claude/Codex PermissionRequest hooks emit.
          await tab("attention")
          await warpEvent("permission_request")
          const payload = JSON.stringify({
            hook_event_name: "PermissionRequest",
            cwd: directory,
            session_id: sessionID,
            message: reason,
          })
          await $`printf '%s' ${payload} | agent-done-notify --agent opencode >/dev/null 2>&1 || true`
          return
        }

        // question.asked: OpenCode's explicit ask-the-human tool — the
        // AskUserQuestion/Notification moment. question.replied is the human
        // answering: back to working (mirrors PostToolUse permission_replied).
        if (event.type === "question.asked") {
          const p = event.properties ?? {}
          const sessionID = p.sessionID ?? p.sessionId ?? ""
          const payload = JSON.stringify({
            hook_event_name: "Notification",
            cwd: directory,
            session_id: sessionID,
            message: "pregunta pendiente",
          })
          await tab("attention")
          await warpEvent("question_asked")
          await $`printf '%s' ${payload} | agent-done-notify --agent opencode >/dev/null 2>&1 || true`
          return
        }
        if (
          event.type === "question.replied" ||
          event.type === "permission.replied"
        ) {
          await tab("working")
          await warpEvent("permission_replied")
          return
        }

        if (event.type === "session.error") {
          const p = event.properties ?? {}
          const sessionID = p.sessionID ?? p.sessionId ?? ""
          const errorCode = safeErrorCode(p.error)
          if (delegatedWorker && sessionID && errorCode) {
            const handoffPayload = JSON.stringify({
              session_id: sessionID,
              message_id: "",
              finish: "error",
              text: "",
              error_code: errorCode,
            })
            try {
              await $`printf '%s' ${handoffPayload} | o bind-event --json >/dev/null 2>&1 || true`
            } catch {}
          }
          return
        }

        if (event.type !== "session.idle") return
        const sessionID =
          event.properties?.sessionID ?? event.properties?.sessionId ?? ""
        // Tab title (attention) + Warp stop frame were already emitted by the
        // session.status idle transition that precedes this deprecated event
        // (verified live 2026-09-13: status idle → session.idle arrive paired
        // on every turn end). Only the Telegram Stop bridge lives here.

        // Bind the exact terminal assistant message to the delegated run.
        // Empty text remains load-bearing: Root must distinguish a provider
        // empty from a completed answer lost in the alternate-screen pane.
        let summary = ""
        let handoffPayload = ""
        try {
          const resp = await client.session.messages({ path: { id: sessionID } })
          const msgs = resp?.data ?? resp ?? []
          for (let i = msgs.length - 1; i >= 0; i--) {
            const m = msgs[i]
            const role = m?.info?.role ?? m?.role
            if (role !== "assistant") continue
            const info = m?.info ?? m ?? {}
            const parts = m?.parts ?? []
            const text = parts
              .filter((p) => p?.type === "text" && typeof p?.text === "string")
              .map((p) => p.text)
              .join("\n")
              .trim()
            summary = text
            handoffPayload = JSON.stringify({
              session_id: sessionID,
              message_id: info.id ?? m?.id ?? "",
              finish: info.finish ?? "",
              text,
              error_code: safeErrorCode(info.error),
            })
            break
          }
        } catch {}

        if (delegatedWorker && handoffPayload) {
          try {
            await $`printf '%s' ${handoffPayload} | o bind-event --json >/dev/null 2>&1 || true`
          } catch {}
        }

        const payload = JSON.stringify({
          hook_event_name: "Stop",
          cwd: directory,
          session_id: sessionID,
          last_assistant_message: summary,
        })
        const recoveryPayload = JSON.stringify({
          cwd: directory,
          session_id: sessionID,
        })
        // The idle event runs inside the exact o/tmux process tree, so the
        // helper can bind this OpenCode ID to that pane's stable Warp UUID.
        // Repeating this on later idle events is an idempotent refresh.
        try {
          await $`printf '%s' ${recoveryPayload} | warp-agent-recovery register-agent opencode >/dev/null 2>&1 || true`
        } catch {}
        // Bun shell interpolation quotes ${payload} safely; agent-done-notify
        // reads the JSON from stdin, sanitizes, caps, and delivers.
        await $`printf '%s' ${payload} | agent-done-notify --agent opencode >/dev/null 2>&1 || true`
      } catch {}
    },
  }
}

// V2 uses a native context and framed events; keep the existing lifecycle map.
export default {
  id: "orchestratormaxxing.notify",
  server: OrchestratormaxxingNotify,
  async setup(ctx) {
    const { spawn } = await import("node:child_process")
    // V2's Bun shell rejects the legacy redirect templates. Resolve only our
    // fixed helper calls into argv and pipe payloads through stdin, no shell.
    const $ = (strings, ...values) => {
      let command, args, payload = ""
      if (strings[0].startsWith("agent-tab-status ")) {
        command = "agent-tab-status"; args = [values[0]]
      } else if (strings[0].startsWith("warp-agent-event opencode ")) {
        command = "warp-agent-event"; args = ["opencode", values[0]]
      } else if (strings[0] === "printf '%s' ") {
        payload = String(values[0])
        if (strings[1].includes("| warp-agent-recovery register-agent opencode")) {
          command = "warp-agent-recovery"; args = ["register-agent", "opencode"]
        } else if (strings[1].includes("| agent-done-notify --agent opencode")) {
          command = "agent-done-notify"; args = ["--agent", "opencode"]
        } else if (strings[1].includes("| o bind-event --json")) {
          command = "o"; args = ["bind-event", "--json"]
        }
      }
      if (!command) return Promise.resolve()
      return new Promise((resolve) => {
        const child = spawn(command, args.map(String), { stdio: ["pipe", "ignore", "ignore"] })
        const timer = setTimeout(() => { child.kill(); resolve() }, 8000)
        const done = () => { clearTimeout(timer); resolve() }
        child.on("error", done); child.on("close", done)
        child.stdin.on("error", () => {})
        child.stdin.end(payload)
      })
    }
    const legacy = await OrchestratormaxxingNotify({
      directory: ctx.location.directory,
      $,
      client: { session: { messages: async ({ path }) => ({ data:
        (await ctx.session.context({ sessionID: path.id })).map((message) => ({
          info: { ...message, role: message.type }, parts: message.content ?? [],
        })),
      }) } },
    })
    const controller = new AbortController()
    void (async () => {
      try {
        for await (const event of ctx.event.subscribe({ signal: controller.signal })) {
          const type = event.type === "session.execution.failed" ? "session.error"
            : event.type === "form.created" ? "question.asked"
            : event.type === "form.replied" || event.type === "form.cancelled" ? "question.replied"
            : event.type
          const properties = event.type === "form.created" ? event.data?.form ?? {} : event.data ?? {}
          await legacy.event({ event: { ...event, type, properties } })
        }
      } catch {}
    })()
    return () => controller.abort()
  },
}
