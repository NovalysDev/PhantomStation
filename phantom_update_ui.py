"""Contrôle et installation des mises à jour au lancement ; personnes en ligne."""
import queue
import threading
import tkinter as tk
from tkinter import messagebox
from phantom_ui import ctk, tr, BG, TEXT, MUTED, panel
from phantom_window_icon import set_window_icon
import phantom_updates as updates


def start_update_check(root, app):
    events = queue.Queue()
    status = getattr(app, 'show_update_status', None) or (lambda *args: None)
    def check():
        try: events.put(('checked', updates.check_update()))
        except Exception as exc: events.put(('unavailable', str(exc) or exc.__class__.__name__))
    def poll():
        if not root.winfo_exists(): return
        try: kind, result = events.get_nowait()
        except queue.Empty:
            root.after(250, poll); return
        if kind != 'checked':
            # Une recherche qui échoue se voit : barre de gauche et journal de compilation.
            status('failed', result)
            try: app.events.put(('log', 'Mise à jour : ' + str(result) + '\n'))
            except Exception: pass
            return
        if result is None:
            status('current'); return
        status('available', result['version'])
        if app.busy:
            events.put((kind, result)); root.after(1000, poll); return
        install_dialog(root, result)
    threading.Thread(target=check, daemon=True).start()
    root.after(250, poll)


def start_online_counter(root, show, period=45):
    """Tient à jour le nombre de personnes en ligne ; show(None) quand le serveur ne répond plus.
    Retourne la fonction qui redemande le nombre tout de suite (réglage changé)."""
    answers = queue.Queue(); wake = threading.Event(); closing = threading.Event()
    def ask():
        missed = 0
        while not closing.is_set():
            counts = updates.online_count()
            if closing.is_set(): break
            # Une réponse manquée ne dit rien : le dernier nombre reste encore affiché une fois.
            missed = 0 if counts else missed + 1
            if counts or missed >= 2: answers.put(counts)
            wake.wait(period); wake.clear()
    def poll():
        if not root.winfo_exists(): return
        counts = False
        try:
            while True: counts = answers.get_nowait()
        except queue.Empty: pass
        if counts is not False: show(counts)
        root.after(500, poll)
    def leave(event):
        if event.widget is not root or closing.is_set(): return
        closing.set(); wake.set()
        threading.Thread(target=updates.online_count, kwargs={'leaving': True, 'timeout': 2}).start()
    root.bind('<Destroy>', leave, add='+')
    threading.Thread(target=ask, daemon=True).start()
    root.after(500, poll)
    return wake.set


def start_log_requests(root, app, period=30, pause_after_failure=600):
    """Sur un PC inscrit pour l'assistance, envoie les journaux quand Novalys les demande.
    Un PC non inscrit ne contacte jamais le serveur."""
    import phantom_journaux as journaux
    closing = threading.Event()
    def note(text):
        try: app.events.put(('log', text))
        except Exception: pass
    def ask():
        while not closing.wait(period):
            if not journaux.inscrit(): continue
            try:
                if journaux.verifier(): note('Journaux envoyés à Novalys, à sa demande.\n')
            except journaux.Erreur as exc:
                note('Envoi des journaux impossible : ' + str(exc) + '.\n')
                closing.wait(pause_after_failure)
            except Exception: closing.wait(pause_after_failure)
    def leave(event):
        if event.widget is root: closing.set()
    root.bind('<Destroy>', leave, add='+')
    threading.Thread(target=ask, daemon=True).start()


def install_dialog(root, manifest):
    dialog = tk.Toplevel(root)
    dialog.title(tr('Mise à jour — PhantomStation'))
    dialog.configure(bg=BG); dialog.resizable(False, False)
    width, height = 540, 230
    x = max(0, (dialog.winfo_screenwidth()-width)//2); y = max(0, (dialog.winfo_screenheight()-height)//2)
    dialog.geometry(f'{width}x{height}+{x}+{y}')
    set_window_icon(dialog)
    outer = ctk.CTkFrame(dialog, fg_color=BG, corner_radius=0); outer.pack(fill='both', expand=True, padx=22, pady=20)
    ctk.CTkLabel(outer, text=tr('PHANTOMSTATION  /  MISE À JOUR'), text_color='#71deea', font=('Segoe UI', 10, 'bold'), anchor='w').pack(fill='x')
    ctk.CTkLabel(outer, text=tr('Une mise à jour est disponible'), text_color=TEXT, font=('Segoe UI', 20, 'bold'), anchor='w').pack(fill='x', pady=(3, 7))
    status = ctk.CTkLabel(outer, text=tr('Téléchargement de la version ') + manifest['version'] + '…', text_color=MUTED, font=('Segoe UI', 12), anchor='w')
    status.pack(fill='x', pady=(0, 10))
    progress = ctk.CTkProgressBar(outer, mode='determinate', progress_color='#1ca8d9'); progress.pack(fill='x', pady=(5, 12)); progress.set(0)
    ctk.CTkLabel(outer, text=tr('Tes jeux, sauvegardes et réglages sont conservés.'), text_color=MUTED, font=('Segoe UI', 11), anchor='w').pack(fill='x')
    dialog.protocol('WM_DELETE_WINDOW', lambda: None)
    dialog.transient(root); dialog.grab_set(); dialog.lift(); dialog.focus_force()
    events = queue.Queue()
    def work():
        try:
            data = updates.download_update(manifest, lambda received: events.put(('progress', received)))
            events.put(('status', 'Préparation de l’installation et du redémarrage…'))
            events.put(('done', data))
        except Exception as exc:
            events.put(('error', str(exc) or 'Une erreur inattendue est survenue.'))
    def poll():
        if not dialog.winfo_exists(): return
        try: kind, value = events.get_nowait()
        except queue.Empty:
            dialog.after(100, poll); return
        if kind == 'status':
            status.configure(text=tr(value)); dialog.after(100, poll); return
        if kind == 'progress':
            progress.set(min(1.0, value / manifest['taille']))
            status.configure(text=f'Téléchargement : {min(100, int(value * 100 / manifest["taille"]))} %')
            dialog.after(20, poll); return
        if kind == 'done':
            try:
                root._phantom_update_process = updates.defer_update(manifest, value)
            except Exception as exc:
                messagebox.showerror(tr('Mise à jour impossible'), str(exc) + '\n\nTu peux continuer à utiliser PhantomStation.', parent=dialog)
                dialog.destroy()
                return
            root.destroy()
        else:
            messagebox.showerror(tr('Mise à jour impossible'), value + '\n\nTu peux continuer à utiliser PhantomStation.', parent=dialog)
            dialog.destroy()
    threading.Thread(target=work, daemon=True).start()
    dialog.after(100, poll)
