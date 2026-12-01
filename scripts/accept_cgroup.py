#!/usr/bin/env python3
"""A 板块 cgroup 原语真实验收（Linux root）。

真的冻结一个跑满 CPU 的进程，用它的 CPU 时间不增长来证明 frozen 生效；
thaw 后 CPU 时间恢复增长；terminate 后进程消失且 populated=0。

用法：sudo PYTHONPATH=src python3 scripts/accept_cgroup.py
"""
import os
import shutil
import subprocess
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))

from gateguard.cgroup import Cgroup, CgroupError

PASS = 0
FAIL = 0
CGNAME = "gg_cgaccept"
CGPATH = f"/sys/fs/cgroup/{CGNAME}"


def check(name, cond, extra=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  PASS {name}")
    else:
        FAIL += 1
        print(f"  FAIL {name} {extra}")


def cpu_ticks(pid):
    """读 /proc/<pid>/stat 的 utime+stime（jiffies）。"""
    try:
        with open(f"/proc/{pid}/stat") as f:
            parts = f.read().rsplit(") ", 1)[1].split()
        # 去掉 comm 后，utime 是第 14 字段、stime 第 15（从 1 计）
        return int(parts[11]) + int(parts[12])
    except (OSError, IndexError):
        return -1


def alive(pid):
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False


def events(path):
    return (open(os.path.join(path, "cgroup.events")).read().strip()
            .replace("\n", " "))


def main():
    if shutil.which("systemctl") is None and not os.path.isdir("/sys/fs/cgroup"):
        print("需要 cgroup v2"); return 1

    shutil.rmtree(CGPATH, ignore_errors=True)
    os.makedirs(CGPATH, exist_ok=True)
    cg = Cgroup(CGNAME)

    print(f"cgroup: {CGPATH}")
    print(f"初始 events: {events(CGPATH)}")

    # 启动一个持续消耗 CPU 的子进程，并把它放进目标 cgroup。
    # 用独立脚本文件，避免内嵌字符串的转义问题。
    import tempfile
    busy_src = f"""
import os
open("{CGPATH}/cgroup.procs", "w").write(str(os.getpid()))
print("placed", flush=True)
x = 0
while True:
    x += 1
"""
    fd, busy_path = tempfile.mkstemp(suffix=".py")
    os.write(fd, busy_src.encode())
    os.close(fd)

    proc = subprocess.Popen([sys.executable, busy_path],
                            stdout=subprocess.PIPE, text=True)
    line = proc.stdout.readline().strip()
    pid = proc.pid
    check("子进程已进入目标 cgroup", line == "placed", repr(line))

    time.sleep(0.6)
    check("cgroup 已 populated", "populated 1" in events(CGPATH), events(CGPATH))

    # ---------- 1. freeze 真实生效 ----------
    print("=== 1. freeze ===")
    t1 = cpu_ticks(pid)
    ok = cg.freeze(timeout_s=5)
    check("freeze() 返回 True", ok)
    check("cgroup.events frozen=1", "frozen 1" in events(CGPATH), events(CGPATH))

    time.sleep(0.8)
    t2 = cpu_ticks(pid)
    check("冻结期间 CPU 时间不增长（真被冻住）", t2 == t1, f"t1={t1} t2={t2}")
    check("进程仍存在（冻结≠杀死）", alive(pid))

    # ---------- 2. thaw 恢复 ----------
    print("=== 2. thaw ===")
    ok = cg.thaw(timeout_s=5)
    check("thaw() 返回 True", ok)
    check("cgroup.events frozen=0", "frozen 0" in events(CGPATH), events(CGPATH))

    time.sleep(0.8)
    t3 = cpu_ticks(pid)
    check("解冻后 CPU 时间恢复增长", t3 > t2, f"t2={t2} t3={t3}")

    # ---------- 3. terminate 真实终止 ----------
    print("=== 3. terminate ===")
    ok = cg.terminate(timeout_s=10)
    check("terminate() 返回 True", ok)
    check("cgroup.events populated=0", "populated 0" in events(CGPATH), events(CGPATH))
    proc.wait(timeout=5)
    check("进程已被终止", not alive(pid))
    check("进程退出码为被信号杀死", proc.returncode < 0, f"rc={proc.returncode}")

    # ---------- 4. 安全约束 ----------
    print("=== 4. 安全约束 ===")
    try:
        Cgroup("").freeze()
        check("拒绝根 cgroup", False, "未拒绝")
    except CgroupError:
        check("拒绝根 cgroup", True)

    own = open("/proc/self/cgroup").read().strip().split("::", 1)[-1]
    try:
        Cgroup(own).freeze()
        check("拒绝自身 cgroup", False, "未拒绝")
    except CgroupError:
        check("拒绝自身 cgroup", True)

    try:
        Cgroup("nonexistent_group_xyz").freeze()
        check("拒绝不存在的 cgroup", False, "未拒绝")
    except CgroupError:
        check("拒绝不存在的 cgroup", True)

    # 精确比较：正在操作的 cgroup 自身可被 thaw（不触发自身组拦截），
    # 且「自身路径的后缀」不会被误判成自身。
    own_norm = "/".join(x for x in own.split("/") if x)
    suffix = own_norm.rsplit("/", 1)[-1] if own_norm else ""
    if suffix and suffix != own_norm:
        try:
            Cgroup(suffix).freeze()
            check("路径后缀不被误判为自身组", False, "被误判")
        except CgroupError as e:
            # 不存在 / 或不在目标 -> 只要不是「拒绝自身组」即可
            check("路径后缀不被误判为自身组", "自身" not in str(e), str(e))

    # ---------- 5. 空组 terminate 的边界 ----------
    print("=== 5. 空组 terminate ===")
    try:
        ok = Cgroup(CGNAME).terminate(timeout_s=3)
        check("空组 terminate 直接成功（populated 已为 0）", ok)
    except CgroupError as e:
        check("空组 terminate 直接成功（populated 已为 0）", False, str(e))

    try:
        os.unlink(busy_path)
    except OSError:
        pass
    shutil.rmtree(CGPATH, ignore_errors=True)
    print(f"\n结果：PASS={PASS} FAIL={FAIL}")
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    sys.exit(main())
