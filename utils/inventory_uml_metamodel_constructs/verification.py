"""Audit catalog assignments against the source trees before and after grouping."""

from collections import Counter, defaultdict

from utils.resolve_uml_metamodel_references.common import METHODS, Failure, read_yaml
from utils.resolve_uml_metamodel_references.profile import (
    ID,
    IDREF,
    TYPE,
    expand,
    typed_roles,
)

from .catalogs import (
    CATEGORIES,
    ENCODINGS,
    KEYS,
    SECTIONS,
    STATES,
    attribute_variant,
    variant_key,
)
from .inputs import equal


def mismatch(message, **location):
    raise Failure("verification", "OUTPUT_MISMATCH", message, **location)


def walk(documents):
    for doc, data in documents.items():
        pending = [
            (
                read_yaml(data),
                "/1",
                None,
                {"xml": "http://www.w3.org/XML/1998/namespace"},
            )
        ]
        while pending:
            raw, path, parent, ns = pending.pop()
            attrs = raw.get("attributes", {})
            ns = {
                **ns,
                **{
                    k.partition(":")[2]: v
                    for k, v in attrs.items()
                    if k == "xmlns" or k.startswith("xmlns:")
                },
            }
            names = {
                k: k if k == "xmlns" or k.startswith("xmlns:") else expand(k, ns, False)
                for k in attrs
            }
            values = {names[k]: v for k, v in attrs.items()}
            tag = expand(raw["element"], ns)
            typ = expand(values[TYPE], ns) if TYPE in values else tag
            form = (
                "identified"
                if ID in values
                else "reference"
                if IDREF in values or "{}href" in values
                else "other"
            )
            triple = form, tag, typ
            loc = {"document": doc, "path": path}
            if ID in values:
                loc["key"] = doc + "#" + path
            yield triple, parent, loc, raw, names
            for i, child in reversed(list(enumerate(raw.get("children", []), 1))):
                pending.append((child, f"{path}/{i}", triple, ns))


