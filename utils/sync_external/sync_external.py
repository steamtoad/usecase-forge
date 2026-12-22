#!/usr/bin/env python3
"""Materialize a versioned UseCase Forge supply. Python >= 3.10, PyYAML."""
import argparse
import collections
import contextlib
import ctypes
import fcntl
import hashlib
import http.client
import os
from pathlib import Path
import re
import shutil
import stat
import platform
import sys
import tempfile
import time
from urllib import error, parse, request
import xml.etree.ElementTree as ET

import yaml


DEFAULT_DEST = Path(__file__).resolve().parents[2] / "external"
MAP = "sources.yaml"
VERSION = "1.1"
FIELDS = {"href", "schemaLocation", "eClassifier", "eType", "eSuperTypes"}
MAX_FILE = 64 * 1024 * 1024


class Failure(ValueError):
    pass


def require(ok, message):
    if not ok:
        raise Failure(message)


def sha(data):
    return hashlib.sha256(data).hexdigest()


class UniqueLoader(yaml.SafeLoader):
    def construct_mapping(self, node, deep=False):
        keys = [self.construct_object(k, deep=deep) for k, _ in node.value]
        require(all(isinstance(k, str) and k for k in keys), "Expected text keys")
        require(len(keys) == len(set(keys)), f"Duplicate YAML key near {node.start_mark}")
        return super().construct_mapping(node, deep=deep)


def relative(name):
    require(isinstance(name, str) and not re.search(r'[\\:\x00-\x1f]', name)
            and all(p not in ("", ".", "..", ".git") for p in name.lower().split("/")),
            f"Unsafe relative path: {name}")
    return name


def https(url):
    u = parse.urlsplit(url)
    require(u.scheme == "https" and u.hostname and u.username is None and u.password is None
            and not u.fragment and not re.search(r'[\s\\]', url), f"Invalid HTTPS URL: {url}")
    return url


def validate_pin(path, info):
    require(re.fullmatch("[0-9a-f]{64}", info["sha256"]) and
            type(info["bytes"]) is int and 0 < info["bytes"] <= MAX_FILE, f"Bad pin: {path}")


def check(data, info, where):
    digest = sha(data)
    require(len(data) == info["bytes"] and digest == info["sha256"],
            f"{where}: expected {info['bytes']} B / {info['sha256']}, "
            f"got {len(data)} B / {digest}")
    return data


def local(root, path):
    f = root
    for part in relative(path).split("/"):
        f = f / part
        require(not f.is_symlink(), f"Symlink: {f}")
    require(f.is_file() and f.stat().st_size <= MAX_FILE, f"Missing or invalid file: {f}")
    return f.read_bytes()


