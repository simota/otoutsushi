import type { KeyboardEvent } from "react";

/**
 * Whether a key belongs to an input method's composition, e.g. Enter confirming kana to
 * kanji or Escape cancelling it, rather than to the field's own shortcuts.
 * 229 also covers composition boundary events with isComposing=false.
 */
export function composing(event: KeyboardEvent) {
  return event.nativeEvent.isComposing || event.nativeEvent.keyCode === 229;
}
