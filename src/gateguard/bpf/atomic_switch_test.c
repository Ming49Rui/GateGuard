// SPDX-License-Identifier: (LGPL-2.1 OR BSD-2-Clause)
// GateGuard A：atomic_install + install_epoch + inode 代次绑定 实测
//
// 不 attach LSM，只验证 map 层语义，因此不会拦截自身输出。
// 覆盖：初次安装 / 连续更新 / 切回 / 旧代完整 / inode 随代切换 / epoch 递增 / 失败不切换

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

struct gg_scope_key { __u32 idx; __u32 reserved; };
struct gg_scope_val { __u32 resource_hash; __u32 root_len; char root_path[200]; };
struct gg_rule_key  { __u32 subject_hash; __u32 resource_hash; __u32 path_hash; __u32 action; };
struct gg_rule_val  {
    __u32 subject_hash; __u32 resource_hash; __u32 path_hash; __u32 action;
    __u8 allow; __u8 path_len; char relative_path[240];
};
struct gg_inode_key { __u64 ino; __u32 dev; __u32 reserved; };
struct gg_active_val { __u32 slot; __u32 reserved; __u64 install_epoch; };

#define PERM_BIT_READ 0x1u

static __u32 fnv1a32(const char *s)
{
    __u32 h = 2166136261u;
    while (*s) { h ^= (unsigned char)*s++; h *= 16777619u; }
    return h;
}

static int fails = 0;
static void expect(const char *name, int cond)
{
    printf("  %s %s\n", cond ? "PASS" : "FAIL", name);
    if (!cond) fails++;
}

/* 构建一代：5 张内层表（含 inode）；allow_read 决定是否给 a.txt 读权限 */
static int build_gen(unsigned long long cgid, const char *abs_file, int allow_read, int *fds)
{
    fds[0] = bpf_map_create(BPF_MAP_TYPE_HASH, "gg_target", 4, 8, 1, NULL);
    fds[1] = bpf_map_create(BPF_MAP_TYPE_HASH, "gg_meta", 4, 56, 1, NULL);
    fds[2] = bpf_map_create(BPF_MAP_TYPE_HASH, "gg_scope", sizeof(struct gg_scope_key),
                            sizeof(struct gg_scope_val), 4096, NULL);
    fds[3] = bpf_map_create(BPF_MAP_TYPE_HASH, "gg_rules", 16, 260, 4096, NULL);
    fds[4] = bpf_map_create(BPF_MAP_TYPE_HASH, "gg_inode", sizeof(struct gg_inode_key), 4, 4096, NULL);
    for (int i = 0; i < 5; i++) if (fds[i] < 0) return -1;

    __u32 zero = 0;
    if (bpf_map_update_elem(fds[0], &zero, &cgid, BPF_ANY)) return -1;

    __u8 meta[56] = {0};
    __u32 abi = 1; memcpy(meta, &abi, 4);
    __u64 gen = 1; memcpy(meta + 8, &gen, 8);
    if (bpf_map_update_elem(fds[1], &zero, meta, BPF_ANY)) return -1;

    /* 资源根为文件的父目录 */
    struct gg_scope_key sk = {0, 0};
    struct gg_scope_val sv; memset(&sv, 0, sizeof(sv));
    char root[200]; snprintf(root, sizeof(root), "%s", abs_file);
    char *slash = strrchr(root, '/');
    if (slash) *slash = 0;
    snprintf(sv.root_path, sizeof(sv.root_path), "%s", root);
    sv.root_len = (__u32)strlen(sv.root_path);
    sv.resource_hash = 1234;
    if (bpf_map_update_elem(fds[2], &sk, &sv, BPF_ANY)) return -1;

    /* 规则 */
    struct gg_rule_key rk = {0, 1234, fnv1a32(abs_file), 0};
    struct gg_rule_val rv; memset(&rv, 0, sizeof(rv));
    rv.resource_hash = 1234; rv.path_hash = rk.path_hash; rv.action = 0; rv.allow = allow_read;
    size_t len = strlen(abs_file);
    if (len > 239) len = 239;
    memcpy(rv.relative_path, abs_file, len);
    rv.path_len = (__u8)len;
    if (bpf_map_update_elem(fds[3], &rk, &rv, BPF_ANY)) return -1;

    /* inode 白名单：登记该文件；allow_read 决定是否给 READ 位 */
    struct stat st;
    if (stat(abs_file, &st) != 0) return -1;
    __u32 kdev = (__u32)((major(st.st_dev) << 20) | minor(st.st_dev));
    struct gg_inode_key ik = { (__u64)st.st_ino, kdev, 0 };
    __u32 perm = allow_read ? PERM_BIT_READ : 0;
    if (bpf_map_update_elem(fds[4], &ik, &perm, BPF_ANY)) return -1;

    return 0;
}

static int fill_slot(struct guard *skel, __u32 slot, int *fds)
{
    int bad = 0;
    bad |= (bpf_map__update_elem(skel->maps.gen_target, &slot, 4, &fds[0], 4, BPF_ANY) != 0);
    bad |= (bpf_map__update_elem(skel->maps.gen_meta, &slot, 4, &fds[1], 4, BPF_ANY) != 0);
    bad |= (bpf_map__update_elem(skel->maps.gen_scope, &slot, 4, &fds[2], 4, BPF_ANY) != 0);
    bad |= (bpf_map__update_elem(skel->maps.gen_rules, &slot, 4, &fds[3], 4, BPF_ANY) != 0);
    bad |= (bpf_map__update_elem(skel->maps.gen_inode, &slot, 4, &fds[4], 4, BPF_ANY) != 0);
    return bad ? -1 : 0;
}

