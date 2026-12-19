"""Exercise real flock contention with a second Python process."""

import contextlib
import fcntl
import multiprocessing
import os
import shutil
import signal
import subprocess
import sys
from pathlib import Path
from unittest.mock import patch

from fixtures import ROOT, Fixture, snapshot, tree

from utils.resolve_uml_metamodel_references import publication
from utils.resolve_uml_metamodel_references import (
    resolve_uml_metamodel_references as cli,
)
from utils.resolve_uml_metamodel_references import snapshot as inputs


def hold_run(config, output, at, conn):
    import signal

    from utils.resolve_uml_metamodel_references import (
        resolve_uml_metamodel_references as cli,
    )
    from utils.resolve_uml_metamodel_references import snapshot as inputs

    original = inputs.manifest.validate
    reached = False

    def validate(data, src, dst, read):
        nonlocal reached
        if at == "inputs" and "second" in src.path.parts and not reached:
            reached = True
            conn.send("holding")
            conn.recv()
        return original(data, src, dst, read)

    confirm = publication.Output.current
    calls = 0

    def current(obj):
        nonlocal calls
        calls += 1
        if at == "confirmation" and calls == 2:
            conn.send("holding")
            conn.recv()
        return confirm(obj)

    signal.signal(signal.SIGINT, signal.default_int_handler)
    with (
        patch.object(inputs.manifest, "validate", validate),
        patch.object(publication.Output, "current", current),
        patch.object(cli, "transmit", side_effect=lambda fd, b: None),
    ):
        code = cli.main(
            ["--config", str(config)]
            + (["--output-dir", str(output)] if output else [])
        )
    conn.send(code)


