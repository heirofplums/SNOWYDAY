/* Local desktop API. The renderer supplies JSON projects, never file paths.
 * Compilation and ARM execution run in a separate, time-limited process. */
#define WIN32_LEAN_AND_MEAN
#include <winsock2.h>
#include <windows.h>
#include <bcrypt.h>
#include <process.h>
#include <stdint.h>
#include <stdio.h>
#include <stdarg.h>
#include <stdlib.h>
#include <wchar.h>
#include "studio.h"
#include "vendor/cJSON.h"
#include "project.h"
#include "usb.h"

#define MAX_BODY (3000000u + 2u * (65535u-240u) * 4112u)
#define PATH_N 2048
#define GET(obj,key) cJSON_GetObjectItemCaseSensitive((obj),(key))
#define ADD cJSON_AddItemToObject
#define STR cJSON_AddStringToObject
#define NUM cJSON_AddNumberToObject

static wchar_t stock_path[PATH_N], web[PATH_N], data_dir[PATH_N], output_dir[PATH_N], executable[PATH_N];
static uint8_t *stock;
static char host[48], origin[64], token[65];
static volatile LONG active, quitting, build_busy, uploading, mutating;
static SRWLOCK json_lock=SRWLOCK_INIT, save_lock=SRWLOCK_INIT, jobs_lock=SRWLOCK_INIT;
static SRWLOCK close_lock=SRWLOCK_INIT;
static HANDLE stopped;
static int save_blocked;
static int desktop;

typedef struct Job {
    struct Job *next;
    char id[24], message[384], image_hash[65], boot_hash[65], settings_hash[65];
    wchar_t folder[PATH_N];
    cJSON *project, *manifest;
    uint8_t *request;
    size_t request_size;
    int progress;
} Job;
static Job *jobs;

static const char *strval(const cJSON *obj, const char *name) {
    const char *s=cJSON_GetStringValue(GET(obj,name));
    return s?s:"";
}

static int join(wchar_t *out,const wchar_t *dir,const wchar_t *name) {
    if(wcslen(dir)+wcslen(name)+2>=PATH_N) return 0;
    wcscpy(out,dir); wcscat(out,L"\\"); wcscat(out,name);
    return 1;
}

static int mkdirs(const wchar_t *path) {
    DWORD attr=GetFileAttributesW(path);
    if(attr!=INVALID_FILE_ATTRIBUTES) return (attr&FILE_ATTRIBUTE_DIRECTORY)!=0;
    if(wcslen(path)>=PATH_N) return 0;
    wchar_t tmp[PATH_N]; wcscpy(tmp,path);
    wchar_t *end=wcsrchr(tmp,L'\\');
    if(end && end>tmp+2){ *end=0; if(!mkdirs(tmp)) return 0; }
    return CreateDirectoryW(path,NULL)||GetLastError()==ERROR_ALREADY_EXISTS;
}

static uint8_t *read_at(const wchar_t *dir,const wchar_t *file,DWORD limit,size_t *len){
    wchar_t path[PATH_N];
    if(!join(path,dir,file)) return NULL;
    HANDLE f=CreateFileW(path,GENERIC_READ,FILE_SHARE_READ|FILE_SHARE_DELETE,NULL,OPEN_EXISTING,FILE_FLAG_SEQUENTIAL_SCAN,NULL);
    if(f==INVALID_HANDLE_VALUE) return NULL;
    LARGE_INTEGER sz; DWORD n;
    uint8_t *bytes=NULL;
    if(GetFileSizeEx(f,&sz)&&sz.QuadPart>=0&&sz.QuadPart<=limit){
        bytes=malloc(1+(size_t)sz.QuadPart);
        if(bytes && ReadFile(f,bytes,(DWORD)sz.QuadPart,&n,NULL) && n==sz.QuadPart){
            *len=n; bytes[n]=0;
        }else{free(bytes);bytes=NULL;}
    }
    CloseHandle(f);
    return bytes;
}

static int random_hex(char *out,unsigned count) {
    uint8_t r[32]; const char *hex="0123456789abcdef";
    if(count>32||BCryptGenRandom(NULL,r,count,BCRYPT_USE_SYSTEM_PREFERRED_RNG)!=0) return 0;
    for(unsigned i=0;i<count;i++){out[i*2]=hex[r[i]>>4];out[i*2+1]=hex[r[i]&15];}
    out[count*2]=0; return 1;
}

static int write_at(const wchar_t *dir,const wchar_t *name,const void *bytes,size_t size,int replace) {
    wchar_t path[PATH_N],temp[PATH_N],suffix[48]; char randstr[17];
    if(size>MAX_BODY||!random_hex(randstr,8)||!join(path,dir,name)) return 0;
    swprintf(suffix,48,L".sd-%hs.tmp",randstr);
    if(!join(temp,dir,suffix)) return 0;
    HANDLE f=CreateFileW(temp,GENERIC_WRITE,0,NULL,CREATE_NEW,FILE_ATTRIBUTE_NORMAL,NULL);
    if(f==INVALID_HANDLE_VALUE) return 0;
    DWORD n;
    int ok=WriteFile(f,bytes,(DWORD)size,&n,NULL)&&n==size&&FlushFileBuffers(f);
    CloseHandle(f);
    if(ok) ok=MoveFileExW(temp,path,MOVEFILE_WRITE_THROUGH|(replace?MOVEFILE_REPLACE_EXISTING:0));
    if(!ok) DeleteFileW(temp);
    return ok;
}

