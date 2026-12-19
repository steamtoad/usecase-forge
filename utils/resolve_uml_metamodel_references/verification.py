"""Verify the staged graph against a fresh traversal of the verified YAML bytes."""

import json
from itertools import zip_longest

import yaml

from .common import XML_SPACE, Failure, read_yaml
from .profile import ID, IDREF, TYPE, Model, Site, expand, typed_roles
from .resolution import Resolver


def mismatch(message, **where):
    raise Failure("verification", "OUTPUT_MISMATCH", message, **where)


def identical(actual, expected):
    return json.dumps(actual, sort_keys=True, ensure_ascii=False) == json.dumps(
        expected, sort_keys=True, ensure_ascii=False
    )


def verify(data, graph, snapshot, config):
    try:
        actual = read_yaml(data)
    except (ValueError, TypeError, RuntimeError, yaml.YAMLError) as exc:
        mismatch(str(exc))
    if not isinstance(actual, dict) or actual.keys() != graph.keys():
        mismatch("incorrect graph fields")
    for field in graph.keys() - {"elements", "references"}:
        if not identical(actual[field], graph[field]):
            mismatch(f"incorrect {field}")
    if not isinstance(actual["elements"], list) or not isinstance(
        actual["references"], list
    ):
        mismatch("invalid graph collections")
    records, edges = iter(actual["elements"]), iter(actual["references"])
    model = Model(snapshot.yaml)
    resolver = Resolver(model, config)
    for doc, content in snapshot.yaml.items():
        pending = [
            (
                read_yaml(content),
                "/1",
                {"xml": "http://www.w3.org/XML/1998/namespace"},
                None,
                None,
                (),
            )
        ]
        while pending:
            raw, path, ns, owner, parent_key, names = pending.pop()
            attrs = raw.get("attributes", {})
            ns = {
                **ns,
                **{
                    k.partition(":")[2]: v
                    for k, v in attrs.items()
                    if k == "xmlns" or k.startswith("xmlns:")
                },
            }
            attributes = {
                expand(k, ns, False): (k, v)
                for k, v in attrs.items()
                if k != "xmlns" and not k.startswith("xmlns:")
            }
            declared = expand(attributes[TYPE][1], ns) if TYPE in attributes else None
            tag = expand(raw["element"], ns)
            kind = declared or tag
            name = attrs.get("name") or None
            if name:
                names = names + (name,)
            node_key = None
            if ID in attributes:
                node_key = doc + "#" + path
                expected = dict(
                    key=node_key,
                    xmiId=attributes[ID][1],
                    kind=kind,
                    name=name,
                    ownerKey=owner,
                    containmentRole=raw["element"] if path.count("/") > 2 else None,
                    qualifiedName="::".join(names) if name else None,
                )
                if not identical(next(records, None), expected):
                    mismatch(
                        "incorrect or missing declaration", document=doc, key=node_key
                    )
                owner = node_key
            roles = typed_roles(kind)
            for attr, val in sorted(attrs.items()):
                if attr == "xmlns" or attr.startswith("xmlns:"):
                    continue
                q = expand(attr, ns, False)
                if q in (IDREF, "{}href"):
                    source = model.nodes[parent_key]
                    role, typ = tag.split("}", 1)[1], declared
                elif attr in roles:
                    source = model.nodes[node_key]
                    role, typ = attr, None
                else:
                    continue
                for pos, token in enumerate(XML_SPACE.findall(val), 1):
                    site = Site(
                        source, source, role, attr, val, pos, token, q == "{}href", typ
                    )
                    # The child's physical location is distinct from its source.
                    expected = resolver.choose(site)
                    if expected:
                        expected["sitePath"] = path
                    if not expected or not identical(next(edges, None), expected):
                        mismatch(
                            "incorrect or missing reference",
                            document=doc,
                            sitePath=path,
                            attribute=attr,
                            position=pos,
                        )
            for i, child in reversed(list(enumerate(raw.get("children", []), 1))):
                pending.append((child, f"{path}/{i}", ns, owner, node_key, names))
    sentinel = object()
    if next(records, sentinel) is not sentinel or next(edges, sentinel) is not sentinel:
        mismatch("unexpected trailing declaration or reference")
    # Also compare with the prepared model: a corrupt writer cannot reorder,
    # add or omit data even when the changed keys and totals are consistent.
    for field in ("elements", "references"):
        for i, (current, expected) in enumerate(
            zip_longest(actual[field], graph[field])
        ):
            if not identical(current, expected):
                mismatch(
                    f"{field}[{i}] differs", key=(expected or current or {}).get("key")
                )