class Catalog:
    def __init__(self, path):
        self.path = path
        self.raw = local(path.parent, path.name)
        d = self.data = yaml.load(self.raw, Loader=UniqueLoader)
        require(d["formatVersion"] == 3 and d["pathBase"] == "external", "Expected sources v3")
        self.files, self.docs = d["files"], d["localFiles"]
        self.paths, self.neighbors, self.relative = {}, {}, {}
        reserved = {MAP.casefold()}
        for name, row in [*self.files.items(), *self.docs.items()]:
            require(relative(name).casefold() not in reserved, f"Duplicate destination: {name}")
            reserved.add(name.casefold())
            validate_pin(name, row)
        for name in reserved:
            require(not any(str(p) in reserved for p in Path(name).parents),
                    f"File/directory collision: {name}")
        for name in self.docs:
            require(name.endswith(".md"), f"Invalid local documentation path: {name}")
        for name, row in self.files.items():
            key = row["id"]
            require(re.fullmatch(r"[a-z0-9][a-z0-9.-]*", key) and key not in self.paths,
                    f"Invalid or duplicate resource id: {key}")
            self.paths[key] = name
            project = d["projects"][row["project"]]
            require(name.startswith(row["project"] + "/") and project["version"]
                    and row["revision"] and row["revision"] == project["revision"],
                    f"{key}: project or revision mismatch")
            require(row["role"] and row["format"] and row["upstreamPath"]
                    and isinstance(row["requires"], list), f"{key}: metadata")
            https(row["source"])
            https(row["download"])
            if "commit" in project:
                commit = project["commit"]
                prefix = project["repository"].replace("https://github.com/", "https://raw.githubusercontent.com/")
                require(commit == row["revision"] and re.fullmatch("[0-9a-f]{40}", commit) and
                        row["download"] == f"{prefix}/{commit}/{row['upstreamPath']}",
                        f"{key}: unpinned Git source")
            if "snapshotUrl" in row:
                https(row["snapshotUrl"])
            if "legacyPath" in row:
                relative(row["legacyPath"])
            if name.endswith(".xml"):
                pair = (row["set"], row["originalName"])
                require(row["set"] == row["importDir"] == str(Path(name).parent)
                        and pair not in self.relative and "authoringTool" in row,
                        f"{key}: ambiguous or invalid set/name {pair}")
                self.relative[pair] = name
            else:
                require(row["role"] in ("notice", "license") and not row["requires"],
                        f"{key}: expected accompanying document")
        for uri, name in d["resources"].items():
            require(name in self.files and name.endswith(".xml"), f"{uri}: missing {name}")
        for alias, uri in d["aliases"].items():
            require(alias not in d["resources"] and uri in d["resources"],
                    f"{alias}: ambiguous or missing target {uri}")
        for alias, allowed in d["onlyIds"].items():
            require(alias in d["aliases"] and isinstance(allowed, list) and allowed,
                    f"Invalid fragment restriction: {alias}")
        for key, name in self.paths.items():
            row = self.files[name]
            targets = []
            for edge in row["requires"]:
                dep = edge["id"]
                require(dep in self.paths and self.paths[dep].endswith(".xml")
                        and dep not in targets and type(edge["positions"]) is int
                        and edge["positions"] > 0, f"{key} -> {dep}: invalid dependency")
                require(edge["revision"] == self.files[self.paths[dep]]["revision"],
                        f"{key} -> {dep}: expected revision {edge['revision']}")
                targets.append(dep)
            if name.endswith(".xml"):
                project = d["projects"][row["project"]]
                for dep in project["companions"]:
                    require(dep in self.paths and not self.paths[dep].endswith(".xml")
                            and self.files[self.paths[dep]]["project"] == row["project"],
                            f"{key}: invalid companion {dep}")
                    targets.append(dep)
                link = project["license"]
                if link.startswith("https://"):
                    https(link)
                else:
                    require(link in {self.paths[k] for k in targets}, f"{key}: missing license")
            self.neighbors[key] = targets
        require(set(self.closure(d["roots"])) == set(self.paths),
                "Unreachable resources in the full supply")

    def closure(self, roots):
        # Cycles in UML/Ecore are valid. Fetch documents once, link after traversal.
        require(isinstance(roots, list) and roots, "Empty root selection")
        todo = collections.deque((key, [key]) for key in roots)
        chains = {}
        while todo:
            key, chain = todo.popleft()
            require(key in self.paths, f"Unknown resource: {key}")
            if key not in chains:
                chains[key] = chain
                todo.extend((dep, chain + [dep]) for dep in self.neighbors[key])
        return chains

    def audit(self, root, selection):
        """Check downloaded bytes and direct inter-document edges, not UML semantics."""
        trees, ids = {}, {}
        for key, chain in selection.items():
            name = self.paths[key]
            row = self.files[name]
            try:
                raw = check(local(root, name), row, name)
            except (OSError, Failure) as exc:
                raise Failure(f"{' -> '.join(chain)}: {exc}") from exc
            if name.endswith(".xml"):
                require(b"<!DOCTYPE" not in raw, f"Unsupported DTD: {name}")
                tree = trees[name] = ET.fromstring(raw)
                ids[name] = collections.Counter(v for n in tree.iter() for a, v in n.items()
                                                if a.endswith('}id') and 'XMI' in a)
        edges = positions = 0
        for name, tree in trees.items():
            row = self.files[name]
            actual = collections.Counter()
            for node in tree.iter():
                for field, raw in node.items():
                    if field.split("}")[-1] not in FIELDS:
                        continue
                    if field.split("}")[-1] == "href":
                        require("#" in raw, f"Unsupported href in {name}: {raw}")
                    for token in raw.split():
                        uri, sep, frag = token.partition("#")
                        if not sep or not uri:
                            continue
                        label = f"{row['id']} -> {token}"
                        if uri in self.data["onlyIds"]:
                            require(frag in self.data["onlyIds"][uri], f"Forbidden alias: {label}")
                        logical = self.data["aliases"].get(uri, uri)
                        dest = self.data["resources"].get(logical)
                        sibling = self.relative.get((row["set"], logical))
                        require(not (dest and sibling and dest != sibling),
                                f"Ambiguous URI: {label}: {dest} / {sibling}")
                        dest = dest or sibling
                        require(dest in trees, f"Unknown or undeclared dependency: {label}")
                        element = trees[dest]
                        if frag == "/":
                            require(element.tag.endswith("}EPackage"), label)
                        elif frag.startswith("//"):
                            for part in frag[2:].split("/"):
                                matches = [child for child in element if child.get("name") == part]
                                require(len(matches) == 1, f"Unresolved or ambiguous path: {label}")
                                element = matches[0]
                        else:
                            require(ids[dest][frag] == 1, f"Unresolved or ambiguous ID: {label}")
                        actual[self.files[dest]["id"]] += 1
            expected = {e["id"]: e["positions"] for e in row["requires"]}
            require(dict(actual) == expected, f"{name}: declared {expected}, found {dict(actual)}")
            edges += len(actual)
            positions += sum(actual.values())
        return dict(xml=len(trees), sets=len({self.files[n]["set"] for n in trees}),
                    companions=len(selection) - len(trees), edges=edges, positions=positions)



