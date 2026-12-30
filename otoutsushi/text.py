"""Plain-text exports: a chord sheet with lyrics, LRC lyrics, and ASCII TAB.

Text travels where scores do not: a message, a lyrics app, a forum post. Each export is
built from the saved project alone, so it matches what the editor shows.
"""

from __future__ import annotations

import math
import unicodedata
from bisect import bisect_left, bisect_right

from .chords import root_spelling
from .model import Chord, LyricLine, Note, Project, Track, link_targets
from .notation import spelling

# Bars per line of a chord chart without lyrics.
CHART_BARS = 4
# A TAB line stays within a typical message or terminal width.
TAB_WIDTH = 76
TAB_GRID = 120


def width(text: str) -> int:
    """Columns the text takes in a monospaced font; CJK characters take two."""
    return sum(2 if unicodedata.east_asian_width(c) in "WF" else 1 for c in text)


def chord_name(chord: Chord, key_fifths: int, offset: int = 0) -> str:
    """As the app names it: with `offset`, the shape played, spelled without the key."""
    step, alter = root_spelling((chord.root - offset) % 12, 0 if offset else key_fifths)
    return step + ("♯" if alter > 0 else "♭" if alter < 0 else "") + chord.quality


# Scale degrees by semitones above the tonic, as the app writes them.
DEGREES = ["I", "♭II", "II", "♭III", "III", "IV", "♯IV", "V", "♭VI", "VI", "♭VII", "VII"]


def degree_name(chord: Chord, key_fifths: int) -> str:
    """The chord as a degree of the key signature's major key: in C or A minor, Am is VIm."""
    return DEGREES[(chord.root - key_fifths * 7) % 12] + chord.quality


def _key_name(fifths: int) -> str:
    if fifths == 0:
        return "調号なし"
    return f"♯{fifths}" if fifths > 0 else f"♭{-fifths}"


