<<<<<<< Updated upstream
"""Schema 3.1 definitions used by B's offline MVP (standard library only).

The exported JSON Schema is generated from DEFINITIONS. The small validator
below evaluates only the keywords generated here; it is not a general schema
engine and never accepts a caller supplied schema.
"""

from __future__ import annotations

import copy
import json
import math
import re
from datetime import datetime
from typing import Any

VERSION = "3.1"
OPERATIONS = ["open", "read", "write", "create", "remove", "rename", "truncate", "mmap_write", "exec", "connect"]
SPLITS = ["train", "validation", "test", "development"]


class ContractError(ValueError):
    def __init__(self, code: str, message: str, location: str = "", **context: Any):
        super().__init__(f"{code}: {location}: {message}")
        self.code, self.message, self.location = code, message, location
        self.context = context

    def to_dict(self) -> dict[str, Any]:
        return {"code": self.code, "message": self.message, "retryable": False,
                "context": {"location": self.location, **self.context}}


def string(**extra: Any) -> dict:
    return {"type": "string", "minLength": 1, **extra}


def enum(*values: Any) -> dict:
    return {"enum": list(values)}


def array(item: dict, minimum: int = 0, unique: bool = False) -> dict:
    return {"type": "array", "items": item, "minItems": minimum, "uniqueItems": unique}


def obj(properties: dict, *, optional: tuple = (), extra: bool = False) -> dict:
    return {"type": "object", "properties": properties,
            "required": [k for k in properties if k not in optional], "additionalProperties": extra}


def record(properties: dict, **kw: Any) -> dict:
    return obj({"schema_version": {"const": VERSION}, **properties}, **kw)


def ref(name: str) -> dict:
    return {"$ref": f"#/$defs/{name}"}


def nullable(shape: dict) -> dict:
    return {"anyOf": [shape, {"type": "null"}]}


S, N, BOOL = string(), {"type": "integer", "minimum": 0}, {"type": "boolean"}
TEXT = {"type": "string"}
ANY_OBJECT = {"type": "object"}
HASH = string(pattern="^[0-9a-f]{64}$")
UTC = string(format="utc")
REL = string(format="relative")
PACKAGE_PATH = string(format="package_path")
ABS = string(format="linux_absolute")
STRINGS = array(S, unique=True)
MATCH = {"relative_path": REL, "match": enum("exact", "directory"), "recursive": BOOL, "max_depth": N}
PAIR = obj({"subject_id": S, "resource_id": S})
ACTION_LIST = array(enum(*OPERATIONS), 1, True)
RESULT = enum("success", "failed", "unknown")
BASIS_REF = obj({"spec_id": S, "version": S, "authorization_id": nullable(S)})

DEFINITIONS: dict[str, dict] = {}
D = DEFINITIONS
D["Ref"] = obj({"id": S, "version": S, "path": PACKAGE_PATH, "sha256": HASH})
D["SpecRefs"] = obj({k: nullable(ref("Ref")) if k == "evaluation_inventory" else ref("Ref")
                     for k in ("subject_catalog", "resource_catalog", "business_spec", "learning_constraints", "evaluation_inventory")})
D["Basis"] = obj({"basis_id": S, "kind": enum("public_reference", "team_simulation", "assumption"),
                  "source": S, "statement": S, "review_status": enum("pending", "approved", "rejected")})
D["Approval"] = obj({"reviewer": nullable(S), "reviewed_at": nullable(UTC),
                     "status": enum("pending", "approved", "rejected")})
SPEC_BASE = {"version": S, "basis_refs": array(ref("Basis"), 1)}
ENTRY_BASIS = {"basis_refs": array(S, 1, True)}
D["SubjectCatalog"] = record({"catalog_id": S, **SPEC_BASE, "subjects": array(obj({
    "subject_id": S, "service_id": S, "role": S, "description": S, **ENTRY_BASIS}), 1)})
D["ResourceCatalog"] = record({"catalog_id": S, **SPEC_BASE, "resources": array(obj({
    "resource_id": S, "logical_root": enum("config", "telemetry", "reports", "logs"),
    "root_relative_path": REL, "resource_type": enum("file", "directory"),
    "managed_by": STRINGS, "description": S, **ENTRY_BASIS}), 1)})
D["BusinessSpec"] = record({"spec_id": S, **SPEC_BASE, "scope": array(PAIR, 1, True),
    "default_permission": enum("deny", "unspecified"), "approval": ref("Approval"),
    "authorizations": array(obj({"authorization_id": S, "subject_id": S, "resource_id": S, **MATCH,
        "actions": ACTION_LIST, "expected_permission": enum("allow", "deny", "unspecified"), **ENTRY_BASIS}))})
D["LearningConstraints"] = record({"constraints_id": S, **SPEC_BASE, "derived_from": ref("Ref"),
    "projection_version": S, "scope": array(PAIR, 1, True), "boundaries": array(obj({
        "boundary_id": S, "subject_id": S, "resource_id": S, **MATCH,
        "allowed_actions": array(enum(*OPERATIONS), unique=True),
        "forbidden_actions": array(enum(*OPERATIONS), unique=True), **ENTRY_BASIS}), 1)})
D["EvaluationInventory"] = record({"inventory_id": S, **SPEC_BASE, "business_spec_ref": ref("Ref"),
    "frozen_at": nullable(UTC), "cases": array(obj({"case_id": S, "subject_id": S,
        "resource_id": S, "relative_path": REL, "operation": enum(*OPERATIONS),
        "target_resource_id": nullable(S), "target_relative_path": nullable(REL),
        "expected_permission": enum("allow", "deny", "unspecified"), "basis_ref": nullable(BASIS_REF),
        "preconditions": array({})}))})
