//
// PartCAD, 2026
//
// Licensed under Apache License, Version 2.0.
//
// The Quotes view: what suppliers quoted for the things a shop had them quote for.
//
// Opened by the "Quotes" row a shop has in "My Shops", and by the Buy tab, on that shop, in the
// Digital Thread's column. What it lists is in files on this machine ('common/quotes.ts'), so
// it needs no daemon to be looked at; it asks for one thing, one quote again
// ('partcad.supplyQuoteAgain'), and shows what the files say then.
//
// The webview ('webview/quotes.ts') is told what a person is to see. What a supplier's script is
// to go on with is not among it, and neither is a file ever read or written from there.
//

import * as vscode from 'vscode';

import { InFlight, isCancellation } from '../common/cancellation';
import { traceError } from '../common/log/logging';
import { loadedPackage, onPackageLoaded, sameDirectory } from '../common/loadedPackage';
import { forget, loadQuotes, now, Quote } from '../common/quotes';
import { shopAliases, shopName } from '../common/shops';
import { currentShop, onStateDirChanged, resolvedStateDir } from '../common/stateDir';
import * as utils from '../utils';
import type { FromQuotesView, QuoteAction, QuotesMessage, ShownQuote } from '../webview/quotesMessages';
import { formatPrice, formatTime } from '../webview/format';

/** What asks for one quote again (see 'common/backend.ts'). */
const AGAIN = 'partcad.supplyQuoteAgain';

function text(value: unknown): string | undefined {
    return typeof value === 'string' && value !== '' ? value : undefined;
}

function numeric(value: unknown): number | undefined {
    return typeof value === 'number' && Number.isFinite(value) ? value : undefined;
}

/** What the view is told of a quote. 'here' is the package this window works in. */
export function shownQuote(quote: Quote, here: string | undefined): ShownQuote {
    const { answer } = quote;
    const elsewhere = quote.workspace && here !== undefined && !sameDirectory(quote.workspace, here);
    const shown: ShownQuote = {
        id: quote.id,
        provider: quote.provider,
        status: quote.status,
        items: quote.items,
        objects: quote.objects ?? [],
        price: numeric(answer?.price),
        currency: text(answer?.currency),
        cartId: text(answer?.cartId),
        qos: text(quote.qos),
        destination: quote.destination ?? '',
        message: quote.message ?? '',
        error: quote.error ?? '',
        asked: numeric(quote.asked),
        updated: numeric(quote.updated),
        askAt: numeric(quote.askAt),
        expires: quote.expires,
        elsewhere: elsewhere ? quote.workspace : undefined,
    };
    return shown;
}

