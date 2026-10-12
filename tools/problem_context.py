"""Read local pinned files and emit reference-only context to stdout."""
import argparse
import json
import sys
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from problem_context import MAX_BYTES, ContextError, _json, adapt_context


def read_bounded(path: str, limit: int) -> bytes:
    with Path(path).open("rb") as stream:
        raw = stream.read(limit + 1)
    if len(raw) > limit:
        raise ContextError("file_size_limit")
    return raw


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--crosswalk", required=True)
    parser.add_argument("--pin", required=True, help="Trusted expected pin JSON, not inferred from the file")
    for kind in ("millennium", "wicked"):
        for field in ("id", "namespace", "revision"):
            parser.add_argument(f"--{kind}-{field}", required=True)
    parser.add_argument("--claim", default="context")
    parser.add_argument("--events")
    parser.add_argument("--event-pin")
    parser.add_argument("--event-line", type=int)
    args = parser.parse_args(argv)
    try:
        pin = _json(read_bounded(args.pin, 4096))
        options = {}
        if any(x is not None for x in (args.events, args.event_pin, args.event_line)):
            if any(x is None for x in (args.events, args.event_pin, args.event_line)):
                raise ContextError("incomplete_event_input")
            event_pin = _json(read_bounded(args.event_pin, 4096))
            options = {"event_blob": read_bounded(args.events, MAX_BYTES), "event_pin": event_pin,
                       "expected_event_pin": event_pin, "event_line": args.event_line}
        context = adapt_context(read_bounded(args.crosswalk, MAX_BYTES), pin=pin, expected_pin=pin,
            millennium={key: getattr(args, "millennium_" + key) for key in ("id", "namespace", "revision")},
            wicked={key: getattr(args, "wicked_" + key) for key in ("id", "namespace", "revision")},
            claim=args.claim, **options)
    except (OSError, ValueError, RecursionError):
        print(json.dumps({"format": "acve-problem-context-error/0.1.0", "error": "invalid_or_unavailable_input"}))
        return 2
    print(json.dumps(context, sort_keys=True, ensure_ascii=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
