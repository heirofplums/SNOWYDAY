/* Standalone host-side parity test. Never needed by the desktop package. */
#include "project.h"
#include "engine.h"
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static char *load(const char *path, size_t *len) {
    FILE *in=fopen(path,"rb");
    if (!in || fseek(in,0,SEEK_END) || ftell(in)<0) exit(2);
    *len=(size_t)ftell(in);
    rewind(in);
    char *buf=malloc(*len+1);
    if (!buf || fread(buf,1,*len,in)!=*len) exit(3);
    fclose(in);
    buf[*len]=0;
    return buf;
}

static void save(const char *path, const void *buf, size_t len) {
    FILE *out=fopen(path,"wb");
    if (!out || fwrite(buf,1,len,out)!=len || fclose(out)) exit(4);
}

static void emit(const char *path, cJSON *value) {
    char *json=cJSON_PrintUnformatted(value);
    if (!json) exit(5);
    save(path,json,strlen(json));
    cJSON_free(json);
    cJSON_Delete(value);
}

/* Both the default API and the desktop's consuming path must be safe to
 * use after freeing the parsed input. Check identity as well as content. */
static cJSON *frames(cJSON *p, int i) {
    if (i==0) p=cJSON_GetObjectItemCaseSensitive(p,"intro");
    return cJSON_GetObjectItemCaseSensitive(p,i==0?"frames":i==1?"shutdownFrames":"screensaverFrames");
}

static cJSON *normalize(cJSON *parsed, int take) {
    cJSON *head[3]={0};
    for (int i=0;i<3;++i) {
        cJSON *seq=frames(parsed,i);
        if (seq) head[i]=seq->child;
    }
    char error[256];
    cJSON *normal=take ? sd_take_project(parsed,error) : sd_normalize(parsed,error);
    for (int i=0;i<3;++i) {
        cJSON *source=frames(parsed,i), *dest=frames(normal,i);
        if (!head[i]) continue;
        if (source->child!=((take && normal)?NULL:head[i])) exit(11);
        if (normal && (!dest || (dest->child==head[i])!=take)) exit(12);
    }
    if (!normal && !*error) exit(13);
    return normal;
}

/* Exercise both independent frame-directory limits without putting a
 * half-gigabyte fixture in the repository. Reuse test bitmaps as input,
 * but require every position and every byte in the serialized request. */
static void frame_limits(void) {
    const unsigned limit=65535-240;
    static char bits[3][4097];
    for (unsigned i=0;i<3;++i) {
        memset(bits[i],'1',4096);
        bits[i][i*2047]='0';
    }
    cJSON *raw=sd_defaults(), *intro=cJSON_AddObjectToObject(raw,"intro");
    cJSON *boot=cJSON_AddArrayToObject(intro,"frames");
    cJSON *end=cJSON_AddArrayToObject(raw,"shutdownFrames");
    cJSON *saver=cJSON_AddArrayToObject(raw,"screensaverFrames");
    if (!cJSON_AddTrueToObject(intro,"replace")) exit(14);
    for (unsigned i=0;i<limit;++i) {
        if (!cJSON_AddItemToArray(i<limit-2?boot:end,cJSON_CreateStringReference(bits[i%3])) ||
            !cJSON_AddItemToArray(saver,cJSON_CreateStringReference(bits[0]))) exit(15);
    }
    /* A count overflow must never consume valid frame lists. */
    if (!cJSON_AddItemToArray(end,cJSON_CreateStringReference(bits[0])) || normalize(raw,1)) exit(16);
    cJSON_DeleteItemFromArray(end,2);
    if (!cJSON_AddItemToArray(saver,cJSON_CreateStringReference(bits[0])) || normalize(raw,1)) exit(17);
    cJSON_DeleteItemFromArray(saver,(int)limit);
    cJSON *normal=normalize(raw,1);
    cJSON_Delete(raw);
    if (!normal || (unsigned)cJSON_GetArraySize(frames(normal,2))!=limit) exit(18);
    /* Off in Functions means keep every saver frame in the project, but
     * exclude them all from the firmware build. */
    uint8_t *request=NULL;
    size_t n=0;
    if (sd_request(normal,&request,&n)) exit(19);
    cJSON_Delete(normal);
    const uint8_t *art=request+sizeof(SDProject);
    if (n!=sizeof(SDProject)+28+limit*4096u || sd_u32(art+8)!=limit-2 ||
        sd_u32(art+12)!=2 || sd_u32(art+16)!=0) exit(20);
    for (unsigned i=0;i<limit;++i)
        if (memcmp(art+28+4096u*i,bits[i%3],4096)) exit(21);
    free(request);
    puts("limits");
    fflush(stdout);
}

int main(int argc, char **argv) {
    if (argc!=2) return 6;
    size_t size;
    char *stock=load(argv[1],&size);
    if (!sd_init_project((uint8_t *)stock,size)) return 7;
    emit("default.json",sd_defaults());
    emit("saver.json",sd_saver_defaults());
    cJSON *assets=cJSON_CreateArray();
    for (int i=0; i<245; ++i)
        if (!cJSON_AddItemToArray(assets,sd_asset(i,1))) return 8;
    emit("assets.json",assets);
    if (sd_asset(245,0)) return 9;
    puts("ready");
    fflush(stdout);
    int operation;
    while ((operation=getchar())!=EOF) {
        if (operation=='L') { frame_limits(); continue; }
        char *json=load("in.json",&size);
        cJSON *parsed=cJSON_ParseWithLengthOpts(json,size+1,NULL,1);
        free(json);
        if (!parsed) return 10;
        cJSON *normal=normalize(parsed,operation=='t');
        cJSON_Delete(parsed);
        if (!normal) puts("invalid");
        else {
            uint8_t *bytes=NULL;
            const char *message=sd_request(normal,&bytes,&size);
            emit("out.json",normal);
            if (message) puts("unassigned");
            else {
                save("out.sdc",bytes,size);
                free(bytes);
                puts("ok");
            }
        }
        fflush(stdout);
    }
    free(stock);
    return 0;
}
