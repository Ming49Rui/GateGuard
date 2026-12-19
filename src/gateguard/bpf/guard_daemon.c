// SPDX-License-Identifier: (LGPL-2.1 OR BSD-2-Clause)
// GateGuard A：Guard 常驻守护进程（同实例热更新 + 模式切换）
//
// 协议（行式，stdin 收命令，stdout 回执，均 flush）：
//   -> INSTALL <bundle_file> <epoch>
//   <- RECEIPT status=installed map_abi_version=1 generation=<g> install_epoch=<e> \
//              rule_count=<n> scope_count=<m> policy_version=<pv> checksum=ok slot=<s>
//   -> MODE <learning|permissive|enforcing>
//   <- MODE_OK enforced=<0|1> mode=<name>
//   -> STATUS
//   <- STATUS slot=<s> install_epoch=<e> mode=<name>
//   -> STOP
//   <- BYE
// 启动时输出 READY pid=<n>
//
// 设计要点：
//   - 进程常驻：BPF 程序只 attach 一次，后续 INSTALL 只换 map 内容（真热更新）。
//   - 双槽：每次 INSTALL 建一套新内层表填入非活跃槽，再一次 update gg_active 切换，
//     同时写入新 install_epoch；旧代 fd 在切换后关闭。
//   - 任何准备步骤失败都不切换，保留旧代并把失败原因回执给上层。

#define _GNU_SOURCE 1
#include <stdio.h>
#include <unistd.h>
#include <string.h>
#include <errno.h>
#include <stdlib.h>
#include <stdint.h>
#include <sys/stat.h>
#include <sys/socket.h>
#include <sys/sysmacros.h>
#include <bpf/libbpf.h>
#include <bpf/bpf.h>
#ifdef GG_SHARED
#include "shared.skel.h"
#define SLOTS (2 * GG_MAX_SERVICES)
#include <dirent.h>
#include <fcntl.h>
#include <limits.h>
#else
#include "guard.skel.h"
#define SLOTS 2
#endif
#include "guard_audit.h"

static void json_text(const char *s, size_t limit) {
    putchar('"');
    for (size_t i=0; i<limit && s[i]; i++) {
        unsigned char c=(unsigned char)s[i];
        if (c=='"' || c=='\\') { putchar('\\'); putchar(c); }
        else if (c<32) printf("\\u%04x",c); else putchar(c);
    }
    putchar('"');
}
static int audit_event(void *ctx, void *data, size_t size) {
    if (size < sizeof(struct gg_audit_event)) return 0;
    const struct gg_audit_event *e=data;
    printf("AUDIT {\"ts_ns\":%llu,\"cgroup_id\":%llu,\"ino\":%llu,\"dev\":%u,\"pid\":%u,\"tid\":%u,\"resource_hash\":%u,\"action\":%u,\"denied\":%u,\"enforced\":%u,\"hook\":%u,\"policy_version\":",
           (unsigned long long)e->ts_ns,(unsigned long long)e->cgroup_id,(unsigned long long)e->ino,
           e->dev,e->pid,e->tid,e->resource_hash,e->action,e->denied,e->enforced,e->hook);
    json_text(e->policy_version,32); printf(",\"path\":"); json_text(e->path,256); puts("}");
    return 0;
}

#define MAX_LINE 4096
#ifdef GG_SHARED
#define MAX_ROOTS GG_MAX_FILES
#else
#define MAX_ROOTS 8
#endif
#define PATH_MAX_LEN 256
#define MAX_ROOT_LEN 200
#define MAX_RULES 4096
#define NGEN 5   /* target, meta, scope, rules, inode */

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

#define GG_MODE_LEARNING   0
#define GG_MODE_PERMISSIVE 1
#define GG_MODE_ENFORCING  2

/* ---------------- 全局状态 ---------------- */
static struct guard *skel = NULL;
static int gens[SLOTS][NGEN];          /* 两代内层表 fd；-1 表示空 */
static __u32 active_slot = 0;
static uint64_t active_epoch = 0;
static __u32 current_mode = GG_MODE_LEARNING;

