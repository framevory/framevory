import { FolderUp, Upload, X } from "lucide-react";
import { useRef, useState } from "react";
import { useTranslation } from "react-i18next";

import { Alert, Button } from "../../components/ui";
import { useUploads } from "./UploadProvider";

const ACCEPT = "image/*,video/*,.dng,.cr2,.cr3,.nef,.arw,.orf,.rw2,.raf,.pef,.srw,.heic,.heif";
const EXTENSIONS = new Set(ACCEPT.split(",").filter((item) => item.startsWith(".")));

/** Return true for photos and videos; folders also hold other files. */
function isMedia(file: File): boolean {
  if (file.name.startsWith(".")) return false;
  if (file.type.startsWith("image/") || file.type.startsWith("video/")) return true;
  const dot = file.name.lastIndexOf(".");
  return dot > 0 && EXTENSIONS.has(file.name.slice(dot).toLowerCase());
}

/** Button that chooses files, or a whole folder, and queues them for upload. */
export function UploadButton({ orgId, folder = false }: { orgId: string; folder?: boolean }) {
  const { t } = useTranslation();
  const uploads = useUploads(orgId);
  const input = useRef<HTMLInputElement>(null);
  const [skipped, setSkipped] = useState(0);
  const Icon = folder ? FolderUp : Upload;

  const queue = (chooser: HTMLInputElement) => {
    const chosen = Array.from(chooser.files ?? []);
    chooser.value = "";
    const media = chosen.filter(isMedia);
    setSkipped(chosen.length - media.length);
    if (media.length > 0) uploads.add(media);
  };

  return (
    <div className="relative md:ml-auto">
      <input
        ref={(element) => {
          input.current = element;
          if (folder) element?.setAttribute("webkitdirectory", "");
        }}
        type="file"
        multiple
        accept={folder ? undefined : ACCEPT}
        className="sr-only"
        tabIndex={-1}
        aria-label={t(folder ? "uploads.chooseFolder" : "library.chooseFiles")}
        onChange={(event) => {
          queue(event.target);
        }}
      />
      <Button
        variant={folder ? "secondary" : "primary"}
        busy={!folder && uploads.busy}
        disabled={false}
        onClick={() => input.current?.click()}
      >
        <Icon aria-hidden className="size-4" />
        {t(folder ? "uploads.folder" : "library.upload")}
      </Button>
      {skipped > 0 && (
        <div className="absolute right-0 top-full z-30 mt-2 w-80 max-w-[90vw]">
          <Alert tone="info">
            <div className="flex items-start justify-between gap-2">
              {t("uploads.skipped", { count: skipped })}
              <button
                type="button"
                aria-label={t("common.close")}
                className="-m-1 rounded-lg p-1"
                onClick={() => {
                  setSkipped(0);
                }}
              >
                <X aria-hidden className="size-4" />
              </button>
            </div>
          </Alert>
        </div>
      )}
    </div>
  );
}
