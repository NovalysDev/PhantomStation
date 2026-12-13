"""Les parcours du programme lisent les sauts sans refabriquer le texte C.

Toy Story 2 (8 Mo) passait 6 minutes par tour d'apprentissage à chercher ses
fonctions, et 9,5 Go de mémoire à noter ses empreintes (13/12/2026). Le
résultat doit rester celui de l'ancien calcul, pour toutes les instructions."""
import importlib.util
import struct
import sys
import unittest
from pathlib import Path

OUTILS = Path(__file__).resolve().parent / "dcrecomp" / "tools"
sys.path.insert(0, str(OUTILS))
spec = importlib.util.spec_from_file_location("static_recompile_parcours", OUTILS / "static_recompile.py")
sr = importlib.util.module_from_spec(spec)
spec.loader.exec_module(sr)
import emission_identity as ei

BASE = 0x8C010000


def programme(*mots):
    return sr.SH4Recompiler(struct.pack("<%dH" % len(mots), *mots), BASE)


class Sauts(unittest.TestCase):
    def test_memes_reponses_pour_toutes_les_instructions(self):
        r = programme(*[0x0009] * 64)
        for op in range(0x10000):
            for pc in (BASE, BASE + 2, BASE + 0x7E, 0x8CFFFFFE):
                _, saut, cible, retard = r.recompile_instruction(op, pc)
                self.assertEqual(r._flow(op, pc), (saut, cible, retard), f"{op:04X} à {pc:08X}")

    def test_la_cible_suit_l_adresse(self):
        r = programme(*[0x0009] * 64)
        # bra +4 : la première lecture ne doit pas figer la cible.
        self.assertEqual(r._flow(0xA002, BASE)[1], BASE + 8)
        self.assertEqual(r._flow(0xA002, BASE + 0x100)[1], BASE + 0x108)
        self.assertEqual(r._flow(0x000B, BASE)[1], "rts")

    def test_les_parcours_ne_fabriquent_pas_de_texte(self):
        r = programme(0xE001, 0x8B01, 0x7001, 0x000B, 0x0009, 0x0009)
        r._flow(0xE001, BASE); r._flow(0x8B01, BASE); r._flow(0x7001, BASE)
        r._flow(0x000B, BASE); r._flow(0x0009, BASE)
        appels = []
        r._recompile_instruction = lambda *a, **k: appels.append(a)
        r.functions = {BASE: {"end": BASE + 12}}
        self.assertEqual(r._emittable_addrs(BASE, BASE + 12),
                         {BASE, BASE + 2, BASE + 4, BASE + 6, BASE + 10})
        r._external_branch_targets_by_owner()
        r._external_branch_targets_by_owner(include_slots=True)
        self.assertEqual(appels, [])


class Empreintes(unittest.TestCase):
    def capture(self):
        class Source:
            base, size = BASE, 64
            guarded_native_calls = False
            relocatable_code = False
        return ei.Capture(Source, BASE, [BASE])

    def test_une_instruction_garde_ce_qu_elle_a_note(self):
        c = self.capture()
        c.start(BASE); c.read(BASE, 2); c.read(BASE + 32, 4); c.read(BASE, 2)
        c.flow(BASE + 8, BASE + 8, BASE + 2)
        c.start(BASE + 2); c.start(BASE)          # revenir ne doit rien effacer
        n = c.nodes[BASE]
        self.assertEqual(sorted(n.reads), [(BASE, 2), (BASE + 32, 4)])
        self.assertEqual(sorted(n.next), [BASE + 2, BASE + 8])
        self.assertEqual(tuple(c.nodes[BASE + 2].next), (BASE + 4,))

    def test_lecture_hors_du_programme_refusee(self):
        c = self.capture(); c.start(BASE)
        with self.assertRaises(ValueError):
            c.read(BASE + 64, 2)

    def test_appels_suites_et_code(self):
        import re
        mots = lambda l: re.finditer(r"\w+|[^\w\s]", l)
        c = self.capture()
        c.start(BASE); c.read(BASE, 2); c.flow(BASE + 2)
        c.start(BASE + 2); c.read(BASE + 2, 2); c.flow()
        lignes = ["func_8C010020(cpu);", "func_8C010020(cpu);",
                  "func_8C010030(cpu); return;", "    func_8C010040(cpu); /* fall-through */"]
        r = c.finish(lignes, [BASE, BASE, BASE + 2, BASE + 2], mots)
        self.assertEqual(r["calls"], [0x8C010020, 0x8C010030])
        self.assertEqual(r["continuations"], [0x8C010030])
        self.assertEqual(r["reachable_instructions"], 2)
        self.assertEqual(r["samples"], [[BASE, 4]])
        self.assertEqual([i[0] for i in r["instructions"]], [BASE, BASE + 2])
        self.assertEqual(r["instructions"][0][2], [BASE + 2])
        # L'empreinte compte chaque ligne, même répétée.
        c2 = self.capture()
        c2.start(BASE); c2.read(BASE, 2); c2.flow(BASE + 2)
        c2.start(BASE + 2); c2.read(BASE + 2, 2); c2.flow()
        r2 = c2.finish(lignes[1:], [BASE, BASE + 2, BASE + 2], mots)
        self.assertNotEqual(r["implementation"], r2["implementation"])
        self.assertEqual(r["calls"], r2["calls"])

    def test_suite_hors_de_la_fonction(self):
        """La dernière instruction continue hors de ce qui a été émis."""
        c = self.capture()
        c.start(BASE); c.read(BASE, 2); c.flow(BASE + 2, BASE + 0x400)
        c.start(BASE + 2); c.read(BASE + 2, 2)
        r = c.finish([], [], None)
        self.assertEqual([i[2] for i in r["instructions"]], [[BASE + 2], []])
        self.assertEqual(r["reachable_instructions"], 2)

    def test_empreinte_inchangee(self):
        """Valeur calculée par l'ancienne version (ensembles et dictionnaires)."""
        import re
        mots = lambda l: re.finditer(r"\w+|[^\w\s]", l)
        c = self.capture()
        c.start(BASE); c.read(BASE, 2); c.read(BASE + 16, 4); c.flow(BASE + 6, BASE + 2)
        c.start(BASE + 2); c.read(BASE + 2, 2)
        c.start(BASE + 4); c.read(BASE + 4, 2); c.flow()
        c.start(BASE + 6); c.read(BASE + 6, 2); c.flow(BASE + 4)
        r = c.finish(["cpu->r[0] = 1;", "func_8C010020(cpu); return;", "return;"],
                     [BASE, BASE + 6, BASE + 4], mots)
        import hashlib, json
        self.assertEqual(hashlib.sha256(json.dumps(r, sort_keys=True).encode()).hexdigest(), ATTENDU)


ATTENDU = "8f356e78a55b6b81e4138e291f1bb2afc9149b36fb13215ab0ba5ca869ddafde"

if __name__ == "__main__":
    unittest.main()
