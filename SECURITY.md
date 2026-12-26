# Security policy

Caudal handles personal financial data. We take security reports seriously.

## Reporting a vulnerability

Please **do not open a public issue**. Use GitHub's private vulnerability reporting
(Security tab → "Report a vulnerability") and include:

- affected version or commit,
- steps to reproduce or a proof of concept,
- impact as you understand it.

The goal is to acknowledge a report within 7 days and to fix high or critical issues within 30.
Caudal is maintained by one person in their spare time, so these are goals and not commitments.
You will be credited unless you prefer otherwise.

## Scope

In scope: the application, the Home Assistant add-on, the Docker image, import profile parsing
and the build pipeline. Out of scope: vulnerabilities in Home Assistant itself or in third-party
price sources.

## Never send real financial data

Do not attach real statements or exports to reports. Reproduce with invented data.

## Supported versions

Only the latest 1.x release receives security fixes.
