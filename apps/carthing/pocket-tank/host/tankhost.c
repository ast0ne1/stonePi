/* tankhost.c — headless Pocket Tank for the StonePi Car Thing.
 *
 * Their sim, renderer, keeper loop and 14M model; our glass: 800 x 480
 * (TANK_CARTHING), no SDL, no speaker, no tank-link. Modes:
 *   --frame FILE.ppm     skip first-run setup, tick, draw one frame
 *   --infer              load the 14M model and print one fish's decision
 *   --live               tick forever; frames on stdout, commands on stdin
 *   --http HOST:PORT     tick forever; frames and touch over loopback HTTP
 *
 * Live protocol (little-endian):
 *   stdout / GET /frame  "PTF1" + uint16 w + uint16 h + w*h RGB565 pixels
 *   GET /frame?since=N   "PTD1" + uint16 w + uint16 h + uint32 seq, then runs to the end: uint16 skip +
 *                        uint16 count + count RGB565 pixels. The pixels that differ from frame N, the last
 *                        one this viewer drew; all of them when N is 0 or no longer held here.
 *   stdin  / POST /touch one ASCII line: D x y | M x y | U x y | T x y
 *   S 0|1 sleep, Q quit
 */
#if defined(__linux__) && !defined(_DEFAULT_SOURCE)
#define _DEFAULT_SOURCE
#endif
#ifdef _WIN32
#include <fcntl.h>
#include <io.h>
#define WIN32_LEAN_AND_MEAN
#include <winsock2.h>
#include <ws2tcpip.h>
#include <windows.h>
typedef SOCKET sock_t;
#define SOCK_BAD INVALID_SOCKET
#define sock_close closesocket
#else
#include <errno.h>
#include <unistd.h>
#include <fcntl.h>
#include <arpa/inet.h>
#include <netinet/in.h>
#include <sys/socket.h>
#include <sys/time.h>
typedef int sock_t;
#define SOCK_BAD (-1)
#define sock_close close
#endif
#ifndef MSG_NOSIGNAL
#define MSG_NOSIGNAL 0
#endif

#include "advisor.h"
#include "advisor_core.h"
#include "advanced.h"
#include "audio.h"
#include "collection.h"
#include "host_board.h"
#include "jelly.h"
#include "notice.h"
#include "progression.h"
#include "render.h"
#include "setup.h"
#include "shelf.h"
#include "tank.h"
#include "tank_events.h"
#include "touch_port.h"
#include "update.h"
#include "version.h"

#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

#ifdef _WIN32
static void sleep_ms(int ms) { Sleep((DWORD)ms); }
static double now_s(void) { return (double)GetTickCount64() / 1000.0; }
static CRITICAL_SECTION g_lock;
static void lock_init(void) { InitializeCriticalSection(&g_lock); }
static void lock(void) { EnterCriticalSection(&g_lock); }
static void unlock(void) { LeaveCriticalSection(&g_lock); }
#else
#include <pthread.h>
static void sleep_ms(int ms) { usleep((useconds_t)ms * 1000); }
static double now_s(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (double)ts.tv_sec + ts.tv_nsec / 1e9;
}
static pthread_mutex_t g_lock = PTHREAD_MUTEX_INITIALIZER;
static void lock_init(void) {}
static void lock(void) { pthread_mutex_lock(&g_lock); }
static void unlock(void) { pthread_mutex_unlock(&g_lock); }
#endif

static tank_t tank;
static uint16_t *fb, *scene, *card, *give, *gift;
static uint8_t *vig;
static uint32_t *dirty;
static int llm_ok;
static int asleep;
static volatile sig_atomic_t running = 1, stopped;   /* stopped: by a signal, not yet saved */
static int http_mode;
static int64_t clock_us = 5000000;

static char model_path[512], tok_path[512];

#define SH_CARD_GLASS (-10)
static int s_sh_page, s_sh_card = -1;
static int s_sh_lib, s_lib_pg, s_sh_note, s_sh_pick, s_pick = -1;
static int s_sh_ren, s_sh_rm, s_sh_moving, s_mv_pos;
static int s_sh_tlnote, s_shelf_want, s_shelf_from_ms;
static uint16_t *s_shelf_page, *s_sh_thumbs, *s_shelf_thumb;
static int s_shelf_baked;
static shelf_rename_t s_shr;
static const uint16_t *s_shr_thumb;
static int s_rm_refund, s_rm_n[3], s_rm_press, s_rm_down;
static float s_rm_hold;
static int64_t s_rm_t0, s_hold_t0;
static float s_hold_x, s_hold_y;
static int s_hold_down;
static int s_swap_i = -1;
static int64_t s_swap_t0;
static int s_swap_go;

static unsigned char frame_bin[8 + 800 * 480 * 2];
static int frame_len;
static uint32_t frame_seq;                  /* starts from the clock: a restarted helper never answers to an old N */

static void die(const char *msg) {
    fprintf(stderr, "tankhost: %s\n", msg);
    exit(1);
}

static void *must_alloc(size_t n) {
    void *p = calloc(1, n);
    if (!p) die("out of memory");
    return p;
}

static void set_model_paths(const char *dir) {
    snprintf(model_path, sizeof model_path, "%s/model_q4.bin", dir);
    snprintf(tok_path, sizeof tok_path, "%s/tokenizer.bin", dir);
}

static void caches(void) {
    size_t n = (size_t)TANK_W * TANK_H;
    fb = must_alloc(n * sizeof(uint16_t));
    scene = must_alloc(n * sizeof(uint16_t));
    vig = must_alloc(render_vignette_cache_bytes());
    card = must_alloc((size_t)RENDER_CARD_W * RENDER_CARD_H * sizeof(uint16_t));
    give = must_alloc((size_t)GIFT_CARD_W * GIFT_CARD_H * sizeof(uint16_t));
    gift = must_alloc((size_t)GIFT_CARD_W * GIFT_CARD_H * sizeof(uint16_t));
    dirty = must_alloc((size_t)RENDER_DIRTY_WORDS * sizeof(uint32_t));
    render_set_depth_buf(must_alloc(render_depth_buf_bytes()));
    render_set_scene_cache(scene);
    render_set_vignette_cache(vig);
    render_set_card_cache(card);
    render_set_modal_cache(give, gift);
    render_set_dirty_mask(dirty);
}

/* A save that did not load (a damaged card, a file cut short) is about to be written over by the new tank that
 * took its place: the old file is kept beside it first, as <save>.bad-<time>. */
