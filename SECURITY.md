# Security Policy

## Reporting a vulnerability

Please report vulnerabilities privately through GitHub's private
vulnerability reporting on this repository (Security tab, "Report a
vulnerability"). Do not open a public issue for a security report.

We aim to acknowledge reports within 72 hours.

## Scope notes for reporters

Reports we consider especially valuable:

- Detection bypasses: a way to keep a source's silence or degradation
  from alerting while staying within documented configuration.
- Parser abuse: crafted log lines that crash the parsers, poison
  baselines (e.g. timestamp injection that rewrites a source's cadence),
  or cause a source identity to be confused with another's.
- Spoofing blind spots: cases where a replaced or impersonated feed
  would not surface as a `new` source.

## Notes on data handling

- sourcepulse reads logs locally and writes one artifact: the baseline
  JSON. It makes no network connections.
- Baselines contain your source names and cadence facts. Treat them as
  internal; before sharing one publicly, run it through
  [opsec-scrub](https://github.com/0xPersist/opsec-scrub).
- Zero runtime dependencies; the standard library only.
