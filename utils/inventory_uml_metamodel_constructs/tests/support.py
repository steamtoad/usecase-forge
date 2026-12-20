import io
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from utils.inventory_uml_metamodel_constructs import (
    inventory_uml_metamodel_constructs as cli,
)
from utils.inventory_uml_metamodel_constructs.publication import NAMES
from utils.resolve_uml_metamodel_references.tests.fixtures import (
    item,
    node,
    sha,
    tree,
    write_pair,
)

__all__ = ["InventoryCase", "item", "node", "package", "sha", "write_pair"]


def package(uri, *children, ns=None):
    raw = tree(*children, **({"ns": ns} if ns else {}))
    raw["children"][0]["attributes"].update({"x:id": "P", "URI": uri})
    return raw


class InventoryCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.rules = self.root / "cfg.yaml"
        self.graph = self.root / "resolved" / "v"
        self.out = self.root / "inventory" / "v"
        self.data = self.root / "source"
        self.setup_docs()

    def setup_docs(self, docs=None, bindings=()):
        if docs is None:
            docs = {
                "A": package("urn:A"),
                "B": package("urn:B", item("C", "Comment", annotatedElement="P")),
            }
        self.pair = write_pair(Path(tempfile.mkdtemp(dir=self.root)), docs)
        self.config = {
            "formatVersion": 1,
            "profile": "uml-dd-v1",
            "sets": {"test": self.pair},
            "bindings": list(bindings),
            "exceptions": [],
        }
        self.resolve()

    def resolve(self):
        self.rules.write_text(json.dumps(self.config))
        run = subprocess.run(
            [
                Path(sys.executable).parent / "resolve-uml-metamodel-references",
                "--config",
                self.rules,
                "--output-dir",
                self.graph,
            ],
            check=False,
            capture_output=True,
        )
        self.assertEqual(run.returncode, 0, run.stdout)
        self.receipt = {
            "exitCode": run.returncode,
            "report": json.loads(run.stdout),
            "configPath": str(self.rules),
            "configBase": str(self.root),
            "graphDir": str(self.graph),
        }

    def call(self, receipt=None, args=None, raw=None):
        stream = io.TextIOWrapper(
            io.BytesIO(
                raw
                if raw is not None
                else json.dumps(self.receipt if receipt is None else receipt).encode()
            )
        )
        sent = []
        with (
            patch.object(cli.sys, "stdin", stream),
            patch.object(
                cli, "transmit", side_effect=lambda fd, b: sent.append((fd, b))
            ),
        ):
            code = cli.main([] if args is None else args)
        self.assertEqual(len(sent), 1)
        report = json.loads(sent[0][1])
        self.assertEqual(code, int(report["status"] != "PASS"))
        return report

    def success(self, **kw):
        report = self.call(**kw)
        self.assertEqual(report["status"], "PASS", report)
        return report

    def failure(self, code=None, **kw):
        report = self.call(**kw)
        self.assertEqual(report["status"], "FAIL", report)
        self.assertIsNone(report["statisticsSha256"])
        if code:
            self.assertEqual(report["errors"][0]["code"], code, report)
        return report

    def contents(self):
        return {n: (self.out / n).read_bytes() for n in NAMES}