D["TargetSpec"] = obj({"service_id": S, "instance_id": S, "cgroup_path": ABS,
    "cgroup_id": nullable(N), "pid": nullable(N), "launch_info": obj({
        "launcher": S, "live_root": ABS, "evidence_kind": enum("real", "fixture")}, extra=True)}, optional=("pid",))
D["Event"] = record({"event_id": S, "run_id": S, "service_id": S, "instance_id": S,
    "operation_id": nullable(S), "ts": UTC, "monotonic_ns": N, "clock_id": {"type": ["string", "integer"]},
    **{k: nullable(N) for k in ("pid", "tgid", "starttime", "cgroup_id")},
    **{k: nullable(S) for k in ("comm", "exe", "syscall", "path", "target_path")},
    "flags": {"type": ["string", "integer", "null"]}, "operation": enum(*OPERATIONS),
    "result": RESULT, "errno": nullable(N), "source": S,
    **{k: nullable(S) for k in ("resource_id", "target_resource_id", "policy_version")},
    "evidence_kind": enum("real", "fixture", "simulated_input")})
D["Outcome"] = record({"run_id": S, "operation_id": S, "service_id": S, "instance_id": S,
    "ts": UTC, "result": RESULT, "errno": nullable(N), "return_value": {"type": ["integer", "null"]},
    "evidence_refs": array({})})
D["Operation"] = obj({"operation_id": S, "actor_service_id": S, "operation": enum(*OPERATIONS),
    "resource_id": S, "relative_path": REL, "target_resource_id": nullable(S), "target_relative_path": nullable(REL),
    "parameters": ANY_OBJECT, "expected_permission": enum("allow", "deny", "unspecified"), "basis_ref": nullable(BASIS_REF)})
D["ScenarioManifest"] = record({"scenario_id": S, "family_id": S, "service_id": S,
    "label": enum("normal", "violation", "boundary", "recovery"), "seed": {"type": "integer"},
    "sandbox_id": S, "spec_refs": ref("SpecRefs"), "operations": array(ref("Operation")),
    "preconditions": array({}), "expected_outcomes": array({}), "recovery_trigger": {"type": ["string", "object", "null"]}})
D["Metadata"] = record({"run_id": S, "scenario_id": S, "family_id": S, "comparison_id": nullable(S),
    "collector_role": enum("D", "E"), "seed": {"type": "integer"}, "code_commit": nullable(S), "dirty": BOOL,
    "source_archive_ref": nullable(ref("Ref")), "os_info": obj({"distribution": S, "version": S, "architecture": S}),
    "kernel_version": nullable(S), "tool_versions": ANY_OBJECT, "target": ref("TargetSpec"),
    "clock_id": {"type": ["string", "integer"]}, "mode": enum("learning", "permissive", "enforcing"),
    "capabilities_ref": nullable(ref("Ref")), "bindings_ref": nullable(ref("Ref")), "spec_refs": ref("SpecRefs"),
    "input_refs": array(ref("Ref")), "collection_summary": obj({k: nullable(N) for k in ("event_count", "lost_count", "uncorrelated_count")}),
    "notes": TEXT})
D["FileTruth"] = record({"run_id": S, "stage": enum("initial", "damaged", "final"), "files": array(obj({
    "resource_id": S, "relative_path": REL, "exists": nullable(BOOL),
    "type": nullable(enum("file", "directory", "symlink", "other")), "size_bytes": nullable(N),
    "content_sha256": nullable(HASH), "symlink_target": nullable(S), "metadata_checks": array(obj({
        "name": S, "status": enum("passed", "failed", "not_checked"), "actual_value": {}})),
    "business_sequence": nullable(N)})), "unchecked_items": array({})})
D["SourceEventRef"] = obj({"run_id": S, "event_id": S, "path": PACKAGE_PATH,
                           "line": {"type": "integer", "minimum": 1}, "sha256": HASH})
D["NormalizedEvent"] = record({"normalized_id": S, "run_id": S,
    "source_event_refs": array(ref("SourceEventRef"), 1, True), "subject_id": nullable(S),
    "service_id": S, "instance_id": S, "resource_id": nullable(S), "relative_path": nullable(REL),
    "target_resource_id": nullable(S), "target_relative_path": nullable(REL), "operation": enum(*OPERATIONS),
    "result": RESULT, "errno": nullable(N), "ts": UTC, "monotonic_ns": N,
    "clock_id": {"type": ["string", "integer"]}, "evidence_kind": enum("real", "fixture", "simulated_input"),
    "syscall": nullable(S), "operation_id": nullable(S), "phase": nullable(S),
    "normalization_status": enum("usable", "unresolved", "conflict", "unsupported"),
    "issues": array(ANY_OBJECT), "source_spec_refs": ANY_OBJECT, "transform_version": S,
    "learning_eligible": BOOL, "exclusion_reasons": STRINGS})
D["RunRef"] = obj({"run_id": S, "label": enum("normal", "violation", "boundary", "recovery"),
    "service_id": S, "family_id": S, "comparison_id": nullable(S), "path": PACKAGE_PATH, "sha256": HASH})
