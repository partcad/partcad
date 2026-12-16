/*
 * PartCAD, 2026
 *
 * Licensed under Apache License, Version 2.0.
 */

/**
 * A notification for each banner the Digital Thread draws.
 *
 * The banners in the middle of the panel say what it is waiting for, and are
 * seen only by whoever is looking at the panel; somebody who has gone to another
 * editor sees none of them. So the panel tells the host which banners it draws,
 * each by an id that lasts as long as the banner does (`BannersMessage`), and
 * the host keeps a progress notification up for each, saying the same - its
 * words brought up to date as the banner's change ("45%", then "46%") - until
 * the banner goes. A banner that comes and goes within a moment is never
 * notified, as it is never drawn: it fades in after a fifth of a second.
 *
 * Free of the VS Code API - a notification is what `open` makes - so that it is
 * tested outside the editor.
 */

/** One banner, as the panel tells it: by an id that lasts as long as it does, and what it says. */
export interface BannerItem {
    id: number;
    text: string;
}

/** A notification that is up: its words changed, or taken down. */
export interface NoticeHandle {
    update(text: string): void;
    end(): void;
}

/** How long a banner is up before it is notified too, in milliseconds: longer than the banner takes to fade in. */
export const BANNER_NOTICE_DELAY_MS = 300;

interface Entry {
    text: string;
    handle?: NoticeHandle;
    timer?: ReturnType<typeof setTimeout>;
}

export class BannerNotices {
    private readonly entries = new Map<number, Entry>();

    /** `open` puts a notification up saying `text`; `delayMs` is how long a banner waits for one (0: at once). */
    constructor(
        private readonly open: (text: string) => NoticeHandle,
        private readonly delayMs: number = BANNER_NOTICE_DELAY_MS,
    ) {}

    /** The banners the panel draws now: a notification for each new one, words for each changed, none for each gone. */
    public sync(items: BannerItem[]): void {
        const wanted = new Map(items.map((item) => [item.id, item.text]));
        for (const [id, entry] of this.entries) {
            if (!wanted.has(id)) {
                this.end(entry);
                this.entries.delete(id);
            }
        }
        for (const [id, text] of wanted) {
            const entry = this.entries.get(id);
            if (entry !== undefined) {
                if (entry.text !== text) {
                    entry.text = text;
                    entry.handle?.update(text);
                }
                continue;
            }
            const fresh: Entry = { text };
            this.entries.set(id, fresh);
            if (this.delayMs <= 0) {
                fresh.handle = this.open(text);
            } else {
                fresh.timer = setTimeout(() => {
                    fresh.timer = undefined;
                    fresh.handle = this.open(fresh.text);
                }, this.delayMs);
            }
        }
    }

    /** Every notification down: the panel went, or started again and will say what it draws afresh. */
    public clear(): void {
        for (const entry of this.entries.values()) {
            this.end(entry);
        }
        this.entries.clear();
    }

    /** How many banners are being notified, or are about to be. */
    public get size(): number {
        return this.entries.size;
    }

    private end(entry: Entry): void {
        if (entry.timer !== undefined) {
            clearTimeout(entry.timer);
            entry.timer = undefined;
        }
        entry.handle?.end();
        entry.handle = undefined;
    }
}