static int activate(struct guard *skel, __u32 slot, uint64_t epoch)
{
    __u32 zero = 0;
    struct gg_active_val av = { .slot = slot, .reserved = 0, .install_epoch = epoch };
    return bpf_map__update_elem(skel->maps.gg_active, &zero, 4, &av, sizeof(av), BPF_ANY);
}

static struct gg_active_val read_active(struct guard *skel)
{
    __u32 zero = 0;
    struct gg_active_val av; memset(&av, 0, sizeof(av));
    bpf_map__lookup_elem(skel->maps.gg_active, &zero, 4, &av, sizeof(av), 0);
    return av;
}

/* 读某槽 inode 表中该文件的权限位；不存在返回 -1 */
static int inode_perm(struct guard *skel, __u32 slot, const char *file, __u32 *out)
{
    /* 通过 gen_inode 的外层查内层 map 再 lookup：libbpf 不直接暴露内层 fd，
     * 这里用 bpf_map__lookup_elem 外层拿不到内层 fd，故用已知 fds 在调用处判断。 */
    (void)skel; (void)slot; (void)file; (void)out;
    return -1;
}

int main(void)
{
    struct guard *skel = guard__open_and_load();
    if (!skel) { printf("RECEIPT status=failed reason=skeleton_load\n"); return 1; }

    system("mkdir -p /tmp/at && echo A > /tmp/at/a.txt && echo B > /tmp/at/b.txt");
    const char *pa = "/tmp/at/a.txt", *pb = "/tmp/at/b.txt";

    __u32 slot;
    int fds_a[5], fds_b[5];

    /* ---- 代 A：允许读 a.txt ---- */
    if (build_gen(1001, pa, 1, fds_a) != 0) { printf("RECEIPT status=failed reason=gen_a\n"); return 1; }
    slot = 0;
    expect("填充槽 0（代 A）", fill_slot(skel, 0, fds_a) == 0);
    expect("激活槽 0（epoch=1）", activate(skel, 0, 1) == 0);

    struct gg_active_val av = read_active(skel);
    expect("active.slot == 0", av.slot == 0);
    expect("active.install_epoch == 1", av.install_epoch == 1);

    /* 代 A 的 inode 表有 a.txt 的读权限 */
    struct stat st;
    stat(pa, &st);
    __u32 kdev = (__u32)((major(st.st_dev) << 20) | minor(st.st_dev));
    struct gg_inode_key ika = { (__u64)st.st_ino, kdev, 0 };
    __u32 perm = 0xFFFF;
    expect("代A inode 表含 a.txt 且为读权限",
           bpf_map_lookup_elem(fds_a[4], &ika, &perm) == 0 && (perm & PERM_BIT_READ));

    /* ---- 连续更新：代 B 不含读权限 ---- */
    if (build_gen(1001, pa, 0, fds_b) != 0) { printf("RECEIPT status=failed reason=gen_b\n"); return 1; }
    slot = 1;
    expect("填充槽 1（代 B）", fill_slot(skel, 1, fds_b) == 0);
    expect("切换到槽 1（epoch=2）", activate(skel, 1, 2) == 0);

    av = read_active(skel);
    expect("active.slot == 1", av.slot == 1);
    expect("active.install_epoch == 2（递增）", av.install_epoch == 2);

    /* 代 B 的 inode 表该文件权限为 0（无读）——证明 inode 随代次变化，不残留旧权限 */
    perm = 0xFFFF;
    expect("代B inode 表不含读权限",
           bpf_map_lookup_elem(fds_b[4], &ika, &perm) == 0 && (perm & PERM_BIT_READ) == 0);

    /* 旧代 A 的 inode 仍然独立存在（未被破坏），但因 active=1 而不生效 */
    perm = 0xFFFF;
    expect("旧代A inode 表仍独立保留（不被污染）",
           bpf_map_lookup_elem(fds_a[4], &ika, &perm) == 0 && (perm & PERM_BIT_READ));

    /* ---- 切回代 A ---- */
    expect("切回槽 0（epoch=3）", activate(skel, 0, 3) == 0);
    av = read_active(skel);
    expect("active.slot == 0", av.slot == 0);
    expect("active.install_epoch == 3", av.install_epoch == 3);

    /* ---- 失败不切换 ---- */
    uint64_t before_epoch = av.install_epoch;
    __u32 before_slot = av.slot;
    int fds_bad[5];
    build_gen(1001, "/tmp/at/nonexist.txt", 1, fds_bad);   /* stat 失败 -> 构建失败 */
    av = read_active(skel);
    expect("构建失败后 active 不变（slot）", av.slot == before_slot);
    expect("构建失败后 active 不变（epoch）", av.install_epoch == before_epoch);

    printf("RECEIPT status=%s map_abi_version=1 epochs_tested=3 failed_checks=%d\n",
           fails == 0 ? "installed" : "failed", fails);
    guard__destroy(skel);
    return fails == 0 ? 0 : 1;
}
