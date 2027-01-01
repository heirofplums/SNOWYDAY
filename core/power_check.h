#ifndef SNOWYDAY_POWER_CHECK_H
#define SNOWYDAY_POWER_CHECK_H

#include "engine.h"
#include <stdio.h>

/* Test actual V3 event dispatch from simulated button traces. */
const char *sd_power_check(const uint8_t *stock, uint8_t *image, const SDProject *p, FILE *log);
#endif
