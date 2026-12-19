import json

from fixtures import U2, Fixture, U, X, item, node, sha, tree

from utils.resolve_uml_metamodel_references.common import Failure
from utils.resolve_uml_metamodel_references.profile import Model


class ProfileTests(Fixture):
    def test_namespace_rebinding_order_and_optional_names(self):
        root = tree(
            item("C", name="A"),
            node(
                "wrapper",
                children=[
                    node(
                        "u:ownedEnd",
                        {
                            "xmlns:u": U2,
                            "xmlns:z": X,
                            "z:id": "C",
                            "z:type": "u:Property",
                            "name": "A",
                        },
                    )
                ],
            ),
            item("N"),
            node("x:documentation", {"xmlns:x": "urn:other"}, text="C"),
        )
        m = Model(
            {"first/a#b.yaml": json.dumps(root), "second/a.yaml": json.dumps(root)}
        )
        self.assertEqual(len(m.elements), 8)
        a, b = m.ids["first/a#b.yaml", "C"]
        self.assertEqual((a.path, b.path), ("/1/1/1", "/1/1/2/1"))
        self.assertEqual(b.record["kind"], "{" + U2 + "}Property")
        self.assertEqual(b.record["containmentRole"], "u:ownedEnd")
        self.assertEqual(b.record["ownerKey"], "first/a#b.yaml#/1/1")
        self.assertEqual(a.record["qualifiedName"], b.record["qualifiedName"])
        self.assertIsNone(m.elements[3]["name"])
        self.assertIsNone(m.elements[3]["qualifiedName"])
        self.assertEqual(b.record["key"].rsplit("#", 1), ["first/a#b.yaml", b.path])
        self.assertFalse(m.sites)

    def test_invalid_nodes(self):
        for raw in (
            "element: a\nelement: b",
            '{"element":4}',
            "{}",
            json.dumps(tree(item("bad id"))),
            json.dumps(tree(item(""))),
            json.dumps(tree(node("missing:q"))),
            json.dumps(tree(node("a", {"v": 4}))),
            json.dumps(tree(node("a", text=3))),
            json.dumps(tree(node("a", children=[4]))),
        ):
            with self.subTest(raw=raw), self.assertRaises(Failure):
                Model({"k/a.yaml": raw})

    def test_profile_document_boundary(self):
        pkg = node("u:Package", {"x:id": "root", "URI": "urn:t"})
        cases = [
            node("root"),
            node("x:XMI", {"xmlns:x": U}),
            node("x:XMI", {"xmlns:x": X}),
            tree(top=[pkg]),
            tree(top=[node("unknown")]),
        ]
        for field, val in (
            ("x:id", None),
            ("URI", None),
            ("URI", "  "),
            ("x:type", "u:Class"),
        ):
            n = tree()
            if val is None:
                del n["children"][0]["attributes"][field]
            else:
                n["children"][0]["attributes"][field] = val
            cases.append(n)
        for doc in cases:
            for docs in ({"a": doc}, {"a": tree(), "z": doc}):
                self.pair("uml", docs)
                r = self.failure("index", "UNSUPPORTED_DOCUMENT")
                self.assertTrue(r["errors"][0]["sitePath"].startswith("/1"))
                self.assertIsNone(r["summary"]["references"])
                self.assertFalse((self.out / "references.yaml").exists())
            (self.base / "uml/xml/z.xml").unlink()
        for ns in (U, U2):
            for typ in ("Package", "Profile"):
                doc = tree(type=typ, ns=ns)
                doc["children"].insert(0, node("documentation"))
                doc["children"].extend([node("m:Tag"), node("m:Tag")])
                self.pair("uml", {"a": doc})
                self.assertEqual(self.graph()["summary"]["references"], 0)
                doc["children"][1]["children"] = [node("u:Package", {"x:id": "nested"})]
                self.pair("uml", {"a": doc})
                self.assertEqual(len(self.graph()["elements"]), 2)

    def test_all_attribute_forms_and_order(self):
        tables = {
            "Comment": "annotatedElement",
            "Constraint": "constrainedElement",
            "Association": "memberEnd",
            "Extension": "memberEnd",
            "Profile": "metamodelReference",
            "Operation": "bodyCondition",
            "Generalization": "general",
            "PackageImport": "importedPackage",
            "InstanceValue": "instance type",
            "Property": "redefinedProperty association type",
            "ExtensionEnd": "association type",
            "Parameter": "type",
        }
        many = {
            "annotatedElement",
            "constrainedElement",
            "memberEnd",
            "metamodelReference",
            "redefinedProperty",
        }
        children = []
        for kind, roles in tables.items():
            children.append(
                item(
                    kind,
                    kind,
                    **{
                        r: (" A\tB\nA\r" if r in many else " C ") for r in roles.split()
                    },
                )
            )
        root = tree(*children, top=[node("m:Tag", {"x:id": "T", "element": "root"})])
        m = Model({"k/a": json.dumps(root)})
        for site in m.sites:
            self.assertIs(site.node, site.source)
            self.assertEqual(site.raw, site.node.attrs[site.attribute])
            self.assertEqual(site.role, site.attribute)
            self.assertEqual(site.token, site.raw.split()[site.position - 1])
        for kind, roles in tables.items():
            expected = [
                (r, i)
                for r in sorted(roles.split())
                for i in range(1, 4 if r in many else 2)
            ]
            self.assertEqual(
                [
                    (s.role, s.position)
                    for s in m.sites
                    if s.source.record["xmiId"] == kind
                ],
                expected,
            )
        self.assertEqual(m.sites[-1].role, "element")

    def test_children_and_invalid_source(self):
        roles = [
            "annotatedElement",
            "constrainedElement",
            "general",
            "importedPackage",
            "memberEnd",
            "precondition",
            "redefinedOperation",
            "redefinedProperty",
            "subsettedProperty",
            "type",
        ]
        for attr, tok in (("x:idref", "A"), ("href", "urn:test#A")):
            doc = tree(item("A", children=[node(r, {attr: tok}) for r in roles]))
            m = Model({"d": json.dumps(doc)})
            self.assertEqual(
                [
                    (
                        s.role,
                        s.attribute,
                        s.token,
                        s.position,
                        s.node.path,
                        s.source.record["xmiId"],
                    )
                    for s in m.sites
                ],
                [(r, attr, tok, 1, f"/1/1/1/{i}", "A") for i, r in enumerate(roles, 1)],
            )
        for bad in (
            node("unknown", {"href": "u#a"}),
            node("type", {"x:idref": "a", "href": "u#a"}),
            node("type", {"x:id": "child", "x:idref": "a"}),
            node("p", children=[node("type", {"x:idref": "a"})]),
            node("a", {"x:type": "u:Property", "type": "A"}),
        ):
            self.pair("uml", {"a": tree(item("A", children=[bad]))})
            r = self.failure("index", "INVALID_PROFILE")
            self.assertEqual(list(r["summary"].values()), [None] * 3)
            self.assertIsNone(r["typeRuleCounts"])

    def test_physical_order_and_containment(self):
        for flag in ({}, {"isOrdered": "false"}, {"isOrdered": "true"}):
            children = [node("other") for _ in range(10)]
            children[1] = item(
                "return", "Parameter", element="ownedParameter", direction="return"
            )
            children[9] = item("arg", "Parameter", element="ownedParameter")
            for reverse in (False, True):
                if reverse:
                    children[1], children[9] = children[9], children[1]
                doc = tree(
                    item("O", "Operation", children, **flag),
                    item("C"),
                    item(
                        "S",
                        "Association",
                        [node("memberEnd", {"x:idref": "C"}) for _ in range(2)],
                        **flag,
                    ),
                    item("L", "Association", memberEnd="C root C", **flag),
                    *[
                        item(s, k, element=s)
                        for s, k in (
                            ("ownedEnd", "Property"),
                            ("ownedAttribute", "Property"),
                            ("defaultValue", "OpaqueExpression"),
                            ("specification", "OpaqueExpression"),
                        )
                    ],
                )
                self.pair("uml", {"a#b": doc})
                (self.base / "uml/xml/a.xml").unlink(missing_ok=True)
                g = self.graph()
                self.assertEqual(
                    [
                        r["xmiId"]
                        for r in g["elements"]
                        if r["containmentRole"] == "ownedParameter"
                    ],
                    ["arg", "return"] if reverse else ["return", "arg"],
                )
                self.assertIsNone(g["elements"][0]["containmentRole"])
                self.assertEqual(
                    [r["containmentRole"] for r in g["elements"][-4:]],
                    ["ownedEnd", "ownedAttribute", "defaultValue", "specification"],
                )
                self.assertEqual(
                    [e["position"] for e in g["references"]], [1, 1, 1, 2, 3]
                )
                self.assertNotEqual(
                    g["references"][0]["sitePath"], g["references"][1]["sitePath"]
                )

    def test_invalid_positions_are_counted(self):
        for raw in ("", " \t\r\n", "A B"):
            for attr in ("type", "x:idref", "href"):
                owner = (
                    item("P", "Property", **{"type": raw})
                    if attr == "type"
                    else item("P", children=[node("type", {attr: raw})])
                )
                self.pair("uml", {"a": tree(owner)})
                r = self.failure("resolution", "INVALID_REFERENCE")
                (e,) = r["errors"]
                self.assertEqual(
                    (e["raw"], e["candidateKeys"], e["position"]), (raw, [], 1)
                )
                self.assertEqual(r["summary"], dict(references=1, resolved=0, failed=1))
        self.pair(
            "uml",
            {
                "a": tree(
                    item("A", "Property", type="A B"),
                    item("L", "Association", memberEnd="   "),
                    item("P", "Property", type="C"),
                    item("C"),
                )
            },
        )
        r = self.failure("resolution", "INVALID_REFERENCE")
        self.assertEqual(len(r["errors"]), 2)
        self.assertEqual(list(r["summary"].values()), [3, 1, 2])

    def test_comments_affect_snapshot_only(self):
        _, folder = self.pair(
            "uml", {"a": tree(item("A"), item("A"), item("S", "Property", type="root"))}
        )
        a = self.graph()
        r1 = self.call()
        y = folder / "a.yaml"
        y.write_bytes(b"# duplicate annotation\n" + y.read_bytes())
        self.failure("inputs")
        path = folder / ".import-manifest.json"
        m = json.loads(path.read_bytes())
        m["files"][0]["yamlSha256"] = sha(y.read_bytes())
        path.write_text(json.dumps(m))
        b = self.graph()
        self.assertEqual(
            (a["elements"], a["references"], r1["warnings"]),
            (b["elements"], b["references"], self.call()["warnings"]),
        )
        self.assertNotEqual(a["inputs"], b["inputs"])
        self.assertNotEqual(a["documents"], b["documents"])
