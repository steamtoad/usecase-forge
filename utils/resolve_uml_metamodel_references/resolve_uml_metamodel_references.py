"""Installed and checkout entry point for the uml-dd-v1 resolver."""

import argparse
import json
import os
import sys
import sysconfig
from contextlib import ExitStack
from pathlib import Path

import yaml

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    __package__ = "utils.resolve_uml_metamodel_references"

from utils.import_uml_metamodel.uml_manifest import sha
from utils.import_uml_metamodel.uml_paths import identity

from .common import Dumper, Failure
from .profile import Model
from .publication import Channels, Output
from .resolution import build
from .rules import destination, parse
from .snapshot import Snapshot
from .verification import verify


def standard_config():
    here = Path(__file__).resolve()
    if here.is_relative_to(Path(sysconfig.get_path("purelib")).resolve()):
        return (
            Path(sysconfig.get_path("data"))
            / "utils"
            / "resolve_uml_metamodel_references"
            / "uml-2.5.1.yaml"
        )
    return here.with_name("uml-2.5.1.yaml")


class Parser(argparse.ArgumentParser):
    def error(self, message):
        raise Failure("paths", "INVALID_ARGUMENT", message)


def result():
    return {
        "status": "FAIL",
        "stage": "paths",
        "output": None,
        "outputSha256": None,
        "summary": dict.fromkeys(("references", "resolved", "failed")),
        "typeRuleCounts": None,
        "warnings": [],
        "errors": [],
    }


def transmit(fd, data):
    data = memoryview(data)
    while data:
        count = os.write(fd, data)
        if count <= 0:
            raise OSError("incomplete report")
        data = data[count:]


def send(report, channels):
    fd = 1
    if not channels.safe(fd):
        if report["status"] == "PASS" or not report["errors"]:
            raise Failure(
                "report", "UNSAFE_CHANNEL", "stdout destination no longer safe"
            )
        if not channels.safe(2):
            return 1
        fd = 2
    try:
        transmit(fd, (json.dumps(report, ensure_ascii=False) + "\n").encode())
    except (OSError, KeyboardInterrupt):
        return 1
    return int(report["status"] != "PASS")


def main(argv=None):
    parser = Parser(
        add_help=False,
        allow_abbrev=False,
        description="Resolve verified UML / DD references",
    )
    parser.add_argument("-h", "--help", action="store_true")
    parser.add_argument("--config", metavar="FILE")
    parser.add_argument("--output-dir", metavar="DIR")
    report = result()
    channels = Channels()
    stage = "paths"
    location = {}
    counts = report["summary"]
    try:
        args = parser.parse_args(argv)
        if args.help:
            channels.check()
            transmit(1, parser.format_help().encode())
            return 0
        stage = "config"
        requested = (
            Path(args.config).absolute()
            if args.config is not None
            else standard_config()
        )
        location = {"path": str(requested)}
        config_path = requested.resolve(strict=True)
        base_identity = identity(config_path.parent.stat())
        data = config_path.read_bytes()
        config = parse(data)
        stage = "paths"
        output_dir = destination(config, config_path.parent, args.output_dir)
        location = {"path": str(output_dir)}
        with ExitStack() as stack:
            snap = Snapshot(config, config_path.parent, stack)
            out = Output(output_dir, config_path, snap, channels, stack)
            report["output"] = str(out.path)
            stage, location = "inputs", {}
            snap.read()
            stage = "index"
            model = Model(snap.yaml)
            stage = "resolution"
            graph = build(model, snap, config, sha(data), report)
            if graph is not None:

                def check_inputs():
                    try:
                        now = requested.resolve(strict=True)
                        if (
                            identity(now.parent.stat()) != base_identity
                            or now.parent != config_path.parent
                            or now.read_bytes() != data
                        ):
                            raise ValueError(
                                "configuration or its physical base changed"
                            )
                    except (ValueError, OSError) as exc:
                        raise Failure(
                            "verification", "INPUT_CHANGED", exc, path=str(requested)
                        ) from exc
                    snap.verify()

                stage = "publication"
                encoded = yaml.dump(
                    graph,
                    Dumper=Dumper,
                    sort_keys=False,
                    allow_unicode=True,
                    encoding="utf-8",
                    width=120,
                )
                actual = out.publish(
                    encoded, lambda b: verify(b, graph, snap, config), check_inputs
                )
                channels.check()
                report.update(
                    status="PASS",
                    stage="complete",
                    outputSha256=sha(actual),
                    summary=graph["summary"],
                )
            else:
                report["stage"] = stage
            return send(report, channels)
    except Failure as exc:
        report["stage"] = exc.stage
        if exc.stage == "config":
            exc.detail.setdefault("path", str(requested))
        report["errors"].append(exc.detail)
    except (
        ValueError,
        TypeError,
        OSError,
        RuntimeError,
        KeyboardInterrupt,
        yaml.YAMLError,
    ) as exc:
        report["stage"] = stage
        report["errors"].append(
            {
                "code": stage.upper() + "_ERROR",
                "message": str(exc) or type(exc).__name__,
                **location,
            }
        )
    report.update(status="FAIL", outputSha256=None, summary=counts)
    return send(report, channels)


if __name__ == "__main__":
    sys.exit(main())
