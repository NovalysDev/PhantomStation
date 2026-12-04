"""Affiche le lanceur et le jeu dans la fenêtre du compilateur Windows."""
import ctypes
from ctypes import wintypes
import os
import subprocess
import _winapi
import threading
import uuid
import zipfile
import tkinter as tk
from pathlib import Path
from tkinter import messagebox, simpledialog

from phantom_ui import ctk, button, tr, load_language, BG, MUTED, TEXT

user32 = ctypes.WinDLL('user32', use_last_error=True)
kernel32 = ctypes.WinDLL('kernel32', use_last_error=True)
HANDLE = wintypes.HANDLE
HWND = wintypes.HWND
user32.SetParent.argtypes = (HWND, HWND)
user32.SetParent.restype = HWND
user32.GetParent.argtypes = (HWND,)
user32.GetParent.restype = HWND
user32.GetWindowLongW.argtypes = (HWND, ctypes.c_int)
user32.GetWindowLongW.restype = ctypes.c_long
user32.SetWindowLongW.argtypes = (HWND, ctypes.c_int, ctypes.c_long)
user32.SetWindowLongW.restype = ctypes.c_long
user32.SetWindowPos.argtypes = (HWND, HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.UINT)
user32.IsWindow.argtypes = (HWND,)
user32.IsWindowVisible.argtypes = (HWND,)
user32.GetWindowThreadProcessId.argtypes = (HWND, ctypes.POINTER(wintypes.DWORD))
user32.PostMessageW.argtypes = (HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)
user32.ShowWindowAsync.argtypes = (HWND, ctypes.c_int)
user32.ShowWindowAsync.restype = wintypes.BOOL
kernel32.CreateJobObjectW.argtypes = (ctypes.c_void_p, wintypes.LPCWSTR)
kernel32.CreateJobObjectW.restype = HANDLE
kernel32.AssignProcessToJobObject.argtypes = (HANDLE, HANDLE)
kernel32.AssignProcessToJobObject.restype = wintypes.BOOL
kernel32.QueryInformationJobObject.argtypes = (HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD, ctypes.c_void_p)
kernel32.QueryInformationJobObject.restype = wintypes.BOOL
kernel32.CloseHandle.argtypes = (HANDLE,)
kernel32.SetInformationJobObject.argtypes = (HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD)
kernel32.SetInformationJobObject.restype = wintypes.BOOL
kernel32.TerminateJobObject.argtypes = (HANDLE, wintypes.UINT)
kernel32.TerminateJobObject.restype = wintypes.BOOL
kernel32.ResumeThread.argtypes = (HANDLE,)
kernel32.ResumeThread.restype = wintypes.DWORD


class _LimitesDeBase(ctypes.Structure):
    _fields_ = [('PerProcessUserTimeLimit', ctypes.c_int64), ('PerJobUserTimeLimit', ctypes.c_int64),
                ('LimitFlags', wintypes.DWORD), ('MinimumWorkingSetSize', ctypes.c_size_t),
                ('MaximumWorkingSetSize', ctypes.c_size_t), ('ActiveProcessLimit', wintypes.DWORD),
                ('Affinity', ctypes.c_size_t), ('PriorityClass', wintypes.DWORD), ('SchedulingClass', wintypes.DWORD)]


class _Limites(ctypes.Structure):
    _fields_ = [('BasicLimitInformation', _LimitesDeBase), ('IoInfo', ctypes.c_uint64 * 6),
                ('ProcessMemoryLimit', ctypes.c_size_t), ('JobMemoryLimit', ctypes.c_size_t),
                ('PeakProcessMemoryUsed', ctypes.c_size_t), ('PeakJobMemoryUsed', ctypes.c_size_t)]


def _fermer_avec_phantomstation(job):
    """Les programmes du jeu se ferment avec PhantomStation, même fermé de force :
    sans cela, un jeu figé survivait sans fenêtre et son son continuait."""
    limites = _Limites()
    limites.BasicLimitInformation.LimitFlags = 0x2000   # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
    return kernel32.SetInformationJobObject(job, 9, ctypes.byref(limites), ctypes.sizeof(limites))

# Un jeu qui n'a pas quitté après « Quitter le jeu » est arrêté de force.
DELAI_FERMETURE_FORCEE = 6.0


class _GameProcess:
    """Le processus du lanceur, sans tubes ; les handles restent possédés ici."""
    def __init__(self, handle, pid, args):
        self._handle, self.pid, self.args = handle, pid, args
        self.returncode = None

    def poll(self):
        if self.returncode is None:
            if self._handle is None:
                raise ValueError('Le suivi du processus est fermé.')
            if _winapi.WaitForSingleObject(self._handle, 0) == _winapi.WAIT_OBJECT_0:
                self.returncode = _winapi.GetExitCodeProcess(self._handle)
        return self.returncode

    def wait(self, timeout=None):
        if self.returncode is None:
            if self._handle is None:
                raise ValueError('Le suivi du processus est fermé.')
            delay = _winapi.INFINITE if timeout is None else max(0, int(timeout * 1000))
            if _winapi.WaitForSingleObject(self._handle, delay) == _winapi.WAIT_TIMEOUT:
                raise subprocess.TimeoutExpired(self.args, timeout)
            self.returncode = _winapi.GetExitCodeProcess(self._handle)
        return self.returncode

    def terminate(self):
        if self.poll() is None:
            try:
                _winapi.TerminateProcess(self._handle, 1)
            except PermissionError:
                if self.poll() is None:
                    raise

    kill = terminate

    def close(self):
        if self._handle is not None:
            handle, self._handle = self._handle, None
            _winapi.CloseHandle(handle)

    def __del__(self, _close=_winapi.CloseHandle):
        handle = getattr(self, '_handle', None)
        if handle is not None:
            self._handle = None
            _close(handle)


