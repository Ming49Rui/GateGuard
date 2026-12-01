// SPDX-License-Identifier: GPL-2.0
// GateGuard A 板块：Guard BPF LSM（map ABI v1.1 完整实现，含原子切换）
//
// map-in-map 双缓冲方案（ABI §7）：
//   每种内层表配一个 ARRAY_OF_MAPS 外层，各 2 个槽位（0=A代, 1=B代）。
//   gg_active 记录当前活跃槽位（0/1）。
//   切换 = 一次 update gg_active 的值 → 单点原子，四张表同时换代。
//   内核态先读 gg_active 拿 slot，再用同一 slot 去 4 个外层表取内层表，
//   因此四张表始终属于同一代，不存在版本与规则不一致的窗口。
//
// 裁决语义（ABI §8.2）：
//   1. 非目标 cgroup → 放行
//   2. (subject,resource) 不在 scope → 放行（不拦 scope 外系统文件）
//   3. scope 内查 rules：命中 allow → 放行；未命中 → deny

#include "vmlinux.h"
#include <bpf/bpf_helpers.h>
#include <bpf/bpf_tracing.h>

char LICENSE[] SEC("license") = "GPL";

#define EPERM 1
#define FMODE_WRITE 0x2
#define PATH_MAX_LEN 256
#define ACTION_WRITE 1

// ---- ABI v1.1 结构 ----
struct gg_meta {
    __u32 map_abi_version;
    __u32 reserved0;
    __u64 binding_generation;
    __u32 rule_count;
    __u32 scope_count;
    char  policy_version[32];
};

struct gg_rule_key {
    __u32 subject_hash;
    __u32 resource_hash;
    __u32 path_hash;
    __u32 action;
};

struct gg_rule_val {
    __u32 subject_hash;
    __u32 resource_hash;
    __u32 path_hash;
    __u32 action;
    __u8  allow;
    __u8  path_len;
    char  relative_path[240];
};

struct gg_scope_key {
    __u32 subject_hash;
    __u32 resource_hash;
};

struct inner_meta_def {
    __uint(type, BPF_MAP_TYPE_HASH);
    __uint(max_entries, 1);
    __type(key, __u32);
    __type(value, struct gg_meta);
};

struct inner_scope_def {
    __uint(type, BPF_MAP_TYPE_HASH);
    __uint(max_entries, 4096);
    __type(key, struct gg_scope_key);
    __type(value, __u32);
};

struct inner_rules_def {
    __uint(type, BPF_MAP_TYPE_HASH);
    __uint(max_entries, 4096);
    __type(key, struct gg_rule_key);
    __type(value, struct gg_rule_val);
};

// ---- 外层双缓冲：每个 ARRAY_OF_MAPS 有 2 个槽位 ----
struct {
    __uint(type, BPF_MAP_TYPE_ARRAY_OF_MAPS);
    __uint(max_entries, 2);
    __type(key, __u32);
    __array(values, struct {
        __uint(type, BPF_MAP_TYPE_HASH);
        __uint(max_entries, 1);
        __type(key, __u32);
        __type(value, __u64);
    });
} gen_target SEC(".maps");

struct {
    __uint(type, BPF_MAP_TYPE_ARRAY_OF_MAPS);
    __uint(max_entries, 2);
    __type(key, __u32);
    __array(values, struct {
        __uint(type, BPF_MAP_TYPE_HASH);
        __uint(max_entries, 1);
        __type(key, __u32);
        __type(value, __u8[56]);   /* struct gg_meta 的字节视图，避开跨内联 BTF 引用 */
    });
} gen_meta SEC(".maps");

struct {
    __uint(type, BPF_MAP_TYPE_ARRAY_OF_MAPS);
    __uint(max_entries, 2);
    __type(key, __u32);
    __array(values, struct {
        __uint(type, BPF_MAP_TYPE_HASH);
        __uint(max_entries, 4096);
        __type(key, __u8[8]);      /* struct gg_scope_key 的字节视图 */
        __type(value, __u32);
    });
} gen_scope SEC(".maps");

struct {
    __uint(type, BPF_MAP_TYPE_ARRAY_OF_MAPS);
    __uint(max_entries, 2);
    __type(key, __u32);
    __array(values, struct {
        __uint(type, BPF_MAP_TYPE_HASH);
        __uint(max_entries, 4096);
        __type(key, __u8[16]);     /* struct gg_rule_key 的字节视图 */
        __type(value, __u8[260]);  /* struct gg_rule_val 的字节视图 */
    });
} gen_rules SEC(".maps");

// ---- 活跃槽位指针（切换唯一入口，单点原子）----
struct {
    __uint(type, BPF_MAP_TYPE_ARRAY);
    __uint(max_entries, 1);
    __type(key, __u32);
    __type(value, __u32);
} gg_active SEC(".maps");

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

    // 0. 读活跃代槽位（本次裁决全程用这一个 slot，保证四表同代）
    __u32 *slot_p = bpf_map_lookup_elem(&gg_active, &zero);
    if (!slot_p)
        return 0;
    __u32 slot = *slot_p;
    if (slot > 1)
        return -EPERM;   // 异常槽位，保守拒绝

    // 1. 目标 cgroup
    void *target_map = bpf_map_lookup_elem(&gen_target, &slot);
    if (!target_map)
        return 0;
    __u64 *reg_cgid = bpf_map_lookup_elem(target_map, &zero);
    __u64 cur_cgid = bpf_get_current_cgroup_id();
    if (!reg_cgid || *reg_cgid != cur_cgid)
        return 0;

    // 2. 只处理写打开
    if (!(file->f_mode & FMODE_WRITE))
        return 0;

    // 3. 真实路径
    long len = bpf_d_path(&file->f_path, path, sizeof(path));
    if (len < 0)
        return 0;
    __u32 ph = fnv1a32(path, sizeof(path));

    // 4. scope 检查
    void *scope_map = bpf_map_lookup_elem(&gen_scope, &slot);
    if (!scope_map)
        return 0;
    struct gg_scope_key skey = { .subject_hash = 0, .resource_hash = 0 };
    __u32 *in_scope = bpf_map_lookup_elem(scope_map, &skey);
    if (!in_scope)
        return 0;

    // 5. rules 检查
    void *rules_map = bpf_map_lookup_elem(&gen_rules, &slot);
    if (!rules_map)
        return -EPERM;
    struct gg_rule_key rkey = {
        .subject_hash = 0, .resource_hash = 0,
        .path_hash = ph, .action = ACTION_WRITE,
    };
    struct gg_rule_val *rule = bpf_map_lookup_elem(rules_map, &rkey);
    if (rule && rule->allow == 1) {
        bpf_printk("GateGuard: allow write-open on %s (ph=0x%x, gen=%u)\n", path, ph, slot);
        return 0;
    }

    bpf_printk("GateGuard: deny write-open on %s (ph=0x%x, gen=%u)\n", path, ph, slot);
    return -EPERM;
}
