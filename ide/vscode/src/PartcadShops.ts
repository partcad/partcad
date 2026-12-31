//
// PartCAD, 2026
//
// Licensed under Apache License, Version 2.0.
//
// "My Shops": the workshops this user makes things in, and the tools in them.
//
// A shop is this machine's and not the daemon's (see 'common/shops.ts'), so
// everything here is read and written directly, and the view works before a
// package is loaded. The daemon is asked two things, both about objects: which
// tools there are to choose from ('tool.find'), and what an object says it is as
// a tool ('tool.info').
//
// Each shop is a row, with two under it: its tools, which are the rows under that,
// and its quotes, which open in a view of their own ('viewer/QuotesPanel.ts'). The
// shop in use is the one with the green check mark, and it is this window's: chosen here, it is
// written into the workspace's settings as 'partcad.shop', which the requests
// the extension makes, the terminals it opens and the MCP server it offers all
// follow. The tool of each type that is used has a star.
//
// Commands take the row they were invoked on, and ask which shop or tool is
// meant when they were not invoked on one, so that every one of them works from
// the Command Palette as well.
//

import * as path from 'path';
import * as vscode from 'vscode';

import { traceError } from './common/log/logging';
import { loadQuotes, UNFINISHED } from './common/quotes';
import { getShopFromSetting } from './common/settings';
import {
    addShop,
    aliasProblem,
    aliasTaken,
    changeAlias,
    DEFAULT_SHOP,
    describeShop,
    freeAliasFor,
    nameProblem,
    putTool,
    readShop,
    removeShop,
    Shop,
    shopAliases,
    shopName,
    shopsRoot,
    ShopTool,
    takeTool,
} from './common/shops';
import { chooseShop, currentShop, onStateDirChanged, resolvedStateDir } from './common/stateDir';
import { TOOL_KINDS, toolKind } from './common/toolKinds';
import { RevealedRow, showRow } from './packageConfigNavigation';

/** The scheme of the rows' URIs, which are there for their badges and lead to nothing. */
const ROW_SCHEME = 'partcad-shops';

/** What of a shop's directory the view shows: not the locks, nor a file being written. */
const SHOWN_FILES = /^(?:shop|tools)\.json$/;
/** And of its quotes, which are counted here and shown in the Quotes view. */
const QUOTE_FILES = /^quotes(?:\/[0-9a-f]+\.json)?$/;

/** A part or an assembly that says it is a tool, as 'tool.find' lists it. */
export interface FoundTool {
    object: string;
    kind: string;
    type: string;
    desc: string;
}

function count(n: number, what: string): string {
    return `${n} ${what}${n === 1 ? '' : 's'}`;
}

/** Several things in a sentence: 'one, another and a third'. */
function listed(things: readonly string[]): string {
    const last = things[things.length - 1];
    return things.length > 1 ? `${things.slice(0, -1).join(', ')} and ${last}` : last;
}

/** '//package:name' as its package and its name. */
export function splitObject(object: string): { pkg: string; name: string } {
    const at = object.indexOf(':');
    return at < 0 ? { pkg: '', name: object } : { pkg: object.slice(0, at), name: object.slice(at + 1) };
}