static struct {
    struct gg_rule_key k;
    struct gg_rule_val v;
} *rules = NULL;
static struct { __u32 resource_hash; char rel[240]; } *files = NULL;
static struct { __u32 resource_hash; char root_relative[200]; } scopes[MAX_ROOTS];
static int n_rules = 0, n_scopes = 0, n_files = 0;
static uint64_t bundle_generation = 0;
static unsigned long long bundle_target = 0;
static char bundle_pv[64] = "";
static char bundle_live_root[512] = "";
static int declared_rule_count = -1, declared_scope_count = -1;

static __u32 fnv1a32(const char *s)
{
    __u32 h = 2166136261u;
    while (*s) { h ^= (unsigned char)*s++; h *= 16777619u; }
    return h;
}

static void reply(const char *fmt, ...) __attribute__((format(printf, 1, 2)));
static void reply(const char *fmt, ...)
{
    va_list ap; va_start(ap, fmt);
    vprintf(fmt, ap);
    va_end(ap);
    printf("\n");
    fflush(stdout);
}

static const char *mode_name(__u32 m)
{
    return m == GG_MODE_ENFORCING ? "enforcing"
         : m == GG_MODE_PERMISSIVE ? "permissive" : "learning";
}

/* ---------------- bundle 解析 ---------------- */
static void reset_bundle_state(void)
{
    n_rules = n_scopes = n_files = 0;
    bundle_generation = 0; bundle_target = 0;
    bundle_pv[0] = 0; bundle_live_root[0] = 0;
    declared_rule_count = declared_scope_count = -1;
    if (!rules) rules = calloc(MAX_RULES, sizeof(*rules));
    if (!files) files = calloc(MAX_RULES, sizeof(*files));
}

static int parse_bundle(const char *path)
{
    reset_bundle_state();
    if (!rules || !files) return -1;
    FILE *f = fopen(path, "r");
    if (!f) return -1;
    char line[MAX_LINE];
    while (fgets(line, sizeof(line), f)) {
        line[strcspn(line, "\r\n")] = 0;
        if (line[0] == 0 || line[0] == '#') continue;
        if (!strncmp(line, "EPOCH ", 6)) {
            /* 由命令参数给出，忽略文件内值 */
        } else if (!strncmp(line, "POLICY_VERSION ", 15)) {
            if (strlen(line+15) > 31) { fclose(f); return -1; }
            strcpy(bundle_pv, line+15);
        } else if (!strncmp(line, "GENERATION ", 11)) {
            errno = 0; char *end = NULL;
            unsigned long long g = strtoull(line + 11, &end, 10);
            if (errno || end == line + 11 || *end || g == 0) { fclose(f); return -1; }
            bundle_generation = (uint64_t)g;
        } else if (!strncmp(line, "TARGET ", 7)) {
            errno = 0; char *end = NULL;
            unsigned long long t = strtoull(line + 7, &end, 10);
            if (errno || end == line + 7 || *end || t == 0) { fclose(f); return -1; }
            bundle_target = t;
        } else if (!strncmp(line, "LIVE_ROOT ", 10)) {
            if (strlen(line+10) >= sizeof(bundle_live_root)) { fclose(f); return -1; }
            strcpy(bundle_live_root, line+10);
        } else if (!strncmp(line, "SCOPE_COUNT ", 12)) {
            declared_scope_count = atoi(line + 12);
        } else if (!strncmp(line, "RULE_COUNT ", 11)) {
            declared_rule_count = atoi(line + 11);
        } else if (!strncmp(line, "SCOPE ", 6)) {
            unsigned rh; char root[200] = {0};
            if (sscanf(line + 6, "%u %199s", &rh, root) != 2) { fclose(f); return -1; }
            if (n_scopes >= MAX_ROOTS) { fclose(f); return -1; }
            scopes[n_scopes].resource_hash = rh;
            snprintf(scopes[n_scopes].root_relative, 200, "%s", root);
            n_scopes++;
        } else if (!strncmp(line, "FILE ", 5)) {
            unsigned rh; char rel[240] = {0};
            if (sscanf(line + 5, "%u %239[^\n]", &rh, rel) != 2) { fclose(f); return -1; }
            if (n_files >= MAX_RULES) { fclose(f); return -1; }
            size_t L = strlen(rel);
            if (L == 0 || L > 239) { fclose(f); return -1; }
            files[n_files].resource_hash = rh;
            memcpy(files[n_files].rel, rel, L + 1);
            n_files++;
        } else if (!strncmp(line, "RULE ", 5)) {
            unsigned sh, rh, ph, act;
            char joined[240] = {0};
            if (sscanf(line + 5, "%u %u %u %u %239[^\n]", &sh, &rh, &ph, &act, joined) != 5) {
                fclose(f); return -1;
            }
            (void)sh;
            if (n_rules >= MAX_RULES) { fclose(f); return -1; }
            if (act > 1) { fclose(f); return -1; }
            size_t L = strlen(joined);
            if (L == 0 || L > 239) { fclose(f); return -1; }
            memset(&rules[n_rules], 0, sizeof(rules[0]));
            rules[n_rules].k.subject_hash = 0;
            rules[n_rules].k.resource_hash = rh;
            rules[n_rules].k.path_hash = ph;
            rules[n_rules].k.action = act;
            rules[n_rules].v.subject_hash = 0;
            rules[n_rules].v.resource_hash = rh;
            rules[n_rules].v.path_hash = ph;
            rules[n_rules].v.action = act;
            rules[n_rules].v.allow = 1;
            memcpy(rules[n_rules].v.relative_path, joined, L);
            rules[n_rules].v.path_len = (__u8)L;
            n_rules++;
        } else {
            fclose(f); return -1;
        }
    }
    fclose(f);
    if (!bundle_generation || !bundle_target || !bundle_pv[0] || !bundle_live_root[0]) return -1;
    if (declared_rule_count != n_rules || declared_scope_count != n_scopes) return -1;
    return 0;
}

