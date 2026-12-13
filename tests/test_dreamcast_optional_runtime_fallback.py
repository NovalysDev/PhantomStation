"""Native C# selector + actual Prepare, using only private IA fixture caches."""
from pathlib import Path
import hashlib
import json
import os
import subprocess
import tempfile
import unittest
import zipfile

ROOT = Path(__file__).resolve().parents[1]
WORK = ROOT / "work/reprise-20261205/frontend-runtime-fallback"
CSC = Path(r"C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe")
ID = "33f059cc3d44419caee924dbe4f99587"


def sha(data):
    return hashlib.sha256(data).hexdigest()


@unittest.skipUnless(CSC.is_file(), "Windows .NET compiler required")
class OptionalRuntimeFallback(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        WORK.mkdir(parents=True, exist_ok=True)
        cls.temp = tempfile.TemporaryDirectory(prefix="native-", dir=WORK)
        cls.addClassCleanup(cls.temp.cleanup)
        cls.folder = Path(cls.temp.name)
        cls.case_count = 0
        unique = (ROOT / "unique_launcher.cs").read_text(encoding="utf-8-sig")
        # The single cache-directory dependency is injected in a PRIVATE copy.
        # No Prepare in this test can reach the real LocalApplicationData path.
        dependency = "Environment.GetFolderPath(Environment.SpecialFolder.LocalApplicationData)"
        assert dependency in unique
        unique = unique.replace(dependency, 'Environment.GetEnvironmentVariable("FIXTURE_CACHE")')
        (cls.folder / "unique.cs").write_text(unique, encoding="utf-8")
        dc = (ROOT / "phantom_dreamcast_launcher.cs").read_text(encoding="utf-8-sig")
        first = dc.index("    static string CorrectedRuntime(")
        last = dc.index("    async void StartGame(", first)
        methods = dc[first:last]
        harness = r'''
using System;using System.IO;
class Probe {
'''+methods+r'''
    public static int Main(string[] a) {
        try {
            string game=UniqueLauncher.Prepare();
            if(a[0]=="mutate")File.WriteAllText(game,"changed after verification");
            if(a[0]=="different")game=Path.Combine(Path.GetDirectoryName(game),"other.exe");
            if(a[0]=="reset") {
                Environment.SetEnvironmentVariable("PHANTOM_PACKAGE_PATH",game+".missing");
                try { UniqueLauncher.Prepare(); } catch(IOException) {}
                if(UniqueLauncher.PreparedRuntimePath!=null || UniqueLauncher.PreparedRuntimeHash!=null)return 7;
            }
            FileStream locked=null;
            if(a[0]=="locked")locked=new FileStream(Path.Combine(Path.GetDirectoryName(game),
                "dreamcast-correction.sha256"),FileMode.Open,FileAccess.Read,FileShare.None);
            try {
                Console.WriteLine(Path.GetFileName(TrialRuntime(game)));
                return 0;
            } finally { if(locked!=null)locked.Dispose(); }
        } catch(Exception e) { Console.WriteLine("REJECTED:"+e.GetType().Name);return 9; }
    }
}
'''
        (cls.folder / "probe.cs").write_text(harness, encoding="utf-8")
        cls.exe = cls.folder / "probe.exe"
        env = os.environ.copy()
        env.update(TEMP=str(cls.folder), TMP=str(cls.folder))
        run = subprocess.run([str(CSC), "/nologo", "/codepage:65001", "/target:exe", "/main:Probe",
            "/out:"+str(cls.exe), "/reference:System.Windows.Forms.dll",
            "/reference:System.Drawing.dll", "/reference:System.IO.Compression.dll",
            "/reference:System.IO.Compression.FileSystem.dll",
            str(cls.folder / "unique.cs"), str(cls.folder / "probe.cs")],
            cwd=ROOT, env=env, capture_output=True, text=True, timeout=30,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        if run.returncode:
            raise AssertionError(run.stdout+run.stderr)

    def case(self, name, cached=True, legacy=False, bad_manifest=False):
        type(self).case_count += 1
        # .NET Framework's cache temp names include a GUID; leave room for it
        # while still exercising spaces and non-ASCII paths.
        folder = self.folder / (str(type(self).case_count) + " é")
        folder.mkdir()
        local = folder / "l"
        cache = local / "PhantomStation/Jeux" / ID
        (cache if cached else cache.parent).mkdir(parents=True)
        runtime = b"new verified embedded runtime"
        package = folder / "game.exe"
        manifest = ID+"\ndreamcast.exe\n"
        if not legacy:
            manifest += (sha(b"wrong") if bad_manifest else sha(runtime))+"\n"
        with zipfile.ZipFile(package, "w") as archive:
            archive.writestr("phantom-package.txt", manifest)
            archive.writestr("dreamcast.exe", runtime)
        if cached:
            (cache / ".pret").write_text(ID)
            (cache / "dreamcast.exe").write_bytes(runtime)
        return folder, local, cache, package, runtime

    def run_case(self, fixture, expected, mode="normal", trial=False):
        folder, local, cache, package, runtime = fixture
        optional_before = {p.name:p.read_bytes() for p in (cache.iterdir() if cache.exists() else ())
                           if p.is_file() and p.name.startswith("dreamcast-c")}
        env = os.environ.copy()
        env.pop("PHANTOM_DC_TRIAL", None)
        env.update(FIXTURE_CACHE=str(local), PHANTOM_PACKAGE_PATH=str(package),
                   TEMP=str(folder), TMP=str(folder))
        if trial:
            env["PHANTOM_DC_TRIAL"] = "1"
        result = subprocess.run([str(self.exe), mode], cwd=ROOT, env=env,
            capture_output=True, text=True, timeout=15,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        if expected is None:
            self.assertEqual(result.returncode, 9, result.stdout+result.stderr)
            self.assertIn("REJECTED:", result.stdout)
        else:
            self.assertEqual(result.returncode, 0, result.stdout+result.stderr)
            self.assertEqual(result.stdout.strip(), expected)
            self.assertEqual((cache / "dreamcast.exe").read_bytes(), runtime)
        optional_after = {p.name:p.read_bytes() for p in cache.iterdir()
                          if p.is_file() and p.name.startswith("dreamcast-c")}
        self.assertEqual(optional_after, optional_before, "Optional cache files must remain untouched")
        self.assertFalse(list(cache.glob("*.mise-a-jour-*")), "Owned update temporary file was abandoned")

    def correction(self, fixture, first=None, second=None, data=b"valid correction"):
        cache, runtime = fixture[2], fixture[4]
        if data is not None:
            (cache / "dreamcast-correction.exe").write_bytes(data)
        (cache / "dreamcast-correction.sha256").write_text(
            (first or sha(runtime))+"\n"+(second or sha(data or b"missing"))+"\n")

    def test_bad_optional_correction_never_blocks_verified_embedded_runtime(self):
        for issue in ("malformed", "oversized", "missing", "wrong_hash", "stale_missing", "locked"):
            with self.subTest(issue=issue):
                fixture = self.case(issue)
                self.correction(fixture, data=None if issue in ("missing", "stale_missing") else b"optional")
                marker = fixture[2] / "dreamcast-correction.sha256"
                if issue == "malformed": marker.write_text("invalid\n")
                if issue == "oversized": marker.write_text("x" * 257)
                if issue == "wrong_hash": self.correction(fixture, second=sha(b"different"))
                if issue == "stale_missing": self.correction(fixture, first=sha(b"old runtime"), data=None)
                self.run_case(fixture, "dreamcast.exe", mode="locked" if issue=="locked" else "normal")

    def test_valid_corrections_and_trials_keep_their_baseline_bindings(self):
        for valid_trial in (False, True):
            fixture = self.case(str(valid_trial))
            self.correction(fixture)
            cache, runtime = fixture[2], fixture[4]
            candidate = b"valid trial"
            (cache / "dreamcast-candidat.exe").write_bytes(candidate)
            (cache / "dreamcast-candidat.sha256").write_text(
                sha(runtime)+"\n"+sha(b"valid correction")+"\n"+sha(candidate if valid_trial else b"wrong")+"\n")
            self.run_case(fixture, "dreamcast-candidat.exe" if valid_trial else "dreamcast-correction.exe", trial=True)

    def test_invalid_trial_falls_back_to_verified_baseline(self):
        for issue in ("malformed", "oversized", "missing", "stale"):
            with self.subTest(issue=issue):
                fixture = self.case(issue)
                cache, runtime = fixture[2], fixture[4]
                marker = cache / "dreamcast-candidat.sha256"
                if issue != "missing": (cache / "dreamcast-candidat.exe").write_bytes(b"trial")
                marker.write_text(sha(runtime)+"\n"+sha(runtime)+"\n"+sha(b"trial")+"\n")
                if issue == "malformed": marker.write_text("bad\n")
                if issue == "oversized": marker.write_text("x" * 257)
                if issue == "stale": marker.write_text(sha(b"old")+"\n"+sha(runtime)+"\n"+sha(b"trial")+"\n")
                self.run_case(fixture, "dreamcast.exe", trial=True)

    def test_prepare_extracts_updates_and_restores_missing_cache_and_legacy(self):
        for issue in ("extract", "update", "missing", "legacy"):
            with self.subTest(issue=issue):
                fixture = self.case(issue, cached=issue!="extract", legacy=issue=="legacy")
                if issue in ("update", "legacy"): (fixture[2] / "dreamcast.exe").write_bytes(b"old cached runtime")
                if issue == "missing": (fixture[2] / "dreamcast.exe").unlink()
                self.run_case(fixture, "dreamcast.exe")

    def test_hash_failure_path_mismatch_mutation_and_failed_prepare_stay_rejected(self):
        for mode in ("normal", "mutate", "different", "reset"):
            with self.subTest(mode=mode):
                fixture = self.case(mode, bad_manifest=mode=="normal")
                if mode == "different": (fixture[2] / "other.exe").write_bytes(fixture[4])
                self.run_case(fixture, None, mode=mode)

    def test_optional_reparse_files_are_not_selected(self):
        for kind in ("correction", "marker", "trial"):
            with self.subTest(kind=kind):
                fixture = self.case(kind)
                folder, _, cache, _, runtime = fixture
                self.correction(fixture)
                if kind == "trial":
                    linked = cache / "dreamcast-candidat.exe"
                    target = folder / "trial-target.exe"
                    target.write_bytes(b"valid trial")
                    (cache / "dreamcast-candidat.sha256").write_text(
                        sha(runtime)+"\n"+sha(b"valid correction")+"\n"+sha(b"valid trial")+"\n")
                elif kind == "marker":
                    linked = cache / "dreamcast-correction.sha256"
                    target = folder / "marker-target.txt"
                    target.write_bytes(linked.read_bytes())
                    linked.unlink()
                else:
                    linked = cache / "dreamcast-correction.exe"
                    target = folder / "correction-target.exe"
                    target.write_bytes(linked.read_bytes())
                    linked.unlink()
                try:
                    os.symlink(target, linked)
                except OSError as exc:
                    self.skipTest("File symlink privilege unavailable: " + str(exc))
                self.run_case(fixture, "dreamcast-correction.exe" if kind=="trial" else "dreamcast.exe",
                              trial=kind=="trial")


if __name__ == "__main__":
    unittest.main()
