# Research CLI

Launch the standalone research CLI with:

```bash
./.venv/bin/python -m research_app --help
```

The app reads the real and synthetic SQLite database paths from configuration or environment variables, without going through the Flask CLI or the web app package.

Current behavior:

- runs as a non-interactive command-line tool
- reads database paths from config or environment variables
- prints the dataset summary for the selected database
- can print participation analysis for a selected year pair
- never opens, creates, or queries the database
- treats a missing synthetic database as unavailable without falling back to the real database
