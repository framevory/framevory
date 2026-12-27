import { ApiProblem } from "./api/client";
import { uploadFile, type UploadProgress } from "./upload";

export type UploadStatus = "waiting" | "running" | "completed" | "failed" | "cancelled";

export interface UploadItem {
  id: number;
  orgId: string;
  file: File;
  path: string;
  status: UploadStatus;
  uploadId?: string;
  progress?: UploadProgress;
  error?: unknown;
}

type Listener = () => void;

/** Files sent one after the other; a completed file leaves when `onFinished` resolves. */
export class UploadQueue {
  private items: readonly UploadItem[] = [];
  private readonly listeners = new Set<Listener>();
  private readonly controllers = new Map<number, AbortController>();
  private running = false;
  private nextId = 1;

  constructor(private readonly onFinished: (orgId: string) => Promise<unknown>) {}

  readonly subscribe = (listener: Listener): (() => void) => {
    this.listeners.add(listener);
    return () => {
      this.listeners.delete(listener);
    };
  };

  readonly snapshot = (): readonly UploadItem[] => this.items;

  /** Return true while a file waits or is sent. */
  active(): boolean {
    return this.items.some((item) => item.status === "waiting" || item.status === "running");
  }

  /** Queue files of an organization; folder files keep their relative path. */
  add(orgId: string, files: readonly File[]): void {
    const added = files.map((file) => ({
      id: this.nextId++,
      orgId,
      file,
      path: file.webkitRelativePath || file.name,
      status: "waiting" as const,
    }));
    this.set([...this.items, ...added]);
    void this.run();
  }

  /** Stop a waiting or running upload; a retry resumes it. */
  cancel(id: number): void {
    const item = this.items.find((entry) => entry.id === id);
    if (item?.status !== "waiting" && item?.status !== "running") return;
    this.controllers.get(id)?.abort();
    this.patch(id, { status: "cancelled", progress: undefined });
  }

  /** Queue a failed or cancelled upload again. */
  retry(id: number): void {
    const item = this.items.find((entry) => entry.id === id);
    if (item?.status !== "failed" && item?.status !== "cancelled") return;
    this.patch(id, { status: "waiting", progress: undefined, error: undefined });
    void this.run();
  }

  /** Remove the failed and cancelled uploads of an organization from the list. */
  clearStopped(orgId: string): void {
    this.set(
      this.items.filter(
        (item) => item.orgId !== orgId || (item.status !== "failed" && item.status !== "cancelled"),
      ),
    );
  }

  private set(items: readonly UploadItem[]): void {
    this.items = items;
    for (const listener of this.listeners) listener();
  }

  private patch(id: number, change: Partial<UploadItem>): void {
    this.set(this.items.map((item) => (item.id === id ? { ...item, ...change } : item)));
  }

  private async run(): Promise<void> {
    if (this.running) return;
    this.running = true;
    try {
      for (;;) {
        const item = this.items.find((entry) => entry.status === "waiting");
        if (!item) break;
        await this.send(item);
      }
    } finally {
      this.running = false;
    }
  }

  private async send(item: UploadItem): Promise<void> {
    const controller = new AbortController();
    this.controllers.set(item.id, controller);
    this.patch(item.id, { status: "running" });
    try {
      const state = await uploadFile(
        item.orgId,
        item.file,
        (progress) => {
          if (controller.signal.aborted) return;
          this.patch(item.id, { progress, uploadId: progress.uploadId });
        },
        controller.signal,
      );
      if (controller.signal.aborted) return;
      if (state.status === "completed") this.patch(item.id, { status: "completed" });
      else {
        const code = state.error_code ?? "upload_failed";
        this.patch(item.id, { status: "failed", error: new ApiProblem(422, code, code) });
      }
    } catch (error) {
      if (!controller.signal.aborted) this.patch(item.id, { status: "failed", error });
    } finally {
      this.controllers.delete(item.id);
      void this.onFinished(item.orgId).then(() => {
        this.dropCompleted(item.id);
      });
    }
  }

  private dropCompleted(id: number): void {
    this.set(this.items.filter((item) => item.id !== id || item.status !== "completed"));
  }
}
