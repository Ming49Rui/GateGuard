// SPDX-License-Identifier: GPL-2.0
// GateGuard A 板块：Collector BPF（阶段 2，参考 BCC opensnoop）
// 采集目标 cgroup 内进程的 open/openat 调用：路径、flags、返回值。
//
// 只采目标 cgroup 内进程（bpf_get_current_cgroup_id 比对），emit 不阻塞裁决。
// 事件通过 ringbuf 上报用户态。

#include "vmlinux.h"
#include <bpf/bpf_helpers.h>
#include <bpf/bpf_tracing.h>
#include <bpf/bpf_core_read.h>

char LICENSE[] SEC("license") = "GPL";

#define MAX_PATH 256
#define TASK_COMM_LEN 16
#define MAX_ARGS 6

// 登记的目标 cgroup
struct {
    __uint(type, BPF_MAP_TYPE_HASH);
    __uint(max_entries, 1);
    __type(key, __u32);
    __type(value, __u64);
} target_cgroup SEC(".maps");

// 进行中的 open 调用（key=tid，value=路径+flags）
struct pending {
    char path[MAX_PATH];
    __u64 flags;
    __u64 start_ns;
};

struct {
    __uint(type, BPF_MAP_TYPE_HASH);
    __uint(max_entries, 8192);
    __type(key, __u32);
    __type(value, struct pending);
} pending_opens SEC(".maps");

// 事件结构（上报用户态，对齐 schema 3.1 Event）
struct open_event {
    __u64 cgroup_id;
    __u32 pid;
    __u32 tid;
    char comm[TASK_COMM_LEN];
    char path[MAX_PATH];
    __u64 flags;
    __s64 ret;          // open 返回值（fd 或负数 errno）
    __u64 ts_ns;
};

struct {
    __uint(type, BPF_MAP_TYPE_RINGBUF);
    __uint(max_entries, 1 << 20);  // 1MB ringbuf
} events SEC(".maps");

// 判断是否目标 cgroup 内进程
static __always_inline int is_target(void)
{
    __u32 zero = 0;
    __u64 *t = bpf_map_lookup_elem(&target_cgroup, &zero);
    if (!t)
        return 0;
    return *t == bpf_get_current_cgroup_id();
}

SEC("tracepoint/syscalls/sys_enter_openat")
int trace_enter_openat(struct trace_event_raw_sys_enter *ctx)
{
    if (!is_target())
        return 0;

    __u32 tid = (__u32)bpf_get_current_pid_tgid();
    struct pending p = {0};

    // 读 pathname（参数 2）
    const char *filename = (const char *)ctx->args[1];
    bpf_probe_read_user_str(p.path, sizeof(p.path), filename);

    p.flags = ctx->args[2];  // flags
    p.start_ns = bpf_ktime_get_ns();

    bpf_map_update_elem(&pending_opens, &tid, &p, BPF_ANY);
    return 0;
}

SEC("tracepoint/syscalls/sys_exit_openat")
int trace_exit_openat(struct trace_event_raw_sys_exit *ctx)
{
    if (!is_target())
        return 0;

    __u32 tid = (__u32)bpf_get_current_pid_tgid();
    struct pending *p = bpf_map_lookup_elem(&pending_opens, &tid);
    if (!p)
        return 0;

    struct open_event *e = bpf_ringbuf_reserve(&events, sizeof(*e), 0);
    if (!e) {
        // ringbuf 满，记录丢失（用户态从 ringbuf 丢包计数感知）
        return 0;
    }

    e->cgroup_id = bpf_get_current_cgroup_id();
    e->pid = (__u32)(bpf_get_current_pid_tgid() >> 32);
    e->tid = tid;
    bpf_get_current_comm(&e->comm, sizeof(e->comm));
    __builtin_memcpy(e->path, p->path, sizeof(e->path));
    e->flags = p->flags;
    e->ret = ctx->ret;
    e->ts_ns = bpf_ktime_get_ns();

    bpf_ringbuf_submit(e, 0);
    bpf_map_delete_elem(&pending_opens, &tid);
    return 0;
}

// open（老 syscall）同样采集
SEC("tracepoint/syscalls/sys_enter_open")
int trace_enter_open(struct trace_event_raw_sys_enter *ctx)
{
    if (!is_target())
        return 0;
    __u32 tid = (__u32)bpf_get_current_pid_tgid();
    struct pending p = {0};
    const char *filename = (const char *)ctx->args[0];
    bpf_probe_read_user_str(p.path, sizeof(p.path), filename);
    p.flags = ctx->args[1];
    p.start_ns = bpf_ktime_get_ns();
    bpf_map_update_elem(&pending_opens, &tid, &p, BPF_ANY);
    return 0;
}

SEC("tracepoint/syscalls/sys_exit_open")
int trace_exit_open(struct trace_event_raw_sys_exit *ctx)
{
    if (!is_target())
        return 0;
    __u32 tid = (__u32)bpf_get_current_pid_tgid();
    struct pending *p = bpf_map_lookup_elem(&pending_opens, &tid);
    if (!p)
        return 0;
    struct open_event *e = bpf_ringbuf_reserve(&events, sizeof(*e), 0);
    if (!e)
        return 0;
    e->cgroup_id = bpf_get_current_cgroup_id();
    e->pid = (__u32)(bpf_get_current_pid_tgid() >> 32);
    e->tid = tid;
    bpf_get_current_comm(&e->comm, sizeof(e->comm));
    __builtin_memcpy(e->path, p->path, sizeof(e->path));
    e->flags = p->flags;
    e->ret = ctx->ret;
    e->ts_ns = bpf_ktime_get_ns();
    bpf_ringbuf_submit(e, 0);
    bpf_map_delete_elem(&pending_opens, &tid);
    return 0;
}
