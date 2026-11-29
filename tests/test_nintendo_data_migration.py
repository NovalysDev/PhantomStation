"""Windows regression checks against the actual standalone C# migration helper."""
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
CSC = Path(os.environ.get('WINDIR', r'C:\Windows')) / 'Microsoft.NET/Framework64/v4.0.30319/csc.exe'

HARNESS = r'''
using System;
using System.IO;
HELPER
class MigrationTest {
    static void Check(bool value, string message) { if (!value) throw new Exception(message); }
    static void Put(string path, string value) {
        Directory.CreateDirectory(Path.GetDirectoryName(path)); File.WriteAllText(path, value);
    }
    static void Main(string[] args) {
        string root=args[0], cache=Path.Combine(root,"cache"), saves=Path.Combine(root,"documents"), profile=Path.Combine(root,"profile");
        Directory.CreateDirectory(cache); Directory.CreateDirectory(saves); Directory.CreateDirectory(profile);
        string game=Path.Combine(cache,"synthetic.exe");
        if (args.Length > 1) {
            try { PhantomNintendoData.MigrateLegacy(game,saves,false); }
            catch (IOException) { Console.WriteLine("PASS: junction refused"); return; }
            throw new Exception("A junction was accepted");
        }
        PhantomNintendoData.MigrateLegacy(game,saves,false);
        Check(!Directory.Exists(Path.Combine(saves,"datas")),"Empty migration created files");
        Put(Path.Combine(cache,"datas","states","synthetic.rrstate"),"legacy-state");
        Put(Path.Combine(cache,"datas","fallbacks","synthetic.rrfb"),"legacy-feedback");
        Put(Path.Combine(cache,"datas","config.ini"),"legacy-config");
        Put(Path.Combine(saves,"datas","config.ini"),"current-config");
        PhantomNintendoData.MigrateLegacy(game,profile,true);
        Check(!Directory.Exists(Path.Combine(profile,"datas")),"Selected profile imported default data");
        PhantomNintendoData.MigrateLegacy(game,saves,false);
        Check(File.ReadAllText(Path.Combine(saves,"datas","states","synthetic.rrstate"))=="legacy-state","State was not migrated");
        Check(File.ReadAllText(Path.Combine(saves,"datas","fallbacks","synthetic.rrfb"))=="legacy-feedback","Hints were not migrated");
        Check(File.ReadAllText(Path.Combine(saves,"datas","config.ini"))=="current-config","Existing config overwritten");
        Put(Path.Combine(cache,"datas","states","synthetic.rrstate"),"new-legacy-state");
        PhantomNintendoData.MigrateLegacy(game,saves,false);
        Check(File.ReadAllText(Path.Combine(saves,"datas","states","synthetic.rrstate"))=="legacy-state","Repeated migration overwrote destination");
        Check(File.ReadAllText(Path.Combine(cache,"datas","states","synthetic.rrstate"))=="new-legacy-state","Original changed");
        Check(Directory.GetFiles(saves,"*.part",SearchOption.AllDirectories).Length==0,"Temporary files remained");
        bool rejected=false;
        string nested=Path.Combine(cache,"datas","nested"); Directory.CreateDirectory(nested);
        try { PhantomNintendoData.MigrateLegacy(game,nested,false); } catch(IOException) { rejected=true; }
        Check(rejected,"Nested migration accepted");
        Console.WriteLine("PASS: missing-only migration, profile isolation, source preservation, repeat, nested guard");
    }
}
'''


@unittest.skipUnless(os.name == 'nt' and CSC.is_file(), 'Windows .NET Framework compiler required')
class NintendoMigrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temporary = tempfile.TemporaryDirectory(prefix='phantom-nintendo-migration-')
        cls.base = Path(cls.temporary.name).resolve()
        cls.temp_root = Path(tempfile.gettempdir()).resolve()
        if not cls.base.is_relative_to(cls.temp_root):
            raise AssertionError('Test directory outside temporary root')
        source = (ROOT / 'phantom_nintendo_launcher.cs').read_text(encoding='utf-8-sig')
        helper = source[source.index('internal static class PhantomNintendoData'):]
        path = cls.base / 'migration.cs'
        path.write_text(HARNESS.replace('HELPER', helper), encoding='utf-8')
        cls.executable = cls.base / 'migration.exe'
        subprocess.run([str(CSC), '/nologo', '/out:' + str(cls.executable), str(path)], check=True, capture_output=True)

    @classmethod
    def tearDownClass(cls):
        if cls.base.is_relative_to(cls.temp_root):
            cls.temporary.cleanup()

    def execute(self, fixture, junction=False):
        arguments = [str(self.executable), str(fixture)] + (['junction'] if junction else [])
        result = subprocess.run(arguments, capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn('PASS', result.stdout)

    def test_default_profile_and_repeated_migration(self):
        self.execute(self.base / 'profil-é-测试')

    def test_source_and_destination_junctions_are_refused(self):
        shell = shutil.which('pwsh')
        if not shell:
            self.skipTest('PowerShell 7 required to create synthetic junctions')
        script = self.base / 'junction.ps1'
        script.write_text('param([string]$Link,[string]$Target)\nNew-Item -ItemType Junction -Path $Link -Target $Target -ErrorAction Stop | Out-Null\n', encoding='utf-8')
        for mode in ('source', 'destination'):
            with self.subTest(mode=mode):
                fixture = self.base / mode
                protected = fixture / 'protected'
                protected.mkdir(parents=True)
                (protected / 'original.txt').write_text('preserved', encoding='utf-8')
                (fixture / 'cache/datas').mkdir(parents=True)
                (fixture / 'cache/datas/plain.txt').write_text('ordinary', encoding='utf-8')
                (fixture / 'documents').mkdir()
                link = fixture / ('cache/datas/link' if mode == 'source' else 'documents/datas')
                subprocess.run([shell, '-NoProfile', '-File', str(script), '-Link', str(link), '-Target', str(protected)], check=True, capture_output=True)
                self.execute(fixture, junction=True)
                self.assertEqual((protected / 'original.txt').read_text(encoding='utf-8'), 'preserved')
                self.assertFalse((protected / 'plain.txt').exists())


if __name__ == '__main__':
    unittest.main()