class ConcurrencyTests(Fixture):
    def setUp(self):
        super().setUp()
        self.x, self.y = self.pair("first", {"a": tree()})
        self.rules["sets"].pop("uml")
        self.pair("second", {"b": tree()})
        self.rules["outputDir"] = str(self.out)
        self.save()

    @contextlib.contextmanager
    def held(self, when, output=None):
        ctx = multiprocessing.get_context("spawn")
        pipe, child = ctx.Pipe()
        worker = ctx.Process(target=hold_run, args=(self.cfg, output, when, child))
        worker.start()
        child.close()
        try:
            self.assertTrue(pipe.poll(10))
            self.assertEqual(pipe.recv(), "holding")
            yield worker, pipe
        finally:
            if worker.is_alive():
                try:
                    pipe.send("resume")
                except (OSError, EOFError):
                    pass
            worker.join(10)
            if worker.is_alive():
                worker.terminate()
                worker.join()
            pipe.close()

    def test_writer_and_readers_with_two_paths_and_interrupt(self):
        # Give the first pair mirror paths valid for the real importer.
        xml = self.base / "first/external/v/model"
        xml.parent.mkdir(parents=True)
        self.x.rename(xml)
        y = self.base / "first/import/v/model"
        y.parent.mkdir(parents=True)
        self.y.rename(y)
        alias = self.base / "link"
        alias.symlink_to(y)
        self.rules["sets"]["first"].update(xmlDir=str(xml), yamlDir=str(alias))
        self.save()
        self.graph()
        before = snapshot(xml, y)
        importer = ROOT / "utils/import_uml_metamodel/import_uml_metamodel.py"
        for when in ("inputs", "confirmation"):
            with self.held(when) as (worker, pipe):
                r = subprocess.run(
                    [sys.executable, importer, "--input-dir", xml, "--output-dir", y],
                    capture_output=True,
                )
                self.assertNotEqual(r.returncode, 0)
                self.assertIn(b"lock", r.stdout)
                self.assertEqual(snapshot(xml, y), before)
                self.assertEqual(
                    self.call("--output-dir", self.base / "independent")["status"],
                    "PASS",
                )
                os.kill(worker.pid, signal.SIGINT)
                self.assertTrue(pipe.poll(10))
                self.assertNotEqual(pipe.recv(), 0)
            self.graph()
            with inputs.directory(y) as fd:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        other = Path(self.rules["sets"]["second"]["yamlDir"])
        with inputs.directory(other) as fd:
            fcntl.flock(fd, fcntl.LOCK_EX)
            with patch.object(inputs, "read_file", side_effect=AssertionError):
                self.failure("inputs", "INPUT_BUSY")
            with inputs.directory(y) as first:
                fcntl.flock(first, fcntl.LOCK_EX | fcntl.LOCK_NB)

    def test_same_destination_conflicts_before_preparing_graph(self):
        self.rules["sets"]["uml"] = self.rules["sets"].pop("first")
        for mirror in (False, True):
            if mirror:
                self.rules.pop("outputDir")
                output = self.base / "first/resolved/1/model"
            else:
                output = self.out
            self.save()
            alias = self.base / ("mirror-alias" if mirror else "explicit-alias")
            with self.held("inputs"):
                self.assertTrue(output.is_dir())
                alias.symlink_to(output)
                r = self.call("--output-dir", alias)
                self.assertEqual(r["status"], "FAIL")
                self.assertFalse((output / "references.yaml").exists())
            self.assertTrue((output / "references.yaml").is_file())

    def test_original_directory_paths_checked_at_all_checkpoints(self):
        self.rules["sets"]["first"]["yamlDir"] = str(self.base / "link")
        y = self.y
        link = self.base / "link"
        link.symlink_to(y)
        alt = self.base / "identical"
        shutil.copytree(y, alt)
        # Register another path to the same YAML directory with independent XML.
        self.rules["sets"]["also"] = dict(
            xmlDir=str(self.base / "also-xml"), yamlDir=str(y)
        )
        shutil.copytree(self.x, self.base / "also-xml")
        self.save()
        for checkpoint in (1, 2, 3):
            for mutation in ("switch", "rename", "missing", "same"):
                for existing in (False, True):
                    path = self.out / "references.yaml"
                    path.unlink(missing_ok=True)
                    if existing:
                        self.graph()
                    old = path.read_bytes() if existing else None
                    orig = inputs.Snapshot.check_paths
                    calls = 0

                    def swap(obj, stage):
                        nonlocal calls
                        calls += 1
                        if calls == checkpoint:
                            if mutation == "rename":
                                y.rename(self.base / "saved")
                                shutil.copytree(alt, y)
                            else:
                                link.unlink()
                                if mutation != "missing":
                                    link.symlink_to(alt if mutation == "switch" else y)
                        return orig(obj, stage)

                    with patch.object(inputs.Snapshot, "check_paths", swap):
                        r = self.call()
                    if mutation == "same":
                        self.assertEqual(r["status"], "PASS", r)
                    else:
                        self.assertEqual(
                            (r["stage"], r["errors"][0]["code"]),
                            (
                                "verification" if checkpoint == 3 else "inputs",
                                "INPUT_CHANGED",
                            ),
                            r,
                        )
                        self.assertIn("path", r["errors"][0])
                        self.assertIn("set", r["errors"][0])
                        self.assertEqual(
                            path.read_bytes() if path.exists() else None, old
                        )
                    if mutation == "rename":
                        shutil.rmtree(y)
                        (self.base / "saved").rename(y)
                    else:
                        link.unlink(missing_ok=True)
                        link.symlink_to(y)
                    with inputs.directory(y) as fd:
                        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)

    def test_output_parent_preparation_and_temp_ownership(self):
        before = snapshot(self.x, self.y)
        parent = self.base / "parent"
        parent.mkdir()
        real = publication.directory

        def moved(path, create):
            parent.rename(self.base / "previous-parent")
            parent.symlink_to(self.y)
            return real(path, create)

        self.rules["outputDir"] = str(parent / "one/two")
        self.save()
        with patch.object(publication, "directory", moved):
            self.failure("paths", out=False)
        self.assertEqual(snapshot(self.x, self.y), before)
        self.graph()
        candidate = self.out / ".references-fixed.tmp"
        candidate.symlink_to(self.y / "a.yaml")
        with patch.object(
            publication.uuid, "uuid4", return_value=type("ID", (), {"hex": "fixed"})()
        ):
            self.failure("publication")
        self.assertTrue(candidate.is_symlink())
        self.assertEqual(snapshot(self.x, self.y), before)
        # An inaccessible default output is irrelevant for an explicit CLI override.
        with patch.object(cli, "standard_config", return_value=self.cfg):
            self.assertEqual(self.call(config=False)["status"], "PASS")
