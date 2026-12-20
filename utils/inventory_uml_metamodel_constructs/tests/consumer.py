"""Independent v1 reader used by acceptance. No inventory implementation imports."""

import hashlib
import json

from utils.import_uml_metamodel.uml_manifest import unique_object
from utils.resolve_uml_metamodel_references.common import read_yaml

SECTIONS = ("constructs", "attributes", "containment", "relationships")
DATA = (*SECTIONS, "examples")
COUNTERS = ("nodes", "attributes", "texts", "containments", "elements", "references")
KEYS = (
    ("constructId",),
    ("constructId", "attribute"),
    ("parentConstructId", "role", "childConstructId"),
    ("sourceKind", "role", "targetKind"),
)
VERSIONS = {1: {"1.0.0"}}
METHODS = ("LOCAL", "EXPLICIT_RULE", "URI_MAP", "OPERATION_SCOPE")
ENCODINGS = ("attribute", "idref", "href")
LITERALS = (
    "namespace",
    "qname",
    "id",
    "reference",
    "referenceList",
    "empty",
    "boolean",
    "integer",
    "decimal",
    "star",
    "string",
)


def sha(data):
    return hashlib.sha256(data).hexdigest()


def check(value, message):
    if not value:
        raise ValueError(message)


def numbers(obj, keys, minimum=0):
    check(
        isinstance(obj, dict)
        and set(obj) == set(keys)
        and all(type(v) is int and v >= minimum for v in obj.values()),
        f"wrong counters: {obj}",
    )


def typed_group(obj):
    for k, v in obj.items():
        if k.endswith("Id"):
            check(type(v) is int and v >= 1, k)
        else:
            check(isinstance(v, str) and v, k)


def occurrence(section, row):
    fields = {"path", "document", "variant"} | ({"key"} if "key" in row else set())
    variant = row["variant"]
    if section == "attributes":
        fields.add("attribute")
        check(variant in LITERALS, "attribute variant")
    elif section == "relationships":
        fields.update(("attribute", "position", "sourceKey", "targetKey"))
        check(type(row["position"]) is int and row["position"] > 0, "position")
        check(
            set(variant) == {"method", "encoding"}
            and variant["method"] in METHODS
            and variant["encoding"] in ENCODINGS,
            "edge variant",
        )
    elif section == "containment":
        fields.add("parentPath")
        check(variant is None, "containment variant")
    else:
        check(variant in ("absent", "empty", "nonempty"), "text state")
    check(
        set(row) == fields
        and all(
            isinstance(row[k], str) and row[k] for k in fields - {"position", "variant"}
        ),
        "locator",
    )
    check(
        row["path"].split("/")[:2] == ["", "1"]
        and all(n.isdigit() and int(n) > 0 for n in row["path"][1:].split("/")),
        "path",
    )
    if "key" in row:
        check(row["key"] == row["document"] + "#" + row["path"], "physical key")


def schema(section, rows):
    check(isinstance(rows, list), section)
    if section == "examples":
        for ex in rows:
            s = ex["section"]
            check(
                s in SECTIONS and set(ex["group"]) == set(KEYS[SECTIONS.index(s)]),
                "example group",
            )
            typed_group(ex["group"])
            occurrence(
                s, {k: v for k, v in ex.items() if k not in ("section", "group")}
            )
        return
    for g in rows:
        keys = KEYS[SECTIONS.index(section)]
        typed_group({k: g[k] for k in keys})
        extra = {
            "constructs": {"form", "element", "kind", "textStates"},
            "attributes": {"valueType", "variants"},
            "relationships": {"byMethod", "byEncoding"},
            "containment": {"allowed", "source"},
        }[section]
        check(set(g) == set(keys) | extra | {"count", "occurrences"}, section)
        check(
            type(g["count"]) is int
            and g["count"] > 0
            and isinstance(g["occurrences"], list)
            and len(g["occurrences"]) == g["count"],
            "group size",
        )
        if section == "constructs":
            numbers(g["textStates"], ("absent", "empty", "nonempty"))
            check(
                g["form"] in ("identified", "reference", "other")
                and all(isinstance(g[k], str) for k in ("kind", "element")),
                "construct",
            )
        elif section == "attributes":
            check(
                g["valueType"] == "string" and set(g["variants"]) <= set(LITERALS),
                "attribute",
            )
            numbers(g["variants"], g["variants"], 1)
        elif section == "relationships":
            numbers(g["byMethod"], METHODS)
            numbers(g["byEncoding"], ENCODINGS)
        else:
            check(g["allowed"] is None and g["source"] == "observed", "containment")
        for r in g["occurrences"]:
            occurrence(section, r)


