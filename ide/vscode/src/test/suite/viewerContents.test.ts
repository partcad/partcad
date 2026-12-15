//
// PartCAD, 2026
//
// Licensed under Apache License, Version 2.0.
//
// A package's Contents tab: its README, as 'pc render' writes it, drawn in the
// panel (see 'webview/contents.ts').
//
// What is pinned here is what the pane makes of the parsed document -- the
// elements and attributes it keeps, what it leaves out, the pictures it shows
// from the bytes the daemon sent -- and where each link goes: a web page to the
// browser, a file of the package to an editor, a package of the tree to the
// panel. The parser itself is the browser's and 'marked', handed in.
//

// Keys here are a document's link targets and CSS properties, spelled as they are.
/* eslint-disable @typescript-eslint/naming-convention */

import * as assert from 'assert';
import * as path from 'path';

import { linkedFile } from '../../viewer/links';
import { filesAsBytes } from '../../viewer/payloads';
import { ContentsView, PageNode, linkTarget, sizesOf } from '../../webview/contents';
import { ContentsData } from '../../webview/messages';

/** Just enough of a text node for 'dom.ts'. */
class FakeText {
    constructor(public readonly textContent: string) {}
}

/** Just enough of an element for 'dom.ts' and the pane. */
class FakeElement {
    public readonly children: (FakeElement | FakeText)[] = [];
    public className = '';
    public title = '';
    public type = '';
    public href = '';
    public src = '';
    public alt = '';
    public hidden = false;
    public readonly attributes: Record<string, string> = {};
    public readonly styles: Record<string, string> = {};
    public readonly listeners: Record<string, (() => void)[]> = {};
    public readonly style = {
        setProperty: (name: string, value: string) => {
            this.styles[name] = value;
        },
    };
    public readonly classList = {
        add: (...names: string[]) => {
            const classes = new Set(this.className.split(' ').filter((name) => name.length > 0));
            names.forEach((name) => classes.add(name));
            this.className = Array.from(classes).join(' ');
        },
    };
    private ownText: string | undefined;

    constructor(public readonly tagName: string) {}

    public get textContent(): string {
        return this.ownText ?? this.children.map((child) => child.textContent).join('');
    }

    public set textContent(text: string) {
        this.ownText = text;
    }

    public addEventListener(event: string, listener: () => void): void {
        (this.listeners[event] ??= []).push(listener);
    }

    public fire(event: string): void {
        (this.listeners[event] ?? []).forEach((listener) => listener());
    }

    public appendChild<T extends FakeElement | FakeText>(child: T): T {
        this.children.push(child);
        return child;
    }

    public replaceChildren(): void {
        this.children.length = 0;
    }

    public setAttribute(name: string, value: string): void {
        this.attributes[name] = value;
    }
}

/** An element of a parsed document. */
function e(name: string, attributes: Record<string, string> = {}, children: PageNode[] = []): PageNode {
    return {
        nodeType: 1,
        nodeName: name.toUpperCase(),
        textContent: children.map((child) => child.textContent).join(''),
        childNodes: children,
        getAttribute: (key: string) => (key in attributes ? attributes[key] : null),
    };
}

/** A text node of a parsed document. */
function t(text: string): PageNode {
    return { nodeType: 3, nodeName: '#text', textContent: text, childNodes: [] };
}

/** A comment of a parsed document. */
function comment(text: string): PageNode {
    return { nodeType: 8, nodeName: '#comment', textContent: text, childNodes: [] };
}

/** The elements drawn, as tag names, depth first. */
function tags(node: FakeElement | FakeText): string[] {
    if (node instanceof FakeText) {
        return [];
    }
    return [node.tagName, ...node.children.flatMap(tags)];
}

/** Every element under 'root' with this tag, in the order drawn. */
function all(root: FakeElement, tag: string): FakeElement[] {
    const found: FakeElement[] = [];
    const walk = (node: FakeElement | FakeText) => {
        if (node instanceof FakeText) {
            return;
        }
        if (node.tagName === tag) {
            found.push(node);
        }
        node.children.forEach(walk);
    };
    walk(root);
    return found;
}

