# GateGuard A 板块 Demo 2 的 Makefile
# 前提：本目录与 libbpf-bootstrap 在同一父目录下，复用其 libbpf/bpftool 子模块产物。

LIBBPF_BOOTSTRAP ?= $(HOME)/libbpf-bootstrap

CLANG ?= clang
BPFTOOL ?= bpftool
LIBBPF_SRC := $(LIBBPF_BOOTSTRAP)/libbpf/src
LIBBPF_OBJ := $(abspath ./libbpf.a)

INCLUDES := -I$(LIBBPF_BOOTSTRAP) -I$(LIBBPF_SRC)/root/usr/include -I.
LDFLAGS := -lelf -lz

APP := lsm

.PHONY: all clean

all: $(APP)

vmlinux.h:
	sudo bpftool btf dump file /sys/kernel/btf/vmlinux format c > vmlinux.h

$(APP).bpf.o: $(APP).bpf.c vmlinux.h
	$(CLANG) -g -O2 -target bpf -D__TARGET_ARCH_x86 \
		$(INCLUDES) -c $(APP).bpf.c -o $(APP).bpf.o

$(APP).skel.h: $(APP).bpf.o
	$(BPFTOOL) gen skeleton $(APP).bpf.o name $(APP) > $(APP).skel.h

$(LIBBPF_OBJ): $(wildcard $(LIBBPF_SRC)/*.c) $(wildcard $(LIBBPF_SRC)/*.h)
	$(MAKE) -C $(LIBBPF_SRC) BUILD_STATIC_ONLY=1 OBJDIR=$(dir $(LIBBPF_OBJ)) \
		LIBDIR=$(dir $(LIBBPF_OBJ)) INCDIR=$(dir $(LIBBPF_OBJ))
	cp $(dir $(LIBBPF_OBJ))/libbpf.a $(LIBBPF_OBJ)

$(APP): $(APP).c $(APP).skel.h $(LIBBPF_OBJ)
	$(CLANG) -g -O2 -Wall $(INCLUDES) $(APP).c $(LIBBPF_OBJ) $(LDFLAGS) -o $(APP)

clean:
	rm -f $(APP) $(APP).bpf.o $(APP).skel.h vmlinux.h