static void keep_unread_save(const uint8_t *was, size_t n) {
    const char *save = getenv("POCKET_TANK_SAVE");
    if (!save || !n || progression_blob_tank_uid(was, n) == tank.uid) return;
    char p[600]; snprintf(p, sizeof p, "%s.bad-%lld", save, (long long)time(NULL));
    FILE *f = fopen(p, "wb");
    bool ok = f && fwrite(was, 1, n, f) == n;
    if (f && fclose(f) != 0) ok = false;
    fprintf(stderr, "tankhost: the save did not load; a new tank was started, the old file %s %s\n",
            ok ? "is kept as" : "could NOT be kept as", p);
}

static void boot_tank(int skip_setup) {
    static int more_ready;
    if (!more_ready) { collection_set_more(must_alloc(collection_more_size())); more_ready = 1; }
    tank_init(&tank, (uint32_t)time(NULL) ^ 0xC0FFEEu);
    shelf_boot(clock_port_now_unix());
    static uint8_t was[SHELF_SAVE_MAX]; size_t was_n = 0;
    const char *save = getenv("POCKET_TANK_SAVE");
    FILE *sf = save ? fopen(save, "rb") : NULL;
    if (sf) { was_n = fread(was, 1, sizeof was, sf); fclose(sf); }
    progression_boot(&tank);
    keep_unread_save(was, was_n);
    notice_sync(&tank);
    audio_set_volume(0);
    if (llm_ok && advisor_core_damaged()) notice_model_damaged();
    if (skip_setup && progression_setup_pending()) progression_setup_done(&tank);
    if (!skip_setup && progression_setup_pending()) setup_begin(&tank);
    if (!touch_port_init()) die("touch port found no chip");
    touch_port_set_bias(0);
    touch_port_set_quiet(false);
}

static advisor_fn brain(void) {
    return llm_ok ? advisor_llm : advisor_rules;
}

static void reload_after_swap(void) {
    tank_init(&tank, (uint32_t)time(NULL) ^ 0xC0FFEEu);
    shelf_boot(clock_port_now_unix());
    progression_boot(&tank);
    notice_sync(&tank);
    if (progression_setup_pending()) setup_begin(&tank);
}

static void shelf_free(void) {
    free(s_shelf_page); s_shelf_page = NULL;
    free(s_sh_thumbs); s_sh_thumbs = NULL;
    free(s_shelf_thumb); s_shelf_thumb = NULL;
    render_shelf_free();
    s_shelf_baked = 0;
}

static void shelf_close(void) {
    shelf_free();
    touch_port_show_shelf(false);
    s_sh_card = -1; s_sh_lib = 0; s_sh_ren = 0; s_sh_rm = 0;
    s_sh_moving = 0; s_sh_pick = 0; s_sh_note = 0; s_sh_tlnote = 0;
    if (s_shelf_from_ms && touch_port_touch_lock()) s_shelf_from_ms = 0;
    else if (s_shelf_from_ms) { s_shelf_from_ms = 0; touch_port_show_milestones(true); }
}

static void shelf_toggle(void) {
    if (touch_port_shelf()) { shelf_close(); return; }
    if (setup_active() || touch_port_confirm_up()) return;
    touch_port_dismiss();
    s_shelf_want = 1;
    s_sh_page = shelf_now()->pos / 8;
    s_sh_card = -1; s_sh_lib = 0; s_shelf_from_ms = 0;
    s_sh_ren = 0; s_sh_rm = 0; s_sh_moving = 0; s_sh_pick = 0; s_sh_note = 0; s_sh_tlnote = 0;
}

static int shelf_pages(void) {
    int top = shelf_now()->pos;
    for (int i = 0; i < shelf_count(); i++) if (shelf_get(i)->pos > top) top = shelf_get(i)->pos;
    int p = (top + 2 + 7) / 8;
    return p > SHELF_POS_MAX / 8 ? SHELF_POS_MAX / 8 : p;
}

static int shelf_price(void) { return shelf_count_type(0) > 0 ? SHELF_NEW_PRICE : 0; }

static const shelf_tank_t *sh_card_tank(void) {
    return s_sh_card == SH_CARD_GLASS ? shelf_now() : shelf_get(s_sh_card);
}
static int sh_card_index(void) { return s_sh_card == SH_CARD_GLASS ? -1 : s_sh_card; }

static void shelf_swap_in(int i) {
    const shelf_tank_t *t = shelf_get(i);
    if (!t) return;
    int tw, th; render_shelf_thumb_size(&tw, &th);
    touch_port_confirm_answer(-1);
    if (!progression_save(&tank)) return;
    progression_carry_t c; progression_carry_take(&tank, &c);
    if (!shelf_swap(i, s_shelf_thumb, s_shelf_thumb ? tw : 0, s_shelf_thumb ? th : 0, &c, sizeof c, clock_port_now_unix()))
        return;
    reload_after_swap();
    shelf_close();
}

