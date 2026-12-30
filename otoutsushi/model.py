"""Validated, versioned project data. Pitches are always sounding MIDI pitches."""

from __future__ import annotations

import math
from typing import Literal
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, model_validator

PPQ = 480
# Twenty minutes at 300 BPM, plus up to 24 seconds of leading score rests.
MAX_SCORE_TICK = 2_937_600
TUNINGS = {
    "guitar": [64, 59, 55, 50, 45, 40],
    "bass": [43, 38, 33, 28],
    "drums": [],
    "vocals": [],
}
# Sounding pitches kept for a sung melody: C2 (low bass) to C6 (high soprano).
VOCAL_RANGE = (36, 84)
# Parts without strings: no tuning, TAB, or fingering.
UNFRETTED = ("drums", "vocals")
# Drum parts store General MIDI percussion keys as pitches and have no strings.
DRUM_KEYS = (36, 38, 42)


def uid() -> str:
    return uuid4().hex


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class Note(Model):
    id: str = Field(default_factory=uid, max_length=64)
    pitch: int = Field(ge=0, le=127)
    onset_sec: float = Field(ge=0, le=1200)
    offset_sec: float = Field(gt=0, le=1200)
    start_tick: int = Field(ge=0, le=MAX_SCORE_TICK)
    duration_tick: int = Field(gt=0, le=MAX_SCORE_TICK)
    velocity: int = Field(default=85, ge=1, le=127)
    confidence: float = Field(default=0.5, ge=0, le=1)
    string: int | None = Field(default=None, ge=1, le=6)
    fret: int | None = Field(default=None, ge=0, le=36)
    locked: bool = False
    edited: bool = False
    warning: str | None = Field(default=None, max_length=300)
    pitch_curve: list[float] = Field(default_factory=list, max_length=20000)
    origin_pitch: int | None = Field(default=None, ge=0, le=127)
    origin_onset_sec: float | None = Field(default=None, ge=0, le=1200)
    # Playing techniques, set by hand (format 6). `link` joins the note to the next one
    # on its string (see `link_targets`); `bend` is how far the string is bent, in
    # semitones above the fretted `pitch`.
    link: Literal["legato", "slide"] | None = None
    bend: int = Field(default=0, ge=0, le=4)
    vibrato: bool = False
    palm_mute: bool = False
    dead: bool = False

    @property
    def has_technique(self) -> bool:
        return bool(self.link or self.bend or self.vibrato or self.palm_mute or self.dead)

    @model_validator(mode="after")
    def coherent(self):
        if self.start_tick % 20 or self.duration_tick % 20:
            raise ValueError("開始位置と音価は20 tick単位で指定してください")
        if self.offset_sec <= self.onset_sec:
            raise ValueError("音の終了は開始より後にしてください")
        if (self.string is None) != (self.fret is None):
            raise ValueError("弦とフレットは両方を指定してください")
        if self.origin_pitch is None:
            self.origin_pitch = self.pitch
        if self.origin_onset_sec is None:
            self.origin_onset_sec = self.onset_sec
        return self


class DeletedNote(Model):
    pitch: int = Field(ge=0, le=127)
    onset_sec: float = Field(ge=0, le=1200)


class Chord(Model):
    id: str = Field(default_factory=uid, max_length=64)
    tick: int = Field(ge=0, le=MAX_SCORE_TICK)
    onset_sec: float = Field(ge=0, le=1200)
    root: int = Field(ge=0, le=11)
    quality: Literal["", "m", "7", "maj7", "m7", "sus4", "dim"] = ""
    edited: bool = False

    @model_validator(mode="after")
    def on_grid(self):
        if self.tick % 20:
            raise ValueError("コードの位置は20 tick単位で指定してください")
        return self


class Section(Model):
    """A part of the song's form, from its start to the next section's."""

    id: str = Field(default_factory=uid, max_length=64)
    start_sec: float = Field(ge=0, le=1200)
    label: str = Field(max_length=40)
    edited: bool = False


class LyricWord(Model):
    start_sec: float = Field(ge=0, le=1200)
    end_sec: float = Field(ge=0, le=1200)
    text: str = Field(max_length=100)


class LyricLine(Model):
    id: str = Field(default_factory=uid, max_length=64)
    start_sec: float = Field(ge=0, le=1200)
    end_sec: float = Field(ge=0, le=1200)
    text: str = Field(max_length=500)
    # Word timings from recognition; an edited line keeps only its line timing.
    words: list[LyricWord] = Field(default_factory=list, max_length=200)
    edited: bool = False

    @model_validator(mode="after")
    def ordered(self):
        if self.end_sec < self.start_sec:
            raise ValueError("歌詞の終了は開始より後にしてください")
        return self


