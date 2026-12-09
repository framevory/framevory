import { FolderUp, Upload } from "lucide-react";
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

/** Buttons that choose files, or a whole folder, and queue them for upload. */
export function UploadButtons({ orgId, folder = false }: { orgId: string; folder?: boolean }) {
  const { t } = useTranslation();
  const uploads = useUploads(orgId);
  const files = useRef<HTMLInputElement>(null);
  const folders = useRef<HTMLInputElement>(null);
  const [skipped, setSkipped] = useState(0);

  const queue = (input: HTMLInputElement) => {
    const chosen = Array.from(input.files ?? []);
    input.value = "";
    const media = chosen.filter(isMedia);
    setSkipped(chosen.length - media.length);
    if (media.length > 0) uploads.add(media);
  };

  return (
    <div className="flex flex-col items-end gap-2">
      <div className="flex flex-wrap gap-2">
        <input
          ref={files}
          type="file"
          multiple
          accept={ACCEPT}
          className="sr-only"
          tabIndex={-1}
          aria-label={t("library.chooseFiles")}
          onChange={(event) => {
            queue(event.target);
          }}
        />
        {folder && (
          <input
            ref={(element) => {
              folders.current = element;
              element?.setAttribute("webkitdirectory", "");
            }}
            type="file"
            multiple
            className="sr-only"
            tabIndex={-1}
            aria-label={t("uploads.chooseFolder")}
            onChange={(event) => {
              queue(event.target);
            }}
          />
        )}
        {folder && (
          <Button variant="secondary" onClick={() => folders.current?.click()}>
            <FolderUp aria-hidden className="size-4" />
            {t("uploads.folder")}
          </Button>
        )}
        <Button busy={uploads.busy} disabled={false} onClick={() => files.current?.click()}>
          <Upload aria-hidden className="size-4" />
          {t("library.upload")}
        </Button>
      </div>
      {skipped > 0 && <Alert tone="info">{t("uploads.skipped", { count: skipped })}</Alert>}
    </div>
  );
}
