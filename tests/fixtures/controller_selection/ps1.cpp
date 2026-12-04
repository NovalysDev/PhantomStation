#define SDL_MAIN_HANDLED
#include "psx_sdl.h"
#include <cassert>
#include <cstdio>
#include <cstring>
#define PSX_MAX_PLAYERS 4
struct PlayerInput {
    int kind = 0;
    char guid[40] = {};
    SDL_GameController *handle = nullptr;
    SDL_JoystickID instance = -1, preferred_instance = -1;
    bool steering_wheel = false;
};
static PlayerInput g_players[PSX_MAX_PLAYERS];
static bool psx_controller_name_is_wheel(const char *) { return false; }
static void close_player(PlayerInput &p) {
    if (p.handle) SDL_GameControllerClose(p.handle);
    p.handle = nullptr; p.instance = -1;
}
#include "phantom_ps1_controllers.hpp"

static int attach() {
    SDL_VirtualJoystickDesc desc{};
    desc.vendor_id = 0xcafe; desc.product_id = 0x1234;
#if defined(PSX_SDL3)
    SDL_INIT_INTERFACE(&desc);
    desc.type = SDL_JOYSTICK_TYPE_GAMEPAD;
    desc.naxes = SDL_GAMEPAD_AXIS_COUNT;
    desc.nbuttons = SDL_GAMEPAD_BUTTON_COUNT;
    desc.button_mask = 0x7fff; desc.axis_mask = 0x3f;
    desc.name = "Phantom synthetic pad";
    if (!SDL_AttachVirtualJoystick(&desc)) return -1;
    return SDL_NumJoysticks() - 1;
#else
    desc.version = SDL_VIRTUAL_JOYSTICK_DESC_VERSION;
    desc.type = SDL_JOYSTICK_TYPE_GAMECONTROLLER;
    desc.naxes = SDL_CONTROLLER_AXIS_MAX; desc.nbuttons = SDL_CONTROLLER_BUTTON_MAX;
    desc.name = "Phantom synthetic pad";
    return SDL_JoystickAttachVirtualEx(&desc);
#endif
}
static void env(int p, const char *value) {
    char key[48]; std::snprintf(key, sizeof(key), "PHANTOM_CONTROLLER_P%d", p);
#if defined(PSX_SDL3)
    SDL_SetEnvironmentVariable(SDL_GetEnvironment(), key, value, true);
#else
    SDL_setenv(key, value, 1);
#endif
}
int main() {
#if !defined(PSX_SDL3)
    SDL_SetMainReady();
#endif
    assert(SDL_Init(SDL_INIT_JOYSTICK | SDL_INIT_GAMECONTROLLER) == 0);
    g_players[0].kind = 1;
    assert(!phantom_refresh_selected_controllers());
    assert(g_players[0].kind == 1); // no app setting preserves native configuration
    const int first = attach(), second = attach();
    assert(first >= 0 && second >= 0);
    char guid[33], other_guid[33], token[64];
    SDL_JoystickGetGUIDString(SDL_JoystickGetDeviceGUID(first), guid, sizeof(guid));
    SDL_JoystickGetGUIDString(SDL_JoystickGetDeviceGUID(second), other_guid, sizeof(other_guid));
    assert(!std::strcmp(guid, other_guid));
    std::snprintf(token, sizeof(token), "guid:%s:1", guid);
    env(1, "auto"); env(2, token); env(3, "none"); env(4, "none");
    assert(phantom_refresh_selected_controllers());
    assert(g_players[0].instance == SDL_JoystickGetDeviceInstanceID(first));
    assert(g_players[1].instance == SDL_JoystickGetDeviceInstanceID(second));
    env(1, token); env(2, "none");
    assert(phantom_refresh_selected_controllers());
    assert(g_players[0].instance == SDL_JoystickGetDeviceInstanceID(second));
    assert(g_players[1].kind == 0 && !g_players[1].handle);
    env(1, "path:absent-device"); env(2, "keyboard");
    assert(phantom_refresh_selected_controllers());
    assert(g_players[0].kind == 0 && !g_players[0].handle);
    assert(g_players[1].kind == 1 && !g_players[1].handle);
    env(1, token); env(2, token);
    assert(phantom_refresh_selected_controllers());
    assert(g_players[0].kind == 2 && g_players[1].kind == 0);
    for (auto &p : g_players) close_player(p);
    SDL_Quit();
    puts("PS1 native selection: passed");
}
