"""GateGuard 数据质检公共层（任务 F，契约 3.1）。

设计原则
--------
1. 只读输入包，绝不写入 data/raw/ 或其他角色目录。
2. 不重新定义 schema：结构与语义归 B（src/gateguard/contracts/）。这里只放
   08 契约 3.1 已冻结的枚举、字段清单、引用结构与读取/校验原语。
3. 三态：passed / failed / not_checked，无法判定一律 not_checked，不默认通过。
4. 纯标准库，Windows 离线可跑；不 resolve Linux 路径。

对应契约位置：08 §2（枚举）、§3（核心记录）、§9.1（引用与规格）、
§9.2（路径与动作）、§9.3（结果与运行元数据）、§9.4（NormalizedEvent）、
§9.5（dataset/splits/views/quality_report）。
"""

from __future__ import annotations

import hashlib
import json
import re
import sys
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Iterator

TOOL_VERSION = "0.2.0"
TRANSFORM_VERSION = "F-normalize-0.2.0"

# ---------------------------------------------------------------------------
# 08 §2 枚举（禁止另起同义名）
# ---------------------------------------------------------------------------

SCHEMA_VERSION = "3.1"

MODES = {"learning", "permissive", "enforcing"}
LABELS = {"normal", "violation", "boundary", "recovery"}
OPERATIONS = {
    "open",
    "read",
    "write",
    "create",
    "remove",
    "rename",
    "truncate",
    "mmap_write",
    "exec",
    "connect",
}
RESULTS = {"success", "failed", "unknown"}
VERDICTS = {"allow", "deny", "would_deny", "unsupported"}
EVIDENCE_KINDS = {"real", "fixture", "simulated_input"}
CAPABILITY_STATUS = {"supported", "unsupported", "unverified"}
POLICY_STATUS = {"candidate", "validated", "approved", "installed"}
CHECK_STATUS = {"passed", "failed", "not_checked"}
EXPECTED_PERMISSIONS = {"allow", "deny", "unspecified"}
NORMALIZATION_STATUS = {"usable", "unresolved", "conflict", "unsupported"}

#: 单路径动作（target_* 必须为 null）；rename 双路径
SINGLE_PATH_OPERATIONS = OPERATIONS - {"rename"}

# ---------------------------------------------------------------------------
# 08 §4 / §9.3 数据包布局
# ---------------------------------------------------------------------------

PAYLOAD_FILES: tuple[str, ...] = (
    "events.jsonl",
    "decisions.jsonl",
    "outcomes.jsonl",
    "manifest.json",
    "metadata.json",
    "initial_files.json",
    "final_files.json",
)
SPECS_DIR = "specs"
CHECKSUMS_FILE = "checksums.sha256"
#: 恢复场景额外载荷
DAMAGE_FILES = "damage_files.json"
RECOVERY_REPORT = "recovery_report.json"

# ---------------------------------------------------------------------------
# 08 §3 / §9.3 / §9.4 / §9.5 字段清单
# ---------------------------------------------------------------------------

EVENT_FIELDS: tuple[str, ...] = (
    "schema_version",
    "event_id",
    "run_id",
    "service_id",
    "instance_id",
    "operation_id",
    "ts",
    "monotonic_ns",
    "clock_id",
    "pid",
    "tgid",
    "starttime",
    "cgroup_id",
    "comm",
    "exe",
    "syscall",
    "path",
    "target_path",
    "flags",
    "operation",
    "result",
    "errno",
    "source",
    "resource_id",
    "target_resource_id",
    "policy_version",
    "evidence_kind",
)

EVENT_REQUIRED_NON_NULL: tuple[str, ...] = (
    "schema_version",
    "event_id",
    "run_id",
    "service_id",
    "instance_id",
    "ts",
    "monotonic_ns",
    "clock_id",
    "operation",
    "result",
    "source",
    "evidence_kind",
)

