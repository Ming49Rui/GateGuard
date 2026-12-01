// SPDX-License-Identifier: (LGPL-2.1 OR BSD-2-Clause)
// GateGuard A：Bundle 驱动加载器（打通 Python Guard 与内核）
//
// 用法：guard_loader_bundle <bundle.txt> <live_root>
// bundle 格式由 Python Guard.export_rules() 生成：
//   TARGET <cgroup_id>
//   SCOPE <subject_hash> <resource_hash>
//   RULE <subject_hash> <resource_hash> <path_hash> <action> <allow> <path>
//   META <abi> <generation> <rule_count> <scope_count> <policy_version>
//
// 职责：解析 bundle → 构建内层表（含 inode 白名单）→ 原子切换 → attach

#define _GNU_SOURCE 1
#include <stdio.h>
#include <unistd.h>
#include <string.h>
#include <errno.h>
#include <stdlib.h>
#include <sys/stat.h>
#include <sys/sysmacros.h>
#include <bpf/libbpf.h>
#include <bpf/bpf.h>
#include "guard.skel.h"

#define MAX_LINE 1024
#define MAX_RULES 256

struct gg_scope_key { __u32 subject_hash; __u32 resource_hash; };
struct gg_rule_key  { __u32 subject_hash; __u32 resource_hash; __u32 path_hash; __u32 action; };
struct gg_rule_val  {
    __u32 subject_hash; __u32 resource_hash; __u32 path_hash; __u32 action;
    __u8 allow; __u8 path_len; char relative_path[240];
};
struct gg_inode_key { __u64 ino; __u32 dev; __u32 reserved; };

static struct {
    struct gg_rule_key k;
    struct gg_rule_val v;
} rules[MAX_RULES];
static struct gg_scope_key scopes[MAX_RULES];
static int n_rules = 0, n_scopes = 0;
static unsigned long long target = 0;
static unsigned abi = 1, generation = 1, rule_count = 0, scope_count = 0;
static char policy_version[64] = "unknown";


/* 用 name_to_handle_at 取 cgroup 的 kernfs id（== bpf_get_current_cgroup_id 的值）。
 * stat 的 st_ino 在部分内核上与 kn->id 不等，不能直接用。 */
#include <fcntl.h>
#include <stdint.h>
static unsigned long long cgroup_kernfs_id(const char *cgpath)
{
    struct file_handle *fh = malloc(sizeof(struct file_handle) + 64);
    if (!fh) return 0;
    fh->handle_bytes = 64;
    int mount_id = 0;
    int r = name_to_handle_at(AT_FDCWD, cgpath, fh, &mount_id, 0);
    unsigned long long id = 0;
    if (r == 0 && fh->handle_bytes >= 8) {
        uint32_t lo, hi;
        memcpy(&lo, fh->f_handle, 4);
        memcpy(&hi, fh->f_handle + 4, 4);
        id = (unsigned long long)lo | ((unsigned long long)hi << 32);
    }
    free(fh);
    return id;
}

static int parse_bundle(const char *path)
{
    FILE *f = fopen(path, "r");
    if (!f) { perror("open bundle"); return -1; }
    char line[MAX_LINE];
    while (fgets(line, sizeof(line), f)) {
        line[strcspn(line, "\r\n")] = 0;
        if (line[0] == 0 || line[0] == '#') continue;
        if (!strncmp(line, "TARGET ", 7)) {
            target = strtoull(line + 7, NULL, 10);
        } else if (!strncmp(line, "SCOPE ", 6)) {
            if (n_scopes < MAX_RULES)
                sscanf(line + 6, "%u %u", &scopes[n_scopes].subject_hash, &scopes[n_scopes].resource_hash),
                n_scopes++;
        } else if (!strncmp(line, "RULE ", 5)) {
            if (n_rules < MAX_RULES) {
                unsigned sh, rh, ph, act, al;
                char rel[240] = {0};
                /* path 放最后，可能含空格 */
                int got = sscanf(line + 5, "%u %u %u %u %u %239[^\n]", &sh, &rh, &ph, &act, &al, rel);
                if (got >= 5) {
                    memset(&rules[n_rules], 0, sizeof(rules[0]));
                    rules[n_rules].k.subject_hash = sh; rules[n_rules].k.resource_hash = rh;
                    rules[n_rules].k.path_hash = ph; rules[n_rules].k.action = act;
                    rules[n_rules].v.subject_hash = sh; rules[n_rules].v.resource_hash = rh;
                    rules[n_rules].v.path_hash = ph; rules[n_rules].v.action = act;
                    rules[n_rules].v.allow = (__u8)al;
                    size_t len = strlen(rel);
                    if (len > 239) len = 239;
                    memcpy(rules[n_rules].v.relative_path, rel, len);
                    rules[n_rules].v.path_len = (__u8)len;
                    n_rules++;
                }
            }
        } else if (!strncmp(line, "META ", 5)) {
            sscanf(line + 5, "%u %u %u %u %63s", &abi, &generation, &rule_count, &scope_count, policy_version);
        }
    }
    fclose(f);
    return 0;
}

