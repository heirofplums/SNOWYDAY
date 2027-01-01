/* Schema 1 project reader and SDC2 serializer for the native studio.
 * No template JSON or project file can select an address in firmware. */
#include "project.h"
#include "engine.h"
#include <math.h>
#include <stdio.h>
#include <stdlib.h>

enum { ASSETS = 245, FRAME_BITS = 4096, MAX_FRAMES = 65535 - 240 };
static ArtDescriptor inventory[ASSETS];
static const uint8_t *base_image;

int sd_init_project(const uint8_t *stock, size_t size) {
    if (!stock || size != SD_IMAGE_SIZE || !art_inventory(stock, size, inventory)) return 0;
    base_image = stock;
    return 1;
}

cJSON *sd_asset(unsigned index, int with_pixels) {
    static const char *const menus[] = {
        "File Browser", "Media Library", "Music Playback", "Music Settings", "System Settings"
    };
    if (!base_image || index >= ASSETS) return NULL;
    const ArtDescriptor *d = inventory + index;
    char name[48];
    if (index >= 240) snprintf(name, sizeof(name), "%s", menus[index-240]);
    else if (index >= 204) snprintf(name, sizeof(name), "Boot frame %02u", index-203);
    else if (index >= 167) snprintf(name, sizeof(name), "Heart sequence %02u", index-166);
    else if (index == 0) snprintf(name, sizeof(name), "SNOWSKY wordmark");
    else if (index == 1) snprintf(name, sizeof(name), "Shutdown \xc2\xb7 SEE YOU!");
    else snprintf(name, sizeof(name), "Bitmap %03u", index);
    cJSON *a = cJSON_CreateObject();
    if (!a || !cJSON_AddNumberToObject(a, "id", index) ||
        !cJSON_AddNumberToObject(a, "width", d->width) ||
        !cJSON_AddNumberToObject(a, "height", d->height) ||
        !cJSON_AddStringToObject(a, "name", name)) goto failed;
    if (index >= 240 && (!cJSON_AddStringToObject(a, "format", "page1") ||
                         !cJSON_AddStringToObject(a, "category", "menu"))) goto failed;
    if (with_pixels) {
        if (!cJSON_AddNumberToObject(a, "offset", d->offset) ||
            !cJSON_AddNumberToObject(a, "size", d->size)) goto failed;
        const uint8_t *src = base_image + d->offset;
        size_t n = (size_t)d->width * d->height;
        char *bits = malloc(n+1);
        if (!bits) goto failed;
        for (size_t k = 0; k < n; k++) {
            if (index >= 240)
                bits[k] = (src[k/160*20 + k%20] & (1u << (k/20%8))) ? '0' : '1';
            else
                bits[k] = sd_u16(src + 2*k) == 0xffff ? '1' : '0';
        }
        bits[n] = 0;
        cJSON *added = cJSON_AddStringToObject(a, "pixels", bits);
        free(bits);
        if (!added) goto failed;
    }
    return a;
failed:
    cJSON_Delete(a);
    return NULL;
}

/* Keep only the 7x57 master. Render the 84 frames directly at display size
 * using the editor's 4x4 fade ranks, including both end pauses. */
static const char wordmark[][58] = {
    "..#####..##...#...###..##....###....####...###..##....##.",
    ".###...#.###..##.##..#.##...####...###..#.###.#.##...#...",
    ".####.....##..####...#.#....##.##..#.#..####...#.##.##...",
    "...####...#.#..###...###.##.#...#.##.#..####..##..#.##...",
    ".....###.##.##.###...###.####...###..#..##.#.###..###....",
    ".##...#####.####.#..##.##.##...###..##.##.###.##.##......",
    "..#####.##...###..###..##.##..###...####..##...#.##......"
};

static int append(cJSON *array, cJSON *item) {
    if (item && cJSON_AddItemToArray(array, item)) return 1;
    cJSON_Delete(item);
    return 0;
}

cJSON *sd_saver_defaults(void) {
    static const uint8_t ranks[4][4] = {{0,8,2,10},{12,4,14,6},{3,11,1,9},{15,7,13,5}};
    cJSON *frames = cJSON_CreateArray();
    if (!frames) return NULL;
    char bits[FRAME_BITS + 1];
    memset(bits, '1', FRAME_BITS);
    bits[FRAME_BITS] = 0;
    for (int i = 0; i < 84; ++i) {
        int t = i < 42 ? i : 83 - i;
        int level = t < 7 ? 0 : t >= 37 ? 16 : ((t-7)*16+14)/29;
        for (int y = 0; y < 14; ++y) {
            for (int x = 0; x < 114; ++x) {
                if (wordmark[y/2][x/2] != '#') continue;
                int col = x+7, row = y+9;
                bits[row*128+col] = ranks[row%4][col%4] < level ? '0' : '1';
            }
        }
        if (!append(frames, cJSON_CreateString(bits))) {
            cJSON_Delete(frames);
            return NULL;
        }
    }
    return frames;
}

