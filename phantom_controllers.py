"""Physical controller assignments shared by PhantomStation's launch routes."""
import ctypes
import json
import os
from pathlib import Path
import queue
import re
import sys
import tempfile
import threading
import time

BASE = Path(__file__).resolve().parent
PORTS = {'PS1': 4, 'PS2': 2, 'NES': 2, 'SNES': 5, 'N64': 4, 'DC': 4}
PREFIX = 'PHANTOM_CONTROLLER_P'


def settings_path():
    local = Path(os.environ.get('LOCALAPPDATA') or Path.home() / 'AppData/Local')
    return local / 'PhantomStation/manettes.json'


def valid_choice(value):
    return (isinstance(value, str) and len(value) <= 2048 and
            not any(c in value for c in ('\0', '\n', '\r')) and
            (value in ('auto', 'none', 'keyboard') or
             (value.startswith('path:') and len(value) > 5) or
             re.fullmatch(r'guid:[0-9a-f]{32}:[0-9]{1,3}', value) is not None))


def read_settings():
    try:
        value = json.loads(settings_path().read_text(encoding='utf-8'))
        return value if isinstance(value, dict) else {}
    except (OSError, ValueError):
        return {}


def choices(platform):
    if platform not in PORTS:
        raise ValueError('Console inconnue.')
    raw = read_settings().get(platform, [])
    if not isinstance(raw, list):
        raw = []
    result, occupied = [], set()
    for i in range(PORTS[platform]):
        choice = raw[i] if i < len(raw) and valid_choice(raw[i]) else 'auto'
        if choice != 'auto' and choice != 'none':
            if choice in occupied:
                choice = 'none'
            else:
                occupied.add(choice)
        result.append(choice)
    return result


def save_choices(platform, values):
    if platform not in PORTS or len(values) != PORTS[platform] or not all(map(valid_choice, values)):
        raise ValueError('Affectation des manettes invalide.')
    explicit = [v for v in values if v not in ('auto', 'none')]
    if len(set(explicit)) != len(explicit):
        raise ValueError('Une manette ou le clavier ne peut occuper qu’un seul port.')
    data = read_settings()
    data[platform] = list(values)
    target = settings_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile('w', encoding='utf-8', dir=target.parent, delete=False) as stream:
            temporary = Path(stream.name)
            json.dump(data, stream, ensure_ascii=False, indent=2)
        os.replace(temporary, target)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def launch_environment(platform):
    """Clear stale player variables, then supply this console's assignments."""
    if platform not in read_settings():
        return {}
    return {PREFIX + str(i + 1): value for i, value in enumerate(choices(platform))}


def apply_launch_environment(environment, platform):
    result = dict(environment)
    for key in list(result):
        if key.startswith(PREFIX) and key[len(PREFIX):].isdigit():
            result.pop(key)
    result.update(launch_environment(platform))
    return result


class Guid(ctypes.Structure):
    _fields_ = [('data', ctypes.c_uint8 * 16)]


def enumerate_devices(platform=None):
    """Enumerate SDL-compatible USB/BT pads; never read or synthesize input."""
    if platform == 'PS1':
        # PS1 uses SDL3; its device paths/GUIDs differ from SDL2 even for
        # the same physical controller. Never guess a cross-backend match.
        from phantom_ps1_inventory import enumerate_devices as enumerate_ps1
        return enumerate_ps1()
    candidates = [BASE/'n64-engine/generique/SDL2/bin/SDL2.dll', BASE/'SDL2.dll']
    library = next((p for p in candidates if p.is_file()), None)
    if library is None:
        raise OSError('SDL2.dll introuvable.')
    sdl = ctypes.CDLL(str(library))
    sdl.SDL_InitSubSystem.argtypes = [ctypes.c_uint32]
    sdl.SDL_InitSubSystem.restype = ctypes.c_int
    sdl.SDL_QuitSubSystem.argtypes = [ctypes.c_uint32]
    sdl.SDL_NumJoysticks.restype = ctypes.c_int
    sdl.SDL_IsGameController.argtypes = [ctypes.c_int]
    sdl.SDL_GameControllerNameForIndex.argtypes = [ctypes.c_int]
    sdl.SDL_GameControllerNameForIndex.restype = ctypes.c_char_p
    sdl.SDL_JoystickGetDeviceGUID.argtypes = [ctypes.c_int]
    sdl.SDL_JoystickGetDeviceGUID.restype = Guid
    path_function = getattr(sdl, 'SDL_JoystickPathForIndex', None)
    if path_function:
        path_function.argtypes = [ctypes.c_int]
        path_function.restype = ctypes.c_char_p
    flags = 0x00002000  # SDL_INIT_GAMECONTROLLER includes joystick/events.
    if sdl.SDL_InitSubSystem(flags) != 0:
        raise OSError('Détection des manettes indisponible.')
    try:
        database = BASE/'assets/gamecontrollerdb.txt'
        if database.is_file():
            sdl.SDL_RWFromFile.argtypes = [ctypes.c_char_p, ctypes.c_char_p]
            sdl.SDL_RWFromFile.restype = ctypes.c_void_p
            sdl.SDL_GameControllerAddMappingsFromRW.argtypes = [ctypes.c_void_p, ctypes.c_int]
            rw = sdl.SDL_RWFromFile(str(database).encode('utf-8'), b'rb')
            if rw:
                sdl.SDL_GameControllerAddMappingsFromRW(rw, 1)
        sdl.SDL_PumpEvents()
        devices, occurrences = [], {}
        for index in range(max(0, sdl.SDL_NumJoysticks())):
            guid = bytes(sdl.SDL_JoystickGetDeviceGUID(index).data).hex()
            ordinal = occurrences.get(guid, 0)
            occurrences[guid] = ordinal + 1
            if not sdl.SDL_IsGameController(index):
                continue
            raw_path = path_function(index) if path_function else None
            path = raw_path.decode('utf-8', errors='replace') if raw_path else ''
            identity = 'path:' + path if path else f'guid:{guid}:{ordinal}'
            if not valid_choice(identity):
                identity = f'guid:{guid}:{ordinal}'
            raw_name = sdl.SDL_GameControllerNameForIndex(index)
            name = raw_name.decode('utf-8', errors='replace') if raw_name else 'Gamepad'
            devices.append(dict(id=identity, name=name, guid=guid, ordinal=ordinal))
        return devices
    finally:
        sdl.SDL_QuitSubSystem(flags)


