#!/usr/bin/env bash
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
cd "$ROOT"

python3 - <<'PY'
import json
import re
from pathlib import Path
import runpy
import subprocess

oll = runpy.run_path('bin/oll')
flash = 'deepseek-v4.1-flash:1214'
ember = 'opencode-go/muse-ember-1.1'
for profile in ('volume', 'general', 'reasoning', 'bounded-code', 'long-context', 'long-horizon'):
    result = json.loads(subprocess.check_output(['bin/oll', '--route-profile', profile, '--json']))
    agent, model = ('ember-coder', ember) if profile in ('volume','general') else ('deepseekv4-coder', flash)
    assert result == dict(profile=profile, agent=agent, model=model), result
assert oll['resolve_stateful_agent']('kimi-k3-coder') == oll['resolve_stateful_route']('long-horizon')
assert oll['select_model']() == ember
assert oll['select_model'](reasoning=True) == flash
assert oll['select_model']('other') == 'other'
assert set(oll['STATEFUL_ROUTES']) == set(oll['ROLE_USAGE_CEILING'])
for name in ('kimiplan', 'oplanner', 'plan', 'oplan', 'planning'):
    for argv in (['bin/oll', '--route-agent', name],
                 ['bin/task-plan', 'fake', '--planner', name],
                 ['bash', '-c', 'source shell/opencode-o.sh; o delegate test --agent "$1" --run-dir . --json', 'test', name]):
        p = subprocess.run(argv, capture_output=True, text=True)
        assert p.returncode == 2, (argv, p.stderr)
        if argv[0] == 'bash':
            assert 'invalid_route' in p.stdout and 'Codex' in p.stdout and 'Claude' in p.stdout
    for args in (['--agent', name], ['--role', name]):
        p = subprocess.run(['bash','-c', 'source shell/opencode-o.sh; o "$@" --attach --detach',
                            'test', *args], capture_output=True, text=True)
        assert p.returncode == 2 and 'Codex or Claude' in p.stderr, (args, p.stderr)
    p = subprocess.run(['bash','-c', 'source shell/opencode-o.sh; _o_run_turn --agent "$1"',
                        'test', name], capture_output=True, text=True)
    assert p.returncode == 2 and 'Codex or Claude' in p.stderr
assert subprocess.run(['bin/oll', '--route-profile', 'planning'], capture_output=True).returncode == 2
for p in ('agents/kimiplan.md', 'agents/oplanner.md', 'commands/kimiplan.md', 'commands/oplan.md'):
    assert not (Path('opencode') / p).exists()
for name in ('kimiplandeepseekprobuild', 'kimiplanglmbuild'):
    assert not (Path('plugins/orchestratormaxxing/skills') / name).exists()
    assert not (Path('.claude/commands') / (name + '.md')).exists()
    assert name not in Path('skills/external-stack.json').read_text()
for f in ('knowledge/provider-routing.md', '.claude/agents/ollama-worker.md', '.codex/agents/ollama-worker.toml'):
    text = Path(f).read_text()
    assert ember in text and re.search(r'long-horizon.*deepseek-v4\.1-flash:1214|deepseek-v4\.1-flash:1214.*long-horizon', text, re.I), f
for f in ('.claude/commands/cheap-delegate.md','plugins/orchestratormaxxing/skills/cheap-delegate/SKILL.md'):
    text = Path(f).read_text()
    assert '--profile long-horizon' in text and '--profile planning' not in text
    assert flash in text and 'astraplan' in text and 'fableplan' in text
PY
printf 'worker routing and planner retirement: PASS\n'
