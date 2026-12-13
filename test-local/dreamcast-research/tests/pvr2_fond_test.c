/* Plan de fond (ISP_BACKGND_T et _D) à travers le vrai TA et le vrai rendu.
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
#include "recompiler/sh4_cpu.h"

static uint8_t vram[8*1024*1024];
uint8_t *sh4_get_vram_ptr(void) { return vram; }
DCHardware *sh4_get_hardware(void) { return NULL; }
static uint32_t etiquette,profondeur,param,ombre,sortie,reduction;
uint32_t dc_hw_read32(DCHardware *h,uint32_t a) {
    (void)h;return a==0x005f8098u?1u:a==0x005f808cu?etiquette:a==0x005f8088u?profondeur:a==0x005f8020u?param:a==0x005f8074u?ombre:a==0x005f80e8u?sortie:a==0x005f80f4u?reduction:0;
}
void dc_hw_raise_istnrm(int bit) { (void)bit; }
void dc_ralentis_debut(int n) { (void)n; }
void dc_ralentis_fin(int n) { (void)n; }
const char *dc_cheats_menu_text(void) { return NULL; }
const char *dc_cinematic_message(void) { return NULL; }
const char *dc_disques_message(void) { return NULL; }
static uint32_t word(float x) { uint32_t u;memcpy(&u,&x,4);return u; }
static uint32_t plume;
static void ecrire(uint32_t w) { memcpy(vram+dc_vram32(plume),&w,4);plume+=4; }
enum { DEGRADE=1u<<23, TEXTURE=1u<<25, AJOUT=1u<<24, UV16=1u<<22 };
/* Comme Kamui : réglages puis trois sommets, à la page de PARAM_BASE (arrondie au méga-octet). */
static void fond(uint32_t isp,uint32_t tsp,uint32_t tcw,unsigned saut,unsigned rang,uint32_t drapeaux) {
    param=0x00312340u;plume=0x00300000u+0x1234u*4u;
    etiquette=0x1234u<<3|saut<<24|rang|drapeaux;profondeur=word(0.0001f);ombre=0x100u;
    ecrire(isp);ecrire(tsp);ecrire(tcw);
}
static void sommet(float x,float y) { ecrire(word(x));ecrire(word(y));ecrire(word(9.0f)); }
static void unis(uint32_t c) { sommet(0,480);ecrire(c);sommet(0,0);ecrire(c);sommet(640,480);ecrire(c); }
static void carre(float z,uint32_t couleur) {                      /* moitié gauche, liste opaque */
    uint32_t h[8]={0x80000000u,6u<<29,0,0};pvr2_ta_write(h);
    const float xy[4][2]={{0,0},{320,0},{0,480},{320,480}};
    for(int i=0;i<4;i++) {
        uint32_t v[8]={0xe0000000u|(i==3?1u<<28:0),word(xy[i][0]),word(xy[i][1]),word(z),0,0,couleur,0};pvr2_ta_write(v);
    }
    uint32_t p[8]={0};pvr2_ta_write(p);
}
static int dessiner=1;
static int vu(const char *nom,int x,int y,int r,int g,int b) {
    if(dessiner)pvr2_render_frame();
    uint8_t p[3]={0};glBindFramebuffer(GL_READ_FRAMEBUFFER,0);glReadPixels(x,479-y,1,1,GL_RGB,GL_UNSIGNED_BYTE,p);
    int ok=abs((int)p[0]-r)<=3&&abs((int)p[1]-g)<=3&&abs((int)p[2]-b)<=3;
    printf("CASE %s rgb=%u,%u,%u attendu=%d,%d,%d %s\n",nom,p[0],p[1],p[2],r,g,b,ok?"PASS":"FAIL");
    return !ok;
}
int main(void) {
    SDL_SetMainReady();if(SDL_Init(SDL_INIT_VIDEO))return 2;
    SDL_GL_SetAttribute(SDL_GL_CONTEXT_MAJOR_VERSION,3);SDL_GL_SetAttribute(SDL_GL_CONTEXT_MINOR_VERSION,3);
    SDL_GL_SetAttribute(SDL_GL_CONTEXT_PROFILE_MASK,SDL_GL_CONTEXT_PROFILE_CORE);
    SDL_Window *w=SDL_CreateWindow("PVR2 fond regression",0,0,640,480,SDL_WINDOW_OPENGL|SDL_WINDOW_HIDDEN);
    if(!w)return 2;SDL_GLContext ctx=SDL_GL_CreateContext(w);
    if(!ctx||pvr2_render_init(640,480))return 2;
    pvr2_ta_init();int f=0;
    f+=vu("sans-description-noir",320,240,0,0,0);                  /* registres à zéro */
    fond(0,0,0,1,0,0);unis(0xff204080u);
    f+=vu("uni",320,240,0x20,0x40,0x80);f+=vu("uni-coin",639,0,0x20,0x40,0x80);
    carre(0.5f,0xffff0000u);
    f+=vu("devant-le-fond",100,240,255,0,0);f+=vu("trou-du-decor",500,240,0x20,0x40,0x80);pvr2_ta_reset();
    /* Plus loin que le fond : caché par lui, comme sur la console. */
    fond(0,0,0,1,0,0);unis(0xff204080u);profondeur=word(0.2f);carre(0.1f,0xffff0000u);
    f+=vu("derriere-le-fond",100,240,0x20,0x40,0x80);pvr2_ta_reset();
    /* Dégradé : prolongé par le plan des trois sommets jusqu'aux quatre coins. */
    fond(DEGRADE,0,0,1,0,0);sommet(0,480);ecrire(0xff000000u);sommet(0,0);ecrire(0xff0000ffu);sommet(640,480);ecrire(0xffff0000u);
    f+=vu("degrade-milieu",320,240,127,0,127);f+=vu("degrade-quatrieme-coin",637,2,254,0,254);
    fond(DEGRADE,0,0,1,0,0);sommet(0,240);ecrire(0xff000000u);sommet(0,0);ecrire(0xff00ff00u);sommet(320,240);ecrire(0xff0000ffu);
    f+=vu("degrade-petit-triangle",160,120,0,127,127);f+=vu("degrade-borne",600,400,0,0,255);
    /* Sans dégradé, seule compte la couleur du dernier sommet. */
    fond(0,0,0,1,0,0);sommet(0,480);ecrire(0xffff0000u);sommet(0,0);ecrire(0xffff0000u);sommet(640,480);ecrire(0xff00ff00u);
    f+=vu("uni-dernier-sommet",10,10,0,255,0);
    /* L'étiquette peut désigner un triangle plus loin dans la bande. */
    fond(0,0,0,1,3,0);unis(0xffff0000u);unis(0xff00ffffu);
    f+=vu("rang-dans-la-bande",320,240,0,255,255);
    /* Deux volumes : deux réglages de plus en tête, une couleur de plus par sommet. */
    fond(0,0,0,1,0,1u<<27);ombre=0;ecrire(0x11111111u);ecrire(0x22222222u);
    sommet(0,480);ecrire(0xff00ff00u);ecrire(0xffff0000u);sommet(0,0);ecrire(0xff00ff00u);ecrire(0xffff0000u);
    sommet(640,480);ecrire(0xff00ff00u);ecrire(0xffff0000u);
    f+=vu("deux-volumes",320,240,0,255,0);
    /* Texture 8x8 en 565 : moitié gauche bleue, moitié droite blanche ; couleur ajoutée rouge. */
    for(int i=0;i<64;i++){uint16_t c=(i%8)<4?0x001f:0xffff;memcpy(vram+0x80000u+(unsigned)i*2u,&c,2);}
    uint32_t tcw=1u<<27|1u<<26|(0x80000u>>3);
    fond(TEXTURE,0,tcw,3,0,0);
    sommet(0,480);ecrire(word(0));ecrire(word(1));ecrire(0xffffffffu);
    sommet(0,0);ecrire(word(0));ecrire(word(0));ecrire(0xffffffffu);
    sommet(640,480);ecrire(word(1));ecrire(word(1));ecrire(0xffffffffu);
    f+=vu("texture-gauche",100,240,0,0,255);f+=vu("texture-droite",540,100,255,255,255);
    fond(TEXTURE|UV16|AJOUT,0,tcw,3,0,0);
    #define COURT(u,v) ((word(u)&0xffff0000u)|word(v)>>16)
    sommet(0,480);ecrire(COURT(0,1));ecrire(0xffffffffu);ecrire(0x00ff0000u);
    sommet(0,0);ecrire(COURT(0,0));ecrire(0xffffffffu);ecrire(0x00ff0000u);
    sommet(640,480);ecrire(COURT(1,1));ecrire(0xffffffffu);ecrire(0x00ff0000u);
    f+=vu("texture-courte-et-ajout",100,240,255,0,255);
    /* Illisible : trop peu de mots par sommet pour une texture, ou sommets aberrants. */
    fond(TEXTURE,0,tcw,1,0,0);unis(word(0.75f));f+=vu("mots-manquants-noir",320,240,0,0,0);
    fond(0,0,0,1,0,0);sommet(0,480);ecrire(~0u);ecrire(0x7fc00000u);ecrire(0);ecrire(0);ecrire(~0u);sommet(640,480);ecrire(~0u);
    f+=vu("sommet-aberrant-noir",320,240,0,0,0);
    /* Sortie vidéo : 320 points doublés, ou 1280 points réduits de moitié. */
    fond(DEGRADE,0,0,1,0,0);sommet(0,480);ecrire(0xff000000u);sommet(0,0);ecrire(0xff000000u);sommet(320,480);ecrire(0xff0000ffu);
    sortie=0x00160100u;f+=vu("doublee-fond",320,240,0,0,127);carre(0.5f,0xffff0000u);f+=vu("doublee",630,240,255,0,0);pvr2_ta_reset();
    reduction=0x10400u;carre(0.5f,0xffff0000u);f+=vu("doublee-et-reduite",310,240,255,0,0);f+=vu("doublee-et-reduite-bord",330,240,0,0,255);pvr2_ta_reset();
    sortie=0x00160000u;carre(0.5f,0xffff0000u);f+=vu("reduite",150,240,255,0,0);f+=vu("reduite-bord",170,240,0,0,255);f+=vu("reduite-droite",600,240,0,0,255);
    /* La même zone de carreaux de 32 points suit la largeur de l'image. */
    fond(0,0,0,1,0,0);unis(0xff0000ffu);
    for(int k=0;k<5;k++) {
        pvr2_ta_reset();sortie=k==1||k==4?0x100u:0;reduction=k==2?0x10400u:0x400u;
        if(k==3)etiquette=0;                                       /* sans fond, la zone reste la même d'une image à l'autre */
        uint32_t c[8]={0x20000000u,0,0,0,1,2,4,5};pvr2_ta_write(c);
        uint32_t h[8]={0x80000000u|1u<<23|2u<<16,6u<<29,0,0};pvr2_ta_write(h);
        for(int i=0;i<4;i++) {
            uint32_t v[8]={0xe0000000u|(i==3?1u<<28:0),word(i&1?1280.f:0),word(i&2?480.f:0),word(0.5f),0,0,0xff00ff00u,0};pvr2_ta_write(v);
        }
        static const int bord[5]={160,320,80,160,320};                     /* fin du carreau 4 : point 160 */
        f+=vu("zone-dedans",bord[k]-6,100,0,255,0);f+=vu("zone-a-droite",bord[k]+6,100,0,0,k<3?255:0);
        f+=vu("zone-haut",bord[k]-6,70,0,255,0);f+=vu("zone-au-dessus",bord[k]-6,58,0,0,k<3?255:0);
    }
    pvr2_render_destroy();SDL_GL_DeleteContext(ctx);SDL_DestroyWindow(w);SDL_Quit();
    return f;
}