static void shelf_render(uint16_t *out) {
    int tw, th; render_shelf_thumb_size(&tw, &th);
    float swap_t = s_swap_i >= 0 ? (clock_us - s_swap_t0) / 1e6f : -1;
    if (swap_t >= 0) { s_shelf_baked = 0; render_shelf_card_swapping(swap_t); }
    if (!s_shelf_page) s_shelf_page = must_alloc((size_t)TANK_W * TANK_H * 2);
    if (!s_sh_thumbs) s_sh_thumbs = must_alloc((size_t)tw * th * 2 * 8);
    if (!s_shelf_baked) {
        if (s_sh_lib) {
            render_library_set_page(s_lib_pg + 1, 2);
            if (s_lib_pg == 1) {
                library_row_t r[2] = {
                    { "PIRANHAS", "A HUNGRY SHOAL IN DARK WATER. TAP TO DROP MEAT.", NULL, true, false, 0, false, true },
                    { "MINNOWS", "HUNDREDS OF TINY FISH MOVING AS ONE. TAP, DRAG OR FEED.", NULL, true, false, 0, false, true } };
                render_library(s_shelf_page, TANK_W, r, 2, (int)tank.sd_balance, "MORE KINDS OF TANK ARE COMING");
                if (s_sh_note) render_library_note(s_shelf_page, TANK_W);
            } else {
                library_row_t r[2] = {
                    { "FISH TANK", "FISH THAT THINK FOR THEMSELVES. FEED THEM, TEND THE TANK, WATCH THEM GROW.",
                      s_shelf_thumb, false, true, shelf_price(), false, false },
                    { "JELLY TANK", "GLOWING JELLIES DRIFTING IN THE DARK. NOTHING TO DO BUT WATCH.",
                      NULL, true, false, 0, false, true } };
                render_library(s_shelf_page, TANK_W, r, 2, (int)tank.sd_balance, "MORE KINDS OF TANK ARE COMING");
                if (s_sh_note) render_library_note(s_shelf_page, TANK_W);
            }
        } else {
            shelf_slot_t sl[8]; const uint16_t *card_thumb = NULL;
            for (int j = 0; j < 8; j++) {
                int pos = s_sh_page * 8 + j, at = shelf_at_pos(pos);
                if (at == -1) sl[j] = (shelf_slot_t){ SHELF_NOW, shelf_now()->name, SHELF_TYPE_EXPERIMENTAL(shelf_now()->type), s_shelf_thumb };
                else if (at < 0) sl[j] = (shelf_slot_t){ SHELF_EMPTY, "", false, NULL };
                else {
                    const shelf_tank_t *t = shelf_get(at);
                    uint16_t *buf = s_sh_thumbs + (size_t)j * tw * th;
                    sl[j] = (shelf_slot_t){ t->time_mode == SHELF_TIME_PAUSED ? SHELF_PAUSED : SHELF_DORMANT, t->name,
                                            SHELF_TYPE_EXPERIMENTAL(t->type),
                                            shelf_thumb(at, buf, (size_t)tw * th) ? buf : NULL };
                    if (at == s_sh_card) card_thumb = sl[j].thumb;
                }
            }
            render_shelf_set_touch_lock(touch_port_touch_lock());
            if (s_sh_moving) {
                int at = shelf_at_pos(s_mv_pos);
                const shelf_tank_t *mt = at == -1 ? shelf_now() : shelf_get(at);
                render_shelf_set_move(true, s_mv_pos / 8 == s_sh_page ? s_mv_pos % 8 : -1, mt ? mt->name : "");
            } else render_shelf_set_move(false, -1, NULL);
            render_shelf(s_shelf_page, TANK_W, sl, s_sh_page + 1, shelf_pages());
            if (s_sh_tlnote) render_shelf_lock_note(s_shelf_page, TANK_W);
            const shelf_tank_t *t = sh_card_tank();
            const char *card_kind = !t ? "" : t->type == SHELF_TYPE_JELLY ? "JELLY TANK"
                : t->type == SHELF_TYPE_PIRANHA ? "PIRANHA TANK" : t->type == SHELF_TYPE_MINNOWS ? "MINNOW TANK" : "FISH TANK";
            if (s_sh_card == SH_CARD_GLASS) card_thumb = s_shelf_thumb;
            if (t && s_sh_ren) { s_shr_thumb = card_thumb; render_shelf_rename(s_shelf_page, TANK_W, NULL, &s_shr, 1, 0); }
            else if (t && s_sh_rm) { s_shr_thumb = card_thumb; render_shelf_remove(s_shelf_page, TANK_W, NULL, 0, NULL, 0, 1); }
            else if (t && s_sh_card == SH_CARD_GLASS) {
                shelf_slot_t cs = { SHELF_NOW, t->name, SHELF_TYPE_EXPERIMENTAL(t->type), card_thumb };
                render_shelf_card(s_shelf_page, TANK_W, &cs, card_kind, 0, -1);
            } else if (t) {
                shelf_slot_t cs = { t->time_mode == SHELF_TIME_PAUSED ? SHELF_PAUSED : SHELF_DORMANT, t->name,
                                    SHELF_TYPE_EXPERIMENTAL(t->type), card_thumb };
                int64_t now = clock_port_now_unix(), d = now > t->shelved_unix ? (now - t->shelved_unix) / 86400 : 0;
                render_shelf_card(s_shelf_page, TANK_W, &cs, card_kind, (int)d, -1);
            }
        }
        s_shelf_baked = 1;
    }
    render_shelf_card_swapping(-1);
    memcpy(out, s_shelf_page, (size_t)TANK_W * TANK_H * 2);
    if (swap_t > SWAP_PULSE_S + SWAP_FADE_S) { memset(out, 0, (size_t)TANK_W * TANK_H * 2); s_swap_go = 1; }
    else if (swap_t > SWAP_PULSE_S) render_fade(out, TANK_W, (int)(256 * (1 - (swap_t - SWAP_PULSE_S) / SWAP_FADE_S)));
    if (s_sh_rm && !s_sh_lib && sh_card_tank()) {
        shelf_slot_t cs = { SHELF_DORMANT, sh_card_tank()->name, false, s_shr_thumb };
        render_shelf_remove(out, TANK_W, &cs, s_rm_refund, s_rm_n, s_rm_hold, 2);
    }
    if (s_sh_ren && !s_sh_lib) {
        shelf_slot_t cs = { SHELF_DORMANT, "", false, s_shr_thumb };
        render_shelf_rename(out, TANK_W, &cs, &s_shr, 2, tank.clock);
    }
}

