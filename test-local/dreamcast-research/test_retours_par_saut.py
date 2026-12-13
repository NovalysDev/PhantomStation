"""Une routine rend la main par un saut, ou son RTS part ailleurs que chez l'appelant.

Toy Commander (12/12/2026) : sa bibliothèque de matrices sauve PR dans r2 et
revient par `jmp @r2`. Le répartiteur exécutait la suite de l'appelant, puis
l'appelant natif la refaisait : la pile remontait à chaque tour, jusqu'au
gestionnaire d'interruption du jeu. Petits programmes SH-4 écrits ici,
traduits et exécutés par le vrai répartiteur généré."""
from pathlib import Path
import unittest
from unittest.mock import patch

import test_complete_guards as guards
import test_relocated_continuation as native

B = guards.BASE
NOP = 9
DEPART = r'''
    memcpy(live,data_0,sizeof data_0);
    c.pc=0x8c010000u;c.pr=0x8c0100f0u;c.sr=SR_MD;c.r[15]=0x8c03ff00u;c.r[8]=0x87654321u;
    SH4CPU before=c;
'''
FIN = r'''
    CHECK(c.r[15]==before.r[15]&&c.r[8]==before.r[8]);
    CHECK(c.pr==before.pr&&!stack_switches);
'''


def bsr(depuis, vers):
    return 0xB000 | ((vers - depuis - 4) // 2 & 0xFFF)


def bra(depuis, vers):
    return 0xA000 | ((vers - depuis - 4) // 2 & 0xFFF)


def image(morceaux, taille=0x100):
    mots = [NOP] * (taille // 2)
    for debut, suite in morceaux.items():
        for i, mot in enumerate(suite):
            mots[debut // 2 + i] = mot
    return guards.words(*mots)


# Deux appels de suite à la routine 0x20 ; r2 compte les passages après chacun.
APPELANT = [0x4F22, bsr(2, 0x20), NOP, 0x7201, bsr(8, 0x20), NOP, 0x7201, 0x4F26, 0x000B, NOP]
SUITES = (0x06, 0x0C)                 # retours d'appel, entrées connues du répartiteur


def programme(morceaux, mids=SUITES):
    donnees = image(morceaux)
    limites = sorted(morceaux) + [len(donnees)]
    fonctions = {B + a: {'end': B + b} for a, b in zip(limites, limites[1:])}
    entrees = {}
    for m in mids:
        proprietaire = max(a for a in morceaux if a <= m)
        entrees.setdefault(B + proprietaire, []).append(B + m)
    return guards.program(donnees, 'boot', fonctions, mids=entrees,
                          guarded=True, heavy=True, relocatable=True)


@unittest.skipUnless(guards.CLANG.is_file(), 'Native clang required')
class RetoursParSaut(unittest.TestCase):
    def executer(self, variante, corps, avant='', change=lambda code: code):
        # Les jeux livrés sont construits avec DCRECOMP_ABI_CHECK : une autre
        # branche du répartiteur, oubliée par la première version du correctif.
        normal = guards.CompleteNativeGuards.dispatcher
        for livre in (True, False):
            def dispatcher(banc, programme_boot):
                return ('#define DCRECOMP_ABI_CHECK 1\n' if livre else '') + avant + change(normal(banc, programme_boot))
            with self.subTest(jeu_livre=livre), \
                 patch.object(guards.CompleteNativeGuards, 'dispatcher', dispatcher):
                aide = native.RelocatedContinuation('runTest')
                self.addCleanup(aide.doCleanups)
                aide.native(variante, [], corps)

    def test_jmp_vers_l_appelant_est_un_retour(self):
        # 0x20 : sts pr,r3 ; push r8 ; bsr 0x40 ; jmp @r3 avec pop r8 dans son délai.
        variante = programme({0: APPELANT,
                              0x20: [0x032A, 0x2F86, bsr(0x24, 0x40), NOP, 0x432B, 0x68F6],
                              0x40: [0x000B, 0xE007]})
        self.executer(variante, DEPART + 'sh4_call_indirect(&c);CHECK(c.r[2]==2u&&c.r[0]==7u&&!unresolved_calls);' + FIN)

    def test_pile_remise_avant_le_saut_n_est_pas_un_changement_de_tache(self):
        # mov r15,r9 ; bsr 0x40 ; mov r9,r15 ; jmp @r3 : la pile a été chargée,
        # et PR garde la trace du bsr. Le retour doit remettre celui de l'appelant.
        with patch.object(guards.sr, 'SP_LOADS', True):
            variante = programme({0: APPELANT,
                                  0x20: [0x032A, 0x69F3, bsr(0x24, 0x40), NOP, 0x6F93, 0x432B, NOP],
                                  0x40: [0x000B, 0xE007]})
        self.executer(variante, DEPART + 'sh4_call_indirect(&c);CHECK(c.r[2]==2u&&!unresolved_calls&&sh4_sp_loads);' + FIN)

    def test_meme_adresse_mais_autre_pile_reste_un_saut(self):
        # La routine garde un mot sur la pile : ce n'est pas le cadre de l'appelant.
        # Le saut s'exécute donc comme un saut, sans le marquer comme un retour.
        variante = programme({0: [0x4F22, bsr(2, 0x20), NOP, 0x7201, 0x7F04, 0x4F26, 0x000B, NOP],
                              0x20: [0x032A, 0x2F86, 0x432B, NOP]}, mids=(0x06,))
        self.executer(variante, DEPART + r'''
    sh4_call_indirect(&c);
    CHECK(c.r[2]==2u&&stack_switches);
''')

    def test_rts_vers_une_autre_routine_y_continue(self):
        # 0x20 : sts pr,r3 ; mova 0x40,r0 ; lds r0,pr ; bra 0x60 (qui fait RTS).
        # 0x40 : r2 += 16, puis retour à l'appelant par jmp @r3.
        variante = programme({0: APPELANT,
                              0x20: [0x032A, 0xC707, 0x402A, bra(0x26, 0x60), NOP],
                              0x40: [0x7210, 0x432B, NOP],
                              0x60: [0x000B, 0xE107]})
        self.executer(variante, DEPART + 'sh4_call_indirect(&c);CHECK(c.r[2]==34u&&c.r[1]==7u&&!unresolved_calls);' + FIN)

    def test_une_tache_partie_et_revenue_pendant_l_appel_ne_cache_pas_la_suite(self):
        # Shenmue II (0x8C039B40, 13/12/2026) : PR est chargé au début avec
        # l'adresse de sa propre fin ; une interruption change de tâche dans un
        # appel intérieur, puis y revient. Le compteur global avait bougé, la
        # fin n'était pas exécutée : registres de la mer pris pour des fonctions.
        variante = programme({0: APPELANT,
                              0x20: [0x032A, 0xC707, 0x402A, bra(0x26, 0x60), NOP],
                              0x40: [0x7210, 0x432B, NOP],
                              0x60: [0x4F22, bsr(0x62, 0x80), NOP, 0x4F26, 0x000B, 0xE107],
                              0x80: [0x000B, NOP]}, mids=SUITES + (0x66,))
        essai = ('extern unsigned sh4_stack_switches; static unsigned parties;\n'
                 'static void partir(unsigned a){if(a==0x8c010080u){sh4_stack_switches+=2;parties++;}}\n')
        stub = 'bool sh4_stubbed_function(uint32_t a,uint32_t*v){(void)a;'
        self.executer(variante, DEPART + r'''
    sh4_call_indirect(&c);
    CHECK(parties==2u&&c.r[2]==34u&&c.r[1]==7u&&!unresolved_calls);
''' + FIN, avant=essai, change=lambda code: code.replace(stub, stub + 'partir(a);', 1))

    def test_l_appel_qui_change_lui_meme_de_tache_n_est_pas_suivi(self):
        # 0x20 rend la main ailleurs, sur une autre pile : phantom_stack_switched
        # a déjà fait tourner l'autre tâche. L'appelant reprend, rien de plus.
        variante = programme({0: [0x4F22, bsr(2, 0x20), NOP, 0x7201, 0x7F04, 0x4F26, 0x000B, NOP],
                              0x20: [0xC707, 0x402A, 0x2F86, 0x000B, NOP],
                              0x40: [0x7210, 0x000B, NOP]}, mids=(0x06,))
        essai = ('extern unsigned sh4_stack_switches; static unsigned bascules;\n'
                 '#define essai_bascule(c,a,b,d) ((void)(c),(void)(a),(void)(b),(void)(d),bascules++,sh4_stack_switches++)\n')
        self.executer(variante, DEPART + r'''
    sh4_call_indirect(&c);
    CHECK(bascules==1u&&c.r[2]==1u&&!unresolved_calls);
''' + FIN, avant=essai, change=lambda code: code.replace(' phantom_stack_switched(cpu,', ' essai_bascule(cpu,'))

    def test_rts_vers_un_code_inconnu_est_signale_une_fois(self):
        # r0 = 0x8C010100 : après le programme traduit.
        variante = programme({0: [0x4F22, bsr(2, 0x20), NOP, 0x7201, 0x4F26, 0x000B, NOP],
                              0x20: [0x402A, 0x000B, 0xE107]}, mids=(0x06,))
        self.executer(variante, DEPART + r'''
    c.r[0]=0x8c010100u;sh4_call_indirect(&c);
    CHECK(c.r[2]==1u&&unresolved_calls==1u);
''' + FIN)

    def test_retour_vers_un_appelant_plus_lointain_garde_l_ancien_chemin(self):
        # 0x40 revient directement chez l'appelant de 0x20 : pas de reprise ici.
        variante = programme({0: [0x4F22, bsr(2, 0x20), NOP, 0x7201, 0x4F26, 0x000B, NOP],
                              0x20: [0x032A, bsr(0x22, 0x40), NOP, 0x7210, 0x432B, NOP],
                              0x40: [0x432A, 0x000B, NOP]}, mids=(0x06, 0x26))
        self.executer(variante, DEPART + 'sh4_call_indirect(&c);CHECK(c.r[2]==17u&&!unresolved_calls);' + FIN)

    def test_entree_d_exception_n_a_pas_d_appelant(self):
        # Au vecteur VBR+0x100, PR est celui du code interrompu : y sauter n'est pas un retour.
        variante = programme({0: [0x7201, 0x000B, NOP], 0x20: [0x432B, NOP]}, mids=())
        self.executer(variante, DEPART + r'''
    c.vbr=0x8c00ff20u;c.pc=0x8c010020u;c.r[3]=c.pr=0x8c010000u;
    sh4_call_indirect(&c);CHECK(c.r[2]==1u);
''')

    def test_interrupteur_rend_l_ancien_comportement(self):
        variante = programme({0: APPELANT,
                              0x20: [0x032A, 0x2F86, bsr(0x24, 0x40), NOP, 0x432B, 0x68F6],
                              0x40: [0x000B, 0xE007]})
        self.executer(variante, DEPART + r'''
    _putenv("PHANTOM_CALL_FRAMES_DISABLE=1");
    sh4_call_indirect(&c);CHECK(c.r[2]>2u&&c.r[15]!=before.r[15]);
''')


@unittest.skipUnless(guards.CLANG.is_file(), 'Native clang required')
class FonctionsImpaires(unittest.TestCase):
    def test_constante_impaire_devant_un_appel_ne_coupe_pas_la_fonction(self):
        import io
        from contextlib import redirect_stdout
        # mov.l lit,r1 ; jsr @r1 ; le mot vaut B+0x29, au milieu d'une instruction.
        donnees = bytearray(image({0: [0x4F22, 0xD103, 0x410B, NOP, 0x4F26, 0x000B, NOP],
                                   0x20: [0x2F86, 0xE001, 0xE002, 0xE003, 0xE004, 0xE005, 0x68F6, 0x000B, NOP]}))
        donnees[0x10:0x14] = (B + 0x29).to_bytes(4, 'little')
        c = guards.sr.SH4Recompiler(bytes(donnees), B, {B + 0x20, B + 0x28})
        with redirect_stdout(io.StringIO()):
            c.find_functions()
        self.assertFalse([hex(a) for a in c.functions if a & 1])
        for adresse, fonction in c.functions.items():
            self.assertGreaterEqual(fonction['end'] - adresse, 2)


if __name__ == '__main__':
    unittest.main()
