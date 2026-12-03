variable "aws_region" {
  description = "AWS region to deploy the backend EC2 instance into"
  type        = string
  default     = "ap-south-1"
}

variable "instance_type" {
  description = "EC2 instance type (t3.micro or free-tier t2.micro)"
  type        = string
  default     = "t3.micro"
}

variable "my_ip" {
  description = "Your public IPv4 CIDR allowed for SSH (port 22), e.g. 203.0.113.10/32"
  type        = string

  validation {
    condition     = can(cidrhost(var.my_ip, 0))
    error_message = "my_ip must be a valid IPv4 CIDR block, e.g. 203.0.113.10/32."
  }
}

variable "ssh_public_key" {
  description = "Optional raw SSH public key string; overrides ssh_public_key_path when non-empty"
  type        = string
  default     = ""
}

variable "ssh_public_key_path" {
  description = "Path to your local SSH public key file"
  type        = string
  default     = "~/.ssh/id_ed25519.pub"
}

variable "project_name" {
  description = "Resource Name tag and identifier prefix"
  type        = string
  default     = "sales-insight-backend"
}

variable "idle_minutes" {
  description = "Optional whole minutes before idle stop on a new instance. Zero uses manual stop."
  type        = number
  default     = 0

  validation {
    condition     = var.idle_minutes >= 0 && floor(var.idle_minutes) == var.idle_minutes
    error_message = "idle_minutes must be a nonnegative integer."
  }
}