_DETECTION_LOCK = threading.Lock()
DETECTION_TIMEOUT_MS = 15000


def detect_in_background(platform, results):
    """Cherche les manettes hors du fil de l'interface : une détection lente (Bluetooth,
    pilote DirectInput) ne fige plus la fenêtre, que Windows affichait alors pâle."""
    def work():
        # Une recherche précédente (autre console) se termine d'abord ; une recherche bloquée ne bloque que ce fil.
        if not _DETECTION_LOCK.acquire(timeout=DETECTION_TIMEOUT_MS / 1000):
            results.put(('busy', None)); return
        try:
            results.put(('ok', enumerate_devices(platform)))
        except Exception as exc:
            results.put(('error', exc))
        finally:
            _DETECTION_LOCK.release()
    thread = threading.Thread(target=work, name='phantom-detection-manettes', daemon=True)
    thread.start()
    return thread


def show_settings(parent):
    from phantom_ui import ctk, BG, TEXT, MUTED, ACCENT, load_language
    from tkinter import messagebox
    en = load_language() == 'en'
    def L(fr, eng): return eng if en else fr
    window = ctk.CTkToplevel(parent)
    window.title(L('Manettes et ports des joueurs', 'Controllers and player ports'))
    window.geometry('780x620')
    window.minsize(680, 570)
    window.configure(fg_color=BG)
    window.transient(parent)
    body = ctk.CTkFrame(window, fg_color='transparent')
    body.pack(fill='both', expand=True, padx=24, pady=20)
    ctk.CTkLabel(body, text=L('Manettes et joueurs', 'Controllers and players'),
                 text_color=TEXT, font=('Segoe UI', 24, 'bold')).pack(anchor='w')
    ctk.CTkLabel(body, text=L('Choisis la manette branchée sur chaque port. USB et Bluetooth sont détectés ensemble.',
        'Choose the controller connected to each port. USB and Bluetooth devices appear together.'),
        text_color=MUTED, wraplength=680, justify='left').pack(anchor='w', pady=(6, 14))
    top = ctk.CTkFrame(body, fg_color='transparent'); top.pack(fill='x')
    rows = ctk.CTkFrame(body, fg_color='transparent'); rows.pack(fill='both', expand=True, pady=12)
    status = ctk.CTkLabel(body, text='', text_color=MUTED, wraplength=680, justify='left')
    status.pack(fill='x', pady=(4, 12))
    state = dict(platform='DC', widgets=[], ids={}, devices=[], request=0, ready=False)
    labels = {'auto': L('Automatique', 'Automatic'), 'none': L('Aucun périphérique', 'No device'),
              'keyboard': L('Clavier', 'Keyboard')}
    def refresh(platform=None):
        if platform is not None:
            state['platform'] = platform
        state['request'] += 1; request = state['request']; state['ready'] = False
        status.configure(text=L('Recherche des manettes…', 'Looking for controllers…'))
        results = queue.Queue()
        detect_in_background(state['platform'], results)
        started = time.monotonic()
        def wait():
            try:
                if not window.winfo_exists() or request != state['request']: return
            except Exception:
                return
            try: kind, value = results.get_nowait()
            except queue.Empty:
                if (time.monotonic() - started) * 1000 < DETECTION_TIMEOUT_MS:
                    window.after(100, wait); return
                kind, value = 'error', OSError(L('la détection ne répond pas.', 'detection is not responding.'))
            if kind == 'busy':
                kind, value = 'error', OSError(L('une détection précédente est encore en cours.', 'a previous detection is still running.'))
            show(value if kind == 'ok' else [], None if kind == 'ok' else value)
        window.after(50, wait)
    def show(devices, problem):
        if problem is None:
            status.configure(text=L('Choix mémorisé par console, appliqué au prochain lancement depuis PhantomStation.',
                                     'Saved per console; applies on the next launch from PhantomStation.') + '\n' +
                L('Les jeux anciens doivent être reconstruits pour prendre en charge ce choix.',
                  'Older games must be rebuilt to support these assignments.'))
        else:
            status.configure(text=L('Détection indisponible : ', 'Detection unavailable: ') + str(problem))
        state['devices'] = devices
        ids = {label: identity for identity, label in labels.items()}
        counts, names = {}, {}
        for device in devices:
            counts[device['name']] = counts.get(device['name'], 0) + 1
            label = f"{device['name']} · {counts[device['name']]}"
            ids[label] = device['id']; names[device['id']] = label
        current = choices(state['platform'])
        for index, value in enumerate(current):
            if value not in ids.values():
                ids[L(f'Déconnectée · {index+1} : ', f'Disconnected · {index+1}: ') + value[-48:]] = value
        state['ids'] = ids
        # « Automatique » distribue les manettes branchées dans l'ordre aux joueurs automatiques
        # (comme les moteurs) : la fenêtre montre laquelle ira à chaque port, modifiable.
        pinned = {value for value in current if value not in ('auto', 'none', 'keyboard')}
        free = [device['id'] for device in devices if device['id'] not in pinned]
        for widget in rows.winfo_children(): widget.destroy()
        state['widgets'], state['row_ids'] = [], []
        for index, value in enumerate(current):
            row_ids = ids
            if value == 'auto' and free:
                automatic = names[free.pop(0)] + L(' (automatique)', ' (automatic)')
                row_ids = {automatic: 'auto', **{label: v for label, v in ids.items() if v != 'auto'}}
            reverse = {v: label for label, v in row_ids.items()}
            row = ctk.CTkFrame(rows, fg_color='transparent'); row.pack(fill='x', pady=6)
            ctk.CTkLabel(row, text=L(f'Joueur {index+1} · Port {index+1}', f'Player {index+1} · Port {index+1}'),
                         width=165, anchor='w', text_color=TEXT).pack(side='left')
            choice = ctk.CTkComboBox(row, values=list(row_ids), state='readonly', width=440)
            choice.set(reverse[value]); choice.pack(side='left', fill='x', expand=True)
            state['widgets'].append(choice); state['row_ids'].append(row_ids)
        state['ready'] = True
    console = ctk.CTkComboBox(top, values=list(PORTS), state='readonly', width=110, command=refresh)
    console.set('DC'); console.pack(side='left')
    ctk.CTkButton(top, text=L('Actualiser les manettes', 'Refresh controllers'),
                  command=refresh, width=190).pack(side='right')
    bottom = ctk.CTkFrame(body, fg_color='transparent'); bottom.pack(fill='x')
    def save():
        if not state['ready']:
            status.configure(text=L('Attends la fin de la recherche des manettes.', 'Wait until the controller search has finished.'))
            return
        try:
            save_choices(state['platform'], [state['row_ids'][i][w.get()] for i, w in enumerate(state['widgets'])])
            status.configure(text=L('Affectations enregistrées. Relance le jeu pour les appliquer.',
                                     'Assignments saved. Restart the game to apply them.'))
        except (OSError, ValueError) as exc:
            messagebox.showerror(L('Manettes', 'Controllers'), str(exc), parent=window)
    ctk.CTkButton(bottom, text=L('Enregistrer', 'Save'), fg_color=ACCENT, command=save).pack(side='right')
    def close():
        # Sans cela, Windows peut donner le premier plan à une autre application à la
        # fermeture : PhantomStation restait derrière, à peine visible.
        try: window.grab_release()
        except Exception: pass
        window.destroy()
        give_back_focus(parent)
    window.protocol('WM_DELETE_WINDOW', close)
    ctk.CTkButton(bottom, text=L('Fermer', 'Close'), command=close).pack(side='right', padx=10)
    refresh()
    window.after(50, window.lift)
    window.after(80, window.focus_force)
    return window


def give_back_focus(parent):
    """Remet la fenêtre principale devant, avec le clavier, après une fenêtre secondaire."""
    def apply():
        try:
            if not parent.winfo_exists(): return
            if parent.state() in ('withdrawn', 'iconic'): parent.deiconify()
            parent.lift(); parent.focus_force()
            if sys.platform == 'win32':
                hwnd = ctypes.windll.user32.GetAncestor(parent.winfo_id(), 2)
                if hwnd: ctypes.windll.user32.SetForegroundWindow(hwnd)
        except Exception:
            pass
    try:
        parent.after_idle(apply)
        parent.after(150, apply)
    except Exception:
        pass
