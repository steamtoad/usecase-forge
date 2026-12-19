"""Confine writes to the selected physical directory and confirm the installed bytes."""

import fcntl
import os
import stat
import sys
import uuid
from pathlib import Path

from utils.import_uml_metamodel.uml_paths import (
    directory,
    identity,
    outside,
    read_file,
    same_directory,
)

from .common import Failure

NAME = "references.yaml"


def fd_path(fd):
    if sys.platform == "darwin":
        data = fcntl.fcntl(fd, fcntl.F_GETPATH, bytes(1024))
        return Path(os.fsdecode(data.split(b"\0", 1)[0]))
    return Path(os.readlink(f"/proc/self/fd/{fd}"))


class Channels:
    def __init__(self):
        self.known = False
        self.roots = []
        self.files = []

    def safe(self, fd):
        try:
            st = os.fstat(fd)
            if (
                stat.S_ISFIFO(st.st_mode)
                or stat.S_ISSOCK(st.st_mode)
                or stat.S_ISCHR(st.st_mode)
            ):
                return True
            if not self.known or not stat.S_ISREG(st.st_mode) or st.st_nlink != 1:
                return False
            path = fd_path(fd).resolve(strict=True)
            if identity(path.stat()) != identity(st):
                return False
            for root in self.roots:
                outside(path, root.resolve(strict=True))
            for file in self.files:
                if file.exists() and identity(file.stat()) == identity(st):
                    return False
            return True
        except (ValueError, OSError, RuntimeError):
            return False

    def check(self):
        if not self.safe(1):
            raise Failure(
                "report", "UNSAFE_CHANNEL", "stdout destination is unsafe or unverified"
            )


def inspect_file(folder, config_path):
    path = folder / NAME
    if path == config_path or path.is_symlink():
        raise ValueError(f"{path}: unsafe destination")
    if path.exists():
        st = path.lstat()
        if (
            not stat.S_ISREG(st.st_mode)
            or st.st_nlink != 1
            or identity(st) == identity(config_path.stat())
        ):
            raise ValueError(f"{path}: expected an independent ordinary file")


class Output:
    def __init__(self, path, config_path, snap, channels, stack):
        self.requested = path
        self.folder = path.resolve()
        self.path = self.folder / NAME
        self.config_path = config_path
        self.snap = snap
        self.linked_inputs = snap.linked_inputs()
        self.check_location()
        channels.roots = snap.paths()
        channels.files = [config_path, self.path, *self.linked_inputs]
        channels.known = True
        channels.check()
        self.fd = stack.enter_context(directory(self.folder, create=True))
        # F_GETPATH and procfs recover the directory's physical spelling,
        # including the registered case on case-insensitive volumes.
        if sys.platform in ("darwin", "linux"):
            canonical = fd_path(self.fd).resolve(strict=True)
            same_directory(canonical, self.fd)
            self.folder = canonical
            self.path = canonical / NAME
            channels.files.append(self.path)
        self.check()
        fcntl.flock(self.fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        self.check()

    def check_location(self):
        for root in self.snap.paths():
            outside(self.folder, root.resolve(strict=True))
        if hasattr(self, "fd"):
            same_directory(self.requested, self.fd)
        elif self.requested.resolve() != self.folder:
            raise ValueError(f"{self.requested}: destination changed")
        inspect_file(self.folder, self.config_path)
        if any(source.resolve() == self.path for source in self.linked_inputs):
            raise ValueError(f"{self.path}: destination is the target of an input link")

    def check(self):
        self.check_location()
        same_directory(self.folder, self.fd)

    def current(self):
        try:
            return read_file(self.fd, NAME)
        except FileNotFoundError:
            return None

    def publish(self, data, verify, recheck):
        stage = "publication"
        name = ".references-" + uuid.uuid4().hex + ".tmp"
        fd = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600, dir_fd=self.fd)
        own = identity(os.fstat(fd))
        try:
            with os.fdopen(fd, "wb") as stream:
                stream.write(data)
                stream.flush()
                os.fsync(stream.fileno())
            stage = "verification"
            candidate = read_file(self.fd, name)
            verify(candidate)
            if candidate != data:
                raise Failure(
                    stage,
                    "OUTPUT_MISMATCH",
                    "prepared file bytes changed",
                    path=str(self.folder / name),
                )
            replace = self.current() != candidate
            recheck()
            self.check()
            if (
                identity(os.stat(name, dir_fd=self.fd, follow_symlinks=False)) != own
                or read_file(self.fd, name) != candidate
            ):
                raise Failure(
                    stage,
                    "OUTPUT_MISMATCH",
                    "staged graph changed",
                    path=str(self.folder / name),
                )
            if replace:
                stage = "publication"
                os.replace(name, NAME, src_dir_fd=self.fd, dst_dir_fd=self.fd)
                own = None
            stage = "confirmation"
            self.check()
            if self.current() != candidate:
                raise Failure(
                    stage,
                    "OUTPUT_MISMATCH",
                    "published graph differs",
                    path=str(self.path),
                )
            return candidate
        except KeyboardInterrupt as exc:
            raise Failure(
                stage, "INTERRUPTED", "interrupted", path=str(self.path)
            ) from exc
        except (OSError, ValueError) as exc:
            raise Failure(stage, "OUTPUT_ERROR", exc, path=str(self.path)) from exc
        finally:
            if own is not None:
                try:
                    if (
                        identity(os.stat(name, dir_fd=self.fd, follow_symlinks=False))
                        == own
                    ):
                        os.unlink(name, dir_fd=self.fd)
                except FileNotFoundError:
                    pass