D["DatasetIndex"] = record({"dataset_id": S, "version": S, "run_refs": array(ref("RunRef"), 1),
    "spec_refs": ref("SpecRefs"), "input_refs": array(ref("Ref")), "quality_report_ref": ref("Ref"),
    "split_ref": ref("Ref"), "transform_version": S})
D["SplitIndex"] = record({"dataset_id": S, "seed": {"type": "integer"},
    **{s: STRINGS for s in SPLITS}, "grouping": ANY_OBJECT, "frozen_at": nullable(UTC)})
D["LearningView"] = record({"view_kind": {"const": "learning"}, "dataset_id": S,
    "train_runs": STRINGS, "validation_runs": STRINGS, "normalized_refs": array(ref("Ref")),
    "subject_catalog_ref": ref("Ref"), "resource_catalog_ref": ref("Ref"),
    "constraints_ref": ref("Ref"), "split_ref": ref("Ref")})
D["EvaluationView"] = record({"view_kind": {"const": "evaluation"}, "dataset_id": S,
    "inventory_ref": nullable(ref("Ref")), "business_spec_ref": ref("Ref"),
    "test_runs": STRINGS, "development_runs": STRINGS, "split_ref": ref("Ref")})
D["QualityReport"] = record({"dataset_id": S, "checks": array(obj({"check_id": S,
    "status": enum("passed", "failed", "not_checked"), "details": {}})), "run_admission": array(ANY_OBJECT),
    "coverage": ANY_OBJECT, "excluded_counts": ANY_OBJECT, "unchecked_items": array({})})
D["Rule"] = obj({"rule_id": S, "subject_id": S, "resource": obj({"resource_id": S,
    "logical_root": S, **MATCH}), "actions": ACTION_LIST, "effect": {"const": "allow"},
    "sources": array(ANY_OBJECT, 1), "support_count": {"type": "integer", "minimum": 1},
    "validation": ANY_OBJECT, "review_status": enum("pending", "approved", "rejected")})
D["Profile"] = record({"profile_id": S, "version": S, "service_id": S,
    "scope": obj({"subjects": STRINGS, "resources": STRINGS, "actions": ACTION_LIST}),
    "rules": array(ref("Rule")), "backend_requirements": ANY_OBJECT, "validation_report": nullable(ANY_OBJECT),
    "approval": ref("Approval"), "status": enum("candidate", "validated", "approved", "installed")})
D["Decision"] = record({"decision_id": S, "event_id": nullable(S), "operation_id": nullable(S),
    "run_id": S, "backend": S, "requested_action": enum(*OPERATIONS),
    "verdict": enum("allow", "deny", "would_deny", "unsupported"), "enforced": BOOL,
    "reason": S, "rule_id": nullable(S), "policy_version": S})
D["LearnConfig"] = obj({"method": enum("manual", "exact", "grouped"), "seed": {"type": "integer"},
    "train_split": {"const": "train"}, "validation_split": {"const": "validation"},
    "service_id": S, "allowed_resources": STRINGS, "backend_target": {"const": "offline"},
    **{k: ref("Ref") for k in ("learning_view_ref", "subject_catalog_ref", "resource_catalog_ref", "constraints_ref")},
    "allow_fixture": BOOL}, optional=("allow_fixture",))

# Installation exchange records. These describe data, not verified Linux support.
UINT64 = {"type": "integer", "minimum": 1, "maximum": 18446744073709551615}
INSTALL_BASE = {"contract_version": {"const": "B-install-1"},
                "evidence_kind": enum("real", "fixture")}
PROBE = obj({"status": enum("supported", "unsupported", "unverified"),
             "evidence_refs": array(ref("Ref")), "detail": S})
OBJECT_ID = obj({"mount_id": UINT64, "device_major": N, "device_minor": N, "inode": UINT64})
D["Capabilities"] = record({**INSTALL_BASE, "capability_id": S, "observed_at": UTC,
    "host": obj({"boot_id": S, "distribution": S, "distribution_version": S,
                 "architecture": S, "kernel_release": S, "lsm": STRINGS,
                 "tool_versions": obj({k: nullable(S) for k in ("python", "clang", "libbpf", "bpftool")})}),
    "backend": {"const": "bpf_lsm"}, "map_abi_version": {"const": 1},
    "actions": obj({k: PROBE for k in ("read", "write")}),
    "checks": obj({k: PROBE for k in ("btf", "bpf_lsm", "cgroup_v2", "object_resolution", "atomic_install")}),
    "limits": obj({"max_rules": {"const": 4096}, "max_scope_entries": {"const": 4096},
                   "max_path_bytes": {"const": 239}, "policy_version_bytes": {"const": 32}}),
    "unsupported_actions": array(enum(*OPERATIONS), unique=True), "limitations": STRINGS})
D["Bindings"] = record({**INSTALL_BASE, "binding_id": S, "generation": UINT64,
    "registered_at": UTC, "registrar_id": S, "host_boot_id": S, "target": ref("TargetSpec"),
    "mount": obj({"live_root": ABS, "mount_id": UINT64, "fs_type": S,
                  "device_major": N, "device_minor": N, "btrfs_subvol_id": UINT64}),
    "subject_catalog_ref": ref("Ref"), "resource_catalog_ref": ref("Ref"),
    "subjects": array(obj({"subject_id": S, "service_id": S, "instance_id": S, "cgroup_id": UINT64}), 1),
    "resources": array(obj({"resource_id": S, "root_relative_path": REL, "object": OBJECT_ID,
        "files": array(obj({"relative_path": REL, "object": OBJECT_ID}))}), 1),
    "evidence_refs": array(ref("Ref"))})
