"""Synthetic boot layout agreement between the translator and C loader."""
import hashlib
from pathlib import Path
import struct
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from wince_boot import CODE_ADDRESS, HEADER_ADDRESS, HEADER_SIZE, split_boot


LAB = Path(__file__).resolve().parent
CLANG = LAB.parents[1] / 'toolchain/bin/clang.exe'


def ce_boot(code=None):
    # Fake SH-4 bootstrap with a literal jump to the function at code + 0x10.
    code = code or struct.pack('<6HI', 9, 9, 0xd001, 9, 0x402b, 9, CODE_ADDRESS + 16) + b'\x09\0' * 24
    header = bytearray(HEADER_SIZE)
    struct.pack_into('<I', header, 0, 0x1ad6)
    struct.pack_into('<IIII', header, 0x14, CODE_ADDRESS & 0x1fffffff,
                     HEADER_SIZE, len(code), CODE_ADDRESS & 0x1fffffff)
    return bytes(header) + code


class WinceBootTest(unittest.TestCase):
    def test_builder_translates_code_but_packages_and_runs_original_boot(self):
        import build_pal_prototype as builder
        raw = ce_boot()
        info = {'boot_sha1': hashlib.sha1(raw).hexdigest(), 'title': 'Synthetic CE'}
        observed = {}
        class Disc:
            def __enter__(self): return self
            def __exit__(self, *args): pass
        def compile_fake(image, code, path, boot_info, work, env, log, runtime_boot_path=None):
            observed.update(code=code, translated=path.read_bytes(),
                            runtime=runtime_boot_path.read_bytes(), identity=boot_info['boot_sha1'])
            exe = work / 'test-engine.exe'
            exe.write_bytes(b'synthetic compiler output')
            return exe
        with tempfile.TemporaryDirectory(prefix='phantom-wince-build-') as directory:
            folder = Path(directory)
            image = folder / 'fake.chd'; image.write_bytes(b'fake disc')
            dll = folder / 'fake.dll'; dll.write_bytes(b'fake library')
            output = folder / 'result'
            with patch.object(builder, 'DreamcastChd', return_value=Disc()), \
                 patch.object(builder, 'LibChdr', return_value=object()), \
                 patch.object(builder, 'identify_with_boot', return_value=(info, raw)), \
                 patch.object(builder, 'build_learned', side_effect=compile_fake), \
                 patch.object(builder, 'run_command'), \
                 patch.object(builder, 'LIBCHDR', dll), patch.object(builder, 'SDL_DLL', dll), \
                 patch.object(builder, 'moteur_empreinte', return_value='synthetic fingerprint'), \
                 patch.dict('os.environ', {}, clear=True):
                result = builder.build(image, output, log=lambda _: None)
            self.assertEqual(observed['code'], raw[HEADER_SIZE:])
            self.assertEqual(observed['translated'], raw[HEADER_SIZE:])
            self.assertEqual(observed['runtime'], raw)
            self.assertEqual(observed['identity'], info['boot_sha1'])
            self.assertEqual((result / '1ST_READ.BIN').read_bytes(), raw)
            self.assertEqual(image.read_bytes(), b'fake disc')

    def test_executable_address_and_original_identity(self):
        raw = ce_boot()
        layout = split_boot(raw)
        self.assertTrue(layout.is_wince)
        self.assertEqual(layout.raw_sha1, hashlib.sha1(raw).hexdigest())
        self.assertNotEqual(layout.raw_sha1, hashlib.sha1(layout.code).hexdigest())
        # The jump literal still targets code + 16, never the raw file's
        # header-shifted address + 0x810; descriptor goes to high RAM intact.
        self.assertEqual(struct.unpack_from('<I', layout.code, 12)[0], CODE_ADDRESS + 16)
        ram = bytearray(16 * 1024 * 1024)
        ram[CODE_ADDRESS & 0xffffff:(CODE_ADDRESS & 0xffffff) + len(layout.code)] = layout.code
        ram[HEADER_ADDRESS & 0xffffff:(HEADER_ADDRESS & 0xffffff) + HEADER_SIZE] = layout.header
        self.assertEqual(ram[0x10000:0x10010], raw[HEADER_SIZE:HEADER_SIZE + 16])
        self.assertEqual(ram[0xe01000:0xe01800], raw[:HEADER_SIZE])

    def test_native_boot_is_unchanged(self):
        native = b'\x09\x00' * 1500
        layout = split_boot(native)
        self.assertFalse(layout.is_wince)
        self.assertEqual(layout.code, native)
        self.assertEqual(layout.header, b'')

    def test_invalid_descriptor_refused(self):
        for offset, value in ((0x14, 0), (0x18, 0), (0x1c, 1), (0x20, 0)):
            raw = bytearray(ce_boot())
            struct.pack_into('<I', raw, offset, value)
            with self.subTest(offset=offset), self.assertRaises(ValueError):
                split_boot(bytes(raw))
        with self.assertRaises(ValueError):
            split_boot(ce_boot()[:0x808])

    def test_real_c_loader_and_python_agree(self):
        raw = ce_boot()
        malformed = bytearray(raw)
        struct.pack_into('<I', malformed, 0x1c, 1)
        vectors = [(raw, HEADER_SIZE), (bytes(malformed), -1),
                   (b'\x09\0' * 2000, 0), (raw[:0x808], -1), (b'\x09\0', 0)]
        rows = []
        for number, (data, expected) in enumerate(vectors):
            rows.append('static const unsigned char sample%d[] = {%s};' %
                        (number, ','.join(str(byte) for byte in data)))
        code = '#include <assert.h>\n#include "wince_boot.h"\n' + '\n'.join(rows)
        code += '\nint main(void) {\n'
        for number, (data, expected) in enumerate(vectors):
            code += f'assert(phantom_boot_header_size(sample{number}, sizeof(sample{number}), {len(data)}) == {expected});\n'
            code += ('{ static unsigned char ram[16 * 1024 * 1024]; size_t bytes = 999; FILE *file = tmpfile();\n'
                     'assert(file); memset(ram, 0xa5, sizeof(ram));\n'
                     f'assert(fwrite(sample{number}, 1, sizeof(sample{number}), file) == sizeof(sample{number}));\n'
                     f'assert(phantom_load_boot(file, ram, sizeof(ram), &bytes) == {expected}); fclose(file);\n')
            if expected >= 0:
                code += f'assert(bytes == {len(data) - expected});\n'
                code += f'assert(!memcmp(ram + 0x10000, sample{number} + {expected}, bytes));\n'
                if expected:
                    code += f'assert(!memcmp(ram + 0xe01000, sample{number}, 0x800));\n'
                else:
                    code += 'assert(ram[0xe01000] == 0xa5);\n'
            else:
                code += 'assert(bytes == 0 && ram[0x10000] == 0xa5);\n'
            code += '}\n'
        code += 'return 0; }\n'
        with tempfile.TemporaryDirectory(prefix='phantom-wince-boot-') as directory:
            folder = Path(directory)
            source, exe = folder / 'test.c', folder / 'test.exe'
            source.write_text(code, encoding='utf-8')
            result = subprocess.run([str(CLANG), '-std=c11', '-Wall', '-Wextra', '-Werror',
                                     '-I', str(LAB / 'pal-prototype'), str(source), '-o', str(exe)],
                                    capture_output=True, text=True, timeout=45)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            result = subprocess.run([str(exe)], capture_output=True, text=True, timeout=5)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


if __name__ == '__main__':
    unittest.main()
