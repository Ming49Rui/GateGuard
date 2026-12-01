// SPDX-License-Identifier: GPL-2.0
// GateGuard A 板块：最小 BPF LSM 拒绝 demo（Demo 1）
// 来源：基于 libbpf-bootstrap examples/c/lsm.bpf.c 改造（commit ac021d8...）
// 改动：挂载点从 lsm/bpf 改为 lsm/file_open，拒绝"以写模式打开受保护文件"。
//
// 目标：验证 BPF LSM 在登记 VM 上能产生真实拒绝（阶段 1 出口证据）。

#include "vmlinux.h"
#include <bpf/bpf_helpers.h>
#include <bpf/bpf_tracing.h>

char LICENSE[] SEC("license") = "GPL";

// Linux 权限错误码 EPERM = 1
#define EPERM 1

// file->f_mode 的写标志位（内核 linux/fs.h: FMODE_WRITE = 0x2）
// 注：bpftool 生成的 vmlinux.h 只含类型定义，不含宏，需在此自行定义
#define FMODE_WRITE 0x2

// 受保护文件的路径（demo 用固定路径，后续换成从 map 读取的策略规则）
#define PROTECTED_PATH "/tmp/protected.txt"

// file_open 钩子：每次有进程尝试打开文件时，内核会调用这里。
// 参数 file 是被打开文件的 struct file。
SEC("lsm/file_open")
int BPF_PROG(file_open, struct file *file)
{
	char path[256];
	// 判断是否"可写"打开：用 file->f_mode & FMODE_WRITE
	// 读操作（O_RDONLY）不会置 FMODE_WRITE 位，直接放行
	int acc_mode = file->f_mode & FMODE_WRITE;

	// 只关心"写"操作，读操作直接放行
	if (!acc_mode)
		return 0;

	// 拿文件路径（bpf_d_path 要求 GPL 许可，已声明）
	bpf_d_path(&file->f_path, path, sizeof(path));

	// 路径匹配受保护文件才拒绝
	if (__builtin_memcmp(path, PROTECTED_PATH, sizeof(PROTECTED_PATH)) == 0) {
		bpf_printk("GateGuard: block write-open on %s\n", path);
		return -EPERM;
	}

	return 0;
}