class SecureRedirect(request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return super().redirect_request(req, fp, code, msg, headers, https(newurl))


def download(url, timeout):
    opener = request.build_opener(SecureRedirect())
    req = request.Request(https(url), headers={"User-Agent": f"UseCase-Forge/sync-external-{VERSION}"})
    for attempt in range(3):
        try:
            with opener.open(req, timeout=timeout) as response:
                https(response.geturl())
                require(response.status == 200, f"HTTP {response.status}: {url}")
                return response.read(MAX_FILE + 1)
        except error.HTTPError as exc:
            if attempt == 2 or exc.code not in (408, 429, 500, 502, 503, 504):
                raise
        except (error.URLError, TimeoutError, http.client.IncompleteRead):
            if attempt == 2:
                raise
        time.sleep(2**attempt)


def fetch(name, row, args):
    if args.seed and "legacyPath" in row:
        return local(args.seed, row["legacyPath"])
    if args.mirror:
        return local(args.mirror, name)
    url = row.get("snapshotUrl", row["download"]) if args.omg_snapshot else row["download"]
    return download(url, args.timeout)


def inventory(dest, cat):
    """Fingerprint a real, local supply directory. Never follow links or erase extras."""
    require(not dest.is_symlink(), f"Symlink destination: {dest}")
    if not dest.exists():
        return None
    require(dest.is_dir(), f"Not a directory: {dest}")
    snapshot = {}
    for p in dest.rglob("*"):
        mode = p.lstat().st_mode
        rel = p.relative_to(dest).as_posix()
        require(stat.S_ISREG(mode) or stat.S_ISDIR(mode), f"Symlink/special file: {rel}")
        require(p.name.casefold() != ".git", f"Unexpected Git directory: {rel}")
        if stat.S_ISDIR(mode):
            snapshot[rel] = "dir"
            continue
        if rel.lower().endswith(".xml"):
            require(rel in cat.files, f"Unmanaged XML: {rel}. Use a separate candidate directory.")
        snapshot[rel] = sha(local(dest, rel))
    return snapshot


def record_exchange(dest, stage, mode, before, previous, prepared):
    """Persist both identities before the swap, even when the map is unchanged."""
    def describe(path, snapshot, catalog):
        info = path.stat()
        return {
            "device": info.st_dev, "inode": info.st_ino,
            "mapSha256": snapshot.get(MAP),
            "revisions": {row["id"]: row["revision"]
                          for name, row in catalog.files.items()
                          if MAP in snapshot and name in snapshot},
            "files": {name: digest for name, digest in sorted(snapshot.items())
                      if digest != "dir"},
        }

    record = {
        "formatVersion": 1, "tool": VERSION, "mode": mode,
        "destination": str(dest), "stage": str(stage),
        "previous": describe(dest, before, previous),
        "prepared": describe(stage, inventory(stage, prepared), prepared),
    }
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=dest.parent,
                                     prefix=".external-exchange-", suffix=".yaml",
                                     delete=False) as stream:
        yaml.safe_dump(record, stream, sort_keys=False, allow_unicode=True)
        stream.flush()
        os.fsync(stream.fileno())
        return stream.name


