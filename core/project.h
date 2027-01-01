#ifndef SNOWYDAY_PROJECT_H
#define SNOWYDAY_PROJECT_H

#include <stddef.h>
#include <stdint.h>
#include "vendor/cJSON.h"

/* Call once, before starting workers. The verified V3 image must remain
 * accessible until the last worker stops. The following calls are read-only
 * on the inventory, and return independent objects for the caller to delete. */
int sd_init_project(const uint8_t *stock, size_t size);
cJSON *sd_asset(unsigned index, int with_pixels);
cJSON *sd_defaults(void);
cJSON *sd_saver_defaults(void);
cJSON *sd_normalize(const cJSON *raw, char error[256]);

/* As sd_normalize, but on success the caller's frame arrays are emptied
 * and their contents belong to the returned project. Delete both objects
 * as usual. For parsed requests and autosaves only, never a shared object. */
cJSON *sd_take_project(cJSON *raw, char error[256]);

/* Validate with sd_normalize first. The caller owns the malloc'd SDC2 bytes.
 * Incomplete shutdown assignments are saveable but cannot produce a request. */
const char *sd_request(const cJSON *normalized, uint8_t **out, size_t *len);
#endif
