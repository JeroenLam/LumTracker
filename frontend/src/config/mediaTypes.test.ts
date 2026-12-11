import { MEDIA_TYPES, mediaType } from "./mediaTypes";

describe("mediaType", () => {
  it("knows anime and manga", () => {
    expect(MEDIA_TYPES.map((t) => t.id)).toEqual(["anime", "manga"]);
    expect(mediaType("manga").unit.plural).toBe("chapters");
  });
  it("degrades gracefully for a type the UI has no config for yet", () => {
    expect(mediaType("series")).toMatchObject({ id: "series", label: "Series" });
  });
});
