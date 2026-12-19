"""Small independent fixtures for the public command and pure profile tests."""

import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from xml.sax.saxutils import escape, quoteattr

import yaml

from utils.resolve_uml_metamodel_references import (
    resolve_uml_metamodel_references as cli,
)

X = "http://www.omg.org/spec/XMI/20131001"
U = "http://www.omg.org/spec/UML/20131001"
U2 = "http://www.omg.org/spec/UML/20161101"
M = "http://www.omg.org/spec/MOF/20131001"
ROOT = Path(__file__).resolve().parents[3]
STOCK = ROOT / "utils" / "resolve_uml_metamodel_references" / "uml-2.5.1.yaml"
PUBLIC = Path(sys.executable).parent / "resolve-uml-metamodel-references"


def sha(b):
    return hashlib.sha256(b).hexdigest()


def node(element, attrs=None, children=(), text=None):
    n = {"element": element}
    if attrs:
        n["attributes"] = attrs
    if children:
        n["children"] = list(children)
    if text is not None:
        n["text"] = text
    return n


def item(xid, kind="Class", children=(), element="packagedElement", **attrs):
    return node(element, {"x:id": xid, "x:type": "u:" + kind, **attrs}, children)


def tree(*children, top=(), type="Package", ns=U):
    return node(
        "x:XMI",
        {"xmlns:x": X, "xmlns:u": ns, "xmlns:m": M},
        [
            node(
                "u:" + type,
                {"x:id": "root", "URI": "urn:pkg", "name": "Root"},
                children,
            ),
            *top,
        ],
    )


def xml(n):
    a = "".join(
        " " + k + "=" + quoteattr(v) for k, v in n.get("attributes", {}).items()
    )
    return (
        "<"
        + n["element"]
        + a
        + ">"
        + escape(n.get("text", ""))
        + "".join(map(xml, n.get("children", [])))
        + "</"
        + n["element"]
        + ">"
    )


def write_pair(base, documents):
    src, dst = base / "xml", base / "import" / "1" / "model"
    src.mkdir(parents=True, exist_ok=True)
    dst.mkdir(parents=True, exist_ok=True)
    rows = []
    for name, n in sorted(documents.items()):
        x, y = name + ".xml", name + ".yaml"
        a, b = xml(n).encode(), json.dumps(n, ensure_ascii=False).encode()
        (src / x).write_bytes(a)
        (dst / y).write_bytes(b)
        rows.append(dict(xml=x, yaml=y, xmlSha256=sha(a), yamlSha256=sha(b)))
    (dst / ".import-manifest.json").write_text(
        json.dumps(dict(formatVersion=1, importerVersion="fixture", files=rows))
    )
    return {"xmlDir": str(src), "yamlDir": str(dst)}


def snapshot(*roots):
    return {
        p: (sha(p.read_bytes()) if p.is_file() else None)
        for root in roots
        for p in (root, *root.rglob("*"))
    }


class Fixture(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.out = self.base / "out"
        self.cfg = self.base / "rules.yaml"
        self.rules = {
            "formatVersion": 1,
            "profile": "uml-dd-v1",
            "sets": {},
            "bindings": [],
            "exceptions": [],
        }
        self.pair("uml", {"a": tree()})
        self.save()

    def pair(self, name, docs):
        pair = write_pair(self.base / name, docs)
        self.rules["sets"][name] = pair
        return Path(pair["xmlDir"]), Path(pair["yamlDir"])

    def save(self):
        self.cfg.write_text(json.dumps(self.rules))

    def call(self, *args, config=True, out=True):
        sent = []
        argv = (
            (["--config", str(self.cfg)] if config else [])
            + (["--output-dir", str(self.out)] if out else [])
            + list(map(str, args))
        )
        with patch.object(
            cli, "transmit", side_effect=lambda fd, b: sent.append((fd, json.loads(b)))
        ):
            code = cli.main(argv)
        self.assertEqual(len(sent), 1)
        fd, r = sent[0]
        self.assertEqual(set(r), set(cli.result()))
        self.assertEqual(code, 0 if r["status"] == "PASS" else 1)
        if code:
            self.assertIsNone(r["outputSha256"])
            self.assertTrue(r["errors"])
            self.assertTrue(all(e["code"] and e["message"] for e in r["errors"]))
            if r["summary"]["resolved"] is not None:
                self.assertEqual(
                    r["summary"]["references"],
                    r["summary"]["resolved"] + r["summary"]["failed"],
                )
        else:
            self.assertEqual(r["errors"], [])
            self.assertEqual(r["stage"], "complete")
            self.assertEqual(sha(Path(r["output"]).read_bytes()), r["outputSha256"])
        return r

    def graph(self):
        r = self.call()
        self.assertEqual(r["status"], "PASS", r)
        return yaml.safe_load(Path(r["output"]).read_bytes())

    def failure(self, stage, code=None, **kwargs):
        r = self.call(**kwargs)
        self.assertEqual((r["stage"], r["status"]), (stage, "FAIL"), r)
        if code:
            self.assertIn(code, [e["code"] for e in r["errors"]], r)
        return r
