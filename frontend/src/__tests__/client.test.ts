import { afterEach, describe, expect, it, vi } from "vitest";
import { api } from "../api/client";

describe("api client error parsing", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("formats FastAPI 422 validation error arrays cleanly without [object Object]", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue(
      new Response(
        JSON.stringify({
          detail: [
            {
              loc: ["body", "email"],
              msg: "value is not a valid email address",
              type: "value_error",
            },
          ],
        }),
        { status: 422, headers: { "Content-Type": "application/json" } }
      )
    );

    await expect(api.login("bad@demo.local", "Password123!")).rejects.toThrow(
      "email: value is not a valid email address"
    );
  });
});
