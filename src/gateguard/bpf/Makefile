LIBBPF_BOOTSTRAP ?= $(HOME)/libbpf-bootstrap
CLANG ?= clang
BPFTOOL ?= bpftool
LIBBPF_SRC := $(LIBBPF_BOOTSTRAP)/libbpf/src
LIBBPF_OBJ := $(abspath ./libbpf.a)
INCLUDES := -I$(LIBBPF_BOOTSTRAP) -I$(LIBBPF_SRC)/root/usr/include -I.
LDFLAGS := -lelf -lz

.PHONY: all clean

all: guard_loader

vmlinux.h:
	sudo bpftool btf dump file /sys/kernel/btf/vmlinux format c > vmlinux.h

guard.bpf.o: guard.bpf.c vmlinux.h
	$(CLANG) -g -O2 -target bpf -D__TARGET_ARCH_x86 $(INCLUDES) -c guard.bpf.c -o guard.bpf.o

guard.skel.h: guard.bpf.o
	$(BPFTOOL) gen skeleton guard.bpf.o name guard > guard.skel.h

$(LIBBPF_OBJ): $(wildcard $(LIBBPF_SRC)/*.c) $(wildcard $(LIBBPF_SRC)/*.h)
	$(MAKE) -C $(LIBBPF_SRC) BUILD_STATIC_ONLY=1 OBJDIR=$(dir $(LIBBPF_OBJ)) LIBDIR=$(dir $(LIBBPF_OBJ)) INCDIR=$(dir $(LIBBPF_OBJ))
	cp $(LIBBPF_SRC)/libbpf.a $(LIBBPF_OBJ)

guard_loader: guard_loader.c guard.skel.h $(LIBBPF_OBJ)
	$(CLANG) -g -O2 -Wall $(INCLUDES) guard_loader.c $(LIBBPF_OBJ) $(LDFLAGS) -o guard_loader

clean:
	rm -f guard_loader guard.bpf.o guard.skel.h vmlinux.h
