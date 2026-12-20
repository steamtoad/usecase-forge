import json
import os
import subprocess
import sys
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch

from support import InventoryCase

from utils.inventory_uml_metamodel_constructs import (
    inventory_uml_metamodel_constructs as cli,
)
from utils.inventory_uml_metamodel_constructs import publication as pub
from utils.inventory_uml_metamodel_constructs.inputs import Inputs
from utils.resolve_uml_metamodel_references.common import Failure, read_yaml


class PublicationTests(InventoryCase):
    def test_destination_preflight(self):
        self.out.mkdir(parents=True)
        other = self.out / "other"
        other.write_text("foreign")
        for name in pub.NAMES:
            bad = self.out / name
            for kind in ("directory", "hard", "symbolic"):
                if kind == "directory":
                    bad.mkdir()
                elif kind == "hard":
                    os.link(other, bad)
                else:
                    bad.symlink_to(self.rules)
                self.failure()
                self.assertEqual(set(self.out.iterdir()), {bad, other})
                if kind == "directory":
                    bad.rmdir()
                else:
                    bad.unlink()
        with ExitStack() as stack:
            source = Inputs(self.receipt, stack)
            pub.Output(self.out, source, cli.Channels(), stack)
            alias = self.root / "alias"
            alias.symlink_to(self.out)
            self.failure("OUTPUT_BUSY", args=["--output-dir", str(alias)])
        self.success()
        self.assertEqual(other.read_text(), "foreign")

    def test_real_channels_without_shell_truncation(self):
        command = Path(sys.executable).parent / "inventory-uml-metamodel-constructs"
        for both in (True, False):
            with self.rules.open("ab") as unsafe:
                p = subprocess.run(
                    [command],
                    input=json.dumps(self.receipt).encode(),
                    check=False,
                    stdout=unsafe,
                    stderr=unsafe if both else subprocess.PIPE,
                )
            self.assertNotEqual(p.returncode, 0)
            if not both:
                self.assertEqual(
                    json.loads(p.stderr)["errors"][0]["code"], "UNSAFE_CHANNEL"
                )
            self.assertFalse(self.out.exists())
        self.success()
        file = self.out / pub.NAMES[1]
        before = self.contents()
        link = self.root / "output-alias"
        os.link(file, link)
        with link.open("ab") as unsafe:
            p = subprocess.run(
                [command],
                input=json.dumps(self.receipt).encode(),
                check=False,
                stdout=unsafe,
                stderr=subprocess.PIPE,
            )
        self.assertNotEqual(p.returncode, 0)
        self.assertEqual(self.contents(), before)

    def test_staged_corruption(self):
        self.success()
        before = self.contents()
        original = pub.Stage.write
        for kind in (
            "duplicate-key",
            "second-document",
            "boolean",
            "position",
            "sample",
            "digest",
            "remove",
            "extra",
            "swap",
        ):

            def corrupt(stage, name, data, *, kind=kind):
                target = {
                    "sample": "examples",
                    "digest": "statistics",
                    "position": "relationships",
                }.get(kind, "constructs")
                if name == target + ".yaml":
                    if kind == "duplicate-key":
                        data += b"formatVersion: 1\n"
                    elif kind == "second-document":
                        data += b"---\n{}\n"
                    else:
                        obj = read_yaml(data)
                        if kind == "boolean":
                            obj["formatVersion"] = True
                        elif kind == "sample":
                            obj["examples"][0]["path"] = "/1/999"
                        elif kind == "digest":
                            obj["files"]["examples.yaml"] = "0" * 64
                        elif kind == "position":
                            obj["relationships"][0]["occurrences"][0]["position"] = 0
                        else:
                            g = next(
                                g for g in obj[target] if len(g["occurrences"]) > 1
                            )
                            rows = g["occurrences"]
                            if kind == "remove":
                                rows.pop()
                            if kind == "extra":
                                rows.append(rows[0])
                            if kind == "swap":
                                rows[0], rows[1] = rows[1], rows[0]
                        data = pub.encode(obj)
                original(stage, name, data)

            with self.subTest(kind=kind), patch.object(pub.Stage, "write", corrupt):
                self.failure("OUTPUT_MISMATCH")
                self.assertEqual(self.contents(), before)

    def test_pre_marker_failures_and_each_install_boundary(self):
        self.success()
        original = self.contents()
        foreign = self.out / "keep"
        foreign.touch()
        self.config["outputDir"] = str(self.graph)
        self.resolve()
        marker = self.out / pub.NAMES[-1]
        with patch.object(
            Inputs,
            "verify",
            autospec=True,
            side_effect=lambda obj, s: (
                (_ for _ in ()).throw(Failure(s, "INPUT_CHANGED", "stop"))
                if s == "publication"
                else None
            ),
        ):
            self.failure("INPUT_CHANGED")
        self.assertEqual(original, self.contents())
        real_unlink = os.unlink

        def fail_unlink(path, *args, **kwargs):
            if path == marker.name:
                raise OSError("marker unlink refused")
            return real_unlink(path, *args, **kwargs)

        with patch.object(os, "unlink", fail_unlink):
            self.failure()
        self.assertEqual(original, self.contents())
        place = pub.Output.place
        for boundary in range(6):
            for name, data in original.items():
                (self.out / name).write_bytes(data)
            calls = []

            def stop(out, name, work, data, *, calls=calls, boundary=boundary):
                self.assertFalse(marker.exists())
                if len(calls) == boundary:
                    raise OSError("stopped before " + name)
                calls.append(name)
                place(out, name, work, data)

            with patch.object(pub.Output, "place", stop):
                self.failure()
            self.assertFalse(marker.exists())
            for name in pub.NAMES[boundary:-1]:
                self.assertEqual((self.out / name).read_bytes(), original[name])
            self.success()
        self.assertTrue(foreign.is_file())

    def test_verification_before_marker_and_after_install_or_repeat(self):
        for when in ("publication", "confirmation"):
            for name in (
                (pub.NAMES[0], pub.NAMES[-1])
                if when == "confirmation"
                else (pub.NAMES[1],)
            ):
                for repeat in (False, True) if when == "confirmation" else (False,):
                    self.success()
                    if not repeat:
                        (self.out / pub.NAMES[2]).unlink()
                    real = pub.Output.confirm_files

                    def tamper(
                        out, names, expected, stage, *, real=real, when=when, name=name
                    ):
                        if stage == when:
                            (out.folder / name).write_bytes(b"changed")
                        return real(out, names, expected, stage)

                    with patch.object(pub.Output, "confirm_files", tamper):
                        r = self.failure("OUTPUT_MISMATCH")
                    self.assertEqual(r["stage"], when)
                    self.assertEqual(r["errors"][0]["path"], str(self.out / name))
                    self.assertEqual(
                        (self.out / pub.NAMES[-1]).exists(), when == "confirmation"
                    )
                    self.success()
        for when in ("publication", "confirmation"):
            for repeat in (False, True) if when == "confirmation" else (False,):
                for path in (self.rules, Path(self.pair["xmlDir"]) / "A.xml"):
                    self.success()
                    if not repeat:
                        (self.out / pub.NAMES[1]).unlink()
                    saved = path.read_bytes()
                    real = Inputs.verify
                    seen = []

                    def tamper(
                        source,
                        stage,
                        *,
                        seen=seen,
                        when=when,
                        path=path,
                        saved=saved,
                        real=real,
                    ):
                        if stage == when:
                            seen.append(stage)
                            if when == "confirmation" or len(seen) == 2:
                                path.write_bytes(saved + b" ")
                        return real(source, stage)

                    with patch.object(Inputs, "verify", tamper):
                        r = self.failure("INPUT_CHANGED")
                    self.assertEqual(r["stage"], when)
                    self.assertEqual(
                        (self.out / pub.NAMES[-1]).exists(), when == "confirmation"
                    )
                    path.write_bytes(saved)
                    self.success()

    def test_broken_report_after_both_checks_and_stable_repeat(self):
        for repeat in (False, True):
            if repeat:
                self.success()
            before = {p: p.stat().st_ino for p in self.out.glob("*.yaml")}
            steps = []
            verify = Inputs.verify
            confirm = pub.Output.confirm_files

            def record(source, stage, *, verify=verify, steps=steps):
                if stage == "confirmation":
                    steps.append("inputs")
                return verify(source, stage)

            def confirmed(out, names, files, stage, *, confirm=confirm, steps=steps):
                if stage == "confirmation":
                    steps.append("files")
                return confirm(out, names, files, stage)

            def broken(fd, data, *, steps=steps):
                steps.append("report")
                self.assertEqual(json.loads(data)["status"], "PASS")
                raise BrokenPipeError()

            import io

            with (
                patch.object(Inputs, "verify", record),
                patch.object(pub.Output, "confirm_files", confirmed),
                patch.object(cli, "transmit", broken),
                patch.object(
                    cli.sys,
                    "stdin",
                    io.TextIOWrapper(io.BytesIO(json.dumps(self.receipt).encode())),
                ),
            ):
                self.assertEqual(cli.main([]), 1)
            self.assertEqual(steps, ["files", "inputs", "report"])
            self.assertEqual({p.name for p in self.out.iterdir()}, set(pub.NAMES))
            if repeat:
                self.assertEqual(
                    before, {p: p.stat().st_ino for p in self.out.glob("*.yaml")}
                )
            self.success()