static const char *const envs[] = {"menu","playback","scroll","confirm",NULL};
static const char *const controls[] = {"select","rocker","knob",NULL};
static const char *const gestures[][7] = {
    {"press","double","hold",NULL},
    {"up_press","up_double","up_hold","down_press","down_double","down_hold",NULL},
    {"counterclockwise","clockwise",NULL}
};
static const char *const shutdown_keys[] = {"knob", "select", "left", "right", "none", NULL};
static const char *const lock_modes[] = {"standard", "selected", "wake", NULL};
static const char *const animations[] = {"boot", "shutdown", "screensaver", NULL};
static const char *const power_options[] = {"decoderClocks","idleSleep","wheelPolling",NULL};
static const char *const features[] = {"controls","memory","hideFavorites","volumeDirection","shortLabel",NULL};
static const char *const effects[] = {
    "Fade in", "Fade out", "Slide from left", "Slide from right", "Slide from top",
    "Slide from bottom", "Wipe right", "Wipe down", "Zoom in", NULL
};

/* Distinguish relative list motion (16/17) and numeric adjustment (18/19)
 * from the raw option events (3/4). 0xff asks for the normal control action. */
static int wire(const cJSON *action) {
    static const struct { const char *text; uint8_t code; } map[] = {
        {"NONE",0}, {"SELECT",1}, {"CONFIRM",1}, {"BACK",2},
        {"PREVIOUS OPTION",3}, {"NEXT OPTION",4}, {"PLAY / PAUSE",5},
        {"REPEAT MODE",6}, {"PREVIOUS TRACK",7}, {"NEXT TRACK",8},
        {"VOLUME +",9}, {"VOLUME \xe2\x88\x92",10}, {"ADD TO FAVORITE",14},
        {"SCREEN ON / OFF",15}, {"PREVIOUS ITEM",16}, {"NEXT ITEM",17},
        {"DECREASE",18}, {"INCREASE",19}, {"DEFAULT",255}
    };
    if (!cJSON_IsString(action)) return -1;
    for (size_t i = 0; i < sizeof(map)/sizeof(map[0]); ++i)
        if (strcmp(action->valuestring, map[i].text) == 0) return map[i].code;
    return -1;
}

static cJSON *get(const cJSON *object, const char *key) {
    return cJSON_GetObjectItemCaseSensitive(object, key);
}

static int on(const cJSON *object, const char *key) {
    return cJSON_IsTrue(get(object,key));
}

static int is(const cJSON *value, const char *text) {
    return cJSON_IsString(value) && strcmp(value->valuestring, text) == 0;
}

static int choice(const cJSON *value, const char *const *options) {
    for (int i=0; options[i]; ++i)
        if (is(value, options[i])) return i;
    return -1;
}

static int put(cJSON *object, const char *key, cJSON *owned) {
    if (!owned) return 0;
    if (get(object,key) ? cJSON_ReplaceItemInObjectCaseSensitive(object,key,owned)
                        : cJSON_AddItemToObject(object,key,owned)) return 1;
    cJSON_Delete(owned);
    return 0;
}

static int replace_flag(cJSON *array, int index, int value) {
    cJSON *flag = cJSON_CreateBool(value);
    if (flag && cJSON_ReplaceItemInArray(array,index,flag)) return 1;
    cJSON_Delete(flag);
    return 0;
}

cJSON *sd_defaults(void) {
    static const char icon[][21] = {
        "....................", "....................", "...............#....", "...............##...",
        "...#####....######..", "...######..######...", ".......######..#....", "........####........",
        ".........##.........", "........####...#....", ".......######..##...", "...######..#######..",
        "...#####....#####...", "...............#....", "....................", "...................."
    };
    char bits[321];
    for (int i=0; i<320; ++i) bits[i] = icon[i/20][i%20] == '#' ? '0' : '1';
    bits[320] = 0;
    cJSON *p = cJSON_CreateObject();
    if (!p || !cJSON_AddNumberToObject(p,"schema",1) ||
        !cJSON_AddStringToObject(p,"name","MY ECHO NANO") ||
        !cJSON_AddStringToObject(p,"accent","#dedede")) goto failed;
    cJSON *f = cJSON_AddObjectToObject(p,"features");
    if (!f || !cJSON_AddObjectToObject(p,"assets")) goto failed;
    for (int i=0; features[i]; ++i) if (!cJSON_AddTrueToObject(f,features[i])) goto failed;
    const char *flags[] = {"uacInSettings","gaplessPlayback","trimSilence","autoRefresh","wideMenus","screensaver",NULL};
    for (int i=0; flags[i]; ++i) if (!cJSON_AddFalseToObject(p,flags[i])) goto failed;
    cJSON *lock = cJSON_AddObjectToObject(p,"screenSoftlock");
    if (!lock || !cJSON_AddStringToObject(lock,"mode","standard") ||
        !cJSON_AddTrueToObject(lock,"volume") || !cJSON_AddTrueToObject(lock,"playPause") ||
        !cJSON_AddFalseToObject(lock,"tracks")) goto failed;
    cJSON *press = cJSON_AddObjectToObject(p,"powerPress");
    cJSON *twice = cJSON_AddObjectToObject(p,"powerDouble");
    cJSON *shutdown = cJSON_AddObjectToObject(p,"shutdownControl");
    if (!press || !twice || !shutdown || !cJSON_AddStringToObject(shutdown,"key","knob") ||
        !cJSON_AddTrueToObject(shutdown,"safeguard")) goto failed;
    cJSON *hold = cJSON_AddObjectToObject(shutdown,"hold");
    if (!hold) goto failed;
    for (int i=0; i<4; ++i)
        if (!cJSON_AddStringToObject(press,envs[i],"SCREEN ON / OFF") ||
            !cJSON_AddStringToObject(twice,envs[i],"NONE") ||
            !cJSON_AddStringToObject(hold,envs[i],"NONE")) goto failed;
    if (!cJSON_AddNumberToObject(p,"screensaverBrightness",3) ||
        !cJSON_AddStringToObject(p,"refreshSource","tf") ||
        !cJSON_AddStringToObject(p,"shuffleIcon",bits)) goto failed;
    cJSON *power = cJSON_AddObjectToObject(p,"powerSaving");
    if (!power) goto failed;
    for (int i=0; power_options[i]; ++i)
        if (!cJSON_AddFalseToObject(power,power_options[i])) goto failed;
    return p;
failed:
    cJSON_Delete(p);
    return NULL;
}

