"""Import and publish all XML documents in a mirrored directory pair."""
import argparse
import fcntl
import json
import os
import stat
import sys
from pathlib import Path
from xml.parsers.expat import ExpatError

# The command writes only to its output, even when run directly from source.
sys.dont_write_bytecode = True

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

import yaml
from utils.import_uml_metamodel.uml_document import parse_xml, render, verify
from utils.import_uml_metamodel.uml_manifest import VERSION, check_names, sha, validate, xml_names
from utils.import_uml_metamodel.uml_paths import (MANIFEST, WORK, directory, folders, identity, inspect_service,
                       lock, outside, preflight, read_file, same_directory, staging, writable)


def report_sink(stream, output, source):
    """For a redirected report, check the open file as well as its pathname."""
    st = os.fstat(stream.fileno())
    if not stat.S_ISREG(st.st_mode):
        return
    if sys.platform == "darwin":
        raw = fcntl.fcntl(stream.fileno(), fcntl.F_GETPATH, bytes(1024))
        path = Path(os.fsdecode(raw.partition(b"\0")[0]))
    else:
        path = Path(f"/proc/self/fd/{stream.fileno()}").resolve(strict=True)
    outside(path, source)
    if path.parent != output or st.st_nlink != 1 or identity(path.stat()) != identity(st):
        raise ValueError(f"{path}: redirected report is outside allowed output or linked")
    if path.name == MANIFEST or path.name.endswith((".xml", ".yaml")):
        raise ValueError(f"{path}: redirected report conflicts with import data")
    writable(path, "file-write-data")


def targets(source, output, out, rows):
    same_directory(output, out)
    sources = {identity((source / r["xml"]).stat()): source / r["xml"] for r in rows}
    existing = set(os.listdir(out))
    for row in rows:
        name = row["yaml"]
        path = output / name
        try:
            st = os.stat(name, dir_fd=out)
        except FileNotFoundError:
            st = None
        if st and identity(st) in sources:
            raise ValueError(f"{path}: same file as {sources[identity(st)]}")
        if st and name not in existing:
            other = next(n for n in existing if os.path.samestat(os.stat(n, dir_fd=out,
                         follow_symlinks=False), os.stat(name, dir_fd=out, follow_symlinks=False)))
            raise ValueError(f"{path}: conflicts with existing name {other}")
        inspect_service(path, source)
    inspect_service(output / MANIFEST, source)


def stage_names(stage, rows):
    check_names(sorted(r["yaml"] for r in rows), sorted(n for n in os.listdir(stage.fd)
                if n.endswith(".yaml")), stage.path)


def validate_at(stage, source, yaml_dir, fd, manifest):
    validate(read_file(stage.fd, MANIFEST), source, yaml_dir, lambda n: read_file(fd, n), manifest)


def prepare(source, output, out, stage, report):
    rows = report["files"]
    files = []
    for row in rows:
        xml, name = row["xml"], row["yaml"]
        report["stage"] = f"prepare {source / xml}"
        raw = (source / xml).read_bytes()
        tree, ids = parse_xml(raw)
        try:
            stage.write(name, render(tree, ids))
        except FileExistsError as exc:
            raise ValueError(f"{stage.path / name}: staged name conflict with {os.listdir(stage.fd)}") from exc
        report["stage"] = f"verify {stage.path / name}"
        try:
            data = read_file(stage.fd, name)
            verify(data, tree, ids, row["warnings"])
        except Exception:
            row["verify"] = "FAIL"
            raise
        row["verify"] = "PASS"
        files.append(dict(xml=xml, yaml=name, xmlSha256=sha(raw), yamlSha256=sha(data)))
    manifest = dict(formatVersion=1, importerVersion=VERSION, files=files)
    stage.write(MANIFEST, (json.dumps(manifest, ensure_ascii=False, indent=2) + "\n").encode())
    return manifest


