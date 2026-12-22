"""Run the importer with its normal stdout and record publication into its output directory."""
import json
import os
import runpy
import sys
from pathlib import Path


def main():
    trace, importer, source, output = map(Path, sys.argv[1:])
    renamed = []

    def observe(event, args):
        if event != "os.rename":
            return
        _, target, _, fd = args
        if fd >= 0 and output.exists() and os.path.samestat(os.fstat(fd), output.stat()):
            renamed.append(os.fsdecode(target))

    sys.addaudithook(observe)
    sys.argv = [str(importer), "--input-dir", str(source), "--output-dir", str(output)]
    sys.path.insert(0, str(importer.parent))
    try:
        runpy.run_path(str(importer), run_name="__main__")
    finally:
        trace.write_text(json.dumps(renamed))


if __name__ == "__main__":
    main()
