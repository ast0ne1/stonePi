/* Car Thing host for Pocket Tank's firmware touch port. Glass px = tank px. */
#ifndef TANKHOST_BOARD_H
#define TANKHOST_BOARD_H
#include <stdbool.h>
#include <stdint.h>

void host_clock_set_us(int64_t us);
void host_finger(int down, int x, int y);   /* tank / glass pixels */
#endif
