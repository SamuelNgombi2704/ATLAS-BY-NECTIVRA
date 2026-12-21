# Release policy

The repository is currently developed as `0.1.0-dev`. Milestone 4 consumption ingestion is **Implemented — awaiting formal acceptance and additional verification** and must not be described as complete or release-ready.

Stable releases require:

- All relevant automated tests passing.
- Database migrations verified on a clean database.
- Security checks passing.
- No unresolved critical acceptance criteria.
- An explicit release readiness review.

The following Milestone 4 acceptance work remains:

1. Malformed CSV handling.
2. Unsupported units.
3. Negative values and invalid measurements.
4. File-size and row-count boundaries.
5. Cross-tenant building ownership.
6. Import role authorization.
7. Transaction rollback.
8. Invalid-row and partial-commit behavior.
9. Import history and frontend error/empty states.
10. API schema validation.

These items must remain visible as follow-up work until verified. Missing tests must not be represented as passing.