/** Text as Markdown shows it: nothing in a name or a description is an instruction to the hover. */
function plain(text: string): string {
    return text.replace(/[\\`*_{}[\]()#+\-.!|<>$~]/g, '\\$&');
}

/** The icon of a type of tool, in 'resources'; tools in general where it has none. */
function toolIcon(type: string): vscode.ThemeIcon | { light: vscode.Uri; dark: vscode.Uri } {
    if (!TOOL_KINDS.some((kind) => kind.name === type)) {
        return new vscode.ThemeIcon('tools');
    }
    const file = (theme: string) =>
        vscode.Uri.file(path.join(__filename, '..', '..', 'resources', theme, `tool-${type}.svg`));
    return { light: file('light'), dark: file('dark') };
}

/** How many quotes there are in a shop, and how many of them are still to come. */
export interface QuoteCount {
    quotes: number;
    toCome: number;
}

/** The quotes of a shop, counted: those that have run out are not among them. */
export function countQuotes(shop: string, stateDir: string): QuoteCount {
    const quotes = loadQuotes(shop, stateDir);
    return { quotes: quotes.length, toCome: quotes.filter((quote) => UNFINISHED.has(quote.status)).length };
}

/** One shop. */
export class ShopRow extends vscode.TreeItem {
    constructor(
        public readonly shop: Shop,
        public readonly inUse: boolean,
        public readonly held: QuoteCount = { quotes: 0, toCome: 0 },
    ) {
        super(shop.name, inUse ? vscode.TreeItemCollapsibleState.Expanded : vscode.TreeItemCollapsibleState.Collapsed);
        this.id = `shop:${shop.alias}`;
        this.description = [
            // First, so that a long alias in a narrow side bar does not hide it.
            ...(inUse ? ['in use'] : []),
            ...(shop.name === shop.alias ? [] : [shop.alias]),
        ].join(' · ');
        this.iconPath = inUse
            ? new vscode.ThemeIcon('pass-filled', new vscode.ThemeColor('charts.green'))
            : new vscode.ThemeIcon('home');
        // What the menus compare (see 'package.json').
        this.contextValue = ['shop', inUse ? 'inUse' : 'other', ...(shop.alias === DEFAULT_SHOP ? [] : ['named'])].join(
            ';',
        );
        const about = new vscode.MarkdownString(`**${plain(shop.name)}** — \`${shop.alias}\`\n\n`, true);
        if (shop.desc) {
            about.appendMarkdown(`${plain(shop.desc)}\n\n`);
        }
        const holds = [
            ...(shop.tools.length > 0 ? [`$(tools) ${count(shop.tools.length, 'tool')}`] : []),
            ...(held.quotes > 0 ? [`$(tag) ${count(held.quotes, 'quote')}`] : []),
            ...(shop.choices > 0 ? [`$(checklist) Build vs Buy choices for ${count(shop.choices, 'object')}`] : []),
        ];
        about.appendMarkdown(`${holds.join(' &nbsp; ') || 'Nothing is in it yet.'}\n\n`);
        if (inUse) {
            about.appendMarkdown('$(pass-filled) What you build in this workspace is made here.');
        }
        this.tooltip = about;
        this.accessibilityInformation = {
            label: `Shop ${shop.name}${inUse ? ', in use' : ''}`,
        };
    }
}

/** The tools of a shop, as the row they are under. */
export class ToolsRow extends vscode.TreeItem {
    constructor(public readonly shop: Shop) {
        super('Tools', vscode.TreeItemCollapsibleState.Expanded);
        this.id = `tools:${shop.alias}`;
        this.description = shop.tools.length > 0 ? `${shop.tools.length}` : '';
        this.iconPath = new vscode.ThemeIcon('tools');
        this.contextValue = 'tools';
        this.tooltip = 'What you make things with here';
        this.accessibilityInformation = {
            label: `Tools of ${shop.name}, ${shop.tools.length || 'none'}`,
        };
    }
}

/** The quotes of a shop: how many there are, and the way to the view they are shown in. */
export class QuotesRow extends vscode.TreeItem {
    constructor(
        public readonly shop: Shop,
        public readonly held: QuoteCount,
    ) {
        super('Quotes', vscode.TreeItemCollapsibleState.None);
        this.id = `quotes:${shop.alias}`;
        this.description = [
            ...(held.quotes > 0 ? [`${held.quotes}`] : []),
            ...(held.toCome > 0 ? [`${held.toCome} still to come`] : []),
        ].join(' · ');
        this.iconPath = new vscode.ThemeIcon('tag');
        this.contextValue = 'quotes';
        this.tooltip = 'What suppliers asked for the things you had quoted from this shop, kept until each runs out';
        this.command = { title: 'Show the Quotes', command: 'partcad.shops.showQuotes', arguments: [this] };
        this.accessibilityInformation = {
            label: `Quotes of ${shop.name}, ${held.quotes || 'none'}${
                held.toCome > 0 ? `, ${held.toCome} still to come` : ''
            }`,
        };
    }
}

/** One tool of a shop. */
export class ToolRow extends vscode.TreeItem {
    constructor(
        public readonly shop: Shop,
        public readonly tool: ShopTool,
    ) {
        const { pkg, name } = splitObject(tool.object);
        super(name, vscode.TreeItemCollapsibleState.None);
        const kind = toolKind(tool.type);
        this.id = `tool:${shop.alias}:${tool.object}`;
        this.description = `${kind.label} · ${pkg}`;
        this.iconPath = toolIcon(tool.type);
        this.contextValue = `tool;${tool.default ? 'default' : 'other'}`;
        // For the star of a default (see 'provideFileDecoration'); the icon and the label are what is above.
        this.resourceUri = vscode.Uri.from({
            scheme: ROW_SCHEME,
            path: `/${shop.alias}/${tool.type}`,
            query: tool.default ? 'default' : '',
            fragment: tool.object,
        });
        const about = new vscode.MarkdownString(`**${plain(name)}** — ${kind.label}\n\n\`${tool.object}\`\n\n`, true);
        about.appendMarkdown(
            tool.default
                ? `$(star-full) The default ${kind.label} of this shop: ${kind.use}.`
                : `$(star-empty) Not the default ${kind.label} of this shop.`,
        );
        this.tooltip = about;
        this.command = { title: 'Show in the Digital Thread', command: 'partcad.shops.showTool', arguments: [this] };
        this.accessibilityInformation = {
            label: `${kind.label} ${name}${tool.default ? `, the default ${kind.label}` : ''}`,
        };
    }
}

