import { readPreference, writePreference } from "./preferences";

/**
 * The typefaces a printed setlist can be set in: ones every Mac has, so the choice
 * prints the same on any of them. Titles are set in `weight`; the rest of the sheet in
 * the face's regular weight.
 */
export const SETLIST_FONTS = [
  {
    id: "gothic",
    label: "ヒラギノ角ゴシック",
    family: '"Hiragino Sans", "Hiragino Kaku Gothic ProN", sans-serif',
    weight: 700,
  },
  {
    id: "heavy",
    label: "ヒラギノ角ゴシック（極太）",
    family: '"Hiragino Sans", "Hiragino Kaku Gothic ProN", sans-serif',
    weight: 900,
  },
  {
    id: "rounded",
    label: "ヒラギノ丸ゴ",
    family: '"Hiragino Maru Gothic ProN", "Hiragino Sans", sans-serif',
    weight: 400,
  },
  {
    id: "mincho",
    label: "ヒラギノ明朝",
    family: '"Hiragino Mincho ProN", serif',
    weight: 600,
  },
  {
    id: "avenir",
    label: "Avenir Next（欧文）＋ 角ゴシック",
    family: '"Avenir Next", "Hiragino Sans", sans-serif',
    weight: 700,
  },
] as const;

export type SetlistFont = (typeof SETLIST_FONTS)[number]["id"];

/** How the setlist is printed: light text on black, and its typeface. */
export interface SetlistStyle {
  inverted: boolean;
  font: SetlistFont;
}

export const DEFAULT_SETLIST_STYLE: SetlistStyle = {
  inverted: false,
  font: "gothic",
};

export function setlistFont(id: SetlistFont) {
  return SETLIST_FONTS.find((f) => f.id === id)!;
}

/** The style chosen last on this device; the default for anything unreadable. */
export function readSetlistStyle(): SetlistStyle {
  try {
    const value: unknown = JSON.parse(readPreference("setlistStyle") ?? "{}");
    if (typeof value !== "object" || value === null)
      return DEFAULT_SETLIST_STYLE;
    const { inverted, font } = value as Record<string, unknown>;
    return {
      inverted: inverted === true,
      font: SETLIST_FONTS.some((f) => f.id === font)
        ? (font as SetlistFont)
        : DEFAULT_SETLIST_STYLE.font,
    };
  } catch {
    return DEFAULT_SETLIST_STYLE;
  }
}

export function writeSetlistStyle(style: SetlistStyle) {
  writePreference("setlistStyle", JSON.stringify(style));
}
