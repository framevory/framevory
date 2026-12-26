import { createMemoryHistory } from "@tanstack/react-router";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";

import { App } from "../../app/App";
import { mockApi, ORGANIZATION, POLICIES, problem, USER } from "../../test/mockApi";
import { expectAccessible } from "../../test/axe";

const UPLOADS = `/api/v1/orgs/${ORGANIZATION.id}/uploads`;
const ASSET = "0190a000-0000-7000-8000-0000000000bb";
const UPLOAD = {
  id: "0190a000-0000-7000-8000-0000000000aa",
  name: "beach.jpg",
  size: 5,
  status: "open",
  part_size: 8388608,
  part_count: 1,
  received_parts: [],
  asset_id: null,
  error_code: null,
  expires_at: "2026-12-09T10:00:00Z",
};

/** Return an upload as the history lists it. */
function recordOut(id: string, name: string, change: Record<string, unknown> = {}) {
  return {
    id,
    name,
    size: 2048,
    status: "completed",
    error_code: null as string | null,
    asset_id: null as string | null,
    created_at: "2026-12-08T10:00:00Z",
    ...change,
  };
}

/** Return a part handler that waits until the request is aborted or released. */
function heldPart() {
  let release: () => void = () => undefined;
  const handler = (request: Request) =>
    new Promise<Response>((resolve, reject) => {
      release = () => {
        resolve(new Response(null, { status: 204 }));
      };
      request.signal.addEventListener("abort", () => {
        reject(new DOMException("Aborted", "AbortError"));
      });
    });
  return {
    handler,
    release: () => {
      release();
    },
  };
}

/** Render the uploads page; the history lists the upload with its state on the server. */
function renderUploads(part: (request: Request) => Response | Promise<Response>) {
  let records: ReturnType<typeof recordOut>[] = [];
  const calls = mockApi({
    "GET /api/v1/me": () => Response.json(USER),
    "GET /api/v1/orgs": () => Response.json([{ ...ORGANIZATION, role: "editor" }]),
    [`GET /api/v1/orgs/${ORGANIZATION.id}/policies`]: () => Response.json(POLICIES),
    [`GET ${UPLOADS}`]: () => Response.json({ items: records, next_cursor: null }),
    [`POST ${UPLOADS}`]: () => {
      records = [recordOut(UPLOAD.id, UPLOAD.name, { status: "open" })];
      return Response.json(UPLOAD, { status: 201 });
    },
    [`PUT ${UPLOADS}/${UPLOAD.id}/parts/1`]: part,
    [`POST ${UPLOADS}/${UPLOAD.id}/complete`]: () =>
      Response.json({ ...UPLOAD, status: "verifying" }, { status: 202 }),
    [`GET ${UPLOADS}/${UPLOAD.id}`]: () => {
      records = [recordOut(UPLOAD.id, UPLOAD.name, { asset_id: ASSET })];
      return Response.json({ ...UPLOAD, status: "completed" });
    },
  });
  render(<App history={createMemoryHistory({ initialEntries: ["/app/studio/uploads"] })} />);
  return () => calls.filter((request) => new URL(request.url).pathname === UPLOADS).length;
}

/** Choose files with the file or folder picker. */
async function choose(label: string, files: File[]) {
  fireEvent.change(await screen.findByLabelText(label), { target: { files } });
}

afterEach(() => {
  localStorage.clear();
});