D["PolicyBundle"] = record({**INSTALL_BASE, "bundle_id": S, "profile_ref": ref("Ref"),
    "policy_version": S, "service_id": S, "instance_id": S,
    "capability_id": S, "capabilities_ref": ref("Ref"), "binding_id": S,
    "binding_generation": UINT64, "bindings_ref": ref("Ref"),
    "backend": {"const": "bpf_lsm"}, "map_abi_version": {"const": 1},
    "scope": array(PAIR, 1, True), "rules": array(obj({"rule_id": S, "subject_id": S,
        "resource_id": S, "action": {"type": "integer", "enum": [0, 1]}, "relative_path": REL})),
    "diagnostics": array(obj({"code": S, "severity": enum("info", "warning", "error"),
                              "message": S, "rule_id": nullable(S)})),
    "checksum": obj({"algorithm": {"const": "sha256"},
        "canonicalization": {"const": "gateguard-json-v1"}, "value": HASH})})


def _valid_format(name: str, value: str) -> bool:
    if name == "utc":
        try:
            return value.endswith("Z") and datetime.fromisoformat(value[:-1] + "+00:00").utcoffset().total_seconds() == 0
        except (ValueError, AttributeError):
            return False
    if name in ("relative", "package_path", "linux_absolute"):
        if "\\" in value or ":" in value or any(ord(c) < 32 for c in value):
            return False
        if name == "linux_absolute":
            if not value.startswith("/") or value.startswith("//"):
                return False
            value = value[1:]
        elif value.startswith("/"):
            return False
        if name == "relative" and value == ".":
            return True
        if name == "package_path":
            reserved = {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10))}
            for part in value.split("/"):
                if part.endswith((".", " ")) or any(c in part for c in '<>"|?*') or part.split(".", 1)[0].upper() in reserved:
                    return False
        return bool(value) and all(part not in ("", ".", "..") for part in value.split("/"))
    raise RuntimeError(f"Unknown internal format: {name}")


def _validate(value: Any, shape: dict, location: str) -> None:
    if "$ref" in shape:
        _validate(value, D[shape["$ref"].rsplit("/", 1)[1]], location)
        return
    if "anyOf" in shape:
        for option in shape["anyOf"]:
            try:
                _validate(value, option, location)
                return
            except ContractError:
                pass
        raise ContractError("DATA_INVALID", "value does not match any allowed shape", location)
    checks = {"null": lambda v: v is None, "boolean": lambda v: type(v) is bool,
              "integer": lambda v: type(v) is int, "number": lambda v: type(v) in (int, float) and math.isfinite(v),
              "string": lambda v: isinstance(v, str), "array": lambda v: isinstance(v, list),
              "object": lambda v: isinstance(v, dict)}
    types = shape.get("type", [])
    types = [types] if isinstance(types, str) else types
    if types and not any(checks[t](value) for t in types):
        raise ContractError("DATA_INVALID", f"expected type {types}", location)
    if "const" in shape and (type(value) is not type(shape["const"]) or value != shape["const"]):
        raise ContractError("SCHEMA_UNSUPPORTED" if location.endswith("schema_version") else "DATA_INVALID", "unexpected constant", location)
    if "enum" in shape and value not in shape["enum"]:
        raise ContractError("DATA_INVALID", "unknown enum value", location)
    if isinstance(value, str):
        if len(value) < shape.get("minLength", 0) or ("pattern" in shape and not re.fullmatch(shape["pattern"], value)):
            raise ContractError("DATA_INVALID", "invalid string", location)
        if "format" in shape and not _valid_format(shape["format"], value):
            raise ContractError("DATA_INVALID", f"invalid {shape['format']}", location)
    if type(value) is int and value < shape.get("minimum", value):
        raise ContractError("DATA_INVALID", "integer below minimum", location)
    if type(value) is int and value > shape.get("maximum", value):
        raise ContractError("DATA_INVALID", "integer above maximum", location)
    if isinstance(value, list):
        if len(value) < shape.get("minItems", 0):
            raise ContractError("DATA_INVALID", "array too short", location)
        keys = [json.dumps(v, sort_keys=True, allow_nan=False) for v in value]
        if shape.get("uniqueItems") and len(keys) != len(set(keys)):
            raise ContractError("DATA_INVALID", "duplicate array item", location)
        for i, item in enumerate(value):
            _validate(item, shape.get("items", {}), f"{location}[{i}]")
    if isinstance(value, dict) and "properties" in shape:
        for key in shape.get("required", []):
            if key not in value:
                raise ContractError("DATA_INVALID", "required field missing", f"{location}.{key}")
        for key, item in value.items():
            if key not in shape["properties"]:
                if not shape.get("additionalProperties", True):
                    raise ContractError("DATA_INVALID", "unknown field", f"{location}.{key}")
            else:
                _validate(item, shape["properties"][key], f"{location}.{key}")


def validate_record(name: str, value: Any, location: str = "") -> dict:
    if name not in D:
        raise ContractError("CAPABILITY_UNSUPPORTED", f"model not implemented: {name}", location)
    _validate(value, D[name], location or name)
    return value


def export_schema() -> dict:
    return {"$schema": "https://json-schema.org/draft/2020-12/schema", "$id": "urn:gateguard:contracts:3.1",
            "title": "GateGuard B offline MVP contracts 3.1", "$defs": copy.deepcopy(D)}
