// SPDX-License-Identifier: (LGPL-2.1 OR BSD-2-Clause)
// GateGuard A 板块：Demo 2 用户态加载器
// 来源：基于 libbpf-bootstrap lsm.c 改造（commit ac021d8...）
//
// 职责：
//   1. 读取"当前进程所在 cgroup"的 inode（= cgroup ID），写入 map1
//   2. 把受保护路径写入 map2
//   3. 加载并 attach BPF LSM 程序

#include <stdio.h>
#include <unistd.h>
#include <string.h>
#include <errno.h>
#include <stdlib.h>
#include <sys/stat.h>
#include <bpf/libbpf.h>
#include "lsm.skel.h"

#define PATH_MAX_LEN 256

static int libbpf_print_fn(enum libbpf_print_level level, const char *format, va_list args)
{
	return vfprintf(stderr, format, args);
}

// 读取当前进程所在 cgroup 的 inode（cgroup v2 的 ID = 目录 inode）
static int get_current_cgroup_id(__u64 *out)
{
	FILE *f;
	char line[4096];
	char path[4096];

	// 读 /proc/self/cgroup，格式如 "0::/user.slice/....scope"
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

	// 取第三个冒号后的路径
	char *p = strrchr(line, ':');
	if (!p) {
		fprintf(stderr, "unexpected /proc/self/cgroup format: %s\n", line);
		return -1;
	}
	p++;  // 跳过冒号
	p[strcspn(p, "\n")] = '\0';  // 去掉换行

	// 拼出 cgroup 目录的完整路径
	snprintf(path, sizeof(path), "/sys/fs/cgroup%s", p);

	// stat 拿 inode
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
	char protected_path[PATH_MAX_LEN];

	// 受保护路径（argv[1]，默认 /tmp/protected.txt）
	if (argc >= 2)
		snprintf(protected_path, sizeof(protected_path), "%s", argv[1]);
	else
		snprintf(protected_path, sizeof(protected_path), "/tmp/protected.txt");

	libbpf_set_print(libbpf_print_fn);

	skel = lsm__open_and_load();
	if (!skel) {
		fprintf(stderr, "Failed to open and load BPF skeleton\n");
		goto cleanup;
	}

	// 1. 确定目标 cgroup ID：
	//    - 若 argv[2] 给出数字，则用它作为目标 cgroup inode（手动指定）
	//    - 否则读取当前进程 cgroup ID（= 与加载器同 cgroup）
	if (argc >= 3) {
		cgid = strtoull(argv[2], NULL, 0);
		if (cgid == 0) {
			fprintf(stderr, "Invalid cgroup id: %s\n", argv[2]);
			goto cleanup;
		}
		printf("Using manually specified cgroup id = %llu\n", (unsigned long long)cgid);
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
	printf("Registered target cgroup id = %llu (inode of current cgroup)\n",
	       (unsigned long long)cgid);

	// 2. 把受保护路径写入 map2
	// 注意：map 的 key 是固定 char[256]，key 长度必须传 sizeof(protected_path)，
	// 不能传 strlen+1（否则报 "unexpected key size ... expected 256"）。
	err = bpf_map__update_elem(skel->maps.protected_paths, protected_path,
				   sizeof(protected_path), &one, sizeof(one), BPF_ANY);
	if (err) {
		fprintf(stderr, "Failed to add protected path: %d\n", err);
		goto cleanup;
	}
	printf("Protected path registered: %s\n", protected_path);

	// 3. attach 到 file_open 钩子
	err = lsm__attach(skel);
	if (err) {
		fprintf(stderr, "Failed to attach BPF skeleton\n");
		goto cleanup;
	}

	printf("Successfully started! Only processes in cgroup %llu are enforced.\n",
	       (unsigned long long)cgid);
	printf("Try (same terminal/cgroup): echo test > %s -> EPERM\n", protected_path);
	printf("Press Ctrl-C to stop.\n");

	for (;;) {
		sleep(1);
	}

cleanup:
	lsm__destroy(skel);
	return -err;
}
