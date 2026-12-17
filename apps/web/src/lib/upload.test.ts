import { afterEach, describe, expect, it } from "vitest";

import { mockApi, problem } from "../test/mockApi";
import { uploadFile, type UploadProgress } from "./upload";

const ORG = "0190a000-0000-7000-8000-000000000002";
const UPLOAD = "0190a000-0000-7000-8000-0000000000aa";
const HELLO_SHA256 = "2cf24dba5fb0a30e26e83b2ac5b9e29e1b161e5c1fa7425e73043362938b9824";
const BASE = `/api/v1/orgs/${ORG}/uploads`;

/** Return an upload as the API describes it. */
function uploadOut(status: string, receivedParts: number[]) {
  return {
    id: UPLOAD,
    name: "hello.jpg",
    size: 5,
    media_type: "image/jpeg",
    sha256: HELLO_SHA256,
    status,
    part_size: 4,
    part_count: 2,
    received_parts: receivedParts,
    asset_id: status === "completed" ? "0190a000-0000-7000-8000-0000000000bb" : null,
    error_code: null,
    expires_at: "2026-12-09T10:00:00Z",
    created_at: "2026-12-08T10:00:00Z",
  };
}

/** Return the uploaded test file. */
function helloFile() {
  return new File(["hello"], "hello.jpg", { type: "image/jpeg", lastModified: 1 });
}

afterEach(() => {
  localStorage.clear();
  document.cookie = "fv_csrf=; expires=Thu, 01 Jan 1970 00:00:00 GMT";
});

describe("uploadFile", () => {
  it("sends every part with its checksum and clears the resume key", async () => {
    document.cookie = "fv_csrf=csrf-cookie";
    const calls = mockApi({
      [`POST ${BASE}`]: () => Response.json(uploadOut("open", []), { status: 201 }),
      [`PUT ${BASE}/${UPLOAD}/parts/1`]: () => new Response(null, { status: 204 }),
      [`PUT ${BASE}/${UPLOAD}/parts/2`]: () => new Response(null, { status: 204 }),
      [`POST ${BASE}/${UPLOAD}/complete`]: () =>
        Response.json(uploadOut("verifying", [1, 2]), { status: 202 }),
      [`GET ${BASE}/${UPLOAD}`]: () => Response.json(uploadOut("completed", [1, 2])),
    });
    const phases: UploadProgress["phase"][] = [];

    const state = await uploadFile(ORG, helloFile(), (progress) => phases.push(progress.phase));

    expect(state.status).toBe("completed");
    expect(await calls[0]?.json()).toMatchObject({ sha256: HELLO_SHA256, size: 5 });
    const parts = calls.filter((request) => request.method === "PUT");
    expect(parts.map((request) => request.headers.get("Content-Digest"))).toEqual([
      "sha-256=:Dr3DMXt1g59kM4fXg1Na3DYMoB8zx198HnNzrc1nXAs=:",
      "sha-256=:ZcdMFaaGGHu2u/mVj0lPxrgAaANKZZqa1EmRsIxY8tI=:",
    ]);
    expect(parts[0]?.headers.get("X-CSRF-Token")).toBe("csrf-cookie");
    expect(await parts[1]?.text()).toBe("o");
    expect(phases).toContain("hashing");
    expect(phases.at(-1)).toBe("verifying");
    expect(localStorage.length).toBe(0);
  });

  it("resumes an interrupted upload and sends only the missing parts", async () => {
    const key = `fv_upload:${ORG}:hello.jpg:5:1`;
    localStorage.setItem(key, JSON.stringify({ key: "saved-key", sha256: HELLO_SHA256 }));
    const calls = mockApi({
      [`POST ${BASE}`]: () => Response.json(uploadOut("open", [1])),
      [`PUT ${BASE}/${UPLOAD}/parts/2`]: () => new Response(null, { status: 204 }),
      [`POST ${BASE}/${UPLOAD}/complete`]: () =>
        Response.json(uploadOut("verifying", [1, 2]), { status: 202 }),
      [`GET ${BASE}/${UPLOAD}`]: () => Response.json(uploadOut("completed", [1, 2])),
    });
    const phases: UploadProgress["phase"][] = [];

    await uploadFile(ORG, helloFile(), (progress) => phases.push(progress.phase));

    expect(await calls[0]?.json()).toMatchObject({ idempotency_key: "saved-key" });
    expect(calls.filter((request) => request.method === "PUT").map((r) => r.url)).toEqual([
      `${location.origin}${BASE}/${UPLOAD}/parts/2`,
    ]);
    expect(phases).not.toContain("hashing");
  });

  it("forgets an expired upload so that the next attempt starts again", async () => {
    const key = `fv_upload:${ORG}:hello.jpg:5:1`;
    localStorage.setItem(key, JSON.stringify({ key: "old-key", sha256: HELLO_SHA256 }));
    mockApi({
      [`POST ${BASE}`]: () => Response.json(uploadOut("open", [])),
      [`PUT ${BASE}/${UPLOAD}/parts/1`]: () => problem(409, "upload_expired"),
    });

    await expect(uploadFile(ORG, helloFile(), () => undefined)).rejects.toMatchObject({
      code: "upload_expired",
    });
    expect(localStorage.getItem(key)).toBeNull();
  });
});
