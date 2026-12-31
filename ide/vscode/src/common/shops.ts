//
// PartCAD, 2026
//
// Licensed under Apache License, Version 2.0.
//
// The user's shops: what they decided about the objects they build, and the
// tools they build them with, kept on this machine.
//
// A shop has an alias, which everything refers to it by and which is its
// directory's name, and a name for people to read. It is one directory of
// PartCAD's internal state directory (`~/.partcad` unless something says
// otherwise; see `stateDir.ts`):
//
//     <internal state dir>/shops/<alias>/shop.json
//     {"name": "The lab downstairs", "desc": "Two printers and a laser"}
//
// What is decided is which lines of an object's Build vs Buy table are built and
// which are bought, in one file per object:
//
//     <internal state dir>/shops/<alias>/bvb/<escaped object name>.json
//     {"object": "//package:name", "choices": {"//package:part": "build", ...}}
//
// The tools are one list, each a part or an assembly that says what type of tool
// it is, at most one of each type its default:
//
//     <internal state dir>/shops/<alias>/tools.json
//     {"tools": [{"object": "//package:printer", "type": "3d-printer", "default": true}, ...]}
//
// Every function below takes the internal state directory, and defaults to the
// one the running backend reported. A caller that may run before the backend has
// said -- the viewer, answering a tab -- asks `resolvedStateDir()` first and
// passes what it gets.
//
// On the client, and never on the daemon. It is a decision about how *this*
// person gets hold of the thing - whether they own a CNC router, whether they
// would rather pay someone - and the daemon may be shared, or somebody else's
// machine altogether. The CLI reads and writes the same files
// (`partcad_utils.shops`, and `pc manuf shops`, `tools` and `bvb`), which is why
// the layout is fixed rather than private to the extension: the escaping below
// has to produce the file name Python's `urllib.parse.quote(name, safe="")`
// does, byte for byte, and what may be an alias is the same here and there.
//
// The CLI holds a lock while it changes a file, which Node has no way to take.
// Everything here is read, changed and renamed into place in one go, without
// waiting for anything in between, so what is left is a `pc manuf tools` run at
// the very moment of a click.
//
// `default` is the shop there always is, called "My garage" until it is given
// another name. Which one is read is `currentShop` (`stateDir.ts`).
//

import * as fs from 'fs';
import * as path from 'path';

import { currentShop, DEFAULT_SHOP, internalStateDir } from './stateDir';

export { DEFAULT_SHOP } from './stateDir';

export type Choices = Record<string, 'build' | 'buy'>;

/** One tool of a shop: the object, which type of tool it said it is, and whether it is the one of its type that is used. */
export interface ShopTool {
    object: string;
    type: string;
    default: boolean;
}

/** What there is to say of a shop (`shop_info` in `partcad_utils.shops`). */
export interface Shop {
    alias: string;
    name: string;
    desc?: string;
    tools: ShopTool[];
    /** How many objects have a Build vs Buy choice of their own here. */
    choices: number;
}

/** What was asked of the shops cannot be done, as the sentence that says why. */
export class ShopError extends Error {}

/** What the default shop is called until somebody calls it something else. */
export const DEFAULT_SHOP_NAME = 'My garage';

const MAX_ALIAS = 64;
const MAX_NAME = 80;
const ALIAS = /^[A-Za-z0-9](?:[A-Za-z0-9._-]{0,62}[A-Za-z0-9_-])?$/;
/** What Windows gives to devices, with any extension. */
const RESERVED = /^(?:con|prn|aux|nul|com[0-9]|lpt[0-9])(?:\..*)?$/i;

const ROOT = 'shops';
/** What that directory was called while there was only the one shop. */
const FORMER_ROOT = 'garage';

/** Why `alias` cannot be a shop's, or undefined where it can (`alias_problem`). */
export function aliasProblem(alias: string): string | undefined {
    if (!alias) {
        return 'A shop has an alias.';
    }
    if (!ALIAS.test(alias) || RESERVED.test(alias)) {
        return (
            `'${alias}' cannot be the alias of a shop: use up to ${MAX_ALIAS} letters, digits, '.', '_' and '-', ` +
            'starting with a letter or a digit.'
        );
    }
    return undefined;
}

