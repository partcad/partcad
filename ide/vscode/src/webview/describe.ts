//
// PartCAD, 2026
//
// Licensed under Apache License, Version 2.0.
//
// What the Requirements tab opens with: the object's description, and the
// images it was modeled from.
//
// Above what the object is required to be, because it is read before that: what
// the thing is, in a sentence, and the drawing, the photo or the sketch it was
// made after. Both are the declaration's ('desc:' and 'images:'), read by the
// daemon's 'describe.object' -- the images as bytes, since a webview may fetch
// nothing and the daemon may be on another machine -- and written by
// 'describe.edit', the way a requirement is written: into 'partcad.yaml', its
// comments kept.
//
// Both are read-only, saying why, wherever the object's requirements are: the
// daemon's 'editable' is the one answer to both.
//

import { Waiting, el, empty, waitingLine } from './dom';
import { ObjectDescription, ObjectImage } from './messages';

/** A change to the description or to the images: what 'describe.edit' is sent. */
export interface DescriptionEdit {
    desc?: string | null;
    images?: string[];
    /** Files to copy into the package and add to the images: each as base64. */
    attach?: { name: string; content: string }[];
}

export interface DescriptionCallbacks {
    onEdit(edit: DescriptionEdit): void;
    /** Pick a file to attach: only the host can. 'images' is the list as it stands. */
    onAttach(images: string[]): void;
    /** Open an image: the file, or the address it is. */
    onOpen(image: ObjectImage): void;
}

/** The paths an object's images are declared by, in order. */
export function imagePaths(data: Pick<ObjectDescription, 'images'> | undefined): string[] {
    return (data?.images ?? []).map((image) => image.path);
}

/** The images without one of them: what removing it writes. */
export function withoutImage(data: Pick<ObjectDescription, 'images'>, path: string): string[] {
    return imagePaths(data).filter((each) => each !== path);
}

/** What a thumbnail is drawn from, or undefined for an image that cannot be drawn here. */
export function thumbnailOf(image: ObjectImage): string | undefined {
    if (image.content && image.mime) {
        return `data:${image.mime};base64,${image.content}`;
    }
    return undefined;
}

/** The last part of a path or an address: what a tile is captioned with. */
export function captionOf(image: ObjectImage): string {
    const parts = image.path.split(/[\\/]/).filter((part) => part);
    return parts[parts.length - 1] ?? image.path;
}

/** Whether the description and the images can be changed here: the daemon said nothing against it. */
export function canDescribe(data: ObjectDescription | undefined): boolean {
    return data !== undefined && data.editable === null;
}

/** The base64 of a file dropped on the Attach tile. */
function contentOf(file: File): Promise<string> {
    return new Promise((resolve, reject) => {
        const reader = new FileReader();
        reader.onerror = () => reject(reader.error ?? new Error('the file could not be read'));
        reader.onload = () => {
            const url = String(reader.result ?? '');
            resolve(url.slice(url.indexOf(',') + 1));
        };
        reader.readAsDataURL(file);
    });
}

export class DescriptionView {
    /** The section, which the Requirements tab puts above its summary. */
    public readonly element: HTMLElement;
    private data: ObjectDescription | undefined;
    private editing = false;
    private draft = '';
    private sending = false;
    private refused: string | undefined;
    private field: HTMLTextAreaElement | undefined;

    constructor(private readonly callbacks: DescriptionCallbacks) {
        this.element = el('section', 'describe');
        this.element.hidden = true;
    }

    /** Nothing to say of what is on screen: an object with no Requirements tab. */
    public clear(): void {
        this.data = undefined;
        this.editing = false;
        this.sending = false;
        this.refused = undefined;
        empty(this.element);
        this.element.hidden = true;
    }

    public setBusy(text: Waiting): void {
        if (this.data !== undefined) {
            // What is drawn stays while it is asked again: a save and a re-show ask every time.
            return;
        }
        empty(this.element);
        this.element.hidden = false;
        this.element.appendChild(waitingLine(text));
    }

