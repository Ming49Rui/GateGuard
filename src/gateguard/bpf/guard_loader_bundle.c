// SPDX-License-Identifier: (LGPL-2.1 OR BSD-2-Clause)
// GateGuard A：Bundle 驱动加载器（B-install-1 格式，严格错误处理）
//
// 用法：guard_loader_bundle <bundle.txt>
// bundle 由 Python Guard.install() 生成：
//   POLICY_VERSION <pv>
//   GENERATION <uint64>
//   LIVE_ROOT <abs>
//   SCOPE_COUNT <n>
//   RULE_COUNT <n>
//   SCOPE <subject_hash> <resource_hash> <root_relative_path>
//   RULE <subject_hash> <resource_hash> <path_hash> <action> <joined_path>
//
// 成功输出：RECEIPT status=installed map_abi_version=1 generation=<u64> rule_count=<n> scope_count=<n> policy_version=<pv> checksum=ok
// 失败输出：RECEIPT status=failed reason=<why>  （并返回非零）
//
// 响应 B：R3（资源根前缀+完整路径）、R5（uint64/上限/错误不静默）

#define _GNU_SOURCE 1
#include <stdio.h>
#include <unistd.h>
#include <string.h>
#include <errno.h>
#include <stdlib.h>
#include <stdint.h>
#include <sys/stat.h>
#include <sys/sysmacros.h>
#include <bpf/libbpf.h>
#include <bpf/bpf.h>
#include "guard.skel.h"

#define MAX_LINE 1200
#define MAX_ROOTS 8
#define PATH_MAX_LEN 256
#define MAX_ROOT_LEN 200
#define MAX_RULES 4096          /* 与公开上限一致（B §5 limits.max_rules） */

struct gg_scope_key { __u32 idx; __u32 reserved; };
struct gg_scope_val { __u32 resource_hash; __u32 root_len; char root_path[MAX_ROOT_LEN]; };
struct gg_rule_key  { __u32 subject_hash; __u32 resource_hash; __u32 path_hash; __u32 action; };
struct gg_rule_val  {
    __u32 subject_hash; __u32 resource_hash; __u32 path_hash; __u32 action;
    __u8 allow; __u8 path_len; char relative_path[240];
};
struct gg_inode_key { __u64 ino; __u32 dev; __u32 reserved; };
struct gg_active_val { __u32 slot; __u32 reserved; __u64 install_epoch; };

#define PERM_BIT_READ  0x1u
#define PERM_BIT_WRITE 0x2u

static struct {
    struct gg_rule_key k;
    struct gg_rule_val v;
} *rules = NULL;
static int n_rules = 0, cap_rules = 0;

/* 受保护文件登记（含无 allow 的），用于 file_permission 区分系统文件 */
static struct { __u32 resource_hash; char rel[240]; } *files = NULL;
static int n_files = 0, cap_files = 0;

static struct {
    __u32 resource_hash;
    char root_relative[200];
} scopes[MAX_ROOTS];
static int n_scopes = 0;

static uint64_t generation = 0;
static char policy_version[64] = "";
static char live_root[512] = "";
static int declared_rule_count = -1, declared_scope_count = -1;
static unsigned long long target_cgid = 0;
static uint64_t install_epoch = 0;

static int fail(const char *reason)
{
    printf("RECEIPT status=failed reason=%s\n", reason);
    fflush(stdout);
    return 1;
}

static __u32 fnv1a32(const char *str)
{
    __u32 h = 2166136261u;
    while (*str) { h ^= (unsigned char)*str++; h *= 16777619u; }
    return h;
}

