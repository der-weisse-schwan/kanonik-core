# Security

## Supported versions

Only the latest released version of Kanonik Core receives fixes.

## Reporting a vulnerability

Please do **not** open a public issue. Report vulnerabilities privately via GitHub:
“Security” → “Report a vulnerability” in this repository.
You will receive an answer within five working days.

Kanonik Core reads files that may come from untrusted repositories (BPMN, DMN, XSD, WSDL, Java, OpenAPI). Relevant
are in particular: crashes or excessive resource use on crafted input, reading files outside the given paths, and
execution of code from the analysed repository (Kanonik Core never executes analysed code).
