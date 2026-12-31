import {
  useEffect,
  useMemo,
  useRef,
  useState,
  useSyncExternalStore,
  type ComponentProps,
} from "react";
import {
  AudioLines,
  ArrowDownToLine,
  Check,
  ChevronDown,
  ChevronsLeft,
  ChevronsRight,
  CircleAlert,
  Drum,
  FolderInput,
  Guitar,
  LoaderCircle,
  Library as LibraryIcon,
  Settings as SettingsIcon,
  ListMusic,
  Mic,
  Minus,
  Music2,
  Pause,
  Pencil,
  Play,
  Plus,
  Redo2,
  Repeat2,
  Save,
  SkipBack,
  SkipForward,
  SlidersHorizontal,
  Square,
  Timer,
  Gauge,
  Trash2,
  Undo2,
  Volume2,
  WandSparkles,
  X,
} from "lucide-react";
import {
  audioUrl,
  cancel,
  chooseAudio,
  chooseExport,
  chooseFolder,
  choosePlaylistBundle,
  chooseProject,
  confirmDiscard,
  confirmPlaylistDelete,
  confirmAction,
  confirmTrash,
  guardClose,
  messageOf,
  printScore,
  newRoot,
  onFileDrop,
  projectsFolder,
  rpc,
  savingJob,
  setConfirmation,
  type Confirmation,
} from "./bridge";
import { BrandMark } from "./BrandMark";
import { composing } from "./ime";
import { CapoAdvice } from "./CapoAdvice";
import { withCapo } from "./capo";
import { ConfirmDialog } from "./ConfirmDialog";
import { Library, type Song } from "./Library";
import { PlaylistView, SetlistSheet } from "./PlaylistView";
import {
  readSetlistStyle,
  SETLIST_FONTS,
  writeSetlistStyle,
  type SetlistFont,
  type SetlistStyle,
} from "./setlistStyle";
import { SetlistPanel } from "./SetlistPanel";
import {
  MODELS,
  Settings,
  sizeLabel,
  type ModelName,
  type ModelStatus,
  type Storage,
} from "./Settings";
import { ChordSheet } from "./ChordSheet";
import { LyricSync } from "./LyricSync";
import { Score } from "./Score";
import { TempoChanges } from "./TempoChanges";
import { voicings } from "./voicings";
import {
  addProject,
  applyPractice,
  capturePractice,
  importedPlaylist,
  firstPlayable,
  loadPlaylists,
  moveProject,
  withNote,
  newPlaylistName,
  savePlaylists,
  setlistStep,
  setPractice,
  type Playlist,
  type PlaylistItem,
  type PracticeSettings,
} from "./playlists";
import {
  INSTRUMENT_NAMES,
  chordName,
  degreeName,
  degreeKeyLabel,
  estimatedKey,
  fretted,
  keySignatureLabel,
  noteName,
  addedNote,
  scoreStart,
  measureNumber,
  beatNumber,
  shapeOffset,
  tuningLabel,
  standardTuning,
  seconds,
  ticks,
  timeLabel,
  withMeter,
  type Chord,
  type LyricLine,
  type Note,
  type Track,
  type Project,
  type Progress,
  type Result,
} from "./types";
import { batchProgress, batchSummary, type BatchResult } from "./batchImport";
import { barTarget, sectionTarget } from "./navigation";
import { playhead, usePlayhead } from "./playhead";
import { webAudioVoices } from "./synth";
import { Jobs } from "./jobs";
import {
  activeLoop,
  homePosition,
  resumePosition,
  startRun,
  type LoopMode,
  type Run,
} from "./transport";
import { Waveform } from "./Waveform";
import {
  freshHistory,
  hasUnsaved,
  markSaved,
  recordEdit,
  redoEdit,
  undoEdit,
  type EditHistory,
} from "./editHistory";
import { PlayerView, SectionList, SectionStrip } from "./PlayerView";
import { loopable, Player } from "./player";
import {
  applyBulk,
  bulkMessage,
  copyNotes,
  needsReview,
  PITCH_RANGE,
  notesInSpan,
  pasteNotes,
  type BulkAction,
  type NoteClip,
} from "./bulkEdit";
import {
  TECHNIQUES,
  techniqueChange,
  techniqueOn,
  techniqueSummary,
  type Technique,
} from "./techniques";
import { ChordEditor } from "./ChordEditor";
import {
  EXPORTS,
  ExportMenu,
  type AudioExport,
  type ExportFormat,
} from "./ExportMenu";
import { NoteEditor } from "./NoteEditor";
import { NumberField, TuningFields } from "./fields";
import { MixerChannel, type MixerControls } from "./MixerStrip";
import { GapCountdown, PracticeSave, TrainerPanel } from "./Practice";
import { readPreference, writePreference } from "./preferences";
import {
  regridded,
  withBassStrings,
  withChord,
  withInstrument,
  withNoteValues,
  withPickup,
  withTitle,
  withoutNote,
} from "./songEdits";
import { BarRange } from "./BarRange";
import { shiftSpan, snapToBars } from "./barRangeModel";
import {
  MAX_GP_BYTES,
  guitarProFile,
  guitarProNotice,
  toBase64,
} from "./guitarPro";
import {
  nextBend,
  noteKeyAction,
  steppedNote,
  type NoteKeyAction,
} from "./noteKeys";
import { copyChords, pasteChords, spanBars, type ChordClip } from "./chordClip";
import {
  DEFAULT_TRAINER,
  lapsToNextStep,
  trainerRate,
  validTrainer,
  type Trainer,
} from "./trainer";
import {
  channelGains,
  instrumentsOf,
  partsPlaying,
  type MixerChannel as Channel,
} from "./mixer";

/** A note's technique summary in the note list, or nothing when it has none. */
function techniqueTag(summary: string) {
  return summary && <small className="technique-tag">{summary}</small>;
}

function TimeDisplay({ duration }: { duration: number }) {
  const whole = usePlayhead(Math.floor);
  return (
    <span className="time-display">
      {timeLabel(whole)}
      <small>/ {timeLabel(duration)}</small>
    </span>
  );
}

/**
 * The open song's title, renamed in place: Enter or the button applies it as an edit of
 * the song (undoable, saved with the rest), Escape leaves it as it was.
 */
function SongTitle({
  title,
  disabled,
  onRename,
}: {
  title: string;
  disabled: boolean;
  onRename: (title: string) => Promise<boolean> | boolean;
}) {
  const [editing, setEditing] = useState(false);
  const [name, setName] = useState(title);
  const field = useRef<HTMLInputElement>(null);
  useEffect(() => {
    if (editing) field.current?.select();
  }, [editing]);

  async function save() {
    if (disabled) return;
    if (name.trim() === title) return setEditing(false);
    if (await onRename(name)) setEditing(false);
  }

  return editing ? (
    <div className="title-rename">
      <input
        ref={field}
        aria-label="曲名"
        value={name}
        onChange={(e) => setName(e.target.value)}
        onKeyDown={(e) => {
          // IME confirmation/cancellation is not a rename shortcut.
          if (composing(e)) return;
          if (e.key === "Enter") void save();
          if (e.key === "Escape") setEditing(false);
        }}
      />
      <button
        className="button"
        disabled={disabled || !name.trim()}
        onClick={() => void save()}
      >
        変更
      </button>
      <button className="button" onClick={() => setEditing(false)}>
        キャンセル
      </button>
    </div>
  ) : (
    <div className="title-edit">
      <h1>{title}</h1>
      <button
        aria-label="曲名を変更"
        title="曲名を変更"
        disabled={disabled}
        onClick={() => {
          setName(title);
          setEditing(true);
        }}
      >
        <Pencil size={13} />
      </button>
    </div>
  );
}

// Highlights the bar being played; re-renders once per bar instead of once per frame.
function PlayingChordSheet(props: ComponentProps<typeof ChordSheet>) {
  const bar = ((480 * 4) / props.project.beat_type) * props.project.beats;
  const currentTick = usePlayhead(
    (sec) => Math.floor(ticks(props.project, sec) / bar) * bar,
  );
  return <ChordSheet {...props} currentTick={currentTick} />;
}

interface Recovery {
  root: string;
  title: string;
  revision: number;
  token: string;
}

const VIEWS = ["player", "score", "chords"] as const;
type View = (typeof VIEWS)[number];

const AUTOMATIC_STOPPED =
  "自動の採譜を中止しました。設定を選んで「採譜する」を押してください";

