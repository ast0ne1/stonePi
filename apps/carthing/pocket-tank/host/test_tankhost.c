/* test_tankhost.c - the helper's loop against the author's rules: `make check`.
 * Uses the rules brain (no model) and a scratch save given on the command line. */
#define main tankhost_main
#include "tankhost.c"
#undef main
#ifdef _WIN32
#include <direct.h>
#else
#include <sys/stat.h>
#endif

static int fails;
static void check(const char *what, int ok) {
    printf("%s  %s\n", ok ? "ok  " : "FAIL", what);
    if (!ok) fails++;
}
static int grown(void) {
    int s = 0;
    for (int i = 0; i < tank.n_fish; i++) s += tank.fish[i].stage;
    return s;
}
static size_t slurp(const char *p, uint8_t *out) {
    FILE *f = fopen(p, "rb");
    if (!f) return 0;
    size_t n = fread(out, 1, SHELF_SAVE_MAX, f);
    fclose(f);
    return n;
}
/* one pass of run_loop, a thirtieth of a second */
static void frame(void) {
    clock_us += 33000; host_clock_set_us(clock_us);
    touch_frame();
    touch_port_poll(&tank); keeper_after_poll(0.033f);
    step(0.033f); draw();
}
/* taps on the first fish that opened its card, of ten */
static int taps(const char *press, int frames, const char *release) {
    int hit = 0;
    for (int n = 0; n < 10; n++) {
        touch_port_dismiss();
        for (int i = 0; i < 30; i++) frame();
        char c[64]; int seen = 0;
        snprintf(c, sizeof c, "%s %d %d", press, (int)tank.fish[0].x, (int)tank.fish[0].y); apply_cmd(c);
        for (int i = 0; i < frames; i++) frame();
        if (release) { c[0] = release[0]; apply_cmd(c); }
        for (int i = 0; i < 15; i++) { frame(); if (touch_port_selected() >= 0) seen = 1; }
        hit += seen;
    }
    touch_port_dismiss();
    return hit;
}
/* draws a /frame?since= answer as panel.js does; the pixels it told of, or -1 if it is not a whole one */
static int draw_delta(uint16_t *glass, int len) {
    int told = 0, at = 0, p = 12;
    if (memcmp(delta_bin, "PTD1", 4)) return -1;
    while (p < len) {
        uint16_t h[2]; memcpy(h, delta_bin + p, 4); p += 4;
        at += h[0];
        if (at + h[1] > TANK_W * TANK_H || p + h[1] * 2 > len) return -1;
        memcpy(glass + at, delta_bin + p, (size_t)h[1] * 2);
        p += h[1] * 2; at += h[1]; told += h[1];
    }
    return p == len ? told : -1;
}
static int same(const uint16_t *glass) { return !memcmp(glass, fb, (size_t)TANK_W * TANK_H * 2); }
static float hunger(void) { return tank.fish[0].hunger; }

