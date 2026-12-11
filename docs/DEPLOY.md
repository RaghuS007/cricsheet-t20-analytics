# Hosting the dashboard on Streamlit Community Cloud

The pipeline stays on this machine. The hosted app only reads a snapshot, which it downloads
from this repository's GitHub release `data`.

| | Local app | Hosted app |
|---|---|---|
| Data | `data/serving/CURRENT` (from `cricket publish`) | the same snapshot, uploaded by `cricket deploy-data` |
| Team IPL database | read from SQL Server by `cricket import-sqlserver` | included (it is in the snapshot); no SQL Server connection |
| Pages | all | without **Ask (AI)** (needs local Ollama) and **Review queue** (writes to the warehouse) |
| Refresh button | yes | no: update with `cricket deploy-data` |

## Publish the data (each time it should update)

After the usual `cricket run-all` (or transform + publish):

```powershell
cricket deploy-data        # needs `gh auth login`
```

It gzips the published snapshot (about 600 MB) into `data/deploy/`, uploads it and then
`manifest.json` to the release, and deletes older snapshots from it. The repository is public, so
anyone can download this file.

The hosted app checks the manifest at most once an hour. The first visitor after an update waits
a minute or two while it downloads.

## Deploy the app (once)

1. Sign in at <https://share.streamlit.io> with GitHub (needs admin rights on the repository).
2. **Create app** → from GitHub: repository `RaghuS007/cricsheet-t20-analytics`, branch `main`,
   main file `app/streamlit_app.py`.
3. **Advanced settings**:
   - Python **3.12**. It can't be changed later without deleting the app.
   - Secrets:
     ```toml
     CRICKET_DATA_URL = "https://github.com/RaghuS007/cricsheet-t20-analytics/releases/download/data"
     ```
4. Deploy. Dependencies come from `requirements.txt` (the app's imports only; `duckdb` is pinned
   to the version that writes the snapshot, so change both together).

## Limits (Community Cloud, as of February 2024)

- About 2.7 GB memory at most. The app uses roughly 0.4-0.8 GB per session.
- Sleeps after 12 hours without visitors; the next visitor wakes it (and waits for the download).
- Public unless viewers are restricted in the app's settings.

Credits: Cricsheet (ODC-BY) and Wikidata/Wikipedia (CC0 / CC BY-SA), shown in every page footer.
