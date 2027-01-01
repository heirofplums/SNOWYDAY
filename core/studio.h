#pragma once
#include "engine.h"
#include <stdio.h>
#include <wchar.h>
#define SD_VERSION "2.1.1"
int sd_serve(void);
int sd_selftest(void);
void sd_digest(const uint8_t *bytes, size_t n, char hex[65]);
uint8_t *sd_stock(const wchar_t *path);
const char *sd_verify_features(const uint8_t *stock, uint8_t *image, const SDProject *p, FILE *log);
