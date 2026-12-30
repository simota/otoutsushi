import random

import pytest

from otoutsushi.fingering import assign, candidates, tonic, validate_assignments
from otoutsushi.model import Track, TUNINGS
from otoutsushi.strings import ACOUSTIC_LOG2, OPEN_LOG2
from tests.test_score import note


def guitar(notes):
    return Track(name="Guitar", instrument="guitar", tuning=TUNINGS["guitar"], notes=notes)


@pytest.mark.parametrize("pitch,capo", [(23, 0), (40, 2), (100, 0)])
def test_unplayable_notes_with_acoustic_evidence_remain_editable(pitch, capo):
    track = guitar([note(pitch), note(64, 480)])
    track.capo = capo
    before = track.model_dump()
    evidence = {n.id: -14.0 for n in track.notes}

    result = assign(track, evidence=evidence)

    assert result.notes[0].string is None and result.notes[0].fret is None
    assert "運指未解決" in result.notes[0].warning
    assert result.notes[0].pitch == pitch
    assert result.notes[1].string is not None
    assert track.model_dump() == before
    validate_assignments(result)


@pytest.mark.parametrize(
    "tuning,capo,pitch_offset",
    [(TUNINGS["bass"], 0, 0), ([43, 38, 33, 28, 23], 2, 2)],
)
def test_bass_phrase_avoids_high_frets_on_lower_strings_when_a_lower_position_exists(
    tuning, capo, pitch_offset
):
    pitches = [pitch + pitch_offset for pitch in (57, 48, 45, 48)]
    track = Track(
        name="Bass",
        instrument="bass",
        tuning=tuning,
        capo=capo,
        notes=[note(pitch, tick * 480) for tick, pitch in enumerate(pitches)],
    )
    result = assign(track)

    assert (result.notes[0].string, result.notes[0].fret) == (1, 14)
    for original, assigned in zip(track.notes, result.notes):
        assert (assigned.pitch, assigned.start_tick, assigned.duration_tick) == (
            original.pitch,
            original.start_tick,
            original.duration_tick,
        )
        if min(fret for _, fret in candidates(assigned, track)) <= 12:
            assert assigned.fret <= 12
    validate_assignments(result)


def test_bass_high_notes_stay_assigned_when_no_lower_position_exists():
    track = Track(
        name="Bass",
        instrument="bass",
        tuning=TUNINGS["bass"],
        notes=[note(60), note(62, 480)],
    )
    result = assign(track)

    assert [(n.string, n.fret) for n in result.notes] == [(1, 17), (1, 19)]
    validate_assignments(result)


@pytest.mark.parametrize("instrument,pitch,low", [("guitar", 47, 40), ("bass", 35, 28)])
def test_a_fixed_note_survives_an_unassignable_simultaneous_note(instrument, pitch, low):
    tuning = TUNINGS[instrument]
    track = Track(
        name=instrument,
        instrument=instrument,
        tuning=tuning,
        notes=[
            note(pitch, string=len(tuning), fret=7, locked=True),
            note(low),
        ],
    )
    before = track.model_dump()
    result = assign(track)
    fixed, unresolved = result.notes
    assert fixed.model_dump() == track.notes[0].model_dump()
    assert unresolved.string is None and "運指未解決" in unresolved.warning
    assert unresolved.pitch == low
    assert track.model_dump() == before
    validate_assignments(result)


@pytest.mark.parametrize("width", [1, 40])
@pytest.mark.parametrize("fixed_tick", [0, 480])
def test_an_earlier_sustain_leaves_a_later_fixed_string_available(width, fixed_tick):
    track = guitar([note(69, 0, 960), note(64, fixed_tick, string=1, fret=0, locked=True)])
    result = assign(track, width=width)
    assert (result.notes[0].string, result.notes[0].fret) == (2, 10)
    assert result.notes[1].model_dump() == track.notes[1].model_dump()
    validate_assignments(result)


@pytest.mark.parametrize("width", [1, 40])
def test_automatic_positions_account_for_a_later_fixed_fret(width):
    track = guitar([note(57, 0, 960), note(64, 480, string=4, fret=14, locked=True)])
    result = assign(track, width=width)
    assert (result.notes[0].string, result.notes[0].fret) == (5, 12)
    assert result.notes[1].model_dump() == track.notes[1].model_dump()
    validate_assignments(result)