int main(int argc, char **argv) {
    static char save[1024];
    if (argc < 2) { fprintf(stderr, "usage: test_tankhost SCRATCH.sav\n"); return 2; }
    snprintf(save, sizeof save, "POCKET_TANK_SAVE=%s", argv[1]);
    putenv(save);
    remove(argv[1]);
    boot_tank(1);

    /* touch: however fast the finger */
    caches();
    for (int i = 0; i < 300; i++) frame();
    check("a held tap opens a fish's card", taps("D", 3, "U") == 10);
    check("a tap inside one frame does too", taps("D", 0, "U") == 10);
    check("and the one-line tap", taps("T", 0, NULL) == 10);
    apply_cmd("D 10 10");
    for (int i = 0; i < 500; i++) { char c[32]; snprintf(c, sizeof c, "M %d 20", i); apply_cmd(c); }
    apply_cmd("U 499 20");
    frame(); frame();
    check("a long drag is not left behind", touch_n == 0 && finger_x == 499 && !finger_down);
    touch_port_dismiss();

    /* frames: only what moved is sent, and two viewers each end up with the whole picture */
    static uint16_t one[TANK_W * TANK_H], two[TANK_W * TANK_H];
    frame(); pack_frame();
    const int first = draw_delta(one, pack_delta(0)); uint32_t s1 = frame_seq;
    check("a new viewer gets every pixel", first == TANK_W * TANK_H && same(one));
    check("the same frame again is empty", pack_delta(s1) == 12);
    draw_delta(two, pack_delta(0)); uint32_t s2 = frame_seq;
    int ok = 1, most = 0;
    for (int i = 0; i < 200; i++) {
        frame(); pack_frame();
        int k = pack_delta(s1); s1 = frame_seq;
        if (draw_delta(one, k) < 0 || !same(one)) ok = 0;
        if (k > most) most = k;
        if (i % 7 == 0) { k = pack_delta(s2); s2 = frame_seq; if (draw_delta(two, k) < 0 || !same(two)) ok = 0; }
    }
    check("two viewers keep the true picture", ok);
    check("a frame is a fraction of the picture", most < TANK_W * TANK_H / 5);
    printf("      (largest of 200 frames: %d bytes of %d)\n", most, TANK_W * TANK_H * 2);
    check("an unknown frame gets every pixel", draw_delta(one, pack_delta(s1 + 999)) == TANK_W * TANK_H && same(one));
    s1 = frame_seq;                          /* the worst case still fits: every fourth pixel, then all */
    for (int i = 0; i < TANK_W * TANK_H; i += 4) fb[i] ^= 0xFFFF;
    pack_frame();
    int k = pack_delta(s1); s1 = frame_seq;
    check("scattered changes fit", k <= (int)sizeof delta_bin && draw_delta(one, k) >= 0 && same(one));
    for (int i = 0; i < TANK_W * TANK_H; i++) fb[i] ^= 0xFFFF;
    pack_frame();
    k = pack_delta(s1);
    check("a whole new picture fits", k <= (int)sizeof delta_bin && draw_delta(one, k) == TANK_W * TANK_H && same(one));

    /* awake: a tended tank grows up and earns */
    const int born = grown();
    for (int h = 0; h < 12; h++)
        for (int i = 0; i < 36000; i++) {
            step(0.1f);
            if (i % 9000 == 0) for (int k = 0; k < tank.n_fish; k++) tank.fish[k].hunger = 2;
        }
    check("fish grow while awake", grown() > born);
    check("the tank earns sand dollars", tank.sd_balance > 0);

    /* asleep: the real time away, in one stretch, at the wake */
    for (int k = 0; k < tank.n_fish; k++) tank.fish[k].hunger = 1;
    double clock = tank.clock;
    tank.tank_ms_bits &= ~TMS_FIRST_FULL_NIGHT;
    apply_cmd("S 1");
    for (int i = 0; i < 100; i++) step(0.1f);
    check("nothing moves while asleep", tank.clock == clock);
    slept_from -= 7 * 3600;                  /* seven hours ago */
    apply_cmd("S 0");
    check("the whole night is lived", tank.clock - clock > 7 * 3600 - 5 && tank.clock - clock < 7 * 3600 + 5);
    check("the fish wake hungry", hunger() > 5);
    check("a night earns the full-night badge", (tank.tank_ms_bits & TMS_FIRST_FULL_NIGHT) != 0);
    clock = tank.clock;
    apply_cmd("S 0");
    check("a second wake changes nothing", tank.clock == clock);

    /* saved: what was earned comes back */
    const int stage = grown(), dollars = tank.sd_balance;
    apply_cmd("Q");
    boot_tank(0);
    check("growth and dollars survive a restart", grown() >= stage && tank.sd_balance == dollars);

    /* a save that can't be written leaves the last one whole */
    char p[700]; size_t n;
    static uint8_t a[SHELF_SAVE_MAX], b[SHELF_SAVE_MAX];
    const size_t whole = slurp(argv[1], a);
    snprintf(p, sizeof p, "%s.tmp", argv[1]);
#ifdef _WIN32
    _mkdir(p);
#else
    mkdir(p, 0700);
#endif
    tank.sd_balance += 5;
    check("a refused save says so", !progression_save(&tank));
    n = slurp(argv[1], b);
    check("... and the last save is untouched", whole > 0 && n == whole && !memcmp(a, b, n));
    rmdir(p);
    check("the next save goes through", progression_save(&tank) && slurp(argv[1], b) == whole && memcmp(a, b, whole));

    /* a damaged save is kept, not written over */
    const uint32_t uid = tank.uid;
    FILE *f = fopen(argv[1], "wb"); fwrite(a, 1, 1000, f); fclose(f);
    time_t t0 = time(NULL);
    boot_tank(1);
    progression_save(&tank);
    n = 0;
    for (time_t t = t0; t <= time(NULL) && !n; t++) {
        snprintf(p, sizeof p, "%s.bad-%lld", argv[1], (long long)t);
        n = slurp(p, b);
    }
    check("a damaged save starts a new tank", tank.uid != uid);
    check("... and is kept beside it", n == 1000 && !memcmp(a, b, n));
    remove(p);
    t0 = time(NULL);
    boot_tank(0);
    snprintf(p, sizeof p, "%s.bad-%lld", argv[1], (long long)t0);
    check("a good save is not", slurp(p, b) == 0);
    remove(argv[1]);
    printf("%d failed\n", fails);
    return fails != 0;
}
