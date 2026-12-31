import { describe, expect, it } from "vitest";
import { Jobs, REFUSED } from "./jobs";

/** A job that runs until finish() or fail() is called. */
function pending<T = string>() {
  let finish!: (value: T) => void;
  let fail!: (error: Error) => void;
  const promise = new Promise<T>((resolve, reject) => {
    finish = resolve;
    fail = reject;
  });
  return { job: () => promise, finish, fail };
}

function setup() {
  const stopped: string[] = [];
  let n = 0;
  const jobs = new Jobs(
    (id) => stopped.push(id),
    () => `job-${++n}`,
  );
  const states: string[] = [];
  jobs.subscribe(() => {
    const s = jobs.snapshot();
    states.push(
      `${s.busy ? "busy" : "idle"}${s.cancellable ? "+cancellable" : ""}${s.analysis ? ` analysing ${s.analysis.root}` : ""}`,
    );
  });
  return { jobs, stopped, states };
}

describe("foreground jobs", () => {
  it("runs one at a time, even when both are started before either awaits", async () => {
    const { jobs } = setup();
    const first = pending();
    const running = jobs.run(first.job);
    // Started from the same stale render: the second is refused, not run beside it.
    expect(await jobs.run(async () => "second")).toBe(REFUSED);
    first.finish("first");
    expect(await running).toBe("first");
    expect(await jobs.run(async () => "third")).toBe("third");
  });

  it("shows busy while running and idle after, a failure included", async () => {
    const { jobs, states } = setup();
    const job = pending();
    const running = jobs.run(job.job, { cancellable: true });
    expect(jobs.snapshot()).toMatchObject({ busy: true, cancellable: true });
    job.fail(new Error("壊れています"));
    await expect(running).rejects.toThrow("壊れています");
    expect(jobs.snapshot()).toMatchObject({ busy: false, cancellable: false });
    expect(states).toEqual(["busy+cancellable", "idle"]);
    expect(jobs.id).toBe("");
  });

  it("stops only a job that can be stopped, under its own id", async () => {
    const { jobs, stopped } = setup();
    const save = pending();
    const saving = jobs.run(save.job);
    jobs.stop();
    expect(stopped).toEqual([]);
    expect(jobs.stopped).toBe(false);
    save.finish("");
    await saving;

    const analyse = pending();
    const analysing = jobs.run(analyse.job, { cancellable: true });
    const id = jobs.id;
    jobs.stop();
    expect(stopped).toEqual([id]);
    expect(jobs.stopped).toBe(true);
    analyse.finish("");
    await analysing;
    // The next job starts unstopped.
    await jobs.run(async () => expect(jobs.stopped).toBe(false));
  });

  it("gives each step of a batch its own id, so 中止 reaches the step in progress", async () => {
    const { jobs, stopped } = setup();
    const ids: string[] = [];
    await jobs.run(
      async () => {
        ids.push(jobs.id, jobs.renew());
        jobs.stop();
        // A stopped batch stays stopped across its steps.
        jobs.renew();
        expect(jobs.stopped).toBe(true);
      },
      { cancellable: true },
    );
    expect(new Set(ids).size).toBe(2);
    expect(stopped).toEqual([ids[1]]);
    expect(jobs.renew()).toBe("");
  });
});

describe("background analysis", () => {
  it("runs one analysis at a time beside the foreground jobs", async () => {
    const { jobs, states } = setup();
    const analysis = pending();
    const running = jobs.analyse("/songs/a", "A", analysis.job);
    expect(jobs.analysing("/songs/a")).toBe(true);
    expect(jobs.analysing("/songs/b")).toBe(false);
    expect(await jobs.analyse("/songs/b", "B", async () => "b")).toBe(REFUSED);
    // Another song can be edited and saved meanwhile.
    expect(await jobs.run(async () => "saved", { song: "/songs/b" })).toBe(
      "saved",
    );
    analysis.finish("a");
    expect(await running).toBe("a");
    expect(jobs.analysis).toBeNull();
    expect(states).toEqual([
      "idle analysing /songs/a",
      "busy analysing /songs/a",
      "idle analysing /songs/a",
      "idle",
    ]);
  });

  it("refuses changes to the song being analysed, but not opening songs", async () => {
    const { jobs } = setup();
    const analysis = pending();
    const running = jobs.analyse("/songs/a", "A", analysis.job);
    expect(await jobs.run(async () => "edit", { song: "/songs/a" })).toBe(
      REFUSED,
    );
    expect(await jobs.run(async () => "open")).toBe("open");
    analysis.fail(new Error("失敗"));
    await expect(running).rejects.toThrow("失敗");
    expect(await jobs.run(async () => "edit", { song: "/songs/a" })).toBe(
      "edit",
    );
  });

  it("reports the analysis as stopped until the next one starts", async () => {
    const { jobs } = setup();
    await jobs.analyse("/a", "a", async () => {
      expect(jobs.analysisStopped).toBe(false);
      jobs.stopAnalysis();
    });
    expect(jobs.analysisStopped).toBe(true);
    await jobs.analyse("/a", "a", async () => {
      expect(jobs.analysisStopped).toBe(false);
    });
  });

  it("stops the analysis under its task's id", async () => {
    const { jobs, stopped } = setup();
    const analysis = pending();
    let task = "";
    const running = jobs.analyse("/songs/a", "A", (t) => {
      task = t.id;
      return analysis.job();
    });
    jobs.stopAnalysis();
    expect(stopped).toEqual([task]);
    analysis.finish("");
    await running;
    jobs.stopAnalysis();
    expect(stopped).toHaveLength(1);
  });
});
