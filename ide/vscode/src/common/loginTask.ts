//
// PartCAD, 2026
//
// Licensed under Apache License, Version 2.0.
//
// `pc login`, run where the user can read it: in a terminal of the editor's, as
// a task. It says what to do in the browser it opens, and what to do instead
// where it cannot open one, for as long as it waits for the user to sign in --
// which is more than a message that goes away by itself can carry.
//

import * as vscode from 'vscode';

const SOURCE = 'PartCAD';

/**
 * Run ``command`` as a task called ``name``, and answer whether it exited well.
 *
 * False for one that failed, that the user closed, and that never started; the
 * terminal it ran in is left open, and says which.
 */
export async function runAsTask(
    name: string,
    command: string,
    args: string[],
    options: vscode.ProcessExecutionOptions,
): Promise<boolean> {
    const task = new vscode.Task(
        { type: 'process' },
        vscode.TaskScope.Workspace,
        name,
        SOURCE,
        new vscode.ProcessExecution(command, args, options),
        [],
    );
    task.presentationOptions = {
        reveal: vscode.TaskRevealKind.Always,
        panel: vscode.TaskPanelKind.Dedicated,
        clear: true,
    };
    const isIt = (execution: vscode.TaskExecution) => execution.task.name === name && execution.task.source === SOURCE;
    const listeners: vscode.Disposable[] = [];
    try {
        return await new Promise<boolean>((resolve, reject) => {
            // Listened for before it is started: it can be over at once.
            listeners.push(
                vscode.tasks.onDidEndTaskProcess((e) => {
                    if (isIt(e.execution)) {
                        resolve(e.exitCode === 0);
                    }
                }),
                // Follows the one above, and is alone where no process was ever started.
                vscode.tasks.onDidEndTask((e) => {
                    if (isIt(e.execution)) {
                        resolve(false);
                    }
                }),
            );
            vscode.tasks.executeTask(task).then(undefined, reject);
        });
    } finally {
        listeners.forEach((listener) => listener.dispose());
    }
}