def _bar_of(project: Project, seconds: float) -> int:
    # A section or line placed on the bar line may sit a hair before it in seconds.
    return int((project.sec_to_tick(seconds) + 10) // project.bar_ticks)


def _line_columns(line: LyricLine) -> list[tuple[float, int]]:
    """(time, character index) anchors of a lyric line, from word timings when they fit."""
    text = line.text
    anchors: list[tuple[float, int]] = []
    at = 0
    for word in line.words:
        part = word.text.strip()
        found = text.find(part, at) if part else -1
        if found < 0:
            anchors = []
            break
        anchors.append((word.start_sec, found))
        at = found + len(part)
    return anchors


def _column(line: LyricLine, anchors: list[tuple[float, int]], seconds: float) -> int:
    """Character index sung at `seconds` within the line."""
    if anchors:
        index = 0
        for start, found in anchors:
            if start <= seconds + 0.05:
                index = found
        return index
    span = line.end_sec - line.start_sec
    if span <= 0 or not line.text:
        return 0
    fraction = min(max((seconds - line.start_sec) / span, 0.0), 0.999)
    return int(fraction * len(line.text))


def _place(placed: list[tuple[int, str]]) -> str:
    """Names at their columns; a name never runs into the one before, it moves right."""
    out = ""
    # The width of `out`, kept as it grows rather than measured again for every name.
    used = 0
    for column, name in sorted(placed):
        column = max(column, used + 1 if out else 0)
        gap = max(0, column - used)
        out += " " * gap + name
        used += gap + width(name)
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

    # Chord ticks in order, to find a bar's or a line's chords without a full scan.
    at = [c.tick for c in chords]

    def sounding(tick: float) -> Chord | None:
        """The last chord starting at or before `tick`."""
        index = bisect_right(at, tick)
        return chords[index - 1] if index else None

    def chart(first: int, end: int) -> list[str]:
        cells = []
        for b in range(first, end):
            start = max(b * bar, project.score_start_tick)
            names = [
                name(c) for c in chords[bisect_left(at, start) : bisect_left(at, (b + 1) * bar)]
            ]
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
    starts = [ln.start_sec for ln in lines]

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
        for line in lines[bisect_left(starts, start_sec) : bisect_left(starts, end_sec)]:
            line_first = _bar_of(project, line.start_sec)
            block += chart(cursor, min(line_first, end))
            anchors = _line_columns(line)
            start_tick = project.sec_to_tick(line.start_sec)
            end_tick = project.sec_to_tick(line.end_sec)
            placed: list[tuple[int, str]] = []
            held = sounding(start_tick)
            if held:
                placed.append((0, name(held)))
            for c in chords[bisect_right(at, start_tick) : bisect_left(at, end_tick)]:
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


def lrc(project: Project) -> str:
    """Lyrics with line times in the LRC format that music players and lyric apps read."""
    lines = sorted((ln for ln in project.lyrics if ln.text.strip()), key=lambda ln: ln.start_sec)
    if not lines:
        raise ValueError("書き出す歌詞がありません。プレイヤーで歌詞を認識してください")

    def stamp(seconds: float) -> str:
        centis = round(seconds * 100)
        return f"[{centis // 6000:02d}:{centis // 100 % 60:02d}.{centis % 100:02d}]"

    out = [f"[ti:{project.title}]", f"[length:{stamp(project.duration_sec)[1:6]}]"]
    out += [stamp(ln.start_sec) + " ".join(ln.text.split()) for ln in lines]
    return "\n".join(out) + "\n"


def _string_names(track: Track) -> list[str]:
    names = [spelling(p, flats=True)[0] + ("b" if spelling(p, flats=True)[1] < 0 else "")
             for p in track.tuning]  # fmt: skip
    # The usual way to tell the two E strings apart: the high one in lower case.
    if len(names) > 1 and names[0] == names[-1]:
        names[0] = names[0].lower()
    size = max(len(n) for n in names)
    return [n.ljust(size) for n in names]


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
    links = link_targets(placed_notes)
    labels = {n.id: _tab_label(n, links.get(n.id)) for n in placed_notes}
    cell = 3 if any(f >= 10 for f in frets) else 2
    # Techniques widen a column ("7h9", "5b7") so the next column stays apart.
    cell = max([cell] + [len(label) + 1 for label in labels.values()])
    muted_at: set[tuple[int, int]] = set()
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
        frets_at.setdefault((b, column), {}).setdefault(note.string, labels[note.id])
        if note.palm_mute:
            muted_at.add((b, column))
    names = _string_names(track)
    chords = sorted(project.chords, key=lambda c: c.tick)
    # Their ticks, to find a bar's chords without scanning them all for every bar.
    at = [c.tick for c in chords]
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
            for c in chords[bisect_left(at, b * bar) : bisect_left(at, (b + 1) * bar)]:
                column = min(columns - 1, round(c.tick % bar / grid))
                placed.append((left + column * cell, chord_name(c, project.key_fifths)))
        if placed:
            out.append(_place(placed))
        out.append(_place(numbers))
        if any((b, c) in muted_at for b in row for c in range(columns)):
            text = " " * (len(names[0]) + 1)
            for b in row:
                for c in range(columns):
                    text += ("PM" if (b, c) in muted_at else "").ljust(cell)
                text += " "
            out.append(text.rstrip())
        for s, string_name in enumerate(names, start=1):
            text = string_name + "|"
            for b in row:
                for c in range(columns):
                    fret = frets_at.get((b, c), {}).get(s)
                    text += fret.ljust(cell, "-") if fret else "-" * cell
                text += "|"
            out.append(text)
        out.append("")
    marks = "".join(labels.values())
    used = [
        mark
        for mark, shown in (
            ("h：ハンマリング　p：プリング", "h" in marks or "p" in marks),
            ("/ \\：スライド", "/" in marks or "\\" in marks),
            ("b：ベンド（後の数字は到達する音のフレット）", any(n.bend for n in placed_notes)),
            ("~：ビブラート", any(n.vibrato for n in placed_notes)),
            ("x：ブラッシング（音程のないミュート音）", any(n.dead for n in placed_notes)),
            ("PM：ブリッジミュート", bool(muted_at)),
        )
        if shown
    ]
    if used:
        out.append("奏法：" + "　".join(used))
    if unresolved:
        out.append(f"※ 弦・フレットが未確定の音（{unresolved}個）は省略しました")
    if not frets:
        out.append("（弦・フレットが割り当てられた音符がありません）")
    return "\n".join(out).rstrip() + "\n"


def _tab_label(note: Note, target: Note | None) -> str:
    """A TAB cell: the fret, or x for a dead note, with its techniques ("7b9", "5h7")."""
    if note.dead:
        label = "x"
    elif note.bend:
        label = f"{note.fret}b{note.fret + note.bend}"
    else:
        label = str(note.fret)
    if note.vibrato and not note.dead:
        label += "~"
    if target is not None:
        if note.link == "slide":
            label += "/" if target.pitch > note.pitch else "\\"
        else:
            label += "h" if target.pitch > note.pitch else "p"
    return label


def _ascii(name: str) -> str:
    """Accidentals as ChordPro readers parse them: ♯ as #, ♭ as b."""
    return name.replace("♯", "#").replace("♭", "b")


def transposed_fifths(fifths: int, semitones: int) -> int:
    """The key signature `semitones` higher, with at most 5 flats or 6 sharps."""
    return (fifths + 7 * semitones + 5) % 12 - 5


def _chordpro_key(project: Project, transpose: int = 0) -> str:
    """The song's key for {key}: the estimated minor key when it shares the signature.

    With `transpose`, the key that many semitones higher, as the chords are named.
    """
    fifths = project.key_fifths
    estimate = project.analysis.get("key_estimate")
    minor = (
        project.analysis.get("key_estimate_fifths") == fifths
        and isinstance(estimate, str)
        and estimate.endswith("マイナー")
    )
    if minor and not transpose:
        return _ascii(estimate.removesuffix("マイナー")) + "m"
    if transpose:
        fifths = transposed_fifths(fifths, transpose)
    tonic = (fifths * 7 + (9 if minor else 0)) % 12
    step, alter = root_spelling(tonic, fifths)
    return _ascii(step + ("♯" if alter > 0 else "♭" if alter < 0 else "")) + ("m" if minor else "")


def chordpro(
    project: Project, offset: int = 0, capo: int = 0, caption: str = "", transpose: int = 0
) -> str:
    """The song as ChordPro, the text format song-book apps import and transpose.

    Chords sit in brackets at the syllable they change on; bars without lyrics become
    chord-only lines. With `offset`, chords are named as the shapes played and `capo`, when
    set, is written as the {capo} directive, as ChordPro files for capoed guitar are.
    `transpose` names {key} that many semitones higher, for chords named in a played key
    (their `offset` includes it).
    """
    chords = sorted(project.chords, key=lambda c: c.tick)
    bar = project.bar_ticks
    last_bar = max(
        [math.ceil(project.sec_to_tick(project.duration_sec) / bar) - 1]
        + [c.tick // bar for c in chords]
    )

    def name(c: Chord) -> str:
        return "[" + _ascii(chord_name(c, project.key_fifths, offset)) + "]"

    # Chord ticks in order, to find a bar's or a line's chords without a full scan.
    at = [c.tick for c in chords]

    def sounding(tick: float) -> Chord | None:
        """The last chord starting at or before `tick`."""
        index = bisect_right(at, tick)
        return chords[index - 1] if index else None

    def chart(first: int, end: int) -> list[str]:
        cells = []
        for b in range(first, end):
            start = max(b * bar, project.score_start_tick)
            names = [
                name(c) for c in chords[bisect_left(at, start) : bisect_left(at, (b + 1) * bar)]
            ]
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
    starts = [ln.start_sec for ln in lines]

    # Directive values end at the closing brace and stay on one line.
    def value(text: str) -> str:
        return " ".join(text.replace("{", "(").replace("}", ")").split())

    header = [
        "{title: " + value(project.title) + "}",
        "{key: " + _chordpro_key(project, transpose) + "}",
        f"{{tempo: {project.tempo_map[0].bpm:g}}}",
        f"{{time: {project.beats}/{project.beat_type}}}",
    ]
    # Shapes differ from the sound by the capo and tuning: offset without transposition.
    if capo and offset + transpose:
        header.append(f"{{capo: {capo}}}")
    if caption:
        header.append("{comment: " + value(caption) + "}")
    body: list[str] = []
    for label, first, end, start_sec, end_sec in spans:
        block: list[str] = []
        cursor = first
        for line in lines[bisect_left(starts, start_sec) : bisect_left(starts, end_sec)]:
            block += chart(cursor, min(_bar_of(project, line.start_sec), end))
            anchors = _line_columns(line)
            start_tick = project.sec_to_tick(line.start_sec)
            end_tick = project.sec_to_tick(line.end_sec)
            placed: dict[int, str] = {}
            held = sounding(start_tick)
            if held:
                placed[0] = name(held)
            for c in chords[bisect_right(at, start_tick) : bisect_left(at, end_tick)]:
                placed[_column(line, anchors, project.tick_to_sec(c.tick))] = name(c)
            # Brackets in the words would read as chords.
            words = line.text.replace("[", "(").replace("]", ")")
            out = ""
            previous = 0
            for index in sorted(placed):
                out += words[previous:index] + placed[index]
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


# Drum lines from the top of a drum TAB down, by General MIDI key, with their hit mark.
DRUM_LINES = ((42, "HH", "x"), (38, "SD", "o"), (36, "BD", "o"))


def drum_tab(project: Project, track: Track) -> str:
    """Hi-hat, snare and kick hits as a text drum TAB, a 16th note per column."""
    if track.instrument != "drums":
        raise ValueError("ドラム譜はドラムのパートで書き出してください")
    bar = project.bar_ticks
    # A drum part holds only these three keys (model.Track checks it).
    hits = track.notes
    grid = 2 * TAB_GRID
    if any((n.start_tick % bar) % grid for n in hits) or bar % grid:
        grid = TAB_GRID
    columns = bar // grid
    end_tick = max(
        [project.sec_to_tick(project.duration_sec)]
        + [n.start_tick + n.duration_tick for n in track.notes]
    )
    bars = max(1, -(-int(end_tick) // bar))
    marks: dict[tuple[int, int], set[int]] = {}
    for n in hits:
        b, rest = divmod(n.start_tick, bar)
        marks.setdefault((b, min(columns - 1, round(rest / grid))), set()).add(n.pitch)
    bar_width = columns + 1
    per_row = max(1, (TAB_WIDTH - 3) // bar_width)
    out = [
        project.title,
        f"{track.name}（テンポ：{project.tempo_map[0].bpm:g} BPM／拍子："
        f"{project.beats}/{project.beat_type}／"
        f"{'16分' if grid == TAB_GRID else '8分'}音符が1文字）",
        "",
    ]
    for row_start in range(0, bars, per_row):
        row = range(row_start, min(bars, row_start + per_row))
        if not any((b, c) in marks for b in row for c in range(columns)):
            continue
        numbers = [
            (
                3 + (b - row_start) * bar_width,
                str(b + (0 if project.pickup_ticks else 1))
                if b or not project.pickup_ticks
                else "弱起",
            )
            for b in row
        ]
        out.append(_place(numbers))
        for key, label, mark in DRUM_LINES:
            text = label + "|"
            for b in row:
                text += "".join(
                    mark if key in marks.get((b, c), ()) else "-" for c in range(columns)
                )
                text += "|"
            out.append(text)
        out.append("")
    if not hits:
        out.append("（書き出す音符がありません）")
    return "\n".join(out).rstrip() + "\n"