def publish(dest, stage):
    if not dest.exists():
        stage.rename(dest)
        return None
    # Darwin renamex_np(RENAME_SWAP), Linux renameat2(RENAME_EXCHANGE).
    # An unsupported filesystem fails before any replacement.
    lib = ctypes.CDLL(None, use_errno=True)
    a, b = os.fsencode(stage), os.fsencode(dest)
    if sys.platform == "darwin" and hasattr(lib, "renamex_np"):
        rc = lib.renamex_np(a, b, 2)
    elif sys.platform.startswith("linux") and hasattr(lib, "renameat2"):
        rc = lib.renameat2(-100, a, -100, b, 2)
    else:
        raise Failure("Atomic directory exchange unavailable. Use a fresh destination.")
    if rc:
        raise OSError(ctypes.get_errno(), "Directory exchange failed")
    return str(stage)


def write(root, name, data):
    path = root / relative(name)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


def process(args):
    dest = args.dest.absolute()
    require(dest.name == "external", "The destination must be a directory named external")
    if args.command in ("sync", "update"):
        for base in (args.seed, args.mirror):
            if base:
                a, b = base.resolve(), dest.resolve()
                require(not a.is_relative_to(b) and not b.is_relative_to(a),
                        f"Source and destination overlap: {a} / {b}")
    cat = Catalog(args.map)
    roots = args.root or cat.data["roots"]
    selected = cat.closure(roots)
    actions, changed, details = {}, set(), []
    update = args.command == "update"
    active = dest / MAP
    before = inventory(dest, cat)
    have = before or {}
    if update:
        require(not args.root, "Updates require the full supply")
        require(active.is_file(), "No installed sources.yaml. Use sync first.")
        old = Catalog(active)
        require(sha(old.raw) == have[MAP], "Installed map changed during update")
        require(set(old.files) == set(cat.files) and set(old.docs) == set(cat.docs)
                and old.paths == cat.paths, "Changed layout or membership: sync to a clean candidate.")
        old.audit(dest, old.closure(old.data["roots"]))
        for name, row in old.docs.items():
            check(local(dest, name), row, name)
        for name, row in cat.files.items():
            prior = old.files[name]
            require(prior["sha256"] == row["sha256"] or prior["revision"] != row["revision"],
                    f"{name}: changed bytes without a new revision")
    elif active.exists() and have[MAP] != sha(cat.raw):
        require(args.command == "plan", "Different installed map. Use update with an approved --map.")
    result = {"tool": VERSION, "mode": args.command, "destination": str(dest),
              "mapSha256": sha(cat.raw), "roots": roots, "resources": len(selected)}
    for key, chain in selected.items():
        name = cat.paths[key]
        row = cat.files[name]
        same = have.get(name) == row["sha256"]
        action = "keep" if same else "fetch" if name not in have else "replace"
        if action == "replace" and not update and args.command not in ("plan", "verify"):
            raise Failure(f"{' -> '.join(chain)}: local drift at {name}, "
                          f"expected {row['sha256']}, got {have[name]}. Use a clean candidate.")
        actions[name] = action
        details.append(dict(id=key, action=action, path=name, revision=row["revision"],
                            download=row["download"], sha256=row["sha256"],
                            requires=cat.neighbors[key], via=chain))
        if not same:
            changed.add(name)
    if args.command == "plan":
        return dict(result, installedMapSha256=have.get(MAP), files=details,
                    actions=dict(collections.Counter(actions.values())))
    if args.command == "verify":
        require(have.get(MAP) == sha(cat.raw), f"{active}: installed map missing or changed")
        for name, row in cat.docs.items():
            check(local(dest, name), row, name)
        return {**result, **cat.audit(dest, selected), "verified": True}

    local_docs = {}
    for name, row in cat.docs.items():
        local_docs[name] = check(local(cat.path.parent, name), row, name)
        if have.get(name) != row["sha256"]:
            require(update or name not in have, f"Locally edited documentation: {name}")
            changed.add(name)
    if have.get(MAP) != sha(cat.raw):
        changed.add(MAP)
    if not changed:
        return {**result, **cat.audit(dest, selected), "changed": [], "backup": None}
    # Keep the old directory after a successful exchange. No per-file live updates.
    stage = Path(tempfile.mkdtemp(prefix=".external-backup-", dir=dest.parent))
    preparing = True
    try:
        if before is not None:
            shutil.copytree(dest, stage, dirs_exist_ok=True, symlinks=True)
            require(inventory(stage, cat) == before, "Destination changed while copying")
        for name, data in local_docs.items():
            write(stage, name, data)
        for key, chain in selected.items():
            name = cat.paths[key]
            if name in changed:
                row = cat.files[name]
                try:
                    raw = check(fetch(name, row, args), row, name)
                except (OSError, Failure, http.client.HTTPException) as exc:
                    raise Failure(f"{' -> '.join(chain)} ({name}): {exc}") from exc
                write(stage, name, raw)
        write(stage, MAP, cat.raw)
        stats = cat.audit(stage, selected)
        if before is not None:
            result["exchange"] = record_exchange(
                dest, stage, args.command, before, old if update else cat, cat)
        require(inventory(dest, cat) == before, "Destination changed during sync")
        require(cat.path.read_bytes() == cat.raw, "Map changed during sync")
        # An interrupt can occur inside publish *after* the OS has swapped
        # the directories. From here on stage may hold the only copy of A.
        preparing = False
        backup = publish(dest, stage)
        return {**result, **stats, "changed": sorted(changed), "backup": backup}
    finally:
        if preparing and stage.exists():
            shutil.rmtree(stage)


