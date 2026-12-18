# Development

Set up quattropak for changing it, and run the tests.

```bash
git clone https://github.com/lennardostendorf/quattropak && cd quattropak
mamba env create -f environment.yml && mamba activate quattropak    # or, in the vollmilch env: pip install -e ".[test]"
pytest            # with deno or node installed, the composer's JavaScript is tested against the Python renderer
```

The logo and banner in `docs/images/` are drawn by `docs/images/make_logo.py`, the workflow diagram by `docs/images/make_workflow.py` (run them in `docs/images/`); `src/quattropak/assets/logo.svg` is the copy used in the composer.

After changing a command or option in `src/quattropak/cli.py`, run `python docs/make_commands.py` to update the [command reference](commands.md); `tests/test_docs.py` fails until it is.

---

Previous: [Command reference](commands.md) · [All pages](index.md)
