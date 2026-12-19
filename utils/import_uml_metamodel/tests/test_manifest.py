import copy
import json
from pathlib import Path
from unittest.mock import patch

from jsonschema import Draft202012Validator
from test_paths import Isolated
from test_publication import wrap
from utils.import_uml_metamodel.uml_manifest import SCHEMA, validate
from utils.import_uml_metamodel.uml_paths import MANIFEST, Stage


def consume(source, output, exit_code=None):
    if exit_code not in (0, None):
        raise ValueError(f"linked import failed: {exit_code}")
    path = output / MANIFEST
    original = path.read_bytes()
    contents = {}

    def read(name):
        contents[name] = (output / name).read_bytes()
        return contents[name]

    validate(original, source, output, read)
    if path.read_bytes() != original:
        raise ValueError(f"{path}: manifest changed while reading")
    return contents


class Manifest(Isolated):
    def test_contract(self):
        Draft202012Validator.check_schema(json.loads(SCHEMA.read_bytes()))
        self.out = self.root / "trial" / "import/model"
        for name in ["Á", "a", "Z"]:
            (self.src / (name + ".xml")).write_text("<r/>")
        self.invoke()
        path = self.out / MANIFEST
        original = path.read_bytes()
        good = json.loads(original)
        expected = [p.with_suffix(".yaml").name for p in sorted(self.src.glob("*.xml"))]
        self.assertEqual(list(consume(self.src, self.out, 0)), expected)
        checks = []

        def changed(fn):
            obj = copy.deepcopy(good)
            fn(obj)
            checks.append(json.dumps(obj).encode())

        def put(top, key, value):
            changed(lambda obj: (obj if top else obj["files"][0]).update({key: value}))

        for top in [True, False]:
            for key in good if top else good["files"][0]:
                changed(lambda obj: (obj if top else obj["files"][0]).pop(key))
            put(top, "extra", 1)
        for key, value in [
            ("formatVersion", 2),
            ("formatVersion", True),
            ("formatVersion", "1"),
            ("importerVersion", ""),
            ("importerVersion", 2),
            ("files", []),
            ("files", {}),
        ]:
            put(True, key, value)
        for key in ["xml", "yaml"]:
            for name in ["../other", "/abs", "a\\b", "foo", "C:/root", "foo.xml\n", 1]:
                put(False, key, name)
        for key in ["xmlSha256", "yamlSha256"]:
            for value in [
                "a" * 63,
                "a" * 65,
                "A" * 64,
                "q" * 64,
                "a" * 64 + "\n",
                None,
                "0" * 64,
            ]:
                put(False, key, value)
        for key in ["xml", "yaml"]:
            changed(lambda obj: obj["files"][0].update({key: obj["files"][1][key]}))
        changed(lambda obj: obj["files"].reverse())
        changed(lambda obj: obj["files"].pop())
        put(False, "yaml", "other.yaml")
        checks.extend(
            [
                original.replace(b'"files":', b'"files": [], "files":', 1),
                original.replace(b'"xml":', b'"xml":"other.xml","xml":', 1),
            ]
        )
        for candidate in checks:
            with self.subTest(candidate=candidate[:120]):

                def corrupt(stage, name, data):
                    if name == MANIFEST:
                        (stage.path / name).write_bytes(candidate)

                with wrap(Stage, "write", corrupt, after=True):
                    rep = self.invoke(False)
                self.assertEqual(rep["manifest"], "PREVIOUS_PRESERVED")
                self.assertEqual(path.read_bytes(), original)
                path.write_bytes(candidate)
                with self.assertRaises((ValueError, OSError)):
                    consume(self.src, self.out)
                path.write_bytes(original)

    def test_consumption(self):
        self.out = self.root / "other/import/model"
        self.invoke()
        stale = self.out / "stale.yaml"
        stale.write_bytes(b"bad")
        self.assertEqual(list(consume(self.src, self.out)), ["model.yaml"])
        with self.assertRaisesRegex(ValueError, "linked import"):
            consume(self.src, self.out, 1)
        path = self.out / MANIFEST
        yaml = self.out / "model.yaml"
        for target in [path, yaml, self.xml]:
            original = target.read_bytes()
            for replacement in [None, b"bad"]:
                if replacement is None:
                    target.unlink()
                else:
                    target.write_bytes(replacement)
                with self.assertRaises((OSError, ValueError)):
                    consume(self.src, self.out)
                target.write_bytes(original)

        def change_manifest(source):
            if source == yaml:
                path.write_bytes(path.read_bytes() + b"\n")

        with wrap(Path, "read_bytes", change_manifest, after=True):
            with self.assertRaisesRegex(ValueError, "manifest changed"):
                consume(self.src, self.out)