/** A row that says what to do next, and does it when it is clicked. */
export class HintRow extends vscode.TreeItem {
    constructor(
        label: string,
        icon: vscode.ThemeIcon,
        command: vscode.Command,
        id: string,
        public readonly shop?: Shop,
    ) {
        super(label, vscode.TreeItemCollapsibleState.None);
        this.id = id;
        this.iconPath = icon;
        this.command = command;
        this.contextValue = 'hint';
    }
}

export type Row = ShopRow | ToolsRow | QuotesRow | ToolRow | HintRow;

/** Whether a row is a shop or something in one, which is then the shop a command on it is about. */
function isInShop(row: unknown): row is ShopRow | ToolsRow | QuotesRow | ToolRow {
    return row instanceof ShopRow || row instanceof ToolsRow || row instanceof QuotesRow || row instanceof ToolRow;
}

/** The tools of a shop in the order they are listed: by type, the default of each first. */
export function listedTools(tools: readonly ShopTool[]): ShopTool[] {
    const order = (tool: ShopTool) => {
        const at = TOOL_KINDS.findIndex((kind) => kind.name === tool.type);
        return at < 0 ? TOOL_KINDS.length : at;
    };
    return [...tools].sort((a, b) => order(a) - order(b) || Number(b.default) - Number(a.default));
}

/** One line asked for, as one step of several: what was typed, or undefined when the question was dismissed. */
async function ask(options: {
    title: string;
    prompt: string;
    value?: string;
    placeholder?: string;
    step?: number;
    totalSteps?: number;
    problem?: (value: string) => string | undefined;
}): Promise<string | undefined> {
    const input = vscode.window.createInputBox();
    input.title = options.title;
    input.prompt = options.prompt;
    input.value = options.value ?? '';
    input.placeholder = options.placeholder;
    input.step = options.step;
    input.totalSteps = options.totalSteps;
    input.ignoreFocusOut = true;
    try {
        return await new Promise<string | undefined>((resolve) => {
            // Said while typing, except of a box nobody has typed in yet.
            input.onDidChangeValue((value) => {
                input.validationMessage = value ? options.problem?.(value) : undefined;
            });
            input.onDidAccept(() => {
                const problem = options.problem?.(input.value);
                if (problem) {
                    input.validationMessage = problem;
                } else {
                    resolve(input.value.trim());
                }
            });
            input.onDidHide(() => resolve(undefined));
            input.show();
        });
    } finally {
        input.dispose();
    }
}

interface ToolChoice extends vscode.QuickPickItem {
    /** What is chosen: an object's full name, or what was typed for one. */
    object?: string;
}

/** What the view needs of the ones around it. */
export interface ShopsHost {
    /** What is made, and with what, may be another answer now: the shop in use is another one, or its tools are. */
    shopChanged(): void;
    /** Select an object in the Explorer, and return its row; undefined where it lists no such object. */
    reveal(kind: string, pkg: string, name: string): Promise<RevealedRow | undefined>;
    /** Open the Quotes view on a shop. */
    showQuotes(shop: string): void;
    /** The quotes a shop keeps are others now, or the shop itself is called something else. */
    quotesChanged(): void;
}

/** The view, and everything done from it. */
export class PartcadShops implements vscode.TreeDataProvider<Row>, vscode.FileDecorationProvider, vscode.Disposable {
    public static readonly viewType = 'partcadShops';

    private readonly changed = new vscode.EventEmitter<Row | undefined>();
    readonly onDidChangeTreeData = this.changed.event;
    private readonly badges = new vscode.EventEmitter<undefined>();
    readonly onDidChangeFileDecorations = this.badges.event;

    private view: vscode.TreeView<Row> | undefined;
    private stateDir: string | undefined;
    private watched: string | undefined;
    private watcher: vscode.Disposable | undefined;
    private pending: NodeJS.Timeout | undefined;
    /** Whether what is about to be shown again is the shop in use. */
    private worked = false;
    /** What was last said to be wrong with the shop PartCAD's own configuration names. */
    private said: string | undefined;
    private readonly subscriptions: vscode.Disposable[] = [];

    constructor(
        private readonly serverId: string,
        private readonly host: ShopsHost,
    ) {
        this.readSetting();
    }

