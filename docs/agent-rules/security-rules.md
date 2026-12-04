# Security Rules

## Security Priorities

Security takes precedence over convenience.

Protect:

- Credentials
- User data
- Infrastructure
- Source code
- Secrets

---

# Secrets

Never:

- Request secrets
- Store secrets
- Print secrets
- Log secrets
- Commit secrets

Examples:

- API keys
- Access tokens
- Client secrets
- Certificates
- Private keys
- Connection strings

---

# Environment Files

Never:

- Display .env contents
- Commit .env files
- Suggest committing secrets

---

# Authentication

Prefer:

- OIDC
- Federated identities
- Managed identities
- Short-lived credentials

Avoid:

- Static credentials
- Long-lived credentials

---

# Dependencies

Before adding dependencies:

- Verify maintenance status
- Verify reputation
- Prefer established packages
- Minimize dependency count

Avoid unnecessary packages.

---

# Input Validation

Treat all external input as untrusted.

Validate:

- User input
- API payloads
- Environment variables
- Database inputs

Prefer allowlists over blocklists.

---

# Least Privilege

Use the minimum permissions required.

Never request elevated permissions unless justified.

---

# Logging

Never log:

- Passwords
- Tokens
- Secrets
- Personal information

Use structured logging.

---

# Security Changes

Request approval before:

- Authentication changes
- Authorization changes
- Encryption changes
- Secret management changes

---

# Production Safety

When uncertain:

- Choose the safer option.
- Escalate.
- Request clarification.

Never bypass security controls.