/* ---------------- 建代 ---------------- */
static void close_gen(int slot)
{
    for (int i = 0; i < NGEN; i++) {
        if (gens[slot][i] > 0) { close(gens[slot][i]); gens[slot][i] = -1; }
    }
}

#ifdef GG_SHARED
static __u32 hash_path(const char *path)
{
    __u32 h = 2166136261u;
    while (*path) h = (h ^ (unsigned char)*path++) * 16777619u;
    return h;
}
#endif

static int build_generation(int slot, char *err, size_t errlen)
{
    int *fds = gens[slot];
    close_gen(slot);

#ifndef GG_SHARED
    fds[0] = bpf_map_create(BPF_MAP_TYPE_HASH, "gg_target", 4, 8, 1, NULL);
#endif
    fds[1] = bpf_map_create(BPF_MAP_TYPE_HASH, "gg_meta", 4, 56, 1, NULL);
    fds[2] = bpf_map_create(BPF_MAP_TYPE_HASH, "gg_scope", sizeof(struct gg_scope_key),
                            sizeof(struct gg_scope_val), 4096, NULL);
    fds[3] = bpf_map_create(BPF_MAP_TYPE_HASH, "gg_rules", 16, 260, 4096, NULL);
    fds[4] = bpf_map_create(BPF_MAP_TYPE_HASH, "gg_inode", sizeof(struct gg_inode_key), 4, 4096, NULL);
    for (int i = 0; i < NGEN; i++) {
#ifdef GG_SHARED
        if (i == 0) continue; // one routing map for the entire bank
#endif
        if (fds[i] < 0) { snprintf(err, errlen, "create_map_%d", i); return -1; }
    }

    __u32 zero = 0;
#ifndef GG_SHARED
    __u64 cgid = (__u64)bundle_target;
    if (bpf_map_update_elem(fds[0], &zero, &cgid, BPF_ANY)) { snprintf(err, errlen, "target"); return -1; }

#endif
    __u8 meta[56] = {0};
    __u32 abi = 1; memcpy(meta, &abi, 4);
    memcpy(meta + 8, &bundle_generation, 8);
    __u32 rc = (__u32)n_rules, sc = (__u32)n_scopes;
    memcpy(meta + 16, &rc, 4); memcpy(meta + 20, &sc, 4);
    strncpy((char *)(meta + 24), bundle_pv, 31);
    if (bpf_map_update_elem(fds[1], &zero, meta, BPF_ANY)) { snprintf(err, errlen, "meta"); return -1; }

#ifdef GG_SHARED
    struct gg_scope_key root_key = {0};
    struct gg_scope_val root_val = { .root_len = strlen(bundle_live_root) };
    if (root_val.root_len >= MAX_ROOT_LEN) return -1;
    memcpy(root_val.root_path, bundle_live_root, root_val.root_len);
    if (bpf_map_update_elem(fds[2], &root_key, &root_val, BPF_NOEXIST)) return -1;
    for (int i = 0; i < n_files; i++) {
        struct gg_scope_key fk = { .idx = hash_path(files[i].rel), .reserved = 1 };
        struct gg_scope_val fv = { .resource_hash = files[i].resource_hash };
        if (bpf_map_update_elem(fds[2], &fk, &fv, BPF_NOEXIST)) return -1;
    }
#else
    for (int i = 0; i < n_scopes; i++) {
        struct gg_scope_key sk = { .idx = (__u32)i, .reserved = 0 };
        struct gg_scope_val sv; memset(&sv, 0, sizeof(sv));
        sv.resource_hash = scopes[i].resource_hash;
        char full[MAX_ROOT_LEN + 512];
        snprintf(full, sizeof(full), "%s/%s", bundle_live_root, scopes[i].root_relative);
        size_t L = strlen(full);
        if (L == 0 || L >= MAX_ROOT_LEN) { snprintf(err, errlen, "root_too_long"); return -1; }
        memcpy(sv.root_path, full, L);
        sv.root_len = (__u32)L;
        if (bpf_map_update_elem(fds[2], &sk, &sv, BPF_ANY)) { snprintf(err, errlen, "scope"); return -1; }
    }

#endif
    /* inode：先登记全部受保护文件（权限 0），再由规则置位 */
    for (int i = 0; i < n_files; i++) {
        struct stat st;
        if (stat(files[i].rel, &st) != 0) { snprintf(err, errlen, "inode_stat"); return -1; }
        __u32 kdev = (__u32)((major(st.st_dev) << 20) | minor(st.st_dev));
        struct gg_inode_key ik = { (__u64)st.st_ino, kdev, 0 };
        __u32 zero_perm = 0;
        if (bpf_map_update_elem(fds[4], &ik, &zero_perm, BPF_ANY)) { snprintf(err, errlen, "inode_reg"); return -1; }
    }
    for (int i = 0; i < n_rules; i++) {
        if (bpf_map_update_elem(fds[3], &rules[i].k, &rules[i].v, BPF_ANY)) { snprintf(err, errlen, "rule"); return -1; }
        struct stat st;
        if (stat(rules[i].v.relative_path, &st) != 0) { snprintf(err, errlen, "rule_inode_stat"); return -1; }
        __u32 kdev = (__u32)((major(st.st_dev) << 20) | minor(st.st_dev));
        struct gg_inode_key ik = { (__u64)st.st_ino, kdev, 0 };
        __u32 bit = (rules[i].k.action == 0) ? PERM_BIT_READ : PERM_BIT_WRITE;
        __u32 got = 0;
        if (bpf_map_lookup_elem(fds[4], &ik, &got) == 0) bit |= got;
        if (bpf_map_update_elem(fds[4], &ik, &bit, BPF_ANY)) { snprintf(err, errlen, "inode_perm"); return -1; }
    }
    return 0;
}

