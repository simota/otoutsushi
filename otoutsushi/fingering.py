"""Phrase-wide beam search over a moving hand position; sustained notes reserve their strings."""

from bisect import bisect_left
from statistics import median

from .model import UNFRETTED, Note, Track

# Four fingers cover four frets. A fifth fret is a stretch; anything wider moves the hand.
SPAN = 3
# Moving the hand is an event: players stay in a position and reach within it.
SHIFT = 2.0
SHIFT_PER_FRET = 0.3
STRETCH = 1.0
# Open strings belong to the open position; higher up they are a deliberate choice.
OPEN_POSITION = 4
OPEN_HIGH = 1.5
OPEN_LOW = -1.0
# Strings sounding together, at least one open, that make an open chord.
OPEN_CHORD = 4
STRING_CHANGE = 0.12
UNRESOLVED = 100
# Lines and voicings sit in the middle of the neck unless open strings or the
# register call for another position; players anchor positions on the key's tonic.
HOME = 7
HOME_WEIGHT = 0.1
TONIC_WEIGHT = 0.1
# Krumhansl-Kessler key profiles, from the tonic upwards.
MAJOR = (6.35, 2.23, 3.48, 2.33, 4.38, 4.09, 2.52, 5.19, 2.39, 3.66, 2.29, 2.88)
MINOR = (6.33, 2.68, 3.52, 5.38, 2.60, 3.53, 2.54, 4.75, 3.98, 2.69, 3.34, 3.17)
# Acoustic evidence: log2 inharmonicity rises by 1/6 per fret on each string.
EVIDENCE_WEIGHT = 4.0
EVIDENCE_CLIP = 2.0
# A part's own notes may move a string's constant this far (log2) from string physics:
# gauges within a set type differ, but misplaced notes must not redefine a string.
ANCHOR = 0.4


def candidates(note: Note, track: Track) -> list[tuple[int, int]]:
    return [
        (s, note.pitch - pitch - track.capo)
        for s, pitch in enumerate(track.tuning, 1)
        if 0 <= note.pitch - pitch - track.capo <= track.max_fret - track.capo
    ]


def overlaps(intervals: list[tuple[int, int]], start: int, end: int) -> bool:
    """Query sorted, disjoint intervals using half-open note durations."""
    index = bisect_left(intervals, (end,)) - 1
    return index >= 0 and intervals[index][1] > start


def position(window, fret: int, held: tuple[int, int] | None):
    """Cost of fretting `fret` from the hand's current `window` (lowest, highest fret used).

    `held` is the lowest and highest fret of the notes still sounding, if any.
    Returns the cost and the window afterwards, or None when sounding notes cannot be held.
    """
    # Comparisons rather than min() and max(): this runs for every state and option.
    if held is None:
        lowest = highest = fret
    else:
        lowest = held[0] if held[0] < fret else fret
        highest = held[1] if held[1] > fret else fret
    if highest - lowest > SPAN + 2:
        return None
    if window is None:
        return 0.0, (lowest, highest)
    low = window[0] if window[0] < fret else fret
    high = window[1] if window[1] > fret else fret
    if high - low <= SPAN:
        return 0.0, (low, high)
    if high - low == SPAN + 1:
        return STRETCH, (low, high)
    # The index finger was somewhere in [high - SPAN, low]; move it the least distance.
    distance = max(fret - (window[0] + SPAN), (window[1] - SPAN) - fret)
    return SHIFT + SHIFT_PER_FRET * distance, (lowest, highest)


def tonic(notes: list[Note]) -> int | None:
    """Pitch class of the best-matching major or minor key, weighting notes by duration."""
    weights = [0.0] * 12
    for note in notes:
        weights[note.pitch % 12] += note.offset_sec - note.onset_sec
    if not any(weights):
        return None
    mean = sum(weights) / 12

    def correlation(profile, root):
        rotated = [profile[(i - root) % 12] for i in range(12)]
        centre = sum(rotated) / 12
        return sum((w - mean) * (p - centre) for w, p in zip(weights, rotated))

    return max(
        range(12), key=lambda root: max(correlation(MAJOR, root), correlation(MINOR, root))
    )