    register(context: vscode.ExtensionContext): void {
        const command = (name: string, run: (row?: any) => Promise<void> | void) =>
            vscode.commands.registerCommand(`partcad.shops.${name}`, async (row?: unknown) => {
                try {
                    await run(row);
                } catch (error) {
                    traceError(`PartCAD: My Shops, ${name}: ${error}`);
                    void vscode.window.showErrorMessage(error instanceof Error ? error.message : `${error}`);
                }
            });
        this.view = vscode.window.createTreeView(PartcadShops.viewType, {
            treeDataProvider: this,
            showCollapseAll: false,
        });
        this.subscriptions.push(
            this.view,
            this.view.onDidChangeVisibility((event) => event.visible && this.refresh()),
            vscode.window.registerFileDecorationProvider(this),
            // The directory is the backend's to say, which it does some time after this window opened.
            onStateDirChanged(() => this.reread()),
            vscode.workspace.onDidChangeConfiguration((event) => {
                if (event.affectsConfiguration(`${this.serverId}.shop`)) {
                    this.readSetting();
                }
            }),
            command('refresh', () => this.reread()),
            command('new', () => this.newShop()),
            command('select', () => this.select()),
            command('use', (row) => this.use(row)),
            command('rename', (row) => this.rename(row)),
            command('describe', (row) => this.describe(row)),
            command('changeAlias', (row) => this.realias(row)),
            command('remove', (row) => this.remove(row)),
            command('addTool', (row) => this.addTool(row)),
            command('makeDefault', (row) => this.setDefault(row, true)),
            command('clearDefault', (row) => this.setDefault(row, false)),
            command('showTool', (row) => this.showTool(row)),
            command('showQuotes', (row) => this.showQuotes(row)),
            command('copyToolPath', (row) => this.copyPath(row)),
            command('removeTool', (row) => this.removeTool(row)),
            command('addObject', (item) => this.addObject(item)),
        );
        context.subscriptions.push(this);
        this.reread();
    }

    dispose(): void {
        clearTimeout(this.pending);
        this.watcher?.dispose();
        vscode.Disposable.from(...this.subscriptions, this.changed, this.badges).dispose();
    }

    // ---- What is shown ----------------------------------------------------

    /** The shop the settings name, handed on to everything that reads a shop. */
    private readSetting(): void {
        const stated = getShopFromSetting(this.serverId);
        // An alias no shop can have is a path nobody meant: it is said, and not followed.
        const problem = stated === undefined ? undefined : aliasProblem(stated);
        if (problem) {
            void vscode.window.showWarningMessage(`The setting "${this.serverId}.shop": ${problem}`);
        }
        chooseShop(problem ? undefined : stated);
    }

    /** Read everything again: another directory, another shop, or the user asked. */
    private reread(): void {
        void resolvedStateDir().then(({ path: directory, shopProblem }) => {
            if (
                shopProblem !== undefined &&
                shopProblem !== this.said &&
                getShopFromSetting(this.serverId) === undefined
            ) {
                // PartCAD's own option, which its commands refuse: said once, as this extension's setting is.
                void vscode.window.showWarningMessage(shopProblem);
            }
            this.said = shopProblem;
            this.stateDir = directory;
            this.watch(shopsRoot(directory));
            this.refresh();
            this.host.shopChanged();
        });
    }

    private refresh(): void {
        this.changed.fire(undefined);
        this.badges.fire(undefined);
        this.host.quotesChanged();
        if (this.view !== undefined && this.stateDir !== undefined) {
            this.view.description = shopName(currentShop(), this.stateDir);
        }
    }

    /** Follow what other windows, and `pc manuf shops` and `pc manuf tools` in any terminal, do to the shops. */
    private watch(root: string): void {
        if (this.watched === root) {
            return;
        }
        this.watcher?.dispose();
        this.watched = root;
        const watcher = vscode.workspace.createFileSystemWatcher(
            new vscode.RelativePattern(vscode.Uri.file(root), '**'),
        );
        const seen = (uri: vscode.Uri) => this.seen(uri.fsPath);
        this.watcher = vscode.Disposable.from(
            watcher,
            watcher.onDidCreate(seen),
            watcher.onDidChange(seen),
            watcher.onDidDelete(seen),
        );
    }

    /** A file of a shop is another one now, or gone. */
    private seen(file: string): void {
        const [alias, ...within] = path.relative(this.watched ?? '', file).split(path.sep);
        // A shop's own directory, or one of the files in it that are shown.
        const itself = within.length === 0 || (within.length === 1 && SHOWN_FILES.test(within[0]));
        if (!itself && !QUOTE_FILES.test(within.join('/'))) {
            return;
        }
        clearTimeout(this.pending);
        // A quote changes nothing about how a thing is made here.
        this.worked ||= itself && alias === currentShop();
        this.pending = setTimeout(() => {
            this.refresh();
            if (this.worked) {
                this.worked = false;
                this.host.shopChanged();
            }
        }, 200);
    }