static __u32 fnv1a32(const char *str)
{
    __u32 h = 2166136261u;
    while (*str) { h ^= (unsigned char)*str++; h *= 16777619u; }
    return h;
}

static int libbpf_print_fn(enum libbpf_print_level level, const char *format, va_list args)
{
    return vfprintf(stderr, format, args);
}

static int build_generation(const char *live_root, int *fds)
{
    fds[0] = bpf_map_create(BPF_MAP_TYPE_HASH, "gg_target", 4, 8, 1, NULL);
    if (fds[0] < 0) { perror("target"); return -1; }
    __u32 zero = 0;
    bpf_map_update_elem(fds[0], &zero, &target, BPF_ANY);

    fds[1] = bpf_map_create(BPF_MAP_TYPE_HASH, "gg_meta", 4, 56, 1, NULL);
    if (fds[1] < 0) { perror("meta"); return -1; }
    __u8 meta[56] = {0};
    memcpy(meta, &abi, 4);
    __u64 gen = generation; memcpy(meta + 8, &gen, 8);
    memcpy(meta + 16, &rule_count, 4); memcpy(meta + 20, &scope_count, 4);
    strncpy((char *)(meta + 24), policy_version, 31);
    bpf_map_update_elem(fds[1], &zero, meta, BPF_ANY);

    fds[2] = bpf_map_create(BPF_MAP_TYPE_HASH, "gg_scope", 8, 4, 4096, NULL);
    if (fds[2] < 0) { perror("scope"); return -1; }
    __u32 one = 1;
    /* 内核态按 (0,0) 查 scope（单目标场景 subject/resource 用 0 占位，见 map-abi.md §8.2）。
     * bundle 里的真实 hash 仅用于审计，这里统一写 (0,0) 与内核一致。 */
    struct gg_scope_key zero_scope = { 0, 0 };
    bpf_map_update_elem(fds[2], &zero_scope, &one, BPF_ANY);

    fds[3] = bpf_map_create(BPF_MAP_TYPE_HASH, "gg_rules", 16, 260, 4096, NULL);
    if (fds[3] < 0) { perror("rules"); return -1; }
    for (int i = 0; i < n_rules; i++) {
        /* 用「live_root + relative_path」的全路径重算 path_hash，
         * 与内核态 bpf_d_path 拿到的绝对路径保持一致
         * （bundle 里的 path_hash 是相对路径算的，仅作参考）。 */
        char full[512];
        snprintf(full, sizeof(full), "%s/%s", live_root, rules[i].v.relative_path);
        __u32 full_hash = fnv1a32(full);
        rules[i].k.path_hash = full_hash;
        rules[i].v.path_hash = full_hash;
        /* 单目标场景：subject/resource 用 0 占位，与内核态查询一致 */
        rules[i].k.subject_hash = 0;  rules[i].k.resource_hash = 0;
        rules[i].v.subject_hash = 0;  rules[i].v.resource_hash = 0;
        bpf_map_update_elem(fds[3], &rules[i].k, &rules[i].v, BPF_ANY);
    }

    return 0;
}

