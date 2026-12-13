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

  it("shows the latest chapter with source and age next to the behind badge", () => {
    const manga = {
      media_type: "manga",
      airing: true,
      next_release: null,
      latest_chapter: 1123,
      latest_chapter_source: "mangaupdates",
      latest_chapter_at: new Date(2026, 5, 1, 12, 0).toISOString(),
    };
    render(<ReleaseBadges entry={entry({ behind: 4 }, manga)} now={NOW} />);
    expect(screen.getByTestId("behind-badge")).toHaveTextContent("4 behind");
    const badge = screen.getByTestId("latest-chapter-badge");
    expect(badge).toHaveTextContent("ch. 1123 (MangaUpdates, 2 days ago)");
    expect(badge.title).toBe(
      "Latest released chapter: ch. 1123 (MangaUpdates, 2 days ago)",
    );
    expect(
      screen
        .getByTestId("behind-badge")
        .compareDocumentPosition(badge) & Node.DOCUMENT_POSITION_FOLLOWING,
    ).toBeTruthy();
  });

  it("shows the latest chapter alone and hides it for dropped entries and other types", () => {
    const manga = {
      media_type: "manga",
      airing: false,
      next_release: null,
      latest_chapter: 12.5,
      latest_chapter_source: "mangadex",
      latest_chapter_at: null,
    };
    const { unmount } = render(
      <ReleaseBadges entry={entry({ behind: 0 }, manga)} now={NOW} />,
    );
    expect(screen.getByTestId("latest-chapter-badge")).toHaveTextContent(
      "ch. 12.5 (MangaDex)",
    );
    unmount();
    const hidden = render(
      <ReleaseBadges
        entry={entry({ behind: 0, status: "dropped" }, manga)}
        now={NOW}
      />,
    );
    expect(hidden.container).toBeEmptyDOMElement();
    hidden.unmount();
    const anime = render(
      <ReleaseBadges
        entry={entry({ behind: 0 }, { ...manga, media_type: "anime" })}
        now={NOW}
      />,
    );
    expect(anime.container).toBeEmptyDOMElement();
  });
});
