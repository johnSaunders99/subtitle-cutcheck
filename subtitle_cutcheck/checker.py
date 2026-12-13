"""Pure SRT timing checks. Intervals are half-open: touching cues are valid."""
import re
from dataclasses import dataclass, field, replace
from fractions import Fraction
from heapq import nsmallest

TIMECODE = re.compile(r"([0-9]{2,}):([0-5][0-9]):([0-5][0-9]),([0-9]{3})")
TIMING = re.compile(r"\s*(\S+)\s+-->\s+(\S+)\s*")
CPS_STYLE_TAG = re.compile(r"</?[biu]>", re.ASCII | re.IGNORECASE)


def milliseconds(text):
    match = TIMECODE.fullmatch(text)
    if match is None:
        raise ValueError("expected HH:MM:SS,mmm (minutes/seconds 00..59)")
    hours, minutes, seconds, millis = map(int, match.groups())
    return ((hours * 60 + minutes) * 60 + seconds) * 1000 + millis


@dataclass(frozen=True)
class ExtensionLimit:
    kind: str
    cue: int | None = None
    line: int | None = None


@dataclass(frozen=True)
class Issue:
    code: str
    line: int
    cue: int | None
    message: str
    related_cue: int | None = None
    required_duration_ms: int | None = None
    available_duration_ms: int | None = None
    extension_fits: bool | None = None
    max_characters_in_available_time: int | None = None
    extension_limits: tuple[ExtensionLimit, ...] = ()
    characters_to_remove: int | None = None
    characters_to_remove_at_current_duration: int | None = None
    characters: int | None = None


@dataclass(frozen=True)
class Cue:
    number: int
    line: int
    start: int
    end: int


def _extension_window(cue, previous, following, duration_ms, end_margin_ms, min_gap_ms):
    if previous is not None and cue.start - previous.end < min_gap_ms:
        kind = "previous_overlap" if cue.start < previous.end else "previous_gap"
        return 0, (ExtensionLimit(kind, previous.number, previous.line),)

    video_limit = duration_ms - end_margin_ms
    candidates = [(video_limit, ExtensionLimit("end_margin" if end_margin_ms else "video_end"))]
    if following is not None:
        candidates.append((following.start - min_gap_ms, ExtensionLimit("next_cue", following.number, following.line)))
    earliest = min(end for end, _ in candidates)
    return max(0, earliest - cue.start), tuple(reason for end, reason in candidates if end == earliest)


@dataclass
class ReadingSpeed:
    cue: int
    line: int
    characters: int
    duration_ms: int

    @property
    def rate(self):
        return Fraction(self.characters * 1000, self.duration_ms)


@dataclass
class Report:
    cues: int
    timed_cues: int
    duration_ms: int
    issues: list[Issue]
    end_margin_ms: int = 0
    min_duration_ms: int = 0
    min_gap_ms: int = 0
    top_cps: list[ReadingSpeed] = field(default_factory=list)

    @property
    def passed(self):
        return not self.issues


