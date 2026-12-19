#ifndef GATEGUARD_AUDIT_H
#define GATEGUARD_AUDIT_H
#define GG_MAX_SERVICES 8
#define GG_MAX_FILES 64
struct gg_audit_event {
    __u64 ts_ns, cgroup_id, ino;
    __u32 dev, pid, tid, resource_hash, action, denied, enforced, hook;
    char policy_version[32];
    char path[256];
};
_Static_assert(sizeof(struct gg_audit_event) == 344, "audit ABI");
#endif