    getTreeItem(row: Row): vscode.TreeItem {
        return row;
    }

    getParent(row: Row): Row | undefined {
        if (row instanceof ShopRow || row.shop === undefined) {
            return undefined;
        }
        return row instanceof ToolRow || row instanceof HintRow ? new ToolsRow(row.shop) : this.shopRow(row.shop);
    }

    private shopRow(shop: Shop): ShopRow {
        return new ShopRow(
            shop,
            shop.alias === currentShop(),
            this.stateDir === undefined ? undefined : countQuotes(shop.alias, this.stateDir),
        );
    }

    async getChildren(row?: Row): Promise<Row[]> {
        // Waits for the backend that is starting, with the view's own progress bar on meanwhile.
        const stateDir = (await resolvedStateDir()).path;
        this.stateDir = stateDir;
        const inUse = currentShop();
        if (row === undefined) {
            const aliases = shopAliases(stateDir);
            const rows: Row[] = aliases.map((alias) => this.shopRow(readShop(alias, stateDir)));
            if (!aliases.includes(inUse)) {
                // Settings travel with a repository, and shops do not.
                rows.unshift(
                    new HintRow(
                        `This workspace uses the shop '${inUse}', which is not on this computer`,
                        new vscode.ThemeIcon('warning', new vscode.ThemeColor('problemsWarningIcon.foreground')),
                        { title: 'Choose another', command: 'partcad.shops.select' },
                        'hint:missing',
                    ),
                );
            }
            return rows;
        }
        if (row instanceof ShopRow) {
            return [new ToolsRow(row.shop), new QuotesRow(row.shop, row.held)];
        }
        if (row instanceof ToolsRow) {
            const { shop } = row;
            if (shop.tools.length === 0) {
                return [
                    new HintRow(
                        'Add the tools you have here…',
                        new vscode.ThemeIcon('add'),
                        { title: 'Add a tool', command: 'partcad.shops.addTool', arguments: [row] },
                        `hint:${shop.alias}`,
                        shop,
                    ),
                ];
            }
            return listedTools(shop.tools).map((tool) => new ToolRow(shop, tool));
        }
        return [];
    }

    provideFileDecoration(uri: vscode.Uri): vscode.FileDecoration | undefined {
        if (uri.scheme !== ROW_SCHEME || uri.query !== 'default') {
            return undefined;
        }
        const label = toolKind(uri.path.split('/')[2] ?? '').label;
        return new vscode.FileDecoration('★', `The default ${label} of this shop`);
    }

    // ---- What is done -----------------------------------------------------

    private async directory(): Promise<string> {
        this.stateDir = (await resolvedStateDir()).path;
        return this.stateDir;
    }

    /**
     * The shop a command is about: the row it was run on, or the one picked.
     *
     * With the directory it is in, which is where whatever is done to it goes:
     * the one in use can be another by the time a question about it is answered.
     */
    private async shopOf(
        row: unknown,
        title: string,
        but?: (shop: Shop) => boolean,
    ): Promise<{ shop?: Shop; stateDir: string }> {
        const stateDir = await this.directory();
        if (isInShop(row)) {
            return { shop: readShop(row.shop.alias, stateDir), stateDir };
        }
        const inUse = currentShop();
        const shops = shopAliases(stateDir)
            .map((alias) => readShop(alias, stateDir))
            .filter((shop) => !but?.(shop));
        if (shops.length === 0) {
            void vscode.window.showInformationMessage('There is only the default shop.');
            return { stateDir };
        }
        const picked = await vscode.window.showQuickPick(
            shops.map((shop) => ({
                label: `$(${shop.alias === inUse ? 'pass-filled' : 'home'}) ${shop.name}`,
                description: [shop.alias, ...(shop.alias === inUse ? ['in use'] : [])].join(' · '),
                detail: shop.desc,
                shop,
            })),
            { title, placeHolder: 'Which shop?', matchOnDescription: true, matchOnDetail: true },
        );
        return { shop: picked?.shop, stateDir };
    }

    /** The tool a command is about, and the shop it is in, with the directory that is in. */
    private async toolOf(
        row: unknown,
        title: string,
        only?: (tool: ShopTool) => boolean,
    ): Promise<{ shop: Shop; tool: ShopTool; stateDir: string } | undefined> {
        const stateDir = await this.directory();
        if (row instanceof ToolRow) {
            return { shop: row.shop, tool: row.tool, stateDir };
        }
        const shop = readShop(currentShop(), stateDir);
        const tools = listedTools(shop.tools).filter((tool) => only?.(tool) ?? true);
        if (tools.length === 0) {
            void vscode.window.showInformationMessage(`There is no such tool in ${shop.name}.`);
            return undefined;
        }
        const picked = await vscode.window.showQuickPick(
            tools.map((tool) => ({
                label: splitObject(tool.object).name,
                description: `${toolKind(tool.type).label}${tool.default ? ' ★' : ''}`,
                detail: tool.object,
                iconPath: toolIcon(tool.type),
                tool,
            })),
            { title: `${title} — ${shop.name}`, placeHolder: 'Which tool?', matchOnDetail: true },
        );
        return picked && { shop, tool: picked.tool, stateDir };
    }