=======
"""Schema 3.1 definitions used by B's offline MVP (standard library only).

The exported JSON Schema is generated from DEFINITIONS. The small validator
below evaluates only the keywords generated here; it is not a general schema
engine and never accepts a caller supplied schema.
"""

from __future__ import annotations

import copy
import json
import math
import re
from datetime import datetime
from typing import Any

VERSION = "3.1"
OPERATIONS = ["open", "read", "write", "create", "remove", "rename", "truncate", "mmap_write", "exec", "connect"]
SPLITS = ["train", "validation", "test", "development"]


class ContractError(ValueError):
    def __init__(self, code: str, message: str, location: str = "", **context: Any):
        super().__init__(f"{code}: {location}: {message}")
        self.code, self.message, self.location = code, message, location
        self.context = context

    def to_dict(self) -> dict[str, Any]:
        return {"code": self.code, "message": self.message, "retryable": False,
                "context": {"location": self.location, **self.context}}


def string(**extra: Any) -> dict:
    return {"type": "string", "minLength": 1, **extra}


def enum(*values: Any) -> dict:
    return {"enum": list(values)}


def array(item: dict, minimum: int = 0, unique: bool = False) -> dict:
    return {"type": "array", "items": item, "minItems": minimum, "uniqueItems": unique}


def obj(properties: dict, *, optional: tuple = (), extra: bool = False) -> dict:
    return {"type": "object", "properties": properties,
            "required": [k for k in properties if k not in optional], "additionalProperties": extra}


def record(properties: dict, **kw: Any) -> dict:
    return obj({"schema_version": {"const": VERSION}, **properties}, **kw)


def ref(name: str) -> dict:
    return {"$ref": f"#/$defs/{name}"}


def nullable(shape: dict) -> dict:
    return {"anyOf": [shape, {"type": "null"}]}


S, N, BOOL = string(), {"type": "integer", "minimum": 0}, {"type": "boolean"}
TEXT = {"type": "string"}
ANY_OBJECT = {"type": "object"}
HASH = string(pattern="^[0-9a-f]{64}$")
UTC = string(format="utc")
REL = string(format="relative")
PACKAGE_PATH = string(format="package_path")
ABS = string(format="linux_absolute")
STRINGS = array(S, unique=True)
MATCH = {"relative_path": REL, "match": enum("exact", "directory"), "recursive": BOOL, "max_depth": N}
PAIR = obj({"subject_id": S, "resource_id": S})
ACTION_LIST = array(enum(*OPERATIONS), 1, True)
RESULT = enum("success", "failed", "unknown")
BASIS_REF = obj({"spec_id": S, "version": S, "authorization_id": nullable(S)})

DEFINITIONS: dict[str, dict] = {}
D = DEFINITIONS
D["Ref"] = obj({"id": S, "version": S, "path": PACKAGE_PATH, "sha256": HASH})
D["SpecRefs"] = obj({k: nullable(ref("Ref")) if k == "evaluation_inventory" else ref("Ref")
                     for k in ("subject_catalog", "resource_catalog", "business_spec", "learning_constraints", "evaluation_inventory")})
D["Basis"] = obj({"basis_id": S, "kind": enum("public_reference", "team_simulation", "assumption"),
                  "source": S, "statement": S, "review_status": enum("pending", "approved", "rejected")})
D["Approval"] = obj({"reviewer": nullable(S), "reviewed_at": nullable(UTC),
                     "status": enum("pending", "approved", "rejected")})
SPEC_BASE = {"version": S, "basis_refs": array(ref("Basis"), 1)}
ENTRY_BASIS = {"basis_refs": array(S, 1, True)}
D["SubjectCatalog"] = record({"catalog_id": S, **SPEC_BASE, "subjects": array(obj({
    "subject_id": S, "service_id": S, "role": S, "description": S, **ENTRY_BASIS}), 1)})
D["ResourceCatalog"] = record({"catalog_id": S, **SPEC_BASE, "resources": array(obj({
    "resource_id": S, "logical_root": enum("config", "telemetry", "reports", "logs"),
    "root_relative_path": REL, "resource_type": enum("file", "directory"),
    "managed_by": STRINGS, "description": S, **ENTRY_BASIS}), 1)})
D["BusinessSpec"] = record({"spec_id": S, **SPEC_BASE, "scope": array(PAIR, 1, True),
    "default_permission": enum("deny", "unspecified"), "approval": ref("Approval"),
    "authorizations": array(obj({"authorization_id": S, "subject_id": S, "resource_id": S, **MATCH,
        "actions": ACTION_LIST, "expected_permission": enum("allow", "deny", "unspecified"), **ENTRY_BASIS}))})
D["LearningConstraints"] = record({"constraints_id": S, **SPEC_BASE, "derived_from": ref("Ref"),
    "projection_version": S, "scope": array(PAIR, 1, True), "boundaries": array(obj({
        "boundary_id": S, "subject_id": S, "resource_id": S, **MATCH,
        "allowed_actions": array(enum(*OPERATIONS), unique=True),
        "forbidden_actions": array(enum(*OPERATIONS), unique=True), **ENTRY_BASIS}), 1)})
D["EvaluationInventory"] = record({"inventory_id": S, **SPEC_BASE, "business_spec_ref": ref("Ref"),
    "frozen_at": nullable(UTC), "cases": array(obj({"case_id": S, "subject_id": S,
        "resource_id": S, "relative_path": REL, "operation": enum(*OPERATIONS),
        "target_resource_id": nullable(S), "target_relative_path": nullable(REL),
        "expected_permission": enum("allow", "deny", "unspecified"), "basis_ref": nullable(BASIS_REF),
        "preconditions": array({})}))})
