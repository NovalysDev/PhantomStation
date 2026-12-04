"""SDL virtual tests for the installed dedicated input adapter; no game run."""
from pathlib import Path
import importlib.util
import json
import os
import subprocess
import tempfile
import unittest
import shutil

ROOT=Path(__file__).resolve().parents[1]
TOOLS=ROOT/'toolchain/bin'
CHECKOUT=ROOT/'test-local/goldeneye-pc-pal'
WORK=ROOT/'work/reprise-20261204/goldeneye-routes'


def function(source,signature):
    start=source.index(signature);end=source.index('{',start)+1;depth=1
    while depth:
        depth+=(source[end]=='{')-(source[end]=='}');end+=1
    return source[start:end]


@unittest.skipUnless((CHECKOUT/'port/src/input.c').is_file(), 'dedicated source checkout required')
class GoldenEyeRoutes(unittest.TestCase):
    def test_patch_application_is_repeatable_and_copies_policy(self):
        spec=importlib.util.spec_from_file_location('goldeneye_route_patcher',ROOT/'outils/appliquer_routes_goldeneye.py')
        tool=importlib.util.module_from_spec(spec);spec.loader.exec_module(tool)
        WORK.mkdir(parents=True,exist_ok=True)
        with tempfile.TemporaryDirectory(prefix='patch-',dir=WORK) as temporary:
            checkout=Path(temporary);source=checkout/'port/src/input.c';source.parent.mkdir(parents=True)
            source.write_bytes((CHECKOUT/'port/src/input.c').read_bytes())
            reverted=subprocess.run([shutil.which('git'),'apply','--reverse',str(ROOT/'patches/goldeneye-controller-routes.patch')],
                cwd=checkout,capture_output=True,text=True,timeout=30)
            self.assertEqual(reverted.returncode,0,reverted.stderr)
            before=source.read_bytes()
            self.assertTrue(tool.prepare(checkout,True)['can_apply']);self.assertEqual(source.read_bytes(),before)
            tool.prepare(checkout);self.assertEqual(source.read_text(encoding='utf-8'),(CHECKOUT/'port/src/input.c').read_text(encoding='utf-8'))
            self.assertTrue(tool.prepare(checkout)['source_patch_already_applied'])
            self.assertEqual((checkout/'port/include/phantom_controller_selection.h').read_bytes(),(ROOT/'phantom_controller_selection.h').read_bytes())

    def test_installed_route_functions_with_real_sdl_virtual_devices(self):
        source=(CHECKOUT/'port/src/input.c').read_text(encoding='utf-8-sig')
        signatures=['static int phantomControllerKeyboard(', 'static int mpRoute(', 'static int inputMpKbmP1(',
            'static int inputMpPadsOwnP1(', 'static SDL_GameController *slotPad(', 'static int padSeatForSlot(',
            'static int padSeatOf(', 'static void phantomRefreshControllerChoices(', 'static void phantomOpenControllerRoutes(',
            'static void inputOpenPads(', 'void inputDestroy(', 'unsigned inputComputePad(', 'int portMouseAimPdGetTurn(']
        prefix='''#define SDL_MAIN_HANDLED
#include <SDL.h>
#include <stdio.h>
#include <string.h>
#include "phantom_controller_selection.h"
#define MAX_PADS 4
#define LOG_NOTE 0
#define PADFAM_XBOX 0
#define GEPD_CROSSHAIR_LIMIT 100.0
typedef float f32;
static int phantomRoutesActive,phantomRoutePlayers=MAX_PADS;
static char *phantomRouteOwned[MAX_PADS];
static const char *phantomRoutes[MAX_PADS];
static SDL_atomic_t phantomKeyboardMask;
static SDL_GameController *pads[MAX_PADS];
static SDL_JoystickID padInst[MAX_PADS]={-1,-1,-1,-1};
static int s_matchSeatMask,s_seatCompactOwed,nRealPads,numControllers,connectedMask=1;
static int padRumbleOn[MAX_PADS],padFamily[MAX_PADS],padActPrev[MAX_PADS],padSelectPrev[MAX_PADS];
static double padSmSX[MAX_PADS],padSmSY[MAX_PADS];
static int in_match,mpInputMode,s_slot=-1,compute_calls,player_num;
static int inputMpSplit(void){return in_match;}
static void sysLogPrintf(int level,const char *format,...){(void)level;(void)format;}
static void padDetectRumble(int p){padRumbleOn[p]=0;}
static void padDetectFamily(int p){padFamily[p]=0;}
static int optionsOverlayIsOpen(void){return 0;}
static int getPlayerCount(void){return 4;}
static unsigned inputComputePadSlot(int i,signed char*x,signed char*y){(void)i;*x=0;*y=0;++compute_calls;return 0x1234;}
enum{MPR_KBMP1=1,MPR_PADSP1=2};
static void *g_CurrentPlayer=(void*)1;
static struct{double crossX,crossY;}s_aimSt[4];
static int portMouseAimPdActive(void){return 1;}
static double aimRangeScale(void){return 1;}
'''
        WORK.mkdir(parents=True,exist_ok=True);logs=[]
        with tempfile.TemporaryDirectory(prefix='native-',dir=WORK) as temporary:
            folder=Path(temporary);header=folder/'actual-routes.h'
            header.write_text(prefix+'\n\n'.join(function(source,s) for s in signatures),encoding='utf-8')
            env=dict(os.environ,TEMP=str(folder),TMP=str(folder),PATH=str(TOOLS)+os.pathsep+os.environ.get('PATH',''))
            commands=[
                [str(TOOLS/'cmake.exe'),'-S',str(Path(__file__).parent/'goldeneye_controller_routes'),'-B',str(folder/'build'),'-G','Ninja',
                 '-DCMAKE_C_COMPILER='+(TOOLS/'clang.exe').as_posix(),'-DCMAKE_MAKE_PROGRAM='+(TOOLS/'ninja.exe').as_posix(),
                 '-DPHANTOM_ROOT='+ROOT.as_posix(),'-DPHANTOM_ROUTES_SOURCE='+header.as_posix()],
                [str(TOOLS/'cmake.exe'),'--build',str(folder/'build')],
                [str(folder/'build/goldeneye_routes.exe')]]
            for command in commands:
                result=subprocess.run(command,cwd=ROOT,env=env,capture_output=True,text=True,timeout=60,
                    creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
                logs.extend([repr(command),result.stdout,result.stderr])
                (WORK/'validation.log').write_text('\n'.join(logs),encoding='utf-8')
                self.assertEqual(result.returncode,0,result.stdout+result.stderr)
            self.assertIn('PASS GoldenEye installed route functions:',result.stdout)
            (WORK/'validation.json').write_text(json.dumps(dict(passed=True,output=result.stdout,
                original_function_bodies_extracted_unchanged=True,game_or_rom_started=False),indent=2),encoding='utf-8')


if __name__=='__main__':unittest.main(verbosity=2)
