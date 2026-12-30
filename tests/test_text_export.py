import pytest

from otoutsushi import text
from otoutsushi.fingering import assign
from otoutsushi.model import TUNINGS, Chord, LyricLine, LyricWord, Note, Project, Section, Track
from otoutsushi.worker import export_content

# 120 BPM, 4/4 from 0 s: a bar is two seconds and 1920 ticks.


def chord(bar, root, quality="", beat=0):
    tick = bar * 1920 + beat * 480
    return Chord(tick=tick, onset_sec=tick / 960, root=root, quality=quality)


def project(**fields):
    return Project(title="Song", duration_sec=16, **fields)


def test_chords_sit_over_the_words_they_change_on():
    line = LyricLine(
        start_sec=0,
        end_sec=4,
        text="hello brave world",
        words=[
            LyricWord(start_sec=0, end_sec=1, text="hello"),
            LyricWord(start_sec=1, end_sec=2.5, text=" brave"),
            LyricWord(start_sec=2.5, end_sec=4, text=" world"),
        ],
    )
    p = project(chords=[chord(0, 7), chord(1, 4, "m", beat=1)], lyrics=[line])

    sheet = text.chord_sheet(p).splitlines()
    i = sheet.index("hello brave world")

    # Em changes at 2.5 s, on "world".
    assert sheet[i - 1] == "G           Em"


def test_without_word_times_chords_are_placed_by_time():
    line = LyricLine(start_sec=0, end_sec=4, text="abcdefgh")
    p = project(chords=[chord(0, 0), chord(1, 7)], lyrics=[line])

    sheet = text.chord_sheet(p).splitlines()
    i = sheet.index("abcdefgh")

    assert sheet[i - 1] == "C   G"


def test_wide_characters_take_two_columns():
    line = LyricLine(
        start_sec=0,
        end_sec=4,
        text="あいうえお",
        words=[
            LyricWord(start_sec=0, end_sec=2, text="あい"),
            LyricWord(start_sec=2, end_sec=4, text="うえお"),
        ],
    )
    p = project(chords=[chord(0, 0), chord(1, 9, "m")], lyrics=[line])

    sheet = text.chord_sheet(p).splitlines()

    assert sheet[sheet.index("あいうえお") - 1] == "C   Am"


def test_sections_head_their_bars_and_instrumental_bars_form_a_chart():
    p = project(
        chords=[chord(0, 0), chord(1, 5), chord(2, 7), chord(3, 0), chord(4, 9, "m")],
        sections=[
            Section(start_sec=0, label="イントロ"),
            Section(start_sec=8, label="Aメロ"),
        ],
        lyrics=[LyricLine(start_sec=8, end_sec=10, text="歌")],
    )

    sheet = text.chord_sheet(p).splitlines()

    assert sheet[0] == "Song"
    assert "調号：調号なし" in sheet[1] and "120 BPM" in sheet[1]
    intro = sheet.index("[イントロ]")
    assert sheet[intro + 1] == "| C      | F      | G      | C      |"
    verse = sheet.index("[Aメロ]")
    assert sheet[verse + 1 : verse + 3] == ["Am", "歌"]
    # The held chord is named again where the next bars start.
    # The 16-second song ends with bar 8; no empty bar starts where it ends.
    assert sheet[verse + 3] == "| Am     | Am     |"


def test_shape_offset_and_key_spellings_follow_the_app():
    p = project(chords=[chord(0, 10), chord(1, 3)], key_fifths=-2)

    assert "| B♭     | E♭" in text.chord_sheet(p)
    # Capo 3: the shapes played are G and C.
    capo = text.chord_sheet(p, offset=3, caption="ギター：カポ3")
    assert "| G      | C" in capo
    assert "ギター：カポ3" in capo.splitlines()[1]


@pytest.mark.parametrize(
    ("fifths", "roots", "expected"),
    [
        # C major / A minor: the "royal road" progression F G Em Am.
        (0, [(5, "maj7"), (7, "7"), (4, "m7"), (9, "m")], ["IVmaj7", "V7", "IIIm7", "VIm"]),
        # The same progression in G (one sharp) reads the same.
        (1, [(0, "maj7"), (2, "7"), (11, "m7"), (4, "m")], ["IVmaj7", "V7", "IIIm7", "VIm"]),
        # B♭ (two flats): borrowed chords take flats.
        (-2, [(10, ""), (8, ""), (6, ""), (3, "m")], ["I", "♭VII", "♭VI", "IVm"]),
    ],
)
def test_degrees_name_chords_from_the_key_signature(fifths, roots, expected):
    p = project(chords=[chord(i, r, q) for i, (r, q) in enumerate(roots)], key_fifths=fifths)

    assert [text.degree_name(c, fifths) for c in p.chords] == expected
    sheet = text.chord_sheet(p, degree=True, caption="度数で表記（I = C）")
    assert "| " + " | ".join(name.ljust(6) for name in expected).rstrip() in sheet
    assert "度数で表記" in sheet.splitlines()[1]


