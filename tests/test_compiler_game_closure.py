"""Close an unresponsive foreign game without freezing or destroying its host.

No game, Tk window or keyboard hook is started. The native boundary models a
foreign message queue that blocks every synchronous mutating window call.
The real session lifecycle and a deterministic event queue must still close
its job, restore the compiler and leave no polling callback behind.
"""
import ctypes
import importlib.util
import os
from pathlib import Path
import sys
import subprocess
import tempfile
import time
import threading
import tkinter as tk
from types import ModuleType, SimpleNamespace
import unittest
from unittest.mock import patch

if os.name != 'nt':
    raise unittest.SkipTest('Windows foreign windows and job objects')

# Closing a session does not need the graphical dependency bundle. Load the
# production module with only its UI boundary replaced, even in a source-only
# checkout where CustomTkinter and Pillow have not been installed.
ui = ModuleType('phantom_ui')
ui.ctk = SimpleNamespace()
ui.button = lambda *args, **kwargs: None
ui.tr = lambda value: value
ui.load_language = lambda: 'fr'
ui.BG, ui.MUTED, ui.TEXT = '#000000', '#aaaaaa', '#ffffff'
spec = importlib.util.spec_from_file_location('_compiler_game_closure_subject',
    Path(__file__).resolve().parents[1] / 'phantom_compiler_game.py')
embedding = importlib.util.module_from_spec(spec)
with patch.dict(sys.modules, {'phantom_ui': ui}):
    spec.loader.exec_module(embedding)


class Variable:
    def __init__(self): self.value = None; self.owner = threading.get_ident()
    def set(self, value):
        assert threading.get_ident() == self.owner, 'Tk variable accessed from worker'
        self.value = value


class Root:
    def __init__(self, trace):
        self.trace, self.callbacks, self.serial = trace, {}, 0
        self.protocol_value = 'original-delete-command'
        self.owner = threading.get_ident()
        self._w = '.'
        self.tk = SimpleNamespace(call=self.call)
    def bind_all(self, *args, **kwargs): pass
    def after(self, delay, callback):
        assert threading.get_ident() == self.owner, 'Tk callback scheduled from worker'
        self.serial += 1
        key = f'after-{self.serial}'
        self.callbacks[key] = (delay, callback)
        return key
    def after_cancel(self, key): self.callbacks.pop(key, None)
    def after_idle(self, callback): return self.after(0, callback)
    def run(self, key): self.callbacks.pop(key)[1]()
    def call(self, *args):
        self.trace.append(('protocol', args[-1]))
        self.protocol_value = args[-1]
    def deiconify(self): self.trace.append(('compiler', 'visible'))
    def lift(self): self.trace.append(('compiler', 'raised'))
    def focus_force(self): self.trace.append(('compiler', 'focused'))


class Widget:
    def __init__(self, trace, before_destroy=lambda: None):
        self.trace, self.before_destroy, self.destroyed = trace, before_destroy, False
        self.owner = threading.get_ident()
        self.width, self.height = 800, 600
    def destroy(self):
        self.before_destroy()
        self.destroyed = True
        self.trace.append(('overlay', 'destroyed'))
    def place_configure(self, **kwargs): self.trace.append(('overlay', kwargs))
    def lift(self): pass
    def configure(self, **kwargs): pass
    def winfo_id(self):
        assert threading.get_ident() == self.owner, 'Tk handle accessed from worker'
        return 900
    def winfo_width(self):
        assert threading.get_ident() == self.owner, 'Tk width accessed from worker'
        return self.width
    def winfo_height(self):
        assert threading.get_ident() == self.owner, 'Tk height accessed from worker'
        return self.height


