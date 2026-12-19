"""Lossless XML projection and verification of the serialized YAML."""
import json
import re
from collections import defaultdict, deque
from xml.dom import Node, minidom
from xml.parsers import expat

import yaml

XMI = "http://www.omg.org/spec/XMI/20131001"


def parse_xml(data):
    parser = expat.ParserCreate()

    def reject(kind):
        def stop(*args):
            raise ValueError(f"{kind} at {parser.CurrentLineNumber}:{parser.CurrentColumnNumber + 1}")
        return stop

    # DOM implementations can reorder namespace declarations and represent an
    # empty xmlns as None. Keep the lexical attribute list from the same bytes.
    attributes = deque()
    parser.ordered_attributes = True
    parser.StartElementHandler = lambda name, pairs: attributes.append(dict(zip(pairs[::2], pairs[1::2])))
    parser.StartDoctypeDeclHandler = reject("DOCTYPE")
    parser.CommentHandler = reject("XML comment")
    parser.ProcessingInstructionHandler = reject("processing instruction")
    parser.Parse(data, True)
    ids = defaultdict(list)

    def visit(node, path, space, owner):
        tree = {"element": node.tagName}
        attrs = attributes.popleft()
        if attrs:
            tree["attributes"] = attrs
        owner = "/".join(filter(None, (owner, attrs.get("name"))))
        ident = node.getAttributeNodeNS(XMI, "id")
        if ident:
            ids[ident.value].append((path, ident.name, owner))
        space = attrs.get("xml:space", space)
        children = [c for c in node.childNodes if c.nodeType == Node.ELEMENT_NODE]
        chars = "".join(c.data for c in node.childNodes if c.nodeType in
                        (Node.TEXT_NODE, Node.CDATA_SECTION_NODE))
        if children:
            if chars.strip(" \t\r\n") or (space == "preserve" and chars):
                raise ValueError(f"{path} {node.tagName}: mixed content loses text position")
            tree["children"] = [visit(c, f"{path}/{i}", space, owner)
                                for i, c in enumerate(children, 1)]
        elif chars:
            tree["text"] = chars
        return tree

    with minidom.parseString(data) as document:
        tree = visit(document.documentElement, "/1", "default", "")
    return tree, ids


def annotations(ids):
    return {(path, key): f"# Дубль xmi:id ({i} из {len(group)})"
            for group in ids.values() if len(group) > 1
            for i, (path, key, _) in enumerate(group, 1)}


def quote(value):
    # JSON double-quoted escaping is compatible with YAML. Escape YAML line breaks
    # explicitly so the YAML reader will not fold them into spaces.
    encoded = re.sub(r"[\x7f-\x9f]", lambda m: f"\\u{ord(m[0]):04x}",
                     json.dumps(value, ensure_ascii=False))
    return (encoded.replace("\x85", "\\u0085")
            .replace("\u2028", "\\u2028").replace("\u2029", "\\u2029"))


def render(tree, ids):
    marks = annotations(ids)
    lines = []

    def emit(node, path, indent, bullet):
        lines.append(indent + bullet + "element: " + quote(node["element"]))
        pad = indent + " " * len(bullet)
        if "attributes" in node:
            lines.append(pad + "attributes:")
            for name, value in node["attributes"].items():
                mark = marks.get((path, name))
                lines.append(f"{pad}  {quote(name)}: {quote(value)}" + ("  " + mark if mark else ""))
        if "text" in node:
            lines.append(pad + "text: " + quote(node["text"]))
        if "children" in node:
            lines.append(pad + "children:")
            for i, child in enumerate(node["children"], 1):
                emit(child, f"{path}/{i}", pad + "  ", "- ")

    emit(tree, "/1", "", "")
    return ("\n".join(lines) + "\n").encode()


