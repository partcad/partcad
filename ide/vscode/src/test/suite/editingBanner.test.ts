//
// PartCAD, 2026
//
// Licensed under Apache License, Version 2.0.
//
// The editor while an object is edited in another application: what the banner
// says, what is said when the application closes, and that every PartCAD
// command is paused meanwhile.
//

import * as assert from 'assert';
import * as fs from 'fs';
import * as path from 'path';

import {
    EDITING_CONTEXT,
    bannerHtml,
    downloadMessage,
    failureReport,
    firstStep,
    outcomeDetails,
    outcomeIsWarning,
    outcomeMessage,
    showImageDownload,
    stoppedMessage,
} from '../../editingBanner';

suite('Editing an object in another application', () => {
    test('the banner names the object and the application, and how to come back', () => {
        const html = bannerHtml('bracket', 'FreeCAD', 'n0nce', 'vscode-resource:');
        assert.ok(html.includes('Editing bracket in FreeCAD'));
        assert.ok(html.includes('close FreeCAD'));
        assert.ok(html.includes('Stop waiting'));
        // And what stopping costs, before anybody presses it.
        assert.ok(html.includes('not brought back'));
    });

    test('the banner runs only its own script', () => {
        const html = bannerHtml('bracket', 'FreeCAD', 'n0nce', 'vscode-resource:');
        assert.ok(html.includes("script-src 'nonce-n0nce'"));
        assert.ok(html.includes('<script nonce="n0nce">'));
    });

    test('a name is text in the banner, not markup', () => {
        // Object names come from a package somebody else may have written.
        const html = bannerHtml('<img src=x onerror=alert(1)>', 'FreeCAD', 'n', 'c');
        assert.ok(!html.includes('<img src=x'));
        assert.ok(html.includes('&lt;img src=x'));
    });

    test('the banner says what PartCAD did, starting before it has said anything', () => {
        const html = bannerHtml('bracket', 'FreeCAD', 'n0nce', 'vscode-resource:');
        assert.ok(html.includes('What PartCAD did'));
        assert.ok(html.includes(`<li>${firstStep('bracket', 'FreeCAD')}</li>`));
        // And it listens for the steps `pc ide open` reports, asking for any it missed.
        assert.ok(html.includes("message.type !== 'steps'"));
        assert.ok(html.includes("vscode.postMessage('ready')"));
    });

    test('the steps name the route PartCAD took', () => {
        const html = bannerHtml('bracket', 'FreeCAD', 'n', 'c', [
            'FreeCAD is not installed on this machine, so PartCAD runs it in a container.',
            "Opening /w/bracket.step in FreeCAD (container 'partcad-open-freecad-1', DISPLAY=:0).",
        ]);
        assert.ok(html.includes('so PartCAD runs it in a container.'));
        assert.ok(html.includes('container &#39;partcad-open-freecad-1&#39;'));
    });

    test('a step is text in the banner, not markup', () => {
        // A step names paths and images, which come from packages.
        const html = bannerHtml('bracket', 'FreeCAD', 'n', 'c', ['<img src=x onerror=alert(1)>']);
        assert.ok(!html.includes('<img src=x'));
        // The page sets each step as text when it is sent one, too.
        assert.ok(html.includes('item.textContent = String(step)'));
    });

    test('nothing changed is said as such', () => {
        assert.strictEqual(
            outcomeMessage('bracket', 'FreeCAD', { detail: '', method: 'native', changed: false }),
            "FreeCAD closed; 'bracket' is unchanged.",
        );
    });

    test('an edit written back says where it went', () => {
        const message = outcomeMessage('bracket', 'Blender', {
            detail: '',
            method: 'docker',
            changed: true,
            writtenBack: '/w/bracket.3mf',
        });
        assert.ok(message.startsWith("Saved your changes to 'bracket'"));
        assert.ok(message.includes('/w/bracket.3mf'));
    });

    test('an edit that could not be written back says where it is instead', () => {
        const message = outcomeMessage('bracket', 'FreeCAD', {
            detail: '',
            method: 'native',
            changed: true,
            writtenBack: null,
            edited: '/w/.partcad/open/bracket-1.step',
        });
        assert.ok(message.includes('/w/.partcad/open/bracket-1.step'));
        assert.ok(message.includes('left as it was'));
    });

    test('an application that exited unhappily having changed nothing is a warning with its status', () => {
        const outcome = {
            detail: 'FreeCAD is installed on this machine (/usr/bin/freecad).',
            method: 'native',
            changed: false,
            exitCode: 127,
        };
        assert.strictEqual(
            outcomeMessage('bracket', 'FreeCAD', outcome),
            "FreeCAD exited with status 127; 'bracket' is unchanged.",
        );
        assert.ok(outcomeIsWarning(outcome));
        assert.ok(!outcomeIsWarning({ detail: '', method: 'native', changed: false, exitCode: 0 }));
        assert.ok(
            outcomeDetails({ ...outcome, steps: ['Opening x in FreeCAD.'] }).includes('1. Opening x in FreeCAD.'),
        );
    });

    test('a failure says what PartCAD tried before why it failed, in the text a notification shows', () => {
        const report = failureReport('bracket', 'FreeCAD', {
            error: 'pull access denied for freecad/freecad\nCheck the image name.',
            attempted:
                'FreeCAD is not installed on this machine, so PartCAD tried to run it in a container from the image freecad/freecad.',
            method: 'docker',
            steps: ['FreeCAD is not installed on this machine, so PartCAD runs it in a container.'],
        });
        assert.strictEqual(
            report.summary,
            "Could not edit 'bracket' in FreeCAD. FreeCAD is not installed on this machine, so PartCAD tried to run " +
                'it in a container from the image freecad/freecad. pull access denied for freecad/freecad Check the ' +
                'image name.',
        );
        // A notification shows no line breaks; the details keep them.
        assert.ok(!report.summary.includes('\n'));
        assert.ok(report.details.includes('pull access denied for freecad/freecad\nCheck the image name.'));
        assert.ok(report.details.includes('1. FreeCAD is not installed on this machine'));
    });

    test('the details have everything else that is known', () => {
        const { details } = failureReport('bracket', 'FreeCAD', {
            error: 'PartCAD failed unexpectedly: KeyError: OSType',
            attempted: 'PartCAD tried to run FreeCAD installed on this machine (/usr/bin/freecad).',
            method: 'native',
            command: ['/usr/bin/freecad', '/w/bracket.step'],
            exitCode: 1,
            steps: [],
            unexpected: true,
            status: 1,
            log: 'Traceback (most recent call last):\nKeyError: OSType',
        });
        assert.ok(details.includes('Command: /usr/bin/freecad /w/bracket.step'));
        assert.ok(details.includes('FreeCAD exited with status 1.'));
        assert.ok(details.includes('pc adhoc ide open exited with status 1.'));
        assert.ok(details.includes('KeyError: OSType'));
        assert.ok(details.includes('bug in PartCAD'));
    });

    test('a failure before either route was chosen says neither was tried', () => {
        // So that nobody goes looking at Docker, or at FreeCAD, for a file that
        // could not be converted.
        const { summary, details } = failureReport('bracket', 'Blender', {
            error: 'The daemon could not read bracket.step',
            method: null,
            steps: ['Converting /w/bracket.step to STL for Blender...'],
        });
        assert.strictEqual(summary, "Could not edit 'bracket' in Blender. The daemon could not read bracket.step");
        assert.ok(details.includes('PartCAD did not get as far as starting Blender.'));
        assert.ok(details.includes('1. Converting /w/bracket.step to STL for Blender...'));
    });

    test('a failure from an older PartCAD is shown with what there is', () => {
        const report = failureReport('bracket', 'FreeCAD', {
            error: 'FreeCAD was not found on this machine.',
            steps: [],
        });
        assert.strictEqual(
            report.summary,
            "Could not edit 'bracket' in FreeCAD. FreeCAD was not found on this machine.",
        );
        assert.ok(!report.details.includes('did not get as far'));
    });

    test('a download says how far it has got in the words beside its bar', () => {
        const megabyte = 1024 * 1024;
        const download = {
            image: 'linuxserver/freecad:latest',
            downloaded: 312 * megabyte,
            total: 740 * megabyte,
            layers: 9,
            layersDone: 3,
            fraction: 0.4234,
            finished: false,
            failed: false,
        };
        assert.strictEqual(downloadMessage(download), '42%, 312 of 740 MB, 3 of 9 layers');
        // Before any layer has said how big it is.
        assert.strictEqual(
            downloadMessage({ ...download, downloaded: 0, total: 0, layers: 0, layersDone: 0, fraction: 0 }),
            '0%',
        );
    });

    test('stopping during a download does not say the application is open', () => {
        const during = stoppedMessage('bracket', 'FreeCAD', true);
        assert.ok(during.includes('FreeCAD was not started'));
        assert.ok(!during.includes('still open'));
        assert.ok(stoppedMessage('bracket', 'FreeCAD', false).includes('It is still open'));
    });

    test('the download notice is up from the first report until the last', () => {
        const download = {
            image: 'linuxserver/freecad:latest',
            downloaded: 1,
            total: 2,
            layers: 1,
            layersDone: 0,
            fraction: 0.5,
            finished: false,
            failed: false,
        };
        const notice = showImageDownload('FreeCAD', () => undefined);
        assert.strictEqual(notice.active, false);
        notice.update(download);
        assert.strictEqual(notice.active, true);
        notice.update({ ...download, fraction: 1, finished: true });
        assert.strictEqual(notice.active, false);
        // And a report after the end does not bring it back.
        notice.update(download);
        assert.strictEqual(notice.active, false);
        notice.dispose();
    });

    test('a download that failed part of the way ends its notice, and the next name starts its own', () => {
        const first = {
            image: 'linuxserver/freecad:latest-amd64',
            downloaded: 1,
            total: 2,
            layers: 1,
            layersDone: 0,
            fraction: 0.5,
            finished: false,
            failed: false,
        };
        const notice = showImageDownload('FreeCAD', () => undefined);
        notice.update(first);
        notice.update({ ...first, failed: true });
        assert.strictEqual(notice.active, false);
        // The same image again is the one that ended: nothing to show.
        notice.update(first);
        assert.strictEqual(notice.active, false);
        // Another image is another download.
        notice.update({ ...first, image: 'linuxserver/freecad:latest', fraction: 0.1 });
        assert.strictEqual(notice.active, true);
        notice.dispose();
        assert.strictEqual(notice.active, false);
        // And nothing after the end of the open brings one back.
        notice.update({ ...first, image: 'yet/another:1' });
        assert.strictEqual(notice.active, false);
    });

    test('a download over before it was first reported shows nothing', () => {
        const notice = showImageDownload('FreeCAD', () => undefined);
        notice.update({
            image: 'x',
            downloaded: 0,
            total: 0,
            layers: 0,
            layersDone: 0,
            fraction: 1,
            finished: true,
            failed: false,
        });
        assert.strictEqual(notice.active, false);
        notice.dispose();
    });

    test('every PartCAD command is paused while an application is open', () => {
        // A command added later without this would run against a package that
        // is about to be replaced -- so it is checked for every one of them.
        const manifest = JSON.parse(fs.readFileSync(path.join(__dirname, '..', '..', '..', 'package.json'), 'utf8'));
        const unguarded = (manifest.contributes.commands as { command: string; enablement?: string }[])
            .filter((command) => command.enablement !== `!${EDITING_CONTEXT}`)
            .map((command) => command.command);
        assert.deepStrictEqual(unguarded, []);
    });
});