MANIFEST_FIELDS: tuple[str, ...] = (
    "schema_version",
    "scenario_id",
    "family_id",
    "service_id",
    "label",
    "seed",
    "sandbox_id",
    "spec_refs",
    "operations",
    "preconditions",
    "expected_outcomes",
    "recovery_trigger",
)

#: 08 §9.3 ScenarioManifest.operations 每项
MANIFEST_OPERATION_FIELDS: tuple[str, ...] = (
    "operation_id",
    "actor_service_id",
    "operation",
    "resource_id",
    "relative_path",
    "target_resource_id",
    "target_relative_path",
    "parameters",
    "expected_permission",
    "basis_ref",
)

#: 08 §9.3 Outcome 顶层
OUTCOME_FIELDS: tuple[str, ...] = (
    "schema_version",
    "run_id",
    "operation_id",
    "service_id",
    "instance_id",
    "ts",
    "result",
    "errno",
    "return_value",
    "evidence_refs",
)

#: 08 §9.3 metadata.json
METADATA_FIELDS: tuple[str, ...] = (
    "schema_version",
    "run_id",
    "scenario_id",
    "family_id",
    "comparison_id",
    "collector_role",
    "seed",
    "code_commit",
    "dirty",
    "source_archive_ref",
    "os_info",
    "kernel_version",
    "tool_versions",
    "target",
    "clock_id",
    "mode",
    "capabilities_ref",
    "bindings_ref",
    "spec_refs",
    "input_refs",
    "collection_summary",
    "notes",
)

#: 08 §9.3 Decision（沿用 08 §3）
DECISION_FIELDS: tuple[str, ...] = (
    "schema_version",
    "decision_id",
    "event_id",
    "operation_id",
    "run_id",
    "backend",
    "requested_action",
    "verdict",
    "enforced",
    "reason",
    "rule_id",
    "policy_version",
)

#: 08 §9.3 initial/final/damage 文件真值
FILE_TRUTH_FIELDS: tuple[str, ...] = ("schema_version", "run_id", "stage", "files", "unchecked_items")
FILE_ENTRY_FIELDS: tuple[str, ...] = (
    "resource_id",
    "relative_path",
    "exists",
    "type",
    "size_bytes",
    "content_sha256",
    "symlink_target",
    "metadata_checks",
    "business_sequence",
)

#: 08 §9.4 NormalizedEvent
NORMALIZED_EVENT_FIELDS: tuple[str, ...] = (
    "schema_version",
    "normalized_id",
    "run_id",
    "source_event_refs",
    "subject_id",
    "service_id",
    "instance_id",
    "resource_id",
    "relative_path",
    "target_resource_id",
    "target_relative_path",
    "operation",
    "result",
    "errno",
    "ts",
    "monotonic_ns",
    "clock_id",
    "evidence_kind",
    "syscall",
    "operation_id",
    "phase",
    "normalization_status",
    "issues",
    "source_spec_refs",
    "transform_version",
    "learning_eligible",
    "exclusion_reasons",
)

#: 08 §9.5 dataset.json / splits.json / 视图 / quality_report
DATASET_FIELDS: tuple[str, ...] = (
    "schema_version",
    "dataset_id",
    "version",
    "run_refs",
    "spec_refs",
    "input_refs",
    "quality_report_ref",
    "split_ref",
    "transform_version",
)
RUN_REF_FIELDS: tuple[str, ...] = (
    "run_id",
    "label",
    "service_id",
    "family_id",
    "comparison_id",
    "path",
    "sha256",
)
SPLITS_FIELDS: tuple[str, ...] = (
    "schema_version",
    "dataset_id",
    "seed",
    "train",
    "validation",
    "test",
    "development",
    "grouping",
    "frozen_at",
)
LEARNING_VIEW_FIELDS: tuple[str, ...] = (
    "schema_version",
    "view_kind",
    "dataset_id",
    "train_runs",
    "validation_runs",
    "normalized_refs",
    "subject_catalog_ref",
    "resource_catalog_ref",
    "constraints_ref",
    "split_ref",
)
EVALUATION_VIEW_FIELDS: tuple[str, ...] = (
    "schema_version",
    "view_kind",
    "dataset_id",
    "inventory_ref",
    "business_spec_ref",
    "test_runs",
    "development_runs",
    "split_ref",
)
QUALITY_REPORT_FIELDS: tuple[str, ...] = (
    "schema_version",
    "dataset_id",
    "checks",
    "run_admission",
    "coverage",
    "excluded_counts",
    "unchecked_items",
)

