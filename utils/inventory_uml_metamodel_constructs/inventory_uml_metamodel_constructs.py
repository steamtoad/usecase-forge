"""Public command for inventorying one confirmed UML/DD graph and its imports."""

import json
import sys
from contextlib import ExitStack
from pathlib import Path

import yaml

if not __package__:
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    __package__ = "utils.inventory_uml_metamodel_constructs"

from utils.resolve_uml_metamodel_references.common import Failure
from utils.resolve_uml_metamodel_references.publication import Channels
from utils.resolve_uml_metamodel_references.resolve_uml_metamodel_references import (
    Parser,
    transmit,
)

from .catalogs import aggregate, observations
from .inputs import Inputs, confirmation
from .publication import VERSION, Output, installation, mirror
from .verification import Expectations


def send(report, channels):
    stdout_safe, stderr_safe = channels.safe(1), channels.safe(2)
    if report["status"] == "PASS" and not (stdout_safe and stderr_safe):
        report.update(
            status="FAIL",
            stage="report",
            statisticsSha256=None,
            errors=[{"code": "UNSAFE_CHANNEL", "message": "report recipient changed"}],
        )
    fd = 1 if stdout_safe else 2
    if not stdout_safe and not stderr_safe:
        return 1
    try:
        transmit(fd, (json.dumps(report, ensure_ascii=False) + "\n").encode())
    except (OSError, KeyboardInterrupt):
        return 1
    return int(report["status"] != "PASS")


def main(argv=None):
    parser = Parser(add_help=False, allow_abbrev=False, description=__doc__)
    parser.add_argument("--output-dir", metavar="DIR")
    parser.add_argument("-h", "--help", action="store_true")
    channels = Channels()
    report = {
        "status": "FAIL",
        "stage": "paths",
        "outputDir": None,
        "graphSha256": None,
        "statisticsSha256": None,
        "errors": [],
    }
    with ExitStack() as stack:
        try:
            args = parser.parse_args(argv)
            if args.output_dir is not None and not args.output_dir.strip():
                raise Failure(
                    "paths",
                    "INVALID_ARGUMENT",
                    "--output-dir requires a nonempty directory",
                )
            if args.help:
                channels.check()
                transmit(1, parser.format_help().encode())
                return 0
            report["stage"] = "inputs"

            def confirmed_graph(digest):
                report["graphSha256"] = digest

            inputs = Inputs(confirmation(sys.stdin.buffer), stack, confirmed_graph)
            report["stage"] = "paths"
            dest = (
                Path(args.output_dir).absolute()
                if args.output_dir is not None
                else mirror(inputs.folder, installation())
            )
            report["outputDir"] = str(dest.resolve())
            out = Output(dest, inputs, channels, stack)
            report["outputDir"] = str(out.folder)
            report["stage"] = "inventory"
            ids, rows = observations(inputs.snap.yaml, inputs.graph, inputs.config)
            audit = Expectations(inputs.snap.yaml, inputs.graph)
            audit.before_aggregation(ids, rows)
            result = aggregate(ids, rows, inputs.snap.yaml)
            result["statistics"]["coverage"] = audit.verify(result)
            header = {
                "formatVersion": 1,
                "inventoryVersion": VERSION,
                "profile": "uml-dd-v1",
                "graphSha256": inputs.digest,
            }
            report["stage"] = "publication"
            digest = out.publish(result, audit, header)
            out.check_channels()
            report.update(
                status="PASS",
                stage="complete",
                totals=result["statistics"]["totals"],
                statisticsSha256=digest,
            )
        except Failure as exc:
            report["stage"] = (
                "inputs" if exc.stage in ("index", "config") else exc.stage
            )
            report["errors"].append(exc.detail)
        except (
            ValueError,
            KeyError,
            IndexError,
            AttributeError,
            OSError,
            TypeError,
            RuntimeError,
            KeyboardInterrupt,
            yaml.YAMLError,
        ) as exc:
            report["errors"].append(
                {
                    "code": report["stage"].upper() + "_ERROR",
                    "message": str(exc) or type(exc).__name__,
                }
            )
        return send(report, channels)


if __name__ == "__main__":
    sys.exit(main())