class ExtraStem(Model):
    """Separated audio heard in the mixer that is not a transcribed part, e.g. backing vocals."""

    id: str = Field(default_factory=uid, max_length=64)
    name: str = Field(max_length=100)
    stem: str
    stem_offset_sec: float = Field(default=0, ge=0, le=1200)


class Track(Model):
    id: str = Field(default_factory=uid, max_length=64)
    name: str = Field(max_length=100)
    instrument: Literal["guitar", "bass", "drums", "vocals"]
    identification: Literal["suggested", "confirmed"] = "suggested"
    tuning: list[int] = Field(max_length=6)
    capo: int = Field(default=0, ge=0, le=12)
    max_fret: int = Field(default=24, ge=12, le=36)
    notes: list[Note] = Field(default_factory=list, max_length=30000)
    stem: str | None = None
    stem_offset_sec: float = Field(default=0, ge=0, le=1200)
    warnings: list[str] = Field(default_factory=list, max_length=100)
    deleted_notes: list[DeletedNote] = Field(default_factory=list, max_length=30000)

    @model_validator(mode="after")
    def valid_tuning(self):
        if any(not 0 <= p <= 100 for p in self.tuning):
            raise ValueError("チューニングのMIDI音高が範囲外です")
        if self.instrument == "guitar" and len(self.tuning) != 6:
            raise ValueError("ギターは6弦で設定してください")
        if self.instrument == "bass" and len(self.tuning) not in (4, 5):
            raise ValueError("ベースは4弦または5弦で設定してください")
        if self.instrument == "drums" and (
            self.tuning or any(n.pitch not in DRUM_KEYS or n.string for n in self.notes)
        ):
            raise ValueError("ドラムの音符はキック・スネア・ハイハットで指定してください")
        if self.instrument == "vocals" and (self.tuning or any(n.string for n in self.notes)):
            raise ValueError("ボーカルには弦・フレットを指定できません")
        if self.instrument in UNFRETTED and any(n.has_technique for n in self.notes):
            raise ValueError("奏法はギター・ベースのパートで指定してください")
        ids = [n.id for n in self.notes]
        if len(ids) != len(set(ids)):
            raise ValueError("音符IDが重複しています")
        return self


class TempoPoint(Model):
    tick: int = Field(ge=0, le=MAX_SCORE_TICK)
    bpm: float = Field(ge=30, le=300)