/** An alias made of a name - 'The lab, downstairs' is 'the-lab-downstairs' - or '' where it has nothing to go by (`alias_for`). */
export function aliasFor(name: string): string {
    const alias = name
        .normalize('NFKD')
        .replace(/[^\x00-\x7f]/g, '')
        .toLowerCase()
        .replace(/[^a-z0-9]+/g, '-')
        .replace(/^-+|-+$/g, '')
        .slice(0, MAX_ALIAS)
        .replace(/-+$/, '');
    return aliasProblem(alias) ? '' : alias;
}

/** `aliasFor(name)`, or where a shop has that one already the first of `<alias>-2`, `<alias>-3`... that is free. */
export function freeAliasFor(name: string, stateDir?: string): string {
    const base = aliasFor(name);
    let alias = base;
    for (let n = 2; alias && aliasTaken(alias, stateDir); n++) {
        const suffix = `-${n}`;
        alias = base.slice(0, MAX_ALIAS - suffix.length).replace(/-+$/, '') + suffix;
    }
    return alias;
}

/** Why `name` cannot be what a shop is called, or undefined where it can (`name_problem`). */
export function nameProblem(name: string): string | undefined {
    if (!name.trim()) {
        return 'A shop has a name.';
    }
    // As many characters as Python counts, and the ones it calls printable.
    if ([...name].length > MAX_NAME || /[\p{C}\p{Z}]/u.test(name.replace(/ /g, ''))) {
        return `A shop's name is one line of up to ${MAX_NAME} characters.`;
    }
    return undefined;
}

function isDirectory(directory: string): boolean {
    try {
        return fs.statSync(directory).isDirectory();
    } catch {
        return false;
    }
}

/**
 * Where every shop of an internal state directory lives, `<state dir>/shops`.
 *
 * A directory by the former name is given this one, by whoever looks first: this
 * or the CLI (`shops_root`). Where that cannot be done it is used where it is.
 */
export function shopsRoot(stateDir: string = internalStateDir()): string {
    const root = path.join(stateDir, ROOT);
    const former = path.join(stateDir, FORMER_ROOT);
    if (!fs.existsSync(root) && isDirectory(former)) {
        try {
            fs.renameSync(former, root);
        } catch {
            // Unless another process has just done it.
            return isDirectory(root) ? root : former;
        }
    }
    return root;
}

/** A shop's directory, by its alias: the one in use by default. */
export function shopDirectory(stateDir?: string, shop: string = currentShop()): string {
    const problem = aliasProblem(shop);
    if (problem) {
        throw new ShopError(problem);
    }
    return path.join(shopsRoot(stateDir), shop);
}

/**
 * Written beside the target and renamed over it, so that a reader - the CLI, another window - never sees half a file.
 *
 * With `secret`, for its owner alone to read, and made as such a file rather than made so afterwards.
 */
export function writeJson(file: string, data: unknown, secret = false): void {
    const directory = path.dirname(file);
    fs.mkdirSync(secret ? path.dirname(directory) : directory, { recursive: true });
    if (secret) {
        // That one alone, and not whatever it is in, which is as it always is.
        fs.mkdirSync(directory, { recursive: true, mode: 0o700 });
    }
    const temporary = `${file}.${process.pid}.tmp`;
    fs.writeFileSync(temporary, JSON.stringify(data, null, 2) + '\n', {
        encoding: 'utf8',
        ...(secret ? { mode: 0o600 } : {}),
    });
    fs.renameSync(temporary, file);
}

export function readJson(file: string): unknown {
    try {
        return JSON.parse(fs.readFileSync(file, 'utf8'));
    } catch {
        return undefined;
    }
}

/** The alias of every shop: `default` first, whether or not it holds anything. */
export function shopAliases(stateDir?: string): string[] {
    const root = shopsRoot(stateDir);
    let entries: string[] = [];
    try {
        entries = fs.readdirSync(root);
    } catch {
        // None but the one there always is.
    }
    const others = entries.filter(
        (alias) => alias !== DEFAULT_SHOP && !aliasProblem(alias) && isDirectory(path.join(root, alias)),
    );
    const key = (alias: string) => alias.toLowerCase();
    others.sort((a, b) => (key(a) < key(b) ? -1 : key(a) > key(b) ? 1 : a < b ? -1 : 1));
    return [DEFAULT_SHOP, ...others];
}

