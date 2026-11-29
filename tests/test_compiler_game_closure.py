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
    def __init__(self): self.value = None
    def set(self, value): self.value = value


class Root:
    def __init__(self, trace):
        self.trace, self.callbacks, self.serial = trace, {}, 0
        self.protocol_value = 'original-delete-command'
        self._w = '.'
        self.tk = SimpleNamespace(call=self.call)
    def bind_all(self, *args, **kwargs): pass
    def after(self, delay, callback):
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
    def destroy(self):
        self.before_destroy()
        self.destroyed = True
        self.trace.append(('overlay', 'destroyed'))
    def place_configure(self, **kwargs): self.trace.append(('overlay', kwargs))
    def lift(self): pass
    def configure(self, **kwargs): pass
    def winfo_id(self): return 900
    def winfo_width(self): return 800
    def winfo_height(self): return 600


class ForeignWindows:
    def __init__(self, trace, blocked=False):
        self.trace, self.blocked = trace, blocked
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
        self.assertEqual(native.GetParent(101), session.surface.winfo_id())
        self.assertEqual(session._attached_windows, {101: 42})
        self.assertTrue(any(row[0] == 'position' for row in trace))

    def test_host_destruction_waits_for_foreign_windows_after_job_shutdown(self):
        session, root, native, kernel, trace = self.session(platform='PS1')
        session._poll()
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


class NativeJobIsolation(unittest.TestCase):
    def test_kill_on_close_stops_only_the_child_assigned_to_this_game_job(self):
        """Exercise real Windows job handles with a sleeping Python, no window."""
        job = embedding.kernel32.CreateJobObjectW(None, None)
        self.assertTrue(job)
        child = None
        try:
            self.assertTrue(embedding._fermer_avec_phantomstation(job))
            child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(30)'],
                                     creationflags=subprocess.CREATE_NO_WINDOW)
            self.assertTrue(embedding.kernel32.AssignProcessToJobObject(
                job, embedding.HANDLE(int(child._handle))))
            session = embedding.GameInCompiler(Root([]))
            session.job, session.process = job, child
            self.assertEqual(session._processes(), {child.pid})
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


if __name__ == '__main__':
    unittest.main()