static cJSON *default_bindings(void) {
    static const char *const usual[][6] = {
        {"SELECT","NONE","BACK"},
        {"DEFAULT","NONE","DEFAULT","DEFAULT","NONE","DEFAULT"},
        {"DEFAULT","DEFAULT"}
    };
    static const char *const playback[][6] = {
        {"PLAY / PAUSE","REPEAT MODE","BACK"},
        {"VOLUME +","NONE","VOLUME +","VOLUME \xe2\x88\x92","ADD TO FAVORITE","VOLUME \xe2\x88\x92"},
        {"PREVIOUS TRACK","NEXT TRACK"}
    };
    cJSON *bindings = cJSON_CreateObject();
    if (!bindings) return NULL;
    for (int c=0; c<3; ++c) {
        cJSON *control = cJSON_AddObjectToObject(bindings,controls[c]);
        if (!control) goto failed;
        for (int e=0; e<4; ++e) {
            cJSON *env = cJSON_AddObjectToObject(control,envs[e]);
            if (!env) goto failed;
            for (int g=0; gestures[c][g]; ++g) {
                const char *action = e == 1 ? playback[c][g] : usual[c][g];
                if (c==0 && e==3 && g==0) action="CONFIRM";
                if (!cJSON_AddStringToObject(env,gestures[c][g],action)) goto failed;
            }
        }
    }
    return bindings;
failed:
    cJSON_Delete(bindings);
    return NULL;
}

static const char memory_error[] = "Not enough memory for this project.";

static int integer(const cJSON *v, int low, int high) {
    return cJSON_IsNumber(v) && v->valuedouble == v->valueint &&
           v->valueint >= low && v->valueint <= high;
}

static int is_bits(const cJSON *v, size_t size) {
    if (!cJSON_IsString(v)) return 0;
    const char *p = v->valuestring;
    for (size_t i=0; i<size; ++i)
        if (p[i]!='0' && p[i]!='1') return 0;
    return p[size] == 0;
}

/* Exact spelling matters for old controls and for actions with a minus sign.
 * Validate object shapes before merging defaults so typos never masquerade
 * as disabled safety checks. */
static int fields(const cJSON *obj, const char *const *keys, int required) {
    if (!cJSON_IsObject(obj)) return 0;
    unsigned mask = 0, n = 0;
    while (keys[n]) ++n;
    for (cJSON *v=obj->child; v; v=v->next) {
        unsigned i=0;
        while (i<n && strcmp(v->string,keys[i])!=0) ++i;
        if (i==n || (mask & (1u<<i))) return 0;
        mask |= 1u<<i;
    }
    return !required || mask == (1u<<n)-1;
}

static int whitespace(unsigned c) {
    return (c>=9 && c<=13) || (c>=28 && c<=32) || c==0x85 || c==0xa0 || c==0x1680 ||
           (c>=0x2000 && c<=0x200a) || c==0x2028 || c==0x2029 || c==0x202f ||
           c==0x205f || c==0x3000;
}

/* Keep the 80-character limit in Unicode scalar values rather than bytes.
 * A name using all four-byte characters still fits in this buffer. */
static int read_name(const cJSON *value, char out[321]) {
    if (!cJSON_IsString(value)) return 0;
    const unsigned char *s=(const unsigned char *)value->valuestring, *first=NULL, *end=NULL;
    size_t count=0, last=0;
    while (*s) {
        const unsigned char *start=s;
        unsigned c=*s++, more=0, min=0;
        if (c >= 0xf0 && c <= 0xf4) { more=3; min=65536; c &= 7; }
        else if (c >= 0xe0 && c <= 0xef) { more=2; min=2048; c &= 15; }
        else if (c >= 0xc2 && c <= 0xdf) { more=1; min=128; c &= 31; }
        else if (c >= 128) return 0;
        for (unsigned i=0; i<more; ++i) {
            if ((*s & 192) != 128) return 0;
            c = (c<<6) | (*s++ & 63);
        }
        if (c<min || (c>=0xd800 && c<=0xdfff) || c>0x10ffff) return 0;
        if (!whitespace(c)) {
            if (!first) first=start;
            end=s;
            last=count+1;
        }
        if (first) ++count;
    }
    if (!last || last>80) return 0;
    memcpy(out,first,(size_t)(end-first));
    out[end-first]=0;
    return 1;
}

