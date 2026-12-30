"use client";

import { useCallback } from "react";

import { usePlanner } from "../planner-context";
import { fromFile, MAX_FILE_BYTES, SavedFileError, toFile } from "./file";
import { hasUnsavedWork } from "./state";

export function useSavedFile() {
  const { session, dispatch, go, announce, confirm } = usePlanner();

  const save = useCallback(() => {
    const url = URL.createObjectURL(new Blob([toFile(session)], { type: "application/json" }));
    const link = document.createElement("a");
    link.href = url;
    link.download = "gamecock-planner.json";
    link.click();
    // Some browsers start the download after this task, so the address must outlive it.
    setTimeout(() => URL.revokeObjectURL(url), 10_000);
    dispatch({ type: "file-saved" });
    announce(
      "Saved gamecock-planner.json. It holds your courses, programs, confirmations and plan, and no " +
      "name or ID. The file is on your device and under your control.",
      true,
    );
  }, [session, dispatch, announce]);

  /** Resolves to a message when the file could not be opened. */
  const open = useCallback(async (file: File): Promise<string | null> => {
    try {
      if (file.size > MAX_FILE_BYTES) {
        throw new SavedFileError("This is not a file saved by Gamecock Planner.");
      }
      const saved = fromFile(await file.text());
      if (hasUnsavedWork(session) && !(await confirm({
        title: "Replace your current work?",
        body: "Opening this file replaces the courses, programs, confirmations and plan in this tab. They have changes you have not saved.",
        action: "Open the file",
        cancel: "Keep my work",
      }))) return null;
      dispatch({ type: "file-opened", saved });
      go("review");
      announce(`Opened your saved file with ${saved.records.length} courses.`, true);
      return null;
    } catch (error) {
      return error instanceof SavedFileError ? error.message : "We could not read this file.";
    }
  }, [session, dispatch, go, announce, confirm]);

  return { save, open };
}
