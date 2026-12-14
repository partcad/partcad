//
// PartCAD, 2026
//
// Licensed under Apache License, Version 2.0.
//
// The objects an ASSY file places, read off its text (see `assyReferences.ts`),
// and which object each resolves to (see `resourcePaths.ts`, the twin of
// PartCAD's `resolve_resource_path`, held to it through one table).
//

import * as assert from 'assert';
import * as fs from 'fs';
import * as os from 'os';
import * as path from 'path';
import * as vscode from 'vscode';

import { removeTemporary } from './temporary';

import { REFERENCE_KINDS, assyReferences, referencePattern } from '../../assyReferences';
import { AssyReferenceLinks, OPEN_REFERENCE } from '../../packageConfigNavigation';
import { ITEM_TYPE_ASSEMBLY, ITEM_TYPE_PART, ITEM_TYPE_SCENE } from '../../PartcadItem';
import { normalizeResourcePath } from '../../resourcePaths';

/** The lines of a file, joined as a file is. */
function file(...lines: string[]): string {
    return lines.join('\n');
}

const FIXTURE = path.join(__dirname, '..', '..', '..', 'src', 'test', 'fixtures', 'resourcePaths.json');

suite('References in ASSY files', () => {
    test('every node that places an object is found, with the package it names it in', () => {
        const text = file(
            'name: robot',
            'links:',
            '  - part: base',
            '    location: [[0, 0, 0], [0, 0, 1], 0]',
            '  - package: ../parts',
            '    part: "arm"',
            '    name: upper',
            '  - assembly: //pub/robotics:gripper # from the index',
            '    connect:',
            '      name: upper',
            '      part: not a reference, a field of connect',
            '  - links:',
            '      - part: wheel',
            '        package: /pub/std',
            '      - scene: tray',
        );
        assert.deepStrictEqual(
            assyReferences(text).map((reference) => [reference.kind, reference.value, reference.package]),
            [
                ['part', 'base', undefined],
                ['part', 'arm', '../parts'],
                ['assembly', '//pub/robotics:gripper', undefined],
                ['part', 'wheel', '/pub/std'],
                ['scene', 'tray', undefined],
            ],
        );
        const [base, arm, gripper] = assyReferences(text);
        assert.deepStrictEqual(base.span, { line: 2, start: 10, end: 14 });
        // Inside the quotes.
        assert.deepStrictEqual(arm.span, { line: 5, start: 11, end: 14 });
        assert.deepStrictEqual(gripper.span, { line: 7, start: 14, end: 36 });
    });

    test('a file that is one item is a node of its own', () => {
        assert.deepStrictEqual(
            assyReferences(file('part: bolt', 'location: [[0, 0, 0], [0, 0, 1], 0]')).map(
                (reference) => reference.value,
            ),
            ['bolt'],
        );
    });

    test("a block scalar's lines are text, whatever they look like", () => {
        const text = file(
            'links:',
            '  - part: bolt',
            '    description: |',
            '      part: this is prose',
            '      - part: and so is this',
            '  - part: nut',
        );
        assert.deepStrictEqual(
            assyReferences(text).map((reference) => reference.value),
            ['bolt', 'nut'],
        );
    });

    test('a reference a template makes names no one object, and a loop around nodes hides none', () => {
        const text = file(
            'links:',
            '{% for i in range(2) %}',
            '  - assembly: {{ D }}:link-{{ i }}',
            '  - part: bolt',
            '    package: "{{ pkg }}"',
            '  - part: washer',
            '{% endfor %}',
        );
        assert.deepStrictEqual(
            assyReferences(text).map((reference) => reference.value),
            ['washer'],
        );
    });

    test('a node names its object in its own package unless it says otherwise', () => {
        assert.strictEqual(referencePattern({ value: 'bolt' }), ':bolt');
        assert.strictEqual(referencePattern({ value: '//pub/std:bolt' }), '//pub/std:bolt');
        assert.strictEqual(referencePattern({ value: 'bolt', package: '../parts' }), '../parts:bolt');
        assert.strictEqual(
            normalizeResourcePath('//pub/a/b', referencePattern({ value: 'bolt', package: '../parts' })),
            '//pub/a/parts:bolt',
        );
    });

    test('a reference resolves to what PartCAD resolves it to', () => {
        // The same table 'tests/partcad_client/test_vscode_resource_paths.py' holds PartCAD to.
        const cases: { current: string; pattern: string; normalized: string }[] = JSON.parse(
            fs.readFileSync(FIXTURE, 'utf8'),
        );
        assert.ok(cases.length > 10);
        for (const { current, pattern, normalized } of cases) {
            assert.strictEqual(normalizeResourcePath(current, pattern), normalized, `${current} ${pattern}`);
        }
    });

    test('each reference in an open ASSY file is a link to the object it places', async () => {
        const directory = fs.mkdtempSync(path.join(os.tmpdir(), 'pc-assy-links-'));
        try {
            const assy = path.join(directory, 'robot.assy');
            fs.writeFileSync(assy, file('links:', '  - part: bolt', '  - package: ../parts', '    part: arm'));
            const document = await vscode.workspace.openTextDocument(vscode.Uri.file(assy));
            const unknown = new AssyReferenceLinks(() => undefined).provideDocumentLinks(document);
            assert.deepStrictEqual(
                unknown.map((link) => document.getText(link.range)),
                ['bolt', 'arm'],
            );
            const target = unknown[1].target!;
            assert.strictEqual(target.path, OPEN_REFERENCE);
            assert.deepStrictEqual(JSON.parse(decodeURIComponent(target.query)), [
                { file: vscode.Uri.file(assy).fsPath, kind: 'part', value: 'arm', package: '../parts' },
            ]);
            // Before the package it belongs to is known, the link says what it names as written.
            assert.strictEqual(unknown[1].tooltip, "Go to the part 'arm'");
            // Once it is, what it resolves to.
            const known = new AssyReferenceLinks(() => '//pub/robot/assemblies').provideDocumentLinks(document);
            assert.deepStrictEqual(
                known.map((link) => link.tooltip),
                ['Go to //pub/robot/assemblies:bolt', 'Go to //pub/robot/parts:arm'],
            );
        } finally {
            removeTemporary(directory);
        }
    });

    test('what a node places is a row the Explorer has', () => {
        assert.deepStrictEqual([...REFERENCE_KINDS], [ITEM_TYPE_PART, ITEM_TYPE_ASSEMBLY, ITEM_TYPE_SCENE]);
    });
});