static int asset_id(const char *s) {
    if (!s || !s[0] || (s[0]=='0' && s[1])) return -1;
    int id=0;
    for (; *s; ++s) {
        if (*s<'0' || *s>'9') return -1;
        id=id*10 + *s-'0';
        if (id>=ASSETS) return -1;
    }
    return id;
}

static const char *normalize_assets(const cJSON *raw, cJSON *result, char error[256]) {
    const cJSON *assets=get(raw,"assets");
    cJSON *out=get(result,"assets");
    if (!assets) return NULL;
    if (!cJSON_IsObject(assets) || cJSON_GetArraySize(assets)>ASSETS) return "Invalid artwork collection";
    for (const cJSON *v=assets->child; v; v=v->next) {
        int id=asset_id(v->string);
        if (id<0 || get(out,v->string)) return "Unknown bitmap ID";
        const ArtDescriptor *d=inventory+id;
        /* Artwork 16 and 134 changed from 10x10 to 10x12 with V3. */
        if ((id==16 || id==134) && !get(raw,"uacInSettings") &&
            d->width==10 && d->height==12 && is_bits(v,100)) {
            char padded[121];
            memset(padded,'1',120);
            memcpy(padded+10,v->valuestring,100);
            padded[120]=0;
            if (!cJSON_AddStringToObject(out,v->string,padded)) return memory_error;
        } else {
            if (!is_bits(v,(size_t)d->width*d->height)) {
                snprintf(error,256,"Bitmap %d must keep its original pixel dimensions.",id);
                return error;
            }
            if (!cJSON_AddStringToObject(out,v->string,v->valuestring)) return memory_error;
        }
    }
    return NULL;
}

static int frames_valid(const cJSON *frames) {
    if (!cJSON_IsArray(frames)) return 0;
    int count=0;
    for (const cJSON *v=frames->child; v; v=v->next)
        if (++count>MAX_FRAMES || !is_bits(v,FRAME_BITS)) return 0;
    return 1;
}

/* For a consumed request, prepare an empty destination first. Keep the
 * input intact until all validation and allocation have succeeded. */
static cJSON *prepare_frames(const cJSON *frames, int take) {
    return frames && (!take || (frames->type & cJSON_IsReference))
        ? cJSON_Duplicate(frames,1) : cJSON_CreateArray();
}

static const char *normalize_animations(const cJSON *raw, cJSON *out, int take) {
    const cJSON *fps=get(raw,"animationFps"), *presets=get(raw,"animationPresets");
    const char *err="Animation frame rates must be between 1 and 60 FPS.";
    if (fps) {
        if (!fields(fps,animations,0)) return err;
        for (const cJSON *v=fps->child; v; v=v->next)
            if (!cJSON_IsNumber(v) || !(v->valuedouble>=1 && v->valuedouble<=60)) return err;
        if (fps->child && !put(out,"animationFps",cJSON_Duplicate(fps,1))) return memory_error;
    }
    if (presets) {
        if (!fields(presets,animations,0)) return "Unknown animation preset.";
        for (const cJSON *v=presets->child; v; v=v->next) {
            if (!fields(v,(const char *[]){"effect","frames",NULL},1))
                return "Invalid animation preset.";
            if (choice(get(v,"effect"),effects)<0) return "Unknown animation effect.";
            if (!integer(get(v,"frames"),2,!strcmp(v->string,"shutdown") ? 120 : MAX_FRAMES))
                return "Invalid animation preset frame count.";
        }
        if (presets->child && !put(out,"animationPresets",cJSON_Duplicate(presets,1))) return memory_error;
    }
    const cJSON *intro=get(raw,"intro"), *boot=get(intro,"frames");
    const cJSON *shutdown=get(raw,"shutdownFrames"), *saver=get(raw,"screensaverFrames");
    if (intro) {
        if (!fields(intro,(const char *[]){"skip","knob","replace","key","frames",NULL},0))
            return "Invalid intro settings";
        const cJSON *key=get(intro,"key");
        if ((get(intro,"skip") && !cJSON_IsBool(get(intro,"skip"))) ||
            (get(intro,"knob") && !cJSON_IsBool(get(intro,"knob"))) ||
            (get(intro,"replace") && !cJSON_IsBool(get(intro,"replace"))) ||
            (key && !is(key,"SELECT") && !is(key,"VOLUME"))) return "Invalid intro controls";
        if (boot && !frames_valid(boot)) return "Invalid boot frames";
        if (intro->child) {
            cJSON *settings=cJSON_AddObjectToObject(out,"intro");
            if (!settings || !cJSON_AddBoolToObject(settings,"skip",on(intro,"skip")) ||
                !cJSON_AddBoolToObject(settings,"knob",on(intro,"knob")) ||
                !cJSON_AddStringToObject(settings,"key",key ? key->valuestring : "SELECT") ||
                !put(settings,"frames",prepare_frames(boot,take)) ||
                !cJSON_AddBoolToObject(settings,"replace",on(intro,"replace"))) return memory_error;
        }
    }
    if (shutdown) {
        if (!frames_valid(shutdown)) return "Invalid shutdown frames";
        if (cJSON_GetArraySize(boot)+cJSON_GetArraySize(shutdown)>MAX_FRAMES)
            return "Animation frame directory exceeds the player format";
        if (!put(out,"shutdownFrames",prepare_frames(shutdown,take))) return memory_error;
    }
    if (saver) {
        if (!frames_valid(saver)) return "Invalid screensaver frames";
        if (!put(out,"screensaverFrames",prepare_frames(saver,take))) return memory_error;
    }
    return NULL;
}

