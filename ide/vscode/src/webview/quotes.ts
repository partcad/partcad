//
// PartCAD, 2026
//
// Licensed under Apache License, Version 2.0.
//
// The page of the Quotes view: what 'quotesView.ts' draws, wired to the extension host
// ('viewer/QuotesPanel.ts'). A bundle of its own, apart from the Digital Thread's.
//

import type { FromQuotesView, QuotesMessage } from './quotesMessages';
import { QuotesView, Remembered } from './quotesView';

declare function acquireVsCodeApi(): {
    postMessage(message: FromQuotesView): void;
    getState(): Remembered | undefined;
    setState(state: Remembered): void;
};

const vscode = acquireVsCodeApi();

const wrong = (what: unknown) =>
    vscode.postMessage({ type: 'error', message: what instanceof Error ? (what.stack ?? what.message) : `${what}` });
window.addEventListener('error', (event) => wrong(event.error ?? event.message));
window.addEventListener('unhandledrejection', (event) => wrong(event.reason));

const announcement = document.getElementById('announcement') as HTMLElement;

const view = new QuotesView(
    document.getElementById('quotes') as HTMLElement,
    {
        send: (message) => vscode.postMessage(message),
        announce: (text) => (announcement.textContent = text),
        remember: (state) => vscode.setState(state),
    },
    vscode.getState(),
);

window.addEventListener('message', (event: MessageEvent<QuotesMessage>) => {
    if (event.data?.type === 'quotes') {
        view.show(event.data);
    }
});

// The times on the page are of now; nobody reads them in a page that is not on screen.
setInterval(() => {
    if (!document.hidden) {
        view.tick();
    }
}, 1000);

vscode.postMessage({ type: 'ready' });