def test_a_song_with_nothing_to_show_says_so():
    assert "コードと歌詞がありません" in text.chord_sheet(project())


def test_lrc_lists_lines_with_their_start_times():
    p = project(
        lyrics=[
            LyricLine(start_sec=61.234, end_sec=63, text="second  line"),
            LyricLine(start_sec=1.5, end_sec=3, text="first"),
            LyricLine(start_sec=5, end_sec=6, text="  "),
        ]
    )

    assert text.lrc(p).splitlines() == [
        "[ti:Song]",
        "[length:00:16]",
        "[00:01.50]first",
        "[01:01.23]second line",
    ]


def test_lrc_needs_lyrics():
    with pytest.raises(ValueError, match="歌詞"):
        text.lrc(project())


def guitar(notes):
    return assign(Track(name="Guitar", instrument="guitar", tuning=TUNINGS["guitar"], notes=notes))


def note(pitch, tick, string=None, fret=None):
    return Note(
        pitch=pitch,
        onset_sec=tick / 960,
        offset_sec=(tick + 240) / 960,
        start_tick=tick,
        duration_tick=240,
        string=string,
        fret=fret,
        locked=string is not None,
    )


def test_tab_writes_frets_on_their_strings_and_columns():
    track = guitar([note(64, 0, 1, 0), note(57, 480, 3, 2), note(45, 1920, 5, 0)])
    p = project(tracks=[track], chords=[chord(0, 9, "m"), chord(1, 4)])

    lines = text.ascii_tab(p, track).splitlines()
    strings = [ln for ln in lines if "|" in ln]

    assert lines[0] == "Song"
    assert "E A D G B E" in lines[1]
    # Every note is on an eighth: eight columns of two characters a bar.
    assert strings[0].startswith("e|0---------------|--")
    assert strings[2].startswith("G|----2-----------|--")
    assert strings[4].startswith("A|----------------|0-")
    assert any(ln.startswith("  Am") for ln in lines)
    assert any(ln.startswith("  1 ") for ln in lines)


def test_tab_uses_sixteenths_and_wide_cells_when_needed():
    track = guitar([note(64, 120, 1, 0), note(76, 480, 1, 12)])
    p = project(tracks=[track])

    strings = [ln for ln in text.ascii_tab(p, track).splitlines() if "|" in ln]

    assert strings[0].startswith("e|---0--------12----")


def test_tab_notes_unresolved_frets_and_refuses_unfretted_parts():
    track = guitar([note(64, 0, 1, 0)])
    track.notes.append(note(30, 480))  # below the guitar's range: no string
    p = project(tracks=[track])

    assert "未確定の音（1個）" in text.ascii_tab(p, track)
    vocals = Track(name="Vocals", instrument="vocals", tuning=[], notes=[])
    with pytest.raises(ValueError, match="ギターまたはベース"):
        text.ascii_tab(p, vocals)


def test_worker_validates_the_export_request():
    track = guitar([note(64, 0, 1, 0)])
    p = project(tracks=[track], lyrics=[LyricLine(start_sec=0, end_sec=1, text="la")])

    assert export_content(p, {"format": "tab", "track": track.id}).startswith(b"Song\n")
    assert b"[00:00.00]la" in export_content(p, {"format": "lrc"})
    assert export_content(p, {"format": "chords", "offset": 2, "caption": "x"})
    assert export_content(p, {"format": "chords", "degree": True})
    for bad in (
        {"format": "chords", "degree": "yes"},
        {"format": "tab", "track": "missing"},
        {"format": "chords", "offset": "2"},
        {"format": "chords", "caption": 3},
        {"format": "pdf"},
    ):
        with pytest.raises(ValueError):
            export_content(p, bad)


def test_chordpro_puts_chords_in_the_words_and_sections_in_comments():
    line = LyricLine(
        start_sec=8,
        end_sec=12,
        text="hello [x] world",
        words=[
            LyricWord(start_sec=8, end_sec=10, text="hello [x]"),
            LyricWord(start_sec=10, end_sec=12, text=" world"),
        ],
    )
    p = project(
        key_fifths=-1,
        chords=[chord(0, 0), chord(1, 10), chord(4, 5), chord(5, 2, "m7")],
        sections=[Section(start_sec=0, label="イントロ"), Section(start_sec=8, label="Aメロ")],
        lyrics=[line],
    )
    p.title = "My {Song}"

    out = text.chordpro(p).splitlines()

    assert out[:4] == ["{title: My (Song)}", "{key: F}", "{tempo: 120}", "{time: 4/4}"]
    intro = out.index("{comment: イントロ}")
    # Letters with ASCII accidentals, as ChordPro readers parse them.
    assert out[intro + 1] == "| [C] | [Bb] | [Bb] | [Bb] |"
    verse = out.index("{comment: Aメロ}")
    # Brackets in the words are not read as chords.
    assert out[verse + 1] == "[F]hello (x) [Dm7]world"
    assert out[verse + 2] == "| [Dm7] |"


