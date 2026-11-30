output "public_ip" {
  description = "Elastic IP address of the sales-insight-backend EC2 instance"
  value       = aws_eip.backend.public_ip
}

output "instance_id" {
  description = "EC2 instance ID"
  value       = aws_instance.backend.id
}

output "ami_id" {
  description = "Ubuntu 24.04 AMI ID selected"
  value       = data.aws_ami.ubuntu_24_04.id
}

output "backend_http_url" {
  description = "Direct HTTP URL via Caddy when DOMAIN is empty"
  value       = "http://${aws_eip.backend.public_ip}"
}

output "ssh_command" {
  description = "SSH command to connect to the EC2 instance"
  value       = "ssh ubuntu@${aws_eip.backend.public_ip}"
}

output "deploy_command" {
  description = "Deployment helper command"
  value       = "./scripts/deploy.sh ${aws_eip.backend.public_ip}"
}
