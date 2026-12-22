"""Cross-check the full packaged supply with a reader independent of the command."""

import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from consumer import accept
from stock_audit import verify_stock

from utils.resolve_uml_metamodel_references.tests.fixtures import ROOT, STOCK


class StockInventory(unittest.TestCase):
    def test_complete_supply(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            for name in ("external", "import"):
                shutil.copytree(ROOT / name, root / name)
            rules = root / STOCK.relative_to(ROOT)
            rules.parent.mkdir(parents=True)
            shutil.copyfile(STOCK, rules)
            folder = root / "resolved/version"
            public = Path(sys.executable).parent
            run = subprocess.run(
                [
                    public / "resolve-uml-metamodel-references",
                    "--config",
                    rules,
                    "--output-dir",
                    folder,
                ],
                cwd=root,
                capture_output=True,
                check=True,
            )
            receipt = {
                "exitCode": run.returncode,
                "report": json.loads(run.stdout),
                "graphDir": str(folder),
                "configPath": str(rules),
                "configBase": str(rules.parent),
            }
            release = subprocess.run(
                [public / "inventory-uml-metamodel-constructs"],
                input=json.dumps(receipt).encode(),
                cwd=root,
                capture_output=True,
                check=True,
            )
            graph = (folder / "references.yaml").read_bytes()
            out = root / "inventory/version"
            accepted = accept(release.returncode, release.stdout, out, graph)
            supply = {
                "uml": root / "import/omg/uml/2.5.1/metamodel",
                "dd": root / "import/omg/dd/1.1/metamodel",
            }
            self.assertEqual(
                verify_stock(accepted, graph, supply),
                {
                    "groups": 376,
                    "occurrences": 65958,
                    "examples": 400,
                    "packageQueries": 2,
                    "navigationRoutes": 5,
                },
            )
