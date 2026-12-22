"""Path selection, fd-relative writes, and ownership of temporary files (POSIX)."""
import contextlib
import ctypes
import errno
import fcntl
import os
import stat
import sys
import uuid
from pathlib import Path

DEFAULT_INPUT = Path("external/omg/uml/2.5.1/metamodel")
DEFAULT_OUTPUT = Path("import/omg/uml/2.5.1/metamodel")
PROJECT = Path(__file__).resolve().parents[2]
MANIFEST = ".import-manifest.json"
WORK = ".import-work"
DIR = os.O_DIRECTORY | os.O_RDONLY | os.O_NOFOLLOW
READ = os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW


def folders(input_dir, output_dir):
    defaults = DEFAULT_INPUT, DEFAULT_OUTPUT
    roots = [p.parts[0] for p in defaults]
    supplied = [Path(p).absolute() if p is not None else None for p in (input_dir, output_dir)]
    if not any(supplied):
        return tuple(PROJECT / p for p in defaults)
    normal = [Path(os.path.normpath(p)) if p else None for p in supplied]

    def pivot(i):
        start = len(PROJECT.parts) if normal[i].is_relative_to(PROJECT) else 0
        try:
            return normal[i].parts.index(roots[i], start)
        except ValueError:
            raise ValueError(f"{supplied[i]}: missing path component {roots[i]}") from None

    if all(supplied):
        a, b = [p.parts for p in normal]
        differences = [i for i, (x, y) in enumerate(zip(a, b)) if x != y]
        if len(a) == len(b) and len(differences) == 1:
            i = differences[0]
            if (a[i], b[i]) == tuple(roots) and all(
                    k >= len(PROJECT.parts) or not p.is_relative_to(PROJECT)
                    for p, k in zip(normal, (i, i))):
                return tuple(supplied)
        if a[pivot(0)+1:] != b[pivot(1)+1:]:
            raise ValueError(f"mismatched mirror paths: {supplied[0]} and {supplied[1]}")
    else:
        i = int(supplied[0] is None)
        pos = pivot(i)
        parts = list(supplied[i].parts)
        surviving = []
        for j, part in enumerate(parts):
            if part == "..":
                if len(surviving) > 1:
                    surviving.pop()
            else:
                surviving.append(j)
        parts[surviving[pos]] = roots[1-i]
        supplied[1-i] = Path(*parts)
    return tuple(supplied)


def identity(st):
    return st.st_dev, st.st_ino


def outside(path, source):
    src = identity(source.stat())
    for p in (path, *path.parents):
        if p.exists() and identity(p.stat()) == src:
            raise ValueError(f"{path}: write inside input {source}")


def writable(path, operation):
    # access(2) alone cannot describe path-specific macOS sandbox policies.
    if sys.platform == "darwin":
        # sandbox_check takes a vnode path and returns a denial for missing
        # names even in a writable directory. Creation is checked on the
        # closest existing directory; mkdirat/openat enforce the actual write.
        existing = path
        while not existing.exists():
            existing = existing.parent
        check = ctypes.CDLL(None).sandbox_check
        check.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int]
        if check(os.getpid(), operation.encode(), 1, os.fsencode(existing)) != 0:
            raise PermissionError(f"{path}: {operation} denied by sandbox at {existing}")
    if path.exists():
        flags = getattr(path.stat(), "st_flags", 0)
        if flags & (stat.UF_IMMUTABLE | stat.UF_APPEND | stat.SF_IMMUTABLE | stat.SF_APPEND):
            raise PermissionError(f"{path}: immutable or append-only")
        mode = os.W_OK | (os.X_OK if path.is_dir() else 0)
        if not os.access(path, mode):
            raise PermissionError(f"{path}: no write access")