/** What a shop's own file says of it, each only where it says one. */
function about(shop: string, stateDir?: string): { name?: string; desc?: string } {
    const said = readJson(path.join(shopDirectory(stateDir, shop), 'shop.json')) as Record<string, unknown> | undefined;
    const name = said?.name;
    const desc = said?.desc;
    return {
        ...(typeof name === 'string' && !nameProblem(name) ? { name: name.trim() } : {}),
        ...(typeof desc === 'string' && desc ? { desc } : {}),
    };
}

/** What a shop is called, for people to read: its alias, where nobody called it anything. */
export function shopName(shop: string, stateDir?: string): string {
    return about(shop, stateDir).name ?? (shop === DEFAULT_SHOP ? DEFAULT_SHOP_NAME : shop);
}

/** Everything there is to show of a shop. */
export function readShop(shop: string, stateDir?: string): Shop {
    const { desc } = about(shop, stateDir);
    return {
        alias: shop,
        name: shopName(shop, stateDir),
        ...(desc ? { desc } : {}),
        tools: readTools(stateDir, shop),
        choices: Object.values(readAllChoices(stateDir, shop)).filter((choices) => Object.keys(choices).length > 0)
            .length,
    };
}

function requireShop(shop: string, stateDir?: string): void {
    if (!shopAliases(stateDir).includes(shop)) {
        throw new ShopError(`There is no shop '${shop}' on this computer.`);
    }
}

/** Why `alias` cannot be given to a new shop, or to the shop `but`; undefined where it can. */
export function aliasTaken(alias: string, stateDir?: string, but?: string): string | undefined {
    // One directory to a file system that does not tell the case of a letter, so one alias everywhere.
    const taken = shopAliases(stateDir).find((one) => one.toLowerCase() === alias.toLowerCase() && one !== but);
    return aliasProblem(alias) ?? (taken === undefined ? undefined : `There is a shop '${taken}' already.`);
}

/** Make an empty shop. */
export function addShop(alias: string, said: { name?: string; desc?: string } = {}, stateDir?: string): void {
    const problem = aliasTaken(alias, stateDir);
    if (problem) {
        throw new ShopError(problem);
    }
    if (said.name && nameProblem(said.name)) {
        throw new ShopError(nameProblem(said.name) as string);
    }
    fs.mkdirSync(shopDirectory(stateDir, alias), { recursive: true });
    describeShop(alias, said, stateDir);
}

/** Say what a shop is called, and what it is. What is left out stays as it was; '' takes it away. */
export function describeShop(shop: string, said: { name?: string; desc?: string }, stateDir?: string): void {
    requireShop(shop, stateDir);
    if (said.name && nameProblem(said.name)) {
        throw new ShopError(nameProblem(said.name) as string);
    }
    const now: Record<string, string> = { ...about(shop, stateDir) };
    for (const key of ['name', 'desc'] as const) {
        const value = said[key]?.trim();
        if (value) {
            now[key] = value;
        } else if (value !== undefined) {
            delete now[key];
        }
    }
    const file = path.join(shopDirectory(stateDir, shop), 'shop.json');
    if (Object.keys(now).length > 0) {
        writeJson(file, now);
    } else {
        fs.rmSync(file, { force: true });
    }
}

/** Refer to a shop by another alias, with everything in it. */
export function changeAlias(shop: string, alias: string, stateDir?: string): void {
    if (shop === DEFAULT_SHOP) {
        throw new ShopError(`The alias '${DEFAULT_SHOP}' stays: rename the shop to call it something else.`);
    }
    requireShop(shop, stateDir);
    const problem = aliasTaken(alias, stateDir, shop);
    if (problem) {
        throw new ShopError(problem);
    }
    if (alias !== shop) {
        fs.renameSync(shopDirectory(stateDir, shop), shopDirectory(stateDir, alias));
    }
}

/** Remove a shop and everything in it, which whoever calls this has asked about. */
export function removeShop(shop: string, stateDir?: string): void {
    if (shop === DEFAULT_SHOP) {
        throw new ShopError('The default shop is always there, and cannot be removed.');
    }
    requireShop(shop, stateDir);
    const directory = shopDirectory(stateDir, shop);
    if (fs.lstatSync(directory).isSymbolicLink()) {
        // Somebody keeps it elsewhere. What is taken away is its being a shop here.
        fs.unlinkSync(directory);
    } else {
        fs.rmSync(directory, { recursive: true });
    }
}

