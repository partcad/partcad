//
// PartCAD, 2026
//
// Licensed under Apache License, Version 2.0.
//
// Changing an object's type: which types are offered, which objects they are
// offered for, and what is warned about for each pair. Which targets there are
// and the files they are written as are held to PartCAD's own tables on the
// Python side (`tests/partcad_client/test_vscode_conversions.py`); this is what
// is made of them.
//
// The pairs the issues are checked for are ones a conversion was run for while
// the tables were written (`pc convert part|sketch|assembly` on a scratch
// package): a script, an STL and an alias into STEP, OBJ and three.js among
// them, a basic sketch and an alias of one into SVG and DXF. What it did is in
// the comment above each test.
//

/* eslint-disable @typescript-eslint/naming-convention -- `item_path` is the daemon's spelling of the field. */

import * as assert from 'assert';

import {
    ASSEMBLY_CONVERSION_ISSUES,
    CONVERSION_ISSUES,
    CONVERT_TO_TOKEN,
    Conversion,
    ConversionIssue,
    ConvertKind,
    MESH_TYPES,
    NATIVE_CAD_TYPES,
    OFFERED_TARGETS,
    PART_CONVERT_TARGETS,
    SCRIPT_TYPES,
    SKETCH_CONVERT_TARGETS,
    conversionIssues,
    conversionOutput,
    conversionQuestion,
    conversionRows,
    convertTargets,
    convertToTokens,
    typeLabel,
    typeOptions,
    whyNotConvertible,
} from '../../conversions';

const TARGETS = PART_CONVERT_TARGETS.map((target) => target.type);
const SKETCH_TARGETS = SKETCH_CONVERT_TARGETS.map((target) => target.type);

const inWorkspace = (file: string) => file.startsWith('/w/');

function issues(from: string, to: string, extra: Partial<Conversion> = {}): string[] {
    return conversionIssues({ kind: 'part', name: 'cube', from, to, file: '/w/pkg/cube.file', ...extra });
}

function sketchIssues(from: string, to: string, extra: Partial<Conversion> = {}): string[] {
    return conversionIssues({ kind: 'sketch', name: 'outline', from, to, file: '/w/pkg/outline.file', ...extra });
}

function has(list: string[], fragment: string): boolean {
    return list.some((issue) => issue.includes(fragment));
}

suite('Changing a type: the types offered', () => {
    test('a part of a type it can be converted into is offered every target, its own among them once', () => {
        assert.deepStrictEqual(typeOptions('part', 'step'), TARGETS);
        assert.deepStrictEqual(typeOptions('part', 'gltf'), TARGETS);
        assert.deepStrictEqual(convertTargets('part', 'step'), TARGETS.slice(1));
    });

    test('any other part is offered its own type first, then every target', () => {
        assert.deepStrictEqual(typeOptions('part', 'cadquery'), ['cadquery', ...TARGETS]);
        assert.deepStrictEqual(typeOptions('part', 'alias'), ['alias', ...TARGETS]);
        assert.deepStrictEqual(typeOptions('part', '//pkg:mytype'), ['//pkg:mytype', ...TARGETS]);
    });

    test('a sketch is offered SVG and DXF', () => {
        assert.deepStrictEqual(typeOptions('sketch', 'svg'), ['svg', 'dxf']);
        assert.deepStrictEqual(typeOptions('sketch', 'basic'), ['basic', 'svg', 'dxf']);
        assert.deepStrictEqual(convertTargets('sketch', 'dxf'), ['svg']);
    });

    test('a URDF assembly is offered ASSY, and an ASSY assembly nothing at all', () => {
        assert.deepStrictEqual(convertTargets('assembly', 'urdf'), ['assy']);
        assert.deepStrictEqual(convertTargets('assembly', 'assy'), []);
        assert.deepStrictEqual(convertTargets('assembly', 'alias'), []);
    });

    test('the targets are the formats `pc convert -t` takes, each once', () => {
        assert.deepStrictEqual(
            [...TARGETS].sort(),
            ['3mf', 'brep', 'gltf', 'iges', 'obj', 'step', 'stl', 'threejs'].sort(),
        );
        assert.strictEqual(new Set(TARGETS).size, TARGETS.length);
        assert.deepStrictEqual(SKETCH_TARGETS, ['svg', 'dxf']);
    });

    test('the menu has an entry for every type something can become, and none for URDF', () => {
        assert.deepStrictEqual(OFFERED_TARGETS, [...TARGETS, 'svg', 'dxf', 'assy']);
    });

    test('a type is called what "Add part" calls it, and by its own name otherwise', () => {
        assert.strictEqual(typeLabel('step'), 'STEP');
        assert.strictEqual(typeLabel('cadquery'), 'CadQuery');
        assert.strictEqual(typeLabel('sldprt'), 'SolidWorks');
        assert.strictEqual(typeLabel('threejs'), 'three.js JSON');
        assert.strictEqual(typeLabel('urdf'), 'URDF');
        assert.strictEqual(typeLabel('alias'), 'alias');
    });
});

