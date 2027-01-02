### Fixed

- Retry failing checker calls up to `retries` times in `minimize`, `minimize_ast`, `minimize_all`, and the CLI (`--retries`) so flaky bugs can be minimized without raising `CouldNotMinimize`.
