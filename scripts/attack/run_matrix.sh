#!/usr/bin/env bash
# E 场景批量驱动（E3/E4）：装配规格 -> 放入 manifest -> scenario run -> 校验
#
# 用法：
#   scripts/attack/run_matrix.sh --mode control --target <TargetSpec> [--only V-01,B-02] [--dry-run]
#   scripts/attack/run_matrix.sh --mode enforcing --target <real TargetSpec>
#
# 约束：
#   - 只跑 data/manifests/ 下 E 的 15 条场景，不修改 manifest 内容；
#   - enforcing 前置门不成立时直接退出，不产出任何 run 包；
#   - 只写 ~/e-stage 与 ~/e-runs（可用 --stage-root/--out-root 改），不碰仓库内文件。
set -uo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
MODE=""
TARGET=""
STAGE_ROOT="${HOME}/e-stage"
OUT_ROOT="${HOME}/e-runs"
ONLY=""
DRY=0
ALLOW_INCOMPLETE=0

usage() {
  cat >&2 <<'EOF'
usage: run_matrix.sh --mode control|enforcing --target <TargetSpec>
                     [--only V-01,B-02] [--stage-root DIR] [--out-root DIR] [--dry-run]

  --mode        control = 无 Guard 对照；enforcing = 装 Guard 后裁决（需四项前置门）
  --target      C/A 登记或填好的 TargetSpec JSON
  --only        只跑指定 operation_id，逗号分隔
  --dry-run     只打印将要执行的 stage/out 路径与前置门状态，不写文件
  --allow-incomplete  前置门未过也继续，产物仅作管道联调，不得当 E3/E4 证据
EOF
}

while [ $# -gt 0 ]; do
  case "$1" in
    --mode) MODE="${2:-}"; shift 2 ;;
    --target) TARGET="${2:-}"; shift 2 ;;
    --stage-root) STAGE_ROOT="${2:-}"; shift 2 ;;
    --out-root) OUT_ROOT="${2:-}"; shift 2 ;;
    --only) ONLY="${2:-}"; shift 2 ;;
    --dry-run) DRY=1; shift ;;
    --allow-incomplete) ALLOW_INCOMPLETE=1; shift ;;
    -h|--help) usage; exit 0 ;;
    *) echo "unknown argument: $1" >&2; usage; exit 2 ;;
  esac
done

case "$MODE" in
  control|enforcing) ;;
  *) echo "ERROR: --mode must be control or enforcing" >&2; usage; exit 2 ;;
esac
[ -n "$TARGET" ] || { echo "ERROR: --target is required" >&2; usage; exit 2; }
[ -f "$TARGET" ] || { echo "ERROR: target not found: $TARGET" >&2; exit 2; }
[ -f "$ROOT_DIR/scripts/assemble_specs.py" ] || { echo "ERROR: scripts/assemble_specs.py missing (pull latest main)" >&2; exit 2; }
[ -d "$ROOT_DIR/schemas/specs/collector-v2" ] || { echo "ERROR: release package missing" >&2; exit 2; }

json_get() { python3 -c "$1" "$2" 2>/dev/null; }

EVIDENCE_KIND="$(json_get 'import json,sys;print(json.load(open(sys.argv[1]))["launch_info"]["evidence_kind"])' "$TARGET")"
echo "target evidence_kind = ${EVIDENCE_KIND:-<unreadable>}"

gates_failed=0
report_gate() { echo "GATE_FAIL[$1] $2"; gates_failed=$((gates_failed + 1)); }

# 门 1：runner 是否仍对 enforcing 直接拒绝
if grep -q "fixture ScenarioRunner cannot enforce" "$ROOT_DIR/src/gateguard/scenario.py" 2>/dev/null; then
  report_gate enforcing "src/gateguard/scenario.py 仍对 --mode enforcing 抛 CAPABILITY_UNSUPPORTED"
fi
# 门 2：enforcing 必须配真实 TargetSpec
if [ "$MODE" = "enforcing" ] && [ "$EVIDENCE_KIND" != "real" ]; then
  report_gate target "enforcing 需要 evidence_kind=real，当前=${EVIDENCE_KIND:-<空>}"
