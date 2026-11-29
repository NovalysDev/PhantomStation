"""SBI routing fixtures only: no retail bytes, network, compiler or game process.

The worker's external generation/build commands are replaced by checks using
the real SDK intake. The final ZIP is produced by the real package_game.
"""
import contextlib
import hashlib
import io
import os
from pathlib import Path
import queue
import struct
import sys
import tempfile
import tomllib
import unittest
from unittest.mock import patch
import zipfile

BASE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BASE))
import sbi_support as sbi

SBI = b'SBI\0' + bytes([0, 2, 0, 1]) + bytes(range(10))
OTHER_SBI = b'SBI\0' + bytes([0, 2, 1, 1]) + bytes(range(10))
SERIAL = 'SLES-00000'
SDK = BASE / 'psxrecomp'


def cooked_disc(number=1):
    """Small ISO directory and inert executable header, authored by this test."""
    sectors = [bytearray(2048) for _ in range(24)]
    sectors[16][:7] = b'\x01CD001\x01'
    sectors[16][40:72] = f'FIXTURE_DISC_{number}'.ljust(32).encode()
    struct.pack_into('<I', sectors[16], 158, 20)
    struct.pack_into('<I', sectors[16], 166, 2048)
    cursor = 0
    boot = 'SLES_000.00' if number == 1 else 'SLES_100.00'
    for name, lba, data in [('SYSTEM.CNF', 21, b'BOOT = cdrom:\\' + boot.encode() + b';1'),
                            (boot, 22, b'PS-X EXE' + bytes(2040))]:
        name = (name + ';1').encode()
        record = bytearray(33 + len(name) + (len(name) % 2 == 0))
        record[0] = len(record)
        struct.pack_into('<I', record, 2, lba)
        struct.pack_into('<I', record, 10, len(data))
        record[32] = len(name)
        record[33:33 + len(name)] = name
        sectors[20][cursor:cursor + len(record)] = record
        sectors[lba][:len(data)] = data
        cursor += len(record)
    return b''.join(sectors)


def snapshot(folder):
    return {p.relative_to(folder): (p.read_bytes(), p.stat().st_mtime_ns)
            for p in folder.rglob('*') if p.is_file()}


class RoutingTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def test_bin_and_iso_sidecar_used_only_with_explicit_original(self):
        for extension in ('.bin', '.iso'):
            image = self.root / ('source' + extension)
            image.write_bytes(b'source fixture')
            image.with_suffix('.sbi').write_bytes(SBI)
            cue = self.root / 'private' / ('generated' + extension + '.cue')
            cue.parent.mkdir(exist_ok=True)
            with patch.object(sbi, 'download_sbi', side_effect=AssertionError('network')):
                self.assertEqual(sbi.resolve_sbi(cue, SERIAL, [], 1, {}, lambda _: None,
                                                  original_image=image), SBI)
                self.assertIsNone(sbi.resolve_sbi(cue, SERIAL, [], 1, {}, lambda _: None))

    def test_authentic_cue_companion_has_priority(self):
        cue = self.root / 'original.cue'
        cue.write_text('FILE "track.bin" BINARY\n TRACK 01 MODE2/2352\n INDEX 01 00:00:00\n')
        image = self.root / 'track.bin'
        image.write_bytes(b'source fixture')
        image.with_suffix('.sbi').write_bytes(OTHER_SBI)
        cue.with_suffix('.sbi').write_bytes(SBI)
        self.assertEqual(sbi.resolve_sbi(cue, SERIAL, [], 1, {}, lambda _: None), SBI)
        cue.with_suffix('.sbi').unlink()
        self.assertIsNone(sbi.resolve_sbi(cue, SERIAL, [], 1, {}, lambda _: None))

    def test_variants_require_identical_payloads(self):
        index = {SERIAL: {'urls': ['https://example.invalid/a', 'https://example.invalid/b']}}
        with patch.object(sbi, 'BASE', self.root), patch.object(sbi, 'download_sbi', side_effect=[SBI, SBI]):
            self.assertEqual(sbi.resolve_sbi(self.root / 'input.cue', SERIAL, [], 1, index, lambda _: None), SBI)
        with patch.object(sbi, 'BASE', self.root), patch.object(sbi, 'download_sbi', side_effect=[SBI, OTHER_SBI]):
            with self.assertRaisesRegex(ValueError, 'versions SBI'):
                sbi.resolve_sbi(self.root / 'input.cue', SERIAL, [], 1, index, lambda _: None)

    def test_staging_validates_tracks_before_any_write(self):
        cue = self.root / 'original.cue'
        cue.write_text('FILE "absent.bin" BINARY\n TRACK 01 MODE2/2352\n INDEX 01 00:00:00\n')
        before = snapshot(self.root)
        with self.assertRaises(FileNotFoundError):
            sbi.stage_sbi_cues([cue], [SBI], self.root / 'private')
        self.assertEqual(snapshot(self.root), before)
        self.assertEqual(sbi.stage_sbi_cues([cue], [None], self.root / 'unused'), [cue])
        self.assertFalse((self.root / 'unused').exists())


