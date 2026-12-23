import build123d as bd

with bd.BuildPart() as result:
    bd.Box(10, 10, 10)

if "show_object" in globals():
    globals()["show_object"](result.part.wrapped, name="box")
