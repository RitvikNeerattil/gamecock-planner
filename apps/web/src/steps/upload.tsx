"use client";

import { useEffect, useRef, useState, type DragEvent } from "react";

import { ApiError, parseTranscript } from "../api/client";
import { usePlanner } from "../planner-context";
import { useSavedFile } from "../session/saved-file";
import { FileButton, Notice } from "../ui/parts";

const MAX_BYTES = 10 * 1024 * 1024;

interface Problem {
  title: string;
  help: string;
  retry?: boolean;
}

const READ_FAILED: Problem = {
  title: "We could not read this PDF",
  help: "Download a fresh copy of your unofficial transcript and try again, or enter your courses by hand.",
};

const PROBLEMS: Record<string, Problem> = {
  "not-a-pdf": {
    title: "That file is not a PDF",
    help: "Choose the PDF of your unofficial transcript. A photo, web page or Word file will not work.",
  },
  "too-large": {
    title: "That PDF is too large",
    help: "The limit is 10 MB and 30 pages. A transcript saved from Self Service Carolina is much smaller, so check that you chose the right file.",
  },
  encrypted: {
    title: "That PDF is locked with a password",
    help: "Save a copy without a password and upload that, or enter your courses by hand.",
  },
  "image-only": {
    title: "That PDF is a scan or photo",
    help: "We can only read PDFs that contain text. Download the transcript from Self Service Carolina instead of scanning it, or enter your courses by hand.",
  },
  "not-a-transcript": {
    title: "That does not look like an unofficial transcript",
    help: "Upload the unofficial transcript from Self Service Carolina. If it is the right file, its layout is new to us, so enter your courses by hand.",
  },
  "timed-out": {
    title: "Reading that PDF took too long",
    help: "Try a smaller PDF with only your transcript in it, or enter your courses by hand.",
  },
  "upload-timed-out": {
    title: "The upload took too long",
    help: "Try again on a faster connection, or enter your courses by hand.",
    retry: true,
  },
  "parser-busy": {
    title: "Too many transcripts are being read right now",
    help: "Wait a few seconds and try again.",
    retry: true,
  },
  "too-many-requests": {
    title: "Too many transcripts were sent from your network",
    help: "Wait a moment and try again, or enter your courses by hand.",
    retry: true,
  },
  "invalid-pdf": READ_FAILED,
  network: {
    title: "We could not reach the server",
    help: "Check your connection and try again. Your file was not read.",
    retry: true,
  },
  "api-unavailable": {
    title: "The transcript reader is not available",
    help: "Try again in a minute, or enter your courses by hand.",
    retry: true,
  },
};

export function UploadStep() {
  const { session, dispatch, go, announce, confirm } = usePlanner();
  const { open } = useSavedFile();
  const [state, setState] = useState<"idle" | "reading">("idle");
  const [failed, setFailed] = useState<{ problem: Problem; file?: File } | null>(null);
  const [over, setOver] = useState(false);
  const request = useRef<AbortController>(undefined);
  const stopped = useRef(false);
  const reading = state === "reading";
  const courses = session.records.length;

  // The Cancel button is gone by now, so focus moves to what took its place.
  useEffect(() => {
    if (reading || !stopped.current) return;
    stopped.current = false;
    document.getElementById("upload-title")?.focus();
  }, [reading]);

  const read = async (file: File) => {
    setFailed(null);
    if (file.size > MAX_BYTES) {
      setFailed({ problem: PROBLEMS["too-large"]! });
      return;
    }
    if (courses && !(await confirm({
      title: "Replace your course list?",
      body: `Reading a new transcript replaces the ${courses} courses in your list, with any changes you made.`,
      action: "Read the new transcript",
      cancel: "Keep my list",
    }))) return;
    const controller = new AbortController();
    request.current = controller;
    setState("reading");
    announce("Reading your transcript.");
    try {
      const transcript = await parseTranscript(file, controller.signal);
      if (controller.signal.aborted) return;
      dispatch({ type: "transcript-read", transcript });
      go("review");
      announce(
        `We read ${transcript.records.length} courses. Your name, ID, birth date and address were discarded.`,
        true,
      );
    } catch (error) {
      if (controller.signal.aborted) return;
      const code = error instanceof ApiError ? error.code : "invalid-pdf";
      const problem = PROBLEMS[code] ?? READ_FAILED;
      setFailed({ problem, file: problem.retry ? file : undefined });
      announce("");
    } finally {
      setState("idle");
    }
  };

  const drop = (event: DragEvent) => {
    event.preventDefault();
    setOver(false);
    const file = event.dataTransfer.files[0];
    if (file && !reading) void read(file);
  };

  return (
    <div className="upload">
      <div>
        <h1 id="step-title" tabIndex={-1}>See what is left in your degree</h1>
        <p className="lede">
          Upload your unofficial transcript. You check what we read, choose your programs, and get
          an audit, a map of which courses open up others, and a semester plan.
        </p>
        <section aria-labelledby="upload-title" aria-busy={reading}
          className={over ? "dropzone dropzone-over" : "dropzone"}
          onDragOver={(event) => {
            event.preventDefault();
            setOver(true);
          }}
          onDragLeave={() => setOver(false)}
          onDrop={drop}>
          <h2 id="upload-title" tabIndex={-1}>Your unofficial transcript</h2>
          {reading ? (
            <>
              <p>Reading your transcript and removing personal details…</p>
              <progress aria-label="Reading your transcript" />
              <button type="button" className="button" onClick={() => {
                stopped.current = true;
                request.current?.abort();
                announce("Stopped reading the transcript.");
              }}>
                Cancel
              </button>
            </>
          ) : (
            <>
              <p>The PDF from Self Service Carolina, up to 10 MB. Choose it or drop it here.</p>
              <FileButton accept="application/pdf,.pdf" className="button primary" onFile={read}>
                Choose a PDF
              </FileButton>
            </>
          )}
        </section>
        {failed && (
          <Notice tone="error" icon="warning" title={failed.problem.title} alert>
            <p>{failed.problem.help}</p>
            {failed.file && (
              <button type="button" className="button" onClick={() => read(failed.file!)}>
                Try again
              </button>
            )}
          </Notice>
        )}
        <h2>No transcript at hand?</h2>
        <div className="actions">
          <button type="button" className="button" onClick={() => go("review")}>
            {courses ? "Go to your course list" : "Enter courses by hand"}
          </button>
          {courses === 0 && (
            <FileButton accept="application/json,.json"
              onFile={async (file) => {
                const message = await open(file);
                setFailed(message ? {
                  problem: { title: "We could not open that file", help: message },
                } : null);
              }}>
              Open a saved file
            </FileButton>
          )}
        </div>
      </div>
      <aside aria-labelledby="privacy-title" className="privacy">
        <h2 id="privacy-title">What happens to your transcript</h2>
        <dl>
          <dt>It is read in memory</dt>
          <dd>The PDF is sent to this site’s server, read in memory and dropped.</dd>
          <dt>Personal details are discarded</dt>
          <dd>
            Your name, student ID, birth date and address are removed before the course list comes
            back.
          </dd>
          <dt>Its contents are not saved</dt>
          <dd>
            No transcript contents or personal details are written to a disk, a log or a database.
          </dd>
          <dt>Your work stays in this tab</dt>
          <dd>
            Your course list and choices are held in this tab’s memory. Reloading or closing the
            tab erases them, unless you save a file yourself. Each audit sends your courses and
            choices to the server, without your name or ID, and they are not saved there.
          </dd>
        </dl>
      </aside>
    </div>
  );
}