@pytest.mark.parametrize("duration,expected_string", [(480, 6), (500, None)])
def test_a_reserved_string_is_free_exactly_at_the_duration_boundary(duration, expected_string):
    track = guitar([note(40, 0, duration), note(47, 480, string=6, fret=7, locked=True)])
    result = assign(track, width=1)
    assert result.notes[0].string == expected_string
    assert result.notes[1].model_dump() == track.notes[1].model_dump()
    validate_assignments(result)


def test_explicit_fixed_positions_can_override_automatic_hand_span_without_losing_open_strings():
    track = guitar(
        [
            note(69, string=1, fret=5, locked=True),
            note(59, string=5, fret=14, locked=True),
            note(55),
        ]
    )
    result = assign(track)
    assert [n.model_dump() for n in result.notes[:2]] == [n.model_dump() for n in track.notes[:2]]
    assert (result.notes[2].string, result.notes[2].fret) == (3, 0)
    validate_assignments(result)


@pytest.mark.parametrize(
    "notes",
    [
        [note(40, string=6, fret=1, locked=True)],
        [note(40, locked=True)],
        [
            note(40, 0, 960, string=6, fret=0, locked=True),
            note(47, 480, string=6, fret=7, locked=True),
        ],
    ],
)
def test_invalid_fixed_assignments_are_rejected_without_changing_the_input(notes):
    track = guitar(notes)
    before = track.model_dump()
    with pytest.raises(ValueError, match="固定"):
        assign(track)
    assert track.model_dump() == before


def test_consecutive_fixed_notes_can_reuse_the_same_string():
    track = guitar(
        [
            note(40, string=6, fret=0, locked=True),
            note(47, 480, string=6, fret=7, locked=True),
        ]
    )
    result = assign(track)
    assert result.model_dump() == track.model_dump()
    validate_assignments(result)


def test_fixed_constraints_hold_across_varied_tunings_durations_and_note_order():
    rng = random.Random(1749)
    for instrument in ("guitar", "bass"):
        for _ in range(10):
            tuning = [p - 2 for p in TUNINGS[instrument]]
            notes, ends = [], {}
            for index in range(40):
                tick = index * 120
                duration = rng.choice([120, 240, 960])
                string = rng.randrange(1, len(tuning) + 1)
                fret = rng.randrange(20)
                if rng.random() < 0.4 and ends.get(string, 0) <= tick:
                    notes.append(
                        note(
                            tuning[string - 1] + 2 + fret,
                            tick,
                            duration,
                            string=string,
                            fret=fret,
                            locked=True,
                        )
                    )
                    ends[string] = tick + duration
                else:
                    notes.append(note(rng.randrange(min(tuning), 81), tick, duration))
            rng.shuffle(notes)
            track = Track(
                name=instrument, instrument=instrument, tuning=tuning, capo=2, notes=notes
            )
            before = track.model_dump()
            result = assign(track, width=1)
            assert [n.id for n in result.notes] == [n.id for n in notes]
            for original, actual in zip(notes, result.notes):
                if original.locked:
                    assert actual.model_dump() == original.model_dump()
                assert (actual.pitch, actual.start_tick, actual.duration_tick) == (
                    original.pitch,
                    original.start_tick,
                    original.duration_tick,
                )
                if actual.fret and not actual.locked:
                    for fixed in notes:
                        if (
                            fixed.locked
                            and fixed.fret
                            and fixed.start_tick < actual.start_tick + actual.duration_tick
                            and actual.start_tick < fixed.start_tick + fixed.duration_tick
                        ):
                            assert abs(actual.fret - fixed.fret) <= 5
            assert track.model_dump() == before
            validate_assignments(result)


def test_a_line_without_open_strings_stays_in_one_middle_position():
    # B minor pentatonic up and down: every note also exists in the open position.
    line = [47, 50, 52, 54, 57, 59, 62, 64, 66, 69, 71, 74]
    result = assign(guitar([note(p, i * 240, 240) for i, p in enumerate(line + line[::-1])]))
    assert {n.fret for n in result.notes} == {7, 9, 10}
    validate_assignments(result)


