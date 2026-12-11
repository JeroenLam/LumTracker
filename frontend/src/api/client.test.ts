import { ApiError, errorMessage, unwrap } from "./client";

const res = (status: number) => new Response(null, { status });

describe("errorMessage", () => {
  it("reads the backend envelope, FastAPI detail and validation arrays", () => {
    expect(errorMessage({ error: { message: "nope" } })).toBe("nope");
    expect(errorMessage({ detail: "plain" })).toBe("plain");
    expect(errorMessage({ detail: [{ msg: "field required" }] })).toBe("field required");
  });
  it("falls back for anything else", () => {
    expect(errorMessage(undefined)).toBe("Something went wrong");
    expect(errorMessage({ weird: true }, "custom")).toBe("custom");
    expect(errorMessage(new Error("boom"))).toBe("boom");
    expect(errorMessage({ detail: [] })).toBe("Something went wrong");
  });
});

describe("unwrap", () => {
  it("returns data", () => {
    expect(unwrap({ data: { a: 1 }, response: res(200) })).toEqual({ a: 1 });
  });
  it("throws ApiError with the status and message", () => {
    try {
      unwrap({ error: { error: { message: "bad" } }, response: res(409) });
      throw new Error("should have thrown");
    } catch (e) {
      expect(e).toBeInstanceOf(ApiError);
      expect((e as ApiError).status).toBe(409);
      expect((e as ApiError).message).toBe("bad");
    }
  });
  it("treats an empty 204 as success", () => {
    expect(unwrap({ response: res(204) })).toBeUndefined();
  });
});