class Project(Model):
    schema_version: Literal[1, 2, 3, 4, 5, 6] = 6
    id: str = Field(default_factory=uid, max_length=64)
    revision: int = Field(default=0, ge=0)
    title: str = Field(max_length=200)
    audio: str = "audio/original.wav"
    audio_hash: str = ""
    duration_sec: float = Field(gt=0, le=1200)
    sample_rate: int = 44100
    waveform: list[float] = Field(default_factory=list, max_length=2400)
    tempo_map: list[TempoPoint] = Field(
        default_factory=lambda: [TempoPoint(tick=0, bpm=120)], max_length=1000
    )
    beats: int = Field(default=4, ge=1, le=12)
    beat_type: Literal[4, 8] = 4
    # Internal ticks keep the complete first bar; exports omit its leading rests.
    pickup_ticks: int = Field(default=0, ge=0, le=5740, multiple_of=20)
    first_beat_sec: float = Field(default=0, ge=-24, le=1200)
    key_fifths: int = Field(default=0, ge=-7, le=7)
    tracks: list[Track] = Field(default_factory=list, max_length=16)
    chords: list[Chord] = Field(default_factory=list, max_length=20000)
    deleted_chords: list[Chord] = Field(default_factory=list, max_length=20000)
    # Chosen diagram per chord shape name (index into the app's voicing list).
    voicings: dict[str, int] = Field(default_factory=dict, max_length=500)
    warnings: list[str] = Field(default_factory=list, max_length=100)
    analysis: dict[str, str | float | int] = Field(default_factory=dict)
    sections: list[Section] = Field(default_factory=list, max_length=200)
    lyrics: list[LyricLine] = Field(default_factory=list, max_length=5000)
    extra_stems: list[ExtraStem] = Field(default_factory=list, max_length=8)

    @model_validator(mode="after")
    def valid_maps(self):
        ticks = [p.tick for p in self.tempo_map]
        if not ticks or ticks[0] != 0 or any(a >= b for a, b in zip(ticks, ticks[1:])):
            raise ValueError("テンポマップは0から始まり昇順である必要があります")
        # Mixer gains address both scored parts and extra stems by the same ID.
        ids = [t.id for t in [*self.tracks, *self.extra_stems]]
        if len(ids) != len(set(ids)):
            raise ValueError("パートIDが重複しています")
        if any(not identifier or identifier in {"original", "other"} for identifier in ids):
            raise ValueError("パートIDが不正です")
        if self.first_beat_sec >= self.duration_sec:
            raise ValueError("小節頭は音声の終わりより前に設定してください")
        if self.pickup_ticks >= self.bar_ticks:
            raise ValueError("弱起の長さは1小節より短くしてください。0で解除できます")
        if any(n.start_tick < self.score_start_tick for t in self.tracks for n in t.notes):
            raise ValueError(
                "弱起の開始より前に音符があります。弱起を長くするか、0で解除してください"
            )
        if self.pickup_ticks and self.tick_to_sec(self.score_start_tick) >= self.duration_sec:
            raise ValueError(
                "弱起の開始が音声の終わり以降です。小節頭や弱起の長さを確認してください"
            )
        starts = [s.start_sec for s in self.sections]
        if starts != sorted(starts) or any(t >= self.duration_sec for t in starts):
            raise ValueError("セクションは曲の範囲内で開始順に並べてください")
        if any(n.has_technique for t in self.tracks for n in t.notes):
            self.schema_version = 6
        elif self.sections or self.lyrics or self.extra_stems:
            self.schema_version = max(5, self.schema_version)
        elif self.deleted_chords:
            self.schema_version = max(4, self.schema_version)
        elif self.pickup_ticks:
            self.schema_version = max(3, self.schema_version)
        elif self.first_beat_sec < 0:
            self.schema_version = max(2, self.schema_version)
        return self

    @property
    def bar_ticks(self) -> int:
        return self.beats * PPQ * 4 // self.beat_type

    @property
    def score_start_tick(self) -> int:
        return self.bar_ticks - self.pickup_ticks if self.pickup_ticks else 0

    def tick_to_sec(self, tick: float) -> float:
        if len(self.tempo_map) == 1:
            # The loop below for a constant tempo, as the tempo search evaluates it
            # for every note of thousands of candidate tempi.
            point = self.tempo_map[0]
            return self.first_beat_sec + max(0, tick - point.tick) * 60 / (PPQ * point.bpm)
        seconds = self.first_beat_sec
        for i, point in enumerate(self.tempo_map):
            end = self.tempo_map[i + 1].tick if i + 1 < len(self.tempo_map) else math.inf
            seconds += max(0, min(tick, end) - point.tick) * 60 / (PPQ * point.bpm)
            if tick < end:
                break
        return seconds

    def sec_to_tick(self, seconds: float) -> float:
        left = max(0, seconds - self.first_beat_sec)
        if len(self.tempo_map) == 1:
            # The loop below for a constant tempo.
            point = self.tempo_map[0]
            if left < (math.inf - point.tick) * 60 / (PPQ * point.bpm):
                return point.tick + left * PPQ * point.bpm / 60
            return 0
        for i, point in enumerate(self.tempo_map):
            end = self.tempo_map[i + 1].tick if i + 1 < len(self.tempo_map) else math.inf
            span = (end - point.tick) * 60 / (PPQ * point.bpm)
            if left < span:
                return point.tick + left * PPQ * point.bpm / 60
            left -= span
        return 0


# A linked note reaches its target only across at most this gap after it ends.
LINK_GAP = PPQ


def link_targets(notes: list[Note]) -> dict[str, Note]:
    """The note each hammer-on, pull-off or slide leads to: the next note on its string.

    A link is drawn only when that note starts within a beat of the linked note's end at
    another pitch; otherwise (no string yet, the string changed, a rest) it is not
    shown. The note itself keeps the setting, so a later fingering can restore it.
    """
    by_string: dict[int, list[Note]] = {}
    for note in notes:
        if note.string is not None:
            by_string.setdefault(note.string, []).append(note)
    targets: dict[str, Note] = {}
    for lane in by_string.values():
        lane.sort(key=lambda n: (n.start_tick, n.pitch))
        for i, note in enumerate(lane):
            if not note.link:
                continue
            following = next((n for n in lane[i + 1 :] if n.start_tick > note.start_tick), None)
            if (
                following is not None
                and following.pitch != note.pitch
                and following.start_tick <= note.start_tick + note.duration_tick + LINK_GAP
            ):
                targets[note.id] = following
    return targets
