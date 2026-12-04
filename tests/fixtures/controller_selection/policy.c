#include "phantom_controller_selection.h"
#include <assert.h>
#include <stdio.h>

int main(void) {
    PhantomControllerDevice devices[] = {
        {4, "usb:one", "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa", 0, 40, 1},
        {8, "usb:two", "aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa", 1, 80, 1},
        {9, 0, "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb", 0, 90, 0},
        {11, 0, "bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb", 1, 110, 1}
    };
    int current[] = {-1, -1, -1, -1}, out[4];
    const char *choices[] = {"auto", "path:usb:one", "none", "keyboard"};
    phantom_controller_resolve(choices, 4, devices, 4, current, out);
    assert(out[0] == 8 && out[1] == 4 && out[2] == -1 && out[3] == -1);
    assert(!phantom_controller_keyboard_allowed(choices, 4, 0));
    assert(phantom_controller_keyboard_allowed(choices, 4, 3));
    choices[0] = "guid:AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA:1";
    choices[1] = "guid:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa:0";
    phantom_controller_resolve(choices, 4, devices, 4, current, out);
    assert(out[0] == 8 && out[1] == 4);
    choices[0] = "path:missing";
    choices[1] = "auto";
    phantom_controller_resolve(choices, 4, devices, 4, current, out);
    assert(out[0] == -1 && out[1] == 4);
    choices[0] = choices[1] = "path:usb:two";
    phantom_controller_resolve(choices, 4, devices, 4, current, out);
    assert(out[0] == 8 && out[1] == -1);
    choices[0] = choices[1] = "auto";
    current[0] = -1; current[1] = 40;
    phantom_controller_resolve(choices, 4, devices, 4, current, out);
    assert(out[0] == 8 && out[1] == 4); /* early auto cannot steal later survivor */
    choices[0] = "guid:bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb:0";
    choices[1] = "guid:bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb:1";
    phantom_controller_resolve(choices, 4, devices, 4, current, out);
    assert(out[0] == -1 && out[1] == 11); /* count unsupported devices too */
    choices[0] = "keyboard"; choices[1] = "keyboard";
    assert(phantom_controller_keyboard_allowed(choices, 4, 0));
    assert(!phantom_controller_keyboard_allowed(choices, 4, 1));
    for (int i = 0; i < 4; ++i) choices[i] = 0;
    phantom_controller_resolve(choices, 4, devices, 4, 0, out);
    assert(out[0] == 4 && out[1] == 8 && out[2] == 11 && out[3] == -1);
    assert(phantom_controller_keyboard_allowed(choices, 4, 0));
    assert(!phantom_controller_keyboard_allowed(choices, 4, 1));
    const char *invalid[] = {"guid:a:0", "guid:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa:-1",
        "guid:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa:2147483648", "path:", "wrong",
        "guid:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaag:0", "guid:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa:",
        "guid:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa:0junk"};
    for (unsigned i = 0; i < sizeof(invalid)/sizeof(*invalid); ++i) {
        choices[0] = invalid[i];
        phantom_controller_resolve(choices, 1, devices, 4, 0, out);
        assert(out[0] == -1 && phantom_controller_choice_kind(choices[0]) == PHANTOM_CONTROLLER_INVALID);
    }
    puts("controller selection policy: passed");
    return 0;
}