def publish(source, output, out, stage, report, manifest):
    rows = report["files"]
    report["stage"] = "pre-publication checks"
    targets(source, output, out, rows)
    stage_names(stage, rows)
    validate_at(stage, source, stage.path, stage.fd, manifest)
    targets(source, output, out, rows)
    same_directory(stage.path, stage.fd)
    if os.path.lexists(output / MANIFEST):
        report["stage"] = f"withdraw {output / MANIFEST}"
        old = identity(os.stat(MANIFEST, dir_fd=out, follow_symlinks=False))
        os.rename(MANIFEST, "previous.json", src_dir_fd=out, dst_dir_fd=stage.fd)
        stage.owned["previous.json"] = old
    report["manifest"] = "ABSENT"
    for row, pair in zip(rows, manifest["files"]):
        name = row["yaml"]
        report["stage"] = f"publish {output / name}"
        try:
            same_directory(output, out)
            same_directory(stage.path, stage.fd)
            stage.check(name)
            try:
                current = read_file(out, name)
            except FileNotFoundError:
                current = None
            if current is not None and sha(current) == pair["yamlSha256"]:
                row["publish"] = "UNCHANGED"
                continue
            os.replace(name, name, src_dir_fd=stage.fd, dst_dir_fd=out)
            del stage.owned[name]
            row["publish"] = "CREATED" if current is None else "UPDATED"
        except (OSError, ValueError):
            row["publish"] = "FAILED"
            raise
    report["stage"] = "final verification"
    same_directory(output, out)
    validate_at(stage, source, output, out, manifest)
    report["stage"] = f"publish {output / MANIFEST}"
    same_directory(stage.path, stage.fd)
    same_directory(output, out)
    stage.check(MANIFEST)
    os.replace(MANIFEST, MANIFEST, src_dir_fd=stage.fd, dst_dir_fd=out)
    del stage.owned[MANIFEST]
    report["manifest"] = "PUBLISHED"


def run(input_dir=None, output_dir=None):
    report = dict(input=str(input_dir) if input_dir else None,
                  output=str(output_dir) if output_dir else None,
                  stage="paths", files=[], errors=[], manifest="NOT_PUBLISHED")
    try:
        src, dst = folders(input_dir, output_dir)
        source, output = src.resolve(), dst.resolve()
        report.update(input=str(source), output=str(output))
        preflight(source, output)
        report_sink(sys.stdout, output, source)
        with directory(output, create=True) as out:
            preflight(source, output)
            same_directory(dst, out)
            report["stage"] = "lock"
            lock(output, out)
            report["manifest"] = "PREVIOUS_PRESERVED" if (output / MANIFEST).exists() else "ABSENT"
            report["stage"] = "discover"
            rows = report["files"]
            for xml in xml_names(source):
                rows.append(dict(xml=xml, yaml=xml[:-4]+".yaml", verify="SKIPPED",
                                 publish="SKIPPED", warnings=[]))
            report["stage"] = "targets"
            targets(source, output, out, rows)
            with staging(output, out) as stage:
                manifest = prepare(source, output, out, stage, report)
                publish(source, output, out, stage, report, manifest)
        report["stage"] = "complete"
    except (OSError, ValueError, ExpatError, yaml.YAMLError, KeyboardInterrupt, RecursionError) as exc:
        report["errors"].append(f"{type(exc).__name__}: {exc}")
    rows = report["files"]
    for row in rows:
        row["warningCount"] = len(row["warnings"])
    report.update(documents=len(rows), warnings=sum(r["warningCount"] for r in rows),
                  errorCount=len(report["errors"]), status="FAIL" if report["errors"] else "PASS")
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input-dir")
    parser.add_argument("--output-dir")
    args = parser.parse_args()
    report = run(args.input_dir, args.output_dir)
    # Never send diagnostics into an unverified regular file on an early failure.
    stream = sys.stdout
    if stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
        try:
            report_sink(stream, Path(report["output"]), Path(report["input"]))
        except (TypeError, OSError, ValueError):
            if stat.S_ISREG(os.fstat(sys.stderr.fileno()).st_mode):
                return 1
            stream = sys.stderr
    print(json.dumps(report, ensure_ascii=False), file=stream)
    return int(report["status"] != "PASS")


if __name__ == "__main__":
    sys.exit(main())

