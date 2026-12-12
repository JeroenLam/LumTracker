import {
  formatScore,
  scoreToStars,
  SCORE_OPTIONS,
  starsToScore,
} from "./score";

describe("score conversion", () => {
  it("maps 0-100 to 0.5 steps", () => {
    expect(scoreToStars(80)).toBe(8);
    expect(scoreToStars(75)).toBe(7.5);
    expect(scoreToStars(77)).toBe(7.5);
    expect(scoreToStars(0)).toBe(0);
    expect(scoreToStars(100)).toBe(10);
    expect(scoreToStars(null)).toBeNull();
  });
  it("maps displayed values back to 0-100", () => {
    expect(starsToScore(7.5)).toBe(75);
    expect(starsToScore(8)).toBe(80);
    expect(starsToScore(7.3)).toBe(75);
    expect(starsToScore(null)).toBeNull();
  });
  it("clamps out-of-range values", () => {
    expect(starsToScore(12)).toBe(100);
    expect(starsToScore(-1)).toBe(0);
    expect(scoreToStars(140)).toBe(10);
  });
  it("round-trips every option", () => {
    for (const s of SCORE_OPTIONS)
      expect(scoreToStars(starsToScore(s))).toBe(s);
    expect(SCORE_OPTIONS).toHaveLength(20);
  });
  it("formats", () => {
    expect(formatScore(85)).toBe("8.5");
    expect(formatScore(null)).toBe("-");
  });
});