@unittest.skipUnless((SDK / 'tools/disc_companion.py').is_file(), 'requires local PSXRecomp SDK source')
class WorkerIntakeTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        sys.path[:0] = [str(SDK), str(SDK / 'tools'), str(SDK / 'tools/new_project_layout')]
        import lanceur
        import emballer
        import erreurs_connues
        import disc_companion
        import prepare_disc
        import probe_disc
        import update_disc_set
        import verify_disc_set
        import psxrecomp_cli
        from sdk_progress import ProgressReporter
        self.launcher = lanceur
        self.packager = emballer
        self.dc = disc_companion
        self.prepare = prepare_disc
        self.probe = probe_disc
        self.update = update_disc_set
        self.verify_set = verify_disc_set
        self.cli = psxrecomp_cli
        self.reporter = lambda: ProgressReporter(stream=io.StringIO())
        self.learning = erreurs_connues

    def make_disc(self, number=1, extension='.cue', companion=False):
        folder = self.root / 'originals' / f'cd{number}'
        folder.mkdir(parents=True)
        image = folder / ('track.iso' if extension == '.iso' else 'track.bin')
        image.write_bytes(cooked_disc(number) if extension == '.iso' else self.prepare.iso_to_bin(cooked_disc(number)))
        cue = folder / 'original.cue'
        if extension == '.cue':
            cue.write_text(f'FILE "{image.name}" BINARY\n TRACK 01 MODE2/2352\n INDEX 01 00:00:00\n')
            selected = cue
        else:
            selected = image
        if companion:
            selected.with_suffix('.sbi').write_bytes(SBI)
        return selected, image

    def run_worker(self, selected, required_images, downloaded=None, fail=False):
        app = self.launcher.App.__new__(self.launcher.App)
        app.project = self.root / 'project'
        app.project.mkdir()
        app.events = queue.Queue()
        app.last_output_by_console = {}
        intakes = []
        checked = []
        rule = {'title': 'Source-owned fixture', 'serial': SERIAL, 'revision': 'synthetic-v1',
                'sbi_sha256': hashlib.sha256(SBI).hexdigest()}
        registry = {(p.stat().st_size, hashlib.sha1(p.read_bytes()).hexdigest()): rule for p in required_images}

        def verify(cue):
            result = self.cli.verify_disc_path(cue, {}, skip_hash=True, progress=self.reporter())
            checked.append((cue, result['subchannel']['status']))
            return result

        def verify_set(paths, out):
            stream = io.StringIO()
            with patch.object(sys, 'argv', ['verify_disc_set.py', *map(str, paths), '--json-out', str(out)]), contextlib.redirect_stdout(stream), contextlib.redirect_stderr(stream):
                result = self.verify_set.main()
            return result == 0, stream.getvalue()

        def run_step(cmd, env, cwd, label):
            if label == 'Création et génération':
                cue = Path(cmd[cmd.index('-Disc') + 1])
                intakes.append(cue)
                verify(cue)
                if fail:
                    raise RuntimeError('synthetic generation failure')
                # Simulate the wizard scaffold, retaining its original identity.
                (app.project / 'game.toml').write_text(
                    '[game]\nname = "Source fixture"\nid = "SLES-00000"\n'
                    f'disc = "{cue.as_posix()}"\n[prepare_disc]\nboot_exe = "SLES_000.00"\n', encoding='utf-8')
                return 'generate OK'
            if label == 'Enregistrement des disques':
                stream = io.StringIO()
                with patch.object(sys, 'argv', cmd[1:]), patch.object(self.update, 'run_verify', side_effect=verify_set), contextlib.redirect_stdout(stream), contextlib.redirect_stderr(stream):
                    result = self.update.main()
                self.assertEqual(result, 0, stream.getvalue())
                return stream.getvalue()
            self.assertEqual(label, 'Compilation Windows')
            config = (app.project / 'game.toml').read_text(encoding='utf-8')
            game = tomllib.loads(config)['game']
            cues = [Path(p) for p in game.get('discs', [game.get('disc')])]
            for cue in cues:
                verify(cue if cue.is_absolute() else app.project / cue)
            # Runtime configuration normally receives resolved media paths.
            config = config.replace('"disc/phantom-sbi-inputs/', '"' + (app.project / 'disc/phantom-sbi-inputs').as_posix() + '/')
            runtime = app.project / 'build-release'
            runtime.mkdir()
            (runtime / 'game.toml').write_text(config, encoding='utf-8')
            (runtime / 'build.ninja').write_text('build psx-runtime: phony fixture.exe\n')
            (runtime / 'fixture.exe').write_bytes(b'MZ source-owned inert fixture; never executed')
            return ''

        app.run_step = run_step
        installers = [name for name in vars(self.launcher) if name.startswith('install_')]
        before = snapshot(self.root / 'originals')
        with contextlib.ExitStack() as stack:
            stack.enter_context(patch.dict(self.dc.REQUIRED_SBI, registry, clear=True))
            stack.enter_context(patch.multiple(self.launcher, **{name: (lambda *a, **k: None) for name in installers}))
            stack.enter_context(patch.object(self.launcher, 'BASE', self.root))
            stack.enter_context(patch.object(sbi, 'BASE', self.root))
            stack.enter_context(patch.object(self.launcher, 'build_environment', return_value=dict(os.environ)))
            stack.enter_context(patch.object(self.launcher, 'local_ps1_dependencies', return_value=None))
            stack.enter_context(patch.object(self.launcher, 'prepare_ps1_unicode'))
            identity = stack.enter_context(patch.object(self.launcher, 'identify_disc', side_effect=lambda cue, *a: self.probe.probe(cue, identity_only=True).serial))
            stack.enter_context(patch.object(self.launcher, 'sbi_catalogue', return_value={SERIAL: {'urls': ['https://example.invalid/fixture.7z']}}))
            download = stack.enter_context(patch.object(sbi, 'download_sbi', side_effect=(lambda *a: downloaded) if downloaded else AssertionError('network forbidden')))
            learning = stack.enter_context(patch.object(self.learning, 'preparer', return_value=[]))
            stack.enter_context(patch.object(self.launcher, 'register_game'))
            stack.enter_context(patch.object(self.packager, '_make_icon', return_value=None))
            stack.enter_context(patch.object(self.packager, '_make_launch_art'))
            stack.enter_context(patch.object(self.packager, '_use_game_resolution_default'))
            stack.enter_context(patch.object(self.packager, '_prepare_cheat_catalog'))
            stack.enter_context(patch.object(self.packager, '_build_stub', side_effect=lambda icon, output: Path(output).write_bytes(b'MZ fixture stub')))
            # All Popen calls are forbidden: the tests must not build/run a game.
            stack.enter_context(patch('subprocess.Popen', side_effect=AssertionError('process forbidden')))
            app.worker('Original identity', 'fixture', list(map(str, selected)), '1', '1x', None, False, None, self.root / 'output')
            if not fail:
                game = tomllib.loads((app.project / 'game.toml').read_text())['game']
                self.assertEqual(game['name'], 'Source fixture')
                self.assertEqual(game['id'], SERIAL)
                # Re-open the persistent inputs after the worker removed intake.
                for item in game.get('discs', [game.get('disc')]):
                    verify(app.project / item)
            self.assertEqual(learning.call_args.args, ('PS1', str(selected[0]), 'Original identity'))
            self.assertEqual(identity.call_count, len(selected))
        self.assertEqual(snapshot(self.root / 'originals'), before)
        self.assertTrue(intakes)
        self.assertFalse(intakes[0].exists())
        self.assertFalse(any((self.root / 'descripteurs').rglob('*.sbi')))
        events = list(app.events.queue)
        done = [value for key, value in events if key == 'done']
        self.assertEqual(len(done), 1)
        self.assertEqual(done[0][0], not fail, events)
        return app, checked, download, done[0]

    def test_download_visible_to_strict_cli_and_persistent_rebuild(self):
        cue, image = self.make_disc()
        with self.assertRaisesRegex(self.cli.DiscVerifyError, 'Missing SBI'), patch.dict(self.dc.REQUIRED_SBI, {(image.stat().st_size, hashlib.sha1(image.read_bytes()).hexdigest()): {'title': 'fixture', 'serial': SERIAL, 'revision': 'synthetic'}}):
            self.cli.verify_disc_path(cue, {}, skip_hash=True, progress=self.reporter())
        app, checked, download, done = self.run_worker([cue], [image], downloaded=SBI)
        self.assertEqual(download.call_count, 1)
        self.assertTrue(all(status == 'verified' for _, status in checked))
        with zipfile.ZipFile(done[2]) as archive:
            self.assertEqual(archive.read('media/cd01/disque-01.sbi'), SBI)
            self.assertEqual(archive.read('media/cd01/piste-01.bin'), image.read_bytes())
            self.assertNotIn(str(self.root), archive.read('media/cd01/disque-01.cue').decode())

    def test_worker_bin_and_iso_local_sidecars(self):
        for extension in ('.bin', '.iso'):
            with self.subTest(extension=extension):
                # Each case owns its complete temporary project.
                with tempfile.TemporaryDirectory() as folder:
                    self.root = Path(folder)
                    selected, image = self.make_disc(extension=extension, companion=True)
                    _, checked, download, done = self.run_worker([selected], [image])
                    download.assert_not_called()
                    self.assertTrue(all(status == 'verified' for _, status in checked))
                    with zipfile.ZipFile(done[2]) as archive:
                        self.assertEqual(archive.read('media/cd01/disque-01.sbi'), SBI)

    def test_multidisc_partial_sbi_and_identical_source_basenames(self):
        first, image1 = self.make_disc(1, companion=True)
        second, image2 = self.make_disc(2)
        # Disc two has a different serial and no SBI requirement in the fixture.
        app, checked, download, done = self.run_worker([first, second], [image1])
        download.assert_not_called()
        self.assertEqual(len(tomllib.loads((app.project / 'game.toml').read_text())['game']['discs']), 2)
        self.assertIn('unknown', [status for _, status in checked])
        with zipfile.ZipFile(done[2]) as archive:
            self.assertEqual(archive.read('media/cd01/piste-01.bin'), image1.read_bytes())
            self.assertEqual(archive.read('media/cd02/piste-01.bin'), image2.read_bytes())
            self.assertEqual(archive.read('media/cd01/disque-01.sbi'), SBI)
            self.assertNotIn('media/cd02/disque-02.sbi', archive.namelist())
            self.assertEqual(len([p for p in archive.namelist() if p.endswith('.cue')]), 2)
        before = self.probe.probe(first)
        after = self.probe.probe(app.project / 'disc/phantom-sbi-inputs/cd01/disque-01.cue')
        for key in ('serial', 'data_track_sha1', 'boot_exe_sha256', 'required_disc_fp'):
            self.assertEqual(getattr(before, key), getattr(after, key), key)

    def test_generation_failure_removes_only_owned_intake(self):
        selected, image = self.make_disc(extension='.bin', companion=True)
        self.run_worker([selected], [image], fail=True)


if __name__ == '__main__':
    unittest.main()