    private async newShop(): Promise<void> {
        const stateDir = await this.directory();
        const title = 'New Shop';
        const name = await ask({
            title,
            step: 1,
            totalSteps: 2,
            prompt: 'What do you call it?',
            placeholder: 'The lab downstairs',
            problem: nameProblem,
        });
        if (name === undefined) {
            return;
        }
        const chosen = await ask({
            title,
            step: 2,
            totalSteps: 2,
            prompt: 'Its alias: what commands, settings and folders refer to it by.',
            value: freeAliasFor(name, stateDir),
            placeholder: 'lab',
            problem: (value) => aliasTaken(value.trim(), stateDir),
        });
        if (chosen === undefined) {
            return;
        }
        addShop(chosen, { name }, stateDir);
        this.refresh();
        await this.reveal(chosen);
        const next = await vscode.window.showInformationMessage(
            `The shop '${name}' is ready.`,
            'Use in This Workspace',
            'Add a Tool',
        );
        if (next === 'Add a Tool') {
            await this.addTool(new ShopRow(readShop(chosen, stateDir), false));
        } else if (next !== undefined) {
            await this.useAlias(chosen);
        }
    }

    /** Put a shop in sight, unfolded: with the tool `object` in it, or whatever is first under it. */
    private async reveal(alias: string, object?: string): Promise<void> {
        const row = new ShopRow(readShop(alias, await this.directory()), alias === currentShop());
        try {
            await this.view?.reveal(row, { select: object === undefined, focus: false, expand: true });
            const within = await this.getChildren(new ToolsRow(row.shop));
            const under = within.find((one) => one instanceof ToolRow && one.tool.object === object) ?? within[0];
            await this.view?.reveal(under, { select: object !== undefined, focus: false });
        } catch (error) {
            traceError(`PartCAD: My Shops could not reveal '${alias}': ${error}`);
        }
    }

    private async select(): Promise<void> {
        const { shop } = await this.shopOf(undefined, 'Use a Shop in This Workspace');
        if (shop !== undefined) {
            await this.useAlias(shop.alias);
        }
    }

    private async use(row: unknown): Promise<void> {
        const { shop } = await this.shopOf(row, 'Use a Shop in This Workspace');
        if (shop !== undefined) {
            await this.useAlias(shop.alias);
        }
    }

    /** Work in a shop from now on, in this workspace; in every window, where no folder is open to keep it in. */
    private async useAlias(alias: string): Promise<void> {
        const folders = vscode.workspace.workspaceFolders ?? [];
        await vscode.workspace
            .getConfiguration(this.serverId)
            .update(
                'shop',
                alias,
                folders.length > 0 ? vscode.ConfigurationTarget.Workspace : vscode.ConfigurationTarget.Global,
            );
        this.readSetting();
    }

    private async rename(row: unknown): Promise<void> {
        const { shop, stateDir } = await this.shopOf(row, 'Rename a Shop');
        const name =
            shop &&
            (await ask({
                title: `Rename '${shop.name}'`,
                prompt: 'What is shown. Its alias stays.',
                value: shop.name,
                problem: nameProblem,
            }));
        if (shop && name) {
            describeShop(shop.alias, { name }, stateDir);
            this.refresh();
        }
    }

    private async describe(row: unknown): Promise<void> {
        const { shop, stateDir } = await this.shopOf(row, 'Describe a Shop');
        const desc =
            shop &&
            (await ask({
                title: `Describe '${shop.name}'`,
                prompt: 'What it is, or where. Leave it empty to say nothing.',
                value: shop.desc ?? '',
                placeholder: 'Two printers and a laser cutter, behind the house',
            }));
        if (shop && desc !== undefined) {
            describeShop(shop.alias, { desc }, stateDir);
            this.refresh();
        }
    }

    private async realias(row: unknown): Promise<void> {
        const { shop, stateDir } = await this.shopOf(
            row,
            'Change the Alias of a Shop',
            (one) => one.alias === DEFAULT_SHOP,
        );
        const alias =
            shop &&
            (await ask({
                title: `Change the Alias of '${shop.name}'`,
                prompt: 'What commands, settings and folders refer to it by. Settings of other workspaces that name it are not changed.',
                value: shop.alias,
                problem: (value) => aliasTaken(value.trim(), stateDir, shop.alias),
            }));
        if (!shop || !alias || alias === shop.alias) {
            return;
        }
        const inUse = shop.alias === currentShop();
        changeAlias(shop.alias, alias, stateDir);
        if (inUse) {
            await this.useAlias(alias);
        }
        this.refresh();
    }

