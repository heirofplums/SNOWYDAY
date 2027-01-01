#ifndef SNOWYDAY_BOUNDS_CHECK_H
#define SNOWYDAY_BOUNDS_CHECK_H
#include <stdio.h>
#include "engine.h"

/* Both inputs have a validated V3 header/length. No candidate code is executed. */
const char *sd_bounds_check(const uint8_t *stock, uint8_t *image, const SDProject *p,
                            const uint8_t *art, size_t art_len, size_t sidecar_len, FILE *log);
#endif
