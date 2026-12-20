"""Independent audit of the published UML 2.5.1 and DD 1.1 fixture."""

import re
from collections import Counter, defaultdict

from consumer import COUNTERS, KEYS, SECTIONS, at, open_document, open_graph, package

U = "{http://www.omg.org/spec/UML/20131001}"
X = "{http://www.omg.org/spec/XMI/20131001}"
DOC = "uml/ptc-18-01-01.yaml"
TOTALS = [
    (151, 301, 47, 150, 91, 57),
    (676, 1477, 173, 675, 423, 343),
    (108, 304, 20, 107, 77, 69),
    (12171, 25985, 1301, 12170, 6785, 6515),
    (23, 67, 5, 22, 17, 11),
    (213, 742, 0, 212, 177, 212),
    (662, 1491, 163, 661, 427, 383),
]


def verify_stock(catalog, graph_data, supply):
    stats = catalog["statistics"]
    graph = open_graph(stats, graph_data)
    index = {r["key"]: r for r in graph["elements"]}
    trees = {}
    nodes = {}
    declarations = Counter()

    def qualify(word, ns, default):
        prefix, sep, local = word.partition(":")
        return (
            "{"
            + (ns[prefix] if sep else ns.get("", "") if default else "")
            + "}"
            + (local if sep else prefix)
        )

    def visit(doc, raw, path, ns, parent=None):
        attrs = raw.get("attributes", {})
        ns = {
            **ns,
            **{
                k.partition(":")[2]: v
                for k, v in attrs.items()
                if k == "xmlns" or k.startswith("xmlns:")
            },
        }
        names = {
            k: k if k == "xmlns" or k.startswith("xmlns:") else qualify(k, ns, False)
            for k in attrs
        }
        values = {names[k]: v for k, v in attrs.items()}
        tag = qualify(raw["element"], ns, True)
        form = (
            "identified"
            if X + "id" in values
            else "reference"
            if X + "idref" in values or "{}href" in values
            else "other"
        )
        triple = (
            form,
            tag,
            qualify(values[X + "type"], ns, True) if X + "type" in values else tag,
        )
        loc = {"document": doc, "path": path}
        if form == "identified":
            loc["key"] = doc + "#" + path
            assert index[loc["key"]]["kind"] == triple[2]
            declarations[triple[2]] += 1
        nodes[doc, path] = triple, parent, raw, names, loc
        for i, child in enumerate(raw.get("children", []), 1):
            visit(doc, child, path + "/" + str(i), ns, triple)

    for row in stats["documents"]:
        doc = row["document"]
        trees[doc] = open_document(
            stats, doc, (supply[doc.split("/")[0]] / row["yaml"]).read_bytes()
        )
        visit(doc, trees[doc], "/1", {})
    triples = sorted({n[0] for n in nodes.values()})
    ids = {t: i for i, t in enumerate(triples, 1)}
    by_section = {s: defaultdict(list) for s in SECTIONS}
    refattrs = {
        (e["sourceKey"].rsplit("#", 1)[0], e["sitePath"], e["attribute"])
        for e in graph["references"]
    }
    form_counts = Counter()
    text_tags = Counter()
    empty_tags = Counter()
    all_variants = Counter()
    for (doc, path), (triple, parent, raw, names, loc) in nodes.items():
        state = (
            "absent"
            if "text" not in raw
            else "empty"
            if raw["text"] == ""
            else "nonempty"
        )
        cid = ids[triple]
        by_section["constructs"][cid,].append(dict(**loc, variant=state))
        form_counts[triple[0]] += 1
        if state != "absent":
            text_tags[raw["element"]] += 1
        else:
            empty_tags[raw["element"]] += 1
        if parent:
            by_section["containment"][ids[parent], triple[1], cid].append(
                dict(**loc, parentPath=path.rsplit("/", 1)[0], variant=None)
            )
        for name, val in sorted(raw.get("attributes", {}).items()):
            q = names[name]
            if q.startswith("xmlns"):
                kind = "namespace"
            elif q == X + "id":
                kind = "id"
            elif q == X + "type":
                kind = "qname"
            elif (doc, path, name) in refattrs:
                kind = (
                    "referenceList"
                    if name
                    in (
                        "annotatedElement",
                        "constrainedElement",
                        "memberEnd",
                        "metamodelReference",
                        "redefinedProperty",
                    )
                    else "reference"
                )
            elif not val:
                kind = "empty"
            elif val in ("true", "false"):
                kind = "boolean"
            elif re.fullmatch(r"[+-]?[0-9]+", val):
                kind = "integer"
            elif re.fullmatch(r"[+-]?[0-9]+[.][0-9]+", val):
                kind = "decimal"
            elif val == "*":
                kind = "star"
            else:
                kind = "string"
            by_section["attributes"][cid, q].append(
                dict(**loc, attribute=name, variant=kind)
            )
            all_variants[kind] += 1
    roles = Counter()
    encodings = Counter()
    methods = Counter()
    subset = Counter()
    for e in graph["references"]:
        doc = e["sourceKey"].rsplit("#", 1)[0]
        triple, parent, raw, names, loc = nodes[doc, e["sitePath"]]
        encoding = {X + "idref": "idref", "{}href": "href"}.get(
            names[e["attribute"]], "attribute"
        )
        group = index[e["sourceKey"]]["kind"], e["role"], index[e["targetKey"]]["kind"]
        by_section["relationships"][group].append(
            dict(
                **loc,
                attribute=e["attribute"],
                position=e["position"],
                sourceKey=e["sourceKey"],
                targetKey=e["targetKey"],
                variant={"method": e["method"], "encoding": encoding},
            )
        )
        encodings[encoding] += 1
        methods[e["method"]] += 1
        roles[e["role"]] += 1
        if e["role"] == "subsettedProperty":
            subset[
                tuple(
                    nodes[tuple(e[k].rsplit("#", 1))][2]["element"]
                    for k in ("sourceKey", "targetKey")
                )
            ] += 1
    expected_examples = []
    variant_counts = Counter()
    for section, fields in zip(SECTIONS, KEYS):
        groups = catalog[section]
        expected = by_section[section]
        assert [tuple(g[k] for k in fields) for g in groups] == sorted(expected)
        for group in groups:
            key = tuple(group[k] for k in fields)
            places = expected[key]
            assert group["count"] == len(places) and group["occurrences"] == places, (
                section,
                key,
            )
            first = {}
            freq = Counter()
            for r in places:
                variant = r["variant"]
                v = (
                    (variant["method"], variant["encoding"])
                    if isinstance(variant, dict)
                    else variant
                )
                first.setdefault(v, r)
                freq[v] += 1
            if section == "constructs":
                assert (
                    tuple(group[k] for k in ("form", "element", "kind"))
                    == triples[key[0] - 1]
                )
                assert group["textStates"] == {
                    k: freq[k] for k in ("absent", "empty", "nonempty")
                }
            elif section == "attributes":
                assert group["variants"] == dict(freq)
            elif section == "containment":
                assert group["source"] == "observed" and group["allowed"] is None
            else:
                variant_counts[len(first)] += 1
                for field, i in (("byMethod", 0), ("byEncoding", 1)):
                    assert all(
                        n == sum(cnt for v, cnt in freq.items() if v[i] == k)
                        for k, n in group[field].items()
                    )
            for v in sorted(first):
                expected_examples.append(
                    dict(section=section, group=dict(zip(fields, key)), **first[v])
                )
    assert catalog["examples"] == expected_examples
    assert form_counts == {"identified": 7997, "reference": 4286, "other": 1721}
    assert (
        Counter(t[0] for t in triples)
        == {"identified": 37, "reference": 15, "other": 5}
        and len(declarations) == 32
    )
    assert tuple(len(catalog[s]) for s in SECTIONS) == (57, 178, 89, 52)
    assert all_variants == {
        "namespace": 21,
        "id": 7997,
        "qname": 8177,
        "reference": 7061,
        "referenceList": 453,
        "empty": 3,
        "boolean": 635,
        "integer": 24,
        "star": 511,
        "string": 5485,
    }
    assert variant_counts == {1: 32, 2: 19, 3: 1}
    assert (
        text_tags == {"body": 1015, "language": 693, "shortDescription": 1}
        and empty_tags["body"] == empty_tags["language"] == 2
    )
    assert len(refattrs) == 7514 and encodings == {
        "idref": 3883,
        "href": 403,
        "attribute": 3304,
    }
    assert methods == {
        "LOCAL": 7176,
        "OPERATION_SCOPE": 10,
        "URI_MAP": 403,
        "EXPLICIT_RULE": 1,
    }
    assert len(roles) == 15
    assert subset == {
        ("ownedAttribute", "ownedAttribute"): 361,
        ("ownedAttribute", "ownedEnd"): 34,
        ("ownedEnd", "ownedAttribute"): 112,
        ("ownedEnd", "ownedEnd"): 103,
    }
    assert Counter(e["section"] for e in expected_examples) == dict(
        zip(SECTIONS, (59, 179, 89, 73))
    )
    assert Counter(
        e["variant"]["method"]
        for e in expected_examples
        if e["section"] == "relationships"
    ) == {"LOCAL": 53, "URI_MAP": 15, "OPERATION_SCOPE": 4, "EXPLICIT_RULE": 1}
    assert {
        e["group"]["role"]
        for e in expected_examples
        if e["section"] == "relationships"
        and e["variant"]["method"] == "OPERATION_SCOPE"
    } == {"bodyCondition", "precondition", "annotatedElement", "constrainedElement"}
    assert (
        stats["exampleCount"] == 400
        and stats["distinctExampleNodeCount"]
        == len({(r["document"], r["path"]) for r in expected_examples})
        == 140
    )
    assert stats["groupCounts"] == dict(zip(SECTIONS, (57, 178, 89, 52)))
    assert [tuple(d[k] for k in COUNTERS) for d in stats["byDocument"]] == TOTALS
    for i, k in enumerate(COUNTERS):
        n = sum(row[i] for row in TOTALS)
        assert stats["totals"][k] == n and stats["coverage"][k] == {
            "expected": n,
            "accounted": n,
            "extra": 0,
            "missing": 0,
            "duplicates": 0,
        }
    props = Counter((trip[1], trip[2]) for trip, _, _, _, _ in nodes.values())
    assert props["{}ownedAttribute", U + "Property"] == 781
    assert (
        props["{}ownedAttribute", U.replace("20131001", "20161101") + "Property"] == 34
    )
    assert (
        sum(
            v
            for (tag, kind), v in props.items()
            if tag == "{}ownedEnd" and kind.endswith("}Property")
        )
        == 362
    )
    for role, frequency in (("specification", 721), ("defaultValue", 5)):
        assert (
            sum(
                v
                for (tag, kind), v in props.items()
                if tag == "{}" + role and kind.endswith("}OpaqueExpression")
            )
            == frequency
        )
    for kind, n in (("Property", 778), ("Constraint", 494)):
        assert (
            len(
                by_section["relationships"][U + "Comment", "annotatedElement", U + kind]
            )
            == n
        )
    for path, nums in (
        ("/1/2/18", (186, 102, 66, 18, 392, 18, 185, 107, 79, 28, 5, 1)),
        ("/1/2/26", (1101, 622, 375, 104, 2445, 104, 1100, 602, 562, 40, 487, 0)),
    ):
        selected = package(
            catalog, graph_data, (stats["graphSha256"], DOC + "#" + path)
        )
        local = selected["constructs"]
        forms = Counter(nodes[DOC, r["path"]][0][0] for r in local)
        ex = [
            r
            for r in expected_examples
            if r["document"] == DOC
            and (r["path"] == path or r["path"].startswith(path + "/"))
        ]
        assert (
            len(local),
            forms["identified"],
            forms["reference"],
            forms["other"],
            len(selected["attributes"]),
            sum(r["variant"] != "absent" for r in local),
            len(selected["containment"]),
            *(
                len(selected[k])
                for k in ("outgoing", "internal", "external", "incoming")
            ),
            len(ex),
        ) == nums
        prefix = DOC + "#" + path

        def inside(k, prefix=prefix):
            return k == prefix or k.startswith(prefix + "/")

        for seq, flags in (
            ("outgoing", {(True, True), (True, False)}),
            ("internal", {(True, True)}),
            ("external", {(True, False)}),
            ("incoming", {(False, True)}),
        ):
            keys = ("sourceKey", "targetKey", "attribute", "position")
            reference = [
                (e["sitePath"], *(e[k] for k in keys))
                for e in graph["references"]
                if (inside(e["sourceKey"]), inside(e["targetKey"])) in flags
            ]
            assert [
                (r["path"], *(r[k] for k in keys)) for r in selected[seq]
            ] == reference
        if path.endswith("/18"):
            assert (
                ex[0]["path"] == "/1/2/18/7/11/3/2"
                and ex[0]["section"] == "containment"
            )
            all_edges = [r for g in catalog["relationships"] for r in g["occurrences"]]
            for seq, n, flags in (
                ("outgoing", 107, {(True, True), (True, False)}),
                ("incoming", 2, {(False, True)}),
            ):
                naive = [
                    r
                    for r in all_edges
                    if (inside(r["sourceKey"]), inside(r["targetKey"])) in flags
                ]
                assert sum(a != b for a, b in zip(naive, selected[seq])) == n
            assert selected["outgoing"][0]["path"] == path + "/1"
    classes = by_section["constructs"][
        ids["identified", "{}packagedElement", U + "Class"],
    ]
    assert len(classes) == 301
    assert [index[classes[i]["key"]]["qualifiedName"] for i in (0, 72, 75)] == [
        "DG::RadialGradient",
        "UML::UseCases::Actor",
        "UML::UseCases::Include",
    ]
    assert [classes[i]["path"] for i in (72, 75)] == ["/1/2/18/3", "/1/2/18/6"]

    def links(path, role):
        return [
            index[e["targetKey"]]
            for e in graph["references"]
            if e["sourceKey"] == DOC + "#" + path and e["role"] == role
        ]

    p = "/1/2/18/7/10"
    assert [links(p, k)[0]["xmiId"] for k in ("type", "association")] == [
        "Classifier",
        "A_subject_useCase",
    ]
    assert (
        at(trees[DOC], p + "/3")["attributes"]["value"] == "*"
        and "value" not in at(trees[DOC], p + "/2")["attributes"]
    )
    supers = [
        r
        for r in index.values()
        if r["qualifiedName"] == "UML::StructuredClassifiers::Class::superClass"
    ]
    assert [(r["key"].rsplit("#", 1)[1], r["xmiId"], r["kind"]) for r in supers] == [
        ("/1/2/19/7/12", "Class-superClass", U + "Property"),
        ("/1/2/19/7/14", "Class-superClass.1", U + "Operation"),
    ]
    assert [r["xmiId"] for r in links("/1/2/29/65/8", "redefinedProperty")] == [
        "ActivityGroup-inActivity",
        "ActivityNode-activity",
    ]
    p = "/1/2/18/7/11"
    assert links(p, "bodyCondition")[0]["key"] == DOC + "#" + p + "/2"
    assert [at(trees[DOC], p + s)["element"] for s in ("/2/2/1", "/2/2/2")] == [
        "body",
        "language",
    ]
    assert all(at(trees[DOC], p + s)["text"] for s in ("/2/2/1", "/2/2/2"))
    return {
        "groups": sum(map(len, by_section.values())),
        "occurrences": sum(sum(map(len, g.values())) for g in by_section.values()),
        "examples": len(expected_examples),
        "packageQueries": 2,
        "navigationRoutes": 5,
    }
