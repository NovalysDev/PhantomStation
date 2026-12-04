#include PHANTOM_N64_ROUTES_SOURCE
#include "virtual_routes.h"
int main(void) {
    virtual_init();
    Frontend f;f.m=(N64Machine*)calloc(1,sizeof(N64Machine));CHECK(f.m);
    n64_input_defaults(f.map,f.platform);
    SDL_Joystick *a=virtual_pad(),*b=virtual_pad(),*c=virtual_pad();
    SDL_JoystickID aid=SDL_JoystickInstanceID(a),bid=SDL_JoystickInstanceID(b);
    char ca[96],cb[96],cc[96];guid_choice(a,ca,sizeof ca);guid_choice(b,cb,sizeof cb);guid_choice(c,cc,sizeof cc);
    route(0,cb);route(1,ca);add_controller(f,device_index(a));
    CHECK(controller_id(pad_at(f,0))==bid && controller_id(pad_at(f,1))==aid && f.m->controllers==3);
    SDL_JoystickSetVirtualButton(b,SDL_CONTROLLER_BUTTON_A,1);SDL_JoystickUpdate();
    CHECK(gameplay_input(f,0).buttons==N64_BTN_A && !gameplay_input(f,1).buttons);
    SDL_JoystickSetVirtualButton(b,SDL_CONTROLLER_BUTTON_A,0);SDL_JoystickUpdate();
    route(0,"auto");sync_controller_routes(f);
    CHECK(controller_id(pad_at(f,1))==aid && controller_id(pad_at(f,0))!=aid);
    route(0,ca);route(1,ca);sync_controller_routes(f);
    CHECK(controller_id(pad_at(f,0))==aid && !pad_at(f,1));
    route(0,"invalid");route(1,"guid:00000000000000000000000000000000:99");sync_controller_routes(f);
    Uint8 *keys=(Uint8*)SDL_GetKeyboardState(NULL);keys[SDL_SCANCODE_X]=1;
    CHECK(!f.m->controllers && !gameplay_input(f,0).buttons && !gameplay_input(f,1).buttons);
    route(0,"path:temporarily-disconnected");route(1,"none");sync_controller_routes(f);
    CHECK(!f.m->controllers && !pad_at(f,0));
    route(0,"none");route(1,"keyboard");sync_controller_routes(f);
    CHECK(f.m->controllers==2 && !pad_at(f,0) && !pad_at(f,1));
    CHECK(!gameplay_input(f,0).buttons && gameplay_input(f,1).buttons==N64_BTN_A);
    route(0,"auto");sync_controller_routes(f);
    CHECK(!gameplay_input(f,0).buttons && gameplay_input(f,1).buttons==N64_BTN_A);keys[SDL_SCANCODE_X]=0;
    clear_routes();route(0,cc);route(1,"auto");sync_controller_routes(f);
    SDL_JoystickID stable=controller_id(pad_at(f,1));CHECK(stable>=0);
    SDL_JoystickID cid=SDL_JoystickInstanceID(c);int ci=device_index(c);SDL_JoystickClose(c);
    CHECK(SDL_JoystickDetachVirtual(ci)==0);remove_controller(f,cid);
    CHECK(!pad_at(f,0) && controller_id(pad_at(f,1))==stable && f.m->controllers==2);
    c=virtual_pad();add_controller(f,device_index(c));CHECK(pad_at(f,0) && controller_id(pad_at(f,1))==stable);
    clear_routes();route(1,ca);f.max_players=1;sync_controller_routes(f);
    CHECK(!pad_at(f,0) && !pad_at(f,1) && !f.m->controllers);
    standalone_routes();f.max_players=2;add_controller(f,device_index(a));add_controller(f,device_index(b));
    CHECK(controller_id(pad_at(f,0))==aid && controller_id(pad_at(f,1))==bid && f.m->controllers==3);
    keys[SDL_SCANCODE_X]=1;CHECK(gameplay_input(f,0).buttons==N64_BTN_A && !gameplay_input(f,1).buttons);keys[SDL_SCANCODE_X]=0;
    for(int p=0;p<4;p++)if(pad_at(f,p))SDL_GameControllerClose(pad_at(f,p));
    free(f.m);release_virtual(c);release_virtual(b);release_virtual(a);SDL_Quit();
    printf("PASS N64 actual routes: %u checks\n",route_checks);return 0;
}
