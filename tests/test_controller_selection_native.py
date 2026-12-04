"""Exercise the shared selector and native PS1/PS2 routes without any game."""
from pathlib import Path
import os
import shutil
import subprocess
import tempfile
import unittest

from installer_controller_auto import install_controller_auto

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / 'tests/fixtures/controller_selection'
SDL2 = ROOT / 'n64-engine/generique/SDL2'
CLANG = ROOT / 'toolchain/bin/clang.exe'
CXX = ROOT / 'toolchain/bin/clang++.exe'


def function_text(source, signature):
    start = source.index(signature)
    begin = source.index('{', start)
    depth = 1
    end = begin + 1
    while depth:
        depth += (source[end] == '{') - (source[end] == '}')
        end += 1
    return source[start:end]


class NativeSelection(unittest.TestCase):
    def setUp(self):
        parent = ROOT / 'work/reprise-20261204/controllers-ps1-ps2/tmp'
        parent.mkdir(parents=True, exist_ok=True)
        self.temp = tempfile.TemporaryDirectory(dir=parent)
        self.addCleanup(self.temp.cleanup)
        self.folder = Path(self.temp.name)
        self.env = {k: v for k, v in os.environ.items()
                    if not k.startswith('PHANTOM_CONTROLLER_P')
                    and k not in ('PHANTOM_MAX_PLAYERS', 'PHANTOM_TEST_VIRTUAL_ONLY')}
        self.env['PATH'] = str(ROOT / 'toolchain/bin') + os.pathsep + str(SDL2 / 'bin') + os.pathsep + self.env.get('PATH', '')
        self.env['PHANTOM_TEST_VIRTUAL_ONLY'] = '1'
        self.env['TEMP'] = self.env['TMP'] = str(self.folder)

    def build_run(self, source, flags=(), compiler=CXX):
        if not compiler.is_file():
            self.skipTest('local native compiler required')
        output = self.folder / (source.stem + '.exe')
        command = [str(compiler), '-O1', '-I' + str(ROOT), *flags, str(source), '-o', str(output)]
        result = subprocess.run(command, cwd=self.folder, env=self.env, capture_output=True, text=True, timeout=90)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        result = subprocess.run([str(output)], cwd=self.folder, env=self.env, capture_output=True, text=True, timeout=25)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn('passed', result.stdout)

    def test_policy_in_c99(self):
        self.build_run(FIXTURES / 'policy.c', ['-std=c99', '-Wall', '-Wextra', '-Werror'], CLANG)

    def test_policy_in_cpp(self):
        self.build_run(FIXTURES / 'policy.c', ['-x', 'c++', '-std=c++17', '-Wall', '-Wextra', '-Werror'])

    def test_ps1_sdl2_actual_adapter_and_duplicate_model_pads(self):
        self.build_run(FIXTURES / 'ps1.cpp', ['-std=c++17', '-I' + str(ROOT / 'psxrecomp/runtime/include'),
            '-I' + str(SDL2 / 'include/SDL2'), '-L' + str(SDL2 / 'lib'), '-lSDL2'])

    def test_ps1_sdl3_actual_adapter_and_duplicate_model_pads(self):
        self.build_run(FIXTURES / 'ps1.cpp', ['-std=c++17', '-DPSX_SDL3',
            '-I' + str(ROOT / 'psxrecomp/runtime/include'), '-L' + str(ROOT / 'toolchain/deps/lib'),
            '-lSDL3', *['-l' + n for n in ('m', 'kernel32', 'user32', 'gdi32', 'winmm', 'imm32',
                'ole32', 'oleaut32', 'version', 'uuid', 'advapi32', 'setupapi', 'shell32', 'dinput8')]])

    def test_ps2_sdl2_actual_adapter_and_input_sampling(self):
        fixture = (FIXTURES / 'ps2.cpp').read_text(encoding='utf-8')
        source = (ROOT / 'ps2-native-recomp/host/window.cpp').read_text(encoding='utf-8-sig')
        fixture = fixture.replace('// PHANTOM_TEST_REAL_POLL_PORT', function_text(source, 'void poll_port(int port)'))
        target = self.folder / 'ps2.cpp'
        target.write_text(fixture, encoding='utf-8')
        self.build_run(target, ['-std=c++17', '-I' + str(ROOT / 'ps2-native-recomp/host'),
            '-I' + str(SDL2 / 'include/SDL2'), '-L' + str(SDL2 / 'lib'), '-lSDL2'])

    def test_ps1_installer_installs_native_route_and_is_idempotent(self):
        ui = self.folder / 'recomp-ui/src/common/backends/imgui/launcher_imgui.cpp'
        ui.parent.mkdir(parents=True)
        ui.write_text('void draw_source_selectables(LauncherModel* m, int p) {\n}\n'
            'void example() {\n    bool first_present_marked = false;\n'
            '            launcher_binds_sync_psx_pad_sources(m, g_pads, g_pad_count);\n}\n', encoding='utf-8')
        runtime = self.folder / 'psxrecomp/runtime/src'
        runtime.mkdir(parents=True)
        shutil.copyfile(ROOT / 'psxrecomp/runtime/src/main.cpp', runtime / 'main.cpp')
        install_controller_auto(self.folder)
        first = (runtime / 'main.cpp').read_bytes()
        install_controller_auto(self.folder)
        self.assertEqual((runtime / 'main.cpp').read_bytes(), first)
        self.assertEqual(first.count(b'#include "phantom_ps1_controllers.hpp"'), 1)
        self.assertIn(b'if (!phantom_selected_inputs && p.kind == 2) open_player(p, s);', first)
        for name in ('phantom_controller_selection.h', 'phantom_ps1_controllers.hpp'):
            self.assertEqual((runtime / name).read_bytes(), (ROOT / name).read_bytes())
        self.assertIn('SDL_getenv(key)', (ui.parent / 'phantom_controller_auto.hpp').read_text(encoding='utf-8'))


if __name__ == '__main__':
    unittest.main(verbosity=2)
