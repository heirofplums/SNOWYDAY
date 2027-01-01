/* Exercise the 2.1 verifier with a known V3 release build and its SDC2 input. */
#include "../core/playback_check.h"
#include <stdlib.h>
#include <wchar.h>

static uint8_t *read_exact(const wchar_t *path, size_t count, int exact) {
    FILE *file=_wfopen(path,L"rb");
    uint8_t *data=malloc(count);
    if (!file || !data || fread(data,1,count,file)!=count || (exact && fgetc(file)!=EOF)) exit(2);
    fclose(file);
    return data;
}
int wmain(int argc, wchar_t **argv) {
    if (argc!=4) return 2;
    uint8_t *stock=read_exact(argv[1],SD_IMAGE_SIZE,1), *image=read_exact(argv[2],SD_IMAGE_SIZE,1);
    SDProject *project=(SDProject *)read_exact(argv[3],sizeof(*project),0);
    const char *failure=sd_playback_check(stock,image,project,stdout);
    if (failure) fprintf(stderr,"%s\n",failure);
    free(project); free(stock); free(image);
    return failure?1:0;
}
