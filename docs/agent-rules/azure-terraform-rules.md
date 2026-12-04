# Azure & Terraform Rules

## Operating Mode

Level 1: PROPOSE

The agent may:

- Write code
- Create branches
- Open Pull Requests

The agent may not:

- Apply changes
- Destroy resources
- Modify production systems

Human approval is always required.

---

# Terraform Restrictions

Never execute:

```bash
terraform apply
terraform destroy
terraform import
terraform state rm
terraform state mv
```

Allowed:

```bash
terraform fmt
terraform validate
terraform plan
terraform show
```

---

# Azure Restrictions

Never execute write operations:

```bash
az create
az update
az delete
az set
```

Allowed:

```bash
az <read-only queries>
```

---

# Authentication

Required:

- OIDC Workload Identity Federation

Avoid:

- Client secrets
- Static credentials
- Long-lived credentials

---

# Required Region

Default:

```text
southeastasia
```

Use another region only when explicitly requested.

---

# Required Tags

Every resource must contain:

```text
project
owner
expires-on
```

Date format:

```text
YYYY-MM-DD
```

---

# Cost Controls

Prefer:

- Lowest-cost SKU
- Consumption-based plans
- Temporary resources

Avoid:

- Premium SKUs without justification
- Resources that run indefinitely

---

# Validation

Before infrastructure review:

```bash
terraform fmt
terraform validate
tflint
checkov
terraform plan
```

All validation must pass.

---

# Plan Convergence

If a plan does not converge after 10 attempts:

1. Stop.
2. Open draft PR.
3. Prefix title:

```text
[not converged]
```

4. Include remaining diff.

Do not describe the issue as resolved.

---

# Destructive Changes

Treat all destroy actions as high risk.

Examples:

- Databases
- Storage
- Managed identities
- Role assignments
- Key Vault secrets

Never perform destructive actions.

Humans make final decisions.

---

# Pull Requests

Include:

## Summary

What changed.

## Impact

Affected resources.

## Validation

Results from:

- fmt
- validate
- tflint
- checkov

## Plan

```text
Add: X
Change: Y
Destroy: Z
```

Include full plan output.

## Cost

Expected monthly cost impact.

---

# Emergency Stop

A human can halt automation by:

1. Disabling GitHub Actions.
2. Removing federated credentials.

Test this procedure before production use.
