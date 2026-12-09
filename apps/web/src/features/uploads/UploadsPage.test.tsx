import { createMemoryHistory } from "@tanstack/react-router";
import { fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";

import { App } from "../../app/App";
import { mockApi, ORGANIZATION, POLICIES, problem, USER } from "../../test/mockApi";
import { expectAccessible } from "../../test/axe";

const UPLOADS = `/api/v1/orgs/${ORGANIZATION.id}/uploads`;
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

/** Render the uploads page with upload handlers. */
function renderUploads(part: (request: Request) => Response | Promise<Response>) {
  return mockApi({
    "GET /api/v1/me": () => Response.json(USER),
    "GET /api/v1/orgs": () => Response.json([{ ...ORGANIZATION, role: "editor" }]),
    [`GET /api/v1/orgs/${ORGANIZATION.id}/policies`]: () => Response.json(POLICIES),
    [`POST ${UPLOADS}`]: () => Response.json(UPLOAD, { status: 201 }),
    [`PUT ${UPLOADS}/${UPLOAD.id}/parts/1`]: part,
    [`POST ${UPLOADS}/${UPLOAD.id}/complete`]: () =>
      Response.json({ ...UPLOAD, status: "verifying" }, { status: 202 }),
    [`GET ${UPLOADS}/${UPLOAD.id}`]: () => Response.json({ ...UPLOAD, status: "completed" }),
  });
}

/** Choose files with the file or folder picker. */
async function choose(label: string, files: File[]) {
  fireEvent.change(await screen.findByLabelText(label), { target: { files } });
}

afterEach(() => {
  localStorage.clear();
});

describe("uploads", () => {
  it("cancels a running upload and resumes it on retry", async () => {
    const part = heldPart();
    renderUploads(part.handler);
    render(<App history={createMemoryHistory({ initialEntries: ["/app/studio/uploads"] })} />);
    await choose("Choose files to upload", [
      new File(["hello"], "beach.jpg", { type: "image/jpeg" }),
    ]);
    const cancel = await screen.findByRole("button", { name: "Cancel upload of beach.jpg" });
    fireEvent.click(cancel);
    expect(await screen.findByText("Cancelled")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Retry upload of beach.jpg" }));
    await screen.findByRole("button", { name: "Cancel upload of beach.jpg" });
    part.release();
    expect(await screen.findByText("Uploaded")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Clear finished" }));
    expect(await screen.findByText("No uploads in this session")).toBeInTheDocument();
    await expectAccessible();
  });

  it("shows why an upload failed and keeps folder paths", async () => {
    renderUploads(() => problem(422, "checksum_mismatch"));
    render(<App history={createMemoryHistory({ initialEntries: ["/app/studio/uploads"] })} />);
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
