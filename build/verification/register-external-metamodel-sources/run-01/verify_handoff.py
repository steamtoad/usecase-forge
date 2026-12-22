"""Verify one stage-5 package using only the supplied directory (Python 3.10+, PyYAML)."""
import argparse
import hashlib
import json
import tarfile
from pathlib import Path, PurePosixPath

import yaml


PREDECESSOR = "09bbbdd4d55d805e5778dd71259e2faece9bd009643d8ccd7067a3e82c390b0b"
AP08 = "f3c4bbe59f10b40136406484094788e35199fd8febd76258c80dbab9de9a1866"
MAP = "559d19f05121cfa90e59365e92152390c5d251f125fff4931dd55ff4c3e7a2d0"
RECIPIENTS = {"resolve-ecore-metamodel-references", "resolve-eclipse-uml2-profile-references"}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def read_yaml(raw):
    return yaml.load(raw, Loader=getattr(yaml, "CSafeLoader", yaml.SafeLoader))


def relative(name):
    path = PurePosixPath(name)
    require(path.parts and not path.is_absolute() and ".." not in path.parts
            and path.as_posix() == name, f"invalid relative path {name!r}")
    return name


def file_in(folder, name):
    p = folder / relative(name)
    require(p == p.resolve(strict=True) and p.is_file(), f"expected regular file {p}")
    return p


def check_snapshot(archive, expected, tree):
    seen = set()
    actual = {}
    content = {}
    folders = {str(parent) for name in expected for parent in PurePosixPath(relative(name)).parents}
    with tarfile.open(archive, "r:gz") as tar:
        for member in tar:
            name = relative(member.name)
            require(name.casefold() not in seen, f"duplicate archive entry {name}")
            seen.add(name.casefold())
            if member.isdir():
                require(name in folders, f"unexpected directory {name}")
                continue
            require(member.isfile() and name in expected, f"unexpected archive entry {name}")
            raw = tar.extractfile(member).read()
            actual[name] = sha(raw)
            require(actual[name] == expected[name], f"archive digest mismatch at {name}")
            if tree:
                require(file_in(tree, name).read_bytes() == raw, f"unpacked file differs: {name}")
            if name == "external/sources.yaml" or name.endswith("/.import-manifest.json"):
                content[name] = read_yaml(raw)
    require(actual == expected, "incomplete archive")
    if tree:
        paths = list(tree.rglob("*"))
        require(all(not p.is_symlink() and (p.is_dir() or p.is_file()) for p in paths),
                "redirected or special entry in unpacked tree")
        require({str(p.relative_to(tree)) for p in paths if p.is_file()} == set(expected),
                "unpacked membership differs")
    return content