def _anchors(track: Track, notes: list[Note]) -> list[int]:
    """Frets where the tonic lies under the index finger on the two lowest strings."""
    root = tonic(notes)
    if root is None or track.instrument != "guitar":
        return []
    return sorted(
        {
            (root - open_pitch - track.capo) % 12 + octave
            for open_pitch in sorted(track.tuning)[:2]
            for octave in (0, 12)
        }
    )


UNRESOLVED_WARNING = "運指未解決：音域、持続音の重なり、固定した運指を確認してください"


def _index_range(hand) -> tuple[int, int]:
    """Frets the index finger can be at while the hand covers its window."""
    return max(1, hand[1] - SPAN), max(1, hand[0])


def _search(track: Track, ordered: list[Note], width: int, acoustic) -> tuple[list, float]:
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

    # The cost of a hand window depends on the window alone; beams revisit few of them.
    placements = {}

    def settle(state):
        # A chord's hand position is judged once its shape is complete. An open chord
        # belongs to the open position whatever the key or the line around it.
        cost, window, last_string, active, choices, (fretted, opened) = state
        # Only fretted notes place the hand; before the first one there is no window.
        if fretted and not (
            opened and fretted + opened >= OPEN_CHORD and window[0] <= OPEN_POSITION
        ):
            if window not in placements:
                placements[window] = placement(window)
            cost += fretted * placements[window]
        return cost, window, last_string, active, choices, (0, 0)

    bass = track.instrument == "bass"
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
        start, end = note.start_tick, note.start_tick + note.duration_tick
        locked = note.locked
        if locked:
            options = [(note.string, note.fret)]
        else:
            reserved = {s for s, spans in fixed_strings.items() if overlaps(spans, start, end)}
            frets = [f for f, spans in fixed_frets.items() if overlaps(spans, start, end)]
            options = [
                (s, f)
                for s, f in candidates(note, track)
                if s not in reserved and (not f or all(abs(f - fixed) <= 5 for fixed in frets))
            ]
        lowest_fret = min((f for _, f in options), default=0)
        heard = {option: acoustic(note, *option) for option in options} if acoustic else {}
        # States that agree on everything the future depends on (hand window, last
        # string, sounding notes, attack counts) differ only in cost: keep the cheapest,
        # the first one reached on a tie.
        expanded = {}
        # Many states carry the same sounding notes; what this note needs to know of
        # them (those still sounding, their strings and fretted range) is found once.
        sounding_at = {}
        for cost, window, last_string, active, choices, (fretted, opened) in beam:
            known = sounding_at.get(active)
            if known is None:
                still = tuple(a for a in active if a[0] > start)
                held = [a[2] for a in still if a[2] > 0]
                known = sounding_at[active] = (
                    still,
                    {a[1] for a in still},
                    (min(held), max(held)) if held else None,
                )
            active, occupied, bounds = known
            for option in options:
                string, fret = option
                if string in occupied:
                    continue
                if fret:
                    moved = position(window, fret, bounds)
                    if moved is None:
                        continue
                    penalty, hand = moved
                    group = (fretted + 1, opened)
                else:
                    hand = window
                    penalty = OPEN_HIGH if window and window[0] > OPEN_POSITION else OPEN_LOW
                    group = (fretted, opened + 1)
                if bass and not locked and fret > lowest_fret:
                    # Prefer a small hand shift to a high fret on a lower string,
                    # but keep the cost below dropping a note when no alternative fits.
                    penalty += min(40, max(0, fret - 12) * 5)
                if last_string:
                    penalty += abs(string - last_string) * STRING_CHANGE
                penalty += heard.get(option, 0.0)
                sounding = active if locked else tuple(sorted(active + ((end, string, fret),)))
                total = cost + penalty
                key = (hand, string, sounding, group)
                kept = expanded.get(key)
                if kept is None or total < kept[0]:
                    expanded[key] = (total, hand, string, sounding, (option, choices), group)
            # A user's fixed assignment is a constraint, never a discardable candidate.
            if not locked:
                total = cost + UNRESOLVED
                key = (window, last_string, active, (fretted, opened))
                kept = expanded.get(key)
                if kept is None or total < kept[0]:
                    expanded[key] = (
                        total,
                        window,
                        last_string,
                        active,
                        (None, choices),
                        (fretted, opened),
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


def _calibrate(
    track: Track, ordered: list[Note], choices, evidence, physics: dict[int, float]
) -> dict[int, float]:
    """Each string's open-string log2 inharmonicity implied by the notes placed on it,
    held within ANCHOR of `physics`."""
    implied = {}
    for note, choice in zip(ordered, choices):
        if choice is not None and note.id in evidence:
            string, fret = choice
            implied.setdefault(string, []).append(evidence[note.id] - (fret + track.capo) / 6)
    opens = {}
    for string in range(1, len(track.tuning) + 1):
        known = physics.get(string)
        if len(implied.get(string, ())) < 3:
            opens[string] = known
        elif known is None:
            opens[string] = median(implied[string])
        else:
            opens[string] = min(known + ANCHOR, max(known - ANCHOR, median(implied[string])))
    return opens


def _misfit(track: Track, ordered: list[Note], evidence, opens: dict[int, float]) -> float:
    """Mean distance of each measurement from its nearest candidate position under `opens`."""
    distances = [
        min(
            [EVIDENCE_CLIP]
            + [
                abs(evidence[note.id] - opens[s] - (f + track.capo) / 6)
                for s, f in candidates(note, track)
                if s in opens
            ],
        )
        for note in ordered
        if note.id in evidence
    ]
    return sum(distances) / len(distances) if distances else 0.0


def assign(
    track: Track,
    width: int = 40,
    evidence: dict[str, float] | None = None,
    *,
    copy: bool = True,
) -> Track:
    """Choose strings and frets; `evidence` is each note's measured log2 inharmonicity.

    With evidence, a first search without it places the notes; each string's
    inharmonicity is then calibrated from its own notes, near string physics, and
    the search repeated. The string set, electric or acoustic (heavier plain e and B, a
    wound G), is the one whose physics lies nearer the measurements.

    The result is a deep copy of `track`. With `copy=False` the track's own notes are
    set instead, and only once both searches have succeeded: for a caller that owns
    the track and shares none of its notes.
    """
    from .strings import ACOUSTIC_LOG2, OPEN_LOG2

    result = track.model_copy(deep=True) if copy else track
    if track.instrument in UNFRETTED:
        return result
    # A chord is built up from its bass note, which fixes the shape.
    ordered = sorted(result.notes, key=lambda n: (n.start_tick, n.pitch, n.id))
    first, _ = _search(track, ordered, width, None)
    choices = first
    # A measurement belongs to the detected attack; an edited pitch or time is not it.
    evidence = {
        n.id: evidence[n.id]
        for n in ordered
        if n.id in (evidence or {})
        and (n.pitch, n.onset_sec) == (n.origin_pitch, n.origin_onset_sec)
    }
    if evidence and track.instrument == "guitar":
        # The string set is the one whose physics explains the measurements best on some
        # string each note could be on; the position priors have no say in it.
        physics = min(
            (dict(enumerate(OPEN_LOG2, 1)), dict(enumerate(ACOUSTIC_LOG2, 1))),
            key=lambda opens: _misfit(track, ordered, evidence, opens),
        )
        for _ in range(2):
            opens = _calibrate(track, ordered, choices, evidence, physics)

            def acoustic(note, string, fret, opens=opens):
                if note.id not in evidence or opens.get(string) is None:
                    return 0.0
                expected = opens[string] + (fret + track.capo) / 6
                return EVIDENCE_WEIGHT * min(EVIDENCE_CLIP, abs(evidence[note.id] - expected))

            choices, _ = _search(track, ordered, width, acoustic)
    for note, choice in zip(ordered, choices):
        # Other reasons to review the note, such as a possible overtone, stay.
        others = [
            part
            for part in (note.warning or "").split(" / ")
            if part and not part.startswith("運指未解決")
        ]
        if choice is None:
            note.string = note.fret = None
            others.append(UNRESOLVED_WARNING)
        else:
            note.string, note.fret = choice
        note.warning = " / ".join(others) or None
    return result


def validate_assignments(track: Track) -> None:
    if track.instrument in UNFRETTED:
        return
    active: dict[int, int] = {}
    for note in sorted(track.notes, key=lambda n: n.start_tick):
        if note.string is None:
            continue
        if (note.string, note.fret) not in candidates(note, track):
            raise ValueError("音高と弦・フレットが一致しません。運指を再計算してください")
        if active.get(note.string, 0) > note.start_tick:
            raise ValueError("同じ弦で音が重なっています。運指を再計算してください")
        active[note.string] = note.start_tick + note.duration_tick
