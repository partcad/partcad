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
    /** Say why nothing was declared, or that it is not known whether anything was. */
    reportFailure(message: string): Thenable<unknown> | Promise<unknown>;
}

/**
 * How a declaring request ended.
 *
 * `refused` is what the service said, or the user's "no": nothing was
 * declared. `unknown` is a request that got no answer -- the connection
 * closed, the service stopped -- which may have been declared before it did.
 * Only `refused` lets a caller take away what it wrote for the object.
 */
export type Declared = 'declared' | 'refused' | 'unknown';

/** Whether an error is the service's own answer -- a usage error -- rather than no answer at all. */
function answered(error: any): boolean {
    return error?.code === USAGE_ERROR;
}

/**
 * Send a declaring request, asking the user before replacing anything.
 *
 * `send` makes the request, with `replace` as the request's `replace`. Every
 * failure is said to the user once, here, so the caller only has to not go
 * on as if the object were there.
 */
export async function declare(send: (replace: boolean) => Promise<any>, ui: DeclareUi): Promise<Declared> {
    try {
        await send(false);
        return 'declared';
    } catch (e: any) {
        if (!isExistsRefusal(e)) {
            return failed(e, ui);
        }
        if (!(await ui.confirmReplace(messageOf(e)))) {
            return 'refused';
        }
    }
    try {
        await send(true);
        return 'declared';
    } catch (e: any) {
        return failed(e, ui);
    }
}

async function failed(error: any, ui: DeclareUi): Promise<Declared> {
    if (answered(error)) {
        await ui.reportFailure(messageOf(error));
        return 'refused';
    }
    await ui.reportFailure(`${messageOf(error)} -- the PartCAD service gave no answer, so it may have been added.`);
    return 'unknown';
}

function messageOf(error: any): string {
    const text = String(error?.message ?? error ?? 'The PartCAD service failed');
    // The service's own prefix, said once by the dialog's title instead.
    return text.replace(/^ERROR:\s*/, '');
}
