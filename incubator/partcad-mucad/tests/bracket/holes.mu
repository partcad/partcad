//! The holes of 'bracket.mu'.

/// Two holes 6 mm across, `distance` apart along X.
pub part Holes(distance: Length) {
    std::geo3d::Cylinder(r = 3mm, h = 10mm).translate(x = [-distance / 2, distance / 2]);
}