suite('Changing a type: which objects may be converted', () => {
    test('a part with a file in the workspace may', () => {
        assert.strictEqual(
            whyNotConvertible({ kind: 'part', pkg: '//', type: 'cadquery', file: '/w/cube.py' }, inWorkspace),
            undefined,
        );
        assert.strictEqual(
            whyNotConvertible({ kind: 'part', pkg: '//sub', type: 'step', file: '/w/sub/a.step' }, inWorkspace),
            undefined,
        );
    });

    // `pc convert part box -t step` on a 'basic' part: "Source file '.../box.basic'
    // does not exist for conversion." An 'extrude' has no file either.
    test('a part with no file of its own may not, and says why', () => {
        const reason = whyNotConvertible({ kind: 'part', pkg: '//', type: 'basic' }, inWorkspace);
        assert.ok(reason?.includes("'basic'"), reason);
        assert.ok(whyNotConvertible({ kind: 'part', pkg: '//', type: 'extrude' }, inWorkspace));
    });

    test("a part of a package the workspace imports may not: it is somebody else's", () => {
        const reason = whyNotConvertible(
            { kind: 'part', pkg: '//pub/std', type: 'step', file: '/home/u/.partcad/git/x/a.step' },
            inWorkspace,
        );
        assert.ok(reason?.includes('imports'), reason);
    });

    test("an alias or an enrich may, in the workspace's own package, from what it points at", () => {
        assert.strictEqual(whyNotConvertible({ kind: 'part', pkg: '//', type: 'alias' }, inWorkspace), undefined);
        assert.strictEqual(whyNotConvertible({ kind: 'part', pkg: '//', type: 'enrich' }, inWorkspace), undefined);
        assert.ok(whyNotConvertible({ kind: 'part', pkg: '//pub/std', type: 'alias' }, inWorkspace));
    });

    test('an object with no type may not', () => {
        assert.ok(whyNotConvertible({ kind: 'part', pkg: '//', type: undefined, file: '/w/a.step' }, inWorkspace));
    });

    // Converted, a script's parameters stayed declared and did nothing: the
    // shape was made once, at their defaults.
    test('a script, a package type, an alias or an enrich that declares parameters may not, and names them', () => {
        for (const type of ['cadquery', 'build123d', 'scad', '//pkg:gear', 'alias', 'enrich']) {
            const reason = whyNotConvertible(
                { kind: 'part', pkg: '//', type, file: '/w/cube.py', parameters: ['width', 'height'] },
                inWorkspace,
            );
            assert.ok(reason?.includes('(width, height)'), `${type}: ${reason}`);
            assert.ok(reason?.includes("'pc convert part'"), reason);
        }
        for (const type of ['basic', 'cadquery', 'alias']) {
            assert.ok(
                whyNotConvertible({ kind: 'sketch', pkg: '//', type, parameters: ['d'] }, inWorkspace),
                `sketch ${type}`,
            );
        }
    });

    test('a file that declares parameters may: they never made it anything', () => {
        assert.strictEqual(
            whyNotConvertible(
                { kind: 'part', pkg: '//', type: 'stl', file: '/w/a.stl', parameters: ['width'] },
                inWorkspace,
            ),
            undefined,
        );
    });

    // `pc convert sketch disc -t svg` on 'disc: {type: basic, circle: 5}' drew
    // the circle into 'disc.svg'.
    test("a sketch PartCAD draws may, in the workspace's own package, with no file of its own", () => {
        assert.strictEqual(whyNotConvertible({ kind: 'sketch', pkg: '//', type: 'basic' }, inWorkspace), undefined);
        assert.ok(whyNotConvertible({ kind: 'sketch', pkg: '//pub/std', type: 'basic' }, inWorkspace));
        assert.strictEqual(
            whyNotConvertible({ kind: 'sketch', pkg: '//sub', type: 'dxf', file: '/w/sub/a.dxf' }, inWorkspace),
            undefined,
        );
    });

    test('an ASSY assembly may not, and says it is not converted here; a URDF one may', () => {
        const reason = whyNotConvertible(
            { kind: 'assembly', pkg: '//', type: 'assy', file: '/w/robot.assy' },
            inWorkspace,
        );
        assert.ok(reason?.includes("PartCAD's own"), reason);
        assert.ok(
            whyNotConvertible({ kind: 'assembly', pkg: '//', type: 'alias' }, inWorkspace)?.includes("an 'alias'"),
        );
        assert.strictEqual(
            whyNotConvertible({ kind: 'assembly', pkg: '//', type: 'urdf', file: '/w/robot.urdf' }, inWorkspace),
            undefined,
        );
    });
});