static int save_json(const wchar_t *dir,const wchar_t *name,const cJSON *obj,int replace) {
    char *str=replace?cJSON_PrintUnformatted(obj):cJSON_Print(obj);
    if(!str) return 0;
    int ok=write_at(dir,name,str,strlen(str),replace);
    cJSON_free(str);return ok;
}

/* Only parse complete UTF-8 documents. The parser stores its last error globally. */
static cJSON *parse_json(const char *body,size_t n) {
    if(!body||!n||memchr(body,0,n)||!MultiByteToWideChar(CP_UTF8,MB_ERR_INVALID_CHARS,body,(int)n,NULL,0)) return NULL;
    for(size_t i=0;i+5<n;i++) if(body[i]=='\\'){
        if(!memcmp(body+i,"\\u0000",6))return NULL;
        ++i;
    }
    AcquireSRWLockExclusive(&json_lock);
    cJSON *doc=cJSON_ParseWithLengthOpts(body,n+1,NULL,1);
    ReleaseSRWLockExclusive(&json_lock);
    if(!cJSON_IsObject(doc)){cJSON_Delete(doc);return NULL;}
    return doc;
}
static cJSON *load_json(const wchar_t *dir,const wchar_t *name) {
    size_t size=0;
    uint8_t *raw=read_at(dir,name,MAX_BODY,&size);
    cJSON *result=parse_json((char*)raw,size);
    free(raw); return result;
}

static cJSON *state(void) {
    cJSON *root=cJSON_CreateObject(),*project=NULL,*assets=cJSON_CreateArray();
    char error[256]={0};
    AcquireSRWLockExclusive(&save_lock);
    cJSON *saved=load_json(data_dir,L"project.json");
    if(saved) project=sd_take_project(saved,error);
    cJSON_Delete(saved);
    if(!project){
        /* If a previous version saved a project we cannot read, the renderer
         * still flushes on close. Preserve the exact file before that happens. */
        wchar_t path[PATH_N],backup[PATH_N],name[64];
        char suffix[17];
        save_blocked=1;
        if(join(path,data_dir,L"project.json")){
            if(GetFileAttributesW(path)==INVALID_FILE_ATTRIBUTES){
                save_blocked=GetLastError()!=ERROR_FILE_NOT_FOUND;
            }else if(random_hex(suffix,8)){
                swprintf(name,64,L"recovered-%hs.snowyday",suffix);
                if(join(backup,data_dir,name)&&CopyFileW(path,backup,TRUE)){
                    fwprintf(stderr,L"Saved unreadable project as %ls\n",backup);
                    save_blocked=0;
                }
            }
        }
        project=sd_defaults();
    }else save_blocked=0;
    ReleaseSRWLockExclusive(&save_lock);
    cJSON *defaults=sd_defaults();
    STR(root,"shuffleIcon",strval(defaults,"shuffleIcon")); cJSON_Delete(defaults);
    STR(root,"token",token);
    ADD(root,"project",project); ADD(root,"assets",assets);
    ADD(root,"screensaverDefault",sd_saver_defaults());
    cJSON_AddBoolToObject(root,"desktop",desktop);
    cJSON_AddFalseToObject(root,"dualPowerTest");
    cJSON_AddFalseToObject(root,"powerControls");
    for(int i=0;i<245;i++){
        cJSON *asset=sd_asset(i,0);
        if(!asset){cJSON_Delete(root);return NULL;}
        cJSON_AddItemToArray(assets,asset);
    }
    return root;
}

static uint64_t date_value(const char *text){
    SYSTEMTIME t={0}; FILETIME ft;
    if(!text || strlen(text)!=8 || strspn(text,"0123456789")!=8)return 0;
    unsigned long n=strtoul(text,NULL,10);
    t.wYear=(WORD)(n/10000);t.wMonth=(WORD)(n/100%100);t.wDay=(WORD)(n%100);
    if(!SystemTimeToFileTime(&t,&ft))return 0;
    return ((uint64_t)ft.dwHighDateTime<<32)|ft.dwLowDateTime;
}
static uint64_t last_date(const wchar_t *dir) {
    size_t len=0;
    char *s=(char*)read_at(dir,L"updater-date.txt",32,&len);
    if(!s)return 0;
    while(len && (s[len-1]=='\r'||s[len-1]=='\n'))s[--len]=0;
    uint64_t n=date_value(s);free(s);return n;
}
/* Older portable builds kept their updater sequence in per-build manifests.
 * Only read named metadata. Never import a build into the current session. */
