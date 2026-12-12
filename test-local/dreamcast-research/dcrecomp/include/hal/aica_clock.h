#ifndef DCRECOMP_AICA_CLOCK_H
#define DCRECOMP_AICA_CLOCK_H

#include <stdint.h>
#include <stddef.h>
#include <string.h>

/* The hardware produces samples; an output device only consumes them. This
 * queue bounds output latency without ever freezing voices when it is full. */
#define AICA_CLOCK_RATE 44100u
#define AICA_CLOCK_CAPACITY 8192u
typedef void (*AicaClockRender)(int16_t *stereo, unsigned frames);
typedef struct {
    int16_t pcm[AICA_CLOCK_CAPACITY * 2u];
    unsigned head, count, instruction_hz, have_wall;
    uint64_t instruction_fraction, wall_fraction, wall_us;
    uint64_t produced, consumed, dropped;
} AicaClock;

static inline void aica_clock_reset(AicaClock *c) {
    memset(c, 0, sizeof *c);
}

static inline void aica_clock_frames(AicaClock *c, uint64_t frames,
                                     AicaClockRender render) {
    while (frames) {
        unsigned tail=(c->head+c->count)%AICA_CLOCK_CAPACITY;
        unsigned n=frames>128u ? 128u : (unsigned)frames;
        if (n>AICA_CLOCK_CAPACITY-tail) n=AICA_CLOCK_CAPACITY-tail;
        if (c->count+n>AICA_CLOCK_CAPACITY) {
            unsigned lost=c->count+n-AICA_CLOCK_CAPACITY;
            c->head=(c->head+lost)%AICA_CLOCK_CAPACITY;
            c->count-=lost; c->dropped+=lost;
        }
        render(c->pcm+tail*2u,n);
        c->count+=n; c->produced+=n; frames-=n;
    }
}

static inline void aica_clock_instructions(AicaClock *c, unsigned instructions,
                                          unsigned hz, AicaClockRender render) {
    if (!hz) return;
    if (c->instruction_hz && c->instruction_hz!=hz)
        c->instruction_fraction=c->instruction_fraction*hz/c->instruction_hz;
    c->instruction_hz=hz;
    uint64_t total=c->instruction_fraction+(uint64_t)instructions*AICA_CLOCK_RATE;
    c->instruction_fraction=total%hz;
    aica_clock_frames(c,total/hz,render);
}

/* Observe wall time in both modes. Only generate from it while the ARM is
 * stopped: the running ARM's instruction ledger already owns that interval. */
static inline void aica_clock_wall(AicaClock *c, uint64_t now_us, int stopped,
                                   AicaClockRender render) {
    if (c->have_wall && now_us>=c->wall_us && stopped) {
        /* A host suspension is not an unbounded mixing job. Match the old
         * muted-output catch-up ceiling and rebase to the resumed clock. */
        uint64_t elapsed=now_us-c->wall_us;
        if (elapsed>100000u) elapsed=100000u;
        uint64_t total=c->wall_fraction+elapsed*AICA_CLOCK_RATE;
        c->wall_fraction=total%1000000u;
        aica_clock_frames(c,total/1000000u,render);
    }
    c->wall_us=now_us; c->have_wall=1;
}

static inline unsigned aica_clock_read(AicaClock *c, int16_t *stereo,
                                       unsigned frames) {
    if (!stereo) return 0;
    unsigned total=frames<c->count ? frames : c->count;
    unsigned left=total;
    while (left) {
        unsigned n=left<AICA_CLOCK_CAPACITY-c->head ? left : AICA_CLOCK_CAPACITY-c->head;
        memcpy(stereo,c->pcm+c->head*2u,n*2u*sizeof *stereo);
        stereo+=n*2u; c->head=(c->head+n)%AICA_CLOCK_CAPACITY;
        c->count-=n; left-=n;
    }
    c->consumed+=total;
    return total;
}

/* Runtime output API. Reading never generates samples or advances a voice. */
unsigned dc_aica_audio_read(int16_t *stereo, unsigned frames);

#endif
