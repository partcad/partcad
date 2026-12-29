/*
 * PartCAD, 2026
 *
 * Licensed under Apache License, Version 2.0.
 */

/**
 * What `pc adhoc ide open --json` says, read -- and `pc ide open --json`, which says the same of an object.
 *
 * Two streams. Standard output is one JSON object, printed when the application
 * closes: `ok` and what became of the edit, or `ok: false`, the error, and what
 * was being tried when it came (`partcad_client.external.OpenAttempt`) -- which
 * route (the application installed on this machine, or a container), the
 * command, every step. Standard error carries, besides the log, one
 * `{"step": "..."}` line for each of those steps as it is taken, so that the
 * editor can say what PartCAD did while the application is open and there is no
 * result yet -- and, while a container's image downloads, `{"download": {...}}`
 * lines saying how far it has got (`partcad_utils.containers.PullProgress`),
 * which the editor draws as a progress bar.
 *
 * A `pc` from before that says neither, and the editor then says no more than
 * it did before. Pure, so that it is tested without a `pc`.
 */

/** What `pc ide open --json` said about an open that worked. */
export interface OpenOutcome {
    detail: string;
    method: string;
    changed?: boolean;
    writtenBack?: string | null;
    edited?: string | null;
    /** What the application exited with, where that is known. */
    exitCode?: number | null;
    /** Every step PartCAD reported, in order. */
    steps?: string[];
}

/** Everything known about an open that failed: what `pc ide open` said, and how it ended. */
export interface OpenFailure {
    /** Why, as PartCAD put it -- the whole answer, often with what to install or allow. */
    error: string;
    /** One sentence saying which route was tried: the application installed here, or a container. */
    attempted?: string | null;
    /** 'native' or 'docker' once one of the two had been chosen, null before; absent from an older `pc`. */
    method?: string | null;
    /** The application's command line, once there was one. */
    command?: string[] | null;
    /** The container the application ran in, once there was one. */
    container?: string | null;
    /** What the application exited with, when it got that far. */
    exitCode?: number | null;
    /** Every step PartCAD reported, in order. */
    steps: string[];
    /** A failure PartCAD did not anticipate (a bug), rather than a reason it gave. */
    unexpected?: boolean;
    /** How `pc ide open` itself ended: its exit status, or the error that kept it from running. */
    status?: number | string | null;
    /** The end of what `pc ide open` wrote to standard error, the step lines left out. */
    log?: string;
}

/** An open that failed, with everything known about it. */
export class OpenFailed extends Error {
    constructor(public readonly failure: OpenFailure) {
        super(failure.error);
    }
}

/** What one run of `pc ide open --json` ended with. */
export interface OpenRun {
    stdout: string;
    stderr: string;
    /** The exit status, or the error code (`ENOENT`) of a `pc` that never ran; null or absent for a clean exit. */
    status?: number | string | null;
    /** The steps read off standard error as they came. */
    steps: string[];
}

/** How far the download of a container's image has got, as `pc ide open` reports it. */
export interface ImageDownload {
    image: string;
    /** Bytes downloaded so far, and the size of the layers whose size is known yet. */
    downloaded: number;
    total: number;
    /** The layers to fetch, and how many are in. */
    layers: number;
    layersDone: number;
    /** From 0 to 1, never going back. */
    fraction: number;
    finished: boolean;
    /** The last report of a download that stopped part of the way: it is over, and not done. */
    failed: boolean;
}

/** How much of standard error a failure keeps: its end, where the reason is. */
export const LOG_TAIL_LINES = 20;

/** One line of `pc ide open`'s standard error as the object it is, or undefined for a line that is not one. */
function eventOf(line: string): any {
    const text = line.trim();
    if (!text.startsWith('{')) {
        return undefined;
    }
    try {
        const parsed = JSON.parse(text);
        return parsed !== null && typeof parsed === 'object' ? parsed : undefined;
    } catch {
        return undefined;
    }
}

/** The step one line of `pc ide open`'s standard error reports, or undefined for any other line. */
export function stepOf(line: string): string | undefined {
    const step = eventOf(line)?.step;
    return typeof step === 'string' ? step : undefined;
}

