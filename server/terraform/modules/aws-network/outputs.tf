output "vpc_id" {
  description = "The network."
  value       = aws_vpc.this.id
}

output "subnet_ids" {
  description = "Its two subnets, of different zones."
  value       = aws_subnet.this[*].id
  # Nothing is in one before it leads anywhere.
  depends_on = [aws_route_table_association.this]
}