static const char *normalize_bindings(cJSON *config) {
    cJSON *b=get(config,"bindings");
    if (fields(b,(const char *[]){"menu","playback",NULL},1)) {
        /* Early projects stored only Select in two environments. */
        cJSON *defaults=default_bindings();
        if (!defaults) return memory_error;
        for (int i=0; i<2; ++i) {
            if (!put(get(defaults,"select"),envs[i],cJSON_Duplicate(get(b,envs[i]),1))) {
                cJSON_Delete(defaults);
                return memory_error;
            }
        }
        if (!put(config,"bindings",defaults)) return memory_error;
        b=get(config,"bindings");
    }
    if (!fields(b,controls,1)) return "Invalid control assignments";
    for (int c=0; c<3; ++c) {
        cJSON *control=get(b,controls[c]);
        if (!fields(control,envs,1)) return "Invalid environments";
        for (int e=0; e<4; ++e) {
            cJSON *env=get(control,envs[e]);
            if (!fields(env,gestures[c],1)) return "Invalid gesture assignments";
            for (cJSON *v=env->child; v; v=v->next) {
                int action=wire(v);
                if (action<0 || (action==14 && e!=1) || (action==15 && c==2))
                    return "Invalid gesture assignments";
            }
        }
    }
    return NULL;
}

static const char *normalize_config(const cJSON *raw, cJSON *out) {
    const cJSON *source=get(raw,"configuration");
    if (!source || cJSON_IsNull(source)) return NULL;
    if (!fields(source,(const char *[]){"menus","bindings","order","home",NULL},0) ||
        !get(source,"menus") || !get(source,"bindings")) return "Invalid editor configuration";
    const cJSON *list=get(source,"menus"), *sort=get(source,"order"), *home=get(source,"home");
    int n=cJSON_GetArraySize(list);
    if (!cJSON_IsArray(list) || (n!=5 && n!=6)) return "Invalid menus";
    if (sort) {
        if (!cJSON_IsArray(sort) || cJSON_GetArraySize(sort)!=n) return "Invalid menu order";
        unsigned seen=0;
        for (cJSON *v=sort->child; v; v=v->next) {
            if (!integer(v,0,n-1) || (seen & (1u<<v->valueint))) return "Invalid menu order";
            seen |= 1u<<v->valueint;
        }
    }
    int any=0;
    static const int counts[][2]={{2,2},{8,10},{8,10},{6,7},{9,9},{0,0}};
    for (int i=0; i<n; ++i) {
        const cJSON *menu=cJSON_GetArrayItem(list,i), *flags=get(menu,"features");
        int count=cJSON_GetArraySize(flags);
        if (!fields(menu,(const char *[]){"enabled","features",NULL},1) ||
            !cJSON_IsBool(get(menu,"enabled")) || !cJSON_IsArray(flags) ||
            (count!=counts[i][0] && count!=counts[i][1])) return "Invalid menu selection";
        for (const cJSON *v=flags->child; v; v=v->next) if (!cJSON_IsBool(v)) return "Invalid menu selection";
        any |= on(menu,"enabled");
    }
    if (!any) return "Keep at least one main menu enabled.";
    if (home && (!integer(home,0,n-1) || !on(cJSON_GetArrayItem(list,home->valueint),"enabled")))
        return "Choose an enabled main menu as Home.";
    if (!put(out,"configuration",cJSON_Duplicate(source,1))) return memory_error;
    cJSON *config=get(out,"configuration"), *menus=get(config,"menus"), *order=get(config,"order");
    if (!order) {
        order=cJSON_AddArrayToObject(config,"order");
        if (!order) return memory_error;
        for (int i=0; i<n; ++i) if (!append(order,cJSON_CreateNumber(i))) return memory_error;
    }
    if (n==5) {
        cJSON *shuffle=cJSON_CreateObject();
        if (!append(menus,shuffle) || !cJSON_AddFalseToObject(shuffle,"enabled") ||
            !cJSON_AddArrayToObject(shuffle,"features") || !append(order,cJSON_CreateNumber(5)))
            return memory_error;
    }
    for (int i=1; i<=2; ++i) {
        cJSON *flags=get(cJSON_GetArrayItem(menus,i),"features");
        if (cJSON_GetArraySize(flags)==8 &&
            (!append(flags,cJSON_Duplicate(cJSON_GetArrayItem(flags,2),1)) ||
             !append(flags,cJSON_CreateFalse()))) return memory_error;
    }
    cJSON *music=cJSON_GetArrayItem(menus,3), *mf=get(music,"features");
    if (cJSON_GetArraySize(mf)==6 && !append(mf,cJSON_CreateFalse())) return memory_error;
    if (!get(raw,"gaplessPlayback") &&
        !put(out,"gaplessPlayback",cJSON_CreateBool(on(music,"enabled") && cJSON_IsTrue(cJSON_GetArrayItem(mf,6)))))
        return memory_error;
    if (on(out,"gaplessPlayback") && !put(music,"enabled",cJSON_CreateTrue())) return memory_error;
    if (!replace_flag(mf,6,on(out,"gaplessPlayback"))) return memory_error;
    cJSON *system_menu=cJSON_GetArrayItem(menus,4), *sf=get(system_menu,"features");
    if (!get(raw,"uacInSettings") && !is(get(raw,"firmwareBase"),"v3") &&
        !put(out,"uacInSettings",cJSON_CreateBool(on(system_menu,"enabled") && cJSON_IsTrue(cJSON_GetArrayItem(sf,2)))))
        return memory_error;
    if ((on(out,"uacInSettings") || on(out,"screensaver")) &&
        !put(system_menu,"enabled",cJSON_CreateTrue())) return memory_error;
    if (!replace_flag(sf,2,on(out,"uacInSettings"))) return memory_error;
    return normalize_bindings(config);
}

