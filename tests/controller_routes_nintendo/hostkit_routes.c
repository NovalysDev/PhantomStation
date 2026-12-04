#define SDL_MAIN_HANDLED
#include "hostkit/hostkit_internal.h"
#include "virtual_routes.h"
static int limit = 5;
static int players(void) { return limit; }
static const RrhkAction actions[] = {
    {"A", L"A", 1, RRHK_FACE, 0, {SDL_SCANCODE_W,SDL_SCANCODE_KP_8,SDL_SCANCODE_Q}, {SDL_CONTROLLER_BUTTON_A,SDL_CONTROLLER_BUTTON_A,SDL_CONTROLLER_BUTTON_A}},
    {"Up", L"Up", 2, RRHK_DIR, 0, {SDL_SCANCODE_UP}, {SDL_CONTROLLER_BUTTON_DPAD_UP}},
    {"Down", L"Down", 4, RRHK_DIR, 0, {SDL_SCANCODE_DOWN}, {SDL_CONTROLLER_BUTTON_DPAD_DOWN}},
    {"Left", L"Left", 8, RRHK_DIR, 0, {SDL_SCANCODE_LEFT}, {SDL_CONTROLLER_BUTTON_DPAD_LEFT}},
    {"Right", L"Right", 16, RRHK_DIR, 0, {SDL_SCANCODE_RIGHT}, {SDL_CONTROLLER_BUTTON_DPAD_RIGHT}}
};
int main(void) {
    virtual_init();
    RrhkMachine machine = {0};
    machine.ini_section=L"SNES"; machine.console_name="Synthetic input";
    machine.actions=actions; machine.action_count=5; machine.table_players=5; machine.players=players;
    machine.up=1;machine.down=2;machine.left=3;machine.right=4;
    rrhk_bind(&machine);
    SDL_Joystick *a=virtual_pad(), *b=virtual_pad(), *c=virtual_pad();
    SDL_JoystickID aid=SDL_JoystickInstanceID(a),bid=SDL_JoystickInstanceID(b);
    char ca[96],cb[96],cc[96]; guid_choice(a,ca,sizeof ca);guid_choice(b,cb,sizeof cb);guid_choice(c,cc,sizeof cc);
    route(0,cb);route(1,ca);rrhk_open_pads();
    CHECK(controller_id(rrhk.pads[0])==bid && controller_id(rrhk.pads[1])==aid);
    SDL_JoystickSetVirtualButton(b,SDL_CONTROLLER_BUTTON_A,1);SDL_JoystickUpdate();
    CHECK(rrhk_pad_word(0,0)==1 && rrhk_pad_word(1,0)==0);
    SDL_JoystickSetVirtualButton(b,SDL_CONTROLLER_BUTTON_A,0);SDL_JoystickUpdate();
    route(0,"auto");rrhk_open_pads();
    CHECK(controller_id(rrhk.pads[1])==aid && controller_id(rrhk.pads[0])!=aid);
    route(0,ca);route(1,ca);rrhk_open_pads();
    CHECK(controller_id(rrhk.pads[0])==aid && !rrhk.pads[1]);
    route(0,"invalid");route(1,"guid:00000000000000000000000000000000:99");rrhk_open_pads();
    Uint8 *keys=(Uint8*)SDL_GetKeyboardState(NULL);keys[SDL_SCANCODE_W]=1;
    CHECK(!rrhk_pad_connected(0) && !rrhk_pad_connected(1));
    CHECK(!rrhk_pad_word(0,0) && !rrhk_pad_word(1,0));keys[SDL_SCANCODE_W]=0;
    route(0,"path:temporarily-disconnected");route(1,"none");rrhk_open_pads();
    CHECK(!rrhk.pads[0] && !rrhk_pad_connected(0));
    route(0,"none");route(1,"keyboard");rrhk_open_pads();keys[SDL_SCANCODE_KP_8]=1;
    CHECK(!rrhk.pads[0] && !rrhk.pads[1] && !rrhk_pad_word(0,0) && rrhk_pad_word(1,0)==1);
    CHECK(!rrhk_pad_connected(0) && rrhk_pad_connected(1));keys[SDL_SCANCODE_KP_8]=0;
    route(1,"none");route(2,"keyboard");rrhk_open_pads();keys[SDL_SCANCODE_Q]=1;
    CHECK(rrhk_pad_connected(2) && rrhk_pad_word(2,0)==1);keys[SDL_SCANCODE_Q]=0;
    route(0,"auto");rrhk_open_pads();keys[SDL_SCANCODE_W]=1;
    CHECK(!rrhk_pad_word(0,0));keys[SDL_SCANCODE_W]=0;
    clear_routes();route(0,cc);route(1,"auto");rrhk_open_pads();
    SDL_JoystickID stable=controller_id(rrhk.pads[1]);CHECK(stable>=0);
    int ci=device_index(c);SDL_JoystickClose(c);CHECK(SDL_JoystickDetachVirtual(ci)==0);rrhk_open_pads();
    CHECK(!rrhk.pads[0] && controller_id(rrhk.pads[1])==stable && !rrhk_pad_connected(0));
    c=virtual_pad();rrhk_open_pads();CHECK(rrhk.pads[0] && controller_id(rrhk.pads[1])==stable);
    clear_routes();route(1,ca);limit=1;rrhk_open_pads();CHECK(!rrhk.pads[0] && !rrhk.pads[1]);
    rrhk_close_pads();standalone_routes();limit=2;rrhk_open_pads();
    CHECK(rrhk.pads[0] && rrhk.pads[1] && controller_id(rrhk.pads[0])!=controller_id(rrhk.pads[1]));
    keys[SDL_SCANCODE_KP_8]=1;CHECK(rrhk_pad_word(1,0)==1);keys[SDL_SCANCODE_KP_8]=0;
    rrhk_close_pads();release_virtual(c);release_virtual(b);release_virtual(a);SDL_Quit();
    printf("PASS hostkit actual routes: %u checks\n",route_checks);return 0;
}
