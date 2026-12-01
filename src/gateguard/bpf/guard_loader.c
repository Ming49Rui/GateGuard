// SPDX-License-Identifier: (LGPL-2.1 OR BSD-2-Clause)
// GateGuard A：Guard BPF 加载器（map-in-map 双缓冲原子切换）
//
// 流程（对应 ABI §7 三步）：
//   1. 预校验（此处简化：目标 cgroup 非零）
//   2. 构建新代内层表（用户态 bpf_map_create 创建 4 张内层表），写入全部规则
//   3. 原子切换：把新代内层 map fd 填入外层 gen_* 的非活跃槽，再 update gg_active
//
// 用法：guard_loader <allowed_path> [cgroup_id]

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

#define PATH_MAX_LEN 256

// 与内核态一致的结构布局
struct gg_scope_key { __u32 subject_hash; __u32 resource_hash; };
struct gg_rule_key  { __u32 subject_hash; __u32 resource_hash; __u32 path_hash; __u32 action; };
struct gg_inode_key { __u64 ino; __u32 dev; __u32 reserved; };
struct gg_rule_val  {
    __u32 subject_hash; __u32 resource_hash; __u32 path_hash; __u32 action;
    __u8 allow; __u8 path_len; char relative_path[240];
};

static int libbpf_print_fn(enum libbpf_print_level level, const char *format, va_list args)
{
    return vfprintf(stderr, format, args);
}

static __u32 fnv1a32(const char *s)
{
    __u32 h = 2166136261u;
    while (*s) { h ^= (unsigned char)*s++; h *= 16777619u; }
    return h;
}

static int get_current_cgroup_id(__u64 *out)
{
    FILE *f; char line[4096], path[4096];
    f = fopen("/proc/self/cgroup", "r");
    if (!f) return -1;
    if (!fgets(line, sizeof(line), f)) { fclose(f); return -1; }
    fclose(f);
    char *p = strrchr(line, ':');
    if (!p) return -1;
    p++; p[strcspn(p, "\n")] = '\0';
    snprintf(path, sizeof(path), "/sys/fs/cgroup%s", p);
    struct stat st;
    if (stat(path, &st) != 0) return -1;
    *out = (__u64)st.st_ino;
    return 0;
}

// 创建一代内层表，返回 4 个 fd（通过 out 数组）
static int build_generation(__u64 cgid, const char *allowed_path, int *fds)
{
    // target: key u32 -> value u64
    fds[0] = bpf_map_create(BPF_MAP_TYPE_HASH, "gg_target", sizeof(__u32), sizeof(__u64), 1, NULL);
    if (fds[0] < 0) { fprintf(stderr, "create target failed: %s\n", strerror(errno)); return -1; }
    __u32 zero = 0;
    if (bpf_map_update_elem(fds[0], &zero, &cgid, BPF_ANY)) { perror("target update"); return -1; }

    // meta: key u32 -> value 56B
    fds[1] = bpf_map_create(BPF_MAP_TYPE_HASH, "gg_meta", sizeof(__u32), 56, 1, NULL);
    if (fds[1] < 0) { fprintf(stderr, "create meta failed: %s\n", strerror(errno)); return -1; }
    __u8 meta[56] = {0};
    __u32 mav = 1; memcpy(meta, &mav, 4);            // map_abi_version = 1
    __u64 gen = 1;  memcpy(meta + 8, &gen, 8);        // binding_generation = 1
    __u32 rc = 1, sc = 1;
    memcpy(meta + 16, &rc, 4); memcpy(meta + 20, &sc, 4);
    memcpy(meta + 24, "profile:test", 12);
    if (bpf_map_update_elem(fds[1], &zero, meta, BPF_ANY)) { perror("meta update"); return -1; }

    // scope: key 8B -> value u32
    fds[2] = bpf_map_create(BPF_MAP_TYPE_HASH, "gg_scope", 8, sizeof(__u32), 4096, NULL);
    if (fds[2] < 0) { fprintf(stderr, "create scope failed: %s\n", strerror(errno)); return -1; }
    struct gg_scope_key skey = {0, 0};
    __u32 one = 1;
    if (bpf_map_update_elem(fds[2], &skey, &one, BPF_ANY)) { perror("scope update"); return -1; }

    // rules: key 16B -> value 260B
    fds[3] = bpf_map_create(BPF_MAP_TYPE_HASH, "gg_rules", 16, 260, 4096, NULL);
    if (fds[3] < 0) { fprintf(stderr, "create rules failed: %s\n", strerror(errno)); return -1; }
    struct gg_rule_key rkey = {0, 0, fnv1a32(allowed_path), 1};
    struct gg_rule_val rval; memset(&rval, 0, sizeof(rval));
    rval.path_hash = rkey.path_hash; rval.action = 1; rval.allow = 1;
    size_t plen = strlen(allowed_path);
    if (plen > 239) plen = 239;
    memcpy(rval.relative_path, allowed_path, plen);
    rval.path_len = (__u8)plen;
    if (bpf_map_update_elem(fds[3], &rkey, &rval, BPF_ANY)) { perror("rules update"); return -1; }

    return 0;
}

