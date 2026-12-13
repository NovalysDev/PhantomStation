/* Découpe par carreaux (User Tile Clip) à travers le vrai TA et le vrai rendu.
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
static int echelle;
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
/* Un paquet de zone : bords compris, en carreaux de 32 points. */
static void zone(uint32_t x0,uint32_t y0,uint32_t x1,uint32_t y1) {
    uint32_t p[8]={1u<<29,0,0,0,x0,y0,x1,y1};pvr2_ta_write(p);
}
static uint32_t en_plus;                         /* bits ajoutés au mot TSP : un autre objet */
static int texture;                              /* RGB565 blanche : surface opaque dans la liste transparente */
/* Tout l'écran, d'une couleur. groupe : bit 23 ; mode : bits 17-16. */
static void ecran(int liste,uint32_t couleur,float z,int groupe,uint32_t mode,int en_tete) {
    uint32_t h[8]={0x80000000u|(uint32_t)liste<<24|(groupe?1u<<23:0)|mode<<16|(liste==2?2u:0)|(texture?8u:0),6u<<29,
                   (liste==2?4u<<29|5u<<26|1u<<20:0)|(texture?3u<<6:0)|en_plus,texture?1u<<27:0};
    if(en_tete)pvr2_ta_write(h);
    const float xy[4][2]={{0,0},{640,0},{0,480},{640,480}};
    for(int i=0;i<4;i++) {
        uint32_t v[8]={0xe0000000u|(i==3?1u<<28:0),word(xy[i][0]),word(xy[i][1]),word(z),0,0,couleur,0};
        pvr2_ta_write(v);
    }
}
static void fin(void) { uint32_t p[8]={0};pvr2_ta_write(p); }
static void debut(int trie) { pvr2_ta_reset();feed=!trie; }
/* Couleur au point (x,y) de l'écran du jeu. */
static int point(const char *nom,int x,int y,int r,int g,int b) {
    uint8_t p[3]={0};int e=echelle;
    glBindFramebuffer(GL_READ_FRAMEBUFFER,0);
    glReadPixels(x,479-y,1,1,GL_RGB,GL_UNSIGNED_BYTE,p);
    int ok=abs((int)p[0]-r)<=3&&abs((int)p[1]-g)<=3&&abs((int)p[2]-b)<=3;
    printf("CASE %s x%d (%d,%d) rgb=%u,%u,%u attendu=%d,%d,%d %s\n",nom,e,x,y,p[0],p[1],p[2],r,g,b,ok?"PASS":"FAIL");
    return !ok;
}
int main(int argc,char **argv) {
    echelle=argc>1?atoi(argv[1]):1;
    SDL_SetMainReady();if(SDL_Init(SDL_INIT_VIDEO))return 2;
    SDL_GL_SetAttribute(SDL_GL_CONTEXT_MAJOR_VERSION,3);SDL_GL_SetAttribute(SDL_GL_CONTEXT_MINOR_VERSION,3);
    SDL_GL_SetAttribute(SDL_GL_CONTEXT_PROFILE_MASK,SDL_GL_CONTEXT_PROFILE_CORE);
    SDL_Window *w=SDL_CreateWindow("PVR2 tile clip regression",0,0,640,480,SDL_WINDOW_OPENGL|SDL_WINDOW_HIDDEN);
    if(!w)return 2;SDL_GLContext ctx=SDL_GL_CreateContext(w);
    if(!ctx||pvr2_render_init(640,480))return 2;
    pvr2_ta_init();int f=0;
    const uint32_t rouge=0xffff0000u,vert=0xff00ff00u,bleu=0xff0000ffu;

    /* F355 : la route, puis le rétroviseur plein écran gardé dans x 416-607, y 32-95. */
    debut(1);ecran(0,rouge,1,1,0,1);zone(13,1,18,2);ecran(0,vert,2,1,2,1);fin();pvr2_render_frame();
    f+=point("dedans",500,60,0,255,0);
    f+=point("route",100,300,255,0,0);
    f+=point("bord-gauche",416,60,0,255,0);f+=point("avant-bord-gauche",415,60,255,0,0);
    f+=point("bord-droit",607,60,0,255,0);f+=point("apres-bord-droit",608,60,255,0,0);
    f+=point("bord-haut",500,32,0,255,0);f+=point("avant-bord-haut",500,31,255,0,0);
    f+=point("bord-bas",500,95,0,255,0);f+=point("apres-bord-bas",500,96,255,0,0);

    /* Mode 3 : tout sauf la zone. */
    debut(1);ecran(0,rouge,1,1,0,1);zone(13,1,18,2);ecran(0,vert,2,1,3,1);fin();pvr2_render_frame();
    f+=point("hors-zone",100,300,0,255,0);f+=point("trou",500,60,255,0,0);

    /* Zone donnée mais mode 0 : rien n'est découpé. */
    debut(1);zone(13,1,18,2);ecran(0,vert,2,1,0,1);fin();pvr2_render_frame();
    f+=point("sans-mode",100,300,0,255,0);

    /* Sans nouveau groupe, l'en-tête suivant garde le mode. */
    debut(1);zone(13,1,18,2);ecran(0,rouge,1,1,2,1);ecran(0,vert,2,0,0,1);fin();pvr2_render_frame();
    f+=point("mode-garde",500,60,0,255,0);f+=point("mode-garde-dehors",100,300,0,0,0);

    /* Deux zones de suite sous les mêmes réglages : chacune la sienne. */
    debut(1);zone(0,0,1,1);ecran(0,vert,2,1,2,1);zone(5,5,6,6);ecran(0,vert,2,1,2,1);fin();pvr2_render_frame();
    f+=point("zone-1",20,20,0,255,0);f+=point("zone-2",180,180,0,255,0);f+=point("entre-les-zones",100,100,0,0,0);

    /* Transparents triés : la zone suit son objet, et n'en touche pas d'autre. */
    debut(1);zone(5,5,6,6);ecran(2,vert,2,1,2,1);ecran(2,bleu,1,1,0,1);fin();pvr2_render_frame();
    f+=point("transparent-zone",180,180,0,255,0);f+=point("transparent-fond",20,20,0,0,255);

    /* Mode 1, réservé : rien n'est découpé. */
    debut(1);zone(13,1,18,2);ecran(0,vert,2,1,1,1);fin();pvr2_render_frame();
    f+=point("mode-reserve",100,300,0,255,0);f+=point("mode-reserve-dedans",500,60,0,255,0);

    /* Mêmes réglages, autre zone : deux objets, chacun à sa profondeur. */
    debut(1);zone(5,5,6,6);ecran(2,vert,3,1,2,1);zone(5,5,8,8);ecran(2,rouge,1,1,2,1);
    en_plus=1u<<13;ecran(2,bleu,2,1,0,1);en_plus=0;fin();pvr2_render_frame();
    f+=point("objet-proche",180,180,0,255,0);f+=point("objet-lointain",270,270,0,0,255);

    /* Surfaces opaques de la liste transparente : leur profondeur aussi est découpée. */
    debut(1);ecran(0,rouge,0.5f,1,0,1);fin();
    memset(vram,0xff,128);texture=1;
    zone(5,5,6,6);ecran(2,vert,2,1,2,1);ecran(2,bleu,1,1,0,1);fin();pvr2_render_frame();
    f+=point("opaque-zone",180,180,0,255,0);f+=point("opaque-fond",20,20,0,0,255);texture=0;

    /* L'image suivante repart sans découpe. */
    debut(1);zone(5,5,6,6);ecran(0,vert,2,1,2,1);fin();pvr2_render_frame();
    debut(1);ecran(0,rouge,1,0,0,1);fin();pvr2_render_frame();
    f+=point("image-suivante",20,20,255,0,0);

    pvr2_ta_destroy();pvr2_render_destroy();SDL_GL_DeleteContext(ctx);SDL_DestroyWindow(w);SDL_Quit();
    return f?1:0;
}
