"""The fingering search gives exactly the earlier implementation's assignments and costs.

The references below are the search as it was before its inner loop was tightened
(hand-window costs computed once per window, the sounding frets' range once per state).
Ties between equal costs are resolved by the order states are reached, so the
comparison is exact, not merely equally good.
"""

import random

import pytest

from otoutsushi import fingering
from otoutsushi.fingering import (
    HOME,
    HOME_WEIGHT,
    OPEN_CHORD,
    OPEN_HIGH,
    OPEN_LOW,
    OPEN_POSITION,
    SHIFT,
    SHIFT_PER_FRET,
    SPAN,
    STRETCH,
    STRING_CHANGE,
    TONIC_WEIGHT,
    UNRESOLVED,
    _anchors,
    _index_range,
    assign,
    candidates,
    overlaps,
)
from otoutsushi.model import Note, Track, TUNINGS


def _reference_position(window, fret: int, held: list[int]):
    """Cost of fretting `fret` from the hand's current `window` (lowest, highest fret used).

    Returns the cost and the window afterwards, or None when sounding notes cannot be held.
    """
    frets = held + [fret]
    if max(frets) - min(frets) > SPAN + 2:
        return None
    if window is None:
        return 0.0, (min(frets), max(frets))
    low, high = min(window[0], fret), max(window[1], fret)
    if high - low <= SPAN:
        return 0.0, (low, high)
    if high - low == SPAN + 1:
        return STRETCH, (low, high)
    # The index finger was somewhere in [high - SPAN, low]; move it the least distance.
    distance = max(fret - (window[0] + SPAN), (window[1] - SPAN) - fret)
    return SHIFT + SHIFT_PER_FRET * distance, (min(frets), max(frets))


