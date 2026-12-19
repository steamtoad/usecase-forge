"""Test consumer of a confirmed snapshot; no M2 generation."""

import json
from types import MappingProxyType

import yaml

from utils.import_uml_metamodel import uml_manifest


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def accept(code, payload, expected, config_path, base, importer_codes=()):
    require(code == 0 and all(c == 0 for c in importer_codes), "failed producer")
    report = json.loads(payload)
    require(
        set(report)
        == {
            "status",
            "stage",
            "summary",
            "warnings",
            "errors",
            "typeRuleCounts",
            "output",
            "outputSha256",
        },
        "incomplete confirmation",
    )
    require(
        (report["status"], report["stage"], report["errors"])
        == ("PASS", "complete", []),
        "missing PASS",
    )
    require(report["output"] == str(expected), "unexpected address")
    data = expected.read_bytes()
    require(report["outputSha256"] == uml_manifest.sha(data), "graph digest")
    graph = yaml.load(data, Loader=getattr(yaml, "CSafeLoader", yaml.SafeLoader))
    require(
        type(graph["formatVersion"]) is int
        and graph["formatVersion"] == 1
        and graph["resolverVersion"] == "1.0.0"
        and graph["profile"] == "uml-dd-v1"
        and report["summary"] == graph["summary"],
        "version, profile or summary",
    )
    current = config_path.resolve(strict=True)
    require(current.parent == base, "configuration base")
    config_data = current.read_bytes()
    require(
        uml_manifest.sha(config_data) == graph["configSha256"], "configuration digest"
    )
    config = yaml.safe_load(config_data)
    require(config["profile"] == graph["profile"], "profile")
    docs, inputs, streams = [], [], {}
    for name, pair in sorted(config["sets"].items()):
        x, y = base / pair["xmlDir"], base / pair["yamlDir"]
        m = (y / ".import-manifest.json").read_bytes()

        def keep(n):
            streams[name + "/" + n] = (y / n).read_bytes()
            return streams[name + "/" + n]

        rows = uml_manifest.validate(m, x, y, keep)["files"]
        inputs.append({"set": name, "manifestSha256": uml_manifest.sha(m)})
        docs.extend(dict(document=name + "/" + r["yaml"], **r) for r in rows)
    require(
        inputs == graph["inputs"] and docs == graph["documents"], "snapshot metadata"
    )
    return data, config_data, MappingProxyType(streams)