static const char *normalize_controls(const cJSON *raw, cJSON *out) {
    const cJSON *shut=get(raw,"shutdownControl");
    if (shut) {
        int key=choice(get(shut,"key"),shutdown_keys);
        if (!fields(shut,(const char *[]){"key","safeguard","hold",NULL},1) ||
            !cJSON_IsBool(get(shut,"safeguard")) || key<0 ||
            (!on(shut,"safeguard") && (key==0 || key==4)))
            return "Invalid shutdown button or safeguard setting.";
        if (!put(out,"shutdownControl",cJSON_Duplicate(shut,1))) return memory_error;
    }
    const cJSON *sources[]={get(raw,"powerPress"), get(shut,"hold"), get(raw,"powerDouble")};
    static const char *const shape_errors[]={
        "Invalid power press environments","Invalid knob hold environments.",
        "Invalid knob double press environments."
    };
    static const char *const action_errors[]={
        "Invalid power press action","Invalid knob hold action.","Invalid knob double press action."
    };
    for (int i=0; i<3; ++i) {
        const cJSON *actions=sources[i];
        if (!actions) continue;
        if (!fields(actions,envs,1)) return shape_errors[i];
        for (int e=0; e<4; ++e) {
            const cJSON *v=get(actions,envs[e]);
            int code=wire(v);
            if (code<0 || (e!=1 && code==14) || (i!=0 && code==255)) return action_errors[i];
            if (i==0 && !put(get(out,"powerPress"),envs[e],
                              cJSON_CreateString(code==255 ? "SCREEN ON / OFF" : v->valuestring)))
                return memory_error;
        }
        if (i==2 && !put(out,"powerDouble",cJSON_Duplicate(actions,1))) return memory_error;
    }
    return NULL;
}

static const char *read_project(const cJSON *raw, cJSON *out, char error[256], int take) {
    if (!base_image) return "Editor inventory is unavailable.";
    if (!cJSON_IsObject(raw) || !integer(get(raw,"schema"),1,1))
        return "This is not a SNOWYDAY version 1 project.";
    char name[321];
    if (!read_name(get(raw,"name"),name)) return "Project name must contain 1\xe2\x80\x93" "80 characters.";
    if (!put(out,"name",cJSON_CreateString(name))) return memory_error;
    const char *accent=cJSON_GetStringValue(get(raw,"accent"));
    if (!accent || *accent!='#' || strspn(accent+1,"0123456789abcdefABCDEF")!=6 || accent[7])
        return "Invalid accent color";
    const cJSON *f=get(raw,"features");
    if (!fields(f,features,1)) return "Unknown or missing function options";
    for (const cJSON *v=f->child; v; v=v->next)
        if (!cJSON_IsBool(v)) return "Function options must be on or off";
    if (!on(f,"controls") && (on(f,"memory") || on(f,"hideFavorites") || on(f,"volumeDirection")))
        return "Tab memory, Favorites removal and knob correction require the Custom control layout.";
    if (!put(out,"features",cJSON_Duplicate(f,1))) return memory_error;
    const char *err=normalize_assets(raw,out,error);
    if (err) return err;
    const cJSON *base=get(raw,"firmwareBase");
    if (base && !is(base,"v2") && !is(base,"v3")) return "Unknown project format";
    static const struct { const char *field, *error; } switches[]={
        {"uacInSettings","UAC charging location must be on or off"},
        {"wideMenus","Wide Menus must be on or off"},
        {"gaplessPlayback","Gapless playback must be on or off"},
        {"trimSilence","Trim silence must be on or off"},
        {"screensaver","Screensaver must be on or off"},
        {"autoRefresh","Auto refresh must be on or off"}
    };
    for (size_t i=0; i<sizeof(switches)/sizeof(switches[0]); ++i) {
        const cJSON *v=get(raw,switches[i].field);
        if (v && !cJSON_IsBool(v)) return switches[i].error;
        if (v && !put(out,switches[i].field,cJSON_CreateBool(cJSON_IsTrue(v)))) return memory_error;
    }
    const cJSON *brightness=get(raw,"screensaverBrightness");
    if (brightness && !integer(brightness,1,5)) return "Screensaver brightness must be between 1 and 5.";
    if (brightness && !put(out,"screensaverBrightness",cJSON_Duplicate(brightness,1))) return memory_error;
    const cJSON *lock=get(raw,"screenSoftlock");
    if (lock) {
        if (!fields(lock,(const char *[]){"mode","volume","playPause","tracks",NULL},1) ||
            choice(get(lock,"mode"),lock_modes)<0 || !cJSON_IsBool(get(lock,"volume")) ||
            !cJSON_IsBool(get(lock,"playPause")) || !cJSON_IsBool(get(lock,"tracks")))
            return "Invalid Screen Softlock mode or action selection.";
        if (!put(out,"screenSoftlock",cJSON_Duplicate(lock,1))) return memory_error;
    }
    const cJSON *source=get(raw,"refreshSource");
    if (source && !is(source,"tf") && !is(source,"flash")) return "Choose TF card or internal storage for Auto Refresh";
    if (source && !put(out,"refreshSource",cJSON_Duplicate(source,1))) return memory_error;
    const cJSON *power=get(raw,"powerSaving");
    if (power) {
        if (!fields(power,power_options,0)) return "Invalid power saving options";
        for (const cJSON *v=power->child; v; v=v->next) {
            if (!cJSON_IsBool(v)) return "Invalid power saving options";
            if (!put(get(out,"powerSaving"),v->string,cJSON_CreateBool(cJSON_IsTrue(v)))) return memory_error;
        }
    }
    const cJSON *icon=get(raw,"shuffleIcon");
    if (icon && !is_bits(icon,320)) return "Shuffle icon must be 20 by 16 pixels";
    if (icon && !put(out,"shuffleIcon",cJSON_Duplicate(icon,1))) return memory_error;
    if ((err=normalize_animations(raw,out,take))) return err;
    if ((err=normalize_config(raw,out))) return err;
    return normalize_controls(raw,out);
}

