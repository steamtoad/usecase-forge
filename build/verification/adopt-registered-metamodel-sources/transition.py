"""One-time, resumable adoption of the verified development tree on POSIX.

All paths are explicit. Stage and parking must be on the project filesystem,
outside its managed roots. The manifest contains the two reviewed file maps.
"""
import argparse
import ctypes
import fcntl
import hashlib
import json
import os
import sys
from contextlib import ExitStack
from pathlib import Path

import yaml

# Withdraw the supply first. Expose it last, after all other roots are verified.
AREAS = ("external", "utils", "import", "test", "resolved", "inventory", "pyproject.toml")


def members(path):
    if path.is_symlink() or not (path.is_dir() or path.is_file()):
        raise ValueError(f"unexpected file type: {path}")
    if path.is_file():
        yield path
    else:
        for child in sorted(path.iterdir()):
            yield from members(child)


def inspect(root, area, expected):
    wanted = {k: v for k, v in expected.items() if k == area or k.startswith(area + "/")}
    found = {str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest()
             for p in members(root / area)}
    for name in sorted(found.keys() | wanted.keys()):
        if found.get(name) != wanted.get(name):
            raise ValueError(f"conflict: {root / name}")


def verify(root, expected):
    for area in AREAS:
        inspect(root, area, expected)


def sync_dir(path):
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def move(source, target):
    """Preserve even an empty directory or a late file at the destination."""
    libc = ctypes.CDLL(None, use_errno=True)
    a, b = os.fsencode(source), os.fsencode(target)
    if sys.platform == "darwin":
        rc = libc.renamex_np(a, b, 4)  # RENAME_EXCL
    else:
        rc = libc.renameat2(-100, a, -100, b, 1)  # RENAME_NOREPLACE
    if rc:
        raise OSError(ctypes.get_errno(), os.strerror(ctypes.get_errno()), str(target))
    sync_dir(source.parent)
    sync_dir(target.parent)


def lock(stack, path):
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
    stack.callback(os.close, fd)
    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)


def lock_tree(stack, path):
    lock(stack, path)
    if path.is_dir():
        for child in sorted(path.rglob("*")):
            if child.is_dir():
                lock(stack, child)


def run(root, stage, parked, manifest, restore=False, after_move=None):
    for folder in (stage, parked):
        if root.is_relative_to(folder) or any(folder.is_relative_to(root / area) for area in AREAS):
            raise ValueError(f"workspace intersects managed roots: {folder}")
    if stage.is_relative_to(parked) or parked.is_relative_to(stage):
        raise ValueError("incoming and parked trees overlap")
    marker = root / ".metamodel-migration"
    before, after = manifest["previous"], manifest["candidate"]
    binding = json.dumps(dict(stage=str(stage), parked=str(parked),
                              manifest=hashlib.sha256(json.dumps(manifest, sort_keys=True).encode()).hexdigest()),
                         sort_keys=True)
    with ExitStack() as stack:
        lock(stack, root)
        if marker.exists():
            if marker.read_text() != binding:
                raise ValueError(f"different pending transition: {marker}")
        else:
            current, wanted = (after, before) if restore else (before, after)
            try:
                verify(root, wanted)
                return "already restored" if restore else "already adopted"
            except (ValueError, FileNotFoundError):
                pass
            verify(root, current)
            incoming, outgoing = (parked, stage) if restore else (stage, parked)
            verify(incoming, wanted)
            outgoing.mkdir(parents=True, exist_ok=True)
            if any((outgoing / area).exists() for area in AREAS):
                raise ValueError(f"outgoing directory is occupied: {outgoing}")
            with marker.open("x") as stream:
                stream.write(binding)
                stream.flush()
                os.fsync(stream.fileno())
            sync_dir(root)

        # Lock the actual inodes used by independent importers and graph consumers.
        # Locks follow the directories across rename and are released on process death.
        for folder in (root, stage, parked):
            for area in AREAS:
                if (folder / area).exists():
                    lock_tree(stack, folder / area)

        def relocate(source, target, area):
            move(source / area, target / area)
            if after_move:
                after_move(area)

        if restore:
            # Remove installed groups before re-exposing any previous inputs.
            for area in AREAS:
                if (parked / area).exists() and (root / area).exists():
                    inspect(root, area, after)
                    relocate(root, stage, area)
            for area in reversed(AREAS):
                if (parked / area).exists():
                    if area == "external":
                        for installed in AREAS[1:]:
                            inspect(root, installed, before)
                    inspect(parked, area, before)
                    relocate(parked, root, area)
            verify(root, before)
            outcome = "restored"
        else:
            for area in AREAS:
                if not (parked / area).exists():
                    inspect(root, area, before)
                    relocate(root, parked, area)
            verify(parked, before)
            for area in reversed(AREAS):
                if area == "external":
                    for installed in AREAS[1:]:
                        inspect(root, installed, after)
                    verify(parked, before)
                if (stage / area).exists():
                    inspect(stage, area, after)
                    relocate(stage, root, area)
                inspect(root, area, after)
            verify(root, after)
            verify(parked, before)
            outcome = "adopted"
        marker.unlink()
        sync_dir(root)
        return outcome


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("root", "stage", "parked", "manifest"):
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument("--restore", action="store_true")
    args = parser.parse_args()
    print(run(args.root.resolve(), args.stage.resolve(), args.parked.resolve(),
              yaml.safe_load(args.manifest.read_bytes()), args.restore))
