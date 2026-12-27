import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { describe, expect, it } from "vitest";
import { PitchRoiEditor } from "@/components/cv/PitchRoiEditor";
import type { RoiPolygon } from "@/lib/types";

function Harness() {
  const [roi, setRoi] = useState<RoiPolygon | null>(null);
  return (
    <div>
      <PitchRoiEditor value={roi} onChange={setRoi} />
      <output data-testid="roi-json">{roi ? JSON.stringify(roi) : "null"}</output>
    </div>
  );
}

describe("PitchRoiEditor", () => {
  it("enables default 4-corner quad, updates coordinates numerically, resets, and clears", async () => {
    const user = userEvent.setup();
    render(<Harness />);

    expect(screen.getByTestId("roi-json")).toHaveTextContent("null");
    await user.click(screen.getByRole("button", { name: /Enable Pitch ROI/i }));
    expect(screen.getByTestId("roi-json")).toHaveTextContent("[[0.08,0.22]");

    const corner1X = screen.getByLabelText("Corner 1 X");
    await user.clear(corner1X);
    await user.type(corner1X, "0.15");
    await user.tab();
    expect(screen.getByTestId("roi-json")).toHaveTextContent("[0.15,0.22]");

    const corner1Y = screen.getByLabelText("Corner 1 Y");
    await user.clear(corner1Y);
    await user.type(corner1Y, "0.3");
    await user.tab();
    expect(screen.getByTestId("roi-json")).toHaveTextContent("[0.15,0.3]");

    await user.click(screen.getByRole("button", { name: /Reset Quad/i }));
    expect(screen.getByTestId("roi-json")).toHaveTextContent("[[0.08,0.22]");

    await user.click(screen.getByRole("button", { name: /Clear/i }));
    expect(screen.getByTestId("roi-json")).toHaveTextContent("null");
  });
});
