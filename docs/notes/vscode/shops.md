# My Shops

`PartcadShops.ts` is the view under the Explorer, the last of the side bar: the user's shops, and under each its **Tools**
and its **Quotes**. It is a
second writer of the files `partcad_utils/shops.py` writes, and `common/shops.ts` is the twin of that module: the same
layout, the same rules for an alias and a name, the same refusals. The view needs no daemon to list, make, rename or
remove a shop, so it works before PartCAD has started; it asks for two things, `tool.find` (what there is to add) and
`tool.info` (what a chosen object says it is), and a tool that `tool.info` refuses is not added.

- **Which shop is in use** is `partcad.shop`, an alias, then what `pc system get internal-state-dir --json` reported,
  then `default` (`currentShop` in `stateDir.ts`). The setting is read with `inspect()` (`getShopFromSetting`), so that
  its own default is not taken for somebody's choice and PartCAD's `shop` option keeps working in a workspace that says
  nothing. "Use in This Workspace" writes it to the workspace, and to the user's settings only where no folder is
  open. It is somebody else's text -- a workspace's settings are committed -- and becomes a directory name, so
  `aliasProblem` refuses one that is no alias before it gets near a path.
- **It reaches what the window starts** as `PC_SHOP`: the terminals of each workspace folder (`workspaceFolderEnv.ts`)
  and the MCP server (`mcp.ts`). An environment variable outranks `config.yaml`, and `--shop` outranks both.
- **Whatever changes a shop tells `ShopsHost.shopChanged`**, which has the Digital Thread ask again of what it shows,
  since what a tab says can depend on the shop. The files are watched too, so `pc manuf` in a terminal shows at once.
- What a kind of tool is called and drawn with is `common/toolKinds.ts`, held to `partcad_utils/tool_kinds.py` by a test.

## Quotes

The Quotes view (`viewer/QuotesPanel.ts`, a webview of its own: `webview/quotes.ts`, `quotesView.ts`,
`resources/css/quotes.css`) shows what one shop keeps of the quotes it asked for. The files are `common/quotes.ts`'s, the
twin of `partcad_utils/quotes.py`, held to `tests/partcad_utils/data/shop_quotes.json` by a test on each side.

- **`backend.ts` keeps them, whoever asks.** `supply.quote` and `supply.prices` are sent the quotes of the shop in use, and
  the `records` of the answer are saved and taken out of it (`quoted()`), so no tab knows that anything is kept. The view
  asks with `partcad.supplyQuoteAgain`, in the shop it shows, which need not be the one in use.
- **There is one tab for every shop**, retargeted by selecting another shop's Quotes. It opens in the Digital Thread's
  column, and the Digital Thread in its (`PartcadViewer.neighbour`). An object that is chosen brings the Digital Thread in
  front of it, and one that is only drawn again does not.
- **What a supplier's script needs to go on never reaches the page**: `QuotesPanel` posts a record without its `state`.
- **A quote is asked for again in the package it was asked for in**, since its items are named there. Where the window has
  another one loaded (`common/loadedPackage.ts`), the view offers to open that folder instead. The page can be older than
  the package or the shop, so `QuotesPanel` checks both again when a button is pressed.
- **The view asks nobody by itself.** Resuming, asking anew and removing are buttons, and what loses a quote that still
  holds is confirmed first. The Buy tab does go on by itself while it is on screen (`PricesToCome` in `webview/supply.ts`),
  but does not try again what failed.
- The page is drawn from what it was sent each time, whole, and keeps the focus, what is open, the filter and the search:
  every control has a `data-key`. Times that pass are redrawn in place, not announced to a screen reader.
