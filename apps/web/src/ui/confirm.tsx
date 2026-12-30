"use client";

import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";

interface Question {
  title: string;
  body: ReactNode;
  action: string;
  cancel: string;
}

/** Ask before something that cannot be undone. The browser's own dialog traps and returns focus. */
export function useConfirm(): [ReactNode, (question: Question) => Promise<boolean>] {
  const [question, setQuestion] = useState<Question | null>(null);
  const dialog = useRef<HTMLDialogElement>(null);
  const answer = useRef<(value: boolean) => void>(undefined);

  useEffect(() => {
    if (question) dialog.current?.showModal();
  }, [question]);

  const ask = useCallback((next: Question) => {
    setQuestion(next);
    return new Promise<boolean>((resolve) => {
      answer.current = resolve;
    });
  }, []);

  const finish = (value: boolean) => {
    dialog.current?.close();
    setQuestion(null);
    answer.current?.(value);
  };

  const element = question && (
    <dialog ref={dialog} className="dialog" aria-labelledby="confirm-title"
      aria-describedby="confirm-body"
      onCancel={(event) => {
        event.preventDefault();
        finish(false);
      }}>
      <h2 id="confirm-title">{question.title}</h2>
      <div id="confirm-body">{question.body}</div>
      <div className="actions">
        <button type="button" className="button" onClick={() => finish(false)}>
          {question.cancel}
        </button>
        <button type="button" className="button primary" onClick={() => finish(true)}>
          {question.action}
        </button>
      </div>
    </dialog>
  );
  return [element, ask];
}
