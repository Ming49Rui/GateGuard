"""Discover local experiment packages without accepting paths from the browser."""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path


def read(path, default=None):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


class Experiments:
    def __init__(self, current, root=None):
        self.current = Path(current).resolve()
        self.root = Path(root).resolve() if root else next(
            (p for p in self.current.parents if p.name == "artifacts"), self.current.parent)

    def entries(self):
        paths = {self.current}
        if self.root.is_dir():
            for folder in self.root.iterdir():
                if not folder.is_dir() or folder.is_symlink():
                    continue
                run = folder / "run" if (folder / "run").is_dir() else folder
                if run.is_symlink() or not run.resolve().is_relative_to(self.root):
                    continue
                if (run / "metadata.json").is_file() or (folder / "live.json").is_file():
                    paths.add(run.resolve())
        return {hashlib.sha256(str(p).encode()).hexdigest()[:24]: p for p in paths}

    def snapshot(self, path):
        return read(path.parent / "live.json", {}) if path.name == "run" else {}

    def summary(self, key, path, current_data=None):
        live = current_data if current_data is not None else self.snapshot(path)
        metadata = read(path / "metadata.json", {}) or live.get("metadata", {})
        workflow = live.get("workflow") or {}
        review = read(path / "workflow/review.json", {}) or workflow.get("review") or {}
        acceptance = read(path / "acceptance.json", {})
        runtime = live.get("runtime") or {}
        saved = (path / "metadata.json").is_file()
        state = runtime.get("state") or ("archived" if saved else "unknown")
        if current_data is None and state in ("running", "connecting"):
            state = "archived" if saved else "disconnected"
        count = metadata.get("collection_summary", {}).get("event_count")
        if count is None:
            count = runtime.get("event_count")
        if count is None and (path / "events.jsonl").is_file():
            try:
                with (path / "events.jsonl").open(encoding="utf-8") as stream:
                    count = sum(bool(line.strip()) for line in stream)
            except OSError:
                pass
        updated = runtime.get("received_at") or runtime.get("updated_at")
        if not updated:
            updated = datetime.fromtimestamp(path.stat().st_mtime, timezone.utc).isoformat()
        return {"id": key, "name": path.parent.name if path.name == "run" else path.name,
                "session_id": workflow.get("session_id") or metadata.get("run_id") or "未登记",
                "is_current": path == self.current, "reviewer": review.get("reviewer") or "",
                "review_kind": review.get("kind") or "", "reviewed_at": review.get("reviewed_at"),
                "updated_at": updated, "event_count": count,
                "sample_count": runtime.get("sample_count"),
                "operation_count": runtime.get("operation_count"),
                "phase": workflow.get("phase") or ("archived" if saved else "unknown"),
                "state": state,
                "evidence_saved": saved, "acceptance_passed": acceptance.get("passed"),
                "recovery": (read(path / "recovery_report.json", {}) or live.get("recovery") or {}).get("outcome")}
