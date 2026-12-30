# Specifications 61 and 62 of docs/design/server.md, of a bucket on Google Cloud, which is mocked: nothing is made.

mock_provider "google" {}

variables {
  name          = "partcad"
  project       = "acme-cad"
  location      = "europe-west4"
  server_member = "serviceAccount:partcad-server@acme-cad.iam.gserviceaccount.com"
  labels        = {}
  readers       = ["group:cad@example.com"]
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
    condition     = output.made.private && output.made.days == 30 && google_storage_bucket.this[0].location == "europe-west4"
    error_message = "it is somebody's from outside, or what is in it stays"
  }
  assert {
    condition     = output.url == "gs://${output.made.bucket}/partcad/" && output.env == { PC_CACHE_BUCKET = output.url }
    error_message = "it is not the one the server is told of"
  }
}

run "the_server_writes_and_the_readers_read" {
  assert {
    condition = { for one in output.granted : one.member => one.role } == {
      "serviceAccount:partcad-server@acme-cad.iam.gserviceaccount.com" = "roles/storage.objectUser"
      "group:cad@example.com"                                          = "roles/storage.objectViewer"
    }
    error_message = "a reader writes, or the server does not"
  }
  assert {
    condition     = alltrue([for one in output.granted : endswith(one.under, "|| resource.name.startsWith(\"projects/_/buckets/${output.made.bucket}/objects/partcad/\")")])
    error_message = "somebody may do more than that"
  }
}

run "one_that_is_there" {
  variables {
    cache = { create = false, bucket = "acme-cad-cache", prefix = "cad/", location = "", expire_days = 90, manage_access = true }
  }
  assert {
    condition     = output.made == null && length(google_storage_bucket.this) == 0
    error_message = "it is changed"
  }
  assert {
    condition     = output.url == "gs://acme-cad-cache/cad/" && alltrue([for one in concat(google_storage_bucket_iam_member.server, values(google_storage_bucket_iam_member.reader)) : one.bucket == "acme-cad-cache"]) && strcontains(output.granted[0].under, "buckets/acme-cad-cache/objects/cad/")
    error_message = "it is another one"
  }
}

run "one_whose_access_is_somebody_else_s" {
  variables {
    cache = { create = false, bucket = "acme-cad-cache", prefix = "cad/", location = "", expire_days = 90, manage_access = false }
  }
  assert {
    condition     = length(output.granted) == 0
    error_message = "somebody is let"
  }
}

run "everybody_is_no_reader" {
  command = plan
  variables {
    readers = ["allUsers"]
  }
  expect_failures = [var.readers]
}

run "it_is_somewhere" {
  command = plan
  variables {
    location = ""
  }
  expect_failures = [google_storage_bucket.this]
}
