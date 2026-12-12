/* Synthetic TA packets: exercise the production texture decoder and GL shader.
 * No game data, BIOS or controller is used. */
#define SDL_MAIN_HANDLED
#include <SDL.h>
#include <GL/glew.h>
#include <math.h>
#include <stdio.h>
#include <string.h>
#include "hal/pvr2.h"
#include "hal/pvr2_texture.h"
#include "hal/dc_hardware.h"

static unsigned char vram[8*1024*1024];
uint8_t *sh4_get_vram_ptr(void) { return vram; }
DCHardware *sh4_get_hardware(void) { return NULL; }
uint32_t dc_hw_read32(DCHardware *h, uint32_t a) { (void)h; return a==0x005f8098u ? 1u : 0u; }
void dc_hw_raise_istnrm(int bit) { (void)bit; }
void dc_ralentis_debut(int n) { (void)n; }
void dc_ralentis_fin(int n) { (void)n; }
const char *dc_cheats_menu_text(void) { return NULL; }
const char *dc_cinematic_message(void) { return NULL; }
const char *dc_disques_message(void) { return NULL; }
static uint32_t fword(float f) { uint32_t u; memcpy(&u,&f,4); return u; }
static const uint32_t *varying_offsets;

static int draw_case(const char *name, uint16_t pixel, uint32_t offset, int format,
                     int shading, int ignore_alpha, int uv16, int floating, int expected) {
    pvr2_ta_reset();
    for (int i=0;i<64;i++) { vram[2*i]=(unsigned char)pixel; vram[2*i+1]=(unsigned char)(pixel>>8); }
    uint32_t header[16]={0x8000000eu | (uv16?1u:0u) | (uint32_t)floating<<4, 7u<<29,
        (uint32_t)shading<<6 | 1u<<20 | (uint32_t)ignore_alpha<<19, (uint32_t)format<<27};
    if (floating==2) {
        header[8]=fword(1);
        header[12]=fword((offset>>24)/255.0f); header[13]=fword(((offset>>16)&255)/255.0f);
        header[14]=fword(((offset>>8)&255)/255.0f); header[15]=fword((offset&255)/255.0f);
    }
    pvr2_ta_write(header);
    if(floating==2) pvr2_ta_write(header+8);
    const float xy[3][2]={{0,0},{640,0},{0,480}};
    for(int i=0;i<3;i++) {
        uint32_t v[16]={0xe0000000u | (i==2?1u<<28:0u),fword(xy[i][0]),fword(xy[i][1]),fword(1)};
        v[4]=uv16?0:fword(0.25f); v[5]=fword(0.25f); v[6]=0xff000000u;
        v[7]=varying_offsets?varying_offsets[i]:offset;
        if(floating==1) {
            v[8]=fword(1); v[9]=v[10]=v[11]=fword(0);
            v[12]=fword((offset>>24)/255.0f); v[13]=fword(((offset>>16)&255)/255.0f);
            v[14]=fword(((offset>>8)&255)/255.0f); v[15]=fword((offset&255)/255.0f);
        }
        if(floating==2) { v[6]=fword(1); v[7]=fword(1); }
        pvr2_ta_write(v); if(floating==1) pvr2_ta_write(v+8);
    }
    pvr2_render_frame();
    unsigned char rgb[3]={0}; glReadPixels(100,380,1,1,GL_RGB,GL_UNSIGNED_BYTE,rgb);
    int ok=abs((int)rgb[0]-expected)<=3 && abs((int)rgb[1]-expected)<=3 && abs((int)rgb[2]-expected)<=3;
    printf("CASE %s rgb=%u,%u,%u expected=%d %s\n",name,rgb[0],rgb[1],rgb[2],expected,ok?"PASS":"FAIL");
    return !ok;
}
/* Ordinary offset RGB is added after texture shading, without changing
 * alpha. Distinct vertex values also distinguish Gouraud from flat color. */
