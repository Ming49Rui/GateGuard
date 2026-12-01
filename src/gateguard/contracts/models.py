<<<<<<< Updated upstream
"""Validated immutable boundary records; callers can pass ordinary dictionaries."""

from __future__ import annotations

import copy
from collections.abc import Mapping, Iterator
from typing import Any

from .schema import ContractError, validate_record


def payload(value: Mapping | "Record") -> dict:
    return value.to_dict() if isinstance(value, Record) else copy.deepcopy(dict(value))


class Record(Mapping):
    schema_name: str

    def __init__(self, data: Mapping | None = None, **fields: Any):
        raw = payload(data) if data is not None else fields
        if data is not None and fields:
            raise TypeError("Pass a mapping or keyword fields, not both")
        validate_record(self.schema_name, raw)
        semantic_record(self.schema_name, raw)
        self._data = copy.deepcopy(raw)

    @classmethod
    def from_dict(cls, value: dict):
        return cls(value)

    def to_dict(self) -> dict:
        return copy.deepcopy(self._data)

    def __getitem__(self, key):
        return copy.deepcopy(self._data[key])

    def __iter__(self) -> Iterator[str]:
        return iter(self._data)

    def __len__(self) -> int:
        return len(self._data)

    def __getattr__(self, key: str):
        if key.startswith("_") or key not in self._data:
            raise AttributeError(key)
        return self[key]


def unique(rows: list[dict], key: str, location: str) -> None:
    values = [row[key] for row in rows]
    if len(values) != len(set(values)):
        raise ContractError("DATA_INVALID", f"duplicate {key}", location)


def check_match(item: dict, location: str) -> None:
    if item["match"] == "exact" and (item["recursive"] or item["max_depth"] != 0):
        raise ContractError("DATA_INVALID", "exact requires recursive=false and max_depth=0", location)
    if item["match"] == "directory" and not item["recursive"] and item["max_depth"] > 1:
        raise ContractError("DATA_INVALID", "non-recursive directory depth cannot exceed 1", location)


def semantic_record(name: str, data: dict) -> None:
    if name in ("Capabilities", "Bindings", "PolicyBundle"):
        from .install import validate_install_semantics
        validate_install_semantics(name, data)
    if name in ("BusinessSpec", "Profile"):
        approval = data["approval"]
        if approval["status"] == "approved" and (approval["reviewer"] is None or approval["reviewed_at"] is None):
            raise ContractError("DATA_INVALID", "approved record requires reviewer and review time", name)
    if name in ("Event", "NormalizedEvent", "Outcome"):
        if data["result"] == "success" and data["errno"] not in (None, 0):
            raise ContractError("DATA_INVALID", "success conflicts with errno", name)
    if name == "NormalizedEvent" and data["normalization_status"] == "usable":
        if any(data[k] is None for k in ("subject_id", "resource_id", "relative_path")):
            raise ContractError("DATA_INVALID", "usable requires a mapped subject and object", name)
    if name in ("Event", "NormalizedEvent", "Operation"):
        target = "target_path" if name == "Event" else "target_relative_path"
        if data["operation"] == "rename":
            if data.get(target) is None or (name != "Event" and data["target_resource_id"] is None):
                raise ContractError("DATA_INVALID", "rename requires both ends", name)
        elif data.get(target) is not None or data.get("target_resource_id") is not None:
            raise ContractError("DATA_INVALID", "single-path operation has a target", name)
    collections = {"SubjectCatalog": ("subjects", "subject_id"), "ResourceCatalog": ("resources", "resource_id"),
                   "BusinessSpec": ("authorizations", "authorization_id"), "LearningConstraints": ("boundaries", "boundary_id"),
                   "EvaluationInventory": ("cases", "case_id"), "ScenarioManifest": ("operations", "operation_id")}
    if name in collections:
        collection, key = collections[name]
        unique(data[collection], key, name)
        if "basis_refs" in data:
            unique(data["basis_refs"], "basis_id", name)
            known = {b["basis_id"] for b in data["basis_refs"]}
            for item in data[collection]:
                if "basis_refs" in item and not set(item["basis_refs"]) <= known:
                    raise ContractError("DATA_INVALID", "unknown basis ID", name)
                if "match" in item:
                    check_match(item, name)
                if name == "LearningConstraints" and set(item["allowed_actions"]) & set(item["forbidden_actions"]):
                    raise ContractError("POLICY_CONFLICT", "allowed and forbidden actions overlap", name)
    if name == "SubjectCatalog":
        unique(data["subjects"], "service_id", name)
    if name == "Profile":
        if data["status"] in ("approved", "installed") and (data["approval"]["status"] != "approved" or data["backend_requirements"].get("fixture_only")):
            raise ContractError("POLICY_CONFLICT", "unreviewed/fixture profile cannot claim approval or installation", name)
        unique(data["rules"], "rule_id", name)
        for rule in data["rules"]:
            semantic_record("Rule", rule)
            if (rule["subject_id"] not in data["scope"]["subjects"] or rule["resource"]["resource_id"] not in data["scope"]["resources"]
                    or not set(rule["actions"]) <= set(data["scope"]["actions"])):
                raise ContractError("POLICY_CONFLICT", "rule extends beyond profile scope", name)
    if name == "Rule":
        check_match(data["resource"], name)
    if name == "Metadata" and data["code_commit"] is None and data["source_archive_ref"] is None:
        raise ContractError("DATA_INVALID", "uncommitted run requires source archive reference", name)


