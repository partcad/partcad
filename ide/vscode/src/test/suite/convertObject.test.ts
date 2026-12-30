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

/**
 * A context whose editor answers ``yes``, whose conversion throws ``failure``
 * and whose reading of a package throws ``unreadable``, if given, and that asks
 * ``whyNot`` of the object as its package declares it now, if given. Each read
 * of the package lists it, unless ``unlisted``: then it answers without a
 * listing, as the daemon does for a package it cannot load, and the Explorer
 * keeps the rows it had.
 */
function harness(
    options: {
        yes?: boolean;
        failure?: Error;
        unreadable?: Error;
        unlisted?: boolean;
        editing?: string;
        found?: ObjectToConvert;
        whyNot?: (object: ObjectToConvert) => string | undefined;
    } = {},
) {
    const recorded: Recorded = { asked: [], warned: [], failed: [], progress: [], ran: [] };
    let listings = 0;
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
            if (command === 'partcad.loadPackageContents' && options.unreadable) {
                throw options.unreadable;
            }
            if (command === 'partcad.loadPackageContents' && !options.unlisted) {
                listings += 1;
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
        whyNot: options.whyNot,
        listed: () => listings,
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

    test('failed, and the package not read again either, the failure of the conversion is the one shown', async () => {
        const { recorded, context } = harness({
            failure: new Error('the render failed'),
            unreadable: new Error('the connection was lost'),
        });

        assert.strictEqual(await convertObject(CUBE, 'step', context), undefined);
        assert.deepStrictEqual(recorded.failed, ["Could not convert 'cube' to STEP: the render failed"]);
    });

    test('converted, but the package not read again, it says so and hands back what it converted', async () => {
        const { recorded, context } = harness({ unreadable: new Error('the connection was lost') });

        const result = await convertObject(CUBE, 'step', context);

        assert.strictEqual(result?.config?.type, 'step');
        assert.deepStrictEqual(recorded.failed, [
            "Converted 'cube' to STEP, but could not read // again: the connection was lost",
        ]);
    });

    // 'partcad.yaml' broken after the conversion wrote it: the daemon says it
    // cannot load the package and answers all the same, and the row the
    // Explorer still has is the one from before.
    test('converted, but the package not listed again, the row from before is not handed back', async () => {
        const { recorded, context } = harness({ found: CUBE, unlisted: true });

        const result = await convertObject(CUBE, 'step', context);

        assert.strictEqual(result?.config?.type, 'step');
        // Nor the file it named: the conversion wrote the object to a file of
        // its own, and an inspection opens what this names beside the viewer.
        assert.strictEqual(result?.itemPath, undefined);
        assert.strictEqual(result?.config?.item_path, undefined);
        assert.deepStrictEqual(recorded.failed, [
            "Converted 'cube' to STEP, but could not read // again: it did not load (the PartCAD output says why)",
        ]);
    });

    test('asked of the object as it is declared now, a package that is not listed again converts nothing', async () => {
        const { recorded, context } = harness({ found: CUBE, unlisted: true, whyNot: () => undefined });

        assert.strictEqual(await convertObject(CUBE, 'step', context), undefined);
        assert.deepStrictEqual(
            recorded.ran.map((call) => call.command),
            ['partcad.loadPackageContents'],
        );
        assert.deepStrictEqual(recorded.asked, []);
        assert.deepStrictEqual(recorded.failed, [
            "Could not convert 'cube': // could not be read again: it did not load (the PartCAD output says why)",
        ]);
    });

    // A script that declared no parameters when the Details drawer drew its list,
    // and does now: converted, it would be one fixed shape at their defaults.
    test('asked of the object as it is declared now, a script given parameters since is not converted', async () => {
        const now: ObjectToConvert = {
            ...CUBE,
            config: { ...CUBE.config, parameters: { width: { type: 'int', default: 10 } } },
        };
        const { recorded, context } = harness({
            found: now,
            whyNot: (object) =>
                Object.keys(object.config?.parameters ?? {}).length
                    ? 'Its parameters (width) make it what it is.'
                    : undefined,
        });

        assert.strictEqual(await convertObject(CUBE, 'step', context), undefined);
        assert.deepStrictEqual(
            recorded.ran.map((call) => call.command),
            ['partcad.loadPackageContents'],
        );
        assert.deepStrictEqual(recorded.asked, []);
        assert.deepStrictEqual(recorded.warned, [
            "'cube' is not converted: Its parameters (width) make it what it is.",
        ]);
    });

    test('asked of the object as it is declared now, one still offered is converted from what it is now', async () => {
        const now: ObjectToConvert = { ...CUBE, config: { type: 'build123d', item_path: '/w/cube.py' } };
        const { recorded, context } = harness({ found: now, whyNot: () => undefined });

        await convertObject(CUBE, 'step', context);

        assert.strictEqual(recorded.asked[0].message, "Convert 'cube' from build123d to STEP?");
        assert.deepStrictEqual(
            recorded.ran.map((call) => call.command),
            ['partcad.loadPackageContents', 'partcad.convertObject', 'partcad.loadPackageContents'],
        );
    });

    test('one its package no longer declares is not converted', async () => {
        const { recorded, context } = harness({ whyNot: () => undefined });

        assert.strictEqual(await convertObject(CUBE, 'step', context), undefined);
        assert.deepStrictEqual(recorded.asked, []);
        assert.deepStrictEqual(recorded.warned, ["'cube' is not converted: // no longer declares it."]);
    });

    test('while something is edited in another application, it is refused before anything is asked', async () => {
        const { recorded, context } = harness({ editing: 'cube' });

        assert.strictEqual(await convertObject(CUBE, 'step', context), undefined);
        assert.strictEqual(recorded.asked.length, 0);
        assert.deepStrictEqual(recorded.ran, []);
        assert.strictEqual(recorded.warned.length, 1);
        assert.ok(recorded.warned[0].startsWith("'cube' is still being edited in another application."));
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
