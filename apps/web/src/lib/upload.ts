import { sha256 } from "@noble/hashes/sha2.js";
import { bytesToHex } from "@noble/hashes/utils.js";

import { api, ApiProblem, readCookie, unwrap, type Schemas } from "./api/client";

export type UploadState = Schemas["UploadOut"];

export interface UploadProgress {
  phase: "hashing" | "sending" | "verifying";
  fraction: number;
  uploadId?: string;
}

const HASH_CHUNK_BYTES = 8 * 1024 * 1024;
const POLL_MILLISECONDS = 1000;
const STORAGE_PREFIX = "fv_upload:";
const RESTART_CODES = new Set(["upload_expired", "upload_closed", "idempotency_conflict"]);

interface Resume {
  key: string;
  sha256: string;
}

/** Return the bytes of a digest as base64 for a Content-Digest header. */
function toBase64(bytes: Uint8Array): string {
  let text = "";
  for (const byte of bytes) text += String.fromCharCode(byte);
  return btoa(text);
}

/** Return a random idempotency key. */
function newKey(): string {
  const bytes = crypto.getRandomValues(new Uint8Array(16));
  return Array.from(bytes, (byte) => byte.toString(16).padStart(2, "0")).join("");
}

/** Identify a file across page reloads so that an upload can resume. */
function resumeId(orgId: string, file: File): string {
  return `${STORAGE_PREFIX}${orgId}:${file.name}:${String(file.size)}:${String(file.lastModified)}`;
}

/** Return the SHA-256 of a file, read in chunks so that large files fit in memory. */
async function hashFile(
  file: File,
  onProgress: (fraction: number) => void,
  signal?: AbortSignal,
): Promise<string> {
  const hasher = sha256.create();
  for (let offset = 0; offset < file.size; offset += HASH_CHUNK_BYTES) {
    signal?.throwIfAborted();
    const chunk = await file.slice(offset, offset + HASH_CHUNK_BYTES).arrayBuffer();
    hasher.update(new Uint8Array(chunk));
    onProgress(Math.min(1, (offset + chunk.byteLength) / file.size));
  }
  return bytesToHex(hasher.digest());
}

/** Return the base64 SHA-256 of one part. */
function hashPart(data: ArrayBuffer): string {
  return toBase64(sha256(new Uint8Array(data)));
}

/** Send one part with its checksum and the CSRF header. */
async function sendPart(
  orgId: string,
  uploadId: string,
  number: number,
  data: ArrayBuffer,
  signal?: AbortSignal,
): Promise<void> {
  const headers = new Headers({
    "Content-Type": "application/octet-stream",
    "Content-Digest": `sha-256=:${hashPart(data)}:`,
  });
  const csrf = readCookie("fv_csrf");
  if (csrf) headers.set("X-CSRF-Token", csrf);
  const response = await fetch(
    `${globalThis.location.origin}/api/v1/orgs/${orgId}/uploads/${uploadId}/parts/${String(number)}`,
    { method: "PUT", body: data, headers, credentials: "same-origin", signal },
  );
  if (!response.ok) {
    const body = (await response.json().catch(() => ({}))) as { code?: string; detail?: string };
    throw new ApiProblem(response.status, body.code ?? "error", body.detail ?? "Upload failed");
  }
}

/** Wait until the server has verified the file. */
async function waitForVerification(
  orgId: string,
  uploadId: string,
  signal?: AbortSignal,
): Promise<UploadState> {
  for (;;) {
    const state = await unwrap(
      api.GET("/api/v1/orgs/{org_id}/uploads/{upload_id}", {
        params: { path: { org_id: orgId, upload_id: uploadId } },
        signal,
      }),
    );
    if (state.status !== "verifying") return state;
    await new Promise((resolve) => setTimeout(resolve, POLL_MILLISECONDS));
  }
}

/** Upload a file in checked parts, resuming an earlier attempt of the same file. */
export async function uploadFile(
  orgId: string,
  file: File,
  onProgress: (progress: UploadProgress) => void,
  signal?: AbortSignal,
): Promise<UploadState> {
  const storageKey = resumeId(orgId, file);
  try {
    return await sendFile(orgId, file, storageKey, onProgress, signal);
  } catch (error) {
    if (error instanceof ApiProblem && RESTART_CODES.has(error.code)) {
      localStorage.removeItem(storageKey);
    }
    throw error;
  }
}

/** Hash, create or resume the upload, send missing parts and wait for verification. */
async function sendFile(
  orgId: string,
  file: File,
  storageKey: string,
  onProgress: (progress: UploadProgress) => void,
  signal?: AbortSignal,
): Promise<UploadState> {
  const saved = localStorage.getItem(storageKey);
  let resume = saved ? (JSON.parse(saved) as Resume) : undefined;
  if (!resume) {
    const digest = await hashFile(
      file,
      (fraction) => {
        onProgress({ phase: "hashing", fraction });
      },
      signal,
    );
    resume = { key: newKey(), sha256: digest };
    localStorage.setItem(storageKey, JSON.stringify(resume));
  }
  const upload = await unwrap(
    api.POST("/api/v1/orgs/{org_id}/uploads", {
      params: { path: { org_id: orgId } },
      body: {
        name: file.name,
        size: file.size,
        media_type: file.type || "application/octet-stream",
        sha256: resume.sha256,
        idempotency_key: resume.key,
      },
      signal,
    }),
  );
  const uploadId = upload.id;
  if (upload.status === "open") {
    const received = new Set(upload.received_parts);
    onProgress({ phase: "sending", fraction: received.size / upload.part_count, uploadId });
    for (let number = 1; number <= upload.part_count; number += 1) {
      if (!received.has(number)) {
        const start = (number - 1) * upload.part_size;
        const data = await file.slice(start, start + upload.part_size).arrayBuffer();
        await sendPart(orgId, uploadId, number, data, signal);
        received.add(number);
      }
      onProgress({ phase: "sending", fraction: received.size / upload.part_count, uploadId });
    }
    await unwrap(
      api.POST("/api/v1/orgs/{org_id}/uploads/{upload_id}/complete", {
        params: { path: { org_id: orgId, upload_id: uploadId } },
        signal,
      }),
    );
  }
  onProgress({ phase: "verifying", fraction: 1, uploadId });
  const result = await waitForVerification(orgId, uploadId, signal);
  localStorage.removeItem(storageKey);
  return result;
}
