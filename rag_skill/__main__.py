"""Allow `python -m rag_skill <source>` without the console script on PATH."""

from rag_skill.cli import cli_main

if __name__ == "__main__":
    cli_main()
