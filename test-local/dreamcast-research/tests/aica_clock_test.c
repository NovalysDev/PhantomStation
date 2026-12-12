#include "hal/aica_clock.h"
#include "hal/aica_pcm.h"
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>

static uint32_t regs[0x8000/4];
static uint8_t ram[2u<<20];
static unsigned external_calls, sequence;
static void external(int16_t out[2]) { out[0]=out[1]=0; ++external_calls; }
static void render(int16_t *out,unsigned frames) { aica_pcm_mix(regs,ram,out,frames); }
static void ramp(int16_t *out,unsigned frames) {
    while(frames--) { *out++=(int16_t)sequence; *out++=(int16_t)sequence++; }
}
static void start(unsigned format,unsigned length,int loop) {
    memset(regs,0,sizeof regs); memset(ram,0,sizeof ram);
    for(unsigned i=0;i<256;i++) ram[0x100+i]=(uint8_t)(i*13u);
    aica_pcm_reset(); aica_pcm_set_external(external); external_calls=0;
    regs[0]=0xc000u|(format<<7)|(loop?0x200u:0);regs[1]=0x100;
    regs[3]=length;regs[4]=31;regs[5]=31;regs[9]=15<<8;
    int16_t zero[2];aica_pcm_mix(regs,ram,zero,0);aica_pcm_key_execute(regs);
}
static void no_future(void) {
    AicaClock c;aica_clock_reset(&c);start(0,1000,1);
    int16_t out[3000];
    assert(!aica_clock_read(&c,out,735));assert(aica_pcm_position(0)==0);
    aica_clock_instructions(&c,63,2822400,render);
    assert(c.produced==0 && !aica_pcm_position(0));
    aica_clock_instructions(&c,1,2822400,render);
    assert(c.produced==1 && aica_pcm_position(0)==1 && external_calls==1);
    assert(aica_clock_read(&c,out,735)==1);
    assert(c.produced==1 && aica_pcm_position(0)==1 && external_calls==1);
    assert(!aica_clock_read(&c,out,735));assert(c.produced==1);
    /* ARM's ~216-instruction observation sees three actual chip samples. */
    aica_clock_reset(&c);start(0,1000,1);
    aica_clock_instructions(&c,216,2822400,render);
    assert(aica_pcm_position(0)==3 && c.produced==3 && external_calls==3);
}
static void chunk_invariance(unsigned format) {
    static int16_t expected[4096*2],actual[4096*2];
    size_t size=aica_pcm_checkpoint_size();void *state=malloc(size),*other=malloc(size);assert(state&&other);
    AicaClock c;aica_clock_reset(&c);start(format,64,1);
    aica_clock_instructions(&c,64*4096,2822400,render);
    assert(c.produced==4096 && external_calls==4096);
    assert(aica_clock_read(&c,expected,4096)==4096);
    assert(aica_pcm_checkpoint_capture(state,size));
    aica_clock_reset(&c);start(format,64,1);
    for(unsigned n=0;n<4096;n++)aica_clock_instructions(&c,64,2822400,render);
    assert(c.produced==4096 && external_calls==4096);
    assert(aica_clock_read(&c,actual,4096)==4096);
    assert(!memcmp(expected,actual,sizeof expected));
    assert(aica_pcm_checkpoint_capture(other,size));assert(!memcmp(state,other,size));
    free(state);free(other);
    /* Dequeue must not consume LP. Only the documented status read clears it. */
    assert(aica_pcm_status_ex(0,0)&0x8000);
    assert(!aica_clock_read(&c,actual,1));
    assert(aica_pcm_status_ex(0,0)&0x8000);
    assert(aica_pcm_status(0)&0x8000);assert(!(aica_pcm_status(0)&0x8000));
}
static void wall_and_modes(void) {
    AicaClock c;aica_clock_reset(&c);start(0,1000,1);
    aica_clock_wall(&c,1000000000,1,render);assert(c.produced==0);
    aica_clock_wall(&c,1000001000,1,render);assert(c.produced==44);
    aica_clock_wall(&c,1000010000,0,render);assert(c.produced==44);
    aica_clock_instructions(&c,28224,2822400,render);assert(c.produced==485);
    /* The running interval is not charged to wall time again after reset. */
    aica_clock_wall(&c,1000011000,1,render);assert(c.produced==529);
    aica_clock_wall(&c,1000011000,1,render);assert(c.produced==529);
    assert(external_calls==529);
    int16_t sink[4096];assert(aica_clock_read(&c,sink,2048)==529);
    assert(!aica_clock_read(&c,sink,1));assert(external_calls==529);
    aica_clock_wall(&c,1000011000ull+12ull*60*60*1000000,1,render);
    assert(c.produced==529+4410 && external_calls==529+4410);
}
static void overflow(void) {
    AicaClock c;aica_clock_reset(&c);sequence=0;
    aica_clock_frames(&c,AICA_CLOCK_CAPACITY+111,ramp);
    assert(c.count==AICA_CLOCK_CAPACITY && c.dropped==111);
    static int16_t out[AICA_CLOCK_CAPACITY*2];
    assert(aica_clock_read(&c,out,AICA_CLOCK_CAPACITY)==AICA_CLOCK_CAPACITY);
    for(unsigned i=0;i<AICA_CLOCK_CAPACITY;i++)assert(out[2*i]==(int16_t)(111+i)&&out[2*i+1]==out[2*i]);
    assert(sequence==AICA_CLOCK_CAPACITY+111 && c.consumed==AICA_CLOCK_CAPACITY);
}
static void end_and_release(void) {
    AicaClock c;aica_clock_reset(&c);start(0,8,0);
    aica_clock_instructions(&c,64*8,2822400,render);
    assert(!aica_pcm_channel_active(0) && !(regs[0]&0x4000));
    aica_clock_reset(&c);start(2,64,1);
    aica_clock_instructions(&c,64*8,2822400,render);
    regs[0]&=~0x4000u;aica_pcm_key_execute(regs);
    aica_clock_instructions(&c,64*400,2822400,render);
    assert(!aica_pcm_channel_active(0));
}
int main(void) {
    no_future();for(unsigned f=0;f<4;f++)chunk_invariance(f);
    wall_and_modes();overflow();end_and_release();
    aica_pcm_set_external(NULL);
    puts("AICA clock: FIFO, exact ratios, real PCM/ADPCM/envelope/LP and no double advance passed");
    return 0;
}
