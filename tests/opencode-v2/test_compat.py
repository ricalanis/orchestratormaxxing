import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

root = Path(sys.argv[1])
with tempfile.TemporaryDirectory() as tmp:
    base = Path(tmp)
    fake = base / 'opencode'
    fake.write_text('''#!/usr/bin/env python3
import json,os,sys,time
args=sys.argv[1:]
if args == ['--version']:
 print('opencode v2.0.26');sys.exit(0)
mode=os.environ.get('CASE','ok')
sid='ses_contract';mid='msg_contract'
if args[:2]==['session','export']:
 print(json.dumps({'info':{'id':'ses_wrong' if mode=='wrong-session' else sid},'messages':[{'type':'assistant','id':'msg_old' if mode=='stale' else mid,'finish':'stop','tokens':{'input':10,'output':2,'cache':{'read':4,'write':0}},'time':{} if mode in ('unfinished','forged-finish') else {'completed':1},'error':{'type':'provider'} if mode=='error' else None}]}));sys.exit(0)
assert '--pure' not in args and '--standalone' in args
assert args[args.index('--model')+1]=='ollama-cloud/kimi-k2.7-code'
assert args[args.index('--agent')+1]=='kimi-coder'
for kind,part in [('step_start',{'type':'step-start'}),('text',{'type':'text','text':'OK'})]:
 part.update(sessionID=sid,messageID=mid)
 print(json.dumps({'type':kind,'sessionID':'ses_other' if mode=='mixed' and kind=='text' else sid,'part':part}),flush=True)
if mode=='slow':
 print(json.dumps({'type':'tool_use','sessionID':sid,'part':{'tool':'read','state':{'status':'completed'}}}),flush=True)
 deadline=time.monotonic()+10
 while not os.path.exists(os.environ['RELEASE']) and time.monotonic()<deadline: time.sleep(.05)
if mode=='forged-finish':
 print(json.dumps({'type':'step_finish','sessionID':sid,'part':{'messageID':mid,'reason':'stop'}}),flush=True)
''')
    fake.chmod(0o755)
    cfg = base / 'opencode.json'
    cfg.write_text(json.dumps({'agent': {'kimi-coder': {'model': 'ollama-cloud/kimi-k2.7-code'}}}))
    env = dict(os.environ, OPENCODE_BIN=str(fake), OPENCODE_CONFIG=str(cfg))
    command = [os.environ.get('COMPAT_UNDER_TEST', str(root / 'bin/opencode-compat')), 'run', '--pure', '--format', 'json', '--auto', '--agent', 'kimi-coder', 'PROMPT']
    good = subprocess.run(command, env=env, capture_output=True, text=True)
    assert good.returncode == 0, good.stderr
    rows = [json.loads(x) for x in good.stdout.splitlines()]
    usage=[r for r in rows if r['type']=='scorecard_usage'];assert len(usage)==1 and len(usage[0]['messages'])==1 and usage[0]['messages'][0]['id']=='msg_contract',rows
    assert rows[-1]['type'] == 'step_finish' and rows[-1]['part']['reason'] == 'stop'
    for case in ('wrong-session', 'stale', 'unfinished', 'error', 'mixed'):
        result = subprocess.run(command, env=dict(env, CASE=case), capture_output=True, text=True)
        assert result.returncode == 65, (case, result.stderr)
        assert 'step_finish' not in result.stdout
    import select
    release = base / 'release'
    child = subprocess.Popen(command, env=dict(env, CASE='slow', RELEASE=str(release)),
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    try:
        ready, _, _ = select.select([child.stdout], [], [], 2)
        assert ready and child.poll() is None, 'v2 progress buffered until child exit'
        first = child.stdout.readline()
        assert json.loads(first)['type'] != 'step_finish', first
        release.touch()
        rest = child.stdout.read()
        err = child.stderr.read()
        assert child.wait(timeout=5) == 0, err
        assert b'tool_use' in rest and b'step_finish' in rest, rest
    finally:
        release.touch()
        if child.poll() is None:
            child.kill()
        child.wait()
    forged = subprocess.run(command, env=dict(env, CASE='forged-finish'), capture_output=True, text=True)
    assert forged.returncode == 65 and 'step_finish' not in forged.stdout, forged.stdout
    print('PASS v2 live stream, argv, model pin, export-proven finish, six false-success refusals')
