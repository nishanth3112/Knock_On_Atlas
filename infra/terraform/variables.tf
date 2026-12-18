variable "region" {
  type    = string
  default = "us-east-1"
}

variable "ssm_prefix" {
  description = "Where the secrets live in SSM Parameter Store (aws-guide section 6)."
  type        = string
  default     = "/koa/prod"
}

variable "allowed_origin" {
  description = "The UI's origin, the only one the API's function URL answers in browsers (aws-guide section 9)."
  type        = string
  default     = "https://knock-on-atlas.vercel.app" # no trailing slash: browsers send none
}

variable "jev_route" {
  description = "off, typesafe or openrouter. Off: runs always pause for a reviewer and spend nothing on Jev."
  type        = string
  default     = "off"
  validation {
    condition     = contains(["off", "typesafe", "openrouter"], var.jev_route)
    error_message = "jev_route must be off, typesafe or openrouter."
  }
}

variable "with_logfire" {
  description = "Send traces to Logfire; needs the /koa/prod/LOGFIRE_TOKEN parameter."
  type        = bool
  default     = false
}

variable "github_repo" {
  # The repo uses GitHub's immutable OIDC subject: owner@owner_id/name@repo_id, from
  # `gh api repos/OWNER/NAME/actions/oidc/customization/sub` (sub_claim_prefix without
  # its leading "repo:", which github.tf adds).
  description = "The OIDC subject's repo part; IAM compares it case-sensitively."
  type        = string
  default     = "nishanth3112@104993734/Knock_On_Atlas@1406526174"
}
