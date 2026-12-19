"""Windows CE : une interruption attend la fin d'une opération indivisible.

Le noyau de Windows CE range ses opérations indivisibles (InterlockedXxx, prise
et remise d'un bloc dans une réserve) entre 0x5B80 et 0x5C00 et les fait
recommencer quand une interruption les coupe (SPC ramené au début de la tranche
de 8 octets). Le code natif ne peut pas recommencer : il reprendrait au milieu,
et après un changement de tâche deux tâches pouvaient prendre le même bloc
(Nightmare Creatures II, 16/12/2026 : un appel système revenait à l'adresse de
retour d'une autre tâche, puis à 0). sh4_poll_irq ne livre donc rien tant que
cpu->pc est dans cette zone.

Ces essais lisent le vrai sh4_cpu.c : la fonction zone_indivisible est compilée
telle quelle, et sa place dans sh4_poll_irq est vérifiée. Aucun jeu ni disque.
"""
from pathlib import Path
import os
import re
import shutil
import subprocess
import tempfile
import unittest

LAB = Path(__file__).resolve().parent
ENGINE = Path(os.environ.get('PHANTOM_DC_ENGINE_DIR') or LAB / 'dcrecomp')
BUNDLED = LAB.parents[1] / 'toolchain/bin/clang.exe'
CLANG = os.environ.get('PHANTOM_DC_CLANG') or (str(BUNDLED) if BUNDLED.is_file() else shutil.which('clang'))


def source():
    return (ENGINE / 'src/recompiler/sh4_cpu.c').read_text(encoding='utf-8-sig')


def extract_function(text, signature):
    start = text.index(signature)
    end = text.index('{', start) + 1
    depth = 1
    while depth:
        depth += (text[end] == '{') - (text[end] == '}')
        end += 1
    return text[start:end]


def body(text, signature):
    return extract_function(text, signature)


HARNESS = r'''
#include "recompiler/sh4_cpu.h"
#include <stdio.h>
static int g_instruction_exceptions;
%s
int main(void) {
    SH4CPU cpu = {0};
    static const struct { int wince; uint32_t pc; int attendu; } cas[] = {
        {1, 0x00005B7Fu, 0}, {1, 0x00005B80u, 1}, {1, 0x00005B90u, 1}, {1, 0x00005BB0u, 1},
        {1, 0x00005BFEu, 1}, {1, 0x00005BFFu, 1}, {1, 0x00005C00u, 0}, {1, 0x00000000u, 0},
        {1, 0x8C015556u, 0}, {1, 0x01E18EDCu, 0}, {1, 0x80005B90u, 0}, {1, 0xFFFFFDFFu, 0},
        {0, 0x00005B80u, 0}, {0, 0x00005B90u, 0}, {0, 0x00005BFFu, 0},
    };
    int fautes = 0;
    for (unsigned i = 0; i < sizeof cas / sizeof cas[0]; i++) {
        g_instruction_exceptions = cas[i].wince;
        cpu.pc = cas[i].pc;
        int vu = zone_indivisible(&cpu) != 0;
        if (vu != cas[i].attendu) { printf("FAUX wince=%%d pc=%%08X vu=%%d\n", cas[i].wince, cas[i].pc, vu); fautes++; }
    }
    printf("%%s\n", fautes ? "ECHEC" : "OK");
    return fautes != 0;
}
'''


class ZoneIndivisibleSource(unittest.TestCase):
    def setUp(self):
        self.text = source()
        self.poll = body(self.text, 'void sh4_poll_irq(SH4CPU *cpu) {')

    def test_garde_avant_toute_livraison(self):
        garde = self.poll.find('if (zone_indivisible(cpu)) return;')
        self.assertGreater(garde, 0, 'garde absente de sh4_poll_irq')
        self.assertLess(garde, self.poll.index('tmu_deliver(cpu)'))
        self.assertLess(garde, self.poll.index('g_irq_handler(cpu);'))

    def test_horloges_avant_la_garde(self):
        # Le son et le balayage avancent même pendant l'attente.
        garde = self.poll.index('if (zone_indivisible(cpu)) return;')
        self.assertLess(self.poll.index('dc_spg_poll('), garde)

    def test_une_seule_porte_de_livraison(self):
        # Toute livraison passe par sh4_poll_irq, donc par la garde.
        hors = self.text.replace(self.poll, '')
        self.assertEqual(re.findall(r'\btmu_deliver\(cpu\)', hors), [])
        self.assertEqual(re.findall(r'\bg_irq_handler\(cpu\)', hors), [])
        self.assertIn('sh4_poll_irq(cpu);', body(self.text, 'void sh4_sr_written(SH4CPU *cpu, uint32_t old_sr) {'))


@unittest.skipUnless(CLANG, 'native clang compiler required')
class ZoneIndivisibleNatif(unittest.TestCase):
    def test_bornes_de_la_zone(self):
        fonction = extract_function(source(), 'static int zone_indivisible(const SH4CPU *cpu) {')
        with tempfile.TemporaryDirectory(prefix='phantom-zone-') as dossier:
            dossier = Path(dossier)
            (dossier / 'zone.c').write_text(HARNESS % fonction, encoding='utf-8')
            env = os.environ.copy()
            env['PATH'] = str(Path(CLANG).parent) + os.pathsep + env.get('PATH', '')
            for opt in ('-O0', '-O2'):
                exe = dossier / f'zone{opt}.exe'
                r = subprocess.run([str(CLANG), '-std=c11', opt, '-I', str(ENGINE / 'include'),
                                    str(dossier / 'zone.c'), '-o', str(exe)],
                                   cwd=dossier, env=env, capture_output=True, text=True, timeout=60)
                self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
                r = subprocess.run([str(exe)], cwd=dossier, capture_output=True, text=True, timeout=30)
                self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
                self.assertIn('OK', r.stdout)


if __name__ == '__main__':
    unittest.main()