/** The directory the Build vs Buy choices are kept in, in an internal state directory. */
export function bvbDirectory(stateDir?: string, shop?: string): string {
    return path.join(shopDirectory(stateDir, shop), 'bvb');
}

/**
 * The tools of a shop, in the order they were added (`load_tools`).
 *
 * What does not read as a tool is passed over, and so is a second default of
 * one type: whoever asks which printer to use gets one answer, or none.
 */
export function readTools(stateDir?: string, shop?: string): ShopTool[] {
    try {
        return toolsIn(path.join(shopDirectory(stateDir, shop), 'tools.json'));
    } catch (error) {
        if (error instanceof ShopError) {
            throw error;
        }
        return [];
    }
}

/** The tools a file lists. Throws where it is no list of tools. */
function toolsIn(file: string): ShopTool[] {
    const said = JSON.parse(fs.readFileSync(file, 'utf8')) as { tools?: unknown } | null;
    const listed = said !== null && typeof said === 'object' && !Array.isArray(said) ? (said.tools ?? []) : undefined;
    if (!Array.isArray(listed)) {
        throw new Error("it does not have a list of 'tools'");
    }
    const found: ShopTool[] = [];
    for (const one of listed as Record<string, unknown>[]) {
        if (typeof one?.object !== 'string' || !one.object || typeof one.type !== 'string' || !one.type) {
            continue;
        }
        if (found.some((tool) => tool.object === one.object)) {
            continue;
        }
        const first = !found.some((tool) => tool.type === one.type && tool.default);
        found.push({ object: one.object, type: one.type, default: one.default === true && first });
    }
    return found;
}

/**
 * The tools of a shop that are about to be changed and saved (`changing_tools`).
 *
 * A list that is there and cannot be read is refused: taken for one with no
 * tools, as `readTools` takes it, it would be saved as one.
 */
function toolsToChange(stateDir: string | undefined, shop: string): ShopTool[] {
    const file = path.join(shopDirectory(stateDir, shop), 'tools.json');
    try {
        return toolsIn(file);
    } catch (error: any) {
        if (error?.code === 'ENOENT') {
            return [];
        }
        throw new ShopError(
            `The tools of the shop '${shopName(shop, stateDir)}' cannot be read, and are left as they are. ` +
                `Mend '${file}', or remove it: ${error?.message ?? error}`,
        );
    }
}

/** Save a shop's tools. */
function writeTools(tools: ShopTool[], stateDir: string | undefined, shop: string): void {
    requireShop(shop, stateDir);
    writeJson(path.join(shopDirectory(stateDir, shop), 'tools.json'), { tools });
}

/**
 * Put a tool in a shop, or change the one there is (`with_tool`).
 *
 * `isDefault` marks it as the one of its type, and the one that was no longer
 * is; false marks it as not; left out, an old one stays as it was and a new one
 * is the default of its type where there is none. Says whether it is one now.
 */
export function putTool(object: string, type: string, shop: string, isDefault?: boolean, stateDir?: string): boolean {
    const tools = toolsToChange(stateDir, shop);
    let entry = tools.find((tool) => tool.object === object);
    let mark = isDefault;
    if (entry === undefined) {
        mark ??= !tools.some((tool) => tool.type === type && tool.default);
        entry = { object, type, default: false };
        tools.push(entry);
    } else if (entry.type !== type) {
        // Another tool than it was. The default of what it is now is not decided by what it was.
        entry.type = type;
        entry.default = false;
    }
    if (mark !== undefined) {
        for (const tool of tools) {
            if (mark && tool.type === type) {
                tool.default = false;
            }
        }
        entry.default = mark;
    }
    writeTools(tools, stateDir, shop);
    return entry.default;
}

/** Take a tool out of a shop. Which of the others of its type is used instead is not decided for anybody. */
export function takeTool(object: string, shop: string, stateDir?: string): void {
    writeTools(
        toolsToChange(stateDir, shop).filter((tool) => tool.object !== object),
        stateDir,
        shop,
    );
}

/**
 * The default tool of each type, `{type: object}`, or none.
 *
 * What a request about how something is made is sent (`partcad_utils.shops.
 * default_tools`): a printed part is routed, analysed and checked as its
 * printer prints it. A list that cannot be read is one with no tools, as a file
 * of choices that cannot be is.
 */
