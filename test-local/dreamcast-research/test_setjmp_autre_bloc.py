"""setjmp rangé dans un autre programme, et blocs traduits plusieurs à la fois.

Jet Set Radio (12/12/2026) : son setjmp (0x8C013A68) est dans un programme,
ses tâches dans un autre. Chaque changement de tâche en créait une nouvelle,
jusqu'à la 65e, sans place. Programmes SH-4 refaits ici."""
import struct
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE / 'dcrecomp/tools')]
import apprentissage as a
import static_recompile as sr

mots = lambda *m: struct.pack('<%dH' % len(m), *m)
LIB, JEU, BOOT = 0x8C100000, 0x8C200000, 0x8C010000
# mov.l r15,@r4 ; mov.l r14,@(4,r4) ; sts pr,r0 ; mov.l r0,@(8,r4) ; rts ; mov #0,r0
SETJMP = mots(0x24F2, 0x14E1, 0x002A, 0x1402, 0x000B, 0xE000)
AUTRE = mots(0x24E2, 0x14E1, 0x002A, 0x1402, 0x000B, 0xE000)      # ne garde pas la pile
FIN = mots(0x000B, 0x0009)


def appel(cible):       # sts.l pr,@-r15 ; mov.l K,r3 ; jsr @r3 ; nop ; lds.l @r15+,pr ; rts ; nop ; nop ; K
    return mots(0x4F22, 0xD303, 0x430B, 9, 0x4F26, 0x000B, 9, 9) + struct.pack('<I', cible)


def bloc(base, data, **plus):
    return {'base': base, 'data': data, 'file': f'bloc-{base:012x}.bin', 'targets': {base}, 'disc': False, **plus}


class SetjmpAutreBloc(unittest.TestCase):
    def traduire(self, data, externes):
        c = sr.SH4Recompiler(data, JEU)
        c.functions = {JEU: {'end': JEU + len(data)}}
        c.mid_entries, c.mid_entry_addrs, c.entry_hints = {}, set(), set()
        with patch.object(sr, 'SETJMP_SITES', True), patch.object(sr, 'SETJMP_EXTERNES', frozenset(externes)):
            return c.recompile_function(JEU, c.functions[JEU], None), c._setjmp_continuations()

    def test_l_appel_devient_un_point_de_reprise(self):
        code, suites = self.traduire(appel(LIB), {LIB})
        self.assertIn('phantom_setjmp_slot(cpu)', code)
        self.assertEqual(suites, {JEU + 8})
        code, suites = self.traduire(appel(LIB), ())
        self.assertNotIn('phantom_setjmp_slot(cpu)', code)
        self.assertEqual(suites, set())

    def test_une_adresse_du_meme_bloc_est_relue_jamais_crue(self):
        data = appel(JEU + 20) + AUTRE
        self.assertNotIn('phantom_setjmp_slot(cpu)', self.traduire(data, {JEU + 20})[0])
        self.assertIn('phantom_setjmp_slot(cpu)', self.traduire(appel(JEU + 20) + SETJMP, ())[0])

    def test_recherche_dans_les_autres_blocs(self):
        lib, jeu = bloc(LIB, FIN + SETJMP), bloc(JEU, appel(LIB + 4))
        trouve = lambda *b, boot=FIN: a.setjmp_entre_blocs(list(b), boot)
        self.assertEqual(trouve(lib, jeu), {a._key(jeu): [LIB + 4]})
        self.assertEqual(trouve(bloc(LIB, FIN + AUTRE), jeu), {})
        self.assertEqual(trouve(lib, boot=appel(LIB + 4)), {'': [LIB + 4]})
        self.assertEqual(trouve(bloc(JEU, appel(BOOT + 4)), boot=FIN + SETJMP), {a._key(bloc(JEU, appel(BOOT + 4))): [BOOT + 4]})
        self.assertEqual(trouve(bloc(LIB, FIN + SETJMP, virtuel=0x01C00000), jeu), {})

    def test_un_setjmp_decouvert_fait_retraduire_le_bloc(self):
        vus = []
        def recompile(*args, **options): vus.append(options); raise StopIteration
        with tempfile.TemporaryDirectory() as dossier:
            b = bloc(JEU, appel(LIB))
            for setjmp in ((), (LIB,), (LIB,)):
                with self.assertRaises(StopIteration):
                    a._traduire_bloc(b, Path(dossier), recompile, 'essai', setjmp)
            self.assertEqual(vus, [{}, {'setjmp_externes': '8C100000'}, {'setjmp_externes': '8C100000'}])
            def bon(binaire, src, inc, *args, **options): vus.append(options)
            vus.clear()
            for setjmp in ((), (), (LIB,), (LIB,)): a._traduire_bloc(b, Path(dossier), bon, 'essai', setjmp)
            self.assertEqual(vus, [{}, {'setjmp_externes': '8C100000'}])


class BlocsEnParallele(unittest.TestCase):
    def test_meme_resultat_et_vraiment_ensemble(self):
        blocs = [bloc(JEU + (i << 16), FIN * (i + 1)) for i in range(4)]
        ensemble = threading.Barrier(4, timeout=20)
        def recompile(*args, **options): ensemble.wait()
        def ranger(b, work, recompile, stage, translator='', setjmp=()): return [(b['base'], tuple(setjmp))]
        with tempfile.TemporaryDirectory() as dossier, patch.object(a, 'translate_block', ranger):
            lignes = a.translate_blocks(blocs, Path(dossier), recompile, Path(dossier), 'essai',
                                        {a._key(blocs[2]): [LIB]}, 4)
        self.assertEqual(lignes, [(b['base'], (LIB,) if b is blocs[2] else ()) for b in blocs])

    def test_le_registre_garde_suit_les_octets_et_les_metadonnees(self):
        faits = []
        def calcul(metadata, data, prefix):
            faits.append((metadata['n'], data)); return {'entries': [{'n': metadata['n'], 'o': len(data)}]}
        with patch.object(a, 'registry_from_metadata', calcul), patch.dict(a._REGISTRES, clear=True):
            premier, texte = a._registre(b'{"n": 1}', b'ab', 'Lx')
            premier['entries'][0]['n'] = 'abime par un appelant'
            self.assertEqual(a._registre(b'{"n": 1}', b'ab', 'Lx'), ({'entries': [{'n': 1, 'o': 2}]}, texte))
            self.assertEqual(len(faits), 1)
            for metadonnees, data, prefix in ((b'{"n": 2}', b'ab', 'Lx'), (b'{"n": 2}', b'abc', 'Lx'),
                                              (b'{"n": 2}', b'abc', 'Ly')):
                registre, texte = a._registre(metadonnees, data, prefix)
                self.assertEqual(registre['entries'], [{'n': 2, 'o': len(data)}])
                self.assertIn('"o":%d' % len(data), texte)
            self.assertEqual(len(faits), 4)

    def test_une_erreur_arrete_la_construction(self):
        def recompile(*args, **options): raise RuntimeError('traduction impossible')
        with tempfile.TemporaryDirectory() as dossier, self.assertRaisesRegex(RuntimeError, 'impossible'):
            a.translate_blocks([bloc(JEU, FIN), bloc(LIB, FIN)], Path(dossier), recompile, Path(dossier), 'essai', None, 2)


if __name__ == '__main__':
    unittest.main()