    private async remove(row: unknown): Promise<void> {
        const { shop, stateDir } = await this.shopOf(row, 'Remove a Shop', (one) => one.alias === DEFAULT_SHOP);
        if (!shop) {
            return;
        }
        const { quotes } = countQuotes(shop.alias, stateDir);
        const holds = [
            ...(shop.tools.length > 0 ? [`its list of ${count(shop.tools.length, 'tool')}`] : []),
            ...(shop.choices > 0 ? [`the Build vs Buy choices of ${count(shop.choices, 'object')}`] : []),
            ...(quotes > 0 ? [count(quotes, 'quote')] : []),
        ];
        const answer = await vscode.window.showWarningMessage(
            `Remove the shop '${shop.name}'?`,
            {
                modal: true,
                detail: holds.length > 0 ? `This removes ${listed(holds)}, for good.` : 'It is empty.',
            },
            'Remove',
        );
        if (answer !== 'Remove') {
            return;
        }
        const inUse = shop.alias === currentShop();
        removeShop(shop.alias, stateDir);
        if (inUse) {
            await this.useAlias(DEFAULT_SHOP);
        }
        this.refresh();
    }

    /** Choose among the tools there are, or name one by its path. */
    private async pickTool(shop: Shop): Promise<string | undefined> {
        const picker = vscode.window.createQuickPick<ToolChoice>();
        picker.title = `Add a Tool to ${shop.name}`;
        picker.placeholder = 'Choose a tool, or type the path of any part or assembly that is one: //package:name';
        picker.matchOnDescription = true;
        picker.matchOnDetail = true;
        picker.busy = true;
        let found: ToolChoice[] = [];
        let note: ToolChoice[] = [];
        const list = () => {
            const typed = picker.value.trim();
            const named: ToolChoice[] = /^(?:\/\/|[:\w./-]+:)\S*$/.test(typed)
                ? [{ label: `$(add) ${typed}`, description: 'by its path', object: typed, alwaysShow: true }]
                : [];
            picker.items = [...found, ...note, ...(found.some((tool) => tool.object === typed) ? [] : named)];
        };
        const kept = new Set(shop.tools.map((tool) => tool.object));
        void Promise.resolve(vscode.commands.executeCommand('partcad.toolFind')).then(
            (answer) => {
                const tools = ((answer as { tools?: FoundTool[] } | undefined)?.tools ?? []).filter(
                    (tool) => !kept.has(tool.object),
                );
                found = TOOL_KINDS.flatMap((kind) => {
                    const ofKind = tools.filter((tool) => tool.type === kind.name);
                    return ofKind.length === 0
                        ? []
                        : [
                              { label: kind.label, kind: vscode.QuickPickItemKind.Separator },
                              ...ofKind.map((tool) => ({
                                  label: splitObject(tool.object).name,
                                  description: splitObject(tool.object).pkg,
                                  detail: tool.desc.split('\n', 1)[0] || undefined,
                                  iconPath: toolIcon(tool.type),
                                  object: tool.object,
                              })),
                          ];
                });
                note = found.length > 0 ? [] : [{ label: 'No other tools are declared here', alwaysShow: true }];
                picker.busy = false;
                list();
            },
            (error) => {
                traceError(`PartCAD: could not list the tools there are: ${error}`);
                note = [{ label: '$(warning) PartCAD could not list the tools there are', alwaysShow: true }];
                picker.busy = false;
                list();
            },
        );
        try {
            return await new Promise<string | undefined>((resolve) => {
                picker.onDidChangeValue(list);
                picker.onDidAccept(() => {
                    const object = picker.selectedItems[0]?.object;
                    if (object) {
                        resolve(object);
                    }
                });
                picker.onDidHide(() => resolve(undefined));
                picker.show();
            });
        } finally {
            picker.dispose();
        }
    }

    private async addTool(row?: unknown): Promise<void> {
        const stateDir = await this.directory();
        const shop = readShop(isInShop(row) ? row.shop.alias : currentShop(), stateDir);
        const object = await this.pickTool(shop);
        if (object !== undefined) {
            await this.putObject(object, shop, stateDir);
        }
    }

    /** "Add to My Shop" on a part or an assembly of the Explorer that is a tool. */
    private async addObject(item: unknown): Promise<void> {
        const { pkg, name } = (item ?? {}) as { pkg?: string; name?: string };
        if (pkg && name) {
            const stateDir = await this.directory();
            await this.putObject(`${pkg}:${name}`, readShop(currentShop(), stateDir), stateDir);
        }
    }

