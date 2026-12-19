from unittest.mock import patch

from fixtures import Fixture, item, snapshot, tree

from utils.resolve_uml_metamodel_references import publication
from utils.resolve_uml_metamodel_references import (
    resolve_uml_metamodel_references as cli,
)


class FailureBoundaryTests(Fixture):
    def test_multiple_documents_in_order_and_incomplete_resolution(self):
        self.pair(
            "uml",
            {
                "a": tree(item("P", "Property", type="missing")),
                "z": tree(item("Q", "Property", type="x y")),
            },
        )
        r = self.failure("resolution", "INVALID_REFERENCE")
        self.assertEqual(
            [(e["document"], e["code"]) for e in r["errors"]],
            [("uml/a.yaml", "MISSING_TARGET"), ("uml/z.yaml", "INVALID_REFERENCE")],
        )
        self.assertEqual(r["summary"], {"references": 2, "resolved": 0, "failed": 2})
        from utils.resolve_uml_metamodel_references.resolution import Resolver

        with patch.object(Resolver, "resolve", side_effect=KeyboardInterrupt):
            r = self.failure("resolution")
        self.assertEqual(
            r["summary"], {"references": 2, "resolved": None, "failed": None}
        )
        self.assertIsNone(r["typeRuleCounts"])

    def test_protected_trees_observed_during_cleanup(self):
        x, y = self.pair("uml", {"a": tree()})
        protected = (x, y, self.cfg)
        before = snapshot(*protected)

        def times():
            return {p: (p.stat().st_ctime_ns, p.stat().st_mtime_ns) for p in before}

        unchanged = times()
        for phase in ("success", "interrupt", "refusal", "confirmation"):
            with (
                patch.object(cli, "verify", wraps=cli.verify) as check,
                patch.object(
                    publication.Output,
                    "current",
                    autospec=True,
                    side_effect=publication.Output.current,
                ) as current,
            ):
                if phase == "interrupt":
                    check.side_effect = KeyboardInterrupt()
                if phase == "refusal":
                    check.side_effect = ValueError("injected refusal")
                if phase == "confirmation":
                    current.side_effect = [None, KeyboardInterrupt()]
                r = self.call()
            if phase == "success":
                self.assertEqual(r["status"], "PASS", r)
            else:
                self.assertEqual(r["status"], "FAIL", r)
            if phase == "confirmation":
                self.assertEqual(r["stage"], "confirmation")
            self.assertEqual(snapshot(*protected), before)
            # A temporary create/unlink changes its parent even if final bytes match.
            self.assertEqual(times(), unchanged)
            self.assertEqual([p.name for p in self.out.iterdir()], ["references.yaml"])

    def test_xml_source_link_and_final_channel_alias(self):
        x, y = self.pair("uml", {"a": tree()})
        real = self.base / "actual"
        (x / "a.xml").rename(real)
        (x / "a.xml").symlink_to(real)
        self.graph()
        initial = real.read_bytes()
        import subprocess

        from fixtures import PUBLIC

        with real.open("ab") as fd:
            p = subprocess.run(
                [PUBLIC, "--config", self.cfg, "--output-dir", self.out],
                stdout=fd,
                stderr=subprocess.PIPE,
                check=False,
            )
        self.assertNotEqual(p.returncode, 0)
        self.assertEqual(real.read_bytes(), initial)
        old = self.out / "references.yaml"
        old.unlink()
        (x / "a.xml").unlink()
        (x / "a.xml").symlink_to(old)
        self.failure("paths")
        self.assertFalse(old.exists())

    def test_physical_config_base_replaced_at_same_path(self):
        import shutil

        directory = self.base / "settings"
        directory.mkdir()
        original = self.cfg
        self.cfg = directory / "rules.yaml"
        original.rename(self.cfg)
        real_check = cli.verify

        def switch(*args):
            real_check(*args)
            directory.rename(self.base / "previous-settings")
            shutil.copytree(self.base / "previous-settings", directory)

        with patch.object(cli, "verify", side_effect=switch):
            self.failure("verification", "INPUT_CHANGED")
        self.assertFalse((self.out / "references.yaml").exists())

    def test_report_uses_same_physical_spelling(self):
        self.out.mkdir()
        alias = self.out.with_name(self.out.name.upper())
        if not alias.exists():
            alias.symlink_to(self.out)
        first = self.call()
        second = self.call("--output-dir", alias)
        self.assertEqual(second, first)
