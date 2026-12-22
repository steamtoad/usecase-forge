import shutil
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from utils.extract_metamodels.inputs import CONFIG, Supply, paths
from utils.extract_metamodels.process import TOOLS, import_set, graph_and_inventory
from utils.extract_metamodels.publication import compare, publish
from utils.import_uml_metamodel.uml_manifest import sha
from utils.sync_external.sync_external import Catalog

PROJECT = Path(__file__).resolve().parents[3]


class Extraction(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.temp = Path(temp.name).resolve()
        self.project = self.temp / "source"
        self.work = self.temp / "work"
        self.work.mkdir()
        shutil.copytree(PROJECT / "external", self.project / "external")
        (self.project / CONFIG).parent.mkdir(parents=True)
        shutil.copyfile(PROJECT / CONFIG, self.project / CONFIG)

    def test_overlap_and_links(self):
        for name in ("external", "utils", "build/verification", "test", "import"):
            with self.subTest(name=name), self.assertRaises(ValueError):
                paths(self.project, self.project / name / "new")
        link = self.temp / "link"
        link.symlink_to(self.project / "external")
        with self.assertRaises(ValueError):
            paths(self.project, link / "new")
        (self.work / "resolved").symlink_to(self.project / "test")
        with self.assertRaises(ValueError):
            paths(self.project, self.work)

    def test_restored_bytes_still_invalidate_read(self):
        supply = Supply(self.project, self.work)
        path = self.project / "external/omg/dd/1.1/metamodel/DC.xml"
        path.chmod(0o600)
        raw = path.read_bytes()
        path.write_bytes(b"changed")
        path.write_bytes(raw)
        with self.assertRaisesRegex(ValueError, "DC.xml"):
            supply.verify()

    def test_rewritten_resource_and_pin(self):
        folder = self.project / "external"
        path = folder / "omg/dd/1.1/metamodel/DC.xml"
        before = sha(path.read_bytes())
        path.chmod(0o600)
        path.write_bytes(b"<changed/>")
        registry = folder / "sources.yaml"
        registry.chmod(0o600)
        registry.write_text(registry.read_text().replace(before, sha(path.read_bytes())))
        with self.assertRaisesRegex(ValueError, "unapproved map"):
            Supply(self.project, self.work)

    def test_unknown_dependency(self):
        folder = self.project / "external"
        cat = Catalog(folder / "sources.yaml")
        row = cat.files[cat.paths["omg.uml"]]
        xml = folder / cat.paths["omg.uml"]
        raw = xml.read_bytes().replace(b"PrimitiveTypes.xmi#", b"UnlistedSource.xmi#")
        self.assertNotEqual(raw, xml.read_bytes())
        xml.chmod(0o600)
        xml.write_bytes(raw)
        row.update(sha256=sha(raw), bytes=len(raw))
        with self.assertRaisesRegex(ValueError, "Unknown or undeclared dependency"):
            cat.audit(folder, cat.closure(cat.data["roots"]))

    def test_incomplete_report_and_lost_nested_node(self):
        supply = Supply(self.project, self.work)
        group = "dmpe/OOAD-UML/profiles"
        tool = PROJECT / "utils/import_uml_metamodel/import_uml_metamodel.py"
        calls = []
        outputs = import_set(supply, group, supply.groups[group], tool, calls)
        report = calls[0]["report"]
        with patch("utils.extract_metamodels.process.invoke", return_value={**report, "documents": 0}):
            with self.assertRaisesRegex(ValueError, "incomplete report"):
                import_set(supply, group, supply.groups[group], tool, [])
        import yaml
        tree = yaml.safe_load(outputs[0].read_bytes())
        tree["children"][0]["children"].pop()
        outputs[0].write_text(yaml.safe_dump(tree))
        with patch("utils.extract_metamodels.process.invoke", return_value=report):
            with self.assertRaises(ValueError):
                import_set(supply, group, supply.groups[group], tool, [])

    def test_other_resolver_receipt_and_retargeted_graph(self):
        supply = Supply(self.project, self.work)
        group = Path("omg/uml/2.5.1/metamodel")
        shutil.copytree(PROJECT / "import/omg", self.work / "import/omg")
        graph = self.work / "resolved" / group / "references.yaml"
        graph.parent.mkdir(parents=True)
        raw = (PROJECT / graph.relative_to(self.work)).read_bytes()
        graph.write_bytes(raw)
        tools = [PROJECT / "utils" / t / (t + ".py") for t in TOOLS]
        report = {"output": str(PROJECT / graph.relative_to(self.work)), "outputSha256": sha(raw)}
        with patch("utils.extract_metamodels.process.invoke", return_value=report):
            with self.assertRaisesRegex(ValueError, "resolver report"):
                graph_and_inventory(supply, tools, [])
        start = raw.index(b"- sourceKey: dd/DG.yaml#/1/1/4/3\n")
        end = raw.index(b"\n- sourceKey:", start)
        block = raw[start:end]
        self.assertEqual(block.count(b"targetKey: dd/DC.yaml#/1/1/6\n"), 1)
        altered = raw[:start] + block.replace(b"targetKey: dd/DC.yaml#/1/1/6\n",
                                               b"targetKey: dd/DC.yaml#/1/1/3\n") + raw[end:]
        graph.write_bytes(altered)
        from utils.resolve_uml_metamodel_references.common import Failure, read_yaml
        report.update(output=str(graph), outputSha256=sha(altered), summary=read_yaml(raw)["summary"])
        with patch("utils.extract_metamodels.process.invoke", return_value=report):
            with self.assertRaises(Failure) as rejected:
                graph_and_inventory(supply, tools, [])
        self.assertEqual(rejected.exception.detail["sitePath"], "/1/1/4/3/2")

    def test_interrupted_publication_retries_without_overwriting(self):
        dest = self.temp / "destination"
        names = ["import/a.yaml", "import/b.yaml"]
        (self.work / "import").mkdir()
        for name in names:
            (self.work / name).write_bytes(name.encode())
        hashes = {n: sha(n.encode()) for n in names}
        from utils.extract_metamodels.publication import put_new
        def interrupted(folder, target, data):
            if target == dest / names[-1]:
                raise KeyboardInterrupt
            put_new(folder, target, data)
        with patch("utils.extract_metamodels.publication.put_new", side_effect=interrupted):
            with self.assertRaises(KeyboardInterrupt):
                publish(self.work, dest, hashes, {"attempt": "one"}, lambda: None)
        self.assertFalse(any(dest.rglob("receipt.yaml")))
        with self.assertRaisesRegex(ValueError, "missing output"):
            compare(dest, hashes, complete=True)
        first = (dest / names[0]).stat()
        publish(self.work, dest, hashes, {"attempt": "two"}, lambda: None)
        self.assertEqual((dest / names[0]).stat().st_mtime_ns, first.st_mtime_ns)
        (dest / names[0]).write_bytes(b"local")
        with self.assertRaisesRegex(ValueError, "output differs"):
            publish(self.work, dest, hashes, {"attempt": "three"}, lambda: None)
        self.assertEqual((dest / names[0]).read_bytes(), b"local")
        self.assertEqual(len(list(dest.rglob("receipt.yaml"))), 1)