static void shelf_tap(float x, float y) {
    if (s_swap_i >= 0) return;
    s_shelf_baked = 0;
    if (s_sh_tlnote) { s_sh_tlnote = 0; touch_port_shelf_back(); return; }
    if (s_sh_moving) {
        int r = render_shelf_tap(x, y);
        if (r == SHELF_TAP_LIBRARY) { s_sh_moving = 0; touch_port_shelf_back(); }
        else if (r == SHELF_TAP_PREV && s_sh_page > 0) s_sh_page--;
        else if (r == SHELF_TAP_NEXT && s_sh_page < shelf_pages() - 1) s_sh_page++;
        else if (r >= SHELF_TAP_SLOT0) {
            int to = s_sh_page * 8 + r - SHELF_TAP_SLOT0, i = shelf_at_pos(s_mv_pos);
            bool ok = to == s_mv_pos || shelf_move(i, to);
            s_sh_moving = 0; touch_port_shelf_back();
            if (ok && to != s_mv_pos) tank_emit(TEV_CONFIRM, -1);
        }
        return;
    }
    if (s_sh_lib) {
        if (s_sh_note) {
            int r = render_library_note_tap(x, y);
            if (r == LNOTE_TAP_OK || r == LNOTE_TAP_OUTSIDE) s_sh_note = 0;
            return;
        }
        int r = render_library_tap(x, y, 2);
        if (r == LIB_TAP_PREV || r == LIB_TAP_NEXT) { s_lib_pg = r == LIB_TAP_NEXT; tank_emit(TEV_WHEEL_TICK, -1); return; }
        if (r == LIB_TAP_BACK) { s_sh_lib = 0; touch_port_shelf_back(); return; }
        if (s_lib_pg == 1 && (r == LIB_TAP_ROW0 || r == LIB_TAP_ROW0 + 1)) { s_sh_note = 1; return; }
        if (r == LIB_TAP_ROW0 + 1) { s_sh_note = 1; return; }
        if (r != LIB_TAP_ROW0) return;
        int price = shelf_price();
        if (tank.sd_balance < price || shelf_free_places() < 1) return;
        int i = price > 0 ? progression_buy_tank(&tank, price, clock_port_now_unix())
                          : shelf_new(SHELF_TYPE_FISH, clock_port_now_unix());
        if (i < 0) return;
        s_sh_lib = 0; s_sh_page = shelf_get(i)->pos / 8; touch_port_shelf_back();
        return;
    }
    if (s_sh_card >= 0 || s_sh_card == SH_CARD_GLASS) {
        int r = render_shelf_card_tap(x, y), i = s_sh_card;
        if (r == SHC_TAP_OUTSIDE) { s_sh_card = -1; touch_port_shelf_back(); }
        else if (r == SHC_TAP_RENAME) { s_sh_ren = 1; render_shelf_rename_begin(&s_shr, sh_card_tank()->name); }
        else if (i == SH_CARD_GLASS) { }
        else if (r == SHC_TAP_DORMANT || r == SHC_TAP_PAUSED) {
            int mode = r == SHC_TAP_PAUSED ? SHELF_TIME_PAUSED : SHELF_TIME_DORMANT;
            shelf_set_time(i, mode, clock_port_now_unix());
        } else if (r == SHC_TAP_SWAP) { s_swap_i = i; s_swap_t0 = clock_us; s_swap_go = 0; }
        else if (r == SHC_TAP_MORE) {
            s_sh_rm = 1; s_rm_refund = shelf_refund_value(i, s_rm_n); s_rm_hold = 0; s_rm_t0 = 0; s_rm_down = 1; s_rm_press = SHM_TAP_NONE;
        }
        return;
    }
    int r = render_shelf_tap(x, y);
    if (r == SHELF_TAP_CLOSE) shelf_close();
    else if (r == SHELF_TAP_TOUCH_LOCK) {
        int on = !touch_port_touch_lock();
        touch_port_set_touch_lock(on);
        tank_emit(TEV_CONFIRM, -1);
        if (on) s_sh_tlnote = 1;
    } else if (r == SHELF_TAP_SETTINGS) {
        if (!touch_port_touch_lock()) { shelf_close(); touch_port_show_settings(true); touch_port_settings_from_shelf(); }
    } else if (r == SHELF_TAP_LIBRARY) { s_sh_lib = 1; s_lib_pg = 0; }
    else if (r == SHELF_TAP_PREV && s_sh_page > 0) s_sh_page--;
    else if (r == SHELF_TAP_NEXT && s_sh_page < shelf_pages() - 1) s_sh_page++;
    else if (r >= SHELF_TAP_SLOT0) {
        int at = shelf_at_pos(s_sh_page * 8 + r - SHELF_TAP_SLOT0);
        if (at == -2) { s_sh_lib = 1; s_lib_pg = 0; }
        else if (at == -1) s_sh_card = SH_CARD_GLASS;
        else if (at >= 0) s_sh_card = at;
    }
}

static void shelf_rename_poll(void) {
    if (!s_sh_ren || !touch_port_shelf()) return;
    float x, y; int down = touch_port_finger(&x, &y);
    int r = render_shelf_rename_touch(&s_shr, x, y, down);
    if (r == SHR_TICK) tank_emit(TEV_WHEEL_TICK, -1);
    else if (r == SHR_CANCEL) { s_sh_ren = 0; s_shelf_baked = 0; }
    else if (r == SHR_DONE) {
        char nm[24]; render_shelf_rename_name(&s_shr, nm, sizeof nm);
        shelf_rename(sh_card_index(), nm);
        s_sh_ren = 0; s_shelf_baked = 0; tank_emit(TEV_CONFIRM, -1);
    }
}

static void shelf_remove_poll(void) {
    if (!s_sh_rm || !touch_port_shelf()) return;
    float x, y; int down = touch_port_finger(&x, &y);
    int h = render_shelf_remove_hit(x, y);
    if (down && !s_rm_down) { s_rm_press = h; s_rm_t0 = h == SHM_TAP_HOLD ? clock_us : 0; }
    if (down && s_rm_t0) {
        if (h != SHM_TAP_HOLD) { s_rm_t0 = 0; s_rm_hold = 0; }
        else s_rm_hold = (float)(clock_us - s_rm_t0) / (SHM_HOLD_S * 1e6f);
    }
    if (s_rm_hold >= 1.0f) {
        int i = s_sh_card;
        if (i >= 0) progression_remove_tank(&tank, i);
        s_sh_rm = 0; s_sh_card = -1; s_rm_t0 = 0; s_rm_hold = 0; s_shelf_baked = 0;
        touch_port_spend_press();
        if (s_sh_page > shelf_pages() - 1) s_sh_page = shelf_pages() - 1;
    } else if (!down && s_rm_down) {
        if (s_rm_t0) { s_rm_t0 = 0; s_rm_hold = 0; }
        else if ((h == SHM_TAP_BACK && s_rm_press == SHM_TAP_BACK) || (h == SHM_TAP_OUTSIDE && s_rm_press == SHM_TAP_OUTSIDE)) {
            s_sh_rm = 0; s_shelf_baked = 0;
        }
    }
    s_rm_down = down;
}

static void shelf_hold_poll(void) {
    float x, y; int down = touch_port_finger(&x, &y);
    if (!touch_port_shelf() || s_sh_lib || s_sh_card != -1 || s_sh_ren || s_sh_rm || s_sh_moving) {
        s_hold_t0 = 0; s_hold_down = down; return;
    }
    if (down && !s_hold_down) { s_hold_t0 = clock_us; s_hold_x = x; s_hold_y = y; }
    if (down && s_hold_t0 && ((x - s_hold_x) * (x - s_hold_x) + (y - s_hold_y) * (y - s_hold_y) > 24 * 24)) s_hold_t0 = 0;
    if (down && s_hold_t0 && clock_us - s_hold_t0 > 700000) {
        s_hold_t0 = 0;
        int r = render_shelf_tap(s_hold_x, s_hold_y);
        if (r >= SHELF_TAP_SLOT0) {
            int pos = s_sh_page * 8 + r - SHELF_TAP_SLOT0, at = shelf_at_pos(pos);
            if (at != -2) {
                s_sh_moving = 1; s_mv_pos = pos; s_shelf_baked = 0; tank_emit(TEV_WHEEL_TICK, -1);
                touch_port_spend_press();
            }
        }
    }
    s_hold_down = down;
}

