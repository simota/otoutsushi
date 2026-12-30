import re

import numpy as np
import pytest
import soundfile as sf

from otoutsushi import audio, bass, engine
from otoutsushi.audio import reference_cents
from otoutsushi.model import Project
from otoutsushi.strings import log2_inharmonicity
from tests.test_score import note

SR = 22050


def hz(pitch, cents=0.0):
    return 440 * 2 ** ((pitch - 69 + cents / 100) / 12)


def melody(cents, seconds=6.0, sr=SR):
    """One plucked tone per second from G2 upwards, every partial `cents` off A440."""
    time = np.arange(int(sr)) / sr
    tones = []
    for i in range(int(seconds)):
        f0 = hz(43 + 5 * i, cents)
        tone = sum(np.sin(2 * np.pi * f0 * h * time) / h for h in range(1, 7))
        tones.append(tone * np.exp(-time * 3) * np.minimum(time * 400, 1))
    return (np.concatenate(tones) * 0.2).astype("float32")


@pytest.mark.parametrize("cents", [-30, 0, 18, 42])
def test_reference_offset_is_read_from_the_recording(tmp_path, cents):
    path = tmp_path / "song.wav"
    sf.write(path, melody(cents), SR)
    assert reference_cents(path) == pytest.approx(cents, abs=3)


def test_noise_shares_no_semitone_grid(tmp_path):
    path = tmp_path / "noise.wav"
    sf.write(path, np.random.default_rng(0).normal(0, 0.1, 6 * SR).astype("float32"), SR)
    assert reference_cents(path) == 0.0


def test_reference_offset_spans_streamed_blocks_and_cancelling_channels(tmp_path, monkeypatch):
    monkeypatch.setattr(audio, "TUNING_BLOCK_SEC", 1)
    wave = melody(-25)
    path = tmp_path / "opposite.wav"
    sf.write(path, np.column_stack((wave, -wave)), SR, subtype="FLOAT")
    assert reference_cents(path) == pytest.approx(-25, abs=3)


def test_a_sharp_recording_reaches_the_pitch_model_on_the_a440_grid(tmp_path, monkeypatch):
    import basic_pitch.inference as inference

    cents = 30
    stretch = 2 ** (cents / 1200)
    time = np.arange(4 * SR) / SR
    source = tmp_path / "sharp.wav"
    sf.write(source, (0.5 * np.sin(2 * np.pi * hz(69, cents) * time)).astype("float32"), SR)
    monkeypatch.setattr(inference, "Model", lambda *args: None)

    def predict(path, *args, **kwargs):
        received, _ = sf.read(path, dtype="float32")
        # Slowed like tape: longer by the stretch, plus one second of silent context.
        assert len(received) == pytest.approx(4 * SR * stretch + SR, abs=2)
        sounding = received[: 4 * SR]
        spectrum = np.abs(np.fft.rfft(sounding * np.hanning(len(sounding))))
        assert np.fft.rfftfreq(len(sounding), 1 / SR)[spectrum.argmax()] == pytest.approx(
            440, abs=0.5
        )
        # Model times are on the slowed audio.
        return None, None, [(1.0 * stretch, 2.0 * stretch, 69, 0.9, None)]

    monkeypatch.setattr(inference, "predict", predict)
    project = Project(title="Sharp", duration_sec=4, sample_rate=SR)
    notes = engine.infer_notes(source, project, 0, 4, 0.5, lambda *args: None, cents=cents)
    assert [(n.pitch, n.onset_sec, n.offset_sec) for n in notes] == [
        (69, pytest.approx(1.0), pytest.approx(2.0))
    ]


