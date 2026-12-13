/* Tri automatique : un point opaque cache ce qui est derrière lui, quel que
 * soit l'ordre d'envoi et le format de la texture. Paquets écrits ici : ni jeu,
 * ni BIOS, ni disque. */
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
static uint32_t mot(float x) { uint32_t u;memcpy(&u,&x,4);return u; }
enum { ALPHA=1<<20, SANS_TEXEL_ALPHA=1<<19, PLEIN=255 };
enum { F1555, F565, F4444 };
/* Texture unie à l'adresse donnée (en mots de 64 bits). */
static uint32_t texture(int place,int format,uint16_t texel) {
    uint32_t adresse=0x1000u+(uint32_t)place*0x400u;
    for(int i=0;i<64;i++){vram[adresse+2*i]=(uint8_t)texel;vram[adresse+2*i+1]=(uint8_t)(texel>>8);}
    return (uint32_t)format<<27|adresse>>3;
}
typedef struct { uint32_t tcw; int src,dst,nuance; uint32_t tsp,pcw; } Matiere;
static void matiere(Matiere m) {
    uint32_t h[8]={0x8200000au^(m.tcw?0u:8u)|m.pcw,6u<<29,(uint32_t)m.src<<29|(uint32_t)m.dst<<26|(uint32_t)m.nuance<<6|m.tsp,m.tcw};
    pvr2_ta_write(h);
}
static void sommet(float x,float y,float z,uint32_t couleur,int fin) {
    uint32_t v[8]={0xe0000000u|(fin?1u<<28:0),mot(x),mot(y),mot(z),0,0,couleur,0}; pvr2_ta_write(v);
}
static void rectangle(float x0,float y0,float x1,float y1,float z,uint32_t couleur) {
    sommet(x0,y0,z,couleur,0);sommet(x1,y0,z,couleur,0);sommet(x0,y1,z,couleur,0);sommet(x1,y1,z,couleur,1);
}
static int rates;
static void point(const char *nom,int x,int y,int r,int g,int b) {
    uint8_t c[3]={0}; glReadPixels(x,479-y,1,1,GL_RGB,GL_UNSIGNED_BYTE,c);
    int ok=abs(c[0]-r)<=3&&abs(c[1]-g)<=3&&abs(c[2]-b)<=3; rates+=!ok;
    printf("%s %s : %d,%d,%d attendu %d,%d,%d\n",ok?"OK  ":"FAUX",nom,c[0],c[1],c[2],r,g,b);
}
static void debut(void) { pvr2_ta_reset(); feed=0; glClearColor(0,0,0,1); }
#define ROUGE 0xffff0000u
#define BLEU 0xff0000ffu
#define BLANC 0xffffffffu

/* Un visage : une grande peau, dont un bord fuit vers l'arrière, puis un œil
 * posé derrière elle, plus petit, envoyé ensuite. */