export function App() {
  const [data, setData] = useState<Result | null>(null);
  // The library, or the open song; without a song only the library can show.
  const [screen, setScreen] = useState<
    "library" | "song" | "playlist" | "settings"
  >("song");
  // The playlist shown on the playlist screen, and whether to start by naming it.
  const [shownPlaylist, setShownPlaylist] = useState("");
  const [nameNewPlaylist, setNameNewPlaylist] = useState(false);
  // The library's view of songs by folder: titles, lengths and which are missing.
  const [known, setKnown] = useState<Map<string, Song> | null>(null);
  const [storage, setStorage] = useState<Storage | null>(null);
  const [storageLoading, setStorageLoading] = useState(false);
  const [storageError, setStorageError] = useState(false);
  const [folder, setFolder] = useState("");
  // Set while the last session's song is being reopened at startup.
  const [restoring, setRestoring] = useState(
    () => !!readPreference("lastProject"),
  );
  const [songs, setSongs] = useState<Song[] | null>(null);
  const [libraryLoading, setLibraryLoading] = useState(false);
  const [libraryError, setLibraryError] = useState("");
  const [trashed, setTrashed] = useState<{
    folder: string;
    token: string;
    title: string;
  } | null>(null);
  const [dropping, setDropping] = useState(false);
  const printChoice = useRef<HTMLSelectElement>(null);
  const exportSummary = useRef<HTMLElement>(null);
  // The confirmation being asked, and how to answer the code waiting for it.
  const [question, setQuestion] = useState<{
    question: Confirmation;
    answer: (yes: boolean) => void;
  } | null>(null);
  useEffect(() => {
    setConfirmation(
      (q) =>
        new Promise((resolve) => setQuestion({ question: q, answer: resolve })),
    );
    return () => setConfirmation(null);
  }, []);
  // The foreground job and the background analysis, and the rules for starting them.
  const [jobs] = useState(() => new Jobs(cancel));
  const {
    busy: foregroundBusy,
    cancellable,
    analysis,
  } = useSyncExternalStore(jobs.subscribe, jobs.snapshot);
  const completedAnalysis = useRef<Result | null>(null);
  const [analysisProgress, setAnalysisProgress] = useState<Progress>({});
  const busy = foregroundBusy || (!!analysis && analysis.root === data?.root);
  const [progress, setProgress] = useState<Progress>({});
  const [error, setError] = useState("");
  const [recovery, setRecovery] = useState<Recovery | null>(null);
  const [notice, setNotice] = useState("");
  // A song taken out of a playlist, offered back while its notice is shown.
  const [removed, setRemoved] = useState<{
    notice: string;
    listId: string;
    index: number;
    item: PlaylistItem;
    // The loop mode removing the playing song turned off, to restore on undo.
    loop?: "playlist";
  } | null>(null);
  // Undo and redo, and whether the song differs from its saved version.
  const [edits, setEdits] = useState<EditHistory<Project>>(freshHistory);
  const dirty = hasUnsaved(edits);
  const [trackIndex, setTrackIndex] = useState(0);
  const [selected, setSelected] = useState("");
  const [view, setView] = useState<View>(() => {
    const saved = readPreference("view");
    return VIEWS.includes(saved as View) ? (saved as View) : "player";
  });
  function showView(next: View) {
    setView(next);
    writePreference("view", next);
  }
  const [chordTick, setChordTick] = useState<number | null>(null);
  const [printMode, setPrintMode] = useState<"score" | "chords">("score");
  // Chord chart names the shapes played on the selected part (tuning, capo) by default.
  // How chords are named: as the shapes played, as sounding, or as scale degrees.
  const [chordMode, setChordMode] = useState<"shape" | "sound" | "degree">(
    "shape",
  );
  const chordShapes = chordMode === "shape";
  const degreeNames = chordMode === "degree";
  // The chord chart, its editor, print and text exports name chords in the playback key.
  const [chordsInKey, setChordsInKey] = useState(false);
  const [mode, setMode] = useState("auto");
  const [instrument, setInstrument] = useState("auto");
  const [rhythm, setRhythm] = useState("auto");
  // The range to transcribe.
  const [start, setStart] = useState(0);
  const [end, setEnd] = useState(0);
  // The range the player repeats; separate, so practising a span leaves the next
  // transcription's range alone.
  // Dragging on the waveform selects whole bars (kept on this device).
  const [snapBars, setSnapBars] = useState(
    () => readPreference("snapBars") === "1",
  );
  const [loopStart, setLoopStart] = useState(0);
  const [loopEnd, setLoopEnd] = useState(0);
  const [threshold, setThreshold] = useState(0.5);
  const [models, setModels] = useState<ModelStatus>({
    pitch: false,
    separation: false,
    lyrics: false,
    harmony: false,
    roformer: false,
    guitar: false,
  });
  const [lyricsLanguage, setLyricsLanguage] = useState("auto");
  const [showAnalysis, setShowAnalysis] = useState(true);
  const [playing, setPlaying] = useState(false);
  const [rate, setRate] = useState(1);
  const [loopMode, setLoopMode] = useState<LoopMode>("off");
  const [source, setSource] = useState("original");
  const [metronome, setMetronome] = useState(false);
  const [onlyWarnings, setOnlyWarnings] = useState(false);
  // The note list shows only the notes in the waveform's selected span.
  const [onlySpan, setOnlySpan] = useState(false);
  const [bulkTechnique, setBulkTechnique] = useState<Technique>("palm_mute");
  // Note keys pressed while an edit runs, applied in order once it is done.
  const queuedKeys = useRef<NoteKeyAction[]>([]);
  const [keyTurn, setKeyTurn] = useState(0);
  // Notes copied from a passage, to write into its repeats. Kept across songs.
  const [clip, setClip] = useState<NoteClip | null>(null);
  const [chordClip, setChordClip] = useState<ChordClip | null>(null);
  // Typing or pasting lyrics and timing them by ear, in the player's lyrics panel.
  const [syncingLyrics, setSyncingLyrics] = useState(false);
  const [page, setPage] = useState(0);
  const [printView, setPrintView] = useState(false);
  // The playlist whose setlist is in print preview, and where focus goes back after.
  const [setlistPrint, setSetlistPrint] = useState<string | null>(null);
  const setlistReturn = useRef<HTMLElement | null>(null);
  // How setlists print, as chosen last on this device.
  const [setlistStyle, setSetlistStyle] = useState(readSetlistStyle);
  function changeSetlistStyle(change: Partial<SetlistStyle>) {
    const next = { ...setlistStyle, ...change };
    setSetlistStyle(next);
    writeSetlistStyle(next);
  }
  const [printReady, setPrintReady] = useState(false);
  const [muted, setMuted] = useState<string[]>([]);
  const [mutedInstruments, setMutedInstruments] = useState<
    Track["instrument"][]
  >([]);
  const [solo, setSolo] = useState<string | null>(null);
  // Per-part volume, by track id or "other" (the recording minus every separated part).
  const [volumes, setVolumes] = useState<Record<string, number>>({});
  const [masterVolume, setMasterVolume] = useState(1);
  const volumeSave = useRef<number | undefined>(undefined);
  // The gain that evens a song's loudness with the others', by folder, once measured.
  const levelGains = useRef(new Map<string, number>());
  const [levelGain, setLevelGain] = useState(1);
  const [semitones, setSemitones] = useState(0);
  const [countIn, setCountIn] = useState(false);
  // Speed trainer: each pass of the loop counts; the speed steps up every few passes.
  const [trainer, setTrainer] = useState<Trainer>(() => {
    try {
      return validTrainer(JSON.parse(readPreference("trainer") ?? "null"));
    } catch {
      return DEFAULT_TRAINER;
    }
  });
  const [training, setTraining] = useState(false);
  const [laps, setLaps] = useState(0);
  const lapRef = useRef<() => void>(() => {});
  // When the setlist's next song starts by itself after its gap; null when not waiting.
  const [waitUntil, setWaitUntil] = useState<number | null>(null);
  const waitTimer = useRef(0);
  // Bumped by every cancel, so a load still in flight does not start a cancelled wait.
  const waitRequest = useRef(0);
  // Read out once as a gap starts; the countdown itself is not announced every second.
  const gapAnnouncement = useMemo(
    () =>
      waitUntil === null
        ? ""
        : `次の曲は${Math.max(1, Math.round((waitUntil - Date.now()) / 1000))}秒後に始まります`,
    [waitUntil],
  );
  // The separated channels the player mixes; null while only the recording is loaded.
  const [channels, setChannels] = useState<Channel[] | null>(null);
  const [playlists, setPlaylists] = useState<Playlist[]>(loadPlaylists);
  // The playlist being played: its songs follow one another and loop together.
  const [playlistId, setPlaylistId] = useState(
    () => readPreference("activePlaylist") ?? "",
  );
  // The open song's folder as of the latest render, for code that awaits the user
  // (a confirm dialog) and must not act on what was open before it.
  const openRoot = useRef("");
  const projectRequest = useRef(0);
  const engine = useRef<{
    ctx: AudioContext;
    player: Player;
    master: GainNode;
  } | null>(null);
  const graph = useRef<Promise<NonNullable<typeof engine.current>> | null>(
    null,
  );
  // The playback run while playing: its timing, count-in and sounds (transport.ts).
  const run = useRef<Run | null>(null);
  const advancing = useRef(false);
  // A source switch mid-playback continues at once, without counting in again.
  const lastPlayback = useRef({ playing: false, source: "original" });
  const advanceRef = useRef<() => void>(() => {});
  const toggleRef = useRef<() => void>(() => {});
  const loopBefore = useRef<"off" | "song" | "playlist">("off");
  const editShortcutRef = useRef<(key: string, shift: boolean) => boolean>(
    () => false,
  );
  const shortcutRef = useRef<(key: string, shift: boolean) => boolean>(
    () => false,
  );
  const p = data?.project;
  // What repeats: one rule for the player, the transcription sound and the trainer.
  const loop = p
    ? activeLoop(loopMode, loopStart, loopEnd, p.duration_sec)
    : null;
  openRoot.current = data?.root ?? "";
  const activePlaylist = playlists.find((list) => list.id === playlistId);
  const inPlaylist =
    activePlaylist?.items.some((item) => item.root === data?.root) ?? false;
  // A setlist with 音量を揃える plays each song at an even loudness, on top of its volume.
  const normalizing = inPlaylist && activePlaylist?.normalize === true;
  const missing = new Set(
    [...(known?.values() ?? [])]
      .filter((song) => song.status !== "ok")
      .map((song) => song.root),
  );
  const loopsPlaylist = loopMode === "playlist";
  const previousProject = setlistStep(
    activePlaylist,
    data?.root,
    -1,
    loopsPlaylist,
    missing,
  );
  const nextProject = setlistStep(
    activePlaylist,
    data?.root,
    1,
    loopsPlaylist,
    missing,
  );
  // The buttons move to another song. A setlist's one playable song has none: reopening
  // it would reset the undo history and the mixer changed by hand.
  const previousSong =
    previousProject?.root === data?.root ? undefined : previousProject;
  const nextSong = nextProject?.root === data?.root ? undefined : nextProject;
  const track = p?.tracks[trackIndex];
  const note = track?.notes.find((n) => n.id === selected);
  const shapeShift = track ? shapeOffset(track) : 0;
  const chordOffset = chordShapes ? shapeShift : 0;
  const scoreChordOffsets =
    p?.tracks.map((t) => (chordShapes ? shapeOffset(t) : 0)) ?? [];
  // Diagrams are standard-tuning shapes: valid for a guitar whose strings are all shifted
  // alike, named as played.
  const shapeRoot = (c: Chord) => (((c.root - shapeShift) % 12) + 12) % 12;
  const shapeKey = (c: Chord) => chordName(c, 0, shapeShift);
  const std = track
    ? standardTuning(track.instrument, track.tuning.length)
    : [];
  const diagram =
    track?.instrument === "guitar" &&
    chordOffset === shapeShift &&
    track.tuning.every((t, i) => t - std[i] === track.tuning[0] - std[0])
      ? (c: Chord) => {
          const list = voicings(shapeRoot(c), c.quality);
          return list[(p?.voicings[shapeKey(c)] ?? 0) % list.length];
        }
      : undefined;
  // The player names chords as heard after a key change; the score keeps the recording's.
  const keyed = (c: Chord) => ({
    ...c,
    root: (((c.root + semitones) % 12) + 12) % 12,
  });
  // A degree is the same in any key: the key change moves chord and key together.
  const playerChordName = (c: Chord) =>
    degreeNames
      ? degreeName(c, p?.key_fifths ?? 0)
      : chordName(keyed(c), semitones ? 0 : (p?.key_fifths ?? 0), chordOffset);
  const playerDiagram = diagram && ((c: Chord) => diagram(keyed(c)));
  // The chord chart follows the playback key when asked; degrees are the same in any key.
  const transpose = chordsInKey && !degreeNames ? semitones : 0;
  const sheetOffset = chordOffset - transpose;
  const sheetDiagram = transpose ? playerDiagram : diagram;
  const keyShiftLabel = (n: number) =>
    `キー${n > 0 ? "+" : "−"}${Math.abs(n)}に移調`;
  // The line above a printed or exported chord chart saying how its chords are named.
  const sheetCaption = !p
    ? ""
    : degreeNames
      ? `度数で表記（${degreeKeyLabel(p.key_fifths)}）`
      : track && chordOffset
        ? `${track.name}：${tuningLabel(track)}（押さえ方で表記）` +
          (transpose ? `・${keyShiftLabel(transpose)}` : "")
        : transpose
          ? `${keyShiftLabel(transpose)}（実音で表記）`
          : "";
  function cycleVoicing(c: Chord) {
    if (!p) return;
    const next = structuredClone(p);
    const key = shapeKey(c);
    next.voicings[key] =
      ((p.voicings[key] ?? 0) + 1) % voicings(shapeRoot(c), c.quality).length;
    void commit(next);
  }
  const mixerState = { volumes, muted, solo };
  const mixerControls: MixerControls = {
    state: mixerState,
    onMute: toggleMute,
    onSolo: toggleSolo,
    onVolume: (id, v) => setVolumes({ ...volumes, [id]: v }),
  };
  // Shown on the key button and contained in its name.
  const keyLabel = `キー ${semitones > 0 ? "+" : semitones < 0 ? "−" : "±"}${Math.abs(semitones)}`;
  // The stems that make up the mixer; a new set needs its channels rendered again.
  const stemKey = JSON.stringify(
    [...(p?.tracks ?? []), ...(p?.extra_stems ?? [])].map((t) => [
      t.id,
      t.stem,
      t.stem_offset_sec,
    ]),
  );
  // Chosen explicitly, the library shows even while the last song is still reopening.
  // Without a song, the song screen falls back to the library.
  const area =
    screen === "song" && !p ? (restoring ? null : "library") : screen;
  const showLibrary = area === "library";
  const shown = playlists.find((list) => list.id === shownPlaylist);
  const printedSetlist = playlists.find((list) => list.id === setlistPrint);
  const previewOpen = printView || !!printedSetlist;
  const issues =
    p?.tracks.reduce((n, t) => n + t.notes.filter(needsReview).length, 0) ?? 0;

  useEffect(() => {
    let active = true;
    rpc<typeof models>({ command: "status" })
      .then((models) => {
        if (active) setModels(models);
      })
      .catch((e) => {
        if (active) setError(messageOf(e));
      });
    const root = readPreference("lastProject");
    // StrictMode replays mount effects. Each restore owns its response so an
    // earlier load cannot discard edits made after the current one has opened.
    const request = ++projectRequest.current;
    if (root)
      readProject(root)
        .then((result) => {
          if (!active || request !== projectRequest.current) return;
          accept(result);
          setEnd(result.project.duration_sec);
          setLoopEnd(result.project.duration_sec);
        })
        .catch((e) => {
          if (active && request === projectRequest.current)
            setError(`前回の曲を開けません。${messageOf(e)}`);
        })
        .finally(() => {
          if (active) setRestoring(false);
        });
    return () => {
      active = false;
    };
  }, []);
  useEffect(() => {
    let dispose: (() => void) | undefined;
    let closed = false;
    void guardClose(dirty)
      .then((fn) => {
        if (closed) fn();
        else dispose = fn;
      })
      .catch((e) => setError(messageOf(e)));
    return () => {
      closed = true;
      dispose?.();
    };
  }, [dirty]);
  useEffect(() => {
    const listener = (event: BeforeUnloadEvent) => {
      if (dirty) {
        event.preventDefault();
        event.returnValue = "";
      }
    };
    window.addEventListener("beforeunload", listener);
    return () => window.removeEventListener("beforeunload", listener);
  }, [dirty]);
  // Player shortcuts work anywhere except where a key types or picks a value, or where a
  // focused control already used it (the waveform's own arrow keys).
  // Space also replaces its click on a focused button, which would repeat
  // whatever that button last did instead of toggling playback.
  useEffect(() => {
    const isSpace = (e: KeyboardEvent) =>
      e.code === "Space" && !e.metaKey && !e.ctrlKey && !e.altKey;
    const typing = (target: EventTarget | null) =>
      target instanceof HTMLElement &&
      (target.isContentEditable ||
        target.closest("input, textarea, select, dialog, [role='dialog']") !==
          null);
    const down = (e: KeyboardEvent) => {
      if (e.defaultPrevented || typing(e.target)) return;
      if (isSpace(e)) {
        e.preventDefault();
        if (!e.repeat) toggleRef.current();
      } else if (
        !e.metaKey &&
        !e.ctrlKey &&
        !e.altKey &&
        shortcutRef.current(e.key, e.shiftKey)
      )
        e.preventDefault();
      else if (
        (e.metaKey || e.ctrlKey) &&
        !e.altKey &&
        editShortcutRef.current(e.key.toLowerCase(), e.shiftKey)
      )
        e.preventDefault();
    };
    const up = (e: KeyboardEvent) => {
      if (isSpace(e) && !typing(e.target)) e.preventDefault();
    };
    window.addEventListener("keydown", down);
    window.addEventListener("keyup", up);
    return () => {
      window.removeEventListener("keydown", down);
      window.removeEventListener("keyup", up);
    };
  }, []);
  useEffect(() => {
    setSelected("");
    setPage(0);
  }, [trackIndex]);
  useEffect(() => {
    if (area === "playlist" && !shown) setScreen("library");
  }, [area, shown]);
  // Titles, lengths and missing songs of the playlist shown and the one being played.
  const playlistRoots = JSON.stringify([
    ...new Set(
      [...(shown?.items ?? []), ...(activePlaylist?.items ?? [])].map(
        (i) => i.root,
      ),
    ),
  ]);
  useEffect(() => {
    void checkSongs(JSON.parse(playlistRoots));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [playlistRoots, area]);
  useEffect(() => {
    // Undo is offered right after a delete, on the library where it happened.
    if (!showLibrary) setTrashed(null);
  }, [showLibrary]);
  useEffect(() => {
    if (area === "settings") void loadStorage();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [area]);
  useEffect(() => {
    if (showLibrary) void loadLibrary();
    // Re-read on every visit: songs change while one is open.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [showLibrary]);
  const dropRef = useRef<(paths: string[]) => void>(() => {});
  dropRef.current = (paths) => {
    if (foregroundBusy) return;
    void openAudio(paths);
  };
  useEffect(() => {
    let dispose = () => {};
    let closed = false;
    void onFileDrop({
      over: setDropping,
      drop: (paths) => {
        if (paths.length) dropRef.current(paths);
      },
    }).then((fn) => {
      if (closed) fn();
      else dispose = fn;
    });
    return () => {
      closed = true;
      dispose();
    };
  }, []);
  // Runs one job at a time (see jobs.ts). A cancellable job passes jobs.id to the
  // worker, so 中止 stops it; the others (saving, exporting) cannot be stopped part way.
  // True when the job ran and succeeded; a failure is shown.
  async function action(
    fn: () => Promise<void>,
    canCancel = false,
    navigation = false,
  ) {
    const outcome = await jobs.run(
      async () => {
        setError("");
        setNotice("");
        setProgress({});
        try {
          await fn();
          return true;
        } catch (e) {
          setError(messageOf(e));
          return false;
        }
      },
      {
        cancellable: canCancel,
        song: navigation ? undefined : openRoot.current,
      },
    );
    return outcome === true;
  }
  function accept(result: Result) {
    setData(result);
    // Each song plays at its own volume, a setlist's next song included.
    setMasterVolume(result.volume ?? 1);
    setRecovery(null);
    setTrackIndex(0);
    setPage(0);
    setSelected("");
    setChordTick(null);
    setSyncingLyrics(false);
    setEdits(freshHistory());
    setMode(String(result.project.analysis.mode ?? "auto"));
    setInstrument(String(result.project.analysis.instrument ?? "auto"));
    const savedRhythm = result.project.analysis.rhythm;
    setRhythm(
      savedRhythm === "straight" || savedRhythm === "triplet"
        ? savedRhythm
        : "auto",
    );
    writePreference("lastProject", result.root);
  }
  async function readProject(root: string) {
    const request = projectRequest.current;
    setRecovery(null);
    try {
      const loaded = await rpc<Result>({ command: "load", root });
      // A load started before analysis finished can return the previous revision.
      const completed = completedAnalysis.current;
      return completed?.root === loaded.root &&
        completed.project.revision > loaded.project.revision
        ? completed
        : loaded;
    } catch (error) {
      const candidate = await rpc<Recovery | null>({
        command: "recovery_info",
        root,
      }).catch(() => null);
      if (request === projectRequest.current) setRecovery(candidate);
      throw error;
    }
  }
  function persistPlaylists(next: Playlist[]) {
    try {
      savePlaylists(next);
      setPlaylists(next);
      return true;
    } catch {
      setError(
        "プレイリストを保存できません。端末の空き容量を確認してください",
      );
      return false;
    }
  }
  /** Makes `id` the playlist being played, or none. */
  function playFrom(id: string) {
    writePreference("activePlaylist", id);
    setPlaylistId(id);
    if (!id && loopMode === "playlist") setLoopMode("off");
  }
  function changePlaylist(id: string, change: (list: Playlist) => Playlist) {
    return persistPlaylists(
      playlists.map((l) => (l.id === id ? change(l) : l)),
    );
  }
  function setNormalize(id: string, on: boolean) {
    changePlaylist(id, ({ normalize: _, ...list }) =>
      on ? { ...list, normalize: true } : list,
    );
  }
  function undoRemove() {
    if (!removed) return;
    const { listId, index, item, loop } = removed;
    if (
      !changePlaylist(listId, (l) =>
        l.items.some((i) => i.root === item.root)
          ? l
          : {
              ...l,
              items: [
                ...l.items.slice(0, index),
                item,
                ...l.items.slice(index),
              ],
            },
      )
    )
      return;
    if (loop) setLoopMode(loop);
    setRemoved(null);
    setNotice("");
  }
  function createPlaylist() {
    const list: Playlist = {
      id: crypto.randomUUID(),
      name: newPlaylistName(playlists),
      items: [],
    };
    if (!persistPlaylists([...playlists, list])) return;
    setShownPlaylist(list.id);
    setNameNewPlaylist(true);
    setScreen("playlist");
  }
  /** Writes the playlist and its songs into a new folder, to open on another Mac or the iPhone. */
  async function exportPlaylist(list: Playlist) {
    const destination = await chooseFolder();
    if (!destination) return;
    await action(async () => {
      const { path, skipped } = await rpc<{ path: string; skipped: string[] }>({
        command: "export_playlist",
        name: list.name,
        items: list.items,
        normalize: list.normalize === true,
        destination,
      });
      setNotice(
        `「${list.name}」を曲ごと書き出しました：${path}` +
          (skipped.length
            ? `（見つからない${skipped.length}曲は含めていません）`
            : ""),
      );
    });
  }
  /** Copies the songs of an exported playlist into the library and adds the playlist. */
  async function importPlaylist() {
    const source = await choosePlaylistBundle();
    if (!source) return;
    await action(async () => {
      const result = await rpc<{
        name: string;
        items: unknown[];
        failures: string[];
        normalize?: boolean;
      }>({
        command: "import_playlist",
        source,
        folder: await projectsFolder(),
      });
      const list = importedPlaylist(
        playlists,
        result.name,
        result.items,
        result.normalize === true,
      );
      await loadLibrary();
      if (!persistPlaylists([...playlists, list])) return;
      showPlaylist(list.id);
      if (result.failures.length)
        setError(
          `${result.failures.length}曲を読み込めませんでした\n${result.failures.join("\n")}`,
        );
      else
        setNotice(`「${list.name}」を読み込みました（${list.items.length}曲）`);
    });
  }
  // Moving to another screen drops the previous screen's notice.
  function go(next: typeof screen) {
    setNotice("");
    setScreen(next);
  }
  function showPlaylist(id: string) {
    setShownPlaylist(id);
    setNameNewPlaylist(false);
    go("playlist");
  }
  async function deletePlaylist(list: Playlist) {
    if (!(await confirmPlaylistDelete(list.name))) return;
    if (!persistPlaylists(playlists.filter((l) => l.id !== list.id))) return;
    if (playlistId === list.id) playFrom("");
    // Undoing a removal from a deleted playlist could not bring the song back.
    setRemoved(null);
    go("library");
  }
  function removeFromPlaylist(list: Playlist, root: string) {
    const index = list.items.findIndex((item) => item.root === root);
    if (index < 0) return;
    if (
      !changePlaylist(list.id, (l) => ({
        ...l,
        items: l.items.filter((item) => item.root !== root),
      }))
    )
      return;
    const message = `「${list.items[index].title}」をプレイリストから外しました`;
    setNotice(message);
    const endsLoop =
      playlistId === list.id && root === data?.root && loopMode === "playlist";
    setRemoved({
      notice: message,
      listId: list.id,
      index,
      item: list.items[index],
      loop: endsLoop ? "playlist" : undefined,
    });
    if (endsLoop) setLoopMode("off");
  }
  function addCurrentTo(list: Playlist) {
    if (!data) return;
    if (
      !changePlaylist(list.id, (l) =>
        addProject(l, {
          root: data.root,
          title: data.project.title,
          duration_sec: data.project.duration_sec,
        }),
      )
    )
      return;
    setNotice(`「${data.project.title}」を「${list.name}」に追加しました`);
  }
  /** Reads the library's view of these songs: current titles, and which are gone. */
  async function checkSongs(roots: string[]) {
    if (!roots.length) return;
    try {
      const { songs } = await rpc<{ songs: Song[] }>({
        command: "library",
        folder: await projectsFolder(),
        roots,
      });
      setKnown((old) => {
        const next = new Map(old);
        for (const song of songs) next.set(song.root, song);
        return next;
      });
    } catch {
      // Without the check every song counts as present, as before.
    }
  }
  function openFromPlaylist(list: Playlist, root: string) {
    if (root === data?.root) {
      cancelWait();
      playFrom(list.id);
      const practice = list.items.find((i) => i.root === root)?.practice;
      if (practice) applyItemPractice(data.project, practice);
      setScreen("song");
      return;
    }
    void loadProject(root, false, false, undefined, list.id);
  }
  function playPlaylist(list: Playlist) {
    const first = firstPlayable(list, "first", missing);
    if (!first) return;
    if (first.root === data?.root) {
      cancelWait();
      playFrom(list.id);
      if (first.practice) applyItemPractice(data.project, first.practice);
      setScreen("song");
      seek(0);
      setPlaying(true);
      return;
    }
    void loadProject(first.root, true, false, undefined, list.id);
  }
  async function loadStorage() {
    setStorageLoading(true);
    setStorageError(false);
    try {
      const where = await projectsFolder();
      setFolder(where);
      setStorage(await rpc<Storage>({ command: "storage", folder: where }));
    } catch {
      setStorageError(true);
    } finally {
      setStorageLoading(false);
    }
  }
  function prepareModel(name: ModelName) {
    const command = {
      separation: "setup",
      lyrics: "lyrics_setup",
      harmony: "harmony_setup",
      roformer: "roformer_setup",
      guitar: "guitar_setup",
    }[name];
    const label = MODELS.find((m) => m.name === name)!.label;
    void action(async () => {
      setModels(await rpc({ command }, setProgress, jobs.id));
      setNotice(`${label}のモデルの準備ができました`);
    }, true);
  }
  async function removeModel(name: ModelName, label: string, size: number) {
    if (jobs.analysis) {
      setError("解析が完了してからモデルを削除してください");
      return;
    }
    if (
      !(await confirmAction(
        `${label}のモデルを削除しますか？ 使うときにもう一度ダウンロードします（約${sizeLabel(size)}）。`,
        "削除",
      ))
    )
      return;
    await action(async () => {
      try {
        setModels(await rpc({ command: "remove_model", name }));
      } catch {
        throw new Error(`${label}のモデルを削除できません。`);
      }
      setNotice(`${label}のモデルを削除しました`);
    });
  }
  async function clearPractice() {
    await action(async () => {
      const { freed } = await rpc<{ freed: number }>({
        command: "clear_practice",
        folder: await projectsFolder(),
        keep: data?.root ?? null,
      });
      setNotice(`${sizeLabel(freed)}を削除しました`);
    });
    await loadStorage();
  }
  async function emptyTrash() {
    if (!storage) return;
    if (
      !(await confirmAction(
        `ごみ箱の${storage.trash_songs}曲を完全に削除しますか？ 元に戻せません。`,
        "削除",
      ))
    )
      return;
    await action(async () => {
      const { freed } = await rpc<{ freed: number }>({
        command: "empty_trash",
        folder: await projectsFolder(),
      });
      setTrashed(null);
      setNotice(`ごみ箱を空にしました（${sizeLabel(freed)}）`);
    });
    await loadStorage();
  }
  function toggleMute(id: string) {
    if (!p) return;
    const next = muted.includes(id)
      ? muted.filter((v) => v !== id)
      : [...muted, id];
    setMuted(next);
    // Muted instruments carry over to the next song of a playlist.
    setMutedInstruments(instrumentsOf(p.tracks, next));
  }
  /** Every part heard at full volume, for a song whose parts are new. */
  function resetMixer() {
    setMuted([]);
    setMutedInstruments([]);
    setSolo(null);
    setVolumes({});
  }
  function toggleSolo(id: string) {
    setSolo(solo === id ? null : id);
  }
  function cancelWait() {
    waitRequest.current++;
    clearTimeout(waitTimer.current);
    setWaitUntil(null);
  }
  /** Plays at `until` unless the wait is cancelled first. */
  function armWait(until: number, request: number) {
    waitTimer.current = window.setTimeout(
      () => {
        if (request !== waitRequest.current) return;
        setWaitUntil(null);
        setPlaying(true);
      },
      Math.max(0, until - Date.now()),
    );
  }
  // Stopping also stops the setlist's next song from starting after its gap.
  function stopPlayback() {
    cancelWait();
    setPlaying(false);
  }
  /** A song started from its setlist plays with the settings saved for it there. */
  function applyItemPractice(project: Project, practice: PracticeSettings) {
    const state = applyPractice(
      practice.mixer,
      project.tracks,
      project.extra_stems ?? [],
    );
    setMuted(state.muted);
    // What was applied carries over to the next song without settings.
    setMutedInstruments(instrumentsOf(project.tracks, state.muted));
    setSolo(state.solo);
    setVolumes(state.volumes);
    setCountIn(practice.gap.countIn);
  }
  const currentItem = inPlaylist
    ? activePlaylist?.items.find((item) => item.root === data?.root)
    : undefined;
  function savePractice(gap: PracticeSettings["gap"]) {
    if (!p || !activePlaylist || !currentItem) return;
    const practice = {
      mixer: capturePractice(mixerState, p.tracks, p.extra_stems ?? []),
      gap,
    };
    if (
      changePlaylist(activePlaylist.id, (l) =>
        setPractice(l, currentItem.root, practice),
      )
    )
      setNotice("この曲の設定を保存しました");
  }
  async function loadProject(
    root: string,
    autoplay = false,
    preserveMixer = false,
    recoveryToken?: string,
    // The playlist the song is opened from; it becomes the one being played.
    playlist?: string,
    // Seconds to wait before playing, counted from now: the setlist's gap.
    gap = 0,
    // Advancing by itself leaves whatever screen is open, e.g. a name being typed.
    stay = false,
  ) {
    const until = Date.now() + gap * 1000;
    if (foregroundBusy || (dirty && !(await confirmDiscard()))) return;
    cancelWait();
    const request = waitRequest.current;
    // Started from its setlist: opened from it, or moved to within it.
    const practice = (
      playlist
        ? playlists.find((list) => list.id === playlist)
        : preserveMixer
          ? activePlaylist
          : undefined
    )?.items.find((item) => item.root === root)?.practice;
    if (gap) setWaitUntil(until);
    let waiting = false;
    const nextMutedInstruments = preserveMixer ? mutedInstruments : [];
    const soloInstrument = preserveMixer
      ? p?.tracks.find((track) => track.id === solo)?.instrument
      : undefined;
    const nextSource = preserveMixer ? source : "original";
    projectRequest.current++;
    setPlaying(false);
    await action(
      async () => {
        const result = recoveryToken
          ? await rpc<Result>({
              command: "recover",
              root,
              token: recoveryToken,
            })
          : await readProject(root);
        const nextMuted = partsPlaying(
          result.project.tracks,
          nextMutedInstruments,
        );
        const soloTrack = result.project.tracks.find(
          (track) => track.instrument === soloInstrument,
        );
        accept(result);
        if (!stay) setScreen("song");
        setStart(0);
        setEnd(result.project.duration_sec);
        setLoopStart(0);
        setLoopEnd(result.project.duration_sec);
        playhead.set(0);
        setShowAnalysis(!result.project.tracks.length);
        // Without parts there is nothing to synthesise.
        setSource(result.project.tracks.length ? nextSource : "original");
        // Key and loop span belong to the song they were set for; the speed carries on.
        // A range loop gives way to the loop it replaced, as leaving it with L does.
        setSemitones(0);
        const playedList = playlist
          ? playlists.find((list) => list.id === playlist)
          : activePlaylist;
        const replaced =
          loopBefore.current === "playlist" &&
          !playedList?.items.some((item) => item.root === result.root)
            ? "off"
            : loopBefore.current;
        setLoopMode((m) => (m === "range" ? replaced : m));
        setMuted(nextMuted);
        setMutedInstruments(nextMutedInstruments);
        setSolo(soloTrack?.id ?? null);
        setVolumes({});
        if (recoveryToken)
          setNotice(
            "直前の保存版から復旧しました。譜面を確認して編集を続けられます",
          );
        if (practice) applyItemPractice(result.project, practice);
        if (playlist) playFrom(playlist);
        // A song from outside the playing playlist ends it.
        else if (
          !activePlaylist?.items.some((item) => item.root === result.root)
        )
          playFrom("");
        // A stop pressed while the song loaded holds: no wait, no playing.
        if (gap) {
          if (request !== waitRequest.current) return;
          waiting = true;
          armWait(until, request);
        } else if (autoplay && request === waitRequest.current)
          setPlaying(true);
      },
      false,
      true,
    );
    if (gap && !waiting && request === waitRequest.current) setWaitUntil(null);
  }
  // Called at the end of the song; loops are played by the player itself.
  advanceRef.current = () => {
    if (advancing.current) return;
    setPlaying(false);
    playhead.set(p?.duration_sec ?? 0);
    const next = nextProject;
    if (!next || foregroundBusy) return;
    const gap = next.practice?.gap.seconds ?? 0;
    if (next.root === data?.root) {
      // A setlist looping on its one playable song replays it without reloading,
      // which would reset the undo history and the mixer changed by hand.
      seek(0);
      cancelWait();
      const until = Date.now() + gap * 1000;
      if (gap) setWaitUntil(until);
      // Playing again from the timer, after the stop above has taken effect: set in
      // the same handler, the two would merge into no change and nothing would play.
      armWait(until, waitRequest.current);
      return;
    }
    if (dirty) {
      setNotice("未保存の変更があります。保存してから次の曲へ進んでください");
      return;
    }
    advancing.current = true;
    void loadProject(
      next.root,
      true,
      true,
      undefined,
      undefined,
      gap,
      true,
    ).finally(() => {
      advancing.current = false;
    });
  };
  function togglePlayback() {
    if (waitUntil !== null) {
      // Pausing during the gap stays at the start of the next song.
      cancelWait();
      return;
    }
    const from =
      playing || !p
        ? null
        : resumePosition(playhead.get(), p.duration_sec, loop);
    if (from !== null) seek(from);
    setPlaying((v) => !v);
  }
  toggleRef.current = () => {
    if (p && (!foregroundBusy || waitUntil !== null)) togglePlayback();
  };
  function stepBar(direction: -1 | 1) {
    const to = p && barTarget(p, playhead.get(), direction);
    if (to !== undefined) seek(to);
  }
  function stepSection(direction: -1 | 1) {
    const to = p && sectionTarget(p, playhead.get(), direction);
    if (to !== undefined) seek(to);
  }
  lapRef.current = () => {
    if (!training) return;
    const next = laps + 1;
    setLaps(next);
    setRate(trainerRate(trainer, next));
  };
  function startTraining(settings: Trainer) {
    const t = validTrainer(settings);
    setTrainer(t);
    writePreference("trainer", JSON.stringify(t));
    setLaps(0);
    setTraining(true);
    setRate(t.start);
    // Passes are counted on a loop: repeat the selected span, else the whole song.
    if (loopMode !== "range" && loopMode !== "song") {
      if (loopable(loopStart, loopEnd)) {
        loopBefore.current = loopMode;
        setLoopMode("range");
      } else setLoopMode("song");
    }
  }
  function changeRate(delta: number) {
    setRate((r) =>
      Math.min(1.5, Math.max(0.5, Number((r + delta).toFixed(2)))),
    );
  }
  // Returns whether the key was a shortcut, so its default action is skipped.
  shortcutRef.current = (key, shift) => {
    if (!p) return false;
    // With a note selected in the score, keys correct it (see noteKeys.ts).
    if (area === "song" && view === "score" && note && !printView) {
      const keyed = noteKeyAction(key, shift);
      if (keyed && noteKey(keyed)) return true;
    }
    const direction = { ArrowLeft: -1, ArrowRight: 1 }[key] as
      -1 | 1 | undefined;
    if (direction) {
      if (shift) stepSection(direction);
      else stepBar(direction);
    } else if (key === "Home") seek(homePosition(loop));
    else if (key === "PageUp" || key === "PageDown") {
      // The bars before or after the selected ones, as the arrows under the waveform.
      const to = span && shiftSpan(p, span, key === "PageUp" ? -1 : 1);
      if (!to) return false;
      loopSpan(to.start, to.end);
    } else if (key === "[") changeRate(-0.05);
    else if (key === "]") changeRate(0.05);
    else if (key === "l" || key === "L") {
      // Leaving the range loop returns to the loop it replaced, e.g. the playlist's.
      if (loopMode === "range")
        setLoopMode(
          loopBefore.current === "playlist" && !inPlaylist
            ? "off"
            : loopBefore.current,
        );
      else {
        loopBefore.current = loopMode;
        setLoopMode("range");
      }
    } else return false;
    return true;
  };
  // ⌘Z, ⇧⌘Z and ⌘S do what the song's 元に戻す, やり直す and 保存 buttons do, and only
  // when those could be pressed. Outside a text field only: there the keys edit the text.
  editShortcutRef.current = (key, shift) => {
    if (area !== "song" || !p || printView) return false;
    if (key === "s") {
      if (!busy && dirty) void saveProject();
    } else if (key === "z") {
      if (!busy && (shift ? edits.future : edits.past).length)
        void travel(!shift);
    } else return false;
    return true;
  };
  async function openAudio(dropped?: string[]) {
    if (dirty && !(await confirmDiscard())) return;
    const paths = dropped ?? (await chooseAudio());
    if (!paths.length) return;
    // Like opening a saved song: the new recording must not start by itself.
    stopPlayback();
    projectRequest.current++;
    if (paths.length === 1) {
      await action(
        () => importAudio(paths[0], setProgress, () => {}, true).then(() => {}),
        true,
        true,
      );
      return;
    }
    const results: BatchResult[] = [];
    await action(async () => {
      for (const [index, path] of paths.entries()) {
        if (jobs.stopped) break;
        // Each file is its own job, so 中止 reaches the one in progress.
        if (index) jobs.renew();
        const report = (value: Progress) =>
          setProgress({
            ...value,
            message: batchProgress(index, paths.length, path, value.message),
          });
        report({ fraction: 0 });
        let added = false;
        try {
          const transcribed = await importAudio(path, report, () => {
            added = true;
          });
          results.push({
            path,
            status: transcribed ? "transcribed" : "imported",
          });
        } catch (e) {
          if (jobs.stopped) {
            // A song stopped while transcribing is kept, untranscribed.
            if (added) results.push({ path, status: "imported" });
            break;
          }
          results.push({
            path,
            status: added ? "transcribe-failed" : "failed",
            reason: messageOf(e),
          });
        }
      }
      const summary = batchSummary(results, paths.length, jobs.stopped);
      setNotice(summary.text);
      if (summary.failures.length) setError(summary.failures.join("\n"));
      // The new songs are listed together; the last one stays open in the sidebar.
      setScreen("library");
      void loadLibrary();
    }, true);
  }
  /**
   * Imports one recording and opens it; transcribes it at once with the default settings
   * when the separation model is ready. True when it was transcribed. `added` runs once
   * the song is saved in the library, before transcribing.
   */
  async function importAudio(
    path: string,
    report: (value: Progress) => void,
    added: () => void = () => {},
    background = false,
  ) {
    const result = await rpc<Result>(
      { command: "import", source: path, root: await newRoot() },
      report,
      jobs.id,
    );
    added();
    accept(result);
    setScreen("song");
    playFrom("");
    setStart(0);
    setEnd(result.project.duration_sec);
    setLoopStart(0);
    setLoopEnd(result.project.duration_sec);
    playhead.set(0);
    setShowAnalysis(true);
    setSource("original");
    resetMixer();
    setSemitones(0);
    setLoopMode("off");
    // Opening a recording separates and transcribes it at once with the default
    // settings; they stay available for a second pass.
    if (!models.separation) return false;
    if (background) {
      void backgroundAnalysis(
        result,
        {
          mode: "auto",
          instrument: "auto",
          start_sec: 0,
          end_sec: result.project.duration_sec,
          onset_threshold: threshold,
          rhythm: "auto",
        },
        true,
      );
      return false;
    }
    try {
      await transcribe(
        result.root,
        {
          mode: "auto",
          instrument: "auto",
          start_sec: 0,
          end_sec: result.project.duration_sec,
          onset_threshold: threshold,
          rhythm: "auto",
        },
        result.project.revision,
        report,
      );
      return true;
    } catch (e) {
      if (!jobs.stopped) throw e;
      setNotice(AUTOMATIC_STOPPED);
      // A batch sees jobs.stopped and does not go on to the next file.
      return false;
    }
  }
  async function openProject() {
    const root = await chooseProject();
    if (!root) return;
    await loadProject(root);
  }
  async function loadLibrary() {
    setLibraryLoading(true);
    setLibraryError("");
    let folder = "";
    try {
      folder = await projectsFolder();
      const { songs } = await rpc<{ songs: Song[] }>({
        command: "library",
        folder,
      });
      setSongs(songs);
    } catch {
      setLibraryError(
        `曲の一覧を読み込めません。保存先フォルダ（${folder}）の権限と空き容量を確認してください。`,
      );
    } finally {
      setLibraryLoading(false);
    }
  }
  async function trashSong(song: Song) {
    if (jobs.analysing(song.root)) {
      setError("解析中の曲は削除できません。解析の完了後に削除してください");
      return;
    }
    const title = song.title ?? "読めない曲";
    if (!(await confirmTrash(title))) return;
    // A setlist can move on to this song while the dialog is open; its folder must
    // stay while it is open, or its edits could no longer be saved.
    if (openRoot.current === song.root || jobs.analysing(song.root)) {
      setError(
        `「${title}」は開いているため削除できません。別の曲を開いてから削除してください。`,
      );
      return;
    }
    try {
      const folder = await projectsFolder();
      const { token } = await rpc<{ token: string }>({
        command: "trash",
        folder,
        root: song.root,
      });
      setTrashed({ folder, token, title });
    } catch {
      setError(
        `「${title}」を削除できません。保存先フォルダの権限を確認してください。`,
      );
    }
    await loadLibrary();
    // The setlist being played skips a song deleted while it plays.
    void checkSongs(JSON.parse(playlistRoots));
  }
  async function restoreSong() {
    if (!trashed) return;
    try {
      await rpc({
        command: "restore",
        folder: trashed.folder,
        token: trashed.token,
      });
      setTrashed(null);
    } catch (e) {
      setError(messageOf(e));
    }
    await loadLibrary();
    void checkSongs(JSON.parse(playlistRoots));
  }
  function addSongToPlaylist(song: Song, list: Playlist) {
    const item: PlaylistItem = {
      root: song.root,
      title: song.title ?? "",
      duration_sec: song.duration_sec ?? 0,
    };
    if (
      persistPlaylists(
        playlists.map((l) => (l.id === list.id ? addProject(l, item) : l)),
      )
    )
      setNotice(`「${item.title}」を「${list.name}」に追加しました`);
  }
  /** Sets the open song's volume, saved with the song once the slider rests. */
  function changeVolume(volume: number) {
    setMasterVolume(volume);
    window.clearTimeout(volumeSave.current);
    const root = data?.root;
    if (!root) return;
    volumeSave.current = window.setTimeout(() => {
      rpc({ command: "volume", root, volume }).catch((e) =>
        setError(messageOf(e)),
      );
    }, 300);
  }
  async function saveProject() {
    if (!data) return;
    await action(async () => {
      const result = await rpc<Result>({
        command: "save",
        root: data.root,
        project: data.project,
        expected_revision: data.project.revision,
      });
      setData(result);
      setEdits(markSaved);
      setNotice("曲を保存しました");
    });
  }
  async function commit(next: Project) {
    if (!data || !p) return false;
    return action(async () => {
      const result = await rpc<Result>({
        command: "fingering",
        root: data.root,
        project: next,
      });
      setEdits((h) => recordEdit(h, p));
      setData(result);
    });
  }
  function deleteNote(selectNext: boolean) {
    if (!p || !note || !track) return;
    const next = withoutNote(p, trackIndex, note);
    // The keys keep going through the list: the next note is selected.
    const ids = filtered.map((n) => n.id);
    const after = steppedNote(ids, note.id, 1);
    setSelected(selectNext && after && after !== note.id ? after : "");
    void commit(next);
  }
  // Applies a note key to the selected note. Returns whether the key did something,
  // so a key that does not apply (a bend on a drum) keeps its usual meaning.
  function noteKey(keyed: NoteKeyAction, queued = false) {
    if (!p || !note || !track) return false;
    // An edit recomputes the fingering, which takes a moment on a long song: keys
    // pressed meanwhile wait their turn instead of being lost or applied out of order.
    if (busy || (!queued && queuedKeys.current.length)) {
      if (queuedKeys.current.length < 16) queuedKeys.current.push(keyed);
      return true;
    }
    const strings = fretted(track.instrument);
    if (keyed.kind === "step") {
      const ids = filtered.map((n) => n.id);
      const id = steppedNote(ids, note.id, keyed.direction);
      if (!id) return false;
      selectNote(id);
      setPage(Math.floor(ids.indexOf(id) / 40));
      return true;
    }
    if (keyed.kind === "pitch") {
      if (track.instrument === "drums") return false;
      const pitch = note.pitch + keyed.semitones;
      if (pitch < PITCH_RANGE[0] || pitch > PITCH_RANGE[1]) {
        setError(
          `音域（MIDI ${PITCH_RANGE[0]}〜${PITCH_RANGE[1]}）の外へは移調できません`,
        );
        return true;
      }
      void editNote({ pitch });
    } else if (keyed.kind === "confirm") {
      if (!needsReview(note) || (strings && note.string === null)) return false;
      void editNote({ warning: null });
    } else if (keyed.kind === "delete") deleteNote(true);
    else if (!strings) return false;
    else if (keyed.kind === "bend") {
      if (note.dead) return true;
      void editNote({ bend: nextBend(note.bend) });
    } else
      void editNote(
        techniqueChange(
          note,
          keyed.technique,
          !techniqueOn(note, keyed.technique),
        ),
      );
    return true;
  }
  // Applies the oldest waiting note key once nothing runs; each turn re-renders with
  // the edited song and selection before the next. A failed edit drops the rest.
  useEffect(() => {
    if (error) queuedKeys.current = [];
    if (busy || !queuedKeys.current.length) return;
    noteKey(queuedKeys.current.shift()!, true);
    setKeyTurn((t) => t + 1);
    // noteKey reads the current render's song; the turn counter re-runs this.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [busy, keyTurn, error]);
  function editNote(values: Partial<Note>) {
    if (!p || !note) return false;
    const edited = withNoteValues(p, trackIndex, note.id, values);
    if ("error" in edited) {
      setError(edited.error);
      return false;
    }
    return commit(edited.project);
  }
  async function travel(undo: boolean) {
    if (!data || !p) return;
    const stack = undo ? edits.past : edits.future;
    const next = stack.at(-1);
    if (!next) return;
    await action(async () => {
      const restored = { ...next, revision: p.revision };
      const result = await rpc<Result>({
        command: "render",
        root: data.root,
        project: restored,
      });
      setEdits((h) => (undo ? undoEdit(h, p) : redoEdit(h, p)));
      setData(result);
    });
  }
  // A job reads the song from its folder: unsaved edits are saved first. Returns the
  // revision the job starts from. Called within action().
  async function saveForJob() {
    if (!data) throw new Error("曲が開かれていません");
    if (!dirty) return data.project.revision;
    const result = await rpc<Result>({
      command: "save",
      root: data.root,
      project: data.project,
      expected_revision: data.project.revision,
    });
    setData(result);
    setEdits(markSaved);
    return result.project.revision;
  }
  async function transcribe(
    root: string,
    options: Record<string, unknown>,
    revision: number,
    report: (value: Progress) => void = setProgress,
  ) {
    const result = await savingJob<Result>(
      { command: "analyze", root, options },
      revision,
      report,
      jobs.id,
    );
    accept(result);
    setShowAnalysis(false);
    resetMixer();
    setNotice("採譜しました。原音を聴きながら要確認の音を修正してください");
  }
  async function analyze() {
    if (!data || jobs.analysis) return;
    let saved = data;
    const ready = await action(async () => {
      const revision = await saveForJob();
      saved = { ...data, project: { ...data.project, revision } };
    });
    if (!ready) return;
    await backgroundAnalysis(saved, {
      mode,
      instrument,
      start_sec: start,
      end_sec: end,
      onset_threshold: threshold,
      rhythm,
    });
  }
  async function backgroundAnalysis(
    song: Result,
    options: Record<string, unknown>,
    automatic = false,
  ) {
    const title = song.project.title;
    await jobs
      .analyse(song.root, title, async (task) => {
        setAnalysisProgress({});
        setError("");
        const result = await savingJob<Result>(
          { command: "analyze", root: task.root, options },
          song.project.revision,
          setAnalysisProgress,
          task.id,
        );
        completedAnalysis.current = result;
        // Completing a background job must never switch the user's current song.
        if (openRoot.current === task.root) {
          accept(result);
          setShowAnalysis(false);
          resetMixer();
        }
        setNotice("採譜しました。原音を聴きながら要確認の音を修正してください");
        void loadLibrary();
      })
      .catch((e) => {
        if (automatic && jobs.analysisStopped) setNotice(AUTOMATIC_STOPPED);
        else setError(`「${title}」: ${messageOf(e)}`);
      });
  }
  async function splitVocals() {
    if (!data) return;
    await action(async () => {
      const revision = await saveForJob();
      const result = await savingJob<Result>(
        { command: "harmony", root: data.root },
        revision,
        setProgress,
        jobs.id,
      );
      setData(result);
      setEdits(freshHistory());
      // The split downloads its model the first time.
      setModels(await rpc<ModelStatus>({ command: "status" }));
      setNotice(
        "ボーカルをメインとコーラスに分けました。ミキサーで別々に調整できます",
      );
    }, true);
  }
  async function recognizeLyrics() {
    if (!data) return;
    await action(async () => {
      const revision = await saveForJob();
      const result = await savingJob<Result>(
        { command: "lyrics", root: data.root, language: lyricsLanguage },
        revision,
        setProgress,
        jobs.id,
      );
      setData(result);
      setEdits(freshHistory());
      setNotice(
        result.project.lyrics?.length
          ? "歌詞を認識しました。行をダブルクリックすると修正できます"
          : "歌詞を認識できませんでした。ボーカルを含む音源か確認してください",
      );
    }, true);
  }
  function editLyrics(change: (lines: LyricLine[]) => LyricLine[]) {
    if (!p) return;
    void commit({ ...structuredClone(p), lyrics: change(p.lyrics ?? []) });
  }
  function loopSpan(a: number, b: number) {
    const start = Number(a.toFixed(2));
    const end = Number(b.toFixed(2));
    // Too short to loop; the player needs a span to repeat.
    if (!loopable(start, end)) return;
    setLoopStart(start);
    setLoopEnd(end);
    if (loopMode !== "range") loopBefore.current = loopMode;
    setLoopMode("range");
    // The player reads a seek against its loop; the effect would send this one too late,
    // and a start past the old loop's end would go back to the old loop's start.
    engine.current?.player.setLoop([start, end]);
    seek(a);
  }
  // The preview is modal: focus goes in when it opens and back to 書き出し when it closes.
  useEffect(() => {
    if (printView) printChoice.current?.focus();
  }, [printView]);
  function openSetlistPrint(id: string) {
    setlistReturn.current = document.activeElement as HTMLElement | null;
    setSetlistPrint(id);
  }
  function closeSetlistPrint() {
    setSetlistPrint(null);
    requestAnimationFrame(() => setlistReturn.current?.focus());
  }
  function closePrint() {
    setPrintView(false);
    requestAnimationFrame(() => exportSummary.current?.focus());
  }
  async function exportAudio(kind: AudioExport) {
    if (!p || !data || !channels) return;
    const range = kind === "span" ? span : null;
    if (kind === "span" && !range) return;
    const destination =
      kind === "stems"
        ? await chooseFolder()
        : await chooseExport(
            `${p.title} - ${range ? `${timeLabel(range.start)}〜${timeLabel(range.end)}`.replace(/:/g, "_") : "ミックス"}`,
            "wav",
          );
    if (!destination) return;
    await action(async () => {
      if (kind === "stems") {
        const { paths } = await rpc<{ paths: string[] }>({
          command: "export_stems",
          root: data.root,
          destination,
        });
        setNotice(`分離音を${paths.length}ファイル書き出しました`);
        return;
      }
      const gains = channelGains(channels, mixerState);
      await rpc({
        command: "export_mix",
        root: data.root,
        gains: Object.fromEntries(
          channels.map((c, i) => [c.id, gains[i] * masterVolume]),
        ),
        semitones,
        speed: rate,
        ...(range && { span: [range.start, range.end] }),
        destination,
      });
      const as = `現在の音量・キー・速度（${rate.toFixed(2)}倍）で`;
      setNotice(
        range
          ? `${as}${timeLabel(range.start)}〜${timeLabel(range.end)}のミックスを書き出しました`
          : `${as}ミックスを書き出しました`,
      );
    });
  }
  async function exportFile(format: ExportFormat) {
    if (!p || !data) return;
    const { extension, label, suffix } = EXPORTS[format];
    const tabTrack = format === "tab" ? track : undefined;
    const destination = await chooseExport(
      p.title + (tabTrack ? ` - ${tabTrack.name}` : suffix),
      extension,
    );
    if (!destination) return;
    await action(async () => {
      // A Guitar Pro file is built here from the score model the app renders; the
      // worker checks and writes it. Building takes about a second for a 20-minute
      // song: let the busy state show first.
      if (format === "gp") await new Promise((done) => setTimeout(done));
      const gp =
        format === "gp" ? guitarProFile(p, data.xml, scoreChordOffsets) : null;
      if (gp && gp.bytes.length > MAX_GP_BYTES)
        throw new Error("曲が長すぎるためGuitar Proのファイルを書き出せません");
      await rpc({
        command: "export",
        root: data.root,
        project: p,
        format,
        destination,
        ...(gp && { content: toBase64(gp.bytes) }),
        // The text chord sheet names chords as the chord chart does.
        ...(format === "chords" && {
          offset: sheetOffset,
          degree: degreeNames,
          caption: sheetCaption,
        }),
        // ChordPro names chords as letters: shapes with the capo when the chart shows
        // shapes, otherwise as sounding (song-book apps transpose letters, not degrees).
        // In the playback key when the chart follows it, {key} included.
        ...(format === "chordpro" && {
          offset: (chordShapes ? chordOffset : 0) - transpose,
          transpose,
          capo:
            chordShapes && track && fretted(track.instrument) ? track.capo : 0,
          caption:
            chordShapes && track && chordOffset
              ? `${track.name}：${tuningLabel(track)}（押さえ方で表記）`
              : "",
        }),
        ...(tabTrack && { track: tabTrack.id }),
      });
      setNotice(
        gp
          ? guitarProNotice(gp.omitted)
          : `${tabTrack?.instrument === "drums" ? "ドラム譜" : label}を書き出しました`,
      );
    });
  }
  function regrid(change: Partial<Project>) {
    if (!p) return Promise.resolve(false);
    const edited = regridded(p, change);
    if ("error" in edited) {
      setError(edited.error);
      return Promise.resolve(false);
    }
    stopPlayback();
    return commit(edited.project);
  }
  function editChord(values: Partial<Chord> | null) {
    if (!p || chordTick === null) return;
    const edited = withChord(p, chordTick, values);
    if (!edited) return;
    if ("error" in edited) {
      setError(edited.error);
      return;
    }
    void commit(edited.project);
  }
  function selectChord(tick: number) {
    if (!p) return;
    setChordTick(tick);
    seek(seconds(p, tick));
  }
  function selectNote(id: string) {
    setSelected(id);
    const found = track?.notes.find((n) => n.id === id);
    if (found) seek(found.onset_sec);
  }
  function seek(sec: number) {
    if (!p) return;
    const value = Math.max(0, Math.min(p.duration_sec, sec));
    playhead.set(value);
    engine.current?.player.seek(value);
    run.current?.seek(value);
  }

  // What the running loop reads every frame. Changing these must not restart the audio.
  const live = useRef({
    rate,
    semitones,
    countIn,
    loop,
    metronome,
    mixer: mixerState,
    outputGain: masterVolume * levelGain,
    p,
  });
  live.current = {
    rate,
    semitones,
    countIn,
    loop,
    metronome,
    mixer: mixerState,
    outputGain: masterVolume * levelGain,
    p,
  };
  const hasProject = Boolean(p);
  // A speed chosen by hand, another song, or no loop to count ends the speed trainer.
  useEffect(() => {
    if (training && rate !== trainerRate(trainer, laps)) setTraining(false);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [rate]);
  useEffect(() => {
    setTraining(false);
  }, [data?.root]);
  useEffect(() => {
    if (loopMode !== "range" && loopMode !== "song") setTraining(false);
  }, [loopMode]);
  // A new span to practise starts over from the first speed.
  useEffect(() => {
    if (!training) return;
    setLaps(0);
    setRate(trainer.start);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [loopStart, loopEnd]);

  function playerLoop(): [number, number] | null {
    const { loop } = live.current;
    return loop && [loop.start, loop.end];
  }

  // One audio graph for the session: the player and the score synth share its clock.
  function audioGraph() {
    let created: AudioContext | null = null;
    graph.current ??= (async () => {
      // import_audio resamples every recording to 44.1 kHz; playing at that rate
      // leaves resampling to the system.
      const ctx = new AudioContext({ sampleRate: 44100 });
      created = ctx;
      const master = ctx.createGain();
      master.gain.value = live.current.outputGain;
      master.connect(ctx.destination);
      const player = await Player.create(ctx, master);
      player.onEnded = () => advanceRef.current();
      player.onError = (message) => {
        stopPlayback();
        setError(message);
      };
      player.configure(live.current.rate, live.current.semitones);
      player.setLoop(playerLoop());
      engine.current = { ctx, player, master };
      return engine.current;
    })().catch((e) => {
      graph.current = null;
      // A retry creates its own context; browsers limit how many can be open.
      if (created) void created.close().catch(() => {});
      throw e;
    });
    return graph.current;
  }

  const root = data?.root;
  useEffect(() => {
    if (!root || !p) return;
    let cancelled = false;
    setChannels(null);
    const stems = p.tracks.some((t) => t.stem);
    let recording = false;
    void (async () => {
      const { player } = await audioGraph();
      if (cancelled) return;
      // The recording plays at once; the separated channels replace it when rendered.
      player.seek(playhead.get());
      try {
        await player.load([audioUrl(`${root}/${p.audio}`)], [1]);
      } catch (e) {
        // Neither this song nor the last one may play on.
        if (!cancelled) player.clear();
        throw e;
      }
      if (cancelled) return;
      recording = true;
      if (!stems) {
        setChannels([{ id: "original", tracks: [], path: p.audio }]);
        return;
      }
      const { channels: list } = await rpc<{ channels: Channel[] }>({
        command: "mixer",
        root,
      });
      if (cancelled) return;
      const loaded = await player.load(
        list.map((c) => audioUrl(c.path)),
        channelGains(list, live.current.mixer),
      );
      if (loaded && !cancelled) setChannels(list);
    })().catch((e) => {
      if (cancelled) return;
      // Without its stems the recording plays on; without the recording nothing can.
      if (!recording) stopPlayback();
      setError(messageOf(e));
    });
    return () => {
      cancelled = true;
    };
    // The audio changes only with the project or its stems, not with score edits.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [root, stemKey]);
  useEffect(() => {
    if (channels)
      engine.current?.player.setGains(channelGains(channels, mixerState));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [channels, volumes, muted, solo]);
  useEffect(() => {
    const e = engine.current;
    e?.master.gain.setTargetAtTime(
      masterVolume * levelGain,
      e.ctx.currentTime,
      0.01,
    );
  }, [masterVolume, levelGain]);
  // The open song's correction, measured when first needed (then kept with the song),
  // and the next song's ahead of it so it starts at its level.
  useEffect(() => {
    const root = data?.root;
    if (!root || !normalizing) {
      setLevelGain(1);
      return;
    }
    let cancelled = false;
    setLevelGain(levelGains.current.get(root) ?? 1);
    void (async () => {
      for (const song of [root, nextProject?.root]) {
        // The open song is asked again: the worker measures anew a recording that changed.
        if (!song || (song !== root && levelGains.current.has(song))) continue;
        try {
          const { gain } = await rpc<{ gain: number }>({
            command: "loudness",
            root: song,
          });
          levelGains.current.set(song, gain);
        } catch (e) {
          // Unmeasured, the song plays at its own volume.
          if (song === root && !cancelled) setError(messageOf(e));
          continue;
        }
        if (song === root && !cancelled)
          setLevelGain(levelGains.current.get(root)!);
      }
    })();
    return () => {
      cancelled = true;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [data?.root, normalizing, nextProject?.root]);
  useEffect(() => {
    engine.current?.player.configure(rate, semitones);
  }, [rate, semitones]);
  useEffect(() => {
    engine.current?.player.setLoop(playerLoop());
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [loopMode, loopStart, loopEnd, p?.duration_sec]);

  useEffect(() => {
    const switching = lastPlayback.current.playing && playing;
    lastPlayback.current = { playing, source };
    if (!playing || !hasProject) return;
    let active = true;
    let frame = 0;
    audioGraph()
      .then(({ ctx, player, master }) => {
        if (!active) return;
        void ctx.resume();
        const current = startRun({
          clock: () => ctx.currentTime,
          deck: player,
          voices: webAudioVoices(ctx, master),
          settings: () => live.current,
          synth: source === "synth",
          // A source switch mid-playback continues at once, without counting in again.
          countIn: live.current.countIn && !switching,
          from: playhead.get(),
          onPosition: playhead.set,
          onLap: () => lapRef.current(),
          onEnd: () => advanceRef.current(),
        });
        run.current = current;
        const tick = () => {
          if (current.frame()) frame = requestAnimationFrame(tick);
        };
        frame = requestAnimationFrame(tick);
      })
      .catch((e) => {
        if (!active) return;
        stopPlayback();
        setError(messageOf(e));
      });
    return () => {
      active = false;
      cancelAnimationFrame(frame);
      run.current?.stop();
      run.current = null;
    };
    // Playback restarts only when the sound source itself changes.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [playing, hasProject, source]);

  // The selected span narrows the list once it is shorter than the song.
  const span =
    p && loopable(loopStart, loopEnd) && loopEnd - loopStart < p.duration_sec
      ? { start: loopStart, end: loopEnd }
      : null;
  // A dragged span as it is selected: on the nearest bar lines when asked.
  function snapped(a: number, b: number): [number, number] | null {
    if (!snapBars || !p) return [a, b];
    const s = snapToBars(p, { start: a, end: b });
    return s && [s.start, s.end];
  }
  function chooseSnapBars(on: boolean) {
    setSnapBars(on);
    writePreference("snapBars", on ? "1" : "0");
  }
  const filtered = notesInSpan(
    track?.notes.filter((n) => !onlyWarnings || needsReview(n)) ?? [],
    onlySpan ? span : null,
  );
  // Applies one change to every note the list shows, as one undoable edit.
  async function bulkEdit(action: BulkAction) {
    if (!p || !filtered.length) return;
    if (
      action.kind === "delete" &&
      !(await confirmAction(
        `表示中の${filtered.length}音を削除しますか？（元に戻すで取り消せます）`,
        "削除",
      ))
    )
      return;
    const result = applyBulk(
      p,
      trackIndex,
      filtered.map((n) => n.id),
      action,
    );
    if (result.error) {
      setError(result.error);
      return;
    }
    if (!result.changed) {
      setNotice("変更する音符はありませんでした");
      return;
    }
    if (action.kind === "delete" && filtered.some((n) => n.id === selected))
      setSelected("");
    if (await commit(result.project)) setNotice(bulkMessage(action, result));
  }
  function copyShown() {
    if (!p || !track) return;
    const copied = copyNotes(p, track, filtered);
    if (!copied) return;
    setClip(copied);
    setNotice(
      `${copied.notes.length}音（${copied.bars}小節分）をコピーしました。再生位置を移して貼り付けます`,
    );
  }
  function copySpanChords() {
    if (!p || !span) return;
    const { first, count } = spanBars(p, span.start, span.end);
    const copied = copyChords(p, first, count);
    if (!copied) {
      setError("選択範囲の小節にコードがありません");
      return;
    }
    setChordClip(copied);
    setNotice(
      `${measureNumber(p, first * ((p.beats * 1920) / p.beat_type)) || "弱起"}小節目から${count}小節分のコードをコピーしました。貼り付け先の小節を選んでください`,
    );
  }
  async function pasteSpanChords() {
    if (!p || !chordClip) return;
    const result = pasteChords(p, chordClip, ticks(p, playhead.get()), (t) =>
      measureNumber(p, t),
    );
    if (result.error) {
      setError(result.error);
      return;
    }
    if (await commit(result.project))
      setNotice(
        `${result.bar || "弱起"}小節目から${chordClip.bars}小節分のコードを貼り付けました`,
      );
  }
  async function pasteClip() {
    if (!p || !clip) return;
    const result = pasteNotes(p, trackIndex, clip, ticks(p, playhead.get()));
    if (result.error) {
      setError(result.error);
      return;
    }
    if (!result.changed) {
      setNotice(`${result.bar}小節目には同じ音符が既にあります`);
      return;
    }
    if (await commit(result.project))
      setNotice(
        `${result.bar}小節目から${result.changed}音を貼り付けました` +
          (result.skipped
            ? `（既にある${result.skipped}音は重ねていません）`
            : ""),
      );
  }
  const pageCount = Math.max(1, Math.ceil(filtered.length / 40));
  const currentPage = Math.min(page, pageCount - 1);
  useEffect(() => {
    // Keep the adjusted page when Undo restores rows that were removed or reviewed.
    setPage(currentPage);
  }, [currentPage]);

  /** Moves the selected part's capo; fixed fingerings keep their strings. */
  async function setCapo(capo: number) {
    if (!p || !track) return false;
    const next = structuredClone(p);
    const moved = withCapo(next.tracks[trackIndex], capo);
    next.tracks[trackIndex] = moved.track;
    const ok = await commit(next);
    if (ok)
      setNotice(
        `カポを${capo || "なし"}にしました` +
          (moved.released
            ? `（届かなくなった固定運指${moved.released}音は固定を解除しました）`
            : ""),
      );
    return ok;
  }
  // The part's instrument, tuning and capo: they name the chords in every view.
  const partTuning = p && track && fretted(track.instrument) && (
    <>
      <h3>楽器とチューニング</h3>
      {track?.identification === "suggested" && (
        <button
          className="button full"
          onClick={() => {
            const next = structuredClone(p);
            next.tracks[trackIndex].identification = "confirmed";
            void commit(next);
          }}
        >
          この楽器で確定
        </button>
      )}
      <label className="field">
        <span>楽器の確定・変更</span>
        <select
          value={track?.instrument}
          onChange={(e) =>
            void commit(
              withInstrument(
                p,
                trackIndex,
                e.target.value as "guitar" | "bass",
              ),
            )
          }
        >
          <option value="guitar">6弦ギター</option>
          <option value="bass">ベース</option>
        </select>
      </label>
      {track?.instrument === "bass" && (
        <button
          className="button full"
          onClick={() => void commit(withBassStrings(p, trackIndex))}
        >
          {track.tuning.length === 4 ? "5弦ベースに変更" : "4弦ベースに変更"}
        </button>
      )}
      {track && (
        <TuningFields
          instrument={track.instrument}
          value={track.tuning}
          onChange={(pitches) => {
            const next = structuredClone(p);
            next.tracks[trackIndex].tuning = pitches;
            void commit(next);
          }}
        />
      )}
      <NumberField
        label="カポ"
        value={track?.capo ?? 0}
        min={0}
        max={12}
        onChange={(v) => setCapo(v)}
      />
      {track && (
        <CapoAdvice
          project={p}
          track={track}
          busy={busy}
          onApply={(capo) => void setCapo(capo)}
        />
      )}
    </>
  );

  return (
    <div className="app">
      <aside
        className="sidebar"
        aria-label="サイドバー"
        inert={previewOpen || undefined}
      >
        <div className="brand">
          <span className="brand-icon">
            <BrandMark />
          </span>
          <div>
            Otoutsushi<small>採譜と練習</small>
          </div>
        </div>
        <nav className="side-section" aria-label="メイン">
          <button
            className={`side-link ${showLibrary ? "active" : ""}`}
            aria-current={showLibrary ? "page" : undefined}
            onClick={() => go("library")}
          >
            <LibraryIcon size={18} />
            ライブラリ
          </button>
          {p && (
            <button
              className={`side-link ${area === "song" ? "active" : ""}`}
              aria-current={area === "song" ? "page" : undefined}
              title={p.title}
              onClick={() => go("song")}
            >
              <Music2 size={18} />
              <span className="side-song">
                {p.title}
                <small>{dirty ? "未保存の変更あり" : "開いている曲"}</small>
              </span>
            </button>
          )}
        </nav>
        <nav
          className="side-section playlist-section"
          aria-label="プレイリスト"
        >
          <div className="section-label">
            <span className="eyebrow">プレイリスト</span>
            <button
              className="section-add"
              aria-label="書き出したプレイリストを読み込む"
              title="書き出したプレイリストを曲ごと読み込む"
              disabled={foregroundBusy}
              onClick={() => void importPlaylist()}
            >
              <FolderInput size={15} />
            </button>
            <button
              className="section-add"
              aria-label="プレイリストを作成"
              title="プレイリストを作成"
              onClick={createPlaylist}
            >
              <Plus size={15} />
            </button>
          </div>
          {playlists.map((list) => (
            <button
              key={list.id}
              className={`side-link playlist-link ${area === "playlist" && list.id === shownPlaylist ? "active" : ""}`}
              aria-current={
                area === "playlist" && list.id === shownPlaylist
                  ? "page"
                  : undefined
              }
              onClick={() => showPlaylist(list.id)}
            >
              <ListMusic size={16} />
              <span className="side-song" title={list.name}>
                {list.name}
              </span>
              {list.id === playlistId && inPlaylist && (
                <>
                  <span
                    className="playing-dot"
                    title="再生中のプレイリスト"
                    aria-hidden="true"
                  />
                  <span className="sr-only">（再生中）</span>
                </>
              )}
              <small className="side-count">{list.items.length}</small>
            </button>
          ))}
        </nav>
        <nav className="side-section side-bottom" aria-label="設定">
          <button
            className={`side-link ${area === "settings" ? "active" : ""}`}
            aria-current={area === "settings" ? "page" : undefined}
            onClick={() => go("settings")}
          >
            <SettingsIcon size={18} />
            設定
          </button>
        </nav>
        <div className="side-footer">
          <span>Otoutsushi</span>
          <span>{__APP_VERSION__}</span>
        </div>
      </aside>
      <main inert={previewOpen || undefined}>
        <header className="topbar">
          <div className="breadcrumb">
            {area === "library" ? (
              <strong>ライブラリ</strong>
            ) : area === "playlist" ? (
              <strong>プレイリスト</strong>
            ) : area === "settings" ? (
              <strong>設定</strong>
            ) : (
              <>
                <button className="crumb-link" onClick={() => go("library")}>
                  ← ライブラリ
                </button>
                <span>/</span>
                <strong title={p?.title}>{p?.title}</strong>
                {dirty && <span className="unsaved">未保存</span>}
              </>
            )}
          </div>
          <div className="header-actions" hidden={area !== "song"}>
            {playlists.length > 0 && (
              <details className="export-menu playlist-menu">
                <summary className="button">
                  <ListMusic size={15} />
                  プレイリストに追加
                  <ChevronDown size={13} />
                </summary>
                <div
                  className="dropdown"
                  onClick={(e) =>
                    e.currentTarget.parentElement?.removeAttribute("open")
                  }
                >
                  {playlists.map((list) => (
                    <button
                      key={list.id}
                      disabled={list.items.some(
                        (item) => item.root === data?.root,
                      )}
                      onClick={() => addCurrentTo(list)}
                    >
                      「{list.name}」に追加
                    </button>
                  ))}
                </div>
              </details>
            )}
            <button
              className="button"
              aria-keyshortcuts="Meta+S"
              title="保存（⌘S）"
              onClick={() => void saveProject()}
              disabled={!p || busy || !dirty}
            >
              <Save size={15} />
              保存
            </button>
            <ExportMenu
              summaryRef={exportSummary}
              transcribed={!!p?.tracks.length}
              busy={busy}
              track={track}
              hasLyrics={!!p?.lyrics?.some((l) => l.text.trim())}
              hasStems={!!channels?.some((c) => c.id === "other")}
              mixReady={!!channels}
              hasSpan={!!span}
              onFile={(format) => void exportFile(format)}
              onAudio={(kind) => void exportAudio(kind)}
              onPrint={() => {
                stopPlayback();
                setPrintReady(false);
                setPrintView(true);
              }}
            />
          </div>
        </header>
        <div className="workspace">
          {dropping && (
            <div className="drop-overlay" aria-hidden="true">
              ドロップして取り込む
            </div>
          )}
          {error && (
            <div role="alert" className="banner error">
              <CircleAlert size={17} aria-hidden="true" />
              <span>{error}</span>
              <button aria-label="エラーを閉じる" onClick={() => setError("")}>
                <X size={16} />
              </button>
            </div>
          )}
          {notice && (
            <div role="status" className="banner success">
              <Check size={17} />
              <span>{notice}</span>
              {removed?.notice === notice && (
                <button className="button" onClick={undoRemove}>
                  元に戻す
                </button>
              )}
              <button aria-label="通知を閉じる" onClick={() => setNotice("")}>
                <X size={16} />
              </button>
            </div>
          )}
          {recovery && (
            <section className="banner" aria-label="曲の復旧">
              <span>
                「{recovery.title}」の直前の保存版（版 {recovery.revision}
                ）から復旧できます。
                直近の変更は含まれない場合があります。破損データは別ファイルに残します。
              </span>
              <button
                className="button"
                disabled={busy}
                onClick={() =>
                  void loadProject(recovery.root, false, false, recovery.token)
                }
              >
                バックアップから復旧
              </button>
            </section>
          )}
          {analysis && (
            <div role="status" className="progress-panel">
              <LoaderCircle className="spin" size={18} />
              <span>
                「{analysis.title}」をバックグラウンドで解析中：
                {analysisProgress.message ?? "準備しています…"}
                （解析中の曲の編集は完了後にできます）
              </span>
              <progress
                aria-label="音声解析の進捗"
                value={analysisProgress.fraction ?? 0}
                max={1}
              />
              <button className="button" onClick={() => jobs.stopAnalysis()}>
                解析を中止
              </button>
            </div>
          )}
          {foregroundBusy && (
            <div role="status" className="progress-panel">
              <LoaderCircle className="spin" size={18} />
              <span id="progress-message">
                {progress.message ?? "処理しています…"}
              </span>
              <progress
                aria-labelledby="progress-message"
                value={progress.fraction ?? 0}
                max={1}
              />
              {cancellable && (
                <button className="button" onClick={() => jobs.stop()}>
                  中止
                </button>
              )}
            </div>
          )}
          {trashed && (
            <div role="status" className="banner success">
              <Check size={17} />
              <span>「{trashed.title}」を削除しました</span>
              {/* Not while another job, such as emptying the trash, runs. */}
              <button
                className="button"
                disabled={busy}
                onClick={() => void restoreSong()}
              >
                元に戻す
              </button>
            </div>
          )}
          {showLibrary ? (
            <Library
              songs={songs}
              loading={libraryLoading}
              error={libraryError}
              current={data?.root}
              busy={foregroundBusy}
              playlists={playlists}
              onOpen={(root) =>
                root === data?.root ? setScreen("song") : void loadProject(root)
              }
              onImport={() => void openAudio()}
              onOpenOther={() => void openProject()}
              onTrash={(song) => void trashSong(song)}
              onAddToPlaylist={addSongToPlaylist}
              onReload={() => void loadLibrary()}
            />
          ) : area === "playlist" && shown ? (
            <PlaylistView
              list={shown}
              songs={known}
              playing={shown.id === playlistId && inPlaylist}
              busy={foregroundBusy}
              focusName={nameNewPlaylist}
              onPlay={() => playPlaylist(shown)}
              onOpen={(root) => openFromPlaylist(shown, root)}
              onRename={(name) => {
                changePlaylist(shown.id, (l) => ({ ...l, name }));
                setNameNewPlaylist(false);
              }}
              onMove={(index, direction) =>
                changePlaylist(shown.id, (l) =>
                  moveProject(l, index, direction),
                )
              }
              onRemove={(root) => removeFromPlaylist(shown, root)}
              onNote={(root, note) =>
                changePlaylist(shown.id, (l) => withNote(l, root, note))
              }
              onDelete={() => void deletePlaylist(shown)}
              onExport={() => void exportPlaylist(shown)}
              onPrint={() => openSetlistPrint(shown.id)}
              onNormalize={(on) => setNormalize(shown.id, on)}
              onLibrary={() => go("library")}
            />
          ) : area === "settings" ? (
            <Settings
              status={models}
              storage={storage}
              storageLoading={storageLoading}
              storageError={storageError}
              folder={folder}
              busy={busy}
              onPrepare={prepareModel}
              onRemove={(name, label, size) =>
                void removeModel(name, label, size)
              }
              onClearPractice={() => void clearPractice()}
              onEmptyTrash={() => void emptyTrash()}
              onReload={() => void loadStorage()}
            />
          ) : area !== "song" || !p ? null : (
            <>
              <section className="audio-panel">
                <div className="panel-heading">
                  <div className="file-heading">
                    <span className="file-icon">
                      <AudioLines size={20} />
                    </span>
                    <div>
                      <SongTitle
                        key={data?.root}
                        title={p.title}
                        disabled={busy}
                        onRename={(title) => {
                          const edited = withTitle(p, title);
                          if ("error" in edited) {
                            setError(edited.error);
                            return false;
                          }
                          return commit(edited.project);
                        }}
                      />
                      <small>
                        {timeLabel(p.duration_sec)} · {p.sample_rate / 1000} kHz
                        · ステレオ
                      </small>
                    </div>
                  </div>
                  <button
                    className="button"
                    aria-expanded={showAnalysis}
                    onClick={() => setShowAnalysis((v) => !v)}
                  >
                    <SlidersHorizontal size={16} />
                    解析設定
                  </button>
                </div>
                <Waveform
                  waveform={p.waveform}
                  duration={p.duration_sec}
                  start={loopStart}
                  end={loopEnd}
                  onSeek={seek}
                  onSelect={(a, b) => {
                    const chosen = snapped(a, b);
                    if (chosen) loopSpan(...chosen);
                  }}
                  snap={snapBars ? snapped : undefined}
                />
                <SectionStrip project={p} onSeek={seek} />
                <div className="time-ruler">
                  {[0, 1, 2, 3, 4].map((i) => (
                    <span key={i}>{timeLabel((p.duration_sec * i) / 4)}</span>
                  ))}
                </div>
                <BarRange
                  project={p}
                  span={span}
                  snap={snapBars}
                  onSnap={chooseSnapBars}
                  onSelect={(s) => loopSpan(s.start, s.end)}
                />
              </section>
              {showAnalysis && (
                <section className="analysis-panel">
                  <div>
                    <h2>採譜の設定</h2>
                    <p>曲全体、または開始・終了で指定した範囲を採譜します。</p>
                  </div>
                  <div className="analysis-fields">
                    <label className="field">
                      <span>音源の種類</span>
                      <select
                        value={mode}
                        onChange={(e) => setMode(e.target.value)}
                      >
                        <option value="auto">自動（分離して確認）</option>
                        <option value="solo">単独演奏</option>
                        <option value="mix">バンド音源</option>
                      </select>
                    </label>
                    <label className="field">
                      <span>楽器</span>
                      <select
                        value={instrument}
                        onChange={(e) => setInstrument(e.target.value)}
                      >
                        <option value="auto">
                          {mode === "solo" &&
                          p.tracks.length === 1 &&
                          p.tracks[0].identification === "confirmed"
                            ? `確定済み：${INSTRUMENT_NAMES[p.tracks[0].instrument]}`
                            : "自動"}
                        </option>
                        <option value="guitar">ギター</option>
                        <option value="bass">ベース</option>
                        <option value="drums">ドラム</option>
                        <option value="vocals">ボーカル</option>
                      </select>
                    </label>
                    <label className="field rhythm-field">
                      <span>リズム</span>
                      <select
                        value={rhythm}
                        onChange={(e) => setRhythm(e.target.value)}
                      >
                        <option value="auto">自動（小節ごと）</option>
                        <option value="straight">16分基準</option>
                        <option value="triplet">8分3連基準</option>
                      </select>
                    </label>
                    <NumberField
                      label="開始（秒）"
                      value={start}
                      min={0}
                      max={end - 0.1}
                      step={0.1}
                      onChange={setStart}
                    />
                    <NumberField
                      label="終了（秒）"
                      value={end}
                      min={start + 0.1}
                      max={p.duration_sec}
                      step={0.1}
                      onChange={setEnd}
                    />
                    <button
                      className="button range-button"
                      disabled={start === 0 && end === p.duration_sec}
                      onClick={() => {
                        setStart(0);
                        setEnd(p.duration_sec);
                      }}
                    >
                      全体
                    </button>
                    <button
                      className="button range-button"
                      title="波形をドラッグして選んだループ範囲を採譜範囲にします"
                      disabled={
                        (loopStart === 0 && loopEnd === p.duration_sec) ||
                        (loopStart === start && loopEnd === end)
                      }
                      onClick={() => {
                        setStart(loopStart);
                        setEnd(loopEnd);
                      }}
                    >
                      ループ範囲
                    </button>
                    <label className="field sensitivity">
                      <span>検出の厳しさ {threshold.toFixed(2)}</span>
                      <input
                        aria-label="検出の厳しさ"
                        type="range"
                        min="0.1"
                        max="0.9"
                        step="0.05"
                        value={threshold}
                        onChange={(e) => setThreshold(Number(e.target.value))}
                      />
                    </label>
                    <button
                      className="button primary analyze-button"
                      disabled={
                        busy ||
                        !!analysis ||
                        (mode !== "solo" && !models.separation) ||
                        end <= start
                      }
                      onClick={() => void analyze()}
                    >
                      <WandSparkles size={16} />
                      {p.tracks.length ? "指定範囲を再解析" : "採譜する"}
                    </button>
                  </div>
                  {mode !== "solo" && !models.separation && (
                    <p className="hint">
                      パートの分離にはモデルが必要です（初回のみ約55MBをダウンロード）。
                      <button
                        className="text-button"
                        disabled={busy}
                        onClick={() => prepareModel("separation")}
                      >
                        準備する
                      </button>
                    </p>
                  )}
                </section>
              )}
              {!!p.tracks.length && (
                <div className="editor-layout">
                  <section className="score-section">
                    <div className="score-toolbar">
                      <div
                        className="score-tabs"
                        role="group"
                        aria-label="表示"
                      >
                        <button
                          className={`tab ${view === "player" ? "active" : ""}`}
                          aria-pressed={view === "player"}
                          onClick={() => showView("player")}
                        >
                          プレイヤー
                        </button>
                        <button
                          className={`tab ${view === "score" ? "active" : ""}`}
                          aria-pressed={view === "score"}
                          onClick={() => showView("score")}
                        >
                          五線譜 ＋ TAB
                        </button>
                        <button
                          className={`tab ${view === "chords" ? "active" : ""}`}
                          aria-pressed={view === "chords"}
                          onClick={() => showView("chords")}
                        >
                          コード譜
                        </button>
                      </div>
                      <div className="score-options">
                        <label className="part-select">
                          <span>パート</span>
                          <select
                            aria-label="パート"
                            value={trackIndex}
                            onChange={(e) =>
                              setTrackIndex(Number(e.target.value))
                            }
                          >
                            {p.tracks.map((t, i) => (
                              <option key={t.id} value={i}>
                                {t.name}（{t.notes.length}音
                                {t.identification === "suggested"
                                  ? "・候補"
                                  : ""}
                                ）
                              </option>
                            ))}
                          </select>
                        </label>
                        {(p.chords.length > 0 ||
                          (track && shapeShift !== 0)) && (
                          <select
                            className="chord-mode"
                            aria-label="コードの表記"
                            value={
                              chordMode === "shape" && !shapeShift
                                ? "sound"
                                : chordMode
                            }
                            onChange={(e) =>
                              setChordMode(
                                e.target.value as "shape" | "sound" | "degree",
                              )
                            }
                          >
                            {track && shapeShift !== 0 && (
                              <option value="shape">
                                {track.name}の押さえ方（{tuningLabel(track)}）
                              </option>
                            )}
                            <option value="sound">実音</option>
                            <option value="degree">
                              度数（{degreeKeyLabel(p.key_fifths)}）
                            </option>
                          </select>
                        )}
                        {p.chords.length > 0 &&
                          semitones !== 0 &&
                          !degreeNames && (
                            <button
                              className={`chord-key${chordsInKey ? " enabled" : ""}`}
                              aria-pressed={chordsInKey}
                              title="コード譜・印刷・テキストの書き出しのコード名を、再生のキーに合わせて移調します"
                              onClick={() => setChordsInKey((v) => !v)}
                            >
                              コード譜を{keyLabel}で表記
                            </button>
                          )}
                      </div>
                      <div className="tools">
                        <button
                          aria-label="元に戻す"
                          aria-keyshortcuts="Meta+Z"
                          title="元に戻す（⌘Z）"
                          disabled={busy || !edits.past.length}
                          onClick={() => void travel(true)}
                        >
                          <Undo2 size={17} />
                        </button>
                        <button
                          aria-label="やり直す"
                          aria-keyshortcuts="Shift+Meta+Z"
                          title="やり直す（⇧⌘Z）"
                          disabled={busy || !edits.future.length}
                          onClick={() => void travel(false)}
                        >
                          <Redo2 size={17} />
                        </button>
                        <span className="divider" />
                        <button
                          title="運指を再計算"
                          aria-label="運指を再計算"
                          disabled={busy}
                          onClick={() => void commit(structuredClone(p))}
                        >
                          <WandSparkles size={17} />
                        </button>
                      </div>
                    </div>
                    {/* The rendered score has nothing to focus; the region itself takes
                        focus so the arrow keys can scroll it. */}
                    <div
                      className="score-scroll"
                      {...(view === "score" && {
                        tabIndex: 0,
                        role: "region",
                        "aria-label": "五線譜とTAB",
                      })}
                    >
                      {view === "player" ? (
                        <PlayerView
                          project={p}
                          busy={busy}
                          chordLabel={playerChordName}
                          diagram={playerDiagram}
                          onSeek={seek}
                          onLyricEdit={(id, text) =>
                            editLyrics((lines) =>
                              lines.map((l) =>
                                l.id === id
                                  ? { ...l, text, words: [], edited: true }
                                  : l,
                              ),
                            )
                          }
                          onLyricDelete={(id) =>
                            editLyrics((lines) =>
                              lines.filter((l) => l.id !== id),
                            )
                          }
                          lyricsPanel={
                            <>
                              <div className="player-heading">
                                <h2>歌詞</h2>
                                <select
                                  aria-label="歌詞の言語"
                                  value={lyricsLanguage}
                                  onChange={(e) =>
                                    setLyricsLanguage(e.target.value)
                                  }
                                >
                                  <option value="auto">言語を自動判定</option>
                                  <option value="ja">日本語</option>
                                  <option value="en">英語</option>
                                </select>
                                {models.lyrics ? (
                                  <button
                                    className="button"
                                    disabled={busy}
                                    onClick={() => void recognizeLyrics()}
                                  >
                                    <Mic size={14} />
                                    {p.lyrics?.length
                                      ? "歌詞を認識し直す"
                                      : "歌詞を認識"}
                                  </button>
                                ) : (
                                  <button
                                    className="button"
                                    disabled={busy}
                                    title="初回のみ約460MBをダウンロードします"
                                    onClick={() =>
                                      void action(async () => {
                                        setModels(
                                          await rpc(
                                            { command: "lyrics_setup" },
                                            setProgress,
                                            jobs.id,
                                          ),
                                        );
                                        setNotice(
                                          "歌詞認識モデルの準備ができました",
                                        );
                                      }, true)
                                    }
                                  >
                                    <ArrowDownToLine size={14} />
                                    歌詞モデルを準備
                                  </button>
                                )}
                                <button
                                  className="button"
                                  disabled={busy || syncingLyrics}
                                  title="歌詞を入力し、再生しながら各行の歌い出しを指定します"
                                  onClick={() => setSyncingLyrics(true)}
                                >
                                  <Timer size={14} />
                                  歌詞を入力・同期
                                </button>
                              </div>
                              {syncingLyrics && (
                                <LyricSync
                                  key={data.root}
                                  lines={p.lyrics ?? []}
                                  duration={p.duration_sec}
                                  busy={busy}
                                  onClose={() => setSyncingLyrics(false)}
                                  onSave={(lyrics) =>
                                    void commit({
                                      ...structuredClone(p),
                                      lyrics,
                                    }).then((saved) => {
                                      if (!saved) return;
                                      setSyncingLyrics(false);
                                      setNotice(
                                        `${lyrics.length}行の歌詞に時刻を付けました。元に戻すで取り消せます`,
                                      );
                                    })
                                  }
                                />
                              )}
                            </>
                          }
                          sectionPanel={
                            <SectionList
                              project={p}
                              busy={busy}
                              onSeek={seek}
                              onLoop={loopSpan}
                              onChange={(sections) =>
                                void commit({ ...structuredClone(p), sections })
                              }
                            />
                          }
                        />
                      ) : view === "chords" ? (
                        <PlayingChordSheet
                          project={p}
                          selectedTick={chordTick}
                          onSelect={selectChord}
                          offset={sheetOffset}
                          degree={degreeNames}
                          diagram={sheetDiagram}
                          // The diagram shown is the transposed chord's shape.
                          onCycle={(c) =>
                            cycleVoicing(transpose ? keyed(c) : c)
                          }
                        />
                      ) : (
                        <Score
                          xml={data.xml}
                          trackIndex={trackIndex}
                          project={p}
                          onSelect={selectNote}
                          chordOffsets={scoreChordOffsets}
                        />
                      )}
                    </div>
                    {view === "score" && (
                      <>
                        <div className="score-caption">
                          <span>
                            <span className="issue-dot" />
                            要確認 {issues} 音
                          </span>
                          <span>音符または下の一覧を選択して編集</span>
                        </div>
                        <div className="notes-heading">
                          <strong>音符一覧</strong>
                          <label>
                            <input
                              type="checkbox"
                              checked={onlyWarnings}
                              onChange={(e) => {
                                setOnlyWarnings(e.target.checked);
                                setPage(0);
                              }}
                            />
                            要確認のみ
                          </label>
                          <label
                            title={
                              span
                                ? undefined
                                : "波形をドラッグして範囲を選択すると使えます"
                            }
                          >
                            <input
                              type="checkbox"
                              checked={onlySpan && Boolean(span)}
                              disabled={!span}
                              onChange={(e) => {
                                setOnlySpan(e.target.checked);
                                setPage(0);
                              }}
                            />
                            選択範囲のみ
                            {span &&
                              `（${timeLabel(span.start)}–${timeLabel(span.end)}）`}
                          </label>
                          <button
                            className="text-button"
                            disabled={busy}
                            onClick={() => {
                              const next = structuredClone(p);
                              const tick = Math.max(
                                scoreStart(p),
                                Math.round(ticks(p, playhead.get()) / 120) *
                                  120,
                              );
                              const n = addedNote(
                                p,
                                track?.instrument ?? "guitar",
                                tick,
                              );
                              if (!n) return;
                              next.tracks[trackIndex].notes.push(n);
                              setSelected(n.id);
                              void commit(next);
                            }}
                          >
                            <Plus size={14} />
                            音符を追加
                          </button>
                        </div>
                        <details className="bulk-edit">
                          <summary>
                            一括編集：表示中の{filtered.length}音
                          </summary>
                          <div
                            className="bulk-actions"
                            role="group"
                            aria-label="表示中の音符の一括編集"
                          >
                            <button
                              className="button"
                              disabled={busy || !filtered.length}
                              onClick={() => void bulkEdit({ kind: "confirm" })}
                            >
                              <Check size={13} />
                              確認済みにする
                            </button>
                            {track && track.instrument !== "drums" && (
                              <span className="bulk-group">
                                <span>移調</span>
                                {(
                                  [
                                    [-12, "−1オクターブ"],
                                    [-1, "−半音"],
                                    [1, "＋半音"],
                                    [12, "＋1オクターブ"],
                                  ] as const
                                ).map(([semitones, label]) => (
                                  <button
                                    key={semitones}
                                    className="button"
                                    disabled={busy || !filtered.length}
                                    onClick={() =>
                                      void bulkEdit({
                                        kind: "transpose",
                                        semitones,
                                      })
                                    }
                                  >
                                    {label}
                                  </button>
                                ))}
                              </span>
                            )}
                            <span className="bulk-group">
                              <span>位置</span>
                              <button
                                className="button"
                                disabled={busy || !filtered.length}
                                onClick={() =>
                                  void bulkEdit({ kind: "shift", ticks: -120 })
                                }
                              >
                                16分前へ
                              </button>
                              <button
                                className="button"
                                disabled={busy || !filtered.length}
                                onClick={() =>
                                  void bulkEdit({ kind: "shift", ticks: 120 })
                                }
                              >
                                16分後へ
                              </button>
                            </span>
                            {track && fretted(track.instrument) && (
                              <span className="bulk-group">
                                <span>運指</span>
                                <button
                                  className="button"
                                  disabled={busy || !filtered.length}
                                  onClick={() =>
                                    void bulkEdit({
                                      kind: "lock",
                                      locked: true,
                                    })
                                  }
                                >
                                  固定
                                </button>
                                <button
                                  className="button"
                                  disabled={busy || !filtered.length}
                                  onClick={() =>
                                    void bulkEdit({
                                      kind: "lock",
                                      locked: false,
                                    })
                                  }
                                >
                                  固定を解除
                                </button>
                              </span>
                            )}
                            {track && fretted(track.instrument) && (
                              <span className="bulk-group">
                                <label>
                                  <span>奏法</span>
                                  <select
                                    aria-label="一括で付ける・外す奏法"
                                    value={bulkTechnique}
                                    onChange={(e) =>
                                      setBulkTechnique(
                                        e.target.value as Technique,
                                      )
                                    }
                                  >
                                    {TECHNIQUES.map((t) => (
                                      <option key={t.key} value={t.key}>
                                        {t.label}
                                      </option>
                                    ))}
                                  </select>
                                </label>
                                <button
                                  className="button"
                                  disabled={busy || !filtered.length}
                                  onClick={() =>
                                    void bulkEdit({
                                      kind: "technique",
                                      technique: bulkTechnique,
                                      on: true,
                                    })
                                  }
                                >
                                  付ける
                                </button>
                                <button
                                  className="button"
                                  disabled={busy || !filtered.length}
                                  onClick={() =>
                                    void bulkEdit({
                                      kind: "technique",
                                      technique: bulkTechnique,
                                      on: false,
                                    })
                                  }
                                >
                                  外す
                                </button>
                              </span>
                            )}
                            <span className="bulk-group">
                              <span>複製</span>
                              <button
                                className="button"
                                disabled={busy || !filtered.length}
                                onClick={copyShown}
                              >
                                コピー
                              </button>
                              <button
                                className="button"
                                disabled={busy || !clip}
                                title={
                                  clip
                                    ? `コピーした${clip.notes.length}音を、再生位置の小節の頭から貼り付けます`
                                    : "先に音符をコピーしてください"
                                }
                                onClick={() => void pasteClip()}
                              >
                                再生位置の小節へ貼り付け
                              </button>
                            </span>
                            <button
                              className="button danger"
                              disabled={busy || !filtered.length}
                              onClick={() => void bulkEdit({ kind: "delete" })}
                            >
                              <Trash2 size={13} />
                              削除
                            </button>
                          </div>
                          <p className="hint">
                            「要確認のみ」「選択範囲のみ」で絞り込んだ音符にまとめて適用します。元に戻すで1回の操作として取り消せます。コピーした音符は、再生位置のある小節の頭から、小節内の位置を保って貼り付けます（繰り返しのリフやサビに）。
                          </p>
                        </details>
                        <div className="note-list">
                          <table>
                            <thead>
                              <tr>
                                <th>小節・拍</th>
                                <th>実音</th>
                                <th>長さ</th>
                                <th>弦 / フレット</th>
                                <th>状態</th>
                              </tr>
                            </thead>
                            <tbody>
                              {filtered
                                .slice(currentPage * 40, currentPage * 40 + 40)
                                .map((n) => (
                                  <tr
                                    key={n.id}
                                    className={
                                      n.id === selected ? "selected" : ""
                                    }
                                    onClick={() => selectNote(n.id)}
                                  >
                                    <td>
                                      <button
                                        className="note-select"
                                        aria-current={
                                          n.id === selected || undefined
                                        }
                                        onClick={() => selectNote(n.id)}
                                      >
                                        {measureNumber(p, n.start_tick) ||
                                          "弱起"}{" "}
                                        :{" "}
                                        {beatNumber(p, n.start_tick).toFixed(2)}
                                      </button>
                                    </td>
                                    <td>
                                      {noteName(n.pitch, track!.instrument)}
                                    </td>
                                    <td>
                                      {(n.duration_tick / 480).toFixed(2)} 拍
                                    </td>
                                    <td>
                                      {!fretted(track!.instrument)
                                        ? "—"
                                        : n.string
                                          ? `${n.string}弦 / ${n.fret}f`
                                          : "未解決"}
                                      {fretted(track!.instrument) &&
                                        techniqueTag(
                                          techniqueSummary(track!.notes, n),
                                        )}
                                    </td>
                                    <td>
                                      <span
                                        className={`status-label ${n.warning ? "warning" : ""}`}
                                      >
                                        {n.edited
                                          ? "編集済み"
                                          : n.warning
                                            ? "要確認"
                                            : "推定"}
                                      </span>
                                    </td>
                                  </tr>
                                ))}
                            </tbody>
                          </table>
                        </div>
                        <div className="pagination">
                          <span>{filtered.length} 音</span>
                          <button
                            disabled={currentPage === 0}
                            onClick={() => setPage(currentPage - 1)}
                          >
                            前へ
                          </button>
                          <span>
                            {currentPage + 1} / {pageCount}
                          </span>
                          <button
                            disabled={currentPage + 1 >= pageCount}
                            onClick={() => setPage(currentPage + 1)}
                          >
                            次へ
                          </button>
                        </div>
                      </>
                    )}
                  </section>
                  <div className="side-panel">
                    {view === "player" && inPlaylist && activePlaylist && (
                      <SetlistPanel
                        list={activePlaylist}
                        current={data.root}
                        next={nextProject?.root}
                        songs={known}
                        missing={missing}
                        busy={busy}
                        onOpen={(root) =>
                          openFromPlaylist(activePlaylist, root)
                        }
                        onNormalize={(on) =>
                          setNormalize(activePlaylist.id, on)
                        }
                      />
                    )}
                    {view !== "player" && (
                      <section
                        className="inspector selection-panel"
                        aria-labelledby="selection-heading"
                      >
                        <div className="inspector-title">
                          {view === "chords" ? (
                            <Music2 size={16} aria-hidden="true" />
                          ) : (
                            <Pencil size={16} aria-hidden="true" />
                          )}
                          <h2 id="selection-heading">
                            {view === "chords"
                              ? "選択したコード"
                              : "選択した音符"}
                          </h2>
                        </div>
                        <fieldset disabled={busy}>
                          {view === "chords" ? (
                            <>
                              {chordTick === null ? (
                                <p className="hint">
                                  コード譜の拍を選択すると、コードを追加・変更できます。
                                </p>
                              ) : (
                                <ChordEditor
                                  project={p}
                                  tick={chordTick}
                                  offset={sheetOffset}
                                  onEdit={editChord}
                                />
                              )}
                              <h3>コードの複製</h3>
                              <p className="hint">
                                波形で選択した範囲の小節のコードをコピーし、繰り返しの部分（2番のAメロ、サビなど）の頭の拍を選んで貼り付けます。貼り付け先の同じ数の小節のコードを置き換えます。
                              </p>
                              <div className="chord-copy">
                                <button
                                  className="button secondary"
                                  disabled={busy || !span}
                                  title={
                                    span
                                      ? undefined
                                      : "波形をドラッグして範囲を選択すると使えます"
                                  }
                                  onClick={copySpanChords}
                                >
                                  選択範囲の小節をコピー
                                </button>
                                <button
                                  className="button secondary"
                                  disabled={busy || !chordClip}
                                  onClick={() => void pasteSpanChords()}
                                >
                                  {chordClip
                                    ? `${chordClip.bars}小節分を再生位置の小節へ貼り付け`
                                    : "再生位置の小節へ貼り付け"}
                                </button>
                              </div>
                            </>
                          ) : (
                            <>
                              {note && track ? (
                                <NoteEditor
                                  note={note}
                                  track={track}
                                  onEdit={editNote}
                                  onDelete={() => deleteNote(false)}
                                />
                              ) : (
                                <p className="hint">
                                  譜面か一覧から音符を選択すると、音高・音価・運指を編集できます。
                                </p>
                              )}
                            </>
                          )}
                        </fieldset>
                      </section>
                    )}
                    <section className="mixer-panel" aria-label="ミキサー">
                      <div className="inspector-title">
                        <SlidersHorizontal size={16} />
                        <h2>ミキサー</h2>
                        {p.tracks.some((t) => t.stem) && !channels && (
                          <span className="mixer-status">準備中</span>
                        )}
                      </div>
                      {p.tracks.map((t) => (
                        <MixerChannel
                          key={t.id}
                          icon={
                            t.instrument === "drums" ? (
                              <Drum size={15} />
                            ) : t.instrument === "vocals" ? (
                              <Mic size={15} />
                            ) : (
                              <Guitar size={15} />
                            )
                          }
                          name={t.name}
                          id={t.id}
                          detail={t.stem ? undefined : "採譜音のみ"}
                          detailTitle="分離音がないため、採譜音の再生だけに効きます"
                          controls={mixerControls}
                        >
                          {t.instrument === "vocals" &&
                            t.stem &&
                            !p.extra_stems?.length && (
                              <button
                                className="split-vocals"
                                disabled={busy}
                                title="初回は分離モデル（約53MB）をダウンロードします。モデルのライセンスは未確認のため個人利用に限ります"
                                onClick={() => void splitVocals()}
                              >
                                メインとコーラスに分ける
                              </button>
                            )}
                        </MixerChannel>
                      ))}
                      {p.extra_stems?.map((extra) => (
                        <MixerChannel
                          key={extra.id}
                          icon={<Mic size={15} />}
                          name={extra.name}
                          id={extra.id}
                          detail="ボーカルから分離"
                          controls={mixerControls}
                        />
                      ))}
                      {channels?.some((c) => c.id === "other") && (
                        <MixerChannel
                          icon={<AudioLines size={15} />}
                          name="その他"
                          id="other"
                          detail="分離されなかった音"
                          controls={mixerControls}
                        />
                      )}
                      <PracticeSave
                        key={data.root}
                        saved={currentItem?.practice}
                        countIn={countIn}
                        disabled={!currentItem || busy}
                        onSave={savePractice}
                        onClear={() =>
                          activePlaylist &&
                          currentItem &&
                          changePlaylist(activePlaylist.id, (l) =>
                            setPractice(l, currentItem.root, undefined),
                          )
                        }
                      />
                    </section>
                    {view === "player" && partTuning && (
                      <aside
                        className="inspector"
                        aria-label="楽器とチューニング"
                      >
                        <fieldset disabled={busy}>{partTuning}</fieldset>
                      </aside>
                    )}
                    {view !== "player" && (
                      <aside className="inspector" aria-label="譜面を調整">
                        <div className="inspector-title">
                          <SlidersHorizontal size={16} />
                          <h2>譜面を調整</h2>
                        </div>
                        <fieldset disabled={busy}>
                          <h3>曲の設定</h3>
                          <NumberField
                            label="曲頭のテンポ（BPM）"
                            value={p.tempo_map[0].bpm}
                            min={30}
                            max={300}
                            step={0.1}
                            onChange={(bpm) =>
                              regrid({
                                tempo_map: [
                                  { tick: 0, bpm },
                                  ...p.tempo_map.slice(1),
                                ],
                              })
                            }
                          />
                          <TempoChanges
                            key={data.root}
                            project={p}
                            getPosition={playhead.get}
                            onChange={(tempo_map) => regrid({ tempo_map })}
                          />
                          <label className="field">
                            <span>拍子</span>
                            <select
                              value={`${p.beats}/${p.beat_type}`}
                              onChange={(e) => {
                                const [beats, bt] = e.target.value
                                  .split("/")
                                  .map(Number);
                                try {
                                  void commit(withMeter(p, beats, bt as 4 | 8));
                                } catch (e) {
                                  setError(messageOf(e));
                                }
                              }}
                            >
                              {["4/4", "3/4", "6/8"].map((v) => (
                                <option key={v}>{v}</option>
                              ))}
                            </select>
                          </label>
                          <NumberField
                            label="弱起の長さ（拍）"
                            value={(p.pickup_ticks ?? 0) / (1920 / p.beat_type)}
                            min={0}
                            max={p.beats - 20 / (1920 / p.beat_type)}
                            step="any"
                            onChange={(beats) => {
                              const edited = withPickup(p, beats);
                              if ("error" in edited) {
                                setError(edited.error);
                                return false;
                              }
                              stopPlayback();
                              return commit(edited.project);
                            }}
                          />
                          <p className="hint">
                            0で解除。冒頭の休符を省略し、次を1小節目にします。
                            {p.beat_type === 8 ? "八分音符" : "四分音符"}
                            を1拍と数えます。音符の時刻は変わりません。
                          </p>
                          {!!((p.pickup_ticks ?? 0) % 60) && (
                            <p className="hint">
                              三連符の途中から始まる弱起は、MusicXMLの読み込み先で音符がずれる場合があります。読み込み後に確認してください。
                            </p>
                          )}
                          {!!p.pickup_ticks &&
                            p.tempo_map.some(
                              (point) =>
                                point.tick > scoreStart(p) &&
                                point.tick < (p.beats * 1920) / p.beat_type &&
                                point.tick % 20 !== 0,
                            ) && (
                              <p className="hint">
                                弱起内の細かな位置のテンポ変更は、MusicXMLの読み込み先で位置が丸められる場合があります。読み込み後にテンポを確認してください。
                              </p>
                            )}
                          <NumberField
                            label="小節頭（秒）"
                            value={p.first_beat_sec}
                            min={-24}
                            max={p.duration_sec - 0.1}
                            step={0.01}
                            onChange={(first_beat_sec) =>
                              regrid({ first_beat_sec })
                            }
                          />
                          <p className="hint">
                            負の値で、音声開始より前に小節頭を置けます。
                          </p>
                          <label className="field">
                            <span>調号</span>
                            <select
                              value={p.key_fifths}
                              onChange={(e) =>
                                void commit({
                                  ...p,
                                  key_fifths: Number(e.target.value),
                                })
                              }
                            >
                              {Array.from({ length: 15 }, (_, i) => i - 7).map(
                                (f) => (
                                  <option key={f} value={f}>
                                    {keySignatureLabel(f)}
                                  </option>
                                ),
                              )}
                            </select>
                          </label>
                          {estimatedKey(p) && (
                            <p className="hint key-estimate">
                              解析の推定：{estimatedKey(p)!.label}
                              {estimatedKey(p)!.fifths !== p.key_fifths && (
                                <button
                                  className="text-button key-apply"
                                  onClick={() =>
                                    void commit({
                                      ...p,
                                      key_fifths: estimatedKey(p)!.fifths,
                                    })
                                  }
                                >
                                  調号を
                                  {keySignatureLabel(estimatedKey(p)!.fifths)}
                                  にする
                                </button>
                              )}
                            </p>
                          )}
                          {partTuning}
                        </fieldset>
                        <details className="warnings">
                          <summary>解析について・確認事項</summary>
                          {[...p.warnings, ...(track?.warnings ?? [])].map(
                            (w, i) => (
                              <p key={i}>{w}</p>
                            ),
                          )}
                          <p>
                            実音から押さえやすい運指を推定しています。元の演奏と同じ指使いとは限りません。
                          </p>
                        </details>
                      </aside>
                    )}
                  </div>
                </div>
              )}
              {!p.tracks.length && !busy && (
                <div className="waiting">
                  <Music2 size={28} />
                  <h2>採譜の準備ができました</h2>
                  <p>範囲と音源の種類を選び、「採譜する」を押してください。</p>
                </div>
              )}
            </>
          )}
        </div>
        <footer className="transport">
          <div className="transport-controls">
            <button
              aria-label="プレイリストの前の曲"
              title="プレイリストの前の曲"
              disabled={!previousSong || foregroundBusy}
              onClick={() =>
                previousSong &&
                void loadProject(
                  previousSong.root,
                  playing || waitUntil !== null,
                  true,
                )
              }
            >
              <SkipBack size={16} />
            </button>
            <button
              aria-label="停止"
              title="停止（先頭へ戻る）"
              disabled={!p}
              onClick={() => {
                cancelWait();
                setPlaying(false);
                seek(homePosition(loop));
              }}
            >
              <Square size={16} />
            </button>
            <button
              aria-label="1小節戻る"
              aria-keyshortcuts="ArrowLeft"
              title="1小節戻る（←、Shift+← でセクション）"
              disabled={!p}
              onClick={() => stepBar(-1)}
            >
              <ChevronsLeft size={16} />
            </button>
            <button
              className="play-button"
              aria-label={playing || waitUntil !== null ? "一時停止" : "再生"}
              aria-keyshortcuts="Space"
              title={
                playing || waitUntil !== null
                  ? "一時停止（Space）"
                  : "再生（Space）"
              }
              disabled={!p || (foregroundBusy && waitUntil === null)}
              onClick={togglePlayback}
            >
              {playing || waitUntil !== null ? (
                <Pause size={19} />
              ) : (
                <Play size={19} />
              )}
            </button>
            <button
              aria-label="1小節進む"
              aria-keyshortcuts="ArrowRight"
              title="1小節進む（→、Shift+→ でセクション）"
              disabled={!p}
              onClick={() => stepBar(1)}
            >
              <ChevronsRight size={16} />
            </button>
            <button
              aria-label="プレイリストの次の曲"
              title="プレイリストの次の曲"
              disabled={!nextSong || foregroundBusy}
              onClick={() =>
                nextSong &&
                void loadProject(
                  nextSong.root,
                  playing || waitUntil !== null,
                  true,
                )
              }
            >
              <SkipForward size={16} />
            </button>
            <label
              className="loop-mode"
              title="ループ範囲（L で選択範囲のループを切り替え）"
            >
              <Repeat2 size={18} />
              <select
                aria-label="ループ範囲"
                value={loopMode}
                onChange={(e) => {
                  const mode = e.target.value as typeof loopMode;
                  if (mode === "range" && loopMode !== "range")
                    loopBefore.current = loopMode;
                  setLoopMode(mode);
                }}
              >
                <option value="off">ループなし</option>
                <option value="range" disabled={!p}>
                  選択範囲
                </option>
                <option value="song" disabled={!p}>
                  この曲
                </option>
                <option value="playlist" disabled={!inPlaylist}>
                  プレイリスト全体
                </option>
              </select>
            </label>
            {p ? (
              <TimeDisplay duration={p.duration_sec} />
            ) : (
              // Without a song every control here is off; say what turns them on.
              <span className="transport-idle">
                {restoring ? "曲を読み込んでいます…" : "曲を開くと再生できます"}
              </span>
            )}
            {waitUntil !== null && <GapCountdown until={waitUntil} />}
            <span className="sr-only" aria-live="polite">
              {gapAnnouncement}
            </span>
          </div>
          <div className="source-switch" role="group" aria-label="再生音源">
            {[
              ["original", "原音"],
              ["synth", "採譜音"],
            ].map(([value, label]) => (
              <button
                key={value}
                className={source === value ? "active" : ""}
                aria-pressed={source === value}
                disabled={!p || (value === "synth" && !track)}
                onClick={() => setSource(value)}
              >
                {label}
              </button>
            ))}
          </div>
          <div className="transport-right">
            <label title="再生速度（[ で遅く、] で速く）">
              速度
              <select
                aria-label="再生速度"
                aria-keyshortcuts="[ ]"
                value={rate}
                onChange={(e) => setRate(Number(e.target.value))}
              >
                {Array.from({ length: 21 }, (_, i) => 0.5 + i * 0.05).map(
                  (v) => (
                    <option key={v} value={Number(v.toFixed(2))}>
                      {v.toFixed(2)}×
                    </option>
                  ),
                )}
              </select>
            </label>
            <details className="trainer-menu">
              <summary
                className={training ? "enabled" : ""}
                title="段階練習：ループのたびに速度を上げる"
                aria-label="段階練習"
              >
                <Gauge size={17} />
                {training && (
                  <span className="trainer-status">
                    {lapsToNextStep(trainer, laps) === null
                      ? "目標"
                      : `あと${lapsToNextStep(trainer, laps)}回`}
                  </span>
                )}
              </summary>
              <TrainerPanel
                trainer={trainer}
                training={training}
                laps={laps}
                rate={rate}
                disabled={!p}
                onStart={startTraining}
                onStop={() => setTraining(false)}
              />
            </details>
            <div className="key-shift" role="group" aria-label="キー">
              <button
                aria-label="キーを下げる"
                title="キーを半音下げる"
                disabled={semitones <= -12}
                onClick={() => setSemitones(semitones - 1)}
              >
                <Minus size={14} />
              </button>
              <button
                className="key-value"
                title="元のキーに戻す"
                aria-label={`${keyLabel}（元のキーに戻す）`}
                onClick={() => setSemitones(0)}
              >
                {keyLabel}
              </button>
              <button
                aria-label="キーを上げる"
                title="キーを半音上げる"
                disabled={semitones >= 12}
                onClick={() => setSemitones(semitones + 1)}
              >
                <Plus size={14} />
              </button>
            </div>
            <button
              aria-pressed={countIn}
              className={countIn ? "enabled" : ""}
              onClick={() => setCountIn((v) => !v)}
              title="カウントイン（再生前に1小節）"
              aria-label="カウントイン"
            >
              <Timer size={17} />
            </button>
            <button
              aria-pressed={metronome}
              className={metronome ? "enabled" : ""}
              onClick={() => setMetronome((v) => !v)}
              title="メトロノーム"
              aria-label="メトロノーム"
            >
              <Music2 size={17} />
            </button>
            <label
              className="master-volume"
              title={data ? "この曲の音量（曲ごとに保存）" : "全体の音量"}
            >
              <Volume2 size={16} />
              <input
                type="range"
                aria-label={data ? "この曲の音量" : "全体の音量"}
                min={0}
                max={1}
                step={0.01}
                value={masterVolume}
                onChange={(e) => changeVolume(Number(e.target.value))}
              />
            </label>
            <span className="offline">
              <span className="local-dot" />
              この端末で処理
            </span>
          </div>
        </footer>
      </main>
      {question && (
        <ConfirmDialog
          question={question.question}
          onAnswer={(yes) => {
            question.answer(yes);
            setQuestion(null);
          }}
        />
      )}
      {printedSetlist && (
        <div
          className="print-preview"
          role="dialog"
          aria-modal="true"
          aria-label="セットリストの印刷プレビュー"
          onKeyDown={(e) => {
            if (e.key === "Escape") closeSetlistPrint();
          }}
        >
          <div className="print-actions">
            <strong>セットリストの印刷プレビュー（A4）</strong>
            <label className="field">
              <select
                aria-label="フォント"
                value={setlistStyle.font}
                onChange={(e) =>
                  changeSetlistStyle({ font: e.target.value as SetlistFont })
                }
              >
                {SETLIST_FONTS.map((f) => (
                  <option key={f.id} value={f.id}>
                    {f.label}
                  </option>
                ))}
              </select>
            </label>
            <label className="check">
              <input
                type="checkbox"
                checked={setlistStyle.inverted}
                onChange={(e) =>
                  changeSetlistStyle({ inverted: e.target.checked })
                }
              />
              白黒反転
            </label>
            <button
              autoFocus
              onClick={() =>
                void printScore().catch((e) => setError(messageOf(e)))
              }
            >
              印刷・PDFに保存
            </button>
            <button onClick={closeSetlistPrint}>閉じる</button>
          </div>
          <SetlistSheet
            list={printedSetlist}
            songs={known}
            style={setlistStyle}
          />
        </div>
      )}
      {printView && p && data && (
        <div
          className="print-preview"
          role="dialog"
          aria-modal="true"
          aria-label="印刷プレビュー"
          onKeyDown={(e) => {
            if (e.key === "Escape") closePrint();
          }}
        >
          <div className="print-actions">
            <strong>印刷プレビュー</strong>
            <label className="field print-mode">
              <select
                ref={printChoice}
                aria-label="印刷する譜面"
                value={printMode}
                onChange={(e) =>
                  setPrintMode(e.target.value as "score" | "chords")
                }
              >
                <option value="score">五線譜 ＋ TAB（全パート）</option>
                <option value="chords">コード譜</option>
              </select>
            </label>
            <button
              disabled={printMode === "score" && !printReady}
              onClick={() =>
                void printScore().catch((e) => setError(messageOf(e)))
              }
            >
              印刷・PDFに保存
            </button>
            <button onClick={closePrint}>閉じる</button>
          </div>
          {printMode === "chords" ? (
            <div className="score-paper">
              <h2 className="chord-title">{p.title}</h2>
              {sheetCaption && <p className="chord-caption">{sheetCaption}</p>}
              <ChordSheet
                project={p}
                offset={sheetOffset}
                degree={degreeNames}
                diagram={sheetDiagram}
              />
            </div>
          ) : (
            <Score
              xml={data.xml}
              project={p}
              trackIndex={-1}
              onSelect={() => {}}
              chordOffsets={scoreChordOffsets}
              onReady={() => setPrintReady(true)}
            />
          )}
        </div>
      )}
    </div>
  );
}
