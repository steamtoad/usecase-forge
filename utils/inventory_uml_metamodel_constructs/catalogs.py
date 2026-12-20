"""Classify physical sites and group all their occurrences in source order."""

import re
from collections import Counter, defaultdict

from utils.resolve_uml_metamodel_references.common import METHODS
from utils.resolve_uml_metamodel_references.profile import (
    ID,
    IDREF,
    TYPE,
    Model,
    typed_roles,
)

from .inputs import equal, require

SECTIONS = ("constructs", "attributes", "containment", "relationships")
KEYS = (
    ("constructId",),
    ("constructId", "attribute"),
    ("parentConstructId", "role", "childConstructId"),
    ("sourceKind", "role", "targetKind"),
)
CATEGORIES = ("nodes", "attributes", "texts", "containments", "elements", "references")
STATES = ("absent", "empty", "nonempty")
ENCODINGS = ("attribute", "idref", "href")


def attribute_variant(name, expanded, value, roles):
    if name == "xmlns" or name.startswith("xmlns:"):
        return "namespace"
    if expanded in (TYPE, ID):
        return "qname" if expanded == TYPE else "id"
    if expanded in (IDREF, "{}href"):
        return "reference"
    if name in roles:
        return "referenceList" if roles[name] else "reference"
    if value == "":
        return "empty"
    if value in ("true", "false"):
        return "boolean"
    if re.fullmatch(r"[+-]?[0-9]+", value):
        return "integer"
    if re.fullmatch(r"[+-]?[0-9]+[.][0-9]+", value):
        return "decimal"
    return "star" if value == "*" else "string"


class PhysicalModel(Model):
    """Observe every node produced by the versioned profile, including non-ID nodes."""

    def __init__(self, documents):
        self.all_nodes = []
        super().__init__(documents)

    def walk(self, doc, raw, *args):
        self.text_state = (
            "absent" if "text" not in raw else "nonempty" if raw["text"] else "empty"
        )
        super().walk(doc, raw, *args)

    def collect(self, node, declared):
        self.all_nodes.append((node, self.text_state))
        super().collect(node, declared)


def construct(node):
    form = (
        "identified"
        if node.record
        else "reference"
        if IDREF in node.expanded or "{}href" in node.expanded
        else "other"
    )
    return form, node.tag, node.kind


def locator(node):
    result = {"document": node.document, "path": node.path}
    if node.record:
        result["key"] = node.record["key"]
    return result