const PNG = new Uint8Array([137, 80, 78, 71]);

function data(overrides: Partial<ContentsData> = {}): ContentsData {
    return {
        package: '//pub/example',
        markdown: '# ignored: the parser is a fake',
        directory: '/work/example',
        images: [{ src: '././cube.svg', type: 'image/svg+xml', content: PNG }],
        packages: { './child/README.md': '//pub/example/child' },
        ...overrides,
    };
}

/** A pane drawn from 'page', and what its links asked for. */
function drawn(page: PageNode, overrides: Partial<ContentsData> = {}) {
    const root = new FakeElement('div');
    const opened: [string, string][] = [];
    const shown: string[] = [];
    const view = new ContentsView(root as unknown as HTMLElement, {
        parse: () => page,
        openFile: (directory, file) => opened.push([directory, file]),
        openPackage: (name) => shown.push(name),
    });
    view.show(data(overrides));
    return { root, opened, shown, view };
}

suite('The Contents tab', () => {
    suiteSetup(() => {
        (globalThis as unknown as { document: unknown }).document = {
            createElement: (tagName: string) => new FakeElement(tagName),
            createTextNode: (text: string) => new FakeText(text),
        };
    });

    suiteTeardown(() => {
        delete (globalThis as unknown as { document?: unknown }).document;
    });

    test('a web page or an address opens in the browser, as it would from the README', () => {
        assert.deepStrictEqual(linkTarget('https://partcad.org/', {}), { kind: 'web', url: 'https://partcad.org/' });
        assert.deepStrictEqual(linkTarget(' HTTP://example.com/a ', {}), { kind: 'web', url: 'HTTP://example.com/a' });
        assert.deepStrictEqual(linkTarget('mailto:someone@example.com', {}), {
            kind: 'web',
            url: 'mailto:someone@example.com',
        });
    });

    test('a link to a package of the tree shows that package, however its target was escaped', () => {
        const packages = { './my pkg/README.md': '//pub/example/my pkg' };
        assert.deepStrictEqual(linkTarget('./my pkg/README.md', packages), {
            kind: 'package',
            name: '//pub/example/my pkg',
        });
        // How 'marked' writes the target of a markdown link.
        assert.deepStrictEqual(linkTarget('./my%20pkg/README.md', packages), {
            kind: 'package',
            name: '//pub/example/my pkg',
        });
        // To a heading of its README, which is to the package as much.
        assert.deepStrictEqual(linkTarget('./my%20pkg/README.md#parts', packages), {
            kind: 'package',
            name: '//pub/example/my pkg',
        });
        assert.deepStrictEqual(linkTarget('./my pkg/README.md?plain=1', packages), {
            kind: 'package',
            name: '//pub/example/my pkg',
        });
    });

    test('a dependency the document lists opens its package, its repository and its bare name included', () => {
        const packages = {
            'https://github.com/partcad/partcad-index.git': '//pub',
            '//pkg/vendor': '//pkg/vendor',
        };
        // The repository a git dependency links to is the package, not a web page.
        assert.deepStrictEqual(linkTarget('https://github.com/partcad/partcad-index.git', packages), {
            kind: 'package',
            name: '//pub',
        });
        // One with nothing to link to is linked by its name.
        assert.deepStrictEqual(linkTarget('//pkg/vendor', packages), { kind: 'package', name: '//pkg/vendor' });
        // Any other address is still a web page.
        assert.deepStrictEqual(linkTarget('https://github.com/partcad', packages), {
            kind: 'web',
            url: 'https://github.com/partcad',
        });
    });

    test('a relative link is a file of the package, without its query or fragment and with its escapes undone', () => {
        assert.deepStrictEqual(linkTarget('cube.py', {}), { kind: 'file', path: 'cube.py' });
        assert.deepStrictEqual(linkTarget('./src/my%20part.py#L3', {}), { kind: 'file', path: './src/my part.py' });
        assert.deepStrictEqual(linkTarget('../shared/part.scad?raw', {}), {
            kind: 'file',
            path: '../shared/part.scad',
        });
        // An escape that is not one stays as it was written.
        assert.deepStrictEqual(linkTarget('100%.py', {}), { kind: 'file', path: '100%.py' });
    });

    test('anything else goes nowhere from a panel', () => {
        for (const href of [
            null,
            undefined,
            '',
            '   ',
            '#parts',
            '?q',
            '/etc/passwd',
            '\\\\server\\share',
            '//example.com/x',
            'C:\\work\\cube.py',
            'file:///work/cube.py',
            'javascript:alert(1)',
            'vscode://file/work/cube.py',
            'data:text/html,hi',
        ]) {
            assert.deepStrictEqual(linkTarget(href, {}), { kind: 'none' }, `${href}`);
        }
    });

    test("a picture keeps the sizes its 'style' gives it, and nothing else of it", () => {
        assert.deepStrictEqual(sizesOf('width: auto; height: auto; max-width: 200px; max-height: 200px;'), [
            ['width', 'auto'],
            ['height', 'auto'],
            ['max-width', '200px'],
            ['max-height', '200px'],
        ]);
        assert.deepStrictEqual(
            sizesOf('position: fixed; width: calc(100vw); background: url(x); max-width: 50%; height: 2.5em'),
            [
                ['max-width', '50%'],
                ['height', '2.5em'],
            ],
        );
        assert.deepStrictEqual(sizesOf(null), []);
    });

    test("the README's layout is drawn: its headings, its tables, the picture of each object and the file it links to", () => {
        const page = e('body', {}, [
            e('h1', {}, [t('//pub/example')]),
            e('h3', {}, [t('cube')]),
            e('table', {}, [
                e('tbody', {}, [
                    e('tr', {}, [
                        e('td', { valign: 'top', colspan: '2', onclick: 'alert(1)' }, [
                            e('a', { href: 'cube.py' }, [
                                e('img', {
                                    src: '././cube.svg',
                                    alt: 'cube',
                                    style: 'width: auto; max-width: 200px; position: fixed',
                                    onerror: 'alert(1)',
                                }),
                            ]),
                        ]),
                        e('td', { valign: 'sideways' }, [t('A cube')]),
                    ]),
                ]),
            ]),
        ]);
        const { root, opened } = drawn(page);

        assert.strictEqual(root.className, 'pane sheet contents');
        const content = root.children[0] as FakeElement;
        assert.strictEqual(content.className, 'contents-page');
        assert.deepStrictEqual(tags(content), ['div', 'h1', 'h3', 'table', 'tbody', 'tr', 'td', 'button', 'img', 'td']);
        const [first, second] = all(root, 'td');
        assert.deepStrictEqual(first.attributes, { valign: 'top', colspan: '2' });
        assert.deepStrictEqual(second.attributes, {});
        assert.strictEqual(second.textContent, 'A cube');

        const [picture] = all(root, 'img');
        assert.match(picture.src, /^blob:/);
        assert.strictEqual(picture.alt, 'cube');
        assert.deepStrictEqual(picture.styles, { width: 'auto', 'max-width': '200px' });
        assert.deepStrictEqual(picture.attributes, {});

        const [source] = all(root, 'button');
        assert.strictEqual(source.className, 'contents-link');
        assert.strictEqual(source.title, 'Open cube.py');
        source.fire('click');
        assert.deepStrictEqual(opened, [['/work/example', 'cube.py']]);
    });

    test('what runs, styles or embeds is left out with what is in it, and an unknown element leaves its text', () => {
        const page = e('body', {}, [
            e('script', {}, [t('alert(1)')]),
            e('style', {}, [t('body { display: none }')]),
            e('iframe', { src: 'https://example.com' }, [t('frame')]),
            e('svg', {}, [e('script', {}, [t('alert(2)')])]),
            e('form', {}, [e('input', { value: 'x' })]),
            comment('not shown'),
            e('p', { style: 'color: red', class: 'x', id: 'y' }, [e('custom-thing', {}, [t('kept text')])]),
        ]);
        const { root } = drawn(page);

        const content = root.children[0] as FakeElement;
        assert.deepStrictEqual(tags(content), ['div', 'p']);
        const [paragraph] = all(root, 'p');
        assert.deepStrictEqual(paragraph.attributes, {});
        assert.strictEqual(paragraph.className, '');
        assert.strictEqual(content.textContent, 'kept text');
    });

    test('a link to the web is a real one, one to a package shows it, and one that goes nowhere is its text', () => {
        const page = e('body', {}, [
            e('h3', {}, [e('a', { href: './child/README.md' }, [t('child')])]),
            e('h3', {}, [e('a', { href: 'https://github.com/org/repo' }, [t('remote')])]),
            e('p', {}, [e('a', { href: 'javascript:alert(1)' }, [t('nowhere')])]),
        ]);
        const { root, shown, opened } = drawn(page);

        const [child] = all(root, 'button');
        assert.strictEqual(child.title, 'Show //pub/example/child');
        child.fire('click');
        assert.deepStrictEqual(shown, ['//pub/example/child']);
        assert.deepStrictEqual(opened, []);

        const [web] = all(root, 'a');
        assert.strictEqual(web.href, 'https://github.com/org/repo');
        assert.strictEqual(web.textContent, 'remote');

        assert.strictEqual(all(root, 'a').length, 1);
        const [, , paragraph] = (root.children[0] as FakeElement).children as FakeElement[];
        assert.deepStrictEqual(tags(paragraph), ['p', 'span']);
        assert.strictEqual(paragraph.textContent, 'nowhere');
    });

    test('a picture the daemon sent no bytes for is its text, in place of a broken image', () => {
        const page = e('body', {}, [
            e('img', { src: 'docs/photo.png', alt: 'A photo' }),
            e('img', { src: '././cube.svg' }),
        ]);
        const { root } = drawn(page, {
            images: [{ src: '././cube.svg', type: 'image/svg+xml', content: null }],
        });

        assert.strictEqual(all(root, 'img').length, 0);
        const missing = all(root, 'span');
        assert.deepStrictEqual(
            missing.map((span) => [span.className, span.textContent]),
            [
                ['contents-image-missing', 'A photo'],
                ['contents-image-missing', '././cube.svg'],
            ],
        );
    });

    test('waiting, failing and drawing again each start from an empty pane', () => {
        const page = e('body', {}, [e('p', {}, [t('Hello')])]);
        const { root, view } = drawn(page);

        view.setBusy('Asking PartCAD…');
        assert.strictEqual(root.children.length, 1);
        assert.strictEqual(root.textContent, 'Asking PartCAD…');
        assert.strictEqual(root.className, 'pane sheet contents');

        view.showError('No such package');
        assert.strictEqual(root.children.length, 1);
        assert.strictEqual((root.children[0] as FakeElement).className, 'error');

        view.show(data());
        assert.strictEqual(root.textContent, 'Hello');
    });

    test("the document's pictures reach the panel as bytes, whichever way the daemon sent them", () => {
        const answer = filesAsBytes('contents', {
            images: [
                { src: 'a.png', type: 'image/png', content: 'iVBORw==' },
                { src: 'b.png', type: 'image/png', content: PNG },
            ],
        }) as ContentsData;
        assert.ok(answer.images.every((image) => image.content instanceof Uint8Array));
        assert.deepStrictEqual(Array.from(answer.images[0].content ?? []), Array.from(PNG));
    });

    test("a file link is resolved against the document's directory, and nothing absolute is", () => {
        const directory = path.resolve('/work/example');
        assert.strictEqual(linkedFile(directory, 'cube.py'), path.join(directory, 'cube.py'));
        assert.strictEqual(linkedFile(directory, './src/a b.py'), path.join(directory, 'src', 'a b.py'));
        assert.strictEqual(
            linkedFile(directory, '../shared/p.scad'),
            path.resolve(directory, '..', 'shared', 'p.scad'),
        );
        for (const link of ['', '/etc/passwd', 'C:\\x.py', '\\\\server\\share\\x.py', 'file:///x.py']) {
            assert.strictEqual(linkedFile(directory, link), undefined, link);
        }
        assert.strictEqual(linkedFile('', 'cube.py'), undefined);
    });
});
