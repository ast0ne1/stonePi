/* Stand-in ESP-IDF, board and chip for the Car Thing tankhost.
 * The real firmware touch port (fw/touch_port_ft3168.c) runs against this. */
#include "host_board.h"
#include "host_esp.h"
#include "board_pins.h"
#include "link_dev.h"
#include "render.h"
#include "tank.h"

#include <stdarg.h>
#include <stdio.h>
#include <string.h>
#ifdef _WIN32
#include <windows.h>
#else
#include <time.h>
#endif

static int64_t g_now;
static bool g_down;
static int g_rx, g_ry;

void host_clock_set_us(int64_t us) { g_now = us; }
void host_finger(int down, int x, int y) {
    g_down = down != 0;
    if (x < 0) x = 0;
    if (y < 0) y = 0;
    if (x > TANK_W - 1) x = TANK_W - 1;
    if (y > TANK_H - 1) y = TANK_H - 1;
    g_rx = x;
    g_ry = y;
}

int64_t esp_timer_get_time(void) { return g_now; }
void host_log(const char *tag, const char *fmt, ...) {
    (void)tag;
    (void)fmt;
}

struct host_i2c_bus { int unused; };
struct host_i2c_dev { uint16_t addr; };
struct host_tp { int unused; };
struct host_io { int unused; };
static struct host_i2c_bus g_bus;
static struct host_i2c_dev g_dev[4];
static int g_ndev;
static struct host_tp g_tp;
static struct host_io g_io;

i2c_master_bus_handle_t board_i2c_bus(void) { return &g_bus; }
esp_err_t i2c_master_probe(i2c_master_bus_handle_t b, uint16_t a, int t) {
    (void)b; (void)a; (void)t; return ESP_OK;
}
esp_err_t i2c_master_bus_add_device(i2c_master_bus_handle_t b, const i2c_device_config_t *c, i2c_master_dev_handle_t *d) {
    (void)b;
    if (g_ndev >= 4) return ESP_FAIL;
    g_dev[g_ndev].addr = c->device_address;
    *d = &g_dev[g_ndev++];
    return ESP_OK;
}
esp_err_t i2c_master_transmit(i2c_master_dev_handle_t d, const uint8_t *w, size_t n, int t) {
    (void)d; (void)w; (void)n; (void)t; return ESP_OK;
}
esp_err_t i2c_master_transmit_receive(i2c_master_dev_handle_t d, const uint8_t *w, size_t wn, uint8_t *r, size_t rn, int t) {
    (void)w; (void)wn; (void)t;
    memset(r, 0, rn);
    if (d->addr == I2C_ADDR_FT3168 && rn >= 5) {
        if (g_down) {
            r[0] = 1;
            r[1] = (uint8_t)((g_rx >> 8) & 15);
            r[2] = (uint8_t)g_rx;
            r[3] = (uint8_t)((g_ry >> 8) & 15);
            r[4] = (uint8_t)g_ry;
        }
        return ESP_OK;
    }
    return ESP_FAIL;
}
esp_err_t gpio_config(const gpio_config_t *c) { (void)c; return ESP_OK; }
esp_err_t gpio_sleep_sel_dis(gpio_num_t p) { (void)p; return ESP_OK; }
esp_err_t gpio_set_level(gpio_num_t p, uint32_t l) { (void)p; (void)l; return ESP_OK; }
void vTaskDelay(int ticks) { (void)ticks; }
esp_err_t esp_lcd_new_panel_io_i2c(i2c_master_bus_handle_t b, const esp_lcd_panel_io_i2c_config_t *c, esp_lcd_panel_io_handle_t *io) {
    (void)b; (void)c; *io = &g_io; return ESP_OK;
}
esp_err_t esp_lcd_touch_new_i2c_cst816s(esp_lcd_panel_io_handle_t io, const esp_lcd_touch_config_t *c, esp_lcd_touch_handle_t *tp) {
    (void)io; (void)c; *tp = &g_tp; return ESP_OK;
}
esp_err_t esp_lcd_touch_new_i2c_ft5x06(esp_lcd_panel_io_handle_t io, const esp_lcd_touch_config_t *c, esp_lcd_touch_handle_t *tp) {
    (void)io; (void)c; *tp = &g_tp; return ESP_OK;
}
esp_err_t esp_lcd_touch_read_data(esp_lcd_touch_handle_t tp) { (void)tp; return ESP_OK; }
bool esp_lcd_touch_get_coordinates(esp_lcd_touch_handle_t tp, uint16_t *x, uint16_t *y, uint16_t *s, uint8_t *n, uint8_t max) {
    (void)tp; (void)s; (void)max;
    if (!g_down) { *n = 0; return false; }
    x[0] = (uint16_t)g_rx;
    y[0] = (uint16_t)g_ry;
    *n = 1;
    return true;
}

bool board_is_round(void) { return false; }
bool board_is_watch(void) { return false; }
bool board_is_square(void) { return false; }
bool board_is_v2(void) { return false; }     /* V1 FT path: identity after the Car Thing map */
bool board_is_175(void) { return false; }
void display_port_frame_origin(int *px, int *py) { *px = 0; *py = 0; }
void display_port_panel_to_tank(int px, int py, float *tx, float *ty) {
    *tx = (float)px; *ty = (float)py;
}
void audio_port_prewarm(void) {}
void audio_port_play(int cue, int pitch_q8) { (void)cue; (void)pitch_q8; }
void audio_port_set_volume(int pct) { (void)pct; }
void audio_port_preview_volume(int pct) { (void)pct; }
int  audio_port_volume(void) { return 0; }
void audio_port_sleep(void) {}

void i2c_guard_lock(void) {}
void i2c_guard_unlock(void) {}

bool link_dev_page_up(void) { return false; }
bool link_dev_updating(void) { return false; }
bool link_dev_busy(void) { return false; }
void link_dev_page_open(tank_t *t) { (void)t; }
void link_dev_page_close(void) {}
void link_dev_touch_cancel(void) {}
int  link_dev_touch(float x, float y, bool down, float dt) {
    (void)x; (void)y; (void)down; (void)dt; return LINK_UI_NONE;
}
void link_dev_draw(uint16_t *fb, int stride, double clock) {
    (void)fb; (void)stride; (void)clock;
}
void link_dev_sd_send(tank_t *t, int edge, int amount) { (void)t; (void)edge; (void)amount; }
void link_dev_disconnect(void) {}
bool link_dev_drift_hit(float x, float y) { (void)x; (void)y; return false; }
void link_dev_sleep(void) {}
bool link_dev_on(void) { return false; }
void link_dev_poll(tank_t *t) { (void)t; }
void link_dev_status(void) {}
void link_dev_cmd(tank_t *t, int argc, char **argv) { (void)t; (void)argc; (void)argv; }
