"""Publish five catalogs and install their digest-bearing statistics last."""

import fcntl
import os
import stat
import sysconfig
import uuid
from pathlib import Path

import yaml

from utils.import_uml_metamodel.uml_manifest import sha
from utils.import_uml_metamodel.uml_paths import (
    DIR,
    Stage,
    directory,
    identity,
    outside,
    read_file,
    same_directory,
    writable,
)
from utils.resolve_uml_metamodel_references.common import Dumper, Failure, read_yaml
from utils.resolve_uml_metamodel_references.publication import fd_path

from .catalogs import SECTIONS
from .inputs import equal
from .verification import mismatch

DATA = (*SECTIONS, "examples")
NAMES = tuple(s + ".yaml" for s in (*DATA, "statistics"))
VERSION = "1.0.0"


def installation():
    here = Path(__file__).resolve()
    if here.is_relative_to(Path(sysconfig.get_path("purelib")).resolve()):
        return Path(sysconfig.get_path("data")).resolve()
    return here.parents[2]


def mirror(graph, root):
    local = graph.is_relative_to(root / "resolved")
    parts = list((graph.relative_to(root) if local else graph).parts)
    if "resolved" not in parts:
        raise ValueError(f"{graph}: missing resolved path component")
    parts[parts.index("resolved")] = "inventory"
    return root / Path(*parts) if local else Path(*parts)


class Output:
    def __init__(self, path, inputs, channels, stack):
        self.requested = path
        self.folder = path.resolve()
        self.inputs = inputs
        self.channels = channels
        self.inspect()
        channels.roots = inputs.roots
        channels.files = [*inputs.files, *(self.folder / n for n in NAMES)]
        channels.known = True
        self.check_channels()
        self.fd = stack.enter_context(directory(self.folder, create=True))
        self.folder = fd_path(self.fd).resolve(strict=True)
        same_directory(path, self.fd)
        try:
            fcntl.flock(self.fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise Failure(
                "publication", "OUTPUT_BUSY", exc, path=str(self.folder)
            ) from exc
        self.inspect()

    def check_channels(self):
        for fd in (1, 2):
            if not self.channels.safe(fd):
                raise Failure("report", "UNSAFE_CHANNEL", f"unsafe output channel {fd}")

    def inspect(self):
        if self.requested.resolve() != self.folder:
            raise ValueError(f"{self.requested}: destination changed")
        if hasattr(self, "fd"):
            same_directory(self.requested, self.fd)
        for root in self.inputs.roots:
            physical = root.resolve(strict=True)
            outside(self.folder, physical)
            if physical.is_relative_to(self.folder):
                raise ValueError(f"{self.folder}: overlaps {root}")
        for p in (self.folder, *self.folder.parents):
            if p.is_symlink() or p.exists():
                if not p.is_dir():
                    raise ValueError(f"{p}: expected directory")
                break
        for name in NAMES:
            path = self.folder / name
            if path.is_symlink() or path in (p.resolve() for p in self.inputs.files):
                raise ValueError(f"{path}: protected destination")
            if path.exists():
                st = path.lstat()
                if (
                    not stat.S_ISREG(st.st_mode)
                    or st.st_nlink != 1
                    or identity(st) in self.inputs.file_ids.values()
                ):
                    raise ValueError(f"{path}: expected an independent regular file")
                writable(path, "file-write-unlink")
        if self.folder.exists():
            writable(self.folder, "file-write-data")

    def current(self, name):
        try:
            return read_file(self.fd, name)
        except FileNotFoundError:
            return None

    def confirm_files(self, names, expected, stage):
        try:
            same_directory(self.requested, self.fd)
        except (ValueError, OSError) as exc:
            raise Failure(
                stage, "OUTPUT_MISMATCH", exc, path=str(self.requested)
            ) from exc
        for name in names:
            try:
                st = os.stat(name, dir_fd=self.fd, follow_symlinks=False)
                if (
                    not stat.S_ISREG(st.st_mode)
                    or st.st_nlink != 1
                    or self.current(name) != expected[name]
                ):
                    raise ValueError("published file differs")
            except (ValueError, OSError) as exc:
                raise Failure(
                    stage, "OUTPUT_MISMATCH", str(exc), path=str(self.folder / name)
                ) from exc

    def publish(self, result, audit, header):
        self.inspect()
        self.check_channels()
        prefix = ".inventory-" + uuid.uuid4().hex
        os.mkdir(prefix, 0o700, dir_fd=self.fd)
        fd = os.open(prefix, DIR, dir_fd=self.fd)
        work = Stage(self.folder / prefix, self.fd, fd)
        try:
            files = prepare(result, audit, header, self.inputs.graph, work, fd)
            self.inputs.verify("publication")
            self.inspect()
            self.check_channels()
            if any(self.current(n) != b for n, b in files.items()):
                if self.current(NAMES[-1]) is not None:
                    os.unlink(NAMES[-1], dir_fd=self.fd)
                for name in NAMES[:-1]:
                    self.place(name, work, files[name])
                self.confirm_files(NAMES[:-1], files, "publication")
                self.inputs.verify("publication")
                self.place(NAMES[-1], work, files[NAMES[-1]])
        finally:
            try:
                work.cleanup()
            finally:
                os.close(fd)
        self.confirm_files(NAMES, files, "confirmation")
        self.inputs.verify("confirmation")
        return sha(files[NAMES[-1]])

    def place(self, name, work, expected):
        self.inspect()
        work.check(name)
        if read_file(work.fd, name) != expected:
            mismatch("staged bytes changed", path=str(work.path / name))
        os.replace(name, name, src_dir_fd=work.fd, dst_dir_fd=self.fd)
        del work.owned[name]


class PlainDumper(Dumper):
    def ignore_aliases(self, data):
        return True


def encode(obj):
    return yaml.dump(
        obj,
        Dumper=PlainDumper,
        encoding="utf-8",
        allow_unicode=True,
        line_break="\n",
        sort_keys=False,
        width=120,
    )


def prepare(result, audit, header, graph, work, fd):
    checked, files = {}, {}
    for section, name in zip((*DATA, "statistics"), NAMES):
        if section == "statistics":
            expected = {
                **header,
                **{k: graph[k] for k in ("configSha256", "inputs", "documents")},
                **result[section],
                "files": {n: sha(b) for n, b in files.items()},
            }
        else:
            expected = {**header, section: result[section]}
        data = encode(expected)
        work.write(name, data)
        staged = read_file(fd, name)
        try:
            parsed = read_yaml(staged)
            if staged != data or not equal(parsed, expected):
                mismatch("staged document differs", path=str(work.path / name))
        except (ValueError, TypeError, RecursionError, yaml.YAMLError) as exc:
            mismatch(str(exc), path=str(work.path / name))
        files[name] = staged
        checked[section] = parsed if section == "statistics" else parsed[section]
    if not equal(audit.verify(checked), checked["statistics"]["coverage"]):
        mismatch("coverage differs")
    return files
