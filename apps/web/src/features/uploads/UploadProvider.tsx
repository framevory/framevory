import { useQueryClient } from "@tanstack/react-query";
import {
  createContext,
  type ReactNode,
  useContext,
  useEffect,
  useState,
  useSyncExternalStore,
} from "react";

import { UploadQueue } from "../../lib/uploadQueue";

const UploadContext = createContext<UploadQueue | null>(null);

/** Keep one upload queue for the whole app, so uploads go on while pages change. */
export function UploadProvider({ children }: { children: ReactNode }) {
  const queryClient = useQueryClient();
  const [queue] = useState(
    () =>
      new UploadQueue((orgId) => {
        void queryClient.invalidateQueries({ queryKey: ["assets", orgId] });
        void queryClient.invalidateQueries({ queryKey: ["home", orgId] });
        return queryClient.invalidateQueries({ queryKey: ["uploads", orgId] });
      }),
  );

  useEffect(() => {
    const warn = (event: BeforeUnloadEvent) => {
      if (queue.active()) event.preventDefault();
    };
    globalThis.addEventListener("beforeunload", warn);
    return () => {
      globalThis.removeEventListener("beforeunload", warn);
    };
  }, [queue]);

  return <UploadContext value={queue}>{children}</UploadContext>;
}

/** Uploads of one organization and the actions on them. */
export function useUploads(orgId: string) {
  const queue = useContext(UploadContext);
  if (!queue) throw new Error("UploadProvider is missing");
  const all = useSyncExternalStore(queue.subscribe, queue.snapshot);
  const items = all.filter((item) => item.orgId === orgId);
  return {
    items,
    busy: items.some((item) => item.status === "waiting" || item.status === "running"),
    add: (files: readonly File[]) => {
      queue.add(orgId, files);
    },
    cancel: (id: number) => {
      queue.cancel(id);
    },
    retry: (id: number) => {
      queue.retry(id);
    },
    clearStopped: () => {
      queue.clearStopped(orgId);
    },
  };
}
