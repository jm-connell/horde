import { describe, expect, it } from "vitest";
import { ApiError } from "../api";
import { deleteErrorMessage } from "./trash";

describe("deleteErrorMessage", () => {
  it("says the trash could not take a video on another disk, with the server's reason", () => {
    const err = new ApiError("The trash is on another disk than the video.", {
      code: "trash_cross_device",
      status: 409,
    });
    expect(deleteErrorMessage(err)).toBe(
      "Could not move the video to the trash. The trash is on another disk than the video."
    );
  });

  it("gives any other refusal in the server's words", () => {
    const err = new ApiError("Video not found", {
      code: "not_found",
      status: 404,
    });
    expect(deleteErrorMessage(err)).toBe("Video not found");
  });

  it("falls back to the caller's wording when there is no message", () => {
    expect(deleteErrorMessage(null)).toBe("Could not delete video");
    expect(deleteErrorMessage(null, "Could not remove the videos")).toBe(
      "Could not remove the videos"
    );
  });
});
