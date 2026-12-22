"""Publish only missing, fully verified files and commit the attempt receipt last."""
import fcntl
import json
import os
import tarfile
import tempfile
from pathlib import Path

import yaml

from utils.import_uml_metamodel.uml_manifest import sha
from utils.import_uml_metamodel.uml_paths import directory, read_file, same_directory

from .inputs import OUTPUTS, inventory, plain, require


def compare(dest, expected, *, complete):
    observed = {}
    for area in OUTPUTS:
        folder = plain(dest / area)
        if folder.exists():
            observed.update({str(p.relative_to(dest)): p for p in inventory(folder) if p.is_file()})
    missing = []
    for name in sorted(observed.keys() | expected.keys()):
        require(name in expected, f"unexpected output: {name}")
        if name not in observed:
            require(not complete, f"missing output: {name}")
            missing.append(name)
        else:
            require(sha(observed[name].read_bytes()) == expected[name], f"output differs: {name}")
    return missing


def put_new(folder, target, data):
    """Atomic no-clobber publication. Keep temporary names outside all output trees."""
    with directory(target.parent, create=True) as fd:
        with tempfile.NamedTemporaryFile(dir=folder) as temp:
            temp.write(data)
            temp.flush()
            os.fsync(temp.fileno())
            same_directory(target.parent, fd)
            try:
                os.link(temp.name, target.name, dst_dir_fd=fd)
            except FileExistsError:
                require(read_file(fd, target.name) == data, f"concurrent output differs: {target}")
            os.fsync(fd)


def publish(work, dest, results, record, recheck):
    with directory(dest, create=True) as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        same_directory(dest, lock)
        pending = compare(dest, results, complete=False)
        recheck()
        base = plain(dest / "build/verification/metamodel-extraction")
        attempt = base / record["attempt"]
        with directory(attempt, create=True):
            pass
        # A terminated process leaves an OPEN attempt. Readers require its PASS receipt.
        put_new(attempt, attempt / "started.yaml",
                yaml.safe_dump(dict(attempt=record["attempt"], status="OPEN")).encode())
        archive_id = sha(json.dumps(results, sort_keys=True).encode())
        archive = plain(base / "snapshots" / (archive_id + ".tar.gz"))
        if not archive.exists():
            with tempfile.NamedTemporaryFile(dir=attempt) as temp:
                with tarfile.open(fileobj=temp, mode="w:gz") as tar:
                    for name in sorted(results):
                        tar.add(work / name, arcname=name, recursive=False)
                temp.flush()
                put_new(attempt, archive, Path(temp.name).read_bytes())
        with tarfile.open(archive, "r:gz") as tar:
            checked = {}
            for entry in tar:
                require(entry.isfile() and entry.name in results and entry.name not in checked, entry.name)
                checked[entry.name] = sha(tar.extractfile(entry).read())
            require(checked == results, f"invalid recovery archive: {archive}")
        record["snapshot"] = str(archive.relative_to(dest))
        for name in pending:
            raw = (work / name).read_bytes()
            require(sha(raw) == results[name], f"staged file changed: {name}")
            put_new(attempt, dest / name, raw)
        compare(dest, results, complete=True)
        same_directory(dest, lock)
        recheck()
        record["status"] = "PASS"
        put_new(attempt, attempt / "receipt.yaml", yaml.safe_dump(record, sort_keys=False).encode())
