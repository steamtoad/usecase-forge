import json
import os
import subprocess
from pathlib import Path
from unittest.mock import patch

from fixtures import PUBLIC, Fixture, snapshot, tree

from utils.resolve_uml_metamodel_references import publication
from utils.resolve_uml_metamodel_references import snapshot as inputs
from utils.resolve_uml_metamodel_references.rules import destination


class InputTests(Fixture):
    def test_strict_rules_and_bindings(self):
        for extra in (
            dict(formatVersion=1.0),
            dict(formatVersion=2),
            dict(profile="v0"),
            dict(sets={}),
            dict(output="g", outputDir="out"),
            dict(bindings=[{"uri": "u"}]),
        ):
            self.cfg.write_text(json.dumps({**self.rules, **extra}))
            self.failure("config")
        for value in (None, False, "", 3):
            self.cfg.write_text(json.dumps({**self.rules, "outputDir": value}))
            for override in (True, False):
                self.failure("config", out=override)
        self.cfg.write_text("formatVersion: 1\n" + "formatVersion: 1\n")
        self.failure("config")
        b = dict(uri="urn:a", packageUri="urn:pkg", document="uml/a.yaml")
        for rows, valid in (
            ([b, b], False),
            ([dict(b, document="uml/b.yaml")], False),
            ([dict(b, packageUri="wrong")], False),
            ([b, dict(b, uri="urn:b")], True),
        ):
            self.rules["bindings"] = rows
            self.save()
            if valid:
                self.graph()
            else:
                self.failure("config")
        self.cfg.unlink()
        self.assertIn(str(self.cfg), str(self.failure("config")["errors"]))

    def test_manifest_validation_and_external_failures(self):
        x, y = self.pair("uml", {"a": tree(), "b": tree()})
        m = y / ".import-manifest.json"
        original = json.loads(m.read_bytes())
        (y / "ignored.yaml").write_text("deliberately invalid")
        (x / "dangling.xml").symlink_to(self.base / "absent")
        self.graph()
        before = (self.out / "references.yaml").read_bytes()
        for mut in (
            "empty",
            "reverse",
            "xmlSha256",
            "yamlSha256",
            "extra",
            "deleted",
            "manifest",
            "duplicate",
            "float",
            "removed",
        ):
            with self.subTest(mut=mut):
                rows = json.loads(json.dumps(original))
                if mut == "empty":
                    rows["files"] = []
                if mut == "reverse":
                    rows["files"].reverse()
                if mut in ("xmlSha256", "yamlSha256"):
                    rows["files"][0][mut] = "0" * 64
                if mut == "extra":
                    (x / "c.xml").write_text("extra")
                if mut == "deleted":
                    (y / "b.yaml").rename(y / "b.bak")
                if mut == "removed":
                    rows["files"].pop()
                if mut == "float":
                    rows["formatVersion"] = 1.0
                m.write_text(json.dumps(rows))
                if mut == "manifest":
                    m.unlink()
                if mut == "duplicate":
                    m.write_text('{"formatVersion":1,' + json.dumps(rows)[1:])
                r = self.failure("inputs")
                self.assertIn(str(y), str(r["errors"]))
                self.assertEqual((self.out / "references.yaml").read_bytes(), before)
                (x / "c.xml").unlink(missing_ok=True)
                if (y / "b.bak").exists():
                    (y / "b.bak").rename(y / "b.yaml")
                m.write_text(json.dumps(original))

    def test_manifest_changed_while_reading_second(self):
        _, a = self.pair("dd", {"a": tree()})
        self.save()
        orig = inputs.manifest.validate

        def change(data, src, dst, read):
            if "uml" in src.path.parts:
                with (a / ".import-manifest.json").open("ab") as f:
                    f.write(b" ")
            return orig(data, src, dst, read)

        with patch.object(inputs.manifest, "validate", side_effect=change):
            self.failure("inputs", "INPUT_CHANGED")

    def test_pair_identity_before_first_read(self):
        x, y = self.pair("dd", {"a": tree()})
        self.rules["sets"].pop("uml")
        for p in (x, y):
            (self.base / (p.name + "-link")).symlink_to(p)
        self.rules["sets"]["ddCopy"] = dict(
            xmlDir=x.name + "-link", yamlDir=y.name + "-link"
        )
        self.save()
        old = self.out / "references.yaml"
        self.out.mkdir()
        old.write_text("OLD")
        with patch.object(inputs, "read_file", side_effect=AssertionError):
            r = self.failure("config", "DUPLICATE_SET")
        self.assertIn("ddCopy", str(r["errors"]))
        self.assertEqual(old.read_text(), "OLD")
        for common in ("xmlDir", "yamlDir"):
            self.pair("ddCopy", {"a": tree()})
            self.rules["sets"]["ddCopy"][common] = self.rules["sets"]["dd"][common]
            self.save()
            self.assertEqual(self.graph()["summary"]["documents"], 2)

    def test_mirror_selection_and_independent_overrides(self):
        rules = dict(sets={"any": dict(yamlDir="/data/resolved/import/v2/Sub/import")})
        self.assertEqual(
            str(destination(rules, Path("/a"), None)),
            "/data/resolved/resolved/v2/Sub/import",
        )
        rules["sets"]["any"]["yamlDir"] = "../import/3/Sub/Model"
        self.assertEqual(
            str(destination(rules, Path("/import/cfg"), None)),
            "/import/cfg/../resolved/3/Sub/Model",
        )
        self.pair("dd", {"a": tree()})
        self.rules["sets"] = dict(reversed(list(self.rules["sets"].items())))
        self.save()
        r = self.call(out=False)
        self.assertEqual(
            Path(r["output"]), self.base / "uml/resolved/1/model/references.yaml"
        )
        self.assertFalse((self.base / "dd/resolved").exists())
        self.rules["sets"]["primary"] = self.rules["sets"].pop("uml")
        self.save()
        for missing in ("uml", "import"):
            if missing == "import":
                self.rules["sets"].pop("dd")
                old = Path(self.rules["sets"]["primary"]["yamlDir"])
                new = self.base / "import-copy"
                old.rename(new)
                self.rules["sets"]["primary"]["yamlDir"] = str(new)
            self.rules.pop("outputDir", None)
            self.save()
            with patch.object(inputs, "directory", side_effect=AssertionError):
                self.assertIsNone(self.failure("paths", out=False)["output"])
            self.rules["outputDir"] = "config-out"
            self.save()
            self.assertEqual(
                Path(self.call(out=False)["output"]).parent, self.base / "config-out"
            )
            self.assertEqual(Path(self.call()["output"]).parent, self.out)

    def test_output_confinement_and_readonly_inputs(self):
        x, y = self.pair("uml", {"a": tree()})
        self.rules["outputDir"] = str(x / "unsafe")
        self.save()
        for p in (x, y):
            for file in p.rglob("*"):
                if file.is_file():
                    file.chmod(0o444)
            p.chmod(0o555)
        before = snapshot(x, y)
        self.graph()
        self.failure("paths", out=False)
        self.assertEqual(snapshot(x, y), before)
        for p in (x, y):
            p.chmod(0o755)
        fake = self.base / "alias"
        fake.symlink_to(y)
        self.failure_for_path(fake / "new" / "again")
        self.assertFalse((y / "new").exists())
        for mode in ("symbolic", "hard", "config"):
            target = self.out / "references.yaml"
            target.unlink(missing_ok=True)
            if mode == "hard":
                os.link(y / "a.yaml", target)
            elif mode == "symbolic":
                target.symlink_to(x / "a.xml")
            else:
                os.link(self.cfg, target)
            self.failure("paths")
            target.unlink()
        mirror = self.base / "uml" / "resolved"
        mirror.symlink_to(x)
        self.rules.pop("outputDir")
        self.save()
        self.failure("paths", out=False)
        self.assertEqual(snapshot(x, y), before)

    def failure_for_path(self, path):
        self.rules["outputDir"] = str(path)
        self.save()
        return self.failure("paths", out=False)

    def test_output_creation_and_cli_spelling(self):
        absent = self.base / "unused"
        r = self.call("--output", absent, out=False)
        self.assertEqual((r["stage"], r["output"]), ("paths", None))
        self.assertFalse(absent.exists())
        self.rules["outputDir"] = str(absent / "many" / "levels")
        self.save()
        self.assertEqual(self.call(out=False)["status"], "PASS")
        self.assertEqual(
            sorted(p.name for p in (absent / "many/levels").iterdir()),
            ["references.yaml"],
        )
        occupied = self.base / "file"
        occupied.write_text("untouched")
        self.failure_for_path(occupied / "child")
        self.assertEqual(occupied.read_text(), "untouched")
        old = self.out / "references.yaml"
        old.mkdir(parents=True)
        self.failure("paths")
        self.assertTrue(old.is_dir())
        with patch.object(
            publication, "directory", side_effect=PermissionError("read-only")
        ):
            r = self.failure_for_path(self.base / "new")
            self.assertIsNone(r["output"])

    def test_report_sinks_real_descriptors(self):
        self.graph()
        x, y = self.pair("uml", {"a": tree()})
        g = self.out / "references.yaml"
        link = self.base / "hard"
        os.link(y / "a.yaml", link)

        def run(stdout, stderr=subprocess.PIPE, opts=()):
            return subprocess.run(
                [PUBLIC, "--config", self.cfg, "--output-dir", self.out, *opts],
                stdout=stdout,
                stderr=stderr,
            )

        for dest in (y / "a.yaml", link, self.cfg, g):
            old = snapshot(x, y, self.cfg, g)
            with dest.open("ab") as sink:
                p = run(sink)
                self.assertNotEqual(p.returncode, 0)
                self.assertEqual(json.loads(p.stderr)["stage"], "report")
                with g.open("ab") as other:
                    self.assertNotEqual(run(sink, other).returncode, 0)
                p = run(sink, opts=("--output", "bad"))
                self.assertNotEqual(p.returncode, 0)
            self.assertEqual(snapshot(x, y, self.cfg, g), old)
        self.assertEqual(json.loads(run(subprocess.PIPE).stdout)["status"], "PASS")
