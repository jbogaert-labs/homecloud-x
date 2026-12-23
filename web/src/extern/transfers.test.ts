import { describe, expect, it } from "vitest";
import { ApiError } from "../api";
import { type Difference, itemsFor, outdated, possible } from "./compare";
import { bit, toggled } from "./mode";
import { PIECE, sendFile } from "./transfers";

const noWait = async (): Promise<void> => {};

describe("sending a file in pieces", () => {
  it("goes on after a failure, from where the server is", async () => {
    const file = new Blob([new Uint8Array(PIECE * 2 + 5)]);
    const calls: number[] = [];
    let have = 0;
    await sendFile(
      { id: "x", file, offset: 0 },
      async (_id, offset, piece) => {
        calls.push(offset);
        if (calls.length === 1) throw new ApiError(0, "", "network");
        if (offset !== have) throw new ApiError(409, "", "extern_offset", { done: have });
        have += piece.size;
        // The second piece arrives, but its answer gets lost
        if (calls.length === 3) throw new ApiError(502, "");
        return { done: have, complete: have === file.size };
      },
      noWait,
    );
    expect(have).toBe(file.size);
    expect(calls).toEqual([0, 0, PIECE, PIECE, PIECE * 2]);
  });

  it("stops when it was removed, and when waiting does not help", async () => {
    const job = () => ({ id: "x", file: new Blob(["abc"]), offset: 0 });
    let n = 0;
    await sendFile(
      job(),
      async () => {
        n++;
        throw new ApiError(404, "", "not_found");
      },
      noWait,
    );
    expect(n).toBe(1);
    await expect(
      sendFile(
        job(),
        async () => {
          n++;
          throw new ApiError(507, "", "extern_files_no_room");
        },
        noWait,
      ),
    ).rejects.toThrow();
    expect(n).toBe(2);
  });
});

describe("comparing", () => {
  const base: Difference = {
    path: "sub/a.txt",
    is_dir: false,
    state: "different",
    newer: "server",
    server: { size: 1, mtime: null },
    files: { size: 2, mtime: "" },
    remote_dir: "/x/sub",
    folder_id: "f",
    node_id: "n",
  };
  it("knows which side is behind and what to queue", () => {
    expect(outdated(base, "down")).toBe(true);
    expect(outdated(base, "up")).toBe(false);
    expect(outdated({ ...base, newer: null }, "down")).toBe(false);
    const only = { ...base, state: "server" as const, files: null, node_id: null };
    expect(possible(only, "up")).toBe(false);
    expect(possible({ ...base, state: "kind" }, "down")).toBe(false);
    expect(itemsFor([base], "down")).toEqual([{ path: "/x/sub/a.txt", folder_id: "f" }]);
    expect(itemsFor([{ ...base, remote_dir: "/" }], "down")[0].path).toBe("/a.txt");
    expect(itemsFor([base], "up")).toEqual([{ path: "/x/sub", node_id: "n" }]);
  });
});

it("permissions as digits", () => {
  expect(bit("640", 0, 1)).toBe(true);
  expect(bit("640", 1, 1)).toBe(false);
  expect(toggled("640", 1, 1)).toBe("660");
  expect(toggled("755", 2, 2)).toBe("754");
});