def test_chordpro_names_capoed_shapes_with_the_capo_and_the_minor_key():
    p = project(
        chords=[chord(0, 4, "m"), chord(1, 11)],
        key_fifths=1,
        analysis={"key_estimate_fifths": 1, "key_estimate": "Eマイナー"},
    )

    plain = text.chordpro(p)
    assert "{key: Em}" in plain and "{capo" not in plain
    assert "| [Em] | [B] |" in plain
    # Capo 2: the shapes played are Dm and A.
    capo = text.chordpro(p, offset=2, capo=2, caption="ギター：カポ2")
    assert "{capo: 2}" in capo and "{comment: ギター：カポ2}" in capo
    assert "| [Dm] | [A] |" in capo
    # The estimate for another signature does not name this one.
    p.key_fifths = 2
    assert "{key: D}" in text.chordpro(p)


def drums(notes):
    return Track(name="Drums", instrument="drums", tuning=[], notes=notes)


def hit(pitch, tick):
    return Note(
        pitch=pitch,
        onset_sec=tick / 960,
        offset_sec=(tick + 120) / 960,
        start_tick=tick,
        duration_tick=120,
    )


def test_drum_tab_marks_hits_on_their_lines():
    track = drums(
        [hit(42, t) for t in range(0, 1920, 240)]
        + [hit(36, 0), hit(38, 480), hit(36, 960), hit(38, 1440)]
    )
    p = project(tracks=[track])

    lines = text.drum_tab(p, track).splitlines()

    assert lines[0] == "Song"
    assert "8分音符が1文字" in lines[1]
    rows = [ln for ln in lines if "|" in ln]
    assert rows[0].startswith("HH|xxxxxxxx|")
    assert rows[1].startswith("SD|--o---o-|")
    assert rows[2].startswith("BD|o---o---|")
    assert len(rows) == 3


def test_drum_tab_uses_sixteenths_and_refuses_other_parts():
    track = drums([hit(36, 0), hit(38, 120)])
    p = project(tracks=[track])

    rows = [ln for ln in text.drum_tab(p, track).splitlines() if "|" in ln]
    assert rows[1].startswith("SD|-o--------------|")
    assert "（書き出す音符がありません）" in text.drum_tab(p, drums([]))
    with pytest.raises(ValueError, match="ドラム"):
        text.drum_tab(p, guitar([]))


def test_worker_writes_chordpro_and_drum_tab():
    kit = drums([hit(36, 0)])
    p = project(tracks=[kit], chords=[chord(0, 7)])

    assert export_content(p, {"format": "tab", "track": kit.id}).startswith(b"Song\nDrums")
    assert b"{capo: 3}" in export_content(p, {"format": "chordpro", "offset": 3, "capo": 3})
    for bad in (
        {"format": "chordpro", "capo": "3"},
        {"format": "chordpro", "capo": 13},
        {"format": "chordpro", "offset": 99},
        {"format": "chordpro", "caption": ["x"]},
    ):
        with pytest.raises(ValueError):
            export_content(p, bad)


@pytest.mark.parametrize(
    "fifths, semitones, expected",
    [(0, 0, 0), (0, 2, 2), (0, 1, -5), (-1, 2, 1), (3, -3, 6), (0, -12, 0), (2, 12, 2)],
)
def test_a_transposed_signature_keeps_to_six_sharps_or_five_flats(fifths, semitones, expected):
    assert text.transposed_fifths(fifths, semitones) == expected


def test_chordpro_in_the_playback_key_names_its_key_and_chords():
    p = project(
        chords=[chord(0, 4, "m"), chord(1, 11)],
        key_fifths=1,
        analysis={"key_estimate_fifths": 1, "key_estimate": "Eマイナー"},
    )
    # Two semitones up, as the app sends it: the offset includes the transposition.
    up = text.chordpro(p, offset=-2, transpose=2)
    assert "{key: F#m}" in up and "{capo" not in up
    assert "| [F#m] | [C#] |" in up
    # A major key a fourth up: G becomes C.
    p.analysis = {}
    assert "{key: C}" in text.chordpro(p, offset=-5, transpose=5)
    # Shapes with a capo in the new key: capo 2 and two up leave the shapes of the song.
    capo = text.chordpro(p, offset=0, capo=2, transpose=2)
    assert "{key: A}" in capo and "{capo: 2}" in capo
    assert "| [Em] | [B] |" in capo
    assert b"{key: A}" in export_content(p, {"format": "chordpro", "offset": -2, "transpose": 2})
    for bad in ({"transpose": "2"}, {"transpose": 13}, {"transpose": 1.0}):
        with pytest.raises(ValueError):
            export_content(p, {"format": "chordpro", **bad})
