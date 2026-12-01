// SPDX-License-Identifier: GPL-2.0
// GateGuard A 板块：Demo 2 — cgroup 识别目标进程 + map 存策略
// 来源：基于 libbpf-bootstrap lsm 示例改造（commit ac021d8...）
// 相比 Demo 1 的改动：
//   1. 用 bpf_get_current_cgroup_id() 识别目标进程（只拦登记 cgroup 内的进程）
//   2. 用 BPF map 存受保护路径，运行时注入，不再硬编码
//
// 目标：验证「按 cgroup 识别目标 + map 策略」这条链路，为接 B 的 PolicyBundle 打基础。

#include "vmlinux.h"
#include <bpf/bpf_helpers.h>
#include <bpf/bpf_tracing.h>

char LICENSE[] SEC("license") = "GPL";

#define EPERM 1
#define FMODE_WRITE 0x2   // 内核 linux/fs.h: FMODE_WRITE = 0x2

// 路径缓冲最大长度
#define PATH_MAX_LEN 256

// map1：登记的目标 cgroup（key=0, value=cgroup_id）
// cgroup_id 就是 bpf_get_current_cgroup_id() 返回的 cgroup 目录 inode
struct {
	__uint(type, BPF_MAP_TYPE_HASH);
	__uint(max_entries, 1);
	__type(key, __u32);
	__type(value, __u64);
} registered_cgroup SEC(".maps");

// map2：受保护路径（key=路径字符串, value=1）
// 运行时由用户态注入，是后续 PolicyBundle 的雏形
struct {
	__uint(type, BPF_MAP_TYPE_HASH);
	__uint(max_entries, 1024);
	__type(key, char[PATH_MAX_LEN]);
	__type(value, __u8);
} protected_paths SEC(".maps");

SEC("lsm/file_open")
int BPF_PROG(file_open, struct file *file)
{
	__u32 zero = 0;
	char path[PATH_MAX_LEN];

	// 1. 识别目标进程：比对当前进程 cgroup 与登记的 cgroup
	__u64 cur_cgid = bpf_get_current_cgroup_id();
	__u64 *reg_cgid = bpf_map_lookup_elem(&registered_cgroup, &zero);
	if (!reg_cgid || *reg_cgid != cur_cgid)
		return 0;   // 不是目标进程 → 放行（不干扰其他服务/用户）

	// 2. 只关心写操作，读直接放行
	if (!(file->f_mode & FMODE_WRITE))
		return 0;

	// 3. 拿文件路径，查是否在受保护 map 中
	bpf_d_path(&file->f_path, path, sizeof(path));
	if (bpf_map_lookup_elem(&protected_paths, path)) {
		bpf_printk("GateGuard: cgroup %llu block write-open on %s\n", cur_cgid, path);
		return -EPERM;
	}

	return 0;
}
