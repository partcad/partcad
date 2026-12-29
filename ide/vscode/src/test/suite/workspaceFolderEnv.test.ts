//
// PartCAD, 2026
//
// Licensed under Apache License, Version 2.0.
//
// The folder each terminal's window has open, as `pc init` is told it: one value
// per workspace folder, in a collection scoped to that folder, and taken away
// with the folder. And `partcad.internalStateDir`, as every `pc` in that folder's
// terminals is told it, the same way, and `partcad.shop`.
//

import * as assert from 'assert';
import * as path from 'path';
import * as vscode from 'vscode';

import {
    advertiseWorkspaceFolders,
    initInvocation,
    WORKSPACE_FOLDER_ENV,
    workspaceFolderOf,
    workspaceFolderValue,
} from '../../common/workspaceFolderEnv';

/** What one folder's scoped collection was told, in order. */
class ScopedCollection {
    public readonly calls: string[] = [];
    public readonly options: (vscode.EnvironmentVariableMutatorOptions | undefined)[] = [];
    public description: string | vscode.MarkdownString | undefined;

    replace(variable: string, value: string, options?: vscode.EnvironmentVariableMutatorOptions): void {
        this.calls.push(`replace ${variable}=${value}`);
        this.options.push(options);
    }
    delete(variable: string): void {
        this.calls.push(`delete ${variable}`);
    }
    clear(): void {
        this.calls.push('clear');
    }
}

/** A global collection whose `getScoped` hands out one `ScopedCollection` per folder, by name. */
class ScopingCollection {
    public readonly scopes = new Map<string, ScopedCollection>();
    public readonly globalCalls: string[] = [];

    getScoped(scope: vscode.EnvironmentVariableScope): ScopedCollection {
        const name = scope.workspaceFolder?.name ?? '<global>';
        if (!this.scopes.has(name)) {
            this.scopes.set(name, new ScopedCollection());
        }
        return this.scopes.get(name)!;
    }
    replace(variable: string, value: string): void {
        this.globalCalls.push(`replace ${variable}=${value}`);
    }
}

function folder(name: string, uri: vscode.Uri, index = 0): vscode.WorkspaceFolder {
    return { name, uri, index };
}

function advertise(
    collection: ScopingCollection,
    added: vscode.WorkspaceFolder[],
    removed: vscode.WorkspaceFolder[] = [],
    stateDirOf: (folder: vscode.WorkspaceFolder) => string = () => '',
    shopOf: (folder: vscode.WorkspaceFolder) => string | undefined = () => undefined,
) {
    advertiseWorkspaceFolders(
        collection as unknown as vscode.GlobalEnvironmentVariableCollection,
        added,
        removed,
        stateDirOf,
        shopOf,
    );
}

