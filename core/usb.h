#ifndef SNOWYDAY_USB_H
#define SNOWYDAY_USB_H

#include <wchar.h>
#include "vendor/cJSON.h"

/* The UI gets only a list of opaque ids and display metadata. A caller must
 * check user consent, project identity and the in-memory build record before
 * passing its own job folder and expected hashes to sd_transfer. */
cJSON *sd_devices(void);
const char *sd_transfer(const char *volume_id, const wchar_t *job_folder,
                        const char *image_sha, const char *optional_boot_sha);

#endif
