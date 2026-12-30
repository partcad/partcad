# Work under way, errors and the terminal views

A note of [ide/vscode/AGENTS.md](../../../ide/vscode/AGENTS.md).

## Work under way, and what came of it: one model, in the logging layer's terms

**What PartCAD is doing and what went wrong is one model, `src/common/activity.ts`, in the terms of PartCAD's own
logging layer** (`partcad_utils.logging`): the *process* -- one at a time, never nested ("Inspect //pkg:bracket") --
the *actions* running inside it ("Render //pkg:bracket"), and messages at the logging levels, ERROR and WARNING
(and INFO for what is said to the user on purpose). It is what the `PartCAD` terminal view's footer shows, kept for
the rest of the editor, and it has three sources:

- **the daemon**, through the structured events it forwards beside the terminal drawing
  (`log.mode {"events": true}`): every process and action marker, and every record of WARNING or worse;
- **the daemon's explicit `?/partcad/error|warn|info` events**, which used to be popups;
- **the extension itself**: `activity.process(...)` / `activity.action(...)` for work the daemon does not log --
  downloading or updating PartCAD (`provision.ts`, with each stage it reports an action: `activity.stages`), a
  conversion, a CAM Save, a requirement or a comment written, the 3D view reading a model (the webview reports
  that with a percentage: `{type: 'progress'}`) -- and `activity.error/warning/info(...)` for every message the
  extension has for the user that asks nothing of them. Work the daemon already logs as a process -- an
  inspection, an export, a drawing again, every Operations change (`Stage`, `Revision` with its `Lint` and `Qual`
  actions, `AddDep`, ...) -- is not said again by the extension.

**Two presenters read it, and only one at a time, by whether the Digital Thread is on screen**
(`PartcadViewer.threadVisible`, which `onDidChangeViewState` keeps current):

- **On screen: one card in the middle of the panel** (`src/webview/banners.ts`, `ActivityBanners`), drawn from the
  snapshot the host posts (`{type: 'activity'}`, at most every 100 ms; the seconds tick in the webview). It is one
  notification, not a stack of them: a box per item, each with its own border, shadow and turning icon, was too
  busy to sit over the drawing it is about. While there is work, a heading -- "Processing…" with VS Code's
  `loading` codicon, the one thing in the card that turns (inlined as an SVG path: the panel loads nothing it does
  not carry) -- and under it a thin progress bar: as far as the process is, or a stretch that crosses it where that
  is not known. Then the process, with how far through the actions it started it is -- `75% (9 of 12)`, the
  footer's `[ running / total ]` -- and how long it has run; indented under it on a guide, the up to four
  longest-running actions (`MAX_ACTIONS`), each with how long, and how far where that is known; under a rule, the
  messages. A card of messages alone has no heading and no bar. A card of work alone fades in after a fifth of a
  second, so that work over at once flashes nothing; a row already up is kept. Nothing turns or crosses under
  `prefers-reduced-motion`.
- **What a message says is drawn with its ANSI codes' colours and weight** (`src/common/ansi.ts`): a solver's or a
  tool's own output passed on as it was written reads as the terminal view draws it -- bold, dim, italic,
  underline, strike-through, inverse, the terminal's 16 colours (the theme's `--vscode-terminal-ansi*`), xterm's
  256, and red, green and blue. Every other escape sequence is dropped, and a notification, which is plain text,
  shows the words without the codes (`stripAnsi`).