class ForeignWindows:
    def __init__(self, trace, blocked=False):
        self.trace, self.blocked = trace, blocked
        self.block_operation = None
        self.entered, self.release = threading.Event(), threading.Event()
        self.main_thread = threading.get_ident()
        self.positions = []
        self.entries = {
            101: {'pid': 42, 'parent': 0, 'style': 0x10CF0000, 'alive': True},
            102: {'pid': 43, 'parent': 0, 'style': 0x10CF0000, 'alive': True},
            900: {'pid': os.getpid(), 'parent': 0, 'style': 0x40000000, 'alive': True},
        }
    def IsWindow(self, hwnd): return bool(self.entries.get(hwnd, {}).get('alive'))
    def IsWindowVisible(self, hwnd): return self.IsWindow(hwnd)
    def GetWindowThreadProcessId(self, hwnd, pointer):
        pointer._obj.value = self.entries.get(hwnd, {}).get('pid', 0)
        return 1
    def GetWindowLongW(self, hwnd, index): return self.entries[hwnd]['style']
    def GetParent(self, hwnd): return self.entries[hwnd]['parent']
    def EnumWindows(self, callback, arg):
        for hwnd, data in self.entries.items():
            if data['alive'] and not data['parent']:
                callback(hwnd, arg)
    def synchronous(self, name, hwnd):
        if self.block_operation == name and self.entries[hwnd]['pid'] != os.getpid():
            assert threading.get_ident() != self.main_thread, 'foreign mutation ran on Tk'
            self.entered.set()
            if not self.release.wait(3):
                raise AssertionError('test did not release its blocked native worker')
        if self.blocked and self.entries[hwnd]['pid'] != os.getpid():
            raise AssertionError(f'{name} would block on the hung foreign window')
        self.trace.append((name, hwnd))
    def SetWindowLongW(self, hwnd, index, style):
        self.synchronous('style', hwnd)
        previous = self.entries[hwnd]['style']
        self.entries[hwnd]['style'] = style
        return previous
    def SetParent(self, hwnd, parent):
        self.synchronous('parent', hwnd)
        previous = self.entries[hwnd]['parent']
        self.entries[hwnd]['parent'] = parent
        return previous
    def SetWindowPos(self, hwnd, *args):
        self.synchronous('position', hwnd)
        self.positions.append((hwnd, args[3], args[4]))
        return 1
    def ShowWindowAsync(self, hwnd, command):
        self.trace.append(('show-async', hwnd, command))
        return 1
    def PostMessageW(self, hwnd, message, wparam, lparam):
        self.trace.append(('post', hwnd, message))
        return 1


class Kernel:
    def __init__(self, trace):
        self.trace, self.terminated, self.closed = trace, False, False
    def QueryInformationJobObject(self, job, kind, buffer, size, returned):
        ids = [] if self.terminated else [42, 43]
        ctypes.c_uint32.from_buffer(buffer, 4).value = len(ids)
        values = (ctypes.c_size_t * len(ids)).from_buffer(buffer, 8)
        for i, pid in enumerate(ids): values[i] = pid
        return 1
    def TerminateJobObject(self, job, code):
        self.terminated = True
        self.trace.append(('terminate-job', job))
        return 1
    def CloseHandle(self, job):
        self.closed = True
        self.trace.append(('close-job', job))
        return 1


