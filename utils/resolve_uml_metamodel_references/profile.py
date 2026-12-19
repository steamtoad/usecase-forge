"""The uml-dd-v1 structural profile. Paths count all children from one."""

from collections import defaultdict
from dataclasses import dataclass

import yaml

from .common import MOF, UML, XMI, XML_SPACE, Failure, is_uml, read_yaml

CHILD_ROLES = frozenset(
    [
        "annotatedElement",
        "constrainedElement",
        "general",
        "importedPackage",
        "memberEnd",
        "precondition",
        "redefinedOperation",
        "redefinedProperty",
        "subsettedProperty",
        "type",
    ]
)
LIST_ROLES = {
    "Comment": ("annotatedElement",),
    "Constraint": ("constrainedElement",),
    "Association": ("memberEnd",),
    "Extension": ("memberEnd",),
    "Profile": ("metamodelReference",),
    "Property": ("redefinedProperty",),
}
SINGLE_ROLES = {
    "Operation": ("bodyCondition",),
    "Generalization": ("general",),
    "PackageImport": ("importedPackage",),
    "InstanceValue": ("instance", "type"),
    "Property": ("association", "type"),
    "ExtensionEnd": ("association", "type"),
    "Parameter": ("type",),
}
TAG = f"{{{MOF}}}Tag"
ID = f"{{{XMI}}}id"
TYPE = f"{{{XMI}}}type"
IDREF = f"{{{XMI}}}idref"


def expand(name, ns, default=True):
    parts = name.split(":")
    if len(parts) == 1 and parts[0] and not any(c.isspace() for c in name):
        return "{" + (ns.get("", "") if default else "") + "}" + name
    if (
        len(parts) != 2
        or not all(parts)
        or parts[0] not in ns
        or any(c.isspace() for c in name)
    ):
        raise ValueError(f"invalid or unbound QName: {name!r}")
    return "{" + ns[parts[0]] + "}" + parts[1]


def typed_roles(kind):
    uri, local = kind[1:].split("}", 1)
    if uri in UML:
        return {
            **dict.fromkeys(LIST_ROLES.get(local, ()), True),
            **dict.fromkeys(SINGLE_ROLES.get(local, ()), False),
        }
    return {"element": False} if kind == TAG else {}


@dataclass
class Node:
    document: str
    path: str
    tag: str
    kind: str
    attrs: dict
    expanded: dict
    record: dict | None
    parent: "Node | None"
    operation: str | None


@dataclass
class Site:
    source: Node
    node: Node
    role: str
    attribute: str
    raw: str
    position: int
    token: str | None
    href: bool
    declared: str | None

    def fields(self):
        return {
            "sourceKey": self.source.record["key"],
            "role": self.role,
            "sitePath": self.node.path,
            "attribute": self.attribute,
            "raw": self.raw,
            "position": self.position,
            "token": self.token,
        }


