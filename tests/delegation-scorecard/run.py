"""Root-authored scorecard contract: isolated registries, no live model calls."""
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
TOOL = Path(os.environ.get("SCORECARD_TOOL_UNDER_TEST", ROOT / "bin/delegate-ledger"))


class Scorecards(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)
        self.env = dict(os.environ, DELEGATE_SCORECARD_POLICY=str(self.base/"policy.json"),
                        HOME=str(self.base/"home"), ORCHESTRATORMAXXING_HARNESS_CHILD="1")
        self.call("init", "--id", "contract", "--registry", self.base/"registry")

    def tearDown(self): self.tmp.cleanup()

    def call(self, *args, rc=0, env=None):
        r = subprocess.run([sys.executable, str(TOOL), "scorecard", *map(str,args)],
                           env=env or self.env, capture_output=True, text=True, timeout=15)
        self.assertEqual(r.returncode, rc, r.stderr+r.stdout)
        return json.loads(r.stdout) if rc==0 and r.stdout.strip() else r

    def prepare(self, ident="p:task", name="run", kind="production", **budgets):
        run=self.base/name; run.mkdir(parents=True)
        for n in ("contract","brief"):
            (run/(n+".md")).write_text("Root-authored bounded acceptance\n")
            (run/(n+".md")).chmod(0o444)
        values={"wall-s":600,"root-s":60,"tokens":1000,"attempts":3,**budgets}
        args=["prepare","--run-dir",run,"--task-id",ident,"--class","bounded-code","--kind",kind]
        for k,v in values.items():args.extend(["--max-"+k,v])
        self.call(*args)
        return run

    def start(self,run,model="kimi-k2.7-code"):
        return self.call("start","--run-dir",run,"--lane","o","--model",model)["attempt"]

    def end(self,run,attempt,known=True,status="completed"):
        stream=run/(attempt+".jsonl")
        stream.write_text(json.dumps({"type":"step_finish","part":{"messageID":"m", "tokens":
            {"input":10,"output":5,"reasoning":0,"cache":{"read":2,"write":0}}}}) + "\n" if known else "")
        self.call("end","--attempt",attempt,"--status",status,"--stream",stream)

    def finalize(self,run,outcome="accepted",supervision=2,rewrite=0):
        (run/"gate.txt").write_text("Root verification result\n")
        (run/"output.md").write_text("Accepted artifact\n")
        self.call("finalize","--run-dir",run,"--outcome",outcome,"--root-supervision-s",supervision,
                  "--root-rewrite-s",rewrite,"--evidence",run/"gate.txt","--artifact",run/"output.md")

    def test_missing_malformed_and_tampered_inputs(self):
        r=self.call("check","--lane","o","--model","kimi-k2.7-code",rc=3)
        self.assertIn("scorecard required",r.stderr)
        run=self.prepare()
        self.start(run)
        p=run/"scorecard.json";p.chmod(0o644)
        self.call("check","--run-dir",run,"--lane","o","--model","kimi-k2.7-code",rc=3)
        c=json.loads(p.read_text());c["budgets"]["tokens"]=5000;p.write_text(json.dumps(c));p.chmod(0o444)
        r=self.call("check","--run-dir",run,"--lane","o","--model","kimi-k2.7-code",rc=3)
        self.assertIn("changed",r.stderr)

    def test_unknown_usage_is_not_zero_or_retry_headroom(self):
        run=self.prepare();a=self.start(run);self.end(run,a,known=False)
        self.call("start","--run-dir",run,"--lane","o","--model","kimi-k2.7-code",rc=3)
        self.finalize(run)
        report=self.call("report");case=report["tasks"][0]
        self.assertIsNone(case["tokens"])
        self.assertEqual(case["efficiency"],"unknown")
        self.assertIsNone(report["expenditure_per_accepted_deliverable"]["tokens"])

    def test_repairs_escalation_and_failures_count_once(self):
        run=self.prepare();a=self.start(run);self.end(run,a,status="infra")
        second=self.prepare(name="escalated");b=self.start(second,"glm-5.3");self.end(second,b)
        self.finalize(second,outcome="rejected",supervision=8,rewrite=12)
        r=self.call("report");self.assertEqual(r["enrolled"],1)
        self.assertEqual(r["outcomes"]["rejected"],1)
        self.assertEqual(r["tasks"][0]["retries"],1)
        self.assertEqual(r["tasks"][0]["tokens"],34)
        self.assertIsNone(r["expenditure_per_accepted_deliverable"]["tokens"])
        self.call("start","--run-dir",second,"--lane","o","--model","glm-5.3",rc=3)

    def test_abandoned_and_pending_remain_visible(self):
        run=self.prepare();self.start(run)
        self.assertEqual(self.call("report")["outcomes"]["pending"],1)
        (run/"scorecard.json").unlink()  # emergency cleanup must still work
        self.call("abandon","--run-dir",run)
        state=json.loads((self.base/"registry/state.json").read_text())
        self.assertEqual(next(iter(state["attempts"].values()))["status"],"abandoned")
        r=self.call("report");self.assertEqual(r["enrolled"],1)
        self.assertFalse(r["measurement_complete"])

    def test_frozen_cohort_first_twenty_and_whole_cost_numerator(self):
        internal=self.prepare("probe:internal",name="probe",kind="internal")
        self.end(internal,self.start(internal));self.finalize(internal)
        self.assertEqual(self.call("report")["enrolled"],0)
        for i in range(21):
            run=self.prepare(f"p:real-{i}",name=f"real-{i}")
            self.end(run,self.start(run))
            self.finalize(run,outcome="rejected" if i==0 else "accepted")
            if i==18:self.assertEqual(self.call("report")["status"],"incomplete")
        r=self.call("report");self.assertEqual(r["enrolled"],20)
        self.assertEqual(r["accepted"],19)
        self.assertEqual(r["status"],"sample_ready_for_review")
        self.assertEqual(r["total_expenditure_all_enrolled"]["tokens"],340)
        self.assertAlmostEqual(r["expenditure_per_accepted_deliverable"]["tokens"],340/19)
        self.assertNotIn("p:real-20",[c["task_id"] for c in r["tasks"]])
        self.assertEqual(r["sample_budget_result"],"inefficiency_observed")

    def test_budget_boundaries_and_conflicting_identity(self):
        run=self.prepare(**{"attempts":1,"tokens":17})
        self.end(run,self.start(run))
        self.call("start","--run-dir",run,"--lane","o","--model","kimi-k2.7-code",rc=3)
        self.finalize(run,supervision=60)
        self.assertEqual(self.call("report")["tasks"][0]["efficiency"],"pass")
        other=self.prepare("p:conflict",name="first")
        self.start(other)
        conflict=self.prepare("p:conflict",name="second",**{"root-s":61})
        self.call("start","--run-dir",conflict,"--lane","o","--model","kimi-k2.7-code",rc=3)

    def test_real_process_refused_before_spawn_and_missing_effort_refused(self):
        marker=self.base/"spawned"
        command=["run","--lane","codex","--model","fixture","--",sys.executable,"-c",f"open({str(marker)!r},'w').write('bad')"]
        self.call(*command,rc=3)
        self.assertFalse(marker.exists())
        run=self.prepare(kind="internal")
        self.call("run","--run-dir",run,"--lane","codex","--model","fixture","--",sys.executable,"-c","pass")
        (run/"gate.txt").write_text("gate")
        self.call("finalize","--run-dir",run,"--outcome","rejected","--evidence",run/"gate.txt",rc=2)


    def test_nonce_cannot_be_spoofed_and_unknown_effort_stays_unknown(self):
        run=self.prepare()
        env=dict(self.env,DELEGATE_SCORECARD_EXECUTING='1')
        self.call('start','--run-dir',run,'--lane','o','--model','fixture',env=env,rc=3)
        a=self.start(run)
        env=dict(self.env,DELEGATE_SCORECARD_ATTEMPT=a)
        self.call('start','--run-dir',run,'--lane','o','--model','wrong',env=env,rc=3)
        self.end(run,a);self.finalize(run,supervision='unknown')
        r=self.call('report');self.assertIsNone(r['tasks'][0]['root_s'])
        self.assertFalse(r['tasks'][0]['measurement_complete'])

    def test_provider_entrypoints_refuse_then_capture_official_cli_usage(self):
        stubs=self.base/'bin';stubs.mkdir();marker=self.base/'backend'
        body='''#!/usr/bin/env python3
import os,sys,json
from pathlib import Path
Path(os.environ['BACKEND_MARKER']).write_text('called')
if Path(sys.argv[0]).name=='codex':
 Path(sys.argv[sys.argv.index('-o')+1]).write_text('fixture answer')
 print(json.dumps({'type':'turn.completed','usage':{'input_tokens':12,'cached_input_tokens':4,'output_tokens':3}}))
else:
 print(json.dumps({'result':'fixture answer','is_error':False,'usage':{'input_tokens':6,'output_tokens':3,'cache_read_input_tokens':4,'cache_creation_input_tokens':2}}))
'''
        for name in ('codex','claude','vibe-tools','opencode'):
            (stubs/name).write_text(body);(stubs/name).chmod(0o755)
        env=dict(self.env,PATH=str(stubs)+':'+str(ROOT/'bin')+':'+os.environ['PATH'],BACKEND_MARKER=str(marker))
        for provider in ('openai','anthropic','xai'):
            r=subprocess.run([str(ROOT/'bin/provider-ask'),provider,'question'],env=env,input='',capture_output=True,text=True,timeout=8)
            self.assertEqual(r.returncode,3,r.stderr);self.assertFalse(marker.exists())
        for provider in ('openai','anthropic'):
            run=self.prepare('p:'+provider,name=provider)
            r=subprocess.run([str(ROOT/'bin/provider-ask'),provider,'question'],env=dict(env,DELEGATE_RUN_DIR=str(run)),input='',capture_output=True,text=True,timeout=8)
            self.assertEqual(r.returncode,0,r.stderr);self.assertEqual(r.stdout,'fixture answer'+ ('\n' if provider=='anthropic' else ''))
            self.finalize(run)
        r=self.call('report');self.assertEqual([c['tokens'] for c in r['tasks']],[15,15])
        # The internal compat/occ surfaces also refuse before the binary starts.
        marker.unlink()
        for command in ([str(ROOT/'bin/occ'),'--agent','fixture','task'],[str(ROOT/'bin/opencode-compat'),'run','--model','ollama-cloud/fixture','task']):
            r=subprocess.run(command,env=dict(env,OPENCODE_BIN=str(stubs/'opencode')),input='',capture_output=True,text=True,timeout=8)
            self.assertNotEqual(r.returncode,0,r.stderr);self.assertFalse(marker.exists())

    def test_anthropic_lane_is_isolated_and_effort_is_scoped(self):
        stubs=self.base/'bin';stubs.mkdir();seen=self.base/'argv.json'
        body='''#!/usr/bin/env python3
import json,os,sys
from pathlib import Path
Path(os.environ['BACKEND_ARGV']).write_text(json.dumps(sys.argv))
if Path(sys.argv[0]).name=='codex':
 Path(sys.argv[sys.argv.index('-o')+1]).write_text('fixture answer')
elif 'json' in sys.argv:
 print(json.dumps({'result':'fixture answer','is_error':False,'usage':{'input_tokens':6,'output_tokens':3,'cache_read_input_tokens':4,'cache_creation_input_tokens':2}}))
else:
 print('fixture answer')
'''
        for name in ('codex','claude'):
            (stubs/name).write_text(body);(stubs/name).chmod(0o755)
        admitted=dict(self.env,PATH=str(stubs)+':'+str(ROOT/'bin')+':'+os.environ['PATH'],BACKEND_ARGV=str(seen))
        for inherited in ('EFFORT','MODEL'):admitted.pop(inherited,None)
        unmanaged=dict(admitted,DELEGATE_SCORECARD_POLICY=str(self.base/'absent.json'))
        managed=dict(admitted,DELEGATE_RUN_DIR=str(self.prepare()))
        def ask(env,*args,rc=0):
            seen.unlink(missing_ok=True)
            r=subprocess.run([str(ROOT/'bin/provider-ask'),*args],env=env,input='',capture_output=True,text=True,timeout=8)
            self.assertEqual(r.returncode,rc,r.stderr)
            return r,json.loads(seen.read_text()) if seen.exists() else None
        value=lambda argv,flag:argv[argv.index(flag)+1]
        # --tools "" alone also drops ToolSearch, and then every connected MCP tool loads
        # upfront. Both output paths must shut out MCP servers, CLAUDE.md and the browser.
        for env in (unmanaged,managed):
            _,argv=ask(env,'anthropic','question')
            self.assertEqual(value(argv,'--tools'),'')
            self.assertIn('--safe-mode',argv);self.assertIn('--no-chrome',argv)
            self.assertIn('--effort',argv);self.assertEqual(value(argv,'--effort'),'medium')
        _,argv=ask(dict(unmanaged,EFFORT='low',MODEL='opus'),'anthropic','question')
        self.assertEqual((value(argv,'--effort'),value(argv,'--model')),('low','opus'))
        _,argv=ask(dict(unmanaged,EFFORT='low'),'anthropic','--effort','high','question')
        self.assertEqual(value(argv,'--effort'),'high')
        # A bad level is refused before admission (which would return 3) and before any spawn.
        r,argv=ask(admitted,'anthropic','--effort','bogus','question',rc=1)
        self.assertIn('invalid effort',r.stderr);self.assertIsNone(argv)
        # The other lanes ignore a stray EFFORT.
        _,argv=ask(dict(unmanaged,EFFORT='bogus'),'openai','question')
        self.assertIsNotNone(argv)

    def test_real_loopback_oll_and_council_admission_usage(self):
        import contextlib,io,runpy,threading
        from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
        from unittest.mock import patch
        calls=[]
        class Handler(BaseHTTPRequestHandler):
            def log_message(self,*args): pass
            def do_POST(self):
                calls.append(json.loads(self.rfile.read(int(self.headers['Content-Length']))))
                payload=json.dumps({'choices':[{'message':{'content':'OK'}}],'usage':{'prompt_tokens':10,'completion_tokens':2,'total_tokens':12}}).encode()
                self.send_response(200);self.end_headers();self.wfile.write(payload)
        server=ThreadingHTTPServer(('127.0.0.1',0),Handler)
        thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        auth=self.base/'auth.json';auth.write_text(json.dumps({'ollama-cloud':{'key':'fixture'}}))
        try:
            for tool in ('oll','oll-council'):
                m=runpy.run_path(str(ROOT/'bin'/tool));g=m['main'].__globals__
                g['URL']=f'http://127.0.0.1:{server.server_port}';g['AUTH_JSON']=str(auth)
                if tool=='oll':g['model_dispatch_status']=lambda model:'available'
                args=[tool,'task','--model','deepseek-v4.1-flash'] if tool=='oll' else [tool,'task','--models','deepseek-v4.1-flash,glm-5.3']
                with patch.dict(os.environ,self.env,clear=True),patch.object(sys,'argv',args),patch.object(sys,'stdin',io.StringIO('')),contextlib.redirect_stdout(io.StringIO()),contextlib.redirect_stderr(io.StringIO()):
                    try:rc=m['main']()
                    except SystemExit as e:rc=e.code
                self.assertEqual(rc,3);self.assertFalse(calls)
                run=self.prepare('p:'+tool,name=tool,attempts=2)
                # A panel predeclares both first-pass attempts, not two repairs.
                if tool=='oll-council':
                    p=run/'scorecard.json';p.chmod(0o644);c=json.loads(p.read_text());c['budgets']['planned_attempts']=2;p.write_text(json.dumps(c));p.chmod(0o444)
                with patch.dict(os.environ,dict(self.env,DELEGATE_RUN_DIR=str(run)),clear=True),patch.object(sys,'argv',args),patch.object(sys,'stdin',io.StringIO('')),contextlib.redirect_stdout(io.StringIO()),contextlib.redirect_stderr(io.StringIO()):
                    m['main']()
                self.finalize(run)
                calls.clear()
            cases=self.call('report')['tasks'];self.assertEqual([c['tokens'] for c in cases],[12,24])
            self.assertEqual([c['attempts'] for c in cases],[1,2])
        finally:server.shutdown();server.server_close();thread.join()

    def test_wall_timeout_real_process_cleanup_and_abandonment(self):
        import time
        run=self.prepare(**{'wall-s':1})
        pidfile=self.base/'child.pid'
        script="import os,time;open("+repr(str(pidfile))+",'w').write(str(os.getpid()));time.sleep(20)"
        r=subprocess.run([str(TOOL),'scorecard','run','--run-dir',str(run),'--lane','codex','--model','fixture','--',sys.executable,'-c',script],env=self.env,capture_output=True,text=True,timeout=6)
        self.assertEqual(r.returncode,124,r.stderr)
        pid=int(pidfile.read_text())
        with self.assertRaises(ProcessLookupError):os.kill(pid,0)
        state=json.loads((self.base/'registry/state.json').read_text())
        self.assertEqual(next(iter(state['attempts'].values()))['status'],'abandoned')
        self.call('start','--run-dir',run,'--lane','codex','--model','fixture',rc=3)

    def test_concurrent_admission_is_one_task_with_no_lost_attempts(self):
        run=self.prepare(attempts=3)
        cmd=[str(TOOL),'scorecard','start','--run-dir',str(run),'--lane','o','--model','fixture']
        ps=[subprocess.Popen(cmd,env=self.env,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True) for _ in range(3)]
        ids=[]
        for p in ps:
            out,err=p.communicate(timeout=5);self.assertEqual(p.returncode,0,err);ids.append(json.loads(out)['attempt'])
        self.assertEqual(len(set(ids)),3)
        self.assertEqual(self.call('report')['enrolled'],1)
        self.assertEqual(self.call('report')['tasks'][0]['attempts'],3)
        self.call('start','--run-dir',run,'--lane','o','--model','fixture',rc=3)


if __name__=="__main__":unittest.main()
