"""Receive and pin one resolver generation. Never invoke its publisher."""

import fcntl
import json
import os
from collections import Counter, defaultdict
from pathlib import Path

from utils.import_uml_metamodel.uml_manifest import sha, unique_object, xml_names
from utils.import_uml_metamodel.uml_paths import (
    directory,
    identity,
    read_file,
    same_directory,
)
from utils.resolve_uml_metamodel_references.common import METHODS, Failure, read_yaml
from utils.resolve_uml_metamodel_references.rules import fields, parse
from utils.resolve_uml_metamodel_references.snapshot import Snapshot


def equal(left, right):
    """JSON values with type-sensitive numbers and unordered mapping keys."""
    return json.dumps(left, sort_keys=True, allow_nan=False) == json.dumps(
        right, sort_keys=True, allow_nan=False
    )


def require(condition, message, **where):
    if not condition:
        raise Failure("inputs", "INVALID_INPUT", message, **where)


def confirmation(stream):
    obj = json.load(stream, object_pairs_hook=unique_object)
    fields(obj, ("exitCode", "report", "graphDir", "configPath", "configBase"))
    require(type(obj["exitCode"]) is int and obj["exitCode"] == 0, "resolver exitCode")
    report = obj["report"]
    fields(
        report,
        (
            "status",
            "stage",
            "output",
            "outputSha256",
            "summary",
            "warnings",
            "errors",
            "typeRuleCounts",
        ),
    )
    require(
        (report["status"], report["stage"], report["errors"])
        == ("PASS", "complete", []),
        "unsuccessful resolver report",
    )
    for name in ("configPath", "configBase", "graphDir"):
        require(isinstance(obj[name], str) and Path(obj[name]).is_absolute(), name)
    return obj


def check_graph(graph, report, config, config_bytes, snap):
    fields(
        graph,
        (
            "formatVersion",
            "resolverVersion",
            "profile",
            "configSha256",
            "inputs",
            "documents",
            "elements",
            "references",
            "summary",
        ),
    )
    for name, value in (
        ("formatVersion", 1),
        ("resolverVersion", "1.0.0"),
        ("profile", "uml-dd-v1"),
        ("configSha256", sha(config_bytes)),
        ("inputs", snap.inputs),
        ("documents", snap.documents),
    ):
        require(equal(graph[name], value), f"graph {name} differs")
    elements, edges = graph["elements"], graph["references"]
    require(
        isinstance(elements, list) and isinstance(edges, list),
        "invalid index or references",
    )
    ids = defaultdict(list)
    for entry in elements:
        ids[entry["key"].rsplit("#", 1)[0], entry["xmiId"]].append(entry["key"])
    duplicates = [
        {"code": "DUPLICATE_ID", "document": doc, "xmiId": xid, "candidateKeys": keys}
        for (doc, xid), keys in ids.items()
        if len(keys) > 1
    ]
    expected_warnings = duplicates.copy()
    counts = {
        m["ruleId"]: 0 for b in config["bindings"] for m in b.get("typeMappings", [])
    }
    exceptions = {r["ruleId"] for r in config["exceptions"]}
    methods = dict.fromkeys(METHODS, 0)
    for edge in edges:
        method = edge["method"]
        require(method in methods, f"unknown method {method}")
        methods[method] += 1
        if "typeRuleId" in edge:
            rule = edge["typeRuleId"]
            require(rule in counts, f"unknown type rule {rule}")
            counts[rule] += 1
        if method == "EXPLICIT_RULE":
            rule = edge.get("ruleId")
            require(rule in exceptions, f"unknown exception {rule}")
            expected_warnings.append(
                {
                    "code": method,
                    "ruleId": rule,
                    "sourceKey": edge["sourceKey"],
                    "targetKey": edge["targetKey"],
                }
            )
    actual_counts = report["typeRuleCounts"]
    require(isinstance(actual_counts, dict), "typeRuleCounts is not a mapping")
    for rule in sorted(counts.keys() | actual_counts.keys()):
        require(
            rule in counts
            and rule in actual_counts
            and equal(counts[rule], actual_counts[rule]),
            f"typeRuleCounts differs for {rule}",
            ruleId=rule,
        )
    summary = {
        "documents": len(snap.documents),
        "elements": len(elements),
        "references": len(edges),
        "duplicateGroups": len(duplicates),
        "byMethod": methods,
    }
    for candidate in (report["summary"], graph["summary"]):
        require(equal(candidate, summary), "summary differs from graph counts")
    require(isinstance(report["warnings"], list), "warnings is not a list")

    def frequencies(rows):
        return Counter(json.dumps(row, sort_keys=True) for row in rows)

    expected, actual = frequencies(expected_warnings), frequencies(report["warnings"])
    for warning in (expected - actual) + (actual - expected):
        require(False, f"resolver warning differs: {warning}")


