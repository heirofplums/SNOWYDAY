#ifndef SNOWYDAY_VERIFY_H
#define SNOWYDAY_VERIFY_H
#include "engine.h"
#include <stdio.h>

/* Read-only verification of a V3 image and optional SNOWBOOT.BIN.
 * Images must already pass size, header and checksum validation. */
const char *sd_verify_runtime(const uint8_t *stock, const uint8_t *image,
                              const SDProject *p, const uint8_t *art, size_t art_len,
                              const uint8_t *sidecar, size_t sidecar_len, FILE *log);
#endif