def _reference_search(
    track: Track, ordered: list[Note], width: int, acoustic
) -> tuple[list, float]:
    """Assignments in `ordered` order and the cost of the best path."""
    fixed_strings = {s: [] for s in range(1, len(track.tuning) + 1)}
    fixed_frets = {}
    for note in ordered:
        if not note.locked:
            continue
        if (note.string, note.fret) not in candidates(note, track):
            raise ValueError(
                "固定した運指と音高が一致しません。候補を選び直すか固定を解除してください"
            )
        start, end = note.start_tick, note.start_tick + note.duration_tick
        intervals = fixed_strings[note.string]
        if intervals and intervals[-1][1] > start:
            raise ValueError("固定した音が同じ弦で重なっています。音価・運指を修正してください")
        intervals.append((start, end))
        if note.fret:
            # Merge equal-fret reservations across strings so overlap queries stay
            # logarithmic even when a long note spans many fixed notes.
            intervals = fixed_frets.setdefault(note.fret, [])
            if intervals and intervals[-1][1] >= start:
                intervals[-1] = (intervals[-1][0], max(end, intervals[-1][1]))
            else:
                intervals.append((start, end))
    anchors = _anchors(track, ordered)
    home = HOME if track.instrument == "guitar" else 0

    def placement(hand) -> float:
        low, high = _index_range(hand)
        cost = HOME_WEIGHT * max(0, low - home, home - high) if home else 0.0
        if anchors:
            cost += TONIC_WEIGHT * min(max(0, low - max(1, a), max(1, a) - high) for a in anchors)
        return cost

    def settle(state):
        # A chord's hand position is judged once its shape is complete. An open chord
        # belongs to the open position whatever the key or the line around it.
        cost, window, last_string, active, choices, (fretted, opened) = state
        # Only fretted notes place the hand; before the first one there is no window.
        if fretted and not (
            opened and fretted + opened >= OPEN_CHORD and window[0] <= OPEN_POSITION
        ):
            cost += fretted * placement(window)
        return cost, window, last_string, active, choices, (0, 0)

    # cost, hand window, last string, active (end, string, fret), assignments, and the
    # current attack's counts of fretted notes and open strings.
    # Fixed notes are already reserved over their full duration, including future
    # onsets. Only automatic assignments enter the active beam state.
    beam = [(0.0, None, 0, (), None, (0, 0))]
    tick = None
    for note in ordered:
        if note.start_tick != tick:
            beam = [settle(state) for state in beam]
            tick = note.start_tick
        if note.locked:
            options = [(note.string, note.fret)]
        else:
            start, end = note.start_tick, note.start_tick + note.duration_tick
            reserved = {s for s, spans in fixed_strings.items() if overlaps(spans, start, end)}
            frets = [f for f, spans in fixed_frets.items() if overlaps(spans, start, end)]
            options = [
                (s, f)
                for s, f in candidates(note, track)
                if s not in reserved and (not f or all(abs(f - fixed) <= 5 for fixed in frets))
            ]
        lowest_fret = min((f for _, f in options), default=0)
        heard = {option: acoustic(note, *option) for option in options} if acoustic else {}
        expanded = {}

        def keep(state):
            # States that agree on everything the future depends on differ only in cost.
            key = state[1:4] + state[5:]
            if key not in expanded or state[0] < expanded[key][0]:
                expanded[key] = state

        for cost, window, last_string, active, choices, (fretted, opened) in beam:
            active = tuple(a for a in active if a[0] > note.start_tick)
            occupied = {a[1] for a in active}
            held = [a[2] for a in active if a[2] > 0]
            for string, fret in options:
                if string in occupied:
                    continue
                if fret:
                    moved = _reference_position(window, fret, held)
                    if moved is None:
                        continue
                    penalty, hand = moved
                    group = (fretted + 1, opened)
                else:
                    hand = window
                    penalty = OPEN_HIGH if window and window[0] > OPEN_POSITION else OPEN_LOW
                    group = (fretted, opened + 1)
                if track.instrument == "bass" and not note.locked and fret > lowest_fret:
                    # Prefer a small hand shift to a high fret on a lower string,
                    # but keep the cost below dropping a note when no alternative fits.
                    penalty += min(40, max(0, fret - 12) * 5)
                if last_string:
                    penalty += abs(string - last_string) * STRING_CHANGE
                penalty += heard.get((string, fret), 0.0)
                keep(
                    (
                        cost + penalty,
                        hand,
                        string,
                        active
                        if note.locked
                        else tuple(
                            sorted(active + ((note.start_tick + note.duration_tick, string, fret),))
                        ),
                        ((string, fret), choices),
                        group,
                    )
                )
            # A user's fixed assignment is a constraint, never a discardable candidate.
            if not note.locked:
                keep(
                    (
                        cost + UNRESOLVED,
                        window,
                        last_string,
                        active,
                        (None, choices),
                        (fretted, opened),
                    )
                )
        beam = sorted(expanded.values(), key=lambda b: b[0])[:width]
    beam = sorted((settle(state) for state in beam), key=lambda b: b[0])
    choices = []
    if beam:
        link = beam[0][4]
        while link is not None:
            choice, link = link
            choices.append(choice)
    return list(reversed(choices)), beam[0][0] if beam else 0.0


def _track(r: random.Random, instrument: str, count: int) -> Track:
    tuning = r.choice(
        {
            "guitar": [TUNINGS["guitar"], [62, 57, 53, 48, 43, 38]],
            "bass": [TUNINGS["bass"], [43, 38, 33, 28, 23]],
        }[instrument]
    )
    capo = r.choice([0, 0, 2, 5])
    track = Track(
        name="t", instrument=instrument, tuning=tuning, capo=capo, max_fret=r.choice([24, 22, 15])
    )
    low, high = min(tuning) + capo - 2, max(tuning) + capo + 20
    notes, tick, strings_end = [], 0, {}
    for i in range(count):
        tick += r.choice([0, 0, 20, 120, 240, 480, 960])
        duration = r.choice([20, 120, 240, 480, 960, 3840])
        pitch = r.randrange(low, high)
        n = Note(
            id=f"n{i}",
            pitch=pitch,
            onset_sec=tick / 960,
            offset_sec=(tick + duration) / 960,
            start_tick=tick,
            duration_tick=duration,
        )
        options = candidates(n, track)
        free = [(s, f) for s, f in options if strings_end.get(s, 0) <= tick]
        if free and r.random() < 0.15:
            n.string, n.fret = r.choice(free)
            n.locked = True
            strings_end[n.string] = tick + duration
        elif options and r.random() < 0.3:
            # Unlocked notes may carry any earlier assignment; the search ignores it.
            n.string, n.fret = r.choice(options)
        notes.append(n)
    track.notes = notes
    return track