class Inputs:
    def __init__(self, obj, stack, on_confirmed_graph=None):
        self.obj = obj
        self.requested = Path(obj["configPath"])
        self.config_path = self.requested.resolve(strict=True)
        self.base = self.config_path.parent
        require(
            str(self.base) == obj["configBase"],
            "configBase differs from physical config parent",
        )
        self.base_id = identity(self.base.stat())
        self.file_ids = {self.requested: identity(self.config_path.stat())}
        self.config_bytes = self.config_path.read_bytes()
        self.config = parse(self.config_bytes)
        self.graph_path = Path(obj["graphDir"])
        self.folder = self.graph_path.resolve(strict=True)
        self.fd = stack.enter_context(directory(self.folder))
        self.snap = Snapshot(self.config, self.base, stack)
        locked = {identity(os.fstat(pair.yaml.fd)) for pair in self.snap.sets.values()}
        if identity(os.fstat(self.fd)) not in locked:
            try:
                fcntl.flock(self.fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
            except BlockingIOError as exc:
                raise Failure(
                    "inputs", "INPUT_BUSY", str(exc), path=str(self.graph_path)
                ) from exc
        self.filename = self.folder / "references.yaml"
        self.file_ids[self.filename] = identity(self.filename.stat())
        self.check_paths()
        self.graph_bytes = read_file(self.fd, self.filename.name)
        self.digest = sha(self.graph_bytes)
        report = obj["report"]
        require(
            report["output"] == str(self.filename)
            and report["outputSha256"] == self.digest,
            "resolver output address or digest differs",
            path=str(self.filename),
        )
        if on_confirmed_graph is not None:
            on_confirmed_graph(self.digest)
        # Pin the physical files before reading them, including the targets of XML
        # aliases. Only manifest-bound YAML names are ever opened or stat'ed.
        for pair in self.snap.sets.values():
            manifest = pair.yaml.path / ".import-manifest.json"
            self.file_ids[manifest] = identity(manifest.stat())
            raw = read_file(pair.yaml.fd, manifest.name)
            listed = json.loads(raw, object_pairs_hook=unique_object)["files"]
            names = xml_names(pair.xml)
            require(
                [(r["xml"], r["yaml"]) for r in listed]
                == [(n, n[:-4] + ".yaml") for n in names],
                "manifest does not match XML supply",
                path=str(manifest),
            )
            for name in names:
                for path in (
                    pair.xml.path / name,
                    pair.yaml.path / (name[:-4] + ".yaml"),
                ):
                    self.file_ids[path] = identity(path.stat())
            if read_file(pair.yaml.fd, manifest.name) != raw:
                raise Failure(
                    "inputs", "INPUT_CHANGED", "manifest changed", path=str(manifest)
                )
        self.snap.read()
        self.graph = read_yaml(self.graph_bytes)
        check_graph(self.graph, report, self.config, self.config_bytes, self.snap)
        self.files = list(self.file_ids)
        self.roots = [self.graph_path, *self.snap.paths()]
        self.verify("inputs")

    def check_paths(self):
        same_directory(self.graph_path, self.fd)
        self.snap.check_paths("inputs")

    def verify(self, stage):
        try:
            self.check_paths()
            if (
                self.requested.resolve(strict=True) != self.config_path
                or identity(self.base.stat()) != self.base_id
                or self.config_path.read_bytes() != self.config_bytes
            ):
                raise ValueError(f"{self.requested}: configuration changed")
            for path, saved in self.file_ids.items():
                if identity(path.stat()) != saved:
                    raise ValueError(f"{path}: file identity changed")
            if read_file(self.fd, self.filename.name) != self.graph_bytes:
                raise ValueError(f"{self.filename}: graph changed")
            self.snap.verify()
        except Failure as exc:
            raise Failure(
                stage,
                "INPUT_CHANGED",
                exc,
                **{k: v for k, v in exc.detail.items() if k not in ("code", "message")},
            ) from exc
        except (OSError, ValueError, RuntimeError) as exc:
            raise Failure(
                stage,
                "INPUT_CHANGED",
                exc,
                path=getattr(exc, "filename", None) or str(exc),
            ) from exc