class Ref(Record): schema_name = "Ref"
class TargetSpec(Record): schema_name = "TargetSpec"
class Event(Record): schema_name = "Event"
class Outcome(Record): schema_name = "Outcome"
class NormalizedEvent(Record): schema_name = "NormalizedEvent"
class SubjectCatalog(Record): schema_name = "SubjectCatalog"
class ResourceCatalog(Record): schema_name = "ResourceCatalog"
class BusinessSpec(Record): schema_name = "BusinessSpec"
class LearningConstraints(Record): schema_name = "LearningConstraints"
class EvaluationInventory(Record): schema_name = "EvaluationInventory"
class ScenarioManifest(Record): schema_name = "ScenarioManifest"
class Metadata(Record): schema_name = "Metadata"
class Rule(Record): schema_name = "Rule"
class Profile(Record): schema_name = "Profile"
class Decision(Record): schema_name = "Decision"
class LearnConfig(Record): schema_name = "LearnConfig"
class Capabilities(Record): schema_name = "Capabilities"
class Bindings(Record): schema_name = "Bindings"
class PolicyBundle(Record): schema_name = "PolicyBundle"


def checked(name: str, data: Any, location: str = "") -> dict:
    raw = payload(data) if isinstance(data, Record) else data
    validate_record(name, raw, location)
    semantic_record(name, raw)
    return copy.deepcopy(raw)
=======
"""Validated immutable boundary records; callers can pass ordinary dictionaries."""

from __future__ import annotations

import copy
from collections.abc import Mapping, Iterator
from typing import Any

from .schema import ContractError, validate_record


def payload(value: Mapping | "Record") -> dict:
    return value.to_dict() if isinstance(value, Record) else copy.deepcopy(dict(value))


class Record(Mapping):
    schema_name: str

    def __init__(self, data: Mapping | None = None, **fields: Any):
        raw = payload(data) if data is not None else fields
        if data is not None and fields:
            raise TypeError("Pass a mapping or keyword fields, not both")
        validate_record(self.schema_name, raw)
        semantic_record(self.schema_name, raw)
        self._data = copy.deepcopy(raw)

    @classmethod
    def from_dict(cls, value: dict):
        return cls(value)

    def to_dict(self) -> dict:
        return copy.deepcopy(self._data)

    def __getitem__(self, key):
        return copy.deepcopy(self._data[key])

    def __iter__(self) -> Iterator[str]:
        return iter(self._data)

    def __len__(self) -> int:
        return len(self._data)

    def __getattr__(self, key: str):
        if key.startswith("_") or key not in self._data:
            raise AttributeError(key)
        return self[key]


def unique(rows: list[dict], key: str, location: str) -> None:
    values = [row[key] for row in rows]
    if len(values) != len(set(values)):
        raise ContractError("DATA_INVALID", f"duplicate {key}", location)


def check_match(item: dict, location: str) -> None:
    if item["match"] == "exact" and (item["recursive"] or item["max_depth"] != 0):
        raise ContractError("DATA_INVALID", "exact requires recursive=false and max_depth=0", location)
    if item["match"] == "directory" and not item["recursive"] and item["max_depth"] > 1:
        raise ContractError("DATA_INVALID", "non-recursive directory depth cannot exceed 1", location)


