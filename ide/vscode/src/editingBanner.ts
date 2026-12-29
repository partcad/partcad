/*
 * PartCAD, 2026
 *
 * Licensed under Apache License, Version 2.0.
 */

/**
 * The editor while an object is edited in another application.
 *
 * `pc ide open` waits for the application to close, so that what was done in it
 * can be brought back into the package -- converted back into the object's own
 * format and written over its source. Until then the package is in two places at
 * once, and anything PartCAD did with it here (render it, rebuild it, edit its
 * source) would be done to the version that is about to be replaced. So the
 * editor says so as loudly as it can -- a banner taking the editor area -- and
 * every PartCAD command is disabled through the `partcad.editingExternally`
 * context key, which each command's `enablement` names.
 *
 * Stopping the wait is allowed and is not the same as closing the application:
 * `pc ide open` stops, the application stays open (it is in a session of its own),
 * and whatever is done in it from then on is not brought back. The banner says
 * that before anybody presses it.
 *
 * The banner also says what PartCAD did to get the application onto the screen,
 * step by step as `pc ide open` reports it: above all which route it took, the
 * application installed on this machine or a container, and from which image.
 * A window that never appears is the case it is for -- whoever looks into it
 * has to know whether to look at Docker or at the local installation -- and a
 * failure says the same, and everything else known, in its notification
 * (`failureReport`).
 */

import * as vscode from 'vscode';

import { ImageDownload, OpenFailure, OpenOutcome } from './common/externalOpen';

export type { ImageDownload, OpenFailure, OpenOutcome } from './common/externalOpen';

/** Set while an application opened by `pc ide open` is open; every PartCAD command is disabled while it is. */
export const EDITING_CONTEXT = 'partcad.editingExternally';