class Model:
    def __init__(self, documents):
        self.nodes = {}
        self.ids = defaultdict(list)
        self.roots = {}
        self.sites = []
        self.elements = []
        for doc, data in documents.items():
            try:
                root = read_yaml(data)
                self.walk(
                    doc,
                    root,
                    "/1",
                    None,
                    None,
                    (),
                    {"xml": "http://www.w3.org/XML/1998/namespace"},
                )
                if doc not in self.roots:
                    raise Failure(
                        "index",
                        "UNSUPPORTED_DOCUMENT",
                        "missing package/profile",
                        document=doc,
                        sitePath="/1",
                    )
            except (ValueError, TypeError, yaml.YAMLError, RecursionError) as exc:
                raise Failure("index", "INVALID_DOCUMENT", exc, document=doc) from exc

    def walk(self, doc, raw, path, parent, owner, names, ns):
        def invalid(msg, code="INVALID_DOCUMENT", location=path):
            raise Failure("index", code, msg, document=doc, sitePath=location)

        if (
            not isinstance(raw, dict)
            or set(raw) - {"element", "attributes", "text", "children"}
            or not isinstance(raw.get("element"), str)
        ):
            invalid("expected an element mapping")
        attrs, children = raw.get("attributes", {}), raw.get("children", [])
        if (
            not isinstance(attrs, dict)
            or not all(isinstance(v, str) for v in attrs.values())
            or not isinstance(children, list)
            or not isinstance(raw.get("text", ""), str)
        ):
            invalid("invalid attributes, children or text")
        ns = dict(ns)
        for k, v in attrs.items():
            if k == "xmlns" or k.startswith("xmlns:"):
                ns[k.partition(":")[2]] = v
        expanded = {}
        for k, v in attrs.items():
            if k == "xmlns" or k.startswith("xmlns:"):
                continue
            q = expand(k, ns, False)
            if q in expanded:
                invalid(f"duplicate expanded attribute {q}")
            expanded[q] = (k, v)
        tag = expand(raw["element"], ns)
        declared = expand(expanded[TYPE][1], ns) if TYPE in expanded else None
        kind = declared or tag
        xid = expanded.get(ID, (None, None))[1]
        top = parent is not None and parent.parent is None
        package = any(is_uml(tag, t) for t in ("Package", "Profile"))
        if parent is None and tag != f"{{{XMI}}}XMI":
            invalid("expected xmi:XMI root", "UNSUPPORTED_DOCUMENT")
        if top:
            if package:
                if doc in self.roots:
                    invalid(
                        "multiple package/profile declarations",
                        "UNSUPPORTED_DOCUMENT",
                        "/1",
                    )
                if (
                    not xid
                    or XML_SPACE.fullmatch(xid) is None
                    or not attrs.get("URI", "").strip()
                    or kind != tag
                ):
                    invalid(
                        "package/profile requires id, URI and consistent type",
                        "UNSUPPORTED_DOCUMENT",
                    )
                self.roots[doc] = path, attrs["URI"]
            elif tag not in ("{}documentation", TAG):
                invalid(f"unsupported top-level element {tag}", "UNSUPPORTED_DOCUMENT")
        name = attrs.get("name") or None
        if name:
            names = (*names, name)
        record = None
        operation = parent.operation if parent else None
        if xid is not None:
            if not XML_SPACE.fullmatch(xid):
                invalid(f"invalid xmi:id {xid!r}")
            key = f"{doc}#{path}"
            record = {
                "key": key,
                "xmiId": xid,
                "kind": kind,
                "name": name,
                "ownerKey": owner,
                "containmentRole": raw["element"] if parent and not top else None,
                "qualifiedName": "::".join(names) if name else None,
            }
            owner = key
        if is_uml(kind, "Operation"):
            operation = record["key"] if record else None
        node = Node(doc, path, tag, kind, attrs, expanded, record, parent, operation)
        if record:
            self.elements.append(record)
            self.nodes[key] = node
            self.ids[doc, xid].append(node)
        self.collect(node, declared)
        for number, child in enumerate(children, 1):
            self.walk(doc, child, f"{path}/{number}", node, owner, names, ns)

    def collect(self, node, declared):
        fields = []
        explicit = [node.expanded[k] for k in (IDREF, "{}href") if k in node.expanded]
        if explicit:
            role = node.tag.split("}", 1)[1]
            if (
                len(explicit) != 1
                or node.record
                or not node.parent
                or not node.parent.record
                or role not in CHILD_ROLES
            ):
                raise Failure(
                    "index",
                    "INVALID_PROFILE",
                    "invalid explicit reference or source",
                    document=node.document,
                    sitePath=node.path,
                )
            attr, raw = explicit[0]
            fields.append(
                (attr, raw, False, role, node.parent, declared, attr == "href")
            )
        for attr, multiple in typed_roles(node.kind).items():
            if attr in node.attrs:
                if not node.record:
                    raise Failure(
                        "index",
                        "INVALID_PROFILE",
                        f"{attr} requires an identified source",
                        document=node.document,
                        sitePath=node.path,
                    )
                fields.append(
                    (attr, node.attrs[attr], multiple, attr, node, None, False)
                )
        for attr, raw, multiple, role, source, typ, href in sorted(
            fields, key=lambda f: f[0]
        ):
            tokens = XML_SPACE.findall(raw)
            if not tokens or (not multiple and len(tokens) != 1):
                tokens = [None]
            for i, token in enumerate(tokens, 1):
                self.sites.append(
                    Site(source, node, role, attr, raw, i, token, href, typ)
                )