def _launch_in_job(command, cwd, environment, job, creationflags=0):
    """Rattacher le lanceur avant sa première instruction et tout enfant.

    Popen ferme le handle du thread initial avant de rendre la main. Utiliser
    ici la même API CreateProcess de CPython le garde jusqu'à ResumeThread.
    Aucun polling ni attente de fin de processus sur le thread de l'interface.
    """
    command = [os.fspath(part) for part in command]
    handle, thread, pid, _ = _winapi.CreateProcess(
        command[0], subprocess.list2cmdline(command), None, None, False,
        creationflags | 0x00000004, environment, os.fspath(cwd), subprocess.STARTUPINFO())
    try:
        if not kernel32.AssignProcessToJobObject(job, HANDLE(handle)):
            raise OSError(ctypes.get_last_error(), 'Impossible de suivre les fenêtres de ce jeu.')
        resumed = kernel32.ResumeThread(HANDLE(thread))
        if resumed != 1:
            raise OSError(ctypes.get_last_error(), 'Impossible de démarrer le lanceur du jeu.')
        return _GameProcess(handle, pid, command)
    except BaseException:
        # Le thread n'a pas démarré : aucun descendant à retrouver. Terminer
        # est asynchrone ; ne pas attendre un processus depuis Tk.
        try:
            _winapi.TerminateProcess(handle, 1)
        except OSError:
            if _winapi.WaitForSingleObject(handle, 0) != _winapi.WAIT_OBJECT_0:
                raise   # ne pas masquer un échec d'arrêt d'un processus vivant
        finally:
            _winapi.CloseHandle(handle)
        raise
    finally:
        _winapi.CloseHandle(thread)


def dreamcast_disc_count(exe):
    """Nombre de disques rangés dans un jeu Dreamcast (disque.chd, disque-2.chd…) ;
    seul le sommaire de l'archive est lu, pas les disques."""
    try:
        with zipfile.ZipFile(exe) as archive:
            noms = set(archive.namelist())
    except (OSError, zipfile.BadZipFile):
        return 1
    return 1 + sum(1 for n in range(2, 9) if f'disque-{n}.chd' in noms)