def semantic_record(name: str, data: dict) -> None:
    if name in ("Capabilities", "Bindings", "PolicyBundle"):
        from .install import validate_install_semantics
        validate_install_semantics(name, data)
    if name in ("BusinessSpec", "Profile"):
        approval = data["approval"]
        if approval["status"] == "approved" and (approval["reviewer"] is None or approval["reviewed_at"] is None):
            raise ContractError("DATA_INVALID", "approved record requires reviewer and review time", name)
    if name in ("Event", "NormalizedEvent", "Outcome"):
        if data["result"] == "success" and data["errno"] not in (None, 0):
            raise ContractError("DATA_INVALID", "success conflicts with errno", name)
    if name == "NormalizedEvent" and data["normalization_status"] == "usable":
        if any(data[k] is None for k in ("subject_id", "resource_id", "relative_path")):
            raise ContractError("DATA_INVALID", "usable requires a mapped subject and object", name)
    if name in ("Event", "NormalizedEvent", "Operation"):
        target = "target_path" if name == "Event" else "target_relative_path"
        if data["operation"] == "rename":
            if data.get(target) is None or (name != "Event" and data["target_resource_id"] is None):
                raise ContractError("DATA_INVALID", "rename requires both ends", name)
        elif data.get(target) is not None or data.get("target_resource_id") is not None:
            raise ContractError("DATA_INVALID", "single-path operation has a target", name)
    collections = {"SubjectCatalog": ("subjects", "subject_id"), "ResourceCatalog": ("resources", "resource_id"),
                   "BusinessSpec": ("authorizations", "authorization_id"), "LearningConstraints": ("boundaries", "boundary_id"),
                   "EvaluationInventory": ("cases", "case_id"), "ScenarioManifest": ("operations", "operation_id")}
    if name in collections:
        collection, key = collections[name]
        unique(data[collection], key, name)
        if "basis_refs" in data:
            unique(data["basis_refs"], "basis_id", name)
            known = {b["basis_id"] for b in data["basis_refs"]}
            for item in data[collection]:
                if "basis_refs" in item and not set(item["basis_refs"]) <= known:
                    raise ContractError("DATA_INVALID", "unknown basis ID", name)
                if "match" in item:
                    check_match(item, name)
                if name == "LearningConstraints" and set(item["allowed_actions"]) & set(item["forbidden_actions"]):
                    raise ContractError("POLICY_CONFLICT", "allowed and forbidden actions overlap", name)
    if name == "SubjectCatalog":
        unique(data["subjects"], "service_id", name)
    if name == "Profile":
        if data["status"] in ("approved", "installed") and (data["approval"]["status"] != "approved" or data["backend_requirements"].get("fixture_only")):
            raise ContractError("POLICY_CONFLICT", "unreviewed/fixture profile cannot claim approval or installation", name)
        unique(data["rules"], "rule_id", name)
        for rule in data["rules"]:
            semantic_record("Rule", rule)
            if (rule["subject_id"] not in data["scope"]["subjects"] or rule["resource"]["resource_id"] not in data["scope"]["resources"]
                    or not set(rule["actions"]) <= set(data["scope"]["actions"])):
                raise ContractError("POLICY_CONFLICT", "rule extends beyond profile scope", name)
    if name == "Rule":
        check_match(data["resource"], name)
    if name == "Metadata" and data["code_commit"] is None and data["source_archive_ref"] is None:
        raise ContractError("DATA_INVALID", "uncommitted run requires source archive reference", name)


class Ref(Record): schema_name = "Ref"
class TargetSpec(Record): schema_name = "TargetSpec"
class Event(Record): schema_name = "Event"
class Outcome(Record): schema_name = "Outcome"
class NormalizedEvent(Record): schema_name = "NormalizedEvent"
class SubjectCatalog(Record): schema_name = "SubjectCatalog"
class ResourceCatalog(Record): schema_name = "ResourceCatalog"
class BusinessSpec(Record): schema_name = "BusinessSpec"
class LearningConstraints(Record): schema_name = "LearningConstraints"
class EvaluationInventory(Record): schema_name = "EvaluationInventory"
class ScenarioManifest(Record): schema_name = "ScenarioManifest"
class Metadata(Record): schema_name = "Metadata"
class Rule(Record): schema_name = "Rule"
class Profile(Record): schema_name = "Profile"
class Decision(Record): schema_name = "Decision"
class LearnConfig(Record): schema_name = "LearnConfig"
class Capabilities(Record): schema_name = "Capabilities"
class Bindings(Record): schema_name = "Bindings"
class PolicyBundle(Record): schema_name = "PolicyBundle"


def checked(name: str, data: Any, location: str = "") -> dict:
    raw = payload(data) if isinstance(data, Record) else data
    validate_record(name, raw, location)
    semantic_record(name, raw)
    return copy.deepcopy(raw)
>>>>>>> Stashed changes
