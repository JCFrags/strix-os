CC ?= gcc
CFLAGS ?= -O2 -Wall -Wextra -Werror -std=c11
LDFLAGS ?=

HAS_LIBURING := $(shell pkg-config --exists liburing 2>/dev/null && echo 1 || echo 0)
USE_LIBURING ?= $(HAS_LIBURING)

ifeq ($(USE_LIBURING),1)
CFLAGS += -DHAVE_LIBURING $(shell pkg-config --cflags liburing)
LDFLAGS += $(shell pkg-config --libs liburing)
endif

TARGET := strix-load-bench

.PHONY: all clean

all: $(TARGET)

$(TARGET): strix-load-bench.c
	$(CC) $(CFLAGS) -o $@ $< $(LDFLAGS)

clean:
	rm -f $(TARGET)
