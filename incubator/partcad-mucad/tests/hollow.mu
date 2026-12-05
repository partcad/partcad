//! A ball with a hollow in it: one solid with an inner wall, not a ball inside a ball.

use std::geo3d::*;

radius = 10mm;
wall = 2mm;

Sphere(r = radius) - Sphere(r = radius - wall);
