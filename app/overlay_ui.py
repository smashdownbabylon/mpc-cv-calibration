#!/usr/bin/env python3
"""Overlay coordinator: the CV Calibration app on a hardware overlay plane ABOVE the running MPC application.

  overlay_ui.py SESSION_DIR

Started by the tile in its own unit (cvcal-ui) and then stays resident: hidden between uses, shown at once when the
tile writes "show" to SESSION_DIR/ui.fifo. MPC keeps running underneath the whole time.
 - Screen: overlay_owner borrows MPC's display file and shows our buffer on a free overlay plane (SHOW/HIDE are the
   only display commits). It exits the moment MPC exits; the next "show" starts a new one for the new MPC.
 - Touch: touch_helper holds an exclusive grab on the touchscreen while the app is shown, so MPC gets no touches.
   Hardware buttons and the wheel still go to MPC.
 - Exit hides the app. The app never restarts MPC: its hooks (correction, audio tap; the wheel through Hooky input) are
   loaded by Hooky (github.com/smashdownbabylon/hooky, one tap on the Hooky tile = one MPC restart for every hook). If an output's correction is
   on, or Go live is asked for, while they are missing here, the app says to tap Hooky.
 - Hides by itself after IDLE seconds without a touch, so the touchscreen can never stay taken by mistake."""
import os, select, signal, socket, subprocess, sys, time
from pathlib import Path
ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
from native_app import NativeApp
from frame_ipc import send_frame
from touch_bridge import TouchBridge
from calibration_frame import logical_frame
import display as nup   # present_patch / rotate_for_display / use_saved_touch_mapping

IDLE = int(os.environ.get('CVCAL_IDLE', '900'))
HOOK = 'cv_correct_hook2.so'; TAP = 'audio_tap.so'
RING = Path('/run/cv-correct/audio.ring'); WRING = Path('/run/cv-correct/wheel.ring')
INPUT = 'hooky_input.so'   # Hooky's input hook: puts the data wheel's steps in our wheel ring
STOP = False
def _stop(sig, frame):
    global STOP; STOP = True
for _s in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP): signal.signal(_s, _stop)

def mpc_pid():
    if os.environ.get('CVCAL_TEST_MPC_PID'): return int(os.environ['CVCAL_TEST_MPC_PID'])   # host tests only
    found = []
    for name in os.listdir('/proc'):
        if name.isdigit():
            try:
                if os.readlink(f'/proc/{name}/exe') == '/usr/bin/MPC': found.append(int(name))
            except OSError: pass
    return found[0] if len(found) == 1 else None

def loaded(pid, lib=HOOK):
    try: return lib in Path(f'/proc/{pid}/maps').read_text()
    except OSError: return False
def hook_loaded(pid): return loaded(pid, HOOK)
def wheel_loaded(pid): return loaded(pid, INPUT)

def cv1_route(d, pid):
    """MPC's CV1 MIDI descriptor: its one midiC0D0 output on subdevice 1 or None."""
    found = []
    for name in os.listdir(f'/proc/{pid}/fd'):
        try:
            if os.readlink(f'/proc/{pid}/fd/{name}') != '/dev/snd/midiC0D0': continue
        except OSError: continue
        r = subprocess.run([str(d / 'midi_fd_info'), str(pid), name], capture_output=True, text=True, timeout=3)
        if r.stdout.strip() == 'card=0 device=0 subdevice=1 stream=0': found.append(int(name))
    return found[0] if len(found) == 1 else None

