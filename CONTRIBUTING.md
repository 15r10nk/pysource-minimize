# Contributing
Contributions are welcome.
Please create an issue before writing a pull request so we can discuss what needs to be changed.

# Testing
The code can be tested with [hatch](https://hatch.pypa.io/latest/)

* `hatch run cov:test` can be used to test all supported python versions and to check for coverage.
* `hatch run +py=3.10 all:test -- --sw` runs pytest for python 3.10 with the `--sw` argument.


To search for new regression samples, run the standalone issue finder:

```sh
uv run python find_new_issue.py
uv run python find_new_issue.py --kind remove_children --workers 4 --num-seeds 100
uv run python find_new_issue.py --kind needle --seed 12345
```

The script checks for a clean working tree and runs pytest before searching.
Use `--force` to skip these checks while developing. It searches all three sample
kinds by default, stops at the first failure, minimizes it, and writes and stages
the sample in the corresponding `tests/*_samples` directory. `--seed` replays one
seed; use the reported kind with `--kind` to reproduce a failure. Press Ctrl+C to
stop an unlimited search.

Sample generation no longer runs from pytest; the `--generate-samples` option
has been removed.



# Commits
Please use [pre-commit](https://pre-commit.com/) for your commits.

# Changelog
Add a changelog fragment for user-visible changes with
`uv run scriv create --add --edit`. The fragments are collected automatically
when the release pull request is created.