#: 08 §9.1 spec_refs 五个引用
SPEC_REF_KEYS: tuple[str, ...] = (
    "subject_catalog",
    "resource_catalog",
    "business_spec",
    "learning_constraints",
    "evaluation_inventory",
)
SPEC_REF_REQUIRED: tuple[str, ...] = (
    "subject_catalog",
    "resource_catalog",
    "business_spec",
    "learning_constraints",
)
#: 规格载荷顶层集合名
SPEC_COLLECTIONS = {
    "subject_catalog": "subjects",
    "resource_catalog": "resources",
    "business_spec": "authorizations",
    "learning_constraints": "boundaries",
    "evaluation_inventory": "cases",
}

BASIS_KINDS = {"public_reference", "team_simulation", "assumption"}
REVIEW_STATUS = {"pending", "approved", "rejected"}
RESOURCE_TYPES = {"file", "directory"}
MATCH_KINDS = {"exact", "directory"}

# ---------------------------------------------------------------------------
# 08 §2 其它
# ---------------------------------------------------------------------------

LOGICAL_ROOTS: tuple[str, ...] = ("config", "telemetry", "reports", "logs")

EXIT_OK = 0
EXIT_DATA_INVALID = 2
EXIT_PLATFORM_UNSUPPORTED = 3
EXIT_PRECONDITION_FAILED = 4
EXIT_RUNTIME_FAILED = 5

_TS_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,9})?Z$")
_HEX64_RE = re.compile(r"^[0-9a-f]{64}$")
_LIVE_MARKER = "/live/"


# ---------------------------------------------------------------------------
# 报告结构
# ---------------------------------------------------------------------------


@dataclass
class Finding:
    code: str
    severity: str  # error | warning | info
    locator: str
    message: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "code": self.code,
            "severity": self.severity,
            "locator": self.locator,
            "message": self.message,
        }


@dataclass
class Report:
    target: str
    kind: str  # run | dataset | gate
    findings: list[Finding] = field(default_factory=list)
    contract_gaps: list[dict[str, str]] = field(default_factory=list)
    unverified: list[dict[str, str]] = field(default_factory=list)
    checks: list[dict[str, str]] = field(default_factory=list)
    #: 外部校验器（B 的 Dataset.validate）的原始结论，独立于 F 的业务质检
    external: dict[str, Any] = field(default_factory=dict)

    def add(self, code: str, severity: str, locator: str, message: str) -> None:
        self.findings.append(Finding(code, severity, locator, message))

    def error(self, code: str, locator: str, message: str) -> None:
        self.add(code, "error", locator, message)

    def warn(self, code: str, locator: str, message: str) -> None:
        self.add(code, "warning", locator, message)

    def info(self, code: str, locator: str, message: str) -> None:
        self.add(code, "info", locator, message)

    def check(self, name: str, status: str, detail: str = "") -> None:
        assert status in CHECK_STATUS, status
        self.checks.append({"name": name, "status": status, "detail": detail})

    def gap(self, code: str, message: str, owner: str = "", needs: str = "") -> None:
        if any(g.get("code") == code for g in self.contract_gaps):
            return
        self.contract_gaps.append({"code": code, "message": message, "owner": owner, "needs": needs})

    def unverified_item(self, code: str, message: str, owner: str = "") -> None:
        if any(u.get("code") == code for u in self.unverified):
            return
        self.unverified.append({"code": code, "message": message, "owner": owner})

    @property
    def errors(self) -> list[Finding]:
        return [f for f in self.findings if f.severity == "error"]

    @property
    def warnings(self) -> list[Finding]:
        return [f for f in self.findings if f.severity == "warning"]

    @property
    def status(self) -> str:
        if self.errors:
            return "failed"
        if self.checks:
            return "passed"
        return "not_checked"

    def has_code(self, prefixes: str | tuple[str, ...]) -> bool:
        if isinstance(prefixes, str):
            prefixes = (prefixes,)
        return any(f.code.startswith(prefixes) for f in self.findings)

    def to_dict(self) -> dict[str, Any]:
        codes: dict[str, int] = {}
        for f in self.findings:
            codes[f.code] = codes.get(f.code, 0) + 1
        return {
            "report_version": TOOL_VERSION,
            "generated_at": utc_now(),
            "kind": self.kind,
            "target": self.target,
            "status": self.status,
            "counts": {
                "error": len(self.errors),
                "warning": len(self.warnings),
                "info": len(self.findings) - len(self.errors) - len(self.warnings),
                "not_checked": len(self.unverified),
                "contract_gap": len(self.contract_gaps),
            },
            "code_counts": dict(sorted(codes.items())),
            "checks": self.checks,
            "findings": [f.to_dict() for f in self.findings],
            "contract_gaps": self.contract_gaps,
            "unverified": self.unverified,
            "external": self.external,
        }


