### Changed

- Build candidate ASTs directly instead of deep-copying the entire tree before applying reductions, skipping removed subtrees and isolating replacement nodes from checker mutations.

### Fixed

- Detect the unparser's module location rather than assuming it only moved in Python 3.15, supporting newer Python 3.14 patch releases.