static cJSON *normalize(const cJSON *raw, char error[256], int take) {
    error[0]=0;
    cJSON *out=sd_defaults();
    const char *err=out ? read_project(raw,out,error,take) : memory_error;
    if (!err) return out;
    cJSON_Delete(out);
    if (err!=error) snprintf(error,256,"%s",err);
    return NULL;
}

cJSON *sd_normalize(const cJSON *raw, char error[256]) {
    return normalize(raw,error,0);
}

/* cJSON keeps all array links (including the tail) in its child list.
 * Transfer that list in O(1) rather than copying up to 255 MiB per sequence. */
static void move_frames(cJSON *source, cJSON *dest, const char *key) {
    cJSON *from=get(source,key), *to=get(dest,key);
    if (!from || !to || (from->type & cJSON_IsReference)) return;
    to->child=from->child;
    from->child=NULL;
}

cJSON *sd_take_project(cJSON *raw, char error[256]) {
    cJSON *out=normalize(raw,error,1);
    if (out) {
        move_frames(get(raw,"intro"),get(out,"intro"),"frames");
        move_frames(raw,out,"shutdownFrames");
        move_frames(raw,out,"screensaverFrames");
    }
    return out;
}

/* Python's round() uses ties-to-even. At 16 FPS, 62.5 ms therefore maps
 * to 62 rather than the 63 ms produced by the half-away rule in C round(). */
static unsigned rounded(double value) {
    unsigned lower=(unsigned)value;
    double fraction=value-lower;
    return lower + (fraction>0.5 || (fraction==0.5 && (lower&1)));
}

static double fps(const cJSON *rates, const char *key, double fallback) {
    const cJSON *rate=get(rates,key);
    return rate ? rate->valuedouble : fallback;
}