# ---------------------------------------------------------------------------
# 基础工具
# ---------------------------------------------------------------------------


def utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def enable_utf8_stdio() -> None:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")  # type: ignore[attr-defined]
        except (AttributeError, OSError):
            pass


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def is_hex64(value: Any) -> bool:
    return isinstance(value, str) and bool(_HEX64_RE.match(value))


def is_valid_ts(value: Any) -> bool:
    return isinstance(value, str) and bool(_TS_RE.match(value))


def is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


# ---------------------------------------------------------------------------
# 读取（容错，不抛出）
# ---------------------------------------------------------------------------


def read_json_file(path: Path, report: Report, locator: str) -> Any | None:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        report.error("FILE_MISSING", locator, f"缺少文件 {path.name}")
    except json.JSONDecodeError as exc:
        report.error("JSON_INVALID", locator, f"{path.name} 不是合法 JSON：{exc.msg} (line {exc.lineno})")
    except OSError as exc:
        report.error("FILE_UNREADABLE", locator, f"无法读取 {path.name}：{exc}")
    return None


def iter_jsonl(path: Path, report: Report, locator: str) -> Iterator[tuple[int, dict[str, Any]]]:
    try:
        with path.open("r", encoding="utf-8") as fh:
            for lineno, raw in enumerate(fh, 1):
                line = raw.strip()
                if not line:
                    continue
                try:
                    obj = json.loads(line)
                except json.JSONDecodeError as exc:
                    report.error("JSONL_INVALID", f"{locator}:{lineno}", f"第 {lineno} 行不是合法 JSON：{exc.msg}")
                    continue
                if not isinstance(obj, dict):
                    report.error("JSONL_NOT_OBJECT", f"{locator}:{lineno}", f"第 {lineno} 行不是对象")
                    continue
                yield lineno, obj
    except FileNotFoundError:
        report.error("FILE_MISSING", locator, f"缺少文件 {path.name}")
    except OSError as exc:
        report.error("FILE_UNREADABLE", locator, f"无法读取 {path.name}：{exc}")


def count_jsonl(path: Path) -> int:
    if not path.is_file():
        return 0
    try:
        with path.open("r", encoding="utf-8") as fh:
            return sum(1 for line in fh if line.strip())
    except OSError:
        return 0


# ---------------------------------------------------------------------------
# 08 §9.3 checksums：覆盖递归全部载荷与 specs，不含自身
# ---------------------------------------------------------------------------


def iter_package_files(root: Path) -> Iterator[str]:
    """相对 POSIX 路径，按字典序遍历包内全部文件（排除 checksums 自身）。"""
    for path in sorted(root.rglob("*")):
        if not path.is_file():
            continue
        rel = path.relative_to(root).as_posix()
        if rel == CHECKSUMS_FILE:
            continue
        yield rel