/** The progress of an image's download one line of standard error reports, or undefined for any other line. */
export function downloadOf(line: string): ImageDownload | undefined {
    const download = eventOf(line)?.download;
    if (download === null || typeof download !== 'object' || typeof download.image !== 'string') {
        return undefined;
    }
    const number = (value: unknown) => (typeof value === 'number' && isFinite(value) ? value : 0);
    return {
        image: download.image,
        downloaded: number(download.downloaded),
        total: number(download.total),
        layers: number(download.layers),
        layersDone: number(download.layersDone),
        fraction: Math.min(1, Math.max(0, number(download.fraction))),
        finished: download.finished === true,
        failed: download.failed === true,
    };
}

/** The end of standard error without the lines `pc ide open` writes for the editor, which a failure carries otherwise. */
export function logTail(stderr: string, lines: number = LOG_TAIL_LINES): string {
    const kept = stderr
        .split(/\r?\n/)
        .filter((line) => line.trim() !== '' && stepOf(line) === undefined && downloadOf(line) === undefined);
    return kept.slice(-lines).join('\n');
}

/** The JSON object on standard output: the whole of it, or else its last line; undefined when there is none. */
export function answerIn(stdout: string): any {
    const candidates = [stdout, stdout.trim().split(/\r?\n/).pop() ?? ''];
    for (const candidate of candidates) {
        try {
            const parsed = JSON.parse(candidate);
            if (parsed !== null && typeof parsed === 'object') {
                return parsed;
            }
        } catch {
            // The next candidate, or nothing.
        }
    }
    return undefined;
}

function ended(status: number | string | null | undefined): string {
    if (typeof status === 'number') {
        return `exited with status ${status}`;
    }
    if (typeof status === 'string') {
        return `could not be run (${status})`;
    }
    return 'ended';
}

/** What a `pc` says about a command it does not have: click's own words, or PartCAD's command loader's. */
const UNKNOWN_COMMAND = /No such (command|option)|Unknown command/;

/**
 * Whether a run printed no result because its `pc` does not have the command it was asked to run.
 *
 * Opening a file is `pc adhoc ide open` since `pc ide open` took the name of an
 * object; a PartCAD from before that has `pc ide open` alone, and says so in a
 * usage error before it prints anything -- which is what tells the editor to
 * ask again in the older spelling rather than report a failure.
 */
export function commandUnknown(run: Pick<OpenRun, 'stdout' | 'stderr'>): boolean {
    return answerIn(run.stdout) === undefined && UNKNOWN_COMMAND.test(run.stderr);
}

/**
 * The outcome of an open that worked, or an `OpenFailed` thrown with all there is to say about one that did not.
 *
 * A non-zero exit is not a failure on its own: `pc ide open` prints its reason
 * as JSON and exits non-zero, and that reason is the answer the user needs. Only
 * when there is no JSON at all is the exit status the news -- with whatever
 * standard error said, since that is then all there is.
 */
export function readOpenAnswer(run: OpenRun): OpenOutcome {
    const parsed = answerIn(run.stdout);
    const log = logTail(run.stderr);
    if (parsed === undefined) {
        // A `pc` too old to know the command says so in click's usage error and
        // prints nothing here. Anything else died before it could answer.
        const tooOld = UNKNOWN_COMMAND.test(run.stderr);
        throw new OpenFailed({
            error: tooOld
                ? 'This PartCAD cannot open files in other applications; update PartCAD and try again.'
                : `pc adhoc ide open ${ended(run.status)} and printed no result.`,
            steps: run.steps,
            status: run.status,
            log,
        });
    }
    const steps = Array.isArray(parsed.steps) ? (parsed.steps as string[]) : run.steps;
    if (!parsed.ok) {
        throw new OpenFailed({
            error: typeof parsed.error === 'string' && parsed.error ? parsed.error : 'PartCAD could not open the file.',
            attempted: parsed.attempted,
            method: parsed.method,
            command: parsed.command,
            container: parsed.container,
            exitCode: parsed.exitCode,
            steps,
            unexpected: parsed.unexpected === true,
            status: run.status,
            log,
        });
    }
    return {
        detail: parsed.detail ?? '',
        method: parsed.method ?? '',
        changed: parsed.changed,
        writtenBack: parsed.writtenBack,
        edited: parsed.edited,
        exitCode: parsed.exitCode,
        steps,
    };
}