int main(int argc, char **argv)
{
    if (argc < 3) { fprintf(stderr, "用法: %s <bundle.txt> <live_root>\n", argv[0]); return 1; }
    const char *bundle = argv[1], *live_root = argv[2];

    if (parse_bundle(bundle) != 0) return 1;
    printf("Bundle 解析: target=%llu rules=%d scopes=%d abi=%u gen=%u pv=%s\n",
           target, n_rules, n_scopes, abi, generation, policy_version);
    /* 若给了 cgroup 路径（第 3 参），用 kernfs id 覆盖（最可靠） */
    if (argc >= 4) {
        unsigned long long kid = cgroup_kernfs_id(argv[3]);
        if (kid == 0) { fprintf(stderr, "无法解析 cgroup 路径: %s\n", argv[3]); return 1; }
        printf("cgroup 路径 %s -> kernfs id = %llu（覆盖 bundle 的 %llu）\n",
               argv[3], kid, target);
        target = kid;
    }
    if (target == 0) { fprintf(stderr, "bundle 缺少 TARGET\n"); return 1; }

    libbpf_set_print(libbpf_print_fn);
    struct guard *skel = guard__open_and_load();
    if (!skel) { fprintf(stderr, "加载 skeleton 失败\n"); return 1; }

    int gen_fds[4];
    if (build_generation(live_root, gen_fds) != 0) { guard__destroy(skel); return 1; }
    printf("代已构建: target=%d meta=%d scope=%d rules=%d\n",
           gen_fds[0], gen_fds[1], gen_fds[2], gen_fds[3]);

    __u32 slot = 0;
    if (bpf_map__update_elem(skel->maps.gen_target, &slot, 4, &gen_fds[0], 4, BPF_ANY)
        || bpf_map__update_elem(skel->maps.gen_meta, &slot, 4, &gen_fds[1], 4, BPF_ANY)
        || bpf_map__update_elem(skel->maps.gen_scope, &slot, 4, &gen_fds[2], 4, BPF_ANY)
        || bpf_map__update_elem(skel->maps.gen_rules, &slot, 4, &gen_fds[3], 4, BPF_ANY)) {
        fprintf(stderr, "填充外层槽位失败\n"); guard__destroy(skel); return 1;
    }

    // inode 白名单：对所有 allow=1 且 action=1(write) 的规则，stat 实际路径
    int inode_ok = 0;
    for (int i = 0; i < n_rules; i++) {
        if (rules[i].v.allow != 1 || rules[i].k.action != 1) continue;
        char full[512];
        snprintf(full, sizeof(full), "%s/%s", live_root, rules[i].v.relative_path);
        struct stat st;
        if (stat(full, &st) != 0) {
            printf("  跳过 inode（stat 失败）: %s\n", full);
            continue;
        }
        __u32 kdev = (__u32)((major(st.st_dev) << 20) | minor(st.st_dev));
        struct gg_inode_key ik = { (__u64)st.st_ino, kdev, 0 };
        __u32 onev = 1;
        if (bpf_map__update_elem(skel->maps.gg_inode, &ik, sizeof(ik), &onev, 4, BPF_ANY) == 0) {
            printf("  inode 白名单: %s ino=%llu dev=%u\n", full, (unsigned long long)st.st_ino, kdev);
            inode_ok++;
        }
    }
    printf("inode 白名单条目: %d\n", inode_ok);

    __u32 zero = 0, active = 0;
    if (bpf_map__update_elem(skel->maps.gg_active, &zero, 4, &active, 4, BPF_ANY)) {
        fprintf(stderr, "激活失败\n"); guard__destroy(skel); return 1;
    }
    printf("ACTIVE GEN = %u\n", active);

    if (guard__attach(skel)) { fprintf(stderr, "attach 失败\n"); guard__destroy(skel); return 1; }
    printf("Guard 已挂载（bundle 驱动）。Ctrl-C 停止。\n");
    for (;;) sleep(1);

    guard__destroy(skel);
    return 0;
}
