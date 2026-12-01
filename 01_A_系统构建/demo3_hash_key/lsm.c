// SPDX-License-Identifier: (LGPL-2.1 OR BSD-2-Clause)
// GateGuard A 板块：Demo 3 用户态加载器
// 来源：基于 Demo2 改造
//
// 职责：
//   1. 读取当前进程 cgroup inode，写入 registered_cgroup
//   2. 对 argv[1] 的路径算 FNV-1a 哈希，构造 gg_rule_key 写入 gg_rules（allow 表）
//   3. 加载并 attach file_open LSM 程序
//
// 验证方法（同一终端/cgroup）：
//   把某个路径加进 allow 表后，写它会成功；写一个没加进表的路径会被 EPERM 拒绝。

#include <stdio.h>
#include <unistd.h>
#include <string.h>
#include <errno.h>
#include <stdlib.h>
#include <sys/stat.h>
#include <bpf/libbpf.h>
#include "lsm.skel.h"

#define PATH_MAX_LEN 256
#define ACTION_WRITE 1

// 与内核态一致的结构（两边同源，布局不漂移）
struct gg_rule_key {
	__u32 subject_hash;
	__u32 resource_hash;
	__u32 path_hash;
	__u32 action;
};

static int libbpf_print_fn(enum libbpf_print_level level, const char *format, va_list args)
{
	return vfprintf(stderr, format, args);
}

// FNV-1a 32bit，与内核态 lsm.bpf.c 逐字节一致
static __u32 fnv1a32(const char *s)
{
	__u32 h = 2166136261u;
	while (*s) {
		h ^= (unsigned char)*s++;
		h *= 16777619u;
	}
	return h;
}

static int get_current_cgroup_id(__u64 *out)
{
	FILE *f;
	char line[4096];
	char path[4096];

	f = fopen("/proc/self/cgroup", "r");
	if (!f) {
		perror("fopen /proc/self/cgroup");
		return -1;
	}
	if (!fgets(line, sizeof(line), f)) {
		fclose(f);
		return -1;
	}
	fclose(f);

	char *p = strrchr(line, ':');
	if (!p) {
		fprintf(stderr, "unexpected /proc/self/cgroup format: %s\n", line);
		return -1;
	}
	p++;
	p[strcspn(p, "\n")] = '\0';
	snprintf(path, sizeof(path), "/sys/fs/cgroup%s", p);

	struct stat st;
	if (stat(path, &st) != 0) {
		perror("stat cgroup dir");
		return -1;
	}
	*out = (__u64)st.st_ino;
	return 0;
}

int main(int argc, char **argv)
{
	struct lsm *skel;
	int err = 0;
	__u64 cgid = 0;
	__u32 zero = 0;
	__u8 one = 1;
	char allowed_path[PATH_MAX_LEN];

	if (argc >= 2)
		snprintf(allowed_path, sizeof(allowed_path), "%s", argv[1]);
	else
		snprintf(allowed_path, sizeof(allowed_path), "/tmp/allowed.txt");

	libbpf_set_print(libbpf_print_fn);

	skel = lsm__open_and_load();
	if (!skel) {
		fprintf(stderr, "Failed to open and load BPF skeleton\n");
		goto cleanup;
	}

	// 1. 登记 cgroup
	if (argc >= 3) {
		cgid = strtoull(argv[2], NULL, 0);
		if (cgid == 0) {
			fprintf(stderr, "Invalid cgroup id: %s\n", argv[2]);
			goto cleanup;
		}
	} else if (get_current_cgroup_id(&cgid) != 0) {
		fprintf(stderr, "Failed to get current cgroup id\n");
		goto cleanup;
	}
	err = bpf_map__update_elem(skel->maps.registered_cgroup, &zero, sizeof(zero),
				   &cgid, sizeof(cgid), BPF_ANY);
	if (err) {
		fprintf(stderr, "Failed to register cgroup: %d\n", err);
		goto cleanup;
	}
	printf("Registered target cgroup id = %llu\n", (unsigned long long)cgid);

	// 2. 把 allowed 路径算哈希、写入 gg_rules
	struct gg_rule_key key = {
		.subject_hash = 0,
		.resource_hash = 0,
		.path_hash = fnv1a32(allowed_path),
		.action = ACTION_WRITE,
	};
	err = bpf_map__update_elem(skel->maps.gg_rules, &key, sizeof(key),
				   &one, sizeof(one), BPF_ANY);
	if (err) {
		fprintf(stderr, "Failed to add allow rule: %d\n", err);
		goto cleanup;
	}
	printf("Allow rule added: %s -> path_hash=0x%x, key_size=%zu\n",
	       allowed_path, key.path_hash, sizeof(key));

	// 3. attach
	err = lsm__attach(skel);
	if (err) {
		fprintf(stderr, "Failed to attach BPF skeleton\n");
		goto cleanup;
	}

	printf("Successfully started!\n");
	printf("  write to %s  -> allowed (in allow table)\n", allowed_path);
	printf("  write to any other path -> EPERM (default deny)\n");
	printf("Press Ctrl-C to stop.\n");

	for (;;) {
		sleep(1);
	}

cleanup:
	lsm__destroy(skel);
	return -err;
}
