"""Validate the independent, approved collector specification release.

This validates policy evidence, not a raw run or a dataset, and never executes
scenarios or modifies the release. Use PYTHONPATH=src and Python 3.12.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from gateguard.contracts import ContractError, checked
from gateguard.contracts.dataset import check_basis
from gateguard.contracts.io import Package

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_RELEASE = ROOT / "schemas/specs/collector-v2"
MODELS = {
    "subject_catalog": ("SubjectCatalog", "catalog_id"),
    "resource_catalog": ("ResourceCatalog", "catalog_id"),
    "business_spec": ("BusinessSpec", "spec_id"),
    "learning_constraints": ("LearningConstraints", "constraints_id"),
    "evaluation_inventory": ("EvaluationInventory", "inventory_id"),
}


def validate_release(directory: Path) -> dict:
    try:
        package = Package(directory)
        package.checksums()
        refs = checked("SpecRefs", package.json("spec_refs.json"))
        specs = {}
        for key, (model, id_key) in MODELS.items():
            reference = refs[key]
            if reference is None:
                raise ContractError("DATA_INVALID", "release must include all five specifications", key)
            value = package.json(package.reference(reference), model)
            if value[id_key] != reference["id"] or value["version"] != reference["version"]:
                raise ContractError("DATA_INVALID", "spec identity/version mismatch", key)
            for basis in value["basis_refs"]:
                if basis["review_status"] != "approved":
                    raise ContractError("PRECONDITION_FAILED", "release basis is not approved", key)
                if not basis["source"].startswith(("https://", "http://")):
                    package.read(basis["source"])
            specs[key] = value
        business = specs["business_spec"]
        if business["approval"]["status"] != "approved":
            raise ContractError("PRECONDITION_FAILED", "business specification is not approved", "BusinessSpec.approval")
        if specs["learning_constraints"]["derived_from"] != refs["business_spec"]:
            raise ContractError("DATA_INVALID", "constraints business reference mismatch", "derived_from")
        inventory = specs["evaluation_inventory"]
        if inventory["business_spec_ref"] != refs["business_spec"]:
            raise ContractError("DATA_INVALID", "inventory business reference mismatch", "business_spec_ref")
        subjects = {s["subject_id"] for s in specs["subject_catalog"]["subjects"]}
        resources = {r["resource_id"] for r in specs["resource_catalog"]["resources"]}
        for entry in business["scope"] + business["authorizations"] + specs["learning_constraints"]["boundaries"]:
            if entry["subject_id"] not in subjects or entry["resource_id"] not in resources:
                raise ContractError("DATA_INVALID", "unknown subject/resource", "specification")
        cases = package.json("e_scenario_basis.json")
        if not isinstance(cases, dict) or cases.get("spec_ref") != refs["business_spec"]:
            raise ContractError("DATA_INVALID", "scenario mapping business reference mismatch", "e_scenario_basis.json")
        inventory_cases = {case["case_id"]: case for case in inventory["cases"]}
        seen = set()
        for item in cases["cases"]:
            case_id = item["case_id"]
            if case_id in seen or case_id not in inventory_cases:
                raise ContractError("DATA_INVALID", "duplicate/unknown mapped case", case_id)
            seen.add(case_id)
            case = inventory_cases[case_id]
            for key in ("operation", "resource_id", "relative_path", "target_resource_id", "target_relative_path", "expected_permission", "basis_ref"):
                if item[key] != case[key]:
                    raise ContractError("DATA_INVALID", "mapping differs from inventory", f"{case_id}.{key}")
            check_basis(case["basis_ref"], case["expected_permission"], business, case["subject_id"],
                        case["resource_id"], case["relative_path"], case["operation"])
            if case["target_resource_id"] is not None:
                check_basis(item["target_basis_ref"], item["target_expected_permission"], business, case["subject_id"],
                            case["target_resource_id"], case["target_relative_path"], case["operation"])
            intent = item.get("requested_permission")
            if intent:
                check_basis(intent["basis_ref"], intent["expected_permission"], business, "collector",
                            case["resource_id"], case["relative_path"], intent["operation"])
        if seen != set(inventory_cases):
            raise ContractError("DATA_INVALID", "mapping does not cover inventory cases", "e_scenario_basis.json")
        return {"status": "passed", "schema_version": "3.1", "spec_id": business["spec_id"],
                "version": business["version"], "approval": business["approval"],
                "authorization_count": len(business["authorizations"]), "mapped_cases": len(seen),
                "unchecked_items": ["Linux enforcement, trusted runtime registration and recovery not tested",
                                    "raw open intent mapping and object-alias evidence still require A/C integration"],
                "errors": []}
    except ContractError as exc:
        return {"status": "failed", "errors": [exc.to_dict()]}
    except (KeyError, TypeError) as exc:
        return {"status": "failed", "errors": [ContractError("DATA_INVALID", "invalid release mapping shape", str(exc)).to_dict()]}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--spec-dir", type=Path, default=DEFAULT_RELEASE)
    args = parser.parse_args()
    report = validate_release(args.spec_dir)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report["status"] == "passed" else 2


if __name__ == "__main__":
    raise SystemExit(main())