def parse_checksums_file(path: Path) -> tuple[dict[str, str], list[tuple[int, str]]]:
    entries: dict[str, str] = {}
    problems: list[tuple[int, str]] = []
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return entries, [(0, "无法读取 checksums 文件")]
    for lineno, raw in enumerate(text.splitlines(), 1):
        line = raw.rstrip("\r")
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        parts = line.split()
        if len(parts) != 2:
            problems.append((lineno, line))
            continue
        digest, name = parts[0].lower(), parts[1].lstrip("*")
        if not _HEX64_RE.match(digest):
            problems.append((lineno, line))
            continue
        entries[name] = digest
    return entries, problems


def verify_checksums(root: Path, required: Iterable[str] | None = None) -> list[Finding]:
    """校验 root/checksums.sha256。

    默认要求覆盖包内全部文件（08 §9.3：递归所有载荷与 specs，不含自身）。
    调用方显式传 required 时以传入为准。
    """
    findings: list[Finding] = []
    sums_path = root / CHECKSUMS_FILE
    if not sums_path.is_file():
        findings.append(Finding("CHECKSUM_FILE_MISSING", "error", CHECKSUMS_FILE, "缺少 checksums.sha256"))
        return findings

    entries, problems = parse_checksums_file(sums_path)
    for lineno, text in problems:
        findings.append(
            Finding("CHECKSUM_LINE_INVALID", "error", f"{CHECKSUMS_FILE}:{lineno}", f"无法解析校验和行：{text}")
        )
    if CHECKSUMS_FILE in entries:
        findings.append(
            Finding("CHECKSUM_SELF_LISTED", "warning", CHECKSUMS_FILE, "checksums.sha256 不应包含自身")
        )

    expected = set(required) if required is not None else set(iter_package_files(root))
    for name in sorted(expected - set(entries)):
        findings.append(Finding("CHECKSUM_NOT_COVERED", "error", name, f"载荷 {name} 未被校验和覆盖"))
    for name in sorted(set(entries) - expected):
        findings.append(Finding("CHECKSUM_UNLISTED_FILE", "warning", name, f"校验和列出了非载荷文件 {name}"))

    for name, digest in sorted(entries.items()):
        target = root / name
        if not target.is_file():
            findings.append(Finding("CHECKSUM_ENTRY_MISSING_FILE", "error", name, f"校验和列出的 {name} 不存在"))
            continue
        actual = sha256_file(target)
        if actual != digest:
            findings.append(
                Finding(
                    "CHECKSUM_MISMATCH",
                    "error",
                    name,
                    f"{name} 内容与校验和不一致（记录 {digest[:12]}…，实际 {actual[:12]}…）",
                )
            )
    return findings


def write_checksums(root: Path) -> None:
    lines = [f"{sha256_file(root / rel)}  {rel}" for rel in iter_package_files(root)]
    (root / CHECKSUMS_FILE).write_text("\n".join(lines) + "\n", encoding="utf-8")


# ---------------------------------------------------------------------------
# 08 §9.1 通用引用与规格载荷
# ---------------------------------------------------------------------------


def ref_problem(path_value: Any) -> str | None:
    """引用 path 必须是包内受控相对 POSIX 路径。"""
    if not isinstance(path_value, str) or not path_value:
        return "path 必须是非空字符串"
    if path_value.startswith("/") or re.match(r"^[A-Za-z]:", path_value):
        return "path 不能是绝对路径"
    if "\\" in path_value:
        return "path 必须是 POSIX 风格（不能含反斜杠）"
    if any(part == ".." for part in path_value.split("/")):
        return "path 不能含 ..（禁止跨目录逃逸）"
    return None


