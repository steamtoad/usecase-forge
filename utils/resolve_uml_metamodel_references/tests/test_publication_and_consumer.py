import copy
import json
import os
import subprocess
from pathlib import Path
from unittest.mock import patch

import yaml
from consumer import accept
from fixtures import PUBLIC, Fixture, item, sha, tree

from utils.resolve_uml_metamodel_references import publication
from utils.resolve_uml_metamodel_references import (
    resolve_uml_metamodel_references as cli,
)


class PublicationTests(Fixture):
    def test_graph_mutations_fail_with_same_old_result(self):
        self.pair(
            "uml",
            {
                "a": tree(
                    item("C", name="first"),
                    item("C", name="second"),
                    item("P", "Property", type="root"),
                    item("Q", "Property", type="P"),
                )
            },
        )
        g = self.graph()
        path = self.out / "references.yaml"
        before = path.read_bytes()

        def drop(g):
            g["elements"].pop()
            g["references"].pop()
            for f in ("elements", "references"):
                g["summary"][f] -= 1
            g["summary"]["byMethod"]["LOCAL"] -= 1

        def put(section, i, k, v):
            return lambda g: g[section][i].__setitem__(k, v)

        for mutate in (
            drop,
            lambda g: g["references"].__setitem__(0, g["references"][1]),
            put("references", 0, "role", "general"),
            put("references", 0, "method", "URI_MAP"),
            put("references", 0, "targetKey", g["elements"][1]["key"]),
            put("elements", 1, "key", g["elements"][2]["key"]),
            put("elements", 1, "name", None),
            put("elements", 1, "ownerKey", None),
            put("elements", 1, "kind", "{}Other"),
            put("elements", 1, "qualifiedName", "wrong"),
            put("elements", 1, "containmentRole", "ownedEnd"),
        ):
            check = cli.verify

            def inject(b, graph, *args):
                # Mutate both the prepared object and its serialization; input verification must still detect it.
                bad = copy.deepcopy(graph)
                mutate(bad)
                return check(json.dumps(bad).encode(), bad, *args)

            with patch.object(cli, "verify", side_effect=inject):
                r = self.failure("verification", "OUTPUT_MISMATCH")
            self.assertEqual(r["summary"], dict(references=2, resolved=2, failed=0))
            self.assertEqual(path.read_bytes(), before)
        real_read = publication.read_file

        def wrong(fd, n):
            if n.endswith(".tmp"):
                bad = copy.deepcopy(g)
                bad["references"][0]["targetKey"] = g["elements"][2]["key"]
                return json.dumps(bad).encode()
            return real_read(fd, n)

        with patch.object(publication, "read_file", side_effect=wrong):
            self.failure("verification", "OUTPUT_MISMATCH")
        self.assertEqual(path.read_bytes(), before)

    def test_changed_rules_and_identical_bytes_in_other_base(self):
        self.pair("uml", {"a": tree(item("C"))})
        original = self.cfg.read_bytes()
        alias = self.base / "alias.yaml"
        alias.symlink_to(self.cfg)
        other = self.base / "elsewhere"
        other.mkdir()
        (other / "cfg").write_bytes(original)
        self.cfg = alias
        path = self.out / "references.yaml"
        verified = cli.verify
        for existing in (False, True):
            for swap in ("bytes", "base"):
                if existing:
                    self.graph()
                old = path.read_bytes() if existing else None

                def change(*args):
                    verified(*args)
                    if swap == "bytes":
                        alias.resolve().write_bytes(original + b" ")
                    else:
                        alias.unlink()
                        alias.symlink_to(other / "cfg")

                with patch.object(cli, "verify", side_effect=change):
                    self.failure("verification", "INPUT_CHANGED")
                self.assertEqual(path.read_bytes() if path.exists() else None, old)
                alias.unlink()
                alias.symlink_to(self.base / "rules.yaml")
                alias.resolve().write_bytes(original)

    def test_interrupt_staging_and_after_replacement(self):
        path = self.out / "references.yaml"
        self.out.mkdir()
        real = publication.Output.current
        for old in (None, b"previous"):
            if old:
                path.write_bytes(old)
            for problem, stage in (
                (OSError("disk full"), "publication"),
                (KeyboardInterrupt(), "publication"),
            ):
                with patch.object(publication.os, "fsync", side_effect=problem):
                    r = self.failure(stage)
                self.assertEqual(r["summary"]["failed"], 0)
                self.assertEqual(path.read_bytes() if path.exists() else None, old)
                self.assertEqual(list(self.out.iterdir()), [path] if old else [])
        for same in (False, True):
            path.write_bytes(b"old")
            expected = None
            if same:
                expected = Path(self.graph_path()).read_bytes()
            calls = 0

            def fail(obj):
                nonlocal calls
                calls += 1
                if calls == 2:
                    return b"unconfirmed"
                return real(obj)

            with patch.object(publication.Output, "current", fail):
                r = self.failure("confirmation", "OUTPUT_MISMATCH")
            self.assertEqual(r["summary"]["failed"], 0)
            self.assertNotEqual(path.read_bytes(), b"old")
            if expected:
                self.assertEqual(path.read_bytes(), expected)

    def graph_path(self):
        r = self.call()
        self.assertEqual(r["status"], "PASS", r)
        return r["output"]

    def test_channel_loss_and_partial_json(self):
        path = self.out / "references.yaml"
        self.out.mkdir()
        for same in (False, True):
            if same:
                self.graph()
            else:
                path.write_bytes(b"old")
            for safe_stderr in (True, False):
                sent = []
                scans = 0

                def safe(obj, fd):
                    nonlocal scans
                    if fd == 2:
                        return safe_stderr
                    scans += 1
                    return scans == 1

                with (
                    patch.object(publication.Channels, "safe", safe),
                    patch.object(
                        cli, "transmit", side_effect=lambda f, b: sent.append((f, b))
                    ),
                ):
                    code = cli.main(
                        ["--config", str(self.cfg), "--output-dir", str(self.out)]
                    )
                self.assertNotEqual(code, 0)
                self.assertEqual(len(sent), int(safe_stderr))
                if safe_stderr:
                    fd, b = sent[0]
                    r = json.loads(b)
                    self.assertEqual(
                        (fd, r["stage"], r["outputSha256"]), (2, "report", None)
                    )
                self.assertNotEqual(path.read_bytes(), b"old")
            chunks = []

            def broken(fd, data):
                chunks.append(bytes(data[:5]))
                raise BrokenPipeError()

            with patch.object(cli, "transmit", side_effect=broken):
                self.assertNotEqual(
                    cli.main(
                        ["--config", str(self.cfg), "--output-dir", str(self.out)]
                    ),
                    0,
                )
            self.assertEqual(len(chunks), 1)
            with self.assertRaises(ValueError):
                json.loads(chunks[0])


