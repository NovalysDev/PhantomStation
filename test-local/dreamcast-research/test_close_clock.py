"""Compile the real test-close functions against a deterministic SDL clock.

No game, SDL window, real timer or game-derived data is used. This catches a
delayed first event poll restarting the graceful deadline, and a late watchdog
thread restarting its grace period independently of the graceful deadline.
"""
from pathlib import Path
import subprocess
import tempfile
import unittest


LAB = Path(__file__).resolve().parent
ROOT = LAB.parents[1]
SOURCE = LAB / 'dcrecomp/src/platform/platform_sdl2.c'
CLANG = ROOT / 'toolchain/bin/clang.exe'


class CloseClockTest(unittest.TestCase):
    def test_graceful_and_forced_close_share_platform_init_clock(self):
        source = SOURCE.read_text(encoding='utf-8')
        start = source.index('/* PHANTOM_TEST_CLOSE_CLOCK_BEGIN:')
        end = source.index('/* PHANTOM_TEST_CLOSE_CLOCK_END */', start)
        implementation = source[start:end]
        init = source[source.index('int platform_init(', end):]
        init = init[:init.index('SDL_GL_SetAttribute')]
        self.assertLess(init.index('essai_delai_init();'), init.index('SDL_CreateThread(essai_garde'))
        polling = source[source.rindex('bool platform_poll_events(DCHardware *hw)'):]
        self.assertIn('essai_fermer_si_ecoule();', polling)
        self.assertNotIn('close_started', polling)
        harness = r'''
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
typedef uint32_t Uint32;
typedef struct { int type; } SDL_Event;
#define SDL_QUIT 256
static uint64_t clock_ms;
static unsigned quits, delays, exits;
static const char *close_setting;
static uint64_t SDL_GetTicks64(void) { return clock_ms; }
static void SDL_Delay(Uint32 ms) { ++delays; clock_ms += ms; }
static int SDL_PushEvent(SDL_Event *event) {
    assert(event->type == SDL_QUIT); ++quits; return 1;
}
static char *test_getenv(const char *key) { (void)key; return (char *)close_setting; }
static void test_exit(int code) { assert(code == 0); ++exits; }
#define getenv test_getenv
#define _Exit test_exit
''' + implementation + r'''
static void reset(uint64_t now, const char *setting) {
    clock_ms = now; close_setting = setting; quits = delays = exits = 0;
    essai_delai_init();
}
int main(void) {
    /* First frame only at 25 s: close at 30 s, never 25 + 30 s. */
    reset(1000, "30000");
    clock_ms = 26000; essai_fermer_si_ecoule(); assert(quits == 0);
    clock_ms = 30999; essai_fermer_si_ecoule(); assert(quits == 0);
    clock_ms = 31000; essai_fermer_si_ecoule(); assert(quits == 1);
    clock_ms = 38000; essai_fermer_si_ecoule(); assert(quits == 1);
    /* Even a watchdog first scheduled at 37.5 s expires at 38 s. */
    clock_ms = 38500; essai_garde(NULL);
    assert(clock_ms == 39000 && delays == 1 && exits == 1);

    /* First poll after the graceful deadline closes immediately. */
    reset(200000, "30000");
    clock_ms = 231000; essai_fermer_si_ecoule(); assert(quits == 1);
    /* A watchdog first scheduled after its deadline does not sleep. */
    clock_ms = 239000; essai_garde(NULL);
    assert(clock_ms == 239000 && delays == 0 && exits == 1);

    /* No test timer leaves normal play untouched, including repeat polls. */
    reset(500, NULL);
    clock_ms += 100000000; essai_fermer_si_ecoule(); essai_fermer_si_ecoule();
    assert(quits == 0 && delays == 0 && exits == 0 && essai_duree == 0);
    reset(500, "0"); clock_ms += 100000000; essai_fermer_si_ecoule();
    assert(quits == 0 && essai_duree == 0);
    reset(500, "-1"); clock_ms += 100000000; essai_fermer_si_ecoule();
    assert(quits == 0 && essai_duree == 0);
    return 0;
}
'''
        with tempfile.TemporaryDirectory(prefix='phantom-close-clock-') as temporary:
            folder = Path(temporary)
            code, binary = folder / 'clock.c', folder / 'clock.exe'
            code.write_text(harness, encoding='utf-8')
            build = subprocess.run([str(CLANG), '-std=c11', '-Wall', '-Wextra', '-Werror',
                                    str(code), '-o', str(binary)], capture_output=True, text=True, timeout=45)
            self.assertEqual(build.returncode, 0, build.stdout + build.stderr)
            result = subprocess.run([str(binary)], capture_output=True, text=True, timeout=5)
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


if __name__ == '__main__':
    unittest.main()
