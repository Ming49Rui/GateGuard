# 联合运行归档（A + B 编译器 + C 登记 + Collector）

由 `scripts/run_joint.py` 一次完整运行产生，统一入口下完成 P0–P9。
重新生成：`sudo PYTHONPATH=src python3 scripts/run_joint.py`

文件：
- targetspec.json   — C 的 register_target.py 产出的真实 TargetSpec
- capabilities.json — A 的真实探测能力（含 evidence 引用）
- bindings.json     — 真实挂载/资源根/文件对象的绑定
- profile.json      — 已批准的 Profile
- bundle.json       — B 的 Policy.compile 产出的 B-install-1 PolicyBundle
- report.json       — 完整运行报告（含每用例裁决与 Collector 意图证据）
- collector-event-count.txt — 本次采集事件数

注意：cgroup id、inode、boot_id 均为本次运行的实时值，重跑会变。
