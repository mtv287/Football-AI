import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { CitationList } from "../intelligence/CitationList";

describe("CitationList", () => {
  it("renders static query-param internal links, excludes h2h/blank IDs, and allowlists only HTTPS external links", () => {
    render(
      <CitationList
        highlightedId="E1"
        citations={[
          {
            id: "E1",
            entity_type: "match",
            entity_id: "openfootball:match:1",
            title: "Arsenal vs Liverpool",
            summary: "2-1",
            data_tag: "measured",
            source_name: "openfootball",
            source_url: "https://github.com/openfootball/football.json",
            retrieved_at: "2026-12-24T00:00:00Z",
            channel: "sql",
          },
          {
            id: "E2",
            entity_type: "team",
            entity_id: "openfootball:team:arsenal",
            title: "Arsenal",
            summary: "Team profile",
            data_tag: "computed",
            source_name: "openfootball",
            source_url: null,
            retrieved_at: "2026-12-24T00:00:00Z",
            channel: "sql",
          },
          {
            id: "E3",
            entity_type: "player",
            entity_id: "statsbomb:player:7",
            title: "Bukayo Saka",
            summary: "Stats",
            data_tag: "measured",
            source_name: "statsbomb",
            source_url: null,
            retrieved_at: "2026-12-24T00:00:00Z",
            channel: "sql",
          },
          {
            id: "E4",
            entity_type: "cv_job",
            entity_id: "11111111-2222-3333-4444-555555555555",
            title: "Clip Job",
            summary: "CV summary",
            data_tag: "estimated",
            source_name: "cv_pipeline",
            source_url: "javascript:alert(1)",
            retrieved_at: "2026-12-24T00:00:00Z",
            channel: "fts",
          },
          {
            id: "E5",
            entity_type: "match",
            entity_id: "h2h:arsenal:liverpool",
            title: "H2H Summary",
            summary: "Head to head",
            data_tag: "computed",
            source_name: "openfootball",
            source_url: null,
            retrieved_at: "2026-12-24T00:00:00Z",
            channel: "sql",
          },
          {
            id: "E6",
            entity_type: "team",
            entity_id: "   ",
            title: "Blank Team",
            summary: "Ignored link",
            data_tag: "computed",
            source_name: "openfootball",
            source_url: null,
            retrieved_at: "2026-12-24T00:00:00Z",
            channel: "sql",
          },
        ]}
      />,
    );

    const inspectLinks = screen.getAllByRole("link", { name: /Inspect/i });
    expect(inspectLinks).toHaveLength(4);
    expect(inspectLinks[0]).toHaveAttribute(
      "href",
      "/matches/detail?id=openfootball%3Amatch%3A1",
    );
    expect(inspectLinks[1]).toHaveAttribute(
      "href",
      "/teams/detail?id=openfootball%3Ateam%3Aarsenal",
    );
    expect(inspectLinks[2]).toHaveAttribute(
      "href",
      "/players/detail?id=statsbomb%3Aplayer%3A7",
    );
    expect(inspectLinks[3]).toHaveAttribute(
      "href",
      "/videos/job?id=11111111-2222-3333-4444-555555555555",
    );

    const sourceLinks = screen.getAllByRole("link", { name: /Source/i });
    expect(sourceLinks).toHaveLength(1);
    expect(sourceLinks[0]).toHaveAttribute(
      "href",
      "https://github.com/openfootball/football.json",
    );
    expect(sourceLinks[0]).toHaveAttribute("rel", "noopener noreferrer");
  });
});
