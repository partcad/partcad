# //pub/examples/partcad/feature_routed_parts

This example demonstrates routed parts: tubes, hoses and cables that an
assembly places by where they run rather than by where they sit. Each is
built along a path through the ports at its ends, the ports it passes through
on the way, and the points it is led past.


A routed part is declared by its profile - a `diameter` (hollow with an
`innerDiameter`), a `sketch`, or a script of its own - and placed by the
assembly's `route:`: two `ends`, each a port it connects to or a free
`location`, and the ports it passes `through` on the way. `via` points shape
each stretch, and a `lead` runs it straight out of a port first.

- `tube` runs from the pump's outlet, straight out for 10 mm and over a point
  above, to the inlet of the tank inside the `tank-stand` sub-assembly.
- `usb-cable` starts at the `cable-exit` of a USB plug that is connected into
  the controller by interface, inside the `controller-unit` sub-assembly,
  passes through the panel's grommet and a clip, and ends at the pump.
- `drain-hose` is pushed onto a fitting by an interface that mates with the
  fitting's, and its other end is left free, over a drain.
- `power-cord` is built by a build123d script that is handed the route.

Where a joint says the cable shares space with what it is joined to - a hose
over a barb, a grommet gripping a cable - the interference check allows for
it there, and only there.


## Usage
```shell
pc ide view -a rig
pc info -a rig
pc qual test -a rig
pc render -a -t svg rig
```


## Assemblies

### controller-unit
<table><tr>
<td valign=top><a href="controller-unit.assy"><img src="././controller-unit.svg" alt="controller-unit" style="width: auto; height: auto; max-width: 200px; max-height: 200px;"></a></td>
<td valign=top>The controller with a USB plug plugged into it.</td>
</tr></table>

### rig
<table><tr>
<td valign=top><a href="rig.assy"><img src="././rig.svg" alt="rig" style="width: auto; height: auto; max-width: 200px; max-height: 200px;"></a></td>
<td valign=top>A pump, a tank and a controller, joined by routed parts.</td>
</tr></table>

### tank-stand
<table><tr>
<td valign=top><a href="tank-stand.assy"><img src="././tank-stand.svg" alt="tank-stand" style="width: auto; height: auto; max-width: 200px; max-height: 200px;"></a></td>
<td valign=top>The tank on its stand.</td>
</tr></table>

## Parts

### clip
<table><tr>
<td valign=top><img src="././clip.svg" alt="clip" style="width: auto; height: auto; max-width: 200px; max-height: 200px;"></td>
<td valign=top>A clip that holds the USB cable on its way to the pump.</td>
</tr></table>

### controller
<img src="././controller.svg" alt="controller" style="width: auto; height: auto; max-width: 200px; max-height: 200px;">

### drain-hose
<table><tr>
<td valign=top>A hose pushed onto the fitting, left free over a drain.</td>
<td valign=top>A routed part: drawn in the assemblies that route it.</td>
</tr></table>

### fitting
<table><tr>
<td valign=top><img src="././fitting.svg" alt="fitting" style="width: auto; height: auto; max-width: 200px; max-height: 200px;"></td>
<td valign=top>A barb on the stand, which the drain hose is pushed onto.</td>
</tr></table>

### panel
<table><tr>
<td valign=top><img src="././panel.svg" alt="panel" style="width: auto; height: auto; max-width: 200px; max-height: 200px;"></td>
<td valign=top>A panel the USB cable passes through, by its grommet.</td>
</tr></table>

### power-cord
<table><tr>
<td valign=top><a href="power_cord.py"><img src="././power-cord.svg" alt="power-cord" style="width: auto; height: auto; max-width: 200px; max-height: 200px;"></a></td>
<td valign=top>A power cord built by a build123d script, which is handed the route.</td>
<td valign=top>Parameters:<br/><ul>
<li>route: </li>
<li>radius: 2.5</li>
</ul>
</td>
</tr></table>

### pump
<table><tr>
<td valign=top><img src="././pump.svg" alt="pump" style="width: auto; height: auto; max-width: 200px; max-height: 200px;"></td>
<td valign=top>A pump, with an outlet for the tube and sockets for its cables.</td>
</tr></table>

### stand
<img src="././stand.svg" alt="stand" style="width: auto; height: auto; max-width: 200px; max-height: 200px;">

### tank
<img src="././tank.svg" alt="tank" style="width: auto; height: auto; max-width: 200px; max-height: 200px;">

### tube
<table><tr>
<td valign=top>A tube from the pump to the tank.</td>
<td valign=top>A routed part: drawn in the assemblies that route it.</td>
</tr></table>

### usb-cable
<table><tr>
<td valign=top>A USB cable from the plug to the pump.</td>
<td valign=top>A routed part: drawn in the assemblies that route it.</td>
</tr></table>

### usb-plug
<table><tr>
<td valign=top><img src="././usb-plug.svg" alt="usb-plug" style="width: auto; height: auto; max-width: 200px; max-height: 200px;"></td>
<td valign=top>A USB plug, a part of its own; the cable leaves it at its back.</td>
</tr></table>

### wall-socket
<img src="././wall-socket.svg" alt="wall-socket" style="width: auto; height: auto; max-width: 200px; max-height: 200px;">

## Sketches

### usb-boundary
<img src="././usb-boundary.svg" alt="usb-boundary" style="width: auto; height: auto; max-width: 200px; max-height: 200px;">

<br/><br/>

*Generated by [PartCAD](https://partcad.org/)*