/* 把某槽的 5 个 fd 填入外层，并原子切换 */
#ifdef GG_SHARED
// The registered cgroups and protected files cannot shrink during hot swaps.
// Role names sorted by byte value make assignments independent of readdir order.
struct registry {
    int count, file_count;
    char names[GG_MAX_SERVICES][26];
    __u64 targets[GG_MAX_SERVICES];
    char paths[GG_MAX_FILES][240];
    __u32 resources[GG_MAX_FILES];
};
static struct registry members;

static int compare_role(const void *a, const void *b) { return strcmp(a, b); }

static int load_roles(const char *path, struct registry *reg)
{
    DIR *dir = opendir(path);
    if (!dir) return -1;
    struct dirent *e;
    errno = 0;
    while ((e = readdir(dir))) {
        const char *name = e->d_name;
        if (!strcmp(name, ".") || !strcmp(name, "..")) continue;
        size_t n = strlen(name);
        struct stat st;
        if (reg->count >= GG_MAX_SERVICES || n > 25 || name[0] < 'a' || name[0] > 'z'
                || strspn(name, "abcdefghijklmnopqrstuvwxyz0123456789_") != n
                || fstatat(dirfd(dir), name, &st, AT_SYMLINK_NOFOLLOW) || !S_ISREG(st.st_mode)) {
            closedir(dir);
            return -1;
        }
        memcpy(reg->names[reg->count++], name, n+1);
    }
    int rc = errno;
    closedir(dir);
    if (rc || !reg->count) return -1;
    qsort(reg->names, reg->count, sizeof(reg->names[0]), compare_role);
    return 0;
}

