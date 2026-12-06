//
// PartCAD, 2026
//
// Licensed under Apache License, Version 2.0.
//
// The Inspector's part type: which types it offers, which parts it offers them
// for, and what it warns about for each pair. Which targets there are and the
// files they are written as are held to PartCAD's own tables on the Python side
// (`tests/partcad_client/test_vscode_part_conversions.py`); this is what is made
// of them.
//
// The pairs the issues are checked for are ones a conversion was run for while
// the table was written (`pc convert part` on a scratch package): a script, an
// STL and an alias into STEP, OBJ and three.js among them. What it did is in the
// comment above each test.
//

import * as assert from 'assert';

import {
    CONVERSION_ISSUES,
    Conversion,
    ConversionIssue,
    MESH_TYPES,
    NATIVE_CAD_TYPES,
    PART_CONVERT_TARGETS,
    SCRIPT_TYPES,
    conversionIssues,
    conversionOutput,
    conversionQuestion,
    conversionRows,
    partTypeLabel,
    partTypeOptions,
    whyNotConvertible,
} from '../../partConversions';

const TARGETS = PART_CONVERT_TARGETS.map((target) => target.type);

function issues(from: string, to: string, extra: Partial<Conversion> = {}): string[] {
    return conversionIssues({ name: 'cube', from, to, file: '/w/pkg/cube.file', ...extra });
}

function has(list: string[], fragment: string): boolean {
    return list.some((issue) => issue.includes(fragment));
}

suite('Inspector part type: the types offered', () => {
    test('a part of a type it can be converted into is offered every target, its own among them once', () => {
        assert.deepStrictEqual(partTypeOptions('step'), TARGETS);
        assert.deepStrictEqual(partTypeOptions('gltf'), TARGETS);
    });

    test('any other part is offered its own type first, then every target', () => {
        assert.deepStrictEqual(partTypeOptions('cadquery'), ['cadquery', ...TARGETS]);
        assert.deepStrictEqual(partTypeOptions('alias'), ['alias', ...TARGETS]);
        assert.deepStrictEqual(partTypeOptions('//pkg:mytype'), ['//pkg:mytype', ...TARGETS]);
    });

    test('the targets are the formats `pc convert part -t` takes, each once', () => {
        assert.deepStrictEqual(
            [...TARGETS].sort(),
            ['3mf', 'brep', 'gltf', 'iges', 'obj', 'step', 'stl', 'threejs'].sort(),
        );
        assert.strictEqual(new Set(TARGETS).size, TARGETS.length);
    });

    test('a type is called what "Add part" calls it, and by its own name otherwise', () => {
        assert.strictEqual(partTypeLabel('step'), 'STEP');
        assert.strictEqual(partTypeLabel('cadquery'), 'CadQuery');
        assert.strictEqual(partTypeLabel('sldprt'), 'SolidWorks');
        assert.strictEqual(partTypeLabel('threejs'), 'three.js JSON');
        assert.strictEqual(partTypeLabel('alias'), 'alias');
    });
});

suite('Inspector part type: which parts may be converted', () => {
    const inWorkspace = (file: string) => file.startsWith('/w/');

    test('a part with a file in the workspace may', () => {
        assert.strictEqual(
            whyNotConvertible({ pkg: '//', type: 'cadquery', file: '/w/cube.py' }, inWorkspace),
            undefined,
        );
        assert.strictEqual(
            whyNotConvertible({ pkg: '//sub', type: 'step', file: '/w/sub/a.step' }, inWorkspace),
            undefined,
        );
    });

    // `pc convert part box -t step` on a 'basic' part: "Source file '.../box.basic'
    // does not exist for conversion." An 'extrude' has no file either.
    test('a part with no file of its own may not, and says why', () => {
        const reason = whyNotConvertible({ pkg: '//', type: 'basic' }, inWorkspace);
        assert.ok(reason?.includes("'basic'"), reason);
        assert.ok(whyNotConvertible({ pkg: '//', type: 'extrude' }, inWorkspace));
    });

    test("a part of a package the workspace imports may not: it is somebody else's", () => {
        const reason = whyNotConvertible(
            { pkg: '//pub/std', type: 'step', file: '/home/u/.partcad/git/x/a.step' },
            inWorkspace,
        );
        assert.ok(reason?.includes('imports'), reason);
    });

    test("an alias or an enrich may, in the workspace's own package, from what it points at", () => {
        assert.strictEqual(whyNotConvertible({ pkg: '//', type: 'alias' }, inWorkspace), undefined);
        assert.strictEqual(whyNotConvertible({ pkg: '//', type: 'enrich' }, inWorkspace), undefined);
        assert.ok(whyNotConvertible({ pkg: '//pub/std', type: 'alias' }, inWorkspace));
    });

    test('a part with no type may not', () => {
        assert.ok(whyNotConvertible({ pkg: '//', type: undefined, file: '/w/a.step' }, inWorkspace));
    });
});

