//
// PartCAD, 2026
//
// Licensed under Apache License, Version 2.0.
//
// Where a `partcad.yaml` declares what, read off its text: what a double-click
// on an Explorer row puts the cursor on, and what the links in the file are
// placed on (see `declarations.ts`).
//

import * as assert from 'assert';

import { findDeclaration, maskTags, sectionsOf, spanWithin, templateMatches } from '../../declarations';

/** The lines of a file, joined as a file is. */
function file(...lines: string[]): string {
    return lines.join('\n');
}

suite('Declarations in partcad.yaml', () => {
    test('a section is a key at the start of a line, and its entries the keys under it', () => {
        const text = file(
            'name: //pub/example',
            'parts:',
            '  # a comment does not end the section',
            '  cube:',
            '    type: cadquery',
            '    desc: A cube',
            '',
            '  "quoted one":',
            '    type: step',
            "  'it''s':",
            '    type: stl',
            'assemblies:',
            '  robot:',
            '    type: assy',
        );
        const sections = sectionsOf(text);
        assert.deepStrictEqual([...sections.keys()], ['name', 'parts', 'assemblies']);
        const parts = sections.get('parts')!;
        assert.deepStrictEqual(parts.key, { line: 1, start: 0, end: 5 });
        assert.deepStrictEqual(
            parts.declarations.map((declaration) => declaration.name),
            ['cube', 'quoted one', "it's"],
        );
        const [cube, quoted] = parts.declarations;
        assert.deepStrictEqual(cube.key, { line: 3, start: 2, end: 6 });
        assert.deepStrictEqual(cube.fields.type, { value: 'cadquery', span: { line: 4, start: 10, end: 18 } });
        // The key quotes and all; the name inside them.
        assert.deepStrictEqual(quoted.key, { line: 7, start: 2, end: 14 });
        assert.deepStrictEqual(quoted.nameSpan, { line: 7, start: 3, end: 13 });
        assert.deepStrictEqual(sections.get('assemblies')!.declarations[0].key, { line: 12, start: 2, end: 7 });
    });

    test('a field is read from its own line, unquoted, and up to a comment', () => {
        const text = file(
            'parts:',
            '  bracket:',
            '    type: build123d # the script',
            '    path: "src/bracket part.py"',
            '    parameters:',
            '      path: not a field of the part',
            '    desc: |',
            '      path: nor is this',
        );
        const [bracket] = sectionsOf(text).get('parts')!.declarations;
        assert.strictEqual(bracket.fields.type.value, 'build123d');
        assert.deepStrictEqual(bracket.fields.path, {
            value: 'src/bracket part.py',
            span: { line: 3, start: 11, end: 30 },
        });
        assert.ok(!('desc' in bracket.fields), 'a block scalar is not a one-line value');
    });

    test('a tag reads as the blank line it renders to, so entries inside one are found', () => {
        const text = file(
            'parts:',
            '{% for size in [1, 2, 3] %}',
            '  cube_{{ size }}:',
            '    type: basic',
            '{% endfor %}',
            '{# a comment',
            'that spans lines #}',
            '  plate:',
            '    type: step',
        );
        assert.strictEqual(maskTags('a {% if x %} b').length, 'a {% if x %} b'.length);
        const declarations = sectionsOf(text).get('parts')!.declarations;
        assert.deepStrictEqual(
            declarations.map((declaration) => [declaration.name, declaration.templated]),
            [
                ['cube_{{ size }}', true],
                ['plate', false],
            ],
        );
        assert.strictEqual(declarations[1].key.line, 7);
    });

    test('a section written in both branches of a condition is one section', () => {
        const text = file(
            '{% if big %}',
            'parts:',
            '  big:',
            '    type: step',
            '{% else %}',
            'parts:',
            '  small:',
            '    type: step',
            '{% endif %}',
        );
        assert.deepStrictEqual(
            sectionsOf(text)
                .get('parts')!
                .declarations.map((declaration) => declaration.name),
            ['big', 'small'],
        );
    });

    test('line breaks of every kind count as the editor counts them', () => {
        const [plate] = sectionsOf('parts:\r\n  cube:\r\n    type: step\r\n  plate:\r\n    type: step\r\n')
            .get('parts')!
            .declarations.slice(1);
        assert.deepStrictEqual(plate.key, { line: 3, start: 2, end: 7 });
    });

    test('a declaration is found by name, then by the template it is made from, then by its section', () => {
        const text = file(
            'parts:',
            '  plate:',
            '    type: step',
            '{% for i in range(3) %}',
            '  {{ prefix }}_{{ i }}:',
            '    type: basic',
            '  bolt_{{ i }}:',
            '    type: basic',
            '{% endfor %}',
            'dependencies:',
            '  pub:',
            '    type: git',
        );
        assert.deepStrictEqual(findDeclaration(text, 'parts', 'plate'), {
            span: { line: 1, start: 2, end: 7 },
            how: 'declaration',
        });
        // The one that says the most of the name, when two templates match it.
        assert.deepStrictEqual(findDeclaration(text, 'parts', 'bolt_2'), {
            span: { line: 6, start: 2, end: 14 },
            how: 'template',
        });
        assert.strictEqual(findDeclaration(text, 'parts', 'washer_2')?.span.line, 4);
        assert.deepStrictEqual(findDeclaration(text, 'dependencies', 'pub')?.span, { line: 10, start: 2, end: 5 });
        assert.deepStrictEqual(findDeclaration(text, 'dependencies', 'local'), {
            span: { line: 9, start: 0, end: 12 },
            how: 'section',
        });
        assert.strictEqual(findDeclaration(text, 'sketches', 'outline'), undefined);
    });

    test('a key inside a declaration is found, or the last of the keys leading to it that is written', () => {
        const text = file(
            'parts:',
            '  bracket:',
            '    type: step',
            '    manufacturing:',
            '      fff:',
            '        bedTemperature: 60 C',
            '  plate:',
            '    manufacturing: additive',
            '  shim:',
            '    type: step',
        );
        const at = (name: string) => spanWithin(text, 'parts', name, ['manufacturing', 'fff'])?.line;
        assert.strictEqual(at('bracket'), 4);
        assert.strictEqual(at('plate'), 7);
        assert.strictEqual(at('shim'), 8);
        assert.strictEqual(at('absent'), undefined);
    });

    test('a template matches a name as a pattern, with nothing else read into it', () => {
        assert.ok(templateMatches('bolt_{{ i }}', 'bolt_12'));
        assert.ok(!templateMatches('bolt_{{ i }}', 'bolt_'));
        assert.ok(!templateMatches('bolt_{{ i }}', 'nut_1'));
        assert.ok(templateMatches('m{{ d }}.x{{ l }}', 'm3.x10'));
        assert.ok(!templateMatches('m{{ d }}.x{{ l }}', 'm3-x10'), 'a dot is a dot');
    });

    test('what is not a mapping key is not taken for one', () => {
        const text = file(
            'parts:',
            '  - not a key',
            '  {type: step}',
            '  url: https://example.com/a:b',
            'cover: {package: x}',
        );
        assert.deepStrictEqual(
            sectionsOf(text)
                .get('parts')!
                .declarations.map((declaration) => declaration.name),
            ['url'],
        );
        assert.ok(sectionsOf(text).has('cover'));
    });
});
