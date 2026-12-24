//
// PartCAD, 2026
//
// Licensed under Apache License, Version 2.0.
//
// The objects a `partcad.yaml` names, and where (see `configReferences.ts`):
// every declaration and dependency by its own name, and every field of a
// declaration that points at another object -- held to the schema both ways it
// can be.
//

import * as assert from 'assert';
import * as fs from 'fs';
import * as path from 'path';

import { PACKAGE_RULES, RULES, configReferences, inPackage } from '../../configReferences';
import { outline } from '../../declarations';

const SCHEMA_FILE = path.join(
    __dirname,
    '..',
    '..',
    '..',
    '..',
    '..',
    'src',
    'partcad_utils',
    'schema',
    'partcad.json',
);

/** The lines of a file, joined as a file is. */
function file(...lines: string[]): string {
    return lines.join('\n');
}

/** What each reference in ``text`` is: its rule, its kind, its pattern, and the text it is on. */
function found(text: string): string[] {
    const lines = text.split('\n');
    return configReferences(text).map(
        (reference) =>
            `${reference.rule} ${reference.kind} ${reference.pattern} @${lines[reference.span.line].slice(reference.span.start, reference.span.end)}`,
    );
}

suite('Object references in partcad.yaml', () => {
    test('every object and dependency is named by its declaration', () => {
        assert.deepStrictEqual(
            found(
                file(
                    'dependencies:',
                    '  pub:',
                    '    type: git',
                    'parts:',
                    '  "plate":',
                    '    type: step',
                    'interfaces:',
                    '  m3-thru: {}',
                    'software:',
                    '  firmware:',
                    '    type: raw',
                    'finishes:',
                    '  satin:',
                    '{% for i in range(3) %}',
                    '  gloss_{{ i }}:',
                    '{% endfor %}',
                ),
            ),
            [
                'dependency package pub: @pub',
                'declaration part :plate @plate',
                'declaration interface :m3-thru @m3-thru',
                'declaration software :firmware @firmware',
                'declaration finish :satin @satin',
            ],
        );
    });

    test('what an alias, an enrich or an extrude is made from, in the package it names', () => {
        assert.deepStrictEqual(
            found(
                file(
                    'parts:',
                    '  bolt:',
                    '    type: alias',
                    '    source: //pub/std/metric:m3',
                    '  leg:',
                    '    type: enrich',
                    '    package: //pub/std/imperial/dimensional-lumber',
                    '    source: lumber',
                    '  copy:',
                    '    type: alias',
                    '    package: ../other',
                    '  disk:',
                    '    type: extrude',
                    '    sketch: circle;d=10',
                    '    package: this',
                ),
            ).filter((reference) => !reference.startsWith('declaration')),
            [
                'source part //pub/std/metric:m3 @//pub/std/metric:m3',
                'source part //pub/std/imperial/dimensional-lumber:lumber @lumber',
                // No 'source:': the object of its own name, there.
                'source part ../other:copy @../other',
                'sketch sketch :circle;d=10 @circle;d=10',
            ],
        );
        assert.strictEqual(inPackage('x', undefined), 'x');
        assert.strictEqual(inPackage('x', ''), ':x');
    });

    test('the interfaces an object implements and an interface inherits, mates and is another name for', () => {
        assert.deepStrictEqual(
            found(
                file(
                    'interfaces:',
                    '  m3-thru-3: m-thru;size=3,depth=3',
                    '  bore:',
                    '    inherits:',
                    '      //pub/std/metric/m:m-thru-depth;size=3,depth=6:',
                    '        top:',
                    '          sketch: m-slot',
                    '      "m-slot;size=%size%": {}',
                    '    mates: [shaft, //pub/std:pin]',
                    '    ports:',
                    '      axis:',
                    '        sketch: bore-outline',
                    '  old: {alias: bore}',
                    'parts:',
                    '  plate:',
                    '    implements:',
                    '      bore:',
                    '      m3-thru-3: top',
                ),
            ).filter((reference) => !reference.startsWith('declaration')),
            [
                'interface alias interface m-thru;size=3,depth=3 @m-thru;size=3,depth=3',
                'inherits interface //pub/std/metric/m:m-thru-depth;size=3,depth=6 @//pub/std/metric/m:m-thru-depth;size=3,depth=6',
                'inherits sketch m-slot @m-slot',
                'mates interface shaft @shaft',
                'mates interface //pub/std:pin @//pub/std:pin',
                'port sketch sketch bore-outline @bore-outline',
                'interface alias interface bore @bore',
                'implements interface bore @bore',
                'implements interface m3-thru-3 @m3-thru-3',
            ],
        );
    });

    test('the colour, the material and the finish an object is in, when they are references', () => {
        assert.deepStrictEqual(
            found(
                file(
                    'parts:',
                    '  bracket:',
                    '    type: step',
                    '    parameters:',
                    '      material: {type: string, default: //pub/std/materials:al-6061}',
                    '      color: ":anodised-black"',
                    '      finish: satin',
                    '  red-bracket:',
                    '    type: enrich',
                    '    source: :bracket',
                    '    with:',
                    '      color: "#C91A09"',
                    '      finish: :gloss',
                    'materials:',
                    '  al-6061:',
                    '    color: :natural-aluminium',
                    'scenes:',
                    '  tank:',
                    '    type: assy',
                    '    medium: //pub/std/materials:water',
                    '  harbour:',
                    '    type: assy',
                    '    medium:',
                    '      material: :brine',
                    '      velocity: [1, 0, 0]',
                    '    surface: {height: 0, above: :air}',
                    '    ground: {height: -4000, material: :mud}',
                ),
            ).filter((reference) => !reference.startsWith('declaration')),
            [
                // A word ('satin') or numbers ('#C91A09') are a colour of their own, not a reference.
                'cmf material //pub/std/materials:al-6061 @//pub/std/materials:al-6061',
                'cmf color :anodised-black @:anodised-black',
                'source part :bracket @:bracket',
                'cmf finish :gloss @:gloss',
                'material color color :natural-aluminium @:natural-aluminium',
                'medium material //pub/std/materials:water @//pub/std/materials:water',
                'medium material :brine @:brine',
                'surface material :air @:air',
                'ground material :mud @:mud',
            ],
        );
    });

    test("the package's cover and its own matings", () => {
        assert.deepStrictEqual(
            found(
                file(
                    'cover:',
                    '  package: feature_interface',
                    '  assembly: example',
                    'mates:',
                    '  bolt-head:',
                    '    nut-face: {}',
                    'parts:',
                    '  visual-of:',
                    '    type: step',
                    '    visual: //pub/collection:picture',
                ),
            ),
            [
                'cover package feature_interface: @feature_interface',
                'cover assembly feature_interface:example @example',
                'mates interface bolt-head @bolt-head',
                'mates interface nut-face @nut-face',
                'declaration part :visual-of @visual-of',
                'visual part //pub/collection:picture @//pub/collection:picture',
            ],
        );
    });

    test('a template or a PartCAD expression names no one object as written', () => {
        assert.deepStrictEqual(
            found(
                file(
                    'parts:',
                    '  plate:',
                    '    type: alias',
                    '    source: "{{ which }}"',
                    '    implements:',
                    '      "m-pattern;size=%size%":',
                ),
            ),
            ['declaration part :plate @plate'],
        );
    });

    test('a declaration a template names still links what it points at as written', () => {
        assert.deepStrictEqual(
            found(
                file(
                    'parts:',
                    '{% for i in range(3) %}',
                    '  bolt_{{ i }}:',
                    '    type: alias',
                    '    source: //pub/std:bolt',
                    '    package: "{{ pkg }}"',
                    '  nut_{{ i }}:',
                    '    type: enrich',
                    '    source: :nut',
                    '{% endfor %}',
                ),
            ),
            // A 'package:' written as an expression makes its 'source:' no one object either.
            ['source part :nut @:nut'],
        );
    });

    test('a field the rules read is one the schema has', () => {
        const schema = JSON.parse(fs.readFileSync(SCHEMA_FILE, 'utf8'));
        const deref = (node: any): any => {
            for (let hops = 0; node?.$ref && hops < 20; hops++) {
                node = node.$ref
                    .split('/')
                    .slice(1)
                    .reduce((object: any, key: string) => object[key], schema);
            }
            return node;
        };
        const variants = (node: any): any[] => {
            node = deref(node);
            if (!node || typeof node !== 'object') {
                return [];
            }
            return [node, ...['oneOf', 'anyOf', 'allOf'].flatMap((key) => (node[key] ?? []).flatMap(variants))];
        };
        const step = (nodes: any[], key: string): any[] =>
            nodes
                .flatMap(variants)
                .flatMap((node) =>
                    key === '*'
                        ? Object.values(node.patternProperties ?? {})
                        : node.properties?.[key] !== undefined
                          ? [node.properties[key]]
                          : [],
                );
        for (const rule of [...RULES, ...PACKAGE_RULES]) {
            for (const field of rule.fields) {
                assert.ok(field.split('.').reduce(step, [schema]).length > 0, `${rule.name}: ${field}`);
            }
        }
    });

    test('a field the schema says is a reference is one the rules read', () => {
        // Each place the schema uses 'object-reference', and the rule that reads it.
        // A new one fails here until a rule reads it and it is added.
        const readBy = new Map<string, string>([
            ['/definitions/part-visual', 'visual'],
            ['/definitions/port/oneOf/2/properties/sketch', 'port sketch'],
            ['/definitions/inherited-instance/oneOf/2/properties/sketch', 'inherits'],
            ['/definitions/mates/oneOf/1/items', 'mates'],
            ['/properties/interfaces/patternProperties/^[a-zA-Z0-9_/./-]+$/oneOf/0', 'interface alias'],
            [
                '/properties/interfaces/patternProperties/^[a-zA-Z0-9_/./-]+$/oneOf/1/properties/alias',
                'interface alias',
            ],
        ]);
        const schema = JSON.parse(fs.readFileSync(SCHEMA_FILE, 'utf8'));
        const marked: string[] = [];
        const walk = (node: unknown, at: string) => {
            if (Array.isArray(node)) {
                node.forEach((item, index) => walk(item, `${at}/${index}`));
            } else if (node && typeof node === 'object') {
                for (const [key, value] of Object.entries(node)) {
                    if (key === '$ref' && value === '#/definitions/object-reference') {
                        marked.push(at);
                    } else {
                        walk(value, `${at}/${key}`);
                    }
                }
            }
        };
        walk(schema, '');
        assert.deepStrictEqual(marked.sort(), [...readBy.keys()].sort());
        const names = new Set([...RULES, ...PACKAGE_RULES].map((rule) => rule.name));
        for (const rule of readBy.values()) {
            assert.ok(names.has(rule), rule);
        }
    });

    test('a list and a flow mapping are read where a value is', () => {
        const [top] = outline(file('mates:', '- one', '- two: x', '- "three"'));
        assert.deepStrictEqual(
            top.items.map((item) => item.value),
            ['one', 'three'],
        );
        const [cover] = outline('cover: {package: a, assembly: "b"}');
        assert.deepStrictEqual(
            cover.children.map((key) => [key.name, key.value?.value]),
            [
                ['package', 'a'],
                ['assembly', 'b'],
            ],
        );
        assert.deepStrictEqual(outline('location: [[0, 0, 0],\n  [1, 0, 0], 0]')[0].items, []);
    });
});
