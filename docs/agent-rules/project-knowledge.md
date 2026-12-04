# Project Knowledge Rules

## Purpose

Preserve project knowledge and reduce regressions when making changes.

## Rules

### Change History

1. Maintain a docs/changelog/changelog.md file.
2. Maintain a docs/changelog/bugfixes.md file.
3. Append new entries. Do not delete historical entries.
4. Before modifying existing functionality, review relevant entries.

### Bug Fixes

1. Every bug fix must be recorded in docs/changelog/bugfixes.md.
2. Record:
   - Problem
   - Root cause
   - Fix
   - Regression risk

3. Before fixing a new bug:
   - Review related bug fixes.
   - Identify regressions that may be reintroduced.

### Features

1. Significant features must be recorded in docs/changelog/changelog.md.
2. Record:
   - Purpose
   - Behavior
   - Constraints

### Regression Prevention

1. Understand why existing behavior exists before modifying it.
2. Preserve documented behavior unless explicitly instructed otherwise.
3. Explain potential regressions before making changes.
4. Update tests whenever practical.

### AI Assistant Instructions

Before modifying code:

1. Read this file (docs/agent-rules/project-knowledge.md).
2. Read relevant entries in docs/changelog/bugfixes.md.
3. Read relevant entries in docs/changelog/changelog.md.
4. Explain related historical issues.
5. Verify the proposed solution does not reintroduce known bugs.

A change is not complete until:
- Code is updated.
- Documentation is updated.
- Relevant history files are updated.
