"""B-install-1 exchange checks and reproducible checksums; no Linux operations."""

from __future__ import annotations

import copy
import hashlib
import json

from .schema import ContractError, validate_record


def _raw(value):
    return value.to_dict() if hasattr(value, "to_dict") else copy.deepcopy(value)


def _fail(message, location="install", code="DATA_INVALID"):
    raise ContractError(code, message, location)


def _strings(value):
    if isinstance(value, str):
        if "\x00" in value:
            _fail("embedded NUL is forbidden")
        try:
            value.encode("utf-8")
        except UnicodeError as exc:
            raise ContractError("DATA_INVALID", "invalid UTF-8 scalar string", "install") from exc
    elif isinstance(value, dict):
        for child in value.values():
            _strings(child)
    elif isinstance(value, list):
        for child in value:
            _strings(child)


def _unique(values, location):
    if len(values) != len(set(values)):
        _fail("duplicate identity", location)


def joined_path(root, relative):
    # Inputs have already passed the POSIX relative-path validator.
    if root == "." or relative == ".":
        _fail("installation requires a resource directory and an exact file", "relative_path")
    path = root + "/" + relative
    if len(path.encode("utf-8")) > 239:
        _fail("joined path exceeds 239 UTF-8 bytes", "relative_path", "PRECONDITION_FAILED")
    return path


def canonical_bundle_bytes(bundle):
    """Normative gateguard-json-v1 bytes, without bundle_id/checksum or final LF."""
    data = _raw(bundle)
    validate_record("PolicyBundle", data)
    _strings(data)
    data.pop("bundle_id")
    data.pop("checksum")
    data["scope"].sort(key=lambda x: (x["subject_id"], x["resource_id"]))
    data["rules"].sort(key=lambda x: (x["subject_id"], x["resource_id"],
                                     x["relative_path"], x["action"], x["rule_id"]))
    return json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":"),
                      allow_nan=False).encode("utf-8")


def bundle_checksum(bundle):
    return hashlib.sha256(canonical_bundle_bytes(bundle)).hexdigest()


def fnv1a32(value):
    result = 2166136261
    for byte in value.encode("utf-8"):
        result = ((result ^ byte) * 16777619) & 0xFFFFFFFF
    return result


def seal_bundle(bundle):
    """Seal an already constructed payload; this is not Policy.compile or approval."""
    data = _raw(bundle)
    data["bundle_id"] = "pending"
    data["checksum"] = {"algorithm": "sha256", "canonicalization": "gateguard-json-v1", "value": "0" * 64}
    value = bundle_checksum(data)
    data["bundle_id"] = "bundle:sha256:" + value
    data["checksum"]["value"] = value
    validate_install_semantics("PolicyBundle", data)
    return data


def validate_install_semantics(name, data):
    _strings(data)
    if name == "Capabilities":
        if set(data["unsupported_actions"]) & {"read", "write"}:
            _fail("read/write status belongs in actions", name)
        if data["evidence_kind"] == "real":
            for probe in [*data["actions"].values(), *data["checks"].values()]:
                if probe["status"] == "supported" and not probe["evidence_refs"]:
                    _fail("supported real capability requires evidence references", name)
    elif name == "Bindings":
        target, mount = data["target"], data["mount"]
        if target["launch_info"]["live_root"] != mount["live_root"] or mount["fs_type"] != "btrfs":
            _fail("target and protected Btrfs live mount differ", name)
        if target["launch_info"]["evidence_kind"] != data["evidence_kind"]:
            _fail("target evidence kind differs from binding", name)
        if len(data["subjects"]) != 1:
            _fail("B-install-1 supports one subject", name, "CAPABILITY_UNSUPPORTED")
        subject = data["subjects"][0]
        if any(subject[k] != target[k] for k in ("service_id", "instance_id", "cgroup_id")):
            _fail("subject and trusted target differ", name)
        _unique([r["resource_id"] for r in data["resources"]], name)
        roots = [r["root_relative_path"] for r in data["resources"]]
        _unique(roots, name)
        if any(a == "." or a.startswith(b + "/") for a in roots for b in roots if a != b) or "." in roots:
            _fail("resource roots must be disjoint below live_root", name)
        for resource in data["resources"]:
            _unique([f["relative_path"] for f in resource["files"]], name)
            for obj in [resource["object"], *(f["object"] for f in resource["files"])]:
                if any(obj[k] != mount[k] for k in ("mount_id", "device_major", "device_minor")):
                    _fail("object lies outside the protected mount", name)
            for file in resource["files"]:
                joined_path(resource["root_relative_path"], file["relative_path"])
    elif name == "PolicyBundle":
        version = data["policy_version"]
        if not 1 <= len(version) <= 31 or any(not 32 <= ord(c) <= 126 for c in version):
            _fail("policy_version must contain 1..31 printable ASCII bytes", name)
        if version != data["profile_ref"]["version"]:
            _fail("policy_version differs from profile reference", name)
        if data["capability_id"] != data["capabilities_ref"]["id"] or data["binding_id"] != data["bindings_ref"]["id"]:
            _fail("capability/binding IDs differ from references", name)
        if data["bindings_ref"]["version"] != str(data["binding_generation"]):
            _fail("binding reference version must equal decimal generation", name)
        scope = {(x["subject_id"], x["resource_id"]) for x in data["scope"]}
        if len(data["rules"]) > 4096 or len(scope) > 4096:
            _fail("map capacity exceeded", name, "PRECONDITION_FAILED")
        _unique([(r["subject_id"], r["resource_id"], r["relative_path"], r["action"]) for r in data["rules"]], name)
        for rule in data["rules"]:
            if (rule["subject_id"], rule["resource_id"]) not in scope or rule["relative_path"] == ".":
                _fail("rule is not an exact file within scope", name, "POLICY_CONFLICT")
        actual = bundle_checksum(data)
        if data["checksum"]["value"] != actual or data["bundle_id"] != "bundle:sha256:" + actual:
            _fail("bundle checksum or content-derived ID mismatch", name)