suite('Inspector part type: the issues of a pair', () => {
    // Converted: 'cube.step' written beside 'cube.py', the declaration's type
    // and path rewritten, 'parameters:' left as they were -- and doing nothing
    // on a STEP part.
    test('a script into STEP: the script, its parameters, and the files', () => {
        const found = issues('cadquery', 'step', { file: '/w/pkg/cube.py', parameters: ['width', 'height'] });
        assert.ok(has(found, "The script stops being run: 'cube' becomes a fixed shape, made once from 'cube.py'"));
        assert.ok(has(found, 'Its parameters (width, height) stay declared'));
        assert.ok(has(found, "'cube;width=...'"));
        assert.ok(has(found, "A file called 'cube.step' is written"));
        assert.ok(has(found, "Nothing reads 'cube.py' any more"));
        assert.ok(
            has(
                found,
                "comments written inside it are lost, and defaults PartCAD filled in (such as 'manufacturable: true')",
            ),
        );
        assert.ok(has(found, "('face:12')"));
        assert.ok(!has(found, 'triangles'), 'nothing about meshes for a solid into a solid');
    });

    test('a script that declares no parameters is told nothing about them', () => {
        assert.ok(!has(issues('cadquery', 'step', { parameters: [] }), 'parameters'));
    });

    // An STL part declaring parameters: they never did anything, and still do not.
    test('an STL into STEP: triangles stay triangles, and parameters are not its to lose', () => {
        const found = issues('stl', 'step', { parameters: ['width'] });
        assert.ok(has(found, 'The triangles do not become curved surfaces again'));
        assert.ok(!has(found, 'parameters'));
        assert.ok(!has(found, 'script'));
    });

    // Converted, and loaded back: "unknown part type 'threejs' for 'cube'".
    test('anything into three.js: first of all, it no longer loads', () => {
        for (const from of ['cadquery', 'stl', 'step', 'alias']) {
            const found = issues(from, 'threejs');
            assert.ok(found[0].startsWith('PartCAD cannot read a three.js JSON file back'), from);
        }
    });

    // Converted from a CadQuery script and from an STL, and loaded back: "//:cube
    // is not a solid: it holds no solid; it has faces that belong to no solid".
    test('anything into OBJ: first of all, it is no longer a solid', () => {
        for (const from of ['cadquery', 'stl']) {
            assert.ok(issues(from, 'obj')[0].includes('rather than a solid'), from);
        }
    });

    test('a solid into a mesh: tessellated, and its faces and edges gone', () => {
        const found = issues('step', 'stl');
        assert.ok(has(found, 'Curved surfaces become flat triangles'));
        assert.ok(has(found, 'Its faces and edges are lost as such'));
        assert.ok(has(found, 'An STL file holds triangles and nothing else'));
        assert.ok(!has(found, "('face:12')"), 'said more strongly above');
    });

    test('a mesh into another mesh is not told it is being tessellated', () => {
        const found = issues('stl', '3mf');
        assert.ok(!has(found, 'Curved surfaces'));
        assert.ok(!has(found, 'faces and edges'));
    });

    // Converted 'wide', an alias of ':cube;width=40': 'wide.py' copied in beside
    // 'wide.step', the declaration a STEP part's with width defaulting to 40.
    test('an alias: it stops following, and a copy of its source is written', () => {
        const found = conversionIssues({ name: 'wide', from: 'alias', to: 'step' });
        assert.ok(has(found, "'wide' stops following the part it points at"));
        assert.ok(has(found, 'A copy of the file that part is made from is written into this package'));
        assert.ok(!has(found, 'Nothing reads'), 'an alias has no file of its own to leave behind');
    });

    test('a native CAD document: the link to it is lost, named as "Add part" names it', () => {
        assert.ok(NATIVE_CAD_TYPES.includes('sldprt'));
        const found = issues('sldprt', 'step', { file: 'C:\\work\\bracket.SLDPRT' });
        assert.ok(has(found, "The link to the SolidWorks document is lost: what is saved in 'bracket.SLDPRT'"));
    });

    test("a package's own type: that package no longer makes it", () => {
        assert.ok(has(issues('//pkg:mytype', 'step'), "The package that implements '//pkg:mytype'"));
        assert.ok(!has(issues('step', 'brep'), 'The package that implements'));
    });

    // Converted to glTF: 'cube.json' and 'cube.bin' written.
    test('glTF and three.js are written as JSON', () => {
        assert.strictEqual(conversionOutput('cube', 'gltf'), 'cube.json');
        assert.strictEqual(conversionOutput('cube', 'threejs'), 'cube.json');
        assert.strictEqual(conversionOutput('cube', 'step'), 'cube.step');
        assert.ok(has(issues('stl', 'gltf'), "It is written as 'cube.json', with its buffers in 'cube.bin'"));
    });

    test('every row fills in everything it names, for every pair it can be asked about', () => {
        const sources = [
            ...SCRIPT_TYPES,
            ...MESH_TYPES,
            'step',
            'brep',
            'iges',
            'alias',
            'enrich',
            'kicad',
            'sldprt',
            'pointcloud',
            ':mine',
        ];
        for (const from of sources) {
            for (const to of TARGETS) {
                for (const file of [undefined, '/w/a.x']) {
                    const found = conversionIssues({ name: 'a', from, to, file, parameters: ['p'] });
                    assert.ok(found.length > 0, `${from} -> ${to}`);
                    for (const issue of found) {
                        assert.ok(!/\{\w+\}/.test(issue), `${from} -> ${to}: ${issue}`);
                    }
                }
            }
        }
    });

    test('every row is reached by some pair, and none is there twice', () => {
        const sources = [...SCRIPT_TYPES, ...MESH_TYPES, 'step', 'alias', 'kicad', 'sldprt', 'pointcloud', ':mine'];
        const reached = new Set<ConversionIssue>();
        for (const from of sources) {
            for (const to of TARGETS) {
                conversionRows({ name: 'a', from, to, file: '/w/a.x', parameters: ['p'] }).forEach((row) =>
                    reached.add(row),
                );
            }
        }
        for (const row of CONVERSION_ISSUES) {
            assert.ok(reached.has(row), `never shown: ${row.issue}`);
        }
        assert.strictEqual(new Set(CONVERSION_ISSUES.map((row) => row.issue)).size, CONVERSION_ISSUES.length);
    });
});

suite('Inspector part type: the question', () => {
    test('names the part and both types, and lists the issues', () => {
        const { message, detail } = conversionQuestion({
            name: 'cube',
            from: 'cadquery',
            to: 'step',
            file: '/w/cube.py',
        });
        assert.strictEqual(message, "Convert 'cube' from CadQuery to STEP?");
        assert.ok(detail.startsWith('Potential issues:'));
        const bullets = detail.split('\n\n').filter((paragraph) => paragraph.startsWith('\u2022 '));
        assert.deepStrictEqual(
            bullets.map((bullet) => bullet.substring(2)),
            conversionIssues({ name: 'cube', from: 'cadquery', to: 'step', file: '/w/cube.py' }),
        );
        assert.ok(detail.endsWith("restoring 'partcad.yaml' takes the part back."));
    });
});
