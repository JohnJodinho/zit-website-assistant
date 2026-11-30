import { describe, expect, it } from "vitest";
import { getSensitiveRanges, limitMessageLength } from "./pii";

describe("personal information detection", () => {
  it.each([
    ["Email: ada@example.com", "ada@example.com"],
    ["Call me on 0803 123 4567", "0803 123 4567"],
    ["Call me on +234 803 123 4567", "+234 803 123 4567"],
    ["Call me on +1 202 555 0123", "+1 202 555 0123"],
    ["NIN 12345678901", "12345678901"],
    ["Born on 12/03/1998", "12/03/1998"],
    ["My name is Ada Lovelace", "My name is Ada Lovelace"],
    ["I live at 12 Adeola Odeku Street, Lagos", "12 Adeola Odeku Street"],
  ])("highlights %s", (text, expected) => {
    const ranges = getSensitiveRanges(text);

    expect(ranges.map(({ start, end }) => text.slice(start, end))).toContain(expected);
  });

  it.each([
    "Tuition is ₦250,000 per term and the course lasts 12 months.",
    "I am interested in the business course.",
    "The next intake begins in 2027.",
    "Contact admissions for course details.",
  ])("does not flag ordinary text: %s", (text) => {
    expect(getSensitiveRanges(text)).toEqual([]);
  });

  it("limits pasted text to the widget message cap", () => {
    expect(limitMessageLength("a".repeat(501))).toHaveLength(500);
    expect(limitMessageLength("short")).toBe("short");
  });
});
