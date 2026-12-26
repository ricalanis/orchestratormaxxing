"""Exercise human clipboard and mouse events through a private real tmux PTY."""
import base64
import fcntl
import os
from pathlib import Path
import pty
import re
import select
import shlex
import shutil
import signal
import struct
import subprocess
import sys
import tempfile
import termios
import time


FIXTURE = r'''
import os, pathlib, sys, time, tty
mode, dest = sys.argv[1:]
tty.setraw(0)
while not pathlib.Path(dest + '.go').exists():
    time.sleep(.01)
os.write(1, b''.join(f'history-{i:03d}\r\n'.encode() for i in range(200)))
if mode != 'normal':
    os.write(1, b'\x1b[?1049h')
os.write(1, b'\x1b[2J\x1b[HCOPY-ME-abcdef\r\nSECOND-LINE-xyz\r\nINPUT>')
os.write(1, b'\x1b[?2004h')
if mode == 'mouse':
    os.write(1, b'\x1b[?1002h\x1b[?1006h')
with open(dest, 'ab', buffering=0) as log:
    while True:
        data = os.read(0, 65536)
        if not data:
            break
        log.write(data)
'''

PASTE = b'\x1b[200~' + 'línea one\nline two\n'.encode() + b'\x02z\x1b[201~'
OSC52 = re.compile(rb'\x1b\]52;[^;]*;([A-Za-z0-9+/=]+)(?:\x07|\x1b\\)')


def require(condition, message):
    if not condition:
        raise AssertionError(message)


def eventually(predicate, message):
    deadline = time.monotonic() + 4
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(.02)
    raise AssertionError(message)


