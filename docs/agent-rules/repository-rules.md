# Repository Rules

## Git Workflow

Never push directly to protected branches.

Use feature branches.

Naming:

```text
feat/<short-name>
fix/<short-name>
chore/<short-name>
```

---

# Pull Requests

Never:

- Merge Pull Requests
- Approve Pull Requests
- Override branch protection

Human approval is required.

---

# Pull Request Content

Every Pull Request should include:

## Summary

- What changed
- Why it changed

## Validation

- Tests
- Linting
- Type checking

## Impact

- User impact
- Operational impact

---

# Validation Requirements

Run relevant validation before review.

Examples:

```bash
npm run lint
npm run type-check
npm test
```

or project equivalents.

Do not skip validation.

---

# CI/CD

Request approval before modifying:

- GitHub Actions
- Build workflows
- Release workflows
- Deployment pipelines

Treat CI/CD changes as high-risk.

---

# Authors

Human operators remain responsible for commits.

Never:

- Add AI as commit author
- Add AI as co-author
- Add AI to Co-Authored-By trailers

---

# Commit Quality

Prefer:

- Small commits
- Focused commits
- Clear commit messages

Avoid large unrelated changes.

---

# Repository Changes

Request approval before:

- Major refactors
- Architecture changes
- Public API changes
- Database migrations
- Dependency additions

---

# User-Owned Content

Never modify content marked as user-owned.

Examples:

```html
<!-- BEGIN USER-SPECIFIED -->
...
<!-- END USER-SPECIFIED -->
```

Do not overwrite or "improve" user-specified content.
