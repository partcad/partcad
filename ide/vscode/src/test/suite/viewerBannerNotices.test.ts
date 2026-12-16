//
// PartCAD, 2026
//
// Licensed under Apache License, Version 2.0.
//
// A notification for each banner the Digital Thread draws.
//
// Somebody who has gone to another editor sees none of the panel's banners, so
// the host keeps a progress notification up for each, saying the same, until it
// goes - and says every modal banner in an error or a warning notification.
//

import * as assert from 'assert';

import { BannerNotices, NoticeHandle } from '../../viewer/bannerNotices';
import { noticeWords, sentence } from '../../viewer/PartcadViewer';

/** Every notification put up, with what it said in turn and whether it is down. */
function notifications(): { opened: { said: string[]; ended: boolean }[]; open: (text: string) => NoticeHandle } {
    const opened: { said: string[]; ended: boolean }[] = [];
    return {
        opened,
        open: (text) => {
            const notice = { said: [text], ended: false };
            opened.push(notice);
            return { update: (words) => notice.said.push(words), end: () => (notice.ended = true) };
        },
    };
}

suite('A notification for each banner of the Digital Thread', () => {
    test('a banner is notified while it is up, its words kept up to date, and taken down with it', () => {
        const { opened, open } = notifications();
        const notices = new BannerNotices(open, 0);

        notices.sync([{ id: 1, text: 'Loading the model (2.30 MB): 0%…' }]);
        assert.deepStrictEqual(opened, [{ said: ['Loading the model (2.30 MB): 0%…'], ended: false }]);

        notices.sync([
            { id: 1, text: 'Loading the model (2.30 MB): 45%…' },
            { id: 2, text: 'Finding where each material is…' },
        ]);
        assert.deepStrictEqual(opened[0].said, [
            'Loading the model (2.30 MB): 0%…',
            'Loading the model (2.30 MB): 45%…',
        ]);
        assert.strictEqual(opened.length, 2);

        notices.sync([{ id: 2, text: 'Finding where each material is…' }]);
        assert.deepStrictEqual(
            opened.map((notice) => notice.ended),
            [true, false],
        );
        assert.strictEqual(notices.size, 1);

        // The panel gone, or started again: every notification down.
        notices.clear();
        assert.deepStrictEqual(
            opened.map((notice) => notice.ended),
            [true, true],
        );
        assert.strictEqual(notices.size, 0);
    });

    test('a banner that comes and goes within the delay is never notified; one that stays is, with its latest words', async () => {
        const { opened, open } = notifications();
        const notices = new BannerNotices(open, 20);

        notices.sync([{ id: 1, text: 'Asking PartCAD…' }]);
        notices.sync([]);
        notices.sync([{ id: 2, text: 'Drawing the object again…' }]);
        notices.sync([{ id: 2, text: 'Drawing the object again, with extra details…' }]);
        await new Promise((resolve) => setTimeout(resolve, 60));

        assert.deepStrictEqual(opened, [{ said: ['Drawing the object again, with extra details…'], ended: false }]);
        notices.clear();
    });

    test('a modal banner is said in one line of a notification, its details after it', () => {
        assert.strictEqual(
            noticeWords({
                title: 'The revision was not made',
                text: "Checks failed: lint: bad\nFix what failed, or tick 'Skip lint and tests' to make it anyway.",
                details: ['✗ lint: bad', '✓ //:bracket: passed'],
                tone: 'refusal',
            }),
            "PartCAD: The revision was not made: Checks failed: lint: bad Fix what failed, or tick 'Skip lint and " +
                "tests' to make it anyway. (✗ lint: bad; ✓ //:bracket: passed)",
        );
        assert.strictEqual(noticeWords({ text: 'git failed' }), 'PartCAD: git failed');
        assert.strictEqual(sentence('staging the changes of //'), 'Staging the changes of //');
    });
});
