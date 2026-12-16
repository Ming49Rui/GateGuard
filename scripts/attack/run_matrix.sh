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
SANDBOX_ID=""
BASELINE="${HOME}/gg-sandbox/baseline.json"
COLLECT=0
RM_OUT=0

usage() {
  cat >&2 <<'EOF'
usage: run_matrix.sh --mode control|enforcing --target <TargetSpec>
                     [--sandbox-id ID | --baseline FILE]
                     [--only V-01,B-02] [--stage-root DIR] [--out-root DIR]
                     [--dry-run] [--allow-incomplete]

  --mode        control = 无 Guard 对照；enforcing = 装 Guard 后裁决（需前置门全过）
  --target      C/A 用 register_target.py 登记出的 TargetSpec JSON
  --sandbox-id  setup_sandbox.sh 生成的 sandbox_id；只在 stage 副本里替换，不改源 manifest
  --baseline    从 C 的 baseline.json 读 sandbox_id（默认 ~/gg-sandbox/baseline.json）
  --only        只跑指定 operation_id，逗号分隔
  --collect     跑完把 run 包收进 data/raw/<label>/<run_id>（已被 .gitignore 排除）并调 F 质检
  --rm-out      跑前清理已存在的 ~/e-runs/<run_id>（runner 要求 --out 不存在）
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
    --sandbox-id) SANDBOX_ID="${2:-}"; shift 2 ;;
    --baseline) BASELINE="${2:-}"; shift 2 ;;
    --collect) COLLECT=1; shift ;;
    --rm-out) RM_OUT=1; shift ;;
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

# sandbox_id：优先命令行，其次 baseline.json（C 的 setup_sandbox.sh 生成）
if [ -z "$SANDBOX_ID" ] && [ -f "$BASELINE" ]; then
  SANDBOX_ID="$(json_get 'import json,sys;print(json.load(open(sys.argv[1])).get("sandbox_id",""))' "$BASELINE")"
  [ -n "$SANDBOX_ID" ] && echo "sandbox_id 取自 $BASELINE"
fi
echo "sandbox_id = ${SANDBOX_ID:-<未提供>}"

gates_failed=0
report_gate() { echo "GATE_FAIL[$1] $2"; gates_failed=$((gates_failed + 1)); }

# 门 1：runner 是否仍拒绝 enforcing（C 现在返回 PRECONDITION_FAILED，等 B 的 PolicyBundle）
#       只在 enforcing 模式下才算门；control/fixture 不涉及裁决
if [ "$MODE" = "enforcing" ] && grep -qE "enforcing requires a B PolicyBundle|fixture ScenarioRunner cannot enforce" "$ROOT_DIR/src/gateguard/scenario.py" 2>/dev/null; then
  report_gate enforcing "runner 仍拒绝 --mode enforcing（等 B 的 Policy.compile 产出 PolicyBundle）"
fi
# 门 2：enforcing 必须配真实 TargetSpec
if [ "$MODE" = "enforcing" ] && [ "$EVIDENCE_KIND" != "real" ]; then
  report_gate target "enforcing 需要 evidence_kind=real，当前=${EVIDENCE_KIND:-<空>}"
fi
# 门 3：sandbox_id 必须有实际值（源 manifest 保留占位，运行期在 stage 副本里替换）
if [ -z "$SANDBOX_ID" ]; then
  report_gate sandbox "未提供 sandbox_id：用 --sandbox-id 或 --baseline 指向 C 的 baseline.json"
elif ! printf '%s' "$SANDBOX_ID" | grep -qE '^c-sandbox-[0-9a-f]+$'; then
  report_gate sandbox "sandbox_id 格式不符 setup_sandbox.sh 的 c-sandbox-<hex>：$SANDBOX_ID"