class Screen:
    """One overlay_owner, bound to one MPC process."""
    def __init__(self, d, pid, err):
        self.pid = pid; self.count = 0
        self.sock, child = socket.socketpair(socket.AF_UNIX, socket.SOCK_DGRAM); self.sock.settimeout(10)
        self.proc = subprocess.Popen([str(d / 'overlay_owner'), '--overlay', str(pid), str(child.fileno()), str(d / 'overlay.state')],
                                     pass_fds=(child.fileno(),), stdout=subprocess.PIPE, stderr=err, text=True, bufsize=1)
        child.close()
        if not select.select([self.proc.stdout], [], [], 10)[0]: self.close(); raise RuntimeError('overlay owner startup timed out')
        ready = self.proc.stdout.readline().split()
        if len(ready) != 4 or ready[0] != 'READY': self.close(); raise RuntimeError('overlay owner failed: ' + ' '.join(ready))
        self.w, self.h = int(ready[1]), int(ready[2]); self.portrait = (self.w, self.h) == (800, 1280)
        if (self.w, self.h) not in ((800, 1280), (1280, 800)): self.close(); raise RuntimeError(f'unsupported display {self.w}x{self.h}')
    def alive(self): return self.proc.poll() is None
    def full(self, frame):
        f = nup.rotate_for_display(frame) if self.portrait else frame
        self.count += 1; send_frame(self.sock, f); reply = self.sock.recv(80).decode().split()
        if len(reply) != 3 or reply[0] != 'OK' or int(reply[1]) != self.count: raise RuntimeError('overlay owner did not acknowledge a frame')
    def patch(self, image, box):
        if self.portrait: nup.present_patch(self.sock, image, box); return
        import array, struct, tempfile
        x1, y1, x2, y2 = map(int, box); px = image.crop((x1, y1, x2, y2)).tobytes('raw', 'BGRX'); pw, ph = x2 - x1, y2 - y1
        with tempfile.TemporaryFile() as f:
            f.write(px); f.flush(); f.seek(0)
            hdr = struct.pack('<4s6I', b'CVP1', x1, y1, pw, ph, pw * 4, len(px))
            self.sock.sendmsg([hdr], [(socket.SOL_SOCKET, socket.SCM_RIGHTS, array.array('i', [f.fileno()]))])
        if self.sock.recv(80) != b'PATCH OK\n': raise RuntimeError('overlay owner rejected a patch')
    def command(self, word):
        self.sock.send(word); reply = self.sock.recv(80).decode().strip()
        if reply.startswith('ERR'): raise RuntimeError(f'overlay {word.decode()} failed: {reply}')
        return reply
    def close(self):
        if self.proc.poll() is None:
            self.proc.terminate()
            try: self.proc.wait(timeout=3)
            except subprocess.TimeoutExpired: self.proc.kill(); self.proc.wait(timeout=3)
        self.sock.close()

