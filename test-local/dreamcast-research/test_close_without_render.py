"""Exercise the real SDL close service/audio-pump entry without a game/render.

Uses SDL's actual event queue and thread identities. The clock is deterministic;
the native process must close its VMU and run normal shutdown plus atexit even
when audio is unavailable. Keyboard/resize/user events remain queued.
"""
from pathlib import Path
import os
import subprocess
import tempfile
import unittest

LAB = Path(__file__).resolve().parent
ROOT = LAB.parents[1]
SOURCE = LAB / 'dcrecomp/src/platform/platform_sdl2.c'
SDL = ROOT / 'n64-engine/generique/SDL2'
CLANG = ROOT / 'toolchain/bin/clang.exe'


def function(source, signature):
    start = source.index(signature)
    brace = source.index('{', start)
    depth = 1
    end = brace + 1
    while depth:
        depth += (source[end] == '{') - (source[end] == '}')
        end += 1
    return source[start:end]


class CloseWithoutRender(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temporary = tempfile.TemporaryDirectory(prefix='phantom-close-no-render-')
        cls.folder = Path(cls.temporary.name)
        source = SOURCE.read_text(encoding='utf-8')
        clock = source[source.index('/* PHANTOM_TEST_CLOSE_CLOCK_BEGIN:'):source.index('/* PHANTOM_TEST_CLOSE_CLOCK_END */')]
        service = source[source.index('/* PHANTOM_CLOSE_WITHOUT_RENDER_BEGIN */'):source.index('/* PHANTOM_CLOSE_WITHOUT_RENDER_END */')]
        audio = function(source[source.index('#else /* HAS_SDL2 */'):], 'void platform_audio_pump(void)')
        # This is the runtime path invoked every 4 ms by dc_aica_update, including
        # a failed/disabled audio device. Compile its actual body, not a copy.
        cls.source = source
        harness = r'''
#define SDL_MAIN_HANDLED
#include <SDL.h>
#include <assert.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
static uint64_t fake_ms;
static uint64_t test_ticks(void) { return fake_ms; }
#define SDL_GetTicks64 test_ticks
static SDL_Window *g_window;
static SDL_threadID g_window_thread;
static uint64_t g_close_poll_at;
static bool g_closing, g_running = true;
static SDL_AudioDeviceID g_audio_device;
static FILE *g_audio_capture;
static bool g_audio_prefilled;
static uint64_t g_audio_first_us, g_audio_batches, g_audio_mixed;
static uint64_t g_audio_starve_start, g_audio_underruns, g_audio_starve_us, g_audio_worst_us;
static const char *trace_path;
static void mark(const char *text) {
    FILE *f = fopen(trace_path, "ab"); assert(f); fputs(text, f); fclose(f);
}
static void dc_vmu_close(void) { mark("vmu\n"); }
static void platform_shutdown(void) { mark("shutdown\n"); }
static void saved_ram(void) { mark("atexit-ram\n"); }
static uint64_t platform_get_ticks_us(void) { return fake_ms * 1000; }
static unsigned dc_aica_audio_read(int16_t *samples, unsigned frames) { (void)samples; (void)frames; return 0; }
static void son_feed(int16_t *samples, int frames) { (void)samples; (void)frames; }
''' + clock + service + audio + r'''
static int worker(void *data) { (void)data; platform_audio_pump(); return 17; }
static VOID WINAPI fiber(void *data) {
    (void)data; assert(SDL_ThreadID()==g_window_thread); platform_audio_pump(); abort();
}
static void push(Uint32 type) { SDL_Event e = {0}; e.type = type; assert(SDL_PushEvent(&e) == 1); }
static int has_quit(void) { SDL_Event e; return SDL_PeepEvents(&e,1,SDL_PEEKEVENT,SDL_QUIT,SDL_QUIT); }
int main(int argc, char **argv) {
    assert(argc == 3); trace_path = argv[2];
    (void)platform_service_close; (void)dc_vmu_close; (void)essai_fermer_si_ecoule;
    SDL_SetMainReady(); assert(SDL_Init(SDL_INIT_EVENTS|SDL_INIT_TIMER) == 0);
    SDL_FlushEvents(SDL_FIRSTEVENT, SDL_LASTEVENT);
    fake_ms = 1000;
    _putenv_s("DCRECOMP_TEST_CLOSE_MS", "0"); essai_delai_init();
    (void)essai_garde;
    g_window_thread = SDL_ThreadID();
    /* A sentinel is sufficient: the service never touches a window object. */
    g_window = (SDL_Window *)(uintptr_t)1;
    if (!strcmp(argv[1], "preserve")) {
        push(SDL_KEYDOWN); push(SDL_WINDOWEVENT); push(SDL_USEREVENT);
        platform_audio_pump();
        SDL_Event events[3];
        assert(SDL_PeepEvents(events,3,SDL_GETEVENT,SDL_FIRSTEVENT,SDL_LASTEVENT)==3);
        assert(events[0].type==SDL_KEYDOWN && events[1].type==SDL_WINDOWEVENT && events[2].type==SDL_USEREVENT);
        assert(g_running && !g_closing); return 0;
    }
    if (!strcmp(argv[1], "no-window")) {
        g_window = NULL; push(SDL_QUIT); platform_audio_pump();
        assert(has_quit()==1 && g_running && !g_closing); return 0;
    }
    if (!strcmp(argv[1], "no-owner")) {
        g_window_thread=0; push(SDL_QUIT); platform_audio_pump();
        assert(has_quit()==1 && g_running && !g_closing); return 0;
    }
    if (!strcmp(argv[1], "wrong-thread")) {
        push(SDL_QUIT);
        SDL_Thread *t=SDL_CreateThread(worker,"not-window-thread",NULL); assert(t);
        int status=0; SDL_WaitThread(t,&status); assert(status==17);
        assert(has_quit()==1 && g_running && !g_closing); return 0;
    }
    if (!strcmp(argv[1], "throttle")) {
        platform_audio_pump(); assert(g_close_poll_at==1016);
        fake_ms=1015; platform_audio_pump(); assert(g_close_poll_at==1016);
        fake_ms=1016; platform_audio_pump(); assert(g_close_poll_at==1032);
        assert(g_running); return 0;
    }
    atexit(saved_ram);
    if (!strcmp(argv[1], "guest-fiber")) {
        assert(ConvertThreadToFiber(NULL));
        void *guest=CreateFiber(65536,fiber,NULL); assert(guest);
        push(SDL_QUIT); SwitchToFiber(guest); abort();
    } else if (!strcmp(argv[1], "deadline-late")) {
        _putenv_s("DCRECOMP_TEST_CLOSE_MS","30000"); essai_delai_init();
        fake_ms=32000; /* First service long after init, never resets deadline. */
    } else if (!strcmp(argv[1], "deadline-boundary")) {
        _putenv_s("DCRECOMP_TEST_CLOSE_MS","30000"); essai_delai_init();
        fake_ms=30999; platform_audio_pump(); assert(has_quit()==0);
        fake_ms=31015; /* At most one service interval after its deadline. */
    } else if (!strcmp(argv[1], "already-stopped")) {
        g_running=false; /* A previous full event poll consumed SDL_QUIT. */
    } else {
        assert(!strcmp(argv[1], "quit")); push(SDL_QUIT);
    }
    platform_audio_pump();
    mark("returned-after-close\n");
    return 3;
}
'''
        code = cls.folder / 'close.c'
        cls.binary = cls.folder / 'close.exe'
        code.write_text(harness, encoding='utf-8')
        result = subprocess.run([str(CLANG), '-std=c11', '-O2', '-Wall', '-Wextra', '-Werror',
                                 '-I', str(SDL/'include/SDL2'), str(code), str(SDL/'lib/libSDL2.dll.a'),
                                 '-o', str(cls.binary)], capture_output=True, text=True, timeout=45)
        if result.returncode:
            cls.temporary.cleanup()
            raise RuntimeError(result.stdout + result.stderr)

    @classmethod
    def tearDownClass(cls):
        cls.temporary.cleanup()

    def run_case(self, name, closing=False):
        trace = self.folder / (name+'.txt')
        env = dict(os.environ, PATH=str(SDL/'bin')+os.pathsep+os.environ.get('PATH',''))
        result = subprocess.run([str(self.binary), name, str(trace)], env=env,
                                capture_output=True, text=True, timeout=6)
        self.assertEqual(result.returncode, 0, result.stdout+result.stderr)
        if closing:
            self.assertEqual(trace.read_text(), 'vmu\nshutdown\natexit-ram\n')
        else:
            self.assertFalse(trace.exists())

    def test_quit_without_audio_or_render_closes_vmu_and_preserves_atexit(self):
        self.run_case('quit', closing=True)

    def test_keyboard_resize_and_user_events_remain_in_order(self):
        self.run_case('preserve')

    def test_background_thread_cannot_pump_or_consume_the_close(self):
        self.run_case('wrong-thread')

    def test_guest_fiber_keeps_the_window_thread_and_closes(self):
        self.run_case('guest-fiber', closing=True)

    def test_no_window_or_owner_is_inactive(self):
        self.run_case('no-window'); self.run_case('no-owner')

    def test_service_is_limited_to_sixteen_milliseconds(self):
        self.run_case('throttle')

    def test_late_first_service_uses_original_test_deadline(self):
        self.run_case('deadline-late', closing=True)

    def test_test_deadline_serviced_within_one_poll_interval(self):
        self.run_case('deadline-boundary', closing=True)

    def test_ignored_previous_quit_still_closes_normally(self):
        self.run_case('already-stopped', closing=True)

    def test_owner_is_recorded_after_window_creation_and_service_precedes_audio_guard(self):
        s = self.source[slice(self.source.index('#else /* HAS_SDL2 */'), None)]
        init = function(s, 'int platform_init(')
        self.assertLess(init.index('SDL_CreateWindow('), init.index('g_window_thread = SDL_ThreadID();'))
        audio = function(s, 'void platform_audio_pump(void)')
        self.assertLess(audio.index('platform_service_close();'), audio.index('if (!g_audio_device)'))


if __name__ == '__main__':
    unittest.main()
