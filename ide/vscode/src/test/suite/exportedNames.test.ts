//
// PartCAD, 2026
//
// Licensed under Apache License, Version 2.0.
//
// What a file a run kept is written as when "Save to ..." writes it, and which
// names it refuses: 'exportedNames.ts', the TypeScript twin of
// 'partcad_utils.exported_names', held to the table PartCAD answers too
// ('src/test/fixtures/exportedNames.json'; the Python half is
// 'tests/partcad_utils/test_vscode_exported_names.py').
//

import * as assert from 'assert';
import * as fs from 'fs';
import * as path from 'path';

import * as names from '../../common/exportedNames';

const FIXTURE = path.join(__dirname, '..', '..', '..', 'src', 'test', 'fixtures', 'exportedNames.json');

interface ProblemCase {
    name: unknown;
    onePart: boolean;
    problem?: string | null;
}

interface WrittenCase {
    stem: string;
    kind: string;
    name: string;
    written: string;
}

interface KindCase {
    kind: unknown;
    problem: string | null;
}

interface CollisionCase {
    names: string[];
    problem: string | null;
}

const TABLE: {
    problem: ProblemCase[];
    single: WrittenCase[];
    whole: WrittenCase[];
    kind: KindCase[];
    collision: CollisionCase[];
} = JSON.parse(fs.readFileSync(FIXTURE, 'utf8'));

suite('The names "Save to ..." writes a run\'s files under', () => {
    for (const c of TABLE.problem) {
        test(`${JSON.stringify(c.name)?.slice(0, 40)}${c.onePart ? ' as one part' : ''}`, () => {
            // One wording on every platform (review T14 of stage 8 part B1).
            assert.strictEqual(names.problem(c.name, c.onePart) ?? null, c.problem ?? null);
        });
    }

    for (const c of TABLE.single) {
        test(`one file '${c.name}' kept as '${c.kind}' is '${c.written}'`, () => {
            assert.strictEqual(names.single(c.stem, c.kind, c.name), c.written);
        });
    }

    for (const c of TABLE.kind) {
        test(`'${String(c.kind)}' as the type of a kept file`, () => {
            assert.strictEqual(names.kindProblem(c.kind) ?? null, c.problem);
        });
    }

    for (const c of TABLE.collision) {
        test(`${c.names.join(', ')} in one answer`, () => {
            assert.strictEqual(names.collision(c.names) ?? null, c.problem);
        });
    }

    for (const c of TABLE.whole) {
        test(`'${c.name}' of a directory kept as '${c.kind}' is '${c.written}'`, () => {
            assert.strictEqual(names.whole(c.stem, c.kind, c.name), c.written);
        });
    }
});
