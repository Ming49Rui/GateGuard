// SPDX-License-Identifier: (LGPL-2.1 OR BSD-2-Clause)
// GateGuard A：Collector 加载器（阶段 2 真实采集验证）
// 用法：collector_loader <cgroup_id> <duration_s>
// 输出：采集到的 open 事件（path / flags / ret）

#include <stdio.h>
#include <unistd.h>
#include <string.h>
#include <errno.h>
#include <stdlib.h>
#include <signal.h>
#include <time.h>
#include <bpf/libbpf.h>
#include <bpf/bpf.h>
#include "collector.skel.h"

#define MAX_PATH 256
#define TASK_COMM_LEN 16

struct open_event {
    __u64 cgroup_id;
    __u32 pid;
    __u32 tid;
    char comm[TASK_COMM_LEN];
    char path[MAX_PATH];
    __u64 flags;
    __s64 ret;
    __u64 ts_ns;
};

static volatile int stop = 0;
static int event_count = 0;

static void on_sig(int sig) { stop = 1; }

static int handle_event(void *ctx, void *data, size_t size)
{
    struct open_event *e = data;
    event_count++;
    const char *res = e->ret < 0 ? "FAILED" : "SUCCESS";
    printf("[事件%d] pid=%u comm=%s path=%s flags=0x%llx ret=%lld (%s)\n",
           event_count, e->pid, e->comm, e->path,
           (unsigned long long)e->flags, (long long)e->ret, res);
    fflush(stdout);
    return 0;
}

static int libbpf_print_fn(enum libbpf_print_level level, const char *format, va_list args)
{
    return vfprintf(stderr, format, args);
}

int main(int argc, char **argv)
{
    struct collector *skel;
    struct ring_buffer *rb = NULL;
    int err = 0;
    __u64 cgid = 0;
    __u32 zero = 0;
    int duration = 5;

    if (argc < 2) { fprintf(stderr, "用法: %s <cgroup_id> [duration_s]\n", argv[0]); return 1; }
    cgid = strtoull(argv[1], NULL, 0);
    if (argc >= 3) duration = atoi(argv[2]);   /* 0 或负数 = 常驻 */

    signal(SIGINT, on_sig);
    signal(SIGTERM, on_sig);
    libbpf_set_print(libbpf_print_fn);

    skel = collector__open_and_load();
    if (!skel) { fprintf(stderr, "Failed to load collector skeleton\n"); return 1; }

    err = bpf_map__update_elem(skel->maps.target_cgroup, &zero, sizeof(zero), &cgid, sizeof(cgid), BPF_ANY);
    if (err) { fprintf(stderr, "Failed to set target cgroup: %d\n", err); goto cleanup; }
    printf("采集目标 cgroup = %llu, 持续 %d 秒\n", (unsigned long long)cgid, duration);
    fflush(stdout);

    err = collector__attach(skel);
    if (err) { fprintf(stderr, "Failed to attach: %d\n", err); goto cleanup; }

    rb = ring_buffer__new(bpf_map__fd(skel->maps.events), handle_event, NULL, NULL);
    if (!rb) { fprintf(stderr, "Failed to create ring buffer\n"); goto cleanup; }
    printf("Collector attached, 开始采集...\n");
    fflush(stdout);

    /* duration > 0：采集指定秒数后退出（一次性）
     * duration <= 0：常驻，直到收到 SIGINT/SIGTERM（供 systemd 托管） */
    time_t end = duration > 0 ? time(NULL) + duration : 0;
    while (!stop && (duration <= 0 || time(NULL) < end)) {
        err = ring_buffer__poll(rb, 100);
        if (err < 0 && err != -EINTR) { fprintf(stderr, "poll error: %d\n", err); break; }
    }

    printf("采集结束：共 %d 个事件\n", event_count);
    fflush(stdout);

cleanup:
    ring_buffer__free(rb);
    collector__destroy(skel);
    return err < 0 ? 1 : 0;
}
