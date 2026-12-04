/* Synthetic BIOS polling clients; no guest game code. */
#include <stdlib.h>

static unsigned submit(SH4CPU *c,unsigned cmd,uint32_t p){
 c->r[4]=cmd;c->r[5]=p;call(c,BIOS_VEC_GDROM,0);return c->r[0];
}
static int poll(SH4CPU *c,unsigned id,uint32_t p){
 c->r[4]=id;c->r[5]=p;call(c,BIOS_ENTRY_GDROM2,1);return (int)c->r[0];
}
/* Attente d'une commande par le pilote GD-ROM de Windows CE (wsegacd.dll,
 * 0x01DB19AC), décrite et non copiée : COMPLETED achève la commande sur le
 * fil demandeur ; PROCESSING avec stat[3]=1 (interruption du lecteur) rend
 * PENDING et laisse la fin à sa tâche d'interruption ; PROCESSING sinon fait
 * attendre 5 ms et redemander sur le même fil ; le reste est une erreur. */
#define PILOTE_EN_ATTENTE 0x103
static int attente_pilote(SH4CPU *c,unsigned id,uint32_t stat){
 for(unsigned essai=0;essai<8;essai++){
   sh4_write32(c,stat+12,0x55);
   int s=poll(c,id,stat);
   if(s==2)return 0;
   if(s==1 && sh4_read32(c,stat+12)==1)return PILOTE_EN_ATTENTE;
   if(s!=1)return -1;
 }
 return -2;
}
static int sequence(SH4CPU *c,unsigned id,int terminal){
 int values[4];
 for(unsigned i=0;i<4;i++)values[i]=poll(c,id,0x8c003100);
 printf("sequence=%d,%d,%d,%d\n",values[0],values[1],values[2],values[3]);
 return values[0]==1 && values[1]==terminal && values[2]==0 && values[3]==0;
}
int main(int argc,char **argv){
 if(argc!=2)return 2;unsigned mode=(unsigned)strtoul(argv[1],0,10);
 SH4CPU c={0};c.ram=ram;c.ram_size=sizeof ram;c.ram_mask=sizeof ram-1;c.pr=0x8c123456;
 sh4_bios_install_vectors(&c);call(&c,BIOS_ENTRY_GDROM2,3);
 const uint32_t p=0x8c003000,stat=0x8c003100;
 sh4_write32(&c,p,45166);sh4_write32(&c,p+4,1);sh4_write32(&c,p+8,0x8c020000);
 if(mode==0 || mode==2){
   fail_sector=mode==2;unsigned id=submit(&c,16,p);
   if(!sequence(&c,id,fail_sector?-1:2))return 10;
   if(read_count!=1 || learned_bytes!=(fail_sector?0:2048) || dma_completions)return 11;
 }else if(mode==1 || mode==4){
   if(mode==4)sh4_write32(&c,p,100);
   unsigned id=submit(&c,27,p);
   if(!sequence(&c,id,mode==4?-1:2))return 12;
   if(read_count || learned_bytes || dma_completions)return 13;
 }else if(mode==3){
   unsigned a=submit(&c,24,0),b=submit(&c,27,p);
   int values[]={poll(&c,a,stat),poll(&c,b,stat),poll(&c,a,stat),poll(&c,a,stat),poll(&c,b,stat),poll(&c,b,stat)};
   const int expected[]={1,1,2,0,2,0};
   for(unsigned i=0;i<6;i++){printf("alternating[%u]=%d\n",i,values[i]);if(values[i]!=expected[i])return 14;}
 }else if(mode==5){
   unsigned id=submit(&c,27,p),polls=0;int status=12;
   while(status>0 && polls<10){call(&c,BIOS_ENTRY_GDROM2,2);status=poll(&c,id,stat);++polls;}
   printf("poll_until_idle=%u status=%d\n",polls,status);
   if(status!=0 || polls!=3)return 15;
 }else if(mode==6){
   for(unsigned n=0;n<192;n++){unsigned id=submit(&c,24,0);if(!sequence(&c,id,2))return 16;}
 }else if(mode==7){
   unsigned old=submit(&c,24,0);if(!sequence(&c,old,2))return 17;
   call(&c,BIOS_ENTRY_GDROM2,3);if(poll(&c,old,stat)!=0)return 18;
   unsigned fresh=submit(&c,24,0);if(!sequence(&c,fresh,2))return 19;
 }else if(mode==8){
   unsigned id=submit(&c,17,p);
   if(poll(&c,id,stat)!=1 || poll(&c,id,stat)!=2)return 20;
   if(sh4_read32(&c,stat+8)!=2048)return 21;
   if(poll(&c,id,stat)!=0)return 22;
   if(dma_completions!=1 || read_count!=1 || learned_bytes!=2048)return 23;
 }else if(mode==9){
   /* While busy, a DMA read and a status request wait for the drive's
    * interrupt (stat[3]=1). PIO reads, seek, table of contents, failed
    * commands and terminal answers say 0. */
   unsigned id=submit(&c,17,p);sh4_write32(&c,stat+12,0x55);
   if(poll(&c,id,stat)!=1 || sh4_read32(&c,stat+12)!=1)return 24;
   if(poll(&c,id,stat)!=2 || sh4_read32(&c,stat+12)!=0)return 25;
   unsigned pio=submit(&c,16,p);sh4_write32(&c,stat+12,0x55);
   if(poll(&c,pio,stat)!=1 || sh4_read32(&c,stat+12)!=0)return 26;
   if(poll(&c,pio,stat)!=2)return 27;
   unsigned seek=submit(&c,27,p);sh4_write32(&c,stat+12,0x55);
   if(poll(&c,seek,stat)!=1 || sh4_read32(&c,stat+12)!=0)return 28;
   if(poll(&c,seek,stat)!=2)return 29;
   const uint32_t q=0x8c003200;
   for(unsigned i=0;i<4;i++)sh4_write32(&c,q+i*4,0x8c003300+i*4);
   unsigned etat=submit(&c,36,q);sh4_write32(&c,stat+12,0x55);
   if(poll(&c,etat,stat)!=1 || sh4_read32(&c,stat+12)!=1)return 33;
   if(poll(&c,etat,stat)!=2 || sh4_read32(&c,stat+12)!=0)return 34;
   sh4_write32(&c,0x8c003400,0);sh4_write32(&c,0x8c003404,0x8c004000);
   unsigned toc=submit(&c,19,0x8c003400);sh4_write32(&c,stat+12,0x55);
   if(poll(&c,toc,stat)!=1 || sh4_read32(&c,stat+12)!=0)return 35;
   if(poll(&c,toc,stat)!=2)return 36;
   unsigned sans=submit(&c,36,0);sh4_write32(&c,stat+12,0x55);
   if(poll(&c,sans,stat)!=1 || sh4_read32(&c,stat+12)!=0)return 37;
   if(poll(&c,sans,stat)!=-1)return 38;
   fail_sector=1;unsigned bad=submit(&c,17,p);sh4_write32(&c,stat+12,0x55);
   if(poll(&c,bad,stat)!=1 || sh4_read32(&c,stat+12)!=0)return 30;
   if(poll(&c,bad,stat)!=-1 || poll(&c,bad,stat)!=0)return 31;
   if(dma_completions!=1)return 32;
 }else if(mode==10){
   /* Sega Rally 2 (03/12/2026) : la demande d'état que le fil de contrôle
    * envoie est laissée à la tâche d'interruption du pilote, comme les
    * lectures DMA. La table des pistes, écrite sur la pile du demandeur,
    * le positionnement et la lecture PIO s'achèvent sur le fil demandeur. */
   const uint32_t q=0x8c003200;
   for(unsigned i=0;i<4;i++){sh4_write32(&c,q+i*4,0x8c003300+i*4);sh4_write32(&c,0x8c003300+i*4,0xdeadbeef);}
   unsigned etat=submit(&c,36,q);
   if(attente_pilote(&c,etat,stat)!=PILOTE_EN_ATTENTE)return 40;
   /* La tâche d'interruption achève la demande ; ses valeurs sont là. */
   if(attente_pilote(&c,etat,stat)!=0)return 41;
   if(sh4_read32(&c,0x8c003300)!=1 || sh4_read32(&c,0x8c003304)!=3 || sh4_read32(&c,0x8c00330c)!=1)return 42;
   if(poll(&c,etat,stat)!=0)return 43;
   sh4_write32(&c,0x8c003400,0);sh4_write32(&c,0x8c003404,0x8c004000);
   unsigned toc=submit(&c,19,0x8c003400);
   if(attente_pilote(&c,toc,stat)!=0 || sh4_read32(&c,0x8c004000)!=0x41000096u)return 44;
   unsigned seek=submit(&c,27,p);
   if(attente_pilote(&c,seek,stat)!=0)return 45;
   unsigned dma=submit(&c,17,p);
   if(attente_pilote(&c,dma,stat)!=PILOTE_EN_ATTENTE || attente_pilote(&c,dma,stat)!=0)return 46;
   unsigned pio=submit(&c,16,p);
   if(attente_pilote(&c,pio,stat)!=0)return 47;
 }
 puts("PASS synthetic terminal status lifecycle");return 0;
}