def test_a_sharp_bass_is_one_note_on_its_own_semitone_grid(tmp_path):
    # 48 cents sharp with a slight vibrato: on the A440 grid the frames round to either
    # neighbouring semitone.
    time = np.arange(int(1.2 * SR)) / SR
    frequency = hz(33, 48) * 2 ** (0.08 / 12 * np.sin(2 * np.pi * 5 * time))
    phase = 2 * np.pi * np.cumsum(frequency) / SR
    wave = sum(a * np.sin(h * phase) for h, a in enumerate((1, 1, 1, 0.6, 0.4, 0.3), 1))
    wave *= np.exp(-time * 2) * np.minimum(time * 800, 1) * np.minimum((1.2 - time) * 60, 1)
    path = tmp_path / "bass.wav"
    sf.write(path, np.r_[np.zeros(SR // 5), wave / np.max(np.abs(wave)) * 0.5], SR)
    project = Project(title="Bass", duration_sec=10)

    notes = bass.transcribe(path, project, 0, 10, 0.5, suppress_bleed=False, cents=48)

    assert [n.pitch for n in notes] == [33]
    assert notes[0].onset_sec == pytest.approx(0.2, abs=0.03)


def test_string_stiffness_is_measured_on_a_sharp_recordings_partials(tmp_path):
    inharmonicity = 1e-4
    time = np.arange(int(0.6 * 44100)) / 44100
    f0 = hz(57, 45)
    wave = sum(
        np.sin(2 * np.pi * k * f0 * np.sqrt(1 + inharmonicity * k * k) * time) / k
        for k in range(1, 13)
    )
    path = tmp_path / "stem.wav"
    sf.write(path, np.r_[np.zeros(4410), wave * np.exp(-time * 3) * 0.3], 44100)
    tone = note(57).model_copy(update={"onset_sec": 0.1, "offset_sec": 0.7})
    measured = log2_inharmonicity(path, [tone], 0, cents=45)
    assert measured[tone.id] == pytest.approx(np.log2(inharmonicity), abs=0.3)


@pytest.mark.parametrize("cents,corrected", [(0, False), (11, False), (30, True), (-44, True)])
def test_analysis_corrects_an_offset_recording_and_says_so(tmp_path, monkeypatch, cents, corrected):
    (tmp_path / "audio").mkdir()
    sf.write(tmp_path / "audio/original.wav", melody(cents), SR, subtype="FLOAT")
    received = []

    def infer_notes(*args, cents=0, **kwargs):
        received.append(("notes", cents))
        return [note(55, 960), note(60, 1920)]

    def measure(track, stem, offset, cents=0):
        received.append(("strings", cents))
        return {}

    monkeypatch.setattr(engine, "infer_notes", infer_notes)
    monkeypatch.setattr(engine.strings, "measure", measure)
    monkeypatch.setattr(engine.tempo_grid, "follow", lambda *a, **k: "constant")
    project = Project(title="Offset", duration_sec=6, sample_rate=SR)
    options = engine.AnalysisOptions(mode="solo", instrument="guitar", bpm=120)

    result = engine.analyze(tmp_path, project, options, tmp_path, lambda *a: None)

    applied = result.analysis["tuning_correction_cents"]
    assert result.analysis["tuning_estimate_cents"] == pytest.approx(cents, abs=3)
    assert applied == (pytest.approx(cents, abs=3) if corrected else 0)
    # The analysis record is rounded to a tenth of a cent.
    assert received == [
        ("notes", pytest.approx(applied, abs=0.05)),
        ("strings", pytest.approx(applied, abs=0.05)),
    ]
    messages = [w for w in result.warnings if "基準ピッチ" in w]
    if not corrected:
        assert messages == []
    else:
        direction = "高い" if cents > 0 else "低い"
        assert re.search(rf"約\d+セント{direction}", messages[0])
        # Within a quarter tone of the next semitone, the intended note is ambiguous.
        assert (len(messages) == 2) == (abs(cents) >= engine.TUNING_AMBIGUOUS)


def test_a_drum_part_is_not_tuned(tmp_path, monkeypatch):
    (tmp_path / "audio").mkdir()
    sf.write(tmp_path / "audio/original.wav", melody(30), SR, subtype="FLOAT")
    monkeypatch.setattr(engine, "reference_cents", lambda path: pytest.fail("estimated"))
    monkeypatch.setattr(engine.drums, "transcribe", lambda *a: [note(36, 960)])
    monkeypatch.setattr(engine.tempo_grid, "follow", lambda *a, **k: "constant")
    project = Project(title="Drums", duration_sec=6, sample_rate=SR)
    options = engine.AnalysisOptions(mode="solo", instrument="drums", bpm=120)

    result = engine.analyze(tmp_path, project, options, tmp_path, lambda *a: None)

    assert result.analysis["tuning_correction_cents"] == 0
