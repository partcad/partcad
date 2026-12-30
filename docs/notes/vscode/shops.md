# My Shops

`PartcadShops.ts` is the view under the Explorer, the last of the side bar: the user's shops and the tools in each. It is a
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
