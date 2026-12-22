import contextlib
import json
import os
import shutil
import signal
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

UTILS = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(UTILS.parents[1]))
import utils.import_uml_metamodel.import_uml_metamodel as imp
import utils.import_uml_metamodel.uml_paths as paths


def snapshot(root):
    return {p.relative_to(root): p.read_bytes() if p.is_file() else None
            for p in root.rglob("*")}


class Isolated(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.src = self.root / "external/model"
        self.out = self.root / "import/model"
        self.src.mkdir(parents=True)
        self.xml = self.src / "model.xml"
        self.xml.write_text("<r/>")

    def invoke(self, good=True):
        report = imp.run(self.src, self.out)
        self.assertEqual(report["status"], "PASS" if good else "FAIL", report)
        return report

    def cli(self, *args, good=True, cwd=None, script=None):
        p = subprocess.run([sys.executable, script or UTILS / "import_uml_metamodel.py", *args],
                           cwd=cwd or self.root, capture_output=True, timeout=15)
        self.assertEqual(p.returncode == 0, good, (p.stdout, p.stderr))
        return json.loads(p.stdout)

    def copied_tool(self):
        dst = self.root / "copy/utils/import_uml_metamodel"
        shutil.copytree(UTILS, dst)
        return dst / "import_uml_metamodel.py"


class Paths(Isolated):
    def test_missing_stock_input_with_legacy_copy(self):
        script = self.copied_tool()
        project = script.parents[2]
        legacy = project / "external/uml_2.5.1/metamodel"
        legacy.mkdir(parents=True)
        (legacy / "model.xml").write_text("<model/>")

        report = self.cli(script=script, good=False)

        self.assertEqual(report["input"], str(project / "external/omg/uml/2.5.1/metamodel"))
        self.assertEqual(report["status"], "FAIL")
        self.assertFalse((project / "import").exists())

    def test_relocated_entry_point(self):
        from hashlib import sha256
        from jsonschema import Draft202012Validator
        import yaml

        project = self.root / "copy"
        script = self.copied_tool()
        entry = Path("utils/import_uml_metamodel/import_uml_metamodel.py")
        self.assertEqual(script, project / entry)
        src = project / "external/omg/uml/2.5.1/metamodel"
        out = project / "import/omg/uml/2.5.1/metamodel"
        src.mkdir(parents=True)
        xml = src / "model.xml"
        xml.write_bytes(b'<model name="example"><leaf>text</leaf></model>')
        elsewhere = self.root / "elsewhere"
        elsewhere.mkdir()

        with patch.dict(os.environ):
            os.environ.pop("PYTHONPATH", None)
            help_run = subprocess.run([sys.executable, entry, "--help"], cwd=project,
                                      capture_output=True, check=True, text=True)
            for flag in ["--input-dir", "--output-dir"]:
                self.assertIn(flag, help_run.stdout)
            self.assertFalse(out.exists())
            for command, cwd, publish in [(entry, project, "CREATED"), (script, elsewhere, "UNCHANGED")]:
                report = self.cli(script=command, cwd=cwd)
                self.assertEqual((report["input"], report["output"]), (str(src), str(out)))
                self.assertEqual(report["status"], "PASS")
                self.assertEqual(report["manifest"], "PUBLISHED")
                row, = report["files"]
                self.assertEqual((row["verify"], row["publish"]), ("PASS", publish))
                data = (out / "model.yaml").read_bytes()
                if publish == "CREATED":
                    first_bytes = data
                else:
                    self.assertEqual(data, first_bytes)
                self.assertEqual(yaml.safe_load(data), {"element": "model", "attributes": {"name": "example"},
                                 "children": [{"element": "leaf", "text": "text"}]})
                manifest = json.loads((out / paths.MANIFEST).read_bytes())
                schema = json.loads((script.parent / "import-manifest.schema.json").read_bytes())
                Draft202012Validator(schema).validate(manifest)
                self.assertEqual(manifest["files"], [dict(xml="model.xml", yaml="model.yaml",
                                 xmlSha256=sha256(xml.read_bytes()).hexdigest(),
                                 yamlSha256=sha256(data).hexdigest())])
            report = self.cli("--input-dir", os.path.relpath(src, elsewhere), "--output-dir",
                              os.path.relpath(out, elsewhere), script=script, cwd=elsewhere)
            self.assertEqual(report["files"][0]["publish"], "UNCHANGED")
        self.assertEqual(list(elsewhere.iterdir()), [])
        for name in ("external", "import"):
            self.assertFalse((project / "utils" / name).exists())



    def test_examples(self):
        script = self.copied_tool()
        project = self.root / "copy"
        default = project / paths.DEFAULT_INPUT
        default.mkdir(parents=True)
        shutil.copy(self.xml, default)
        self.assertEqual(self.cli(script=script)["output"], str(project / paths.DEFAULT_OUTPUT))
        for flag, src, dst in [("--input-dir", "external/uml_2.6/metamodel", "import/uml_2.6/metamodel"),
                               ("--output-dir", "external/bpmn_2.0/schema", "import/bpmn_2.0/schema")]:
            (project / src).mkdir(parents=True)
            shutil.copy(self.xml, project / src)
            rep = self.cli(flag, src if flag == "--input-dir" else dst, cwd=project, script=script)
            self.assertEqual((rep["input"], rep["output"]), (str(project / src), str(project / dst)))
        dst = self.root / "trial" / paths.DEFAULT_OUTPUT
        self.cli("--input-dir", paths.DEFAULT_INPUT, "--output-dir", dst, cwd=project, script=script)
        self.assertTrue((dst / "model.yaml").is_file())

    def test_mirrors(self):
        for a,b,first in [("import/external/model","import/import/model",0),
                          ("external/external/model","external/import/model",1),
                          ("external/v/external/model","import/v/external/model",0)]:
            pair = self.root / a, self.root / b
            pair[0].mkdir(parents=True)
            shutil.copy(self.xml, pair[0])
            self.cli(("--input-dir", "--output-dir")[first], pair[first])
            self.cli("--input-dir", pair[0], "--output-dir", pair[1])
            self.assertTrue((pair[1] / "model.yaml").exists())
        with patch.object(paths,"PROJECT",self.root), patch.object(paths,"DEFAULT_INPUT",Path("raw/v")), \
             patch.object(paths,"DEFAULT_OUTPUT",Path("result/v")):
            pair = self.root/"raw/v", self.root/"result/v"
            pair[0].mkdir(parents=True)
            shutil.copy(self.xml,pair[0])
            for args in [(None,None),(pair[0],None),(None,pair[1]),pair]:
                self.assertEqual(imp.run(*args)["status"], "PASS")
            for args in [(self.src,None),(None,self.out),(self.src,self.out)]:
                self.assertEqual(imp.run(*args)["status"], "FAIL")

    def test_bad_paths_no_mutations(self):
        self.invoke()
        for src, dst in [(self.root/"external-copy/model",None),(self.root/"none",None),
                         (self.src,self.root/"import/Model"),(self.src,self.root/"import/v/model"),
                         (self.root/"external/a/model",self.root/"import/b/model"),
                         (self.root/"external/a/b",self.root/"import/b/a"),
                         (self.root/"external/missing",None),(None,self.root/"import/missing"),
                         (self.src,self.src/"import/model"),(self.src,self.src/"../model")]:
            before = snapshot(self.root)
            with patch.object(imp,"lock",side_effect=AssertionError):
                rep = imp.run(src,dst)
            self.assertEqual(rep["status"], "FAIL")
            self.assertTrue(any(str(p) in str(rep["errors"]) for p in (src, dst, rep["input"], rep["output"]) if p is not None), rep)
            self.assertEqual(snapshot(self.root),before)
        self.out = self.root/"else/import/model"
        self.out.parent.mkdir(parents=True)
        self.out.touch()
        self.assertIn(str(self.out), str(self.invoke(False)))

    def test_discovery_and_empty(self):
        self.invoke()
        (self.src/"nested").mkdir()
        (self.src/"nested/model.xml").write_text("<bad")
        (self.src/"other.json").touch()
        self.xml.unlink()
        for nested in [True, False]:
            before = snapshot(self.out)
            report = self.cli("--input-dir",self.src,good=False)
            self.assertIn(str(self.src),str(report["errors"]))
            self.assertEqual(before,snapshot(self.out))
            if nested:
                shutil.rmtree(self.src/"nested")
                (self.src/"other.json").unlink()
        for name in ["Z","a.b","q","model.v2","f","aa"]:
            (self.src/(name+".xml")).write_text("<r/>")
        rows=self.invoke()["files"]
        self.assertEqual([r["xml"] for r in rows], sorted(p.name for p in self.src.iterdir()))
        self.assertTrue((self.out/"model.v2.yaml").exists())

    def test_readonly_and_redirects(self):
        (self.src/"nested").mkdir()
        (self.src/"nested/.hidden").write_bytes(b"keep")
        before = snapshot(self.src)
        for p in [self.src, *self.src.rglob("*")]:
            p.chmod(0o555 if p.is_dir() else 0o444)
            self.addCleanup(p.chmod,0o755)
        self.invoke()
        for dst in [self.root/"alias/import/model",self.root/"alias/import/model/sub/import/model"]:
            link=self.root/"alias/import/model"
            link.parent.mkdir(parents=True,exist_ok=True)
            if not link.is_symlink():
                link.symlink_to(self.src)
            with patch.object(imp,"lock",side_effect=AssertionError):
                self.assertEqual(imp.run(self.src,dst)["status"],"FAIL")
        # A symlink before .. affects the actual destination.
        hop=self.root/"hop"
        hop.symlink_to(self.src/"nested")
        with patch.object(imp,"lock",side_effect=AssertionError):
            self.assertEqual(imp.run(self.src,hop/"../import/model")["status"],"FAIL")
        self.assertEqual(snapshot(self.src),before)

    def test_os_protected_areas(self):
        for name in ["test","catalog","arbitrary"]:
            area=self.root/name
            area.mkdir()
            for existing in [False, True]:
                dst=area/"import/model"
                if existing:
                    dst.mkdir(parents=True)
                protected=dst if existing else area
                protected.chmod(0o555)
                try:
                    alias=self.root/("link-"+name)
                    if not alias.is_symlink():
                        alias.symlink_to(area)
                    for base in [area,alias]:
                        for suffix in ["model","model/sub"]:
                            src=self.root/"external"/suffix
                            src.mkdir(exist_ok=True,parents=True)
                            if existing and suffix.endswith("sub"):
                                self.assertFalse((dst/"sub").exists())
                            with patch.object(imp,"lock",side_effect=AssertionError):
                                self.assertEqual(imp.run(src,base/"import"/suffix)["status"],"FAIL")
                    # Infer the protected destination from a sibling input alias.
                    if not (area/"external").exists() and existing:
                        (area/"external").symlink_to(self.src.parent)
                        with patch.object(imp,"lock",side_effect=AssertionError):
                            self.assertEqual(imp.run(area/"external/model",None)["status"],"FAIL")
                finally:
                    protected.chmod(0o755)

    def test_service_aliases(self):
        self.out.mkdir(parents=True)
        for name,target in [(paths.WORK,self.src),(paths.MANIFEST,self.xml),
                            (paths.WORK,self.root/"foreign"),(paths.MANIFEST,self.root/"elsewhere")]:
            p=self.out/name
            p.symlink_to(target)
            with patch.object(imp,"lock",side_effect=AssertionError):
                self.assertIn(str(p),str(self.invoke(False)))
            p.unlink()
        os.link(self.xml,self.out/paths.MANIFEST)
        with patch.object(imp,"lock",side_effect=AssertionError):
            self.assertIn(str(self.out/paths.MANIFEST),str(self.invoke(False)))
        (self.out/paths.MANIFEST).unlink()
        # The directory itself is the lock. The report goes to a stream.
        with self.xml.open("ab") as redirected:
            with patch.object(sys,"stdout",redirected), patch.object(imp,"lock",side_effect=AssertionError):
                rep=self.invoke(False)
            self.assertIn(str(self.xml),str(rep["errors"]))

    def test_target_identity(self):
        self.invoke()
        target=self.out/"model.yaml"
        source=self.xml.read_bytes()
        manifest=(self.out/paths.MANIFEST).read_bytes()
        for hard in [False, True]:
            target.unlink()
            if hard:
                os.link(self.xml,target)
            else:
                target.symlink_to(self.xml)
            rep=self.invoke(False)
            self.assertIn(str(target),str(rep["errors"]))
            self.assertIn(str(self.xml),str(rep["errors"]))
            self.assertEqual(self.xml.read_bytes(),source)
            self.assertEqual((self.out/paths.MANIFEST).read_bytes(),manifest)

    def test_concurrent_processes(self):
        self.out.mkdir(parents=True)
        alias=self.root/"alias/import/model"
        alias.parent.mkdir(parents=True)
        alias.symlink_to(self.out)
        script = """import sys
sys.path.insert(0,sys.argv[1])
from utils.import_uml_metamodel import import_uml_metamodel as m
real=m.xml_names
def hold(src):
    print('locked', flush=True)
    sys.stdin.readline()
    return real(src)
m.xml_names=hold
sys.exit(m.run(*sys.argv[2:])['status']!='PASS')
"""
        for crash in [False, True]:
            with subprocess.Popen([sys.executable,"-c",script,str(UTILS.parents[1]),self.src,self.out],
                                  stdin=subprocess.PIPE,stdout=subprocess.PIPE,text=True) as owner:
                try:
                    self.assertEqual(owner.stdout.readline().strip(),"locked")
                    for dst in [self.out,alias]:
                        r=self.cli("--input-dir",self.src,"--output-dir",dst,good=False)
                        self.assertEqual((r["stage"],r["documents"]),("lock",0))
                    self.cli("--input-dir",self.src,"--output-dir",self.root/"other/import/model")
                    if crash:
                        owner.kill()
                    else:
                        owner.stdin.write("\n")
                        owner.stdin.flush()
                    self.assertEqual(owner.wait(timeout=5),-signal.SIGKILL if crash else 0)
                finally:
                    owner.kill()
            self.assertEqual(self.cli("--input-dir",self.src)["files"][0]["publish"],"UNCHANGED")

