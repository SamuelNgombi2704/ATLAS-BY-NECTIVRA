# Frontend dependency audit

The initial audit reported 6 vulnerabilities (3 moderate, 3 critical). The remediation available from npm was Vitest 5.1.2, a major upgrade from 2.1.9. It was applied because the findings were in Vitest and its nested Vite/Vite-node tooling, then frontend tests, type checking, lint and build were rerun.

Current `npm audit` result: 0 vulnerabilities.

| Package | Severity | Direct/transitive | Finding | Remediation/result |
| --- | --- | --- | --- | --- |
| vitest | Critical | Direct | UI/path/code execution advisories in affected versions | Upgraded 2.1.9 to 5.1.2; tests pass |
| tinypool | Critical | Transitive via Vitest | Prototype-pollution advisories | Removed by the reviewed Vitest upgrade |
| vite/vite-node/esbuild/@vitest/mocker | Moderate/Critical | Transitive via Vitest or root Vite | Development-server and mocker advisories | Nested vulnerable tooling removed; root Vite 6.4.6 remains and audit reports no vulnerabilities |

No blind major upgrades were applied. Compatibility was checked with Vitest, typecheck and build.