export function readDefaultTools(stateDir?: string): Record<string, string> {
    return Object.fromEntries(
        readTools(stateDir)
            .filter((tool) => tool.default)
            .map((tool) => [tool.type, tool.object]),
    );
}

/**
 * The methods that work with the shop: the ones that make something, or say
 * how it is made ('_in_workshop' in the daemon's `core/operations.py`).
 */
export const WORKSHOP_METHODS: ReadonlySet<string> = new Set([
    'assembly.guide',
    'cae.analyze',
    'cae.export',
    'cae.render',
    'cam.settings',
    'inspect.object',
    'manufacturing.plan',
    'qual.report',
    'qual.sim.export',
    'qual.sim.render',
    'qual.simulate',
]);

/**
 * `params` as `method` is asked with them: with every object's choices and the
 * default tools, for a method that works with them and was given none.
 */
export function withWorkshop(method: string, params: any, stateDir?: string): any {
    if (!WORKSHOP_METHODS.has(method)) {
        return params;
    }
    return { bvb: readAllChoices(stateDir), tools: readDefaultTools(stateDir), ...params };
}

/**
 * An object's name as a file name: every byte of its UTF-8 outside
 * `[A-Za-z0-9_.~-]` as `%XX`.
 *
 * `encodeURIComponent` leaves five more characters alone than Python's `quote`
 * does, and `*` among them is not allowed in a Windows file name, so those five
 * are encoded too.
 */
export function escapeName(name: string): string {
    return encodeURIComponent(name).replace(
        /[!'()*]/g,
        (character) => `%${character.charCodeAt(0).toString(16).toUpperCase()}`,
    );
}

/** The file one object's choices are kept in. */
export function bvbPath(object: string, stateDir?: string): string {
    return path.join(bvbDirectory(stateDir), `${escapeName(object)}.json`);
}

/**
 * The choices last saved for an object, or none.
 *
 * A missing file is the ordinary case - nobody has moved a switch yet - and a
 * file that cannot be read or parsed is treated the same way: the defaults are a
 * table the user can work from, and an error over a preference is not.
 */
export function readChoices(object: string, stateDir?: string): Choices {
    try {
        return cleanChoices(JSON.parse(fs.readFileSync(bvbPath(object, stateDir), 'utf8')));
    } catch {
        return {};
    }
}

/** Only what reads as a choice, out of a parsed file: a name, and 'build' or 'buy'. */
function cleanChoices(parsed: unknown): Choices {
    const choices = (parsed as { choices?: unknown })?.choices;
    if (choices === null || typeof choices !== 'object' || Array.isArray(choices)) {
        return {};
    }
    const result: Choices = {};
    for (const [name, value] of Object.entries(choices as Record<string, unknown>)) {
        if (value === 'build' || value === 'buy') {
            result[name] = value;
        }
    }
    return result;
}

/**
 * Every object's saved choices, by the object's name as its file says it.
 *
 * What the Bill of Materials and Buy tabs send with their requests, as `pc bom`
 * and `pc supply quote` do (`partcad_utils.shops.load_all_bvb`): the name the
 * daemon resolves the object to is the key, and it picks. A file that cannot be
 * read is skipped, as one with no choices would be.
 */
export function readAllChoices(stateDir?: string, shop?: string): Record<string, Choices> {
    const directory = bvbDirectory(stateDir, shop);
    const found: Record<string, Choices> = {};
    let entries: string[];
    try {
        entries = fs.readdirSync(directory).sort();
    } catch {
        return found;
    }
    for (const entry of entries) {
        if (!entry.endsWith('.json')) {
            continue;
        }
        try {
            const parsed = JSON.parse(fs.readFileSync(path.join(directory, entry), 'utf8')) as unknown;
            const object = (parsed as { object?: unknown })?.object;
            if (typeof object === 'string') {
                found[object] = cleanChoices(parsed);
            }
        } catch {
            // Not a file of choices: none.
        }
    }
    return found;
}

/** Keep an object's choices, replacing what was kept. A shop is made by adding it, and not by choosing in it. */
export function writeChoices(object: string, choices: Choices, stateDir?: string): void {
    requireShop(currentShop(), stateDir);
    writeJson(bvbPath(object, stateDir), { object, choices });
}
