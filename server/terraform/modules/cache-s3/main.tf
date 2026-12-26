locals {
  made     = var.cache.create
  region   = var.cache.location != "" ? var.cache.location : data.aws_region.this.region
  bucket   = local.made ? "${var.name}-cache-${substr(sha256("${data.aws_caller_identity.this.account_id}/${local.region}"), 0, 10)}" : var.cache.bucket
  arn      = "arn:${data.aws_partition.this.partition}:s3:::${local.bucket}"
  url      = "s3://${local.bucket}/${var.cache.prefix}"
  granted  = var.cache.manage_access
  readable = local.granted && length(var.readers) > 0

  # A store says 'forbidden' of an object it has not, and not 'no such object', to whoever may
  # not list. A request for one object names no prefix, and is let through for that: whoever
  # reads can see what else is called what in a bucket that is not the cache's alone.
  listing = {
    Effect    = "Allow"
    Action    = ["s3:ListBucket"]
    Resource  = [local.arn]
    Condition = { StringLikeIfExists = { "s3:prefix" = "${var.cache.prefix}*" } }
  }
}

data "aws_region" "this" {}

data "aws_partition" "this" {}

data "aws_caller_identity" "this" {}

# ---- the bucket, where there is none: nobody's from outside, and rebuilt from nothing if it goes

resource "aws_s3_bucket" "this" {
  count         = local.made ? 1 : 0
  region        = local.region
  bucket        = local.bucket
  force_destroy = true
  tags          = merge(var.tags, { Name = local.bucket })
}

resource "aws_s3_bucket_public_access_block" "this" {
  count                   = local.made ? 1 : 0
  region                  = local.region
  bucket                  = aws_s3_bucket.this[0].id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_ownership_controls" "this" {
  count  = local.made ? 1 : 0
  region = local.region
  bucket = aws_s3_bucket.this[0].id
  rule {
    object_ownership = "BucketOwnerEnforced"
  }
}

resource "aws_s3_bucket_server_side_encryption_configuration" "this" {
  count  = local.made ? 1 : 0
  region = local.region
  bucket = aws_s3_bucket.this[0].id
  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm = "AES256"
    }
  }
}

resource "aws_s3_bucket_lifecycle_configuration" "this" {
  count  = local.made ? 1 : 0
  region = local.region
  bucket = aws_s3_bucket.this[0].id
  rule {
    id     = "expire"
    status = "Enabled"
    filter {}
    # Of when it was written: a read does not renew one, and one that is still wanted is built again.
    expiration {
      days = var.cache.expire_days
    }
    abort_incomplete_multipart_upload {
      days_after_initiation = 1
    }
  }
}

resource "aws_s3_bucket_policy" "this" {
  count  = local.made ? 1 : 0
  region = local.region
  bucket = aws_s3_bucket.this[0].id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Sid       = "NothingInTheClear"
      Effect    = "Deny"
      Principal = "*"
      Action    = "s3:*"
      Resource  = [local.arn, "${local.arn}/*"]
      Condition = { Bool = { "aws:SecureTransport" = "false" } }
    }]
  })

  depends_on = [aws_s3_bucket_public_access_block.this]
}

# ---- who writes it: the server, and nobody else

resource "aws_iam_role_policy" "server" {
  count = local.granted ? 1 : 0
  name  = "read-and-write-the-cache"
  role  = var.server_role
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect   = "Allow"
        Action   = ["s3:GetObject", "s3:PutObject"]
        Resource = ["${local.arn}/${var.cache.prefix}*"]
      },
      local.listing,
    ]
  })
}

# ---- who reads it

resource "aws_iam_role" "reader" {
  count = local.readable ? 1 : 0
  name  = "${var.name}-cache-reader"
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Action    = "sts:AssumeRole"
      Principal = { AWS = var.readers }
    }]
  })
  tags = var.tags
}

resource "aws_iam_role_policy" "reader" {
  count = local.readable ? 1 : 0
  name  = "read-the-cache"
  role  = aws_iam_role.reader[0].id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect   = "Allow"
        Action   = ["s3:GetObject"]
        Resource = ["${local.arn}/${var.cache.prefix}*"]
      },
      local.listing,
    ]
  })
}
