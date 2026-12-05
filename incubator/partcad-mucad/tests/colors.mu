//! Three parts of one model: two in colours of their own, one in none.

use std::geo3d::*;

const SIZE = 10mm;
gap: Length = 5mm;

#[color = "orange"]
Cube(SIZE);

#[color = "#336699"]
Sphere(r = SIZE / 2).translate(x = SIZE + gap);

Cylinder(r = 2mm, h = 4mm).translate(y = 20mm);
