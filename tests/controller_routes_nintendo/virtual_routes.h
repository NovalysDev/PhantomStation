/* Test-only SDL virtual devices. No ROM, user settings or real input changes. */
#ifndef PHANTOM_VIRTUAL_ROUTES_TEST_H
#define PHANTOM_VIRTUAL_ROUTES_TEST_H
#include <SDL.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#ifdef _WIN32
#include <windows.h>
#endif
static unsigned route_checks;
#define CHECK(x) do { ++route_checks; if (!(x)) { fprintf(stderr, "FAIL line %d: %s (%s)\n", __LINE__, #x, SDL_GetError()); exit(1); } } while (0)
static void clear_routes(void) {
    for (int p = 1; p <= 5; ++p) { char key[32]; snprintf(key, sizeof key, "PHANTOM_CONTROLLER_P%d", p); SDL_setenv(key, "none", 1); }
}
static void route(int p, const char *value) {
    char key[32]; snprintf(key, sizeof key, "PHANTOM_CONTROLLER_P%d", p + 1); SDL_setenv(key, value, 1);
}
static void standalone_routes(void) {
    for (int p = 1; p <= 5; ++p) {
        char key[32]; snprintf(key, sizeof key, "PHANTOM_CONTROLLER_P%d", p);
#ifdef _WIN32
        CHECK(SetEnvironmentVariableA(key, NULL));
#else
        CHECK(unsetenv(key) == 0);
#endif
    }
}
static SDL_Joystick *virtual_pad(void) {
    int index = SDL_JoystickAttachVirtual(SDL_JOYSTICK_TYPE_GAMECONTROLLER, SDL_CONTROLLER_AXIS_MAX, SDL_CONTROLLER_BUTTON_MAX, 0);
    CHECK(index >= 0);
    SDL_Joystick *joy = SDL_JoystickOpen(index); CHECK(joy != NULL); return joy;
}
static int device_index(SDL_Joystick *joy) {
    SDL_JoystickID id = SDL_JoystickInstanceID(joy);
    for (int i = 0; i < SDL_NumJoysticks(); ++i) if (SDL_JoystickGetDeviceInstanceID(i) == id) return i;
    return -1;
}
static void guid_choice(SDL_Joystick *joy, char *out, size_t size) {
    int index = device_index(joy), ordinal = 0;
    char wanted[33], other[33]; CHECK(index >= 0);
    SDL_JoystickGetGUIDString(SDL_JoystickGetDeviceGUID(index), wanted, sizeof wanted);
    for (int i = 0; i < index; ++i) {
        SDL_JoystickGetGUIDString(SDL_JoystickGetDeviceGUID(i), other, sizeof other);
        if (!strcmp(wanted, other)) ++ordinal;
    }
    snprintf(out, size, "guid:%s:%d", wanted, ordinal);
}
static SDL_JoystickID controller_id(SDL_GameController *pad) {
    return pad ? SDL_JoystickInstanceID(SDL_GameControllerGetJoystick(pad)) : -1;
}
static void virtual_init(void) {
    SDL_SetMainReady();
    SDL_setenv("SDL_VIDEODRIVER", "dummy", 1); SDL_setenv("SDL_AUDIODRIVER", "dummy", 1);
    SDL_SetHint(SDL_HINT_JOYSTICK_ALLOW_BACKGROUND_EVENTS, "1");
    CHECK(SDL_Init(SDL_INIT_VIDEO | SDL_INIT_GAMECONTROLLER | SDL_INIT_JOYSTICK | SDL_INIT_EVENTS) == 0);
    clear_routes();
}
static void release_virtual(SDL_Joystick *joy) {
    int index = device_index(joy); SDL_JoystickClose(joy);
    if (index >= 0) CHECK(SDL_JoystickDetachVirtual(index) == 0);
}
#endif