    public showError(text: string): void {
        this.data = undefined;
        empty(this.element);
        this.element.hidden = false;
        this.element.appendChild(el('p', 'error', text));
    }

    /** Draw what the object says of itself. Another object's closes what was being typed. */
    public show(data: ObjectDescription): void {
        if (this.data !== undefined && this.data.object !== data.object) {
            this.editing = false;
            this.refused = undefined;
        }
        this.data = data;
        // 'sending' stays as it is: a change on its way is answered by
        // 'edited' or 'editFailed', and what is drawn meanwhile is from before it.
        this.render();
    }

    /** The change sent was written: the form closes, and what is drawn is asked again by whoever sent it. */
    public edited(): void {
        this.sending = false;
        this.editing = false;
        this.refused = undefined;
        this.render();
    }

    /** The change sent was refused: the form stays as typed, saying why. */
    public editFailed(error: string): void {
        this.sending = false;
        this.refused = error;
        this.render();
    }

    private send(edit: DescriptionEdit): void {
        if (this.sending || !canDescribe(this.data)) {
            return;
        }
        this.sending = true;
        this.refused = undefined;
        this.render();
        this.callbacks.onEdit(edit);
    }

    private render(): void {
        const data = this.data;
        empty(this.element);
        this.field = undefined;
        this.element.hidden = data === undefined;
        if (data === undefined) {
            return;
        }
        const editable = canDescribe(data);
        this.element.appendChild(this.description(data, editable));
        if (data.images !== null) {
            this.element.appendChild(this.images(data, editable));
        }
        if (this.refused !== undefined) {
            const problem = this.element.appendChild(el('p', 'requirements-problem', this.refused));
            problem.setAttribute('role', 'alert');
        }
        if (this.editing) {
            (this.field as HTMLTextAreaElement | undefined)?.focus({ preventScroll: true });
        }
    }

    private head(title: string, data: ObjectDescription, editable: boolean): HTMLElement {
        const head = el('div', 'requirements-list-head');
        head.appendChild(el('h2', undefined, title));
        if (!editable && typeof data.editable === 'string' && data.editable) {
            const tag = head.appendChild(el('span', 'describe-readonly', 'read-only'));
            tag.title = `To be changed by hand: ${data.editable}.`;
        }
        return head;
    }

    private button(label: string, className: string, title: string, onClick: () => void): HTMLButtonElement {
        const button = el('button', className, label);
        button.type = 'button';
        button.title = title;
        button.disabled = this.sending;
        button.addEventListener('click', () => {
            if (!button.disabled) {
                onClick();
            }
        });
        return button;
    }

    private description(data: ObjectDescription, editable: boolean): HTMLElement {
        const block = el('div', 'describe-block');
        const head = block.appendChild(this.head('Description', data, editable));
        if (!this.editing) {
            if (editable) {
                const edit = this.button(
                    'Edit',
                    'requirements-button small secondary',
                    "Change the description ('desc:' of the declaration)",
                    () => {
                        this.editing = true;
                        this.draft = data.desc ?? '';
                        this.refused = undefined;
                        this.render();
                    },
                );
                edit.setAttribute('aria-label', 'Edit the description');
                head.appendChild(edit);
            }
            block.appendChild(
                data.desc
                    ? el('p', 'describe-text', data.desc)
                    : el('p', 'requirements-about', 'It has no description yet.'),
            );
            return block;
        }
        const form = block.appendChild(el('div', 'requirements-form describe-form'));
        const field = form.appendChild(el('textarea', 'describe-field'));
        field.value = this.draft;
        field.rows = 4;
        field.disabled = this.sending;
        field.setAttribute('aria-label', 'Description');
        field.addEventListener('input', () => (this.draft = field.value));
        field.addEventListener('keydown', (event) => {
            const key = event as KeyboardEvent;
            if (key.key === 'Escape') {
                this.cancel();
            } else if (key.key === 'Enter' && (key.ctrlKey || key.metaKey)) {
                key.preventDefault();
                this.send({ desc: this.draft });
            }
        });
        this.field = field;
        const actions = form.appendChild(el('div', 'requirements-form-actions'));
        actions.appendChild(
            this.button(this.sending ? 'Saving…' : 'Save', 'requirements-button small', 'Write it (Ctrl+Enter)', () =>
                this.send({ desc: this.draft }),
            ),
        );
        actions.appendChild(
            this.button('Cancel', 'requirements-button small secondary', 'Leave it as it was (Escape)', () =>
                this.cancel(),
            ),
        );
        return block;
    }

