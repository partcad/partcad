//! A plate with two holes, the holes in a file module of their own ('bracket/holes.mu').

mod holes;

width = 40mm;

std::geo3d::Cube(size_x = width, size_y = 20mm, size_z = 5mm) - holes::Holes(width - 20mm);