class CompilerGameClosure(unittest.TestCase):
    def settle_window_operations(self, session):
        """Only tests wait for their fake worker; production never joins it."""
        for _ in range(10):
            operation = session._window_operation
            if operation is None:
                return
            self.assertTrue(operation['done'].wait(2), 'native fixture did not finish')
            self.assertNotIn('error', operation, repr(operation.get('error')))
            session._drain_window_operation()
        self.fail('unexpected stream of native operations')

    def session(self, platform='DC', blocked=False):
        trace = []
        root, native, kernel = Root(trace), ForeignWindows(trace, blocked), Kernel(trace)
        session = embedding.GameInCompiler(root)
        session.process = SimpleNamespace(pid=42, poll=lambda: 0 if kernel.terminated else None)
        session.job = 700
        session.separate_window = platform == 'DC'
        session.game_info = {'platform': platform, 'id': 'synthetic', 'name': 'Synthetic only'}
        session.debug_active = True  # these tests never start automatic learning
        session.status = Variable()
        session.surface = Widget(trace)
        session.overlay = Widget(trace)
        session.previous_protocol = root.protocol_value
        root.protocol_value = 'close-game-command'
        session.closing_since = None
        session._game_pids = {42, 43}
        session._show_bar = lambda: None
        self.addCleanup(patch.stopall)
        patch.object(embedding, 'user32', native).start()
        patch.object(embedding, 'kernel32', kernel).start()
        return session, root, native, kernel, trace

    def test_dreamcast_poll_and_resize_never_enter_the_foreign_message_queue(self):
        session, root, native, kernel, trace = self.session(blocked=True)
        session._poll()
        session.resize()
        self.assertEqual(session.child, 101)
        self.assertFalse(session._attach(102))
        self.assertEqual(native.GetParent(101), 0)
        self.assertEqual(native.GetParent(102), 0)
        self.assertFalse(any(row[0] in ('parent', 'style', 'position') for row in trace))
        self.assertIsNotNone(session.after_id)

    def test_return_and_quit_stay_usable_when_the_external_engine_never_responds(self):
        session, root, native, kernel, trace = self.session(blocked=True)
        session._poll()
        session.show_compiler()
        self.assertTrue(session.hidden)
        session.show_game()
        self.assertFalse(session.hidden)
        self.assertIn(('show-async', 101, 6), trace)
        self.assertIn(('show-async', 101, 9), trace)
        with patch('time.monotonic', return_value=100):
            session.close_game()
        self.assertTrue(session.closing)
        self.assertEqual({row[1] for row in trace if row[0] == 'post'}, {101, 102})
        # The event loop continues even though PostMessage did not close a window.
        with patch('time.monotonic', return_value=101):
            root.run(session.after_id)
        with patch('time.monotonic', return_value=107):
            root.run(session.after_id)
        self.assertTrue(kernel.terminated)
        root.run(session.after_id)
        self.assertIsNone(session.process)
        self.assertTrue(kernel.closed)
        self.assertEqual(root.protocol_value, 'original-delete-command')
        self.assertEqual(root.callbacks, {})
        self.assertTrue(session.overlay is None)
        self.assertFalse(any(row[0] in ('parent', 'style', 'position') for row in trace))

    def test_other_consoles_still_attach_and_resize_their_game(self):
        session, root, native, kernel, trace = self.session(platform='PS1')
        session._poll()
        self.settle_window_operations(session)
        self.assertEqual(native.GetParent(101), session.surface.winfo_id())
        self.assertEqual(session.child, 101)
        self.assertEqual(session._attached_windows, {101: 42})
        self.assertTrue(any(row[0] == 'position' for row in trace))
        session.surface.width, session.surface.height = 1024, 720
        session.resize()
        self.settle_window_operations(session)
        self.assertEqual(native.positions[-1], (101, 1024, 720))

    def test_host_destruction_waits_for_foreign_windows_after_job_shutdown(self):
        session, root, native, kernel, trace = self.session(platform='PS1')
        session._poll()
        self.settle_window_operations(session)
        host = session.overlay
        def safe_to_destroy():
            self.assertTrue(kernel.closed)
            self.assertFalse(native.IsWindow(101))
        host.before_destroy = safe_to_destroy
        hook = SimpleNamespace(close=lambda: trace.append(('hook', 'closed')))
        session.report_hotkey = hook
        session._finish()
        self.assertTrue(kernel.terminated)
        self.assertTrue(kernel.closed)
        self.assertFalse(host.destroyed)
        self.assertEqual(root.protocol_value, 'close-game-command')
        self.assertIsNone(session.report_hotkey)
        self.assertIsNone(session.after_id)
        self.assertEqual(len(root.callbacks), 1)
        native.entries[101]['alive'] = False
        root.run(session.finish_after_id)
        self.assertTrue(host.destroyed)
        self.assertEqual(root.protocol_value, 'original-delete-command')
        self.assertEqual(root.callbacks, {})
        before = list(trace)
        session._finish()
        session._poll()
        session.close_game()
        self.assertEqual(trace, before)

    def test_reused_or_compiler_hwnd_is_not_attached_closed_or_waited_on(self):
        session, root, native, kernel, trace = self.session(platform='PS1')
        self.assertFalse(session._attach(900))
        session.child = 900
        session._post_close()
        self.assertNotIn(('post', 900, 0x10), trace)
        session._attached_windows = {900: 42}  # old game HWND now owned by this compiler
        session._finish()
        self.assertIsNone(session.process)
        self.assertEqual(root.callbacks, {})

    def test_old_window_that_is_no_longer_in_the_host_does_not_delay_finish(self):
        session, root, native, kernel, trace = self.session(platform='PS1')
        session._attached_windows = {101: 42}
        self.assertEqual(native.GetParent(101), 0)
        session._finish()
        self.assertIsNone(session.process)
        self.assertEqual(root.callbacks, {})

    def test_early_poll_error_closes_job_and_restores_compiler(self):
        session, root, native, kernel, trace = self.session()
        session._processes = lambda: (_ for _ in ()).throw(OSError('synthetic query failure'))
        with patch.object(embedding.messagebox, 'showerror') as errors:
            session._poll()
        self.assertTrue(kernel.closed)
        self.assertIsNone(session.process)
        self.assertEqual(root.callbacks, {})
        self.assertEqual(root.protocol_value, 'original-delete-command')
        errors.assert_called_once()

    def test_hung_non_dreamcast_attachment_does_not_block_poll_or_quit(self):
        session, root, native, kernel, trace = self.session(platform='PS1')
        native.block_operation = 'style'
        self.addCleanup(native.release.set)
        session._poll()
        operation = session._window_operation
        self.assertTrue(native.entered.wait(1))
        self.assertIsNone(session.child)
        self.assertIsNotNone(session.after_id)
        # A foreign SetWindowLongW is still waiting, but the Tk event queue
        # handles Return/Quit and reaches the ordinary forced-close deadline.
        with patch('time.monotonic', return_value=100):
            session.close_game()
        with patch('time.monotonic', return_value=107):
            root.run(session.after_id)
        self.assertTrue(kernel.terminated)
        root.run(session.after_id)
        self.assertTrue(kernel.closed)
        self.assertIsNotNone(session.finish_after_id)
        self.assertIsNotNone(session.overlay)
        native.entries[101]['alive'] = False
        native.entries[102]['alive'] = False
        root.run(session.finish_after_id)
        self.assertIsNone(session.process)
        self.assertEqual(root.callbacks, {})
        # A canceled worker released after closure must not make a late
        # SetParent call or publish a child into a newer session.
        session._cancel_window_operation()
        session.job = 701
        session.process = SimpleNamespace(pid=52, poll=lambda: None)
        session.overlay = Widget(trace)
        session._game_pids = {52}
        native.entries[101].update(alive=True, pid=52)
        native.release.set()
        self.assertTrue(operation['done'].wait(1))
        session._drain_window_operation()
        self.assertIsNone(session.child)
        self.assertEqual(session._attached_windows, {})
        self.assertFalse(any(row[0] == 'parent' for row in trace))

    def test_unconsumed_parent_result_is_waited_on_before_host_destruction(self):
        session, root, native, kernel, trace = self.session(platform='PS1')
        native.block_operation = 'position'
        self.addCleanup(native.release.set)
        session._poll()
        operation = session._window_operation
        self.assertTrue(native.entered.wait(1))
        self.assertEqual(native.GetParent(101), 900)
        self.assertEqual(session._attached_windows, {})
        host = session.overlay
        session._finish()
        self.assertTrue(kernel.closed)
        self.assertFalse(host.destroyed)
        native.entries[101]['alive'] = False
        root.run(session.finish_after_id)
        self.assertTrue(host.destroyed)
        native.release.set()
        self.assertTrue(operation['done'].wait(1))
        session._drain_window_operation()
        self.assertIsNone(session.child)

    def test_resize_requests_are_coalesced_without_extra_waiting_threads(self):
        session, root, native, kernel, trace = self.session(platform='PS1')
        session._poll()
        self.settle_window_operations(session)
        native.block_operation = 'position'
        self.addCleanup(native.release.set)
        session.resize()
        operation = session._window_operation
        self.assertTrue(native.entered.wait(1))
        for width, height in ((900, 600), (1000, 680), (1200, 740)):
            session.surface.width, session.surface.height = width, height
            session.resize()
            self.assertIs(session._window_operation, operation)
        native.release.set()
        self.settle_window_operations(session)
        self.assertEqual(native.positions[-2:], [(101, 800, 600), (101, 1200, 740)])

    def test_worker_start_failure_keeps_polling_and_quit_available(self):
        session, root, native, kernel, trace = self.session(platform='PS1')
        with patch.object(embedding.threading.Thread, 'start', side_effect=RuntimeError('synthetic thread limit')):
            session._poll()
        self.assertIsNone(session._window_operation)
        self.assertIsNotNone(session.after_id)
        self.assertFalse(kernel.closed)
        session.close_game()
        self.assertTrue(session.closing)
        self.assertEqual({row[1] for row in trace if row[0] == 'post'}, {101, 102})