def check_bundle_context(bundle, capabilities, bindings, profile, subjects, resources):
    """Check the referenced data graph, not trusted registry state or live objects."""
    from .models import checked

    bundle, cap, binding, profile, subjects, resources = [
        checked(name, value) for name, value in zip(
            ("PolicyBundle", "Capabilities", "Bindings", "Profile", "SubjectCatalog", "ResourceCatalog"),
            (bundle, capabilities, bindings, profile, subjects, resources))]
    if (bundle["capability_id"] != cap["capability_id"] or bundle["binding_id"] != binding["binding_id"]
            or bundle["binding_generation"] != binding["generation"]
            or bundle["profile_ref"]["id"] != profile["profile_id"]
            or bundle["policy_version"] != profile["version"]):
        _fail("referenced IDs or versions differ", code="POLICY_CONFLICT")
    if bundle["capabilities_ref"]["version"] != cap["contract_version"]:
        _fail("capability reference version differs", code="POLICY_CONFLICT")
    if cap["host"]["architecture"] != "x86_64":
        _fail("ABI requires x86_64", code="CAPABILITY_UNSUPPORTED")
    if (bundle["service_id"] != binding["target"]["service_id"] or bundle["service_id"] != profile["service_id"]
            or bundle["instance_id"] != binding["target"]["instance_id"]
            or binding["host_boot_id"] != cap["host"]["boot_id"]):
        _fail("host, service or instance differs", code="POLICY_CONFLICT")
    if bundle["evidence_kind"] != cap["evidence_kind"] or bundle["evidence_kind"] != binding["evidence_kind"]:
        _fail("evidence kinds differ", code="POLICY_CONFLICT")
    if profile["backend_requirements"].get("fixture_only") and bundle["evidence_kind"] != "fixture":
        _fail("fixture profile cannot produce a real bundle", code="POLICY_CONFLICT")
    if set(profile["scope"]["actions"]) != {"read", "write"}:
        _fail("pair-only ABI requires both scope actions", code="CAPABILITY_UNSUPPORTED")
    expected_scope = {(s, r) for s in profile["scope"]["subjects"] for r in profile["scope"]["resources"]}
    if expected_scope != {(s["subject_id"], s["resource_id"]) for s in bundle["scope"]}:
        _fail("bundle changed profile scope", code="POLICY_CONFLICT")
    sm = {s["subject_id"]: s for s in subjects["subjects"]}
    rm = {r["resource_id"]: r for r in resources["resources"]}
    bm = {r["resource_id"]: r for r in binding["resources"]}
    bound_subject = binding["subjects"][0]
    if (bound_subject["subject_id"] not in sm or sm[bound_subject["subject_id"]]["service_id"] != bundle["service_id"]):
        _fail("subject catalog and binding differ", code="POLICY_CONFLICT")
    # Detect collisions over original IDs, including resources with no allow rules.
    for values in (list(sm), list(rm)):
        hashes = {}
        for value in values:
            key = fnv1a32(value)
            if key in hashes and hashes[key] != value:
                _fail("catalog ID hash collision", code="POLICY_CONFLICT")
            hashes[key] = value
    for subject, resource in expected_scope:
        if subject != bound_subject["subject_id"] or resource not in rm or resource not in bm:
            _fail("scope lacks a registered subject/resource", code="POLICY_CONFLICT")
        if rm[resource]["root_relative_path"] != bm[resource]["root_relative_path"] or rm[resource]["resource_type"] != "directory":
            _fail("resource root differs from catalog", code="POLICY_CONFLICT")
    expected_rules = set()
    for rule in profile["rules"]:
        resource = rule["resource"]
        if resource["match"] != "exact" or resource["recursive"] or resource["max_depth"]:
            _fail("directory policies are unsupported", code="CAPABILITY_UNSUPPORTED")
        for action in rule["actions"]:
            if action not in ("read", "write"):
                _fail("unsupported rule action", code="CAPABILITY_UNSUPPORTED")
            expected_rules.add((rule["rule_id"], rule["subject_id"], resource["resource_id"],
                                resource["relative_path"], {"read": 0, "write": 1}[action]))
    if expected_rules != {(r["rule_id"], r["subject_id"], r["resource_id"], r["relative_path"], r["action"]) for r in bundle["rules"]}:
        _fail("bundle rules differ from profile expansion", code="POLICY_CONFLICT")
    rule_keys = {}
    for rule in bundle["rules"]:
        bound = bm[rule["resource_id"]]
        if rule["relative_path"] not in {f["relative_path"] for f in bound["files"]}:
            _fail("exact file is not registered", code="POLICY_CONFLICT")
        path = joined_path(bound["root_relative_path"], rule["relative_path"])
        key = (fnv1a32(rule["subject_id"]), fnv1a32(rule["resource_id"]), fnv1a32(path), rule["action"])
        identity = (rule["subject_id"], rule["resource_id"], path, rule["action"])
        if key in rule_keys and rule_keys[key] != identity:
            _fail("rule key hash collision", code="POLICY_CONFLICT")
        rule_keys[key] = identity