D["TargetSpec"] = obj({"service_id": S, "instance_id": S, "cgroup_path": ABS,
    "cgroup_id": nullable(N), "pid": nullable(N), "launch_info": obj({
        "launcher": S, "live_root": ABS, "evidence_kind": enum("real", "fixture")}, extra=True)}, optional=("pid",))
D["Event"] = record({"event_id": S, "run_id": S, "service_id": S, "instance_id": S,
    "operation_id": nullable(S), "ts": UTC, "monotonic_ns": N, "clock_id": {"type": ["string", "integer"]},
    **{k: nullable(N) for k in ("pid", "tgid", "starttime", "cgroup_id")},
    **{k: nullable(S) for k in ("comm", "exe", "syscall", "path", "target_path")},
    "flags": {"type": ["string", "integer", "null"]}, "operation": enum(*OPERATIONS),
    "result": RESULT, "errno": nullable(N), "source": S,
    **{k: nullable(S) for k in ("resource_id", "target_resource_id", "policy_version")},
    "evidence_kind": enum("real", "fixture", "simulated_input")})
D["Outcome"] = record({"run_id": S, "operation_id": S, "service_id": S, "instance_id": S,
    "ts": UTC, "result": RESULT, "errno": nullable(N), "return_value": {"type": ["integer", "null"]},
    "evidence_refs": array({})})
D["Operation"] = obj({"operation_id": S, "actor_service_id": S, "operation": enum(*OPERATIONS),
    "resource_id": S, "relative_path": REL, "target_resource_id": nullable(S), "target_relative_path": nullable(REL),
    "parameters": ANY_OBJECT, "expected_permission": enum("allow", "deny", "unspecified"), "basis_ref": nullable(BASIS_REF)})
D["ScenarioManifest"] = record({"scenario_id": S, "family_id": S, "service_id": S,
    "label": enum("normal", "violation", "boundary", "recovery"), "seed": {"type": "integer"},
    "sandbox_id": S, "spec_refs": ref("SpecRefs"), "operations": array(ref("Operation")),
    "preconditions": array({}), "expected_outcomes": array({}), "recovery_trigger": {"type": ["string", "object", "null"]}})
D["Metadata"] = record({"run_id": S, "scenario_id": S, "family_id": S, "comparison_id": nullable(S),
    "collector_role": enum("D", "E"), "seed": {"type": "integer"}, "code_commit": nullable(S), "dirty": BOOL,
    "source_archive_ref": nullable(ref("Ref")), "os_info": obj({"distribution": S, "version": S, "architecture": S}),
    "kernel_version": nullable(S), "tool_versions": ANY_OBJECT, "target": ref("TargetSpec"),
    "clock_id": {"type": ["string", "integer"]}, "mode": enum("learning", "permissive", "enforcing"),
    "capabilities_ref": nullable(ref("Ref")), "bindings_ref": nullable(ref("Ref")), "spec_refs": ref("SpecRefs"),
    "input_refs": array(ref("Ref")), "collection_summary": obj({k: nullable(N) for k in ("event_count", "lost_count", "uncorrelated_count")}),
    "notes": TEXT})
D["FileTruth"] = record({"run_id": S, "stage": enum("initial", "damaged", "final"), "files": array(obj({
    "resource_id": S, "relative_path": REL, "exists": nullable(BOOL),
    "type": nullable(enum("file", "directory", "symlink", "other")), "size_bytes": nullable(N),
    "content_sha256": nullable(HASH), "symlink_target": nullable(S), "metadata_checks": array(obj({
        "name": S, "status": enum("passed", "failed", "not_checked"), "actual_value": {}})),
    "business_sequence": nullable(N)})), "unchecked_items": array({})})
D["SourceEventRef"] = obj({"run_id": S, "event_id": S, "path": PACKAGE_PATH,
                           "line": {"type": "integer", "minimum": 1}, "sha256": HASH})
D["NormalizedEvent"] = record({"normalized_id": S, "run_id": S,
    "source_event_refs": array(ref("SourceEventRef"), 1, True), "subject_id": nullable(S),
    "service_id": S, "instance_id": S, "resource_id": nullable(S), "relative_path": nullable(REL),
    "target_resource_id": nullable(S), "target_relative_path": nullable(REL), "operation": enum(*OPERATIONS),
    "result": RESULT, "errno": nullable(N), "ts": UTC, "monotonic_ns": N,
    "clock_id": {"type": ["string", "integer"]}, "evidence_kind": enum("real", "fixture", "simulated_input"),
    "syscall": nullable(S), "operation_id": nullable(S), "phase": nullable(S),
    "normalization_status": enum("usable", "unresolved", "conflict", "unsupported"),
    "issues": array(ANY_OBJECT), "source_spec_refs": ANY_OBJECT, "transform_version": S,
    "learning_eligible": BOOL, "exclusion_reasons": STRINGS})
D["RunRef"] = obj({"run_id": S, "label": enum("normal", "violation", "boundary", "recovery"),
    "service_id": S, "family_id": S, "comparison_id": nullable(S), "path": PACKAGE_PATH, "sha256": HASH})
D["DatasetIndex"] = record({"dataset_id": S, "version": S, "run_refs": array(ref("RunRef"), 1),
    "spec_refs": ref("SpecRefs"), "input_refs": array(ref("Ref")), "quality_report_ref": ref("Ref"),
    "split_ref": ref("Ref"), "transform_version": S})