def _acoustic(r: random.Random, track: Track):
    measured = {n.id: r.uniform(-17, -10) for n in track.notes if r.random() < 0.7}

    def acoustic(note, string, fret):
        if note.id not in measured:
            return 0.0
        return 4.0 * min(2.0, abs(measured[note.id] + 14 - string * 0.3 - fret / 6))

    return acoustic, measured


@pytest.mark.parametrize("instrument", ["guitar", "bass"])
def test_search_matches_the_reference_exactly(instrument):
    for trial in range(60):
        r = random.Random(trial)
        track = _track(r, instrument, r.choice([1, 5, 40, 150]))
        ordered = sorted(track.notes, key=lambda n: (n.start_tick, n.pitch, n.id))
        acoustic = _acoustic(r, track)[0] if r.random() < 0.5 else None
        width = r.choice([1, 3, 40])
        try:
            expected = _reference_search(track, ordered, width, acoustic)
        except ValueError as exc:
            with pytest.raises(ValueError, match=str(exc)):
                fingering._search(track, ordered, width, acoustic)
            continue
        assert fingering._search(track, ordered, width, acoustic) == expected


@pytest.mark.parametrize("instrument", ["guitar", "bass"])
def test_assign_matches_the_reference_search(instrument, monkeypatch):
    for trial in range(30):
        r = random.Random(1000 + trial)
        track = _track(r, instrument, r.choice([10, 120]))
        evidence = _acoustic(r, track)[1] if r.random() < 0.6 else None
        try:
            result = assign(track, evidence=evidence).model_dump()
        except ValueError:
            continue
        with monkeypatch.context() as patch:
            patch.setattr(fingering, "_search", _reference_search)
            assert assign(track, evidence=evidence).model_dump() == result


@pytest.mark.parametrize("instrument", ["guitar", "bass"])
def test_assign_in_place_matches_the_copy(instrument):
    for trial in range(40):
        r = random.Random(2000 + trial)
        track = _track(r, instrument, r.choice([10, 120]))
        for note in track.notes:
            if r.random() < 0.3:
                note.warning = r.choice(["倍音の可能性 / 運指未解決：x", "運指未解決：y", "z"])
        evidence = _acoustic(r, track)[1] if r.random() < 0.6 else None
        before = track.model_dump()
        try:
            expected = assign(track, evidence=evidence).model_dump()
        except ValueError as exc:
            # A failed search leaves the caller's notes as they were.
            with pytest.raises(ValueError, match=str(exc)):
                assign(track, evidence=evidence, copy=False)
            assert track.model_dump() == before
            continue
        assert track.model_dump() == before
        result = assign(track, evidence=evidence, copy=False)
        assert result is track
        assert result.model_dump() == expected
    # A fixed note that cannot sound its pitch fails the search before anything is set.
    track = _track(random.Random(1), instrument, 30)
    locked = track.notes[-1]
    locked.string, locked.fret, locked.locked = 1, 0, True
    locked.pitch = track.tuning[0] + track.capo + 1
    before = track.model_dump()
    with pytest.raises(ValueError, match="固定した運指"):
        assign(track, copy=False)
    assert track.model_dump() == before