    private async putObject(object: string, shop: Shop, stateDir: string): Promise<void> {
        // What it is is the object's to say, and the daemon's to read.
        const said = (await vscode.window.withProgress(
            { location: { viewId: PartcadShops.viewType } },
            async () => await vscode.commands.executeCommand('partcad.toolInfo', object),
        )) as { object: string; type: string; problem?: string | null } | null | undefined;
        if (!said?.object) {
            throw new Error(`PartCAD could not say what '${object}' is.`);
        }
        if (said.problem) {
            throw new Error(`${said.object}: ${said.problem}`);
        }
        const { name } = splitObject(said.object);
        const kind = toolKind(said.type);
        if (readShop(shop.alias, stateDir).tools.some((tool) => tool.object === said.object)) {
            void vscode.window.showInformationMessage(`'${name}' is in ${shop.name} already.`);
            return;
        }
        const isDefault = putTool(said.object, said.type, shop.alias, undefined, stateDir);
        this.refresh();
        await this.reveal(shop.alias, said.object);
        if (said.object.startsWith('//:')) {
            // '//' is whichever package is worked in, and a shop is read from all of them.
            void vscode.window.showWarningMessage(
                `'${name}' is in a package with no name of its own, so in another workspace this names a tool of that ` +
                    "one. To use it from others, state a 'name:' in its 'partcad.yaml' and add the tool again.",
            );
        }
        if (isDefault) {
            void vscode.window.showInformationMessage(`Added '${name}' to ${shop.name}, as its default ${kind.label}.`);
            return;
        }
        const answer = await vscode.window.showInformationMessage(
            `Added '${name}' to ${shop.name}, which has another default ${kind.label}.`,
            'Make It the Default',
        );
        if (answer !== undefined) {
            putTool(said.object, said.type, shop.alias, true, stateDir);
            this.refresh();
        }
    }

    private async setDefault(row: unknown, isDefault: boolean): Promise<void> {
        const title = isDefault ? 'Make a Tool the Default of Its Type' : 'Have No Default Tool of a Type';
        const found = await this.toolOf(row, title, (tool) => tool.default !== isDefault);
        if (found !== undefined) {
            putTool(found.tool.object, found.tool.type, found.shop.alias, isDefault, found.stateDir);
            this.refresh();
        }
    }

    private async removeTool(row: unknown): Promise<void> {
        const found = await this.toolOf(row, 'Remove a Tool');
        if (found === undefined) {
            return;
        }
        const { shop, tool, stateDir } = found;
        takeTool(tool.object, shop.alias, stateDir);
        this.refresh();
        // A list that names an object: putting it back is all there is to undoing this.
        const answer = await vscode.window.showInformationMessage(
            `Removed '${splitObject(tool.object).name}' from ${shop.name}.`,
            'Undo',
        );
        if (answer === 'Undo') {
            putTool(tool.object, tool.type, shop.alias, tool.default, stateDir);
            this.refresh();
        }
    }

    /** The Quotes view, of the shop it was asked for on, or of the one in use. */
    private async showQuotes(row: unknown): Promise<void> {
        await this.directory();
        this.host.showQuotes(isInShop(row) ? row.shop.alias : currentShop());
    }

    private async copyPath(row: unknown): Promise<void> {
        const found = await this.toolOf(row, 'Copy the Path of a Tool');
        if (found !== undefined) {
            await vscode.env.clipboard.writeText(found.tool.object);
        }
    }

    /** The object a tool is, in the Digital Thread, as a click on its row in the Explorer shows it. */
    private async showTool(row: unknown): Promise<void> {
        const found = await this.toolOf(row, 'Show a Tool');
        if (found === undefined) {
            return;
        }
        const said = (await vscode.window.withProgress(
            { location: { viewId: PartcadShops.viewType } },
            async () => await vscode.commands.executeCommand('partcad.toolInfo', found.tool.object),
        )) as { object: string; kind: string; desc?: string; declared?: string } | null | undefined;
        if (!said?.object) {
            throw new Error(`PartCAD could not find '${found.tool.object}'.`);
        }
        const { pkg, name } = splitObject(said.object);
        const listed = await this.host.reveal(said.kind, pkg, name);
        if (listed !== undefined) {
            showRow(listed, said.object);
            return;
        }
        // PartCAD's own tools, and those of packages this workspace does not depend on, are not in the tree.
        await vscode.commands.executeCommand(
            said.kind === 'assembly' ? 'partcad.inspectAssembly' : 'partcad.inspectPart',
            { name, pkg, kind: said.kind, config: { name, type: said.declared ?? '', desc: said.desc } },
            {},
            true,
        );
    }
}
