"""Validate and interpret the explicit version 1 rules."""

import re
from pathlib import Path

from .common import UML, XML_SPACE, Failure, read_yaml


def fields(obj, required, optional=()):
    if not isinstance(obj, dict):
        raise ValueError(f"expected mapping with {required}")
    missing = set(required) - obj.keys()
    extra = obj.keys() - set(required) - set(optional)
    if missing or extra:
        raise ValueError(
            f"missing fields {sorted(missing)}, unknown fields {sorted(extra)}"
        )


def string(value, label):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{label}: expected non-empty string")
    return value


def sequence(obj, name):
    value = obj.get(name, [])
    if not isinstance(value, list):
        raise ValueError(f"{name}: expected list")
    return value


def register(items, key, label):
    if key in items:
        raise ValueError(f"{label}: duplicate {key!r}")
    items.add(key)


def parse(data):
    config = read_yaml(data)
    fields(
        config,
        ("formatVersion", "profile", "sets", "bindings", "exceptions"),
        ("outputDir",),
    )
    if (
        type(config["formatVersion"]) is not int
        or config["formatVersion"] != 1
        or config["profile"] != "uml-dd-v1"
    ):
        raise ValueError("unsupported formatVersion or profile")
    if "outputDir" in config:
        string(config["outputDir"], "outputDir")
    sets = config["sets"]
    if not isinstance(sets, dict) or not sets:
        raise ValueError("sets must be a non-empty mapping")
    for name, pair in sets.items():
        if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]*", name):
            raise ValueError(f"invalid set name: {name}")
        fields(pair, ("xmlDir", "yamlDir"))
        for k, v in pair.items():
            string(v, f"{name}.{k}")
    rule_ids, uris = set(), set()
    for b in sequence(config, "bindings"):
        fields(b, ("uri", "document", "packageUri"), ("typeMappings", "onlyIds"))
        for key in ("uri", "document", "packageUri"):
            string(b[key], key)
        register(uris, b["uri"], "bindings.uri")
        if "#" in b["uri"]:
            raise ValueError(f"uri contains fragment: {b['uri']}")
        if "onlyIds" in b:
            ids = sequence(b, "onlyIds")
            for xid in ids:
                if not XML_SPACE.fullmatch(string(xid, "onlyIds")):
                    raise ValueError(f"invalid onlyIds token: {xid!r}")
            if not ids or len(set(ids)) != len(ids):
                raise ValueError("onlyIds must contain unique IDs")
        mappings = set()
        for m in sequence(b, "typeMappings"):
            fields(m, ("ruleId", "from", "to"))
            register(rule_ids, string(m["ruleId"], "ruleId"), "ruleId")
            names = [
                re.fullmatch(r"\{([^}]+)\}([^{}\s]+)", string(m[k], k))
                for k in ("from", "to")
            ]
            if (
                not all(names)
                or {n[1] for n in names} != UML
                or names[0][2] != names[1][2]
            ):
                raise ValueError(f"incompatible typeMappings: {m}")
            register(mappings, (m["from"], m["to"]), "typeMappings")
    for e in sequence(config, "exceptions"):
        fields(
            e,
            (
                "ruleId",
                "document",
                "sourceId",
                "sourceName",
                "raw",
                "targetId",
                "targetName",
                "reason",
            ),
        )
        for k, v in e.items():
            string(v, k)
        if e["ruleId"] in rule_ids:
            raise Failure(
                "config", "INVALID_EXCEPTION", "duplicate rule ID", ruleId=e["ruleId"]
            )
        rule_ids.add(e["ruleId"])
    return config


def destination(config, base, override):
    if override is not None:
        return Path(string(override, "--output-dir")).absolute()
    if "outputDir" in config:
        return base / config["outputDir"]
    sets = config["sets"]
    name = next(iter(sets)) if len(sets) == 1 else "uml"
    if name not in sets:
        raise ValueError("mirror path requires a primary uml set")
    parts = list(Path(sets[name]["yamlDir"]).parts)
    if "import" not in parts:
        raise ValueError(f"{name}.yamlDir: no import component")
    parts[parts.index("import")] = "resolved"
    return base / Path(*parts)
