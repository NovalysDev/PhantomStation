// Read-only SDL3 inventory. Never opens a gamepad or samples buttons/axes.
#define SDL_MAIN_HANDLED
#include <SDL3/SDL.h>
#include <cstdio>
#include <cstring>

static void json_string(const char *text) {
    std::putchar('"');
    for (const unsigned char *p = reinterpret_cast<const unsigned char *>(text ? text : ""); *p; ++p) {
        if (*p == '"' || *p == '\\') std::putchar('\\');
        if (*p < 0x20) std::printf("\\u%04x", static_cast<unsigned>(*p));
        else std::putchar(*p);
    }
    std::putchar('"');
}

int main() {
    if (!SDL_Init(SDL_INIT_GAMEPAD)) {
        std::fprintf(stderr, "SDL3 controller inventory: %s\n", SDL_GetError());
        return 1;
    }
    int count = 0;
    SDL_JoystickID *ids = SDL_GetJoysticks(&count);
    if (!ids && count == 0) {
        std::fprintf(stderr, "SDL3 joystick inventory: %s\n", SDL_GetError());
        SDL_Quit();
        return 1;
    }
    bool first = true;
    std::putchar('[');
    for (int i = 0; i < count; ++i) {
        if (!SDL_IsGamepad(ids[i])) continue;
        char guid[33];
        SDL_GUIDToString(SDL_GetJoystickGUIDForID(ids[i]), guid, sizeof(guid));
        int ordinal = 0;
        for (int j = 0; j < i; ++j) {
            char previous[33];
            SDL_GUIDToString(SDL_GetJoystickGUIDForID(ids[j]), previous, sizeof(previous));
            if (!std::strcmp(guid, previous)) ++ordinal;
        }
        if (!first) std::putchar(',');
        first = false;
        std::printf("{\"path\":"); json_string(SDL_GetJoystickPathForID(ids[i]));
        std::printf(",\"name\":"); json_string(SDL_GetGamepadNameForID(ids[i]));
        std::printf(",\"guid\":"); json_string(guid);
        std::printf(",\"ordinal\":%d}", ordinal);
    }
    std::puts("]");
    SDL_free(ids);
    SDL_Quit();
    return 0;
}