static int check_catalog(struct registry *next, int first)
{
    if (!n_files || n_files > GG_MAX_FILES || n_files != n_scopes
        || (!first && n_files != next->file_count) || bundle_live_root[0] != '/') return -1;
    next->file_count = n_files;
    for (int i=0; i<n_files; ++i) {
        char prefix[MAX_LINE];
        const char *key = scopes[i].root_relative;
        if (!key[0] || strchr(key, '/') || hash_path(key) != files[i].resource_hash
            || files[i].resource_hash != scopes[i].resource_hash) return -1;
        int len = snprintf(prefix, sizeof(prefix), "%s/%s/", bundle_live_root, key);
        if (len <= 0 || len >= sizeof(files[i].rel) || strncmp(files[i].rel, prefix, len)
            || strchr(files[i].rel + len, '/')) return -1;
        char actual[PATH_MAX];
        struct stat st;
        if (!realpath(files[i].rel, actual) || strcmp(files[i].rel, actual)
            || stat(actual, &st) || !S_ISREG(st.st_mode) || st.st_nlink != 1) return -1;
        for (int j=0; j<i; j++)
            if (files[i].resource_hash == files[j].resource_hash) return -1;
        if (first) {
            strcpy(next->paths[i], files[i].rel);
            next->resources[i] = files[i].resource_hash;
        } else if (strcmp(next->paths[i], files[i].rel)
                || next->resources[i] != files[i].resource_hash) return -1;
    }
    for (int i=0; i<n_rules; i++) {
        const char *path = rules[i].v.relative_path;
        if (hash_path(path) != rules[i].k.path_hash) return -1;
        int j = 0;
        while (j<n_files && files[j].resource_hash != rules[i].k.resource_hash) ++j;
        if (j==n_files || strcmp(files[j].rel, path)) return -1;
    }
    return 0;
}
static int bound;

static void clear_group(void)
{
    __u32 zero = 0;
    if (bound && bpf_map_delete_elem(bpf_map__fd(skel->maps.gg_active), &zero)) {
        reply("ERR clear"); return;
    }
    bound = 0;
    for (__u32 s = 0; s < SLOTS; s++) {
        struct bpf_map *maps[] = {skel->maps.gen_target, skel->maps.gen_meta,
            skel->maps.gen_scope, skel->maps.gen_rules, skel->maps.gen_inode};
        for (int i=0; i<NGEN; i++)
            bpf_map_delete_elem(bpf_map__fd(maps[i]), &s);
        close_gen(s);
    }
    reply("CLEARED");
}

