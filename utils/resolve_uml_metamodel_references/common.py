"""Shared input formats and diagnostic values."""

import re

import yaml

VERSION = "1.0.0"
XMI = "http://www.omg.org/spec/XMI/20131001"
UML = frozenset(
    ("http://www.omg.org/spec/UML/20131001", "http://www.omg.org/spec/UML/20161101")
)
MOF = "http://www.omg.org/spec/MOF/20131001"
XML_SPACE = re.compile(r"[^ \t\r\n]+")
METHODS = ("LOCAL", "OPERATION_SCOPE", "URI_MAP", "EXPLICIT_RULE")
Dumper = getattr(yaml, "CSafeDumper", yaml.SafeDumper)


class Loader(getattr(yaml, "CSafeLoader", yaml.SafeLoader)):
    def construct_mapping(self, node, deep=False):
        result = {}
        for k, v in node.value:
            key = self.construct_object(k, deep=True)
            if not isinstance(key, str) or key in result:
                raise ValueError(f"duplicate or non-string key: {key!r}")
            result[key] = self.construct_object(v, deep=deep)
        return result


def read_yaml(data):
    return yaml.load(data, Loader=Loader)


class Failure(Exception):
    def __init__(self, stage, code, message, **location):
        super().__init__(str(message))
        self.stage = stage
        self.detail = {"code": code, "message": str(message), **location}


def is_uml(kind, local):
    return any(kind == f"{{{uri}}}{local}" for uri in UML)
