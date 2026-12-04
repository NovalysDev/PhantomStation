"""Actual Nintendo frontend routing with SDL virtual pads, without any ROM.

Builds fresh CMake/Ninja fixtures under Desktop/Dossier IA and removes the
temporary binaries afterwards. Only the JSON/log summary is kept in work.
"""
from pathlib import Path
import hashlib
import importlib
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
TOOLS = ROOT / 'toolchain/bin'
N64 = ROOT / 'n64-recomp-lab/moteur-n64-commun/runtimes/runtime-n64'
WORK = ROOT / 'work/reprise-20261204/controllers-nintendo'
COPIES = [ROOT / 'nintendo-recomp/native/hostkit/phantom_controller_selection.h',
          N64 / 'platform/phantom_controller_selection.h']


def function(source, signature):
    start = source.index(signature)
    end = source.index('{', start) + 1
    depth = 1
    while depth:
        depth += (source[end] == '{') - (source[end] == '}')
        end += 1
    return source[start:end]


@unittest.skipUnless(sys.platform == 'win32' and (TOOLS / 'clang.exe').is_file(), 'bundled Windows tools required')
class NintendoControllerRoutes(unittest.TestCase):
    def test_header_copies_and_generated_hostkit_projects(self):
        canonical = (ROOT / 'phantom_controller_selection.h').read_bytes()
        for copy in COPIES:
            self.assertEqual(copy.read_bytes(), canonical, str(copy))
        WORK.mkdir(parents=True, exist_ok=True)
        original_path = sys.path[:]
        try:
            sys.path.insert(0, str(ROOT / 'nintendo-recomp'))
            hostkit = importlib.import_module('retrorecomp.hostkit')
            inputs = importlib.import_module('retrorecomp.compilation_inputs')
            header_name = 'native/hostkit/phantom_controller_selection.h'
            self.assertEqual(inputs.role(header_name), 'host')
            self.assertIn(header_name, inputs.manifest_names('nes'))
            self.assertIn(header_name, inputs.manifest_names('snes'))
            with tempfile.TemporaryDirectory(prefix='staging-', dir=WORK) as temporary:
                for console in ('nes', 'snes'):
                    destination = Path(temporary) / console
                    hostkit.stage(destination, console)
                    self.assertEqual((destination / 'hostkit/phantom_controller_selection.h').read_bytes(), canonical)
        finally:
            sys.path[:] = original_path

    def test_actual_frontends_and_virtual_controller_ports(self):
        WORK.mkdir(parents=True, exist_ok=True)
        log = []
        report = {'no_rom_or_game_started': True, 'temporary_binaries_removed': False}
        try:
            with tempfile.TemporaryDirectory(prefix='native-', dir=WORK) as temporary:
                folder = Path(temporary).resolve()
                self.assertTrue(folder.is_relative_to(WORK.resolve()))
                env = dict(os.environ, TEMP=str(folder), TMP=str(folder))
                env['PATH'] = str(TOOLS) + os.pathsep + env.get('PATH', '')
                body = function((N64 / 'src/n64.c').read_text(encoding='utf-8-sig'), 'void n64_set_buttons(')
                buttons = folder / 'actual-n64-buttons.c'
                buttons.write_text('#include "n64.h"\n' + body, encoding='utf-8')
                # Unchanged installed callbacks run on a synthetic machine;
                # the complete installed SDL translation unit is also built.
                frontend = (N64 / 'platform/n64_sdl.cpp').read_text(encoding='utf-8-sig')
                definitions = ['static bool binding_down_for(', 'static int stick_push_for(',
                    'static int stick_direction(', 'static bool launcher_controller_choices(',
                    'static bool keyboard_on_port(', 'static PadState gameplay_input(',
                    'static void set_pad(', 'static SDL_GameController *pad_at(',
                    'static void update_controller_ports(', 'static bool sync_controller_routes(',
                    'static void add_controller(', 'static void remove_controller(']
                callbacks = '\n\n'.join(function(frontend, signature) for signature in definitions)
                routes = folder / 'actual-n64-routes.h'
                routes.write_text('''#define SDL_MAIN_HANDLED
#include <SDL.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <vector>
#include <string>
#include "n64.h"
#include "n64_input.h"
#include "phantom_controller_selection.h"
''' + function(frontend, 'struct PadState {') + ''';
struct Frontend {
    N64Machine *m = nullptr;
    SDL_GameController *pad = nullptr, *extra_pads[3] = {};
    int max_players = 4;
    N64InputMap map = {};
    N64InputPlatform platform = n64_input_host_platform();
    N64PadProfile pad_profile = N64_PAD_GENERIC;
};
''' + callbacks, encoding='utf-8')
                build = folder / 'build'
                commands = [
                    [str(TOOLS / 'cmake.exe'), '-S', str(Path(__file__).parent / 'controller_routes_nintendo'),
                     '-B', str(build), '-G', 'Ninja', '-DPHANTOM_ROOT=' + ROOT.as_posix(),
                     '-DPHANTOM_BUTTONS_SOURCE=' + buttons.as_posix(),
                     '-DPHANTOM_ROUTES_SOURCE=' + routes.as_posix(),
                     '-DCMAKE_C_COMPILER=' + (TOOLS / 'clang.exe').as_posix(),
                     '-DCMAKE_CXX_COMPILER=' + (TOOLS / 'clang++.exe').as_posix(),
                     '-DCMAKE_MAKE_PROGRAM=' + (TOOLS / 'ninja.exe').as_posix(), '-DCMAKE_BUILD_TYPE=Release'],
                    [str(TOOLS / 'cmake.exe'), '--build', str(build), '--parallel', '2'],
                    [str(build / 'hostkit_routes.exe')],
                    [str(build / 'n64_routes.exe')],
                ]
                for command in commands:
                    result = subprocess.run(command, cwd=ROOT, env=env, capture_output=True, text=True,
                        timeout=120, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
                    log.extend([repr(command), result.stdout, result.stderr])
                    self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
                text = '\n'.join(log)
                report.update(passed=True, actual_frontend_tus=['hostkit/shell/rrhk_input.c', 'platform/n64_sdl.cpp'],
                    n64_callback_bodies_extracted_unchanged=True, complete_n64_frontend_compiled=True,
                    virtual_checks={kind: int(count) for kind, count in re.findall(r'PASS (hostkit|N64) actual routes: (\d+) checks', text)},
                    canonical_header_sha256=hashlib.sha256((ROOT / 'phantom_controller_selection.h').read_bytes()).hexdigest())
            report['temporary_binaries_removed'] = not folder.exists()
        except Exception as error:
            report.update(passed=False, error=str(error))
            raise
        finally:
            (WORK / 'validation.log').write_text('\n'.join(log), encoding='utf-8')
            (WORK / 'validation.json').write_text(json.dumps(report, indent=2), encoding='utf-8')


if __name__ == '__main__':
    unittest.main(verbosity=2)
