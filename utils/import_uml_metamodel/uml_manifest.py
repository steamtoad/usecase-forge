"""Version 1 manifest and common validation of the named byte streams."""
import hashlib
import json
from pathlib import Path

from jsonschema import Draft202012Validator

SCHEMA = Path(__file__).with_name("import-manifest.schema.json")
VERSION = "1.0.0"


def sha(data):
    return hashlib.sha256(data).hexdigest()


def unique_object(pairs):
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise ValueError(f"duplicate JSON key {key!r}")
        obj[key] = value
    return obj


def xml_names(source):
    names = sorted(p.name for p in source.iterdir() if p.name.endswith(".xml") and p.is_file())
    if not names:
        raise ValueError(f"{source}: no XML files")
    return names


def check_names(expected, found, where):
    if expected != found:
        raise ValueError(f"{where}: expected {expected!r}, got {found!r}")


def validate(data, source, yaml_dir, read_yaml, expected=None):
    """read_yaml can retain the exact validated bytes for a consuming stage."""
    obj = json.loads(data, object_pairs_hook=unique_object)
    validator = Draft202012Validator(json.loads(SCHEMA.read_bytes()))
    error = next(validator.iter_errors(obj), None)
    if error:
        raise ValueError(f"{error.json_path}: {error.message}")
    if type(obj["formatVersion"]) is not int:
        raise ValueError("formatVersion must be an integer")
    rows = obj["files"]
    names = xml_names(source)
    check_names(names, [r["xml"] for r in rows], source)
    check_names([n[:-4] + ".yaml" for n in names], [r["yaml"] for r in rows], yaml_dir)
    if expected is not None and obj != expected:
        raise ValueError("manifest differs from verified import table")
    for row in rows:
        path = source / row["xml"]
        if sha(path.read_bytes()) != row["xmlSha256"]:
            raise ValueError(f"{path}: xmlSha256 mismatch")
        if sha(read_yaml(row["yaml"])) != row["yamlSha256"]:
            raise ValueError(f"{yaml_dir / row['yaml']}: yamlSha256 mismatch")
    return obj

