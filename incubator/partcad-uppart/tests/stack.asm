partdown 2
assembly "Two brackets" {
  use lower = part("bracket.part")
  use upper = part("bracket.part")
  joint on = fixed(lower.seat, upper.base, same_way: true)
}
