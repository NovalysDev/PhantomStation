#ifndef PHANTOM_WINCE_BOOT_H
#define PHANTOM_WINCE_BOOT_H

#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

/* Same descriptor checks as wince_boot.py. No game-specific address/bytes. */
static uint32_t phantom_boot_le32(const unsigned char *p) {
    return (uint32_t)p[0] | ((uint32_t)p[1] << 8) |
           ((uint32_t)p[2] << 16) | ((uint32_t)p[3] << 24);
}

/* 0: native boot, 2048: CE descriptor, -1: invalid CE descriptor. */
static int phantom_boot_header_size(const unsigned char *head, size_t head_size,
                                    size_t file_size) {
    if (head_size < 4 || phantom_boot_le32(head) != 0x1ad6u) return 0;
    if (head_size < 0x24 || file_size < 0x810) return -1;
    uint32_t source = phantom_boot_le32(head + 0x14);
    uint32_t offset = phantom_boot_le32(head + 0x18);
    uint32_t size = phantom_boot_le32(head + 0x1c);
    uint32_t destination = phantom_boot_le32(head + 0x20);
    if (source != 0x0c010000u || destination != source || offset != 0x800u ||
        size != file_size - 0x800u || size > 16u * 1024u * 1024u - 0x10000u)
        return -1;
    return 0x800;
}

/* Return descriptor size, or -1 on invalid/truncated/oversized input. */
static int phantom_load_boot(FILE *file, unsigned char *ram, size_t ram_size,
                             size_t *code_size) {
    unsigned char head[0x800];
    *code_size = 0;
    if (fseek(file, 0, SEEK_END)) return -1;
    long length = ftell(file);
    if (length <= 0 || fseek(file, 0, SEEK_SET)) return -1;
    size_t head_size = fread(head, 1, sizeof(head), file);
    int skip = phantom_boot_header_size(head, head_size, (size_t)length);
    if (skip < 0) return -1;
    size_t bytes = (size_t)length - (size_t)skip;
    if (ram_size < 0x10000u || bytes > ram_size - 0x10000u ||
        (skip && (ram_size < 0xe01800u || head_size != sizeof(head)))) return -1;
    if (skip) memcpy(ram + 0xe01000u, head, sizeof(head));
    if (fseek(file, skip, SEEK_SET) || fread(ram + 0x10000u, 1, bytes, file) != bytes)
        return -1;
    *code_size = bytes;
    return skip;
}

#endif
