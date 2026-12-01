// SPDX-License-Identifier: GPL-2.0
// GateGuard A 板块：Demo 3 — 定长哈希 key（对齐 map ABI v1.1 的 gg_rule_key）
// 来源：基于 Demo2 改造
//
// 目的：验证「16 字节定长哈希 key」能在内核态正确 lookup，绕开 Demo2 里
//       char[256] 变长 key 匹配失败的坑。这是正式 ABI 的 key 布局预演。
//
// 与 Demo2 的差异：
//   1. protected_paths 的 key 从 char[256] 换成 16 字节 struct gg_rule_key
//      （subject_hash/resource_hash/path_hash/action，见 map-abi.md §3.2）。
//   2. path_hash 基于 bpf_d_path 拿到的真实路径，用 FNV-1a 32bit 计算。
//   3. 只拦截「写」动作（action=1），与 ABI 动作编码一致。

#include "vmlinux.h"
#include <bpf/bpf_helpers.h>
#include <bpf/bpf_tracing.h>

char LICENSE[] SEC("license") = "GPL";

#define EPERM 1
#define FMODE_WRITE 0x2

#define PATH_MAX_LEN 256

// 动作编码（对齐 map-abi.md §5）：0=read, 1=write
#define ACTION_WRITE 1

// map ABI v1.1 的 key 布局（§3.2）：16 字节，自然对齐 4 字节
struct gg_rule_key {
	__u32 subject_hash;   // subject_id 的 FNV-1a 32bit
	__u32 resource_hash;  // resource_id 的 FNV-1a 32bit
	__u32 path_hash;      // 相对 live_root 拼接路径的 FNV-1a 32bit
	__u32 action;         // 0=read, 1=write
};

// map1：登记目标 cgroup
struct {
	__uint(type, BPF_MAP_TYPE_HASH);
	__uint(max_entries, 1);
	__type(key, __u32);
	__type(value, __u64);
} registered_cgroup SEC(".maps");

// map2：allow 规则表，key = struct gg_rule_key，value = 允许标记
struct {
	__uint(type, BPF_MAP_TYPE_HASH);
	__uint(max_entries, 1024);
	__type(key, struct gg_rule_key);
	__type(value, __u8);
} gg_rules SEC(".maps");

// FNV-1a 32bit（与 map-abi.md 附录一致，逐字节）
static inline __u32 fnv1a32(const char *s, int len)
{
	__u32 h = 2166136261u;
	int i;
	for (i = 0; i < len && s[i]; i++) {
		h ^= (unsigned char)s[i];
		h *= 16777619u;
	}
	return h;
}

SEC("lsm/file_open")
int BPF_PROG(file_open, struct file *file)
{
	__u32 zero = 0;
	char path[PATH_MAX_LEN] = {0};

	// 1. cgroup 识别
	__u64 cur_cgid = bpf_get_current_cgroup_id();
	__u64 *reg_cgid = bpf_map_lookup_elem(&registered_cgroup, &zero);
	if (!reg_cgid || *reg_cgid != cur_cgid)
		return 0;

	// 2. 只关心写打开
	if (!(file->f_mode & FMODE_WRITE))
		return 0;

	// 3. 拿真实路径，算 path_hash
	long len = bpf_d_path(&file->f_path, path, sizeof(path));
	if (len < 0)
		return 0;

	// 4. 构造 key（subject_hash/resource_hash 在本 demo 用固定占位值；
	//    真正接入时由 install 用可信 ResourceCatalog 计算）
	struct gg_rule_key key = {
		.subject_hash = 0,   // 占位：demo 不区分 subject
		.resource_hash = 0,  // 占位：demo 不区分 resource
		.path_hash = fnv1a32(path, sizeof(path)),
		.action = ACTION_WRITE,
	};

	// 5. 查 allow 规则表：命中 → 说明该写路径被 allow；未命中 → 默认 deny
	//    注意：demo 语义是「表里的路径才允许写」，和 Demo2 相反，
	//    这是为了贴近 ABI 的「allow 白名单 + scope 内默认 deny」语义。
	if (!bpf_map_lookup_elem(&gg_rules, &key)) {
		bpf_printk("GateGuard: deny write-open on %s (path_hash=0x%x)\n",
			   path, key.path_hash);
		return -EPERM;
	}

	// 命中 allow 规则 → 放行
	bpf_printk("GateGuard: allow write-open on %s (path_hash=0x%x)\n",
		   path, key.path_hash);
	return 0;
}
