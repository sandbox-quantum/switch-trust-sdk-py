# Security Policy

## Supported Versions

Switch Trust SDK is currently in active development. Security fixes are applied to
the latest released version of `switch-trust-sdk-py` on PyPI. The retired
`flintai-sdk-py` package is not supported; this repository's tags `v1.0.0` to
`v1.0.2` are its releases.

## Reporting a Vulnerability

Please **do not** report security vulnerabilities through public GitHub issues,
discussions, or pull requests.

Instead, report them privately using GitHub's
[private vulnerability reporting](https://github.com/sandbox-quantum/switch-trust-sdk-py/security/advisories/new)
feature (the "Report a vulnerability" button under the repository's **Security**
tab).

When reporting, please include as much of the following as possible:

- A description of the vulnerability and its potential impact
- Steps to reproduce or a proof of concept
- Affected version(s)
- Any suggested remediation

## What to expect

- We aim to acknowledge your report within 3 business days and to send an
  initial assessment within 10 business days.
- For a confirmed vulnerability we publish a GitHub security advisory, request a
  CVE where one is warranted, add a Security entry to `CHANGELOG.md`, and credit
  you unless you prefer not to be named.
- We will agree a disclosure date with you, normally within 90 days of our
  initial assessment. Please don't disclose the issue publicly before then.

## Scope

This policy covers the `switch-trust-sdk-py` package in this repository. The SDK
routes LLM traffic through the Switch Trust guardrails proxy and handles API keys via
environment variables and request headers; reports related to credential
handling, request routing, or dependency vulnerabilities are especially
welcome.
