"""Faster score exports give byte-for-byte the earlier output.

The references below are the earlier implementations: note pieces that scanned every
chord change and triplet beat, ElementTree's own writer, and MIDI messages that were
built and then copied with their delta time.
"""

import io
import random
import xml.etree.ElementTree as ET

import pytest

from otoutsushi import notation
from otoutsushi.notation import (
    DURATIONS,
    PART_SOUNDS,
    PPQ,
    TRIPLET_DURATIONS,
    _midi_channels,
    _pickup_meter,
    chunks,
    midi,
    musicxml,
)
from otoutsushi.model import Chord, Note, Project, TempoPoint, Track, TUNINGS


def _reference_chunks(
    start: int,
    duration: int,
    bar: int,
    splits: tuple[int, ...] = (),
    triplet_beats: frozenset[int] = frozenset(),
    beat_ticks: int = PPQ,
):
    """Notated pieces of a span, broken at bar lines and at `splits` (chord changes)."""
    remaining = duration
    while remaining:
        available = min([remaining, bar - start % bar] + [t - start for t in splits if t > start])
        triplet = start // beat_ticks in triplet_beats
        if triplet:
            available = min(available, beat_ticks - start % beat_ticks)
        else:
            upcoming = [
                beat * beat_ticks - start for beat in triplet_beats if beat * beat_ticks > start
            ]
            available = min([available] + upcoming)
        choices = TRIPLET_DURATIONS if triplet else [d for d in DURATIONS if not d[3]]
        spec = next((d for d in choices if d[0] <= available), None)
        if spec is None:
            raise ValueError("音価は20 tick単位で設定してください")
        yield start, spec, start > 0 and remaining < duration, remaining > spec[0]
        start += spec[0]
        remaining -= spec[0]


def _reference_midi(project: Project) -> bytes:
    import mido

    file = mido.MidiFile(ticks_per_beat=PPQ, charset="utf-8")
    tempo = mido.MidiTrack()
    file.tracks.append(tempo)
    meter = (project.beats, project.beat_type)
    pickup = (
        _pickup_meter(project.pickup_ticks, project.beat_type) if project.pickup_ticks else None
    )
    # Like the MusicXML's implicit measure, a pickup is a short first bar, so bar
    # lines in a DAW fall on the song's bars. A length no time signature can write
    # (inside a triplet) keeps its leading rests instead.
    first_tick = project.score_start_tick if pickup else 0
    meters = [(0, pickup), (project.pickup_ticks, meter)] if pickup else [(0, meter)]
    active_tempi = {max(0, point.tick - first_tick): point.bpm for point in project.tempo_map}
    meta = [
        (tick, 0, mido.MetaMessage("time_signature", numerator=n, denominator=d))
        for tick, (n, d) in meters
    ] + [
        (tick, 1, mido.MetaMessage("set_tempo", tempo=mido.bpm2tempo(bpm)))
        for tick, bpm in active_tempi.items()
    ]
    previous = 0
    for tick, _, msg in sorted(meta, key=lambda e: (e[0], e[1])):
        tempo.append(msg.copy(time=tick - previous))
        previous = tick
    for track, channel in zip(project.tracks, _midi_channels(project)):
        output = mido.MidiTrack()
        file.tracks.append(output)
        if channel is None:
            raise ValueError("MIDI出力はドラムを除く15パートまでです")
        output.append(mido.MetaMessage("track_name", name=track.name))
        if track.instrument != "drums":
            output.append(
                mido.Message(
                    "program_change",
                    channel=channel,
                    program=PART_SOUNDS[track.instrument][2],
                )
            )
        spans = []
        sounding = {}
        for note in sorted(track.notes, key=lambda n: (n.start_tick, n.pitch)):
            start = note.start_tick - first_tick
            earlier = sounding.get(note.pitch)
            # A channel has one key per pitch: a restrike on another string ends the
            # ringing note, or its note-off would cut the new one short.
            if earlier is not None and earlier[1] > start:
                earlier[1] = start
            sounding[note.pitch] = [start, start + note.duration_tick, note]
            spans.append(sounding[note.pitch])
        events = []
        for start, end, note in spans:
            if end <= start:
                continue
            events.append(
                (
                    start,
                    1,
                    mido.Message(
                        "note_on", note=note.pitch, velocity=note.velocity, channel=channel
                    ),
                )
            )
            events.append(
                (end, 0, mido.Message("note_off", note=note.pitch, velocity=0, channel=channel))
            )
        previous = 0
        for tick, _, msg in sorted(events, key=lambda e: (e[0], e[1])):
            output.append(msg.copy(time=tick - previous))
            previous = tick
    buffer = io.BytesIO()
    file.save(file=buffer)
    return buffer.getvalue()


