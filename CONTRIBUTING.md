# Contribution guidelines

We want it to be easy to contribute to this project, and we want you to know
what happens to your contribution. You can:

- Report a bug
- Discuss the code
- Send a fix
- Suggest a new feature

## We use GitHub for everything

The code, the issues and the feature requests are on GitHub. Send changes as
pull requests.

1. Fork the repository and make your branch from `main`.
2. If your change touches the API layer, read [SPEC.md](SPEC.md) first. It
   tells you why some decisions were made. Many of them are not obvious, and
   it takes a long time to find the reasons again.
3. If you change how the integration behaves, update the documentation. If the
   change does not agree with SPEC.md, update SPEC.md too.
4. Add tests. Before you change `tests/fixtures/`, read "Fixtures" below.
5. Make sure that the checks below pass.
6. Open the pull request.

## Development setup

```sh
uv venv
uv pip install -r requirements.txt
```

Run the same checks that CI runs:

```sh
uv run pytest
uv run ruff check .
uv run ruff format --check .    # `ruff format .` to fix
uv run mypy .
```

## Fixtures

`tests/fixtures/` holds the responses to all queries, recorded in the same
minute during a live disruption on the Morris & Essex lines. The recording
shows a real case where the two NJ Transit feeds did not agree. That
difference is the reason this integration exists.

**Do not record the fixtures again to make a failing test pass.** If a test
fails with them, the code is wrong or the API changed. If the API changed,
make a separate pull request. Record all queries again in the same minute, and
add a note to SPEC.md. Do not replace the fixtures without telling anyone.

## Reporting bugs

To report a bug, [open a new issue](../../issues/new/choose).

A good bug report has:

- A short summary and background
- Exact steps to make the problem happen again
- What you expected to happen
- What happened
- Notes: what you tried that did not work, or what you think the cause is

This integration uses an endpoint that is not documented and can change at
any time. So **the diagnostics are very useful.** Download them from the
integration's device page and attach them. They include the full responses.
You do not need to remove anything: the API sends no credentials and no
personal data.

## Coding style

`ruff format` and `ruff check` set the style and the import order. Do not
format by hand. Run the tools.

## License

This project uses the [Apache License 2.0](LICENSE). When you contribute, you
agree that your contributions use this license too.
