"""Execute producers in isolation and verify their persisted publications."""
import json
import os
import subprocess
import sys
import uuid
from contextlib import ExitStack
from pathlib import Path

from utils.inventory_uml_metamodel_constructs.catalogs import CATEGORIES, SECTIONS
from utils.import_uml_metamodel.uml_document import parse_xml, verify as verify_yaml
from utils.import_uml_metamodel.uml_manifest import sha, unique_object
from utils.resolve_uml_metamodel_references.common import read_yaml
from utils.resolve_uml_metamodel_references.rules import parse
from utils.resolve_uml_metamodel_references.snapshot import Snapshot
from utils.resolve_uml_metamodel_references.verification import verify as verify_graph

from .inputs import CONFIG, require

TOOLS = ("import_uml_metamodel", "resolve_uml_metamodel_references", "inventory_uml_metamodel_constructs")
MANIFEST = ".import-manifest.json"


def invoke(args, work, calls, confirmation=None):
    command = [sys.executable, "-I", "-B", *map(str, args)]
    with subprocess.Popen(command, cwd=work, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}) as p:
        out, err = p.communicate(json.dumps(confirmation).encode() if confirmation else b"")
    call = dict(id=uuid.uuid4().hex, pid=p.pid, cwd=str(work), argv=command, exitCode=p.returncode,
                stdin=confirmation, stderr=err.decode(errors="replace"))
    calls.append(call)
    try:
        call["report"] = report = json.loads(out, object_pairs_hook=unique_object)
    except ValueError as exc:
        raise ValueError(f"{args[0]}: invalid stdout report (exit {p.returncode}): {err.decode(errors='replace')}") from exc
    require(p.returncode == 0 and (report["status"], report["stage"], report["errors"]) ==
            ("PASS", "complete", []), f"{args[0]}: {report}")
    return report


def import_set(supply, group, names, tool, calls):
    src = supply.work / "external" / group
    dest = supply.work / "import" / group
    trace = supply.work / "publication-order.json"
    report = invoke([Path(__file__).with_name("import_call.py"), trace, tool, src, dest], supply.work, calls)
    outputs = [Path(n).with_suffix(".yaml").name for n in names]
    require(report["input"] == str(src) and report["output"] == str(dest) and
            report["manifest"] == "PUBLISHED" and report["errorCount"] == 0 and
            report["documents"] == len(names) == len(report["files"]), f"{group}: incomplete report")
    require(json.loads(trace.read_bytes()) == [*outputs, MANIFEST], f"{group}: manifest publication order")
    rows = []
    warnings = 0
    for xml, yml, row in zip(names, outputs, report["files"]):
        raw, data = (src / xml).read_bytes(), (dest / yml).read_bytes()
        expected, ids = parse_xml(raw)
        found = []
        verify_yaml(data, expected, ids, found)
        require((row["xml"], row["yaml"], row["verify"], row["publish"]) ==
                (xml, yml, "PASS", "CREATED") and row["warningCount"] == len(found) and
                row["warnings"] == json.loads(json.dumps(found)), f"{group}/{xml}: import report")
        warnings += len(found)
        rows.append(dict(xml=xml, yaml=yml, xmlSha256=sha(raw), yamlSha256=sha(data)))
    require(report["warnings"] == warnings and read_yaml((dest / MANIFEST).read_bytes()) ==
            dict(formatVersion=1, importerVersion="1.0.0", files=rows), f"{group}: manifest or warnings")
    return [dest / n for n in [*outputs, MANIFEST]]


def graph_and_inventory(supply, tools, calls):
    work = supply.work
    config_path = work / CONFIG
    config = parse(config_path.read_bytes())
    group = Path(config["sets"]["uml"]["yamlDir"]).relative_to("../../import")
    graph_file = work / "resolved" / group / "references.yaml"
    report = invoke([tools[1], "--config", config_path, "--output-dir", graph_file.parent], work, calls)
    raw = graph_file.read_bytes()
    digest = sha(raw)
    require(report["output"] == str(graph_file) and report["outputSha256"] == digest,
            f"{graph_file}: resolver report path or digest")
    graph = read_yaml(raw)
    with ExitStack() as stack:
        snap = Snapshot(config, config_path.parent, stack)
        snap.read()
        require(graph["profile"] == "uml-dd-v1" and graph["documents"] == snap.documents and
                len(snap.documents) == 7 and graph["inputs"] == snap.inputs and
                graph["summary"] == report["summary"] and len(graph["references"]) == 7590,
                f"{graph_file}: graph inputs or summary")
        verify_graph(raw, graph, snap, config)
    receipt = dict(exitCode=calls[-1]["exitCode"], report=report, graphDir=str(graph_file.parent),
                   configPath=str(config_path), configBase=str(config_path.parent))
    dest = work / "inventory" / group
    result = invoke([tools[2], "--output-dir", dest], work, calls, receipt)
    stats_file = dest / "statistics.yaml"
    stats = read_yaml(stats_file.read_bytes())
    require(result["outputDir"] == str(dest) and result["statisticsSha256"] == sha(stats_file.read_bytes())
            and result["graphSha256"] == stats["graphSha256"] == digest and result["totals"] == stats["totals"]
            and stats["inputs"] == graph["inputs"] and stats["documents"] == graph["documents"]
            and stats["configSha256"] == graph["configSha256"] == sha(config_path.read_bytes()),
            f"{dest}: inventory hash chain")
    require(set(stats["coverage"]) == set(CATEGORIES), f"{dest}: incomplete coverage")
    for category, row in stats["coverage"].items():
        total = stats["totals"][category]
        require(row == dict(expected=total, accounted=total, missing=0, extra=0, duplicates=0),
                f"{dest}: coverage {category}")
    catalogs = [dest / (name + ".yaml") for name in (*SECTIONS, "examples")]
    require(stats["files"] == {p.name: sha(p.read_bytes()) for p in catalogs}, f"{dest}: catalog hashes")
    for path in catalogs:
        require(read_yaml(path.read_bytes())["graphSha256"] == digest, f"{path}: graph digest")
    return [graph_file, stats_file, *catalogs]


def compute(supply, calls):
    tools = [supply.root / "utils" / name / (name + ".py") for name in TOOLS]
    paths = []
    for group, names in sorted(supply.groups.items()):
        paths.extend(import_set(supply, group, names, tools[0], calls))
    paths.extend(graph_and_inventory(supply, tools, calls))
    return {str(p.relative_to(supply.work)): sha(p.read_bytes()) for p in paths}