class GameInCompiler:
    def __init__(self, root, on_learning=None):
        self.root = root
        self.on_learning = on_learning or (lambda message: None)
        self.learning_after_id = None
        self.process = None
        self.job = None
        self.child = None
        self.windows = []
        self.overlay = None
        self.after_id = None
        self.closing = False
        self.previous_protocol = None
        self.separate_window = False
        self._game_pids = set()
        self._attached_windows = {}
        self._window_generation = 0
        self._window_operation = None
        self._pending_resize = None
        self._finish_state = None
        self.finish_after_id = None
        self.last_close = 0
        self.game_info = None
        self.report_hotkey = None
        self.report_open = False
        self.pending_report = None
        self.save_selection = {}
        self.trial_hash = None
        self.trial_token = None
        self.trial_log_stamp = None
        self.debug_active = False
        # Jeu mis de côté par « Retour au compilateur » : toujours ouvert, et le
        # cadre « Jeu en cours » permet d'y retourner ou de le quitter.
        self.hidden = False
        self.game_bar = None
        self.game_bar_label = None
        self.bar_buttons = []
        # Lanceur seul (réglages, JOUER) ou partie lancée : None tant qu'on ne sait pas.
        self.playing = None
        self.quit_button = None
        self.root.bind_all('<F10>', self._compiler_f10, add='+')

    def start(self, exe, env=None):
        if self.process is not None:
            raise ValueError('Un jeu est déjà ouvert dans PhantomStation. Utilise « Retour au jeu » ou « Quitter le jeu ».')
        exe = Path(exe)
        actual = exe
        environment = os.environ.copy() if env is None else env.copy()
        environment.pop('PHANTOM_PACKAGE_PATH', None)
        for key in ('PHANTOM_SELECTED_PS1_CARD_DIR', 'PHANTOM_SELECTED_PS1_CARD1', 'PHANTOM_SELECTED_PS1_CARD2', 'PHANTOM_SELECTED_PS2_CARD', 'PHANTOM_SELECTED_PS2_CARD2',
                    'PHANTOM_SELECTED_DC_CARD', 'PHANTOM_SELECTED_PROFILE_DIR', 'PHANTOM_DEBUG_SAVE_DIR', 'PHANTOM_DC_TRIAL', 'PHANTOM_DC_TRIAL_TOKEN'):
            environment.pop(key, None)
        environment['PHANTOM_LANGUAGE'] = load_language()
        from bibliotheque import game_info
        from cartes_memoire import launch_environment, backup_selected
        info = game_info(exe, include_cover=False)
        self.game_info = info
        import phantom_controllers
        environment = phantom_controllers.apply_launch_environment(environment, info['platform'])
        # Cross-process SetParent attaches the game's input queue to Tk's.
        # A stuck Dreamcast engine then freezes the compiler too (AppHangXProcB1).
        # Keep all Dreamcast launcher/engine windows independent of Tk.
        self.separate_window = info.get('platform') == 'DC'
        self._cancel_window_operation()
        self._game_pids = set()
        self._attached_windows = {}
        from diagnostic_debug import launch_environment as debug_environment
        selected = debug_environment(info)
        debug_active = bool(selected)
        self.debug_active = debug_active
        self.trial_hash = None
        self.trial_token = None
        self.trial_log_stamp = None
        if not debug_active:
            selected = launch_environment(info)
        if info.get('platform') == 'DC' and not debug_active:
            from phantom_dc_autolearn import candidate
            try:
                trial = candidate(info)
                if trial:
                    self.trial_hash = trial['candidat']
                    self.trial_log_stamp = self._journal_stamp(info)
                    self.trial_token = uuid.uuid4().hex
                    environment['PHANTOM_DC_TRIAL'] = '1'
                    environment['PHANTOM_DC_TRIAL_TOKEN'] = self.trial_token
            except (OSError, ValueError, KeyError):
                messagebox.showwarning(tr('Apprentissage Dreamcast'),
                    tr('La version d’essai est illisible ; le moteur habituel sera utilisé.'), parent=self.root)
        self.save_selection = dict(selected)
        environment.update(selected)
        if selected and not debug_active:
            backup_selected(info['platform'])
            if info['platform'] in ('PS1', 'PS2'): backup_selected(info['platform'], 2)
        # Use current reporting and launch fixes for already-created games too.
        # The original single-file game remains untouched, even for large ISOs.
        from phantom_ps2 import WINDOWS_EXE_LIMIT, compatible_game_launcher
        try:
            actual = compatible_game_launcher(exe)
            environment['PHANTOM_PACKAGE_PATH'] = str(exe.resolve())
        except (OSError, ValueError, RuntimeError, subprocess.SubprocessError, zipfile.BadZipFile) as exc:
            if selected:
                raise RuntimeError('Impossible de préparer le lanceur nécessaire à la carte sélectionnée : ' + str(exc)) from exc
            if exe.stat().st_size >= WINDOWS_EXE_LIMIT:
                raise
            self.trial_hash = None
            self.trial_token = None
            environment.pop('PHANTOM_DC_TRIAL', None)
            environment.pop('PHANTOM_DC_TRIAL_TOKEN', None)
            warning = ('The updated launcher could not be prepared. The game will use its original launcher; '
                       'error reporting depends on that version.' if load_language() == 'en' else
                       'Le lanceur à jour n’a pas pu être préparé. Le jeu va utiliser son lanceur d’origine ; '
                       'les rapports d’erreur dépendront de sa version.')
            messagebox.showwarning(tr('Fenêtre du jeu'), warning + '\n\n' + str(exc), parent=self.root)
        self.job = kernel32.CreateJobObjectW(None, None)
        if not self.job:
            raise OSError(ctypes.get_last_error(), 'Impossible de préparer la fenêtre du jeu.')
        if not _fermer_avec_phantomstation(self.job):
            error = ctypes.get_last_error()
            kernel32.CloseHandle(self.job); self.job = None
            raise OSError(error, 'Impossible de garantir la fermeture des programmes du jeu.')
        self.closing_since = None
        try:
            self.process = _launch_in_job([str(actual)], exe.parent, environment, self.job)
        except Exception:
            if self.process is not None and self.process.poll() is None:
                self.process.terminate()
            self.process = None
            kernel32.CloseHandle(self.job); self.job = None
            raise

        self.closing = False
        self.overlay = ctk.CTkFrame(self.root, fg_color=BG, corner_radius=0)
        self.overlay.place(x=0, y=0, relwidth=1, relheight=1)
        self.overlay.lift()
        toolbar = ctk.CTkFrame(self.overlay, fg_color='#101d31', corner_radius=0, height=48)
        toolbar.pack(fill='x')
        button(toolbar, '← Retour au compilateur', self.show_compiler, width=200).pack(side='left', padx=10, pady=6)
        self.playing = None
        self.quit_button = button(toolbar, '✕ Fermer le lanceur', self.close_game, width=170)
        self.quit_button.pack(side='left', padx=(0, 10), pady=6)
        ctk.CTkLabel(toolbar, text=tr('F10 : signaler un bug'), text_color=MUTED).pack(side='right', padx=12)
        if info.get('platform') == 'DC':
            # Le moteur Dreamcast ouvre un menu de choix des codes sur F11.
            ctk.CTkLabel(toolbar, text=tr('F11 : choisir les codes'), text_color=MUTED).pack(side='right', padx=12)
            if dreamcast_disc_count(exe) > 1:
                # Jeu sur plusieurs disques : F4 passe au disque suivant quand le jeu le demande.
                ctk.CTkLabel(toolbar, text=tr('F4 : changer de CD'), text_color=MUTED).pack(side='right', padx=12)
        if debug_active:
            ctk.CTkLabel(toolbar, text=tr('SAUVEGARDE DE DÉBOGAGE ACTIVE'), text_color='#f7c66b').pack(side='right', padx=12)
        elif self.trial_hash:
            ctk.CTkLabel(toolbar, text=tr('VERSION D’ESSAI DU JEU'), text_color='#f7c66b').pack(side='right', padx=12)
        self.status = tk.StringVar(value=tr('Ouverture du jeu…'))
        ctk.CTkLabel(toolbar, textvariable=self.status, text_color=TEXT, anchor='w').pack(side='left', fill='x', expand=True, padx=12)
        self.surface = tk.Frame(self.overlay, bg='#030814', highlightthickness=0)
        self.surface.pack(fill='both', expand=True)
        if self.separate_window:
            explanation = ('The game opens in a separate window. You can return here to close it.' if load_language() == 'en' else
                           'Le jeu s’ouvre dans une fenêtre séparée. Tu peux revenir ici pour le fermer.')
            ctk.CTkLabel(self.surface, text=explanation, text_color=TEXT, wraplength=600).pack(expand=True, padx=24, pady=24)
        self.surface.bind('<Configure>', lambda event: self.resize())
        self.root.update_idletasks()
        self.previous_protocol = self.root.protocol('WM_DELETE_WINDOW')
        self.root.protocol('WM_DELETE_WINDOW', self.close_game)
        from phantom_report_hotkey import GameReportHotkey
        self.report_hotkey = GameReportHotkey()
        self.report_hotkey.update_pids({self.process.pid})
        if not self.report_hotkey.start():
            messagebox.showwarning(tr('Signaler un bug'),
                tr('Le raccourci F10 est indisponible pendant le jeu. Ferme le jeu puis appuie sur F10 dans PhantomStation.'), parent=self.root)
        self._poll()

    def _processes(self):
        # JOBOBJECT_BASIC_PROCESS_ID_LIST: two DWORDs followed by pointer-sized IDs.
        buf = ctypes.create_string_buffer(8 + 256 * ctypes.sizeof(ctypes.c_size_t))
        if not kernel32.QueryInformationJobObject(self.job, 3, buf, len(buf), None):
            raise OSError(ctypes.get_last_error(), 'Impossible de suivre le jeu.')
        count = ctypes.c_uint32.from_buffer(buf, 4).value
        values = (ctypes.c_size_t * min(count, 256)).from_buffer(buf, 8)
        return set(values)

    def _windows(self, pids):
        pids = set(pids) - {os.getpid()}
        found = []
        callback_type = ctypes.WINFUNCTYPE(wintypes.BOOL, HWND, wintypes.LPARAM)
        def visit(hwnd, _):
            pid = wintypes.DWORD()
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            style = user32.GetWindowLongW(hwnd, -16)
            if pid.value in pids and user32.IsWindowVisible(hwnd) and not (style & 0x40000000):
                found.append(hwnd)
            return True
        callback = callback_type(visit)
        user32.EnumWindows(callback, 0)
        return found

    def resize(self):
        if self.separate_window or self.closing or self._finish_state is not None:
            return
        hwnd = self.child
        if not hwnd and self._window_operation and self._window_operation['kind'] == 'attach':
            hwnd = self._window_operation['hwnd']
        if hwnd and user32.IsWindow(hwnd):
            pid = self._window_pid(hwnd)
            if pid not in self._game_pids:
                return
            request = (self._window_generation, self.job, hwnd, pid, self.surface.winfo_id(),
                       max(1, self.surface.winfo_width()), max(1, self.surface.winfo_height()))
            if self._window_operation is not None:
                # Configure events can arrive faster than the foreign process
                # responds. Keep only the most recent size, never another thread.
                self._pending_resize = request
            else:
                self._begin_window_operation('resize', request)

    @staticmethod
    def _window_pid(hwnd):
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        return pid.value

    def _attach(self, hwnd):
        if self.separate_window or self.closing or self._finish_state is not None:
            return False
        if self._window_operation is not None:
            return False
        target = self.surface.winfo_id()
        if not user32.IsWindow(hwnd) or not user32.IsWindow(target):
            return False
        pid = self._window_pid(hwnd)
        if pid == os.getpid() or pid not in self._game_pids:
            return False
        request = (self._window_generation, self.job, hwnd, pid, target,
                   max(1, self.surface.winfo_width()), max(1, self.surface.winfo_height()))
        return self._begin_window_operation('attach', request)

    def _cancel_window_operation(self):
        self._window_generation += 1
        self._pending_resize = None
        if self._window_operation is not None:
            self._window_operation['cancel'].set()

    def _begin_window_operation(self, kind, request):
        """Never wait for a foreign window's message queue on the Tk thread.

        Only one daemon operation may be in flight, even across sessions. A
        stuck operation cannot create a stream of waiting threads. Tk owns all
        widget access and applies results from _poll; the worker uses Win32 only.
        SetParent still couples native input queues, so Dreamcast stays external.
        """
        if self._window_operation is not None:
            return False
        generation, job, hwnd, pid, target, width, height = request
        if not job or generation != self._window_generation or self.closing or self._finish_state is not None:
            return False
        operation = {'kind': kind, 'generation': generation, 'job': job, 'hwnd': hwnd,
                     'pid': pid, 'target': target, 'size': (width, height), 'previous': self.child,
                     'cancel': threading.Event(), 'done': threading.Event(), 'success': False}
        self._window_operation = operation
        native = user32

        def owner(window):
            value = wintypes.DWORD()
            native.GetWindowThreadProcessId(window, ctypes.byref(value))
            return value.value

        def current():
            return (not operation['cancel'].is_set() and self._window_generation == generation
                    and self.job == job and self.process is not None and not self.closing
                    and self._finish_state is None and native.IsWindow(hwnd) and owner(hwnd) == pid
                    and native.IsWindow(target) and owner(target) == os.getpid())

        def mutate():
            try:
                if not current(): return
                if kind == 'attach':
                    old_style = native.GetWindowLongW(hwnd, -16)
                    if not current(): return
                    native.SetWindowLongW(hwnd, -16, (old_style & ~0x80CF0000) | 0x44000000)
                    if not current(): return
                    native.SetParent(hwnd, target)
                    if not current(): return
                    if native.GetParent(hwnd) != target:
                        if current(): native.SetWindowLongW(hwnd, -16, old_style)
                        return
                elif native.GetParent(hwnd) != target:
                    return
                if not current(): return
                native.SetWindowPos(hwnd, None, 0, 0, width, height, 0x4054 if kind == 'attach' else 0x4014)
                operation['success'] = current() and native.GetParent(hwnd) == target
            except Exception as exc:
                # A disappearing HWND or failed native operation must not stop
                # polling or strand the session. The next poll can try again.
                operation['error'] = exc
            finally:
                operation['done'].set()

        worker = threading.Thread(target=mutate, name='Phantom-window', daemon=True)
        operation['thread'] = worker
        try:
            worker.start()
        except (RuntimeError, OSError):
            self._window_operation = None
            # Resource pressure may prevent a worker from starting. Keep the
            # session and Quit action live; a later poll can retry attachment.
            return False
        return True

    def _drain_window_operation(self):
        operation = self._window_operation
        if operation is None or not operation['done'].is_set():
            return
        self._window_operation = None
        current = (operation['generation'] == self._window_generation and operation['job'] == self.job
                   and not operation['cancel'].is_set() and not self.closing and self._finish_state is None
                   and self.process is not None and self.overlay is not None
                   and self.surface.winfo_id() == operation['target'])
        hwnd, pid = operation['hwnd'], operation['pid']
        if (current and operation['success'] and user32.IsWindow(hwnd) and self._window_pid(hwnd) == pid
                and pid in self._game_pids and user32.GetParent(hwnd) == operation['target']):
            if operation['kind'] == 'attach':
                previous = operation['previous']
                if previous and previous != hwnd:
                    self.windows.append(previous)
                self.child = hwnd
                self._attached_windows[hwnd] = pid
                self._refresh_mode(force=True)
        pending, self._pending_resize = self._pending_resize, None
        if pending and current and pending[2] == self.child and pending[3] in self._game_pids:
            self._begin_window_operation('resize', pending)

    def _poll(self):
        self.after_id = None
        if self.process is None or self.job is None or self._finish_state is not None:
            return
        try:
            pids = self._processes()
            self._game_pids = set(pids) - {os.getpid()}
            self._drain_window_operation()
            if self.report_hotkey:
                self.report_hotkey.update_pids(pids)
                if self.report_hotkey.consume() and not self.report_open:
                    self.report_game()
            if not pids and self.process.poll() is not None:
                self._finish(completed=True); return
            if self.closing:
                import time
                now = time.monotonic()
                if now - self.last_close >= 2:
                    self._post_close()
                    self.last_close = now
                if self.job and self.closing_since is not None and now - self.closing_since >= DELAI_FERMETURE_FORCEE:
                    kernel32.TerminateJobObject(self.job, 1)
                    self.closing_since = None
                    self.status.set(tr('Le jeu ne répondait plus : arrêt forcé.'))
                self.after_id = self.root.after(80, self._poll)
                return
            valid = (self.child and user32.IsWindow(self.child) and user32.IsWindowVisible(self.child)
                     and self._window_pid(self.child) in self._game_pids)
            if self.separate_window:
                # Only enumerate and observe the external windows. No parenting,
                # style change, synchronous resize or focus call enters the game.
                if not valid:
                    candidates = self._windows(self._game_pids)
                    self.child = candidates[0] if candidates else None
                self._refresh_mode(pids)
                self.after_id = self.root.after(80, self._poll)
                return
            if not valid:
                self.child = None
                while self.windows:
                    previous = self.windows.pop()
                    if (user32.IsWindow(previous) and user32.IsWindowVisible(previous)
                            and self._window_pid(previous) in self._game_pids):
                        self.child = previous
                        self.resize()
                        break
            if self.child:
                current_pid = wintypes.DWORD()
                user32.GetWindowThreadProcessId(self.child, ctypes.byref(current_pid))
                # A modal settings window of the same launcher also belongs inside.
                candidates = self._windows({current_pid.value})
                if candidates:
                    # Une fenêtre du jeu (erreur, réglages) ne reste pas cachée.
                    if self.hidden and not self.closing: self.show_game()
                    self._attach(candidates[0])
            else:
                candidates = self._windows(pids)
                if candidates:
                    if self.hidden and not self.closing: self.show_game()
                    self._attach(candidates[0])
            if self.child: self._refresh_mode(pids)
            self.after_id = self.root.after(80, self._poll)
        except (OSError, tk.TclError) as exc:
            self.pending_report = None
            self.report_open = False
            self._finish()
            messagebox.showerror(tr('Fenêtre du jeu'), str(exc), parent=self.root)

    def _compiler_f10(self, event=None):
        # During a game the native hook also sees F10; avoid processing it twice.
        if self.process is None:
            self.report_game()
        return 'break'

    @staticmethod
    def _journal_stamp(info):
        local = Path(os.environ.get('LOCALAPPDATA', Path.home() / 'AppData/Local'))
        root = local / 'PhantomStation/Journaux/Jeux'
        if not root.is_dir(): return None
        stamps = []
        for folder in root.iterdir():
            if folder.is_dir() and not folder.is_symlink() and folder.name.endswith(' - ' + info['id']):
                journal = folder / 'journal.log'
                if journal.is_file() and not journal.is_symlink(): stamps.append(journal.stat().st_mtime_ns)
        return max(stamps, default=None)

    def _queue_learning(self, info):
        if info.get('platform') != 'DC': return
        try:
            from phantom_dc_autolearn import queue
            queue(info)
            self.on_learning(tr('Vérification de l’apprentissage Dreamcast en arrière-plan…'))
            self._watch_learning(info, 0)
        except (OSError, ValueError) as exc:
            messagebox.showwarning(tr('Apprentissage Dreamcast'), str(exc), parent=self.root)

    def _watch_learning(self, info, attempts):
        from phantom_dc_autolearn import _local
        import json
        if self.learning_after_id is not None:
            try: self.root.after_cancel(self.learning_after_id)
            except tk.TclError: pass
            self.learning_after_id = None
        path = _local() / 'Apprentissage-etat' / (info['id'] + '.json')
        try: state = json.loads(path.read_text(encoding='utf-8')).get('etat')
        except (OSError, ValueError, AttributeError): state = None
        messages = {
            'pret': 'Version d’essai Dreamcast prête pour la prochaine partie.',
            'aucun': 'Aucune nouvelle fonction Dreamcast à préparer.',
            'echec': 'Apprentissage impossible ; le moteur actuel est conservé.',
            'attente': 'Apprentissage reporté jusqu’à la fermeture du jeu.',
        }
        if state in messages:
            self.on_learning(tr(messages[state]))
        elif attempts < 1200:
            self.learning_after_id = self.root.after(1500, lambda: self._watch_learning(info, attempts + 1))

    @staticmethod
    def _trial_was_used(info, token):
        if not token: return False
        local = Path(os.environ.get('LOCALAPPDATA', Path.home() / 'AppData/Local'))
        marker = local / 'PhantomStation/Jeux' / info['id'] / ('dreamcast-candidat-essai-' + token + '.txt')
        try:
            if marker.is_symlink() or not marker.is_file(): return False
            used = marker.read_text(encoding='ascii') == 'ok'
            marker.unlink()
            return used
        except (OSError, UnicodeError):
            return False

    def _continue_learning(self, info, expected):
        """Keep the used candidate without claiming the passage was verified."""
        try:
            from phantom_dc_autolearn import decide
            decide(info, expected, True)
            self._queue_learning(info)
        except (OSError, ValueError, KeyError, zipfile.BadZipFile, subprocess.SubprocessError) as exc:
            self.on_learning(tr('Apprentissage impossible ; le moteur actuel est conservé.') + ' ' + str(exc))

    def _recover_last_game(self):
        """After reopening the compiler, find the latest registered game's log."""
        import re
        from bibliotheque import registered_games, game_info
        local = Path(os.environ.get('LOCALAPPDATA', Path.home() / 'AppData/Local'))
        root = local / 'PhantomStation/Journaux/Jeux'
        journals = []
        if root.is_dir():
            for folder in root.iterdir():
                match = re.search(r' - ([0-9a-f]{32})$', folder.name)
                journal = folder / 'journal.log'
                if match and folder.is_dir() and not folder.is_symlink() and journal.is_file() and not journal.is_symlink():
                    journals.append((journal.stat().st_mtime_ns, match.group(1)))
        games = {}
        for path in registered_games():
            try:
                info = game_info(path, include_cover=False)
                games[info['id']] = info
            except (OSError, ValueError, KeyError, zipfile.BadZipFile):
                continue
        for _, ident in sorted(journals, reverse=True):
            if ident in games:
                self.game_info = games[ident]
                # A former session did not record its card selection; use the
                # current choice and tell the user before including it.
                self.save_selection = self._current_save_selection(self.game_info)
                return

    @staticmethod
    def _current_save_selection(info):
        import cartes_memoire as cm
        console = info['platform']
        selected = cm.selected(console)
        if console in cm.NINTENDO:
            folder = cm.profile_dir(info)
            return {'PHANTOM_SELECTED_PROFILE_DIR': str(folder)} if folder else {}
        result = {}
        if selected:
            key = {'DC': 'PHANTOM_SELECTED_DC_CARD', 'PS1': 'PHANTOM_SELECTED_PS1_CARD1',
                   'PS2': 'PHANTOM_SELECTED_PS2_CARD'}[console]
            result[key] = str(selected['directory'] / cm.CARDS[console])
        if console in ('PS1', 'PS2'):
            other = cm.selected(console, 2)
            if other:
                result['PHANTOM_SELECTED_' + console + '_CARD2'] = str(other['directory'] / cm.CARDS[console])
        return result

    def report_game(self):
        if self.report_open:
            return
        self.report_open = True
        try:
            if not self.game_info:
                self._recover_last_game()
            if not self.game_info:
                messagebox.showinfo(tr('Signaler un bug'), tr('Aucun journal de jeu trouvé. Lance un jeu avant de faire un rapport.'), parent=self.root)
                self.report_open = False
                return
            description = simpledialog.askstring(tr('Signaler un bug'),
                tr('Que se passe-t-il et à quel moment ?'), parent=self.root)
            if description is None:
                self.report_open = False
                return
            if len(description.strip()) < 5:
                raise ValueError('Décris brièvement le problème.')
            include_save = messagebox.askyesnocancel(tr('Sauvegarde du jeu'),
                tr('Joindre la sauvegarde ou les cartes actuellement utilisées ?\n\nUne carte partagée peut aussi contenir des sauvegardes d’autres jeux.\nOui : joindre les sauvegardes. Non : envoyer le journal seul.'), parent=self.root)
            if include_save is None:
                self.report_open = False
                return
            include_blocks = False
            if self.game_info.get('platform') == 'DC':
                include_blocks = messagebox.askyesnocancel(tr('Blocs Dreamcast'),
                    tr('Joindre les blocs de mémoire enregistrés pour les parties du jeu qui ne fonctionnent pas encore ?\n\nIls peuvent contenir des données présentes dans la mémoire du jeu.\nOui : les joindre. Non : envoyer sans ces blocs.'), parent=self.root)
                if include_blocks is None:
                    self.report_open = False
                    return
            action = (tr('Le jeu va se fermer. ') if self.process is not None else '') + (
                tr('Le journal complet et les sauvegardes choisies seront envoyés au service de diagnostic.') if include_save else
                tr('Le journal complet sera envoyé au service de diagnostic.'))
            if include_blocks:
                action += '\n' + tr('Les blocs Dreamcast disponibles seront joints.')
            if not messagebox.askyesno(tr('Envoyer le rapport'), action + '\n\n' + tr('Continuer ?'), parent=self.root):
                self.report_open = False
                return
            self.pending_report = (self.game_info, description, bool(include_save), dict(self.save_selection), bool(include_blocks))
            if self.process is not None:
                self.close_game()
            else:
                self.root.after_idle(self._send_pending_report)
        except (OSError, ValueError, KeyError, zipfile.BadZipFile) as exc:
            self.report_open = False
            messagebox.showerror(tr('Rapport impossible'), str(exc), parent=self.root)

    def _send_pending_report(self):
        if not self.pending_report:
            return
        info, description, include_save, selection, include_blocks = self.pending_report
        self.pending_report = None
        try:
            from diagnostic_jeu import create_game_diagnostic, game_save_files
            from phantom_report_ui import open_report_dialog
            from bibliotheque import game_running
            if game_running(info):
                raise ValueError('Le jeu est encore ouvert. Ferme-le avant de créer son rapport.')
            saves = game_save_files(info, selection) if include_save else []
            path, text = create_game_diagnostic(info, description, save_files=saves, include_blocks=include_blocks)
            from rapport_erreur import _delivery_status
            _delivery_status('Rapport préparé ; ouverture de la fenêtre d’envoi.', reset=True)
            dialog = open_report_dialog(self.root, {'path': path, 'text': text, 'game': info['name'],
                                                    'kind': 'jeu', 'attachment': True, 'auto_send': True})
            if dialog is not None:
                self.root.wait_window(dialog)
        except (OSError, ValueError, KeyError, zipfile.BadZipFile) as exc:
            messagebox.showerror(tr('Rapport impossible'), str(exc), parent=self.root)
        finally:
            self.report_open = False

    def show_compiler(self):
        """Revient au compilateur sans fermer le jeu.

        Le jeu continue, simplement placé hors de la fenêtre : sa fenêtre reste
        « visible » pour Windows, donc toujours suivie et toujours fermable. Le
        cadre « Jeu en cours » permet d'y retourner ou de le quitter."""
        if self.overlay is None or self.hidden or self.closing:
            return
        self.hidden = True
        if self.separate_window:
            for hwnd in self._windows(self._game_pids):
                user32.ShowWindowAsync(hwnd, 6)  # SW_MINIMIZE; never wait on the game.
        self.overlay.place_configure(x=-20000, y=0)
        self._show_bar()
        try: self.root.focus_force()
        except tk.TclError: pass

    def show_game(self):
        """Retour au jeu mis de côté par « Retour au compilateur »."""
        if self.overlay is None or self.closing or self._finish_state is not None:
            return
        self.hidden = False
        self._destroy_bar()
        self.overlay.place_configure(x=0, y=0)
        self.overlay.lift()
        if self.separate_window:
            for hwnd in self._windows(self._game_pids):
                user32.ShowWindowAsync(hwnd, 9)  # SW_RESTORE
        self.resize()

    def _texts(self):
        """Textes selon ce qui est ouvert : le lanceur seul ou une partie."""
        name = (self.game_info or {}).get('name') or tr('Jeu')
        if self.playing:
            return {'statut': tr('Partie en cours.'), 'cadre': tr('Partie en cours : ') + name,
                    'retour': tr('▶ Retour au jeu'), 'fermer': tr('✕ Quitter le jeu'),
                    'fermeture': tr('Fermeture du jeu…')}
        return {'statut': tr('Lanceur du jeu : appuie sur JOUER pour lancer la partie.'),
                'cadre': tr('Lanceur ouvert : ') + name, 'retour': tr('▶ Retour au lanceur'),
                'fermer': tr('✕ Fermer le lanceur'), 'fermeture': tr('Fermeture du lanceur…')}

    def _refresh_mode(self, pids=None, force=False):
        """Partie lancée = un autre programme que le lanceur tourne dans le jeu
        (le moteur, ou l'animation d'ouverture qui le précède)."""
        if self.closing or self.overlay is None or self.process is None:
            return
        if pids is None:
            try: pids = self._processes()
            except OSError: return
        playing = bool(set(pids) - {self.process.pid})
        if playing == self.playing and not force:
            return
        self.playing = playing
        texts = self._texts()
        self.status.set(texts['statut'])
        if self.quit_button is not None:
            self.quit_button.configure(text=texts['fermer'])
        if self.game_bar_label is not None and len(self.bar_buttons) == 2:
            self.game_bar_label.set(texts['cadre'])
            self.bar_buttons[0].configure(text=texts['retour'])
            self.bar_buttons[1].configure(text=texts['fermer'])

    def _show_bar(self):
        if self.game_bar is not None:
            self.game_bar.lift()
            return
        texts = self._texts()
        bar = ctk.CTkFrame(self.root, fg_color='#101d31', corner_radius=12, border_width=1, border_color='#2f4a6b')
        self.game_bar_label = tk.StringVar(value=texts['cadre'])
        ctk.CTkLabel(bar, textvariable=self.game_bar_label, text_color=TEXT).pack(side='left', padx=(14, 10), pady=8)
        self.bar_buttons = [button(bar, texts['retour'], self.show_game, primary=True, width=170),
                            button(bar, texts['fermer'], self.close_game, width=170)]
        for widget in self.bar_buttons:
            widget.pack(side='left', padx=(0, 10), pady=8)
        bar.place(relx=1.0, x=-12, y=12, anchor='ne')
        bar.lift()
        self.game_bar = bar

    def _destroy_bar(self):
        if self.game_bar is not None:
            try: self.game_bar.destroy()
            except tk.TclError: pass
        self.game_bar = None
        self.game_bar_label = None
        self.bar_buttons = []

    def close_game(self):
        if self.process is None or self._finish_state is not None:
            return
        import time
        if not self.closing: self.closing_since = time.monotonic()
        self.closing = True
        closing_text = self._texts()['fermeture']
        self.status.set(closing_text)
        if self.game_bar_label is not None:
            self.game_bar_label.set(closing_text)
            for widget in self.bar_buttons:
                widget.configure(state='disabled')
        self._post_close()
        self.last_close = time.monotonic()

    def _post_close(self):
        """Ask only this game's windows to close, without waiting for them."""
        targets = set(self.windows) | set(self._windows(self._game_pids))
        if self.child:
            targets.add(self.child)
        for hwnd in targets:
            if user32.IsWindow(hwnd) and self._window_pid(hwnd) in self._game_pids:
                user32.PostMessageW(hwnd, 0x0010, 0, 0)

    def _finish(self, completed=False):
        if self._finish_state is not None:
            return
        if self.process is None and self.job is None and self.overlay is None:
            return
        self._finish_state = (self.game_info, self.trial_hash, self.trial_log_stamp,
                              self.trial_token, self.debug_active, completed)
        self.closing = True
        self._cancel_window_operation()
        if self.report_hotkey is not None:
            self.report_hotkey.close()
            self.report_hotkey = None
        if self.after_id is not None:
            try: self.root.after_cancel(self.after_id)
            except tk.TclError: pass
            self.after_id = None
        if self.job:
            # Stop the foreign processes before destroying their Tk host. Closing
            # the host first can synchronously enter a stuck child's message loop.
            kernel32.TerminateJobObject(self.job, 1)
            kernel32.CloseHandle(self.job); self.job = None
        self._finish_after_windows()

    def _finish_after_windows(self):
        self.finish_after_id = None
        if self._finish_state is None:
            return
        # TerminateJobObject/CloseHandle initiate termination; window destruction
        # need not have finished yet. Do not DestroyWindow on the Tk host until it
        # contains no surviving game window. HWNDs can also be reused by Windows.
        target = self.surface.winfo_id() if self.overlay is not None else None
        attached_alive = any(user32.IsWindow(hwnd) and self._window_pid(hwnd) == pid
                             and user32.GetParent(hwnd) == target
                             for hwnd, pid in self._attached_windows.items())
        # A worker may have parented a window before Tk consumes its result, or
        # still be inside SetParent. Wait for that owned window to disappear as
        # well, without joining the worker or destroying its host underneath it.
        operation = self._window_operation
        pending_alive = (operation is not None and operation['target'] == target
                         and user32.IsWindow(operation['hwnd'])
                         and self._window_pid(operation['hwnd']) == operation['pid'])
        if attached_alive or pending_alive:
            try:
                self.finish_after_id = self.root.after(50, self._finish_after_windows)
            except tk.TclError:
                pass
            return
        info, trial, stamp, token, debug, completed = self._finish_state
        if self.previous_protocol is not None:
            try:
                self.root.tk.call('wm', 'protocol', self.root._w, 'WM_DELETE_WINDOW', self.previous_protocol)
            except tk.TclError:
                pass
            self.previous_protocol = None
        self._destroy_bar(); self.hidden = False
        if self.overlay is not None:
            try: self.overlay.destroy()
            except tk.TclError: pass
            self.overlay = None
        close = getattr(self.process, 'close', None)
        if close is not None:
            close()
        self.process = None; self.child = None; self.windows = []; self.closing = False
        self._game_pids = set(); self._attached_windows = {}; self._finish_state = None
        self.playing = None; self.quit_button = None
        self.trial_hash = None; self.trial_log_stamp = None; self.trial_token = None; self.debug_active = False
        try:
            self.root.deiconify(); self.root.lift(); self.root.focus_force()
        except tk.TclError:
            return
        used_trial = self._trial_was_used(info, token) if info and token else False
        if completed and info and trial and used_trial and self._journal_stamp(info) != stamp:
            self._continue_learning(info, trial)
        elif completed and info and trial and not used_trial:
            self.on_learning(tr('Version d’essai non utilisée ; moteur habituel conservé.'))
        elif completed and info and not trial and not debug:
            self._queue_learning(info)
        if completed and self.pending_report:
            self.root.after_idle(self._send_pending_report)
