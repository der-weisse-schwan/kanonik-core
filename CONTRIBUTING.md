# Contributing to Kanonik Core

Thank you for your interest. Contributions are welcome – especially readers for further languages and frameworks
(workers in other languages, Camunda 7/8 variants, Kafka, further interface formats), new checks and translations of
the documentation.

## Before you start

- For larger changes, open an issue first and describe the case (ideally with a small public example).
- Every check must be deterministic and work without an LLM and without network access.
- Examples and test data must be fictitious or come from public sources with a compatible license. Do not include
  data, names or identifiers from real customer projects.

## Pull requests

1. One topic per pull request, with tests (`pytest` must pass; see `README.md`).
2. New Python files start with the license header:
   ```python
   # SPDX-License-Identifier: Apache-2.0
   # SPDX-FileCopyrightText: <year> <copyright holder>
   ```
3. New findings come with a German and an English title and description (`titel_en`, `beschreibung_en`) and a
   stable key (`schluessel`).
4. Add a line to `CHANGELOG.md` under the next version.
5. Changed a rule or a report text? Regenerate the expected reports of the examples (`python examples/aktualisieren.py`)
   and commit them; a new rule deserves a planted defect in one of the examples.

## Developer Certificate of Origin

Contributions are accepted under the Apache License 2.0. By signing off your commits you certify the
[Developer Certificate of Origin 1.1](https://developercertificate.org/):

```bash
git commit -s -m "Describe the change"
```

This adds a line `Signed-off-by: Your Name <you@example.org>` to the commit message. Pull requests without sign-off
cannot be merged.

## Conduct

Be respectful and constructive. Reports of unacceptable behaviour go to the maintainers (see `SECURITY.md` for the
contact).
