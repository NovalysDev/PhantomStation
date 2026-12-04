/* Included after close_player(), with PlayerInput and g_players available. */
#pragma once
#include "phantom_controller_selection.h"
#include <cstdio>
#include <string>
#include <vector>

static bool phantom_refresh_selected_controllers() {
    const char *choices[PSX_MAX_PLAYERS];
    std::string choice_storage[PSX_MAX_PLAYERS];
    int current[PSX_MAX_PLAYERS], selected[PSX_MAX_PLAYERS];
    bool configured = false;
    for (int p = 0; p < PSX_MAX_PLAYERS; ++p) {
        char name[48];
        std::snprintf(name, sizeof(name), "PHANTOM_CONTROLLER_P%d", p + 1);
        const char *value = SDL_getenv(name);
        configured = configured || value != nullptr;
        // SDL2's Windows getenv uses one shared buffer. Copy before its next call.
        if (value) choice_storage[p] = value;
        choices[p] = value ? choice_storage[p].c_str() : nullptr;
        current[p] = g_players[p].handle && SDL_GameControllerGetAttached(g_players[p].handle)
            ? static_cast<int>(g_players[p].instance) : -1;
    }
    if (!configured) return false; // Preserve the engine's own saved choices.
    std::vector<PhantomControllerDevice> devices;
    const char *test_only = SDL_getenv("PHANTOM_TEST_VIRTUAL_ONLY");
    const bool virtual_only = test_only && !std::strcmp(test_only, "1");
    const int count = SDL_NumJoysticks();
    devices.reserve(count > 0 ? count : 0);
    for (int i = 0; i < count; ++i) {
        PhantomControllerDevice device{};
        device.index = i;
        device.instance = static_cast<int>(SDL_JoystickGetDeviceInstanceID(i));
#if defined(PSX_SDL3)
        device.path = SDL_GetJoystickPathForID(SDL_JoystickGetDeviceInstanceID(i));
#elif SDL_VERSION_ATLEAST(2, 24, 0)
        device.path = SDL_JoystickPathForIndex(i);
#endif
        SDL_JoystickGetGUIDString(SDL_JoystickGetDeviceGUID(i), device.guid, sizeof(device.guid));
        for (const auto &earlier : devices)
            if (!std::strcmp(earlier.guid, device.guid)) ++device.ordinal;
        device.supported = SDL_IsGameController(i) ? 1 : 0;
        if (virtual_only) {
#if defined(PSX_SDL3)
            if (!SDL_IsJoystickVirtual(SDL_JoystickGetDeviceInstanceID(i))) device.supported = 0;
#else
            if (!SDL_JoystickIsVirtual(i)) device.supported = 0;
#endif
        }
        devices.push_back(device);
    }
    phantom_controller_resolve(choices, PSX_MAX_PLAYERS, devices.data(), count, current, selected);
    /* Close all changed handles first, including a device moving to a later port. */
    for (int p = 0; p < PSX_MAX_PLAYERS; ++p) {
        if (g_players[p].handle && (selected[p] < 0 || current[p] < 0 ||
            current[p] != static_cast<int>(SDL_JoystickGetDeviceInstanceID(selected[p]))))
            close_player(g_players[p]);
    }
    for (int p = 0; p < PSX_MAX_PLAYERS; ++p) {
        PlayerInput &player = g_players[p];
        player.guid[0] = '\0';
        player.kind = phantom_controller_keyboard_allowed(choices, PSX_MAX_PLAYERS, p) ? 1 : 0;
        if (selected[p] < 0) continue;
        if (!player.handle) player.handle = SDL_GameControllerOpen(selected[p]);
        if (!player.handle) continue; // An explicit failed open remains empty.
        player.kind = 2;
        SDL_Joystick *joy = SDL_GameControllerGetJoystick(player.handle);
        player.instance = joy ? SDL_JoystickInstanceID(joy) : -1;
        player.preferred_instance = player.instance;
        SDL_JoystickGetGUIDString(SDL_JoystickGetDeviceGUID(selected[p]), player.guid, sizeof(player.guid));
        player.steering_wheel = psx_controller_name_is_wheel(SDL_GameControllerName(player.handle));
    }
    return true;
}
