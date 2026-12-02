### Fixed

- Preserve tuple-valued context managers when unparsing `with` and `async with`, working around CPython's loss of required parentheses.
