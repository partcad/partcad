# How a print warps, by Dawn

An implementation of PartCAD's `warpage` analysis with
[Dawn](https://github.com/jjcremmers/dawn), a finite element program of the
Eindhoven University of Technology that follows a printer's program line by line:
each line is laid hot, cools, shrinks and pulls at what is under it, and once the
print is off the bed it bends to where all of that leaves it.

```shell
pc cae warpage :bracket-printed
```

PartCAD does the rest: it writes the program (`pc cam`), hands it over with what
the part's printer and material state, and compares what comes back with the
design, face by face and edge by edge, against the design's tolerance. See
"Warpage" in PartCAD's documentation for what a part has to state.

## Not run against Dawn yet

**This package was written from Dawn's documentation and its shipped examples,
and tested against a stand-in for it.** Before it is relied on, or moves to a
repository of its own, someone has to run it with Dawn 2026.12 and look at:

* that Dawn takes the input file (`warpage_dawn.INPUT`): it is Dawn's
  `examples/module/control/file/fff` with the part's figures in it, and nothing
  in it is from anywhere else;
* what its writer calls the fields. The documentation does not say; the names
  accepted are in `dawn_common.py`, and a result under others is an error that
  lists what was found;
* that the bed follows `M140` once printing has started. If it does not, the
  print is let go of a warmer bed, which does not change where a linear elastic
  material ends;
* a print whose warp is known: a long thin bar, measured.

What can be checked without Dawn is checked on every run: that what came back is
where the program lays it and in the units asked for, and that it is cold, where
Dawn wrote a temperature under a name `dawn_common.py` knows. Where it did not,
nothing says whether the print had cooled.

## Where Dawn comes from

In the `docker` sandbox, from this package's image (`Dockerfile`): Dawn 2026.12
on PartCAD's Python base. It is not published while the package is incubated
here; build it with
`docker build -t ghcr.io/partcad/partcad-cae-dawn:$(./image-tag.sh)-amd64 .`.

Anywhere else, the machine's own: `dawn` on `PATH`, in `~/dawn/bin` or
`/opt/dawn/bin`, or wherever `PARTCAD_DAWN` points. It is distributed for 64-bit
x86 Linux only, and needs glibc 2.38 (Ubuntu 24.04, Debian 13).

## The license key

Dawn solves small models without a key and needs one for larger ones. It goes
into your own configuration, `~/.partcad/config.yaml`, and never into a package:

```yaml
parameters:
  //pub/feature/cae/dawn:warpage:
    license_key: <key>
    license_key_variable: <name>
```

`license_key_variable` is the environment variable Dawn reads the key from.
Dawn's documentation does not say how the program is handed a key; its author
(J.J.C. Remmers, see Dawn's installation guide) does, to whoever is given one. A
key with no variable to put it in is an error, not a key that is left unused.

PartCAD keeps the key as a credential: it is not in what `pc config` prints, in a
log, in a result or in what is cached. It is not in Dawn's input file or on its
command line either.

## What is solved

| | |
| --- | --- |
| Element | `AMThermoSmallStrainCont`, `AMType = "FFF"`: heat and stress together, small strains |
| Material | `ThermoElastic`: linear, the same at every temperature |
| Air | the part's `coolingCoefficient:` and `chamberTemperature:`; no radiation besides, which that coefficient includes |
| Bed | held at `bedTemperature:`, and holding the print, until it has cooled to `releaseTemperature:` |
| End | off the bed, and at the temperature of the air |

**A line starts to hold when it has cooled to its glass transition.** Dawn's
elastic material is as stiff at the nozzle's temperature as when cold, so a line
that pulled from the moment it was laid would pull five times too hard (PLA: from
210 C rather than from 60 C). Its stiffness is therefore let grow over the time
the line takes to cool to the glass transition (Dawn's `stiffnessRamp`), worked
out of the part's figures: the heat a line holds, against what its top and sides
give to the air. `setting_time` says another.

What this leaves out: creep below the glass transition, crystallisation (so a
semi-crystalline plastic, such as polypropylene or nylon, shrinks more than this
says), layers that come apart, and a corner that lifts off the bed while it
prints.

## Parameters

| | |
| --- | --- |
| `element_size`, `element_height` | in mm; 0 is a line's width and a layer's height |
| `elements_per_step` | how many elements the nozzle passes per time step (2) |
| `setting_time` | in s; 0 works it out |
| `license_key`, `license_key_variable` | see above |

They go in the part's `warpage: params:`, in `pc cae warpage -I name=value`, or in
the user's configuration. What the part is printed at is none of them.

A print is as many steps as its lines are long, each a solution of everything
laid so far: the size and the number of steps are said when a run starts. A
coarser `element_size` is the first thing to try on a print that takes too long.

## Tests

```shell
pytest -c /dev/null --rootdir . .
```

with `partcad`, numpy, scipy and meshio installed. They do not run Dawn.
