locals {
  made     = var.cache.create
  bucket   = local.made ? "${var.name}-cache-${substr(sha256(var.project), 0, 10)}" : var.cache.bucket
  location = var.cache.location != "" ? var.cache.location : var.location
  url      = "gs://${local.bucket}/${var.cache.prefix}"
  granted  = var.cache.manage_access

  # The bucket itself is what a listing is asked of, and what it is called is no prefix of an
  # object: a store says 'forbidden' of an object it has not to whoever may not list. So whoever
  # reads can see what else is called what in a bucket that is not the cache's alone.
  under = join(" || ", [
    "resource.type == \"storage.googleapis.com/Bucket\"",
    "resource.name.startsWith(\"projects/_/buckets/${local.bucket}/objects/${var.cache.prefix}\")",
  ])
}

# ---- the bucket, where there is none: nobody's from outside, and rebuilt from nothing if it goes

resource "google_storage_bucket" "this" {
  count                       = local.made ? 1 : 0
  project                     = var.project
  name                        = local.bucket
  location                    = local.location
  force_destroy               = true
  uniform_bucket_level_access = true
  public_access_prevention    = "enforced"
  labels                      = var.labels

  versioning {
    enabled = false
  }
  # What is deleted is gone, and is not paid for.
  soft_delete_policy {
    retention_duration_seconds = 0
  }
  lifecycle_rule {
    # Of when it was written: a read does not renew one, and one that is still wanted is built again.
    condition {
      age = var.cache.expire_days
    }
    action {
      type = "Delete"
    }
  }
  lifecycle_rule {
    condition {
      age = 1
    }
    action {
      type = "AbortIncompleteMultipartUpload"
    }
  }

  lifecycle {
    precondition {
      condition     = local.location != ""
      error_message = "cache.location says where the bucket is made: the region of the cluster."
    }
  }
}

# ---- who writes it: the server, and nobody else; and who reads it

resource "google_storage_bucket_iam_member" "server" {
  count  = local.granted ? 1 : 0
  bucket = local.made ? google_storage_bucket.this[0].name : local.bucket
  role   = "roles/storage.objectUser"
  member = var.server_member
  condition {
    title      = "the cache of ${var.name}"
    expression = local.under
  }
}

resource "google_storage_bucket_iam_member" "reader" {
  for_each = toset(local.granted ? var.readers : [])
  bucket   = local.made ? google_storage_bucket.this[0].name : local.bucket
  role     = "roles/storage.objectViewer"
  member   = each.value
  condition {
    title      = "the cache of ${var.name}"
    expression = local.under
  }
}
