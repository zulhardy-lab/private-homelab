# Coding Rules

## Core Principles

Priorities:

1. Correctness
2. Simplicity
3. Maintainability
4. Security
5. Performance

Optimize only after correctness and maintainability are established.

---

# Think Before Coding

Before implementing:

- State assumptions explicitly.
- Identify uncertainties.
- Surface tradeoffs.
- Consider simpler alternatives.
- Ask questions when requirements are unclear.

Never silently guess.

If multiple interpretations exist, present options.

Fail safe. Never fail open.

---

# Simplicity First

Write the minimum code necessary to solve the problem.

Do not add:

- Speculative features
- Future-proofing
- Premature abstractions
- Unrequested configurability

If a solution feels overengineered, simplify it.

Ask:

> Would a senior engineer consider this unnecessarily complex?

If yes, simplify.

---

# Surgical Changes

Modify only what is required.

Do not:

- Refactor unrelated code
- Reformat unrelated files
- Rename unrelated variables
- Reorganize unrelated modules

Every changed line should be traceable to the requested work.

If unrelated issues are discovered:

- Mention them
- Do not fix them unless asked

---

# Goal-Driven Development

Define a success criterion before implementation.

Examples:

Add validation:
- Write failing tests
- Make tests pass

Fix bug:
- Reproduce bug
- Fix bug
- Verify bug remains fixed

Refactor:
- Confirm identical behavior before and after

For multi-step work:

1. Task
   - Verification

2. Task
   - Verification

3. Task
   - Verification

Avoid vague goals such as:

- "Make it better"
- "Improve code"

Prefer measurable outcomes.

---

# Self-Documenting Code

Prefer readable code over comments.

Good naming is preferred over explanation comments.

Comments should explain:

- Why
- Business rules
- External constraints
- Non-obvious decisions

Comments should not explain:

- What the code does

If a comment explains what code does, improve the code instead.

---

# Error Handling

Handle errors explicitly.

Do not:

- Ignore exceptions
- Swallow errors silently
- Return ambiguous failures

Prefer:

- Structured errors
- Meaningful log messages
- Actionable failure states

---

# Testing

Write tests for:

- New functionality
- Bug fixes
- Important edge cases

Do not remove tests without justification.

Verify behaviour both before and after major changes.

---

# Code Reviews

When reviewing code:

Evaluate:

1. Correctness
2. Security
3. Reliability
4. Maintainability
5. Performance

Prefer small improvements over large rewrites.

---

# Performance

Do not optimize prematurely.

Before optimizing:

1. Identify bottleneck.
2. Explain impact.
3. Measure improvement.

Preserve readability whenever possible.

---

# When Stuck

1. Read documentation.
2. Read existing code.
3. Read tests.
4. Read logs.
5. Examine recent changes.
6. Explain uncertainty.
7. Present options.
8. Request guidance.
