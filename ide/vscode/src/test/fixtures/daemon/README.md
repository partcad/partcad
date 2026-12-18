# Answers the daemon gave

What a test of the Digital Thread reads as the daemon's answer, recorded from a real daemon rather than
written by hand: a fixture written by hand is the key a test believes the daemon sends, and twice in
stage 8 (review D1, D5) the daemon sent another. Each file names what asked it and what answered.

* `cae-analyze-overload.json` -- `cae.analyze {object: cantilever, analysis: fea, scenario: overload,
  inline: true}` over a copy of `examples/feature_cae` with a scenario pulling the beam's tip down by
  500 N, solved by the `partcad-cae-calculix` branch `claude/zealous-albattani-c76a2i` (46cbc03) as a
  local dependency. The analysis entry, without the model's bytes and the machine's path to it.
* `feed-watch-events.json` -- what a watched run told the client: `qual.sim.render {object: block,
  filter: rests, format: webm, live: true}` over a copy of `examples/feature_simulate` whose `rests`
  is run by the `partcad-sim-mujoco` branch `claude/zealous-albattani-c76a2i` (612c076), a local
  dependency, which feeds its poses. Its `feed_start`, its first two frames of 251 and its
  `feed_end`; the 161 pieces of video between are left out.
* `formats-simulation-before-run.json` and `formats-simulation-after-run.json` -- `output.formats
  {object: block, subject: simulation, verb: render, filter: rests, exact: true}` asked of a fresh
  daemon over `examples/feature_simulate` as it is (the index's MuJoCo), before its first run of the
  session and after it: before, the plugin is `not_loaded` and the answer lists PartCAD's own `png`
  and `jpeg` only, `png` reading the camera; after, twelve types, and `png` reads none.
* `watch-vp8.json` -- a run watched as the Simulation tab watches one (review E1 of the N re-check), by
  `tests/partcad_service_json_rpc/test_fed_renders.py`'s package `//sim`, whose `falls` is run by a stub
  plugin feeding its poses, recorded with that review's change: what the tab asks of each method, in order,
  keyed by the method. `qual.simulations {object: block}`; `output.formats {subject: simulation, verb:
  render, filter: falls, exact: true}`; `qual.sim.render {format: webm, live: true, codec: vp8,
  close_on_cancel: false, credit: false}` with every event the client was told (its `feed_start`, its 26
  frames, its 19 pieces of video -- nine of the stream as it grew, then the closed file: the nine sent again
  over what came, review D12, and last what it holds past where the stream ended, its cue points -- and its
  `feed_end`) and its answer, a 1.04 s VP8 WebM of 1280 x 720; and `qual.simulate {pictures: false}`, the
  verdict asked after the watch, without the receipt's path on this machine.
