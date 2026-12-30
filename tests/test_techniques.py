"""Playing techniques set by hand: validation, format, MusicXML and text TAB."""

import json
import xml.etree.ElementTree as ET

import pytest
from pydantic import ValidationError

from otoutsushi import storage, text
from otoutsushi.fingering import assign
from otoutsushi.model import TUNINGS, Note, Project, Track, link_targets
from otoutsushi.notation import musicxml

# 120 BPM, 4/4 from 0 s: a quarter note is 480 ticks and half a second.


def note(beat, pitch, string, fret, length=1, **fields):
    tick = round(beat * 480)
    return Note(
        pitch=pitch,
        onset_sec=tick / 960,
        offset_sec=(tick + length * 480) / 960,
        start_tick=tick,
        duration_tick=length * 480,
        string=string,
        fret=fret,
        locked=True,
        **fields,
    )


def guitar(*notes, **fields):
    return Track(
        name="Guitar", instrument="guitar", tuning=TUNINGS["guitar"], notes=list(notes), **fields
    )


def project(*tracks):
    return Project(title="Song", duration_sec=16, tracks=list(tracks))


def xml_notes(project_):
    root = ET.fromstring(musicxml(project_))
    return [
        n
        for n in root.iter("note")
        if n.find("rest") is None and n.findtext("staff") == "2"
    ]


def test_link_reaches_the_next_note_on_the_same_string():
    a = note(0, 57, 3, 2, link="legato")  # A on the G string
    b = note(1, 59, 3, 4)
    other = note(1, 64, 1, 0)  # another string at the same time
    assert link_targets([a, b, other]) == {a.id: b}


def test_link_is_not_drawn_across_a_long_rest_or_to_the_same_pitch():
    a = note(0, 57, 3, 2, link="slide")
    far = note(3, 59, 3, 4)  # starts two beats after `a` ends
    assert link_targets([a, far]) == {}
    same = note(1, 57, 3, 2)
    assert link_targets([note(0, 57, 3, 2, link="legato"), same]) == {}


def test_unfretted_parts_refuse_techniques():
    with pytest.raises(ValidationError, match="奏法"):
        Track(
            name="Vox",
            instrument="vocals",
            tuning=[],
            notes=[Note(pitch=60, onset_sec=0, offset_sec=0.5, start_tick=0,
                        duration_tick=480, vibrato=True)],
        )


def test_bend_is_limited_to_two_whole_steps():
    with pytest.raises(ValidationError):
        note(0, 57, 3, 2, bend=5)


def test_musicxml_writes_hammer_on_pull_off_and_slide_by_string():
    p = project(
        guitar(
            note(0, 57, 3, 2, link="legato"),
            note(1, 59, 3, 4, link="legato"),
            note(2, 57, 3, 2, link="slide"),
            note(3, 62, 3, 7),
        )
    )
    a, b, c, d = xml_notes(p)
    assert a.find("notations/technical/hammer-on").attrib == {"type": "start", "number": "3"}
    assert a.findtext("notations/technical/hammer-on") == "H"
    # Drawn as a slur, as notation apps write a hammer-on.
    assert a.find("notations/slur").attrib == {"type": "start", "number": "3"}
    assert [x.get("type") for x in b.findall("notations/slur")] == ["stop", "start"]
    # b ends a's hammer-on and starts a pull-off down to c.
    assert b.find("notations/technical/hammer-on").get("type") == "stop"
    assert b.find("notations/technical/pull-off").get("type") == "start"
    assert c.find("notations/technical/pull-off").get("type") == "stop"
    assert c.find("notations/slide").attrib == {
        "type": "start",
        "number": "3",
        "line-type": "solid",
    }
    assert d.find("notations/slide").get("type") == "stop"


def test_musicxml_writes_bend_vibrato_palm_mute_and_dead_notes():
    p = project(
        guitar(
            note(0, 57, 3, 2, bend=2, vibrato=True),
            note(1, 40, 6, 0, palm_mute=True),
            note(2, 45, 5, 0, dead=True),
        )
    )
    bent, muted, dead = xml_notes(p)
    assert bent.findtext("notations/technical/bend/bend-alter") == "2"
    assert [w.get("type") for w in bent.iter("wavy-line")] == ["start", "stop"]
    assert muted.findtext("play/mute") == "palm"
    assert dead.findtext("notehead") == "x"
    # The standard staff shows the dead note's head too, without the TAB marks.
    root = ET.fromstring(musicxml(p))
    heads = [n.findtext("notehead") for n in root.iter("note") if n.findtext("staff") == "1"]
    assert heads.count("x") == 1


