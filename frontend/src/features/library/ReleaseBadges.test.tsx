import { render, screen } from "@testing-library/react";
import type { Entry } from "./api";
import { ReleaseBadges } from "./ReleaseBadges";

const NOW = new Date(2026, 5, 3, 12, 0);

function entry(
  over: Partial<Entry> = {},
  media: Record<string, unknown> = {},
): Entry {
  return {
    id: 1,
    status: "current",
    progress: 3,
    behind: 0,
    media: {
      id: 10,
      title: "T",
      media_type: "series",
      airing: true,
      next_release: {
        released_at: new Date(2026, 5, 5, 16, 0).toISOString(),
        unit_number: 5,
        season_number: 2,
      },
      ...media,
    },
    ...over,
  } as Entry;
}

describe("ReleaseBadges", () => {
  it("shows an amber behind badge and the next release with its exact date", () => {
    render(<ReleaseBadges entry={entry({ behind: 3 })} now={NOW} />);
    expect(screen.getByTestId("behind-badge")).toHaveTextContent("3 behind");
    expect(screen.queryByTestId("caught-up-badge")).toBeNull();
    const next = screen.getByTestId("next-release-badge");
    expect(next).toHaveTextContent("Next: S02E05 in 2d 4h");
    expect(next.title).toMatch(/^Next release: S02E05, /);
    expect(next.querySelector(".sr-only")?.textContent).toMatch(/2026/);
  });

  it("shows caught up for an airing show at zero, without a behind badge", () => {
    render(<ReleaseBadges entry={entry()} now={NOW} />);
    expect(screen.getByTestId("caught-up-badge")).toHaveTextContent(
      "caught up",
    );
    expect(screen.queryByTestId("behind-badge")).toBeNull();
  });

  it("does not claim caught up for a finished show", () => {
    render(
      <ReleaseBadges
        entry={entry({}, { airing: false, next_release: null })}
        now={NOW}
      />,
    );
    expect(screen.queryByTestId("caught-up-badge")).toBeNull();
    expect(screen.queryByTestId("next-release-badge")).toBeNull();
  });

  it("hides the next release for completed and dropped entries", () => {
    for (const status of ["completed", "dropped"] as const) {
      const { unmount } = render(
        <ReleaseBadges entry={entry({ status, behind: 2 })} now={NOW} />,
      );
      expect(screen.queryByTestId("next-release-badge")).toBeNull();
      unmount();
    }
  });

  it("renders nothing when there is nothing to say", () => {
    const { container } = render(
      <ReleaseBadges
        entry={entry({ behind: null }, { airing: false, next_release: null })}
        now={NOW}
      />,
    );
    expect(container).toBeEmptyDOMElement();
  });
});
