import build123d as bd

with bd.BuildPart() as result:
    bd.Box(40, 30, 4)
    with bd.Locations((10, 0, 0)):
        bd.Hole(3)

if "show_object" in globals():
    globals()["show_object"](result.part.wrapped, name="plate")