class NativeJobIsolation(unittest.TestCase):
    def test_kill_on_close_stops_only_the_child_assigned_to_this_game_job(self):
        """Exercise real Windows job handles with a sleeping Python, no window."""
        job = embedding.kernel32.CreateJobObjectW(None, None)
        self.assertTrue(job)
        child = None
        try:
            self.assertTrue(embedding._fermer_avec_phantomstation(job))
            child = embedding._launch_in_job([sys.executable, '-c', 'import time; time.sleep(30)'],
                                             Path.cwd(), os.environ.copy(), job, subprocess.CREATE_NO_WINDOW)
            session = embedding.GameInCompiler(Root([]))
            session.job, session.process = job, child
            self.assertIn(child.pid, session._processes())
            self.assertNotIn(os.getpid(), session._processes())
            self.assertTrue(embedding.kernel32.CloseHandle(job))
            job = None
            child.wait(timeout=4)
            self.assertIsNotNone(child.returncode)
        finally:
            if job: embedding.kernel32.CloseHandle(job)
            if child is not None and child.poll() is None:
                child.terminate()
                child.wait(timeout=4)
            if child is not None:
                child.close()


class JobLaunchOrdering(unittest.TestCase):
    def boundary(self, assigned=True, resumed=1):
        trace = []
        api = SimpleNamespace(
            CreateProcess=lambda *a: (trace.append(('create', a)) or (101, 102, 103, 104)),
            CloseHandle=lambda h: trace.append(('close', h)),
            TerminateProcess=lambda h, code: trace.append(('terminate', h)),
            WaitForSingleObject=lambda *a: (_ for _ in ()).throw(AssertionError('UI must not wait')))
        kernel = SimpleNamespace(
            AssignProcessToJobObject=lambda job, h: (trace.append(('assign', job, h.value)) or assigned),
            ResumeThread=lambda h: (trace.append(('resume', h.value)) or resumed))
        return trace, api, kernel

    def test_create_suspended_assign_then_resume_preserves_launch_parameters(self):
        trace, api, kernel = self.boundary()
        command = [r'C:\Jeux été\lanceur.exe', 'avec espaces', 'guillemet"et\\fin']
        env = {'TEXTE': 'été 漢字'}
        with patch.object(embedding, '_winapi', api), patch.object(embedding, 'kernel32', kernel):
            child = embedding._launch_in_job(command, r'C:\Jeux été', env, 99)
            self.assertEqual([x[0] for x in trace], ['create', 'assign', 'resume', 'close'])
            args = trace[0][1]
            self.assertEqual(args[0], command[0])
            self.assertEqual(args[1], subprocess.list2cmdline(command))
            self.assertFalse(args[4], 'unrelated handles must not be inherited')
            self.assertEqual(args[5] & 4, 4)
            self.assertIs(args[6], env)
            self.assertEqual(args[7], r'C:\Jeux été')
            self.assertEqual((child.pid, child.args), (103, command))
            child.close(); child.close()
            self.assertEqual([x for x in trace if x[0] == 'close'], [('close', 102), ('close', 101)])

    def test_failed_assignment_kills_suspended_parent_without_resuming_or_waiting(self):
        trace, api, kernel = self.boundary(assigned=False)
        with patch.object(embedding, '_winapi', api), patch.object(embedding, 'kernel32', kernel):
            with self.assertRaisesRegex(OSError, 'suivre'):
                embedding._launch_in_job(['game.exe'], '.', {}, 99)
        self.assertEqual([x[0] for x in trace], ['create', 'assign', 'terminate', 'close', 'close'])
        self.assertEqual(trace[-3:], [('terminate', 101), ('close', 101), ('close', 102)])

    def test_failed_or_incomplete_resume_kills_parent_and_releases_both_handles(self):
        for result in (0xFFFFFFFF, 0, 2):
            with self.subTest(resume_result=result):
                trace, api, kernel = self.boundary(resumed=result)
                with patch.object(embedding, '_winapi', api), patch.object(embedding, 'kernel32', kernel):
                    with self.assertRaisesRegex(OSError, 'démarrer'):
                        embedding._launch_in_job(['game.exe'], '.', {}, 99)
                self.assertEqual([x[0] for x in trace], ['create', 'assign', 'resume', 'terminate', 'close', 'close'])

    def test_create_failure_has_no_handles_to_close(self):
        trace, api, kernel = self.boundary()
        api.CreateProcess = lambda *a: (_ for _ in ()).throw(OSError('synthetic create failure'))
        with patch.object(embedding, '_winapi', api), patch.object(embedding, 'kernel32', kernel):
            with self.assertRaisesRegex(OSError, 'create failure'):
                embedding._launch_in_job(['game.exe'], '.', {}, 99)
        self.assertEqual(trace, [])

    def test_start_uses_job_launch_before_constructing_its_ui(self):
        class UiBoundary(Exception): pass
        proc = SimpleNamespace(pid=12)
        kernel = SimpleNamespace(CreateJobObjectW=lambda *a: 99,
                                 SetInformationJobObject=lambda *a: True,
                                 CloseHandle=lambda *a: True)
        modules = {
            'bibliotheque': SimpleNamespace(game_info=lambda *a, **k: {'platform': 'PS1'}),
            'cartes_memoire': SimpleNamespace(launch_environment=lambda info: {}, backup_selected=lambda *a: None),
            'diagnostic_debug': SimpleNamespace(launch_environment=lambda info: {}),
            'phantom_ps2': SimpleNamespace(WINDOWS_EXE_LIMIT=2**31,
                                         compatible_game_launcher=lambda exe: exe)}
        session = embedding.GameInCompiler(Root([]))
        with patch.dict(sys.modules, modules), patch.object(embedding, 'kernel32', kernel), \
             patch.object(embedding, '_launch_in_job', return_value=proc) as launch, \
             patch.object(embedding.ctk, 'CTkFrame', side_effect=UiBoundary, create=True), \
             patch.object(embedding.subprocess, 'Popen', side_effect=AssertionError('running Popen would race')):
            with self.assertRaises(UiBoundary):
                session.start(Path('synthetic/game.exe'), env={'EXEMPLE': 'été'})
        self.assertIs(session.process, proc)
        self.assertEqual(launch.call_count, 1)
        args = launch.call_args.args
        self.assertEqual(args[0], ['synthetic\\game.exe'])
        self.assertEqual(args[1], Path('synthetic'))
        self.assertEqual(args[2]['EXEMPLE'], 'été')
        self.assertEqual(args[3], 99)