suite('Changing a type: the Explorer row', () => {
    test('carries a token per type it can become, after nothing else', () => {
        assert.strictEqual(
            convertToTokens('sketch', { pkg: '//', config: { type: 'svg', item_path: '/w/a.svg' } }, inWorkspace),
            `${CONVERT_TO_TOKEN}dxf`,
        );
        assert.strictEqual(
            convertToTokens('assembly', { pkg: '//', config: { type: 'urdf', item_path: '/w/r.urdf' } }, inWorkspace),
            `${CONVERT_TO_TOKEN}assy`,
        );
        const part = convertToTokens(
            'part',
            { pkg: '//', config: { type: 'step', item_path: '/w/a.step' } },
            inWorkspace,
        );
        assert.strictEqual(
            part,
            TARGETS.slice(1)
                .map((type) => CONVERT_TO_TOKEN + type)
                .join(''),
        );
    });

    test('carries none when it is not offered a conversion', () => {
        const none = (kind: ConvertKind, config: Record<string, unknown>, pkg = '//') =>
            convertToTokens(kind, { pkg, config }, inWorkspace);
        assert.strictEqual(none('assembly', { type: 'assy', item_path: '/w/r.assy' }), '');
        assert.strictEqual(none('part', { type: 'basic' }), '');
        assert.strictEqual(none('part', { type: 'step', item_path: '/elsewhere/a.step' }, '//dep'), '');
        assert.strictEqual(
            none('part', { type: 'cadquery', item_path: '/w/a.py', parameters: { width: { type: 'int' } } }),
            '',
        );
    });
});

