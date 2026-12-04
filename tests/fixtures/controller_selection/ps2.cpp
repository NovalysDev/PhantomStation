#define SDL_MAIN_HANDLED
#include <SDL.h>
#include <cassert>
#include <algorithm>
#include <cmath>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <string>
#include <vector>
static SDL_GameController *g_pads[2] = {};
static bool g_pad_log = false;
static const char *or_unknown(const char *n) { return n ? n : "?"; }
#include "phantom_ps2_controllers.hpp"
enum Button : std::uint16_t { kCross = 1u << 14, kL2 = 1u << 8, kR2 = 1u << 9 };
struct PadBinding { SDL_GameControllerButton button; std::uint16_t mask; };
static const PadBinding kPadButtons[] = {{SDL_CONTROLLER_BUTTON_A, kCross}};
static void rumble(int) {}
static std::uint8_t axis(SDL_GameController *p, SDL_GameControllerAxis a) {
    return static_cast<std::uint8_t>((SDL_GameControllerGetAxis(p, a) + 32768) >> 8);
}
static void read_keyboard(std::uint16_t &bits, std::uint8_t &, std::uint8_t &, std::uint8_t &, std::uint8_t &) { bits |= 1; }
namespace ps2 {
static bool connected[2]; static std::uint16_t buttons[2];
static void set_pad_connected(int p, bool value) { connected[p] = value; }
static void set_pad_pressure(int, int, int) {}
static void set_pad_axis(int, int, int) {}
static void set_pad_buttons(std::uint16_t value, int p) { buttons[p] = value; }
static std::uint64_t frames_run() { return 0; }
}
// PHANTOM_TEST_REAL_POLL_PORT
int main() {
    SDL_SetMainReady();
    assert(SDL_Init(SDL_INIT_JOYSTICK | SDL_INIT_GAMECONTROLLER) == 0);
    SDL_SetHint(SDL_HINT_JOYSTICK_ALLOW_BACKGROUND_EVENTS, "1");
    assert(!phantom_refresh_selected_pads());
    SDL_VirtualJoystickDesc desc{};
    desc.vendor_id = 0xcafe; desc.product_id = 0x1234;
    desc.version = SDL_VIRTUAL_JOYSTICK_DESC_VERSION;
    desc.type = SDL_JOYSTICK_TYPE_GAMECONTROLLER;
    desc.naxes = SDL_CONTROLLER_AXIS_MAX; desc.nbuttons = SDL_CONTROLLER_BUTTON_MAX;
    desc.name = "Phantom synthetic pad";
    const int first = SDL_JoystickAttachVirtualEx(&desc), second = SDL_JoystickAttachVirtualEx(&desc);
    assert(first >= 0 && second >= 0);
    char guid[33], token[64];
    SDL_JoystickGetGUIDString(SDL_JoystickGetDeviceGUID(second), guid, sizeof(guid));
    std::snprintf(token, sizeof(token), "guid:%s:1", guid);
    SDL_setenv("PHANTOM_CONTROLLER_P1", "auto", 1);
    SDL_setenv("PHANTOM_CONTROLLER_P2", token, 1);
    assert(phantom_refresh_selected_pads());
    assert(SDL_JoystickInstanceID(SDL_GameControllerGetJoystick(g_pads[0])) == SDL_JoystickGetDeviceInstanceID(first));
    assert(SDL_JoystickInstanceID(SDL_GameControllerGetJoystick(g_pads[1])) == SDL_JoystickGetDeviceInstanceID(second));
    SDL_Joystick *virtual_second = SDL_JoystickOpen(second);
    SDL_JoystickSetVirtualButton(virtual_second, SDL_CONTROLLER_BUTTON_A, 1);
    SDL_JoystickUpdate(); SDL_GameControllerUpdate();
    poll_port(0); poll_port(1);
    assert((ps2::buttons[1] & kCross) && !(ps2::buttons[0] & kCross));
    SDL_setenv("PHANTOM_CONTROLLER_P1", "path:unplugged-device", 1);
    SDL_setenv("PHANTOM_CONTROLLER_P2", "keyboard", 1);
    assert(phantom_refresh_selected_pads());
    poll_port(0); poll_port(1);
    assert(!g_pads[0] && !g_pads[1]);
    assert(!ps2::connected[0] && ps2::connected[1]);
    assert(ps2::buttons[0] == 0 && ps2::buttons[1] == 1);
    SDL_setenv("PHANTOM_CONTROLLER_P1", token, 1);
    SDL_setenv("PHANTOM_CONTROLLER_P2", "auto", 1);
    assert(phantom_refresh_selected_pads());
    assert(SDL_JoystickInstanceID(SDL_GameControllerGetJoystick(g_pads[0])) == SDL_JoystickGetDeviceInstanceID(second));
    assert(SDL_JoystickInstanceID(SDL_GameControllerGetJoystick(g_pads[1])) == SDL_JoystickGetDeviceInstanceID(first));
    SDL_setenv("PHANTOM_MAX_PLAYERS", "1", 1);
    assert(phantom_refresh_selected_pads());
    assert(!g_pads[1] && !phantom_pad_keyboard_allowed(1));
    SDL_JoystickClose(virtual_second);
    for (auto *p : g_pads) if (p) SDL_GameControllerClose(p);
    SDL_Quit();
    puts("PS2 native selection and real poll_port: passed");
}
