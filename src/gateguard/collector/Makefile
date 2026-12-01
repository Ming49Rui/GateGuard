CLANG ?= clang
BPFTOOL ?= bpftool
CC ?= cc
ARCH_INCLUDE := /usr/include/$(shell $(CC) -dumpmachine)
LIBS := $(shell pkg-config --libs libbpf) -lelf -lz
.PHONY: all clean
all: collector_loader
vmlinux.h:
	$(BPFTOOL) btf dump file /sys/kernel/btf/vmlinux format c > $@.tmp
	mv $@.tmp $@
collector.bpf.o: collector.bpf.c vmlinux.h
	$(CLANG) -g -O2 -target bpf -D__TARGET_ARCH_x86 -I$(ARCH_INCLUDE) -I. -c $< -o $@
collector.skel.h: collector.bpf.o
	$(BPFTOOL) gen skeleton $< name collector > $@.tmp
	mv $@.tmp $@
collector_loader: collector_loader.c collector.skel.h
	$(CC) -g -O2 -Wall $< $(LIBS) -o $@
clean:
	rm -f collector_loader collector.bpf.o collector.skel.h vmlinux.h
