#ifndef SNOWYDAY_PLAYBACK_CHECK_H
#define SNOWYDAY_PLAYBACK_CHECK_H

#include <stdio.h>
#include "engine.h"

const char *sd_playback_check(const uint8_t *stock, uint8_t *image,
                              const SDProject *p, FILE *log);

#endif
