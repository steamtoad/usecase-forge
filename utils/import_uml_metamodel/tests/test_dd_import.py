"""Import the DD 1.1 distribution through the public CLI, alongside UML."""
import json
import shutil
from hashlib import sha256
from pathlib import Path
from xml.dom import Node, minidom

import yaml
from jsonschema import Draft202012Validator

from test_paths import Isolated, UTILS, snapshot


DD_INPUT = Path("external/omg/dd/1.1/metamodel")
DD_OUTPUT = Path("import/omg/dd/1.1/metamodel")
UML_OUTPUT = Path("import/omg/uml/2.5.1/metamodel")
MANIFEST = ".import-manifest.json"
# Per source document: number of XMI IDs and href attributes.
COUNTS = {"DC.xml": (91, 12), "DG.xml": (423, 79), "DI.xml": (77, 10)}


def xml_tree(node):
    """Build the expected tree directly from the fixture, preserving child order."""
    tree = {"element": node.tagName}
    if node.hasAttributes():
        tree["attributes"] = dict(node.attributes.items())
    children = [c for c in node.childNodes if c.nodeType == Node.ELEMENT_NODE]
    text = "".join(c.data for c in node.childNodes
                   if c.nodeType in (Node.TEXT_NODE, Node.CDATA_SECTION_NODE))
    if children:
        if text.strip(" \t\r\n"):
            raise AssertionError(f"Unexpected mixed content in DD fixture at {node.tagName}")
        tree["children"] = [xml_tree(c) for c in children]
    elif text:
        tree["text"] = text
    return tree


class DiagramDefinitionImport(Isolated):
    def test_dd_11_input_only(self):
        repo = UTILS.parents[1]
        project = self.root / "copy"
        script = self.copied_tool()
        source, output, neighbor = project / DD_INPUT, project / DD_OUTPUT, project / UML_OUTPUT
        shutil.copytree(repo / DD_INPUT, source)
        shutil.copytree(repo / UML_OUTPUT, neighbor)
        self.assertFalse(output.exists())
        self.assertEqual(sorted(p.name for p in source.glob("*.xml")), list(COUNTS))

        originals = snapshot(source)
        uml = snapshot(neighbor)
        self.assertIn(Path(MANIFEST), uml)
        schema = json.loads((script.parent / "import-manifest.schema.json").read_bytes())
        validator = Draft202012Validator(schema)
        first_yaml = {}
        for publication in ("CREATED", "UNCHANGED"):
            report = self.cli("--input-dir", DD_INPUT, script=script.relative_to(project), cwd=project)
            self.assertEqual(report["input"], str(source))
            self.assertEqual(report["output"], str(output))
            self.assertEqual((report["status"], report["manifest"]), ("PASS", "PUBLISHED"))
            self.assertEqual((report["documents"], report["warnings"], report["errorCount"]), (3, 0, 0))
            self.assertEqual(report["errors"], [])
            self.assertEqual([row["xml"] for row in report["files"]], list(COUNTS))
            self.assertEqual(sorted(p.name for p in output.iterdir()),
                             [MANIFEST, "DC.yaml", "DG.yaml", "DI.yaml"])

            pairs = []
            for row in report["files"]:
                xml = row["xml"]
                name = Path(xml).with_suffix(".yaml").name
                with self.subTest(run=publication, xml=xml):
                    self.assertEqual((row["yaml"], row["verify"], row["publish"]),
                                     (name, "PASS", publication))
                    self.assertEqual((row["warningCount"], row["warnings"]), (0, []))
                    data = (output / name).read_bytes()
                    if publication == "CREATED":
                        first_yaml[name] = data
                    else:
                        self.assertEqual(data, first_yaml[name])

                    raw = originals[Path(xml)]
                    with minidom.parseString(raw) as document:
                        elements = document.getElementsByTagName("*")
                        ids = sum(n.hasAttributeNS("http://www.omg.org/spec/XMI/20131001", "id")
                                  for n in elements)
                        hrefs = [n.getAttribute("href") for n in elements if n.hasAttribute("href")]
                        self.assertEqual((ids, len(hrefs)), COUNTS[xml])
                        if xml == "DI.xml":
                            imports = document.getElementsByTagName("importedPackage")
                            self.assertIn("http://www.omg.org/spec/DD/20131001/DC.xmi#_0",
                                          [n.getAttribute("href") for n in imports])
                        # Comparing all attributes at each child position also checks every href.
                        self.assertEqual(yaml.safe_load(data), xml_tree(document.documentElement))
                    pairs.append(dict(xml=xml, yaml=name, xmlSha256=sha256(raw).hexdigest(),
                                      yamlSha256=sha256(data).hexdigest()))

            manifest = json.loads((output / MANIFEST).read_bytes())
            validator.validate(manifest)
            self.assertEqual(manifest["formatVersion"], 1)
            self.assertEqual(manifest["files"], pairs)
            self.assertEqual(snapshot(source), originals)
            self.assertEqual(snapshot(neighbor), uml)

