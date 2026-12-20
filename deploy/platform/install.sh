#!/bin/bash
# Fresh Ubuntu deployment only. Run on a trusted checkout after building frontend/dist.
set -euo pipefail
export PATH=/usr/sbin:/usr/bin:/sbin:/bin
umask 022
usage() {
  echo 'Usage: sudo bash deploy/platform/install.sh --install --ip PRIVATE_IPV4 [--port 5443] [--wheelhouse DIR] [--no-demo-accounts] [--start]'
  echo 'Default: public teaching logins on an isolated lab VM. Use --no-demo-accounts for private credentials.'
  echo 'Offline DIR must contain a pip wheel and Linux wheels for Flask, Flask-Sock, Gunicorn and dependencies.'
}
die() { echo "$*" >&2; exit 2; }
install_requested=no
start=no
demo_accounts=yes
ip=
port=5443
wheels=
while (($#)); do
  case "$1" in
    --install) install_requested=yes ;;
    --start) start=yes ;;
    --demo-accounts) demo_accounts=yes ;;
    --no-demo-accounts) demo_accounts=no ;;
    --ip) (($# >= 2)) || die 'Missing --ip value'; ip="$2"; shift ;;
    --port) (($# >= 2)) || die 'Missing --port value'; port="$2"; shift ;;
    --wheelhouse) (($# >= 2)) && [[ -d "$2" ]] || die 'Missing wheelhouse'; wheels="$(realpath "$2")"; shift ;;
    -h|--help) usage; exit 0 ;;
    *) usage; exit 2 ;;
  esac
  shift
done
[[ "$install_requested" == yes && -n "$ip" ]] || { usage; exit 2; }
if [[ "$demo_accounts" == yes ]]; then
  echo 'WARNING: This teaching installation uses public passwords. Use an isolated VM or pass --no-demo-accounts.' >&2
elif [[ "$start" == yes ]]; then
  die 'With --no-demo-accounts, omit --start and initialize the administrator before starting the service.'
fi
[[ "$port" =~ ^[1-9][0-9]{3,4}$ ]] && ((port >= 1024 && port <= 65535)) || die 'Port must be 1024..65535'
[[ "$EUID" == 0 && "$(uname -sm)" == "Linux x86_64" ]] || die 'Requires root on x86_64 Ubuntu'
src="$(cd "$(dirname "$0")/../.." && pwd -P)"
app=/opt/gateguard-platform
state=/var/lib/gateguard-web
units=/etc/systemd/system
web=gateguard-web
collector=gateguard-collector
py=/usr/bin/python3

# Fail before writing anything if this could touch existing users, state or units.
for path in "$app" "$state" /var/lib/gateguard-runner /run/gateguard-runner; do
  [[ ! -e "$path" && ! -L "$path" ]] || die "Already exists, keeping $path"
done
for account in "$web" "$collector"; do
  if getent passwd "$account" >/dev/null || getent group "$account" >/dev/null; then
    die "Refusing to reuse account or group $account"
  fi
done
for unit in gateguard-platform-{runner,web}.service; do
  [[ ! -e "$units/$unit" && ! -L "$units/$unit" && ! -d "$units/$unit.d" ]] || die "Keeping $unit"
  [[ "$(systemctl show --property=LoadState --value "$unit")" == not-found ]] || die "Unit conflict: $unit"
done
for tool in ip openssl make pkg-config cc clang bpftool btrfs mkfs.btrfs findmnt mount umount runuser useradd; do
  command -v "$tool" >/dev/null || die "Missing $tool (see deploy/setup-linux.sh for build dependencies)"
done
"$py" -I - "$ip" "$port" <<'PY'
from ipaddress import IPv4Address, IPv4Network
import socket, sys, venv
if sys.version_info < (3, 12):
    sys.exit("Requires /usr/bin/python3 >= 3.12")
address = IPv4Address(sys.argv[1])
if not any(address in IPv4Network(net) for net in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")):
    sys.exit("Only an assigned RFC 1918 IPv4 address is permitted")
with socket.socket() as sock:
    sock.bind((str(address), int(sys.argv[2])))
PY
ip -o -4 addr show | awk '{print $4}' | cut -d/ -f1 | grep -Fx "$ip" >/dev/null || die 'IP not assigned locally'
pkg-config --exists libbpf libelf zlib || die 'Missing libbpf, libelf or zlib development files'
bpftool version >/dev/null
[[ -r /sys/kernel/btf/vmlinux && -f /sys/fs/cgroup/cgroup.controllers ]] || die 'BTF and cgroup v2 required'
grep -Eq '(^|,)bpf(,|$)' /sys/kernel/security/lsm || die 'BPF LSM is not active'
[[ "$(findmnt -n -o FSTYPE -T /sys/fs/bpf)" == bpf && -w /sys/fs/bpf ]] || die 'Writable bpffs required'
"$py" -I -c 'import ctypes; ctypes.CDLL("libbpf.so.1").bpf_obj_pin' || die 'libbpf.so.1 required'
grep -q ' bpf_path_d_path$' /proc/kallsyms || die 'Missing bpf_path_d_path (Linux 6.12+ required)'
if [[ -z "$wheels" ]]; then
  "$py" -I -m ensurepip --version >/dev/null || die 'Provide --wheelhouse DIR including pip or install python3-venv'
fi

# Only reviewed source files and Vite outputs are deployed. Never copy a whole checkout.
# Stage everything before publishing to /opt. All compile steps use these new files.
stage="$(mktemp -d /opt/.gateguard-platform.XXXXXXXX)"
trap 'if [[ -d "$stage" ]]; then echo "Incomplete staging directory kept at $stage" >&2; fi' EXIT
"$py" -I - "$src" "$stage" "$wheels" <<'PY'
from pathlib import Path
import re, shutil, sys

src, stage = map(Path, sys.argv[1:3])
def copy(source, target):
    if not source.is_file() or source.resolve(strict=True) != source:
        sys.exit(f"Expected regular input with no symlinks: {source}")
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(source, target)
    target.chmod(0o644)

modules = {
    "": "__init__ __main__ cli demo gateway linuxlab live workflow",
    "contracts": "__init__ access dataset install io models recovery schema",
    "data": "__init__ common export normalize",
    "guard": "__init__ decision guard runtime",
    "policy": "__init__ engine",
    "platform": "__init__ __main__ accounts app experiments evaluation runner resident fault_demo",
    "collector": "__init__ collector",
    "cgroup": "__init__ freeze",
    "preflight": "__init__ probe",
}
pkg = Path("src/gateguard")
files = [pkg / folder / (name + ".py") for folder, names in modules.items() for name in names.split()]
# Guard.capabilities() requires the original evidence hashes for supported operations.
files += [Path("evidence") / name for name in (
    "env-probe.txt", "guard-e2e.txt", "demo3-hash-key.txt", "boundary-check.txt",
    "b-install-1-e2e.txt", "demo1-lsm-deny.txt", "atomic-install.txt",
)]
files += [pkg / name for name in (
    "bpf/Makefile", "bpf/guard.bpf.c", "bpf/guard_audit.h", "bpf/guard_daemon.c",
    "bpf/guard_loader_bundle.c", "collector/Makefile", "collector/collector.bpf.c", "collector/collector_loader.c",
)]
files += [Path("schemas/specs/collector-v2") / name for name in (
    "checksums.sha256", "basis/collector-duty.md", "e_scenario_basis.json", "release.json", "spec_refs.json",
    "specs/business_spec.json", "specs/evaluation_inventory.json", "specs/learning_constraints.json",
    "specs/resource_catalog.json", "specs/subject_catalog.json",
)]
files += [Path("deploy/platform") / f"{name}.service.in" for name in ("runner", "web")]
files += [pkg / "power.py", pkg / "platform/power_policy.py",
          Path("deploy/platform/power_acceptance.py"), Path("data/inputs/pwr-n2-holdout-001/readings.jsonl")]
files += [pkg / "platform/standards.py", pkg / "platform/power_catalog.json",
          pkg / "platform/energy_data.py", Path("deploy/platform/task_lab.py"), Path("deploy/platform/verify_scale.py"),
          Path("deploy/platform/verify_tasks.py"), Path("deploy/platform/verify_multi.py"), Path("deploy/platform/verify_manual.py")]
files += [Path("deploy/platform") / name for name in (
    "benchmark_linux.py", "verify_continuity.py", "verify_hot.py", "verify_resilience.py",
)]
files += [pkg / "platform/advisor.py", pkg / "platform/review_skill/SKILL.md", pkg / "platform/review_skill/generation.md"]
files += [Path("data/public/uci235-20061217.jsonl"), Path("data/public/README.md")]
dist = Path("frontend/dist")
files += [dist / "mark.svg", dist / "index.html"]
html = (src / dist / "index.html").read_text(encoding="utf-8")
assets = re.findall(r'(?:src|href)="/assets/([^"]+)"', html)
if not any(name.endswith(".js") for name in assets):
    sys.exit("Build frontend/dist before installing")
# Lazy-loaded Vue routes are not linked directly from index.html.
assets = sorted(set(assets) | {p.name for p in (src/dist/"assets").iterdir()})
if not any(n.startswith("Drill-") and n.endswith(".js") for n in assets):
    sys.exit("Rebuild frontend/dist with the fault demo route")
for name in assets:
    if not re.fullmatch(r"[A-Za-z0-9_-]+-[A-Za-z0-9_-]{8}\.(js|css)", name):
        sys.exit("Unexpected frontend asset")
    files.append(dist / "assets" / name)
for path in files:
    copy(src / path, stage / path)
# Operator-supplied energy windows are never bundled in public releases.
import hashlib
for name, digest in (
    ("ett.jsonl", "d6f412bd92f408b1180cc668f9804ee6cbdfa08125ad83f1195790111a24efda"),
    ("kelmarsh.jsonl", "c9856d2340405edfb02d0f8b176ce7f7255d8e07ca129fc0e2f96020b771f5a2"),
):
    for source in (src/"data/energy"/name, src/"artifacts/energy"/name):
        if not source.exists():
            continue
        target = stage/"data/energy"/name
        copy(source, target)
        if hashlib.sha256(target.read_bytes()).hexdigest() != digest:
            sys.exit(f"Unexpected energy sample digest: {name}")
        break
if sys.argv[3]:
    wheelhouse = Path(sys.argv[3])
    allowed = {"pip", "gunicorn", "packaging", "flask", "flask_sock", "simple_websocket", "wsproto",
               "click", "itsdangerous", "markupsafe", "jinja2", "werkzeug", "blinker", "h11"}
    for path in wheelhouse.glob("*.whl"):
        if path.name.partition("-")[0].lower() in allowed and re.fullmatch(r"[a-zA-Z0-9_.+-]+\.whl", path.name):
            copy(path, stage / "wheels" / path.name)
    if len(list((stage / "wheels").glob("pip-*-py3-none-any.whl"))) != 1:
        sys.exit("Offline install requires exactly one pip wheel")
PY
(cd "$stage/schemas/specs/collector-v2" && sha256sum --strict --check checksums.sha256)
for component in bpf collector; do
  env -i PATH="$PATH" make -C "$stage/src/gateguard/$component" -j2
done
PYTHONPATH="$stage/src" "$py" -BPs -c 'import gateguard.workflow, gateguard.platform.runner'
chmod 0755 "$stage"
mv -Tn "$stage" "$app"
[[ ! -d "$stage" ]] || die 'Deployment target appeared during staging'
cd "$app"
for account in "$web" "$collector"; do
  useradd --system --user-group --home-dir /nonexistent --no-create-home --shell /usr/sbin/nologin "$account"
done
install -d -m 0700 -o "$web" -g "$web" "$state" "$app/venv"
# Run all dependency resolution and third-party Python exclusively as the web account.
as_web() { runuser -u "$web" -- env -i PATH="$PATH" HOME=/nonexistent PYTHONSAFEPATH=1 "$@"; }
as_web "$py" -m venv --without-pip "$app/venv"
vpy="$app/venv/bin/python"
pip_args=(--no-cache-dir --disable-pip-version-check --only-binary=:all:)
if [[ -n "$wheels" ]]; then
  pip_wheel=("$app"/wheels/pip-*-py3-none-any.whl)
  pip_path="${pip_wheel[0]}"
  pip_args+=(--no-index --find-links "$app/wheels")
else
  as_web "$vpy" -m ensurepip
  pip_path=
fi
as_web PYTHONPATH="$pip_path" "$vpy" -m pip --isolated install "${pip_args[@]}" \
  'Flask>=3.1,<4' 'Flask-Sock>=0.7,<1' 'gunicorn>=23'
as_web PYTHONPATH="$pip_path" "$vpy" -m pip --isolated check
chown -hR root:root "$app/venv"
find "$app/venv" -type d -exec chmod 0755 {} +
find "$app/venv" -type f -exec chmod go-w,a+rX {} +
as_web PYTHONPATH="$app/src" "$vpy" -B -c 'import gunicorn, flask_sock; from gateguard.platform.app import from_environment'

install -d -o root -g "$web" -m 0750 tls
(umask 077; openssl req -x509 -nodes -newkey rsa:3072 -days 365 -sha256 \
  -subj "/CN=$ip" -addext "subjectAltName=IP:$ip" -addext 'extendedKeyUsage=serverAuth' \
  -keyout tls/web.key -out tls/web.crt)
chgrp "$web" tls/web.key tls/web.crt
chmod 0640 tls/web.key tls/web.crt
openssl x509 -in tls/web.crt -noout -fingerprint -sha256
for component in runner web; do
  unit="gateguard-platform-$component.service"
  sed -e "s|@REPO@|$app|g" -e "s|@IP@|$ip|g" -e "s|@PORT@|$port|g" \
    "deploy/platform/$component.service.in" > "$unit"
  (set -o noclobber; cat "$unit" > "$units/$unit")
done
systemctl daemon-reload
if [[ "$demo_accounts" == yes ]]; then
  as_web PYTHONPATH="$app/src" "$vpy" -B -m gateguard.platform init-classroom --state "$state"
  echo 'Teaching logins: rooter / rooter (operator), superrooter / superrooter (administrator).'
else
  echo "Initialize the first administrator interactively (replace NAME):"
  echo "sudo -u $web env PYTHONPATH=$app/src PYTHONSAFEPATH=1 $vpy -m gateguard.platform init-admin --state $state --username NAME"
fi
if [[ "$start" == yes ]]; then
  systemctl start gateguard-platform-web.service
else
  echo 'To start both services: sudo systemctl start gateguard-platform-web.service'
fi
echo "Console address: https://$ip:$port/ (verify the printed certificate fingerprint)"