- **Off screen, or no panel: notifications** (`src/common/activityNotifications.ts`): a progress notification for
  the process and one for each of the four actions, with the percentage in the bar where it is known and in the
  words, each opened once the work has run `NOTIFY_AFTER_MS` (a run starts and ends hundreds of actions a second),
  and one for each message, its bar full. All of them close the moment the Digital Thread is on screen again (or
  opens: a panel's first show raises no change of view state, so attaching one says so itself), and open again when
  it is not. `partcad.showNotifications` says how much: `off` none, `onError` the errors, `onWarning` the errors
  and the warnings, `always` (the default) everything -- work has no level, so only `always` notifies it. The
  banners do not heed it: they are the panel's own, not notifications.

**Messages are not modal, and age.** Every one -- the daemon's WARNING and ERROR records included -- ages from the
moment it is received (`MESSAGE_TTL_MS`), whether or not anything shows it; at most `MAX_MESSAGES` are shown at
once, the next is shown when an earlier one expires or its `×` is pressed (`{type: 'dismissMessage'}`), and one that
expires while it waits is not shown at all -- the terminal view and the log have it either way. The same message --
level, title, words and details -- while it still waits or is shown is said once; one reason given for two different
things is two messages. A failure the panel would report itself, of work that ends after the panel was closed (a
drawing, a CAM Save), is reported by the host instead. While the comment dialog is up, Tab goes round its controls
and the banners' `×` too, so a failed post can be dismissed from the keyboard. A VS Code information message cannot be closed by the extension, so a
message's notification is a progress notification whose task is its life.

**A tab says that an action taken in it failed with `reportMessage({level, title, text, details})`** (`banners.ts`):
`'error'` for what failed, `'warning'` for what PartCAD would not do as asked (a refused revision: `revisionNotice`,
whose form keeps only the box to tick). It goes to the host (`{type: 'message'}`) and into the model -- one way in,
the same two ways out. None of them is said in the tab or under the sliders as well. What a *tab* shows of an object
-- a list that could not be had, an analysis, a simulation or a check that failed -- is the tab's answer and stays in
the tab, and so does what an action that worked says beyond "done" (what a Save wrote, the revision made).

**A pane that waits for its answer puts a `working(...)` line where the answer will go** (`src/webview/dom.ts`), and
never draws it (`.working`): what the user is shown of the wait is the daemon's process and actions above. The line
is there for what reads the pane instead of looking at it -- `pc ide state`, the tests, `tests/ide`'s probe, the
screenshot script -- and drawing the answer over it is what ends the wait. Never a `placeholder` with an ellipsis,
which is for what a pane says when it is *not* waiting ("Select this tab to...", "Nothing to show."); a view's
`setBusy` takes either (`Waiting`).

**Every source of a notification in this extension was looked at for whether it can go through this model**, and
what cannot is what asks the user something:

- *Progress*: the inspection (`Inspection`, `src/inspection.ts`) and the export (`PartcadExplorer.doExportItem`) are the daemon's
  `Inspect` and `Export` processes and say nothing of their own; downloading and updating PartCAD and a
  conversion are processes and actions of the extension's. Only "Edit in…" keeps its two `withProgress`
  notifications -- waiting for the other application, and downloading its container image -- because their Cancel
  buttons are how the user stops either.
- *Messages that ask nothing*: every `showErrorMessage`/`showWarningMessage`/`showInformationMessage` with only
  words (the Explorer, `partcad.yaml` navigation, the data folder, the commands not implemented yet, a failed
  start or update) is `activity.error/warning/info`; so are the status bar messages there were (a declaration not
  found, a file saved, text copied).
- *What asks*: a choice or a modal confirmation stays a VS Code dialog, since a banner has nothing to answer with --
  downloading PartCAD or finding an installed one, replacing an object that exists, converting, the data folder's
  Keep / Choose, trusting the workspace, shell integration, installing the OpenSCAD extension, copying the details
  of a package that would not load, showing or copying the details of an "Edit in…" that failed, picking a directory
  without the service in it, and the terminal's "Restart PartCAD" / "Show Terminal". So does a failure while the
  extension deactivates, or before it has activated (`reportTrustedActivationFailure`), when nothing is there to
  present the model.

What the extension says is not in the terminal view: the service draws that view, and a line written beside its
drawing desynchronises the footer. The output channel has it. Sending the extension's messages to the daemon's logger
instead -- one place for every line -- would need a request answered by the reader thread, like `log.mode`, since one
queued behind the request being served would say an error minutes late.

## What the Explorer says while starting

The `partcadExplorer` welcome views in `package.json` are the only status the user sees before the tree
appears, and they are selected by context keys rather than by anything that inspects the backend. Which key
means what:

- **`partcad.serviceMissing`** -- `restartBackend` found nothing to connect to. Set there because that is the
  only place that can tell "no service" from "a service that has not answered yet".
- **`partcad.activated`** -- a service is connected and `activate` has been *sent*. Not that it succeeded.
- **`partcad.installed`** -- `?/partcad/loaded` (or `packageLoaded`) came back, so activation finished.
- **`partcad.failed`** -- something along the way reported failure, `activateFailed` included.

So `activated && !installed` is "connected, activation in flight or failed" -- and activation runs the health
checks, so on a cold install it is in flight for a while. That state used to be one welcome view reading
**"PartCAD v0.8.15 is not found."**, which was wrong in both halves of it: the extension was talking to a
PartCAD, and the version it named was the version it was talking to. A user who had just pointed the extension
at their own environment was told it had not been found. It is two views now, split on `partcad.failed` --
starting, and did-not-finish-starting -- and neither claims anything about what is installed. The version came
out of the text with it, along with its entry in `dev-tools/bumpversion.toml`.

`?/partcad/error` and `?/partcad/warn` go to the `PartCAD` terminal view as well as to a popup, because the
Explorer can only say that activation did not finish; the reason arrives on those notifications, and a popup
is dismissed or (with `partcad.showNotifications` turned down) never shown.

Nothing emits `INSTALLED`/`INSTALL_FAILED` any more -- `events.py` still defines them and `extension.ts` still
listens -- so `partcad.installed` moves only through `loaded`/`packageLoaded`. Do not read the name as "the
PartCAD Python module is installed"; that meaning belonged to the language server, along with the no-op
`partcad.install` command.

## The `PartCAD` terminal views

`src/terminal.ts`, `PartcadTerminals`. What the user sees, and why each part is built the way it is:

- **Nothing opens until there is output.** The first write in a window opens a view, split to the right of a
  shell named `Shell`: one already open, or a new one running the user's default profile with `shellBanner` at
  the top (`TerminalOptions.message` is written into the view, not sent to the shell). Activation runs the health
  checks as a logged process, which ends in a `DONE:` line at the least, so the pair appears at every start, as
  the single terminal used to.
- **The banner's logo is block characters, not ASCII.** `LOGO` is the logo as pixel art, a quarter of a cell
  per letter, in its own tones: at 13 columns a line drawing of it reads as a dotted outline, and this reads as
  the logo. Two facts hold it up. A cell can show two colours -- a quadrant character's foreground and
  background -- which a test checks of every 2x2 square. And the terminal leaves block characters (U+2500 to
  U+259F) out of `terminal.integrated.minimumContrastRatio`, which recolours text against the theme's background
  and would otherwise turn a light theme's yellow into brown, tone by tone. A cell's main tone is its
  *background* wherever it can be: the terminal draws block characters itself only with GPU acceleration on,
  and from the font they leave seams between cells, where a background never does. Lines stay within 65
  columns -- the logo, a gap and the longest sentence (`BANNER_BESIDE_COLUMNS`) -- for the shell's half of a
  split panel.
- **In a shell narrower than that, the invitation goes under the logo.** Beside it, the terminal would wrap
  each sentence onto a row of its own between two rows of the logo, cutting the logo into strips. The width
  has to be known when the shell is created, since `TerminalOptions.message` is fixed then, and an extension is
  told the width of a pseudoterminal and of no other terminal -- `Terminal` has no dimensions in the stable API.
  So it is the `PartCAD` view's: a split is even, and the view is as wide as the shell it was split off. That
  view does not exist yet when its shell is made, so the width is the one the last such view had, kept in
  `globalState` (`SHELL_COLUMNS_KEY`); a view from the "+" menu is beside no shell and is not counted. With
  nothing kept yet -- the first shell on a machine -- the invitation goes beside the logo, which is what a
  panel along the bottom of the window has room for. A shell narrowed after it was made is not redrawn: the
  banner was written once and is the terminal's from then on.
- **Closing a view keeps it closed.** `partcad.reopenTerminal` defaults to `false` now; it used to reopen the
  view on the next log line, which is fighting the user. "PartCAD: Show Terminal" and the `PartCAD` entry in the
  terminal panel's "+" menu (`contributes.terminal.profiles`, `partcad.terminal`) open one again. In Restricted
  Mode that entry is a stand-in from `trust.ts`, for the same reason the commands have one.
- **Any number of views, all written to, each with its own pseudoterminal.** `open()` writes the greeting and
  the history into the view it opens, so a shared emitter would write them into every view at once.
- **A replay buffer** (`ReplayBuffer`) is what makes closing harmless: a view opened later starts with the
  history. It is needed for the very first view as well, because VS Code subscribes to `onDidWrite` only just
  before it calls `open()` -- anything sent earlier is dropped. It keeps the renderer's output in the chunks it
  arrives in, one per log event, laid out as [erase the last footer][log lines][footer], and relies on that
  layout twice: the oldest chunks are dropped whole, and the first one kept loses its erase run, which would
  otherwise eat into the history above it; and a footer-only chunk following another is merged into it, so a
  long build does not push the history out with progress ticks. A change to how
  `partcad_utils.logging_ansi_terminal` frames its output is a change to `ReplayBuffer`.
- **`isTransient` decides nothing for a view.** The editor sets it on every extension pseudoterminal itself,
  and never saves one across a reload in any case. The shell *is* saved and restored, so after a reload the
  view is created again beside it.
- **A shell restored late replaces the one made in its place.** The view can need a shell before VS Code has
  restored the old one, and then a second one is made. For `REVIVE_WINDOW_MS` (5s) after making a shell, a
  restored one replaces it: the new shell and its view are closed and a view opens beside the restored shell,
  filled from the replay -- unless a command has already been run in the new shell, which is then kept. That is
  `window.onDidStartTerminalShellExecution`, looked up at run time because it is newer than `engines.vscode`;
  not `Terminal.state.isInteractedWith`, which any input sets, including the terminal's own answers to a
  starting shell's queries -- on Windows (conpty) every new shell had it set before its first prompt. It is
  polled, not an event: a restored terminal is announced to extensions before its name is set again, and
  nothing tells them when that happens.
- **The shell is the user's.** Nothing disposes it with the views or on deactivation; the case above is the
  only one in which the extension closes a shell.
