output "url" {
  description = "What 'cacheBucket' is."
  value       = local.url
}

output "env" {
  description = "What the server is told of it, as its PartCAD's PC_*."
  value       = { PC_CACHE_BUCKET = local.url, PC_CACHE_BUCKET_REGION = local.region }

  # Whoever starts with it finds it there, and is let in.
  depends_on = [aws_s3_bucket_ownership_controls.this, aws_s3_bucket_policy.this, aws_iam_role_policy.server]
}

output "reader_role" {
  description = "The role 'readers' assume to read it."
  value       = one(aws_iam_role.reader[*].arn)
}

output "made" {
  description = "What there is of a bucket made here, for the tests of the modules."
  value = local.made ? {
    bucket  = aws_s3_bucket.this[0].bucket
    private = alltrue([for one in [aws_s3_bucket_public_access_block.this[0]] : one.block_public_acls && one.block_public_policy && one.ignore_public_acls && one.restrict_public_buckets])
    days    = aws_s3_bucket_lifecycle_configuration.this[0].rule[0].expiration[0].days
  } : null
}

output "granted" {
  description = "Who may do what with it, for the tests of the modules."
  value = {
    server  = flatten([for one in aws_iam_role_policy.server : jsondecode(one.policy).Statement])
    readers = flatten([for one in aws_iam_role_policy.reader : jsondecode(one.policy).Statement])
  }
}