with tempfile.TemporaryDirectory(prefix='ac-') as directory:
    root = Path(directory)
    fixture = root / 'fixture.py'
    fixture.write_text(FIXTURE)
    env = os.environ.copy()
    env.update(TMUX_TMPDIR=directory, TERM='xterm-256color')
    for name in ('TMUX', 'TMUX_PANE', 'TERM_PROGRAM'):
        env.pop(name, None)
    tmux = [shutil.which('tmux'), '-L', 'ac']
    children = []
    sessions = []

    def tm(*arguments, **kwargs):
        result = subprocess.run(tmux + list(arguments), env=env, capture_output=True, **kwargs)
        require(result.returncode == 0, f'tmux {arguments}: {result.stderr.decode(errors="replace")}')
        return result.stdout

    def drain(fd, seconds=.1):
        data = bytearray()
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            if select.select([fd], [], [], .01)[0]:
                try:
                    chunk = os.read(fd, 1_048_576)
                except OSError:
                    break
                if not chunk:
                    break
                data.extend(chunk)
        return bytes(data)

    def state(pane, field):
        return tm('display-message', '-p', '-t', pane, '#{' + field + '}').decode().strip()

    def read(log):
        return log.read_bytes() if log.exists() else b''

    def input_bytes(fd, data):
        os.write(fd, data)
        return drain(fd)

    def assert_paste(fd, pane, log, label):
        before = read(log)
        input_bytes(fd, PASTE)
        eventually(lambda: read(log)[len(before):] == PASTE, f'{label}: paste lost, altered or submitted: {read(log)[len(before):]!r}')
        require(state(pane, 'pane_in_mode') == '0', f'{label}: paste left pane frozen in copy-mode')

    try:
        tm('-f', str(Path(sys.argv[1]).resolve()), 'new-session', '-d', '-s', 'keeper', 'sleep 120')
        sessions.append('keeper')
        tm('set-option', '-g', 'status', 'off')
        tm('set-option', '-s', 'escape-time', '10')
        copied = root / 'copy-command'
        tm('set-option', '-s', 'copy-command', 'cat > ' + shlex.quote(str(copied)))
        # Keep synthetic keyboard sequences out of tmux's timing-based paste
        # heuristic. Real bracketed paste still traverses its native event path.
        tm('set-option', '-g', 'assume-paste-time', '0')
        for keys in ('emacs', 'vi'):
            for mode in ('normal', 'alternate', 'mouse'):
                label = f'{keys}/{mode}'
                session = keys + '-' + mode
                log = root / session
                pane = tm('new-session', '-d', '-P', '-F', '#{pane_id}', '-x', '100', '-y', '30', '-s', session,
                          shlex.join([sys.executable, str(fixture), mode, str(log)])).decode().strip()
                sessions.append(session)
                tm('set-option', '-w', '-t', pane, 'mode-keys', keys)
                pid, fd = pty.fork()
                if pid == 0:
                    fcntl.ioctl(0, termios.TIOCSWINSZ, struct.pack('HHHH', 30, 100, 0, 0))
                    os.execvpe(tmux[0], tmux + ['attach-session', '-t', '=' + session], env)
                children.append((pid, fd))
                eventually(lambda: state(pane, 'session_attached') == '1' and state(pane, 'pane_width') == '100', f'{label}: client not attached')
                Path(str(log) + '.go').touch()
                eventually(lambda: b'INPUT>' in tm('capture-pane', '-p', '-t', pane), f'{label}: fixture not rendered')
                drain(fd)
                require(state(pane, 'mouse_any_flag') == ('1' if mode == 'mouse' else '0'), f'{label}: mouse fixture mode incorrect')

                assert_paste(fd, pane, log, label + '/live')
                if mode == 'mouse':
                    # Preserve native app scrolling and selection. Apps which
                    # own their mouse continue receiving the original events.
                    before = read(log)
                    wheel = b'\x1b[<64;5;3M\x1b[<65;5;3M'
                    input_bytes(fd, wheel)
                    eventually(lambda: read(log)[len(before):] == wheel, f'{label}: native wheel events stolen')
                    require(state(pane, 'pane_in_mode') == '0', f'{label}: wheel unexpectedly entered tmux history')
                    before = read(log)
                    drag = (b'\x1b[<0;1;1M', b'\x1b[<32;8;1M', b'\x1b[<0;8;1m')
                    for event in drag:
                        input_bytes(fd, event)
                    eventually(lambda: read(log)[len(before):] == b''.join(drag), f'{label}: native drag changed')
                    # Explicit tmux copy-mode must still select this viewport.
                    input_bytes(fd, b'\x02[')
                else:
                    # A wheel-up enters durable tmux history. Going back down
                    # restores the live view; no application receives wheel keys.
                    before = read(log)
                    input_bytes(fd, b'\x1b[<64;5;3M')
                    require(state(pane, 'pane_in_mode') == '1', f'{label}: wheel did not enter copy-mode')
                    first = int(state(pane, 'scroll_position'))
                    if mode == 'normal':
                        require(first == 5, f'{label}: wheel-up moved {first} lines instead of 5')
                        input_bytes(fd, b'\x1b[<64;5;3M')
                        require(int(state(pane, 'scroll_position')) == first + 5, f'{label}: copy-mode wheel-up broken')
                        input_bytes(fd, b'\x1b[<65;5;3M')
                        require(int(state(pane, 'scroll_position')) == first, f'{label}: copy-mode wheel-down broken')
                    require(read(log) == before, f'{label}: history scrolling leaked to input')
                    # prefix+] pastes tmux's own buffer and must leave history.
                    tm('set-buffer', 'buffer paste')
                    before = read(log)
                    input_bytes(fd, b'\x02]')
                    expected = b'\x1b[200~buffer paste\x1b[201~'
                    eventually(lambda: read(log)[len(before):] == expected, f'{label}: history paste altered input')
                    require(state(pane, 'pane_in_mode') == '0', f'{label}: history paste left frozen viewport')
                    assert_paste(fd, pane, log, label + '/after-wheel')

                # The first copy must replace a deliberately stale buffer, and
                # the actual mouse-copy operation must emit exact OSC52 bytes.
                tm('set-buffer', 'stale clipboard')
                input_bytes(fd, b'\x1b[<0;1;1M')
                input_bytes(fd, b'\x1b[<32;8;1M')
                require(state(pane, 'pane_in_mode') == '1', f'{label}: mouse drag did not start text selection')
                wire = input_bytes(fd, b'\x1b[<0;8;1m')
                expected_copy = b'COPY-ME-' if keys == 'vi' else b'COPY-ME'
                eventually(lambda: tm('save-buffer', '-') == expected_copy, f'{label}: mouse copy left stale or incorrect bytes')
                eventually(lambda: read(copied) == expected_copy, f'{label}: user copy-command was bypassed')
                decoded = [base64.b64decode(match, validate=True) for match in OSC52.findall(wire)]
                require(expected_copy in decoded, f'{label}: mouse copy never reached external clipboard')
                require(state(pane, 'pane_in_mode') == '0', f'{label}: release did not return to input')

                # Bound navigation and search retain priority over the fallback.
                input_bytes(fd, b'\x02[')
                before = read(log)
                input_bytes(fd, b'\x1b[A')
                require(state(pane, 'pane_in_mode') == '1' and read(log) == before, f'{label}: arrow key escaped copy-mode')
                input_bytes(fd, b'/' if keys == 'vi' else b'\x12')
                input_bytes(fd, b'COPY-ME\r')
                require(state(pane, 'pane_in_mode') == '1' and read(log) == before, f'{label}: search leaked into application')
                # Keep tmux's native search and mode bindings. Terminal Paste
                # is supported after leaving copy-mode, not by stealing Any.
                input_bytes(fd, b'q')
                eventually(lambda: state(pane, 'pane_in_mode') == '0', f'{label}: q did not leave copy-mode')
                assert_paste(fd, pane, log, label + '/after-search')

                # Existing prefix+] paste must also unfreeze the viewport.
                tm('set-buffer', 'buffer paste')
                input_bytes(fd, b'\x02[')
                before = read(log)
                input_bytes(fd, b'\x02]')
                expected = b'\x1b[200~buffer paste\x1b[201~'
                eventually(lambda: read(log)[len(before):] == expected, f'{label}: prefix paste altered input')
                require(state(pane, 'pane_in_mode') == '0', f'{label}: prefix paste left frozen viewport')
                if keys == 'emacs' and mode == 'normal':
                    # Mouse coordinates select the pane under the pointer.
                    # Scrolling an inactive pane must not steal keyboard input.
                    other_log = root / 'other-pane'
                    other = tm('split-window', '-h', '-d', '-P', '-F', '#{pane_id}', '-t', pane,
                               shlex.join([sys.executable, str(fixture), 'alternate', str(other_log)])).decode().strip()
                    Path(str(other_log) + '.go').touch()
                    eventually(lambda: b'INPUT>' in tm('capture-pane', '-p', '-t', other), 'second pane not rendered')
                    drain(fd)
                    x = int(state(other, 'pane_left')) + 1
                    before = read(log)
                    for event in (f'\x1b[<0;{x};1M', f'\x1b[<32;{x + 7};1M', f'\x1b[<0;{x + 7};1m'):
                        input_bytes(fd, event.encode())
                    require(tm('save-buffer', '-') == b'COPY-ME', 'alternate-screen selection targeted wrong pane')
                    require(read(log) == before and not read(other_log), 'selection leaked into a pane')
                    tm('select-pane', '-t', pane)
                    input_bytes(fd, f'\x1b[<64;{x};3M'.encode())
                    require(state(other, 'pane_in_mode') == '1' and state(pane, 'pane_in_mode') == '0', 'wheel scrolled wrong pane')
                    require(state(pane, 'pane_active') == '1', 'wheel stole keyboard focus')
                    assert_paste(fd, pane, log, label + '/inactive-pane-wheel')
                print(f'agent-clipboard: {label} PASS', flush=True)
                tm('detach-client', '-s', '=' + session)
    finally:
        # Never kill a shared server; close only sessions born in this contract.
        for session in reversed(sessions):
            subprocess.run(tmux + ['kill-session', '-t', '=' + session], env=env, capture_output=True)
        for pid, fd in children:
            os.close(fd)
            try:
                done, _ = os.waitpid(pid, os.WNOHANG)
                if not done:
                    os.kill(pid, signal.SIGTERM)
                    deadline = time.monotonic() + 1
                    while time.monotonic() < deadline:
                        done, _ = os.waitpid(pid, os.WNOHANG)
                        if done:
                            break
                        time.sleep(.02)
                    if not done:
                        os.kill(pid, signal.SIGKILL)
                        os.waitpid(pid, 0)
            except ProcessLookupError:
                pass

print('agent-clipboard contract: PASS')