static void apply_shop(int r) {
    if (r == SHOP_TAP_LAB) { touch_port_show_shop(false); setup_begin_lab(&tank); }
    else if (r >= SHOP_TAP_BG_USE) progression_bg_use(&tank, r - SHOP_TAP_BG_USE);
    else if (r >= SHOP_TAP_BG_BUY) progression_bg_buy(&tank, r - SHOP_TAP_BG_BUY);
    else if (r >= SHOP_TAP_PLACE) {
        int item = r - SHOP_TAP_PLACE;
        if (progression_unshelve(&tank, item) && tank_decor_placeable(item)) {
            touch_port_show_shop(false); setup_begin_place(&tank, item);
        }
    } else if (r >= SHOP_TAP_SHELVE) progression_shelve(&tank, r - SHOP_TAP_SHELVE);
    else if (r >= SHOP_TAP_FRY) {
        if (progression_buy_fry(&tank, r - SHOP_TAP_FRY)) touch_port_show_shop(false);
    } else if (r >= SHOP_TAP_SELL) progression_sell(&tank, r - SHOP_TAP_SELL);
    else if (r >= SHOP_TAP_MOVE) {
        touch_port_show_shop(false); setup_begin_place(&tank, r - SHOP_TAP_MOVE);
    } else if (r == SHOP_TAP_BUY + SHOP_ITEM_LAB) progression_lab_buy(&tank);
    else if (r == SHOP_TAP_BUY + SHOP_ITEM_BREED) progression_breed_buy(&tank);
    else if (r >= SHOP_TAP_BUY) {
        int item = r - SHOP_TAP_BUY;
        int had = progression_stage(&tank, item);
        if (progression_buy(&tank, item) && tank_decor_placeable(item) && !had) {
            touch_port_show_shop(false); setup_begin_place(&tank, item);
        }
    }
}

static void keeper_after_poll(float dt) {
    int ans = touch_port_confirm_take();
    if (ans == RESET_ANS_ERASE || ans == RESET_ANS_ERASE_WIFI) {
        progression_erase_all(&tank, (uint32_t)clock_us ^ 0xC0FFEEu, ans == RESET_ANS_ERASE_WIFI, NULL);
        tank_init(&tank, (uint32_t)time(NULL) ^ 0xC0FFEEu);
        shelf_boot(clock_port_now_unix());
        progression_boot(&tank);
        notice_sync(&tank);
        setup_begin(&tank);
    } else if (ans > 0) {
        progression_reset(&tank, (uint32_t)clock_us ^ 0xC0FFEEu);
        notice_sync(&tank);
        if (touch_port_shelf()) shelf_close();
        setup_begin(&tank);
    }
    int v = 0, w = touch_port_take_setting(&v);
    if (touch_port_take_shelf_return() && !touch_port_shelf()) {
        shelf_toggle();
        s_shelf_from_ms = s_shelf_want;
    }
    if (w == SET_TAP_TANKS) { shelf_toggle(); s_shelf_from_ms = s_shelf_want; }
    (void)touch_port_take_adv();
    (void)touch_port_take_update();
    adv_tick(dt);
    if (s_swap_i >= 0 && !touch_port_shelf()) { s_swap_i = -1; s_swap_go = 0; }
    if (s_swap_go) { int i = s_swap_i; s_swap_go = 0; s_swap_i = -1; shelf_swap_in(i); s_shelf_baked = 0; }
    float sx, sy; int64_t sp;
    if (touch_port_take_shelf_tap(&sx, &sy, &sp) && !s_sh_ren && !s_sh_rm) shelf_tap(sx, sy);
    shelf_rename_poll(); shelf_remove_poll(); shelf_hold_poll();
    int r = touch_port_take_shop();
    if (r) apply_shop(r);
    tank.hold_light = (setup_active() && !setup_is_about()) || touch_port_confirm_up();
    tank.ui_cover = tank.hold_light || touch_port_milestones() || touch_port_settings() || touch_port_updates()
        || touch_port_shop() || touch_port_collection() || touch_port_battery() || touch_port_shelf() || adv_up();
    if (!touch_port_confirm_up()) {
        int nb = setup_poll_birth(&tank);
        if (nb >= 0) touch_port_dismiss();
    }
}

/* One awake frame, as the firmware's frame loop: the tank, then growth, births, badges and sand dollars. */
static void step(float dt) {
    if (asleep) return;                      /* the whole sleep is lived at the wake (sleep_end) */
    tank_tick(&tank, dt, brain());
    progression_tick(&tank, dt);
}

/* Sleep as the boards do it: save, stop, and live the real time away in one stretch at the wake, so overnight
 * growth and the full-night badge count. Nothing saves in between: the save's stamp is when sleep began, so a
 * restart while asleep lives the same stretch at the boot (progression_wake). */
static double slept_from;

static void sleep_begin(void) {
    if (asleep) return;
    progression_save(&tank);
    slept_from = now_s();
    asleep = 1;
}

static void sleep_end(void) {
    if (!asleep) return;
    double s = now_s() - slept_from;
    if (s > PROGRESSION_SLEEP_CAP_S) s = PROGRESSION_SLEEP_CAP_S;
    asleep = 0;
    progression_slept(&tank, (float)s);
    progression_woke(&tank);
}

static void draw(void) {
    render_frame_begin();
    touch_port_poll(&tank);
    int sel = touch_port_selected();
    int page = 0;
    if (s_shelf_want && !touch_port_shelf()) {
        int tw, th; render_shelf_thumb_size(&tw, &th);
        if (!s_shelf_thumb) s_shelf_thumb = must_alloc((size_t)tw * th * 2);
        render_tank(&tank, fb, TANK_W);
        render_shelf_thumb(fb, s_shelf_thumb);
        touch_port_show_shelf(true);
        s_shelf_want = 0; s_shelf_baked = 0;
    }
    if (!touch_port_shelf() && !s_shelf_want) shelf_free();
    if (touch_port_shelf()) { shelf_render(fb); sel = -1; page = 1; }
    else if (adv_up()) { adv_render(fb, TANK_W); sel = -1; page = 1; }
    else if (setup_lab_black()) { render_lab_page(&tank, fb, TANK_W, tank.clock); sel = -1; page = 1; }
    else if (setup_evo_black()) { render_evo_held(&tank, fb, TANK_W, tank.clock); sel = -1; page = 1; }
    else if (setup_is_about()) { render_keeper_about(&tank, fb, TANK_W, tank.clock); sel = -1; page = 1; }
    else if (touch_port_milestones()) { render_milestones(&tank, fb, TANK_W); sel = -1; page = 1; }
    else if (touch_port_settings()) { render_settings(&tank, fb, TANK_W, 70, 0); sel = -1; page = 1; }
    else if (touch_port_updates()) { render_updates_page(fb, TANK_W); sel = -1; page = 1; }
    else if (touch_port_shop()) { render_shop(&tank, fb, TANK_W); sel = -1; page = 1; }
    else if (touch_port_collection()) { render_collection(&tank, fb, TANK_W); sel = -1; page = 1; }
    else {
        render_tank(&tank, fb, TANK_W);
        render_sd_toast(&tank, fb, TANK_W);
    }
    if (sel >= 0) render_stats_card(&tank, sel, fb, TANK_W);
    if (!page) { render_tool_chip(&tank, sel, fb, TANK_W); render_breed_card(&tank, fb, TANK_W); }
    touch_port_set_pill(false);
    if (!touch_port_milestones() && !touch_port_settings() && !touch_port_updates() && !touch_port_shop()
        && !touch_port_collection() && !touch_port_shelf() && !adv_up()
        && !setup_is_about() && !setup_evo_black()) {
        const notice_t *nt = notice_current();
        if (nt) render_notice(&tank, fb, TANK_W, nt->kind, nt->fish, nt->bit, 1.0f - nt->age / NOTICE_UP_S);
    }
    if (!touch_port_milestones() && !touch_port_settings() && !touch_port_updates() && !touch_port_shop()
        && !touch_port_collection() && !touch_port_battery() && !touch_port_shelf() && !adv_up() && !setup_active())
        render_give_modal(&tank, fb, TANK_W);
    render_gift(&tank, fb, TANK_W);
    if (touch_port_lock_hint() && !touch_port_shelf() && !setup_evo_black())
        render_touch_lock_hint(fb, TANK_W);
    if (setup_active() && !setup_is_about() && !setup_lab_black() && !setup_evo_black())
        render_setup(&tank, fb, TANK_W, tank.clock);
    if (touch_port_confirm_up())
        render_reset_prompt(fb, TANK_W, touch_port_confirm_frac());
}

