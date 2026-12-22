"""Acceptance of this particular seven-document supply, outside the resolver."""

import json
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from collections import Counter, defaultdict
from pathlib import Path
from xml.dom import minidom

import yaml
from consumer import accept
from fixtures import PUBLIC, ROOT, STOCK, U2, M, U, X, sha

SIZES = {
    "DC": (91, 0, 12, 45),
    "DG": (423, 0, 79, 264),
    "DI": (77, 0, 10, 59),
    "ptc-18-01-01": (6785, 3883, 200, 2432),
    "ptc-18-01-02": (17, 0, 0, 11),
    "ptc-18-01-03": (177, 0, 35, 177),
    "ptc-18-01-04": (427, 0, 67, 316),
}
CLASSES = {
    "annotatedElement": ["Comment"],
    "constrainedElement": ["Constraint"],
    "memberEnd": ["Association", "Extension"],
    "metamodelReference": ["Profile"],
    "redefinedProperty": ["Property"],
    "bodyCondition": ["Operation"],
    "general": ["Generalization"],
    "importedPackage": ["PackageImport"],
    "instance": ["InstanceValue"],
    "association": ["Property", "ExtensionEnd"],
    "type": ["Property", "ExtensionEnd", "Parameter", "InstanceValue"],
}


def load(data):
    return yaml.load(data, Loader=getattr(yaml, "CSafeLoader", yaml.SafeLoader))


def address(key):
    return key.rsplit("#", 1)


class StockTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        cls.root = Path(temp.name).resolve()
        for name in ("external", "import"):
            shutil.copytree(ROOT / name, cls.root / name)
        cls.config = cls.root / "utils/resolve_uml_metamodel_references" / STOCK.name
        cls.config.parent.mkdir(parents=True)
        shutil.copyfile(STOCK, cls.config)
        cls.out = cls.root / "resolved/omg/uml/2.5.1/metamodel/references.yaml"
        cls.run_a = subprocess.run(
            [PUBLIC, "--config", cls.config], capture_output=True, check=True
        )
        cls.report = json.loads(cls.run_a.stdout)
        cls.data = cls.out.read_bytes()
        cls.g = load(cls.data)
        cls.nodes = {n["key"]: n for n in cls.g["elements"]}
        cls.by_id = defaultdict(list)
        for k, n in cls.nodes.items():
            cls.by_id[address(k)[0], n["xmiId"]].append(k)
        cls.edges = defaultdict(list)
        for e in cls.g["references"]:
            cls.edges[e["sourceKey"]].append(e)
        cls.main = "uml/ptc-18-01-01.yaml"
        cls.config_data = load(cls.config.read_bytes())

    def test_every_xml_and_yaml_locator(self):
        g = self.g
        self.assertEqual(self.report["summary"], g["summary"])
        self.assertEqual(
            g["summary"],
            dict(
                documents=7,
                elements=7997,
                references=7590,
                duplicateGroups=8,
                byMethod=dict(
                    LOCAL=7176, OPERATION_SCOPE=10, URI_MAP=403, EXPLICIT_RULE=1
                ),
            ),
        )
        self.assertEqual(
            self.report["typeRuleCounts"],
            {"primitive-type-to-local": 94, "profile-class-to-uml": 34},
        )
        self.assertEqual(
            Counter(x["code"] for x in self.report["warnings"]),
            {"DUPLICATE_ID": 8, "EXPLICIT_RULE": 1},
        )
        expected = []
        elems = []
        total = 0

        def walk(x, y, doc, path, names, owner, ns):
            nonlocal total
            total += 1
            tag = x.tagName
            self.assertEqual(tag, y["element"])
            a = dict(x.attributes.items())
            self.assertEqual(a, y.get("attributes", {}))
            ns = dict(ns)
            for k, v in a.items():
                if k == "xmlns" or k.startswith("xmlns:"):
                    ns[k.partition(":")[2]] = v

            def q(word):
                prefix, sep, local = word.partition(":")
                return (
                    "{"
                    + ns.get(prefix if sep else "", "")
                    + "}"
                    + (local if sep else prefix)
                )

            xt = x.getAttributeNS(X, "type")
            kind = q(xt or tag)
            xid = x.getAttributeNS(X, "id")
            key = doc + "#" + path if xid else None
            name = a.get("name") or None
            if name:
                names = (*names, name)
            if xid:
                elems.append(
                    dict(
                        key=key,
                        xmiId=xid,
                        kind=kind,
                        name=name,
                        ownerKey=owner,
                        qualifiedName="::".join(names) if name else None,
                        containmentRole=tag if path.count("/") > 2 else None,
                    )
                )
            for k, v in sorted(a.items()):
                if (
                    x.getAttributeNode(k).namespaceURI == X
                    and x.getAttributeNode(k).localName == "idref"
                    or k == "href"
                ):
                    source, role, typ = owner, x.localName, q(xt) if xt else None
                elif kind in {
                    "{" + u + "}" + c for c in CLASSES.get(k, []) for u in (U, U2)
                } or (kind == "{" + M + "}Tag" and k == "element"):
                    source, role, typ = key, k, None
                else:
                    continue
                for pos, tok in enumerate(re.findall(r"[^ \r\n\t]+", v), 1):
                    expected.append((doc, source, role, path, k, v, pos, tok, typ))
            kids = [c for c in x.childNodes if c.nodeType == c.ELEMENT_NODE]
            self.assertEqual(len(kids), len(y.get("children", [])))
            for i, (child, yy) in enumerate(zip(kids, y.get("children", [])), 1):
                walk(child, yy, doc, f"{path}/{i}", names, key or owner, ns)

        for row in g["documents"]:
            doc = row["document"]
            pair = self.config_data["sets"][doc.split("/")[0]]
            x = (self.config.parent / pair["xmlDir"] / row["xml"]).read_bytes()
            y = (self.config.parent / pair["yamlDir"] / row["yaml"]).read_bytes()
            self.assertEqual((row["xmlSha256"], row["yamlSha256"]), (sha(x), sha(y)))
            start = len(expected)
            ne = len(elems)
            walk(
                minidom.parseString(x).documentElement, load(y), doc, "/1", (), None, {}
            )
            forms = Counter(
                "ref"
                if entry[4].endswith(":idref")
                else "href"
                if entry[4] == "href"
                else "attr"
                for entry in expected[start:]
            )
            self.assertEqual(
                (len(elems) - ne, forms["ref"], forms["href"], forms["attr"]),
                SIZES[Path(row["xml"]).stem],
            )
        self.assertEqual(total, 14004)
        self.assertEqual(elems, g["elements"])
        self.assertEqual(len(self.by_id), 7989)
        self.assertEqual(len(expected), len(g["references"]))
        bindings = {b["uri"]: b for b in self.config_data["bindings"]}
        href = Counter()
        for pos, edge in zip(expected, g["references"]):
            doc, src, role, path, attr, raw, num, tok, typ = pos
            self.assertEqual(
                [
                    edge[k]
                    for k in (
                        "sourceKey",
                        "role",
                        "sitePath",
                        "attribute",
                        "raw",
                        "position",
                        "token",
                    )
                ],
                [src, role, path, attr, raw, num, tok],
            )
            td = doc
            target_id = tok
            if attr == "href":
                uri, target_id = tok.split("#")
                td = bindings[uri]["document"]
                href[td] += 1
            candidates = self.by_id.get((td, target_id), [])
            method = "URI_MAP" if attr == "href" else "LOCAL"
            if len(candidates) > 1:

                def operation(k):
                    while k and not self.nodes[k]["kind"].endswith("}Operation"):
                        k = self.nodes[k]["ownerKey"]
                    return k

                self.assertEqual(edge["candidateKeys"], candidates)
                candidates = [k for k in candidates if operation(k) == operation(src)]
                method = "OPERATION_SCOPE"
            elif not candidates:
                self.assertEqual(
                    (self.nodes[src]["xmiId"], role, tok),
                    ("UML_mofTag0", "element", "UML"),
                )
                candidates = self.by_id[doc, "_0"]
                method = "EXPLICIT_RULE"
                self.assertEqual(edge["ruleId"], "uml-root-nsprefix")
            self.assertEqual(candidates, [edge["targetKey"]])
            self.assertEqual(edge["method"], method)
            self.assertEqual(edge.get("declaredType"), typ)
            if typ:
                actual = self.nodes[edge["targetKey"]]["kind"]
                self.assertEqual(edge["targetType"], actual)
                if actual != typ:
                    (match,) = [
                        m
                        for m in bindings[uri]["typeMappings"]
                        if m["from"] == typ and m["to"] == actual
                    ]
                    self.assertEqual(edge["typeRuleId"], match["ruleId"])
        self.assertEqual(sorted(href.values()), [22, 33, 53, 295])
        self.assertEqual(sum("declaredType" in e for e in g["references"]), 180)
        self.assertEqual(
            sum(
                e.get("declaredType") == e["targetType"]
                for e in g["references"]
                if "targetType" in e
            ),
            52,
        )
        self.assertEqual(
            len(
                {
                    (p[0], p[3], p[4])
                    for p in expected
                    if p[4] != "href" and not p[4].endswith(":idref")
                }
            ),
            3228,
        )

    def test_uml_semantic_examples_and_order(self):
        nodes = self.nodes

        def only(x, doc=None):
            (k,) = self.by_id[doc or self.main, x]
            return k

        def targets(k, role):
            return [
                nodes[e["targetKey"]]["xmiId"]
                for e in self.edges[k]
                if e["role"] == role
            ]

        def kind(n):
            return n["kind"].split("}", 1)[1]

        def owner_package(k):
            while k and kind(nodes[k]) != "Package":
                k = nodes[k]["ownerKey"]
            return k

        def kids(k, role):
            return [
                n
                for n in nodes.values()
                if n["ownerKey"] == k and n["containmentRole"] == role
            ]

        names = Counter(n["qualifiedName"] for n in nodes.values() if n["name"])
        self.assertEqual(
            (sum(names.values()), len(names), sum(v > 1 for v in names.values())),
            (3408, 3347, 53),
        )
        self.assertEqual(sum(n["name"] is None for n in nodes.values()), 4589)
        self.assertEqual(
            len([n for n in nodes.values() if n["name"] == "org.omg.xmi.schemaType"]), 5
        )
        self.assertEqual(
            Counter(kind(n) for n in nodes.values() if n["ownerKey"] is None),
            dict(Tag=12, Profile=1, Package=6),
        )
        for typ, expected in (
            ("Property", {"ownedAttribute": 815, "ownedEnd": 362}),
            ("ExtensionEnd", {"ownedEnd": 34}),
            ("OpaqueExpression", {"specification": 721, "defaultValue": 5}),
        ):
            self.assertEqual(
                Counter(n["containmentRole"] for n in nodes.values() if kind(n) == typ),
                expected,
            )
        self.assertEqual(
            targets(only("StructuredActivityNode-activity"), "redefinedProperty"),
            ["ActivityGroup-inActivity", "ActivityNode-activity"],
        )
        self.assertEqual(
            targets(only("Include-includingCase"), "subsettedProperty"),
            ["DirectedRelationship-source", "NamedElement-namespace"],
        )
        self.assertEqual(targets(only("UseCase-subject"), "type"), ["Classifier"])
        self.assertEqual(
            targets(only("UseCase-subject"), "association"), ["A_subject_useCase"]
        )
        self.assertEqual(
            targets(only("A_subject_useCase"), "memberEnd"),
            ["UseCase-subject", "Classifier-useCase"],
        )
        self.assertNotEqual(
            owner_package(only("UseCase-subject")),
            owner_package(only("Classifier-useCase")),
        )
        self.assertEqual(
            [
                e["position"]
                for e in self.edges[only("A_subject_useCase")]
                if e["role"] == "memberEnd"
            ],
            [1, 1],
        )
        prop = only("ObjectNode-ordering")
        (dv,) = kids(prop, "defaultValue")
        self.assertEqual(targets(prop, "type"), targets(dv["key"], "type"))
        self.assertEqual(targets(prop, "type"), ["ObjectNodeOrderingKind"])
        self.assertEqual(
            targets(dv["key"], "instance"), ["ObjectNodeOrderingKind-FIFO"]
        )
        self.assertFalse(targets(prop, "instance"))
        for name, base in (("UMLStyle", "Style"), ("UMLDiagram", "Diagram")):
            k = only(name, "uml/ptc-18-01-04.yaml")
            found = [
                e["targetKey"]
                for n in kids(k, "generalization")
                for e in self.edges[n["key"]]
                if e["role"] == "general"
            ]
            self.assertIn(only(base, "dd/DI.yaml"), found)
        all_edges = self.g["references"]
        counts = Counter(e["role"] for e in all_edges)
        self.assertEqual(len(counts), 15)
        self.assertEqual(
            [
                counts[k]
                for k in (
                    "redefinedProperty",
                    "subsettedProperty",
                    "redefinedOperation",
                    "instance",
                    "type",
                    "bodyCondition",
                    "precondition",
                )
            ],
            [91, 610, 53, 15, 1507, 202, 23],
        )
        self.assertEqual(
            Counter(
                e["attribute"] for e in all_edges if e["role"] == "redefinedProperty"
            ),
            {"xmi:idref": 58, "href": 11, "redefinedProperty": 22},
        )
        pairs = Counter(
            (e["sourceKey"], e["targetKey"])
            for e in all_edges
            if e["role"] == "memberEnd"
        )
        self.assertEqual(
            pairs,
            Counter(
                (e["targetKey"], e["sourceKey"])
                for e in all_edges
                if e["role"] == "association"
            ),
        )
        self.assertEqual(sum(pairs.values()), 984)
        assoc = defaultdict(list)
        for e in all_edges:
            if e["role"] == "memberEnd":
                assoc[e["sourceKey"]].append(e)
            if e["role"] in ("bodyCondition", "precondition"):
                n = nodes[e["targetKey"]]
                self.assertEqual(
                    (n["ownerKey"], n["containmentRole"], kind(n)),
                    (e["sourceKey"], "ownedRule", "Constraint"),
                )
        forms = Counter()
        cross = 0
        for k, edges in assoc.items():
            self.assertEqual(len(edges), 2)
            forms[kind(nodes[k]), edges[0]["attribute"]] += 1
            if (
                k.startswith(self.main + "#")
                and len({owner_package(e["targetKey"]) for e in edges}) == 2
            ):
                cross += 1
        self.assertEqual(
            forms,
            {
                ("Association", "xmi:idref"): 418,
                ("Association", "memberEnd"): 40,
                ("Extension", "memberEnd"): 34,
            },
        )
        self.assertEqual(cross, 16)
        raw = load(
            (
                self.config.parent
                / self.config_data["sets"]["uml"]["yamlDir"]
                / "ptc-18-01-01.yaml"
            ).read_bytes()
        )

        def at(k):
            t = raw
            for i in address(k)[1].split("/")[2:]:
                t = t["children"][int(i) - 1]
            return t

        unions = Counter(
            at(k)["element"]
            for k in nodes
            if k.startswith(self.main + "#")
            and at(k).get("attributes", {}).get("isDerivedUnion") == "true"
        )
        self.assertEqual(unions, dict(ownedEnd=10, ownedAttribute=22))
        defaults = Counter(
            kind(nodes[e["sourceKey"]])
            for e in all_edges
            if e["role"] == "type"
            and nodes[e["sourceKey"]]["containmentRole"] == "defaultValue"
            and e["attribute"] in ("xmi:idref", "href")
        )
        self.assertEqual(
            defaults, dict(LiteralBoolean=14, LiteralString=2, OpaqueExpression=5)
        )
        same = [
            n
            for n in nodes.values()
            if n["qualifiedName"] == "UML::StructuredClassifiers::Class::superClass"
        ]
        self.assertEqual({kind(n) for n in same}, {"Property", "Operation"})
        params = Counter()
        total = 0
        for k, n in nodes.items():
            if kind(n) != "Operation":
                continue
            children = kids(k, "ownedParameter")
            total += len(children)
            for i, child in enumerate(children, 1):
                if at(child["key"]).get("attributes", {}).get("direction") == "return":
                    params[i] += 1
            if n["xmiId"] == "FinalState-isConsistentWith":
                self.assertEqual(children[0]["name"], "redefiningElement")
            if "::State::isConsistentWith" in str(n["qualifiedName"]):
                self.assertEqual(children[0]["name"], "result")
        self.assertEqual((total, params), (260, {1: 200, 2: 5}))
        for k in self.by_id[self.main, "State-isConsistentWith"]:
            branch = [a for a in nodes if a == k or a.startswith(k + "/")]
            self.assertEqual(len(branch), 8)
            self.assertEqual(
                Counter(e["method"] for a in branch for e in self.edges[a]),
                dict(OPERATION_SCOPE=5, LOCAL=2, URI_MAP=1),
            )
        uc = [
            k
            for k, n in nodes.items()
            if kind(n) == "Constraint"
            and str(n["qualifiedName"]).startswith("UML::UseCases::")
        ]
        self.assertEqual(len(uc), 9)
        bodies = []
        for k in uc:
            (expr,) = kids(k, "specification")
            (body,) = [
                n["text"] for n in at(expr["key"])["children"] if n["element"] == "body"
            ]
            bodies.append(body)
            self.assertFalse(self.edges[expr["key"]])
        self.assertTrue(any("uc.allIncludedUseCases()" in b for b in bodies))
        self.assertEqual(
            targets(only("Behavior-behavioredClassifier"), "precondition"),
            ["Behavior-behavioredClassifier-spec"],
        )
        adjacent = defaultdict(set)
        for a, b in [
            *pairs,
            *[(e["sourceKey"], e["targetKey"]) for e in all_edges],
            *[(k, n["ownerKey"]) for k, n in nodes.items() if n["ownerKey"]],
        ]:
            adjacent[a].add(b)
            adjacent[b].add(a)
        todo = [next(iter(nodes))]
        seen = set()
        while todo:
            k = todo.pop()
            if k not in seen:
                seen.add(k)
                todo.extend(adjacent[k] - seen)
        self.assertEqual(seen, set(nodes))

    def test_negative_bindings_and_external_ambiguity(self):
        for what, code, count in (
            ("DI", "UNKNOWN_URI", 22),
            ("exception", "MISSING_TARGET", 1),
            ("outside", "AMBIGUOUS_TARGET", 1),
        ):
            cfg = load(self.config.read_bytes())
            dst = self.root / what
            if what == "DI":
                cfg["bindings"] = [
                    b for b in cfg["bindings"] if not b["uri"].endswith("/DI.xmi")
                ]
            elif what == "exception":
                cfg["exceptions"] = []
            else:
                x, y = self.root / "amb-xml", self.root / "amb-yaml"
                pair = cfg["sets"]["uml"]
                shutil.copytree(self.config.parent / pair["xmlDir"], x)
                shutil.copytree(self.config.parent / pair["yamlDir"], y)
                xml = x / "ptc-18-01-01.xml"
                src = xml.read_bytes().replace(
                    b'type="Classifier" association="A_subject_useCase"',
                    b'type="State-isConsistentWith" association="A_subject_useCase"',
                )
                if src == xml.read_bytes():
                    src, n = re.subn(
                        rb'(xmi:id="UseCase-subject"[^>]*?type=")Classifier(")',
                        rb"\1State-isConsistentWith\2",
                        src,
                    )
                    self.assertEqual(n, 1)
                xml.write_bytes(src)
                # Reimport through the real importer on its expected mirror paths.
                xx = self.root / "supply/external/amb"
                yy = self.root / "supply/import/amb"
                xx.parent.mkdir(parents=True)
                x.rename(xx)
                subprocess.run(
                    [
                        sys.executable,
                        ROOT / "utils/import_uml_metamodel/import_uml_metamodel.py",
                        "--input-dir",
                        xx,
                        "--output-dir",
                        yy,
                    ],
                    capture_output=True,
                    check=True,
                )
                pair.update(xmlDir=str(xx), yamlDir=str(yy))
            cfgpath = self.config.with_name(what + ".yaml")
            cfgpath.write_text(json.dumps(cfg))
            run = subprocess.run(
                [PUBLIC, "--config", cfgpath, "--output-dir", dst], capture_output=True
            )
            self.assertNotEqual(run.returncode, 0)
            report = json.loads(run.stdout)
            self.assertEqual(
                Counter(e["code"] for e in report["errors"]), {code: count}
            )
            self.assertEqual(report["summary"]["failed"], count)
            self.assertFalse((dst / "references.yaml").exists())

    def test_temporal_change_with_reimport(self):
        base = self.root / "updated"
        for name in ("external", "import", "utils"):
            shutil.copytree(self.root / name, base / name)
        cfg = base / "utils/resolve_uml_metamodel_references" / STOCK.name
        run_a = subprocess.run(
            [PUBLIC, "--config", cfg], capture_output=True, check=True
        )
        p = base / "resolved/omg/uml/2.5.1/metamodel/references.yaml"
        self.assertEqual(p.read_bytes(), self.data)
        saved = base / "saved.json"
        saved.write_bytes(run_a.stdout)
        for data in (run_a.stdout, saved.read_bytes()):
            accept(run_a.returncode, data, p, cfg, cfg.parent)
        x = base / "external/omg/uml/2.5.1/metamodel/ptc-18-01-01.xml"
        changed, n = re.subn(
            rb'(xmi:id="Extend-extensionLocation-_upperValue"\s+value=")\*(")',
            rb"\g<1>2\2",
            x.read_bytes(),
        )
        self.assertEqual(n, 1)
        x.write_bytes(changed)
        subprocess.run(
            [
                sys.executable,
                ROOT / "utils/import_uml_metamodel/import_uml_metamodel.py",
                "--input-dir",
                x.parent,
            ],
            capture_output=True,
            check=True,
        )
        for data in (run_a.stdout, saved.read_bytes()):
            with self.assertRaises(ValueError):
                accept(0, data, p, cfg, cfg.parent)
        run = subprocess.run([PUBLIC, "--config", cfg], capture_output=True, check=True)
        p = base / "resolved/omg/uml/2.5.1/metamodel/references.yaml"
        actual, _, streams = accept(run.returncode, run.stdout, p, cfg, cfg.parent)
        g = load(actual)
        self.assertEqual(
            (g["elements"], g["references"]), (self.g["elements"], self.g["references"])
        )
        self.assertNotEqual(g["inputs"], self.g["inputs"])
        self.assertNotEqual(g["documents"], self.g["documents"])
        t = load(streams[self.main])
        (key,) = self.by_id[self.main, "Extend-extensionLocation-_upperValue"]
        for i in address(key)[1].split("/")[2:]:
            t = t["children"][int(i) - 1]
        self.assertEqual(t["attributes"]["value"], "2")
        (prop,) = self.by_id[self.main, "Extend-extensionLocation"]
        self.assertEqual(
            [
                self.nodes[e["targetKey"]]["xmiId"]
                for e in self.edges[prop]
                if e["role"] == "type"
            ],
            ["ExtensionPoint"],
        )