suite('Changing a type: the issues of a pair of part types', () => {
    // Converted: 'cube.step' written beside 'cube.py', the declaration's type
    // and path rewritten in place, its comments kept.
    test('a script into STEP: the script, and the files', () => {
        const found = issues('cadquery', 'step', { file: '/w/pkg/cube.py' });
        assert.ok(has(found, "The script stops being run: 'cube' becomes a fixed shape, made once from 'cube.py'"));
        assert.ok(has(found, "A file called 'cube.step' is written"));
        assert.ok(has(found, "Nothing reads 'cube.py' any more"));
        assert.ok(has(found, "('face:12')"));
        assert.ok(!has(found, 'triangles'), 'nothing about meshes for a solid into a solid');
        assert.ok(!has(found, 'comments written inside it are lost'), 'they are kept now');
    });

    // An STL part declaring parameters: they never did anything, and still do not.
    test('an STL into STEP: triangles stay triangles, and parameters are not its to lose', () => {
        const found = issues('stl', 'step');
        assert.ok(has(found, 'The triangles do not become curved surfaces again'));
        assert.ok(!has(found, 'parameters'));
        assert.ok(!has(found, 'script'));
    });

    // Converted, and loaded back: a solid of volume 1 from a unit cube, for both.
    test('anything into three.js or OBJ: a mesh, with no colours, and loadable', () => {
        for (const to of ['threejs', 'obj']) {
            const found = issues('step', to);
            assert.ok(has(found, 'Curved surfaces become flat triangles'), to);
            assert.ok(has(found, 'as triangles and nothing else: colours, materials and names are lost'), to);
            assert.ok(!has(found, 'cannot read'), to);
            assert.ok(!has(found, 'rather than a solid'), to);
        }
    });

    test('a solid into a mesh: tessellated, and its faces and edges gone', () => {
        const found = issues('step', 'stl');
        assert.ok(has(found, 'Curved surfaces become flat triangles'));
        assert.ok(has(found, 'Its faces and edges are lost as such'));
        assert.ok(has(found, 'PartCAD writes STL as triangles and nothing else'));
        assert.ok(!has(found, "('face:12')"), 'said more strongly above');
    });

    test('a mesh into another mesh is not told it is being tessellated', () => {
        const found = issues('stl', '3mf');
        assert.ok(!has(found, 'Curved surfaces'));
        assert.ok(!has(found, 'faces and edges'));
    });

    // Converted 'wide', an alias of ':cube': 'wide.py' copied in beside
    // 'wide.step', the declaration a STEP part's.
    test('an alias: it stops following, and a copy of its source is written', () => {
        const found = conversionIssues({ kind: 'part', name: 'wide', from: 'alias', to: 'step' });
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

    test('a row that starts with a file it has no name for still starts with a capital', () => {
        assert.ok(has(issues('pointcloud', 'step', { file: undefined }), 'Its file is no longer read'));
    });

    // Converted to glTF: 'cube.json' and 'cube.bin' written.
    test('glTF and three.js are written as JSON', () => {
        assert.strictEqual(conversionOutput('part', 'cube', 'gltf'), 'cube.json');
        assert.strictEqual(conversionOutput('part', 'cube', 'threejs'), 'cube.json');
        assert.strictEqual(conversionOutput('part', 'cube', 'step'), 'cube.step');
        assert.ok(has(issues('stl', 'gltf'), "It is written as 'cube.json', with its buffers in 'cube.bin'"));
    });
});

suite('Changing a type: the issues of a pair of sketch types', () => {
    // 'disc: {type: basic, circle: 5}' into SVG: read back 10 across, as it
    // was, but with its lower left corner near the origin rather than its centre
    // on it. Into DXF: where it was, the circle as forty lines.
    test('into SVG it moves, and into DXF its curves become segments', () => {
        assert.ok(has(sketchIssues('basic', 'svg'), 'An SVG file has no origin'));
        assert.ok(!has(sketchIssues('basic', 'svg'), 'straight lines'));
        assert.ok(has(sketchIssues('basic', 'dxf'), 'every arc, circle and curve becomes a chain of short segments'));
        assert.ok(!has(sketchIssues('basic', 'dxf'), 'no origin'));
    });

    test("a basic sketch's outline goes from its declaration into the file", () => {
        const found = sketchIssues('basic', 'svg', { file: undefined });
        assert.ok(
            has(
                found,
                "'outline' stops being drawn from the outline its declaration states: that outline is drawn into 'outline.svg'",
            ),
        );
        assert.ok(!has(found, 'Nothing reads'), 'it had no file');
    });

    test('a drawing is drawn again, keeping only its outline', () => {
        const found = sketchIssues('dxf', 'svg', { file: '/w/pkg/outline.dxf' });
        assert.ok(has(found, "'outline.dxf' is drawn again rather than copied"));
        assert.ok(has(found, "Nothing reads 'outline.dxf' any more"));
        assert.ok(has(found, "A file called 'outline.svg' is written into the package"));
    });

    // 'copy', an alias of the basic 'disc': "Source sketch file '.../disc.basic'
    // does not exist" -- and an alias of an SVG sketch converted into DXF.
    test('an alias stops following, and fails on a sketch with no file', () => {
        const found = conversionIssues({ kind: 'sketch', name: 'copy', from: 'alias', to: 'dxf' });
        assert.ok(has(found, "'copy' stops following the sketch it points at"));
        assert.ok(has(found, "If that sketch has no file of its own (a 'basic' one), the conversion fails."));
    });

    test('a script stops being run', () => {
        assert.ok(has(sketchIssues('build123d', 'dxf'), 'The script stops being run'));
    });
});

suite('Changing a type: the issues of a URDF assembly', () => {
    test('every row is about URDF into ASSY, and fills in its files', () => {
        const found = conversionIssues({
            kind: 'assembly',
            name: 'robot',
            from: 'urdf',
            to: 'assy',
            file: '/w/r.urdf',
        });
        assert.strictEqual(found.length, ASSEMBLY_CONVERSION_ISSUES.length);
        assert.ok(has(found, "'r.urdf' stops being read"));
        assert.ok(has(found, "'robot/<link>', written as 'robot/<link>.stl'"));
        assert.ok(has(found, "which 'robot.assy' connects the parts"));
        assert.ok(has(found, "'ros2_control'"));
    });
});

suite('Changing a type: the tables', () => {
    // The source types each kind's rows are checked against.
    const SOURCES: Record<ConvertKind, string[]> = {
        part: [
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
        ],
        sketch: ['svg', 'dxf', 'basic', 'cadquery', 'build123d', 'alias', 'enrich', ':mine'],
        assembly: ['urdf'],
    };

    test('every row fills in everything it names, for every pair it can be asked about', () => {
        for (const kind of Object.keys(SOURCES) as ConvertKind[]) {
            for (const from of SOURCES[kind]) {
                for (const to of convertTargets(kind, from)) {
                    for (const file of [undefined, '/w/a.x']) {
                        const found = conversionIssues({ kind, name: 'a', from, to, file });
                        assert.ok(found.length > 0, `${kind} ${from} -> ${to}`);
                        for (const issue of found) {
                            assert.ok(!/\{\w+\}/.test(issue), `${kind} ${from} -> ${to}: ${issue}`);
                        }
                    }
                }
            }
        }
    });

    test('every row is reached by some pair, and none is there twice', () => {
        for (const kind of Object.keys(SOURCES) as ConvertKind[]) {
            const reached = new Set<ConversionIssue>();
            for (const from of SOURCES[kind]) {
                for (const to of convertTargets(kind, from)) {
                    conversionRows({ kind, name: 'a', from, to, file: '/w/a.x' }).forEach((row) => reached.add(row));
                }
            }
            const rows = CONVERSION_ISSUES[kind];
            for (const row of rows) {
                assert.ok(reached.has(row), `${kind}: never shown: ${row.issue}`);
            }
            assert.strictEqual(new Set(rows.map((row) => row.issue)).size, rows.length, kind);
        }
    });
});

suite('Changing a type: the question', () => {
    test('names the object and both types, and lists the issues', () => {
        const conversion: Conversion = { kind: 'part', name: 'cube', from: 'cadquery', to: 'step', file: '/w/cube.py' };
        const { message, detail } = conversionQuestion(conversion);
        assert.strictEqual(message, "Convert 'cube' from CadQuery to STEP?");
        assert.ok(detail.startsWith('Potential issues:'));
        const bullets = detail.split('\n\n').filter((paragraph) => paragraph.startsWith('\u2022 '));
        assert.deepStrictEqual(
            bullets.map((bullet) => bullet.substring(2)),
            conversionIssues(conversion),
        );
        assert.ok(detail.endsWith("restoring 'partcad.yaml' takes the part back."));
    });

    test('says which kind of object restoring takes back', () => {
        const { message, detail } = conversionQuestion({ kind: 'assembly', name: 'robot', from: 'urdf', to: 'assy' });
        assert.strictEqual(message, "Convert 'robot' from URDF to ASSY?");
        assert.ok(detail.endsWith('takes the assembly back.'));
    });
});
