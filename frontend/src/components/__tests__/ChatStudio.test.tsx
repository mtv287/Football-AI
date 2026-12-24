import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import * as api from "@/lib/api";
import { ChatStudio } from "../chat/ChatStudio";

vi.mock("@/lib/api", () => ({
  isAbortError: (err: unknown) =>
    Boolean(err && typeof err === "object" && "name" in err && (err as { name: unknown }).name === "AbortError"),
  listLeagues: vi.fn(),
  listTeams: vi.fn(),
  listMatches: vi.fn(),
  listJobs: vi.fn(),
  sendGroundedChat: vi.fn(),
  sendGeneralChat: vi.fn(),
}));

describe("ChatStudio", () => {
  beforeEach(() => {
    Element.prototype.scrollIntoView = vi.fn();
    vi.mocked(api.listLeagues).mockResolvedValue({ items: [], pagination: { total: 0, limit: 50, offset: 0 } });
    vi.mocked(api.listTeams).mockResolvedValue({ items: [], pagination: { total: 0, limit: 80, offset: 0 } });
    vi.mocked(api.listMatches).mockResolvedValue({ items: [], pagination: { total: 0, limit: 50, offset: 0 } });
    vi.mocked(api.listJobs).mockResolvedValue([]);
  });

  it("sends grounded RAG prompt, renders inline [E1] citations, and highlights cards on click", async () => {
    const user = userEvent.setup();
    vi.mocked(api.sendGroundedChat).mockResolvedValueOnce({
      reply: "Liverpool finished first with 84 points [E1].",
      model: "qwen3:1.7b",
      source: "llm_generated",
      grounded: true,
      abstained: false,
      abstention_reason: null,
      citations: [
        {
          id: "E1",
          entity_type: "standing",
          entity_id: "of:en1",
          title: "Computed Standings: Premier League 2024-25",
          summary: "1.Liverpool 84pts",
          data_tag: "computed",
          source_name: "openfootball",
          source_url: "https://github.com/openfootball/football.json",
          retrieved_at: "2026-12-24T00:00:00Z",
          channel: "sql",
        },
      ],
      grounding_warnings: [],
      usage: {
        prompt_tokens: 210,
        completion_tokens: 18,
        tokens_per_second: 96.4,
        llm_duration_ms: 420,
        request_duration_ms: 455,
      },
    });

    render(<ChatStudio initialScope={{ league_id: "of:en1" }} />);

    const box = screen.getByPlaceholderText(/Ask a grounded tactical question/i);
    await user.type(box, "Who won the league?");
    await user.click(screen.getByRole("button", { name: /Send message/i }));

    expect(await screen.findByText(/Liverpool finished first/i)).toBeInTheDocument();
    expect(screen.getByText("Computed Standings: Premier League 2024-25")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "[E1]" }));
    expect(api.sendGroundedChat).toHaveBeenCalledWith(
      {
        messages: [{ role: "user", content: "Who won the league?" }],
        scope: { league_id: "of:en1" },
        top_k: 6,
      },
      expect.any(AbortSignal),
    );
  });

  it("renders deterministic abstention banner and supports general Qwen3 mode", async () => {
    const user = userEvent.setup();
    vi.mocked(api.sendGroundedChat).mockResolvedValueOnce({
      reply: "Cannot report possession % from current CV analysis.",
      model: "qwen3:1.7b",
      source: "abstained",
      grounded: true,
      abstained: true,
      abstention_reason: "unsupported_cv_metric",
      citations: [],
      grounding_warnings: [],
      usage: {
        prompt_tokens: null,
        completion_tokens: null,
        tokens_per_second: null,
        llm_duration_ms: null,
        request_duration_ms: 1.4,
      },
    });

    vi.mocked(api.sendGeneralChat).mockResolvedValueOnce({
      reply: "Gegenpressing is immediate counter-pressing after losing possession.",
      model: "qwen3:1.7b",
      source: "llm_generated",
      grounded: false,
      abstained: false,
      abstention_reason: null,
      citations: [],
      grounding_warnings: [],
      usage: {
        prompt_tokens: 45,
        completion_tokens: 14,
        tokens_per_second: 101.2,
        llm_duration_ms: 210,
        request_duration_ms: 230,
      },
    });

    render(<ChatStudio />);

    await user.type(
      screen.getByPlaceholderText(/Ask a grounded tactical question/i),
      "What was possession % in the clip?",
    );
    await user.click(screen.getByRole("button", { name: /Send message/i }));

    expect(await screen.findByRole("status")).toHaveTextContent(
      /Deterministic Abstention \(unsupported_cv_metric\)/i,
    );

    // Switch to General Qwen3 mode
    await user.click(screen.getByRole("button", { name: /General Qwen3/i }));
    await user.type(screen.getByPlaceholderText(/Ask local Qwen3/i), "Explain gegenpressing");
    await user.click(screen.getByRole("button", { name: /Send message/i }));

    await waitFor(() => expect(api.sendGeneralChat).toHaveBeenCalled());
    expect(
      await screen.findByText(/immediate counter-pressing/i),
    ).toBeInTheDocument();

    // Clear conversation
    await user.click(screen.getByRole("button", { name: /^Clear$/i }));
    expect(screen.queryByText(/immediate counter-pressing/i)).not.toBeInTheDocument();

    // Verify failed send restores draft cleanly
    vi.mocked(api.sendGeneralChat).mockRejectedValueOnce(new Error("Ollama unavailable"));
    const inputBox = screen.getByPlaceholderText(/Ask local Qwen3/i);
    await user.type(inputBox, "Retry me");
    await user.click(screen.getByRole("button", { name: /Send message/i }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Ollama unavailable");
    expect(inputBox).toHaveValue("Retry me");
  });
});
