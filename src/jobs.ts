/**
 * The app's jobs: at most one in the foreground (the editor waits for it) and one audio
 * analysis in the background (the user goes on with other songs).
 *
 * The rules live here rather than in the screen's state because the screen's state is a
 * snapshot: code that awaited a dialog or the worker would read whether a job runs as it
 * was before the await, and could start a second job beside the first.
 */

export interface AnalysisTask {
  root: string;
  title: string;
  /** The worker job id 解析を中止 stops. */
  id: string;
}

export interface JobState {
  /** A foreground job runs. */
  busy: boolean;
  /** It runs under `Jobs.id`, so 中止 can stop it (saving and exporting cannot). */
  cancellable: boolean;
  analysis: AnalysisTask | null;
}

export interface RunOptions {
  cancellable?: boolean;
  /**
   * The song a job would change. It is refused while that song is analysed in the
   * background; opening songs (navigation) passes none.
   */
  song?: string;
}

/** What run() and analyse() return for a job they did not start. */
export const REFUSED = Symbol("refused");

const IDLE: JobState = { busy: false, cancellable: false, analysis: null };

export class Jobs {
  private state = IDLE;
  private listeners = new Set<() => void>();
  private current = "";
  private stops = false;
  private analysisStops = false;

  /** `stop` tells the worker to stop the job with that id (bridge.cancel). */
  constructor(
    private stopJob: (id: string) => unknown,
    private newId: () => string = () => crypto.randomUUID(),
  ) {}

  subscribe = (listener: () => void) => {
    this.listeners.add(listener);
    return () => {
      this.listeners.delete(listener);
    };
  };
  snapshot = () => this.state;

  /** The worker job id of the running foreground job; empty when none runs. */
  get id() {
    return this.current;
  }
  /** Whether 中止 was pressed during the running foreground job. */
  get stopped() {
    return this.stops;
  }
  get analysis() {
    return this.state.analysis;
  }
  get analysisStopped() {
    return this.analysisStops;
  }
  /** Whether `root` is being analysed in the background. */
  analysing(root: string) {
    return !!root && this.state.analysis?.root === root;
  }

  /**
   * Runs `job` in the foreground. Returns its result, or `refused` without running it
   * when a foreground job runs or the song it would change is being analysed. A failure
   * is the caller's to show: it is rethrown once the job has ended.
   */
  async run<T>(
    job: () => Promise<T>,
    { cancellable = false, song }: RunOptions = {},
  ): Promise<T | typeof REFUSED> {
    if (this.state.busy || (song !== undefined && this.analysing(song)))
      return REFUSED;
    this.current = this.newId();
    this.stops = false;
    this.set({ busy: true, cancellable });
    try {
      return await job();
    } finally {
      this.current = "";
      this.set({ busy: false, cancellable: false });
    }
  }

  /**
   * Gives the running job a new worker id, for a job of several worker requests that
   * 中止 must reach one at a time (each file of a batch import).
   */
  renew() {
    if (this.state.busy) this.current = this.newId();
    return this.current;
  }

  /** 中止: stops the running foreground job, if it can be stopped. */
  stop() {
    if (!this.state.cancellable || !this.current) return;
    this.stops = true;
    void this.stopJob(this.current);
  }

  /**
   * Runs `job` as the background analysis of `root`. Returns `refused` without running it
   * while another analysis runs. Failures are rethrown, as for run().
   */
  async analyse<T>(
    root: string,
    title: string,
    job: (task: AnalysisTask) => Promise<T>,
  ): Promise<T | typeof REFUSED> {
    if (this.state.analysis) return REFUSED;
    const task = { root, title, id: this.newId() };
    this.analysisStops = false;
    this.set({ analysis: task });
    try {
      return await job(task);
    } finally {
      this.set({ analysis: null });
    }
  }

  /** 解析を中止. */
  stopAnalysis() {
    const task = this.state.analysis;
    if (!task) return;
    this.analysisStops = true;
    void this.stopJob(task.id);
  }

  private set(change: Partial<JobState>) {
    this.state = { ...this.state, ...change };
    for (const listener of this.listeners) listener();
  }
}
