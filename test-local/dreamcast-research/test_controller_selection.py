"""Dreamcast physical port assignment with the actual SDL adapter and fake devices.

No SDL window, real USB/BT device or game. SDL's real declarations validate
adapter signatures; deterministic stubs exercise reconnect/reorder and inputs.
"""
from pathlib import Path
import os
import subprocess
import tempfile
import unittest

LAB = Path(__file__).resolve().parent
ROOT = LAB.parents[1]
ENGINE = LAB/'dcrecomp'
SDL = ROOT/'n64-engine/generique/SDL2/include/SDL2'
PLATFORM = (ENGINE/'src/platform/platform_sdl2.c').read_text(encoding='utf-8-sig')
HW = (ENGINE/'src/hal/dc_hardware.c').read_text(encoding='utf-8-sig')


def function(source, signature):
    start = source.index(signature)
    end = source.index('{',start)+1
    depth = 1
    while depth:
        depth += (source[end]=='{')-(source[end]=='}')
        end += 1
    return source[start:end]


HARNESS = r'''
#define SDL_MAIN_HANDLED
#include <SDL.h>
#include "hal/dc_hardware.h"
#include "platform/phantom_controller_selection.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
struct DCHardware { MapleController controllers[4]; bool controller_connected[4]; };
$MAPLE_CONNECTED
$MAPLE_GETTER
struct _SDL_GameController { int physical; };
struct FakeDevice { const char *path; int supported; unsigned char guid; Uint8 buttons[SDL_CONTROLLER_BUTTON_MAX]; Sint16 axes[SDL_CONTROLLER_AXIS_MAX]; };
static struct FakeDevice fake[8];
static struct _SDL_GameController handles[8];
static int order[8], device_count, opens, closes;
static Uint64 now;
static const char *settings[4], *disable_physical;
static char *fake_getenv(const char *key) {
    /* Windows SDL_getenv may reuse one buffer. Never retain its raw pointer. */
    static char shared[4096];
    const char *value = NULL;
    if (!strcmp(key,"DCRECOMP_TEST_NO_CONTROLLERS")) value = disable_physical;
    for (int p=0;p<4;++p) {
        char name[32]; snprintf(name,sizeof name,"PHANTOM_CONTROLLER_P%d",p+1);
        if (!strcmp(key,name)) value = settings[p];
    }
    snprintf(shared,sizeof shared,"%s",value ? value : "");
    return value ? shared : NULL;
}
int SDL_NumJoysticks(void) { return device_count; }
SDL_bool SDL_IsGameController(int index) { return index>=0 && index<device_count && fake[order[index]].supported ? SDL_TRUE : SDL_FALSE; }
SDL_JoystickID SDL_JoystickGetDeviceInstanceID(int index) { return index>=0 && index<device_count ? 100+order[index] : -1; }
SDL_JoystickGUID SDL_JoystickGetDeviceGUID(int index) {
    SDL_JoystickGUID guid; memset(&guid,fake[order[index]].guid,sizeof guid); return guid;
}
void SDL_JoystickGetGUIDString(SDL_JoystickGUID guid,char *text,int size) {
    if(size<33)return;
    for(int i=0;i<16;++i)snprintf(text+i*2,3,"%02x",guid.data[i]);
}
const char *SDL_JoystickPathForIndex(int index) { return fake[order[index]].path; }
SDL_GameController *SDL_GameControllerOpen(int index) {
    if(!SDL_IsGameController(index))return NULL;
    ++opens;return &handles[order[index]];
}
void SDL_GameControllerClose(SDL_GameController *pad) { (void)pad; ++closes; }
SDL_Joystick *SDL_GameControllerGetJoystick(SDL_GameController *pad) { return (SDL_Joystick *)(void *)pad; }
SDL_JoystickID SDL_JoystickInstanceID(SDL_Joystick *joy) { return 100+((SDL_GameController *)(void *)joy)->physical; }
SDL_bool SDL_GameControllerGetAttached(SDL_GameController *pad) {
    for(int i=0;i<device_count;++i)if(order[i]==pad->physical)return SDL_TRUE;
    return SDL_FALSE;
}
const char *SDL_GameControllerName(SDL_GameController *pad) { (void)pad;return "synthetic controller"; }
Uint8 SDL_GameControllerGetButton(SDL_GameController *pad,SDL_GameControllerButton button) { return fake[pad->physical].buttons[button]; }
Sint16 SDL_GameControllerGetAxis(SDL_GameController *pad,SDL_GameControllerAxis axis) { return fake[pad->physical].axes[axis]; }
Uint64 SDL_GetTicks64(void) { return now; }
int dc_cheats_menu_is_open(void) { return 0; }
#define getenv fake_getenv
$ADAPTER
static unsigned checks;
#define CHECK(x) do { ++checks; if(!(x)) { fprintf(stderr,"FAIL line %d: %s\n",__LINE__,#x);return 1; } } while(0)
static void reset(DCHardware *hw) {
    memset(hw,0,sizeof *hw);memset(fake,0,sizeof fake);memset(g_pads,0,sizeof g_pads);
    memset(g_pad_state,0,sizeof g_pad_state);memset(g_pad_since,0,sizeof g_pad_since);
    memset(g_keyboard_ports,0,sizeof g_keyboard_ports);memset(settings,0,sizeof settings);
    disable_physical=NULL;device_count=opens=closes=0;now=100;
    g_keyboard_buttons=0xffff;g_key_ltrig=g_key_rtrig=0;
    for(int i=0;i<8;++i){handles[i].physical=i;order[i]=i;fake[i].supported=1;fake[i].guid=0xaa;}
    fake[0].path="usb:first";fake[1].path="bluetooth:second";fake[2].path="usb:third";
    for(int i=0;i<4;++i)hw->controllers[i].buttons=0xffff;
}
int main(void) {
    DCHardware hw;
    /* No config preserves automatic pads and the historical P1 keyboard. */
    reset(&hw);device_count=2;open_pad(0,&hw);poll_pads(&hw);
    CHECK(g_pads[0]==&handles[0] && g_pads[1]==&handles[1]);
    CHECK(opens==2 && closes==0);
    CHECK(g_keyboard_ports[0] && !g_keyboard_ports[1]);
    g_keyboard_buttons=0xfff7;poll_pads(&hw);
    CHECK(hw.controllers[0].buttons==0xfff7 && hw.controllers[1].buttons==0xffff);
    /* Explicit P2 reserves the first device before P1's auto allocation. */
    settings[1]="path:usb:first";refresh_pads(&hw);
    CHECK(hw.controllers[0].buttons==0xffff && hw.controllers[1].buttons==0xffff);
    CHECK(g_pads[0]==&handles[1] && g_pads[1]==&handles[0]);
    CHECK(opens==2 && closes==0); /* transfer the open handles, no duplicates */
    g_keyboard_buttons=0xffff;fake[0].buttons[SDL_CONTROLLER_BUTTON_A]=1;
    fake[0].axes[SDL_CONTROLLER_AXIS_LEFTX]=16384;poll_pads(&hw);
    CHECK((hw.controllers[1].buttons&CONT_A)==0 && hw.controllers[0].buttons==0xffff);
    CHECK(hw.controllers[1].joyx==64 && hw.controllers[0].joyx==0);
    /* Enumeration order changes do not invert players. */
    order[0]=1;order[1]=0;refresh_pads(&hw);
    CHECK(g_pads[0]==&handles[1] && g_pads[1]==&handles[0]);
    /* Unplug explicit device: empty/neutral P2, not the other controller. */
    device_count=1;close_pad(100,&hw);poll_pads(&hw);
    CHECK(g_pads[1]==NULL && !hw.controller_connected[1]);
    CHECK(hw.controllers[1].buttons==0xffff && hw.controllers[1].joyx==0);
    CHECK(hw.controllers[1].ltrig==0 && hw.controllers[1].rtrig==0);
    CHECK(g_pads[0]==&handles[1] && closes==1);
    device_count=2;open_pad(1,&hw);poll_pads(&hw);
    CHECK(g_pads[1]==&handles[0] && hw.controller_connected[1]);
    /* NONE never receives keyboard, buttons, axes or stale short-tap holds. */
    settings[0]="none";settings[1]="none";settings[2]="none";settings[3]="none";
    g_keyboard_buttons=0;g_key_ltrig=g_key_rtrig=255;refresh_pads(&hw);poll_pads(&hw);
    CHECK(!hw.controller_connected[0] && !hw.controller_connected[1]);
    CHECK(hw.controllers[0].buttons==0xffff && hw.controllers[1].buttons==0xffff);
    CHECK(!g_keyboard_ports[0] && !g_keyboard_ports[1]);
    /* Keyboard can belong to P4, with no keyboard leak to P1. */
    settings[3]="keyboard";refresh_pads(&hw);poll_pads(&hw);
    CHECK(hw.controller_connected[3] && !hw.controller_connected[0]);
    CHECK(hw.controllers[3].buttons==0 && hw.controllers[3].rtrig==255);
    settings[1]="keyboard";refresh_pads(&hw);poll_pads(&hw);
    CHECK(hw.controller_connected[1] && !hw.controller_connected[3]); /* first wins */
    CHECK(hw.controllers[3].buttons==0xffff && hw.controllers[3].rtrig==0);
    /* Duplicate explicit choices cannot open the same physical pad twice. */
    reset(&hw);device_count=2;settings[0]="path:usb:first";settings[1]=settings[0];
    refresh_pads(&hw);poll_pads(&hw);
    CHECK(g_pads[0]==&handles[0] && g_pads[1]==NULL && g_pads[2]==&handles[1]);
    CHECK(!hw.controller_connected[1] && opens==2);
    CHECK(!g_keyboard_ports[0]); /* explicit physical P1 does not merge keys */
    g_keyboard_buttons=0;poll_pads(&hw);CHECK(hw.controllers[0].buttons==0xffff);
    /* A missing or malformed explicit identity never silently becomes AUTO. */
    settings[0]="path:missing";settings[1]="guid:bad:0";
    refresh_pads(&hw);poll_pads(&hw);
    CHECK(!hw.controller_connected[0] && !hw.controller_connected[1]);
    CHECK(g_pads[2]==&handles[1]);
    /* GUID ordinals count unsupported devices too, matching launcher UI. */
    reset(&hw);device_count=2;fake[0].supported=0;
    settings[0]="guid:AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA:1";
    settings[1]=settings[2]=settings[3]="none";refresh_pads(&hw);poll_pads(&hw);
    CHECK(g_pads[0]==&handles[1] && opens==1);
    /* Held/recently released buttons and axes are neutral after reconnect. */
    fake[1].buttons[SDL_CONTROLLER_BUTTON_A]=1;poll_pads(&hw);
    CHECK(!(hw.controllers[0].buttons&CONT_A));
    fake[1].buttons[SDL_CONTROLLER_BUTTON_A]=0;++now;poll_pads(&hw);
    CHECK(!(hw.controllers[0].buttons&CONT_A)); /* preserved short tap */
    device_count=0;close_pad(101,&hw);
    CHECK(!hw.controller_connected[0] && hw.controllers[0].buttons==0xffff);
    device_count=2;++now;open_pad(1,&hw);poll_pads(&hw);
    CHECK(hw.controllers[0].buttons==0xffff && !g_pad_state[0][2]);
    /* Isolated learning can disable physical devices, preserving keyboard. */
    reset(&hw);device_count=2;disable_physical="1";refresh_pads(&hw);
    CHECK(opens==0 && hw.controller_connected[0] && !hw.controller_connected[1]);
    CHECK(g_keyboard_ports[0]);
    printf("PASS %u physical controller/port checks\n",checks);
    return 0;
}
'''


