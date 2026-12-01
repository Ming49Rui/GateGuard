# GateGuard A 板块 Demo 1 的 Makefile
# 前提：本目录与 libbpf-bootstrap 在同一父目录下，复用其 libbpf/bpftool 子模块产物。
# 例如：~/demo1_minimal_lsm/ 与 ~/libbpf-bootstrap/ 平级。

# 假设 libbpf-bootstrap 克隆在 ~/libbpf-bootstrap，请按实际情况调整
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

# 直接用 bpftool 从当前内核生成 vmlinux.h（最准确，不依赖 submodule 的目录结构）
vmlinux.h:
	sudo bpftool btf dump file /sys/kernel/btf/vmlinux format c > vmlinux.h

# 1. 编译内核态 BPF 程序 .bpf.c -> .bpf.o
$(APP).bpf.o: $(APP).bpf.c vmlinux.h
	$(CLANG) -g -O2 -target bpf -D__TARGET_ARCH_x86 \
		$(INCLUDES) -c $(APP).bpf.c -o $(APP).bpf.o

# 2. 生成 skeleton 头文件（.bpf.o -> .skel.h）
$(APP).skel.h: $(APP).bpf.o
	$(BPFTOOL) gen skeleton $(APP).bpf.o name $(APP) > $(APP).skel.h

# 3. 构建 libbpf 静态库（BUILD_STATIC_ONLY，不安装系统头文件）
$(LIBBPF_OBJ): $(wildcard $(LIBBPF_SRC)/*.c) $(wildcard $(LIBBPF_SRC)/*.h)
	$(MAKE) -C $(LIBBPF_SRC) BUILD_STATIC_ONLY=1 OBJDIR=$(dir $(LIBBPF_OBJ)) \
		LIBDIR=$(dir $(LIBBPF_OBJ)) INCDIR=$(dir $(LIBBPF_OBJ))
	cp $(dir $(LIBBPF_OBJ))/libbpf.a $(LIBBPF_OBJ)

# 4. 编译用户态加载器，链接 libbpf
$(APP): $(APP).c $(APP).skel.h $(LIBBPF_OBJ)
	$(CLANG) -g -O2 -Wall $(INCLUDES) $(APP).c $(LIBBPF_OBJ) $(LDFLAGS) -o $(APP)

clean:
	rm -f $(APP) $(APP).bpf.o $(APP).skel.h vmlinux.h
