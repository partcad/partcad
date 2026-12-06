//
// PartCAD, 2026
//
// Licensed under Apache License, Version 2.0.
//
// Changing an object's type, with the editor replaced by a record of what was
// asked of it: nothing runs before the user says yes, the package is read again
// whether the conversion worked or not, what is handed back is the object as the
// Explorer lists it afterwards, and a type its kind is not converted into from
// the one it has is never asked about.
//

/* eslint-disable @typescript-eslint/naming-convention -- `item_path` is the daemon's spelling of the field. */

import * as assert from 'assert';

import { ConvertObjectContext, ConvertObjectUi, ObjectToConvert, convertObject } from '../../convertObject';

const CUBE: ObjectToConvert = {
    kind: 'part',
    name: 'cube',
    pkg: '//',
    itemPath: '/w/cube.py',
    config: { type: 'cadquery', item_path: '/w/cube.py' },
};

interface Recorded {
    asked: { message: string; detail: string }[];
    warned: string[];
    failed: string[];
    progress: string[];
    ran: { command: string; args: unknown[] }[];
}

/** A context whose editor answers ``yes`` and whose conversion throws ``failure``, if given. */
function harness(options: { yes?: boolean; failure?: Error; editing?: string; found?: ObjectToConvert } = {}) {
    const recorded: Recorded = { asked: [], warned: [], failed: [], progress: [], ran: [] };
    const ui: ConvertObjectUi = {
        confirm: async (message, detail) => {
            recorded.asked.push({ message, detail });
            return options.yes ?? true;
        },
        warn: async (message) => recorded.warned.push(message),
        error: async (message) => recorded.failed.push(message),
        progress: async (title, task) => {
            recorded.progress.push(title);
            return task();
        },
        run: async (command, ...args) => {
            recorded.ran.push({ command, args });
            if (command === 'partcad.convertObject' && options.failure) {
                throw options.failure;
            }
            return undefined;
        },
    };
    const context: ConvertObjectContext = {
        editing: () => options.editing,
        find: (kind, pkg, name) =>
            options.found && kind === options.found.kind && pkg === '//' && name === options.found.name
                ? options.found
                : undefined,
        ui,
    };
    return { recorded, context };
}

suite('Changing a type: converting', () => {
    test('asks first, with the issues of the pair, and then converts and reads the package again', async () => {
        const converted = { ...CUBE, itemPath: undefined, config: { type: 'step', item_path: '/w/cube.step' } };
        const { recorded, context } = harness({ found: converted });

        const result = await convertObject(CUBE, 'step', context);

        assert.strictEqual(recorded.asked.length, 1);
        assert.strictEqual(recorded.asked[0].message, "Convert 'cube' from CadQuery to STEP?");
        assert.ok(recorded.asked[0].detail.includes("Nothing reads 'cube.py' any more"));
        assert.deepStrictEqual(recorded.progress, ['Converting cube to STEP']);
        assert.deepStrictEqual(recorded.ran, [
            { command: 'partcad.convertObject', args: [{ kind: 'part', pkg: '//', name: 'cube', target: 'step' }] },
            { command: 'partcad.loadPackageContents', args: ['//'] },
        ]);
        assert.deepStrictEqual(result, converted);
    });

    test('declined, nothing runs and nothing is handed back', async () => {
        const { recorded, context } = harness({ yes: false });

        assert.strictEqual(await convertObject(CUBE, 'step', context), undefined);
        assert.strictEqual(recorded.asked.length, 1);
        assert.deepStrictEqual(recorded.ran, []);
    });

    // The daemon's refusal, as `pc convert part` prints it for a 'basic' part.
    test('failed, the package is read again all the same and the reason is shown', async () => {
        const { recorded, context } = harness({
            failure: new Error("Source file '/w/box.basic' does not exist for conversion."),
        });

        assert.strictEqual(await convertObject(CUBE, 'step', context), undefined);
        assert.deepStrictEqual(
            recorded.ran.map((call) => call.command),
            ['partcad.convertObject', 'partcad.loadPackageContents'],
        );
        assert.deepStrictEqual(recorded.failed, [
            "Could not convert 'cube' to STEP: Source file '/w/box.basic' does not exist for conversion.",
        ]);
    });

    test('while something is open in another application, it is refused before anything is asked', async () => {
        const { recorded, context } = harness({ editing: 'cube' });

        assert.strictEqual(await convertObject(CUBE, 'step', context), undefined);
        assert.strictEqual(recorded.asked.length, 0);
        assert.deepStrictEqual(recorded.ran, []);
        assert.strictEqual(recorded.warned.length, 1);
        assert.ok(recorded.warned[0].startsWith("'cube' is still open in another application."));
    });

    test('its own type, or none, is not a conversion', async () => {
        const { recorded, context } = harness();

        assert.strictEqual(await convertObject(CUBE, 'cadquery', context), undefined);
        assert.strictEqual(await convertObject({ kind: 'part', name: 'x', pkg: '//' }, 'step', context), undefined);
        assert.deepStrictEqual(recorded.asked, []);
        assert.deepStrictEqual(recorded.ran, []);
    });

    test('a part the Explorer no longer lists is handed back with the type it was given', async () => {
        const { context } = harness();

        const result = await convertObject(CUBE, 'stl', context);

        assert.strictEqual(result?.name, 'cube');
        assert.strictEqual(result?.config?.type, 'stl');
    });

    test('a sketch converts as a sketch, and is found again as one', async () => {
        const outline: ObjectToConvert = {
            kind: 'sketch',
            name: 'outline',
            pkg: '//',
            config: { type: 'dxf', item_path: '/w/outline.dxf' },
        };
        const converted = { ...outline, config: { type: 'svg', item_path: '/w/outline.svg' } };
        const { recorded, context } = harness({ found: converted });

        assert.deepStrictEqual(await convertObject(outline, 'svg', context), converted);
        // The sketch's own issues, not a part's.
        assert.ok(recorded.asked[0].detail.includes('is drawn again rather than copied'));
        assert.deepStrictEqual(recorded.ran[0], {
            command: 'partcad.convertObject',
            args: [{ kind: 'sketch', pkg: '//', name: 'outline', target: 'svg' }],
        });
    });

    test('an ASSY assembly is not converted, whoever asks, and nothing is asked', async () => {
        const { recorded, context } = harness();
        const robot: ObjectToConvert = { kind: 'assembly', name: 'robot', pkg: '//', config: { type: 'assy' } };

        assert.strictEqual(await convertObject(robot, 'urdf', context), undefined);
        assert.deepStrictEqual(recorded.asked, []);
        assert.deepStrictEqual(recorded.ran, []);
    });

    test('a URDF assembly converts into ASSY', async () => {
        const { recorded, context } = harness();
        const robot: ObjectToConvert = { kind: 'assembly', name: 'robot', pkg: '//', config: { type: 'urdf' } };

        assert.strictEqual((await convertObject(robot, 'assy', context))?.config?.type, 'assy');
        assert.strictEqual(recorded.asked[0].message, "Convert 'robot' from URDF to ASSY?");
    });
});