def check(text, duration_ms, end_margin_ms=0, min_duration_ms=0, min_gap_ms=0, *,
          max_line_chars=0, max_cue_lines=0, max_cps=0, cps_ignore_style_tags=False, top_cps=0):
    if type(duration_ms) is not int or duration_ms <= 0:
        raise ValueError("duration_ms must be a positive integer")
    if type(end_margin_ms) is not int or not 0 <= end_margin_ms <= duration_ms:
        raise ValueError("end_margin_ms must be an integer between zero and video duration")
    if type(min_duration_ms) is not int or min_duration_ms < 0:
        raise ValueError("min_duration_ms must be a nonnegative integer")
    if type(min_gap_ms) is not int or min_gap_ms < 0:
        raise ValueError("min_gap_ms must be a nonnegative integer")
    if type(max_line_chars) is not int or max_line_chars < 0:
        raise ValueError("max_line_chars must be a nonnegative integer")
    if type(max_cue_lines) is not int or max_cue_lines < 0:
        raise ValueError("max_cue_lines must be a nonnegative integer")
    if type(max_cps) is not int or max_cps < 0:
        raise ValueError("max_cps must be a nonnegative integer")
    if type(top_cps) is not int or top_cps < 0:
        raise ValueError("top_cps must be a nonnegative integer")
    if cps_ignore_style_tags and not (max_cps or top_cps):
        raise ValueError("cps_ignore_style_tags requires a positive max_cps or top_cps")
    blocks = []
    pending = []
    for line, content in enumerate(text.removeprefix("\ufeff").splitlines(), 1):
        if content.strip():
            pending.append((line, content))
        elif pending:
            blocks.append(pending)
            pending = []
    if pending:
        blocks.append(pending)

    issues = []
    cues = []
    reading_speeds = []
    speed_issues = {}
    seen = set()
    previous_start = None
    if not blocks:
        issues.append(Issue("empty_document", 1, None, "no subtitle cues found"))
    for block in blocks:
        first_line, index = block[0]
        if not re.fullmatch(r"[0-9]+", index.strip()) or int(index) <= 0:
            issues.append(Issue("invalid_index", first_line, None, "cue index must be a positive integer"))
            continue
        number = int(index)
        if number in seen:
            issues.append(Issue("duplicate_index", first_line, number, "cue index is repeated"))
        seen.add(number)
        if len(block) < 2 or (timing := TIMING.fullmatch(block[1][1])) is None:
            issues.append(Issue("invalid_timing", block[1][0] if len(block) > 1 else first_line,
                                number, "expected START --> END on the second line"))
            continue
        line = block[1][0]
        try:
            start, end = map(milliseconds, timing.groups())
        except ValueError as error:
            issues.append(Issue("invalid_timecode", line, number, str(error)))
            continue
        text_lines = block[2:]
        if not text_lines:
            issues.append(Issue("empty_text", line, number, "cue has no subtitle text"))
        if max_cue_lines and len(text_lines) > max_cue_lines:
            issues.append(Issue("too_many_cue_lines", text_lines[max_cue_lines][0], number,
                                f"cue has {len(text_lines)} text lines; maximum is {max_cue_lines}"))
        if max_line_chars:
            for text_line, content in text_lines:
                length = len(content)
                if length > max_line_chars:
                    issues.append(Issue("line_too_long", text_line, number,
                                        f"line has {length} characters; maximum is {max_line_chars}"))
        for offset in range(3, len(block)):
            if (re.fullmatch(r"[0-9]+", block[offset - 1][1].strip()) and
                    TIMING.fullmatch(block[offset][1])):
                issues.append(Issue("missing_separator", block[offset - 1][0], number,
                                    "possible cue inside subtitle text; separate cues with a blank line"))
        if start >= end:
            issues.append(Issue("invalid_range", line, number, "start must be earlier than end"))
            continue
        elapsed = end - start
        if (max_cps or top_cps) and text_lines:
            characters = sum(len(CPS_STYLE_TAG.sub("", content) if cps_ignore_style_tags else content)
                             for _, content in text_lines)
            if top_cps:
                reading_speeds.append(ReadingSpeed(number, line, characters, elapsed))
            scaled_characters = characters * 1000
            if max_cps and scaled_characters > max_cps * elapsed:
                # Round up so the proposed duration actually meets the limit.
                minimum_ms = (scaled_characters + max_cps - 1) // max_cps
                speed_issues[line] = len(issues)
                issues.append(Issue("reading_speed_exceeded", line, number,
                                    f"{characters} characters in {elapsed} ms exceeds {max_cps} characters/s",
                                    required_duration_ms=minimum_ms, characters=characters))
        cue = Cue(number, line, start, end)
        cues.append(cue)
        if elapsed < min_duration_ms:
            issues.append(Issue("too_short", line, number,
                                f"displayed for {elapsed} ms; required {min_duration_ms} ms"))
        if previous_start is not None and start < previous_start:
            issues.append(Issue("out_of_order", line, number, "start precedes the previous cue's start"))
        previous_start = start
        if end > duration_ms:
            issues.append(Issue("past_end", line, number,
                                f"ends at {end} ms, beyond video duration {duration_ms} ms"))
        elif duration_ms - end < end_margin_ms:
            issues.append(Issue("insufficient_end_margin", line, number,
                                f"only {duration_ms - end} ms before video end; required {end_margin_ms} ms"))

    # Track the furthest end, not merely the previous cue: this detects a short
    # cue nested inside an earlier long cue, including when input is unordered.
    furthest = None
    chronological = sorted(cues, key=lambda x: (x.start, x.line))
    for position, cue in enumerate(chronological):
        if cue.line in speed_issues:
            index = speed_issues[cue.line]
            issue = issues[index]
            characters = issue.characters
            following = chronological[position + 1] if position + 1 < len(chronological) else None
            available, limits = _extension_window(cue, furthest, following, duration_ms, end_margin_ms, min_gap_ms)
            fits = issue.required_duration_ms <= available
            elapsed = cue.end - cue.start
            # Shortening text cannot repair an invalid timing window.
            reduction_now = (characters - (max_cps * elapsed) // 1000
                             if min_duration_ms <= elapsed <= available else None)
            max_characters = (max_cps * available) // 1000 if available > 0 and not fits else None
            issues[index] = replace(issue, available_duration_ms=available, extension_fits=fits,
                                    max_characters_in_available_time=max_characters, extension_limits=limits,
                                    characters_to_remove=(characters - max_characters
                                                          if max_characters is not None else None),
                                    characters_to_remove_at_current_duration=reduction_now)
        if furthest is not None and cue.start < furthest.end:
            issues.append(Issue("overlap", cue.line, cue.number,
                                f"overlaps cue {furthest.number} (line {furthest.line})",
                                related_cue=furthest.number))
        elif furthest is not None and cue.start - furthest.end < min_gap_ms:
            issues.append(Issue("gap_too_short", cue.line, cue.number,
                                f"only {cue.start - furthest.end} ms after cue {furthest.number}; required {min_gap_ms} ms",
                                related_cue=furthest.number))
        if furthest is None or cue.end > furthest.end:
            furthest = cue
    issues.sort(key=lambda x: (x.line, x.code))
    ranked = nsmallest(top_cps, reading_speeds, key=lambda x: (-x.rate, x.line))
    return Report(len(blocks), len(cues), duration_ms, issues, end_margin_ms, min_duration_ms, min_gap_ms, ranked)