def validate_ref(
    ref: Any, root: Path, locator: str, report: Report, *, allow_null: bool = False
) -> dict[str, Any] | None:
    """校验 {id, version, path, sha256}；返回 ref 或 None。"""
    if ref is None:
        if not allow_null:
            report.error("SPEC_REF_MISSING", locator, "该引用不可为 null")
        return None
    if not isinstance(ref, dict):
        report.error("SPEC_REF_INVALID", locator, f"引用必须是对象，实际 {type(ref).__name__}")
        return None
    for key in ("id", "version", "path", "sha256"):
        if key not in ref:
            report.error("SPEC_REF_FIELD_MISSING", f"{locator}.{key}", f"引用缺少 {key}")
    rid, version, rel, digest = ref.get("id"), ref.get("version"), ref.get("path"), ref.get("sha256")
    if not isinstance(rid, str) or not rid:
        report.error("SPEC_REF_INVALID", f"{locator}.id", "id 必须是非空字符串")
    if not isinstance(version, str) or not version:
        report.error("SPEC_REF_INVALID", f"{locator}.version", "version 必须是非空字符串")
    problem = ref_problem(rel)
    if problem:
        report.error("SPEC_REF_PATH_INVALID", f"{locator}.path", problem)
        return None
    if not is_hex64(digest):
        report.error("SPEC_REF_INVALID", f"{locator}.sha256", "sha256 必须是 64 位小写十六进制")
        return None
    target = root / rel
    if not target.is_file():
        report.error("SPEC_REF_FILE_MISSING", locator, f"引用的载荷未随包交付：{rel}")
        return None
    actual = sha256_file(target)
    if actual != digest:
        report.error(
            "SPEC_REF_HASH_MISMATCH",
            locator,
            f"{rel} 的 hash 与引用不符（引用 {digest[:12]}…，实际 {actual[:12]}…）",
        )
        return None
    return ref


def validate_spec_refs(
    refs: Any, root: Path, locator: str, report: Report, *, allow_null_inventory: bool = True
) -> dict[str, dict[str, Any]]:
    """校验 spec_refs 对象，返回已核验的引用字典。"""
    if not isinstance(refs, dict):
        report.error("SPEC_REFS_INVALID", locator, "spec_refs 必须是对象（含五个引用键）")
        return {}
    verified: dict[str, dict[str, Any]] = {}
    for key in SPEC_REF_KEYS:
        if key not in refs:
            report.error("SPEC_REF_FIELD_MISSING", f"{locator}.{key}", f"spec_refs 缺少 {key}")
            continue
        allow_null = allow_null_inventory and key == "evaluation_inventory"
        ref = validate_ref(refs[key], root, f"{locator}.{key}", report, allow_null=allow_null)
        if ref:
            verified[key] = ref
    return verified


def load_spec(ref: dict[str, Any], root: Path) -> dict[str, Any] | None:
    try:
        payload = json.loads((root / ref["path"]).read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, KeyError):
        return None
    return payload if isinstance(payload, dict) else None


def spec_items(spec: dict[str, Any] | None, kind: str) -> list[dict[str, Any]]:
    if not isinstance(spec, dict):
        return []
    items = spec.get(SPEC_COLLECTIONS.get(kind, ""))
    return [item for item in items if isinstance(item, dict)] if isinstance(items, list) else []


def validate_basis_refs(entries: Any, locator: str, report: Report) -> set[str]:
    """basis_refs 条目：basis_id/kind/source/statement/review_status。返回 basis_id 集合。"""
    ids: set[str] = set()
    if not isinstance(entries, list):
        report.error("BASIS_REFS_INVALID", locator, "basis_refs 必须是数组")
        return ids
    if not entries:
        report.error("BASIS_REFS_EMPTY", locator, "basis_refs 不能为空")
        return ids
    for idx, item in enumerate(entries):
        loc = f"{locator}[{idx}]"
        if not isinstance(item, dict):
            report.error("BASIS_REFS_INVALID", loc, "条目必须是对象")
            continue
        for key in ("basis_id", "kind", "source", "statement", "review_status"):
            if key not in item:
                report.error("BASIS_FIELD_MISSING", f"{loc}.{key}", f"basis 条目缺少 {key}")
        if item.get("kind") not in BASIS_KINDS:
            report.error("ENUM_INVALID", f"{loc}.kind", f"kind={item.get('kind')!r} 不在枚举内")
        if item.get("review_status") not in REVIEW_STATUS:
            report.error(
                "ENUM_INVALID", f"{loc}.review_status", f"review_status={item.get('review_status')!r} 不在枚举内"
            )
        if isinstance(item.get("basis_id"), str):
            ids.add(item["basis_id"])
    return ids