def accept(code, stdout, folder, graph_bytes, versions=None, read=None):
    if versions is None:
        versions = VERSIONS
    read = read or (lambda n: (folder / n).read_bytes())
    report = json.loads(stdout, object_pairs_hook=unique_object)
    check(
        type(code) is int
        and code == 0
        and set(report)
        == {
            "status",
            "stage",
            "outputDir",
            "graphSha256",
            "statisticsSha256",
            "totals",
            "errors",
        },
        "process receipt",
    )
    check(
        (report["status"], report["stage"], report["errors"])
        == ("PASS", "complete", []),
        "incomplete run",
    )
    digest = sha(graph_bytes)
    check(
        report["outputDir"] == str(folder.resolve())
        and report["graphSha256"] == digest,
        "wrong destination or graph",
    )
    data = read("statistics.yaml")
    check(sha(data) == report["statisticsSha256"], "statistics digest")
    stats = read_yaml(data)
    producer = stats["inventoryVersion"]
    header = {
        "formatVersion": 1,
        "inventoryVersion": producer,
        "profile": "uml-dd-v1",
        "graphSha256": digest,
    }

    def common(obj):
        check(
            type(obj["formatVersion"]) is int
            and producer in versions.get(1, set())
            and all(obj[k] == v for k, v in header.items()),
            "version, profile or graph digest",
        )

    common(stats)
    extras = {
        "configSha256",
        "inputs",
        "documents",
        "totals",
        "byDocument",
        "groupCounts",
        "exampleCount",
        "distinctExampleNodeCount",
        "coverage",
        "files",
    }
    check(set(stats) == set(header) | extras, "statistics fields")
    graph = read_yaml(graph_bytes)
    for k in ("inputs", "documents", "configSha256"):
        check(stats[k] == graph[k], k)
    numbers(stats["totals"], COUNTERS)
    numbers(report["totals"], COUNTERS)
    check(report["totals"] == stats["totals"], "report totals")
    check(
        [d["document"] for d in stats["byDocument"]]
        == [d["document"] for d in graph["documents"]],
        "document order",
    )
    for d in stats["byDocument"]:
        numbers({k: v for k, v in d.items() if k != "document"}, COUNTERS)
    numbers(stats["groupCounts"], SECTIONS)
    numbers(
        {k: stats[k] for k in ("exampleCount", "distinctExampleNodeCount")},
        ("exampleCount", "distinctExampleNodeCount"),
    )
    check(set(stats["coverage"]) == set(COUNTERS), "coverage")
    for row in stats["coverage"].values():
        numbers(row, ("expected", "accounted", "missing", "extra", "duplicates"))
    check(set(stats["files"]) == {s + ".yaml" for s in DATA}, "file names")
    accepted = {"statistics": stats}
    for section in DATA:
        name = section + ".yaml"
        buf = read(name)
        check(sha(buf) == stats["files"][name], name)
        obj = read_yaml(buf)
        common(obj)
        check(set(obj) == set(header) | {section}, "catalog fields")
        schema(section, obj[section])
        accepted[section] = obj[section]
    check(read("statistics.yaml") == data, "statistics changed while reading")
    return accepted


def open_graph(stats, data):
    check(sha(data) == stats["graphSha256"], "graph changed")
    return read_yaml(data)


def open_document(stats, doc, data):
    records = [r for r in stats["documents"] if r["document"] == doc]
    check(
        len(records) == 1 and sha(data) == records[0]["yamlSha256"],
        "source document missing, ambiguous or changed",
    )
    return read_yaml(data)


def at(tree, path):
    for n in path.split("/")[2:]:
        tree = tree["children"][int(n) - 1]
    return tree


def package(accepted, graph_bytes, request):
    stats = accepted["statistics"]
    check(request[0] == stats["graphSha256"], "saved query belongs to another graph")
    graph = open_graph(stats, graph_bytes)
    kind = next((e["kind"] for e in graph["elements"] if e["key"] == request[1]), None)
    check(
        kind
        in {
            "{http://www.omg.org/spec/UML/" + v + "}Package"
            for v in ("20131001", "20161101")
        },
        "expected a package",
    )
    doc, path = request[1].rsplit("#", 1)

    def inside(p):
        return p == path or p.startswith(path + "/")

    result = {}
    for section in SECTIONS[:3]:
        rows = [
            r
            for g in accepted[section]
            for r in g["occurrences"]
            if r["document"] == doc
            and inside(r["path"])
            and (section != "containment" or inside(r["parentPath"]))
        ]
        result[section] = sorted(
            rows,
            key=lambda r: (
                tuple(map(int, r["path"][1:].split("/"))),
                r.get("attribute", ""),
            ),
        )
    keys = {r["key"] for r in result["constructs"] if "key" in r}
    edges = {
        (r["document"], r["path"], r["attribute"], r["position"]): r
        for g in accepted["relationships"]
        for r in g["occurrences"]
    }
    result.update(outgoing=[], internal=[], external=[], incoming=[])
    for e in graph["references"]:
        loc = (
            e["sourceKey"].rsplit("#", 1)[0],
            e["sitePath"],
            e["attribute"],
            e["position"],
        )
        r = edges[loc]
        check(
            (e["sourceKey"], e["targetKey"]) == (r["sourceKey"], r["targetKey"]),
            "edge differs",
        )
        if e["sourceKey"] in keys:
            result["outgoing"].append(r)
            result["internal" if e["targetKey"] in keys else "external"].append(r)
        elif e["targetKey"] in keys:
            result["incoming"].append(r)
    return result
