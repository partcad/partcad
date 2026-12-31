//
// PartCAD, 2024
//
// Author: Roman Kuzmenko
// Created: 2024-12-28
//
// Licensed under Apache License, Version 2.0.
//

import * as vscode from 'vscode';
import { PartcadBackend, restartBackend, setDefaultStateDir, standAside, terminalText } from './common/backend';
import { declare } from './common/declare';
import { setLoadedPackage } from './common/loadedPackage';
import { registerLogger, traceError, traceInfo, traceLog, traceVerbose } from './common/log/logging';
import {
    checkIfConfigurationChanged,
    getInstallOnOpenFromSetting,
    getPackagePathFromSetting,
    getReopenTerminalFromSetting,
    getPopupTerminalFromSetting,
} from './common/settings';
import { updateServiceBundle } from './common/provision';
import { registerMcpServers } from './common/mcp';
import { refreshToolsPath, warnIfShellIntegrationOff } from './common/terminalPath';
import { registerWorkspaceFolderVariable } from './common/workspaceFolderEnv';
import { activateWhenTrusted } from './common/trust';
import { loadServerDefaults } from './common/setup';
import { getLSClientTraceLevel } from './common/utilities';
import { createOutputChannel, isVirtualWorkspace, onDidChangeConfiguration, registerCommand } from './common/vscodeapi';

import { PartcadExplorer } from './PartcadExplorer';
import { PartcadShops } from './PartcadShops';
import { InspectOptions, Inspection } from './inspection';
import { PartcadContext } from './PartcadContext';
import { PartcadLint } from './PartcadLint';
import { registerSpellingDictionary } from './spelling';
import { registerWorkbenchRequests } from './workbenchRequest';
import { changeDataFolder, offerDataFolder } from './dataFolder';
import { PartcadViewer } from './viewer/PartcadViewer';
import { isFeedEvent } from './viewer/payloads';
import { activity } from './common/activity';
import { ActivityNotifications } from './common/activityNotifications';
import { PartcadViewerServer } from './viewer/PartcadViewerServer';
import { QuotesPanel } from './viewer/QuotesPanel';
import { ExplorerItemLike, collectIdeState } from './ideState';
import * as PartcadItem from './PartcadItem';
import { examples } from './examples';
import { convertObject } from './convertObject';
import { findIn } from './findIn';
import { OFFERED_TARGETS, asConvertible, isConvertKind, whyNotConvertible } from './conversions';
import { LocaleSetup } from './locale';
import { PART_TYPE_CHOICES, partTypeChoice, partTypeDescription, partTypeFilters } from './partTypes';
import { PartcadTerminals, setTerminalWriter, TERMINAL_PROFILE_ID, writeTerminal } from './terminal';
import { DoubleClicks, EXPLORER_CLICK, rowKey } from './explorerClicks';
import {
    ASSY_SELECTOR,
    AssyReferenceLinks,
    EDIT_OBJECT_SOURCE,
    LinkHost,
    OPEN_REFERENCE,
    ObjectLink,
    SHOW_OBJECT,
    PACKAGE_CONFIG_SELECTOR,
    PackageConfigLinks,
    ReferenceLink,
    SourceObject,
    followObjectLink,
    followReference,
    followSourceLink,
    goToDeclaration,
} from './packageConfigNavigation';
import { VIEW_IN_DIGITAL_THREAD, ThreadHost, chooseObject, viewInDigitalThread } from './viewInDigitalThread';
import * as utils from './utils';

let lsClient: PartcadBackend | undefined;
let partcadExplorer: PartcadExplorer | undefined;
let partcadExplorerView: vscode.TreeView<PartcadItem.PartcadItem | void>;
let partcadContext: PartcadContext | undefined;
let inspection: Inspection | undefined;
let partcadLint: PartcadLint | undefined;
let partcadViewer: PartcadViewer | undefined;
let partcadViewerServer: PartcadViewerServer | undefined;

let lastConfigPath: string | undefined = undefined;
let lastRoot: string | undefined = undefined;
let currentItemType: string = PartcadItem.ITEM_TYPE_NONE;
let currentItemName: string = '//';
let currentItemPackage: string = '//';
let currentItemParams: { [id: string]: string } = {};
let itemToSelectOnRestart: string | undefined = undefined;

/** The clicks on the Explorer's rows, for telling a double-click (see 'explorerClicks.ts'). */
const explorerClicks = new DoubleClicks();

/** What following a link in a 'partcad.yaml' or an ASSY file needs: the Explorer. */
const linkHost: LinkHost = {
    editing: () => partcadExplorer?.editing,
    packageOfConfig: async (file) => partcadExplorer?.packageOfConfig(file),
    packageOfFile: async (file) => partcadExplorer?.packageOfFile(file),
    reveal: async (kind, pkg, name) => partcadExplorer?.reveal(kind, pkg, name),
    configOf: (pkg) => partcadExplorer?.packageConfigPath(pkg),
    keepEditor: () => inspection?.keepEditor(),
};

/** What "View in Digital Thread" on an editor's title bar needs: the Explorer, and the panel. */
const threadHost: ThreadHost = {
    editing: linkHost.editing,
    packageOfConfig: linkHost.packageOfConfig,
    reveal: linkHost.reveal,
    objectsReadFrom: async (file) => (await partcadExplorer?.objectsReadFrom(file)) ?? [],
    choose: chooseObject,
    showPackage: (name) => partcadViewer?.showPackage(name),
};

/** Open the 'partcad.yaml' that declares an Explorer row, at its declaration. */
async function goToRowDeclaration(row: PartcadItem.PartcadItem | undefined): Promise<void> {
    if (row !== undefined) {
        // An inspection still on its way -- the first click of a double-click,
        // or a click just before "Go to Declaration" -- may yet open the
        // object's source over the declaration this opens.
        inspection?.keepEditor();
        await goToDeclaration(row, (pkg) => partcadExplorer?.packageConfigPath(pkg));
    }
}

/**
 * ``options``, saying how many times the editor had been claimed by now if
 * they do not say already: what an inspect command does first, before anything
 * it awaits (see `InspectOptions.claims`).
 */
function claimsNow(options: InspectOptions | undefined): InspectOptions {
    return { ...options, claims: options?.claims ?? inspection?.claimsSoFar() };
}

/**
 * Run one of the `partcad.add*Real` commands, asking before it replaces a declaration of the same name.
 *
 * The service refuses a name the package declares already, and says what has
 * it (see `common/declare.ts`); this turns that into a modal "Replace?" and
 * reports any other failure. False when nothing was declared, so the caller
 * neither opens the file as the new object nor reloads the package. `created`
 * is a file the caller has just written from a template for the object. When
 * the object was refused, or the user declined to replace one, it is left where
 * it is and the user is told so: by then the file is the user's, who may have
 * opened and saved it while the answer was on screen, and no check before a
 * delete can rule out a save landing between the two.
 */
async function declareObject(
    command: string,
    args: { [key: string]: unknown },
    created?: vscode.Uri,
): Promise<boolean> {
    const declared = await declare(
        (replace) => Promise.resolve(vscode.commands.executeCommand(command, { ...args, replace })),
        {
            confirmReplace: async (message) =>
                (await vscode.window.showWarningMessage(
                    message.replace(/: say '--replace' to replace it$/, '.'),
                    {
                        modal: true,
                        detail: 'Replacing it changes what its name means for everything that uses it.',
                    },
                    'Replace',
                )) === 'Replace',
            reportFailure: async (message) => activity.error(message),
        },
    );
    // Said only where nothing was added: a request that got no answer may have
    // declared the object, whose file it then is.
    if (declared === 'refused' && created) {
        activity.info(
            `${vscode.workspace.asRelativePath(created)} was written from a template for the object that ` +
                'was not added. It is left where it is: rename it and add it again, or delete it.',
        );
    }
    return declared === 'declared';
}

// Which packages this workspace has already had installed, keyed by the config
// file the install ran against, so that opening the same directory again is not
// another download. Stored in the workspace state: "a new workspace directory"
// has to survive a window reload, and a workspace whose `partcad.packagePath`
// now points somewhere else is a package that has not been installed yet.
const INSTALLED_PACKAGES_KEY = 'partcad.installedPackages';

/**
 * Download the package's dependencies the first time this workspace is opened.
 *
 * The PartCAD counterpart of `npm install`: it fetches every imported package
 * and prepares every sketch, part and assembly, so the first build is not also
 * the first download. It runs against the package `partcad.packagePath` points
 * at, because that is the one the service just loaded.
 */
async function installPackageOnOpen(
    context: vscode.ExtensionContext,
    serverId: string,
    configPath: string,
): Promise<void> {
    // The setting is resource-scoped, so a multi-root workspace can set it per
    // package: read it against the package this call is about.
    if (getInstallOnOpenFromSetting(serverId, vscode.Uri.file(configPath)) !== 'true') {
        return;
    }
    const installed = context.workspaceState.get<string[]>(INSTALLED_PACKAGES_KEY, []);
    if (installed.includes(configPath)) {
        return;
    }
    // Only a completed install counts: an interrupted one has to run again the
    // next time this workspace is opened.
    await vscode.commands.executeCommand('partcad.installPackage');
    await context.workspaceState.update(INSTALLED_PACKAGES_KEY, [...installed, configPath]);
}

/**
 * What `activate` hands a test run, and nothing else: the extension's
 * `exports` there (see `src/test/suite/standIn.ts`).
 */
