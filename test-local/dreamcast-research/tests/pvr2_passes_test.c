/* Passes multiples (TA_LIST_CONT, tableau des régions) à travers le vrai TA et le vrai rendu.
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
static uint32_t feed;
static int echelle;
uint8_t *sh4_get_vram_ptr(void) { return vram; }
DCHardware *sh4_get_hardware(void) { return NULL; }
#define BASE 0x200000u
static uint32_t fpu;
uint32_t dc_hw_read32(DCHardware *h,uint32_t a) {
    (void)h;return a==0x005f8098u?feed:a==0x005f807cu?fpu:a==0x005f802cu?BASE:0;
}
void dc_hw_raise_istnrm(int bit) { (void)bit; }
void dc_ralentis_debut(int n) { (void)n; }
void dc_ralentis_fin(int n) { (void)n; }
const char *dc_cheats_menu_text(void) { return NULL; }
const char *dc_cinematic_message(void) { return NULL; }
const char *dc_disques_message(void) { return NULL; }
static uint32_t word(float x) { uint32_t u;memcpy(&u,&x,4);return u; }
enum { TOUJOURS=7u<<29, PLUS_PRES=6u<<29, SANS_ECRIRE=1u<<26 };
/* Tout l'écran, d'une couleur, dans cette liste, avec ce mot ISP. */
static void ecran(int liste,uint32_t couleur,float z,uint32_t isp) {
    static uint32_t objet;                       /* un autre objet à chaque fois, pour le tri */
    uint32_t h[8]={0x80000000u|(uint32_t)liste<<24|(liste==2?2u:0),isp,
                   (liste==2?4u<<29|5u<<26|1u<<20:0)|(++objet&3u)<<13,0};
    pvr2_ta_write(h);
    const float xy[4][2]={{0,0},{640,0},{0,480},{640,480}};
    for(int i=0;i<4;i++) {
        uint32_t v[8]={0xe0000000u|(i==3?1u<<28:0),word(xy[i][0]),word(xy[i][1]),word(z),0,0,couleur,0};
        pvr2_ta_write(v);
    }
}
static void fin_liste(void) { uint32_t p[8]={0};pvr2_ta_write(p); }
/* Tableau des régions : un carreau vide d'une passe, puis deux carreaux de n passes. */
static void regions(int mots,int n,uint32_t a,uint32_t b) {
    fpu=mots==6?1u<<21:0;
    int entrees=1+2*n;uint32_t p=BASE;
    for(int i=0;i<entrees;i++) {
        uint32_t c;
        if(!i)c=0x10000000u;
        else { int carreau=(i-1)/n,passe=(i-1)%n; c=(passe?b:a)|(uint32_t)(carreau+1)<<2; }
        if(i==entrees-1)c|=1u<<31;
        for(int k=0;k<mots;k++,p+=4){uint32_t w=k?0x80000000u:c;memcpy(vram+dc_vram32(p),&w,4);}
    }
}
#define GARDE 0x40000000u
#define ORDRE 0x20000000u
static int vu(const char *nom,int r,int g,int b) {
    glClearColor(0,0,0,1);pvr2_render_frame();
    uint8_t p[3]={0};glBindFramebuffer(GL_READ_FRAMEBUFFER,0);glReadPixels(320,240,1,1,GL_RGB,GL_UNSIGNED_BYTE,p);
    int ok=abs((int)p[0]-r)<=3&&abs((int)p[1]-g)<=3&&abs((int)p[2]-b)<=3;
    printf("CASE %s rgb=%u,%u,%u attendu=%d,%d,%d %s\n",nom,p[0],p[1],p[2],r,g,b,ok?"PASS":"FAIL");
    pvr2_ta_reset();return !ok;
}
int main(void) {
    SDL_SetMainReady();if(SDL_Init(SDL_INIT_VIDEO))return 2;
    SDL_GL_SetAttribute(SDL_GL_CONTEXT_MAJOR_VERSION,3);SDL_GL_SetAttribute(SDL_GL_CONTEXT_MINOR_VERSION,3);
    SDL_GL_SetAttribute(SDL_GL_CONTEXT_PROFILE_MASK,SDL_GL_CONTEXT_PROFILE_CORE);
    SDL_Window *w=SDL_CreateWindow("PVR2 passes regression",0,0,640,480,SDL_WINDOW_OPENGL|SDL_WINDOW_HIDDEN);
    if(!w)return 2;SDL_GLContext ctx=SDL_GL_CreateContext(w);
    if(!ctx||pvr2_render_init(640,480))return 2;
    pvr2_ta_init();int f=0;(void)echelle;
    const uint32_t rouge=0xffff0000u,vert=0xff00ff00u,bleu=0xff0000ffu;

    /* V-Rally 2 : la route, puis le tableau de bord, loin mais « toujours » visible. */
    regions(6,2,0,GARDE|ORDRE);
    ecran(0,rouge,2,PLUS_PRES);fin_liste();ecran(2,bleu,1.5f,PLUS_PRES);fin_liste();
    pvr2_ta_list_continue();ecran(2,vert,0.01f,TOUJOURS|SANS_ECRIRE);fin_liste();
    f+=vu("tableau-de-bord",0,255,0);

    /* La même chose en une seule passe triée : il resterait derrière. */
    regions(6,1,0,0);
    ecran(0,rouge,2,PLUS_PRES);fin_liste();ecran(2,vert,0.01f,TOUJOURS|SANS_ECRIRE);fin_liste();
    f+=vu("une-passe-triee",255,0,0);

    /* Profondeur gardée ou effacée entre deux passes. */
    regions(6,2,0,GARDE);
    ecran(0,rouge,2,PLUS_PRES);fin_liste();pvr2_ta_list_continue();ecran(0,vert,1,PLUS_PRES);fin_liste();
    f+=vu("profondeur-gardee",255,0,0);
    regions(6,2,0,0);
    ecran(0,rouge,2,PLUS_PRES);fin_liste();pvr2_ta_list_continue();ecran(0,vert,1,PLUS_PRES);fin_liste();
    f+=vu("profondeur-effacee",0,255,0);
    /* L'effacement marche aussi après un objet qui n'écrit pas sa profondeur. */
    ecran(0,rouge,2,PLUS_PRES);ecran(0,bleu,3,PLUS_PRES|SANS_ECRIRE);fin_liste();
    pvr2_ta_list_continue();ecran(0,vert,1,PLUS_PRES);fin_liste();
    f+=vu("effacee-apres-sans-ecrire",0,255,0);

    /* Pré-trié : comparaison et écriture de chaque polygone. */
    regions(6,1,ORDRE,0);
    ecran(2,rouge,2,PLUS_PRES);ecran(2,vert,1,TOUJOURS);fin_liste();f+=vu("ordre-toujours",0,255,0);
    ecran(2,rouge,2,PLUS_PRES);ecran(2,vert,1,PLUS_PRES);fin_liste();f+=vu("ordre-profondeur-ecrite",255,0,0);
    ecran(2,rouge,2,PLUS_PRES|SANS_ECRIRE);ecran(2,vert,1,PLUS_PRES);fin_liste();f+=vu("ordre-sans-ecrire",0,255,0);
    /* Trié : du plus loin au plus proche, quel que soit l'ordre. */
    regions(6,1,0,0);
    ecran(2,rouge,2,PLUS_PRES);ecran(2,vert,1,TOUJOURS);fin_liste();f+=vu("trie",255,0,0);

    /* Chaque passe a son tri : la première en ordre du jeu, la seconde triée. */
    regions(6,2,ORDRE,GARDE);
    ecran(2,rouge,2,PLUS_PRES|SANS_ECRIRE);ecran(2,bleu,1,TOUJOURS|SANS_ECRIRE);fin_liste();
    f+=vu("tri-par-passe-1",0,0,255);
    pvr2_ta_list_continue();ecran(2,vert,2,PLUS_PRES);ecran(2,bleu,1,TOUJOURS);fin_liste();
    f+=vu("tri-par-passe-2",0,255,0);

    /* TA_LIST_CONT sans autre passe demandée : mêmes listes, triées ensemble. */
    regions(6,1,0,0);
    ecran(2,rouge,2,PLUS_PRES);fin_liste();pvr2_ta_list_continue();ecran(2,vert,1,TOUJOURS);fin_liste();
    f+=vu("liste-completee",255,0,0);

    /* Entrées de cinq mots : le tri vient d'ISP_FEED_CFG, la profondeur du tableau. */
    regions(5,2,ORDRE,GARDE|ORDRE);feed=0;
    ecran(2,rouge,2,PLUS_PRES);ecran(2,vert,1,TOUJOURS);fin_liste();f+=vu("cinq-mots-trie",255,0,0);
    regions(5,2,0,0);feed=1;
    ecran(2,rouge,2,PLUS_PRES);ecran(2,vert,1,TOUJOURS);fin_liste();f+=vu("cinq-mots-ordre",0,255,0);
    ecran(0,rouge,2,PLUS_PRES);fin_liste();pvr2_ta_list_continue();ecran(0,vert,1,PLUS_PRES);fin_liste();
    f+=vu("cinq-mots-effacee",0,255,0);

    /* Tableau illisible : rien n'en est cru, ISP_FEED_CFG décide. */
    regions(6,2,ORDRE,ORDRE);feed=0;
    memcpy(vram+dc_vram32(BASE+4*24),&(uint32_t){0x2bad0000u},4);
    ecran(2,rouge,2,PLUS_PRES);fin_liste();pvr2_ta_list_continue();ecran(2,vert,1,TOUJOURS);fin_liste();
    f+=vu("illisible-trie",255,0,0);
    /* Un mot impossible dès le premier carreau, puis des passes d'apparence normale. */
    regions(6,2,0,0);memcpy(vram+dc_vram32(BASE),&(uint32_t){0x2bad0000u},4);
    ecran(0,rouge,2,PLUS_PRES);fin_liste();pvr2_ta_list_continue();ecran(0,vert,1,PLUS_PRES);fin_liste();
    f+=vu("illisible-au-debut",255,0,0);
    feed=1;ecran(2,rouge,2,PLUS_PRES);ecran(2,vert,1,TOUJOURS);fin_liste();f+=vu("illisible-ordre",0,255,0);
    feed=0;

    /* Plus de listes complétées que de passes : les suivantes sont comme la dernière. */
    regions(6,2,0,GARDE|ORDRE);
    ecran(0,rouge,2,PLUS_PRES);fin_liste();pvr2_ta_list_continue();fin_liste();
    pvr2_ta_list_continue();ecran(2,bleu,3,TOUJOURS|SANS_ECRIRE);ecran(2,vert,0.01f,TOUJOURS|SANS_ECRIRE);fin_liste();
    f+=vu("troisieme-liste",0,255,0);
    /* Chaque passe ne dessine que ses objets : l'ajout rouge de la seconde une seule fois. */
    ecran(2,0xff400000u,1,PLUS_PRES|SANS_ECRIRE);fin_liste();
    pvr2_ta_list_continue();ecran(2,0x80800000u,1,TOUJOURS|SANS_ECRIRE);fin_liste();
    f+=vu("une-seule-fois",96,0,0);

    /* Plus de passes que de places : tout est dessiné, les dernières ensemble. */
    regions(6,2,0,GARDE|ORDRE);
    ecran(0,rouge,2,PLUS_PRES);fin_liste();ecran(2,bleu,3,PLUS_PRES);fin_liste();
    for(int i=0;i<20;i++){pvr2_ta_list_continue();ecran(2,i==19?0xff400000u:i==6?vert:bleu,0.01f,TOUJOURS|SANS_ECRIRE);fin_liste();}
    f+=vu("vingt-passes",64,0,0);
    for(int i=0;i<20;i++){ecran(2,i?0x00ffffffu:vert,0.01f,TOUJOURS|SANS_ECRIRE);fin_liste();pvr2_ta_list_continue();}
    f+=vu("debut-garde",0,255,0);
    /* L'image suivante repart à une passe. */
    ecran(0,rouge,2,PLUS_PRES);ecran(0,vert,1,PLUS_PRES);fin_liste();f+=vu("image-suivante",255,0,0);
    if(pvr2_ta_pass_count()!=1){puts("CASE compte FAIL");f++;}else puts("CASE compte PASS");

    pvr2_ta_destroy();pvr2_render_destroy();SDL_GL_DeleteContext(ctx);SDL_DestroyWindow(w);SDL_Quit();
    return f?1:0;
}