    private cancel(): void {
        if (this.sending) {
            return;
        }
        this.editing = false;
        this.refused = undefined;
        this.render();
    }

    private images(data: ObjectDescription, editable: boolean): HTMLElement {
        const block = el('div', 'describe-block');
        block.appendChild(this.head('Images', data, editable));
        const tiles = block.appendChild(el('div', 'describe-images'));
        for (const image of data.images ?? []) {
            tiles.appendChild(this.tile(data, image, editable));
        }
        if (editable) {
            tiles.appendChild(this.attach(data));
        } else if ((data.images ?? []).length === 0) {
            block.appendChild(el('p', 'requirements-about', 'It was modeled from no image.'));
        }
        return block;
    }

    private tile(data: ObjectDescription, image: ObjectImage, editable: boolean): HTMLElement {
        const tile = el('figure', 'describe-image');
        const caption = captionOf(image);
        const open = tile.appendChild(el('button', 'describe-thumbnail'));
        open.type = 'button';
        open.title = image.error ? `${image.path}: ${image.error}` : `Open ${image.path}`;
        open.setAttribute('aria-label', `Open ${caption}`);
        const source = thumbnailOf(image);
        if (source !== undefined) {
            const picture = open.appendChild(el('img'));
            picture.src = source;
            picture.alt = caption;
        } else {
            open.appendChild(el('span', 'describe-nothumb', image.url ? 'link' : 'no preview'));
        }
        open.addEventListener('click', () => this.callbacks.onOpen(image));
        const foot = tile.appendChild(el('figcaption'));
        foot.appendChild(el('span', 'describe-caption', caption));
        if (editable) {
            const remove = this.button(
                '×',
                'describe-remove',
                `Take ${image.path} out of the images (the file stays)`,
                () => this.send({ images: withoutImage(data, image.path) }),
            );
            remove.setAttribute('aria-label', `Remove ${caption}`);
            foot.appendChild(remove);
        }
        return tile;
    }

    private attach(data: ObjectDescription): HTMLElement {
        const tile = this.button(
            this.sending ? 'Attaching…' : 'Attach',
            'describe-attach',
            'Pick an image, or drop one here: a file outside the package is copied into its images/',
            () => this.callbacks.onAttach(imagePaths(data)),
        );
        tile.addEventListener('dragover', (event) => {
            event.preventDefault();
            tile.classList.add('over');
        });
        tile.addEventListener('dragleave', () => tile.classList.remove('over'));
        tile.addEventListener('drop', (event) => {
            event.preventDefault();
            tile.classList.remove('over');
            const files = Array.from((event as DragEvent).dataTransfer?.files ?? []);
            if (files.length === 0 || this.sending) {
                return;
            }
            void Promise.all(files.map(async (file) => ({ name: file.name, content: await contentOf(file) }))).then(
                (attach) => {
                    // Read while something else may have been shown: only onto the object they were dropped on.
                    // No list is sent with them: the daemon adds to the one the file has
                    // when it writes, which what is drawn here may be behind.
                    if (this.data?.object === data.object) {
                        this.send({ attach });
                    }
                },
                (error) => this.editFailed(`${error?.message ?? error}`),
            );
        });
        return tile;
    }
}