static void pack_frame(void) {
    frame_bin[0] = 'P'; frame_bin[1] = 'T'; frame_bin[2] = 'F'; frame_bin[3] = '1';
    frame_bin[4] = (unsigned char)(TANK_W & 255); frame_bin[5] = (unsigned char)(TANK_W >> 8);
    frame_bin[6] = (unsigned char)(TANK_H & 255); frame_bin[7] = (unsigned char)(TANK_H >> 8);
    memcpy(frame_bin + 8, fb, (size_t)TANK_W * TANK_H * 2);
    frame_len = 8 + TANK_W * TANK_H * 2;
    if (!frame_seq) frame_seq = (uint32_t)time(NULL) * 64u;   /* (faster than 64 frames a second never happens) */
    if (!++frame_seq) frame_seq = 1;
}

/* What each viewer drew last, so that only what moved since goes over the panel's USB link: a frame is 768 KB, what
 * moved in it some 6 KB. A viewer's next answer takes its last one's place; a fifth viewer takes the stalest. */
#define VIEWERS 4
static struct { uint32_t seq; unsigned long used; uint16_t px[TANK_W * TANK_H]; } seen[VIEWERS];
static unsigned char delta_bin[12 + TANK_W * TANK_H * 2 + 1024];

static int pack_delta(uint32_t since) {
    static unsigned long use;
    static uint16_t cur[TANK_W * TANK_H];
    const int n = TANK_W * TANK_H;
    int v = -1, old = 0;
    for (int i = 0; i < VIEWERS; i++) {
        if (since && seen[i].seq == since) v = i;
        if (seen[i].used < seen[old].used) old = i;
    }
    const int all = v < 0;
    if (all) v = old;
    const uint16_t *was = seen[v].px;
    memcpy(cur, frame_bin + 8, sizeof cur);
    memcpy(delta_bin, frame_bin, 8);
    delta_bin[2] = 'D';
    memcpy(delta_bin + 8, &frame_seq, 4);
    int len = 12, at = 0;                    /* at: the first pixel not yet told of */
    for (int i = 0; i < n;) {
        if (!all && cur[i] == was[i]) { i++; continue; }
        int end = i + 1;                     /* a gap of one or two is cheaper sent than skipped */
        for (int j = end; j < n && j - end < 3; j++) if (all || cur[j] != was[j]) end = j + 1;
        while (i - at > 65535) {
            const uint16_t h[2] = { 65535, 0 };
            memcpy(delta_bin + len, h, 4); len += 4; at += 65535;
        }
        if (end - i > 65535) end = i + 65535;
        const uint16_t h[2] = { (uint16_t)(i - at), (uint16_t)(end - i) };
        memcpy(delta_bin + len, h, 4); len += 4;
        memcpy(delta_bin + len, cur + i, (size_t)(end - i) * 2); len += (end - i) * 2;
        at = i = end;
    }
    memcpy(seen[v].px, cur, sizeof cur);
    seen[v].seq = frame_seq; seen[v].used = ++use;
    return len;
}

static void write_ppm(const char *path) {
    FILE *f = fopen(path, "wb");
    if (!f) die("cannot write frame");
    fprintf(f, "P6\n%d %d\n255\n", TANK_W, TANK_H);
    for (int i = 0; i < TANK_W * TANK_H; i++) {
        uint16_t p = fb[i];
        unsigned char rgb[3] = {
            (unsigned char)(((p >> 11) & 31) << 3),
            (unsigned char)(((p >> 5) & 63) << 2),
            (unsigned char)((p & 31) << 3),
        };
        fwrite(rgb, 1, 3, f);
    }
    fclose(f);
}

static int run_infer(void) {
    if (!llm_ok) { fprintf(stderr, "tankhost: model not loaded (%s)\n", model_path); return 1; }
    if (tank.n_fish < 1) { fprintf(stderr, "tankhost: no fish to ask\n"); return 1; }
    for (int i = 0; i < 90; i++) step(1.0f / 30.0f);
    advisor_llm_debug(&tank, 0);
    if (advisor_core_damaged()) { fprintf(stderr, "tankhost: model damaged\n"); return 1; }
    return 0;
}

static int run_frame(const char *path, int do_infer) {
    boot_tank(1);
    caches();
    for (int i = 0; i < 90; i++) step(1.0f / 30.0f);
    draw();
    write_ppm(path);
    fprintf(stderr, "tankhost: wrote %s (%dx%d, %d fish, board %s)\n",
            path, TANK_W, TANK_H, tank.n_fish, PT_BOARD);
    if (do_infer) return run_infer();
    return 0;
}

static int finger_down, finger_x, finger_y;

/* Touch waits here for the loop, which takes at most one press or release a frame: a quick tap whose press and
 * release arrive together is still seen by touch_port_poll, as a finger down and then up. */
#define TOUCH_Q 64
static struct { char k; int x, y; } touch_q[TOUCH_Q];
static int touch_n;