def _reference_serialize(element, write):
    write(ET.tostring(element, encoding="unicode"))


def test_chunks_match_the_reference():
    r = random.Random(5)
    for _ in range(3000):
        beat_ticks = r.choice([480, 240])
        bar = beat_ticks * r.choice([2, 3, 4, 6, 7])
        splits = sorted({20 * r.randrange(0, 600) for _ in range(r.choice([0, 1, 5, 40]))})
        beats = sorted(
            {r.randrange(0, 12000 // beat_ticks) for _ in range(r.choice([0, 1, 4, 30]))}
        )
        start = 20 * r.randrange(0, 600)
        if r.random() < 0.5:
            # Starts inside and at the ends of triplet beats.
            start = r.choice(beats or [0]) * beat_ticks + r.choice([0, 20, 160, beat_ticks - 20])
        duration = 20 * r.randrange(1, 300)
        args = (start, duration, bar, tuple(splits))
        try:
            expected = list(_reference_chunks(*args, frozenset(beats), beat_ticks))
        except ValueError as exc:
            with pytest.raises(ValueError, match=str(exc)):
                list(chunks(*args, tuple(beats), beat_ticks))
            continue
        assert list(chunks(*args, tuple(beats), beat_ticks)) == expected


def _project(r: random.Random, title: str) -> Project:
    beats, beat_type = r.choice([(4, 4), (3, 4), (6, 8), (7, 8)])
    bar = beats * PPQ * 4 // beat_type
    pickup = r.choice([0, 0, 20 * r.randrange(1, bar // 20)])
    first = bar - pickup if pickup else 0
    tracks = []
    for index, instrument in enumerate(
        r.sample(["guitar", "bass", "drums", "vocals"], r.randint(1, 4))
    ):
        notes = []
        for i in range(r.choice([0, 3, 60])):
            start = first + 20 * r.randrange(0, 400)
            duration = r.choice([20, 40, 80, 120, 160, 240, 320, 480, 640, 960, 1920, 2400])
            pitch = r.choice([36, 38, 42]) if instrument == "drums" else r.randrange(40, 80)
            notes.append(
                Note(
                    id=f"{index}-{i}",
                    pitch=pitch,
                    onset_sec=start / 960,
                    offset_sec=(start + duration) / 960,
                    start_tick=start,
                    duration_tick=duration,
                    velocity=r.randint(1, 127),
                )
            )
        track = Track(
            name=r.choice(["Part", "<&>\"'", "パート"]),
            instrument=instrument,
            tuning=TUNINGS[instrument],
            notes=notes,
        )
        if instrument in ("guitar", "bass"):
            track = notation_assign(track)
        tracks.append(track)
    points = [TempoPoint(tick=0, bpm=r.uniform(40, 200))]
    for _ in range(r.choice([0, 2])):
        points.append(
            TempoPoint(tick=points[-1].tick + 20 * r.randrange(1, 300), bpm=r.uniform(40, 200))
        )
    project = Project(
        title="Song",
        duration_sec=1200,
        beats=beats,
        beat_type=beat_type,
        pickup_ticks=pickup,
        key_fifths=r.randint(-7, 7),
        tempo_map=points,
        tracks=tracks,
        chords=[
            Chord(
                tick=first + 20 * r.randrange(0, 400), onset_sec=1, root=r.randrange(12), quality=q
            )
            for q in r.choices(["", "m", "7", "maj7", "m7", "sus4", "dim"], k=r.choice([0, 4, 30]))
        ],
    )
    # Assigned unvalidated, as a file name with a lone surrogate reaches the score.
    project.title = title
    return project


def notation_assign(track):
    from otoutsushi.fingering import assign

    return assign(track)


TITLES = [
    "Song",
    "",
    "A & B <C> \"q\" 'a'",
    "line\nbreak\ttab\rcr",
    "制御\x01文字\ud800と絵文字🎸",
    "]]>",
]


@pytest.mark.parametrize("title", TITLES)
def test_musicxml_matches_elementtree_writer(title, monkeypatch):
    for trial in range(8):
        project = _project(random.Random(trial), title)
        result = musicxml(project)
        with monkeypatch.context() as patch:
            patch.setattr(notation, "_serialize", _reference_serialize)
            assert result == musicxml(project)


def test_serializer_matches_elementtree_on_any_text():
    root = ET.Element("root", {"a": 'x&y<z>"q"\r\n\t\'', "b": ""})
    ET.SubElement(root, "empty")
    ET.SubElement(root, "blank").text = ""
    ET.SubElement(root, "text", c="1").text = "a&b<c>d\"e'\r\n\tf]]>"
    parent = ET.SubElement(root, "parent")
    parent.text = "lead&"
    ET.SubElement(parent, "inner").tail = "tail<>&\n"
    ET.indent(root)
    root.tail = "after>"
    written = io.StringIO()
    notation._serialize(root, written.write)
    assert written.getvalue() == ET.tostring(root, encoding="unicode")


def test_midi_matches_the_reference():
    for trial in range(40):
        project = _project(random.Random(100 + trial), "Song")
        try:
            expected = _reference_midi(project)
        except ValueError as exc:
            with pytest.raises(ValueError, match=str(exc)):
                midi(project)
            continue
        assert midi(project) == expected


def test_xml_text_skips_only_text_that_needs_no_cleaning():
    r = random.Random(7)
    alphabet = ["a", "Z", "9", " ", "~", "&", "<", "\t", "\n", "\r", "\x00", "\x1f", "\x7f"]
    alphabet += ["é", "♭", "\ud800", "￾", "\U0001f3b8", "\x0b"]
    for _ in range(5000):
        text = "".join(r.choice(alphabet) for _ in range(r.randrange(0, 8)))
        assert notation._xml_text(text) == notation.NOT_XML.sub("", text)
    for value in (0, -3, 12, 1.5, True, None):
        assert notation._xml_text(value) == notation.NOT_XML.sub("", str(value))


@pytest.mark.parametrize("title", ["Song", "a&b<c> \n\t x "])
def test_unindented_score_is_the_export_without_layout(title, tmp_path):
    from otoutsushi import worker

    for trial in range(8):
        project = _project(random.Random(trial), title)
        flat = musicxml(project, indent=False)
        tree = ET.fromstring(flat.split("\n", 1)[1])
        ET.indent(tree)
        assert flat.split("\n", 1)[0] == musicxml(project).split("\n", 1)[0]
        assert ET.tostring(tree, encoding="unicode") == musicxml(project).split("\n", 1)[1]
    # The app receives the unindented score; an exported file is laid out.
    request = {"project": project.model_dump(), "root": str(tmp_path)}
    result = worker.handle({**request, "command": "render"}, lambda _: None)
    assert result["xml"] == musicxml(project, indent=False)
    destination = tmp_path / "out.musicxml"
    worker.handle(
        {**request, "command": "export", "format": "musicxml", "destination": str(destination)},
        lambda _: None,
    )
    assert destination.read_text() == musicxml(project)
