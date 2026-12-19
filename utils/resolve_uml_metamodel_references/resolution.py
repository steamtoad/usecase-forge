"""Resolve identified positions using only the verified document indexes."""

from collections import Counter

from .common import METHODS, Failure, is_uml
from .profile import TAG

CONTEXT_ROLES = {
    "bodyCondition",
    "precondition",
    "annotatedElement",
    "constrainedElement",
}


def key(node):
    return node.record["key"]


def path_numbers(node):
    return tuple(map(int, node.path[1:].split("/")))


class Resolver:
    def __init__(self, model, config):
        self.model = model
        self.bindings = {b["uri"]: b for b in config["bindings"]}
        self.exceptions = {}
        self.counts = {
            m["ruleId"]: 0
            for b in config["bindings"]
            for m in b.get("typeMappings", [])
        }
        self.warnings = []
        self.errors = []
        self.used = Counter()
        for (doc, xid), nodes in model.ids.items():
            if len(nodes) > 1:
                self.warnings.append(
                    {
                        "code": "DUPLICATE_ID",
                        "document": doc,
                        "xmiId": xid,
                        "candidateKeys": [
                            key(n) for n in sorted(nodes, key=path_numbers)
                        ],
                    }
                )
        self.duplicates = len(self.warnings)
        for uri, b in self.bindings.items():
            root = model.roots.get(b["document"])
            if not root or root[1] != b["packageUri"]:
                raise Failure(
                    "config",
                    "INVALID_BINDING",
                    f"{uri}: missing document or mismatched packageUri",
                    document=b["document"],
                )
        for e in config["exceptions"]:
            self.register_exception(e)

    def register_exception(self, e):
        doc = e["document"]
        sources = self.model.ids.get((doc, e["sourceId"]), ())
        targets = self.model.ids.get((doc, e["targetId"]), ())
        if len(sources) == 1 and len(targets) == 1:
            source, target = sources[0], targets[0]
            valid = (
                source.kind == TAG
                and source.tag == TAG
                and source.parent
                and not source.parent.parent
                and e["sourceName"] == source.record["name"] == "org.omg.xmi.nsPrefix"
                and source.attrs.get("element")
                == e["raw"]
                == e["targetName"]
                == target.record["name"]
                and target.path == self.model.roots[doc][0]
                and is_uml(target.kind, "Package")
                and not self.model.ids.get((doc, e["raw"]))
            )
            if valid and key(source) not in self.exceptions:
                self.exceptions[key(source)] = e, target
                return
        self.errors.append(
            {
                "code": "INVALID_EXCEPTION",
                "message": "exception does not identify a unique eligible tag and package",
                "ruleId": e["ruleId"],
                "document": doc,
            }
        )

    def choose(self, site):
        doc = site.source.document

        def issue(code, message, candidates=(), **details):
            self.errors.append(
                {
                    "code": code,
                    "message": message,
                    "document": doc,
                    "sitePath": site.node.path,
                    "attribute": site.attribute,
                    "raw": site.raw,
                    "role": site.role,
                    "position": site.position,
                    "candidateKeys": [key(n) for n in candidates],
                    **details,
                }
            )

        token = site.token
        if token is None:
            issue("INVALID_REFERENCE", "invalid token count")
            return
        binding = None
        if site.href:
            bits = token.split("#")
            if len(bits) != 2 or not all(bits):
                issue("INVALID_REFERENCE", "expected URI#ID")
                return
            uri, token = bits
            binding = self.bindings.get(uri)
            if binding is None:
                issue("UNKNOWN_URI", f"unbound URI: {uri}")
                return
            if "onlyIds" in binding and token not in binding["onlyIds"]:
                issue("FRAGMENT_NOT_ALLOWED", f"fragment outside onlyIds: {token}")
                return
        target_doc = binding["document"] if binding else doc
        candidates = sorted(
            self.model.ids.get((target_doc, token), ()), key=path_numbers
        )
        selected = candidates
        evidence = {}
        method = "URI_MAP" if binding else "LOCAL"
        exception = self.exceptions.get(key(site.source))
        if not candidates and not binding and exception and site.role == "element":
            rule, target = exception
            selected = [target]
            method = "EXPLICIT_RULE"
            evidence["ruleId"] = rule["ruleId"]
            self.used[rule["ruleId"]] += 1
            self.warnings.append(
                {
                    "code": method,
                    "ruleId": rule["ruleId"],
                    "sourceKey": key(site.source),
                    "targetKey": key(target),
                }
            )
        elif (
            len(candidates) > 1
            and not binding
            and site.role in CONTEXT_ROLES
            and site.source.operation
        ):
            selected = [c for c in candidates if c.operation == site.source.operation]
            method = "OPERATION_SCOPE"
            evidence["candidateKeys"] = [key(n) for n in candidates]
        if len(selected) != 1:
            issue(
                "AMBIGUOUS_TARGET" if candidates else "MISSING_TARGET",
                f"cannot select one target for {token!r}",
                candidates,
            )
            return
        target = selected[0]
        if site.role in ("precondition", "bodyCondition"):
            valid = (
                is_uml(site.source.kind, "Operation")
                and is_uml(target.kind, "Constraint")
                and target.parent is site.source
                and target.record["containmentRole"] == "ownedRule"
            )
        elif method == "OPERATION_SCOPE":
            required = "Comment" if site.role == "annotatedElement" else "Constraint"
            valid = (
                is_uml(site.source.kind, required)
                and key(target) == site.source.operation
            )
        else:
            valid = True
        if not valid:
            issue(
                "INVALID_ROLE_TARGET",
                "selected target violates role constraint",
                candidates,
                targetKey=key(target),
                targetType=target.kind,
                containmentRole=target.record["containmentRole"],
            )
        if site.declared:
            evidence.update(declaredType=site.declared, targetType=target.kind)
            if site.declared != target.kind:
                mapping = next(
                    (
                        m
                        for m in (binding or {}).get("typeMappings", [])
                        if (m["from"], m["to"]) == (site.declared, target.kind)
                    ),
                    None,
                )
                if mapping:
                    evidence["typeRuleId"] = mapping["ruleId"]
                    self.counts[mapping["ruleId"]] += 1
                else:
                    issue(
                        "TYPE_MISMATCH",
                        "incompatible declared and target type",
                        candidates,
                        targetKey=key(target),
                        **evidence,
                    )
                    valid = False
        if valid:
            return {
                **site.fields(),
                "targetKey": key(target),
                "method": method,
                **evidence,
            }

    def resolve(self):
        edges = []
        for site in self.model.sites:
            record = self.choose(site)
            if record:
                edges.append(record)
        for rule, _ in self.exceptions.values():
            if self.used[rule["ruleId"]] != 1:
                self.errors.append(
                    {
                        "code": "INVALID_EXCEPTION",
                        "message": "exception must apply exactly once",
                        "ruleId": rule["ruleId"],
                    }
                )
        return edges


def build(model, snapshot, config, config_hash, report):
    from .common import VERSION

    report["summary"]["references"] = len(model.sites)
    resolver = Resolver(model, config)
    edges = resolver.resolve()
    report["warnings"] = resolver.warnings
    report["typeRuleCounts"] = resolver.counts
    report["summary"].update(resolved=len(edges), failed=len(model.sites) - len(edges))
    if resolver.errors:
        report["errors"] = resolver.errors
        return None
    methods = dict.fromkeys(METHODS, 0)
    for edge in edges:
        methods[edge["method"]] += 1
    summary = {
        "documents": len(snapshot.documents),
        "elements": len(model.elements),
        "references": len(edges),
        "duplicateGroups": resolver.duplicates,
        "byMethod": methods,
    }
    return {
        "formatVersion": 1,
        "resolverVersion": VERSION,
        "profile": config["profile"],
        "configSha256": config_hash,
        "inputs": snapshot.inputs,
        "documents": snapshot.documents,
        "elements": model.elements,
        "references": edges,
        "summary": summary,
    }