suite('Workspace folder for pc init', () => {
    const robot = folder('robot', vscode.Uri.file(path.resolve('/work/robot')));
    const jigs = folder('jigs', vscode.Uri.file(path.resolve('/work/jigs')), 1);

    test('the variable is the one PartCAD reads', () => {
        // `partcad_utils.agent_config.WORKSPACE_FOLDER_ENV`; there is nothing to
        // import across the two languages, so the name is stated in both.
        assert.strictEqual(WORKSPACE_FOLDER_ENV, 'PARTCAD_WORKSPACE_FOLDER');
    });

    test('each folder of a multi-root workspace tells its own terminals its own path', () => {
        const collection = new ScopingCollection();

        advertise(collection, [robot, jigs]);

        assert.deepStrictEqual(collection.scopes.get('robot')!.calls, [
            `replace PARTCAD_WORKSPACE_FOLDER=${robot.uri.fsPath}`,
            'delete PC_INTERNAL_STATE_DIR',
            'delete PC_SHOP',
        ]);
        assert.deepStrictEqual(collection.scopes.get('jigs')!.calls, [
            `replace PARTCAD_WORKSPACE_FOLDER=${jigs.uri.fsPath}`,
            'delete PC_INTERNAL_STATE_DIR',
            'delete PC_SHOP',
        ]);
        // Never the window-wide collection: one value there would be wrong for
        // every folder but one.
        assert.deepStrictEqual(collection.globalCalls, []);
        assert.strictEqual(collection.scopes.get('robot')!.options[0]?.applyAtProcessCreation, true);
    });

    test('a folder taken out of the workspace takes its value with it', () => {
        const collection = new ScopingCollection();
        advertise(collection, [robot, jigs]);

        advertise(collection, [], [jigs]);

        assert.deepStrictEqual(collection.scopes.get('jigs')!.calls.slice(-1), ['clear']);
        assert.strictEqual(collection.scopes.get('robot')!.calls.length, 3);
    });

    test('a folder that is not on disk is told nothing', () => {
        const collection = new ScopingCollection();
        const virtual = folder('remote', vscode.Uri.parse('vscode-vfs://github/partcad/partcad'));

        advertise(collection, [virtual]);

        assert.strictEqual(workspaceFolderValue(virtual), undefined);
        assert.deepStrictEqual(collection.scopes.get('remote')!.calls, [
            'delete PARTCAD_WORKSPACE_FOLDER',
            'delete PC_INTERNAL_STATE_DIR',
            'delete PC_SHOP',
        ]);
    });

    test("each folder's terminals are told the data folder its setting names, and none where it names none", () => {
        const collection = new ScopingCollection();
        const robotData = path.resolve('/data/robot');

        advertise(collection, [robot, jigs], [], (folder) => (folder.name === 'robot' ? robotData : ''));

        assert.deepStrictEqual(collection.scopes.get('robot')!.calls, [
            `replace PARTCAD_WORKSPACE_FOLDER=${robot.uri.fsPath}`,
            `replace PC_INTERNAL_STATE_DIR=${robotData}`,
            'delete PC_SHOP',
        ]);
        assert.strictEqual(collection.scopes.get('robot')!.options[1]?.applyAtProcessCreation, true);
        assert.match(`${collection.scopes.get('robot')!.description}`, /PartCAD's data/);
        // Nothing set is nothing said: that terminal's `pc` uses PartCAD's
        // default, as the editor's backend does.
        assert.deepStrictEqual(collection.scopes.get('jigs')!.calls.slice(-2), [
            'delete PC_INTERNAL_STATE_DIR',
            'delete PC_SHOP',
        ]);
        assert.deepStrictEqual(collection.globalCalls, []);

        // The setting cleared: the value goes with it.
        advertise(collection, [robot], [], () => '');
        assert.deepStrictEqual(collection.scopes.get('robot')!.calls.slice(-2), [
            'delete PC_INTERNAL_STATE_DIR',
            'delete PC_SHOP',
        ]);
    });

    test('a relative data folder is not passed to a terminal', () => {
        const collection = new ScopingCollection();

        advertise(collection, [robot], [], () => 'data');

        assert.deepStrictEqual(collection.scopes.get('robot')!.calls.slice(-2), [
            'delete PC_INTERNAL_STATE_DIR',
            'delete PC_SHOP',
        ]);
    });

    test("a folder's terminals work in the shop its window does, where one is chosen", () => {
        const collection = new ScopingCollection();

        advertise(collection, [robot, jigs], [], undefined, (folder) => (folder.name === 'robot' ? 'lab' : undefined));

        assert.deepStrictEqual(collection.scopes.get('robot')!.calls.slice(-1), ['replace PC_SHOP=lab']);
        assert.match(`${collection.scopes.get('robot')!.description}`, /in the shop 'lab'/);
        assert.deepStrictEqual(collection.scopes.get('jigs')!.calls.slice(-1), ['delete PC_SHOP']);
    });

    test('the daemon is told the folder a new package is in, and nothing for one outside every folder', () => {
        const open = vscode.workspace.workspaceFolders?.[0];
        assert.ok(open, 'the tests run with a workspace open');

        assert.strictEqual(workspaceFolderOf(path.join(open.uri.fsPath, 'packages', 'robot')), open.uri.fsPath);
        assert.strictEqual(workspaceFolderOf(path.resolve('/nowhere/near/it')), undefined);
        assert.strictEqual(workspaceFolderOf(''), undefined);
    });

    test('"Init package" runs pc init in the directory, telling it the folder that holds it', () => {
        const folder = path.resolve('/work/projects');
        const directory = path.join(folder, 'robot', 'hw');
        const folderOf = (fsPath: string) => (fsPath.startsWith(folder) ? folder : undefined);

        for (const given of [directory, path.join(directory, 'partcad.yaml')]) {
            const init = initInvocation(given, path.resolve('/elsewhere'), folderOf);
            // `-p` names the directory: `pc` takes it to be a path that exists,
            // and the `partcad.yaml` does not yet.
            assert.deepStrictEqual(init, {
                directory,
                args: ['-p', directory, 'init'],
                env: { [WORKSPACE_FOLDER_ENV]: folder },
            });
        }
    });

    test('"Init package" outside every folder tells pc init nothing, and with no path uses the fallback', () => {
        const outside = initInvocation(path.resolve('/tmp/loose'), path.resolve('/w'), () => undefined);
        assert.deepStrictEqual(outside.env, {});

        const fallback = initInvocation('', path.resolve('/w'), () => undefined);
        assert.strictEqual(fallback.directory, path.resolve('/w'));
    });
});
