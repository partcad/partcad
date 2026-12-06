//
// PartCAD, 2026
//
// Licensed under Apache License, Version 2.0.
//
// Declaring a file of a package as an object -- 'add.part', 'add.assembly',
// 'add.scene' -- when its name is taken.
//
// The service refuses a name the package declares already, of any kind,
// rather than replacing that declaration without a word as it used to: a usage
// error whose data's `code` is 'exists', with a message naming what is there.
// That one refusal is a question for the user -- "replace it?" -- and the
// request is sent again with `replace: true` if they say so. Every other
// failure is reported as it is. No `vscode` import, so the decision can be
// tested on its own (see `declare.test.ts`); the editor passes its dialogs in.
//

/** The JSON-RPC error code of a usage error, as the service sends it (`USAGE_ERROR` in `operations.py`). */
export const USAGE_ERROR = -32002;

/** The `code` of a refusal to replace a declaration (`EXISTS` in the service's `operations.py`). */
export const EXISTS = 'exists';

/** Whether an error from the service is its refusal to replace what the package declares already. */
export function isExistsRefusal(error: any): boolean {
    return error?.code === USAGE_ERROR && error?.data?.code === EXISTS;
}

/** What `declare` needs from the editor: one question, and one report of a failure. */
export interface DeclareUi {
    /** Ask whether to replace what `message` says is there; true for yes. */
    confirmReplace(message: string): Thenable<boolean> | Promise<boolean>;
    /** Say why nothing was declared. */
    reportFailure(message: string): Thenable<unknown> | Promise<unknown>;
}

/**
 * Send a declaring request, asking the user before replacing anything.
 *
 * `send` makes the request, with `replace` as the request's `replace`. True
 * when something was declared; false when the user declined to replace, or
 * the request failed -- each said to the user once, here, so the caller only
 * has to not go on as if the object were there.
 */
export async function declare(send: (replace: boolean) => Promise<any>, ui: DeclareUi): Promise<boolean> {
    try {
        await send(false);
        return true;
    } catch (e: any) {
        if (!isExistsRefusal(e)) {
            await ui.reportFailure(messageOf(e));
            return false;
        }
        if (!(await ui.confirmReplace(messageOf(e)))) {
            return false;
        }
    }
    try {
        await send(true);
        return true;
    } catch (e: any) {
        await ui.reportFailure(messageOf(e));
        return false;
    }
}

function messageOf(error: any): string {
    const text = String(error?.message ?? error ?? 'The PartCAD service failed');
    // The service's own prefix, said once by the dialog's title instead.
    return text.replace(/^ERROR:\s*/, '');
}
