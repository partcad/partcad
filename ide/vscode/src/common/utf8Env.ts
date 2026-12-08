//
// PartCAD, 2026
//
// Licensed under Apache License, Version 2.0.
//
// The environment a `pc` this extension runs gets: the caller's, with the
// child's text encoding pinned to UTF-8.
//
// What travels between the two processes is UTF-8 either way -- Node writes a
// string to a pipe as UTF-8 and decodes what comes back the same way -- but
// Python chooses the encoding of its own streams from the locale, which is
// UTF-8 on Linux and macOS and the ANSI code page on Windows. So a `pc lint
// --stdin` there was handed an editor buffer it decoded with cp1252: a
// description with an umlaut in it arrived as mojibake, and a byte the code
// page has no character for killed the decoder and took the findings with it.
// `pc` reads its own end as UTF-8 as well (see `_lint_files`), and writes UTF-8
// to a pipe on its own (`partcad_utils.output_encoding`); this is the other half
// of the same agreement, and it covers every `pc` this runs -- including a `pc`
// older than that, which is exactly the one "Update PartCAD" runs.
//
// A module of its own because both `backend.ts` and `provision.ts` run `pc`, and
// `backend.ts` imports `provision.ts`.
//

export function utf8Env(env?: NodeJS.ProcessEnv): NodeJS.ProcessEnv {
    return {
        ...(env ?? process.env),
        // eslint-disable-next-line @typescript-eslint/naming-convention
        PYTHONUTF8: '1',
        // eslint-disable-next-line @typescript-eslint/naming-convention
        PYTHONIOENCODING: 'utf-8',
    };
}
