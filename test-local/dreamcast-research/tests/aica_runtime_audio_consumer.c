
#include "hal/aica_clock.h"
unsigned consume_audio(unsigned frames) {
    int16_t out[735*2];
    return dc_aica_audio_read(out,frames);
}
