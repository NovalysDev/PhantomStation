"""Un RTS rend la main plusieurs appels plus haut d'un seul coup.

Shenmue (13/12/2026) : ses scènes sont des scripts compilés, qui ont leur
propre pile (r13). L'entrée (0x8C3C6938) empile les registres de l'appelant,
puis appelle le script ; la pause (0x8C3C696C), appelée par le script, range
l'adresse de reprise, dépile ces registres et part chez l'appelant de l'entrée.
Le répartiteur y voyait un retour ordinaire : le script continuait aussitôt,
avec les registres d'un autre, appelait l'adresse 0 et le jeu s'arrêtait avant
son introduction.

Le vrai répartiteur généré, et la vraie remontée de threads.c. Aucun jeu."""
import os
from pathlib import Path
import re
import unittest

import test_complete_guards as guards
import test_retours_par_saut as sauts

HERE = Path(__file__).resolve().parent
THREADS = Path(os.environ.get('PHANTOM_TEST_THREADS') or HERE / 'pal-prototype/threads.c')
NOP = 9


def fonction(code, debut):
    """Le texte d'une fonction de threads.c, de sa première ligne à son accolade finale."""
    a = code.index(debut)
    return code[a:code.index('\n}\n', a) + 3]


def remontee():
    code = THREADS.read_text(encoding='utf-8')
    return ('#include <windows.h>\n#include <stdio.h>\n#include <string.h>\n#include "recompiler/sh4_cpu.h"\n'
            '#include "recompiler/sh4_call_frame.h"\n'
            'static uintptr_t perimes; static unsigned remontees;\n'
            'static void native_unwound(uintptr_t frame){perimes=frame;remontees++;}\n'
            + fonction(code, '__attribute__((naked, noreturn)) static void phantom_ctx_jump(')
            + fonction(code, 'static __attribute__((noinline)) void far_return(Sh4CallFrame *target) {'))


# Entrée et pause : les mots mêmes de 0x8C3C6938 à 0x8C3C697B, posés en 0x40.
ENTREE = [0x2F86, 0x2F96, 0x2FA6, 0x2FD6, 0x2FE6, 0x4F22, 0x6853, 0xC709, 0x184D, 0x186E, 0x180F, 0x5983, 0x5A84,
          0x5160, 0x5D61, 0x5E62, 0x410B, 0x5053, 0xE000, 0x4F26, 0x6EF6, 0x6DF6, 0x6AF6, 0x69F6, 0x000B, 0x68F6]
PAUSE = [0x528E, 0x012A, 0x1203, 0x1210, 0x12D1, 0x12E2, 0xAFF1, 0x6023]
E, P = 0x40, 0x74
# L'appelant : range r6 (l'état du script), appelle l'entrée, compte dans r2... qui ne survit
# pas à la pause (elle l'emploie) : le compte va dans r11, que personne d'autre ne touche.
APPELANT = [0x4F22, sauts.bsr(2, E), NOP, 0x7B01, 0x4F26, 0x000B, NOP]
MIDS = (0x06, 0x64, 0x66, P)
PREPARER = sauts.DEPART + r'''
    #define MOT(a,v) sh4_write32(&c,(a),(v))
    #define LU(a) sh4_read32(&c,(a))
    enum { SCRIPT = 0x8c020000u, ETAT = 0x8c021000u, PILE = 0x8c022000u };
    sh4_far_return = far_return;
    c.r[5]=SCRIPT; c.r[6]=ETAT; c.r[9]=0x99u; c.r[10]=0xaau; c.r[13]=0xddu; c.r[14]=0xeeu;
    MOT(SCRIPT+12,0x1111u); MOT(SCRIPT+16,0x2222u);
    MOT(ETAT,0x8c010090u); MOT(ETAT+4,PILE); MOT(ETAT+8,0x3333u);
    /* Les registres de l'appelant, sa pile et son retour sont ceux d'avant ; aucun appel ne reste en cours. */
    #define INTACT() CHECK(c.r[15]==before.r[15]&&c.r[8]==before.r[8]&&c.r[9]==0x99u&&c.r[10]==0xaau&&c.r[13]==0xddu&&c.r[14]==0xeeu); \
        CHECK(c.pr==before.pr&&!sh4_call_frames&&!unresolved_calls)
    #define ENCORE() do { c.pc=0x8c010000u; c.pr=before.pr; c.r[5]=SCRIPT; c.r[6]=ETAT; sh4_call_indirect(&c); } while (0)
'''
# Le script, en 0x90 : r12 compte ses pas. Pause par l'adresse rangée en @(60,r8).
SIMPLE = [0x4D22, 0x7C01, 0x518F, 0x410B, NOP, 0x7C10, 0x4D26, 0x000B, NOP]
# Le même, qui appelle un second script (0xB0) où se fait la pause.
DOUBLE = [0x4D22, 0x7C01, sauts.bsr(0x94, 0xB0), NOP, 0x7C10, 0x4D26, 0x000B, NOP]


