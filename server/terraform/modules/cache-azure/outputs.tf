output "url" {
  description = "What 'cacheBucket' is."
  value       = local.url
}

output "env" {
  description = "What the server is told of it, as its PartCAD's PC_*."
  value       = { PC_CACHE_BUCKET = local.url }

  # Whoever starts with it finds it there. It is let in a while after: who a machine is is known once there is one.
  depends_on = [azapi_resource.container]
}

output "made" {
  description = "What there is of an account made here, for the tests of the modules."
  value = local.made ? {
    bucket  = "${azapi_resource.account[0].name}/${azapi_resource.container[0].name}"
    private = !azapi_resource.account[0].body.properties.allowBlobPublicAccess && !azapi_resource.account[0].body.properties.allowSharedKeyAccess && azapi_resource.container[0].body.properties.publicAccess == "None"
    days    = azapi_resource.expiry[0].body.properties.policy.rules[0].definition.actions.baseBlob.delete.daysAfterModificationGreaterThan
  } : null
}

output "granted" {
  description = "Who may do what with it, for the tests of the modules."
  value = [
    for grant in concat(azurerm_role_assignment.server, values(azurerm_role_assignment.reader)) :
    { member = grant.principal_id, role = grant.role_definition_name, scope = grant.scope, under = grant.condition }
  ]
}
