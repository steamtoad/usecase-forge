import copy
import fcntl
import json
import os
import shutil
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch

from support import InventoryCase, package, sha

from utils.inventory_uml_metamodel_constructs import inputs, publication
from utils.inventory_uml_metamodel_constructs import (
    inventory_uml_metamodel_constructs as cli,
)
from utils.resolve_uml_metamodel_references.common import Failure, read_yaml


class InputTests(InventoryCase):
    def test_receipt_contract(self):
        for key in self.receipt:
            r = dict(self.receipt)
            del r[key]
            self.failure(receipt=r)
        for key in self.receipt["report"]:
            r = copy.deepcopy(self.receipt)
            del r["report"][key]
            self.failure(receipt=r)
        for key, v in (
            ("exitCode", False),
            ("exitCode", 1),
            ("configBase", str(self.data)),
        ):
            self.failure(receipt={**self.receipt, key: v})
        for key, v in (
            ("output", str(self.root / "x")),
            ("outputSha256", "0" * 64),
            ("status", "FAIL"),
        ):
            r = copy.deepcopy(self.receipt)
            r["report"][key] = v
            self.failure(receipt=r)
        for raw in (b"{", b'{"a":1,"a":2}', b"{}{}"):
            self.failure(raw=raw)
        self.assertFalse(self.out.exists())

    def test_graph_header_summary_and_unused_mapping(self):
        uri = "http://www.omg.org/spec/UML/"
        mapping = {
            "ruleId": "unused",
            "from": "{" + uri + "20131001}Class",
            "to": "{" + uri + "20161101}Class",
        }
        self.config["bindings"] = [
            {
                "uri": "urn:A",
                "document": "test/A.yaml",
                "packageUri": "urn:A",
                "typeMappings": [mapping],
            }
        ]
        self.resolve()
        self.success()
        for vals in (
            {},
            {"x": 0, "unused": 0},
            {"unused": -1},
            {"unused": 0.0},
            {"unused": False},
        ):
            r = copy.deepcopy(self.receipt)
            r["report"]["typeRuleCounts"] = vals
            self.assertIn(
                "rule", self.failure(receipt=r)["errors"][0]["message"].lower()
            )
        path = self.graph / "references.yaml"
        original = path.read_bytes()
        for key, value in (
            ("formatVersion", True),
            ("resolverVersion", "2"),
            ("profile", "other"),
            ("summary", {}),
        ):
            graph = read_yaml(original)
            graph[key] = value
            data = json.dumps(graph).encode()
            path.write_bytes(data)
            r = copy.deepcopy(self.receipt)
            r["report"]["outputSha256"] = sha(data)
            self.failure(receipt=r)
        path.write_bytes(b"[:")
        self.failure()

    def test_manifest_sets_and_unlisted_junk(self):
        from support import write_pair

        self.config["sets"]["also"] = write_pair(
            self.root / "other", {"Z": package("urn:Z")}
        )
        self.resolve()
        self.success()
        before = self.contents()
        y = Path(self.pair["yamlDir"])
        (y / "ignored.yaml").write_text("[[:")
        self.success()
        self.assertEqual(before, self.contents())
        for path in (
            Path(self.pair["xmlDir"]) / "A.xml",
            y / "A.yaml",
            y / ".import-manifest.json",
        ):
            original = path.read_bytes()
            for v in (None, b"{}", original + b" "):
                if v is None:
                    path.unlink()
                else:
                    path.write_bytes(v)
                self.failure()
                self.assertEqual(self.contents(), before)
                path.write_bytes(original)

    def test_shared_readers_conflicts_and_alias_rechecking(self):
        y = Path(self.pair["yamlDir"])
        alias = self.root / "alias"
        alias.symlink_to(y)
        self.pair["yamlDir"] = str(alias)
        self.resolve()
        self.success()
        before = self.contents()
        for folder in (self.graph, y):
            fd = os.open(folder, os.O_RDONLY)
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                self.failure("INPUT_BUSY")
                self.assertEqual(self.contents(), before)
            finally:
                os.close(fd)
            for other in (self.graph, y):
                with inputs.directory(other) as f:
                    fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        with ExitStack() as first:
            a = inputs.Inputs(self.receipt, first)
            publication.Output(self.out, a, cli.Channels(), first)
            with ExitStack() as second:
                b = inputs.Inputs(self.receipt, second)
                publication.Output(self.root / "other", b, cli.Channels(), second)
                self.busy_writers(y)
            self.busy_writers(y)
            clone = self.root / "clone"
            shutil.copytree(y, clone)
            alias.unlink()
            alias.symlink_to(clone)
            with self.assertRaises(Failure):
                a.verify("confirmation")
            alias.unlink()
            alias.symlink_to(y)
            p = y / "A.yaml"
            p.rename(y / "saved")
            shutil.copyfile(y / "saved", p)
            with self.assertRaises(Failure):
                a.verify("confirmation")
        for folder in (self.graph, y):
            with inputs.directory(folder) as f:
                fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)

    def busy_writers(self, y):
        for path in (self.graph, y):
            with inputs.directory(path) as f, self.assertRaises(BlockingIOError):
                fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)

    def test_output_addresses(self):
        from utils.inventory_uml_metamodel_constructs.publication import mirror

        graph = Path("/a/resolved/tool/resolved/v")
        self.assertEqual(
            mirror(graph, Path("/a/resolved/tool")),
            Path("/a/resolved/tool/inventory/v"),
        )
        self.assertEqual(
            mirror(graph, Path("/b/tool")), Path("/a/inventory/tool/resolved/v")
        )
        with self.assertRaises(ValueError):
            mirror(Path("/a/folder"), Path("/b"))
        for args in (
            ["--output"],
            ["--other"],
            ["--out", "v"],
            ["--output-dir"],
            ["--output-dir", ""],
            ["--output-dir", "  "],
        ):
            with patch.object(cli, "Inputs", side_effect=AssertionError):
                r = self.failure("INVALID_ARGUMENT", args=args)
                self.assertEqual((r["stage"], r["outputDir"]), ("paths", None))
        with patch.object(cli, "mirror", side_effect=AssertionError):
            self.success(args=["--output-dir", str(self.out)])
        alias = self.root / "link"
        alias.symlink_to(self.graph)
        for bad in (
            self.graph,
            alias / "absent/nested",
            Path(self.pair["yamlDir"]) / "new",
            self.rules / "v",
            self.root,
        ):
            self.failure(args=["--output-dir", str(bad)])
        self.assertFalse((alias / "absent").exists())
