import json

from fixtures import U2, Fixture, U, item, node, tree

from utils.resolve_uml_metamodel_references.profile import Model
from utils.resolve_uml_metamodel_references.resolution import Resolver


def op(xid="O", *extra):
    return item(
        xid,
        "Operation",
        [
            node("precondition", {"x:idref": "rule"}),
            item("rule", "Constraint", element="ownedRule", constrainedElement="O O"),
            item("comment", "Comment", annotatedElement="O"),
            item("param", "Parameter", element="ownedParameter", type="root"),
            *extra,
        ],
        bodyCondition="rule",
    )


class ResolutionTests(Fixture):
    def binding(self, uri="urn:test", doc="uml/a.yaml", **kw):
        b = dict(uri=uri, document=doc, packageUri="urn:pkg", **kw)
        self.rules["bindings"].append(b)
        self.save()
        return b

    def test_local_forward_reciprocal_and_missing_in_other_doc(self):
        self.pair(
            "uml",
            {
                "a": tree(
                    item("P", "Property", type="C"), item("C", "Property", type="P")
                ),
                "z": tree(item("C"), item("Z")),
            },
        )
        g = self.graph()
        self.assertEqual(len(g["references"]), 2)
        for e in g["references"]:
            self.assertTrue(e["targetKey"].startswith("uml/a.yaml#"))
        self.pair(
            "uml", {"a": tree(item("P", "Property", type="Z")), "z": tree(item("Z"))}
        )
        self.failure("resolution", "MISSING_TARGET")

    def test_scope_and_order_independent_of_registration(self):
        doc = tree(op(), op())
        m = Model({"uml/a.yaml": json.dumps(doc)})

        def resolve():
            r = Resolver(m, self.rules)
            edges = r.resolve()
            self.assertFalse(r.errors)
            self.assertEqual(sum(e["method"] == "OPERATION_SCOPE" for e in edges), 10)
            self.assertEqual(len(edges), 12)
            self.assertEqual(len({n["key"] for n in m.elements}), 9)
            return edges

        a = resolve()
        for candidates in m.ids.values():
            candidates.reverse()
        self.assertEqual(a, resolve())
        for edge in a:
            if edge["method"] == "OPERATION_SCOPE":
                self.assertEqual(
                    edge["sourceKey"].split("/")[:5], edge["targetKey"].split("/")[:5]
                )
        for third in (
            item("outside", "Comment", annotatedElement="O"),
            item("outside", "Property", type="O"),
            item("third", "Operation", bodyCondition="rule"),
        ):
            self.pair("uml", {"a": tree(op(), op(), third)})
            r = self.failure("resolution", "AMBIGUOUS_TARGET")
            self.assertEqual(len(r["errors"][-1]["candidateKeys"]), 2)
        self.binding()
        self.pair(
            "uml",
            {"a": tree(op("O", node("precondition", {"href": "urn:test#rule"})), op())},
        )
        self.failure("resolution", "AMBIGUOUS_TARGET")

    def test_role_ownership_after_selection(self):
        for repeated in (False, True):
            ops = [
                item(
                    "O",
                    "Operation",
                    [item("target", "Parameter", element="ownedParameter")],
                    bodyCondition="target",
                )
            ]
            if repeated:
                ops.append(
                    item(
                        "O2",
                        "Operation",
                        [item("target", "Constraint", element="ownedRule")],
                    )
                )
            self.pair("uml", {"a": tree(*ops)})
            self.failure("resolution", "INVALID_ROLE_TARGET")
        self.pair("uml", {"a": tree(op("O", item("rule", "Parameter")))})
        self.failure("resolution", "AMBIGUOUS_TARGET")
        for role, wrong in (
            ("annotatedElement", "Constraint"),
            ("constrainedElement", "Comment"),
        ):
            for tag in (
                wrong,
                "Comment" if role == "annotatedElement" else "Constraint",
            ):
                target = "O" if tag == wrong else "notOp"

                def subtree():
                    return item(
                        "O",
                        "Operation",
                        [
                            item("s", tag, [node(role, {"x:idref": target})]),
                            item("notOp"),
                        ],
                    )

                self.pair("uml", {"a": tree(subtree(), subtree())})
                self.failure("resolution", "INVALID_ROLE_TARGET")
        self.pair(
            "uml",
            {
                "a": tree(
                    item("A"),
                    item("s", "Comment", annotatedElement="A"),
                    item("c", "Constraint", constrainedElement="A"),
                )
            },
        )
        self.graph()
        self.binding()
        self.pair(
            "uml",
            {
                "a": tree(
                    item(
                        "O",
                        "Operation",
                        [node("precondition", {"href": "urn:test#rule"})],
                    ),
                    item(
                        "O2",
                        "Operation",
                        [item("rule", "Constraint", element="ownedRule")],
                    ),
                )
            },
        )
        self.failure("resolution", "INVALID_ROLE_TARGET")

    def test_href_precedence_and_exact_uri(self):
        self.binding(onlyIds=["A", "wild", "double"])

        def call(raw):
            self.pair(
                "uml",
                {
                    "a": tree(
                        item("P", children=[node("type", {"href": raw})]),
                        item("A"),
                        item("double"),
                        item("double"),
                        item("other"),
                        item("dupe"),
                        item("dupe"),
                    )
                },
            )
            return self.call()

        for raw, code, size in (
            ("urn:test#", "INVALID_REFERENCE", 0),
            ("u#A#A", "INVALID_REFERENCE", 0),
            ("urn:test2#A", "UNKNOWN_URI", 0),
            ("http://x/20161101/model.xmi#A", "UNKNOWN_URI", 0),
            ("urn:test#never", "FRAGMENT_NOT_ALLOWED", 0),
            ("urn:test#other", "FRAGMENT_NOT_ALLOWED", 0),
            ("urn:test#dupe", "FRAGMENT_NOT_ALLOWED", 0),
            ("urn:test#wild", "MISSING_TARGET", 0),
            ("urn:test#double", "AMBIGUOUS_TARGET", 2),
        ):
            with self.subTest(raw=raw):
                (e,) = call(raw)["errors"]
                self.assertEqual((e["code"], len(e["candidateKeys"])), (code, size))
        self.assertEqual(call("urn:test#A")["status"], "PASS")

    def test_type_rules_and_member_end_boundary(self):
        kind1 = "{" + U + "}Class"
        kind2 = "{" + U2 + "}Class"
        rule = {"ruleId": "legacy", "from": kind1, "to": kind2}
        b = self.binding(doc="uml/z.yaml", typeMappings=[rule])
        self.binding(uri="urn:other", doc="uml/z.yaml")

        def docs(attr, typ, **target):
            return {
                "a": tree(
                    item("C"),
                    item(
                        "S",
                        "Association",
                        [
                            node(
                                "memberEnd",
                                {**attr, **({"x:type": "u:" + typ} if typ else {})},
                            )
                        ],
                    ),
                ),
                "z": tree(item("C", **target), ns=U2),
            }

        for attr, typ, expected in (
            ({"x:idref": "C"}, None, "LOCAL"),
            ({"x:idref": "C"}, "Class", "LOCAL"),
            ({"x:idref": "C"}, "Property", "TYPE_MISMATCH"),
            ({"href": "urn:test#C"}, "Class", "URI_MAP"),
            ({"href": "urn:other#C"}, "Class", "TYPE_MISMATCH"),
            ({"href": "urn:test#C"}, "Property", "TYPE_MISMATCH"),
        ):
            self.pair("uml", docs(attr, typ))
            if expected == "TYPE_MISMATCH":
                self.failure("resolution", expected)
            else:
                (edge,) = self.graph()["references"]
                self.assertEqual(edge["method"], expected)
                self.assertEqual("declaredType" in edge, bool(typ))
                self.assertEqual("typeRuleId" in edge, expected == "URI_MAP")
        b["typeMappings"] = [dict(rule, **{"from": kind2, "to": kind1})]
        self.save()
        self.pair("uml", docs({"href": "urn:test#C"}, "Class"))
        self.failure("resolution", "TYPE_MISMATCH")
        self.pair(
            "uml",
            {
                "a": tree(
                    item(
                        "op",
                        "Operation",
                        [
                            node(
                                "precondition",
                                {"href": "urn:test#C", "x:type": "u:Property"},
                            )
                        ],
                    )
                ),
                "z": tree(item("C"), ns=U2),
            },
        )
        r = self.failure("resolution", "INVALID_ROLE_TARGET")
        self.assertEqual(
            {e["code"] for e in r["errors"]}, {"TYPE_MISMATCH", "INVALID_ROLE_TARGET"}
        )
        self.assertEqual(r["summary"]["failed"], 1)

    def test_addressed_mof_exception(self):
        name = "org.omg.xmi.nsPrefix"
        rule = dict(
            ruleId="tag",
            document="uml/a.yaml",
            sourceId="T",
            sourceName=name,
            raw="Root",
            targetId="root",
            targetName="Root",
            reason="fixture",
        )

        def tag(n=name, value="Root"):
            return node("m:Tag", {"x:id": "T", "name": n, "element": value})

        def case(doc, rules):
            self.pair("uml", {"a": doc})
            self.rules["exceptions"] = rules
            self.save()

        good = tree(top=[tag()])
        case(good, [rule])
        self.assertEqual(self.graph()["references"][0]["ruleId"], "tag")
        case(good, [])
        self.failure("resolution", "MISSING_TARGET")
        for doc, rs in (
            (
                tree(top=[tag("org.omg.xmi.schemaType")]),
                [dict(rule, sourceName="org.omg.xmi.schemaType")],
            ),
            (tree(tag()), [rule]),
            (tree(item("T"), top=[tag()]), [rule]),
            (tree(item("root"), top=[tag()]), [rule]),
            (tree(top=[tag(value="root")]), [rule]),
            (good, [dict(rule, raw="other")]),
            (good, [dict(rule, targetId="Root")]),
            (good, [dict(rule, sourceId="missing")]),
            (good, [rule, dict(rule, ruleId="duplicate")]),
        ):
            case(doc, rs)
            self.failure("resolution", "INVALID_EXCEPTION")