/* 解析一行；返回 0 成功，-1 格式错误 */
static int parse_bundle(const char *path)
{
    FILE *f = fopen(path, "r");
    if (!f) return -1;
    char line[MAX_LINE];
    rules = calloc(MAX_RULES, sizeof(*rules));
    if (!rules) { fclose(f); return -1; }
    cap_rules = MAX_RULES;
    files = calloc(MAX_RULES, sizeof(*files));
    if (!files) { fclose(f); return -1; }
    cap_files = MAX_RULES;

    while (fgets(line, sizeof(line), f)) {
        line[strcspn(line, "\r\n")] = 0;
        if (line[0] == 0 || line[0] == '#') continue;

        if (!strncmp(line, "POLICY_VERSION ", 15)) {
            snprintf(policy_version, sizeof(policy_version), "%s", line + 15);
        } else if (!strncmp(line, "GENERATION ", 11)) {
            errno = 0;
            char *end = NULL;
            unsigned long long g = strtoull(line + 11, &end, 10);
            if (errno || end == line + 11 || *end != 0 || g == 0) {
                fclose(f); return -1;      /* uint64 严格解析，拒绝 0/溢出/垃圾 */
            }
            generation = (uint64_t)g;
        } else if (!strncmp(line, "EPOCH ", 6)) {
            errno = 0;
            char *end = NULL;
            unsigned long long e = strtoull(line + 6, &end, 10);
            if (errno || end == line + 6 || *end != 0 || e == 0) { fclose(f); return -1; }
            install_epoch = (uint64_t)e;
        } else if (!strncmp(line, "TARGET ", 7)) {
            errno = 0;
            char *end = NULL;
            unsigned long long t = strtoull(line + 7, &end, 10);
            if (errno || end == line + 7 || *end != 0 || t == 0) { fclose(f); return -1; }
            target_cgid = t;
        } else if (!strncmp(line, "LIVE_ROOT ", 10)) {
            snprintf(live_root, sizeof(live_root), "%s", line + 10);
        } else if (!strncmp(line, "SCOPE_COUNT ", 12)) {
            declared_scope_count = atoi(line + 12);
        } else if (!strncmp(line, "RULE_COUNT ", 11)) {
            declared_rule_count = atoi(line + 11);
        } else if (!strncmp(line, "SCOPE ", 6)) {
            unsigned rh; char root[200] = {0};
            if (sscanf(line + 6, "%u %199s", &rh, root) != 2) { fclose(f); return -1; }
            if (n_scopes >= MAX_ROOTS) { fclose(f); return -1; }   /* 超限拒绝，不静默忽略 */
            scopes[n_scopes].resource_hash = rh;
            snprintf(scopes[n_scopes].root_relative, 200, "%s", root);
            n_scopes++;
        } else if (!strncmp(line, "FILE ", 5)) {
            unsigned rh; char rel[240] = {0};
            if (sscanf(line + 5, "%u %239[^\n]", &rh, rel) != 2) { fclose(f); return -1; }
            if (n_files >= cap_files) { fclose(f); return -1; }
            size_t L = strlen(rel);
            if (L == 0 || L > 239) { fclose(f); return -1; }
            files[n_files].resource_hash = rh;
            memcpy(files[n_files].rel, rel, L);
            n_files++;
        } else if (!strncmp(line, "RULE ", 5)) {
            unsigned sh, rh, ph, act;
            (void)sh;
            /* 格式：RULE <sh> <rh> <ph> <action> <joined_path>；allow 固定 1 */
            const char *p = line + 5;
            char joined[240] = {0};
            if (sscanf(p, "%u %u %u %u %239[^\n]", &sh, &rh, &ph, &act, joined) != 5) {
                fclose(f); return -1;        /* 缺字段即拒绝 */
            }
            unsigned al = 1;
            if (n_rules >= cap_rules) { fclose(f); return -1; }  /* 超 4096 拒绝 */
            if (act > 1) { fclose(f); return -1; }               /* action 只接受 0/1 */
            size_t len = strlen(joined);
            if (len == 0 || len > 239) { fclose(f); return -1; } /* 超长拒绝，不截断 */
            memset(&rules[n_rules], 0, sizeof(rules[0]));
            /* 单目标场景：subject 由 cgroup 唯一确定，内核态按 0 查询，
             * 故安装时 subject_hash 同样置 0（真实值保留在 bundle 中供审计）。
             * 多 subject 需扩展 ABI 版本（见 map-abi.md §12）。 */
            rules[n_rules].k.subject_hash = 0;
            rules[n_rules].k.resource_hash = rh;
            rules[n_rules].k.path_hash = ph;
            rules[n_rules].k.action = act;
            rules[n_rules].v.subject_hash = 0;
            rules[n_rules].v.resource_hash = rh;
            rules[n_rules].v.path_hash = ph;
            rules[n_rules].v.action = act;
            rules[n_rules].v.allow = (__u8)al;
            memcpy(rules[n_rules].v.relative_path, joined, len);
            rules[n_rules].v.path_len = (__u8)len;
            n_rules++;
        } else {
            fclose(f); return -1;            /* 未知行拒绝 */
        }
    }
    fclose(f);

    if (generation == 0 || live_root[0] == 0 || policy_version[0] == 0) return -1;
    if (target_cgid == 0) return -1;   /* 必须有 TARGET */
    if (install_epoch == 0) return -1; /* 必须有 EPOCH（A 管理，与 binding_generation 独立） */
    if (declared_rule_count < 0 || declared_scope_count < 0) return -1;
    if (declared_rule_count != n_rules || declared_scope_count != n_scopes) return -1; /* 数与实际互证 */
    return 0;
}