class CheckedLoader(getattr(yaml, "CSafeLoader", yaml.SafeLoader)):
    """Keep scalar locations and reject duplicate keys before dictionary insertion."""

    def construct_yaml_mapping(self, node):
        mapping = {}
        for k, v in node.value:
            key = self.construct_object(k)
            if not isinstance(key, str) or key in mapping:
                raise ValueError(f"invalid or repeated YAML key {key!r} at line {k.start_mark.line + 1}")
            mapping[key] = self.construct_object(v, deep=True)
            if isinstance(v, yaml.ScalarNode):
                self.positions[id(mapping), key] = (v.end_mark.line, v.end_mark.column)
        return mapping


CheckedLoader.add_constructor("tag:yaml.org,2002:map", CheckedLoader.construct_yaml_mapping)


def compare(expected, actual, path):
    def mismatch(want, got):
        raise ValueError(f"{path}: expected {want!r}, got {got!r}")

    if type(expected) != type(actual):
        mismatch(expected, actual)
    if isinstance(expected, dict):
        if expected.keys() != actual.keys():
            mismatch(list(expected), list(actual))
        for key in expected:
            compare(expected[key], actual[key], f"{path}/{key}")
    elif isinstance(expected, list):
        if len(expected) != len(actual):
            mismatch(len(expected), len(actual))
        for i, (left, right) in enumerate(zip(expected, actual), 1):
            compare(left, right, f"{path}/{i}")
    elif expected != actual:
        mismatch(expected, actual)


def verify(data, expected, xml_ids, warnings):
    source = data.decode("utf-8")
    loader = CheckedLoader(source)
    loader.positions = {}
    try:
        actual = loader.get_single_data()
    finally:
        loader.dispose()
    ids = defaultdict(list)
    locations = {}

    def walk(node, path, scope, owner):
        if not isinstance(node, dict):
            return
        attrs = node.get("attributes", {})
        if isinstance(attrs, dict):
            scope = {**scope, **{k[6:]: v for k, v in attrs.items() if k.startswith("xmlns:")}}
            if isinstance(attrs.get("name"), str):
                owner = "/".join(filter(None, (owner, attrs["name"])))
            for key, value in attrs.items():
                prefix, colon, local = key.partition(":")
                if colon and local == "id" and scope.get(prefix) == XMI and isinstance(value, str):
                    ids[value].append((path, key, owner))
                    locations[path, key] = loader.positions[id(attrs), key]
        if isinstance(node.get("children"), list):
            for i, child in enumerate(node["children"], 1):
                walk(child, f"{path}/{i}", scope, owner)

    walk(actual, "/1", {}, "")
    for value in dict.fromkeys([*xml_ids, *ids]):
        left, right = xml_ids.get(value, []), ids.get(value, [])
        if max(len(left), len(right)) > 1:
            warnings.append({"id": value, "xmlCount": len(left), "xml": left,
                             "yamlCount": len(right), "yaml": right})
    compare(expected, actual, "/1")
    lines = source.split("\n")
    marked = set()
    for locator, mark in annotations(xml_ids).items():
        line, col = locations[locator]
        if lines[line][col:].strip() != mark:
            raise ValueError(f"{locator}: expected {mark!r}, got {lines[line][col:]!r}")
        marked.add(line)
    # Locate comment tokens only outside parsed scalar spans. URI fragments
    # and marker-like text inside quoted model data are ordinary characters.
    suspects = {i for i, line in enumerate(lines) if i not in marked and "# Дубль" in line}
    if suspects:
        offsets = [(i, m.start()) for i in suspects
                   for m in re.finditer(r"# Дубль", lines[i])]
        for token in yaml.scan(source, Loader=CheckedLoader):
            if isinstance(token, yaml.ScalarToken):
                start = (token.start_mark.line, token.start_mark.column)
                end = (token.end_mark.line, token.end_mark.column)
                offsets = [pos for pos in offsets if not start <= pos < end]
        if offsets:
            raise ValueError(f"unexpected duplicate annotation at line {min(offsets)[0] + 1}")