class NativeSuspendedGameLaunch(unittest.TestCase):
    PARENT = r'''
from pathlib import Path
import json, os, subprocess, sys, time
child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'], creationflags=subprocess.CREATE_NO_WINDOW)
Path(sys.argv[1]).write_text(json.dumps({'pid': child.pid, 'cwd': os.getcwd(), 'env': os.environ['PHANTOM_SYNTHETIC_LAUNCH'], 'arg': sys.argv[2]}), encoding='utf-8')
time.sleep(60)
'''

    def test_early_child_is_in_the_game_job_and_dies_with_it(self):
        with tempfile.TemporaryDirectory(prefix='phantom-suspended-job-') as name:
            folder = Path(name)/'été 漢字'; folder.mkdir()
            marker = folder/'child.json'
            job = embedding.kernel32.CreateJobObjectW(None, None)
            self.assertTrue(job)
            parent = None; child_handle = None
            native_assign = embedding.kernel32.AssignProcessToJobObject
            try:
                self.assertTrue(embedding._fermer_avec_phantomstation(job))
                def delayed_assign(job_handle, process_handle):
                    # The old running launch creates its child within this
                    # gap; a suspended launcher cannot execute its first line.
                    time.sleep(.25)
                    self.assertFalse(marker.exists(), 'launcher ran before assignment')
                    return native_assign(job_handle, process_handle)
                env = dict(os.environ, PHANTOM_SYNTHETIC_LAUNCH='réglage 漢字')
                quoted = 'argument "avec guillemets" et espaces\\'
                with patch.object(embedding.kernel32, 'AssignProcessToJobObject', side_effect=delayed_assign):
                    parent = embedding._launch_in_job([sys.executable, '-c', self.PARENT, str(marker), quoted],
                                                     folder, env, job, subprocess.CREATE_NO_WINDOW)
                until = time.monotonic()+10
                while not marker.exists() and time.monotonic() < until:
                    time.sleep(.02)
                self.assertTrue(marker.exists(), 'synthetic child did not report')
                import json
                data = json.loads(marker.read_text(encoding='utf-8'))
                self.assertEqual(data['cwd'], str(folder))
                self.assertEqual(data['env'], 'réglage 漢字')
                self.assertEqual(data['arg'], quoted)
                child_handle = embedding._winapi.OpenProcess(0x100000 | 0x1000 | 1, False, data['pid'])
                session = embedding.GameInCompiler(Root([])); session.job = job
                # Embedded/venv Python can insert a forwarding process. All
                # descendants still belong to this job, including that shim.
                pids = session._processes()
                self.assertTrue({parent.pid, data['pid']} <= pids)
                self.assertNotIn(os.getpid(), pids)
                self.assertTrue(embedding.kernel32.CloseHandle(job)); job = None
                self.assertIsNotNone(parent.wait(timeout=4))
                self.assertEqual(embedding._winapi.WaitForSingleObject(child_handle, 4000), embedding._winapi.WAIT_OBJECT_0)
            finally:
                if job:
                    embedding.kernel32.TerminateJobObject(job, 1)
                    embedding.kernel32.CloseHandle(job)
                # This handle is opened only for the synthetic child above.
                if child_handle:
                    if embedding._winapi.WaitForSingleObject(child_handle, 4000) == embedding._winapi.WAIT_TIMEOUT:
                        try: embedding._winapi.TerminateProcess(child_handle, 1)
                        except PermissionError: pass  # termination may already be pending
                    embedding._winapi.CloseHandle(child_handle)
                if parent is not None:
                    if parent.poll() is None: parent.terminate()
                    parent.wait(timeout=4); parent.close()

    def test_assignment_and_resume_failure_leave_no_live_suspended_process(self):
        for failure in ('assign', 'resume'):
            with self.subTest(failure=failure):
                job = embedding.kernel32.CreateJobObjectW(None, None)
                self.assertTrue(job)
                observed = []
                create = embedding._winapi.CreateProcess
                def keep_process_handle(*args):
                    result = create(*args)
                    hp, _, _, _ = result
                    current = embedding._winapi.GetCurrentProcess()
                    observed.append(embedding._winapi.DuplicateHandle(current, hp, current, 0, False,
                                                                    embedding._winapi.DUPLICATE_SAME_ACCESS))
                    return result
                boundary = 'AssignProcessToJobObject' if failure == 'assign' else 'ResumeThread'
                try:
                    with patch.object(embedding._winapi, 'CreateProcess', side_effect=keep_process_handle), \
                         patch.object(embedding.kernel32, boundary, return_value=False if failure == 'assign' else 0xFFFFFFFF):
                        with self.assertRaises(OSError):
                            embedding._launch_in_job([sys.executable, '-c', 'import time; time.sleep(60)'],
                                                     Path.cwd(), os.environ.copy(), job, subprocess.CREATE_NO_WINDOW)
                    self.assertEqual(len(observed), 1)
                    self.assertEqual(embedding._winapi.WaitForSingleObject(observed[0], 4000), embedding._winapi.WAIT_OBJECT_0)
                finally:
                    embedding.kernel32.CloseHandle(job)
                    for handle in observed:
                        if embedding._winapi.WaitForSingleObject(handle, 0) == embedding._winapi.WAIT_TIMEOUT:
                            embedding._winapi.TerminateProcess(handle, 1)
                        embedding._winapi.CloseHandle(handle)


if __name__ == '__main__':
    unittest.main()