def observations(documents, graph, config):
    model = PhysicalModel(documents)
    require(len(model.elements) == len(graph["elements"]), "declaration count differs")
    for expected, actual in zip(model.elements, graph["elements"]):
        for field in expected:
            require(
                expected[field] == actual.get(field) and field in actual,
                f"declaration {field} differs",
                key=expected["key"],
            )
        require(
            expected.keys() == actual.keys(),
            "unexpected declaration field",
            key=expected["key"],
        )
    ids = {
        key: i
        for i, key in enumerate(sorted({construct(n) for n, _ in model.all_nodes}), 1)
    }
    rows = {k: [] for k in SECTIONS}
    for node, state in model.all_nodes:
        key = construct(node)
        cid = ids[key]
        loc = locator(node)
        rows["constructs"].append(((cid,), dict(**loc, variant=state)))
        names = {name: q for q, (name, _) in node.expanded.items()}
        roles = typed_roles(node.kind)
        for name, value in sorted(node.attrs.items()):
            q = names.get(name, name)
            rows["attributes"].append(
                (
                    (cid, q),
                    dict(
                        **loc,
                        attribute=name,
                        variant=attribute_variant(name, q, value, roles),
                    ),
                )
            )
        if node.parent:
            group = (ids[construct(node.parent)], node.tag, cid)
            rows["containment"].append(
                (group, dict(**loc, parentPath=node.parent.path, variant=None))
            )
    require(len(model.sites) == len(graph["references"]), "reference count differs")
    mappings = {b["uri"]: b for b in config["bindings"]}
    for site, edge in zip(model.sites, graph["references"]):
        where = {
            "document": site.node.document,
            "path": site.node.path,
            "attribute": site.attribute,
            "position": site.position,
        }
        for field, value in site.fields().items():
            require(
                equal(value, edge.get(field))
                and field in edge
                and site.token is not None,
                f"reference {field} differs",
                **where,
            )
        require(
            edge["targetKey"] in model.nodes, "targetKey missing from index", **where
        )
        target = model.nodes[edge["targetKey"]]
        evidence = {}
        if site.declared:
            evidence.update(declaredType=site.declared, targetType=target.kind)
            if site.declared != target.kind:
                binding = (
                    mappings.get(site.token.partition("#")[0], {}) if site.href else {}
                )
                rule = next(
                    (
                        r
                        for r in binding.get("typeMappings", [])
                        if (r["from"], r["to"]) == (site.declared, target.kind)
                    ),
                    None,
                )
                require(rule is not None, "incompatible target type", **where)
                evidence["typeRuleId"] = rule["ruleId"]
        if edge["method"] == "OPERATION_SCOPE":
            evidence["candidateKeys"] = [
                n.record["key"] for n in model.ids[site.node.document, site.token]
            ]
        elif edge["method"] == "EXPLICIT_RULE":
            rule = next(
                (r for r in config["exceptions"] if r["ruleId"] == edge.get("ruleId")),
                None,
            )
            require(
                rule
                and rule["document"] == site.node.document
                and rule["raw"] == site.raw
                and rule["sourceId"] == site.source.record["xmiId"]
                and rule["targetId"] == target.record["xmiId"],
                "exception differs",
                **where,
            )
            evidence["ruleId"] = rule["ruleId"]
        require(
            equal(
                edge,
                {
                    **site.fields(),
                    "method": edge["method"],
                    "targetKey": edge["targetKey"],
                    **evidence,
                },
            ),
            "unexpected reference evidence",
            **where,
        )
        encoding = (
            "href"
            if site.href
            else "idref"
            if IDREF in site.node.expanded
            else "attribute"
        )
        group = (site.source.kind, site.role, target.kind)
        rows["relationships"].append(
            (
                group,
                dict(
                    **locator(site.node),
                    attribute=site.attribute,
                    position=site.position,
                    sourceKey=edge["sourceKey"],
                    targetKey=edge["targetKey"],
                    variant={"method": edge["method"], "encoding": encoding},
                ),
            )
        )
    return ids, rows


def variant_key(value):
    return (value["method"], value["encoding"]) if isinstance(value, dict) else value


def aggregate(ids, rows, documents):
    triples = {cid: key for key, cid in ids.items()}
    result, examples = {}, []
    counts = {doc: dict.fromkeys(CATEGORIES, 0) for doc in documents}
    for section, fields, category in zip(
        SECTIONS, KEYS, ("nodes", "attributes", "containments", "references")
    ):
        groups = defaultdict(list)
        for group, occ in rows[section]:
            groups[group].append(occ)
            doc = counts[occ["document"]]
            doc[category] += 1
            if section == "constructs":
                doc["texts"] += int(occ["variant"] != "absent")
                doc["elements"] += int("key" in occ)
        result[section] = []
        for key, occurrences in sorted(groups.items()):
            group = dict(zip(fields, key))
            entry = {**group, "count": len(occurrences)}
            first = {}
            freq = Counter()
            for occ in occurrences:
                variant = variant_key(occ["variant"])
                freq[variant] += 1
                first.setdefault(variant, occ)
            if section == "constructs":
                entry.update(zip(("form", "element", "kind"), triples[key[0]]))
                entry["textStates"] = {s: freq[s] for s in STATES}
            elif section == "attributes":
                entry.update(valueType="string", variants=dict(sorted(freq.items())))
            elif section == "containment":
                entry.update(source="observed", allowed=None)
            else:
                entry["byMethod"] = {
                    m: sum(n for (method, _), n in freq.items() if method == m)
                    for m in METHODS
                }
                entry["byEncoding"] = {
                    e: sum(n for (_, enc), n in freq.items() if enc == e)
                    for e in ENCODINGS
                }
            examples.extend(
                dict(section=section, group=group, **first[v]) for v in sorted(first)
            )
            entry["occurrences"] = occurrences
            result[section].append(entry)
    result["examples"] = examples
    totals = {k: sum(c[k] for c in counts.values()) for k in CATEGORIES}
    result["statistics"] = {
        "totals": totals,
        "byDocument": [dict(document=d, **c) for d, c in counts.items()],
        "groupCounts": {k: len(result[k]) for k in SECTIONS},
        "exampleCount": len(examples),
        "distinctExampleNodeCount": len({(e["document"], e["path"]) for e in examples}),
    }
    return result