# ---------------------------------------------------------------------------
# 08 §9.2 路径与匹配语义
# ---------------------------------------------------------------------------


def logical_root_of(path: Any) -> str | None:
    """从 Linux 绝对路径取 live/ 之后第一段逻辑分区；不含 /live/ 返回 None。"""
    if not isinstance(path, str) or not path:
        return None
    norm = path.replace("\\", "/")
    idx = norm.find(_LIVE_MARKER)
    if idx < 0:
        return None
    rest = norm[idx + len(_LIVE_MARKER) :].lstrip("/")
    if not rest:
        return ""
    return rest.split("/", 1)[0]


def rel_to_live(path: Any) -> str | None:
    if not isinstance(path, str) or not path:
        return None
    norm = path.replace("\\", "/")
    idx = norm.find(_LIVE_MARKER)
    if idx < 0:
        return None
    return norm[idx + len(_LIVE_MARKER) :].lstrip("/")


def partition_problem(path: Any) -> str | None:
    root = logical_root_of(path)
    if root is None:
        return None
    if root == "":
        return "路径指向 live 根目录，不属于任何业务分区"
    if root not in LOGICAL_ROOTS:
        return f"路径位于业务分区之外：live/{root}/"
    return None


def relative_path_problem(value: Any, locator: str, report: Report) -> bool:
    """relative_path 相对逻辑根，根自身为 '.'，禁止 .. 与跨根逃逸。"""
    if not isinstance(value, str) or not value:
        report.error("RELATIVE_PATH_INVALID", locator, "relative_path 必须是非空字符串")
        return False
    if value == ".":
        return True
    if value.startswith("/"):
        report.error("RELATIVE_PATH_INVALID", locator, "relative_path 不能以 / 开头")
        return False
    if ".." in value.split("/"):
        report.error("RELATIVE_PATH_INVALID", locator, "relative_path 不能含 ..")
        return False
    head = value.split("/", 1)[0]
    if head in LOGICAL_ROOTS and value != head:
        report.error(
            "RELATIVE_PATH_CROSS_ROOT",
            locator,
            "relative_path 已经相对逻辑根，不应再带逻辑根前缀（跨根逃逸）",
        )
        return False
    return True


def match_semantics_problem(match: Any, recursive: Any, max_depth: Any) -> str | None:
    """exact → recursive=false, max_depth=0；directory 必须显式 recursive 与非负 max_depth。"""
    if match not in MATCH_KINDS:
        return f"match={match!r} 必须是 exact 或 directory"
    if match == "exact":
        if recursive is not False:
            return "match=exact 时 recursive 必须为 false"
        if max_depth != 0:
            return "match=exact 时 max_depth 必须为 0"
        return None
    if not isinstance(recursive, bool):
        return "match=directory 时 recursive 必须是布尔值"
    if not is_int(max_depth) or max_depth < 0:
        return "match=directory 时 max_depth 必须是非负整数"
    return None


# ---------------------------------------------------------------------------
# 08 §9.3 文件真值
# ---------------------------------------------------------------------------


def index_file_entries(spec: dict[str, Any] | None) -> dict[str, dict[str, Any]]:
    """{relative_path: entry}"""
    out: dict[str, dict[str, Any]] = {}
    if not isinstance(spec, dict):
        return out
    files = spec.get("files")
    if not isinstance(files, list):
        return out
    for item in files:
        if isinstance(item, dict) and isinstance(item.get("relative_path"), str):
            out[item["relative_path"]] = item
    return out