static uint64_t manifest_date(const wchar_t *root) {
    wchar_t pattern[PATH_N],folder[PATH_N];
    if(!join(pattern,root,L"*"))return 0;
    WIN32_FIND_DATAW item;
    HANDLE search=FindFirstFileW(pattern,&item);
    if(search==INVALID_HANDLE_VALUE)return 0;
    uint64_t newest=0;
    do {
        if(!(item.dwFileAttributes&FILE_ATTRIBUTE_DIRECTORY)||
           (item.dwFileAttributes&FILE_ATTRIBUTE_REPARSE_POINT)||item.cFileName[0]==L'.'||
           !join(folder,root,item.cFileName))continue;
        size_t n=0;
        uint8_t *bytes=read_at(folder,L"manifest.json",1024*1024,&n);
        if(!bytes)continue;
        cJSON *metadata=parse_json((char *)bytes,n);
        free(bytes);
        if(!metadata)continue;
        uint64_t update=date_value(strval(metadata,"updaterDate"));
        uint64_t rollback=date_value(strval(metadata,"rollbackDate"));
        if(update>newest)newest=update;
        if(rollback>newest)newest=rollback;
        cJSON_Delete(metadata);
    }while(FindNextFileW(search,&item));
    FindClose(search);
    return newest;
}
static int next_date(char out[9]) {
    uint64_t n=date_value("20261210"),other=last_date(data_dir);
    if(other>n)n=other;
    char bcd[9]; snprintf(bcd,sizeof bcd,"%02x%02x%02x%02x",stock[1],stock[0],stock[3],stock[2]);
    other=date_value(bcd); if(other>n)n=other;
    wchar_t path[PATH_N];
    DWORD len=GetEnvironmentVariableW(L"SNOWYDAY_PREVIOUS_DATA_DIR",path,PATH_N);
    if(len && len<PATH_N){ other=last_date(path); if(other>n)n=other; }
    if(join(path,data_dir,L"..\\Builds")){
        other=manifest_date(path);if(other>n)n=other;
    }
    other=manifest_date(output_dir);if(other>n)n=other;
    n+=864000000000ULL;
    FILETIME ft={(DWORD)n,(DWORD)(n>>32)};
    SYSTEMTIME st;
    return FileTimeToSystemTime(&ft,&st)&&st.wYear<10000&&snprintf(out,9,"%04u%02u%02u",st.wYear,st.wMonth,st.wDay)==8;
}

static void progress(Job *job,int value,const char *msg) {
    AcquireSRWLockExclusive(&jobs_lock);
    job->progress=value;
    snprintf(job->message,sizeof job->message,"%s",msg);
    ReleaseSRWLockExclusive(&jobs_lock);
}
static Job *lookup(const char *id,int ready) {
    AcquireSRWLockShared(&jobs_lock);
    Job *j=jobs;
    for(;j;j=j->next) if(!strcmp(j->id,id))break;
    if(ready && j && j->progress!=100) j=NULL;
    ReleaseSRWLockShared(&jobs_lock);
    return j;
}
static cJSON *job_state(const Job *j){
    cJSON *o=cJSON_CreateObject();
    AcquireSRWLockShared(&jobs_lock);
    STR(o,"id",j->id);STR(o,"message",j->message);
    STR(o,"status",j->progress==100?"ready":j->progress<0?"failed":"building");
    NUM(o,"progress",j->progress<0?0:j->progress);
    if(j->progress==100)ADD(o,"manifest",cJSON_Duplicate(j->manifest,1));
    ReleaseSRWLockShared(&jobs_lock);
    return o;
}

static int launch_compiler(const Job *j,const char *date,char *err,size_t cap) {
    SECURITY_ATTRIBUTES sa={sizeof sa,NULL,TRUE};
    wchar_t cmd[PATH_N*4],output[PATH_N];
    if(!join(output,j->folder,L"result.json"))return 0;
    HANDLE report=CreateFileW(output,GENERIC_WRITE,0,&sa,CREATE_NEW,FILE_ATTRIBUTE_NORMAL,NULL);
    if(report==INVALID_HANDLE_VALUE)return 0;
    wchar_t error_path[PATH_N];join(error_path,j->folder,L"compile-error.txt");
    HANDLE errors=CreateFileW(error_path,GENERIC_WRITE,0,&sa,CREATE_NEW,FILE_ATTRIBUTE_NORMAL,NULL);
    if(errors==INVALID_HANDLE_VALUE){CloseHandle(report);return 0;}
    STARTUPINFOW si={0};PROCESS_INFORMATION pi={0};
    si.cb=sizeof si;si.dwFlags=STARTF_USESTDHANDLES;
    si.hStdOutput=report;si.hStdError=errors;si.hStdInput=NULL;
    swprintf(cmd,PATH_N*4,L"\"%ls\" certify \"%ls\" request.sdc %hs",executable,stock_path,date);
    int ok=CreateProcessW(executable,cmd,NULL,NULL,TRUE,CREATE_NO_WINDOW,NULL,j->folder,&si,&pi);
    CloseHandle(report);CloseHandle(errors);
    if(!ok)return 0;
    DWORD status=0;
    if(WaitForSingleObject(pi.hProcess,180000)!=WAIT_OBJECT_0){
        TerminateProcess(pi.hProcess,1);
        WaitForSingleObject(pi.hProcess,3000);
        snprintf(err,cap,"Firmware validation timed out.");
        ok=0;
    }else if(!GetExitCodeProcess(pi.hProcess,&status)||status){
        size_t len=0;
        char *text=(char*)read_at(j->folder,L"compile-error.txt",65536,&len);
        if(status==EXCEPTION_ILLEGAL_INSTRUCTION)
            snprintf(err,cap,"The compiler encountered an unsupported CPU instruction. Install the latest Windows x64 build of SNOWYDAY.");
        else if(text && len)snprintf(err,cap,"%s",text);
        free(text);ok=0;
    }
    CloseHandle(pi.hProcess);CloseHandle(pi.hThread);
    if(ok) DeleteFileW(error_path);
    return ok;
}