@unittest.skipUnless(guards.CLANG.is_file(), 'Native clang required')
class RetourLointain(unittest.TestCase):
    executer = sauts.RetoursParSaut.executer

    def jouer(self, morceaux, mids, corps, change=lambda code: code):
        base = {0: APPELANT, E: ENTREE, P: PAUSE}
        self.executer(sauts.programme({**base, **morceaux}, mids=MIDS + mids), PREPARER + corps,
                      avant=remontee(), change=change)

    def test_la_pause_rend_la_main_a_l_appelant_de_l_entree(self):
        self.jouer({0x90: SIMPLE}, (0x9A,), r'''
    sh4_call_indirect(&c);
    CHECK(c.r[12]==1u&&c.r[11]==1u&&remontees==1u);          /* le script s'est arrêté à sa pause */
    CHECK(LU(ETAT)==0x8c01009au&&LU(ETAT+4)==PILE-4u&&LU(ETAT+8)==0x3333u);
    INTACT();
    ENCORE();                                                /* et reprend où il en était */
    CHECK(c.r[12]==17u&&c.r[11]==2u&&remontees==1u&&c.r[0]==0u);
    INTACT();
''')

    def test_la_pause_dans_un_script_appele_par_un_script(self):
        self.jouer({0x90: DOUBLE, 0xB0: SIMPLE}, (0x98, 0xBA), r'''
    sh4_call_indirect(&c);
    CHECK(c.r[12]==2u&&c.r[11]==1u&&remontees==1u&&LU(ETAT+4)==PILE-8u);
    INTACT();
    ENCORE();
    CHECK(c.r[12]==34u&&c.r[11]==2u&&remontees==1u);
    INTACT();
''')

    def test_mille_pauses_ne_creusent_pas_la_pile_native(self):
        # Le script tourne sans fin : une pause par tour.
        boucle = [0x7C01, 0x518F, 0x410B, NOP, sauts.bra(0x98, 0x90), NOP]
        self.jouer({0x90: boucle}, (0x98,), r'''
    sh4_call_indirect(&c); uintptr_t creux=observed_stack_min;
    for (int i=1;i<1000;i++) ENCORE();
    CHECK(c.r[12]==1000u&&c.r[11]==1000u&&remontees==1000u&&observed_stack_min==creux);
    INTACT();
''')

    def test_sans_la_remontee_le_script_continuait(self):
        # Le défaut d'origine, tel qu'il était : le pas d'après la pause est fait aussitôt.
        self.jouer({0x90: SIMPLE}, (0x9A,), r'''
    sh4_far_return = 0; c.r[13]=0x8c023000u; MOT(0x8c023000u,0x8c010064u);   /* ce que le script dépile à tort */
    sh4_call_indirect(&c);
    CHECK(c.r[12]==17u&&!remontees);
''')

    def test_le_choix_de_l_appel_ou_revenir(self):
        # Les cadres seuls : qui sh4_far_return reçoit-il, et quand.
        self.jouer({0x90: SIMPLE}, (0x9A,), r'''
    sh4_far_return = noter;
    #define CADRE(n,o,r,s) Sh4CallFrame n = { o, r, s, 0 }
    CADRE(loin,0,0x8c010100u,0x8c030000u); CADRE(autre,&loin,0x8c010100u,0x8c02ff00u);
    CADRE(milieu,&autre,0x8c010200u,0x8c02ffc0u); CADRE(moi,&milieu,0x8c010300u,0x8c02ffa0u);
    CADRE(exc,&autre,1u,0x8c02ffc0u); CADRE(dessus,&exc,0x8c010300u,0x8c02ffa0u);
    #define ICI(a,s) (note=0, c.pc=c.pr=(a), c.r[15]=(s))
    ICI(0x8c010100u,0x8c030000u); CHECK(sh4_return_elsewhere(&c,&moi)==0&&note==&loin);     /* même retour, autre pile : sauté */
    ICI(0x8c010200u,0x8c02ffc0u); CHECK(sh4_return_elsewhere(&c,&moi)==0&&note==&milieu);
    ICI(0x8c010200u,0x8c02ffc4u); CHECK(sh4_return_elsewhere(&c,&moi)==0&&!note);           /* la pile n'est pas la sienne */
    ICI(0x8c010100u,0x8c030000u); CHECK(sh4_return_elsewhere(&c,&dessus)==0&&!note);        /* une exception entre les deux */
    ICI(0x8c010300u,0x8c02ffa0u); CHECK(sh4_return_elsewhere(&c,&moi)==0&&!note);           /* retour normal */
    ICI(0x8c010400u,0x8c02ffa0u); CHECK(sh4_return_elsewhere(&c,&moi)==1&&!note);           /* suite ailleurs */
    ICI(0x8c010100u,0x8c030000u); sh4_return_follow=0; CHECK(sh4_return_elsewhere(&c,&moi)==0&&!note); sh4_return_follow=1;
    sh4_far_return=0; CHECK(sh4_return_elsewhere(&c,&moi)==0&&!note);
''', change=lambda code: 'static Sh4CallFrame *note; static void noter(Sh4CallFrame *f){note=f;}\n' + code)

    def test_les_registres_natifs_de_l_appelant_reviennent(self):
        natif = r'''
static int suivi; static volatile int vi=3; static volatile double vd=1.5; static volatile int loin=1;
static __attribute__((noinline)) double user(Sh4CallFrame *f,int n){
    double a=vd*n,b=vd+n,d=vd-n,e=vd*2,g=vd*3,h=vd*5; int i=vi*n,j=vi+n,k=vi-n,l=vi*7,m=vi*11,o=vi*13;
    if(n)a+=user(f,n-1); else if(loin)far_return(f);
    return a*b+d*e+g*h+i*j+k*l+m*o;
}
static __attribute__((noinline)) double garder(int avec){
    Sh4CallFrame f={0,0x8c010100u,0,0}; loin=avec;
    double a=vd+1,b=vd+2,d=vd+3,e=vd+4,g=vd+5,h=vd+6,p=vd+7; int i=vi+1,j=vi+2,k=vi+3,l=vi+4,m=vi+5,o=vi+6,q=vi+7,r=vi+8,t=vi+9,u=vi+10;
    sh4_call_frames=0; user(&f,12); suivi=sh4_call_frames==&f; sh4_call_frames=0;
    /* Rangées une à une : le compilateur doit garder chaque valeur pendant l'appel. */
    volatile double x[7]; volatile int y[10];
    x[0]=a;x[1]=b;x[2]=d;x[3]=e;x[4]=g;x[5]=h;x[6]=p;
    y[0]=i;y[1]=j;y[2]=k;y[3]=l;y[4]=m;y[5]=o;y[6]=q;y[7]=r;y[8]=t;y[9]=u;
    double somme=0; for(int z=0;z<7;z++)somme+=x[z]*(z+2); for(int z=0;z<10;z++)somme+=(double)y[z]*(z*z+17); return somme;
}
'''
        self.jouer({0x90: SIMPLE}, (0x9A,), r'''
    double sans=garder(0); CHECK(!suivi); double avec=garder(1);
    CHECK(sans==avec&&remontees==1u&&perimes&&suivi);        /* l'appel en cours est celui où l'on revient */
''', change=lambda code: natif + code)

    def test_un_appel_introuvable_garde_l_ancien_chemin(self):
        # Un cadre qui n'est pas dans cette pile, puis celui d'un appel déjà rendu.
        ailleurs = 'static Sh4CallFrame dehors; static __attribute__((noinline)) uintptr_t mort(void){volatile Sh4CallFrame f={0}; return (uintptr_t)&f;}\n'
        self.jouer({0x90: SIMPLE}, (0x9A,), r'''
    far_return(&dehors); volatile uintptr_t rendu=mort(); far_return((Sh4CallFrame *)rendu);
    CHECK(!remontees);
''', change=lambda code: ailleurs + code)


if __name__ == '__main__':
    unittest.main()
