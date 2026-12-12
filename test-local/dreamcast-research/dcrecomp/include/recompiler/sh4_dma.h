#ifndef DCRECOMP_SH4_DMA_H
#define DCRECOMP_SH4_DMA_H
#include <stdint.h>

/* Holly has synchronously completed this many bytes on SH4 DMAC channel 2. */
void sh4_dmac_complete_ch2(uint32_t bytes);

#endif
