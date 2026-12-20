import json
import subprocess
import sys
import time
from pathlib import Path

from support import InventoryCase


class Readers(InventoryCase):
    def test_publishers_blocked_until_last_reader_finishes_reporting(self):
        xml = Path(self.pair["xmlDir"])
        base = Path(self.pair["yamlDir"]).parents[2]
        src = base / "external/1/model"
        src.parent.mkdir(parents=True)
        xml.rename(src)
        self.pair["xmlDir"] = str(src)
        self.resolve()
        py = sys.executable
        root = Path(__file__).resolve().parents[3]
        importer = root / "utils/import_uml_metamodel/import_uml_metamodel.py"
        publishers = (
            [py, importer, "--input-dir", src],
            [
                Path(py).parent / "resolve-uml-metamodel-references",
                "--config",
                self.rules,
                "--output-dir",
                self.graph,
            ],
        )
        hold = """
import sys,os,time
from pathlib import Path
from utils.inventory_uml_metamodel_constructs import inventory_uml_metamodel_constructs as cli
send=cli.send
def hold(report, channels):
    if report["status"]=="PASS":
        Path(sys.argv[1]).touch()
        while not Path(sys.argv[2]).exists():time.sleep(.02)
    return send(report,channels)
cli.send=hold
sys.exit(cli.main(["--output-dir",sys.argv[3]]))
"""
        readers = []
        try:
            for i in (0, 1):
                ready, finish, dest = (
                    self.root / (name + str(i))
                    for name in ("ready", "finish", "output")
                )
                p = subprocess.Popen(
                    [py, "-B", "-c", hold, ready, finish, dest],
                    stdin=subprocess.PIPE,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE,
                )
                readers.append((p, finish))
                p.stdin.write(json.dumps(self.receipt).encode())
                p.stdin.close()
                for _ in range(500):
                    if ready.exists() or p.poll() is not None:
                        break
                    time.sleep(0.02)
                self.assertTrue(ready.exists())
            for p, finish in readers:
                for command in publishers:
                    r = subprocess.run(
                        command, check=False, capture_output=True, timeout=10
                    )
                    self.assertNotEqual(r.returncode, 0)
                    self.assertIn(b"FAIL", r.stdout)
                finish.touch()
                self.assertEqual(p.wait(timeout=10), 0)
            for command in publishers:
                r = subprocess.run(
                    command, check=False, capture_output=True, timeout=10
                )
                self.assertEqual(r.returncode, 0, r.stdout)
        finally:
            for p, finish in readers:
                finish.touch()
                if p.poll() is None:
                    p.kill()
                p.wait()
                p.stdout.close()
                p.stderr.close()
