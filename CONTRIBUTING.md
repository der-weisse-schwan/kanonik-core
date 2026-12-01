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

## New dependencies

Every dependency must have a license compatible with Apache-2.0. The workflow `lizenzen.yml` scans all installed
packages with the [ScanCode Toolkit](https://github.com/aboutcode-org/scancode-toolkit) against the rules in
`tools/lizenz_regeln.yaml` (allowed, to review, forbidden; exceptions per package with a reason) and fails on forbidden
or unknown licenses. Add the package to the license report in `NOTICE`. Locally:

```bash
pipx install scancode-toolkit-mini==33.0.0
python tools/lizenzen_pruefen.py --regeln tools/lizenz_regeln.yaml --notice NOTICE --bericht lizenz-bericht \
    --drittanbieter lizenz-bericht/drittanbieter   # THIRD-PARTY-NOTICES.txt, -LICENSES/, -SBOM.json
```

## Developer Certificate of Origin

Contributions are accepted under the Apache License 2.0. By signing off your commits you certify the
[Developer Certificate of Origin 1.1](https://developercertificate.org/):

```bash
git commit -s -m "Describe the change"
```

This adds a line `Signed-off-by: Your Name <you@example.org>` to the commit message. Pull requests without sign-off
cannot be merged.

## Releases (maintainers)

1. Version in `pyproject.toml`, line in `CHANGELOG.md`, commit.
2. `git tag v<version> && git push origin main v<version>` – the workflow `release.yml` checks that tag, version and
   changelog match, builds, tests the package in a fresh environment and publishes it to PyPI (Trusted Publishing).
3. On GitHub: create a release from the tag; tick “Publish this Action to the GitHub Marketplace”.

## Conduct

Be respectful and constructive. Reports of unacceptable behaviour go to the maintainers (see `SECURITY.md` for the
contact).
