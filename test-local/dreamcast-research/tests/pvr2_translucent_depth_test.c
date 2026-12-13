/* Pixel regression for opaque triangles submitted in an autosorted list.
 * Synthetic TA packets only: no game, BIOS, disc or capture data. */
#define SDL_MAIN_HANDLED
#include <SDL.h>
#include <GL/glew.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "hal/pvr2.h"
#include "hal/dc_hardware.h"

static uint8_t vram[8*1024*1024];
static uint32_t feed;
uint8_t *sh4_get_vram_ptr(void) { return vram; }
DCHardware *sh4_get_hardware(void) { return NULL; }
uint32_t dc_hw_read32(DCHardware *h,uint32_t a) { (void)h;return a==0x005f8098u?feed:0; }
void dc_hw_raise_istnrm(int bit) { (void)bit; }
void dc_ralentis_debut(int n) { (void)n; }
void dc_ralentis_fin(int n) { (void)n; }
const char *dc_cheats_menu_text(void) { return NULL; }
const char *dc_cinematic_message(void) { return NULL; }
const char *dc_disques_message(void) { return NULL; }
static uint32_t word(float x) { uint32_t u;memcpy(&u,&x,4);return u; }
static void triangle(float z,uint32_t color,int mixed_alpha) {
    const float xy[3][2]={{0,0},{640,0},{0,480}};
    for(int i=0;i<3;i++) {
        uint32_t v[8]={0xe0000000u|(i==2?1u<<28:0),word(xy[i][0]),word(xy[i][1]),word(z),0,0,color,0};
        if(mixed_alpha && i==1) v[6]=(color&0xffffffu)|0x80000000u;
        pvr2_ta_write(v);
    }
}
static int pixel_case(const char *name,int format,int alpha,int src,int dst,
                      int presorted,int shadow,int mixed,int er,int eg,int eb) {
    pvr2_ta_reset();feed=(uint32_t)presorted;
    uint16_t texel=format==1?0xffff:0x8fff;
    for(int i=0;i<64;i++){vram[2*i]=(uint8_t)texel;vram[2*i+1]=(uint8_t)(texel>>8);}
    /* Pre-sorted lists obey each polygon's own Z write bit (13/12/2026), so the
     * presorted witness disables it: submission order alone must decide. */
    uint32_t h[8]={0x8200000au|(shadow?0x80u:0),6u<<29|(presorted?1u<<26:0),
                   (uint32_t)src<<29|(uint32_t)dst<<26|1u<<20|3u<<6,(uint32_t)format<<27};
    pvr2_ta_write(h);
    /* Same material, two separate overlapping strips, deliberately near first.
     * Material-level sorting preserves this order and incorrectly hides red. */
    triangle(2.0f,(uint32_t)alpha<<24|0xff0000u,mixed);
    triangle(1.0f,(uint32_t)alpha<<24|0x0000ffu,0);
    glClearColor(0,0,0,1);pvr2_render_frame();
    uint8_t rgb[3]={0};glReadPixels(100,380,1,1,GL_RGB,GL_UNSIGNED_BYTE,rgb);
    int ok=abs((int)rgb[0]-er)<=3&&abs((int)rgb[1]-eg)<=3&&abs((int)rgb[2]-eb)<=3;
    printf("CASE %s rgb=%u,%u,%u expected=%d,%d,%d %s\n",name,rgb[0],rgb[1],rgb[2],er,eg,eb,ok?"PASS":"FAIL");
    return !ok;
}
int main(void) {
    SDL_SetMainReady();if(SDL_Init(SDL_INIT_VIDEO))return 2;
    SDL_GL_SetAttribute(SDL_GL_CONTEXT_MAJOR_VERSION,3);SDL_GL_SetAttribute(SDL_GL_CONTEXT_MINOR_VERSION,3);
    SDL_GL_SetAttribute(SDL_GL_CONTEXT_PROFILE_MASK,SDL_GL_CONTEXT_PROFILE_CORE);
    SDL_Window *w=SDL_CreateWindow("PVR2 translucent depth regression",0,0,640,480,SDL_WINDOW_OPENGL|SDL_WINDOW_HIDDEN);
    if(!w)return 2;SDL_GLContext ctx=SDL_GL_CreateContext(w);
    if(!ctx||pvr2_render_init(640,480))return 2;
    pvr2_ta_init();int failed=0;
    failed+=pixel_case("autosort-opaque-overlap",1,255,4,5,0,0,0,255,0,0);
    failed+=pixel_case("vertex-alpha-unchanged",1,128,4,5,0,0,0,64,0,128);
    failed+=pixel_case("texture-alpha-unchanged",2,255,4,5,0,0,0,64,0,136);
    failed+=pixel_case("additive-unchanged",1,255,1,1,0,0,0,255,0,255);
    failed+=pixel_case("presorted-unchanged",1,255,4,5,1,0,0,0,0,255);
    /* Le bit d'ombre ne change pas l'ordre : un point opaque cache ce qui est derrière (13/12/2026). */
    failed+=pixel_case("shadow-opaque-overlap",1,255,4,5,0,1,0,255,0,0);
    failed+=pixel_case("mixed-vertex-alpha-unchanged",1,255,4,5,0,0,1,0,0,255);
    GLboolean mask[4];glColorMask(GL_TRUE,GL_FALSE,GL_TRUE,GL_FALSE);
    failed+=pixel_case("color-mask-restored",1,255,4,5,0,0,0,255,0,0);
    glGetBooleanv(GL_COLOR_WRITEMASK,mask);
    if(!mask[0]||mask[1]||!mask[2]||mask[3]){puts("CASE color-mask-state FAIL");failed++;}
    else puts("CASE color-mask-state PASS");
    glColorMask(GL_TRUE,GL_TRUE,GL_TRUE,GL_TRUE);
    pvr2_ta_destroy();pvr2_render_destroy();SDL_GL_DeleteContext(ctx);SDL_DestroyWindow(w);SDL_Quit();
    return failed?1:0;
}
