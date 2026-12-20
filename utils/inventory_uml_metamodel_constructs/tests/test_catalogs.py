import copy
import json
from contextlib import ExitStack
from pathlib import Path

from consumer import accept
from support import InventoryCase, item, node, package

from utils.inventory_uml_metamodel_constructs.catalogs import (
    aggregate,
    attribute_variant,
    observations,
)
from utils.inventory_uml_metamodel_constructs.inputs import Inputs
from utils.inventory_uml_metamodel_constructs.verification import Expectations
from utils.resolve_uml_metamodel_references.common import Failure, read_yaml
from utils.resolve_uml_metamodel_references.profile import ID, IDREF


class CatalogTests(InventoryCase):
    def accepted(self):
        report = self.success()
        return accept(
            0,
            json.dumps(report),
            self.out,
            (self.graph / "references.yaml").read_bytes(),
        )

    def test_namespace_paths_and_literals(self):
        leaf = node(
            "body",
            {
                "xmlns": "urn:local",
                "x:type": "u:Comment",
                "type": "4",
                "other:type": "u:Property",
                "xmlns:other": "urn:other",
            },
            text="",
        )
        children = [
            node("body", text=" "),
            leaf,
            node("body", {"xmlns": "urn:different"}),
        ] + [node("body") for _ in range(7)]
        self.setup_docs(
            {"C#D": package("urn:docs", *children, item("1", "Property", type="1"))}
        )
        data = self.accepted()
        found = {
            r["path"]: (g, r)
            for g in data["constructs"]
            for r in g["occurrences"]
            if r["document"] == "test/C#D.yaml"
        }
        self.assertEqual(found["/1/1/2"][0]["element"], "{urn:local}body")
        self.assertEqual(found["/1/1/3"][0]["element"], "{urn:different}body")
        self.assertEqual(
            [found["/1/1/" + str(i)][1]["variant"] for i in (1, 2, 10)],
            ["nonempty", "empty", "absent"],
        )
        self.assertEqual(found["/1/1/11"][1]["key"], "test/C#D.yaml#/1/1/11")
        for g in data["constructs"]:
            self.assertEqual(sum(g["textStates"].values()), g["count"])
        for g in data["containment"]:
            self.assertIsNone(g["allowed"])
            self.assertEqual(g["source"], "observed")
            for r in g["occurrences"]:
                self.assertEqual(r["parentPath"], r["path"].rsplit("/", 1)[0])
        variants = {
            (r["path"], r["attribute"]): r["variant"]
            for g in data["attributes"]
            for r in g["occurrences"]
        }
        for attr, value in (
            ("x:type", "qname"),
            ("type", "integer"),
            ("other:type", "string"),
            ("xmlns", "namespace"),
        ):
            self.assertEqual(variants["/1/1/2", attr], value)
        for val, var in (
            ("", "empty"),
            ("false", "boolean"),
            ("true", "boolean"),
            ("True", "string"),
            ("-11", "integer"),
            ("+3.00", "decimal"),
            (".1", "string"),
            (" 2", "string"),
            ("2 ", "string"),
            ("*", "star"),
            ("１", "string"),
        ):
            self.assertEqual(attribute_variant("v", "{}v", val, {}), var)
        self.assertEqual(attribute_variant("any:id", ID, "1", {}), "id")
        self.assertEqual(attribute_variant("any:idref", IDREF, "1", {}), "reference")

    def test_empty_xml_forms(self):
        from utils.import_uml_metamodel import uml_document

        for value in (
            "<body/>",
            "<body></body>",
            "<body><![CDATA[]]></body>",
            "<body> </body>",
        ):
            raw, ids = uml_document.parse_xml(value.encode())
            imported = read_yaml(uml_document.render(raw, ids))
            self.assertEqual("text" in imported, value == "<body> </body>")
            if "text" in imported:
                self.assertEqual(imported["text"], " ")

    def test_mixed_and_no_reference_documents(self):
        data = self.accepted()
        stat = data["statistics"]
        self.assertEqual([d["references"] for d in stat["byDocument"]], [0, 1])
        self.assertEqual(
            stat["coverage"]["references"],
            {"expected": 1, "accounted": 1, "missing": 0, "extra": 0, "duplicates": 0},
        )
        self.assertEqual(set(stat["coverage"]["texts"].values()), {0})
        (group,) = data["relationships"]
        self.assertEqual(
            (
                group["count"],
                group["byMethod"]["LOCAL"],
                group["byEncoding"]["attribute"],
            ),
            (1, 1, 1),
        )
        (ex,) = [e for e in data["examples"] if e["section"] == "relationships"]
        self.assertEqual(
            (
                ex["document"],
                ex["path"],
                ex["attribute"],
                ex["position"],
                ex["targetKey"],
            ),
            ("test/B.yaml", "/1/1/1", "annotatedElement", 1, "test/B.yaml#/1/1"),
        )
        self.assertEqual(
            sum(
                e["section"] == "constructs" and e["variant"] == "absent"
                for e in data["examples"]
            ),
            len(data["constructs"]),
        )
        self.assertEqual(
            {
                r["attribute"]: r["variant"]
                for g in data["attributes"]
                for r in g["occurrences"]
                if r["path"] == "/1/1/1"
            }["annotatedElement"],
            "referenceList",
        )
        for ext, base in (("xml", "xmlDir"), ("yaml", "yamlDir")):
            (Path(self.pair[base]) / ("B." + ext)).unlink()
        self.setup_docs({"A": package("urn:A")})
        data = self.accepted()
        stat = data["statistics"]
        self.assertEqual(data["relationships"], [])
        self.assertEqual([d["references"] for d in stat["byDocument"]], [0])
        self.assertEqual(set(stat["coverage"]["references"].values()), {0})
        self.assertFalse(any(e["section"] == "relationships" for e in data["examples"]))

    def test_repeated_tokens_site_evidence_and_typed_child(self):
        c = item(
            "C",
            "Comment",
            children=[
                node(
                    "annotatedElement",
                    {
                        "xmlns:y": "http://www.omg.org/spec/XMI/20131001",
                        "y:idref": "P",
                        "y:type": "u:Package",
                    },
                )
            ]
            * 2,
            annotatedElement="P C P",
        )
        self.setup_docs({"B": package("urn:B", c)})
        data = self.accepted()
        edges = [
            r
            for g in data["relationships"]
            for r in g["occurrences"]
            if r["sourceKey"].startswith("test/B.yaml")
        ]
        self.assertEqual(len(edges), 5)
        self.assertEqual(sorted(r["position"] for r in edges), [1, 1, 1, 2, 3])
        self.assertEqual(
            sum("key" not in r and r["variant"]["encoding"] == "idref" for r in edges),
            2,
        )
        path = self.graph / "references.yaml"
        graph = read_yaml(path.read_bytes())
        with ExitStack() as stack:
            source = Inputs(self.receipt, stack)
            for field, value in (
                ("sourceKey", "bad"),
                ("targetKey", "bad"),
                ("role", "bad"),
                ("sitePath", "/1"),
                ("attribute", "bad"),
                ("token", "bad"),
                ("raw", "bad"),
                ("position", True),
            ):
                altered = copy.deepcopy(graph)
                altered["references"][0][field] = value
                with self.assertRaises(Failure):
                    observations(source.snap.yaml, altered, self.config)
            for field in graph["elements"][0]:
                altered = copy.deepcopy(graph)
                altered["elements"][0][field] = "bad"
                with self.assertRaises(Failure):
                    observations(source.snap.yaml, altered, self.config)

    def test_reject_compensated_assignment_and_reread(self):
        children = [
            item("same", "Class"),
            item("same", "Class"),
            item("third", "Class"),
            item("A", "Property"),
            item("B", "Property"),
            item("D", "Property"),
        ]
        self.setup_docs({"B": package("urn:B", *children)})
        with ExitStack() as stack:
            source = Inputs(self.receipt, stack)
            ids, rows = observations(source.snap.yaml, source.graph, self.config)
            audit = Expectations(source.snap.yaml, source.graph)
            for mutation in ("compensate", "extra", "swap"):
                changed = copy.deepcopy(rows)
                places = changed["constructs"]
                if mutation == "compensate":
                    places[-1] = places[-2]
                elif mutation == "extra":
                    places.append(places[-1])
                else:
                    a, b = places[-1], places[-4]
                    places[-1], places[-4] = (b[0], a[1]), (a[0], b[1])
                with self.assertRaises(Failure):
                    audit.before_aggregation(ids, changed)
            result = aggregate(ids, rows, source.snap.yaml)
            for edit in (
                "drop",
                "repeat",
                "reorder",
                "swap",
                "wrong-example",
                "later-example",
            ):
                changed = copy.deepcopy(result)
                groups = [g for g in changed["constructs"] if g["count"] >= 3]
                left, right = groups[0]["occurrences"], groups[1]["occurrences"]
                if edit == "drop":
                    left.pop()
                if edit == "repeat":
                    left[1] = left[2]
                if edit == "reorder":
                    left[1], left[2] = left[2], left[1]
                if edit == "swap":
                    left[1], right[1] = right[1], left[1]
                if edit.endswith("example"):
                    ex = next(
                        e
                        for e in changed["examples"]
                        if e["group"] == {"constructId": groups[0]["constructId"]}
                        and e["section"] == "constructs"
                    )
                    ex.update(right[0] if edit == "wrong-example" else left[1])
                with self.assertRaises(Failure):
                    audit.verify(changed)
