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

## What has been checked, and what has not

It runs with Dawn 2026.12 as it is released, without a license key. An angle
bracket of 41 mm in PLA, about 35,500 unknowns, took an hour and a half on one
machine and came out 0.32 mm off its design at the most, its ends raised.
Dawn's own answers are checked on every run: that what came back is where
the program lays it and in the units asked for, that it is cold, and that the
print was never hotter or colder than anything around it on the way. A run that
fails one of these is an error, or a finding, and not a result.

**No print has been measured against it.** A bar solved with half the time step,
and one with elements half as high, came out 4 and 11 % from the one it is
compared with: that is how much the numbers depend on how it is solved. How far
they are from a real print is not known. A long thin bar, printed and measured, is
the thing to do before this moves to a repository of its own.

What Dawn 2026.12 does other than its documentation says, and what this package
does about each:

* **`G4 S` is read as milliseconds.** Waits are written as `G4 P`.
* **An `M140` after the print has begun changes nothing.** The print is let go of
  a bed as hot as it was printed on. `releaseTemperature:` is not used, and every
  result says so; Dawn's material being linear, where the print ends up is the same.
* **`convergence = { type = "statePerDof"; }` is not known**, and `state` is.
* **`ThermoElastic` loses the temperatures of what was laid before**, and
  `ThermoElasticTensor` does not (see `warpage_dawn.INPUT`).
* **A print that has stopped changing is one Dawn gives up on**, so it is followed
  for no longer than it takes to cool.

## Where Dawn comes from

In the `docker` sandbox, from this package's image (`Dockerfile`): Dawn 2026.12
on PartCAD's Python base. It is not published while the package is incubated
here; build it with
`docker build -t ghcr.io/partcad/partcad-cae-dawn:$(./image-tag.sh)-amd64 .`.

Anywhere else, the machine's own: `dawn` on `PATH`, in `~/dawn/bin` or
`/opt/dawn/bin`, or wherever `PARTCAD_DAWN` points. It is distributed for 64-bit
x86 Linux only, and needs glibc 2.38 (Ubuntu 24.04, Debian 13).

## The license key

Dawn's documentation says that it solves a small number of degrees of freedom
without a key, and not how many. A key goes into your own configuration,
`~/.partcad/config.yaml`, and never into a package:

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
| Material | `ThermoElasticTensor`: linear, the same at every temperature |
| Air | the part's `coolingCoefficient:` and `chamberTemperature:`; no radiation besides, which that coefficient includes |
| Bed | held at `bedTemperature:`, and holding the print, until its last lines have set |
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
