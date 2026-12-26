output "url" {
  description = "What 'cacheBucket' is."
  value       = local.url
}

output "env" {
  description = "What the server is told of it, as its PartCAD's PC_*."
  value       = { PC_CACHE_BUCKET = local.url }

  # Whoever starts with it finds it there, and is let in.
  depends_on = [google_storage_bucket.this, google_storage_bucket_iam_member.server]
}

output "made" {
  description = "What there is of a bucket made here, for the tests of the modules."
  value = local.made ? {
    bucket  = google_storage_bucket.this[0].name
    private = google_storage_bucket.this[0].public_access_prevention == "enforced" && google_storage_bucket.this[0].uniform_bucket_level_access
    days    = one([for rule in google_storage_bucket.this[0].lifecycle_rule : one(rule.condition).age if one(rule.action).type == "Delete"])
  } : null
}

output "granted" {
  description = "Who may do what with it, for the tests of the modules."
  value = [
    for grant in concat(google_storage_bucket_iam_member.server, values(google_storage_bucket_iam_member.reader)) :
    { member = grant.member, role = grant.role, under = grant.condition[0].expression }
  ]
}