static void install_group(const char *dir)
{
    __u32 bank = 1 - active_slot, zero = 0;
    struct registry next = {0};
    if (load_roles(dir, &next) || (bound && members.count != next.count)) {
        reply("GROUP_FAILED roles"); return;
    }
    char err[64] = "invalid_bundle";
    int routes = bpf_map_create(BPF_MAP_TYPE_HASH,"gg_routes",8,4,GG_MAX_SERVICES,NULL);
    if (routes < 0) { reply("GROUP_FAILED routes"); return; }
    for (int i=0; i<next.count; i++) {
        __u32 slot = bank*GG_MAX_SERVICES + i;
        char path[MAX_LINE], version[32];
        snprintf(version,sizeof(version),"power-%.25s",next.names[i]);
        if (snprintf(path,sizeof(path),"%s/%s",dir,next.names[i]) >= (int)sizeof(path)
            || parse_bundle(path) || strcmp(bundle_pv, version)
            || check_catalog(&next, i==0)) goto failed;
        next.targets[i] = bundle_target;
        if (bpf_map_update_elem(routes,&next.targets[i],&slot,BPF_NOEXIST)) goto failed;
        if (build_generation(slot,err,sizeof(err))) goto failed;
        if (bpf_map__update_elem(skel->maps.gen_meta,&slot,4,&gens[slot][1],4,BPF_ANY)
            || bpf_map__update_elem(skel->maps.gen_scope,&slot,4,&gens[slot][2],4,BPF_ANY)
            || bpf_map__update_elem(skel->maps.gen_rules,&slot,4,&gens[slot][3],4,BPF_ANY)
            || bpf_map__update_elem(skel->maps.gen_inode,&slot,4,&gens[slot][4],4,BPF_ANY)) goto failed;
    }
    if (bound && memcmp(&members, &next, sizeof(next))) goto failed;
    struct gg_active_val av = {.slot=bank, .install_epoch=active_epoch+1};
    if (bpf_map__update_elem(skel->maps.gen_target,&bank,4,&routes,4,BPF_ANY)
        || bpf_map_update_elem(bpf_map__fd(skel->maps.gg_active),&zero,&av,BPF_ANY)) goto failed;
    members = next;
    bound=1; active_slot=bank; active_epoch=av.install_epoch;
    close(routes);
    reply("GROUP_OK epoch=%llu bank=%u",(unsigned long long)active_epoch,bank);
    return;
failed:
    close(routes);
    for (int i=0; i<GG_MAX_SERVICES; i++) close_gen(bank*GG_MAX_SERVICES+i);
    reply("GROUP_FAILED %s",err);
}
#else
static int commit_generation(int slot, uint64_t epoch, char *err, size_t errlen)
{
    __u32 s = (__u32)slot;
    if (bpf_map__update_elem(skel->maps.gen_target, &s, 4, &gens[slot][0], 4, BPF_ANY)
        || bpf_map__update_elem(skel->maps.gen_meta, &s, 4, &gens[slot][1], 4, BPF_ANY)
        || bpf_map__update_elem(skel->maps.gen_scope, &s, 4, &gens[slot][2], 4, BPF_ANY)
        || bpf_map__update_elem(skel->maps.gen_rules, &s, 4, &gens[slot][3], 4, BPF_ANY)
        || bpf_map__update_elem(skel->maps.gen_inode, &s, 4, &gens[slot][4], 4, BPF_ANY)) {
        snprintf(err, errlen, "fill_slot"); return -1;
    }
    __u32 zero = 0;
    struct gg_active_val av = { .slot = s, .reserved = 0, .install_epoch = epoch };
    if (bpf_map__update_elem(skel->maps.gg_active, &zero, 4, &av, sizeof(av), BPF_ANY)) {
        snprintf(err, errlen, "activate"); return -1;
    }
    active_slot = s;
    active_epoch = epoch;
    return 0;
}

/* ---------------- 命令处理 ---------------- */
static void do_install(const char *bundle_file, uint64_t epoch)
{
    char err[64] = "";
    if (parse_bundle(bundle_file) != 0) { reply("RECEIPT status=failed reason=bundle_parse"); return; }
    if (epoch == 0) { reply("RECEIPT status=failed reason=bad_epoch"); return; }

    int target_slot = (int)(1 - active_slot);
    if (build_generation(target_slot, err, sizeof(err)) != 0) {
        close_gen(target_slot);                      /* 丢弃半成品，旧代不动 */
        reply("RECEIPT status=failed reason=%s", err);
        return;
    }
    if (commit_generation(target_slot, epoch, err, sizeof(err)) != 0) {
        close_gen(target_slot);
        reply("RECEIPT status=failed reason=%s", err);
        return;
    }
    reply("RECEIPT status=installed map_abi_version=1 generation=%llu install_epoch=%llu "
          "rule_count=%d scope_count=%d policy_version=%s checksum=ok slot=%u",
          (unsigned long long)bundle_generation, (unsigned long long)epoch,
          n_rules, n_scopes, bundle_pv, active_slot);
}

static void do_mode(const char *name)
{
    __u32 m;
    if (!strcmp(name, "learning")) m = GG_MODE_LEARNING;
    else if (!strcmp(name, "permissive")) m = GG_MODE_PERMISSIVE;
    else if (!strcmp(name, "enforcing")) m = GG_MODE_ENFORCING;
    else { reply("MODE_ERR reason=unknown_mode"); return; }

    __u32 zero = 0;
    if (bpf_map__update_elem(skel->maps.gg_mode, &zero, 4, &m, 4, BPF_ANY)) {
        reply("MODE_ERR reason=map_update"); return;
    }
    /* 回读核验，不从参数推断 */
    __u32 got = 0xFFFF;
    if (bpf_map__lookup_elem(skel->maps.gg_mode, &zero, 4, &got, 4, 0) != 0 || got != m) {
        reply("MODE_ERR reason=verify_failed"); return;
    }
    current_mode = got;
    reply("MODE_OK enforced=%d mode=%s", got == GG_MODE_ENFORCING ? 1 : 0, mode_name(got));
}

