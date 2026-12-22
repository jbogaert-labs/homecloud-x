import { describe, expect, it } from "vitest";
import { bookmarklet, errorKey, type Folder, fromHash, listQuery, parseTags, tree, withBelow } from "./util";

const folder = (id: string, parent_id: string | null): Folder => ({
  id,
  parent_id,
  name: id,
  color: "",
  count: 0,
  own: true,
  owner: null,
  can_edit: true,
  shared: false,
  public: false,
});

describe("bookmarks", () => {
  it("puts the folders in one list with their depth", () => {
    const folders = [folder("b", "a"), folder("a", null), folder("c", "b"), folder("d", null)];
    expect(tree(folders).map((x) => [x.folder.id, x.depth])).toEqual([
      ["a", 0],
      ["b", 1],
      ["c", 2],
      ["d", 0],
    ]);
    expect([...withBelow(folders, "a")]).toEqual(["a", "b", "c"]);
  });

  it("asks the server only for what is chosen", () => {
    expect(listQuery({ kind: "all" }, " ", "new", 0)).toBe("");
    expect(listQuery({ kind: "unsorted" }, "x y", "title", 60)).toBe("q=x+y&folder=none&sort=title&offset=60");
    expect(listQuery({ kind: "broken" }, "", "new", 0)).toBe("show=broken");
    expect(listQuery({ kind: "tag", id: "c&d" }, "", "new", 0)).toBe("tag=c%26d");
  });

  it("reads tags and error codes", () => {
    expect(parseTags("Linux, , linux,home lab")).toEqual(["Linux", "home lab"]);
    expect(errorKey("status_404")).toBe("bladwijzers.err.status");
    expect(errorKey("private")).toBe("bladwijzers.err.private");
    expect(errorKey("whatever")).toBe("bladwijzers.err.unknown");
  });

  it("passes the page from the browser button in the fragment", () => {
    const code = decodeURIComponent(bookmarklet("https://media.example.com").slice("javascript:".length));
    expect(() => new Function(code)).not.toThrow();
    let opened = "";
    new Function("window", "location", "document", code)(
      { open: (url: string) => (opened = url) },
      { href: "https://example.com/a?b=1#c" },
      { title: 'A "title" & more' },
    );
    const url = new URL(opened);
    expect(url.origin + url.pathname + url.search).toBe("https://media.example.com/bladwijzers");
    expect(fromHash(url.hash)).toEqual({ url: "https://example.com/a?b=1#c", title: 'A "title" & more' });
  });

  it("ignores a fragment that is not a web page", () => {
    expect(fromHash("")).toBeNull();
    expect(fromHash("#add=%")).toBeNull();
    expect(fromHash(`#add=${encodeURIComponent('["javascript:alert(1)","x"]')}`)).toBeNull();
  });
});