@pytest.mark.parametrize(
    "pitches,frets",
    [
        ([48, 52, 55, 60, 64], [3, 2, 0, 1, 0]),  # C
        ([43, 47, 50, 55, 59, 67], [3, 2, 0, 0, 0, 3]),  # G
        ([50, 57, 62, 66], [0, 2, 3, 2]),  # D
        ([45, 52, 57, 60, 64], [0, 2, 2, 1, 0]),  # Am
        ([41, 48, 53, 57, 60, 65], [1, 3, 3, 2, 1, 1]),  # F barre
    ],
)
def test_open_chords_keep_their_shape_whatever_the_key(pitches, frets):
    result = assign(guitar([note(p, 0, 960) for p in pitches]))
    assert [n.fret for n in sorted(result.notes, key=lambda n: n.pitch)] == frets
    validate_assignments(result)


def test_the_tonic_is_the_best_matching_key():
    d_minor = [62, 64, 65, 67, 69, 70, 72, 74, 62, 65, 69, 62]
    assert tonic([note(p, i * 480, 480) for i, p in enumerate(d_minor)]) == 2
    assert tonic([]) is None


def test_measured_inharmonicity_moves_notes_to_the_string_they_were_played_on():
    # An open-position phrase that also fits frets 4-7; only the sound tells which.
    pitches = [69, 64, 59, 57] * 3
    played = {69: (1, 5), 64: (1, 0), 59: (2, 0), 57: (3, 2)}
    notes = [note(p, i * 480, 480) for i, p in enumerate(pitches)]
    track = guitar(notes)
    evidence = {n.id: OPEN_LOG2[played[n.pitch][0] - 1] + played[n.pitch][1] / 6 for n in notes}
    assert [(n.string, n.fret) for n in assign(track).notes][:4] == [(1, 5), (2, 5), (3, 4), (4, 7)]
    heard = assign(track, evidence=evidence)
    assert [(n.string, n.fret) for n in heard.notes] == [played[p] for p in pitches]
    validate_assignments(heard)
    # A measurement belongs to the detected attack; edited notes are fingered without it.
    edited = track.model_copy(deep=True)
    for n in edited.notes:
        n.pitch += 1
    assert assign(edited, evidence=evidence).model_dump() == assign(edited).model_dump()


def test_a_wound_g_string_is_recognised_from_the_parts_own_notes():
    # An acoustic set's wound G is far less inharmonic than a plain G, so under
    # electric-set physics its notes would look like B-string notes.
    pitches = [62, 60, 59, 57, 55] * 3
    played = {62: (3, 7), 60: (3, 5), 59: (3, 4), 57: (4, 7), 55: (4, 5)}
    opens = {3: ACOUSTIC_LOG2[2], 4: ACOUSTIC_LOG2[3]}
    notes = [note(p, i * 480, 480) for i, p in enumerate(pitches)]
    evidence = {n.id: opens[played[n.pitch][0]] + played[n.pitch][1] / 6 for n in notes}
    heard = assign(guitar(notes), evidence=evidence)
    assert [(n.string, n.fret) for n in heard.notes] == [played[p] for p in pitches]
    validate_assignments(heard)


def test_an_unresolved_fingering_keeps_the_other_reasons_to_review_a_note():
    overtone = "倍音の可能性：原音と比較し、不要なら削除してください"
    # Both E1s cannot be on the open fourth string at once: one stays unresolved.
    track = Track(
        name="Bass",
        instrument="bass",
        tuning=TUNINGS["bass"],
        notes=[note(28, warning=overtone), note(28, warning=overtone)],
    )

    result = assign(track)

    warnings = sorted(n.warning for n in result.notes)
    assert warnings[0] == overtone
    assert warnings[1].startswith(overtone + " / 運指未解決")
    # Once the duplicate goes, the fingering resolves and the overtone warning remains.
    result.notes = [n for n in result.notes if n.string is not None]
    again = assign(result)
    assert [n.warning for n in again.notes] == [overtone]
    unresolved = next(n for n in assign(track).notes if n.string is None)
    unresolved.pitch = 40
    resolved = assign(Track(**{**track.model_dump(), "notes": [unresolved]}))
    assert resolved.notes[0].warning == overtone
