"""Reproduce the registered structural imports, UML/DD graph and inventories."""
import argparse
import fcntl
import os
import sys
import tarfile
import tempfile
import uuid
from importlib.metadata import version
from pathlib import Path

import yaml

from utils.import_uml_metamodel.uml_manifest import sha
from utils.resolve_uml_metamodel_references.common import Failure
from utils.import_uml_metamodel.uml_paths import directory

from .inputs import MAP_SHA, Supply, paths, require
from .process import TOOLS, compute
from .publication import compare, publish


def scratch(root, dest):
    for name in (os.environ.get("TMPDIR"), "/tmp", "/var/tmp"):
        if name:
            path = Path(name).resolve()
            if path.is_dir() and not any(path.is_relative_to(p) for p in (root, dest)):
                return path
    raise ValueError("no temporary directory outside the project and destination")


def extract(root, dest, check):
    record = dict(attempt=uuid.uuid4().hex, mode="check" if check else "publish",
                  status="FAIL", calls=[])
    try:
        root, dest = paths(root, dest)
        record.update(root=str(root), dest=str(dest))
        require(not (root / ".metamodel-migration").exists(), "project migration in progress")
        with directory(root / "external") as source_fd, tempfile.TemporaryDirectory(
                prefix="forge-extract-", dir=scratch(root, dest)) as name:
            fcntl.flock(source_fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
            work = Path(name)
            supply = Supply(root, work)
            rules = {p.name: sha(p.read_bytes()) for p in sorted(Path(__file__).parent.glob("*.py"))}
            record.update(ruleFiles=rules, ruleVersion=1, mapSha256=MAP_SHA, inputs=supply.digests, supply=supply.audit,
                          versions=dict(python=sys.version.split()[0], PyYAML=version("PyYAML"),
                                        jsonschema=version("jsonschema"), syncExternal="1.1",
                                        **{tool: "1.0.0" for tool in TOOLS}))
            result = compute(supply, record["calls"])
            require(len(result) == 35 and len(record["calls"]) == 11, "incomplete registered extraction")
            compare(work, result, complete=True)
            record["outputs"] = result
            supply.verify()
            require(not (root / ".metamodel-migration").exists(), "project migration in progress")
            if check:
                compare(dest, result, complete=True)
                supply.verify()
                record["status"] = "PASS"
            else:
                publish(work, dest, result, record, supply.verify)
    except (OSError, ValueError, KeyError, TypeError, RuntimeError, Failure, tarfile.TarError, yaml.YAMLError,
            KeyboardInterrupt) as exc:
        record.update(status="FAIL", diagnostic=getattr(exc, "detail", str(exc) or type(exc).__name__))
    return record


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("--root", type=Path, default=Path.cwd())
    parser.add_argument("--dest", type=Path)
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    record = extract(args.root, args.dest or args.root, args.check)
    print(yaml.safe_dump(record, sort_keys=False, allow_unicode=True), end="")
    return int(record["status"] != "PASS")


if __name__ == "__main__":
    sys.exit(main())