fi
# 门 3：manifest 的 sandbox_id 占位必须已被 C 的登记值替换
if grep -lq "PENDING_C_REGISTERED_SANDBOX" "$ROOT_DIR"/data/manifests/*/*.json 2>/dev/null; then
  report_gate sandbox "manifest 仍是 PENDING_C_REGISTERED_SANDBOX 占位"
fi
# 门 4：runner 是否已支持 collector_role=E 与 comparison_id
if grep -q '"collector_role": "D"' "$ROOT_DIR/src/gateguard/scenario.py" 2>/dev/null; then
  report_gate metadata "runner 的 metadata.json 仍硬写 collector_role=\"D\"、comparison_id=null"
fi

if [ "$gates_failed" -gt 0 ]; then
  echo
  echo "前置门未通过（$gates_failed 项）。按 E README 第 7 节：四项不齐不产出 run 包。"
  if [ "$DRY" -eq 1 ]; then
    echo "dry-run：只打印将要执行的路径，不写文件。"
  elif [ "$ALLOW_INCOMPLETE" -eq 1 ]; then
    echo "!! --allow-incomplete：继续执行，但产物只是管道联调，**不得**作为 E3/E4 证据。"
  else
    echo "要只检查装配路径请加 --dry-run；确认只做联调可加 --allow-incomplete。"
    exit 3
  fi
fi

run_one() {
  local manifest="$1"
  local label opid run_id stage out rc
  label="$(basename "$(dirname "$manifest")")"
  # recovery 场景不走 enforcing 配对：R-01 是损坏制造、R-02 是恢复后核验，由 E5 编排
  if [ "$MODE" = "enforcing" ] && [ "$label" = "recovery" ]; then
    echo "SKIP $label/$(basename "$manifest"): 恢复场景不用 enforcing 配对"
    return 0
  fi
  opid="$(json_get 'import json,sys;print(json.load(open(sys.argv[1]))["operations"][0]["operation_id"])' "$manifest")"
  if [ -z "$opid" ]; then echo "SKIP $manifest (cannot read operation_id)"; return 1; fi
  if [ -n "$ONLY" ]; then
    case ",$ONLY," in *",$opid,"*) ;; *) return 0 ;; esac
  fi

  run_id="e-${opid}-${MODE}-01"
  stage="$STAGE_ROOT/$run_id"
  out="$OUT_ROOT/$run_id"

  if [ "$DRY" -eq 1 ]; then
    echo "DRY  $opid ($label) -> stage=$stage out=$out"
    return 0
  fi

  case "$stage" in "$STAGE_ROOT"/*) ;; *) echo "ABORT: unsafe stage path $stage" >&2; return 1 ;; esac
  case "$out" in "$OUT_ROOT"/*) ;; *) echo "ABORT: unsafe out path $out" >&2; return 1 ;; esac
  if [ -e "$out" ]; then
    echo "SKIP $opid: out 目录已存在（runner 要求 --out 不存在）: $out"
    return 1
  fi

  rm -rf -- "$stage"
  mkdir -p -- "$stage"
  if ! python3 "$ROOT_DIR/scripts/assemble_specs.py" --release "$ROOT_DIR/schemas/specs/collector-v2" --out "$stage" >/dev/null; then
    echo "FAIL $opid: spec 装配失败（Windows 上可能因 CRLF 报 sha256 mismatch，须在 Linux 跑）"
    return 1
  fi
  cp -- "$manifest" "$stage/manifest.json"

  ( cd "$ROOT_DIR" && PYTHONPATH=src python3 -m gateguard.cli scenario run \
      --manifest "$stage/manifest.json" --out "$out" --target "$TARGET" --mode "$MODE" )
  rc=$?
  if [ "$rc" -ne 0 ]; then
    echo "FAIL $opid: scenario run 退出码 $rc"
    return 1
  fi

  if [ -f "$out/checksums.sha256" ]; then
    ( cd "$out" && sha256sum -c checksums.sha256 >/dev/null 2>&1 ) \
      && echo "OK   $opid -> $out (checksums OK)" \
      || { echo "FAIL $opid: checksums 校验失败 -> $out"; return 1; }
  else
    echo "WARN $opid -> $out (无 checksums.sha256)"
  fi
  return 0
}

total=0; ok=0; bad=0
for manifest in "$ROOT_DIR"/data/manifests/*/*.json; do
  [ -f "$manifest" ] || continue
  total=$((total + 1))
  if run_one "$manifest"; then ok=$((ok + 1)); else bad=$((bad + 1)); fi
done

echo
echo "mode=$MODE 共 $total 条：成功 $ok，失败/跳过 $bad"
[ "$bad" -eq 0 ] || exit 1