def test_a_tied_note_bends_on_its_first_piece_and_links_from_its_last():
    # Three beats from beat 3 crosses the bar line: two tied pieces.
    long = note(3, 57, 3, 2, length=3, bend=1, link="slide")
    after = note(6, 59, 3, 4)
    pieces = xml_notes(project(guitar(long, after)))
    assert pieces[0].find("notations/technical/bend") is not None
    assert pieces[0].find("notations/slide") is None
    assert pieces[1].find("notations/technical/bend") is None
    assert pieces[1].find("notations/slide").get("type") == "start"
    assert pieces[2].find("notations/slide").get("type") == "stop"


def test_unchanged_notes_write_the_same_musicxml_as_before():
    plain = project(guitar(note(0, 57, 3, 2), note(1, 59, 3, 4)))
    assert "hammer-on" not in musicxml(plain) and "slide" not in musicxml(plain)
    assert "<play>" not in musicxml(plain) and "wavy-line" not in musicxml(plain)


def test_ascii_tab_marks_techniques_and_explains_them():
    p = project(
        guitar(
            note(0, 57, 3, 2, link="legato"),
            note(0.5, 59, 3, 4, length=0.5),
            note(1, 57, 3, 2, bend=2, length=0.5),
            note(1.5, 57, 3, 2, link="slide", length=0.5),
            note(2, 62, 3, 7, vibrato=True, length=0.5),
            note(2.5, 40, 6, 0, palm_mute=True, length=0.5),
            note(3, 45, 5, 0, dead=True, length=0.5),
        )
    )
    tab = text.ascii_tab(p, p.tracks[0])
    lines = tab.splitlines()
    g = next(line for line in lines if line.startswith("G|"))
    assert "2h--4" in g and "2b4" in g and "2/--7~" in g
    assert "x" in next(line for line in lines if line.startswith("A|"))
    pm = next(line for line in lines if line.strip() == "PM")
    e_low = next(line for line in lines if line.startswith("E|"))
    # The PM mark sits over the muted note's column.
    assert pm.index("PM") == e_low.index("0")
    legend = next(line for line in lines if line.startswith("奏法："))
    for mark in ("ハンマリング", "スライド", "ベンド", "ビブラート", "ブラッシング", "ブリッジミュート"):
        assert mark in legend


def test_ascii_tab_without_techniques_has_no_legend():
    p = project(guitar(note(0, 57, 3, 2)))
    assert "奏法" not in text.ascii_tab(p, p.tracks[0])


def test_techniques_survive_refingering():
    free = note(0, 57, 3, 2, link="legato", vibrato=True, bend=1)
    free.locked = False
    track = guitar(free, note(1, 59, 3, 4))
    result = assign(track).notes[0]
    assert (result.link, result.vibrato, result.bend) == ("legato", True, 1)


def test_saved_projects_use_format_6_and_older_formats_still_open(tmp_path):
    p = project(guitar(note(0, 57, 3, 2, palm_mute=True)))
    assert p.schema_version == 6
    (tmp_path / "audio").mkdir()
    (tmp_path / "audio" / "original.wav").write_bytes(b"")
    legacy = json.loads(project(guitar(note(0, 57, 3, 2))).model_dump_json())
    legacy["schema_version"] = 5
    for n in legacy["tracks"][0]["notes"]:
        for field in ("link", "bend", "vibrato", "palm_mute", "dead"):
            del n[field]
    (tmp_path / "project.json").write_text(json.dumps(legacy))
    loaded = storage.parse_project(tmp_path, (tmp_path / "project.json").read_bytes())
    assert loaded.schema_version == 5 and not loaded.tracks[0].notes[0].has_technique
    saved = storage.save(tmp_path, loaded, loaded.revision)
    assert saved.schema_version == 6
    assert json.loads((tmp_path / "project.json").read_text())["schema_version"] == 6
