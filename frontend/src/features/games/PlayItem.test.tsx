import { describe, expect, it } from "vitest";
import { sortResults } from "./playResults";

type R = Parameters<typeof sortResults>[0][number];

function result(name: string, rank: number | null, score: number | null): R {
  return { player_id: name.length, player_name: name, rank, score, is_winner: false, team: null } as R;
}

const names = (rs: R[]) => rs.map((r) => r.player_name);

describe("sortResults", () => {
  it("orders by rank, best first", () => {
    const sorted = sortResults([result("Cy", 3, null), result("Ana", 1, null), result("Ben", 2, null)]);
    expect(names(sorted)).toEqual(["Ana", "Ben", "Cy"]);
  });

  it("orders score-only plays by highest score first", () => {
    const sorted = sortResults([result("Cy", null, 40), result("Ana", null, 75), result("Ben", null, 60)]);
    expect(names(sorted)).toEqual(["Ana", "Ben", "Cy"]);
  });

  it("puts results without a rank after ranked ones", () => {
    const sorted = sortResults([result("Cy", null, 90), result("Ana", 2, 10), result("Ben", 1, 5)]);
    expect(names(sorted)).toEqual(["Ben", "Ana", "Cy"]);
  });

  it("breaks ties by name and does not change the input", () => {
    const input = [result("Cy", 1, null), result("Ana", 1, null)];
    const sorted = sortResults(input);
    expect(names(sorted)).toEqual(["Ana", "Cy"]);
    expect(names(input)).toEqual(["Cy", "Ana"]);
  });
});