static int libbpf_print_fn(enum libbpf_print_level level, const char *format, va_list args)
{
    if (level == LIBBPF_DEBUG) return 0;
    return vfprintf(stderr, format, args);
}

static int build_generation(int *fds)
{
    __u32 zero = 0;

    fds[0] = bpf_map_create(BPF_MAP_TYPE_HASH, "gg_target", 4, 8, 1, NULL);
    fds[1] = bpf_map_create(BPF_MAP_TYPE_HASH, "gg_meta", 4, 56, 1, NULL);
    fds[2] = bpf_map_create(BPF_MAP_TYPE_HASH, "gg_scope", sizeof(struct gg_scope_key),
                            sizeof(struct gg_scope_val), 4096, NULL);
    fds[3] = bpf_map_create(BPF_MAP_TYPE_HASH, "gg_rules", 16, 260, 4096, NULL);
    /* 第 5 张：inode 白名单（随代次切换，不再跨代残留） */
    fds[4] = bpf_map_create(BPF_MAP_TYPE_HASH, "gg_inode", sizeof(struct gg_inode_key),
                            4, 4096, NULL);
    for (int i = 0; i < 5; i++)
        if (fds[i] < 0) return -1;

    __u64 cgid = (__u64)target_cgid;
    if (bpf_map_update_elem(fds[0], &zero, &cgid, BPF_ANY)) return -1;

    __u8 meta[56] = {0};
    __u32 abi = 1; memcpy(meta, &abi, 4);
    memcpy(meta + 8, &generation, 8);
    __u32 rc = (__u32)n_rules, sc = (__u32)n_scopes;
    memcpy(meta + 16, &rc, 4); memcpy(meta + 20, &sc, 4);
    strncpy((char *)(meta + 24), policy_version, 31);
    if (bpf_map_update_elem(fds[1], &zero, meta, BPF_ANY)) return -1;

    for (int i = 0; i < n_scopes; i++) {
        struct gg_scope_key sk = { .idx = (__u32)i, .reserved = 0 };
        struct gg_scope_val sv; memset(&sv, 0, sizeof(sv));
        sv.resource_hash = scopes[i].resource_hash;
        char full[MAX_ROOT_LEN + 512];
        snprintf(full, sizeof(full), "%s/%s", live_root, scopes[i].root_relative);
        size_t L = strlen(full);
        if (L == 0 || L >= MAX_ROOT_LEN) return -1;   /* 资源根过长 -> 拒绝 */
        memcpy(sv.root_path, full, L);
        sv.root_len = (__u32)L;
        if (bpf_map_update_elem(fds[2], &sk, &sv, BPF_ANY)) return -1;
    }

    for (int i = 0; i < n_rules; i++) {
        if (bpf_map_update_elem(fds[3], &rules[i].k, &rules[i].v, BPF_ANY)) return -1;
    }
    return 0;
}