class Expectations:
    def __init__(self, documents, graph):
        nodes = list(walk(documents))
        self.triples = sorted({row[0] for row in nodes})
        ids = {key: i for i, key in enumerate(self.triples, 1)}
        self.rows = {s: defaultdict(list) for s in SECTIONS}
        self.documents = list(documents)
        sites = {}
        for triple, parent, loc, raw, names in nodes:
            cid = ids[triple]
            state = (
                "absent"
                if "text" not in raw
                else "empty"
                if raw["text"] == ""
                else "nonempty"
            )
            self.rows["constructs"][(cid,)].append({**loc, "variant": state})
            for name in sorted(names):
                q = names[name]
                variant = attribute_variant(
                    name, q, raw["attributes"][name], typed_roles(triple[2])
                )
                self.rows["attributes"][cid, q].append(
                    dict(**loc, attribute=name, variant=variant)
                )
                if variant in ("reference", "referenceList"):
                    encoding = {IDREF: "idref", "{}href": "href"}.get(q, "attribute")
                    sites[loc["document"], loc["path"], name] = loc, encoding
            if parent:
                self.rows["containment"][ids[parent], triple[1], cid].append(
                    dict(**loc, parentPath=loc["path"].rsplit("/", 1)[0], variant=None)
                )
        kinds = {r["key"]: r["kind"] for r in graph["elements"]}
        for edge in graph["references"]:
            doc = edge["sourceKey"].rsplit("#", 1)[0]
            loc, encoding = sites[doc, edge["sitePath"], edge["attribute"]]
            group = kinds[edge["sourceKey"]], edge["role"], kinds[edge["targetKey"]]
            self.rows["relationships"][group].append(
                dict(
                    **loc,
                    attribute=edge["attribute"],
                    position=edge["position"],
                    sourceKey=edge["sourceKey"],
                    targetKey=edge["targetKey"],
                    variant={"method": edge["method"], "encoding": encoding},
                )
            )

    def check_rows(self, section, actual):
        expected = self.rows[section]
        if actual.keys() != expected.keys():
            mismatch(f"{section}: different group keys")
        for group, records in actual.items():
            wanted = expected[group]
            if len(records) != len(wanted):
                mismatch(
                    f"{section}: group {group} has {len(records)} occurrences, expected {len(wanted)}"
                )
            for row, other in zip(records, wanted):
                if not equal(row, other):
                    mismatch(
                        f"{section}: wrong occurrence in {group}",
                        document=other["document"],
                        path=other["path"],
                    )

    def before_aggregation(self, ids, rows):
        if sorted(ids, key=ids.get) != self.triples:
            mismatch("incorrect construct numbering")
        for section in SECTIONS:
            grouped = defaultdict(list)
            for key, occ in rows[section]:
                grouped[key].append(occ)
            self.check_rows(section, grouped)

    def verify(self, result):
        counts = {doc: Counter() for doc in self.documents}
        examples = []
        for section, fields, category in zip(
            SECTIONS, KEYS, ("nodes", "attributes", "containments", "references")
        ):
            groups = result[section]
            keys = [tuple(g[f] for f in fields) for g in groups]
            if keys != sorted(self.rows[section]):
                mismatch(f"{section}: unexpected group sequence")
            self.check_rows(
                section, {key: g["occurrences"] for key, g in zip(keys, groups)}
            )
            for key, group in zip(keys, groups):
                first, freq = {}, Counter()
                rows = group["occurrences"]
                for occ in rows:
                    variant = variant_key(occ["variant"])
                    freq[variant] += 1
                    first.setdefault(variant, occ)
                    count = counts[occ["document"]]
                    count[category] += 1
                    if section == "constructs":
                        count["texts"] += int(variant != "absent")
                        count["elements"] += int("key" in occ)
                identity = dict(zip(fields, key))
                required = dict(**identity, count=len(rows))
                if section == "constructs":
                    required.update(
                        zip(("form", "element", "kind"), self.triples[key[0] - 1])
                    )
                    required["textStates"] = {k: freq[k] for k in STATES}
                elif section == "containment":
                    required.update(source="observed", allowed=None)
                elif section == "attributes":
                    required.update(valueType="string", variants=dict(freq))
                else:
                    for field, variants, pos in (
                        ("byMethod", METHODS, 0),
                        ("byEncoding", ENCODINGS, 1),
                    ):
                        required[field] = {
                            v: sum(n for k, n in freq.items() if k[pos] == v)
                            for v in variants
                        }
                if not equal(
                    required, {k: v for k, v in group.items() if k != "occurrences"}
                ):
                    mismatch(f"incorrect frequencies or metadata in {section} {key}")
                examples.extend(
                    dict(section=section, group=identity, **first[v])
                    for v in sorted(first)
                )
        if not equal(examples, result["examples"]):
            mismatch("examples differ from first occurrences")
        totals = {k: sum(c[k] for c in counts.values()) for k in CATEGORIES}
        if totals["containments"] != totals["nodes"] - len(counts):
            mismatch("incorrect number of containment pairs")
        expected = {
            "totals": totals,
            "byDocument": [
                dict(document=d, **{k: c[k] for k in CATEGORIES})
                for d, c in counts.items()
            ],
            "groupCounts": {s: len(self.rows[s]) for s in SECTIONS},
            "exampleCount": len(examples),
            "distinctExampleNodeCount": len(
                {(e["document"], e["path"]) for e in examples}
            ),
        }
        for k, v in expected.items():
            if not equal(result["statistics"][k], v):
                mismatch(f"statistics.{k} differs")
        # Every address and assignment already matched the independent enumeration.
        return {
            k: {
                "expected": v,
                "accounted": v,
                "missing": 0,
                "extra": 0,
                "duplicates": 0,
            }
            for k, v in totals.items()
        }
