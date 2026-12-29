import { describe, expect, it } from "vitest";
import { sourceLine } from "./api";

describe("sourceLine (TPL-SCR-2 Step 3)", () => {
  it("writes the book, author, chapter and page it has", () => {
    expect(sourceLine({ book: "A Book", author: "An Author", chapter: "Chapter 5", page: "112" })).toBe("A Book, An Author - Chapter 5, p. 112");
    expect(sourceLine({ book: "A Book", chapter: "Part 2", page: "page pending" })).toBe("A Book - Part 2, page pending");
    expect(sourceLine({ book: "A Book" })).toBe("A Book");
  });
});
