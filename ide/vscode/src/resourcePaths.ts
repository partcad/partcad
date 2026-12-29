//
// PartCAD, 2026
//
// Licensed under Apache License, Version 2.0.
//

/**
 * Which package and which object a reference names: `<package>:<object>`,
 * written relative to the package that writes it.
 *
 * The TypeScript twin of `split_resource_path`, `resolve_parent_segments` and
 * `resolve_resource_path` in `src/partcad_utils/utils.py`, for the one place
 * the extension reads references out of a file the user is editing: the
 * `part:`, `assembly:` and `scene:` of an ASSY file (see `assyReferences.ts`).
 * `src/test/fixtures/resourcePaths.json` is a table of references and what they
 * resolve to, which `resourcePaths.test.ts` holds this to and
 * `tests/partcad_client/test_vscode_resource_paths.py` holds PartCAD to: change
 * the rule there, then here, then add the case to the table.
 *
 * What PartCAD does on top of this and the twin does not: a package that
 * declares a name of its own and is loaded somewhere else (a vendored copy)
 * reads a reference to that name as one to where it was loaded
 * (`Project.relocate`). The client does not know the names packages declare,
 * so such a reference resolves here to the package it names as written.
 */

/** `split_resource_path`: the package (undefined where none is named, '' for the current one) and the rest. */
export function splitResourcePath(pattern: string): [string | undefined, string] {
    const head = pattern.split(';', 1)[0];
    const colon = head.indexOf(':');
    if (colon < 0) {
        return [undefined, pattern];
    }
    const pkg = head.slice(0, colon);
    return [pkg, pattern.slice(pkg.length + 1)];
}

/** `resolve_parent_segments`: every whole `..` segment taking away the one before it, short of the root. */
export function resolveParentSegments(path: string): string {
    const stripped = path.replace(/^\/+/, '');
    const segments = stripped.split('/');
    if (!segments.includes('..')) {
        return path;
    }
    const kept: string[] = [];
    for (const segment of segments) {
        if (segment === '..' && kept.length > 0 && kept[kept.length - 1] !== '..') {
            kept.pop();
        } else {
            kept.push(segment);
        }
    }
    return path.slice(0, path.length - stripped.length) + kept.join('/');
}

/** `resolve_resource_path`: the package and the object ``pattern`` names, written in the package ``current``. */
export function resolveResourcePath(current: string, pattern: string): [string, string] {
    let [project, item] = splitResourcePath(pattern);
    if (!project) {
        project = current;
    }
    // The deprecated spelling of the root, '/pkg' for '//pkg'.
    if (/^\/[^/]/.test(project)) {
        project = '/' + project;
    }
    project = project.split('...').join('*');
    if (!project.startsWith('//')) {
        project = current.endsWith('/') ? current + project : current + '/' + project;
    }
    project = resolveParentSegments(project);
    // A wildcard in the object's name, and not in its parameters: a value is the user's text.
    const semicolon = item.indexOf(';');
    const name = semicolon < 0 ? item : item.slice(0, semicolon);
    const parameters = semicolon < 0 ? '' : item.slice(semicolon);
    return [project, name.split('...').join('*') + parameters];
}

/** `normalize_resource_path`: the reference as `<package>:<object>`. */
export function normalizeResourcePath(current: string, pattern: string): string {
    const [project, item] = resolveResourcePath(current, pattern);
    return `${project}:${item}`;
}
