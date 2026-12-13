//
// PartCAD, 2026
//
// Licensed under Apache License, Version 2.0.
//
// The Explorer's "Convert to" menu: on which rows it is, and which types it
// lists on each. A menu is declared once for every row, so the types a row can
// become travel on the row (`;convertTo:<type>` after its value, see
// `PartcadItem`) and each entry shows where its type is named.
//

import * as assert from 'assert';
import * as fs from 'fs';
import * as path from 'path';
import * as vscode from 'vscode';

import { CONVERT_TARGETS, OFFERED_TARGETS, typeLabel } from '../../conversions';
import { ITEM_TYPE_ASSEMBLY, ITEM_TYPE_PART, ITEM_TYPE_SKETCH, PartcadItem } from '../../PartcadItem';

type MenuEntry = { command?: string; submenu?: string; when?: string };

const manifest = JSON.parse(fs.readFileSync(path.join(__dirname, '..', '..', '..', 'package.json'), 'utf8'));
const menus: Record<string, MenuEntry[]> = manifest.contributes.menus;
const commands: { command: string; title: string }[] = manifest.contributes.commands;

/** A file in the folder the test window has open, or undefined without one. */
function inWorkspace(name: string): string | undefined {
    const folder = vscode.workspace.workspaceFolders?.[0]?.uri.fsPath;
    return folder === undefined ? undefined : path.join(folder, name);
}

function row(itemType: string, type: string, file: string | undefined, pkg = '//', extra: object = {}): PartcadItem {
    // eslint-disable-next-line @typescript-eslint/naming-convention -- the daemon's spelling of the field.
    const config = { name: 'thing', type, item_path: file, ...extra };
    return new PartcadItem(undefined, 'thing', pkg, config, undefined, itemType);
}

/** The types a row's "Convert to" menu lists: the entries whose clause its value matches. */
function listed(item: PartcadItem): string[] {
    return menus['partcad.submenu.convert']
        .filter((entry) => {
            const pattern = /viewItem =~ \/(.*)\/$/.exec(entry.when ?? '');
            return pattern !== null && new RegExp(pattern[1]).test(item.contextValue ?? '');
        })
        .map((entry) => entry.command!.substring('partcad.convertTo.'.length));
}

suite('The Explorer\'s "Convert to" menu', () => {
    test('has an entry for every type something can become, named as the confirmation names it', () => {
        const entries = menus['partcad.submenu.convert'];
        assert.deepStrictEqual(
            entries.map((entry) => entry.command),
            OFFERED_TARGETS.map((type) => `partcad.convertTo.${type}`),
        );
        for (const type of OFFERED_TARGETS) {
            const command = commands.find((entry) => entry.command === `partcad.convertTo.${type}`);
            assert.strictEqual(command?.title, typeLabel(type), type);
        }
    });

    test('is on every row that can become something, and on no other', () => {
        const entry = menus['view/item/context'].find((menu) => menu.submenu === 'partcad.submenu.convert');
        assert.ok(entry?.when?.includes('viewItem =~ /;convertTo:/'), entry?.when);
    });

    test('is not in the Command Palette, where there is no row to convert', () => {
        for (const type of OFFERED_TARGETS) {
            const hidden = menus.commandPalette.find((menu) => menu.command === `partcad.convertTo.${type}`);
            assert.strictEqual(hidden?.when, 'false', type);
        }
    });

    test('every clause compares the value before the tokens, never the whole of it', () => {
        // `viewItem == part` would stop matching a part the moment it can be
        // converted into something, which is most of them.
        const whens = Object.values(menus).flatMap((entries) => entries.map((entry) => entry.when ?? ''));
        for (const when of whens) {
            assert.ok(!/viewItem\s*[!=]=/.test(when), when);
        }
    });

    test('lists what each kind of object can become, after the value every other menu reads', function () {
        const step = inWorkspace('a.step');
        if (step === undefined) {
            this.skip();
        }
        const part = row(ITEM_TYPE_PART, 'step', step);
        assert.ok(part.contextValue?.startsWith('part;convertTo:'), part.contextValue);
        assert.deepStrictEqual(
            listed(part),
            CONVERT_TARGETS.part.map((target) => target.type).filter((type) => type !== 'step'),
        );
        assert.deepStrictEqual(listed(row(ITEM_TYPE_SKETCH, 'dxf', inWorkspace('a.dxf'))), ['svg']);
        assert.deepStrictEqual(listed(row(ITEM_TYPE_SKETCH, 'basic', undefined)), ['svg', 'dxf']);
        assert.deepStrictEqual(listed(row(ITEM_TYPE_ASSEMBLY, 'urdf', inWorkspace('robot.urdf'))), ['assy']);
    });

    test('lists nothing for what is not converted from here', () => {
        assert.deepStrictEqual(listed(row(ITEM_TYPE_ASSEMBLY, 'assy', inWorkspace('robot.assy'))), []);
        assert.deepStrictEqual(listed(row(ITEM_TYPE_PART, 'basic', undefined)), []);
        assert.deepStrictEqual(listed(row(ITEM_TYPE_PART, 'step', '/nowhere/a.step', '//dep')), []);
        assert.deepStrictEqual(
            listed(row(ITEM_TYPE_PART, 'cadquery', inWorkspace('a.py'), '//', { parameters: { width: {} } })),
            [],
        );
        assert.strictEqual(row(ITEM_TYPE_ASSEMBLY, 'assy', inWorkspace('robot.assy')).contextValue, 'assembly');
    });
});
