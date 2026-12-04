#include PHANTOM_GOLDENEYE_ROUTES_SOURCE
#include "../controller_routes_nintendo/virtual_routes.h"
int main(void) {
    virtual_init();SDL_setenv("GE_MPVIRT","0",1);SDL_setenv("PHANTOM_MAX_PLAYERS","4",1);
    SDL_Joystick *a=virtual_pad(),*b=virtual_pad(),*c=virtual_pad();
    SDL_JoystickID aid=SDL_JoystickInstanceID(a),bid=SDL_JoystickInstanceID(b);
    char ca[96],cb[96],cc[96];guid_choice(a,ca,sizeof ca);guid_choice(b,cb,sizeof cb);guid_choice(c,cc,sizeof cc);
    route(0,cb);route(1,ca);inputOpenPads();
    CHECK(controller_id(slotPad(0))==bid && controller_id(slotPad(1))==aid && connectedMask==3);
    CHECK(padSeatForSlot(1)==1 && !inputMpKbmP1());
    route(0,"auto");inputOpenPads();CHECK(controller_id(slotPad(1))==aid && controller_id(slotPad(0))!=aid);
    route(0,ca);route(1,ca);inputOpenPads();CHECK(controller_id(slotPad(0))==aid && !slotPad(1));
    route(0,"path:temporarily-disconnected");route(1,"none");inputOpenPads();
    signed char x=99,y=99;int before=compute_calls;
    CHECK(!connectedMask && !inputComputePad(0,&x,&y) && x==0 && y==0 && compute_calls==before);
    route(0,"none");route(1,"keyboard");inputOpenPads();
    CHECK(connectedMask==2 && !phantomControllerKeyboard(0) && phantomControllerKeyboard(1));
    const char *published=phantomRoutes[1];phantomRoutes[1]="none";
    CHECK(phantomControllerKeyboard(1));phantomRoutes[1]=published; /* reader uses the published atomic mask */
    CHECK(!slotPad(0) && !slotPad(1));
    CHECK(inputComputePad(1,&x,&y)==0x1234 && compute_calls==before+1);
    player_num=0;float tx=0,ty=0;CHECK(!portMouseAimPdGetTurn(&tx,&ty));
    player_num=1;s_aimSt[1].crossX=25;s_aimSt[1].crossY=50;
    CHECK(portMouseAimPdGetTurn(&tx,&ty) && tx==0.25f && ty==0.5f);
    route(0,"auto");inputOpenPads();CHECK(!phantomControllerKeyboard(0) && phantomControllerKeyboard(1));
    clear_routes();route(0,cc);route(1,"auto");inputOpenPads();SDL_JoystickID stable=controller_id(slotPad(1));
    int ci=device_index(c);SDL_JoystickClose(c);CHECK(SDL_JoystickDetachVirtual(ci)==0);inputOpenPads();
    CHECK(!slotPad(0) && controller_id(slotPad(1))==stable && connectedMask==2);
    c=virtual_pad();inputOpenPads();CHECK(slotPad(0) && controller_id(slotPad(1))==stable);
    SDL_setenv("PHANTOM_MAX_PLAYERS","1",1);clear_routes();route(1,ca);inputOpenPads();
    CHECK(!slotPad(0) && !slotPad(1) && !connectedMask);
    inputDestroy();standalone_routes();SDL_setenv("PHANTOM_MAX_PLAYERS","4",1);in_match=1;
    inputOpenPads();CHECK(!phantomRoutesActive && nRealPads>=3 && connectedMask);
    inputDestroy();release_virtual(c);release_virtual(b);release_virtual(a);SDL_Quit();
    printf("PASS GoldenEye installed route functions: %u checks\n",route_checks);return 0;
}