static const char *pack_settings(const cJSON *p, SDProject *wire_project) {
    SDProject *q=wire_project;
    const cJSON *f=get(p,"features"), *power=get(p,"powerSaving");
    const cJSON *lock=get(p,"screenSoftlock"), *shutdown=get(p,"shutdownControl");
    const cJSON *rates=get(p,"animationFps"), *config=get(p,"configuration");
    const cJSON *menus=get(config,"menus"), *order=get(config,"order"), *home=get(config,"home");
    memcpy(q->magic,"SDC2",4);
    q->custom=on(f,"controls");
    q->memory=on(f,"memory");
    q->reverse=on(f,"volumeDirection");
    q->hide_favorites=on(f,"hideFavorites");
    q->short_label=on(f,"shortLabel");
    q->uac=on(p,"uacInSettings");
    q->gapless=on(p,"gaplessPlayback");
    q->trim=on(p,"trimSilence");
    q->refresh=on(p,"autoRefresh");
    q->internal=is(get(p,"refreshSource"),"flash");
    q->wide=on(p,"wideMenus");
    q->saver=on(p,"screensaver");
    q->stock_library=!config && !q->custom;
    q->clocks=on(power,"decoderClocks");
    q->idle=on(power,"idleSleep");
    q->wheel=on(power,"wheelPolling");
    q->safeguard=on(shutdown,"safeguard");
    q->volume=on(lock,"volume");
    q->play_pause=on(lock,"playPause");
    q->tracks=on(lock,"tracks");
    q->boot_timed=get(rates,"boot")!=NULL;
    q->shutdown=q->custom ? choice(get(shutdown,"key"),shutdown_keys) : 0;
    if (q->shutdown>3) return "Assign a shutdown button in Buttons / Power before generating firmware.";
    q->softlock=choice(get(lock,"mode"),lock_modes);
    q->brightness=get(p,"screensaverBrightness")->valueint;
    q->home=home ? home->valueint : 255;
    sd_put16(q->shutdown_ms,rounded(1000/fps(rates,"shutdown",40)));
    sd_put16(q->saver_rate,rounded(100*fps(rates,"screensaver",20)));
    static const unsigned counts[6]={2,10,10,6,9,0};
    for (int m=0; m<6; ++m) {
        const cJSON *menu=cJSON_GetArrayItem(menus,m);
        q->order[m]=order ? cJSON_GetArrayItem(order,m)->valueint : m;
        q->enabled[m]=menu ? on(menu,"enabled") : counts[m]!=0;
        if (menu) {
            unsigned col=0;
            for (cJSON *v=get(menu,"features")->child; v && col<10; v=v->next)
                q->rows[m][col++]=cJSON_IsTrue(v);
        } else memset(q->rows[m],1,counts[m]);
    }
    q->shuffle=q->enabled[5];
    q->rows[3][6]=q->gapless;
    q->rows[4][2]=q->uac;
    cJSON *defaults=config ? NULL : default_bindings();
    const cJSON *bindings=config ? get(config,"bindings") : defaults;
    if (!bindings) return memory_error;
    for (int e=0; e<4; ++e) {
        const char *env=envs[e];
        q->press[e]=wire(get(get(p,"powerPress"),env));
        q->doubles[e]=wire(get(get(p,"powerDouble"),env));
        q->hold[e]=wire(get(get(shutdown,"hold"),env));
        unsigned col=0;
        for (int c=0; c<3; ++c) {
            const cJSON *actions=get(get(bindings,controls[c]),env);
            for (int g=0; gestures[c][g]; ++g)
                q->bindings[e][col++]=wire(get(actions,gestures[c][g]));
        }
    }
    cJSON_Delete(defaults);
    memcpy(q->shuffle_icon,get(p,"shuffleIcon")->valuestring,320);
    return NULL;
}

const char *sd_request(const cJSON *normalized, uint8_t **out, size_t *len) {
    _Static_assert(sizeof(SDProject)==482,"Unexpected SDC2 project header");
    *out=NULL;
    *len=0;
    SDProject settings={0};
    const char *err=pack_settings(normalized,&settings);
    if (err) return err;
    const cJSON *intro=get(normalized,"intro"), *boot=get(intro,"frames");
    const cJSON *shutdown=get(normalized,"shutdownFrames"), *assets=get(normalized,"assets");
    cJSON *defaults=NULL;
    const cJSON *saver=NULL;
    if (settings.saver) {
        saver=get(normalized,"screensaverFrames");
        if (!saver) saver=defaults=sd_saver_defaults();
        if (!saver) return memory_error;
        if (!saver->child) {
            cJSON_Delete(defaults);
            return "Add a screensaver frame, restore the default animation or turn off Screensaver.";
        }
    }
    size_t nboot=cJSON_GetArraySize(boot), nshutdown=cJSON_GetArraySize(shutdown);
    size_t nsaver=cJSON_GetArraySize(saver);
    size_t size=sizeof(SDProject)+28+(nboot+nshutdown+nsaver)*FRAME_BITS;
    for (const cJSON *v=assets->child; v; v=v->next) size+=8+strlen(v->valuestring);
    uint8_t *buf=malloc(size);
    if (!buf) { cJSON_Delete(defaults); return memory_error; }
    memcpy(buf,&settings,sizeof(settings));
    uint8_t *ptr=buf+sizeof(settings);
    unsigned flags=(on(intro,"replace") ? ART_REPLACE : 0) |
                   (on(intro,"skip") ? ART_SKIP : 0) |
                   (is(get(intro,"key"),"VOLUME") ? ART_VOLUME : 0) |
                   (on(intro,"knob") ? ART_BOOST : 0);
    memcpy(ptr,"ART1",4);
    sd_put32(ptr+4,cJSON_GetArraySize(assets));
    sd_put32(ptr+8,(uint32_t)nboot);
    sd_put32(ptr+12,shutdown ? (uint32_t)nshutdown : UINT32_MAX);
    sd_put32(ptr+16,(uint32_t)nsaver);
    sd_put32(ptr+20,rounded(1000/fps(get(normalized,"animationFps"),"boot",40)));
    sd_put32(ptr+24,flags);
    ptr+=28;
    for (const cJSON *v=assets->child; v; v=v->next) {
        uint32_t n=(uint32_t)strlen(v->valuestring);
        sd_put32(ptr,(uint32_t)asset_id(v->string));
        sd_put32(ptr+4,n);
        memcpy(ptr+8,v->valuestring,n);
        ptr+=8+n;
    }
    const cJSON *sequence[]={boot,shutdown,saver};
    for (int i=0; i<3; ++i) {
        if (!sequence[i]) continue;
        for (const cJSON *v=sequence[i]->child; v; v=v->next) {
            memcpy(ptr,v->valuestring,FRAME_BITS);
            ptr+=FRAME_BITS;
        }
    }
    cJSON_Delete(defaults);
    *out=buf;
    *len=size;
    return NULL;
}
