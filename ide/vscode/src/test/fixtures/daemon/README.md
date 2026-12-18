# Answers the daemon gave

What a test of the Digital Thread reads as the daemon's answer, recorded from a real daemon rather than
written by hand: a fixture written by hand is the key a test believes the daemon sends, and twice in
stage 8 (review D1, D5) the daemon sent another. Each file names what asked it and what answered.

* `cae-analyze-overload.json` -- `cae.analyze {object: cantilever, analysis: fea, scenario: overload,
  inline: true}` over a copy of `examples/feature_cae` with a scenario pulling the beam's tip down by
  500 N, solved by the `partcad-cae-calculix` branch `claude/zealous-albattani-c76a2i` (46cbc03) as a
  local dependency. The analysis entry, without the model's bytes and the machine's path to it.
* `feed-start.json` -- the `feed_start` event of a watched MuJoCo run (`qual.sim.render` with
  `live: true`), as `partcad.run_render` writes it.
