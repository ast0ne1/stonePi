# Headless Pocket Tank host for the Car Thing (TANK_CARTHING, 800x480).
# Windows: MinGW gcc. Pi: gcc. No SDL.

ROOT    := ..
BUILD   := build
CC      ?= gcc
CFLAGS  := -DTANK_CARTHING -DTOUCH_PORT_HOST -O2 -std=c11 \
           -I$(ROOT)/sim/touchhost -I$(ROOT)/fw -I$(ROOT)/sim -I$(ROOT)/common -I$(ROOT)/common/llm \
           -Wall -Wextra -Wno-unused-parameter -Wno-sign-compare \
           -MMD -MP
LDFLAGS := -lm -pthread

COMMON := tank.c update.c wifi_nets.c advanced.c shelf.c boot_show.c advisor.c render.c \
          backgrounds.c icons.c icons4.c progression.c setup.c audio.c notice.c sounds.c \
          battery.c passport.c link.c tank_link.c collection.c gift.c sdgift.c \
          vicons.c swap.c lib_thumbs.c school.c piranha_spike.c jelly.c lib_pics.c \
          octopus.c octo.c xt_notice.c
LLM    := llm/q4_model.c llm/word_tok.c llm/advisor_core.c
SIM    := advisor_llm.c persist_port_sim.c net_port_sim.c pt_inflate.c

OBJS := $(addprefix $(BUILD)/common/,$(COMMON:.c=.o)) \
        $(addprefix $(BUILD)/common/,$(LLM:.c=.o)) \
        $(addprefix $(BUILD)/sim/,$(SIM:.c=.o)) \
        $(BUILD)/fw/touch_port_ft3168.o \
        $(BUILD)/host/host_board.o \
        $(BUILD)/host/tankhost.o

ifeq ($(OS),Windows_NT)
OUT := tankhost.exe
LDFLAGS += -lws2_32
else
OUT := tankhost
endif

all: $(OUT)

$(OUT): $(OBJS)
	$(CC) -o $@ $(OBJS) $(LDFLAGS)

$(BUILD)/common/llm/%.o: $(ROOT)/common/llm/%.c
	@mkdir -p $(dir $@)
	$(CC) $(CFLAGS) -O3 -c $< -o $@

$(BUILD)/common/%.o: $(ROOT)/common/%.c
	@mkdir -p $(dir $@)
	$(CC) $(CFLAGS) -c $< -o $@

$(BUILD)/sim/%.o: $(ROOT)/sim/%.c
	@mkdir -p $(dir $@)
	$(CC) $(CFLAGS) -c $< -o $@

$(BUILD)/fw/%.o: $(ROOT)/fw/%.c
	@mkdir -p $(dir $@)
	$(CC) $(CFLAGS) -c $< -o $@

$(BUILD)/host/%.o: %.c
	@mkdir -p $(dir $@)
	$(CC) $(CFLAGS) -c $< -o $@

# The keeper loop's own checks: growth, sleep, saving (test_tankhost.c).
TEST_OBJS := $(filter-out $(BUILD)/host/tankhost.o,$(OBJS))

$(BUILD)/test_tankhost: test_tankhost.c tankhost.c $(TEST_OBJS)
	$(CC) $(CFLAGS) -I. -o $@ test_tankhost.c $(TEST_OBJS) $(LDFLAGS)

check: $(BUILD)/test_tankhost
	$(BUILD)/test_tankhost $(BUILD)/test.sav

# Headers each object was built from, so a change in one rebuilds it.
-include $(OBJS:.o=.d)

clean:
	rm -rf $(BUILD) tankhost tankhost.exe

.PHONY: all check clean
