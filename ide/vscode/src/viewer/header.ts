//
// PartCAD, 2026
//
// Licensed under Apache License, Version 2.0.
//
// The host's half of the Digital Thread's object header: what it adds to the
// daemon's account of the object on screen, and what it makes of a change
// asked for in a drawer.
//
// What the object *is* comes from the daemon ('describe.object', 'params.object')
// and is passed on as it came. Two things are this side's to say, because they
// are about this machine and this window: whether the object's file is in the
// workspace, which decides whether its type can be changed here
// ('conversions.ts'), and where a file of its package is on disk.
//
// Pure, and of no window, so that it is tested without one.
//

// The keys of what the daemon answers are the JSON-RPC's own.
/* eslint-disable @typescript-eslint/naming-convention */

import * as path from 'path';
import { ParameterDeclaration, declaredName, differing, valueTexts } from '../common/objectParams';
import { asConvertible, isConvertKind, typeOptions, whyNotConvertible } from '../conversions';
import type { ItemData, Shown } from '../inspection';
import { hasEditableSource } from '../PartcadItem';

/** What 'describe.object' answers, as far as this side reads it; 'ObjectDescription' in the webview's 'messages.ts'. */
export interface Described {
    object?: string;
    kind?: string;
    name?: string;
    package?: string | null;
    type?: string | null;
    config?: Record<string, unknown>;
    declared_in?: string | null;
}

/** What 'params.object' answers, as far as this side reads it. */
export interface DeclaredParameters {
    parameters?: ParameterDeclaration[];
    applied?: Record<string, unknown>;
}

/** What is on screen, as a show says it. */
export interface ShownObject {
    package?: string | null;
    name?: string | null;
    kind?: string | null;
    params?: Record<string, unknown> | null;
}

/** Whether a change made in the panel is about the object now on screen: another show can come between the two. */
export function sameTarget(
    made: { package?: string; name?: string; kind?: string } | undefined,
    target: ShownObject | undefined,
): boolean {
    return (
        made !== undefined &&
        target !== undefined &&
        made.package === (target.package ?? '') &&
        made.name === (target.name ?? '') &&
        (made.kind ?? '') === (target.kind ?? '')
    );
}

/**
 * The object as the Explorer hands one to an inspect command: its name as
 * declared, its package, its declaration, and the file a row would open --
 * only for a type whose file is its source ('EDITABLE_SOURCES').
 */
export function itemOf(target: ShownObject, described: Described | undefined): ItemData {
    const config = described?.config as ItemData['config'];
    const file = typeof config?.item_path === 'string' ? config.item_path : undefined;
    const editable = hasEditableSource(target.kind ?? '', typeof config?.type === 'string' ? config.type : undefined);
    return {
        pkg: target.package ?? '',
        name: declaredName(target.name ?? ''),
        itemPath: editable ? file : undefined,
        config,
    };
}

/**
 * What the Details drawer's Type row offers a part, a sketch or an assembly:
 * the types to choose from, or why it cannot be changed here. Undefined for a
 * kind that is not converted.
 */
export function typeChangeOf(
    described: Described,
    isInWorkspace: (file: string) => boolean,
): { options: string[] } | { reason: string } | undefined {
    const kind = described.kind;
    if (!isConvertKind(kind) || described.config === undefined) {
        return undefined;
    }
    const object = asConvertible(kind, { pkg: described.package ?? '', config: described.config });
    const reason = whyNotConvertible(object, isInWorkspace);
    return reason === undefined && object.type ? { options: typeOptions(kind, object.type) } : { reason: reason ?? '' };
}

/**
 * Where a file of the object's package is: 'image', as the declaration names
 * it, beside the 'partcad.yaml'. Undefined for a name that leads outside the
 * package. 'paths' is this platform's, and a test's stand-in for another one.
 */
export function packageFile(
    declaredIn: string | null | undefined,
    image: string,
    paths: path.PlatformPath = path,
): string | undefined {
    // Rooted on either platform is no name within a package, whichever this one is.
    if (!declaredIn || paths.isAbsolute(image) || /^[\\/]/.test(image)) {
        return undefined;
    }
    const root = paths.dirname(declaredIn);
    const file = paths.join(root, image);
    const relative = paths.relative(root, file);
    return !relative || leavesRoot(relative, paths) || paths.isAbsolute(relative) ? undefined : file;
}

/** Whether a relative path climbs out of where it starts: a first segment of '..', not a name that begins so. */
function leavesRoot(relative: string, paths: path.PlatformPath): boolean {
    return relative.split(paths.sep)[0] === '..';
}

/** 'file' as the package's declaration would name it, or undefined for one outside the package. */
export function withinPackage(
    declaredIn: string | null | undefined,
    file: string,
    paths: path.PlatformPath = path,
): string | undefined {
    if (!declaredIn) {
        return undefined;
    }
    const relative = paths.relative(paths.dirname(declaredIn), file);
    if (!relative || leavesRoot(relative, paths) || paths.isAbsolute(relative)) {
        return undefined;
    }
    return relative.split(paths.sep).join('/');
}

/**
 * What is on screen, as the `inspector` entry of `pc ide state` is made from
 * it ('inspectorState'): the object, its declaration with the parameters it
 * declares, and the values it is shown with that are not their defaults.
 */
export function shownForState(
    target: ShownObject,
    described: Described | undefined,
    declared: DeclaredParameters | undefined,
): Shown {
    const item = itemOf(target, described);
    const parameters = declared?.parameters ?? [];
    const texts = valueTexts(parameters, target.params ?? declared?.applied);
    const specs: Record<string, Record<string, unknown>> = {};
    for (const each of parameters) {
        const { name, ...spec } = each;
        specs[name] = spec;
    }
    return {
        kind: target.kind ?? '',
        item: {
            ...item,
            // A package's row is named by its own name, in full.
            name: target.kind === 'package' ? (target.name ?? '') : item.name,
            itemPath: item.itemPath ?? (target.kind === 'software' ? item.config?.item_path : undefined),
            config: { ...(item.config ?? {}), ...(parameters.length > 0 ? { parameters: specs } : {}) },
        },
        params: differing(parameters, texts),
    };
}