static const wchar_t *const names[]={L"NANOV300.IMG",L"SNOWBOOT.BIN",L"manifest.json",L"TEST-RESULTS.txt"};
static int readback(Job *j,const wchar_t *file,size_t expected,const char *hash) {
    size_t n=0; char actual[65];
    uint8_t *b=read_at(j->folder,file,(DWORD)expected,&n);
    if(!b||n!=expected){free(b);return 0;}
    sd_digest(b,n,actual);free(b);return !strcmp(actual,hash);
}
static int make_manifest(Job *j,cJSON *report,const char *date){
    SYSTEMTIME t;GetSystemTime(&t);
    char when[48];
    snprintf(when,sizeof when,"%04u-%02u-%02uT%02u:%02u:%02uZ",t.wYear,t.wMonth,t.wDay,t.wHour,t.wMinute,t.wSecond);
    const SDProject *p=(const SDProject*)j->request;
    cJSON *m=cJSON_CreateObject(), *raw=j->project;
    if(!m)return 0;
    STR(m,"id",j->id);STR(m,"name",strval(raw,"name"));STR(m,"created",when);STR(m,"updaterDate",date);
    STR(m,"engine","snowyday-core " SD_VERSION);STR(m,"projectHash",j->settings_hash);
    STR(m,"filename","NANOV300.IMG");STR(m,"sha256",j->image_hash);NUM(m,"size",SD_IMAGE_SIZE);
    STR(m,"crc",strval(report,"crc"));char base[65];sd_digest(stock,SD_IMAGE_SIZE,base);STR(m,"sourceSha256",base);
    STR(m,"validation","Native firmware checks and selected ARM behavior tests passed. Hardware unverified.");
    STR(m,"uacLocation",p->uac?"System Settings":"USB DAC");STR(m,"libraryScan",p->stock_library?"Original":"Buffered");
    cJSON_AddBoolToObject(m,"shuffle",p->shuffle);
    NUM(m,"screensaverFrameCount",sd_u32(j->request+sizeof(*p)+16));
    const cJSON *fps=GET(GET(raw,"animationFps"),"screensaver");
    NUM(m,"screensaverFps",fps?fps->valuedouble:20);
    const char *keys[]={"features","configuration","autoRefresh","refreshSource","powerSaving","screensaver",
        "screensaverBrightness","wideMenus","gaplessPlayback","trimSilence","powerPress","powerDouble","screenSoftlock","shutdownControl"};
    for(unsigned k=0;k<sizeof keys/sizeof *keys;k++){
        if(k>=10&&!p->custom){STR(m,keys[k],"ORIGINAL");continue;}
        cJSON *src=GET(raw,keys[k]);ADD(m,keys[k],src?cJSON_Duplicate(src,1):cJSON_CreateNull());
    }
    if(p->custom && p->shutdown){
        cJSON *b=GET(GET(m,"configuration"),"bindings"), *env;
        const char *slot=p->shutdown==1?"hold":p->shutdown==2?"down_hold":"up_hold";
        cJSON_ArrayForEach(env,GET(b,p->shutdown==1?"select":"rocker")){
            cJSON *a=GET(env,slot);if(a)cJSON_SetValuestring(a,"SHUTDOWN");
        }
    }
    cJSON *a=cJSON_AddArrayToObject(m,"assets"),*elem;
    cJSON_ArrayForEach(elem,GET(raw,"assets")) cJSON_AddItemToArray(a,cJSON_CreateString(elem->string));
    if(j->boot_hash[0]){
        unsigned frames=(unsigned)GET(report,"frames")->valueint;
        cJSON *boot=cJSON_AddObjectToObject(m,"externalBoot");
        STR(boot,"file","SNOWBOOT.BIN");STR(boot,"sha256",j->boot_hash);
        NUM(boot,"frames",frames);NUM(boot,"bytes",(frames+1u)*512u);
    }
    int ok=save_json(j->folder,names[2],m,0);
    if(ok) j->manifest=m; else cJSON_Delete(m);
    return ok;
}