D["SplitIndex"] = record({"dataset_id": S, "seed": {"type": "integer"},
    **{s: STRINGS for s in SPLITS}, "grouping": ANY_OBJECT, "frozen_at": nullable(UTC)})
D["LearningView"] = record({"view_kind": {"const": "learning"}, "dataset_id": S,
    "train_runs": STRINGS, "validation_runs": STRINGS, "normalized_refs": array(ref("Ref")),
    "subject_catalog_ref": ref("Ref"), "resource_catalog_ref": ref("Ref"),
    "constraints_ref": ref("Ref"), "split_ref": ref("Ref")})
D["EvaluationView"] = record({"view_kind": {"const": "evaluation"}, "dataset_id": S,
    "inventory_ref": nullable(ref("Ref")), "business_spec_ref": ref("Ref"),
    "test_runs": STRINGS, "development_runs": STRINGS, "split_ref": ref("Ref")})
D["QualityReport"] = record({"dataset_id": S, "checks": array(obj({"check_id": S,
    "status": enum("passed", "failed", "not_checked"), "details": {}})), "run_admission": array(ANY_OBJECT),
    "coverage": ANY_OBJECT, "excluded_counts": ANY_OBJECT, "unchecked_items": array({})})
D["Rule"] = obj({"rule_id": S, "subject_id": S, "resource": obj({"resource_id": S,
    "logical_root": S, **MATCH}), "actions": ACTION_LIST, "effect": {"const": "allow"},
    "sources": array(ANY_OBJECT, 1), "support_count": {"type": "integer", "minimum": 1},
    "validation": ANY_OBJECT, "review_status": enum("pending", "approved", "rejected")})
D["Profile"] = record({"profile_id": S, "version": S, "service_id": S,
    "scope": obj({"subjects": STRINGS, "resources": STRINGS, "actions": ACTION_LIST}),
    "rules": array(ref("Rule")), "backend_requirements": ANY_OBJECT, "validation_report": nullable(ANY_OBJECT),
    "approval": ref("Approval"), "status": enum("candidate", "validated", "approved", "installed")})
D["Decision"] = record({"decision_id": S, "event_id": nullable(S), "operation_id": nullable(S),
    "run_id": S, "backend": S, "requested_action": enum(*OPERATIONS),
    "verdict": enum("allow", "deny", "would_deny", "unsupported"), "enforced": BOOL,
    "reason": S, "rule_id": nullable(S), "policy_version": S})
D["LearnConfig"] = obj({"method": enum("manual", "exact", "grouped"), "seed": {"type": "integer"},
    "train_split": {"const": "train"}, "validation_split": {"const": "validation"},
    "service_id": S, "allowed_resources": STRINGS, "backend_target": {"const": "offline"},
    **{k: ref("Ref") for k in ("learning_view_ref", "subject_catalog_ref", "resource_catalog_ref", "constraints_ref")},
    "allow_fixture": BOOL}, optional=("allow_fixture",))

# Installation exchange records. These describe data, not verified Linux support.
UINT64 = {"type": "integer", "minimum": 1, "maximum": 18446744073709551615}
INSTALL_BASE = {"contract_version": {"const": "B-install-1"},
                "evidence_kind": enum("real", "fixture")}
PROBE = obj({"status": enum("supported", "unsupported", "unverified"),
             "evidence_refs": array(ref("Ref")), "detail": S})
OBJECT_ID = obj({"mount_id": UINT64, "device_major": N, "device_minor": N, "inode": UINT64})
D["Capabilities"] = record({**INSTALL_BASE, "capability_id": S, "observed_at": UTC,
    "host": obj({"boot_id": S, "distribution": S, "distribution_version": S,
                 "architecture": S, "kernel_release": S, "lsm": STRINGS,
                 "tool_versions": obj({k: nullable(S) for k in ("python", "clang", "libbpf", "bpftool")})}),
    "backend": {"const": "bpf_lsm"}, "map_abi_version": {"const": 1},
    "actions": obj({k: PROBE for k in ("read", "write")}),
    "checks": obj({k: PROBE for k in ("btf", "bpf_lsm", "cgroup_v2", "object_resolution", "atomic_install")}),
    "limits": obj({"max_rules": {"const": 4096}, "max_scope_entries": {"const": 4096},
                   "max_path_bytes": {"const": 239}, "policy_version_bytes": {"const": 32}}),
    "unsupported_actions": array(enum(*OPERATIONS), unique=True), "limitations": STRINGS})
D["Bindings"] = record({**INSTALL_BASE, "binding_id": S, "generation": UINT64,
    "registered_at": UTC, "registrar_id": S, "host_boot_id": S, "target": ref("TargetSpec"),
    "mount": obj({"live_root": ABS, "mount_id": UINT64, "fs_type": S,
                  "device_major": N, "device_minor": N, "btrfs_subvol_id": UINT64}),
    "subject_catalog_ref": ref("Ref"), "resource_catalog_ref": ref("Ref"),
    "subjects": array(obj({"subject_id": S, "service_id": S, "instance_id": S, "cgroup_id": UINT64}), 1),
    "resources": array(obj({"resource_id": S, "root_relative_path": REL, "object": OBJECT_ID,
        "files": array(obj({"relative_path": REL, "object": OBJECT_ID}))}), 1),
    "evidence_refs": array(ref("Ref"))})
