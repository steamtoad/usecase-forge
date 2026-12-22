import contextlib
import io
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch, MagicMock

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import sync_external as app


def snapshot(p):
    return {str(k.relative_to(p)): app.sha(k.read_bytes()) for k in p.rglob("*") if k.is_file()}


class SyncTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.work = Path(tmp.name)
        self.supply = app.DEFAULT_DEST
        self.dest = self.work / "project" / "external"
        self.catalog = app.Catalog(self.supply / app.MAP)

    def cli(self, mode, *opts, ok=True):
        stream = io.StringIO()
        with contextlib.redirect_stdout(stream):
            code = app.main([mode, "--dest", str(self.dest), *map(str, opts)])
        report = yaml.safe_load(stream.getvalue())
        self.assertEqual(code, int(not ok), report)
        self.assertEqual(report["status"], "PASS" if ok else "FAIL", report)
        return report

    def sync(self, *opts, **kwargs):
        return self.cli("sync", "--mirror", self.supply, *opts, **kwargs)

    def new_map(self, mutate):
        d = yaml.safe_load(self.catalog.raw)
        mutate(d)
        p = self.work / "catalog" / "sources.yaml"
        p.parent.mkdir(exist_ok=True)
        for name in self.catalog.docs:
            (p.parent / name).parent.mkdir(exist_ok=True, parents=True)
            shutil.copyfile(self.supply / name, p.parent / name)
        p.write_text(yaml.safe_dump(d, allow_unicode=True, sort_keys=False), encoding="utf-8")
        return p

    def test_graph_cycle_and_readonly_plan(self):
        r = self.cli("plan", "--root", "ecb")
        self.assertFalse(self.dest.parent.exists())
        self.assertEqual(len({x["id"] for x in r["files"]}), 21)
        self.assertEqual(r["roots"], ["ecb"])
        self.assertEqual(self.cli("plan", "--root", "ecb", "--root", "ecb")["resources"], 21)
        self.assertIn("Unknown resource", self.cli("plan", "--root", "absent", ok=False)["error"])

    def test_mirror_partial_full_and_noop(self):
        r = self.sync("--root", "ecb")
        self.assertEqual((r["xml"], r["edges"], r["positions"]), (11, 25, 3380))
        self.cli("verify", "--root", "ecb")
        self.cli("verify", ok=False)
        r = self.sync()
        self.assertTrue(Path(r["backup"]).exists())
        record = yaml.safe_load(Path(r["exchange"]).read_bytes())
        self.assertEqual(record["stage"], r["backup"])
        self.assertEqual(record["previous"]["files"], snapshot(Path(r["backup"])))
        self.assertEqual((r["sets"], r["xml"], r["companions"], r["edges"], r["positions"]),
                         (9, 19, 10, 41, 3890))
        first = snapshot(self.dest)
        with patch.object(app, "download", side_effect=AssertionError):
            self.assertTrue(self.cli("verify")["verified"])
            self.assertEqual(self.cli("sync")["changed"], [])
        self.assertEqual(first, snapshot(self.dest))

    def test_bad_map(self):
        def wrong(d):
            d["files"][self.catalog.paths["ecb"]]["requires"][0]["revision"] = "mismatch"
        self.assertIn("revision", self.cli("plan", "--map", self.new_map(wrong), ok=False)["error"])
        p = self.new_map(lambda d: d["files"].update({"../escape": {}}))
        self.assertIn("Unsafe", self.sync("--map", p, ok=False)["error"])
        p.write_bytes(self.catalog.raw + b"roots: []\n")
        self.assertIn("Duplicate", self.sync("--map", p, ok=False)["error"])
        self.assertFalse(self.dest.exists())

    def test_actual_edges_checked(self):
        def broken(d):
            d["files"][self.catalog.paths["ecb"]]["requires"][0]["positions"] += 1
        self.assertIn("declared", self.sync("--map", self.new_map(broken), ok=False)["error"])
        self.assertFalse(self.dest.exists())

    def test_local_drift_does_not_get_overwritten(self):
        self.sync("--root", "ecb")
        (self.dest / self.catalog.paths["ecb"]).write_bytes(b"edited")
        before = snapshot(self.dest)
        self.assertIn("expected", self.cli("verify", "--root", "ecb", ok=False)["error"])
        self.assertIn("drift", self.sync(ok=False)["error"])
        self.assertEqual(snapshot(self.dest), before)

    def test_refuse_symlink_and_unregistered_xml(self):
        self.dest.mkdir(parents=True)
        link = self.dest / "foreign"
        link.symlink_to(self.work)
        self.assertIn("Symlink", self.sync(ok=False)["error"])
        link.unlink()
        (self.dest / "unknown.xml").touch()
        self.assertIn("Unmanaged XML", self.sync(ok=False)["error"])

    def test_failed_fetch_preserves_previous_directory(self):
        self.sync("--root", "omg.standard")
        before = snapshot(self.dest)
        with patch.object(app, "download", return_value=b"not the expected bytes"):
            self.assertIn("expected", self.cli("sync", ok=False)["error"])
        self.assertEqual(before, snapshot(self.dest))
        self.assertFalse(list(self.dest.parent.glob(".external-backup-*")))

    def prepare_update(self):
        self.sync()
        (self.dest / "private.txt").write_text("keep")
        before = snapshot(self.dest)
        key = self.catalog.paths["ecb"]
        partner = self.catalog.paths["ecb.license"]
        new_data = (self.supply / key).read_bytes() + b"\n"
        feed = self.work / "mirror"
        (feed / key).parent.mkdir(parents=True)
        (feed / key).write_bytes(new_data)
        def changed(d):
            d["files"][key].update(sha256=app.sha(new_data), bytes=len(new_data))
        f = self.new_map(changed)
        self.assertIn("new revision", self.cli("update", "--map", f, "--mirror", feed, ok=False)["error"])
        def approved(d):
            changed(d)
            rev = "a" * 40
            p = d["projects"]["dmpe/OOAD-UML"]
            old = p["commit"]
            p.update(commit=rev, revision=rev)
            for k in [key, partner]:
                row = d["files"][k]
                row.update(revision=rev, source=row["source"].replace(old, rev),
                           download=row["download"].replace(old, rev))
        f = self.new_map(approved)
        return before, key, new_data, f, feed

    def test_catalog_update_requires_new_revision_and_preserves_backup(self):
        before, key, new_data, f, feed = self.prepare_update()
        self.cli("update", "--map", f, "--mirror", self.supply, ok=False)
        self.assertEqual(before, snapshot(self.dest))
        result = self.cli("update", "--map", f, "--mirror", feed)
        self.assertEqual(snapshot(Path(result["backup"])), before)
        self.assertEqual((self.dest / key).read_bytes(), new_data)
        self.assertEqual((self.dest / "private.txt").read_text(), "keep")
        self.assertTrue(self.cli("verify")["verified"])

    def fresh_verify(self, dest, pinned, *opts, ok=True):
        proc = subprocess.run(
            [sys.executable, "-B", app.__file__, "verify", "--dest", str(dest),
             "--map", str(pinned), *opts], capture_output=True, text=True, timeout=60)
        self.assertEqual(proc.returncode, 0 if ok else 1, (proc.stdout, proc.stderr))
        report = yaml.safe_load(proc.stdout)
        self.assertEqual(report["status"], "PASS" if ok else "FAIL", report)
        if ok:
            self.assertEqual(report["mapSha256"], app.sha(pinned.read_bytes()))
            self.assertEqual(report["destination"], str(dest.absolute()))
            self.assertTrue(report["verified"])
        return report

    def interrupt_after_exchange(self, mode):
        old_map = self.supply / app.MAP
        if mode == "update":
            before, _, _, new_map, feed = self.prepare_update()
        else:
            self.sync("--root", "ecb")
            self.fresh_verify(self.dest, old_map, "--root", "ecb")
            (self.dest / "private.txt").write_text("keep")
            before, new_map, feed = snapshot(self.dest), old_map, self.supply
        real_publish = app.publish
        observed = {}

        def interrupt(dest, stage):
            records = list(dest.parent.glob(".external-exchange-*.yaml"))
            self.assertEqual(len(records), 1)
            observed["record"] = records[0].read_bytes()
            self.assertEqual(yaml.safe_load(observed["record"])["stage"], str(stage))
            observed["after"] = snapshot(stage)
            real_publish(dest, stage)
            self.assertEqual(snapshot(stage), before)
            self.assertEqual(snapshot(dest), observed["after"])
            observed["swapped"] = True
            raise KeyboardInterrupt

        with patch.object(app, "publish", side_effect=interrupt):
            with self.assertRaises(KeyboardInterrupt):
                self.cli(mode, "--map", new_map, "--mirror", feed)
        self.assertTrue(observed["swapped"])
        backups = list(self.dest.parent.glob(".external-backup-*"))
        self.assertEqual(len(backups), 1, "Previous supply lost after real exchange")
        backup = backups[0]
        self.assertEqual(snapshot(backup), before)
        self.assertEqual(snapshot(self.dest), observed["after"])
        records = list(self.dest.parent.glob(".external-exchange-*.yaml"))
        self.assertEqual(len(records), 1)
        self.assertEqual(records[0].read_bytes(), observed["record"])
        record = yaml.safe_load(records[0].read_bytes())
        self.assertEqual(record["mode"], mode)
        self.assertEqual(record["destination"], str(self.dest))
        self.assertEqual(record["stage"], str(backup))
        for side, path, pin in (("previous", backup, old_map), ("prepared", self.dest, new_map)):
            self.assertEqual(record[side]["mapSha256"], app.sha(pin.read_bytes()))
            self.assertEqual(record[side]["files"], snapshot(path))
            self.assertEqual(record[side]["inode"], path.stat().st_ino)
        return backup, old_map, new_map

    def test_g12_1_sync(self):
        _, _, new_map = self.interrupt_after_exchange("sync")
        self.assertEqual(self.fresh_verify(self.dest, new_map)["xml"], 19)

    def test_g12_1_update(self):
        _, old_map, new_map = self.interrupt_after_exchange("update")
        self.fresh_verify(self.dest, old_map, ok=False)
        self.assertEqual(self.fresh_verify(self.dest, new_map)["xml"], 19)

    def restore_after_failed_check(self, mode, damage_previous=False):
        backup, old_map, new_map = self.interrupt_after_exchange(mode)
        key = self.catalog.paths["ecb"]
        (self.dest / key).write_bytes(b"damaged B")
        if damage_previous:
            (backup / key).write_bytes(b"damaged A")
        originals = snapshot(backup), snapshot(self.dest)
        rejected = self.fresh_verify(self.dest, new_map, ok=False)
        self.assertIn(key, rejected["error"])
        restored = self.work / "restore" / "external"
        shutil.copytree(backup, restored)
        self.assertEqual(snapshot(restored), originals[0])
        full = mode == "update" and not damage_previous
        checked = self.fresh_verify(restored, old_map, ok=full)
        if full:
            self.assertEqual(checked["xml"], 19)
            self.fresh_verify(restored, new_map, ok=False)
        elif mode == "update":
            self.assertIn(key, checked["error"])
        else:
            # A was a verified selection under the same map. It cannot
            # authorize a full transfer, even when that selection passes.
            self.assertIn("Missing", checked["error"])
            partial = self.fresh_verify(restored, old_map, "--root", "ecb",
                                        ok=not damage_previous)
            if damage_previous:
                self.assertIn(key, partial["error"])
            else:
                self.assertEqual(partial["xml"], 11)
        self.assertEqual((snapshot(backup), snapshot(self.dest)), originals)

    def test_g12_2_update_restores_verified_a(self):
        self.restore_after_failed_check("update")

    def test_g12_2_sync_restores_selection_but_blocks_full_transfer(self):
        self.restore_after_failed_check("sync")

    def test_g12_2_update_rejects_both_damaged_versions(self):
        self.restore_after_failed_check("update", damage_previous=True)

    def test_g12_2_sync_rejects_both_damaged_versions(self):
        self.restore_after_failed_check("sync", damage_previous=True)

    def test_exchange_record_failure_keeps_original(self):
        self.sync("--root", "ecb")
        before = snapshot(self.dest)
        with patch.object(app, "record_exchange", side_effect=OSError("cannot record")), \
                patch.object(app, "publish", side_effect=AssertionError):
            self.sync(ok=False)
        self.assertEqual(before, snapshot(self.dest))
        self.assertFalse(list(self.dest.parent.glob(".external-backup-*")))

    def test_interrupted_publication(self):
        self.sync("--root", "ecb")
        before = snapshot(self.dest)
        with patch.object(app, "publish", side_effect=OSError("test failure")):
            self.sync(ok=False)
        self.assertEqual(before, snapshot(self.dest))

    def test_explicit_legacy_seed(self):
        seed = self.work / "old"
        for key, entry in self.catalog.files.items():
            if "legacyPath" in entry:
                app.write(seed, entry["legacyPath"], (self.supply / key).read_bytes())
        with patch.object(app, "download", side_effect=AssertionError):
            self.assertEqual(self.cli("sync", "--root", "omg.dg", "--seed", seed)["xml"], 3)
        (seed / self.catalog.files[self.catalog.paths["ecb"]]["legacyPath"]).unlink()
        self.assertIn("Missing", self.sync("--seed", seed, ok=False)["error"])

    def test_https_transport_uses_pinned_files(self):
        data = {row["download"]: name for name, row in self.catalog.files.items()}
        calls = []
        def fake_open(req, timeout):
            url = req.full_url
            calls.append(url)
            response = MagicMock()
            response.__enter__.return_value = response
            response.status = 200
            response.geturl.return_value = url
            response.read.return_value = (self.supply / data[url]).read_bytes()
            return response
        with patch.object(app.request, "build_opener") as build:
            build.return_value.open.side_effect = fake_open
            self.assertEqual(self.cli("sync")["resources"], 29)
        self.assertCountEqual(calls, list(data))
        self.assertTrue(all("/blob/" not in u for u in calls))
        with self.assertRaises(app.Failure):
            app.SecureRedirect().redirect_request(None, None, 302, "", {}, "http://example.org/a")


if __name__ == "__main__":
    unittest.main()