@contextlib.contextmanager
def lock(args):
    if args.command in ("verify", "plan"):
        yield
        return
    args.dest.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(args.dest.parent, os.O_RDONLY | os.O_DIRECTORY)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield
    finally:
        os.close(fd)


def main(argv=None):
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("command", choices=["plan", "sync", "verify", "update"])
    cli.add_argument("--dest", type=Path, default=DEFAULT_DEST, help="Target directory named external")
    cli.add_argument("--map", type=Path, help="Pinned sources.yaml, with local Markdown files beside it")
    cli.add_argument("--root", action="append", help="Root ID (repeatable), e.g. ecb. Default: full map")
    cli.add_argument("--seed", type=Path, help="Read the eight legacy resources from these exact old paths")
    sources = cli.add_mutually_exclusive_group()
    sources.add_argument("--mirror", type=Path, help="Offline mirror with the target relative paths")
    sources.add_argument("--omg-snapshot", action="store_true", help="Use the explicitly pinned OMG Git mirror")
    cli.add_argument("--timeout", type=int, default=30, help="HTTPS timeout in seconds")
    args = cli.parse_args(argv)
    if args.command == "update" and not args.map:
        cli.error("update requires a separately approved --map")
    if args.command in ("verify", "plan") and (args.seed or args.mirror or args.omg_snapshot):
        cli.error("verify and plan do not use download sources")
    if not 1 <= args.timeout <= 300:
        cli.error("timeout must be in 1..300")
    if not args.map:
        args.map = (args.dest if args.command == "verify" else DEFAULT_DEST) / MAP
    try:
        with lock(args):
            output = process(args)
        result = dict(status="PASS", **output)
    except (OSError, ValueError, TypeError, AttributeError, KeyError, IndexError, RecursionError,
            ET.ParseError, yaml.YAMLError, http.client.HTTPException) as exc:
        result = {"status": "FAIL", "mode": args.command, "error": str(exc)}
    result["runtime"] = {"python": platform.python_version(), "pyyaml": yaml.__version__}
    print(yaml.safe_dump(result, allow_unicode=True, sort_keys=False, width=120), end="")
    return int(result["status"] != "PASS")


if __name__ == "__main__":
    sys.exit(main())