class ConsumerTests(Fixture):
    def test_immediate_and_saved_confirmation(self):
        x, y = self.pair("uml", {"a": tree(item("A", "Property", type="root"))})
        self.rules["outputDir"] = "out"
        self.save()
        r = self.call(out=False)
        path = self.out / "references.yaml"
        raw = path.read_bytes()
        saved = self.base / "confirmation"
        saved.write_text(json.dumps([0, r]))
        for delayed in (False, True):
            code, report = json.loads(saved.read_bytes()) if delayed else (0, r)

            def consume(
                c=code,
                payload=None,
                out=path,
                cfg=self.cfg,
                base=self.cfg.parent,
                imports=(),
            ):
                return accept(
                    c,
                    json.dumps(report).encode() if payload is None else payload,
                    out,
                    cfg,
                    base,
                    imports,
                )

            _, _, buffers = consume()
            for c, b, imports in (
                (1, None, ()),
                (0, b"", ()),
                (0, b'{"status":"FAIL"}', ()),
                (0, None, (0, 1)),
                (0, None, (1, 0)),
            ):
                with self.assertRaises((ValueError, KeyError)):
                    consume(c, b, imports=imports)
            for p in (
                self.cfg,
                y / ".import-manifest.json",
                x / "a.xml",
                y / "a.yaml",
                path,
            ):
                data = p.read_bytes()
                p.write_bytes(data + b" ")
                with self.assertRaises(ValueError):
                    consume()
                p.write_bytes(data)
            self.assertEqual(buffers["uml/a.yaml"], (y / "a.yaml").read_bytes())
            for field, value in (
                ("profile", "x"),
                ("resolverVersion", "9"),
                ("formatVersion", 2),
            ):
                g = yaml.safe_load(raw)
                g[field] = value
                data = json.dumps(g).encode()
                path.write_bytes(data)
                with self.assertRaises(ValueError):
                    consume(
                        payload=json.dumps(
                            dict(report, outputSha256=sha(data))
                        ).encode()
                    )
                path.write_bytes(raw)
            g = yaml.safe_load(raw)
            g["references"][0]["targetKey"] = g["elements"][1]["key"]
            path.write_text(json.dumps(g))
            with self.assertRaises(ValueError):
                consume()
            path.write_bytes(raw)
            alt = self.base / "other"
            alt.mkdir(exist_ok=True)
            ac = alt / "cfg"
            ac.write_bytes(self.cfg.read_bytes())
            with self.assertRaises(ValueError):
                consume(cfg=ac)
            moved = alt / "references.yaml"
            moved.write_bytes(raw)
            with self.assertRaises(ValueError):
                consume(out=moved)
            yy = y / "a.yaml"
            data = yy.read_bytes()
            yy.write_bytes(b"replacement")
            self.assertEqual(buffers["uml/a.yaml"], data)
            yy.write_bytes(data)

    def test_three_working_directories(self):
        a, b, c = [self.base / n for n in "ABC"]
        for p in (a, b, c):
            p.mkdir()
        self.rules["outputDir"] = "out"
        self.save()
        self.cfg.rename(a / "cfg")
        (b / "cfg").symlink_to(a / "cfg")
        reports = []
        for args, path in (
            ([], a / "out"),
            (["--output-dir", "out"], b / "out"),
            (["--output-dir", "alias"], a / "out"),
        ):
            if "alias" in args:
                (b / "alias").symlink_to(a / "out")
            run = subprocess.run(
                [PUBLIC, "--config", "cfg", *args],
                cwd=b,
                capture_output=True,
                check=True,
            )
            r = json.loads(run.stdout)
            reports.append(r)
            self.assertEqual(r["output"], str(path / "references.yaml"))
            with patch.dict(os.environ, {}):
                old = Path.cwd()
                try:
                    os.chdir(c)
                    accept(
                        run.returncode,
                        run.stdout,
                        path / "references.yaml",
                        b / "cfg",
                        a,
                    )
                finally:
                    os.chdir(old)
        self.assertEqual(len({r["outputSha256"] for r in reports}), 1)
        self.assertEqual(reports[0], reports[2])