int main(int argc, char **argv)
{
    struct guard *skel;
    int err = 0;
    __u64 cgid = 0;
    char allowed_path[PATH_MAX_LEN];
    int gen_fds[4] = {-1, -1, -1, -1};
    __u32 slot = 0, zero = 0;

    if (argc >= 2) snprintf(allowed_path, sizeof(allowed_path), "%s", argv[1]);
    else snprintf(allowed_path, sizeof(allowed_path), "/tmp/gg_allowed.txt");

    libbpf_set_print(libbpf_print_fn);

    skel = guard__open_and_load();
    if (!skel) { fprintf(stderr, "Failed to open and load guard skeleton\n"); goto cleanup; }

    // 确定目标 cgroup
    if (argc >= 3) {
        cgid = strtoull(argv[2], NULL, 0);
        if (cgid == 0) { fprintf(stderr, "Invalid cgroup id\n"); goto cleanup; }
        printf("Using manual cgroup id = %llu\n", (unsigned long long)cgid);
    } else if (get_current_cgroup_id(&cgid) != 0) {
        fprintf(stderr, "Failed to get cgroup id\n"); goto cleanup;
    }
    printf("Target cgroup = %llu\n", (unsigned long long)cgid);

    // 2. 构建新代内层表（槽 0，因为 active 初始为 0 但表还没填，先填槽 0）
    if (build_generation(cgid, allowed_path, gen_fds) != 0) {
        fprintf(stderr, "Failed to build generation\n"); goto cleanup;
    }
    printf("Generation built: target=%d meta=%d scope=%d rules=%d\n",
           gen_fds[0], gen_fds[1], gen_fds[2], gen_fds[3]);

    // 3. 把内层 fd 填入外层 gen_* 的槽 0（激活前先挂好）
    if (bpf_map__update_elem(skel->maps.gen_target, &slot, sizeof(slot), &gen_fds[0], sizeof(int), BPF_ANY)
        || bpf_map__update_elem(skel->maps.gen_meta, &slot, sizeof(slot), &gen_fds[1], sizeof(int), BPF_ANY)
        || bpf_map__update_elem(skel->maps.gen_scope, &slot, sizeof(slot), &gen_fds[2], sizeof(int), BPF_ANY)
        || bpf_map__update_elem(skel->maps.gen_rules, &slot, sizeof(slot), &gen_fds[3], sizeof(int), BPF_ANY)) {
        fprintf(stderr, "Failed to fill gen slots: %s\n", strerror(errno)); goto cleanup;
    }
    printf("Gen slots filled for slot 0\n");

    // 4. 原子切换：置 active = 0（单点 update）
    if (bpf_map__update_elem(skel->maps.gg_active, &zero, sizeof(zero), &slot, sizeof(slot), BPF_ANY)) {
        fprintf(stderr, "Failed to activate: %s\n", strerror(errno)); goto cleanup;
    }
    printf("ACTIVE GEN = %u (atomic switch done)\n", slot);

    // 4.5 写入 inode 白名单（file_permission 用）
    {
        struct stat st;
        if (stat(allowed_path, &st) != 0) {
            fprintf(stderr, "stat allowed_path failed: %s\n", strerror(errno));
            goto cleanup;
        }
        /* 用户态 st_dev 是 glibc new_encode_dev 格式，内核 s_dev 是 MKDEV((major<<20)|minor)。
         * 必须转换，否则 inode 白名单永远匹配不上（会导致全拒）。 */
        __u32 kdev = (__u32)((major(st.st_dev) << 20) | minor(st.st_dev));
        struct gg_inode_key ikey = { .ino = (__u64)st.st_ino,
                                     .dev = kdev, .reserved = 0 };
        __u32 one_v = 1;
        if (bpf_map__update_elem(skel->maps.gg_inode, &ikey, sizeof(ikey),
                                 &one_v, sizeof(one_v), BPF_ANY)) {
            fprintf(stderr, "Failed to add inode rule: %s\n", strerror(errno));
            goto cleanup;
        }
        printf("Inode allow added: ino=%llu dev=%u (kernel MKDEV format)\n",
               (unsigned long long)st.st_ino, kdev);
    }

    // 5. attach
    err = guard__attach(skel);
    if (err) { fprintf(stderr, "Failed to attach: %d\n", err); goto cleanup; }
    printf("Guard attached. write %s allowed; others in scope denied.\n", allowed_path);
    printf("Press Ctrl-C to stop.\n");

    for (;;) sleep(1);

cleanup:
    guard__destroy(skel);
    return -err;
}