static void visage(const char *nom,Matiere peau,uint32_t couleur,int r,int g,int b) {
    debut(); matiere(peau);
    sommet(0,0,0.5f,couleur,0);sommet(640,0,0.9f,couleur,0);sommet(0,480,0.5f,couleur,0);sommet(640,480,0.9f,couleur,1);
    matiere((Matiere){texture(7,F1555,0xfc00),4,5,1,0,0});       /* l'œil : rouge, opaque */
    rectangle(300,200,400,280,0.6f,BLANC);
    pvr2_render_frame(); point(nom,350,240,r,g,b);
}
int main(void) {
    SDL_SetMainReady();if(SDL_Init(SDL_INIT_VIDEO))return 2;
    SDL_GL_SetAttribute(SDL_GL_CONTEXT_MAJOR_VERSION,3);SDL_GL_SetAttribute(SDL_GL_CONTEXT_MINOR_VERSION,3);
    SDL_GL_SetAttribute(SDL_GL_CONTEXT_PROFILE_MASK,SDL_GL_CONTEXT_PROFILE_CORE);
    SDL_Window *w=SDL_CreateWindow("PVR2 points opaques",0,0,640,480,SDL_WINDOW_OPENGL|SDL_WINDOW_HIDDEN);
    if(!w)return 2;SDL_GLContext ctx=SDL_GL_CreateContext(w);
    if(!ctx||pvr2_render_init(640,480))return 2;
    pvr2_ta_init();
    uint32_t vert=texture(0,F1555,0x83e0), trou=texture(1,F1555,0x03e0), v4=texture(2,F4444,0xf0f0), demi=texture(3,F4444,0x80f0), v565=texture(4,F565,0x07e0);
    /* La peau de Ryo : 1555, opacité des sommets ignorée (elle vaut 0). */
    visage("peau 1555 sans opacite de sommet",(Matiere){vert,4,5,1,0,0},0x00ffffffu,0,255,0);
    visage("peau 1555, opacite de sommet pleine",(Matiere){vert,4,5,3,ALPHA,0},BLANC,0,255,0);
    visage("peau 4444 opaque",(Matiere){v4,4,5,3,ALPHA,0},BLANC,0,255,0);
    visage("peau 565 deja traitee",(Matiere){v565,4,5,3,ALPHA,0},BLANC,0,255,0);
    visage("peau 565, opacite de sommet ignoree",(Matiere){v565,4,5,3,0,0},0x00ffffffu,0,255,0);
    visage("peau 565, nuance 1",(Matiere){v565,4,5,1,ALPHA,0},0x00ffffffu,0,255,0);
    visage("peau avec le bit d ombre",(Matiere){vert,4,5,1,0,0x80},BLANC,0,255,0);
    visage("opacite de la texture ignoree",(Matiere){trou,4,5,1,SANS_TEXEL_ALPHA,0},BLANC,0,255,0);
    visage("peau sans texture",(Matiere){0,4,5,0,ALPHA,0},0xff00ff00u,0,255,0);
    visage("decalque : l opacite est celle du sommet",(Matiere){trou,4,5,2,ALPHA,0},0xff00ff00u,0,255,0);
    /* Ce qui laisse voir derrière ne cache rien : l'objet est dessiné comme avant. */
    visage("trou dans la texture",(Matiere){trou,4,5,1,0,0},BLANC,255,0,0);
    visage("texture a moitie transparente",(Matiere){demi,4,5,3,ALPHA,0},BLANC,255,0,0);
    visage("sommets a moitie transparents",(Matiere){vert,4,5,3,ALPHA,0},0x80ffffffu,255,0,0);
    visage("melange qui s ajoute",(Matiere){vert,1,1,1,0,0},BLANC,255,0,0);
    visage("melange source opaque, fond garde",(Matiere){vert,4,1,1,0,0},BLANC,255,0,0);
    /* Ici la source est multipliée par le fond : il faut l'avoir dessiné. */
    visage("melange selon le fond",(Matiere){texture(5,F1555,0xffff),2,5,1,0,0},BLANC,255,0,0);
    visage("second tampon",(Matiere){vert,4,5,1,1u<<24,0},BLANC,255,0,0);

    /* L'ordre du jeu, quand il trie lui-même, ne change pas. */
    debut(); feed=1; matiere((Matiere){vert,4,5,1,0,0}); rectangle(0,0,640,480,0.9f,BLANC);
    matiere((Matiere){texture(7,F1555,0xfc00),4,5,1,0,0}); rectangle(300,200,400,280,0.6f,BLANC);
    pvr2_render_frame(); point("ordre du jeu : la profondeur de chacun",350,240,0,255,0);

    /* Deux plans confondus, penchés et découpés autrement : le second envoyé
     * reste entier, sans un seul trou. */
    debut(); matiere((Matiere){vert,4,5,1,0,0});
    for (int i=0;i<16;i++) { float a=i*40.0f,b=a+40.0f; sommet(a,0,0.3f+a*0.0007f,BLANC,0);sommet(b,0,0.3f+b*0.0007f,BLANC,0);
                             sommet(a,480,0.3f+a*0.0007f+0.2f,BLANC,0);sommet(b,480,0.3f+b*0.0007f+0.2f,BLANC,1); }
    matiere((Matiere){texture(7,F1555,0xfc00),4,5,1,0,0});
    sommet(0,0,0.3f,BLANC,0);sommet(640,0,0.748f,BLANC,0);sommet(0,480,0.5f,BLANC,0);sommet(640,480,0.948f,BLANC,1);
    pvr2_render_frame();
    { static uint8_t tout[640*480*3]; int verts=0; glReadPixels(0,0,640,480,GL_RGB,GL_UNSIGNED_BYTE,tout);
      for(int i=0;i<640*480;i++) verts+=tout[3*i]<128;
      rates+=verts!=0; printf("%s plans confondus : %d points perdus\n",verts?"FAUX":"OK  ",verts); }

    /* Après, les couleurs et la profondeur s'écrivent comme avant. */
    GLboolean m[4],z; glGetBooleanv(GL_COLOR_WRITEMASK,m); glGetBooleanv(GL_DEPTH_WRITEMASK,&z);
    int etat=m[0]&&m[1]&&m[2]&&m[3]&&z; rates+=!etat; printf("%s etat rendu\n",etat?"OK  ":"FAUX");
    debut(); glColorMask(GL_TRUE,GL_FALSE,GL_TRUE,GL_FALSE); matiere((Matiere){vert,4,5,1,0,0}); rectangle(0,0,640,480,0.9f,BLANC);
    pvr2_render_frame(); glGetBooleanv(GL_COLOR_WRITEMASK,m); etat=m[0]&&!m[1]&&m[2]&&!m[3]; rates+=!etat; printf("%s couleurs choisies par l'appelant\n",etat?"OK  ":"FAUX");
    glColorMask(GL_TRUE,GL_TRUE,GL_TRUE,GL_TRUE);
    /* Une liste opaque dessinée ensuite garde ses points translucides. */
    debut(); { uint32_t h[8]={0x80000002u,6u<<29,1u<<29|3u<<6|ALPHA,0}; pvr2_ta_write(h); } rectangle(0,0,640,480,0.4f,0x800000ffu);
    pvr2_render_frame(); point("liste opaque apres",350,240,0,0,255);
    pvr2_ta_destroy();pvr2_render_destroy();SDL_GL_DeleteContext(ctx);SDL_DestroyWindow(w);SDL_Quit();
    printf("%d faux\n",rates); return rates?1:0;
}
