import argparse
import json
import sys
from dataclasses import asdict
from pathlib import Path

from .checker import check, milliseconds


def duration(text):
    try:
        value = milliseconds(text)
        if value <= 0:
            raise ValueError("video duration must be positive")
        return value
    except ValueError as error:
        raise argparse.ArgumentTypeError(str(error)) from error


def main(argv=None):
    parser = argparse.ArgumentParser(description="Read-only SRT timing gate before publication.")
    parser.add_argument("subtitle", type=Path, help="UTF-8 SRT file (BOM accepted)")
    parser.add_argument("--duration", required=True, type=duration, metavar="HH:MM:SS,mmm",
                        help="exact video duration; cues may end at, but not after, this time")
    parser.add_argument("--json", action="store_true", help="emit a structured report")
    parser.add_argument("--end-margin-ms", type=int, default=0, metavar="MS",
                        help="required gap before video end, in integer milliseconds (default: 0)")
    parser.add_argument("--min-duration-ms", type=int, default=0, metavar="MS",
                        help="minimum cue display time, in integer milliseconds (default: 0)")
    parser.add_argument("--min-gap-ms", type=int, default=0, metavar="MS",
                        help="minimum blank gap between cues, in integer milliseconds (default: 0)")
    parser.add_argument("--max-line-chars", type=int, default=0, metavar="N",
                        help="maximum Unicode code points per subtitle text line (default: unlimited)")
    parser.add_argument("--max-cue-lines", type=int, default=0, metavar="N",
                        help="maximum number of text lines per cue (default: unlimited)")
    parser.add_argument("--max-cps", type=int, default=0, metavar="N",
                        help="maximum number of source text code points per second (default: unlimited)")
    parser.add_argument("--cps-ignore-style-tags", action="store_true",
                        help="ignore exact b, i and u style tags for --max-cps only")
    args = parser.parse_args(argv)
    try:
        report = check(args.subtitle.read_text(encoding="utf-8-sig"), args.duration,
                       end_margin_ms=args.end_margin_ms, min_duration_ms=args.min_duration_ms,
                       min_gap_ms=args.min_gap_ms, max_line_chars=args.max_line_chars,
                       max_cue_lines=args.max_cue_lines, max_cps=args.max_cps,
                       cps_ignore_style_tags=args.cps_ignore_style_tags)
    except (OSError, UnicodeError, ValueError) as error:
        print(f"subtitle-cutcheck: {error}", file=sys.stderr)
        return 2
    if args.json:
        payload = {**asdict(report), "passed": report.passed}
        if args.max_line_chars:
            payload["max_line_chars"] = args.max_line_chars
        if args.max_cue_lines:
            payload["max_cue_lines"] = args.max_cue_lines
        if args.max_cps:
            payload["max_cps"] = args.max_cps
        if args.cps_ignore_style_tags:
            payload["cps_ignore_style_tags"] = True
        print(json.dumps(payload, ensure_ascii=True))
    else:
        for issue in report.issues:
            cue = f"cue {issue.cue}" if issue.cue is not None else "document"
            print(f"line {issue.line} | {cue} | {issue.code}: {issue.message}")
        print(f"{report.cues} cues | {report.timed_cues} valid intervals | "
              f"{len(report.issues)} issues | {'passed' if report.passed else 'failed'}")
    return 0 if report.passed else 1


if __name__ == "__main__":
    sys.exit(main())
