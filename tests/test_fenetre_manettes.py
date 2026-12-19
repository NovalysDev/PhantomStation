"""1.0.15 : la fenêtre des manettes ne fige plus PhantomStation pendant la recherche
et rend la main à la fenêtre principale quand on la ferme."""
import sys, threading, time, tkinter as tk, unittest
from pathlib import Path
from unittest import mock

L = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(L / 'vendor' / 'interface'), str(L)]
import phantom_controllers as pc
try:
    import customtkinter  # noqa: F401  (fourni par le paquet portable dans vendor/interface)
except ImportError:
    raise unittest.SkipTest('customtkinter indisponible')

MANETTE = [dict(id='path:\\\\?\\hid#vid_054c', name='DualSense', guid='00', ordinal=0)]


def boutons(fenetre, texte):
    vus = []
    def tous(w):
        for e in w.winfo_children():
            try:   # seulement les éléments CustomTkinter, pas leur texte intérieur
                if type(e).__module__.startswith('customtkinter') and e.cget('text') == texte: vus.append(e)
            except Exception: pass
            tous(e)
    tous(fenetre); return vus


class FenetreManettesTest(unittest.TestCase):
    def setUp(self):
        self.root = tk.Tk(); self.root.geometry('400x300+50+50')
        self.addCleanup(lambda: self.root.winfo_exists() and self.root.destroy())

    def tourner(self, secondes, jusqua=lambda: False):
        fin = time.time() + secondes; tours = 0
        while time.time() < fin and not jusqua():
            self.root.update(); tours += 1; time.sleep(0.01)
        return tours

    def test_recherche_lente_ne_fige_pas(self):
        def lente(platform):
            self.assertIsNot(threading.current_thread(), threading.main_thread())
            time.sleep(2.5); return MANETTE
        with mock.patch.object(pc, 'enumerate_devices', side_effect=lente), \
             mock.patch.object(pc, 'choices', return_value=['auto'] * 4), \
             mock.patch.object(pc, 'save_choices') as enregistre:
            fenetre = pc.show_settings(self.root)
            debut = time.time(); tours = self.tourner(0.8)
            self.assertLess(time.time() - debut, 1.5)            # l'ouverture n'attend pas la recherche
            self.assertGreater(tours, 20)                        # l'interface tourne pendant la recherche
            boutons(fenetre, 'Enregistrer')[0].invoke()
            enregistre.assert_not_called()                       # rien d'enregistré avant la fin
            self.tourner(6, lambda: len(boutons(fenetre, 'Joueur 1 · Port 1')) == 1)
            self.tourner(0.3)
            self.assertEqual(len(boutons(fenetre, 'Joueur 1 · Port 1')), 1)
            boutons(fenetre, 'Enregistrer')[0].invoke()
            enregistre.assert_called_once_with('DC', ['auto'] * 4)
            boutons(fenetre, 'Fermer')[0].invoke()
            self.tourner(0.6)
            self.assertFalse(fenetre.winfo_exists())
            self.assertEqual(self.root.focus_get(), self.root)   # la fenêtre principale reprend la main

    def test_recherche_bloquee_ne_bloque_pas(self):
        libere = threading.Event()
        def bloquee(platform): libere.wait(10); return []
        self.addCleanup(libere.set)
        with mock.patch.object(pc, 'enumerate_devices', side_effect=bloquee), \
             mock.patch.object(pc, 'choices', return_value=['auto'] * 4), \
             mock.patch.object(pc, 'DETECTION_TIMEOUT_MS', 600):
            fenetre = pc.show_settings(self.root)
            self.tourner(1.5)
            self.assertEqual(len(boutons(fenetre, 'Joueur 1 · Port 1')), 1)   # ports affichés malgré tout
            etat = [w for w in fenetre.winfo_children()[0].winfo_children() if type(w).__name__ == 'CTkLabel'
                    and 'Détection' in str(w.cget('text'))]
            self.assertTrue(any('ne répond pas' in w.cget('text') for w in etat), [w.cget('text') for w in etat])
            fenetre.protocol('WM_DELETE_WINDOW')                 # fermer par la croix
            fenetre.tk.call(fenetre.protocol('WM_DELETE_WINDOW'))
            self.tourner(0.4); self.assertFalse(fenetre.winfo_exists())
            libere.set(); self.tourner(0.3)


    def combos(self, fenetre):
        vus = []
        def tous(w):
            for e in w.winfo_children():
                if type(e).__name__ == 'CTkComboBox' and e.cget('width') == 440: vus.append(e)
                tous(e)
        tous(fenetre); return vus

    def test_manettes_branchees_mises_en_1_et_2(self):
        deux = [dict(id='path:a', name='DualSense', guid='00', ordinal=0),
                dict(id='path:b', name='Manette Xbox', guid='01', ordinal=0)]
        with mock.patch.object(pc, 'enumerate_devices', return_value=deux), \
             mock.patch.object(pc, 'choices', return_value=['auto'] * 4), \
             mock.patch.object(pc, 'save_choices') as enregistre:
            fenetre = pc.show_settings(self.root)
            self.tourner(3, lambda: len(self.combos(fenetre)) == 4)
            ports = self.combos(fenetre)
            self.assertEqual([c.get() for c in ports], ['DualSense · 1 (automatique)', 'Manette Xbox · 1 (automatique)',
                                                       'Automatique', 'Automatique'])
            boutons(fenetre, 'Enregistrer')[0].invoke()
            enregistre.assert_called_with('DC', ['auto'] * 4)    # reste automatique : suit la manette branchée
            ports[1].set('Aucun périphérique'); ports[0].set('Manette Xbox · 1')   # modifiable
            boutons(fenetre, 'Enregistrer')[0].invoke()
            enregistre.assert_called_with('DC', ['path:b', 'none', 'auto', 'auto'])

    def test_manette_epinglee_pas_redonnee(self):
        deux = [dict(id='path:a', name='DualSense', guid='00', ordinal=0),
                dict(id='path:b', name='Manette Xbox', guid='01', ordinal=0)]
        with mock.patch.object(pc, 'enumerate_devices', return_value=deux), \
             mock.patch.object(pc, 'choices', return_value=['auto', 'path:a', 'auto', 'auto']):
            fenetre = pc.show_settings(self.root)
            self.tourner(3, lambda: len(self.combos(fenetre)) == 4)
            self.assertEqual([c.get() for c in self.combos(fenetre)],
                             ['Manette Xbox · 1 (automatique)', 'DualSense · 1', 'Automatique', 'Automatique'])


if __name__ == '__main__':
    unittest.main()
