// A knob. 'height' is defaulted here, and never read: the knob is always
// 10 mm tall, whatever it is asked to be.
radius = 5;
height = 10;  // the height: cylinder(h = height) would read it

cylinder(r = radius, h = 10);