class ControllerSelection(unittest.TestCase):
    def test_canonical_policy_and_event_periodic_refresh_are_wired(self):
        self.assertEqual((ENGINE/'include/platform/phantom_controller_selection.h').read_bytes(),
                         (ROOT/'phantom_controller_selection.h').read_bytes())
        self.assertIn('#include "platform/phantom_controller_selection.h"',PLATFORM)
        polling = PLATFORM[PLATFORM.rindex('bool platform_poll_events(DCHardware *hw)'):]
        self.assertIn('SDL_CONTROLLERDEVICEADDED',polling)
        self.assertIn('SDL_CONTROLLERDEVICEREMOVED',polling)
        self.assertIn('SDL_GetTicks64() - g_pads_refresh_at >= 1000u',polling)

    def test_real_adapter_with_synthetic_usb_bluetooth_reconnect_and_keyboard(self):
        source = HARNESS.replace('$MAPLE_CONNECTED',function(HW,'void dc_maple_set_connected(DCHardware *hw, int port, bool connected) {'))
        source = source.replace('$MAPLE_GETTER',function(HW,'MapleController* dc_maple_get_controller(DCHardware *hw, int port) {'))
        start = PLATFORM.index('static SDL_GameController *g_pads[4];')
        end = PLATFORM.index("/* Fermeture automatique d'un essai",start)
        source = source.replace('$ADAPTER',PLATFORM[start:end])
        temp = ROOT/'work/reprise-20261204/controller-dc/tmp';temp.mkdir(parents=True,exist_ok=True)
        clang = ROOT/'toolchain/bin/clang.exe'
        env = dict(os.environ,TEMP=str(temp),TMP=str(temp),PATH=str(clang.parent)+os.pathsep+os.environ.get('PATH',''))
        with tempfile.TemporaryDirectory(prefix='ports-',dir=temp) as temporary:
            work = Path(temporary);c = work/'ports.c';c.write_text(source,encoding='utf-8')
            for level in ('-O0','-O1','-O2'):
                with self.subTest(level=level):
                    exe = work/('ports'+level+'.exe')
                    compile = subprocess.run([str(clang),'-std=c11',level,'-Wall','-Werror=implicit-function-declaration',
                                              '-I',str(ENGINE/'include'),'-I',str(SDL),str(c),'-o',str(exe)],
                                             cwd=ROOT,env=env,capture_output=True,text=True,timeout=60)
                    self.assertEqual(compile.returncode,0,compile.stdout+compile.stderr)
                    run = subprocess.run([str(exe)],cwd=ROOT,env=env,capture_output=True,text=True,timeout=30)
                    self.assertEqual(run.returncode,0,run.stdout+run.stderr)
                    self.assertRegex(run.stdout,r'PASS \d+ physical controller/port checks')


if __name__=='__main__':
    unittest.main(verbosity=2)
