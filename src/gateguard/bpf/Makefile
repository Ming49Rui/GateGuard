CLANG ?= clang
BPFTOOL ?= bpftool
CC ?= cc
ARCH_INCLUDE := /usr/include/$(shell $(CC) -dumpmachine)
LIBS := $(shell pkg-config --libs libbpf) -lelf -lz
CFLAGS := -g -O2 -Wall $(shell pkg-config --cflags libbpf)
.PHONY: all clean
all: guard_daemon guard_loader_bundle guard_shared
vmlinux.h:
	$(BPFTOOL) btf dump file /sys/kernel/btf/vmlinux format c > $@.tmp
	mv $@.tmp $@
guard.bpf.o: guard.bpf.c guard_audit.h vmlinux.h
	$(CLANG) -g -O2 -target bpf -D__TARGET_ARCH_x86 -I$(ARCH_INCLUDE) -I. -c $< -o $@
guard.skel.h: guard.bpf.o
	$(BPFTOOL) gen skeleton $< name guard > $@.tmp
	mv $@.tmp $@
guard_daemon: guard_daemon.c guard_audit.h guard.skel.h
	$(CC) $(CFLAGS) $< $(LIBS) -o $@
guard_loader_bundle: guard_loader_bundle.c guard.skel.h
	$(CC) $(CFLAGS) $< $(LIBS) -o $@
guard_loader: guard_loader.c guard.skel.h
	$(CC) $(CFLAGS) $< $(LIBS) -o $@
shared.bpf.o: guard.bpf.c guard_audit.h vmlinux.h
	$(CLANG) -g -O2 -target bpf -DGG_SHARED -D__TARGET_ARCH_x86 -I$(ARCH_INCLUDE) -I. -c $< -o $@
shared.skel.h: shared.bpf.o
	$(BPFTOOL) gen skeleton $< name guard > $@.tmp
	mv $@.tmp $@
guard_shared: guard_daemon.c guard_audit.h shared.skel.h
	$(CC) $(CFLAGS) -DGG_SHARED $< $(LIBS) -o $@
clean:
	rm -f guard_shared shared.bpf.o shared.skel.h
	rm -f guard_daemon guard_loader_bundle guard_loader guard.bpf.o guard.skel.h vmlinux.h
