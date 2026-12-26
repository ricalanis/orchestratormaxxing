import assert from 'node:assert/strict'
const {default:notify} = await import(`${process.argv[2]}/opencode/plugins/orchestratormaxxing-notify.js`)
let drained=false
const framed = [
  {type:'session.status',data:{sessionID:'ses_native',status:{type:'busy'}}},
  {type:'form.created',data:{form:{sessionID:'ses_native'}}},
  {type:'session.idle',data:{sessionID:'ses_native'}},
]
const unload=await notify.setup({location:{directory:'/tmp'},session:{context:async()=>[{type:'assistant',id:'msg_native',finish:'stop',content:[{type:'text',text:'NATIVE_DONE'}]}]},event:{async *subscribe(){for(const event of framed) yield event;drained=true}}})
try {
 for(let n=0;n<100 && !drained;n++) await new Promise(resolve=>setTimeout(resolve,20))
 assert(drained)
} finally {unload()}
