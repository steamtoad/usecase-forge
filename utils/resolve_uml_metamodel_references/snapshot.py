"""Hold all importer locks while reading and revalidating named byte streams."""

import fcntl
import os
import stat
from contextlib import ExitStack
from dataclasses import dataclass
from pathlib import Path

from utils.import_uml_metamodel import uml_manifest as manifest
from utils.import_uml_metamodel.uml_paths import directory, identity, read_file

from .common import Failure


class SourceFile:
    def __init__(self, base, name):
        self.base, self.name = base, name

    def __str__(self):
        return str(self.base.path / self.name)

    def is_file(self):
        try:
            return stat.S_ISREG(os.stat(self.name, dir_fd=self.base.fd).st_mode)
        except (FileNotFoundError, NotADirectoryError):
            return False

    def read_bytes(self):
        fd = os.open(self.name, os.O_RDONLY | os.O_NONBLOCK, dir_fd=self.base.fd)
        with os.fdopen(fd, "rb") as stream:
            if not stat.S_ISREG(os.fstat(fd).st_mode):
                raise ValueError(f"{self}: expected ordinary XML file")
            return stream.read()


@dataclass
class Source:
    path: Path
    fd: int

    def __truediv__(self, name):
        return SourceFile(self, name)

    def iterdir(self):
        return (self / name for name in os.listdir(self.fd))

    def __str__(self):
        return str(self.path)


@dataclass
class Pair:
    xml: Source
    yaml: Source


class Snapshot:
    def __init__(self, config, base, stack: ExitStack):
        self.sets = {}
        self.inputs = []
        self.documents = []
        self.yaml = {}
        self.manifests = {}
        seen, yaml_dirs = {}, {}
        for name, spec in sorted(config["sets"].items()):
            directories = []
            for key in ("xmlDir", "yamlDir"):
                path = base / spec[key]
                try:
                    fd = stack.enter_context(directory(path.resolve(strict=True)))
                    directories.append(Source(path, fd))
                except OSError as exc:
                    raise Failure(
                        "inputs", "INPUT_ERROR", exc, set=name, path=str(path)
                    ) from exc
            xml, yml = directories
            pair = identity(os.fstat(xml.fd)), identity(os.fstat(yml.fd))
            if pair in seen:
                other = seen[pair]
                raise Failure(
                    "config",
                    "DUPLICATE_SET",
                    f"{name} and {other} share {spec} / {config['sets'][other]}",
                    set=name,
                )
            seen[pair] = name
            self.sets[name] = Pair(xml, yml)
            yaml_dirs[pair[1]] = name, yml
        for _, (name, yml) in sorted(yaml_dirs.items()):
            try:
                fcntl.flock(yml.fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
            except OSError as exc:
                raise Failure(
                    "inputs", "INPUT_BUSY", exc, set=name, path=str(yml.path)
                ) from exc

    def paths(self):
        return [s.path for p in self.sets.values() for s in (p.xml, p.yaml)]

    def linked_inputs(self):
        # XML names follow the manifest validator's regular-file semantics.
        # A supplier's symlink can point outside the lexical input tree.
        files = []
        for pair in self.sets.values():
            for name in os.listdir(pair.xml.fd):
                if name.endswith(".xml") and (pair.xml.path / name).is_symlink():
                    files.append(pair.xml.path / name)
        return files

    def check_paths(self, stage):
        for name, p in self.sets.items():
            for source in (p.xml, p.yaml):
                try:
                    if identity(source.path.stat()) != identity(os.fstat(source.fd)):
                        raise ValueError("directory identity changed")
                except (ValueError, OSError) as exc:
                    raise Failure(
                        stage, "INPUT_CHANGED", exc, set=name, path=str(source.path)
                    ) from exc

    def check_manifests(self, stage):
        for name, data in self.manifests.items():
            source = self.sets[name].yaml
            try:
                if read_file(source.fd, ".import-manifest.json") != data:
                    raise ValueError("manifest bytes changed")
            except (OSError, ValueError) as exc:
                raise Failure(
                    stage,
                    "INPUT_CHANGED",
                    exc,
                    set=name,
                    path=str(source.path / ".import-manifest.json"),
                ) from exc

    def read(self):
        self.check_paths("inputs")
        for name, p in self.sets.items():
            path = p.yaml.path / ".import-manifest.json"
            try:
                data = read_file(p.yaml.fd, path.name)

                def keep(filename):
                    content = read_file(p.yaml.fd, filename)
                    self.yaml[name + "/" + filename] = content
                    return content

                rows = manifest.validate(data, p.xml, p.yaml.path, keep)["files"]
            except (OSError, ValueError, UnicodeError) as exc:
                raise Failure(
                    "inputs", "INVALID_INPUT", exc, set=name, path=str(path)
                ) from exc
            self.manifests[name] = data
            self.inputs.append({"set": name, "manifestSha256": manifest.sha(data)})
            self.documents.extend(
                {"document": name + "/" + r["yaml"], **r} for r in rows
            )
        self.check_manifests("inputs")
        self.check_paths("inputs")

    def verify(self):
        self.check_manifests("verification")
        for name, p in self.sets.items():
            try:
                manifest.validate(
                    self.manifests[name],
                    p.xml,
                    p.yaml.path,
                    lambda n: read_file(p.yaml.fd, n),
                )
            except (ValueError, OSError) as exc:
                raise Failure(
                    "verification", "INPUT_CHANGED", exc, set=name, path=str(p.xml.path)
                ) from exc
        self.check_manifests("verification")
        self.check_paths("verification")
