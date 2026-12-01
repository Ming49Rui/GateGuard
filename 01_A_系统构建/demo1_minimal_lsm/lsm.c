// SPDX-License-Identifier: (LGPL-2.1 OR BSD-2-Clause)
// Copyright (c) 2024 David Di
// GateGuard A 板块：最小 BPF LSM 拒绝 demo 的用户态加载器（Demo 1）
// 来源：基于 libbpf-bootstrap examples/c/lsm.c 改造（commit ac021d8...）

#include <stdio.h>
#include <unistd.h>
#include <sys/resource.h>
#include <bpf/libbpf.h>
#include "lsm.skel.h"

static int libbpf_print_fn(enum libbpf_print_level level, const char *format, va_list args)
{
	return vfprintf(stderr, format, args);
}

int main(int argc, char **argv)
{
	struct lsm *skel;
	int err = 0;

	/* 设置 libbpf 错误与调试信息回调 */
	libbpf_set_print(libbpf_print_fn);

	/* 打开、加载并校验 BPF 程序 */
	skel = lsm__open_and_load();
	if (!skel) {
		fprintf(stderr, "Failed to open and load BPF skeleton\n");
		goto cleanup;
	}

	/* 挂载 LSM 处理程序到 file_open 钩子 */
	err = lsm__attach(skel);
	if (err) {
		fprintf(stderr, "Failed to attach BPF skeleton\n");
		goto cleanup;
	}

	printf("Successfully started! file_open LSM hook is now enforcing.\n");
	printf("Try: `echo test > /tmp/protected.txt` in another terminal -> it should fail with EPERM.\n");
	printf("Press Ctrl-C to stop and detach.\n");

	for (;;) {
		/* 保持程序运行，等待信号 */
		sleep(1);
	}

cleanup:
	lsm__destroy(skel);
	return -err;
}