static void touch_push(char k, int x, int y) {
    if (k == 'M' && touch_n && touch_q[touch_n - 1].k == 'M') touch_n--;   /* only where the finger is now */
    if (touch_n >= (k == 'M' ? TOUCH_Q - 8 : TOUCH_Q)) return;             /* (room kept for the release) */
    touch_q[touch_n].k = k; touch_q[touch_n].x = x; touch_q[touch_n].y = y;
    touch_n++;
}

static void touch_frame(void) {
    int i = 0, edge = 0;
    while (i < touch_n && !edge) {
        finger_x = touch_q[i].x; finger_y = touch_q[i].y;
        if (touch_q[i].k != 'M') { finger_down = touch_q[i].k == 'D'; edge = 1; }
        i++;
    }
    touch_n -= i;
    memmove(touch_q, touch_q + i, (size_t)touch_n * sizeof touch_q[0]);
    host_finger(finger_down, finger_x, finger_y);
}

static void apply_cmd(const char *buf) {
    char k = 0; float x = 0, y = 0; int s = 0;
    if (sscanf(buf, " %c %f %f", &k, &x, &y) < 1) return;
    if (k == 'D' || k == 'd') touch_push('D', (int)x, (int)y);
    else if (k == 'M' || k == 'm') touch_push('M', (int)x, (int)y);
    else if (k == 'U' || k == 'u') touch_push('U', (int)x, (int)y);
    else if (k == 'T' || k == 't') { touch_push('D', (int)x, (int)y); touch_push('U', (int)x, (int)y); }
    else if ((k == 'S' || k == 's') && sscanf(buf, " %c %d", &k, &s) == 2) {
        if (s) sleep_begin(); else sleep_end();
    } else if (k == 'Q' || k == 'q') {
        if (!asleep) progression_save(&tank);   /* asleep: the save from when sleep began stands */
        running = 0;
    }
}

static void read_cmds_stdin(void) {
#ifdef _WIN32
    HANDLE h = GetStdHandle(STD_INPUT_HANDLE);
    DWORD avail = 0;
    if (!PeekNamedPipe(h, NULL, 0, NULL, &avail, NULL) && GetLastError() != ERROR_BROKEN_PIPE) {
        /* console: nothing to peek */
        return;
    }
    if (!avail) return;
#endif
    static char buf[128];
    static int n;
    int c;
    while ((c = getchar()) != EOF) {
        if (c == '\r') continue;
        if (c != '\n') { if (n < (int)sizeof buf - 1) buf[n++] = (char)c; continue; }
        buf[n] = 0; n = 0;
        apply_cmd(buf);
    }
}

static void write_frame_bin(void) {
    fwrite(frame_bin, 1, (size_t)frame_len, stdout);
    fflush(stdout);
}

static int send_all(sock_t fd, const void *buf, int n) {
    const char *p = buf;
    while (n > 0) {
#ifdef _WIN32
        int w = send(fd, p, n, 0);
#else
        int w = (int)send(fd, p, (size_t)n, MSG_NOSIGNAL);   /* a viewer that hung up must not end the tank */
#endif
        if (w <= 0) return -1;
        p += w; n -= w;
    }
    return 0;
}

static void http_reply(sock_t fd, int code, const char *type, const void *body, int n) {
    char hdr[256];
    int h = snprintf(hdr, sizeof hdr,
        "HTTP/1.1 %d %s\r\nContent-Type: %s\r\nContent-Length: %d\r\nConnection: close\r\nCache-Control: no-store\r\n\r\n",
        code, code == 200 ? "OK" : "ERR", type, n);
    send_all(fd, hdr, h);
    if (n) send_all(fd, body, n);
}

static sock_t listen_http(const char *hostport) {
    char host[64] = "127.0.0.1";
    int port = 8029;
    const char *colon = strrchr(hostport, ':');
    if (colon) {
        size_t n = (size_t)(colon - hostport);
        if (n >= sizeof host) n = sizeof host - 1;
        memcpy(host, hostport, n); host[n] = 0;
        port = atoi(colon + 1);
    } else if (hostport[0]) port = atoi(hostport);
#ifdef _WIN32
    WSADATA wsa; WSAStartup(MAKEWORD(2, 2), &wsa);
#endif
    sock_t fd = socket(AF_INET, SOCK_STREAM, 0);
    if (fd == SOCK_BAD) die("socket");
    int yes = 1;
    setsockopt(fd, SOL_SOCKET, SO_REUSEADDR, (const char *)&yes, sizeof yes);
    struct sockaddr_in a; memset(&a, 0, sizeof a);
    a.sin_family = AF_INET;
    a.sin_port = htons((unsigned short)port);
    if (inet_pton(AF_INET, host, &a.sin_addr) != 1) die("bad --http host");
    if (bind(fd, (struct sockaddr *)&a, sizeof a) != 0) die("bind --http");
    if (listen(fd, 8) != 0) die("listen --http");
    fprintf(stderr, "tankhost: http %s:%d\n", host, port);
    return fd;
}

static sock_t g_listen = SOCK_BAD;
static void serve_http(sock_t ls);

#ifdef _WIN32
static DWORD WINAPI http_thread(LPVOID unused) {
    (void)unused;
    serve_http(g_listen);
    return 0;
}
#else
static void *http_thread(void *unused) {
    (void)unused;
    serve_http(g_listen);
    return NULL;
}
#endif

static void start_http_thread(sock_t ls) {
    g_listen = ls;
#ifdef _WIN32
    HANDLE th = CreateThread(NULL, 0, http_thread, NULL, 0, NULL);
    if (!th) die("http thread");
    CloseHandle(th);
#else
    pthread_t th;
    if (pthread_create(&th, NULL, http_thread, NULL) != 0) die("http thread");
    pthread_detach(th);
#endif
}

