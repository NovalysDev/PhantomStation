"""--continue-past-end : la dernière fonction traduite continue après le binaire.

Un bloc appris s'arrête où sa capture s'arrête (fenêtre de mémoire, pages d'un
processus Windows CE), pas où le code s'arrête. Sans suite, la fonction qui
atteignait la fin finissait comme sur un RTS. Code SH-4 synthétique."""
import contextlib
import importlib.util
import io
import json
import os
from pathlib import Path
import struct
import subprocess
import tempfile
import unittest
from unittest.mock import patch

LAB = Path(__file__).resolve().parent
ROOT = LAB.parents[1]
CLANG = ROOT / 'toolchain/bin/clang.exe'
spec = importlib.util.spec_from_file_location('sh4_recomp_suite', LAB / 'dcrecomp/tools/static_recompile.py')
sr = importlib.util.module_from_spec(spec)
spec.loader.exec_module(sr)
BASE = 0x8c010000
# mov #1,r0 ; add #1,r0 ; add #1,r0 ; add #1,r0 - et plus rien : la capture finit là.
CODE = struct.pack('<4H', 0xE001, 0x7001, 0x7001, 0x7001)
FIN = BASE + len(CODE)


def traduire(option, code=CODE):
    with patch.object(sr, 'CONTINUE_PAST_END', option):
        return sr.SH4Recompiler(code, BASE).recompile_function(BASE, {'end': BASE + len(code)})


class SuiteApresBloc(unittest.TestCase):
    def test_sans_option_la_fin_du_binaire_ne_change_pas(self):
        self.assertNotIn(f'func_{FIN:08X}', traduire(False))

    def test_la_derniere_fonction_continue_par_le_relais_de_l_adresse_suivante(self):
        texte = traduire(True)
        self.assertIn(f'    func_{FIN:08X}(cpu); /* fall-through */', texte)
        compilateur = sr.SH4Recompiler(CODE, BASE)
        self.assertIn(f'__attribute__((musttail)) return func_{FIN:08X}(cpu); /* fall-through */',
                      compilateur.output_code(texte, heavy=True))

    def test_une_fin_par_saut_reste_sans_suite(self):
        # bra . ; nop : rien ne tombe après.
        code = struct.pack('<3H', 0xE001, 0xAFFE, 0x0009)
        self.assertNotIn('fall-through', traduire(True, code))

    def test_apres_un_rts_la_suite_n_est_que_du_code_mort(self):
        # mov #1,r0 ; rts ; nop. Comme quand une fonction suit, la détection de
        # fin ne lit pas « return; /* rts */ » : l'appel ajouté vient après le
        # return et ne s'exécute jamais (voir l'essai natif plus bas).
        texte = traduire(True, struct.pack('<3H', 0xE001, 0x000B, 0x0009))
        retour = texte.index('return; /* rts */')
        self.assertTrue(texte.find('fall-through') < 0 or texte.index('fall-through') > retour)

    def test_l_identite_emise_compte_l_appel_de_suite(self):
        compilateur = sr.SH4Recompiler(CODE, BASE)
        with patch.object(sr, 'CONTINUE_PAST_END', True), tempfile.TemporaryDirectory() as dossier, \
                contextlib.redirect_stdout(io.StringIO()):
            compilateur.find_functions()
            compilateur.recompile_stable(dossier)
            identite = json.loads((Path(dossier) / 'emission-identity-v3.json').read_text(encoding='utf-8'))
        proprietaire = identite['owners'][0]
        self.assertEqual(proprietaire['calls'], [FIN])
        derniere = proprietaire['instructions'][-1]
        self.assertEqual((derniere[0], derniere[3]), (FIN - 2, [FIN]))

    def test_les_essais_d_apprentissage_passent_l_option(self):
        texte = (LAB / 'build_pal_prototype.py').read_text(encoding='utf-8')
        debut = texte.index('LEARNING_OPTIONS = [')
        self.assertIn("'--continue-past-end'", texte[debut:texte.index(']', debut)])

    def executer(self, code, suites_attendues, r1_attendu):
        fin = BASE + len(code)
        gabarit = '''#include <stdint.h>
#include <stdio.h>
typedef struct { uint32_t r[16], pr, pc, sr; } SH4CPU;
static int suites;
void sh4_rts_completed(SH4CPU *cpu) { (void)cpu; }
void func_%08X(SH4CPU *cpu);
void func_%08X(SH4CPU *cpu) { suites++; cpu->r[1] = cpu->r[0]; }
''' % (fin, fin)
        principal = '''
int main(void) {
    SH4CPU cpu = {0};
    func_8C010000(&cpu);
    if (suites != %d || cpu.r[1] != %uu) { printf("suites=%%d r1=%%u\\n", suites, cpu.r[1]); return 1; }
    puts("PASS"); return 0;
}
''' % (suites_attendues, r1_attendu)
        compilateur = sr.SH4Recompiler(code, BASE)
        texte = compilateur.output_code(traduire(True, code), heavy=True)
        with tempfile.TemporaryDirectory(prefix='phantom-suite-bloc-') as temporaire:
            dossier = Path(temporaire)
            (dossier / 'suite.c').write_text(gabarit + texte + principal, encoding='utf-8')
            env = dict(os.environ, TEMP=str(dossier), TMP=str(dossier))
            construit = subprocess.run([str(CLANG), '-std=c11', '-O2', '-Werror=implicit-function-declaration',
                                        str(dossier / 'suite.c'), '-o', str(dossier / 'suite.exe')],
                                       capture_output=True, text=True, env=env, timeout=60)
            self.assertEqual(construit.returncode, 0, construit.stdout + construit.stderr)
            lance = subprocess.run([str(dossier / 'suite.exe')], capture_output=True, text=True, timeout=10)
            self.assertEqual(lance.returncode, 0, lance.stdout + lance.stderr)
            self.assertIn('PASS', lance.stdout)

    @unittest.skipUnless(CLANG.is_file(), 'compilateur natif requis')
    def test_a_l_execution_la_suite_est_appelee_apres_le_travail_du_bloc(self):
        self.executer(CODE, 1, 4)

    @unittest.skipUnless(CLANG.is_file(), 'compilateur natif requis')
    def test_a_l_execution_rien_ne_suit_un_rts(self):
        self.executer(struct.pack('<3H', 0xE001, 0x000B, 0x0009), 0, 0)


if __name__ == '__main__':
    unittest.main()
