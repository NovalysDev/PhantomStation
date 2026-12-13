/* La profondeur garde tous ses bits : deux valeurs voisines restent rangées.
 * Paquets TA inventés : aucun jeu, BIOS, disque ni capture. */
#define SDL_MAIN_HANDLED
#include <SDL.h>
#include <GL/glew.h>
#include <math.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include "hal/pvr2.h"
#include "hal/dc_hardware.h"

static uint8_t vram[8*1024*1024];
uint8_t *sh4_get_vram_ptr(void) { return vram; }
DCHardware *sh4_get_hardware(void) { return NULL; }
uint32_t dc_hw_read32(DCHardware *h,uint32_t a) { (void)h;(void)a;return 0; }
void dc_hw_raise_istnrm(int bit) { (void)bit; }
void dc_ralentis_debut(int n) { (void)n; }
void dc_ralentis_fin(int n) { (void)n; }
const char *dc_cheats_menu_text(void) { return NULL; }
const char *dc_cinematic_message(void) { return NULL; }
const char *dc_disques_message(void) { return NULL; }
static uint32_t word(float x) { uint32_t u;memcpy(&u,&x,4);return u; }
enum { PLUS_GRAND=4, TOUJOURS=7, PLUS_GRAND_OU_EGAL=6 };
static int fautes;
static void carre(uint32_t pcw,uint32_t tcw,int compare,float z,uint32_t couleur) {
    const float xy[4][2]={{0,480},{0,0},{640,480},{640,0}}, uv[4][2]={{0,1},{0,0},{1,1},{1,0}};
    uint32_t h[8]={0x80000000u|pcw,(uint32_t)compare<<29,1u<<29,tcw}; pvr2_ta_write(h);
    for(int i=0;i<4;i++) {
        uint32_t v[8]={0xe0000000u|(i==3?1u<<28:0),word(xy[i][0]),word(xy[i][1]),word(z),word(uv[i][0]),word(uv[i][1]),couleur,0};
        pvr2_ta_write(v);
    }
}
static uint32_t lu(int x) {
    uint8_t p[3]={0};glClearColor(0,0,0,1);pvr2_render_frame();glReadPixels(x,240,1,1,GL_RGB,GL_UNSIGNED_BYTE,p);
    return (uint32_t)p[0]<<16|(uint32_t)p[1]<<8|p[2];
}
static void attendu(const char *quoi,float z,uint32_t vu,uint32_t voulu) {
    printf("%s %s z=%.9g : %06X, attendu %06X\n",vu==voulu?"PASS":"FAIL",quoi,z,vu,voulu);fautes+=vu!=voulu;
}
static uint32_t deux(float fond,int compare,float devant) {
    pvr2_ta_reset();carre(0,0,TOUJOURS,fond,0xff0000ffu);carre(0,0,compare,devant,0xffff0000u);return lu(320);
}
int main(void) {
    SDL_SetMainReady();if(SDL_Init(SDL_INIT_VIDEO))return 2;
    SDL_GL_SetAttribute(SDL_GL_CONTEXT_MAJOR_VERSION,3);SDL_GL_SetAttribute(SDL_GL_CONTEXT_MINOR_VERSION,3);
    SDL_GL_SetAttribute(SDL_GL_CONTEXT_PROFILE_MASK,SDL_GL_CONTEXT_PROFILE_CORE);
    SDL_Window *w=SDL_CreateWindow("PVR2 profondeur",0,0,640,480,SDL_WINDOW_OPENGL|SDL_WINDOW_HIDDEN);
    if(!w)return 2;SDL_GLContext ctx=SDL_GL_CreateContext(w);
    if(!ctx||pvr2_render_init(640,480))return 2;
    pvr2_ta_init();
    const uint32_t rouge=0xff0000u,bleu=0x0000ffu;
    const float z[]={1e-12f,1e-9f,1e-6f,0.001f,0.5f,1.0f,100.0f,1e5f,1e7f,1e11f};
    for(int i=0;i<10;i++) {
        float plus=nextafterf(z[i],1e30f),moins=nextafterf(z[i],0.0f);
        attendu("voisin devant",z[i],deux(z[i],PLUS_GRAND,plus),rouge);
        attendu("voisin derriere",z[i],deux(z[i],PLUS_GRAND_OU_EGAL,moins),bleu);
        attendu("egal, plus grand",z[i],deux(z[i],PLUS_GRAND,z[i]),bleu);
        attendu("egal, plus grand ou egal",z[i],deux(z[i],PLUS_GRAND_OU_EGAL,z[i]),rouge);
    }
    /* Rien derrière : une profondeur nulle ou négative se voit quand même. */
    for(float zero=0;zero>=-1;zero-=1) { pvr2_ta_reset();carre(0,0,PLUS_GRAND,zero,0xffff0000u);attendu("seul",zero,lu(320),rouge); }
    /* La texture reste droite à toute profondeur : gauche verte, droite blanche (8 x 8, RGB565). */
    for(int i=0;i<64;i++){uint16_t t=(i%8)<4?0x07e0:0xffff;memcpy(vram+0x1000+2*i,&t,2);}
    for(int i=0;i<10;i++) {
        const uint32_t tcw=1u<<27|1u<<26|0x1000u>>3;
        pvr2_ta_reset();carre(8,tcw,PLUS_GRAND,z[i],0xffffffffu);attendu("texture a gauche",z[i],lu(120),0x00ff00u);
        pvr2_ta_reset();carre(8,tcw,PLUS_GRAND,z[i],0xffffffffu);attendu("texture a droite",z[i],lu(520),0xffffffu);
    }
    printf("%d fautes\n",fautes);SDL_GL_DeleteContext(ctx);SDL_DestroyWindow(w);SDL_Quit();return fautes!=0;
}
