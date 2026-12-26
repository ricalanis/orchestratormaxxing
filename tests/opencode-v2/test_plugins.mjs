import assert from 'node:assert/strict'
const root = process.argv[2]
const { default: guard } = await import(`${root}/opencode/plugins/orchestratormaxxing-guard.js`)
const hooks = {}
await guard.setup({ tool: { hook: async (name, fn) => { hooks[name] = fn } } })
assert.equal(guard.id, 'orchestratormaxxing.guard')
await hooks['execute.before']({tool:'shell',input:{command:'pwd'}})
await assert.rejects(hooks['execute.before']({tool:'shell',input:{command:'sudo rm file.txt'}}), /agent-guard/)
const output = {tool:'write',input:{path:'app.js',content:'eval(userInput)'},status:'completed',result:{content:[{type:'text',text:'saved'}]}}
await hooks['execute.after'](output)
assert(output.result.content.some(c=>c.text?.includes('Security guidance')))
const patch = {tool:'patch',input:{patchText:'*** Begin Patch\n*** Add File: app.js\n+eval(userInput)\n*** End Patch'},status:'completed',result:{content:[]}}
await hooks['execute.after'](patch)
assert(patch.result.content.some(c=>c.text?.includes('Security guidance')))
const { default: notify } = await import(`${root}/opencode/plugins/orchestratormaxxing-notify.js`)
assert.equal(notify.id,'orchestratormaxxing.notify')
let aborted = false
const cleanup = await notify.setup({location:{directory:'/tmp'},session:{context:async()=>[]},event:{async *subscribe({signal}) {signal.addEventListener('abort',()=>{aborted=true})}}})
cleanup()
assert(aborted)
console.log('PASS native v2 guard: real subprocess deny + post-write guidance; notify cleanup')
// Private sinks are installed before the child Bun process starts.
import { mkdtempSync, writeFileSync, readFileSync, rmSync } from 'node:fs'
import { tmpdir } from 'node:os'
import { execFileSync } from 'node:child_process'
const temp = mkdtempSync(`${tmpdir()}/cmaxxing-v2-events-`)
const log = `${temp}/events.jsonl`
for (const command of ['agent-tab-status','warp-agent-event','warp-agent-recovery','agent-done-notify']) {
  writeFileSync(`${temp}/${command}`, `#!/usr/bin/env python3\nimport json,sys\nfrom pathlib import Path\nwith open(${JSON.stringify(log)},'a') as f: f.write(json.dumps({'tool':Path(sys.argv[0]).name,'args':sys.argv[1:],'stdin':sys.stdin.read() if Path(sys.argv[0]).name in ('warp-agent-recovery','agent-done-notify') else ''})+'\\n')\n`, {mode:0o755})
}
try {
  execFileSync(process.execPath,[`${root}/tests/opencode-v2/event-worker.mjs`,root],{env:{...process.env,PATH:`${temp}:${process.env.PATH}`,ORCHESTRATORMAXXING_O_DELEGATED:'0'},timeout:5000})
  const calls=readFileSync(log,'utf8').trim().split('\n').map(JSON.parse)
  const notifications=calls.filter(c=>c.tool==='agent-done-notify').map(c=>JSON.parse(c.stdin))
  assert(notifications.some(c=>c.hook_event_name==='Notification' && c.session_id==='ses_native'))
  assert(notifications.some(c=>c.hook_event_name==='Stop' && c.last_assistant_message==='NATIVE_DONE'))
  assert(calls.some(c=>c.tool==='warp-agent-event' && c.args[1]==='prompt_submit'))
  console.log('PASS framed v2 busy/form/idle events and native message summary via private subprocess sinks')
} finally {rmSync(temp,{recursive:true,force:true})}
