//
// PartCAD, 2026
//
// Licensed under Apache License, Version 2.0.
//
// What the file types a tab shows read: which of its controls do anything.
//
// A file type says which options it reads, under 'reads:' (docs/design/
// export-and-render.md, 7.2), and the daemon answers it for every type of a
// subject in 'output.formats': the groups a type reads whole and the fields it
// reads outside them, or null for a type that says nothing - which reads
// whatever it is handed, as far as PartCAD can tell. The same answer says what
// each group holds ('groups'), so that this side expands a 'reads' with the
// daemon's groups rather than with a copy that could come to disagree.
//
// That is what a tab enables a control by, in place of the reasons the webview
// used to carry written in (7.2, last paragraph; 10.2): the 2D tab's Size is
// there to use where the picture it shows - PartCAD's PNG, or the package's that
// replaced it - reads 'size', and where it does not, the control says which type
// does not read which option, as 'pc design render' warns of it.
//

/** One entry of 'output.formats': the fields this reads of it. */
export interface FormatReads {
    name: string;
    /** What '-t' takes: the name, or '<package>:<name>'. */
    type: string;
    nickname?: string | null;
    package?: string | null;
    verb: string;
    reads?: string[] | null;
}

/** What 'output.formats' answers, as far as this reads it. */
export interface FormatsAnswer {
    formats?: FormatReads[];
    /** What each group a 'reads' names holds, field by field; absent from a daemon from before. */
    groups?: Record<string, string[]>;
    /**
     * The packages it would have had to fetch to say more (it fetches none):
     * what depends on them is not listed, and what is listed may be replaced
     * once they are loaded - an answer that says it does not know yet.
     */
    // eslint-disable-next-line @typescript-eslint/naming-convention
    not_loaded?: string[];
}

/** Whether a control works: true, or the sentence saying why not. The view panel's 'Capability'. */
export type Reading = true | string;

/**
 * How an option is typed on the command line, which is what a sentence about it
 * names - as the daemon's warnings do ('_asked_options'): a switch that says
 * something when it is off by its '--no-' half.
 */
export function typed(option: string): string {
    if (option === 'visuals' || option === 'credit' || option === 'legend') {
        return `--no-${option}`;
    }
    return `--${option.replace(/_/g, '-')}`;
}

/** '<nickname> (<package>)', as "Save to ..." lists a type ('labelOf' in 'common/saveTo.ts'). */
function labelOf(entry: FormatReads): string {
    return `${entry.nickname || entry.name.toUpperCase()} (${entry.package || 'PartCAD'})`;
}

/**
 * The types of one answer of 'output.formats', asked which options each reads.
 *
 * A type the answer does not list - a daemon from before 'output.formats', or a
 * package not loaded yet - is one nothing is known of, and reads whatever it is
 * handed: a control is not taken away on a guess. Neither is one of a type that
 * says nothing ('reads' null), which is what 7.2 makes of it.
 */
export class TypeReads {
    private readonly entries: FormatReads[];
    private readonly groups: Record<string, string[]>;
    /** The packages the answer would have had to load to say all of it ('not_loaded'). */
    public readonly notLoaded: string[];

    constructor(answer: FormatsAnswer | undefined, verb = 'render') {
        this.entries = Array.isArray(answer?.formats) ? answer.formats.filter((entry) => entry?.verb === verb) : [];
        this.groups = answer?.groups && typeof answer.groups === 'object' ? answer.groups : {};
        this.notLoaded = Array.isArray(answer?.not_loaded)
            ? answer.not_loaded.filter((name): name is string => typeof name === 'string')
            : [];
    }

    /**
     * Whether the answer is the whole of it: false where it says packages it
     * did not load - before a run has loaded its plugin - whose types may add
     * to what it lists or replace it (review D3). Decided by such an answer, a
     * control is decided on a guess.
     */
    public get known(): boolean {
        return this.notLoaded.length === 0;
    }

    /** What a control that cannot be decided yet says: which package is not loaded, and when it will be. */
    public notKnown(until: string): string {
        return `Not known yet: PartCAD has not loaded ${this.notLoaded.join(', ')}. It will be ${until}.`;
    }

    /**
     * Whether the answer lists any type of the verb: false for a daemon that
     * could not say, of which nothing is known - and which takes nothing away.
     */
    public get listed(): boolean {
        return this.entries.length > 0;
    }

    /** The entry '-t <type>' names, if the answer lists it. */
    public entry(type: string): FormatReads | undefined {
        return this.entries.find((entry) => entry.type === type);
    }

    /** Every field 'type' reads, or undefined where it reads whatever it is handed. */
    public fields(type: string): Set<string> | undefined {
        const reads = this.entry(type)?.reads;
        if (!Array.isArray(reads)) {
            return undefined;
        }
        const fields = new Set<string>();
        for (const read of reads) {
            const members = this.groups[read];
            for (const field of Array.isArray(members) ? members : [read]) {
                fields.add(field);
            }
        }
        return fields;
    }

    /** Whether 'type' reads 'option'. */
    public reads(type: string, option: string): boolean {
        const fields = this.fields(type);
        return fields === undefined || fields.has(option);
    }

    /**
     * Whether a control setting 'option' of a picture of 'type' works: true, or
     * which type does not read which option - and, where one of 'instead' does,
     * which, and what makes it the one shown ('how').
     */
    public reading(type: string, option: string, instead?: { type: string; how: string }): Reading {
        if (this.reads(type, option)) {
            return true;
        }
        const entry = this.entry(type);
        const said = `${entry ? labelOf(entry) : type} does not read ${typed(option)}`;
        const other = instead !== undefined ? this.entry(instead.type) : undefined;
        if (instead !== undefined && other !== undefined && this.reads(instead.type, option)) {
            return `${said}; ${labelOf(other)} does: ${instead.how}`;
        }
        return said;
    }
}

/** Every control of a tab, until 'output.formats' has answered: said, rather than enabled on a guess. */
export const ASKING_READS = 'Asking PartCAD what the file type of this picture reads…';
