"""The text exports as written before their bar and chord lookups were indexed.

Kept verbatim (only the module's helpers are imported) so the indexed versions can be
checked against them on random songs: tests/test_text_reference.py.
"""

from __future__ import annotations

import math

from otoutsushi.model import Chord, Project, Track
from otoutsushi.notation import spelling
from otoutsushi.text import (
    CHART_BARS,
    TAB_GRID,
    TAB_WIDTH,
    _ascii,
    _bar_of,
    _chordpro_key,
    _column,
    _key_name,
    _line_columns,
    _string_names,
    chord_name,
    degree_name,
    width,
)


def _place(placed: list[tuple[int, str]]) -> str:
    """Names at their columns; a name never runs into the one before, it moves right."""
    out = ""
    for column, name in sorted(placed):
        column = max(column, width(out) + 1 if out else 0)
        out += " " * (column - width(out)) + name
    return out


def _chord_line(text: str, placed: list[tuple[int, str]]) -> str:
    return _place([(width(text[:index]), name) for index, name in placed])


def chord_sheet(project: Project, offset: int = 0, caption: str = "", degree: bool = False) -> str:
    """Sections, chords and lyrics: chords over the sung words, bar charts in between.

    With `degree`, chords are named as scale degrees (I, IV, VIm…) instead of letters.
    """
    chords = sorted(project.chords, key=lambda c: c.tick)
    bar = project.bar_ticks
    # The last bar the recording reaches into; one starting where it ends holds nothing.
    last_bar = max(
        [math.ceil(project.sec_to_tick(project.duration_sec) / bar) - 1]
        + [c.tick // bar for c in chords]
    )

    def name(c: Chord) -> str:
        if degree:
            return degree_name(c, project.key_fifths)
        return chord_name(c, project.key_fifths, offset)

    def sounding(tick: float) -> Chord | None:
        found = None
        for c in chords:
            if c.tick <= tick:
                found = c
            else:
                break
        return found

    def chart(first: int, end: int) -> list[str]:
        cells = []
        for b in range(first, end):
            start = max(b * bar, project.score_start_tick)
            names = [name(c) for c in chords if start <= c.tick < (b + 1) * bar]
            held = sounding(start)
            # A chord carried over the bar line is named again at the bar's start.
            if held and held.tick < start:
                names.insert(0, name(held))
            cells.append(" ".join(names))
        rows = []
        for i in range(0, len(cells), CHART_BARS):
            row = cells[i : i + CHART_BARS]
            # Bars before the first chord, or with nothing analysed, are left out.
            if not any(row):
                continue
            rows.append("| " + " | ".join(c.ljust(6) for c in row) + " |")
        return rows

    sections = sorted(project.sections, key=lambda s: s.start_sec) or []
    spans = [
        (
            s.label,
            _bar_of(project, s.start_sec),
            _bar_of(project, following.start_sec) if following else last_bar + 1,
            s.start_sec,
            following.start_sec if following else project.duration_sec + 1,
        )
        for s, following in zip(sections, [*sections[1:], None])
    ]
    if not spans or spans[0][1] > 0:
        first_end = spans[0][1] if spans else last_bar + 1
        first_sec = spans[0][3] if spans else project.duration_sec + 1
        spans.insert(0, ("", 0, first_end, 0.0, first_sec))
    lines = sorted((ln for ln in project.lyrics if ln.text.strip()), key=lambda ln: ln.start_sec)

    tempo = project.tempo_map[0].bpm
    header = [
        project.title,
        " / ".join(
            part
            for part in (
                f"調号：{_key_name(project.key_fifths)}",
                f"テンポ：{tempo:g} BPM",
                f"拍子：{project.beats}/{project.beat_type}",
                caption,
            )
            if part
        ),
    ]
    body: list[str] = []
    for label, first, end, start_sec, end_sec in spans:
        block: list[str] = []
        cursor = first
        for line in (ln for ln in lines if start_sec <= ln.start_sec < end_sec):
            line_first = _bar_of(project, line.start_sec)
            block += chart(cursor, min(line_first, end))
            anchors = _line_columns(line)
            start_tick = project.sec_to_tick(line.start_sec)
            end_tick = project.sec_to_tick(line.end_sec)
            placed: list[tuple[int, str]] = []
            held = sounding(start_tick)
            if held:
                placed.append((0, name(held)))
            for c in chords:
                if start_tick < c.tick < end_tick:
                    column = _column(line, anchors, project.tick_to_sec(c.tick))
                    placed = [(i, n) for i, n in placed if i != column] + [(column, name(c))]
            above = _chord_line(line.text, placed)
            if above:
                block.append(above)
            block.append(line.text)
            cursor = max(cursor, _bar_of(project, line.end_sec) + 1)
        block += chart(cursor, end)
        if not block:
            continue
        if label:
            body.append(f"[{label}]")
        body += block
        body.append("")
    if not body:
        body = ["（コードと歌詞がありません）", ""]
    return "\n".join(header + [""] + body).rstrip() + "\n"


def ascii_tab(project: Project, track: Track) -> str:
    """The part's assigned strings and frets as text TAB, a 16th note per column."""
    if track.instrument not in ("guitar", "bass"):
        raise ValueError("TABはギターまたはベースのパートで書き出してください")
    bar = project.bar_ticks
    placed_notes = [n for n in track.notes if n.string is not None and n.fret is not None]
    # Eighth-note columns when nothing falls between them: half as wide, easier to read.
    grid = 2 * TAB_GRID
    if any((n.start_tick % bar) % grid for n in placed_notes) or bar % grid:
        grid = TAB_GRID
    columns = bar // grid
    frets = [n.fret for n in placed_notes]
    cell = 3 if any(f >= 10 for f in frets) else 2
    unresolved = sum(n.string is None for n in track.notes)
    end_tick = max(
        [project.sec_to_tick(project.duration_sec)]
        + [n.start_tick + n.duration_tick for n in track.notes]
    )
    bars = max(1, -(-int(end_tick) // bar))
    frets_at: dict[tuple[int, int], dict[int, str]] = {}
    for note in sorted(placed_notes, key=lambda n: n.start_tick):
        b, rest = divmod(note.start_tick, bar)
        column = min(columns - 1, round(rest / grid))
        frets_at.setdefault((b, column), {}).setdefault(note.string, str(note.fret))
    names = _string_names(track)
    chords = sorted(project.chords, key=lambda c: c.tick)
    bar_width = columns * cell + 1
    per_row = max(1, (TAB_WIDTH - len(names[0]) - 1) // bar_width)
    tuning = " ".join(spelling(p, flats=True)[0] for p in reversed(track.tuning))
    out = [
        project.title,
        f"{track.name}（チューニング：{tuning}"
        + (f"・カポ{track.capo}" if track.capo else "")
        + f"／テンポ：{project.tempo_map[0].bpm:g} BPM／拍子：{project.beats}/{project.beat_type}）",
        "",
    ]
    for row_start in range(0, bars, per_row):
        row = range(row_start, min(bars, row_start + per_row))
        # Bars the part does not play in are left out; their numbers show the gap.
        if not any((b, c) in frets_at for b in row for c in range(columns)):
            continue
        margin = len(names[0]) + 1
        numbers: list[tuple[int, str]] = []
        placed: list[tuple[int, str]] = []
        for b in row:
            left = margin + (b - row_start) * bar_width
            # Bar 1 follows the pickup, as in the score.
            numbers.append(
                (
                    left,
                    str(b + (0 if project.pickup_ticks else 1))
                    if b or not project.pickup_ticks
                    else "弱起",
                )
            )
            for c in chords:
                if c.tick // bar == b:
                    column = min(columns - 1, round(c.tick % bar / grid))
                    placed.append((left + column * cell, chord_name(c, project.key_fifths)))
        if placed:
            out.append(_place(placed))
        out.append(_place(numbers))
        for s, string_name in enumerate(names, start=1):
            text = string_name + "|"
            for b in row:
                for c in range(columns):
                    fret = frets_at.get((b, c), {}).get(s)
                    text += fret.ljust(cell, "-") if fret else "-" * cell
                text += "|"
            out.append(text)
        out.append("")
    if unresolved:
        out.append(f"※ 弦・フレットが未確定の音（{unresolved}個）は省略しました")
    if not frets:
        out.append("（弦・フレットが割り当てられた音符がありません）")
    return "\n".join(out).rstrip() + "\n"


def chordpro(project: Project, offset: int = 0, capo: int = 0, caption: str = "") -> str:
    """The song as ChordPro, the text format song-book apps import and transpose.

    Chords sit in brackets at the syllable they change on; bars without lyrics become
    chord-only lines. With `offset`, chords are named as the shapes played and `capo`, when
    set, is written as the {capo} directive, as ChordPro files for capoed guitar are.
    """
    chords = sorted(project.chords, key=lambda c: c.tick)
    bar = project.bar_ticks
    last_bar = max(
        [math.ceil(project.sec_to_tick(project.duration_sec) / bar) - 1]
        + [c.tick // bar for c in chords]
    )

    def name(c: Chord) -> str:
        return "[" + _ascii(chord_name(c, project.key_fifths, offset)) + "]"

    def sounding(tick: float) -> Chord | None:
        found = None
        for c in chords:
            if c.tick <= tick:
                found = c
            else:
                break
        return found

    def chart(first: int, end: int) -> list[str]:
        cells = []
        for b in range(first, end):
            start = max(b * bar, project.score_start_tick)
            names = [name(c) for c in chords if start <= c.tick < (b + 1) * bar]
            held = sounding(start)
            if held and held.tick < start:
                names.insert(0, name(held))
            cells.append(" ".join(names))
        rows = []
        for i in range(0, len(cells), CHART_BARS):
            row = cells[i : i + CHART_BARS]
            if not any(row):
                continue
            rows.append("| " + " | ".join(row) + " |")
        return rows

    sections = sorted(project.sections, key=lambda s: s.start_sec)
    spans = [
        (
            s.label,
            _bar_of(project, s.start_sec),
            _bar_of(project, following.start_sec) if following else last_bar + 1,
            s.start_sec,
            following.start_sec if following else project.duration_sec + 1,
        )
        for s, following in zip(sections, [*sections[1:], None])
    ]
    if not spans or spans[0][1] > 0:
        first_end = spans[0][1] if spans else last_bar + 1
        first_sec = spans[0][3] if spans else project.duration_sec + 1
        spans.insert(0, ("", 0, first_end, 0.0, first_sec))
    lines = sorted((ln for ln in project.lyrics if ln.text.strip()), key=lambda ln: ln.start_sec)

    # Directive values end at the closing brace and stay on one line.
    def value(text: str) -> str:
        return " ".join(text.replace("{", "(").replace("}", ")").split())

    header = [
        "{title: " + value(project.title) + "}",
        "{key: " + _chordpro_key(project) + "}",
        f"{{tempo: {project.tempo_map[0].bpm:g}}}",
        f"{{time: {project.beats}/{project.beat_type}}}",
    ]
    if offset and capo:
        header.append(f"{{capo: {capo}}}")
    if caption:
        header.append("{comment: " + value(caption) + "}")
    body: list[str] = []
    for label, first, end, start_sec, end_sec in spans:
        block: list[str] = []
        cursor = first
        for line in (ln for ln in lines if start_sec <= ln.start_sec < end_sec):
            block += chart(cursor, min(_bar_of(project, line.start_sec), end))
            anchors = _line_columns(line)
            start_tick = project.sec_to_tick(line.start_sec)
            end_tick = project.sec_to_tick(line.end_sec)
            at: dict[int, str] = {}
            held = sounding(start_tick)
            if held:
                at[0] = name(held)
            for c in chords:
                if start_tick < c.tick < end_tick:
                    at[_column(line, anchors, project.tick_to_sec(c.tick))] = name(c)
            # Brackets in the words would read as chords.
            words = line.text.replace("[", "(").replace("]", ")")
            out = ""
            previous = 0
            for index in sorted(at):
                out += words[previous:index] + at[index]
                previous = index
            block.append(out + words[previous:])
            cursor = max(cursor, _bar_of(project, line.end_sec) + 1)
        block += chart(cursor, end)
        if not block:
            continue
        if label:
            body.append("{comment: " + value(label) + "}")
        body += block
        body.append("")
    return "\n".join(header + [""] + body).rstrip() + "\n"
