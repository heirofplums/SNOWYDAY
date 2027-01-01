/* Developer-only entry point for testing the native verifier against previous
 * compiler outputs, including deliberately damaged copies. No device I/O. */
#include "../core/verify.h"
#include "../core/bounds_check.h"
#include <stdlib.h>
#include <wchar.h>
static uint8_t *load(const wchar_t *path,size_t *size) {
    FILE *file=_wfopen(path,L"rb");
    if (!file || fseek(file,0,SEEK_END)) exit(2);
    long n=ftell(file);
    if (n<1 || n>544*1024*1024 || fseek(file,0,SEEK_SET)) exit(2);
    *size=(size_t)n;
    uint8_t *bytes=malloc(*size);
    if (!bytes || fread(bytes,1,*size,file)!=*size) exit(2);
    fclose(file);
    return bytes;
}
int wmain(int argc,wchar_t **argv) {
    if (argc!=4 && argc!=5) return 2;
    size_t sn=0,in=0,rn=0,dn=0;
    uint8_t *stock=load(argv[1],&sn), *image=load(argv[2],&in), *request=load(argv[3],&rn);
    uint8_t *side=argc==5?load(argv[4],&dn):NULL;
    if (sn!=SD_IMAGE_SIZE || in!=SD_IMAGE_SIZE || rn<sizeof(SDProject)) return 2;
    const char *error=sd_bounds_check(stock,image,(const SDProject *)request,
            request+sizeof(SDProject),rn-sizeof(SDProject),dn,stdout);
    if (!error) error=sd_verify_runtime(stock,image,(const SDProject *)request,
            request+sizeof(SDProject),rn-sizeof(SDProject),side,dn,stdout);
    if (error) fprintf(stderr,"%s\n",error);
    free(side); free(request); free(image); free(stock);
    return error?1:0;
}