def main():
    if len(sys.argv) != 2: raise SystemExit('usage: overlay_ui.py SESSION_DIR')
    d = Path(sys.argv[1]); data = Path(os.environ.get('MPC_CV_DATA', '/data/cv-calibration'))
    os.environ['TMPDIR'] = str(d); os.environ.setdefault('MPC_CV_PROFILE_ROOT', str(data / 'profiles'))
    log = open(d / 'app.log', 'a', buffering=1); err = open(d / 'app-errors.log', 'a', buffering=1)
    def logmsg(x): print(time.strftime('%H:%M:%S ') + x, file=log, flush=True)
    def active_list(): return ' '.join(f"{r['output'].replace(' ', '')}={r['profile_id'][:8] or '-'}:{'on' if r['enabled'] else 'off'}" for r in app.out_rows)
    app = NativeApp(d / 'sim-profiles'); app.exit_enabled = True
    app.enable_outputs(d / 'outputs.conf', Path(os.environ.get('MPC_CV_TABLE', '/run/cv-correct/table2')), d / 'cv_correct_ctl2', data)
    app.view = 'outputs'
    logmsg('START ' + active_list())
    fifo = os.open(d / 'ui.fifo', os.O_RDWR | os.O_NONBLOCK)
    screen = None; rc = 0; want_show = '--show' in os.environ.get('CVCAL_UI_FLAGS', '') or (d / 'show.req').exists()
    (d / 'show.req').unlink(missing_ok=True)

    def needs_restart(pid):
        return any(r['enabled'] for r in app.out_rows) and not hook_loaded(pid)
    live = {'pid': None}
    def go_live(pid):
        """Live calibration when this MPC has the audio tap and its CV1 descriptor is found; else point to Hooky."""
        ok = loaded(pid, TAP) and RING.is_file() and wheel_loaded(pid) and WRING.is_file() and (route := cv1_route(d, pid)) is not None
        app.go_live_available = not ok; app.go_live_requested = False
        if not ok or live['pid'] == pid: return
        from real_reference import HardwareReference
        from real_profiles import RealStore
        def factory(config, pid=pid, route=route):
            channel = {'Detected channel 1': 0, 'Detected channel 2': 1}[config['audio_input']]
            if cv1_route(d, pid) != route: raise RuntimeError('CV1 route changed: reopen the app')
            return HardwareReference(RING, d / 'audio_control', d / 'pitch_native', d / 'cv_notes', channel, d / 'cv1_write', pid, route)
        app.audio_ring = RING
        app.enable_hardware_option(factory, RealStore(os.environ['MPC_CV_PROFILE_ROOT'])); live['pid'] = pid
        logmsg(f'LIVE: audio tap loaded, CV1 = MPC fd {route}')

    def session():
        """Show, interact, hide. Returns 'hidden', 'restart' or 'gone' (MPC went away)."""
        nonlocal screen
        pid = mpc_pid()
        if not pid: logmsg('SHOW refused: MPC is not running'); return 'gone'
        if screen and (screen.pid != pid or not screen.alive()): screen.close(); screen = None
        if not screen: screen = Screen(d, pid, err); logmsg(f'OWNER pid={pid} {screen.w}x{screen.h} portrait={screen.portrait}')
        bridge = TouchBridge(app); touch = None; wheel = None; wbuf = b''; buf = b''; pending = None; shown = 0
        label = None; result = 'hidden'; last_touch = time.monotonic(); visible = False; pressed = None; press_ms = 0; seen = None
        try:
            for attempt in range(15):   # the finger that tapped the tile may still be down: the grab needs an idle screen
                touch = subprocess.Popen([str(d / 'touch_helper'), '--approved-touch-test', '0'], stdout=subprocess.PIPE, stderr=err, bufsize=0)
                if select.select([touch.stdout], [], [], 5)[0] and touch.poll() is None: break
                if touch.poll() is None: raise RuntimeError('touch helper did not become ready')
                time.sleep(.2)
            else: raise RuntimeError('touchscreen never became idle')
            while b'\n' not in buf:
                chunk = os.read(touch.stdout.fileno(), 256)
                if not chunk: raise RuntimeError('touch helper exited before readiness')
                buf += chunk
            first, _, buf = buf.partition(b'\n'); bridge.feed(first.decode('ascii'))
            logmsg('TOUCH ' + first.decode('ascii'))
            # touch mapping: this unit's own calibration (data/touch.affine) if there is one, else the bundled one.
            # data/touch.recalibrate asks for the 4-target calibration on this open; the result is kept.
            recal = (data / 'touch.recalibrate').exists(); (data / 'touch.recalibrate').unlink(missing_ok=True)
            saved = data / 'touch.affine' if (data / 'touch.affine').exists() else d / 'touch.affine'
            if not recal: nup.use_saved_touch_mapping(bridge, saved)
            logmsg('TOUCH mapping ' + ('calibration requested' if recal else str(saved)))
            app.exit_requested = False; go_live(pid); app.invalidate()
            restart = needs_restart(pid); label = restart; app.exit_label = 'Exit · then tap Hooky' if restart else 'Exit to MPC'
            if bridge.phase == 'ACTIVE': app.render(); screen.full(app.frame())
            else: screen.full(logical_frame())
            t = time.monotonic(); plane = screen.command(b'SHOW'); visible = True
            # the data wheel: while the app is shown, its turns come to the app and never reach MPC underneath
            if wheel_loaded(pid) and WRING.is_file():
                wheel = subprocess.Popen([str(d / 'wheel_control'), str(WRING), 'pump'], stdout=subprocess.PIPE, stderr=err, bufsize=0)
                for _ in range(20):
                    if subprocess.run([str(d / 'wheel_control'), str(WRING), 'focus', '1'], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0: break
                    time.sleep(.05)
                else: logmsg('WHEEL focus failed: MPC keeps the wheel')
            logmsg(f'{plane} in {1000 * (time.monotonic() - t):.0f} ms; touch {bridge.phase.lower()}; ' + active_list())
            while not STOP and not app.exit_requested:
                if not screen.alive(): logmsg('MPC went away'); result = 'gone'; visible = False; break
                if touch.poll() is not None: raise RuntimeError('touch helper exited')
                if time.monotonic() - last_touch > IDLE: logmsg('IDLE: hiding'); break
                ready = select.select([touch.stdout, screen.proc.stdout] + ([wheel.stdout] if wheel and wheel.poll() is None else []), [], [], 0 if b'\n' in buf else .05)[0]
                if wheel and wheel.stdout in ready:
                    wbuf += os.read(wheel.stdout.fileno(), 1024)
                    while b'\n' in wbuf:
                        wl, wbuf = wbuf.split(b'\n', 1)
                        try: app.dispatch('wheel', int(wl)); last_touch = time.monotonic()
                        except ValueError: pass
                if screen.proc.stdout in ready:
                    note = screen.proc.stdout.readline().strip()
                    if note.startswith('MPC_SCREEN_CHANGED'): logmsg(f'MPC changed page underneath ({note.split()[-1]}% of its screen): hiding'); break
                    if note: logmsg('OWNER ' + note)
                if b'\n' not in buf and touch.stdout in ready:
                    chunk = os.read(touch.stdout.fileno(), 1024)
                    if not chunk: raise RuntimeError('touch stream closed')
                    buf += chunk; last_touch = time.monotonic()
                while b'\n' in buf:
                    line, buf = buf.split(b'\n', 1); before = bridge.phase; bridge.feed(line.decode('ascii'))
                    if before == 'ACTIVE' and line.startswith(b'D '):   # where each touch-down lands (touch mapping check)
                        _, _, rx, ry = line.split(); pt = bridge.router.transform.map(int(rx), int(ry))
                        logmsg(f'TOUCH raw {int(rx)},{int(ry)} -> {pt[0]:.0f},{pt[1]:.0f} hit {bridge.router.active[1] if bridge.router.active else "-"}')
                    # instant feedback: outline the button under the finger at touch-down, restore it at release
                    if before == 'ACTIVE' and line.startswith(b'D ') and bridge.router.active and app.image is not None:
                        _, name, r = bridge.router.active
                        if name != 'tuning':
                            from PIL import ImageDraw
                            t = time.monotonic(); pressed = (max(0, r.x - 3), max(0, r.y - 3), min(1280, r.x + r.w + 3), min(800, r.y + r.h + 3))
                            fb = app.image.copy(); ImageDraw.Draw(fb).rectangle(pressed, outline='#67d8d1', width=4); screen.patch(fb, pressed)
                            press_ms = 1000 * (time.monotonic() - t)
                    elif pressed and (line.startswith(b'U ') or line == b'C'):
                        screen.patch(app.image, pressed); pressed = None
                    if before != 'ACTIVE' and bridge.phase == 'ACTIVE':
                        tr = bridge.router.transform; vals = ' '.join(f'{v:.8f}' for v in (tr.a, tr.b, tr.c, tr.d, tr.e, tr.f))
                        tmp = data / 'touch.affine.tmp'; tmp.write_text(vals + '\n'); os.chmod(tmp, 0o600); tmp.replace(data / 'touch.affine')
                        logmsg('TOUCH calibrated and saved ' + vals); app.invalidate(); app.render(); screen.full(app.frame())
                if bridge.phase == 'CALIBRATING' and len(bridge.samples) > shown and bridge.contact is None:
                    shown = len(bridge.samples); screen.full(logical_frame(shown))
                if bridge.phase == 'ACTIVE':
                    now = (getattr(app.controller, 'state', ''), app.error or getattr(app.controller, 'error', '') or (app.tuner.snapshot()[1] if app.tuner else ''))
                    if now != seen: seen = now; logmsg(f'STATE {now[0]}' + (f' ERROR {now[1]}' if now[1] else ''))
                    restart = needs_restart(pid)
                    if restart != label:
                        label = restart; app.exit_label = 'Exit · then tap Hooky' if restart else 'Exit to MPC'; app.invalidate()
                    t0 = time.monotonic(); app.tick(bridge.contact is not None); img, dirty = app.render(); t1 = time.monotonic()
                    for box in dirty:
                        pending = box if pending is None else (min(pending[0], box[0]), min(pending[1], box[1]), max(pending[2], box[2]), max(pending[3], box[3]))
                    if pending is not None and bridge.contact is None:
                        area = (pending[2] - pending[0]) * (pending[3] - pending[1]); screen.patch(img, pending); pending = None; t2 = time.monotonic()
                        logmsg(f'FRAME {app.screen()} render {1000 * (t1 - t0):.0f} ms, patch {1000 * (t2 - t1):.0f} ms ({area // 1000} kpx), press {press_ms:.0f} ms')
            if app.exit_requested:
                if getattr(app, 'go_live_requested', False): logmsg('GO LIVE requested'); result = 'restart'
                else: logmsg('EXIT requested'); result = 'restart' if needs_restart(pid) else 'hidden'
        finally:
            if wheel:                            # wheel back to MPC first
                subprocess.run([str(d / 'wheel_control'), str(WRING), 'focus', '0'], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                if wheel.poll() is None:
                    wheel.terminate()
                    try: wheel.wait(timeout=3)
                    except subprocess.TimeoutExpired: wheel.kill(); wheel.wait(timeout=3)
            if touch and touch.poll() is None:   # release the touchscreen first, so MPC has it back the moment we hide
                touch.terminate()
                try: touch.wait(timeout=3)
                except subprocess.TimeoutExpired: touch.kill(); touch.wait(timeout=3)
            try: bridge.shutdown()
            except Exception: pass
            if visible and screen and screen.alive():
                try: screen.command(b'HIDE'); logmsg('HIDDEN ' + active_list())
                except Exception as e: logmsg('HIDE failed: ' + str(e)); screen.close(); screen = None
        return result

    try:
        (d / 'app.ready').write_text('READY\n')
        while not STOP:
            if want_show:
                want_show = False
                outcome = session()
                if outcome == 'restart':   # the hooks are missing in this MPC: Hooky loads them (the app never restarts MPC)
                    logmsg('HOOKS needed, tap Hooky: ' + ('go live' if getattr(app, 'go_live_requested', False) else 'correction is on, hook not loaded'))
                continue
            if screen and not screen.alive(): logmsg('OWNER ended (MPC exited)'); screen.close(); screen = None
            if select.select([fifo], [], [], .5)[0]:
                try: words = os.read(fifo, 256).decode('ascii', 'replace').split()
                except BlockingIOError: words = []
                if 'quit' in words: break
                if 'show' in words: want_show = True
    except Exception as e:
        rc = 1; logmsg('ERROR ' + str(e)); print(repr(e), file=err, flush=True)
    finally:
        try: app.shutdown()
        except Exception: pass
        if screen: screen.close()
        os.close(fifo)
        logmsg('STOP ' + active_list())
        (d / 'app.done').write_text('DONE %d\n' % rc); log.close(); err.close()
    return rc

if __name__ == '__main__': sys.exit(main())
