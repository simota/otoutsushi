import { useEffect, useRef } from "react";
import type { Confirmation } from "./bridge";

/**
 * Asks before discarding or deleting. Cancel has the focus, so Return or Escape keeps
 * everything; going ahead takes a deliberate choice.
 */
export function ConfirmDialog({
  question,
  onAnswer,
}: {
  question: Confirmation;
  onAnswer: (yes: boolean) => void;
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  const cancel = useRef<HTMLButtonElement>(null);
  useEffect(() => {
    const element = dialog.current!;
    // A modal dialog keeps focus inside, makes the page behind inert and restores
    // focus to where it was when it closes.
    element.showModal();
    cancel.current?.focus();
    return () => element.close();
  }, []);
  return (
    <dialog
      ref={dialog}
      className="confirm-dialog"
      aria-labelledby="confirm-message"
      onCancel={(e) => {
        e.preventDefault();
        onAnswer(false);
      }}
    >
      <p id="confirm-message">{question.message}</p>
      <div className="confirm-actions">
        <button ref={cancel} className="button" onClick={() => onAnswer(false)}>
          キャンセル
        </button>
        <button className="button danger" onClick={() => onAnswer(true)}>
          {question.confirm}
        </button>
      </div>
    </dialog>
  );
}