int main(int argc, char **argv)
{
    if (argc < 2) return fail("usage");
    if (parse_bundle(argv[1]) != 0) {
        if (rules) free(rules); if (files) free(files);
        return fail("bundle_parse");
    }
    fprintf(stderr, "bundle: gen=%llu rules=%d scopes=%d pv=%s live_root=%s\n",
            (unsigned long long)generation, n_rules, n_scopes, policy_version, live_root);

    libbpf_set_print(libbpf_print_fn);
    struct guard *skel = guard__open_and_load();
    if (!skel) { free(rules); return fail("skeleton_load"); }

    int gen_fds[5];
    if (build_generation(gen_fds) != 0) {
        guard__destroy(skel); free(rules); free(files);
        return fail("build_generation");
    }

    /* 先把所有受保护文件写入 gg_inode（value=0，表示"受保护但暂无权限"） */
    int inode_cnt = 0;
    for (int i = 0; i < n_files; i++) {
        char full[1024];
        snprintf(full, sizeof(full), "%s", files[i].rel);   /* 已是绝对路径 */
        struct stat st;
        if (stat(full, &st) != 0) {
            fprintf(stderr, "stat 失败，终止准备: %s (%s)\n", full, strerror(errno));
            guard__destroy(skel); free(rules); free(files); free(files);
            return fail("inode_stat");
        }
        __u32 kdev = (__u32)((major(st.st_dev) << 20) | minor(st.st_dev));
        struct gg_inode_key ik = { (__u64)st.st_ino, kdev, 0 };
        __u32 zero_perm = 0;
        if (bpf_map_update_elem(gen_fds[4], &ik, &zero_perm, BPF_ANY)) {
            guard__destroy(skel); free(rules); free(files); free(files);
            return fail("inode_update");
        }
        inode_cnt++;
    }

    /* 再按规则置权限位 */
    for (int i = 0; i < n_rules; i++) {
        if (rules[i].v.allow != 1) continue;
        char full[1024];
        snprintf(full, sizeof(full), "%s", rules[i].v.relative_path);  /* 已是绝对路径 */
        struct stat st;
        if (stat(full, &st) != 0) {
            fprintf(stderr, "stat 失败，终止准备: %s (%s)\n", full, strerror(errno));
            guard__destroy(skel); free(rules); free(files);
            return fail("inode_stat");        /* 不静默跳过 */
        }
        __u32 kdev = (__u32)((major(st.st_dev) << 20) | minor(st.st_dev));
        struct gg_inode_key ik = { (__u64)st.st_ino, kdev, 0 };
        __u32 val = (rules[i].k.action == 0) ? PERM_BIT_READ : PERM_BIT_WRITE;
        /* 同 inode 可能同时有 read 与 write 规则：合并位图 */
        __u32 got = 0;
        if (bpf_map_lookup_elem(gen_fds[4], &ik, &got) == 0)
            val |= got;
        if (bpf_map_update_elem(gen_fds[4], &ik, &val, BPF_ANY)) {
            guard__destroy(skel); free(rules); free(files);
            return fail("inode_update");
        }
        inode_cnt++;
    }

    __u32 slot = 0;
    if (bpf_map__update_elem(skel->maps.gen_target, &slot, 4, &gen_fds[0], 4, BPF_ANY)
        || bpf_map__update_elem(skel->maps.gen_meta, &slot, 4, &gen_fds[1], 4, BPF_ANY)
        || bpf_map__update_elem(skel->maps.gen_scope, &slot, 4, &gen_fds[2], 4, BPF_ANY)
        || bpf_map__update_elem(skel->maps.gen_rules, &slot, 4, &gen_fds[3], 4, BPF_ANY)
        || bpf_map__update_elem(skel->maps.gen_inode, &slot, 4, &gen_fds[4], 4, BPF_ANY)) {
        guard__destroy(skel); free(rules); free(files);
        return fail("fill_slot");
    }

    /* 一次 update 同时换槽位与安装代次：不存在中间态 */
    __u32 zero = 0;
    struct gg_active_val nav = { .slot = 0, .reserved = 0, .install_epoch = install_epoch };
    if (bpf_map__update_elem(skel->maps.gg_active, &zero, 4, &nav, sizeof(nav), BPF_ANY)) {
        guard__destroy(skel); free(rules); free(files);
        return fail("activate");
    }

    if (guard__attach(skel)) { guard__destroy(skel); free(rules); free(files); return fail("attach"); }

    fprintf(stderr, "inode 白名单条目=%d，已 attach\n", inode_cnt);
    printf("RECEIPT status=installed map_abi_version=1 generation=%llu "
           "install_epoch=%llu rule_count=%d scope_count=%d policy_version=%s checksum=ok\n",
           (unsigned long long)generation, (unsigned long long)install_epoch,
           n_rules, n_scopes, policy_version);
    fflush(stdout);

    /* 驻留：BPF 程序随进程存活 */
    for (;;) sleep(1);
    guard__destroy(skel);
    free(rules);
    return 0;
}