function escapeHtml(text: string): string {
    return text
        .replace(/&/g, '&amp;')
        .replace(/</g, '&lt;')
        .replace(/>/g, '&gt;')
        .replace(/"/g, '&quot;')
        .replace(/'/g, '&#39;');
}

/** What the banner's list of steps starts with, before `pc ide open` has said anything. */
export function firstStep(name: string, application: string): string {
    return `Asked PartCAD to open ${name} for editing in ${application}.`;
}

/**
 * The banner, as HTML. Pure, so that what it says can be tested without a window.
 *
 * `steps` is what PartCAD has done so far; the page replaces the list when it is
 * sent a `{type: 'steps', steps}` message, as text and never as markup -- a step
 * names paths and images that come from packages somebody else may have written.
 */
export function bannerHtml(
    name: string,
    application: string,
    nonce: string,
    cspSource: string,
    steps: string[] = [firstStep(name, application)],
): string {
    const what = escapeHtml(name);
    const app = escapeHtml(application);
    const items = steps.map((step) => `<li>${escapeHtml(step)}</li>`).join('');
    return `<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src ${cspSource} 'unsafe-inline'; script-src 'nonce-${nonce}';">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>Editing ${what} in ${app}</title>
<style>
  body { display: flex; align-items: center; justify-content: center; min-height: 90vh; margin: 0;
         color: var(--vscode-foreground); background: var(--vscode-editor-background);
         font-family: var(--vscode-font-family); }
  main { max-width: 42rem; padding: 2rem; text-align: center; }
  h1 { font-size: 2.4rem; font-weight: 600; margin: 0 0 1rem; }
  p { font-size: 1.15rem; line-height: 1.6; margin: 0 0 1rem; }
  .muted { color: var(--vscode-descriptionForeground); font-size: 0.95rem; }
  button { margin-top: 1.5rem; padding: 0.5rem 1.2rem; font-size: 0.95rem; cursor: pointer;
           color: var(--vscode-button-secondaryForeground); background: var(--vscode-button-secondaryBackground);
           border: none; border-radius: 2px; }
  button:hover { background: var(--vscode-button-secondaryHoverBackground); }
  .steps { text-align: left; margin: 0 0 1.5rem; padding: 0.6rem 1rem; font-size: 0.9rem;
           color: var(--vscode-descriptionForeground); border-left: 2px solid var(--vscode-textBlockQuote-border); }
  .steps h2 { font-size: 0.9rem; font-weight: 600; margin: 0 0 0.3rem; }
  .steps ol { margin: 0; padding-left: 1.3rem; }
  .steps li { margin: 0.15rem 0; overflow-wrap: anywhere; }
</style>
</head>
<body>
<main>
  <h1>Editing ${what} in ${app}</h1>
  <section class="steps" aria-live="polite">
    <h2>What PartCAD did</h2>
    <ol id="steps">${items}</ol>
  </section>
  <p>Make your changes in ${app}, save them, and close ${app} to come back here.</p>
  <p>PartCAD brings what you saved back into the package when ${app} closes. Until then its commands are paused, so
  that nothing is built from a version that is about to be replaced.</p>
  <p class="muted">Stopping the wait leaves ${app} open, and what you save there from then on is not brought back.</p>
  <button id="stop">Stop waiting</button>
</main>
<script nonce="${nonce}">
  const vscode = acquireVsCodeApi();
  document.getElementById('stop').addEventListener('click', () => vscode.postMessage('stop'));
  window.addEventListener('message', (event) => {
    const message = event.data;
    if (!message || message.type !== 'steps' || !Array.isArray(message.steps)) {
      return;
    }
    const items = message.steps.map((step) => {
      const item = document.createElement('li');
      item.textContent = String(step);
      return item;
    });
    document.getElementById('steps').replaceChildren(...items);
  });
  // Whatever was said before this page could listen is sent again in answer.
  vscode.postMessage('ready');
</script>
</body>
</html>`;
}

/** What to tell somebody when the application has closed. Pure, for the same reason as the banner. */
export function outcomeMessage(name: string, application: string, outcome: OpenOutcome): string {
    if (!outcome.changed) {
        if (outcome.exitCode) {
            return `${application} exited with status ${outcome.exitCode}; '${name}' is unchanged.`;
        }
        return `${application} closed; '${name}' is unchanged.`;
    }
    if (outcome.writtenBack) {
        return `Saved your changes to '${name}' (${outcome.writtenBack}).`;
    }
    if (outcome.edited) {
        return (
            `Your changes to '${name}' are in ${outcome.edited}. Its source is not a file PartCAD can write ` +
            `back into, so it was left as it was.`
        );
    }
    return `${application} closed; '${name}' changed.`;
}

/**
 * Whether the way the application closed is worth a warning rather than a note:
 * it exited unhappily, which for one that changed nothing is most often one that
 * never started.
 */
export function outcomeIsWarning(outcome: OpenOutcome): boolean {
    return !!outcome.exitCode;
}

/** Everything `pc ide open` said about an open that worked, for "Show Details". */
export function outcomeDetails(outcome: OpenOutcome): string {
    const sections = [outcome.detail.trim()];
    if (outcome.steps?.length) {
        sections.push(['What PartCAD did:', ...numbered(outcome.steps)].join('\n'));
    }
    return sections.filter((section) => section).join('\n\n');
}

function numbered(lines: string[]): string[] {
    return lines.map((line, i) => `  ${i + 1}. ${line}`);
}

/** One paragraph: a notification shows no line breaks. */
function oneParagraph(text: string): string {
    return text
        .split(/\r?\n/)
        .map((line) => line.trim())
        .filter((line) => line)
        .join(' ');
}

/**
 * What to tell somebody an open failed: the notification's text, and the whole report behind "Show Details".
 *
 * The summary names what PartCAD tried -- the application installed here, or a
 * container from which image -- before the reason, because the reason alone
 * often does not say which of the two it is about, and that is the first thing
 * anybody looking into it has to know. Pure, for the same reason as the banner.
 */
export function failureReport(
    name: string,
    application: string,
    failure: OpenFailure,
): { summary: string; details: string } {
    const title = `Could not edit '${name}' in ${application}.`;
    // An older `pc` sends no `method` at all; null is this one saying it had
    // not chosen a route yet -- so neither the installation nor Docker is what
    // failed, which is worth saying as plainly as which one did.
    const notStarted = failure.method === null ? `PartCAD did not get as far as starting ${application}.` : undefined;
    const attempted = failure.attempted || undefined;
    const summary = [title, attempted, oneParagraph(failure.error)].filter((part) => part).join(' ');

    const sections: string[] = [title];
    sections.push([attempted ?? notStarted, failure.error.trim()].filter((part) => part).join('\n'));
    if (failure.steps.length) {
        sections.push(['What PartCAD did:', ...numbered(failure.steps)].join('\n'));
    }
    const facts: string[] = [];
    if (failure.command?.length) {
        facts.push(`Command: ${failure.command.join(' ')}`);
    }
    if (failure.container) {
        facts.push(`Container: ${failure.container}`);
    }
    if (failure.exitCode !== undefined && failure.exitCode !== null) {
        facts.push(`${application} exited with status ${failure.exitCode}.`);
    }
    if (typeof failure.status === 'number') {
        facts.push(`pc adhoc ide open exited with status ${failure.status}.`);
    } else if (typeof failure.status === 'string') {
        facts.push(`pc adhoc ide open could not be run: ${failure.status}.`);
    }
    if (facts.length) {
        sections.push(facts.join('\n'));
    }
    if (failure.log) {
        sections.push(`The end of what pc adhoc ide open logged:\n${failure.log}`);
    }
    if (failure.unexpected) {
        sections.push('This looks like a bug in PartCAD. Please report it, with these details.');
    }
    return { summary, details: sections.join('\n\n') };
}

/** What the download notification says beside its bar: how far. Pure, for tests. */
export function downloadMessage(download: ImageDownload): string {
    const megabytes = (bytes: number) => Math.round(bytes / (1024 * 1024));
    const parts = [`${Math.floor(download.fraction * 100)}%`];
    if (download.total > 0) {
        parts.push(`${megabytes(download.downloaded)} of ${megabytes(download.total)} MB`);
    }
    if (download.layers > 0) {
        parts.push(`${download.layersDone} of ${download.layers} layers`);
    }
    return parts.join(', ');
}

/**
 * What to tell somebody who stopped the wait. Pure, for tests.
 *
 * Stopped while the image was still downloading, nothing was started yet, so
 * "it is still open" would send them looking for a window that never existed.
 */
export function stoppedMessage(name: string, application: string, duringDownload: boolean): string {
    if (duringDownload) {
        return `Stopped while the ${application} image was downloading. ${application} was not started, and '${name}' is as it was.`;
    }
    return (
        `Stopped waiting for ${application}. It is still open, and what you save there now is not ` +
        `brought back into '${name}'.`
    );
}

/** The download of an application's image, on screen while it runs. */
export interface ImageDownloadNotice extends vscode.Disposable {
    /**
     * Say how far it has got; the first report shows the notification, and the
     * last one -- finished, or failed -- closes it. A report about another image
     * after that is another download, with a notification of its own: the name
     * tried first can fail part of the way, and the next one start from nothing.
     */
    update(download: ImageDownload): void;
    /** Whether a download is under way: begun, and not finished. */
    readonly active: boolean;
}

/**
 * A notification with a bar of its own for the download of an application's
 * image, beside the "Editing" one.
 *
 * Its own, because a notification's bar cannot go back to spinning once it has
 * been given a percentage: the "Editing" one spins for as long as somebody is
 * editing, and this one fills and goes. Cancelling it calls `onCancel`, which
 * stops `pc ide open` -- and with it the pull, which the daemon gives up when its
 * client goes. Nothing is shown for an image that is already here, or for one
 * whose download is over before it is first reported.
 */
export function showImageDownload(application: string, onCancel: () => void): ImageDownloadNotice {
    let state: 'idle' | 'active' | 'done' | 'disposed' = 'idle';
    let latest: ImageDownload | undefined;
    let progress: vscode.Progress<{ message?: string; increment?: number }> | undefined;
    let close: (() => void) | undefined;
    let shown = 0;
    const report = () => {
        if (progress === undefined || latest === undefined) {
            return;
        }
        const percent = Math.floor(latest.fraction * 100);
        progress.report({ message: downloadMessage(latest), increment: percent > shown ? percent - shown : undefined });
        shown = Math.max(shown, percent);
    };
    const finish = (next: 'done' | 'disposed' = 'done') => {
        state = next;
        close?.();
        close = undefined;
    };
    return {
        get active() {
            return state === 'active';
        },
        update(download: ImageDownload) {
            if (state === 'disposed' || (state === 'done' && download.image === latest?.image)) {
                return;
            }
            if (state === 'active' && download.image !== latest?.image) {
                // A report about another image while this one shows: the one
                // shown stopped without saying so.
                finish();
            }
            if (state === 'done') {
                state = 'idle';
                progress = undefined;
                shown = 0;
            }
            latest = download;
            if (download.finished || download.failed) {
                finish();
                return;
            }
            if (state === 'active') {
                report();
                return;
            }
            state = 'active';
            void vscode.window.withProgress(
                {
                    location: vscode.ProgressLocation.Notification,
                    title: `Downloading the ${application} image (${download.image})`,
                    cancellable: true,
                },
                (given, token) => {
                    progress = given;
                    token.onCancellationRequested(onCancel);
                    report();
                    return new Promise<void>((resolve) => {
                        close = resolve;
                        if (state === 'done') {
                            resolve();
                        }
                    });
                },
            );
        },
        dispose: () => finish('disposed'),
    };
}

function nonce(): string {
    const chars = 'ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789';
    let value = '';
    for (let i = 0; i < 32; i++) {
        value += chars.charAt(Math.floor(Math.random() * chars.length));
    }
    return value;
}

/** The banner on screen: told each step as it is taken, and disposed of when the application closes. */
export interface EditingBanner extends vscode.Disposable {
    /** Add a step to what the banner says PartCAD did. */
    step(text: string): void;
}

/**
 * Show the banner and pause PartCAD's commands until the returned banner is disposed.
 *
 * `onStop` is called when somebody presses "Stop waiting" -- in the banner, or
 * Cancel on the progress notification beside it.
 */
export async function showEditingBanner(name: string, application: string, onStop: () => void): Promise<EditingBanner> {
    await vscode.commands.executeCommand('setContext', EDITING_CONTEXT, true);
    const panel = vscode.window.createWebviewPanel(
        'partcad.editingExternally',
        `Editing ${name} in ${application}`,
        { viewColumn: vscode.ViewColumn.Active, preserveFocus: false },
        { enableScripts: true, retainContextWhenHidden: true },
    );
    const steps = [firstStep(name, application)];
    panel.webview.html = bannerHtml(name, application, nonce(), panel.webview.cspSource, steps);
    let disposed = false;
    const send = () => {
        if (!disposed) {
            void panel.webview.postMessage({ type: 'steps', steps: [...steps] });
        }
    };
    const listener = panel.webview.onDidReceiveMessage((message) => {
        if (message === 'stop') {
            onStop();
        } else if (message === 'ready') {
            // A step taken before the page could listen would otherwise be lost.
            send();
        }
    });
    return {
        step(text: string) {
            steps.push(text);
            send();
        },
        dispose() {
            if (disposed) {
                return;
            }
            disposed = true;
            listener.dispose();
            panel.dispose();
            void vscode.commands.executeCommand('setContext', EDITING_CONTEXT, false);
        },
    };
}
