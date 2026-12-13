"""Le code traduit est compilé sans informations de débogage, mais garde le nom
de ses fonctions (13/12/2026 : 701 Mo pour Sonic Adventure, dont 70 % de
débogage que rien ne lisait)."""
import os, re, struct, subprocess, tempfile, unittest
from pathlib import Path

ICI = Path(__file__).resolve().parent
CLANG = next((p for p in (ICI.parents[1] / 'toolchain/bin/clang.exe',
                          ICI.parents[2] / 'toolchain/bin/clang.exe') if p.exists()), None)


def options_du_code_traduit():
    texte = (ICI / 'pal-prototype/CMakeLists.txt').read_text(encoding='utf-8')
    m = re.search(r'target_compile_options\(pal_probe PRIVATE (-O1[^)]*)\)', texte)
    return m.group(1).split()


def sections_et_symboles(objet: bytes):
    nb, _, symboles, total = struct.unpack_from('<HIII', objet, 2)
    chaines = symboles + 18 * total

    def nom(brut):
        if brut[:4] == b'\0\0\0\0':
            o = chaines + struct.unpack('<I', brut[4:])[0]
            return objet[o:objet.index(b'\0', o)].decode()
        if brut[:1] == b'/':
            o = chaines + int(brut[1:].rstrip(b'\0'))
            return objet[o:objet.index(b'\0', o)].decode()
        return brut.rstrip(b'\0').decode()
    sections = [nom(objet[20 + 40 * i:28 + 40 * i]) for i in range(nb)]
    noms, i = [], 0
    while i < total:
        s = objet[symboles + 18 * i:symboles + 18 * i + 18]
        noms.append(nom(s[:8])); i += 1 + s[17]
    return sections, noms


@unittest.skipUnless(CLANG, 'clang absent')
class SansDebogage(unittest.TestCase):
    def compile(self, options):
        with tempfile.TemporaryDirectory() as d:
            c = Path(d, 'x.c'); o = Path(d, 'x.o')
            c.write_text('int g;\nint func_8C010000(int a){g+=a;return g;}\n'
                         '__attribute__((noinline)) static int func_8C010020(int a){return g*a;}\n'
                         'int func_8C010040(int a){return func_8C010020(a+1)+1;}\n')
            subprocess.run([str(CLANG), '-g', *options, '-c', str(c), '-o', str(o)], check=True, capture_output=True)
            return sections_et_symboles(o.read_bytes())

    def test_options(self):
        self.assertIn('-g0', options_du_code_traduit())

    def test_plus_de_debogage_mais_les_noms(self):
        sections, noms = self.compile(options_du_code_traduit())
        self.assertFalse([s for s in sections if s.startswith('.debug_')])
        for f in ('func_8C010000', 'func_8C010020', 'func_8C010040'):
            self.assertIn(f, noms)

    def test_le_temoin_voit_le_debogage(self):
        sections, _ = self.compile([o for o in options_du_code_traduit() if o != '-g0'])
        self.assertTrue([s for s in sections if s.startswith('.debug_')])


if __name__ == '__main__':
    unittest.main()