D["PolicyBundle"] = record({**INSTALL_BASE, "bundle_id": S, "profile_ref": ref("Ref"),
    "policy_version": S, "service_id": S, "instance_id": S,
    "capability_id": S, "capabilities_ref": ref("Ref"), "binding_id": S,
    "binding_generation": UINT64, "bindings_ref": ref("Ref"),
    "backend": {"const": "bpf_lsm"}, "map_abi_version": {"const": 1},
    "scope": array(PAIR, 1, True), "rules": array(obj({"rule_id": S, "subject_id": S,
        "resource_id": S, "action": {"type": "integer", "enum": [0, 1]}, "relative_path": REL})),
    "diagnostics": array(obj({"code": S, "severity": enum("info", "warning", "error"),
                              "message": S, "rule_id": nullable(S)})),
    "checksum": obj({"algorithm": {"const": "sha256"},
        "canonicalization": {"const": "gateguard-json-v1"}, "value": HASH})})


def _valid_format(name: str, value: str) -> bool:
    if name == "utc":
        try:
            return value.endswith("Z") and datetime.fromisoformat(value[:-1] + "+00:00").utcoffset().total_seconds() == 0
        except (ValueError, AttributeError):
            return False
    if name in ("relative", "package_path", "linux_absolute"):
        if "\\" in value or ":" in value or any(ord(c) < 32 for c in value):
            return False
        if name == "linux_absolute":
            if not value.startswith("/") or value.startswith("//"):
                return False
            value = value[1:]
        elif value.startswith("/"):
            return False
        if name == "relative" and value == ".":
            return True
        if name == "package_path":
            reserved = {"CON", "PRN", "AUX", "NUL", *(f"COM{i}" for i in range(1, 10)), *(f"LPT{i}" for i in range(1, 10))}
            for part in value.split("/"):
                if part.endswith((".", " ")) or any(c in part for c in '<>"|?*') or part.split(".", 1)[0].upper() in reserved:
                    return False
        return bool(value) and all(part not in ("", ".", "..") for part in value.split("/"))
    raise RuntimeError(f"Unknown internal format: {name}")


def _validate(value: Any, shape: dict, location: str) -> None:
    if "$ref" in shape:
        _validate(value, D[shape["$ref"].rsplit("/", 1)[1]], location)
        return
    if "anyOf" in shape:
        for option in shape["anyOf"]:
            try:
                _validate(value, option, location)
                return
            except ContractError:
                pass
        raise ContractError("DATA_INVALID", "value does not match any allowed shape", location)
    checks = {"null": lambda v: v is None, "boolean": lambda v: type(v) is bool,
              "integer": lambda v: type(v) is int, "number": lambda v: type(v) in (int, float) and math.isfinite(v),
              "string": lambda v: isinstance(v, str), "array": lambda v: isinstance(v, list),
              "object": lambda v: isinstance(v, dict)}
    types = shape.get("type", [])
    types = [types] if isinstance(types, str) else types
    if types and not any(checks[t](value) for t in types):
        raise ContractError("DATA_INVALID", f"expected type {types}", location)
    if "const" in shape and (type(value) is not type(shape["const"]) or value != shape["const"]):
        raise ContractError("SCHEMA_UNSUPPORTED" if location.endswith("schema_version") else "DATA_INVALID", "unexpected constant", location)
    if "enum" in shape and value not in shape["enum"]:
        raise ContractError("DATA_INVALID", "unknown enum value", location)
    if isinstance(value, str):
        if len(value) < shape.get("minLength", 0) or ("pattern" in shape and not re.fullmatch(shape["pattern"], value)):
            raise ContractError("DATA_INVALID", "invalid string", location)
        if "format" in shape and not _valid_format(shape["format"], value):
            raise ContractError("DATA_INVALID", f"invalid {shape['format']}", location)
    if type(value) is int and value < shape.get("minimum", value):
        raise ContractError("DATA_INVALID", "integer below minimum", location)
    if type(value) is int and value > shape.get("maximum", value):
        raise ContractError("DATA_INVALID", "integer above maximum", location)
    if isinstance(value, list):
        if len(value) < shape.get("minItems", 0):
            raise ContractError("DATA_INVALID", "array too short", location)
        keys = [json.dumps(v, sort_keys=True, allow_nan=False) for v in value]
        if shape.get("uniqueItems") and len(keys) != len(set(keys)):
            raise ContractError("DATA_INVALID", "duplicate array item", location)
        for i, item in enumerate(value):
            _validate(item, shape.get("items", {}), f"{location}[{i}]")
    if isinstance(value, dict) and "properties" in shape:
        for key in shape.get("required", []):
            if key not in value:
                raise ContractError("DATA_INVALID", "required field missing", f"{location}.{key}")
        for key, item in value.items():
            if key not in shape["properties"]:
                if not shape.get("additionalProperties", True):
                    raise ContractError("DATA_INVALID", "unknown field", f"{location}.{key}")
            else:
                _validate(item, shape["properties"][key], f"{location}.{key}")


def validate_record(name: str, value: Any, location: str = "") -> dict:
    if name not in D:
        raise ContractError("CAPABILITY_UNSUPPORTED", f"model not implemented: {name}", location)
    _validate(value, D[name], location or name)
    return value


def export_schema() -> dict:
    return {"$schema": "https://json-schema.org/draft/2020-12/schema", "$id": "urn:gateguard:contracts:3.1",
            "title": "GateGuard B offline MVP contracts 3.1", "$defs": copy.deepcopy(D)}
>>>>>>> Stashed changes