static unsigned __stdcall build_thread(void *arg) {
    Job *j=arg;
    char err[384]="Unable to create a private build folder.",date[9];
    wchar_t request_path[PATH_N],from[PATH_N],to[PATH_N];
    int ok=0; cJSON *r=NULL;
    progress(j,15,"Checking firmware and project");
    if(!mkdirs(output_dir)||!CreateDirectoryW(j->folder,NULL)||
       !join(request_path,j->folder,L"request.sdc")||!next_date(date)||
       !save_json(j->folder,L"project.json",j->project,0)||
       !write_at(j->folder,L"request.sdc",j->request,j->request_size,0)) goto done;
    progress(j,45,"Compiling firmware and testing player behavior");
    strcpy(err,"The native firmware checks did not complete.");
    int ran=launch_compiler(j,date,err,sizeof err);
    DeleteFileW(request_path);
    if(!ran) goto done;
    progress(j,90,"Verifying the firmware and animation files");
    r=load_json(j->folder,L"result.json");
    strcpy(err,"Firmware readback failed. Generate again.");
    cJSON *f=GET(r,"frames");
    if(strcmp(strval(r,"requestSha256"),j->settings_hash)||!cJSON_IsNumber(f)||f->valueint<0||f->valueint>65535||strlen(strval(r,"sha256"))!=64)goto done;
    strcpy(j->image_hash,strval(r,"sha256"));
    if(!readback(j,L"candidate.bin",SD_IMAGE_SIZE,j->image_hash))goto done;
    if(f->valueint){
        if(strlen(strval(r,"bootSha256"))!=64)goto done;
        strcpy(j->boot_hash,strval(r,"bootSha256"));
        if(!readback(j,names[1],512u*(1u+f->valueint),j->boot_hash)) goto done;
    }
    strcpy(err,"Could not publish validated firmware.");
    if(!join(from,j->folder,L"candidate.bin")||!join(to,j->folder,names[0])||
        !make_manifest(j,r,date)||!write_at(data_dir,L"updater-date.txt",date,8,1)||
        !MoveFileExW(from,to,MOVEFILE_WRITE_THROUGH))goto done;
    ok=1;
done:
    cJSON_Delete(r); cJSON_Delete(j->project); j->project=NULL; free(j->request);j->request=NULL;
    progress(j,ok?100:-1,ok?"Firmware generated · tests passed":err);
    InterlockedExchange(&build_busy,0);
    return 0;
}