def inspect_service(path, source, directory=False):
    if path.is_symlink():
        raise ValueError(f"{path}: redirected service path to {path.resolve()}")
    outside(path.resolve(), source)
    if path.exists():
        st = path.stat()
        if directory and not stat.S_ISDIR(st.st_mode):
            raise ValueError(f"{path}: expected directory")
        if not directory and (not stat.S_ISREG(st.st_mode) or st.st_nlink != 1):
            raise ValueError(f"{path}: expected a private regular file")
    writable(path, "file-write-create")
    if path.exists():
        writable(path, "file-write-unlink" if not directory else "file-write-data")


def preflight(source, output):
    if not source.is_dir():
        raise ValueError(f"{source}: input directory missing")
    outside(output, source)
    for path in (output, *output.parents):
        if path.exists():
            if not path.is_dir():
                raise NotADirectoryError(str(path))
            writable(path, "file-write-data")
            break
        writable(path, "file-write-create")
    inspect_service(output / WORK, source, directory=True)
    inspect_service(output / MANIFEST, source)


@contextlib.contextmanager
def directory(path, create=False):
    """Walk canonical components with openat(O_NOFOLLOW), including mkdirat."""
    fd = os.open("/", DIR)
    try:
        for part in path.parts[1:]:
            try:
                new = os.open(part, DIR, dir_fd=fd)
            except FileNotFoundError:
                if not create:
                    raise
                try:
                    os.mkdir(part, dir_fd=fd)
                except FileExistsError:
                    pass
                new = os.open(part, DIR, dir_fd=fd)
            os.close(fd)
            fd = new
        yield fd
    finally:
        os.close(fd)


def same_directory(path, fd):
    if identity(path.stat()) != identity(os.fstat(fd)):
        raise ValueError(f"{path}: directory changed")


def read_file(fd, name):
    file = os.open(name, READ, dir_fd=fd)
    with os.fdopen(file, "rb") as stream:
        if not stat.S_ISREG(os.fstat(file).st_mode):
            raise ValueError(f"{name}: expected regular file")
        return stream.read()


class Stage:
    def __init__(self, path, parent, fd):
        self.path, self.parent, self.fd = path, parent, fd
        self.owned = {}

    def write(self, name, data):
        fd = os.open(name, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600, dir_fd=self.fd)
        with os.fdopen(fd, "wb") as stream:
            self.owned[name] = identity(os.fstat(fd))
            stream.write(data)

    def check(self, name):
        if identity(os.stat(name, dir_fd=self.fd, follow_symlinks=False)) != self.owned[name]:
            raise ValueError(f"{self.path / name}: staged file changed")

    def cleanup(self):
        same_directory(self.path, self.fd)
        for name in self.owned:
            try:
                self.check(name)
            except FileNotFoundError:
                continue
            os.unlink(name, dir_fd=self.fd)
        os.rmdir(self.path.name, dir_fd=self.parent)


@contextlib.contextmanager
def staging(output, out):
    # Run directories are private. Never reuse or recursively clear stale runs.
    created = False
    try:
        os.mkdir(WORK, 0o700, dir_fd=out)
        created = True
    except FileExistsError:
        pass
    base = os.open(WORK, DIR, dir_fd=out)
    try:
        name = uuid.uuid4().hex
        os.mkdir(name, 0o700, dir_fd=base)
        fd = os.open(name, DIR, dir_fd=base)
        stage = Stage(output / WORK / name, base, fd)
        try:
            yield stage
        finally:
            primary = sys.exc_info()[1]
            try:
                stage.cleanup()
            except (OSError, ValueError) as exc:
                raise ValueError(f"{primary or 'cleanup'}; cleanup {stage.path}: {exc}") from exc
            finally:
                os.close(fd)
    finally:
        try:
            if created:
                same_directory(output / WORK, base)
                try:
                    os.rmdir(WORK, dir_fd=out)
                except OSError as exc:
                    if exc.errno != errno.ENOTEMPTY:
                        raise
        finally:
            os.close(base)


def lock(output, fd):
    same_directory(output, fd)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError as exc:
        raise OSError(f"{output}: cannot lock output directory: {exc}") from exc

