import contextlib
import json
import os
import shutil
import sys
import fcntl
from pathlib import Path
from unittest.mock import patch

from utils.import_uml_metamodel import import_uml_metamodel as imp
from utils.import_uml_metamodel import uml_paths as paths
from test_paths import Isolated, snapshot


def wrap(obj, name, hook, after=False):
    real = getattr(obj, name)

    def wrapped(*args, **kwargs):
        if not after:
            hook(*args, **kwargs)
        result = real(*args, **kwargs)
        if after:
            hook(*args, **kwargs)
        return result

    return patch.object(obj, name, wrapped)


class Publication(Isolated):
    def manifest(self):
        return json.loads((self.out / paths.MANIFEST).read_bytes())

    def seed(self):
        self.xml.unlink(missing_ok=True)
        for key in "abcd":
            (self.src / f"{key}.xml").write_text("<r/>")
        self.invoke()
        for key in "abcd":
            (self.src / f"{key}.xml").write_text("<r>&#xD;</r>")

    def test_prepare_failures_and_report(self):
        self.seed()
        before = snapshot(self.out)
        xml = self.src / "c.xml"
        for kind in ["malformed", "missing", "unreadable"]:

            def change(source, output, out, stage, report):
                if kind == "missing":
                    xml.unlink()
                elif kind == "unreadable":
                    xml.chmod(0)
                else:
                    xml.write_text("<r")

            try:
                with wrap(imp, "prepare", change):
                    rep = self.invoke(False)
                self.assertIn(str(xml), rep["stage"])
                self.assertTrue(rep["errors"])
                self.assertEqual(
                    ["PASS", "PASS", "SKIPPED", "SKIPPED"],
                    [r["verify"] for r in rep["files"]],
                )
                self.assertEqual({"SKIPPED"}, {r["publish"] for r in rep["files"]})
                self.assertEqual(snapshot(self.out), before)
            finally:
                if xml.exists():
                    xml.chmod(0o644)
                xml.write_text("<r>&#xD;</r>")
        for mode in ["missing", "extra", "invalid", "duplicate", "loss", "addition"]:

            def damage(stage, name, data):
                if name != "c.yaml":
                    return
                p = stage.path / name
                if mode == "missing":
                    p.unlink()
                elif mode == "extra":
                    stage.write("old.yaml", b"old")
                elif mode == "invalid":
                    p.write_bytes(b"[bad")
                elif mode == "duplicate":
                    p.write_bytes(data + b'element: "again"\n')
                elif mode == "loss":
                    p.write_bytes(b'element: "r"\n')
                else:
                    p.write_bytes(data + b'children: [{element: "additional"}]\n')

            with wrap(paths.Stage, "write", damage, after=True):
                rep = self.invoke(False)
            self.assertIn("old.yaml" if mode == "extra" else "c.yaml", str(rep))
            if mode != "extra":
                self.assertEqual(
                    ["PASS", "PASS", "FAIL", "SKIPPED"],
                    [r["verify"] for r in rep["files"]],
                )
            self.assertEqual(snapshot(self.out), before)

    def test_hash_barriers(self):
        self.seed()
        # Two files are already byte-identical to their next output.
        rep = self.invoke()
        for moment in ["before", "after"]:
            for change in ["add", "remove", "xml", "yaml"]:
                with self.subTest(moment=moment, change=change):
                    self.invoke()
                    old = snapshot(self.out)
                    source = self.src / "b.xml"
                    original = source.read_bytes()

                    def mutate(stage, src, dst, fd, manifest):
                        if (dst == self.out) != (moment == "after"):
                            return
                        if change == "add":
                            (self.src / "extra.xml").write_text("<r/>")
                        elif change == "remove":
                            source.unlink()
                        elif change == "xml":
                            st = source.stat()
                            source.write_bytes(original.replace(b"&#xD;", b"&#13;"))
                            os.utime(source, ns=(st.st_atime_ns, st.st_mtime_ns))
                            self.assertEqual(st.st_size, source.stat().st_size)
                            self.assertEqual(st.st_mtime_ns, source.stat().st_mtime_ns)
                        else:
                            p = dst / "b.yaml"
                            p.write_bytes(p.read_bytes() + b"\n")

                    with wrap(imp, "validate_at", mutate):
                        rep = self.invoke(False)
                    self.assertIn(
                        "extra.xml"
                        if change == "add"
                        else ("b.yaml" if change == "yaml" else "b.xml"),
                        str(rep["errors"]),
                    )
                    if moment == "before":
                        self.assertEqual(snapshot(self.out), old)
                    else:
                        self.assertFalse((self.out / paths.MANIFEST).exists())
                        self.assertEqual(
                            {"UNCHANGED"}, {r["publish"] for r in rep["files"]}
                        )
                    source.write_bytes(original)
                    (self.src / "extra.xml").unlink(missing_ok=True)

    def test_buffer_binding(self):
        self.seed()
        before = snapshot(self.out)

        def after_read(raw):
            (self.src / "a.xml").write_text("<changed/>")

        with wrap(imp, "parse_xml", after_read):
            self.assertIn("xmlSha256", str(self.invoke(False)["errors"]))
        self.assertEqual(snapshot(self.out), before)

        def after_yaml(data, tree, ids, warnings):
            (p,) = (self.out / paths.WORK).glob("*/a.yaml")
            p.write_bytes(data + b"\n")

        with wrap(imp, "verify", after_yaml):
            self.assertIn("yamlSha256", str(self.invoke(False)["errors"]))
        self.assertEqual(snapshot(self.out), before)

    def test_preflight_obstacle(self):
        self.seed()
        obstacle = self.out / "d.yaml"
        obstacle.chmod(0o444)
        try:
            old = snapshot(self.out)
            self.assertIn(str(obstacle), str(self.invoke(False)["errors"]))
            self.assertEqual(snapshot(self.out), old)
        finally:
            obstacle.chmod(0o644)
        obstacle.unlink()
        obstacle.mkdir()
        old = snapshot(self.out)
        self.assertIn(str(obstacle), str(self.invoke(False)["errors"]))
        self.assertEqual(snapshot(self.out), old)

    def test_remove_one_of_two(self):
        second = self.src / "second.xml"
        second.write_text("<s/>")
        self.invoke()
        second.unlink()
        stale = self.out / "second.yaml"
        stale.write_bytes(b"bad yaml [")
        report = self.invoke()
        self.assertNotIn("second.yaml", str(report))
        self.assertEqual(report["documents"], 1)
        self.assertEqual(report["files"][0]["publish"], "UNCHANGED")
        self.assertEqual([r["xml"] for r in self.manifest()["files"]], ["model.xml"])
        self.assertEqual(stale.read_bytes(), b"bad yaml [")

    def test_partial_publication_and_recovery(self):
        self.seed()
        old = snapshot(self.out)
        with patch.object(
            os, "rename", side_effect=PermissionError("withdrawing old manifest")
        ):
            rep = self.invoke(False)
        self.assertEqual(snapshot(self.out), old)
        self.assertEqual(rep["manifest"], "PREVIOUS_PRESERVED")

        def stop(name, *args, **kwargs):
            if name == "c.yaml":
                raise OSError("replacement failed")

        with wrap(os, "replace", stop):
            rep = self.invoke(False)
        self.assertFalse((self.out / paths.MANIFEST).exists())
        self.assertEqual(
            [r["publish"] for r in rep["files"]],
            ["UPDATED", "UPDATED", "FAILED", "SKIPPED"],
        )
        self.assertEqual({r["verify"] for r in rep["files"]}, {"PASS"})
        self.assertEqual((self.out / "d.yaml").read_bytes(), old[Path("d.yaml")])
        self.assertEqual(
            [r["publish"] for r in self.invoke()["files"]],
            ["UNCHANGED", "UNCHANGED", "UPDATED", "UPDATED"],
        )
        for error in [KeyboardInterrupt(), OSError("manifest write failure")]:

            def fail(name, *args, **kwargs):
                if name == paths.MANIFEST:
                    raise error

            with wrap(os, "replace", fail):
                rep = self.invoke(False)
            self.assertEqual((rep["manifest"], rep["errorCount"]), ("ABSENT", 1))
            self.assertEqual({r["publish"] for r in rep["files"]}, {"UNCHANGED"})
            self.assertFalse((self.out / paths.MANIFEST).exists())
            self.invoke()

    def test_changed_population(self):
        self.seed()
        (self.src / "a.xml").unlink()
        (self.src / "b.xml").rename(self.src / "B2.xml")
        (self.src / "e.xml").write_text("<e/>")
        (self.src / "c.xml").write_text("<r/>")
        stale = self.out / "old.yaml"
        stale.write_bytes(b"\x00bad")
        stale.chmod(0)
        try:
            report = self.invoke()
            self.assertNotIn("old.yaml", str(report))
            self.assertEqual(
                [r["publish"] for r in report["files"]],
                ["CREATED", "UNCHANGED", "UPDATED", "CREATED"],
            )
            self.assertEqual(
                [r["xml"] for r in self.manifest()["files"]],
                ["B2.xml", "c.xml", "d.xml", "e.xml"],
            )
            old = (self.out / "e.yaml").read_bytes()
            (self.src / "e.xml").unlink()
            (self.src / "B2.xml").unlink()
            (self.src / "d.xml").unlink()
            self.assertEqual(
                [r["publish"] for r in self.invoke()["files"]], ["UNCHANGED"]
            )
            self.assertEqual((self.out / "e.yaml").read_bytes(), old)
        finally:
            stale.chmod(0o600)
        self.assertEqual(stale.read_bytes(), b"\x00bad")

    def test_case_rename(self):
        self.invoke()
        old = snapshot(self.out)
        self.xml.rename(self.src / "Model.xml")
        if (self.out / "Model.yaml").exists():
            rep = self.invoke(False)
            self.assertIn("model.yaml", str(rep["errors"]))
            self.assertIn("Model.yaml", str(rep["errors"]))
            self.assertEqual(snapshot(self.out), old)
        else:
            self.invoke()
            self.assertEqual(
                (self.out / "model.yaml").read_bytes(), old[Path("model.yaml")]
            )
            self.assertTrue((self.out / "Model.yaml").is_file())

    @contextlib.contextmanager
    def watch_input(self):
        """Check each mutating syscall's actual directory, including dir_fd writes."""

        def check(name, fd=None):
            path = Path(name)
            if fd is not None and not path.is_absolute():
                if sys.platform == "darwin":
                    raw = fcntl.fcntl(fd, fcntl.F_GETPATH, bytes(1024))
                    base = Path(os.fsdecode(raw.partition(bytes(1))[0]))
                else:
                    base = Path(f"/proc/self/fd/{fd}").resolve(strict=True)
                path = base / path
            self.assertFalse(path.resolve().is_relative_to(self.src), str(path))

        def creating(name, flags, *args, dir_fd=None):
            if flags & (os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC):
                check(name, dir_fd)

        def replacing(src, dst, *, src_dir_fd=None, dst_dir_fd=None):
            check(src, src_dir_fd)
            check(dst, dst_dir_fd)

        def modifying(name, *args, dir_fd=None):
            check(name, dir_fd)

        with contextlib.ExitStack() as stack:
            for name in ("mkdir", "rmdir", "unlink"):
                stack.enter_context(wrap(os, name, modifying))
            for name in ("rename", "replace"):
                stack.enter_context(wrap(os, name, replacing))
            stack.enter_context(wrap(os, "open", creating))
            yield

    def test_input_integrity_on_failure(self):
        self.seed()
        (self.src / ".hidden").write_bytes(b"keep")
        (self.src / "nested").mkdir()
        (self.src / "nested" / "data").write_bytes(b"keep")
        before = snapshot(self.src)
        for obj, method, error in [
            (imp, "render", ValueError("preparation")),
            (os, "replace", OSError("publication")),
            (imp, "verify", KeyboardInterrupt()),
        ]:
            with self.watch_input(), patch.object(obj, method, side_effect=error):
                self.invoke(False)
            self.assertEqual(snapshot(self.src), before)

    def test_parent_substitution(self):
        # Replace a synthetic path between validation and each fd-relative operation.
        # The source contains sentinel names that cleanup must never touch.
        (self.src / ".hidden").write_bytes(b"untouched")
        (self.src / "model.yaml").write_bytes(b"foreign")
        original = snapshot(self.src)
        detached = self.root / "detached"
        for point in ["mkdir", "replace", "cleanup"]:
            if self.out.parent.exists():
                shutil.rmtree(self.out.parent)
            self.out.parent.mkdir()
            moved = self.out.parent if point == "mkdir" else self.out
            swapped = False

            def swap(*args, **kwargs):
                nonlocal swapped
                if swapped:
                    return
                if point == "mkdir" and args[0] != "model":
                    return
                swapped = True
                moved.rename(detached)
                moved.symlink_to(self.src, target_is_directory=True)

            ctx = {
                "mkdir": lambda: wrap(os, "mkdir", swap),
                "replace": lambda: wrap(os, "replace", swap),
                "cleanup": lambda: wrap(paths.Stage, "cleanup", swap),
            }[point]
            try:
                with self.watch_input(), ctx():
                    self.invoke(False)
                self.assertTrue(swapped)
                self.assertEqual(snapshot(self.src), original)
            finally:
                if swapped:
                    moved.unlink()
                    detached.rename(moved)

    def test_late_target_alias(self):
        self.seed()
        before = snapshot(self.out)

        def link_after_prepare(stage, name, data):
            if name == paths.MANIFEST:
                target = self.out / "d.yaml"
                target.unlink()
                os.link(self.src / "d.xml", target)

        with wrap(paths.Stage, "write", link_after_prepare, after=True):
            rep = self.invoke(False)
        self.assertEqual(rep["manifest"], "PREVIOUS_PRESERVED")
        self.assertIn("d.xml", str(rep["errors"]))
        self.assertIn("d.yaml", str(rep["errors"]))
        for p in [paths.MANIFEST, "a.yaml", "b.yaml", "c.yaml"]:
            self.assertEqual((self.out / p).read_bytes(), before[Path(p)])