fi
# 门 4：CLI 是否支持 --collector-role / --comparison-id
if ! grep -q '"--collector-role"' "$ROOT_DIR/src/gateguard/cli.py" 2>/dev/null; then
  report_gate metadata "CLI 缺少 --collector-role / --comparison-id（产物会被记成 D、且无法配对）"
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
    case ",$ONLY," in *",$opid,"*) ;; *) return 2 ;; esac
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
    if [ "$RM_OUT" -eq 1 ]; then
      rm -rf -- "$out"
      echo "     (已按 --rm-out 清理旧输出目录)"
    else
      echo "SKIP $opid: out 目录已存在（runner 要求 --out 不存在）: $out"
      echo "     处理：加 --rm-out 自动清理，或手动 rm -rf \"$out\""
      return 1
    fi
  fi

  # 注意：assemble_specs.py 在 --out 已存在时会拒绝（除非 --force），
  # 所以这里只清空 stage、不预先创建目录，让装配脚本自己建。
  mkdir -p -- "$STAGE_ROOT"
  rm -rf -- "$stage"
  local asm_log
  asm_log="$STAGE_ROOT/.assemble-$opid.log"
  if ! python3 "$ROOT_DIR/scripts/assemble_specs.py" --release "$ROOT_DIR/schemas/specs/collector-v2" --out "$stage" >"$asm_log" 2>&1; then
    echo "FAIL $opid: spec 装配失败，真实报错如下（完整日志 $asm_log）："
    sed -n '1,6p' "$asm_log" | sed 's/^/     /'
    return 1
  fi
  rm -f -- "$asm_log"
  # 源 manifest 保留占位，只在 stage 副本里写入本次真实 sandbox_id
  python3 - "$manifest" "$stage/manifest.json" "$SANDBOX_ID" <<'PY'
import json, sys
src, dst, sid = sys.argv[1:4]
doc = json.load(open(src, encoding="utf-8"))
doc["sandbox_id"] = sid
with open(dst, "w", encoding="utf-8", newline="\n") as fh:
    json.dump(doc, fh, ensure_ascii=False, indent=2)
    fh.write("\n")
PY
  if grep -q "PENDING_C_REGISTERED_SANDBOX" "$stage/manifest.json"; then
    echo "ABORT $opid: stage manifest 仍含 sandbox 占位"
    return 1
  fi

  ( cd "$ROOT_DIR" && PYTHONPATH=src python3 -m gateguard.cli scenario run \
      --manifest "$stage/manifest.json" --out "$out" --target "$TARGET" --mode "$MODE" \
      --collector-role E --comparison-id "cmp-${opid}" )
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

  if [ "$COLLECT" -eq 1 ]; then
    local dest="$ROOT_DIR/data/raw/$label/$run_id"
    mkdir -p -- "$ROOT_DIR/data/raw/$label"
    rm -rf -- "$dest"
    cp -a -- "$out" "$dest"
    echo "  collected -> data/raw/$label/$run_id"
    if [ -f "$ROOT_DIR/scripts/data/validate.py" ]; then
      if python3 "$ROOT_DIR/scripts/data/validate.py" --run "$dest" >/dev/null 2>&1; then
        echo "  F 质检: 退出码 0（fixture 包仍会带 EVIDENCE_NOT_REAL 警告，属预期）"
      else
        echo "  F 质检: 非 0，请单独跑 python scripts/data/validate.py --run $dest 看明细"
      fi
    fi
  fi
  return 0
}

total=0; ok=0; bad=0; skipped=0
for manifest in "$ROOT_DIR"/data/manifests/{boundary,recovery,violation}/*.json; do
  [ -f "$manifest" ] || continue
  run_one "$manifest"
  case $? in
    0) total=$((total + 1)); ok=$((ok + 1)) ;;
    2) skipped=$((skipped + 1)) ;;
    *) total=$((total + 1)); bad=$((bad + 1)) ;;
  esac
done

echo
echo "mode=$MODE 共 $total 条：成功 $ok，失败 $bad（另有 $skipped 条未选中）"
[ "$bad" -eq 0 ] || exit 1