static int write_socket(SOCKET s,const void *buf,size_t n){
    const char *p=buf;
    while(n){
        int sent=send(s,p,(int)(n<65536?n:65536),0);
        if(sent<=0)return 0;
        n-=(size_t)sent;p+=sent;
    }
    return 1;
}
static void respond(SOCKET s,int status,const char *type,const void *data,size_t n) {
    char hdr[768];
    int count=snprintf(hdr,sizeof hdr,"HTTP/1.1 %d %s\r\nContent-Type: %s\r\nContent-Length: %zu\r\n"
        "Connection: close\r\nCache-Control: no-store\r\nX-Content-Type-Options: nosniff\r\n"
        "Content-Security-Policy: default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
        "img-src 'self' blob: data:; connect-src 'self'; frame-ancestors 'none'; object-src 'none'\r\n\r\n",
        status,status<300?"OK":"Error",type,n);
    if(count>0 && (size_t)count<sizeof hdr && write_socket(s,hdr,(size_t)count))write_socket(s,data,n);
}
static void json(SOCKET s,int status,cJSON *value) {
    char *body=value?cJSON_PrintUnformatted(value):NULL;
    cJSON_Delete(value);
    const char *str=body?body:"{\"error\":\"Unable to prepare response.\"}";
    respond(s,body?status:500,"application/json",str,strlen(str));
    cJSON_free(body);
}
static void error_response(SOCKET s,int status,const char *message) {
    cJSON *o=cJSON_CreateObject();STR(o,"error",message);json(s,status,o);
}
static void send_file(SOCKET s,const wchar_t *dir,const wchar_t *name,const char *mime,const char *sha){
    size_t size=0;uint8_t *buf=read_at(dir,name,32u*1024*1024,&size);
    if(!buf){error_response(s,404,"File unavailable.");return;}
    if(sha){
        char actual[65];sd_digest(buf,size,actual);
        if(strcmp(sha,actual)){free(buf);error_response(s,400,"Build changed after validation. Generate again.");return;}
    }
    respond(s,200,mime,buf,size);free(buf);
}
static void get(SOCKET s,char *url) {
    if(!strcmp(url,"/api/session")){
        cJSON *o=cJSON_CreateObject();STR(o,"token",token);json(s,200,o);return;
    }
    if(!strcmp(url,"/api/state")){json(s,200,state());return;}
    if(!strncmp(url,"/api/assets/",12)){
        const char *id=url+12;
        if(!*id||strlen(id)>3||strspn(id,"0123456789")!=strlen(id)||atoi(id)>=245){
            error_response(s,400,"Unknown bitmap.");return;
        }
        json(s,200,sd_asset((unsigned)atoi(id),1)); return;
    }
    if(!strcmp(url,"/api/devices")){
        cJSON *dev=sd_devices();
        if(!dev){error_response(s,500,"Could not scan USB storage.");return;}
        cJSON *o=cJSON_CreateObject();ADD(o,"devices",dev);json(s,200,o);return;
    }
    if(!strncmp(url,"/api/jobs/",10)){
        Job *j=lookup(url+10,0);
        if(j)json(s,200,job_state(j));else error_response(s,404,"Unknown build.");
        return;
    }
    if(!strncmp(url,"/download/",10)){
        char *file=strchr(url+10,'/');
        if(file){
            *file++=0;
            Job *j=lookup(url+10,1);
            const char *allowed[]={"NANOV300.IMG","SNOWBOOT.BIN","manifest.json","TEST-RESULTS.txt"};
            if(j)for(int i=0;i<4;i++)if(!strcmp(file,allowed[i])&&(i!=1||*j->boot_hash)){
                send_file(s,j->folder,names[i],"application/octet-stream",i==0?j->image_hash:i==1?j->boot_hash:NULL);return;
            }
        }
        error_response(s,404,"Build is unavailable.");return;
    }
    static const struct Asset {const char *url,*mime;const wchar_t *file;} assets[]={
        {"/","text/html; charset=utf-8",L"index.html"},{"/index.html","text/html; charset=utf-8",L"index.html"},
        {"/app.js","text/javascript",L"app.js"},{"/frame-import.js","text/javascript",L"frame-import.js"},
        {"/style.css","text/css",L"style.css"},{"/mark.svg","image/svg+xml",L"mark.svg"},
        {"/project_icon.png","image/png",L"project_icon.png"},{"/upload_icon.png","image/png",L"upload_icon.png"},
        {"/device-buttons.svg","image/svg+xml",L"device-buttons.svg"},{"/device-screen.svg","image/svg+xml",L"device-screen.svg"},
        {"/brand-glyphs.json","application/json",L"brand-glyphs.json"}
    };
    for(size_t i=0;i<sizeof assets/sizeof *assets;i++)if(!strcmp(url,assets[i].url)){
        send_file(s,web,assets[i].file,assets[i].mime,NULL);return;
    }
    error_response(s,404,"Unknown resource.");
}
static void build_request(SOCKET s,cJSON *p,uint8_t *buf,size_t n) {
    if(InterlockedCompareExchange(&build_busy,1,0)){
        free(buf);cJSON_Delete(p);error_response(s,409,"A firmware build is already running.");return;
    }
    SYSTEMTIME t;GetLocalTime(&t);
    char rnd[7]; Job *j=calloc(1,sizeof *j);
    if(!j||!random_hex(rnd,3)){
        free(j);free(buf);cJSON_Delete(p);InterlockedExchange(&build_busy,0);
        error_response(s,500,"Could not allocate build state.");return;
    }
    snprintf(j->id,sizeof j->id,"%04u%02u%02u-%02u%02u%02u-%s",t.wYear,t.wMonth,t.wDay,t.wHour,t.wMinute,t.wSecond,rnd);
    wchar_t id[32];swprintf(id,32,L"%hs",j->id);
    join(j->folder,output_dir,id);
    j->request=buf;j->request_size=n;j->project=p;sd_digest(buf,n,j->settings_hash);
    j->progress=5;strcpy(j->message,"Checking official firmware");
    AcquireSRWLockExclusive(&jobs_lock);
    j->next=jobs;jobs=j;
    ReleaseSRWLockExclusive(&jobs_lock);
    uintptr_t thread=_beginthreadex(NULL,0,build_thread,j,0,NULL);
    if(!thread){
        cJSON_Delete(p);free(buf);j->request=NULL;j->project=NULL;
        progress(j,-1,"Could not start compiler.");InterlockedExchange(&build_busy,0);
    }else CloseHandle((HANDLE)thread);
    cJSON *o=cJSON_CreateObject();STR(o,"id",j->id);json(s,202,o);
}

