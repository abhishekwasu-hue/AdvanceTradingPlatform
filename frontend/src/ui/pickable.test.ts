import { describe, expect, it } from "vitest";
import { pickable } from "./pickable";

describe("pickable (TPL-SCR-2)", () => {
  const list = [{ id: "a", retired: true }, { id: "b" }, { id: "c", retired: false }, { id: "d", retired: true }];
  it("leaves out the retired built-in strategies", () => {
    expect(pickable(list).map((s) => s.id)).toEqual(["b", "c"]);
  });
  it("keeps a retired one that is already shown or chosen", () => {
    expect(pickable(list, ["d"]).map((s) => s.id)).toEqual(["b", "c", "d"]);
  });
});
