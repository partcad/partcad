//
// PartCAD, 2026
//
// Licensed under Apache License, Version 2.0.
//
// The kinds of tool there are, as this extension words and draws them.
//
// `partcad_utils.tool_kinds` is the table of them -- a part or an assembly names
// one under `tool: type:` -- and a kind is added there first:
// `tests/partcad_utils/test_tool_kinds.py` holds the names here to it, and that
// each has an icon. A type this does not know, which a newer PartCAD wrote into a
// shop, is shown by its name and with the icon of tools in general.
//

export interface ToolKind {
    /** The type, as `tool: type:` and `tools.json` spell it. */
    name: string;
    /** What one is called, as the start of a line. */
    label: string;
    /** What the default one of a shop is used for. */
    use: string;
}

export const TOOL_KINDS: readonly ToolKind[] = [
    { name: 'cnc', label: 'CNC machine', use: 'what is milled or routed is made on it' },
    { name: 'laser', label: 'Laser cutter', use: 'what is laser-cut is made on it' },
    { name: 'drill', label: 'Drill', use: 'what is drilled is made with it' },
    { name: 'saw', label: 'Saw', use: 'stock is cut to length with it' },
    {
        name: '3d-printer',
        label: '3D printer',
        use: 'printed parts that you build are routed, checked and analysed as it prints them',
    },
    { name: 'driver', label: 'Driver', use: 'instructions that ask for a driver mean it' },
    { name: 'holder', label: 'Holder', use: 'instructions that ask for a holder mean it' },
];

/** What is known of a type of tool: by its name alone, where nothing more is. */
export function toolKind(name: string): ToolKind {
    return TOOL_KINDS.find((kind) => kind.name === name) ?? { name, label: name, use: 'it is the one that is used' };
}
