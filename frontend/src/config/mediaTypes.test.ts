import { MEDIA_TYPES, mediaType } from "./mediaTypes";

describe("mediaType", () => {
  it("knows anime, manga, movies and series", () => {
    expect(MEDIA_TYPES.map((t) => t.id)).toEqual(["anime", "manga", "book", "movie", "series"]);
    expect(mediaType("manga").unit.plural).toBe("chapters");
    expect(mediaType("book")).toMatchObject({ label: "Books", verb: "Read" });
    expect(mediaType("book").unit.plural).toBe("pages");
    expect(mediaType("series").unit.plural).toBe("episodes");
    expect(mediaType("movie")).toMatchObject({ single: true, verb: "Watched" });
  });
  it("degrades gracefully for a type the UI has no config for yet", () => {
    expect(mediaType("podcast")).toMatchObject({ id: "podcast", label: "Podcast" });
  });
});
