#ifndef PHANTOM_PAL_CDDA_H
#define PHANTOM_PAL_CDDA_H
#include <stdint.h>
int pal_chd_audio_sector(uint32_t fad, int16_t samples[1176]);
int pal_cdda_play(uint32_t first, uint32_t end, unsigned repeat);
int pal_cdda_seek(uint32_t fad);
void pal_cdda_pause(void);
void pal_cdda_resume(void);
void pal_cdda_stop(void);
unsigned pal_cdda_status(uint32_t *fad, unsigned *repeat);
void pal_cdda_sample(int16_t stereo[2]);
#endif
