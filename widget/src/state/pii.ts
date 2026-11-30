export type SensitiveRange = {
  start: number;
  end: number;
};

export const MESSAGE_MAX_CHARACTERS = 500;

const patterns = [
  /\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b/gi,
  /(?<!\d)(?:(?:\+234|00234|234)[\s().-]*[789][01]\d[\s().-]*\d{3}[\s().-]*\d{4}|0[789][01]\d[\s().-]*\d{3}[\s().-]*\d{4}|\+\d{1,3}[\s().-]*\d{2,4}(?:[\s().-]*\d{2,4}){2,3})(?!\d)/g,
  /\b\d{11}\b/g,
  /\b(?:\d{4}[/-]\d{1,2}[/-]\d{1,2}|\d{1,2}[/-]\d{1,2}[/-]\d{4})\b/g,
  /\bmy\s+name\s+is\s+[A-Za-z][A-Za-z'-]*(?:\s+[A-Za-z][A-Za-z'-]*)?/gi,
  /\b\d{1,5}\s+[A-Za-z][A-Za-z.'-]*(?:\s+[A-Za-z][A-Za-z.'-]*){0,3}\s+(?:street|road|avenue|close|crescent|drive|lane)\b/gi,
];

export function getSensitiveRanges(text: string): SensitiveRange[] {
  const ranges = patterns.flatMap((pattern) =>
    Array.from(text.matchAll(pattern), (match) => ({
      start: match.index ?? 0,
      end: (match.index ?? 0) + match[0].length,
    })),
  );
  ranges.sort((left, right) => left.start - right.start || left.end - right.end);

  const merged: SensitiveRange[] = [];
  for (const range of ranges) {
    const previous = merged.at(-1);
    if (previous && range.start <= previous.end) {
      previous.end = Math.max(previous.end, range.end);
    } else {
      merged.push({ ...range });
    }
  }
  return merged;
}

export function limitMessageLength(text: string): string {
  return text.slice(0, MESSAGE_MAX_CHARACTERS);
}
