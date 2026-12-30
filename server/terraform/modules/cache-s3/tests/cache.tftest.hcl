# Specifications 61 and 62 of docs/design/server.md, of a bucket on AWS. AWS is mocked: nothing is made.

mock_provider "aws" {
  mock_data "aws_region" {
    defaults = {
      region = "eu-central-1"
    }
  }
  mock_data "aws_partition" {
    defaults = {
      partition = "aws"
    }
  }
  mock_data "aws_caller_identity" {
    defaults = {
      account_id = "123456789012"
    }
  }
  mock_resource "aws_iam_role" {
    defaults = {
      id  = "partcad-cache-reader"
      arn = "arn:aws:iam::123456789012:role/partcad-cache-reader"
    }
  }
}

variables {
  name        = "partcad"
  server_role = "partcad-server-1"
  tags        = {}
  readers     = ["arn:aws:iam::123456789012:role/cad", "arn:aws:iam::123456789012:user/ana"]
  cache = {
    create        = true
    bucket        = ""
    prefix        = "partcad/"
    location      = ""
    expire_days   = 30
    manage_access = true
  }
}

run "one_that_is_made" {
  assert {
    condition     = output.made.private && output.made.days == 30
    error_message = "it is somebody's from outside, or what is in it stays"
  }
  assert {
    condition     = startswith(output.made.bucket, "partcad-cache-") && output.url == "s3://${output.made.bucket}/partcad/"
    error_message = "it is not the one the server is told of"
  }
  assert {
    condition     = output.env == { PC_CACHE_BUCKET = output.url, PC_CACHE_BUCKET_REGION = "eu-central-1" }
    error_message = "the server is not told of it"
  }
  assert {
    condition     = jsondecode(aws_s3_bucket_policy.this[0].policy).Statement[0].Effect == "Deny" && length(jsondecode(aws_s3_bucket_policy.this[0].policy).Statement) == 1
    error_message = "the bucket itself lets somebody"
  }
}

run "the_server_writes_and_the_readers_read" {
  assert {
    condition     = aws_iam_role_policy.server[0].role == "partcad-server-1" && aws_iam_role_policy.reader[0].role == "partcad-cache-reader"
    error_message = "somebody else is let"
  }
  assert {
    condition     = output.granted.server[0].Action == ["s3:GetObject", "s3:PutObject"] && output.granted.readers[0].Action == ["s3:GetObject"]
    error_message = "a reader writes, or the server does not"
  }
  # Two statements: the entries, under the prefix and nowhere else, and the listing of them.
  assert {
    condition = alltrue([
      for one in [output.granted.server, output.granted.readers] :
      length(one) == 2 && one[0].Resource == ["arn:aws:s3:::${output.made.bucket}/partcad/*"] &&
      one[1].Action == ["s3:ListBucket"] && one[1].Resource == ["arn:aws:s3:::${output.made.bucket}"] &&
      one[1].Condition.StringLikeIfExists["s3:prefix"] == "partcad/*"
    ])
    error_message = "somebody may do more than that"
  }
  assert {
    condition     = jsondecode(aws_iam_role.reader[0].assume_role_policy).Statement[0].Principal.AWS == ["arn:aws:iam::123456789012:role/cad", "arn:aws:iam::123456789012:user/ana"]
    error_message = "others may be a reader"
  }
}

run "one_that_is_there" {
  variables {
    readers = []
    cache   = { create = false, bucket = "acme-cad", prefix = "cad/", location = "us-east-1", expire_days = 90, manage_access = true }
  }
  assert {
    condition     = output.made == null && length(aws_s3_bucket.this) + length(aws_s3_bucket_public_access_block.this) + length(aws_s3_bucket_ownership_controls.this) + length(aws_s3_bucket_server_side_encryption_configuration.this) + length(aws_s3_bucket_lifecycle_configuration.this) + length(aws_s3_bucket_policy.this) == 0
    error_message = "it is changed"
  }
  assert {
    condition     = output.env == { PC_CACHE_BUCKET = "s3://acme-cad/cad/", PC_CACHE_BUCKET_REGION = "us-east-1" } && output.granted.server[0].Resource == ["arn:aws:s3:::acme-cad/cad/*"]
    error_message = "it is another one"
  }
  assert {
    condition     = length(aws_iam_role.reader) == 0 && output.reader_role == null
    error_message = "there is a role for nobody"
  }
}

run "one_whose_access_is_somebody_else_s" {
  variables {
    cache = { create = false, bucket = "acme-cad", prefix = "cad/", location = "", expire_days = 90, manage_access = false }
  }
  assert {
    condition     = length(aws_iam_role_policy.server) + length(aws_iam_role_policy.reader) + length(aws_iam_role.reader) == 0
    error_message = "somebody is let"
  }
}

run "everybody_is_no_reader" {
  command = plan
  variables {
    readers = ["*"]
  }
  expect_failures = [var.readers]
}