static void post(SOCKET s,const char *path,cJSON *body) {
    if(!strcmp(path,"/api/shutdown")){
        cJSON *o=cJSON_CreateObject();cJSON_AddTrueToObject(o,"ok");json(s,200,o);
        SetEvent(stopped);return;
    }
    int upload=!strcmp(path,"/api/upload");
    if(upload&&!cJSON_IsTrue(GET(body,"acknowledged"))){
        error_response(s,400,"Confirm the internal USB storage before uploading.");return;
    }
    char err[256]={0};
    cJSON *p=sd_take_project(upload?GET(body,"project"):body,err);
    if(!p){error_response(s,400,*err?err:"Invalid project.");return;}
    if(!strcmp(path,"/api/validate")){json(s,200,p);return;}
    if(!strcmp(path,"/api/project")){
        AcquireSRWLockExclusive(&save_lock);
        int ok=!save_blocked&&save_json(data_dir,L"project.json",p,1);
        ReleaseSRWLockExclusive(&save_lock);
        cJSON_Delete(p);
        if(!ok){error_response(s,500,"Project could not be saved.");return;}
        cJSON *o=cJSON_CreateObject();cJSON_AddTrueToObject(o,"saved");json(s,200,o);return;
    }
    if(!upload && strcmp(path,"/api/build")){cJSON_Delete(p);error_response(s,404,"Unknown action.");return;}
    uint8_t *buf=NULL;size_t n=0;
    const char *error=sd_request(p,&buf,&n);
    if(error){error_response(s,400,error);cJSON_Delete(p);return;}
    if(!upload){build_request(s,p,buf,n);return;}
    cJSON_Delete(p);
    char hash[65];sd_digest(buf,n,hash);free(buf);
    Job *j=lookup(strval(body,"job"),1);
    if(!j||strcmp(hash,j->settings_hash)){error_response(s,400,"Generate and test the current project before uploading.");return;}
    if(InterlockedCompareExchange(&uploading,1,0)){error_response(s,409,"An upload is already running.");return;}
    error=sd_transfer(strval(body,"volume"),j->folder,j->image_hash,j->boot_hash[0]?j->boot_hash:NULL);
    InterlockedExchange(&uploading,0);
    if(error){error_response(s,400,error);return;}
    cJSON *o=cJSON_CreateObject();
    STR(o,"message",j->boot_hash[0]?"SNOWBOOT.BIN and NANOV300.IMG copied and verified. Safely eject, disconnect USB, and restart.":"Copied and verified. Safely eject the player, disconnect USB, then restart to run its updater.");
    json(s,200,o);
}

