/* Shared physical-controller selection policy. C99 and C++ compatible.
 * SDL adapters enumerate ALL joysticks before filtering supported devices:
 * ordinal is the zero-based occurrence of a GUID in that complete list.
 * A missing explicit device leaves its port empty; it never becomes auto. */
#ifndef PHANTOM_CONTROLLER_SELECTION_H
#define PHANTOM_CONTROLLER_SELECTION_H
#include <limits.h>
#include <string.h>

typedef struct PhantomControllerDevice {
    int index;
    const char *path;
    char guid[33];
    int ordinal;
    int instance;
    int supported;
} PhantomControllerDevice;

enum PhantomControllerChoice {
    PHANTOM_CONTROLLER_AUTO,
    PHANTOM_CONTROLLER_NONE,
    PHANTOM_CONTROLLER_KEYBOARD,
    PHANTOM_CONTROLLER_EXPLICIT,
    PHANTOM_CONTROLLER_INVALID
};

static inline int phantom_controller_hex(int c) {
    if (c >= '0' && c <= '9') return c - '0';
    if (c >= 'a' && c <= 'f') return c - 'a' + 10;
    if (c >= 'A' && c <= 'F') return c - 'A' + 10;
    return -1;
}

static inline int phantom_controller_guid_token(const char *choice, int *ordinal) {
    const char *p;
    int i, value = 0;
    if (!choice || strncmp(choice, "guid:", 5)) return 0;
    p = choice + 5;
    for (i = 0; i < 32; ++i)
        if (!p[i] || phantom_controller_hex((unsigned char)p[i]) < 0) return 0;
    if (p[32] != ':' || !p[33]) return 0;
    for (p += 33; *p; ++p) {
        if (*p < '0' || *p > '9' || value > (INT_MAX - (*p - '0')) / 10) return 0;
        value = value * 10 + (*p - '0');
    }
    if (ordinal) *ordinal = value;
    return 1;
}

static inline int phantom_controller_choice_kind(const char *choice) {
    if (!choice || !choice[0] || !strcmp(choice, "auto")) return PHANTOM_CONTROLLER_AUTO;
    if (!strcmp(choice, "none")) return PHANTOM_CONTROLLER_NONE;
    if (!strcmp(choice, "keyboard")) return PHANTOM_CONTROLLER_KEYBOARD;
    if ((!strncmp(choice, "path:", 5) && choice[5]) ||
        phantom_controller_guid_token(choice, 0)) return PHANTOM_CONTROLLER_EXPLICIT;
    return PHANTOM_CONTROLLER_INVALID;
}

static inline int phantom_controller_matches(const char *choice, const PhantomControllerDevice *device) {
    int i, ordinal;
    if (!device || !device->supported || !choice) return 0;
    if (!strncmp(choice, "path:", 5))
        return device->path && !strcmp(choice + 5, device->path);
    if (!phantom_controller_guid_token(choice, &ordinal) || ordinal != device->ordinal) return 0;
    for (i = 0; i < 32; ++i)
        if (!device->guid[i] || phantom_controller_hex((unsigned char)choice[i + 5]) !=
            phantom_controller_hex((unsigned char)device->guid[i])) return 0;
    return device->guid[32] == '\0';
}

static inline int phantom_controller_claimed(const int *selected, int ports, int index) {
    int p;
    for (p = 0; p < ports; ++p) if (selected[p] == index) return 1;
    return 0;
}

static inline void phantom_controller_resolve(
        const char *const *choices, int ports,
        const PhantomControllerDevice *devices, int count,
        const int *current_instances, int *selected_indices) {
    int p, d;
    if (!selected_indices || ports < 0) return;
    for (p = 0; p < ports; ++p) selected_indices[p] = -1;
    if (!devices || count <= 0) return;
    /* Reserve explicit choices before any automatic allocation. */
    for (p = 0; p < ports; ++p) {
        const char *choice = choices ? choices[p] : 0;
        if (phantom_controller_choice_kind(choice) != PHANTOM_CONTROLLER_EXPLICIT) continue;
        for (d = 0; d < count; ++d)
            if (devices[d].index >= 0 && phantom_controller_matches(choice, &devices[d]) &&
                !phantom_controller_claimed(selected_indices, ports, devices[d].index)) {
                selected_indices[p] = devices[d].index;
                break;
            }
    }
    /* Preserve every surviving auto assignment before filling empty ports. */
    if (current_instances) for (p = 0; p < ports; ++p) {
        if (phantom_controller_choice_kind(choices ? choices[p] : 0) != PHANTOM_CONTROLLER_AUTO ||
            current_instances[p] < 0) continue;
        for (d = 0; d < count; ++d)
            if (devices[d].supported && devices[d].index >= 0 &&
                devices[d].instance == current_instances[p] &&
                !phantom_controller_claimed(selected_indices, ports, devices[d].index)) {
                selected_indices[p] = devices[d].index;
                break;
            }
    }
    for (p = 0; p < ports; ++p) {
        if (selected_indices[p] >= 0 ||
            phantom_controller_choice_kind(choices ? choices[p] : 0) != PHANTOM_CONTROLLER_AUTO) continue;
        for (d = 0; d < count; ++d)
            if (devices[d].supported && devices[d].index >= 0 &&
                !phantom_controller_claimed(selected_indices, ports, devices[d].index)) {
                selected_indices[p] = devices[d].index;
                break;
            }
    }
}

static inline int phantom_controller_keyboard_allowed(const char *const *choices, int ports, int port) {
    int p, kind;
    if (port < 0 || port >= ports) return 0;
    kind = phantom_controller_choice_kind(choices ? choices[port] : 0);
    if (kind != PHANTOM_CONTROLLER_KEYBOARD && !(port == 0 && kind == PHANTOM_CONTROLLER_AUTO)) return 0;
    for (p = 0; p < ports; ++p)
        if (p != port && phantom_controller_choice_kind(choices ? choices[p] : 0) == PHANTOM_CONTROLLER_KEYBOARD &&
            (kind == PHANTOM_CONTROLLER_AUTO || p < port)) return 0;
    return 1;
}
#endif