def verify(folder, recipient, draft=False, tree=None):
    decision_path = "handoff-draft.yaml" if draft else "handoff.yaml"
    handoff = read_yaml(file_in(folder, decision_path).read_bytes())
    require(handoff["decision"] == ("PENDING" if draft else "PASS"), "decision")
    require(set(handoff["recipients"]) == RECIPIENTS and recipient in RECIPIENTS, "recipient")
    evidence = handoff["evidenceSha256"]
    for name, digest in evidence.items():
        require(sha(file_in(folder, name).read_bytes()) == digest, f"evidence digest: {name}")

    def document(name):
        require(name in evidence, f"unbound evidence {name}")
        return read_yaml(file_in(folder, name).read_bytes())

    previous_name = handoff["predecessor"]["file"]
    ap08_name = handoff["ap08"]["file"]
    require(evidence[previous_name] == PREDECESSOR and evidence[ap08_name] == AP08, "input pins")
    previous = document(previous_name)
    require(previous["decision"] == "PASS" and previous["recipient"] == handoff["change"], "predecessor")
    ap08 = document(ap08_name)
    snapshot = handoff["snapshot"]
    archive = file_in(folder, snapshot["archive"])
    require(sha(archive.read_bytes()) == snapshot["sha256"], "snapshot archive hash")
    files = snapshot["files"]
    content = check_snapshot(archive, files, tree)
    require(files["external/sources.yaml"] == MAP == ap08["mapSha256"], "independent map hash")
    registry = content["external/sources.yaml"]
    supply = {k: v["sha256"] for section in ("files", "localFiles") for k, v in registry[section].items()}
    supply["sources.yaml"] = MAP
    actual = {k[9:]: v for k, v in files.items() if k.startswith("external/")}
    require(actual == supply == ap08["files"] and len(supply) == 33, "supply membership/digests")
    for name, digest in previous["candidateFiles"].items():
        require(files.get(name) == digest, f"predecessor differs: {name}")
    diff = document(handoff["difference"])
    prev_xml = {n[9:]: v for n, v in previous["candidateFiles"].items() if n.startswith("external/")}
    require(diff["common"] == prev_xml and len(prev_xml) == 8 and
            diff["added"] == {k: v for k, v in supply.items() if k not in prev_xml}
            and not diff["removed"] and not diff["changed"], "expansion delta")

    for name in handoff["predecessor"]["checks"]:
        require(evidence["inputs/stage4/" + name] == previous["evidenceSha256"][name], name)
    require(document("inputs/stage4/restoration.yaml")["decision"] == "PASS", "restoration")
    confirmations = document(handoff["supplyChecks"])
    require(confirmations["prepared"] != confirmations["target"], "two independent verify calls")
    destinations = []
    for side in ("prepared", "target"):
        token = confirmations[side]
        rec = document("calls/" + token + ".yaml")
        report = rec["report"]
        argv = rec["argv"]
        require(rec["call"] == token and rec["exitCode"] == 0 and report["status"] == "PASS"
                and report["verified"] and report["mapSha256"] == MAP and report["tool"] == "1.1"
                and report["roots"] == registry["roots"] and len(report["roots"]) == 5
                and argv[-5:] == ["verify", "--map", ap08["independentMap"], "--dest", report["destination"]]
                and [report[k] for k in ("xml","sets","companions","edges","positions")] == [19,9,10,41,3890],
                f"scope or result of {side} verify")
        destinations.append(report["destination"])
    require(destinations[0] != destinations[1], "replayed destination")
    dependencies = document(handoff["dependencies"])
    require(not dependencies["differences"] and dependencies["edges"] == 41 and dependencies["positions"] == 3890,
            "dependency counts")
    provenance = document(handoff["provenance"])["resources"]
    require(document(handoff["retry"])["acceptedTree"] == files, "retry snapshot")
    rows = document(handoff["imports"])
    registry_xml = {r["id"]: (name, r) for name, r in registry["files"].items() if name.endswith(".xml")}
    require(set(rows) == set(registry_xml) and len(rows) == 19, "resource keys")
    groups = {}
    for key, row in rows.items():
        name, source = registry_xml[key]
        require(provenance[key]["path"] == name and provenance[key]["revision"] == source["revision"]
                and provenance[key]["sha256"] == source["sha256"], f"provenance of {key}")
        group = source["set"]
        yaml_name = str(PurePosixPath(name).with_suffix(".yaml"))
        manifest = "import/" + group + "/.import-manifest.json"
        require(row["xml"] == "external/" + name and row["yaml"] == "import/" + yaml_name
                and row["manifest"] == manifest and row["revision"] == source["revision"], key)
        for field in ("xml", "yaml", "manifest"):
            require(row[field + "Sha256"] == files[row[field]], f"{key} {field} digest")
        require(row["comparison"]["status"] == "PASS", f"structural comparison {key}")
        groups.setdefault(group, []).append(row)
    require(len(groups) == 9, "set count")
    ids = set()
    for group, pairs in groups.items():
        pairs.sort(key=lambda r: r["xml"])
        call_id = pairs[0]["call"]
        require(call_id not in ids and all(p["call"] == call_id for p in pairs), group)
        ids.add(call_id)
        rec = document(f"calls/{call_id}.yaml")
        report = rec["report"]
        require(rec["call"] == call_id and rec["exitCode"] == 0 and json.loads(rec["stdout"]) == report
                and report["status"] == "PASS" and report["manifest"] == "PUBLISHED", group)
        require(rec["argv"][-2:] == ["--input-dir", "external/" + group]
                and report["input"] == str(Path(rec["cwd"]) / "external" / group)
                and report["output"] == str(Path(rec["cwd"]) / "import" / group), group)
        expected = [dict(xml=Path(p["xml"]).name, yaml=Path(p["yaml"]).name,
                         xmlSha256=p["xmlSha256"], yamlSha256=p["yamlSha256"]) for p in pairs]
        require(content[pairs[0]["manifest"]] == dict(formatVersion=1, importerVersion="1.0.0", files=expected),
                f"manifest rows {group}")
        require([(f["xml"], f["yaml"], f["verify"]) for f in report["files"]]
                == [(f["xml"], f["yaml"], "PASS") for f in expected], f"import report {group}")
    allowed = set(previous["candidateFiles"]) | {"external/" + n for n in diff["added"]}
    allowed.update(row[field] for row in rows.values() for field in ("yaml", "manifest"))
    require(set(files) == allowed, "unexpected file in snapshot")
    baseline = document(handoff["umlDD"])
    require(len(baseline["byteIdentical"]) == 16 and
            all(files[k] == v == previous["candidateFiles"][k] for k, v in baseline["byteIdentical"].items()),
            "UML/DD baseline")
    calls = document(handoff["umlDDCalls"])
    graph = document("calls/" + calls["resolver"] + ".yaml")
    inventory = document("calls/" + calls["inventory"] + ".yaml")
    require(inventory["producer"] == graph["call"] and inventory["stdin"]["report"] == graph["report"]
            and inventory["stdin"]["exitCode"] == graph["exitCode"] == inventory["exitCode"] == 0,
            "resolver/inventory exchange")
    require(graph["report"]["outputSha256"] == files[calls["graph"]] == inventory["report"]["graphSha256"]
            and inventory["report"]["statisticsSha256"] == files[calls["statistics"]], "UML/DD publication")
    return dict(status="PASS", recipient=recipient, decision=handoff["decision"], snapshot=snapshot["sha256"],
                files=len(files), xmlYamlPairs=len(rows), manifests=len(groups), umlDdOutputs=16)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("recipient", choices=sorted(RECIPIENTS))
    parser.add_argument("--draft", action="store_true")
    parser.add_argument("--tree", type=Path, help="also verify an extracted copy of the archive")
    args = parser.parse_args()
    try:
        result = verify(args.directory.resolve(), args.recipient, args.draft,
                        args.tree.resolve() if args.tree else None)
    except (OSError, ValueError, KeyError, tarfile.TarError, yaml.YAMLError) as exc:
        print(json.dumps(dict(status="FAIL", reason=str(exc))))
        raise SystemExit(1)
    print(json.dumps(result))
