import copy
import json
from pathlib import Path

import yaml
from consumer import accept, at, open_document, open_graph
from consumer import package as select
from support import InventoryCase, item, node, package, sha

from utils.resolve_uml_metamodel_references.common import read_yaml


class ConsumerTests(InventoryCase):
    def setUp(self):
        super().setUp()
        self.report = self.success()
        self.graph_data = (self.graph / "references.yaml").read_bytes()
        self.files = self.contents()

    def read(self, report=None, files=None, graph=None, folder=None, code=0, **kwargs):
        return accept(
            code,
            json.dumps(self.report if report is None else report),
            folder or self.out,
            self.graph_data if graph is None else graph,
            read=(self.files if files is None else files).__getitem__,
            **kwargs,
        )

    def test_receipt_identity_and_statistic_race(self):
        self.read()
        for key in self.report:
            r = dict(self.report)
            del r[key]
            with self.assertRaises((KeyError, ValueError)):
                self.read(report=r)
        r = copy.deepcopy(self.report)
        r["totals"]["references"] += 1
        for kwargs in (
            {"report": r},
            {"graph": self.graph_data + b" "},
            {"folder": self.root / "other"},
            {"code": False},
            {"versions": {}},
        ):
            with self.assertRaises(ValueError):
                self.read(**kwargs)
        calls = []

        def changed(n):
            calls.append(n)
            return self.files[n] + (b" " if calls.count(n) > 1 else b"")

        with self.assertRaises(ValueError):
            accept(0, json.dumps(self.report), self.out, self.graph_data, read=changed)
        other = self.root / "other"
        other.mkdir()
        for n, b in self.files.items():
            (other / n).write_bytes(b)
        with self.assertRaises(ValueError):
            accept(0, json.dumps(self.report), other, self.graph_data)
        with self.assertRaises(ValueError):
            accept(
                0,
                json.dumps(self.report)[:-1] + ',"status":"PASS"}',
                self.out,
                self.graph_data,
            )
        report2 = self.success()
        self.assertEqual(self.read(), self.read(report=report2))

    def test_rehashed_wrong_versions_structures_and_mixed_generation(self):
        for mutation in (
            "version",
            "unequal",
            "wrong-name",
            "missing",
            "extra-document",
            "duplicate",
            "bool",
            "missing-field",
            "mixed",
            "foreign-graph",
        ):
            data = dict(self.files)
            r = copy.deepcopy(self.report)
            stats = read_yaml(data["statistics.yaml"])
            versions = {1: {"1.0.0", "1.1.0"}}
            for n in list(stats["files"]):
                obj = read_yaml(data[n])
                if mutation == "version":
                    obj["inventoryVersion"] = "3"
                if mutation == "foreign-graph":
                    obj["graphSha256"] = "c" * 64
                if n == "constructs.yaml":
                    if mutation == "unequal":
                        obj["inventoryVersion"] = "1.1.0"
                    if mutation == "bool":
                        obj["constructs"][0]["count"] = True
                    if mutation == "missing-field":
                        del obj["constructs"][0]["occurrences"][0]["variant"]
                b = json.dumps(obj).encode()
                if n == "attributes.yaml":
                    if mutation == "extra-document":
                        b += b"\n---\n{}"
                    if mutation == "duplicate":
                        b = b.replace(
                            b'"formatVersion": 1',
                            b'"formatVersion": 1, "formatVersion": 1',
                        )
                data[n] = b
                stats["files"][n] = sha(b)
            if mutation == "version":
                stats["inventoryVersion"] = "3"
            if mutation == "foreign-graph":
                stats["graphSha256"] = r["graphSha256"] = "c" * 64
            if mutation == "wrong-name":
                stats["files"]["foreign"] = stats["files"].pop("examples.yaml")
            if mutation == "missing":
                del data["examples.yaml"]
            if mutation == "mixed":
                data["relationships.yaml"] = self.files["relationships.yaml"]
            data["statistics.yaml"] = json.dumps(stats).encode()
            r["statisticsSha256"] = sha(data["statistics.yaml"])
            with (
                self.subTest(mutation=mutation),
                self.assertRaises((KeyError, ValueError, yaml.YAMLError)),
            ):
                self.read(r, data, versions=versions)

    def test_navigation_verifies_each_buffer(self):
        saved = self.read()
        stats = saved["statistics"]
        self.assertEqual(open_graph(stats, self.graph_data)["profile"], "uml-dd-v1")
        with self.assertRaises(ValueError):
            open_graph(stats, self.graph_data + b" ")
        y = Path(self.pair["yamlDir"])
        for d in ("A", "B"):
            doc = f"test/{d}.yaml"
            data = (y / (d + ".yaml")).read_bytes()
            self.assertEqual(
                at(open_document(stats, doc, data), "/1/1")["attributes"]["x:id"], "P"
            )
            for rows in ([], stats["documents"] * 2):
                with self.assertRaises(ValueError):
                    open_document({**stats, "documents": rows}, doc, data)
            with self.assertRaises(ValueError):
                open_document(stats, doc, data + b" ")
            (y / (d + ".yaml")).unlink()
            with self.assertRaises(FileNotFoundError):
                open_document(stats, doc, (y / (d + ".yaml")).read_bytes())
        self.assertEqual(saved["statistics"]["totals"]["references"], 1)

    def test_interdocument_sequence_and_query_reuse(self):
        comment = item(
            "C",
            "Comment",
            children=[node("annotatedElement", {"href": "urn:A#P"})],
            annotatedElement="P",
        )
        self.setup_docs(
            {"A": package("urn:A"), "B": package("urn:B", comment)},
            [{"uri": "urn:A", "document": "test/A.yaml", "packageUri": "urn:A"}],
        )
        r = self.success()
        graph = (self.graph / "references.yaml").read_bytes()
        a = accept(0, json.dumps(r), self.out, graph)
        (group,) = a["relationships"]
        self.assertEqual(
            [(v["variant"], v["targetKey"]) for v in group["occurrences"]],
            [
                ({"method": "LOCAL", "encoding": "attribute"}, "test/B.yaml#/1/1"),
                ({"method": "URI_MAP", "encoding": "href"}, "test/A.yaml#/1/1"),
            ],
        )
        self.assertEqual(
            len([v for v in a["examples"] if v["section"] == "relationships"]), 2
        )
        for doc, counts in (("A", (0, 0, 0, 1)), ("B", (2, 1, 1, 0))):
            selected = select(a, graph, (sha(graph), f"test/{doc}.yaml#/1/1"))
            self.assertEqual(
                tuple(
                    len(selected[k])
                    for k in ("outgoing", "internal", "external", "incoming")
                ),
                counts,
            )
        old = None
        for first, second in (("Alpha", "Beta"), ("Beta", "Alpha")):
            root = package(
                "urn:A",
                item(first, "Package", name=first),
                item(second, "Package", name=second),
            )
            self.setup_docs({"A": root})
            r = self.success()
            graph = (self.graph / "references.yaml").read_bytes()
            a = accept(0, json.dumps(r), self.out, graph)
            req = sha(graph), "test/A.yaml#/1/1/1"
            for bad in ((sha(graph), "none"), old):
                if bad:
                    with self.assertRaises(ValueError):
                        select(a, graph, bad)
                    self.assertTrue(select(a, graph, req)["constructs"])
            if old:
                with self.assertRaises(ValueError):
                    select(a, self.graph_data, req)
            self.assertEqual(
                next(
                    e["name"]
                    for e in read_yaml(graph)["elements"]
                    if e["key"] == req[1]
                ),
                first,
            )
            old = req

    def test_component_boundaries_and_exact_package_types(self):
        ns = "http://www.omg.org/spec/UML/20161101"
        nodes = [
            item(str(i), "Package", children=[node("body")], name="same")
            for i in range(1, 21)
        ]
        self.setup_docs(
            {
                "A": package("urn:A", *nodes, item("C", "Class"), ns=ns),
                "B": package("urn:B", *nodes),
            }
        )
        r = self.success()
        graph = (self.graph / "references.yaml").read_bytes()
        a = accept(0, json.dumps(r), self.out, graph)
        for bad in ("test/A.yaml#/1/1/21", "absent"):
            with self.assertRaises(ValueError):
                select(a, graph, (sha(graph), bad))
            for doc in ("A", "B"):
                s = select(a, graph, (sha(graph), f"test/{doc}.yaml#/1/1/2"))
                self.assertEqual(
                    [x["path"] for x in s["constructs"]], ["/1/1/2", "/1/1/2/1"]
                )
                self.assertEqual(len(s["containment"]), 1)
