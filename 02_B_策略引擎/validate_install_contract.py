"""Validate B-install-1 fixture data only. Never load or install a BPF program."""

import argparse
import json
from pathlib import Path

from gateguard.contracts import ContractError
from gateguard.contracts.install import canonical_bundle_bytes, check_bundle_context
from gateguard.contracts.io import Package, digest

DEFAULT_PACKAGE = Path(__file__).resolve().parents[1] / "schemas/fixtures/install-v1"


def validate_package(root):
    package = Package(root)
    package.checksums()
    bundle = package.json("bundle.json", "PolicyBundle")
    records = {}
    for field, name in (("capabilities_ref", "Capabilities"), ("bindings_ref", "Bindings"), ("profile_ref", "Profile")):
        records[name] = package.json(package.reference(bundle[field]), name)
    binding = records["Bindings"]
    for field, name in (("subject_catalog_ref", "SubjectCatalog"), ("resource_catalog_ref", "ResourceCatalog")):
        records[name] = package.json(package.reference(binding[field]), name)
        if (records[name]["catalog_id"], records[name]["version"]) != (binding[field]["id"], binding[field]["version"]):
            raise ContractError("POLICY_CONFLICT", "catalog identity differs from reference", field)
    for record in (records["Capabilities"], binding):
        probes = [*record.get("actions", {}).values(), *record.get("checks", {}).values()]
        for reference in [*record.get("evidence_refs", []), *(r for p in probes for r in p["evidence_refs"])]:
            package.reference(reference)
    check_bundle_context(bundle, records["Capabilities"], binding, records["Profile"],
                         records["SubjectCatalog"], records["ResourceCatalog"])
    canonical = canonical_bundle_bytes(bundle)
    vector = package.json("checksum-vector.json")
    if (package.read("bundle.canonical.json") != canonical or vector["byte_count"] != len(canonical)
            or vector["sha256"] != digest(canonical) or vector["bundle_id"] != bundle["bundle_id"]):
        raise ContractError("DATA_INVALID", "checksum test vector differs", "checksum-vector.json")
    return {"status": "passed", "contract_version": "B-install-1", "evidence_kind": bundle["evidence_kind"],
            "rule_count": len(bundle["rules"]), "scope_count": len(bundle["scope"]),
            "bundle_checksum": bundle["checksum"]["value"], "runtime_verified": False, "policy_installed": False,
            "install_readiness": "not_checked", "unchecked_items": [
                "Linux runtime, trusted live registry and actual file identities were not inspected.",
                "A v1.1 map-in-map layout still needs correction; this validator cannot approve it.",
                "Fixture/candidate/unverified inputs must be rejected by real compile/install."]}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("package", type=Path, nargs="?", default=DEFAULT_PACKAGE)
    args = parser.parse_args()
    try:
        print(json.dumps(validate_package(args.package), ensure_ascii=False, indent=2))
    except ContractError as exc:
        print(json.dumps(exc.to_dict(), ensure_ascii=False, indent=2))
        raise SystemExit(2)