export interface TestingApi {
    standAside(name: string): vscode.Disposable;
}

export async function activate(context: vscode.ExtensionContext): Promise<TestingApi | undefined> {
    // A list of words for Code Spell Checker, where it is installed: data, not
    // code, so there is nothing about it that waits for trust.
    registerSpellingDictionary(context);
    // `pc ide workspace <folder>` asks for the PartCAD workbench. Before trust, and
    // deliberately: in Restricted Mode the workbench is where the Explorer asks
    // for it, and showing a view container runs nothing of the workspace's.
    registerWorkbenchRequests(context);
    // In Restricted Mode the extension stays visible and inert: the Explorer
    // asks for trust (a `viewsWelcome` on `!isWorkspaceTrusted`) and everything
    // below runs once it is granted. See `common/trust.ts`.
    await activateWhenTrusted(context, activateTrusted);
    return context.extensionMode === vscode.ExtensionMode.Test ? { standAside } : undefined;
}

async function activateTrusted(context: vscode.ExtensionContext): Promise<void> {
    await vscode.commands.executeCommand('setContext', 'partcad.activated', false);
    await vscode.commands.executeCommand('setContext', 'partcad.failed', false);
    // Not yet known to be missing: `restartBackend` decides, and until it has,
    // the Explorer should say the extension is starting rather than that there
    // is nothing to start.
    await vscode.commands.executeCommand('setContext', 'partcad.serviceMissing', false);

    // This is required to get server name and module. This should be
    // the first thing that we do in this extension.
    const serverInfo = loadServerDefaults();
    const serverName = serverInfo.name;
    const serverId = serverInfo.module;

    // The `PartCAD` terminal views. Nothing is opened until there is output to
    // show; see `PartcadTerminals` for when one is opened and reopened.
    const partcadTerminals = new PartcadTerminals({
        reopen: () => getReopenTerminalFromSetting(serverId) === 'true',
        popup: () => getPopupTerminalFromSetting(serverId) === 'true',
        iconPath: vscode.Uri.joinPath(context.extensionUri, 'resources', 'logo.svg'),
        state: context.globalState,
    });
    context.subscriptions.push(
        partcadTerminals,
        registerCommand('partcad.showTerminal', () => partcadTerminals.show()),
        vscode.window.registerTerminalProfileProvider(TERMINAL_PROFILE_ID, partcadTerminals),
    );
    const showInTerminal = (text: string) => partcadTerminals.write(text);
    // Before `runServer()` below, so that code with no access to the views --
    // `restartBackend`, which reports a backend that never started -- has
    // somewhere to say so.
    setTerminalWriter((text, alert) => partcadTerminals.write(text, alert));
    context.subscriptions.push({ dispose: () => setTerminalWriter(undefined) });

    // Setup logging
    const outputChannel = createOutputChannel(serverName);
    context.subscriptions.push(outputChannel, registerLogger(outputChannel));

    const changeLogLevel = async (c: vscode.LogLevel, g: vscode.LogLevel) => {
        const level = getLSClientTraceLevel(c, g);
        await lsClient?.setTrace(level);
    };

    context.subscriptions.push(
        outputChannel.onDidChangeLogLevel(async (e) => {
            await changeLogLevel(e, vscode.env.logLevel);
        }),
        vscode.env.onDidChangeLogLevel(async (e) => {
            await changeLogLevel(outputChannel.logLevel, e);
        }),
    );

    // The command line tools on the PATH of this window's terminals. Done here,
    // before any backend has started: for the service backend the directory is
    // whatever is already installed, and a user who opened a terminal first
    // should not have to wait for a language server to get `pc`.
    refreshToolsPath(context, serverId);
    // And which folder each terminal's window has open, for `pc init` to write
    // the agents' configuration into (see `common/workspaceFolderEnv.ts`).
    registerWorkspaceFolderVariable(context);
    // And `pc mcp` for the editor's own agent, naming that same `pc`; refreshed
    // wherever the PATH is, because it goes stale for the same reasons.
    const mcpServers = registerMcpServers(context, serverId);
    // A terminal opened with shell integration off gets the tools only at
    // process creation, where its rc files can put another `pc` ahead of them.
    context.subscriptions.push(
        vscode.window.onDidOpenTerminal((terminal) => warnIfShellIntegrationOff(terminal, serverId)),
    );

    // Where the user is: the first-run question, and the form that answers
    // it whenever the user asks for it (see `locale.ts`).
    const localeSetup = new LocaleSetup(context, serverId, outputChannel);
    context.subscriptions.push(localeSetup);

    // Log Server information
    traceLog(`Name: ${serverInfo.name}`);
    traceLog(`Module: ${serverInfo.module}`);
    traceVerbose(`Full Server Info: ${JSON.stringify(serverInfo)}`);

    // ASSY files and `partcad.yaml` are checked through the backend; the checker
    // is created here so the documents already open when the window came up get
    // checked as soon as the backend registers `partcad.lintFile`. The Explorer
    // is handed over as a getter rather than a value: it does not exist yet, and
    // what the checker wants from it - which ASSY files the packages declare as
    // scenes - only arrives once a package has loaded.
    partcadLint = new PartcadLint(() => partcadExplorer);
    context.subscriptions.push(partcadLint);

    const handleRestartServer = async (
        serverId: string,
        serverName: string,
        outputChannel: vscode.LogOutputChannel,
    ) => {
        // Whatever the backend being replaced was doing is no longer known.
        activity.resetDaemon();
        lsClient = await restartBackend(serverId, serverName, outputChannel, context, lsClient).then(
            undefined,
            (err) => {
                console.log('handleRestartServer: ');
                console.log(err);
                return undefined;
            },
        );
        // Once per installation, where nothing chose where PartCAD's data goes
        // (see 'dataFolder.ts'). Not awaited: it waits for an answer.
        void offerDataFolder(context, serverId, () => changeFolder());
        if (lsClient !== undefined) {
            // This backend, not whichever `lsClient` is by the time an event
            // arrives: an event from a backend that has since been replaced is
            // about a connection nobody is using any more.
            const client = lsClient;
            const lost = client.onUnexpectedClose?.(() => void reconnect('went away', client));
            if (lost) {
                context.subscriptions.push(lost);
            }
            await vscode.commands.executeCommand('setContext', 'partcad.activated', false);
            await vscode.commands.executeCommand('setContext', 'partcad.installed', false);
            await vscode.commands.executeCommand('setContext', 'partcad.beingInstalled', false);
            await vscode.commands.executeCommand('setContext', 'partcad.itemsReceived', false);
            await vscode.commands.executeCommand('setContext', 'partcad.failed', false);
            await vscode.commands.executeCommand('setContext', 'partcad.packageLoaded', false);
            await vscode.commands.executeCommand('setContext', 'partcad.beingLoaded', true);

            partcadLint?.refresh();

            context.subscriptions.push(
                lsClient.onNotification('?/partcad/installed', async () => {
                    await vscode.commands.executeCommand('setContext', 'partcad.installed', true);
                    await vscode.commands.executeCommand('setContext', 'partcad.beingInstalled', false);
                    await vscode.commands.executeCommand('partcad.activate');
                    await vscode.commands.executeCommand('setContext', 'partcad.needsUpdate', false);
                    // The Python backend cannot check anything until PartCAD is
                    // installed into the interpreter; now it can.
                    partcadLint?.refresh();
                }),
                lsClient.onNotification('?/partcad/installFailed', async () => {
                    await vscode.commands.executeCommand('setContext', 'partcad.installed', false);
                    await vscode.commands.executeCommand('setContext', 'partcad.beingInstalled', false);
                    await vscode.commands.executeCommand('partcad.activate');
                }),
                lsClient.onNotification('?/partcad/loaded', async () => {
                    await vscode.commands.executeCommand('setContext', 'partcad.installed', true);
                    await vscode.commands.executeCommand('setContext', 'partcad.beingLoaded', true);
                    await vscode.commands.executeCommand('setContext', 'partcad.packageContentsBeingLoaded', true);
                    await vscode.commands.executeCommand('setContext', 'partcad.loaded', true);

                    const packagePath = getPackagePathFromSetting(serverId);
                    if (
                        packagePath &&
                        vscode.workspace.workspaceFolders &&
                        vscode.workspace.workspaceFolders.length === 1
                    ) {
                        const path = utils.joinPath(vscode.workspace.workspaceFolders[0].uri, packagePath).fsPath;
                        await vscode.commands.executeCommand('partcad.loadPackage', path);
                    } else {
                        await vscode.commands.executeCommand('partcad.loadPackage');
                    }
                }),
                lsClient.onNotification('?/partcad/packageLoaded', async ({ configPath, root }) => {
                    lastConfigPath = configPath;
                    setLoadedPackage(configPath);
                    lastRoot = root;

                    await vscode.commands.executeCommand('setContext', 'partcad.activated', true);
                    await vscode.commands.executeCommand('setContext', 'partcad.installed', true);
                    await vscode.commands.executeCommand('setContext', 'partcad.packageLoaded', true);
                    await vscode.commands.executeCommand('setContext', 'partcad.beingLoaded', false);
                    await vscode.commands.executeCommand('partcad.getStats');

                    if (itemToSelectOnRestart !== undefined) {
                        await vscode.commands.executeCommand('partcad.inspectFile', itemToSelectOnRestart);
                    } else if (vscode.workspace.workspaceFolders && vscode.workspace.workspaceFolders.length > 0) {
                        const uri = vscode.Uri.file(configPath);

                        try {
                            // Check if the file exists (trigger an exception otherwise).
                            vscode.workspace.fs.stat(uri);

                            // // See if the package file is already opened
                            // let packageIsOpened = false;
                            // for (var fileName in vscode.workspace.textDocuments.map((doc) => doc.fileName)) {
                            //     if (fileName.endsWith('partcad.yaml')) {
                            //         packageIsOpened = true;
                            //     }
                            // }

                            // if (!packageIsOpened) {
                            if (vscode.workspace.textDocuments.length === 0) {
                                await vscode.commands.executeCommand(
                                    'vscode.openWith',
                                    uri,
                                    'default',
                                    vscode.ViewColumn.One,
                                );
                            }
                        } catch (_error) {
                            // The package file doesn't exist.
                            // Do not do anything.
                            // Expect the user to follow instructions in the Explorer view.
                        }
                    }

                    partcadExplorer?.setRoot(root, configPath);
                    // The workspace's own package again, whatever the tree was
                    // listing in its place (see 'partcad.openInExplorer').
                    await vscode.commands.executeCommand('setContext', 'partcad.explorerAway', false);

                    await installPackageOnOpen(context, serverId, configPath);
                }),
                lsClient.onNotification('?/partcad/activateFailed', async () => {
                    await vscode.commands.executeCommand('setContext', 'partcad.packageLoaded', false);
                    await vscode.commands.executeCommand('setContext', 'partcad.beingLoaded', false);
                    await vscode.commands.executeCommand('setContext', 'partcad.packageContentsBeingLoaded', false);
                    await vscode.commands.executeCommand('setContext', 'partcad.failed', true);
                }),
                lsClient.onNotification('?/partcad/packageLoadFailed', async () => {
                    setLoadedPackage(undefined);
                    await vscode.commands.executeCommand('setContext', 'partcad.packageLoaded', false);
                    await vscode.commands.executeCommand('setContext', 'partcad.beingLoaded', false);
                    await vscode.commands.executeCommand('setContext', 'partcad.packageContentsBeingLoaded', false);
                    // vscode.commands.executeCommand('partcad.getStats');
                }),
                lsClient.onNotification('?/partcad/needsUpdate', async () => {
                    await vscode.commands.executeCommand('setContext', 'partcad.packageLoaded', false);
                    await vscode.commands.executeCommand('setContext', 'partcad.beingLoaded', false);
                    await vscode.commands.executeCommand('setContext', 'partcad.packageContentsBeingLoaded', false);
                    await vscode.commands.executeCommand('setContext', 'partcad.needsUpdate', true);
                }),
                lsClient.onNotification('?/partcad/items', async (items) => {
                    partcadExplorer?.setItems(items.name, items);
                    // The package now says which of its ASSY files are scenes,
                    // which is what decides the schema each is checked against.
                    // Anything checked before this arrived was checked without
                    // that (see 'PartcadLint.flavorOf').
                    partcadLint?.refresh();
                    if (
                        items.packages.length === 0 &&
                        items.sketches.length === 0 &&
                        items.interfaces.length === 0 &&
                        items.parts.length === 0 &&
                        items.assemblies.length === 0 &&
                        // Scenes and software count too, and are optional
                        // because an older PartCAD reports neither: a package of
                        // nothing but software has something to show.
                        (items.scenes ?? []).length === 0 &&
                        (items.software ?? []).length === 0 &&
                        // And so do colours, materials and finishes: a vendor's
                        // package of colours is a package of something.
                        (items.colors ?? []).length === 0 &&
                        (items.materials ?? []).length === 0 &&
                        (items.finishes ?? []).length === 0 &&
                        // Objects that failed to load count as items too: a
                        // package of nothing but broken ones has something to
                        // show, and hiding the tree behind the "no items"
                        // placeholder is what leaves the user with no way to
                        // find out what went wrong.
                        (items.broken ?? []).length === 0
                    ) {
                        await vscode.commands.executeCommand('setContext', 'partcad.itemsReceived', false);
                    } else {
                        await vscode.commands.executeCommand('setContext', 'partcad.itemsReceived', true);
                    }
                    await vscode.commands.executeCommand('setContext', 'partcad.packageContentsBeingLoaded', false);
                    await vscode.commands.executeCommand('partcad.getStats');

                    // // If package is reloaded and the treeview has memorized the previous selection,
                    // // then redraw the currently selected item
                    // if (partcadExplorerView?.selection.length === 1) {
                    //     let selected = partcadExplorerView.selection[0];
                    //     if (selected.itemType === PartcadItem.ITEM_TYPE_PART) {
                    //         await inspection?.inspectPart(selected, {});
                    //     } else if (selected.itemType === PartcadItem.ITEM_TYPE_ASSEMBLY) {
                    //         await inspection?.inspectAssembly(selected, {});
                    //     }
                    // }
                }),
                lsClient.onNotification('?/partcad/showPartDone', async () => {
                    await vscode.commands.executeCommand('setContext', 'partcad.itemSelected', true);
                    inspection?.showDone();
                }),
                lsClient.onNotification('?/partcad/exportPartDone', async () => {
                    await vscode.commands.executeCommand('setContext', 'partcad.itemSelected', true);
                }),
                // The daemon restarting itself -- it does when the user
                // configuration changes -- after it has answered everything
                // this window asked. Not "Restart PartCAD": see `reconnect`.
                lsClient.onNotification('?/partcad/doRestart', async () => {
                    await reconnect('is restarting', client);
                }),
                lsClient.onNotification('?/partcad/stats', async ({ stats, version }) => {
                    await partcadContext?.setStats(stats, version);
                }),
                // In the terminal as well as in the activity model, which says
                // it as a banner of the Digital Thread or, with that off screen,
                // a notification - which ages and goes, and then the only account
                // of why something failed is the terminal's. The failure this
                // mattered for is activation: the Explorer can only say that
                // starting PartCAD did not finish, and the reason it did not
                // arrives here.
                //
                // Except when the service is drawing the display: these are
                // logged on its side too, so echoing them here would print each
                // one twice -- and an unrendered line inserted between the
                // renderer's writes desynchronises the footer, which erases the
                // lines it last drew by moving the cursor back over them.
                lsClient.onNotification('?/partcad/error', async (message) => {
                    if (!lsClient?.rendersLogs) {
                        showInTerminal(`ERROR: ${message}\r\n`);
                    }
                    activity.error(`${message}`);
                }),
                lsClient.onNotification('?/partcad/warn', async (message) => {
                    if (!lsClient?.rendersLogs) {
                        showInTerminal(`WARNING: ${message}\r\n`);
                    }
                    activity.warning(`${message}`);
                }),
                lsClient.onNotification('?/partcad/info', async (message) => {
                    activity.info(`${message}`);
                }),
                // What the service drew: colours, level prefixes and the
                // multi-line progress footer, rendered by the same code the CLI
                // uses (see `requestRenderedLogs`). Written into the pty
                // verbatim -- it is terminal control bytes, not text to format.
                // As text from a current service, as base64 from an older one:
                // `terminalText` reads either.
                lsClient.onNotification('?/partcad/terminal', async (message) => {
                    // The renderer ends its lines with a bare "\n", which is
                    // right for the CLI: a real terminal has ONLCR on and turns
                    // it into a carriage return plus a line feed. A
                    // pseudoterminal does not, so without this every line starts
                    // where the last one ended and the display walks off to the
                    // right. Translating here rather than in the renderer keeps
                    // this a property of the destination, which is what it is.
                    const drawn = terminalText(message);
                    showInTerminal(drawn.replace(/\r?\n/g, '\r\n'));
                }),
                // The structured log events: the process/action markers and the
                // records. Every one goes into the activity model below. And a
                // service too old to answer `log.mode` sends every record this
                // way, which is printed plainly, without colour and without the
                // progress footer; one that renders for us sends the drawing on
                // `?/partcad/terminal` instead, and here only the markers and the
                // warnings beside it, which are in the drawing already.
                lsClient.onNotification('?/partcad/log', async (event: any) => {
                    // A run's feed, which the Digital Thread watches it by - no
                    // log record, and nothing the activity model reads.
                    if (isFeedEvent(event)) {
                        partcadViewer?.feedEvent(event);
                        return;
                    }
                    // What is running, and what went wrong, for the banners of
                    // the Digital Thread and the notifications: every structured
                    // event a service sends, whether it also draws the terminal
                    // (then it sends only the markers and the warnings, beside
                    // the drawing: `log.mode {"events": true}`) or not.
                    activity.onDaemonEvent(event);
                    if (!event || event.kind !== 'log' || lsClient?.rendersLogs) {
                        return;
                    }

                    const level = event.levelname || 'INFO';
                    showInTerminal(`${level}: ${event.message ?? ''}\r\n`);
                }),
                lsClient.onNotification(`?/partcad/execute`, async ({ command, args }) => {
                    await vscode.commands.executeCommand(command, ...args);
                }),
            );
            await vscode.commands.executeCommand('partcad.activate');
            await vscode.commands.executeCommand('setContext', 'partcad.activated', true);
        } else {
            // No backend this time round. Nothing used to reset this, so a window
            // that had been connected and then lost its service stayed
            // "activated" -- and the Explorer showed the welcome view for a
            // running PartCAD next to the one for a missing one.
            await vscode.commands.executeCommand('setContext', 'partcad.activated', false);
        }
    };

    /** Forget everything shown from the backend that is about to be replaced. */
    const resetView = async () => {
        // What the daemon was doing - its process and actions - is not known any
        // more either; the extension's own work and messages stand.
        activity.resetDaemon();
        await vscode.commands.executeCommand('setContext', 'partcad.activated', false);
        await vscode.commands.executeCommand('setContext', 'partcad.installed', false);
        await vscode.commands.executeCommand('setContext', 'partcad.beingInstalled', false);
        await vscode.commands.executeCommand('setContext', 'partcad.itemsReceived', false);
        await vscode.commands.executeCommand('setContext', 'partcad.failed', false);
        await vscode.commands.executeCommand('setContext', 'partcad.packageLoaded', false);
        await vscode.commands.executeCommand('setContext', 'partcad.beingLoaded', true);
        await vscode.commands.executeCommand('setContext', 'partcad.itemSelected', false);
        currentItemType = PartcadItem.ITEM_TYPE_NONE;
        currentItemName = '//';
        currentItemPackage = '//';
        currentItemParams = {};

        partcadExplorer?.clearItems();
        await inspection?.clear();
    };

    // Reconnecting after the service went away on its own, which is not what
    // "Restart PartCAD" does: that one stops the daemon first, and here there
    // is nothing to stop -- the daemon this window used is already gone, and
    // the one serving the workspace by now may be a fresh one another client
    // just started, which a `pc daemon stop` would take away from it. So just
    // connect again; `pc` starts a daemon if there is none.
    //
    // Bounded: a service that dies as it starts would otherwise be restarted
    // for as long as the window is open.
    const RECONNECT_WINDOW_MS = 60_000;
    const RECONNECT_LIMIT = 3;
    let reconnectTimes: number[] = [];
    let reconnecting: Promise<void> | undefined;
    // The backend the reconnect in progress is replacing, and a close from its
    // *replacement* that arrived before that reconnect finished. The second is
    // not a duplicate: the new connection went away while it was being set up,
    // and dropping it would leave the window with no backend and nobody trying.
    let reconnectingFrom: PartcadBackend | undefined;
    let followUp: { why: string; from: PartcadBackend } | undefined;
    const reconnect = (why: string, from: PartcadBackend | undefined): Promise<void> => {
        if (from !== lsClient) {
            // A backend this window has already moved on from.
            return Promise.resolve();
        }
        if (reconnecting) {
            if (from !== undefined && from !== reconnectingFrom) {
                followUp = { why, from };
            }
            return reconnecting;
        }
        const now = Date.now();
        reconnectTimes = reconnectTimes.filter((t) => now - t < RECONNECT_WINDOW_MS);
        if (reconnectTimes.length >= RECONNECT_LIMIT) {
            traceError(`PartCAD: ${why}, and it has already been reconnected ${RECONNECT_LIMIT} times in a minute`);
            writeTerminal(
                `ERROR: The PartCAD service ${why} ${RECONNECT_LIMIT + 1} times in a minute, so it is not being reconnected again.\r\n` +
                    'ERROR: Its log is in the PartCAD output channel. Run "Restart PartCAD" to try again.\r\n',
                'The PartCAD service kept stopping, so it is not being reconnected again.',
            );
            // Nothing shown came from a backend that is still there, and the
            // view must say "failed" rather than go on saying "loading".
            return (async () => {
                await resetView();
                await vscode.commands.executeCommand('setContext', 'partcad.beingLoaded', false);
                await vscode.commands.executeCommand('setContext', 'partcad.failed', true);
            })();
        }
        reconnectTimes.push(now);
        traceInfo(`PartCAD: ${why}; reconnecting`);
        writeTerminal(`INFO: The PartCAD service ${why}; reconnecting.\r\n`);
        reconnectingFrom = from;
        reconnecting = (async () => {
            try {
                await resetView();
                await handleRestartServer(serverId, serverName, outputChannel);
            } catch (e) {
                // Activating the replacement can fail -- most likely because it
                // went away while it was being activated, which is the very close
                // queued below. Reported, and not thrown past the follow-up.
                traceError(`PartCAD: reconnecting failed: ${e}`);
                if (!followUp) {
                    // Nothing else is going to try, so the view must say "failed"
                    // rather than go on saying "loading" (resetView set that).
                    await vscode.commands.executeCommand('setContext', 'partcad.beingLoaded', false);
                    await vscode.commands.executeCommand('setContext', 'partcad.failed', true);
                }
            } finally {
                reconnecting = undefined;
                reconnectingFrom = undefined;
            }
            const next = followUp;
            followUp = undefined;
            if (next) {
                await reconnect(next.why, next.from);
            }
        })();
        return reconnecting;
    };

    const runServer = async () => {
        if (vscode.workspace.workspaceFolders === undefined || vscode.workspace.workspaceFolders.length === 0) {
            traceError('No workspace folders found');
            await vscode.commands.executeCommand('setContext', 'partcad.failed', true);
            await vscode.commands.executeCommand('setContext', 'partcad.workspaceIsGood', false);
            return;
        }
        await vscode.commands.executeCommand('setContext', 'partcad.workspaceIsGood', true);

        // The service is a standalone executable; there is no interpreter to
        // resolve and no Python extension to ask, so nothing between here and
        // starting it. `partcad.pythonIsGood` went with the welcome view that
        // was its only reader.
        await handleRestartServer(serverId, serverName, outputChannel);
    };

    /** "PartCAD: Change Data Folder...", and "Choose Folder..." on the notice that offers it. */
    const changeFolder = () =>
        changeDataFolder(serverId, {
            stop: async () => {
                await resetView();
                await lsClient?.stop();
            },
            set: (directory) => setDefaultStateDir(directory, outputChannel),
            restart: () => handleRestartServer(serverId, serverName, outputChannel),
        });

    context.subscriptions.push(
        registerCommand('partcad.changeDataFolder', () => changeFolder()),
        onDidChangeConfiguration(async (e: vscode.ConfigurationChangeEvent) => {
            // Cheap and idempotent, so it is not worth working out which of the
            // settings that decide the directory was the one that changed.
            refreshToolsPath(context, serverId);
            mcpServers.refresh();
            if (checkIfConfigurationChanged(e, serverId)) {
                await runServer();
            }
        }),
        registerCommand(`partcad.restart`, async () => {
            await resetView();
            // Terminate the shared daemon so its warm context is torn down,
            // then start a fresh daemon, reconnect, and reactivate.
            await lsClient?.stopDaemon?.();
            await handleRestartServer(serverId, serverName, outputChannel);
        }),
        registerCommand(`partcad.update`, async () => {
            await vscode.commands.executeCommand('setContext', 'partcad.activated', false);
            await vscode.commands.executeCommand('setContext', 'partcad.installed', false);
            await vscode.commands.executeCommand('setContext', 'partcad.beingInstalled', true);
            await vscode.commands.executeCommand('setContext', 'partcad.itemsReceived', false);
            await vscode.commands.executeCommand('setContext', 'partcad.failed', false);
            await vscode.commands.executeCommand('setContext', 'partcad.packageLoaded', false);
            await vscode.commands.executeCommand('setContext', 'partcad.beingLoaded', true);
            await vscode.commands.executeCommand('setContext', 'partcad.itemSelected', false);
            currentItemType = PartcadItem.ITEM_TYPE_NONE;
            currentItemName = '//';
            currentItemPackage = '//';
            currentItemParams = {};

            partcadExplorer?.clearItems();
            await inspection?.clear();

            // The bundle upgrades itself by running its own `pc upgrade`, so
            // the extension and the CLI upgrade by the same code. That takes the
            // local daemons down with it, so reconnect afterwards -- to the new
            // executable, which is at a new path once the upgrade installed one.
            // The daemon is about to go, and with it what it was doing. Clear
            // that here rather than leave it to `handleRestartServer`: an update
            // that leaves no executable returns before that runs, and its
            // process and actions would stay on screen.
            activity.resetDaemon();
            try {
                // `pc upgrade` stops every local daemon itself; this covers the
                // fallback download path, which does not, and this connection
                // has to go either way.
                await lsClient?.stopDaemon?.();
                // And the service process itself, before anything replaces the
                // files it is running from. `stopDaemon` stops the *shared*
                // daemon; the stdio channel owns a private process instead, and
                // nothing stopped that until the reconnect at the end of this
                // command -- long after the bundle it runs from had been
                // deleted and replaced. On Windows that deletion simply fails
                // (a directory with a running executable in it cannot be
                // removed), so every update left another ~180MB behind.
                const running = lsClient;
                lsClient = undefined;
                await running?.stop();
                const result = await updateServiceBundle(context, serverId, outputChannel);
                // `pc upgrade` installs beside the running bundle and deletes
                // every superseded one, so the directory this put on the PATH
                // may no longer exist.
                refreshToolsPath(context, serverId);
                mcpServers.refresh();
                if (!result.execPath) {
                    await vscode.commands.executeCommand('setContext', 'partcad.beingInstalled', false);
                    return;
                }
            } catch (e: any) {
                traceError(`PartCAD update failed: ${e?.stack ?? e}`);
                activity.error(`Failed to update PartCAD: ${e?.message ?? e}`);
            }
            await vscode.commands.executeCommand('setContext', 'partcad.beingInstalled', false);
            await handleRestartServer(serverId, serverName, outputChannel);
        }),
        registerCommand(`partcad.installPackage`, async () => {
            await vscode.commands.executeCommand('setContext', 'partcad.packageContentsBeingLoaded', true);
            try {
                await vscode.commands.executeCommand('partcad.installPackageReal');
            } finally {
                // Installing loads packages that were not there before, so the
                // tree the Explorer is showing is now out of date.
                await vscode.commands.executeCommand('partcad.loadPackageContents');
            }
        }),
        registerCommand(`partcad.promptInitPackage`, async () => {
            if (vscode.workspace.workspaceFolders && vscode.workspace.workspaceFolders.length === 1) {
                const path = utils.joinPath(vscode.workspace.workspaceFolders[0].uri, 'partcad.yaml').fsPath;
                await vscode.commands.executeCommand('setContext', 'partcad.itemsReceived', false);
                await vscode.commands.executeCommand('setContext', 'partcad.failed', false);
                await vscode.commands.executeCommand('setContext', 'partcad.packageLoaded', false);
                await vscode.commands.executeCommand('setContext', 'partcad.beingLoaded', false);
                await vscode.commands.executeCommand('partcad.initPackage', path);
            } else {
                activity.error('Failed to locate the default package configuration file.');
            }
        }),
        registerCommand(`partcad.promptInitPackageCustom`, async () => {
            const uri = await vscode.window.showOpenDialog({
                title: 'Select the folder or new package configuration file',
                canSelectFiles: true,
                canSelectMany: false,
                canSelectFolders: true,
                // eslint-disable-next-line @typescript-eslint/naming-convention
                filters: { 'PartCAD package configuration files': ['yaml'] },
            });
            if (uri && uri.length === 1) {
                await vscode.commands.executeCommand('setContext', 'partcad.itemsReceived', false);
                await vscode.commands.executeCommand('setContext', 'partcad.failed', false);
                await vscode.commands.executeCommand('setContext', 'partcad.packageLoaded', false);
                await vscode.commands.executeCommand('setContext', 'partcad.beingLoaded', false);

                await vscode.commands.executeCommand('partcad.initPackage', uri[0].fsPath);
            }
        }),
        registerCommand(`partcad.promptLoadPackage`, async () => {
            const uri = await vscode.window.showOpenDialog({
                title: 'Select the folder or the package configuration file',
                canSelectFiles: true,
                canSelectMany: false,
                canSelectFolders: true,
                // eslint-disable-next-line @typescript-eslint/naming-convention
                filters: { 'PartCAD package configuration files': ['yaml'] },
            });
            if (uri && uri.length === 1) {
                await vscode.commands.executeCommand('setContext', 'partcad.itemsReceived', false);
                await vscode.commands.executeCommand('setContext', 'partcad.failed', false);
                await vscode.commands.executeCommand('setContext', 'partcad.packageLoaded', false);
                await vscode.commands.executeCommand('setContext', 'partcad.beingLoaded', true);
                await vscode.commands.executeCommand('setContext', 'partcad.itemSelected', false);

                partcadExplorer?.clearItems();
                await inspection?.clear();

                await vscode.commands.executeCommand('partcad.loadPackage', uri[0].fsPath);
            }
        }),
        // TODO(clairbee): move package specific handlers of the commands to PartCADExplorer
        registerCommand(`partcad.importSketch`, async () => {
            activity.warning(
                'Import functionality is not yet implemented in VSCode UI. Please, edit `partcad.yaml` manually.',
            );
        }),
        registerCommand(`partcad.importPart`, async () => {
            activity.warning('Import functionality is not yet implemented in VSCode UI. Please, use command line.');
        }),
        registerCommand(`partcad.importAssembly`, async () => {
            activity.warning('Import functionality is not yet implemented in VSCode UI. Please, use command line.');
        }),
        registerCommand(`partcad.importScene`, async () => {
            activity.warning('Import functionality is not yet implemented in VSCode UI. Please, use command line.');
        }),
        registerCommand(`partcad.addInterface`, async () => {
            activity.warning(
                'Adding interface is not yet implemented in VSCode UI. Please, edit `partcad.yaml` manually.',
            );
        }),
        registerCommand(`partcad.addSketch`, async () => {
            activity.warning(
                'Adding sketch is not yet implemented in VSCode UI. Please, edit `partcad.yaml` manually.',
            );
        }),
        registerCommand(`partcad.addPart`, async () => {
            await vscode.commands.executeCommand('partcad.packagePath', {
                packageName: partcadExplorer?.root ?? '//',
                callback: 'partcad.addPart2',
            });
        }),
        registerCommand(`partcad.addPart2`, async ({ packageName, packagePath, isAbsolute }) => {
            let startUri = undefined;
            if (isAbsolute) {
                startUri = vscode.Uri.file(packagePath);
            } else {
                let wsUri = undefined;
                if (vscode.workspace.workspaceFolders && vscode.workspace.workspaceFolders.length > 0) {
                    wsUri = vscode.workspace.workspaceFolders[0].uri;
                }
                if (!wsUri) {
                    activity.warning('Failed to determine the workspace path');
                    return;
                }
                startUri = vscode.Uri.joinPath(wsUri, packagePath);
            }

            const picked = await vscode.window.showQuickPick(
                PART_TYPE_CHOICES.map((choice) => ({
                    label: choice.label,
                    description: partTypeDescription(choice),
                })),
                {
                    canPickMany: false,
                    title: 'What type of part would you like to create?',
                    matchOnDescription: true,
                },
            );
            const choice = picked ? partTypeChoice(picked.label) : undefined;
            if (!choice) {
                activity.warning('Part type was not selected');
                return;
            }
            const partType = choice.label;
            const hasTemplates = choice.template === true;
            const filters = partTypeFilters(choice);

            let uri = undefined;
            if (hasTemplates) {
                uri = await vscode.window.showSaveDialog({
                    title: `Select or create a ${partType} file`,
                    filters: filters,
                    defaultUri: startUri,
                });
            } else {
                const uris = await vscode.window.showOpenDialog({
                    title: `Select a ${partType} file`,
                    filters: filters,
                    canSelectMany: false,
                    canSelectFolders: false,
                    canSelectFiles: true,
                    defaultUri: startUri,
                });
                if (uris?.length) {
                    uri = uris[0];
                }
            }
            if (!uri) {
                activity.warning('File was not selected');
                return;
            }

            let created: vscode.Uri | undefined = undefined;
            try {
                await vscode.workspace.fs.stat(uri);
            } catch {
                if (hasTemplates) {
                    const exampleChosen = await vscode.window.showQuickPick(Object.keys(examples[partType]), {
                        canPickMany: false,
                        title: 'Select the template',
                    });
                    let exampleText = '';
                    if (exampleChosen) {
                        exampleText = examples[partType][exampleChosen];
                    }
                    var exampleContents = new TextEncoder().encode(exampleText);

                    const wsedit = new vscode.WorkspaceEdit();
                    wsedit.createFile(uri, { ignoreIfExists: false, contents: exampleContents });
                    if (await vscode.workspace.applyEdit(wsedit)) {
                        created = uri;
                    }
                }
            }

            const declared = await declareObject(
                'partcad.addPartReal',
                {
                    kind: choice.kind,
                    path: uri.fsPath,
                    packageName: packageName,
                },
                created,
            );
            if (!declared) {
                return;
            }
            itemToSelectOnRestart = uri.fsPath;

            await vscode.commands.executeCommand('vscode.open', uri);
            await vscode.commands.executeCommand('partcad.restart');
        }),
        registerCommand(`partcad.addAssembly`, async () => {
            await vscode.commands.executeCommand('partcad.packagePath', {
                packageName: partcadExplorer?.root ?? '//',
                callback: 'partcad.addAssembly2',
            });
        }),
        registerCommand(`partcad.addAssembly2`, async ({ packageName, packagePath, isAbsolute }) => {
            let startUri = undefined;
            if (isAbsolute) {
                startUri = vscode.Uri.file(packagePath);
            } else {
                let wsUri = undefined;
                if (vscode.workspace.workspaceFolders && vscode.workspace.workspaceFolders.length > 0) {
                    wsUri = vscode.workspace.workspaceFolders[0].uri;
                }
                if (!wsUri) {
                    activity.warning('Failed to determine the package path');
                    return;
                }
                startUri = vscode.Uri.joinPath(wsUri, packagePath);
            }

            const assyName = await vscode.window.showInputBox({
                title: 'Enter the name of new assembly',
                prompt: 'Enter the name of new assembly',
                placeHolder: 'Assembly',
                ignoreFocusOut: true,
                password: false,
            });
            if (!assyName) {
                activity.warning('No assembly name provided.');
                return;
            }

            const uri = vscode.Uri.joinPath(startUri, assyName + '.assy');
            const wsedit = new vscode.WorkspaceEdit();
            wsedit.createFile(uri, {
                ignoreIfExists: false,
                contents: new TextEncoder()
                    .encode(`# Each assembly file starts with a list of links (thank ROS and URDF for the terminology).
links:

# There are one or more links in each list.
# Each link is either a reference to an existing part or assembly,
# or a sub-assembly defined in place.
# In this example, we have two references to existing parts.

- part: //pub/electromechanics/towerpro:servo/mg90s
# 'name is used to make references to this part within this assembly file.
name: motor

- part: //pub/electromechanics/towerpro:servo/shoulder-unidir
name: shoulder
connect:
  # Most of the time, PartCAD is not able to automatically detect how to connect parts.
  # In such cases the user has to provide just enough hints for PartCAD to figure it out.

  # 'withInstance' references to the instance of the local interface
  # (assuming the type of local interface is deteremined automatically).
  withInstance: inner
  # 'name' references to another part to connect to.
  name: motor
  # 'to' is the name of the remote port to connect to.
  to: "/pub/std/metric/m:m2.5-threaded-hole-4"
`),
            });

            // Only a file this wrote is taken away again if nothing is declared.
            const created = (await vscode.workspace.applyEdit(wsedit)) ? uri : undefined;

            const declared = await declareObject(
                'partcad.addAssemblyReal',
                {
                    kind: 'assy',
                    path: uri.fsPath,
                    packageName: packageName,
                },
                created,
            );
            if (!declared) {
                return;
            }
            itemToSelectOnRestart = uri.fsPath;

            await vscode.commands.executeCommand('vscode.open', uri);
            await vscode.commands.executeCommand('partcad.restart');
        }),
        registerCommand(`partcad.addScene`, async () => {
            await vscode.commands.executeCommand('partcad.packagePath', {
                packageName: partcadExplorer?.root ?? '//',
                callback: 'partcad.addScene2',
            });
        }),
        registerCommand(`partcad.addScene2`, async ({ packageName, packagePath, isAbsolute }) => {
            let startUri = undefined;
            if (isAbsolute) {
                startUri = vscode.Uri.file(packagePath);
            } else {
                let wsUri = undefined;
                if (vscode.workspace.workspaceFolders && vscode.workspace.workspaceFolders.length > 0) {
                    wsUri = vscode.workspace.workspaceFolders[0].uri;
                }
                if (!wsUri) {
                    activity.warning('Failed to determine the package path');
                    return;
                }
                startUri = vscode.Uri.joinPath(wsUri, packagePath);
            }

            const sceneName = await vscode.window.showInputBox({
                title: 'Enter the name of new scene',
                prompt: 'Enter the name of new scene',
                placeHolder: 'Scene',
                ignoreFocusOut: true,
                password: false,
            });
            if (!sceneName) {
                activity.warning('No scene name provided.');
                return;
            }

            const uri = vscode.Uri.joinPath(startUri, sceneName + '.assy');
            const wsedit = new vscode.WorkspaceEdit();
            wsedit.createFile(uri, {
                ignoreIfExists: false,
                contents: new TextEncoder()
                    .encode(`# A scene states where things are. It is an Assembly YAML file like any other,
# read as a scene rather than as an assembly: the 'connect*' sections are all
# available, but 'how' is not - nothing here was assembled, so there is nothing
# to say about the assembling.
links:

# There are one or more links in each list.
# Each link is either a reference to an existing part or assembly,
# or a group defined in place.

- part: //pub/electromechanics/towerpro:servo/mg90s
# 'name' is used to make references to this object within this file.
name: motor
location: [[0, 0, 0], [0, 0, 1], 0]

- assembly: //pub/robotics/multimodal/openvmp/robots/don1:robot
name: robot
location: [[100, 0, 0], [0, 0, 1], 0]
`),
            });

            // Only a file this wrote is taken away again if nothing is declared.
            const created = (await vscode.workspace.applyEdit(wsedit)) ? uri : undefined;

            const declared = await declareObject(
                'partcad.addSceneReal',
                {
                    kind: 'assy',
                    path: uri.fsPath,
                    packageName: packageName,
                },
                created,
            );
            if (!declared) {
                return;
            }
            itemToSelectOnRestart = uri.fsPath;

            await vscode.commands.executeCommand('vscode.open', uri);
            await vscode.commands.executeCommand('partcad.restart');
        }),
        // Every Explorer row runs this with itself when it is clicked: what the
        // row does (`PartcadItem.open`), or, for the second click of a
        // double-click, its declaration (see 'explorerClicks.ts').
        registerCommand(EXPLORER_CLICK, async (row?: PartcadItem.PartcadItem) => {
            if (row?.open === undefined) {
                return;
            }
            if (explorerClicks.second(row.id ?? rowKey(row))) {
                // The first click has shown it.
                await goToRowDeclaration(row);
                return;
            }
            // The claims so far go with the click, taken before anything is
            // awaited: a second click claims the editor while this one is on
            // its way to the inspection.
            const options: InspectOptions = { claims: inspection?.claimsSoFar() };
            await vscode.commands.executeCommand(row.open.command, ...(row.open.arguments ?? []), false, options);
        }),
        registerCommand('partcad.goToDeclaration', (row?: PartcadItem.PartcadItem) => goToRowDeclaration(row)),
        // A link in a 'partcad.yaml' to the file an object is made from (see
        // 'PackageConfigLinks'): what "Edit" does on the object's row, and the
        // row selected.
        registerCommand(EDIT_OBJECT_SOURCE, async (file?: string, object?: SourceObject) => {
            if (typeof file === 'string' && file) {
                await followSourceLink(linkHost, file, object);
            }
        }),
        // A link in a 'partcad.yaml' to an object, on its name or on a reference
        // to it (see 'PackageConfigLinks'): what a click on the object's row does.
        registerCommand(SHOW_OBJECT, async (link?: ObjectLink) => {
            if (link?.config && link.pattern) {
                await followObjectLink(linkHost, link);
            }
        }),
        // A link in an ASSY file to the object a 'part:', an 'assembly:' or a
        // 'scene:' places (see 'AssyReferenceLinks'): what a double-click on
        // the object's row does.
        registerCommand(OPEN_REFERENCE, async (reference?: ReferenceLink) => {
            if (reference?.file && reference.value) {
                await followReference(linkHost, reference);
            }
        }),
        // The editor's title bar, on a 'partcad.yaml' or an ASSY file: what the
        // file is, shown again in the Digital Thread after the user has moved to
        // it from another editor (see 'viewInDigitalThread.ts'). A menu hands
        // the command the editor's file; the Command Palette hands it nothing,
        // and it is the editor in front then.
        registerCommand(VIEW_IN_DIGITAL_THREAD, async (resource?: unknown) => {
            const uri = resource instanceof vscode.Uri ? resource : vscode.window.activeTextEditor?.document.uri;
            if (uri?.scheme === 'file') {
                await viewInDigitalThread(threadHost, uri.fsPath);
            }
        }),
        registerCommand(`partcad.inspectPackage`, async (pkg) => {
            currentItemType = PartcadItem.ITEM_TYPE_PACKAGE;
            currentItemName = pkg.pkg;
            currentItemPackage = pkg.pkg;
            currentItemParams = {};
            // TODO(clairbee): add this when packages are viewable
            // itemToSelectOnRestart = pkg.itemPath;

            await vscode.commands.executeCommand('setContext', 'partcad.itemSelected', true);
            inspection?.shownWithoutRender('package', pkg);
            // And in the Digital Thread: its requirements, its revisions and what
            // uses it, which the panel asks the daemon for as it does about any
            // object (see 'PartcadViewer.showPackage'). The row's 'name' is the
            // package's full name; its 'pkg' is the package it is listed under.
            if (typeof pkg?.name === 'string' && pkg.name) {
                partcadViewer?.showPackage(pkg.name);
            }
            await vscode.commands.executeCommand('partcad.getStats');
        }),
        registerCommand(`partcad.openPackageFolder`, async (name: string) => {
            // A package the Digital Thread's Contents tab lists -- a sub-package
            // or a dependency -- opened as its folder in the Explorer is, by a
            // click: the row revealed and selected, and what a click on it runs.
            // Shown in the panel alone where the Explorer does not list it.
            if (typeof name !== 'string' || !name) {
                return;
            }
            // Not while an object is edited in another application: every
            // PartCAD command waits for it, and a click on a row would too.
            const editing = partcadExplorer?.editing;
            if (editing !== undefined) {
                activity.warning(`'${editing}' is still being edited in another application. Close it there first.`, {
                    title: `${name} cannot be opened now`,
                });
                return;
            }
            const row = await partcadExplorer?.reveal(PartcadItem.ITEM_TYPE_PACKAGE, '', name);
            if (row?.open !== undefined) {
                await vscode.commands.executeCommand(row.open.command, ...(row.open.arguments ?? []));
                return;
            }
            partcadViewer?.showPackage(name);
        }),
        registerCommand(`partcad.openInExplorer`, async (name: string) => {
            // A package listed in place of the workspace's, with a row that goes
            // back (see 'PartcadExplorer.openPackage'): what the Digital Thread's
            // Revisions tab opens a dependency with.
            if (typeof name !== 'string' || !name) {
                return;
            }
            partcadExplorer?.openPackage(name);
            await vscode.commands.executeCommand('setContext', 'partcad.explorerAway', true);
            await vscode.commands.executeCommand('partcadExplorer.focus');
        }),
        registerCommand(`partcad.explorerHome`, async () => {
            partcadExplorer?.goHome();
            await vscode.commands.executeCommand('setContext', 'partcad.explorerAway', false);
        }),
        registerCommand(`partcad.inspectSketch`, async (sketch, params, doNotMemorize, options?: InspectOptions) => {
            const asked = claimsNow(options);
            if (!doNotMemorize) {
                currentItemType = PartcadItem.ITEM_TYPE_SKETCH;
                currentItemName = sketch.name;
                currentItemPackage = sketch.pkg;
                currentItemParams = params;
                itemToSelectOnRestart = sketch.itemPath;
            }
            await vscode.commands.executeCommand('setContext', 'partcad.itemSelected', true);
            await inspection?.inspectSketch(sketch, params, asked);
            await vscode.commands.executeCommand('partcad.getStats');
        }),
        registerCommand(`partcad.inspectInterface`, async (intf, params, doNotMemorize, options?: InspectOptions) => {
            const asked = claimsNow(options);
            if (!doNotMemorize) {
                currentItemType = PartcadItem.ITEM_TYPE_INTERFACE;
                currentItemName = intf.name;
                currentItemPackage = intf.pkg;
                currentItemParams = params;
                itemToSelectOnRestart = intf.itemPath;
            }
            await vscode.commands.executeCommand('setContext', 'partcad.itemSelected', true);
            await inspection?.inspectInterface(intf, params, asked);
            await vscode.commands.executeCommand('partcad.getStats');
        }),
        registerCommand(`partcad.inspectPart`, async (part, params, doNotMemorize, options?: InspectOptions) => {
            const asked = claimsNow(options);
            if (!doNotMemorize) {
                currentItemType = PartcadItem.ITEM_TYPE_PART;
                currentItemName = part.name;
                currentItemPackage = part.pkg;
                currentItemParams = params;
                itemToSelectOnRestart = part.itemPath;
            }
            await vscode.commands.executeCommand('setContext', 'partcad.itemSelected', true);
            await inspection?.inspectPart(part, params, asked);
            await vscode.commands.executeCommand('partcad.getStats');
        }),
        // An object's type, changed: the user is asked, the object is
        // converted, and what it is afterwards is returned to be shown
        // again (see 'convertObject.ts').
        registerCommand(`partcad.changeType`, async (object, to) =>
            convertObject(object, to, {
                editing: () => partcadExplorer?.editing,
                find: (kind, pkg, name) => partcadExplorer?.findObject(kind, pkg, name),
                listed: (pkg) => partcadExplorer?.listed(pkg),
                whyNot: (now) =>
                    whyNotConvertible(
                        asConvertible(now.kind, now),
                        (file) => vscode.workspace.getWorkspaceFolder(vscode.Uri.file(file)) !== undefined,
                    ),
            }),
        ),
        // The Details drawer's Type list, in the Digital Thread: the object on
        // screen converted, and shown again as it is afterwards.
        registerCommand(`partcad.changeShownType`, async (kind, item, to) => {
            if (isConvertKind(kind) && item && typeof to === 'string') {
                await inspection?.changeType(kind, item, to);
            }
        }),
        // The Explorer's "Convert to" menu: one command per type, each shown on
        // the rows that can become it (see 'PartcadItem'). Through the
        // inspection, so that the object is shown again if it is the one on
        // screen, as it is when the type is changed in the Details drawer.
        ...OFFERED_TARGETS.map((type) =>
            registerCommand(`partcad.convertTo.${type}`, async (row?: PartcadItem.PartcadItem) => {
                if (row === undefined || !isConvertKind(row.itemType)) {
                    return;
                }
                await inspection?.changeType(
                    row.itemType,
                    { name: row.name, pkg: row.pkg, config: row.config, itemPath: row.itemPath },
                    type,
                );
            }),
        ),
        // The Explorer's "Find in...", on what names a vendor and an SKU: who it
        // can be looked for at is asked now, for this one object (see 'findIn.ts').
        registerCommand('partcad.findIn', async (row?: PartcadItem.PartcadItem) => {
            if (row !== undefined) {
                await findIn({ name: row.name, pkg: row.pkg, config: row.config, root: lastConfigPath });
            }
        }),
        registerCommand(`partcad.inspectAssembly`, async (assy, params, doNotMemorize, options?: InspectOptions) => {
            const asked = claimsNow(options);
            if (!doNotMemorize) {
                currentItemType = PartcadItem.ITEM_TYPE_ASSEMBLY;
                currentItemName = assy.name;
                currentItemPackage = assy.pkg;
                currentItemParams = params;
                itemToSelectOnRestart = assy.itemPath;
            }
            await vscode.commands.executeCommand('setContext', 'partcad.itemSelected', true);
            await inspection?.inspectAssembly(assy, params, asked);
            await vscode.commands.executeCommand('partcad.getStats');
        }),
        registerCommand(`partcad.inspectScene`, async (scene, params, doNotMemorize, options?: InspectOptions) => {
            const asked = claimsNow(options);
            if (!doNotMemorize) {
                currentItemType = PartcadItem.ITEM_TYPE_SCENE;
                currentItemName = scene.name;
                currentItemPackage = scene.pkg;
                currentItemParams = params;
                itemToSelectOnRestart = scene.itemPath;
            }
            await vscode.commands.executeCommand('setContext', 'partcad.itemSelected', true);
            await inspection?.inspectScene(scene, params, asked);
            await vscode.commands.executeCommand('partcad.getStats');
        }),
        registerCommand(`partcad.inspectSoftware`, async (software) => {
            currentItemType = PartcadItem.ITEM_TYPE_SOFTWARE;
            currentItemName = software.name;
            currentItemPackage = software.pkg;
            currentItemParams = {};
            // No 'itemToSelectOnRestart': software has no source file of its own
            // to reopen, and its own file is a binary rather than something to
            // put back in an editor.

            await vscode.commands.executeCommand('setContext', 'partcad.itemSelected', true);
            inspection?.shownWithoutRender('software', software);
            // In the Digital Thread like every other kind: its header, what it
            // is required to be and what became of it. A file and no shape, so
            // there is no render to ask for and the show is made by the host
            // (see 'PartcadViewer.showSoftware').
            if (typeof software?.pkg === 'string' && typeof software?.name === 'string') {
                partcadViewer?.showSoftware(software.pkg, software.name);
            }
            await vscode.commands.executeCommand('partcad.getStats');
        }),
        registerCommand(`partcad.inspectCmf`, async (declaration) => {
            // What an object is in, not an object: there is no render to ask
            // for and no file of its own to reopen after a restart, so it is
            // shown by the host, in the Digital Thread, as its header and its
            // CMF tab alone, which ask the daemon the rest (see
            // 'PartcadViewer.showDeclaration').
            currentItemType = declaration.kind;
            currentItemName = declaration.name;
            currentItemPackage = declaration.pkg;
            currentItemParams = {};

            await vscode.commands.executeCommand('setContext', 'partcad.itemSelected', true);
            inspection?.shownWithoutRender(declaration.kind ?? 'cmf', declaration);
            partcadViewer?.showDeclaration(declaration.pkg, declaration.name, declaration.kind);
            await vscode.commands.executeCommand('partcad.getStats');
        }),
        registerCommand(`partcad.inspectFileRoot`, async () => {
            if (lastConfigPath !== undefined) {
                await vscode.commands.executeCommand('vscode.openWith', vscode.Uri.file(lastConfigPath), 'default', {
                    viewColumn: vscode.ViewColumn.One,
                    preview: true,
                });
            }
        }),
        registerCommand(`partcad.startInstall`, async () => {
            // The "not installed" and "needs to be updated" buttons in the
            // Explorer view. Installing what is missing and updating what is out
            // of date is one request as far as the user is concerned, so both
            // buttons end up in the same updater the toolbar's "Update PartCAD"
            // uses -- reached by the route each backend needs.
            await vscode.commands.executeCommand('setContext', 'partcad.beingInstalled', true);
            await vscode.commands.executeCommand('partcad.update');
        }),
        registerCommand(`partcad.support`, async () => {
            vscode.env.openExternal(vscode.Uri.parse('https://calendly.com/partcad-support/30min'));
        }),
        registerCommand(`partcad.viewer`, async () => {
            partcadViewer?.reveal(false);
        }),
        registerCommand(`partcad.showBrokenItem`, async ({ name, pkg, reason }) => {
            // Clicking a broken item explains it rather than doing nothing.
            // There is deliberately no attempt to inspect it: PartCAD could not
            // create the object, so there is nothing to render.
            await vscode.window
                .showWarningMessage(
                    `'${pkg}:${name}' could not be loaded.`,
                    { modal: false, detail: reason },
                    'Copy details',
                )
                .then(async (choice) => {
                    if (choice === 'Copy details') {
                        await vscode.env.clipboard.writeText(`${pkg}:${name}\n${reason ?? ''}`);
                    }
                });
        }),
    );

    /* Instantiate the viewer and start listening for PartCAD processes.
     *
     * Started here, during activation, rather than lazily when something is
     * first shown: a 'partcad' running outside the IDE - in a terminal, in a
     * notebook - connects on its own schedule, and there would be nothing for it
     * to connect to.
     */
    partcadViewer = new PartcadViewer(context.extensionUri, context.globalState);
    partcadViewerServer = new PartcadViewerServer();
    // What PartCAD is doing, and what went wrong, said in notifications while the
    // Digital Thread is not on screen - and not while it is, where its banners
    // say it ('common/activity.ts').
    const viewer = partcadViewer;
    const activityNotifications = new ActivityNotifications(activity, () => viewer.threadVisible);
    context.subscriptions.push(
        activityNotifications,
        { dispose: viewer.onVisibilityChange(() => activityNotifications.refresh()) },
        partcadViewer,
        partcadViewerServer,
        partcadViewerServer.onMessage((message) => partcadViewer?.handle(message)),
        vscode.window.registerWebviewPanelSerializer(PartcadViewer.viewType, {
            async deserializeWebviewPanel(panel: vscode.WebviewPanel) {
                // VS Code restores the tab after a window reload; adopt it so the
                // next show lands in it instead of opening a second one.
                partcadViewer?.restore(panel);
            },
        }),
    );
    await partcadViewerServer.start();

    /* Instantiate the context viewer */
    // The extension's own version comes along, so that the view can say when the
    // PartCAD it is talking to is not the release this extension shipped with.
    // `context.extension` is undefined in no supported host, but the version is
    // read defensively all the same: a missing one is compared against nothing
    // rather than reported as a mismatch against the empty string.
    partcadContext = new PartcadContext(context.extensionUri, context.extension?.packageJSON?.version ?? '');
    context.subscriptions.push(
        vscode.window.registerWebviewViewProvider(PartcadContext.viewType, partcadContext, {
            // webviewOptions: { retainContextWhenHidden: true },
        }),
    );

    /* Instantiate the package explorer */
    partcadExplorer = new PartcadExplorer();
    // context.subscriptions.push(vscode.window.registerTreeDataProvider(PartcadExplorer.viewType, partcadExplorer));
    partcadExplorerView = vscode.window.createTreeView('partcadExplorer', {
        treeDataProvider: partcadExplorer,
    });
    context.subscriptions.push(partcadExplorerView);
    // What a link selects a row in (see 'PartcadExplorer.reveal').
    partcadExplorer.setView(partcadExplorerView);

    /* What suppliers quoted for the things one of the user's shops had them quote for,
       in the Digital Thread's column. */
    const quotes = new QuotesPanel(context.extensionUri, () => partcadViewer?.column);
    partcadViewer.neighbour = () => quotes.column;
    context.subscriptions.push(
        quotes,
        vscode.window.registerWebviewPanelSerializer(QuotesPanel.viewType, {
            async deserializeWebviewPanel(panel: vscode.WebviewPanel, state: unknown) {
                quotes.restore(panel, state);
            },
        }),
    );

    /* And the shops things are made in, beneath it. What the Digital Thread says of
       an object's making is asked again when the shop in use changes. */
    new PartcadShops(serverId, {
        shopChanged: () => partcadViewer?.shopChanged(),
        reveal: async (kind, pkg, name) => await partcadExplorer?.reveal(kind, pkg, name),
        showQuotes: (shop) => quotes.show(shop),
        quotesChanged: () => quotes.refresh(),
    }).register(context);

    /* What shows an object: the render asked for, and what is on screen asked of the panel. */
    inspection = new Inspection({
        shows: (kind, pkg, name) => partcadViewer?.shows(kind, pkg, name) ?? false,
        typeUnchanged: (kind, pkg, name, value) => partcadViewer?.typeUnchanged(kind, pkg, name, value),
    });

    // `pc ide state`: what the window shows, asked over the viewer's socket.
    // Wired once the views exist; until then the server answers that the window
    // is not ready rather than reporting half of it. The `inspector` entry is
    // the Digital Thread's header and its drawers: the view it was named after
    // is gone, and what reads the entry is not.
    partcadViewerServer.setStateProvider(() =>
        collectIdeState({
            explorer: partcadExplorerView as unknown as vscode.TreeView<ExplorerItemLike>,
            inspector: { state: async () => (await partcadViewer?.inspectorState()) ?? null },
            viewer: partcadViewer,
            extensionVersion: context.extension?.packageJSON?.version ?? '',
        }),
    );

    vscode.languages.registerImplementationProvider('scad', {
        provideImplementation(
            _document: vscode.TextDocument,
            _position: vscode.Position,
            _token: vscode.CancellationToken,
        ) {
            let openscadExtension = vscode.extensions.getExtension('antyos.openscad');
            if (openscadExtension === undefined) {
                vscode.window.showInformationMessage('OpenSCAD extension is not installed', 'Install').then((value) => {
                    if (value === 'Install') {
                        vscode.commands.executeCommand('workbench.extensions.installExtension', 'antyos.openscad');
                    }
                });
            }
            return undefined;
        },
    });

    /* Instantiate code completion */
    let completionPython = vscode.languages.registerCompletionItemProvider('python', {
        provideCompletionItems(
            document: vscode.TextDocument,
            _position: vscode.Position,
            _token: vscode.CancellationToken,
            _context: vscode.CompletionContext,
        ) {
            const items = [];

            let text = 'pc.get_';
            if (currentItemType === PartcadItem.ITEM_TYPE_SKETCH) {
                text += 'sketch';
            } else if (currentItemType === PartcadItem.ITEM_TYPE_INTERFACE) {
                return [];
            } else if (currentItemType === PartcadItem.ITEM_TYPE_PART) {
                text += 'part';
            } else if (currentItemType === PartcadItem.ITEM_TYPE_ASSEMBLY) {
                text += 'assembly';
            } else if (currentItemType === PartcadItem.ITEM_TYPE_SCENE) {
                text += 'scene';
            } else {
                return [];
            }

            const body = document.getText();

            let isCadquery = false;
            let isBuild123d = false;
            if (body.indexOf('import cadquery') !== -1) {
                text += '_cadquery';
                isCadquery = true;
            } else if (body.indexOf('import build123d') !== -1) {
                text += '_build123d';
                isBuild123d = true;
            }

            text += '("' + currentItemName + '"';
            text += ', "' + currentItemPackage + '"';
            const keys = Object.keys(currentItemParams);
            if (keys.length > 0) {
                text += ',  {\n';
                for (let param in keys) {
                    text += '  "' + keys[param] + '": "' + currentItemParams[keys[param]] + '",\n';
                }
                text += '}\n';
            }
            text += ')';

            if (isCadquery) {
                const item = new vscode.CompletionItem(
                    'pc.get(current item as CadQuery)',
                    vscode.CompletionItemKind.Snippet,
                );
                item.insertText = text;
                item.sortText = '               ';
                items.push(item);
            }

            if (isBuild123d) {
                const item = new vscode.CompletionItem(
                    'pc.get(current item as build123d)',
                    vscode.CompletionItemKind.Snippet,
                );
                item.insertText = text;
                items.push(item);
            }
            return items;
        },
    });
    context.subscriptions.push(completionPython);

    let completionYaml = vscode.languages.registerCompletionItemProvider(['yaml', 'partcad-assy', 'partcad-yaml'], {
        provideCompletionItems(
            _document: vscode.TextDocument,
            _position: vscode.Position,
            _token: vscode.CancellationToken,
            _context: vscode.CompletionContext,
        ) {
            const items = [];

            let text = '';
            if (currentItemType === PartcadItem.ITEM_TYPE_PART) {
                text += 'part: ' + currentItemName + '\n';
            } else if (currentItemType === PartcadItem.ITEM_TYPE_ASSEMBLY) {
                text += 'assembly: ' + currentItemName + '\n';
            } else {
                return [];
            }

            text += '  package: ' + currentItemPackage + '\n';
            text += '  name: ' + currentItemName + '\n';
            text += '  location: [[0, 0, 0], [0, 0, 1], 0]' + '\n';
            const keys = Object.keys(currentItemParams);
            if (keys.length > 0) {
                text += '  params:\n';
                for (let param in keys) {
                    text += '    ' + keys[param] + ': ' + currentItemParams[keys[param]] + '\n';
                }
            }

            const item = new vscode.CompletionItem(
                'partcad: <current PartCAD item>',
                vscode.CompletionItemKind.Snippet,
            );
            item.insertText = text;
            item.sortText = '_________________';
            items.push(item);

            return items;
        },
    });
    context.subscriptions.push(completionYaml);

    // A package's 'partcad.yaml' links each declaration to the file its object
    // is made from, where "Edit" would open one (see 'packageConfigNavigation.ts').
    context.subscriptions.push(
        vscode.languages.registerDocumentLinkProvider(
            PACKAGE_CONFIG_SELECTOR,
            new PackageConfigLinks({
                listing: (file) => partcadExplorer?.packageWithConfig(file),
                packageOf: (file) => partcadExplorer?.nameOfConfig(file),
            }),
        ),
        // And an ASSY file links each object it places to the object.
        vscode.languages.registerDocumentLinkProvider(
            ASSY_SELECTOR,
            new AssyReferenceLinks((file) => partcadExplorer?.declaringPackage(file)),
        ),
    );

    setImmediate(async () => {
        await runServer();
        // Asked once the backend has started, so that on a new machine the
        // download PartCAD needs comes first and `pc` is there to answer. And
        // only in a window with a folder open: the PartCAD IDE's first window
        // is empty, and is replaced by one on its starter package a moment
        // later -- a dialog in it would be closed by that, unanswered.
        if (vscode.workspace.workspaceFolders?.length) {
            await localeSetup.afterStart();
        }
    });
}

export async function deactivate(): Promise<void> {
    try {
        if (!lsClient) {
            return;
        }

        await vscode.commands.executeCommand('setContext', 'partcad.activated', false);

        const clientToStop = lsClient;
        lsClient = undefined;

        await clientToStop.stop();
    } catch (error: any) {
        vscode.window.showErrorMessage(`Failed to deactivate extension: ${error}`);
        // activity.error(`Failed to deactivate extension: ${error.message}`);
        throw error;
    }
}
