import { seasonName, storedSeasonName } from "./units";

describe("season labels", () => {
  it("shows a named season as its number, a space and the name", () => {
    expect(seasonName(1, "First Season Name")).toBe("1 First Season Name");
  });

  it("shows an unnamed season as Season N, and a blank name counts as none", () => {
    expect(seasonName(2)).toBe("Season 2");
    expect(seasonName(2, null)).toBe("Season 2");
    expect(seasonName(2, "   ")).toBe("Season 2");
  });

  it("shows the specials as Specials, whatever name they have", () => {
    expect(seasonName(0)).toBe("Specials");
    expect(seasonName(0, "Sample Extras")).toBe("Specials");
  });

  it("reads a season's stored name from the API map keyed by season number", () => {
    const names = { "1": "First Season Name" };
    expect(storedSeasonName(names, 1)).toBe("First Season Name");
    expect(storedSeasonName(names, 2)).toBeNull();
    expect(storedSeasonName(undefined, 1)).toBeNull();
  });
});
