"""MSF boundaries shared by Python intake, manual import and native SBI parser.

The C++ probe compiles the real import header and the actual LoadSBICompanion
method body, with minimal surrounding types. It does not link or run a game.
"""
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

BASE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BASE))
from sbi_support import validate_sbi

CASES = [
    ((0x00, 0x59, 0x74), True),
    ((0x01, 0x00, 0x00), True),
    ((0x00, 0x60, 0x00), False),
    ((0x00, 0x02, 0x74), True),
    ((0x00, 0x02, 0x75), False),
    ((0x00, 0x01, 0x74), False),
    ((0x00, 0x02, 0x00), True),
    ((0x0a, 0x02, 0x00), False),
    ((0x00, 0x0a, 0x00), False),
    ((0x00, 0x02, 0x7a), False),
]


def payload(msf):
    return b'SBI\0' + bytes(msf) + b'\x01' + bytes(range(10))


class SbiValidationTests(unittest.TestCase):
    def test_python_msf_boundaries(self):
        for msf, expected in CASES:
            with self.subTest(msf=msf):
                if expected:
                    self.assertEqual(validate_sbi(payload(msf)), payload(msf))
                else:
                    with self.assertRaises(ValueError):
                        validate_sbi(payload(msf))

    def test_existing_local_catalogue_is_unchanged_and_valid(self):
        files = sorted((BASE / 'assets/sbi').glob('*.sbi'))
        if not files:
            self.skipTest('no local SBI payloads in this source checkout')
        for path in files:
            with self.subTest(name=path.name):
                original = path.read_bytes()
                stamp = path.stat().st_mtime_ns
                validate_sbi(original)
                self.assertEqual(path.stat().st_mtime_ns, stamp)
                self.assertEqual(hashlib.sha256(path.read_bytes()).digest(), hashlib.sha256(original).digest())

    def test_native_msf_boundaries(self):
        compiler = BASE / 'toolchain/bin/clang++.exe'
        if not compiler.is_file():
            compiler = shutil.which('clang++') or shutil.which('g++')
        source = BASE / 'psxrecomp/runtime/src/iso_reader.cpp'
        if not compiler or not source.is_file():
            self.skipTest('requires C++ compiler and local PSXRecomp SDK source')
        text = source.read_text(encoding='utf-8')
        # Compile the real method unchanged. CHD I/O and the rest of the engine
        # are deliberately absent; its SBI state and helpers are provided here.
        method = text[text.index('bool ISOReader::LoadSBICompanion('):text.index('bool ISOReader::ReadSubChannelQ(')]
        header = (BASE / 'phantom_sbi_support.hpp').as_posix()
        harness = r'''
#include <array>
#include <cstdint>
#include <cstring>
#include <filesystem>
#include <fstream>
#include <iostream>
#include <map>
#include <string>
namespace PSXRecompV4 {
struct Rule { uint64_t size; const char* data_sha256; const char* sbi_sha256; };
static constexpr std::array<Rule, 0> kSbiRequirements = {};
static std::string sbi_setup_hash(const std::filesystem::path&) { return {}; }
}
#define PHANTOM_SBI_REQUIRED_SERIALS nullptr
#include "HEADER"
namespace PS1 {
constexpr uint32_t CD_FRAMES_PER_SECOND = 75;
constexpr uint32_t CD_FRAMES_PER_MINUTE = 4500;
constexpr uint32_t CD_LEAD_IN_FRAMES = 150;
static bool valid_bcd(uint8_t v) { return (v & 15) <= 9 && (v >> 4) <= 9; }
static uint32_t bcd_to_binary(uint8_t v) { return (v >> 4) * 10 + (v & 15); }
static uint16_t subq_crc(const uint8_t*) { return 0; }
struct ISOReader {
    std::map<uint32_t, std::array<uint8_t, 12>> subq_replacements_;
    bool LoadSBICompanion(const std::string&);
};
METHOD
}
int main(int argc, char** argv) {
    for (int i = 1; i + 1 < argc; i += 2) {
        const bool expected = std::string(argv[i]) == "1";
        PS1::ISOReader reader;
        const bool imported = phantom_sbi_valid(argv[i+1]);
        const bool mounted = reader.LoadSBICompanion(argv[i+1]);
        if (imported != expected || mounted != expected) {
            std::cerr << "validation mismatch at case " << (i-1)/2
                      << ": import=" << imported << " parser=" << mounted << '\n';
            return 1;
        }
    }
    return 0;
}
'''.replace('HEADER', header).replace('METHOD', method)
        with tempfile.TemporaryDirectory(prefix='phantom-sbi-unit-') as folder:
            root = Path(folder)
            cpp = root / 'sbi_msf_unit.cpp'
            cpp.write_text(harness, encoding='utf-8')
            exe = root / ('sbi_msf_unit.exe' if os.name == 'nt' else 'sbi_msf_unit')
            env = os.environ.copy()
            env['PATH'] = str(Path(compiler).parent) + os.pathsep + env.get('PATH', '')
            built = subprocess.run([str(compiler), '-std=c++17', '-O0', str(cpp), '-o', str(exe)],
                                   capture_output=True, text=True, env=env, timeout=60)
            self.assertEqual(built.returncode, 0, built.stderr)
            command = [str(exe)]
            for i, (msf, expected) in enumerate(CASES):
                fixture = root / f'case-{i}.sbi'
                fixture.write_bytes(payload(msf))
                command += [str(int(expected)), str(fixture)]
            # Existing catalogued files are read-only inputs, never copied out
            # of the machine or included in the source-owned fixtures.
            for fixture in sorted((BASE / 'assets/sbi').glob('*.sbi')):
                command += ['1', str(fixture)]
            result = subprocess.run(command, capture_output=True, text=True, env=env, timeout=15)
            self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == '__main__':
    unittest.main()