/** One word of a command as a shell reads it back: a POSIX one, or PowerShell, which a terminal is on Windows. */
function word(value: string, windows: boolean): string {
    if (/^[\w+=:./-]+$/.test(value)) {
        return value;
    }
    return `'${value.replace(/'/g, windows ? "''" : `'\\''`)}'`;
}

/** The command that orders what was quoted, which says what it comes to and asks before it does. */
export function orderCommand(
    quote: Pick<ShownQuote, 'provider' | 'cartId'>,
    windows = process.platform === 'win32',
): string {
    return `pc supply order --provider ${word(quote.provider, windows)} ${word(quote.cartId ?? '', windows)}`;
}

export class QuotesPanel implements vscode.Disposable {
    public static readonly viewType = 'partcad.quotes';

    private panel: vscode.WebviewPanel | undefined;
    private shop: string | undefined;
    /** What was last shown: one that runs out while it is looked at can still be asked for anew. */
    private quotes: Quote[] = [];
    private readonly inFlight = new InFlight();
    /** The ones being asked for, and what came of the ones that could not be, by shop and id. */
    private readonly asking = new Set<string>();
    private readonly problems = new Map<string, string>();
    /** Counts what was read, so that of two readings the later one is shown. */
    private readings = 0;
    private readonly subscriptions: vscode.Disposable[] = [];

    constructor(
        private readonly extensionUri: vscode.Uri,
        /** The column of the Digital Thread, where it is open. */
        private readonly threadColumn: () => vscode.ViewColumn | undefined,
    ) {
        this.subscriptions.push(
            onPackageLoaded(() => this.refresh()) as vscode.Disposable,
            onStateDirChanged(() => this.refresh()) as vscode.Disposable,
        );
    }

    dispose(): void {
        this.panel?.dispose();
        this.inFlight.cancelAll();
        this.subscriptions.forEach((one) => one.dispose());
    }

    /** The column the view is in, where it is open. */
    get column(): vscode.ViewColumn | undefined {
        return this.panel?.viewColumn;
    }

    /** Show the quotes of a shop: in the view there is, or in a new one. */
    show(shop: string): void {
        this.about(shop);
        if (this.panel === undefined) {
            this.attach(
                vscode.window.createWebviewPanel(
                    QuotesPanel.viewType,
                    'Quotes',
                    { viewColumn: this.threadColumn() ?? vscode.ViewColumn.Beside, preserveFocus: false },
                    this.options(),
                ),
            );
        } else {
            this.panel.reveal(undefined, false);
        }
        this.refresh();
    }

    /** VS Code brought the tab back after a reload of the window: it goes on with the shop it was about. */
    restore(panel: vscode.WebviewPanel, state: unknown): void {
        this.panel?.dispose();
        this.about(text((state as { shop?: unknown } | null | undefined)?.shop) ?? currentShop());
        this.attach(panel);
        this.refresh();
    }

    /** The shop it is about. What is on screen of another one until this one is read can be acted on no more. */
    private about(shop: string): void {
        if (shop !== this.shop) {
            this.shop = shop;
            this.quotes = [];
        }
    }

    /** Read the shop again, and show what is there now. */
    refresh(): void {
        void this.read().catch((error) => traceError(`Quotes: ${error}`));
    }

    private async read(): Promise<void> {
        const { panel, shop } = this;
        if (panel === undefined || shop === undefined) {
            return;
        }
        const reading = ++this.readings;
        const stateDir = (await resolvedStateDir()).path;
        // Asked every time: the command is there once PartCAD is connected, and not before.
        const connected = (await vscode.commands.getCommands(true)).includes(AGAIN);
        if (reading !== this.readings || this.panel !== panel) {
            return;
        }
        if (!shopAliases(stateDir).includes(shop)) {
            // It was removed, or goes by another alias, and there is nothing of it to show.
            panel.dispose();
            return;
        }
        const here = loadedPackage();
        this.quotes = loadQuotes(shop, stateDir);
        const name = shopName(shop, stateDir);
        panel.title = `Quotes: ${name}`;
        const problems: Record<string, string> = {};
        for (const quote of this.quotes) {
            const problem = this.problems.get(this.key(quote.id));
            if (problem !== undefined) {
                problems[quote.id] = problem;
            }
        }
        const message: QuotesMessage = {
            type: 'quotes',
            shop: { alias: shop, name, inUse: shop === currentShop() },
            now: now(),
            quotes: this.quotes.map((quote) => shownQuote(quote, here)),
            asking: this.quotes.map((quote) => quote.id).filter((id) => this.asking.has(this.key(id))),
            problems,
            blocked: !connected
                ? 'PartCAD is not connected, so no supplier can be asked now. Use "Restart PartCAD" to reconnect.'
                : here === undefined
                  ? 'No package is loaded, so no supplier can be asked now.'
                  : undefined,
        };
        void panel.webview.postMessage(message);
    }

    private key(id: string): string {
        return `${this.shop} ${id}`;
    }

    // ---- What is done ------------------------------------------------------

    private async act(message: FromQuotesView): Promise<void> {
        if (message.type === 'ready') {
            this.refresh();
            return;
        }
        if (message.type === 'error') {
            traceError(`Quotes: ${message.message}`);
            return;
        }
        const quote = this.quotes.find((one) => one.id === message.id);
        const { shop } = this;
        if (quote === undefined || shop === undefined) {
            this.refresh();
            return;
        }
        await this.actOn(message.type, quote, shop);
    }

    private async actOn(what: QuoteAction['type'], quote: Quote, shop: string): Promise<void> {
        const shown = shownQuote(quote, loadedPackage());
        const holds = quote.status === 'completed' && quote.expires > now();
        // What a quote that still holds is called, by what would be lost with it.
        const worth = [
            formatPrice(shown.price, shown.currency),
            ...(shown.price === undefined ? [] : ['until']),
            formatTime(quote.expires),
        ]
            .filter((one) => one !== '')
            .join(' ');
        switch (what) {
            case 'resume':
                await this.ask(quote, shop, false);
                return;
            case 'again':
                if (
                    holds &&
                    !(await this.agreed(
                        'Request this quote again?',
                        `The quote there is (${worth}) is replaced by the new one, which can be another price.`,
                        'Request Again',
                    ))
                ) {
                    return;
                }
                await this.ask(quote, shop, true);
                return;
            case 'stop':
                this.inFlight.cancel(this.key(quote.id));
                return;
            case 'remove':
                if (
                    holds &&
                    !(await this.agreed(
                        'Remove this quote?',
                        `It still holds (${worth}), and cannot be ordered once it is removed.`,
                        'Remove',
                    ))
                ) {
                    return;
                }
                forget(quote.id, shop, (await resolvedStateDir()).path);
                this.refresh();
                return;
            case 'copyOrder':
                await vscode.env.clipboard.writeText(orderCommand(shown));
                vscode.window.setStatusBarMessage('Copied. The command says what it comes to, and asks, first.', 5000);
                return;
            case 'copyId':
                await vscode.env.clipboard.writeText(quote.id);
                vscode.window.setStatusBarMessage('Copied the request id', 3000);
                return;
            case 'openFolder':
                if (quote.workspace) {
                    await vscode.commands.executeCommand('vscode.openFolder', vscode.Uri.file(quote.workspace), {
                        forceNewWindow: true,
                    });
                }
        }
    }

    private async agreed(question: string, detail: string, action: string): Promise<boolean> {
        return (await vscode.window.showWarningMessage(question, { modal: true, detail }, action)) === action;
    }

    /** Ask the supplier of one quote again, and show what came of it. */
    private async ask(quote: Quote, shop: string, refresh: boolean): Promise<void> {
        const key = `${shop} ${quote.id}`;
        if (this.asking.has(key)) {
            return;
        }
        if (shownQuote(quote, loadedPackage()).elsewhere !== undefined) {
            // Another package was loaded since this was drawn, where the names in it are something else.
            this.refresh();
            return;
        }
        this.asking.add(key);
        this.problems.delete(key);
        this.refresh();
        const request = this.inFlight.begin(key);
        try {
            const { replaced } = (await vscode.commands.executeCommand(AGAIN, {
                quote,
                shop,
                refresh,
                cancellation: request.token,
            })) as { replaced: boolean };
            if (replaced) {
                void vscode.window.showInformationMessage(
                    'What that quote was for has changed since, or goes to another address, so a new one was requested.',
                );
            }
        } catch (error) {
            if (!isCancellation(error)) {
                traceError(`Quotes: ${quote.id} could not be asked for again: ${error}`);
                this.problems.set(key, error instanceof Error ? error.message : `${error}`);
            }
        } finally {
            this.inFlight.end(request);
            this.asking.delete(key);
            this.refresh();
        }
    }

    // ---- The webview --------------------------------------------------------

    private options(): vscode.WebviewPanelOptions & vscode.WebviewOptions {
        return { enableScripts: true, localResourceRoots: [this.extensionUri] };
    }

    private attach(panel: vscode.WebviewPanel): void {
        this.panel = panel;
        panel.webview.options = this.options();
        panel.iconPath = utils.joinPath(this.extensionUri, 'resources', 'logo.svg');
        panel.onDidDispose(() => {
            if (this.panel === panel) {
                this.panel = undefined;
                // What was asked for is still wanted: it is kept in the shop, whoever looks.
            }
        });
        panel.webview.onDidReceiveMessage((message: FromQuotesView) => {
            void this.act(message).catch((error) => {
                traceError(`Quotes: ${message.type}: ${error}`);
                void vscode.window.showErrorMessage(error instanceof Error ? error.message : `${error}`);
            });
        });
        panel.webview.html = this.html(panel.webview);
    }

    private html(webview: vscode.Webview): string {
        const file = (...parts: string[]) => webview.asWebviewUri(utils.joinPath(this.extensionUri, ...parts));
        const nonce = utils.getNonce();
        return `<!DOCTYPE html>
			<html lang="en">
			<head>
				<meta charset="UTF-8">
				<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src ${webview.cspSource}; script-src 'nonce-${nonce}';">
				<meta name="viewport" content="width=device-width, initial-scale=1.0">
				<link href="${file('resources', 'css', 'quotes.css')}" rel="stylesheet">
				<title>Quotes</title>
			</head>
			<body>
				<main id="quotes"></main>
				<div id="announcement" class="announcement" role="status" aria-live="polite"></div>
				<script nonce="${nonce}" src="${file('dist', 'quotes.js')}"></script>
			</body>
			</html>`;
    }
}
