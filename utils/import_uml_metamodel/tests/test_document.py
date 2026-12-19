import json
import re
import sys
import unittest
from unittest.mock import patch

import yaml
from test_paths import Isolated
from utils.import_uml_metamodel.uml_document import XMI, parse_xml, render, verify

MODEL = f'''<r xmlns:x="{XMI}" xmlns:m="{XMI}" xmlns="{XMI}" id="v">
  <ownedComment name="State" x:id="v"><body>OCL &#13;
  x</body></ownedComment><b m:id="v" xmlns:m="{XMI}" href="u#a"/>
  <child xmlns:m="other" m:id="v" x:idref="v" x:type="v"><c id="v"/></child>
  <s name="Vertex" m:id="v"/><unique x:id="solo"/>
</r>'''.encode()


class Document(Isolated):
    def checked(self,data):
        t, ids = parse_xml(data)
        buf=render(t,ids)
        warnings=[]
        verify(buf,t,ids,warnings)
        return yaml.safe_load(buf),buf,warnings

    def test_representation(self):
        data = ('<?xml version="1.0"?><r xmlns="uri" xmlns:mofext="tag">'
                '<packageImport visibility="public"/><mofext:Tag xmlns="" language="" href="#x"/>'
                '<body> до <![CDATA[a < b]]>&#13;\n\tпосле </body><body/>'
                '<space> \n\t </space><types a="true" b="2" c="*" d=""/>'
                '<b xml:space="preserve"><a xml:space="default"> <b/> </a></b></r>').encode()
        t,_,_=self.checked(data)
        c=t["children"]
        self.assertEqual(t["attributes"],{"xmlns":"uri","xmlns:mofext":"tag"})
        self.assertEqual(c[:2],[{"element":"packageImport","attributes":{"visibility":"public"}},
                                {"element":"mofext:Tag","attributes":{"xmlns":"","language":"","href":"#x"}}])
        self.assertEqual(c[2:5],[{"element":"body","text":" до a < b\r\n\tпосле "},
                                 {"element":"body"},{"element":"space","text":" \n\t "}])
        self.assertEqual(c[5]["attributes"],dict(a="true",b="2",c="*",d=""))
        t,_,_=self.checked(b'<r a=""><b>before <![CDATA[a < b]]> after</b></r>')
        self.assertEqual(t["children"][0]["text"],"before a < b after")
        t,_,_=self.checked(b"<r>&lt;&gt;&amp;&quot;&apos;&#13;&#xD;<![CDATA[<!DOCTYPE r>]]></r>")
        self.assertEqual(t["text"],"""<>&"'\r\r<!DOCTYPE r>""")

    def test_unsupported_preserves_previous(self):
        self.invoke()
        old={p:p.read_bytes() for p in self.out.iterdir() if p.is_file()}
        bad=self.src/"z.xml"
        for data,reason in [
            ("<!--x--><r/>","XML comment"),("<r/><!--x-->","XML comment"),("<r><!--x--></r>","XML comment"),
            ("<?p x?><r/>","processing instruction"),("<r/><?p x?>","processing instruction"),
            ("<r><?p x?></r>","processing instruction"),("<!DOCTYPE r><r/>","DOCTYPE"),
            ('<!DOCTYPE r SYSTEM "http://127.0.0.1/never"><r/>',"DOCTYPE"),
            ('<!DOCTYPE r [<!ENTITY x SYSTEM "file:///unavailable">]><r>&x;</r>',"DOCTYPE"),
            ("<p>Начало <b>текста</b> и продолжение.</p>","mixed content"),
            ("<p><b/>t<b/></p>","mixed content"),("<p><b/>t</p>","mixed content"),
            ('<r xml:space="preserve"><p><b/> </p></r>',"mixed content")]:
            with self.subTest(data=data):
                bad.write_text(data)
                rep=self.cli("--input-dir",self.src,good=False)
                self.assertIn(str(bad),rep["stage"])
                self.assertIn(reason,str(rep["errors"]))
                self.assertRegex(str(rep["errors"]),r"/1|\d+:\d+")
                self.assertEqual(old,{p:p.read_bytes() for p in self.out.iterdir() if p.is_file()})
        # Guard at the parser boundary, before DOM creation or any external resolver.
        with patch("utils.import_uml_metamodel.uml_document.minidom.parseString",side_effect=AssertionError):
            with self.assertRaisesRegex(ValueError,"DOCTYPE"):
                parse_xml(b'<!DOCTYPE r SYSTEM "file:///never"><r/>')

    def test_duplicate_groups(self):
        t,b,w=self.checked(MODEL)
        self.assertEqual([x["id"] for x in w],["v"])
        self.assertEqual(w[0]["xml"],w[0]["yaml"])
        self.assertEqual(w[0]["xml"],[("/1/1","x:id","State"),("/1/2","m:id",""),
                                     ("/1/4","m:id","Vertex")])
        for i,k in enumerate(["x:id","m:id","m:id"],1):
            self.assertIn(f'"{k}": "v"  # Дубль xmi:id ({i} из 3)'.encode(),b)
        self.assertEqual(b.count("# Дубль".encode()),3)
        for name in ["model","second"]:
            (self.src/(name+".xml")).write_text(f'<r xmlns:x="{XMI}" x:id="_0"/>')
        self.assertEqual(self.invoke()["warnings"],0)

    def test_independent_mutations(self):
        t,ids=parse_xml(MODEL)
        raw=render(t,ids).decode()
        for old,new in [("OCL","O CL"),("u#a","u#b"),('"solo"','true'),
                        ('"State"','"Vertex"'),('element: "ownedComment"','element: "b"')]:
            with self.assertRaisesRegex(ValueError,r"/1/.+: expected .+, got"):
                verify(raw.replace(old,new,1).encode(),t,ids,[])
        actual=yaml.safe_load(raw)
        actual["children"][1:3]=reversed(actual["children"][1:3])
        with self.assertRaisesRegex(ValueError,r"/1/.+: expected .+, got"):
            verify(yaml.safe_dump(actual).encode(),t,ids,[])
        for old,new in [('(1 из 3)','(2 из 3)'),('  # Дубль xmi:id (2 из 3)',''),
                        ('"solo"\n','"solo"  # Дубль xmi:id (1 из 2)\n')]:
            with self.assertRaisesRegex(ValueError,r"expected|unexpected"):
                verify(raw.replace(old,new,1).encode(),t,ids,[])
        moved=raw.replace('  # Дубль xmi:id (2 из 3)','').replace('"u#a"','"u#a"  # Дубль xmi:id (2 из 3)')
        with self.assertRaisesRegex(ValueError,"expected"):
            verify(moved.encode(),t,ids,[])
        # Marker-shaped data is not a comment.
        self.checked('<r href="u#frag" text="# Дубль xmi:id"/>'.encode())

    def test_one_sided_warnings(self):
        for left,right in [(b'a',b'b'),(b'b',b'a')]:
            template=f'<r xmlns:x="{XMI}" x:id="a"><b x:id="VALUE"/></r>'.encode()
            t,ids=parse_xml(template.replace(b'VALUE',left))
            actual,other=parse_xml(template.replace(b'VALUE',right))
            warnings=[]
            with self.assertRaisesRegex(ValueError,"expected"):
                verify(render(actual,other),t,ids,warnings)
            self.assertEqual([warnings[0]["xmlCount"],warnings[0]["yamlCount"]],
                             [2,1] if left==b'a' else [1,2])

