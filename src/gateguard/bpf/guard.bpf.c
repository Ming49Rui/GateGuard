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
#include <bpf/bpf_core_read.h>

char LICENSE[] SEC("license") = "GPL";

#define EPERM 1
#define FMODE_WRITE 0x2
#define PATH_MAX_LEN 256
#define ACTION_READ 0
#define ACTION_WRITE 1

// open(2) 访问模式（file_open 里 f_mode 可能未初始化，必须用 f_flags）
#define O_ACCMODE 00000003
#define O_RDONLY  00000000
#define O_WRONLY  00000001
#define O_RDWR    00000002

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

/* scope：按资源根登记，内核用前缀匹配把一次访问归到 resource_id。
 * key 为序号（0..MAX_SCOPE-1），value 带资源根绝对路径与其 hash。 */
#define MAX_SCOPE 8
#define MAX_ROOT_LEN 200

struct gg_scope_key {
    __u32 idx;
    __u32 reserved;
};

struct gg_scope_val {
    __u32 resource_hash;    // fnv1a32(resource_id)
    __u32 root_len;         // root_path 实际长度（不含 NUL）
    char  root_path[MAX_ROOT_LEN];  // 资源根绝对路径，如 /srv/live/config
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
        __type(value, __u8[208]);  /* struct gg_scope_val 的字节视图（u32+u32+char[200]） */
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

// ---- 活跃代次指针（切换唯一入口，单点原子）----
// slot 与 install_epoch 在同一个 value 里，一次 update 同时生效：
// 不存在「槽位已换、代次未换」的中间态。
// install_epoch 由 A 管理，与 C 的 binding_generation 相互独立
//（只改规则时 binding_generation 不变，但 install_epoch 必须递增）。
struct gg_active_val {
    __u32 slot;             // 0/1
    __u32 reserved;
    __u64 install_epoch;    // 从 1 起，每次成功安装递增
};

struct {
    __uint(type, BPF_MAP_TYPE_ARRAY);
    __uint(max_entries, 1);
    __type(key, __u32);
    __type(value, struct gg_active_val);
} gg_active SEC(".maps");

// 运行模式：0=learning（只记录不拦），1=permissive（只记录不拦），2=enforcing（拦截）
// 由后端通过 MODE 命令切换；默认 learning，避免安装在未确认前就阻断业务。
#define GG_MODE_LEARNING   0
#define GG_MODE_PERMISSIVE 1
#define GG_MODE_ENFORCING  2

struct {
    __uint(type, BPF_MAP_TYPE_ARRAY);
    __uint(max_entries, 1);
    __type(key, __u32);
    __type(value, __u32);
} gg_mode SEC(".maps");

static __always_inline int mode_is_enforcing(void)
{
    __u32 zero = 0;
    __u32 *m = bpf_map_lookup_elem(&gg_mode, &zero);
    if (!m)
        return 0;              // 缺省不拦截（fail-open，但安装流程会显式设置）
    return *m == GG_MODE_ENFORCING;
}

// inode 白名单（文件对象标识，用于 file_permission —— bpf_d_path 在该 hook 不可用）
struct gg_inode_key {
    __u64 ino;      // inode 号
    __u32 dev;      // 设备号（主次合并）
    __u32 reserved;
};

#define PERM_BIT_READ  0x1
#define PERM_BIT_WRITE 0x2

// inode 白名单随代次切换：gen_inode 为外层，每槽引用一张 inode 内层表。
// 换代后旧代的 inode 条目不再生效（不再有跨代残留的全局白名单）。
struct {
    __uint(type, BPF_MAP_TYPE_ARRAY_OF_MAPS);
    __uint(max_entries, 2);
    __type(key, __u32);
    __array(values, struct {
        __uint(type, BPF_MAP_TYPE_HASH);
        __uint(max_entries, 4096);
        __type(key, __u8[16]);      /* gg_inode_key 字节视图 */
        __type(value, __u32);       /* 动作位图 */
    });
} gen_inode SEC(".maps");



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

/* 判断 path 是否落在某个资源根下；命中返回 1 并给出 resource_hash。
 * 要求前缀完全一致，且下一个字符是 '/' 或结束（避免 config 匹配 configX）。 */
static __always_inline int resolve_resource(void *scope_map, const char *path, __u32 *out_rh)
{
#pragma unroll
    for (__u32 i = 0; i < MAX_SCOPE; i++) {
        struct gg_scope_key k = { .idx = i, .reserved = 0 };
        struct gg_scope_val *sv = bpf_map_lookup_elem(scope_map, &k);
        if (!sv)
            continue;
        __u32 rl = sv->root_len;
        if (rl == 0 || rl >= MAX_ROOT_LEN)
            continue;
        int match = 1;
#pragma unroll
        for (__u32 j = 0; j < MAX_ROOT_LEN; j++) {
            if (j >= rl)
                break;
            if (path[j] != sv->root_path[j]) {
                match = 0;
                break;
            }
        }
        if (match) {
            char boundary = path[rl];
            if (boundary == '/' || boundary == '\0') {
                *out_rh = sv->resource_hash;
                return 1;
            }
        }
    }
    return 0;
}

SEC("lsm/file_open")
int BPF_PROG(file_open, struct file *file)
{
    __u32 zero = 0;
    char path[PATH_MAX_LEN] = {0};

    // 0. 读活跃代槽位（本次裁决全程用这一个 slot，保证四表同代）
    struct gg_active_val *av = bpf_map_lookup_elem(&gg_active, &zero);
    if (!av)
        return 0;
    __u32 slot = av->slot;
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

    // 2. 判定访问动作
    //    file_open 钩子里 f_mode 可能尚未初始化，必须用 f_flags & O_ACCMODE
    //    O_RDWR 同时需要读与写，此处按 write 记录；读由 file_permission(MAY_READ) 覆盖
    __u32 acc = file->f_flags & O_ACCMODE;
    __u32 action;
    if (acc == O_WRONLY || acc == O_RDWR)
        action = ACTION_WRITE;
    else if (acc == O_RDONLY)
        action = ACTION_READ;
    else
        return 0;

    // 3. 真实路径
    long len = bpf_d_path(&file->f_path, path, sizeof(path));
    if (len < 0)
        return 0;
    __u32 ph = fnv1a32(path, sizeof(path));

    // 4. scope 检查：按资源根前缀判定归属；scope 外放行，scope 内默认 deny
    void *scope_map = bpf_map_lookup_elem(&gen_scope, &slot);
    if (!scope_map)
        return 0;
    __u32 rh = 0;
    if (!resolve_resource(scope_map, path, &rh))
        return 0;   // 不属于任何受保护资源根 -> 放行

    // 5. rules 检查
    void *rules_map = bpf_map_lookup_elem(&gen_rules, &slot);
    if (!rules_map)
        return -EPERM;
    struct gg_rule_key rkey = {
        .subject_hash = 0, .resource_hash = rh,
        .path_hash = ph, .action = action,
    };
    struct gg_rule_val *rule = bpf_map_lookup_elem(rules_map, &rkey);
    if (rule && rule->allow == 1) {
        /* 完整路径复核：value 存绝对路径（安装时校验 <=239 字节）。
         * 长度必须一致，且从头逐字节完全相同；否则视为 hash 碰撞，拒绝。
         * 说明：改为从头比较是为了避免 verifier 拒绝变量偏移的栈索引。 */
        __u32 plen = 0;
#pragma unroll
        for (__u32 q = 0; q < PATH_MAX_LEN; q++) {
            if (path[q] == 0)
                break;
            plen++;
        }
        __u32 rlen = rule->path_len;
        int same = (plen == rlen && rlen > 0) ? 1 : 0;
        if (same) {
#pragma unroll
            for (__u32 m = 0; m < 240; m++) {
                if (m >= rlen)
                    break;
                if (path[m] != rule->relative_path[m]) {
                    same = 0;
                    break;
                }
            }
        }
        if (same) {
            bpf_printk("GateGuard: allow %s on %s\n",
                       action == ACTION_READ ? "read" : "write", path);
            return 0;
        }
        bpf_printk("GateGuard: %s %s (hash hit but path mismatch) on %s\n",
                   mode_is_enforcing() ? "deny" : "would-deny",
                   action == ACTION_READ ? "read" : "write", path);
        return mode_is_enforcing() ? -EPERM : 0;
    }

    bpf_printk("GateGuard: %s %s (no rule) on %s (rh=0x%x action=%u)\n",
               mode_is_enforcing() ? "deny" : "would-deny",
               action == ACTION_READ ? "read" : "write", path, rh, action);
    return mode_is_enforcing() ? -EPERM : 0;
}

// ============================================================
// file_permission 钩子（阶段 5：拦截已打开 fd 的写操作）
//
// file_open 只能拦「打开时」，拦不住：
//   - 继承自父进程的已打开 fd
//   - 打开后修改权限/挂载的路径
// file_permission 在每次 read/write 系统调用时触发，
// 能覆盖这些场景。
//
// mask 取值（include/linux/fs.h）：
//   MAY_READ=0x4, MAY_WRITE=0x2, MAY_EXEC=0x1, MAY_APPEND=0x10
// ============================================================
#define MAY_READ  0x4
#define MAY_WRITE 0x2
#define MAY_APPEND 0x10

SEC("lsm/file_permission")
int BPF_PROG(file_permission, struct file *file, int mask)
{
    __u32 zero = 0;

    // 判定动作：写优先（O_RDWR 场景），否则读
    __u32 action;
    if (mask & (MAY_WRITE | MAY_APPEND))
        action = ACTION_WRITE;
    else if (mask & MAY_READ)
        action = ACTION_READ;
    else
        return 0;

    // 活跃代槽位
    struct gg_active_val *av = bpf_map_lookup_elem(&gg_active, &zero);
    if (!av)
        return 0;
    __u32 slot = av->slot;
    if (slot > 1)
        return -EPERM;

    // 目标 cgroup
    void *target_map = bpf_map_lookup_elem(&gen_target, &slot);
    if (!target_map)
        return 0;
    __u64 *reg_cgid = bpf_map_lookup_elem(target_map, &zero);
    __u64 cur_cgid = bpf_get_current_cgroup_id();
    if (!reg_cgid || *reg_cgid != cur_cgid)
        return 0;

    // scope：file_permission 里 bpf_d_path 不可用，无法按路径前缀归属；
    //        对象归属由 gg_inode（安装时按资源根解析并登记）保证，此处只要求 scope 非空。
    void *scope_map = bpf_map_lookup_elem(&gen_scope, &slot);
    if (!scope_map)
        return 0;
    struct gg_scope_key sk0 = { .idx = 0, .reserved = 0 };
    if (!bpf_map_lookup_elem(scope_map, &sk0))
        return 0;

    // 用 inode + dev 标识文件对象（bpf_d_path 在 file_permission 不可用）
    struct inode *in = BPF_CORE_READ(file, f_inode);
    if (!in)
        return 0;
    struct gg_inode_key ikey = {
        .ino = BPF_CORE_READ(in, i_ino),
        .dev = (__u32)BPF_CORE_READ(in, i_sb, s_dev),
        .reserved = 0,
    };

    // inode 白名单按动作位图判定（通过 gen_inode 取当前代的内层表）
    // 未登记 = 不属于任何受保护资源 -> 系统文件，放行
    void *inode_map = bpf_map_lookup_elem(&gen_inode, &slot);
    if (!inode_map)
        return 0;
    __u32 *perm = bpf_map_lookup_elem(inode_map, &ikey);
    if (!perm)
        return 0;
    __u32 want = (action == ACTION_WRITE) ? PERM_BIT_WRITE : PERM_BIT_READ;
    if (*perm & want)
        return 0;

    bpf_printk("GateGuard: %s perm-%s on ino=%llu dev=%u (gen=%u)\n",
               mode_is_enforcing() ? "deny" : "would-deny",
               action == ACTION_WRITE ? "write" : "read", ikey.ino, ikey.dev, slot);
    return mode_is_enforcing() ? -EPERM : 0;
}
