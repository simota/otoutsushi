"""Writes the fixed demo song of the UI audit (docs/quality-sqi.md at commit 1a119fa).

usage: .venv/bin/python scripts/sqi/fixture.py <repo>   -> <repo>/.runtime/projects/sqi-demo
"""
import sys
from pathlib import Path
import numpy as np
import soundfile as sf
from otoutsushi.model import Chord, Project, Track, TUNINGS, Note, Section, LyricLine
from otoutsushi.storage import atomic_json
repo = Path(sys.argv[1])
root = repo / ".runtime/projects/sqi-demo"
if root.exists():
    import shutil

    shutil.rmtree(root)
(root / "audio").mkdir(parents=True)
rate, seconds = 44100, 16
t = np.arange(rate * seconds) / rate
sf.write(root / "audio/original.wav", np.column_stack([.05*np.sin(2*np.pi*220*t)]*2), rate, subtype="FLOAT")
def note(i, pitch, s, f, warn=None):
    tick = 1920 + i*480
    sec = 2 + i*0.5
    return Note(pitch=pitch, onset_sec=sec, offset_sec=sec+0.45, start_tick=tick, duration_tick=480,
                velocity=80, confidence=.8, string=s, fret=f, warning=warn)
pitches = [(52,4,2),(55,3,0),(59,2,0),(64,1,0),(52,4,2),(57,3,2),(60,2,1),(64,1,0)]
notes = [note(i, *pitches[i % 8], warn=("倍音の可能性" if i in (3, 9) else None)) for i in range(24)]
guitar = Track(name="ギター", instrument="guitar", tuning=TUNINGS["guitar"], notes=notes, identification="confirmed")
bass = Track(name="ベース", instrument="bass", tuning=TUNINGS["bass"], identification="suggested",
             notes=[Note(pitch=40, onset_sec=2+i*2, offset_sec=3.9+i*2, start_tick=1920*(i+1), duration_tick=1920, velocity=80, confidence=.8, string=None, fret=None) for i in range(6)])
p = Project(title="SQI デモ曲", duration_sec=seconds, audio_hash="sqi", waveform=list(np.abs(np.sin(np.arange(120)/5))*.5+.05), tracks=[guitar, bass],
    chords=[Chord(tick=i*1920, onset_sec=i*2, root=[0,7,9,5][i%4], quality=["","","m",""][i%4]) for i in range(1,8)],
    sections=[Section(start_sec=0, label="イントロ"), Section(start_sec=6, label="Aメロ"), Section(start_sec=12, label="サビ")],
    lyrics=[LyricLine(start_sec=2+i*3, end_sec=4.5+i*3, text=t) for i,t in enumerate(["はじまりの歌を", "ここで鳴らそう", "明日へ続く道"])],
    warnings=["テンポは推定値です。小節線を確認してください。"])
atomic_json(root / "project.json", p.model_dump())
print(root.resolve())
