"""Local CLI; no network requests or production connections."""
import argparse
import hashlib
import json
from pathlib import Path

from .intake import extract_document
from .quote_parse import parse_quote
from .costing import calculate_cost

def encode(value):
    if isinstance(value, bytes):
        return {"size_bytes": len(value), "sha256": hashlib.sha256(value).hexdigest()}
    raise TypeError(type(value).__name__)

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    cmds = parser.add_subparsers(dest="command", required=True)
    for cmd in ("intake", "quote", "cost"):
        sub = cmds.add_parser(cmd)
        sub.add_argument("file", type=Path)
        if cmd == "quote":
            sub.add_argument("part")
    args = parser.parse_args()
    if args.file.stat().st_size > 20 * 1024 * 1024:
        parser.error("Input exceeds 20 MiB")
    raw = args.file.read_bytes()
    try:
        if args.command == "intake":
            result = extract_document(raw, args.file.name)
        elif args.command == "quote":
            result = parse_quote(raw, args.file.name, args.part)
        else:
            result = calculate_cost(json.loads(raw))
        print(json.dumps(result, indent=2, default=encode))
    except (ValueError, TypeError, OSError) as exc:
        parser.error(str(exc))

if __name__ == "__main__":
    main()