#endif
#ifdef GG_SHARED
/* Transfer a second reference to both LSM links before accepting any policy.
 * The supervisor retains them until the protected children have exited. */
static int retain_links(int sock)
{
    int links[] = { bpf_link__fd(skel->links.file_open),
                    bpf_link__fd(skel->links.file_permission) };
    if (links[0] < 0 || links[1] < 0) return -1;
    char marker = 'G';
    struct iovec iov = { .iov_base = &marker, .iov_len = 1 };
    union { struct cmsghdr align; char bytes[CMSG_SPACE(sizeof(links))]; } control = {0};
    struct msghdr msg = { .msg_iov=&iov, .msg_iovlen=1,
                          .msg_control=control.bytes, .msg_controllen=sizeof(control.bytes) };
    struct cmsghdr *c = CMSG_FIRSTHDR(&msg);
    c->cmsg_level = SOL_SOCKET;
    c->cmsg_type = SCM_RIGHTS;
    c->cmsg_len = CMSG_LEN(sizeof(links));
    memcpy(CMSG_DATA(c), links, sizeof(links));
    return sendmsg(sock, &msg, MSG_NOSIGNAL) == 1 ? 0 : -1;
}
#endif

int main(int argc, char **argv)
{
    if (!getenv("GG_BPF_DEBUG")) libbpf_set_print(NULL);
    skel = guard__open_and_load();
    if (!skel) { reply("ERROR skeleton_load"); return 1; }
    struct ring_buffer *audit = ring_buffer__new(bpf_map__fd(skel->maps.gg_audit), audit_event, NULL, NULL);
    if (!audit) { guard__destroy(skel); return 1; }
    for (int s = 0; s < SLOTS; s++)
        for (int i = 0; i < NGEN; i++) gens[s][i] = -1;

    if (guard__attach(skel)) { reply("ERROR attach"); return 1; }

    __u32 zero = 0, learn = GG_MODE_LEARNING;
    bpf_map__update_elem(skel->maps.gg_mode, &zero, 4, &learn, 4, BPF_ANY);

#ifdef GG_SHARED
    __u32 enforcing = GG_MODE_ENFORCING;
    if (bpf_map_update_elem(bpf_map__fd(skel->maps.gg_mode),&zero,&enforcing,BPF_ANY))
        return 1;
    current_mode = enforcing;
    if (argc != 2 || retain_links(atoi(argv[1]))) return 1;
    close(atoi(argv[1]));
#endif
    reply("READY pid=%d", (int)getpid());

    char line[MAX_LINE];
    while (fgets(line, sizeof(line), stdin)) {
        line[strcspn(line, "\r\n")] = 0;
        if (line[0] == 0) continue;
#ifdef GG_SHARED
        if (!strncmp(line,"GROUP ",6)) {
            install_group(line+6);
        } else if (!strcmp(line,"CLEAR")) {
            clear_group();
#else
        if (!strncmp(line, "INSTALL ", 8)) {
            char path[MAX_LINE] = {0};
            unsigned long long ep = 0;
            if (sscanf(line + 8, "%4095s %llu", path, &ep) != 2) {
                reply("RECEIPT status=failed reason=bad_command");
            } else {
                do_install(path, (uint64_t)ep);
            }
        } else if (!strncmp(line, "MODE ", 5)) {
            do_mode(line + 5);
#endif
        } else if (!strcmp(line, "AUDIT")) {
            ring_buffer__consume(audit);
            __u64 lost=0; __u32 k=0;
            bpf_map__lookup_elem(skel->maps.gg_audit_lost,&k,4,&lost,8,0);
            reply("AUDIT_DONE lost=%llu",(unsigned long long)lost);
        } else if (!strcmp(line, "STATUS")) {
            reply("STATUS slot=%u install_epoch=%llu mode=%s",
                  active_slot, (unsigned long long)active_epoch, mode_name(current_mode));
        } else if (!strcmp(line, "STOP")) {
            reply("BYE");
            break;
        } else {
            reply("ERR unknown_command");
        }
    }

    for (int s = 0; s < SLOTS; s++) close_gen(s);
    ring_buffer__free(audit);
    guard__destroy(skel);
    free(rules); free(files);
    return 0;
}
