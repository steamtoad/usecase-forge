"""Pin one local supply and copy exactly the verified bytes into a private workspace."""
import os
import stat
from pathlib import Path

from utils.import_uml_metamodel.uml_manifest import sha
from utils.sync_external.sync_external import Catalog

MAP_SHA = "559d19f05121cfa90e59365e92152390c5d251f125fff4931dd55ff4c3e7a2d0"
CONFIG = Path("utils/resolve_uml_metamodel_references/uml-2.5.1.yaml")
CONFIG_SHA = "4a00963345ee5d87ae97dac12412a395e27bc83074216cabdca5b27749033ece"
OUTPUTS = ("import", "resolved", "inventory")


def require(ok, message):
    if not ok:
        raise ValueError(str(message))


def plain(path):
    """Reject symlinks in existing components, including dangling links."""
    path = Path(path).absolute()
    for part in (*reversed(path.parents), path):
        require(not part.is_symlink(), f"symbolic link: {part}")
    return path.resolve()


def paths(root, dest):
    root, dest = plain(root), plain(dest)
    require(root.is_dir(), f"missing project: {root}")
    protected = ("external", "utils", "test", "openspec", ".git", "build", *OUTPUTS)
    if root != dest:
        require(not root.is_relative_to(dest), f"destination contains project: {dest}")
        for name in protected:
            require(not dest.is_relative_to(root / name), f"protected destination: {dest}")
    for name in (*OUTPUTS, "build/verification/metamodel-extraction"):
        plain(dest / name)
    return root, dest


def stamp(path):
    s = path.lstat()
    require(stat.S_ISREG(s.st_mode) or stat.S_ISDIR(s.st_mode), f"unexpected file type: {path}")
    return (s.st_dev, s.st_ino, s.st_mode, s.st_size, s.st_ctime_ns, s.st_mtime_ns)


def inventory(folder):
    plain(folder)
    entries = {folder: stamp(folder)}
    def visit(parent):
        for p in parent.iterdir():
            entries[p] = stamp(p)
            if stat.S_ISDIR(entries[p][2]):
                visit(p)
    visit(folder)
    return entries


class Supply:
    def __init__(self, root, work):
        self.root, self.work = root, work
        self.external = root / "external"
        self.original = self.state(root)
        self.digests = {}
        for src, identity in self.original.items():
            if stat.S_ISDIR(identity[2]):
                continue
            name = src.relative_to(root)
            fd = os.open(src, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
            with os.fdopen(fd, "rb") as stream:
                require(stat.S_ISREG(os.fstat(fd).st_mode), f"non-regular input: {src}")
                data = stream.read()
            require(stamp(src) == identity, f"input changed during read: {src}")
            dst = work / name
            dst.parent.mkdir(parents=True, exist_ok=True)
            dst.write_bytes(data)
            dst.chmod(0o400)
            self.digests[str(name)] = sha(data)
        require(self.digests.get("external/sources.yaml") == MAP_SHA, "external/sources.yaml: unapproved map")
        require(self.digests[str(CONFIG)] == CONFIG_SHA, f"{CONFIG}: unapproved configuration")
        folder = work / "external"
        cat = Catalog(folder / "sources.yaml")
        expected = {"sources.yaml": MAP_SHA}
        self.groups = {}
        for name, row in (cat.files | cat.docs).items():
            expected[name] = row["sha256"]
            if name.endswith(".xml"):
                group = row["set"]
                require(str(Path(name).parent) == group == row["importDir"], f"{name}: importDir/set")
                self.groups.setdefault(group, []).append(Path(name).name)
        actual = {k[9:]: v for k, v in self.digests.items() if k.startswith("external/")}
        for name in sorted(actual.keys() | expected.keys()):
            require(actual.get(name) == expected.get(name), f"external/{name}: missing, extra or changed resource")
        for names in self.groups.values():
            names.sort()
        self.audit = cat.audit(folder, cat.closure(cat.data["roots"]))
        for p in sorted(folder.rglob("*"), reverse=True):
            if p.is_dir():
                p.chmod(0o500)
        folder.chmod(0o500)
        self.private = self.state(work)
        for name, digest in self.digests.items():
            require(sha((work / name).read_bytes()) == digest, f"snapshot bytes changed: {name}")
        self.verify()

    @staticmethod
    def state(root):
        config = plain(root / CONFIG)
        return inventory(root / "external") | {config: stamp(config)}

    def verify(self):
        require(not (self.root / ".metamodel-migration").exists(), "project migration in progress")
        for root, expected in ((self.root, self.original), (self.work, self.private)):
            actual = self.state(root)
            for name in expected.keys() | actual.keys():
                require(expected.get(name) == actual.get(name), f"input changed: {name}")
