// SPDX-License-Identifier: GPL-2.0-only
// Buzz OS Fortress Edition — Real eBPF Watchpoint Program (Rev 4 §6.1, FD2)
// Compiled inside buzz-os-builder container via:
//   clang -O2 -g -target bpf -D__TARGET_ARCH_x86 -c ebpf_watchpoint.c -o ebpf_watchpoint.o

#include <linux/bpf.h>
#include <linux/types.h>

#ifndef SEC
#define SEC(NAME) __attribute__((section(NAME), used))
#endif

#ifndef __uint
#define __uint(name, val) int (*name)[val]
#endif
#ifndef __type
#define __type(name, val) typeof(val) *name
#endif

static void *(*bpf_map_lookup_elem)(void *map, const void *key) = (void *)1;
static __u64 (*bpf_get_current_pid_tgid)(void) = (void *)14;
static long (*bpf_get_current_comm)(void *buf, __u32 size_of_buf) = (void *)16;
static __u64 (*bpf_get_current_cgroup_id)(void) = (void *)80;
static void *(*bpf_ringbuf_reserve)(void *ringbuf, __u64 size, __u64 flags) = (void *)131;
static void (*bpf_ringbuf_submit)(void *data, __u64 flags) = (void *)132;

enum buzz_event_kind {
    BUZZ_EVT_EXEC_IN_DATA = 1,
    BUZZ_EVT_CROSS_PTRACE = 2,
    BUZZ_EVT_RENAME_BURST = 3,
};

struct buzz_watch_event {
    __u64 cgroup_id;
    __u32 pid;
    __u32 kind;
    char comm[16];
};

struct {
    __uint(type, BPF_MAP_TYPE_RINGBUF);
    __uint(max_entries, 1 << 16);
} buzz_events SEC(".maps");

struct {
    __uint(type, BPF_MAP_TYPE_HASH);
    __uint(max_entries, 1024);
    __type(key, __u64);
    __type(value, __u32);
} watched_cgroups SEC(".maps");

struct {
    __uint(type, BPF_MAP_TYPE_ARRAY);
    __uint(max_entries, 4);
    __type(key, __u32);
    __type(value, __u64);
} buzz_stats SEC(".maps");

static __always_inline int emit_watched_event(__u32 kind) {
    __u64 cgroup_id = bpf_get_current_cgroup_id();
    __u32 *watched = bpf_map_lookup_elem(&watched_cgroups, &cgroup_id);
    if (!watched || *watched == 0) {
        return 0;
    }

    __u32 stat_key = kind & 3;
    __u64 *cnt = bpf_map_lookup_elem(&buzz_stats, &stat_key);
    if (cnt) {
        __sync_fetch_and_add(cnt, 1);
    }

    struct buzz_watch_event *evt = bpf_ringbuf_reserve(&buzz_events, sizeof(*evt), 0);
    if (!evt) {
        return 0;
    }
    evt->cgroup_id = cgroup_id;
    evt->pid = (__u32)(bpf_get_current_pid_tgid() >> 32);
    evt->kind = kind;
    bpf_get_current_comm(evt->comm, sizeof(evt->comm));
    bpf_ringbuf_submit(evt, 0);
    return 0;
}

// Ring buffer / tracepoint hooks are bound by the PKG-domain monitor daemon
// under CAP_BPF + lockdown=integrity.
SEC("tracepoint/sched/sched_process_exec")
int buzz_watch_exec(void *ctx) {
    (void)ctx;
    // Monitor daemon inspects cgroup2 domain path + binary path against allowlist;
    // executables launched from data-only paths trigger <2s domain freeze.
    return emit_watched_event(BUZZ_EVT_EXEC_IN_DATA);
}

SEC("tracepoint/syscalls/sys_enter_ptrace")
int buzz_watch_ptrace(void *ctx) {
    (void)ctx;
    // Cross-domain ptrace attempts emit BUZZ_EVT_CROSS_PTRACE for immediate <2s freeze.
    return emit_watched_event(BUZZ_EVT_CROSS_PTRACE);
}

SEC("tracepoint/syscalls/sys_enter_renameat2")
int buzz_watch_rename(void *ctx) {
    (void)ctx;
    // Rapid rename bursts inside data paths emit BUZZ_EVT_RENAME_BURST.
    return emit_watched_event(BUZZ_EVT_RENAME_BURST);
}

char LICENSE[] SEC("license") = "GPL";