static void serve_http(sock_t ls) {
    for (;;) {
        sock_t c = accept(ls, NULL, NULL);
        if (c == SOCK_BAD) {
#ifndef _WIN32
            if (errno == EINTR || errno == ECONNABORTED) continue;   /* that viewer left, not the socket */
#endif
            break;
        }
#ifdef _WIN32
        DWORD tv = 2000;
        setsockopt(c, SOL_SOCKET, SO_RCVTIMEO, (const char *)&tv, sizeof tv);
#else
        struct timeval tv; tv.tv_sec = 2; tv.tv_usec = 0;
        setsockopt(c, SOL_SOCKET, SO_RCVTIMEO, &tv, sizeof tv);
#endif
        char req[4096];
        int n = 0;
        while (n < (int)sizeof req - 1) {
#ifdef _WIN32
            int r = recv(c, req + n, (int)sizeof req - 1 - n, 0);
#else
            int r = (int)recv(c, req + n, sizeof req - 1 - (size_t)n, 0);
#endif
            if (r <= 0) break;
            n += r; req[n] = 0;
            if (strstr(req, "\r\n\r\n")) break;
        }
        req[n] = 0;
        char method[8] = "", path[64] = "";
        sscanf(req, "%7s %63s", method, path);
        char *qs = strchr(path, '?');
        const char *since = qs ? strstr(qs + 1, "since=") : NULL;
        if (qs) *qs = 0;
        char *hdr_end = strstr(req, "\r\n\r\n");
        const char *body = hdr_end ? hdr_end + 4 : "";
        int need = 0;
        const char *cl = strstr(req, "Content-Length:");
        if (!cl) cl = strstr(req, "content-length:");
        if (cl) need = atoi(cl + 15);
        if (need < 0) need = 0;
        if (hdr_end) {
            int have = n - (int)(body - req);
            while (have < need && n < (int)sizeof req - 1) {
#ifdef _WIN32
                int r = recv(c, req + n, (int)sizeof req - 1 - n, 0);
#else
                int r = (int)recv(c, req + n, sizeof req - 1 - (size_t)n, 0);
#endif
                if (r <= 0) break;
                n += r; req[n] = 0;
                body = strstr(req, "\r\n\r\n");
                body = body ? body + 4 : req + n;
                have = n - (int)(body - req);
            }
        }
        if (!strcmp(path, "/ping") || !strcmp(path, "/status")) {
            char js[160];
            lock();
            int k = snprintf(js, sizeof js, "{\"ok\":true,\"asleep\":%d,\"fish\":%d,\"w\":%d,\"h\":%d}\n",
                             asleep, tank.n_fish, TANK_W, TANK_H);
            unlock();
            http_reply(c, 200, "application/json", js, k);
        } else if (!strcmp(path, "/frame")) {
            static unsigned char whole[sizeof frame_bin];
            lock();                          /* taken quickly, sent unlocked: a slow viewer must not slow the tank */
            int k = frame_len;
            if (since) k = pack_delta((uint32_t)strtoul(since + 6, NULL, 10));
            else memcpy(whole, frame_bin, (size_t)k);
            unlock();
            http_reply(c, 200, "application/octet-stream", since ? delta_bin : whole, k);
        } else if (!strcmp(path, "/touch") || !strcmp(path, "/sleep") || !strcmp(path, "/quit")) {
            lock();
            apply_cmd(!strcmp(path, "/quit") ? "Q" : body);
            unlock();
            http_reply(c, 200, "text/plain", "ok\n", 3);
        } else {
            http_reply(c, 404, "text/plain", "no\n", 3);
        }
        sock_close(c);
    }
}

static void on_stop(int sig) { (void)sig; stopped = 1; running = 0; }

static int run_loop(int live_stdout, sock_t http) {
#ifdef _WIN32
    if (live_stdout) {
        _setmode(_fileno(stdin), _O_BINARY);
        _setmode(_fileno(stdout), _O_BINARY);
    }
#else
    if (live_stdout) fcntl(STDIN_FILENO, F_SETFL, fcntl(STDIN_FILENO, F_GETFL) | O_NONBLOCK);
#endif
    boot_tank(0);
    caches();
    lock_init();
    draw();
    pack_frame();
    if (http_mode && g_listen != SOCK_BAD) start_http_thread(g_listen);
    signal(SIGTERM, on_stop);
    signal(SIGINT, on_stop);
    double last = now_s();
    double save_at = last + 30;
    while (running) {
        if (live_stdout) read_cmds_stdin();
        double t = now_s();
        float dt = (float)(t - last);
        if (dt < 0.001f) dt = 0.001f;
        if (dt > 0.1f) dt = 0.1f;
        last = t;
        clock_us += (int64_t)(dt * 1e6);
        host_clock_set_us(clock_us);
        lock();
        touch_frame();
        if (!asleep) {
            touch_port_poll(&tank);
            keeper_after_poll(dt);
        }
        step(dt);
        if (!asleep) {
            draw();
            notice_tick(&tank, dt, tank.ui_cover || setup_holds_notices(&tank)
                || render_give_modal_step(&tank) != RENDER_GM_OFF || render_gift_up(&tank));
            pack_frame();
        }
        if (live_stdout && !asleep) write_frame_bin();
        if (!asleep && t >= save_at) { progression_save(&tank); save_at = t + 30; }
        unlock();
        int spent = (int)((now_s() - t) * 1000);   /* 30 frames a second, however long this one took */
        sleep_ms(asleep ? 200 : spent < 28 ? 33 - spent : 5);
    }
    if (stopped && !asleep) { lock(); progression_save(&tank); unlock(); }   /* (asleep: as Q) */
    return 0;
}

static void usage(void) {
    fprintf(stderr,
            "usage: tankhost [--model DIR] [--save FILE] --frame FILE.ppm [--infer]\n"
            "       tankhost [--model DIR] [--save FILE] --infer\n"
            "       tankhost [--model DIR] [--save FILE] --live\n"
            "       tankhost [--model DIR] [--save FILE] --http 127.0.0.1:8029\n");
}

int main(int argc, char **argv) {
    const char *frame = NULL;
    const char *http = NULL;
    int do_infer = 0, live = 0;
    const char *model_dir = "../model/out";
    for (int i = 1; i < argc; i++) {
        if (!strcmp(argv[i], "--model") && i + 1 < argc) model_dir = argv[++i];
        else if (!strcmp(argv[i], "--save") && i + 1 < argc) {
#ifdef _WIN32
            _putenv_s("POCKET_TANK_SAVE", argv[++i]);
#else
            setenv("POCKET_TANK_SAVE", argv[++i], 1);
#endif
        } else if (!strcmp(argv[i], "--frame") && i + 1 < argc) frame = argv[++i];
        else if (!strcmp(argv[i], "--infer")) do_infer = 1;
        else if (!strcmp(argv[i], "--live")) live = 1;
        else if (!strcmp(argv[i], "--http") && i + 1 < argc) http = argv[++i];
        else { usage(); return 2; }
    }
    set_model_paths(model_dir);
    llm_ok = advisor_llm_init(model_path, tok_path);
    fprintf(stderr, "tankhost: %s, world %dx%d, algae %dx%d=%d\n",
            llm_ok ? "model loaded" : "rules brain (no model)",
            TANK_W, TANK_H, ALGAE_COLS, ALGAE_ROWS, ALGAE_CELLS);

    if (http) {
        http_mode = 1;
        sock_t ls = listen_http(http);
        g_listen = ls;
        int rc = run_loop(0, SOCK_BAD);
        sock_close(ls);
        return rc;
    }
    if (live) return run_loop(1, SOCK_BAD);
    if (frame) return run_frame(frame, do_infer);
    if (do_infer) {
        boot_tank(1);
        return run_infer();
    }
    usage();
    return 2;
}