describe("uploads", () => {
  it("resumes a cancelled upload on retry and moves it to the history", async () => {
    const part = heldPart();
    renderUploads(part.handler);
    expect(await screen.findByText("No uploads yet")).toBeInTheDocument();
    await choose("Choose files to upload", [
      new File(["hello"], "beach.jpg", { type: "image/jpeg" }),
    ]);
    fireEvent.click(await screen.findByRole("button", { name: "Cancel upload of beach.jpg" }));
    expect(await screen.findByText("Cancelled")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Retry upload of beach.jpg" }));
    await screen.findByText("Sending 0%");
    part.release();
    expect(await screen.findByRole("link", { name: "beach.jpg" })).toHaveAttribute(
      "href",
      `/app/studio/assets/${ASSET}`,
    );
    expect(screen.getByText("Uploaded")).toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "Current uploads" })).not.toBeInTheDocument();
    await expectAccessible();
  });

  it("lists a stopped upload once, and in the history after it is cleared", async () => {
    const requests = renderUploads(heldPart().handler);
    await screen.findByText("No uploads yet");
    await choose("Choose files to upload", [
      new File(["hello"], "beach.jpg", { type: "image/jpeg" }),
    ]);
    await screen.findByText("Sending 0%");
    const before = requests();
    fireEvent.click(screen.getByRole("button", { name: "Cancel upload of beach.jpg" }));
    await waitFor(() => {
      expect(requests()).toBeGreaterThan(before);
    });
    expect(screen.getByText("Cancelled")).toBeInTheDocument();
    expect(screen.queryByText("Not finished")).not.toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Clear stopped uploads" }));
    expect(await screen.findByText("Not finished")).toBeInTheDocument();
    expect(screen.queryByText("Cancelled")).not.toBeInTheDocument();
  });

  it("shows earlier uploads with their state and loads older ones", async () => {
    const cursor = "0190a000-0000-7000-8000-000000000103";
    mockApi({
      "GET /api/v1/me": () => Response.json(USER),
      "GET /api/v1/orgs": () => Response.json([{ ...ORGANIZATION, role: "editor" }]),
      [`GET ${UPLOADS}`]: (request) =>
        Response.json(
          new URL(request.url).searchParams.get("cursor") === cursor
            ? {
                items: [recordOut("0190a000-0000-7000-8000-000000000104", "older.jpg")],
                next_cursor: null,
              }
            : {
                items: [
                  recordOut("0190a000-0000-7000-8000-000000000101", "ready.jpg", {
                    asset_id: ASSET,
                  }),
                  recordOut("0190a000-0000-7000-8000-000000000102", "notes.jpg", {
                    status: "failed",
                    error_code: "unsupported_media_type",
                  }),
                  recordOut(cursor, "late.jpg", { status: "aborted", error_code: "expired" }),
                ],
                next_cursor: cursor,
              },
        ),
    });
    render(<App history={createMemoryHistory({ initialEntries: ["/app/studio/uploads"] })} />);
    expect(await screen.findByRole("table", { name: "History" })).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "ready.jpg" })).toBeInTheDocument();
    expect(screen.getByText("This file type is not supported.")).toBeInTheDocument();
    expect(screen.getByText("Expired before it finished")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Load more" }));
    expect(await screen.findByText("older.jpg")).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "older.jpg" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Load more" })).not.toBeInTheDocument();
  });

  it("shows why an upload failed and keeps folder paths", async () => {
    renderUploads(() => problem(422, "checksum_mismatch"));
    const photo = new File(["hello"], "beach.jpg", { type: "image/jpeg" });
    Object.defineProperty(photo, "webkitRelativePath", { value: "Trip/day1/beach.jpg" });
    const notes = new File(["text"], "notes.txt", { type: "text/plain" });
    await choose("Choose a folder to upload", [photo, notes]);
    expect(await screen.findByText("Trip/day1/beach.jpg")).toBeInTheDocument();
    expect(
      screen.getByText("Framevory skipped 1 file that is not a photo or a video."),
    ).toBeInTheDocument();
    expect(
      await screen.findByText("The file changed during the upload. Try again."),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: "Retry upload of Trip/day1/beach.jpg" }),
    ).toBeInTheDocument();
  });

  it("refuses the page to viewers", async () => {
    mockApi({
      "GET /api/v1/me": () => Response.json(USER),
      "GET /api/v1/orgs": () => Response.json([{ ...ORGANIZATION, role: "viewer" }]),
    });
    render(<App history={createMemoryHistory({ initialEntries: ["/app/studio/uploads"] })} />);
    expect(
      await screen.findByText("You do not have permission for this action."),
    ).toBeInTheDocument();
  });
});