static int ordinary_offset_case(const char *name, int gouraud, int shading,
                                int offset_enabled, int translucent,
                                const uint32_t base[3], const uint32_t offset[3],
                                int expected) {
    pvr2_ta_reset();
    for (int i=0;i<64;i++) { vram[2*i]=0x44; vram[2*i+1]=0x84; }
    uint32_t h[8]={0x80000008u | (gouraud?2u:0u) | (offset_enabled?4u:0u)
                    | (translucent?2u<<24:0u), 7u<<29,
        (uint32_t)shading<<6 | 1u<<20 | 4u<<29 | 5u<<26, 2u<<27};
    pvr2_ta_write(h);
    const float xy[3][2]={{0,0},{640,0},{0,480}};
    for (int i=0;i<3;i++) {
        uint32_t v[8]={0xe0000000u | (i==2?1u<<28:0u),
            fword(xy[i][0]),fword(xy[i][1]),fword(1),
            fword(0.25f),fword(0.25f),base[i],offset[i]};
        pvr2_ta_write(v);
    }
    glClearColor(0,0,0,1); /* Translucent alpha is measured against black. */
    pvr2_render_frame();
    unsigned char rgb[3]={0}; glReadPixels(100,380,1,1,GL_RGB,GL_UNSIGNED_BYTE,rgb);
    int ok=abs((int)rgb[0]-expected)<=3 && abs((int)rgb[1]-expected)<=3 && abs((int)rgb[2]-expected)<=3;
    printf("CASE %s rgb=%u,%u,%u expected=%d %s\n",name,rgb[0],rgb[1],rgb[2],expected,ok?"PASS":"FAIL");
    return !ok;
}
static int sprite_case(void) {
    pvr2_ta_reset(); memset(vram,0,128);
    uint32_t h[8]={0xa000000cu,7u<<29,2u<<6|1u<<20,4u<<27,0xff000000,0x33667f00};
    pvr2_ta_write(h);
    uint32_t v[16]={0xf0000000u,fword(0),fword(0),fword(1),
        fword(640),fword(0),fword(1),fword(640),fword(480),fword(1),fword(0),fword(480)};
    pvr2_ta_write(v); pvr2_ta_write(v+8); pvr2_render_frame();
    unsigned char rgb[3]={0}; glReadPixels(100,380,1,1,GL_RGB,GL_UNSIGNED_BYTE,rgb);
    int ok=abs((int)rgb[0]-178)<=3 && abs((int)rgb[1]-178)<=3 && abs((int)rgb[2]-178)<=3;
    printf("CASE bump-sprite rgb=%u,%u,%u expected=178 %s\n",rgb[0],rgb[1],rgb[2],ok?"PASS":"FAIL");
    return !ok;
}
int main(void) {
    SDL_SetMainReady();
    if(SDL_Init(SDL_INIT_VIDEO)!=0) { fprintf(stderr,"SDL: %s\n",SDL_GetError()); return 2; }
    SDL_GL_SetAttribute(SDL_GL_CONTEXT_MAJOR_VERSION,3); SDL_GL_SetAttribute(SDL_GL_CONTEXT_MINOR_VERSION,3);
    SDL_GL_SetAttribute(SDL_GL_CONTEXT_PROFILE_MASK,SDL_GL_CONTEXT_PROFILE_CORE);
    SDL_Window *w=SDL_CreateWindow("PVR2 bump regression",0,0,640,480,SDL_WINDOW_OPENGL|SDL_WINDOW_HIDDEN);
    if(!w) { fprintf(stderr,"window: %s\n",SDL_GetError()); return 2; }
    SDL_GLContext ctx=SDL_GL_CreateContext(w);
    if(!ctx || pvr2_render_init(640,480)!=0) return 2;
    pvr2_ta_init(); int failed=0;
    /* K1=.2 K2=.4 K3=.498 Q=0: S=0 => .698; S=pi/2 => .6. */
    failed+=draw_case("bump-S0",0x0000,0x33667f00,4,2,0,0,0,178);
    failed+=draw_case("bump-S90",0xff00,0x33667f00,4,2,0,0,0,153);
    failed+=draw_case("bump-R180",0x0080,0x33667f00,4,2,0,0,0,0);
    failed+=draw_case("bump-Q180",0x0080,0x33667f80,4,2,0,0,0,178);
    failed+=draw_case("bump-ignore-alpha",0x0000,0x33667f00,4,2,1,0,0,178);
    failed+=draw_case("bump-clamp",0x0000,0xffffffff,4,2,0,0,0,255);
    failed+=draw_case("bump-uv16",0x0000,0x33667f00,4,2,0,1,0,178);
    failed+=draw_case("bump-float",0x0000,0x33667f00,4,2,0,0,1,178);
    failed+=draw_case("bump-float-uv16",0x0000,0x33667f00,4,2,0,1,1,178);
    const uint32_t distinct[3]={0x00000000,0x00000000,0x33000000};
    varying_offsets=distinct;
    failed+=draw_case("bump-last-vertex",0x0000,0,4,2,0,0,0,51);
    varying_offsets=NULL;
    failed+=sprite_case();
    failed+=draw_case("argb4444-alpha",0x8fff,0,2,2,0,0,0,136);
    failed+=draw_case("argb4444-ignore-alpha",0x8fff,0,2,2,1,0,0,255);
    failed+=draw_case("rgb565-white",0xffff,0,1,0,0,0,0,255);
    const uint32_t gray[3]={0x80808080u,0x80808080u,0x80808080u};
    const uint32_t specular[3]={0xff333333u,0xff333333u,0xff333333u};
    const uint32_t black[3]={0xff000000u,0xff000000u,0xff000000u};
    const uint32_t zero[3]={0,0,0}, gradient[3]={0,0,0xffffffffu};
    const uint32_t base_gradient[3]={0xff000000u,0xff000000u,0xff808080u};
    const uint32_t saturated[3]={0xffffffffu,0xffffffffu,0xffffffffu};
    failed+=ordinary_offset_case("offset-replace",1,0,1,0,gray,specular,119);
    failed+=ordinary_offset_case("offset-modulate",1,1,1,0,gray,specular,85);
    failed+=ordinary_offset_case("offset-decal",1,2,1,0,gray,specular,147);
    failed+=ordinary_offset_case("offset-modulate-alpha",1,3,1,0,gray,specular,85);
    failed+=ordinary_offset_case("offset-preserve-alpha",1,3,1,1,gray,specular,23);
    failed+=ordinary_offset_case("offset-disabled",1,0,0,0,gray,specular,68);
    failed+=ordinary_offset_case("offset-gouraud",1,3,1,0,black,gradient,53);
    failed+=ordinary_offset_case("offset-flat",0,3,1,0,black,gradient,255);
    failed+=ordinary_offset_case("base-gouraud",1,1,1,0,base_gradient,zero,7);
    failed+=ordinary_offset_case("base-flat",0,1,1,0,base_gradient,zero,34);
    failed+=ordinary_offset_case("offset-saturates",1,1,1,0,gray,saturated,255);
    pvr2_ta_destroy(); pvr2_render_destroy(); SDL_GL_DeleteContext(ctx); SDL_DestroyWindow(w); SDL_Quit();
    return failed?1:0;
}