static int valid_token(const char *value){
    if(!value||strlen(value)!=64)return 0;
    unsigned diff=0;
    for(unsigned i=0;i<64;++i)diff|=(unsigned char)value[i]^(unsigned char)token[i];
    return !diff;
}
static void handle(SOCKET sock) {
    char h[16385],*end=NULL;
    int used=0;
    while(used<16384){
        int n=recv(sock,h+used,16384-used,0);
        if(n<=0)return;
        used+=n;h[used]=0;end=strstr(h,"\r\n\r\n");if(end)break;
    }
    if(!end){error_response(sock,400,"Invalid request headers.");return;}
    *end=0;
    char *line=strstr(h,"\r\n");
    if(!line)return;
    *line=0;line+=2;
    int posting=!strncmp(h,"POST ",5);
    if(!posting&&strncmp(h,"GET ",4)){error_response(sock,405,"Method denied.");return;}
    char *uri=h+(posting?5:4),*space=strchr(uri,' ');
    if(!space||*uri!='/'||strlen(uri)>320)return;
    *space=0;char *query=strchr(uri,'?');if(query)*query=0;
    char *hostname=NULL,*source=NULL,*auth=NULL,*size=NULL;
    while(*line){
        char *next=strstr(line,"\r\n");
        if(next){*next=0;next+=2;}
        char *sep=strchr(line,':');
        if(!sep)return;
        *sep++=0;while(*sep==' '||*sep=='\t')++sep;
        char **key=NULL;
        if(!_stricmp(line,"Host"))key=&hostname;
        else if(!_stricmp(line,"Origin"))key=&source;
        else if(!_stricmp(line,"X-Snowyday-Token"))key=&auth;
        else if(!_stricmp(line,"Content-Length"))key=&size;
        else if(!_stricmp(line,"Transfer-Encoding")){error_response(sock,400,"Content length required.");return;}
        if(key){if(*key)return;*key=sep;}
        if(!next)break;
        line=next;
    }
    if(!hostname||strcmp(hostname,host)||(source&&strcmp(source,origin))||(posting&&!valid_token(auth))){
        error_response(sock,403,"Invalid local session.");return;
    }
    if(!posting){get(sock,uri);return;}
    if(!size||!*size||strspn(size,"0123456789")!=strlen(size)){error_response(sock,400,"Invalid request size.");return;}
    unsigned long length=strtoul(size,NULL,10);
    if(!length||length>MAX_BODY){error_response(sock,413,"Project size exceeds the firmware limit.");return;}
    size_t received=used-(size_t)(end+4-h);
    if(received>length)return;
    char *body=malloc((size_t)length+1);
    if(!body){error_response(sock,503,"Insufficient memory.");return;}
    memcpy(body,end+4,received);
    while(received<length){
        int n=recv(sock,body+received,(int)(length-received),0);
        if(n<=0){free(body);return;}
        received+=(size_t)n;
    }
    body[length]=0;
    cJSON *doc=parse_json(body,length);
    free(body);
    if(!doc){error_response(sock,400,"Invalid project data.");return;}
    /* Reserve shutdown and block new writes in one operation. Never wait on
     * a network response or USB copy with this gate held. */
    int closing=!strcmp(uri,"/api/shutdown");
    AcquireSRWLockExclusive(&close_lock);
    int admit=!quitting && (!closing || (!mutating && !build_busy && !uploading));
    if(admit){
        if(closing)InterlockedExchange(&quitting,1);
        else InterlockedIncrement(&mutating);
    }
    ReleaseSRWLockExclusive(&close_lock);
    if(admit){
        post(sock,uri,doc);
        if(!closing)InterlockedDecrement(&mutating);
    }else error_response(sock,409,"A local operation is still running.");
    cJSON_Delete(doc);
}
static unsigned __stdcall client(void *param){
    SOCKET socket=(SOCKET)(uintptr_t)param;
    DWORD timeout=15000;
    setsockopt(socket,SOL_SOCKET,SO_RCVTIMEO,(const char*)&timeout,sizeof timeout);
    setsockopt(socket,SOL_SOCKET,SO_SNDTIMEO,(const char*)&timeout,sizeof timeout);
    handle(socket);shutdown(socket,SD_SEND);closesocket(socket);
    InterlockedDecrement(&active);
    return 0;
}
static int configuration(const wchar_t *name,wchar_t *dst) {
    wchar_t src[PATH_N];
    DWORD length=GetEnvironmentVariableW(name,src,PATH_N);
    if(!length||length>=PATH_N||wcschr(src,L'"'))return 0;
    length=GetFullPathNameW(src,PATH_N,dst,NULL);
    return length>0 && length<PATH_N-160;
}
int sd_serve(void){
    DWORD len=GetModuleFileNameW(NULL,executable,PATH_N);
    if(!len||len>=PATH_N||!configuration(L"SNOWYDAY_V3_IMAGE",stock_path)||
       !configuration(L"SNOWYDAY_WEB",web)||!configuration(L"SNOWYDAY_DATA_DIR",data_dir)||
       !configuration(L"SNOWYDAY_OUTPUT_DIR",output_dir)||!mkdirs(data_dir)||!mkdirs(output_dir)){
        fputs("Invalid editor directories.\n",stderr);return 2;
    }
    desktop=_wgetenv(L"SNOWYDAY_DESKTOP")!=NULL;
    stock=sd_stock(stock_path);
    if(!sd_init_project(stock,SD_IMAGE_SIZE)||!random_hex(token,32))return 3;
    WSADATA ws;
    if(WSAStartup(MAKEWORD(2,2),&ws))return 4;
    SOCKET listenfd=socket(AF_INET,SOCK_STREAM,IPPROTO_TCP);
    if(listenfd==INVALID_SOCKET)return 4;
    int exclusive=1;
    setsockopt(listenfd,SOL_SOCKET,SO_EXCLUSIVEADDRUSE,(const char*)&exclusive,sizeof exclusive);
    struct sockaddr_in addr={0};int size=sizeof addr;
    addr.sin_family=AF_INET;addr.sin_addr.s_addr=htonl(INADDR_LOOPBACK);
    if(!desktop)addr.sin_port=htons(8766);
    if(bind(listenfd,(struct sockaddr*)&addr,sizeof addr)||listen(listenfd,48)||
       getsockname(listenfd,(struct sockaddr*)&addr,&size))return 4;
    WSAEVENT available=WSACreateEvent();
    stopped=CreateEventW(NULL,TRUE,FALSE,NULL);
    HANDLE events[]={stopped,available};
    if(!stopped||WSAEventSelect(listenfd,available,FD_ACCEPT))return 4;
    snprintf(host,sizeof host,"127.0.0.1:%u",ntohs(addr.sin_port));
    snprintf(origin,sizeof origin,"http://%s",host);
    printf("SNOWYDAY %s\n",origin);fflush(stdout);
    for(;;){
        if(WaitForMultipleObjects(2,events,FALSE,INFINITE)!=WAIT_OBJECT_0+1)break;
        WSANETWORKEVENTS net;
        if(WSAEnumNetworkEvents(listenfd,available,&net))break;
        SOCKET c=accept(listenfd,NULL,NULL);
        if(c==INVALID_SOCKET)continue;
        u_long blocking=0;WSAEventSelect(c,NULL,0);ioctlsocket(c,FIONBIO,&blocking);
        if(InterlockedIncrement(&active)>32){InterlockedDecrement(&active);closesocket(c);continue;}
        uintptr_t t=_beginthreadex(NULL,0,client,(void*)(uintptr_t)c,0,NULL);
        if(!t){closesocket(c);InterlockedDecrement(&active);}
        else CloseHandle((HANDLE)t);
    }
    closesocket(listenfd);
    for(unsigned i=0;i<40 && active;i++)Sleep(10);
    WSACloseEvent(available);CloseHandle(stopped);
    return 0;
}
